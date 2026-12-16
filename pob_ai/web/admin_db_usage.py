"""DB 탭 화면 조회(db_views) 및 서버 DB API 관측(db_fetches) 저장·집계 모듈.

기존 AnalyticsStore의 일별 HMAC 방문자(daily_keys), 14일 보관 회전(_rotate),
secure_delete 프라이버시 정책을 그대로 공유하며, 운영 이벤트(events) 테이블과 분리 관리한다.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from math import floor
import sqlite3
from typing import Any, cast

from pob_ai.games import GameId


DB_GAMES = ("poe1", "poe2")
DB_SECTIONS = (
    "items",
    "gems",
    "classes",
    "passives",
    "socketables",
    "affixes",
    "history",
)
DB_EVENTS = ("list", "detail")
DB_FETCH_RESOURCES = (
    "index",
    "items",
    "gems",
    "socketables",
    "affixes",
    "history",
    "diff",
)
DB_FETCH_STATUSES = (200, 304)
_MAX_ITEM_ID_LEN = 160

DbLabelResolver = Callable[[GameId, str, str], tuple[str, str | None] | None]


def _bucket_start(timestamp: float, period: int) -> int:
    return floor(timestamp) // period * period


def initialize_db_usage_schema(db: sqlite3.Connection) -> None:
    """DB 조회 통계 전용 테이블 및 시계열 인덱스를 생성한다."""
    db.execute(
        """CREATE TABLE IF NOT EXISTS db_views (
               occurred_at REAL NOT NULL,
               day INTEGER NOT NULL,
               visitor BLOB,
               mobile INTEGER NOT NULL,
               game TEXT NOT NULL,
               section TEXT NOT NULL,
               event TEXT NOT NULL,
               item_id TEXT
           )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS db_views_occurred ON db_views(occurred_at)")
    db.execute(
        """CREATE TABLE IF NOT EXISTS db_fetches (
               occurred_at REAL NOT NULL,
               day INTEGER NOT NULL,
               visitor BLOB,
               game TEXT NOT NULL,
               resource TEXT NOT NULL,
               status INTEGER NOT NULL
           )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS db_fetches_occurred ON db_fetches(occurred_at)"
    )


def prune_db_usage(db: sqlite3.Connection, cutoff: int) -> None:
    """보관 기간(14일)을 초과한 DB 조회·요청 행을 제거한다."""
    db.execute("DELETE FROM db_views WHERE occurred_at < ?", (cutoff,))
    db.execute("DELETE FROM db_fetches WHERE occurred_at < ?", (cutoff,))


def validate_db_view_args(
    *, game: str, section: str, event: str, item_id: str | None
) -> str | None:
    """브라우저 DB 조회 이벤트의 고정 allowlist와 항목 ID 형식을 검증한다."""
    if game not in DB_GAMES:
        raise ValueError("Unknown analytics game")
    if section not in DB_SECTIONS:
        raise ValueError("Unknown DB analytics section")
    if event not in DB_EVENTS:
        raise ValueError("Unknown DB analytics event")
    if event == "list":
        if item_id is not None:
            raise ValueError("DB list view must not include item_id")
        return None
    if item_id is None:
        return None
    if not isinstance(item_id, str):
        raise ValueError("Invalid DB item_id")
    # 조용한 정규화(.strip) 대신 앞뒤 공백·비인쇄/제어/서식 문자(U+0085·U+009B·RLO·ZWSP 등)를 모두 fail-loud 거절한다.
    if (
        not item_id
        or len(item_id) > _MAX_ITEM_ID_LEN
        or item_id != item_id.strip()
        or not item_id.isprintable()
    ):
        raise ValueError("Invalid DB item_id")
    return item_id


def validate_db_fetch_args(*, game: str, resource: str, status: int) -> bool:
    """서버 DB API 관측 인자를 검증한다. 200/304 이외 상태는 기록하지 않는다."""
    if status not in DB_FETCH_STATUSES:
        return False
    if game not in DB_GAMES:
        raise ValueError("Unknown analytics game")
    if resource not in DB_FETCH_RESOURCES:
        raise ValueError("Unknown DB fetch resource")
    return True


def insert_db_view(
    db: sqlite3.Connection,
    *,
    stamp: float,
    day: int,
    visitor: bytes | None,
    mobile: bool,
    game: str,
    section: str,
    event: str,
    item_id: str | None,
) -> None:
    db.execute(
        """INSERT INTO db_views
               (occurred_at, day, visitor, mobile, game, section, event, item_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            stamp,
            day,
            visitor,
            int(bool(mobile) and visitor is not None),
            game,
            section,
            event,
            item_id,
        ),
    )


def insert_db_fetch(
    db: sqlite3.Connection,
    *,
    stamp: float,
    day: int,
    visitor: bytes | None,
    game: str,
    resource: str,
    status: int,
) -> None:
    db.execute(
        """INSERT INTO db_fetches
               (occurred_at, day, visitor, game, resource, status)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (stamp, day, visitor, game, resource, status),
    )


def _db_series(
    db: sqlite3.Connection, now: float, period: int, count: int, *, hour_sec: int
) -> list[dict[str, Any]]:
    end = _bucket_start(now, period)
    start = end - (count - 1) * period
    view_rows = db.execute(
        """
        SELECT day + CAST((occurred_at - day) / :period AS INTEGER) * :period AS bucket,
               COUNT(*) AS views,
               COUNT(DISTINCT visitor) AS uv,
               COUNT(*) FILTER (WHERE event = 'list') AS list,
               COUNT(*) FILTER (WHERE event = 'detail') AS detail
        FROM db_views
        WHERE occurred_at BETWEEN :start AND :now
        GROUP BY bucket
        """,
        {"start": start, "now": now, "period": period},
    )
    fetch_rows = db.execute(
        """
        SELECT day + CAST((occurred_at - day) / :period AS INTEGER) * :period AS bucket,
               COUNT(*) AS fetches
        FROM db_fetches
        WHERE occurred_at BETWEEN :start AND :now
        GROUP BY bucket
        """,
        {"start": start, "now": now, "period": period},
    )
    merged: dict[int, dict[str, int]] = {}
    for row in view_rows:
        bucket = int(row["bucket"])
        merged[bucket] = {
            "views": int(row["views"]),
            "uv": int(row["uv"]),
            "list": int(row["list"]),
            "detail": int(row["detail"]),
            "fetches": 0,
        }
    for row in fetch_rows:
        bucket = int(row["bucket"])
        entry = merged.setdefault(
            bucket, {"views": 0, "uv": 0, "list": 0, "detail": 0, "fetches": 0}
        )
        entry["fetches"] = int(row["fetches"])

    empty = {"views": 0, "uv": 0, "list": 0, "detail": 0, "fetches": 0}
    field, pattern = (
        ("hour", "%Y-%m-%dT%H:00:00Z") if period == hour_sec else ("date", "%Y-%m-%d")
    )
    return [
        {
            field: datetime.fromtimestamp(bucket, timezone.utc).strftime(pattern),
            **merged.get(bucket, empty),
        }
        for bucket in range(start, end + 1, period)
    ]


def query_db_usage_overview(
    db: sqlite3.Connection,
    stamp: float,
    *,
    today: int,
    hour_sec: int,
    day_sec: int,
    history_days: int,
    db_label_resolver: DbLabelResolver | None = None,
) -> dict[str, Any]:
    """트랜잭션 내 읽기 스냅샷에서 관리자 대시보드용 dbUsage 집계를 구성한다."""
    bounds = {
        "now": stamp,
        "today": today,
        "day_ago": stamp - day_sec,
        "week_ago": stamp - 7 * day_sec,
    }
    first_view = db.execute("SELECT MIN(occurred_at) FROM db_views").fetchone()[0]
    first_fetch = db.execute("SELECT MIN(occurred_at) FROM db_fetches").fetchone()[0]
    candidates = [ts for ts in (first_view, first_fetch) if ts is not None]
    first_observed_at = (
        datetime.fromtimestamp(min(candidates), timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        if candidates
        else None
    )

    view_summary = dict(
        db.execute(
            """
            SELECT COUNT(*) FILTER (WHERE occurred_at >= :today) AS todayViews,
                   COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :today) AS todayUv,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago) AS views24h,
                   COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago) AS uv24h,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND event = 'list') AS list24h,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND event = 'detail') AS detail24h,
                   COUNT(*) AS views7d,
                   COUNT(DISTINCT visitor) AS uv7d,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND game = 'poe1') AS poe1Views24h,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND game = 'poe2') AS poe2Views24h
            FROM db_views
            WHERE occurred_at BETWEEN :week_ago AND :now
            """,
            bounds,
        ).fetchone()
    )

    fetch_summary = dict(
        db.execute(
            """
            SELECT COUNT(*) FILTER (WHERE occurred_at >= :day_ago) AS fetches24h,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND status = 304) AS fetches304_24h,
                   COUNT(*) AS fetches7d
            FROM db_fetches
            WHERE occurred_at BETWEEN :week_ago AND :now
            """,
            bounds,
        ).fetchone()
    )

    # 최근 24시간 서버 DB API 요청 방문자 중 브라우저 화면 조회 비컨이 없는 방문자 비율(참고 지표)
    miss_row = db.execute(
        """
        WITH fetch_visitors AS (
            SELECT DISTINCT visitor FROM db_fetches
            WHERE occurred_at BETWEEN :day_ago AND :now AND visitor IS NOT NULL
        ),
        view_visitors AS (
            SELECT DISTINCT visitor FROM db_views
            WHERE occurred_at BETWEEN :day_ago AND :now AND visitor IS NOT NULL
        )
        SELECT (SELECT COUNT(*) FROM fetch_visitors) AS total_fetch_uv,
               (SELECT COUNT(*) FROM fetch_visitors f
                WHERE NOT EXISTS (SELECT 1 FROM view_visitors v WHERE v.visitor = f.visitor)) AS missing_uv
        """,
        bounds,
    ).fetchone()
    total_fetch_uv = int(miss_row["total_fetch_uv"] or 0)
    missing_uv = int(miss_row["missing_uv"] or 0)
    beacon_miss_pct = (
        round(100.0 * missing_uv / total_fetch_uv, 1) if total_fetch_uv > 0 else 0.0
    )

    section_rows = {
        row["section"]: {
            "section": str(row["section"]),
            "views24h": int(row["views24h"]),
            "list24h": int(row["list24h"]),
            "detail24h": int(row["detail24h"]),
            "uv24h": int(row["uv24h"]),
            "views7d": int(row["views7d"]),
            "poe1Views24h": int(row["poe1Views24h"]),
            "poe2Views24h": int(row["poe2Views24h"]),
        }
        for row in db.execute(
            """
            SELECT section,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago) AS views24h,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND event = 'list') AS list24h,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND event = 'detail') AS detail24h,
                   COUNT(DISTINCT visitor) FILTER (WHERE occurred_at >= :day_ago) AS uv24h,
                   COUNT(*) AS views7d,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND game = 'poe1') AS poe1Views24h,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND game = 'poe2') AS poe2Views24h
            FROM db_views
            WHERE occurred_at BETWEEN :week_ago AND :now
            GROUP BY section
            """,
            bounds,
        )
    }

    fetch_by_resource = {
        row["resource"]: {
            "resource": str(row["resource"]),
            "count24h": int(row["count24h"]),
            "notModified24h": int(row["notModified24h"]),
            "count7d": int(row["count7d"]),
            "poe1Count24h": int(row["poe1Count24h"]),
            "poe2Count24h": int(row["poe2Count24h"]),
        }
        for row in db.execute(
            """
            SELECT resource,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago) AS count24h,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND status = 304) AS notModified24h,
                   COUNT(*) AS count7d,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND game = 'poe1') AS poe1Count24h,
                   COUNT(*) FILTER (WHERE occurred_at >= :day_ago AND game = 'poe2') AS poe2Count24h
            FROM db_fetches
            WHERE occurred_at BETWEEN :week_ago AND :now
            GROUP BY resource
            """,
            bounds,
        )
    }

    top_items: list[dict[str, Any]] = []
    for row in db.execute(
        """
        SELECT game,
               section,
               item_id AS id,
               COUNT(*) FILTER (WHERE occurred_at >= :day_ago) AS views24h,
               COUNT(*) AS views7d
        FROM db_views
        WHERE occurred_at BETWEEN :week_ago AND :now
          AND event = 'detail'
          AND item_id IS NOT NULL
          AND section != 'history'
        GROUP BY game, section, item_id
        ORDER BY views7d DESC, views24h DESC, game ASC, section ASC, item_id ASC
        LIMIT 10
        """,
        bounds,
    ):
        game = cast(GameId, str(row["game"]))
        section = str(row["section"])
        item_id = str(row["id"])
        resolved = (
            db_label_resolver(game, section, item_id)
            if db_label_resolver is not None
            else None
        )
        name, name_ko = resolved if resolved is not None else (item_id, None)
        top_items.append(
            {
                "game": game,
                "section": section,
                "id": item_id,
                "name": name,
                "nameKo": name_ko,
                "views24h": int(row["views24h"]),
                "views7d": int(row["views7d"]),
            }
        )

    return {
        "firstObservedAt": first_observed_at,
        "summary": {
            "todayViews": int(view_summary["todayViews"]),
            "todayUv": int(view_summary["todayUv"]),
            "views24h": int(view_summary["views24h"]),
            "uv24h": int(view_summary["uv24h"]),
            "list24h": int(view_summary["list24h"]),
            "detail24h": int(view_summary["detail24h"]),
            "views7d": int(view_summary["views7d"]),
            "uv7d": int(view_summary["uv7d"]),
            "poe1Views24h": int(view_summary["poe1Views24h"]),
            "poe2Views24h": int(view_summary["poe2Views24h"]),
            "fetches24h": int(fetch_summary["fetches24h"]),
            "fetches304_24h": int(fetch_summary["fetches304_24h"]),
            "fetches7d": int(fetch_summary["fetches7d"]),
            "beaconMissPct24h": beacon_miss_pct,
        },
        "sections": [
            section_rows.get(
                sec,
                {
                    "section": sec,
                    "views24h": 0,
                    "list24h": 0,
                    "detail24h": 0,
                    "uv24h": 0,
                    "views7d": 0,
                    "poe1Views24h": 0,
                    "poe2Views24h": 0,
                },
            )
            for sec in DB_SECTIONS
        ],
        "hourly": _db_series(db, stamp, hour_sec, 24, hour_sec=hour_sec),
        "daily": _db_series(db, stamp, day_sec, history_days, hour_sec=hour_sec),
        "topItems": top_items,
        "fetches": [
            fetch_by_resource.get(
                res,
                {
                    "resource": res,
                    "count24h": 0,
                    "notModified24h": 0,
                    "count7d": 0,
                    "poe1Count24h": 0,
                    "poe2Count24h": 0,
                },
            )
            for res in DB_FETCH_RESOURCES
        ],
    }
