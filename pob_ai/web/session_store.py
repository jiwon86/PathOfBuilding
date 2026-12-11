"""Private SQLite snapshots for the most recently used web sessions."""

from __future__ import annotations

import json
import sqlite3
import zlib
from collections.abc import Iterator
from contextlib import closing, contextmanager
from math import isfinite
from pathlib import Path
from threading import RLock
from typing import Any

from .sqlite_wal import enable_wal


DEFAULT_SESSION_DIR = Path(__file__).resolve().parents[1] / "out" / "web_sessions"
DEFAULT_SESSION_STORE_LIMIT = 20
_METADATA_COLUMNS = "session_id, revision, name, game, summary, created_at, updated_at"
_NEXT_ACCESS = "(SELECT COALESCE(MAX(access_order), 0) + 1 FROM sessions)"
_BUSY_SECONDS = 30
#: A snapshot holds the build and every undo step's XML (2.7 MB of JSON at the 40-step limit),
#: and it is compressed again on every edit. Level 1 takes 12 ms there where the default level
#: took 29 ms, for 23% more bytes; any level reads back the same way.
_SNAPSHOT_COMPRESSION_LEVEL = 1
#: 저장해 두는 상태 응답(gzip)의 최대 크기. 이보다 큰 상태는 캐시하지 않고 그때마다 다시 만든다.
_MAX_STATE_GZIP_BYTES = 2 * 1024 * 1024
#: 세션 행에 붙는 상태 응답 캐시 열과 소유자 해시 열. 기존 DB는 ALTER TABLE로 보완한다.
_STATE_CACHE_COLUMNS = (
    ("state_cache_key", "TEXT"),
    ("state_etag", "TEXT"),
    ("state_gzip", "BLOB"),
)
_EXTRA_COLUMNS = (
    ("owner_hash", "TEXT"),
    *_STATE_CACHE_COLUMNS,
)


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
        self._writer_lock = RLock()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            self._path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
        with self._connection() as db:
            enable_wal(db)
        with self._write() as db:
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
                    snapshot BLOB NOT NULL,
                    owner_hash TEXT,
                    state_cache_key TEXT,
                    state_etag TEXT,
                    state_gzip BLOB
                )
                """
            )
            # 상태 캐시/소유자 열이 생기기 전에 만든 DB에는 열을 덧붙인다. 기존 행은 NULL이다.
            columns = {row["name"] for row in db.execute("PRAGMA table_info(sessions)")}
            for column, kind in _EXTRA_COLUMNS:
                if column not in columns:
                    db.execute(f"ALTER TABLE sessions ADD COLUMN {column} {kind}")
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_access_order "
                "ON sessions(access_order DESC)"
            )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        with closing(
            sqlite3.connect(self._path, timeout=_BUSY_SECONDS, isolation_level=None)
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute(f"PRAGMA busy_timeout = {_BUSY_SECONDS * 1000}")
            db.execute("PRAGMA synchronous = NORMAL")
            yield db

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        with self._connection() as db:
            db.execute("PRAGMA query_only = ON")
            yield db

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        # Opening a connection costs most of a millisecond; writers wait only for the transaction.
        with self._connection() as db, self._writer_lock, db:
            db.execute("BEGIN IMMEDIATE")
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

        owner_hash = record.get("ownerHash")
        if owner_hash is not None and (
            not isinstance(owner_hash, str) or not owner_hash
        ):
            raise ValueError("Session owner hash must be None or a nonempty string")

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
            "owner_hash": owner_hash,
            "snapshot": zlib.compress(
                _json(snapshot).encode("utf-8"), _SNAPSHOT_COMPRESSION_LEVEL
            ),
        }

        with self._write() as db:
            if expected_revision is None:
                # 새 행의 상태 캐시 열은 NULL(캐시 없음)로 시작하고, owner_hash는 생성 시점에만 기록한다.
                written = db.execute(
                    f"""
                    INSERT INTO sessions ({_METADATA_COLUMNS}, access_order, snapshot, owner_hash)
                    VALUES (:sid, :revision, :name, :game, :summary, :created, :updated,
                            {_NEXT_ACCESS}, :snapshot, :owner_hash)
                    ON CONFLICT(session_id) DO NOTHING
                    """,
                    values,
                )
            else:
                # 새 revision의 상태는 아직 만들어지지 않았으므로 이전 revision의 상태 캐시를 같은
                # 트랜잭션에서 비운다. 그래야 편집 뒤에 예전 상태가 응답될 수 없다.
                written = db.execute(
                    f"""
                    UPDATE sessions
                    SET revision = :revision, name = :name, game = :game, summary = :summary,
                        updated_at = :updated, access_order = {_NEXT_ACCESS}, snapshot = :snapshot,
                        state_cache_key = NULL, state_etag = NULL, state_gzip = NULL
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

    def _accessed(
        self, sid: str, *, touch: bool, snapshot: bool = False
    ) -> sqlite3.Row | None:
        columns = (
            f"{_METADATA_COLUMNS}, snapshot, owner_hash" if snapshot else "revision"
        )
        select = f"SELECT {columns} FROM sessions WHERE session_id = ?"
        with self._read() as db:
            if not touch:
                return db.execute(select, (sid,)).fetchone()
            row = db.execute(
                f"SELECT {columns}, access_order = (SELECT MAX(access_order) FROM sessions) "
                "AS newest FROM sessions WHERE session_id = ?",
                (sid,),
            ).fetchone()
            if row is None or row["newest"]:
                return row
        with self._write() as db:
            db.execute(
                f"UPDATE sessions SET access_order = {_NEXT_ACCESS} WHERE session_id = ? "
                "AND access_order < (SELECT MAX(access_order) FROM sessions)",
                (sid,),
            )
            return db.execute(select, (sid,)).fetchone()

    def access(self, sid: str, *, touch: bool = True) -> int | None:
        """Read the current revision, optionally refreshing the durable access order."""
        row = self._accessed(sid, touch=touch)
        return int(row["revision"]) if row is not None else None

    def metadata(self, sid: str) -> dict[str, Any] | None:
        """Read one share card without loading the snapshot or refreshing eviction order."""
        with self._read() as db:
            row = db.execute(
                f"SELECT {_METADATA_COLUMNS} FROM sessions WHERE session_id = ?", (sid,)
            ).fetchone()
        return _metadata(row) if row is not None else None

    def owner_hash(self, sid: str) -> tuple[bool, str | None]:
        """XML을 복호화하거나 LRU 순서를 바꾸지 않고 세션 존재 여부와 소유자 해시만 조회한다."""
        with self._read() as db:
            row = db.execute(
                "SELECT owner_hash FROM sessions WHERE session_id = ?", (sid,)
            ).fetchone()
        if row is None:
            return False, None
        return True, row["owner_hash"]

    def get(self, sid: str, *, touch: bool = True) -> dict[str, Any] | None:
        """Restore one full snapshot, optionally refreshing the durable access order."""
        row = self._accessed(sid, touch=touch, snapshot=True)
        if row is None:
            return None
        snapshot = json.loads(zlib.decompress(row["snapshot"]))
        result = {**_metadata(row), **snapshot}
        if row["owner_hash"] is not None:
            result["ownerHash"] = row["owner_hash"]
        return result

    def get_state_blob(
        self, sid: str, *, revision: int, cache_key: str
    ) -> tuple[str, bytes] | None:
        """revision과 cache_key가 저장된 상태 캐시와 모두 같으면 (etag, gzip 바이트)를, 아니면 None을 돌려준다.

        읽기 전용 연결에서 읽고 access_order(축출 순서)는 바꾸지 않는다.
        """
        if type(revision) is not int:
            return None
        with self._read() as db:
            row = db.execute(
                "SELECT state_etag, state_gzip FROM sessions "
                "WHERE session_id = ? AND revision = ? AND state_cache_key = ?",
                (sid, revision, cache_key),
            ).fetchone()
        if row is None or row["state_etag"] is None or row["state_gzip"] is None:
            return None
        return row["state_etag"], bytes(row["state_gzip"])

    def put_state_blob(
        self,
        sid: str,
        *,
        revision: int,
        cache_key: str,
        etag: str,
        gzipped: bytes,
    ) -> bool:
        """세션 행이 아직 이 revision일 때만 상태 응답 캐시를 저장하고, 저장했는지 돌려준다.

        그사이 편집이 revision을 올렸거나 세션이 지워졌다면 저장하지 않는다. 늦게 끝난 요청이
        예전 상태를 새 revision에 덮어쓰지 못하게 하기 위해서다. bytes가 아니거나 2 MiB를 넘는
        gzip, 빈 cache_key·etag도 저장하지 않는다. access_order(축출 순서)는 바꾸지 않는다.
        """
        if (
            not isinstance(gzipped, bytes)
            or len(gzipped) > _MAX_STATE_GZIP_BYTES
            or not isinstance(cache_key, str)
            or not cache_key
            or not isinstance(etag, str)
            or not etag
            or type(revision) is not int
        ):
            return False
        with self._write() as db:
            written = db.execute(
                "UPDATE sessions SET state_cache_key = ?, state_etag = ?, state_gzip = ? "
                "WHERE session_id = ? AND revision = ?",
                (cache_key, etag, gzipped, sid, revision),
            )
            return written.rowcount == 1

    def delete(self, sid: str) -> bool:
        with self._write() as db:
            return (
                db.execute("DELETE FROM sessions WHERE session_id = ?", (sid,)).rowcount
                == 1
            )

    def count(self) -> int:
        with self._read() as db:
            return db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]

    def list_metadata(self) -> list[dict[str, Any]]:
        """List most recently accessed sessions without reading XML or history."""
        with self._read() as db:
            rows = db.execute(
                f"SELECT {_METADATA_COLUMNS} FROM sessions ORDER BY access_order DESC LIMIT ?",
                (self._limit,),
            ).fetchall()
        return [_metadata(row) for row in rows]
