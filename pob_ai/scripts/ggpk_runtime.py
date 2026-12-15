"""GGPK 동기화기가 공유하는 아카이브·Node 런타임·데이터 파일 경계."""

from __future__ import annotations

import gzip
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
from typing import Any
import urllib.request
from uuid import uuid4
import zlib

from pob_ai.games import GameId
from pob_ai.web.localization_local import (
    LocalInputs,
    discover_local_inputs as discover_client_inputs,
)

DEFAULT_RUNTIME_DIR = Path(__file__).resolve().parents[1] / "out" / "ggpk-extractor"
EXTRACTOR_PACKAGE_MANIFEST = Path(__file__).with_name("ggpk_extractor.package.json")
SCHEMA_URL = "https://github.com/poe-tool-dev/dat-schema/releases/download/latest/schema.min.json"


class GgpkRuntimeError(RuntimeError):
    """클라이언트 추출의 필수 입력이나 준비 단계를 확인하지 못했다."""


_CDN_ROOTS = {
    "poe1": ("https://patch.poecdn.com/", "https://poe.gdn.gamecdn.net/live/patch/"),
    "poe2": ("https://patch-poe2.poecdn.com/",),
}
_CDN_VERSION = r"[0-9]+(?:\.[0-9]+){2,6}"


def cdn_version_url(game: GameId, version: str) -> str:
    if not re.fullmatch(_CDN_VERSION, version):
        raise GgpkRuntimeError(f"{game} CDN 버전 형식이 올바르지 않습니다.")
    return f"{_CDN_ROOTS[game][0]}{version}/"


def validate_cdn_url(game: GameId, url: str) -> str:
    """게임별 허용된 HTTPS 버전 경로만 수락한다. URL 정규화보다 먼저 검사한다."""
    for root in _CDN_ROOTS[game]:
        if re.fullmatch(re.escape(root) + _CDN_VERSION + "/?", url):
            return url.rstrip("/") + "/"
    raise GgpkRuntimeError(f"{game} CDN 주소가 허용된 버전 경로가 아닙니다.")


def _version_text(host: str, path: str) -> str:
    # 고정된 버전 제공자만 조회하고 다른 호스트로의 리다이렉트는 따르지 않는다.
    conn = http.client.HTTPSConnection(host, timeout=10)
    try:
        conn.request("GET", path, headers={"User-Agent": "pob-ai-ggpk-runtime/1.0"})
        with conn.getresponse() as response:
            if response.status != 200:
                raise GgpkRuntimeError(f"{host} 버전 조회 HTTP {response.status}")
            raw = response.read(513)
            if len(raw) > 512:
                raise GgpkRuntimeError(f"{host} 버전 응답 크기 초과")
            return raw.decode("ascii").strip()
    finally:
        conn.close()


def _poe1_patch_url() -> str:
    root = _CDN_ROOTS["poe1"][1]
    prefix = root.encode("utf-16-le")
    data = bytearray()
    deadline = time.monotonic() + 5
    with socket.create_connection(("patch.pathofexile.com", 12995), timeout=5) as conn:
        conn.sendall(bytes((1, 7)))
        while len(data) < 4096 and time.monotonic() < deadline:
            chunk = conn.recv(1024)
            if not chunk:
                break
            data.extend(chunk)
            start = data.find(prefix)
            if start >= 0:
                text = data[start : start + ((len(data) - start) // 2) * 2].decode(
                    "utf-16-le", "replace"
                )
                if match := re.match(re.escape(root) + _CDN_VERSION + "/", text):
                    return match[0]
    raise GgpkRuntimeError("PoE 1 패치 서버 응답에 CDN 주소가 없습니다.")


def resolve_live_cdn(game: GameId) -> str:
    """실시간 버전 조회가 실패한 경우에만 게임별 보조 출처를 사용한다."""
    errors = (OSError, http.client.HTTPException, UnicodeError, GgpkRuntimeError)
    try:
        url = (
            _poe1_patch_url()
            if game == "poe1"
            else _version_text("ggpk.exposed", "/version?poe=2")
        )
        return validate_cdn_url(game, url)
    except errors as error:
        _log(f"[경고] {game} CDN 버전 조회 실패({error}). 보조 출처에서 확인합니다.")
    try:
        if game == "poe1":
            return validate_cdn_url(
                game, _version_text("ggpk.exposed", "/version?poe=1")
            )
        return cdn_version_url(
            game, _version_text("repoe-fork.github.io", "/poe2/version.txt")
        )
    except errors as error:
        raise GgpkRuntimeError(f"{game} 보조 CDN 버전 조회 실패: {error}") from error


def _archive_in(location: Path) -> Path | None:
    if location.is_file():
        return location
    if not location.is_dir():
        return None
    candidates = (
        location / "Content.ggpk",
        location / "Bundles2" / "_.index.bin",
        location / "_.index.bin",
    )
    return next((path for path in candidates if path.is_file()), None)


def resolve_client_root(inputs: LocalInputs) -> Path | None:
    """아카이브 또는 사전 경로를 기준으로 로컬 사전 설치 위치를 구한다."""
    if inputs.archive is not None:
        archive = inputs.archive
        if (
            archive.name.casefold() == "_.index.bin"
            and archive.parent.name.casefold() == "bundles2"
        ):
            return archive.parent.parent
        return archive.parent
    if inputs.export is not None:
        parent = inputs.export.parent
        return parent.parent if parent.name == "pob-ai-i18n" else parent
    return None


def discover_client_archive(game: GameId, override: Path | None = None) -> Path | None:
    """설치 루트, GGPK, Steam 번들 폴더와 인덱스를 추출기가 읽을 파일로 해석한다."""
    if override is None:
        inputs = discover_client_inputs(game)
        if inputs.archive is not None:
            return inputs.archive
        selected = os.environ.get(f"{game.upper()}_CLIENT_DIR")
        if selected:
            location = Path(selected).expanduser()
            if location.name.casefold() in ("bundles2", "_.index.bin"):
                return _archive_in(location)
        return None
    location = override.expanduser()
    archive = _archive_in(location)
    if archive is None:
        raise GgpkRuntimeError(f"{game} 클라이언트 아카이브가 없습니다: {location}")
    return archive


def atomic_write(path: Path, data: bytes | str) -> None:
    """같은 디렉터리에 임시 파일을 만들고, 완전히 기록한 뒤 교체한다."""
    payload = data.encode("utf-8") if isinstance(data, str) else data
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    created = False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with temporary.open("xb") as stream:
            created = True
            stream.write(payload)
        temporary.replace(path)
    except OSError as error:
        raise GgpkRuntimeError(f"파일을 기록할 수 없습니다: {path}: {error}") from error
    finally:
        if created:
            temporary.unlink(missing_ok=True)


def json_bytes(
    payload: Any,
    *,
    indent: int | None = None,
    sort_keys: bool = False,
    newline: bool = False,
) -> bytes:
    text = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        indent=indent,
        separators=(",", ":") if indent is None else None,
        sort_keys=sort_keys,
    )
    return (text + "\n" if newline else text).encode("utf-8")


def write_json(
    path: Path,
    payload: Any,
    *,
    indent: int | None = None,
    sort_keys: bool = False,
    newline: bool = False,
    compressed: bool | None = None,
) -> int:
    """JSON을 저장하며 .gz 확장자는 변경 시각이 고정된 gzip으로 기록한다."""
    raw = json_bytes(payload, indent=indent, sort_keys=sort_keys, newline=newline)
    if compressed is None:
        compressed = path.suffix == ".gz"
    payload_bytes = gzip.compress(raw, mtime=0) if compressed else raw
    atomic_write(path, payload_bytes)
    return len(payload_bytes)


def _read_json_data(path: Path) -> tuple[Any, bytes]:
    try:
        raw = path.read_bytes()
        decoded = gzip.decompress(raw) if path.suffix == ".gz" else raw
        return json.loads(decoded), decoded
    except (OSError, EOFError, UnicodeError, ValueError, zlib.error) as error:
        raise GgpkRuntimeError(f"JSON을 읽을 수 없습니다: {path}: {error}") from error


def read_json(path: Path) -> Any:
    return _read_json_data(path)[0]


def read_json_with_digest(path: Path) -> tuple[Any, str]:
    """압축을 푼 JSON과 같은 원본 바이트의 SHA-256을 돌려준다."""
    payload, raw = _read_json_data(path)
    return payload, sha256(raw).hexdigest()


def _log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def ensure_extractor_runtime(
    runtime_dir: Path = DEFAULT_RUNTIME_DIR,
    *,
    reinstall: bool = False,
) -> Path:
    """격리된 런타임에서만 GGPK 추출기의 Node 의존성을 준비한다."""
    try:
        manifest = EXTRACTOR_PACKAGE_MANIFEST.read_bytes()
    except OSError as error:
        raise GgpkRuntimeError(
            f"추출기 패키지 매니페스트를 읽을 수 없습니다: {EXTRACTOR_PACKAGE_MANIFEST}"
        ) from error
    digest = sha256(manifest).hexdigest()
    stamp = runtime_dir / ".manifest.sha256"
    packages = [
        runtime_dir / "node_modules" / name / "package.json"
        for name in ("pathofexile-dat", "pathofexile-dat-schema")
    ]
    if (
        not reinstall
        and all(path.is_file() for path in packages)
        and stamp.is_file()
        and stamp.read_text(encoding="utf-8").strip() == digest
    ):
        return runtime_dir

    npm = "npm.cmd" if os.name == "nt" else "npm"
    if shutil.which(npm) is None:
        raise GgpkRuntimeError(
            f"Node 패키지 설치를 위한 '{npm}' 실행 파일을 찾을 수 없습니다."
        )

    atomic_write(runtime_dir / "package.json", manifest)
    _log(f"[런타임] {runtime_dir}에 GGPK 추출기 패키지 설치 중...")
    try:
        proc = subprocess.run(
            [npm, "install", "--no-audit", "--no-fund"],
            cwd=str(runtime_dir),
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
        )
    except OSError as error:
        raise GgpkRuntimeError(f"GGPK 추출기 npm install 실행 실패: {error}") from error
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise GgpkRuntimeError(
            f"GGPK 추출기 npm install 실패 (exit={proc.returncode}):\n{detail}"
        )
    if not all(path.is_file() for path in packages):
        raise GgpkRuntimeError(
            f"npm install 완료 후에도 pathofexile-dat 패키지를 찾지 못했습니다: {runtime_dir}"
        )
    atomic_write(stamp, digest + "\n")
    return runtime_dir


def _validate_schema(raw: bytes, source: str) -> None:
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError) as error:
        raise GgpkRuntimeError(f"스키마를 읽을 수 없습니다: {source}") from error
    _validate_schema_shape(parsed, source)


def _validate_schema_shape(parsed: Any, source: str) -> None:
    if not isinstance(parsed, dict) or not isinstance(parsed.get("tables"), list):
        raise GgpkRuntimeError(f"유효하지 않은 schema.min.json 형식입니다: {source}")


def ensure_schema_file(
    runtime_dir: Path = DEFAULT_RUNTIME_DIR,
    *,
    refresh: bool = False,
    schema_override: Path | None = None,
    max_age_hours: float = 24.0,
) -> tuple[Path, bool]:
    """유효한 스키마를 준비하고 이번 호출에서 새로 받았는지를 반환한다."""
    if schema_override is not None:
        resolved = schema_override.expanduser().resolve()
        if not resolved.is_file():
            raise GgpkRuntimeError(f"지정한 스키마 파일이 없습니다: {resolved}")
        try:
            raw = resolved.read_bytes()
        except OSError as error:
            raise GgpkRuntimeError(
                f"지정한 스키마를 읽을 수 없습니다: {resolved}"
            ) from error
        _validate_schema(raw, str(resolved))
        return resolved, False

    schema_path = runtime_dir / "schema.min.json"
    cache_valid = False
    if not refresh and schema_path.is_file():
        try:
            _validate_schema(schema_path.read_bytes(), str(schema_path))
            age_hours = (time.time() - schema_path.stat().st_mtime) / 3600
        except (OSError, GgpkRuntimeError) as error:
            _log(f"[경고] 캐시된 스키마를 사용할 수 없습니다: {error}")
        else:
            cache_valid = True
            if age_hours <= max_age_hours:
                return schema_path, False

    _log("[스키마] poe-tool-dev/dat-schema 최신 schema.min.json 다운로드 중...")
    req = urllib.request.Request(
        SCHEMA_URL,
        headers={
            "Accept": "application/json",
            "User-Agent": "pob-ai-ggpk-runtime/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read()
        parsed = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        if cache_valid:
            _log(
                f"[경고] 스키마 다운로드 실패({error}); 검증된 캐시({schema_path})를 사용합니다."
            )
            return schema_path, False
        raise GgpkRuntimeError(
            f"dat-schema 다운로드에 실패했습니다: {error}"
        ) from error

    _validate_schema_shape(parsed, SCHEMA_URL)
    atomic_write(schema_path, raw)
    return schema_path, True
