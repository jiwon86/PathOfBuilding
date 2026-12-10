"""The feedback submission API, private SQLite inbox and read-only operator CLI."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import encode_build
from pob_ai.web import create_app, http_policy
from pob_ai.web.feedback import MAX_SHARE_BYTES, FeedbackStore


_ROUTE = "/api/feedback"
_REPORT = {
    "kind": "bug",
    "title": "화면 복원",
    "description": "트리를 열 때 선택한 탭을 확인해 주세요.",
}


def _cli(directory: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pob_ai.web.feedback_admin",
            "--session-dir",
            str(directory),
            *args,
        ],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def test_receipts_restart_and_private_operator_access(tmp_path: Path) -> None:
    store = FeedbackStore(tmp_path)
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        result = client.post(_ROUTE, json={**_REPORT, "title": "  화면 복원  "})
        assert result.status_code == 201
        first = result.json()
        assert first == {
            "id": first["id"],
            "title": _REPORT["title"],
            "kind": "bug",
            "createdAt": first["createdAt"],
            "hasShareCode": False,
        }
        assert first["createdAt"] > 0 and first["id"]
        assert result.headers["cache-control"] == "no-store"
        assert client.get(_ROUTE).status_code == 405
        assert client.head(_ROUTE).headers["allow"] == "POST"
        stored = store.get(first["id"])
        assert (
            stored is not None
            and stored["context"] is None
            and stored["contact"] is None
        )

    share_code = encode_build('<PathOfBuilding2><Build level="72"/></PathOfBuilding2>')
    context = {
        "game": "poe2",
        "level": 72,
        "lang": "ko",
        "urlPath": "/b/abcd",
        "shareCode": share_code,
        "recentErrors": ["창 크기를 조정했습니다"],
    }
    with TestClient(create_app(session_store_dir=tmp_path)) as restarted:
        result = restarted.post(
            _ROUTE,
            json={
                **_REPORT,
                "kind": "suggestion",
                "title": "새 건의",
                "contact": "  test@example.invalid  ",
                "context": context,
            },
        )
        assert result.status_code == 201
        second = result.json()
        assert second["hasShareCode"] is True and second["id"] != first["id"]
    listing = _cli(tmp_path, "list", "--limit", "1")
    assert listing.returncode == 0, listing.stderr
    assert json.loads(listing.stdout) == [{**second, "status": "open", "game": "poe2"}]
    details = _cli(tmp_path, "show", second["id"])
    assert details.returncode == 0, details.stderr
    row = json.loads(details.stdout)
    assert row["context"] == context
    assert (
        row["contact"] == "test@example.invalid"
        and row["description"] == _REPORT["description"]
    )
    missing = _cli(tmp_path, "show", "absent")
    assert (
        len(store.recent()) == 2
        and missing.returncode == 1
        and "접수 번호" in missing.stderr
    )
    if os.name == "posix":
        assert stat.S_IMODE(store.path.stat().st_mode) == 0o600


@pytest.mark.parametrize(
    "patch",
    [
        {"kind": "other"},
        {"title": " x "},
        {"description": "short" * 801},
        {"contact": True},
        {"context": {"urlPath": "/b/abcd#pob=private"}},
        {"context": {"level": True}},
        {"context": {"game": []}},
        {"context": {"recentErrors": ["x"] * 11}},
        {"context": {"userAgent": ["invalid"]}},
        {"context": {"unrequested": "extra"}},
    ],
)
def test_invalid_feedback_never_creates_a_report(tmp_path: Path, patch: dict) -> None:
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        response = client.post(_ROUTE, json={**_REPORT, **patch})
        assert response.status_code == 400
        assert (
            response.json()["code"] == "invalid_feedback" and response.json()["error"]
        )
        assert not FeedbackStore(tmp_path).path.exists()


def test_byte_limits_check_attachments_and_streamed_bodies(tmp_path: Path) -> None:
    with TestClient(create_app(session_store_dir=tmp_path)) as client:

        def send_code(code: str):
            return client.post(_ROUTE, json={**_REPORT, "context": {"shareCode": code}})

        assert send_code("X" * MAX_SHARE_BYTES).status_code == 201
        too_large = send_code("한" * (MAX_SHARE_BYTES // 3 + 1))
        assert (
            too_large.status_code == 413
            and too_large.json()["code"] == "feedback_too_large"
        )
        body = json.dumps(_REPORT).encode().ljust(640 * 1024, b" ")
        headers = {"Content-Type": "application/json"}
        assert (
            client.post(
                _ROUTE, content=iter([body[:400], body[400:]]), headers=headers
            ).status_code
            == 201
        )
        streamed = client.post(_ROUTE, content=iter([body, b" "]), headers=headers)
        assert (
            streamed.status_code == 413
            and streamed.json()["code"] == "feedback_too_large"
        )
        invalid = client.post(
            _ROUTE,
            content=b'{"title":"\\ud800","kind":"bug","description":"enough"}',
            headers=headers,
        )
        assert invalid.status_code == 400
        assert (
            client.post(_ROUTE, content=b"not json", headers=headers).status_code == 400
        )
        assert len(FeedbackStore(tmp_path).recent()) == 2


def test_burst_limit_is_atomic_per_peer_and_expires(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 100.0
    monkeypatch.setattr(http_policy, "monotonic", lambda: now)
    app = create_app(session_store_dir=tmp_path)
    with TestClient(app, client=("127.0.0.1", 1234)) as first:
        with ThreadPoolExecutor(max_workers=6) as submitters:
            responses = list(
                submitters.map(lambda _: first.post(_ROUTE, json=_REPORT), range(6))
            )
        assert sorted(result.status_code for result in responses) == [201] * 5 + [429]
        limited = next(result for result in responses if result.status_code == 429)
        assert limited.headers["Retry-After"] == "60"
        assert limited.json()["code"] == "feedback_rate_limited"
        with TestClient(app, client=("127.0.0.2", 1234)) as second:
            assert second.post(_ROUTE, json=_REPORT).status_code == 201
        now += 60
        assert first.post(_ROUTE, json=_REPORT).status_code == 201
    assert len(FeedbackStore(tmp_path).recent()) == 7


def test_operator_can_read_while_first_report_is_being_created(tmp_path: Path) -> None:
    store = FeedbackStore(tmp_path)
    with sqlite3.connect(store.path) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("CREATE TABLE feedback (id TEXT PRIMARY KEY)")
        assert store.recent() == [] and store.get("absent") is None
        assert store.counts()["total"] == 0
        writer.rollback()


def test_cli_reads_an_empty_directory_without_creating_the_inbox(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "unused"
    listing = _cli(directory, "list")
    assert listing.returncode == 0, listing.stderr
    assert json.loads(listing.stdout) == []
    missing = _cli(directory, "show", "absent")
    assert missing.returncode == 1 and "접수 번호" in missing.stderr
    assert not directory.exists()


def test_failed_write_returns_no_receipt_and_keeps_existing_report(
    tmp_path: Path,
) -> None:
    store = FeedbackStore(tmp_path)
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        original = client.post(_ROUTE, json=_REPORT).json()
        with sqlite3.connect(store.path) as db:
            db.execute(
                "CREATE TRIGGER keep_only_original BEFORE INSERT ON feedback BEGIN SELECT RAISE(ABORT, 'test write failure'); END"
            )
        failed = client.post(_ROUTE, json={**_REPORT, "title": "두 번째"})
        assert (
            failed.status_code == 503
            and failed.json()["code"] == "feedback_store_unavailable"
        )
        assert "id" not in failed.json() and [row["id"] for row in store.recent()] == [
            original["id"]
        ]
