//! Local desktop events only. Never pass clipboard contents or request bodies here.

use crate::security::app_data_dir;
use regex::Regex;
use std::fs::{self, File, OpenOptions};
use std::io::{self, ErrorKind, Read, Write};
use std::path::{Path, PathBuf};
use std::sync::{LazyLock, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};

const FILES: [&str; 3] = ["desktop.log", "desktop.log.1", "desktop.log.2"];
const MAX_BYTES: u64 = 2 * 1024 * 1024;
const TAIL_LINES: usize = 30;
static LOG_LOCK: Mutex<()> = Mutex::new(());

pub fn logs_dir() -> Result<PathBuf, String> {
    let dir = app_data_dir()?.join("logs");
    fs::create_dir_all(&dir).map_err(|e| format!("진단 로그 폴더 생성 실패: {e}"))?;
    Ok(dir)
}

fn redact(message: &str) -> String {
    // Scrub the entire remainder of a sensitive header, including multiple cookies
    // and quoted/structured values. Device credentials are also long URL-safe strings.
    static SENSITIVE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
            r#"(?ix)
            (?:authorization|bearer|cookies?|token|password|secret|ticket|verifier|
               (?:device|user|auth)[_-]?code|\b(?:code|state)["']?\s*[:=]).*
            | [^\s@]+(?:@|%40)[^\s@]+
            | [a-z0-9_-]{32,}"#,
        )
        .expect("valid diagnostic redaction pattern")
    });
    if message.len() > 4096 {
        return "[oversized event omitted]".into();
    }
    let line = message.replace(['\r', '\n', '\t'], " ");
    SENSITIVE.replace_all(&line, "[redacted]").into_owned()
}

fn append(dir: &Path, message: &str) -> io::Result<()> {
    let time = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    let record = format!("[{time}] {}\n", redact(message));
    let path = dir.join(FILES[0]);
    let size = match fs::metadata(&path) {
        Ok(metadata) => metadata.len(),
        Err(err) if err.kind() == ErrorKind::NotFound => 0,
        Err(err) => return Err(err),
    };
    if size > MAX_BYTES - record.len() as u64 {
        for pair in FILES.windows(2).rev() {
            let from = dir.join(pair[0]);
            if from.try_exists()? {
                fs::rename(from, dir.join(pair[1]))?;
            }
        }
    }
    OpenOptions::new()
        .append(true)
        .create(true)
        .open(path)?
        .write_all(record.as_bytes())
}

pub fn log(message: &str) {
    // An unavailable diagnostics directory must not interrupt a user action.
    let _lock = LOG_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    if let Ok(dir) = logs_dir() {
        if append(&dir, message).is_err() {
            eprintln!("진단 로그를 기록할 수 없습니다.");
        }
    }
}

fn recent_lines(dir: &Path) -> io::Result<Vec<String>> {
    let mut lines = Vec::with_capacity(TAIL_LINES);
    for name in FILES {
        let file = match File::open(dir.join(name)) {
            Ok(file) => file,
            Err(err) if err.kind() == ErrorKind::NotFound => continue,
            Err(err) => return Err(err),
        };
        let mut text = String::new();
        file.take(MAX_BYTES).read_to_string(&mut text)?;
        // Redact on export too, including older versions' logs.
        lines.extend(text.lines().rev().take(TAIL_LINES - lines.len()).map(redact));
        if lines.len() == TAIL_LINES {
            break;
        }
    }
    lines.reverse();
    Ok(lines)
}

pub fn summary() -> Result<String, String> {
    let _lock = LOG_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let lines = recent_lines(&logs_dir()?).map_err(|e| format!("진단 로그 읽기 실패: {e}"))?;
    Ok(format!(
        "POB AGENT Desktop {}\n{} {}\n{}",
        env!("CARGO_PKG_VERSION"),
        std::env::consts::OS,
        std::env::consts::ARCH,
        lines.join("\n")
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn masks_credentials_before_writing_and_when_reading_previous_logs() {
        let root = tempfile::tempdir().unwrap();
        let dir = root.path();
        let messages = [
            "Authorization: Basic private",
            "request failed bEaReR private",
            "Set-Cookie: id=private; sid=private",
            r#"{"deviceToken":"private","refresh_token":"private"}"#,
            "callback?code=private&state=private",
            "private+alias@example.test",
            "private%40example.test",
            "private_0123456789abcdefghijklmnopqrstuvwxyz",
        ];
        fs::write(dir.join(FILES[1]), messages.join("\n")).unwrap();
        for message in messages {
            append(dir, message).unwrap();
        }
        let text = fs::read_to_string(dir.join(FILES[0])).unwrap();
        assert!(!text.contains("private"));
        let tail = recent_lines(dir).unwrap();
        assert_eq!(tail.len(), messages.len() * 2);
        assert!(tail
            .iter()
            .all(|line| line.contains("[redacted]") && !line.contains("private")));
    }

    #[test]
    fn rotates_three_files_and_exports_the_latest_thirty_events_in_order() {
        let root = tempfile::tempdir().unwrap();
        let dir = root.path();
        for name in FILES {
            fs::write(dir.join(name), name).unwrap();
        }
        let current = File::create(dir.join(FILES[0])).unwrap();
        current.set_len(MAX_BYTES).unwrap();
        drop(current);
        append(dir, "event 1").unwrap();
        assert_eq!(fs::metadata(dir.join(FILES[1])).unwrap().len(), MAX_BYTES);
        assert_eq!(fs::read_to_string(dir.join(FILES[2])).unwrap(), FILES[1]);
        assert_eq!(fs::read_dir(dir).unwrap().count(), 3);
        fs::write(dir.join(FILES[1]), "old\nprevious\n").unwrap();
        for i in 2..=29 {
            append(dir, &format!("event {i}")).unwrap();
        }
        let tail = recent_lines(dir).unwrap();
        assert_eq!(tail.len(), TAIL_LINES);
        assert_eq!(tail[0], "previous");
        assert!(tail[1].ends_with("event 1"));
        assert!(tail[29].ends_with("event 29"));
    }
}
