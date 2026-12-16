//! User preferences shared by the overlay, public window and tray.

use crate::hotkey::{
    parse_hotkey_string, DEFAULT_HOTKEY_TEXT, DEFAULT_PASSIVE_HUD_HOTKEY_TEXT,
    DEFAULT_TOGGLE_HOTKEY_TEXT,
};
use crate::security::app_data_dir;
use serde::{de::DeserializeOwned, Deserialize, Serialize};
use std::collections::BTreeMap;
use std::fs;
use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};
use tempfile::NamedTempFile;

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub struct OverlayAppSettings {
    pub lang: String,
    pub hide_on_blur: bool,
    pub restore_clipboard: bool,
    pub launch_at_login: bool,
    #[serde(deserialize_with = "read_hud_opacity")]
    pub passive_hud_opacity: u8,
}

impl Default for OverlayAppSettings {
    fn default() -> Self {
        Self {
            lang: "ko".into(),
            hide_on_blur: false,
            restore_clipboard: false,
            launch_at_login: false,
            passive_hud_opacity: 86,
        }
    }
}

#[derive(Debug, Default, Deserialize)]
#[serde(default, rename_all = "camelCase", deny_unknown_fields)]
pub struct OverlayAppSettingsPatch {
    #[serde(deserialize_with = "patch_value")]
    pub lang: Option<String>,
    #[serde(deserialize_with = "patch_value")]
    pub hide_on_blur: Option<bool>,
    #[serde(deserialize_with = "patch_value")]
    pub restore_clipboard: Option<bool>,
    #[serde(deserialize_with = "patch_value")]
    pub launch_at_login: Option<bool>,
    #[serde(deserialize_with = "patch_hud_opacity")]
    pub passive_hud_opacity: Option<u8>,
}

fn read_hud_opacity<'de, D: serde::Deserializer<'de>>(input: D) -> Result<u8, D::Error> {
    Ok(i64::deserialize(input)?.clamp(40, 100) as u8)
}

fn patch_hud_opacity<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Option<u8>, D::Error> {
    read_hud_opacity(input).map(Some)
}

// Only omitted fields may be absent. A supplied null is not a preference.
fn patch_value<'de, D, T>(input: D) -> Result<Option<T>, D::Error>
where
    D: serde::Deserializer<'de>,
    T: Deserialize<'de>,
{
    T::deserialize(input).map(Some)
}

/// Physical coordinates on the virtual desktop. Left/top monitors can be negative.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct WindowBounds {
    pub x: i32,
    pub y: i32,
    pub width: u32,
    pub height: u32,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub struct DesktopSettings {
    pub hotkey: String,
    pub toggle_app_hotkey: String,
    pub passive_hud_hotkey: String,
    pub settings: OverlayAppSettings,
    pub window_bounds: BTreeMap<String, WindowBounds>,
}

impl Default for DesktopSettings {
    fn default() -> Self {
        Self {
            hotkey: DEFAULT_HOTKEY_TEXT.into(),
            toggle_app_hotkey: DEFAULT_TOGGLE_HOTKEY_TEXT.into(),
            passive_hud_hotkey: DEFAULT_PASSIVE_HUD_HOTKEY_TEXT.into(),
            settings: OverlayAppSettings::default(),
            window_bounds: BTreeMap::new(),
        }
    }
}

impl DesktopSettings {
    // Before the HUD existed, either action could own Ctrl+Shift+T. Keep both
    // user bindings and give the new action an unused default on upgrade.
    fn add_hud_binding(&mut self) -> Result<(), String> {
        let price = parse_hotkey_string(&self.hotkey)?.1;
        let toggle = parse_hotkey_string(&self.toggle_app_hotkey)?.1;
        self.passive_hud_hotkey = [
            DEFAULT_PASSIVE_HUD_HOTKEY_TEXT,
            DEFAULT_HOTKEY_TEXT,
            DEFAULT_TOGGLE_HOTKEY_TEXT,
        ]
        .into_iter()
        .find(|key| *key != price && *key != toggle)
        .ok_or("패시브 트리에 지정할 수 있는 단축키가 없습니다.")?
        .into();
        Ok(())
    }

    fn normalize(&mut self) -> Result<(), String> {
        if !matches!(self.settings.lang.as_str(), "ko" | "en" | "ja") {
            return Err("지원하지 않는 앱 언어입니다.".into());
        }
        self.hotkey = parse_hotkey_string(&self.hotkey)?.1;
        self.toggle_app_hotkey = parse_hotkey_string(&self.toggle_app_hotkey)?.1;
        self.passive_hud_hotkey = parse_hotkey_string(&self.passive_hud_hotkey)?.1;
        if self.hotkey == self.toggle_app_hotkey
            || self.passive_hud_hotkey == self.hotkey
            || self.passive_hud_hotkey == self.toggle_app_hotkey
        {
            return Err("각 기능에 서로 다른 단축키를 지정해 주세요.".into());
        }
        self.settings.passive_hud_opacity = self.settings.passive_hud_opacity.clamp(40, 100);
        Ok(())
    }
}

pub struct SettingsStore {
    dir: PathBuf,
}

fn read_settings<T: DeserializeOwned>(path: &Path) -> Result<Option<T>, String> {
    let bytes = match fs::read(path) {
        Ok(bytes) => bytes,
        Err(err) if err.kind() == ErrorKind::NotFound => return Ok(None),
        Err(err) => return Err(format!("앱 설정 읽기 실패: {err}")),
    };
    serde_json::from_slice(&bytes)
        .map(Some)
        .map_err(|err| format!("앱 설정 형식 오류 ({}행 {}열)", err.line(), err.column()))
}

impl SettingsStore {
    pub fn default_store() -> Result<Self, String> {
        Ok(Self {
            dir: app_data_dir()?,
        })
    }

    pub fn load(&self) -> Result<DesktopSettings, String> {
        let path = self.dir.join("settings.json");
        if let Some(saved) = read_settings::<serde_json::Value>(&path)? {
            let needs_hud_binding = saved.get("passiveHudHotkey").is_none();
            let mut current: DesktopSettings =
                serde_json::from_value(saved).map_err(|_| "앱 설정 형식 오류")?;
            if needs_hud_binding {
                current.add_hud_binding()?;
            }
            current.normalize()?;
            return Ok(current);
        }

        #[derive(Deserialize)]
        struct LegacySettings {
            hotkey: String,
        }
        let path = self
            .dir
            .with_file_name("POB AGENT Overlay")
            .join("settings.json");
        let mut current = DesktopSettings::default();
        if let Some(old) = read_settings::<LegacySettings>(&path)? {
            // Formerly valid F1/F8 bindings must no longer override the game.
            if let Ok((_, price)) = parse_hotkey_string(&old.hotkey) {
                if price == current.toggle_app_hotkey {
                    current.toggle_app_hotkey = current.hotkey;
                }
                current.hotkey = price;
                current.add_hud_binding()?;
            }
        }
        Ok(current)
    }

    fn stage(&self, settings: &DesktopSettings) -> Result<NamedTempFile, String> {
        fs::create_dir_all(&self.dir).map_err(|err| format!("앱 설정 폴더 생성 실패: {err}"))?;
        let file = NamedTempFile::new_in(&self.dir).map_err(save_error)?;
        serde_json::to_writer_pretty(file.as_file(), settings)
            .map_err(|err| format!("앱 설정 기록 실패: {err}"))?;
        file.as_file().sync_all().map_err(save_error)?;
        Ok(file)
    }

    fn commit(&self, file: NamedTempFile) -> Result<(), String> {
        file.persist(self.dir.join("settings.json"))
            .map(|_| ())
            .map_err(|err| save_error(err.error))
    }

    pub fn save(&self, settings: &DesktopSettings) -> Result<(), String> {
        let mut next = settings.clone();
        next.normalize()?;
        self.commit(self.stage(&next)?)
    }

    pub fn update_settings(
        &self,
        current: &mut DesktopSettings,
        patch: OverlayAppSettingsPatch,
    ) -> Result<(), String> {
        let mut next = current.clone();
        if let Some(lang) = patch.lang {
            next.settings.lang = lang;
        }
        if let Some(hide) = patch.hide_on_blur {
            next.settings.hide_on_blur = hide;
        }
        if let Some(restore) = patch.restore_clipboard {
            next.settings.restore_clipboard = restore;
        }
        if let Some(launch) = patch.launch_at_login {
            next.settings.launch_at_login = launch;
        }
        if let Some(opacity) = patch.passive_hud_opacity {
            next.settings.passive_hud_opacity = opacity;
        }
        next.normalize()?;
        if next == *current {
            return Ok(());
        }
        // Stage first. Moving a window or editing an unrelated preference must
        // never enable startup, including when loading a copied settings file.
        let staged = self.stage(&next)?;
        if next.settings.launch_at_login != current.settings.launch_at_login {
            update_login(next.settings.launch_at_login, || self.commit(staged))?;
        } else {
            self.commit(staged)?;
        }
        *current = next;
        Ok(())
    }
}

fn save_error(err: io::Error) -> String {
    format!("앱 설정 저장 실패: {err}")
}

#[cfg(windows)]
fn update_login(enabled: bool, commit: impl FnOnce() -> Result<(), String>) -> Result<(), String> {
    use std::ffi::OsString;
    use winreg::enums::{HKEY_CURRENT_USER, KEY_QUERY_VALUE, KEY_SET_VALUE};
    use winreg::RegKey;

    const NAME: &str = "POB AGENT";
    const RUN: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";
    let registry_error = |err: io::Error| format!("로그인 시 자동 실행 설정 실패: {err}");
    let (key, _) = RegKey::predef(HKEY_CURRENT_USER)
        .create_subkey_with_flags(RUN, KEY_QUERY_VALUE | KEY_SET_VALUE)
        .map_err(registry_error)?;
    let previous = match key.get_raw_value(NAME) {
        Ok(value) => Some(value),
        Err(err) if err.kind() == ErrorKind::NotFound => None,
        Err(err) => return Err(registry_error(err)),
    };
    if enabled {
        let mut command = OsString::from("\"");
        command.push(std::env::current_exe().map_err(registry_error)?);
        command.push("\"");
        key.set_value(NAME, &command).map_err(registry_error)?;
    } else if previous.is_some() {
        key.delete_value(NAME).map_err(registry_error)?;
    } else {
        return commit();
    }

    if let Err(err) = commit() {
        let restored = match previous {
            Some(value) => key.set_raw_value(NAME, &value),
            None => key.delete_value(NAME),
        };
        if let Err(rollback) = restored {
            return Err(format!("{err} (자동 실행 설정 복구 실패: {rollback})"));
        }
        return Err(err);
    }
    Ok(())
}

#[cfg(not(windows))]
fn update_login(_: bool, _: impl FnOnce() -> Result<(), String>) -> Result<(), String> {
    Err("로그인 시 자동 실행은 Windows에서만 지원됩니다.".into())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use tempfile::tempdir;

    #[test]
    fn migrates_legacy_hotkey_only_when_current_settings_are_absent() {
        let root = tempdir().unwrap();
        let store = SettingsStore {
            dir: root.path().join("POB AGENT"),
        };
        assert_eq!(store.load().unwrap(), DesktopSettings::default());
        let old = root.path().join("POB AGENT Overlay");
        fs::create_dir(&old).unwrap();
        let legacy = old.join("settings.json");
        for (binding, price, toggle, tree) in [
            ("alt+e", "Alt+E", "Ctrl+Shift+P", "Ctrl+Shift+T"),
            ("F8", "Ctrl+D", "Ctrl+Shift+P", "Ctrl+Shift+T"),
            ("Shift+Ctrl+P", "Ctrl+Shift+P", "Ctrl+D", "Ctrl+Shift+T"),
            ("Shift+Ctrl+T", "Ctrl+Shift+T", "Ctrl+Shift+P", "Ctrl+D"),
        ] {
            fs::write(&legacy, json!({"hotkey": binding}).to_string()).unwrap();
            let config = store.load().unwrap();
            assert_eq!(config.hotkey, price);
            assert_eq!(config.toggle_app_hotkey, toggle);
            assert_eq!(config.passive_hud_hotkey, tree);
        }
        let before = fs::read(&legacy).unwrap();
        store.save(&DesktopSettings::default()).unwrap();
        assert_eq!(store.load().unwrap(), DesktopSettings::default());
        assert_eq!(fs::read(&legacy).unwrap(), before);
        fs::write(store.dir.join("settings.json"), "{").unwrap();
        assert!(store.load().is_err());
    }

    #[test]
    fn two_key_upgrade_preserves_existing_bindings_but_rejects_explicit_conflicts() {
        let root = tempdir().unwrap();
        let store = SettingsStore {
            dir: root.path().to_owned(),
        };
        let path = store.dir.join("settings.json");
        let mut saved = json!({
            "hotkey": "Control+KeyD",
            "toggleAppHotkey": "Shift+Ctrl+KeyT",
            "settings": { "lang": "ja" }
        });
        fs::write(&path, saved.to_string()).unwrap();
        let config = store.load().unwrap();
        assert_eq!(config.hotkey, "Ctrl+D");
        assert_eq!(config.toggle_app_hotkey, "Ctrl+Shift+T");
        assert_eq!(config.passive_hud_hotkey, "Ctrl+Shift+P");
        assert_eq!(config.settings.lang, "ja");
        assert_eq!(config.settings.passive_hud_opacity, 86);
        for key in ["Ctrl+Shift+T", "Ctrl+D", "F8", ""] {
            saved["passiveHudHotkey"] = json!(key);
            fs::write(&path, saved.to_string()).unwrap();
            assert!(store.load().is_err());
        }
    }

    #[test]
    fn hud_opacity_is_clamped_on_load_and_partial_edit() {
        let root = tempdir().unwrap();
        let store = SettingsStore {
            dir: root.path().to_owned(),
        };
        fs::write(
            store.dir.join("settings.json"),
            json!({"settings": {"passiveHudOpacity": -1}}).to_string(),
        )
        .unwrap();
        let mut config = store.load().unwrap();
        assert_eq!(config.settings.passive_hud_opacity, 40);
        for (raw, expected) in [(350, 100), (73, 73), (0, 40)] {
            let patch = serde_json::from_value(json!({"passiveHudOpacity": raw})).unwrap();
            store.update_settings(&mut config, patch).unwrap();
            assert_eq!(config.settings.passive_hud_opacity, expected);
            assert_eq!(store.load().unwrap(), config);
        }
    }

    #[test]
    fn partial_patch_preserves_all_hotkeys_and_negative_monitor_coordinates() {
        let root = tempdir().unwrap();
        let store = SettingsStore {
            dir: root.path().to_owned(),
        };
        let mut config = DesktopSettings {
            hotkey: "Alt+E".into(),
            toggle_app_hotkey: "F2".into(),
            passive_hud_hotkey: "Alt+T".into(),
            ..Default::default()
        };
        config.window_bounds.insert(
            "overlay".into(),
            WindowBounds {
                x: -1800,
                y: -40,
                width: 960,
                height: 680,
            },
        );
        config.window_bounds.insert(
            "tree_hud".into(),
            WindowBounds {
                x: -500,
                y: 80,
                width: 380,
                height: 540,
            },
        );
        for input in [
            json!({"lang":"en", "restoreClipboard":true, "passiveHudOpacity": 72}),
            json!({"hideOnBlur":true}),
        ] {
            store
                .update_settings(&mut config, serde_json::from_value(input).unwrap())
                .unwrap();
        }
        assert_eq!(store.load().unwrap(), config);
        let saved: serde_json::Value = read_settings(&store.dir.join("settings.json"))
            .unwrap()
            .unwrap();
        assert_eq!(saved["hotkey"], "Alt+E");
        assert_eq!(saved["toggleAppHotkey"], "F2");
        assert_eq!(saved["passiveHudHotkey"], "Alt+T");
        assert_eq!(saved["windowBounds"]["overlay"]["x"], -1800);
        assert_eq!(saved["windowBounds"]["tree_hud"]["width"], 380);
        assert_eq!(
            saved["settings"],
            json!({
                "lang": "en",
                "hideOnBlur": true,
                "restoreClipboard": true,
                "launchAtLogin": false,
                "passiveHudOpacity": 72
            })
        );
    }

    #[test]
    fn rejects_invalid_input_before_replacing_settings() {
        let root = tempdir().unwrap();
        let store = SettingsStore {
            dir: root.path().to_owned(),
        };
        let mut current = DesktopSettings::default();
        store.save(&current).unwrap();
        let ja_language = serde_json::from_value(json!({"lang":"ja"})).unwrap();
        store.update_settings(&mut current, ja_language).unwrap();
        assert_eq!(current.settings.lang, "ja");

        let mut invalid_target = DesktopSettings::default();
        let invalid_language =
            serde_json::from_value(json!({"lang":"fr", "hideOnBlur":true})).unwrap();
        assert!(store
            .update_settings(&mut invalid_target, invalid_language)
            .is_err());
        assert_eq!(invalid_target, DesktopSettings::default());
        for input in [
            json!({"lang":null}),
            json!({"extra":true}),
            json!({"launchAtLogin":"1"}),
            json!({"passiveHudOpacity":null}),
            json!({"passiveHudOpacity":65.5}),
        ] {
            assert!(serde_json::from_value::<OverlayAppSettingsPatch>(input).is_err());
        }
        let expected_saved = current.clone();
        for toggle in ["Ctrl+C", "control+KeyD", "Shift+Ctrl+KeyT"] {
            current.toggle_app_hotkey = toggle.into();
            assert!(store.save(&current).is_err());
        }
        assert_eq!(store.load().unwrap(), expected_saved);
    }

    #[test]
    fn failed_replace_preserves_runtime_settings_and_cleans_staged_file() {
        let root = tempdir().unwrap();
        let store = SettingsStore {
            dir: root.path().to_owned(),
        };
        fs::create_dir(store.dir.join("settings.json")).unwrap();
        let mut current = DesktopSettings::default();
        let patch = serde_json::from_value(json!({"hideOnBlur":true})).unwrap();
        assert!(store.update_settings(&mut current, patch).is_err());
        assert_eq!(current, DesktopSettings::default());
        assert_eq!(fs::read_dir(&store.dir).unwrap().count(), 1);
    }
}
