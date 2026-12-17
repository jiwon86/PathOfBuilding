"""빌드 공략 가이드 HTTP 라우트(Starlette)와 단계 스냅샷 캡처.

- 열람(목록·상세·트리 레이아웃·OG 카드)은 SQLite와 정적 번들만 읽고 PoB 워커를 띄우지 않는다.
- 작성(생성·초안·캡처·발행·내리기·삭제·내 가이드)은 같은 출처 요청 + Google 로그인 +
  정지되지 않은 계정 + 작성자 본인만 받는다.
- 단계 캡처는 작성자가 소유한 빌드 세션의 지금 상태를 읽는다. preset을 주면 먼저 그 프리셋으로
  바꾸고(세션 편집 기록에 남는다), PoB가 그 전환으로 비운 장비 슬롯을 displaced로 알린다.
- 단계 Fork는 발행본의 정제된 XML로 요청자 소유의 새 세션을 만든다. 원본 세션은 쓰지 않는다.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Set
from dataclasses import dataclass
from datetime import datetime, timezone
import gzip
import hmac
from html import escape
import json
import logging
import math
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from typing import Any, overload
from urllib.parse import quote

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from pob_ai.engine import Engine, EngineCommandError, EngineError, EngineStartupError

from .auth_api import GoogleAuthController
from .auth_store import UserRecord
from .db_store import DbStore
from .guides_store import (
    GUIDE_GAMES,
    GUIDE_ID_RE,
    GUIDE_SORTS,
    MAX_PAGE_SIZE,
    PUBLISHED_VISIBILITIES,
    SNAPSHOT_SCHEMA_VERSION,
    STAGE_ID_RE,
    TREE_VERSION_RE,
    GuideDocumentError,
    GuideDraftConflict,
    GuideLimitExceeded,
    GuideNotFound,
    GuidePublishError,
    GuideRecord,
    GuidesStore,
    empty_guide_document,
    new_stage,
    normalize_guide_document,
    sanitize_guide_xml,
    validate_guide_links,
)
from .http_policy import (
    GUIDE_LAYOUT_CACHE_CONTROL,
    ClientLimits,
    JsonBodyError,
    read_json_body,
    same_origin,
)
from .pobbin import (
    MAX_BUILD_INPUT_BYTES,
    WebInputError,
    WebInputTooLarge,
    decode_pob_input,
    fetch_pobbin_code,
    is_poe2_build_planner_json,
    parse_poe2_build_planner_json,
)
from .session_history import HistoryConflict
from .session_store import SessionConflict, UserBuildLimitExceeded
from .sessions import WebSession, WebSessionManager

_LOG = logging.getLogger(__name__)

LIKE_RATE_ACTION = "guide_like"
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
_MAX_DRAFT_BODY_BYTES = 8 * 1024 * 1024
_MAX_SMALL_BODY_BYTES = 16 * 1024
_MAX_CAPTURE_BODY_BYTES = MAX_BUILD_INPUT_BYTES + _MAX_SMALL_BODY_BYTES
_PAT_GUIDE_SCOPE = "guides:write"
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_PRESET_SET_FIELDS = (
    ("treeSpecId", "tree_spec_id"),
    ("skillSetId", "skill_set_id"),
    ("itemSetId", "item_set_id"),
    ("configSetId", "config_set_id"),
)
_GAME_LABELS = {"poe1": "PoE 1", "poe2": "PoE 2"}
_GAME_FULL_LABELS = {
    "poe1": ("Path of Exile 1", "패스 오브 엑자일 1"),
    "poe2": ("Path of Exile 2", "패스 오브 엑자일 2"),
}
_PUBLIC_ORIGIN = "https://pobagent.com"
_OG_IMAGE_URL = f"{_PUBLIC_ORIGIN}/og-card.png"
_HANGUL_RE = re.compile(r"[\uac00-\ud7a3\u3131-\u318e]")
_HTML_LANG_RE = re.compile(r'(<html\b[^>]*\blang\s*=\s*["\'])([^"\']*)(["\'])', re.I)
_EMPTY_ROOT_RE = re.compile(r"""<div\s+id\s*=\s*["']root["']\s*>\s*</div\s*>""", re.I)
_LINK_TOKEN_RE = re.compile(r"\[\[([^\[\]\n]{1,240})\]\]")
_DB_LINK_SECTIONS = {"item": "items", "gem": "gems", "socketable": "socketables"}
_SSR_LINK_KINDS = frozenset({"item", "gem", "socketable", "passive", "slot", "skill"})
_MD_HEADING_RE = re.compile(r"^(#{2,4})\s+(.+)$")
_MD_LIST_RE = re.compile(r"^\s*(?:([-+*])|(\d+)[.)])\s+(.+)$")
_OG_TAGS = re.compile(
    r"""<title\b[^>]*>.*?</title\s*>"""
    r"""|<meta\b[^>]*\b(?:name|property)\s*=\s*["'](?:og:(?:title|description|url|type|image|locale(?::alternate)?)|twitter:(?:title|description|image)|description|robots)["'][^>]*>"""
    r"""|<link\b[^>]*\brel\s*=\s*["']canonical["'][^>]*>""",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True)
class GuestOwnerCookies:
    """server.py가 소유한 게스트 빌드 소유 쿠키 처리를 가이드 라우트에 넘긴다.

    requester_hash: 요청 쿠키의 소유 토큰 해시(없으면 None)
    issue: 기존 토큰을 쓰거나 새로 발급한 (토큰, 해시)
    attach: 응답에 소유 쿠키를 붙인다
    """

    requester_hash: Callable[[Request], str | None]
    issue: Callable[[Request], tuple[str, str]]
    attach: Callable[[Response, Request, str], Response]


@dataclass(frozen=True)
class StageCapture:
    """세션에서 읽은 단계 스냅샷, 정제한 XML, 전환으로 비워진 슬롯, 정적 트리 레이아웃."""

    snapshot: dict[str, Any]
    xml: str
    displaced: list[str]
    layout_etag: str
    layout_gzipped: bytes


class GuideSnapshotTooLarge(ValueError):
    """캡처한 스냅샷이 저장 상한을 넘었다(HTTP 413)."""


class SessionGone(LookupError):
    """캡처하던 빌드 세션이 도중에 닫혔다(HTTP 404)."""


def _error(message: str, status_code: int, code: str, **extra: Any) -> JSONResponse:
    return JSONResponse(
        {"error": message, "code": code, **extra},
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


def _not_found() -> JSONResponse:
    return _error("가이드를 찾을 수 없습니다", 404, "guide_not_found")


def _server_busy(retry_after: int = 10) -> JSONResponse:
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


def _engine_failure(exc: Exception) -> JSONResponse:
    """세션 엔진을 쓰는 요청의 실패를 HTTP 응답으로 바꾼다."""
    if isinstance(exc, EngineStartupError) and "worker slots are in use" in str(exc):
        return _server_busy()
    if isinstance(exc, EngineCommandError):
        return _error(exc.message, 400, exc.code)
    if isinstance(exc, HistoryConflict):
        return _error(str(exc), 409, exc.code)
    if isinstance(exc, SessionConflict):
        return _error(str(exc), 409, "session_conflict")
    return _error(str(exc), 400, "engine_error")


def _no_store(payload: dict[str, Any], status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        payload,
        status_code=status_code,
        headers={"Cache-Control": "no-store", "Vary": "Cookie, Authorization"},
    )


@overload
def _ms(seconds: float) -> int: ...
@overload
def _ms(seconds: None) -> None: ...
def _ms(seconds: float | None) -> int | None:
    """저장은 초(float), 응답은 프론트 시간 표시에 맞춰 ms 정수다."""
    return None if seconds is None else int(seconds * 1000)


def _config_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float, str)):
        return str(value)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _dynamic_tree_changes(
    static_layout: dict[str, Any], dynamic_layout: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """빌드 레이아웃(spec.nodes)을 정적 레이아웃과 비교해 새로 생긴 노드(클러스터 등)와
    설명이 바뀐 노드(타임리스·시간을 잃은 주얼, 마스터리 선택, 전직 치환 등)를 나눈다."""
    base = {node["id"]: node for node in static_layout.get("nodes") or ()}
    dynamic: dict[str, Any] = {}
    modified: dict[str, Any] = {}
    for node in dynamic_layout.get("nodes") or ():
        original = base.get(node["id"])
        if original is None:
            dynamic[str(node["id"])] = node
            continue
        stats = list(node.get("stats") or ())
        if node.get("name") != original.get("name") or stats != list(
            original.get("stats") or ()
        ):
            modified[str(node["id"])] = {"name": node.get("name"), "stats": stats}
    return dynamic, modified


def build_stage_snapshot(
    state: dict[str, Any],
    *,
    snapshot_id: str,
    captured_at: float,
    pob_version: str | None,
    preset_label: str | None,
    static_layout: dict[str, Any],
    dynamic_layout: dict[str, Any] | None,
) -> dict[str, Any]:
    """웹 세션 상태(BuildState)에서 워커 없이 다시 그릴 수 있는 단계 스냅샷을 만든다."""
    summary = state["summary"]
    tree = dict(state["tree"])
    if dynamic_layout is not None:
        dynamic, modified = _dynamic_tree_changes(static_layout, dynamic_layout)
        if dynamic:
            tree["dynamicNodes"] = dynamic
        if modified:
            tree["modifiedNodes"] = modified
    warnings = state["warnings"]
    unmodelled = state["validation"]["unmodelled"]
    config = state.get("config") or {}
    config_summary = [
        f"{key}: {_config_value(value)}"
        for key, value in sorted((config.get("changed") or {}).items())
    ]
    config_summary.extend(
        f"custom: {line.strip()}"
        for line in str(config.get("customMods") or "").splitlines()
        if line.strip()
    )
    presets = state.get("presets") or {}
    ascendancy = str(summary.get("ascendClassName") or "")
    bloodline = str(summary.get("secondaryAscendClassName") or "")
    tree_version = str(summary["treeVersion"])
    snapshot: dict[str, Any] = {
        "snapshotId": snapshot_id,
        "schemaVersion": SNAPSHOT_SCHEMA_VERSION,
        "capturedAt": _ms(captured_at),
        "game": state["game"],
        "pobVersion": pob_version,
        "treeVersion": tree_version,
        "layoutKey": f"{state['game']}/{tree_version}",
        "className": str(summary["className"]),
        "ascendancy": "" if ascendancy == "None" else ascendancy,
        "level": summary["level"],
        "mainSkill": str((state.get("mainSkill") or {}).get("name") or ""),
        "presetLabel": preset_label or presets.get("activeLoadout") or None,
        "configSummary": config_summary,
        "stats": state["stats"],
        "warnings": list(dict.fromkeys([*warnings["blocking"], *warnings["advice"]])),
        "unsupportedLines": [
            f"{source}: {line}" if source else str(line)
            for source, lines in unmodelled.items()
            for line in lines
        ],
        "tree": tree,
        "skills": state["skills"],
        "slots": state["slots"],
        "hasCopyableXml": True,
    }
    if bloodline and bloodline != "None":
        snapshot["bloodline"] = bloodline
    if "characterRunes" in state:
        snapshot["characterRunes"] = state["characterRunes"]
    return snapshot


def _preset_arguments(raw: Any) -> dict[str, Any] | None:
    """capture-stage의 preset 본문을 engine.select_preset 인자로 바꾼다."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise GuideDocumentError("preset은 JSON 객체여야 합니다", field="preset")
    arguments: dict[str, Any] = {}
    loadout = raw.get("loadout")
    if loadout is not None:
        if not isinstance(loadout, str) or not loadout.strip():
            raise GuideDocumentError(
                "preset.loadout은 비어 있지 않은 문자열이어야 합니다",
                field="preset.loadout",
            )
        arguments["loadout"] = loadout
    for field, argument in _PRESET_SET_FIELDS:
        value = raw.get(field)
        if value is None:
            continue
        if type(value) is not int or value < 1:
            raise GuideDocumentError(
                f"preset.{field}는 1 이상의 정수여야 합니다", field=f"preset.{field}"
            )
        arguments[argument] = value
    if not arguments:
        raise GuideDocumentError(
            "preset에 전환할 프리셋 이름 또는 세트 ID가 필요합니다", field="preset"
        )
    return arguments


def _optional_label(raw: Any, field: str) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str) or len(raw.strip()) > 120:
        raise GuideDocumentError(
            f"{field}은(는) 120자 이하 문자열이어야 합니다", field=field
        )
    return " ".join(raw.split())


def _etag_matches(request: Request, etag: str) -> bool:
    raw = request.headers.get("if-none-match")
    if not raw:
        return False
    quoted = f'"{etag}"'
    return any(
        token.strip() in ("*", quoted, f"W/{quoted}") for token in raw.split(",")
    )


class GuidesController:
    """가이드 라우트 묶음. server.py가 저장소·세션·인증·정적 DB·요청 한도를 넘겨 만든다."""

    def __init__(
        self,
        store: GuidesStore,
        *,
        sessions: WebSessionManager,
        auth: GoogleAuthController,
        db_store: DbStore,
        limits: ClientLimits,
        owner_cookies: GuestOwnerCookies,
        pob_version: Callable[[str], str | None],
        public_mode: bool = False,
    ) -> None:
        if LIKE_RATE_ACTION not in limits.windows:
            raise ValueError(
                "ClientLimits에 'guide_like' 요청 한도가 없습니다 "
                "(http_policy._PER_MINUTE에 추가해야 합니다)"
            )
        self._store = store
        self._sessions = sessions
        self._auth = auth
        self._db_store = db_store
        self._limits = limits
        self._owner_cookies = owner_cookies
        self._pob_version = pob_version
        self._public_mode = public_mode
        self._node_id_cache: dict[tuple[str, str], tuple[str, frozenset[int]]] = {}
        self._node_id_lock = threading.Lock()

    # -- 요청 주체 ----------------------------------------------------------

    def _scheme(self, request: Request) -> str:
        return "https" if self._public_mode else self._limits.scheme(request)

    async def _writer(
        self, request: Request, *, allow_pat: bool = False
    ) -> UserRecord | JSONResponse:
        """작성 요청의 주체: 같은 출처, 로그인(또는 허용 경로의 PAT), 정지되지 않은 계정."""
        if not same_origin(request, self._scheme(request)):
            return _error(
                "다른 출처에서는 가이드를 다룰 수 없습니다", 403, "cross_origin"
            )
        if self._auth.has_authorization_header(request):
            if not allow_pat:
                return _error(
                    "이 작업은 API 토큰으로 수행할 수 없습니다",
                    403,
                    "cookie_auth_required",
                )
            pat_result = await self._auth.resolve_bearer_pat(
                request, required_scope=_PAT_GUIDE_SCOPE
            )
            assert pat_result is not None
            return pat_result
        user = await self._auth.resolve_user(request)
        if user is None:
            return _error("로그인이 필요합니다", 401, "auth_required")
        if user.status != "active":
            return _error(
                "정지된 계정은 가이드를 작성할 수 없습니다", 403, "account_suspended"
            )
        return user

    async def _viewer_with_pat(
        self, request: Request
    ) -> UserRecord | None | JSONResponse:
        """열람 라우트에서 작성자 판별: Authorization 헤더가 있으면 PAT를 엄격 검증(폴백 금지)한다."""
        if self._auth.has_authorization_header(request):
            return await self._auth.resolve_bearer_pat(
                request, required_scope=_PAT_GUIDE_SCOPE
            )
        return await self._auth.resolve_user(request)

    async def _owned_guide(
        self,
        request: Request,
        *,
        documents: bool = False,
        allow_pat: bool = False,
    ) -> tuple[UserRecord, GuideRecord] | JSONResponse:
        user = await self._writer(request, allow_pat=allow_pat)
        if isinstance(user, JSONResponse):
            return user
        guide_id = request.path_params["guide_id"]
        if not GUIDE_ID_RE.fullmatch(guide_id):
            return _not_found()
        record = await asyncio.to_thread(
            self._store.get_guide, guide_id, include_documents=documents
        )
        if record is None:
            return _not_found()
        if not hmac.compare_digest(record.author_user_id, user.user_id):
            return _error("이 가이드를 수정할 권한이 없습니다", 403, "guide_forbidden")
        return user, record

    def _viewer_hash(self, request: Request, user: UserRecord | None) -> str:
        """추천·조회 중복 판정 주체: 로그인 계정, 아니면 접속 주소."""
        if user is not None:
            return self._store.identity_hash("user", user.user_id)
        return self._store.identity_hash("peer", self._limits.peer(request))

    @staticmethod
    def _is_author(record: GuideRecord, user: UserRecord | None) -> bool:
        return user is not None and hmac.compare_digest(
            record.author_user_id, user.user_id
        )

    def _owns_session(
        self, request: Request, session: WebSession, user: UserRecord
    ) -> bool:
        return session.is_owned_by(
            self._owner_cookies.requester_hash(request), user.user_id
        )

    # -- 응답 모양 ----------------------------------------------------------

    def _author_profiles(
        self, user_ids: list[str]
    ) -> dict[str, tuple[str, str | None]]:
        """작성자의 지금 닉네임·아바타(계정이 지워졌으면 이름만 대신한다)."""
        profiles: dict[str, tuple[str, str | None]] = {}
        for user_id in sorted(set(user_ids)):
            detail = self._auth.store.get_user(user_id)
            profiles[user_id] = (
                (str(detail["displayName"]), detail["avatarUrl"])
                if detail is not None
                else ("알 수 없는 작성자", None)
            )
        return profiles

    @staticmethod
    def _summary(
        record: GuideRecord,
        meta: dict[str, Any],
        author: tuple[str, str | None],
    ) -> dict[str, Any]:
        return {
            "guideId": record.guide_id,
            "game": record.game,
            "visibility": record.visibility,
            "title": meta["title"],
            "subtitle": meta["subtitle"],
            "authorName": author[0],
            "authorAvatarUrl": author[1],
            "className": meta["className"],
            "ascendancy": meta["ascendancy"],
            "mainSkill": meta["mainSkill"],
            "patchVersion": meta["patchVersion"],
            "tags": meta["tags"],
            "ratings": meta["ratings"],
            "stageCount": meta["stageCount"],
            "keyStats": meta["keyStats"],
            "views": record.views,
            "likes": record.likes,
            "createdAt": _ms(record.created_at),
            "updatedAt": _ms(record.updated_at),
            "publishedAt": _ms(record.published_at),
        }

    def _detail(
        self,
        record: GuideRecord,
        *,
        is_author: bool,
        liked: bool,
        author: tuple[str, str | None],
    ) -> dict[str, Any]:
        """GuideDetail. 작성자가 아니면 발행본만, 작성자면 발행본(없으면 초안)과 초안을 준다."""
        if is_author:
            document = (
                record.published if record.published is not None else record.draft
            )
            meta = record.published_meta or record.draft_meta
            draft = record.draft
        else:
            document = record.published
            meta = record.published_meta or {}
            draft = None
        payload = {
            **self._summary(record, meta, author),
            "document": document,
            "draftDocument": draft,
            "likedByMe": liked,
        }
        if is_author:
            payload["draftRev"] = record.draft_rev
        return payload

    async def _detail_for(
        self, request: Request, record: GuideRecord, user: UserRecord
    ) -> dict[str, Any]:
        """작성자 본인 요청(작성 라우트) 뒤에 돌려줄 GuideDetail."""
        liked = await asyncio.to_thread(
            self._store.has_liked, record.guide_id, self._viewer_hash(request, user)
        )
        return self._detail(
            record,
            is_author=True,
            liked=liked,
            author=(user.display_name, user.avatar_url),
        )

    # -- 트리 레이아웃 --------------------------------------------------------

    def _node_ids(
        self, game: str, version: str, etag: str, load: Callable[[], bytes]
    ) -> frozenset[int]:
        key = (game, version)
        with self._node_id_lock:
            cached = self._node_id_cache.get(key)
        if cached is not None and cached[0] == etag:
            return cached[1]
        layout = json.loads(load())
        ids = frozenset(
            node["id"]
            for node in layout.get("nodes") or ()
            if isinstance(node, dict) and type(node.get("id")) is int
        )
        with self._node_id_lock:
            self._node_id_cache[key] = (etag, ids)
        return ids

    def _layout_node_ids(self, game: str) -> Callable[[str | None], Set[int] | None]:
        """링크 검증용: 버전별 정적 노드 ID 집합. None 버전은 현재 정적 DB 번들 버전이다."""

        def lookup(version: str | None) -> Set[int] | None:
            if version is None:
                bundled = self._db_store.get_tree_layout_blob(game)  # type: ignore[arg-type]
                if bundled is None:
                    return None
                bundled_version, blob = bundled
                return self._node_ids(
                    game, bundled_version, blob.etag, lambda: blob.raw
                )
            etag = self._store.tree_layout_etag(game, version)
            if etag is None:
                return None

            def load() -> bytes:
                archived = self._store.get_tree_layout(game, version)
                if archived is None:
                    raise RuntimeError(f"트리 레이아웃 {game}/{version}이 사라졌습니다")
                return gzip.decompress(archived[1])

            return self._node_ids(game, version, etag, load)

        return lookup

    # -- 캡처 ---------------------------------------------------------------

    def _build_capture(
        self,
        session: WebSession,
        *,
        state: dict[str, Any],
        xml_text: str,
        displaced: list[str],
        preset_label: str,
        static_layout: dict[str, Any],
        layout_blob: Any,
        dynamic_layout: dict[str, Any] | None,
    ) -> StageCapture:
        if str(static_layout.get("treeVersion")) != str(
            state["summary"]["treeVersion"]
        ):
            raise EngineError("세션 트리 버전과 레이아웃 버전이 다릅니다")
        snapshot = build_stage_snapshot(
            state,
            snapshot_id=secrets.token_hex(8),
            captured_at=time.time(),
            pob_version=self._pob_version(session.game),
            preset_label=preset_label or None,
            static_layout=static_layout,
            dynamic_layout=dynamic_layout,
        )
        size = len(
            json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode()
        )
        if size > MAX_SNAPSHOT_BYTES:
            raise GuideSnapshotTooLarge(
                f"단계 스냅샷이 너무 큽니다({size:,}바이트, 최대 {MAX_SNAPSHOT_BYTES:,}바이트)"
            )
        return StageCapture(
            snapshot=snapshot,
            xml=sanitize_guide_xml(xml_text),
            displaced=displaced,
            layout_etag=layout_blob.etag,
            layout_gzipped=layout_blob.gzipped,
        )

    def _capture(
        self,
        session: WebSession,
        *,
        preset: dict[str, Any] | None,
        preset_label: str,
    ) -> StageCapture:
        """세션 락 하나 안에서 상태·저장된 XML·트리 레이아웃을 함께 읽어 서로 어긋나지 않게 한다."""
        displaced: list[str] = []
        with self._sessions.use_engine(session):
            # snapshot_state는 프리셋별 트리 스탬프도 채운다. 프리셋 전환(edit "preset")에 필요하다.
            state = self._sessions.snapshot_state(session)
            if preset is not None:
                emptied: list[str] = []

                def apply(engine: Engine) -> None:
                    changed = engine.select_preset(**preset)
                    emptied.extend(str(slot) for slot in changed["displaced"])

                state = self._sessions.edit(session, "preset", apply)
                displaced = emptied
            build = session.checkpoint()
            static_layout = self._sessions.get_session_tree_layout(
                session, include_dynamic=False
            )
            layout_blob = self._sessions.get_session_tree_layout_blob(
                session, include_dynamic=False
            )
            dynamic_layout = (
                self._sessions.get_session_tree_layout(session, include_dynamic=True)
                if state["tree"]["hasDynamicNodes"]
                else None
            )
        return self._build_capture(
            session,
            state=state,
            xml_text=build.xml,
            displaced=displaced,
            preset_label=preset_label,
            static_layout=static_layout,
            layout_blob=layout_blob,
            dynamic_layout=dynamic_layout,
        )

    def _capture_ephemeral(
        self,
        game: str,
        load: Callable[[Engine], object],
        *,
        preset: dict[str, Any] | None,
        preset_label: str,
    ) -> StageCapture:
        """임시 엔진에서 PoB 입력을 로드·캡처한 뒤 사용자 저장소와 워커를 남기지 않고 즉시 정리한다."""
        with self._sessions.ephemeral_session(
            game,  # type: ignore[arg-type]
            load,
            name=preset_label or "Guide Capture",
            preset=preset,
        ) as (session, _, displaced):
            state = self._sessions.snapshot_state(session)
            build = session.checkpoint()
            static_layout = self._sessions.get_session_tree_layout(
                session, include_dynamic=False
            )
            layout_blob = self._sessions.get_session_tree_layout_blob(
                session, include_dynamic=False
            )
            dynamic_layout = (
                self._sessions.get_session_tree_layout(session, include_dynamic=True)
                if state["tree"]["hasDynamicNodes"]
                else None
            )
        return self._build_capture(
            session,
            state=state,
            xml_text=build.xml,
            displaced=displaced,
            preset_label=preset_label,
            static_layout=static_layout,
            layout_blob=layout_blob,
            dynamic_layout=dynamic_layout,
        )

    def _archive_layout(self, capture: StageCapture) -> None:
        """스냅샷 트리 버전의 정적 레이아웃을 가이드 저장소에 남긴다(워커 없는 열람용)."""
        self._store.put_tree_layout(
            capture.snapshot["game"],
            capture.snapshot["treeVersion"],
            etag=capture.layout_etag,
            gzipped=capture.layout_gzipped,
        )

    async def _owned_session(
        self, request: Request, user: UserRecord, raw_sid: Any, game: str, *, field: str
    ) -> WebSession | JSONResponse:
        if not isinstance(raw_sid, str) or not _SESSION_ID_RE.fullmatch(raw_sid):
            return _error(
                f"{field} 형식이 올바르지 않습니다",
                422,
                "invalid_document",
                field=field,
            )
        try:
            session = await asyncio.to_thread(self._sessions.get, raw_sid)
        except KeyError:
            return _error("빌드 세션을 찾을 수 없습니다", 404, "session_not_found")
        if session.game != game:
            return _error("가이드와 빌드의 게임이 다릅니다", 422, "game_mismatch")
        if not self._owns_session(request, session, user):
            return _error(
                "내 빌드만 캡처할 수 있습니다. 공유 빌드는 복사본을 만든 뒤 캡처하세요.",
                403,
                "session_not_owned",
            )
        return session

    async def _run_capture(
        self,
        session: WebSession,
        *,
        preset: dict[str, Any] | None,
        preset_label: str,
    ) -> StageCapture:
        try:
            capture = await asyncio.to_thread(
                self._capture, session, preset=preset, preset_label=preset_label
            )
        except KeyError:
            # 세션 API는 캡처 도중 닫힌 세션을 KeyError로 알린다. 그 밖의 KeyError는 버그다.
            if session.closed:
                raise SessionGone(session.session_id) from None
            raise
        await asyncio.to_thread(self._archive_layout, capture)
        return capture

    async def _run_ephemeral_capture(
        self,
        game: str,
        load: Callable[[Engine], object],
        *,
        preset: dict[str, Any] | None,
        preset_label: str,
    ) -> StageCapture:
        capture = await asyncio.to_thread(
            self._capture_ephemeral,
            game,
            load,
            preset=preset,
            preset_label=preset_label,
        )
        await asyncio.to_thread(self._archive_layout, capture)
        return capture

    # -- 라우트: 열람 --------------------------------------------------------

    async def list_guides_ep(self, request: Request) -> JSONResponse:
        params = request.query_params
        game = params.get("game") or None
        sort = params.get("sort") or "latest"
        page_raw = params.get("page") or "1"
        size_raw = params.get("pageSize") or "20"
        class_name = (params.get("className") or "").strip()
        ascendancy = (params.get("ascendancy") or "").strip()
        tag = (params.get("tag") or "").strip()
        query = (params.get("q") or "").strip()
        if (
            (game is not None and game not in GUIDE_GAMES)
            or sort not in GUIDE_SORTS
            or not page_raw.isdecimal()
            or not size_raw.isdecimal()
            or not 1 <= int(page_raw) <= 1000
            or not 1 <= int(size_raw) <= MAX_PAGE_SIZE
            or len(class_name) > 60
            or len(ascendancy) > 60
            or len(tag) > 24
            or len(query) > 80
        ):
            return _error("가이드 목록 조건이 올바르지 않습니다", 400, "invalid_query")
        page, page_size = int(page_raw), int(size_raw)
        directory = await asyncio.to_thread(
            self._store.public_directory,
            game=game,
            class_name=class_name or None,
            ascendancy=ascendancy or None,
            tag=tag or None,
            query=query,
            sort=sort,
            page=page,
            page_size=page_size,
        )
        profiles = await asyncio.to_thread(
            self._author_profiles, [r.author_user_id for r in directory.records]
        )
        items = [
            {
                **self._summary(r, r.published_meta or {}, profiles[r.author_user_id]),
                **directory.previews[r.guide_id],
            }
            for r in directory.records
        ]
        return JSONResponse(
            {
                "items": items,
                "total": directory.total,
                "page": page,
                "pageSize": page_size,
                "facets": directory.facets,
            },
            headers={"Cache-Control": "no-store"},
        )

    async def my_guides_ep(self, request: Request) -> JSONResponse:
        user = await self._writer(request, allow_pat=True)
        if isinstance(user, JSONResponse):
            return user
        records = await asyncio.to_thread(self._store.list_by_author, user.user_id)
        author = (user.display_name, user.avatar_url)
        items = [
            {
                **self._summary(r, r.draft_meta, author),
                "hasDraft": True,
                "hasPublished": r.has_published,
                "hasUnpublishedChanges": r.has_unpublished_changes,
                "sourceSessionId": r.source_session_id,
                "draftRev": r.draft_rev,
            }
            for r in records
        ]
        return _no_store({"items": items})

    async def get_guide_ep(self, request: Request) -> JSONResponse:
        guide_id = request.path_params["guide_id"]
        if not GUIDE_ID_RE.fullmatch(guide_id):
            return _not_found()
        user = await self._viewer_with_pat(request)
        if isinstance(user, JSONResponse):
            return user
        record = await asyncio.to_thread(
            self._store.get_guide_for_reader,
            guide_id,
            viewer_user_id=user.user_id if user is not None else None,
        )
        if record is None:
            return _not_found()
        is_author = self._is_author(record, user)
        if not is_author and not record.is_readable_by_public:
            return _not_found()
        viewer = self._viewer_hash(request, user)
        views_added = 0
        if not is_author:
            counted = await asyncio.to_thread(self._store.record_view, guide_id, viewer)
            views_added = int(counted)
        liked = await asyncio.to_thread(self._store.has_liked, guide_id, viewer)
        profiles = await asyncio.to_thread(
            self._author_profiles, [record.author_user_id]
        )
        detail = self._detail(
            record,
            is_author=is_author,
            liked=liked,
            author=profiles[record.author_user_id],
        )
        detail["views"] = record.views + views_added
        return _no_store(
            {
                "guide": detail,
                "canEdit": is_author and user is not None and user.status == "active",
                "hasUnpublishedChanges": is_author and record.has_unpublished_changes,
            }
        )

    async def tree_layout_ep(self, request: Request) -> Response:
        """스냅샷 트리 버전의 정적 레이아웃. 가이드 저장소에 보관한 것만 읽는다(워커 없음)."""
        guide_id = request.path_params["guide_id"]
        version = request.path_params["tree_version"]
        if not GUIDE_ID_RE.fullmatch(guide_id) or not TREE_VERSION_RE.fullmatch(
            version
        ):
            return _not_found()
        record = await asyncio.to_thread(self._store.get_guide, guide_id)
        if record is None:
            return _not_found()
        if not record.is_readable_by_public:
            user = await self._viewer_with_pat(request)
            if isinstance(user, JSONResponse):
                return user
            if not self._is_author(record, user):
                return _not_found()
        headers = {
            "Cache-Control": (
                GUIDE_LAYOUT_CACHE_CONTROL
                if record.visibility == "public" and record.has_published
                else "no-store"
            ),
            "Vary": "Accept-Encoding",
        }
        # 접근 권한을 확인한 뒤, 지문이 같으면 큰 압축 레이아웃을 읽지 않는다.
        if request.headers.get("if-none-match"):
            etag = await asyncio.to_thread(
                self._store.tree_layout_etag, record.game, version
            )
            if etag is not None and _etag_matches(request, etag):
                headers["ETag"] = f'"{etag}"'
                return Response(status_code=304, headers=headers)
        archived = await asyncio.to_thread(
            self._store.get_tree_layout, record.game, version
        )
        if archived is None:
            return _error(
                "이 트리 버전의 레이아웃이 없습니다", 404, "tree_layout_unavailable"
            )
        etag, gzipped = archived
        headers["ETag"] = f'"{etag}"'
        if "gzip" in request.headers.get("accept-encoding", "").lower():
            headers["Content-Encoding"] = "gzip"
            return Response(gzipped, media_type="application/json", headers=headers)
        raw = await asyncio.to_thread(gzip.decompress, gzipped)
        return Response(raw, media_type="application/json", headers=headers)

    # -- 라우트: 작성 --------------------------------------------------------

    async def _json_body(
        self, request: Request, limit: int, *, allow_empty: bool = False
    ) -> dict[str, Any] | JSONResponse:
        try:
            body = await read_json_body(request, limit=limit, allow_empty=allow_empty)
        except JsonBodyError as exc:
            return _error(str(exc.detail), exc.status_code, "invalid_body")
        if not isinstance(body, dict):
            return _error("요청 본문은 JSON 객체여야 합니다", 400, "invalid_body")
        return body

    @staticmethod
    def _expected_draft_rev(body: Mapping[str, Any]) -> int | None:
        raw = body.get("expectedDraftRev")
        if raw is None:
            return None
        if type(raw) is not int or raw < 1:
            raise GuideDocumentError(
                "expectedDraftRev는 1 이상의 정수여야 합니다",
                field="expectedDraftRev",
            )
        return raw

    async def _guarded(
        self, action: Callable[[], Awaitable[JSONResponse]]
    ) -> JSONResponse:
        """작성 라우트 공통 예외 → HTTP 응답 변환."""
        try:
            return await action()
        except GuideDocumentError as exc:
            return _error(str(exc), 422, "invalid_document", field=exc.field)
        except GuidePublishError as exc:
            extra = (
                {"brokenLinks": exc.broken_links} if exc.code == "broken_links" else {}
            )
            return _error(str(exc), 422, exc.code, **extra)
        except GuideDraftConflict as exc:
            return _error(
                str(exc),
                409,
                "draft_conflict",
                currentDraftRev=exc.current_draft_rev,
            )
        except GuideLimitExceeded as exc:
            return _error(str(exc), 409, "guide_limit_reached")
        except GuideSnapshotTooLarge as exc:
            return _error(str(exc), 413, "snapshot_too_large")
        except WebInputTooLarge as exc:
            return _error(exc.public_message, 413, exc.code)
        except WebInputError as exc:
            status = exc.status_code if 400 <= exc.status_code < 500 else 422
            return _error(exc.public_message, status, exc.code, **exc.params)
        except UserBuildLimitExceeded as exc:
            return _error(str(exc), 409, "user_build_limit_reached")
        except GuideNotFound:
            return _not_found()
        except SessionGone:
            return _error("빌드 세션을 찾을 수 없습니다", 404, "session_not_found")
        except (
            EngineError,
            HistoryConflict,
            SessionConflict,
        ) as exc:
            return _engine_failure(exc)

    async def create_guide_ep(self, request: Request) -> JSONResponse:
        if limited := self._limits.check(request, "new"):
            return limited
        user = await self._writer(request, allow_pat=True)
        if isinstance(user, JSONResponse):
            return user
        body = await self._json_body(request, _MAX_SMALL_BODY_BYTES)
        if isinstance(body, JSONResponse):
            return body

        async def create() -> JSONResponse:
            game = body.get("game")
            if game not in GUIDE_GAMES:
                raise GuideDocumentError(
                    "game은 poe1 또는 poe2여야 합니다", field="game"
                )
            document = normalize_guide_document(
                {**empty_guide_document(), "title": body.get("title")}, snapshots={}
            )
            stage_title = _optional_label(
                body.get("initialPresetName"), "initialPresetName"
            )
            source_sid = body.get("sourceSessionId")
            stage_xml: dict[str, str] = {}
            if source_sid is not None:
                session = await self._owned_session(
                    request, user, source_sid, game, field="sourceSessionId"
                )
                if isinstance(session, JSONResponse):
                    return session
                capture = await self._run_capture(
                    session, preset=None, preset_label=stage_title
                )
                snapshot = capture.snapshot
                stage = new_stage("stage-1", title=stage_title)
                stage["snapshotId"] = snapshot["snapshotId"]
                stage["linkedPresetName"] = snapshot["presetLabel"]
                document["stages"] = [stage]
                document["snapshots"] = {snapshot["snapshotId"]: snapshot}
                stage_xml[snapshot["snapshotId"]] = capture.xml
            record = await asyncio.to_thread(
                self._store.create_guide,
                author_user_id=user.user_id,
                game=game,
                source_session_id=source_sid,
                document=document,
                stage_xml=stage_xml,
            )
            detail = await self._detail_for(request, record, user)
            return _no_store({"guideId": record.guide_id, "guide": detail}, 201)

        return await self._guarded(create)

    async def save_draft_ep(self, request: Request) -> JSONResponse:
        owned = await self._owned_guide(request, allow_pat=True)
        if isinstance(owned, JSONResponse):
            return owned
        user, record = owned
        body = await self._json_body(request, _MAX_DRAFT_BODY_BYTES)
        if isinstance(body, JSONResponse):
            return body

        async def save() -> JSONResponse:
            if "document" not in body:
                raise GuideDocumentError("document가 필요합니다", field="document")
            expected_rev = self._expected_draft_rev(body)
            saved = await asyncio.to_thread(
                self._store.save_draft,
                record.guide_id,
                body["document"],
                expected_draft_rev=expected_rev,
            )
            detail = await self._detail_for(request, saved, user)
            return _no_store(
                {
                    "guide": detail,
                    "updatedAt": _ms(saved.updated_at),
                    "draftRev": saved.draft_rev,
                }
            )

        return await self._guarded(save)

    async def capture_stage_ep(self, request: Request) -> JSONResponse:
        if limited := self._limits.check(request, "import"):
            return limited
        owned = await self._owned_guide(request, allow_pat=True)
        if isinstance(owned, JSONResponse):
            return owned
        user, record = owned
        body = await self._json_body(request, _MAX_CAPTURE_BODY_BYTES)
        if isinstance(body, JSONResponse):
            return body

        async def capture_stage() -> JSONResponse:
            stage_id = body.get("stageId")
            if not isinstance(stage_id, str) or not STAGE_ID_RE.fullmatch(stage_id):
                raise GuideDocumentError(
                    "stageId 형식이 올바르지 않습니다", field="stageId"
                )
            expected_rev = self._expected_draft_rev(body)
            if expected_rev is not None and record.draft_rev != expected_rev:
                raise GuideDraftConflict(record.draft_rev)
            preset = _preset_arguments(body.get("preset"))
            label = _optional_label(body.get("presetLabel"), "presetLabel")
            has_sid = body.get("sessionId") is not None
            has_pob = body.get("pobInput") is not None
            if has_sid == has_pob:
                raise GuideDocumentError(
                    "sessionId 또는 pobInput 중 정확히 하나만 지정해야 합니다",
                    field="pobInput" if has_pob else "sessionId",
                )
            if has_sid:
                session = await self._owned_session(
                    request, user, body.get("sessionId"), record.game, field="sessionId"
                )
                if isinstance(session, JSONResponse):
                    return session
                capture = await self._run_capture(
                    session, preset=preset, preset_label=label
                )
            else:
                pob_input = body.get("pobInput")
                if not isinstance(pob_input, dict):
                    raise GuideDocumentError(
                        "pobInput은 code, xml, url 중 하나를 담은 JSON 객체여야 합니다",
                        field="pobInput",
                    )
                if set(pob_input) - {"code", "xml", "url"}:
                    raise GuideDocumentError(
                        "pobInput에는 code, xml, url만 사용할 수 있습니다",
                        field="pobInput",
                    )
                present = [
                    k for k in ("code", "xml", "url") if pob_input.get(k) is not None
                ]
                if len(present) != 1:
                    raise GuideDocumentError(
                        "pobInput에는 code, xml, url 중 정확히 하나를 지정해야 합니다",
                        field="pobInput",
                    )
                key = present[0]
                raw_val = pob_input.get(key)
                if not isinstance(raw_val, str) or not raw_val.strip():
                    raise GuideDocumentError(
                        f"pobInput.{key}는 비어 있지 않은 문자열이어야 합니다",
                        field=f"pobInput.{key}",
                    )
                raw_text = (
                    await fetch_pobbin_code(raw_val.strip())
                    if key == "url"
                    else raw_val
                )
                if len(raw_text.encode("utf-8")) > MAX_BUILD_INPUT_BYTES:
                    raise WebInputTooLarge(
                        f"빌드 입력이 최대 크기({MAX_BUILD_INPUT_BYTES:,}바이트)를 초과했습니다"
                    )
                if is_poe2_build_planner_json(raw_text):
                    if record.game != "poe2":
                        return _error(
                            "가이드와 빌드의 게임이 다릅니다", 422, "game_mismatch"
                        )
                    build_data = await asyncio.to_thread(
                        parse_poe2_build_planner_json, raw_text
                    )
                    capture = await self._run_ephemeral_capture(
                        "poe2",
                        lambda eng: eng.import_poe2_build(
                            build_data, name=label or "Guide Stage"
                        ),
                        preset=preset,
                        preset_label=label,
                    )
                else:
                    detected_game, xml_text = await asyncio.to_thread(
                        decode_pob_input,
                        raw_text,
                        game=record.game,  # type: ignore[arg-type]
                    )
                    if detected_game != record.game:
                        return _error(
                            "가이드와 빌드의 게임이 다릅니다", 422, "game_mismatch"
                        )
                    capture = await self._run_ephemeral_capture(
                        record.game,
                        lambda eng: eng.load_xml(xml_text, label or "Guide Stage"),
                        preset=preset,
                        preset_label=label,
                    )
            saved = await asyncio.to_thread(
                self._store.put_stage_snapshot,
                record.guide_id,
                stage_id=stage_id,
                snapshot=capture.snapshot,
                xml_text=capture.xml,
                stage_title=label,
                expected_draft_rev=expected_rev,
            )
            detail = await self._detail_for(request, saved, user)
            return _no_store(
                {
                    "snapshot": capture.snapshot,
                    "displaced": capture.displaced,
                    "guide": detail,
                }
            )

        return await self._guarded(capture_stage)

    def _inspect_draft(
        self, game: str, draft: Mapping[str, Any]
    ) -> tuple[bool, bool, list[dict[str, str]]]:
        """발행 가능 조건(제목·스냅샷·깨진 링크)을 validate와 publish가 동일한 규칙으로 판정한다."""
        missing_title = not str(draft.get("title") or "").strip()
        missing_snapshot = not bool(draft.get("snapshots"))
        broken = validate_guide_links(
            draft,
            self._db_store,
            game=game,
            layout_node_ids=self._layout_node_ids(game),
        )
        return missing_title, missing_snapshot, broken

    def _publish_check(self, game: str) -> Callable[[dict[str, Any]], None]:
        def check(draft: dict[str, Any]) -> None:
            missing_title, missing_snapshot, broken = self._inspect_draft(game, draft)
            if missing_title:
                raise GuidePublishError(
                    "missing_title", "제목을 입력해야 발행할 수 있습니다"
                )
            if missing_snapshot:
                raise GuidePublishError(
                    "missing_snapshot",
                    "캡처한 단계가 하나 이상 있어야 발행할 수 있습니다",
                )
            if broken:
                raise GuidePublishError(
                    "broken_links",
                    f"깨진 링크 {len(broken)}개를 고쳐야 발행할 수 있습니다",
                    broken_links=broken,
                )

        return check

    async def validate_ep(self, request: Request) -> JSONResponse:
        owned = await self._owned_guide(request, documents=True, allow_pat=True)
        if isinstance(owned, JSONResponse):
            return owned
        _, record = owned
        draft = record.draft or {}
        missing_title, missing_snapshot, broken = await asyncio.to_thread(
            self._inspect_draft, record.game, draft
        )
        return _no_store(
            {
                "valid": not missing_title and not missing_snapshot and not broken,
                "missingTitle": missing_title,
                "missingSnapshot": missing_snapshot,
                "brokenLinks": broken,
                "draftRev": record.draft_rev,
            }
        )

    async def publish_ep(self, request: Request) -> JSONResponse:
        owned = await self._owned_guide(request, allow_pat=True)
        if isinstance(owned, JSONResponse):
            return owned
        user, record = owned
        body = await self._json_body(request, _MAX_SMALL_BODY_BYTES)
        if isinstance(body, JSONResponse):
            return body

        async def publish() -> JSONResponse:
            visibility = body.get("visibility")
            if visibility not in PUBLISHED_VISIBILITIES:
                raise GuideDocumentError(
                    "visibility는 public 또는 unlisted여야 합니다", field="visibility"
                )
            expected_rev = self._expected_draft_rev(body)
            published = await asyncio.to_thread(
                self._store.publish,
                record.guide_id,
                visibility=visibility,
                check=self._publish_check(record.game),
                expected_draft_rev=expected_rev,
            )
            detail = await self._detail_for(request, published, user)
            return _no_store(
                {"guide": detail, "publishedAt": _ms(published.published_at)}
            )

        return await self._guarded(publish)

    async def unpublish_ep(self, request: Request) -> JSONResponse:
        owned = await self._owned_guide(request, allow_pat=True)
        if isinstance(owned, JSONResponse):
            return owned
        user, record = owned
        body = await self._json_body(request, _MAX_SMALL_BODY_BYTES, allow_empty=True)
        if isinstance(body, JSONResponse):
            return body

        async def unpublish() -> JSONResponse:
            expected_rev = self._expected_draft_rev(body)
            updated = await asyncio.to_thread(
                self._store.unpublish,
                record.guide_id,
                expected_draft_rev=expected_rev,
            )
            return _no_store({"guide": await self._detail_for(request, updated, user)})

        return await self._guarded(unpublish)

    async def delete_guide_ep(self, request: Request) -> JSONResponse:
        owned = await self._owned_guide(request, allow_pat=False)
        if isinstance(owned, JSONResponse):
            return owned
        _, record = owned
        deleted = await asyncio.to_thread(self._store.delete_guide, record.guide_id)
        if not deleted:
            return _not_found()
        return _no_store({"deleted": True})

    # -- 라우트: 독자 행동 ----------------------------------------------------

    async def like_ep(self, request: Request) -> JSONResponse:
        if limited := self._limits.check(request, LIKE_RATE_ACTION):
            return limited
        if self._auth.has_authorization_header(request):
            return _error(
                "추천은 API 토큰으로 수행할 수 없습니다", 403, "cookie_auth_required"
            )
        if not same_origin(request, self._scheme(request)):
            return _error("다른 출처에서는 추천할 수 없습니다", 403, "cross_origin")
        guide_id = request.path_params["guide_id"]
        if not GUIDE_ID_RE.fullmatch(guide_id):
            return _not_found()
        user = await self._auth.resolve_user(request)
        if user is not None and user.status != "active":
            return _error("정지된 계정은 추천할 수 없습니다", 403, "account_suspended")
        record = await asyncio.to_thread(self._store.get_guide, guide_id)
        if record is None or not record.is_readable_by_public:
            return _not_found()
        if self._is_author(record, user):
            return _error("자기 가이드는 추천할 수 없습니다", 403, "own_guide")
        try:
            liked, likes = await asyncio.to_thread(
                self._store.toggle_like, guide_id, self._viewer_hash(request, user)
            )
        except GuideNotFound:
            return _not_found()
        return _no_store({"liked": liked, "likes": likes})

    async def fork_stage_ep(self, request: Request) -> Response:
        if limited := self._limits.check(request, "import"):
            return limited
        if self._auth.has_authorization_header(request):
            return _error(
                "빌드 복사(Fork)는 API 토큰으로 수행할 수 없습니다",
                403,
                "cookie_auth_required",
            )
        guide_id = request.path_params["guide_id"]
        stage_id = request.path_params["stage_id"]
        if not GUIDE_ID_RE.fullmatch(guide_id) or not STAGE_ID_RE.fullmatch(stage_id):
            return _not_found()
        user = await self._auth.resolve_user(request)
        record = await asyncio.to_thread(
            self._store.get_guide, guide_id, include_documents=True
        )
        if record is None or record.published is None:
            return _not_found()
        if not record.is_readable_by_public and not self._is_author(record, user):
            return _not_found()
        document = record.published
        stage = next((s for s in document["stages"] if s["stageId"] == stage_id), None)
        if stage is None:
            return _error("발행본에 그 단계가 없습니다", 404, "stage_not_found")
        snapshot_id = stage.get("snapshotId")
        if not snapshot_id:
            return _error(
                "그 단계에는 캡처한 빌드가 없습니다", 404, "stage_has_no_snapshot"
            )
        xml = await asyncio.to_thread(
            self._store.stage_xml, guide_id, snapshot_id, published=True
        )
        if xml is None:
            # 발행할 때 스냅샷과 XML을 함께 복사한다. 없으면 저장소가 깨진 것이다.
            raise RuntimeError(f"발행된 단계 XML이 없습니다: {guide_id}/{snapshot_id}")
        name = (
            " · ".join(part for part in (document["title"], stage["title"]) if part)[
                :120
            ]
            or "Guide Build"
        )
        owner_token, owner_hash = self._owner_cookies.issue(request)
        try:
            session = await asyncio.to_thread(
                self._sessions.create_from_xml,
                xml,
                game=record.game,  # type: ignore[arg-type]
                name=name,
                owner_hash=owner_hash,
                owner_user_id=user.user_id if user is not None else None,
            )
        except UserBuildLimitExceeded as exc:
            return _error(str(exc), 409, "user_build_limit_reached")
        except (EngineError, HistoryConflict, SessionConflict) as exc:
            return _engine_failure(exc)
        response = JSONResponse(
            {
                "sessionId": session.session_id,
                "game": session.game,
                "url": f"/b/{session.session_id}",
            },
            status_code=201,
            headers={
                "Cache-Control": "no-store",
                "X-PoB-Session-Access": "owner",
                "X-PoB-Session-Scope": "account" if user is not None else "guest",
            },
        )
        return self._owner_cookies.attach(response, request, owner_token)

    # -- OG 카드 및 리치 SSR ------------------------------------------------

    def _resolve_ssr_entity(
        self,
        game: str,
        doc: Mapping[str, Any],
        kind: str,
        target: str,
        custom_label: str,
        lang: str,
    ) -> tuple[str, str | None]:
        """본문 인라인 엔티티 토큰([[item:...]] 등)을 표시 이름과 내부 도감 링크로 변환한다."""
        if not target:
            return custom_label or "", None

        if kind in _DB_LINK_SECTIONS:
            section = _DB_LINK_SECTIONS[kind]
            try:
                resolved = self._db_store.resolve_view_label(
                    game,  # type: ignore[arg-type]
                    section,
                    target,
                )
            except Exception:
                resolved = None
            if resolved is not None:
                en_name, ko_name = resolved
                label = (ko_name or en_name) if lang == "ko" else en_name
                href = _ssr_lang_path(
                    f"/db/{game}/{section}/{quote(target, safe='')}", lang
                )
                return label, href
            return custom_label or target, None

        if kind == "passive":
            node_text, has_at, version = target.partition("@")
            snapshots = doc.get("snapshots") or {}
            if isinstance(snapshots, Mapping):
                for snap in snapshots.values():
                    if not isinstance(snap, Mapping):
                        continue
                    if has_at and snap.get("treeVersion") != version:
                        continue
                    dyn = (snap.get("tree") or {}).get("dynamicNodes") or {}
                    entry = dyn.get(node_text) if isinstance(dyn, Mapping) else None
                    if isinstance(entry, Mapping):
                        dyn_name = str(entry.get("name") or "").strip()
                        if dyn_name:
                            return dyn_name, None
            if node_text.isdecimal():
                lookup_id = f"{version}:{node_text}" if has_at else node_text
                try:
                    resolved = self._db_store.resolve_view_label(
                        game,  # type: ignore[arg-type]
                        "passives",
                        lookup_id,
                    )
                except Exception:
                    resolved = None
                if resolved is not None:
                    en_name, ko_name = resolved
                    label = (ko_name or en_name) if lang == "ko" else en_name
                    href = _ssr_lang_path(
                        f"/db/{game}/passives/{quote(node_text, safe='')}", lang
                    )
                    return label, href
            fallback = (
                custom_label
                or (f"Passive #{node_text}" if node_text.isdecimal() else target)
            )
            return fallback, None

        if kind == "slot":
            stage_id, sep, slot_name = target.partition("/")
            if sep and stage_id and slot_name:
                snapshot = _find_stage_snapshot(doc, stage_id)
                if snapshot is not None:
                    for slot in snapshot.get("slots") or []:
                        if isinstance(slot, Mapping) and slot.get("name") == slot_name:
                            item = slot.get("item")
                            if isinstance(item, Mapping):
                                name = str(
                                    item.get("title") or item.get("name") or ""
                                ).strip()
                                if name:
                                    return name, None
                            break
            return custom_label or slot_name or target, None

        if kind == "skill":
            stage_id, sep, group_str = target.partition("/")
            if sep and stage_id and group_str.isdecimal():
                snapshot = _find_stage_snapshot(doc, stage_id)
                if snapshot is not None:
                    groups = (snapshot.get("skills") or {}).get("groups") or []
                    group = next(
                        (
                            g
                            for g in groups
                            if isinstance(g, Mapping) and g.get("index") == int(group_str)
                        ),
                        None,
                    )
                    if group is not None:
                        gem_name = _main_active_gem_name(group)
                        if gem_name:
                            return gem_name, None
            return custom_label or target, None

        return custom_label or target, None

    def _render_ssr_text(
        self,
        text: str,
        *,
        game: str,
        doc: Mapping[str, Any],
        lang: str,
        as_html: bool,
    ) -> str:
        """인라인 [[kind:target]] 토큰을 HTML 링크 또는 깨끗한 평문으로 치환한다."""
        if not text:
            return ""
        parts: list[str] = []
        cursor = 0
        for match in _LINK_TOKEN_RE.finditer(text):
            kind, sep, rest = match.group(1).partition(":")
            kind_norm = kind.strip().lower()
            if not sep or kind_norm not in _SSR_LINK_KINDS:
                continue
            prefix = text[cursor : match.start()]
            if prefix:
                parts.append(escape(prefix) if as_html else prefix)
            target_raw, _, label_raw = rest.partition("|")
            display, href = self._resolve_ssr_entity(
                game,
                doc,
                kind_norm,
                target_raw.strip(),
                label_raw.strip(),
                lang,
            )
            if as_html:
                if href:
                    parts.append(
                        f'<a href="{escape(href, quote=True)}">{escape(display)}</a>'
                    )
                else:
                    parts.append(escape(display))
            else:
                parts.append(display)
            cursor = match.end()
        tail = text[cursor:]
        if tail:
            parts.append(escape(tail) if as_html else tail)
        return "".join(parts)

    def _render_ssr_blocks(
        self,
        text: str,
        *,
        game: str,
        doc: Mapping[str, Any],
        lang: str,
    ) -> str:
        """여러 줄 본문(소제목·목록·문단)을 시맨틱 HTML 블록으로 렌더링한다."""
        if not text or not text.strip():
            return ""
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        blocks: list[str] = []
        idx = 0
        while idx < len(lines):
            stripped = lines[idx].strip()
            if not stripped:
                idx += 1
                continue
            heading_match = _MD_HEADING_RE.match(stripped)
            if heading_match:
                level = min(4, len(heading_match.group(1)) + 1)
                inner = self._render_ssr_text(
                    heading_match.group(2), game=game, doc=doc, lang=lang, as_html=True
                )
                blocks.append(f"<h{level}>{inner}</h{level}>")
                idx += 1
                continue
            list_match = _MD_LIST_RE.match(stripped)
            if list_match:
                ordered = list_match.group(2) is not None
                tag = "ol" if ordered else "ul"
                items: list[str] = []
                while idx < len(lines):
                    cur = _MD_LIST_RE.match(lines[idx].strip())
                    if not cur or (cur.group(2) is not None) != ordered:
                        break
                    item_html = self._render_ssr_text(
                        cur.group(3), game=game, doc=doc, lang=lang, as_html=True
                    )
                    items.append(f"<li>{item_html}</li>")
                    idx += 1
                blocks.append(f"<{tag}>{''.join(items)}</{tag}>")
                continue
            para_lines: list[str] = []
            while idx < len(lines):
                cur_line = lines[idx].strip()
                if (
                    not cur_line
                    or _MD_HEADING_RE.match(cur_line)
                    or _MD_LIST_RE.match(cur_line)
                ):
                    break
                para_lines.append(
                    self._render_ssr_text(
                        cur_line, game=game, doc=doc, lang=lang, as_html=True
                    )
                )
                idx += 1
            if para_lines:
                blocks.append(f"<p>{'<br />'.join(para_lines)}</p>")
        return "".join(blocks)

    def _build_guide_ssr_body(
        self,
        record: GuideRecord,
        meta: Mapping[str, Any],
        doc: Mapping[str, Any],
        *,
        author_name: str,
        lang: str,
    ) -> str:
        """가이드 발행본의 시맨틱 SSR 본문(<main class="pob-ssr-shell">)을 조립한다."""
        is_ko = lang == "ko"
        game = record.game
        game_en, game_ko = _GAME_FULL_LABELS.get(game, ("Path of Exile", "패스 오브 엑자일"))
        game_label = game_ko if is_ko else game_en

        title_text = str(meta.get("title") or "")
        subtitle_text = str(meta.get("subtitle") or "")
        class_name = str(meta.get("className") or "")
        ascendancy = str(meta.get("ascendancy") or "")
        main_skill = str(meta.get("mainSkill") or "")
        patch_version = str(meta.get("patchVersion") or "")
        source_author = str(doc.get("sourceAuthor") or "").strip()
        source_url = str(doc.get("sourceUrl") or "").strip()

        parts: list[str] = [f"<h1>{escape(title_text)}</h1>"]
        if subtitle_text:
            parts.append(f"<p>{escape(subtitle_text)}</p>")

        # 빌드 요약 정보(게임·직업·주력 스킬·패치·핵심 스탯·작성자/원작자 출처)
        facts: list[tuple[str, str]] = [
            ("게임" if is_ko else "Game", escape(game_label)),
        ]
        if ascendancy or class_name:
            char_text = (
                f"{class_name} ({ascendancy})"
                if class_name and ascendancy
                else (ascendancy or class_name)
            )
            facts.append(("클래스" if is_ko else "Class", escape(char_text)))
        if main_skill:
            facts.append(("주력 스킬" if is_ko else "Main Skill", escape(main_skill)))
        if patch_version:
            facts.append(("패치 버전" if is_ko else "Patch", escape(patch_version)))

        stats = meta.get("keyStats") or {}
        stat_pairs = [
            f"{caption} {_card_number(stats[key])}"
            for key, caption in (
                ("dps", "DPS"),
                ("ehp", "EHP"),
                ("life", "Life"),
                ("es", "ES"),
            )
            if key in stats
        ]
        if stat_pairs:
            facts.append(
                ("핵심 스탯" if is_ko else "Key Stats", escape(" · ".join(stat_pairs)))
            )
        if author_name:
            facts.append(("작성자" if is_ko else "Author", escape(author_name)))
        if source_author:
            facts.append(
                ("원작자" if is_ko else "Original Creator", escape(source_author))
            )
        if source_url:
            facts.append(
                (
                    "원본 출처" if is_ko else "Source",
                    f'<a href="{escape(source_url, quote=True)}" rel="noopener noreferrer nofollow">{escape(source_url)}</a>',
                )
            )
        facts_html = "".join(f"<dt>{escape(k)}</dt><dd>{v}</dd>" for k, v in facts)
        parts.append(
            f"<section><h2>{'빌드 요약' if is_ko else 'Build Overview'}</h2><dl>{facts_html}</dl></section>"
        )

        tags = [str(t) for t in (meta.get("tags") or []) if t]
        if tags:
            tag_items = "".join(f"<li>{escape(t)}</li>" for t in tags)
            parts.append(
                f"<section><h2>{'태그' if is_ko else 'Tags'}</h2><ul>{tag_items}</ul></section>"
            )

        overview_html = self._render_ssr_blocks(
            str(doc.get("overview") or ""), game=game, doc=doc, lang=lang
        )
        if overview_html:
            parts.append(
                f"<section><h2>{'공략 개요' if is_ko else 'Guide Overview'}</h2>{overview_html}</section>"
            )

        audience_html = self._render_ssr_blocks(
            str(doc.get("audience") or ""), game=game, doc=doc, lang=lang
        )
        if audience_html:
            parts.append(
                f"<section><h2>{'추천 대상' if is_ko else 'Target Audience'}</h2>{audience_html}</section>"
            )

        req_html = self._render_ssr_blocks(
            str(doc.get("requirements") or ""), game=game, doc=doc, lang=lang
        )
        if req_html:
            parts.append(
                f"<section><h2>{'필수 조건' if is_ko else 'Requirements'}</h2>{req_html}</section>"
            )

        pros = [str(p) for p in (doc.get("pros") or []) if str(p).strip()]
        cons = [str(c) for c in (doc.get("cons") or []) if str(c).strip()]
        if pros or cons:
            pros_cons_html: list[str] = []
            if pros:
                pro_lis = "".join(
                    f"<li>{self._render_ssr_text(p, game=game, doc=doc, lang=lang, as_html=True)}</li>"
                    for p in pros
                )
                pros_cons_html.append(
                    f"<h3>{'장점' if is_ko else 'Pros'}</h3><ul>{pro_lis}</ul>"
                )
            if cons:
                con_lis = "".join(
                    f"<li>{self._render_ssr_text(c, game=game, doc=doc, lang=lang, as_html=True)}</li>"
                    for c in cons
                )
                pros_cons_html.append(
                    f"<h3>{'단점' if is_ko else 'Cons'}</h3><ul>{con_lis}</ul>"
                )
            parts.append(
                f"<section><h2>{'장단점' if is_ko else 'Pros & Cons'}</h2>{''.join(pros_cons_html)}</section>"
            )

        stages = [s for s in (doc.get("stages") or []) if isinstance(s, Mapping)]
        if stages:
            stage_blocks: list[str] = []
            for st in stages:
                st_title = str(st.get("title") or st.get("stageId") or "")
                lvl_range = str(st.get("levelRange") or "").strip()
                heading_label = f"{st_title} ({lvl_range})" if lvl_range else st_title
                st_parts = [f"<h3>{escape(heading_label)}</h3>"]
                goal_html = self._render_ssr_blocks(
                    str(st.get("goal") or ""), game=game, doc=doc, lang=lang
                )
                if goal_html:
                    st_parts.append(goal_html)
                changes_html = self._render_ssr_blocks(
                    str(st.get("changes") or ""), game=game, doc=doc, lang=lang
                )
                if changes_html:
                    st_parts.append(changes_html)
                checklist = [
                    str(item)
                    for item in (st.get("checklist") or [])
                    if str(item).strip()
                ]
                if checklist:
                    chk_lis = "".join(
                        f"<li>{self._render_ssr_text(item, game=game, doc=doc, lang=lang, as_html=True)}</li>"
                        for item in checklist
                    )
                    st_parts.append(f"<ul>{chk_lis}</ul>")
                notes_html = self._render_ssr_blocks(
                    str(st.get("notes") or ""), game=game, doc=doc, lang=lang
                )
                if notes_html:
                    st_parts.append(notes_html)
                stage_blocks.append(f"<article>{''.join(st_parts)}</article>")
            parts.append(
                f"<section><h2>{'단계별 성장 및 세팅' if is_ko else 'Leveling & Progression Stages'}</h2>{''.join(stage_blocks)}</section>"
            )

        faq_entries = [
            f
            for f in (doc.get("faq") or [])
            if isinstance(f, Mapping) and (str(f.get("q") or "").strip() or str(f.get("a") or "").strip())
        ]
        if faq_entries:
            faq_items = "".join(
                f"<dt>{self._render_ssr_text(str(entry.get('q') or ''), game=game, doc=doc, lang=lang, as_html=True)}</dt>"
                f"<dd>{self._render_ssr_text(str(entry.get('a') or ''), game=game, doc=doc, lang=lang, as_html=True)}</dd>"
                for entry in faq_entries
            )
            parts.append(
                f"<section><h2>{'자주 묻는 질문 (FAQ)' if is_ko else 'Frequently Asked Questions'}</h2><dl>{faq_items}</dl></section>"
            )

        # 내부 크롤링 및 사용자 탐색용 링크
        nav_links = [
            (
                "빌드 가이드 목록" if is_ko else "All Build Guides",
                _ssr_lang_path("/guides", lang),
            ),
            (
                "PoE 2 정복전 아틀라스" if is_ko else "PoE 2 War Atlas",
                _ssr_lang_path("/war", lang),
            ),
            (
                f"{_GAME_LABELS[game]} 아이템 DB" if is_ko else f"{_GAME_LABELS[game]} Items DB",
                _ssr_lang_path(f"/db/{game}/items", lang),
            ),
        ]
        nav_html = " · ".join(
            f'<a href="{escape(href, quote=True)}">{escape(lbl)}</a>'
            for lbl, href in nav_links
        )
        parts.append(
            f'<nav aria-label="{"관련 페이지" if is_ko else "Related Pages"}">{nav_html}</nav>'
        )
        return "".join(parts)

    def render_guide_og_page(
        self, index_html: Path, guide_id: str
    ) -> HTMLResponse | None:
        """/g/<id> 공유 카드 및 리치 SSR: 발행본 메타데이터·시맨틱 HTML·JSON-LD를 주입한다."""
        if not GUIDE_ID_RE.fullmatch(guide_id):
            return None
        try:
            record = self._store.get_guide(guide_id, include_documents=True)
            if (
                record is None
                or not record.is_readable_by_public
                or record.published_meta is None
            ):
                return None
            meta = record.published_meta
            doc = record.published if isinstance(record.published, Mapping) else {}
            lang = _guide_ssr_lang(meta, doc)
            og_locale = "ko_KR" if lang == "ko" else "en_US"
            profiles = self._author_profiles([record.author_user_id])
            author_name = profiles[record.author_user_id][0]

            character = meta["ascendancy"] or meta["className"]
            label = " · ".join(
                part
                for part in (
                    f"[{_GAME_LABELS[record.game]}]",
                    character,
                    meta["mainSkill"],
                )
                if part
            )
            title_suffix = "공략 | PoB Agent" if lang == "ko" else "Build Guide | PoB Agent"
            raw_title = (
                f"{meta['title']} — {label} {title_suffix}"
                if label
                else f"{meta['title']} — {title_suffix}"
            )
            title = escape(raw_title)
            stats = meta["keyStats"]
            parts = [
                f"{caption} {_card_number(stats[key])}"
                for key, caption in (
                    ("dps", "DPS"),
                    ("ehp", "EHP"),
                    ("life", "Life"),
                    ("es", "ES"),
                )
                if key in stats
            ]
            raw_description = (
                " · ".join(
                    part for part in (meta["subtitle"], " · ".join(parts)) if part
                )
                or label
                or meta["title"]
            )
            description = escape(_compact_text(raw_description, limit=200))
            url = f"{_PUBLIC_ORIGIN}/g/" + quote(guide_id, safe="")

            # JSON-LD(Article, BreadcrumbList, FAQPage) 구성
            source_author = str(doc.get("sourceAuthor") or "").strip()
            source_url = str(doc.get("sourceUrl") or "").strip()
            ld_author: dict[str, Any] = {
                "@type": "Person",
                "name": source_author or author_name,
            }
            if source_author and source_url:
                ld_author["url"] = source_url

            keywords_list = list(
                dict.fromkeys(
                    k
                    for k in (
                        *[str(t) for t in (meta.get("tags") or [])],
                        _GAME_LABELS[record.game],
                        meta.get("className"),
                        meta.get("ascendancy"),
                        meta.get("mainSkill"),
                    )
                    if k
                )
            )
            overview_plain = self._render_ssr_text(
                str(doc.get("overview") or ""),
                game=record.game,
                doc=doc,
                lang=lang,
                as_html=False,
            )
            article_desc = _compact_text(
                raw_description if meta.get("subtitle") else (overview_plain or raw_description),
                limit=260,
            )
            article_ld: dict[str, Any] = {
                "@context": "https://schema.org",
                "@type": "Article",
                "headline": meta["title"],
                "description": article_desc,
                "author": ld_author,
                "publisher": {
                    "@type": "Organization",
                    "name": "POB AGENT",
                    "url": _PUBLIC_ORIGIN,
                },
                "image": _OG_IMAGE_URL,
                "keywords": ", ".join(keywords_list),
                "mainEntityOfPage": {"@type": "WebPage", "@id": url},
                "inLanguage": lang,
            }
            if published_iso := _iso_utc(record.published_at or record.created_at):
                article_ld["datePublished"] = published_iso
            if modified_iso := _iso_utc(record.updated_at):
                article_ld["dateModified"] = modified_iso

            breadcrumb_ld = {
                "@context": "https://schema.org",
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": 1,
                        "name": "POB AGENT",
                        "item": f"{_PUBLIC_ORIGIN}/",
                    },
                    {
                        "@type": "ListItem",
                        "position": 2,
                        "name": "가이드" if lang == "ko" else "Guides",
                        "item": f"{_PUBLIC_ORIGIN}/guides",
                    },
                    {
                        "@type": "ListItem",
                        "position": 3,
                        "name": meta["title"],
                        "item": url,
                    },
                ],
            }

            json_lds: list[dict[str, Any]] = [article_ld, breadcrumb_ld]
            faq_questions: list[dict[str, Any]] = []
            for entry in doc.get("faq") or []:
                if not isinstance(entry, Mapping):
                    continue
                q_plain = self._render_ssr_text(
                    str(entry.get("q") or ""),
                    game=record.game,
                    doc=doc,
                    lang=lang,
                    as_html=False,
                ).strip()
                a_plain = self._render_ssr_text(
                    str(entry.get("a") or ""),
                    game=record.game,
                    doc=doc,
                    lang=lang,
                    as_html=False,
                ).strip()
                if q_plain and a_plain:
                    faq_questions.append(
                        {
                            "@type": "Question",
                            "name": q_plain,
                            "acceptedAnswer": {
                                "@type": "Answer",
                                "text": a_plain,
                            },
                        }
                    )
            if faq_questions:
                json_lds.append(
                    {
                        "@context": "https://schema.org",
                        "@type": "FAQPage",
                        "mainEntity": faq_questions,
                    }
                )

            tags = (
                f"<title>{title}</title>\n"
                f'<meta name="description" content="{description}" />\n'
                f'<meta property="og:type" content="article" />\n'
                f'<meta property="og:locale" content="{og_locale}" />\n'
                f'<meta property="og:title" content="{title}" />\n'
                f'<meta property="og:description" content="{description}" />\n'
                f'<meta property="og:url" content="{url}" />\n'
                f'<meta property="og:image" content="{_OG_IMAGE_URL}" />\n'
                f'<meta name="twitter:title" content="{title}" />\n'
                f'<meta name="twitter:description" content="{description}" />\n'
                f'<meta name="twitter:image" content="{_OG_IMAGE_URL}" />\n'
                f'<link rel="canonical" href="{url}" />\n'
            )
            if record.visibility == "unlisted":
                tags += '<meta name="robots" content="noindex" />\n'
            for ld in json_lds:
                tags += _json_ld_tag(ld)

            head, end, body = index_html.read_text(encoding="utf-8").partition(
                "</head>"
            )
            if not end:
                return HTMLResponse(head, headers={"Cache-Control": "no-store"})
            if _HTML_LANG_RE.search(head):
                head = _HTML_LANG_RE.sub(rf"\g<1>{lang}\g<3>", head, count=1)
            else:
                head = re.sub(
                    r"<html\b", f'<html lang="{lang}"', head, count=1, flags=re.I
                )

            semantic_body = self._build_guide_ssr_body(
                record,
                meta,
                doc,
                author_name=author_name,
                lang=lang,
            )
            if semantic_body and _EMPTY_ROOT_RE.search(body):
                ssr_block = (
                    '<div id="root">'
                    '<main class="pob-ssr-shell" style="min-height:100vh;background:#08080a;color:#e4dfd3;padding:32px 24px;font-family:system-ui,sans-serif">'
                    f"{semantic_body}"
                    "</main></div>"
                )
                body = _EMPTY_ROOT_RE.sub(lambda _: ssr_block, body, count=1)

            return HTMLResponse(
                _OG_TAGS.sub("", head) + tags + end + body,
                headers={"Cache-Control": "no-store"},
            )
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError) as exc:
            _LOG.warning("Guide card unavailable (%s)", type(exc).__name__)
            return None

    def routes(self) -> list[Route]:
        return [
            Route("/api/guides", self.list_guides_ep, methods=["GET"]),
            Route("/api/guides", self.create_guide_ep, methods=["POST"]),
            Route("/api/me/guides", self.my_guides_ep, methods=["GET"]),
            Route("/api/guides/{guide_id}", self.get_guide_ep, methods=["GET"]),
            Route("/api/guides/{guide_id}", self.delete_guide_ep, methods=["DELETE"]),
            Route(
                "/api/guides/{guide_id}/tree-layout/{tree_version}",
                self.tree_layout_ep,
                methods=["GET"],
            ),
            Route("/api/guides/{guide_id}/draft", self.save_draft_ep, methods=["PUT"]),
            Route(
                "/api/guides/{guide_id}/capture-stage",
                self.capture_stage_ep,
                methods=["POST"],
            ),
            Route(
                "/api/guides/{guide_id}/validate",
                self.validate_ep,
                methods=["POST"],
            ),
            Route("/api/guides/{guide_id}/publish", self.publish_ep, methods=["POST"]),
            Route(
                "/api/guides/{guide_id}/unpublish", self.unpublish_ep, methods=["POST"]
            ),
            Route("/api/guides/{guide_id}/like", self.like_ep, methods=["POST"]),
            Route(
                "/api/guides/{guide_id}/stages/{stage_id}/fork",
                self.fork_stage_ep,
                methods=["POST"],
            ),
        ]


def _card_number(value: float) -> str:
    if not math.isfinite(value):
        return "-"
    for unit, scale in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(value) >= scale:
            return f"{value / scale:.1f}{unit}"
    return f"{value:,.0f}"


def _guide_ssr_lang(meta: Mapping[str, Any], doc: Mapping[str, Any]) -> str:
    """제목·부제·개요에 한글이 포함되면 'ko', 아니면 'en'을 반환한다."""
    for field in (meta.get("title"), meta.get("subtitle"), doc.get("overview")):
        if isinstance(field, str) and _HANGUL_RE.search(field):
            return "ko"
    return "en"


def _iso_utc(timestamp: float | None) -> str | None:
    if timestamp is None or not math.isfinite(timestamp):
        return None
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _json_ld_tag(payload: Any) -> str:
    # HTML </script> 조기 종료 인젝션을 막기 위해 '<'를 이스케이프한다.
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    return f'<script type="application/ld+json">{raw}</script>\n'


def _compact_text(text: str, limit: int = 200) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _ssr_lang_path(path: str, lang: str) -> str:
    if lang != "ko":
        return path
    sep = "&" if "?" in path else "?"
    return f"{path}{sep}lang=ko"


def _find_stage_snapshot(
    doc: Mapping[str, Any], stage_id: str
) -> Mapping[str, Any] | None:
    stages = doc.get("stages") or []
    snapshots = doc.get("snapshots") or {}
    if not isinstance(stages, list) or not isinstance(snapshots, Mapping):
        return None
    stage = next(
        (s for s in stages if isinstance(s, Mapping) and s.get("stageId") == stage_id),
        None,
    )
    if stage is None:
        return None
    snap = snapshots.get(stage.get("snapshotId") or "")
    return snap if isinstance(snap, Mapping) else None


def _main_active_gem_name(group: Mapping[str, Any]) -> str:
    gems = [
        g
        for g in (group.get("gems") or [])
        if isinstance(g, Mapping) and g.get("enabled") is not False and not g.get("support")
    ]
    selected = group.get("mainActiveSkill")
    if isinstance(selected, int) and 1 <= selected <= len(gems):
        name = str(gems[selected - 1].get("name") or "").strip()
        if name:
            return name
    if gems:
        name = str(gems[0].get("name") or "").strip()
        if name:
            return name
    return str(group.get("label") or "").strip()
