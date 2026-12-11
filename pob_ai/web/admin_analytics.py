"""Local usage counts with a separately keyed visitor identity for each UTC day."""

from __future__ import annotations

import hmac
import os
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
from .sqlite_wal import enable_wal


_HOUR = 3600
_DAY = 24 * _HOUR
_HISTORY_DAYS = 14
_FEATURES = ("import", "new", "recommend", "sin_ask", "feedback", "share_restore")


def _bucket_start(timestamp: float, period: int) -> int:
    return floor(timestamp) // period * period


def _latest_day(db: sqlite3.Connection) -> int | None:
    return db.execute("SELECT MAX(day) FROM daily_keys").fetchone()[0]


def _rotate(db: sqlite3.Connection, day: int) -> int:
    """Advance retention under the caller's write lock, including on an idle dashboard."""
    latest = _latest_day(db)
    if latest is not None and latest >= day:
        return latest
    db.execute("PRAGMA secure_delete=ON")
    db.execute("INSERT INTO daily_keys(day) VALUES (?)", (day,))
    db.execute("DELETE FROM daily_keys WHERE day < ?", (day - _DAY,))
    db.execute(
        "DELETE FROM events WHERE occurred_at < ?", (day - _HISTORY_DAYS * _DAY,)
    )
    prune_db_usage(db, day - _HISTORY_DAYS * _DAY)
    return day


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
                       translate_busy INTEGER NOT NULL DEFAULT 0
                   )"""
            )
            # 기존 집계가 5xx 전체를 계속 셀 수 있도록 모든 5xx는 error=500으로 남긴다.
            # busy는 503, 곧 실패가 아니라 빈 자리가 없어 거절한 요청이다(워커·호버 미리보기·임시 번역).
            # hover_busy와 translate_busy는 그 503이 호버 미리보기 또는 임시 번역 대기열에서 나왔음을 표시한다.
            # 이 열들이 생기기 전의 기록은 나중에 어느 쪽 거절인지 가려낼 수 없으므로 0으로 남는다.
            columns = {row[1] for row in db.execute("PRAGMA table_info(events)")}
            for column in ("hover_busy", "busy", "translate_busy"):
                if column not in columns:
                    db.execute(
                        f"ALTER TABLE events ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0"
                    )
            db.execute(
                "CREATE INDEX IF NOT EXISTS events_occurred ON events(occurred_at)"
            )
            initialize_db_usage_schema(db)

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
        hover_busy: bool = False,
        translate_busy: bool = False,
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
            pageview, feature, game = False, None, None
        elif not 200 <= status < 300:
            return
        elif feature is not None and feature not in _FEATURES:
            raise ValueError("Unknown analytics feature")
        elif game is not None and game not in ("poe1", "poe2"):
            raise ValueError("Unknown analytics game")
        elif not pageview and feature is None:
            game = None

        stamp = time.time() if now is None else now
        day = _bucket_start(stamp, _DAY)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = _rotate(db, day)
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
                        hover_busy, busy, translate_busy)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    stamp,
                    day,
                    visitor,
                    int(bool(mobile) and visitor is not None),
                    int(bool(pageview)),
                    feature,
                    game,
                    error,
                    int(status == 503 and hover_busy),
                    int(status == 503),
                    # 임시 번역 대기열이 가득 차 거절한 503만 표시한다. 다른 상태 코드는 표시하지 않는다.
                    int(status == 503 and translate_busy),
                ),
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
            latest = _rotate(db, day)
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
            latest = _rotate(db, day)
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

    def overview(
        self,
        now: float | None = None,
        *,
        db_label_resolver: DbLabelResolver | None = None,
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
            latest = _latest_day(db)
            if latest is not None and latest < today:
                db.execute("BEGIN IMMEDIATE")
                _rotate(db, today)
                db.commit()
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
                    SELECT feature AS name, COUNT(*) FILTER (WHERE occurred_at >= :day_ago)
                               AS count24h, COUNT(*) AS count7d
                    FROM events WHERE occurred_at BETWEEN :week_ago AND :now
                        AND feature IS NOT NULL GROUP BY feature
                    """,
                    bounds,
                )
            }
            db_usage = query_db_usage_overview(
                db,
                stamp,
                today=today,
                hour_sec=_HOUR,
                day_sec=_DAY,
                history_days=_HISTORY_DAYS,
                db_label_resolver=db_label_resolver,
            )
        active = summary.pop("activeVisitors5m")
        mobile = summary.pop("mobileUv")
        summary["mobileRatioPct"] = (
            round(100 * mobile / summary["uv24h"], 1) if summary["uv24h"] else 0.0
        )
        return {
            "activeVisitors5m": active,
            "summary": summary,
            "hourly": hourly,
            "daily": daily,
            "features": [
                feature_counts.get(name, {"name": name, "count24h": 0, "count7d": 0})
                for name in _FEATURES
            ],
            "dbUsage": db_usage,
        }
