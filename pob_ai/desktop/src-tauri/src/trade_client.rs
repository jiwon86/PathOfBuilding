// 사용자 PC 로컬 전용 공식 PoE 1/2 거래소 직접 검색 클라이언트:
// - GGG 공식 `/api/trade2/data/stats` (PoE 1: `/api/trade/data/stats`) 카탈로그를 로컬 캐시(24h)
// - `X-Rate-Limit-Ip` · `X-Rate-Limit-Ip-State` · `Retry-After` 헤더를 엄격히 파싱·준수해 429 차단을 예방
// - 체크된 옵션·슬라이더 최소값·타락·iLvl·베이스/카테고리로 공식 거래소 검색(POST) + 상위 10건 실매물 조회(GET)
// - 서버(pobagent.com)는 GGG 거래소 API를 호출하지 않고 한글 사전 정규화(/api/overlay/trade-normalize)만 보조

use crate::api_client::{OverlayApiClient, TradeNormalizeLine, TradeNormalizeResponse};
use reqwest::header::{HeaderMap, ACCEPT, CONTENT_TYPE, USER_AGENT};
use reqwest::{Client, StatusCode};
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::fs;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use tokio::sync::Mutex;

const TRADE_USER_AGENT: &str = "OAuth pobagent-desktop/0.1.0 (contact: pobagent@gmail.com)";
const STATS_CACHE_TTL_SECS: u64 = 24 * 3600;
const MAX_FETCH_LISTINGS: usize = 10;

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TradeModFilterInput {
    pub raw_line: String,
    pub text: String,
    pub scope: String,
    pub min_value: Option<f64>,
}

#[derive(Debug, Clone, Deserialize)]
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
    pub query_id: Option<String>,
    pub trade_url: Option<String>,
    pub total: u64,
    pub listings: Vec<TradeListingItem>,
    pub mapped_count: usize,
    pub unmapped_mods: Vec<String>,
    pub rate_limit_wait_secs: Option<u64>,
    pub error: Option<String>,
}

#[derive(Debug, Clone)]
struct StatEntry {
    key: String,
    is_local: bool,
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
                if key.is_empty() {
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
            "fractured" => &["fractured", "explicit"],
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

#[derive(Debug, Default)]
struct RateLimitState {
    blocked_until: Option<Instant>,
    /// `(window_secs, limit, current_hits, updated_at)`
    rules: Vec<(u64, u32, u32, Instant)>,
}

impl RateLimitState {
    fn check_wait_secs(&self) -> Option<u64> {
        let now = Instant::now();
        if let Some(until) = self.blocked_until {
            if until > now {
                return Some((until - now).as_secs().max(1));
            }
        }
        for &(period, max_hits, cur_hits, updated) in &self.rules {
            let elapsed = now.saturating_duration_since(updated).as_secs();
            if elapsed < period && max_hits > 0 && cur_hits >= max_hits {
                let rem = (period - elapsed).max(1);
                return Some(rem);
            }
        }
        None
    }

    fn update_from_headers(&mut self, headers: &HeaderMap, status: StatusCode) {
        let now = Instant::now();
        if status == StatusCode::TOO_MANY_REQUESTS {
            let retry_after = headers
                .get("retry-after")
                .and_then(|v| v.to_str().ok())
                .and_then(|s| s.trim().parse::<u64>().ok())
                .unwrap_or(15)
                .clamp(2, 120);
            self.blocked_until = Some(now + Duration::from_secs(retry_after));
        }

        let limits_str = headers
            .get("x-rate-limit-ip")
            .and_then(|v| v.to_str().ok())
            .unwrap_or("");
        let state_str = headers
            .get("x-rate-limit-ip-state")
            .and_then(|v| v.to_str().ok())
            .unwrap_or("");
        if limits_str.is_empty() || state_str.is_empty() {
            return;
        }

        let mut parsed_rules = Vec::new();
        for (lim_part, st_part) in limits_str.split(',').zip(state_str.split(',')) {
            let l: Vec<u64> = lim_part
                .split(':')
                .filter_map(|p| p.trim().parse::<u64>().ok())
                .collect();
            let s: Vec<u64> = st_part
                .split(':')
                .filter_map(|p| p.trim().parse::<u64>().ok())
                .collect();
            if l.len() >= 3 && s.len() >= 3 {
                let max_hits = l[0] as u32;
                let period = l[1];
                let cur_hits = s[0] as u32;
                let active_penalty = s[2];
                if active_penalty > 0 {
                    let until = now + Duration::from_secs(active_penalty.min(180));
                    self.blocked_until = Some(match self.blocked_until {
                        Some(prev) if prev > until => prev,
                        _ => until,
                    });
                }
                parsed_rules.push((period, max_hits, cur_hits, now));
            }
        }
        if !parsed_rules.is_empty() {
            self.rules = parsed_rules;
        }
    }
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
    minima: HashMap<String, f64>,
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

fn build_stat_filters(
    req: &TradeSearchRequest,
    normalized: Option<&TradeNormalizeResponse>,
    index: &TradeStatIndex,
) -> (Vec<Value>, Vec<String>) {
    let mut mapped: Vec<MappedStat> = Vec::new();
    let mut unmapped = Vec::new();
    for sel in &req.selected_mods {
        let line = normalized.and_then(|n| matching_line(sel, &n.lines));
        let template = line
            .and_then(|l| {
                l.template_en
                    .as_deref()
                    .filter(|t| !t.trim().is_empty())
                    .or(l.english.as_deref())
            })
            .or_else(|| (!has_hangul(&sel.text)).then_some(sel.text.as_str()));
        let official_id = line.and_then(|l| l.stat_id.as_ref()).filter(|id| {
            id.split_once('.')
                .is_some_and(|(scope, _)| scope == sel.scope)
                && index.by_id.contains_key(*id)
        });
        let id = official_id.cloned().or_else(|| {
            let tmpl = template?;
            index.resolve(
                tmpl,
                &sel.scope,
                should_prefer_local_stat(&req.category, tmpl),
                is_weapon_category(&req.category),
            )
        });
        let Some(id) = id else {
            unmapped.push(sel.text.clone());
            continue;
        };
        let entry = &index.by_id[&id];
        // 스코프 보완으로 같은 ID에 도달한 경우나 범위/단일 값이 섞인 경우는 합치지 않는다.
        let can_add = id
            .split_once('.')
            .is_some_and(|(scope, _)| scope == sel.scope)
            && additive_stat(&entry.key)
            && normalize_stat_template(&sel.text).0.matches('#').count()
                == entry.key.matches('#').count()
            && template.is_none_or(|t| {
                let (key, local) = normalize_stat_template(t);
                key == entry.key
                    && (!local || entry.is_local)
                    && !(entry.is_local && t.trim_end().to_ascii_lowercase().ends_with("(global)"))
            });
        let stat = match mapped.iter_mut().find(|stat| stat.id == id) {
            Some(stat) => stat,
            None => {
                mapped.push(MappedStat {
                    id,
                    additive: can_add,
                    minima: HashMap::new(),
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
    (
        mapped.into_iter().map(MappedStat::into_filter).collect(),
        unmapped,
    )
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
            http,
            cache_dir,
            stats_cache: Mutex::new(HashMap::new()),
            norm_cache: Mutex::new(HashMap::new()),
            rate_limit: Mutex::new(RateLimitState::default()),
        })
    }

    async fn get_stat_index(&self, game: &str) -> Result<Arc<TradeStatIndex>, String> {
        {
            let guard = self.stats_cache.lock().await;
            if let Some(existing) = guard.get(game) {
                return Ok(existing.clone());
            }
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
                                let mut guard = self.stats_cache.lock().await;
                                guard.insert(game.to_string(), arc.clone());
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
        let resp = self
            .http
            .get(stats_url)
            .header(ACCEPT, "application/json")
            .header(USER_AGENT, TRADE_USER_AGENT)
            .send()
            .await
            .map_err(|e| format!("공식 거래소 옵션 사전 다운로드 실패: {e}"))?;
        if !resp.status().is_success() {
            return Err(format!(
                "공식 거래소 옵션 사전 조회 실패 (HTTP {})",
                resp.status()
            ));
        }
        let raw_text = resp
            .text()
            .await
            .map_err(|e| format!("옵션 사전 읽기 실패: {e}"))?;
        let val: Value =
            serde_json::from_str(&raw_text).map_err(|e| format!("옵션 사전 파싱 실패: {e}"))?;
        let idx = TradeStatIndex::from_ggg_json(&val)?;
        let _ = fs::create_dir_all(&self.cache_dir);
        let _ = fs::write(&cache_file, raw_text.as_bytes());
        let arc = Arc::new(idx);
        {
            let mut guard = self.stats_cache.lock().await;
            guard.insert(game.to_string(), arc.clone());
        }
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
        if req.game != "poe1" && req.game != "poe2" {
            return TradeSearchOutcome {
                ok: false,
                query_id: None,
                trade_url: None,
                total: 0,
                listings: Vec::new(),
                mapped_count: 0,
                unmapped_mods: Vec::new(),
                rate_limit_wait_secs: None,
                error: Some("허용되지 않은 게임 식별자입니다.".into()),
            };
        }
        let league = req.league.trim();
        if league.is_empty() {
            return TradeSearchOutcome {
                ok: false,
                query_id: None,
                trade_url: None,
                total: 0,
                listings: Vec::new(),
                mapped_count: 0,
                unmapped_mods: Vec::new(),
                rate_limit_wait_secs: None,
                error: Some("활성 리그 정보를 불러오는 중입니다. 잠시 후 다시 시도해 주세요.".into()),
            };
        }

        // 사전 레이트리밋 보호 검사
        {
            let rl = self.rate_limit.lock().await;
            if let Some(wait_secs) = rl.check_wait_secs() {
                return TradeSearchOutcome {
                    ok: false,
                    query_id: None,
                    trade_url: None,
                    total: 0,
                    listings: Vec::new(),
                    mapped_count: 0,
                    unmapped_mods: Vec::new(),
                    rate_limit_wait_secs: Some(wait_secs),
                    error: Some(format!(
                        "거래소 요청 제한을 보호 중입니다. {wait_secs}초 후 다시 검색해 주세요."
                    )),
                };
            }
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
        let failed = |error: String| TradeSearchOutcome {
            ok: false,
            query_id: None,
            trade_url: None,
            total: 0,
            listings: Vec::new(),
            mapped_count: 0,
            unmapped_mods: Vec::new(),
            rate_limit_wait_secs: None,
            error: Some(error),
        };
        if let Err(error) =
            apply_item_filters(req, normalized.as_ref(), &mut query, &mut type_filters)
        {
            return failed(error.into());
        }
        let stat_index = match self.get_stat_index(&req.game).await {
            Ok(index) => index,
            Err(error) => return failed(error),
        };
        let (stat_filters, unmapped_mods) =
            build_stat_filters(req, normalized.as_ref(), &stat_index);
        let mapped_count = stat_filters.len();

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

        let body_json = json!({
            "query": Value::Object(query),
            "sort": { "price": "asc" }
        });

        let host = if req.lang == "ko" {
            "kr.pathofexile.com"
        } else {
            "www.pathofexile.com"
        };
        let encoded_league = percent_encode_segment(league);
        let search_url = if req.game == "poe2" {
            format!("https://{host}/api/trade2/search/poe2/{encoded_league}")
        } else {
            format!("https://{host}/api/trade/search/{encoded_league}")
        };

        let resp = match self
            .http
            .post(&search_url)
            .header(ACCEPT, "application/json")
            .header(CONTENT_TYPE, "application/json")
            .header(USER_AGENT, TRADE_USER_AGENT)
            .json(&body_json)
            .send()
            .await
        {
            Ok(r) => r,
            Err(err) => {
                return TradeSearchOutcome {
                    ok: false,
                    query_id: None,
                    trade_url: None,
                    total: 0,
                    listings: Vec::new(),
                    mapped_count,
                    unmapped_mods,
                    rate_limit_wait_secs: None,
                    error: Some(format!("공식 거래소 검색 연결 실패: {err}")),
                };
            }
        };

        let status = resp.status();
        {
            let mut rl = self.rate_limit.lock().await;
            rl.update_from_headers(resp.headers(), status);
        }

        if status == StatusCode::TOO_MANY_REQUESTS {
            let wait_secs = self
                .rate_limit
                .lock()
                .await
                .check_wait_secs()
                .unwrap_or(15);
            return TradeSearchOutcome {
                ok: false,
                query_id: None,
                trade_url: None,
                total: 0,
                listings: Vec::new(),
                mapped_count,
                unmapped_mods,
                rate_limit_wait_secs: Some(wait_secs),
                error: Some(format!(
                    "공식 거래소 요청 한도에 도달했습니다. {wait_secs}초 후 다시 시도해 주세요."
                )),
            };
        }

        let search_body: Value = resp.json().await.unwrap_or_else(|_| json!({}));
        if !status.is_success() {
            let msg = search_body
                .get("error")
                .and_then(|e| e.get("message"))
                .and_then(|v| v.as_str())
                .unwrap_or("거래소 검색 요청이 거부되었습니다.");
            return TradeSearchOutcome {
                ok: false,
                query_id: None,
                trade_url: None,
                total: 0,
                listings: Vec::new(),
                mapped_count,
                unmapped_mods,
                rate_limit_wait_secs: None,
                error: Some(format!("거래소 검색 오류 (HTTP {status}): {msg}")),
            };
        }

        let query_id = search_body
            .get("id")
            .and_then(|v| v.as_str())
            .map(ToString::to_string);
        let total = search_body
            .get("total")
            .and_then(|v| v.as_u64())
            .unwrap_or(0);
        let ids: Vec<String> = search_body
            .get("result")
            .and_then(|v| v.as_array())
            .map(|arr| {
                arr.iter()
                    .filter_map(|v| v.as_str().map(ToString::to_string))
                    .take(MAX_FETCH_LISTINGS)
                    .collect()
            })
            .unwrap_or_default();

        let trade_url = query_id.as_ref().map(|qid| {
            if req.game == "poe2" {
                format!("https://{host}/trade2/search/poe2/{encoded_league}/{qid}")
            } else {
                format!("https://{host}/trade/search/{encoded_league}/{qid}")
            }
        });

        if ids.is_empty() {
            return TradeSearchOutcome {
                ok: true,
                query_id,
                trade_url,
                total,
                listings: Vec::new(),
                mapped_count,
                unmapped_mods,
                rate_limit_wait_secs: None,
                error: None,
            };
        }

        let joined_ids = ids.join(",");
        let qid_param = query_id.as_deref().unwrap_or("");
        let fetch_url = if req.game == "poe2" {
            format!("https://{host}/api/trade2/fetch/{joined_ids}?query={qid_param}&realm=poe2")
        } else {
            format!("https://{host}/api/trade/fetch/{joined_ids}?query={qid_param}")
        };

        let fetch_resp = match self
            .http
            .get(&fetch_url)
            .header(ACCEPT, "application/json")
            .header(USER_AGENT, TRADE_USER_AGENT)
            .send()
            .await
        {
            Ok(r) => r,
            Err(err) => {
                return TradeSearchOutcome {
                    ok: true,
                    query_id,
                    trade_url,
                    total,
                    listings: Vec::new(),
                    mapped_count,
                    unmapped_mods,
                    rate_limit_wait_secs: None,
                    error: Some(format!("매물 상세 조회 실패(링크로 확인 가능): {err}")),
                };
            }
        };

        let fetch_status = fetch_resp.status();
        {
            let mut rl = self.rate_limit.lock().await;
            rl.update_from_headers(fetch_resp.headers(), fetch_status);
        }

        let fetch_body: Value = fetch_resp.json().await.unwrap_or_else(|_| json!({}));
        let mut listings = Vec::new();
        if fetch_status.is_success() {
            if let Some(arr) = fetch_body.get("result").and_then(|v| v.as_array()) {
                for entry in arr {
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
                        || status_opt == "securable";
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
            }
        }

        // 캐시 타임스탬프 unused 경고 방지용 유틸(테스트 호환)
        let _ = UNIX_EPOCH;

        TradeSearchOutcome {
            ok: true,
            query_id,
            trade_url,
            total,
            listings,
            mapped_count,
            unmapped_mods,
            rate_limit_wait_secs: None,
            error: None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rare_request() -> TradeSearchRequest {
        serde_json::from_value(json!({
            "game": "poe2", "lang": "ko", "league": "Standard", "raw": "적의 중심부",
            "rarity": "rare", "category": "crossbow", "nameHint": "적의 중심부",
            "baseHint": "거추장스러운 석궁", "lockBase": true, "corrupted": "any",
            "onlineMode": "online", "selectedMods": []
        }))
        .unwrap()
    }

    fn selected(text: &str, min: f64) -> TradeModFilterInput {
        TradeModFilterInput {
            raw_line: text.into(),
            text: clean_mod_match_key(text),
            scope: "explicit".into(),
            min_value: Some(min),
        }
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
        let (filters, missing) = build_stat_filters(&req, Some(&norm), &index);
        assert!(missing.is_empty());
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
        let (filters, missing) = build_stat_filters(&req, Some(&norm), &index);
        assert_eq!(filters.len(), 2);
        assert_eq!(filters[0]["id"], "fractured.life");
        assert_eq!(filters[1]["id"], "explicit.attr2");
        assert_eq!(missing, ["모든 능력치 +11", "생명력 최대치"]);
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
        other_scope.scope = "fractured".into();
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
        let (filters, missing) = build_stat_filters(&req, None, &index);
        assert!(missing.is_empty());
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
        let (filters, missing) = build_stat_filters(&req, Some(&norm), &index);
        assert_eq!(
            filters,
            vec![json!({"id":"explicit.cold","value":{"min":5.0}})]
        );
        assert_eq!(missing, ["냉기 피해 6 추가"]);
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
        st.update_from_headers(&headers, StatusCode::OK);
        assert!(st.check_wait_secs().is_some());

        let mut st2 = RateLimitState::default();
        let mut h2 = HeaderMap::new();
        h2.insert("x-rate-limit-ip", "5:10:60".parse().unwrap());
        h2.insert("x-rate-limit-ip-state", "1:10:0".parse().unwrap());
        st2.update_from_headers(&h2, StatusCode::OK);
        assert!(st2.check_wait_secs().is_none());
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
