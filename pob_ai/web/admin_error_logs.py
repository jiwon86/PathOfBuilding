"""운영자 대시보드(/admin/errors) 전용 에러·이상 로그 저장소 및 빌드 이상 감지 유틸리티."""

from __future__ import annotations

from collections import Counter, OrderedDict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
import gzip
import json
from math import floor
import re
import sqlite3
from threading import Lock
import time
from typing import Any
import unicodedata
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
import zlib

from . import item_clipboard_normalizer


ERROR_LEVELS = ("error", "warn")
ERROR_CATEGORIES = (
    "server_error",
    "capacity_busy",
    "client_error",
    "bot_probe",
    "item_error",
    "import_anomaly",
)
ALLOWED_WINDOWS_HOURS = (1, 6, 24, 72, 168, 336)
CLIENT_KINDS = ("web", "mobile", "desktop_app", "desktop_overlay")
CLIENT_FILTERS = ("all", "desktop", "web", "mobile")
_HOUR = 3600
ITEM_CLIPBOARD_RETENTION_SECONDS = 7 * 24 * _HOUR
_MAX_ERROR_LOG_ROWS = 10_000
_MAX_DETAIL_BYTES = 4096
_MAX_ITEM_CLIPBOARD_BYTES = 4096
_MAX_ITEM_CLIPBOARD_LINES = 80
_ITEM_METADATA = re.compile(
    r"^(?:Unique\s*ID|고유\s*ID|Note|메모|メモ|備註|Заметка)\s*[:：]", re.I
)
_NON_ITEM_CONTENT = re.compile(
    r"^(?:(?:Authorization|Cookie|Set-Cookie|Password|Token|Secret|Email)\s*[:=]|"
    r"Bearer\s+|-----BEGIN |<\?xml|<PathOfBuilding)|https?://|@",
    re.I,
)
_NO_CLIPBOARD_REASONS = {
    "header_missing",
    "partial_item_copy",
    "single_mod_line",
    "unsupported_language",
}
_MAX_MESSAGE_LEN = 300
_MAX_PATH_LEN = 180
_MAX_CODE_LEN = 80
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,80}$")
_SAFE_CODE_RE = re.compile(r"[^A-Za-z0-9_.:-]")
_APP_VERSION_RE = re.compile(r"^[0-9A-Za-z._-]{1,32}$")

# AppErrorBoundary가 전송하는 분류값만 허용한다. URL·메시지·스택 원문은 받지 않는다.
_UI_PAGES = frozenset(
    {
        "/",
        "/b/:id",
        "/g/:id",
        "/db",
        "/craft",
        "/war",
        "/guides",
        "/download",
        "/admin",
        "/overlay/pair",
        "/other",
    }
)
_UI_BOUNDARIES = frozenset(
    {
        "app-root",
        "section:admin",
        "section:overlay-pair",
        "section:db",
        "section:craft",
        "section:war",
        "section:guides",
        "section:download",
        "section:tree",
        "section:skills",
        "section:items",
        "section:config",
        "section:calcs",
        "section:sin-advisor",
        "section:guide-editor",
        "section:import-modal",
        "section:preset-modal",
        "section:feedback-modal",
        "section:granted-skill-tooltip",
        "section:guide-reader-tab",
    }
)
# 브라우저가 오류 메시지 원문 대신 보내는 원인 분류. 프론트엔드 AppErrorBoundary와 같은 목록이어야 한다.
_UI_ERROR_REASONS = frozenset(
    {
        "read_of_nullish",
        "not_a_function",
        "not_iterable",
        "invalid_hook",
        "dom_mutation",
        "chunk_load",
        "dialog_api",
        "other",
    }
)
# 컴포넌트 스택 원문 대신 보내는 오류 위치 이름. 대소문자까지 정확히 일치해야 한다.
_UI_ERROR_COMPONENTS = frozenset(
    {
        "ItemsTab",
        "PoeItemTooltip",
        "PoeRuneTooltip",
        "ItemCompareModal",
        "TabDetailSurface",
        "SlotSilhouette",
        "TreeTab",
        "SkillsTab",
        "CombatConfigTab",
        "SinAdvisorPanel",
        "BuildOverview",
        "GuideEditor",
        "DbView",
        "CraftSimulatorPage",
        "AdminView",
        "App",
        "Other",
    }
)
# not_a_function 오류 시 난독화 번들에서도 호출 메서드를 특정하기 위한 정적 JS 내장 메서드 허용 목록.
# 프론트엔드 clientErrorTelemetry.ts의 CLIENT_ERROR_METHODS와 정확히 일치해야 한다.
_UI_ERROR_METHODS = frozenset(
    {
        "map",
        "filter",
        "forEach",
        "find",
        "some",
        "every",
        "reduce",
        "flatMap",
        "slice",
        "join",
        "includes",
        "indexOf",
        "startsWith",
        "endsWith",
        "toLowerCase",
        "toUpperCase",
        "trim",
        "split",
        "replace",
        "replaceAll",
        "match",
        "test",
        "at",
        "toFixed",
        "toLocaleString",
        "addEventListener",
        "removeEventListener",
        "then",
    }
)
# 프론트엔드 번들 식별자(배포 전 구탭 vs 최신 번들 구분용, 짧은 소문자 hex 또는 dev)
_UI_BUILD_ID_RE = re.compile(r"^(?:dev|[0-9a-f]{7,12})$")
_REQUIRED_REPORT_KEYS = frozenset({"kind", "boundary", "name", "path"})
# 선택 키는 없어도 되지만, 보내면 허용 목록 안의 값이어야 한다(구 브라우저는 필수 키 4개만 보낸다).
_OPTIONAL_REPORT_VALUES: Mapping[str, frozenset[str]] = {
    "reason": _UI_ERROR_REASONS,
    "component": _UI_ERROR_COMPONENTS,
    "method": _UI_ERROR_METHODS,
}
_ALLOWED_REPORT_KEYS = (
    _REQUIRED_REPORT_KEYS | frozenset(_OPTIONAL_REPORT_VALUES) | frozenset({"build"})
)

# 민감정보·원시 빌드 데이터 유출 방지를 위한 키 차단 목록(소문자 비교)
_SENSITIVE_DETAIL_KEYS = frozenset(
    {
        "token",
        "cookie",
        "authorization",
        "email",
        "ip",
        "peer",
        "password",
        "secret",
        "raw",
        "clipboard",
        "itemclipboard",
        "unresolvedlines",
        "xml",
        "code",
        "ownerhash",
        "owneruserid",
        "referer",
        "useragent",
    }
)

# 경로 내 동적 식별자 치환 규칙 (프라이버시 및 내부 ID 마스킹)
_PATH_SANITIZERS: tuple[tuple[re.Pattern[str], str], ...] = (
    # 정적 엔드포인트(/api/sessions/import, /api/sessions/new)는 그대로 두고 실제 세션 ID만 마스킹한다.
    (re.compile(r"^(/api/sessions/)(?!(?:import|new)$)[^/]+(/.*)?$"), r"\1:sid\2"),
    (
        re.compile(r"^(/api/db/(?:poe1|poe2)/(?:items|gems|socketables)/)[^/]+$"),
        r"\1:id",
    ),
    (re.compile(r"^(/api/guides/)[^/]+(/.*)?$"), r"\1:id\2"),
    (re.compile(r"^(/api/jobs/)[^/]+(/.*)?$"), r"\1:id\2"),
    (re.compile(r"^(/api/admin/users/)[^/]+(/builds/)[^/]+$"), r"\1:id\2:sid"),
    (re.compile(r"^(/api/admin/users/)[^/]+(/.*)?$"), r"\1:id\2"),
    (re.compile(r"^(/api/admin/feedback/)[^/]+$"), r"\1:id"),
    (re.compile(r"^(/b/)[^/]+$"), r"\1:id"),
    (re.compile(r"^(/g/)[^/]+$"), r"\1:id"),
)


def _iso_utc(timestamp: float | None) -> str | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _collapse_text(raw: str | None, *, max_len: int) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = " ".join(raw.replace("\x00", " ").split())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max(0, max_len - 1)] + "…"


def parse_client_error_report(body: object) -> dict[str, str] | None:
    """클라이언트가 오류 분류 외에 임의의 로그 필드나 식별자를 주입하지 못하게 한다."""
    if (
        not isinstance(body, dict)
        or not _REQUIRED_REPORT_KEYS <= set(body)
        or not set(body) <= _ALLOWED_REPORT_KEYS
        or not all(isinstance(value, str) for value in body.values())
        or any(
            key in body and body[key] not in allowed
            for key, allowed in _OPTIONAL_REPORT_VALUES.items()
        )
        or ("method" in body and body.get("reason") != "not_a_function")
        or ("build" in body and not _UI_BUILD_ID_RE.fullmatch(body["build"]))
        or body["kind"] not in ("chunk_load_error", "ui_render_error")
        or body["boundary"] not in _UI_BOUNDARIES
        or body["path"] not in _UI_PAGES
        or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,39}", body["name"])
    ):
        return None
    # 사용자 정의 예외 이름에도 자유 텍스트가 들어갈 수 있다.
    if body["name"] not in (
        "Error",
        "TypeError",
        "RangeError",
        "SyntaxError",
        "ReferenceError",
        "URIError",
        "AggregateError",
        "ChunkLoadError",
        "DOMException",
        "NotFoundError",
        "InvalidStateError",
        "AbortError",
        "NetworkError",
        "SecurityError",
    ):
        return {**body, "name": "OtherError"}
    return body


def sanitize_log_path(raw_path: str | None) -> str | None:
    """쿼리스트링을 제거하고 동적 식별자를 마스킹해 안전한 API 경로만 반환한다."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        return None
    path = urlsplit(raw_path.strip()).path
    if not path:
        return None
    for pattern, replacement in _PATH_SANITIZERS:
        if pattern.match(path):
            path = pattern.sub(replacement, path)
            break
    cleaned = _collapse_text(path, max_len=_MAX_PATH_LEN)
    return cleaned or None


def sanitize_session_id(sid: str | None) -> str | None:
    """유효한 세션 ID 형식만 허용하고 잘못된 값은 버린다."""
    if not isinstance(sid, str):
        return None
    trimmed = sid.strip()
    return trimmed if _SESSION_ID_RE.fullmatch(trimmed) else None


def sanitize_code(code: str | None) -> str | None:
    """에러·이상 코드 문자열을 고정 길이의 안전한 ASCII 토큰으로 정규화한다."""
    if not isinstance(code, str) or not code.strip():
        return None
    cleaned = _SAFE_CODE_RE.sub("_", code.strip())[:_MAX_CODE_LEN]
    return cleaned or None


def sanitize_message(message: str | None) -> str:
    """로그 요약 메시지를 제어문자 제거 및 길이 상한 내로 정제한다."""
    cleaned = _collapse_text(message, max_len=_MAX_MESSAGE_LEN)
    return cleaned or "오류 상세 메시지 없음"


def sanitize_client_kind(client_kind: str | None, *, mobile: bool) -> str:
    """에러 로그의 클라이언트 종류를 허용 값으로 정규화한다."""
    if isinstance(client_kind, str):
        cleaned = client_kind.strip().lower()
        if cleaned in CLIENT_KINDS:
            return cleaned
    return "mobile" if mobile else "web"


def sanitize_app_version(app_version: str | None) -> str | None:
    """데스크톱 앱 버전 문자열을 안전한 짧은 토큰으로 정규화한다."""
    if not isinstance(app_version, str):
        return None
    cleaned = app_version.strip()
    return cleaned if _APP_VERSION_RE.fullmatch(cleaned) else None


def _item_lines(text: str) -> Iterable[str]:
    # Match the parser's line boundaries before stripping controls inside labels.
    for raw in text.splitlines():
        line = "".join(
            c for c in raw if unicodedata.category(c) not in {"Cc", "Cf", "Cs"}
        ).strip()
        if line and not _ITEM_METADATA.match(line):
            yield line


def sanitize_item_clipboard_for_log(raw: str | None) -> str | None:
    """Admit only a complete game copy. Never salvage a fragment or another payload."""
    if not isinstance(
        raw, str
    ) or not item_clipboard_normalizer.is_official_item_clipboard(raw):
        return None
    lines = []
    for line in _item_lines(raw):
        if _NON_ITEM_CONTENT.search(line):
            return None
        lines.append(line)
        if len(lines) == _MAX_ITEM_CLIPBOARD_LINES:
            break
    # A final note can occupy an entire section. Clip at a UTF-8 character boundary.
    encoded = "\n".join(lines).encode("utf-8")
    clipped = encoded[:_MAX_ITEM_CLIPBOARD_BYTES].decode("utf-8", "ignore").rstrip()
    while clipped.endswith("\n--------"):
        clipped = clipped.removesuffix("\n--------")
    if raw != clipped and not item_clipboard_normalizer.is_official_item_clipboard(
        clipped
    ):
        return None
    return clipped


def _unresolved_item_lines(value: Any, clipboard: str) -> list[str]:
    """Only lines from the admitted excerpt can appear in the seven-day detail field."""
    if not isinstance(value, (list, tuple)):
        return []
    allowed = {_collapse_text(line, max_len=240) for line in clipboard.splitlines()}
    result = []
    for entry in value:
        if not isinstance(entry, str):
            continue
        for line in _item_lines(entry):
            short = _collapse_text(line, max_len=240)
            if short in allowed and short != "--------":
                result.append(short)
                if len(result) == 12:
                    return result
    return result


def _excluded_item_copy(diagnostics: Mapping[str, Any] | None) -> bool:
    if not diagnostics:
        return False
    for key in ("blockCategory", "reasonCode", "reason"):
        reason = diagnostics.get(key)
        if isinstance(reason, str) and reason in _NO_CLIPBOARD_REASONS:
            return True
    return False


def attach_item_clipboard(
    meta: dict[str, Any],
    raw: str | None,
    normalization: Mapping[str, Any] | None = None,
    *,
    unresolved_lines: list[str] | None = None,
) -> None:
    """Gate the original copy and the rejected lines together before request logging."""
    if _excluded_item_copy(normalization):
        return
    if normalization and unresolved_lines is None:
        unresolved_lines = normalization.get("unresolvedLines")
    if clipboard := sanitize_item_clipboard_for_log(raw):
        meta["item_clipboard"] = clipboard
        if lines := _unresolved_item_lines(unresolved_lines, clipboard):
            meta["detail"] = {**(meta.get("detail") or {}), "unresolvedLines": lines}


def _sanitize_detail_value(value: Any, *, depth: int = 0) -> Any:
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else None
    if isinstance(value, str):
        return _collapse_text(value, max_len=240)
    if depth >= 3:
        # Stringifying nested containers would bypass sensitive-key filtering.
        return None
    if isinstance(value, (list, tuple)):
        return [
            _sanitize_detail_value(item, depth=depth + 1)
            for item in list(value)[:12]
        ]
    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for idx, (k, v) in enumerate(value.items()):
            if idx >= 24:
                break
            key = _collapse_text(str(k), max_len=64)
            if not key:
                continue
            normalized_key = key.lower().replace("_", "").replace("-", "")
            if normalized_key in _SENSITIVE_DETAIL_KEYS:
                continue
            sanitized[key] = _sanitize_detail_value(v, depth=depth + 1)
        return sanitized
    return _collapse_text(str(value), max_len=240)


def sanitize_detail(
    detail: Mapping[str, Any] | None, *, item_clipboard: str | None = None
) -> str | None:
    """상세 JSON에서 민감 키를 제외하고 4KB 상한 내 직렬화 문자열을 반환한다."""
    if not isinstance(detail, Mapping) or not detail:
        return None
    cleaned = _sanitize_detail_value(detail)
    if not isinstance(cleaned, dict):
        return None
    lines = (
        _unresolved_item_lines(detail.get("unresolvedLines"), item_clipboard)
        if item_clipboard
        else []
    )
    if lines:
        cleaned["unresolvedLines"] = lines
    if not cleaned:
        return None
    encoded = json.dumps(cleaned, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) <= _MAX_DETAIL_BYTES:
        return encoded
    # 긴 미해석 줄이 있어도 기존 진단 필드는 유지한다.
    if lines:
        while len(lines) > 1:
            lines.pop()
            encoded = json.dumps(cleaned, ensure_ascii=False, separators=(",", ":"))
            if len(encoded.encode("utf-8")) <= _MAX_DETAIL_BYTES:
                return encoded
        del cleaned["unresolvedLines"]
    # 4KB를 초과하면 뒤쪽 키부터 줄여 안전하게 상한을 맞춘다.
    trimmed: dict[str, Any] = {}
    for key, val in cleaned.items():
        candidate = {**trimmed, key: val}
        raw = json.dumps(candidate, ensure_ascii=False, separators=(",", ":"))
        if len(raw.encode("utf-8")) > _MAX_DETAIL_BYTES:
            break
        trimmed = candidate
    if not trimmed:
        return json.dumps(
            {"truncated": True}, ensure_ascii=False, separators=(",", ":")
        )
    return json.dumps(trimmed, ensure_ascii=False, separators=(",", ":"))


def initialize_error_logs_schema(db: sqlite3.Connection) -> None:
    """실시간 에러·이상 로그 테이블 및 조회 인덱스를 생성한다."""
    db.execute(
        """CREATE TABLE IF NOT EXISTS error_logs (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               occurred_at REAL NOT NULL,
               level TEXT NOT NULL CHECK (level IN ('error', 'warn')),
               category TEXT NOT NULL,
               code TEXT,
               status_code INTEGER,
               method TEXT,
               path TEXT,
               game TEXT,
               feature TEXT,
               country TEXT,
               mobile INTEGER NOT NULL DEFAULT 0,
               client_kind TEXT,
               app_version TEXT,
               session_id TEXT,
               message TEXT NOT NULL,
               detail_json TEXT,
               item_clipboard TEXT
           )"""
    )
    # 기존 운영 analytics.sqlite3의 error_logs 테이블에도 새 열을 멱등하게 추가한다.
    existing_columns = {
        row[1] for row in db.execute("PRAGMA table_info(error_logs)")
    }
    if "client_kind" not in existing_columns:
        db.execute("ALTER TABLE error_logs ADD COLUMN client_kind TEXT")
    if "app_version" not in existing_columns:
        db.execute("ALTER TABLE error_logs ADD COLUMN app_version TEXT")
    if "item_clipboard" not in existing_columns:
        db.execute("ALTER TABLE error_logs ADD COLUMN item_clipboard TEXT")
    db.execute(
        "CREATE INDEX IF NOT EXISTS error_logs_occurred ON error_logs(occurred_at DESC)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS error_logs_cat_occurred ON error_logs(category, occurred_at DESC)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS error_logs_level_occurred ON error_logs(level, occurred_at DESC)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS error_logs_client_occurred ON error_logs(client_kind, occurred_at DESC)"
    )
    db.execute(
        """CREATE INDEX IF NOT EXISTS error_logs_clipboard_expiry
           ON error_logs(occurred_at) WHERE item_clipboard IS NOT NULL"""
    )


def prune_error_logs(
    db: sqlite3.Connection, cutoff: float | None, *, clipboard_cutoff: float
) -> None:
    """클립보드와 미해석 줄은 함께 만료시키고, 일일 정리 때만 로그 행을 삭제한다."""
    db.execute("PRAGMA secure_delete=ON")
    db.execute(
        """UPDATE error_logs
           SET item_clipboard = NULL,
               detail_json = json_remove(detail_json, '$.unresolvedLines')
           WHERE item_clipboard IS NOT NULL AND occurred_at <= ?""",
        (clipboard_cutoff,),
    )
    if cutoff is None:
        return
    db.execute("DELETE FROM error_logs WHERE occurred_at < ?", (cutoff,))
    db.execute(
        """DELETE FROM error_logs
           WHERE id < COALESCE(
               (SELECT id FROM error_logs ORDER BY id DESC LIMIT 1 OFFSET ?),
               -1
           )""",
        (_MAX_ERROR_LOG_ROWS - 1,),
    )


def insert_error_log(
    db: sqlite3.Connection,
    *,
    stamp: float,
    level: str,
    category: str,
    code: str | None = None,
    status_code: int | None = None,
    method: str | None = None,
    path: str | None = None,
    game: str | None = None,
    feature: str | None = None,
    country: str | None = None,
    mobile: bool = False,
    client_kind: str | None = None,
    app_version: str | None = None,
    session_id: str | None = None,
    message: str | None = None,
    detail: Mapping[str, Any] | None = None,
    item_clipboard: str | None = None,
) -> None:
    """정제된 실시간 에러·이상 로그 1건을 기록하고 최대 행 수를 유지한다."""
    if level not in ERROR_LEVELS:
        raise ValueError("Unknown error log level")
    if category not in ERROR_CATEGORIES:
        raise ValueError("Unknown error log category")
    if game is not None and game not in ("poe1", "poe2"):
        game = None
    cleaned_method = (
        method.strip().upper()[:12]
        if isinstance(method, str) and method.strip()
        else None
    )
    cleaned_feature = (
        _SAFE_CODE_RE.sub("_", feature.strip())[:48]
        if isinstance(feature, str) and feature.strip()
        else None
    )
    cleaned_country = (
        country.strip().upper()
        if isinstance(country, str) and re.fullmatch(r"(?:[A-Z]{2}|T1)", country.strip().upper())
        else None
    )
    cleaned_client_kind = sanitize_client_kind(client_kind, mobile=bool(mobile))
    cleaned_app_version = (
        sanitize_app_version(app_version)
        if cleaned_client_kind in ("desktop_app", "desktop_overlay")
        else None
    )
    cleaned_clipboard = None
    if (
        item_clipboard is not None
        and not _excluded_item_copy(detail)
        and (
            category == "item_error"
            or (category == "server_error" and code == "engine_internal_error")
            or (category == "client_error" and code == "equip_failed")
        )
    ):
        cleaned_clipboard = sanitize_item_clipboard_for_log(item_clipboard)
    # 최대 행 수를 넘겨 지우는 행에도 클립보드가 있을 수 있다.
    db.execute("PRAGMA secure_delete=ON")
    db.execute(
        """INSERT INTO error_logs (
               occurred_at, level, category, code, status_code, method, path,
               game, feature, country, mobile, client_kind, app_version,
               session_id, message, detail_json, item_clipboard
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            stamp,
            level,
            category,
            sanitize_code(code),
            int(status_code) if status_code is not None else None,
            cleaned_method,
            sanitize_log_path(path),
            game,
            cleaned_feature,
            cleaned_country,
            int(cleaned_client_kind == "mobile"),
            cleaned_client_kind,
            cleaned_app_version,
            sanitize_session_id(session_id),
            sanitize_message(message),
            sanitize_detail(detail, item_clipboard=cleaned_clipboard),
            cleaned_clipboard,
        ),
    )
    db.execute(
        """DELETE FROM error_logs
           WHERE id < COALESCE(
               (SELECT id FROM error_logs ORDER BY id DESC LIMIT 1 OFFSET ?),
               -1
           )""",
        (_MAX_ERROR_LOG_ROWS - 1,),
    )


def query_error_log_counts_24h(
    db: sqlite3.Connection, now: float
) -> dict[str, int]:
    """관리자 상단 탭 배지 표시용 최근 24시간 에러·이상 건수를 반환한다."""
    row = db.execute(
        """SELECT COUNT(*) AS total24h,
                  COUNT(*) FILTER (WHERE category = 'server_error') AS serverErrors24h,
                  COUNT(*) FILTER (WHERE category = 'item_error') AS itemErrors24h,
                  COUNT(*) FILTER (WHERE category = 'import_anomaly') AS importAnomalies24h,
                  COUNT(*) FILTER (WHERE category = 'client_error') AS clientErrors24h,
                  COUNT(*) FILTER (WHERE category = 'bot_probe') AS botProbes24h,
                  COUNT(*) FILTER (WHERE category = 'capacity_busy') AS capacityBusy24h,
                  COUNT(*) FILTER (
                      WHERE client_kind IN ('desktop_overlay', 'desktop_app')
                  ) AS desktop24h
           FROM error_logs
           WHERE occurred_at BETWEEN ? AND ?""",
        (now - 24 * _HOUR, now),
    ).fetchone()
    if row is None:
        return {
            "total24h": 0,
            "serverErrors24h": 0,
            "itemErrors24h": 0,
            "importAnomalies24h": 0,
            "clientErrors24h": 0,
            "botProbes24h": 0,
            "capacityBusy24h": 0,
            "desktop24h": 0,
        }
    return {
        "total24h": int(row["total24h"] or 0),
        "serverErrors24h": int(row["serverErrors24h"] or 0),
        "itemErrors24h": int(row["itemErrors24h"] or 0),
        "importAnomalies24h": int(row["importAnomalies24h"] or 0),
        "clientErrors24h": int(row["clientErrors24h"] or 0),
        "botProbes24h": int(row["botProbes24h"] or 0),
        "capacityBusy24h": int(row["capacityBusy24h"] or 0),
        "desktop24h": int(row["desktop24h"] or 0),
    }


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def query_error_logs(
    db: sqlite3.Connection,
    now: float,
    *,
    category: str = "all",
    level: str = "all",
    game: str = "all",
    client: str = "all",
    hours: int = 24,
    q: str = "",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """실시간 에러·이상 로그의 기간별 요약·시간대 추이·필터 목록을 조회한다."""
    if category not in ("all", *ERROR_CATEGORIES):
        raise ValueError("지원하지 않는 에러 카테고리 필터입니다")
    if level not in ("all", *ERROR_LEVELS):
        raise ValueError("지원하지 않는 심각도 필터입니다")
    if game not in ("all", "poe1", "poe2"):
        raise ValueError("지원하지 않는 게임 필터입니다")
    if client not in CLIENT_FILTERS:
        raise ValueError("지원하지 않는 클라이언트 필터입니다")
    if hours not in ALLOWED_WINDOWS_HOURS:
        raise ValueError("지원하지 않는 조회 기간(hours)입니다")

    bounded_limit = max(1, min(200, int(limit)))
    bounded_offset = max(0, int(offset))
    window_start = now - hours * _HOUR

    # 상단 요약·시간대별 차트·빈발 코드는 기간·게임·클라이언트 필터 기준으로 집계한다.
    base_where = ["occurred_at BETWEEN :start AND :now"]
    base_params: dict[str, Any] = {"start": window_start, "now": now}
    if game != "all":
        base_where.append("game = :game")
        base_params["game"] = game
    if client == "desktop":
        base_where.append("client_kind IN ('desktop_overlay', 'desktop_app')")
    elif client == "mobile":
        base_where.append("(client_kind = 'mobile' OR (client_kind IS NULL AND mobile = 1))")
    elif client == "web":
        base_where.append("(client_kind = 'web' OR (client_kind IS NULL AND mobile = 0))")
    base_sql = " AND ".join(base_where)

    sum_row = db.execute(
        f"""SELECT COUNT(*) AS total,
                   COUNT(*) FILTER (WHERE category = 'server_error') AS serverErrors,
                   COUNT(*) FILTER (WHERE category = 'client_error') AS clientErrors,
                   COUNT(*) FILTER (WHERE category = 'bot_probe') AS botProbes,
                   COUNT(*) FILTER (WHERE category = 'item_error') AS itemErrors,
                   COUNT(*) FILTER (WHERE category = 'import_anomaly') AS importAnomalies,
                   COUNT(*) FILTER (WHERE category = 'capacity_busy') AS capacityBusy
            FROM error_logs
            WHERE {base_sql}""",
        base_params,
    ).fetchone()

    top_rows = db.execute(
        f"""SELECT COALESCE(code, '(none)') AS code, COUNT(*) AS cnt
            FROM error_logs
            WHERE {base_sql}
            GROUP BY COALESCE(code, '(none)')
            ORDER BY cnt DESC, code ASC
            LIMIT 8""",
        base_params,
    ).fetchall()

    chart_window_start = max(window_start, now - min(hours, 48) * _HOUR)
    end_bucket = (floor(now) // _HOUR) * _HOUR
    # 이동 기간(window_start)의 첫 부분 시간까지 포함해 요약 건수와 차트 합계가 어긋나지 않게 한다.
    start_bucket = (floor(chart_window_start) // _HOUR) * _HOUR
    hourly_rows = db.execute(
        f"""SELECT CAST(occurred_at / :hour AS INTEGER) * :hour AS bucket,
                   COUNT(*) FILTER (WHERE level = 'error') AS errors,
                   COUNT(*) FILTER (WHERE level = 'warn' AND category != 'import_anomaly') AS warnings,
                   COUNT(*) FILTER (WHERE category = 'import_anomaly') AS anomalies
            FROM error_logs
            WHERE {base_sql} AND occurred_at >= :chart_start
            GROUP BY bucket""",
        {**base_params, "hour": _HOUR, "chart_start": chart_window_start},
    ).fetchall()
    hourly_map = {
        int(row["bucket"]): {
            "errors": int(row["errors"] or 0),
            "warnings": int(row["warnings"] or 0),
            "anomalies": int(row["anomalies"] or 0),
        }
        for row in hourly_rows
    }
    hourly = [
        {
            "hour": _iso_utc(bucket),
            **hourly_map.get(bucket, {"errors": 0, "warnings": 0, "anomalies": 0}),
        }
        for bucket in range(start_bucket, end_bucket + 1, _HOUR)
    ]

    # 목록 조회는 카테고리·심각도·검색어 필터까지 적용한다.
    list_where = list(base_where)
    list_params = dict(base_params)
    # 정리 작업 전이라도 만료된 미해석 줄이 검색 결과 건수나 본문에 드러나지 않게 한다.
    list_params["clipboard_cutoff"] = now - ITEM_CLIPBOARD_RETENTION_SECONDS
    visible_detail = """CASE
        WHEN occurred_at > :clipboard_cutoff THEN detail_json
        WHEN json_valid(detail_json) THEN json_remove(detail_json, '$.unresolvedLines')
    END"""
    if category != "all":
        list_where.append("category = :category")
        list_params["category"] = category
    if level != "all":
        list_where.append("level = :level")
        list_params["level"] = level
    search = q.strip()
    if search:
        list_params["q"] = f"%{_escape_like(search.lower())}%"
        list_where.append(
            "("
            "LOWER(COALESCE(code, '')) LIKE :q ESCAPE '\\' OR "
            "LOWER(message) LIKE :q ESCAPE '\\' OR "
            "LOWER(COALESCE(path, '')) LIKE :q ESCAPE '\\' OR "
            "LOWER(COALESCE(session_id, '')) LIKE :q ESCAPE '\\' OR "
            f"LOWER(COALESCE({visible_detail}, '')) LIKE :q ESCAPE '\\'"
            ")"
        )
    list_sql = " AND ".join(list_where)

    filtered_total = int(
        db.execute(
            f"SELECT COUNT(*) FROM error_logs WHERE {list_sql}", list_params
        ).fetchone()[0]
    )
    rows = db.execute(
        f"""SELECT id, occurred_at, level, category, code, status_code, method, path,
                   game, feature, country, mobile, client_kind, app_version,
                   session_id, message, {visible_detail} AS detail_json,
                   CASE WHEN occurred_at > :clipboard_cutoff THEN item_clipboard END AS item_clipboard
            FROM error_logs
            WHERE {list_sql}
            ORDER BY occurred_at DESC, id DESC
            LIMIT :limit OFFSET :offset""",
        {**list_params, "limit": bounded_limit, "offset": bounded_offset},
    ).fetchall()

    items: list[dict[str, Any]] = []
    for row in rows:
        detail_obj: dict[str, Any] | None = None
        if row["detail_json"]:
            try:
                parsed = json.loads(row["detail_json"])
                if isinstance(parsed, dict):
                    detail_obj = parsed
            except ValueError:
                detail_obj = None
        row_client_kind = row["client_kind"] or ("mobile" if row["mobile"] else "web")
        items.append(
            {
                "id": int(row["id"]),
                "occurredAt": _iso_utc(row["occurred_at"]),
                "level": row["level"],
                "category": row["category"],
                "code": row["code"],
                "statusCode": row["status_code"],
                "method": row["method"],
                "path": row["path"],
                "game": row["game"],
                "feature": row["feature"],
                "country": row["country"],
                "mobile": bool(row["mobile"]),
                "clientKind": row_client_kind,
                "appVersion": row["app_version"],
                "sessionId": row["session_id"],
                "message": row["message"],
                "detail": detail_obj,
                "itemClipboard": row["item_clipboard"],
            }
        )

    return {
        "summary": {
            "windowHours": hours,
            "total": int(sum_row["total"] or 0) if sum_row else 0,
            "serverErrors": int(sum_row["serverErrors"] or 0) if sum_row else 0,
            "clientErrors": int(sum_row["clientErrors"] or 0) if sum_row else 0,
            "botProbes": int(sum_row["botProbes"] or 0) if sum_row else 0,
            "itemErrors": int(sum_row["itemErrors"] or 0) if sum_row else 0,
            "importAnomalies": int(sum_row["importAnomalies"] or 0) if sum_row else 0,
            "capacityBusy": int(sum_row["capacityBusy"] or 0) if sum_row else 0,
            "topCodes": [
                {"code": row["code"], "count": int(row["cnt"])} for row in top_rows
            ],
            "hourly": hourly,
        },
        "items": items,
        "total": filtered_total,
        "limit": bounded_limit,
        "offset": bounded_offset,
    }


def _dropped_item_excerpt(raw_text: str) -> str:
    """누락 원인을 가릴 수 있게 아이템 본문 앞부분을 남긴다(Unique ID 제외, 12줄·600자 이내)."""
    lines = [
        line.strip()
        for line in raw_text.splitlines()
        if line.strip() and not line.strip().startswith("Unique ID:")
    ]
    return " | ".join(lines[:12])[:600]


@dataclass(frozen=True)
class _XmlItemsSummary:
    """XML에서 파싱한 아이템 목록·슬롯·주얼 소켓 위치 요약."""

    count: int
    item_map: dict[str, str]
    item_sigs: dict[str, tuple[str, ...]]
    slot_headers: dict[str, str]
    slot_item_ids: dict[str, str]
    active_jewel_headers: dict[str, str]
    active_jewel_ids: dict[str, str]
    item_locations: dict[str, str]
    has_uid: bool
    parsed_ok: bool


_EMPTY_XML_SUMMARY = _XmlItemsSummary(
    count=0,
    item_map={},
    item_sigs={},
    slot_headers={},
    slot_item_ids={},
    active_jewel_headers={},
    active_jewel_ids={},
    item_locations={},
    has_uid=False,
    parsed_ok=False,
)


def _item_signature(raw_text: str) -> tuple[str, ...]:
    """아이템 ID 재번호와 무관하게 동일 아이템을 대조하기 위한 앞 3줄 서명을 만든다."""
    lines = [
        " ".join(line.strip().lower().split())
        for line in raw_text.splitlines()
        if line.strip() and not line.strip().startswith("Unique ID:")
    ]
    return tuple(lines[:3])


def _parse_xml_items_summary(xml_text: str | None) -> _XmlItemsSummary:
    """XML에서 전체 아이템 수, 활성 슬롯·패시브 트리 주얼·비활성 세트 위치 및 파싱 성공 여부를 추출한다."""
    if not isinstance(xml_text, str) or not xml_text.strip():
        return _EMPTY_XML_SUMMARY
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return _EMPTY_XML_SUMMARY
    items_el = root.find("Items")
    if items_el is None:
        return _EMPTY_XML_SUMMARY
    all_items = items_el.findall("Item")
    has_uid = any("Unique ID:" in (it.text or "") for it in all_items)
    item_map: dict[str, str] = {}
    item_sigs: dict[str, tuple[str, ...]] = {}
    for it in all_items:
        iid = it.attrib.get("id")
        if iid:
            key = str(iid)
            raw_text = it.text or ""
            item_map[key] = _dropped_item_excerpt(raw_text)
            item_sigs[key] = _item_signature(raw_text)

    active_set_id = items_el.attrib.get("activeItemSet") or "1"
    item_sets = items_el.findall("ItemSet")
    active_set = next(
        (iset for iset in item_sets if iset.attrib.get("id") == active_set_id),
        items_el.find("ItemSet"),
    )
    slot_headers: dict[str, str] = {}
    slot_item_ids: dict[str, str] = {}
    item_locations: dict[str, str] = {}

    active_slot_elements = (
        active_set.findall("Slot") if active_set is not None else items_el.findall("Slot")
    )
    for sl in active_slot_elements:
        sname = sl.attrib.get("name", "")
        iid = sl.attrib.get("itemId", "0")
        if sname and iid and iid != "0" and iid in item_map:
            slot_headers[sname] = item_map[iid]
            slot_item_ids[sname] = iid
            item_locations.setdefault(iid, sname)

    # 패시브 트리 주얼 소켓(<Tree><Spec><Sockets><Socket>) 위치 추적
    active_jewel_headers: dict[str, str] = {}
    active_jewel_ids: dict[str, str] = {}
    tree_el = root.find("Tree")
    if tree_el is not None:
        specs = tree_el.findall("Spec")
        try:
            active_spec_idx = int(tree_el.attrib.get("activeSpec") or "1")
        except ValueError:
            active_spec_idx = 1
        # 활성 Spec을 먼저 기록해 활성 주얼 위치가 우선 표시되도록 한다.
        ordered_specs = [
            (idx, spec)
            for idx, spec in enumerate(specs, start=1)
            if idx == active_spec_idx
        ] + [
            (idx, spec)
            for idx, spec in enumerate(specs, start=1)
            if idx != active_spec_idx
        ]
        for idx, spec in ordered_specs:
            sockets_el = spec.find("Sockets")
            if sockets_el is None:
                continue
            for sock in sockets_el.findall("Socket"):
                node_id = sock.attrib.get("nodeId", "")
                iid = sock.attrib.get("itemId", "0")
                if not node_id or not iid or iid == "0" or iid not in item_map:
                    continue
                if idx == active_spec_idx:
                    label = f"Jewel {node_id}"
                    active_jewel_headers[label] = item_map[iid]
                    active_jewel_ids[label] = iid
                    item_locations.setdefault(iid, label)
                else:
                    item_locations.setdefault(iid, f"Spec {idx} Jewel {node_id}")

    # 비활성 ItemSet의 슬롯 및 미장착 아이템 위치 추적
    for iset in item_sets:
        if iset is active_set:
            continue
        set_id = iset.attrib.get("id") or "?"
        for sl in iset.findall("Slot"):
            sname = sl.attrib.get("name", "")
            iid = sl.attrib.get("itemId", "0")
            if sname and iid and iid != "0" and iid in item_map:
                item_locations.setdefault(iid, f"ItemSet {set_id}:{sname}")

    for iid in item_map:
        item_locations.setdefault(iid, "Unequipped")

    return _XmlItemsSummary(
        count=len(all_items),
        item_map=item_map,
        item_sigs=item_sigs,
        slot_headers=slot_headers,
        slot_item_ids=slot_item_ids,
        active_jewel_headers=active_jewel_headers,
        active_jewel_ids=active_jewel_ids,
        item_locations=item_locations,
        has_uid=has_uid,
        parsed_ok=True,
    )


_UNRESOLVED_RUNE_WARNING_RE = re.compile(
    r"^(.+?)\s+has an unknown rune base\. The item is saved but excluded from calculations\.$"
)


def _extract_unresolved_rune_slots(state: Mapping[str, Any]) -> set[str]:
    """poe2_unresolved_items가 XML에 보존한 미인식 룬 베이스 슬롯명을 경고 목록에서 추출한다."""
    warnings = state.get("warnings")
    lines: list[str] = []
    if isinstance(warnings, Mapping):
        for bucket in ("blocking", "advice"):
            vals = warnings.get(bucket)
            if isinstance(vals, list):
                lines.extend(v for v in vals if isinstance(v, str))
    elif isinstance(warnings, list):
        lines.extend(v for v in warnings if isinstance(v, str))
    slots: set[str] = set()
    for line in lines:
        matched = _UNRESOLVED_RUNE_WARNING_RE.match(line.strip())
        if matched:
            slots.add(matched.group(1))
    return slots


def _find_unaccounted_dropped_ids(
    raw: _XmlItemsSummary,
    saved: _XmlItemsSummary,
    accounted_raw_ids: set[str],
) -> list[str]:
    """원본 XML에는 있었으나 저장 XML에서 사라진 아이템 ID를 주얼·비활성 세트·미장착 포함해 찾는다."""
    saved_sig_counts: Counter[tuple[str, ...]] = Counter(saved.item_sigs.values())
    matched_raw_ids: set[str] = set()

    # 1차: 동일 ID이면서 서명도 같은 생존 아이템을 먼저 차감한다.
    for iid, sig in raw.item_sigs.items():
        if iid in saved.item_sigs and saved.item_sigs[iid] == sig and saved_sig_counts[sig] > 0:
            saved_sig_counts[sig] -= 1
            matched_raw_ids.add(iid)

    # 2차: ID가 재번호된 생존 아이템을 서명 멀티셋으로 차감하고, 남는 항목을 누락으로 판별한다.
    missing_ids: list[str] = []
    for iid, sig in raw.item_sigs.items():
        if iid in matched_raw_ids:
            continue
        if saved_sig_counts[sig] > 0:
            saved_sig_counts[sig] -= 1
            matched_raw_ids.add(iid)
        elif iid not in accounted_raw_ids:
            missing_ids.append(iid)

    # 3차 보강: PoB 저장 과정에서 텍스트가 정규화되어 서명이 달라졌으나 총 개수가 줄어든 경우 ID 차집합으로 보충한다.
    needed = max(0, (raw.count - saved.count) - len(accounted_raw_ids))
    if len(missing_ids) < needed:
        seen = set(missing_ids) | accounted_raw_ids
        for iid in raw.item_map:
            if iid not in seen and iid not in saved.item_map:
                missing_ids.append(iid)
                seen.add(iid)
                if len(missing_ids) >= needed:
                    break
    return missing_ids


def _extract_skill_groups(state: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    skills = state.get("skills")
    if isinstance(skills, Mapping):
        groups = skills.get("groups")
        return list(groups) if isinstance(groups, list) else []
    if isinstance(skills, list):
        return list(skills)
    return []


def _format_slot_item_label(item: Mapping[str, Any] | None) -> str | None:
    if not isinstance(item, Mapping):
        return None
    name = item.get("name") or item.get("title") or item.get("baseName")
    base = item.get("baseName")
    item_type = item.get("type")
    parts = [str(p) for p in (name, base) if p]
    deduped = list(dict.fromkeys(parts))
    label = " / ".join(deduped) if deduped else "(item)"
    if item_type:
        return f"{label} [{item_type}]"
    return label


MAIN_HAND_SLOT_BY_SET = {1: "Weapon 1", 2: "Weapon 1 Swap", 3: "Weapon 1 Set 3"}
OFF_HAND_SLOT_BY_SET = {1: "Weapon 2", 2: "Weapon 2 Swap", 3: "Weapon 2 Set 3"}
_MAIN_HAND_SLOT_BY_SET = MAIN_HAND_SLOT_BY_SET
_ALL_WEAPON_SLOTS = (
    "Weapon 1",
    "Weapon 2",
    "Weapon 1 Swap",
    "Weapon 2 Swap",
    "Weapon 1 Set 3",
    "Weapon 2 Set 3",
)


def resolve_calculation_weapon_set(summary_map: Mapping[str, Any] | None) -> int:
    """빌드 요약에서 주 스킬 계산에 실제 쓰이는 무기 세트 번호(1~3)를 안전하게 추출한다."""
    if not isinstance(summary_map, Mapping):
        return 1
    for key in ("calculationWeaponSet", "activeWeaponSet"):
        val = summary_map.get(key)
        if type(val) is int and val in MAIN_HAND_SLOT_BY_SET:
            return val
    return 1


def main_hand_slot_for_weapon_set(weapon_set: Any) -> str:
    """무기 세트 번호(1~3)에 대응하는 주무기 슬롯명을 반환한다."""
    if type(weapon_set) is int and weapon_set in MAIN_HAND_SLOT_BY_SET:
        return MAIN_HAND_SLOT_BY_SET[weapon_set]
    return "Weapon 1"


def off_hand_slot_for_weapon_set(weapon_set: Any) -> str:
    """무기 세트 번호(1~3)에 대응하는 보조무기 슬롯명을 반환한다."""
    if type(weapon_set) is int and weapon_set in OFF_HAND_SLOT_BY_SET:
        return OFF_HAND_SLOT_BY_SET[weapon_set]
    return "Weapon 2"


def _analyze_weapon_slots(
    state: Mapping[str, Any],
    slot_items: Mapping[str, Mapping[str, Any] | None],
    summary_map: Mapping[str, Any],
) -> dict[str, Any]:
    """계산 무기 세트 기준으로 주무기·보조무기·타 세트 무기·주무기 소켓 스킬을 일관되게 분석한다."""
    calc_weapon_set = resolve_calculation_weapon_set(summary_map)
    calc_main_hand = main_hand_slot_for_weapon_set(calc_weapon_set)
    calc_off_hand = off_hand_slot_for_weapon_set(calc_weapon_set)

    main_skill_state = state.get("mainSkill")
    main_skill_name = (
        str(main_skill_state.get("name") or "").strip()
        if isinstance(main_skill_state, Mapping)
        else ""
    )
    main_skill_disabled = (
        isinstance(main_skill_state, Mapping)
        and main_skill_state.get("disabled") is True
    )

    offhand_label = _format_slot_item_label(slot_items.get(calc_off_hand))
    other_weapons = {
        sname: _format_slot_item_label(slot_items.get(sname))
        for sname in _ALL_WEAPON_SLOTS
        if sname not in (calc_main_hand, calc_off_hand)
        and slot_items.get(sname) is not None
    }

    weapon1_skills: list[str] = []
    for group in _extract_skill_groups(state):
        if group.get("slot") != calc_main_hand or group.get("enabled") is False:
            continue
        gems = group.get("gems")
        if not isinstance(gems, list):
            continue
        names = [
            str(g.get("name"))
            for g in gems
            if isinstance(g, Mapping) and g.get("name")
        ]
        if not names:
            continue
        # PoB2가 비무장·보조무기 조합에서 자동 생성하는 단독 기본 공격(예: Dagger Stab)은
        # 실제 주 스킬·보조 젬 연결·FullDPS 포함이 아닌 경우 주무기 스킬 누락 근거에서 제외한다.
        if (
            group.get("source") == "Default Attack"
            and len(gems) <= 1
            and not group.get("includeInFullDPS")
            and (not main_skill_name or main_skill_name not in names)
        ):
            continue
        weapon1_skills.append(", ".join(names[:3]))

    # 주 스킬이 실제로 계산되는 무기 세트의 주무기가 차 있으면 Weapon 1(I 세트)이 비어도 누락으로 보지 않는다.
    if calc_main_hand in slot_items:
        calc_main_empty = slot_items[calc_main_hand] is None and (
            calc_main_hand == "Weapon 1" or slot_items.get("Weapon 1") is None
        )
    else:
        calc_main_empty = "Weapon 1" in slot_items and slot_items["Weapon 1"] is None

    return {
        "calc_weapon_set": calc_weapon_set,
        "calc_main_hand": calc_main_hand,
        "calc_off_hand": calc_off_hand,
        "calc_main_empty": calc_main_empty,
        "offhand_label": offhand_label,
        "other_weapons": other_weapons,
        "weapon1_skills": weapon1_skills,
        "main_skill_disabled": main_skill_disabled,
    }


def detect_import_anomalies(
    *,
    raw_xml: str | None,
    saved_xml: str | None,
    state: Mapping[str, Any],
    source_provider: str | None = None,
) -> list[dict[str, Any]]:
    """빌드 가져오기 직후 아이템 드랍·주무기 누락·주 스킬 비활성 이상 여부를 판별한다."""
    slots = state.get("slots")
    if not isinstance(slots, list):
        return []
    slot_items: dict[str, Mapping[str, Any] | None] = {}
    equipped_count = 0
    for slot in slots:
        if not isinstance(slot, Mapping):
            continue
        name = str(slot.get("name") or "")
        item = slot.get("item")
        item_map = item if isinstance(item, Mapping) else None
        if name:
            slot_items[name] = item_map
        if item_map is not None and slot.get("kind") != "jewel":
            equipped_count += 1

    raw_summary = _parse_xml_items_summary(raw_xml)
    saved_summary = _parse_xml_items_summary(saved_xml)
    from_char_import = raw_summary.has_uid or saved_summary.has_uid

    summary = state.get("summary")
    summary_map = summary if isinstance(summary, Mapping) else {}
    class_name = str(summary_map.get("className") or "")
    asc_name = str(summary_map.get("ascendClassName") or "None")
    level = summary_map.get("level")

    weapon_info = _analyze_weapon_slots(state, slot_items, summary_map)
    calc_weapon_set = weapon_info["calc_weapon_set"]
    calc_main_hand = weapon_info["calc_main_hand"]
    calc_main_empty = weapon_info["calc_main_empty"]
    main_skill_disabled = weapon_info["main_skill_disabled"]
    weapon2_label = weapon_info["offhand_label"]
    other_weapons = weapon_info["other_weapons"]
    weapon1_skills = weapon_info["weapon1_skills"]

    anomalies: list[dict[str, Any]] = []

    # 1) 원본 XML에 존재하던 슬롯·주얼·비활성 세트 아이템이 로드 과정에서 누락되거나 XML에만 보존된 경우
    # saved_xml이 없거나 파싱 불가한 경우(0건 환산)에는 개수 비교로 오탐하지 않는다.
    unresolved_rune_slots = _extract_unresolved_rune_slots(state)
    permanent_dropped: list[dict[str, Any]] = []
    preserved_dropped: list[dict[str, Any]] = []
    accounted_raw_ids: set[str] = set()

    for sname, header in raw_summary.slot_headers.items():
        if sname in slot_items and slot_items[sname] is None:
            iid = raw_summary.slot_item_ids.get(sname)
            if iid:
                accounted_raw_ids.add(iid)
            # poe2_unresolved_items가 XML에 원본 아이템과 슬롯 연결을 보존한 경우 영구 유실과 구분한다.
            is_preserved = (sname in unresolved_rune_slots) or (
                saved_summary.parsed_ok and sname in saved_summary.slot_headers
            )
            if is_preserved:
                preserved_dropped.append(
                    {"slot": sname, "item": header, "preservedInXml": True}
                )
            else:
                permanent_dropped.append({"slot": sname, "item": header})

    for jname, header in raw_summary.active_jewel_headers.items():
        if jname in slot_items and slot_items[jname] is None:
            iid = raw_summary.active_jewel_ids.get(jname)
            if iid:
                accounted_raw_ids.add(iid)
            permanent_dropped.append({"slot": jname, "item": header})

    count_dropped = (
        raw_summary.parsed_ok
        and saved_summary.parsed_ok
        and raw_summary.count > 0
        and saved_summary.count < raw_summary.count
    )
    if count_dropped:
        for iid in _find_unaccounted_dropped_ids(
            raw_summary, saved_summary, accounted_raw_ids
        ):
            permanent_dropped.append(
                {
                    "slot": raw_summary.item_locations.get(iid, f"Item #{iid}"),
                    "item": raw_summary.item_map[iid],
                }
            )

    dropped_items = permanent_dropped + preserved_dropped
    if dropped_items or count_dropped:
        preserved_only = (
            bool(preserved_dropped) and not permanent_dropped and not count_dropped
        )
        permanent_drop_n = (
            max(len(permanent_dropped), raw_summary.count - saved_summary.count)
            if count_dropped
            else len(permanent_dropped)
        )
        if preserved_only:
            drop_msg = (
                f"XML 로드 중 아이템 {len(preserved_dropped)}개 계산 미적용(XML 보존)"
                + f" ({', '.join(d['slot'] for d in preserved_dropped[:3])})"
            )
        else:
            drop_msg = (
                f"XML 로드 중 아이템 {permanent_drop_n}개 누락/미인식"
                + (
                    f" ({', '.join(d['slot'] for d in dropped_items[:3])})"
                    if dropped_items
                    else ""
                )
            )
        anomalies.append(
            {
                "code": "xml_item_dropped",
                "message": drop_msg,
                "detail": {
                    "className": class_name,
                    "ascendancy": asc_name,
                    "level": level,
                    "rawItemCount": raw_summary.count,
                    "savedItemCount": (
                        saved_summary.count if saved_summary.parsed_ok else None
                    ),
                    "droppedItems": dropped_items[:6],
                    "preservedInXml": preserved_only,
                    "preservedCount": len(preserved_dropped),
                    "permanentlyDroppedCount": permanent_drop_n,
                    "fromCharImport": from_char_import,
                    "sourceProvider": source_provider,
                },
            }
        )

    # 2) 장비 5개 이상 보유 빌드에서 계산에 쓰는 세트의 주무기가 비어 있는 경우
    if equipped_count >= 5 and calc_main_empty:
        if weapon1_skills:
            w1_code = "weapon1_missing_with_skill"
            w1_msg = (
                f"주무기({calc_main_hand}) 누락 — 스킬({weapon1_skills[0]})은 존재 "
                f"[{class_name}/{asc_name}]"
            )
        elif weapon2_label:
            w1_code = "weapon1_missing_with_offhand"
            w1_msg = (
                f"주무기({calc_main_hand}) 누락 — 보조무기({weapon2_label})만 장착 "
                f"[{class_name}/{asc_name}]"
            )
        else:
            w1_code = "weapon1_missing_all_empty"
            w1_msg = (
                f"주무기({calc_main_hand}) 누락 — 장비 {equipped_count}칸 장착 중 주무기 비어 있음 "
                f"[{class_name}/{asc_name}]"
            )
        anomalies.append(
            {
                "code": w1_code,
                "message": w1_msg,
                "detail": {
                    "className": class_name,
                    "ascendancy": asc_name,
                    "level": level,
                    "equippedCount": equipped_count,
                    "weapon2": weapon2_label,
                    "otherWeapons": other_weapons,
                    "weapon1Skills": weapon1_skills[:4],
                    "calculationWeaponSet": calc_weapon_set,
                    "mainSkillDisabled": main_skill_disabled,
                    "fromCharImport": from_char_import,
                    "sourceProvider": source_provider,
                },
            }
        )

    # 3) 장비가 갖춰진 빌드의 주 스킬이 무기 미장착·요구치 등 사유로 비활성화된 경우
    main_skill = state.get("mainSkill")
    if (
        equipped_count >= 5
        and isinstance(main_skill, Mapping)
        and main_skill.get("disabled") is True
        and isinstance(main_skill.get("disableReason"), str)
        and main_skill.get("disableReason", "").strip()
    ):
        sk_name = str(main_skill.get("name") or "(Unknown)")
        reason = str(main_skill.get("disableReason")).strip()
        anomalies.append(
            {
                "code": "main_skill_disabled",
                "message": f"주 스킬 비활성화: {sk_name} ({reason})",
                "detail": {
                    "className": class_name,
                    "ascendancy": asc_name,
                    "level": level,
                    "skillName": sk_name,
                    "disableReason": reason,
                    "weapon1Empty": calc_main_empty,
                    "fromCharImport": from_char_import,
                    "sourceProvider": source_provider,
                },
            }
        )

    return anomalies


class EmptyWeaponSwapTracker:
    """주무기가 빈 상태에서 10분 내 무기 세트를 반복 전환(3회+)하는 사용자를 경량 감지한다."""

    def __init__(self, *, window_sec: float = 600.0, max_sessions: int = 512) -> None:
        self._window_sec = window_sec
        self._max_sessions = max_sessions
        self._lock = Lock()
        self._entries: OrderedDict[str, tuple[list[float], float | None]] = (
            OrderedDict()
        )

    def record_toggle(
        self, session_id: str, now: float | None = None
    ) -> int | None:
        """전환 시각을 기록하고 현재 윈도우에서 3회 도달 시 최초 1회 횟수(3)를 반환한다."""
        if not session_id:
            return None
        stamp = time.time() if now is None else now
        cutoff = stamp - self._window_sec
        with self._lock:
            times, last_alerted = self._entries.get(session_id, ([], None))
            times = [t for t in times if t >= cutoff]
            times.append(stamp)
            if last_alerted is not None and last_alerted < cutoff:
                last_alerted = None
            emit = None
            if len(times) >= 3 and last_alerted is None:
                last_alerted = stamp
                emit = len(times)
            self._entries[session_id] = (times, last_alerted)
            self._entries.move_to_end(session_id)
            while len(self._entries) > self._max_sessions:
                self._entries.popitem(last=False)
            return emit


def _xml_weapon_set(xml_text: str) -> str | None:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    items_el = root.find("Items")
    if items_el is None:
        return None
    active_set_id = items_el.attrib.get("activeItemSet") or "1"
    iset = next(
        (
            cand
            for cand in items_el.findall("ItemSet")
            if cand.attrib.get("id") == active_set_id
        ),
        items_el.find("ItemSet"),
    )
    if iset is None:
        return None
    explicit_ws = (
        iset.attrib.get("weaponSet")
        or iset.attrib.get("activeWeaponSet")
        or items_el.attrib.get("weaponSet")
        or items_el.attrib.get("activeWeaponSet")
    )
    if explicit_ws in ("1", "2", "3"):
        return explicit_ws
    if (
        iset.attrib.get("useThirdWeaponSet") == "true"
        or items_el.attrib.get("useThirdWeaponSet") == "true"
    ):
        return "3"
    if (
        iset.attrib.get("useSecondWeaponSet") == "true"
        or items_el.attrib.get("useSecondWeaponSet") == "true"
    ):
        return "2"
    return "1"


def snapshot_forensics(blob: bytes | None) -> tuple[bool, int]:
    """이상 세션의 snapshot에서 캐릭터 가져오기 여부와 무기 세트 반복 전환 횟수를 추출한다."""
    if not blob:
        return False, 0
    try:
        obj = json.loads(zlib.decompress(blob).decode("utf-8"))
    except (OSError, EOFError, zlib.error, UnicodeDecodeError, ValueError):
        return False, 0
    xml_text = obj.get("xml") if isinstance(obj, dict) else None
    from_char_import = isinstance(xml_text, str) and "Unique ID:" in xml_text
    history = obj.get("history") if isinstance(obj, dict) else None
    past = history.get("past") if isinstance(history, dict) else None
    switches = 0
    if isinstance(past, list):
        # history.past[idx]는 해당 action 적용 직전 XML이므로, 바로 다음 스텝(없으면 현재 XML)과 비교해
        # 중간 preset 전환 등이 character.patch 전환으로 오합산되지 않게 한다.
        for idx, entry in enumerate(past):
            if not (isinstance(entry, dict) and entry.get("action") == "character.patch"):
                continue
            before_xml = entry.get("xml")
            if not isinstance(before_xml, str):
                continue
            after_xml: Any = None
            if idx + 1 < len(past):
                nxt = past[idx + 1]
                if isinstance(nxt, dict):
                    after_xml = nxt.get("xml")
            else:
                after_xml = xml_text
            if not isinstance(after_xml, str):
                continue
            ws_before = _xml_weapon_set(before_xml)
            ws_after = _xml_weapon_set(after_xml)
            if ws_before is not None and ws_after is not None and ws_before != ws_after:
                switches += 1
    return from_char_import, switches


def audit_session_rows_for_anomalies(
    rows: Iterable[Mapping[str, Any]],
    *,
    fetch_snapshot: Callable[[str], bytes | None],
    now: float | None = None,
) -> dict[str, Any]:
    """최근 저장된 세션의 state_gzip·snapshot을 스캔해 주무기 누락·스킬 비활성 집계를 만든다."""
    stamp = time.time() if now is None else now
    scanned = 0
    analyzed = 0
    missing_state_count = 0
    corrupt_state_count = 0
    with_equipment = 0
    anomaly_count = 0
    weapon1_empty_count = 0
    main_skill_disabled_count = 0
    class_totals: Counter[str] = Counter()
    class_empty: Counter[str] = Counter()
    anomaly_items: list[dict[str, Any]] = []

    for row in rows:
        scanned += 1
        st_gz = row.get("state_gzip")
        if not st_gz:
            missing_state_count += 1
            continue
        try:
            state = json.loads(gzip.decompress(bytes(st_gz)).decode("utf-8"))
        except (OSError, EOFError, zlib.error, UnicodeDecodeError, ValueError):
            corrupt_state_count += 1
            continue
        if not isinstance(state, dict):
            corrupt_state_count += 1
            continue
        slots = state.get("slots")
        if not isinstance(slots, list):
            corrupt_state_count += 1
            continue
        analyzed += 1

        slot_items: dict[str, Mapping[str, Any] | None] = {}
        equipped_count = 0
        for slot in slots:
            if not isinstance(slot, Mapping):
                continue
            sname = str(slot.get("name") or "")
            item = slot.get("item")
            item_map = item if isinstance(item, Mapping) else None
            if sname:
                slot_items[sname] = item_map
            if item_map is not None and slot.get("kind") != "jewel":
                equipped_count += 1

        if equipped_count < 5:
            continue
        with_equipment += 1

        summary_map = state.get("summary")
        if not isinstance(summary_map, Mapping):
            raw_sum = row.get("summary")
            summary_map = json.loads(raw_sum) if isinstance(raw_sum, str) else {}
        class_name = str(summary_map.get("className") or "Unknown")
        asc_name = str(summary_map.get("ascendClassName") or "None")
        level = summary_map.get("level")
        class_key = (
            f"{class_name}/{asc_name}"
            if asc_name and asc_name != "None"
            else class_name
        )
        class_totals[class_key] += 1

        anomaly_codes: list[str] = []
        weapon_info = _analyze_weapon_slots(state, slot_items, summary_map)
        calc_weapon_set = weapon_info["calc_weapon_set"]
        weapon2_label = weapon_info["offhand_label"]
        other_weapons = weapon_info["other_weapons"]
        weapon1_skills = weapon_info["weapon1_skills"]
        weapon1_empty = weapon_info["calc_main_empty"]

        if weapon1_empty:
            weapon1_empty_count += 1
            class_empty[class_key] += 1
            if weapon1_skills:
                anomaly_codes.append("weapon1_missing_with_skill")
            elif weapon2_label:
                anomaly_codes.append("weapon1_missing_with_offhand")
            else:
                anomaly_codes.append("weapon1_missing_all_empty")

        main_skill = state.get("mainSkill")
        disabled_skill: str | None = None
        if (
            isinstance(main_skill, Mapping)
            and main_skill.get("disabled") is True
            and isinstance(main_skill.get("disableReason"), str)
            and main_skill.get("disableReason", "").strip()
        ):
            main_skill_disabled_count += 1
            anomaly_codes.append("main_skill_disabled")
            disabled_skill = (
                f"{main_skill.get('name') or '(Unknown)'}: "
                f"{str(main_skill.get('disableReason')).strip()}"
            )

        if not anomaly_codes:
            continue

        anomaly_count += 1
        sid = str(row.get("session_id") or "")
        from_char_import, weapon_switches = (
            snapshot_forensics(fetch_snapshot(sid)) if sid else (False, 0)
        )
        # 계산 무기 세트의 주무기가 실제로 비어 있는 상태에서만 무기세트 반복 전환 이상으로 분류한다.
        if weapon1_empty and weapon_switches >= 3:
            anomaly_codes.append("weapon_swap_empty_weapon1")

        summary_parts: list[str] = []
        if "weapon1_missing_with_skill" in anomaly_codes:
            summary_parts.append(f"주무기 비어 있음 (스킬: {weapon1_skills[0]})")
        elif "weapon1_missing_with_offhand" in anomaly_codes:
            summary_parts.append(f"주무기 비어 있음 (보조무기: {weapon2_label})")
        elif "weapon1_missing_all_empty" in anomaly_codes:
            summary_parts.append(f"주무기 비어 있음 (장비 {equipped_count}칸)")
        if disabled_skill:
            summary_parts.append(f"스킬 비활성 ({disabled_skill})")
        if weapon1_empty and weapon_switches >= 3:
            summary_parts.append(f"무기세트 {weapon_switches}회 반복 전환")

        if len(anomaly_items) < 60:
            anomaly_items.append(
                {
                    "sessionId": sid,
                    "game": row.get("game"),
                    "createdAt": _iso_utc(row.get("created_at")),
                    "updatedAt": _iso_utc(row.get("updated_at")),
                    "className": class_name,
                    "ascendancy": asc_name,
                    "level": level,
                    "anomalyCodes": anomaly_codes,
                    "summaryText": " · ".join(summary_parts),
                    "weapon2": weapon2_label,
                    "otherWeapons": other_weapons,
                    "weapon1Skills": weapon1_skills[:4],
                    "calculationWeaponSet": calc_weapon_set,
                    "disabledSkill": disabled_skill,
                    "fromCharImport": from_char_import,
                    "weaponSetSwitches": weapon_switches,
                }
            )

    by_class = sorted(
        (
            {
                "characterClass": cls_key,
                "emptyCount": int(cnt),
                "totalCount": int(class_totals[cls_key]),
                "ratioPct": round(100 * cnt / class_totals[cls_key], 1),
            }
            for cls_key, cnt in class_empty.items()
            if class_totals[cls_key] > 0
        ),
        key=lambda item: (-item["emptyCount"], -item["ratioPct"], item["characterClass"]),
    )[:15]

    return {
        "scannedAt": _iso_utc(stamp),
        "scanned": scanned,
        "analyzed": analyzed,
        "missingStateCount": missing_state_count,
        "corruptStateCount": corrupt_state_count,
        "withEquipment": with_equipment,
        "anomalyCount": anomaly_count,
        "weapon1EmptyCount": weapon1_empty_count,
        "mainSkillDisabledCount": main_skill_disabled_count,
        "byClass": by_class,
        "items": anomaly_items,
    }
