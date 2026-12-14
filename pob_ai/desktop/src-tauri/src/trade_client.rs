// 사용자 PC 로컬 전용 공식 PoE 1/2 거래소 직접 검색 클라이언트:
// - GGG 공식 `/api/trade2/data/stats` (PoE 1: `/api/trade/data/stats`) 카탈로그를 로컬 캐시(24h)
// - `X-Rate-Limit-Ip` · `X-Rate-Limit-Ip-State` · `Retry-After` 헤더를 엄격히 파싱·준수해 429 차단을 예방
// - 체크된 옵션·슬라이더 최소값·타락·iLvl·베이스/카테고리로 공식 거래소 검색(POST) + 상위 10건 실매물 조회(GET)
// - 서버(pobagent.com)는 GGG 거래소 API를 호출하지 않고 한글 사전 정규화(/api/overlay/trade-normalize)만 보조

use crate::api_client::{OverlayApiClient, TradeNormalizeResponse};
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
    id: String,
    is_local: bool,
}

#[derive(Debug, Default)]
pub struct TradeStatIndex {
    /// `(scope, normalized_template_key) -> candidates`
    by_scope_key: HashMap<(String, String), Vec<StatEntry>>,
}

impl TradeStatIndex {
    pub fn from_ggg_json(val: &Value) -> Result<Self, String> {
        let groups = val
            .get("result")
            .and_then(|v| v.as_array())
            .ok_or("GGG 거래소 스탯 카탈로그 형식이 올바르지 않습니다.")?;
        let mut by_scope_key: HashMap<(String, String), Vec<StatEntry>> = HashMap::new();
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
                by_scope_key
                    .entry((scope_norm.clone(), key))
                    .or_default()
                    .push(StatEntry {
                        id: id.to_string(),
                        is_local,
                    });
            }
        }
        if by_scope_key.is_empty() {
            return Err("GGG 거래소 스탯 카탈로그가 비어 있습니다.".into());
        }
        Ok(Self { by_scope_key })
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
        let want_local = explicit_local || prefer_local;

        // 검색할 스코프 우선순위:
        // 분열(fractured)은 완성품 희귀 검색 시 일반 매물까지 포함하도록 explicit를 우선한다.
        let scope_lower = scope.trim().to_ascii_lowercase();
        let scopes: Vec<&str> = match scope_lower.as_str() {
            "implicit" => vec!["implicit", "explicit"],
            "enchant" => vec!["enchant", "implicit", "explicit"],
            "rune" => vec!["rune", "explicit"],
            "desecrated" => vec!["desecrated", "explicit"],
            "crafted" => vec!["crafted", "explicit"],
            "fractured" => vec!["explicit", "fractured"],
            _ => vec!["explicit", "desecrated", "fractured", "implicit"],
        };

        // 키 후보: 기본 정규화 키 + 비무기 부위의 "adds # to # ... damage" ↔ "... to attacks" 보완
        let mut keys: Vec<String> = vec![base_key.clone()];
        if !is_weapon && base_key.starts_with("adds # to # ") && base_key.ends_with(" damage") {
            keys.push(format!("{base_key} to attacks"));
        }
        if base_key.ends_with(" to attacks") {
            let trimmed = base_key.trim_end_matches(" to attacks").to_string();
            if !trimmed.is_empty() {
                keys.push(trimmed);
            }
        }
        // `+#` vs `#` 변형(혹시 기호 차이만 남은 경우)
        if let Some(stripped) = base_key.strip_prefix("+#") {
            keys.push(format!("#{stripped}"));
        }

        for sc in scopes {
            for k in &keys {
                if let Some(candidates) = self.by_scope_key.get(&(sc.to_string(), k.clone())) {
                    if let Some(found) = candidates.iter().find(|c| c.is_local == want_local) {
                        return Some(found.id.clone());
                    }
                    if let Some(first) = candidates.first() {
                        return Some(first.id.clone());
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
        // `+#` 또는 `+12` 형태에서 `+` 제거
        if ch == '+'
            && i + 1 < chars.len()
            && (chars[i + 1] == '#' || chars[i + 1].is_ascii_digit())
        {
            i += 1;
            continue;
        }
        if ch.is_ascii_digit()
            || (ch == '-' && i + 1 < chars.len() && chars[i + 1].is_ascii_digit())
        {
            // 숫자(소수·콤마 포함) 덩어리를 `#` 하나로 축약
            while i < chars.len()
                && (chars[i].is_ascii_digit()
                    || chars[i] == '.'
                    || chars[i] == ','
                    || (chars[i] == '-' && out.ends_with(' ')))
            {
                // 하이픈이 범위 구분자(예: 10-20)이면 멈춘다.
                if chars[i] == '-' && i > 0 && chars[i - 1].is_ascii_digit() {
                    break;
                }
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
    s.split_whitespace().collect::<Vec<_>>().join(" ")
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

        let stat_index = match self.get_stat_index(&req.game).await {
            Ok(idx) => idx,
            Err(err) => {
                return TradeSearchOutcome {
                    ok: false,
                    query_id: None,
                    trade_url: None,
                    total: 0,
                    listings: Vec::new(),
                    mapped_count: 0,
                    unmapped_mods: Vec::new(),
                    rate_limit_wait_secs: None,
                    error: Some(err),
                };
            }
        };

        // 한글 원문이거나 영문 베이스/옵션 정규화가 필요하면 서버 사전 정규화(1ms, 비저장) 호출
        let needs_norm = has_hangul(&req.raw)
            || req
                .selected_mods
                .iter()
                .any(|m| has_hangul(&m.text) || has_hangul(&m.raw_line));
        let normalized = if needs_norm {
            self.get_normalized(api, &req.game, &req.raw).await
        } else {
            None
        };

        let name_en = normalized
            .as_ref()
            .and_then(|n| n.name_en.clone())
            .or_else(|| {
                req.name_hint
                    .clone()
                    .filter(|s| !s.trim().is_empty() && !has_hangul(s))
            });
        let base_en = normalized
            .as_ref()
            .and_then(|n| n.base_type_en.clone())
            .or_else(|| {
                req.base_hint
                    .clone()
                    .filter(|s| !s.trim().is_empty() && !has_hangul(s))
            });

        // 선택된 옵션을 GGG 공식 stat ID로 변환
        let is_weapon = is_weapon_category(&req.category);
        let mut stat_filters: Vec<Value> = Vec::new();
        let mut unmapped_mods: Vec<String> = Vec::new();
        let mut used_ids: Vec<String> = Vec::new();

        for sel in &req.selected_mods {
            let mut matched_template: Option<(String, String)> = None;
            if let Some(ref norm) = normalized {
                let raw_key = clean_mod_match_key(&sel.raw_line);
                let text_key = clean_mod_match_key(&sel.text);
                if let Some(found) = norm.lines.iter().find(|line| {
                    let orig = clean_mod_match_key(&line.original);
                    orig == raw_key
                        || orig == text_key
                        || orig.contains(&text_key)
                        || text_key.contains(&orig)
                }) {
                    let tmpl = found
                        .template_en
                        .as_deref()
                        .or(found.english.as_deref())
                        .unwrap_or("")
                        .trim();
                    if !tmpl.is_empty() {
                        matched_template = Some((
                            tmpl.to_string(),
                            found
                                .scope
                                .clone()
                                .unwrap_or_else(|| sel.scope.clone()),
                        ));
                    }
                }
            }
            if matched_template.is_none() && !has_hangul(&sel.text) {
                matched_template = Some((sel.text.clone(), sel.scope.clone()));
            }

            let resolved_id = matched_template.and_then(|(tmpl, scope)| {
                let prefer_local = should_prefer_local_stat(&req.category, &tmpl);
                stat_index.resolve(&tmpl, &scope, prefer_local, is_weapon)
            });

            if let Some(stat_id) = resolved_id {
                if !used_ids.contains(&stat_id) {
                    used_ids.push(stat_id.clone());
                    let mut filter_obj = Map::new();
                    filter_obj.insert("id".into(), Value::String(stat_id));
                    if let Some(min_v) = sel.min_value {
                        if min_v.is_finite() {
                            filter_obj.insert("value".into(), json!({ "min": min_v }));
                        }
                    }
                    stat_filters.push(Value::Object(filter_obj));
                }
            } else {
                unmapped_mods.push(sel.text.clone());
            }
        }

        // GGG 공식 Trade Query JSON 조립
        let status_opt = match req.online_mode.as_str() {
            "securable" if req.game == "poe2" => "securable",
            "any" => "any",
            _ => "online",
        };
        let mut query = Map::new();
        query.insert("status".into(), json!({ "option": status_opt }));

        let mut type_filters = Map::new();
        let mut misc_filters = Map::new();

        let item_class_en = normalized
            .as_ref()
            .and_then(|n| n.item_class_en.as_deref());

        match req.rarity.as_str() {
            "unique" => {
                if let Some(ref n) = name_en {
                    query.insert("name".into(), Value::String(n.clone()));
                }
                if let Some(ref b) = base_en {
                    query.insert("type".into(), Value::String(b.clone()));
                }
                if name_en.is_none() && base_en.is_none() {
                    return TradeSearchOutcome {
                        ok: false,
                        query_id: None,
                        trade_url: None,
                        total: 0,
                        listings: Vec::new(),
                        mapped_count: 0,
                        unmapped_mods,
                        rate_limit_wait_secs: None,
                        error: Some(
                            "고유 아이템 영문명을 매칭하지 못해 자동 검색을 건너뛰었습니다.".into(),
                        ),
                    };
                }
            }
            "currency" => {
                if let Some(ref b) = base_en.clone().or(name_en.clone()) {
                    query.insert("type".into(), Value::String(b.clone()));
                }
            }
            "normal" | "magic" => {
                if let Some(ref b) = base_en {
                    query.insert("type".into(), Value::String(b.clone()));
                } else if let Some(cat) = map_trade_category(&req.game, &req.category, item_class_en)
                {
                    type_filters.insert("category".into(), json!({ "option": cat }));
                }
                type_filters.insert("rarity".into(), json!({ "option": req.rarity }));
            }
            _ => {
                // 희귀 아이템: 기본은 같은 장비 분류 전체(`nonunique`), 사용자가 베이스 고정을 켜면 정확한 베이스 고정
                if req.lock_base {
                    if let Some(ref b) = base_en {
                        query.insert("type".into(), Value::String(b.clone()));
                    }
                } else if let Some(cat) = map_trade_category(&req.game, &req.category, item_class_en)
                {
                    type_filters.insert("category".into(), json!({ "option": cat }));
                } else if let Some(ref b) = base_en {
                    query.insert("type".into(), Value::String(b.clone()));
                }
                type_filters.insert("rarity".into(), json!({ "option": "nonunique" }));
            }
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
                    mapped_count: used_ids.len(),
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
                mapped_count: used_ids.len(),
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
                mapped_count: used_ids.len(),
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
                mapped_count: used_ids.len(),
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
                    mapped_count: used_ids.len(),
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
            mapped_count: used_ids.len(),
            unmapped_mods,
            rate_limit_wait_secs: None,
            error: None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stat_template_normalizer_handles_signs_ranges_and_local_suffix() {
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
