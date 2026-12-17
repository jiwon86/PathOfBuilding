"""오프라인/Docker 빌드 시 PoB 원본 데이터에서 워커 점유 0 정적 도감 번들을 생성한다.

사용 예:
    python -m pob_ai.web.build_db_bundle --out pob_ai/out/db
    python -m pob_ai.web.build_db_bundle --out pob_ai/web/data/db --overlay-dir ./datamined
    # 새 PoB 버전: 번들을 만들면서 그 내용을 버전 스냅샷으로 보관소에 추가한다.
    python -m pob_ai.web.build_db_bundle --out pob_ai/out/db --capture-history
    # 엔진 없이 기존 번들의 섹션으로 이력·파생 필드만 다시 붙인다.
    python -m pob_ai.web.build_db_bundle --from-bundle pob_ai/out/db --out pob_ai/out/db
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
import copy
from dataclasses import dataclass
import gzip
from hashlib import sha256
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time
from typing import Any
import unicodedata
import xml.etree.ElementTree as ET

from pob_ai.engine import Engine, default_poe2_repo_root, default_repo_root
from pob_ai.games import GameId

from .db_diff import CATEGORIES, build_patch_payload, entry_labels, is_absolute_field
from .db_history import (
    DEFAULT_HISTORY_DIR,
    build_snapshot_history,
    capture_snapshot,
    load_archive,
    pob_variant_history,
    project_snapshot,
    read_snapshot,
    snapshot_digest,
)
from .db_item_mod_pools import attach_mod_pools, pob_mod_pools
from .db_store import (
    LOCAL_DB_BUNDLE_DIR,
    SCHEMA_VERSION,
    TREE_LAYOUT_SCHEMA_VERSION,
    VALID_DB_ID,
    build_snapshot_comparisons,
    read_verified_gzip,
)
from .i18n_bundle import (
    DEFAULT_BUNDLE_DIR as DEFAULT_I18N_BUNDLE_DIR,
    I18nBundle,
    I18nBundleError,
)
from .item_assets import ItemAssets
from .item_flavour import lookup_unique_flavour
from .sessions import _tree_data_stamp, has_poe2_checkout

_LOG = logging.getLogger(__name__)
_NON_SLUG = re.compile(r"[^a-z0-9]+")
_APOSTROPHES = re.compile(r"['’`]")

_WEAPON_TYPES: frozenset[str] = frozenset(
    {
        "Bow",
        "Claw",
        "Crossbow",
        "Dagger",
        "Fishing Rod",
        "Flail",
        "One Hand Axe",
        "One Hand Mace",
        "One Hand Sword",
        "One Handed Axe",
        "One Handed Mace",
        "One Handed Sword",
        "Quarterstaff",
        "Sceptre",
        "Spear",
        "Staff",
        "Talisman",
        "Thrusting One Handed Sword",
        "Trap Tool",
        "Two Hand Axe",
        "Two Hand Mace",
        "Two Hand Sword",
        "Two Handed Axe",
        "Two Handed Mace",
        "Two Handed Sword",
        "Wand",
        "Warstaff",
    }
)
_OFFHAND_TYPES: frozenset[str] = frozenset({"Shield", "Quiver", "Focus", "Buckler"})
_ITEM_TYPE_ALIASES = {"TrapTool": "Trap Tool", "Trap": "Trap Tool"}


def slugify(text: str, *, max_len: int = 96) -> str:
    """영문 게임 이름을 결정적·URL 안전한 ASCII 슬러그로 변환한다."""
    stripped = _APOSTROPHES.sub("", str(text or ""))
    normalized = (
        unicodedata.normalize("NFKD", stripped)
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    slug = _NON_SLUG.sub("-", normalized.lower()).strip("-")
    if not slug:
        slug = "entry"
    if len(slug) > max_len:
        digest = sha256(str(text).encode("utf-8")).hexdigest()[:8]
        slug = f"{slug[: max_len - 9].rstrip('-')}-{digest}"
    return slug


def _finalize_id(raw_id: str, used: set[str]) -> str:
    candidate = raw_id
    if len(candidate) > 120:
        digest = sha256(raw_id.encode("utf-8")).hexdigest()[:10]
        candidate = f"{candidate[:109].rstrip('-')}-{digest}"
    if VALID_DB_ID.fullmatch(candidate) is None:
        candidate = f"id-{sha256(raw_id.encode('utf-8')).hexdigest()[:16]}"
    if candidate not in used:
        used.add(candidate)
        return candidate
    suffix = 2
    while True:
        tail = f"--{suffix}"
        trimmed = candidate[: 120 - len(tail)].rstrip("-") + tail
        if trimmed not in used:
            used.add(trimmed)
            return trimmed
        suffix += 1


def _normalize_item_type_name(name: str | None) -> str:
    """PoB 0.25에서 TrapTool이 Trap으로 바뀌어도 DB 필터 키를 유지한다."""
    clean = str(name or "").strip()
    return _ITEM_TYPE_ALIASES.get(clean, clean)


def classify_slot_group(item_type: str | None) -> str:
    """PoB item.type을 DB 필터용 표준 슬롯 그룹으로 정규화한다."""
    t = _normalize_item_type_name(item_type)
    if t in _WEAPON_TYPES:
        return "weapon"
    if t in _OFFHAND_TYPES:
        return "offhand"
    mapping = {
        "Helmet": "helmet",
        "Body Armour": "body",
        "Gloves": "gloves",
        "Boots": "boots",
        "Amulet": "amulet",
        "Ring": "ring",
        "Belt": "belt",
        "Flask": "flask",
        "Tincture": "flask",
        "Charm": "charm",
        "Jewel": "jewel",
    }
    return mapping.get(t, "other")


def _clean_json(value: Any) -> Any:
    """NaN/Infinity 등 비표준 JSON 부동소수점을 안전하게 정제한다."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _clean_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean_json(v) for v in value]
    return value


def _json_bytes(value: Any) -> bytes:
    return json.dumps(
        _clean_json(value), ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _installed_pob_version(game: GameId) -> str | None:
    root = default_poe2_repo_root() if game == "poe2" else default_repo_root()
    try:
        manifest = ET.parse(root / "manifest.xml").getroot()
    except (OSError, ET.ParseError, LookupError):
        return None
    version = manifest.find("Version")
    if manifest.tag != "PoBVersion" or version is None:
        return None
    return version.get("number", "").strip() or None


def _read_ko_dictionary(game: GameId, i18n_dir: Path | None) -> dict[str, Any]:
    """번들된 공식 한국어 사전. 사전이 없거나 읽지 못하면 경고하고 빈 사전(한국어 이름 없음)."""
    directory = i18n_dir if i18n_dir is not None else DEFAULT_I18N_BUNDLE_DIR
    if not (directory / "manifest.json").is_file():
        return {}
    try:
        bundle = I18nBundle(directory)
        payload = json.loads(bundle.body(game, "ko"))
    except (I18nBundleError, ValueError, KeyError, OSError) as exc:
        _LOG.warning("Could not load %s i18n bundle for DB Korean names: %s", game, exc)
        return {}
    return payload if isinstance(payload, dict) else {}


def _ko_name_map(payload: Mapping[str, Any], key: str) -> dict[str, str]:
    """사전의 영문 → 한국어 이름 맵을 소문자 영문 키로 만든다."""
    raw = payload.get(key)
    if not isinstance(raw, dict):
        return {}
    return {
        en.strip().lower(): ko.strip()
        for en, ko in raw.items()
        if isinstance(en, str) and isinstance(ko, str) and ko.strip()
    }


def _load_ko_lookups(
    game: GameId, i18n_dir: Path | None
) -> tuple[dict[str, str], dict[str, str]]:
    """번들된 공식 한국어 사전에서 아이템·젬 소문자 조회 맵을 구성한다."""
    payload = _read_ko_dictionary(game, i18n_dir)
    return _ko_name_map(payload, "items"), _ko_name_map(payload, "gems")


def _lookup_item_ko(items_ko: Mapping[str, str], name: str | None) -> str | None:
    if not name:
        return None
    return items_ko.get(name.strip().lower())


def _lookup_gem_ko(
    gems_ko: Mapping[str, str], items_ko: Mapping[str, str], name: str, is_support: bool
) -> str | None:
    key = name.strip().lower()
    if label := gems_ko.get(key):
        return label
    if is_support:
        alt = (
            key.removesuffix(" support")
            if key.endswith(" support")
            else f"{key} support"
        )
        if label := gems_ko.get(alt) or items_ko.get(alt):
            return label
    return items_ko.get(key)


def _enrich_item_summary(
    game: GameId,
    item: dict[str, Any],
    artwork: ItemAssets | None,
    *,
    db_id: str | None = None,
    variant_label: str | None = None,
) -> None:
    if artwork is not None:
        lookup = dict(item)
        if db_id:
            lookup["dbId"] = db_id
        if variant_label and not lookup.get("variant"):
            lookup["variant"] = variant_label
        item["iconUrl"] = artwork.icon_url(game, lookup)
        if game == "poe2" and isinstance(item.get("runes"), list):
            item["runeIcons"] = [artwork.rune_icon_url(game, r) for r in item["runes"]]
    else:
        item.setdefault("iconUrl", None)
    if not item.get("flavourText"):
        flavour = lookup_unique_flavour(game, item)
        if flavour is not None:
            flavour_en, flavour_ko = flavour
            item["flavourText"] = flavour_en
            if flavour_ko:
                item["flavourTextKo"] = flavour_ko


def _load_overlay(
    overlay_dir: Path | None, game: GameId, category: str
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """향후 GGPK 데이터마이닝 오버레이 JSON(id -> object)을 읽어 병합 메타데이터를 반환한다."""
    if overlay_dir is None:
        return {}, None
    path = overlay_dir / game / f"{category}.json"
    if not path.is_file():
        return {}, None
    raw = path.read_bytes()
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"오버레이 파일은 JSON 객체여야 합니다: {path}")
    return data, {
        "category": category,
        "file": path.name,
        "entries": len(data),
        "sha256": sha256(raw).hexdigest(),
    }


def _write_gzip_artifact(path: Path, data: Any) -> dict[str, Any]:
    raw = _json_bytes(data)
    compressed = gzip.compress(raw, compresslevel=6, mtime=0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(compressed)
    return {
        "file": path.name,
        "bytes": len(raw),
        "gzipBytes": len(compressed),
        "sha256": sha256(raw).hexdigest(),
    }


def _build_items_section(
    game: GameId,
    exported: Mapping[str, Any],
    *,
    items_ko: Mapping[str, str],
    artwork: ItemAssets | None,
    overlay: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    uniques: list[dict[str, Any]] = list(exported.get("uniques") or [])
    bases: list[dict[str, Any]] = list(exported.get("bases") or [])

    # 동명 유니크(Grand Spectrum, Combat Focus 등)는 베이스 슬러그를 붙여 결정적으로 구분한다.
    unique_title_counts = Counter(
        slugify(str(row.get("title") or row.get("name") or "")) for row in uniques
    )
    base_name_counts = Counter(
        slugify(str(row.get("baseName") or row.get("name") or "")) for row in bases
    )

    used_ids: set[str] = set()
    index_rows: list[dict[str, Any]] = []
    details: dict[str, dict[str, Any]] = {}

    for row in uniques:
        title = str(row.get("title") or row.get("name") or "").strip()
        base_name = str(row.get("baseName") or "").strip()
        title_slug = slugify(title)
        if unique_title_counts[title_slug] > 1 and base_name:
            raw_id = f"{title_slug}--{slugify(base_name)}"
        else:
            raw_id = title_slug
        item_id = _finalize_id(raw_id, used_ids)

        summary = dict(row["item"])
        _enrich_item_summary(game, summary, artwork, db_id=item_id)

        variants_out: list[dict[str, Any]] | None = None
        if isinstance(row.get("variants"), list) and len(row["variants"]) > 1:
            variants_out = []
            for v in row["variants"]:
                v_summary = dict(v["item"])
                _enrich_item_summary(
                    game,
                    v_summary,
                    artwork,
                    db_id=item_id,
                    variant_label=str(v.get("label") or "") or None,
                )
                variants_out.append(
                    {
                        "index": int(v["index"]),
                        "label": str(v["label"]),
                        "item": v_summary,
                    }
                )

        item_type = str(row.get("itemType") or summary.get("type") or "")
        slot_group = classify_slot_group(item_type)
        name_ko = _lookup_item_ko(items_ko, title)
        base_ko = _lookup_item_ko(items_ko, base_name)
        variant_count = int(row.get("variantCount") or 1)

        index_row: dict[str, Any] = {
            "id": item_id,
            "kind": "unique",
            "name": title,
            "nameKo": name_ko,
            "baseName": base_name,
            "baseNameKo": base_ko,
            "itemType": item_type,
            "slotGroup": slot_group,
            "reqLevel": int(row.get("reqLevel") or 0),
            "iconUrl": summary.get("iconUrl"),
        }
        if row.get("league"):
            index_row["league"] = str(row["league"])
        if variant_count > 1:
            index_row["variantCount"] = variant_count
        if row.get("changesPassiveTree"):
            index_row["changesPassiveTree"] = True
        index_rows.append(index_row)

        detail: dict[str, Any] = {
            "id": item_id,
            "kind": "unique",
            "item": summary,
            "itemType": item_type,
            "slotGroup": slot_group,
            "datamined": overlay.get(item_id),
        }
        if row.get("league"):
            detail["league"] = str(row["league"])
        if variants_out:
            detail["variants"] = variants_out
        if pools := pob_mod_pools(detail, row):
            detail["modPools"] = pools
        details[item_id] = detail

    for row in bases:
        base_name = str(row.get("baseName") or row.get("name") or "").strip()
        listed_name = str(row.get("listedName") or base_name).strip()
        base_slug = slugify(base_name)
        if base_name_counts[base_slug] > 1 and listed_name != base_name:
            raw_id = f"base--{slugify(listed_name)}"
        else:
            raw_id = f"base--{base_slug}"
        item_id = _finalize_id(raw_id, used_ids)

        summary = dict(row["item"])
        _enrich_item_summary(game, summary, artwork, db_id=item_id)
        item_type = str(row.get("itemType") or summary.get("type") or "")
        slot_group = classify_slot_group(item_type)
        base_ko = _lookup_item_ko(items_ko, base_name)

        display_name = listed_name if base_name_counts[base_slug] > 1 else base_name
        index_rows.append(
            {
                "id": item_id,
                "kind": "base",
                "name": display_name,
                "nameKo": base_ko,
                "baseName": base_name,
                "baseNameKo": base_ko,
                "itemType": item_type,
                "slotGroup": slot_group,
                "reqLevel": int(row.get("reqLevel") or 0),
                "iconUrl": summary.get("iconUrl"),
            }
        )
        details[item_id] = {
            "id": item_id,
            "kind": "base",
            "item": summary,
            "itemType": item_type,
            "slotGroup": slot_group,
            "datamined": overlay.get(item_id),
        }

    return index_rows, details


def _build_gems_section(
    game: GameId,
    exported: Mapping[str, Any],
    *,
    gems_ko: Mapping[str, str],
    items_ko: Mapping[str, str],
    artwork: ItemAssets | None,
    overlay: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    rows: list[dict[str, Any]] = list(exported.get("gems") or [])
    name_counts = Counter(slugify(str(r.get("name") or "")) for r in rows)

    used_ids: set[str] = set()
    index_rows: list[dict[str, Any]] = []
    details: dict[str, dict[str, Any]] = {}

    for row in rows:
        name = str(row.get("name") or "").strip()
        is_support = bool(row.get("support"))
        base_slug = slugify(name)
        if name_counts[base_slug] > 1:
            raw_id = f"{base_slug}--{'support' if is_support else 'active'}"
        else:
            raw_id = base_slug
        gem_id = _finalize_id(raw_id, used_ids)

        icon_url = (
            artwork.gem_icon_url(game, {**row, "dbId": gem_id})
            if artwork is not None
            else None
        )
        name_ko = row.get("nameKo") or _lookup_gem_ko(
            gems_ko, items_ko, name, is_support
        )
        skill_fields = {
            key: row[key]
            for key in ("fromItem", "fromTree", "effectId", "iconEffectId", "nameJa")
            if row.get(key)
        }

        index_row: dict[str, Any] = {
            "id": gem_id,
            "name": name,
            "nameKo": name_ko,
            "support": is_support,
            "color": str(row.get("color") or "white"),
            "tags": list(row.get("tags") or []),
            "reqLevel": int(row.get("reqLevel") or 1),
            "iconUrl": icon_url,
            **skill_fields,
        }
        if row.get("tagString"):
            index_row["tagString"] = str(row["tagString"])
        if row.get("tier") is not None:
            index_row["tier"] = int(row["tier"])
        if row.get("maxLevel") is not None:
            index_row["maxLevel"] = int(row["maxLevel"])
        if row.get("isLineage"):
            index_row["isLineage"] = True
        if row.get("exceptional"):
            index_row["exceptional"] = True
        if row.get("vaal"):
            index_row["vaal"] = True
        if row.get("gemFamily"):
            index_row["gemFamily"] = list(row["gemFamily"])
        index_rows.append(index_row)

        detail: dict[str, Any] = {
            "id": gem_id,
            "name": name,
            "support": is_support,
            "iconUrl": icon_url,
            "defaultLevel": int(row["defaultLevel"]),
            "defaultQuality": int(row.get("defaultQuality") or 0),
            "availableLevels": [int(lvl) for lvl in (row.get("availableLevels") or [])],
            "availableQualities": [
                int(q) for q in (row.get("availableQualities") or [0])
            ],
            "tooltip": row["tooltip"],
            "levelTable": list(row.get("levelTable") or []),
            "levelTooltips": dict(row.get("levelTooltips") or {}),
            "datamined": overlay.get(gem_id),
            **skill_fields,
        }
        if row.get("skillOnly"):
            detail["skillOnly"] = True
            detail["nameKo"] = name_ko
        if isinstance(row.get("qualityTooltips"), dict):
            detail["qualityTooltips"] = row["qualityTooltips"]
        details[gem_id] = detail

    return index_rows, details


def _build_socketables_section(
    game: GameId,
    exported: Mapping[str, Any],
    *,
    items_ko: Mapping[str, str],
    artwork: ItemAssets | None,
    overlay: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    rows: list[dict[str, Any]] = list(exported.get("socketables") or [])
    poe1_unique_counts = Counter(
        slugify(str(r.get("name") or ""))
        for r in rows
        if r.get("kind") == "jewel" and r.get("subKind") == "unique"
    )

    used_ids: set[str] = set()
    index_rows: list[dict[str, Any]] = []
    details: dict[str, dict[str, Any]] = {}

    for row in rows:
        kind = str(row.get("kind") or "rune")
        name = str(row.get("name") or "").strip()
        base_name = str(row.get("baseName") or "").strip() or None
        sub_kind = row.get("subKind")

        if game == "poe2":
            raw_id = f"rune--{slugify(name)}"
        elif sub_kind == "base":
            raw_id = f"jewel--base--{slugify(base_name or name)}"
        else:
            name_slug = slugify(name)
            if poe1_unique_counts[name_slug] > 1 and base_name:
                raw_id = f"jewel--{name_slug}--{slugify(base_name)}"
            else:
                raw_id = f"jewel--{name_slug}"
        sock_id = _finalize_id(raw_id, used_ids)

        name_ko = _lookup_item_ko(items_ko, name)
        base_ko = _lookup_item_ko(items_ko, base_name) if base_name else None

        icon_url: str | None = None
        item_summary: dict[str, Any] | None = None
        rune_by_slot: dict[str, Any] | None = None
        slot_order: list[str] | None = None

        if isinstance(row.get("runeBySlot"), dict):
            icon_url = (
                artwork.rune_icon_url(game, name, db_id=sock_id)
                if artwork is not None
                else None
            )
            slot_order = list(row.get("slotOrder") or row.get("slots") or [])
            rune_by_slot = {}
            for slot_key, entry in row["runeBySlot"].items():
                slot_entry = dict(entry)
                slot_entry["iconUrl"] = icon_url
                rune_by_slot[slot_key] = slot_entry
        elif isinstance(row.get("item"), dict):
            item_summary = dict(row["item"])
            _enrich_item_summary(game, item_summary, artwork, db_id=sock_id)
            icon_url = item_summary.get("iconUrl")

        index_row: dict[str, Any] = {
            "id": sock_id,
            "kind": kind,
            "name": name,
            "nameKo": name_ko,
            "reqLevel": int(row.get("reqLevel") or 0),
            "slots": list(row.get("slots") or []),
            "iconUrl": icon_url,
        }
        if base_name:
            index_row["baseName"] = base_name
            index_row["baseNameKo"] = base_ko
        if row.get("summaryLine"):
            index_row["summaryLine"] = str(row["summaryLine"])
        index_rows.append(index_row)

        detail: dict[str, Any] = {
            "id": sock_id,
            "kind": kind,
            "name": name,
            "iconUrl": icon_url,
            "item": item_summary,
            "datamined": overlay.get(sock_id),
        }
        if rune_by_slot is not None:
            detail["runeBySlot"] = rune_by_slot
            detail["slotOrder"] = slot_order or list(rune_by_slot.keys())
        details[sock_id] = detail

    return index_rows, details


_DETAIL_CATEGORIES: tuple[str, ...] = ("items", "gems", "socketables")
# 다시 빌드할 때마다 새로 계산하는 파생 필드. 기존 번들에서 섹션을 읽을 때 지운다.
_DERIVED_ROW_KEYS: dict[str, tuple[str, ...]] = {
    "items": (
        "summaryLines",
        "defenceType",
        "latestChange",
        "hasLegacyHistory",
        "modPoolCount",
    ),
    "gems": ("summaryLine", "latestChange"),
    "socketables": ("latestChange", "modPoolCount"),
}
_DERIVED_DETAIL_KEYS: tuple[str, ...] = ("history", "versions")
_MAX_SUMMARY_LINES = 2
_GIT_REVISION = re.compile(r"^[0-9a-f]{40}$")


@dataclass
class GameSections:
    """번들의 원본 섹션. 엔진 추출이나 기존 번들에서 얻고, 파생 필드는 쓰기 단계에서 붙인다."""

    game: GameId
    pob_version: str | None
    tree_version: str
    tree_stamp: list[Any]
    source_revision: str | None
    source_tag: str
    overlays: list[dict[str, Any]]
    # None은 오류 수집 이전에 만든 번들이라 추출 실패 여부를 모른다는 뜻이다(빈 목록과 구분).
    export_errors: list[dict[str, Any]] | None
    index: dict[str, list[dict[str, Any]]]
    details: dict[str, dict[str, dict[str, Any]]]
    tree_layout: dict[str, Any]
    affixes: dict[str, Any] | None = None
    # 클립보드 식별용으로만 사용한다. PoE1과 기존 번들에는 없는 별도 목록이다.
    hidden_bases: list[dict[str, Any]] | None = None


_AFFIX_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_AFFIX_POOL_ORDER: dict[str, int] = {
    "item": 0,
    "desecrated": 1,
    "jewel": 2,
    "flask": 3,
    "charm": 4,
    "coin": 5,
}
_COIN_ITEM_TYPE = "Prospero's Coin"
_AFFIX_INTERNAL_TAGS: frozenset[str] = frozenset(
    {"unveiled_mod", "amanamu_mod", "ulaman_mod", "kurgal_mod"}
)


def _affix_stat_magnitude(stats: Sequence[str]) -> float:
    """동일 요구 레벨 티어 정렬용 대표 수치(가장 큰 양수값)."""
    best = 0.0
    for line in stats:
        for match in _AFFIX_NUM_RE.findall(line):
            try:
                val = float(match)
            except ValueError:
                continue
            if val > best:
                best = val
    return best


def _normalize_affix_weights(raw_weights: Any) -> dict[str, int | float]:
    if not isinstance(raw_weights, Mapping):
        return {}
    out: dict[str, int | float] = {}
    for k, v in sorted(raw_weights.items()):
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            norm_k = _normalize_item_type_name(str(k))
            val = int(v) if float(v).is_integer() else round(float(v), 2)
            prev = out.get(norm_k)
            if prev is None or val > prev:
                out[norm_k] = val
    return out


def _compact_affix_families(
    grouped: Mapping[tuple[str, str, str], list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], int, Counter[str]]:
    """가족(pool, type, group)별 티어를 T1 우선 정렬하고 공통 weights/defences를 가족 단위로 압축한다."""
    used_family_ids: set[str] = set()
    families: list[dict[str, Any]] = []
    total_tiers = 0
    tag_counts: Counter[str] = Counter()

    for (pool, affix_type, group), raw_tiers in sorted(
        grouped.items(),
        key=lambda kv: (
            _AFFIX_POOL_ORDER.get(kv[0][0], 99),
            0 if kv[0][1] == "Prefix" else 1,
            kv[0][2].lower(),
        ),
    ):
        tiers = sorted(
            raw_tiers,
            key=lambda row: (
                -row["level"],
                -_affix_stat_magnitude(row["stats"]),
                row["id"],
            ),
        )
        family_tags: list[str] = []
        seen_tag: set[str] = set()
        for row in tiers:
            for tag in row.get("tags") or ():
                if tag not in seen_tag:
                    seen_tag.add(tag)
                    family_tags.append(tag)
                    tag_counts[tag] += 1

        weight_freq = Counter(
            json.dumps(row["weights"], sort_keys=True) for row in tiers
        )
        common_weight_key, _ = weight_freq.most_common(1)[0]
        family_weights: dict[str, int | float] = json.loads(common_weight_key)

        defence_freq = Counter(tuple(row.get("defences") or ()) for row in tiers)
        common_def_tuple, _ = defence_freq.most_common(1)[0]
        family_defences: list[str] | None = (
            list(common_def_tuple) if common_def_tuple else None
        )

        compact_tiers: list[dict[str, Any]] = []
        for row in tiers:
            tier_obj: dict[str, Any] = {
                "id": row["id"],
                "affix": row["affix"],
                "level": row["level"],
                "stats": row["stats"],
            }
            if row.get("affixKo"):
                tier_obj["affixKo"] = row["affixKo"]
            if row.get("statsKo"):
                tier_obj["statsKo"] = row["statsKo"]
            if row.get("changedFromPob"):
                tier_obj["changedFromPob"] = True
            if row.get("pobStats"):
                tier_obj["pobStats"] = row["pobStats"]
            if row.get("pobLevel") is not None:
                tier_obj["pobLevel"] = row["pobLevel"]
            if row.get("isNewInClient"):
                tier_obj["isNewInClient"] = True
            if row.get("clientVerified"):
                tier_obj["clientVerified"] = True
            if row["weights"] != family_weights:
                tier_obj["weights"] = row["weights"]
            row_def = row.get("defences")
            if row_def != family_defences:
                tier_obj["defences"] = row_def if row_def is not None else []
            compact_tiers.append(tier_obj)

        total_tiers += len(compact_tiers)
        fid = _finalize_id(
            slugify(f"{pool}-{affix_type.lower()}-{group}"), used_family_ids
        )
        family_obj: dict[str, Any] = {
            "id": fid,
            "pool": pool,
            "type": affix_type,
            "group": group,
            "tags": family_tags,
            "weights": family_weights,
            "tiers": compact_tiers,
        }
        if family_defences:
            family_obj["defences"] = family_defences
        families.append(family_obj)

    return families, total_tiers, tag_counts


def _attach_coin_affix_names(game_history: Path, affixes: dict[str, Any]) -> None:
    """동전 접미어의 ID와 영문명이 모두 일치할 때만 공식 한국어 이름을 보강한다."""
    path = game_history / "client_coin_names_ko.json.gz"
    if not path.is_file():
        return
    raw = json.loads(gzip.decompress(path.read_bytes()))
    if (
        not isinstance(raw, Mapping)
        or raw.get("schemaVersion") != SCHEMA_VERSION
        or raw.get("game") != "poe2"
        or not isinstance(raw.get("mods"), Mapping)
    ):
        raise ValueError(f"동전 접미어 번역 형식이 올바르지 않습니다: {path.name}")
    for family in affixes.get("families", ()):
        if family["pool"] != "coin" or family["type"] != "Suffix":
            continue
        for tier in family["tiers"]:
            name = raw["mods"].get(tier["id"])
            if name is None:
                continue
            if (
                not isinstance(name, Mapping)
                or not isinstance(name.get("affix"), str)
                or not isinstance(label := name.get("affixKo"), str)
                or not label.strip()
            ):
                raise ValueError(f"동전 접미어 번역을 읽을 수 없습니다: {tier['id']}")
            if name["affix"] == tier["affix"]:
                tier.setdefault("affixKo", label.strip())


def _apply_client_affixes_overlay(
    history_dir: Path | None,
    game: GameId,
    affixes_payload: Mapping[str, Any] | None,
    *,
    current_pob_version: str | None = None,
    current_source_revision: str | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """보관소의 GGPK 어픽스 실측 오버레이(client_affixes_*.json.gz)를 어픽스 번들에 병합한다.

    ``overlayPolicy``에 따라 공식 PoB가 목표 버전을 따라잡았으면 자동 비활성화(retired)한다.
    """
    if affixes_payload is None:
        return None, []
    result = copy.deepcopy(dict(affixes_payload))
    if history_dir is None:
        return result, []
    game_history = history_dir / game
    if not game_history.is_dir():
        return result, []
    candidates = sorted(game_history.glob("client_affixes_*.json.gz"))
    if not candidates:
        return result, []
    path = candidates[-1]
    raw = json.loads(gzip.decompress(path.read_bytes()))
    if (
        not isinstance(raw, Mapping)
        or raw.get("schemaVersion") != SCHEMA_VERSION
        or raw.get("game") != game
        or not isinstance(raw.get("mods"), Mapping)
    ):
        raise ValueError(
            f"{game} 클라이언트 어픽스 오버레이 형식이 올바르지 않습니다: {path.name}"
        )

    policy = raw.get("overlayPolicy")
    is_active, retire_reason, drift_warning = _evaluate_client_overlay_policy(
        policy,
        current_pob_version=current_pob_version,
        current_source_revision=current_source_revision,
    )
    if not is_active:
        _LOG.info(
            "%s 클라이언트 어픽스 오버레이 %s 자동 승격(비활성화): %s",
            game,
            path.name,
            retire_reason,
        )
        # PoB supplies current tiers and weights, but no localized affix names.
        # Keep the official translation only while the ID and source name match.
        for family in result.get("families", ()):
            for tier in family["tiers"]:
                source = raw["mods"].get(tier["id"])
                if (
                    isinstance(source, Mapping)
                    and source.get("affix") == tier.get("affix")
                    and source.get("type") == family["type"]
                    and isinstance(label := source.get("affixKo"), str)
                    and label.strip()
                ):
                    tier.setdefault("affixKo", label.strip())
        return (
            result,
            [
                {
                    "file": path.name,
                    "reason": retire_reason,
                    "overlayPolicy": dict(policy)
                    if isinstance(policy, Mapping)
                    else None,
                }
            ],
        )
    if drift_warning:
        _LOG.warning(
            "%s 클라이언트 어픽스 오버레이 %s: %s", game, path.name, drift_warning
        )

    # 기존 가족/티어를 펼쳐 모드 ID 기준으로 색인한다(Flask·Charm 공용 ModId는 복수 풀 모두 유지).
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    tiers_by_id: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    used_types: set[str] = set()
    used_pools: set[str] = set()

    for fam in result.get("families") or ():
        if not isinstance(fam, Mapping):
            continue
        pool = str(fam.get("pool") or "item")
        affix_type = str(fam.get("type") or "")
        group = str(fam.get("group") or "")
        fam_weights = _normalize_affix_weights(fam.get("weights"))
        fam_defs = (
            fam.get("defences") if isinstance(fam.get("defences"), list) else None
        )
        fam_tags = [str(t) for t in (fam.get("tags") or ()) if isinstance(t, str) and t]
        for tier in fam.get("tiers") or ():
            if not isinstance(tier, Mapping):
                continue
            mod_id = str(tier.get("id") or "")
            if not mod_id:
                continue
            w = (
                _normalize_affix_weights(tier.get("weights"))
                if "weights" in tier
                else dict(fam_weights)
            )
            if "defences" in tier:
                t_def_raw = tier.get("defences")
                t_defs = (
                    [str(d) for d in t_def_raw if isinstance(d, str) and d]
                    if isinstance(t_def_raw, list) and t_def_raw
                    else None
                )
            else:
                t_defs = list(fam_defs) if fam_defs else None
            unpacked: dict[str, Any] = {
                "id": mod_id,
                "affix": str(tier.get("affix") or ""),
                "level": int(tier["level"]) if tier.get("level") is not None else 1,
                "stats": [str(s) for s in (tier.get("stats") or ()) if str(s).strip()],
                "tags": list(fam_tags),
                "weights": w,
                **({"defences": t_defs} if t_defs else {}),
            }
            grouped.setdefault((pool, affix_type, group), []).append(unpacked)
            tiers_by_id.setdefault(mod_id, []).append((pool, unpacked))
            used_types.update(w.keys())
            used_pools.add(pool)

    def _pool_weights(
        pool_name: str, weights_map: dict[str, int | float]
    ) -> dict[str, int | float]:
        if pool_name == "flask":
            return {k: v for k, v in weights_map.items() if k == "Flask"}
        if pool_name == "charm":
            return {k: v for k, v in weights_map.items() if k == "Charm"}
        if pool_name == "jewel":
            return {k: v for k, v in weights_map.items() if k == "Jewel"}
        if pool_name == "coin":
            return {k: v for k, v in weights_map.items() if k == _COIN_ITEM_TYPE}
        return {
            k: v
            for k, v in weights_map.items()
            if k not in ("Flask", "Charm", _COIN_ITEM_TYPE)
            and (k != "Jewel" or pool_name == "desecrated")
        }

    def _target_pool_entries(
        base_pool: str, weights_map: dict[str, int | float]
    ) -> dict[str, dict[str, int | float]]:
        if base_pool != "coin" and "Flask" in weights_map and "Charm" in weights_map:
            return {
                "flask": {"Flask": weights_map["Flask"]},
                "charm": {"Charm": weights_map["Charm"]},
            }
        scoped = _pool_weights(base_pool, weights_map)
        return {base_pool: scoped} if scoped else {}

    weighted_count = 0
    changed_count = 0
    new_count = 0
    seen_changed_ids: set[str] = set()
    seen_new_ids: set[str] = set()

    for mod_id, ov in raw["mods"].items():
        if not isinstance(mod_id, str) or not isinstance(ov, Mapping):
            continue
        ov_weights = _normalize_affix_weights(ov.get("weights"))
        if not ov_weights:
            continue
        base_pool = str(ov.get("pool") or "item").strip()
        targets = _target_pool_entries(base_pool, ov_weights)
        if not targets:
            continue
        ov_defs_raw = ov.get("defences")
        ov_defs = (
            [str(d) for d in ov_defs_raw if isinstance(d, str) and d]
            if isinstance(ov_defs_raw, list) and ov_defs_raw
            else None
        )
        ov_affix_ko = str(ov.get("affixKo") or "").strip() or None
        ov_stats_en = (
            [str(s).strip() for s in ov.get("statsEn") if str(s).strip()]
            if isinstance(ov.get("statsEn"), list)
            else []
        )
        ov_stats_ko = (
            [str(s).strip() for s in ov.get("statsKo") if str(s).strip()]
            if isinstance(ov.get("statsKo"), list)
            else []
        )
        ov_level_raw = ov.get("level")
        ov_level = (
            int(ov_level_raw)
            if isinstance(ov_level_raw, (int, float))
            and not isinstance(ov_level_raw, bool)
            and (ov_level_raw > 0 or (base_pool == "coin" and ov_level_raw == 0))
            else None
        )
        is_changed = bool(ov.get("changedFromPob"))
        is_new = bool(ov.get("isNewInClient"))

        existing_entries = list(tiers_by_id.get(mod_id) or ())
        existing_pools = {p for p, _ in existing_entries}

        for pool_name, existing in existing_entries:
            if pool_name not in targets:
                continue
            scoped_w = targets[pool_name]
            existing["weights"] = scoped_w
            used_types.update(scoped_w.keys())
            weighted_count += 1
            # 클라이언트 오버레이에서 defences 생략은 해당 모드의 방어/주얼 제한 없음을 의미한다.
            if ov_defs:
                existing["defences"] = ov_defs
            else:
                existing.pop("defences", None)
            if ov_affix_ko:
                existing["affixKo"] = ov_affix_ko
            if ov_stats_ko:
                existing["statsKo"] = ov_stats_ko

            orig_level = existing["level"]
            orig_stats = list(existing["stats"])

            if ov_level is not None and ov_level != orig_level:
                existing["pobLevel"] = orig_level
                existing["level"] = ov_level

            if ov_stats_en:
                if is_changed and ov_stats_en != orig_stats:
                    pob_stats_en = (
                        [str(s).strip() for s in ov.get("pobStatsEn") if str(s).strip()]
                        if isinstance(ov.get("pobStatsEn"), list)
                        else orig_stats
                    )
                    existing["pobStats"] = pob_stats_en
                existing["stats"] = ov_stats_en

            if is_changed:
                existing["changedFromPob"] = True
                if (
                    "pobStats" not in existing
                    and isinstance(ov.get("pobStatsEn"), list)
                    and ov["pobStatsEn"]
                ):
                    existing["pobStats"] = [
                        str(s).strip() for s in ov["pobStatsEn"] if str(s).strip()
                    ]
                seen_changed_ids.add(mod_id)
            existing["clientVerified"] = True

        # 기존 PoB 추출에 없던 항목(신규 1.0 모드, 모독 주얼 30건, 공용 풀 누락 한쪽)을 추가한다.
        if ov.get("type") in ("Prefix", "Suffix"):
            affix_type = str(ov["type"])
            group = str(ov.get("group") or mod_id).strip()
            tags = [
                str(t).strip()
                for t in (ov.get("tags") or ())
                if str(t).strip() and str(t).strip() not in _AFFIX_INTERNAL_TAGS
            ]
            for pool_name, scoped_w in targets.items():
                if pool_name in existing_pools:
                    continue
                new_row: dict[str, Any] = {
                    "id": mod_id,
                    "affix": str(ov.get("affix") or "").strip(),
                    "level": ov_level if ov_level is not None else 1,
                    "stats": ov_stats_en,
                    "tags": tags,
                    "weights": scoped_w,
                    "clientVerified": True,
                    **({"changedFromPob": True} if is_changed else {}),
                    **({"isNewInClient": True} if is_new else {}),
                    **(
                        {
                            "pobStats": [
                                str(s).strip()
                                for s in ov["pobStatsEn"]
                                if str(s).strip()
                            ]
                        }
                        if is_changed
                        and isinstance(ov.get("pobStatsEn"), list)
                        and ov["pobStatsEn"]
                        else {}
                    ),
                    **({"affixKo": ov_affix_ko} if ov_affix_ko else {}),
                    **({"statsKo": ov_stats_ko} if ov_stats_ko else {}),
                    **({"defences": ov_defs} if ov_defs else {}),
                }
                grouped.setdefault((pool_name, affix_type, group), []).append(new_row)
                tiers_by_id.setdefault(mod_id, []).append((pool_name, new_row))
                existing_pools.add(pool_name)
                used_types.update(scoped_w.keys())
                used_pools.add(pool_name)
                weighted_count += 1
                if is_changed:
                    seen_changed_ids.add(mod_id)
                if is_new:
                    seen_new_ids.add(mod_id)

    changed_count = len(seen_changed_ids)
    new_count = len(seen_new_ids)

    families, total_tiers, tag_counts = _compact_affix_families(grouped)

    existing_types: dict[str, dict[str, Any]] = {}
    for t in result.get("itemTypes") or ():
        if isinstance(t, Mapping) and t.get("type"):
            norm_t = _normalize_item_type_name(str(t["type"]))
            existing_types[norm_t] = {**dict(t), "type": norm_t}
    item_types_meta: list[dict[str, Any]] = []
    for item_type in sorted(used_types):
        if item_type in existing_types:
            item_types_meta.append(existing_types[item_type])
        else:
            item_types_meta.append(
                {
                    "type": item_type,
                    "slotGroup": classify_slot_group(item_type),
                    "defences": [],
                }
            )

    result["counts"] = {
        "families": len(families),
        "tiers": total_tiers,
        "weightedTiers": weighted_count,
        "changedTiers": changed_count,
        "newTiers": new_count,
    }
    result["pools"] = sorted(
        used_pools, key=lambda p: (_AFFIX_POOL_ORDER.get(p, 99), p)
    )
    result["itemTypes"] = item_types_meta
    result["tags"] = [tag for tag, _ in tag_counts.most_common()]
    result["families"] = families
    result["clientOverlay"] = {
        "file": path.name,
        "targetGameVersion": str(raw.get("targetGameVersion") or "1.0.0"),
        "capturedAt": raw.get("capturedAt"),
        "weightedTiers": weighted_count,
        "changedTiers": changed_count,
        "newTiers": new_count,
        **({"overlayPolicy": dict(policy)} if isinstance(policy, Mapping) else {}),
    }
    return result, []


def _apply_client_granted_skills(
    sections: GameSections, history_dir: Path | None, item_assets: ItemAssets | None
) -> None:
    """현재 트리의 부여 스킬만 보강한다. PoB에 흡수된 이름이나 ID는 항상 원본을 쓴다."""
    if sections.game != "poe2" or history_dir is None:
        return
    path = (
        history_dir / "poe2" / f"client_granted_skills_{sections.tree_version}.json.gz"
    )
    if not path.is_file():
        return
    raw = path.read_bytes()
    pack = json.loads(gzip.decompress(raw))
    if (
        pack.get("schemaVersion") != 1
        or pack.get("game") != sections.game
        or pack.get("treeVersion") != sections.tree_version
        or not isinstance(pack.get("gems"), list)
        or not isinstance(pack.get("lookupAliases"), dict)
    ):
        raise ValueError(f"{path} 부여 스킬 팩 형식이 올바르지 않습니다")

    rows = sections.index["gems"]
    details = sections.details["gems"]
    # --from-bundle도 최신 팩으로 다시 조립하되, 기존 번들의 아이콘 URL은 유지한다.
    old_icons = {
        gid: detail.get("iconUrl")
        for gid, detail in details.items()
        if detail.get("skillOnly")
    }
    if old_icons:
        rows[:] = [row for row in rows if row["id"] not in old_icons]
        for gid in old_icons:
            del details[gid]
    names = {row["name"].strip().casefold() for row in rows}
    additions = []
    ids: set[str] = set()
    for skill in pack["gems"]:
        gid = skill["id"]
        name = skill["name"].strip().casefold()
        if (
            not name
            or gid != slugify(name)
            or gid in ids
            or skill.get("support")
            or not (skill.get("fromTree") or skill.get("fromItem"))
            or not skill.get("effectId")
            or not skill.get("iconEffectId")
        ):
            raise ValueError(f"{path} 부여 스킬 항목이 올바르지 않습니다: {gid}")
        ids.add(gid)
        if gid in details or name in names:
            continue
        additions.append({**skill, "skillOnly": True})

    for row in rows:
        aliases = pack["lookupAliases"].get(row["id"], [])
        available = [
            alias for alias in aliases if alias.strip().casefold() not in names
        ]
        if available:
            row["lookupAliases"] = available
        else:
            row.pop("lookupAliases", None)

    added_rows, added_details = _build_gems_section(
        sections.game,
        {"gems": additions},
        gems_ko={},
        items_ko={},
        artwork=item_assets,
        overlay={
            skill["id"]: {"source": "client_ggpk", "file": path.name}
            for skill in additions
        },
    )
    if item_assets is None:
        for row in added_rows:
            gid = row["id"]
            row["iconUrl"] = added_details[gid]["iconUrl"] = old_icons.get(gid)
    if added_rows:
        rows.extend(added_rows)
        rows.sort(key=lambda row: (row["name"].casefold(), row["id"]))
        details.update(added_details)
    sections.overlays = [m for m in sections.overlays if m.get("file") != path.name]
    sections.overlays.append(
        {
            "category": "gems",
            "file": path.name,
            "entries": len(added_rows),
            "sha256": sha256(raw).hexdigest(),
        }
    )


def _apply_client_new_gems_overlay(
    history_dir: Path | None,
    game: GameId,
    index: dict[str, list[dict[str, Any]]],
    rows_by_id: dict[str, dict[str, dict[str, Any]]],
    details: dict[str, dict[str, dict[str, Any]]],
    client_gem_diff: dict[str, Any] | None,
    *,
    current_pob_version: str | None = None,
    current_source_revision: str | None = None,
    item_assets: ItemAssets | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    """보관소의 PoE 2 1.0 신규 젬·전직 스킬 오버레이(client_new_gems_*.json.gz)를 DB 젬 목록·상세·이력에 병합한다.

    ``overlayPolicy``에 따라 공식 PoB가 목표 버전을 따라잡았으면 자동 비활성화(retired)한다.
    """
    if history_dir is None:
        return 0, []
    game_history = history_dir / game
    if not game_history.is_dir():
        return 0, []
    candidates = sorted(game_history.glob("client_new_gems_*.json.gz"))
    if not candidates:
        return 0, []
    path = candidates[-1]
    raw = json.loads(gzip.decompress(path.read_bytes()))
    if (
        not isinstance(raw, Mapping)
        or raw.get("schemaVersion") != SCHEMA_VERSION
        or raw.get("game") != game
        or not isinstance(raw.get("gems"), list)
    ):
        raise ValueError(
            f"{game} 클라이언트 신규 젬 오버레이 형식이 올바르지 않습니다: {path.name}"
        )

    policy = raw.get("overlayPolicy")
    is_active, retire_reason, drift_warning = _evaluate_client_overlay_policy(
        policy,
        current_pob_version=current_pob_version,
        current_source_revision=current_source_revision,
    )
    if not is_active:
        _LOG.info(
            "%s 클라이언트 신규 젬 오버레이 %s 자동 승격(비활성화): %s",
            game,
            path.name,
            retire_reason,
        )
        return (
            0,
            [
                {
                    "file": path.name,
                    "kind": "client_new_gems",
                    "reason": retire_reason,
                    "policy": dict(policy) if isinstance(policy, Mapping) else None,
                }
            ],
        )
    if drift_warning:
        _LOG.warning(
            "%s 클라이언트 신규 젬 오버레이 %s: %s", game, path.name, drift_warning
        )

    target_ver = str(raw.get("targetGameVersion") or "1.0.0")
    captured_at = raw.get("capturedAt")
    from_ver = f"PoB {current_pob_version or '0.24.0'}"
    to_ver = f"PoE2 {target_ver}"
    from_label = f"{from_ver}"
    to_label = f"PoE2 {target_ver} (클라이언트 실측)"

    used_ids = set(rows_by_id["gems"].keys())
    existing_names = {
        (str(row.get("name") or "").strip().lower(), bool(row.get("support")))
        for row in rows_by_id["gems"].values()
    }

    added_count = 0
    for item in raw["gems"]:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        is_support = bool(item.get("support"))
        if (name.lower(), is_support) in existing_names:
            continue
        raw_id = str(item.get("id") or "").strip() or slugify(name)
        if raw_id in used_ids:
            continue
        gem_id = _finalize_id(raw_id, used_ids)

        tooltip = item.get("tooltip")
        if not isinstance(tooltip, Mapping):
            continue
        color = str(item.get("color") or "white").lower()
        if color not in ("red", "green", "blue", "white"):
            color = "white"
        tags = [str(t).strip() for t in (item.get("tags") or ()) if str(t).strip()]
        tag_string = str(item.get("tagString") or ", ".join(tags)).strip() or None
        name_ko = str(item.get("nameKo") or "").strip() or None
        summary_line = str(item.get("summaryLine") or "").strip() or None
        if summary_line is None:
            desc = tooltip.get("description")
            if isinstance(desc, str) and desc.strip():
                summary_line = desc.strip().split("\n")[0].strip()

        req_level_raw = item.get("reqLevel")
        req_level = (
            int(req_level_raw)
            if isinstance(req_level_raw, (int, float))
            and not isinstance(req_level_raw, bool)
            else 0
        )
        default_level_raw = item.get("defaultLevel")
        default_level = (
            int(default_level_raw)
            if isinstance(default_level_raw, (int, float))
            and not isinstance(default_level_raw, bool)
            else 1
        )
        avail_levels = [
            int(lv)
            for lv in (item.get("availableLevels") or (default_level,))
            if isinstance(lv, (int, float)) and not isinstance(lv, bool)
        ] or [default_level]
        level_tooltips_raw = item.get("levelTooltips")
        level_tooltips = (
            {
                str(k): dict(v)
                for k, v in level_tooltips_raw.items()
                if isinstance(v, Mapping)
            }
            if isinstance(level_tooltips_raw, Mapping)
            else {str(default_level): dict(tooltip)}
        )
        level_table = (
            [dict(row) for row in item.get("levelTable") if isinstance(row, Mapping)]
            if isinstance(item.get("levelTable"), list)
            else []
        )

        raw_icon = item.get("iconUrl")
        resolved_icon: str | None = (
            raw_icon if isinstance(raw_icon, str) and raw_icon else None
        )
        if resolved_icon is None and item_assets is not None:
            resolved_icon = item_assets.gem_icon_url(
                game,
                {
                    "dbId": gem_id,
                    "name": name,
                    "support": is_support,
                    "fromTree": bool(item.get("fromTree")),
                    "fromItem": bool(item.get("fromItem")),
                },
            )

        row_obj: dict[str, Any] = {
            "id": gem_id,
            "name": name,
            "nameKo": name_ko,
            "reqLevel": req_level,
            "support": is_support,
            "color": color,
            "tags": tags,
            "tagString": tag_string,
            "tier": item.get("tier"),
            "maxLevel": item.get("maxLevel"),
            "isLineage": bool(item.get("isLineage")),
            "fromTree": bool(item.get("fromTree")),
            "fromItem": bool(item.get("fromItem")),
            "clientOnly": True,
            "latestChange": "added",
            **({"summaryLine": summary_line} if summary_line else {}),
            **({"iconUrl": resolved_icon} if resolved_icon else {}),
        }
        detail_obj: dict[str, Any] = {
            "id": gem_id,
            "name": name,
            "support": is_support,
            "fromTree": bool(item.get("fromTree")),
            "fromItem": bool(item.get("fromItem")),
            "clientOnly": True,
            "defaultLevel": default_level,
            "availableLevels": avail_levels,
            "tooltip": dict(tooltip),
            "levelTable": level_table,
            "levelTooltips": level_tooltips,
            "history": [
                {
                    "fromVersion": from_ver,
                    "toVersion": to_ver,
                    "fromLabel": from_label,
                    "toLabel": to_label,
                    "source": "client_ggpk",
                    "capturedAt": captured_at,
                    "direction": "added",
                    "changes": [],
                }
            ],
            "datamined": {
                "source": "client_ggpk",
                "targetGameVersion": target_ver,
                "isNewInClient": True,
            },
            **({"iconUrl": resolved_icon} if resolved_icon else {}),
        }

        index["gems"].append(row_obj)
        rows_by_id["gems"][gem_id] = row_obj
        details["gems"][gem_id] = detail_obj
        existing_names.add((name.lower(), is_support))
        added_count += 1

        if client_gem_diff is not None and isinstance(
            client_gem_diff.get("entries"), list
        ):
            client_gem_diff["entries"].append(
                {
                    "category": "gems",
                    "id": gem_id,
                    "name": name,
                    **entry_labels("gems", name, row_obj, {}),
                    "direction": "added",
                    "changes": [],
                }
            )
            counts_map = client_gem_diff.get("counts")
            if isinstance(counts_map, dict):
                counts_map["added"] = int(counts_map.get("added") or 0) + 1

    if added_count > 0:
        index["gems"].sort(
            key=lambda r: (str(r.get("name") or "").lower(), str(r.get("id") or ""))
        )
    return added_count, []


def _build_affixes_section(
    game: GameId,
    exported: Mapping[str, Any],
    *,
    pob_version: str | None,
) -> dict[str, Any]:
    """Lua db.export_affixes 결과를 가족(pool, type, group) 단위로 정규화해 affixes.json.gz 페이로드를 만든다."""
    raw_affixes = exported.get("affixes")
    raw_types = exported.get("itemTypes")
    if not isinstance(raw_affixes, list):
        raise ValueError("db.export_affixes 결과에 affixes 목록이 없습니다")

    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    used_types: set[str] = set()
    used_pools: set[str] = set()
    tag_counts: Counter[str] = Counter()

    for entry in raw_affixes:
        if not isinstance(entry, Mapping):
            continue
        mod_id = str(entry.get("id") or "").strip()
        pool = str(entry.get("pool") or "item").strip()
        affix_type = str(entry.get("type") or "").strip()
        group = str(entry.get("group") or mod_id).strip()
        stats = [str(s).strip() for s in (entry.get("stats") or []) if str(s).strip()]
        raw_weights = entry.get("weights")
        if (
            not mod_id
            or affix_type not in ("Prefix", "Suffix")
            or not stats
            or not isinstance(raw_weights, Mapping)
        ):
            continue
        weights = _normalize_affix_weights(raw_weights)
        if not weights:
            continue
        used_types.update(weights.keys())
        used_pools.add(pool)
        tags = [
            str(t).strip()
            for t in (entry.get("tags") or [])
            if str(t).strip() and str(t).strip() not in _AFFIX_INTERNAL_TAGS
        ]
        defences_raw = entry.get("defences")
        defences = (
            [str(d) for d in defences_raw if isinstance(d, str) and d]
            if isinstance(defences_raw, list) and defences_raw
            else None
        )
        level_val = entry.get("level")
        level = (
            int(level_val)
            if isinstance(level_val, (int, float)) and not isinstance(level_val, bool)
            else 1
        )
        grouped.setdefault((pool, affix_type, group), []).append(
            {
                "id": mod_id,
                "affix": str(entry.get("affix") or "").strip(),
                "level": level,
                "stats": stats,
                "tags": tags,
                "weights": weights,
                **({"defences": defences} if defences else {}),
            }
        )

    families, total_tiers, tag_counts = _compact_affix_families(grouped)

    item_types_meta: list[dict[str, Any]] = []
    if isinstance(raw_types, list):
        for entry in raw_types:
            if not isinstance(entry, Mapping):
                continue
            item_type = _normalize_item_type_name(entry.get("type"))
            if not item_type or item_type not in used_types:
                continue
            defs = [
                str(d)
                for d in (entry.get("defences") or [])
                if isinstance(d, str) and d
            ]
            item_types_meta.append(
                {
                    "type": item_type,
                    "slotGroup": classify_slot_group(item_type),
                    "defences": defs,
                }
            )
    else:
        for item_type in sorted(used_types):
            item_types_meta.append(
                {
                    "type": item_type,
                    "slotGroup": classify_slot_group(item_type),
                    "defences": [],
                }
            )

    pools_present = sorted(used_pools, key=lambda p: (_AFFIX_POOL_ORDER.get(p, 99), p))
    sorted_tags = [tag for tag, _ in tag_counts.most_common()]
    return {
        "schemaVersion": SCHEMA_VERSION,
        "game": game,
        "pobVersion": pob_version,
        "counts": {"families": len(families), "tiers": total_tiers},
        "pools": pools_present,
        "itemTypes": item_types_meta,
        "tags": sorted_tags,
        "families": families,
    }


def _source_revision(game: GameId) -> str | None:
    """번들을 만든 PoB 체크아웃의 src 마지막 커밋. git이 없는 Docker 빌드에서는 POE2_REVISION 환경변수를 참조한다."""
    root = default_poe2_repo_root() if game == "poe2" else default_repo_root()
    try:
        head = subprocess.run(
            ["git", "-C", str(root), "log", "-1", "--format=%H", "--", "src"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        dirty = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "--", "src"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        _LOG.info("%s PoB 소스 리비전을 읽지 못했습니다: %s", game, exc)
        head = None
        dirty = None
    if head is not None and dirty is not None:
        revision = head.stdout.strip()
        if (
            head.returncode == 0
            and dirty.returncode == 0
            and _GIT_REVISION.fullmatch(revision)
        ):
            return revision + ("+dirty" if dirty.stdout.strip() else "")
    if game == "poe2":
        env_rev = (os.environ.get("POE2_REVISION") or "").strip()
        if _GIT_REVISION.fullmatch(env_rev):
            return env_rev
    _LOG.info(
        "%s PoB 체크아웃이 git 저장소가 아니어서 소스 리비전을 기록하지 않습니다",
        game,
    )
    return None


def _export_errors(category: str, exported: Mapping[str, Any]) -> list[dict[str, Any]]:
    errors = exported.get("errors")
    if not isinstance(errors, list):
        raise ValueError(f"db 추출 결과에 {category} 오류 목록이 없습니다")
    return [
        {
            "category": category,
            "kind": str(error.get("kind") or ""),
            "name": str(error.get("name") or ""),
            "message": str(error.get("message") or ""),
        }
        for error in errors
        if isinstance(error, dict)
    ]


def export_game_sections(
    game: GameId,
    *,
    i18n_dir: Path | None = None,
    overlay_dir: Path | None = None,
    include_icons: bool = True,
    item_assets: ItemAssets | None = None,
) -> GameSections:
    """PoB 엔진에서 한 게임의 아이템·젬·장착물·트리를 추출해 번들 섹션을 만든다."""
    items_ko, gems_ko = _load_ko_lookups(game, i18n_dir)
    artwork = (item_assets or ItemAssets()) if include_icons else None

    items_overlay, items_overlay_meta = _load_overlay(overlay_dir, game, "items")
    gems_overlay, gems_overlay_meta = _load_overlay(overlay_dir, game, "gems")
    socks_overlay, socks_overlay_meta = _load_overlay(overlay_dir, game, "socketables")
    overlays_meta = [
        m
        for m in (items_overlay_meta, gems_overlay_meta, socks_overlay_meta)
        if m is not None
    ]

    with Engine(game=game, workers=1) as engine:
        tree_version = str(engine.info["latestTreeVersion"])
        engine.new_build("db-bundle")
        exported_items = engine.call("db.export_items")
        exported_gems = engine.call("db.export_gems")
        exported_socks = engine.call("db.export_socketables")
        exported_affixes = engine.call("db.export_affixes")
        tree_layout = engine.tree_layout(include_dynamic=False)

    pob_version = _installed_pob_version(game)
    items_index, items_details = _build_items_section(
        game,
        exported_items,
        items_ko=items_ko,
        artwork=artwork,
        overlay=items_overlay,
    )
    gems_index, gems_details = _build_gems_section(
        game,
        exported_gems,
        gems_ko=gems_ko,
        items_ko=items_ko,
        artwork=artwork,
        overlay=gems_overlay,
    )
    socks_index, socks_details = _build_socketables_section(
        game,
        exported_socks,
        items_ko=items_ko,
        artwork=artwork,
        overlay=socks_overlay,
    )
    affixes_section = _build_affixes_section(
        game,
        exported_affixes,
        pob_version=pob_version,
    )
    return GameSections(
        game=game,
        pob_version=pob_version,
        tree_version=tree_version,
        tree_stamp=list(_tree_data_stamp(game, tree_version)),
        source_revision=_source_revision(game),
        source_tag="pob+datamined" if overlays_meta else "pob",
        overlays=overlays_meta,
        export_errors=[
            *_export_errors("items", exported_items),
            *_export_errors("gems", exported_gems),
            *_export_errors("socketables", exported_socks),
            *_export_errors("affixes", exported_affixes),
        ],
        index={"items": items_index, "gems": gems_index, "socketables": socks_index},
        details={
            "items": items_details,
            "gems": gems_details,
            "socketables": socks_details,
        },
        tree_layout=dict(tree_layout),
        affixes=affixes_section,
        hidden_bases=exported_items["hiddenBases"] if game == "poe2" else None,
    )


def load_game_sections(bundle_dir: Path, game: GameId) -> GameSections:
    """이미 빌드된 번들에서 섹션을 읽고 파생 필드(요약·이력)를 지운다. 엔진을 쓰지 않는다."""
    game_dir = bundle_dir / game
    manifest_path = game_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    if (
        not isinstance(manifest, dict)
        or manifest.get("schemaVersion") != SCHEMA_VERSION
        or manifest.get("game") != game
        or not isinstance(manifest.get("files"), dict)
    ):
        raise ValueError(f"{manifest_path} 형식이 올바르지 않습니다")
    files = manifest["files"]

    def read(key: str, filename: str) -> Any:
        raw, _ = read_verified_gzip(
            game_dir / filename, files.get(key), what=f"{game} 도감"
        )
        return json.loads(raw)

    index = read("index", "index.json.gz")
    details = {
        category: read(category, f"{category}.json.gz")
        for category in _DETAIL_CATEGORIES
    }
    for category, keys in _DERIVED_ROW_KEYS.items():
        for row in index[category]:
            for key in keys:
                row.pop(key, None)
    for category_details in details.values():
        for detail in category_details.values():
            for key in _DERIVED_DETAIL_KEYS:
                detail.pop(key, None)
    # 구번들은 원문 변형만 복원할 수 있다. 엔진이 추출한 별도 옵션은 그대로 보존한다.
    for detail in details["items"].values():
        if detail.get("kind") == "unique" and "modPools" not in detail:
            if pools := pob_mod_pools(detail, {}):
                detail["modPools"] = pools
    export_errors = manifest.get("exportErrors")
    return GameSections(
        game=game,
        pob_version=manifest.get("pobVersion"),
        tree_version=str(manifest["treeVersion"]),
        tree_stamp=list(manifest.get("treeStamp") or []),
        source_revision=manifest.get("sourceRevision"),
        source_tag=str(manifest.get("source") or "pob"),
        overlays=list(manifest.get("overlays") or []),
        export_errors=list(export_errors) if isinstance(export_errors, list) else None,
        index={category: list(index[category]) for category in _DETAIL_CATEGORIES},
        details=details,
        tree_layout=read("treeLayout", "tree-layout.json.gz"),
        affixes=read("affixes", "affixes.json.gz") if "affixes" in files else None,
        hidden_bases=index.get("hiddenBases"),
    )


def _defence_type(properties: Any) -> str | None:
    """방어 속성 조합(ar/ev/es 조합 또는 ward). 방어 속성이 없으면 None.

    수호는 다른 방어 속성이 없을 때만 유형이 된다. 행마다 유형이 하나뿐이라, 방어도·회피·보호막에
    수호가 덧붙은 베이스(PoE2 룬 단조 계열 다수, 스발린)는 원래 방어 조합으로 걸러져야 한다.
    """
    if not isinstance(properties, dict):
        return None

    def positive(key: str) -> bool:
        value = properties.get(key)
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and value > 0
        )

    parts = [
        code
        for code, key in (("ar", "armour"), ("ev", "evasion"), ("es", "energyShield"))
        if positive(key)
    ]
    if parts:
        return "_".join(parts)
    return "ward" if positive("ward") else None


def _attach_summaries(sections: GameSections) -> None:
    """목록 행에 대표 문구(아이템 2줄, 젬 설명 1줄)와 방어 유형을 붙인다."""
    item_details = sections.details["items"]
    for row in sections.index["items"]:
        summary = item_details[row["id"]]["item"]
        if row.get("kind") == "unique":
            source = summary.get("explicits") or summary.get("implicits")
        else:
            source = summary.get("implicits")
        lines = [
            line for line in source or [] if isinstance(line, str) and line.strip()
        ]
        if lines:
            row["summaryLines"] = lines[:_MAX_SUMMARY_LINES]
        defence = _defence_type(summary.get("properties"))
        if defence:
            row["defenceType"] = defence
    gem_details = sections.details["gems"]
    for row in sections.index["gems"]:
        tooltip = gem_details[row["id"]].get("tooltip")
        description = tooltip.get("description") if isinstance(tooltip, dict) else None
        if isinstance(description, str) and description.strip():
            row["summaryLine"] = description.strip().split("\n")[0].strip()


def _write_details_sqlite(
    path: Path, details: Mapping[str, Mapping[str, Mapping[str, Any]]]
) -> dict[str, Any]:
    """ID별 상세 JSON을 미리 gzip한 읽기 전용 SQLite. 서버는 요청한 ID 한 건만 읽는다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.unlink(missing_ok=True)
    rows = 0
    connection = sqlite3.connect(temporary)
    try:
        # 행 대부분이 1KB를 넘는 gzip 상세라 4KB 페이지에서는 넘침 페이지 낭비로 파일이 두 배가 된다.
        connection.execute("PRAGMA page_size=16384")
        connection.execute("PRAGMA journal_mode=OFF")
        connection.execute("PRAGMA synchronous=OFF")
        connection.execute(
            "CREATE TABLE details (category TEXT NOT NULL, id TEXT NOT NULL, "
            "etag TEXT NOT NULL, gzipped BLOB NOT NULL, PRIMARY KEY (category, id)) "
            "WITHOUT ROWID"
        )
        for category, category_details in details.items():
            for detail_id, detail in category_details.items():
                raw = _json_bytes(detail)
                connection.execute(
                    "INSERT INTO details VALUES (?, ?, ?, ?)",
                    (
                        category,
                        detail_id,
                        sha256(raw).hexdigest()[:24],
                        gzip.compress(raw, compresslevel=9, mtime=0),
                    ),
                )
                rows += 1
        connection.commit()
        connection.execute("VACUUM")
    finally:
        connection.close()
    os.replace(temporary, path)
    data = path.read_bytes()
    return {
        "file": path.name,
        "bytes": len(data),
        "sha256": sha256(data).hexdigest(),
        "rows": rows,
    }


_GEM_TOOLTIP_META_KEYS: tuple[str, ...] = (
    "name",
    "gemType",
    "support",
    "color",
    "isLineage",
    "exceptional",
    "vaal",
    "tier",
    "tagString",
    "gemFamily",
    "maxLevel",
)
_GEM_PROP_FIELDS: tuple[str, ...] = (
    "cost",
    "reservation",
    "costMultiplier",
    "reservationMultiplier",
    "additionalReservation",
    "cooldown",
    "storedUses",
    "castTime",
    "attackSpeedPct",
    "attackTime",
    "attackDamagePct",
    "critChance",
    "damageEffectiveness",
    "weaponRequirements",
)
_GEM_REQ_MAP: dict[str, str] = {
    "reqLevel": "level",
    "reqStr": "str",
    "reqDex": "dex",
    "reqInt": "int",
}
_LEVEL_KEY_RE = re.compile(r"^levels\.(\d+)\.(.+)$")


def _gem_tooltip_from_snapshot(
    base_tooltip: Mapping[str, Any],
    snap_gem: Mapping[str, Any],
) -> tuple[int, list[int], dict[str, dict[str, Any]]]:
    """과거 PoB 스냅샷의 젬 fields/lines로 레벨별 GemTooltipData를 복원한다."""
    fields = snap_gem.get("fields") or {}
    lines = snap_gem.get("lines") or {}
    levels_set: set[int] = set()
    for source in (fields, lines):
        for key in source:
            match = _LEVEL_KEY_RE.match(key)
            if match:
                levels_set.add(int(match.group(1)))
    if not levels_set:
        return 1, [], {}
    levels = sorted(levels_set)
    default_level = fields.get("defaultLevel")
    if not isinstance(default_level, int) or default_level not in levels_set:
        default_level = 20 if 20 in levels_set else levels[-1]

    base_meta = {
        k: base_tooltip[k] for k in _GEM_TOOLTIP_META_KEYS if k in base_tooltip
    }
    base_weapon_req = (base_tooltip.get("properties") or {}).get("weaponRequirements")
    description = fields.get("description", base_tooltip.get("description"))
    quality_stats = [
        {"text": line}
        for line in (lines.get("quality") or lines.get("qualityStats") or [])
        if line
    ]
    alt_quality_stats = [
        {"text": line, "altQuality": True}
        for line in (lines.get("altQuality") or [])
        if line
    ]
    gem_name = str(base_tooltip.get("name") or snap_gem.get("name") or "")

    level_tooltips: dict[str, dict[str, Any]] = {}
    for lvl in levels:
        prefix = f"levels.{lvl}."
        props: dict[str, Any] = {}
        for prop_key in _GEM_PROP_FIELDS:
            val = fields.get(prefix + prop_key)
            if val is not None:
                props[prop_key] = val
        if "weaponRequirements" not in props and base_weapon_req:
            props["weaponRequirements"] = base_weapon_req

        reqs: dict[str, Any] = {}
        for req_field, req_key in _GEM_REQ_MAP.items():
            val = fields.get(prefix + req_field)
            if isinstance(val, (int, float)) and val > 0:
                reqs[req_key] = int(val)

        stat_prefix = prefix + "stats."
        stat_entries = [
            (k[len(stat_prefix) :], v)
            for k, v in lines.items()
            if k.startswith(stat_prefix) and isinstance(v, list) and v
        ]
        stat_sets: list[dict[str, Any]] = []
        for set_label, stat_lines in stat_entries:
            show_label = (
                set_label
                if len(stat_entries) > 1 or (set_label and set_label != gem_name)
                else None
            )
            stat_sets.append(
                {
                    **({"label": show_label} if show_label else {}),
                    "stats": [{"text": str(s)} for s in stat_lines if s],
                }
            )

        level_tooltips[str(lvl)] = {
            **base_meta,
            "level": lvl,
            "effectiveLevel": lvl,
            "quality": 0,
            "effectiveQuality": 0,
            "properties": props,
            "requirements": reqs,
            "description": description,
            "statSets": stat_sets,
            "qualityStats": quality_stats,
            **({"altQualityStats": alt_quality_stats} if alt_quality_stats else {}),
        }
    return default_level, levels, level_tooltips


def _patch_gem_tooltips_from_client(
    detail: Mapping[str, Any],
    changes: list[dict[str, Any]],
) -> tuple[int, list[int], dict[str, dict[str, Any]], bool]:
    """클라이언트 1.0 실측 변경(levels.{L}.{prop})을 젬 툴팁 속성에 반영한 비교 뷰를 만든다."""
    source_tooltips = detail.get("levelTooltips") or {}
    default_level = int(detail.get("defaultLevel") or 1)
    by_level: dict[int, list[tuple[str, Any]]] = {}
    partial_note = False
    alt_quality_replacements: list[tuple[str | None, str | None]] = []
    for change in changes:
        field = str(change.get("field") or "")
        if field.startswith("altQuality.") or field == "altQuality":
            before_val = change.get("before")
            after_val = change.get("after")
            if isinstance(before_val, str) or isinstance(after_val, str):
                alt_quality_replacements.append(
                    (
                        before_val if isinstance(before_val, str) else None,
                        after_val if isinstance(after_val, str) else None,
                    )
                )
            else:
                partial_note = True
            continue
        if ".stat." in field or field.startswith("native."):
            partial_note = True
            continue
        match = _LEVEL_KEY_RE.match(field)
        if not match:
            continue
        lvl, prop = int(match.group(1)), match.group(2)
        by_level.setdefault(lvl, []).append((prop, change.get("after")))

    target_levels = sorted(
        {
            lvl
            for lvl in ({default_level, *by_level.keys()})
            if str(lvl) in source_tooltips or lvl in source_tooltips
        }
    )
    if not target_levels and detail.get("tooltip"):
        target_levels = [default_level]

    patched: dict[str, dict[str, Any]] = {}
    for lvl in target_levels:
        raw_tt = (
            source_tooltips.get(str(lvl))
            or source_tooltips.get(lvl)
            or detail.get("tooltip")
        )
        if not isinstance(raw_tt, Mapping):
            continue
        tt = copy.deepcopy(dict(raw_tt))
        props = dict(tt.get("properties") or {})
        reqs = dict(tt.get("requirements") or {})
        for prop, after in by_level.get(lvl, ()):
            if prop in _GEM_REQ_MAP:
                req_key = _GEM_REQ_MAP[prop]
                if isinstance(after, (int, float)) and after > 0:
                    reqs[req_key] = int(after)
                else:
                    reqs.pop(req_key, None)
            elif prop == "cost":
                if after is None or after == 0:
                    props.pop("cost", None)
                elif isinstance(after, (int, float)):
                    props["cost"] = (
                        f"{int(after) if float(after).is_integer() else after} Mana"
                    )
                else:
                    props["cost"] = str(after)
            elif prop == "reservation":
                if after is None or after == 0:
                    props.pop("reservation", None)
                elif isinstance(after, (int, float)):
                    props["reservation"] = (
                        f"{int(after) if float(after).is_integer() else after} Spirit"
                    )
                else:
                    props["reservation"] = str(after)
            elif prop == "cooldown":
                if after is None or after == 0:
                    props.pop("cooldown", None)
                else:
                    props["cooldown"] = after
            elif prop in _GEM_PROP_FIELDS:
                if after is None:
                    props.pop(prop, None)
                else:
                    props[prop] = after
        tt["properties"] = props
        tt["requirements"] = reqs
        if alt_quality_replacements:
            # 젬링 리저네어 추가 퀄리티 변경 문구가 정확히 매칭되면 실측 툴팁에도 반영한다.
            cur_alt = [
                dict(entry)
                for entry in (tt.get("altQualityStats") or [])
                if isinstance(entry, Mapping)
            ]
            matched_all = True
            for before_line, after_line in alt_quality_replacements:
                replaced = False
                if before_line:
                    for item in cur_alt:
                        if item.get("text") == before_line:
                            if after_line:
                                item["text"] = after_line
                            else:
                                item["text"] = ""
                            replaced = True
                            break
                elif after_line:
                    cur_alt.append({"text": after_line, "altQuality": True})
                    replaced = True
                if not replaced:
                    matched_all = False
            cur_alt = [item for item in cur_alt if item.get("text")]
            if cur_alt:
                tt["altQualityStats"] = cur_alt
            elif "altQualityStats" in tt:
                tt.pop("altQualityStats", None)
            if not matched_all:
                partial_note = True
        patched[str(lvl)] = tt

    if default_level not in target_levels and target_levels:
        default_level = target_levels[-1]
    return default_level, target_levels, patched, partial_note


def _attach_gem_versions(
    history_dir: Path | None,
    game: GameId,
    metas: list[dict[str, Any]],
    details: dict[str, dict[str, dict[str, Any]]],
    client_gem_diff: dict[str, Any] | None,
) -> None:
    """과거 스냅샷(내용이 달라진 패치만 중복 제거)과 1.0 클라이언트 실측 버전을 젬 상세에 붙인다."""
    gem_details = details.get("gems", {})
    if not gem_details:
        return

    # 스냅샷 파일은 한 번씩만 읽어 젬별 이전 패치 상태를 조립한다.
    snap_gems_by_meta: list[tuple[dict[str, Any], dict[str, Any]]] = []
    if history_dir is not None and len(metas) >= 2:
        game_history = history_dir / game
        for meta in metas:
            snap_path = game_history / str(meta.get("file") or "")
            if not snap_path.is_file():
                continue
            try:
                snap = json.loads(gzip.decompress(snap_path.read_bytes()))
            except (OSError, ValueError):
                continue
            gems_map = (snap.get("categories") or {}).get("gems")
            if isinstance(gems_map, dict):
                snap_gems_by_meta.append((meta, gems_map))

    client_by_id: dict[str, dict[str, Any]] = {}
    if client_gem_diff and isinstance(client_gem_diff.get("entries"), list):
        for entry in client_gem_diff["entries"]:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                client_by_id[entry["id"]] = entry

    def _sig(gem_entry: Mapping[str, Any]) -> str:
        return json.dumps(
            {"f": gem_entry.get("fields"), "l": gem_entry.get("lines")},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )

    latest_gems = snap_gems_by_meta[-1][1] if snap_gems_by_meta else {}
    older_snaps = snap_gems_by_meta[:-1] if len(snap_gems_by_meta) >= 2 else []

    for gem_id, detail in gem_details.items():
        base_tooltip = detail.get("tooltip")
        if not isinstance(base_tooltip, Mapping):
            continue
        versions: list[dict[str, Any]] = []
        latest_sig = _sig(latest_gems[gem_id]) if gem_id in latest_gems else None
        prev_sig: str | None = None
        for meta, gems_map in older_snaps:
            snap_gem = gems_map.get(gem_id)
            if not isinstance(snap_gem, Mapping):
                continue
            sig = _sig(snap_gem)
            if sig == prev_sig or (latest_sig is not None and sig == latest_sig):
                continue
            default_lvl, avail_lvls, level_tts = _gem_tooltip_from_snapshot(
                base_tooltip, snap_gem
            )
            if not level_tts:
                continue
            versions.append(
                {
                    "versionId": str(meta["snapshotId"]),
                    "label": str(meta.get("label") or meta["snapshotId"]),
                    "source": "snapshot",
                    "defaultLevel": default_lvl,
                    "availableLevels": avail_lvls,
                    "levelTooltips": level_tts,
                }
            )
            prev_sig = sig

        client_entry = client_by_id.get(gem_id)
        if client_entry and client_gem_diff is not None:
            default_lvl, avail_lvls, patched_tts, partial_note = (
                _patch_gem_tooltips_from_client(
                    detail, list(client_entry.get("changes") or [])
                )
            )
            if patched_tts:
                versions.append(
                    {
                        "versionId": str(
                            client_gem_diff.get("toSnapshotId") or "client-1.0"
                        ),
                        "label": str(
                            client_gem_diff.get("toLabel")
                            or "PoE2 1.0.0 (클라이언트 실측)"
                        ),
                        "source": "client_ggpk",
                        "defaultLevel": default_lvl,
                        "availableLevels": avail_lvls,
                        "levelTooltips": patched_tts,
                        "partialClientNote": partial_note,
                    }
                )

        if versions:
            detail["versions"] = versions


def _parse_version_tuple(version: str | None) -> tuple[int, ...] | None:
    """'0.24.0'·'v0.25.0' 같은 점 구분 버전 문자열을 비교 가능한 정수 튜플로 변환한다."""
    if not isinstance(version, str):
        return None
    cleaned = version.strip().lstrip("vV")
    if not cleaned:
        return None
    parts = cleaned.split(".")
    if not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def _evaluate_client_overlay_policy(
    policy: Any,
    *,
    current_pob_version: str | None,
    current_source_revision: str | None,
) -> tuple[bool, str | None, str | None]:
    """클라이언트 오버레이의 자동 승격(비활성화) 정책을 판정한다.

    반환: ``(is_active, retire_reason, drift_warning)``.
    - 공식 PoB가 ``retiresAtPobVersion`` 이상이거나 ``basePobVersion``을 넘어서면 자동 비활성화한다.
    - 같은 PoB 버전 내에서 ``basePobRevision``만 달라졌다면 경고만 남기고 유지한다.
    """
    if policy is None:
        return True, None, None
    if not isinstance(policy, Mapping):
        raise ValueError("overlayPolicy 형식이 올바르지 않습니다(객체여야 함)")

    cur_ver = _parse_version_tuple(current_pob_version)
    retires_at = policy.get("retiresAtPobVersion")
    if retires_at is not None:
        retire_ver = _parse_version_tuple(str(retires_at))
        if retire_ver is None:
            raise ValueError(
                f"retiresAtPobVersion 형식이 올바르지 않습니다: {retires_at!r}"
            )
        if cur_ver is not None and cur_ver >= retire_ver:
            return (
                False,
                f"pobVersion {current_pob_version} >= retiresAtPobVersion {retires_at}",
                None,
            )

    base_ver_raw = policy.get("basePobVersion")
    if base_ver_raw is not None:
        base_ver = _parse_version_tuple(str(base_ver_raw))
        if base_ver is None:
            raise ValueError(
                f"basePobVersion 형식이 올바르지 않습니다: {base_ver_raw!r}"
            )
        if cur_ver is not None and cur_ver > base_ver:
            return (
                False,
                f"pobVersion {current_pob_version} > basePobVersion {base_ver_raw}",
                None,
            )

    drift_warning: str | None = None
    base_rev = policy.get("basePobRevision")
    if isinstance(base_rev, str) and base_rev.strip() and current_source_revision:
        clean_cur_rev = current_source_revision.split("+", 1)[0]
        if clean_cur_rev != base_rev.strip():
            drift_warning = (
                f"basePobRevision 불일치(정책={base_rev.strip()[:10]}, "
                f"현재={clean_cur_rev[:10]}) — sync_client_data.py 재검증 권장"
            )
    return True, None, drift_warning


def _current_number_contract(change: Any) -> Any:
    """저장된 변경 한 줄을 지금의 수치 계약으로 맞춘다: 요구치·레벨·개수 필드에는 백분율이 없다.

    클라이언트 비교 파일은 이 규칙보다 먼저 만들어졌을 수 있으므로, 번들에 실을 때 스냅샷 비교
    (db_diff._scalar_change)와 같은 계약으로 낸다.
    """
    if isinstance(change, dict) and is_absolute_field(str(change.get("field") or "")):
        return {key: value for key, value in change.items() if key != "numericPct"}
    return change


def _load_client_gem_diff(
    history_dir: Path | None,
    game: GameId,
    rows_by_id: dict[str, dict[str, dict[str, Any]]],
    details: dict[str, dict[str, dict[str, Any]]],
    *,
    current_pob_version: str | None = None,
    current_source_revision: str | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """보관소 원본 폴더의 선택적 클라이언트 GGPK 젬 실측 비교(client_gems_*.json.gz)를 읽는다.

    ``overlayPolicy``에 따라 공식 PoB가 목표 버전을 따라잡았으면 자동 승격(비활성화)하고
    ``retiredOverlays`` 목록에 사유를 기록한다.
    """
    if history_dir is None:
        return None, []
    game_history = history_dir / game
    if not game_history.is_dir():
        return None, []
    candidates = sorted(game_history.glob("client_gems_*.json.gz"))
    if not candidates:
        return None, []
    path = candidates[-1]
    raw = json.loads(gzip.decompress(path.read_bytes()))
    if (
        not isinstance(raw, dict)
        or raw.get("schemaVersion") != SCHEMA_VERSION
        or raw.get("game") != game
        or not isinstance(raw.get("entries"), list)
    ):
        raise ValueError(
            f"{game} 클라이언트 젬 비교 파일 형식이 올바르지 않습니다: {path.name}"
        )

    policy = raw.get("overlayPolicy")
    is_active, retire_reason, drift_warning = _evaluate_client_overlay_policy(
        policy,
        current_pob_version=current_pob_version,
        current_source_revision=current_source_revision,
    )
    if not is_active:
        _LOG.info(
            "%s 클라이언트 오버레이 %s 자동 승격(비활성화): %s",
            game,
            path.name,
            retire_reason,
        )
        return None, [
            {
                "file": path.name,
                "kind": "client_gems",
                "reason": retire_reason,
                "policy": dict(policy) if isinstance(policy, Mapping) else None,
            }
        ]
    if drift_warning:
        _LOG.warning("%s 클라이언트 오버레이 %s: %s", game, path.name, drift_warning)

    gem_rows = rows_by_id.get("gems", {})
    gem_details = details.get("gems", {})
    enriched_entries: list[dict[str, Any]] = []
    counts = {"buff": 0, "nerf": 0, "adjusted": 0, "added": 0, "removed": 0}
    from_version = str(raw.get("fromVersion") or "")
    to_version = str(raw.get("toVersion") or "")
    from_label = str(raw.get("fromLabel") or from_version)
    to_label = str(raw.get("toLabel") or to_version)
    captured_at = raw.get("capturedAt")

    for entry in raw["entries"]:
        if not isinstance(entry, dict):
            continue
        gem_id = entry.get("id")
        direction = entry.get("direction")
        changes = entry.get("changes")
        if (
            not isinstance(gem_id, str)
            or direction not in counts
            or not isinstance(changes, list)
            or not changes
        ):
            continue
        row = gem_rows.get(gem_id)
        detail = gem_details.get(gem_id)
        if row is None or detail is None:
            continue
        counts[direction] += 1
        changes = [_current_number_contract(change) for change in changes]
        name = row.get("name") or entry.get("name") or gem_id
        enriched_entries.append(
            {
                "category": "gems",
                "id": gem_id,
                "name": name,
                **entry_labels("gems", name, row, {}),
                "direction": direction,
                "changes": changes,
            }
        )
        history_item = {
            "fromVersion": from_version,
            "toVersion": to_version,
            "fromLabel": from_label,
            "toLabel": to_label,
            "source": "client_ggpk",
            "capturedAt": captured_at,
            "direction": direction,
            "changes": changes,
        }
        existing = detail.get("history")
        if isinstance(existing, list):
            detail["history"] = [history_item, *existing]
        else:
            detail["history"] = [history_item]
        if direction != "removed":
            row["latestChange"] = direction

    if not enriched_entries:
        return None, []
    return (
        {
            "schemaVersion": SCHEMA_VERSION,
            "game": game,
            "fromSnapshotId": str(raw.get("fromSnapshotId") or ""),
            "toSnapshotId": str(raw.get("toSnapshotId") or ""),
            "fromLabel": from_label,
            "toLabel": to_label,
            "counts": counts,
            "entries": enriched_entries,
            **({"overlayPolicy": dict(policy)} if isinstance(policy, Mapping) else {}),
        },
        [],
    )


def _diff_names_ko(
    game: GameId,
    history_dir: Path | None,
    metas: Sequence[Mapping[str, Any]],
    rows_by_id: Mapping[str, Mapping[str, Any]],
    i18n_dir: Path | None,
) -> dict[str, dict[str, str]]:
    """보관 스냅샷 항목 중 현재 인덱스 행이 없는 것(패시브, 사라진 아이템·젬·장착물)의 한국어 이름표.

    카테고리 → 스냅샷의 영문 이름 → 한국어 이름. 빌드 때의 latestDiff와 요청 때의 /diff가 같은 표로
    nameKo를 채운다. 사전에 없는 이름은 넣지 않는다(그 항목의 nameKo는 null).
    """
    names: dict[str, dict[str, str]] = {category: {} for category in CATEGORIES}
    if history_dir is None or not metas:
        return names
    payload = _read_ko_dictionary(game, i18n_dir)
    items_ko = _ko_name_map(payload, "items")
    gems_ko = _ko_name_map(payload, "gems")
    nodes_ko = _ko_name_map(payload, "nodeNames")
    seen: set[tuple[str, str]] = set()
    for meta in metas:
        content = read_snapshot(history_dir / game, meta, game)
        categories = content["categories"]
        for category in CATEGORIES:
            rows = rows_by_id.get(category, {})
            for entity_id, entity in (categories.get(category) or {}).items():
                name = str(entity.get("name") or "")
                if not name or entity_id in rows or (category, name) in seen:
                    continue
                seen.add((category, name))
                if category == "passives":
                    name_ko = nodes_ko.get(name.strip().lower())
                elif category == "gems":
                    name_ko = _lookup_gem_ko(gems_ko, items_ko, name, False)
                else:
                    name_ko = _lookup_item_ko(items_ko, name)
                if name_ko:
                    names[category][name] = name_ko
    return {category: dict(sorted(table.items())) for category, table in names.items()}


def _copy_snapshot_files(
    source_dir: Path, target_dir: Path, metas: Sequence[Mapping[str, Any]]
) -> None:
    """검증을 마친 스냅샷 파일을 번들 안으로 복사하고, 보관소에 없는 예전 복사본은 지운다."""
    target_dir.mkdir(parents=True, exist_ok=True)
    wanted = {str(meta["file"]) for meta in metas}
    for stale in target_dir.glob("*.json.gz"):
        if stale.name not in wanted:
            stale.unlink()
    for name in sorted(wanted):
        shutil.copyfile(source_dir / name, target_dir / name)


def write_game_bundle(
    sections: GameSections,
    out_dir: Path,
    *,
    history_dir: Path | None = DEFAULT_HISTORY_DIR,
    capture_history: bool = False,
    captured_at: int | None = None,
    snapshot_label: str | None = None,
    i18n_dir: Path | None = None,
    item_assets: ItemAssets | None = None,
) -> dict[str, Any]:
    """섹션에 요약·버전 이력을 붙여 번들 파일(gzip JSON, details.sqlite, history)을 쓴다.

    capture_history면 현재 내용을 먼저 보관소에 스냅샷으로 추가한다(같은 내용이면 그대로).
    i18n_dir은 패치 비교의 한국어 이름표(diff-names-ko)를 만들 공식 한국어 사전 위치다.
    """
    started = time.perf_counter()
    game = sections.game
    index, details = sections.index, sections.details
    _apply_client_granted_skills(sections, history_dir, item_assets)
    _attach_summaries(sections)
    attach_mod_pools(game, index, details)

    content = project_snapshot(
        game,
        items=details["items"],
        gems=details["gems"],
        socketables=details["socketables"],
        tree_layout=sections.tree_layout,
    )
    current_digest = snapshot_digest(content)
    if capture_history:
        if history_dir is None:
            raise ValueError("스냅샷을 보관하려면 history_dir가 필요합니다")
        capture_snapshot(
            history_dir,
            game,
            content,
            pob_version=sections.pob_version,
            tree_version=sections.tree_version,
            source_revision=sections.source_revision,
            captured_at=captured_at,
            label=snapshot_label,
        )
    del content

    metas = load_archive(history_dir, game) if history_dir is not None else []
    game_dir = out_dir / game
    archive_dir = history_dir / game if history_dir is not None else game_dir
    snapshot_history = build_snapshot_history(archive_dir, game, metas)
    comparisons = build_snapshot_comparisons(
        metas,
        lambda meta: read_snapshot(archive_dir, meta, game),
        adjacent_entries=snapshot_history.entries,
    )
    if history_dir is not None:
        _copy_snapshot_files(history_dir / game, game_dir / "history", metas)
    current_snapshot_id = (
        metas[-1]["snapshotId"]
        if metas and metas[-1]["sha256"] == current_digest
        else None
    )
    if metas and current_snapshot_id is None:
        _LOG.warning(
            "%s 번들 내용이 최신 스냅샷 %s와 다릅니다. 새 버전이면 --capture-history로 보관하세요",
            game,
            metas[-1]["snapshotId"],
        )

    rows_by_id = {
        category: {row["id"]: row for row in index[category]}
        for category in _DETAIL_CATEGORIES
    }
    legacy_items = 0
    legacy_skipped: Counter[str] = Counter()
    legacy_unchanged = 0
    for category in _DETAIL_CATEGORIES:
        for detail_id, detail in details[category].items():
            entries = list(snapshot_history.entries.get((category, detail_id), []))
            if category == "items":
                legacy = pob_variant_history(detail)
                if legacy.skipped:
                    legacy_skipped[legacy.skipped] += 1
                legacy_unchanged += legacy.unchanged_transitions
                if legacy.entries:
                    legacy_items += 1
                    rows_by_id["items"][detail_id]["hasLegacyHistory"] = True
                    entries.extend(legacy.entries)
            if entries:
                detail["history"] = entries

    names_ko = _diff_names_ko(game, history_dir, metas, rows_by_id, i18n_dir)
    latest_diff: dict[str, Any] | None = None
    if snapshot_history.latest is not None:
        from_meta, to_meta, diff = snapshot_history.latest
        latest_diff = build_patch_payload(
            game,
            from_meta=from_meta,
            to_meta=to_meta,
            diff=diff,
            index_rows={
                (category, row_id): row
                for category, rows in rows_by_id.items()
                for row_id, row in rows.items()
            },
            names_ko=names_ko,
        )
        if item_assets is not None:
            # 스냅샷 비교에서 삭제(removed)되어 현재 인덱스에 없는 항목도 아트워크가 있으면 보강한다.
            for entry in latest_diff["entries"]:
                if entry.get("iconUrl") or entry.get("category") == "passives":
                    continue
                cat = entry.get("category")
                ename = str(entry.get("name") or "")
                if not ename:
                    continue
                if cat == "gems":
                    entry["iconUrl"] = item_assets.gem_icon_url(
                        game,
                        {
                            "dbId": entry.get("id"),
                            "name": ename,
                            "support": entry.get("support"),
                        },
                    )
                elif cat == "socketables":
                    entry["iconUrl"] = item_assets.rune_icon_url(
                        game, ename, db_id=entry.get("id")
                    ) or item_assets.icon_url(
                        game,
                        {
                            "dbId": entry.get("id"),
                            "rarity": "UNIQUE",
                            "title": ename,
                            "name": ename,
                        },
                    )
                elif cat == "items":
                    is_unique = entry.get("kind") == "unique" or str(
                        entry.get("id") or ""
                    ).startswith("unique--")
                    entry["iconUrl"] = item_assets.icon_url(
                        game,
                        {
                            "dbId": entry.get("id"),
                            "rarity": "UNIQUE" if is_unique else "NORMAL",
                            "title": ename if is_unique else None,
                            "name": ename,
                            "baseName": ename,
                        },
                    )
        for entry in diff["entries"]:
            row = rows_by_id.get(entry["category"], {}).get(entry["id"])
            if row is not None and entry["direction"] != "removed":
                row["latestChange"] = entry["direction"]

    client_gem_diff, retired_overlays = _load_client_gem_diff(
        history_dir,
        game,
        rows_by_id,
        details,
        current_pob_version=sections.pob_version,
        current_source_revision=sections.source_revision,
    )
    _attach_gem_versions(history_dir, game, metas, details, client_gem_diff)

    _, retired_new_gem_overlays = _apply_client_new_gems_overlay(
        history_dir,
        game,
        index,
        rows_by_id,
        details,
        client_gem_diff,
        current_pob_version=sections.pob_version,
        current_source_revision=sections.source_revision,
        item_assets=item_assets,
    )
    if retired_new_gem_overlays:
        retired_overlays = [*retired_overlays, *retired_new_gem_overlays]

    merged_affixes, retired_affix_overlays = _apply_client_affixes_overlay(
        history_dir,
        game,
        sections.affixes,
        current_pob_version=sections.pob_version,
        current_source_revision=sections.source_revision,
    )
    if retired_affix_overlays:
        retired_overlays = [*retired_overlays, *retired_affix_overlays]
    if game == "poe2" and history_dir is not None and merged_affixes is not None:
        _attach_coin_affix_names(history_dir / game, merged_affixes)

    counts = {category: len(index[category]) for category in _DETAIL_CATEGORIES}
    index_payload: dict[str, Any] = {
        "schemaVersion": SCHEMA_VERSION,
        "game": game,
        "source": sections.source_tag,
        "pobVersion": sections.pob_version,
        "treeVersion": sections.tree_version,
        "counts": counts,
        "items": index["items"],
        "gems": index["gems"],
        "socketables": index["socketables"],
    }
    if sections.hidden_bases is not None:
        index_payload["hiddenBases"] = sections.hidden_bases
    if metas:
        latest = metas[-1]
        index_payload["historyMeta"] = {
            "snapshotCount": len(metas),
            "latestSnapshotId": latest["snapshotId"],
            "latestLabel": latest["label"],
            "latestCapturedAt": latest["capturedAt"],
            "latestDiffCounts": latest_diff["counts"] if latest_diff else None,
            "currentSnapshotId": current_snapshot_id,
        }
    history_payload = {
        "schemaVersion": SCHEMA_VERSION,
        "game": game,
        "snapshots": metas,
        **comparisons,
        "latestDiff": latest_diff,
        "clientGemDiff": client_gem_diff,
        "currentSnapshotId": current_snapshot_id,
    }

    files_meta = {
        "index": _write_gzip_artifact(game_dir / "index.json.gz", index_payload),
        "items": _write_gzip_artifact(game_dir / "items.json.gz", details["items"]),
        "gems": _write_gzip_artifact(game_dir / "gems.json.gz", details["gems"]),
        "socketables": _write_gzip_artifact(
            game_dir / "socketables.json.gz", details["socketables"]
        ),
        "treeLayout": _write_gzip_artifact(
            game_dir / "tree-layout.json.gz", sections.tree_layout
        ),
        "history": _write_gzip_artifact(game_dir / "history.json.gz", history_payload),
        "diffNamesKo": _write_gzip_artifact(
            game_dir / "diff-names-ko.json.gz",
            {"schemaVersion": SCHEMA_VERSION, "game": game, "categories": names_ko},
        ),
        "detailsSqlite": _write_details_sqlite(game_dir / "details.sqlite", details),
    }
    if merged_affixes is not None:
        files_meta["affixes"] = _write_gzip_artifact(
            game_dir / "affixes.json.gz", merged_affixes
        )
    if sections.export_errors:
        _LOG.warning(
            "%s DB 추출에서 %d건을 건너뛰었습니다(manifest.exportErrors 참고)",
            game,
            len(sections.export_errors),
        )

    icon_coverage = _summarize_icon_coverage(index, latest_diff, client_gem_diff)
    if item_assets is not None and (
        icon_coverage["totalMissing"] > 0 or icon_coverage["totalBlank"] > 0
    ):
        sample_missing = [
            f"{cat}:{rid}"
            for cat in ("items", "gems", "socketables", "latestDiff", "clientGemDiff")
            for rid in (icon_coverage[cat].get("missingIds") or ())
        ][:10]
        _LOG.warning(
            "%s DB 아이콘 누락 감지: missing=%d, blank=%d (샘플: %s) — "
            "sync_client_icons.py로 클라이언트 아이콘 팩을 갱신하세요",
            game,
            icon_coverage["totalMissing"],
            icon_coverage["totalBlank"],
            ", ".join(sample_missing) or "-",
        )

    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "treeLayoutSchema": TREE_LAYOUT_SCHEMA_VERSION,
        "game": game,
        "source": sections.source_tag,
        "pobVersion": sections.pob_version,
        "treeVersion": sections.tree_version,
        "treeStamp": sections.tree_stamp,
        "sourceRevision": sections.source_revision,
        "generatedAt": int(time.time()),
        "counts": counts,
        "iconCoverage": icon_coverage,
        "overlays": sections.overlays,
        "retiredOverlays": retired_overlays,
        "exportErrors": sections.export_errors,
        "history": {
            "snapshots": metas,
            "currentSnapshotId": current_snapshot_id,
            "currentSha256": current_digest,
            "legacy": {
                "items": legacy_items,
                "skipped": dict(sorted(legacy_skipped.items())),
                "unchangedTransitions": legacy_unchanged,
            },
        },
        "files": files_meta,
    }
    (game_dir / "manifest.json").write_bytes(
        json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    )

    elapsed = time.perf_counter() - started
    _LOG.info(
        "Wrote %s DB bundle in %.2fs (items=%d, gems=%d, socketables=%d, snapshots=%d)",
        game,
        elapsed,
        counts["items"],
        counts["gems"],
        counts["socketables"],
        len(metas),
    )
    return manifest


def _summarize_icon_coverage(
    index: Mapping[str, Sequence[Mapping[str, Any]]],
    latest_diff: Mapping[str, Any] | None,
    client_gem_diff: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """인덱스와 패치 이력의 아이콘 누락·BlankGem 플레이스홀더 현황을 집계한다."""

    def _scan(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        missing_ids: list[str] = []
        blank_ids: list[str] = []
        for row in rows:
            url = row.get("iconUrl")
            rid = str(row.get("id") or row.get("name") or "")
            if not isinstance(url, str) or not url.strip():
                missing_ids.append(rid)
            elif url.lower().endswith("/blankgem.webp"):
                blank_ids.append(rid)
        return {
            "total": len(rows),
            "missing": len(missing_ids),
            "blank": len(blank_ids),
            "missingIds": missing_ids[:30],
            "blankIds": blank_ids[:30],
        }

    def _scan_diff(diff_payload: Mapping[str, Any] | None) -> dict[str, Any]:
        if not isinstance(diff_payload, Mapping):
            return {
                "total": 0,
                "missing": 0,
                "blank": 0,
                "missingIds": [],
                "blankIds": [],
            }
        non_passive = [
            entry
            for entry in (diff_payload.get("entries") or ())
            if isinstance(entry, Mapping) and entry.get("category") != "passives"
        ]
        return _scan(non_passive)

    items_cov = _scan(index.get("items") or ())
    gems_cov = _scan(index.get("gems") or ())
    socks_cov = _scan(index.get("socketables") or ())
    latest_cov = _scan_diff(latest_diff)
    client_cov = _scan_diff(client_gem_diff)
    return {
        "items": items_cov,
        "gems": gems_cov,
        "socketables": socks_cov,
        "latestDiff": latest_cov,
        "clientGemDiff": client_cov,
        "totalMissing": (
            items_cov["missing"]
            + gems_cov["missing"]
            + socks_cov["missing"]
            + latest_cov["missing"]
            + client_cov["missing"]
        ),
        "totalBlank": (
            items_cov["blank"]
            + gems_cov["blank"]
            + socks_cov["blank"]
            + latest_cov["blank"]
            + client_cov["blank"]
        ),
    }


def build_game_bundle(
    game: GameId,
    out_dir: Path,
    *,
    i18n_dir: Path | None = None,
    overlay_dir: Path | None = None,
    include_icons: bool = True,
    item_assets: ItemAssets | None = None,
    history_dir: Path | None = DEFAULT_HISTORY_DIR,
    capture_history: bool = False,
) -> dict[str, Any]:
    """단일 게임(poe1/poe2)의 정적 도감 번들과 트리 레이아웃 스냅샷을 빌드한다."""
    artwork = (item_assets or ItemAssets()) if include_icons else None
    sections = export_game_sections(
        game,
        i18n_dir=i18n_dir,
        overlay_dir=overlay_dir,
        include_icons=include_icons,
        item_assets=artwork,
    )
    return write_game_bundle(
        sections,
        out_dir,
        history_dir=history_dir,
        capture_history=capture_history,
        i18n_dir=i18n_dir,
        item_assets=artwork,
    )


def build_bundles(
    out_dir: Path,
    *,
    games: Sequence[GameId] | None = None,
    i18n_dir: Path | None = None,
    overlay_dir: Path | None = None,
    include_icons: bool = True,
    fresh_icon_cache: bool = False,
    history_dir: Path | None = DEFAULT_HISTORY_DIR,
    capture_history: bool = False,
    from_bundle: Path | None = None,
) -> dict[GameId, dict[str, Any]]:
    target_games: list[GameId]
    if games is None:
        target_games = ["poe1"]
        if has_poe2_checkout():
            target_games.append("poe2")
    else:
        target_games = list(games)

    temp_icon_cache: TemporaryDirectory[str] | None = None
    try:
        if include_icons and from_bundle is None:
            if fresh_icon_cache:
                temp_icon_cache = TemporaryDirectory(prefix="pob-fresh-icons-")
                artwork: ItemAssets | None = ItemAssets(
                    cache_dir=Path(temp_icon_cache.name)
                )
            else:
                artwork = ItemAssets()
        else:
            artwork = None
        results: dict[GameId, dict[str, Any]] = {}
        for game in target_games:
            if from_bundle is not None:
                sections = load_game_sections(from_bundle, game)
                results[game] = write_game_bundle(
                    sections,
                    out_dir,
                    history_dir=history_dir,
                    capture_history=capture_history,
                    i18n_dir=i18n_dir,
                )
                continue
            if game == "poe2" and not has_poe2_checkout():
                _LOG.warning("Skipping poe2 DB bundle: PoB2 checkout not available")
                continue
            results[game] = build_game_bundle(
                game,
                out_dir,
                i18n_dir=i18n_dir,
                overlay_dir=overlay_dir,
                include_icons=include_icons,
                item_assets=artwork,
                history_dir=history_dir,
                capture_history=capture_history,
            )
        return results
    finally:
        if temp_icon_cache is not None:
            temp_icon_cache.cleanup()


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build static worker-free PoB DB snapshot bundles (.json.gz)."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=LOCAL_DB_BUNDLE_DIR,
        help="출력 디렉터리 (기본값: pob_ai/out/db)",
    )
    parser.add_argument(
        "--games",
        nargs="+",
        choices=("poe1", "poe2"),
        default=None,
        help="빌드할 게임 목록 (생략 시 설치된 게임 전체)",
    )
    parser.add_argument(
        "--i18n-dir",
        type=Path,
        default=None,
        help="공식 한국어 i18n 번들 디렉터리 (생략 시 기본 내장 경로)",
    )
    parser.add_argument(
        "--overlay-dir",
        type=Path,
        default=None,
        help="향후 GGPK 데이터마이닝 오버레이 JSON 디렉터리",
    )
    parser.add_argument(
        "--skip-icons",
        action="store_true",
        help="RePoE 아이콘 URL 조회를 건너뛴다(오프라인 환경용)",
    )
    parser.add_argument(
        "--fresh-icon-cache",
        action="store_true",
        help="로컬 24시간 RePoE 캐시 대신 임시 콜드 캐시로 최신 업스트림 아이콘 기준을 검증한다",
    )
    parser.add_argument(
        "--fail-on-missing-icons",
        action="store_true",
        help="아이콘 누락 또는 BlankGem 플레이스홀더가 1건이라도 있으면 0이 아닌 종료 코드로 실패한다",
    )
    parser.add_argument(
        "--history-dir",
        type=Path,
        default=DEFAULT_HISTORY_DIR,
        help="버전 스냅샷 보관소 (기본값: pob_ai/web/data/db_history)",
    )
    parser.add_argument(
        "--capture-history",
        action="store_true",
        help="빌드한 내용을 보관소에 새 버전 스냅샷으로 추가한다(같은 내용이면 그대로)",
    )
    parser.add_argument(
        "--from-bundle",
        type=Path,
        default=None,
        help="엔진 대신 이미 빌드된 번들의 섹션을 다시 쓴다(이력·요약 필드만 새로 계산)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.from_bundle is not None and (
        args.overlay_dir is not None
        or args.i18n_dir is not None
        or args.skip_icons
        or args.fresh_icon_cache
    ):
        parser.error(
            "--from-bundle은 기존 번들의 이름·아이콘·오버레이를 그대로 쓰므로 "
            "--overlay-dir, --i18n-dir, --skip-icons, --fresh-icon-cache와 함께 쓸 수 없습니다"
        )
    if args.skip_icons and args.fail_on_missing_icons:
        parser.error("--skip-icons와 --fail-on-missing-icons는 함께 쓸 수 없습니다")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    manifests = build_bundles(
        args.out,
        games=args.games,
        i18n_dir=args.i18n_dir,
        overlay_dir=args.overlay_dir,
        include_icons=not args.skip_icons,
        fresh_icon_cache=args.fresh_icon_cache,
        history_dir=args.history_dir,
        capture_history=args.capture_history,
        from_bundle=args.from_bundle,
    )
    icon_failures: list[str] = []
    for game, m in manifests.items():
        idx_kb = m["files"]["index"]["gzipBytes"] / 1024
        items_kb = m["files"]["items"]["gzipBytes"] / 1024
        gems_kb = m["files"]["gems"]["gzipBytes"] / 1024
        socks_kb = m["files"]["socketables"]["gzipBytes"] / 1024
        tree_kb = m["files"]["treeLayout"]["gzipBytes"] / 1024
        sqlite_kb = m["files"]["detailsSqlite"]["bytes"] / 1024
        history = m["history"]
        errors = m["exportErrors"]
        icon_cov = m.get("iconCoverage") or {}
        missing_n = int(icon_cov.get("totalMissing") or 0)
        blank_n = int(icon_cov.get("totalBlank") or 0)
        print(
            f"[{game}] counts={m['counts']} tree={m['treeVersion']} "
            f"gz(KB): index={idx_kb:.1f} items={items_kb:.1f} gems={gems_kb:.1f} "
            f"socketables={socks_kb:.1f} treeLayout={tree_kb:.1f} details.sqlite={sqlite_kb:.1f}"
        )
        print(
            f"[{game}] snapshots={len(history['snapshots'])} "
            f"current={history['currentSnapshotId']} legacy={history['legacy']} "
            f"exportErrors={'unknown' if errors is None else len(errors)} "
            f"iconMissing={missing_n} iconBlank={blank_n}"
        )
        if args.fail_on_missing_icons and (missing_n > 0 or blank_n > 0):
            icon_failures.append(f"{game}(missing={missing_n}, blank={blank_n})")
    if icon_failures:
        _LOG.error(
            "아이콘 커버리지 게이트 실패: %s — sync_client_icons.py로 누락 아이콘 팩을 갱신하세요",
            ", ".join(icon_failures),
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
