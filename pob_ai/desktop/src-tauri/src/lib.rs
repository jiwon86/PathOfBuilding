// POB AGENT Desktop & Overlay Tauri 2 런타임 코어:
// - 시작 시 중앙 POB AGENT 썸네일 스플래시 애니메이션 후 시스템 트레이로 자동 이동
// - 사용자 커스텀 전역 단축키(기본 Ctrl+D): 게임 포커스 상태에서 Ctrl+Alt+C(폴백 Ctrl+C) 자동 복사 후 파싱·표시
// - 로컬 overlay / tree_hud 창별 이벤트와 커맨드 접근 권한 분리
// - 원격 앱 창("main")은 capability 0 + 내비게이션 가드(시스템 브라우저 RFC 8252 OAuth + 1회용 HttpOnly 쿠키 세션 승계)

mod api_client;
mod build_planner;
mod diagnostics;
mod hotkey;
mod loopback_auth;
mod passive_hud;
mod security;
mod settings;
mod shortcuts;
mod trade_client;
mod updater;
mod window_bounds;

use api_client::{OverlayApiClient, OverlayCompareOutcome, PairedBuildSummary, PairingTokenPoll};
use hotkey::{
    clipboard_sequence, focus_poe_window_under_cursor_if_needed, is_current_process_elevated,
    is_foreground_our_process, is_poe_running_elevated, launch_self_as_admin, running_game,
    synthesize_poe_copy_and_wait, CopySynthResult,
};
use loopback_auth::{
    bind_loopback_listener, build_desktop_redeem_cookie, build_desktop_web_login_url,
    build_google_login_url, describe_callback_error, generate_pkce_session, parse_callback_request,
    read_http_head, sanitize_safe_return_path, write_html_result, write_plain_status,
    LoopbackCallback, LoopbackParseOutcome, DESKTOP_REDEEM_PATH, LOOPBACK_TIMEOUT_SECS,
    MAX_STRAY_REQUESTS,
};
use security::{
    build_verified_pairing_url, is_allowed_main_webview_url, resolve_api_origin,
    validate_poe_clipboard, DeviceTokenStore,
};
use passive_hud::{Action as HudAction, HudState, PassiveHud};
use serde::Serialize;
use serde_json::Value;
use settings::{DesktopSettings, OverlayAppSettings, OverlayAppSettingsPatch, SettingsStore};
use shortcuts::{DesktopState, HotkeyAction};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex as StdMutex};
use std::time::{Duration, Instant};
use tauri::menu::{MenuBuilder, MenuItem, MenuItemBuilder};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::webview::PageLoadEvent;
use tauri::{
    AppHandle, Emitter, Manager, PhysicalPosition, State, WebviewUrl, WebviewWindow,
    WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_clipboard_manager::ClipboardExt;
use tauri_plugin_global_shortcut::ShortcutState;
use tauri_plugin_opener::OpenerExt;
use tokio::sync::{oneshot, Mutex};
use trade_client::craft::{CraftUpsideOutcome, CraftUpsideRequest};
use trade_client::{TradeClient, TradeSearchOutcome, TradeSearchRequest};
use url::Url;

const OVERLAY_LABEL: &str = "overlay";
const TREE_HUD_LABEL: &str = "tree_hud";
const SPLASH_LABEL: &str = "splash";
const MAIN_LABEL: &str = "main";
const MAIN_USER_AGENT: &str = concat!(
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) ",
    "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0 POB-AGENT-Desktop/",
    env!("CARGO_PKG_VERSION"),
    " (MainWindow)"
);
const TRAY_ID: &str = "pob-agent-tray";
const CRAFT_HANDOFF_TTL_SECS: u64 = 30;
const CRAFT_POE2_ONLY_ERR: &str = "크래프팅 매니저는 현재 PoE 2 장비만 지원합니다.";
const CRAFT_NON_CRAFTABLE_ERR: &str =
    "일반·마법·희귀 감정된 PoE 2 장비만 크래프팅 매니저로 바로 열 수 있습니다.";

#[derive(Debug, Clone, Serialize)]
struct CraftHandoffWirePayload<'a> {
    id: u64,
    game: &'a str,
    raw: &'a str,
}

#[derive(Debug, Clone)]
struct PendingCraftHandoff {
    id: u64,
    game: String,
    raw: String,
    created_at: Instant,
}

impl PendingCraftHandoff {
    fn is_fresh(&self, now: Instant) -> bool {
        now.saturating_duration_since(self.created_at) <= Duration::from_secs(CRAFT_HANDOFF_TTL_SECS)
    }
}

struct PendingPairing {
    device_code: String,
    user_code: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum DesktopRedeemStage {
    /// 1회용 `/api/auth/desktop/redeem` 내비게이션 시작 대기
    Armed,
    /// `/api/auth/desktop/redeem` 요청이 통과되어 서버 302 리다이렉트(`/` 또는 `/?auth_error=...`)를 대기 중
    Redeeming,
    /// 서버 302가 정확한 `/` (쿼리 없음)로 이동한 것이 `on_navigation`/`Started`에서 확인됨
    RedirectedHome,
}

struct PendingDesktopRedeem {
    stage: DesktopRedeemStage,
    return_path: Option<String>,
    completion_tx: Option<oneshot::Sender<Result<Option<String>, String>>>,
}

#[derive(Clone)]
struct TrayItems {
    overlay: MenuItem<tauri::Wry>,
    craft: MenuItem<tauri::Wry>,
    hud: MenuItem<tauri::Wry>,
    unlock_hud: MenuItem<tauri::Wry>,
    main: MenuItem<tauri::Wry>,
    settings: MenuItem<tauri::Wry>,
    quit: MenuItem<tauri::Wry>,
}

pub struct AppState {
    api: OverlayApiClient,
    trade: TradeClient,
    store: DeviceTokenStore,
    settings_store: SettingsStore,
    desktop: StdMutex<DesktopState>,
    shortcut_update: Mutex<()>,
    hud: PassiveHud,
    settings_open: AtomicBool,
    capture_in_flight: AtomicBool,
    main_opening: StdMutex<()>,
    main_page_loaded: AtomicBool,
    pending_craft_handoff: StdMutex<Option<PendingCraftHandoff>>,
    next_handoff_id: AtomicU64,
    tray_items: StdMutex<Option<TrayItems>>,
    pending_pairing: Mutex<Option<PendingPairing>>,
    pending_google_login: Mutex<Option<oneshot::Sender<()>>>,
    pending_desktop_redeem: StdMutex<Option<PendingDesktopRedeem>>,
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
    pub app_version: &'static str,
    pub hotkey: String,
    pub toggle_app_hotkey: String,
    pub passive_hud_hotkey: String,
    pub craft_hotkey: String,
    pub passive_hud_hotkey_conflict: Option<String>,
    pub passive_hud_visible: bool,
    pub passive_hud_click_through: bool,
    pub hotkey_conflict: Option<String>,
    pub toggle_app_hotkey_conflict: Option<String>,
    pub craft_hotkey_conflict: Option<String>,
    pub running_game: Option<String>,
    pub settings: OverlayAppSettings,
    pub paired: bool,
    pub user_name: Option<String>,
    pub device_name: Option<String>,
    pub active_build: Option<PairedBuildSummary>,
    pub builds: Vec<PairedBuildSummary>,
    pub status_error: Option<String>,
    pub is_elevated: bool,
    pub needs_admin_for_game: bool,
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
    pub elevation_required: bool,
    pub detected_game: Option<String>,
}

fn is_local_bundle(url: &Url) -> bool {
    matches!((url.scheme(), url.host_str(), url.port()),
        ("tauri", Some("localhost"), None) | ("http" | "https", Some("tauri.localhost"), None))
        || (cfg!(debug_assertions)
            && matches!(url.scheme(), "http" | "https")
            && matches!(url.host_str(), Some("localhost" | "127.0.0.1"))
            && url.port() == Some(1420))
}

fn ensure_overlay_window(window: &WebviewWindow) -> Result<(), String> {
    if window.label() != OVERLAY_LABEL {
        return Err("허용되지 않은 창에서의 커맨드 호출입니다.".into());
    }
    ensure_guide_window(window)
}

fn ensure_guide_window(window: &WebviewWindow) -> Result<(), String> {
    let current_url = window.url().map_err(|_| "창 출처를 확인할 수 없습니다.")?;
    let valid_page = match window.label() {
        OVERLAY_LABEL => matches!(current_url.path(), "/" | "/index.html"),
        TREE_HUD_LABEL => current_url.path() == "/passive-hud.html",
        _ => false,
    };
    if !valid_page || !is_local_bundle(&current_url) {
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

impl AppState {
    fn desktop(&self) -> std::sync::MutexGuard<'_, DesktopState> {
        self.desktop.lock().expect("desktop settings lock")
    }
}

struct TrayLabelSet {
    overlay: String,
    craft: String,
    hud: String,
    unlock_hud: String,
    main: String,
    settings: String,
    quit: String,
    tooltip: String,
}

fn tray_labels(config: &DesktopSettings) -> TrayLabelSet {
    let (overlay, craft, main, settings, quit) = match config.settings.lang.as_str() {
        "en" => (
            "Open overlay",
            "Open Crafting Manager",
            "Toggle POB AGENT",
            "Settings",
            "Quit",
        ),
        "ja" => (
            "オーバーレイを開く",
            "クラフトマネージャーを開く",
            "POB AGENT を切り替え",
            "設定 (Settings)",
            "終了",
        ),
        _ => (
            "오버레이 열기",
            "크래프팅 매니저 열기",
            "POB AGENT 앱 전환",
            "설정 (Settings)",
            "종료",
        ),
    };
    let (hud, unlock) = match config.settings.lang.as_str() {
        "en" => ("Passive guide HUD", "Unlock passive HUD clicks"),
        "ja" => ("パッシブガイド HUD", "パッシブ HUD のクリック透過を解除"),
        _ => ("패시브 가이드 HUD", "패시브 HUD 클릭 통과 해제"),
    };
    TrayLabelSet {
        overlay: format!("{overlay} ({})", config.hotkey),
        craft: format!("{craft} ({})", config.craft_hotkey),
        hud: format!("{hud} ({})", config.passive_hud_hotkey),
        unlock_hud: unlock.into(),
        main: format!("{main} ({})", config.toggle_app_hotkey),
        settings: settings.into(),
        quit: quit.into(),
        tooltip: format!(
            "POB AGENT · {} / {} / {} / {}",
            config.hotkey,
            config.craft_hotkey,
            config.toggle_app_hotkey,
            config.passive_hud_hotkey
        ),
    }
}

fn sync_tray_labels(app: &AppHandle, state: &AppState) {
    let labels = tray_labels(&state.desktop().config);
    let items = state.tray_items.lock().expect("tray items lock").clone();
    if let Some(items) = items {
        let _ = items.overlay.set_text(labels.overlay);
        let _ = items.craft.set_text(labels.craft);
        let _ = items.hud.set_text(labels.hud);
        let _ = items.unlock_hud.set_text(labels.unlock_hud);
        let _ = items.main.set_text(labels.main);
        let _ = items.settings.set_text(labels.settings);
        let _ = items.quit.set_text(labels.quit);
    }
    if let Some(tray) = app.tray_by_id(TRAY_ID) {
        let _ = tray.set_tooltip(Some(labels.tooltip));
    }
}

fn local_connection_state(state: &AppState) -> OverlayConnectionState {
    let snapshot = state.desktop().clone();
    let hud = state.hud.snapshot(&snapshot.config);
    OverlayConnectionState {
        api_origin: state.api.origin().to_string(),
        app_version: env!("CARGO_PKG_VERSION"),
        hotkey: snapshot.config.hotkey,
        toggle_app_hotkey: snapshot.config.toggle_app_hotkey,
        passive_hud_hotkey: snapshot.config.passive_hud_hotkey,
        craft_hotkey: snapshot.config.craft_hotkey,
        passive_hud_hotkey_conflict: snapshot.passive_hud_hotkey_conflict,
        passive_hud_visible: hud.visible,
        passive_hud_click_through: hud.click_through,
        hotkey_conflict: snapshot.hotkey_conflict,
        toggle_app_hotkey_conflict: snapshot.toggle_app_hotkey_conflict,
        craft_hotkey_conflict: snapshot.craft_hotkey_conflict,
        running_game: running_game(),
        settings: snapshot.config.settings,
        paired: false,
        user_name: None,
        device_name: None,
        active_build: None,
        builds: Vec::new(),
        status_error: snapshot.load_error,
        is_elevated: is_current_process_elevated(),
        needs_admin_for_game: is_poe_running_elevated(),
    }
}

async fn fetch_connection_state(state: &AppState) -> OverlayConnectionState {
    let token = match state.store.load() {
        Ok(Some(t)) => t,
        Ok(None) => return local_connection_state(state),
        Err(err) => {
            return OverlayConnectionState {
                status_error: Some(err),
                ..local_connection_state(state)
            }
        }
    };

    // A later shortcut or settings edit may finish before this HTTP request.
    let result = state.api.get_me(&token).await;
    let base = local_connection_state(state);
    if let Err(err) = ensure_same_device(state, &token) {
        return OverlayConnectionState {
            status_error: Some(err),
            ..base
        };
    }
    match result {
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
                let cleared = state.store.clear_if_current(&token);
                OverlayConnectionState {
                    status_error: Some(match cleared {
                        Ok(()) => "기기 연결이 만료되거나 해지되어 연결을 초기화했습니다.".into(),
                        Err(err) => err,
                    }),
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

fn show_main_window(app: &AppHandle) {
    if let Some(win) = app.get_webview_window(MAIN_LABEL) {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
    }
}

fn check_auth_error_query(url: &Url) -> Option<String> {
    for (k, v) in url.query_pairs() {
        if k == "auth_error" {
            return Some(v.into_owned());
        }
    }
    None
}

fn describe_redeem_error(err_code: &str) -> String {
    match err_code {
        "invalid_state" => {
            "앱 세션 교환 티켓이 만료되었거나 유효하지 않습니다. 다시 로그인해 주세요.".into()
        }
        "suspended" => "정지된 계정이라 POB AGENT 앱에 로그인할 수 없습니다.".into(),
        other => format!("앱 세션 연결 중 오류가 발생했습니다 ({other})."),
    }
}

fn disarm_pending_desktop_redeem(
    pending_slot: &StdMutex<Option<PendingDesktopRedeem>>,
    err_message: Option<String>,
) {
    let taken = pending_slot.lock().ok().and_then(|mut g| g.take());
    if let (Some(pending), Some(msg)) = (taken, err_message) {
        if let Some(tx) = pending.completion_tx {
            let _ = tx.send(Err(msg));
        }
    }
}

/// `on_navigation` 단계에서 데스크톱 세션 교환(`Armed -> Redeeming -> RedirectedHome`) 전이를 처리한다.
/// - `Some(allow)`: 내비게이션 허용 여부를 즉시 확정
/// - `None`: 현재 내비게이션이 redeem 전이와 무관하므로 일반 가드 로직으로 계속 진행
fn handle_redeem_navigation(
    pending_slot: &StdMutex<Option<PendingDesktopRedeem>>,
    guard_origin: &str,
    next_url: &Url,
) -> Option<bool> {
    let same_origin = next_url.origin().ascii_serialization() == guard_origin;
    let mut notify_err: Option<(Option<oneshot::Sender<Result<Option<String>, String>>>, String)> =
        None;
    let decision;

    {
        let Ok(mut guard) = pending_slot.lock() else {
            return None;
        };
        let Some(stage) = guard.as_ref().map(|p| p.stage) else {
            return None;
        };

        match stage {
            DesktopRedeemStage::Armed => {
                if same_origin
                    && next_url.path() == DESKTOP_REDEEM_PATH
                    && next_url.query().is_none()
                    && next_url.fragment().is_none()
                {
                    if let Some(pending) = guard.as_mut() {
                        pending.stage = DesktopRedeemStage::Redeeming;
                    }
                    decision = Some(true);
                } else {
                    decision = None;
                }
            }
            DesktopRedeemStage::Redeeming => {
                if !same_origin {
                    let pending = guard.take().expect("checked above");
                    notify_err = Some((
                        pending.completion_tx,
                        "앱 세션 교환 리다이렉트가 허용되지 않은 출처로 이동해 차단했습니다."
                            .into(),
                    ));
                    decision = Some(false);
                } else if next_url.path() == "/" {
                    // UI(App.tsx)가 마운트 직후 `auth_error` 쿼리를 replaceState로 제거하므로,
                    // 문서 로드 이전(`on_navigation`)에 `auth_error`를 즉시 실패로 확정해야 한다.
                    if let Some(err_code) = check_auth_error_query(next_url) {
                        let pending = guard.take().expect("checked above");
                        notify_err = Some((pending.completion_tx, describe_redeem_error(&err_code)));
                        decision = Some(true);
                    } else if next_url.query().is_none() && next_url.fragment().is_none() {
                        if let Some(pending) = guard.as_mut() {
                            pending.stage = DesktopRedeemStage::RedirectedHome;
                        }
                        decision = Some(true);
                    } else {
                        let pending = guard.take().expect("checked above");
                        notify_err = Some((
                            pending.completion_tx,
                            "앱 세션 교환 후 예상하지 못한 경로로 이동했습니다.".into(),
                        ));
                        decision = Some(true);
                    }
                } else if !is_allowed_main_webview_url(guard_origin, next_url) {
                    let pending = guard.take().expect("checked above");
                    notify_err = Some((
                        pending.completion_tx,
                        "앱 세션 교환 리다이렉트가 허용되지 않은 경로로 이동해 차단했습니다."
                            .into(),
                    ));
                    decision = Some(false);
                } else {
                    decision = None;
                }
            }
            DesktopRedeemStage::RedirectedHome => {
                if same_origin && next_url.path() == "/" {
                    if let Some(err_code) = check_auth_error_query(next_url) {
                        let pending = guard.take().expect("checked above");
                        notify_err = Some((pending.completion_tx, describe_redeem_error(&err_code)));
                    }
                }
                decision = None;
            }
        }
    }

    if let Some((Some(tx), msg)) = notify_err {
        let _ = tx.send(Err(msg));
    }
    decision
}

/// `on_page_load(Started / Finished)`에서 데스크톱 세션 교환 완료·실패를 엄격히 판정한다.
/// 임의 동일 오리진 `Finished`를 성공으로 보지 않고, 정확한 `/` 이동(`RedirectedHome`) 후에만 완료한다.
fn handle_redeem_page_load(
    pending_slot: &StdMutex<Option<PendingDesktopRedeem>>,
    load_origin: &str,
    event: PageLoadEvent,
    loaded_url: &Url,
) {
    if loaded_url.origin().ascii_serialization() != load_origin {
        return;
    }

    let completion: Option<(
        Option<oneshot::Sender<Result<Option<String>, String>>>,
        Result<Option<String>, String>,
    )> = {
        let Ok(mut guard) = pending_slot.lock() else {
            return;
        };
        let Some(stage) = guard.as_ref().map(|p| p.stage) else {
            return;
        };

        match (stage, event) {
            (DesktopRedeemStage::Armed, _) => None,
            (DesktopRedeemStage::Redeeming, PageLoadEvent::Started) => {
                if loaded_url.path() == "/" {
                    if let Some(err_code) = check_auth_error_query(loaded_url) {
                        let pending = guard.take().expect("checked above");
                        Some((pending.completion_tx, Err(describe_redeem_error(&err_code))))
                    } else if loaded_url.query().is_none() && loaded_url.fragment().is_none() {
                        if let Some(pending) = guard.as_mut() {
                            pending.stage = DesktopRedeemStage::RedirectedHome;
                        }
                        None
                    } else {
                        let pending = guard.take().expect("checked above");
                        Some((
                            pending.completion_tx,
                            Err("앱 세션 교환 후 예상하지 못한 경로로 이동했습니다.".into()),
                        ))
                    }
                } else {
                    None
                }
            }
            (DesktopRedeemStage::Redeeming, PageLoadEvent::Finished) => {
                if loaded_url.path() == DESKTOP_REDEEM_PATH {
                    let pending = guard.take().expect("checked above");
                    Some((
                        pending.completion_tx,
                        Err("서버에서 앱 세션 쿠키를 발급하지 못했습니다. 다시 시도해 주세요.".into()),
                    ))
                } else if loaded_url.path() == "/" {
                    if let Some(err_code) = check_auth_error_query(loaded_url) {
                        let pending = guard.take().expect("checked above");
                        Some((pending.completion_tx, Err(describe_redeem_error(&err_code))))
                    } else {
                        // `Redeeming -> RedirectedHome`을 거치지 않은 이전 페이지의 잔여 `Finished`는 무시한다.
                        None
                    }
                } else {
                    None
                }
            }
            (DesktopRedeemStage::RedirectedHome, PageLoadEvent::Started) => {
                if loaded_url.path() == "/" {
                    if let Some(err_code) = check_auth_error_query(loaded_url) {
                        let pending = guard.take().expect("checked above");
                        return {
                            drop(guard);
                            if let Some(tx) = pending.completion_tx {
                                let _ = tx.send(Err(describe_redeem_error(&err_code)));
                            }
                        };
                    }
                }
                None
            }
            (DesktopRedeemStage::RedirectedHome, PageLoadEvent::Finished) => {
                if loaded_url.path() == "/" {
                    let pending = guard.take().expect("checked above");
                    if let Some(err_code) = check_auth_error_query(loaded_url) {
                        Some((pending.completion_tx, Err(describe_redeem_error(&err_code))))
                    } else if loaded_url.query().is_none() {
                        Some((pending.completion_tx, Ok(pending.return_path)))
                    } else {
                        Some((
                            pending.completion_tx,
                            Err("앱 세션 교환 후 예상하지 못한 경로로 이동했습니다.".into()),
                        ))
                    }
                } else {
                    None
                }
            }
        }
    };

    if let Some((Some(tx), outcome)) = completion {
        let _ = tx.send(outcome);
    }
}

#[cfg(windows)]
fn backup_clipboard_text(app: &AppHandle) -> Option<(u32, String)> {
    let seq = clipboard_sequence();
    let text = app.clipboard().read_text().ok()?;
    (seq != 0 && seq == clipboard_sequence()).then_some((seq, text))
}

fn copy_still_current(result: CopySynthResult, seq: u32) -> bool {
    matches!(result, CopySynthResult::FreshCopy { after, .. } if seq != 0 && after == seq)
}

#[cfg(windows)]
fn restore_clipboard_text(result: CopySynthResult, backup: (u32, String)) {
    if !matches!(result, CopySynthResult::FreshCopy { before, .. } if before == backup.0) {
        return;
    }
    // Keep the clipboard locked between checking the sequence and replacing
    // the text. A copy by another app must always win.
    let Ok(_lock) = clipboard_win::Clipboard::new_attempts(5) else {
        diagnostics::log("Clipboard unavailable for restore");
        return;
    };
    if copy_still_current(result, clipboard_sequence())
        && clipboard_win::raw::set_string(&backup.1).is_err()
    {
        diagnostics::log("Clipboard text restore failed");
    }
}

fn capture_clipboard(
    app: &AppHandle,
    hotkey_text: &str,
    restore_clipboard: bool,
) -> ClipboardCapturePayload {
    let mut payload = ClipboardCapturePayload {
        text: None,
        rejected_reason: None,
        elevation_required: false,
        detected_game: running_game(),
    };
    #[cfg(windows)]
    let backup = if restore_clipboard {
        backup_clipboard_text(app)
    } else {
        None
    };
    #[cfg(not(windows))]
    let _ = restore_clipboard;
    let result = synthesize_poe_copy_and_wait();
    if result == CopySynthResult::ElevationRequired {
        payload.elevation_required = true;
        payload.rejected_reason = Some(format!(
            "Path of Exile이 관리자 권한으로 실행 중이라 {hotkey_text} 자동 복사가 Windows 보안(UIPI)에 의해 차단되었습니다."
        ));
        return payload;
    }

    // Unchanged allows the existing manual Ctrl+C flow, never a restore.
    let current = || result == CopySynthResult::Unchanged
        || copy_still_current(result, clipboard_sequence());
    let changed = || "복사 중 클립보드가 변경되었습니다. 다시 시도해 주세요.".to_string();
    if !current() {
        payload.rejected_reason = Some(changed());
        return payload;
    }
    let item = app.clipboard().read_text()
        .map_err(|_| "클립보드를 읽을 수 없습니다.".to_string())
        .and_then(|raw| {
            if !current() {
                return Err(changed());
            }
            validate_poe_clipboard(&raw).map_err(|reason| {
                if result == CopySynthResult::Unchanged {
                    format!("게임에서 아이템 위에 마우스를 올린 상태에서 {hotkey_text}를 눌러 주세요.")
                } else {
                    reason
                }
            })
        });
    match item {
        Ok(text) => {
            payload.text = Some(text);
            #[cfg(windows)]
            if let Some(backup) = backup {
                restore_clipboard_text(result, backup);
            }
        }
        Err(reason) => payload.rejected_reason = Some(reason),
    }
    payload
}

/// 앱 시작 시 화면 중앙에 POB AGENT 썸네일 스플래시를 띄운 뒤 시스템 트레이 방향(우측 하단)으로
/// 부드럽게 이동하며 사라지게 한다.
fn spawn_startup_splash(app: &AppHandle, config: &DesktopSettings) {
    let init_script = format!(
        "window.__POB_SPLASH_HOTKEY__ = {};\n\
         window.__POB_SPLASH_TOGGLE_HOTKEY__ = {};\n\
         window.__POB_SPLASH_VERSION__ = {};\n\
         window.__POB_SPLASH_LANG__ = {};",
        serde_json::json!(config.hotkey),
        serde_json::json!(config.toggle_app_hotkey),
        serde_json::json!(env!("CARGO_PKG_VERSION")),
        serde_json::json!(config.settings.lang),
    );
    let win = match WebviewWindowBuilder::new(
        app,
        SPLASH_LABEL,
        WebviewUrl::App("splash.html".into()),
    )
    .title("POB AGENT")
    .inner_size(400.0, 246.0)
    .resizable(false)
    .decorations(false)
    .transparent(true)
    .shadow(false)
    .always_on_top(true)
    .skip_taskbar(true)
    .center()
    .initialization_script(&init_script)
    .build()
    {
        Ok(w) => w,
        Err(_) => return,
    };

    let app_clone = app.clone();
    tauri::async_runtime::spawn(async move {
        // 중앙 썸네일 인트로 및 진행 바 연출 대기
        tokio::time::sleep(Duration::from_millis(1550)).await;

        let Some(splash) = app_clone.get_webview_window(SPLASH_LABEL) else {
            return;
        };

        // 화면 중앙 → 우측 하단 시스템 트레이 방향으로 60fps 부드럽게 글라이드
        if let (Ok(start_pos), Ok(win_size), Ok(Some(monitor))) = (
            splash.outer_position(),
            splash.outer_size(),
            splash.current_monitor(),
        ) {
            let mon_pos = monitor.position();
            let mon_size = monitor.size();
            let target_x = mon_pos.x + mon_size.width as i32 - win_size.width as i32 - 20;
            let target_y = mon_pos.y + mon_size.height as i32 - win_size.height as i32 - 42;
            let dx = (target_x - start_pos.x) as f64;
            let dy = (target_y - start_pos.y) as f64;

            let steps = 26u32;
            for step in 1..=steps {
                let p = step as f64 / steps as f64;
                // ease-in-out cubic
                let ease = if p < 0.5 {
                    4.0 * p * p * p
                } else {
                    1.0 - (-2.0 * p + 2.0).powi(3) / 2.0
                };
                let nx = start_pos.x + (dx * ease).round() as i32;
                let ny = start_pos.y + (dy * ease).round() as i32;
                if splash.set_position(PhysicalPosition::new(nx, ny)).is_err() {
                    break;
                }
                tokio::time::sleep(Duration::from_millis(16)).await;
            }
        } else {
            tokio::time::sleep(Duration::from_millis(420)).await;
        }

        let _ = splash.close();
        drop(win);
    });
}

/// `main` 웹 창 초기 진입 URL을 고정 오리진과 허용 경로 기준으로 안전하게 조립한다.
fn build_main_window_url(api_origin: &str, initial_path: Option<&str>) -> Result<Url, String> {
    let base = Url::parse(api_origin).map_err(|_| "앱 주소 오류".to_string())?;
    let Some(path) = initial_path else {
        return Ok(base);
    };
    let candidate = base.join(path).map_err(|_| "앱 경로 오류".to_string())?;
    if !is_allowed_main_webview_url(api_origin, &candidate) {
        return Err("허용되지 않은 앱 경로입니다.".to_string());
    }
    Ok(candidate)
}

/// 크래프팅 메모리 Handoff JS 주입이 허용되는 일반 SPA 경로인지 검증한다.
/// 고정 오리진과 정확히 일치해야 하며 `/api/auth/`, `/api/overlay/auth/`, `/overlay/pair`, `/admin`은 제외한다.
fn is_craft_handoff_target_url(api_origin: &str, candidate: &Url) -> bool {
    if !is_allowed_main_webview_url(api_origin, candidate) {
        return false;
    }
    let path = candidate.path();
    !(path == "/admin" || path.starts_with("/admin/") || path == "/api" || path.starts_with("/api/"))
}

fn has_pending_desktop_redeem(slot: &StdMutex<Option<PendingDesktopRedeem>>) -> bool {
    slot.lock().ok().is_some_and(|g| g.is_some())
}

fn take_fresh_pending_craft_handoff(
    slot: &StdMutex<Option<PendingCraftHandoff>>,
    now: Instant,
) -> Option<PendingCraftHandoff> {
    let taken = slot.lock().ok().and_then(|mut g| g.take())?;
    taken.is_fresh(now).then_some(taken)
}

/// 1회성 메모리 Handoff 페이로드를 표준 Base64로 인코딩해 JS 주입 스니펫을 생성한다.
/// Base64 출력은 `[A-Za-z0-9+/=]` 문자만 포함하므로 문자열 탈출·JS 인젝션이 원천 불가능하다.
fn build_craft_handoff_eval_script(id: u64, game: &str, raw: &str) -> Result<String, String> {
    use base64::Engine as _;

    let wire = CraftHandoffWirePayload { id, game, raw };
    let json_bytes = serde_json::to_vec(&wire)
        .map_err(|err| format!("크래프팅 연동 페이로드 직렬화 실패: {err}"))?;
    let encoded = base64::engine::general_purpose::STANDARD.encode(&json_bytes);
    debug_assert!(encoded
        .bytes()
        .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'/' | b'=')));
    Ok(format!(
        "(function(){{\n\
  try {{\n\
    var bin = atob(\"{encoded}\");\n\
    var bytes = new Uint8Array(bin.length);\n\
    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);\n\
    var payload = JSON.parse(new TextDecoder(\"utf-8\").decode(bytes));\n\
    window.__POB_DESKTOP_CRAFT_HANDOFF__ = payload;\n\
    window.dispatchEvent(new CustomEvent(\"pob-desktop-craft-handoff\", {{ detail: payload }}));\n\
  }} catch (_) {{}}\n\
}})();"
    ))
}

/// 실행 직전 `main` 창의 현재 URL이 고정 오리진 일반 SPA 경로인지 재검증한 뒤 1회성 Handoff를 실행한다.
fn deliver_craft_handoff(
    main_win: &WebviewWindow,
    api_origin: &str,
    handoff: &PendingCraftHandoff,
) -> Result<(), String> {
    let current_url = main_win
        .url()
        .map_err(|err| format!("POB AGENT 창 주소 확인 실패: {err}"))?;
    if !is_craft_handoff_target_url(api_origin, &current_url) {
        return Err("허용되지 않은 페이지에서는 크래프팅 연동을 실행할 수 없습니다.".into());
    }
    let script = build_craft_handoff_eval_script(handoff.id, &handoff.game, &handoff.raw)?;
    main_win
        .eval(&script)
        .map_err(|err| format!("크래프팅 매니저로 아이템 전달 실패: {err}"))
}

/// 명백한 비제작 대상(고유·화폐·젬 또는 미확인 아이템)인지 헤더와 메타 줄로 빠르게 사전 판별한다.
/// 판별이 불명확한 경우에는 차단하지 않고 `/craft` 정식 검증으로 통과시킨다.
fn is_obviously_non_craftable_clipboard(raw: &str) -> bool {
    for line in raw.lines().take(8) {
        let trimmed = line.trim();
        if let Some((key, val)) = trimmed
            .split_once(':')
            .or_else(|| trimmed.split_once('：'))
        {
            let key_trimmed = key.trim();
            let is_rarity_header = key_trimmed.eq_ignore_ascii_case("Rarity")
                || matches!(
                    key_trimmed,
                    "아이템 희귀도" | "희귀도" | "아이템 등급" | "レアリティ"
                );
            if is_rarity_header {
                let norm = val.trim().to_ascii_lowercase();
                if matches!(
                    norm.as_str(),
                    "unique"
                        | "currency"
                        | "gem"
                        | "skill gem"
                        | "foil"
                        | "relic"
                        | "foil unique"
                        | "unique (foil)"
                        | "고유"
                        | "화폐"
                        | "젬"
                        | "스킬 젬"
                        | "포일"
                        | "유물"
                        | "ユニーク"
                        | "カレンシー"
                        | "ジェム"
                        | "スキルジェム"
                        | "フォイル"
                        | "フォイルユニーク"
                        | "レリック"
                ) {
                    return true;
                }
            }
        }
    }

    raw.lines().any(|line| {
        let trimmed = line.trim();
        trimmed.eq_ignore_ascii_case("Unidentified") || trimmed == "미확인" || trimmed == "未鑑定"
    })
}

/// POB AGENT 앱 창(`main`)을 연다.
/// - remote capability 0 유지(IPC 비노출)
/// - Google 로그인(`/api/auth/google/start`) 클릭 시 시스템 브라우저 RFC 8252 + PKCE 루프백으로 전환해
///   세션을 `main` WebView2(`HttpOnly` 쿠키)와 오버레이(DPAPI)에 동시 연결한다.
fn open_public_main_window(
    app: &AppHandle,
    state: &Arc<AppState>,
    toggle_if_focused: bool,
    initial_path: Option<&str>,
) -> Result<WebviewWindow, String> {
    // 모든 호출자는 Windows 이벤트 루프 밖에서 실행되며 OAuth·크래프팅 창 생성과 직렬화한다.
    let _opening = state.main_opening.lock().expect("main window lock");
    open_public_main_window_locked(app, state, toggle_if_focused, initial_path)
}

fn open_public_main_window_locked(
    app: &AppHandle,
    state: &Arc<AppState>,
    toggle_if_focused: bool,
    initial_path: Option<&str>,
) -> Result<WebviewWindow, String> {
    let window_error = |err| format!("POB AGENT 창 전환 실패: {err}");
    if let Some(win) = app.get_webview_window(MAIN_LABEL) {
        if toggle_if_focused
            && win.is_visible().map_err(window_error)?
            && !win.is_minimized().map_err(window_error)?
            && win.is_focused().map_err(window_error)?
        {
            win.hide().map_err(window_error)?;
        } else {
            win.unminimize().map_err(window_error)?;
            win.show().map_err(window_error)?;
            win.set_focus().map_err(window_error)?;
        }
        return Ok(win);
    }
    let api_origin = state.api.origin().to_string();
    let url = build_main_window_url(&api_origin, initial_path)?;
    let guard_origin = api_origin.clone();
    let load_origin = api_origin;
    let app_for_nav = app.clone();
    let state_for_nav = state.clone();
    let state_for_load = state.clone();
    let state_for_destroy = state.clone();

    state.main_page_loaded.store(false, Ordering::SeqCst);

    let win = WebviewWindowBuilder::new(app, MAIN_LABEL, WebviewUrl::External(url))
        .user_agent(MAIN_USER_AGENT)
        .visible(false)
        .title("POB AGENT")
        .inner_size(1280.0, 820.0)
        .on_navigation(move |next_url| {
            // 1) 진행 중인 1회용 데스크톱 세션 교환(`Armed -> Redeeming -> RedirectedHome`) 전이를 우선 판정한다.
            if let Some(allow) =
                handle_redeem_navigation(&state_for_nav.pending_desktop_redeem, &guard_origin, next_url)
            {
                return allow;
            }

            let same_origin = next_url.origin().ascii_serialization() == guard_origin;

            // 2) 앱 내 Google 로그인 클릭(`/api/auth/google/start`)은 임베디드 WebView2에서 차단하고
            //    시스템 브라우저 루프백 OAuth + 세션 승계 플로우로 자동 전환한다.
            if same_origin && next_url.path() == "/api/auth/google/start" {
                let raw_next = next_url
                    .query_pairs()
                    .find(|(k, _)| k == "next")
                    .map(|(_, v)| v.into_owned());
                let return_path = sanitize_safe_return_path(raw_next.as_deref());
                let app_spawn = app_for_nav.clone();
                let state_spawn = state_for_nav.clone();
                tauri::async_runtime::spawn(async move {
                    start_desktop_web_google_login(app_spawn, state_spawn, return_path).await;
                });
                return false;
            }

            // 3) 일반 허용 경로(동일 오리진의 비인증 웹 경로)
            if is_allowed_main_webview_url(&guard_origin, next_url) {
                return true;
            }

            // 4) 기기 페어링 페이지(`/overlay/pair`)만 외부 시스템 브라우저로 유도하고 나머지는 차단한다.
            if same_origin && next_url.path().starts_with("/overlay/pair") {
                let _ = app_for_nav
                    .opener()
                    .open_url(next_url.as_str(), None::<&str>);
            }
            false
        })
        .on_page_load(move |window, payload| {
            match payload.event() {
                PageLoadEvent::Started => {
                    state_for_load
                        .main_page_loaded
                        .store(false, Ordering::SeqCst);
                }
                PageLoadEvent::Finished => {
                    state_for_load
                        .main_page_loaded
                        .store(true, Ordering::SeqCst);
                }
            }

            handle_redeem_page_load(
                &state_for_load.pending_desktop_redeem,
                &load_origin,
                payload.event(),
                payload.url(),
            );

            // 로드 완료 + 데스크톱 세션 교환 미진행 + 일반 SPA 경로인 경우에만 대기 중인 크래프팅 아이템을 1회 전달한다.
            if matches!(payload.event(), PageLoadEvent::Finished)
                && !has_pending_desktop_redeem(&state_for_load.pending_desktop_redeem)
                && is_craft_handoff_target_url(&load_origin, payload.url())
            {
                if let Some(handoff) = take_fresh_pending_craft_handoff(
                    &state_for_load.pending_craft_handoff,
                    Instant::now(),
                ) {
                    if deliver_craft_handoff(&window, &load_origin, &handoff).is_err() {
                        diagnostics::log("Failed to deliver pending craft handoff on page load");
                    }
                }
            }
        })
        .build()
        .map_err(window_error)?;
    window_bounds::restore(&win, state, false);
    window_bounds::watch(&win);
    win.on_window_event(move |event| {
        if matches!(event, WindowEvent::Destroyed) {
            state_for_destroy
                .main_page_loaded
                .store(false, Ordering::SeqCst);
        }
    });
    win.show().map_err(window_error)?;
    win.set_focus().map_err(window_error)?;
    Ok(win)
}

/// 인게임 클립보드 아이템을 원격 `main` 창(capability 0 유지)의 `/craft`로 1회성 메모리 Handoff 전달한다.
/// - 웜 스타트(로드 완료된 일반 SPA): 열린 `activeBuild` 상태를 유지한 채 즉시 커스텀 이벤트를 발행한다.
/// - 콜드 스타트·로딩 중·`/admin` 등 비허용 경로: 대기 슬롯에 보관 후 `/craft` 로드 완료 시 1회 자동 플러시한다.
fn open_main_window_with_craft_item(
    app: &AppHandle,
    state: &Arc<AppState>,
    game: &str,
    raw: String,
) -> Result<(), String> {
    let _opening = state.main_opening.lock().expect("main window lock");
    let api_origin = state.api.origin();
    let handoff = PendingCraftHandoff {
        id: state.next_handoff_id.fetch_add(1, Ordering::SeqCst),
        game: game.to_string(),
        raw,
        created_at: Instant::now(),
    };
    let window_error = |err| format!("POB AGENT 창 전환 실패: {err}");

    if let Some(main_win) = app.get_webview_window(MAIN_LABEL) {
        main_win.unminimize().map_err(window_error)?;
        main_win.show().map_err(window_error)?;
        main_win.set_focus().map_err(window_error)?;

        let redeem_active = has_pending_desktop_redeem(&state.pending_desktop_redeem);
        let current_url = main_win.url().ok();
        let target_ok = current_url
            .as_ref()
            .is_some_and(|u| is_craft_handoff_target_url(api_origin, u));

        if state.main_page_loaded.load(Ordering::SeqCst) && !redeem_active && target_ok {
            if let Ok(mut guard) = state.pending_craft_handoff.lock() {
                *guard = None;
            }
            return deliver_craft_handoff(&main_win, api_origin, &handoff);
        }

        if let Ok(mut guard) = state.pending_craft_handoff.lock() {
            *guard = Some(handoff);
        }

        if !redeem_active {
            if !target_ok {
                state.main_page_loaded.store(false, Ordering::SeqCst);
                let craft_url = build_main_window_url(api_origin, Some("/craft"))?;
                main_win
                    .navigate(craft_url)
                    .map_err(|err| format!("크래프팅 매니저 이동 실패: {err}"))?;
            } else if state.main_page_loaded.load(Ordering::SeqCst) {
                // 대기 슬롯 기록 직전 로드 완료 이벤트와 경합한 경우 누락 없이 즉시 1회 소비한다.
                if let Some(pending) =
                    take_fresh_pending_craft_handoff(&state.pending_craft_handoff, Instant::now())
                {
                    return deliver_craft_handoff(&main_win, api_origin, &pending);
                }
            }
        }
        return Ok(());
    }

    // 콜드 스타트: 새 창 생성 전 대기 슬롯을 먼저 채워 초기 `/craft` 로드 완료 시 1회 자동 플러시한다.
    if let Ok(mut guard) = state.pending_craft_handoff.lock() {
        *guard = Some(handoff);
    }
    if let Err(err) = open_public_main_window_locked(app, state, false, Some("/craft")) {
        if let Ok(mut guard) = state.pending_craft_handoff.lock() {
            *guard = None;
        }
        return Err(err);
    }
    Ok(())
}

fn toggle_main_from_event(app: &AppHandle, state: &Arc<AppState>) {
    let app = app.clone();
    let state = state.clone();
    tauri::async_runtime::spawn_blocking(move || {
        if open_public_main_window(&app, &state, true, None).is_err() {
            diagnostics::log("Could not toggle main window");
        }
    });
}

fn open_craft_main_from_event(app: &AppHandle, state: &Arc<AppState>) {
    let app = app.clone();
    let state = state.clone();
    tauri::async_runtime::spawn_blocking(move || {
        if open_public_main_window(&app, &state, false, Some("/craft")).is_err() {
            diagnostics::log("Could not open crafting manager window");
        }
    });
}

/// POB AGENT 앱 창(`main`)용 시스템 브라우저 Google OAuth(RFC 8252 루프백 + PKCE S256) 로그인을 수행하고,
/// 1회용 `HttpOnly` 쿠키(`/api/auth/desktop/redeem`)로 앱 세션과 오버레이 기기 토큰을 동시 연결한다.
async fn start_desktop_web_google_login(
    app: AppHandle,
    state: Arc<AppState>,
    return_path: Option<String>,
) {
    // 기존 진행 중 로그인 리스너 및 미완료 redeem 상태를 먼저 정리한다.
    {
        let mut guard = state.pending_google_login.lock().await;
        if let Some(prev) = guard.take() {
            let _ = prev.send(());
        }
    }
    disarm_pending_desktop_redeem(
        &state.pending_desktop_redeem,
        Some("새 로그인 요청으로 이전 시도를 취소했습니다.".into()),
    );

    let Ok(session) = generate_pkce_session() else {
        return;
    };
    let Ok((listener, port)) = bind_loopback_listener().await else {
        return;
    };
    let Ok(login_url) = build_desktop_web_login_url(
        state.api.origin(),
        port,
        &session,
        env!("CARGO_PKG_VERSION"),
    ) else {
        return;
    };

    let (cancel_tx, mut cancel_rx) = oneshot::channel::<()>();
    {
        let mut guard = state.pending_google_login.lock().await;
        *guard = Some(cancel_tx);
    }

    // 시스템 기본 브라우저에서만 Google 계정 선택 및 앱 연결 동의를 수행한다.
    if app.opener().open_url(&login_url, None::<&str>).is_err() {
        let mut guard = state.pending_google_login.lock().await;
        *guard = None;
        return;
    }

    let deadline = tokio::time::Instant::now() + Duration::from_secs(LOOPBACK_TIMEOUT_SECS);
    let mut stray_count = 0usize;

    loop {
        let accept_res = tokio::select! {
            _ = &mut cancel_rx => {
                return;
            }
            _ = tokio::time::sleep_until(deadline) => {
                let mut guard = state.pending_google_login.lock().await;
                *guard = None;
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
                        "POB AGENT 앱 로그인을 완료할 수 없습니다"
                    },
                    &msg,
                    false,
                )
                .await;
                let mut guard = state.pending_google_login.lock().await;
                *guard = None;
                show_main_window(&app);
                return;
            }
            LoopbackParseOutcome::Matched(LoopbackCallback::Code(code)) => {
                // 1) 서버에서 인가 코드 + PKCE 검증 후 기기 토큰 + 1회용 30초 웹 세션 티켓 발급
                let exchanged = match state
                    .api
                    .exchange_desktop_auth_code(&code, &session.code_verifier)
                    .await
                {
                    Ok(v) => v,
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
                        let mut guard = state.pending_google_login.lock().await;
                        *guard = None;
                        show_main_window(&app);
                        return;
                    }
                };

                // 2) 1회용 HttpOnly 쿠키 및 정확한 /api/auth/desktop/redeem URL 검증
                let (redeem_cookie, redeem_url) = match build_desktop_redeem_cookie(
                    state.api.origin(),
                    &exchanged.web_redeem_ticket,
                ) {
                    Ok(v) => v,
                    Err(cookie_err) => {
                        write_html_result(
                            &mut stream,
                            500,
                            "Internal Server Error",
                            "앱 세션 티켓 검증 실패",
                            &cookie_err,
                            false,
                        )
                        .await;
                        let mut guard = state.pending_google_login.lock().await;
                        *guard = None;
                        return;
                    }
                };

                // 3) 오버레이 기기 토큰도 Windows DPAPI로 동시 저장(앱 + 오버레이 1회 로그인)
                if let Err(dpapi_err) = state.store.save(&exchanged.device_token) {
                    write_html_result(
                        &mut stream,
                        500,
                        "Internal Server Error",
                        "기기 인증 저장 실패",
                        &dpapi_err,
                        false,
                    )
                    .await;
                    let mut guard = state.pending_google_login.lock().await;
                    *guard = None;
                    return;
                }

                // 4) `main` 창 확보(닫혔다면 재오픈) 후 쿠키 주입 + `/api/auth/desktop/redeem` 1회 실행
                let main_existed = app.get_webview_window(MAIN_LABEL).is_some();
                let Ok(main_win) = open_public_main_window(&app, &state, false, None) else {
                    write_html_result(
                        &mut stream,
                        500,
                        "Internal Server Error",
                        "POB AGENT 앱 창을 열 수 없습니다",
                        "앱 창을 초기화하지 못했습니다. 트레이에서 POB AGENT 앱을 다시 열어 시도해 주세요.",
                        false,
                    )
                    .await;
                    let mut guard = state.pending_google_login.lock().await;
                    *guard = None;
                    return;
                };
                if !main_existed {
                    tokio::time::sleep(Duration::from_millis(250)).await;
                }

                let (redeem_tx, redeem_rx) = oneshot::channel::<Result<Option<String>, String>>();
                {
                    if let Ok(mut guard) = state.pending_desktop_redeem.lock() {
                        *guard = Some(PendingDesktopRedeem {
                            stage: DesktopRedeemStage::Armed,
                            return_path: return_path.clone(),
                            completion_tx: Some(redeem_tx),
                        });
                    }
                }

                if let Err(err) = main_win.set_cookie(redeem_cookie) {
                    disarm_pending_desktop_redeem(&state.pending_desktop_redeem, None);
                    write_html_result(
                        &mut stream,
                        500,
                        "Internal Server Error",
                        "앱 세션 쿠키 주입 실패",
                        &format!("WebView2 쿠키 설정 실패: {err}"),
                        false,
                    )
                    .await;
                    let mut guard = state.pending_google_login.lock().await;
                    *guard = None;
                    return;
                }

                if let Err(err) = main_win.navigate(redeem_url) {
                    disarm_pending_desktop_redeem(&state.pending_desktop_redeem, None);
                    write_html_result(
                        &mut stream,
                        500,
                        "Internal Server Error",
                        "앱 세션 전환 실패",
                        &format!("앱 세션 교환 페이지 이동 실패: {err}"),
                        false,
                    )
                    .await;
                    let mut guard = state.pending_google_login.lock().await;
                    *guard = None;
                    return;
                }

                // 5) 실제 서버 302 리다이렉트(`/` 완료 및 `auth_error` 없음) 확인 후에만 성공 응답을 반환한다.
                let redeem_result =
                    match tokio::time::timeout(Duration::from_secs(12), redeem_rx).await {
                        Ok(Ok(res)) => res,
                        Ok(Err(_)) => Err("앱 세션 교환이 중단되었습니다. 다시 시도해 주세요.".into()),
                        Err(_) => {
                            disarm_pending_desktop_redeem(&state.pending_desktop_redeem, None);
                            Err("앱 세션 적용 확인 시간이 초과되었습니다. 앱 창에서 로그인 상태를 확인해 주세요.".into())
                        }
                    };

                let mut guard = state.pending_google_login.lock().await;
                *guard = None;
                drop(guard);

                // 오버레이 창도 새 기기 토큰으로 즉시 동기화한다.
                let conn_state = OverlayConnectionState {
                    paired: true,
                    user_name: Some(exchanged.user.name),
                    device_name: Some(exchanged.device_name),
                    active_build: exchanged.build,
                    builds: exchanged.builds,
                    ..local_connection_state(&state)
                };
                let _ = app.emit_to(
                    OVERLAY_LABEL,
                    "overlay-auth-updated",
                    GoogleAuthUpdatePayload {
                        status: "approved".into(),
                        message: None,
                        state: Some(conn_state),
                    },
                );

                passive_hud::build_changed(&app, &state);
                match redeem_result {
                    Ok(safe_return) => {
                        if let Some(rel_path) = safe_return {
                            if let Ok(base) = Url::parse(state.api.origin()) {
                                if let Ok(target) = base.join(&rel_path) {
                                    if is_allowed_main_webview_url(state.api.origin(), &target) {
                                        let _ = main_win.navigate(target);
                                    }
                                }
                            }
                        }
                        write_html_result(
                            &mut stream,
                            200,
                            "OK",
                            "POB AGENT 앱 로그인 완료",
                            "Google 계정이 POB AGENT 앱과 오버레이에 모두 연결되었습니다. 이제 이 탭을 닫고 앱으로 돌아가세요.",
                            true,
                        )
                        .await;
                        show_main_window(&app);
                    }
                    Err(redeem_err) => {
                        write_html_result(
                            &mut stream,
                            400,
                            "Bad Request",
                            "POB AGENT 앱 세션 연결 실패",
                            &redeem_err,
                            false,
                        )
                        .await;
                        show_main_window(&app);
                    }
                }
                return;
            }
        }
    }

    let mut guard = state.pending_google_login.lock().await;
    *guard = None;
}

#[tauri::command]
async fn overlay_get_state(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<OverlayConnectionState, String> {
    ensure_guide_window(&window)?;
    Ok(fetch_connection_state(&state).await)
}

fn connected_token(state: &AppState) -> Result<String, String> {
    state.store.load()?.ok_or_else(|| "계정 빌드를 먼저 연결해 주세요.".into())
}

fn ensure_same_device(state: &AppState, token: &str) -> Result<(), String> {
    if connected_token(state)? != token {
        return Err("로그인한 계정이 변경되었습니다. 다시 시도해 주세요.".into());
    }
    Ok(())
}

#[tauri::command]
async fn overlay_save_poe2_build_planner(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<build_planner::SavedBuild, String> {
    ensure_overlay_window(&window)?;
    let token = connected_token(&state)?;
    let lang = state.desktop().config.settings.lang.clone();
    let export = state.api.build_planner(&token, &lang).await?;
    ensure_same_device(&state, &token)?;
    tauri::async_runtime::spawn_blocking(move || build_planner::save(export))
        .await
        .map_err(|_| "빌드 파일을 저장하지 못했습니다.".to_string())?
}

#[tauri::command]
async fn overlay_open_build_planner_dir(
    app: AppHandle,
    window: WebviewWindow,
) -> Result<(), String> {
    ensure_overlay_window(&window)?;
    let dir = tauri::async_runtime::spawn_blocking(build_planner::directory)
        .await
        .map_err(|_| "빌드 폴더를 찾지 못했습니다.".to_string())??;
    app.opener()
        .open_path(dir.to_string_lossy().into_owned(), None::<&str>)
        .map_err(|e| format!("빌드 폴더를 열 수 없습니다. {e}"))
}

#[tauri::command]
async fn overlay_get_passive_guide(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    lang: Option<String>,
) -> Result<api_client::PassiveGuidePayload, String> {
    ensure_guide_window(&window)?;
    let token = connected_token(&state)?;
    let lang = lang.unwrap_or_else(|| state.desktop().config.settings.lang.clone());
    let guide = state.api.passive_guide(&token, &lang).await?;
    ensure_same_device(&state, &token)?;
    Ok(guide)
}

#[tauri::command]
async fn overlay_toggle_passive_hud(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<HudState, String> {
    ensure_guide_window(&window)?;
    passive_hud::apply(&app, &state, HudAction::Toggle).await
}

#[tauri::command]
async fn overlay_hide_passive_hud(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<HudState, String> {
    ensure_guide_window(&window)?;
    passive_hud::apply(&app, &state, HudAction::Hide).await
}

#[tauri::command]
async fn overlay_set_passive_hud_click_through(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    enabled: bool,
) -> Result<HudState, String> {
    ensure_guide_window(&window)?;
    passive_hud::apply(&app, &state, HudAction::ClickThrough(enabled)).await
}

#[tauri::command]
async fn overlay_set_passive_hud_hotkey(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    hotkey: String,
) -> Result<OverlayConnectionState, String> {
    ensure_overlay_window(&window)?;
    shortcuts::change(&app, &state, HotkeyAction::PassiveHud, &hotkey).await?;
    passive_hud::notify(&app, &state);
    Ok(fetch_connection_state(&state).await)
}

#[tauri::command]
async fn overlay_set_craft_hotkey(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    hotkey: String,
) -> Result<OverlayConnectionState, String> {
    ensure_overlay_window(&window)?;
    shortcuts::change(&app, &state, HotkeyAction::Craft, &hotkey).await?;
    Ok(fetch_connection_state(&state).await)
}

/// 오버레이에서 현재 아이템을 POB AGENT 메인 창(`/craft`) 크래프팅 매니저로 1회성 메모리 Handoff 전달한다.
#[tauri::command]
async fn overlay_open_craft_item(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    raw: String,
    game: String,
) -> Result<(), String> {
    ensure_overlay_window(&window)?;
    let validated = validate_poe_clipboard(&raw)?;
    if !game.trim().eq_ignore_ascii_case("poe2") {
        return Err(CRAFT_POE2_ONLY_ERR.into());
    }
    if is_obviously_non_craftable_clipboard(&validated) {
        return Err(CRAFT_NON_CRAFTABLE_ERR.into());
    }
    hide_overlay(&app, &window, &state).await?;
    let app_clone = app.clone();
    let state_clone = state.inner().clone();
    let result = tauri::async_runtime::spawn_blocking(move || {
        open_main_window_with_craft_item(&app_clone, &state_clone, "poe2", validated)
    })
    .await
    .map_err(|_| "크래프팅 매니저 창을 열지 못했습니다.".to_string())?;
    if let Err(err) = result {
        show_overlay_window(&app);
        return Err(err);
    }
    Ok(())
}

#[tauri::command]
async fn overlay_get_update_status(
    window: WebviewWindow,
    updates: State<'_, updater::DesktopUpdater>,
) -> Result<updater::UpdateStatusSnapshot, String> {
    ensure_overlay_window(&window)?;
    Ok(updates.status())
}

#[tauri::command]
async fn overlay_check_update(
    app: AppHandle,
    window: WebviewWindow,
) -> Result<updater::UpdateCheckResult, String> {
    ensure_overlay_window(&window)?;
    updater::check(&app, false).await
}

#[tauri::command]
async fn overlay_install_update(
    app: AppHandle,
    window: WebviewWindow,
    updates: State<'_, updater::DesktopUpdater>,
) -> Result<(), String> {
    ensure_overlay_window(&window)?;
    updates.install(&app).await
}

#[tauri::command]
async fn overlay_set_hotkey(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    hotkey: String,
) -> Result<OverlayConnectionState, String> {
    ensure_overlay_window(&window)?;
    shortcuts::change(&app, &state, HotkeyAction::Price, &hotkey).await?;
    Ok(fetch_connection_state(&state).await)
}

#[tauri::command]
async fn overlay_set_toggle_app_hotkey(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    hotkey: String,
) -> Result<OverlayConnectionState, String> {
    ensure_overlay_window(&window)?;
    shortcuts::change(&app, &state, HotkeyAction::Toggle, &hotkey).await?;
    Ok(fetch_connection_state(&state).await)
}

#[tauri::command]
async fn overlay_set_hotkey_recording(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    recording: bool,
) -> Result<(), String> {
    ensure_overlay_window(&window)?;
    shortcuts::recording(&app, &state, recording).await
}

fn hud_opacity_only(patch: &OverlayAppSettingsPatch) -> bool {
    matches!(
        patch,
        OverlayAppSettingsPatch {
            passive_hud_opacity: Some(_),
            lang: None,
            hide_on_blur: None,
            restore_clipboard: None,
            launch_at_login: None,
        }
    )
}

#[tauri::command]
async fn overlay_update_settings(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    patch: OverlayAppSettingsPatch,
) -> Result<OverlayConnectionState, String> {
    ensure_guide_window(&window)?;
    if window.label() == TREE_HUD_LABEL && !hud_opacity_only(&patch) {
        return Err("패시브 가이드에서는 투명도만 변경할 수 있습니다.".into());
    }
    let lang_changed = {
        let mut desktop = state.desktop();
        let lang = desktop.config.settings.lang.clone();
        state.settings_store.update_settings(&mut desktop.config, patch)?;
        desktop.load_error = None;
        lang != desktop.config.settings.lang
    };
    sync_tray_labels(&app, &state);
    passive_hud::notify(&app, &state);
    if lang_changed {
        passive_hud::build_changed(&app, &state);
    }
    diagnostics::log("Desktop preferences updated");
    Ok(fetch_connection_state(&state).await)
}

#[tauri::command]
async fn overlay_set_settings_open(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    open: bool,
) -> Result<(), String> {
    ensure_overlay_window(&window)?;
    state.settings_open.store(open, Ordering::SeqCst);
    Ok(())
}

#[tauri::command]
async fn overlay_open_main_app(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<(), String> {
    ensure_overlay_window(&window)?;
    open_public_main_window(&app, &state, true, None).map(|_| ())
}

#[tauri::command]
async fn overlay_open_logs_dir(app: AppHandle, window: WebviewWindow) -> Result<(), String> {
    ensure_overlay_window(&window)?;
    let dir = diagnostics::logs_dir()?;
    app.opener()
        .open_path(dir.to_string_lossy().into_owned(), None::<&str>)
        .map_err(|e| format!("진단 로그 폴더 열기 실패: {e}"))
}

#[tauri::command]
async fn overlay_get_diagnostics_summary(window: WebviewWindow) -> Result<String, String> {
    ensure_overlay_window(&window)?;
    diagnostics::summary()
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
    league: Option<String>,
) -> Result<Value, String> {
    ensure_overlay_window(&window)?;
    state
        .api
        .lookup_economy(
            &game,
            &name,
            &kind,
            base.as_deref(),
            corrupted,
            league.as_deref(),
        )
        .await
}

#[tauri::command]
async fn overlay_get_leagues(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    game: String,
) -> Result<Value, String> {
    ensure_overlay_window(&window)?;
    state.api.get_economy_leagues(&game).await
}

#[tauri::command]
async fn overlay_get_db_affixes(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    game: String,
) -> Result<Value, String> {
    ensure_overlay_window(&window)?;
    state.api.get_db_affixes(&game).await
}

#[tauri::command]
async fn overlay_resolve_item_icon(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    game: String,
    name: Option<String>,
    base: Option<String>,
    rarity: Option<String>,
    kind: Option<String>,
) -> Result<Option<String>, String> {
    ensure_overlay_window(&window)?;
    state
        .api
        .resolve_item_icon_data_uri(
            &game,
            name.as_deref(),
            base.as_deref(),
            rarity.as_deref(),
            kind.as_deref(),
        )
        .await
}

/// 공식 PoE 거래소 도메인(`kr.pathofexile.com`, `www.pathofexile.com`)의 `/trade*` 경로만 시스템 브라우저로 연다.
#[tauri::command]
async fn overlay_open_trade_url(
    app: AppHandle,
    window: WebviewWindow,
    url: String,
) -> Result<(), String> {
    ensure_overlay_window(&window)?;
    let parsed = Url::parse(url.trim()).map_err(|_| "유효하지 않은 거래소 URL입니다.")?;
    let host_ok = matches!(
        parsed.host_str(),
        Some("kr.pathofexile.com") | Some("www.pathofexile.com") | Some("pathofexile.com")
    );
    let path_ok = parsed.path().starts_with("/trade");
    if parsed.scheme() != "https" || !host_ok || !path_ok {
        return Err("허용되지 않은 외부 링크입니다. 공식 PoE 거래소 URL만 열 수 있습니다.".into());
    }
    app.opener()
        .open_url(parsed.as_str(), None::<&str>)
        .map_err(|e| format!("거래소 브라우저 열기 실패: {e}"))
}

/// 사용자 PC에서 직접 공식 PoE 거래소 API(search + fetch)를 호출해 상위 10건 실매물과 필터 적용 URL을 반환한다.
#[tauri::command]
async fn overlay_trade_search(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    request: TradeSearchRequest,
) -> Result<TradeSearchOutcome, String> {
    ensure_overlay_window(&window)?;
    Ok(state.trade.search_live(&state.api, &request).await)
}

#[tauri::command]
async fn overlay_get_craft_candidates(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    game: String,
    league: String,
    raw: String,
    lang: String,
) -> Result<Value, String> {
    ensure_overlay_window(&window)?;
    let raw = validate_poe_clipboard(&raw)?;
    state
        .trade
        .get_craft_candidates(&state.api, &game, &league, &raw, &lang)
        .await
}

#[tauri::command]
async fn overlay_search_trade_craft_upside(
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    request: CraftUpsideRequest,
) -> Result<CraftUpsideOutcome, String> {
    ensure_overlay_window(&window)?;
    Ok(state.trade.search_trade_craft_upside(&request).await)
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
        state.store.clear_if_current(&token)?;
        passive_hud::build_changed(window.app_handle(), &state);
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
                                passive_hud::build_changed(&app_clone, &state_clone);
                                let conn_state = OverlayConnectionState {
                                    paired: true,
                                    user_name: Some(exchanged.user.name),
                                    device_name: Some(exchanged.device_name),
                                    active_build: exchanged.build,
                                    builds: exchanged.builds,
                                    ..local_connection_state(&state_clone)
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
            passive_hud::build_changed(window.app_handle(), &state);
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
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
    session_id: String,
) -> Result<OverlayConnectionState, String> {
    ensure_overlay_window(&window)?;
    let Some(token) = state.store.load()? else {
        return Err("연결된 기기 토큰이 없습니다.".into());
    };
    let me = state.api.switch_build(&token, &session_id).await?;
    ensure_same_device(&state, &token)?;
    passive_hud::build_changed(&app, &state);
    Ok(OverlayConnectionState {
        paired: true,
        user_name: Some(me.user.name),
        device_name: Some(me.device_name),
        active_build: me.build,
        builds: me.builds,
        ..local_connection_state(&state)
    })
}

#[tauri::command]
async fn overlay_revoke_pairing(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<OverlayConnectionState, String> {
    ensure_overlay_window(&window)?;
    let cleared = if let Ok(Some(token)) = state.store.load() {
        let _ = state.api.revoke(&token).await;
        state.store.clear_if_current(&token)
    } else {
        state.store.clear()
    };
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
    cleared?;
    passive_hud::build_changed(&app, &state);
    Ok(fetch_connection_state(&state).await)
}

async fn hide_overlay(
    app: &AppHandle,
    window: &WebviewWindow,
    state: &AppState,
) -> Result<(), String> {
    shortcuts::recording(app, state, false).await?;
    window.hide().map_err(|e| format!("오버레이 숨김 실패: {e}"))?;
    if state.settings_open.swap(false, Ordering::SeqCst) {
        app.emit_to(OVERLAY_LABEL, "overlay-closed", ())
            .map_err(|e| format!("설정 창 닫기 알림 실패: {e}"))?;
    }
    Ok(())
}

#[tauri::command]
async fn overlay_hide(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, Arc<AppState>>,
) -> Result<(), String> {
    ensure_overlay_window(&window)?;
    hide_overlay(&app, &window, &state).await
}

/// 카카오 등 관리자 권한 게임 클라이언트와 UIPI 권한 수준을 맞추기 위해
/// Windows 표준 UAC 승격 프롬프트(`runas`)로 앱을 관리자 권한 재실행한다.
#[tauri::command]
async fn overlay_restart_as_admin(
    app: AppHandle,
    window: WebviewWindow,
) -> Result<(), String> {
    ensure_overlay_window(&window)?;
    if is_current_process_elevated() {
        return Ok(());
    }
    // The elevated instance waits for us to exit. Cancelling UAC keeps both keys.
    launch_self_as_admin()?;
    app.exit(0);
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    hotkey::wait_for_parent_if_requested();
    let origin_env = std::env::var("POB_AGENT_API_ORIGIN").ok();
    let api_origin = resolve_api_origin(origin_env.as_deref());
    let api = OverlayApiClient::new(api_origin.clone()).expect("failed to init overlay api client");
    let trade = TradeClient::new().expect("failed to init local trade client");
    let store = DeviceTokenStore::default_store().expect("failed to init DPAPI token store");
    let settings_store = SettingsStore::default_store().expect("failed to init desktop settings");
    let mut desktop = DesktopState::default();
    match settings_store.load() {
        Ok(config) => desktop.config = config,
        Err(err) => {
            diagnostics::log("Could not load desktop preferences");
            desktop.load_error = Some(err);
        }
    }
    let initial_config = desktop.config.clone();
    let initial_tray = tray_labels(&desktop.config);

    let shared_state = Arc::new(AppState {
        api,
        trade,
        store,
        settings_store,
        desktop: StdMutex::new(desktop),
        shortcut_update: Mutex::new(()),
        hud: PassiveHud::default(),
        settings_open: AtomicBool::new(false),
        capture_in_flight: AtomicBool::new(false),
        main_opening: StdMutex::new(()),
        main_page_loaded: AtomicBool::new(false),
        pending_craft_handoff: StdMutex::new(None),
        next_handoff_id: AtomicU64::new(1),
        tray_items: StdMutex::new(None),
        pending_pairing: Mutex::new(None),
        pending_google_login: Mutex::new(None),
        pending_desktop_redeem: StdMutex::new(None),
    });

    let state_for_shortcut = shared_state.clone();
    let state_for_setup = shared_state.clone();

    tauri::Builder::default()
        .manage(shared_state)
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if app.get_webview_window(MAIN_LABEL).is_some() {
                show_main_window(app);
            } else {
                show_overlay_window(app);
            }
        }))
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(updater::DesktopUpdater::new())
        .plugin(tauri_plugin_clipboard_manager::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(move |app, shortcut, event| {
                    if event.state() != ShortcutState::Pressed {
                        return;
                    }
                    let snapshot = state_for_shortcut.desktop().clone();
                    let action = match snapshot.action(shortcut) {
                        None => return,
                        Some(HotkeyAction::Toggle) => {
                            toggle_main_from_event(app, &state_for_shortcut);
                            return;
                        }
                        Some(HotkeyAction::PassiveHud) => {
                            passive_hud::dispatch(app, HudAction::Toggle);
                            return;
                        }
                        Some(action @ (HotkeyAction::Price | HotkeyAction::Craft)) => action,
                    };
                    let active_text = match action {
                        HotkeyAction::Craft => snapshot.config.craft_hotkey,
                        _ => snapshot.config.hotkey,
                    };
                    let restore_clipboard = snapshot.config.settings.restore_clipboard;
                    if state_for_shortcut
                        .capture_in_flight
                        .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
                        .is_err()
                    {
                        return;
                    }

                    struct CaptureInFlightGuard(Arc<AppState>);
                    impl Drop for CaptureInFlightGuard {
                        fn drop(&mut self) {
                            self.0.capture_in_flight.store(false, Ordering::SeqCst);
                        }
                    }

                    let app_clone = app.clone();
                    let state_done = state_for_shortcut.clone();
                    tauri::async_runtime::spawn_blocking(move || {
                        let _guard = CaptureInFlightGuard(state_done.clone());
                        // 오버레이가 이미 열려 포커스를 쥐고 있었다면 먼저 숨기고 커서 아래 PoE 창으로 포커스를 복구한다.
                        let mut focus_switched = false;
                        if is_foreground_our_process() {
                            if let Some(ov) = app_clone.get_webview_window(OVERLAY_LABEL) {
                                if ov.is_visible().unwrap_or(false) {
                                    let _ = ov.hide();
                                    focus_switched = true;
                                }
                            }
                        }
                        if focus_poe_window_under_cursor_if_needed() {
                            focus_switched = true;
                        }
                        if focus_switched {
                            std::thread::sleep(Duration::from_millis(55));
                        }

                        // 포커스가 게임(PoE)에 남아 있는 상태에서 Ctrl+Alt+C(폴백 Ctrl+C) 자동 복사 수행
                        let payload = capture_clipboard(&app_clone, &active_text, restore_clipboard);
                        let emit_to_overlay = |notice_payload: ClipboardCapturePayload| {
                            if let Some(win) = app_clone.get_webview_window(OVERLAY_LABEL) {
                                window_bounds::restore(&win, &state_done, true);
                            }
                            show_overlay_window(&app_clone);
                            let _ = app_clone.emit_to(
                                OVERLAY_LABEL,
                                "overlay-clipboard-item",
                                notice_payload,
                            );
                        };

                        if action == HotkeyAction::Price {
                            emit_to_overlay(payload);
                            return;
                        }

                        // 크래프팅 바로 열기 단축키(기본 Ctrl+Alt+D): 오류·권한·PoE1·명백한 비제작 대상은 오버레이에 안내한다.
                        if payload.elevation_required
                            || payload.rejected_reason.is_some()
                            || payload.text.is_none()
                        {
                            emit_to_overlay(payload);
                            return;
                        }
                        if payload.detected_game.as_deref() == Some("poe1") {
                            emit_to_overlay(ClipboardCapturePayload {
                                text: None,
                                rejected_reason: Some(CRAFT_POE2_ONLY_ERR.into()),
                                elevation_required: false,
                                detected_game: payload.detected_game,
                            });
                            return;
                        }
                        let raw = payload.text.expect("checked above");
                        if is_obviously_non_craftable_clipboard(&raw) {
                            emit_to_overlay(ClipboardCapturePayload {
                                text: None,
                                rejected_reason: Some(CRAFT_NON_CRAFTABLE_ERR.into()),
                                elevation_required: false,
                                detected_game: payload.detected_game,
                            });
                            return;
                        }
                        if let Err(err) =
                            open_main_window_with_craft_item(&app_clone, &state_done, "poe2", raw)
                        {
                            emit_to_overlay(ClipboardCapturePayload {
                                text: None,
                                rejected_reason: Some(err),
                                elevation_required: false,
                                detected_game: payload.detected_game,
                            });
                        }
                    });
                })
                .build(),
        )
        .setup(move |app| {
            diagnostics::log("POB AGENT Desktop started");
            shortcuts::restore(app.handle(), &state_for_setup);
            if let Some(win) = app.get_webview_window(OVERLAY_LABEL) {
                window_bounds::restore(&win, &state_for_setup, false);
                window_bounds::watch(&win);
            }
            let show_overlay =
                MenuItemBuilder::with_id("show_overlay", initial_tray.overlay).build(app)?;
            let open_craft =
                MenuItemBuilder::with_id("open_craft", initial_tray.craft).build(app)?;
            let open_web = MenuItemBuilder::with_id("open_web", initial_tray.main).build(app)?;
            let hud = MenuItemBuilder::with_id("toggle_hud", initial_tray.hud).build(app)?;
            let unlock_hud = MenuItemBuilder::with_id("unlock_hud", initial_tray.unlock_hud).build(app)?;
            let open_settings =
                MenuItemBuilder::with_id("open_settings", initial_tray.settings).build(app)?;
            let update =
                MenuItemBuilder::with_id("check_update", updater::CHECK_LABEL).build(app)?;
            app.manage(updater::UpdateMenu(update.clone()));
            let quit = MenuItemBuilder::with_id("quit", initial_tray.quit).build(app)?;
            *state_for_setup.tray_items.lock().expect("tray items lock") = Some(TrayItems {
                overlay: show_overlay.clone(),
                craft: open_craft.clone(),
                hud: hud.clone(),
                unlock_hud: unlock_hud.clone(),
                main: open_web.clone(),
                settings: open_settings.clone(),
                quit: quit.clone(),
            });
            let menu = MenuBuilder::new(app)
                .items(&[
                    &show_overlay,
                    &open_craft,
                    &open_web,
                    &hud,
                    &unlock_hud,
                    &open_settings,
                    &update,
                    &quit,
                ])
                .build()?;

            let state_for_menu = state_for_setup.clone();
            let mut tray_builder = TrayIconBuilder::with_id(TRAY_ID)
                .menu(&menu)
                .tooltip(initial_tray.tooltip)
                .on_menu_event(move |app, event| match event.id().as_ref() {
                    "show_overlay" => show_overlay_window(app),
                    "open_craft" => open_craft_main_from_event(app, &state_for_menu),
                    "toggle_hud" => passive_hud::dispatch(app, HudAction::Toggle),
                    "unlock_hud" => passive_hud::dispatch(app, HudAction::ClickThrough(false)),
                    "open_web" => toggle_main_from_event(app, &state_for_menu),
                    "open_settings" => {
                        state_for_menu.settings_open.store(true, Ordering::SeqCst);
                        show_overlay_window(app);
                        let _ = app.emit_to(OVERLAY_LABEL, "overlay-open-settings", ());
                    }
                    "check_update" => {
                        state_for_menu.settings_open.store(true, Ordering::SeqCst);
                        show_overlay_window(app);
                        let _ = app.emit_to(OVERLAY_LABEL, "overlay-open-update", ());
                    }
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

            // 시작 썸네일 스플래시(화면 중앙 → 트레이로 이동) 실행과 병렬로 새 버전 여부를 즉시 확인한다.
            spawn_startup_splash(app.handle(), &initial_config);
            let handle = app.handle().clone();
            tauri::async_runtime::spawn(async move {
                tokio::time::sleep(Duration::from_millis(300)).await;
                let _ = updater::check(&handle, true).await;
            });

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            overlay_get_state,
            overlay_save_poe2_build_planner,
            overlay_open_build_planner_dir,
            overlay_get_passive_guide,
            overlay_toggle_passive_hud,
            overlay_hide_passive_hud,
            overlay_set_passive_hud_click_through,
            overlay_set_passive_hud_hotkey,
            overlay_set_craft_hotkey,
            overlay_open_craft_item,
            overlay_get_update_status,
            overlay_check_update,
            overlay_install_update,
            overlay_set_hotkey,
            overlay_set_toggle_app_hotkey,
            overlay_set_hotkey_recording,
            overlay_update_settings,
            overlay_set_settings_open,
            overlay_open_main_app,
            overlay_open_logs_dir,
            overlay_get_diagnostics_summary,
            overlay_lookup_economy,
            overlay_get_leagues,
            overlay_get_db_affixes,
            overlay_resolve_item_icon,
            overlay_open_trade_url,
            overlay_trade_search,
            overlay_get_craft_candidates,
            overlay_search_trade_craft_upside,
            overlay_compare_slots,
            overlay_start_google_login,
            overlay_cancel_google_login,
            overlay_start_pairing,
            overlay_poll_pairing,
            overlay_switch_build,
            overlay_revoke_pairing,
            overlay_hide,
            overlay_restart_as_admin,
        ])
        .run(tauri::generate_context!())
        .expect("error while running POB AGENT Desktop");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hud_is_restricted_to_local_bundles_and_opacity_edits() {
        let local = |s| is_local_bundle(&Url::parse(s).unwrap());
        assert!(local("tauri://localhost/passive-hud.html"));
        assert!(local("http://tauri.localhost/passive-hud.html"));
        assert!(!local("https://example.invalid/passive-hud.html"));
        assert!(!local("https://tauri.localhost.example.invalid/"));
        assert!(!local("http://localhost:1421/passive-hud.html"));
        let patch = |fields| hud_opacity_only(&serde_json::from_value(fields).unwrap());
        assert!(patch(serde_json::json!({"passiveHudOpacity": 90})));
        assert!(!patch(serde_json::json!({"passiveHudOpacity": 90, "launchAtLogin": true})));
        assert!(!patch(serde_json::json!({"lang": "ja"})));
    }

    #[test]
    fn accepts_only_the_same_fresh_copy_for_restoration() {
        let copy = CopySynthResult::FreshCopy { before: 5, after: 7 };
        assert!(copy_still_current(copy, 7));
        assert!(!copy_still_current(copy, 8));
        assert!(!copy_still_current(copy, 0));
        assert!(!copy_still_current(CopySynthResult::Unchanged, 7));
        assert!(!copy_still_current(CopySynthResult::ElevationRequired, 7));
    }

    #[test]
    fn desktop_identity_and_capture_use_the_ui_contract() {
        let version = env!("CARGO_PKG_VERSION");
        assert!(MAIN_USER_AGENT.ends_with(&format!("POB-AGENT-Desktop/{version} (MainWindow)")));
        let capture = ClipboardCapturePayload {
            text: None,
            rejected_reason: None,
            elevation_required: false,
            detected_game: Some("poe2".into()),
        };
        assert_eq!(
            serde_json::to_value(capture).unwrap(),
            serde_json::json!({
                "text": null,
                "rejectedReason": null,
                "elevationRequired": false,
                "detectedGame": "poe2"
            })
        );
        let mut config = DesktopSettings::default();
        config.settings.lang = "en".into();
        config.toggle_app_hotkey = "Alt+J".into();
        let labels = tray_labels(&config);
        assert_eq!(labels.overlay, "Open overlay (Ctrl+D)");
        assert_eq!(labels.craft, "Open Crafting Manager (Ctrl+Alt+D)");
        assert_eq!(labels.main, "Toggle POB AGENT (Alt+J)");
        assert_eq!(labels.settings, "Settings");
        assert!(
            labels.tooltip.contains("Ctrl+D")
                && labels.tooltip.contains("Ctrl+Alt+D")
                && labels.tooltip.contains("Alt+J")
        );
    }

    fn arm_slot(
        return_path: Option<&str>,
    ) -> (
        StdMutex<Option<PendingDesktopRedeem>>,
        oneshot::Receiver<Result<Option<String>, String>>,
    ) {
        let (tx, rx) = oneshot::channel();
        let slot = StdMutex::new(Some(PendingDesktopRedeem {
            stage: DesktopRedeemStage::Armed,
            return_path: return_path.map(ToString::to_string),
            completion_tx: Some(tx),
        }));
        (slot, rx)
    }

    #[test]
    fn redeem_state_machine_requires_exact_home_redirect_and_ignores_stale_loads() {
        let origin = "https://pobagent.com";
        let (slot, mut rx) = arm_slot(Some("/b/abc123"));

        // 1) 쿼리(?ticket=...)가 붙은 redeem URL은 Armed 상태에서도 허용하지 않는다.
        let bad_redeem = Url::parse("https://pobagent.com/api/auth/desktop/redeem?ticket=123").unwrap();
        assert_eq!(handle_redeem_navigation(&slot, origin, &bad_redeem), None);

        // 2) 정확한 /api/auth/desktop/redeem 1회 허용 -> Redeeming 전이
        let redeem_url = Url::parse("https://pobagent.com/api/auth/desktop/redeem").unwrap();
        assert_eq!(handle_redeem_navigation(&slot, origin, &redeem_url), Some(true));
        // 재진입(두 번째 호출)은 차단
        assert_eq!(handle_redeem_navigation(&slot, origin, &redeem_url), Some(false));

        // 3) 새 슬롯으로 정상 302 흐름 검증: 잔여 Finished(/b/old, /)는 RedirectedHome 이전이므로 무시
        let (slot, mut rx2) = arm_slot(Some("/b/abc123"));
        assert_eq!(handle_redeem_navigation(&slot, origin, &redeem_url), Some(true));
        handle_redeem_page_load(
            &slot,
            origin,
            PageLoadEvent::Finished,
            &Url::parse("https://pobagent.com/b/old").unwrap(),
        );
        handle_redeem_page_load(
            &slot,
            origin,
            PageLoadEvent::Finished,
            &Url::parse("https://pobagent.com/").unwrap(),
        );
        assert!(rx2.try_recv().is_err());

        // 4) 서버 302 -> 정확한 `/` 도착(on_navigation) 후 PageLoadEvent::Finished에서 성공 완료
        let home_url = Url::parse("https://pobagent.com/").unwrap();
        assert_eq!(handle_redeem_navigation(&slot, origin, &home_url), Some(true));
        assert!(rx2.try_recv().is_err());
        handle_redeem_page_load(&slot, origin, PageLoadEvent::Finished, &home_url);
        assert_eq!(rx2.try_recv().unwrap(), Ok(Some("/b/abc123".into())));
        assert!(rx.try_recv().unwrap().is_err());
    }

    #[test]
    fn redeem_fails_immediately_on_auth_error_before_spa_strips_query() {
        let origin = "https://pobagent.com";
        let (slot, mut rx) = arm_slot(None);
        let redeem_url = Url::parse("https://pobagent.com/api/auth/desktop/redeem").unwrap();
        assert_eq!(handle_redeem_navigation(&slot, origin, &redeem_url), Some(true));

        // 서버가 /?auth_error=invalid_state 로 리다이렉트하면 App.tsx가 쿼리를 지우기 전 on_navigation에서 즉시 실패 처리
        let err_url = Url::parse("https://pobagent.com/?auth_error=invalid_state").unwrap();
        assert_eq!(handle_redeem_navigation(&slot, origin, &err_url), Some(true));
        let res = rx.try_recv().unwrap();
        assert!(res.is_err());

        // 이후 App.tsx가 replaceState("/") 후 Finished를 발생시켜도 이미 실패로 확정되어 있다.
        handle_redeem_page_load(
            &slot,
            origin,
            PageLoadEvent::Finished,
            &Url::parse("https://pobagent.com/").unwrap(),
        );
        assert!(slot.lock().unwrap().is_none());
    }

    #[test]
    fn redeem_fails_when_server_does_not_redirect_away_from_redeem_path() {
        let origin = "https://pobagent.com";
        let (slot, mut rx) = arm_slot(None);
        let redeem_url = Url::parse("https://pobagent.com/api/auth/desktop/redeem").unwrap();
        assert_eq!(handle_redeem_navigation(&slot, origin, &redeem_url), Some(true));

        handle_redeem_page_load(&slot, origin, PageLoadEvent::Finished, &redeem_url);
        assert!(rx.try_recv().unwrap().is_err());
    }

    #[test]
    fn tray_labels_localize_korean_english_and_japanese_with_settings_entry() {
        let mut config = DesktopSettings::default();
        let ko = tray_labels(&config);
        assert!(ko.overlay.contains("오버레이 열기"));
        assert_eq!(ko.craft, "크래프팅 매니저 열기 (Ctrl+Alt+D)");
        assert!(ko.settings.contains("Settings"));
        assert_eq!(ko.quit, "종료");
        assert!(ko.tooltip.contains("Ctrl+Alt+D"));

        config.settings.lang = "en".into();
        let en = tray_labels(&config);
        assert!(en.overlay.contains("Open overlay"));
        assert_eq!(en.craft, "Open Crafting Manager (Ctrl+Alt+D)");
        assert_eq!(en.settings, "Settings");
        assert_eq!(en.quit, "Quit");

        config.settings.lang = "ja".into();
        let ja = tray_labels(&config);
        assert!(ja.overlay.contains("オーバーレイを開く"));
        assert_eq!(ja.craft, "クラフトマネージャーを開く (Ctrl+Alt+D)");
        assert!(ja.main.contains("切り替え"));
        assert!(ja.settings.contains("設定"));
        assert_eq!(ja.quit, "終了");
    }

    #[test]
    fn craft_handoff_script_encodes_base64_payload_safely_and_roundtrips() {
        use base64::Engine as _;

        let raw = "아이템 종류: 반지\n아이템 희귀도: 희귀\n\"</script><img onerror=alert(1)>`\\'\n루비 반지";
        let script = build_craft_handoff_eval_script(42, "poe2", raw).unwrap();
        assert!(script.contains("window.__POB_DESKTOP_CRAFT_HANDOFF__ = payload;"));
        assert!(script.contains(
            "window.dispatchEvent(new CustomEvent(\"pob-desktop-craft-handoff\", { detail: payload }));"
        ));
        assert!(
            !script.contains("</script>"),
            "원문 문자열이 Base64 바깥으로 직접 노출되면 안 된다"
        );

        let start = script.find("atob(\"").unwrap() + 6;
        let end = start + script[start..].find("\")").unwrap();
        let b64 = &script[start..end];
        assert!(b64
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'/' | b'=')));
        let decoded = base64::engine::general_purpose::STANDARD.decode(b64).unwrap();
        let parsed: serde_json::Value = serde_json::from_slice(&decoded).unwrap();
        assert_eq!(
            parsed,
            serde_json::json!({
                "id": 42,
                "game": "poe2",
                "raw": raw,
            })
        );
    }

    #[test]
    fn craft_handoff_url_guard_and_ttl_enforce_security_and_once_delivery() {
        let origin = "https://pobagent.com";
        assert_eq!(
            build_main_window_url(origin, Some("/craft")).unwrap().as_str(),
            "https://pobagent.com/craft"
        );
        assert!(build_main_window_url(origin, Some("https://evil.example/craft")).is_err());
        assert!(build_main_window_url(origin, Some("/api/auth/google/start")).is_err());

        for ok_url in [
            "https://pobagent.com/",
            "https://pobagent.com/craft",
            "https://pobagent.com/b/abc123",
            "https://pobagent.com/db/poe2/items",
        ] {
            assert!(
                is_craft_handoff_target_url(origin, &Url::parse(ok_url).unwrap()),
                "{ok_url}"
            );
        }
        for blocked_url in [
            "https://pobagent.com/admin",
            "https://pobagent.com/admin/logs",
            "https://pobagent.com/overlay/pair",
            "https://pobagent.com/api/auth/desktop/redeem",
            "https://pobagent.com/api/health",
            "https://evil.example/craft",
        ] {
            assert!(
                !is_craft_handoff_target_url(origin, &Url::parse(blocked_url).unwrap()),
                "{blocked_url}"
            );
        }

        let now = Instant::now();
        let slot = StdMutex::new(Some(PendingCraftHandoff {
            id: 7,
            game: "poe2".into(),
            raw: "Rarity: Rare\nTest".into(),
            created_at: now,
        }));
        // 30초 이내는 1회만 소비되고 두 번째 호출은 None이다.
        let taken = take_fresh_pending_craft_handoff(&slot, now + Duration::from_secs(30));
        assert_eq!(taken.map(|h| h.id), Some(7));
        assert!(take_fresh_pending_craft_handoff(&slot, now + Duration::from_secs(30)).is_none());

        // 30초 초과 페이로드는 만료 폐기된다.
        *slot.lock().unwrap() = Some(PendingCraftHandoff {
            id: 8,
            game: "poe2".into(),
            raw: "Rarity: Rare\nExpired".into(),
            created_at: now,
        });
        assert!(take_fresh_pending_craft_handoff(&slot, now + Duration::from_secs(31)).is_none());
        assert!(slot.lock().unwrap().is_none());
    }

    #[test]
    fn non_craftable_clipboard_filter_blocks_obvious_non_targets_and_passes_craftable_or_uncertain() {
        for blocked in [
            "Item Class: Belts\nRarity: Unique\nHeadhunter\nHeavy Belt",
            "아이템 종류: 허리띠\n아이템 희귀도: 고유\n헤드헌터\n무거운 허리띠",
            "Item Class: Stackable Currency\nRarity: Currency\nDivine Orb",
            "아이템 종류: 화폐\n아이템 희귀도: 화폐\n신성한 오브",
            "Item Class: Skill Gems\nRarity: Gem\nLightning Arrow",
            "아이템 종류: 스킬 젬\n아이템 희귀도: 젬\n번개 화살",
            "Item Class: Rings\nRarity: Rare\nRuby Ring\n--------\nUnidentified",
            "아이템 종류: 반지\n아이템 희귀도: 희귀\n루비 반지\n--------\n미확인",
            "アイテムクラス: 指輪\nレアリティ: ユニーク\nテスト",
            "アイテムクラス: 指輪\nレアリティ: レア\nテスト\n--------\n未鑑定",
        ] {
            assert!(is_obviously_non_craftable_clipboard(blocked), "{blocked}");
        }

        for allowed in [
            "Item Class: Rings\nRarity: Normal\nRuby Ring\n--------\nItem Level: 82",
            "Item Class: Rings\nRarity: Magic\nFlaming Ruby Ring\n--------\nItem Level: 82",
            "Item Class: Rings\nRarity: Rare\nStorm Loop\nRuby Ring\n--------\nItem Level: 82",
            "아이템 종류: 반지\n아이템 희귀도: 희귀\n폭풍의 고리\n루비 반지\n--------\n아이템 레벨: 82",
            "아이템 종류: 반지\n아이템 희귀도: 일반\n루비 반지",
            "Item Class: Unknown Class\nMystery Item",
        ] {
            assert!(!is_obviously_non_craftable_clipboard(allowed), "{allowed}");
        }
    }
}
