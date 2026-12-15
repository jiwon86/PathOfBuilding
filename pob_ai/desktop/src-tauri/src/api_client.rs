// 고정 오리진 전용 Rust HTTP 클라이언트 (Origin/Sec-Fetch 헤더 없는 순수 네이티브 JSON 요청).
// 장기 기기 Bearer 토큰은 Rust 내부 메모리·DPAPI에만 머물며 JS로 절대 전달되지 않는다.

mod affixes;

use base64::engine::general_purpose::STANDARD as BASE64_STANDARD;
use base64::Engine;
use reqwest::header::{ACCEPT, AUTHORIZATION, CONTENT_TYPE, USER_AGENT};
use reqwest::{Client, StatusCode};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::time::Duration;
use url::Url;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PairedBuildSummary {
    pub session_id: String,
    pub name: String,
    pub game: String,
    #[serde(default)]
    pub revision: Option<i64>,
    #[serde(default)]
    pub tree_version: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DeviceUser {
    pub name: String,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PairingStartApiResponse {
    pub device_code: String,
    pub user_code: String,
    pub verification_url: String,
    pub expires_in: u64,
    pub interval: u64,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
#[allow(dead_code)]
pub struct OverlayMeApiResponse {
    pub token_id: String,
    pub device_name: String,
    pub expires_at: i64,
    pub user: DeviceUser,
    pub build: Option<PairedBuildSummary>,
    #[serde(default)]
    pub builds: Vec<PairedBuildSummary>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
#[allow(dead_code)]
pub struct AuthExchangeApiResponse {
    pub status: String,
    pub device_token: String,
    pub token_id: String,
    pub device_name: String,
    pub expires_at: i64,
    pub user: DeviceUser,
    pub build: Option<PairedBuildSummary>,
    #[serde(default)]
    pub builds: Vec<PairedBuildSummary>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
#[allow(dead_code)]
pub struct DesktopAuthExchangeApiResponse {
    pub status: String,
    pub device_token: String,
    pub web_redeem_ticket: String,
    pub token_id: String,
    pub device_name: String,
    pub expires_at: i64,
    pub user: DeviceUser,
    pub build: Option<PairedBuildSummary>,
    #[serde(default)]
    pub builds: Vec<PairedBuildSummary>,
}

#[derive(Debug, Clone)]
pub enum PairingTokenPoll {
    Pending,
    SlowDown { retry_after: u64 },
    Approved { device_token: String },
    Denied(String),
    Expired(String),
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
#[allow(dead_code)]
pub struct TradeNormalizeLine {
    pub original: String,
    #[serde(default)]
    pub english: Option<String>,
    #[serde(default)]
    pub template_en: Option<String>,
    #[serde(default)]
    pub scope: Option<String>,
    #[serde(default)]
    pub stat_id: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
#[allow(dead_code)]
pub struct TradeNormalizeResponse {
    pub game: String,
    #[serde(default)]
    pub rarity: Option<String>,
    #[serde(default)]
    pub item_class_en: Option<String>,
    #[serde(default)]
    pub name_en: Option<String>,
    #[serde(default)]
    pub base_type_en: Option<String>,
    #[serde(default)]
    pub lines: Vec<TradeNormalizeLine>,
    #[serde(default)]
    pub unresolved_lines: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct OverlayCompareOutcome {
    pub ok: bool,
    pub data: Option<Value>,
    pub blocked_normalization: Option<Value>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
}

pub struct OverlayApiClient {
    origin: String,
    http: Client,
    affixes: affixes::AffixCache,
}

impl OverlayApiClient {
    pub fn new(origin: String) -> Result<Self, String> {
        let http = Client::builder()
            .timeout(Duration::from_secs(12))
            .connect_timeout(Duration::from_secs(5))
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .map_err(|e| format!("HTTP 클라이언트 초기화 실패: {e}"))?;
        Ok(Self {
            affixes: affixes::AffixCache::new(&origin),
            origin,
            http,
        })
    }

    pub fn origin(&self) -> &str {
        &self.origin
    }

    fn endpoint(&self, path: &str) -> Result<Url, String> {
        let base = Url::parse(&self.origin).map_err(|_| "유효하지 않은 API 오리진입니다.")?;
        base.join(path).map_err(|_| "유효하지 않은 API 경로입니다.".into())
    }

    /// RFC 8252 루프백 1회용 인가 코드와 PKCE code_verifier를 서버에서 기기 토큰으로 교환한다.
    pub async fn exchange_auth_code(
        &self,
        code: &str,
        code_verifier: &str,
    ) -> Result<AuthExchangeApiResponse, String> {
        let url = self.endpoint("/api/overlay/auth/exchange")?;
        let resp = self
            .http
            .post(url)
            .header(ACCEPT, "application/json")
            .header(CONTENT_TYPE, "application/json")
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .json(&json!({
                "code": code,
                "codeVerifier": code_verifier,
            }))
            .send()
            .await
            .map_err(|e| format!("로그인 토큰 교환 요청 실패: {e}"))?;

        let status = resp.status();
        if !status.is_success() {
            let body: Value = resp.json().await.unwrap_or_else(|_| json!({}));
            let err_code = body.get("code").and_then(|v| v.as_str()).unwrap_or("");
            let msg = body
                .get("error")
                .and_then(|v| v.as_str())
                .unwrap_or("로그인 코드 검증에 실패했습니다.");
            if err_code == "invalid_grant" {
                return Err(format!("로그인 코드가 만료되었거나 유효하지 않습니다: {msg}"));
            }
            return Err(format!("로그인 완료 실패 (HTTP {status}): {msg}"));
        }

        resp.json::<AuthExchangeApiResponse>()
            .await
            .map_err(|e| format!("로그인 응답 파싱 실패: {e}"))
    }

    /// 앱 웹 창(`main`) + 오버레이 통합 로그인 코드를 기기 토큰 + 1회용 30초 웹 세션 티켓으로 교환한다.
    pub async fn exchange_desktop_auth_code(
        &self,
        code: &str,
        code_verifier: &str,
    ) -> Result<DesktopAuthExchangeApiResponse, String> {
        let url = self.endpoint("/api/auth/desktop/exchange")?;
        let resp = self
            .http
            .post(url)
            .header(ACCEPT, "application/json")
            .header(CONTENT_TYPE, "application/json")
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .json(&json!({
                "code": code,
                "codeVerifier": code_verifier,
            }))
            .send()
            .await
            .map_err(|e| format!("앱 로그인 교환 요청 실패: {e}"))?;

        let status = resp.status();
        if !status.is_success() {
            let body: Value = resp.json().await.unwrap_or_else(|_| json!({}));
            let err_code = body.get("code").and_then(|v| v.as_str()).unwrap_or("");
            let msg = body
                .get("error")
                .and_then(|v| v.as_str())
                .unwrap_or("앱 로그인 코드 검증에 실패했습니다.");
            if err_code == "invalid_grant" {
                return Err(format!("로그인 코드가 만료되었거나 유효하지 않습니다: {msg}"));
            }
            return Err(format!("앱 로그인 완료 실패 (HTTP {status}): {msg}"));
        }

        resp.json::<DesktopAuthExchangeApiResponse>()
            .await
            .map_err(|e| format!("앱 로그인 응답 파싱 실패: {e}"))
    }

    pub async fn start_pairing(&self, device_name: &str) -> Result<PairingStartApiResponse, String> {
        let url = self.endpoint("/api/overlay/pairing/start")?;
        let resp = self
            .http
            .post(url)
            .header(ACCEPT, "application/json")
            .header(CONTENT_TYPE, "application/json")
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .json(&json!({
                "deviceName": device_name,
                "appVersion": env!("CARGO_PKG_VERSION"),
            }))
            .send()
            .await
            .map_err(|e| format!("페어링 시작 요청 실패: {e}"))?;

        if !resp.status().is_success() {
            let status = resp.status();
            let text = resp.text().await.unwrap_or_default();
            return Err(format!("페어링 시작 실패 (HTTP {status}): {text}"));
        }
        resp.json::<PairingStartApiResponse>()
            .await
            .map_err(|e| format!("페어링 응답 파싱 실패: {e}"))
    }

    pub async fn poll_pairing(&self, device_code: &str) -> Result<PairingTokenPoll, String> {
        let url = self.endpoint("/api/overlay/pairing/token")?;
        let resp = self
            .http
            .post(url)
            .header(ACCEPT, "application/json")
            .header(CONTENT_TYPE, "application/json")
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .json(&json!({ "deviceCode": device_code }))
            .send()
            .await
            .map_err(|e| format!("페어링 상태 확인 실패: {e}"))?;

        let status = resp.status();
        let retry_header = resp
            .headers()
            .get("Retry-After")
            .and_then(|v| v.to_str().ok())
            .and_then(|s| s.parse::<u64>().ok());
        let body: Value = resp.json().await.unwrap_or_else(|_| json!({}));

        if status == StatusCode::ACCEPTED {
            return Ok(PairingTokenPoll::Pending);
        }
        if status == StatusCode::TOO_MANY_REQUESTS {
            let retry_after = body
                .get("interval")
                .and_then(|v| v.as_u64())
                .or(retry_header)
                .unwrap_or(7);
            return Ok(PairingTokenPoll::SlowDown { retry_after });
        }
        if status.is_success() {
            if let Some(token) = body.get("deviceToken").and_then(|v| v.as_str()) {
                return Ok(PairingTokenPoll::Approved {
                    device_token: token.to_string(),
                });
            }
            return Err("승인 응답에 기기 토큰이 누락되었습니다.".into());
        }

        let code = body.get("code").and_then(|v| v.as_str()).unwrap_or("");
        let msg = body
            .get("error")
            .and_then(|v| v.as_str())
            .unwrap_or("페어링에 실패했습니다.")
            .to_string();
        match code {
            "access_denied" => Ok(PairingTokenPoll::Denied(msg)),
            "expired_token" => Ok(PairingTokenPoll::Expired(msg)),
            _ => Err(format!("페어링 오류 (HTTP {status}): {msg}")),
        }
    }

    pub async fn get_me(&self, device_token: &str) -> Result<Result<OverlayMeApiResponse, StatusCode>, String> {
        let url = self.endpoint("/api/overlay/me")?;
        let resp = self
            .http
            .get(url)
            .header(ACCEPT, "application/json")
            .header(AUTHORIZATION, format!("Bearer {device_token}"))
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .send()
            .await
            .map_err(|e| format!("연결 상태 조회 실패: {e}"))?;

        let status = resp.status();
        if status == StatusCode::UNAUTHORIZED || status == StatusCode::FORBIDDEN {
            return Ok(Err(status));
        }
        if !status.is_success() {
            return Err(format!("연결 상태 조회 실패 (HTTP {status})"));
        }
        let parsed = resp
            .json::<OverlayMeApiResponse>()
            .await
            .map_err(|e| format!("연결 상태 파싱 실패: {e}"))?;
        Ok(Ok(parsed))
    }

    pub async fn switch_build(
        &self,
        device_token: &str,
        opaque_session_id: &str,
    ) -> Result<OverlayMeApiResponse, String> {
        let url = self.endpoint("/api/overlay/me/build")?;
        let resp = self
            .http
            .patch(url)
            .header(ACCEPT, "application/json")
            .header(CONTENT_TYPE, "application/json")
            .header(AUTHORIZATION, format!("Bearer {device_token}"))
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .json(&json!({ "sessionId": opaque_session_id }))
            .send()
            .await
            .map_err(|e| format!("빌드 전환 요청 실패: {e}"))?;

        if !resp.status().is_success() {
            let status = resp.status();
            let text = resp.text().await.unwrap_or_default();
            return Err(format!("빌드 전환 실패 (HTTP {status}): {text}"));
        }
        resp.json::<OverlayMeApiResponse>()
            .await
            .map_err(|e| format!("빌드 전환 응답 파싱 실패: {e}"))
    }

    pub async fn revoke(&self, device_token: &str) -> Result<(), String> {
        let url = self.endpoint("/api/overlay/revoke")?;
        let _ = self
            .http
            .post(url)
            .header(ACCEPT, "application/json")
            .header(AUTHORIZATION, format!("Bearer {device_token}"))
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .send()
            .await;
        Ok(())
    }

    /// 위임된 계정 빌드 기준으로 다중 슬롯 비파괴 비교 (대상 빌드는 서버 위임 레코드에서 결정).
    pub async fn compare_slots(
        &self,
        device_token: &str,
        raw: &str,
    ) -> Result<OverlayCompareOutcome, String> {
        let url = self.endpoint("/api/overlay/compare-slots")?;
        let resp = self
            .http
            .post(url)
            .header(ACCEPT, "application/json")
            .header(CONTENT_TYPE, "application/json")
            .header(AUTHORIZATION, format!("Bearer {device_token}"))
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            // 계약상 slots·sessionId·noInputCache:false 는 전송 금지
            .json(&json!({
                "raw": raw,
                "maxSlots": 2
            }))
            .send()
            .await
            .map_err(|e| format!("빌드 비교 요청 실패: {e}"))?;

        let status = resp.status();
        let body: Value = resp.json().await.unwrap_or_else(|_| json!({}));

        if status.is_success() {
            return Ok(OverlayCompareOutcome {
                ok: true,
                data: Some(body),
                blocked_normalization: None,
                error_code: None,
                error_message: None,
            });
        }
        if status == StatusCode::UNAUTHORIZED {
            return Ok(OverlayCompareOutcome {
                ok: false,
                data: None,
                blocked_normalization: None,
                error_code: Some("auth_invalid".into()),
                error_message: Some(
                    "기기 연결이 만료되었거나 해지되었습니다. 브라우저에서 다시 연결해 주세요.".into(),
                ),
            });
        }

        let code = body
            .get("code")
            .and_then(|v| v.as_str())
            .map(ToString::to_string);
        let msg = body
            .get("error")
            .and_then(|v| v.as_str())
            .map(ToString::to_string)
            .unwrap_or_else(|| format!("비교 실패 (HTTP {status})"));
        let blocked_norm = body
            .get("details")
            .and_then(|d| d.get("normalization"))
            .cloned();

        Ok(OverlayCompareOutcome {
            ok: false,
            data: None,
            blocked_normalization: blocked_norm,
            error_code: code,
            error_message: Some(msg),
        })
    }

    /// 합법 공개 참고 시세 조회 (poe.ninja 단일 백엔드 어댑터, 구조화 쿼리만 전송).
    pub async fn lookup_economy(
        &self,
        game: &str,
        name: &str,
        kind: &str,
        base: Option<&str>,
        corrupted: Option<bool>,
        league: Option<&str>,
    ) -> Result<Value, String> {
        if game != "poe1" && game != "poe2" {
            return Err("허용되지 않은 게임 식별자입니다.".into());
        }
        if kind != "unique" && kind != "exchange" {
            return Err("허용되지 않은 시세 분류입니다.".into());
        }
        let mut url = self.endpoint(&format!("/api/economy/{game}/lookup"))?;
        {
            let mut pairs = url.query_pairs_mut();
            pairs.append_pair("name", name);
            pairs.append_pair("kind", kind);
            if let Some(league) = league {
                pairs.append_pair("league", league);
            }
            if let Some(b) = base {
                if !b.trim().is_empty() {
                    pairs.append_pair("base", b.trim());
                }
            }
            if let Some(c) = corrupted {
                pairs.append_pair("corrupted", if c { "true" } else { "false" });
            }
        }
        let resp = self
            .http
            .get(url)
            .header(ACCEPT, "application/json")
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .send()
            .await
            .map_err(|e| format!("참고 시세 조회 실패: {e}"))?;

        if !resp.status().is_success() {
            return Err(format!("참고 시세 조회 실패 (HTTP {})", resp.status()));
        }
        resp.json::<Value>()
            .await
            .map_err(|e| format!("참고 시세 파싱 실패: {e}"))
    }

    /// 현재 활성 리그 목록 조회 (희귀·마법 공식 거래소 링크에 실제 리그 반영).
    pub async fn get_economy_leagues(&self, game: &str) -> Result<Value, String> {
        if game != "poe1" && game != "poe2" {
            return Err("허용되지 않은 게임 식별자입니다.".into());
        }
        let url = self.endpoint(&format!("/api/economy/{game}/leagues"))?;
        let resp = self
            .http
            .get(url)
            .header(ACCEPT, "application/json")
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .send()
            .await
            .map_err(|e| format!("활성 리그 조회 실패: {e}"))?;

        if !resp.status().is_success() {
            return Err(format!("활성 리그 조회 실패 (HTTP {})", resp.status()));
        }
        resp.json::<Value>()
            .await
            .map_err(|e| format!("활성 리그 파싱 실패: {e}"))
    }

    /// 고정 서버 ItemAssets에서 아이템 아트워크를 조회해 `data:image/*;base64,...` URI로 반환한다.
    /// (로컬 오버레이 CSP의 `img-src 'self' data:` 및 `connect-src 'none'` 정책을 완화하지 않음)
    pub async fn resolve_item_icon_data_uri(
        &self,
        game: &str,
        name: Option<&str>,
        base: Option<&str>,
        rarity: Option<&str>,
        kind: Option<&str>,
    ) -> Result<Option<String>, String> {
        if game != "poe1" && game != "poe2" {
            return Err("허용되지 않은 게임 식별자입니다.".into());
        }
        let mut url = self.endpoint(&format!("/api/item-assets/{game}/resolve"))?;
        {
            let mut pairs = url.query_pairs_mut();
            if let Some(v) = name.map(str::trim).filter(|s| !s.is_empty()) {
                pairs.append_pair("name", v);
            }
            if let Some(v) = base.map(str::trim).filter(|s| !s.is_empty()) {
                pairs.append_pair("base", v);
            }
            if let Some(v) = rarity.map(str::trim).filter(|s| !s.is_empty()) {
                pairs.append_pair("rarity", v);
            }
            if let Some(v) = kind.map(str::trim).filter(|s| !s.is_empty()) {
                pairs.append_pair("kind", v);
            }
        }
        let resp = self
            .http
            .get(url)
            .header(ACCEPT, "application/json")
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .send()
            .await
            .map_err(|e| format!("아이템 이미지 경로 조회 실패: {e}"))?;

        if !resp.status().is_success() {
            return Ok(None);
        }
        let body: Value = resp.json().await.unwrap_or_else(|_| json!({}));
        let Some(icon_path) = body
            .get("iconUrl")
            .and_then(|v| v.as_str())
            .map(str::trim)
            .filter(|s| !s.is_empty())
        else {
            return Ok(None);
        };

        let expected = Url::parse(&self.origin).map_err(|_| "유효하지 않은 API 오리진입니다.")?;
        let img_url = expected
            .join(icon_path)
            .map_err(|_| "아이템 이미지 경로를 구성할 수 없습니다.")?;
        if img_url.origin() != expected.origin() {
            return Ok(None);
        }

        let img_resp = self
            .http
            .get(img_url)
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .send()
            .await
            .map_err(|e| format!("아이템 이미지 다운로드 실패: {e}"))?;
        if !img_resp.status().is_success() {
            return Ok(None);
        }
        let content_type = img_resp
            .headers()
            .get(CONTENT_TYPE)
            .and_then(|v| v.to_str().ok())
            .and_then(|s| s.split(';').next())
            .map(str::trim)
            .unwrap_or("image/webp")
            .to_ascii_lowercase();
        if !content_type.starts_with("image/") {
            return Ok(None);
        }
        let bytes = img_resp
            .bytes()
            .await
            .map_err(|e| format!("아이템 이미지 바이트 읽기 실패: {e}"))?;
        if bytes.is_empty() || bytes.len() > 512 * 1024 {
            return Ok(None);
        }
        let encoded = BASE64_STANDARD.encode(&bytes);
        Ok(Some(format!("data:{content_type};base64,{encoded}")))
    }

    pub async fn fetch_craft_candidates(
        &self,
        game: &str,
        league: &str,
        raw: &str,
        lang: &str,
    ) -> Result<Value, String> {
        let url = self.endpoint("/api/overlay/craft-candidates")?;
        let response = self
            .http
            .post(url)
            .header(ACCEPT, "application/json")
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .json(&json!({ "game": game, "league": league, "raw": raw, "lang": lang }))
            .send()
            .await
            .map_err(|e| format!("접사 후보 조회 실패: {e}"))?;
        if !response.status().is_success() {
            let retry = response
                .headers()
                .get("retry-after")
                .and_then(|v| v.to_str().ok()?.parse::<u64>().ok())
                .map(|seconds| format!(" {seconds}초 후 다시 시도해 주세요."))
                .unwrap_or_default();
            return Err(format!(
                "접사 후보 조회 오류 (HTTP {}){retry}",
                response.status()
            ));
        }
        response
            .json()
            .await
            .map_err(|e| format!("접사 후보 응답 오류: {e}"))
    }

    /// 한글 아이템 원문을 서버 로컬 사전(/api/overlay/trade-normalize)으로 영문 베이스·옵션 템플릿으로 정규화한다.
    /// (비로그인 게스트 포함, PoB 워커 미사용·비저장)
    pub async fn normalize_trade_item(
        &self,
        game: &str,
        raw: &str,
    ) -> Result<TradeNormalizeResponse, String> {
        if game != "poe1" && game != "poe2" {
            return Err("허용되지 않은 게임 식별자입니다.".into());
        }
        let url = self.endpoint("/api/overlay/trade-normalize")?;
        let resp = self
            .http
            .post(url)
            .header(ACCEPT, "application/json")
            .header(CONTENT_TYPE, "application/json")
            .header(USER_AGENT, "POB-AGENT-Desktop/0.1.0")
            .json(&json!({ "game": game, "raw": raw }))
            .send()
            .await
            .map_err(|e| format!("아이템 거래소 사전 정규화 실패: {e}"))?;
        if !resp.status().is_success() {
            return Err(format!("거래소 사전 정규화 오류 (HTTP {})", resp.status()));
        }
        resp.json::<TradeNormalizeResponse>()
            .await
            .map_err(|e| format!("거래소 사전 정규화 파싱 실패: {e}"))
    }
}
