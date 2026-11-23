"""A stand-in for poe.ninja on this machine: a real HTTP server that answers the one request the
project makes, with the real characters of the test suite.

Tests must not depend on a site on the internet or load it. The client under test is not replaced:
it makes its request over HTTP as it does to poe.ninja.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from . import real_characters

LEAGUE = "covens"
#: The account whose characters the stand-in knows; each is named after a fixture.
ACCOUNT = "Tester-0001"
#: A character name the stand-in answers with a page instead of a build code.
NOT_A_CODE = "NotACode"


@dataclass
class Request:
    path: str
    query: dict[str, list[str]]
    user_agent: str
    at: float = field(default_factory=time.monotonic)


class LadderSite:
    """The server and what it was asked."""

    def __init__(self) -> None:
        self.requests: list[Request] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 (the name the base class calls)
                parts = urlsplit(self.path)
                query = parse_qs(parts.query)
                site.requests.append(
                    Request(parts.path, query, self.headers.get("User-Agent", ""))
                )
                name = query.get("name", [""])[0]
                known = (
                    parts.path == "/poe1/pob/raw/overview/code"
                    and query.get("account") == [ACCOUNT]
                    and query.get("overview") == [LEAGUE]
                    and query.get("type") == ["exp"]
                )
                if known and name == NOT_A_CODE:
                    self._answer(200, "text/html", "<!DOCTYPE html><html>no</html>")
                elif known and name in real_characters.NAMES:
                    self._answer(200, "text/plain", real_characters.code(name))
                else:
                    self._answer(404, "text/plain", "not found")

            def _answer(self, status: int, kind: str, body: str) -> None:
                data = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}"

    @staticmethod
    def page(name: str) -> str:
        """The address a character of the stand-in would have on poe.ninja."""
        return f"https://poe.ninja/poe1/builds/{LEAGUE}/character/{ACCOUNT}/{name}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(5)
