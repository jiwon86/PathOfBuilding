// 사용자 커스텀 전역 단축키(기본 Ctrl+D) 파싱·저장 및
// 인게임 호버 아이템 자동 복사(Ctrl+Alt+C 우선, 미응답 시 Ctrl+C 폴백) + 클립보드 시퀀스 감지 모듈.

use serde::{Deserialize, Serialize};
use std::fs;
use std::path::PathBuf;
use std::time::{Duration, Instant};
use tauri_plugin_global_shortcut::{Code, Modifiers, Shortcut};

pub const DEFAULT_HOTKEY_TEXT: &str = "Ctrl+D";

#[derive(Debug, Clone, Serialize, Deserialize)]
struct OverlaySettings {
    hotkey: String,
}

#[derive(Debug, Clone)]
pub struct HotkeySettingsStore {
    path: PathBuf,
}

impl HotkeySettingsStore {
    pub fn default_store() -> Self {
        let base = std::env::var_os("LOCALAPPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(std::env::temp_dir);
        Self {
            path: base.join("POB AGENT Overlay").join("settings.json"),
        }
    }

    #[cfg(test)]
    pub fn at_path(path: PathBuf) -> Self {
        Self { path }
    }

    pub fn load_hotkey(&self) -> (Shortcut, String) {
        if let Ok(raw) = fs::read_to_string(&self.path) {
            if let Ok(parsed) = serde_json::from_str::<OverlaySettings>(&raw) {
                if let Ok(ok) = parse_hotkey_string(&parsed.hotkey) {
                    return ok;
                }
            }
        }
        parse_hotkey_string(DEFAULT_HOTKEY_TEXT).expect("default hotkey must be valid")
    }

    pub fn save_hotkey(&self, normalized: &str) -> Result<(), String> {
        if let Some(parent) = self.path.parent() {
            fs::create_dir_all(parent)
                .map_err(|e| format!("설정 폴더 생성 실패: {e}"))?;
        }
        let body = serde_json::to_string_pretty(&OverlaySettings {
            hotkey: normalized.to_string(),
        })
        .map_err(|e| format!("설정 직렬화 실패: {e}"))?;
        fs::write(&self.path, body).map_err(|e| format!("단축키 설정 저장 실패: {e}"))
    }
}

fn parse_key_token(token: &str) -> Result<(Code, &'static str, bool), String> {
    let upper = token.trim().to_ascii_uppercase();
    let res = match upper.as_str() {
        "A" | "KEYA" => (Code::KeyA, "A", false),
        "B" | "KEYB" => (Code::KeyB, "B", false),
        "C" | "KEYC" => (Code::KeyC, "C", false),
        "D" | "KEYD" => (Code::KeyD, "D", false),
        "E" | "KEYE" => (Code::KeyE, "E", false),
        "F" | "KEYF" => (Code::KeyF, "F", false),
        "G" | "KEYG" => (Code::KeyG, "G", false),
        "H" | "KEYH" => (Code::KeyH, "H", false),
        "I" | "KEYI" => (Code::KeyI, "I", false),
        "J" | "KEYJ" => (Code::KeyJ, "J", false),
        "K" | "KEYK" => (Code::KeyK, "K", false),
        "L" | "KEYL" => (Code::KeyL, "L", false),
        "M" | "KEYM" => (Code::KeyM, "M", false),
        "N" | "KEYN" => (Code::KeyN, "N", false),
        "O" | "KEYO" => (Code::KeyO, "O", false),
        "P" | "KEYP" => (Code::KeyP, "P", false),
        "Q" | "KEYQ" => (Code::KeyQ, "Q", false),
        "R" | "KEYR" => (Code::KeyR, "R", false),
        "S" | "KEYS" => (Code::KeyS, "S", false),
        "T" | "KEYT" => (Code::KeyT, "T", false),
        "U" | "KEYU" => (Code::KeyU, "U", false),
        "V" | "KEYV" => (Code::KeyV, "V", false),
        "W" | "KEYW" => (Code::KeyW, "W", false),
        "X" | "KEYX" => (Code::KeyX, "X", false),
        "Y" | "KEYY" => (Code::KeyY, "Y", false),
        "Z" | "KEYZ" => (Code::KeyZ, "Z", false),
        "0" | "DIGIT0" => (Code::Digit0, "0", false),
        "1" | "DIGIT1" => (Code::Digit1, "1", false),
        "2" | "DIGIT2" => (Code::Digit2, "2", false),
        "3" | "DIGIT3" => (Code::Digit3, "3", false),
        "4" | "DIGIT4" => (Code::Digit4, "4", false),
        "5" | "DIGIT5" => (Code::Digit5, "5", false),
        "6" | "DIGIT6" => (Code::Digit6, "6", false),
        "7" | "DIGIT7" => (Code::Digit7, "7", false),
        "8" | "DIGIT8" => (Code::Digit8, "8", false),
        "9" | "DIGIT9" => (Code::Digit9, "9", false),
        "F1" => (Code::F1, "F1", true),
        "F2" => (Code::F2, "F2", true),
        "F3" => (Code::F3, "F3", true),
        "F4" => (Code::F4, "F4", true),
        "F5" => (Code::F5, "F5", true),
        "F6" => (Code::F6, "F6", true),
        "F7" => (Code::F7, "F7", true),
        "F8" => (Code::F8, "F8", true),
        "F9" => (Code::F9, "F9", true),
        "F10" => (Code::F10, "F10", true),
        "F11" => (Code::F11, "F11", true),
        "F12" => (Code::F12, "F12", true),
        "SPACE" => (Code::Space, "Space", false),
        "BACKQUOTE" | "`" | "~" => (Code::Backquote, "`", false),
        "MINUS" | "-" => (Code::Minus, "-", false),
        "EQUAL" | "=" => (Code::Equal, "=", false),
        "BRACKETLEFT" | "[" => (Code::BracketLeft, "[", false),
        "BRACKETRIGHT" | "]" => (Code::BracketRight, "]", false),
        "SEMICOLON" | ";" => (Code::Semicolon, ";", false),
        "QUOTE" | "'" => (Code::Quote, "'", false),
        "COMMA" | "," => (Code::Comma, ",", false),
        "PERIOD" | "." => (Code::Period, ".", false),
        "SLASH" | "/" => (Code::Slash, "/", false),
        "INSERT" => (Code::Insert, "Insert", true),
        "HOME" => (Code::Home, "Home", true),
        "END" => (Code::End, "End", true),
        "PAGEUP" => (Code::PageUp, "PageUp", true),
        "PAGEDOWN" => (Code::PageDown, "PageDown", true),
        _ => return Err(format!("지원하지 않는 단축키입니다: {token}")),
    };
    Ok(res)
}

/// 사용자 입력 단축키 문자열(예: "Ctrl+D", "Alt+Q", "F2")을 검증·정규화해 Shortcut으로 변환한다.
pub fn parse_hotkey_string(raw: &str) -> Result<(Shortcut, String), String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() || trimmed.len() > 64 {
        return Err("올바른 단축키 조합을 입력해 주세요.".into());
    }

    let mut has_ctrl = false;
    let mut has_alt = false;
    let mut has_shift = false;
    let mut main_key: Option<(Code, &'static str, bool)> = None;

    for part in trimmed.split('+') {
        let tok = part.trim();
        if tok.is_empty() {
            continue;
        }
        match tok.to_ascii_lowercase().as_str() {
            "ctrl" | "control" => has_ctrl = true,
            "alt" | "option" => has_alt = true,
            "shift" => has_shift = true,
            "meta" | "win" | "super" | "cmd" | "command" => {
                return Err("Windows(Meta) 키 조합은 시스템 예약 키와 충돌해 사용할 수 없습니다.".into());
            }
            _ => {
                if main_key.is_some() {
                    return Err("주 키는 하나만 지정할 수 있습니다.".into());
                }
                main_key = Some(parse_key_token(tok)?);
            }
        }
    }

    let Some((code, key_label, standalone_ok)) = main_key else {
        return Err("조합할 일반 키(예: D, E, F2)를 함께 눌러 주세요.".into());
    };

    let has_any_mod = has_ctrl || has_alt || has_shift;
    if !has_any_mod && !standalone_ok {
        return Err("일반 문자/숫자 키는 Ctrl·Alt·Shift 중 하나와 함께 설정해 주세요. (F1~F12는 단독 가능)".into());
    }

    // 복사·붙여넣기·종료 등 핵심 OS/게임 단축키와 충돌하는 조합은 차단한다.
    let mut mods = Modifiers::empty();
    let mut parts: Vec<&str> = Vec::with_capacity(4);
    if has_ctrl {
        mods |= Modifiers::CONTROL;
        parts.push("Ctrl");
    }
    if has_alt {
        mods |= Modifiers::ALT;
        parts.push("Alt");
    }
    if has_shift {
        mods |= Modifiers::SHIFT;
        parts.push("Shift");
    }
    parts.push(key_label);
    let normalized = parts.join("+");

    if matches!(
        normalized.as_str(),
        "Ctrl+C" | "Ctrl+Alt+C" | "Ctrl+V" | "Ctrl+X" | "Ctrl+A" | "Alt+F4"
    ) {
        return Err(format!(
            "기본 시스템·게임 복사 단축키({normalized})는 오버레이 단축키로 지정할 수 없습니다."
        ));
    }

    let shortcut = Shortcut::new(if mods.is_empty() { None } else { Some(mods) }, code);
    Ok((shortcut, normalized))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CopySynthResult {
    FreshCopy,
    Unchanged,
}

/// Windows에서 현재 활성 창(PoE)에 Ctrl+Alt+C(미응답 시 Ctrl+C 폴백)를 1회 전송하고
/// 클립보드 시퀀스 번호가 갱신될 때까지 대기한다.
/// - 사용자가 누르고 있던 Shift/Win은 임시 해제해 잘못된 조합을 막는다.
/// - 직접 누른 Alt/Ctrl만 정확히 키업해 키 걸림(stuck key)을 방지한다.
#[cfg(windows)]
pub fn synthesize_poe_copy_and_wait() -> CopySynthResult {
    use windows_sys::Win32::System::DataExchange::GetClipboardSequenceNumber;
    use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
        GetAsyncKeyState, SendInput, INPUT, INPUT_0, INPUT_KEYBOARD, KEYBDINPUT, KEYEVENTF_KEYUP,
        VK_C, VK_LCONTROL, VK_LMENU, VK_LSHIFT, VK_LWIN, VK_RCONTROL, VK_RMENU, VK_RSHIFT, VK_RWIN,
    };

    fn is_down(vk: u16) -> bool {
        unsafe { (GetAsyncKeyState(vk as i32) as u16 & 0x8000) != 0 }
    }

    fn key_event(vk: u16, key_up: bool) -> INPUT {
        INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: vk,
                    wScan: 0,
                    dwFlags: if key_up { KEYEVENTF_KEYUP } else { 0 },
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        }
    }

    fn send_inputs(events: &[INPUT]) {
        if events.is_empty() {
            return;
        }
        unsafe {
            SendInput(
                events.len() as u32,
                events.as_ptr(),
                std::mem::size_of::<INPUT>() as i32,
            );
        }
    }

    fn send_copy_combo(with_alt: bool) {
        let lctrl_held = is_down(VK_LCONTROL);
        let rctrl_held = is_down(VK_RCONTROL);
        let ctrl_held = lctrl_held || rctrl_held;
        let lalt_held = is_down(VK_LMENU);
        let ralt_held = is_down(VK_RMENU);
        let alt_held = lalt_held || ralt_held;
        let lshift_held = is_down(VK_LSHIFT);
        let rshift_held = is_down(VK_RSHIFT);
        let lwin_held = is_down(VK_LWIN);
        let rwin_held = is_down(VK_RWIN);

        let mut down_seq: Vec<INPUT> = Vec::with_capacity(8);
        // 충돌 수식키(Shift/Win, 또는 Ctrl+C 폴백 시 Alt)를 먼저 해제한다.
        if lshift_held {
            down_seq.push(key_event(VK_LSHIFT, true));
        }
        if rshift_held {
            down_seq.push(key_event(VK_RSHIFT, true));
        }
        if lwin_held {
            down_seq.push(key_event(VK_LWIN, true));
        }
        if rwin_held {
            down_seq.push(key_event(VK_RWIN, true));
        }
        if !with_alt {
            if lalt_held {
                down_seq.push(key_event(VK_LMENU, true));
            }
            if ralt_held {
                down_seq.push(key_event(VK_RMENU, true));
            }
        }

        if !ctrl_held {
            down_seq.push(key_event(VK_LCONTROL, false));
        }
        if with_alt && !alt_held {
            down_seq.push(key_event(VK_LMENU, false));
        }
        down_seq.push(key_event(VK_C, false));
        send_inputs(&down_seq);

        std::thread::sleep(Duration::from_millis(18));

        let mut up_seq: Vec<INPUT> = Vec::with_capacity(4);
        up_seq.push(key_event(VK_C, true));
        if with_alt && !alt_held {
            up_seq.push(key_event(VK_LMENU, true));
        }
        if !ctrl_held {
            up_seq.push(key_event(VK_LCONTROL, true));
        }
        send_inputs(&up_seq);
    }

    fn wait_clipboard_change(seq_before: u32, timeout_ms: u64) -> bool {
        let deadline = Instant::now() + Duration::from_millis(timeout_ms);
        while Instant::now() < deadline {
            let cur = unsafe { GetClipboardSequenceNumber() };
            if cur != seq_before {
                // 게임이 클립보드 텍스트 커밋을 마칠 수 있게 아주 짧게 대기
                std::thread::sleep(Duration::from_millis(15));
                return true;
            }
            std::thread::sleep(Duration::from_millis(15));
        }
        false
    }

    // 전역 단축키 트리거 직후 게임 입력 큐 안정화 대기
    std::thread::sleep(Duration::from_millis(25));

    // 1차 시도: Ctrl+Alt+C (가변 롤 구간·접두/접미 티어 포함 정밀 복사)
    let seq1 = unsafe { GetClipboardSequenceNumber() };
    send_copy_combo(true);
    if wait_clipboard_change(seq1, 210) {
        return CopySynthResult::FreshCopy;
    }

    // 2차 폴백: Ctrl+C (일부 품목·환경 호환)
    let seq2 = unsafe { GetClipboardSequenceNumber() };
    send_copy_combo(false);
    if wait_clipboard_change(seq2, 165) {
        return CopySynthResult::FreshCopy;
    }

    CopySynthResult::Unchanged
}

#[cfg(not(windows))]
pub fn synthesize_poe_copy_and_wait() -> CopySynthResult {
    CopySynthResult::Unchanged
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hotkey_parser_normalizes_valid_shortcuts_and_blocks_reserved_ones() {
        let (_, norm) = parse_hotkey_string("ctrl+d").unwrap();
        assert_eq!(norm, "Ctrl+D");

        let (_, norm2) = parse_hotkey_string("Shift + alt + ctrl + e").unwrap();
        assert_eq!(norm2, "Ctrl+Alt+Shift+E");

        let (_, norm3) = parse_hotkey_string("f2").unwrap();
        assert_eq!(norm3, "F2");

        // 단독 문자, 복사/붙여넣기, Win 키 차단
        assert!(parse_hotkey_string("D").is_err());
        assert!(parse_hotkey_string("Ctrl+C").is_err());
        assert!(parse_hotkey_string("Ctrl+Alt+C").is_err());
        assert!(parse_hotkey_string("Ctrl+V").is_err());
        assert!(parse_hotkey_string("Win+D").is_err());
    }

    #[test]
    fn hotkey_settings_store_persists_and_loads_custom_hotkey() {
        let tmp = std::env::temp_dir().join(format!(
            "pob_overlay_hotkey_test_{}.json",
            std::process::id()
        ));
        let _ = fs::remove_file(&tmp);
        let store = HotkeySettingsStore::at_path(tmp.clone());

        // 초기 기본값은 Ctrl+D
        assert_eq!(store.load_hotkey().1, "Ctrl+D");

        // 사용자 지정 단축키 저장 후 복원
        store.save_hotkey("Alt+E").unwrap();
        assert_eq!(store.load_hotkey().1, "Alt+E");

        let _ = fs::remove_file(&tmp);
    }
}
