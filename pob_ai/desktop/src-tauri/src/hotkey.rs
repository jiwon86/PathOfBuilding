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
    /// 대상 게임(예: 카카오 PathOfExile_KG)이 관리자 권한으로 실행 중이라 Windows UIPI가 입력 전송을 차단함
    ElevationRequired,
}

#[cfg(windows)]
pub fn is_current_process_elevated() -> bool {
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::Security::{
        GetTokenInformation, TokenElevation, TOKEN_ELEVATION, TOKEN_QUERY,
    };
    use windows_sys::Win32::System::Threading::{GetCurrentProcess, OpenProcessToken};

    unsafe {
        let mut token: HANDLE = std::ptr::null_mut();
        if OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut token) == 0 {
            return false;
        }
        let mut elev = TOKEN_ELEVATION { TokenIsElevated: 0 };
        let mut out_len: u32 = 0;
        let ok = GetTokenInformation(
            token,
            TokenElevation,
            (&mut elev as *mut TOKEN_ELEVATION).cast(),
            std::mem::size_of::<TOKEN_ELEVATION>() as u32,
            &mut out_len,
        );
        CloseHandle(token);
        ok != 0 && elev.TokenIsElevated != 0
    }
}

#[cfg(not(windows))]
pub fn is_current_process_elevated() -> bool {
    false
}

#[cfg(windows)]
fn is_pid_elevated_above_us(pid: u32) -> bool {
    use windows_sys::Win32::Foundation::{CloseHandle, GetLastError, ERROR_ACCESS_DENIED, HANDLE};
    use windows_sys::Win32::Security::{
        GetTokenInformation, TokenElevation, TOKEN_ELEVATION, TOKEN_QUERY,
    };
    use windows_sys::Win32::System::Threading::{
        GetCurrentProcessId, OpenProcess, OpenProcessToken, PROCESS_QUERY_LIMITED_INFORMATION,
    };

    if is_current_process_elevated() || pid == 0 || pid == unsafe { GetCurrentProcessId() } {
        return false;
    }

    unsafe {
        let proc_h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if proc_h.is_null() {
            return GetLastError() == ERROR_ACCESS_DENIED;
        }
        let mut token: HANDLE = std::ptr::null_mut();
        let tok_ok = OpenProcessToken(proc_h, TOKEN_QUERY, &mut token);
        if tok_ok == 0 {
            let err = GetLastError();
            CloseHandle(proc_h);
            return err == ERROR_ACCESS_DENIED;
        }
        let mut elev = TOKEN_ELEVATION { TokenIsElevated: 0 };
        let mut out_len: u32 = 0;
        let info_ok = GetTokenInformation(
            token,
            TokenElevation,
            (&mut elev as *mut TOKEN_ELEVATION).cast(),
            std::mem::size_of::<TOKEN_ELEVATION>() as u32,
            &mut out_len,
        );
        CloseHandle(token);
        CloseHandle(proc_h);
        info_ok != 0 && elev.TokenIsElevated != 0
    }
}

#[cfg(windows)]
fn window_class_is_poe(hwnd: windows_sys::Win32::Foundation::HWND) -> bool {
    use windows_sys::Win32::UI::WindowsAndMessaging::GetClassNameW;

    if hwnd.is_null() {
        return false;
    }
    let mut buf = [0u16; 128];
    let len = unsafe { GetClassNameW(hwnd, buf.as_mut_ptr(), buf.len() as i32) };
    if len <= 0 {
        return false;
    }
    let class_name = String::from_utf16_lossy(&buf[..len as usize]);
    class_name == "POEWindowClass"
}

#[cfg(windows)]
fn find_poe_window() -> windows_sys::Win32::Foundation::HWND {
    use windows_sys::Win32::UI::WindowsAndMessaging::FindWindowW;

    let class_w: Vec<u16> = "POEWindowClass\0".encode_utf16().collect();
    unsafe { FindWindowW(class_w.as_ptr(), std::ptr::null()) }
}

/// 현재 실행 중인 Path of Exile 1/2 창(`POEWindowClass`)이 관리자 권한으로 실행 중이고
/// 본 오버레이는 일반 권한이라 UIPI 차단이 발생하는 상태인지 판별한다.
#[cfg(windows)]
pub fn is_poe_running_elevated() -> bool {
    use windows_sys::Win32::UI::WindowsAndMessaging::GetWindowThreadProcessId;

    if is_current_process_elevated() {
        return false;
    }
    let poe_hwnd = find_poe_window();
    if poe_hwnd.is_null() {
        return false;
    }
    let mut pid: u32 = 0;
    unsafe {
        GetWindowThreadProcessId(poe_hwnd, &mut pid);
    }
    is_pid_elevated_above_us(pid)
}

#[cfg(not(windows))]
pub fn is_poe_running_elevated() -> bool {
    false
}

/// 현재 포그라운드 창이 본 데스크톱 앱 프로세스 소속인지 확인한다.
#[cfg(windows)]
pub fn is_foreground_our_process() -> bool {
    use windows_sys::Win32::System::Threading::GetCurrentProcessId;
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        GetForegroundWindow, GetWindowThreadProcessId,
    };

    unsafe {
        let fg = GetForegroundWindow();
        if fg.is_null() {
            return false;
        }
        let mut pid: u32 = 0;
        GetWindowThreadProcessId(fg, &mut pid);
        pid != 0 && pid == GetCurrentProcessId()
    }
}

#[cfg(not(windows))]
pub fn is_foreground_our_process() -> bool {
    false
}

/// 마우스 커서 아래에 Path of Exile 창(`POEWindowClass`)이 있지만 포커스가 빠져 있다면
/// 포그라운드로 전환해 연속 `Ctrl+D` 검색 시 게임이 복사 키를 정상 수신하도록 보장한다.
#[cfg(windows)]
pub fn focus_poe_window_under_cursor_if_needed() -> bool {
    use windows_sys::Win32::Foundation::POINT;
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        GetAncestor, GetCursorPos, GetForegroundWindow, SetForegroundWindow, WindowFromPoint,
        GA_ROOT,
    };

    unsafe {
        let mut pt = POINT { x: 0, y: 0 };
        if GetCursorPos(&mut pt) == 0 {
            return false;
        }
        let under = WindowFromPoint(pt);
        if under.is_null() {
            return false;
        }
        let root = GetAncestor(under, GA_ROOT);
        let target = if root.is_null() { under } else { root };
        if !window_class_is_poe(target) {
            return false;
        }
        if GetForegroundWindow() == target {
            return false;
        }
        SetForegroundWindow(target) != 0
    }
}

#[cfg(not(windows))]
pub fn focus_poe_window_under_cursor_if_needed() -> bool {
    false
}

/// Windows 표준 UAC 승격 프롬프트(`ShellExecuteW("runas")`)로 현재 실행 파일을 관리자 권한으로 다시 실행한다.
#[cfg(windows)]
pub fn launch_self_as_admin() -> Result<(), String> {
    use std::os::windows::ffi::OsStrExt;
    use windows_sys::Win32::UI::Shell::ShellExecuteW;
    use windows_sys::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;

    let exe = std::env::current_exe()
        .map_err(|e| format!("실행 파일 경로를 확인할 수 없습니다: {e}"))?;
    let dir = exe.parent();

    fn to_wide(s: &std::ffi::OsStr) -> Vec<u16> {
        s.encode_wide().chain(std::iter::once(0)).collect()
    }

    let verb: Vec<u16> = "runas\0".encode_utf16().collect();
    let file_w = to_wide(exe.as_os_str());
    let dir_w = dir.map(|d| to_wide(d.as_os_str()));

    let res = unsafe {
        ShellExecuteW(
            std::ptr::null_mut(),
            verb.as_ptr(),
            file_w.as_ptr(),
            std::ptr::null(),
            dir_w.as_ref().map_or(std::ptr::null(), |v| v.as_ptr()),
            SW_SHOWNORMAL,
        )
    };
    if (res as isize) <= 32 {
        return Err("관리자 권한 실행이 취소되었거나 시작할 수 없습니다.".into());
    }
    Ok(())
}

#[cfg(not(windows))]
pub fn launch_self_as_admin() -> Result<(), String> {
    Err("관리자 권한 재실행은 Windows에서만 지원됩니다.".into())
}

/// Windows에서 현재 활성 창(PoE)에 하드웨어 스캔코드 포함 Ctrl+Alt+C(미응답 시 Ctrl+C 폴백)를
/// 프레임 간격을 두고 전송한 뒤 클립보드 시퀀스 번호가 갱신될 때까지 대기한다.
/// - 대상 창이 관리자 권한이고 본 앱이 일반 권한이면 UIPI 차단을 즉시 감지해 `ElevationRequired`를 반환한다.
/// - 매 시도에서 Ctrl/Alt/C를 명시적으로 눌렀다 해제해 단축키 손을 떼는 순간의 Ctrl 탈락과 키 걸림을 모두 방지한다.
#[cfg(windows)]
pub fn synthesize_poe_copy_and_wait() -> CopySynthResult {
    use windows_sys::Win32::System::DataExchange::GetClipboardSequenceNumber;
    use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
        GetAsyncKeyState, MapVirtualKeyW, SendInput, INPUT, INPUT_0, INPUT_KEYBOARD, KEYBDINPUT,
        KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, MAPVK_VK_TO_VSC, VK_C, VK_LCONTROL, VK_LMENU,
        VK_LSHIFT, VK_LWIN, VK_RCONTROL, VK_RMENU, VK_RSHIFT, VK_RWIN,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        GetForegroundWindow, GetWindowThreadProcessId,
    };

    fn is_down(vk: u16) -> bool {
        unsafe { (GetAsyncKeyState(vk as i32) as u16 & 0x8000) != 0 }
    }

    fn key_event(vk: u16, key_up: bool) -> INPUT {
        let scan = unsafe { MapVirtualKeyW(vk as u32, MAPVK_VK_TO_VSC) } as u16;
        let mut flags = if key_up { KEYEVENTF_KEYUP } else { 0 };
        if matches!(vk, VK_RCONTROL | VK_RMENU | VK_LWIN | VK_RWIN) {
            flags |= KEYEVENTF_EXTENDEDKEY;
        }
        INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: vk,
                    wScan: scan,
                    dwFlags: flags,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        }
    }

    fn send_inputs(events: &[INPUT]) -> bool {
        if events.is_empty() {
            return true;
        }
        let sent = unsafe {
            SendInput(
                events.len() as u32,
                events.as_ptr(),
                std::mem::size_of::<INPUT>() as i32,
            )
        };
        sent as usize == events.len()
    }

    // 0) 포그라운드 창(또는 PoE 창)이 관리자 권한인데 본 앱이 일반 권한이면 UIPI 차단을 즉시 안내한다.
    if !is_current_process_elevated() {
        let fg = unsafe { GetForegroundWindow() };
        if !fg.is_null() {
            let mut fg_pid: u32 = 0;
            unsafe {
                GetWindowThreadProcessId(fg, &mut fg_pid);
            }
            if is_pid_elevated_above_us(fg_pid) {
                return CopySynthResult::ElevationRequired;
            }
        }
    }

    fn send_copy_combo(with_alt: bool) -> bool {
        // 1) 충돌 수식키(Shift/Win, 또는 Ctrl+C 폴백 시 Alt) 해제
        let mut release_seq: Vec<INPUT> = Vec::with_capacity(6);
        if is_down(VK_LSHIFT) {
            release_seq.push(key_event(VK_LSHIFT, true));
        }
        if is_down(VK_RSHIFT) {
            release_seq.push(key_event(VK_RSHIFT, true));
        }
        if is_down(VK_LWIN) {
            release_seq.push(key_event(VK_LWIN, true));
        }
        if is_down(VK_RWIN) {
            release_seq.push(key_event(VK_RWIN, true));
        }
        if !with_alt {
            if is_down(VK_LMENU) {
                release_seq.push(key_event(VK_LMENU, true));
            }
            if is_down(VK_RMENU) {
                release_seq.push(key_event(VK_RMENU, true));
            }
        }
        if !release_seq.is_empty() {
            if !send_inputs(&release_seq) {
                return false;
            }
            std::thread::sleep(Duration::from_millis(10));
        }

        // 2) 수식키 → C 키를 PoE 게임 루프 프레임 간격으로 순차 입력한다.
        // 사용자가 Ctrl+D에서 막 손을 떼는 순간에도 Ctrl이 누락되지 않도록 명시적으로 Ctrl을 누르고 마지막에 해제한다.
        if !send_inputs(&[key_event(VK_LCONTROL, false)]) {
            return false;
        }
        std::thread::sleep(Duration::from_millis(14));

        if with_alt {
            if !send_inputs(&[key_event(VK_LMENU, false)]) {
                let _ = send_inputs(&[key_event(VK_LCONTROL, true)]);
                return false;
            }
            std::thread::sleep(Duration::from_millis(14));
        }

        let c_down_ok = send_inputs(&[key_event(VK_C, false)]);
        std::thread::sleep(Duration::from_millis(38));

        // 3) 역순 해제(C -> Alt -> Ctrl)로 키 걸림(stuck key)을 원천 차단한다.
        let _ = send_inputs(&[key_event(VK_C, true)]);
        std::thread::sleep(Duration::from_millis(12));
        let mut up_mods: Vec<INPUT> = Vec::with_capacity(2);
        if with_alt {
            up_mods.push(key_event(VK_LMENU, true));
        }
        up_mods.push(key_event(VK_LCONTROL, true));
        let _ = send_inputs(&up_mods);

        c_down_ok
    }

    fn wait_clipboard_change(seq_before: u32, timeout_ms: u64) -> bool {
        let deadline = Instant::now() + Duration::from_millis(timeout_ms);
        while Instant::now() < deadline {
            let cur = unsafe { GetClipboardSequenceNumber() };
            if cur != seq_before {
                // 게임이 클립보드 텍스트 커밋을 마칠 수 있게 아주 짧게 대기
                std::thread::sleep(Duration::from_millis(18));
                return true;
            }
            std::thread::sleep(Duration::from_millis(15));
        }
        false
    }

    // 전역 단축키 트리거 직후 게임 입력 큐 안정화 대기
    std::thread::sleep(Duration::from_millis(40));

    // 1차 시도: Ctrl+Alt+C (가변 롤 구간·접두/접미 티어 포함 정밀 복사)
    let seq1 = unsafe { GetClipboardSequenceNumber() };
    let sent1 = send_copy_combo(true);
    if wait_clipboard_change(seq1, 260) {
        return CopySynthResult::FreshCopy;
    }

    // 2차 폴백: Ctrl+C (일부 품목·환경 호환)
    let seq2 = unsafe { GetClipboardSequenceNumber() };
    let sent2 = send_copy_combo(false);
    if wait_clipboard_change(seq2, 200) {
        return CopySynthResult::FreshCopy;
    }

    if (!sent1 || !sent2 || is_poe_running_elevated()) && !is_current_process_elevated() {
        return CopySynthResult::ElevationRequired;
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
