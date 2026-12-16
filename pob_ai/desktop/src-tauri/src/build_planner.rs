//! Save the server's PoE 2 export in the current Windows user's game directory.

use serde::{Deserialize, Serialize};
use std::fs;
use std::io::{self, ErrorKind, Write};
use std::path::{Path, PathBuf};
use tempfile::NamedTempFile;

#[derive(Debug, Deserialize, Serialize)]
struct ExportWarning {
    code: String,
    message: String,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct BuildPlannerExport {
    game: String,
    build_name: String,
    tree_version: String,
    filename: String,
    json: String,
    node_count: usize,
    warnings: Vec<ExportWarning>,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct SavedBuild {
    saved_path: PathBuf,
    dir_path: PathBuf,
    filename: String,
    build_name: String,
    tree_version: String,
    node_count: usize,
    warnings: Vec<ExportWarning>,
    overwritten: bool,
}

#[cfg(windows)]
fn documents() -> Result<PathBuf, String> {
    use std::ffi::OsString;
    use std::os::windows::ffi::OsStringExt;
    use std::ptr;
    use windows_sys::Win32::System::Com::CoTaskMemFree;
    use windows_sys::Win32::UI::Shell::{FOLDERID_Documents, SHGetKnownFolderPath};

    // Follow the shell's Documents redirection, including OneDrive and custom locations.
    let mut raw = ptr::null_mut();
    // SAFETY: The shell returns a NUL-terminated UTF-16 path on success. Copy it before
    // releasing the shell-allocated buffer, which must also be freed on failure.
    unsafe {
        let hr = SHGetKnownFolderPath(&FOLDERID_Documents, 0, ptr::null_mut(), &mut raw);
        let result = if hr == 0 && !raw.is_null() {
            let mut len = 0;
            while *raw.add(len) != 0 {
                len += 1;
            }
            let wide = std::slice::from_raw_parts(raw, len);
            Ok(PathBuf::from(OsString::from_wide(wide)))
        } else {
            Err(format!("Windows 문서 폴더를 찾지 못했습니다 (0x{hr:08X})."))
        };
        CoTaskMemFree(raw.cast());
        result
    }
}

#[cfg(not(windows))]
fn documents() -> Result<PathBuf, String> {
    Err("Build Planner 자동 저장은 Windows에서만 지원됩니다.".into())
}

struct PlannerDirectory {
    path: PathBuf,
    #[cfg(windows)]
    _handles: Vec<fs::File>,
}

fn planner_directory(documents: &Path) -> io::Result<PlannerDirectory> {
    if !documents.is_absolute() || documents.to_str().is_none() {
        return Err(io::Error::new(
            ErrorKind::InvalidInput,
            "잘못된 문서 폴더 경로",
        ));
    }
    let mut path = documents.to_path_buf();
    #[cfg(windows)]
    let mut handles = Vec::new();
    for component in ["My Games", "Path of Exile 2", "BuildPlanner"] {
        path.push(component);
        if let Err(err) = fs::create_dir(&path) {
            if err.kind() != ErrorKind::AlreadyExists {
                return Err(err);
            }
        }
        #[cfg(windows)]
        let metadata = {
            use std::os::windows::fs::OpenOptionsExt;
            use windows_sys::Win32::Storage::FileSystem::{
                FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT, FILE_SHARE_READ,
                FILE_SHARE_WRITE,
            };
            // Pin each directory against rename/delete. MoveFileExW needs write
            // sharing on the destination directory to publish the completed file.
            let handle = fs::File::options()
                .read(true)
                .share_mode(FILE_SHARE_READ | FILE_SHARE_WRITE)
                .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT)
                .open(&path)?;
            let metadata = handle.metadata()?;
            handles.push(handle);
            metadata
        };
        #[cfg(not(windows))]
        let metadata = fs::symlink_metadata(&path)?;
        if !metadata.is_dir() || metadata.is_symlink() {
            return Err(io::Error::new(
                ErrorKind::InvalidInput,
                format!("{component} 폴더가 링크이거나 디렉터리가 아닙니다."),
            ));
        }
    }
    Ok(PlannerDirectory {
        path,
        #[cfg(windows)]
        _handles: handles,
    })
}

/// Folder opening always resolves the fixed game directory again, with no caller path.
pub(crate) fn directory() -> Result<PathBuf, String> {
    planner_directory(&documents()?)
        .map(|dir| dir.path)
        .map_err(|err| format!("Build Planner 폴더 열기 실패: {err}"))
}

fn export_stem(filename: &str) -> Result<String, String> {
    const INVALID: &str = "잘못된 Build Planner 파일 이름입니다.";
    let stem = filename.strip_suffix(".build").ok_or(INVALID)?;
    if stem.contains(['/', '\\', ':', '\0']) {
        return Err(INVALID.into());
    }
    // Leave space in a Windows path component for our prefix, collision suffix and extension.
    let mut units = 0;
    let mut safe = String::new();
    for ch in stem.chars() {
        units += ch.len_utf16();
        if units > 230 {
            break;
        }
        safe.push(if ch.is_control() || "<>\"|?*".contains(ch) {
            '-'
        } else {
            ch
        });
    }
    let safe = safe.trim_matches([' ', '.']);
    if safe.is_empty() {
        return Err(INVALID.into());
    }
    // The prefix also prevents Windows device names such as CON, NUL and COM1.
    Ok(format!("POBAGENT_{safe}"))
}

fn publish(dir: &Path, stem: &str, json: &str) -> io::Result<String> {
    let mut temp = NamedTempFile::new_in(dir)?;
    temp.write_all(json.as_bytes())?;
    temp.as_file().sync_all()?;
    // A prefix does not establish ownership. Resolve collisions at the atomic rename,
    // including concurrent saves and files created by the player.
    for index in 1..=999 {
        let filename = if index == 1 {
            format!("{stem}.build")
        } else {
            format!("{stem} ({index}).build")
        };
        match temp.persist_noclobber(dir.join(&filename)) {
            Ok(_) => return Ok(filename),
            Err(err) if err.error.kind() == ErrorKind::AlreadyExists => temp = err.file,
            Err(err) => return Err(err.error),
        }
    }
    Err(io::Error::new(
        ErrorKind::AlreadyExists,
        "같은 이름의 빌드가 너무 많습니다.",
    ))
}

pub(crate) fn save(export: BuildPlannerExport) -> Result<SavedBuild, String> {
    save_in(&documents()?, export)
}

fn save_in(documents: &Path, export: BuildPlannerExport) -> Result<SavedBuild, String> {
    if export.game != "poe2" {
        return Err("PoE 2 빌드만 저장할 수 있습니다.".into());
    }
    let data: serde_json::Value = serde_json::from_str(&export.json)
        .map_err(|_| "Build Planner JSON을 읽을 수 없습니다.")?;
    if !data["passives"].is_array() {
        return Err("Build Planner 패시브 목록이 올바르지 않습니다.".into());
    }
    let stem = export_stem(&export.filename)?;
    let dir = planner_directory(documents)
        .map_err(|err| format!("Build Planner 폴더 준비 실패: {err}"))?;
    let filename = publish(&dir.path, &stem, &export.json)
        .map_err(|err| format!("Build Planner 파일 저장 실패: {err}"))?;
    Ok(SavedBuild {
        saved_path: dir.path.join(&filename),
        dir_path: dir.path,
        filename,
        build_name: export.build_name,
        tree_version: export.tree_version,
        node_count: export.node_count,
        warnings: export.warnings,
        overwritten: false,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use tempfile::tempdir;

    fn export() -> BuildPlannerExport {
        let contents = r#"{
  "name": "번개", "passives": [{"id":"test"}], "skills": [], "inventory_slots": []
}
"#;
        serde_json::from_value(json!({
            "game": "poe2",
            "buildName": "번개",
            "treeVersion": "1_0",
            "filename": "번개 [1.0].build",
            "json": contents,
            "nodeCount": 1,
            "warnings": [{"code": "notice", "message": "안내"}]
        }))
        .unwrap()
    }

    #[test]
    fn saves_verbatim_and_preserves_all_existing_files() {
        let documents = tempdir().unwrap();
        let dir = documents
            .path()
            .join("My Games")
            .join("Path of Exile 2")
            .join("BuildPlanner");
        let saved = save_in(documents.path(), export()).unwrap();
        let path = dir.join("POBAGENT_번개 [1.0].build");
        assert_eq!(fs::read(&path).unwrap(), export().json.as_bytes());
        assert_eq!(
            serde_json::to_value(saved).unwrap(),
            json!({
                "savedPath": path, "dirPath": dir, "filename": "POBAGENT_번개 [1.0].build",
                "buildName": "번개", "treeVersion": "1_0", "nodeCount": 1,
                "warnings": [{"code": "notice", "message": "안내"}], "overwritten": false
            })
        );

        fs::write(&path, "player edit").unwrap();
        let other = dir.join("POBAGENT_번개 [1.0] (2).build");
        fs::write(&other, "player file").unwrap();
        let saved = save_in(documents.path(), export()).unwrap();
        assert_eq!(saved.filename, "POBAGENT_번개 [1.0] (3).build");
        assert_eq!(fs::read_to_string(saved.saved_path).unwrap(), export().json);
        assert_eq!(fs::read_to_string(path).unwrap(), "player edit");
        assert_eq!(fs::read_to_string(other).unwrap(), "player file");
        assert_eq!(fs::read_dir(dir).unwrap().count(), 3);
    }

    #[test]
    fn rejects_paths_and_bad_exports_before_creating_directories() {
        let documents = tempdir().unwrap();
        for name in [
            "../exit.build",
            r"C:\x.build",
            r"\\host\share.build",
            "a:b.build",
            "nul\0.build",
            " ... .build",
            "file.build.exe",
        ] {
            let mut data = export();
            data.filename = name.into();
            assert!(save_in(documents.path(), data).is_err());
        }
        let mut data = export();
        data.game = "poe1".into();
        assert!(save_in(documents.path(), data).is_err());
        for json in ["{", "{}", r#"{"passives":"bad"}"#] {
            let mut data = export();
            data.json = json.into();
            assert!(save_in(documents.path(), data).is_err());
        }
        assert_eq!(fs::read_dir(documents.path()).unwrap().count(), 0);
        assert_eq!(export_stem("CON.build").unwrap(), "POBAGENT_CON");
        assert_eq!(export_stem("a*?b. .build").unwrap(), "POBAGENT_a--b");
        let long = export_stem(&format!("{}.build", "🎮".repeat(140))).unwrap();
        assert!(long.encode_utf16().count() + " (999).build".len() <= 255);
    }

    #[test]
    fn refuses_redirected_game_subdirectories() {
        let documents = tempdir().unwrap();
        let base = documents.path().join("My Games");
        let target = base.join("other");
        fs::create_dir_all(&target).unwrap();
        #[cfg(windows)]
        {
            // A junction requires no developer mode or elevated symlink privilege.
            use std::os::windows::process::CommandExt;
            use windows_sys::Win32::System::Threading::CREATE_NO_WINDOW;
            let result = std::process::Command::new("cmd.exe")
                .current_dir(&base)
                .creation_flags(CREATE_NO_WINDOW)
                .raw_arg(r#"/D /C mklink /J "Path of Exile 2" other"#)
                .output()
                .unwrap();
            assert!(result.status.success(), "{result:?}");
        }
        #[cfg(unix)]
        std::os::unix::fs::symlink(&target, base.join("Path of Exile 2")).unwrap();
        assert!(save_in(documents.path(), export()).is_err());
        assert!(!target.join("BuildPlanner").exists());
    }
}
