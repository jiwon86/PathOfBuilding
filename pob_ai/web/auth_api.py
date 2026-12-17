"""Google OAuth 2.0 (PKCE S256) 인증 핸들러 및 세션 쿠키 관리."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from hashlib import sha256
import json
import logging
import os
import re
import secrets
from typing import Any
from urllib.parse import parse_qs, urlencode

import httpx
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from .auth_store import (
    AUTH_SESSION_LIFETIME_SECONDS,
    MAX_ACTIVE_PATS_PER_USER,
    OAUTH_STATE_LIFETIME_SECONDS,
    AuthStore,
    OAuthStateRecord,
    PersonalTokenLimitExceeded,
    UserRecord,
)
from .avatar_image import (
    MAX_AVATAR_REQUEST_BYTES,
    MAX_AVATAR_UPLOAD_BYTES,
    AvatarImageError,
    normalize_avatar_image,
)
from .desktop_consent import desktop_consent_page
from .http_policy import ClientLimits, JsonBodyError, read_json_body, same_origin
from .overlay_store import OverlayLogin

_LOG = logging.getLogger(__name__)

AUTH_COOKIE_NAME = "pob_user_session"
_OAUTH_STATE_COOKIE = "pob_oauth_state"
_DESKTOP_TICKET_COOKIE = "pob_desktop_redeem"
_DESKTOP_REDEEM = "/api/auth/desktop/redeem"
_OAUTH_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
_PAT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,40}$")
_AVATAR_FILE_RE = re.compile(r"^([a-f0-9]{32})\.webp$")
_AVATAR_PUBLIC_HEADERS = {
    "Cache-Control": "public, max-age=31536000, immutable",
    "X-Content-Type-Options": "nosniff",
}
_NO_STORE_COOKIE = {"Cache-Control": "no-store", "Vary": "Cookie"}
_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str
    name: str
    avatar_url: str | None = None


@dataclass(frozen=True)
class GoogleOAuthConfig:
    client_id: str = ""
    client_secret: str = ""
    public_origin: str = ""

    @property
    def enabled(self) -> bool:
        return bool(self.client_id and self.client_secret)

    @classmethod
    def from_env(cls) -> GoogleOAuthConfig:
        return cls(
            client_id=os.environ.get("POB_GOOGLE_CLIENT_ID", "").strip(),
            client_secret=os.environ.get("POB_GOOGLE_CLIENT_SECRET", "").strip(),
            public_origin=os.environ.get("POB_PUBLIC_ORIGIN", "").strip().rstrip("/"),
        )


GoogleExchangeFn = Callable[[str, str, str, str], Awaitable[GoogleIdentity]]


def pkce_challenge(verifier: str) -> str:
    digest = sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _safe_next_path(raw: str | None) -> str:
    """오픈 리다이렉트를 차단하고 같은 출처의 안전한 상대 경로만 허용한다."""
    if not raw or not isinstance(raw, str):
        return "/"
    path = raw.strip()
    if (
        not path.startswith("/")
        or path.startswith("//")
        or path.startswith("/\\")
        or "\r" in path
        or "\n" in path
        or len(path) > 256
    ):
        return "/"
    return path


def _redirect_with_error(next_path: str, code: str) -> str:
    sep = "&" if "?" in next_path else "?"
    return f"{next_path}{sep}{urlencode({'auth_error': code})}"


def _loopback_url(login: OverlayLogin, **result: str) -> str:
    query = urlencode({**result, "state": login.client_state})
    return f"http://127.0.0.1:{login.port}/callback?{query}"


async def _avatar_body_chunks(request: Request) -> AsyncGenerator[bytes, None]:
    """프로필 이미지 멀티파트 본문 크기를 제한하면서 안전하게 스트리밍한다."""
    remaining = MAX_AVATAR_REQUEST_BYTES
    if header := request.headers.get("content-length"):
        try:
            length = int(header)
            if length < 0:
                raise ValueError
        except ValueError as exc:
            raise MultiPartException("올바르지 않은 요청 본문 길이입니다") from exc
        if length > remaining:
            raise AvatarImageError(
                "프로필 이미지는 최대 2MB까지 업로드할 수 있습니다",
                status_code=413,
                code="avatar_too_large",
            )
    try:
        async for chunk in request.stream():
            remaining -= len(chunk)
            if remaining < 0:
                raise AvatarImageError(
                    "프로필 이미지는 최대 2MB까지 업로드할 수 있습니다",
                    status_code=413,
                    code="avatar_too_large",
                )
            yield chunk
    except ClientDisconnect as exc:
        raise MultiPartException("이미지 업로드 요청이 도중에 끊겼습니다") from exc


def _etag_matches(raw_inm: str, etag: str) -> bool:
    if not raw_inm:
        return False
    for part in raw_inm.split(","):
        token = part.strip()
        if not token:
            continue
        if token.startswith("W/"):
            token = token[2:].strip()
        if token == "*" or token == etag:
            return True
    return False


def _finish_oauth(url: str, *, status_code: int = 302) -> RedirectResponse:
    response = RedirectResponse(url, status_code=status_code, headers=_OAUTH_HEADERS)
    response.delete_cookie(_OAUTH_STATE_COOKIE, path="/api/auth")
    return response


def _oauth_error(error: str, saved: OAuthStateRecord | None = None) -> RedirectResponse:
    if saved and saved.overlay:
        return _finish_oauth(_loopback_url(saved.overlay, error=error))
    return _finish_oauth(_redirect_with_error(saved.next_path if saved else "/", error))


async def _consent_form(request: Request) -> tuple[str, bool] | None:
    if (
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "application/x-www-form-urlencoded"
    ):
        return None
    content = bytearray()
    try:
        async for chunk in request.stream():
            if len(content) + len(chunk) > 256:
                return None
            content.extend(chunk)
        fields = parse_qs(
            content.decode("ascii"), strict_parsing=True, max_num_fields=2
        )
    except (ValueError, ClientDisconnect):
        return None
    confirmation = fields.get("confirmation", [])
    decision = fields.get("decision")
    if (
        len(confirmation) != 1
        or not re.fullmatch(r"[A-Za-z0-9_-]{43}", confirmation[0])
        or decision not in (["approve"], ["deny"])
    ):
        return None
    return confirmation[0], decision == ["approve"]


def _decode_jwt_payload_unverified(id_token: str) -> dict[str, Any]:
    """Google 토큰 엔드포인트의 TLS 직결 응답에 포함된 id_token 페이로드를 파싱한다."""
    parts = id_token.split(".")
    if len(parts) != 3:
        return {}
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, UnicodeDecodeError):
        return {}


async def _exchange_google_code(
    config: GoogleOAuthConfig,
    code: str,
    code_verifier: str,
    redirect_uri: str,
    expected_nonce: str,
) -> GoogleIdentity:
    """Google OAuth 토큰 교환 및 OpenID Connect userinfo 조회를 수행한다."""
    async with httpx.AsyncClient(timeout=15.0) as client:
        token_res = await client.post(
            _GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": config.client_id,
                "client_secret": config.client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
            },
            headers={"Accept": "application/json"},
        )
        if token_res.status_code != 200:
            raise ValueError(f"Google 토큰 교환 실패 (HTTP {token_res.status_code})")
        token_data = token_res.json()
        access_token = str(token_data.get("access_token") or "")
        if not access_token:
            raise ValueError("Google 응답에 access_token이 없습니다")

        id_token = str(token_data.get("id_token") or "")
        if id_token:
            claims = _decode_jwt_payload_unverified(id_token)
            if claims.get("aud") and claims.get("aud") != config.client_id:
                raise ValueError("Google id_token 대상(aud)이 일치하지 않습니다")
            if claims.get("nonce") and claims.get("nonce") != expected_nonce:
                raise ValueError("Google id_token nonce가 일치하지 않습니다")

        info_res = await client.get(
            _GOOGLE_USERINFO_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json",
            },
        )
        if info_res.status_code != 200:
            raise ValueError(f"Google 프로필 조회 실패 (HTTP {info_res.status_code})")
        info = info_res.json()

    sub = str(info.get("sub") or "").strip()
    email = str(info.get("email") or "").strip()
    if not sub or not email:
        raise ValueError("Google 계정 식별 정보(sub/email)가 누락되었습니다")
    if info.get("email_verified") is False:
        raise ValueError("이메일 인증이 완료되지 않은 Google 계정입니다")
    name = str(info.get("name") or "").strip() or email.split("@", 1)[0]
    picture = str(info.get("picture") or "").strip() or None
    return GoogleIdentity(sub=sub, email=email, name=name, avatar_url=picture)


class GoogleAuthController:
    """Google OAuth 라우트와 요청 사용자 인증 헬퍼를 묶어 제공한다."""

    def __init__(
        self,
        store: AuthStore,
        limits: ClientLimits,
        *,
        config: GoogleOAuthConfig | None = None,
        public_mode: bool = False,
        exchange_fn: GoogleExchangeFn | None = None,
        on_login_claim: Callable[[Request, UserRecord], Awaitable[int]] | None = None,
        build_stats_fn: Callable[[UserRecord], Awaitable[tuple[int, int]]]
        | None = None,
    ) -> None:
        self.store = store
        self.limits = limits
        self.config = config if config is not None else GoogleOAuthConfig.from_env()
        self.public_mode = public_mode
        self._exchange_fn = exchange_fn
        self._on_login_claim = on_login_claim
        self._build_stats_fn = build_stats_fn

    def _cookie_secure(self, request: Request) -> bool:
        return self.public_mode or self.limits.scheme(request) == "https"

    def _callback_uri(self, request: Request) -> str:
        if self.config.public_origin:
            return f"{self.config.public_origin}/api/auth/google/callback"
        scheme = self.limits.scheme(request)
        host = request.headers.get("host") or request.url.netloc or "127.0.0.1:8765"
        return f"{scheme}://{host}/api/auth/google/callback"

    def _request_token(self, request: Request) -> str | None:
        raw = request.cookies.get(AUTH_COOKIE_NAME)
        if isinstance(raw, str) and _TOKEN_RE.fullmatch(raw):
            return raw
        return None

    def resolve_user_sync(self, request: Request) -> UserRecord | None:
        token = self._request_token(request)
        if token is None:
            return None
        return self.store.get_user_by_token(token)

    async def resolve_user(self, request: Request) -> UserRecord | None:
        token = self._request_token(request)
        if token is None:
            return None
        return await asyncio.to_thread(self.store.get_user_by_token, token)

    @staticmethod
    def has_authorization_header(request: Request) -> bool:
        """요청에 Authorization 헤더가 하나라도 포함되어 있는지 반환한다."""
        return bool(request.headers.getlist("authorization"))

    async def resolve_bearer_pat(
        self, request: Request, *, required_scope: str | None = None
    ) -> UserRecord | JSONResponse | None:
        """Authorization: Bearer 개인 API 토큰을 RFC 6750 규칙으로 검증한다.

        - Authorization 헤더가 없으면 None을 반환한다(호출부가 쿠키 인증으로 진행).
        - Authorization 헤더가 하나라도 있으면 쿠키로 절대 폴백하지 않고
          유효하지 않을 때 401/403 응답을 즉시 반환한다.
        """
        headers = request.headers.getlist("authorization")
        if not headers:
            return None

        def _unauthorized(message: str = "유효하지 않거나 만료된 API 토큰입니다") -> JSONResponse:
            return JSONResponse(
                {"error": message, "code": "invalid_token"},
                status_code=401,
                headers={
                    "WWW-Authenticate": 'Bearer realm="pob-agent", error="invalid_token"',
                    "Cache-Control": "no-store",
                },
            )

        if len(headers) != 1:
            return _unauthorized()
        scheme, sep, raw_token = headers[0].strip().partition(" ")
        raw_token = raw_token.strip()
        if not sep or scheme.lower() != "bearer" or not raw_token:
            return _unauthorized()

        verified = await asyncio.to_thread(self.store.verify_personal_token, raw_token)
        if verified is None:
            return _unauthorized()
        if verified.user.status != "active":
            return JSONResponse(
                {
                    "error": "정지된 계정은 API 토큰을 사용할 수 없습니다",
                    "code": "account_suspended",
                },
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        if required_scope and required_scope not in verified.token.scopes:
            return JSONResponse(
                {
                    "error": f"이 작업에 필요한 토큰 권한({required_scope})이 없습니다",
                    "code": "insufficient_scope",
                },
                status_code=403,
                headers={
                    "WWW-Authenticate": (
                        f'Bearer realm="pob-agent", error="insufficient_scope", scope="{required_scope}"'
                    ),
                    "Cache-Control": "no-store",
                },
            )
        return verified.user

    async def revoke_request_session(self, request: Request) -> bool:
        """요청 쿠키에 담긴 로그인 세션을 서버 저장소에서 무효화한다."""
        token = self._request_token(request)
        if token is None:
            return False
        return await asyncio.to_thread(self.store.delete_session, token)

    def clear_session_cookie(self, response: Response) -> None:
        """브라우저의 로그인 세션 쿠키를 만료시킨다."""
        response.delete_cookie(AUTH_COOKIE_NAME, path="/api")

    async def me_ep(self, request: Request) -> JSONResponse:
        user = await self.resolve_user(request)
        build_count = 0
        build_limit = 50
        if user is not None and self._build_stats_fn is not None:
            build_count, build_limit = await self._build_stats_fn(user)
        return JSONResponse(
            {
                "enabled": self.config.enabled,
                "user": user.public_dict() if user is not None else None,
                "buildCount": build_count,
                "buildLimit": build_limit,
            },
            headers={"Cache-Control": "no-store", "Vary": "Cookie"},
        )

    async def google_start_ep(self, request: Request) -> Response:
        if limited := self.limits.check(request, "auth"):
            return limited
        return await self.begin_google_login(request)

    async def begin_google_login(
        self, request: Request, *, overlay: OverlayLogin | None = None
    ) -> Response:
        next_path = (
            "/" if overlay else _safe_next_path(request.query_params.get("next"))
        )
        if not self.config.enabled:
            target = (
                _loopback_url(overlay, error="oauth_not_configured")
                if overlay
                else _redirect_with_error(next_path, "not_configured")
            )
            return RedirectResponse(target, status_code=302, headers=_OAUTH_HEADERS)

        code_verifier = secrets.token_urlsafe(48)
        nonce = secrets.token_urlsafe(24)
        state, state_cookie = await asyncio.to_thread(
            self.store.create_oauth_state,
            code_verifier=code_verifier,
            nonce=nonce,
            next_path=next_path,
            overlay=overlay,
        )
        params = urlencode(
            {
                "client_id": self.config.client_id,
                "redirect_uri": self._callback_uri(request),
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "nonce": nonce,
                "code_challenge": pkce_challenge(code_verifier),
                "code_challenge_method": "S256",
                "prompt": "select_account",
            }
        )
        response = RedirectResponse(
            f"{_GOOGLE_AUTH_URL}?{params}", status_code=302, headers=_OAUTH_HEADERS
        )
        response.set_cookie(
            _OAUTH_STATE_COOKIE,
            state_cookie,
            max_age=OAUTH_STATE_LIFETIME_SECONDS,
            path="/api/auth",
            httponly=True,
            samesite="lax",
            secure=self._cookie_secure(request),
        )
        return response

    async def google_callback_ep(self, request: Request) -> Response:
        if limited := self.limits.check(request, "auth"):
            return limited
        state_cookie = request.cookies.get(_OAUTH_STATE_COOKIE, "")
        query = request.query_params
        state_param = query.get("state", "")
        if (
            not self.config.enabled
            or len(query.getlist("state")) != 1
            or not _TOKEN_RE.fullmatch(state_param)
            or not _TOKEN_RE.fullmatch(state_cookie)
        ):
            return _oauth_error("invalid_state")

        saved_state = await asyncio.to_thread(
            self.store.consume_oauth_state, state_param, state_cookie
        )
        if saved_state is None:
            return _oauth_error("invalid_state")
        if "error" in query:
            cancelled = (
                query.getlist("error") == ["access_denied"] and "code" not in query
            )
            return _oauth_error(
                "cancelled" if cancelled else "oauth_failed", saved_state
            )
        auth_code = query.get("code", "")
        if not auth_code or len(query.getlist("code")) != 1:
            return _oauth_error("oauth_failed", saved_state)

        redirect_uri = self._callback_uri(request)
        try:
            if self._exchange_fn is not None:
                identity = await self._exchange_fn(
                    auth_code,
                    saved_state.code_verifier,
                    redirect_uri,
                    saved_state.nonce,
                )
            else:
                identity = await _exchange_google_code(
                    self.config,
                    auth_code,
                    saved_state.code_verifier,
                    redirect_uri,
                    saved_state.nonce,
                )
        except Exception as exc:
            _LOG.warning("Google OAuth 로그인 실패 (%s)", type(exc).__name__)
            return _oauth_error("oauth_failed", saved_state)

        user = await asyncio.to_thread(
            self.store.upsert_google_user,
            google_sub=identity.sub,
            email=identity.email,
            display_name=identity.name,
            avatar_url=identity.avatar_url,
        )
        if user.status != "active":
            return _oauth_error("suspended", saved_state)
        # 기기 위임은 기존 브라우저 계정이나 게스트 빌드의 소유권을 바꾸지 않는다.
        if saved_state.overlay is not None:
            if saved_state.overlay.desktop_web or saved_state.overlay.passive_access:
                confirmation = await asyncio.to_thread(
                    self.store.overlay.begin_consent,
                    user.user_id,
                    saved_state.overlay,
                    state_cookie,
                )
                if confirmation is None:
                    return _oauth_error("suspended", saved_state)
                return desktop_consent_page(
                    email=user.email,
                    is_admin=user.is_admin,
                    confirmation=confirmation,
                    port=saved_state.overlay.port,
                    desktop_web=saved_state.overlay.desktop_web,
                    passive_access=saved_state.overlay.passive_access,
                )
            code = await asyncio.to_thread(
                self.store.overlay.issue_auth_code, user.user_id, saved_state.overlay
            )
            if code is None:
                return _oauth_error("suspended", saved_state)
            return _finish_oauth(_loopback_url(saved_state.overlay, code=code))
        session_token = await asyncio.to_thread(self.store.create_session, user.user_id)

        if self._on_login_claim is not None:
            try:
                await self._on_login_claim(request, user)
            except Exception as exc:
                _LOG.warning("게스트 빌드 자동 편입 실패 (로그인은 유지): %s", exc)

        resp = _finish_oauth(saved_state.next_path)
        self._set_session_cookie(request, resp, session_token)
        return resp

    def _set_session_cookie(
        self, request: Request, resp: Response, session_token: str
    ) -> None:
        resp.set_cookie(
            AUTH_COOKIE_NAME,
            session_token,
            max_age=AUTH_SESSION_LIFETIME_SECONDS,
            path="/api",
            httponly=True,
            samesite="lax",
            secure=self._cookie_secure(request),
        )

    async def desktop_confirm_ep(self, request: Request) -> Response:
        if limited := self.limits.check(request, "auth"):
            return limited
        cookie = request.cookies.get(_OAUTH_STATE_COOKIE, "")
        scheme = "https" if self.public_mode else self.limits.scheme(request)
        if (
            not self.config.enabled
            or len(request.headers.getlist("origin")) != 1
            or not same_origin(request, scheme)
            or not _TOKEN_RE.fullmatch(cookie)
        ):
            return Response(status_code=403, headers=_OAUTH_HEADERS)
        form = await _consent_form(request)
        if form is None:
            return Response(status_code=400, headers=_OAUTH_HEADERS)
        confirmation, approve = form
        decision = await asyncio.to_thread(
            self.store.overlay.decide_consent, confirmation, cookie, approve=approve
        )
        if decision is None:
            return Response(status_code=403, headers=_OAUTH_HEADERS)
        login, code = decision
        target = (
            _loopback_url(login, code=code)
            if code is not None
            else _loopback_url(login, error="suspended" if approve else "cancelled")
        )
        return _finish_oauth(target, status_code=303)

    async def desktop_redeem_ep(self, request: Request) -> Response:
        if limited := self.limits.check(request, "auth"):
            return limited
        # Rust가 메인 WebView에만 짧게 설정한 경로 한정 쿠키로 세션을 인계한다.
        # 링크에 담긴 티켓, 프리페치, 하위 리소스 요청은 세션을 만들 수 없다.
        ticket = request.cookies.get(_DESKTOP_TICKET_COOKIE, "")
        scheme = "https" if self.public_mode else self.limits.scheme(request)
        session_token = None
        if (
            self.config.enabled
            and request.method == "GET"
            and not request.scope["query_string"]
            and same_origin(request, scheme)
            and request.headers.get("sec-fetch-mode", "navigate") == "navigate"
            and request.headers.get("sec-fetch-dest", "document") == "document"
            and "purpose" not in request.headers
            and "sec-purpose" not in request.headers
            and re.fullmatch(r"[A-Za-z0-9_-]{43}", ticket)
        ):
            session_token = await asyncio.to_thread(
                self.store.redeem_desktop_ticket, ticket
            )
        resp = RedirectResponse(
            "/" if session_token else _redirect_with_error("/", "invalid_state"),
            status_code=302,
            headers=_OAUTH_HEADERS,
        )
        resp.delete_cookie(
            _DESKTOP_TICKET_COOKIE,
            path=_DESKTOP_REDEEM,
            secure=self._cookie_secure(request),
            httponly=True,
            samesite="lax",
        )
        if session_token:
            self._set_session_cookie(request, resp, session_token)
        return resp

    async def update_profile_ep(self, request: Request) -> JSONResponse:
        scheme = "https" if self.public_mode else self.limits.scheme(request)
        if not same_origin(request, scheme):
            return JSONResponse(
                {"error": "다른 출처에서는 프로필을 수정할 수 없습니다"},
                status_code=403,
            )
        user = await self.resolve_user(request)
        if user is None:
            return JSONResponse(
                {"error": "로그인이 필요합니다", "code": "auth_required"},
                status_code=401,
            )
        try:
            body = await read_json_body(request, limit=4096)
        except JsonBodyError as exc:
            return JSONResponse({"error": str(exc)}, status_code=exc.status_code)
        if not isinstance(body, dict) or "name" not in body:
            return JSONResponse(
                {"error": "닉네임(name) 필드가 필요합니다"}, status_code=400
            )
        try:
            updated = await asyncio.to_thread(
                self.store.update_display_name, user.user_id, body["name"]
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if updated is None:
            return JSONResponse({"error": "사용자를 찾을 수 없습니다"}, status_code=404)
        return JSONResponse(
            {"user": updated.public_dict()},
            headers={"Cache-Control": "no-store", "Vary": "Cookie"},
        )

    async def logout_ep(self, request: Request) -> JSONResponse:
        scheme = "https" if self.public_mode else self.limits.scheme(request)
        if not same_origin(request, scheme):
            return JSONResponse(
                {"error": "다른 출처에서는 로그아웃할 수 없습니다"}, status_code=403
            )
        await self.revoke_request_session(request)
        resp = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
        self.clear_session_cookie(resp)
        return resp

    async def _require_cookie_user(
        self,
        request: Request,
        *,
        check_origin: bool,
        cookie_only_message: str,
        cross_origin_message: str,
        suspended_message: str,
    ) -> UserRecord | JSONResponse:
        """쿠키 세션 전용 인증 및 동일 출처·활성 계정 여부를 검증한다."""
        if self.has_authorization_header(request):
            return JSONResponse(
                {
                    "error": cookie_only_message,
                    "code": "cookie_auth_required",
                },
                status_code=403,
                headers=_NO_STORE_COOKIE,
            )
        if check_origin:
            scheme = "https" if self.public_mode else self.limits.scheme(request)
            if not same_origin(request, scheme):
                return JSONResponse(
                    {
                        "error": cross_origin_message,
                        "code": "cross_origin",
                    },
                    status_code=403,
                    headers=_NO_STORE_COOKIE,
                )
        user = await self.resolve_user(request)
        if user is None:
            return JSONResponse(
                {"error": "로그인이 필요합니다", "code": "auth_required"},
                status_code=401,
                headers=_NO_STORE_COOKIE,
            )
        if user.status != "active":
            return JSONResponse(
                {
                    "error": suspended_message,
                    "code": "account_suspended",
                },
                status_code=403,
                headers=_NO_STORE_COOKIE,
            )
        return user

    async def _require_cookie_user_for_tokens(
        self, request: Request, *, check_origin: bool
    ) -> UserRecord | JSONResponse:
        """API 토큰 관리 라우트 전용 인증: 쿠키 세션만 허용하며 Bearer PAT는 무조건 차단한다."""
        return await self._require_cookie_user(
            request,
            check_origin=check_origin,
            cookie_only_message="API 토큰 관리는 브라우저 로그인 세션에서만 가능합니다",
            cross_origin_message="다른 출처에서는 API 토큰을 관리할 수 없습니다",
            suspended_message="정지된 계정은 API 토큰을 관리할 수 없습니다",
        )

    async def upload_avatar_ep(self, request: Request) -> JSONResponse:
        """사용자 프로필 이미지를 업로드·검증하고 256x256 WebP로 저장한다."""
        if limited := self.limits.check(request, "auth"):
            return limited
        user = await self._require_cookie_user(
            request,
            check_origin=True,
            cookie_only_message="프로필 이미지 변경은 브라우저 로그인 세션에서만 가능합니다",
            cross_origin_message="다른 출처에서는 프로필 이미지를 변경할 수 없습니다",
            suspended_message="정지된 계정은 프로필 이미지를 변경할 수 없습니다",
        )
        if isinstance(user, JSONResponse):
            return user

        content_type = request.headers.get("content-type", "")
        if content_type.partition(";")[0].strip().lower() != "multipart/form-data":
            return JSONResponse(
                {
                    "error": "multipart/form-data 형식으로 이미지를 전송해 주세요",
                    "code": "invalid_content_type",
                },
                status_code=400,
                headers=_NO_STORE_COOKIE,
            )

        form = None
        try:
            form = await MultiPartParser(
                request.headers,
                _avatar_body_chunks(request),
                max_files=1,
                max_fields=4,
                max_part_size=MAX_AVATAR_UPLOAD_BYTES + 16384,
            ).parse()
            upload = form.get("file")
            if not isinstance(upload, UploadFile):
                return JSONResponse(
                    {
                        "error": "이미지 파일(file)이 필요합니다",
                        "code": "missing_avatar_file",
                    },
                    status_code=400,
                    headers=_NO_STORE_COOKIE,
                )
            raw_bytes = await upload.read(MAX_AVATAR_UPLOAD_BYTES + 1)
            webp_bytes = await asyncio.to_thread(normalize_avatar_image, raw_bytes)
        except AvatarImageError as exc:
            return JSONResponse(
                {"error": str(exc), "code": exc.code},
                status_code=exc.status_code,
                headers=_NO_STORE_COOKIE,
            )
        except MultiPartException as exc:
            return JSONResponse(
                {"error": str(exc), "code": "invalid_multipart"},
                status_code=400,
                headers=_NO_STORE_COOKIE,
            )
        finally:
            if form is not None:
                await form.close()

        updated = await asyncio.to_thread(
            self.store.update_avatar, user.user_id, webp_bytes
        )
        if updated is None:
            return JSONResponse(
                {"error": "사용자를 찾을 수 없습니다", "code": "auth_required"},
                status_code=404,
                headers=_NO_STORE_COOKIE,
            )
        return JSONResponse(
            {"user": updated.public_dict()},
            headers=_NO_STORE_COOKIE,
        )

    async def reset_avatar_ep(self, request: Request) -> JSONResponse:
        """커스텀 프로필 이미지를 제거하고 Google 기본 이미지로 되돌린다."""
        if limited := self.limits.check(request, "auth"):
            return limited
        user = await self._require_cookie_user(
            request,
            check_origin=True,
            cookie_only_message="프로필 이미지 복원은 브라우저 로그인 세션에서만 가능합니다",
            cross_origin_message="다른 출처에서는 프로필 이미지를 변경할 수 없습니다",
            suspended_message="정지된 계정은 프로필 이미지를 변경할 수 없습니다",
        )
        if isinstance(user, JSONResponse):
            return user

        updated = await asyncio.to_thread(self.store.reset_avatar, user.user_id)
        if updated is None:
            return JSONResponse(
                {"error": "사용자를 찾을 수 없습니다", "code": "auth_required"},
                status_code=404,
                headers=_NO_STORE_COOKIE,
            )
        return JSONResponse(
            {"user": updated.public_dict()},
            headers=_NO_STORE_COOKIE,
        )

    async def get_avatar_ep(self, request: Request) -> Response:
        """저장된 커스텀 프로필 WebP 이미지를 불변 캐시 헤더와 함께 서빙한다."""
        avatar_file = request.path_params.get("avatar_file", "")
        matched = _AVATAR_FILE_RE.fullmatch(avatar_file)
        if not matched:
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        avatar_id = matched.group(1)
        data = await asyncio.to_thread(self.store.read_avatar_bytes, avatar_id)
        if data is None:
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        etag = f'"{avatar_id}"'
        if _etag_matches(request.headers.get("if-none-match", ""), etag):
            return Response(
                status_code=304,
                headers={"ETag": etag, **_AVATAR_PUBLIC_HEADERS},
            )
        return Response(
            content=data,
            media_type="image/webp",
            headers={"ETag": etag, **_AVATAR_PUBLIC_HEADERS},
        )

    async def list_api_tokens_ep(self, request: Request) -> JSONResponse:
        user = await self._require_cookie_user_for_tokens(request, check_origin=False)
        if isinstance(user, JSONResponse):
            return user
        tokens = await asyncio.to_thread(self.store.list_personal_tokens, user.user_id)
        return JSONResponse(
            {
                "tokens": [t.public_dict() for t in tokens],
                "maxTokens": MAX_ACTIVE_PATS_PER_USER,
            },
            headers=_NO_STORE_COOKIE,
        )

    async def create_api_token_ep(self, request: Request) -> JSONResponse:
        if limited := self.limits.check(request, "auth"):
            return limited
        user = await self._require_cookie_user_for_tokens(request, check_origin=True)
        if isinstance(user, JSONResponse):
            return user
        try:
            body = await read_json_body(request, limit=4096)
        except JsonBodyError as exc:
            return JSONResponse(
                {"error": str(exc.detail), "code": "invalid_input"},
                status_code=exc.status_code,
                headers=_NO_STORE_COOKIE,
            )
        if not isinstance(body, dict):
            return JSONResponse(
                {"error": "요청 본문은 JSON 객체여야 합니다", "code": "invalid_input"},
                status_code=400,
                headers=_NO_STORE_COOKIE,
            )
        if set(body) - {"name", "expiresInDays"}:
            return JSONResponse(
                {"error": "허용되지 않은 필드가 포함되어 있습니다", "code": "invalid_input"},
                status_code=400,
                headers=_NO_STORE_COOKIE,
            )
        try:
            raw_token, record = await asyncio.to_thread(
                self.store.create_personal_token,
                user.user_id,
                name=body.get("name"),
                expires_in_days=body.get("expiresInDays"),
            )
        except ValueError as exc:
            return JSONResponse(
                {"error": str(exc), "code": "invalid_input"},
                status_code=400,
                headers=_NO_STORE_COOKIE,
            )
        except PermissionError:
            return JSONResponse(
                {
                    "error": "정지된 계정은 API 토큰을 발급할 수 없습니다",
                    "code": "account_suspended",
                },
                status_code=403,
                headers=_NO_STORE_COOKIE,
            )
        except PersonalTokenLimitExceeded as exc:
            return JSONResponse(
                {"error": str(exc), "code": "token_limit_reached"},
                status_code=409,
                headers=_NO_STORE_COOKIE,
            )
        except KeyError:
            return JSONResponse(
                {"error": "사용자를 찾을 수 없습니다", "code": "auth_required"},
                status_code=401,
                headers=_NO_STORE_COOKIE,
            )
        return JSONResponse(
            {"token": raw_token, "meta": record.public_dict()},
            status_code=201,
            headers=_NO_STORE_COOKIE,
        )

    async def revoke_api_token_ep(self, request: Request) -> JSONResponse:
        if limited := self.limits.check(request, "auth"):
            return limited
        user = await self._require_cookie_user_for_tokens(request, check_origin=True)
        if isinstance(user, JSONResponse):
            return user
        token_id = request.path_params["token_id"]
        if not _PAT_ID_RE.fullmatch(token_id):
            return JSONResponse(
                {"error": "API 토큰을 찾을 수 없습니다", "code": "token_not_found"},
                status_code=404,
                headers=_NO_STORE_COOKIE,
            )
        revoked = await asyncio.to_thread(
            self.store.revoke_personal_token, user.user_id, token_id
        )
        if not revoked:
            return JSONResponse(
                {"error": "API 토큰을 찾을 수 없습니다", "code": "token_not_found"},
                status_code=404,
                headers=_NO_STORE_COOKIE,
            )
        return JSONResponse(
            {"revoked": True, "tokenId": token_id},
            headers=_NO_STORE_COOKIE,
        )

    def routes(self) -> list[Route]:
        return [
            Route("/api/auth/me", self.me_ep, methods=["GET"]),
            Route("/api/auth/profile", self.update_profile_ep, methods=["PATCH"]),
            Route("/api/auth/avatar", self.upload_avatar_ep, methods=["POST"]),
            Route("/api/auth/avatar", self.reset_avatar_ep, methods=["DELETE"]),
            Route(
                "/api/auth/avatars/{avatar_file}",
                self.get_avatar_ep,
                methods=["GET", "HEAD"],
            ),
            Route("/api/auth/google/start", self.google_start_ep, methods=["GET"]),
            Route(
                "/api/auth/desktop/confirm", self.desktop_confirm_ep, methods=["POST"]
            ),
            Route(_DESKTOP_REDEEM, self.desktop_redeem_ep, methods=["GET"]),
            Route(
                "/api/auth/google/callback", self.google_callback_ep, methods=["GET"]
            ),
            Route("/api/auth/logout", self.logout_ep, methods=["POST"]),
            Route("/api/me/api-tokens", self.list_api_tokens_ep, methods=["GET"]),
            Route("/api/me/api-tokens", self.create_api_token_ep, methods=["POST"]),
            Route(
                "/api/me/api-tokens/{token_id}",
                self.revoke_api_token_ep,
                methods=["DELETE"],
            ),
        ]
