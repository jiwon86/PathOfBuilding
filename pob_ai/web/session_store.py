"""Private SQLite snapshots for the most recently used web sessions."""

from __future__ import annotations

import json
import sqlite3
import zlib
from collections.abc import Iterator
from contextlib import closing, contextmanager
from math import isfinite
from pathlib import Path
from typing import Any

from .sqlite_wal import enable_wal


DEFAULT_SESSION_DIR = Path(__file__).resolve().parents[1] / "out" / "web_sessions"
DEFAULT_SESSION_STORE_LIMIT = 20
_METADATA_COLUMNS = "session_id, revision, name, game, summary, created_at, updated_at"
_NEXT_ACCESS = "(SELECT COALESCE(MAX(access_order), 0) + 1 FROM sessions)"


class SessionConflict(RuntimeError):
    """The session already exists or its saved revision no longer matches."""


def _metadata(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "sessionId": row["session_id"],
        "revision": row["revision"],
        "name": row["name"],
        "game": row["game"],
        "summary": json.loads(row["summary"]),
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class SessionStore:
    """Persist build and history together, with a durable access order for eviction."""

    def __init__(
        self, directory: Path, *, limit: int = DEFAULT_SESSION_STORE_LIMIT
    ) -> None:
        if type(limit) is not int or limit < 1:
            raise ValueError("The session store limit must be a positive integer")
        self._limit = limit
        self._path = directory / "sessions.sqlite3"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            self._path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
        with self._connection() as db:
            enable_wal(db)
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY NOT NULL,
                    revision INTEGER NOT NULL CHECK (revision >= 0),
                    name TEXT NOT NULL,
                    game TEXT NOT NULL CHECK (game IN ('poe1', 'poe2')),
                    summary TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    access_order INTEGER NOT NULL,
                    snapshot BLOB NOT NULL
                )
                """
            )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        with (
            closing(sqlite3.connect(self._path, isolation_level="IMMEDIATE")) as db,
            db,
        ):
            db.row_factory = sqlite3.Row
            yield db

    def save(
        self, record: dict[str, Any], *, expected_revision: int | None
    ) -> tuple[str, ...]:
        """Persist a revision and return the session IDs evicted by the same transaction."""
        sid, revision = record["sessionId"], record["revision"]
        if not isinstance(sid, str) or not sid:
            raise ValueError("Session ID must be a nonempty string")
        if type(revision) is not int or revision < 0:
            raise ValueError("Session revision must be a nonnegative integer")
        if expected_revision is not None and (
            type(expected_revision) is not int or not 0 <= expected_revision < revision
        ):
            raise ValueError("A session update must advance its expected revision")

        if not isinstance(record["xml"], str) or not isinstance(
            record["summary"], dict
        ):
            raise ValueError(
                "A session snapshot requires XML text and a summary object"
            )
        if any(
            type(record[key]) not in (int, float) or not isfinite(record[key])
            for key in ("createdAt", "updatedAt")
        ):
            raise ValueError("Session timestamps must be finite numbers")

        snapshot = {key: record[key] for key in ("xml", "history")}
        if "treeStamp" in record:
            snapshot["treeStamp"] = record["treeStamp"]
        values = {
            "sid": sid,
            "revision": revision,
            "expected": expected_revision,
            "name": record["name"],
            "game": record["game"],
            "summary": _json(record["summary"]),
            "created": record["createdAt"],
            "updated": record["updatedAt"],
            "snapshot": zlib.compress(_json(snapshot).encode("utf-8")),
        }

        with self._connection() as db:
            if expected_revision is None:
                written = db.execute(
                    f"""
                    INSERT INTO sessions ({_METADATA_COLUMNS}, access_order, snapshot)
                    VALUES (:sid, :revision, :name, :game, :summary, :created, :updated,
                            {_NEXT_ACCESS}, :snapshot)
                    ON CONFLICT(session_id) DO NOTHING
                    """,
                    values,
                )
            else:
                written = db.execute(
                    f"""
                    UPDATE sessions
                    SET revision = :revision, name = :name, game = :game, summary = :summary,
                        updated_at = :updated, access_order = {_NEXT_ACCESS}, snapshot = :snapshot
                    WHERE session_id = :sid AND revision = :expected
                    """,
                    values,
                )
            if written.rowcount != 1:
                raise SessionConflict("The saved web session was changed or removed")
            evicted = db.execute(
                """
                DELETE FROM sessions WHERE session_id IN (
                    SELECT session_id FROM sessions ORDER BY access_order DESC LIMIT -1 OFFSET ?
                )
                RETURNING session_id
                """,
                (self._limit,),
            ).fetchall()
            return tuple(row["session_id"] for row in evicted)

    def _accessed(self, sid: str, *, snapshot: bool = False) -> sqlite3.Row | None:
        columns = f"{_METADATA_COLUMNS}, snapshot" if snapshot else "revision"
        with self._connection() as db:
            db.execute(
                f"UPDATE sessions SET access_order = {_NEXT_ACCESS} WHERE session_id = ?",
                (sid,),
            )
            return db.execute(
                f"SELECT {columns} FROM sessions WHERE session_id = ?", (sid,)
            ).fetchone()

    def access(self, sid: str) -> int | None:
        """Update access order and read the current revision without loading a snapshot."""
        row = self._accessed(sid)
        return int(row["revision"]) if row is not None else None

    def metadata(self, sid: str) -> dict[str, Any] | None:
        """Read one share card without loading the snapshot or refreshing eviction order."""
        with self._connection() as db:
            row = db.execute(
                f"SELECT {_METADATA_COLUMNS} FROM sessions WHERE session_id = ?", (sid,)
            ).fetchone()
        return _metadata(row) if row is not None else None

    def get(self, sid: str) -> dict[str, Any] | None:
        """Restore one full snapshot and count it as accessed."""
        row = self._accessed(sid, snapshot=True)
        if row is None:
            return None
        snapshot = json.loads(zlib.decompress(row["snapshot"]))
        return {**_metadata(row), **snapshot}

    def delete(self, sid: str) -> bool:
        with self._connection() as db:
            return (
                db.execute("DELETE FROM sessions WHERE session_id = ?", (sid,)).rowcount
                == 1
            )

    def count(self) -> int:
        with self._connection() as db:
            return db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]

    def list_metadata(self) -> list[dict[str, Any]]:
        """List most recently accessed sessions without reading XML or history."""
        with self._connection() as db:
            rows = db.execute(
                f"SELECT {_METADATA_COLUMNS} FROM sessions ORDER BY access_order DESC LIMIT ?",
                (self._limit,),
            ).fetchall()
        return [_metadata(row) for row in rows]
