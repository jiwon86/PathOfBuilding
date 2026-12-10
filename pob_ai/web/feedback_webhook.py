"""Optional, best-effort delivery of feedback receipt summaries."""

from __future__ import annotations

from contextlib import closing, suppress
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
import logging
import os
from socket import SHUT_RDWR
from threading import BoundedSemaphore, Event, Thread, Timer
from urllib.parse import urlsplit


_TIMEOUT = 3.0
_MAX_IN_FLIGHT = 4
_LOG = logging.getLogger(__name__)


class FeedbackWebhook:
    def __init__(self, *, https: bool, host: str, port: int | None, target: str):
        self._connection = HTTPSConnection if https else HTTPConnection
        self._host = host
        self._port = port
        self._target = target
        self._slots = BoundedSemaphore(_MAX_IN_FLIGHT)

    @classmethod
    def from_environment(cls) -> FeedbackWebhook | None:
        value = os.environ.get("POB_FEEDBACK_WEBHOOK_URL", "").strip()
        if not value:
            return None
        try:
            url = urlsplit(value)
            host, port = url.hostname, url.port
            if (
                url.scheme not in {"http", "https"}
                or not host
                or url.username is not None
                or url.fragment
                or any(char.isspace() for char in value)
            ):
                raise ValueError
        except ValueError:
            _LOG.warning(
                "Invalid POB_FEEDBACK_WEBHOOK_URL. Feedback notifications disabled."
            )
            return None
        target = url.path or "/"
        if url.query:
            target += "?" + url.query
        return cls(https=url.scheme == "https", host=host, port=port, target=target)

    def notify(
        self, *, receipt_id: str, kind: str, title: str, game: str | None
    ) -> None:
        if not self._slots.acquire(blocking=False):
            _LOG.warning(
                "Feedback notification skipped because delivery capacity is full."
            )
            return
        payload = {"id": receipt_id, "kind": kind, "title": title, "game": game}
        try:
            Thread(
                target=self._send, args=(payload,), name="feedback-webhook", daemon=True
            ).start()
        except RuntimeError:
            self._slots.release()
            _LOG.warning("Could not start feedback notification delivery.")

    def _send(self, payload: dict[str, str | None]) -> None:
        try:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            connection = self._connection(self._host, self._port, timeout=_TIMEOUT)
            with closing(connection):
                self._post(connection, body)
        except (HTTPException, OSError, ValueError):
            _LOG.warning("Feedback notification could not be delivered.")
        finally:
            self._slots.release()

    def _post(self, connection: HTTPConnection, body: bytes) -> None:
        # The socket timeout handles idle I/O. The deadline also stops a receiver
        # from keeping the connection open by slowly sending response headers.
        expired = Event()

        def expire() -> None:
            expired.set()
            if (sock := connection.sock) is not None:
                with suppress(OSError):
                    sock.shutdown(SHUT_RDWR)

        timer = Timer(_TIMEOUT, expire)
        timer.daemon = True
        timer.start()
        try:
            connection.connect()
            if expired.is_set():
                raise TimeoutError
            connection.request(
                "POST",
                self._target,
                body=body,
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
            with connection.getresponse() as response:
                if not 200 <= response.status < 300:
                    _LOG.warning(
                        "Feedback notification returned HTTP %d.", response.status
                    )
        finally:
            timer.cancel()
