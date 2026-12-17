"""Resolve and cache game item artwork published by RePoE."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile

from pob_ai.games import GameId

from ._source_names import ascii_aliases

DEFAULT_ITEM_ASSET_CACHE = Path(__file__).resolve().parents[1] / "out" / "item_assets"
DEFAULT_BUNDLED_ITEM_ASSETS_DIR = (
    Path(__file__).resolve().parent / "data" / "item_assets"
)
_REPOE = "https://repoe-fork.github.io/"
_SOURCES = {"bases": "base_items.min.json", "uniques": "uniques.min.json"}
_FRESH_SECONDS = 24 * 60 * 60
_RETRY_SECONDS = 5 * 60
_MAX_CATALOGUE_BYTES = 8 * 1024 * 1024
_MAX_IMAGE_BYTES = 2 * 1024 * 1024
_PATH_PART = re.compile(r"[A-Za-z0-9_.' -]+")
_GEM_ART_ROOT = "art/2ditems/gems/"
_JEWEL_ART_ROOT = "Art/2DItems/Jewels/"
_GEM_TIER_SUFFIX = re.compile(r" (?:i|ii|iii|iv|v)$")
_BASE_VARIANT_SUFFIX = re.compile(r"\s*\([^)]*\)$")
_ALLOWED_ART_PREFIXES: tuple[tuple[str, ...], ...] = (
    ("Art", "2DItems"),
    ("Art", "2DArt", "SkillIcons"),
    ("Art", "2DArt", "BuffIcons"),
    ("Art", "Textures", "Interface", "2D", "2DArt", "SkillIcons"),
)
_LOG = logging.getLogger(__name__)


class InvalidItemAssetPath(ValueError):
    """The requested path is outside the item artwork namespace."""


class ItemAssetNotFound(FileNotFoundError):
    """RePoE does not serve the requested item artwork."""


class ItemAssetUnavailable(RuntimeError):
    """Item artwork cannot be fetched, verified or cached."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def _fetch_bytes(url: str, limit: int) -> bytes:
    request = Request(url, headers={"User-Agent": "PoB AI Web/1.0"})
    try:
        with build_opener(_NoRedirect).open(request, timeout=6) as response:
            body = response.read(limit + 1)
    except HTTPError as exc:
        exc.close()
        if exc.code == 404:
            raise ItemAssetNotFound("Item artwork source was not found") from None
        raise ItemAssetUnavailable(
            f"Item artwork source responded with HTTP {exc.code}"
        ) from None
    except (OSError, HTTPException) as exc:
        raise ItemAssetUnavailable("Could not reach the item artwork source") from exc
    if len(body) > limit:
        raise ItemAssetUnavailable(
            "Item artwork source response exceeded its size limit"
        )
    return body


def _matching_art_prefix(parts: list[str]) -> tuple[str, ...] | None:
    """허용된 공식 아이템·스킬 아이콘 프리픽스 중 일치하는 항목을 반환한다."""
    for prefix in _ALLOWED_ART_PREFIXES:
        if len(parts) > len(prefix) and tuple(parts[: len(prefix)]) == prefix:
            return prefix
    return None


def _is_repoe_path(path: str) -> bool:
    """RePoE 원격 호스트에서 내려받을 수 있는 Art/2DItems 경로인지 판별한다."""
    return path.startswith("Art/2DItems/")


def _is_blank_gem_placeholder(path: str | None) -> bool:
    return bool(path and path.casefold().endswith("/blankgem.webp"))


def _validate_path(path: str) -> str:
    parts = path.split("/")
    prefix = _matching_art_prefix(parts)
    if (
        len(path) > 240
        or prefix is None
        or (prefix == ("Art", "2DItems") and len(parts) < 4)
        or not parts[-1].endswith(".webp")
        or any(
            _PATH_PART.fullmatch(part) is None
            or part.startswith((".", " "))
            or part.endswith((".", " "))
            for part in parts[len(prefix) :]
        )
    ):
        raise InvalidItemAssetPath("Expected a WebP path inside allowed Art prefixes")
    return quote(path, safe="/")


def _canonical_name(value: Any) -> str:
    return value.strip().casefold() if isinstance(value, str) else ""


def _toggle_support_suffix(name: str) -> str:
    if name.endswith(" support"):
        return name.removesuffix(" support")
    return f"{name} support"


@dataclass(frozen=True)
class _JewelAppearance:
    art: str
    variants: tuple[str, ...] = ()
    modifiers: tuple[str, ...] = ()


# RePoE lists these distinct jewels under the same title without a base or modifier key.
# The first appearance for each base is PoB's selected variant in catalogue rows.
_JEWEL_APPEARANCES: dict[tuple[GameId, str, str], tuple[_JewelAppearance, ...]] = {
    ("poe1", "combat focus", "crimson jewel"): (_JewelAppearance("ElementalHitCold"),),
    ("poe1", "combat focus", "viridian jewel"): (
        _JewelAppearance("ElementalHitLightening"),
    ),
    ("poe1", "combat focus", "cobalt jewel"): (_JewelAppearance("ElementalHitFire"),),
    ("poe1", "grand spectrum", "crimson jewel"): (
        _JewelAppearance(
            "GrandSpectrum3_Red",
            ("current - min endurance charge",),
            ("minimum endurance charges",),
        ),
        _JewelAppearance(
            "GrandSpectrum2_red", ("current - maximum life",), ("maximum life",)
        ),
        _JewelAppearance(
            "RedGrandSpectrum",
            ("pre 3.0.0", "pre 3.10.0", "current - elemental resistances"),
            ("elemental resistances", "armour per grand spectrum"),
        ),
    ),
    ("poe1", "grand spectrum", "viridian jewel"): (
        _JewelAppearance(
            "GrandSpectrum3_Green",
            ("current - min frenzy charge",),
            ("minimum frenzy charges",),
        ),
        _JewelAppearance(
            "GrandSpectrum2_Green",
            ("current - chance to avoid ailments",),
            ("avoid elemental ailments",),
        ),
        _JewelAppearance(
            "GreenGrandSpectrum",
            ("pre 2.5.0", "pre 3.0.0", "pre 3.10.0", "current - elemental damage"),
            ("elemental damage",),
        ),
    ),
    ("poe1", "grand spectrum", "cobalt jewel"): (
        _JewelAppearance(
            "GrandSpectrum3_Blue",
            ("current - min power charge",),
            ("minimum power charges",),
        ),
        _JewelAppearance(
            "GrandSpectrum2_blue", ("current - minion crit multi",), ("minions have",)
        ),
        _JewelAppearance(
            "BlueGrandSpectrum",
            ("pre 3.0.0", "pre 3.10.0", "current - crit chance"),
            ("critical strike chance", "mana per grand spectrum"),
        ),
    ),
    ("poe1", "lord of steel", "viridian jewel"): (
        _JewelAppearance(
            "CallofSteelFreq",
            ("impale effect (pre 3.13.0)", "impale effect (current)"),
            ("increased impale effect",),
        ),
        _JewelAppearance(
            "CallofSteelArea",
            ("impale chance (pre 3.13.0)", "impale chance (current)"),
            ("chance to impale enemies on hit",),
        ),
        _JewelAppearance(
            "CallofSteelDmg",
            ("impale overwhelm (pre 3.13.0)", "impale overwhelm (current)"),
            ("impale damage dealt to enemies impaled by you overwhelms",),
        ),
    ),
    ("poe2", "grand spectrum", "ruby"): (
        _JewelAppearance("Uniques/GrandSpectrum_Ruby"),
    ),
    ("poe2", "grand spectrum", "emerald"): (
        _JewelAppearance("Uniques/GrandSpectrum_Emerald"),
    ),
    ("poe2", "grand spectrum", "sapphire"): (
        _JewelAppearance("Uniques/GrandSpectrum_Sapphire"),
    ),
}


def _unique_jewel_path(
    game: GameId, title: str, base: str, item: Mapping[str, Any]
) -> str | None:
    appearances = _JEWEL_APPEARANCES.get((game, title, base))
    if not appearances:
        return None
    if len(appearances) == 1:
        return f"{_JEWEL_ART_ROOT}{appearances[0].art}.webp"

    choices = item.get("choices")
    variant = _canonical_name(item.get("variant")) or (
        _canonical_name(choices.get("variant")) if isinstance(choices, Mapping) else ""
    )
    for appearance in appearances:
        if variant in appearance.variants:
            return f"{_JEWEL_ART_ROOT}{appearance.art}.webp"

    # Imported items can include the art-defining modifiers without a PoB variant name.
    explicits = item.get("explicits")
    if isinstance(explicits, list) and explicits:
        matches = {
            appearance.art
            for appearance in appearances
            for modifier in appearance.modifiers
            if any(modifier in _canonical_name(line) for line in explicits)
        }
        if len(matches) == 1:
            return f"{_JEWEL_ART_ROOT}{matches.pop()}.webp"
        return None
    if variant:
        return None
    return f"{_JEWEL_ART_ROOT}{appearances[0].art}.webp"


def _catalogue_icons(payload: bytes, *, unique: bool) -> dict[str, str]:
    if len(payload) > _MAX_CATALOGUE_BYTES:
        raise ItemAssetUnavailable("Item artwork catalogue exceeded its size limit")
    try:
        rows = json.loads(payload)
    except (ValueError, RecursionError) as exc:
        raise ItemAssetUnavailable("Item artwork catalogue is not valid JSON") from exc
    if not isinstance(rows, dict):
        raise ItemAssetUnavailable("Item artwork catalogue has an unexpected format")

    candidates: dict[str, tuple[int, set[str]]] = {}
    for item in rows.values():
        if not isinstance(item, dict):
            continue
        name = _canonical_name(item.get("name"))
        visual = item.get("visual_identity")
        source = visual.get("dds_file") if isinstance(visual, dict) else None
        if (
            not name
            or not isinstance(source, str)
            or not source.lower().endswith(".dds")
        ):
            continue
        path = source[:-4] + ".webp"
        try:
            _validate_path(path)
        except InvalidItemAssetPath:
            continue
        # PoB does not identify alternate artwork in its item descriptions. Prefer the
        # standard art, and omit genuinely ambiguous names rather than choosing arbitrarily.
        rank = (
            int(not item.get("is_alternate_art"))
            if unique
            else int(item.get("release_state") == "released")
        )
        previous_rank, paths = candidates.get(name, (rank, set()))
        if rank > previous_rank:
            candidates[name] = (rank, {path})
        elif rank == previous_rank:
            paths.add(path)
            candidates[name] = (rank, paths)
    icons = {
        name: next(iter(paths))
        for name, (_, paths) in candidates.items()
        if len(paths) == 1
    }
    if not icons:
        raise ItemAssetUnavailable("Item artwork catalogue contains no usable images")
    return icons


@dataclass(frozen=True)
class _IconSource:
    updated_at: float
    icons: dict[str, str]


@dataclass(frozen=True)
class _BundledIconPack:
    """로컬 GGPK에서 추출해 패키징한 정적 WebP 아이콘 번들(ZIP_STORED)."""

    zip_path: Path
    members: frozenset[str]
    bases: dict[str, str]
    uniques: dict[str, str]
    gems: dict[str, str]
    skills: dict[str, str]
    runes: dict[str, str]
    by_item_id: dict[str, str]
    by_gem_id: dict[str, str]
    by_effect_id: dict[str, str]
    by_socketable_id: dict[str, str]


def _load_bundled_pack(
    bundled_dir: Path | None, game: GameId
) -> _BundledIconPack | None:
    """번들 디렉터리에서 최신 {game}_client_icons_*.zip 메타데이터를 검증해 로드한다."""
    if bundled_dir is None or not bundled_dir.is_dir():
        return None
    candidates = sorted(bundled_dir.glob(f"{game}_client_icons_*.zip"))
    if not candidates:
        return None
    zip_path = candidates[-1]
    try:
        with ZipFile(zip_path, "r") as archive:
            names = frozenset(archive.namelist())
            if "manifest.json" not in names:
                raise ValueError("manifest.json missing from icon pack")
            raw = json.loads(archive.read("manifest.json"))
    except (OSError, BadZipFile, ValueError, KeyError) as exc:
        _LOG.warning("Could not load bundled %s icon pack %s: %s", game, zip_path, exc)
        return None

    if (
        not isinstance(raw, dict)
        or raw.get("schemaVersion") != 1
        or raw.get("game") != game
    ):
        _LOG.warning("Unexpected bundled %s icon pack schema in %s", game, zip_path)
        return None

    def _clean_map(section: str) -> dict[str, str]:
        entries = raw.get(section)
        if not isinstance(entries, dict):
            return {}
        cleaned: dict[str, str] = {}
        for key, rel in entries.items():
            norm_key = _canonical_name(key)
            if not norm_key or not isinstance(rel, str) or rel not in names:
                continue
            try:
                _validate_path(rel)
            except InvalidItemAssetPath:
                continue
            cleaned[norm_key] = rel
        if game == "poe2":
            cleaned.update(ascii_aliases(cleaned))
        return cleaned

    def _clean_id_map(section: str) -> dict[str, str]:
        by_id = raw.get("byId")
        entries = by_id.get(section) if isinstance(by_id, dict) else None
        if not isinstance(entries, dict):
            return {}
        cleaned: dict[str, str] = {}
        for key, rel in entries.items():
            norm_key = key.strip() if isinstance(key, str) else ""
            if not norm_key or not isinstance(rel, str) or rel not in names:
                continue
            try:
                _validate_path(rel)
            except InvalidItemAssetPath:
                continue
            cleaned[norm_key] = rel
        return cleaned

    return _BundledIconPack(
        zip_path=zip_path,
        members=names,
        bases=_clean_map("bases"),
        uniques=_clean_map("uniques"),
        gems=_clean_map("gems"),
        skills=_clean_map("skills"),
        runes=_clean_map("runes"),
        by_item_id=_clean_id_map("items"),
        by_gem_id=_clean_id_map("gems"),
        by_effect_id=_clean_id_map("effects"),
        by_socketable_id=_clean_id_map("socketables"),
    )


def _read_catalogue(path: Path) -> dict[str, _IconSource]:
    try:
        with path.open("rb") as stream:
            payload = stream.read(_MAX_CATALOGUE_BYTES + 1)
        if len(payload) > _MAX_CATALOGUE_BYTES:
            raise ValueError("catalogue cache exceeded its size limit")
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError("invalid catalogue cache object")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        _LOG.warning("Could not read the item artwork catalogue cache")
        return {}

    result = {}
    now = time.time()
    for name in _SOURCES:
        row = data.get(name)
        if not isinstance(row, dict):
            continue
        stamp = row.get("updatedAt")
        icons = row.get("icons")
        if (
            not isinstance(stamp, (int, float))
            or isinstance(stamp, bool)
            or not 0 < stamp <= now
            or not isinstance(icons, dict)
            or not icons
            or not all(isinstance(path, str) for path in icons.values())
        ):
            continue
        try:
            for relative_path in icons.values():
                _validate_path(relative_path)
        except InvalidItemAssetPath:
            continue
        result[name] = _IconSource(stamp, icons)
    return result


def _publish(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _webp_header(header: bytes, length: int) -> bool:
    return (
        20 <= length <= _MAX_IMAGE_BYTES
        and len(header) == 20
        and header[:4] == b"RIFF"
        and int.from_bytes(header[4:8], "little") + 8 == length
        and header[8:12] == b"WEBP"
        and header[12:16] in (b"VP8 ", b"VP8L", b"VP8X")
        and 0 < int.from_bytes(header[16:20], "little") <= length - 20
    )


class ItemAssets:
    """Use a per-game catalogue and retrieve WebP files on first request."""

    def __init__(
        self,
        cache_dir: Path = DEFAULT_ITEM_ASSET_CACHE,
        *,
        fetch_bytes: Callable[[str, int], bytes] = _fetch_bytes,
        bundled_dir: Path | None = None,
    ) -> None:
        self.cache_dir = cache_dir
        self._fetch_bytes = fetch_bytes
        # 테스트 더블(fetch_bytes 커스텀)은 별도 지정이 없으면 저장소 실번들과 격리한다.
        self._bundled_dir = (
            bundled_dir
            if bundled_dir is not None
            else (
                DEFAULT_BUNDLED_ITEM_ASSETS_DIR if fetch_bytes is _fetch_bytes else None
            )
        )
        self._catalogue_locks = {game: Lock() for game in ("poe1", "poe2")}
        self._catalogues: dict[GameId, dict[str, _IconSource]] = {}
        self._bundled_packs: dict[GameId, _BundledIconPack | None] = {}
        self._bundled_loaded: set[GameId] = set()
        self._next_check: dict[GameId, float] = {}
        self._image_locks = tuple(Lock() for _ in range(32))

    def _bundled(self, game: GameId) -> _BundledIconPack | None:
        if game not in self._bundled_loaded:
            with self._catalogue_locks[game]:
                if game not in self._bundled_loaded:
                    self._bundled_packs[game] = _load_bundled_pack(
                        self._bundled_dir, game
                    )
                    self._bundled_loaded.add(game)
        return self._bundled_packs.get(game)

    def catalogue_counts(self, game: GameId) -> dict[str, int]:
        """원격 RePoE 카탈로그 소스별(bases/uniques) 로드 건수를 반환한다(콜드 체크 가용성 판정용)."""
        return {
            name: len(source.icons) for name, source in self._catalogue(game).items()
        }

    def _catalogue(self, game: GameId) -> dict[str, _IconSource]:
        with self._catalogue_locks[game]:
            if time.monotonic() < self._next_check.get(game, 0):
                return self._catalogues[game]

            path = self.cache_dir / f"{game}_icons.json"
            known = self._catalogues.get(game)
            sources = known.copy() if known is not None else _read_catalogue(path)
            now = time.time()
            ages = []
            updated = False
            prefix = "poe2/" if game == "poe2" else ""
            for name, file in _SOURCES.items():
                former = sources.get(name)
                if former is not None and 0 <= now - former.updated_at < _FRESH_SECONDS:
                    ages.append(_FRESH_SECONDS - (now - former.updated_at))
                    continue
                try:
                    payload = self._fetch_bytes(
                        f"{_REPOE}{prefix}{file}", _MAX_CATALOGUE_BYTES
                    )
                    icons = _catalogue_icons(payload, unique=name == "uniques")
                except (ItemAssetUnavailable, OSError) as exc:
                    _LOG.warning(
                        "Could not refresh %s item artwork %s: %s", game, name, exc
                    )
                    ages.append(_RETRY_SECONDS)
                    continue
                sources[name] = _IconSource(time.time(), icons)
                ages.append(_FRESH_SECONDS)
                updated = True

            if updated:
                data = {
                    name: {"updatedAt": source.updated_at, "icons": source.icons}
                    for name, source in sources.items()
                }
                try:
                    _publish(
                        path, json.dumps(data, separators=(",", ":")).encode("utf-8")
                    )
                except OSError:
                    _LOG.warning(
                        "Could not write the %s item artwork catalogue cache", game
                    )
            if game == "poe2" and (bases := sources.get("bases")) is not None:
                bases.icons.update(ascii_aliases(bases.icons))
            self._catalogues[game] = sources
            self._next_check[game] = time.monotonic() + min(ages)
            return sources

    def icon_url(self, game: GameId, item: Mapping[str, Any]) -> str | None:
        """Resolve equipped items, unique choices and crafting base rows."""
        bundled = self._bundled(game)
        rarity = _canonical_name(item.get("rarity"))
        title = _canonical_name(item.get("title"))
        name = _canonical_name(item.get("name"))
        craft_base = _canonical_name(item.get("craftBase"))
        base = _canonical_name(item.get("baseName"))
        choices = item.get("choices")
        variant = _canonical_name(item.get("variant")) or (
            _canonical_name(choices.get("variant"))
            if isinstance(choices, Mapping)
            else ""
        )
        is_unique = rarity in {"unique", "relic"} or (
            not rarity and bool(title) and bool(base)
        )

        # 변형별 고유 아트워크(예: Guiding Palm Fire/Cold/Lightning)는 byId 및 기본 이름보다 먼저 조회한다.
        if bundled is not None and is_unique and variant:
            u_name = title or name
            if u_name:
                variant_keys = [f"{u_name} ({variant})"]
                short_var = _BASE_VARIANT_SUFFIX.sub("", variant).strip()
                if short_var and short_var != variant:
                    variant_keys.append(f"{u_name} ({short_var})")
                for vk in variant_keys:
                    if hit := bundled.uniques.get(vk):
                        return f"/api/item-assets/{game}/image/{_validate_path(hit)}"

        # DB 행 ID가 번들의 byId.items에 있으면 동명 변형(Ascetic Garb·Shrine Sceptre 등)을 정확히 보존한다.
        raw_db_id = item.get("dbId")
        if (
            bundled is not None
            and isinstance(raw_db_id, str)
            and raw_db_id.strip() in bundled.by_item_id
        ):
            path = bundled.by_item_id[raw_db_id.strip()]
            return f"/api/item-assets/{game}/image/{_validate_path(path)}"

        catalogue = self._catalogue(game)
        path = None
        uniques = catalogue.get("uniques")
        if is_unique:
            path = _unique_jewel_path(game, title or name, base, item)
            if path is None and uniques is not None:
                path = uniques.icons.get(title) or uniques.icons.get(name)
            if path is None and bundled is not None:
                path = bundled.uniques.get(title) or bundled.uniques.get(name)

        # 정확한 변형 베이스(craftBase · 원형 name/baseName)를 먼저 찾고, 없을 때만 괄호 제거 폴백을 시도한다.
        exact_base_candidates: list[str] = []
        stripped_base_candidates: list[str] = []
        for raw_key in (craft_base, base, name):
            if not raw_key:
                continue
            if raw_key not in exact_base_candidates:
                exact_base_candidates.append(raw_key)
            stripped = _BASE_VARIANT_SUFFIX.sub("", raw_key).strip()
            if (
                stripped
                and stripped not in exact_base_candidates
                and stripped not in stripped_base_candidates
            ):
                stripped_base_candidates.append(stripped)

        bases = catalogue.get("bases")
        if path is None and bases is not None:
            for cand in exact_base_candidates:
                if hit := bases.icons.get(cand):
                    path = hit
                    break
        if path is None and bundled is not None:
            for cand in exact_base_candidates:
                if hit := bundled.bases.get(cand):
                    path = hit
                    break
        if path is None and bases is not None:
            for cand in stripped_base_candidates:
                if hit := bases.icons.get(cand):
                    path = hit
                    break
        if path is None and bundled is not None:
            for cand in stripped_base_candidates:
                if hit := bundled.bases.get(cand):
                    path = hit
                    break
        return f"/api/item-assets/{game}/image/{_validate_path(path)}" if path else None

    def rune_icon_url(
        self, game: GameId, name: str | None, *, db_id: str | None = None
    ) -> str | None:
        """Look up a native PoE2 socketable in the published base-item artwork."""
        key = _canonical_name(name)
        if game != "poe2" or (not key and not db_id) or key == "none":
            return None
        bundled = self._bundled(game)
        if (
            bundled is not None
            and isinstance(db_id, str)
            and db_id.strip() in bundled.by_socketable_id
        ):
            by_id_path = bundled.by_socketable_id[db_id.strip()]
            return f"/api/item-assets/{game}/image/{_validate_path(by_id_path)}"
        bases = self._catalogue(game).get("bases")
        path = bases.icons.get(key) if bases is not None else None
        if path is not None and path.startswith("Art/2DItems/Currency/"):
            return f"/api/item-assets/{game}/image/{_validate_path(path)}"
        if bundled is not None:
            if b_rune := bundled.runes.get(key):
                return f"/api/item-assets/{game}/image/{_validate_path(b_rune)}"
            b_path = bundled.bases.get(key)
            if b_path is not None and b_path.startswith("Art/2DItems/Currency/"):
                return f"/api/item-assets/{game}/image/{_validate_path(b_path)}"
        return None

    def gem_icon_url(self, game: GameId, gem: Mapping[str, Any]) -> str | None:
        """Find published gem artwork, allowing native naming differences between catalogues."""
        name = _canonical_name(gem.get("name"))
        if not name:
            return None

        bundled = self._bundled(game)
        # DB 젬 행 ID가 번들의 byId.gems에 있으면 동명 변형(Mace Strike·Spear Stab 등)을 정확히 보존한다.
        raw_db_id = gem.get("dbId")
        if (
            bundled is not None
            and isinstance(raw_db_id, str)
            and raw_db_id.strip() in bundled.by_gem_id
        ):
            by_id_path = bundled.by_gem_id[raw_db_id.strip()]
            return f"/api/item-assets/{game}/image/{_validate_path(by_id_path)}"

        # 아이템·패시브 부여 스킬은 RePoE 물리 젬 대신 번들된 클라이언트 스킬 아이콘만 조회한다.
        if gem.get("isGem") is False or gem.get("fromItem") or gem.get("fromTree"):
            if bundled is not None:
                # 기본 공격과 부여 스킬은 이름이 같아도 무기별 효과가 다르다.
                effect_id = gem.get("effectId")
                if isinstance(effect_id, str) and (
                    skill_path := bundled.by_effect_id.get(effect_id)
                ):
                    return f"/api/item-assets/{game}/image/{_validate_path(skill_path)}"
                if skill_path := bundled.skills.get(name):
                    return f"/api/item-assets/{game}/image/{_validate_path(skill_path)}"
            return None

        candidates = [name]
        is_support = gem.get("support")
        if is_support is not False:
            candidates.append(_toggle_support_suffix(name))
        if game == "poe1" and is_support is not True:
            # A base can itself contain "of", such as Rain of Arrows.
            base, separator, _ = name.rpartition(" of ")
            if separator:
                candidates.append(base)
            for variant in (name, base):
                if variant.startswith("vaal "):
                    candidates.append(variant.removeprefix("vaal "))

        unqualified = name.removesuffix(" support")
        untiered = _GEM_TIER_SUFFIX.sub("", unqualified)
        if untiered != unqualified:
            candidates.append(untiered)
            if is_support is not False:
                candidates.append(_toggle_support_suffix(untiered))

        bases = self._catalogue(game).get("bases")
        blank_fallback: str | None = None
        if bases is not None:
            for candidate in candidates:
                path = bases.icons.get(candidate)
                if path is not None and path.casefold().startswith(_GEM_ART_ROOT):
                    if _is_blank_gem_placeholder(path):
                        blank_fallback = blank_fallback or path
                        continue
                    return f"/api/item-assets/{game}/image/{_validate_path(path)}"

        if bundled is not None:
            for candidate in candidates:
                if b_gem := bundled.gems.get(candidate):
                    return f"/api/item-assets/{game}/image/{_validate_path(b_gem)}"
            for candidate in candidates:
                if b_skill := bundled.skills.get(candidate):
                    return f"/api/item-assets/{game}/image/{_validate_path(b_skill)}"

        if blank_fallback is not None:
            return f"/api/item-assets/{game}/image/{_validate_path(blank_fallback)}"
        return None

    def get_image(self, game: GameId, rel_path: str) -> Path:
        """Read a validated WebP from disk, bundled GGPK pack, or the fixed game asset origin."""
        encoded = _validate_path(rel_path)
        if game not in self._catalogue_locks:
            raise InvalidItemAssetPath("Unknown game for item artwork")
        # The case-sensitive source path never becomes a Windows filesystem path.
        digest = sha256(rel_path.encode("ascii")).hexdigest()
        path = self.cache_dir / game / "cache" / digest[:2] / f"{digest}.webp"
        with self._image_locks[int(digest[:2], 16) % len(self._image_locks)]:
            try:
                with path.open("rb") as file:
                    if _webp_header(file.read(20), os.fstat(file.fileno()).st_size):
                        return path
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise ItemAssetUnavailable(
                    "Could not read the item artwork cache"
                ) from exc

            bundled = self._bundled(game)
            if bundled is not None and rel_path in bundled.members:
                try:
                    with ZipFile(bundled.zip_path, "r") as archive:
                        data = archive.read(rel_path)
                except (OSError, BadZipFile, KeyError) as exc:
                    raise ItemAssetUnavailable(
                        "Could not read artwork from the bundled client icon pack"
                    ) from exc
                if not _webp_header(data[:20], len(data)):
                    raise ItemAssetUnavailable(
                        "Bundled client artwork is not a valid WebP"
                    )
                try:
                    _publish(path, data)
                except OSError as exc:
                    raise ItemAssetUnavailable(
                        "Could not write the item artwork cache"
                    ) from exc
                return path

            if not _is_repoe_path(rel_path):
                raise ItemAssetNotFound("Skill artwork was not found in bundled pack")

            prefix = "poe2/" if game == "poe2" else ""
            data = self._fetch_bytes(f"{_REPOE}{prefix}{encoded}", _MAX_IMAGE_BYTES)
            if not _webp_header(data[:20], len(data)):
                raise ItemAssetUnavailable(
                    "Item artwork source did not return a valid WebP"
                )
            try:
                _publish(path, data)
            except OSError as exc:
                raise ItemAssetUnavailable(
                    "Could not write the item artwork cache"
                ) from exc
            return path
