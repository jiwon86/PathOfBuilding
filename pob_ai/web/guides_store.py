"""빌드 공략 가이드 저장소(SQLite WAL)와 가이드 문서 규칙.

- guides: 가이드 한 편. 초안(draft_json)과 발행본(published_json)을 따로 둔다.
  목록·검색 열(title, ascendancy 등)은 마지막 발행본 기준이고, 작성자 목록은 draft_meta_json을 쓴다.
- guide_stage_xml: 단계 스냅샷마다 복사용 PoB XML. <Import>의 계정·캐릭터 식별 속성을 지운 것만 저장하고,
  초안(is_published=0)과 발행본(is_published=1)을 나눠 둔다.
- guide_likes / guide_views: 추천(투표자당 1회)과 조회(조회자·UTC 일자당 1회).
  투표자·조회자는 저장소 비밀키 HMAC 값으로만 남긴다.
- guide_tree_layouts: 캡처한 트리 버전의 정적 레이아웃. PoB가 새 트리로 넘어가도 워커 없이 옛 가이드를 그린다.

단계 스냅샷은 서버가 캡처한 것만 문서에 들어간다. 클라이언트가 보낸 snapshots는 무시한다.
"""

from __future__ import annotations

from collections import Counter, OrderedDict
from collections.abc import Callable, Iterator, Mapping, Set
from contextlib import closing, contextmanager
from dataclasses import dataclass
import hmac
import json
import math
from pathlib import Path
import re
import secrets
import sqlite3
from threading import RLock
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit
import xml.etree.ElementTree as ET

from .sqlite_wal import enable_wal

if TYPE_CHECKING:
    from .db_store import DbStore

GUIDES_DB_FILENAME = "guides.sqlite3"
SNAPSHOT_SCHEMA_VERSION = 1
GUIDE_GAMES = ("poe1", "poe2")
GUIDE_VISIBILITIES = ("draft", "unlisted", "public")
PUBLISHED_VISIBILITIES = ("unlisted", "public")
GUIDE_SORTS = ("latest", "likes", "views")
RATING_KEYS = ("mapping", "bossing", "defense", "budget", "leveling")
LINK_KINDS = ("item", "gem", "socketable", "passive", "slot", "skill")
MAX_GUIDES_PER_AUTHOR = 50
MAX_STAGES = 20
MAX_PAGE_SIZE = 50
_PREVIEW_CACHE_SIZE = 4 * MAX_PAGE_SIZE

GUIDE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,40}$")
STAGE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
SNAPSHOT_ID_RE = re.compile(r"^[a-f0-9]{16}$")
TREE_VERSION_RE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")

_BUSY_SECONDS = 30
_DAY_SECONDS = 86400
# 조회 중복 제거 행은 이틀만 둔다(같은 날 재조회만 막으면 된다).
_VIEW_RETENTION_DAYS = 2
_FORBIDDEN_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YOUTUBE_PATH_RE = re.compile(r"^/(?:embed|shorts|live)/([^/]+)/?$")
_YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com"})
_YOUTU_BE_HOSTS = frozenset({"youtu.be", "www.youtu.be"})
_PRIVATE_IMPORT_ATTRS = frozenset(
    {"lastaccounthash", "lastcharacterhash", "lastrealm", "lastleague", "importlink"}
)
# 따옴표 안의 '>'까지 고려해 <Import ...> 시작 태그 하나를 잡는다.
_IMPORT_TAG_RE = re.compile(r"""<\s*import\b(?:[^>"']|"[^"]*"|'[^']*')*>""", re.I)
_TAG_ATTR_RE = re.compile(r"""\s+([A-Za-z_][\w.:-]*)\s*=\s*("[^"]*"|'[^']*')""")
_LINK_TOKEN_RE = re.compile(r"\[\[([^\[\]\n]{1,240})\]\]")
_DB_LINK_SECTIONS = {"item": "items", "gem": "gems", "socketable": "socketables"}
_KEY_STATS = (
    ("dps", "CombinedDPS"),
    ("ehp", "TotalEHP"),
    ("life", "Life"),
    ("es", "EnergyShield"),
)


class GuideDocumentError(ValueError):
    """가이드 문서·요청 값이 계약을 어겼다(HTTP 422). field는 문제 위치다."""

    def __init__(self, message: str, *, field: str) -> None:
        super().__init__(message)
        self.field = field


class GuideNotFound(KeyError):
    """가이드가 없거나 요청 도중 삭제됐다(HTTP 404)."""


class GuideLimitExceeded(RuntimeError):
    """작성자별 가이드 수나 단계 수 상한에 걸렸다(HTTP 409)."""


class GuideDraftConflict(RuntimeError):
    """클라이언트가 기대한 초안 리비전과 저장소의 현재 draft_rev가 어긋났다(HTTP 409)."""

    def __init__(self, current_draft_rev: int) -> None:
        super().__init__(
            f"다른 곳에서 가이드가 수정되었습니다(현재 리비전 {current_draft_rev}). 최신 초안을 다시 불러온 뒤 시도하세요."
        )
        self.current_draft_rev = current_draft_rev


class GuidePublishError(ValueError):
    """발행 조건(제목·스냅샷·링크)을 채우지 못했다(HTTP 422). code로 원인을 구분한다."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        broken_links: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.broken_links = broken_links or []


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


# ---------------------------------------------------------------------------
# 문서 정규화
# ---------------------------------------------------------------------------


def _clean_text(raw: Any, *, field: str, max_len: int, multiline: bool = False) -> str:
    """문자열을 다듬고 길이·제어 문자를 검사한다. 한 줄 필드는 공백을 하나로 합친다."""
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise GuideDocumentError(f"{field}은(는) 문자열이어야 합니다", field=field)
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = text.strip() if multiline else " ".join(text.split())
    if _FORBIDDEN_CONTROL.search(text):
        raise GuideDocumentError(f"{field}에 제어 문자를 쓸 수 없습니다", field=field)
    if len(text) > max_len:
        raise GuideDocumentError(
            f"{field}은(는) 최대 {max_len:,}자까지 쓸 수 있습니다", field=field
        )
    return text


def _clean_text_list(
    raw: Any,
    *,
    field: str,
    max_items: int,
    max_len: int,
    multiline: bool = False,
) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise GuideDocumentError(f"{field}은(는) 문자열 배열이어야 합니다", field=field)
    if len(raw) > max_items:
        raise GuideDocumentError(
            f"{field}은(는) 최대 {max_items}개까지 쓸 수 있습니다", field=field
        )
    cleaned = (
        _clean_text(value, field=f"{field}[{i}]", max_len=max_len, multiline=multiline)
        for i, value in enumerate(raw)
    )
    return [value for value in cleaned if value]


def _clean_tags(raw: Any) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()
    for tag in _clean_text_list(raw, field="tags", max_items=12, max_len=24):
        if "|" in tag:
            raise GuideDocumentError("tags에 '|' 문자를 쓸 수 없습니다", field="tags")
        if tag.casefold() not in seen:
            seen.add(tag.casefold())
            tags.append(tag)
    return tags


def _clean_ratings(raw: Any) -> dict[str, int]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise GuideDocumentError("ratings는 JSON 객체여야 합니다", field="ratings")
    ratings: dict[str, int] = {}
    for key in RATING_KEYS:
        value = raw.get(key, 0)
        if type(value) is not int or not 0 <= value <= 5:
            raise GuideDocumentError(
                f"ratings.{key}는 0~5 정수여야 합니다", field=f"ratings.{key}"
            )
        ratings[key] = value
    return ratings


def normalize_video_url(raw: Any) -> str:
    """YouTube 영상 주소만 받아 11자 영상 ID로 만든 정식 주소로 바꾼다. 빈 값은 빈 문자열이다."""
    text = _clean_text(raw, field="videoUrl", max_len=300)
    if not text:
        return ""
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
    except ValueError:
        host = ""
        parts = None
    video_id = ""
    if parts is not None and parts.scheme in ("http", "https"):
        if host in _YOUTU_BE_HOSTS:
            video_id = parts.path.strip("/")
        elif host in _YOUTUBE_HOSTS:
            if parts.path.rstrip("/") == "/watch":
                video_id = (parse_qs(parts.query).get("v") or [""])[0]
            elif match := _YOUTUBE_PATH_RE.match(parts.path):
                video_id = match.group(1)
    if not _YOUTUBE_ID_RE.fullmatch(video_id):
        raise GuideDocumentError(
            "videoUrl은 YouTube 영상 주소만 쓸 수 있습니다", field="videoUrl"
        )
    return f"https://www.youtube.com/watch?v={video_id}"


def normalize_source_url(raw: Any) -> str:
    """외부 원작자·빌드 출처 URL을 http/https 주소로 검증한다. 빈 값은 빈 문자열이다."""
    text = _clean_text(raw, field="sourceUrl", max_len=500)
    if not text:
        return ""
    if any(ch.isspace() for ch in text):
        raise GuideDocumentError(
            "sourceUrl에는 공백을 쓸 수 없습니다", field="sourceUrl"
        )
    try:
        parts = urlsplit(text)
    except ValueError as exc:
        raise GuideDocumentError(
            "sourceUrl 형식이 올바르지 않습니다", field="sourceUrl"
        ) from exc
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise GuideDocumentError(
            "sourceUrl은 http:// 또는 https:// 주소만 쓸 수 있습니다",
            field="sourceUrl",
        )
    return text


def empty_guide_document(*, title: str = "") -> dict[str, Any]:
    """새 초안의 빈 GuideDocument."""
    return {
        "title": title,
        "subtitle": "",
        "audience": "",
        "requirements": "",
        "tags": [],
        "ratings": dict.fromkeys(RATING_KEYS, 0),
        "pros": [],
        "cons": [],
        "videoUrl": "",
        "sourceAuthor": "",
        "sourceUrl": "",
        "overview": "",
        "faq": [],
        "stages": [],
        "snapshots": {},
    }


def new_stage(stage_id: str, *, title: str) -> dict[str, Any]:
    """캡처로 새로 생기는 단계의 빈 본문."""
    return {
        "stageId": stage_id,
        "title": title,
        "levelRange": "",
        "goal": "",
        "changes": "",
        "checklist": [],
        "notes": "",
        "linkedPresetName": None,
        "snapshotId": None,
    }


def _normalize_stage(
    raw: Any, index: int, snapshots: Mapping[str, Any]
) -> dict[str, Any]:
    field = f"stages[{index}]"
    if not isinstance(raw, dict):
        raise GuideDocumentError(f"{field}는 JSON 객체여야 합니다", field=field)
    stage_id = raw.get("stageId")
    if not isinstance(stage_id, str) or not STAGE_ID_RE.fullmatch(stage_id):
        raise GuideDocumentError(
            f"{field}.stageId 형식이 올바르지 않습니다", field=f"{field}.stageId"
        )
    snapshot_id = raw.get("snapshotId")
    if snapshot_id is not None and (
        not isinstance(snapshot_id, str) or snapshot_id not in snapshots
    ):
        # 스냅샷은 서버 캡처로만 생긴다. 모르는 ID는 위조나 오래된 편집기 상태다.
        raise GuideDocumentError(
            f"{field}.snapshotId는 이 가이드에서 캡처한 스냅샷이 아닙니다",
            field=f"{field}.snapshotId",
        )
    linked = _clean_text(
        raw.get("linkedPresetName"), field=f"{field}.linkedPresetName", max_len=120
    )
    return {
        "stageId": stage_id,
        "title": _clean_text(raw.get("title"), field=f"{field}.title", max_len=120),
        "levelRange": _clean_text(
            raw.get("levelRange"), field=f"{field}.levelRange", max_len=40
        ),
        "goal": _clean_text(
            raw.get("goal"), field=f"{field}.goal", max_len=2000, multiline=True
        ),
        "changes": _clean_text(
            raw.get("changes"), field=f"{field}.changes", max_len=8000, multiline=True
        ),
        "checklist": _clean_text_list(
            raw.get("checklist"),
            field=f"{field}.checklist",
            max_items=40,
            max_len=300,
        ),
        "notes": _clean_text(
            raw.get("notes"), field=f"{field}.notes", max_len=8000, multiline=True
        ),
        "linkedPresetName": linked or None,
        "snapshotId": snapshot_id,
    }


def _normalize_faq(raw: Any) -> list[dict[str, str]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise GuideDocumentError("faq는 배열이어야 합니다", field="faq")
    if len(raw) > 30:
        raise GuideDocumentError("faq는 최대 30개까지 쓸 수 있습니다", field="faq")
    faq: list[dict[str, str]] = []
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise GuideDocumentError(
                f"faq[{i}]는 JSON 객체여야 합니다", field=f"faq[{i}]"
            )
        question = _clean_text(entry.get("q"), field=f"faq[{i}].q", max_len=300)
        answer = _clean_text(
            entry.get("a"), field=f"faq[{i}].a", max_len=4000, multiline=True
        )
        if question or answer:
            faq.append({"q": question, "a": answer})
    return faq


def normalize_guide_document(
    raw: Any, *, snapshots: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    """클라이언트가 보낸 GuideDocument를 검증·정규화한다.

    snapshots는 서버가 보관한 초안 스냅샷이다. 클라이언트의 snapshots는 읽지 않고,
    단계가 가리키는 서버 스냅샷만 결과에 남긴다(단계를 지우면 그 스냅샷도 빠진다).
    """
    if not isinstance(raw, dict):
        raise GuideDocumentError("document는 JSON 객체여야 합니다", field="document")
    raw_stages = raw.get("stages")
    if raw_stages is None:
        raw_stages = []
    if not isinstance(raw_stages, list):
        raise GuideDocumentError("stages는 배열이어야 합니다", field="stages")
    if len(raw_stages) > MAX_STAGES:
        raise GuideDocumentError(
            f"단계는 최대 {MAX_STAGES}개까지 만들 수 있습니다", field="stages"
        )
    stages = [
        _normalize_stage(stage, i, snapshots) for i, stage in enumerate(raw_stages)
    ]
    stage_ids = [stage["stageId"] for stage in stages]
    if len(set(stage_ids)) != len(stage_ids):
        raise GuideDocumentError("stageId가 중복됩니다", field="stages")
    referenced = {stage["snapshotId"] for stage in stages if stage["snapshotId"]}
    return {
        "title": _clean_text(raw.get("title"), field="title", max_len=120),
        "subtitle": _clean_text(raw.get("subtitle"), field="subtitle", max_len=200),
        "audience": _clean_text(
            raw.get("audience"), field="audience", max_len=2000, multiline=True
        ),
        "requirements": _clean_text(
            raw.get("requirements"), field="requirements", max_len=2000, multiline=True
        ),
        "tags": _clean_tags(raw.get("tags")),
        "ratings": _clean_ratings(raw.get("ratings")),
        "pros": _clean_text_list(
            raw.get("pros"), field="pros", max_items=20, max_len=300
        ),
        "cons": _clean_text_list(
            raw.get("cons"), field="cons", max_items=20, max_len=300
        ),
        "videoUrl": normalize_video_url(raw.get("videoUrl")),
        "sourceAuthor": _clean_text(
            raw.get("sourceAuthor"), field="sourceAuthor", max_len=80
        ),
        "sourceUrl": normalize_source_url(raw.get("sourceUrl")),
        "overview": _clean_text(
            raw.get("overview"), field="overview", max_len=20000, multiline=True
        ),
        "faq": _normalize_faq(raw.get("faq")),
        "stages": stages,
        "snapshots": {sid: dict(snapshots[sid]) for sid in sorted(referenced)},
    }


def final_stage_snapshot(document: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """스냅샷이 있는 마지막 단계(보통 엔드게임)의 스냅샷."""
    snapshots = document.get("snapshots") or {}
    for stage in reversed(document.get("stages") or []):
        snapshot = snapshots.get(stage.get("snapshotId") or "")
        if snapshot:
            return snapshot
    return None


def guide_listing_meta(document: Mapping[str, Any]) -> dict[str, Any]:
    """목록·검색·OG 카드에 쓰는 가벼운 메타데이터를 문서에서 뽑는다."""
    final = final_stage_snapshot(document)
    stats = final.get("stats") if final else None
    key_stats: dict[str, float] = {}
    if isinstance(stats, Mapping):
        for key, stat in _KEY_STATS:
            value = stats.get(stat)
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
            ):
                key_stats[key] = value
    ascendancy = str(final.get("ascendancy") or "") if final else ""
    return {
        "title": str(document.get("title") or ""),
        "subtitle": str(document.get("subtitle") or ""),
        "tags": list(document.get("tags") or []),
        "ratings": dict(document.get("ratings") or {}),
        "className": str(final.get("className") or "") if final else "",
        "ascendancy": "" if ascendancy == "None" else ascendancy,
        "mainSkill": str(final.get("mainSkill") or "") if final else "",
        "patchVersion": str(final.get("treeVersion") or "").replace("_", ".")
        if final
        else "",
        "stageCount": len(document.get("stages") or []),
        "keyStats": key_stats,
    }


def _main_group_preview(
    snapshot: Mapping[str, Any],
) -> tuple[str | None, list[dict[str, Any]]]:
    skills = snapshot.get("skills") or {}
    main_index = skills.get("mainSocketGroup")
    group = next(
        (
            g
            for g in skills.get("groups") or []
            if main_index is not None and g.get("index") == main_index
        ),
        None,
    )
    if not group or group.get("enabled") is False:
        return None, []

    gems = [gem for gem in group.get("gems") or [] if gem.get("enabled") is not False]
    active = [gem for gem in gems if not gem.get("support")]
    main = next((g for g in active if g.get("name") == snapshot.get("mainSkill")), None)
    # 부여된 스킬은 표시 이름과 젬 이름이 다를 수 있다. mainActiveSkill은 1부터 센다.
    selected = group.get("mainActiveSkill") or 1
    if main is None and 1 <= selected <= len(active):
        main = active[selected - 1]
    supports = [
        {"name": gem["name"], "iconUrl": gem.get("iconUrl") or None}
        for gem in gems
        if gem.get("support") and gem.get("supported") is not False and gem.get("name")
    ]
    supports.sort(key=lambda gem: gem["iconUrl"] is None)
    return (main.get("iconUrl") or None) if main else None, supports[:4]


def _listing_preview(document: Mapping[str, Any]) -> dict[str, Any]:
    """공개 목록 카드에 필요한 값만 발행본에서 추린다. 원본 스냅샷은 보관하지 않는다."""
    final = final_stage_snapshot(document) or {}
    icon, supports = _main_group_preview(final)
    uniques = []
    for slot in final.get("slots") or []:
        item = slot.get("item") or {}
        if slot.get("active") is False or item.get("rarity") != "UNIQUE":
            continue
        uniques.append(
            {
                "name": item.get("title") or item["name"],
                "baseName": item.get("baseName") or "",
                "iconUrl": item.get("iconUrl") or None,
            }
        )
        if len(uniques) == 4:
            break
    stages = document.get("stages") or []
    if len(stages) > 4:
        stages = [*stages[:3], stages[-1]]
    return {
        "mainSkillIcon": icon,
        "coreSupports": supports,
        "coreUniques": uniques,
        "stageLabels": [
            {"title": stage["title"], "levelRange": stage.get("levelRange") or ""}
            for stage in stages
        ],
        "hasVideo": bool(document.get("videoUrl")),
        "sourceAuthor": str(document.get("sourceAuthor") or ""),
        "sourceUrl": str(document.get("sourceUrl") or ""),
    }


# ---------------------------------------------------------------------------
# 복사용 XML 정제
# ---------------------------------------------------------------------------


def sanitize_guide_xml(xml_text: str) -> str:
    """<Import>에서 계정·캐릭터를 가리키는 속성(lastAccountHash, lastCharacterHash,
    lastRealm, lastLeague, importLink)을 지운다. 나머지 XML은 한 글자도 바꾸지 않는다.

    태그·속성 이름은 대소문자를 가리지 않는다. 읽을 수 없는 XML이나 정제 뒤에도 속성이
    남는 XML은 ValueError로 거부한다.
    """
    try:
        ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError("빌드 XML을 읽을 수 없습니다") from exc

    def strip_private(match: re.Match[str]) -> str:
        return _TAG_ATTR_RE.sub(
            lambda attr: (
                "" if attr.group(1).lower() in _PRIVATE_IMPORT_ATTRS else attr.group(0)
            ),
            match.group(0),
        )

    cleaned = _IMPORT_TAG_RE.sub(strip_private, xml_text)
    try:
        root = ET.fromstring(cleaned)
    except ET.ParseError as exc:
        raise ValueError("정제한 빌드 XML을 읽을 수 없습니다") from exc
    for element in root.iter():
        if element.tag.lower() == "import" and any(
            name.lower() in _PRIVATE_IMPORT_ATTRS for name in element.attrib
        ):
            raise ValueError("빌드 XML의 가져오기 정보를 지우지 못했습니다")
    return cleaned


# ---------------------------------------------------------------------------
# 본문 링크 검증
# ---------------------------------------------------------------------------


def _document_text_fields(document: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    for name in ("overview", "audience", "requirements"):
        yield name, str(document.get(name) or "")
    for name in ("pros", "cons"):
        for i, value in enumerate(document.get(name) or []):
            yield f"{name}[{i}]", str(value)
    for i, entry in enumerate(document.get("faq") or []):
        yield f"faq[{i}].q", str(entry.get("q") or "")
        yield f"faq[{i}].a", str(entry.get("a") or "")
    for i, stage in enumerate(document.get("stages") or []):
        for name in ("goal", "changes", "notes"):
            yield f"stages[{i}].{name}", str(stage.get(name) or "")
        for j, value in enumerate(stage.get("checklist") or []):
            yield f"stages[{i}].checklist[{j}]", str(value)


def _stage_snapshot_link(
    document: Mapping[str, Any], target: str
) -> tuple[Mapping[str, Any] | None, str, str | None]:
    """'stageId/나머지' 대상을 단계 스냅샷과 나머지 부분으로 나눈다. 실패하면 사유를 돌려준다."""
    stage_id, sep, rest = target.partition("/")
    if not sep or not stage_id or not rest:
        return None, rest, "malformed"
    stage = next(
        (s for s in document.get("stages") or [] if s.get("stageId") == stage_id),
        None,
    )
    if stage is None:
        return None, rest, "stage_not_found"
    snapshot = (document.get("snapshots") or {}).get(stage.get("snapshotId") or "")
    if not snapshot:
        return None, rest, "stage_has_no_snapshot"
    return snapshot, rest, None


def _dynamic_node_ids(
    snapshots: Mapping[str, Mapping[str, Any]], tree_version: str | None
) -> set[int]:
    ids: set[int] = set()
    for snapshot in snapshots.values():
        if tree_version is not None and snapshot.get("treeVersion") != tree_version:
            continue
        for node_id in (snapshot.get("tree") or {}).get("dynamicNodes") or {}:
            if str(node_id).isdecimal():
                ids.add(int(node_id))
    return ids


def _passive_link_reason(
    document: Mapping[str, Any],
    target: str,
    layout_node_ids: Callable[[str | None], Set[int] | None],
) -> str | None:
    node_text, sep, version = target.partition("@")
    if not node_text.isdecimal() or (sep and not TREE_VERSION_RE.fullmatch(version)):
        return "malformed"
    node_id = int(node_text)
    snapshots = document.get("snapshots") or {}
    versions: list[str | None] = []
    if sep:
        versions.append(version)
    else:
        # 버전 없는 링크는 이 가이드가 캡처한 트리 버전 중 하나에 있으면 된다.
        versions.extend(
            sorted(
                {
                    str(s.get("treeVersion"))
                    for s in snapshots.values()
                    if s.get("treeVersion")
                }
            )
        )
    if not versions:
        # 스냅샷이 없는 문서는 현재 정적 DB 번들의 트리 버전으로 본다.
        versions.append(None)
    unavailable = False
    for candidate in versions:
        if node_id in _dynamic_node_ids(snapshots, candidate):
            return None
        ids = layout_node_ids(candidate)
        if ids is None:
            unavailable = True
        elif node_id in ids:
            return None
    return "tree_version_unavailable" if unavailable else "not_found"


def validate_guide_links(
    document: Mapping[str, Any],
    static_db: DbStore,
    *,
    game: str,
    layout_node_ids: Callable[[str | None], Set[int] | None],
) -> list[dict[str, str]]:
    """본문 링크 토큰([[kind:target]] 또는 [[kind:target|표시문구]])이 가리키는 대상이 있는지 본다.

    - item/gem/socketable: 현재 정적 DB 번들 인덱스의 ID
    - passive: nodeId@treeVersion(또는 nodeId). layout_node_ids(버전)는 그 버전의 정적 노드 ID
      집합을, None 버전은 현재 번들 버전의 집합을 준다. 클러스터 노드는 스냅샷 dynamicNodes로 찾는다.
    - slot: stageId/슬롯 이름(아이템이 있는 슬롯), skill: stageId/스킬 그룹 index
    알 수 없는 kind의 [[...]]는 링크가 아니라 본문으로 본다.
    """
    broken: list[dict[str, str]] = []
    for field, text in _document_text_fields(document):
        for match in _LINK_TOKEN_RE.finditer(text):
            kind, sep, rest = match.group(1).partition(":")
            kind = kind.strip().lower()
            if not sep or kind not in LINK_KINDS:
                continue
            target = rest.split("|", 1)[0].strip()
            reason: str | None
            if not target:
                reason = "malformed"
            elif kind in _DB_LINK_SECTIONS:
                if not static_db.has_game(game):  # type: ignore[arg-type]
                    reason = "db_unavailable"
                elif static_db.validate_view_target(
                    game,  # type: ignore[arg-type]
                    _DB_LINK_SECTIONS[kind],
                    target,
                ):
                    reason = None
                else:
                    reason = "not_found"
            elif kind == "passive":
                reason = _passive_link_reason(document, target, layout_node_ids)
            else:
                snapshot, rest_target, reason = _stage_snapshot_link(document, target)
                if snapshot is not None and kind == "slot":
                    slot = next(
                        (
                            s
                            for s in snapshot.get("slots") or []
                            if s.get("name") == rest_target
                        ),
                        None,
                    )
                    reason = (
                        "slot_not_found"
                        if slot is None
                        else (None if slot.get("item") else "slot_empty")
                    )
                elif snapshot is not None:
                    groups = (snapshot.get("skills") or {}).get("groups") or []
                    reason = (
                        None
                        if rest_target.isdecimal()
                        and any(g.get("index") == int(rest_target) for g in groups)
                        else "skill_not_found"
                    )
            if reason is not None:
                broken.append(
                    {
                        "token": match.group(0),
                        "kind": kind,
                        "target": target,
                        "field": field,
                        "reason": reason,
                    }
                )
    return broken


# ---------------------------------------------------------------------------
# 저장소
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GuideRecord:
    """가이드 한 편. 목록은 문서를 생략하고 상세 조회는 작성자에게만 초안을 포함한다."""

    guide_id: str
    author_user_id: str
    source_session_id: str | None
    game: str
    visibility: str
    draft_meta: dict[str, Any]
    published_meta: dict[str, Any] | None
    draft_rev: int
    published_rev: int | None
    views: int
    likes: int
    created_at: float
    updated_at: float
    published_at: float | None
    draft: dict[str, Any] | None = None
    published: dict[str, Any] | None = None

    @property
    def has_published(self) -> bool:
        return self.published_rev is not None

    @property
    def is_readable_by_public(self) -> bool:
        """비작성자에게 보이는 상태(발행본이 있고 unlisted·public)."""
        return self.has_published and self.visibility in PUBLISHED_VISIBILITIES

    @property
    def has_unpublished_changes(self) -> bool:
        return self.published_rev is not None and self.draft_rev != self.published_rev


@dataclass(frozen=True)
class GuideDirectoryPage:
    records: list[GuideRecord]
    total: int
    facets: dict[str, dict[str, int]]
    previews: dict[str, dict[str, Any]]


_LIGHT_COLUMNS = """
    guide_id, author_user_id, source_session_id, game, visibility,
    title, subtitle, class_name, ascendancy, main_skill, patch_version,
    tags_json, ratings_json, stage_count, key_stats_json, draft_meta_json,
    draft_rev, published_rev, views, likes, created_at, updated_at, published_at
"""


def _record_from_row(row: sqlite3.Row, *, with_documents: bool = False) -> GuideRecord:
    published_meta = None
    if row["published_rev"] is not None:
        published_meta = {
            "title": row["title"],
            "subtitle": row["subtitle"],
            "className": row["class_name"],
            "ascendancy": row["ascendancy"],
            "mainSkill": row["main_skill"],
            "patchVersion": row["patch_version"],
            "tags": json.loads(row["tags_json"]),
            "ratings": json.loads(row["ratings_json"]),
            "stageCount": int(row["stage_count"]),
            "keyStats": json.loads(row["key_stats_json"]),
        }
    draft = published = None
    if with_documents:
        if row["draft_json"] is not None:
            draft = json.loads(row["draft_json"])
        published = (
            json.loads(row["published_json"])
            if row["published_json"] is not None
            else None
        )
    return GuideRecord(
        guide_id=row["guide_id"],
        author_user_id=row["author_user_id"],
        source_session_id=row["source_session_id"],
        game=row["game"],
        visibility=row["visibility"],
        draft_meta=json.loads(row["draft_meta_json"]),
        published_meta=published_meta,
        draft_rev=int(row["draft_rev"]),
        published_rev=(
            int(row["published_rev"]) if row["published_rev"] is not None else None
        ),
        views=int(row["views"]),
        likes=int(row["likes"]),
        created_at=float(row["created_at"]),
        updated_at=float(row["updated_at"]),
        published_at=(
            float(row["published_at"]) if row["published_at"] is not None else None
        ),
        draft=draft,
        published=published,
    )


def _like_pattern(raw: str) -> str:
    escaped = raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class GuidesStore:
    """가이드를 `guides.sqlite3`에 영속 저장한다. 모든 쓰기는 BEGIN IMMEDIATE 한 트랜잭션이다."""

    def __init__(self, directory: Path) -> None:
        self._path = directory / GUIDES_DB_FILENAME
        self._writer_lock = RLock()
        self._preview_lock = RLock()
        self._previews: OrderedDict[tuple[str, int], str] = OrderedDict()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            self._path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
        with self._connection() as db:
            enable_wal(db)
        with self._write() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS guides (
                    guide_id TEXT PRIMARY KEY NOT NULL,
                    author_user_id TEXT NOT NULL,
                    source_session_id TEXT,
                    game TEXT NOT NULL CHECK (game IN ('poe1', 'poe2')),
                    visibility TEXT NOT NULL
                        CHECK (visibility IN ('draft', 'unlisted', 'public')),
                    title TEXT NOT NULL DEFAULT '',
                    subtitle TEXT NOT NULL DEFAULT '',
                    class_name TEXT NOT NULL DEFAULT '',
                    ascendancy TEXT NOT NULL DEFAULT '',
                    main_skill TEXT NOT NULL DEFAULT '',
                    patch_version TEXT NOT NULL DEFAULT '',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    tags_index TEXT NOT NULL DEFAULT '|',
                    ratings_json TEXT NOT NULL DEFAULT '{}',
                    stage_count INTEGER NOT NULL DEFAULT 0,
                    key_stats_json TEXT NOT NULL DEFAULT '{}',
                    draft_json TEXT NOT NULL,
                    draft_meta_json TEXT NOT NULL,
                    draft_rev INTEGER NOT NULL DEFAULT 1,
                    published_json TEXT,
                    published_rev INTEGER,
                    views INTEGER NOT NULL DEFAULT 0,
                    likes INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    published_at REAL
                );
                CREATE INDEX IF NOT EXISTS idx_guides_author
                    ON guides(author_user_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_guides_public
                    ON guides(visibility, game, published_at DESC);
                CREATE TABLE IF NOT EXISTS guide_stage_xml (
                    guide_id TEXT NOT NULL
                        REFERENCES guides(guide_id) ON DELETE CASCADE,
                    snapshot_id TEXT NOT NULL,
                    is_published INTEGER NOT NULL CHECK (is_published IN (0, 1)),
                    xml_text TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (guide_id, snapshot_id, is_published)
                );
                CREATE TABLE IF NOT EXISTS guide_likes (
                    guide_id TEXT NOT NULL
                        REFERENCES guides(guide_id) ON DELETE CASCADE,
                    voter_hash TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (guide_id, voter_hash)
                );
                CREATE TABLE IF NOT EXISTS guide_views (
                    guide_id TEXT NOT NULL
                        REFERENCES guides(guide_id) ON DELETE CASCADE,
                    viewer_hash TEXT NOT NULL,
                    day INTEGER NOT NULL,
                    PRIMARY KEY (guide_id, viewer_hash, day)
                );
                CREATE INDEX IF NOT EXISTS idx_guide_views_day ON guide_views(day);
                CREATE TABLE IF NOT EXISTS guide_tree_layouts (
                    game TEXT NOT NULL,
                    tree_version TEXT NOT NULL,
                    etag TEXT NOT NULL,
                    gzipped BLOB NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (game, tree_version)
                );
                CREATE TABLE IF NOT EXISTS guide_secrets (
                    name TEXT PRIMARY KEY NOT NULL,
                    secret BLOB NOT NULL
                );
                """
            )
            row = db.execute(
                "SELECT secret FROM guide_secrets WHERE name = 'identity'"
            ).fetchone()
            if row is None:
                secret = secrets.token_bytes(32)
                db.execute(
                    "INSERT INTO guide_secrets(name, secret) VALUES ('identity', ?)",
                    (secret,),
                )
            else:
                secret = bytes(row["secret"])
        self._identity_secret = secret

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        with closing(
            sqlite3.connect(self._path, timeout=_BUSY_SECONDS, isolation_level=None)
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute(f"PRAGMA busy_timeout = {_BUSY_SECONDS * 1000}")
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA synchronous = NORMAL")
            yield db

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        with self._connection() as db:
            db.execute("PRAGMA query_only = ON")
            yield db

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with self._connection() as db, self._writer_lock, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def identity_hash(self, kind: str, value: str) -> str:
        """추천·조회 중복 판정용 식별자(계정 ID, 접속 주소)를 비밀키 HMAC 16진수로 바꾼다."""
        return hmac.new(
            self._identity_secret, f"{kind}:{value}".encode(), "sha256"
        ).hexdigest()

    # -- 읽기 ---------------------------------------------------------------

    @staticmethod
    def _fetch_guide(
        db: sqlite3.Connection, guide_id: str, *, include_documents: bool = False
    ) -> GuideRecord | None:
        columns = _LIGHT_COLUMNS + (
            ", draft_json, published_json" if include_documents else ""
        )
        row = db.execute(
            f"SELECT {columns} FROM guides WHERE guide_id = ?", (guide_id,)
        ).fetchone()
        if row is None:
            return None
        return _record_from_row(row, with_documents=include_documents)

    def get_guide(
        self, guide_id: str, *, include_documents: bool = False
    ) -> GuideRecord | None:
        with self._read() as db:
            return self._fetch_guide(db, guide_id, include_documents=include_documents)

    def get_guide_for_reader(
        self, guide_id: str, *, viewer_user_id: str | None
    ) -> GuideRecord | None:
        """한 조회에서 발행본과 작성자 본인의 초안만 가져온다."""
        with self._read() as db:
            row = db.execute(
                f"""SELECT {_LIGHT_COLUMNS}, published_json,
                           CASE WHEN author_user_id = ? THEN draft_json END AS draft_json
                    FROM guides WHERE guide_id = ?""",
                (viewer_user_id, guide_id),
            ).fetchone()
        if row is None:
            return None
        return _record_from_row(row, with_documents=True)

    def list_public(
        self,
        *,
        game: str | None = None,
        class_name: str | None = None,
        ascendancy: str | None = None,
        tag: str | None = None,
        query: str = "",
        sort: str = "latest",
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[GuideRecord], int]:
        """public으로 발행된 가이드를 필터·정렬해 한 페이지와 전체 건수를 돌려준다."""
        result = self.public_directory(
            game=game,
            class_name=class_name,
            ascendancy=ascendancy,
            tag=tag,
            query=query,
            sort=sort,
            page=page,
            page_size=page_size,
        )
        return result.records, result.total

    def public_directory(
        self,
        *,
        game: str | None = None,
        class_name: str | None = None,
        ascendancy: str | None = None,
        tag: str | None = None,
        query: str = "",
        sort: str = "latest",
        page: int = 1,
        page_size: int = 20,
    ) -> GuideDirectoryPage:
        """한 읽기 트랜잭션에서 공개 목록, 필터별 전체 건수와 해당 페이지의 미리보기를 읽는다."""
        if sort not in GUIDE_SORTS:
            raise ValueError("sort는 latest, likes, views 중 하나여야 합니다")
        base = "visibility = 'public' AND published_rev IS NOT NULL"
        params: dict[str, Any] = {}
        if game is not None:
            base += " AND game = :game"
            params["game"] = game
        if query.strip():
            base += (
                " AND (title LIKE :q ESCAPE '\\' OR subtitle LIKE :q ESCAPE '\\'"
                " OR main_skill LIKE :q ESCAPE '\\' OR class_name LIKE :q ESCAPE '\\'"
                " OR ascendancy LIKE :q ESCAPE '\\')"
            )
            params["q"] = _like_pattern(query.strip())
        character_filter = ""
        if class_name:
            character_filter += " AND class_name = :class_name"
            params["class_name"] = class_name
        if ascendancy:
            character_filter += (
                " AND (ascendancy = :asc OR (ascendancy = '' AND class_name = :asc))"
            )
            params["asc"] = ascendancy
        tag_filter = ""
        if tag:
            tag_filter = " AND tags_index LIKE :tag ESCAPE '\\'"
            params["tag"] = _like_pattern(f"|{tag.casefold()}|")
        order = {
            "latest": "published_at DESC, guide_id",
            "likes": "likes DESC, published_at DESC, guide_id",
            "views": "views DESC, published_at DESC, guide_id",
        }[sort]
        size = max(1, min(MAX_PAGE_SIZE, page_size))
        offset = (max(1, page) - 1) * size
        where_sql = base + character_filter + tag_filter
        with self._read() as db:
            db.execute("BEGIN")
            total = int(
                db.execute(
                    f"SELECT COUNT(*) FROM guides WHERE {where_sql}", params
                ).fetchone()[0]
            )
            rows = db.execute(
                f"SELECT {_LIGHT_COLUMNS} FROM guides WHERE {where_sql}"
                f" ORDER BY {order} LIMIT :size OFFSET :offset",
                {**params, "size": size, "offset": offset},
            ).fetchall()
            # 직업 선택지는 직업·전직을 모두 풀고, 전직 선택지는 선택한 직업에 한정한다.
            classes: Counter[str] = Counter()
            ascendancies: Counter[str] = Counter()
            for name, asc, count in db.execute(
                f"SELECT class_name, ascendancy, COUNT(*) FROM guides WHERE {base}{tag_filter}"
                " GROUP BY class_name, ascendancy",
                params,
            ):
                if name:
                    classes[name] += count
                if asc and (not class_name or name == class_name):
                    ascendancies[asc] += count

            # tags_index는 발행 시 중복을 제거하고 casefold한 |tag|tag| 형식이다.
            tags: Counter[str] = Counter()
            for index, count in db.execute(
                f"SELECT tags_index, COUNT(*) FROM guides WHERE {base}{character_filter}"
                " GROUP BY tags_index",
                params,
            ):
                for key in index.split("|"):
                    if key:
                        tags[key] += count
            previews = self._page_previews(db, rows)
        return GuideDirectoryPage(
            records=[_record_from_row(row) for row in rows],
            total=total,
            facets={"classes": classes, "ascendancies": ascendancies, "tags": tags},
            previews=previews,
        )

    def _page_previews(
        self, db: sqlite3.Connection, rows: list[sqlite3.Row]
    ) -> dict[str, dict[str, Any]]:
        """캐시 미스만 한 번에 질의하고, 큰 발행 문서는 한 행씩 읽고 버린다."""
        previews: dict[str, dict[str, Any]] = {}
        missing: dict[str, int] = {}
        with self._preview_lock:
            for row in rows:
                gid, rev = row["guide_id"], row["published_rev"]
                cached = self._previews.get((gid, rev))
                if cached is None:
                    missing[gid] = rev
                else:
                    self._previews.move_to_end((gid, rev))
                    previews[gid] = json.loads(cached)
        if not missing:
            return previews

        placeholders = ",".join("?" for _ in missing)
        for gid, document in db.execute(
            f"SELECT guide_id, published_json FROM guides WHERE guide_id IN ({placeholders})",
            tuple(missing),
        ):
            preview = _listing_preview(json.loads(document))
            previews[gid] = preview
            # 가변 응답 객체나 원본 문서는 다른 요청과 공유하지 않는다.
            with self._preview_lock:
                self._previews[gid, missing[gid]] = _dumps(preview)
                if len(self._previews) > _PREVIEW_CACHE_SIZE:
                    self._previews.popitem(last=False)
        return previews

    def list_by_author(self, author_user_id: str) -> list[GuideRecord]:
        with self._read() as db:
            rows = db.execute(
                f"SELECT {_LIGHT_COLUMNS} FROM guides WHERE author_user_id = ?"
                " ORDER BY updated_at DESC, guide_id",
                (author_user_id,),
            ).fetchall()
        return [_record_from_row(row) for row in rows]

    def stage_xml(
        self, guide_id: str, snapshot_id: str, *, published: bool
    ) -> str | None:
        with self._read() as db:
            row = db.execute(
                "SELECT xml_text FROM guide_stage_xml"
                " WHERE guide_id = ? AND snapshot_id = ? AND is_published = ?",
                (guide_id, snapshot_id, int(published)),
            ).fetchone()
        return None if row is None else str(row["xml_text"])

    def has_liked(self, guide_id: str, voter_hash: str) -> bool:
        with self._read() as db:
            row = db.execute(
                "SELECT 1 FROM guide_likes WHERE guide_id = ? AND voter_hash = ?",
                (guide_id, voter_hash),
            ).fetchone()
        return row is not None

    def get_tree_layout(self, game: str, tree_version: str) -> tuple[str, bytes] | None:
        """보관한 정적 트리 레이아웃(etag, gzip 바이트)."""
        with self._read() as db:
            row = db.execute(
                "SELECT etag, gzipped FROM guide_tree_layouts"
                " WHERE game = ? AND tree_version = ?",
                (game, tree_version),
            ).fetchone()
        return None if row is None else (str(row["etag"]), bytes(row["gzipped"]))

    def tree_layout_etag(self, game: str, tree_version: str) -> str | None:
        with self._read() as db:
            row = db.execute(
                "SELECT etag FROM guide_tree_layouts WHERE game = ? AND tree_version = ?",
                (game, tree_version),
            ).fetchone()
        return None if row is None else str(row["etag"])

    # -- 쓰기 ---------------------------------------------------------------

    @staticmethod
    def _load_draft(
        db: sqlite3.Connection, guide_id: str
    ) -> tuple[dict[str, Any], int]:
        row = db.execute(
            "SELECT draft_json, draft_rev FROM guides WHERE guide_id = ?", (guide_id,)
        ).fetchone()
        if row is None:
            raise GuideNotFound(f"가이드를 찾을 수 없습니다: {guide_id}")
        return json.loads(row["draft_json"]), int(row["draft_rev"])

    @staticmethod
    def _store_draft(
        db: sqlite3.Connection,
        guide_id: str,
        draft: dict[str, Any],
        previous: dict[str, Any],
        draft_rev: int,
        now: float,
    ) -> None:
        """초안을 쓰고, 초안에서 빠진 스냅샷의 초안 XML을 지운다. 내용이 같으면 리비전을 올리지 않는다."""
        dropped = set(previous.get("snapshots") or {}) - set(draft["snapshots"])
        if dropped:
            db.executemany(
                "DELETE FROM guide_stage_xml"
                " WHERE guide_id = ? AND snapshot_id = ? AND is_published = 0",
                [(guide_id, sid) for sid in sorted(dropped)],
            )
        if draft == previous:
            return
        db.execute(
            "UPDATE guides SET draft_json = ?, draft_meta_json = ?, draft_rev = ?,"
            " updated_at = ? WHERE guide_id = ?",
            (
                _dumps(draft),
                _dumps(guide_listing_meta(draft)),
                draft_rev + 1,
                now,
                guide_id,
            ),
        )

    def create_guide(
        self,
        *,
        author_user_id: str,
        game: str,
        source_session_id: str | None,
        document: dict[str, Any],
        stage_xml: Mapping[str, str],
        now: float | None = None,
    ) -> GuideRecord:
        """서버가 만든 초안 문서(캡처한 스냅샷 포함)와 그 단계 XML을 한 트랜잭션에 저장한다."""
        if game not in GUIDE_GAMES:
            raise ValueError("game은 poe1 또는 poe2여야 합니다")
        if set(stage_xml) != set(document.get("snapshots") or {}):
            raise ValueError("스냅샷마다 복사용 XML이 하나씩 있어야 합니다")
        ts = time.time() if now is None else now
        with self._write() as db:
            owned = int(
                db.execute(
                    "SELECT COUNT(*) FROM guides WHERE author_user_id = ?",
                    (author_user_id,),
                ).fetchone()[0]
            )
            if owned >= MAX_GUIDES_PER_AUTHOR:
                raise GuideLimitExceeded(
                    f"계정당 가이드는 최대 {MAX_GUIDES_PER_AUTHOR}개까지 만들 수 있습니다"
                )
            guide_id = secrets.token_urlsafe(9)
            db.execute(
                "INSERT INTO guides (guide_id, author_user_id, source_session_id, game,"
                " visibility, draft_json, draft_meta_json, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, 'draft', ?, ?, ?, ?)",
                (
                    guide_id,
                    author_user_id,
                    source_session_id,
                    game,
                    _dumps(document),
                    _dumps(guide_listing_meta(document)),
                    ts,
                    ts,
                ),
            )
            db.executemany(
                "INSERT INTO guide_stage_xml"
                " (guide_id, snapshot_id, is_published, xml_text, created_at)"
                " VALUES (?, ?, 0, ?, ?)",
                [(guide_id, sid, xml, ts) for sid, xml in sorted(stage_xml.items())],
            )
            created = self._fetch_guide(db, guide_id, include_documents=True)
        assert created is not None
        return created

    @staticmethod
    def _assert_draft_rev(actual: int, expected: int | None) -> None:
        if expected is not None and actual != expected:
            raise GuideDraftConflict(actual)

    def save_draft(
        self,
        guide_id: str,
        raw_document: Any,
        *,
        expected_draft_rev: int | None = None,
        now: float | None = None,
    ) -> GuideRecord:
        """클라이언트 문서를 서버 스냅샷 기준으로 정규화해 초안으로 저장한다."""
        ts = time.time() if now is None else now
        with self._write() as db:
            previous, draft_rev = self._load_draft(db, guide_id)
            self._assert_draft_rev(draft_rev, expected_draft_rev)
            draft = normalize_guide_document(
                raw_document, snapshots=previous.get("snapshots") or {}
            )
            self._store_draft(db, guide_id, draft, previous, draft_rev, ts)
            saved = self._fetch_guide(db, guide_id, include_documents=True)
        assert saved is not None
        return saved

    def put_stage_snapshot(
        self,
        guide_id: str,
        *,
        stage_id: str,
        snapshot: dict[str, Any],
        xml_text: str,
        stage_title: str,
        expected_draft_rev: int | None = None,
        now: float | None = None,
    ) -> GuideRecord:
        """캡처한 스냅샷을 단계에 붙인다. 없는 단계는 끝에 새로 만들고, 이전 스냅샷은 초안에서 뺀다."""
        if not STAGE_ID_RE.fullmatch(stage_id):
            raise GuideDocumentError(
                "stageId 형식이 올바르지 않습니다", field="stageId"
            )
        snapshot_id = str(snapshot["snapshotId"])
        if not SNAPSHOT_ID_RE.fullmatch(snapshot_id):
            raise ValueError("snapshotId 형식이 올바르지 않습니다")
        ts = time.time() if now is None else now
        with self._write() as db:
            previous, draft_rev = self._load_draft(db, guide_id)
            self._assert_draft_rev(draft_rev, expected_draft_rev)
            draft = json.loads(_dumps(previous))
            stages: list[dict[str, Any]] = draft["stages"]
            stage = next((s for s in stages if s["stageId"] == stage_id), None)
            if stage is None:
                if len(stages) >= MAX_STAGES:
                    raise GuideLimitExceeded(
                        f"단계는 최대 {MAX_STAGES}개까지 만들 수 있습니다"
                    )
                stage = new_stage(stage_id, title=stage_title)
                stages.append(stage)
            stage["snapshotId"] = snapshot_id
            if not stage.get("linkedPresetName") and snapshot.get("presetLabel"):
                stage["linkedPresetName"] = snapshot["presetLabel"]
            draft["snapshots"][snapshot_id] = snapshot
            referenced = {s["snapshotId"] for s in stages if s["snapshotId"]}
            draft["snapshots"] = {
                sid: snap
                for sid, snap in draft["snapshots"].items()
                if sid in referenced
            }
            db.execute(
                "INSERT INTO guide_stage_xml"
                " (guide_id, snapshot_id, is_published, xml_text, created_at)"
                " VALUES (?, ?, 0, ?, ?)",
                (guide_id, snapshot_id, xml_text, ts),
            )
            self._store_draft(db, guide_id, draft, previous, draft_rev, ts)
            saved = self._fetch_guide(db, guide_id, include_documents=True)
        assert saved is not None
        return saved

    def publish(
        self,
        guide_id: str,
        *,
        visibility: str,
        check: Callable[[dict[str, Any]], None],
        expected_draft_rev: int | None = None,
        now: float | None = None,
    ) -> GuideRecord:
        """초안을 발행본으로 올린다. check(초안)는 같은 트랜잭션 안에서 발행 조건을 검사하고,
        어기면 예외로 발행 전체를 취소한다. 단계 XML도 같은 트랜잭션에서 발행본으로 복사한다."""
        if visibility not in PUBLISHED_VISIBILITIES:
            raise ValueError("visibility는 public 또는 unlisted여야 합니다")
        ts = time.time() if now is None else now
        with self._write() as db:
            draft, draft_rev = self._load_draft(db, guide_id)
            self._assert_draft_rev(draft_rev, expected_draft_rev)
            check(draft)
            snapshot_ids = sorted(draft.get("snapshots") or {})
            db.execute(
                "DELETE FROM guide_stage_xml WHERE guide_id = ? AND is_published = 1",
                (guide_id,),
            )
            copied = 0
            for snapshot_id in snapshot_ids:
                copied += db.execute(
                    "INSERT INTO guide_stage_xml"
                    " (guide_id, snapshot_id, is_published, xml_text, created_at)"
                    " SELECT guide_id, snapshot_id, 1, xml_text, ?"
                    " FROM guide_stage_xml"
                    " WHERE guide_id = ? AND snapshot_id = ? AND is_published = 0",
                    (ts, guide_id, snapshot_id),
                ).rowcount
            if copied != len(snapshot_ids):
                # 스냅샷과 단계 XML은 함께 저장된다. 하나라도 없으면 저장소가 깨진 것이다.
                raise RuntimeError("발행할 단계의 복사용 XML이 저장소에 없습니다")
            meta = guide_listing_meta(draft)
            db.execute(
                """
                UPDATE guides SET
                    visibility = ?, published_json = ?, published_rev = ?,
                    published_at = ?, title = ?, subtitle = ?, class_name = ?,
                    ascendancy = ?, main_skill = ?, patch_version = ?, tags_json = ?,
                    tags_index = ?, ratings_json = ?, stage_count = ?, key_stats_json = ?
                WHERE guide_id = ?
                """,
                (
                    visibility,
                    _dumps(draft),
                    draft_rev,
                    ts,
                    meta["title"],
                    meta["subtitle"],
                    meta["className"],
                    meta["ascendancy"],
                    meta["mainSkill"],
                    meta["patchVersion"],
                    _dumps(meta["tags"]),
                    "|" + "".join(f"{t.casefold()}|" for t in meta["tags"]),
                    _dumps(meta["ratings"]),
                    meta["stageCount"],
                    _dumps(meta["keyStats"]),
                    guide_id,
                ),
            )
            published = self._fetch_guide(db, guide_id, include_documents=True)
        assert published is not None
        return published

    def unpublish(
        self, guide_id: str, *, expected_draft_rev: int | None = None
    ) -> GuideRecord:
        """공개를 내린다. 발행본은 남겨 다시 발행하거나 작성자가 볼 수 있게 한다."""
        with self._write() as db:
            _, draft_rev = self._load_draft(db, guide_id)
            self._assert_draft_rev(draft_rev, expected_draft_rev)
            db.execute(
                "UPDATE guides SET visibility = 'draft' WHERE guide_id = ?",
                (guide_id,),
            )
            record = self._fetch_guide(db, guide_id, include_documents=True)
        assert record is not None
        return record

    def delete_guide(self, guide_id: str) -> bool:
        """가이드와 단계 XML·추천·조회 기록을 영구 삭제한다."""
        with self._write() as db:
            return bool(
                db.execute(
                    "DELETE FROM guides WHERE guide_id = ?", (guide_id,)
                ).rowcount
            )

    def toggle_like(
        self, guide_id: str, voter_hash: str, *, now: float | None = None
    ) -> tuple[bool, int]:
        """추천을 켜고 끈다. (추천 상태, 추천 수)를 돌려준다."""
        ts = time.time() if now is None else now
        with self._write() as db:
            if (
                db.execute(
                    "SELECT 1 FROM guides WHERE guide_id = ?", (guide_id,)
                ).fetchone()
                is None
            ):
                # 확인 뒤 삭제된 가이드: 외래 키 오류 대신 404로 알린다.
                raise GuideNotFound(f"가이드를 찾을 수 없습니다: {guide_id}")
            removed = db.execute(
                "DELETE FROM guide_likes WHERE guide_id = ? AND voter_hash = ?",
                (guide_id, voter_hash),
            ).rowcount
            if not removed:
                db.execute(
                    "INSERT INTO guide_likes(guide_id, voter_hash, created_at)"
                    " VALUES (?, ?, ?)",
                    (guide_id, voter_hash, ts),
                )
            db.execute(
                "UPDATE guides SET likes = likes + ? WHERE guide_id = ?",
                (-1 if removed else 1, guide_id),
            )
            likes = int(
                db.execute(
                    "SELECT likes FROM guides WHERE guide_id = ?", (guide_id,)
                ).fetchone()["likes"]
            )
        return not removed, likes

    def record_view(
        self, guide_id: str, viewer_hash: str, *, now: float | None = None
    ) -> bool:
        """조회자·UTC 일자당 한 번만 조회수를 올린다. 올렸으면 True."""
        ts = time.time() if now is None else now
        day = int(ts // _DAY_SECONDS)
        with self._write() as db:
            db.execute(
                "DELETE FROM guide_views WHERE day < ?", (day - _VIEW_RETENTION_DAYS,)
            )
            inserted = db.execute(
                "INSERT OR IGNORE INTO guide_views(guide_id, viewer_hash, day)"
                " SELECT guide_id, ?, ? FROM guides WHERE guide_id = ?",
                (viewer_hash, day, guide_id),
            ).rowcount
            if inserted:
                db.execute(
                    "UPDATE guides SET views = views + 1 WHERE guide_id = ?",
                    (guide_id,),
                )
        return bool(inserted)

    def put_tree_layout(
        self,
        game: str,
        tree_version: str,
        *,
        etag: str,
        gzipped: bytes,
        now: float | None = None,
    ) -> None:
        """캡처한 트리 버전의 정적 레이아웃을 보관한다(같은 etag면 그대로 둔다)."""
        if game not in GUIDE_GAMES or not TREE_VERSION_RE.fullmatch(tree_version):
            raise ValueError("트리 레이아웃 키가 올바르지 않습니다")
        ts = time.time() if now is None else now
        with self._write() as db:
            db.execute(
                """
                INSERT INTO guide_tree_layouts(game, tree_version, etag, gzipped, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(game, tree_version) DO UPDATE SET
                    etag = excluded.etag, gzipped = excluded.gzipped,
                    updated_at = excluded.updated_at
                WHERE guide_tree_layouts.etag != excluded.etag
                """,
                (game, tree_version, etag, gzipped, ts),
            )
