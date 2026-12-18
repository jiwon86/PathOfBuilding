"""Starlette 기반 웹 PoB와 빌드 추천 REST/SSE 서버."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from html import escape
import json
import logging
import math
import mimetypes
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
from typing import (
    Any,
    AsyncGenerator,
    AsyncIterator,
    Callable,
    Literal,
    TypeVar,
    overload,
)
from urllib.parse import quote
import xml.etree.ElementTree as ET

from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    Response,
    StreamingResponse,
)
from starlette.routing import Match, Mount, Route, get_route_path
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from pob_ai.diagnose import diagnose
from pob_ai.engine import (
    MAX_BUILD_INPUT_BYTES,
    Engine,
    EngineCommandError,
    EngineError,
    EngineStartupError,
    default_poe2_repo_root,
    default_repo_root,
    encode_build,
    worker_limit,
    worker_status,
)
from pob_ai.games import GameId, GameSelection
from pob_ai.improve import RECOMMEND_DIRECTIONS
from pob_ai.ladder.economy import PriceTable
from pob_ai.ladder.errors import LadderError

from .combat_presets import combat_preset
from .admin_analytics import AnalyticsStore
from .admin_api import AdminApi
from .admin_craft_usage import CRAFT_COUNT_MAX, CRAFT_EVENTS, CRAFT_GAMES
from .admin_db_usage import DB_EVENTS, DB_GAMES, DB_SECTIONS
from .admin_engagement import parse_engagement
from .admin_error_logs import (
    EmptyWeaponSwapTracker,
    attach_item_clipboard,
    detect_import_anomalies,
    main_hand_slot_for_weapon_set,
    resolve_calculation_weapon_set,
)
from .build_import_checks import ensure_item_lines_intact
from .admin_update_watch import RemoteUpdateMonitor
from .auth_api import GoogleAuthController, GoogleExchangeFn, GoogleOAuthConfig
from .auth_store import AuthStore, UserRecord
from .config_i18n import config_translations
from .config_korean_tooltip_templates import korean_config_tooltip
from .craft_api import CraftImportError, CraftRulesStore, CraftRulesUnavailable
from .db_seo import DbSeoService
from .db_store import DbCategory, DbStore, DbUnavailableError, InvalidDbIdError
from .desktop_releases import (
    DesktopReleaseStore,
    default_desktop_releases_dir,
    desktop_release_routes,
)
from .economy_service import EconomyService
from .feedback_api import feedback_route
from .feedback import FeedbackStore
from .guides_api import GuestOwnerCookies, GuidesController
from .guides_store import GuidesStore
from .http_policy import (
    ECONOMY_LEAGUES_CACHE_CONTROL,
    ITEM_ICON_LOOKUP_CACHE_CONTROL,
    ClientLimits,
    ItemComparisonBudget,
    JsonBodyError,
    PublicCacheHeaders,
    UsageMetrics,
    get_error_trace_id,
    is_bot_request,
    is_mobile_request,
    read_json_body,
    resolve_desktop_client,
    same_origin,
)
from .i18n_bundle import (
    CDNLocale,
    I18nBundle,
    I18nBundleError,
    StaleDictionaryError,
    canonical_item_name,
    default_locale_dictionary,
    is_cdn_locale,
)
from .item_assets import (
    InvalidItemAssetPath,
    ItemAssetNotFound,
    ItemAssets,
    ItemAssetUnavailable,
)
from .item_clipboard_normalizer import (
    NORMALIZER_RELEASE,
    ItemClipboardNormalizer,
    verify_clipboard_runes,
)
from .jobs import (
    DEFAULT_RECOMMEND_MAX_CONCURRENT,
    DEFAULT_RECOMMEND_MAX_QUEUED,
    RecommendJobManager,
    RecommendQueueClosed,
    RecommendQueueFull,
)
from .keywords import KeywordCatalog, KeywordsUnavailableError
from .legal_pages import legal_routes
from .localization import LocalizationCatalog, LocalizationUnavailableError
from .localization_mt import (
    TranslationBusyError,
    TranslationError,
    TranslationInputError,
    translate_texts,
)
from .patch_impact import build_patch_impact
from .overlay_api import OverlayApi, OverlayGrant, overlay_error
from .overlay_store import OverlayError
from .pobbin import (
    WebInputError,
    WebInputTooLarge,
    decode_pob_input,
    external_build_provider,
    fetch_pobbin_code,
    is_poe2_build_planner_json,
    parse_poe2_build_planner_json,
)
from .sessions import (
    DEFAULT_SESSION_IDLE_TTL,
    WebSession,
    WebSessionManager,
    _clean_json,
    has_poe2_checkout,
)
from .session_history import HistoryConflict, HistoryDirection
from .session_store import (
    DEFAULT_SESSION_DIR,
    DEFAULT_SESSION_STORE_LIMIT,
    DEFAULT_USER_BUILD_LIMIT,
    SessionConflict,
    SessionStore,
    UserBuildLimitExceeded,
)
from .sin_advisor import advise, read_question
from .sin_character_catalog import CharacterLexicon
from .sin_intents import command_catalogue
from .tree_delta import node_delta
from .war_api import war_routes
from .war_service import WarFetcher, WarService
from .war_store import WarStore

DEFAULT_UI_DIST = Path(__file__).resolve().parent / "ui" / "dist"
_LOG = logging.getLogger(__name__)
# 최소 리눅스 컨테이너에 /etc/mime.types가 없어도 .webp 정적 에셋이 올바른 Content-Type으로 서빙되도록 등록한다.
mimetypes.add_type("image/webp", ".webp")
_MAX_TRANSLATION_BODY_BYTES = 24 * 1024
_MAX_ADVISOR_BODY_BYTES = 16 * 1024
_MAX_COMPARE_BODY_BYTES = 64 * 1024
_MAX_IMPORT_BODY_BYTES = 20 * 1024 * 1024
_SHARE_TAGS = re.compile(
    r"""<title\b[^>]*>.*?</title\s*>"""
    r"""|<meta\b[^>]*\b(?:name|property)\s*=\s*["'](?:og:(?:title|description|url)|twitter:(?:title|description)|description)["'][^>]*>"""
    r"""|<link\b[^>]*\brel\s*=\s*["']canonical["'][^>]*>""",
    re.IGNORECASE | re.DOTALL,
)
_OWNER_COOKIE = "pob_session_owner"
_OWNER_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
_OWNER_COOKIE_MAX_AGE = 365 * 24 * 3600
_ResponseT = TypeVar("_ResponseT", bound=Response)


def _request_owner_token(request: Request) -> str | None:
    """요청 쿠키에서 형식이 유효한 세션 소유자 토큰을 읽는다."""
    raw = request.cookies.get(_OWNER_COOKIE)
    if isinstance(raw, str) and _OWNER_TOKEN_RE.fullmatch(raw):
        return raw
    return None


def _hash_owner_token(token: str | None) -> str | None:
    """세션 소유자 토큰을 SQLite 저장용 단방향 SHA-256 해시로 변환한다."""
    if not token:
        return None
    return sha256(token.encode("ascii")).hexdigest()


def _ensure_owner_cookie(request: Request) -> tuple[str, str]:
    """기존 소유자 토큰을 재사용하거나 새 토큰·해시 쌍을 발급한다."""
    existing = _request_owner_token(request)
    token = existing if existing is not None else secrets.token_urlsafe(32)
    return token, sha256(token.encode("ascii")).hexdigest()


def _read_only_response() -> JSONResponse:
    """타인이 공유한 원본 세션을 직접 수정·삭제하려 할 때 403 응답을 반환한다."""
    return JSONResponse(
        {
            "error": "공유된 원본 빌드는 직접 수정할 수 없습니다. 복사본으로 복제해 편집하세요.",
            "code": "session_read_only",
        },
        status_code=403,
        headers={"Cache-Control": "no-store"},
    )


def _accepts_gzip(request: Request) -> bool:
    return "gzip" in request.headers.get("accept-encoding", "").lower()


def _etag_matches(request: Request, etag: str) -> bool:
    raw = request.headers.get("if-none-match")
    if not raw:
        return False
    quoted = f'"{etag}"'
    for candidate in raw.split(","):
        token = candidate.strip()
        if token == "*" or token == quoted or token == f"W/{quoted}":
            return True
    return False


def _encoded_json_response(
    request: Request,
    *,
    raw: bytes,
    gzipped: bytes | None = None,
    etag: str | None = None,
    cache_control: str = "no-store",
) -> Response:
    """사전 직렬화·압축된 JSON 바이트를 ETag(304)·gzip 협상으로 즉시 반환한다."""
    headers: dict[str, str] = {"Cache-Control": cache_control}
    if etag is not None:
        headers["ETag"] = f'"{etag}"'
    if gzipped is not None:
        headers["Vary"] = "Accept-Encoding"
    if etag is not None and _etag_matches(request, etag):
        return Response(status_code=304, headers=headers)
    if gzipped is not None and _accepts_gzip(request):
        headers["Content-Encoding"] = "gzip"
        return Response(gzipped, media_type="application/json", headers=headers)
    return Response(raw, media_type="application/json", headers=headers)


class _SafeGZipMiddleware:
    """SSE 스트림(/stream) 버퍼링을 피하면서 일반 API/정적 응답에만 GZip 압축을 적용한다."""

    def __init__(
        self, app: Any, *, minimum_size: int = 1024, compresslevel: int = 5
    ) -> None:
        self._raw_app = app
        self._gzip_app = GZipMiddleware(
            app, minimum_size=minimum_size, compresslevel=compresslevel
        )

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") == "http" and str(scope.get("path", "")).endswith(
            "/stream"
        ):
            await self._raw_app(scope, receive, send)
            return
        await self._gzip_app(scope, receive, send)


def _share_value(value: float) -> str:
    for unit, scale in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(value) >= scale:
            return f"{value / scale:.1f}{unit}"
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _share_page(
    index: Path, sessions: WebSessionManager, sid: str
) -> HTMLResponse | None:
    """Personalize the trusted SPA head using only the saved public build summary."""
    try:
        row = sessions.share_metadata(sid)
        if row is None:
            return None
        summary = row["summary"]
        game = {"poe1": "PoE 1", "poe2": "PoE 2"}[row["game"]]
        ascendancy = summary.get("ascendClassName")
        character = (
            ascendancy if ascendancy and ascendancy != "None" else summary["className"]
        )
        name = " ".join(row["name"].split())[:120]
        label = f"[{game}] Lv.{summary['level']} {character}"
        if name:
            label += f" · {name}"
        title = escape(f"{label} — PoB Agent")

        # Sessions saved before share cards have character metadata only.
        stats = summary.get("shareStats", {})
        parts = []
        for key, caption in (
            ("CombinedDPS", "Combined DPS"),
            ("TotalEHP", "Total EHP"),
            ("Life", "Life"),
            ("EnergyShield", "ES"),
        ):
            if key in stats:
                value = stats[key]
                display = (
                    f"{value:,.0f}"
                    if key in ("Life", "EnergyShield")
                    else _share_value(value)
                )
                parts.append(f"{caption} {display}")
        description = escape(
            " · ".join(parts or [label]) + " (웹/모바일 설치 없는 한글 PoB)"
        )
        url = "https://pobagent.com/b/" + quote(sid, safe="")
        tags = (
            f"<title>{title}</title>\n"
            f'<meta name="description" content="{description}" />\n'
            f'<meta property="og:title" content="{title}" />\n'
            f'<meta property="og:description" content="{description}" />\n'
            f'<meta property="og:url" content="{url}" />\n'
            f'<meta name="twitter:title" content="{title}" />\n'
            f'<meta name="twitter:description" content="{description}" />\n'
            f'<link rel="canonical" href="{url}" />\n'
        )
        head, end, body = index.read_text(encoding="utf-8").partition("</head>")
        return HTMLResponse(
            _SHARE_TAGS.sub("", head) + tags + end + body,
            headers={"Cache-Control": "no-store"},
        )
    except (
        sqlite3.Error,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as exc:
        _LOG.warning("Share card unavailable (%s)", type(exc).__name__)
        return None


class _ImportBodyTooLarge(MultiPartException):
    """Abort multipart parsing cleanly so any open upload files are closed."""


async def _import_body_chunks(request: Request) -> AsyncGenerator[bytes, None]:
    remaining = _MAX_IMPORT_BODY_BYTES
    too_large = f"가져오기 요청 본문이 최대 크기({remaining:,}바이트)를 초과했습니다"
    if header := request.headers.get("content-length"):
        try:
            length = int(header)
            if length < 0:
                raise ValueError
        except ValueError as exc:
            raise MultiPartException(
                "올바르지 않은 가져오기 요청 본문 길이입니다"
            ) from exc
        if length > remaining:
            raise _ImportBodyTooLarge(too_large)
    try:
        async for chunk in request.stream():
            remaining -= len(chunk)
            if remaining < 0:
                raise _ImportBodyTooLarge(too_large)
            yield chunk
    except ClientDisconnect as exc:
        raise MultiPartException("가져오기 요청 본문이 도중에 끊겼습니다") from exc


async def _edit_body(request: Request) -> dict[str, Any]:
    body = await read_json_body(request)
    if not isinstance(body, dict):
        raise WebInputError("빌드 편집 요청 본문은 JSON 객체여야 합니다")
    return body


@dataclass(frozen=True)
class _ItemComparison:
    raw: str
    slots: list[str] | None
    expected_revision: int | None = None
    max_slots: int = 2
    no_input_cache: bool = True


def _validate_item_text(raw: str) -> None:
    if "\x00" in raw:
        raise WebInputError("게임에서 복사한 아이템 텍스트가 필요합니다")
    try:
        raw.encode("utf-8")
    except UnicodeEncodeError:
        raise WebInputError("아이템 텍스트는 UTF-8로 표현할 수 있어야 합니다") from None


def _comparison_request(body: Any, *, multiple: bool) -> _ItemComparison:
    if not isinstance(body, dict):
        raise WebInputError("아이템 비교 요청은 JSON 객체여야 합니다")
    raw = body.get("raw" if multiple else "itemText")
    if not isinstance(raw, str) or not raw.strip():
        raise WebInputError("게임에서 복사한 아이템 텍스트가 필요합니다")
    _validate_item_text(raw)
    if not multiple:
        slot = body.get("slot")
        if "slot" in body and (
            not isinstance(slot, str) or not slot.strip() or not slot.isprintable()
        ):
            raise WebInputError("비교할 슬롯의 이름이 필요합니다")
        return _ItemComparison(raw, [slot] if slot else None, max_slots=1)

    if body.keys() - {"raw", "expectedRevision", "slots", "maxSlots", "noInputCache"}:
        raise WebInputError("지원하지 않는 아이템 비교 요청 필드입니다")
    revision = body.get("expectedRevision")
    if "expectedRevision" in body and (type(revision) is not int or revision < 0):
        raise WebInputError("expectedRevision은 0 이상의 정수여야 합니다")
    maximum = body.get("maxSlots", 2)
    if type(maximum) is not int or not 1 <= maximum <= 2:
        raise WebInputError("maxSlots는 1 또는 2여야 합니다")
    slots = body.get("slots")
    if "slots" in body and (
        not isinstance(slots, list)
        or not 1 <= len(slots) <= maximum
        or any(
            not isinstance(s, str)
            or not s.strip()
            or len(s) > 64
            or not s.isprintable()
            for s in slots
        )
        or len(set(slots)) != len(slots)
    ):
        raise WebInputError(
            "slots는 maxSlots 이내의 중복 없는 슬롯 이름 배열이어야 합니다"
        )
    no_cache = body.get("noInputCache", True)
    if not isinstance(no_cache, bool):
        raise WebInputError("noInputCache는 불리언이어야 합니다")
    return _ItemComparison(raw, slots, revision, maximum, no_cache)


def _validate_craft(craft: Any, *, workbench: bool) -> None:
    """Validate the wire format. PoB decides which affixes fit the actual item."""
    fields = {"base", "rarity", "itemLevel", "name", "prefixes", "suffixes"}
    if not workbench:
        # The existing equip API also accepts native enhancements and cluster enchants.
        fields.update(("cluster", "bench", "exarch", "eater", "enchant"))
    if not isinstance(craft, dict) or craft.keys() - fields:
        raise WebInputError("지원하지 않는 아이템 제작 형식입니다")
    for key in ("base", "name", "rarity"):
        if key != "base" and key not in craft:
            continue
        value = craft.get(key)
        if not isinstance(value, str) or not value.strip() or not value.isprintable():
            raise WebInputError(f"유효한 제작 {key} 값이 필요합니다")
    if "itemLevel" in craft and type(craft["itemLevel"]) is not int:
        raise WebInputError("itemLevel은 정수여야 합니다")
    for side in ("prefixes", "suffixes"):
        entries = craft.get(side, [])
        if not isinstance(entries, list):
            raise WebInputError(f"{side}는 접사 배열이어야 합니다")
        for entry in entries:
            if not isinstance(entry, dict) or entry.keys() - {"mod", "range"}:
                raise WebInputError("접사에는 mod와 range만 지정할 수 있습니다")
            mod = entry.get("mod")
            if not isinstance(mod, str) or not mod.strip() or not mod.isprintable():
                raise WebInputError("접사 ID가 필요합니다")
            if "range" in entry:
                roll = entry["range"]
                if type(roll) not in (int, float) or not 0 <= roll <= 1:
                    raise WebInputError("접사 range는 0부터 1 사이의 수여야 합니다")


def _validate_mod_rolls(raw_value: Any) -> list[dict[str, Any]] | None:
    if raw_value is None:
        return None
    if not isinstance(raw_value, list) or len(raw_value) > 64:
        raise WebInputError("modRolls는 64개 이하의 배열이어야 합니다")
    validated: list[dict[str, Any]] = []
    for entry in raw_value:
        if not isinstance(entry, dict) or entry.keys() - {"section", "index", "range"}:
            raise WebInputError("지원하지 않는 modRolls 항목 형식입니다")
        section = entry.get("section")
        if section not in {"enchant", "implicit", "explicit"}:
            raise WebInputError(
                "modRolls section은 enchant, implicit, explicit 중 하나여야 합니다"
            )
        index = entry.get("index")
        if type(index) is not int or index < 1:
            raise WebInputError("modRolls index는 1 이상의 정수여야 합니다")
        roll = entry.get("range")
        if (
            type(roll) not in (int, float)
            or not math.isfinite(roll)
            or roll < 0.0
            or roll > 1.0
        ):
            raise WebInputError("modRolls range는 0.0에서 1.0 사이의 유한수여야 합니다")
        validated.append({"section": section, "index": index, "range": float(roll)})
    return validated


def _craft_request(body: Any) -> tuple[str, dict[str, Any], int | None]:
    if not isinstance(body, dict) or body.keys() - {
        "slot",
        "craft",
        "expectedRevision",
    }:
        raise WebInputError(
            "제작 요청에는 슬롯과 제작 정보, 빌드 버전만 지정할 수 있습니다"
        )
    slot = body.get("slot")
    if not isinstance(slot, str) or not slot.strip() or not slot.isprintable():
        raise WebInputError("제작할 슬롯의 이름이 필요합니다")
    revision = body.get("expectedRevision")
    if "expectedRevision" in body and (type(revision) is not int or revision < 0):
        raise WebInputError("expectedRevision은 0 이상의 정수여야 합니다")
    _validate_craft(body.get("craft"), workbench=True)
    return slot, body["craft"], revision


def _normalization_error(normalization: dict[str, Any]) -> JSONResponse | None:
    if normalization["normalizedRaw"] and normalization["status"] != "blocked":
        return None
    return JSONResponse(
        {
            "code": "item_normalization_blocked",
            "error": "해석할 수 없는 아이템 정보가 있습니다",
            "details": {"normalization": normalization},
        },
        status_code=400,
        headers={"Cache-Control": "no-store"},
    )


def _item_slot_log_detail(slot: str | None) -> dict[str, str]:
    # 슬롯도 요청자가 입력한 값이므로 정해진 장비 슬롯 이름만 로그에 남긴다.
    if slot and re.fullmatch(
        r"Helmet|Body Armour|Gloves|Boots|Amulet|Belt|Ring [1-3]|"
        r"Weapon [12](?: Swap| Set 3)?|Flask [1-5]|Charm [1-3]|Prospero's Coin [12]",
        slot,
    ):
        return {"slot": slot}
    return {}


def _normalization_log_detail(
    normalization: dict[str, Any], *, slot: str | None = None
) -> dict[str, Any]:
    # 미해석 줄은 attach_item_clipboard에서 별도로 검증한다. 오버레이는 슬롯을 기록하지 않는다.
    detail = {
        "detectedLang": normalization["detectedLang"],
        "status": normalization["status"],
        "unresolvedCount": len(normalization["unresolvedLines"]),
        "copyMode": normalization["copyMode"],
        "blockCategory": normalization["blockCategory"],
        "release": NORMALIZER_RELEASE,
    }
    if reason := normalization.get("reasonCode"):
        detail["reasonCode"] = reason
    detail.update(_item_slot_log_detail(slot))
    return detail


def _mark_unsupported_lines(
    normalization: dict[str, Any], unsupported: list[str]
) -> None:
    """A translated modifier can still be unsupported by the native parser."""
    if not unsupported:
        return
    normalization["status"] = "partial"
    unresolved = normalization["unresolvedLines"]
    remaining = dict.fromkeys(unsupported)
    for line in normalization["lines"]:
        normalized = line["normalized"].strip()
        # PoB strips the trailing source marker from the reported modifier.
        name = normalized if normalized in remaining else normalized.rpartition(" (")[0]
        if name in remaining:
            del remaining[name]
            line.update(status="unknown", reason="PoB가 이 효과를 계산하지 못했습니다")
            unresolved.append(line["original"])
    # Some derived lines (e.g. a flask buff) have no matching clipboard row.
    unresolved.extend(remaining)


# PoE 2 무기 세트 번호의 상한. 세트 III가 실제로 열렸는지는 실행 시점에 엔진이 판정한다.
_MAX_WEAPON_SET = 3


def _weapon_set_field(
    body: dict[str, Any], field: str, *, minimum: int, nullable: bool
) -> int | None:
    """본문의 무기 세트 번호를 읽는다. 필드가 없으면(nullable이면 null도) None이다.

    불리언·실수·문자열을 정수로 바꿔 받지 않는다(예: true가 세트 1이 되지 않게).
    """
    if field not in body:
        return None
    value = body[field]
    if value is None and nullable:
        return None
    if type(value) is not int or not minimum <= value <= _MAX_WEAPON_SET:
        raise WebInputError(
            f"{field}은 {minimum}~{_MAX_WEAPON_SET} 사이의 정수여야 합니다"
        )
    return value


def _group_weapon_sets_body(body: dict[str, Any]) -> list[int]:
    """스킬 그룹 무기 세트 지정 본문: 서로 다른 세트 번호 1~3개."""
    if set(body) - {"weaponSets", "expectedRevision"}:
        raise WebInputError(
            "무기 세트 지정 요청에는 weaponSets와 expectedRevision만 쓸 수 있습니다"
        )
    sets = body.get("weaponSets")
    if (
        not isinstance(sets, list)
        or not 1 <= len(sets) <= _MAX_WEAPON_SET
        or any(type(s) is not int or not 1 <= s <= _MAX_WEAPON_SET for s in sets)
        or len(set(sets)) != len(sets)
    ):
        raise WebInputError(
            "weaponSets는 1~3 사이의 서로 다른 정수를 하나 이상 담은 배열이어야 합니다"
        )
    return sets


class _SpaFallbackRoute(Route):
    """SPA 와일드카드 라우트가 `/api` 및 `/api/*` 경로를 부분 매칭해 405를 만들지 않도록 제외한다."""

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        if scope["type"] == "http":
            route_path = get_route_path(scope)
            if route_path == "/api" or route_path.startswith("/api/"):
                return Match.NONE, {}
        return super().matches(scope)


def _error_response(
    message: str,
    status_code: int = 400,
    *,
    code: str | None = None,
    params: dict[str, str | int] | None = None,
    trace_id: str | None = None,
    details: Any = None,
) -> JSONResponse:
    payload: dict[str, Any] = {"error": message}
    if code:
        payload["code"] = code
    if params:
        payload["params"] = params
    if trace_id:
        payload["traceId"] = trace_id
    if details is not None:
        payload["details"] = details
    return JSONResponse(
        payload, status_code=status_code, headers={"Cache-Control": "no-store"}
    )


def _session_not_found_response(request: Request | None = None) -> JSONResponse:
    if request is not None:
        _set_error_log(
            request,
            category="client_error",
            level="warn",
            code="session_not_found",
            message="세션을 찾을 수 없습니다",
            session_id=request.path_params.get("sid"),
        )
    return _error_response("세션을 찾을 수 없습니다", 404, code="session_not_found")


def _tree_batch_body(body: Any) -> tuple[int, list[dict[str, Any]]]:
    if not isinstance(body, dict) or set(body) - {"ops", "expectedRevision"}:
        raise EngineCommandError(
            "invalid_argument", "트리 배치 요청 형식이 올바르지 않습니다", {}
        )
    revision, ops = body.get("expectedRevision"), body.get("ops")
    if type(revision) is not int or revision < 0:
        raise EngineCommandError(
            "invalid_argument", "expectedRevision은 0 이상의 정수여야 합니다", {}
        )
    if not isinstance(ops, list) or not 1 <= len(ops) <= 120:
        raise EngineCommandError(
            "invalid_argument", "ops는 1~120개의 편집을 담은 배열이어야 합니다", {}
        )
    for index, op in enumerate(ops):
        details: dict[str, Any] = {"opIndex": index}
        if not isinstance(op, dict):
            raise EngineCommandError(
                "invalid_argument", "각 편집은 JSON 객체여야 합니다", details
            )
        action, node_id = op.get("action"), op.get("nodeId")
        if isinstance(action, str):
            details["action"] = action
        if type(node_id) is int:
            details["nodeId"] = node_id
        if (
            action not in ("allocate", "deallocate")
            or type(node_id) is not int
            or node_id < 0
        ):
            raise EngineCommandError(
                "invalid_argument", "action 또는 nodeId가 올바르지 않습니다", details
            )
        allowed = {"action", "nodeId"}
        if action == "allocate":
            allowed.update(
                (
                    "attribute",
                    "attributeIndex",
                    "weaponSet",
                    "masteryEffect",
                    "variantEffect",
                )
            )
        if set(op) - allowed:
            raise EngineCommandError(
                "invalid_argument", "이 편집에 사용할 수 없는 필드가 있습니다", details
            )
        # 보관 트리(0_4·0_5)의 4~6번 동적 속성 옵션(Damage 등)을 허용하되
        # 실제 선택지 존재·잠금·이름/번호 불일치 판정은 Lua 엔진에 위임한다.
        if "attribute" in op and not _is_valid_attribute_name(op["attribute"]):
            raise EngineCommandError(
                "invalid_argument", "attribute가 올바르지 않습니다", details
            )
        for field, minimum, maximum in (
            ("attributeIndex", 1, None),
            ("weaponSet", 0, _MAX_WEAPON_SET),
            ("masteryEffect", 0, None),
            ("variantEffect", 0, None),
        ):
            if field in op:
                value = op[field]
                if (
                    type(value) is not int
                    or value < minimum
                    or (maximum is not None and value > maximum)
                ):
                    raise EngineCommandError(
                        "invalid_argument", f"{field}가 올바르지 않습니다", details
                    )
    return revision, ops


def _is_valid_attribute_name(value: object) -> bool:
    """HTTP 경계에서 속성 선택지 이름의 타입·길이·제어문자만 검증한다(실제 옵션·잠금은 Lua 검증)."""
    if not isinstance(value, str):
        return False
    stripped = value.strip()
    return 1 <= len(stripped) <= 64 and not any(ord(ch) < 32 for ch in value)


def _is_worker_capacity_error(exc: Exception) -> bool:
    """PoB 워커 슬롯이 모두 사용 중이라 새 엔진을 열지 못한 경우를 판별한다."""
    return isinstance(exc, EngineStartupError) and "worker slots are in use" in str(exc)


def _server_busy_response(
    retry_after: int = 10,
    *,
    request: Request | None = None,
    game: str | None = None,
    feature: str | None = None,
    session_id: str | None = None,
) -> JSONResponse:
    """동시 접속자가 최대치에 도달했을 때 503과 재시도 안내를 반환한다."""
    if request is not None and getattr(request.state, "error_log", None) is None:
        _set_error_log(
            request,
            category="capacity_busy",
            level="warn",
            code="server_busy",
            message="일시적으로 작업 워커가 모두 사용 중입니다",
            game=game,
            feature=feature,
            session_id=session_id,
        )
    return JSONResponse(
        {
            "code": "server_busy",
            "error": (
                "현재 동시 접속자가 많아 PoB 계산 슬롯이 모두 사용 중입니다. "
                f"약 {retry_after}초 후 다시 시도해 주세요."
            ),
            "retryAfter": retry_after,
        },
        status_code=503,
        headers={"Retry-After": str(retry_after), "Cache-Control": "no-store"},
    )


def _classify_build_load_reason(message: str | None) -> str:
    """build_load_failed(400) 원문 예외에서 원문 XML/개인정보 없이 안전한 사유 코드만 추출한다."""
    low = (message or "").lower()
    if "targets game version" in low or "targetversion" in low:
        return "target_version_mismatch"
    if "tree version" in low or "treeversion" in low or "treedata" in low:
        return "unknown_tree_version"
    if (
        "parse" in low
        or "xml" in low
        or "malformed" in low
        or "unclosed" in low
    ):
        return "xml_parse_error"
    return "other"


def _classify_safe_exception(exc: Exception) -> tuple[str, str, str]:
    """예외 원문을 그대로 노출하지 않고 허용된 안전 오류 분류(category, code, 고정 설명)로 변환한다."""
    if isinstance(exc, EngineCommandError):
        low = (exc.message or "").lower()
        lua_error = re.search(
            r"\.lua:\d+|stack traceback|attempt to (?:index|call|perform|concatenate)|a nil value",
            low,
        )
        if exc.code == "build_load_failed":
            if lua_error:
                return (
                    "server_error",
                    exc.code,
                    "PoB 엔진에서 빌드를 불러오지 못했습니다",
                )
            return (
                "client_error",
                exc.code,
                "빌드 파일과 패시브 트리 버전이 올바른지 확인해 주세요",
            )
        if exc.code in {"internal", "engine_error"} or lua_error:
            return (
                "server_error",
                "engine_internal_error",
                "PoB 엔진에서 요청을 처리하지 못했습니다",
            )
        if (
            exc.code == "invalid_item"
            and low == "path of building does not recognise the base type of this item"
        ):
            return (
                "item_error",
                "invalid_item_base",
                "아이템의 베이스를 인식할 수 없습니다. 게임 버전과 아이템 이름을 확인해 주세요",
            )
        if "not an engravable skill gem" in low:
            return ("client_error", "not_engravable", "각인할 수 없는 스킬 젬 선택")
        if "requires a higher character level" in low:
            return (
                "client_error",
                "level_too_low",
                "캐릭터 레벨 부족으로 젬 각인 불가",
            )
        if "unknown socket group" in low:
            return (
                "client_error",
                "unknown_socket_group",
                "존재하지 않는 스킬 그룹 인덱스",
            )
        if "locked weapon set" in low:
            return (
                "client_error",
                "locked_weapon_set",
                "잠긴 무기 세트에 배정된 스킬 그룹",
            )
        if "fixed weapon set assignment" in low:
            return (
                "client_error",
                "fixed_weapon_set",
                "출처가 고정한 스킬 그룹의 무기 세트 변경 불가",
            )
        if "only supports can change on the granted skill" in low:
            return (
                "client_error",
                "granted_skill_immutable",
                "부여 스킬은 보조 젬만 편집 가능",
            )
        if "only accepts supports or compatible meta target skills" in low:
            return (
                "client_error",
                "meta_skill_incompatible",
                "메타 스킬에 호환되지 않는 젬",
            )
        if "imbued support" in low:
            return (
                "client_error",
                "imbued_only_support",
                "내장 전용 보조 젬 장착 불가",
            )
        if exc.code == "unknown_gem":
            return ("client_error", "unknown_gem", "알 수 없는 젬 이름")
        if exc.code in {"invalid_item", "invalid_slot", "unsupported_modifier"}:
            return ("item_error", exc.code, "아이템 검증 실패")
        return ("client_error", exc.code, "엔진 명령 검증 실패")
    if isinstance(exc, EngineError):
        return (
            "server_error",
            "engine_internal_error",
            "PoB 엔진에서 요청을 처리하지 못했습니다",
        )
    if isinstance(exc, (I18nBundleError, DbUnavailableError)):
        return (
            "server_error",
            "item_dictionary_unavailable",
            "아이템 사전을 불러올 수 없습니다",
        )
    if isinstance(exc, sqlite3.Error):
        return (
            "server_error",
            "session_store_unavailable",
            "빌드 저장소를 사용할 수 없습니다",
        )
    if isinstance(exc, WebInputError):
        if exc.code == "upstream_rate_limited":
            return (
                "capacity_busy",
                "upstream_rate_limited",
                "외부 빌드 제공처 요청 한도에 도달했습니다. 잠시 후 다시 시도해 주세요",
            )
        if exc.code == "upstream_fetch_failed" and exc.params.get("upstreamStatus") in (
            404,
            410,
        ):
            return (
                "client_error",
                "upstream_not_found",
                "외부 빌드 링크를 찾을 수 없거나 만료되었습니다",
            )
        if exc.status_code >= 500:
            return (
                "server_error",
                exc.code,
                "외부 빌드 제공처에서 데이터를 가져오지 못했습니다",
            )
        return ("client_error", exc.code, "잘못된 요청 입력")
    return ("client_error", "invalid_input", "입력 형식이 올바르지 않습니다")


def _exception_error_response(
    exc: Exception,
    status_code: int = 400,
    *,
    request: Request,
    game: str | None = None,
    feature: str | None = None,
    session_id: str | None = None,
    detail: dict[str, Any] | None = None,
    delegated: bool = False,
    original_raw: str | None = None,
    normalization: dict[str, Any] | None = None,
) -> JSONResponse:
    if _is_worker_capacity_error(exc):
        return _server_busy_response(
            request=request, game=game, feature=feature, session_id=session_id
        )
    category, log_code, log_message = _classify_safe_exception(exc)
    code, message = log_code, log_message
    params = None
    details = None
    if isinstance(exc, WebInputError):
        status_code, code, message, params = (
            exc.status_code,
            exc.code,
            exc.public_message,
            exc.params,
        )
        if feature == "item_equip":
            log_code = "equip_failed"
        extra_detail = {
            key: exc.params[key]
            for key in ("kind", "upstreamStatus")
            if key in exc.params
        }
        if extra_detail:
            detail = {**(detail or {}), **extra_detail}
    elif category == "server_error":
        status_code = 500 if isinstance(exc, EngineError) else 503
    elif isinstance(exc, EngineCommandError):
        if code == "build_load_failed":
            detail = {
                **(detail or {}),
                "reasonCategory": _classify_build_load_reason(exc.message),
            }
        if delegated:
            message = "아이템을 비교할 수 없습니다"
        elif code not in {"build_load_failed", "invalid_item_base"}:
            # 편집 거절은 클라이언트가 opIndex, 후보 슬롯 등으로 복구한다.
            code, message, details = exc.code, exc.message, exc.details
    elif feature == "import":
        code = log_code = "invalid_build_file"
        message = "빌드 파일 형식을 확인해 주세요"
    trace_id = None
    if status_code >= 500:
        trace_id = get_error_trace_id(request)
        detail = {**(detail or {}), "traceId": trace_id}
        if category == "server_error":
            lua_site = None
            if isinstance(exc, EngineCommandError) and exc.message:
                site_match = re.search(r"([A-Za-z0-9_./\\-]+\.lua:\d+)", exc.message)
                if site_match:
                    lua_site = site_match.group(1)
            # 원문·클립보드 텍스트 없이 추적 ID와 안전 위치 정보만 컨테이너 로그에 남긴다.
            _LOG.error(
                "api_5xx trace=%s code=%s path=%s game=%s exc=%s engine_code=%s lua_site=%s",
                trace_id,
                log_code,
                request.url.path,
                game or "-",
                type(exc).__name__,
                exc.code if isinstance(exc, EngineCommandError) else "-",
                lua_site or "-",
            )
    _set_error_log(
        request,
        category=category,
        level="error" if category == "server_error" else "warn",
        code=log_code,
        message=log_message,
        game=game,
        feature=feature,
        session_id=session_id,
        detail=detail,
        original_raw=original_raw,
        normalization=normalization,
    )
    return _error_response(
        message,
        status_code,
        code=code,
        params=params,
        trace_id=trace_id,
        details=details,
    )


def _set_error_log(
    request: Request,
    *,
    code: str | None,
    message: str,
    category: str | None = None,
    level: str | None = None,
    game: str | None = None,
    feature: str | None = None,
    session_id: str | None = None,
    detail: dict[str, Any] | None = None,
    original_raw: str | None = None,
    normalization: dict[str, Any] | None = None,
) -> None:
    """UsageMetrics 미들웨어가 에러 로그를 구조화해 저장할 수 있도록 요청 상태에 메타를 남긴다."""
    meta: dict[str, Any] = {"code": code, "message": message}
    if category is not None:
        meta["category"] = category
    if level is not None:
        meta["level"] = level
    if game is not None:
        meta["game"] = game
    if feature is not None:
        meta["feature"] = feature
    if session_id is not None:
        meta["session_id"] = session_id
    if detail is not None:
        meta["detail"] = detail
    if original_raw is not None and code in {
        "item_normalization_blocked",
        "invalid_item_base",
        "invalid_slot",
        "invalid_item",
        "unsupported_modifier",
        "equip_failed",
        "engine_internal_error",
        "unsupported_craft_item",
    }:
        attach_item_clipboard(meta, original_raw, normalization)
    request.state.error_log = meta


def _installed_pob_version(root: Path) -> str | None:
    try:
        manifest = ET.parse(root / "manifest.xml").getroot()
    except (OSError, ET.ParseError, LookupError):
        return None
    version = manifest.find("Version")
    if manifest.tag != "PoBVersion" or version is None:
        return None
    return version.get("number", "").strip() or None


@overload
def _parse_game(raw: Any, *, allow_auto: Literal[False] = False) -> GameId: ...


@overload
def _parse_game(raw: Any, *, allow_auto: bool) -> GameSelection: ...


def _parse_game(raw: Any, *, allow_auto: bool = False) -> GameSelection:
    val = str(raw or ("auto" if allow_auto else "poe1")).lower()
    allowed = ("auto", "poe1", "poe2") if allow_auto else ("poe1", "poe2")
    if val not in allowed:
        raise WebInputError("유효하지 않은 game 값입니다")
    return val  # type: ignore[return-value]


def _parse_price_table(
    body: dict[str, Any], *, game: GameId, allow_local_path: bool
) -> PriceTable | None:
    """요청 본문의 `pricesData` 또는 `pricesPath`를 PriceTable로 검증·로드한다."""
    prices_data = body.get("pricesData")
    prices_path = body.get("pricesPath")
    if prices_path is not None and not allow_local_path:
        raise WebInputError("공개 서버에는 pricesData로 시세 스냅샷을 보내세요")
    if prices_data is not None:
        if not isinstance(prices_data, dict):
            raise WebInputError("pricesData는 시세 스냅샷 JSON 객체여야 합니다")
        if "league" not in prices_data or "categories" not in prices_data:
            raise WebInputError(
                "시세 스냅샷 JSON에 league와 categories 필드가 필요합니다"
            )
        snap_game = prices_data.get("game", game)
        if snap_game != game:
            raise WebInputError(
                f"시세 스냅샷 게임({snap_game})과 빌드 게임({game})이 일치하지 않습니다"
            )
        return PriceTable(
            prices_data["league"], prices_data["categories"], game=snap_game
        )
    if prices_path:
        table = PriceTable.load(str(prices_path))
        if table.game != game:
            raise WebInputError(
                f"시세 스냅샷 게임({table.game})과 빌드 게임({game})이 일치하지 않습니다"
            )
        return table
    return None


def create_app(
    *,
    ui_dist_dir: Path | None = None,
    max_sessions: int | None = None,
    session_store_dir: Path | None = None,
    session_store_limit: int = DEFAULT_SESSION_STORE_LIMIT,
    engine_factory: Callable[[GameId], Engine] | None = None,
    recommender: Callable[..., dict[str, Any]] | None = None,
    recommend_max_concurrent: int = DEFAULT_RECOMMEND_MAX_CONCURRENT,
    recommend_max_queued: int = DEFAULT_RECOMMEND_MAX_QUEUED,
    localization: LocalizationCatalog | None = None,
    item_assets: ItemAssets | None = None,
    keywords: KeywordCatalog | None = None,
    i18n_bundle_dir: Path | None = None,
    db_bundle_dir: Path | None = None,
    craft_rules_dir: Path | None = None,
    db_store: DbStore | None = None,
    public_mode: bool = False,
    trusted_proxies: tuple[str, ...] = (),
    google_oauth: GoogleOAuthConfig | None = None,
    google_exchange_fn: GoogleExchangeFn | None = None,
    user_build_limit: int | None = None,
    enable_war_poller: bool | None = None,
    war_fetcher: WarFetcher | None = None,
) -> Starlette:
    """웹 PoB ASGI 애플리케이션을 생성한다."""
    if type(recommend_max_concurrent) is int and recommend_max_concurrent >= max(
        2, worker_limit()
    ):
        raise ValueError("추천 동시 실행 수는 PoB 주 워커 상한보다 작아야 합니다")
    data_dir = (
        session_store_dir if session_store_dir is not None else DEFAULT_SESSION_DIR
    )
    analytics = AnalyticsStore(data_dir)
    if enable_war_poller is None and "POB_WAR_POLLER" in os.environ:
        enable_war_poller = os.environ["POB_WAR_POLLER"] == "1"
    war_service = WarService(
        WarStore(data_dir / "war_atlas.sqlite3"),
        fetcher=war_fetcher,
        allow_on_demand_fetch=enable_war_poller is not False,
    )
    inbox = FeedbackStore(data_dir)
    auth_store = AuthStore(data_dir)
    desktop_releases = DesktopReleaseStore(default_desktop_releases_dir(data_dir))
    limits = ClientLimits(public_mode=public_mode, trusted_proxies=trusted_proxies)
    comparisons = ItemComparisonBudget(worker_limit())
    empty_weapon_swap_tracker = EmptyWeaponSwapTracker()
    artwork = item_assets if item_assets is not None else ItemAssets()
    bundle = I18nBundle(i18n_bundle_dir) if i18n_bundle_dir is not None else None
    static_db = (
        db_store
        if db_store is not None
        else DbStore(bundle_dir=db_bundle_dir, i18n_bundle=bundle)
    )
    update_watch = RemoteUpdateMonitor(
        data_dir=data_dir,
        db_store=static_db,
        public_mode=public_mode,
        i18n_bundle_dir=i18n_bundle_dir,
    )
    effective_max_sessions = (
        max(3, worker_limit()) if max_sessions is None else max_sessions
    )
    effective_user_build_limit = (
        user_build_limit
        if user_build_limit is not None
        else max(
            1,
            int(os.environ.get("POB_USER_BUILD_LIMIT", DEFAULT_USER_BUILD_LIMIT)),
        )
    )

    sessions = WebSessionManager(
        max_sessions=effective_max_sessions,
        engine_factory=engine_factory,
        reclaim_idle_workers=lambda reserve: jobs.evict_idle(reserve=reserve),
        item_assets=artwork,
        db_store=static_db,
        idle_ttl=float(
            os.environ.get("POB_SESSION_IDLE_TTL", DEFAULT_SESSION_IDLE_TTL)
        ),
        session_store=(
            SessionStore(
                session_store_dir,
                limit=session_store_limit,
                user_limit=effective_user_build_limit,
            )
            if session_store_dir is not None
            else None
        ),
    )

    async def _claim_on_login(request: Request, user: UserRecord) -> int:
        requester_hash = _hash_owner_token(_request_owner_token(request))
        if not requester_hash:
            return 0
        claimed = await asyncio.to_thread(
            sessions.claim_guest_sessions, requester_hash, user.user_id
        )
        return len(claimed)

    async def _user_build_stats(user: UserRecord) -> tuple[int, int]:
        return await asyncio.to_thread(sessions.user_build_stats, user.user_id)

    auth = GoogleAuthController(
        auth_store,
        limits,
        config=google_oauth,
        public_mode=public_mode,
        exchange_fn=google_exchange_fn,
        on_login_claim=_claim_on_login,
        build_stats_fn=_user_build_stats,
    )
    jobs = RecommendJobManager(
        engine_factory=engine_factory,
        recommender=recommender,
        before_spawn=lambda: sessions.release_worker_slot(
            reserve=recommend_max_concurrent
        ),
        max_concurrent=recommend_max_concurrent,
        max_queued=recommend_max_queued,
    )
    localization = localization if localization is not None else LocalizationCatalog()
    keywords = keywords if keywords is not None else KeywordCatalog()
    economy = EconomyService(bundle=bundle)
    craft_rules = CraftRulesStore(craft_rules_dir)
    # Coalesce cold league requests before they occupy the shared thread pool.
    league_requests = {game: asyncio.Lock() for game in ("poe1", "poe2")}
    clipboard = ItemClipboardNormalizer(bundle, static_db)
    overlay = OverlayApi(
        auth, sessions, limits, clipboard, comparisons, bundle=bundle, economy=economy
    )
    dist = ui_dist_dir or DEFAULT_UI_DIST

    def _attach_owner_cookie(
        response: _ResponseT, request: Request, token: str
    ) -> _ResponseT:
        response.set_cookie(
            _OWNER_COOKIE,
            token,
            max_age=_OWNER_COOKIE_MAX_AGE,
            path="/api",
            httponly=True,
            samesite="lax",
            secure=limits.scheme(request) == "https",
        )
        return response

    guides = GuidesController(
        GuidesStore(data_dir),
        sessions=sessions,
        auth=auth,
        db_store=static_db,
        limits=limits,
        owner_cookies=GuestOwnerCookies(
            requester_hash=lambda r: _hash_owner_token(_request_owner_token(r)),
            issue=_ensure_owner_cookie,
            attach=_attach_owner_cookie,
        ),
        pob_version=lambda g: _installed_pob_version(
            default_repo_root() if g == "poe1" else default_poe2_repo_root()
        ),
        public_mode=public_mode,
    )
    def _war_ssr_summary() -> dict[str, Any] | None:
        # SSR 렌더링 중 외부 HTTP 호출 없이 메모리 캐시(war_service._current)만 읽는다.
        state = war_service._current
        if not isinstance(state, dict):
            return None
        meta = state.get("meta")
        factions = state.get("factions")
        lords = state.get("lords")
        fortresses = state.get("fortresses")
        return {
            "meta": meta if isinstance(meta, dict) else {},
            "factions": factions if isinstance(factions, dict) else {},
            "lords": lords[:5] if isinstance(lords, list) else [],
            "fortresses": fortresses[:5] if isinstance(fortresses, list) else [],
        }

    db_seo = DbSeoService(
        static_db,
        i18n_bundle=bundle,
        localization=localization,
        guides_store=guides._store,
        war_summary_fn=_war_ssr_summary,
    )

    def _requester_user_id(request: Request) -> str | None:
        user = auth.resolve_user_sync(request)
        return user.user_id if user is not None else None

    def _session_access_headers(
        session: WebSession, request: Request
    ) -> tuple[str, str]:
        requester_hash = _hash_owner_token(_request_owner_token(request))
        requester_uid = (
            _requester_user_id(request) if session.owner_user_id is not None else None
        )
        if session.is_owned_by(requester_hash, requester_uid):
            scope = "account" if session.owner_user_id is not None else "guest"
            return "owner", scope
        return "shared", "shared"

    def _require_session_owner(
        request: Request, session: WebSession
    ) -> JSONResponse | None:
        requester_hash = _hash_owner_token(_request_owner_token(request))
        requester_uid = (
            _requester_user_id(request) if session.owner_user_id is not None else None
        )
        if session.is_owned_by(requester_hash, requester_uid):
            return None
        return _read_only_response()

    def _build_limit_response(exc: UserBuildLimitExceeded) -> JSONResponse:
        return _error_response(str(exc), 409, code="user_build_limit_reached")

    async def expire_item_clipboards(stop: asyncio.Event) -> None:
        while True:
            try:
                delay = await asyncio.to_thread(analytics.expire_item_clipboards)
            except (sqlite3.Error, OSError):
                _LOG.exception("Could not expire item error excerpts")
                delay = 60
            try:
                await asyncio.wait_for(stop.wait(), timeout=delay)
                return
            except asyncio.TimeoutError:
                continue

    @asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        # asyncio.to_thread 기본 스레드풀(8코어=12스레드)이 20+ 워커 동시 처리의 병목이 되지 않도록 확장
        loop = asyncio.get_running_loop()
        io_pool = ThreadPoolExecutor(
            max_workers=max(32, worker_limit() * 2 + 8),
            thread_name_prefix="pob-web-io",
        )
        loop.set_default_executor(io_pool)
        # 공개 운영(기본 엔진 팩토리) 또는 명시적 POB_PREWARM=1 환경에서 카탈로그·기본 트리·대기 풀을 비동기로 예열한다.
        prewarm_env = os.environ.get("POB_PREWARM")
        should_prewarm = (
            prewarm_env == "1"
            if prewarm_env is not None
            else (
                public_mode
                and engine_factory is None
                and sessions._standby_per_game > 0
            )
        )
        if should_prewarm:

            def _run_prewarm() -> None:
                for game in ("poe2", "poe1"):
                    try:
                        sessions.prewarm_game(game)  # type: ignore[arg-type]
                    except Exception:
                        _LOG.warning(
                            "Background %s prewarm failed", game, exc_info=True
                        )

            threading.Thread(
                target=_run_prewarm, name="pob-web-prewarm", daemon=True
            ).start()
        async with AsyncExitStack() as shutdown:
            # 종료 시 점검기부터 정리하고, 공용 스레드풀은 마지막까지 유지한다.
            shutdown.callback(io_pool.shutdown, wait=False)
            shutdown.push_async_callback(asyncio.to_thread, economy.close)
            shutdown.push_async_callback(asyncio.to_thread, sessions.close)
            shutdown.push_async_callback(asyncio.to_thread, jobs.close)
            shutdown.push_async_callback(asyncio.to_thread, update_watch.stop)
            update_watch.start()
            if enable_war_poller is True or (enable_war_poller is None and public_mode):
                shutdown.push_async_callback(war_service.stop)
                # 운영 기본값은 첫 요청과 첫 주기 중 빠른 쪽에서 수집을 시작한다.
                war_service.start(
                    immediate=enable_war_poller is True or war_fetcher is not None
                )
            stop_expiry = asyncio.Event()
            expiry = asyncio.create_task(expire_item_clipboards(stop_expiry))
            try:
                yield
            finally:
                stop_expiry.set()
                await expiry

    def health(_request: Request) -> JSONResponse:
        rec_cap = jobs.capacity()
        workers = worker_status()
        workers_full = (
            workers["active"] >= workers["primaryLimit"] and workers["waiting"] > 0
        )
        return JSONResponse(
            {
                "ok": True,
                "games": {"poe1": True, "poe2": has_poe2_checkout()},
                "versions": {
                    "poe1": _installed_pob_version(default_repo_root()),
                    "poe2": _installed_pob_version(default_poe2_repo_root()),
                },
                "capacity": {
                    **rec_cap,
                    "workersActive": workers["active"],
                    "workersLimit": workers["primaryLimit"],
                    "workersWaiting": workers["waiting"],
                    "workersFull": workers_full,
                },
            }
        )

    async def game_dictionary(
        request: Request,
        kind: Literal["ko", "keywords"] | CDNLocale,
    ) -> Response:
        game = request.path_params["game"]
        if game not in ("poe1", "poe2"):
            return _error_response("game은 poe1 또는 poe2여야 합니다")
        refresh = request.query_params.get("refresh", "0")
        if refresh not in ("0", "1"):
            return _error_response("refresh는 0 또는 1이어야 합니다")
        try:
            if bundle is not None:
                payload = bundle.dictionary(game, kind)
            elif is_cdn_locale(kind):
                payload = await asyncio.to_thread(default_locale_dictionary, game, kind)
            else:
                payload = None
        except KeyError:
            return _error_response("해당 게임의 언어 사전이 없습니다", 404)
        except StaleDictionaryError:
            return _error_response(
                "현재 게임 버전의 사전이 준비되지 않았습니다",
                503,
                code="i18n_tree_mismatch",
            )
        if payload is not None:
            return _encoded_json_response(
                request,
                raw=payload.raw,
                gzipped=payload.gzipped,
                etag=payload.fingerprint,
                cache_control="public, max-age=300, stale-while-revalidate=600",
            )
        catalog = localization if kind == "ko" else keywords
        try:
            dictionary = await asyncio.to_thread(
                catalog.get, game, refresh=refresh == "1"
            )
        except (KeywordsUnavailableError, LocalizationUnavailableError) as exc:
            return _error_response(str(exc), 502)
        return JSONResponse(dictionary, headers={"Cache-Control": "no-store"})

    async def locale_dictionary_ep(request: Request) -> Response:
        lang = request.path_params["lang"]
        if lang != "ko" and not is_cdn_locale(lang):
            return _error_response("지원하지 않는 사전 언어입니다", 404)
        return await game_dictionary(request, lang)

    async def keywords_ep(request: Request) -> Response:
        return await game_dictionary(request, "keywords")

    async def config_i18n_ep(request: Request) -> Response:
        game = request.path_params["game"]
        if game not in ("poe1", "poe2"):
            return _error_response("game은 poe1 또는 poe2여야 합니다")
        refresh = request.query_params.get("refresh", "0")
        if refresh not in ("0", "1"):
            return _error_response("refresh는 0 또는 1이어야 합니다")

        if bundle is not None:
            return _encoded_json_response(
                request,
                raw=bundle.body(game, "config-i18n"),
                gzipped=bundle.body_gzip(game, "config-i18n"),
                etag=bundle.fingerprint(game, "config-i18n"),
                cache_control="public, max-age=300, stale-while-revalidate=600",
            )

        # Authored configuration text is available offline. The two dictionaries
        # enrich it with game terms; report any source that could not be loaded.
        def terms(catalog: LocalizationCatalog | KeywordCatalog) -> dict[str, Any]:
            try:
                return catalog.get(game, refresh=refresh == "1")
            except (LocalizationUnavailableError, KeywordsUnavailableError) as exc:
                return {"game": game, "unavailableSources": [str(exc)]}

        try:
            options, names, mechanics = await asyncio.gather(
                asyncio.to_thread(sessions.get_config_options, game),
                asyncio.to_thread(terms, localization),
                asyncio.to_thread(terms, keywords),
            )
            pack = await asyncio.to_thread(
                config_translations, game, options, names, mechanics
            )
        except EngineError as exc:
            return _exception_error_response(exc, 400, request=request)
        unavailable = [
            *names.get("unavailableSources", ()),
            *mechanics.get("unavailableSources", ()),
        ]
        return JSONResponse(
            {**pack, "unavailableSources": list(dict.fromkeys(unavailable))},
            headers={"Cache-Control": "no-cache", "ETag": f'"{pack["fingerprint"]}"'},
        )

    async def translate_ep(request: Request) -> JSONResponse:
        media_type = (
            request.headers.get("content-type", "").partition(";")[0].strip().lower()
        )
        if media_type != "application/json":
            return _error_response("번역 요청은 application/json이어야 합니다", 415)
        received = bytearray()
        try:
            async for chunk in request.stream():
                if len(received) + len(chunk) > _MAX_TRANSLATION_BODY_BYTES:
                    return _error_response("번역 요청 본문이 너무 큽니다", 413)
                received.extend(chunk)
            body = json.loads(received)
        except (ValueError, RecursionError, ClientDisconnect):
            return _error_response("번역 요청 본문은 JSON 객체여야 합니다")
        if not isinstance(body, dict):
            return _error_response("번역 요청 본문은 JSON 객체여야 합니다")
        if body.get("game") not in ("poe1", "poe2"):
            return _error_response("game은 poe1 또는 poe2여야 합니다")
        texts = body.get("texts")
        if not isinstance(texts, list):
            return _error_response("texts는 번역할 문장의 배열이어야 합니다")
        try:
            translations = await asyncio.to_thread(
                translate_texts, texts, cache_path=localization.translation_cache
            )
        except TranslationInputError as exc:
            return _error_response(str(exc))
        except TranslationBusyError as exc:
            # 일시적 번역 동시성 포화 503을 실제 서버 오류와 분리 계측하도록 표시한다.
            request.state.analytics_translate_busy = True
            return _error_response(str(exc), 503)
        except TranslationError as exc:
            return _error_response(str(exc), 502)
        return JSONResponse(
            {"translations": translations, "source": "mt-google"},
            headers={"Cache-Control": "no-store"},
        )

    async def list_sessions_ep(_request: Request) -> JSONResponse:
        if public_mode:
            return _error_response("경로를 찾을 수 없습니다", 404)
        rows = await asyncio.to_thread(sessions.list_sessions)
        return JSONResponse({"sessions": rows})

    async def get_catalogue_ep(request: Request) -> Response:
        try:
            game = _parse_game(request.path_params["game"], allow_auto=False)
            blob = await asyncio.to_thread(sessions.get_catalogue_blob, game)  # type: ignore[arg-type]
            return _encoded_json_response(
                request,
                raw=blob.raw,
                gzipped=blob.gzipped,
                etag=blob.etag,
                cache_control="public, max-age=300, stale-while-revalidate=86400",
            )
        except (WebInputError, EngineError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def economy_leagues_ep(request: Request) -> JSONResponse:
        if limited := limits.check(request, "economy"):
            return limited
        if request.query_params:
            return _error_response("리그 목록 조회에는 검색 조건을 사용할 수 없습니다")
        try:
            game = _parse_game(request.path_params["game"])
        except WebInputError as exc:
            return _error_response(str(exc))
        async with league_requests[game]:
            result = await asyncio.to_thread(economy.leagues, game)
        return JSONResponse(
            result, headers={"Cache-Control": ECONOMY_LEAGUES_CACHE_CONTROL}
        )

    async def economy_lookup_ep(request: Request) -> JSONResponse:
        if limited := limits.check(request, "economy"):
            return limited
        query = request.query_params
        fields = {"name", "base", "kind", "corrupted", "league", "variant"}
        if set(query) - fields or len(query.multi_items()) != len(query):
            return _error_response("시세 조회 필드가 중복되거나 지원되지 않습니다")
        corrupted = query.get("corrupted", "false")
        if corrupted not in ("true", "false"):
            return _error_response("corrupted는 true 또는 false여야 합니다")
        try:
            game = _parse_game(request.path_params["game"])
            result = await asyncio.to_thread(
                economy.lookup,
                game,
                name=query.get("name", ""),
                base=query.get("base"),
                kind=query.get("kind", "unique"),
                corrupted=corrupted == "true",
                league=query.get("league"),
                variant=query.get("variant"),
            )
        except ValueError as exc:
            return _error_response(str(exc))
        # 데스크톱 앱에서 직접 호출한 시세 조회만 오버레이 시세 기능 집계에 반영한다.
        if resolve_desktop_client(request)[0]:
            request.state.usage_event = ("overlay_price_check", game)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    async def craft_rules_error(request: Request, exc: Exception) -> JSONResponse:
        _LOG.error("Cannot load crafting rules", exc_info=exc)
        return _error_response(
            "제작 규칙을 불러올 수 없습니다", 503, code="craft_rules_unavailable"
        )

    async def craft_rules_ep(request: Request) -> Response:
        try:
            game = _parse_game(request.path_params["game"])
            rules = await asyncio.to_thread(craft_rules.load, game)
        except WebInputError as exc:
            return _error_response(str(exc))
        if rules is None:
            return _error_response("제작 규칙이 없는 게임입니다", 404)
        return _encoded_json_response(
            request,
            raw=rules.raw,
            gzipped=rules.gzipped,
            etag=rules.etag,
            cache_control="public, max-age=300, must-revalidate",
        )

    async def craft_economy_ep(request: Request) -> JSONResponse:
        if limited := limits.check(request, "economy"):
            return limited
        query = request.query_params
        if set(query) - {"league"} or len(query.multi_items()) > 1:
            return _error_response("리그 하나만 지정할 수 있습니다")
        try:
            game = _parse_game(request.path_params["game"])
            rules = await asyncio.to_thread(craft_rules.load, game)
            if rules is None:
                return _error_response("제작 규칙이 없는 게임입니다", 404)
            result = await asyncio.to_thread(
                economy.craft_prices, game, rules.materials, league=query.get("league")
            )
        except ValueError as exc:
            return _error_response(str(exc))
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    async def craft_import_ep(request: Request) -> JSONResponse:
        if limited := limits.check(request, "compare"):
            return limited
        sid = request.path_params.get("sid")
        try:
            body = await read_json_body(
                request, limit=_MAX_COMPARE_BODY_BYTES, reject_duplicate_keys=True
            )
            fields = {"slot"} if sid else {"game", "text"}
            if (
                not isinstance(body, dict)
                or set(body) != fields
                or not all(isinstance(v, str) and v.strip() for v in body.values())
            ):
                raise WebInputError("제작할 아이템 원문 또는 장비 슬롯이 필요합니다")
            if sid:
                try:
                    session = await asyncio.to_thread(sessions.get, sid)
                except KeyError:
                    return _session_not_found_response(request)
                game = session.game
            else:
                game = _parse_game(body["game"])
                _validate_item_text(body["text"])
            rules = await asyncio.to_thread(craft_rules.load, game)
            if rules is None:
                return _error_response("제작 규칙이 없는 게임입니다", 404)
            if sid:
                slot = body["slot"]
                if len(slot) > 128 or not slot.isprintable():
                    raise WebInputError("유효한 장비 슬롯을 지정하세요")

                def read_slot() -> tuple[dict[str, Any], int | None, int]:
                    # 비교와 마찬가지로 읽기만 수행한다. 룬 후보 전체는 가져오지 않는다.
                    with sessions.use_engine(session) as engine:
                        equipped = engine.get_item(slot).get("item")
                        level = session.summary_cache.get("level")
                        revision = session.history.revision
                    if not equipped:
                        raise WebInputError("빈 슬롯입니다 / Empty equipment slot")
                    return equipped, level, revision

                try:
                    equipped, level, revision = await asyncio.to_thread(read_slot)
                except KeyError:
                    return _session_not_found_response(request)
                result = await asyncio.to_thread(
                    rules.import_item,
                    equipped.get("raw") or "",
                    equipped=equipped,
                    character_level=level,
                )
                result.update(slot=slot, revision=revision)
            else:
                result = await asyncio.to_thread(rules.import_item, body["text"])
        except JsonBodyError as exc:
            return _error_response(
                str(exc.detail), exc.status_code, code="invalid_json_body"
            )
        except CraftImportError as exc:
            if not sid:
                _set_error_log(
                    request,
                    category="item_error",
                    level="warn",
                    code="unsupported_craft_item",
                    message="제작할 아이템을 불러올 수 없습니다",
                    game=game,
                    feature="craft_import",
                    original_raw=body["text"],
                )
            return _error_response(str(exc), 422, code="unsupported_craft_item")
        except WebInputError as exc:
            return _error_response(str(exc), code="invalid_argument")
        except EngineError as exc:
            return _exception_error_response(exc, 400, request=request)
        request.state.usage_event = ("craft_import", game)
        if not is_bot_request(request):
            imported_base_id = (
                result.get("item", {}).get("baseId")
                if isinstance(result.get("item"), dict)
                else None
            )
            imported_base_name = (
                rules.bases.get(imported_base_id, {}).get("name")
                if isinstance(imported_base_id, str)
                else None
            )
            try:
                await asyncio.to_thread(
                    analytics.record_craft_event,
                    peer=limits.peer(request),
                    mobile=is_mobile_request(request),
                    game=game,
                    event="import_slot" if sid else "import_paste",
                    base_name=(
                        imported_base_name
                        if isinstance(imported_base_name, str) and imported_base_name
                        else None
                    ),
                )
            except (OSError, sqlite3.Error, ValueError):
                _LOG.exception("Could not persist craft import usage event")
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    async def record_craft_events_ep(request: Request) -> Response:
        # 크래프팅 비컨의 제한 응답과 저장 오류는 일반 운영 이벤트 집계에서 제외한다.
        request.state.skip_usage_metrics = True
        scheme = "https" if public_mode else limits.scheme(request)
        if (
            not same_origin(request, scheme)
            or request.headers.getlist("x-pob-craft-event") != ["1"]
        ):
            return _error_response(
                "크래프팅 이벤트 요청을 확인할 수 없습니다", 403, code="origin_forbidden"
            )
        if limited := limits.check(request, "craft_event"):
            return limited
        content_types = request.headers.getlist("content-type")
        if (
            len(content_types) != 1
            or content_types[0].partition(";")[0].strip().lower() != "application/json"
        ):
            return _error_response(
                "크래프팅 이벤트 요청은 application/json이어야 합니다", 415
            )
        game = request.path_params["game"]
        if game not in CRAFT_GAMES:
            return _error_response("유효하지 않은 크래프팅 게임입니다")
        rules = await asyncio.to_thread(craft_rules.load, game)
        if rules is None:
            return _error_response("제작 규칙이 없는 게임입니다", 404)
        try:
            body = await read_json_body(request, limit=4096, reject_duplicate_keys=True)
        except JsonBodyError as exc:
            return _error_response(str(exc.detail), exc.status_code)
        if (
            not isinstance(body, dict)
            or set(body) != {"events"}
            or not isinstance(body["events"], list)
            or not 1 <= len(body["events"]) <= 20
        ):
            return _error_response("크래프팅 이벤트 요청 형식이 올바르지 않습니다")

        allowed_client_events = frozenset(CRAFT_EVENTS) - {
            "visit",
            "import_paste",
            "import_slot",
        }
        items: list[dict[str, Any]] = []
        for raw_entry in body["events"]:
            if not isinstance(raw_entry, dict):
                return _error_response("크래프팅 이벤트 항목 형식이 올바르지 않습니다")
            if set(raw_entry) - {"event", "baseName", "toolId", "count"}:
                return _error_response("허용되지 않은 크래프팅 이벤트 필드가 포함되어 있습니다")
            ev = raw_entry.get("event")
            if not isinstance(ev, str) or ev not in allowed_client_events:
                return _error_response("유효하지 않은 크래프팅 이벤트 유형입니다")
            cnt = raw_entry.get("count", 1)
            if isinstance(cnt, bool) or not isinstance(cnt, int) or not 1 <= cnt <= CRAFT_COUNT_MAX:
                return _error_response("유효하지 않은 크래프팅 이벤트 건수입니다")
            base_name = raw_entry.get("baseName")
            if base_name is not None:
                if (
                    ev != "select_base"
                    or not isinstance(base_name, str)
                    or base_name not in rules.valid_base_names
                ):
                    return _error_response("유효하지 않은 크래프팅 베이스 이름입니다")
            tool_id = raw_entry.get("toolId")
            if tool_id is not None:
                if (
                    ev != "apply"
                    or not isinstance(tool_id, str)
                    or tool_id not in rules.valid_tool_ids
                ):
                    return _error_response("유효하지 않은 크래프팅 도구 ID입니다")
            items.append(
                {
                    "event": ev,
                    "base_name": base_name,
                    "tool_id": tool_id,
                    "count": cnt,
                }
            )

        try:
            if is_bot_request(request):
                await asyncio.to_thread(analytics.record_bot_hit, kind="craft_event")
            else:
                await asyncio.to_thread(
                    analytics.record_craft_events,
                    peer=limits.peer(request),
                    mobile=is_mobile_request(request),
                    game=game,
                    items=items,
                )
        except (OSError, sqlite3.Error, ValueError):
            _LOG.exception("Could not persist craft usage events")
            return _error_response("크래프팅 사용 통계를 저장할 수 없습니다", 503)
        return Response(status_code=204, headers={"Cache-Control": "no-store"})

    async def _db_game_blob_response(
        request: Request,
        loader: Any,
    ) -> Response:
        try:
            game = _parse_game(request.path_params["game"], allow_auto=False)
            blob = await asyncio.to_thread(loader, game)
            return _encoded_json_response(
                request,
                raw=blob.raw,
                gzipped=blob.gzipped,
                etag=blob.etag,
                cache_control="public, max-age=300, stale-while-revalidate=86400",
            )
        except WebInputError as exc:
            return _error_response(str(exc), 400)
        except DbUnavailableError as exc:
            return _error_response(str(exc), 503)

    async def get_db_index_ep(request: Request) -> Response:
        return await _db_game_blob_response(request, static_db.get_index_blob)

    async def get_db_skills_lookup_ep(request: Request) -> Response:
        return await _db_game_blob_response(request, static_db.get_skills_lookup_blob)

    async def _db_detail_response(request: Request, category: DbCategory) -> Response:
        try:
            game = _parse_game(request.path_params["game"], allow_auto=False)
            item_id = request.path_params["item_id"]
            blob = await asyncio.to_thread(
                static_db.get_detail_blob,
                game,  # type: ignore[arg-type]
                category,
                item_id,
            )
            if blob is None:
                return _error_response(f"DB 항목을 찾을 수 없습니다: {item_id}", 404)
            return _encoded_json_response(
                request,
                raw=blob.raw,
                gzipped=blob.gzipped,
                etag=blob.etag,
                cache_control="public, max-age=300, stale-while-revalidate=86400",
            )
        except (WebInputError, InvalidDbIdError) as exc:
            return _error_response(str(exc), 400)
        except DbUnavailableError as exc:
            return _error_response(str(exc), 503)

    async def get_db_item_ep(request: Request) -> Response:
        return await _db_detail_response(request, "items")

    async def get_db_gem_ep(request: Request) -> Response:
        return await _db_detail_response(request, "gems")

    async def get_db_socketable_ep(request: Request) -> Response:
        return await _db_detail_response(request, "socketables")

    async def read_browser_metric(
        request: Request, kind: Literal["pageview", "engagement"], *, limit: int
    ) -> dict[str, Any] | Response:
        request.state.skip_usage_metrics = True
        scheme = "https" if public_mode else limits.scheme(request)
        if (
            len(request.headers.getlist("origin")) != 1
            or not same_origin(request, scheme)
            or request.headers.getlist("sec-fetch-site") not in ([], ["same-origin"])
            or request.headers.getlist(f"x-pob-{kind}") != ["1"]
        ):
            return _error_response(
                "이용 통계 요청을 확인할 수 없습니다", 403, code="origin_forbidden"
            )
        if limited := limits.check(request, kind):
            return limited
        content_types = request.headers.getlist("content-type")
        if (
            len(content_types) != 1
            or content_types[0].partition(";")[0].strip().lower() != "application/json"
        ):
            return _error_response(
                "이용 통계 요청은 application/json이어야 합니다", 415
            )
        try:
            body = await read_json_body(
                request, limit=limit, reject_duplicate_keys=True
            )
        except JsonBodyError as exc:
            return _error_response(str(exc.detail), exc.status_code)
        if not isinstance(body, dict):
            return _error_response("이용 통계 요청 형식이 올바르지 않습니다")
        return body

    async def record_engagement_ep(request: Request) -> Response:
        body = await read_browser_metric(request, "engagement", limit=512)
        if isinstance(body, Response):
            return body
        try:
            samples = parse_engagement(body)
        except ValueError:
            return _error_response("화면 이용 통계 요청 형식이 올바르지 않습니다")
        if not is_bot_request(request):
            try:
                await asyncio.to_thread(
                    analytics.record_engagement,
                    peer=limits.peer(request),
                    samples=samples,
                )
            except (OSError, sqlite3.Error, ValueError):
                _LOG.exception("Could not persist screen engagement")
                return _error_response("화면 이용 통계를 저장할 수 없습니다", 503)
        return Response(status_code=204, headers={"Cache-Control": "no-store"})

    async def record_pageview_ep(request: Request) -> Response:
        body = await read_browser_metric(request, "pageview", limit=256)
        if isinstance(body, Response):
            return body
        if set(body) != {"page"} or body["page"] not in (
            "home",
            "build",
            "db",
            "craft",
            "war",
            "guides",
            "download",
            "overlay_pair",
        ):
            return _error_response("페이지 조회 요청 형식이 올바르지 않습니다")
        # 페이지 분류는 검증에만 사용하며 URL·식별자 없이 기존 집계에 한 번만 기록한다.
        try:
            if is_bot_request(request):
                await asyncio.to_thread(analytics.record_bot_hit, kind="pageview")
            else:
                desktop, surface, version = resolve_desktop_client(request)
                mobile_req = not desktop and is_mobile_request(request)
                peer_id = limits.peer(request)
                await asyncio.to_thread(
                    analytics.record,
                    peer=peer_id,
                    mobile=mobile_req,
                    country=limits.country(request),
                    desktop=desktop,
                    desktop_surface=surface,
                    desktop_version=version,
                    pageview=True,
                )
                if body["page"] == "craft":
                    await asyncio.to_thread(
                        analytics.record_craft_event,
                        peer=peer_id,
                        mobile=mobile_req,
                        game="poe2",
                        event="visit",
                    )
        except (OSError, sqlite3.Error, ValueError):
            _LOG.exception("Could not persist a pageview")
            return _error_response("페이지 조회 통계를 저장할 수 없습니다", 503)
        return Response(status_code=204, headers={"Cache-Control": "no-store"})

    async def record_db_view_ep(request: Request) -> Response:
        # 조회 비컨의 제한 응답과 저장 오류는 기존 운영 이벤트 집계에서 제외한다.
        request.state.skip_usage_metrics = True
        scheme = "https" if public_mode else limits.scheme(request)
        if not same_origin(request, scheme):
            return _error_response(
                "다른 출처에서는 DB 조회를 기록할 수 없습니다",
                403,
                code="origin_forbidden",
            )
        if limited := limits.check(request, "db_view"):
            return limited
        content_type = request.headers.get("content-type", "").partition(";")[0]
        if content_type.strip().lower() != "application/json":
            return _error_response("DB 조회 요청은 application/json이어야 합니다", 415)
        game = request.path_params["game"]
        if game not in DB_GAMES:
            return _error_response("유효하지 않은 DB 게임입니다")
        try:
            body = await read_json_body(request, limit=512)
        except JsonBodyError as exc:
            return _error_response(str(exc.detail), exc.status_code)
        if not isinstance(body, dict) or set(body) not in (
            {"section", "event"},
            {"section", "event", "id"},
        ):
            return _error_response("DB 조회 요청 형식이 올바르지 않습니다")
        section, event = body["section"], body["event"]
        if section not in DB_SECTIONS:
            return _error_response("유효하지 않은 DB 조회 분류입니다")
        if event not in DB_EVENTS:
            return _error_response("유효하지 않은 DB 조회 유형입니다")
        item_id = body.get("id")
        if "id" in body and (
            event == "list"
            or not isinstance(item_id, str)
            or not await asyncio.to_thread(
                static_db.validate_view_target, game, section, item_id
            )
        ):
            return _error_response("유효하지 않은 DB 조회 항목입니다")
        try:
            if is_bot_request(request):
                await asyncio.to_thread(analytics.record_bot_hit, kind="db_view")
            else:
                await asyncio.to_thread(
                    analytics.record_db_view,
                    peer=limits.peer(request),
                    mobile=is_mobile_request(request),
                    game=game,
                    section=section,
                    event=event,
                    item_id=item_id,
                )
        except (OSError, sqlite3.Error):
            _LOG.exception("Could not persist a DB view event")
            return _error_response("DB 조회 통계를 저장할 수 없습니다", 503)
        return Response(status_code=204, headers={"Cache-Control": "no-store"})

    async def get_db_history_ep(request: Request) -> Response:
        try:
            game = _parse_game(request.path_params["game"], allow_auto=False)
            blob = await asyncio.to_thread(static_db.get_history_blob, game)  # type: ignore[arg-type]
            return _encoded_json_response(
                request,
                raw=blob.raw,
                gzipped=blob.gzipped,
                etag=blob.etag,
                cache_control="public, max-age=300, stale-while-revalidate=86400",
            )
        except WebInputError as exc:
            return _error_response(str(exc), 400)
        except DbUnavailableError as exc:
            return _error_response(str(exc), 503)

    async def get_db_affixes_ep(request: Request) -> Response:
        try:
            game = _parse_game(request.path_params["game"], allow_auto=False)
            blob = await asyncio.to_thread(static_db.get_affixes_blob, game)  # type: ignore[arg-type]
            return _encoded_json_response(
                request,
                raw=blob.raw,
                gzipped=blob.gzipped,
                etag=blob.etag,
                cache_control="public, max-age=300, stale-while-revalidate=86400",
            )
        except WebInputError as exc:
            return _error_response(str(exc), 400)
        except DbUnavailableError as exc:
            return _error_response(str(exc), 503)

    async def get_db_diff_ep(request: Request) -> Response:
        try:
            game = _parse_game(request.path_params["game"], allow_auto=False)
            from_id = request.query_params.get("from")
            to_id = request.query_params.get("to")
            if not from_id or not to_id:
                return _error_response("from과 to 스냅샷 ID가 모두 필요합니다", 400)
            blob = await asyncio.to_thread(
                static_db.get_diff_blob,
                game,  # type: ignore[arg-type]
                from_id,
                to_id,
            )
            if blob is None:
                return _error_response(
                    f"DB 스냅샷을 찾을 수 없습니다: {from_id}, {to_id}", 404
                )
            return _encoded_json_response(
                request,
                raw=blob.raw,
                gzipped=blob.gzipped,
                etag=blob.etag,
                cache_control="public, max-age=300, stale-while-revalidate=86400",
            )
        except (WebInputError, InvalidDbIdError) as exc:
            return _error_response(str(exc), 400)
        except DbUnavailableError as exc:
            return _error_response(str(exc), 503)

    async def get_game_tree_layout_ep(request: Request) -> Response:
        game: GameId | None = None
        try:
            game = _parse_game(request.path_params["game"], allow_auto=False)
            raw_version = request.query_params.get("version")
            version = raw_version.strip() if raw_version else None
            if version is not None and not re.fullmatch(
                r"[0-9]+_[0-9]+(?:_[a-z]+)*", version
            ):
                raise WebInputError("version은 올바른 트리 버전 형식이어야 합니다")
            blob = await asyncio.to_thread(
                sessions.get_static_tree_layout_blob,
                game,  # type: ignore[arg-type]
                version,
            )
            if blob is None:
                return _error_response(
                    "요청한 트리 버전의 정적 레이아웃이 캐시되지 않았습니다", 404
                )
            return _encoded_json_response(
                request,
                raw=blob.raw,
                gzipped=blob.gzipped,
                etag=blob.etag,
                cache_control="public, max-age=300, stale-while-revalidate=86400",
            )
        except (WebInputError, EngineError) as exc:
            return _exception_error_response(
                exc,
                400,
                request=request,
                game=game,
            )

    async def get_tree_asset_manifest_ep(request: Request) -> JSONResponse:
        try:
            from .tree_assets import (
                TreeAssetError,
                TreeAssetVersionChanged,
                get_tree_asset_manifest,
            )

            game = _parse_game(request.path_params["game"], allow_auto=False)
            tree_version = request.path_params["tree_version"]
            manifest = await asyncio.to_thread(
                get_tree_asset_manifest,
                game,
                tree_version,
            )
            return JSONResponse(
                _clean_json(manifest),
                headers={"Cache-Control": "no-cache"},
            )
        except WebInputError as exc:
            return _error_response(str(exc), 400)
        except FileNotFoundError as exc:
            return _error_response(str(exc), 404)
        except TreeAssetVersionChanged as exc:
            return _error_response(str(exc), 409)
        except TreeAssetError as exc:
            return _error_response(str(exc), 500)

    async def get_tree_asset_sheet_ep(request: Request) -> Response:
        try:
            from .tree_assets import (
                TreeAssetError,
                TreeAssetVersionChanged,
                get_tree_asset_sheet,
            )

            game = _parse_game(request.path_params["game"], allow_auto=False)
            tree_version = request.path_params["tree_version"]
            name = request.path_params["name"]
            token = request.query_params.get("v")
            sheet_path = await asyncio.to_thread(
                get_tree_asset_sheet,
                game,  # type: ignore[arg-type]
                tree_version,
                name,
                version_token=token,
            )
            media_type = {
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".webp": "image/webp",
            }[sheet_path.suffix.lower()]
            return FileResponse(
                sheet_path,
                media_type=media_type,
                headers={
                    "Cache-Control": "public, max-age=86400, immutable"
                    if token
                    else "no-cache"
                },
            )
        except WebInputError as exc:
            return _error_response(str(exc), 400)
        except FileNotFoundError as exc:
            return _error_response(str(exc), 404)
        except TreeAssetVersionChanged as exc:
            return _error_response(str(exc), 409)
        except TreeAssetError as exc:
            return _error_response(str(exc), 500)

    async def import_session_ep(request: Request) -> JSONResponse:
        if limited := limits.check(request, "import"):
            return limited
        try:
            content_type = request.headers.get("content-type", "")
            raw_text: str | None = None
            url: str | None = None
            source_provider: str | None = None
            xml_text: str | None = None
            game_hint: GameSelection = "auto"
            build_name = "Imported Build"
            chunks = _import_body_chunks(request)

            if content_type.partition(";")[0].strip().lower() == "multipart/form-data":
                form = await MultiPartParser(
                    request.headers,
                    chunks,
                    max_files=1,
                    max_fields=8,
                    max_part_size=_MAX_IMPORT_BODY_BYTES,
                ).parse()
                try:
                    game_hint = _parse_game(form.get("game", "auto"), allow_auto=True)
                    name_field = form.get("name")
                    if isinstance(name_field, str) and name_field.strip():
                        build_name = name_field.strip()
                    upload = form.get("file")
                    if isinstance(upload, UploadFile):
                        blob = await upload.read(MAX_BUILD_INPUT_BYTES + 1)
                        if len(blob) > MAX_BUILD_INPUT_BYTES:
                            raise WebInputTooLarge(
                                f"빌드 파일이 최대 크기({MAX_BUILD_INPUT_BYTES:,}바이트)를 초과했습니다"
                            )
                        try:
                            raw_text = blob.decode("utf-8-sig")
                        except UnicodeDecodeError as exc:
                            raise WebInputError(
                                "빌드 파일을 UTF-8로 읽을 수 없습니다",
                                code="invalid_build_file",
                                params={"detailCode": "invalid_utf8"},
                            ) from exc
                        if build_name == "Imported Build" and upload.filename:
                            build_name = Path(upload.filename).stem
                    elif isinstance(code_field := form.get("code"), str):
                        raw_text = code_field
                    elif isinstance(xml_field := form.get("xml"), str):
                        raw_text = xml_field
                    elif isinstance(url_field := form.get("url"), str):
                        url = url_field
                finally:
                    await form.close()
            else:
                try:
                    payload = bytearray()
                    async for chunk in chunks:
                        payload.extend(chunk)
                    body = json.loads(payload)
                except (
                    json.JSONDecodeError,
                    UnicodeDecodeError,
                    RecursionError,
                ) as exc:
                    raise WebInputError(
                        "가져오기 요청 본문을 JSON으로 읽을 수 없습니다"
                    ) from exc
                if not isinstance(body, dict):
                    raise WebInputError("가져오기 요청 본문은 JSON 객체여야 합니다")
                if any(
                    value is not None and not isinstance(value, str)
                    for value in (body.get("xml"), body.get("code"), body.get("url"))
                ):
                    raise WebInputError(
                        "빌드 XML, 공유 코드, URL은 문자열이어야 합니다"
                    )
                game_hint = _parse_game(body.get("game", "auto"), allow_auto=True)
                if body.get("name"):
                    build_name = str(body["name"]).strip() or build_name
                raw_text = body.get("xml") or body.get("code")
                url = body.get("url")

            if url and not raw_text:
                source_provider = external_build_provider(url)
                raw_text = await fetch_pobbin_code(url)
            if not raw_text:
                raise WebInputError(
                    "PoB 공유코드, XML, .build 파일 또는 외부 공유 URL(pobb.in·Maxroll·poe.ninja 등)을 입력하세요"
                )

            owner_token, owner_hash = _ensure_owner_cookie(request)
            current_user = await auth.resolve_user(request)
            owner_uid = current_user.user_id if current_user is not None else None

            xml_text: str | None = None
            if is_poe2_build_planner_json(raw_text):
                if game_hint == "poe1":
                    raise WebInputError(
                        "PoE 2 Build Planner(.build) 파일은 PoE 1 빌드로 불러올 수 없습니다",
                        code="game_mismatch",
                        params={"expected": "poe1", "detected": "poe2"},
                    )
                build_data = parse_poe2_build_planner_json(raw_text)
                effective_name = (
                    build_name
                    if build_name != "Imported Build"
                    else str(build_data.get("name") or build_name)
                )
                detected_game: GameId = "poe2"
                state = await asyncio.to_thread(
                    sessions.create_state_from_poe2_build,
                    build_data,
                    name=effective_name,
                    owner_hash=owner_hash,
                    owner_user_id=owner_uid,
                )
            else:
                detected_game, xml_text = await asyncio.to_thread(
                    decode_pob_input, raw_text, game=game_hint
                )
                await asyncio.to_thread(ensure_item_lines_intact, xml_text)
                state = await asyncio.to_thread(
                    sessions.create_state_from_xml,
                    xml_text,
                    game=detected_game,
                    name=build_name,
                    owner_hash=owner_hash,
                    owner_user_id=owner_uid,
                )
            feature = (
                "share_restore"
                if request.query_params.get("source") == "share"
                else "import"
            )
            request.state.usage_event = (feature, detected_game)
            # 가져오기 직후 아이템 드랍·주무기 누락·스킬 비활성 이상 여부를 조용히 감지해 기록한다.
            try:
                sid = state.get("sessionId")
                saved_xml = (
                    await asyncio.to_thread(sessions.get_session_xml_if_loaded, sid)
                    if isinstance(sid, str)
                    else None
                )
                anomalies = await asyncio.to_thread(
                    detect_import_anomalies,
                    raw_xml=xml_text,
                    saved_xml=saved_xml,
                    state=state,
                    source_provider=source_provider,
                )
                for anomaly in anomalies:
                    await asyncio.to_thread(
                        analytics.record_error_log,
                        level="warn",
                        category="import_anomaly",
                        code=anomaly["code"],
                        status_code=201,
                        method="POST",
                        path="/api/sessions/import",
                        game=detected_game,
                        feature=feature,
                        country=limits.country(request),
                        mobile=is_mobile_request(request),
                        session_id=sid if isinstance(sid, str) else None,
                        message=anomaly["message"],
                        detail=anomaly.get("detail"),
                    )
            except Exception:
                _LOG.exception("Could not persist import anomaly log")
            response = JSONResponse(
                state,
                status_code=201,
                headers={
                    "X-PoB-Session-Access": "owner",
                    "X-PoB-Session-Scope": "account" if owner_uid else "guest",
                    "Cache-Control": "no-store",
                },
            )
            return _attach_owner_cookie(response, request, owner_token)
        except UserBuildLimitExceeded as exc:
            _set_error_log(
                request,
                category="client_error",
                level="warn",
                code="user_build_limit_reached",
                message="사용자 빌드 저장 한도에 도달했습니다",
                feature="import",
                detail={"sourceProvider": source_provider} if source_provider else None,
            )
            return _build_limit_response(exc)
        except _ImportBodyTooLarge as exc:
            return _exception_error_response(
                WebInputTooLarge(exc.message), request=request, feature="import"
            )
        except MultiPartException:
            return _exception_error_response(
                WebInputError(
                    "가져오기 파일 요청 형식이 올바르지 않습니다",
                    code="invalid_build_file",
                ),
                request=request,
                feature="import",
            )
        except (WebInputError, EngineError, KeyError, ValueError) as exc:
            return _exception_error_response(
                exc,
                request=request,
                feature="import",
                detail={"sourceProvider": source_provider} if source_provider else None,
            )

    async def new_session_ep(request: Request) -> JSONResponse:
        if limited := limits.check(request, "new"):
            return limited
        try:
            body = await read_json_body(request, allow_empty=True)
            if not isinstance(body, dict):
                raise WebInputError("새 빌드 요청 본문은 JSON 객체여야 합니다")
            game = _parse_game(body.get("game", "poe1"), allow_auto=False)
            default_class = "Sorceress" if game == "poe2" else "Scion"
            raw_main = body.get("mainSkill")
            owner_token, owner_hash = _ensure_owner_cookie(request)
            current_user = await auth.resolve_user(request)
            owner_uid = current_user.user_id if current_user is not None else None
            state = await asyncio.to_thread(
                sessions.create_new_state,
                game=game,  # type: ignore[arg-type]
                class_name=str(body.get("className") or default_class),
                ascendancy=str(body.get("ascendancy", "None")),
                level=int(body.get("level", 90)),
                main_skill=dict(raw_main) if isinstance(raw_main, dict) else None,
                other_skills=list(body.get("otherSkills") or []),
                bloodline=body.get("bloodline"),
                name=str(body.get("name") or f"New {game.upper()} Build"),
                owner_hash=owner_hash,
                owner_user_id=owner_uid,
            )
            request.state.usage_event = ("new", game)
            response = JSONResponse(
                state,
                status_code=201,
                headers={
                    "X-PoB-Session-Access": "owner",
                    "X-PoB-Session-Scope": "account" if owner_uid else "guest",
                    "Cache-Control": "no-store",
                },
            )
            return _attach_owner_cookie(response, request, owner_token)
        except UserBuildLimitExceeded as exc:
            return _build_limit_response(exc)
        except (WebInputError, EngineError, KeyError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def get_session_ep(request: Request) -> Response:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            blob = await asyncio.to_thread(sessions.get_session_state_blob, session)
            if request.query_params.get("source") == "share":
                request.state.usage_event = ("share_restore", session.game)
            response = _encoded_json_response(
                request,
                raw=blob.raw,
                gzipped=blob.gzipped,
                cache_control="no-store",
            )
            access, scope = _session_access_headers(session, request)
            response.headers["X-PoB-Session-Access"] = access
            response.headers["X-PoB-Session-Scope"] = scope
            existing_vary = response.headers.get("Vary")
            if existing_vary and "cookie" not in existing_vary.lower():
                response.headers["Vary"] = f"{existing_vary}, Cookie"
            elif not existing_vary:
                response.headers["Vary"] = "Cookie"
            return response
        except KeyError:
            return _session_not_found_response(request)
        except EngineError as exc:
            return _exception_error_response(exc, 400, request=request)

    async def fork_session_ep(request: Request) -> JSONResponse:
        if limited := limits.check(request, "import"):
            return limited
        try:
            source = await asyncio.to_thread(
                sessions.get, request.path_params["sid"], touch=False
            )
            owner_token, owner_hash = _ensure_owner_cookie(request)
            current_user = await auth.resolve_user(request)
            owner_uid = current_user.user_id if current_user is not None else None
            state = await asyncio.to_thread(
                sessions.fork_session_state,
                source,
                owner_hash=owner_hash,
                owner_user_id=owner_uid,
            )
            response = JSONResponse(
                state,
                status_code=201,
                headers={
                    "X-PoB-Session-Access": "owner",
                    "X-PoB-Session-Scope": "account" if owner_uid else "guest",
                    "Cache-Control": "no-store",
                },
            )
            return _attach_owner_cookie(response, request, owner_token)
        except UserBuildLimitExceeded as exc:
            return _build_limit_response(exc)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def delete_session_ep(request: Request) -> JSONResponse:
        sid = request.path_params["sid"]
        exists, owner_hash, owner_uid = await asyncio.to_thread(
            sessions.get_ownership, sid
        )
        if not exists:
            return _session_not_found_response(request)
        if owner_uid is not None:
            current_user = await auth.resolve_user(request)
            if current_user is None or not secrets.compare_digest(
                owner_uid, current_user.user_id
            ):
                return _read_only_response()
        else:
            requester_hash = _hash_owner_token(_request_owner_token(request))
            if (
                not owner_hash
                or not requester_hash
                or not secrets.compare_digest(owner_hash, requester_hash)
            ):
                return _read_only_response()
        closed = await asyncio.to_thread(sessions.close_session, sid)
        if not closed:
            return _session_not_found_response(request)
        return JSONResponse({"deleted": True})

    async def list_my_builds_ep(request: Request) -> JSONResponse:
        current_user = await auth.resolve_user(request)
        if current_user is None:
            return _error_response("로그인이 필요합니다", 401, code="auth_required")
        builds = await asyncio.to_thread(
            sessions.list_user_builds, current_user.user_id
        )
        count, limit = await asyncio.to_thread(
            sessions.user_build_stats, current_user.user_id
        )
        return JSONResponse(
            {"builds": builds, "count": count, "limit": limit},
            headers={"Cache-Control": "no-store", "Vary": "Cookie"},
        )

    async def claim_session_ep(request: Request) -> JSONResponse:
        scheme = "https" if public_mode else limits.scheme(request)
        if not same_origin(request, scheme):
            return _error_response(
                "다른 출처에서는 빌드를 계정에 저장할 수 없습니다",
                403,
                code="origin_forbidden",
            )
        current_user = await auth.resolve_user(request)
        if current_user is None:
            return _error_response("로그인이 필요합니다", 401, code="auth_required")
        sid = request.path_params["sid"]
        requester_hash = _hash_owner_token(_request_owner_token(request))
        try:
            status = await asyncio.to_thread(
                sessions.claim_session,
                sid,
                owner_hash=requester_hash,
                user_id=current_user.user_id,
            )
        except UserBuildLimitExceeded as exc:
            return _build_limit_response(exc)
        if status == "not_found":
            return _session_not_found_response(request)
        if status == "forbidden":
            return _read_only_response()
        return JSONResponse(
            {"claimed": True, "status": status, "sessionId": sid},
            headers={
                "X-PoB-Session-Access": "owner",
                "X-PoB-Session-Scope": "account",
                "Cache-Control": "no-store",
            },
        )

    async def move_history_ep(
        request: Request, direction: HistoryDirection
    ) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await read_json_body(request, allow_empty=True)
            if not isinstance(body, dict):
                raise WebInputError("편집 기록 요청 본문은 JSON 객체여야 합니다")
            state = await asyncio.to_thread(
                sessions.move_history, session, direction, body.get("expectedRevision")
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def undo_ep(request: Request) -> JSONResponse:
        return await move_history_ep(request, "undo")

    async def redo_ep(request: Request) -> JSONResponse:
        return await move_history_ep(request, "redo")

    async def export_session_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])

            def _do() -> dict[str, Any]:
                build = session.checkpoint()
                safe_name = (
                    "".join(
                        ch if ch.isalnum() or ch in ("-", "_") else "_"
                        for ch in build.name
                    ).strip("_")
                    or "pob_build"
                )
                return {
                    "game": session.game,
                    "code": encode_build(build.xml),
                    "xml": build.xml,
                    "filename": f"{safe_name}.xml",
                }

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError:
            return _session_not_found_response(request)
        except EngineError as exc:
            return _exception_error_response(exc, 400, request=request)

    async def export_poe2_build_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            raw_lang = (request.query_params.get("lang") or "en").strip().lower()
            lang = raw_lang if raw_lang in ("ko", "en", "ja") else "en"
            result = await asyncio.to_thread(
                sessions.export_poe2_build, session, lang=lang
            )
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def get_session_tree_layout_ep(request: Request) -> Response:
        session: WebSession | None = None
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            inc_dyn = (
                request.query_params.get("include_dynamic", "false").lower() == "true"
            )
            blob = await asyncio.to_thread(
                sessions.get_session_tree_layout_blob, session, include_dynamic=inc_dyn
            )
            return _encoded_json_response(
                request,
                raw=blob.raw,
                gzipped=blob.gzipped,
                cache_control="no-store",
            )
        except KeyError:
            return _session_not_found_response(request)
        except EngineError as exc:
            return _exception_error_response(
                exc,
                400,
                request=request,
                game=session.game if session is not None else None,
                session_id=request.path_params.get("sid"),
            )

    async def patch_character_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)
            name = None
            allocate_node_id = body.get("allocateNodeId")
            if "allocateNodeId" in body:
                if type(allocate_node_id) is not int:
                    raise WebInputError(
                        "allocateNodeId는 패시브 노드의 정수 ID여야 합니다"
                    )
                if not {"className", "ascendancy", "bloodline"}.intersection(body):
                    raise WebInputError(
                        "전직 노드 선택에는 직업 또는 전직 변경이 필요합니다"
                    )
            if "name" in body:
                raw_name = body["name"]
                if (
                    not isinstance(raw_name, str)
                    or not raw_name.strip()
                    or any(ord(char) < 32 or ord(char) == 127 for char in raw_name)
                ):
                    raise WebInputError(
                        "빌드명은 비어 있지 않은 한 줄의 문자열이어야 합니다"
                    )
                name = raw_name.strip()
            active_weapon_set = _weapon_set_field(
                body, "activeWeaponSet", minimum=1, nullable=False
            )

            prev_active_weapon_set: int | None = None

            def apply(e: Engine) -> None:
                nonlocal prev_active_weapon_set
                if "className" in body or "ascendancy" in body or "bloodline" in body:
                    cur = e.summary()
                    next_class = str(body.get("className", cur["className"]))
                    if "ascendancy" in body:
                        next_asc = str(body["ascendancy"] or "None")
                    elif next_class != cur["className"]:
                        # 직업이 바뀌고 전직 미지정 시 이전 직업 전직이 남지 않도록 초기화
                        next_asc = "None"
                    else:
                        next_asc = str(cur.get("ascendClassName") or "None")
                    if "bloodline" in body:
                        next_bloodline = body["bloodline"] or "None"
                    elif e.profile.has_bloodline:
                        next_bloodline = cur.get("secondaryAscendClassName")
                    else:
                        next_bloodline = None
                    e.set_class(next_class, next_asc, next_bloodline)
                if "level" in body:
                    e.set_level(int(body["level"]))
                if active_weapon_set is not None:
                    prev_active_weapon_set = e.summary().get("activeWeaponSet")
                    e.set_weapon_set(active_weapon_set)
                if name is not None:
                    e.set_name(name)
                if allocate_node_id is not None:
                    e.allocate(allocate_node_id)

            state = await asyncio.to_thread(
                sessions.edit,
                session,
                "character.patch",
                apply,
                body.get("expectedRevision"),
            )
            if (
                active_weapon_set is not None
                and prev_active_weapon_set != active_weapon_set
            ):
                try:
                    slots = state.get("slots") if isinstance(state, dict) else None
                    if isinstance(slots, list):
                        slot_map = {
                            str(s.get("name")): s.get("item")
                            for s in slots
                            if isinstance(s, dict) and s.get("name")
                        }
                        summary_map = (
                            state.get("summary")
                            if isinstance(state.get("summary"), dict)
                            else {}
                        )
                        active_ws = (
                            summary_map.get("activeWeaponSet")
                            if type(summary_map.get("activeWeaponSet")) is int
                            else active_weapon_set
                        )
                        calc_ws = resolve_calculation_weapon_set(summary_map)
                        active_slot = main_hand_slot_for_weapon_set(active_ws)
                        calc_slot = main_hand_slot_for_weapon_set(calc_ws)
                        active_empty = (
                            active_slot in slot_map and slot_map[active_slot] is None
                        )
                        calc_empty = (
                            (calc_slot in slot_map and slot_map[calc_slot] is None)
                            if calc_slot in slot_map
                            else active_empty
                        )
                        equipped_cnt = sum(
                            1
                            for s in slots
                            if isinstance(s, dict)
                            and s.get("item") is not None
                            and s.get("kind") != "jewel"
                        )
                        has_other_w = any(
                            isinstance(s, dict)
                            and str(s.get("name", "")).startswith("Weapon")
                            and s.get("item") is not None
                            for s in slots
                        )
                        # 전환된 활성 세트와 실제 계산 세트의 주무기가 모두 비어 있을 때만
                        # 빈 주무기 반복 전환 이상으로 기록한다(active=1, calc=3 등 오탐 방지).
                        if (
                            active_empty
                            and calc_empty
                            and (equipped_cnt >= 5 or has_other_w)
                        ):
                            toggles = empty_weapon_swap_tracker.record_toggle(
                                session.session_id
                            )
                            if toggles is not None:
                                await asyncio.to_thread(
                                    analytics.record_error_log,
                                    level="warn",
                                    category="import_anomaly",
                                    code="weapon_swap_empty_weapon1",
                                    status_code=200,
                                    method="PATCH",
                                    path="/api/sessions/:sid/character",
                                    game=session.game,
                                    feature="weapon_set_toggle",
                                    country=limits.country(request),
                                    mobile=is_mobile_request(request),
                                    session_id=session.session_id,
                                    message=f"주무기({active_slot})가 빈 상태에서 무기 세트 반복 전환 감지",
                                    detail={
                                        "toggles": toggles,
                                        "activeWeaponSet": active_ws,
                                        "calculationWeaponSet": calc_ws,
                                        "equippedCount": equipped_cnt,
                                        "className": summary_map.get("className"),
                                        "ascendancy": summary_map.get(
                                            "ascendClassName"
                                        ),
                                    },
                                )
                except Exception:
                    _LOG.exception("Could not record empty weapon swap anomaly")
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def patch_preset_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)
            loadout = body.get("loadout")
            if loadout is not None and (
                not isinstance(loadout, str) or not loadout.strip()
            ):
                raise WebInputError("loadout은 비어 있지 않은 문자열이어야 합니다")
            fields = ("treeSpecId", "skillSetId", "itemSetId", "configSetId")
            for field in fields:
                value = body.get(field)
                if value is not None and (type(value) is not int or value < 1):
                    raise WebInputError(f"{field}는 1 이상의 정수여야 합니다")
            if loadout is None and all(body.get(field) is None for field in fields):
                raise WebInputError("전환할 프리셋 이름 또는 세트 ID를 지정하세요")
            state = await asyncio.to_thread(
                sessions.select_preset,
                session,
                loadout=loadout,
                tree_spec_id=body.get("treeSpecId"),
                skill_set_id=body.get("skillSetId"),
                item_set_id=body.get("itemSetId"),
                config_set_id=body.get("configSetId"),
                expected_revision=body.get("expectedRevision"),
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def manage_preset_ep(request: Request) -> JSONResponse:
        # 통합 프리셋(액트별 Loadout) 및 개별 탭 세트 생성·복제·이름 변경·삭제 엔드포인트
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)
            scope = body.get("scope")
            if scope not in ("loadout", "tree", "skill", "item", "config"):
                raise WebInputError(
                    "scope는 loadout, tree, skill, item, config 중 하나여야 합니다"
                )
            action = body.get("action")
            if action not in ("create", "duplicate", "rename", "delete"):
                raise WebInputError(
                    "action은 create, duplicate, rename, delete 중 하나여야 합니다"
                )
            name = body.get("name")
            if action in ("create", "duplicate", "rename"):
                if not isinstance(name, str) or not name.strip():
                    raise WebInputError("프리셋 이름을 입력하세요")
                cleaned_name = name.strip()
                if len(cleaned_name) > 60:
                    raise WebInputError("프리셋 이름은 60자 이내로 입력하세요")
                name = cleaned_name
            elif name is not None and not isinstance(name, str):
                raise WebInputError("name은 문자열이어야 합니다")

            target_id = body.get("targetId")
            if target_id is not None and (type(target_id) is not int or target_id < 1):
                raise WebInputError("targetId는 1 이상의 정수여야 합니다")

            target_loadout = body.get("targetLoadout")
            if target_loadout is not None and (
                not isinstance(target_loadout, str) or not target_loadout.strip()
            ):
                raise WebInputError(
                    "targetLoadout은 비어 있지 않은 문자열이어야 합니다"
                )

            keep_class = body.get("keepClass", True)
            if not isinstance(keep_class, bool):
                raise WebInputError("keepClass는 불리언이어야 합니다")
            activate = body.get("activate", True)
            if not isinstance(activate, bool):
                raise WebInputError("activate는 불리언이어야 합니다")

            state = await asyncio.to_thread(
                sessions.manage_preset,
                session,
                scope=scope,
                action=action,
                name=name,
                target_id=target_id,
                target_loadout=target_loadout,
                keep_class=keep_class,
                activate=activate,
                expected_revision=body.get("expectedRevision"),
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def node_delta_ep(request: Request) -> Response:
        if await request.is_disconnected():
            return Response(status_code=499)
        try:
            session = await asyncio.to_thread(
                sessions.get, request.path_params["sid"], touch=False
            )
        except KeyError:
            return _session_not_found_response(request)
        try:
            query = request.query_params
            node_id = int(query.get("nodeId", ""))
            attribute = query.get("attribute")
            if attribute is not None and not _is_valid_attribute_name(attribute):
                raise WebInputError("attribute가 올바르지 않습니다")
            raw_mode = query.get("weaponSet")
            if raw_mode not in (None, "0", "1", "2", "3"):
                raise WebInputError("weaponSet은 0, 1, 2, 3 중 하나여야 합니다")
            raw_effect = query.get("masteryEffect")
            mastery_effect = int(raw_effect) if raw_effect is not None else None
            raw_variant = query.get("variantEffect")
            variant_effect = int(raw_variant) if raw_variant is not None else None

            if await request.is_disconnected():
                return Response(status_code=499)
            result = await asyncio.to_thread(
                node_delta,
                sessions,
                session,
                node_id,
                attribute=attribute,
                weapon_set=int(raw_mode) if raw_mode is not None else None,
                mastery_effect=mastery_effect,
                variant_effect=variant_effect,
            )
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except (EngineError, ValueError) as exc:
            if _is_worker_capacity_error(exc):
                request.state.analytics_hover_busy = True
            return _exception_error_response(
                exc, request=request, game=session.game, session_id=session.session_id
            )

    async def allocate_node_ep(request: Request) -> JSONResponse:
        session: WebSession | None = None
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)
            weapon_set = _weapon_set_field(body, "weaponSet", minimum=0, nullable=True)

            def apply(engine: Engine) -> None:
                engine.allocate(
                    int(body["nodeId"]),
                    mastery_effect=(
                        int(body["masteryEffect"])
                        if body.get("masteryEffect") is not None
                        else None
                    ),
                    variant_effect=(
                        int(body["variantEffect"])
                        if body.get("variantEffect") is not None
                        else None
                    ),
                    attribute=body.get("attribute"),
                    attribute_index=(
                        int(body["attributeIndex"])
                        if body.get("attributeIndex") is not None
                        else None
                    ),
                    weapon_set=weapon_set,
                )

            state = await asyncio.to_thread(
                sessions.edit,
                session,
                "tree.allocate",
                apply,
                body.get("expectedRevision"),
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(
                exc,
                400,
                request=request,
                game=session.game if session is not None else None,
                session_id=request.path_params.get("sid"),
            )

    async def tree_batch_ep(request: Request) -> JSONResponse:
        try:
            revision, ops = _tree_batch_body(await read_json_body(request))
        except JsonBodyError as exc:
            if exc.status_code != 400:
                raise
            return _exception_error_response(
                EngineCommandError("invalid_argument", str(exc.detail), {}),
                request=request,
            )
        except EngineCommandError as exc:
            return _exception_error_response(exc, request=request)
        try:
            session = await asyncio.to_thread(
                sessions.get, request.path_params["sid"], touch=False
            )
            if denied := _require_session_owner(request, session):
                return denied
        except KeyError:
            return _session_not_found_response(request)

        def apply(engine: Engine) -> None:
            engine.apply_tree_batch(ops)

        try:
            state = await asyncio.to_thread(
                sessions.edit, session, "tree.batch", apply, revision
            )
        except EngineError as exc:
            return _exception_error_response(
                exc, request=request, game=session.game, session_id=session.session_id
            )
        return JSONResponse(state)

    async def deallocate_node_ep(request: Request) -> JSONResponse:
        session: WebSession | None = None
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)

            def apply(engine: Engine) -> None:
                engine.deallocate(int(body["nodeId"]))

            state = await asyncio.to_thread(
                sessions.edit,
                session,
                "tree.deallocate",
                apply,
                body.get("expectedRevision"),
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(
                exc,
                400,
                request=request,
                game=session.game if session is not None else None,
                session_id=request.path_params.get("sid"),
            )

    async def update_skills_ep(request: Request) -> JSONResponse:
        session: WebSession | None = None
        safe_detail: dict[str, Any] = {"op": "skills.update"}
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)
            if isinstance(body.get("groups"), list):
                safe_detail["groupCount"] = len(body["groups"])
            if isinstance(body.get("mainSocketGroup"), int):
                safe_detail["mainSocketGroup"] = body["mainSocketGroup"]

            def apply(engine: Engine) -> None:
                if "groups" in body:
                    engine.set_skills(body["groups"])
                if "mainSocketGroup" in body:
                    engine.select_skill_group(int(body["mainSocketGroup"]))

            state = await asyncio.to_thread(
                sessions.edit,
                session,
                "skills.update",
                apply,
                body.get("expectedRevision"),
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(
                exc,
                400,
                request=request,
                game=session.game if session is not None else None,
                session_id=request.path_params.get("sid"),
                detail=safe_detail,
            )

    async def gem_tooltip_ep(request: Request) -> JSONResponse:
        session: WebSession | None = None
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            query = request.query_params
            name = query.get("name", "").strip()
            if not name:
                raise WebInputError("젬 이름이 필요합니다")
            level_text, quality_text = query.get("level"), query.get("quality")
            level = int(level_text) if level_text is not None else None
            quality = int(quality_text) if quality_text is not None else None
            kind = query.get("support")
            if kind not in (None, "0", "1"):
                raise WebInputError("support는 0 또는 1이어야 합니다")

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    tooltip = engine.gem_tooltip(
                        name,
                        level=level,
                        quality=quality,
                        support=kind == "1" if kind is not None else None,
                    )
                return _clean_json(
                    {
                        "tooltip": tooltip,
                        "iconUrl": artwork.gem_icon_url(session.game, tooltip),
                    }
                )

            return JSONResponse(
                await asyncio.to_thread(_do), headers={"Cache-Control": "no-store"}
            )
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(
                exc,
                400,
                request=request,
                game=session.game if session is not None else None,
                session_id=request.path_params.get("sid"),
            )

    async def compatible_supports_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            group = request.path_params["group"]
            replacement = request.query_params.get("replaceIndex")
            replace_index = int(replacement) if replacement is not None else None

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    result = engine.compatible_supports(
                        group, replace_index=replace_index
                    )
                for row in result["supports"]:
                    row["iconUrl"] = artwork.gem_icon_url(session.game, row)
                for row in result.get("compatibleActives") or ():
                    row["iconUrl"] = artwork.gem_icon_url(session.game, row)
                return _clean_json(result)

            return JSONResponse(
                await asyncio.to_thread(_do), headers={"Cache-Control": "no-store"}
            )
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def patch_gem_ep(request: Request) -> JSONResponse:
        session: WebSession | None = None
        safe_detail: dict[str, Any] = {"op": "skills.gem"}
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)
            if isinstance(body.get("group"), int):
                safe_detail["group"] = body["group"]
            if isinstance(body.get("index"), int):
                safe_detail["index"] = body["index"]
            if not {"group", "index"} <= body.keys():
                raise WebInputError("젬 편집 요청에는 group과 index가 필요합니다")

            def apply(engine: Engine) -> None:
                support_flag = body.get("support")
                if support_flag is not None and not isinstance(support_flag, bool):
                    raise WebInputError("support는 불리언이어야 합니다")
                engine.patch_gem(
                    body["group"],
                    body["index"],
                    body.get("name", ...),
                    level=body.get("level"),
                    quality=body.get("quality"),
                    enabled=body.get("enabled"),
                    count=body.get("count"),
                    skill_part=body.get("skillPart"),
                    support=support_flag,
                )

            state = await asyncio.to_thread(
                sessions.edit,
                session,
                "skills.gem",
                apply,
                body.get("expectedRevision"),
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(
                exc,
                400,
                request=request,
                game=session.game if session is not None else None,
                session_id=request.path_params.get("sid"),
                detail=safe_detail,
            )

    async def set_group_weapon_sets_ep(request: Request) -> JSONResponse:
        """PoE 2 스킬 그룹 하나를 무기 세트에 지정한다.

        PoE 1, 열리지 않은 세트 III, 장비가 정한 지정은 엔진이 거절한다(400).
        """
        session: WebSession | None = None
        safe_detail: dict[str, Any] = {
            "op": "skills.weaponSets",
            "group": request.path_params.get("group"),
        }
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)
            group = request.path_params["group"]
            weapon_sets = _group_weapon_sets_body(body)

            def apply(engine: Engine) -> None:
                # 엔진이 돌려주는 그룹 목록은 스냅숏의 skills에 이미 들어 있다.
                engine.set_group_weapon_sets(group, weapon_sets)

            state = await asyncio.to_thread(
                sessions.edit,
                session,
                "skills.weaponSets",
                apply,
                body.get("expectedRevision"),
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(
                exc,
                400,
                request=request,
                game=session.game if session is not None else None,
                session_id=request.path_params.get("sid"),
                detail=safe_detail,
            )

    async def get_slot_detail_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            slot = request.path_params["slot"]

            return JSONResponse(
                await asyncio.to_thread(sessions.slot_detail, session, slot)
            )
        except KeyError:
            return _session_not_found_response(request)
        except EngineError as exc:
            return _exception_error_response(exc, 400, request=request)

    async def get_slot_bases_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            slot = request.path_params["slot"]

            return JSONResponse(
                await asyncio.to_thread(sessions.slot_bases, session, slot)
            )
        except KeyError:
            return _session_not_found_response(request)
        except EngineError as exc:
            return _exception_error_response(exc, 400, request=request)

    async def get_unique_item_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])

            def read() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    item = engine.unique(
                        request.path_params["title"],
                        base_name=request.query_params.get("baseName"),
                    )
                sessions.add_item_icons(session.game, (item,))
                return {"item": _clean_json(item)}

            return JSONResponse(await asyncio.to_thread(read))
        except KeyError:
            return _session_not_found_response(request)
        except EngineCommandError as exc:
            return _exception_error_response(
                exc, 404 if exc.code == "invalid_argument" else 400, request=request
            )
        except EngineError as exc:
            return _exception_error_response(exc, 400, request=request)

    async def resolve_item_icon_ep(request: Request) -> JSONResponse:
        try:
            game = _parse_game(request.path_params["game"])
        except WebInputError as exc:
            return _error_response(str(exc))
        query = request.query_params
        fields = {"name", "base", "rarity", "kind"}
        if set(query) - fields or len(query.multi_items()) != len(query):
            return _error_response("아이콘 조회 필드가 중복되거나 지원되지 않습니다")
        if any(len(v) > 128 or not v.isprintable() for v in query.values()):
            return _error_response(
                "아이콘 조회에는 128자 이내의 한 줄만 입력할 수 있습니다"
            )
        rarity = query.get("rarity", "").lower()
        kind = query.get("kind", "").lower()

        def resolve() -> str | None:
            if rarity and rarity not in (
                "normal",
                "magic",
                "rare",
                "unique",
                "currency",
                "gem",
            ):
                return None
            if kind and kind not in (
                "unique",
                "equipment",
                "currency",
                "rune",
                "soul_core",
                "gem",
            ):
                return None
            base = canonical_item_name(game, query.get("base", ""), bundle)
            # Rare titles are random and cannot identify the underlying artwork.
            name = (
                None
                if rarity == "rare"
                else canonical_item_name(game, query.get("name", ""), bundle)
            )
            if not (name or base):
                return None
            if kind == "gem" or rarity == "gem":
                return artwork.gem_icon_url(game, {"name": name or base})
            if kind in ("rune", "soul_core", "currency") or rarity == "currency":
                if icon := artwork.rune_icon_url(game, name or base):
                    return icon
            # With only a name, ItemAssets can try the unique title before the base.
            try_unique = kind == "unique" or not (kind or rarity)
            return artwork.icon_url(
                game,
                {
                    "name": name,
                    "title": name,
                    "baseName": base,
                    "rarity": "UNIQUE" if try_unique else rarity.upper(),
                },
            )

        try:
            icon_url = await asyncio.to_thread(resolve)
        except I18nBundleError:
            return _error_response("한글 아이템 사전을 불러오지 못했습니다", 503)
        return JSONResponse(
            {"iconUrl": icon_url},
            headers={"Cache-Control": ITEM_ICON_LOOKUP_CACHE_CONTROL},
        )

    async def get_item_image_ep(request: Request) -> Response:
        game = request.path_params["game"]
        if game not in ("poe1", "poe2"):
            return _error_response("game은 poe1 또는 poe2여야 합니다")
        try:
            file = await asyncio.to_thread(
                artwork.get_image, game, request.path_params["rel_path"]
            )
        except InvalidItemAssetPath as exc:
            return _error_response(str(exc), 400)
        except ItemAssetNotFound as exc:
            return _error_response(str(exc), 404)
        except ItemAssetUnavailable as exc:
            return _error_response(str(exc), 502)
        return FileResponse(
            file,
            media_type="image/webp",
            headers={
                "Cache-Control": "public, max-age=604800",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def item_change(change: dict[str, Any]) -> dict[str, Any]:
        return {
            "itemChange": {
                "slot": change["name"],
                "allocated": change["allocatedNodeIds"],
                "deallocated": change["deallocated"],
                "displaced": change["displaced"],
            }
        }

    def _comparison_actor(request: Request) -> str | None:
        return _requester_user_id(request) or _hash_owner_token(
            _request_owner_token(request)
        )

    def _comparison_busy() -> JSONResponse:
        return JSONResponse(
            {
                "code": "compare_busy",
                "error": "잠시 후 다시 비교해 주세요",
                "retryAfter": 1,
            },
            status_code=429,
            headers={"Retry-After": "1"},
        )

    def _run_comparison(
        request: Request,
        spec: _ItemComparison,
        *,
        multiple: bool,
        grant: OverlayGrant | None,
    ) -> JSONResponse:
        actor: str | None
        if grant:
            sid = grant.selected_session_id
            actor = grant.device.user.user_id
        else:
            sid = request.path_params["sid"]
            actor = _comparison_actor(request)
        with comparisons.admit(sid, limits.peer(request), actor) as admitted:
            if not admitted:
                return _comparison_busy()
            session = sessions.get(sid)
            if grant:
                overlay.revalidate(grant)
            normalization = clipboard.normalize(session.game, spec.raw)
            rune_lines = normalization.pop("runeLines", ())
            feature = (
                "overlay_compare"
                if grant
                else ("item_compare_slots" if multiple else "item_compare")
            )
            if blocked := _normalization_error(normalization):
                _set_error_log(
                    request,
                    category="item_error",
                    level="warn",
                    code="item_normalization_blocked",
                    message="해석할 수 없는 아이템 정보가 있습니다",
                    game=session.game,
                    feature=feature,
                    session_id=None if grant else sid,
                    original_raw=spec.raw,
                    normalization=normalization,
                    detail=_normalization_log_detail(
                        normalization,
                        slot=spec.slots[0] if not grant and spec.slots else None,
                    ),
                )
                return blocked
            request.state.usage_event = (feature, session.game)
            normalized = normalization["normalizedRaw"]
            try:
                if multiple:
                    result = sessions.compare_item_slots(
                        session,
                        normalized,
                        expected_revision=spec.expected_revision,
                        slots=spec.slots,
                        max_slots=spec.max_slots,
                        no_input_cache=spec.no_input_cache,
                        rune_lines=rune_lines,
                        revalidate=partial(overlay.revalidate, grant) if grant else None,
                    )
                else:
                    result = sessions.compare_item(
                        session,
                        normalized,
                        spec.slots[0] if spec.slots else None,
                        no_input_cache=True,
                        rune_lines=rune_lines,
                    )
            except (EngineError, WebInputError) as exc:
                # 세션 접근이 확인된 뒤의 비교 오류에만 원본 아이템을 연결한다.
                return _exception_error_response(
                    exc,
                    request=request,
                    feature=feature,
                    game=session.game,
                    session_id=None if grant else sid,
                    delegated=grant is not None,
                    original_raw=spec.raw,
                    normalization=normalization,
                )
            if multiple:
                if grant:
                    overlay.revalidate(grant)
                _mark_unsupported_lines(
                    normalization, result.pop("unsupportedLines", [])
                )
                result["normalization"] = normalization
            else:
                _mark_unsupported_lines(
                    normalization, result["item"]["unsupportedLines"]
                )
                if normalization["status"] == "partial":
                    result["normalization"] = normalization
            return JSONResponse(result)

    async def _compare_request(
        request: Request, *, multiple: bool, delegated: bool = False
    ) -> JSONResponse:
        if limited := limits.check(request, "compare"):
            return limited
        compare_feature = (
            "overlay_compare"
            if delegated
            else ("item_compare_slots" if multiple else "item_compare")
        )
        try:
            grant = (
                await asyncio.to_thread(overlay.authorize, request)
                if delegated
                else None
            )
            body = await read_json_body(request, limit=_MAX_COMPARE_BODY_BYTES)
            spec = _comparison_request(body, multiple=multiple)
            if delegated and (spec.slots is not None or not spec.no_input_cache):
                raise WebInputError(
                    "오버레이는 자동 슬롯 선택과 비저장 비교만 지원합니다"
                )
            response = await asyncio.to_thread(
                _run_comparison, request, spec, multiple=multiple, grant=grant
            )
        except KeyError:
            if delegated:
                raise OverlayError(
                    "build_unavailable", "빌드를 사용할 수 없습니다", 403
                ) from None
            response = _session_not_found_response(request)
        except HistoryConflict as exc:
            _set_error_log(
                request,
                category="client_error",
                level="warn",
                code=exc.code,
                message="빌드 리비전이 변경되었습니다" if delegated else str(exc),
                feature=compare_feature,
                session_id=None if delegated else request.path_params.get("sid"),
            )
            response = _error_response(str(exc), 409, code=exc.code)
        except (EngineError, ValueError, DbUnavailableError) as exc:
            if (
                delegated
                and isinstance(exc, ValueError)
                and not isinstance(exc, (WebInputError, I18nBundleError))
            ):
                raise OverlayError(
                    "comparison_failed", "빌드를 비교할 수 없습니다", 400
                ) from None
            response = _exception_error_response(
                exc,
                request=request,
                feature=compare_feature,
                session_id=None if delegated else request.path_params.get("sid"),
                delegated=delegated,
            )
        response.headers["Cache-Control"] = "no-store"
        return response

    async def compare_item_ep(request: Request) -> JSONResponse:
        return await _compare_request(request, multiple=False)

    async def compare_slots_ep(request: Request) -> JSONResponse:
        return await _compare_request(request, multiple=True)

    async def overlay_compare_ep(request: Request) -> JSONResponse:
        return await _compare_request(request, multiple=True, delegated=True)

    async def _craft_read(request: Request, *, preview: bool) -> JSONResponse:
        if limited := limits.check(request, "compare"):
            return limited
        sid = request.path_params["sid"]
        feature = "item_craft_preview" if preview else "item_craft_affixes"

        def read() -> JSONResponse:
            # Keep admission on the worker thread, even when the HTTP client cancels.
            with comparisons.admit(
                sid, limits.peer(request), _comparison_actor(request)
            ) as admitted:
                if not admitted:
                    return _comparison_busy()
                session = sessions.get(sid)
                if preview:
                    result = sessions.compare_item(
                        session,
                        slot=slot,
                        craft=craft,
                        expected_revision=revision,
                        no_input_cache=True,
                    )
                else:
                    result = sessions.craft_affixes(
                        session, slot, craft, expected_revision=revision
                    )
                return JSONResponse(result)

        try:
            body = await read_json_body(request, limit=_MAX_COMPARE_BODY_BYTES)
            slot, craft, revision = _craft_request(body)
            response = await asyncio.to_thread(read)
        except JsonBodyError as exc:
            response = _error_response(
                str(exc.detail), exc.status_code, code="invalid_json_body"
            )
        except WebInputError as exc:
            response = _error_response(str(exc), code="invalid_argument")
        except KeyError:
            response = _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            response = _exception_error_response(exc, request=request, feature=feature)
        response.headers["Cache-Control"] = "no-store"
        return response

    async def craft_affixes_ep(request: Request) -> JSONResponse:
        return await _craft_read(request, preview=False)

    async def craft_preview_ep(request: Request) -> JSONResponse:
        return await _craft_read(request, preview=True)

    async def equip_item_ep(request: Request) -> JSONResponse:
        session: WebSession | None = None
        slot: str | None = None
        original_raw: str | None = None
        normalization: dict[str, Any] | None = None
        is_craft = False
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)
            is_craft = body.get("craft") is not None
            if is_craft:
                _validate_craft(body["craft"], workbench=False)
            if not isinstance(body.get("slot"), str):
                raise WebInputError("장착할 슬롯의 이름이 필요합니다")
            slot = body["slot"]
            rune_sockets = body.get("runeSockets")
            if rune_sockets is not None and (
                type(rune_sockets) is not int or rune_sockets < 0
            ):
                raise WebInputError("runeSockets는 0 이상의 정수여야 합니다")
            runes_arg = body.get("runes")
            if runes_arg is not None and (
                not isinstance(runes_arg, list)
                or len(runes_arg) > 16
                or not all(isinstance(r, str) for r in runes_arg)
            ):
                raise WebInputError("runes는 문자열 배열이어야 합니다")
            alt_variants_arg = body.get("altVariants")
            if alt_variants_arg is not None and (
                not isinstance(alt_variants_arg, list)
                or len(alt_variants_arg) > 16
                or not all(isinstance(v, str) for v in alt_variants_arg)
            ):
                raise WebInputError("altVariants는 문자열 배열이어야 합니다")
            variant_groups_arg = body.get("variantGroups")
            if variant_groups_arg is not None and (
                not isinstance(variant_groups_arg, dict)
                or len(variant_groups_arg) > 16
                or not all(
                    isinstance(k, str) and type(v) is int
                    for k, v in variant_groups_arg.items()
                )
            ):
                raise WebInputError("variantGroups는 문자열 키와 정수 값 객체여야 합니다")
            for str_key in ("unique", "baseName", "variant", "anoint"):
                str_val = body.get(str_key)
                if str_val is not None and not isinstance(str_val, str):
                    raise WebInputError(f"{str_key}는 문자열이어야 합니다")
            flask_active_arg = body.get("flaskActive")
            if flask_active_arg is not None and type(flask_active_arg) is not bool:
                raise WebInputError("flaskActive는 불리언이어야 합니다")
            mod_rolls = _validate_mod_rolls(body.get("modRolls"))
            submitted_raw = body.get("raw")
            rune_lines: Sequence[str] = ()
            if isinstance(submitted_raw, str):
                _validate_item_text(submitted_raw)
                original_raw = submitted_raw
                normalization = await asyncio.to_thread(
                    clipboard.normalize, session.game, submitted_raw
                )
                rune_lines = normalization.pop("runeLines", ())
                if blocked := _normalization_error(normalization):
                    _set_error_log(
                        request,
                        category="item_error",
                        level="warn",
                        code="item_normalization_blocked",
                        message="해석할 수 없는 아이템 정보가 있습니다",
                        game=session.game,
                        feature="item_equip",
                        session_id=session.session_id,
                        detail=_normalization_log_detail(normalization, slot=slot),
                        original_raw=original_raw,
                        normalization=normalization,
                    )
                    return blocked
                submitted_raw = normalization["normalizedRaw"]

            def apply(engine: Engine) -> dict[str, Any]:
                raw = submitted_raw
                if raw is not None and rune_lines:
                    preview = engine.preview_item(
                        raw, slot, no_input_cache=True, for_equip=True
                    )
                    verify_clipboard_runes(rune_lines, preview["item"])
                anoint = body.get("anoint")
                if anoint is not None and all(
                    body.get(key) is None for key in ("raw", "unique", "craft")
                ):
                    if (
                        slot != "Amulet"
                        or not isinstance(anoint, str)
                        or not anoint.strip()
                    ):
                        raise WebInputError(
                            "현재 목걸이에 적용할 성유 노드 이름이 필요합니다"
                        )
                    item = engine.get_item(slot).get("item")
                    if not item or not item["anointable"]:
                        raise WebInputError("성유를 적용할 수 있는 목걸이를 장착하세요")
                    raw = item["raw"]
                change = engine.equip(
                    slot,
                    raw=raw,
                    unique=body.get("unique"),
                    unique_base=body.get("baseName"),
                    variant=body.get("variant"),
                    alt_variants=body.get("altVariants"),
                    variant_groups=body.get("variantGroups"),
                    craft=body.get("craft"),
                    anoint=anoint,
                    mod_rolls=mod_rolls,
                    runes=body.get("runes"),
                    rune_sockets=rune_sockets,
                    flask_active=body.get("flaskActive"),
                )
                return item_change(change)

            state = await asyncio.to_thread(
                sessions.edit,
                session,
                "items.equip",
                apply,
                body.get("expectedRevision"),
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError, DbUnavailableError) as exc:
            if is_craft and isinstance(exc, WebInputError):
                _set_error_log(
                    request,
                    category="client_error",
                    level="warn",
                    code="invalid_argument",
                    message=exc.public_message,
                    game=session.game if session is not None else None,
                    feature="item_equip",
                    session_id=request.path_params.get("sid"),
                )
                return _error_response(exc.public_message, code="invalid_argument")
            return _exception_error_response(
                exc,
                request=request,
                game=session.game if session is not None else None,
                feature="item_equip",
                session_id=request.path_params.get("sid"),
                original_raw=original_raw,
                normalization=normalization,
                detail=_item_slot_log_detail(slot)
                if isinstance(exc, EngineCommandError)
                and exc.code in {"invalid_slot", "invalid_item"}
                else None,
            )

    async def unequip_item_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)

            def apply(engine: Engine) -> dict[str, Any]:
                change = engine.unequip(str(body["slot"]))
                return item_change(change)

            state = await asyncio.to_thread(
                sessions.edit,
                session,
                "items.unequip",
                apply,
                body.get("expectedRevision"),
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def set_flask_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)
            active = body.get("active")
            if not isinstance(active, bool):
                raise WebInputError("플라스크 활성 상태는 true 또는 false여야 합니다")

            def apply(engine: Engine) -> None:
                engine.set_flask_active(str(body["slot"]), active)

            state = await asyncio.to_thread(
                sessions.edit,
                session,
                "items.flask",
                apply,
                body.get("expectedRevision"),
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def get_character_runes_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            return JSONResponse(
                await asyncio.to_thread(sessions.character_runes, session, choices=True)
            )
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def set_character_rune_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)
            slot_name = body.get("slot")
            if not isinstance(slot_name, str) or not slot_name.strip():
                raise WebInputError("문신 룬 슬롯 이름(slot)이 필요합니다")
            raw_rune = body.get("rune")
            if raw_rune is not None and not isinstance(raw_rune, str):
                raise WebInputError("rune은 룬 이름 문자열 또는 null이어야 합니다")
            rune_name = raw_rune.strip() if isinstance(raw_rune, str) else None
            if rune_name == "":
                rune_name = None

            def apply(engine: Engine) -> None:
                engine.set_character_rune(slot_name.strip(), rune_name)

            state = await asyncio.to_thread(
                sessions.edit,
                session,
                "items.character_rune",
                apply,
                body.get("expectedRevision"),
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def update_config_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            if denied := _require_session_owner(request, session):
                return denied
            body = await _edit_body(request)
            values = body.get("values")
            if values is not None and not isinstance(values, dict):
                raise WebInputError("values는 전투 설정 옵션의 JSON 객체여야 합니다")
            preset = body.get("preset")
            if preset is not None and not isinstance(preset, str):
                raise WebInputError("preset은 전투 설정 프리셋 이름이어야 합니다")

            def apply(engine: Engine) -> None:
                patch = combat_preset(engine, preset) if preset is not None else {}
                engine.set_config(
                    {**patch, **(values or {})},
                    custom_mods=body.get("customMods"),
                    custom_mods_blocks=body.get("customModsBlocks"),
                    line_numbers=True,
                )

            state = await asyncio.to_thread(
                sessions.edit,
                session,
                "config.update",
                apply,
                body.get("expectedRevision"),
            )
            return JSONResponse(state)
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def validate_custom_mods_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            body = await read_json_body(request)
            if not isinstance(body, dict):
                raise WebInputError("커스텀 모드 검증 본문은 JSON 객체여야 합니다")

            def validate() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    return engine.validate_custom_mods(
                        custom_mods=body.get("customMods"),
                        custom_mods_blocks=body.get("customModsBlocks"),
                    )

            result = await asyncio.to_thread(validate)
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def config_tooltip_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])

            def tooltip() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    return engine.config_tooltip(request.path_params["option_id"])

            result = await asyncio.to_thread(tooltip)
            if isinstance(result.get("tooltip"), str):
                result["tooltipKo"] = korean_config_tooltip(result["tooltip"])
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        except KeyError:
            return _session_not_found_response(request)
        except EngineCommandError as exc:
            return _exception_error_response(
                exc, 404 if exc.code == "invalid_argument" else 400, request=request
            )
        except EngineError as exc:
            return _exception_error_response(exc, 400, request=request)

    async def diagnose_ep(request: Request) -> JSONResponse:
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])

            def _do() -> dict[str, Any]:
                with sessions.use_engine(session) as engine:
                    return _clean_json(diagnose(engine))

            return JSONResponse(await asyncio.to_thread(_do))
        except KeyError:
            return _session_not_found_response(request)
        except (EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def patch_impact_ep(request: Request) -> JSONResponse:
        """현재 빌드에 영향을 주는 패치 변경점(장비·젬·패시브)과 미반영 줄을 워커 점유 없이 집계한다."""
        try:
            session = await asyncio.to_thread(
                sessions.get, request.path_params["sid"], touch=False
            )
            blob = await asyncio.to_thread(sessions.get_session_state_blob, session)
            state = json.loads(blob.raw)
            from_id = request.query_params.get("from") or None
            to_id = request.query_params.get("to") or None
            payload = await asyncio.to_thread(
                build_patch_impact,
                state,
                static_db,
                from_snapshot=from_id,
                to_snapshot=to_id,
            )
            return JSONResponse(payload, headers={"Cache-Control": "no-store"})
        except KeyError:
            return _session_not_found_response(request)
        except EngineError as exc:
            return _exception_error_response(exc, request=request)
        except (InvalidDbIdError, ValueError) as exc:
            return _error_response(str(exc), 400)
        except DbUnavailableError as exc:
            return _error_response(str(exc), 503)

    async def sin_commands_ep(request: Request) -> JSONResponse:
        game = request.query_params.get("game", "poe1")
        lang = request.query_params.get("lang", "ko")
        if game not in ("poe1", "poe2") or lang not in ("ko", "en"):
            return _error_response(
                "game은 poe1 또는 poe2, lang은 ko 또는 en이어야 합니다"
            )
        return JSONResponse(
            {"commands": command_catalogue(game, lang)},
            headers={"Cache-Control": "public, max-age=300"},
        )

    async def sin_ask_ep(request: Request) -> JSONResponse:
        received = bytearray()
        try:
            async for chunk in request.stream():
                if len(received) + len(chunk) > _MAX_ADVISOR_BODY_BYTES:
                    return _error_response("질문 요청 본문이 너무 큽니다", 413)
                received.extend(chunk)
            body = json.loads(received)
        except (ValueError, RecursionError, ClientDisconnect):
            return _error_response("질문 요청은 JSON 객체여야 합니다")
        try:
            question = read_question(body)
        except WebInputError as exc:
            return _error_response(str(exc))
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
        except KeyError:
            return _session_not_found_response(request)

        def answer() -> dict[str, Any]:
            with sessions.use_engine(session) as engine:

                def character_lexicon() -> CharacterLexicon:
                    other_game: GameId = "poe2" if session.game == "poe1" else "poe1"
                    classes = {session.game: engine.classes()}
                    other_classes = sessions.cached_character_classes(other_game)
                    if other_classes is not None:
                        classes[other_game] = other_classes
                    names: dict[GameId, dict[str, str]] = {}
                    for game in (session.game, other_game):
                        try:
                            names[game] = (
                                bundle.class_names(game)
                                if bundle is not None
                                else localization.cached_class_names(game)
                            )
                        except LocalizationUnavailableError:
                            _LOG.warning(
                                "Cached Korean character names unavailable for %s", game
                            )
                    return CharacterLexicon(classes, names)

                result = advise(
                    engine,
                    **question,
                    character_lexicon=character_lexicon,
                    load_keywords=lambda: (
                        json.loads(bundle.body("poe2", "keywords"))
                        if bundle is not None
                        else keywords.get("poe2")
                    ),
                )
                result["measuredRevision"] = session.history.revision
            for card in result["recommendations"]:
                if card["kind"] == "support":
                    card["iconUrl"] = artwork.gem_icon_url(
                        session.game,
                        {
                            "name": card["title"],
                            "support": card["applyPayload"].get("support", True),
                        },
                    )
            return _clean_json(result)

        try:
            result = await asyncio.to_thread(answer)
        except KeywordsUnavailableError as exc:
            return _error_response(str(exc), 502)
        except EngineError as exc:
            return _exception_error_response(exc, 400, request=request)
        request.state.usage_event = ("sin_ask", session.game)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    async def start_recommend_ep(request: Request) -> JSONResponse:
        if limited := limits.check(request, "recommend"):
            return limited
        try:
            session = await asyncio.to_thread(sessions.get, request.path_params["sid"])
            body = await read_json_body(
                request, limit=16 * 1024 * 1024, allow_empty=True
            )
            if not isinstance(body, dict):
                raise WebInputError("추천 요청 본문은 JSON 객체여야 합니다")
            mode = body.get("mode", "single")
            if mode not in ("single", "variants"):
                raise WebInputError("mode는 single 또는 variants여야 합니다")
            direction = body.get("direction", "balanced")
            if direction not in RECOMMEND_DIRECTIONS:
                raise WebInputError(
                    f"direction은 {', '.join(RECOMMEND_DIRECTIONS)} 중 하나여야 합니다"
                )
            max_divines = body.get("maxDivines")
            max_item_divines = body.get("maxItemDivines")
            prices = _parse_price_table(
                body, game=session.game, allow_local_path=not public_mode
            )
            if (
                max_divines is not None or max_item_divines is not None
            ) and prices is None:
                raise WebInputError(
                    "디바인 예산 제한(maxDivines / maxItemDivines)은 시세 스냅샷 JSON을 함께 지정해야 합니다"
                )

            build = await asyncio.to_thread(session.checkpoint)
            xml_text, build_name = build.xml, build.name
            job = jobs.start(
                session_id=session.session_id,
                game=session.game,
                xml_text=xml_text,
                build_name=build_name,
                mode=mode,
                direction=direction,
                prices=prices,
                max_divines=max_divines,
                max_item_divines=max_item_divines,
            )
            request.state.usage_event = ("recommend", session.game)
            return JSONResponse(job.snapshot(), status_code=202)
        except RecommendQueueFull as exc:
            return JSONResponse(
                {
                    "error": str(exc),
                    "code": "recommend_queue_full",
                    "retryAfter": exc.retry_after,
                    "capacity": jobs.capacity(),
                },
                status_code=429,
                headers={
                    "Retry-After": str(exc.retry_after),
                    "Cache-Control": "no-store",
                },
            )
        except RecommendQueueClosed as exc:
            return _error_response(str(exc), 503)
        except KeyError:
            return _session_not_found_response(request)
        except (WebInputError, LadderError, EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    async def get_job_ep(request: Request) -> JSONResponse:
        try:
            job = jobs.get(request.path_params["job_id"])
            return JSONResponse(job.snapshot())
        except KeyError as exc:
            msg = str(exc.args[0]) if exc.args else str(exc)
            return _error_response(msg, 404, code="recommend_job_not_found")

    async def stream_job_ep(request: Request) -> Response:
        try:
            job = jobs.get(request.path_params["job_id"])
        except KeyError as exc:
            msg = str(exc.args[0]) if exc.args else str(exc)
            return _error_response(msg, 404, code="recommend_job_not_found")

        async def event_generator() -> AsyncIterator[str]:
            backlog, queue, done = job.subscribe()
            try:
                for ev in backlog:
                    payload = json.dumps(_clean_json(ev.data), ensure_ascii=False)
                    yield f"id: {ev.seq}\nevent: {ev.event}\ndata: {payload}\n\n"
                if done:
                    return
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        ev_next = await asyncio.wait_for(queue.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
                        continue
                    if ev_next is None:
                        break
                    payload = json.dumps(_clean_json(ev_next.data), ensure_ascii=False)
                    yield f"id: {ev_next.seq}\nevent: {ev_next.event}\ndata: {payload}\n\n"
            finally:
                job.unsubscribe(queue)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def download_variant_xml_ep(request: Request) -> Response:
        """완료된 추천안의 PoB XML을 새 세션 생성 없이 즉시 다운로드한다."""
        try:
            job = jobs.get(request.path_params["job_id"])
            if job.status != "finished" or not job.result:
                return _error_response(
                    "완료된 추천 작업에서만 XML을 다운로드할 수 있습니다", 409
                )
            variant_id = request.path_params["variant_id"]
            match = next(
                (
                    v
                    for v in job.result.get("variants", ())
                    if v.get("id") == variant_id
                ),
                None,
            )
            if match is None:
                return _error_response(
                    f"추천 버전을 찾을 수 없습니다: {variant_id}", 404
                )
            _, xml_text = decode_pob_input(match["code"], game=job.game)
            safe_vid = (
                "".join(ch for ch in variant_id if ch.isalnum() or ch in ("-", "_"))
                or "variant"
            )
            filename = f"pob_{job.game}_{safe_vid}.xml"
            return Response(
                content=xml_text.encode("utf-8"),
                media_type="application/xml; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                },
            )
        except KeyError as exc:
            msg = str(exc.args[0]) if exc.args else str(exc)
            return _error_response(msg, 404, code="recommend_job_not_found")
        except (WebInputError, ValueError) as exc:
            return _error_response(str(exc), 400)

    async def open_variant_ep(request: Request) -> JSONResponse:
        if limited := limits.check(request, "import"):
            return limited
        try:
            job = jobs.get(request.path_params["job_id"])
            if job.status != "finished" or not job.result:
                return _error_response(
                    "완료된 추천 작업에서만 버전을 열 수 있습니다", 409
                )
            body = await _edit_body(request)
            variant_id = str(body["variantId"])
            match = next(
                (
                    v
                    for v in job.result.get("variants", ())
                    if v.get("id") == variant_id
                ),
                None,
            )
            if match is None:
                return _error_response(
                    f"추천 버전을 찾을 수 없습니다: {variant_id}", 404
                )
            detected_game, xml_text = decode_pob_input(match["code"], game=job.game)
            label = str(body.get("name") or f"{variant_id.upper()} 추천안")
            owner_token, owner_hash = _ensure_owner_cookie(request)
            current_user = await auth.resolve_user(request)
            owner_uid = current_user.user_id if current_user is not None else None
            state = await asyncio.to_thread(
                sessions.create_state_from_xml,
                xml_text,
                game=detected_game,
                name=label,
                owner_hash=owner_hash,
                owner_user_id=owner_uid,
            )
            response = JSONResponse(
                state,
                status_code=201,
                headers={
                    "X-PoB-Session-Access": "owner",
                    "X-PoB-Session-Scope": "account" if owner_uid else "guest",
                    "Cache-Control": "no-store",
                },
            )
            return _attach_owner_cookie(response, request, owner_token)
        except UserBuildLimitExceeded as exc:
            return _build_limit_response(exc)
        except KeyError as exc:
            msg = str(exc.args[0]) if exc.args else str(exc)
            return _error_response(msg, 404, code="recommend_job_not_found")
        except (WebInputError, EngineError, ValueError) as exc:
            return _exception_error_response(exc, 400, request=request)

    routes: list[Any] = [
        Route("/api/health", health, methods=["GET"]),
        *legal_routes(),
        *desktop_release_routes(desktop_releases),
        feedback_route(inbox, limits),
        *auth.routes(),
        *overlay.routes(),
        Route("/api/overlay/compare-slots", overlay_compare_ep, methods=["POST"]),
        *guides.routes(),
        *war_routes(war_service, _encoded_json_response),
        Route("/api/me/builds", list_my_builds_ep, methods=["GET"]),
        Route("/api/sessions", list_sessions_ep, methods=["GET"]),
        Route("/api/sessions/import", import_session_ep, methods=["POST"]),
        Route("/api/sessions/new", new_session_ep, methods=["POST"]),
        Route("/api/sessions/{sid}", get_session_ep, methods=["GET"]),
        Route("/api/sessions/{sid}", delete_session_ep, methods=["DELETE"]),
        Route("/api/sessions/{sid}/fork", fork_session_ep, methods=["POST"]),
        Route("/api/sessions/{sid}/claim", claim_session_ep, methods=["POST"]),
        Route("/api/sessions/{sid}/undo", undo_ep, methods=["POST"]),
        Route("/api/sessions/{sid}/redo", redo_ep, methods=["POST"]),
        Route("/api/sessions/{sid}/export", export_session_ep, methods=["GET"]),
        Route(
            "/api/sessions/{sid}/export/build-planner",
            export_poe2_build_ep,
            methods=["GET"],
        ),
        Route(
            "/api/sessions/{sid}/tree-layout",
            get_session_tree_layout_ep,
            methods=["GET"],
        ),
        Route("/api/sessions/{sid}/character", patch_character_ep, methods=["PATCH"]),
        Route("/api/sessions/{sid}/preset", patch_preset_ep, methods=["PATCH"]),
        Route("/api/sessions/{sid}/presets/manage", manage_preset_ep, methods=["POST"]),
        Route("/api/sessions/{sid}/tree/node-delta", node_delta_ep, methods=["GET"]),
        Route("/api/sessions/{sid}/tree/batch", tree_batch_ep, methods=["POST"]),
        Route("/api/sessions/{sid}/tree/allocate", allocate_node_ep, methods=["POST"]),
        Route(
            "/api/sessions/{sid}/tree/deallocate",
            deallocate_node_ep,
            methods=["POST"],
        ),
        Route("/api/sessions/{sid}/skills", update_skills_ep, methods=["PUT"]),
        Route(
            "/api/sessions/{sid}/skills/gem-tooltip", gem_tooltip_ep, methods=["GET"]
        ),
        Route(
            "/api/sessions/{sid}/skills/{group:int}/supports",
            compatible_supports_ep,
            methods=["GET"],
        ),
        Route("/api/sessions/{sid}/skills/gem", patch_gem_ep, methods=["PATCH"]),
        Route(
            "/api/sessions/{sid}/skills/{group:int}/weapon-sets",
            set_group_weapon_sets_ep,
            methods=["PATCH"],
        ),
        Route("/api/sessions/{sid}/items/compare", compare_item_ep, methods=["POST"]),
        Route(
            "/api/sessions/{sid}/items/craft/import-slot",
            craft_import_ep,
            methods=["POST"],
        ),
        Route(
            "/api/sessions/{sid}/items/compare-slots",
            compare_slots_ep,
            methods=["POST"],
        ),
        Route(
            "/api/sessions/{sid}/items/craft/affixes",
            craft_affixes_ep,
            methods=["POST"],
        ),
        Route(
            "/api/sessions/{sid}/items/craft/preview",
            craft_preview_ep,
            methods=["POST"],
        ),
        Route("/api/sessions/{sid}/items/equip", equip_item_ep, methods=["POST"]),
        Route("/api/sessions/{sid}/items/unequip", unequip_item_ep, methods=["POST"]),
        Route("/api/sessions/{sid}/items/flask", set_flask_ep, methods=["POST"]),
        Route(
            "/api/sessions/{sid}/items/character-runes",
            get_character_runes_ep,
            methods=["GET"],
        ),
        Route(
            "/api/sessions/{sid}/items/character-runes",
            set_character_rune_ep,
            methods=["POST"],
        ),
        Route(
            "/api/sessions/{sid}/items/unique/{title}",
            get_unique_item_ep,
            methods=["GET"],
        ),
        Route(
            "/api/sessions/{sid}/items/{slot:path}/bases",
            get_slot_bases_ep,
            methods=["GET"],
        ),
        Route(
            "/api/sessions/{sid}/items/{slot:path}",
            get_slot_detail_ep,
            methods=["GET"],
        ),
        Route("/api/sessions/{sid}/config", update_config_ep, methods=["PUT"]),
        Route(
            "/api/sessions/{sid}/config/validate-custom-mods",
            validate_custom_mods_ep,
            methods=["POST"],
        ),
        Route(
            "/api/sessions/{sid}/config/tooltip/{option_id}",
            config_tooltip_ep,
            methods=["GET"],
        ),
        Route("/api/sessions/{sid}/diagnose", diagnose_ep, methods=["GET"]),
        Route("/api/sessions/{sid}/patch-impact", patch_impact_ep, methods=["GET"]),
        Route("/api/sin/commands", sin_commands_ep, methods=["GET"]),
        Route("/api/sessions/{sid}/sin/ask", sin_ask_ep, methods=["POST"]),
        Route("/api/sessions/{sid}/recommend", start_recommend_ep, methods=["POST"]),
        Route("/api/games/{game}/catalogue", get_catalogue_ep, methods=["GET"]),
        Route("/api/economy/{game}/leagues", economy_leagues_ep, methods=["GET"]),
        Route("/api/economy/{game}/lookup", economy_lookup_ep, methods=["GET"]),
        Route("/api/craft/{game}/rules", craft_rules_ep, methods=["GET"]),
        Route("/api/craft/{game}/economy", craft_economy_ep, methods=["GET"]),
        Route("/api/craft/{game}/events", record_craft_events_ep, methods=["POST"]),
        Route("/api/craft/import", craft_import_ep, methods=["POST"]),
        Route("/api/metrics/pageview", record_pageview_ep, methods=["POST"]),
        Route("/api/metrics/engagement", record_engagement_ep, methods=["POST"]),
        Route("/api/db/{game}/index", get_db_index_ep, methods=["GET"]),
        Route("/api/db/{game}/skills-lookup", get_db_skills_lookup_ep, methods=["GET"]),
        Route("/api/db/{game}/affixes", get_db_affixes_ep, methods=["GET"]),
        Route("/api/db/{game}/history", get_db_history_ep, methods=["GET"]),
        Route("/api/db/{game}/diff", get_db_diff_ep, methods=["GET"]),
        Route("/api/db/{game}/views", record_db_view_ep, methods=["POST"]),
        Route("/api/db/{game}/items/{item_id}", get_db_item_ep, methods=["GET"]),
        Route("/api/db/{game}/gems/{item_id}", get_db_gem_ep, methods=["GET"]),
        Route(
            "/api/db/{game}/socketables/{item_id}",
            get_db_socketable_ep,
            methods=["GET"],
        ),
        Route("/api/games/{game}/config-i18n", config_i18n_ep, methods=["GET"]),
        Route("/api/games/{game}/keywords", keywords_ep, methods=["GET"]),
        Route("/api/i18n/{game}/{lang}", locale_dictionary_ep, methods=["GET"]),
        Route("/api/i18n/translate", translate_ep, methods=["POST"]),
        Route("/api/item-assets/{game}/resolve", resolve_item_icon_ep, methods=["GET"]),
        Route(
            "/api/item-assets/{game}/image/{rel_path:path}",
            get_item_image_ep,
            methods=["GET"],
        ),
        Route(
            "/api/games/{game}/tree-layout",
            get_game_tree_layout_ep,
            methods=["GET"],
        ),
        Route(
            "/api/tree-assets/{game}/{tree_version}/manifest",
            get_tree_asset_manifest_ep,
            methods=["GET"],
        ),
        Route(
            "/api/tree-assets/{game}/{tree_version}/sheet/{name}",
            get_tree_asset_sheet_ep,
            methods=["GET"],
        ),
        Route("/api/jobs/{job_id}", get_job_ep, methods=["GET"]),
        Route("/api/jobs/{job_id}/stream", stream_job_ep, methods=["GET"]),
        Route(
            "/api/jobs/{job_id}/variants/{variant_id}/xml",
            download_variant_xml_ep,
            methods=["GET"],
        ),
        Route("/api/jobs/{job_id}/open-variant", open_variant_ep, methods=["POST"]),
    ]

    if dist.is_dir() and (dist / "index.html").is_file():
        assets_dir = dist / "assets"
        if assets_dir.is_dir():
            routes.append(
                Mount(
                    "/assets", app=StaticFiles(directory=str(assets_dir)), name="assets"
                )
            )
        showcase_dir = dist / "showcase"
        if showcase_dir.is_dir():
            routes.append(
                Mount(
                    "/showcase",
                    app=StaticFiles(directory=str(showcase_dir)),
                    name="showcase",
                )
            )
        craft_icons = dist / "craft" / "poe2" / "icons"
        if craft_icons.is_dir():
            routes.append(
                Mount(
                    "/craft/poe2/icons",
                    app=StaticFiles(directory=str(craft_icons)),
                    name="craft_icons",
                )
            )

        async def get_sitemap_shard_ep(request: Request) -> Response:
            shard_name = request.path_params.get("name", "")
            result = await asyncio.to_thread(db_seo.render_sitemap_shard, shard_name)
            if result is None:
                return _error_response("사이트맵을 찾을 수 없습니다", 404)
            body, etag = result
            headers = {
                "Cache-Control": "public, max-age=3600",
                "ETag": f'"{etag}"',
            }
            if _etag_matches(request, etag):
                return Response(status_code=304, headers=headers)
            return Response(
                body,
                media_type="application/xml; charset=utf-8",
                headers=headers,
            )

        routes.append(
            Route("/sitemaps/{name}.xml", get_sitemap_shard_ep, methods=["GET"])
        )

        async def spa_index(request: Request) -> Response:
            path = request.path_params.get("path", "")
            if path in {"robots.txt", "sitemap.xml", "og-card.png"}:
                if path == "sitemap.xml" and (
                    static_db.has_game("poe1") or static_db.has_game("poe2")
                ):
                    body, etag = await asyncio.to_thread(db_seo.render_sitemap_index)
                    headers = {
                        "Cache-Control": "public, max-age=3600",
                        "ETag": f'"{etag}"',
                    }
                    if _etag_matches(request, etag):
                        return Response(status_code=304, headers=headers)
                    return Response(
                        body,
                        media_type="application/xml; charset=utf-8",
                        headers=headers,
                    )
                if (asset := dist / path).is_file():
                    if path == "sitemap.xml":
                        return FileResponse(
                            asset, media_type="application/xml; charset=utf-8"
                        )
                    return FileResponse(asset)
                return Response(status_code=404)
            if path == "api" or path.startswith(
                ("api/", "assets/", "showcase/", "desktop/", "craft/poe2/icons/")
            ):
                request.state.unknown_api_route = True
                return _error_response("경로를 찾을 수 없습니다", 404)
            share = path.startswith("b/") and path.count("/") == 1 and len(path) > 2
            db_page = path == "db" or path.startswith("db/")
            craft_page = path == "craft" or path.startswith("craft/")
            war_page = path == "war" or path.startswith("war/")
            guide_detail = (
                path.startswith("g/") and path.count("/") == 1 and len(path) > 2
            )
            guide_page = path == "guides" or path.startswith("guides/") or guide_detail
            if request.method == "GET" and (
                path in {"", "download", "overlay/pair"}
                or path.startswith("overlay/pair/")
                or share
                or db_page
                or craft_page
                or war_page
                or guide_page
            ):
                request.state.html_pageview_candidate = True
            page_lang = db_seo.resolve_lang(request.query_params.get("lang"))
            if share:
                page = await asyncio.to_thread(
                    _share_page, dist / "index.html", sessions, path[2:]
                )
                if page is not None:
                    return page
            if guide_detail:
                page = await asyncio.to_thread(
                    guides.render_guide_og_page, dist / "index.html", path[2:]
                )
                if page is not None:
                    return page
            if db_page or craft_page or war_page or path in {"guides", "download"}:
                page = await asyncio.to_thread(
                    db_seo.render_page, dist / "index.html", "/" + path, page_lang
                )
                if page is not None:
                    return page
            if not path:
                return await asyncio.to_thread(
                    db_seo.render_home_page, dist / "index.html", page_lang
                )
            return FileResponse(
                dist / "index.html",
                headers={"Cache-Control": "no-store"},
            )

        routes.append(Route("/", spa_index, methods=["GET"]))
        # SPA 와일드카드가 /api/*를 부분 매칭해 비-GET 미존재 경로에 405를 반환하지 않도록 제외한다.
        routes.append(_SpaFallbackRoute("/{path:path}", spa_index, methods=["GET"]))

    middleware = [
        Middleware(_SafeGZipMiddleware, minimum_size=1024, compresslevel=5),
        Middleware(
            AdminApi,
            analytics=analytics,
            db_store=static_db,
            craft_rules=craft_rules,
            update_watch=update_watch,
            auth=auth,
            inbox=inbox,
            sessions=sessions,
            jobs=jobs,
            limits=limits,
            public=public_mode,
        ),
        Middleware(
            CORSMiddleware,
            allow_origins=[
                "http://localhost:5173",
                "http://127.0.0.1:5173",
                "http://localhost:8765",
                "http://127.0.0.1:8765",
            ],
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["X-PoB-Session-Access"],
        ),
    ]

    if public_mode:
        middleware.insert(0, Middleware(PublicCacheHeaders))
    middleware.insert(0, Middleware(UsageMetrics, store=analytics, limits=limits))

    async def public_server_error(request: Request, exc: Exception) -> JSONResponse:
        # UsageMetrics가 먼저 기록한 추적 ID를 외부 Starlette 예외 처리기에서 재사용한다.
        return _error_response(
            "서버에서 요청을 처리하지 못했습니다",
            500,
            code="server_error",
            trace_id=get_error_trace_id(request),
        )

    async def session_error(request: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, sqlite3.Error):
            return _exception_error_response(exc, request=request)
        code = exc.code if isinstance(exc, HistoryConflict) else "session_conflict"
        _set_error_log(
            request,
            category="client_error",
            level="warn",
            code=code,
            message=str(exc),
        )
        return JSONResponse(
            {"code": code, "error": str(exc)},
            status_code=409,
            headers={"Cache-Control": "no-store"},
        )

    async def invalid_body(request: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, JsonBodyError):
            _set_error_log(
                request,
                category="client_error",
                level="warn",
                code="invalid_json_body",
                message=str(exc.detail),
            )
            return _error_response(str(exc.detail), exc.status_code)
        raise exc

    async def handle_overlay_error(request: Request, exc: Exception) -> JSONResponse:
        # overlay_api가 사전에 기록한 상세 error_log는 덮어쓰지 않고, 미기록 OverlayError만 안전하게 분류한다.
        if (
            isinstance(exc, OverlayError)
            and getattr(request.state, "error_log", None) is None
        ):
            _set_error_log(
                request,
                category="server_error" if exc.status_code >= 500 else "client_error",
                level="error" if exc.status_code >= 500 else "warn",
                code=exc.code,
                message=exc.message,
            )
        return await overlay_error(request, exc)

    async def not_found_error(request: Request, _exc: Exception) -> Response:
        # 미존재 /api/* 경로는 메서드와 무관하게 404 JSON으로 통일하고 bot_probe 분류 신호를 남긴다.
        if request.url.path == "/api" or request.url.path.startswith("/api/"):
            request.state.unknown_api_route = True
            return _error_response("경로를 찾을 수 없습니다", 404)
        return PlainTextResponse("Not Found", status_code=404)

    app = Starlette(
        routes=routes,
        middleware=middleware,
        lifespan=lifespan,
        exception_handlers={
            404: not_found_error,
            CraftRulesUnavailable: craft_rules_error,
            OverlayError: handle_overlay_error,
            JsonBodyError: invalid_body,
            HistoryConflict: session_error,
            SessionConflict: session_error,
            sqlite3.Error: session_error,
            **({500: public_server_error} if public_mode else {}),
        },
    )
    app.state.war_service = war_service
    return app
