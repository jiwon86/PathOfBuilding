"""The private feedback inbox across its historical schemas and concurrent clients."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from threading import Barrier

import pytest

from pob_ai.web.feedback import Feedback, FeedbackStore


_BUG = Feedback.from_json(
    {
        "kind": "bug",
        "title": "Tree tab",
        "description": "Opening the tree resets the selected tab.",
        "contact": "operator@example.invalid",
        "context": {"game": "poe1", "shareCode": "synthetic-build"},
    }
)
_SUGGESTION = Feedback.from_json(
    {
        "kind": "suggestion",
        "title": "Remember tabs",
        "description": "Remember which tab I used.",
    }
)


def _legacy_inbox(store: FeedbackStore, *, with_status: bool) -> str:
    # Keep noncanonical JSON whitespace and Unicode escapes so a byte-for-byte
    # comparison detects a migration that rewrites the private diagnostic payload.
    context = json.dumps({"shareCode": "테스트", "game": "poe2"}, indent=2)
    status_column = ", status TEXT NOT NULL DEFAULT 'received'" if with_status else ""
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute(
            f"""CREATE TABLE feedback (
                id TEXT PRIMARY KEY NOT NULL, kind TEXT NOT NULL,
                title TEXT NOT NULL, description TEXT NOT NULL, contact TEXT,
                context TEXT, created_at REAL NOT NULL {status_column})"""
        )
        db.executemany(
            """INSERT INTO feedback (id, kind, title, description, contact, context, created_at)
               VALUES (?, ?, 'Same time', 'Private body', 'example.invalid', ?, 10)""",
            [("first", "bug", context), ("second", "suggestion", None)],
        )
        db.execute("CREATE INDEX feedback_created ON feedback(created_at DESC)")
        if with_status:
            db.execute("UPDATE feedback SET status = 'resolved' WHERE id = 'second'")
    return context


@pytest.mark.parametrize(
    "with_status", [False, True], ids=["no-status", "received-default"]
)
def test_read_only_history_then_atomic_migration(
    tmp_path: Path, with_status: bool
) -> None:
    store = FeedbackStore(tmp_path)
    context = _legacy_inbox(store, with_status=with_status)
    original_bytes = store.path.read_bytes()
    assert [row["id"] for row in store.recent()] == ["second", "first"]
    assert store.recent(status="open", kind="bug") == [
        {
            "id": "first",
            "kind": "bug",
            "title": "Same time",
            "createdAt": 10,
            "status": "open",
            "game": "poe2",
            "hasShareCode": True,
        }
    ]
    first_detail = {
        "id": "first",
        "kind": "bug",
        "title": "Same time",
        "createdAt": 10,
        "status": "open",
        "contact": "example.invalid",
        "description": "Private body",
        "context": json.loads(context),
    }
    assert store.get("first") == first_detail
    expected_counts = {
        "total": 2,
        "open": 1 if with_status else 2,
        "resolved": int(with_status),
        "bugsOpen": 1,
        "suggestionsOpen": 0 if with_status else 1,
    }
    assert store.counts() == expected_counts
    assert store.path.read_bytes() == original_bytes

    if not with_status:
        assert store.set_status("first", "resolved") == {
            **first_detail,
            "status": "resolved",
        }
    new = store.submit(_BUG)
    restarted = FeedbackStore(tmp_path)
    new_detail = restarted.get(new["id"])
    assert new_detail is not None and new_detail["status"] == "open"
    second = restarted.get("second")
    assert second is not None and second["status"] == (
        "resolved" if with_status else "open"
    )
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert db.execute(
            "SELECT dflt_value FROM pragma_table_info('feedback') WHERE name = 'status'"
        ).fetchone() == ("'open'",)
        assert db.execute(
            "SELECT rowid, context, contact, description, status FROM feedback WHERE id = 'first'"
        ).fetchone() == (
            1,
            context,
            "example.invalid",
            "Private body",
            "open" if with_status else "resolved",
        )


def test_status_filters_counts_and_private_details(tmp_path: Path) -> None:
    store = FeedbackStore(tmp_path)
    assert store.set_status("missing", "resolved") is None
    assert not store.path.exists()
    bug = store.submit(_BUG)
    suggestion = store.submit(_SUGGESTION)
    assert store.counts() == {
        "total": 2,
        "open": 2,
        "resolved": 0,
        "bugsOpen": 1,
        "suggestionsOpen": 1,
    }
    bug_detail = store.get(bug["id"])
    assert bug_detail is not None and bug_detail["contact"] == _BUG.contact
    resolved = {**bug_detail, "status": "resolved"}
    assert store.set_status(bug["id"], "resolved") == resolved
    assert store.set_status(bug["id"], "resolved") == resolved
    assert store.get(bug["id"]) == resolved
    assert store.recent(kind="bug", status="open") == []
    assert store.recent(kind="bug", status="resolved") == [
        {**bug, "game": "poe1", "status": "resolved"}
    ]
    assert store.recent(status="open") == [
        {**suggestion, "game": None, "status": "open"}
    ]
    assert store.counts() == {
        "total": 2,
        "open": 1,
        "resolved": 1,
        "bugsOpen": 0,
        "suggestionsOpen": 1,
    }
    assert store.set_status(bug["id"], "open") == bug_detail
    assert store.set_status("missing", "open") is None


def test_default_and_maximum_limit(tmp_path: Path) -> None:
    store = FeedbackStore(tmp_path)
    store.submit(_BUG)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.executemany(
            """INSERT INTO feedback (id, kind, title, description, created_at)
               VALUES (?, 'suggestion', 'Another title', 'Local fixture', ?)""",
            [(str(i), i) for i in range(100)],
        )
    assert len(store.recent()) == 50
    assert len(store.recent(100)) == 100
    assert store.recent(1, kind="suggestion")[0]["id"] == "99"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"limit": 0},
        {"limit": 101},
        {"limit": True},
        {"limit": 1.5},
        {"kind": "other"},
        {"status": "received"},
    ],
)
def test_invalid_filters_are_rejected_on_an_empty_inbox(
    tmp_path: Path, kwargs: dict
) -> None:
    store = FeedbackStore(tmp_path)
    with pytest.raises(ValueError):
        store.recent(**kwargs)
    assert not store.path.exists()


def test_invalid_status_or_stored_data_remain_visible(tmp_path: Path) -> None:
    store = FeedbackStore(tmp_path)
    with pytest.raises(ValueError):
        store.set_status("absent", "all")
    _legacy_inbox(store, with_status=True)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("UPDATE feedback SET status = 'unexpected' WHERE id = 'first'")
    with pytest.raises(sqlite3.DataError):
        store.counts()
    with pytest.raises(sqlite3.IntegrityError):
        store.submit(_SUGGESTION)
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute(
            "SELECT id, status FROM feedback ORDER BY rowid"
        ).fetchall() == [("first", "unexpected"), ("second", "resolved")]
        assert db.execute("PRAGMA user_version").fetchone() == (0,)


def test_other_schema_is_not_an_empty_inbox(tmp_path: Path) -> None:
    store = FeedbackStore(tmp_path)
    with closing(sqlite3.connect(store.path)) as db:
        db.execute("CREATE TABLE unrelated (id TEXT)")
    with pytest.raises(sqlite3.DatabaseError):
        store.recent()
    with pytest.raises(sqlite3.DatabaseError):
        store.submit(_BUG)


def test_corrupt_detail_rolls_back_a_status_change(tmp_path: Path) -> None:
    store = FeedbackStore(tmp_path)
    report_id = store.submit(_BUG)["id"]
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("UPDATE feedback SET context = 'broken' WHERE id = ?", (report_id,))
    with pytest.raises(sqlite3.DataError):
        store.set_status(report_id, "resolved")
    assert store.counts()["open"] == 1


def test_parallel_first_submissions_and_readers(tmp_path: Path) -> None:
    barrier = Barrier(12)

    def access(i: int) -> str | None:
        store = FeedbackStore(tmp_path)
        barrier.wait()
        if i % 3:
            return store.submit(_BUG)["id"]
        assert 0 <= store.counts()["total"] <= 8
        assert all(row["status"] == "open" for row in store.recent())
        return None

    with ThreadPoolExecutor(12) as pool:
        ids = set(pool.map(access, range(12))) - {None}
    store = FeedbackStore(tmp_path)
    assert len(ids) == 8
    assert {row["id"] for row in store.recent()} == ids
    assert store.counts()["bugsOpen"] == 8
