"""Resolve locally installed passive-tree artwork to browser sprite sheets."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
from shutil import copyfile
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Any

from lupa import LuaError
from zstandard import ZstdError

from pob_ai.engine import default_repo_root, resolve_repo_root
from pob_ai.games import GameId

from ._dds_sprite import (
    sheet_dimensions,
    slice_origin,
    write_sprite_sheet,
    write_sprite_slice,
)
from ._tree_assets_poe1 import read_poe1
from ._tree_data_lua import read_tree_table


class TreeAssetError(Exception):
    """An installed atlas or its metadata could not be read."""


class TreeAssetVersionChanged(TreeAssetError):
    """Reload the manifest before loading a sheet that has changed on disk."""


_Rect = dict[str, Any]
_States = dict[str, _Rect]
_SpriteMap = dict[str, _States]
_IMAGE_SUFFIXES = {".png", ".jpg", ".webp"}
_VERSION = re.compile(r"[0-9]+_[0-9]+(?:_[a-z]+)*")
_DDS_SIZE = re.compile(r"_(\d+)_(\d+)_(?:BC[17]|RGBA)\.dds\.zst$")
_FRAME_STATES = {"alloc": "alloc", "unalloc": "unalloc", "path": "canAlloc"}
_FRAMES = {
    "Normal": ("PSSkillFrameActive", "PSSkillFrame", "PSSkillFrameHighlighted"),
    "Notable": (
        "NotableFrameAllocated",
        "NotableFrameUnallocated",
        "NotableFrameCanAllocate",
    ),
    "Keystone": (
        "KeystoneFrameAllocated",
        "KeystoneFrameUnallocated",
        "KeystoneFrameCanAllocate",
    ),
    "Socket": ("JewelFrameAllocated", "JewelFrameUnallocated", "JewelFrameCanAllocate"),
}
_CONVERSION_LOCK = Lock()
_MANIFEST_LOCK = Lock()
_MANIFEST_BUILD_LOCKS = {"poe1": Lock(), "poe2": Lock()}
_MAX_MANIFESTS = 16
_CONVERSION_VERSION = 1


def _file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class _SheetSource:
    path: Path
    slice_index: int | None = None


@dataclass(frozen=True)
class _TreeSprites:
    manifest: dict[str, Any]
    sources: dict[str, _SheetSource]
    stamps: dict[Path, str]


_MANIFESTS: OrderedDict[tuple[GameId, str, Path], _TreeSprites] = OrderedDict()


def _frame(assets: dict[str, _Rect], names: tuple[str, ...]) -> _States:
    return {
        state: assets[name]
        for state, name in zip(("alloc", "unalloc", "canAlloc"), names)
        if name in assets
    }


_POE1_BACKGROUNDS = (
    "Background2",
    "Background1",
    "BackgroundStr",
    "BackgroundDex",
    "BackgroundInt",
    "BackgroundStrDex",
    "BackgroundStrInt",
    "BackgroundDexInt",
)
_POE1_GROUP_BACKGROUNDS = (
    "PSGroupBackground1",
    "PSGroupBackground2",
    "PSGroupBackground3",
    "GroupBackgroundSmallAlt",
    "GroupBackgroundMediumAlt",
    "GroupBackgroundLargeHalfAlt",
)
_POE2_CENTER_BACKGROUNDS = ("BGTree", "BGTreeActive")
# PoE2 1.0 웹 익스포트(frame.webp)의 임시 PoE1 주얼 소켓(76x76)을 원본 PoE2 원형 소켓 아트워크로 보완한다.
_POE2_WEB_PLACEHOLDER_SOCKET_MAX_WIDTH = 80
_POE2_SOCKET_FALLBACK_OVERLAYS: dict[str, dict[str, str]] = {
    "Socket": {
        "alloc": "JewelFrameAllocated",
        "unalloc": "JewelFrameUnallocated",
        "path": "JewelFrameCanAllocate",
    },
    "SinisterSocket": {
        "alloc": "art/textures/interface/2d/2dart/uiimages/ingame/delirium/voicesjewel/voicesjewelframe.dds",
        "unalloc": "art/textures/interface/2d/2dart/uiimages/ingame/delirium/voicesjewel/voicesjewelframe.dds",
        "path": "art/textures/interface/2d/2dart/uiimages/ingame/delirium/voicesjewel/voicesjewelframe.dds",
    },
    "DeliriumSocket": {
        "alloc": "art/textures/interface/2d/2dart/uiimages/ingame/deliriumpassiveskillscreenjewelsocketactive.dds",
        "unalloc": "art/textures/interface/2d/2dart/uiimages/ingame/deliriumpassiveskillscreenjewelsocketnormal.dds",
        "path": "art/textures/interface/2d/2dart/uiimages/ingame/deliriumpassiveskillscreenjewelsocketcanallocate.dds",
    },
    "LichSocket": {
        "alloc": "art/textures/interface/2d/2dart/uiimages/ingame/lichpassiveskillscreenjewelsocketactive.dds",
        "unalloc": "art/textures/interface/2d/2dart/uiimages/ingame/lichpassiveskillscreenjewelsocketnormal.dds",
        "path": "art/textures/interface/2d/2dart/uiimages/ingame/lichpassiveskillscreenjewelsocketcanallocate.dds",
    },
    "AbyssLichSocket": {
        "alloc": "art/textures/interface/2d/2dart/uiimages/ingame/abyss/abysslichpassiveskillscreenjewelsocketactive.dds",
        "unalloc": "art/textures/interface/2d/2dart/uiimages/ingame/abyss/abysslichpassiveskillscreenjewelsocketnormal.dds",
        "path": "art/textures/interface/2d/2dart/uiimages/ingame/abyss/abysslichpassiveskillscreenjewelsocketcanallocate.dds",
    },
}
_POE2_SOCKET_FALLBACK_NAMES: frozenset[str] = frozenset(
    name
    for overlay in _POE2_SOCKET_FALLBACK_OVERLAYS.values()
    for name in overlay.values()
)


def _poe1(
    directory: Path, version: str
) -> tuple[
    _SpriteMap,
    _SpriteMap,
    dict[str, _Rect],
    dict[str, _Rect],
    dict[str, _Rect],
    dict[str, _SheetSource],
]:
    categories, sources = read_poe1(directory.parent, version)
    icons: _SpriteMap = {}
    for kind in ("normal", "notable", "keystone"):
        for category, state in (
            (kind + "Active", "active"),
            (kind + "Inactive", "inactive"),
        ):
            for name, rect in categories.get(category, {}).items():
                icons.setdefault(f"{kind}:{name}", {})[state] = rect
                icons.setdefault(name, {}).setdefault(state, rect)
    for category, states in (
        ("mastery", ("active", "inactive")),
        ("masteryActiveSelected", ("active", "selected")),
        ("masteryInactive", ("inactive",)),
        ("masteryConnected", ("connected",)),
        ("masteryActiveEffect", ("active",)),
        ("tattooActiveEffect", ("active",)),
    ):
        for name, rect in categories.get(category, {}).items():
            icons.setdefault(name, {}).update(dict.fromkeys(states, rect))

    assets = {
        **categories.get("assets", {}),
        **categories.get("treeAssets", {}),
        **categories.get("groupBackground", {}),
        **categories.get("frame", {}),
        **categories.get("startNode", {}),
        **categories.get("ascendancy", {}),
    }
    frames = {key: _frame(assets, names) for key, names in _FRAMES.items()}
    for key, stem in (
        ("BlightNotable", "BlightNotableFrame"),
        ("BlightedNotable", "BlightedNotableFrame"),
        ("AbyssNotable", "AbyssNotableFrame"),
        ("AbyssKeystone", "AbyssKeystoneFrame"),
        ("AbyssAscendancy", "AbyssAscendancyFrame"),
        ("AzmeriSocket", "AzmeriJewelFrame"),
    ):
        frames[key] = _frame(
            assets,
            tuple(
                stem + state for state in ("Allocated", "Unallocated", "CanAllocate")
            ),
        )
    for prefix in ("", "Azmeri"):
        frames[prefix + "SocketAlt"] = _frame(
            assets,
            tuple(
                prefix + "JewelSocketAlt" + state
                for state in ("Active", "Normal", "CanAllocate")
            ),
        )
    for key, size in (("AscendNormal", "Small"), ("AscendNotable", "Large")):
        names = tuple(
            f"AscendancyFrame{size}{state}"
            for state in ("Allocated", "Normal", "CanAllocate")
        )
        frames[key] = _frame(assets, names) or _frame(
            assets, tuple("PassiveSkillScreen" + name for name in names)
        )
        for category, coords in categories.items():
            if category.endswith("Bloodline"):
                label = category.removesuffix("Bloodline")
                if frame := _frame(coords, names):
                    frames[f"{key}:{label[0].upper() + label[1:]}"] = frame
    for category, coords in categories.items():
        if category.endswith("Bloodline") and (
            middle := coords.get("AscendancyMiddle")
        ):
            label = category.removesuffix("Bloodline")
            frames[f"AscendClassStart:{label[0].upper() + label[1:]}"] = {
                "alloc": middle,
                "unalloc": middle,
            }
    if middle := assets.get("AscendancyMiddle") or assets.get(
        "PassiveSkillScreenAscendancyMiddle"
    ):
        frames["AscendClassStart"] = {"alloc": middle, "unalloc": middle}
    if inactive := assets.get("PSStartNodeBackgroundInactive"):
        frames["ClassStart"] = {"unalloc": inactive}
        for name, rect in assets.items():
            if name.startswith("center"):
                frames[f"ClassStart:{name}"] = {"alloc": rect, "unalloc": inactive}
    portrait_categories = (
        "ascendancy",
        "ascendancyBackground",
        "azmeriBackground",
        *(key for key in categories if key.endswith("Bloodline")),
        "assets",
    )
    portraits: dict[str, _Rect] = {}
    for category in portrait_categories:
        for name, rect in categories.get(category, {}).items():
            if name.startswith("Classes"):
                portraits.setdefault(name, rect)

    # 패시브 트리 배경 타일 · 직업 섹터 문양 · 그룹 원형 메달리온 아트워크
    backgrounds: dict[str, _Rect] = {}
    standalone_assets = categories.get("assets", {})
    bg_atlas = categories.get("background", {})
    group_atlas = categories.get("groupBackground", {})
    for name in _POE1_BACKGROUNDS:
        # 독립 PNG(256x256 등 고해상도)를 우선 사용하고 없으면 스프라이트 아틀라스에서 조회
        if bg_rect := standalone_assets.get(name) or bg_atlas.get(name):
            backgrounds[name] = bg_rect
    for name in _POE1_GROUP_BACKGROUNDS:
        if bg_rect := group_atlas.get(name) or standalone_assets.get(name):
            backgrounds[name] = bg_rect

    oils: dict[str, _Rect] = dict(categories.get("oils", {}))
    return (
        icons,
        frames,
        portraits,
        backgrounds,
        oils,
        {name: _SheetSource(path) for name, path in sources.items()},
    )


def _version_sort_key(path: Path) -> tuple[int, ...]:
    parts = [int(token) for token in path.name.split("_") if token.isdigit()]
    return tuple(parts)


def _find_poe2_fallback_oils(
    directory: Path,
) -> tuple[Path, Path, str] | None:
    """현재 PoE2 트리 버전에 oils DDS 시트가 없으면 형제 최신 버전의 시트와 메타 파일을 찾는다."""
    parent = directory.parent
    if not parent.is_dir():
        return None
    candidates = [
        d for d in parent.iterdir() if d.is_dir() and d != directory and _VERSION.fullmatch(d.name)
    ]
    candidates.sort(key=_version_sort_key, reverse=True)
    for sibling in candidates:
        for dds in sorted(sibling.glob("oils_*_RGBA.dds.zst")):
            meta = sibling / "tree.json"
            if not meta.is_file():
                meta = sibling / "tree.lua"
            if meta.is_file():
                return dds, meta, dds.name
    return None


def _read_poe2_oils_coords(meta_path: Path, dds_name: str) -> dict[str, int] | None:
    """PoE2 tree.json 또는 tree.lua에서 oils 스프라이트 슬라이스 인덱스 맵을 추출한다."""
    if meta_path.suffix == ".json":
        parsed = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        coords = (parsed.get("ddsCoords") or {}).get(dds_name)
        if isinstance(coords, dict):
            return {str(k): int(v) for k, v in coords.items() if isinstance(v, int)}
        return None
    # tree.lua 전체를 Lua로 다시 파싱하지 않고 oils 테이블 블록만 빠르게 추출한다.
    text = meta_path.read_text(encoding="utf-8", errors="ignore")
    marker = f'["{dds_name}"]={{'
    pos = text.find(marker)
    if pos < 0:
        return None
    end = text.find("}", pos + len(marker))
    if end < 0:
        return None
    block = text[pos + len(marker) : end]
    coords: dict[str, int] = {}
    for m in re.finditer(r"([A-Za-z0-9_]+)\s*=\s*(\d+)", block):
        coords[m.group(1)] = int(m.group(2))
    return coords or None


def _needs_poe2_jewel_socket_fallback(data: dict[str, Any]) -> bool:
    """PoE2 웹 익스포트(frame.webp)가 PoE1 플레이스홀더 주얼 프레임(<=80px)을 쓰는지 판별한다."""
    sprite_coords = data.get("spriteCoords")
    if not sprite_coords:
        return False
    # tree.lua 경로에서는 spriteCoords가 lupa LuaTable이므로 [] 인덱싱으로 접근한다.
    frame_coords = sprite_coords["frame.webp"] if "frame.webp" in sprite_coords else None
    if not frame_coords:
        return False
    jewel_alloc = (
        frame_coords["JewelFrameAllocated"]
        if "JewelFrameAllocated" in frame_coords
        else None
    )
    if not jewel_alloc or "w" not in jewel_alloc:
        return False
    return int(jewel_alloc["w"]) <= _POE2_WEB_PLACEHOLDER_SOCKET_MAX_WIDTH


def _read_poe2_dds_coords_map(meta_path: Path) -> dict[str, dict[str, Any]]:
    """PoE2 형제 버전의 tree.json/tree.lua에서 ddsCoords 매핑을 읽어 반환한다."""
    if meta_path.suffix == ".json":
        parsed = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        raw = parsed.get("ddsCoords")
        return raw if isinstance(raw, dict) else {}
    tree = read_tree_table(meta_path)
    raw = tree["ddsCoords"] if "ddsCoords" in tree else None
    if not raw:
        return {}
    return {
        str(sheet_name): {
            str(asset): (
                int(pos) if isinstance(pos, int) else [int(v) for v in pos.values()]
            )
            for asset, pos in coords.items()
        }
        for sheet_name, coords in raw.items()
    }


def _find_poe2_fallback_jewel_sockets(
    directory: Path,
) -> list[tuple[Path, str, dict[str, Any]]]:
    """형제 최신 PoE2 트리 버전에서 원본 원형 주얼 소켓 DDS 시트와 좌표를 찾는다."""
    parent = directory.parent
    if not parent.is_dir():
        return []
    candidates = [
        d
        for d in parent.iterdir()
        if d.is_dir() and d != directory and _VERSION.fullmatch(d.name)
    ]
    candidates.sort(key=_version_sort_key, reverse=True)
    for sibling in candidates:
        dds_files = sorted(sibling.glob("group-background_*_BC7.dds.zst"))
        if not dds_files:
            continue
        meta = sibling / "tree.json"
        if not meta.is_file():
            meta = sibling / "tree.lua"
        if not meta.is_file():
            continue
        dds_coords = _read_poe2_dds_coords_map(meta)
        matched: list[tuple[Path, str, dict[str, Any]]] = []
        has_primary_socket = False
        for dds_path in dds_files:
            coords = dds_coords.get(dds_path.name)
            if not isinstance(coords, dict):
                continue
            if _POE2_SOCKET_FALLBACK_NAMES.intersection(coords):
                matched.append((dds_path, dds_path.name, coords))
                if "JewelFrameAllocated" in coords:
                    has_primary_socket = True
        if has_primary_socket and matched:
            return matched
    return []


def _poe2_art_data(directory: Path) -> dict[str, Any]:
    if (metadata := directory / "tree.json").is_file():
        return json.loads(metadata.read_text(encoding="utf-8-sig"))
    tree = read_tree_table(directory / "tree.lua")
    # Project only artwork metadata. Node stats and connection tables are owned by the engine.
    return {
        "nodeOverlay": {k: dict(v.items()) for k, v in tree.nodeOverlay.items()},
        "nodes": {
            k: {"nodeOverlay": dict(n.nodeOverlay.items())}
            for k, n in tree.nodes.items()
            if n.nodeOverlay is not None
        },
        "classes": [
            {
                "background": c.background,
                "ascendancies": [
                    {"background": a.background} for a in c.ascendancies.values()
                ],
            }
            for c in tree.classes.values()
        ],
        "groups": [
            {"background": dict(g.background.items())}
            for g in tree.groups.values()
            if g.background is not None
        ],
        "spriteCoords": tree.spriteCoords,
    }


def _poe2(
    directory: Path,
) -> tuple[
    _SpriteMap,
    _SpriteMap,
    dict[str, _Rect],
    dict[str, _Rect],
    dict[str, _Rect],
    dict[str, _SheetSource],
]:
    data = _poe2_art_data(directory)
    overlays = data.get("nodeOverlay") or {
        key: dict(zip(("alloc", "unalloc", "path"), names))
        for key, names in _FRAMES.items()
    }
    overlays = dict(overlays)
    for node in data["nodes"].values():
        if patch := node.get("nodeOverlay"):
            overlays[patch["alloc"]] = patch
    overlays.update(
        ClassStart={"unalloc": "PSStartNodeBackgroundInactive"},
        AscendClassStart=dict.fromkeys(("alloc", "unalloc"), "AscendancyMiddle"),
        AzmeriAscendClassStart=dict.fromkeys(
            ("alloc", "unalloc"), "AzmeriAscendancyMiddle"
        ),
    )
    overlay_names = {name for states in overlays.values() for name in states.values()}
    portrait_names = {
        bg["image"]
        for character in data["classes"]
        for entry in (character, *character["ascendancies"])
        if (bg := entry.get("background")) is not None
    }
    # PoE2 중앙 나침반 링(BGTree/BGTreeActive) 및 향후 그룹 배경 아트워크를 자동 수집
    slice_background_names = set(_POE2_CENTER_BACKGROUNDS)
    group_background_names: set[str] = {
        "PSGroupBackground1",
        "PSGroupBackground2",
        "PSGroupBackground3",
    }
    raw_groups = data.get("groups") or []
    group_iter = raw_groups.values() if isinstance(raw_groups, dict) else raw_groups
    for grp in group_iter:
        if isinstance(grp, dict) and isinstance(grp.get("background"), dict):
            img_name = grp["background"].get("image")
            if isinstance(img_name, str) and img_name:
                group_background_names.add(img_name)

    icons: _SpriteMap = {}
    assets: dict[str, _Rect] = {}
    portraits: dict[str, _Rect] = {}
    backgrounds: dict[str, _Rect] = {}
    oils: dict[str, _Rect] = {}
    sources: dict[str, _SheetSource] = {}
    if sprites := data.get("spriteCoords"):
        for filename, coords in sprites.items():
            if not re.fullmatch(r"[\w.-]+\.webp", filename):
                raise TreeAssetError(f"invalid native WebP sheet name {filename!r}")
            path = directory / filename
            if not path.is_file():
                raise TreeAssetError(
                    f"missing native asset sheet {filename} for {directory.name}"
                )
            sources[filename] = _SheetSource(path)
            for asset, position in coords.items():
                rect = {
                    "sheet": filename,
                    **{k: int(position[k]) for k in ("x", "y", "w", "h")},
                }
                if asset in overlay_names:
                    assets[asset] = rect
                if asset in portrait_names:
                    portraits[asset] = rect
                if (
                    asset in slice_background_names
                    or asset in group_background_names
                    or asset == "Background2"
                ):
                    backgrounds[asset] = rect
                if filename in ("skills.webp", "mastery-effect-active.webp"):
                    # These native atlases supply identical artwork for both allocation states.
                    icons[asset] = dict.fromkeys(("active", "inactive"), rect)
    sheets = data.get("ddsCoords", {})
    for filename, coords in sheets.items():
        sheet_portraits = portrait_names.intersection(coords)
        sheet_slice_bgs = slice_background_names.intersection(coords)
        sheet_group_bgs = group_background_names.intersection(coords)
        mode = (
            "inactive"
            if filename.startswith("skills-disabled_")
            else "active"
            if filename.startswith("skills_")
            else "both"
            if (
                filename.startswith("mastery-active-effect_")
                or (
                    filename.startswith("legion_") and filename.endswith("_BC1.dds.zst")
                )
            )
            else None
        )
        is_oils = filename.startswith("oils_") and filename.endswith("_RGBA.dds.zst")
        match = _DDS_SIZE.search(filename)
        if not match or (
            mode is None
            and not is_oils
            and not sheet_portraits
            and not sheet_slice_bgs
            and not sheet_group_bgs
            and not overlay_names.intersection(coords)
        ):
            continue
        width, height = map(int, match.groups())
        source = directory / filename
        if not source.is_file():
            raise TreeAssetError(
                f"missing native asset sheet {filename} for {directory.name}"
            )

        if is_oils:
            oil_sheet_name = filename.removesuffix(".dds.zst") + ".png"
            slice_indices = [
                int(pos) if isinstance(pos, int) else int(pos[4])
                for pos in coords.values()
            ]
            if slice_indices:
                sheet_w, sheet_h = sheet_dimensions(width, height, max(slice_indices))
                sources[oil_sheet_name] = _SheetSource(source)
                for asset, position in coords.items():
                    idx = int(position) if isinstance(position, int) else int(position[4])
                    left, top = slice_origin(width, height, idx)
                    oils[str(asset)] = {
                        "sheet": oil_sheet_name,
                        "x": left,
                        "y": top,
                        "w": width,
                        "h": height,
                        "sheetW": sheet_w,
                        "sheetH": sheet_h,
                    }
            continue

        if sheet_portraits or sheet_slice_bgs:
            stem = filename.removesuffix(".dds.zst")
            for asset in sorted(sheet_portraits | sheet_slice_bgs):
                position = coords[asset]
                x, y, w, h, index = (
                    (0, 0, width, height, position)
                    if isinstance(position, int)
                    else position
                )
                name = f"{stem}-{index}.webp"
                sources[name] = _SheetSource(source, slice_index=index)
                rect = {"sheet": name, "x": x, "y": y, "w": w, "h": h}
                if asset in sheet_portraits:
                    portraits[asset] = rect
                if asset in sheet_slice_bgs:
                    backgrounds[asset] = rect
            if (
                mode is None
                and not sheet_group_bgs
                and not overlay_names.intersection(coords)
            ):
                continue

        if mode == "inactive":
            active_name = filename.replace("skills-disabled_", "skills_", 1)
            active = directory / active_name
            if (
                sheets.get(active_name) == coords
                and source.read_bytes() == active.read_bytes()
            ):
                filename = active_name
                source = active
        name = filename.removesuffix(".dds.zst") + ".png"
        sources[name] = _SheetSource(source)
        for asset, position in coords.items():
            if (
                mode is None
                and asset not in overlay_names
                and asset not in sheet_group_bgs
            ):
                continue
            x, y, w, h, index = (
                (0, 0, width, height, position)
                if isinstance(position, int)
                else position
            )
            left, top = slice_origin(width, height, index)
            rect = {"sheet": name, "x": left + x, "y": top + y, "w": w, "h": h}
            if asset in overlay_names:
                assets[asset] = rect
            if asset in sheet_group_bgs:
                backgrounds[asset] = rect
            if mode == "both":
                for state in ("active", "inactive"):
                    icons.setdefault(asset, {}).setdefault(state, rect)
            elif mode:
                icons.setdefault(asset, {})[mode] = rect
    # PoE2 1.0처럼 최신 트리 폴더에 oils DDS가 아직 없으면 형제 최신 버전(예: 0_5)의 oils 시트를 폴백 사용한다.
    if not oils and (fallback := _find_poe2_fallback_oils(directory)) is not None:
        dds_path, meta_path, dds_name = fallback
        match = _DDS_SIZE.search(dds_name)
        oil_coords = _read_poe2_oils_coords(meta_path, dds_name) if match else None
        if match and oil_coords:
            width, height = map(int, match.groups())
            oil_sheet_name = dds_name.removesuffix(".dds.zst") + ".png"
            sheet_w, sheet_h = sheet_dimensions(width, height, max(oil_coords.values()))
            sources[oil_sheet_name] = _SheetSource(dds_path)
            for asset, idx in oil_coords.items():
                left, top = slice_origin(width, height, idx)
                oils[asset] = {
                    "sheet": oil_sheet_name,
                    "x": left,
                    "y": top,
                    "w": width,
                    "h": height,
                    "sheetW": sheet_w,
                    "sheetH": sheet_h,
                }
    frames = {
        key: {
            browser_state: assets[native_name]
            for native_state, browser_state in _FRAME_STATES.items()
            if (native_name := overlay.get(native_state)) in assets
        }
        for key, overlay in overlays.items()
    }
    # PoE2 1.0 웹 익스포트(frame.webp)의 임시 PoE1 주얼 프레임을 형제 GGPK 버전의 원본 PoE2 원형 소켓으로 치환한다.
    if _needs_poe2_jewel_socket_fallback(data):
        socket_assets: dict[str, _Rect] = {}
        for dds_path, dds_name, coords in _find_poe2_fallback_jewel_sockets(directory):
            match = _DDS_SIZE.search(dds_name)
            if not match:
                continue
            width, height = map(int, match.groups())
            stem = dds_name.removesuffix(".dds.zst")
            matched_assets = sorted(_POE2_SOCKET_FALLBACK_NAMES.intersection(coords))
            if len(matched_assets) == 1:
                asset = matched_assets[0]
                position = coords[asset]
                x, y, w, h, index = (
                    (0, 0, width, height, position)
                    if isinstance(position, int)
                    else position
                )
                sheet_name = f"{stem}-{index}.webp"
                sources[sheet_name] = _SheetSource(dds_path, slice_index=index)
                socket_assets[asset] = {
                    "sheet": sheet_name,
                    "x": int(x),
                    "y": int(y),
                    "w": int(w),
                    "h": int(h),
                }
            elif matched_assets:
                sheet_name = f"{stem}.webp"
                sources[sheet_name] = _SheetSource(dds_path)
                for asset in matched_assets:
                    position = coords[asset]
                    x, y, w, h, index = (
                        (0, 0, width, height, position)
                        if isinstance(position, int)
                        else position
                    )
                    left, top = slice_origin(width, height, int(index))
                    socket_assets[asset] = {
                        "sheet": sheet_name,
                        "x": left + int(x),
                        "y": top + int(y),
                        "w": int(w),
                        "h": int(h),
                    }
        for frame_key, overlay in _POE2_SOCKET_FALLBACK_OVERLAYS.items():
            resolved = {
                browser_state: socket_assets[native_name]
                for native_state, browser_state in _FRAME_STATES.items()
                if (native_name := overlay.get(native_state)) in socket_assets
            }
            if resolved:
                frames[frame_key] = resolved
        # 형제 트리 버전이 없는 격리 환경에서도 특수 소켓 frameKey가 항상 유효한 엔트리를 가리키도록 보장한다.
        blighted_fallback = frames.get("BlightedNotableFrameAllocated") or frames.get(
            "Socket", {}
        )
        alt_fallback = frames.get("JewelSocketAltActive") or frames.get("Socket", {})
        if blighted_fallback:
            frames.setdefault("SinisterSocket", blighted_fallback)
            frames.setdefault("DeliriumSocket", blighted_fallback)
        if alt_fallback:
            frames.setdefault("LichSocket", alt_fallback)
            frames.setdefault("AbyssLichSocket", alt_fallback)
    return icons, frames, portraits, backgrounds, oils, sources


def _tree_directory(game: GameId, tree_version: str) -> Path:
    if game not in ("poe1", "poe2") or not _VERSION.fullmatch(tree_version):
        raise FileNotFoundError("unknown passive tree version")
    directory = resolve_repo_root(game=game) / "src" / "TreeData" / tree_version
    if not directory.is_dir():
        raise FileNotFoundError(f"no installed {game} passive tree {tree_version}")
    return directory


def _input_stamps(game: GameId, directory: Path) -> dict[Path, str]:
    if game == "poe2":
        # Include both source sheets when active and inactive images share a file.
        metadata = directory / "tree.json"
        paths = [
            metadata if metadata.is_file() else directory / "tree.lua",
            *directory.glob("*.dds.zst"),
            *directory.glob("*.webp"),
        ]
        # 현재 버전에 oils 시트가 없을 때 폴백 사용하는 형제 버전 oils 시트도 변경 감지·토큰 대상에 포함한다.
        if not any(directory.glob("oils_*_RGBA.dds.zst")):
            if (fallback := _find_poe2_fallback_oils(directory)) is not None:
                paths.append(fallback[0])
        # 웹 익스포트(frame.webp) 트리에서 폴백 사용하는 형제 버전 원형 주얼 소켓 DDS도 변경 감지·토큰 대상에 포함한다.
        if (directory / "frame.webp").is_file():
            for dds_path, _, _ in _find_poe2_fallback_jewel_sockets(directory):
                paths.append(dds_path)
    else:
        data_dir = directory.parent
        paths = [
            path
            for folder in (directory, data_dir, data_dir / "legion")
            if folder.is_dir()
            for path in folder.iterdir()
            if path.suffix.lower() in _IMAGE_SUFFIXES
            or path.name in ("sprites.lua", "tree.lua", "tree-legion.lua")
        ]
        if (defaults := data_dir / "3_19" / "Assets.lua").is_file():
            paths.append(defaults)
    # Upstream archives can preserve time and length when replacing assets.
    return {path: _file_digest(path) for path in paths if path.is_file()}


def _sheet_token(source: _SheetSource, stamp: str) -> str:
    identity = (_CONVERSION_VERSION, source.path.name, source.slice_index, stamp)
    return sha256(repr(identity).encode()).hexdigest()


def _build_tree_sprites(
    game: GameId, tree_version: str, directory: Path, stamps: dict[Path, str]
) -> _TreeSprites:
    icons, frames, portraits, backgrounds, oils, sources = (
        _poe2(directory) if game == "poe2" else _poe1(directory, tree_version)
    )
    frames = {key: states for key, states in frames.items() if states}
    sheets = sorted(
        {rect["sheet"] for rect in portraits.values()}
        | {rect["sheet"] for rect in backgrounds.values()}
        | {rect["sheet"] for rect in oils.values()}
        | {
            rect["sheet"]
            for states in (*icons.values(), *frames.values())
            for rect in states.values()
        }
    )
    if not sheets:
        raise FileNotFoundError(f"no installed sprites for {game} {tree_version}")
    return _TreeSprites(
        {
            "game": game,
            "treeVersion": tree_version,
            "sheets": {name: name for name in sheets},
            "sheetVersions": {
                name: _sheet_token(sources[name], stamps[sources[name].path])
                for name in sheets
            },
            "icons": icons,
            "frames": frames,
            "ascendancies": portraits,
            "backgrounds": backgrounds,
            "oils": oils,
        },
        {name: sources[name] for name in sheets},
        stamps,
    )


def _tree_sprites(game: GameId, tree_version: str, directory: Path) -> _TreeSprites:
    key = (game, tree_version, directory)
    # Only the release container declares its installed trees immutable. Writable
    # checkouts must detect replacements even when a file keeps its size and mtime.
    immutable = os.environ.get("POB_IMMUTABLE_TREE_ASSETS") == "1"

    def cached() -> _TreeSprites | None:
        with _MANIFEST_LOCK:
            current = _MANIFESTS.get(key)
            if current is not None:
                _MANIFESTS.move_to_end(key)
            return current

    if immutable and (current := cached()) is not None:
        return current
    try:
        with _MANIFEST_BUILD_LOCKS[game]:
            current = cached()
            if immutable and current is not None:
                return current
            stamps = _input_stamps(game, directory)
            if current is not None and current.stamps == stamps:
                return current
            current = _build_tree_sprites(game, tree_version, directory, stamps)
            if not immutable and _input_stamps(game, directory) != stamps:
                raise TreeAssetVersionChanged(
                    "passive tree artwork changed while reading its manifest"
                )
            with _MANIFEST_LOCK:
                _MANIFESTS[key] = current
                _MANIFESTS.move_to_end(key)
                if len(_MANIFESTS) > _MAX_MANIFESTS:
                    _MANIFESTS.popitem(last=False)
            return current
    except (KeyError, ValueError, TypeError, OSError, LuaError) as exc:
        raise TreeAssetError(
            f"cannot read assets for {game} {tree_version}: {exc}"
        ) from exc


def get_tree_asset_manifest(game: GameId, tree_version: str) -> dict[str, Any]:
    """Look up native artwork rectangles in browser image pixel coordinates."""
    return _tree_sprites(
        game, tree_version, _tree_directory(game, tree_version)
    ).manifest


def _copy_snapshot(source: Path, target: Path, stamp: str) -> None:
    copyfile(source, target)
    if _file_digest(target) != stamp:
        raise TreeAssetVersionChanged(f"sprite source {source.name!r} was updated")


def _dds_snapshot(source: Path, stamp: str, cache: Path) -> Path:
    # Portrait slices reference a common compressed array. Keep one verified
    # snapshot of that array so all conversions use exactly the manifest input.
    snapshot = cache / "sources" / stamp / source.name
    if not snapshot.is_file():
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=snapshot.parent) as work:
            candidate = Path(work) / source.name
            _copy_snapshot(source, candidate, stamp)
            try:
                candidate.replace(snapshot)
            except PermissionError:
                # Another server may have published and opened this same digest.
                if not snapshot.is_file():
                    raise
    return snapshot


def get_tree_asset_sheet(
    game: GameId, tree_version: str, name: str, *, version_token: str | None = None
) -> Path:
    """Serve only manifest members, keeping versioned responses immutable."""
    directory = _tree_directory(game, tree_version)
    current = None
    if version_token is not None:
        # An eager load validates only its own source. The manifest request has
        # already checked the whole tree and all the sources named by it.
        with _MANIFEST_LOCK:
            current = _MANIFESTS.get((game, tree_version, directory))
    if current is None:
        current = _tree_sprites(game, tree_version, directory)
    source = current.sources.get(name)
    if source is None:
        raise FileNotFoundError(f"unknown sprite sheet {name!r}")
    token = current.manifest["sheetVersions"][name]
    if version_token is not None and version_token != token:
        raise TreeAssetVersionChanged(f"sprite sheet {name!r} was updated")
    stamp = current.stamps[source.path]
    dds = source.path.name.endswith(".dds.zst")
    if not dds and version_token is None:
        return source.path

    cache = default_repo_root() / "pob_ai" / "out" / "web-sprites" / game / tree_version
    target = cache / token / name

    try:
        with _CONVERSION_LOCK:
            if not target.is_file():
                if dds:
                    snapshot = _dds_snapshot(source.path, stamp, cache)
                    if source.slice_index is None:
                        write_sprite_sheet(snapshot, target)
                    else:
                        write_sprite_slice(snapshot, target, source.slice_index)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with TemporaryDirectory(dir=target.parent) as work:
                        candidate = Path(work) / name
                        _copy_snapshot(source.path, candidate, stamp)
                        candidate.replace(target)
    except FileNotFoundError as exc:
        raise TreeAssetVersionChanged(f"sprite sheet {name!r} was removed") from exc
    except PermissionError as exc:
        # A concurrent cache writer can win while the completed response is already in use.
        if not target.is_file():
            raise TreeAssetError(f"cannot serve {source.path.name}: {exc}") from exc
    except (OSError, ValueError, ZstdError) as exc:
        raise TreeAssetError(f"cannot serve {source.path.name}: {exc}") from exc
    return target
