"""오프라인/Docker 빌드 시 PoB 원본 데이터에서 워커 점유 0 정적 도감 번들을 생성한다.

사용 예:
    python -m pob_ai.web.build_db_bundle --out pob_ai/out/db
    python -m pob_ai.web.build_db_bundle --out pob_ai/web/data/db --overlay-dir ./datamined
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
import gzip
from hashlib import sha256
import json
import logging
import math
from pathlib import Path
import re
import time
from typing import Any
import unicodedata
import xml.etree.ElementTree as ET

from pob_ai.engine import Engine, default_poe2_repo_root, default_repo_root
from pob_ai.games import GameId

from .db_store import LOCAL_DB_BUNDLE_DIR, SCHEMA_VERSION, VALID_DB_ID
from .i18n_bundle import DEFAULT_BUNDLE_DIR as DEFAULT_I18N_BUNDLE_DIR, I18nBundle, I18nBundleError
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
        "Two Handed Axe",
        "Two Handed Mace",
        "Two Handed Sword",
        "Wand",
    }
)
_OFFHAND_TYPES: frozenset[str] = frozenset({"Shield", "Quiver", "Focus", "Buckler"})


def slugify(text: str, *, max_len: int = 96) -> str:
    """영문 게임 이름을 결정적·URL 안전한 ASCII 슬러그로 변환한다."""
    stripped = _APOSTROPHES.sub("", str(text or ""))
    normalized = unicodedata.normalize("NFKD", stripped).encode("ascii", "ignore").decode("ascii")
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


def classify_slot_group(item_type: str | None) -> str:
    """PoB item.type을 도감 필터용 표준 슬롯 그룹으로 정규화한다."""
    t = str(item_type or "").strip()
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


def _load_ko_lookups(
    game: GameId, i18n_dir: Path | None
) -> tuple[dict[str, str], dict[str, str]]:
    """번들된 공식 한국어 사전에서 아이템·젬 소문자 조회 맵을 구성한다."""
    directory = i18n_dir if i18n_dir is not None else DEFAULT_I18N_BUNDLE_DIR
    if not (directory / "manifest.json").is_file():
        return {}, {}
    try:
        bundle = I18nBundle(directory)
        payload = json.loads(bundle.body(game, "ko"))
    except (I18nBundleError, ValueError, KeyError, OSError) as exc:
        _LOG.warning("Could not load %s i18n bundle for DB Korean names: %s", game, exc)
        return {}, {}
    items_raw = payload.get("items") if isinstance(payload.get("items"), dict) else {}
    gems_raw = payload.get("gems") if isinstance(payload.get("gems"), dict) else {}
    items_map = {
        str(en).strip().lower(): str(ko).strip()
        for en, ko in items_raw.items()
        if isinstance(en, str) and isinstance(ko, str) and ko.strip()
    }
    gems_map = {
        str(en).strip().lower(): str(ko).strip()
        for en, ko in gems_raw.items()
        if isinstance(en, str) and isinstance(ko, str) and ko.strip()
    }
    return items_map, gems_map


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
        alt = key.removesuffix(" support") if key.endswith(" support") else f"{key} support"
        if label := gems_ko.get(alt) or items_ko.get(alt):
            return label
    return items_ko.get(key)


def _enrich_item_summary(
    game: GameId, item: dict[str, Any], artwork: ItemAssets | None
) -> None:
    if artwork is not None:
        item["iconUrl"] = artwork.icon_url(game, item)
        if game == "poe2" and isinstance(item.get("runes"), list):
            item["runeIcons"] = [
                artwork.rune_icon_url(game, r) for r in item["runes"]
            ]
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
        _enrich_item_summary(game, summary, artwork)

        variants_out: list[dict[str, Any]] | None = None
        if isinstance(row.get("variants"), list) and len(row["variants"]) > 1:
            variants_out = []
            for v in row["variants"]:
                v_summary = dict(v["item"])
                _enrich_item_summary(game, v_summary, artwork)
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
        _enrich_item_summary(game, summary, artwork)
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
            artwork.gem_icon_url(game, row) if artwork is not None else None
        )
        name_ko = _lookup_gem_ko(gems_ko, items_ko, name, is_support)

        index_row: dict[str, Any] = {
            "id": gem_id,
            "name": name,
            "nameKo": name_ko,
            "support": is_support,
            "color": str(row.get("color") or "white"),
            "tags": list(row.get("tags") or []),
            "reqLevel": int(row.get("reqLevel") or 1),
            "iconUrl": icon_url,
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
        if row.get("fromItem"):
            index_row["fromItem"] = True
        if row.get("fromTree"):
            index_row["fromTree"] = True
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
        }
        if row.get("fromItem"):
            detail["fromItem"] = True
        if row.get("fromTree"):
            detail["fromTree"] = True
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
                artwork.rune_icon_url(game, name) if artwork is not None else None
            )
            slot_order = list(row.get("slotOrder") or row.get("slots") or [])
            rune_by_slot = {}
            for slot_key, entry in row["runeBySlot"].items():
                slot_entry = dict(entry)
                slot_entry["iconUrl"] = icon_url
                rune_by_slot[slot_key] = slot_entry
        elif isinstance(row.get("item"), dict):
            item_summary = dict(row["item"])
            _enrich_item_summary(game, item_summary, artwork)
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


def build_game_bundle(
    game: GameId,
    out_dir: Path,
    *,
    i18n_dir: Path | None = None,
    overlay_dir: Path | None = None,
    include_icons: bool = True,
    item_assets: ItemAssets | None = None,
) -> dict[str, Any]:
    """단일 게임(poe1/poe2)의 정적 도감 번들과 트리 레이아웃 스냅샷을 빌드한다."""
    started = time.perf_counter()
    items_ko, gems_ko = _load_ko_lookups(game, i18n_dir)
    artwork = (item_assets or ItemAssets()) if include_icons else None

    items_overlay, items_overlay_meta = _load_overlay(overlay_dir, game, "items")
    gems_overlay, gems_overlay_meta = _load_overlay(overlay_dir, game, "gems")
    socks_overlay, socks_overlay_meta = _load_overlay(overlay_dir, game, "socketables")
    overlays_meta = [
        m for m in (items_overlay_meta, gems_overlay_meta, socks_overlay_meta) if m is not None
    ]

    with Engine(game=game, workers=1) as engine:
        tree_version = str(engine.info["latestTreeVersion"])
        engine.new_build("db-bundle")
        exported_items = engine.call("db.export_items")
        exported_gems = engine.call("db.export_gems")
        exported_socks = engine.call("db.export_socketables")
        tree_layout = engine.tree_layout(include_dynamic=False)

    tree_stamp = list(_tree_data_stamp(game, tree_version))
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

    source_tag = "pob+datamined" if overlays_meta else "pob"
    counts = {
        "items": len(items_index),
        "gems": len(gems_index),
        "socketables": len(socks_index),
    }
    index_payload = {
        "schemaVersion": SCHEMA_VERSION,
        "game": game,
        "source": source_tag,
        "pobVersion": pob_version,
        "treeVersion": tree_version,
        "counts": counts,
        "items": items_index,
        "gems": gems_index,
        "socketables": socks_index,
    }

    game_dir = out_dir / game
    files_meta = {
        "index": _write_gzip_artifact(game_dir / "index.json.gz", index_payload),
        "items": _write_gzip_artifact(game_dir / "items.json.gz", items_details),
        "gems": _write_gzip_artifact(game_dir / "gems.json.gz", gems_details),
        "socketables": _write_gzip_artifact(
            game_dir / "socketables.json.gz", socks_details
        ),
        "treeLayout": _write_gzip_artifact(
            game_dir / "tree-layout.json.gz", tree_layout
        ),
    }

    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "game": game,
        "source": source_tag,
        "pobVersion": pob_version,
        "treeVersion": tree_version,
        "treeStamp": tree_stamp,
        "generatedAt": int(time.time()),
        "counts": counts,
        "overlays": overlays_meta,
        "files": files_meta,
    }
    (game_dir / "manifest.json").write_bytes(
        json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    )

    elapsed = time.perf_counter() - started
    _LOG.info(
        "Built %s DB bundle in %.2fs (items=%d, gems=%d, socketables=%d, index=%.1fKB gz)",
        game,
        elapsed,
        counts["items"],
        counts["gems"],
        counts["socketables"],
        files_meta["index"]["gzipBytes"] / 1024,
    )
    return manifest


def build_bundles(
    out_dir: Path,
    *,
    games: Sequence[GameId] | None = None,
    i18n_dir: Path | None = None,
    overlay_dir: Path | None = None,
    include_icons: bool = True,
) -> dict[GameId, dict[str, Any]]:
    target_games: list[GameId]
    if games is None:
        target_games = ["poe1"]
        if has_poe2_checkout():
            target_games.append("poe2")
    else:
        target_games = list(games)

    artwork = ItemAssets() if include_icons else None
    results: dict[GameId, dict[str, Any]] = {}
    for game in target_games:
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
        )
    return results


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
    args = parser.parse_args(list(argv) if argv is not None else None)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    manifests = build_bundles(
        args.out,
        games=args.games,
        i18n_dir=args.i18n_dir,
        overlay_dir=args.overlay_dir,
        include_icons=not args.skip_icons,
    )
    for game, m in manifests.items():
        idx_kb = m["files"]["index"]["gzipBytes"] / 1024
        items_kb = m["files"]["items"]["gzipBytes"] / 1024
        gems_kb = m["files"]["gems"]["gzipBytes"] / 1024
        socks_kb = m["files"]["socketables"]["gzipBytes"] / 1024
        tree_kb = m["files"]["treeLayout"]["gzipBytes"] / 1024
        print(
            f"[{game}] counts={m['counts']} tree={m['treeVersion']} "
            f"gz(KB): index={idx_kb:.1f} items={items_kb:.1f} gems={gems_kb:.1f} "
            f"socketables={socks_kb:.1f} treeLayout={tree_kb:.1f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
