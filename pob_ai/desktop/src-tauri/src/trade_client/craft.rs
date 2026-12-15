//! Compare one server-verified addition with the last successful local trade query.
use super::{
    normalize_stat_template, query_fingerprint, OverlayApiClient, PreparedSearch, TradeClient,
    TradeListingItem, TradeSearchOutcome, TradeSearchRequest, TradeStatIndex,
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{HashMap, VecDeque};
use std::time::{Duration, Instant};
use tokio::sync::Mutex;

const BASE_TTL: Duration = Duration::from_secs(120);
const COMPARISON_TTL: Duration = Duration::from_secs(60);
const REFRESH: &str = "현재 장비 조건으로 기준 매물을 다시 검색해 주세요.";

#[derive(Clone, Debug, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
struct CraftUpsideCandidateInput {
    id: String,
    template_en: String,
    scope: String,
    min_value: f64,
    stat_id: Option<String>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CraftUpsideRequest {
    base_request: TradeSearchRequest,
    expected_base_fingerprint: String,
    candidate: CraftUpsideCandidateInput,
}

#[derive(Clone, Default, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CraftUpsideOutcome {
    ok: bool,
    cached: bool,
    candidate_id: String,
    base_fingerprint: Option<String>,
    resolved_stat_id: Option<String>,
    query_id: Option<String>,
    trade_url: Option<String>,
    total: u64,
    listings: Vec<TradeListingItem>,
    checked_at_unix: Option<u64>,
    rate_limit_wait_secs: Option<u64>,
    error: Option<String>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct CandidateSet {
    game: String,
    league: String,
    eligible: bool,
    base_type_en: Option<String>,
    candidates: Vec<CraftUpsideCandidateInput>,
    #[serde(default)]
    all_candidates: Vec<CraftUpsideCandidateInput>,
}

impl CandidateSet {
    fn valid_for(&self, game: &str, league: &str) -> bool {
        if self.game != game
            || self.league != league
            || self.candidates.len() > 3
            || self.all_candidates.len() > 24
            || self.eligible != !self.candidates.is_empty()
        {
            return false;
        }
        if !self.eligible {
            return self.all_candidates.is_empty();
        }
        if self
            .base_type_en
            .as_deref()
            .is_none_or(|s| s.trim().is_empty())
        {
            return false;
        }
        // An ID may occur once in each list, with identical trade inputs.
        let mut seen = HashMap::new();
        for (source, list) in [&self.candidates, &self.all_candidates]
            .into_iter()
            .enumerate()
        {
            for candidate in list {
                if candidate.id.trim().is_empty() {
                    return false;
                }
                if let Some((previous, other)) = seen.insert(&candidate.id, (source, candidate)) {
                    if previous == source || other != candidate {
                        return false;
                    }
                }
            }
        }
        true
    }
}

pub(super) struct Baseline {
    request: TradeSearchRequest,
    prepared: PreparedSearch,
    fetched: Instant,
    results: HashMap<String, (Instant, CraftUpsideOutcome)>,
}

#[derive(Default)]
pub(super) struct CraftCache {
    // Keep a few in-flight captures separate so a late response for A cannot approve B.
    offers: Mutex<VecDeque<(String, CandidateSet)>>,
    pub(super) baseline: Mutex<Option<Baseline>>,
}

impl CraftUpsideCandidateInput {
    fn exact_stat(&self, index: &TradeStatIndex) -> Result<String, &'static str> {
        let (key, local) = normalize_stat_template(&self.template_en);
        if self.scope != "explicit"
            || local
            || key.matches('#').count() != 1
            || !self.min_value.is_finite()
            || self.min_value <= 0.0
        {
            return Err("단일 일반 옵션의 양수 하한만 비교할 수 있습니다.");
        }
        // The supported jewellery targets are global. Never accept pseudo, local,
        // scope substitutions, or a supplied ID that bypasses template resolution.
        let mut ids = index
            .by_scope_key
            .get(&(self.scope.clone(), key))
            .into_iter()
            .flatten()
            .filter(|id| id.starts_with("explicit.") && !index.by_id[*id].is_local);
        let id = ids
            .next()
            .ok_or("거래소에 일치하는 일반 옵션이 없습니다.")?;
        if ids.any(|other| other != id) || self.stat_id.as_ref().is_some_and(|s| s != id) {
            return Err("거래소 옵션 ID를 하나로 확정할 수 없습니다.");
        }
        Ok(id.clone())
    }
}

impl Baseline {
    pub(super) fn from_search(
        req: &TradeSearchRequest,
        prepared: PreparedSearch,
        outcome: &TradeSearchOutcome,
    ) -> Option<Self> {
        let comparable = req.game == "poe2"
            && req.rarity == "rare"
            && req.lock_base
            && req.corrupted == "uncorrupted"
            && !req.allow_unmapped_broad_search
            && !req.selected_mods.is_empty()
            && outcome.ok
            && !outcome.listings.is_empty()
            && outcome.matched_mod_count == req.selected_mods.len()
            && outcome.unmapped_mods.is_empty()
            && outcome.query_fingerprint.is_some()
            && outcome.query_fingerprint == prepared.outcome.query_fingerprint;
        comparable.then(|| Self {
            request: req.clone(),
            prepared,
            fetched: Instant::now(),
            results: HashMap::new(),
        })
    }

    fn compare_query(
        &self,
        request: &CraftUpsideRequest,
        offers: &CandidateSet,
    ) -> Result<(PreparedSearch, String), &'static str> {
        let input = &request.candidate;
        let original = &self.prepared;
        if self.fetched.elapsed() >= BASE_TTL
            || self.request != request.base_request
            || original.outcome.query_fingerprint.as_ref()
                != Some(&request.expected_base_fingerprint)
        {
            return Err(REFRESH);
        }
        if !offers.eligible
            || offers.game != self.request.game
            || offers.league != self.request.league
            || offers
                .base_type_en
                .as_deref()
                .is_none_or(|base| original.body["query"]["type"] != base)
            || !(offers.candidates.contains(input) || offers.all_candidates.contains(input))
        {
            return Err("현재 아이템의 검증된 접사 후보를 다시 불러와 주세요.");
        }
        let id = input.exact_stat(&original.stat_index)?;
        let mut target = original.clone();
        let filters = target
            .body
            .pointer_mut("/query/stats/0/filters")
            .and_then(Value::as_array_mut)
            .ok_or(REFRESH)?;
        let overlaps = original.normalized.as_ref().is_some_and(|item| {
            item.lines.iter().any(|line| {
                line.stat_id.as_ref() == Some(&id)
                    || line.template_en.as_ref().is_some_and(|template| {
                        normalize_stat_template(template)
                            == normalize_stat_template(&input.template_en)
                    })
            })
        });
        if overlaps || filters.iter().any(|filter| filter["id"] == id) {
            return Err("이미 적용된 옵션은 중복 비교할 수 없습니다.");
        }
        filters.push(json!({ "id": id, "value": { "min": input.min_value } }));
        target.outcome.query_fingerprint = Some(query_fingerprint(&self.request, &target.body));
        Ok((target, id))
    }
}

impl TradeClient {
    pub async fn get_craft_candidates(
        &self,
        api: &OverlayApiClient,
        game: &str,
        league: &str,
        raw: &str,
        lang: &str,
    ) -> Result<Value, String> {
        let body = api.fetch_craft_candidates(game, league, raw, lang).await?;
        let mut offers = self.craft.offers.lock().await;
        offers.retain(|(item, previous)| {
            item != raw || previous.game != game || previous.league != league
        });
        let set: CandidateSet = serde_json::from_value(body.clone())
            .map_err(|_| "접사 후보 응답 형식이 잘못되었습니다.")?;
        if !set.valid_for(game, league) {
            return Err("현재 장비에 맞는 접사 후보 응답이 아닙니다.".into());
        }
        if set.eligible {
            offers.push_front((raw.to_owned(), set));
            offers.truncate(4);
        }
        Ok(body)
    }

    pub async fn search_trade_craft_upside(
        &self,
        request: &CraftUpsideRequest,
    ) -> CraftUpsideOutcome {
        let fail = |error: &str| CraftUpsideOutcome {
            candidate_id: request.candidate.id.clone(),
            error: Some(error.to_owned()),
            ..Default::default()
        };
        // Serialize comparison clicks. The per-baseline cache is dropped on a new search.
        let mut guard = self.craft.baseline.lock().await;
        let Some(base) = guard.as_mut() else {
            return fail(REFRESH);
        };
        let (target, stat) = {
            let offers = self.craft.offers.lock().await;
            let Some((_, set)) = offers.iter().find(|(item, set)| {
                item == &base.request.raw
                    && set.game == base.request.game
                    && set.league == base.request.league
            }) else {
                return fail("현재 아이템의 접사 후보를 다시 불러와 주세요.");
            };
            match base.compare_query(request, set) {
                Ok(query) => query,
                Err(reason) => return fail(reason),
            }
        };
        // Include the verified minimum in the cache identity in case the pool changes.
        let Some(key) = target.outcome.query_fingerprint.as_ref() else {
            return fail(REFRESH);
        };
        if let Some((time, result)) = base.results.get(key) {
            if time.elapsed() < COMPARISON_TTL && result.candidate_id == request.candidate.id {
                return CraftUpsideOutcome {
                    cached: true,
                    ..result.clone()
                };
            }
        }
        // execute_search checks both shared endpoint budgets under the request lock.
        let outcome = self.execute_search(&base.request, &target).await;
        if base.fetched.elapsed() >= BASE_TTL {
            return fail(REFRESH);
        }
        let result = CraftUpsideOutcome {
            ok: outcome.ok,
            cached: false,
            candidate_id: request.candidate.id.clone(),
            base_fingerprint: Some(request.expected_base_fingerprint.clone()),
            resolved_stat_id: Some(stat),
            query_id: outcome.query_id,
            trade_url: outcome.trade_url,
            total: outcome.total,
            listings: outcome.listings,
            checked_at_unix: outcome.checked_at_unix,
            rate_limit_wait_secs: outcome.rate_limit_wait_secs,
            error: outcome.error,
        };
        if result.ok {
            base.results
                .insert(key.clone(), (Instant::now(), result.clone()));
        }
        result
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::trade_client::{parse_listings, TradeEndpoint};
    use reqwest::{header::HeaderMap, StatusCode};
    use std::sync::Arc;

    fn offer_body() -> Value {
        json!({
            "game":"poe2", "league":"Standard", "eligible":true, "baseTypeEn":"Ruby Ring",
            "candidates":[{
                "id":"ChaosResist6", "scope":"explicit", "minValue":24,
                "templateEn":"+#% to Chaos Resistance", "statId":null
            }]
        })
    }

    fn offer() -> CandidateSet {
        serde_json::from_value(offer_body()).unwrap()
    }

    fn expanded_offer() -> CandidateSet {
        let mut body = offer_body();
        body["allCandidates"] = json!([body["candidates"][0], {
            "id":"FireResist6", "scope":"explicit", "minValue":30,
            "templateEn":"+#% to Fire Resistance", "statId":null
        }]);
        serde_json::from_value(body).unwrap()
    }

    #[test]
    fn legacy_and_expanded_candidate_limits_are_independent() {
        let legacy = offer();
        assert!(legacy.valid_for("poe2", "Standard"));
        assert!(legacy.all_candidates.is_empty());
        let mut set = expanded_offer();
        for i in 2..24 {
            set.all_candidates.push(CraftUpsideCandidateInput {
                id: format!("mod{i}"),
                ..set.candidates[0].clone()
            });
        }
        assert!(set.valid_for("poe2", "Standard"));
        set.all_candidates.push(CraftUpsideCandidateInput {
            id: "excess".into(),
            ..set.candidates[0].clone()
        });
        assert!(!set.valid_for("poe2", "Standard"));
        set.candidates = set.all_candidates[..4].to_vec();
        set.all_candidates.clear();
        assert!(!set.valid_for("poe2", "Standard"));
    }

    #[test]
    fn inconsistent_candidate_sets_are_rejected() {
        let mut set = expanded_offer();
        set.all_candidates[0].min_value += 1.0;
        assert!(!set.valid_for("poe2", "Standard"));
        let mut set = expanded_offer();
        set.all_candidates.push(set.all_candidates[1].clone());
        assert!(!set.valid_for("poe2", "Standard"));
        let mut set = expanded_offer();
        set.candidates.clear();
        assert!(!set.valid_for("poe2", "Standard"));
        set.eligible = false;
        assert!(!set.valid_for("poe2", "Standard"));
        set.all_candidates.clear();
        assert!(set.valid_for("poe2", "Standard"));
    }

    fn index(entries: Value) -> TradeStatIndex {
        TradeStatIndex::from_ggg_json(&json!({"result":[
            {"id":"explicit", "entries":entries},
            {"id":"pseudo", "entries":[{"id":"pseudo.chaos","text":"#% to Chaos Resistance"}]}
        ]}))
        .unwrap()
    }

    #[test]
    fn no_scope_fallback_or_ambiguous_target() {
        let mut candidate = offer().candidates.remove(0);
        let local_only = index(json!([
            {"id":"explicit.loc", "text":"#% to Chaos Resistance (Local)"}
        ]));
        assert!(candidate.exact_stat(&local_only).is_err());
        let ambiguous = index(json!([
            {"id":"explicit.one", "text":"#% to Chaos Resistance"},
            {"id":"explicit.two", "text":"#% to Chaos Resistance"}
        ]));
        candidate.stat_id = Some("explicit.one".into());
        assert!(candidate.exact_stat(&ambiguous).is_err());
        let exact = index(json!([{"id":"explicit.chaos","text":"#% to Chaos Resistance"}]));
        assert!(candidate.exact_stat(&exact).is_err());
        candidate.stat_id = None;
        assert_eq!(candidate.exact_stat(&exact).unwrap(), "explicit.chaos");
        candidate.min_value = -1.0;
        assert!(candidate.exact_stat(&exact).is_err());
    }

    #[tokio::test]
    async fn only_verified_addition_can_extend_the_recent_baseline() {
        let client = TradeClient::new().unwrap();
        let api = OverlayApiClient::new("http://127.0.0.1".into()).unwrap();
        let catalog = index(json!([
            {"id":"explicit.life","text":"# to maximum Life"},
            {"id":"explicit.fire","text":"#% to Fire Resistance"},
            {"id":"explicit.chaos","text":"#% to Chaos Resistance"}
        ]));
        client
            .stats_cache
            .lock()
            .await
            .insert("poe2".into(), Arc::new(catalog));
        let base: TradeSearchRequest = serde_json::from_value(json!({
            "game":"poe2", "lang":"en", "league":"Standard", "category":"ring",
            "raw":"Item Class: Rings\nRarity: Rare\nDeath Knot\nRuby Ring",
            "rarity":"rare", "baseHint":"Ruby Ring", "lockBase":true,
            "minIlvl":82, "onlineMode":"securable", "corrupted":"uncorrupted",
            "selectedMods":[{"scope":"explicit", "text":"+37 to maximum Life",
                             "rawLine":"+37 to maximum Life", "minValue":35}]
        }))
        .unwrap();
        let prepared = client.prepare_search(&api, &base).await.unwrap();
        let mut completed = prepared.outcome.clone();
        completed.ok = true;
        completed.listings = parse_listings(
            &json!({"result":[{
                "listing":{"price":{"currency":"exalted","amount":20}}
            }]}),
            true,
        )
        .unwrap();
        let mut request = CraftUpsideRequest {
            base_request: base.clone(),
            expected_base_fingerprint: completed.query_fingerprint.clone().unwrap(),
            candidate: offer().candidates.remove(0),
        };
        let mut broad = base.clone();
        broad.allow_unmapped_broad_search = true;
        assert!(Baseline::from_search(&broad, prepared.clone(), &completed).is_none());
        let mut partial = completed.clone();
        partial.unmapped_mods.push("unverified".into());
        assert!(Baseline::from_search(&base, prepared.clone(), &partial).is_none());
        *client.craft.baseline.lock().await =
            Baseline::from_search(&base, prepared.clone(), &completed);
        assert!(!client.search_trade_craft_upside(&request).await.ok);
        let target_key;
        {
            let mut guard = client.craft.baseline.lock().await;
            let saved = guard.as_mut().unwrap();
            let (query, id) = saved.compare_query(&request, &offer()).unwrap();
            let mut expected = prepared.body.clone();
            expected["query"]["stats"][0]["filters"]
                .as_array_mut()
                .unwrap()
                .push(json!({"id":"explicit.chaos","value":{"min":24.0}}));
            assert_eq!(query.body, expected);
            assert_ne!(query.outcome.query_fingerprint, completed.query_fingerprint);
            target_key = query.outcome.query_fingerprint.unwrap();
            assert_eq!(id, "explicit.chaos");
            assert_eq!(saved.prepared.body, prepared.body);
            let expanded = expanded_offer();
            request.candidate = expanded.all_candidates[1].clone();
            assert!(saved.compare_query(&request, &offer()).is_err());
            let (extra, stat) = saved.compare_query(&request, &expanded).unwrap();
            assert_eq!(stat, "explicit.fire");
            assert_eq!(
                extra.body["query"]["stats"][0]["filters"][1],
                json!({"id":"explicit.fire","value":{"min":30.0}})
            );
            request.candidate.min_value -= 1.0;
            assert!(saved.compare_query(&request, &expanded).is_err());
            request.candidate = expanded.all_candidates[1].clone();
            request.candidate.id = "unknown".into();
            assert!(saved.compare_query(&request, &expanded).is_err());
            let mut overlap = offer();
            overlap.candidates[0].template_en = "+# to maximum Life".into();
            request.candidate = overlap.candidates[0].clone();
            assert!(saved.compare_query(&request, &overlap).is_err());
            request.candidate = offer().candidates.remove(0);
            request.candidate.min_value = 23.0;
            assert!(saved.compare_query(&request, &offer()).is_err());
            request.candidate.min_value = 24.0;
            request.base_request.raw.push('!');
            assert!(saved.compare_query(&request, &offer()).is_err());
            request.base_request = base.clone();
            request.expected_base_fingerprint.clear();
            assert!(saved.compare_query(&request, &offer()).is_err());
            request.expected_base_fingerprint = completed.query_fingerprint.unwrap();
            saved.results.insert(
                target_key.clone(),
                (
                    Instant::now(),
                    CraftUpsideOutcome {
                        ok: true,
                        candidate_id: request.candidate.id.clone(),
                        resolved_stat_id: Some(id),
                        query_id: Some("previous".into()),
                        ..Default::default()
                    },
                ),
            );
        }
        // Search has available budget, but a fetch cooldown must block both requests.
        let mut headers = HeaderMap::new();
        headers.insert("x-rate-limit-policy", "search".parse().unwrap());
        client.rate_limit.lock().await.update_from_headers(
            TradeEndpoint::Search,
            &headers,
            StatusCode::OK,
        );
        headers.insert("x-rate-limit-policy", "fetch".parse().unwrap());
        headers.insert("retry-after", "240".parse().unwrap());
        client.rate_limit.lock().await.update_from_headers(
            TradeEndpoint::Fetch,
            &headers,
            StatusCode::TOO_MANY_REQUESTS,
        );
        client
            .craft
            .offers
            .lock()
            .await
            .push_front((base.raw.clone(), offer()));
        let cached = client.search_trade_craft_upside(&request).await;
        assert!(cached.ok && cached.cached);
        assert_eq!(cached.query_id.as_deref(), Some("previous"));
        {
            let mut guard = client.craft.baseline.lock().await;
            guard
                .as_mut()
                .unwrap()
                .results
                .get_mut(&target_key)
                .unwrap()
                .0 -= COMPARISON_TTL;
        }
        let blocked = client.search_trade_craft_upside(&request).await;
        assert!(!blocked.ok && !blocked.cached);
        assert!(blocked.rate_limit_wait_secs.is_some_and(|wait| wait > 120));
        assert!(blocked.query_id.is_none() && blocked.checked_at_unix.is_none());
        client.craft.baseline.lock().await.as_mut().unwrap().fetched -= BASE_TTL;
        let expired = client.search_trade_craft_upside(&request).await;
        assert_eq!(expired.error.as_deref(), Some(REFRESH));
    }
}
