"""Restart, access order and transaction contracts for the web session store."""

from __future__ import annotations

import gzip
import json
import sqlite3
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest

from pob_ai.web.session_store import SessionConflict, SessionStore


def _record(sid: str, *, revision: int = 0, updated: float = 2.0) -> dict[str, Any]:
    return {
        "sessionId": sid,
        "revision": revision,
        "name": "복구할 빌드",
        "game": "poe2",
        "summary": {"className": "Sorceress", "level": 90},
        "createdAt": 1.0,
        "updatedAt": updated,
        "xml": f"<build name='{sid}' revision='{revision}'>Private build XML</build>",
        "history": {"undo": ["<build>Previous private snapshot</build>"], "redo": []},
        "treeStamp": [[1, 2, 3, 4], None],
    }


def test_reopen_restores_one_snapshot_and_keeps_it_out_of_the_list(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path)
    record = _record("resumable")
    store.save(record, expected_revision=None)
    reopened = SessionStore(tmp_path)

    assert reopened.get("resumable") == record
    assert reopened.list_metadata() == [
        {
            key: record[key]
            for key in (
                "sessionId",
                "revision",
                "name",
                "game",
                "summary",
                "createdAt",
                "updatedAt",
            )
        }
    ]
    (database,) = tmp_path.glob("*.sqlite3")
    payload = database.read_bytes()
    assert (
        b"Private build XML" not in payload
        and b"Previous private snapshot" not in payload
    )

    assert reopened.delete("resumable")
    assert not reopened.delete("resumable")
    assert store.get("resumable") is None and store.access("resumable") is None
    with pytest.raises(SessionConflict):
        store.save(_record("resumable", revision=1), expected_revision=0)


def test_access_get_and_save_control_the_durable_twenty_entry_limit(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path)
    for i in range(20):
        assert (
            store.save(_record(str(i), updated=float(i + 100)), expected_revision=None)
            == ()
        )

    reopened = SessionStore(tmp_path)
    assert reopened.access("0") == 0
    assert reopened.get("1") is not None
    assert (
        reopened.save(_record("2", revision=1, updated=102.1), expected_revision=0)
        == ()
    )
    assert reopened.save(_record("20"), expected_revision=None) == ("3",)
    assert reopened.save(_record("21"), expected_revision=None) == ("4",)

    metadata = store.list_metadata()
    assert len(metadata) == 20
    assert [row["sessionId"] for row in metadata[:5]] == ["21", "20", "2", "1", "0"]
    assert [row["updatedAt"] for row in metadata[2:5]] == [102.1, 101.0, 100.0]
    assert store.get("3") is None and store.get("4") is None
    with pytest.raises(SessionConflict):
        store.save(_record("3", revision=1), expected_revision=0)


def test_competing_inserts_and_revision_updates_each_publish_one_winner(
    tmp_path: Path,
) -> None:
    stores = (SessionStore(tmp_path), SessionStore(tmp_path))

    def race(revision: int, expected: int | None) -> None:
        ready = Barrier(len(stores))

        def write(index: int) -> str | None:
            name = f"Writer {index}"
            ready.wait(timeout=5)
            try:
                stores[index].save(
                    {**_record("shared", revision=revision), "name": name},
                    expected_revision=expected,
                )
            except SessionConflict:
                return None
            return name

        with ThreadPoolExecutor(max_workers=len(stores)) as pool:
            winners = [
                name for name in pool.map(write, range(len(stores))) if name is not None
            ]
        assert len(winners) == 1
        restored = stores[0].get("shared")
        assert restored and (restored["revision"], restored["name"]) == (
            revision,
            winners[0],
        )

    race(0, None)
    race(1, 0)


def test_failed_eviction_rolls_back_the_new_snapshot(tmp_path: Path) -> None:
    store = SessionStore(tmp_path, limit=1)
    store.save(_record("kept"), expected_revision=None)
    (database,) = tmp_path.glob("*.sqlite3")
    with closing(sqlite3.connect(database)) as db, db:
        db.execute(
            """
            CREATE TRIGGER fail_eviction BEFORE DELETE ON sessions
            BEGIN
                SELECT RAISE(ABORT, 'eviction failed');
            END
            """
        )

    with pytest.raises(sqlite3.IntegrityError, match="eviction failed"):
        store.save(_record("new"), expected_revision=None)
    assert store.get("new") is None
    assert store.get("kept") == _record("kept")


def test_read_only_access_proceeds_during_writer_and_does_not_reorder(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path)
    store.save(_record("older"), expected_revision=None)
    store.save(_record("latest"), expected_revision=None)
    (database,) = tmp_path.glob("*.sqlite3")
    with closing(sqlite3.connect(database)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        # An attempted write here would block on this independent connection.
        with ThreadPoolExecutor(max_workers=2) as pool:
            older = pool.submit(store.get, "older", touch=False)
            latest = pool.submit(store.access, "latest")
            try:
                assert older.result(timeout=3) == _record("older")
                assert latest.result(timeout=3) == 0
            finally:
                writer.rollback()
    assert [row["sessionId"] for row in store.list_metadata()] == ["latest", "older"]


def test_concurrent_save_touch_and_read_across_two_stores(tmp_path: Path) -> None:
    stores = (SessionStore(tmp_path), SessionStore(tmp_path))
    count, revisions = 12, 8
    start = Barrier(count)

    def edit(index: int) -> None:
        writer, reader = stores[index % 2], stores[(index + 1) % 2]
        sid = str(index)
        writer.save(_record(sid), expected_revision=None)
        start.wait(timeout=10)
        for revision in range(1, revisions + 1):
            writer.save(_record(sid, revision=revision), expected_revision=revision - 1)
            other = str((index + 1) % count)
            assert reader.access(other) is not None
            assert reader.get(sid, touch=False) == _record(sid, revision=revision)

    with ThreadPoolExecutor(max_workers=count) as pool:
        list(pool.map(edit, range(count)))
    assert {row["sessionId"]: row["revision"] for row in stores[0].list_metadata()} == {
        str(i): revisions for i in range(count)
    }


def test_state_blob_survives_a_restart_and_is_dropped_by_the_next_edit(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path)
    store.save(_record("shared"), expected_revision=None)
    blob = gzip.compress(b'{"sessionId":"shared","revision":0}')
    assert store.put_state_blob(
        "shared", revision=0, cache_key="tree-a", etag='"e0"', gzipped=blob
    )

    # 재시작(새 저장소 객체)해도 같은 revision과 키라면 엔진 없이 그대로 읽힌다.
    reopened = SessionStore(tmp_path)
    assert reopened.get_state_blob("shared", revision=0, cache_key="tree-a") == (
        '"e0"',
        blob,
    )
    # 키(트리 파일·PoB 버전 등)나 revision이 다르면 캐시를 쓰지 않는다.
    assert reopened.get_state_blob("shared", revision=0, cache_key="tree-b") is None
    assert reopened.get_state_blob("shared", revision=1, cache_key="tree-a") is None

    # 편집으로 revision이 오르면 예전 상태는 지워지고, 늦게 도착한 예전 revision의 저장은 거절된다.
    reopened.save(_record("shared", revision=1), expected_revision=0)
    assert reopened.get_state_blob("shared", revision=0, cache_key="tree-a") is None
    assert reopened.get_state_blob("shared", revision=1, cache_key="tree-a") is None
    assert not reopened.put_state_blob(
        "shared", revision=0, cache_key="tree-a", etag='"e0"', gzipped=blob
    )
    assert reopened.put_state_blob(
        "shared", revision=1, cache_key="tree-a", etag='"e1"', gzipped=blob
    )
    assert store.get_state_blob("shared", revision=1, cache_key="tree-a") == (
        '"e1"',
        blob,
    )

    # 세션을 지우면 상태 캐시도 함께 사라진다.
    assert store.delete("shared")
    assert store.get_state_blob("shared", revision=1, cache_key="tree-a") is None


def test_state_blob_refuses_unusable_input_and_keeps_the_access_order(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path)
    store.save(_record("older"), expected_revision=None)
    store.save(_record("latest"), expected_revision=None)
    blob = gzip.compress(b"{}")
    limit = 2 * 1024 * 1024
    refused: tuple[dict[str, Any], ...] = (
        {"revision": 0, "cache_key": "", "etag": '"e"', "gzipped": blob},
        {"revision": 0, "cache_key": "k", "etag": "", "gzipped": blob},
        {"revision": 0, "cache_key": "k", "etag": '"e"', "gzipped": bytearray(blob)},
        {"revision": 0, "cache_key": "k", "etag": '"e"', "gzipped": b"x" * (limit + 1)},
        {"revision": True, "cache_key": "k", "etag": '"e"', "gzipped": blob},
    )
    for arguments in refused:
        assert not store.put_state_blob("older", **arguments)
    assert not store.put_state_blob(
        "missing", revision=0, cache_key="k", etag='"e"', gzipped=blob
    )
    assert store.get_state_blob("older", revision=0, cache_key="k") is None

    # 정확히 2 MiB까지는 저장한다.
    largest = b"x" * limit
    assert store.put_state_blob(
        "older", revision=0, cache_key="k", etag='"e"', gzipped=largest
    )
    assert store.get_state_blob("older", revision=0, cache_key="k") == ('"e"', largest)
    # 캐시를 쓰고 읽어도 축출 순서는 바뀌지 않는다.
    assert [row["sessionId"] for row in store.list_metadata()] == ["latest", "older"]


def test_a_store_made_before_the_state_cache_gains_it_and_keeps_its_sessions(
    tmp_path: Path,
) -> None:
    # 상태 캐시 열이 생기기 전의 스키마와 행을 그대로 만든다.
    record = _record("legacy")
    snapshot = {key: record[key] for key in ("xml", "history", "treeStamp")}
    with closing(sqlite3.connect(tmp_path / "sessions.sqlite3")) as db, db:
        db.execute(
            """
            CREATE TABLE sessions (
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
        db.execute(
            "INSERT INTO sessions VALUES (?, 0, ?, 'poe2', ?, 1.0, 2.0, 1, ?)",
            (
                "legacy",
                record["name"],
                json.dumps(record["summary"]),
                zlib.compress(json.dumps(snapshot).encode("utf-8")),
            ),
        )

    store = SessionStore(tmp_path)
    with closing(sqlite3.connect(tmp_path / "sessions.sqlite3")) as db:
        columns = [row[1] for row in db.execute("PRAGMA table_info(sessions)")]
    assert columns[-3:] == ["state_cache_key", "state_etag", "state_gzip"]
    assert store.get("legacy", touch=False) == record
    assert store.get_state_blob("legacy", revision=0, cache_key="k") is None
    blob = gzip.compress(b"{}")
    assert store.put_state_blob(
        "legacy", revision=0, cache_key="k", etag='"e"', gzipped=blob
    )
    # 두 번째로 열 때는 열이 이미 있으므로 다시 추가하지 않고 캐시도 유지된다.
    assert SessionStore(tmp_path).get_state_blob(
        "legacy", revision=0, cache_key="k"
    ) == ('"e"', blob)
