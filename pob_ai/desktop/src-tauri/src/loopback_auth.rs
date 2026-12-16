// RFC 8252 로컬 루프백 + PKCE S256 Google 로그인 모듈:
// - 127.0.0.1:0 임시 리스너 바인딩(포트 1024..=65535)
// - 브라우저 기록에 PC명을 남기지 않도록 일반 device_name만 쿼리에 전달
// - Host(127.0.0.1:{port})·메서드(GET)·경로(/callback)·중복 쿼리·상수시간 state 검증
// - /favicon.ico 등 엉뚱한 요청에는 리스너를 종료하지 않고 무시
// - /api/overlay/auth/exchange + DPAPI 토큰 저장이 모두 끝난 뒤에만 브라우저에 성공 HTML 응답

use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use base64::Engine;
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use std::time::Duration;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use url::Url;

pub const GENERIC_OVERLAY_DEVICE_NAME: &str = "POB AGENT Overlay";
pub const GENERIC_DESKTOP_DEVICE_NAME: &str = "POB AGENT Desktop";
pub const DESKTOP_REDEEM_COOKIE_NAME: &str = "pob_desktop_redeem";
pub const DESKTOP_REDEEM_PATH: &str = "/api/auth/desktop/redeem";
pub const LOOPBACK_TIMEOUT_SECS: u64 = 180;
pub const MAX_STRAY_REQUESTS: usize = 24;
const MAX_HTTP_HEADER_BYTES: usize = 8192;

#[derive(Debug, Clone)]
pub struct PkceAuthSession {
    pub code_verifier: String,
    pub code_challenge: String,
    pub state: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum LoopbackCallback {
    Code(String),
    Error(String),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum LoopbackParseOutcome {
    Matched(LoopbackCallback),
    Ignore { status: u16, reason: &'static str },
}

pub fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff = 0u8;
    for (&x, &y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

pub fn generate_pkce_session() -> Result<PkceAuthSession, String> {
    let mut verifier_bytes = [0u8; 48];
    getrandom::getrandom(&mut verifier_bytes)
        .map_err(|e| format!("PKCE 난수 생성 실패: {e}"))?;
    let code_verifier = URL_SAFE_NO_PAD.encode(verifier_bytes); // 64자 (RFC 7636: 43~128자)

    let digest = Sha256::digest(code_verifier.as_bytes());
    let code_challenge = URL_SAFE_NO_PAD.encode(digest); // 43자

    let mut state_bytes = [0u8; 32];
    getrandom::getrandom(&mut state_bytes)
        .map_err(|e| format!("OAuth state 난수 생성 실패: {e}"))?;
    let state = URL_SAFE_NO_PAD.encode(state_bytes); // 43자

    Ok(PkceAuthSession {
        code_verifier,
        code_challenge,
        state,
    })
}

pub fn build_google_login_url(
    api_origin: &str,
    port: u16,
    session: &PkceAuthSession,
    app_version: &str,
) -> Result<String, String> {
    build_loopback_start_url(
        api_origin,
        "/api/overlay/auth/start",
        GENERIC_OVERLAY_DEVICE_NAME,
        port,
        session,
        app_version,
    )
}

/// 앱 웹 창(`main`) + 오버레이 통합 로그인용 `/api/auth/desktop/start` URL을 생성한다.
/// 복귀 경로(next)는 URL에 싣지 않고 Rust 메모리에만 안전하게 보관한다.
pub fn build_desktop_web_login_url(
    api_origin: &str,
    port: u16,
    session: &PkceAuthSession,
    app_version: &str,
) -> Result<String, String> {
    build_loopback_start_url(
        api_origin,
        "/api/auth/desktop/start",
        GENERIC_DESKTOP_DEVICE_NAME,
        port,
        session,
        app_version,
    )
}

fn build_loopback_start_url(
    api_origin: &str,
    start_path: &str,
    device_name: &str,
    port: u16,
    session: &PkceAuthSession,
    app_version: &str,
) -> Result<String, String> {
    if port < 1024 {
        return Err("허용되지 않은 루프백 포트 범위입니다.".into());
    }
    let expected = Url::parse(api_origin).map_err(|_| "유효하지 않은 API 오리진입니다.")?;
    let mut target = expected
        .join(start_path)
        .map_err(|_| "로그인 시작 경로를 구성할 수 없습니다.")?;
    if target.origin() != expected.origin() {
        return Err("로그인 URL 오리진이 고정 서버와 일치하지 않아 차단했습니다.".into());
    }
    {
        let mut pairs = target.query_pairs_mut();
        pairs.append_pair("port", &port.to_string());
        pairs.append_pair("state", &session.state);
        pairs.append_pair("code_challenge", &session.code_challenge);
        pairs.append_pair("code_challenge_method", "S256");
        // 브라우저 기록 노출 방지를 위해 PC명 대신 일반 앱 이름만 전달한다.
        pairs.append_pair("device_name", device_name);
        pairs.append_pair("app_version", app_version);
        pairs.append_pair("passive_access", "1");
    }
    Ok(target.to_string())
}

/// `main` 웹 창 로그인 후 돌아갈 안전한 상대 경로만 선별한다(오픈 리다이렉트·/api/ 경로 차단).
pub fn sanitize_safe_return_path(raw: Option<&str>) -> Option<String> {
    let path = raw?.trim();
    if path.is_empty()
        || path == "/"
        || !path.starts_with('/')
        || path.starts_with("//")
        || path.starts_with("/\\")
        || path.starts_with("/api/")
        || path.starts_with("/overlay/pair")
        || path.contains('\r')
        || path.contains('\n')
        || path.len() > 256
    {
        return None;
    }
    Some(path.to_string())
}

/// 1회용 30초 `pob_desktop_redeem` HttpOnly 쿠키와 정확한 `/api/auth/desktop/redeem` URL을 생성한다.
/// URL에 `?ticket=`을 절대 싣지 않으며, `main` WebView2 쿠키 저장소에만 직접 주입한다.
pub fn build_desktop_redeem_cookie(
    api_origin: &str,
    ticket: &str,
) -> Result<(tauri::webview::cookie::Cookie<'static>, Url), String> {
    if !is_valid_code_token(ticket) {
        return Err("서버가 반환한 데스크톱 세션 티켓 형식이 올바르지 않습니다.".into());
    }
    let expected = Url::parse(api_origin).map_err(|_| "유효하지 않은 API 오리진입니다.")?;
    let host = expected
        .host_str()
        .filter(|h| !h.is_empty() && !h.starts_with('.') && !h.contains(':'))
        .ok_or("유효한 API 호스트를 확인할 수 없습니다.")?
        .to_string();
    let redeem_url = expected
        .join(DESKTOP_REDEEM_PATH)
        .map_err(|_| "세션 교환 경로를 구성할 수 없습니다.")?;
    if redeem_url.origin() != expected.origin()
        || redeem_url.path() != DESKTOP_REDEEM_PATH
        || redeem_url.query().is_some()
        || redeem_url.fragment().is_some()
    {
        return Err("세션 교환 URL 검증에 실패했습니다.".into());
    }

    let secure = expected.scheme() == "https";
    let cookie = tauri::webview::cookie::Cookie::build((
        DESKTOP_REDEEM_COOKIE_NAME,
        ticket.to_string(),
    ))
    .domain(host)
    .path(DESKTOP_REDEEM_PATH)
    .http_only(true)
    .same_site(tauri::webview::cookie::SameSite::Lax)
    .secure(secure)
    .max_age(tauri::webview::cookie::time::Duration::seconds(30))
    .build();

    Ok((cookie, redeem_url))
}

pub async fn bind_loopback_listener() -> Result<(TcpListener, u16), String> {
    let listener = TcpListener::bind(("127.0.0.1", 0))
        .await
        .map_err(|e| format!("로컬 로그인 수신 포트 열기 실패: {e}"))?;
    let port = listener
        .local_addr()
        .map_err(|e| format!("로컬 포트 확인 실패: {e}"))?
        .port();
    if port < 1024 {
        return Err("임시 포트 번호가 허용 범위(1024~65535) 밖입니다.".into());
    }
    Ok((listener, port))
}

fn is_valid_code_token(raw: &str) -> bool {
    raw.len() == 43
        && raw
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
}

fn is_valid_error_slug(raw: &str) -> bool {
    !raw.is_empty()
        && raw.len() <= 64
        && raw
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

/// 단일 HTTP/1.1 요청 헤더 블록을 엄격히 검증해 유효한 루프백 콜백만 통과시킨다.
pub fn parse_callback_request(
    raw: &[u8],
    expected_port: u16,
    expected_state: &str,
) -> LoopbackParseOutcome {
    let Ok(text) = std::str::from_utf8(raw) else {
        return LoopbackParseOutcome::Ignore {
            status: 400,
            reason: "Bad Request",
        };
    };
    let head = match text.split_once("\r\n\r\n") {
        Some((h, _)) => h,
        None => {
            return LoopbackParseOutcome::Ignore {
                status: 400,
                reason: "Bad Request",
            }
        }
    };
    let mut lines = head.split("\r\n");
    let Some(req_line) = lines.next() else {
        return LoopbackParseOutcome::Ignore {
            status: 400,
            reason: "Bad Request",
        };
    };
    let mut parts = req_line.split(' ');
    let (Some(method), Some(target), Some(version), None) =
        (parts.next(), parts.next(), parts.next(), parts.next())
    else {
        return LoopbackParseOutcome::Ignore {
            status: 400,
            reason: "Bad Request",
        };
    };
    if !version.starts_with("HTTP/1.") {
        return LoopbackParseOutcome::Ignore {
            status: 400,
            reason: "Bad Request",
        };
    }
    if method != "GET" {
        return LoopbackParseOutcome::Ignore {
            status: 405,
            reason: "Method Not Allowed",
        };
    }
    if !target.starts_with('/') {
        return LoopbackParseOutcome::Ignore {
            status: 400,
            reason: "Bad Request",
        };
    }

    // DNS 리바인딩 방지: Host 헤더는 정확히 1개이며 127.0.0.1:{expected_port}와 일치해야 한다.
    let expected_host = format!("127.0.0.1:{expected_port}");
    let mut host_value: Option<String> = None;
    for line in lines {
        if line.is_empty() {
            continue;
        }
        let Some((name, val)) = line.split_once(':') else {
            return LoopbackParseOutcome::Ignore {
                status: 400,
                reason: "Bad Request",
            };
        };
        if name.trim().eq_ignore_ascii_case("host") {
            if host_value.is_some() {
                return LoopbackParseOutcome::Ignore {
                    status: 400,
                    reason: "Bad Request",
                };
            }
            host_value = Some(val.trim().to_ascii_lowercase());
        }
    }
    if host_value.as_deref() != Some(expected_host.as_str()) {
        return LoopbackParseOutcome::Ignore {
            status: 400,
            reason: "Bad Request",
        };
    }

    let Ok(parsed_url) = Url::parse(&format!("http://{expected_host}{target}")) else {
        return LoopbackParseOutcome::Ignore {
            status: 400,
            reason: "Bad Request",
        };
    };
    if parsed_url.path() != "/callback" {
        return LoopbackParseOutcome::Ignore {
            status: 404,
            reason: "Not Found",
        };
    }

    // 중복 쿼리 키 차단 + 허용 키(code/error/state)만 수락 + 상수시간 state 검증
    let mut seen_keys = HashSet::new();
    let mut code: Option<String> = None;
    let mut error: Option<String> = None;
    let mut state: Option<String> = None;

    for (k, v) in parsed_url.query_pairs() {
        let key = k.into_owned();
        if !seen_keys.insert(key.clone()) {
            return LoopbackParseOutcome::Ignore {
                status: 400,
                reason: "Bad Request",
            };
        }
        match key.as_str() {
            "code" => code = Some(v.into_owned()),
            "error" => error = Some(v.into_owned()),
            "state" => state = Some(v.into_owned()),
            _ => {
                return LoopbackParseOutcome::Ignore {
                    status: 400,
                    reason: "Bad Request",
                };
            }
        }
    }

    let Some(received_state) = state else {
        return LoopbackParseOutcome::Ignore {
            status: 400,
            reason: "Bad Request",
        };
    };
    if !constant_time_eq(received_state.as_bytes(), expected_state.as_bytes()) {
        return LoopbackParseOutcome::Ignore {
            status: 400,
            reason: "Bad Request",
        };
    }

    match (code, error) {
        (Some(c), None) if is_valid_code_token(&c) => {
            LoopbackParseOutcome::Matched(LoopbackCallback::Code(c))
        }
        (None, Some(e)) if is_valid_error_slug(&e) => {
            LoopbackParseOutcome::Matched(LoopbackCallback::Error(e))
        }
        _ => LoopbackParseOutcome::Ignore {
            status: 400,
            reason: "Bad Request",
        },
    }
}

/// 소켓에서 HTTP 요청 헤더를 상한(8KB) 및 타임아웃(5초) 내에서 읽는다.
pub async fn read_http_head(stream: &mut TcpStream) -> Result<Vec<u8>, ()> {
    let mut buf = Vec::with_capacity(1024);
    let mut chunk = [0u8; 1024];
    let read_fut = async {
        while buf.len() < MAX_HTTP_HEADER_BYTES {
            let n = stream.read(&mut chunk).await.map_err(|_| ())?;
            if n == 0 {
                break;
            }
            buf.extend_from_slice(&chunk[..n]);
            if buf.windows(4).any(|w| w == b"\r\n\r\n") {
                break;
            }
        }
        Ok::<Vec<u8>, ()>(buf)
    };
    match tokio::time::timeout(Duration::from_secs(5), read_fut).await {
        Ok(Ok(data)) if !data.is_empty() => Ok(data),
        _ => Err(()),
    }
}

pub async fn write_plain_status(stream: &mut TcpStream, status: u16, reason: &str) {
    let body = format!("{status} {reason}");
    let resp = format!(
        "HTTP/1.1 {status} {reason}\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: {}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    let _ = stream.write_all(resp.as_bytes()).await;
    let _ = stream.shutdown().await;
}

fn escape_html(raw: &str) -> String {
    raw.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

pub async fn write_html_result(
    stream: &mut TcpStream,
    status: u16,
    reason: &str,
    title: &str,
    detail: &str,
    ok: bool,
) {
    let accent = if ok { "#7ee098" } else { "#f08a8a" };
    let badge = if ok { "로그인 완료" } else { "로그인 실패" };
    let title_esc = escape_html(title);
    let detail_esc = escape_html(detail);
    let body = format!(
        "<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>POB AGENT — {title_esc}</title><style>body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#0a090d;color:#e4dfd3;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;padding:24px;box-sizing:border-box}}.card{{max-width:420px;width:100%;padding:24px 26px;border-radius:8px;background:#131218;border:1px solid rgba(200,165,103,.32);box-shadow:0 18px 44px rgba(0,0,0,.7)}}.badge{{display:inline-block;font-size:11px;font-weight:700;letter-spacing:.4px;color:{accent};margin-bottom:8px}}h1{{margin:0 0 8px;font-size:18px;color:#f5e4bc}}p{{margin:0;font-size:13px;line-height:1.55;color:#b7afa0}}</style></head><body><main class=\"card\"><div class=\"badge\">{badge}</div><h1>{title_esc}</h1><p>{detail_esc}</p></main></body></html>"
    );
    let resp = format!(
        "HTTP/1.1 {status} {reason}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nContent-Security-Policy: default-src 'none'; style-src 'unsafe-inline'\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    let _ = stream.write_all(resp.as_bytes()).await;
    let _ = stream.shutdown().await;
}

pub fn describe_callback_error(code: &str) -> String {
    match code {
        "cancelled" => "Google 로그인을 취소했습니다.".into(),
        "oauth_not_configured" => {
            "이 서버에는 Google OAuth 설정이 비활성화되어 있습니다. (운영 서버 pobagent.com에서 로그인해 주세요.)"
                .into()
        }
        "suspended" => "정지된 계정이라 데스크톱 오버레이에 로그인할 수 없습니다.".into(),
        "oauth_failed" => "Google 로그인 검증에 실패했습니다. 다시 시도해 주세요.".into(),
        other => format!("Google 로그인 중 오류가 발생했습니다 ({other})."),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pkce_session_matches_rfc7636_s256() {
        let s = generate_pkce_session().unwrap();
        assert!((43..=128).contains(&s.code_verifier.len()));
        assert_eq!(s.code_challenge.len(), 43);
        assert_eq!(s.state.len(), 43);
        let expected_challenge = URL_SAFE_NO_PAD.encode(Sha256::digest(s.code_verifier.as_bytes()));
        assert_eq!(s.code_challenge, expected_challenge);
    }

    #[test]
    fn google_login_url_uses_generic_device_name_and_s256() {
        let s = generate_pkce_session().unwrap();
        let url_str = build_google_login_url("https://pobagent.com", 54321, &s, "0.1.0").unwrap();
        let url = Url::parse(&url_str).unwrap();
        assert_eq!(url.origin().ascii_serialization(), "https://pobagent.com");
        assert_eq!(url.path(), "/api/overlay/auth/start");
        let pairs: std::collections::HashMap<_, _> = url.query_pairs().into_owned().collect();
        assert_eq!(pairs.get("port").map(String::as_str), Some("54321"));
        assert_eq!(pairs.get("state"), Some(&s.state));
        assert_eq!(pairs.get("code_challenge"), Some(&s.code_challenge));
        assert_eq!(pairs.get("code_challenge_method").map(String::as_str), Some("S256"));
        assert_eq!(
            pairs.get("device_name").map(String::as_str),
            Some(GENERIC_OVERLAY_DEVICE_NAME)
        );
    }

    #[test]
    fn desktop_web_login_url_and_redeem_cookie_match_security_contract() {
        let s = generate_pkce_session().unwrap();
        let url_str =
            build_desktop_web_login_url("https://pobagent.com", 54321, &s, "0.1.0").unwrap();
        let url = Url::parse(&url_str).unwrap();
        assert_eq!(url.path(), "/api/auth/desktop/start");
        let pairs: std::collections::HashMap<_, _> = url.query_pairs().into_owned().collect();
        assert_eq!(pairs.get("device_name").map(String::as_str), Some(GENERIC_DESKTOP_DEVICE_NAME));
        assert!(!pairs.contains_key("next"));
        assert!(!pairs.contains_key("mode"));

        let ticket = "T".repeat(43);
        let (cookie, redeem_url) = build_desktop_redeem_cookie("https://pobagent.com", &ticket).unwrap();
        assert_eq!(cookie.name(), DESKTOP_REDEEM_COOKIE_NAME);
        assert_eq!(cookie.value(), ticket);
        assert_eq!(cookie.domain(), Some("pobagent.com"));
        assert_eq!(cookie.path(), Some(DESKTOP_REDEEM_PATH));
        assert_eq!(cookie.http_only(), Some(true));
        assert_eq!(cookie.secure(), Some(true));
        assert_eq!(cookie.same_site(), Some(tauri::webview::cookie::SameSite::Lax));
        assert_eq!(
            cookie.max_age(),
            Some(tauri::webview::cookie::time::Duration::seconds(30))
        );
        assert_eq!(redeem_url.as_str(), "https://pobagent.com/api/auth/desktop/redeem");
        assert!(build_desktop_redeem_cookie("https://pobagent.com", "short").is_err());

        let (local_cookie, _) = build_desktop_redeem_cookie("http://127.0.0.1:8765", &ticket).unwrap();
        assert_eq!(local_cookie.domain(), Some("127.0.0.1"));
        assert_eq!(local_cookie.secure(), Some(false));

        assert_eq!(sanitize_safe_return_path(Some("/b/abc123")), Some("/b/abc123".into()));
        assert_eq!(sanitize_safe_return_path(Some("/")), None);
        assert_eq!(sanitize_safe_return_path(Some("//evil.com")), None);
        assert_eq!(sanitize_safe_return_path(Some("/api/auth/desktop/redeem")), None);
    }

    #[test]
    fn callback_parser_validates_host_method_path_duplicates_and_state() {
        let state = "a".repeat(43);
        let code = "B".repeat(43);

        // 정상 콜백
        let ok_req = format!(
            "GET /callback?code={code}&state={state} HTTP/1.1\r\nHost: 127.0.0.1:45123\r\n\r\n"
        );
        assert_eq!(
            parse_callback_request(ok_req.as_bytes(), 45123, &state),
            LoopbackParseOutcome::Matched(LoopbackCallback::Code(code.clone()))
        );

        // 정상 에러 콜백
        let err_req = format!(
            "GET /callback?error=cancelled&state={state} HTTP/1.1\r\nHost: 127.0.0.1:45123\r\n\r\n"
        );
        assert_eq!(
            parse_callback_request(err_req.as_bytes(), 45123, &state),
            LoopbackParseOutcome::Matched(LoopbackCallback::Error("cancelled".into()))
        );

        // /favicon.ico -> 404 무시 (리스너 유지)
        let fav = "GET /favicon.ico HTTP/1.1\r\nHost: 127.0.0.1:45123\r\n\r\n";
        assert_eq!(
            parse_callback_request(fav.as_bytes(), 45123, &state),
            LoopbackParseOutcome::Ignore {
                status: 404,
                reason: "Not Found"
            }
        );

        // Host 불일치 (DNS rebinding 차단)
        let bad_host = format!(
            "GET /callback?code={code}&state={state} HTTP/1.1\r\nHost: evil.example:45123\r\n\r\n"
        );
        assert!(matches!(
            parse_callback_request(bad_host.as_bytes(), 45123, &state),
            LoopbackParseOutcome::Ignore { status: 400, .. }
        ));

        // POST 차단
        let post_req = format!(
            "POST /callback?code={code}&state={state} HTTP/1.1\r\nHost: 127.0.0.1:45123\r\n\r\n"
        );
        assert!(matches!(
            parse_callback_request(post_req.as_bytes(), 45123, &state),
            LoopbackParseOutcome::Ignore { status: 405, .. }
        ));

        // 중복 쿼리 키 차단
        let dup_req = format!(
            "GET /callback?code={code}&code={code}&state={state} HTTP/1.1\r\nHost: 127.0.0.1:45123\r\n\r\n"
        );
        assert!(matches!(
            parse_callback_request(dup_req.as_bytes(), 45123, &state),
            LoopbackParseOutcome::Ignore { status: 400, .. }
        ));

        // state 불일치 차단
        let wrong_state = format!(
            "GET /callback?code={code}&state={} HTTP/1.1\r\nHost: 127.0.0.1:45123\r\n\r\n",
            "z".repeat(43)
        );
        assert!(matches!(
            parse_callback_request(wrong_state.as_bytes(), 45123, &state),
            LoopbackParseOutcome::Ignore { status: 400, .. }
        ));
    }

    #[tokio::test(flavor = "current_thread")]
    async fn loopback_socket_ignores_favicon_then_serves_valid_callback() {
        let session = generate_pkce_session().unwrap();
        let (listener, port) = bind_loopback_listener().await.unwrap();
        let expected_code = "C".repeat(43);
        let state_copy = session.state.clone();
        let code_copy = expected_code.clone();

        let server = tokio::spawn(async move {
            // 1) 엉뚱한 /favicon.ico 요청은 404로 무시
            let (mut s1, _) = listener.accept().await.unwrap();
            let raw1 = read_http_head(&mut s1).await.unwrap();
            assert_eq!(
                parse_callback_request(&raw1, port, &state_copy),
                LoopbackParseOutcome::Ignore {
                    status: 404,
                    reason: "Not Found"
                }
            );
            write_plain_status(&mut s1, 404, "Not Found").await;

            // 2) 정상 콜백 요청 수신 및 완료 HTML 응답
            let (mut s2, _) = listener.accept().await.unwrap();
            let raw2 = read_http_head(&mut s2).await.unwrap();
            assert_eq!(
                parse_callback_request(&raw2, port, &state_copy),
                LoopbackParseOutcome::Matched(LoopbackCallback::Code(code_copy))
            );
            write_html_result(&mut s2, 200, "OK", "완료", "창을 닫으세요.", true).await;
        });

        let mut c1 = TcpStream::connect(("127.0.0.1", port)).await.unwrap();
        c1.write_all(
            format!("GET /favicon.ico HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n").as_bytes(),
        )
        .await
        .unwrap();
        let mut resp1 = String::new();
        c1.read_to_string(&mut resp1).await.unwrap();
        assert!(resp1.starts_with("HTTP/1.1 404 Not Found"));

        let mut c2 = TcpStream::connect(("127.0.0.1", port)).await.unwrap();
        c2.write_all(
            format!(
                "GET /callback?code={expected_code}&state={} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n",
                session.state
            )
            .as_bytes(),
        )
        .await
        .unwrap();
        let mut resp2 = String::new();
        c2.read_to_string(&mut resp2).await.unwrap();
        assert!(resp2.starts_with("HTTP/1.1 200 OK"));
        assert!(resp2.contains("Cache-Control: no-store"));
        assert!(resp2.contains("완료"));

        server.await.unwrap();
    }
}
