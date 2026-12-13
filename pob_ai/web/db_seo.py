"""PoE 1 · PoE 2 정적 도감(DB) 및 공개 가이드의 해외(ENG)·국내(KOR) 검색엔진 최적화(SSR SEO + 동적 사이트맵)."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
import threading
import time
from typing import Any, Literal
from urllib.parse import quote

from starlette.responses import HTMLResponse

from pob_ai.games import GameId

from .db_store import (
    VALID_DB_ID,
    DbCategory,
    DbStore,
    DbUnavailableError,
    InvalidDbIdError,
)
from .guides_store import GuidesStore
from .i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundle, I18nBundleError
from .localization import LocalizationCatalog

LangCode = Literal["en", "ko"]

_PUBLIC_ORIGIN = "https://pobagent.com"
_HEAD_SEO_RE = re.compile(
    r"""<title\b[^>]*>.*?</title\s*>"""
    r"""|<meta\b[^>]*\b(?:name|property)\s*=\s*["'](?:og:(?:title|description|url|type|image|locale(?::alternate)?)|twitter:(?:title|description|image)|description|robots)["'][^>]*>"""
    r"""|<link\b[^>]*\brel\s*=\s*["'](?:canonical|alternate)["'][^>]*>""",
    re.IGNORECASE | re.DOTALL,
)
_HTML_LANG_RE = re.compile(r'(<html\b[^>]*\blang\s*=\s*["\'])([^"\']*)(["\'])', re.I)
_EMPTY_ROOT_MARKER = '<div id="root"></div>'
_VALID_CATEGORIES = ("items", "gems", "passives", "socketables", "affixes", "history")
_HIGH_VALUE_PASSIVE_TYPES = frozenset(
    {"Keystone", "Notable", "Mastery", "AscendancyNotable"}
)
_INDEXED_CATEGORIES: tuple[DbCategory, ...] = ("items", "gems", "socketables")
_MAX_COLLECTION_LINKS = 60
_MAX_DESCRIPTION_CHARS = 158
_GUIDES_SITEMAP_TTL_SEC = 60.0
_DB_PAGE_CACHE_CONTROL = "public, max-age=300, stale-while-revalidate=600"
_SITEMAP_CACHE_CONTROL = "public, max-age=3600"
_SHARD_NAME_RE = re.compile(
    r"^(?:core|guides|(?:poe1|poe2)-(?:items|gems|socketables|passives))$"
)

_GAME_LABELS: dict[GameId, tuple[str, str]] = {
    "poe2": ("Path of Exile 2", "패스 오브 엑자일 2"),
    "poe1": ("Path of Exile 1", "패스 오브 엑자일 1"),
}

_SECTION_META: dict[str, dict[str, str]] = {
    "items": {
        "ko": "장비",
        "en": "Items & Uniques",
        "desc_ko": "유니크 장비와 베이스 아이템의 능력치·요구 레벨·변형·패치 이력을 한국어와 영어로 검색하세요.",
        "desc_en": "Browse unique items and base equipment with stats, level requirements, variants, and patch history.",
    },
    "gems": {
        "ko": "스킬 젬",
        "en": "Skill & Support Gems",
        "desc_ko": "액티브 스킬 젬과 보조 젬의 레벨별 피해·마나 소모·품질 효과·태그를 한국어와 영어로 확인하세요.",
        "desc_en": "Browse active and support gems with level scaling, resource cost, quality bonuses, and tags.",
    },
    "passives": {
        "ko": "패시브 노드",
        "en": "Passive Skill Tree Nodes",
        "desc_ko": "키스톤·주요 패시브(노터블)·숙련·전직 노드의 상세 효과와 트리 위치를 검색하세요.",
        "desc_en": "Explore keystones, notables, masteries, and ascendancy passives from the passive skill tree.",
    },
    "socketables": {
        "ko": "룬·주얼",
        "en": "Runes, Soul Cores & Jewels",
        "desc_ko": "장착 슬롯별 룬·영혼 핵·우상·유니크 주얼 옵션을 한눈에 비교하세요.",
        "desc_en": "Browse runes, soul cores, idols, and jewels with slot-specific socket effects.",
    },
    "affixes": {
        "ko": "어픽스",
        "en": "Item Affixes & Crafting Modifiers",
        "desc_ko": "장비 부위별 접두/접미어, 티어 가중치, 태그 및 크래프팅 풀을 확인하세요.",
        "desc_en": "Inspect equipment prefixes, suffixes, mod tiers, tags, and crafting pools.",
    },
    "history": {
        "ko": "패치 이력",
        "en": "Patch Change History",
        "desc_ko": "업데이트별 아이템·스킬 젬·패시브 노드 변경 내역과 수치 비교(Diff)를 확인하세요.",
        "desc_en": "Track patch-by-patch changes across items, gems, and passive nodes.",
    },
}

_KIND_LABELS: dict[str, tuple[str, str]] = {
    "unique": ("고유", "Unique"),
    "base": ("베이스", "Base Item"),
    "active": ("액티브 스킬 젬", "Active Skill Gem"),
    "support": ("보조 젬", "Support Gem"),
    "rune": ("룬", "Rune"),
    "soul_core": ("영혼 핵", "Soul Core"),
    "idol": ("우상", "Idol"),
    "jewel": ("주얼", "Jewel"),
    "Keystone": ("핵심(키스톤)", "Keystone"),
    "Notable": ("주요(노터블)", "Notable"),
    "Mastery": ("숙련(마스터리)", "Mastery"),
    "AscendancyNotable": ("전직 주요", "Ascendancy Notable"),
    "Normal": ("일반 패시브", "Passive"),
}


@dataclass(frozen=True)
class CachedXmlPayload:
    """ETag와 사전 직렬화된 XML 바이트를 보관하는 사이트맵 캐시 항목."""

    fingerprint: str
    etag: str
    body: bytes
    built_at: float


def _compact_text(text: str, limit: int = _MAX_DESCRIPTION_CHARS) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _absolute_url(origin: str, path: str, lang: LangCode) -> str:
    base = origin.rstrip("/")
    clean_path = path if path.startswith("/") else f"/{path}"
    if lang == "ko":
        sep = "&" if "?" in clean_path else "?"
        return f"{base}{clean_path}{sep}lang=ko"
    return f"{base}{clean_path}"


def _xml_url_entry(origin: str, path: str, *, changefreq: str, priority: str) -> str:
    en_url = escape(_absolute_url(origin, path, "en"))
    ko_url = escape(_absolute_url(origin, path, "ko"))
    alt_links = (
        f'<xhtml:link rel="alternate" hreflang="en" href="{en_url}"/>'
        f'<xhtml:link rel="alternate" hreflang="ko" href="{ko_url}"/>'
        f'<xhtml:link rel="alternate" hreflang="x-default" href="{en_url}"/>'
    )
    return (
        f"<url><loc>{en_url}</loc>{alt_links}"
        f"<changefreq>{changefreq}</changefreq><priority>{priority}</priority></url>"
        f"<url><loc>{ko_url}</loc>{alt_links}"
        f"<changefreq>{changefreq}</changefreq><priority>{priority}</priority></url>"
    )


def _json_ld_tag(payload: Any) -> str:
    # HTML </script> 조기 종료 인젝션을 막기 위해 `<`를 이스케이프한다.
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    return f'<script type="application/ld+json">{raw}</script>\n'


def _html_escape_attr(value: str) -> str:
    return escape(value, quote=True)


class DbSeoService:
    """정적 DB 번들·로컬 한국어 사전·공개 가이드를 조합해 SSR 메타/본문 및 분할 사이트맵을 생성한다."""

    def __init__(
        self,
        db_store: DbStore,
        *,
        i18n_bundle: I18nBundle | None = None,
        localization: LocalizationCatalog | None = None,
        guides_store: GuidesStore | None = None,
        public_origin: str = _PUBLIC_ORIGIN,
    ) -> None:
        self._db = db_store
        self._bundle = i18n_bundle
        self._localization = localization
        self._guides = guides_store
        self._origin = public_origin.rstrip("/")
        self._lock = threading.RLock()
        self._ko_cache: dict[GameId, dict[str, Any]] = {}
        self._tree_index_cache: dict[
            GameId, tuple[str, dict[str, Any], dict[str, dict[str, Any]]]
        ] = {}
        self._sitemap_cache: dict[str, CachedXmlPayload] = {}
        self._default_bundle_attempted = False

    def _get_ko_dict(self, game: GameId) -> dict[str, Any]:
        """Lua/네트워크 호출 없이 번들 또는 로컬 스냅샷에서 한국어 사전을 로드·캐시한다."""
        with self._lock:
            cached = self._ko_cache.get(game)
            if cached is not None:
                return cached

        loaded: dict[str, Any] = {}
        bundle = self._bundle
        if bundle is None and not self._default_bundle_attempted:
            with self._lock:
                self._default_bundle_attempted = True
            if DEFAULT_BUNDLE_DIR.is_dir():
                try:
                    bundle = I18nBundle(DEFAULT_BUNDLE_DIR)
                    with self._lock:
                        self._bundle = bundle
                except I18nBundleError:
                    bundle = None

        if bundle is not None:
            try:
                parsed = json.loads(bundle.body(game, "ko"))
                if isinstance(parsed, dict):
                    loaded = parsed
            except (KeyError, ValueError, TypeError):
                loaded = {}

        if not loaded and self._localization is not None:
            try:
                snap = self._localization.read_cached_snapshot(game)
                data = snap.get("data") if isinstance(snap, dict) else None
                if isinstance(data, dict):
                    loaded = data
            except (OSError, ValueError, TypeError):
                loaded = {}

        with self._lock:
            self._ko_cache[game] = loaded
            return loaded

    def _translate_stat(self, game: GameId, line: str) -> str:
        ko = self._get_ko_dict(game)
        exact = ko.get("exactStats")
        if isinstance(exact, dict):
            hit = exact.get(line)
            if isinstance(hit, str) and hit:
                return hit
        return line

    def _passive_ko(
        self, game: GameId, node: dict[str, Any]
    ) -> tuple[str | None, str | None, list[str] | None]:
        ko = self._get_ko_dict(game)
        nodes_by_id = ko.get("nodesById")
        node_names = ko.get("nodeNames")
        classes = ko.get("classes")
        en_name = str(node.get("name") or "")
        vid = node.get("variantId") or node.get("id")
        ko_name: str | None = None
        ko_stats: list[str] | None = None
        if isinstance(nodes_by_id, dict) and vid is not None:
            entry = nodes_by_id.get(str(vid))
            if isinstance(entry, dict):
                entry_en = str(entry.get("en") or "")
                if not entry_en or entry_en.casefold() == en_name.casefold():
                    cand_name = entry.get("name")
                    if isinstance(cand_name, str) and cand_name:
                        ko_name = cand_name
                    cand_stats = entry.get("stats")
                    if isinstance(cand_stats, list) and cand_stats:
                        ko_stats = [str(s) for s in cand_stats if isinstance(s, str)]
        if ko_name is None and isinstance(node_names, dict) and en_name:
            cand = node_names.get(en_name)
            if isinstance(cand, str) and cand:
                ko_name = cand
        asc = node.get("ascendancy")
        asc_ko: str | None = None
        if isinstance(asc, str) and asc and isinstance(classes, dict):
            cand_asc = classes.get(asc)
            if isinstance(cand_asc, str) and cand_asc:
                asc_ko = cand_asc
        return ko_name, asc_ko, ko_stats

    def _get_tree_nodes(
        self, game: GameId
    ) -> tuple[str, dict[str, Any], dict[str, dict[str, Any]]] | None:
        """트리의 (treeVersion, meta, id -> node dict) 인덱스를 메모리 캐시로 돌려준다."""
        layout_meta = self._db.get_tree_layout_blob(game)
        if layout_meta is None:
            return None
        tree_version, blob = layout_meta
        with self._lock:
            cached = self._tree_index_cache.get(game)
            if cached is not None and cached[0] == tree_version:
                return cached
        try:
            data = json.loads(blob.raw)
        except (ValueError, RecursionError):
            return None
        nodes_raw = data.get("nodes") if isinstance(data, dict) else None
        if not isinstance(nodes_raw, list):
            return None
        by_id: dict[str, dict[str, Any]] = {}
        for node in nodes_raw:
            if isinstance(node, dict) and type(node.get("id")) is int:
                by_id[str(node["id"])] = node
        res = (tree_version, data, by_id)
        with self._lock:
            self._tree_index_cache[game] = res
            return res

    def _index_list(self, game: GameId, category: DbCategory) -> list[dict[str, Any]]:
        try:
            blob = self._db.get_index_blob(game)
            parsed = json.loads(blob.raw)
            rows = parsed.get(category, [])
            return rows if isinstance(rows, list) else []
        except (DbUnavailableError, ValueError, TypeError):
            return []

    def _index_row(
        self, game: GameId, category: DbCategory, item_id: str
    ) -> dict[str, Any] | None:
        if VALID_DB_ID.fullmatch(item_id) is None:
            return None
        try:
            return self._db._index_rows(game).get((category, item_id))
        except DbUnavailableError:
            return None

    def _detail_json(
        self, game: GameId, category: DbCategory, item_id: str
    ) -> dict[str, Any] | None:
        try:
            blob = self._db.get_detail_blob(game, category, item_id)
        except (DbUnavailableError, InvalidDbIdError, ValueError):
            return None
        if blob is None:
            return None
        try:
            parsed = json.loads(blob.raw)
            return parsed if isinstance(parsed, dict) else None
        except (ValueError, RecursionError):
            return None

    # -- 동적 사이트맵 인덱스 & 분할 샤드 --------------------------------------

    def _game_fingerprint(self, game: GameId) -> str:
        if not self._db.has_game(game):
            return f"{game}:none"
        try:
            manifest = self._db.manifest(game)
            files = manifest.get("files", {})
            index_sha = (
                files.get("index", {}).get("sha256", "")
                if isinstance(files, dict)
                else ""
            )
            tree_ver = str(manifest.get("treeVersion") or "")
            pob_ver = str(manifest.get("pobVersion") or "")
            return f"{game}:{pob_ver}:{tree_ver}:{index_sha[:12]}"
        except DbUnavailableError:
            return f"{game}:err"

    def _has_public_guides(self) -> bool:
        if self._guides is None:
            return False
        try:
            _, total = self._guides.list_public(sort="latest", page=1, page_size=1)
            return total > 0
        except Exception:
            return False

    def available_shards(self) -> list[str]:
        shards = ["core"]
        for game in ("poe2", "poe1"):
            if self._db.has_game(game):
                shards.extend(
                    [
                        f"{game}-items",
                        f"{game}-gems",
                        f"{game}-socketables",
                        f"{game}-passives",
                    ]
                )
        # Sitemaps 규격상 빈 <urlset>은 Google Search Console 오류가 되므로
        # 공개 가이드가 1편 이상 발행된 경우에만 guides 샤드를 노출한다.
        if self._has_public_guides():
            shards.append("guides")
        return shards

    def render_sitemap_index(self) -> tuple[bytes, str]:
        """분할 사이트맵 목록을 담은 `<sitemapindex>` XML과 ETag를 반환한다."""
        shards = self.available_shards()
        fp = (
            "|".join(self._game_fingerprint(g) for g in ("poe2", "poe1"))
            + "|"
            + ",".join(shards)
        )
        with self._lock:
            cached = self._sitemap_cache.get("__index__")
            if cached is not None and cached.fingerprint == fp:
                return cached.body, cached.etag

        entries: list[str] = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        ]
        for name in shards:
            loc = escape(f"{self._origin}/sitemaps/{name}.xml")
            entries.append(f"<sitemap><loc>{loc}</loc></sitemap>")
        entries.append("</sitemapindex>\n")
        body = "".join(entries).encode("utf-8")
        etag = sha256(body).hexdigest()[:24]
        with self._lock:
            self._sitemap_cache["__index__"] = CachedXmlPayload(
                fingerprint=fp, etag=etag, body=body, built_at=time.monotonic()
            )
        return body, etag

    def render_sitemap_shard(self, name: str) -> tuple[bytes, str] | None:
        """개별 분할 사이트맵(`<urlset>` + 다국어 `hreflang`) XML과 ETag를 반환한다."""
        if _SHARD_NAME_RE.fullmatch(name) is None:
            return None

        if name == "guides":
            if self._guides is None:
                return None
            with self._lock:
                cached = self._sitemap_cache.get(name)
                if (
                    cached is not None
                    and time.monotonic() - cached.built_at < _GUIDES_SITEMAP_TTL_SEC
                ):
                    return cached.body, cached.etag
            urls: list[str] = []
            try:
                page = 1
                while page <= 25:
                    records, total = self._guides.list_public(
                        sort="latest", page=page, page_size=50
                    )
                    if not records:
                        break
                    for rec in records:
                        urls.append(
                            _xml_url_entry(
                                self._origin,
                                f"/g/{quote(rec.guide_id, safe='')}",
                                changefreq="weekly",
                                priority="0.8",
                            )
                        )
                    if page * 50 >= total:
                        break
                    page += 1
            except Exception:
                urls = []
            if not urls:
                with self._lock:
                    self._sitemap_cache.pop(name, None)
                return None
            xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
                ' xmlns:xhtml="http://www.w3.org/1999/xhtml">'
                + "".join(urls)
                + "</urlset>\n"
            ).encode("utf-8")
            etag = sha256(xml).hexdigest()[:24]
            with self._lock:
                self._sitemap_cache[name] = CachedXmlPayload(
                    fingerprint="guides", etag=etag, body=xml, built_at=time.monotonic()
                )
            return xml, etag

        if name == "core":
            fp = "|".join(self._game_fingerprint(g) for g in ("poe2", "poe1"))
            with self._lock:
                cached = self._sitemap_cache.get(name)
                if cached is not None and cached.fingerprint == fp:
                    return cached.body, cached.etag
            core_paths: list[tuple[str, str, str]] = [
                ("/", "daily", "1.0"),
                ("/db", "weekly", "0.9"),
                ("/guides", "daily", "0.9"),
            ]
            for game in ("poe2", "poe1"):
                if not self._db.has_game(game):
                    continue
                for cat in _VALID_CATEGORIES:
                    core_paths.append((f"/db/{game}/{cat}", "weekly", "0.85"))
            body_urls = [
                _xml_url_entry(self._origin, path, changefreq=freq, priority=prio)
                for path, freq, prio in core_paths
            ]
            xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
                ' xmlns:xhtml="http://www.w3.org/1999/xhtml">'
                + "".join(body_urls)
                + "</urlset>\n"
            ).encode("utf-8")
            etag = sha256(xml).hexdigest()[:24]
            with self._lock:
                self._sitemap_cache[name] = CachedXmlPayload(
                    fingerprint=fp, etag=etag, body=xml, built_at=time.monotonic()
                )
            return xml, etag

        game_str, _, category = name.partition("-")
        game: GameId = "poe2" if game_str == "poe2" else "poe1"
        if not self._db.has_game(game):
            return None

        fp = self._game_fingerprint(game)
        with self._lock:
            cached = self._sitemap_cache.get(name)
            if cached is not None and cached.fingerprint == fp:
                return cached.body, cached.etag

        url_chunks: list[str] = []
        if category in _INDEXED_CATEGORIES:
            cat_typed: DbCategory = category  # type: ignore[assignment]
            for row in self._index_list(game, cat_typed):
                item_id = row.get("id")
                if (
                    not isinstance(item_id, str)
                    or VALID_DB_ID.fullmatch(item_id) is None
                ):
                    continue
                url_chunks.append(
                    _xml_url_entry(
                        self._origin,
                        f"/db/{game}/{category}/{quote(item_id, safe='')}",
                        changefreq="weekly",
                        priority="0.7",
                    )
                )
        elif category == "passives":
            tree = self._get_tree_nodes(game)
            if tree is not None:
                _, _, by_id = tree
                seen_ids: set[str] = set()
                for node_id, node in by_id.items():
                    if node_id in seen_ids:
                        continue
                    node_type = str(node.get("type") or "")
                    node_name = node.get("name")
                    if (
                        isinstance(node_name, str)
                        and node_name
                        and node_type in _HIGH_VALUE_PASSIVE_TYPES
                    ):
                        seen_ids.add(node_id)
                        url_chunks.append(
                            _xml_url_entry(
                                self._origin,
                                f"/db/{game}/passives/{node_id}",
                                changefreq="monthly",
                                priority="0.65",
                            )
                        )
        else:
            return None

        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
            ' xmlns:xhtml="http://www.w3.org/1999/xhtml">'
            + "".join(url_chunks)
            + "</urlset>\n"
        ).encode("utf-8")
        etag = sha256(xml).hexdigest()[:24]
        with self._lock:
            self._sitemap_cache[name] = CachedXmlPayload(
                fingerprint=fp, etag=etag, body=xml, built_at=time.monotonic()
            )
        return xml, etag

    # -- 서버사이드 SEO 헤드 · JSON-LD · 시맨틱 본문 렌더 ----------------------

    def _inject_html(
        self,
        index_html: Path,
        *,
        lang: LangCode,
        title: str,
        description: str,
        canonical_path: str,
        hreflang_path: str | None = None,
        og_type: str = "website",
        og_image: str | None = None,
        noindex: bool = False,
        json_lds: list[Any] | None = None,
        semantic_body_html: str | None = None,
        status_code: int = 200,
        cache_control: str = _DB_PAGE_CACHE_CONTROL,
    ) -> HTMLResponse:
        raw_html = index_html.read_text(encoding="utf-8")
        if "</head>" not in raw_html:
            # 최소 스텁 HTML을 쓰는 단위 테스트를 깨뜨리지 않는다.
            return HTMLResponse(
                raw_html,
                status_code=status_code,
                headers={"Cache-Control": cache_control},
            )

        canonical_url = _absolute_url(self._origin, canonical_path, "en")
        if lang == "ko" and not noindex:
            canonical_url = _absolute_url(self._origin, canonical_path, "ko")
        alt_base = hreflang_path if hreflang_path is not None else canonical_path
        en_url = _absolute_url(self._origin, alt_base, "en")
        ko_url = _absolute_url(self._origin, alt_base, "ko")

        safe_title = escape(title)
        safe_desc = _html_escape_attr(_compact_text(description))
        safe_canon = _html_escape_attr(canonical_url)
        safe_en = _html_escape_attr(en_url)
        safe_ko = _html_escape_attr(ko_url)
        safe_img = _html_escape_attr(og_image or f"{self._origin}/og-card.png")

        locale = "ko_KR" if lang == "ko" else "en_US"
        alt_locale = "en_US" if lang == "ko" else "ko_KR"

        head_tags = [
            f"<title>{safe_title}</title>\n",
            f'<meta name="description" content="{safe_desc}" />\n',
            f'<meta property="og:type" content="{escape(og_type)}" />\n',
            f'<meta property="og:locale" content="{locale}" />\n',
            f'<meta property="og:locale:alternate" content="{alt_locale}" />\n',
            f'<meta property="og:title" content="{safe_title}" />\n',
            f'<meta property="og:description" content="{safe_desc}" />\n',
            f'<meta property="og:url" content="{safe_canon}" />\n',
            f'<meta property="og:image" content="{safe_img}" />\n',
            f'<meta name="twitter:title" content="{safe_title}" />\n',
            f'<meta name="twitter:description" content="{safe_desc}" />\n',
            f'<meta name="twitter:image" content="{safe_img}" />\n',
        ]
        if noindex:
            head_tags.append('<meta name="robots" content="noindex, follow" />\n')
        else:
            head_tags.extend(
                [
                    f'<link rel="canonical" href="{safe_canon}" />\n',
                    f'<link rel="alternate" hreflang="en" href="{safe_en}" />\n',
                    f'<link rel="alternate" hreflang="ko" href="{safe_ko}" />\n',
                    f'<link rel="alternate" hreflang="x-default" href="{safe_en}" />\n',
                ]
            )
        if json_lds:
            for item in json_lds:
                head_tags.append(_json_ld_tag(item))

        head, sep, body = raw_html.partition("</head>")
        head = _HTML_LANG_RE.sub(rf"\g<1>{lang}\g<3>", head, count=1)
        head = _HEAD_SEO_RE.sub("", head)
        if semantic_body_html and _EMPTY_ROOT_MARKER in body:
            ssr_block = (
                '<div id="root">'
                '<main class="pob-ssr-shell" style="min-height:100vh;background:#08080a;color:#e4dfd3;padding:32px 24px;font-family:system-ui,sans-serif">'
                f"{semantic_body_html}"
                "</main></div>"
            )
            body = body.replace(_EMPTY_ROOT_MARKER, ssr_block, 1)

        return HTMLResponse(
            head + "".join(head_tags) + sep + body,
            status_code=status_code,
            headers={"Cache-Control": cache_control},
        )

    def _breadcrumb(self, items: list[tuple[str, str]]) -> dict[str, Any]:
        return {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": idx,
                    "name": name,
                    "item": f"{self._origin}{path}",
                }
                for idx, (name, path) in enumerate(items, start=1)
            ],
        }

    def _lang_switch_links(self, path: str, lang: LangCode) -> str:
        en_href = escape(path)
        ko_href = escape(f"{path}?lang=ko")
        return (
            '<nav aria-label="Language">'
            f'<a href="{en_href}" hreflang="en">English</a> · '
            f'<a href="{ko_href}" hreflang="ko">한국어</a>'
            "</nav>"
        )

    def _render_not_found(
        self, index_html: Path, path: str, lang: LangCode
    ) -> HTMLResponse:
        title = (
            "DB 항목을 찾을 수 없습니다 | POB AGENT"
            if lang == "ko"
            else "Entry Not Found — PoE Database | POB AGENT"
        )
        desc = (
            "요청하신 Path of Exile DB 항목을 찾을 수 없습니다."
            if lang == "ko"
            else "The requested Path of Exile database entry could not be found."
        )
        body = (
            f"<h1>{escape(title)}</h1>"
            f"<p>{escape(desc)}</p>"
            '<p><a href="/db">POB AGENT DB</a></p>'
        )
        return self._inject_html(
            index_html,
            lang=lang,
            title=title,
            description=desc,
            canonical_path=path,
            noindex=True,
            semantic_body_html=body,
            status_code=404,
            cache_control="no-store",
        )

    def _render_db_category_page(
        self,
        index_html: Path,
        *,
        game: GameId,
        category: str,
        lang: LangCode,
        is_root_db: bool = False,
    ) -> HTMLResponse:
        game_en, game_ko = _GAME_LABELS[game]
        sec = _SECTION_META[category]
        if is_root_db:
            canon = "/db"
            if lang == "ko":
                title = "PoE 2 · PoE 1 한글·영문 통합 DB — 장비·스킬 젬·패시브·룬·어픽스 | POB AGENT"
                desc = "Path of Exile 2 & 1 공식 패치 데이터 기반 장비, 스킬 젬, 패시브 트리, 룬/주얼, 어픽스, 패치 변경 이력 통합 데이터베이스."
            else:
                title = "PoE 2 & PoE 1 Database — Items, Gems, Passives, Runes & Affixes | POB AGENT"
                desc = "Complete Path of Exile 2 and PoE 1 database powered by native PoB game data: uniques, skill gems, passive tree nodes, runes, affixes, and patch diffs."
        else:
            canon = f"/db/{game}/{category}"
            if lang == "ko":
                title = f"{game_ko} {sec['ko']} DB ({sec['en']}) | POB AGENT"
                desc = f"{game_ko} {sec['ko']} 도감 — {sec['desc_ko']}"
            else:
                title = f"{game_en} {sec['en']} Database ({sec['ko']}) | POB AGENT"
                desc = f"{game_en} {sec['en']} — {sec['desc_en']}"

        nav_links = [
            f'<a href="/db/{g}/{c}">{escape(_GAME_LABELS[g][1 if lang == "ko" else 0])} {escape(_SECTION_META[c]["ko" if lang == "ko" else "en"])}</a>'
            for g in ("poe2", "poe1")
            if self._db.has_game(g)
            for c in _VALID_CATEGORIES
        ]

        sample_links: list[str] = []
        if category in _INDEXED_CATEGORIES and self._db.has_game(game):
            cat_typed: DbCategory = category  # type: ignore[assignment]
            rows = self._index_list(game, cat_typed)[:_MAX_COLLECTION_LINKS]
            for row in rows:
                item_id = row.get("id")
                if not isinstance(item_id, str):
                    continue
                en_n = str(row.get("name") or item_id)
                ko_n = str(row.get("nameKo") or "")
                label = (
                    f"{ko_n} ({en_n})"
                    if (lang == "ko" and ko_n and ko_n != en_n)
                    else (f"{en_n} ({ko_n})" if ko_n and ko_n != en_n else en_n)
                )
                href = f"/db/{game}/{category}/{quote(item_id, safe='')}"
                if lang == "ko":
                    href += "?lang=ko"
                sample_links.append(
                    f'<li><a href="{escape(href)}">{escape(label)}</a></li>'
                )
        elif category == "passives" and self._db.has_game(game):
            tree = self._get_tree_nodes(game)
            if tree is not None:
                _, _, by_id = tree
                count = 0
                for node_id, node in by_id.items():
                    if count >= _MAX_COLLECTION_LINKS:
                        break
                    node_name = node.get("name")
                    node_type = str(node.get("type") or "")
                    if (
                        not isinstance(node_name, str)
                        or not node_name
                        or node_type not in _HIGH_VALUE_PASSIVE_TYPES
                    ):
                        continue
                    ko_n, _, _ = self._passive_ko(game, node)
                    label = (
                        f"{ko_n} ({node_name})"
                        if (lang == "ko" and ko_n and ko_n != node_name)
                        else (
                            f"{node_name} ({ko_n})"
                            if ko_n and ko_n != node_name
                            else node_name
                        )
                    )
                    href = f"/db/{game}/passives/{node_id}"
                    if lang == "ko":
                        href += "?lang=ko"
                    sample_links.append(
                        f'<li><a href="{escape(href)}">{escape(label)}</a></li>'
                    )
                    count += 1

        body = (
            f"<h1>{escape(title)}</h1>"
            f"<p>{escape(desc)}</p>"
            + self._lang_switch_links(canon, lang)
            + f'<nav aria-label="Database sections">{" · ".join(nav_links)}</nav>'
            + (f"<ul>{''.join(sample_links)}</ul>" if sample_links else "")
        )
        crumbs = [("POB AGENT", "/"), ("DB", "/db")]
        if not is_root_db:
            crumbs.append((sec["ko" if lang == "ko" else "en"], canon))
        json_lds = [
            {
                "@context": "https://schema.org",
                "@type": "CollectionPage",
                "name": title,
                "description": desc,
                "url": _absolute_url(self._origin, canon, lang),
            },
            self._breadcrumb(crumbs),
        ]
        return self._inject_html(
            index_html,
            lang=lang,
            title=title,
            description=desc,
            canonical_path=canon,
            json_lds=json_lds,
            semantic_body_html=body,
        )

    def _render_item_detail(
        self,
        index_html: Path,
        *,
        game: GameId,
        category: DbCategory,
        item_id: str,
        lang: LangCode,
    ) -> HTMLResponse:
        row = self._index_row(game, category, item_id)
        detail = self._detail_json(game, category, item_id)
        if row is None or detail is None:
            return self._render_not_found(
                index_html, f"/db/{game}/{category}/{item_id}", lang
            )

        game_en, game_ko = _GAME_LABELS[game]
        en_name = str(row.get("name") or detail.get("name") or item_id)
        ko_name = str(row.get("nameKo") or "")
        base_en = str(row.get("baseName") or "")
        base_ko = str(row.get("baseNameKo") or "")
        kind_key = str(
            row.get("kind")
            or (
                "support"
                if row.get("support")
                else "active"
                if category == "gems"
                else ""
            )
        )
        kind_ko, kind_en = _KIND_LABELS.get(kind_key, ("", ""))

        stat_lines: list[str] = []
        if category == "items":
            item_obj = (
                detail.get("item") if isinstance(detail.get("item"), dict) else {}
            )
            for key in ("implicits", "explicits", "enchantModifiers"):
                vals = item_obj.get(key)
                if isinstance(vals, list):
                    stat_lines.extend(str(v) for v in vals if isinstance(v, str))
            if not stat_lines:
                stat_lines = [
                    str(s)
                    for s in (row.get("summaryLines") or [])
                    if isinstance(s, str)
                ]
        elif category == "gems":
            tip = (
                detail.get("tooltip") if isinstance(detail.get("tooltip"), dict) else {}
            )
            tip_desc = tip.get("description")
            if isinstance(tip_desc, str) and tip_desc:
                stat_lines.append(tip_desc)
            for st in tip.get("stats") or []:
                if isinstance(st, str):
                    stat_lines.append(st)
            if not stat_lines and isinstance(row.get("summaryLine"), str):
                stat_lines.append(row["summaryLine"])
        else:
            rbs = detail.get("runeBySlot")
            if isinstance(rbs, dict):
                for slot_key, slot_info in list(rbs.items())[:6]:
                    if isinstance(slot_info, dict) and isinstance(
                        slot_info.get("lines"), list
                    ):
                        lines_joined = " / ".join(
                            str(x) for x in slot_info["lines"] if isinstance(x, str)
                        )
                        if lines_joined:
                            stat_lines.append(f"[{slot_key}] {lines_joined}")
            item_obj = (
                detail.get("item") if isinstance(detail.get("item"), dict) else {}
            )
            if not stat_lines and isinstance(item_obj.get("explicits"), list):
                stat_lines.extend(
                    str(v) for v in item_obj["explicits"] if isinstance(v, str)
                )
            if not stat_lines and isinstance(row.get("summaryLine"), str):
                stat_lines.append(row["summaryLine"])

        if lang == "ko":
            disp_name = (
                f"{ko_name} ({en_name})" if ko_name and ko_name != en_name else en_name
            )
            title = f"{disp_name} — {game_ko} {kind_ko or _SECTION_META[category]['ko']} DB | POB AGENT"
            rendered_lines = [self._translate_stat(game, s) for s in stat_lines[:12]]
            base_part = f"{base_ko or base_en} · " if (base_ko or base_en) else ""
            req_part = f"요구 레벨 {row['reqLevel']} · " if row.get("reqLevel") else ""
            desc = (
                f"{disp_name} ({game_ko}) — {base_part}{req_part}{' · '.join(rendered_lines[:4])}"
                if rendered_lines
                else f"{disp_name} ({game_ko}) 상세 능력치, 장착 조건 및 변경 이력."
            )
        else:
            disp_name = (
                f"{en_name} ({ko_name})" if ko_name and ko_name != en_name else en_name
            )
            title = f"{disp_name} — {game_en} {kind_en or _SECTION_META[category]['en']} | POB AGENT DB"
            rendered_lines = stat_lines[:12]
            base_part = f"{base_en} · " if base_en else ""
            req_part = f"Req Lv.{row['reqLevel']} · " if row.get("reqLevel") else ""
            desc = (
                f"{en_name} ({game_en}) — {base_part}{req_part}{' · '.join(rendered_lines[:4])}"
                if rendered_lines
                else f"{en_name} ({game_en}) stats, requirements, variants, and patch history."
            )

        canon = f"/db/{game}/{category}/{quote(item_id, safe='')}"
        icon_path = row.get("iconUrl")
        og_img = (
            f"{self._origin}{icon_path}"
            if isinstance(icon_path, str) and icon_path.startswith("/")
            else None
        )

        li_html = "".join(f"<li>{escape(line)}</li>" for line in rendered_lines)
        body = (
            f"<h1>{escape(disp_name)}</h1>"
            f"<p>{escape(desc)}</p>"
            + self._lang_switch_links(canon, lang)
            + (f"<ul>{li_html}</ul>" if li_html else "")
            + f'<p><a href="/db/{game}/{category}">{escape(_SECTION_META[category]["ko" if lang == "ko" else "en"])}</a></p>'
        )
        json_lds = [
            {
                "@context": "https://schema.org",
                "@type": "DefinedTerm",
                "name": ko_name if (lang == "ko" and ko_name) else en_name,
                "alternateName": en_name
                if (lang == "ko" and ko_name and ko_name != en_name)
                else (ko_name or None),
                "description": _compact_text(desc),
                "url": _absolute_url(self._origin, canon, lang),
            },
            self._breadcrumb(
                [
                    ("POB AGENT", "/"),
                    ("DB", "/db"),
                    (
                        _SECTION_META[category]["ko" if lang == "ko" else "en"],
                        f"/db/{game}/{category}",
                    ),
                    (ko_name if (lang == "ko" and ko_name) else en_name, canon),
                ]
            ),
        ]
        return self._inject_html(
            index_html,
            lang=lang,
            title=title,
            description=desc,
            canonical_path=canon,
            og_type="article",
            og_image=og_img,
            json_lds=json_lds,
            semantic_body_html=body,
        )

    def _render_passive_detail(
        self,
        index_html: Path,
        *,
        game: GameId,
        raw_id: str,
        lang: LangCode,
    ) -> HTMLResponse:
        tree = self._get_tree_nodes(game)
        if tree is None:
            return self._render_not_found(
                index_html, f"/db/{game}/passives/{raw_id}", lang
            )

        tree_version, _, by_id = tree
        ver_part, sep, nid = raw_id.partition(":")
        if not sep:
            nid = ver_part
        elif ver_part != tree_version:
            return self._render_not_found(
                index_html, f"/db/{game}/passives/{raw_id}", lang
            )

        node = by_id.get(nid) if re.fullmatch(r"[0-9]+", nid) else None
        if node is None:
            return self._render_not_found(
                index_html, f"/db/{game}/passives/{raw_id}", lang
            )

        game_en, game_ko = _GAME_LABELS[game]
        en_name = str(node.get("name") or f"Node #{nid}")
        ko_name, asc_ko, ko_stats = self._passive_ko(game, node)
        node_type = str(node.get("type") or "Normal")
        kind_ko, kind_en = _KIND_LABELS.get(node_type, ("패시브", "Passive"))
        raw_stats = [str(s) for s in (node.get("stats") or []) if isinstance(s, str)]

        if lang == "ko":
            disp_name = (
                f"{ko_name} ({en_name})" if ko_name and ko_name != en_name else en_name
            )
            asc_part = (
                f"{asc_ko} · "
                if asc_ko
                else (f"{node.get('ascendancy')} · " if node.get("ascendancy") else "")
            )
            rendered_stats = (
                ko_stats
                if ko_stats
                else [self._translate_stat(game, s) for s in raw_stats]
            )
            title = f"{disp_name} — {game_ko} {kind_ko} 패시브 DB | POB AGENT"
            desc = (
                f"{disp_name} ({game_ko} {asc_part}{kind_ko}) — {' · '.join(rendered_stats[:4])}"
                if rendered_stats
                else f"{disp_name} ({game_ko}) 패시브 노드 효과."
            )
        else:
            disp_name = (
                f"{en_name} ({ko_name})" if ko_name and ko_name != en_name else en_name
            )
            asc_part = f"{node.get('ascendancy')} · " if node.get("ascendancy") else ""
            rendered_stats = raw_stats
            title = f"{disp_name} — {game_en} {kind_en} Passive | POB AGENT DB"
            desc = (
                f"{en_name} ({game_en} {asc_part}{kind_en}) — {' · '.join(rendered_stats[:4])}"
                if rendered_stats
                else f"{en_name} ({game_en}) passive skill tree node effects."
            )

        # 버전 프리픽스가 붙은 주소라도 현재 트리 노드의 영구 정규 URL은 /db/{game}/passives/{nid}
        canon = f"/db/{game}/passives/{nid}"
        li_html = "".join(f"<li>{escape(s)}</li>" for s in rendered_stats[:12])
        body = (
            f"<h1>{escape(disp_name)}</h1>"
            f"<p>{escape(desc)}</p>"
            + self._lang_switch_links(canon, lang)
            + (f"<ul>{li_html}</ul>" if li_html else "")
            + f'<p><a href="/db/{game}/passives">{escape(_SECTION_META["passives"]["ko" if lang == "ko" else "en"])}</a></p>'
        )
        json_lds = [
            {
                "@context": "https://schema.org",
                "@type": "DefinedTerm",
                "name": ko_name if (lang == "ko" and ko_name) else en_name,
                "alternateName": en_name
                if (lang == "ko" and ko_name and ko_name != en_name)
                else (ko_name or None),
                "description": _compact_text(desc),
                "url": _absolute_url(self._origin, canon, lang),
            },
            self._breadcrumb(
                [
                    ("POB AGENT", "/"),
                    ("DB", "/db"),
                    (
                        _SECTION_META["passives"]["ko" if lang == "ko" else "en"],
                        f"/db/{game}/passives",
                    ),
                    (ko_name if (lang == "ko" and ko_name) else en_name, canon),
                ]
            ),
        ]
        return self._inject_html(
            index_html,
            lang=lang,
            title=title,
            description=desc,
            canonical_path=canon,
            og_type="article",
            json_lds=json_lds,
            semantic_body_html=body,
        )

    def _render_guides_directory_page(
        self, index_html: Path, lang: LangCode
    ) -> HTMLResponse:
        if lang == "ko":
            title = "PoE 2 · PoE 1 빌드 가이드 모음 — 실측 PoB 스탯·패시브·장비 공략 | POB AGENT"
            desc = "Path of Exile 2 & 1 유저들이 직접 검증된 PoB 스냅샷으로 작성한 빌드 가이드, 패시브 트리, 스킬·장비 공략을 검색하세요."
        else:
            title = "PoE 2 & PoE 1 Build Guides — Live PoB Trees, Gear & Gem Links | POB AGENT"
            desc = "Browse Path of Exile 2 and PoE 1 build guides with interactive passive trees, skill gem links, gear snapshots, and PoB calculations."

        guide_links: list[str] = []
        if self._guides is not None:
            try:
                records, _ = self._guides.list_public(
                    sort="latest", page=1, page_size=40
                )
                for rec in records:
                    meta = rec.published_meta or {}
                    g_title = str(meta.get("title") or rec.title or rec.guide_id)
                    href = f"/g/{quote(rec.guide_id, safe='')}"
                    if lang == "ko":
                        href += "?lang=ko"
                    guide_links.append(
                        f'<li><a href="{escape(href)}">{escape(g_title)}</a></li>'
                    )
            except Exception:
                guide_links = []

        body = (
            f"<h1>{escape(title)}</h1>"
            f"<p>{escape(desc)}</p>"
            + self._lang_switch_links("/guides", lang)
            + (f"<ul>{''.join(guide_links)}</ul>" if guide_links else "")
        )
        json_lds = [
            {
                "@context": "https://schema.org",
                "@type": "CollectionPage",
                "name": title,
                "description": desc,
                "url": _absolute_url(self._origin, "/guides", lang),
            },
            self._breadcrumb([("POB AGENT", "/"), ("Guides", "/guides")]),
        ]
        return self._inject_html(
            index_html,
            lang=lang,
            title=title,
            description=desc,
            canonical_path="/guides",
            json_lds=json_lds,
            semantic_body_html=body,
        )

    def render_home_page(self, index_html: Path, lang: LangCode) -> HTMLResponse:
        """홈(/)의 lang · hreflang · WebApplication JSON-LD를 보강해 반환한다."""
        raw_html = index_html.read_text(encoding="utf-8")
        if "</head>" not in raw_html:
            return HTMLResponse(raw_html, headers={"Cache-Control": "no-store"})
        if lang == "ko":
            title = "POB AGENT (BETA) — PoE 1 & PoE 2 한글 웹 PoB · 빌드 분석 · 통합 DB"
            desc = "설치 없는 웹/모바일 Path of Building 1 & 2 — PoB 공유코드·pobb.in·Maxroll·인게임 .build 지원, 한글 패시브·장비·스킬 통합 DB 및 업그레이드 추천."
        else:
            title = "POB AGENT (BETA) — Is Your Build Good? (PoE1 & PoE2)"
            desc = "No-install Web Path of Building for PoE 1 & 2 powered by the real upstream PoB engine — passive tree diff, gear/runes, item & gem DB, and upgrade recommendations."
        json_lds = [
            {
                "@context": "https://schema.org",
                "@type": "WebSite",
                "name": "POB AGENT",
                "url": f"{self._origin}/",
                "inLanguage": ["en", "ko"],
            },
            {
                "@context": "https://schema.org",
                "@type": "WebApplication",
                "name": "POB AGENT",
                "applicationCategory": "GameApplication",
                "operatingSystem": "Web",
                "url": f"{self._origin}/",
                "description": desc,
            },
        ]
        return self._inject_html(
            index_html,
            lang=lang,
            title=title,
            description=desc,
            canonical_path="/",
            json_lds=json_lds,
            cache_control="no-store",
        )

    def render_page(
        self, index_html: Path, path: str, lang: LangCode
    ) -> HTMLResponse | None:
        """DB(/db...) 또는 가이드 목록(/guides) 경로에 대한 SSR SEO HTML을 반환한다."""
        clean = path.rstrip("/") or "/"
        if clean == "/guides":
            return self._render_guides_directory_page(index_html, lang)

        if clean == "/db":
            default_game: GameId = "poe2" if self._db.has_game("poe2") else "poe1"
            return self._render_db_category_page(
                index_html,
                game=default_game,
                category="items",
                lang=lang,
                is_root_db=True,
            )

        if not clean.startswith("/db/"):
            return None

        parts = [p for p in clean.split("/")[2:] if p]
        if not parts or parts[0] not in ("poe1", "poe2"):
            return self._render_not_found(index_html, clean, lang)
        game: GameId = parts[0]  # type: ignore[assignment]
        category = parts[1] if len(parts) >= 2 else "items"
        if category not in _VALID_CATEGORIES or len(parts) > 3:
            return self._render_not_found(index_html, clean, lang)

        if len(parts) == 2 or (len(parts) == 1):
            return self._render_db_category_page(
                index_html, game=game, category=category, lang=lang
            )

        item_id = parts[2]
        if category in ("affixes", "history"):
            return self._render_not_found(index_html, clean, lang)
        if category == "passives":
            return self._render_passive_detail(
                index_html, game=game, raw_id=item_id, lang=lang
            )
        cat_typed: DbCategory = category  # type: ignore[assignment]
        return self._render_item_detail(
            index_html, game=game, category=cat_typed, item_id=item_id, lang=lang
        )
