"""Windows 앱의 자동 업데이트 피드와 웹 다운로드용 릴리즈 정보를 제공한다."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from hashlib import file_digest
from pathlib import Path
from stat import S_ISREG
from typing import Any

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from .http_policy import resolve_desktop_client

# 안전한 버전화 릴리즈 아티팩트 파일명만 허용한다(경로 이탈·임의 파일 노출 차단).
_RELEASE_FILE_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}\.(?:exe|sig|msi|zip)$")
_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?$")
_WINDOWS_INSTALLER_URL = re.compile(
    r"(?:https://pobagent\.com|http://(?:127\.0\.0\.1|localhost):[0-9]{1,5})"
    r"/desktop/releases/([^/]+\.exe)"
)
_DOWNLOAD_PATH = "/desktop/download"
_NOTES_LIMIT = 4000
_NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_UNAVAILABLE = {
    "available": False,
    "version": None,
    "pubDate": None,
    "notes": None,
    "notesByLang": None,
    "filename": None,
    "sizeBytes": None,
    "sha256": None,
    "downloadUrl": None,
}

DESKTOP_LATEST_CACHE_CONTROL = "public, max-age=60, must-revalidate"
DESKTOP_BINARY_CACHE_CONTROL = "public, max-age=86400, immutable"

_MEDIA_TYPES = {
    ".exe": "application/vnd.microsoft.portable-executable",
    ".msi": "application/x-msi",
    ".sig": "text/plain; charset=utf-8",
    ".zip": "application/zip",
}


def default_desktop_releases_dir(session_store_dir: Path) -> Path:
    """운영 환경 변수(POB_DESKTOP_RELEASES_DIR) 또는 세션 저장소 하위 디렉터리를 반환한다."""
    override = os.environ.get("POB_DESKTOP_RELEASES_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return (session_store_dir / "desktop_releases").resolve()


def validate_latest_manifest(payload: Any) -> dict[str, Any] | None:
    """Tauri 2 updater latest.json 최소 형식을 검증해 안전한 매니페스트만 반환한다."""
    if not isinstance(payload, dict):
        return None
    version = payload.get("version")
    platforms = payload.get("platforms")
    if not isinstance(version, str) or not _VERSION_RE.fullmatch(version.strip()):
        return None
    if not isinstance(platforms, dict) or not platforms:
        return None
    cleaned_platforms: dict[str, dict[str, str]] = {}
    for target, entry in platforms.items():
        if not isinstance(target, str) or not isinstance(entry, dict):
            continue
        url = entry.get("url")
        signature = entry.get("signature")
        if (
            isinstance(url, str)
            and url.startswith(("https://", "http://127.0.0.1:", "http://localhost:"))
            and isinstance(signature, str)
            and len(signature.strip()) >= 16
        ):
            cleaned_platforms[target] = {
                "url": url.strip(),
                "signature": signature.strip(),
            }
    if not cleaned_platforms:
        return None
    result: dict[str, Any] = {
        "version": version.strip(),
        "platforms": cleaned_platforms,
    }
    notes = payload.get("notes")
    if isinstance(notes, str):
        result["notes"] = notes[:_NOTES_LIMIT]
    pub_date = payload.get("pub_date")
    if isinstance(pub_date, str) and pub_date.strip():
        result["pub_date"] = pub_date.strip()
    return result


def _localized_notes(value: Any) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    notes = {}
    for lang in ("ko", "en", "ja"):
        text = value.get(lang)
        if isinstance(text, str) and text.strip():
            notes[lang] = text.strip()[:_NOTES_LIMIT]
    return notes or None


def _file_stamp(stat: os.stat_result) -> tuple[int, ...]:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@lru_cache(maxsize=8)
def _installer_sha256(path: Path, stamp: tuple[int, ...]) -> str:
    """같은 파일의 반복 해싱을 피하고 교체 도중 계산한 값은 캐시에 넣지 않는다."""
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        digest = file_digest(stream, "sha256").hexdigest()
    current = path.stat()
    # Windows에서는 fstat과 stat의 ctime이 다를 수 있어 핸들은 파일 ID로 비교한다.
    if not os.path.samestat(opened, current) or _file_stamp(current) != stamp:
        raise OSError("설치 파일이 교체되었습니다")
    return digest


@dataclass(frozen=True)
class _WindowsInstaller:
    manifest: dict[str, Any]
    path: Path
    stat: os.stat_result

    def public_info(self) -> dict[str, Any]:
        return {
            "available": True,
            "version": self.manifest["version"],
            "pubDate": self.manifest.get("pub_date"),
            "notes": self.manifest.get("notes"),
            "notesByLang": self.manifest.get("notes_i18n"),
            "filename": self.path.name,
            "sizeBytes": self.stat.st_size,
            "sha256": _installer_sha256(self.path, _file_stamp(self.stat)),
            "downloadUrl": _DOWNLOAD_PATH,
        }


class DesktopReleaseStore:
    """디스크의 latest.json 및 서명된 NSIS 설치 파일을 안전하게 제공한다."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory.resolve()

    def read_latest_manifest(
        self, *, include_localized_notes: bool = False
    ) -> dict[str, Any] | None:
        manifest_path = self.directory / "latest.json"
        try:
            mode = manifest_path.lstat().st_mode
        except FileNotFoundError:
            return None
        if not S_ISREG(mode):
            raise ValueError("릴리즈 매니페스트는 일반 파일이어야 합니다")
        raw = manifest_path.read_text(encoding="utf-8")
        payload = json.loads(raw)
        manifest = validate_latest_manifest(payload)
        if manifest is None:
            raise ValueError("데스크톱 릴리즈 매니페스트 형식이 올바르지 않습니다")
        # 같은 파일로 버전과 번역을 함께 교체하되 업데이터 응답은 기존 형식을 유지한다.
        if include_localized_notes:
            manifest["notes_i18n"] = _localized_notes(payload.get("notes_i18n"))
        return manifest

    def latest_installer(self) -> _WindowsInstaller | None:
        manifest = self.read_latest_manifest(include_localized_notes=True)
        if manifest is None:
            return None
        entry = manifest["platforms"].get("windows-x86_64")
        match = _WINDOWS_INSTALLER_URL.fullmatch(entry["url"]) if entry else None
        if not match:
            raise ValueError("Windows 설치 파일 주소가 올바르지 않습니다")
        path = self.resolve_release_file(match[1])
        if path is None:
            raise ValueError("Windows 설치 파일을 찾을 수 없습니다")
        stat = path.stat()
        if not stat.st_size:
            raise ValueError("Windows 설치 파일이 비어 있습니다")
        return _WindowsInstaller(manifest, path, stat)

    def resolve_release_file(self, filename: str) -> Path | None:
        if not _RELEASE_FILE_RE.fullmatch(filename):
            return None
        candidate = self.directory / filename
        if candidate.is_symlink():
            return None
        candidate = candidate.resolve()
        try:
            candidate.relative_to(self.directory)
        except ValueError:
            return None
        if not candidate.is_file():
            return None
        return candidate


def desktop_release_routes(store: DesktopReleaseStore) -> list[Route]:
    """데스크톱 자동 업데이트 매니페스트 및 릴리즈 바이너리 다운로드 라우트를 생성한다."""

    def unpublished(request: Request) -> Response:
        # 아직 첫 공식 릴리즈가 업로드되지 않은 정상 상태이므로 에러 로그로 쌓지 않는다.
        request.state.skip_error_log = True
        return JSONResponse(
            {"error": "배포된 데스크톱 릴리즈가 아직 없습니다"},
            status_code=404,
            headers=_NO_STORE,
        )

    def get_latest(request: Request) -> Response:
        try:
            manifest = store.read_latest_manifest()
        except (OSError, ValueError):
            return JSONResponse(
                {"error": "데스크톱 릴리즈 정보를 읽을 수 없습니다"},
                status_code=404,
                headers=_NO_STORE,
            )
        if manifest is None:
            return unpublished(request)
        if request.method == "GET" and resolve_desktop_client(request)[0]:
            request.state.usage_event = ("desktop_heartbeat", None)
        return JSONResponse(
            manifest,
            headers={
                "Cache-Control": DESKTOP_LATEST_CACHE_CONTROL,
                "X-Content-Type-Options": "nosniff",
            },
        )

    def get_release_info(request: Request) -> Response:
        # 동기 라우트에서 디스크 읽기와 최초 해싱을 수행해 이벤트 루프를 막지 않는다.
        try:
            installer = store.latest_installer()
            info = installer.public_info() if installer else _UNAVAILABLE
        except (OSError, ValueError):
            return JSONResponse(_UNAVAILABLE, status_code=503, headers=_NO_STORE)
        return JSONResponse(info, headers=_NO_STORE)

    def download(request: Request) -> Response:
        try:
            installer = store.latest_installer()
        except (OSError, ValueError):
            return JSONResponse(
                {"error": "데스크톱 설치 파일을 제공할 수 없습니다"},
                status_code=503,
                headers=_NO_STORE,
            )
        if installer is None:
            return unpublished(request)
        return RedirectResponse(
            f"/desktop/releases/{installer.path.name}",
            status_code=302,
            headers=_NO_STORE,
        )

    async def get_release_binary(request: Request) -> Response:
        filename = request.path_params.get("filename", "")
        target = store.resolve_release_file(filename)
        if target is None:
            return JSONResponse(
                {"error": "요청한 설치 파일을 찾을 수 없습니다"},
                status_code=404,
                headers={"Cache-Control": "no-store"},
            )
        media_type = _MEDIA_TYPES.get(target.suffix.lower(), "application/octet-stream")
        headers = {
            "Cache-Control": DESKTOP_BINARY_CACHE_CONTROL,
            "X-Content-Type-Options": "nosniff",
        }
        if target.suffix.lower() in (".exe", ".msi", ".zip"):
            headers["Content-Disposition"] = f'attachment; filename="{target.name}"'
        # 리디렉션은 세지 않는다. If-Range가 맞지 않아 200이 된 재개 요청도 제외한다.
        if (
            request.method == "GET"
            and target.suffix.lower() == ".exe"
            and "range" not in request.headers
        ):
            request.state.usage_event = ("desktop_download", None)
        return FileResponse(target, media_type=media_type, headers=headers)

    return [
        Route("/api/desktop/release", get_release_info, methods=["GET"]),
        Route(_DOWNLOAD_PATH, download, methods=["GET", "HEAD"]),
        Route("/desktop/latest.json", get_latest, methods=["GET", "HEAD"]),
        Route(
            "/desktop/releases/{filename:str}",
            get_release_binary,
            methods=["GET", "HEAD"],
        ),
    ]
