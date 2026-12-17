"""정복전 성채 좌표, 전황 스냅샷과 점령·공성 이벤트를 저장한다."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from typing import Any
import zlib

from .sqlite_wal import enable_wal

_CODES = {"Ezomyte": "E", "Maraketh": "M", "Karui": "K", "Neutral": "N"}
_CHECKPOINT = timedelta(minutes=30)
_RETENTION = timedelta(days=7)
_WINDOWS = {"24h": timedelta(days=1), "7d": _RETENTION}
_EVENTS = """
    SELECT id, snapshot_id AS snapshotId, occurred_at AS occurredAt,
           castle_index AS castleIndex, event_type AS eventType,
           prev_faction AS prevFaction, new_faction AS newFaction,
           prev_account AS prevAccount, new_account AS newAccount,
           prev_strength AS prevStrength, new_strength AS newStrength
    FROM war_events
"""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _utc(value: datetime) -> str:
    return (
        value.astimezone(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def _changes(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    changes = []
    if old["faction"] == "Neutral" and new["faction"] != "Neutral":
        changes.append("first_capture")
    elif old["faction"] != new["faction"]:
        changes.append("faction_flip")
    elif old["account"] != new["account"]:
        changes.append("lord_change")
    if old["underAttack"] != new["underAttack"]:
        changes.append("siege_start" if new["underAttack"] else "siege_end")
    return changes


def _record_events(
    db: sqlite3.Connection,
    previous: bytes,
    castles: list[dict[str, Any]],
    snapshot_id: int,
    captured_at: str,
) -> None:
    before = {
        row["index"]: row for row in json.loads(zlib.decompress(previous))["castles"]
    }
    unseen = {
        "faction": "Neutral",
        "account": None,
        "relativeStrength": None,
        "underAttack": False,
    }
    for castle in castles:
        old = before.get(castle["index"], unseen)
        for change in _changes(old, castle):
            db.execute(
                """INSERT INTO war_events (
                    snapshot_id, occurred_at, castle_index, event_type,
                    prev_faction, new_faction, prev_account, new_account,
                    prev_strength, new_strength
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    snapshot_id,
                    captured_at,
                    castle["index"],
                    change,
                    old["faction"],
                    castle["faction"],
                    old["account"],
                    castle["account"],
                    old["relativeStrength"],
                    castle["relativeStrength"],
                ),
            )


class WarStore:
    """새 전황과 좌표 확정, 이벤트 발생을 한 트랜잭션으로 반영한다."""

    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            enable_wal(db)
            # 오래된 프레임을 정리한 뒤에도 각 이벤트는 원래의 스냅샷 번호를 보존한다.
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS war_snapshots (
                    id INTEGER PRIMARY KEY,
                    captured_at TEXT NOT NULL,
                    fetched_at TEXT NOT NULL,
                    last_update TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    total_castles INTEGER NOT NULL,
                    faction_counts_json TEXT NOT NULL,
                    payload_compressed BLOB NOT NULL,
                    castles_compressed BLOB NOT NULL
                );
                CREATE INDEX IF NOT EXISTS war_snapshot_time ON war_snapshots(captured_at);
                CREATE TABLE IF NOT EXISTS war_events (
                    id INTEGER PRIMARY KEY,
                    snapshot_id INTEGER NOT NULL,
                    occurred_at TEXT NOT NULL,
                    castle_index INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    prev_faction TEXT NOT NULL,
                    new_faction TEXT NOT NULL,
                    prev_account TEXT,
                    new_account TEXT,
                    prev_strength REAL,
                    new_strength REAL
                );
                CREATE INDEX IF NOT EXISTS war_event_time ON war_events(occurred_at);
                CREATE INDEX IF NOT EXISTS war_event_castle ON war_events(castle_index, id);
                CREATE TABLE IF NOT EXISTS war_castle_coords (
                    castle_index INTEGER PRIMARY KEY,
                    block_x REAL NOT NULL,
                    block_y REAL NOT NULL,
                    is_estimated INTEGER NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._path)
        db.row_factory = sqlite3.Row
        return db

    def coords(self) -> dict[int, tuple[float, float]]:
        """새로 보간할 때 재사용할 수 있는 공식 좌표만 반환한다."""
        with closing(self._connect()) as db:
            return {
                row[0]: (row[1], row[2])
                for row in db.execute(
                    "SELECT castle_index, block_x, block_y FROM war_castle_coords WHERE is_estimated=0"
                )
            }

    def latest(self) -> dict[str, Any] | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT payload_compressed FROM war_snapshots ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return json.loads(zlib.decompress(row[0])) if row else None

    def save(self, state: dict[str, Any]) -> bool:
        """변경분 또는 30분 체크포인트를 저장한다. 중복 응답이면 False를 반환한다."""
        meta = state["meta"]
        updated = datetime.fromisoformat(meta["lastUpdate"])
        fetched = datetime.fromisoformat(meta["fetchedAt"])
        castles = sorted(state["castles"], key=lambda c: c["index"])
        digest = sha256(
            json.dumps(castles, sort_keys=True, allow_nan=False).encode()
        ).hexdigest()
        captured_at = _utc(updated)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute(
                "SELECT captured_at, fetched_at, last_update, payload_hash, payload_compressed "
                "FROM war_snapshots ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if previous:
                last_update = datetime.fromisoformat(previous["last_update"])
                if updated < last_update:
                    raise ValueError("이전 전황보다 오래된 정복전 응답입니다.")
                if (
                    updated == last_update
                    and digest == previous["payload_hash"]
                    and fetched - datetime.fromisoformat(previous["fetched_at"])
                    < _CHECKPOINT
                ):
                    return False
                # 동일한 공식 시각에 수치가 바뀌거나 체크포인트가 생기면 수집 시각으로 구분한다.
                if captured_at <= previous["captured_at"]:
                    captured_at = max(previous["captured_at"], _utc(fetched))

            # 타임랩스 조회 시 매번 7일치 상세 상태와 순위표를 복원하지 않는다.
            compact = {
                c["index"]: [
                    _CODES[c["faction"]],
                    round(c["relativeStrength"], 4),
                    c["commanders"],
                    c["account"],
                    int(c["underAttack"]),
                ]
                for c in castles
            }
            row = db.execute(
                """INSERT INTO war_snapshots (
                    captured_at, fetched_at, last_update, payload_hash, total_castles,
                    faction_counts_json, payload_compressed, castles_compressed
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
                (
                    captured_at,
                    meta["fetchedAt"],
                    meta["lastUpdate"],
                    digest,
                    len(castles),
                    _json(state["factions"]),
                    zlib.compress(_json(state).encode()),
                    zlib.compress(_json(compact).encode()),
                ),
            ).fetchone()
            db.executemany(
                """INSERT INTO war_castle_coords (
                    castle_index, block_x, block_y, is_estimated, first_seen_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(castle_index) DO UPDATE SET
                    block_x=excluded.block_x, block_y=excluded.block_y,
                    is_estimated=excluded.is_estimated, updated_at=excluded.updated_at
                WHERE war_castle_coords.is_estimated=1 AND (
                    excluded.is_estimated=0 OR block_x<>excluded.block_x OR block_y<>excluded.block_y
                )""",
                (
                    (
                        c["index"],
                        c["blockX"],
                        c["blockY"],
                        c["isEstimatedCoords"],
                        meta["fetchedAt"],
                        meta["fetchedAt"],
                    )
                    for c in castles
                ),
            )
            if previous:
                _record_events(
                    db, previous["payload_compressed"], castles, row[0], captured_at
                )
                # 이번 저장으로 7일 경계를 지난 구간만 읽고 UTC 정시 이후 첫 프레임을 남긴다.
                previous_cutoff = (
                    datetime.fromisoformat(previous["fetched_at"]) - _RETENTION
                )
                db.execute(
                    """DELETE FROM war_snapshots
                       WHERE captured_at >= ?1 AND captured_at < ?2 AND id NOT IN (
                           SELECT min(id) FROM war_snapshots
                           WHERE captured_at >= ?1 AND captured_at < ?2
                           GROUP BY substr(captured_at, 1, 13)
                       )""",
                    (_utc(previous_cutoff)[:13], _utc(fetched - _RETENTION)),
                )
        return True

    def summary(self) -> dict[str, Any]:
        with closing(self._connect()) as db:
            return dict(
                db.execute(
                    """SELECT count(*) AS snapshotCount, min(captured_at) AS firstCapturedAt,
                          max(captured_at) AS lastCapturedAt,
                          (SELECT count(*) FROM war_events) AS eventCount FROM war_snapshots"""
                ).fetchone()
            )

    def events(
        self, limit: int, castle_index: int | None = None
    ) -> list[dict[str, Any]]:
        with closing(self._connect()) as db:
            if castle_index is None:
                rows = db.execute(_EVENTS + " ORDER BY id DESC LIMIT ?", (limit,))
            else:
                rows = db.execute(
                    _EVENTS + " WHERE castle_index=? ORDER BY id DESC LIMIT ?",
                    (castle_index, limit),
                )
            return [dict(row) for row in rows]

    def history_json(self, window: str, now: datetime) -> bytes:
        """기간 내 프레임, 이벤트, 요약을 같은 읽기 시점의 JSON으로 조립한다."""
        period = (_utc(now - _WINDOWS[window]), _utc(now))
        out = BytesIO()
        out.write(b'{"window":' + _json(window).encode() + b',"frames":[')
        count = 0
        first = last = None
        with closing(self._connect()) as db, db:
            db.execute("BEGIN")
            for row in db.execute(
                """SELECT id, captured_at, faction_counts_json, castles_compressed
                   FROM war_snapshots WHERE captured_at BETWEEN ? AND ?
                   ORDER BY captured_at, id""",
                period,
            ):
                if count:
                    out.write(b",")
                else:
                    first = row["captured_at"]
                last = row["captured_at"]
                count += 1
                out.write(b'{"id":' + str(row["id"]).encode())
                out.write(b',"capturedAt":' + _json(last).encode())
                out.write(b',"factions":' + row["faction_counts_json"].encode())
                out.write(b',"castles":')
                out.write(zlib.decompress(row["castles_compressed"]))
                out.write(b"}")
            out.write(b'],"events":[')
            events = db.execute(
                _EVENTS
                + " WHERE occurred_at BETWEEN ? AND ? ORDER BY occurred_at DESC, id DESC",
                period,
            )
            for n, event in enumerate(events):
                if n:
                    out.write(b",")
                out.write(_json(dict(event)).encode())
        summary = {
            "snapshotCount": count,
            "firstCapturedAt": first,
            "lastCapturedAt": last,
        }
        out.write(b'],"summary":' + _json(summary).encode() + b"}")
        return out.getvalue()
