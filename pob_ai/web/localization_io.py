"""Source access and atomic snapshots shared by game-text catalogues."""

from __future__ import annotations

import json
import time
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

DEFAULT_I18N_CACHE = Path(__file__).resolve().parents[1] / "out" / "i18n"
PARTIAL_FRESH_SECONDS = 15 * 60
_FRESH_SECONDS = 24 * 60 * 60
_MAX_SOURCE_BYTES = 24 * 1024 * 1024
# 외부 정적 소스(GitHub Pages/raw 등)의 일시적 지연·5xx만 제한된 횟수로 재시도한다.
_FETCH_TIMEOUT_SECONDS = 20
_FETCH_RETRY_DELAYS = (1.0, 3.0)
_FETCH_RETRYABLE_STATUSES = frozenset({408, 429, 500, 502, 503, 504})
_JSON_ORIGINS = {
    "www.pathofexile.com": "/api/",
    "poe.kakaogames.com": "/api/",
    "repoe-fork.github.io": "/",
    "raw.githubusercontent.com": "/west-duo/poe-game-data/",
}
KEYWORD_PAGES = ("https://poe2db.tw/us/Keywords", "https://poe2db.tw/kr/Keywords")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _fetch(url: str, accept: str) -> bytes:
    request = Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": "PoB AI Web/1.0 (Path of Building companion)",
        },
    )
    host = urlsplit(url).netloc
    delays = (*_FETCH_RETRY_DELAYS, None)
    for wait in delays:
        try:
            with build_opener(_NoRedirect).open(
                request, timeout=_FETCH_TIMEOUT_SECONDS
            ) as response:
                data = response.read(_MAX_SOURCE_BYTES + 1)
            break
        except HTTPError as exc:
            code = exc.code
            exc.close()
            if wait is not None and code in _FETCH_RETRYABLE_STATUSES:
                time.sleep(wait)
                continue
            raise ValueError(f"{host} responded with HTTP {code}") from exc
        except (URLError, OSError, HTTPException) as exc:
            if wait is not None:
                time.sleep(wait)
                continue
            raise ValueError(f"Could not read {host}") from exc
    if len(data) > _MAX_SOURCE_BYTES:
        raise ValueError(f"Response from {host} is too large")
    return data


def fetch_json(url: str) -> Any:
    parsed = urlsplit(url)
    prefix = _JSON_ORIGINS.get(parsed.netloc)
    if parsed.scheme != "https" or prefix is None or not parsed.path.startswith(prefix):
        raise ValueError("Unexpected localization source")
    data = _fetch(url, "application/json")
    try:
        return json.loads(data)
    except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
        raise ValueError(f"Invalid JSON from {parsed.netloc}") from exc


def fetch_keyword_page(url: str) -> str:
    if url not in KEYWORD_PAGES:
        raise ValueError("Unexpected keyword source")
    return _fetch(url, "text/html").decode("utf-8-sig")


def read_snapshot(path: Path, version: int) -> dict[str, Any] | None:
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if (
        not isinstance(snapshot, dict)
        or snapshot.get("format") != version
        or not isinstance(snapshot.get("data"), dict)
        or not isinstance(snapshot.get("localFingerprint"), list)
    ):
        return None
    return snapshot


def is_fresh(data: dict[str, Any]) -> bool:
    ttl = PARTIAL_FRESH_SECONDS if data.get("unavailableSources") else _FRESH_SECONDS
    return 0 <= time.time() - data["updatedAt"] < ttl


def publish_snapshot(
    path: Path, version: int, fingerprint: list[list[int | str]], data: dict[str, Any]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", suffix=".tmp", dir=path.parent, delete=False
        ) as file:
            temporary = Path(file.name)
            json.dump(
                {"format": version, "localFingerprint": fingerprint, "data": data},
                file,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
