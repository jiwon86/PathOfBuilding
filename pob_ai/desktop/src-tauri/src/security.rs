// POB AGENT Desktop 보안 경계 모듈:
// 1) 고정 API 오리진 검증 (릴리스: https://pobagent.com 고정, 디버그: 로컬 127.0.0.1/localhost만 허용)
// 2) 시스템 브라우저 페어링 URL 검증 (#code= 프래그먼트만 허용, ?code= 쿼리 금지)
// 3) 수동 1회 클립보드 크기 상한(24KB) 및 PoE 아이템 헤더 검사 (비아이템 즉시 폐기)
// 4) Windows DPAPI(CryptProtectData/CryptUnprotectData) 기반 기기 토큰 암호화 저장 (JS 비노출)

use std::fs;
use std::io::{ErrorKind, Write};
use std::path::PathBuf;
use std::sync::Mutex;
use tempfile::NamedTempFile;
use url::Url;

pub const DEFAULT_PROD_ORIGIN: &str = "https://pobagent.com";
pub const MAX_CLIPBOARD_BYTES: usize = 24 * 1024;

/// 허용된 API 오리진만 반환한다. 릴리스 빌드는 무조건 https://pobagent.com으로 고정한다.
pub fn resolve_api_origin(override_env: Option<&str>) -> String {
    #[cfg(not(debug_assertions))]
    {
        let _ = override_env;
        return DEFAULT_PROD_ORIGIN.to_string();
    }

    #[cfg(debug_assertions)]
    {
        if let Some(raw) = override_env {
            let trimmed = raw.trim().trim_end_matches('/');
            if is_allowed_debug_origin(trimmed) {
                return trimmed.to_string();
            }
        }
        DEFAULT_PROD_ORIGIN.to_string()
    }
}

pub fn is_allowed_debug_origin(candidate: &str) -> bool {
    let Ok(parsed) = Url::parse(candidate) else {
        return false;
    };
    if parsed.path() != "/" && !parsed.path().is_empty() {
        return false;
    }
    if parsed.query().is_some() || parsed.fragment().is_some() {
        return false;
    }
    match (parsed.scheme(), parsed.host_str()) {
        ("https", Some("pobagent.com")) => parsed.port().is_none(),
        ("http", Some("127.0.0.1")) | ("http", Some("localhost")) => parsed.port().is_some(),
        _ => false,
    }
}

/// 시스템 브라우저로 열 페어링 승인 URL을 검증하고 #code= 프래그먼트만 안전하게 조합한다.
pub fn build_verified_pairing_url(
    api_origin: &str,
    verification_url: &str,
    user_code: &str,
) -> Result<String, String> {
    let expected = Url::parse(api_origin).map_err(|_| "유효하지 않은 API 오리진입니다.")?;
    let mut target = if verification_url.starts_with('/') {
        expected
            .join(verification_url)
            .map_err(|_| "유효하지 않은 페어링 경로입니다.")?
    } else {
        Url::parse(verification_url).map_err(|_| "유효하지 않은 페어링 URL입니다.")?
    };

    if target.origin() != expected.origin() {
        return Err("페어링 URL 오리진이 고정 서버와 일치하지 않아 차단했습니다.".into());
    }
    if !target.path().starts_with("/overlay/pair") {
        return Err("허용되지 않은 페어링 경로입니다.".into());
    }
    if target.query().is_some() {
        return Err("보안상 페어링 URL에 쿼리 파라미터를 허용하지 않습니다.".into());
    }
    let clean_code = user_code.trim();
    if !clean_code.is_empty()
        && clean_code
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-')
        && clean_code.len() <= 16
    {
        // 서버 로그·Referer 유출을 막기 위해 ?code= 대신 #code= 프래그먼트만 사용한다.
        target.set_fragment(Some(&format!("code={clean_code}")));
    }
    Ok(target.to_string())
}

/// 원격 `main` 웹 창에서 허용되는 공개 탐색 경로인지 검증한다(인증/외부 도메인 이동 차단).
pub fn is_allowed_main_webview_url(api_origin: &str, candidate: &Url) -> bool {
    let Ok(expected) = Url::parse(api_origin) else {
        return false;
    };
    if candidate.origin() != expected.origin() {
        return false;
    }
    // 임베디드 WebView2에서는 Google OAuth, 오버레이 인증 및 페어링 경로 이동을 차단한다(시스템 브라우저 전용).
    let path = candidate.path();
    if path.starts_with("/api/auth/")
        || path.starts_with("/api/overlay/auth/")
        || path.starts_with("/overlay/pair")
    {
        return false;
    }
    true
}

/// 수동 1회 클립보드 텍스트가 크기 상한 이내의 PoE 한·영 아이템 텍스트인지 검사한다.
pub fn validate_poe_clipboard(raw: &str) -> Result<String, String> {
    if raw.len() > MAX_CLIPBOARD_BYTES {
        return Err("클립보드 텍스트가 24KB 제한을 초과해 즉시 폐기했습니다.".into());
    }
    let normalized = raw.replace("\r\n", "\n").replace('\r', "\n");
    let trimmed = normalized.trim();
    if trimmed.is_empty() {
        return Err("클립보드가 비어 있습니다.".into());
    }
    let looks_like_item = trimmed.lines().take(6).any(|line| {
        let l = line.trim_start();
        l.starts_with("Item Class:")
            || l.starts_with("Rarity:")
            || l.starts_with("아이템 종류:")
            || l.starts_with("아이템 유형:")
            || l.starts_with("아이템 클래스:")
            || l.starts_with("아이템 희귀도:")
            || l.starts_with("희귀도:")
            || l.starts_with("아이템 등급:")
    });
    if !looks_like_item {
        return Err(
            "PoE 아이템 복사 텍스트가 아닙니다. 인게임에서 Ctrl+C 또는 Ctrl+Alt+C 후 단축키를 누르세요."
                .into(),
        );
    }
    Ok(trimmed.to_string())
}

pub fn app_data_dir() -> Result<PathBuf, String> {
    std::env::var_os("LOCALAPPDATA")
        .or_else(|| std::env::var_os("APPDATA"))
        .map(PathBuf::from)
        .filter(|path| path.is_absolute())
        .map(|base| base.join("POB AGENT"))
        .ok_or_else(|| "로컬 앱 데이터 경로를 찾지 못했습니다.".to_string())
}

/// Windows DPAPI(현재 사용자 계정 전용)로 암호화된 기기 토큰 저장소.
/// 평문 토큰은 디스크에 기록되지 않으며 프론트엔드 JS로 절대 반환하지 않는다.
pub struct DeviceTokenStore {
    file_path: PathBuf,
    legacy_path: PathBuf,
    changes: Mutex<()>,
}

impl DeviceTokenStore {
    pub fn default_store() -> Result<Self, String> {
        Self::in_dir(app_data_dir()?)
    }

    fn in_dir(dir: PathBuf) -> Result<Self, String> {
        fs::create_dir_all(&dir).map_err(|e| format!("보안 저장 폴더 생성 실패: {e}"))?;
        Ok(Self {
            file_path: dir.join("device.dpapi"),
            legacy_path: dir.with_file_name("POB AGENT Overlay").join("device.dpapi"),
            changes: Mutex::new(()),
        })
    }

    pub fn save(&self, token: &str) -> Result<(), String> {
        let encrypted = protect_bytes(token.as_bytes())?;
        let dir = self
            .file_path
            .parent()
            .expect("device token has a directory");
        fs::create_dir_all(dir).map_err(|e| format!("저장 폴더 생성 실패: {e}"))?;
        let mut file = NamedTempFile::new_in(dir).map_err(|e| format!("토큰 저장 실패: {e}"))?;
        file.write_all(&encrypted)
            .map_err(|e| format!("토큰 기록 실패: {e}"))?;
        let _guard = self.changes.lock().expect("device token change");
        file.persist(&self.file_path)
            .map_err(|e| format!("토큰 저장 실패: {}", e.error))?;
        Ok(())
    }

    pub fn load(&self) -> Result<Option<String>, String> {
        // Only an absent current file allows a legacy credential to be read.
        let blob = match fs::read(&self.file_path).or_else(|err| {
            if err.kind() == ErrorKind::NotFound {
                fs::read(&self.legacy_path)
            } else {
                Err(err)
            }
        }) {
            Ok(blob) => blob,
            Err(e) if e.kind() == ErrorKind::NotFound => return Ok(None),
            Err(e) => return Err(format!("토큰 읽기 실패: {e}")),
        };
        if blob.is_empty() {
            return Ok(None);
        }
        let plain = unprotect_bytes(&blob)?;
        let token = String::from_utf8(plain).map_err(|_| "저장된 토큰 형식이 손상되었습니다.")?;
        let trimmed = token.trim().to_string();
        if trimmed.is_empty() {
            Ok(None)
        } else {
            Ok(Some(trimmed))
        }
    }

    pub fn clear(&self) -> Result<(), String> {
        let _guard = self.changes.lock().expect("device token change");
        self.remove_files()
    }

    /// A delayed response from a previous login must not revoke its replacement.
    pub fn clear_if_current(&self, token: &str) -> Result<(), String> {
        let _guard = self.changes.lock().expect("device token change");
        if self.load()?.as_deref() != Some(token) {
            return Ok(());
        }
        self.remove_files()
    }

    fn remove_files(&self) -> Result<(), String> {
        // Removing the current file first would expose the old token on failure.
        for path in [&self.legacy_path, &self.file_path] {
            if let Err(e) = fs::remove_file(path) {
                if e.kind() != ErrorKind::NotFound {
                    return Err(format!("토큰 삭제 실패: {e}"));
                }
            }
        }
        Ok(())
    }
}

#[cfg(windows)]
fn protect_bytes(plain: &[u8]) -> Result<Vec<u8>, String> {
    use std::ptr;
    use windows_sys::Win32::Foundation::LocalFree;
    use windows_sys::Win32::Security::Cryptography::{
        CryptProtectData, CRYPTPROTECT_UI_FORBIDDEN, CRYPT_INTEGER_BLOB,
    };

    let input = CRYPT_INTEGER_BLOB {
        cbData: u32::try_from(plain.len()).map_err(|_| "토큰 길이가 너무 깁니다.")?,
        pbData: plain.as_ptr() as *mut u8,
    };
    let mut output = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: ptr::null_mut(),
    };
    // SAFETY: input 버퍼는 호출 동안 유효하며 output.pbData는 성공 시 Windows가 LocalAlloc으로 할당하고 즉시 LocalFree로 해제한다.
    let ok = unsafe {
        CryptProtectData(
            &input,
            ptr::null(),
            ptr::null(),
            ptr::null_mut(),
            ptr::null(),
            CRYPTPROTECT_UI_FORBIDDEN,
            &mut output,
        )
    };
    if ok == 0 || output.pbData.is_null() {
        return Err("Windows DPAPI 암호화에 실패했습니다.".into());
    }
    let result = unsafe { std::slice::from_raw_parts(output.pbData, output.cbData as usize).to_vec() };
    unsafe {
        LocalFree(output.pbData as _);
    }
    Ok(result)
}

#[cfg(windows)]
fn unprotect_bytes(cipher: &[u8]) -> Result<Vec<u8>, String> {
    use std::ptr;
    use windows_sys::Win32::Foundation::LocalFree;
    use windows_sys::Win32::Security::Cryptography::{
        CryptUnprotectData, CRYPTPROTECT_UI_FORBIDDEN, CRYPT_INTEGER_BLOB,
    };

    let input = CRYPT_INTEGER_BLOB {
        cbData: u32::try_from(cipher.len()).map_err(|_| "암호화 데이터 크기가 비정상입니다.")?,
        pbData: cipher.as_ptr() as *mut u8,
    };
    let mut output = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: ptr::null_mut(),
    };
    // SAFETY: input 버퍼는 호출 동안 유효하며 output.pbData는 성공 시 즉시 복사 후 LocalFree로 해제한다.
    let ok = unsafe {
        CryptUnprotectData(
            &input,
            ptr::null_mut(),
            ptr::null(),
            ptr::null_mut(),
            ptr::null(),
            CRYPTPROTECT_UI_FORBIDDEN,
            &mut output,
        )
    };
    if ok == 0 || output.pbData.is_null() {
        return Err("Windows DPAPI 복호화에 실패했습니다.".into());
    }
    let result = unsafe { std::slice::from_raw_parts(output.pbData, output.cbData as usize).to_vec() };
    unsafe {
        LocalFree(output.pbData as _);
    }
    Ok(result)
}

#[cfg(not(windows))]
fn protect_bytes(_plain: &[u8]) -> Result<Vec<u8>, String> {
    Err("현재 1차 보안 토큰 저장소는 Windows DPAPI만 지원합니다.".into())
}

#[cfg(not(windows))]
fn unprotect_bytes(_cipher: &[u8]) -> Result<Vec<u8>, String> {
    Err("현재 1차 보안 토큰 저장소는 Windows DPAPI만 지원합니다.".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn origin_allowlist_blocks_arbitrary_hosts() {
        assert!(is_allowed_debug_origin("https://pobagent.com"));
        assert!(is_allowed_debug_origin("http://127.0.0.1:8765"));
        assert!(is_allowed_debug_origin("http://localhost:8765"));
        assert!(!is_allowed_debug_origin("https://evil.example.com"));
        assert!(!is_allowed_debug_origin("http://pobagent.com"));
        assert!(!is_allowed_debug_origin("http://127.0.0.1:8765/api"));
    }

    #[test]
    fn pairing_url_uses_fragment_only_and_rejects_foreign_origin() {
        let ok = build_verified_pairing_url(
            "https://pobagent.com",
            "https://pobagent.com/overlay/pair",
            "ABCD-1234",
        )
        .unwrap();
        assert_eq!(ok, "https://pobagent.com/overlay/pair#code=ABCD-1234");

        let foreign = build_verified_pairing_url(
            "https://pobagent.com",
            "https://evil.example/overlay/pair",
            "ABCD-1234",
        );
        assert!(foreign.is_err());

        let with_query = build_verified_pairing_url(
            "https://pobagent.com",
            "https://pobagent.com/overlay/pair?code=ABCD-1234",
            "ABCD-1234",
        );
        assert!(with_query.is_err());
    }

    #[test]
    fn main_webview_blocks_oauth_and_external_origins() {
        let origin = "https://pobagent.com";
        assert!(is_allowed_main_webview_url(
            origin,
            &Url::parse("https://pobagent.com/db/poe2/items").unwrap()
        ));
        assert!(!is_allowed_main_webview_url(
            origin,
            &Url::parse("https://pobagent.com/api/auth/google/start").unwrap()
        ));
        assert!(!is_allowed_main_webview_url(
            origin,
            &Url::parse("https://pobagent.com/api/auth/desktop/start?port=54321").unwrap()
        ));
        assert!(!is_allowed_main_webview_url(
            origin,
            &Url::parse("https://pobagent.com/api/auth/desktop/redeem").unwrap()
        ));
        assert!(!is_allowed_main_webview_url(
            origin,
            &Url::parse("https://pobagent.com/api/overlay/auth/start?port=54321").unwrap()
        ));
        assert!(!is_allowed_main_webview_url(
            origin,
            &Url::parse("https://pobagent.com/overlay/pair").unwrap()
        ));
        assert!(!is_allowed_main_webview_url(
            origin,
            &Url::parse("https://accounts.google.com/o/oauth2/v2/auth").unwrap()
        ));
    }

    #[test]
    fn clipboard_gate_discards_non_items_and_oversized_text() {
        let ko_ring = "아이템 종류: 반지\n아이템 희귀도: 희귀\n폭풍의 고리\n루비 반지";
        assert!(validate_poe_clipboard(ko_ring).is_ok());

        let en_ring = "Item Class: Rings\nRarity: Rare\nStorm Loop\nRuby Ring";
        assert!(validate_poe_clipboard(en_ring).is_ok());

        assert!(validate_poe_clipboard("비밀번호나 일반 메모 텍스트").is_err());

        let oversized = format!("Item Class: Rings\n{}", "A".repeat(MAX_CLIPBOARD_BYTES + 1));
        assert!(validate_poe_clipboard(&oversized).is_err());
    }

    #[cfg(windows)]
    #[test]
    fn windows_dpapi_roundtrip_encrypts_token_and_never_stores_plaintext() {
        let tmp = tempfile::tempdir().unwrap();
        let store = DeviceTokenStore::in_dir(tmp.path().join("POB AGENT")).unwrap();
        let secret = "pob_overlay_secret_token_test_1234567890";
        store.save(secret).unwrap();

        let disk_bytes = fs::read(&store.file_path).unwrap();
        assert!(
            !disk_bytes
                .windows(secret.len())
                .any(|w| w == secret.as_bytes()),
            "디스크 파일에 평문 토큰이 남아서는 안 된다"
        );
        assert_eq!(store.load().unwrap().as_deref(), Some(secret));
        store.clear().unwrap();
        assert_eq!(store.load().unwrap(), None);
    }

    #[cfg(windows)]
    #[test]
    fn legacy_token_only_fills_a_missing_store_and_cannot_resurface_after_revoke() {
        let tmp = tempfile::tempdir().unwrap();
        let dir = tmp.path().join("POB AGENT");
        let legacy = tmp.path().join("POB AGENT Overlay");
        fs::create_dir(&legacy).unwrap();
        fs::write(legacy.join("device.dpapi"), protect_bytes(b"old").unwrap()).unwrap();
        let store = DeviceTokenStore::in_dir(dir.clone()).unwrap();
        assert_eq!(store.load().unwrap().as_deref(), Some("old"));
        fs::write(&store.file_path, b"invalid ciphertext").unwrap();
        assert!(store.load().is_err());
        store.save("new").unwrap();
        store.clear_if_current("old").unwrap();
        assert_eq!(store.load().unwrap().as_deref(), Some("new"));
        store.clear_if_current("new").unwrap();
        assert_eq!(DeviceTokenStore::in_dir(dir).unwrap().load().unwrap(), None);
    }
}
