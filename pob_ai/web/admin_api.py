"""Authenticated operator endpoints for aggregate usage and the feedback inbox."""

from __future__ import annotations

import asyncio
import ctypes
from contextlib import closing
from hashlib import sha256
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import sys
from threading import Lock
import time
from urllib.parse import urlsplit

from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route, Router
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from pob_ai.engine import default_poe2_repo_root
from .admin_analytics import AnalyticsStore
from .feedback import FeedbackStore
from .http_policy import ClientLimits, read_json_body
from .jobs import RecommendJobManager
from .sessions import WebSessionManager, has_poe2_checkout
from .sqlite_wal import enable_wal


_COOKIE = "pob_admin_session"
_COOKIE_PATH = "/api/admin"
_LIFETIME = 8 * 3600


class _Grants:
    """Signed, expiring cookies with logout revocation shared by server processes."""

    def __init__(self, directory: Path, token: str):
        self.path = directory / "admin_sessions.sqlite3"
        self.key = hmac.digest(token.encode(), b"pob-admin-cookie-v1", "sha256")
        self.lock = Lock()
        self.ready = False

    def _connect(self) -> sqlite3.Connection:
        if not self.ready:
            with self.lock:
                if not self.ready:
                    self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    self.path.touch(mode=0o600, exist_ok=True)
                    with closing(sqlite3.connect(self.path)) as db:
                        enable_wal(db)
                        db.execute(
                            "CREATE TABLE IF NOT EXISTS grants (id BLOB PRIMARY KEY, expires INTEGER NOT NULL)"
                        )
                    self.ready = True
        return sqlite3.connect(self.path)

    def issue(self) -> str:
        now = int(time.time())
        nonce = secrets.token_hex(24)
        payload = f"{now + _LIFETIME}.{nonce}"
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM grants WHERE expires <= ?", (now,))
            db.execute(
                "INSERT INTO grants VALUES (?, ?)",
                (sha256(nonce.encode()).digest(), now + _LIFETIME),
            )
        return f"{payload}.{hmac.new(self.key, payload.encode(), sha256).hexdigest()}"

    def lookup(self, cookie: str) -> bytes | None:
        if not re.fullmatch(r"[0-9]{1,12}\.[0-9a-f]{48}\.[0-9a-f]{64}", cookie):
            return None
        payload, signature = cookie.rsplit(".", 1)
        expires, nonce = payload.split(".")
        if int(expires) <= time.time() or not hmac.compare_digest(
            signature, hmac.new(self.key, payload.encode(), sha256).hexdigest()
        ):
            return None
        grant_id = sha256(nonce.encode()).digest()
        with closing(self._connect()) as db:
            present = db.execute(
                "SELECT 1 FROM grants WHERE id = ? AND expires = ?",
                (grant_id, int(expires)),
            ).fetchone()
        return grant_id if present else None

    def revoke(self, grant_id: bytes) -> None:
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM grants WHERE id = ?", (grant_id,))


def _rss_mb() -> float | None:
    if sys.platform == "linux":
        resident_pages = int(Path("/proc/self/statm").read_text().split()[1])
        return round(resident_pages * os.sysconf("SC_PAGE_SIZE") / 1024**2, 1)
    if sys.platform == "win32":
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("pageFaults", wintypes.DWORD),
                ("peakWorkingSet", ctypes.c_size_t),
                ("workingSet", ctypes.c_size_t),
                ("remaining", ctypes.c_size_t * 6),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if ctypes.windll.psapi.GetProcessMemoryInfo(
            wintypes.HANDLE(-1), ctypes.byref(counters), counters.cb
        ):
            return round(counters.workingSet / 1024**2, 1)
    return None


def _poe2_revision() -> str | None:
    declared = os.environ.get("POE2_REVISION", "")
    if re.fullmatch("[0-9a-f]{40}", declared):
        return declared
    checkout = default_poe2_repo_root()
    if (checkout / ".git").exists():
        try:
            git = subprocess.run(
                ["git", "-C", str(checkout), "rev-parse", "--verify", "HEAD"],
                capture_output=True,
                text=True,
                timeout=2,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if git.returncode == 0 and re.fullmatch("[0-9a-f]{40}", git.stdout.strip()):
            return git.stdout.strip()
    return None


def _same_origin(request: Request, scheme: str) -> bool:
    if request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
        return False
    origin = request.headers.get("origin")
    if origin is None:
        return True
    try:
        parsed = urlsplit(origin)
        return (
            parsed.scheme == scheme
            and parsed.netloc.lower() == request.url.netloc.lower()
            and not (parsed.path or parsed.query or parsed.fragment or parsed.username)
        )
    except ValueError:
        return False


class AdminApi:
    def __init__(
        self,
        app: ASGIApp,
        *,
        directory: Path,
        analytics: AnalyticsStore,
        inbox: FeedbackStore,
        sessions: WebSessionManager,
        jobs: RecommendJobManager,
        limits: ClientLimits,
        token: str,
        public: bool,
    ):
        self.app = app
        self.token = token.encode() if token.strip() else b""
        self.grants = _Grants(directory, token)
        self.analytics, self.inbox = analytics, inbox
        self.sessions, self.jobs = sessions, jobs
        self.limits, self.public = limits, public
        self.started = time.monotonic()
        self.revision = _poe2_revision() if self.token else None
        self.router = Router(
            routes=[
                Route(f"{_COOKIE_PATH}/login", self.login, methods=["POST"]),
                Route(f"{_COOKIE_PATH}/logout", self.logout, methods=["POST"]),
                Route(f"{_COOKIE_PATH}/me", self.me, methods=["GET"]),
                Route(f"{_COOKIE_PATH}/overview", self.overview, methods=["GET"]),
                Route(f"{_COOKIE_PATH}/feedback", self.list_feedback, methods=["GET"]),
                Route(
                    f"{_COOKIE_PATH}/feedback/{{id}}",
                    self.feedback,
                    methods=["GET", "PATCH"],
                ),
            ]
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "").removeprefix(scope.get("root_path", ""))
        if scope["type"] != "http" or not (
            path == _COOKIE_PATH or path.startswith(_COOKIE_PATH + "/")
        ):
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)

        async def private(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        try:
            response = await self.authorize(request, path[len(_COOKIE_PATH) :])
            if response is None:
                await self.router(scope, receive, private)
                return
        except HTTPException as exc:
            response = JSONResponse(
                {"error": exc.detail}, status_code=exc.status_code, headers=exc.headers
            )
        except (OSError, sqlite3.Error):
            response = JSONResponse(
                {"error": "관리자 저장소를 사용할 수 없습니다"}, status_code=503
            )
        await response(scope, receive, private)

    async def authorize(self, request: Request, path: str) -> Response | None:
        if not self.token:
            return JSONResponse({"error": "Not found"}, status_code=404)
        scheme = "https" if self.public else self.limits.scheme(request)
        if request.method not in {"GET", "HEAD"} and not _same_origin(request, scheme):
            return JSONResponse(
                {"error": "요청 출처를 확인할 수 없습니다"}, status_code=403
            )
        if path == "/login":
            return None
        cookie = request.cookies.get(_COOKIE, "")
        grant = await asyncio.to_thread(self.grants.lookup, cookie) if cookie else None
        request.state.admin_grant = grant
        if grant is None and path not in {"/me", "/logout"}:
            return JSONResponse(
                {"error": "관리자 로그인이 필요합니다"}, status_code=401
            )
        return None

    def cookie_options(self, request: Request) -> dict:
        return dict(
            path=_COOKIE_PATH,
            httponly=True,
            samesite="strict",
            secure=self.public or self.limits.scheme(request) == "https",
        )

    async def login(self, request: Request) -> Response:
        if limited := self.limits.check(request, "admin_login"):
            return limited
        if (
            request.headers.get("content-type", "").partition(";")[0].strip().lower()
            != "application/json"
        ):
            return JSONResponse(
                {"error": "application/json 본문이 필요합니다"}, status_code=415
            )
        body = await read_json_body(request, limit=8192)
        token = body.get("token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not hmac.compare_digest(
            token.encode("utf-8", "surrogatepass"), self.token
        ):
            return JSONResponse(
                {"error": "관리자 토큰이 올바르지 않습니다"}, status_code=401
            )
        cookie = await asyncio.to_thread(self.grants.issue)
        response = JSONResponse({"authenticated": True, "configured": True})
        response.set_cookie(
            _COOKIE, cookie, max_age=_LIFETIME, **self.cookie_options(request)
        )
        return response

    async def logout(self, request: Request) -> Response:
        if request.state.admin_grant is not None:
            await asyncio.to_thread(self.grants.revoke, request.state.admin_grant)
        response = JSONResponse({"authenticated": False, "configured": True})
        response.delete_cookie(_COOKIE, **self.cookie_options(request))
        return response

    async def me(self, request: Request) -> Response:
        return JSONResponse(
            {"authenticated": request.state.admin_grant is not None, "configured": True}
        )

    async def overview(self, request: Request) -> Response:
        def read() -> dict:
            metrics = self.analytics.overview()
            realtime = {
                "activeVisitors5m": metrics.pop("activeVisitors5m"),
                **self.sessions.runtime_counts(),
                **self.jobs.runtime_counts(),
                "uptimeSec": int(time.monotonic() - self.started),
                "memoryRssMb": _rss_mb(),
                "games": {"poe1": True, "poe2": has_poe2_checkout()},
                "poe2Revision": self.revision,
            }
            return {
                "realtime": realtime,
                **metrics,
                "feedbackCounts": self.inbox.counts(),
            }

        return JSONResponse(await asyncio.to_thread(read))

    async def list_feedback(self, request: Request) -> Response:
        query = request.query_params
        try:
            rows = await asyncio.to_thread(
                self.inbox.recent,
                int(query.get("limit", "50")),
                status=query.get("status", "all"),
                kind=query.get("kind", "all"),
            )
        except ValueError:
            return JSONResponse(
                {"error": "제보 목록 필터 또는 limit이 올바르지 않습니다"},
                status_code=400,
            )
        return JSONResponse({"items": rows})

    async def feedback(self, request: Request) -> Response:
        report_id = request.path_params["id"]
        if request.method == "PATCH":
            if (
                request.headers.get("content-type", "")
                .partition(";")[0]
                .strip()
                .lower()
                != "application/json"
            ):
                return JSONResponse(
                    {"error": "application/json 본문이 필요합니다"}, status_code=415
                )
            body = await read_json_body(request, limit=1024)
            if (
                not isinstance(body, dict)
                or set(body) != {"status"}
                or body["status"] not in ("open", "resolved")
            ):
                return JSONResponse(
                    {"error": "status는 open 또는 resolved여야 합니다"}, status_code=400
                )
            detail = await asyncio.to_thread(
                self.inbox.set_status, report_id, body["status"]
            )
        else:
            detail = await asyncio.to_thread(self.inbox.get, report_id)
        if detail is None:
            return JSONResponse({"error": "제보를 찾을 수 없습니다"}, status_code=404)
        context = detail["context"] or {}
        return JSONResponse(
            {
                **detail,
                "game": context.get("game"),
                "hasShareCode": "shareCode" in context,
            }
        )
