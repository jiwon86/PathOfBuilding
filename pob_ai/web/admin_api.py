"""Authenticated operator endpoints for usage, update checks and the feedback inbox."""

from __future__ import annotations

import asyncio
import ctypes
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
from typing import TYPE_CHECKING, Any

from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route, Router
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from pob_ai.engine import default_poe2_repo_root
from .admin_analytics import AnalyticsStore
from .admin_deploy import (
    AdminDeployController,
    DeployBusy,
    DeployCooldown,
    DeployNotConfigured,
    DeployUpstreamError,
)
from .admin_update_watch import (
    RemoteUpdateMonitor,
    WatchBusy,
    WatchCooldown,
    declared_poe2_revision,
)
from .auth_api import GoogleAuthController
from .auth_store import _UNSET, AuthStore, UserRecord
from .feedback import FeedbackStore
from .http_policy import ClientLimits, read_json_body, same_origin
from .jobs import RecommendJobManager
from .sessions import WebSessionManager, has_poe2_checkout

if TYPE_CHECKING:
    from .craft_api import CraftRulesStore
    from .db_store import DbStore


_ADMIN_PREFIX = "/api/admin"


def _auth_status_payload(configured: bool, user: UserRecord | None) -> dict[str, Any]:
    """현재 세션의 관리자 인증·권한 상태를 응답 페이로드로 조립한다."""
    if user is None:
        return {
            "authenticated": False,
            "configured": configured,
            "reason": "unauthenticated" if configured else "oauth_unconfigured",
            "user": None,
        }
    if not user.is_admin:
        return {
            "authenticated": False,
            "configured": configured,
            "reason": "forbidden",
            "user": user.public_dict(),
        }
    return {
        "authenticated": True,
        "configured": configured,
        "reason": "ok",
        "user": user.public_dict(),
    }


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
    if declared := declared_poe2_revision():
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
        analytics: AnalyticsStore,
        inbox: FeedbackStore,
        sessions: WebSessionManager,
        jobs: RecommendJobManager,
        limits: ClientLimits,
        auth: GoogleAuthController,
        public: bool,
        update_watch: RemoteUpdateMonitor,
        db_store: DbStore | None = None,
        craft_rules: CraftRulesStore | None = None,
        deploy: AdminDeployController | None = None,
    ):
        self.app = app
        self.analytics, self.inbox = analytics, inbox
        self.sessions, self.jobs = sessions, jobs
        self.limits, self.public = limits, public
        self.auth = auth
        self.auth_store = auth.store
        self.update_watch = update_watch
        self.db_store = db_store
        self.craft_rules = craft_rules
        self.deploy = deploy if deploy is not None else AdminDeployController.from_env()
        self.started = time.monotonic()
        self.revision = _poe2_revision()
        self.router = Router(
            routes=[
                Route(f"{_ADMIN_PREFIX}/logout", self.logout, methods=["POST"]),
                Route(f"{_ADMIN_PREFIX}/me", self.me, methods=["GET"]),
                Route(f"{_ADMIN_PREFIX}/overview", self.overview, methods=["GET"]),
                Route(
                    f"{_ADMIN_PREFIX}/update-watch",
                    self.get_update_watch,
                    methods=["GET"],
                ),
                Route(
                    f"{_ADMIN_PREFIX}/update-watch/check",
                    self.check_updates,
                    methods=["POST"],
                ),
                Route(
                    f"{_ADMIN_PREFIX}/deploy",
                    self.get_deploy_status,
                    methods=["GET"],
                ),
                Route(
                    f"{_ADMIN_PREFIX}/deploy/trigger",
                    self.trigger_deploy,
                    methods=["POST"],
                ),
                Route(f"{_ADMIN_PREFIX}/feedback", self.list_feedback, methods=["GET"]),
                Route(
                    f"{_ADMIN_PREFIX}/feedback/{{id}}",
                    self.feedback,
                    methods=["GET", "PATCH"],
                ),
                Route(f"{_ADMIN_PREFIX}/users", self.list_users, methods=["GET"]),
                Route(
                    f"{_ADMIN_PREFIX}/users/{{user_id}}",
                    self.user_detail,
                    methods=["GET", "PATCH", "DELETE"],
                ),
                Route(
                    f"{_ADMIN_PREFIX}/users/{{user_id}}/revoke-sessions",
                    self.revoke_user_sessions,
                    methods=["POST"],
                ),
                Route(
                    f"{_ADMIN_PREFIX}/users/{{user_id}}/builds/{{sid}}",
                    self.delete_user_build,
                    methods=["DELETE"],
                ),
                Route(f"{_ADMIN_PREFIX}/errors", self.list_error_logs, methods=["GET"]),
                Route(
                    f"{_ADMIN_PREFIX}/errors/session-anomalies",
                    self.session_anomalies,
                    methods=["GET"],
                ),
            ]
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "").removeprefix(scope.get("root_path", ""))
        if scope["type"] != "http" or not (
            path == _ADMIN_PREFIX or path.startswith(_ADMIN_PREFIX + "/")
        ):
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)

        async def private(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["Vary"] = "Cookie"
            await send(message)

        try:
            response = await self.authorize(request, path[len(_ADMIN_PREFIX) :])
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
        scheme = "https" if self.public else self.limits.scheme(request)
        if request.method not in {"GET", "HEAD"} and not same_origin(request, scheme):
            return JSONResponse(
                {"error": "요청 출처를 확인할 수 없습니다"}, status_code=403
            )
        user = await self.auth.resolve_user(request)
        request.state.auth_user = user
        request.state.admin_user = (
            user if (user is not None and user.is_admin) else None
        )
        if path in {"/me", "/logout"}:
            return None
        if user is None:
            return JSONResponse(
                {
                    "error": "관리자 계정으로 로그인이 필요합니다",
                    "code": "admin_auth_required",
                },
                status_code=401,
            )
        if not user.is_admin:
            return JSONResponse(
                {
                    "error": "관리자 권한이 없는 계정입니다",
                    "code": "admin_forbidden",
                },
                status_code=403,
            )
        return None

    async def logout(self, request: Request) -> Response:
        await self.auth.revoke_request_session(request)
        response = JSONResponse(_auth_status_payload(self.auth.config.enabled, None))
        self.auth.clear_session_cookie(response)
        return response

    async def me(self, request: Request) -> Response:
        return JSONResponse(
            _auth_status_payload(
                self.auth.config.enabled,
                getattr(request.state, "auth_user", None),
            )
        )

    async def overview(self, request: Request) -> Response:
        def read() -> dict:
            metrics = self.analytics.overview(
                db_label_resolver=self.db_store.resolve_view_label
                if self.db_store is not None
                else None,
                craft_label_resolver=self.craft_rules.resolve_usage_label
                if self.craft_rules is not None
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
                "errorLogCounts": self.analytics.error_log_counts_24h(),
                "updateWatchSummary": self.update_watch.summary(),
            }
            if self.auth_store is not None:
                result["userCounts"] = {
                    **self.auth_store.summary(),
                    "accountBuilds": self.sessions.total_account_builds(),
                }
                if isinstance(result.get("desktopApp"), dict):
                    result["desktopApp"] = {
                        **result["desktopApp"],
                        **self.auth_store.overlay.device_activity_stats(),
                    }
            return result

        return JSONResponse(await asyncio.to_thread(read))

    async def get_update_watch(self, _request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(self.update_watch.snapshot))

    async def check_updates(self, _request: Request) -> Response:
        try:
            result = await asyncio.to_thread(self.update_watch.check)
        except WatchBusy:
            return JSONResponse(
                {"error": "이미 업데이트를 점검하고 있습니다"}, status_code=409
            )
        except WatchCooldown as exc:
            return JSONResponse(
                {"error": f"{exc.retry_after}초 후에 다시 점검할 수 있습니다"},
                status_code=429,
                headers={"Retry-After": str(exc.retry_after)},
            )
        return JSONResponse(result)

    async def get_deploy_status(self, request: Request) -> Response:
        """GitHub Actions 운영 배포·업스트림 동기화 상태와 최근 실행 이력을 반환한다."""
        refresh = request.query_params.get("refresh", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        payload = await asyncio.to_thread(self.deploy.status, force=refresh)
        return JSONResponse(payload)

    async def trigger_deploy(self, request: Request) -> Response:
        """관리자 확인 후 허용된 배포·업스트림 동기화 워크플로우를 실행한다."""
        if (
            request.headers.get("content-type", "").partition(";")[0].strip().lower()
            != "application/json"
        ):
            return JSONResponse(
                {"error": "application/json 본문이 필요합니다"}, status_code=415
            )
        body = await read_json_body(request, limit=1024)
        if (
            not isinstance(body, dict)
            or not (set(body) <= {"action", "confirm"})
            or not isinstance(body.get("action"), str)
            or body.get("confirm") is not True
        ):
            return JSONResponse(
                {
                    "error": "유효한 action 문자열과 명시적 확인(confirm: true)이 필요합니다"
                },
                status_code=400,
            )
        actor: UserRecord | None = getattr(request.state, "admin_user", None)
        actor_email = actor.email if actor is not None and actor.email else "admin"
        try:
            receipt = await asyncio.to_thread(
                self.deploy.trigger,
                body["action"],
                actor_email=actor_email,
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        except DeployNotConfigured as exc:
            return JSONResponse(
                {"error": str(exc), "code": "deploy_unconfigured"},
                status_code=503,
            )
        except DeployBusy as exc:
            return JSONResponse(
                {
                    "error": str(exc),
                    "code": "deploy_busy",
                    "activeRunId": exc.active_run_id,
                },
                status_code=409,
            )
        except DeployCooldown as exc:
            return JSONResponse(
                {
                    "error": str(exc),
                    "code": "deploy_cooldown",
                    "retryAfter": exc.retry_after,
                },
                status_code=429,
                headers={"Retry-After": str(exc.retry_after)},
            )
        except DeployUpstreamError as exc:
            return JSONResponse({"error": str(exc)}, status_code=502)
        return JSONResponse(receipt, status_code=202)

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
            actor: UserRecord | None = getattr(request.state, "admin_user", None)
            if actor is not None and user_id == actor.user_id:
                return JSONResponse(
                    {"error": "현재 로그인한 본인 계정은 삭제할 수 없습니다"},
                    status_code=400,
                )

            def delete_all() -> int | None:
                target = store_or_err.get_user(user_id)
                if target is None:
                    return None
                if target.get("isDefaultAdmin"):
                    raise ValueError("기본 최고 관리자 계정은 삭제할 수 없습니다")
                deleted_builds = self.sessions.delete_all_user_builds(user_id)
                store_or_err.delete_user(user_id)
                return deleted_builds

            try:
                deleted_builds = await asyncio.to_thread(delete_all)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            if deleted_builds is None:
                return JSONResponse(
                    {"error": "사용자를 찾을 수 없습니다"}, status_code=404
                )
            return JSONResponse({"deleted": True, "deletedBuilds": deleted_builds})

        # PATCH: 닉네임, 계정 상태(정지/해제), 정지 사유, 관리자 메모, 관리자 권한 수정
        if (
            request.headers.get("content-type", "").partition(";")[0].strip().lower()
            != "application/json"
        ):
            return JSONResponse(
                {"error": "application/json 본문이 필요합니다"}, status_code=415
            )
        body = await read_json_body(request, limit=4096)
        allowed = {"displayName", "status", "suspendedReason", "adminNote", "isAdmin"}
        if not isinstance(body, dict) or not body or not (set(body) <= allowed):
            return JSONResponse(
                {
                    "error": "displayName, status, suspendedReason, adminNote, isAdmin 중 하나 이상의 유효한 필드가 필요합니다"
                },
                status_code=400,
            )
        actor = getattr(request.state, "admin_user", None)
        if actor is not None and user_id == actor.user_id:
            if body.get("isAdmin") is False:
                return JSONResponse(
                    {
                        "error": "현재 로그인한 본인 계정의 관리자 권한은 해제할 수 없습니다"
                    },
                    status_code=400,
                )
            if body.get("status") == "suspended":
                return JSONResponse(
                    {"error": "현재 로그인한 본인 계정은 정지할 수 없습니다"},
                    status_code=400,
                )

        def apply_patch() -> dict | None:
            updated = store_or_err.admin_update_user(
                user_id,
                display_name=body.get("displayName", _UNSET),
                status=body.get("status", _UNSET),
                suspended_reason=body.get("suspendedReason", _UNSET),
                admin_note=body.get("adminNote", _UNSET),
                is_admin=body.get("isAdmin", _UNSET),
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

    async def list_error_logs(self, request: Request) -> Response:
        """실시간 에러·이상 로그 목록과 기간별 요약 통계를 반환한다."""
        query = request.query_params
        try:
            hours = int(query.get("hours", "24"))
            limit = int(query.get("limit", "50"))
            offset = int(query.get("offset", "0"))
        except ValueError:
            return JSONResponse(
                {"error": "에러 로그 조회 기간·limit·offset 형식이 올바르지 않습니다"},
                status_code=400,
            )
        if offset < 0 or limit < 1:
            return JSONResponse(
                {"error": "limit은 1 이상, offset은 0 이상이어야 합니다"},
                status_code=400,
            )
        category = query.get("category", "all")
        level = query.get("level", "all")
        game = query.get("game", "all")
        client = query.get("client", "all")
        q = query.get("q", "")
        try:
            payload = await asyncio.to_thread(
                self.analytics.query_error_logs,
                category=category,
                level=level,
                game=game,
                client=client,
                hours=hours,
                q=q,
                limit=limit,
                offset=offset,
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse(payload)

    async def session_anomalies(self, request: Request) -> Response:
        """최근 저장된 빌드들의 주무기 누락·스킬 비활성 이상을 실시간 스캔한다."""
        query = request.query_params
        try:
            limit = int(query.get("limit", "200"))
        except ValueError:
            return JSONResponse(
                {"error": "빌드 스캔 limit 형식이 올바르지 않습니다"},
                status_code=400,
            )
        if limit < 1:
            return JSONResponse(
                {"error": "빌드 스캔 limit은 1 이상이어야 합니다"},
                status_code=400,
            )
        game = query.get("game", "poe2")
        try:
            payload = await asyncio.to_thread(
                self.sessions.audit_recent_session_anomalies,
                game=game,
                limit=limit,
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse(payload)
