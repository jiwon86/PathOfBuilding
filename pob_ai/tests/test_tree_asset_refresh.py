"""Regression checks for artwork updates to an already loaded tree version."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
from shutil import copyfile
from threading import Barrier

import pytest

from pob_ai.engine import default_poe2_repo_root, default_repo_root
from pob_ai.web import tree_assets


def _replace_preserving_time(path: Path, data: bytes) -> None:
    before = path.stat()
    path.write_bytes(data)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def _temporary_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str
) -> Path:
    monkeypatch.setattr(tree_assets, "resolve_repo_root", lambda **_: tmp_path)
    monkeypatch.setattr(tree_assets, "default_repo_root", lambda: tmp_path)
    directory = tmp_path / "src" / "TreeData" / version
    directory.mkdir(parents=True)
    return directory


def test_poe1_same_size_and_date_replacements_refresh_manifest_and_sheet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = "3_30"
    original = default_repo_root() / "src" / "TreeData" / version
    directory = _temporary_tree(tmp_path, monkeypatch, version)
    for name in ("sprites.lua", "skills-3.jpg"):
        copyfile(original / name, directory / name)

    icon = "normal:Art/2DArt/SkillIcons/passives/2handeddamage.png"
    first = tree_assets.get_tree_asset_manifest("poe1", version)
    state = first["icons"][icon]["active"]
    name = state["sheet"]
    token = first["sheetVersions"][name]
    first_sheet = tree_assets.get_tree_asset_sheet(
        "poe1", version, name, version_token=token
    )
    original_bytes = first_sheet.read_bytes()

    sprites = directory / "sprites.lua"
    content = sprites.read_bytes()
    changed, matched = re.subn(
        rb'(2handeddamage\.png"\]\s*=\s*\{\s*\["x"\]\s*=\s*)0,',
        rb"\g<1>1,",
        content,
        count=1,
    )
    assert matched == 1 and len(changed) == len(content)
    _replace_preserving_time(sprites, changed)
    layout_only = tree_assets.get_tree_asset_manifest("poe1", version)
    assert layout_only["icons"][icon]["active"]["x"] == state["x"] + 1
    assert layout_only["sheetVersions"][name] == token

    source = directory / name
    replacement = (original / "skills-disabled-3.jpg").read_bytes()
    replacement = replacement.ljust(len(original_bytes), b"\0")
    assert replacement != original_bytes and len(replacement) == len(original_bytes)
    _replace_preserving_time(source, replacement)
    latest = tree_assets.get_tree_asset_manifest("poe1", version)
    fresh_token = latest["sheetVersions"][name]
    assert set(latest["sheetVersions"]) == set(latest["sheets"])
    assert fresh_token != token
    with pytest.raises(tree_assets.TreeAssetVersionChanged):
        tree_assets.get_tree_asset_sheet("poe1", version, name, version_token=token)
    fresh_sheet = tree_assets.get_tree_asset_sheet(
        "poe1", version, name, version_token=fresh_token
    )
    assert fresh_sheet.read_bytes() == replacement
    assert first_sheet.read_bytes() == original_bytes


def test_immutable_install_hashes_once_across_concurrent_manifests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = "3_30"
    original = default_repo_root() / "src" / "TreeData" / version
    directory = _temporary_tree(tmp_path, monkeypatch, version)
    for name in ("sprites.lua", "skills-3.jpg"):
        copyfile(original / name, directory / name)
    monkeypatch.setenv("POB_IMMUTABLE_TREE_ASSETS", "1")
    start = Barrier(8)

    def fetch(_: int) -> dict:
        start.wait(timeout=5)
        return tree_assets.get_tree_asset_manifest("poe1", version)

    hashed = []
    native_digest = tree_assets._file_digest

    def digest(path: Path) -> str:
        hashed.append(path.name)
        return native_digest(path)

    monkeypatch.setattr(tree_assets, "_file_digest", digest)
    with ThreadPoolExecutor(max_workers=8) as pool:
        manifests = list(pool.map(fetch, range(8)))
    assert all(m["sheetVersions"] == manifests[0]["sheetVersions"] for m in manifests)
    assert sorted(hashed) == ["skills-3.jpg", "sprites.lua"]
    hashed.clear()
    assert tree_assets.get_tree_asset_manifest("poe1", version)["sheets"]
    assert not hashed


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_poe2_older_source_date_does_not_reuse_conversion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = "0_5"
    native = default_poe2_repo_root() / "src" / "TreeData"
    directory = _temporary_tree(tmp_path, monkeypatch, version)
    dds = "skills_64_64_BC1.dds.zst"
    source = directory / dds
    copyfile(native / version / dds, source)
    data = json.loads((native / version / "tree.json").read_text(encoding="utf-8-sig"))
    data["ddsCoords"] = {dds: data["ddsCoords"][dds]}
    (directory / "tree.json").write_text(json.dumps(data), encoding="utf-8")

    manifest = tree_assets.get_tree_asset_manifest("poe2", version)
    name = next(iter(manifest["sheets"]))
    token = manifest["sheetVersions"][name]
    first = tree_assets.get_tree_asset_sheet("poe2", version, name, version_token=token)
    data_before = first.read_bytes()
    before = source.stat()
    copyfile(native / "0_4" / dds, source)
    os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns - 1_000_000_000))
    updated = tree_assets.get_tree_asset_manifest("poe2", version)
    fresh_token = updated["sheetVersions"][name]
    assert fresh_token != token
    with pytest.raises(tree_assets.TreeAssetVersionChanged):
        tree_assets.get_tree_asset_sheet("poe2", version, name, version_token=token)
    latest = tree_assets.get_tree_asset_sheet(
        "poe2", version, name, version_token=fresh_token
    )
    assert latest.read_bytes().startswith(b"\x89PNG")
    assert latest.read_bytes() != data_before
    assert first.read_bytes() == data_before
