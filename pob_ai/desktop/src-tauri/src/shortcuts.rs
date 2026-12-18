//! Serialize changes to the OS bindings. Never hold the settings lock
//! while the plugin dispatches work to the Windows message loop.

use crate::hotkey::parse_hotkey_string;
use crate::settings::DesktopSettings;
use crate::{diagnostics, sync_tray_labels, AppState};
use tauri::AppHandle;
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum HotkeyAction {
    Price,
    Toggle,
    PassiveHud,
    Craft,
}

#[derive(Clone, Default)]
pub(super) struct DesktopState {
    pub config: DesktopSettings,
    pub hotkey_conflict: Option<String>,
    pub toggle_app_hotkey_conflict: Option<String>,
    pub passive_hud_hotkey_conflict: Option<String>,
    pub craft_hotkey_conflict: Option<String>,
    pub load_error: Option<String>,
    recording: bool,
}

impl DesktopState {
    pub fn action(&self, shortcut: &Shortcut) -> Option<HotkeyAction> {
        if self.recording {
            return None;
        }
        if self.hotkey_conflict.is_none() && matches_key(&self.config.hotkey, shortcut) {
            Some(HotkeyAction::Price)
        } else if self.toggle_app_hotkey_conflict.is_none()
            && matches_key(&self.config.toggle_app_hotkey, shortcut)
        {
            Some(HotkeyAction::Toggle)
        } else if self.passive_hud_hotkey_conflict.is_none()
            && matches_key(&self.config.passive_hud_hotkey, shortcut)
        {
            Some(HotkeyAction::PassiveHud)
        } else if self.craft_hotkey_conflict.is_none()
            && matches_key(&self.config.craft_hotkey, shortcut)
        {
            Some(HotkeyAction::Craft)
        } else {
            None
        }
    }
}

fn matches_key(text: &str, shortcut: &Shortcut) -> bool {
    parse_hotkey_string(text).is_ok_and(|(key, _)| key == *shortcut)
}

fn replacement(
    config: &DesktopSettings,
    action: HotkeyAction,
    raw: &str,
) -> Result<(Shortcut, Shortcut, String), String> {
    let price = &config.hotkey;
    let toggle = &config.toggle_app_hotkey;
    let tree = &config.passive_hud_hotkey;
    let craft = &config.craft_hotkey;
    let (old, others) = match action {
        HotkeyAction::Price => (price, [toggle, tree, craft]),
        HotkeyAction::Toggle => (toggle, [price, tree, craft]),
        HotkeyAction::PassiveHud => (tree, [price, toggle, craft]),
        HotkeyAction::Craft => (craft, [price, toggle, tree]),
    };
    let (new, normalized) = parse_hotkey_string(raw)?;
    if others.into_iter().any(|other| matches_key(other, &new)) {
        return Err("다른 기능에 이미 지정된 단축키입니다.".into());
    }
    Ok((parse_hotkey_string(old)?.0, new, normalized))
}

fn register(app: &AppHandle, key: Shortcut, text: &str) -> Result<(), String> {
    let gs = app.global_shortcut();
    if gs.is_registered(key) {
        return Ok(());
    }
    gs.register(key).map_err(|err| {
        diagnostics::log("Global shortcut registration failed");
        format!("단축키({text}) 등록 실패. 다른 앱의 단축키 설정을 확인해 주세요. {err}")
    })
}

fn release(app: &AppHandle, key: Shortcut) -> Result<(), String> {
    let gs = app.global_shortcut();
    if gs.is_registered(key) {
        gs.unregister(key).map_err(|e| format!("단축키 해제 실패: {e}"))?;
    }
    Ok(())
}

// Try each independently. One conflict must not disable the other shortcuts.
pub(super) fn restore(app: &AppHandle, state: &AppState) {
    let config = state.desktop().config.clone();
    let bind = |text: &str| {
        parse_hotkey_string(text)
            .and_then(|(key, _)| register(app, key, text))
            .err()
    };
    let price = bind(&config.hotkey);
    let toggle = bind(&config.toggle_app_hotkey);
    let tree = bind(&config.passive_hud_hotkey);
    let craft = bind(&config.craft_hotkey);
    let mut desktop = state.desktop();
    desktop.hotkey_conflict = price;
    desktop.toggle_app_hotkey_conflict = toggle;
    desktop.passive_hud_hotkey_conflict = tree;
    desktop.craft_hotkey_conflict = craft;
    desktop.recording = false;
}

pub(super) async fn recording(
    app: &AppHandle,
    state: &AppState,
    recording: bool,
) -> Result<(), String> {
    let _update = state.shortcut_update.lock().await;
    if !recording {
        if state.desktop().recording {
            restore(app, state);
        }
        return Ok(());
    }
    let config = {
        let mut desktop = state.desktop();
        desktop.recording = true;
        desktop.config.clone()
    };
    for text in [
        &config.hotkey,
        &config.toggle_app_hotkey,
        &config.passive_hud_hotkey,
        &config.craft_hotkey,
    ] {
        if let Err(err) = parse_hotkey_string(text).and_then(|(key, _)| release(app, key)) {
            restore(app, state);
            return Err(err);
        }
    }
    Ok(())
}

fn apply_change(
    app: &AppHandle,
    state: &AppState,
    action: HotkeyAction,
    input: &str,
) -> Result<(), String> {
    let (old, new, text) = replacement(&state.desktop().config, action, input)?;
    // Preserve the previous binding until Windows has accepted the new one.
    register(app, new, &text)?;
    if old != new {
        if let Err(err) = release(app, old) {
            release(app, new)?;
            return Err(err);
        }
    }
    let mut desktop = state.desktop();
    let mut next = desktop.config.clone();
    match action {
        HotkeyAction::Price => next.hotkey = text,
        HotkeyAction::Toggle => next.toggle_app_hotkey = text,
        HotkeyAction::PassiveHud => next.passive_hud_hotkey = text,
        HotkeyAction::Craft => next.craft_hotkey = text,
    }
    if let Err(err) = state.settings_store.save(&next) {
        drop(desktop);
        if old != new {
            release(app, new)?;
        }
        return Err(err);
    }
    desktop.config = next;
    desktop.load_error = None;
    Ok(())
}

pub(super) async fn change(
    app: &AppHandle,
    state: &AppState,
    action: HotkeyAction,
    input: &str,
) -> Result<(), String> {
    let _update = state.shortcut_update.lock().await;
    let result = apply_change(app, state, action, input);
    // Validation, registration and persistence failures all end recording.
    restore(app, state);
    result?;
    sync_tray_labels(app, state);
    diagnostics::log("Global shortcut updated");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn all_bindings_exclude_each_other_even_with_aliases() {
        let settings = DesktopSettings::default();
        let bindings = [
            (HotkeyAction::Price, "Control+KeyD"),
            (HotkeyAction::Toggle, "Shift+Ctrl+KeyP"),
            (HotkeyAction::PassiveHud, "Shift+Ctrl+KeyT"),
            (HotkeyAction::Craft, "Alt+Control+KeyD"),
        ];
        for (target, _) in bindings {
            for (owner, alias) in bindings {
                assert_eq!(replacement(&settings, target, alias).is_ok(), target == owner);
            }
        }
        let (_, _, normalized) =
            replacement(&settings, HotkeyAction::PassiveHud, "alt+KeyJ").unwrap();
        assert_eq!(normalized, "Alt+J");
        let (_, _, craft_norm) =
            replacement(&settings, HotkeyAction::Craft, "shift + control + KeyE").unwrap();
        assert_eq!(craft_norm, "Ctrl+Shift+E");
    }

    #[test]
    fn recording_disables_all_but_a_conflict_only_blocks_its_key() {
        let mut state = DesktopState::default();
        let price = parse_hotkey_string("Ctrl+D").unwrap().0;
        let toggle = parse_hotkey_string("Ctrl+Shift+P").unwrap().0;
        let tree = parse_hotkey_string("Ctrl+Shift+T").unwrap().0;
        let craft = parse_hotkey_string("Ctrl+Alt+D").unwrap().0;
        assert_eq!(state.action(&price), Some(HotkeyAction::Price));
        assert_eq!(state.action(&toggle), Some(HotkeyAction::Toggle));
        assert_eq!(state.action(&tree), Some(HotkeyAction::PassiveHud));
        assert_eq!(state.action(&craft), Some(HotkeyAction::Craft));
        state.recording = true;
        assert_eq!(state.action(&price), None);
        assert_eq!(state.action(&toggle), None);
        assert_eq!(state.action(&tree), None);
        assert_eq!(state.action(&craft), None);
        state.recording = false;
        state.hotkey_conflict = Some("busy".into());
        assert_eq!(state.action(&price), None);
        assert_eq!(state.action(&toggle), Some(HotkeyAction::Toggle));
        assert_eq!(state.action(&tree), Some(HotkeyAction::PassiveHud));
        assert_eq!(state.action(&craft), Some(HotkeyAction::Craft));
        state.passive_hud_hotkey_conflict = Some("busy".into());
        assert_eq!(state.action(&tree), None);
        assert_eq!(state.action(&toggle), Some(HotkeyAction::Toggle));
        assert_eq!(state.action(&craft), Some(HotkeyAction::Craft));
        state.craft_hotkey_conflict = Some("busy".into());
        assert_eq!(state.action(&craft), None);
        assert_eq!(state.action(&toggle), Some(HotkeyAction::Toggle));
    }
}
