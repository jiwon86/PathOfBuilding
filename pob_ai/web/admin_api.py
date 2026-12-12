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
from typing import TYPE_CHECKING

from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route, Router
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from pob_ai.engine import default_poe2_repo_root
from .admin_analytics import AnalyticsStore
from .auth_store import _UNSET, AuthStore
from .feedback import FeedbackStore
from .http_policy import ClientLimits, read_json_body, same_origin
from .jobs import RecommendJobManager
from .sessions import WebSessionManager, has_poe2_checkout
from .sqlite_wal import enable_wal

if TYPE_CHECKING:
    from .db_store import DbStore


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
        db_store: DbStore | None = None,
        auth_store: AuthStore | None = None,
    ):
        self.app = app
        self.token = token.encode() if token.strip() else b""
        self.grants = _Grants(directory, token)
        self.analytics, self.inbox = analytics, inbox
        self.sessions, self.jobs = sessions, jobs
        self.limits, self.public = limits, public
        self.db_store = db_store
        self.auth_store = auth_store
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
                Route(f"{_COOKIE_PATH}/users", self.list_users, methods=["GET"]),
                Route(
                    f"{_COOKIE_PATH}/users/{{user_id}}",
                    self.user_detail,
                    methods=["GET", "PATCH", "DELETE"],
                ),
                Route(
                    f"{_COOKIE_PATH}/users/{{user_id}}/revoke-sessions",
                    self.revoke_user_sessions,
                    methods=["POST"],
                ),
                Route(
                    f"{_COOKIE_PATH}/users/{{user_id}}/builds/{{sid}}",
                    self.delete_user_build,
                    methods=["DELETE"],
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
        if request.method not in {"GET", "HEAD"} and not same_origin(request, scheme):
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
            metrics = self.analytics.overview(
                db_label_resolver=self.db_store.resolve_view_label
                if self.db_store is not None
                else None,
            )
            realtime = {
                "activeVisitors5m": metrics.pop("activeVisitors5m"),
                **self.sessions.runtime_counts(),
                **self.jobs.runtime_counts(),
                "uptimeSec": int(time.monotonic() - self.started),
                "memoryRssMb": _rss_mb(),
                "games": {"poe1": True, "poe2": has_poe2_checkout()},
                "poe2Revision": self.revision,
            }
            result = {
                "realtime": realtime,
                **metrics,
                "feedbackCounts": self.inbox.counts(),
            }
            if self.auth_store is not None:
                result["userCounts"] = {
                    **self.auth_store.summary(),
                    "accountBuilds": self.sessions.total_account_builds(),
                }
            return result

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

    def _require_auth_store(self) -> AuthStore | JSONResponse:
        if self.auth_store is None:
            return JSONResponse(
                {"error": "사용자 계정 저장소를 사용할 수 없습니다"},
                status_code=503,
            )
        return self.auth_store

    def _build_user_detail_payload(
        self, auth_store: AuthStore, user_id: str
    ) -> dict | None:
        user = auth_store.get_user(user_id)
        if user is None:
            return None
        builds = self.sessions.list_user_builds(user_id)
        return {
            "user": {**user, "buildCount": len(builds)},
            "builds": builds,
            "buildLimit": self.sessions.user_build_limit(),
        }

    async def list_users(self, request: Request) -> Response:
        store_or_err = self._require_auth_store()
        if isinstance(store_or_err, JSONResponse):
            return store_or_err
        query = request.query_params
        try:
            raw_limit = int(query.get("limit", "50"))
            raw_offset = int(query.get("offset", "0"))
        except ValueError:
            return JSONResponse(
                {"error": "사용자 목록 limit 또는 offset이 올바르지 않습니다"},
                status_code=400,
            )
        limit = max(1, min(200, raw_limit))
        offset = max(0, raw_offset)
        q = query.get("q", "")
        status = query.get("status", "all")
        sort = query.get("sort", "last_login")

        def read() -> dict:
            summary = store_or_err.summary()
            summary["accountBuilds"] = self.sessions.total_account_builds()
            items, total = store_or_err.list_users(
                query=q,
                status=status,
                sort=sort,
                limit=limit,
                offset=offset,
            )
            counts = self.sessions.count_user_builds_map(
                [item["userId"] for item in items]
            )
            enriched = [
                {**item, "buildCount": counts.get(item["userId"], 0)} for item in items
            ]
            return {
                "summary": summary,
                "items": enriched,
                "total": total,
                "limit": limit,
                "offset": offset,
                "buildLimit": self.sessions.user_build_limit(),
            }

        try:
            return JSONResponse(await asyncio.to_thread(read))
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def user_detail(self, request: Request) -> Response:
        store_or_err = self._require_auth_store()
        if isinstance(store_or_err, JSONResponse):
            return store_or_err
        user_id = request.path_params["user_id"]

        if request.method == "GET":
            payload = await asyncio.to_thread(
                self._build_user_detail_payload, store_or_err, user_id
            )
            if payload is None:
                return JSONResponse(
                    {"error": "사용자를 찾을 수 없습니다"}, status_code=404
                )
            return JSONResponse(payload)

        if request.method == "DELETE":

            def delete_all() -> int | None:
                if store_or_err.get_user(user_id) is None:
                    return None
                deleted_builds = self.sessions.delete_all_user_builds(user_id)
                store_or_err.delete_user(user_id)
                return deleted_builds

            deleted_builds = await asyncio.to_thread(delete_all)
            if deleted_builds is None:
                return JSONResponse(
                    {"error": "사용자를 찾을 수 없습니다"}, status_code=404
                )
            return JSONResponse({"deleted": True, "deletedBuilds": deleted_builds})

        # PATCH: 닉네임, 계정 상태(정지/해제), 정지 사유, 관리자 메모 수정
        if (
            request.headers.get("content-type", "").partition(";")[0].strip().lower()
            != "application/json"
        ):
            return JSONResponse(
                {"error": "application/json 본문이 필요합니다"}, status_code=415
            )
        body = await read_json_body(request, limit=4096)
        allowed = {"displayName", "status", "suspendedReason", "adminNote"}
        if not isinstance(body, dict) or not body or not (set(body) <= allowed):
            return JSONResponse(
                {
                    "error": "displayName, status, suspendedReason, adminNote 중 하나 이상의 유효한 필드가 필요합니다"
                },
                status_code=400,
            )

        def apply_patch() -> dict | None:
            updated = store_or_err.admin_update_user(
                user_id,
                display_name=body.get("displayName", _UNSET),
                status=body.get("status", _UNSET),
                suspended_reason=body.get("suspendedReason", _UNSET),
                admin_note=body.get("adminNote", _UNSET),
            )
            if updated is None:
                return None
            builds = self.sessions.list_user_builds(user_id)
            return {
                "user": {**updated, "buildCount": len(builds)},
                "builds": builds,
                "buildLimit": self.sessions.user_build_limit(),
            }

        try:
            payload = await asyncio.to_thread(apply_patch)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if payload is None:
            return JSONResponse({"error": "사용자를 찾을 수 없습니다"}, status_code=404)
        return JSONResponse(payload)

    async def revoke_user_sessions(self, request: Request) -> Response:
        store_or_err = self._require_auth_store()
        if isinstance(store_or_err, JSONResponse):
            return store_or_err
        user_id = request.path_params["user_id"]

        def revoke() -> dict | None:
            exists, revoked = store_or_err.revoke_user_sessions(user_id)
            if not exists:
                return None
            user = store_or_err.get_user(user_id)
            if user is None:
                return None
            build_count, _ = self.sessions.user_build_stats(user_id)
            return {"revoked": revoked, "user": {**user, "buildCount": build_count}}

        payload = await asyncio.to_thread(revoke)
        if payload is None:
            return JSONResponse({"error": "사용자를 찾을 수 없습니다"}, status_code=404)
        return JSONResponse(payload)

    async def delete_user_build(self, request: Request) -> Response:
        store_or_err = self._require_auth_store()
        if isinstance(store_or_err, JSONResponse):
            return store_or_err
        user_id = request.path_params["user_id"]
        sid = request.path_params["sid"]

        def remove() -> str:
            if store_or_err.get_user(user_id) is None:
                return "no_user"
            if not self.sessions.delete_user_build(user_id, sid):
                return "no_build"
            return "ok"

        outcome = await asyncio.to_thread(remove)
        if outcome == "no_user":
            return JSONResponse({"error": "사용자를 찾을 수 없습니다"}, status_code=404)
        if outcome == "no_build":
            return JSONResponse(
                {"error": "해당 사용자의 빌드를 찾을 수 없습니다"}, status_code=404
            )
        return JSONResponse({"deleted": True, "sessionId": sid})
