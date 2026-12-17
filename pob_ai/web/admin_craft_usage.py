"""크래프팅 매니저(/craft) 방문·제작 실행·인기 베이스·도구 사용 추이 저장·집계 모듈.

기존 AnalyticsStore의 일별 HMAC 방문자(daily_keys), 14일 보관 회전(_rotate),
secure_delete 프라이버시 정책을 그대로 공유하며, 원문 클립보드·IP·식별자는 저장하지 않는다.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from math import floor
import re
import sqlite3
from typing import Any


CraftLabelResolver = Callable[[str, str], tuple[str, str | None] | None]


CRAFT_GAMES = ("poe1", "poe2")
CRAFT_EVENTS = (
    "visit",
    "select_base",
    "apply",
    "desecrate_reveal",
    "autoroll",
    "montecarlo",
    "import_paste",
    "import_slot",
    "copy_pob",
    "equip_build",
)
# 실제 제작 인터랙션으로 합산하는 이벤트 집합 (페이지 진입 visit·단순 베이스 전환 제외)
CRAFT_ACTION_EVENTS = (
    "apply",
    "desecrate_reveal",
    "autoroll",
    "montecarlo",
    "import_paste",
    "import_slot",
    "copy_pob",
    "equip_build",
)
CRAFT_COUNT_MAX = 500
_MAX_BASE_NAME_LEN = 96
_TOOL_ID_RE = re.compile(r"^[a-z0-9_-]{1,32}:[a-z0-9_-]{1,64}$")
_TOP_LIMIT = 10


def _bucket_start(timestamp: float, period: int) -> int:
    return floor(timestamp) // period * period


def initialize_craft_usage_schema(db: sqlite3.Connection) -> None:
    """크래프팅 사용 통계 전용 테이블과 시계열 인덱스를 생성한다."""
    db.execute(
        """CREATE TABLE IF NOT EXISTS craft_events (
               occurred_at REAL NOT NULL,
               day INTEGER NOT NULL,
               visitor BLOB,
               mobile INTEGER NOT NULL,
               game TEXT NOT NULL,
               event TEXT NOT NULL,
               base_name TEXT,
               tool_id TEXT,
               count INTEGER NOT NULL DEFAULT 1
           )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS craft_events_occurred ON craft_events(occurred_at)"
    )


def prune_craft_usage(db: sqlite3.Connection, cutoff: int) -> None:
    """보관 기간(14일)을 초과한 크래프팅 사용 기록을 제거한다."""
    db.execute("DELETE FROM craft_events WHERE occurred_at < ?", (cutoff,))


def validate_craft_event_args(
    *,
    game: str,
    event: str,
    base_name: str | None = None,
    tool_id: str | None = None,
    count: int = 1,
) -> tuple[str | None, str | None, int]:
    """크래프팅 사용 이벤트의 allowlist·수치 범위·필드 형식을 엄격 검증한다."""
    if game not in CRAFT_GAMES:
        raise ValueError("Unknown craft analytics game")
    if event not in CRAFT_EVENTS:
        raise ValueError("Unknown craft analytics event")
    if (
        isinstance(count, bool)
        or not isinstance(count, int)
        or count < 1
        or count > CRAFT_COUNT_MAX
    ):
        raise ValueError("Invalid craft analytics count")

    clean_base: str | None = None
    if base_name is not None:
        if event not in ("select_base", "import_paste", "import_slot"):
            raise ValueError("base_name is only allowed for base selection/import")
        if (
            not isinstance(base_name, str)
            or not base_name
            or len(base_name) > _MAX_BASE_NAME_LEN
            or base_name != base_name.strip()
            or not base_name.isprintable()
        ):
            raise ValueError("Invalid craft base_name")
        clean_base = base_name

    clean_tool: str | None = None
    if tool_id is not None:
        if event != "apply":
            raise ValueError("tool_id is only allowed for apply events")
        if not isinstance(tool_id, str) or not _TOOL_ID_RE.fullmatch(tool_id):
            raise ValueError("Invalid craft tool_id")
        clean_tool = tool_id

    return clean_base, clean_tool, count


def insert_craft_event(
    db: sqlite3.Connection,
    *,
    stamp: float,
    day: int,
    visitor: bytes | None,
    mobile: bool,
    game: str,
    event: str,
    base_name: str | None,
    tool_id: str | None,
    count: int,
) -> None:
    db.execute(
        """INSERT INTO craft_events
               (occurred_at, day, visitor, mobile, game, event, base_name, tool_id, count)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            stamp,
            day,
            visitor,
            int(bool(mobile) and visitor is not None),
            game,
            event,
            base_name,
            tool_id,
            count,
        ),
    )


def _craft_series(
    db: sqlite3.Connection, now: float, period: int, count: int, *, hour_sec: int
) -> list[dict[str, Any]]:
    end = _bucket_start(now, period)
    start = end - (count - 1) * period
    rows = db.execute(
        """
        SELECT day + CAST((occurred_at - day) / :period AS INTEGER) * :period AS bucket,
               COALESCE(SUM(count) FILTER (WHERE event = 'visit'), 0) AS visits,
               COUNT(DISTINCT visitor) AS uv,
               COALESCE(SUM(count) FILTER (
                   WHERE event IN ('apply','desecrate_reveal','autoroll','montecarlo',
                                   'import_paste','import_slot','copy_pob','equip_build')
               ), 0) AS actions,
               COALESCE(SUM(count) FILTER (
                   WHERE event = 'desecrate_reveal'
                      OR (event = 'apply' AND tool_id LIKE 'desecrate:%')
               ), 0) AS desecrate
        FROM craft_events
        WHERE occurred_at BETWEEN :start AND :now
        GROUP BY bucket
        """,
        {"start": start, "now": now, "period": period},
    )
    by_bucket: dict[int, dict[str, int]] = {}
    for row in rows:
        by_bucket[int(row["bucket"])] = {
            "visits": int(row["visits"]),
            "uv": int(row["uv"]),
            "actions": int(row["actions"]),
            "desecrate": int(row["desecrate"]),
        }
    empty = {"visits": 0, "uv": 0, "actions": 0, "desecrate": 0}
    field, pattern = (
        ("hour", "%Y-%m-%dT%H:00:00Z") if period == hour_sec else ("date", "%Y-%m-%d")
    )
    return [
        {
            field: datetime.fromtimestamp(bucket, timezone.utc).strftime(pattern),
            **by_bucket.get(bucket, empty),
        }
        for bucket in range(start, end + 1, period)
    ]


def query_craft_usage_overview(
    db: sqlite3.Connection,
    stamp: float,
    *,
    today: int,
    hour_sec: int,
    day_sec: int,
    history_days: int,
    craft_label_resolver: CraftLabelResolver | None = None,
) -> dict[str, Any]:
    """트랜잭션 내 읽기 스냅샷에서 관리자 대시보드용 craftUsage 집계를 구성한다."""
    bounds = {
        "now": stamp,
        "active": stamp - 300,
        "today": today,
        "day_ago": stamp - day_sec,
        "week_ago": stamp - 7 * day_sec,
    }
    first_ts = db.execute("SELECT MIN(occurred_at) FROM craft_events").fetchone()[0]
    first_observed_at = (
        datetime.fromtimestamp(first_ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if first_ts is not None
        else None
    )

    summary_row = dict(
        db.execute(
            """
            SELECT COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :active) AS activeVisitors5m,
                   COALESCE(SUM(count) FILTER (WHERE occurred_at >= :today AND event = 'visit'), 0) AS todayVisits,
                   COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :today) AS todayUv,
                   COALESCE(SUM(count) FILTER (
                       WHERE occurred_at >= :today
                         AND event IN ('apply','desecrate_reveal','autoroll','montecarlo',
                                       'import_paste','import_slot','copy_pob','equip_build')
                   ), 0) AS todayActions,
                   COALESCE(SUM(count) FILTER (WHERE occurred_at >= :day_ago AND event = 'visit'), 0) AS visits24h,
                   COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago) AS uv24h,
                   COALESCE(SUM(count) FILTER (
                       WHERE occurred_at >= :day_ago
                         AND event IN ('apply','desecrate_reveal','autoroll','montecarlo',
                                       'import_paste','import_slot','copy_pob','equip_build')
                   ), 0) AS actions24h,
                   COALESCE(SUM(count) FILTER (WHERE event = 'visit'), 0) AS visits7d,
                   COUNT(DISTINCT visitor) AS uv7d,
                   COALESCE(SUM(count) FILTER (
                       WHERE event IN ('apply','desecrate_reveal','autoroll','montecarlo',
                                       'import_paste','import_slot','copy_pob','equip_build')
                   ), 0) AS actions7d,
                   COALESCE(SUM(count) FILTER (
                       WHERE occurred_at >= :day_ago
                         AND (event = 'desecrate_reveal' OR (event = 'apply' AND tool_id LIKE 'desecrate:%'))
                   ), 0) AS desecrate24h,
                   COALESCE(SUM(count) FILTER (
                       WHERE event = 'desecrate_reveal' OR (event = 'apply' AND tool_id LIKE 'desecrate:%')
                   ), 0) AS desecrate7d,
                   COALESCE(SUM(count) FILTER (
                       WHERE occurred_at >= :day_ago AND event IN ('autoroll', 'montecarlo')
                   ), 0) AS simulations24h,
                   COALESCE(SUM(count) FILTER (
                       WHERE event IN ('autoroll', 'montecarlo')
                   ), 0) AS simulations7d,
                   COALESCE(SUM(count) FILTER (
                       WHERE occurred_at >= :day_ago AND event IN ('import_paste', 'import_slot')
                   ), 0) AS imports24h,
                   COALESCE(SUM(count) FILTER (
                       WHERE event IN ('import_paste', 'import_slot')
                   ), 0) AS imports7d,
                   COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago AND mobile = 1) AS mobileUv24h
            FROM craft_events
            WHERE occurred_at BETWEEN :week_ago AND :now
            """,
            bounds,
        ).fetchone()
    )
    mobile_uv24h = int(summary_row.pop("mobileUv24h") or 0)
    uv24h = int(summary_row["uv24h"] or 0)
    summary_row["mobileRatioPct24h"] = (
        round(100 * mobile_uv24h / uv24h, 1) if uv24h else 0.0
    )

    action_rows = {
        row["event"]: {
            "event": row["event"],
            "count24h": int(row["count24h"]),
            "count7d": int(row["count7d"]),
            "uv24h": int(row["uv24h"]),
        }
        for row in db.execute(
            """
            SELECT event,
                   COALESCE(SUM(count) FILTER (WHERE occurred_at >= :day_ago), 0) AS count24h,
                   COALESCE(SUM(count), 0) AS count7d,
                   COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago) AS uv24h
            FROM craft_events
            WHERE occurred_at BETWEEN :week_ago AND :now
              AND event != 'visit'
            GROUP BY event
            """,
            bounds,
        )
    }
    ordered_action_events = (
        "apply",
        "desecrate_reveal",
        "select_base",
        "autoroll",
        "montecarlo",
        "import_paste",
        "import_slot",
        "copy_pob",
        "equip_build",
    )
    actions = [
        action_rows.get(
            ev, {"event": ev, "count24h": 0, "count7d": 0, "uv24h": 0}
        )
        for ev in ordered_action_events
    ]

    top_bases: list[dict[str, Any]] = []
    for row in db.execute(
        """
        SELECT base_name,
               COALESCE(SUM(count) FILTER (WHERE occurred_at >= :day_ago), 0) AS count24h,
               COALESCE(SUM(count), 0) AS count7d
        FROM craft_events
        WHERE occurred_at BETWEEN :week_ago AND :now
          AND base_name IS NOT NULL
        GROUP BY base_name
        ORDER BY count7d DESC, count24h DESC, base_name ASC
        LIMIT :limit
        """,
        {**bounds, "limit": _TOP_LIMIT},
    ):
        raw_name = str(row["base_name"])
        resolved = craft_label_resolver("base", raw_name) if craft_label_resolver else None
        top_bases.append(
            {
                "name": resolved[0] if resolved else raw_name,
                "nameKo": resolved[1] if resolved else None,
                "count24h": int(row["count24h"]),
                "count7d": int(row["count7d"]),
            }
        )

    top_tools: list[dict[str, Any]] = []
    for row in db.execute(
        """
        SELECT tool_id,
               COALESCE(SUM(count) FILTER (WHERE occurred_at >= :day_ago), 0) AS count24h,
               COALESCE(SUM(count), 0) AS count7d
        FROM craft_events
        WHERE occurred_at BETWEEN :week_ago AND :now
          AND event = 'apply'
          AND tool_id IS NOT NULL
        GROUP BY tool_id
        ORDER BY count7d DESC, count24h DESC, tool_id ASC
        LIMIT :limit
        """,
        {**bounds, "limit": _TOP_LIMIT},
    ):
        raw_tool = str(row["tool_id"])
        cat, _, slug = raw_tool.partition(":")
        resolved = craft_label_resolver("tool", raw_tool) if craft_label_resolver else None
        top_tools.append(
            {
                "toolId": raw_tool,
                "category": cat,
                "name": resolved[0] if resolved else (slug or raw_tool),
                "nameKo": resolved[1] if resolved else None,
                "count24h": int(row["count24h"]),
                "count7d": int(row["count7d"]),
            }
        )

    return {
        "firstObservedAt": first_observed_at,
        "summary": summary_row,
        "hourly": _craft_series(db, stamp, hour_sec, 24, hour_sec=hour_sec),
        "daily": _craft_series(db, stamp, day_sec, history_days, hour_sec=hour_sec),
        "actions": actions,
        "topBases": top_bases,
        "topTools": top_tools,
    }
