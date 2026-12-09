"""PoE1 passive sprite rectangles from the local Path of Building tree data."""

from __future__ import annotations

import re
from pathlib import Path
from struct import unpack
from typing import Any
from urllib.parse import urlsplit

from lupa import LuaRuntime, lua_type


def _last_zoom(value: Any) -> Any:
    return value[len(value)] if lua_type(value) == "table" else value


def _png_rect(path: Path) -> dict[str, Any]:
    with path.open("rb") as image:
        header = image.read(24)
    if len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
        raise ValueError(f"invalid PoE1 tree asset PNG: {path}")
    width, height = unpack(">II", header[16:])
    return {"sheet": path.name, "x": 0, "y": 0, "w": width, "h": height}


def read_poe1(
    data_dir: Path, version: str
) -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, Path]]:
    """Read native sprite groups and locally available sheets under PoB's TreeData."""
    if re.fullmatch(r"[0-9]+_[0-9]+(?:_ruthless)?(?:_alternate)?", version) is None:
        raise ValueError(f"invalid PoE1 passive tree version: {version!r}")
    version_dir = data_dir / version
    lua = LuaRuntime(register_eval=False, register_builtins=False)
    # Only generated Lua tables from the trusted checkout are loaded. Limit them to
    # source text and an empty environment, without the Lua I/O or Python libraries.
    load = lua.eval(
        'function(source, name) return assert(load(source, name, "t", {}))() end'
    )

    def read_table(path: Path) -> Any:
        return load(path.read_text(encoding="utf-8-sig"), f"@{path}")

    categories: dict[str, dict[str, dict[str, Any]]] = {}
    sheets: dict[str, Path] = {}

    def add_atlas(category: str, atlas: Any, directory: Path) -> None:
        filename = Path(urlsplit(atlas["filename"]).path).name
        path = directory / filename
        if not path.is_file() or path.suffix.lower() not in (".png", ".jpg", ".webp"):
            # Some upstream manifests refer to PNGs that only exist on the CDN.
            return
        sprites = categories.setdefault(category, {})
        sheets[filename] = path
        for key, coords in atlas["coords"].items():
            rect = {
                axis: int(_last_zoom(coords[axis])) for axis in ("x", "y", "w", "h")
            }
            sprites[key] = {"sheet": filename, **rect}

    separate_sprites = version_dir / "sprites.lua"
    tree = read_table(
        separate_sprites if separate_sprites.is_file() else version_dir / "tree.lua"
    )
    major, minor, *_ = version.split("_")
    named_zoom = (int(major), int(minor)) >= (3, 19)
    for category, data in (tree["skillSprites"] or tree["sprites"]).items():
        # Mirror the native sprite sheet resolution choice for archived and current trees.
        if data["coords"] is not None:
            atlas = data
        elif named_zoom:
            atlas = data[0.3835] or data[1]
        else:
            atlas = data[len(data)]
        add_atlas(category, atlas, version_dir)

    # Native standalone art is looked up by logical name, independently of a CDN URL.
    # Older tree versions rely on these shared frames and class-start images.
    assets = tree["assets"]
    default_assets = data_dir / "3_19" / "Assets.lua"
    if assets is None and default_assets.is_file():
        assets = read_table(default_assets)["assets"]
    if assets is not None:
        standalone = categories.setdefault("assets", {})
        for key in assets:
            filename = f"{key}.png"
            if Path(filename).name != filename or filename in sheets:
                continue
            path = data_dir / filename
            if not path.is_file():
                path = version_dir / filename
            if path.is_file():
                standalone[key] = _png_rect(path)
                sheets[filename] = path

    legion_dir = data_dir / "legion"
    legion_sprites = legion_dir / "tree-legion.lua"
    if legion_sprites.is_file():
        for category, data in read_table(legion_sprites).items():
            # Timeless Jewel transformations share the base icon groups. The native
            # replacement frames instead span multiple sheets in treeAssets.
            atlases = data.values() if category == "treeAssets" else (data[len(data)],)
            for atlas in atlases:
                add_atlas(category, atlas, legion_dir)

    return categories, sheets
