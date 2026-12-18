"""System-browser approval and narrowly scoped desktop access to account builds."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hmac
import re
from typing import Any
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from pob_ai.engine import EngineError

from .admin_error_logs import attach_item_clipboard
from .auth_api import GoogleAuthController, pkce_challenge
from .auth_store import UserRecord
from .db_store import DbUnavailableError
from .economy_service import EconomyService
from .http_policy import (
    ClientLimits,
    ItemComparisonBudget,
    JsonBodyError,
    read_json_body,
    resolve_desktop_client,
    same_origin,
)
from .i18n_bundle import I18nBundle, I18nBundleError
from .item_clipboard_normalizer import ItemClipboardNormalizer
from .overlay_craft_upside import craft_candidates, unsupported_result
from .overlay_store import OverlayDevice, OverlayError, OverlayLogin
from .passive_guide import build_passive_guide
from .sessions import WebSessionManager

_SCOPE = "overlay:compare"
_PASSIVE_SCOPE = "overlay:compare overlay:passive"
_NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
_BEARER = re.compile(r"Bearer +([A-Za-z0-9_-]{43})", re.IGNORECASE | re.ASCII)
_LOGIN_FIELDS = {
    "port",
    "state",
    "code_challenge",
    "code_challenge_method",
    "device_name",
    "app_version",
    "passive_access",
}


def _response(result: dict[str, Any], status: int = 200) -> JSONResponse:
    return JSONResponse(result, status_code=status, headers=_NO_STORE)


async def overlay_error(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, OverlayError)
    body: dict[str, Any] = {"code": error.code, "error": error.message}
    headers = _NO_STORE.copy()
    if error.retry_after is not None:
        body["interval"] = error.retry_after
        headers["Retry-After"] = str(error.retry_after)
    if error.code == "invalid_token":
        headers["WWW-Authenticate"] = 'Bearer error="invalid_token"'
    return JSONResponse(body, status_code=error.status_code, headers=headers)


def _invalid() -> OverlayError:
    return OverlayError("invalid_request", "기기 연결 요청 형식이 잘못되었습니다", 400)


def _unavailable_build() -> OverlayError:
    return OverlayError("build_unavailable", "이 계정이 소유한 빌드가 필요합니다", 403)


def _text(value: Any, limit: int = 128) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or not value.isprintable()
    ):
        raise _invalid()
    return value.strip()


async def _body(
    request: Request, allowed: set[str], *, limit: int = 2048
) -> dict[str, Any]:
    if (
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "application/json"
    ):
        raise _invalid()
    try:
        body = await read_json_body(request, limit=limit)
    except JsonBodyError as exc:
        raise OverlayError(
            "invalid_request", str(exc.detail), exc.status_code
        ) from None
    if not isinstance(body, dict) or body.keys() - allowed:
        raise _invalid()
    return body


def _native(request: Request) -> None:
    # These routes are called directly by the desktop HTTP client, never by a WebView.
    if "origin" in request.headers or any(
        k.startswith("sec-fetch-") for k in request.headers
    ):
        raise OverlayError(
            "native_client_required", "데스크톱 앱에서 요청해 주세요", 403
        )


def _bearer(request: Request) -> str:
    _native(request)
    values = request.headers.getlist("authorization")
    match = _BEARER.fullmatch(values[0]) if len(values) == 1 else None
    if not match:
        raise OverlayError("invalid_token", "기기 연결이 필요합니다", 401)
    return match[1]


def _build_handle(token: str, session_id: str) -> str:
    # A web session ID would itself grant access to the full shared build and XML.
    return hmac.digest(
        token.encode("ascii"), session_id.encode("utf-8"), "sha256"
    ).hex()


@dataclass(frozen=True)
class OverlayGrant:
    device: OverlayDevice
    token: str = field(repr=False)

    @property
    def selected_session_id(self) -> str:
        if self.device.session_id is None:
            raise _unavailable_build()
        return self.device.session_id


class OverlayApi:
    def __init__(
        self,
        auth: GoogleAuthController,
        sessions: WebSessionManager,
        limits: ClientLimits,
        clipboard: ItemClipboardNormalizer,
        comparisons: ItemComparisonBudget,
        bundle: I18nBundle | None = None,
        economy: EconomyService | None = None,
    ) -> None:
        self.auth = auth
        self.store = auth.store.overlay
        self.sessions = sessions
        self.limits = limits
        self.clipboard = clipboard
        self.comparisons = comparisons
        self.bundle = bundle
        self.economy = economy

    async def trade_normalize(self, request: Request) -> JSONResponse:
        if limited := self.limits.check(request, "trade_normalize"):
            return limited
        _native(request)
        body = await _body(request, {"game", "raw"}, limit=8192)
        game, raw = body.get("game"), body.get("raw")
        if (
            game not in ("poe1", "poe2")
            or not isinstance(raw, str)
            or not raw.strip()
            or re.search(r"[\ud800-\udfff]", raw)
        ):
            raise OverlayError(
                "invalid_request", "게임과 아이템 원문을 확인해 주세요", 400
            )
        unresolved_lines: list[str] = []
        try:
            item, detail = await asyncio.to_thread(
                self.clipboard.normalize_trade_with_diagnostics,
                game,
                raw,
                unresolved_lines=unresolved_lines,
            )
        except (DbUnavailableError, I18nBundleError):
            raise OverlayError(
                "dictionary_unavailable", "아이템 사전을 불러올 수 없습니다", 503
            ) from None
        if item is None:
            message = "아이템을 식별할 수 없습니다"
            request.state.error_log = {
                "category": "item_error",
                "code": "item_unresolved",
                "message": message,
                "game": game,
                "feature": "overlay_price_check",
                "detail": detail,
            }
            attach_item_clipboard(
                request.state.error_log, raw, detail, unresolved_lines=unresolved_lines
            )
            raise OverlayError("item_unresolved", message, 422)
        request.state.usage_event = ("overlay_price_check", game)
        return _response(item)

    async def craft_candidates(self, request: Request) -> JSONResponse:
        _native(request)
        return await self._run_craft_candidates(request, native=True)

    async def web_craft_candidates(self, request: Request) -> JSONResponse:
        # 웹 브라우저 모달 전용 동출처 읽기 전용 경로(네이티브 /api/overlay/craft-candidates 보안 경계 유지)
        scheme = "https" if self.auth.public_mode else self.limits.scheme(request)
        origins = request.headers.getlist("origin")
        if not same_origin(request, scheme) or len(origins) != 1:
            raise OverlayError("invalid_origin", "동일한 출처에서 요청해 주세요", 403)
        return await self._run_craft_candidates(request, native=False)

    async def _run_craft_candidates(
        self, request: Request, *, native: bool
    ) -> JSONResponse:
        if limited := self.limits.check(request, "craft_candidates"):
            return limited
        body = await _body(request, {"game", "league", "raw", "lang"}, limit=8192)
        game, raw, lang = body.get("game"), body.get("raw"), body.get("lang")
        league = _text(body.get("league"))
        if (
            game not in ("poe1", "poe2")
            or lang not in ("ko", "en")
            or not isinstance(raw, str)
            or not raw.strip()
            or re.search(r"[\ud800-\udfff]", raw)
        ):
            raise OverlayError(
                "invalid_request", "아이템과 리그 정보를 확인해 주세요", 400
            )
        if game != "poe2":
            return _response(
                unsupported_result(
                    game,
                    league,
                    "현재 PoE 2 장비만 지원합니다."
                    if lang == "ko"
                    else "Only PoE 2 equipment is supported.",
                )
            )
        peer = self.limits.peer(request)

        def read() -> dict[str, Any]:
            # Keep the reservation until the worker finishes, even on disconnect.
            with self.comparisons.admit(f"craft:{peer}", peer, None) as admitted:
                if not admitted:
                    raise OverlayError("server_busy", "다른 비교가 진행 중입니다", 503)
                item = self.clipboard.normalize_affix_item(game, raw)
                if item is None:
                    return unsupported_result(
                        game,
                        league,
                        "고급 복사한 희귀 장비의 기존 접사를 확인할 수 없습니다."
                        if lang == "ko"
                        else "Cannot verify the rare item's advanced modifier details.",
                    )
                with self.sessions.standalone_craft_engine("poe2") as engine:
                    return craft_candidates(
                        game=game, league=league, lang=lang, item=item, engine=engine
                    )

        try:
            payload = await asyncio.to_thread(read)
        except (DbUnavailableError, I18nBundleError) as exc:
            raise OverlayError(
                "dictionary_unavailable", "아이템 사전을 불러올 수 없습니다", 503
            ) from exc
        except EngineError as exc:
            raise OverlayError(
                "engine_unavailable", "접사 후보를 확인할 수 없습니다", 503
            ) from exc
        # Do not reserve a PoB worker or comparison slot during provider I/O.
        if payload.get("eligible") and self.economy is not None:
            payload["currencyRates"] = await asyncio.to_thread(
                self.economy.currency_rates, game, league
            )
        if native or resolve_desktop_client(request)[0]:
            request.state.usage_event = ("overlay_craft_upside", game)
        return _response(payload)

    def _origin(self, request: Request) -> str:
        configured = self.auth.config.public_origin
        if configured:
            origin = urlsplit(configured)
            if (
                not origin.hostname
                or origin.username is not None
                or origin.path not in ("", "/")
                or origin.query
                or origin.fragment
                or (
                    origin.scheme != "https"
                    and (
                        self.auth.public_mode
                        or origin.scheme != "http"
                        or origin.hostname not in ("127.0.0.1", "localhost", "::1")
                    )
                )
            ):
                raise OverlayError(
                    "invalid_origin", "승인 페이지 주소를 확인해 주세요", 503
                )
            return configured.rstrip("/")
        if self.auth.public_mode:
            return "https://pobagent.com"
        # A Host header from an unauthenticated client cannot choose an external URL.
        if request.url.hostname in ("127.0.0.1", "localhost", "::1"):
            port = request.url.port
            host = "[::1]" if request.url.hostname == "::1" else request.url.hostname
            return f"{self.limits.scheme(request)}://{host}" + (
                f":{port}" if port else ""
            )
        return "http://127.0.0.1:8765"

    async def _browser_user(self, request: Request) -> UserRecord:
        scheme = "https" if self.auth.public_mode else self.limits.scheme(request)
        origins = request.headers.getlist("origin")
        if (
            not same_origin(request, scheme)
            or len(origins) > 1
            or (request.method not in ("GET", "HEAD") and not origins)
        ):
            raise OverlayError("invalid_origin", "동일한 출처에서 요청해 주세요", 403)
        user = await self.auth.resolve_user(request)
        if user is None or user.status != "active":
            raise OverlayError("login_required", "Google 로그인이 필요합니다", 401)
        return user

    def _require_build(self, user_id: str, session_id: str) -> None:
        if not self.sessions.owns_account_build(user_id, session_id):
            raise _unavailable_build()

    def _authenticate(self, request: Request) -> OverlayGrant:
        token = _bearer(request)
        return OverlayGrant(self.store.authenticate(token), token)

    def authorize(self, request: Request) -> OverlayGrant:
        grant = self._authenticate(request)
        self._require_build(grant.device.user.user_id, grant.selected_session_id)
        return grant

    def revalidate(self, grant: OverlayGrant) -> None:
        current = self.store.authenticate(grant.token, touch=False)
        if current.session_id != grant.device.session_id:
            raise OverlayError(
                "build_changed", "기기에서 비교할 빌드가 변경되었습니다", 409
            )
        if current.session_id is not None:
            self._require_build(current.user.user_id, current.session_id)

    async def auth_start(self, request: Request) -> Response:
        return await self._start_login(request, desktop_web=False)

    async def desktop_start(self, request: Request) -> Response:
        return await self._start_login(request, desktop_web=True)

    async def _start_login(self, request: Request, *, desktop_web: bool) -> Response:
        if limited := self.limits.check(request, "pair_start"):
            return limited
        # 시스템 브라우저의 직접 탐색만 허용하고 다른 사이트의 링크/하위 요청은 거부한다.
        if (
            request.method != "GET"
            or request.headers.get("sec-fetch-site", "none") != "none"
            or request.headers.get("sec-fetch-mode", "navigate") != "navigate"
            or request.headers.get("sec-fetch-dest", "document") != "document"
            or "origin" in request.headers
        ):
            raise OverlayError(
                "invalid_origin", "데스크톱 앱에서 로그인을 시작해 주세요", 403
            )
        query = request.query_params
        port = query.get("port", "")
        state = query.get("state", "")
        challenge = query.get("code_challenge", "")
        if (
            len(query.multi_items()) != len(query)
            or set(query) - _LOGIN_FIELDS
            or query.get("passive_access") not in (None, "1")
            or not re.fullmatch(r"[1-9][0-9]{3,4}", port)
            or not 1024 <= int(port) <= 65535
            or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", state)
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", challenge)
            or query.get("code_challenge_method") != "S256"
        ):
            raise _invalid()
        login = OverlayLogin(
            port=int(port),
            client_state=state,
            code_challenge=challenge,
            device_name=_text(query.get("device_name", "POB AGENT"), 64),
            app_version=_text(query["app_version"], 32)
            if "app_version" in query
            else None,
            desktop_web=desktop_web,
            passive_access=query.get("passive_access") == "1",
        )
        return await self.auth.begin_google_login(request, overlay=login)

    def _latest_build(self, user_id: str) -> str | None:
        rows = self.sessions.list_user_builds(user_id)
        return rows[0]["sessionId"] if rows else None

    async def auth_exchange(self, request: Request) -> JSONResponse:
        return await self._exchange_login(request, desktop_web=False)

    async def desktop_exchange(self, request: Request) -> JSONResponse:
        return await self._exchange_login(request, desktop_web=True)

    async def _exchange_login(
        self, request: Request, *, desktop_web: bool
    ) -> JSONResponse:
        if limited := self.limits.check(request, "pair_token"):
            return limited
        _native(request)
        body = await _body(request, {"code", "codeVerifier"})
        code, verifier = body.get("code"), body.get("codeVerifier")
        if (
            not isinstance(code, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", code)
            or not isinstance(verifier, str)
            or not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier)
        ):
            raise _invalid()
        challenge = pkce_challenge(verifier)
        if desktop_web:
            token, device, ticket = await asyncio.to_thread(
                self.store.exchange_desktop_code, code, challenge, self._latest_build
            )
        else:
            token, device = await asyncio.to_thread(
                self.store.exchange_auth_code, code, challenge, self._latest_build
            )
        view = await asyncio.to_thread(
            self._device_view, OverlayGrant(device, token), include_builds=True
        )
        if desktop_web:
            view["webRedeemTicket"] = ticket
        request.state.usage_event = ("desktop_login", None)
        return _response({**view, "status": "approved", "deviceToken": token})

    async def start(self, request: Request) -> JSONResponse:
        if limited := self.limits.check(request, "pair_start"):
            return limited
        _native(request)
        origin = self._origin(request)
        body = await _body(request, {"deviceName", "appVersion"})
        name = _text(body.get("deviceName", "POB AGENT"), 64)
        version = _text(body["appVersion"], 32) if "appVersion" in body else None
        result = await asyncio.to_thread(self.store.start, name, version)
        return _response({**result, "verificationUrl": origin + "/overlay/pair"})

    async def info(self, request: Request) -> JSONResponse:
        if limited := self.limits.check(request, "pair_decision"):
            return limited
        user = await self._browser_user(request)
        query = request.query_params
        if len(query.multi_items()) != 1 or "code" not in query:
            raise _invalid()
        data = await asyncio.to_thread(self.store.info, _text(query["code"], 32))
        builds = await asyncio.to_thread(self.sessions.list_user_builds, user.user_id)
        return _response(
            {**data, "scope": _SCOPE, "user": user.public_dict(), "builds": builds}
        )

    async def approve(self, request: Request) -> JSONResponse:
        if limited := self.limits.check(request, "pair_decision"):
            return limited
        user = await self._browser_user(request)
        body = await _body(
            request, {"userCode", "sessionId", "decision", "passiveAccess"}
        )
        passive_access = body.get("passiveAccess", False)
        if not isinstance(passive_access, bool):
            raise _invalid()
        code = _text(body.get("userCode"), 32)
        if body.get("decision") == "deny" and "sessionId" not in body:
            sid = None
        elif "decision" not in body:
            sid = _text(body.get("sessionId"))
            await asyncio.to_thread(self._require_build, user.user_id, sid)
        else:
            raise _invalid()
        await asyncio.to_thread(
            self.store.decide,
            code,
            user.user_id,
            sid,
            passive_access=passive_access and sid is not None,
        )
        return _response({"status": "approved" if sid else "denied"})

    def _device_view(
        self, grant: OverlayGrant, *, include_builds: bool
    ) -> dict[str, Any]:
        device, token = grant.device, grant.token
        rows = self.sessions.list_user_builds(device.user.user_id)
        builds = [
            {
                "sessionId": _build_handle(token, row["sessionId"]),
                "name": row["name"],
                "game": row["game"],
                "revision": row["revision"],
                "treeVersion": row["summary"].get("treeVersion"),
            }
            for row in rows
        ]
        build = None
        if device.session_id is not None:
            selected = _build_handle(token, device.session_id)
            build = next((b for b in builds if b["sessionId"] == selected), None)
            if build is None:
                raise _unavailable_build()
        self.revalidate(grant)
        result = {
            "tokenId": device.token_id,
            "deviceName": device.device_name,
            "expiresAt": int(device.expires_at),
            "scope": _PASSIVE_SCOPE if device.passive_access else _SCOPE,
            "user": {"name": device.user.display_name},
            "build": build,
        }
        if include_builds:
            result["builds"] = builds
        return result

    async def token(self, request: Request) -> JSONResponse:
        if limited := self.limits.check(request, "pair_token"):
            return limited
        _native(request)
        body = await _body(request, {"deviceCode"})
        code = _text(body.get("deviceCode"))
        result = await asyncio.to_thread(self.store.exchange, code, self._require_build)
        if result is None:
            return _response({"status": "authorization_pending"}, 202)
        token, device = result
        view = await asyncio.to_thread(
            self._device_view, OverlayGrant(device, token), include_builds=False
        )
        request.state.usage_event = ("desktop_login", None)
        return _response({**view, "status": "approved", "deviceToken": token})

    def _switch(self, grant: OverlayGrant, handle: str) -> OverlayGrant:
        uid = grant.device.user.user_id
        for row in self.sessions.list_user_builds(uid):
            sid = row["sessionId"]
            if _build_handle(grant.token, sid) == handle:
                self._require_build(uid, sid)
                device = self.store.switch(grant.token, sid)
                return OverlayGrant(device, grant.token)
        raise _unavailable_build()

    async def me(self, request: Request) -> JSONResponse:
        if limited := self.limits.check(request, "overlay_device"):
            return limited
        grant = await asyncio.to_thread(self._authenticate, request)
        if request.method == "PATCH":
            if grant.device.session_id is not None:
                await asyncio.to_thread(
                    self._require_build,
                    grant.device.user.user_id,
                    grant.device.session_id,
                )
            body = await _body(request, {"sessionId"})
            grant = await asyncio.to_thread(
                self._switch, grant, _text(body.get("sessionId"))
            )
        view = await asyncio.to_thread(self._device_view, grant, include_builds=True)
        request.state.usage_event = ("overlay_session", None)
        return _response(view)

    def _read_passives(
        self, request: Request, *, mode: str, lang: str
    ) -> dict[str, Any]:
        grant = self.authorize(request)
        if not grant.device.passive_access:
            raise OverlayError(
                "passive_consent_required",
                "패시브 조회와 내보내기를 허용하려면 앱에서 다시 로그인해 주세요",
                403,
            )

        def revalidate() -> None:
            self.revalidate(grant)

        sid = grant.selected_session_id
        with self.comparisons.admit(
            sid, self.limits.peer(request), grant.device.user.user_id
        ) as admitted:
            if not admitted:
                raise OverlayError(
                    "server_busy",
                    "빌드가 사용 중입니다. 잠시 후 다시 시도해 주세요",
                    503,
                )
            try:
                session = self.sessions.get(sid)
            except KeyError:
                raise _unavailable_build() from None
            try:
                if mode == "export":
                    if session.game != "poe2":
                        raise OverlayError(
                            "game_mismatch",
                            "PoE 2 빌드만 게임으로 내보낼 수 있습니다",
                            400,
                        )
                    result = self.sessions.export_poe2_build(
                        session, lang=lang, revalidate=revalidate
                    )
                    result["game"] = session.game
                else:
                    result = build_passive_guide(
                        self.sessions,
                        session,
                        lang,
                        _build_handle(grant.token, sid),
                        bundle=self.bundle,
                        revalidate=revalidate,
                    )
            except KeyError:
                # use_engine also rejects a session closed after get(). A
                # missing field in a live engine response is a separate error.
                if not session.closed:
                    raise
                raise _unavailable_build() from None
            except (EngineError, I18nBundleError) as exc:
                raise OverlayError(
                    "engine_unavailable", "패시브 정보를 읽을 수 없습니다", 503
                ) from exc
            revalidate()
            return result

    @staticmethod
    def _parse_lang_query(request: Request) -> str:
        query = request.query_params
        lang = query.get("lang", "en")
        if (
            len(query.multi_items()) > 1
            or set(query) - {"lang"}
            or lang not in ("en", "ko", "ja")
        ):
            raise _invalid()
        return lang

    async def build_planner_export(self, request: Request) -> JSONResponse:
        if limited := self.limits.check(request, "overlay_device"):
            return limited
        lang = self._parse_lang_query(request)
        result = await asyncio.to_thread(
            self._read_passives, request, mode="export", lang=lang
        )
        if request.method == "GET":
            request.state.usage_event = ("overlay_build_export", result["game"])
        return _response(result)

    async def passive_guide(self, request: Request) -> JSONResponse:
        if limited := self.limits.check(request, "overlay_device"):
            return limited
        lang = self._parse_lang_query(request)
        result = await asyncio.to_thread(
            self._read_passives, request, mode="guide", lang=lang
        )
        if request.method == "GET":
            request.state.usage_event = ("overlay_passive_guide", result["game"])
        return _response(result)

    async def revoke(self, request: Request) -> JSONResponse:
        if limited := self.limits.check(request, "overlay_device"):
            return limited
        # A device can relinquish its own grant even after its target was deleted.
        device = await asyncio.to_thread(
            self.store.authenticate, _bearer(request), touch=False
        )
        await asyncio.to_thread(self.store.revoke, device.user.user_id, device.token_id)
        return _response({"revoked": True})

    def _devices(self, user_id: str) -> list[dict[str, Any]]:
        rows = self.sessions.list_user_builds(user_id)
        by_id = {row["sessionId"]: row for row in rows}
        devices = []
        for device in self.store.list_devices(user_id):
            row = by_id.get(device.session_id)
            devices.append(
                {
                    "tokenId": device.token_id,
                    "deviceName": device.device_name,
                    "sessionId": device.session_id if row else None,
                    "buildName": row["name"] if row else None,
                    "game": row["game"] if row else None,
                    "createdAt": device.created_at,
                    "lastUsedAt": device.last_used_at,
                    "expiresAt": device.expires_at,
                }
            )
        return devices

    async def devices(self, request: Request) -> JSONResponse:
        if limited := self.limits.check(request, "overlay_device"):
            return limited
        user = await self._browser_user(request)
        if request.method == "DELETE":
            token_id = request.path_params.get("token_id")
            revoked = await asyncio.to_thread(self.store.revoke, user.user_id, token_id)
            if token_id is not None and not revoked:
                raise OverlayError("device_not_found", "연결된 기기가 없습니다", 404)
            return _response({"revoked": True})
        return _response(
            {"devices": await asyncio.to_thread(self._devices, user.user_id)}
        )

    def routes(self) -> list[Route]:
        return [
            Route(
                "/api/overlay/craft-candidates", self.craft_candidates, methods=["POST"]
            ),
            Route(
                "/api/items/craft-candidates",
                self.web_craft_candidates,
                methods=["POST"],
            ),
            Route(
                "/api/overlay/trade-normalize", self.trade_normalize, methods=["POST"]
            ),
            Route("/api/overlay/auth/start", self.auth_start, methods=["GET"]),
            Route("/api/overlay/auth/exchange", self.auth_exchange, methods=["POST"]),
            Route("/api/auth/desktop/start", self.desktop_start, methods=["GET"]),
            Route(
                "/api/auth/desktop/exchange", self.desktop_exchange, methods=["POST"]
            ),
            Route("/api/overlay/pairing/start", self.start, methods=["POST"]),
            Route("/api/overlay/pairing/info", self.info, methods=["GET"]),
            Route("/api/overlay/pairing/approve", self.approve, methods=["POST"]),
            Route("/api/overlay/pairing/token", self.token, methods=["POST"]),
            Route("/api/overlay/me", self.me, methods=["GET"]),
            Route("/api/overlay/passive-guide", self.passive_guide, methods=["GET"]),
            Route(
                "/api/overlay/build-planner-export",
                self.build_planner_export,
                methods=["GET"],
            ),
            Route("/api/overlay/me/build", self.me, methods=["PATCH"]),
            Route("/api/overlay/revoke", self.revoke, methods=["POST"]),
            Route("/api/me/overlay-devices", self.devices, methods=["GET", "DELETE"]),
            Route(
                "/api/me/overlay-devices/{token_id}", self.devices, methods=["DELETE"]
            ),
        ]
