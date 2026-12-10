"""Verify opt-in feedback notifications against a local HTTP receiver."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.web import create_app
from pob_ai.web.feedback import FeedbackStore


_ENV = "POB_FEEDBACK_WEBHOOK_URL"
_ROUTE = "/api/feedback"
_REPORT = {"kind": "bug", "title": "화면 복원", "description": "진단용 합성 데이터"}


@contextmanager
def _receiver(
    receive: Callable[[BaseHTTPRequestHandler, dict[str, Any]], None],
) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            receive(self, json.loads(body))

        def log_message(self, format: str, *args: Any) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(5)


def test_webhook_sends_only_the_committed_receipt_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    store = FeedbackStore(tmp_path)
    notifications: Queue[tuple[dict[str, Any], bool]] = Queue()
    secret = "fixture-only-url-key"
    caplog.set_level(logging.DEBUG)

    def receive(request: BaseHTTPRequestHandler, body: dict[str, Any]) -> None:
        saved = store.get(body["id"]) is not None
        notifications.put((body, saved))
        request.send_response(204)
        request.end_headers()

    with _receiver(receive) as origin:
        monkeypatch.setenv(_ENV, f"{origin}/notice?key={secret}")
        with TestClient(
            create_app(public_mode=True, session_store_dir=tmp_path)
        ) as client:
            receipt = client.post(
                _ROUTE,
                json={
                    **_REPORT,
                    "contact": "fixture@example.invalid",
                    "context": {
                        "game": "poe2",
                        "sessionId": "fixture-session",
                        "shareCode": "synthetic code",
                        "recentErrors": ["synthetic diagnostics"],
                    },
                },
            )
            assert receipt.status_code == 201, receipt.text
            body, saved = notifications.get(timeout=5)
            assert saved
            assert body == {
                "id": receipt.json()["id"],
                "kind": "bug",
                "title": _REPORT["title"],
                "game": "poe2",
            }
    assert secret not in caplog.text and secret not in receipt.text


def test_redirect_cannot_forward_a_notification_or_affect_its_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    paths: Queue[tuple[str, dict[str, Any]]] = Queue()
    secret = "fixture-only-redirect-key"

    def receive(request: BaseHTTPRequestHandler, body: dict[str, Any]) -> None:
        paths.put((request.path, body))
        request.send_response(307)
        request.send_header("Location", f"/other?key={secret}")
        request.end_headers()

    with _receiver(receive) as origin:
        monkeypatch.setenv(_ENV, f"{origin}/redirect?key={secret}")
        with TestClient(create_app(session_store_dir=tmp_path)) as client:
            receipt = client.post(_ROUTE, json=_REPORT)
            assert receipt.status_code == 201
            path, body = paths.get(timeout=5)
            assert path == f"/redirect?key={secret}" and body["game"] is None
            with pytest.raises(Empty):
                paths.get(timeout=0.3)
    assert "HTTP 307" in caplog.text
    assert secret not in caplog.text and secret not in receipt.text
    assert FeedbackStore(tmp_path).get(receipt.json()["id"]) is not None


def test_webhook_times_out_off_the_submission_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    received = Event()
    closed: Queue[bytes] = Queue()

    def receive(request: BaseHTTPRequestHandler, body: dict[str, Any]) -> None:
        received.set()
        # Leave the connection open and wait for the client to disconnect.
        closed.put(request.rfile.read(1))

    with _receiver(receive) as origin:
        monkeypatch.setenv(_ENV, f"{origin}/slow")
        with (
            TestClient(create_app(session_store_dir=tmp_path)) as client,
            ThreadPoolExecutor(max_workers=1) as submitter,
        ):
            pending = submitter.submit(client.post, _ROUTE, json=_REPORT)
            assert received.wait(5)
            receipt = pending.result(timeout=1)
            assert receipt.status_code == 201
            assert closed.get(timeout=5) == b""
