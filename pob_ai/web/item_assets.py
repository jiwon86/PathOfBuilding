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

from pob_ai.games import GameId

DEFAULT_ITEM_ASSET_CACHE = Path(__file__).resolve().parents[1] / "out" / "item_assets"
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


def _validate_path(path: str) -> str:
    parts = path.split("/")
    if (
        len(path) > 240
        or parts[:2] != ["Art", "2DItems"]
        or len(parts) < 4
        or not parts[-1].endswith(".webp")
        or any(
            _PATH_PART.fullmatch(part) is None
            or part.startswith((".", " "))
            or part.endswith((".", " "))
            for part in parts[2:]
        )
    ):
        raise InvalidItemAssetPath("Expected a WebP path inside Art/2DItems")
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
    ) -> None:
        self.cache_dir = cache_dir
        self._fetch_bytes = fetch_bytes
        self._catalogue_locks = {game: Lock() for game in ("poe1", "poe2")}
        self._catalogues: dict[GameId, dict[str, _IconSource]] = {}
        self._next_check: dict[GameId, float] = {}
        self._image_locks = tuple(Lock() for _ in range(32))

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
            self._catalogues[game] = sources
            self._next_check[game] = time.monotonic() + min(ages)
            return sources

    def icon_url(self, game: GameId, item: Mapping[str, Any]) -> str | None:
        """Resolve equipped items, unique choices and crafting base rows."""
        catalogue = self._catalogue(game)
        rarity = _canonical_name(item.get("rarity"))
        title = _canonical_name(item.get("title"))
        name = _canonical_name(item.get("name"))
        base = _canonical_name(item.get("baseName"))
        path = None
        uniques = catalogue.get("uniques")
        if rarity in {"unique", "relic"} or not rarity and title and base:
            path = _unique_jewel_path(game, title or name, base, item)
            if path is None and uniques is not None:
                path = uniques.icons.get(title) or uniques.icons.get(name)
        bases = catalogue.get("bases")
        if path is None and bases is not None:
            path = bases.icons.get(base or name)
        return f"/api/item-assets/{game}/image/{_validate_path(path)}" if path else None

    def rune_icon_url(self, game: GameId, name: str | None) -> str | None:
        """Look up a native PoE2 socketable in the published base-item artwork."""
        key = _canonical_name(name)
        if game != "poe2" or not key or key == "none":
            return None
        bases = self._catalogue(game).get("bases")
        if bases is None:
            return None
        path = bases.icons.get(key)
        if path is None and key == "legacy of mjolner":
            # PoB spells the rune without the umlaut used by the artwork catalogue.
            path = bases.icons.get("legacy of mjölner")
        if path is None or not path.startswith("Art/2DItems/Currency/"):
            return None
        return f"/api/item-assets/{game}/image/{_validate_path(path)}"

    def gem_icon_url(self, game: GameId, gem: Mapping[str, Any]) -> str | None:
        """Find published gem artwork, allowing native naming differences between catalogues."""
        name = _canonical_name(gem.get("name"))
        if (
            not name
            or gem.get("isGem") is False
            or gem.get("fromItem")
            or gem.get("fromTree")
        ):
            return None
        bases = self._catalogue(game).get("bases")
        if bases is None:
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

        for candidate in candidates:
            path = bases.icons.get(candidate)
            if path is not None and path.casefold().startswith(_GEM_ART_ROOT):
                return f"/api/item-assets/{game}/image/{_validate_path(path)}"
        return None

    def get_image(self, game: GameId, rel_path: str) -> Path:
        """Read a validated WebP from disk, or fetch it from the fixed game asset origin."""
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
