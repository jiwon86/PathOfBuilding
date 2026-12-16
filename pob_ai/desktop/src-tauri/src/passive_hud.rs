//! The guide has no clipboard, network or file permissions of its own.
use crate::{diagnostics, window_bounds, AppState, DesktopSettings, OVERLAY_LABEL, TREE_HUD_LABEL};
use serde::Serialize;
use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Emitter, Manager, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent};

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
enum Mode {
    #[default]
    Hidden,
    Interactive,
    ClickThrough,
}

#[derive(Clone, Copy)]
pub(super) enum Action {
    Toggle,
    Hide,
    ClickThrough(bool),
}

impl Mode {
    fn transition(self, action: Action) -> Self {
        match (self, action) {
            (_, Action::Hide) | (Self::Interactive, Action::Toggle) => Self::Hidden,
            (Self::Hidden, Action::ClickThrough(_)) => Self::Hidden,
            (_, Action::ClickThrough(true)) => Self::ClickThrough,
            (_, Action::Toggle | Action::ClickThrough(false)) => Self::Interactive,
        }
    }
}

#[derive(Default)]
pub(super) struct PassiveHud {
    // Serialize webview, hotkey and tray operations without blocking the window event loop.
    change: tokio::sync::Mutex<()>,
    mode: Mutex<Mode>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct HudState {
    pub visible: bool,
    pub click_through: bool,
    pub opacity: u8,
    pub hotkey: String,
}

impl PassiveHud {
    pub(super) fn snapshot(&self, config: &DesktopSettings) -> HudState {
        let mode = *self.mode.lock().expect("passive HUD mode");
        HudState {
            visible: mode != Mode::Hidden,
            click_through: mode == Mode::ClickThrough,
            opacity: config.settings.passive_hud_opacity,
            hotkey: config.passive_hud_hotkey.clone(),
        }
    }
}

fn window(app: &AppHandle, state: &AppState) -> Result<WebviewWindow, String> {
    if let Some(win) = app.get_webview_window(TREE_HUD_LABEL) {
        return Ok(win);
    }
    let (width, height) = window_bounds::TREE_HUD_INITIAL_SIZE;
    let (min_width, min_height) = window_bounds::TREE_HUD_MIN_SIZE;
    let win = WebviewWindowBuilder::new(
        app,
        TREE_HUD_LABEL,
        WebviewUrl::App("passive-hud.html".into()),
    )
    .title("POB AGENT · Passive Guide")
    .inner_size(width, height)
    .min_inner_size(min_width, min_height)
    .decorations(false)
    .always_on_top(true)
    .transparent(true)
    .shadow(false)
    .skip_taskbar(true)
    .resizable(true)
    .focused(false)
    .focusable(false)
    .visible(false)
    .on_navigation(|url| crate::is_local_bundle(url) && url.path() == "/passive-hud.html")
    .build()
    .map_err(|e| format!("패시브 가이드 창을 만들지 못했습니다. {e}"))?;
    window_bounds::restore(&win, state, false);
    window_bounds::watch(&win);
    let handle = app.clone();
    win.on_window_event(move |event| {
        if let WindowEvent::CloseRequested { api, .. } = event {
            api.prevent_close();
            dispatch(&handle, Action::Hide);
        }
    });
    Ok(win)
}

pub(super) fn notify(app: &AppHandle, state: &AppState) -> HudState {
    let data = state.hud.snapshot(&state.desktop().config);
    for label in [OVERLAY_LABEL, TREE_HUD_LABEL] {
        let _ = app.emit_to(label, "passive-hud-state", &data);
    }
    data
}

pub(super) fn build_changed(app: &AppHandle, state: &AppState) {
    let lang = state.desktop().config.settings.lang.clone();
    let _ = app.emit_to(TREE_HUD_LABEL, "overlay-build-switched", serde_json::json!({"lang": lang}));
}

pub(super) async fn apply(
    app: &AppHandle,
    state: &AppState,
    action: Action,
) -> Result<HudState, String> {
    let _guard = state.hud.change.lock().await;
    let before = *state.hud.mode.lock().expect("passive HUD mode");
    let next = before.transition(action);
    if next != before {
        let win = window(app, state)?;
        if next == Mode::Hidden {
            win.hide().map_err(|e| format!("가이드를 숨기지 못했습니다. {e}"))?;
        } else {
            // Show without activating the game overlay. Allow explicit focus
            // for text search and copying only while the user can click it.
            let interactive = next == Mode::Interactive;
            win.set_focusable(interactive)
                .map_err(|e| format!("가이드 입력 설정을 변경하지 못했습니다. {e}"))?;
            if let Err(err) = win.set_ignore_cursor_events(!interactive) {
                let _ = win.set_focusable(before == Mode::Interactive);
                return Err(format!("클릭 통과 설정을 변경하지 못했습니다. {err}"));
            }
            if before == Mode::Hidden {
                window_bounds::restore(&win, state, true);
                win.show().map_err(|e| format!("가이드를 표시하지 못했습니다. {e}"))?;
            }
        }
        *state.hud.mode.lock().expect("passive HUD mode") = next;
    }
    Ok(notify(app, state))
}

pub(super) fn dispatch(app: &AppHandle, action: Action) {
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let state = app.state::<Arc<AppState>>();
        if apply(&app, &state, action).await.is_err() {
            diagnostics::log("Passive guide window operation failed");
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hotkey_unlocks_first_and_never_reopens_locked() {
        let visible = Mode::Hidden.transition(Action::Toggle);
        assert_eq!(visible, Mode::Interactive);
        let locked = visible.transition(Action::ClickThrough(true));
        assert_eq!(locked, Mode::ClickThrough);
        assert_eq!(locked.transition(Action::Toggle), visible);
        assert_eq!(locked.transition(Action::ClickThrough(false)), visible);
        assert_eq!(visible.transition(Action::Toggle), Mode::Hidden);
        assert_eq!(locked.transition(Action::Hide).transition(Action::Toggle), visible);
        assert_eq!(Mode::Hidden.transition(Action::ClickThrough(true)), Mode::Hidden);
    }
}
