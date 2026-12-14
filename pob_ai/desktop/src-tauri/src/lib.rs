// POB AGENT Desktop & Overlay Tauri 2 런타임 코어:
// - 시스템 트레이 + 수동 전역 단축키(Ctrl+Shift+D) 1회 클립보드 읽기
// - 지정 창("overlay") 전용 emit_to 전달 및 매 커맨드 호출 창 라벨 검증
// - 원격 공개 탐색 창("main")은 capability 0 + 내비게이션 가드(인증/외부 URL 차단)

mod api_client;
mod loopback_auth;
mod security;

use api_client::{OverlayApiClient, OverlayCompareOutcome, PairedBuildSummary, PairingTokenPoll};
use loopback_auth::{
    bind_loopback_listener, build_google_login_url, describe_callback_error, generate_pkce_session,
    parse_callback_request, read_http_head, write_html_result, write_plain_status,
    LoopbackCallback, LoopbackParseOutcome, LOOPBACK_TIMEOUT_SECS, MAX_STRAY_REQUESTS,
};
use security::{
    build_verified_pairing_url, is_allowed_main_webview_url, resolve_api_origin,
    validate_poe_clipboard, DeviceTokenStore,
};
use serde::Serialize;
use serde_json::Value;
use std::sync::Arc;
use std::time::Duration;
use tauri::menu::{MenuBuilder, MenuItemBuilder};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, State, WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use tauri_plugin_clipboard_manager::ClipboardExt;
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};
use tauri_plugin_opener::OpenerExt;
use tokio::sync::{oneshot, Mutex};
use url::Url;

const OVERLAY_LABEL: &str = "overlay";
const MAIN_LABEL: &str = "main";
const DEFAULT_HOTKEY_TEXT: &str = "Ctrl+Shift+D";

struct PendingPairing {
    device_code: String,
    user_code: String,
}

pub struct AppState {
    api: OverlayApiClient,
    store: DeviceTokenStore,
    pending_pairing: Mutex<Option<PendingPairing>>,
    pending_google_login: Mutex<Option<oneshot::Sender<()>>>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct GoogleAuthUpdatePayload {
    pub status: String,
    pub message: Option<String>,
    pub state: Option<OverlayConnectionState>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct OverlayConnectionState {
    pub api_origin: String,
    pub hotkey: String,
    pub paired: bool,
    pub user_name: Option<String>,
    pub device_name: Option<String>,
    pub active_build: Option<PairedBuildSummary>,
    pub builds: Vec<PairedBuildSummary>,
    pub status_error: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PairingStartResult {
    pub user_code: String,
    pub expires_in: u64,
    pub interval: u64,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PairingPollResult {
    pub status: String,
    pub retry_after: Option<u64>,
    pub message: Option<String>,
    pub state: Option<OverlayConnectionState>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ClipboardCapturePayload {
    pub text: Option<String>,
    pub rejected_reason: Option<String>,
}

/// 모든 로컬 커맨드는 반드시 로컬 번들 `overlay` 창에서만 호출할 수 있도록 강제 검증한다.
fn ensure_overlay_window(window: &WebviewWindow) -> Result<(), String> {
    if window.label() != OVERLAY_LABEL {
        return Err("허용되지 않은 창에서의 커맨드 호출입니다.".into());
    }
    let current_url = window.url().map_err(|_| "창 출처를 확인할 수 없습니다.")?;
    let local_ok = match current_url.scheme() {
        "tauri" => true,
        "http" | "https" => matches!(
            current_url.host_str(),
            Some("tauri.localhost") | Some("localhost") | Some("127.0.0.1")
        ),
        _ => false,
    };
    if !local_ok {
        return Err("원격 출처에서는 로컬 오버레이 커맨드를 호출할 수 없습니다.".into());
    }
    Ok(())
}

fn default_device_name() -> String {
    let host = std::env::var("COMPUTERNAME")
        .or_else(|_| std::env::var("HOSTNAME"))
        .unwrap_or_else(|_| "Windows PC".into());
    format!("POB AGENT Overlay ({host})")
}

async fn fetch_connection_state(state: &AppState) -> OverlayConnectionState {
    let base = OverlayConnectionState {
        api_origin: state.api.origin().to_string(),
        hotkey: DEFAULT_HOTKEY_TEXT.to_string(),
        paired: false,
        user_name: None,
        device_name: None,
        active_build: None,
        builds: Vec::new(),
        status_error: None,
    };

    let token = match state.store.load() {
        Ok(Some(t)) => t,
        Ok(None) => return base,
        Err(err) => {
            return OverlayConnectionState {
                status_error: Some(err),
                ..base
            }
        }
    };

    match state.api.get_me(&token).await {
        Ok(Ok(me)) => OverlayConnectionState {
            paired: true,
            user_name: Some(me.user.name),
            device_name: Some(me.device_name),
            active_build: me.build,
            builds: me.builds,
            ..base
        },
        Ok(Err(status)) => {
            if status == reqwest::StatusCode::UNAUTHORIZED {
                let _ = state.store.clear();
                OverlayConnectionState {
                    status_error: Some("기기 연결이 만료되거나 해지되어 연결을 초기화했습니다.".into()),
                    ..base
                }
            } else {
                OverlayConnectionState {
                    paired: true,
                    status_error: Some(
                        "선택한 빌드에 접근할 수 없습니다. 다른 빌드를 선택하거나 다시 연결해 주세요.".into(),
                    ),
                    ..base
                }
            }
        }
        Err(err) => OverlayConnectionState {
            paired: true,
            status_error: Some(err),
            ..base
        },
    }
}

fn show_overlay_window(app: &AppHandle) {
    if let Some(win) = app.get_webview_window(OVERLAY_LABEL) {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
    }
}

fn capture_clipboard_once(app: &AppHandle) -> ClipboardCapturePayload {
    match app.clipboard().read_text() {
        Ok(raw) => match validate_poe_clipboard(&raw) {
            Ok(valid) => ClipboardCapturePayload {
                text: Some(valid),
                rejected_reason: None,
            },
            Err(reason) => ClipboardCapturePayload {
                text: None,
                rejected_reason: Some(reason),
            },
        },
        Err(err) => ClipboardCapturePayload {
            text: None,
            rejected_reason: Some(format!("클립보드 읽기 실패: {err}")),
        },
    }
}

/// 원격 공개 탐색 전용 `main` 창을 연다(remote capability 0 + OAuth/외부 도메인 내비게이션 차단).
fn open_public_main_window(app: &AppHandle, api_origin: &str) {
    if let Some(win) = app.get_webview_window(MAIN_LABEL) {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
        return;
    }
    let Ok(url) = Url::parse(api_origin) else {
        return;
    };
    let guard_origin = api_origin.to_string();
    let app_for_nav = app.clone();
    let _ = WebviewWindowBuilder::new(app, MAIN_LABEL, WebviewUrl::External(url))
        .title("POB AGENT — Public Web Explorer")
        .inner_size(1280.0, 820.0)
        .on_navigation(move |next_url| {
            if is_allowed_main_webview_url(&guard_origin, next_url) {
                true
            } else {
                // 인증(/api/auth/, /overlay/pair) 또는 검증된 외부 이동은 임베디드 WebView2를 차단하고 시스템 브라우저를 유도한다.
                if next_url.origin().ascii_serialization() == guard_origin
                    && (next_url.path().starts_with("/api/auth/")
                        || next_url.path().starts_with("/overlay/pair"))
                {
                    let _ = app_for_nav
                        .opener()
                        .open_url(next_url.as_str(), None::<&str>);
                }
                false
            }
        })
        .build();
}

#[tauri::command]
async fn overlay_get_state(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<OverlayConnectionState, String> {
    ensure_overlay_window(&window)?;
    Ok(fetch_connection_state(&state).await)
}

#[tauri::command]
async fn overlay_read_clipboard_once(
    app: AppHandle,
    window: WebviewWindow,
) -> Result<ClipboardCapturePayload, String> {
    ensure_overlay_window(&window)?;
    Ok(capture_clipboard_once(&app))
}

#[tauri::command]
async fn overlay_lookup_economy(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    game: String,
    name: String,
    kind: String,
    base: Option<String>,
    corrupted: Option<bool>,
) -> Result<Value, String> {
    ensure_overlay_window(&window)?;
    state
        .api
        .lookup_economy(&game, &name, &kind, base.as_deref(), corrupted)
        .await
}

#[tauri::command]
async fn overlay_compare_slots(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    raw: String,
) -> Result<OverlayCompareOutcome, String> {
    ensure_overlay_window(&window)?;
    let validated = validate_poe_clipboard(&raw)?;
    let Some(token) = state.store.load()? else {
        return Ok(OverlayCompareOutcome {
            ok: false,
            data: None,
            blocked_normalization: None,
            error_code: Some("not_paired".into()),
            error_message: Some("계정 빌드가 아직 연결되지 않았습니다.".into()),
        });
    };
    let outcome = state.api.compare_slots(&token, &validated).await?;
    if outcome.error_code.as_deref() == Some("auth_invalid") {
        let _ = state.store.clear();
    }
    Ok(outcome)
}

/// 시스템 브라우저로 Google OAuth(RFC 8252 루프백 + PKCE S256) 로그인을 시작한다.
/// 콜백 수신 후 서버 토큰 교환 및 Windows DPAPI 암호화 저장까지 모두 성공해야 브라우저에 완료 화면을 반환한다.
#[tauri::command]
async fn overlay_start_google_login(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<(), String> {
    ensure_overlay_window(&window)?;

    // 기존 진행 중 로그인 리스너가 있으면 즉시 정리한다.
    {
        let mut guard = state.pending_google_login.lock().await;
        if let Some(prev) = guard.take() {
            let _ = prev.send(());
        }
    }

    let session = generate_pkce_session()?;
    let (listener, port) = bind_loopback_listener().await?;
    let login_url = build_google_login_url(
        state.api.origin(),
        port,
        &session,
        env!("CARGO_PKG_VERSION"),
    )?;

    let (cancel_tx, mut cancel_rx) = oneshot::channel::<()>();
    {
        let mut guard = state.pending_google_login.lock().await;
        *guard = Some(cancel_tx);
    }

    // 시스템 기본 브라우저에서만 Google 로그인을 수행한다(임베디드 WebView2 금지).
    if let Err(err) = app.opener().open_url(&login_url, None::<&str>) {
        let mut guard = state.pending_google_login.lock().await;
        *guard = None;
        return Err(format!("시스템 브라우저 열기 실패: {err}"));
    }

    let app_clone = app.clone();
    let state_clone = state.inner().clone();

    tauri::async_runtime::spawn(async move {
        let deadline = tokio::time::Instant::now() + Duration::from_secs(LOOPBACK_TIMEOUT_SECS);
        let mut stray_count = 0usize;

        loop {
            let accept_res = tokio::select! {
                _ = &mut cancel_rx => {
                    return;
                }
                _ = tokio::time::sleep_until(deadline) => {
                    let mut guard = state_clone.pending_google_login.lock().await;
                    *guard = None;
                    let _ = app_clone.emit_to(
                        OVERLAY_LABEL,
                        "overlay-auth-updated",
                        GoogleAuthUpdatePayload {
                            status: "timeout".into(),
                            message: Some("Google 로그인 대기 시간이 만료되었습니다. 다시 시도해 주세요.".into()),
                            state: None,
                        },
                    );
                    return;
                }
                res = listener.accept() => res,
            };

            let Ok((mut stream, _peer)) = accept_res else {
                continue;
            };

            let Ok(raw_head) = read_http_head(&mut stream).await else {
                write_plain_status(&mut stream, 400, "Bad Request").await;
                stray_count += 1;
                if stray_count >= MAX_STRAY_REQUESTS {
                    break;
                }
                continue;
            };

            match parse_callback_request(&raw_head, port, &session.state) {
                LoopbackParseOutcome::Ignore { status, reason } => {
                    // /favicon.ico나 잘못된 요청은 리스너를 종료하지 않고 무시한다.
                    write_plain_status(&mut stream, status, reason).await;
                    stray_count += 1;
                    if stray_count >= MAX_STRAY_REQUESTS {
                        break;
                    }
                    continue;
                }
                LoopbackParseOutcome::Matched(LoopbackCallback::Error(err_code)) => {
                    let msg = describe_callback_error(&err_code);
                    let is_cancel = err_code == "cancelled";
                    write_html_result(
                        &mut stream,
                        200,
                        "OK",
                        if is_cancel {
                            "Google 로그인 취소"
                        } else {
                            "Google 로그인을 완료할 수 없습니다"
                        },
                        &msg,
                        false,
                    )
                    .await;
                    let mut guard = state_clone.pending_google_login.lock().await;
                    *guard = None;
                    let _ = app_clone.emit_to(
                        OVERLAY_LABEL,
                        "overlay-auth-updated",
                        GoogleAuthUpdatePayload {
                            status: if is_cancel { "cancelled" } else { "error" }.into(),
                            message: Some(msg),
                            state: None,
                        },
                    );
                    show_overlay_window(&app_clone);
                    return;
                }
                LoopbackParseOutcome::Matched(LoopbackCallback::Code(code)) => {
                    // 토큰 교환 + DPAPI 저장까지 완료된 뒤에만 브라우저에 성공 화면을 응답한다.
                    match state_clone
                        .api
                        .exchange_auth_code(&code, &session.code_verifier)
                        .await
                    {
                        Ok(exchanged) => match state_clone.store.save(&exchanged.device_token) {
                            Ok(()) => {
                                let conn_state = OverlayConnectionState {
                                    api_origin: state_clone.api.origin().to_string(),
                                    hotkey: DEFAULT_HOTKEY_TEXT.to_string(),
                                    paired: true,
                                    user_name: Some(exchanged.user.name),
                                    device_name: Some(exchanged.device_name),
                                    active_build: exchanged.build,
                                    builds: exchanged.builds,
                                    status_error: None,
                                };
                                write_html_result(
                                    &mut stream,
                                    200,
                                    "OK",
                                    "POB AGENT 로그인 완료",
                                    "Google 계정이 연결되었습니다. 이제 이 탭을 닫고 데스크톱 오버레이로 돌아가세요.",
                                    true,
                                )
                                .await;
                                let mut guard = state_clone.pending_google_login.lock().await;
                                *guard = None;
                                let _ = app_clone.emit_to(
                                    OVERLAY_LABEL,
                                    "overlay-auth-updated",
                                    GoogleAuthUpdatePayload {
                                        status: "approved".into(),
                                        message: None,
                                        state: Some(conn_state),
                                    },
                                );
                                show_overlay_window(&app_clone);
                                return;
                            }
                            Err(dpapi_err) => {
                                write_html_result(
                                    &mut stream,
                                    500,
                                    "Internal Server Error",
                                    "기기 인증 저장 실패",
                                    &dpapi_err,
                                    false,
                                )
                                .await;
                                let mut guard = state_clone.pending_google_login.lock().await;
                                *guard = None;
                                let _ = app_clone.emit_to(
                                    OVERLAY_LABEL,
                                    "overlay-auth-updated",
                                    GoogleAuthUpdatePayload {
                                        status: "error".into(),
                                        message: Some(dpapi_err),
                                        state: None,
                                    },
                                );
                                return;
                            }
                        },
                        Err(exchange_err) => {
                            write_html_result(
                                &mut stream,
                                400,
                                "Bad Request",
                                "Google 로그인 검증 실패",
                                &exchange_err,
                                false,
                            )
                            .await;
                            let mut guard = state_clone.pending_google_login.lock().await;
                            *guard = None;
                            let _ = app_clone.emit_to(
                                OVERLAY_LABEL,
                                "overlay-auth-updated",
                                GoogleAuthUpdatePayload {
                                    status: "error".into(),
                                    message: Some(exchange_err),
                                    state: None,
                                },
                            );
                            show_overlay_window(&app_clone);
                            return;
                        }
                    }
                }
            }
        }

        let mut guard = state_clone.pending_google_login.lock().await;
        *guard = None;
        let _ = app_clone.emit_to(
            OVERLAY_LABEL,
            "overlay-auth-updated",
            GoogleAuthUpdatePayload {
                status: "error".into(),
                message: Some("유효하지 않은 로컬 요청이 반복되어 로그인을 중단했습니다.".into()),
                state: None,
            },
        );
    });

    Ok(())
}

#[tauri::command]
async fn overlay_cancel_google_login(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<(), String> {
    ensure_overlay_window(&window)?;
    let mut guard = state.pending_google_login.lock().await;
    if let Some(tx) = guard.take() {
        let _ = tx.send(());
    }
    Ok(())
}

#[tauri::command]
async fn overlay_start_pairing(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<PairingStartResult, String> {
    ensure_overlay_window(&window)?;
    let device_name = default_device_name();
    let started = state.api.start_pairing(&device_name).await?;
    let verified_url = build_verified_pairing_url(
        state.api.origin(),
        &started.verification_url,
        &started.user_code,
    )?;

    {
        let mut guard = state.pending_pairing.lock().await;
        *guard = Some(PendingPairing {
            device_code: started.device_code,
            user_code: started.user_code.clone(),
        });
    }

    // 시스템 기본 브라우저에서만 Google OAuth 및 페어링 승인을 수행한다(임베디드 WebView2 금지).
    app.opener()
        .open_url(&verified_url, None::<&str>)
        .map_err(|e| format!("시스템 브라우저 열기 실패: {e}"))?;

    Ok(PairingStartResult {
        user_code: started.user_code,
        expires_in: started.expires_in,
        interval: started.interval,
    })
}

#[tauri::command]
async fn overlay_poll_pairing(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<PairingPollResult, String> {
    ensure_overlay_window(&window)?;
    let pending_code = {
        let guard = state.pending_pairing.lock().await;
        guard.as_ref().map(|p| (p.device_code.clone(), p.user_code.clone()))
    };
    let Some((device_code, _user_code)) = pending_code else {
        return Ok(PairingPollResult {
            status: "expired".into(),
            retry_after: None,
            message: Some("진행 중인 페어링 요청이 없습니다.".into()),
            state: None,
        });
    };

    match state.api.poll_pairing(&device_code).await? {
        PairingTokenPoll::Pending => Ok(PairingPollResult {
            status: "authorization_pending".into(),
            retry_after: None,
            message: None,
            state: None,
        }),
        PairingTokenPoll::SlowDown { retry_after } => Ok(PairingPollResult {
            status: "slow_down".into(),
            retry_after: Some(retry_after),
            message: None,
            state: None,
        }),
        PairingTokenPoll::Approved { device_token } => {
            state.store.save(&device_token)?;
            {
                let mut guard = state.pending_pairing.lock().await;
                *guard = None;
            }
            let conn_state = fetch_connection_state(&state).await;
            Ok(PairingPollResult {
                status: "approved".into(),
                retry_after: None,
                message: None,
                state: Some(conn_state),
            })
        }
        PairingTokenPoll::Denied(msg) => {
            let mut guard = state.pending_pairing.lock().await;
            *guard = None;
            Ok(PairingPollResult {
                status: "denied".into(),
                retry_after: None,
                message: Some(msg),
                state: None,
            })
        }
        PairingTokenPoll::Expired(msg) => {
            let mut guard = state.pending_pairing.lock().await;
            *guard = None;
            Ok(PairingPollResult {
                status: "expired".into(),
                retry_after: None,
                message: Some(msg),
                state: None,
            })
        }
    }
}

#[tauri::command]
async fn overlay_switch_build(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    session_id: String,
) -> Result<OverlayConnectionState, String> {
    ensure_overlay_window(&window)?;
    let Some(token) = state.store.load()? else {
        return Err("연결된 기기 토큰이 없습니다.".into());
    };
    let me = state.api.switch_build(&token, &session_id).await?;
    Ok(OverlayConnectionState {
        api_origin: state.api.origin().to_string(),
        hotkey: DEFAULT_HOTKEY_TEXT.to_string(),
        paired: true,
        user_name: Some(me.user.name),
        device_name: Some(me.device_name),
        active_build: me.build,
        builds: me.builds,
        status_error: None,
    })
}

#[tauri::command]
async fn overlay_revoke_pairing(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<OverlayConnectionState, String> {
    ensure_overlay_window(&window)?;
    if let Ok(Some(token)) = state.store.load() {
        let _ = state.api.revoke(&token).await;
    }
    let _ = state.store.clear();
    {
        let mut guard = state.pending_pairing.lock().await;
        *guard = None;
    }
    {
        let mut guard = state.pending_google_login.lock().await;
        if let Some(tx) = guard.take() {
            let _ = tx.send(());
        }
    }
    Ok(fetch_connection_state(&state).await)
}

#[tauri::command]
async fn overlay_hide(window: WebviewWindow) -> Result<(), String> {
    ensure_overlay_window(&window)?;
    window
        .hide()
        .map_err(|e| format!("오버레이 숨김 실패: {e}"))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let origin_env = std::env::var("POB_AGENT_API_ORIGIN").ok();
    let api_origin = resolve_api_origin(origin_env.as_deref());
    let api = OverlayApiClient::new(api_origin.clone()).expect("failed to init overlay api client");
    let store = DeviceTokenStore::default_store().expect("failed to init DPAPI token store");
    let shared_state = Arc::new(AppState {
        api,
        store,
        pending_pairing: Mutex::new(None),
        pending_google_login: Mutex::new(None),
    });

    let hotkey = Shortcut::new(Some(Modifiers::CONTROL | Modifiers::SHIFT), Code::KeyD);
    let tray_origin = api_origin.clone();

    tauri::Builder::default()
        .manage(shared_state)
        .plugin(tauri_plugin_clipboard_manager::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(move |app, shortcut, event| {
                    if shortcut == &hotkey && event.state() == ShortcutState::Pressed {
                        // 수동 단축키 1회 입력 시 클립보드를 1회만 읽고 지정된 overlay 창에만 최소 payload를 전달한다.
                        let payload = capture_clipboard_once(app);
                        show_overlay_window(app);
                        let _ = app.emit_to(OVERLAY_LABEL, "overlay-clipboard-item", payload);
                    }
                })
                .build(),
        )
        .setup(move |app| {
            // 전역 단축키 등록 (Ctrl+Shift+D)
            let _ = app.global_shortcut().register(hotkey);

            // 시스템 트레이 메뉴 구성
            let show_overlay = MenuItemBuilder::with_id("show_overlay", "오버레이 열기 (Ctrl+Shift+D)")
                .build(app)?;
            let open_web = MenuItemBuilder::with_id("open_web", "POB AGENT 웹 보기 (공개 탐색)")
                .build(app)?;
            let quit = MenuItemBuilder::with_id("quit", "종료").build(app)?;
            let menu = MenuBuilder::new(app)
                .items(&[&show_overlay, &open_web, &quit])
                .build()?;

            let menu_origin = tray_origin.clone();
            let mut tray_builder = TrayIconBuilder::with_id("pob-agent-tray")
                .menu(&menu)
                .tooltip("POB AGENT Overlay (Ctrl+Shift+D)")
                .on_menu_event(move |app, event| match event.id().as_ref() {
                    "show_overlay" => show_overlay_window(app),
                    "open_web" => open_public_main_window(app, &menu_origin),
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_overlay_window(tray.app_handle());
                    }
                });

            if let Some(icon) = app.default_window_icon().cloned() {
                tray_builder = tray_builder.icon(icon);
            }
            tray_builder.build(app)?;

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            overlay_get_state,
            overlay_read_clipboard_once,
            overlay_lookup_economy,
            overlay_compare_slots,
            overlay_start_google_login,
            overlay_cancel_google_login,
            overlay_start_pairing,
            overlay_poll_pairing,
            overlay_switch_build,
            overlay_revoke_pairing,
            overlay_hide,
        ])
        .run(tauri::generate_context!())
        .expect("error while running POB AGENT Desktop");
}
