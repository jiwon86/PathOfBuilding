"""Local usage counts with a separately keyed visitor identity for each UTC day."""

from __future__ import annotations

import hmac
import os
import re
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from math import floor
from pathlib import Path
from threading import Lock
from typing import Any

from .admin_craft_usage import (
    CraftLabelResolver,
    initialize_craft_usage_schema,
    insert_craft_event,
    prune_craft_usage,
    query_craft_usage_overview,
    validate_craft_event_args,
)
from .admin_db_usage import (
    DbLabelResolver,
    initialize_db_usage_schema,
    insert_db_fetch,
    insert_db_view,
    prune_db_usage,
    query_db_usage_overview,
    validate_db_fetch_args,
    validate_db_view_args,
)
from .admin_engagement import (
    ScreenSample,
    initialize_engagement_schema,
    query_engagement,
)
from .admin_error_logs import (
    ITEM_CLIPBOARD_RETENTION_SECONDS,
    initialize_error_logs_schema,
    insert_error_log,
    prune_error_logs,
    query_error_log_counts_24h,
    query_error_logs as run_error_logs_query,
)
from .sqlite_wal import enable_wal


_HOUR = 3600
_DAY = 24 * _HOUR
_HISTORY_DAYS = 14
_FEATURES = (
    "import",
    "new",
    "recommend",
    "sin_ask",
    "feedback",
    "share_restore",
    "item_compare",
    "item_compare_slots",
    "overlay_compare",
    "overlay_price_check",
    "overlay_craft_upside",
    "overlay_session",
    "desktop_login",
    "desktop_heartbeat",
    "desktop_download",
    "overlay_passive_guide",
    "overlay_build_export",
    "craft_import",
)
_BOT_KINDS = ("pageview", "db_view", "db_fetch", "craft_event")
_COUNTRY_CODE = re.compile(r"^(?:[A-Z]{2}|T1)$")
_DESKTOP_SURFACES = ("overlay", "app")
_DESKTOP_VERSION_RE = re.compile(r"^[0-9A-Za-z._-]{1,32}$")
_COUNTRY_RANK_LIMIT = 30
_COUNTRY_RECENT_LIMIT = 60
_DESKTOP_RECENT_LIMIT = 40
_DESKTOP_VERSION_LIMIT = 12


def _normalize_desktop_meta(
    desktop: bool,
    surface: str | None,
    version: str | None,
) -> tuple[bool, str | None, str | None]:
    """데스크톱 앱 여부·표면('overlay'|'app')·버전을 안전한 형식으로 정규화한다."""
    if not desktop:
        return False, None, None
    clean_surface = (
        surface.strip().lower()
        if isinstance(surface, str) and surface.strip().lower() in _DESKTOP_SURFACES
        else "overlay"
    )
    clean_version = (
        version.strip()
        if isinstance(version, str) and _DESKTOP_VERSION_RE.fullmatch(version.strip())
        else None
    )
    return True, clean_surface, clean_version


def _event_action(feature: str | None, pageview: int | bool) -> str:
    if feature:
        return feature
    if pageview:
        return "pageview"
    return "edit"


def _event_client_kind(
    desktop: int | bool, desktop_surface: str | None, mobile: int | bool
) -> str:
    if desktop:
        return "desktop_app" if desktop_surface == "app" else "desktop_overlay"
    if mobile:
        return "mobile"
    return "web"


def _normalize_country(raw: str | None) -> str | None:
    """ISO 3166-1 alpha-2 국가 코드(또는 Tor 'T1')를 정규화하고 미확인('XX')은 None으로 처리한다."""
    if raw is None:
        return None
    cleaned = raw.strip().upper()
    if not cleaned or cleaned == "XX":
        return None
    if not _COUNTRY_CODE.fullmatch(cleaned):
        raise ValueError("Unknown analytics country")
    return cleaned


def _iso_utc(timestamp: float | None) -> str | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _country_overview(
    db: sqlite3.Connection, now: float, *, today: int
) -> dict[str, Any]:
    """최근 14일 보존 구간 내 국가별 접속 집계(순위·해외 비중·최근 접속 기록)를 생성한다."""
    bounds = {
        "now": now,
        "active": now - 300,
        "today": today,
        "day_ago": now - _DAY,
        "week_ago": now - 7 * _DAY,
        "history_ago": now - _HISTORY_DAYS * _DAY,
    }
    first_row = db.execute(
        "SELECT MIN(occurred_at) FROM events WHERE country IS NOT NULL AND occurred_at <= :now",
        bounds,
    ).fetchone()
    first_observed = _iso_utc(first_row[0] if first_row else None)

    summary_row = dict(
        db.execute(
            """
            SELECT COUNT(DISTINCT country) FILTER (WHERE occurred_at >= :active)
                       AS activeCountries5m,
                   COUNT(DISTINCT country) FILTER (WHERE occurred_at >= :today)
                       AS countriesToday,
                   COUNT(DISTINCT country) FILTER (WHERE occurred_at >= :day_ago)
                       AS countries24h,
                   COUNT(DISTINCT country) FILTER (WHERE occurred_at >= :week_ago)
                       AS countries7d,
                   COUNT(DISTINCT country) AS countries14d,
                   COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :today)
                       AS trackedUvToday,
                   COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago)
                       AS trackedUv24h,
                   COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :week_ago)
                       AS trackedUv7d,
                   COUNT(DISTINCT visitor) AS trackedUv14d,
                   COUNT(DISTINCT visitor) FILTER (
                       WHERE occurred_at >= :day_ago AND country != 'KR'
                   ) AS overseasUv24h,
                   COUNT(DISTINCT visitor) FILTER (
                       WHERE occurred_at >= :week_ago AND country != 'KR'
                   ) AS overseasUv7d
            FROM events
            WHERE country IS NOT NULL
              AND error IS NULL
              AND occurred_at BETWEEN :history_ago AND :now
            """,
            bounds,
        ).fetchone()
    )
    tracked_today = summary_row["trackedUvToday"]
    tracked_24h = summary_row["trackedUv24h"]
    tracked_7d = summary_row["trackedUv7d"]
    tracked_14d = summary_row["trackedUv14d"]
    overseas_24h = summary_row.pop("overseasUv24h")
    overseas_7d = summary_row.pop("overseasUv7d")
    summary_row["overseasRatioPct24h"] = (
        round(100 * overseas_24h / tracked_24h, 1) if tracked_24h else 0.0
    )
    summary_row["overseasRatioPct7d"] = (
        round(100 * overseas_7d / tracked_7d, 1) if tracked_7d else 0.0
    )

    rank_rows = db.execute(
        """
        SELECT country AS code,
               COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :active) AS active5m,
               COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :today) AS todayUv,
               COUNT(*) FILTER (WHERE occurred_at >= :today AND pageview) AS todayPv,
               COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago) AS uv24h,
               COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND pageview) AS pv24h,
               COUNT(*) FILTER (WHERE occurred_at >= :day_ago) AS events24h,
               COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :week_ago) AS uv7d,
               COUNT(*) FILTER (WHERE occurred_at >= :week_ago AND pageview) AS pv7d,
               COUNT(DISTINCT visitor) AS uv14d,
               COUNT(*) FILTER (WHERE pageview) AS pv14d,
               COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND game = 'poe1') AS poe1Events24h,
               COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND game = 'poe2') AS poe2Events24h,
               MAX(occurred_at) AS lastSeenAt
        FROM events
        WHERE country IS NOT NULL
          AND error IS NULL
          AND occurred_at BETWEEN :history_ago AND :now
        GROUP BY country
        ORDER BY uv24h DESC, uv7d DESC, uv14d DESC, pv14d DESC, code ASC
        LIMIT :limit
        """,
        {**bounds, "limit": _COUNTRY_RANK_LIMIT},
    )
    ranking: list[dict[str, Any]] = []
    for row in rank_rows:
        item = dict(row)
        item["lastSeenAt"] = _iso_utc(item["lastSeenAt"])
        item["sharePctToday"] = (
            round(100 * item["todayUv"] / tracked_today, 1) if tracked_today else 0.0
        )
        item["sharePct24h"] = (
            round(100 * item["uv24h"] / tracked_24h, 1) if tracked_24h else 0.0
        )
        item["sharePct7d"] = (
            round(100 * item["uv7d"] / tracked_7d, 1) if tracked_7d else 0.0
        )
        item["sharePct14d"] = (
            round(100 * item["uv14d"] / tracked_14d, 1) if tracked_14d else 0.0
        )
        ranking.append(item)

    recent_rows = db.execute(
        """
        SELECT occurred_at, country, mobile, desktop, desktop_surface, pageview, feature, game
        FROM events
        WHERE country IS NOT NULL
          AND error IS NULL
          AND occurred_at BETWEEN :history_ago AND :now
        ORDER BY occurred_at DESC
        LIMIT :limit
        """,
        {**bounds, "limit": _COUNTRY_RECENT_LIMIT},
    )
    recent: list[dict[str, Any]] = []
    for row in recent_rows:
        recent.append(
            {
                "occurredAt": _iso_utc(row["occurred_at"]),
                "country": row["country"],
                "action": _event_action(row["feature"], row["pageview"]),
                "game": row["game"],
                "mobile": bool(row["mobile"]),
                "clientKind": _event_client_kind(
                    row["desktop"], row["desktop_surface"], row["mobile"]
                ),
            }
        )

    return {
        "firstObservedAt": first_observed,
        "summary": summary_row,
        "ranking": ranking,
        "recent": recent,
    }


def _desktop_app_overview(
    db: sqlite3.Connection,
    now: float,
    *,
    today: int,
    total_uv24h: int,
) -> dict[str, Any]:
    """Windows 데스크톱 네이티브 앱(오버레이 + 메인 창)의 활성도·버전·추이·최근 접속 내역을 집계한다."""
    bounds = {
        "now": now,
        "active": now - 300,
        "today": today,
        "day_ago": now - _DAY,
        "week_ago": now - 7 * _DAY,
        "history_ago": now - _HISTORY_DAYS * _DAY,
    }
    row = db.execute(
        """
        SELECT COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :active) AS activeVisitors5m,
               COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :today) AS todayUv,
               COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago) AS uv24h,
               COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :week_ago) AS uv7d,
               COUNT(*) FILTER (WHERE occurred_at >= :day_ago) AS events24h,
               COUNT(*) FILTER (WHERE occurred_at >= :week_ago) AS events7d,
               COUNT(*) FILTER (
                   WHERE occurred_at >= :day_ago AND COALESCE(desktop_surface, 'overlay') != 'app'
               ) AS overlayEvents24h,
               COUNT(*) FILTER (
                   WHERE occurred_at >= :day_ago AND desktop_surface = 'app'
               ) AS mainWindowEvents24h
        FROM events
        WHERE desktop = 1
          AND error IS NULL
          AND occurred_at BETWEEN :week_ago AND :now
        """,
        bounds,
    ).fetchone()
    uv24h = int(row["uv24h"] or 0) if row else 0
    share_pct = round(100 * uv24h / total_uv24h, 1) if total_uv24h else 0.0

    # 웹 설치 파일 요청은 앱 활동과 구분한다. UV는 다른 지표와 같은 일별 익명 방문자 기준이다.
    downloads = db.execute(
        """
        SELECT COUNT(*) FILTER (WHERE occurred_at >= :today) AS downloadsToday,
               COUNT(*) FILTER (WHERE occurred_at >= :day_ago) AS downloads24h,
               COUNT(*) AS downloads7d,
               COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago) AS downloadUv24h,
               COUNT(DISTINCT visitor) AS downloadUv7d
        FROM events
        WHERE feature = 'desktop_download' AND desktop = 0 AND error IS NULL
          AND occurred_at BETWEEN :week_ago AND :now
        """,
        bounds,
    ).fetchone()

    version_rows = db.execute(
        """
        SELECT COALESCE(desktop_version, 'unknown') AS version,
               COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago) AS uv24h,
               COUNT(DISTINCT visitor) AS uv7d,
               COUNT(*) FILTER (WHERE occurred_at >= :day_ago) AS events24h
        FROM events
        WHERE desktop = 1
          AND error IS NULL
          AND occurred_at BETWEEN :week_ago AND :now
        GROUP BY COALESCE(desktop_version, 'unknown')
        ORDER BY uv24h DESC, uv7d DESC, events24h DESC, version DESC
        LIMIT :limit
        """,
        {**bounds, "limit": _DESKTOP_VERSION_LIMIT},
    )
    versions = [
        {
            "version": vrow["version"],
            "uv24h": int(vrow["uv24h"] or 0),
            "uv7d": int(vrow["uv7d"] or 0),
            "events24h": int(vrow["events24h"] or 0),
        }
        for vrow in version_rows
    ]

    end_day = _bucket_start(now, _DAY)
    start_day = end_day - (_HISTORY_DAYS - 1) * _DAY
    daily_rows = db.execute(
        """
        SELECT day AS bucket,
               COUNT(DISTINCT visitor) AS uv,
               COUNT(*) AS events,
               COUNT(*) FILTER (WHERE COALESCE(desktop_surface, 'overlay') != 'app') AS overlayEvents,
               COUNT(*) FILTER (WHERE desktop_surface = 'app') AS mainEvents
        FROM events
        WHERE desktop = 1
          AND error IS NULL
          AND occurred_at BETWEEN :start_day AND :now
        GROUP BY day
        """,
        {"start_day": start_day, "now": now},
    )
    daily_map = {
        int(drow["bucket"]): {
            "uv": int(drow["uv"] or 0),
            "events": int(drow["events"] or 0),
            "overlayEvents": int(drow["overlayEvents"] or 0),
            "mainEvents": int(drow["mainEvents"] or 0),
        }
        for drow in daily_rows
    }
    empty_day = {"uv": 0, "events": 0, "overlayEvents": 0, "mainEvents": 0}
    daily = [
        {
            "date": datetime.fromtimestamp(bucket, timezone.utc).strftime("%Y-%m-%d"),
            **daily_map.get(bucket, empty_day),
        }
        for bucket in range(start_day, end_day + 1, _DAY)
    ]

    recent_rows = db.execute(
        """
        SELECT occurred_at, desktop_surface, desktop_version, pageview, feature, game, country
        FROM events
        WHERE desktop = 1
          AND error IS NULL
          AND occurred_at BETWEEN :history_ago AND :now
        ORDER BY occurred_at DESC
        LIMIT :limit
        """,
        {**bounds, "limit": _DESKTOP_RECENT_LIMIT},
    )
    recent = [
        {
            "occurredAt": _iso_utc(rrow["occurred_at"]),
            "surface": "app" if rrow["desktop_surface"] == "app" else "overlay",
            "version": rrow["desktop_version"],
            "action": _event_action(rrow["feature"], rrow["pageview"]),
            "game": rrow["game"],
            "country": rrow["country"],
        }
        for rrow in recent_rows
    ]

    return {
        "activeVisitors5m": int(row["activeVisitors5m"] or 0) if row else 0,
        "todayUv": int(row["todayUv"] or 0) if row else 0,
        "uv24h": uv24h,
        "uv7d": int(row["uv7d"] or 0) if row else 0,
        "events24h": int(row["events24h"] or 0) if row else 0,
        "events7d": int(row["events7d"] or 0) if row else 0,
        "sharePct24h": share_pct,
        "overlayEvents24h": int(row["overlayEvents24h"] or 0) if row else 0,
        "mainWindowEvents24h": int(row["mainWindowEvents24h"] or 0) if row else 0,
        **dict(downloads),
        "pairedDevicesTotal": 0,
        "pairedDevicesActive24h": 0,
        "pairedDevicesActive7d": 0,
        "versions": versions,
        "daily": daily,
        "recent": recent,
    }


def _bot_overview(db: sqlite3.Connection, now: float, *, today: int) -> dict[str, int]:
    """최근 7일 보존 구간 내 제외된 크롤러(봇) 요청 건수를 종류별로 집계한다."""
    bounds = {
        "now": now,
        "today": today,
        "day_ago": now - _DAY,
        "week_ago": now - 7 * _DAY,
    }
    row = db.execute(
        """
        SELECT COUNT(*) FILTER (WHERE occurred_at >= :today) AS today,
               COUNT(*) FILTER (WHERE occurred_at >= :day_ago) AS hits24h,
               COUNT(*) AS hits7d,
               COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND kind = 'pageview')
                   AS pageviews24h,
               COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND kind = 'db_view')
                   AS dbViews24h,
               COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND kind = 'db_fetch')
                   AS dbFetches24h
        FROM bot_hits
        WHERE occurred_at BETWEEN :week_ago AND :now
        """,
        bounds,
    ).fetchone()
    return {
        "today": int(row["today"] or 0),
        "hits24h": int(row["hits24h"] or 0),
        "hits7d": int(row["hits7d"] or 0),
        "pageviews24h": int(row["pageviews24h"] or 0),
        "dbViews24h": int(row["dbViews24h"] or 0),
        "dbFetches24h": int(row["dbFetches24h"] or 0),
    }


def _bucket_start(timestamp: float, period: int) -> int:
    return floor(timestamp) // period * period


def _rotation_state(db: sqlite3.Connection, now: float) -> tuple[int | None, bool]:
    # 만료 여부는 클립보드가 남은 행만 포함하는 시간 인덱스에서 확인한다.
    latest, expired = db.execute(
        """SELECT MAX(day), EXISTS (
               SELECT 1 FROM error_logs
               WHERE item_clipboard IS NOT NULL AND occurred_at <= ?
           ) FROM daily_keys""",
        (now - ITEM_CLIPBOARD_RETENTION_SECONDS,),
    ).fetchone()
    return latest, bool(expired)


def _rotate(db: sqlite3.Connection, day: int, now: float) -> int:
    """Advance retention under the caller's write lock, including on an idle dashboard."""
    latest, expired = _rotation_state(db, now)
    clipboard_cutoff = now - ITEM_CLIPBOARD_RETENTION_SECONDS
    if latest is not None and latest >= day:
        if expired:
            prune_error_logs(db, None, clipboard_cutoff=clipboard_cutoff)
        return latest
    db.execute("PRAGMA secure_delete=ON")
    db.execute("INSERT INTO daily_keys(day) VALUES (?)", (day,))
    db.execute("DELETE FROM daily_keys WHERE day < ?", (day - _DAY,))
    db.execute(
        "DELETE FROM events WHERE occurred_at < ?", (day - _HISTORY_DAYS * _DAY,)
    )
    db.execute(
        "DELETE FROM bot_hits WHERE occurred_at < ?", (day - _HISTORY_DAYS * _DAY,)
    )
    db.execute(
        "DELETE FROM engagement WHERE occurred_at < ?", (day - _HISTORY_DAYS * _DAY,)
    )
    prune_db_usage(db, day - _HISTORY_DAYS * _DAY)
    prune_craft_usage(db, day - _HISTORY_DAYS * _DAY)
    prune_error_logs(db, day - _HISTORY_DAYS * _DAY, clipboard_cutoff=clipboard_cutoff)
    return day


def _rotate_before_read(db: sqlite3.Connection, now: float) -> None:
    today = _bucket_start(now, _DAY)
    latest, expired = _rotation_state(db, now)
    if expired or (latest is not None and latest < today):
        db.execute("BEGIN IMMEDIATE")
        _rotate(db, today, now)
        db.commit()


def _visitor(db: sqlite3.Connection, day: int, peer: str) -> bytes:
    row = db.execute("SELECT secret FROM daily_keys WHERE day = ?", (day,)).fetchone()
    if row is not None and row[0] is not None:
        secret = row[0]
    else:
        secret = secrets.token_bytes(32)
        db.execute(
            """INSERT INTO daily_keys(day, secret) VALUES (?, ?)
               ON CONFLICT(day) DO UPDATE SET secret = excluded.secret""",
            (day, secret),
        )
    return hmac.digest(secret, peer.encode("utf-8"), "sha256")


def _series(
    db: sqlite3.Connection, now: float, period: int, count: int
) -> list[dict[str, Any]]:
    end = _bucket_start(now, period)
    start = end - (count - 1) * period
    rows = db.execute(
        """
        SELECT day + CAST((occurred_at - day) / :period AS INTEGER) * :period AS bucket,
               COUNT(DISTINCT visitor) AS uv,
               COUNT(*) FILTER (WHERE pageview) AS pv,
               COUNT(*) FILTER (WHERE feature = 'recommend') AS recommends,
               COUNT(*) FILTER (WHERE feature = 'import') AS imports
        FROM events WHERE occurred_at BETWEEN :start AND :now GROUP BY bucket
        """,
        {"start": start, "now": now, "period": period},
    )
    counts = {}
    for row in rows:
        values = dict(row)
        bucket = values.pop("bucket")
        counts[bucket] = values
    empty = {"uv": 0, "pv": 0, "recommends": 0, "imports": 0}
    field, pattern = (
        ("hour", "%Y-%m-%dT%H:00:00Z") if period == _HOUR else ("date", "%Y-%m-%d")
    )
    return [
        {
            field: datetime.fromtimestamp(bucket, timezone.utc).strftime(pattern),
            **counts.get(bucket, empty),
        }
        for bucket in range(start, end + 1, period)
    ]


class AnalyticsStore:
    """Store approved activity and operational errors in the operator's data directory."""

    def __init__(self, directory: Path) -> None:
        self._path = directory.absolute() / "analytics.sqlite3"
        self._init_lock = Lock()
        self._ready = False

    def _initialize(self) -> None:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            self._path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            if os.name == "posix":
                self._path.chmod(0o600)
        with closing(sqlite3.connect(self._path)) as db, db:
            enable_wal(db)
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """CREATE TABLE IF NOT EXISTS daily_keys (
                       day INTEGER PRIMARY KEY, secret BLOB
                   )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS events (
                       occurred_at REAL NOT NULL, day INTEGER NOT NULL, visitor BLOB,
                       mobile INTEGER NOT NULL, pageview INTEGER NOT NULL,
                       feature TEXT, game TEXT, error INTEGER,
                       hover_busy INTEGER NOT NULL DEFAULT 0,
                       busy INTEGER NOT NULL DEFAULT 0,
                       translate_busy INTEGER NOT NULL DEFAULT 0,
                       country TEXT,
                       desktop INTEGER NOT NULL DEFAULT 0,
                       desktop_surface TEXT,
                       desktop_version TEXT
                   )"""
            )
            # 기존 집계가 5xx 전체를 계속 셀 수 있도록 모든 5xx는 error=500으로 남긴다.
            # busy는 503, 곧 실패가 아니라 빈 자리가 없어 거절한 요청이다(워커·호버 미리보기·임시 번역).
            # hover_busy와 translate_busy는 그 503이 호버 미리보기 또는 임시 번역 대기열에서 나왔음을 표시한다.
            # 이 열들이 생기기 전의 기록은 나중에 어느 쪽 거절인지 가려낼 수 없으므로 0으로 남는다.
            columns = {row[1] for row in db.execute("PRAGMA table_info(events)")}
            for column in ("hover_busy", "busy", "translate_busy", "desktop"):
                if column not in columns:
                    db.execute(
                        f"ALTER TABLE events ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0"
                    )
            for text_col in ("country", "desktop_surface", "desktop_version"):
                if text_col not in columns:
                    db.execute(f"ALTER TABLE events ADD COLUMN {text_col} TEXT")
            db.execute(
                "CREATE INDEX IF NOT EXISTS events_occurred ON events(occurred_at)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS events_country_occurred ON events(country, occurred_at)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS events_desktop_occurred ON events(desktop, occurred_at)"
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS bot_hits (
                       occurred_at REAL NOT NULL,
                       kind TEXT NOT NULL
                   )"""
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS bot_hits_occurred ON bot_hits(occurred_at)"
            )
            initialize_db_usage_schema(db)
            initialize_craft_usage_schema(db)
            initialize_engagement_schema(db)
            initialize_error_logs_schema(db)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        if not self._ready:
            with self._init_lock:
                if not self._ready:
                    self._initialize()
                    self._ready = True
        with closing(sqlite3.connect(self._path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def record(
        self,
        *,
        peer: str,
        mobile: bool,
        pageview: bool = False,
        feature: str | None = None,
        game: str | None = None,
        status: int = 200,
        country: str | None = None,
        hover_busy: bool = False,
        translate_busy: bool = False,
        desktop: bool = False,
        desktop_surface: str | None = None,
        desktop_version: str | None = None,
        now: float | None = None,
    ) -> None:
        """Record a completed request selected by the HTTP layer.

        Successful edits can supply only a peer and device class to refresh activity.
        A missing peer still contributes its pageview or feature count. Errors retain
        only their time and class. The previous day's key supports responses that
        crossed midnight while another writer ran.
        """
        error = None
        if status == 429 or 500 <= status < 600:
            error = 429 if status == 429 else 500
            pageview, feature, game, country_code = False, None, None, None
            is_desktop, clean_surface, clean_version = False, None, None
        elif not 200 <= status < 300:
            return
        elif feature is not None and feature not in _FEATURES:
            raise ValueError("Unknown analytics feature")
        elif game is not None and game not in ("poe1", "poe2"):
            raise ValueError("Unknown analytics game")
        else:
            if not pageview and feature is None:
                game = None
            country_code = _normalize_country(country)
            is_desktop, clean_surface, clean_version = _normalize_desktop_meta(
                bool(desktop), desktop_surface, desktop_version
            )

        stamp = time.time() if now is None else now
        day = _bucket_start(stamp, _DAY)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = _rotate(db, day, stamp)
            if day < latest - _HISTORY_DAYS * _DAY:
                raise ValueError(
                    "Observation falls outside the analytics retention window"
                )
            if peer and error is None and day < latest - _DAY:
                raise ValueError("Observation predates the retained daily visitor keys")
            visitor = _visitor(db, day, peer) if peer and error is None else None
            db.execute(
                """INSERT INTO events
                       (occurred_at, day, visitor, mobile, pageview, feature, game, error,
                        hover_busy, busy, translate_busy, country,
                        desktop, desktop_surface, desktop_version)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    stamp,
                    day,
                    visitor,
                    int(bool(mobile) and not is_desktop and visitor is not None),
                    int(bool(pageview)),
                    feature,
                    game,
                    error,
                    int(status == 503 and hover_busy),
                    int(status == 503),
                    # 임시 번역 대기열이 가득 차 거절한 503만 표시한다. 다른 상태 코드는 표시하지 않는다.
                    int(status == 503 and translate_busy),
                    country_code,
                    int(is_desktop),
                    clean_surface,
                    clean_version,
                ),
            )

    def record_engagement(
        self, *, peer: str, samples: list[ScreenSample], now: float | None = None
    ) -> None:
        """Persist a validated batch without turning time reports into pageviews or edits."""
        stamp = time.time() if now is None else now
        day = _bucket_start(stamp, _DAY)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = _rotate(db, day, stamp)
            if day < latest - _DAY:
                raise ValueError("Observation predates the retained daily visitor keys")
            visitor = _visitor(db, day, peer) if peer else None
            db.executemany(
                """INSERT INTO engagement (occurred_at, visitor, screen, views, active_ms)
                   VALUES (?, ?, ?, ?, ?)""",
                [(stamp, visitor, *sample) for sample in samples],
            )

    def record_db_view(
        self,
        *,
        peer: str,
        mobile: bool,
        game: str,
        section: str,
        event: str,
        item_id: str | None = None,
        now: float | None = None,
    ) -> None:
        """브라우저 DB 탭 화면 조회(목록 진입·상세 열기)를 일별 HMAC 방문자 기준으로 기록한다."""
        cleaned_id = validate_db_view_args(
            game=game, section=section, event=event, item_id=item_id
        )
        stamp = time.time() if now is None else now
        day = _bucket_start(stamp, _DAY)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = _rotate(db, day, stamp)
            if day < latest - _HISTORY_DAYS * _DAY:
                raise ValueError(
                    "Observation falls outside the analytics retention window"
                )
            if peer and day < latest - _DAY:
                raise ValueError("Observation predates the retained daily visitor keys")
            visitor = _visitor(db, day, peer) if peer else None
            insert_db_view(
                db,
                stamp=stamp,
                day=day,
                visitor=visitor,
                mobile=mobile,
                game=game,
                section=section,
                event=event,
                item_id=cleaned_id,
            )

    def record_db_fetch(
        self,
        *,
        peer: str,
        game: str,
        resource: str,
        status: int,
        now: float | None = None,
    ) -> None:
        """서버에서 관측한 GET /api/db/* 200·304 응답을 자원별로 기록한다."""
        if not validate_db_fetch_args(game=game, resource=resource, status=status):
            return
        stamp = time.time() if now is None else now
        day = _bucket_start(stamp, _DAY)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = _rotate(db, day, stamp)
            if day < latest - _HISTORY_DAYS * _DAY:
                raise ValueError(
                    "Observation falls outside the analytics retention window"
                )
            if peer and day < latest - _DAY:
                raise ValueError("Observation predates the retained daily visitor keys")
            visitor = _visitor(db, day, peer) if peer else None
            insert_db_fetch(
                db,
                stamp=stamp,
                day=day,
                visitor=visitor,
                game=game,
                resource=resource,
                status=status,
            )

    def record_craft_events(
        self,
        *,
        peer: str,
        mobile: bool,
        game: str,
        items: list[dict[str, Any]],
        now: float | None = None,
    ) -> None:
        """크래프팅 매니저(/craft) 방문·제작 실행 배치를 일별 HMAC 방문자 기준으로 기록한다."""
        if not items:
            return
        validated: list[tuple[str, str | None, str | None, int]] = []
        for entry in items:
            event = entry.get("event")
            if not isinstance(event, str):
                raise ValueError("Invalid craft analytics event")
            clean_base, clean_tool, clean_count = validate_craft_event_args(
                game=game,
                event=event,
                base_name=entry.get("base_name"),
                tool_id=entry.get("tool_id"),
                count=entry.get("count", 1),
            )
            validated.append((event, clean_base, clean_tool, clean_count))
        stamp = time.time() if now is None else now
        day = _bucket_start(stamp, _DAY)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = _rotate(db, day, stamp)
            if day < latest - _HISTORY_DAYS * _DAY:
                raise ValueError(
                    "Observation falls outside the analytics retention window"
                )
            if peer and day < latest - _DAY:
                raise ValueError("Observation predates the retained daily visitor keys")
            visitor = _visitor(db, day, peer) if peer else None
            for event, clean_base, clean_tool, clean_count in validated:
                insert_craft_event(
                    db,
                    stamp=stamp,
                    day=day,
                    visitor=visitor,
                    mobile=mobile,
                    game=game,
                    event=event,
                    base_name=clean_base,
                    tool_id=clean_tool,
                    count=clean_count,
                )

    def record_craft_event(
        self,
        *,
        peer: str,
        mobile: bool,
        game: str,
        event: str,
        base_name: str | None = None,
        tool_id: str | None = None,
        count: int = 1,
        now: float | None = None,
    ) -> None:
        """단일 크래프팅 사용 이벤트를 기록한다."""
        self.record_craft_events(
            peer=peer,
            mobile=mobile,
            game=game,
            items=[
                {
                    "event": event,
                    "base_name": base_name,
                    "tool_id": tool_id,
                    "count": count,
                }
            ],
            now=now,
        )

    def record_bot_hit(self, *, kind: str, now: float | None = None) -> None:
        """인간 통계에서 제외된 검색·AI·미리보기 크롤러 요청 건수만 종류별로 분리 기록한다."""
        if kind not in _BOT_KINDS:
            raise ValueError("Unknown bot hit kind")
        stamp = time.time() if now is None else now
        day = _bucket_start(stamp, _DAY)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = _rotate(db, day, stamp)
            if day < latest - _HISTORY_DAYS * _DAY:
                raise ValueError(
                    "Observation falls outside the analytics retention window"
                )
            db.execute(
                "INSERT INTO bot_hits (occurred_at, kind) VALUES (?, ?)",
                (stamp, kind),
            )

    def record_error_log(
        self,
        *,
        level: str,
        category: str,
        message: str,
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
        detail: dict[str, Any] | None = None,
        item_clipboard: str | None = None,
        now: float | None = None,
    ) -> None:
        """실시간 API 에러·아이템 차단·빌드 이상 이벤트를 정제된 형태로 저장한다."""
        stamp = time.time() if now is None else now
        day = _bucket_start(stamp, _DAY)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = _rotate(db, day, stamp)
            if day < latest - _HISTORY_DAYS * _DAY:
                raise ValueError(
                    "Observation falls outside the analytics retention window"
                )
            insert_error_log(
                db,
                stamp=stamp,
                level=level,
                category=category,
                code=code,
                status_code=status_code,
                method=method,
                path=path,
                game=game,
                feature=feature,
                country=country,
                mobile=mobile,
                client_kind=client_kind,
                app_version=app_version,
                session_id=session_id,
                message=message,
                detail=detail,
                item_clipboard=item_clipboard,
            )

    def expire_item_clipboards(self, now: float | None = None) -> float:
        """유휴 서버에서도 만료분을 제거하고 다음 확인까지의 초를 반환한다."""
        if not self._path.is_file():
            return _DAY
        stamp = time.time() if now is None else now
        cutoff = stamp - ITEM_CLIPBOARD_RETENTION_SECONDS
        oldest_sql = (
            "SELECT MIN(occurred_at) FROM error_logs WHERE item_clipboard IS NOT NULL"
        )
        with self._connection() as db:
            oldest = db.execute(oldest_sql).fetchone()[0]
            if oldest is not None and oldest <= cutoff:
                db.execute("BEGIN IMMEDIATE")
                prune_error_logs(db, None, clipboard_cutoff=cutoff)
                oldest = db.execute(oldest_sql).fetchone()[0]
        # 새로 들어올 원문은 7일 뒤 만료되므로 빈 저장소에는 일일 확인만 필요하다.
        return _DAY if oldest is None else min(_DAY, oldest - cutoff)

    def error_log_counts_24h(self, now: float | None = None) -> dict[str, int]:
        """관리자 탭 배지 표시에 쓸 최근 24시간 에러·이상 건수를 반환한다."""
        stamp = time.time() if now is None else now
        with self._connection() as db:
            _rotate_before_read(db, stamp)
            db.execute("BEGIN")
            return query_error_log_counts_24h(db, stamp)

    def query_error_logs(
        self,
        *,
        category: str = "all",
        level: str = "all",
        game: str = "all",
        client: str = "all",
        hours: int = 24,
        q: str = "",
        limit: int = 50,
        offset: int = 0,
        now: float | None = None,
    ) -> dict[str, Any]:
        """관리자 에러 로그 탭의 필터링된 목록과 요약 통계를 조회한다."""
        stamp = time.time() if now is None else now
        with self._connection() as db:
            _rotate_before_read(db, stamp)
            db.execute("BEGIN")
            return run_error_logs_query(
                db,
                stamp,
                category=category,
                level=level,
                game=game,
                client=client,
                hours=hours,
                q=q,
                limit=limit,
                offset=offset,
            )

    def overview(
        self,
        now: float | None = None,
        *,
        db_label_resolver: DbLabelResolver | None = None,
        craft_label_resolver: CraftLabelResolver | None = None,
    ) -> dict[str, Any]:
        """Return one aggregate snapshot with inclusive rolling windows ending at now.

        Window UV is distinct visitor-days. Mobile percentage uses 24h visitor-days
        with any mobile activity divided by all 24h visitor-days. Game totals count
        tagged pageviews and feature events in the same 24h window.
        """
        stamp = time.time() if now is None else now
        today = _bucket_start(stamp, _DAY)
        bounds = {
            "now": stamp,
            "active": stamp - 300,
            "today": today,
            "day_ago": stamp - _DAY,
            "week_ago": stamp - 7 * _DAY,
        }
        with self._connection() as db:
            _rotate_before_read(db, stamp)
            db.execute("BEGIN")
            summary = dict(
                db.execute(
                    """
                    SELECT COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :active)
                               AS activeVisitors5m,
                           COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :today)
                               AS todayUv,
                           COUNT(*) FILTER (WHERE occurred_at >= :today AND pageview) AS todayPv,
                           COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago) AS uv24h,
                           COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND pageview) AS pv24h,
                           COUNT(DISTINCT visitor) AS uv7d,
                           COUNT(*) FILTER (WHERE pageview) AS pv7d,
                           COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago AND mobile)
                               AS mobileUv,
                           COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND game = 'poe1')
                               AS poe1Events,
                           COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND game = 'poe2')
                               AS poe2Events,
                           COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND error = 429)
                               AS rateLimit429_24h,
                           COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND error = 500)
                               AS errors5xx_24h,
                           COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND error = 500 AND hover_busy = 1)
                               AS hoverBusy503_24h,
                           COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND error = 500 AND hover_busy = 0)
                               AS unexpectedErrors5xx_24h,
                           COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND error = 500 AND busy = 1)
                               AS busy503_24h,
                           COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND error = 500 AND busy = 0)
                               AS failed5xx_24h,
                           COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND error = 500 AND translate_busy = 1)
                               AS translateBusy503_24h
                    FROM events WHERE occurred_at BETWEEN :week_ago AND :now
                    """,
                    bounds,
                ).fetchone()
            )
            hourly = _series(db, stamp, _HOUR, 24)
            daily = _series(db, stamp, _DAY, _HISTORY_DAYS)
            feature_counts = {
                row["name"]: dict(row)
                for row in db.execute(
                    """
                    SELECT feature AS name,
                           COUNT(*) FILTER (WHERE occurred_at >= :day_ago) AS count24h,
                           COUNT(*) AS count7d,
                           COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago)
                               AS uv24h,
                           COUNT(DISTINCT visitor) AS uv7d
                    FROM events WHERE occurred_at BETWEEN :week_ago AND :now
                        AND feature IS NOT NULL GROUP BY feature
                    """,
                    bounds,
                )
            }
            engagement = query_engagement(db, bounds)
            db_usage = query_db_usage_overview(
                db,
                stamp,
                today=today,
                hour_sec=_HOUR,
                day_sec=_DAY,
                history_days=_HISTORY_DAYS,
                db_label_resolver=db_label_resolver,
            )
            craft_usage = query_craft_usage_overview(
                db,
                stamp,
                today=today,
                hour_sec=_HOUR,
                day_sec=_DAY,
                history_days=_HISTORY_DAYS,
                craft_label_resolver=craft_label_resolver,
            )
            countries = _country_overview(db, stamp, today=today)
            bots = _bot_overview(db, stamp, today=today)
            desktop_app = _desktop_app_overview(
                db, stamp, today=today, total_uv24h=int(summary["uv24h"] or 0)
            )
        active = summary.pop("activeVisitors5m")
        mobile = summary.pop("mobileUv")
        summary["mobileRatioPct"] = (
            round(100 * mobile / summary["uv24h"], 1) if summary["uv24h"] else 0.0
        )
        summary["desktopRatioPct"] = desktop_app["sharePct24h"]
        return {
            "activeVisitors5m": active,
            "summary": summary,
            "hourly": hourly,
            "daily": daily,
            "features": [
                feature_counts.get(
                    name,
                    {"name": name, "count24h": 0, "count7d": 0, "uv24h": 0, "uv7d": 0},
                )
                for name in _FEATURES
            ],
            "engagement": engagement,
            "dbUsage": db_usage,
            "craftUsage": craft_usage,
            "countries": countries,
            "bots": bots,
            "desktopApp": desktop_app,
        }
