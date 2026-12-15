// 사용자 PC 로컬 전용 공식 PoE 1/2 거래소 직접 검색 클라이언트:
// - GGG 공식 `/api/trade2/data/stats` (PoE 1: `/api/trade/data/stats`) 카탈로그를 로컬 캐시(24h)
// - `X-Rate-Limit-Ip` · `X-Rate-Limit-Ip-State` · `Retry-After` 헤더를 엄격히 파싱·준수해 429 차단을 예방
// - 체크된 옵션·슬라이더 최소값·타락·iLvl·베이스/카테고리로 공식 거래소 검색(POST) + 상위 10건 실매물 조회(GET)
// - 서버(pobagent.com)는 GGG 거래소 API를 호출하지 않고 한글 사전 정규화(/api/overlay/trade-normalize)만 보조

pub mod craft;

use crate::api_client::{OverlayApiClient, TradeNormalizeLine, TradeNormalizeResponse};
use reqwest::header::{HeaderMap, ACCEPT, CONTENT_TYPE, USER_AGENT};
use reqwest::{Client, StatusCode};
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashMap};
use std::fs;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use tokio::sync::Mutex;

const TRADE_USER_AGENT: &str = "OAuth pobagent-desktop/0.1.0 (contact: pobagent@gmail.com)";
const STATS_CACHE_TTL_SECS: u64 = 24 * 3600;
const MAX_FETCH_LISTINGS: usize = 10;

#[derive(Debug, Clone, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct TradeModFilterInput {
    pub raw_line: String,
    pub text: String,
    pub scope: String,
    /// 원문의 scope는 정규화에 유지하고 분열 옵션만 일반 옵션으로 검색할 수 있다.
    #[serde(default)]
    pub search_scope: Option<String>,
    pub min_value: Option<f64>,
}

#[derive(Debug, Clone, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct TradeSearchRequest {
    pub game: String,
    pub lang: String,
    pub league: String,
    pub raw: String,
    pub rarity: String,
    pub category: String,
    pub name_hint: Option<String>,
    pub base_hint: Option<String>,
    pub lock_base: bool,
    pub corrupted: String,
    pub min_ilvl: Option<u32>,
    pub online_mode: String,
    pub selected_mods: Vec<TradeModFilterInput>,
    #[serde(default)]
    pub allow_unmapped_broad_search: bool,
    #[serde(default)]
    pub equipment_filters: HashMap<String, f64>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TradeListingItem {
    pub price_amount: f64,
    pub price_currency: String,
    pub indexed_at: Option<String>,
    pub account_name: Option<String>,
    pub item_level: Option<u32>,
    pub corrupted: bool,
    pub instant_buyout: bool,
    pub item_name: Option<String>,
    pub base_type: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TradeSearchOutcome {
    pub ok: bool,
    pub query_fingerprint: Option<String>,
    pub checked_at_unix: Option<u64>,
    pub query_id: Option<String>,
    pub trade_url: Option<String>,
    pub total: u64,
    pub listings: Vec<TradeListingItem>,
    pub selected_mod_count: usize,
    pub matched_mod_count: usize,
    /// 같은 스탯 ID를 합친 후 거래소에 적용할 필터 수.
    pub mapped_count: usize,
    pub unmapped_mods: Vec<String>,
    pub blocked_all_unmapped: bool,
    pub rate_limit_wait_secs: Option<u64>,
    pub error: Option<String>,
}

impl TradeSearchOutcome {
    fn for_request(req: &TradeSearchRequest) -> Self {
        Self {
            ok: false,
            query_fingerprint: None,
            checked_at_unix: None,
            query_id: None,
            trade_url: None,
            total: 0,
            listings: Vec::new(),
            selected_mod_count: req.selected_mods.len(),
            matched_mod_count: 0,
            mapped_count: 0,
            unmapped_mods: Vec::new(),
            blocked_all_unmapped: false,
            rate_limit_wait_secs: None,
            error: None,
        }
    }

    fn fail(mut self, failure: TradeFailure) -> Self {
        self.ok = false;
        self.error = Some(failure.message);
        self.rate_limit_wait_secs = failure.wait_secs;
        self
    }
}

#[derive(Debug)]
struct TradeFailure {
    message: String,
    wait_secs: Option<u64>,
}

impl From<String> for TradeFailure {
    fn from(message: String) -> Self {
        Self {
            message,
            wait_secs: None,
        }
    }
}

impl From<&str> for TradeFailure {
    fn from(message: &str) -> Self {
        message.to_owned().into()
    }
}

#[derive(Debug, Clone)]
struct PreparedSearch {
    body: Value,
    stat_index: Arc<TradeStatIndex>,
    normalized: Option<TradeNormalizeResponse>,
    outcome: TradeSearchOutcome,
}

fn unix_now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .expect("system clock predates the Unix epoch")
        .as_secs()
}

fn query_fingerprint(req: &TradeSearchRequest, body: &Value) -> String {
    // 원문이나 UI 언어와 무관하게 거래소에 실제 적용되는 조건만 식별한다.
    let mut wire = json!({"game":req.game, "league":req.league.trim(), "body":body});
    wire.sort_all_objects();
    // The order of the merged AND filters is irrelevant to a price comparison.
    if let Some(filters) = wire
        .pointer_mut("/body/query/stats/0/filters")
        .and_then(Value::as_array_mut)
    {
        filters.sort_unstable_by(|a, b| a["id"].as_str().cmp(&b["id"].as_str()));
    }
    format!("{:x}", Sha256::digest(wire.to_string().as_bytes()))
}

#[derive(Debug, Clone)]
struct StatEntry {
    key: String,
    is_local: bool,
}

impl StatEntry {
    fn matches_template(&self, template: &str) -> bool {
        let (key, local) = normalize_stat_template(template);
        key == self.key
            && (!local || self.is_local)
            && !(self.is_local
                && template
                    .trim_end()
                    .to_ascii_lowercase()
                    .ends_with("(global)"))
    }
}

#[derive(Debug, Default)]
pub struct TradeStatIndex {
    /// `(scope, normalized_template_key) -> candidates`
    by_scope_key: HashMap<(String, String), Vec<String>>,
    by_id: HashMap<String, StatEntry>,
}

impl TradeStatIndex {
    pub fn from_ggg_json(val: &Value) -> Result<Self, String> {
        let groups = val
            .get("result")
            .and_then(|v| v.as_array())
            .ok_or("GGG 거래소 스탯 카탈로그 형식이 올바르지 않습니다.")?;
        let mut index = Self::default();
        for grp in groups {
            let Some(scope) = grp.get("id").and_then(|v| v.as_str()) else {
                continue;
            };
            let scope_norm = scope.trim().to_ascii_lowercase();
            let Some(entries) = grp.get("entries").and_then(|v| v.as_array()) else {
                continue;
            };
            for entry in entries {
                let Some(id) = entry.get("id").and_then(|v| v.as_str()) else {
                    continue;
                };
                let Some(text) = entry.get("text").and_then(|v| v.as_str()) else {
                    continue;
                };
                let (key, is_local) = normalize_stat_template(text);
                if key.is_empty() || !id.split_once('.').is_some_and(|(sc, _)| sc == scope_norm) {
                    continue;
                }
                index
                    .by_scope_key
                    .entry((scope_norm.clone(), key.clone()))
                    .or_default()
                    .push(id.to_owned());
                index
                    .by_id
                    .insert(id.to_owned(), StatEntry { key, is_local });
            }
        }
        if index.by_scope_key.is_empty() {
            return Err("GGG 거래소 스탯 카탈로그가 비어 있습니다.".into());
        }
        Ok(index)
    }

    pub fn resolve(
        &self,
        template_en: &str,
        scope: &str,
        prefer_local: bool,
        is_weapon: bool,
    ) -> Option<String> {
        let (base_key, explicit_local) = normalize_stat_template(template_en);
        if base_key.is_empty() {
            return None;
        }
        let explicit_global = template_en
            .trim_end()
            .to_ascii_lowercase()
            .ends_with("(global)");
        let want_local = explicit_local || (prefer_local && !explicit_global);

        // 분열 등 원래 스코프의 카탈로그 항목을 먼저 사용한다.
        let scope_lower = scope.trim().to_ascii_lowercase();
        let scopes: &[&str] = match scope_lower.as_str() {
            "implicit" => &["implicit", "explicit"],
            "enchant" => &["enchant", "implicit", "explicit"],
            "rune" => &["rune", "explicit"],
            "desecrated" => &["desecrated", "explicit"],
            "crafted" => &["crafted", "explicit"],
            "fractured" => &["fractured"],
            _ => &["explicit"],
        };

        // 키 후보: 기본 정규화 키 + 비무기 부위의 "adds # to # ... damage" ↔ "... to attacks" 보완
        let mut keys: Vec<String> = vec![base_key.clone()];
        if !is_weapon && base_key.starts_with("adds # to # ") && base_key.ends_with(" damage") {
            keys.push(format!("{base_key} to attacks"));
        }
        if !is_weapon
            && base_key.starts_with("adds # to # ")
            && base_key.ends_with(" damage to attacks")
        {
            keys.push(base_key.trim_end_matches(" to attacks").to_owned());
        }

        for sc in scopes {
            for k in &keys {
                if let Some(candidates) = self.by_scope_key.get(&(sc.to_string(), k.clone())) {
                    let mut preferred = candidates
                        .iter()
                        .filter(|id| self.by_id[*id].is_local == want_local);
                    if let Some(found) = preferred.next() {
                        return preferred.all(|id| id == found).then(|| found.clone());
                    }
                    // 일부 무기 스탯은 카탈로그에 (Local) 표기가 없다.
                    if !explicit_local && !explicit_global && candidates.len() == 1 {
                        return Some(candidates[0].clone());
                    }
                }
            }
        }
        None
    }
}

/// 영문 모드/템플릿 문자열을 GGG `data/stats` 매칭용 정규화 키와 `(Local)` 여부로 변환한다.
pub fn normalize_stat_template(raw: &str) -> (String, bool) {
    let mut s = raw.trim().to_string();
    let lower_init = s.to_ascii_lowercase();
    let is_local = lower_init.ends_with("(local)");
    if is_local {
        let new_len = s.len().saturating_sub("(local)".len());
        s.truncate(new_len);
        s = s.trim().to_string();
    } else if lower_init.ends_with("(global)") {
        let new_len = s.len().saturating_sub("(global)".len());
        s.truncate(new_len);
        s = s.trim().to_string();
    }

    // 숫자를 `#`로 치환하되 부호 `+`는 정규화(`+#` -> `#`)해 GGG 스탯 키와 일치시킨다.
    let mut out = String::with_capacity(s.len());
    let chars: Vec<char> = s.chars().collect();
    let mut i = 0usize;
    while i < chars.len() {
        let ch = chars[i];
        // 숫자 앞 부호만 제거한다. 10-20 및 #-#의 구분자는 아래에서 변환한다.
        if (ch == '+' || (ch == '-' && !out.ends_with('#')))
            && i + 1 < chars.len()
            && (chars[i + 1] == '#' || chars[i + 1].is_ascii_digit())
        {
            i += 1;
            continue;
        }
        if ch.is_ascii_digit() {
            i += 1;
            while i < chars.len()
                && (chars[i].is_ascii_digit()
                    || (matches!(chars[i], '.' | ',')
                        && chars.get(i + 1).is_some_and(char::is_ascii_digit)))
            {
                i += 1;
            }
            out.push('#');
            continue;
        }
        if ch.is_whitespace() {
            if !out.ends_with(' ') {
                out.push(' ');
            }
        } else {
            out.push(ch.to_ascii_lowercase());
        }
        i += 1;
    }

    let collapsed = out
        .replace("#-#", "# to #")
        .replace("#–#", "# to #")
        .replace("#~#", "# to #")
        .replace("# - #", "# to #")
        .replace("# – #", "# to #")
        .replace("# ~ #", "# to #")
        .trim()
        .to_string();
    (collapsed, is_local)
}

#[derive(Clone, Copy, Debug, Eq, Hash, PartialEq)]
enum TradeEndpoint {
    Stats,
    Search,
    Fetch,
}

#[derive(Debug, Default)]
struct RateLimitState {
    // 서로 다른 정책의 예산은 독립적으로 유지한다. 정책이 아직 없을 때는 보수적으로 모두 확인한다.
    policies: HashMap<TradeEndpoint, String>,
    cooldowns: HashMap<String, (Instant, u64)>,
}

impl RateLimitState {
    fn check_wait_secs(&self, endpoint: TradeEndpoint) -> Option<u64> {
        let policy = self.policies.get(&endpoint);
        self.cooldowns
            .iter()
            .filter(|(name, _)| name.is_empty() || policy.is_none_or(|known| known == *name))
            .map(|(_, (start, secs))| secs.saturating_sub(start.elapsed().as_secs()))
            .filter(|&secs| secs > 0)
            .max()
    }

    fn check(&self, endpoint: TradeEndpoint) -> Result<(), TradeFailure> {
        if let Some(secs) = self.check_wait_secs(endpoint) {
            return Err(TradeFailure {
                message: format!(
                    "거래소 요청 제한을 보호 중입니다. {secs}초 후 다시 검색해 주세요."
                ),
                wait_secs: Some(secs),
            });
        }
        Ok(())
    }

    fn update_from_headers(
        &mut self,
        endpoint: TradeEndpoint,
        headers: &HeaderMap,
        status: StatusCode,
    ) {
        let value = |key: &str| {
            headers
                .get(key)
                .and_then(|v| v.to_str().ok())
                .unwrap_or("")
                .trim()
        };
        let policy = value("x-rate-limit-policy");
        if !policy.is_empty() {
            self.policies.insert(endpoint, policy.to_owned());
        }

        let mut wait = value("retry-after").parse::<u64>().unwrap_or(0);
        if status == StatusCode::TOO_MANY_REQUESTS && wait == 0 {
            wait = 15;
        }
        let rules = value("x-rate-limit-rules");
        let rules = if rules.is_empty() {
            "ip,account"
        } else {
            rules
        };
        for rule in rules.split(',') {
            let key = format!("x-rate-limit-{}", rule.trim().to_ascii_lowercase());
            let limit = value(&key);
            let state = value(&format!("{key}-state"));
            for (limits, current) in limit.split(',').zip(state.split(',')) {
                let (Some([max, period, _]), Some([hits, window, penalty])) =
                    (parse_rate_rule(limits), parse_rate_rule(current))
                else {
                    continue;
                };
                wait = wait.max(penalty);
                if max > 0 && period == window && hits >= max {
                    wait = wait.max(period);
                }
            }
        }
        if wait > 0 {
            let policy = self.policies.get(&endpoint).cloned().unwrap_or_default();
            let previous = self
                .cooldowns
                .get(&policy)
                .map(|(start, secs)| secs.saturating_sub(start.elapsed().as_secs()))
                .unwrap_or(0);
            self.cooldowns
                .insert(policy, (Instant::now(), previous.max(wait)));
        }
    }
}

fn parse_rate_rule(raw: &str) -> Option<[u64; 3]> {
    let mut parts = raw.split(':');
    let numbers = [
        parts.next()?.trim().parse().ok()?,
        parts.next()?.trim().parse().ok()?,
        parts.next()?.trim().parse().ok()?,
    ];
    parts.next().is_none().then_some(numbers)
}

fn trade_response(
    stage: &str,
    status: StatusCode,
    parsed: Option<Value>,
    wait_secs: Option<u64>,
) -> Result<Value, TradeFailure> {
    if !status.is_success() {
        let message = parsed
            .as_ref()
            .and_then(|body| body["error"]["message"].as_str())
            .unwrap_or("거래소 요청이 거부되었습니다.");
        let wait = wait_secs
            .map(|secs| format!(" {secs}초 후 다시 시도해 주세요."))
            .unwrap_or_default();
        return Err(TradeFailure {
            message: format!("{stage} 오류 (HTTP {status}): {message}{wait}"),
            wait_secs,
        });
    }
    parsed.ok_or_else(|| format!("{stage} 응답 형식이 올바르지 않습니다.").into())
}

/// 아이템 유형별 기본 스탯 필터(`quality`, `dps`, `pdps`, `edps`, `crit`, `aps`, `ar`, `ev`, `es`, `block`, `spirit`, `sockets`, `links`)를
/// PoE 2(`equipment_filters` / `type_filters`) 및 PoE 1(`weapon_filters` / `armour_filters` / `socket_filters` / `misc_filters`) 스키마에 맞게 배치한다.
fn apply_equipment_filters(
    game: &str,
    equipment_filters: &HashMap<String, f64>,
    type_filters: &mut Map<String, Value>,
    misc_filters: &mut Map<String, Value>,
    filters_root: &mut Map<String, Value>,
) {
    let mut equip_map = Map::new();
    let mut weapon_map = Map::new();
    let mut armour_map = Map::new();
    let mut socket_map = Map::new();

    for (raw_key, &val) in equipment_filters {
        if !val.is_finite() || val <= 0.0 {
            continue;
        }
        let min_obj = json!({ "min": val });
        if game == "poe2" {
            match raw_key.as_str() {
                "quality" => {
                    type_filters.insert("quality".into(), min_obj);
                }
                "dps" | "pdps" | "edps" | "damage" | "crit" | "aps" | "ar" | "ev" | "es"
                | "block" | "spirit" => {
                    equip_map.insert(raw_key.clone(), min_obj);
                }
                "sockets" => {
                    equip_map.insert("rune_sockets".into(), min_obj);
                }
                _ => {}
            }
        } else {
            match raw_key.as_str() {
                "quality" => {
                    misc_filters.insert("quality".into(), min_obj);
                }
                "dps" | "pdps" | "edps" | "damage" | "crit" | "aps" => {
                    weapon_map.insert(raw_key.clone(), min_obj);
                }
                "ar" | "ev" | "es" | "block" => {
                    armour_map.insert(raw_key.clone(), min_obj);
                }
                "sockets" | "links" => {
                    socket_map.insert(raw_key.clone(), min_obj);
                }
                _ => {}
            }
        }
    }

    if !equip_map.is_empty() {
        filters_root.insert(
            "equipment_filters".into(),
            json!({ "filters": Value::Object(equip_map) }),
        );
    }
    if !weapon_map.is_empty() {
        filters_root.insert(
            "weapon_filters".into(),
            json!({ "filters": Value::Object(weapon_map) }),
        );
    }
    if !armour_map.is_empty() {
        filters_root.insert(
            "armour_filters".into(),
            json!({ "filters": Value::Object(armour_map) }),
        );
    }
    if !socket_map.is_empty() {
        filters_root.insert(
            "socket_filters".into(),
            json!({ "filters": Value::Object(socket_map) }),
        );
    }
}

pub fn map_trade_category(
    game: &str,
    category: &str,
    item_class_en: Option<&str>,
) -> Option<&'static str> {
    if let Some(cls) = item_class_en.map(|s| s.trim().to_ascii_lowercase()) {
        match cls.as_str() {
            "one hand maces" => return Some("weapon.onemace"),
            "two hand maces" => return Some("weapon.twomace"),
            "one hand swords" | "thrusting one hand swords" => return Some("weapon.onesword"),
            "two hand swords" => return Some("weapon.twosword"),
            "one hand axes" => return Some("weapon.oneaxe"),
            "two hand axes" => return Some("weapon.twoaxe"),
            "talismans" if game == "poe2" => return Some("weapon.talisman"),
            _ => {}
        }
    }
    match category {
        "ring" => Some("accessory.ring"),
        "amulet" => Some("accessory.amulet"),
        "belt" => Some("accessory.belt"),
        "boots" => Some("armour.boots"),
        "gloves" => Some("armour.gloves"),
        "helmet" => Some("armour.helmet"),
        "body_armour" => Some("armour.chest"),
        "shield" => Some("armour.shield"),
        "quiver" => Some("armour.quiver"),
        "focus" if game == "poe2" => Some("armour.focus"),
        "buckler" if game == "poe2" => Some("armour.buckler"),
        "wand" => Some("weapon.wand"),
        "sceptre" => Some("weapon.sceptre"),
        "staff" => Some("weapon.staff"),
        "quarterstaff" => Some("weapon.warstaff"),
        "bow" => Some("weapon.bow"),
        "crossbow" if game == "poe2" => Some("weapon.crossbow"),
        "spear" if game == "poe2" => Some("weapon.spear"),
        "flail" if game == "poe2" => Some("weapon.flail"),
        "talisman" if game == "poe2" => Some("weapon.talisman"),
        "claw" => Some("weapon.claw"),
        "dagger" => Some("weapon.dagger"),
        "jewel" => Some("jewel"),
        "flask" => Some("flask"),
        "charm" if game == "poe2" => Some("flask.charm"),
        "rune" if game == "poe2" => Some("currency.rune"),
        "soul_core" if game == "poe2" => Some("currency.soulcore"),
        _ => None,
    }
}

fn is_weapon_category(category: &str) -> bool {
    matches!(
        category,
        "wand"
            | "quarterstaff"
            | "staff"
            | "sceptre"
            | "bow"
            | "crossbow"
            | "mace"
            | "sword"
            | "axe"
            | "spear"
            | "claw"
            | "dagger"
            | "flail"
            | "talisman"
            | "trap"
    )
}

fn is_armour_category(category: &str) -> bool {
    matches!(
        category,
        "boots" | "gloves" | "helmet" | "body_armour" | "shield" | "focus" | "buckler"
    )
}

fn should_prefer_local_stat(category: &str, template_en: &str) -> bool {
    let low = template_en.to_ascii_lowercase();
    if is_weapon_category(category) {
        return low.contains("attack speed")
            || low.contains("critical hit chance")
            || low.contains("critical strike chance")
            || low.contains("accuracy rating")
            || low.contains("physical damage")
            || low.contains("fire damage")
            || low.contains("cold damage")
            || low.contains("lightning damage")
            || low.contains("chaos damage");
    }
    if is_armour_category(category) {
        return low.contains("armour")
            || low.contains("evasion")
            || low.contains("energy shield")
            || low.contains("block");
    }
    false
}

fn percent_encode_segment(raw: &str) -> String {
    let mut out = String::with_capacity(raw.len() + 8);
    for b in raw.as_bytes() {
        match *b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(*b as char);
            }
            _ => {
                out.push_str(&format!("%{:02X}", b));
            }
        }
    }
    out
}

fn has_hangul(s: &str) -> bool {
    s.chars().any(|c| ('\u{AC00}'..='\u{D7A3}').contains(&c))
}

fn clean_mod_match_key(s: &str) -> String {
    // 고급 복사의 실제 수치와 일반 괄호는 보존하고, 바로 뒤의 롤 구간만 제거한다.
    let mut out = String::with_capacity(s.len());
    let mut rest = s;
    while let Some((before, after)) = rest.split_once('(') {
        out.push_str(before);
        if before.ends_with(|c: char| c.is_ascii_digit()) {
            if let Some((range, tail)) = after.split_once(')') {
                let unsigned = range.strip_prefix('-').unwrap_or(range);
                if let Some((low, high)) = unsigned.split_once(['-', '–']) {
                    if [low, high]
                        .iter()
                        .all(|v| v.replace(',', "").parse::<f64>().is_ok())
                    {
                        rest = tail;
                        continue;
                    }
                }
            }
        }
        out.push('(');
        rest = after;
    }
    out.push_str(rest);
    out.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn matching_line<'a>(
    sel: &TradeModFilterInput,
    lines: &'a [TradeNormalizeLine],
) -> Option<&'a TradeNormalizeLine> {
    let raw = sel.raw_line.split_whitespace().collect::<Vec<_>>();
    let text = clean_mod_match_key(&sel.text);
    let cleaned_raw = clean_mod_match_key(&sel.raw_line);
    let mut best: Option<&TradeNormalizeLine> = None;
    let mut best_score = 0;
    for line in lines {
        if line
            .scope
            .as_deref()
            .is_some_and(|scope| scope != sel.scope)
        {
            continue;
        }
        let score = if !raw.is_empty() && line.original.split_whitespace().eq(raw.iter().copied()) {
            2
        } else {
            let original = clean_mod_match_key(&line.original);
            if original.is_empty() || (original != cleaned_raw && original != text) {
                continue;
            }
            1
        };
        if score > best_score {
            best = Some(line);
            best_score = score;
        } else if score == best_score
            && best.is_some_and(|other| {
                other.stat_id != line.stat_id
                    || other.template_en != line.template_en
                    || other.english != line.english
            })
        {
            best = None;
        }
    }
    best
}

fn additive_stat(key: &str) -> bool {
    if let Some(damage) = key.strip_prefix("adds # to # ") {
        let damage = damage.strip_suffix(" to attacks").unwrap_or(damage);
        return matches!(
            damage,
            "physical damage" | "fire damage" | "cold damage" | "lightning damage" | "chaos damage"
        );
    }
    matches!(
        key,
        "#% increased physical damage"
            | "#% increased elemental damage"
            | "#% increased spell damage"
            | "#% increased fire damage"
            | "#% increased cold damage"
            | "#% increased lightning damage"
            | "# to maximum life"
            | "# to maximum mana"
            | "# to armour"
            | "# to evasion rating"
            | "# to maximum energy shield"
            | "# to energy shield"
            | "#% to fire resistance"
            | "#% to cold resistance"
            | "#% to lightning resistance"
            | "#% to chaos resistance"
            | "#% to all elemental resistances"
            | "# to strength"
            | "# to dexterity"
            | "# to intelligence"
            | "# to all attributes"
    )
}

struct MappedStat {
    id: String,
    additive: bool,
    minima: BTreeMap<String, f64>,
}

impl MappedStat {
    fn into_filter(self) -> Value {
        let mut filter = json!({ "id": self.id });
        if let Some(max) = self.minima.values().copied().reduce(f64::max) {
            let min =
                if self.additive && self.minima.len() > 1 && self.minima.values().all(|v| *v > 0.0)
                {
                    // UI에서 이미 비율을 적용한 하한이다. 소수 합산 오차만 제거한다.
                    (self.minima.values().sum::<f64>() * 1_000_000.0).round() / 1_000_000.0
                } else {
                    max
                };
            filter["value"] = json!({ "min": min });
        }
        filter
    }
}

impl TradeModFilterInput {
    fn effective_scope(&self) -> Option<&str> {
        match self.search_scope.as_deref() {
            None => Some(&self.scope),
            Some(scope) if scope == self.scope => Some(scope),
            Some("explicit") if self.scope == "fractured" => Some("explicit"),
            _ => None,
        }
    }
}

fn resolve_mod<'a>(
    req: &TradeSearchRequest,
    sel: &'a TradeModFilterInput,
    normalized: Option<&'a TradeNormalizeResponse>,
    index: &TradeStatIndex,
) -> Option<(String, Option<&'a str>)> {
    let scope = sel.effective_scope()?;
    // 정규화 사전은 검색 범위와 무관하게 원문의 분열 표기를 유지한다.
    let line = normalized.and_then(|n| matching_line(sel, &n.lines));
    let template = line
        .and_then(|l| {
            l.template_en
                .as_deref()
                .filter(|t| !t.trim().is_empty())
                .or(l.english.as_deref())
        })
        .or_else(|| (!has_hangul(&sel.text)).then_some(sel.text.as_str()));
    let official_id = line.and_then(|l| l.stat_id.as_deref());
    if scope == sel.scope {
        if let Some(id) = official_id.filter(|id| {
            id.split_once('.').is_some_and(|(sc, _)| sc == scope) && index.by_id.contains_key(*id)
        }) {
            return Some((id.to_owned(), template));
        }
    } else if let Some(id) = official_id.filter(|id| id.starts_with("fractured.")) {
        // 동일 접미사만으로 변환하지 않는다. 양쪽 사전에 같은 효과와 적용 부위가 있어야 한다.
        if let Some(source) = index.by_id.get(id) {
            if template.is_some_and(|text| !source.matches_template(text)) {
                return None;
            }
            let counterpart = id.replacen("fractured.", "explicit.", 1);
            let same_effect =
                |entry: &StatEntry| entry.key == source.key && entry.is_local == source.is_local;
            if index.by_id.get(&counterpart).is_some_and(same_effect) {
                return Some((counterpart, template));
            }
            let resolved = index.resolve(
                template?,
                scope,
                source.is_local,
                is_weapon_category(&req.category),
            )?;
            return same_effect(&index.by_id[&resolved]).then_some((resolved, template));
        }
    }
    let text = template?;
    let id = index.resolve(
        text,
        scope,
        should_prefer_local_stat(&req.category, text),
        is_weapon_category(&req.category),
    )?;
    Some((id, template))
}

fn build_stat_filters(
    req: &TradeSearchRequest,
    normalized: Option<&TradeNormalizeResponse>,
    index: &TradeStatIndex,
) -> (Vec<Value>, TradeSearchOutcome) {
    let mut mapped: Vec<MappedStat> = Vec::new();
    let mut outcome = TradeSearchOutcome::for_request(req);
    for sel in &req.selected_mods {
        let Some((id, template)) = resolve_mod(req, sel, normalized, index) else {
            outcome.unmapped_mods.push(sel.text.clone());
            continue;
        };
        outcome.matched_mod_count += 1;
        let entry = &index.by_id[&id];
        // 스코프 보완으로 같은 ID에 도달한 경우나 범위/단일 값이 섞인 경우는 합치지 않는다.
        let can_add = id
            .split_once('.')
            .is_some_and(|(scope, _)| Some(scope) == sel.effective_scope())
            && additive_stat(&entry.key)
            && normalize_stat_template(&sel.text).0.matches('#').count()
                == entry.key.matches('#').count()
            && template.is_none_or(|t| entry.matches_template(t));
        let stat = match mapped.iter_mut().find(|stat| stat.id == id) {
            Some(stat) => stat,
            None => {
                mapped.push(MappedStat {
                    id,
                    additive: can_add,
                    minima: BTreeMap::new(),
                });
                mapped.last_mut().unwrap()
            }
        };
        stat.additive &= can_add;
        if let Some(min) = sel.min_value.filter(|v| v.is_finite()) {
            let source = if sel.raw_line.trim().is_empty() {
                &sel.text
            } else {
                &sel.raw_line
            };
            stat.minima
                .entry(source.split_whitespace().collect::<Vec<_>>().join(" "))
                .and_modify(|prev| *prev = prev.max(min))
                .or_insert(min);
        }
    }
    let stat_filters: Vec<_> = mapped.into_iter().map(MappedStat::into_filter).collect();
    outcome.mapped_count = stat_filters.len();
    if !req.selected_mods.is_empty() && stat_filters.is_empty() && !req.allow_unmapped_broad_search
    {
        outcome.blocked_all_unmapped = true;
        outcome.error =
            Some("선택한 옵션을 하나도 매칭하지 못해 거래소 검색을 중단했습니다.".into());
    }
    (stat_filters, outcome)
}

fn needs_normalization(req: &TradeSearchRequest) -> bool {
    req.rarity == "magic"
        || has_hangul(&req.raw)
        || req
            .selected_mods
            .iter()
            .any(|m| has_hangul(&m.text) || has_hangul(&m.raw_line))
}

fn apply_item_filters(
    req: &TradeSearchRequest,
    normalized: Option<&TradeNormalizeResponse>,
    query: &mut Map<String, Value>,
    type_filters: &mut Map<String, Value>,
) -> Result<(), &'static str> {
    fn english(value: Option<&str>) -> Option<&str> {
        value
            .map(str::trim)
            .filter(|s| !s.is_empty() && !has_hangul(s))
    }

    let name = english(normalized.and_then(|n| n.name_en.as_deref()))
        .or_else(|| english(req.name_hint.as_deref()));
    let base = english(normalized.and_then(|n| n.base_type_en.as_deref())).or_else(|| {
        // 마법 아이템의 제목은 접사를 포함한다. 희귀/고유는 제목만 복사된 경우를 제외한다.
        let hint = english(req.base_hint.as_deref())?;
        match req.rarity.as_str() {
            "magic" => None,
            "rare" | "unique" if Some(hint) == name => None,
            _ => Some(hint),
        }
    });
    if req.rarity == "currency" {
        let kind = base
            .or(name)
            .ok_or("화폐 영문명을 매칭하지 못해 검색을 건너뛰었습니다.")?;
        query.insert("type".into(), json!(kind));
        return Ok(());
    }
    if req.lock_base && base.is_none() {
        return Err(if req.rarity == "rare" {
            "베이스 영문명을 매칭하지 못해 베이스 고정 검색을 건너뛰었습니다. '베이스 고정'을 해제해 같은 부위 전체로 검색해 보세요."
        } else {
            "베이스 영문명을 매칭하지 못해 베이스 고정 검색을 건너뛰었습니다. 아이템을 다시 복사해 주세요."
        });
    }
    if req.rarity == "unique" {
        let name = name.ok_or("고유 아이템 영문명을 매칭하지 못해 자동 검색을 건너뛰었습니다.")?;
        query.insert("name".into(), json!(name));
        if let Some(base) = base {
            query.insert("type".into(), json!(base));
        }
        return Ok(());
    }
    // 영문 희귀 장비는 서버 사전을 거치지 않으므로 양손/한손 구분은 원문에서 가져온다.
    let class = normalized
        .and_then(|n| n.item_class_en.as_deref())
        .or_else(|| req.raw.lines().next()?.strip_prefix("Item Class:"));
    let category = map_trade_category(&req.game, &req.category, class);
    if let Some(category) =
        category.filter(|_| !req.lock_base && (req.rarity == "rare" || base.is_none()))
    {
        type_filters.insert("category".into(), json!({ "option": category }));
    } else if let Some(base) = base {
        query.insert("type".into(), json!(base));
    } else {
        return Err("장비 분류와 베이스 영문명을 매칭하지 못해 검색을 건너뛰었습니다.");
    }
    let rarity = match req.rarity.as_str() {
        "rare" | "magic" | "normal" => req.rarity.as_str(),
        _ => "nonunique",
    };
    type_filters.insert("rarity".into(), json!({ "option": rarity }));
    Ok(())
}

pub struct TradeClient {
    craft: craft::CraftCache,
    http: Client,
    cache_dir: PathBuf,
    stats_cache: Mutex<HashMap<String, Arc<TradeStatIndex>>>,
    norm_cache: Mutex<HashMap<String, TradeNormalizeResponse>>,
    rate_limit: Mutex<RateLimitState>,
}

impl TradeClient {
    pub fn new() -> Result<Self, String> {
        let http = Client::builder()
            .timeout(Duration::from_secs(12))
            .connect_timeout(Duration::from_secs(5))
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .map_err(|e| format!("거래소 HTTP 클라이언트 초기화 실패: {e}"))?;
        let base = std::env::var_os("LOCALAPPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(std::env::temp_dir);
        let cache_dir = base.join("POB AGENT Overlay");
        Ok(Self {
            craft: craft::CraftCache::default(),
            http,
            cache_dir,
            stats_cache: Mutex::new(HashMap::new()),
            norm_cache: Mutex::new(HashMap::new()),
            rate_limit: Mutex::new(RateLimitState::default()),
        })
    }

    async fn get_stat_index(&self, game: &str) -> Result<Arc<TradeStatIndex>, TradeFailure> {
        let mut cache = self.stats_cache.lock().await;
        if let Some(existing) = cache.get(game) {
            return Ok(existing.clone());
        }

        let cache_file = self.cache_dir.join(format!("trade-stats-{game}.json"));
        if let Ok(meta) = fs::metadata(&cache_file) {
            if let Ok(modified) = meta.modified() {
                let age = SystemTime::now()
                    .duration_since(modified)
                    .unwrap_or(Duration::from_secs(STATS_CACHE_TTL_SECS + 1));
                if age.as_secs() < STATS_CACHE_TTL_SECS {
                    if let Ok(raw) = fs::read_to_string(&cache_file) {
                        if let Ok(val) = serde_json::from_str::<Value>(&raw) {
                            if let Ok(idx) = TradeStatIndex::from_ggg_json(&val) {
                                let arc = Arc::new(idx);
                                cache.insert(game.to_string(), arc.clone());
                                return Ok(arc);
                            }
                        }
                    }
                }
            }
        }

        let stats_url = if game == "poe2" {
            "https://www.pathofexile.com/api/trade2/data/stats"
        } else {
            "https://www.pathofexile.com/api/trade/data/stats"
        };
        let mut limits = self.rate_limit.lock().await;
        limits.check(TradeEndpoint::Stats)?;
        let resp = self
            .http
            .get(stats_url)
            .header(ACCEPT, "application/json")
            .header(USER_AGENT, TRADE_USER_AGENT)
            .send()
            .await
            .map_err(|e| format!("공식 거래소 옵션 사전 다운로드 실패: {e}"))?;
        let status = resp.status();
        limits.update_from_headers(TradeEndpoint::Stats, resp.headers(), status);
        let wait = limits.check_wait_secs(TradeEndpoint::Stats);
        let raw_text = resp
            .text()
            .await
            .map_err(|e| format!("옵션 사전 읽기 실패: {e}"))?;
        drop(limits);
        let val = trade_response(
            "거래소 옵션 사전 조회",
            status,
            serde_json::from_str(&raw_text).ok(),
            wait,
        )?;
        let idx = TradeStatIndex::from_ggg_json(&val)?;
        let _ = fs::create_dir_all(&self.cache_dir);
        let _ = fs::write(&cache_file, raw_text.as_bytes());
        let arc = Arc::new(idx);
        cache.insert(game.to_string(), arc.clone());
        Ok(arc)
    }

    async fn get_normalized(
        &self,
        api: &OverlayApiClient,
        game: &str,
        raw: &str,
    ) -> Option<TradeNormalizeResponse> {
        let key = format!("{game}:{}:{raw}", raw.len());
        {
            let guard = self.norm_cache.lock().await;
            if let Some(hit) = guard.get(&key) {
                return Some(hit.clone());
            }
        }
        let norm = api.normalize_trade_item(game, raw).await.ok()?;
        let mut guard = self.norm_cache.lock().await;
        if guard.len() >= 16 {
            guard.clear();
        }
        guard.insert(key, norm.clone());
        Some(norm)
    }

    pub async fn search_live(
        &self,
        api: &OverlayApiClient,
        req: &TradeSearchRequest,
    ) -> TradeSearchOutcome {
        // Replace the baseline in request order, even if normalization is slow.
        let mut baseline = self.craft.baseline.lock().await;
        *baseline = None;
        let prepared = match self.prepare_search(api, req).await {
            Ok(prepared) => prepared,
            Err(outcome) => return outcome,
        };
        let outcome = self.execute_search(req, &prepared).await;
        *baseline = craft::Baseline::from_search(req, prepared, &outcome);
        outcome
    }

    async fn prepare_search(
        &self,
        api: &OverlayApiClient,
        req: &TradeSearchRequest,
    ) -> Result<PreparedSearch, TradeSearchOutcome> {
        let failed = |error: TradeFailure| TradeSearchOutcome::for_request(req).fail(error);
        if req.game != "poe1" && req.game != "poe2" {
            return Err(failed("허용되지 않은 게임 식별자입니다.".into()));
        }
        if req.league.trim().is_empty() {
            return Err(failed(
                "활성 리그 정보를 불러오는 중입니다. 잠시 후 다시 시도해 주세요.".into(),
            ));
        }
        if req
            .selected_mods
            .iter()
            .any(|sel| sel.effective_scope().is_none())
        {
            return Err(failed("허용되지 않은 옵션 검색 범위입니다.".into()));
        }

        let normalized = if needs_normalization(req) {
            self.get_normalized(api, &req.game, &req.raw)
                .await
                .filter(|n| n.game == req.game)
        } else {
            None
        };

        let status_opt = match req.online_mode.as_str() {
            "securable" if req.game == "poe2" => "securable",
            "any" => "any",
            _ => "online",
        };
        let mut query = Map::new();
        query.insert("status".into(), json!({ "option": status_opt }));

        let mut type_filters = Map::new();
        let mut misc_filters = Map::new();

        // 분류나 베이스가 없는 요청은 공식 거래소에 접근하기 전에 차단한다.
        apply_item_filters(req, normalized.as_ref(), &mut query, &mut type_filters)
            .map_err(|message| failed(message.into()))?;
        let stat_index = self.get_stat_index(&req.game).await.map_err(failed)?;
        let (stat_filters, mut outcome) = build_stat_filters(req, normalized.as_ref(), &stat_index);
        if outcome.blocked_all_unmapped {
            return Err(outcome);
        }

        // PoE 2는 ilvl이 type_filters, PoE 1은 misc_filters에 위치한다.
        if let Some(min_ilvl) = req.min_ilvl {
            if min_ilvl > 0 {
                if req.game == "poe2" {
                    type_filters.insert("ilvl".into(), json!({ "min": min_ilvl }));
                } else {
                    misc_filters.insert("ilvl".into(), json!({ "min": min_ilvl }));
                }
            }
        }
        match req.corrupted.as_str() {
            "uncorrupted" => {
                misc_filters.insert("corrupted".into(), json!({ "option": "false" }));
            }
            "corrupted" => {
                misc_filters.insert("corrupted".into(), json!({ "option": "true" }));
            }
            _ => {}
        }

        let mut filters_root = Map::new();
        apply_equipment_filters(
            &req.game,
            &req.equipment_filters,
            &mut type_filters,
            &mut misc_filters,
            &mut filters_root,
        );
        if !type_filters.is_empty() {
            filters_root.insert(
                "type_filters".into(),
                json!({ "filters": Value::Object(type_filters) }),
            );
        }
        if !misc_filters.is_empty() {
            filters_root.insert(
                "misc_filters".into(),
                json!({ "filters": Value::Object(misc_filters) }),
            );
        }
        if !filters_root.is_empty() {
            query.insert("filters".into(), Value::Object(filters_root));
        }

        query.insert(
            "stats".into(),
            json!([{ "type": "and", "filters": stat_filters }]),
        );

        let body = json!({
            "query": Value::Object(query),
            "sort": { "price": "asc" }
        });
        outcome.query_fingerprint = Some(query_fingerprint(req, &body));
        Ok(PreparedSearch {
            body,
            stat_index,
            normalized,
            outcome,
        })
    }

    async fn execute_search(
        &self,
        req: &TradeSearchRequest,
        prepared: &PreparedSearch,
    ) -> TradeSearchOutcome {
        let mut outcome = prepared.outcome.clone();
        if let Err(failure) = self
            .search_and_fetch(req, &prepared.body, &mut outcome)
            .await
        {
            return outcome.fail(failure);
        }
        outcome.ok = true;
        outcome.checked_at_unix = Some(unix_now());
        outcome
    }

    async fn search_and_fetch(
        &self,
        req: &TradeSearchRequest,
        body: &Value,
        outcome: &mut TradeSearchOutcome,
    ) -> Result<(), TradeFailure> {
        let host = if req.lang == "ko" {
            "kr.pathofexile.com"
        } else {
            "www.pathofexile.com"
        };
        let encoded_league = percent_encode_segment(req.league.trim());
        let search_url = if req.game == "poe2" {
            format!("https://{host}/api/trade2/search/poe2/{encoded_league}")
        } else {
            format!("https://{host}/api/trade/search/{encoded_league}")
        };

        // 일반 검색과 비교 검색은 같은 예산을 쓴다. 요청 사이에 다른 호출이 끼어들지 않게 한다.
        let mut limits = self.rate_limit.lock().await;
        limits.check(TradeEndpoint::Search)?;
        limits.check(TradeEndpoint::Fetch)?;
        let resp = self
            .http
            .post(&search_url)
            .header(ACCEPT, "application/json")
            .header(CONTENT_TYPE, "application/json")
            .header(USER_AGENT, TRADE_USER_AGENT)
            .json(body)
            .send()
            .await
            .map_err(|e| format!("공식 거래소 검색 연결 실패: {e}"))?;
        let status = resp.status();
        limits.update_from_headers(TradeEndpoint::Search, resp.headers(), status);
        let search = trade_response(
            "거래소 검색",
            status,
            resp.json().await.ok(),
            limits.check_wait_secs(TradeEndpoint::Search),
        )?;
        let (qid, total, ids) = search_results(&search)?;
        outcome.query_id = Some(qid.to_string());
        outcome.total = total;
        outcome.trade_url = Some(if req.game == "poe2" {
            format!("https://{host}/trade2/search/poe2/{encoded_league}/{qid}")
        } else {
            format!("https://{host}/trade/search/{encoded_league}/{qid}")
        });
        if ids.is_empty() {
            return Ok(());
        }

        // 검색 응답이 공유 정책의 마지막 할당량을 소진했을 수도 있다.
        limits.check(TradeEndpoint::Fetch)?;
        let joined_ids = ids.join(",");
        let fetch_url = if req.game == "poe2" {
            format!("https://{host}/api/trade2/fetch/{joined_ids}?query={qid}&realm=poe2")
        } else {
            format!("https://{host}/api/trade/fetch/{joined_ids}?query={qid}")
        };
        let resp = self
            .http
            .get(&fetch_url)
            .header(ACCEPT, "application/json")
            .header(USER_AGENT, TRADE_USER_AGENT)
            .send()
            .await
            .map_err(|e| format!("매물 상세 조회 실패(링크로 확인 가능): {e}"))?;
        let status = resp.status();
        limits.update_from_headers(TradeEndpoint::Fetch, resp.headers(), status);
        let fetch = trade_response(
            "매물 상세 조회",
            status,
            resp.json().await.ok(),
            limits.check_wait_secs(TradeEndpoint::Fetch),
        )?;
        outcome.listings =
            parse_listings(&fetch, body["query"]["status"]["option"] == "securable")?;
        Ok(())
    }
}

fn search_results(search: &Value) -> Result<(&str, u64, Vec<&str>), TradeFailure> {
    let invalid = "거래소 검색 결과 형식이 올바르지 않습니다.";
    let id = search["id"]
        .as_str()
        .filter(|id| !id.is_empty())
        .ok_or(invalid)?;
    let total = search["total"].as_u64().ok_or(invalid)?;
    let ids = search["result"]
        .as_array()
        .ok_or(invalid)?
        .iter()
        .take(MAX_FETCH_LISTINGS)
        .map(|value| value.as_str().filter(|id| !id.is_empty()).ok_or(invalid))
        .collect::<Result<Vec<_>, _>>()?;
    if ids.is_empty() != (total == 0) {
        return Err(invalid.into());
    }
    Ok((id, total, ids))
}

fn parse_listings(fetch: &Value, securable: bool) -> Result<Vec<TradeListingItem>, TradeFailure> {
    let mut listings = Vec::new();
    let results = fetch["result"]
        .as_array()
        .ok_or("매물 상세 조회 결과 형식이 올바르지 않습니다.")?;
    for entry in results {
        let Some(listing) = entry.get("listing") else {
            continue;
        };
        let Some(price) = listing.get("price") else {
            continue;
        };
        let Some(amount) = price.get("amount").and_then(|v| v.as_f64()) else {
            continue;
        };
        let Some(currency) = price.get("currency").and_then(|v| v.as_str()) else {
            continue;
        };
        if !amount.is_finite() || amount <= 0.0 || currency.trim().is_empty() {
            continue;
        }
        let item = entry.get("item");
        let indexed_at = listing
            .get("indexed")
            .and_then(|v| v.as_str())
            .map(ToString::to_string);
        let account_name = listing
            .get("account")
            .and_then(|a| a.get("name"))
            .and_then(|v| v.as_str())
            .map(ToString::to_string);
        let instant_buyout = listing.get("fee").is_some()
            || listing
                .get("method")
                .and_then(|v| v.as_str())
                .map(|m| m.eq_ignore_ascii_case("instant"))
                .unwrap_or(false)
            || securable;
        let item_level = item
            .and_then(|it| it.get("ilvl"))
            .and_then(|v| v.as_u64())
            .map(|n| n as u32);
        let corrupted = item
            .and_then(|it| it.get("corrupted"))
            .and_then(|v| v.as_bool())
            .unwrap_or(false);
        let item_name = item
            .and_then(|it| it.get("name"))
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .map(ToString::to_string);
        let base_type = item
            .and_then(|it| it.get("baseType").or_else(|| it.get("typeLine")))
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .map(ToString::to_string);

        listings.push(TradeListingItem {
            price_amount: amount,
            price_currency: currency.to_string(),
            indexed_at,
            account_name,
            item_level,
            corrupted,
            instant_buyout,
            item_name,
            base_type,
        });
    }
    if listings.is_empty() {
        return Err(
            "검색 결과에서 가격을 확인할 수 있는 매물이 없습니다. 거래소 링크에서 확인해 주세요."
                .into(),
        );
    }
    Ok(listings)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rare_request_json() -> Value {
        json!({
            "game": "poe2", "lang": "ko", "league": "Standard", "raw": "적의 중심부",
            "rarity": "rare", "category": "crossbow", "nameHint": "적의 중심부",
            "baseHint": "거추장스러운 석궁", "lockBase": true, "corrupted": "any",
            "onlineMode": "online", "selectedMods": []
        })
    }

    fn rare_request() -> TradeSearchRequest {
        serde_json::from_value(rare_request_json()).unwrap()
    }

    fn selected(text: &str, min: f64) -> TradeModFilterInput {
        TradeModFilterInput {
            raw_line: text.into(),
            text: clean_mod_match_key(text),
            scope: "explicit".into(),
            search_scope: None,
            min_value: Some(min),
        }
    }

    #[test]
    fn all_unmapped_requires_explicit_broad_search_permission() {
        let index = TradeStatIndex::from_ggg_json(&json!({"result":[{"id":"explicit","entries":[
            {"id":"explicit.life","text":"# to maximum Life"}
        ]}]}))
        .unwrap();
        let mut request = rare_request_json();
        request["selectedMods"] = json!([
            {"rawLine":"Unknown mod +8", "text":"Unknown mod +8", "scope":"explicit"}
        ]);
        let req = serde_json::from_value(request.clone()).unwrap();
        let (filters, blocked) = build_stat_filters(&req, None, &index);
        assert!(filters.is_empty());
        let wire = serde_json::to_value(blocked).unwrap();
        assert_eq!(wire["ok"], false);
        assert_eq!(wire["blockedAllUnmapped"], true);
        assert_eq!(wire["selectedModCount"], 1);
        assert_eq!(wire["matchedModCount"], 0);
        assert_eq!(wire["mappedCount"], 0);
        assert_eq!(wire["unmappedMods"], json!(["Unknown mod +8"]));
        assert!(wire["error"].is_string());
        assert!(wire["tradeUrl"].is_null());
        assert!(wire["queryId"].is_null());

        request["allowUnmappedBroadSearch"] = json!(true);
        let req = serde_json::from_value(request).unwrap();
        let (filters, allowed) = build_stat_filters(&req, None, &index);
        assert!(filters.is_empty());
        assert!(!allowed.blocked_all_unmapped);
        assert!(allowed.error.is_none());
        assert_eq!(allowed.unmapped_mods, ["Unknown mod +8"]);
        assert_eq!(allowed.matched_mod_count, 0);
    }

    #[test]
    fn empty_selection_allows_search_without_stat_filters() {
        let (filters, outcome) =
            build_stat_filters(&rare_request(), None, &TradeStatIndex::default());
        assert!(filters.is_empty());
        assert!(!outcome.blocked_all_unmapped);
        assert_eq!(outcome.selected_mod_count, 0);
        assert_eq!(outcome.matched_mod_count, 0);
        assert_eq!(outcome.mapped_count, 0);
    }

    #[tokio::test(flavor = "current_thread")]
    async fn validation_failure_keeps_selection_count_without_claiming_a_mapping_failure() {
        let mut req = rare_request();
        req.league.clear();
        req.selected_mods = vec![selected("+30 to Strength", 29.0)];
        let client = TradeClient::new().unwrap();
        let api = OverlayApiClient::new("http://127.0.0.1".into()).unwrap();
        let outcome = client.search_live(&api, &req).await;
        assert!(!outcome.ok);
        assert_eq!(outcome.selected_mod_count, 1);
        assert_eq!(outcome.matched_mod_count, 0);
        assert!(outcome.unmapped_mods.is_empty());
        assert!(!outcome.blocked_all_unmapped);
    }

    #[test]
    fn rare_crossbow_matches_exact_base_and_combines_distinct_physical_rolls() {
        let mut req = rare_request();
        let first = selected("물리 피해 19(15-24)% 증가", 18.0);
        let cold = selected("냉기 피해 3(2-4)~5(5-6) 추가", 3.9);
        let second = selected("물리 피해 71(65-84)% 증가", 70.0);
        req.selected_mods = vec![first.clone(), cold, second, first];
        let norm: TradeNormalizeResponse = serde_json::from_value(json!({
            "game":"poe2", "baseTypeEn":"Cumbrous Crossbow", "lines":[
                {"original":"물리 피해 19(15-24)% 증가", "templateEn":"#% increased Physical Damage", "scope":"explicit"},
                {"original":"냉기 피해 3(2-4)~5(5-6) 추가", "templateEn":"Adds # to # Cold Damage", "scope":"explicit"},
                {"original":"물리 피해 71(65-84)% 증가", "templateEn":"#% increased Physical Damage", "scope":"explicit"}
            ]
        })).unwrap();
        let index = TradeStatIndex::from_ggg_json(&json!({"result":[{"id":"explicit","entries":[
            {"id":"explicit.stat_1509134228","text":"#% increased Physical Damage"},
            {"id":"explicit.stat_1037193709","text":"Adds # to # Cold Damage"}
        ]}]}))
        .unwrap();
        let (mut query, mut types) = (Map::new(), Map::new());
        apply_item_filters(&req, Some(&norm), &mut query, &mut types).unwrap();
        assert_eq!(query["type"], "Cumbrous Crossbow");
        assert_eq!(types["rarity"]["option"], "rare");
        assert!(!types.contains_key("category"));
        let (filters, outcome) = build_stat_filters(&req, Some(&norm), &index);
        assert!(outcome.unmapped_mods.is_empty());
        assert_eq!(outcome.selected_mod_count, 4);
        assert_eq!(outcome.matched_mod_count, 4);
        assert_eq!(outcome.mapped_count, 2);
        assert_eq!(
            filters,
            vec![
                json!({"id":"explicit.stat_1509134228","value":{"min":88.0}}),
                json!({"id":"explicit.stat_1037193709","value":{"min":3.9}}),
            ]
        );
    }

    #[test]
    fn missing_base_never_sends_an_unconstrained_query() {
        let mut req = rare_request();
        let (mut query, mut types) = (Map::new(), Map::new());
        let error = apply_item_filters(&req, None, &mut query, &mut types).unwrap_err();
        assert!(error.contains("베이스 고정"));
        req.name_hint = Some("Foe Core".into());
        req.base_hint = req.name_hint.clone();
        assert!(apply_item_filters(&req, None, &mut query, &mut types).is_err());
        req.lock_base = false;
        req.category = "unknown".into();
        assert!(apply_item_filters(&req, None, &mut query, &mut types).is_err());
        req.category = "crossbow".into();
        apply_item_filters(&req, None, &mut query, &mut types).unwrap();
        assert_eq!(types["category"]["option"], "weapon.crossbow");
        assert_eq!(types["rarity"]["option"], "rare");
        assert!(!query.contains_key("type"));
    }

    #[test]
    fn unlocked_english_weapon_uses_the_matching_class_and_stays_rare() {
        let mut req = rare_request();
        req.game = "poe1".into();
        req.raw = "Item Class: Two Hand Swords\nRarity: Rare\nFoe Core\nExquisite Blade".into();
        req.base_hint = Some("Exquisite Blade".into());
        req.category = "sword".into();
        req.lock_base = false;
        let (mut query, mut types) = (Map::new(), Map::new());
        apply_item_filters(&req, None, &mut query, &mut types).unwrap();
        assert_eq!(types["category"]["option"], "weapon.twosword");
        assert_eq!(types["rarity"]["option"], "rare");
        assert!(!query.contains_key("type"));
    }

    #[test]
    fn magic_item_requires_the_normalized_base_even_in_english() {
        let mut req = rare_request();
        req.rarity = "magic".into();
        req.category = "ring".into();
        req.raw = "Rarity: Magic\nSanguine Ruby Ring of the Kiln".into();
        req.base_hint = Some("Sanguine Ruby Ring of the Kiln".into());
        req.name_hint = req.base_hint.clone();
        assert!(needs_normalization(&req));
        let (mut query, mut types) = (Map::new(), Map::new());
        assert!(apply_item_filters(&req, None, &mut query, &mut types).is_err());
        let norm = serde_json::from_value(json!({"game":"poe2","baseTypeEn":"Ruby Ring"})).unwrap();
        apply_item_filters(&req, Some(&norm), &mut query, &mut types).unwrap();
        assert_eq!(query["type"], "Ruby Ring");
        assert_eq!(types["rarity"]["option"], "magic");
    }

    #[test]
    fn exact_scope_and_valid_catalog_id_take_priority_over_similar_lines() {
        let index = TradeStatIndex::from_ggg_json(&json!({"result":[
            {"id":"explicit","entries":[
                {"id":"explicit.life","text":"# to maximum Life"},
                {"id":"explicit.attr1","text":"# to all Attributes"},
                {"id":"explicit.attr2","text":"# to all Attributes"}
            ]},
            {"id":"fractured","entries":[{"id":"fractured.life","text":"# to maximum Life"}]}
        ]}))
        .unwrap();
        let norm = serde_json::from_value(json!({"game":"poe2","lines":[
            {"original":"생명력 최대치 +37 추가", "scope":"fractured", "templateEn":"wrong"},
            {"original":"생명력 최대치 +37(30-39)", "scope":"explicit", "statId":"explicit.life"},
            {"original":"생명력 최대치   +37(30-39)", "scope":"fractured","templateEn":"+# to maximum Life", "statId":"explicit.life"},
            {"original":"모든 능력치 +10", "scope":"explicit","templateEn":"+# to all Attributes", "statId":"explicit.attr2"},
            {"original":"모든 능력치 +11", "scope":"explicit","templateEn":"+# to all Attributes", "statId":"explicit.unknown"}
        ]})).unwrap();
        let mut req = rare_request();
        let mut fractured = selected("생명력 최대치 +37", 36.0);
        fractured.scope = "fractured".into();
        req.selected_mods = vec![
            fractured,
            selected("모든 능력치 +10", 10.0),
            selected("모든 능력치 +11", 11.0),
            selected("생명력 최대치", 1.0),
        ];
        let (filters, outcome) = build_stat_filters(&req, Some(&norm), &index);
        assert_eq!(filters.len(), 2);
        assert_eq!(filters[0]["id"], "fractured.life");
        assert_eq!(filters[1]["id"], "explicit.attr2");
        assert_eq!(outcome.unmapped_mods, ["모든 능력치 +11", "생명력 최대치"]);
    }

    #[test]
    fn fractured_scope_is_strict_until_explicit_search_is_selected() {
        let index = TradeStatIndex::from_ggg_json(&json!({"result":[
            {"id":"fractured","entries":[{"id":"fractured.life","text":"# to maximum Life"}]},
            {"id":"explicit","entries":[
                {"id":"explicit.life","text":"# to maximum Life"},
                {"id":"explicit.str","text":"# to Strength"}
            ]}
        ]}))
        .unwrap();
        let norm = serde_json::from_value(json!({"game":"poe2","lines":[
            {"original":"생명력 최대치 +37", "scope":"fractured",
             "templateEn":"+# to maximum Life", "statId":"fractured.life"},
            {"original":"생명력 최대치 +37", "scope":"explicit",
             "templateEn":"+# to Strength", "statId":"explicit.str"}
        ]}))
        .unwrap();
        let mut wire = rare_request_json();
        wire["selectedMods"] = json!([
            {"rawLine":"생명력 최대치 +37","text":"생명력 최대치 +37","scope":"fractured","minValue":36},
            {"rawLine":"+10 to maximum Life","text":"+10 to maximum Life",
             "scope":"explicit","minValue":9}
        ]);
        let req = serde_json::from_value(wire.clone()).unwrap();
        let (filters, _) = build_stat_filters(&req, Some(&norm), &index);
        assert_eq!(filters[0]["id"], "fractured.life");
        assert_eq!(filters[1]["id"], "explicit.life");

        wire["selectedMods"][0]["searchScope"] = json!("explicit");
        let req = serde_json::from_value(wire).unwrap();
        let (filters, outcome) = build_stat_filters(&req, Some(&norm), &index);
        assert_eq!(
            filters,
            [json!({"id":"explicit.life","value":{"min":45.0}})]
        );
        assert_eq!(outcome.matched_mod_count, 2);
        assert_eq!(outcome.mapped_count, 1);

        let mut req = rare_request();
        let mut fractured = selected("+10 to Strength", 9.0);
        fractured.scope = "fractured".into();
        req.selected_mods.push(fractured);
        let (filters, outcome) = build_stat_filters(&req, None, &index);
        assert!(filters.is_empty());
        assert!(outcome.blocked_all_unmapped);
        req.selected_mods[0].search_scope = Some("explicit".into());
        assert_eq!(
            build_stat_filters(&req, None, &index).0[0]["id"],
            "explicit.str"
        );
    }

    #[test]
    fn fractured_counterpart_must_match_effect_and_locality() {
        let index = TradeStatIndex::from_ggg_json(&json!({"result":[
            {"id":"fractured","entries":[
                {"id":"fractured.speed","text":"#% increased Attack Speed (Local)"},
                {"id":"fractured.life","text":"# to maximum Life"}
            ]},
            {"id":"explicit","entries":[
                {"id":"explicit.speed","text":"#% increased Attack Speed"},
                {"id":"explicit.life","text":"# to maximum Mana"},
                {"id":"explicit.other","text":"# to maximum Life"}
            ]}
        ]}))
        .unwrap();
        let norm = serde_json::from_value(json!({"game":"poe2","lines":[
            {"original":"공격 속도 12% 증가","scope":"fractured",
             "templateEn":"#% increased Attack Speed","statId":"fractured.speed"},
            {"original":"생명력 최대치 +37","scope":"fractured",
             "templateEn":"+# to maximum Life","statId":"fractured.life"}
        ]}))
        .unwrap();
        let mut req = rare_request();
        req.selected_mods = vec![
            selected("공격 속도 12% 증가", 11.0),
            selected("생명력 최대치 +37", 36.0),
        ];
        for sel in &mut req.selected_mods {
            sel.scope = "fractured".into();
            sel.search_scope = Some("explicit".into());
        }
        let (filters, outcome) = build_stat_filters(&req, Some(&norm), &index);
        assert_eq!(
            filters,
            [json!({"id":"explicit.other","value":{"min":36.0}})]
        );
        assert_eq!(outcome.unmapped_mods, ["공격 속도 12% 증가"]);
    }

    #[tokio::test(flavor = "current_thread")]
    async fn prepared_query_identifies_resolved_filters_and_never_issues_blocked_search() {
        let client = TradeClient::new().unwrap();
        let api = OverlayApiClient::new("http://127.0.0.1".into()).unwrap();
        let mut req = rare_request();
        req.raw = "Item Class: Crossbows\nRarity: Rare\nFoe Core\nCumbrous Crossbow".into();
        req.base_hint = Some("Cumbrous Crossbow".into());
        req.selected_mods = vec![
            selected("+37 to maximum Life", 35.0),
            selected("+20 to Strength", 19.0),
        ];
        let index = TradeStatIndex::from_ggg_json(&json!({"result":[
            {"id":"explicit","entries":[{"id":"explicit.life","text":"# to maximum Life"},
                                         {"id":"explicit.str","text":"# to Strength"}]}
        ]}))
        .unwrap();
        client
            .stats_cache
            .lock()
            .await
            .insert(req.game.clone(), Arc::new(index));
        let mut headers = HeaderMap::new();
        headers.insert("retry-after", "360".parse().unwrap());
        client.rate_limit.lock().await.update_from_headers(
            TradeEndpoint::Fetch,
            &headers,
            StatusCode::TOO_MANY_REQUESTS,
        );

        let prepared = client.prepare_search(&api, &req).await.unwrap();
        let key = prepared.outcome.query_fingerprint.as_ref().unwrap();
        assert_eq!(key.len(), 64);
        req.selected_mods.reverse();
        let reversed = client.prepare_search(&api, &req).await.unwrap();
        assert_ne!(prepared.body, reversed.body);
        assert_eq!(
            prepared.outcome.query_fingerprint,
            reversed.outcome.query_fingerprint
        );
        req.selected_mods.reverse();
        req.lang = "en".into();
        assert_eq!(key, &query_fingerprint(&req, &prepared.body));
        req.league = "Hardcore".into();
        assert_ne!(key, &query_fingerprint(&req, &prepared.body));
        req.league = "Standard".into();
        req.selected_mods[0].min_value = Some(36.0);
        let changed = client.prepare_search(&api, &req).await.unwrap();
        assert_ne!(
            prepared.outcome.query_fingerprint,
            changed.outcome.query_fingerprint
        );
        let outcome = client.execute_search(&req, &changed).await;
        assert!(!outcome.ok);
        assert!(outcome.checked_at_unix.is_none());
        assert!(outcome.rate_limit_wait_secs.is_some_and(|wait| wait > 120));
        assert!(outcome.query_id.is_none());
        req.selected_mods[0].search_scope = Some("fractured".into());
        assert!(client.prepare_search(&api, &req).await.is_err());
    }

    #[test]
    fn only_positive_compatible_rolls_of_one_stat_can_be_added() {
        let index = TradeStatIndex::from_ggg_json(&json!({"result":[{"id":"explicit","entries":[
            {"id":"explicit.cold","text":"Adds # to # Cold Damage"},
            {"id":"explicit.life","text":"# to maximum Life"},
            {"id":"explicit.str","text":"# to Strength"},
            {"id":"explicit.speed","text":"#% increased Attack Speed"},
            {"id":"explicit.es","text":"# to maximum Energy Shield"},
            {"id":"explicit.local_es","text":"# to maximum Energy Shield (Local)"}
        ]}]}))
        .unwrap();
        let mut req = rare_request();
        let mut other_scope = selected("+20 to Strength", 19.0);
        other_scope.scope = "crafted".into();
        let mut presence = selected("+5 to maximum Life", 0.0);
        presence.min_value = None;
        req.selected_mods = vec![
            selected("Adds 1 to 3 Cold Damage", 1.1),
            selected("Adds 2 to 4 Cold Damage", 2.2),
            presence,
            selected("-10 to maximum Life", -10.0),
            selected("+35 to maximum Life", 33.0),
            other_scope,
            selected("+30 to Strength", 28.0),
            selected("10% increased Attack Speed", 9.0),
            selected("20% increased Attack Speed", 18.0),
            selected("+10 to maximum Energy Shield (Local)", 10.0),
            selected("+20 to maximum Energy Shield (Global)", 20.0),
        ];
        let (filters, outcome) = build_stat_filters(&req, None, &index);
        assert!(outcome.unmapped_mods.is_empty());
        assert_eq!(
            filters,
            vec![
                json!({"id":"explicit.cold","value":{"min":3.3}}),
                json!({"id":"explicit.life","value":{"min":33.0}}),
                json!({"id":"explicit.str","value":{"min":28.0}}),
                json!({"id":"explicit.speed","value":{"min":18.0}}),
                json!({"id":"explicit.local_es","value":{"min":10.0}}),
                json!({"id":"explicit.es","value":{"min":20.0}}),
            ]
        );
    }

    #[test]
    fn incompatible_range_or_ambiguous_translation_is_never_added() {
        let index = TradeStatIndex::from_ggg_json(&json!({"result":[{"id":"explicit","entries":[
            {"id":"explicit.cold","text":"Adds # to # Cold Damage"}
        ]}]}))
        .unwrap();
        let norm = serde_json::from_value(json!({"game":"poe2","lines":[
            {"original":"냉기 피해 4 추가", "statId":"explicit.cold", "templateEn":"Adds # to # Cold Damage"},
            {"original":"냉기 피해 6 추가", "templateEn":"Adds # to # Cold Damage"},
            {"original":"냉기 피해 6 추가", "templateEn":"Adds # Cold Damage"}
        ]})).unwrap();
        let mut req = rare_request();
        req.selected_mods = vec![
            selected("Adds 3 to 7 Cold Damage", 5.0),
            selected("냉기 피해 4 추가", 4.0),
            selected("냉기 피해 6 추가", 6.0),
        ];
        let (filters, outcome) = build_stat_filters(&req, Some(&norm), &index);
        assert_eq!(
            filters,
            vec![json!({"id":"explicit.cold","value":{"min":5.0}})]
        );
        assert_eq!(outcome.unmapped_mods, ["냉기 피해 6 추가"]);
        assert!(!outcome.blocked_all_unmapped);
        assert_eq!(outcome.selected_mod_count, 3);
        assert_eq!(outcome.matched_mod_count, 2);
        assert_eq!(outcome.mapped_count, 1);
    }

    #[test]
    fn stat_template_normalizer_handles_signs_ranges_and_local_suffix() {
        assert_eq!(
            normalize_stat_template("-10% to Fire Resistance").0,
            "#% to fire resistance"
        );
        assert_eq!(normalize_stat_template("-0.57 to Cost").0, "# to cost");
        for range in [
            "10-20",
            "10–20",
            "10~20",
            "1,000.5 - 2,000",
            "-10--4",
            "#-#",
        ] {
            let text = format!("Adds {range} Cold Damage");
            assert_eq!(normalize_stat_template(&text).0, "adds # to # cold damage");
        }
        assert_eq!(clean_mod_match_key("-4(-10--4) to Cost"), "-4 to Cost");
        assert_eq!(
            clean_mod_match_key("화염 피해 59(55-65)~97(90–110) 추가"),
            "화염 피해 59~97 추가"
        );
        assert_eq!(
            normalize_stat_template("+92 to maximum Life"),
            ("# to maximum life".into(), false)
        );
        assert_eq!(
            normalize_stat_template("+38% to Fire Resistance"),
            ("#% to fire resistance".into(), false)
        );
        assert_eq!(
            normalize_stat_template("Adds 59 to 97 Fire Damage"),
            ("adds # to # fire damage".into(), false)
        );
        assert_eq!(
            normalize_stat_template("#% increased Attack Speed (Local)"),
            ("#% increased attack speed".into(), true)
        );
    }

    #[test]
    fn stat_index_prefers_local_for_weapons_and_global_for_rings() {
        let sample = json!({
            "result": [
                {
                    "id": "explicit",
                    "entries": [
                        { "id": "explicit.stat_210067635", "text": "#% increased Attack Speed (Local)" },
                        { "id": "explicit.stat_681332047", "text": "#% increased Attack Speed" },
                        { "id": "explicit.stat_709508406", "text": "Adds # to # Fire Damage" },
                        { "id": "explicit.stat_1573130764", "text": "Adds # to # Fire damage to Attacks" },
                        { "id": "explicit.stat_3299347043", "text": "# to maximum Life" }
                    ]
                }
            ]
        });
        let idx = TradeStatIndex::from_ggg_json(&sample).unwrap();

        // 무기(육척봉): Local 공격 속도 선택
        assert_eq!(
            idx.resolve("15% increased Attack Speed", "explicit", true, true).as_deref(),
            Some("explicit.stat_210067635")
        );
        // 반지: Global 공격 속도 선택
        assert_eq!(
            idx.resolve("15% increased Attack Speed", "explicit", false, false).as_deref(),
            Some("explicit.stat_681332047")
        );
        // 무기 화염 플랫 피해: Local 변형
        assert_eq!(
            idx.resolve("Adds 59 to 97 Fire Damage", "explicit", true, true).as_deref(),
            Some("explicit.stat_709508406")
        );
        // 반지 생명력: `+#` -> `#` 정규화 매칭
        assert_eq!(
            idx.resolve("+92 to maximum Life", "explicit", false, false).as_deref(),
            Some("explicit.stat_3299347043")
        );
    }

    #[test]
    fn rate_limit_parser_respects_hit_budget_and_penalty() {
        let mut st = RateLimitState::default();
        let mut headers = HeaderMap::new();
        headers.insert("x-rate-limit-ip", "5:10:60,15:60:300".parse().unwrap());
        headers.insert("x-rate-limit-ip-state", "5:10:0,5:60:0".parse().unwrap());
        st.update_from_headers(TradeEndpoint::Search, &headers, StatusCode::OK);
        assert!(st.check_wait_secs(TradeEndpoint::Search).is_some());

        let mut st2 = RateLimitState::default();
        let mut h2 = HeaderMap::new();
        h2.insert("x-rate-limit-ip", "5:10:60".parse().unwrap());
        h2.insert("x-rate-limit-ip-state", "1:10:0".parse().unwrap());
        st2.update_from_headers(TradeEndpoint::Search, &h2, StatusCode::OK);
        assert!(st2.check_wait_secs(TradeEndpoint::Search).is_none());
    }

    #[test]
    fn search_and_fetch_share_only_their_own_policy_and_respect_long_penalties() {
        let mut limits = RateLimitState::default();
        let mut headers = HeaderMap::new();
        headers.insert("x-rate-limit-policy", "trade-fetch".parse().unwrap());
        limits.update_from_headers(TradeEndpoint::Fetch, &headers, StatusCode::OK);
        headers.insert("x-rate-limit-policy", "trade-search".parse().unwrap());
        headers.insert("x-rate-limit-rules", "Ip, Account".parse().unwrap());
        headers.insert("x-rate-limit-ip", "5:10:60,15:60:300".parse().unwrap());
        headers.insert("x-rate-limit-ip-state", "5:10:0,15:60:0".parse().unwrap());
        headers.insert("x-rate-limit-account", "5:10:300".parse().unwrap());
        headers.insert("x-rate-limit-account-state", "3:10:300".parse().unwrap());
        limits.update_from_headers(TradeEndpoint::Search, &headers, StatusCode::OK);
        assert!(limits
            .check_wait_secs(TradeEndpoint::Search)
            .is_some_and(|wait| wait > 180));
        assert!(limits.check(TradeEndpoint::Fetch).is_ok());
        // 이미 같은 정책으로 분류된 호출에는 다음 요청 직전에도 같은 한도가 적용된다.
        let mut shared = HeaderMap::new();
        shared.insert("x-rate-limit-policy", "trade-search".parse().unwrap());
        limits.update_from_headers(TradeEndpoint::Fetch, &shared, StatusCode::OK);
        assert!(limits.check(TradeEndpoint::Fetch).is_err());
    }

    #[test]
    fn fetch_failure_keeps_search_link_and_does_not_become_a_zero_result() {
        let mut outcome = TradeSearchOutcome::for_request(&rare_request());
        outcome.total = 21;
        outcome.trade_url =
            Some("https://www.pathofexile.com/trade2/search/poe2/Standard/abc".into());
        for (status, wait) in [
            (StatusCode::TOO_MANY_REQUESTS, Some(420)),
            (StatusCode::BAD_GATEWAY, None),
            (StatusCode::OK, None),
        ] {
            let failure = trade_response("매물 상세 조회", status, None, wait).unwrap_err();
            let failed = outcome.clone().fail(failure);
            assert!(!failed.ok);
            assert_eq!(failed.total, 21);
            assert_eq!(failed.trade_url, outcome.trade_url);
            assert_eq!(failed.rate_limit_wait_secs, wait);
            assert!(failed.error.unwrap().contains("매물 상세 조회"));
        }
        assert!(parse_listings(&json!({}), false).is_err());
        assert!(parse_listings(&json!({"result":[]}), false).is_err());
        assert!(parse_listings(&json!({"result":[{"listing":{}}]}), false).is_err());
        let valid = json!({"result":[
            {"listing":{"price":{"amount":1.5,"currency":"divine"},"account":{"name":"vendor"}}}
        ]});
        let listings = parse_listings(&valid, true).unwrap();
        assert_eq!(listings[0].price_amount, 1.5);
        assert_eq!(listings[0].account_name.as_deref(), Some("vendor"));
        assert!(listings[0].instant_buyout);
    }

    #[test]
    fn only_valid_empty_search_skips_fetch_and_nonempty_fetch_is_bounded() {
        assert!(search_results(&json!({"id":"abc","result":[],"total":0}))
            .unwrap()
            .2
            .is_empty());
        assert!(search_results(&json!({"id":"abc","result":[],"total":3})).is_err());
        assert!(search_results(&json!({"id":"abc","result":[]})).is_err());
        let search = json!({
            "id":"abc", "total":11, "result":["a","b","c","d","e","f","g","h","i","j","k"]
        });
        let (_, total, ids) = search_results(&search).unwrap();
        assert_eq!(total, 11);
        assert_eq!(ids.len(), 10);
        assert_eq!(ids.last(), Some(&"j"));
    }

    #[test]
    fn equipment_filters_map_to_poe2_and_poe1_schemas_correctly() {
        let mut eq = HashMap::new();
        eq.insert("quality".into(), 20.0);
        eq.insert("pdps".into(), 336.0);
        eq.insert("edps".into(), 94.0);
        eq.insert("crit".into(), 12.0);
        eq.insert("aps".into(), 1.35);
        eq.insert("sockets".into(), 2.0);
        eq.insert("ar".into(), 500.0);
        eq.insert("spirit".into(), 90.0);
        eq.insert("links".into(), 6.0);

        // PoE 2: quality -> type_filters, 무기/방어/정신력/룬 홈 -> equipment_filters
        let mut t2 = Map::new();
        let mut m2 = Map::new();
        let mut r2 = Map::new();
        apply_equipment_filters("poe2", &eq, &mut t2, &mut m2, &mut r2);
        assert_eq!(t2["quality"]["min"], json!(20.0));
        let ef = &r2["equipment_filters"]["filters"];
        assert_eq!(ef["pdps"]["min"], json!(336.0));
        assert_eq!(ef["edps"]["min"], json!(94.0));
        assert_eq!(ef["crit"]["min"], json!(12.0));
        assert_eq!(ef["aps"]["min"], json!(1.35));
        assert_eq!(ef["rune_sockets"]["min"], json!(2.0));
        assert_eq!(ef["ar"]["min"], json!(500.0));
        assert_eq!(ef["spirit"]["min"], json!(90.0));

        // PoE 1: quality -> misc_filters, 무기 -> weapon_filters, 방어 -> armour_filters, 소켓/링크 -> socket_filters
        let mut t1 = Map::new();
        let mut m1 = Map::new();
        let mut r1 = Map::new();
        apply_equipment_filters("poe1", &eq, &mut t1, &mut m1, &mut r1);
        assert_eq!(m1["quality"]["min"], json!(20.0));
        assert_eq!(r1["weapon_filters"]["filters"]["pdps"]["min"], json!(336.0));
        assert_eq!(r1["armour_filters"]["filters"]["ar"]["min"], json!(500.0));
        assert_eq!(r1["socket_filters"]["filters"]["sockets"]["min"], json!(2.0));
        assert_eq!(r1["socket_filters"]["filters"]["links"]["min"], json!(6.0));
    }

    #[test]
    fn poe2_talisman_and_crossbow_categories_map_as_weapons() {
        assert_eq!(
            map_trade_category("poe2", "talisman", None),
            Some("weapon.talisman")
        );
        assert_eq!(
            map_trade_category("poe2", "crossbow", None),
            Some("weapon.crossbow")
        );
        assert!(is_weapon_category("talisman"));
        assert!(is_weapon_category("trap"));
    }
}
