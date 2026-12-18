"""Client attribution, admission and response caching for the web API."""

from __future__ import annotations

import asyncio
from collections import OrderedDict, deque
from collections.abc import Iterator
from contextlib import contextmanager
from ipaddress import (
    IPv4Address,
    IPv4Network,
    IPv6Address,
    IPv6Network,
    ip_address,
    ip_network,
)
from math import ceil
import json
import logging
import re
import sqlite3
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .admin_error_logs import parse_client_error_report


if TYPE_CHECKING:
    from .admin_analytics import AnalyticsStore

_LOG = logging.getLogger(__name__)
_PER_MINUTE = {
    "admin_login": 5,
    "auth": 20,
    "client_error": 10,
    "feedback": 5,
    "guide_like": 20,
    "db_view": 120,
    "craft_event": 120,
    "pageview": 60,
    "engagement": 30,
    "compare": 60,
    "trade_normalize": 60,
    "craft_candidates": 10,
    "economy": 120,
    "pair_start": 10,
    "pair_decision": 30,
    "pair_token": 120,
    "overlay_device": 120,
    "import": 10,
    "new": 10,
    "recommend": 6,
}
_HASHED_ASSET = re.compile(r"/assets/[^/]+-[A-Za-z0-9_-]{8,}\.[\w.]+$")
_MOBILE_AGENT = re.compile(r"mobile|android|iphone|ipad|ipod|iemobile", re.I)
_BROWSER_AGENT = re.compile(r"\b(?:chrome|firefox|edg|edge)/", re.I)
# Windows 데스크톱 네이티브 앱(오버레이 HTTP 클라이언트 및 메인 WebView2 창) 식별용 User-Agent 패턴.
_DESKTOP_AGENT = re.compile(
    r"\bPOB-AGENT-Desktop/([0-9A-Za-z._-]{1,32})(?:\s*\((Overlay|MainWindow)\))?",
    re.I,
)
_DESKTOP_SURFACE_MAP = {
    "overlay": "overlay",
    "mainwindow": "app",
}
_BROWSER_OVERLAY_PATHS = (
    "/api/overlay/pairing/info",
    "/api/overlay/pairing/approve",
    "/api/overlay/auth/start",
)
# 검색 엔진·AI·SEO·SNS 미리보기·헤드리스·모니터링·CLI 크롤러 판별용 정규식.
# 일반 브라우저(Chrome/Safari/Firefox/Whale), 인앱(KAKAOTALK/NAVER(inapp)), CUBOT 기기명 등은 제외한다.
_BOT_AGENT = re.compile(
    r"(?:"
    r"googlebot|adsbot-google|mediapartners-google|apis-google|google-inspectiontool|"
    r"googleother|google-extended|storebot-google|feedfetcher-google|duplexweb-google|"
    r"google-read-aloud|chrome-lighthouse|"
    r"bingbot|bingpreview|msnbot|adidxbot|\byeti\b|daumoa|naverbot|"
    r"yandex(?:bot|images|mobilebot|video|media|news|metrika|renderresources|"
    r"accessibilitybot|sitelinks|direct|favicons|calendar)|"
    r"baiduspider|duckduckbot|applebot|slurp|sogou|seznambot|qwantify|mojeekbot|petalbot|"
    r"gptbot|oai-searchbot|chatgpt-user|claudebot|claude-web|anthropic-ai|"
    r"perplexitybot|perplexity-user|bytespider|ccbot|amazonbot|"
    r"meta-externalagent|meta-externalfetcher|cohere-ai|diffbot|omgili|youbot|"
    r"timpibot|imagesiftbot|friendlycrawler|iaskspider|"
    r"ahrefsbot|semrushbot|dotbot|mj12bot|screaming frog|rogerbot|blexbot|"
    r"dataforseobot|seobilitybot|serpstatbot|siteauditbot|barkrowler|"
    r"archive\.org_bot|ia_archiver|"
    r"discordbot|twitterbot|facebookexternalhit|facebot|slackbot|telegrambot|"
    r"whatsapp|linkedinbot|pinterestbot|kakaotalk-scrap|line-poker|embedly|"
    r"redditbot|skypeuripreview|vkshare|"
    r"headlesschrome|phantomjs|playwright|puppeteer|lighthouse|pagespeed|gtmetrix|"
    r"pingdom|uptimerobot|statuscake|betteruptime|newrelicpinger|site24x7|"
    r"censysinspect|zgrab|python-requests|python-httpx|aiohttp|curl/|wget/|"
    r"go-http-client|scrapy|node-fetch|undici|"
    r"\b(?:curl[_-]cffi|selenium|chromedriver|okhttp|libwww-perl|python-urllib|colly)\b|"
    r"\b(?:axios|java)/"
    r")",
    re.I,
)
_COUNTRY_CODE = re.compile(r"^(?:[A-Z]{2}|T1)$")
_DB_FETCH_PATH = (
    r"/api/db/(?P<game>poe1|poe2)/"
    r"(?:(?P<collection>index|affixes|history|diff)"
    r"|(?P<detail>items|gems|socketables)/[a-z0-9][a-z0-9._-]{0,120})"
)
_DB_FETCH = re.compile(_DB_FETCH_PATH)
_PATH_GAME_RE = re.compile(
    r"^/api/(?:db|games|i18n|economy|item-assets|tree-assets)/(poe1|poe2)(?:/|$)"
)
_PATH_SID_RE = re.compile(r"^/api/sessions/([A-Za-z0-9_-]{4,80})(?:/|$)")
_PROBE_PATHS = frozenset({"/api/models", "/api/pricing", "/api/gql", "/api/graphql"})
_Address = IPv4Address | IPv6Address
_Network = IPv4Network | IPv6Network


def _address(raw: str) -> _Address | None:
    if "%" in raw:
        return None
    try:
        address = ip_address(raw.strip())
    except ValueError:
        return None
    if isinstance(address, IPv6Address) and address.ipv4_mapped:
        return address.ipv4_mapped
    return address


def _proxy_networks(values: tuple[str, ...]) -> tuple[_Network, ...]:
    networks = tuple(ip_network(value.strip()) for value in values)
    if any(net.prefixlen == 0 for net in networks):
        raise ValueError(
            "신뢰 프록시에는 직접 연결할 프록시의 IP 또는 제한된 CIDR을 지정하세요"
        )
    return networks


class _Window:
    """Active peers ordered by last admission, with at most one minute of timestamps."""

    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self.peers: OrderedDict[str, deque[float]] = OrderedDict()
        self.lock = Lock()

    def retry_after(self, peer: str) -> int:
        with self.lock:
            now = monotonic()
            cutoff = now - 60
            while self.peers and next(iter(self.peers.values()))[-1] <= cutoff:
                self.peers.popitem(last=False)
            window = self.peers.setdefault(peer, deque())
            while window and window[0] <= cutoff:
                window.popleft()
            if len(window) >= self.capacity:
                return ceil(window[0] - cutoff)
            window.append(now)
            self.peers.move_to_end(peer)
            return 0


class ItemComparisonBudget:
    """Share one bounded, non-queuing admission pool across item comparison routes."""

    def __init__(self, capacity: int) -> None:
        self._capacity = capacity
        self._active: dict[str, tuple[str, str | None]] = {}
        self._lock = Lock()

    @contextmanager
    def admit(self, sid: str, peer: str, actor: str | None) -> Iterator[bool]:
        # At most one job per build and identified caller, two per network peer.
        # Hold this reservation on the worker thread even if HTTP is cancelled.
        with self._lock:
            accepted = (
                len(self._active) < self._capacity
                and sid not in self._active
                and sum(ip == peer for ip, _ in self._active.values()) < 2
                and (
                    actor is None
                    or all(user != actor for _, user in self._active.values())
                )
            )
            if accepted:
                self._active[sid] = peer, actor
        try:
            yield accepted
        finally:
            if accepted:
                with self._lock:
                    del self._active[sid]


class ClientLimits:
    def __init__(self, *, public_mode: bool, trusted_proxies: tuple[str, ...]) -> None:
        self.proxies = _proxy_networks(trusted_proxies)
        self.public_mode = public_mode
        self.enabled = public_mode or bool(self.proxies)
        self.windows = {key: _Window(count) for key, count in _PER_MINUTE.items()}

    def scheme(self, request: Request) -> str:
        """Use the external scheme only when the configured transport proxy supplies it."""
        transport = _address(request.client.host) if request.client else None
        if transport is not None and any(transport in net for net in self.proxies):
            if request.headers.getlist("x-forwarded-proto") == ["https"]:
                return "https"
        return request.url.scheme

    def peer(self, request: Request) -> str:
        transport = request.client.host if request.client else ""
        if not self.proxies:
            return transport
        peer = _address(transport)
        if peer is None or not any(peer in net for net in self.proxies):
            return transport
        # Right-to-left removes only hops we operate. A trusted proxy must
        # append the address it observed or replace the client headers.
        forwarded = request.headers.getlist("x-forwarded-for")
        if forwarded:
            candidate = peer
            for hop in reversed(",".join(forwarded).split(",")):
                if not any(candidate in net for net in self.proxies):
                    break
                address = _address(hop)
                if address is None:
                    return transport
                candidate = address
            return str(candidate)
        cloudflare = request.headers.getlist("cf-connecting-ip")
        if len(cloudflare) == 1 and (address := _address(cloudflare[0])) is not None:
            return str(address)
        return transport

    def country(self, request: Request) -> str | None:
        """신뢰 프록시(Cloudflare) 경유 요청에서만 CF-IPCountry 국가 코드를 추출한다."""
        if not self.proxies or not request.client:
            return None
        transport = _address(request.client.host)
        if transport is None or not any(transport in net for net in self.proxies):
            return None
        values = request.headers.getlist("cf-ipcountry")
        if len(values) != 1:
            return None
        code = values[0].strip().upper()
        if not code or code == "XX" or not _COUNTRY_CODE.fullmatch(code):
            return None
        return code

    def check(self, request: Request, action: str) -> JSONResponse | None:
        if (
            action
            not in (
                "admin_login",
                "client_error",
                "feedback",
                "db_view",
                "craft_event",
                "pageview",
                "engagement",
                "compare",
                "trade_normalize",
                "craft_candidates",
                "economy",
                "pair_start",
                "pair_decision",
                "pair_token",
                "overlay_device",
            )
            and not self.enabled
        ):
            return None
        seconds = self.windows[action].retry_after(self.peer(request))
        if not seconds:
            return None
        return JSONResponse(
            {
                "code": f"{action}_rate_limited",
                "error": "잠시 후 다시 시도해 주세요",
                "retryAfter": seconds,
            },
            status_code=429,
            headers={"Retry-After": str(seconds), "Cache-Control": "no-store"},
        )


def same_origin(request: Request, scheme: str) -> bool:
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


def is_mobile_request(request: Request) -> bool:
    return bool(_MOBILE_AGENT.search(request.headers.get("user-agent", "")))


def parse_desktop_client(
    user_agent: str | None, *, path: str | None = None
) -> tuple[bool, str | None, str | None]:
    """User-Agent(및 네이티브 전용 경로 폴백)로 데스크톱 앱 여부·표면('overlay'|'app')·버전을 판별한다."""
    ua = user_agent if isinstance(user_agent, str) else ""
    match = _DESKTOP_AGENT.search(ua)
    if match is not None:
        version = match.group(1)
        surface_token = (match.group(2) or "").lower()
        surface = _DESKTOP_SURFACE_MAP.get(surface_token, "overlay")
        return True, surface, version
    if isinstance(path, str):
        if path.startswith("/api/overlay/") and not path.startswith(
            _BROWSER_OVERLAY_PATHS
        ):
            return True, "overlay", None
        if path == "/api/auth/desktop/exchange":
            return True, "app", None
    return False, None, None


def resolve_desktop_client(request: Request) -> tuple[bool, str | None, str | None]:
    """요청 헤더와 경로로 데스크톱 앱 여부·표면·버전을 추출한다."""
    ua = request.headers.get("user-agent", "")
    # Origin/Sec-Fetch가 붙은 일반 브라우저 요청에는 경로 기반 폴백을 적용하지 않는다.
    has_browser_markers = "origin" in request.headers or any(
        k.startswith("sec-fetch-") for k in request.headers
    )
    return parse_desktop_client(
        ua, path=None if has_browser_markers else request.url.path
    )


def resolve_client_kind(request: Request) -> tuple[str, str | None]:
    """요청 클라이언트를 'desktop_overlay' | 'desktop_app' | 'mobile' | 'web'과 앱 버전으로 분류한다."""
    is_desktop, surface, version = resolve_desktop_client(request)
    if is_desktop:
        return ("desktop_app" if surface == "app" else "desktop_overlay"), version
    if is_mobile_request(request):
        return "mobile", None
    return "web", None


def is_bot_user_agent(user_agent: str | None) -> bool:
    """알려진 검색·AI·SEO·SNS 미리보기·스크래퍼 크롤러 User-Agent 여부를 반환한다."""
    if not isinstance(user_agent, str) or not user_agent.strip():
        return False
    # 자사 Windows 데스크톱 앱은 봇으로 오탐지하지 않는다.
    if _DESKTOP_AGENT.search(user_agent):
        return False
    return bool(_BOT_AGENT.search(user_agent))


def is_bot_request(request: Request) -> bool:
    """요청 헤더의 User-Agent가 크롤러/봇 패턴에 해당하는지 판별한다."""
    return is_bot_user_agent(request.headers.get("user-agent", ""))


def _suspicious_html_navigation(request: Request) -> bool:
    """Only desktop browser navigations are expected to carry these HTML headers."""
    headers = request.headers
    if not _BROWSER_AGENT.search(headers.get("user-agent", "")):
        return False
    return (
        not headers.get("accept-language", "").strip()
        or not any(
            media.partition(";")[0].strip().lower() == "text/html"
            for value in headers.getlist("accept")
            for media in value.split(",")
        )
        or headers.getlist("sec-fetch-dest") not in ([], ["document"])
    )


class JsonBodyError(HTTPException):
    """A malformed or oversized JSON HTTP request."""


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


async def read_json_body(
    request: Request,
    *,
    limit: int = 1024 * 1024,
    allow_empty: bool = False,
    reject_duplicate_keys: bool = False,
) -> Any:
    message = f"JSON 요청 본문은 최대 {limit:,}바이트까지 보낼 수 있습니다"
    length = request.headers.get("content-length")
    if length is not None:
        if not length.isascii() or not length.isdecimal():
            raise JsonBodyError(400, "요청 본문 길이가 올바르지 않습니다")
        digits = length.lstrip("0") or "0"
        if len(digits) > len(str(limit)) or int(digits) > limit:
            raise JsonBodyError(413, message)
    content = bytearray()
    try:
        async for chunk in request.stream():
            if len(content) + len(chunk) > limit:
                raise JsonBodyError(413, message)
            content.extend(chunk)
        if allow_empty and not content:
            return {}
        return json.loads(
            content.decode("utf-8"),
            object_pairs_hook=_unique_json_object if reject_duplicate_keys else None,
        )
    except (ValueError, RecursionError, ClientDisconnect):
        raise JsonBodyError(400, "올바른 UTF-8 JSON 본문이 필요합니다") from None


def get_error_trace_id(request: Request) -> str:
    """Share a server-generated error identifier with the outer 500 handler."""
    trace_id: str | None = getattr(request.state, "trace_id", None)
    if not trace_id:
        trace_id = uuid4().hex
        request.state.trace_id = trace_id
    return trace_id


def _protect_ui_response(path: str, status: int, headers: MutableHeaders) -> bool:
    """정적 파일 오인 실행을 막고, 캐시하면 안 되는 응답은 공개 캐시 정책에서도 제외한다."""
    asset = path.startswith("/assets/")
    if asset:
        headers["X-Content-Type-Options"] = "nosniff"
    media_type = headers.get("content-type", "").partition(";")[0].strip().lower()
    if (
        status == 404
        or media_type == "text/html"
        # 조건부 요청의 304에는 Content-Type이 생략될 수 있다.
        or (asset and path.lower().endswith((".html", ".htm")))
    ):
        headers["Cache-Control"] = "no-store"
        return True
    return False


class UsageMetrics:
    """Observe completed requests without retaining headers, URLs or build identifiers."""

    def __init__(self, app: ASGIApp, store: AnalyticsStore, limits: ClientLimits):
        self.app, self.store, self.limits = app, store, limits

    async def _client_error(self, request: Request) -> Response:
        if request.method != "POST":
            return Response(status_code=405, headers={"Allow": "POST"})
        scheme = "https" if self.limits.public_mode else self.limits.scheme(request)
        # sendBeacon은 사용자 정의 헤더를 붙일 수 없으므로 출처와 JSON 유형을 필수로 검증한다.
        if (
            len(request.headers.getlist("origin")) != 1
            or not same_origin(request, scheme)
            or request.headers.getlist("sec-fetch-site") not in ([], ["same-origin"])
        ):
            return Response(status_code=403)
        if limited := self.limits.check(request, "client_error"):
            return limited
        types = request.headers.getlist("content-type")
        if (
            len(types) != 1
            or types[0].partition(";")[0].strip().lower() != "application/json"
        ):
            return Response(status_code=415)
        try:
            # 선택 키(reason·component)를 포함한 최대 정상 보고는 약 200바이트다.
            body = await read_json_body(request, limit=512, reject_duplicate_keys=True)
        except JsonBodyError as exc:
            return Response(status_code=exc.status_code)
        report = parse_client_error_report(body)
        if report is None:
            return Response(status_code=400)

        client_kind, app_version = resolve_client_kind(request)
        summary = (
            "화면 리소스 로드 실패"
            if report["kind"] == "chunk_load_error"
            else "화면 렌더링 오류"
        )
        # 허용 목록을 통과한 분류값만 남긴다. 선택 키(reason·component·method·build)는 보낸 경우에만 기록한다.
        detail = {
            key: report[key]
            for key in ("boundary", "name", "reason", "component", "method", "build")
            if key in report
        }
        try:
            await asyncio.to_thread(
                self.store.record_error_log,
                level="error",
                category="client_error",
                code=report["kind"],
                path=report["path"],
                feature="ui",
                country=self.limits.country(request),
                client_kind=client_kind,
                app_version=app_version,
                message=f"{summary} ({', '.join(detail.values())})",
                detail=detail,
            )
        except (sqlite3.Error, OSError, ValueError):
            _LOG.exception("Could not persist browser error report")
            return Response(status_code=503)
        return Response(status_code=204)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # 수집 요청의 거절·한도 초과를 API 오류로 다시 기록하지 않는다.
        if (
            scope["path"].removeprefix(scope.get("root_path", ""))
            == "/api/client-errors"
        ):
            response = await self._client_error(Request(scope, receive))
            response.headers["Cache-Control"] = "no-store"
            await response(scope, receive, send)
            return
        request = Request(scope)
        status = None
        unhandled_exc: Exception | None = None

        async def observe(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                if not self.limits.public_mode:
                    _protect_ui_response(
                        scope["path"], status, MutableHeaders(scope=message)
                    )
            await send(message)

        try:
            await self.app(scope, receive, observe)
        except Exception as exc:
            unhandled_exc = exc
            if status is None:
                status = 500
            raise
        else:
            if status in (200, 304) and scope["method"] == "GET":
                match = _DB_FETCH.fullmatch(scope["path"])
                if match is not None:
                    try:
                        if is_bot_request(request):
                            await asyncio.to_thread(
                                self.store.record_bot_hit, kind="db_fetch"
                            )
                        else:
                            await asyncio.to_thread(
                                self.store.record_db_fetch,
                                peer=self.limits.peer(request),
                                game=match["game"],
                                resource=match["collection"] or match["detail"],
                                status=status,
                            )
                    except Exception:
                        # 집계 실패가 이미 전송된 DB 응답에 영향을 주지 않게 한다.
                        _LOG.exception("Could not persist DB fetch metrics")
        finally:
            if status is not None and not getattr(
                request.state, "skip_usage_metrics", False
            ):
                success = 200 <= status < 300
                feature, game = getattr(request.state, "usage_event", (None, None))
                pageview = success and getattr(request.state, "pageview", False)
                html_candidate = success and getattr(
                    request.state, "html_pageview_candidate", False
                )
                edited = (
                    success
                    and scope["method"] in {"PUT", "PATCH", "POST", "DELETE"}
                    and scope["path"].startswith("/api/sessions/")
                )
                bot = is_bot_request(request)
                is_desktop, desktop_surface, desktop_version = resolve_desktop_client(
                    request
                )
                # 같은 설치 파일을 받는 앱 자동 업데이트와 전송 중단은 웹 다운로드에서 제외한다.
                if feature == "desktop_download" and (
                    is_desktop or status != 200 or unhandled_exc is not None
                ):
                    feature = None
                mobile = False if is_desktop else is_mobile_request(request)
                if (
                    html_candidate
                    and self.limits.public_mode
                    and not (is_desktop or mobile)
                ):
                    bot = bot or _suspicious_html_navigation(request)
                # 429·5xx는 크롤러 요청이라도 서버 장애·제한 지표로 유지하고,
                # 정상 트래픽은 크롤러를 인간 통계(UV/PV/국가/모바일)에서 분리해 bot_hits에만 남긴다.
                if (
                    status == 429
                    or status >= 500
                    or (not bot and (pageview or (success and feature) or edited))
                ):
                    try:
                        await asyncio.to_thread(
                            self.store.record,
                            peer=self.limits.peer(request),
                            mobile=mobile,
                            pageview=pageview,
                            feature=feature if success else None,
                            game=game if success else None,
                            status=status,
                            country=self.limits.country(request) if success else None,
                            hover_busy=getattr(
                                request.state, "analytics_hover_busy", False
                            ),
                            # server.py의 번역 엔드포인트가 대기열 초과 503에 이 표시를 남긴다.
                            translate_busy=getattr(
                                request.state, "analytics_translate_busy", False
                            ),
                            desktop=is_desktop,
                            desktop_surface=desktop_surface,
                            desktop_version=desktop_version,
                        )
                    except (sqlite3.Error, OSError, ValueError):
                        # Telemetry failure must not change an already committed build operation.
                        _LOG.exception("Could not persist web usage metrics")
                elif bot and (pageview or html_candidate):
                    try:
                        await asyncio.to_thread(
                            self.store.record_bot_hit, kind="pageview"
                        )
                    except (sqlite3.Error, OSError):
                        _LOG.exception("Could not persist bot pageview metrics")

            # 실시간 에러 로그 기록 (본 응답·집계에 영향을 주지 않게 완전히 격리)
            if (
                status is not None
                and (status >= 400 or unhandled_exc is not None)
                and not getattr(request.state, "skip_error_log", False)
            ):
                path_str = str(scope.get("path", "") or "")
                is_api_path = path_str.startswith("/api/")
                excluded = (
                    (status < 500 and unhandled_exc is None and not is_api_path)
                    # 호버 취소 등 클라이언트가 응답 전 연결을 끊어 의도적으로 반환한 499는 에러 로그에서 제외한다.
                    or (status == 499 and unhandled_exc is None)
                    or (path_str.startswith("/api/admin/") and status in (401, 403))
                    or (path_str == "/api/auth/me" and status == 401)
                )
                if not excluded:
                    err_meta = getattr(request.state, "error_log", None)
                    meta = err_meta if isinstance(err_meta, dict) else {}
                    hover_busy = bool(
                        getattr(request.state, "analytics_hover_busy", False)
                    )
                    translate_busy = bool(
                        getattr(request.state, "analytics_translate_busy", False)
                    )
                    status_eff = 500 if status is None else int(status)
                    detail = meta.get("detail")
                    if unhandled_exc is not None:
                        level = "error"
                        category = "server_error"
                        code = meta.get("code") or type(unhandled_exc).__name__
                        message = "서버에서 요청을 처리하지 못했습니다"
                        detail = {"traceId": get_error_trace_id(request)}
                    elif status_eff == 429:
                        level = meta.get("level") or "warn"
                        category = meta.get("category") or "capacity_busy"
                        code = meta.get("code") or "rate_limited"
                        message = meta.get("message") or "요청 한도 초과 (429)"
                    elif status_eff == 503 and (
                        hover_busy
                        or translate_busy
                        or meta.get("category") == "capacity_busy"
                    ):
                        level = meta.get("level") or "warn"
                        category = "capacity_busy"
                        code = meta.get("code") or (
                            "hover_busy" if hover_busy else "translate_busy"
                        )
                        message = meta.get("message") or "일시적 계산/번역 혼잡 (503)"
                    elif status_eff >= 500:
                        level = meta.get("level") or "error"
                        category = meta.get("category") or "server_error"
                        code = meta.get("code") or f"http_{status_eff}"
                        message = meta.get("message") or f"HTTP {status_eff} 서버 오류"
                    elif (
                        status_eff == 404
                        and path_str in _PROBE_PATHS
                        and (
                            scope.get("endpoint") is None
                            or getattr(request.state, "unknown_api_route", False)
                        )
                    ):
                        level = "warn"
                        category = "bot_probe"
                        code = "bot_probe"
                        message = "등록되지 않은 API 경로 탐색 (404)"
                    else:
                        level = meta.get("level") or "warn"
                        category = meta.get("category") or "client_error"
                        code = meta.get("code") or f"http_{status_eff}"
                        message = meta.get("message") or f"HTTP {status_eff} 요청 오류"

                    usage_feature, usage_game = getattr(
                        request.state, "usage_event", (None, None)
                    )
                    inferred_game = None
                    if game_match := _PATH_GAME_RE.match(path_str):
                        inferred_game = game_match.group(1)
                    inferred_sid = None
                    if sid_match := _PATH_SID_RE.match(path_str):
                        cand_sid = sid_match.group(1)
                        if cand_sid not in ("import", "new"):
                            inferred_sid = cand_sid
                    client_kind, app_version = resolve_client_kind(request)
                    err_mobile = client_kind == "mobile"
                    try:
                        await asyncio.to_thread(
                            self.store.record_error_log,
                            level=level,
                            category=category,
                            code=code,
                            status_code=status_eff,
                            method=scope.get("method"),
                            path=path_str,
                            game=meta.get("game") or usage_game or inferred_game,
                            feature=meta.get("feature") or usage_feature,
                            country=self.limits.country(request),
                            mobile=err_mobile,
                            client_kind=client_kind,
                            app_version=app_version,
                            session_id=meta.get("session_id") or inferred_sid,
                            message=message,
                            detail=detail if isinstance(detail, dict) else None,
                            item_clipboard=meta.get("item_clipboard")
                            if unhandled_exc is None
                            else None,
                        )
                    except (sqlite3.Error, OSError, ValueError):
                        _LOG.exception("Could not persist web error log")


# 번역 사전은 패치 배포 후 구버전 임시번역 체류를 줄이기 위해 stale-while-revalidate를 10분으로 제한한다.
_PUBLIC_I18N_API = re.compile(
    r"/api/(?:i18n/(?:poe1|poe2)/(?:ko|ja)"
    r"|games/(?:poe1|poe2)/(?:config-i18n|keywords))"
)
# ETag 지문이 있는 공개 카탈로그·트리 레이아웃·DB·제작 규칙만 공유 캐시한다.
_PUBLIC_CACHEABLE_API = re.compile(
    r"/api/games/(?:poe1|poe2)/(?:catalogue|tree-layout)"
    r"|/api/craft/(?:poe1|poe2)/rules"
    rf"|{_DB_FETCH_PATH}"
)
# 공개 가이드도 내릴 수 있으므로 공유 캐시와 재검증 없는 재사용은 허용하지 않는다.
_GUIDE_LAYOUT_API = re.compile(r"/api/guides/[^/]+/tree-layout/[^/]+")
_USER_AVATAR_API = re.compile(r"/api/auth/avatars/[a-f0-9]{32}\.webp")
GUIDE_LAYOUT_CACHE_CONTROL = "private, no-cache"
ITEM_ICON_LOOKUP_CACHE_CONTROL = "public, max-age=3600"
ECONOMY_LEAGUES_CACHE_CONTROL = "public, max-age=300"
WAR_CACHE_CONTROL = "public, max-age=15, stale-while-revalidate=30"
DESKTOP_LATEST_CACHE_CONTROL = "public, max-age=60, must-revalidate"
DESKTOP_BINARY_CACHE_CONTROL = "public, max-age=86400, immutable"


class PublicCacheHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_response(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                policy = "no-store"
                path = scope["path"]
                if _protect_ui_response(path, message["status"], headers):
                    await send(message)
                    return
                if scope["method"] in ("GET", "HEAD") and message["status"] in (
                    200,
                    206,
                    304,
                ):
                    if _HASHED_ASSET.fullmatch(path):
                        policy = "public, max-age=31536000, immutable"
                    elif _USER_AVATAR_API.fullmatch(path):
                        policy = "public, max-age=31536000, immutable"
                        headers["X-Content-Type-Options"] = "nosniff"
                    elif path.startswith("/api/tree-assets/") and path.endswith(
                        "/manifest"
                    ):
                        # 트리 매니페스트 스키마 변경이 CDN 24시간 캐시에 묶이지 않도록 5분으로 제한한다.
                        policy = "public, max-age=300, stale-while-revalidate=86400"
                    elif path == "/desktop/latest.json":
                        policy = DESKTOP_LATEST_CACHE_CONTROL
                    elif path.startswith("/desktop/releases/"):
                        policy = DESKTOP_BINARY_CACHE_CONTROL
                    elif (
                        path == "/og-card.png"
                        or path.startswith("/showcase/")
                        or path.startswith("/craft/poe2/icons/")
                        or path.startswith("/api/tree-assets/")
                    ):
                        policy = "public, max-age=86400"
                    elif path in (
                        "/api/economy/poe1/leagues",
                        "/api/economy/poe2/leagues",
                    ):
                        policy = ECONOMY_LEAGUES_CACHE_CONTROL
                    elif (
                        path in ("/api/war/state", "/api/war/history")
                        and message["status"] in (200, 304)
                        and headers.get("etag")
                        and "set-cookie" not in headers
                    ):
                        policy = WAR_CACHE_CONTROL
                    elif path.startswith("/api/item-assets/"):
                        policy = (
                            ITEM_ICON_LOOKUP_CACHE_CONTROL
                            if path.endswith("/resolve")
                            else "public, max-age=604800"
                        )
                    elif (
                        _GUIDE_LAYOUT_API.fullmatch(path)
                        and headers.get("etag")
                        and headers.get("cache-control") == GUIDE_LAYOUT_CACHE_CONTROL
                    ):
                        policy = GUIDE_LAYOUT_CACHE_CONTROL
                    elif _PUBLIC_I18N_API.fullmatch(path) and headers.get("etag"):
                        policy = "public, max-age=300, stale-while-revalidate=600"
                    elif _PUBLIC_CACHEABLE_API.fullmatch(path) and headers.get("etag"):
                        policy = "public, max-age=300, stale-while-revalidate=86400"
                headers["Cache-Control"] = policy
            await send(message)

        await self.app(scope, receive, send_response)
