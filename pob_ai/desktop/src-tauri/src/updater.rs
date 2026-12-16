//! Signed update checks and installation are native-only. The overlay can
//! request an operation but never supplies a URL, a key, or installer bytes.

use crate::{
    api_client::OVERLAY_USER_AGENT, diagnostics, show_overlay_window, window_bounds, AppState,
    OVERLAY_LABEL, SPLASH_LABEL,
};
use serde::Serialize;
use std::sync::{atomic::Ordering, Arc, Mutex};
use std::time::{Duration, Instant};
use tauri::{menu::MenuItem, AppHandle, Emitter, Manager, Runtime, Wry};
use tauri_plugin_updater::{Update, UpdaterExt};
use time::{format_description::well_known::Rfc3339, OffsetDateTime};
use url::Url;

const ENDPOINT: &str = "https://pobagent.com/desktop/latest.json";
const VERSION: &str = env!("CARGO_PKG_VERSION");
const BUSY: &str = "업데이트 작업이 이미 진행 중입니다.";
const CHECK_FAILED: &str = "업데이트 정보를 확인하지 못했습니다. 잠시 후 다시 시도해 주세요.";
const VERIFY_FAILED: &str = "업데이트 서명 또는 버전 검증에 실패해 설치를 중단했습니다.";
pub(super) const CHECK_LABEL: &str = "업데이트 확인";

pub(super) struct UpdateMenu(pub MenuItem<Wry>);

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct UpdateCheckResult {
    current_version: &'static str,
    available: bool,
    version: Option<String>,
    notes: Option<String>,
    pub_date: Option<String>,
    checked_at: String,
    error: Option<String>,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
enum Stage {
    #[default]
    Idle,
    Checking,
    Available,
    UpToDate,
    Downloading,
    Verifying,
    Installing,
    Restarting,
    Error,
}

#[derive(Clone, Debug, Default, Serialize)]
#[serde(rename_all = "camelCase")]
struct UpdateProgressEvent {
    stage: Stage,
    version: Option<String>,
    downloaded_bytes: u64,
    total_bytes: Option<u64>,
    percent: Option<f64>,
    message: Option<String>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct UpdateStatusSnapshot {
    current_version: &'static str,
    endpoint: String,
    last_check: Option<UpdateCheckResult>,
    progress: UpdateProgressEvent,
    busy: bool,
    startup_prompt_pending: bool,
}

#[derive(Default)]
struct UpdateState {
    last_check: Option<UpdateCheckResult>,
    pending: Option<Update>,
    progress: UpdateProgressEvent,
    startup_prompt_pending: bool,
}

pub(super) struct DesktopUpdater {
    endpoint: String,
    operation: tokio::sync::Mutex<()>,
    state: Mutex<UpdateState>,
}

impl DesktopUpdater {
    pub fn new() -> Self {
        #[cfg(any(debug_assertions, test))]
        let endpoint = std::env::var("POB_AGENT_UPDATE_ENDPOINT").unwrap_or_else(|_| ENDPOINT.into());
        #[cfg(not(any(debug_assertions, test)))]
        let endpoint = ENDPOINT.into();
        Self {
            endpoint,
            operation: tokio::sync::Mutex::new(()),
            state: Mutex::new(UpdateState::default()),
        }
    }

    pub fn status(&self) -> UpdateStatusSnapshot {
        let state = self.state.lock().expect("updater state lock");
        UpdateStatusSnapshot {
            current_version: VERSION,
            endpoint: self.endpoint.clone(),
            last_check: state.last_check.clone(),
            progress: state.progress.clone(),
            busy: self.operation.try_lock().is_err(),
            startup_prompt_pending: state.startup_prompt_pending,
        }
    }

    fn progress<R: Runtime>(&self, app: &AppHandle<R>, event: UpdateProgressEvent) {
        self.state.lock().expect("updater state lock").progress = event.clone();
        let _ = app.emit_to(OVERLAY_LABEL, "overlay-update-progress", event);
    }

    fn transition<R: Runtime>(&self, app: &AppHandle<R>, stage: Stage, message: Option<&str>) {
        let mut event = self.state.lock().expect("updater state lock").progress.clone();
        event.stage = stage;
        event.message = message.map(str::to_owned);
        self.progress(app, event);
    }

    async fn request<R: Runtime>(&self, app: &AppHandle<R>) -> Result<Option<Update>, &'static str> {
        let endpoint = Url::parse(&self.endpoint).map_err(|_| CHECK_FAILED)?;
        let local = matches!(endpoint.host_str(), Some("127.0.0.1" | "[::1]" | "localhost"));
        if endpoint.scheme() != "https"
            && !(cfg!(any(debug_assertions, test)) && local && endpoint.scheme() == "http")
        {
            return Err(CHECK_FAILED);
        }
        let mut builder = app.updater_builder()
            .endpoints(vec![endpoint.clone()]).map_err(|_| CHECK_FAILED)?
            .header("User-Agent", OVERLAY_USER_AGENT).map_err(|_| CHECK_FAILED)?
            .timeout(Duration::from_secs(12))
            .configure_client(|client| client.redirect(updater_http::redirect::Policy::none()));
        if local {
            builder = builder.no_proxy();
        }
        #[cfg(windows)]
        {
            // Passive NSIS owns the restart (/R). Preserve Tauri's cleanup
            // when replacing its before-exit callback to notify the overlay.
            let app = app.clone();
            builder = builder.restart_after_install(true).on_before_exit(move || {
                app.state::<DesktopUpdater>().transition(&app, Stage::Restarting, None);
                app.cleanup_before_exit();
            });
        }
        let updater = builder.build().map_err(|_| CHECK_FAILED)?;
        let mut pending = updater.check().await.map_err(|_| CHECK_FAILED)?;
        if let Some(update) = &mut pending {
            if update.download_url.origin() != endpoint.origin()
                || !update.download_url.username().is_empty()
                || update.download_url.password().is_some()
                || update.signature.trim().is_empty()
            {
                return Err(CHECK_FAILED);
            }
            // The plugin's check timeout does not carry over to the download.
            update.timeout = Some(Duration::from_secs(300));
        }
        Ok(pending)
    }

    async fn check_once<R: Runtime>(
        &self,
        app: &AppHandle<R>,
        startup: bool,
    ) -> Result<UpdateCheckResult, String> {
        let _operation = self.operation.try_lock().map_err(|_| BUSY)?;
        if startup && self.state.lock().expect("updater state lock").last_check.is_some() {
            return Err("이미 업데이트를 확인했습니다.".into());
        }
        self.progress(app, UpdateProgressEvent { stage: Stage::Checking, ..Default::default() });
        let response = self.request(app).await;
        let (pending, error) = match response {
            Ok(candidate) => (candidate, None),
            Err(message) => (None, Some(message.to_owned())),
        };
        let candidate = pending.as_ref();
        let result = UpdateCheckResult {
            current_version: VERSION,
            available: candidate.is_some(),
            version: candidate.map(|update| update.version.clone()),
            notes: candidate.and_then(|update| update.body.clone()),
            pub_date: candidate.and_then(|update| update.date)
                .and_then(|date| date.format(&Rfc3339).ok()),
            checked_at: OffsetDateTime::now_utc().format(&Rfc3339).expect("UTC timestamp"),
            error,
        };
        let stage = if result.error.is_some() {
            Stage::Error
        } else if result.available {
            Stage::Available
        } else {
            Stage::UpToDate
        };
        {
            let mut state = self.state.lock().expect("updater state lock");
            state.pending = pending;
            state.last_check = Some(result.clone());
            // 시작 직후 업데이트가 감지되면 오버레이 WebView가 늦게 마운트돼도 팝업을 띄울 수 있게 표시한다.
            if startup && result.available {
                state.startup_prompt_pending = true;
            } else if !result.available {
                state.startup_prompt_pending = false;
            }
        }
        self.progress(app, UpdateProgressEvent {
            stage,
            version: result.version.clone(),
            message: result.error.clone(),
            ..Default::default()
        });
        Ok(result)
    }

    async fn download<R: Runtime>(
        &self,
        app: &AppHandle<R>,
        update: &Update,
    ) -> Result<Vec<u8>, &'static str> {
        self.progress(app, UpdateProgressEvent {
            stage: Stage::Downloading,
            version: Some(update.version.clone()),
            ..Default::default()
        });
        let mut emitted = Instant::now();
        // The finish callback runs just before the plugin verifies the signed
        // artifact. Only a successful return may advance to installation.
        update.download(
            |size, total| {
                let mut state = self.state.lock().expect("updater state lock");
                let event = &mut state.progress;
                event.downloaded_bytes += size as u64;
                event.total_bytes = total;
                event.percent = total.filter(|&n| n > 0)
                    .map(|n| (100.0 * event.downloaded_bytes as f64 / n as f64).min(100.0));
                // Keep status exact while limiting UI work to 10 events/s.
                if emitted.elapsed() >= Duration::from_millis(100)
                    || total == Some(event.downloaded_bytes)
                {
                    let payload = event.clone();
                    drop(state);
                    let _ = app.emit_to(OVERLAY_LABEL, "overlay-update-progress", payload);
                    emitted = Instant::now();
                }
            },
            || self.transition(app, Stage::Verifying, None),
        ).await.map_err(|_| {
            if self.state.lock().expect("updater state lock").progress.stage == Stage::Verifying {
                VERIFY_FAILED
            } else {
                "업데이트 파일을 내려받지 못했습니다. 네트워크 연결을 확인해 주세요."
            }
        })
    }

    pub async fn install<R: Runtime>(&self, app: &AppHandle<R>) -> Result<(), String> {
        let _operation = self.operation.try_lock().map_err(|_| BUSY)?;
        let update = self.state.lock().expect("updater state lock").pending.clone()
            .ok_or("설치 가능한 업데이트가 없습니다. 업데이트를 먼저 확인해 주세요.")?;
        let result = self.download(app, &update).await.and_then(|bytes| {
            self.transition(app, Stage::Installing, None);
            update.install(bytes).map_err(|_| "업데이트 설치 프로그램을 실행할 수 없습니다.")
        });
        if let Err(message) = result {
            self.transition(app, Stage::Error, Some(message));
            return Err(message.into());
        }
        // On Windows a successful install has already exited into NSIS.
        #[cfg(not(windows))]
        self.transition(app, Stage::Restarting, None);
        app.restart()
    }
}

pub(super) async fn check(app: &AppHandle, startup: bool) -> Result<UpdateCheckResult, String> {
    let result = app.state::<DesktopUpdater>().check_once(app, startup).await?;
    let label = match &result.version {
        Some(version) => format!("새 버전 v{version} 업데이트"),
        None => CHECK_LABEL.into(),
    };
    if app.state::<UpdateMenu>().0.set_text(label).is_err() {
        diagnostics::log("Could not update tray menu");
    }
    // Return the failed check too, so the UI replaces any earlier offer.
    if result.error.is_some() {
        diagnostics::log("Desktop update check failed");
    }
    if startup && result.available {
        // 시작 스플래시 애니메이션이 끝난 뒤 자연스럽게 업데이트 안내 창을 띄운다(최대 2.5초 대기).
        for _ in 0..25 {
            if app.get_webview_window(SPLASH_LABEL).is_none() {
                break;
            }
            tokio::time::sleep(Duration::from_millis(100)).await;
        }
        let app_state = app.state::<Arc<AppState>>();
        app_state.settings_open.store(true, Ordering::SeqCst);
        if let Some(win) = app.get_webview_window(OVERLAY_LABEL) {
            if !win.is_visible().unwrap_or(false) {
                window_bounds::restore(&win, &app_state, false);
            }
        }
        show_overlay_window(app);
        let _ = app.emit_to(OVERLAY_LABEL, "overlay-update-available", &result);
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::loopback_auth::read_http_head;
    use serde_json::{json, Value};
    use tauri::test::{mock_builder, mock_context, noop_assets, MockRuntime};
    use tokio::io::AsyncWriteExt;
    use tokio::net::TcpListener;

    // Disposable Tauri signer fixture (--app-version 0.2.0). No private key
    // or executable is used by these tests.
    const TEST_KEY: &str = "dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWduIHB1YmxpYyBrZXk6IEFGNTlEMTVEQzkzODQyMjUKUldRbFFqakpYZEZacnhFK242WFdZR0x4VWIrZjJxNWNrWEhiRCs2R2pvaVVlZCt2NTd0TUZ0cmQK";
    const SIGNATURE: &str = "dW50cnVzdGVkIGNvbW1lbnQ6IHNpZ25hdHVyZSBmcm9tIHRhdXJpIHNlY3JldCBrZXkKUlVRbFFqakpYZEZacjJxcUoyeCtCeU4vZmxrelAvMUpaeTZZU0dCUHJBWDBCUGJpQjNFR1JNcGJQdmF4citHSUUwZGc3ZUp6SUM1Y1dKVzZMbjREZ0RwSy85OFJRV1kxUkE0PQp0cnVzdGVkIGNvbW1lbnQ6IHRpbWVzdGFtcDoxNzk3Mzc5MTEwCWZpbGU6Zml4dHVyZS50eHQJdmVyc2lvbjowLjIuMApKZzIyUk5oMlE1RTVDYXpMRjJGblkrQkJJUmJHd3hSYUdUMTFjdUFwWVRoSDB3Z0JZNGVKT3RiWWNuWjBLWXpSdWdiamxscm16NE5DeDRLbmg2SWhDZz09Cg==";
    const BYTES: &[u8] = b"POB AGENT inert update fixture\n";

    fn app() -> tauri::App<MockRuntime> {
        let config: Value = serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        let plugin = &config["plugins"]["updater"];
        assert_eq!(plugin["endpoints"], json!([ENDPOINT]));
        assert_ne!(plugin["pubkey"], TEST_KEY);
        let mut context = mock_context(noop_assets());
        context.package_info_mut().version = "0.1.0".parse().unwrap();
        context.config_mut().plugins.0.insert("updater".into(), plugin.clone());
        mock_builder()
            .plugin(tauri_plugin_updater::Builder::new().pubkey(TEST_KEY).build())
            .build(context)
            .unwrap()
    }

    async fn respond(listener: &TcpListener, path: &str, status: u16, body: &[u8]) {
        let (mut stream, _) = tokio::time::timeout(Duration::from_secs(5), listener.accept())
            .await.unwrap().unwrap();
        let request = String::from_utf8(read_http_head(&mut stream).await.unwrap()).unwrap();
        assert_eq!(request.lines().next().unwrap(), format!("GET {path} HTTP/1.1"));
        let agents: Vec<_> = request.lines()
            .filter_map(|line| line.split_once(':'))
            .filter(|(name, _)| name.eq_ignore_ascii_case("user-agent"))
            .map(|(_, value)| value.trim())
            .collect();
        assert_eq!(agents, [OVERLAY_USER_AGENT]);
        let headers = format!(
            "HTTP/1.1 {status} Test\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
            body.len()
        );
        stream.write_all(headers.as_bytes()).await.unwrap();
        stream.write_all(body).await.unwrap();
    }

    async fn serve(
        status: u16,
        version: &str,
        signature: &str,
        artifact: Option<&'static [u8]>,
    ) -> (DesktopUpdater, tokio::task::JoinHandle<()>) {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let origin = format!("http://{}", listener.local_addr().unwrap());
        let target = tauri_plugin_updater::target().unwrap();
        let manifest = json!({
            "version": version, "notes": "Changes", "pub_date": "2026-01-02T00:00:00Z",
            "platforms": {
                (target): { "url": format!("{origin}/package.exe"), "signature": signature }
            }
        });
        let server = tokio::spawn(async move {
            respond(&listener, "/latest.json", status, manifest.to_string().as_bytes()).await;
            if let Some(bytes) = artifact {
                respond(&listener, "/package.exe", 200, bytes).await;
            }
        });
        let service = DesktopUpdater {
            endpoint: format!("{origin}/latest.json"),
            ..DesktopUpdater::new()
        };
        (service, server)
    }

    #[tokio::test]
    async fn newer_signed_release_downloads_with_client_identity_and_busy_guard() {
        let app = app();
        let handle = app.handle();
        let (service, server) = serve(200, "0.2.0", SIGNATURE, Some(BYTES)).await;
        let (first, second, install) = tokio::join!(
            biased;
            service.check_once(handle, false),
            service.check_once(handle, false),
            service.install(handle),
        );
        let result = first.unwrap();
        assert!(result.available, "{result:?}");
        assert_eq!(second.unwrap_err(), BUSY);
        assert_eq!(install.unwrap_err(), BUSY);
        let status = serde_json::to_value(service.status()).unwrap();
        assert_eq!(status["busy"], false);
        assert_eq!(status["lastCheck"]["version"], "0.2.0");
        assert_eq!(status["lastCheck"]["notes"], "Changes");
        assert_eq!(status["lastCheck"]["pubDate"], "2026-01-02T00:00:00Z");
        assert_eq!(status["progress"]["stage"], "available");
        assert!(status["lastCheck"]["checkedAt"].as_str().unwrap().ends_with('Z'));
        let pending = service.state.lock().unwrap().pending.clone().unwrap();
        assert_eq!(service.download(handle, &pending).await.unwrap(), BYTES);
        let progress = service.status().progress;
        assert_eq!(progress.stage, Stage::Verifying);
        assert_eq!(progress.downloaded_bytes, BYTES.len() as u64);
        assert_eq!(progress.total_bytes, Some(BYTES.len() as u64));
        assert_eq!(progress.percent, Some(100.0));
        server.await.unwrap();
    }

    #[tokio::test]
    async fn tampered_signature_payload_and_wrong_signed_version_never_reach_install() {
        use base64::{engine::general_purpose::STANDARD, Engine};
        let app = app();
        let mut decoded = STANDARD.decode(SIGNATURE).unwrap();
        let signature_byte = decoded.iter().position(|b| *b == b'\n').unwrap() + 23;
        decoded[signature_byte] = if decoded[signature_byte] == b'A' { b'B' } else { b'A' };
        let bad = STANDARD.encode(decoded);
        for (version, sig, artifact) in [
            ("0.2.0", bad.as_str(), BYTES),
            ("0.2.0", SIGNATURE, b"altered".as_slice()),
            ("0.3.0", SIGNATURE, BYTES),
        ] {
            let (service, server) = serve(200, version, sig, Some(artifact)).await;
            assert!(service.check_once(app.handle(), false).await.unwrap().available);
            assert_eq!(service.install(app.handle()).await.unwrap_err(), VERIFY_FAILED);
            assert_eq!(service.status().progress.stage, Stage::Error);
            assert!(!service.status().busy);
            server.await.unwrap();
        }
    }

    #[tokio::test]
    async fn same_and_older_releases_do_not_offer_installation() {
        let app = app();
        for version in ["0.1.0", "0.0.9"] {
            let (service, server) = serve(200, version, SIGNATURE, None).await;
            let result = service.check_once(app.handle(), false).await.unwrap();
            assert!(!result.available && result.error.is_none());
            let status = serde_json::to_value(service.status()).unwrap();
            assert_eq!(status["progress"]["stage"], "up_to_date");
            assert!(service.install(app.handle()).await.is_err());
            server.await.unwrap();
        }
    }

    #[tokio::test]
    async fn http_failures_are_not_reported_as_up_to_date() {
        let app = app();
        for code in [404, 500] {
            let (service, server) = serve(code, "0.2.0", SIGNATURE, None).await;
            let result = service.check_once(app.handle(), true).await.unwrap();
            assert!(!result.available);
            assert_eq!(result.error.as_deref(), Some(CHECK_FAILED));
            assert_eq!(service.status().progress.stage, Stage::Error);
            assert!(!service.status().busy);
            assert!(service.install(app.handle()).await.is_err());
            server.await.unwrap();
        }
    }

    #[tokio::test]
    async fn startup_check_marks_prompt_pending_only_when_update_is_available() {
        let app = app();
        let (service, server) = serve(200, "0.2.0", SIGNATURE, None).await;
        let res = service.check_once(app.handle(), true).await.unwrap();
        assert!(res.available);
        let snap = serde_json::to_value(service.status()).unwrap();
        assert_eq!(snap["startupPromptPending"], true);
        server.await.unwrap();

        let (up_to_date_svc, server2) = serve(200, "0.1.0", SIGNATURE, None).await;
        let res2 = up_to_date_svc.check_once(app.handle(), true).await.unwrap();
        assert!(!res2.available);
        let snap2 = serde_json::to_value(up_to_date_svc.status()).unwrap();
        assert_eq!(snap2["startupPromptPending"], false);
        server2.await.unwrap();
    }
}
