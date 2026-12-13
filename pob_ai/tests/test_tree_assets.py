"""Verify passive nodes resolve to artwork in the installed game atlases."""

from collections.abc import Callable
from pathlib import Path

from PIL import Image
import pytest

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.games import GameId
from pob_ai.web import tree_assets


@pytest.mark.parametrize(
    "game",
    [
        "poe1",
        pytest.param(
            "poe2",
            marks=pytest.mark.skipif(
                not (default_poe2_repo_root() / "src/HeadlessWrapper.lua").is_file(),
                reason="requires a PoB2 checkout",
            ),
        ),
    ],
)
def test_native_layout_icon_and_frame_sheets(
    game: GameId,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    engine_for_game: Callable[[GameId], Engine],
) -> None:
    # PoE2's browser PNGs are generated outside the installed tree data.
    monkeypatch.setattr(tree_assets, "default_repo_root", lambda: tmp_path)
    engine = engine_for_game(game)
    layout = engine.tree_layout()
    version = layout["treeVersion"]
    manifest = tree_assets.get_tree_asset_manifest(game, version)
    assert manifest["game"] == game and manifest["treeVersion"] == version
    nodes = layout["nodes"]
    frames = manifest["frames"]
    icons = manifest["icons"]
    for node in nodes:
        if node["type"] in ("Normal", "Notable", "Keystone"):
            assert node["frameKey"] in frames
            assert node.get("iconKey", node.get("icon")) in icons

    normal = next(
        node for node in nodes if node["type"] == "Normal" and not node["ascendancy"]
    )
    normal_icons = icons[normal.get("iconKey", normal["icon"])]
    assert {"active", "inactive"} <= normal_icons.keys()
    normal_frame = frames["Normal"]
    assert {"alloc", "unalloc", "canAlloc"} <= normal_frame.keys()
    portraits = {bg["name"]: bg for bg in layout["ascendancies"]}
    assert portraits
    assert all(
        bg["asset"] in manifest["ascendancies"] and bg["width"] > 0 and bg["height"] > 0
        for bg in portraits.values()
    )
    chosen = portraits["Reliquarian" if game == "poe1" else "Stormweaver"]
    portrait_rect = manifest["ascendancies"][chosen["asset"]]
    for rect in (normal_icons["active"], normal_frame["alloc"], portrait_rect):
        path = tree_assets.get_tree_asset_sheet(
            game, version, manifest["sheets"][rect["sheet"]]
        )
        with Image.open(path) as sheet:
            x, y = rect["x"], rect["y"]
            right, bottom = x + rect["w"], y + rect["h"]
            assert 0 <= x < right <= sheet.width and 0 <= y < bottom <= sheet.height
            assert sheet.crop((x, y, right, bottom)).getbbox()

    if game == "poe1":
        assert portrait_rect["sheet"] == "ascendancy-3.webp"
        assert chosen["width"] == pytest.approx(2.66 * portrait_rect["w"])
        assert any(bg.get("isSecondary") for bg in portraits.values())
        assert layout["groups"]
        assert layout["classBackdrops"]["Marauder"]["asset"] == "BackgroundStr"
        assert {"Background2", "BackgroundStr", "PSGroupBackground3"} <= set(
            manifest["backgrounds"].keys()
        )
        mastery = next(
            node
            for node in nodes
            if node.get("activeIcon") and node.get("inactiveIcon")
        )
        assert icons[mastery["activeIcon"]]["selected"]
        assert icons[mastery["inactiveIcon"]]["connected"]
    else:
        assert portrait_rect["sheet"].endswith(".webp")
        assert chosen["width"] == chosen["height"] == 3000
        assert portraits["Abyssal Lich"]["replace"] == "Lich"
        assert portraits["Lich"]["replaceBy"] == "Abyssal Lich"
        assert layout["centerPortraits"]["Sorceress"]["bgAsset"] == "BGTree"
        assert layout["centerPortraits"]["Sorceress"]["activeAsset"] == "BGTreeActive"
        assert {"BGTree", "BGTreeActive"} <= set(manifest["backgrounds"].keys())
        bg_tree_rect = manifest["backgrounds"]["BGTree"]
        bg_tree_path = tree_assets.get_tree_asset_sheet(
            game, version, manifest["sheets"][bg_tree_rect["sheet"]]
        )
        with Image.open(bg_tree_path) as bg_img:
            assert bg_img.getbbox()
        decoration = next(node for node in nodes if node["type"] == "OnlyImage")
        assert icons[decoration["activeEffectImage"]]["active"]
        ascendancy = next(
            node for node in nodes if node["type"] == "Notable" and node["ascendancy"]
        )
        assert ascendancy["frameKey"] != "Notable"
        assert frames[ascendancy["frameKey"]]["canAlloc"]
        # PoE2 1.0 주얼 소켓 5종(일반·불길한·자로크의 선물·리치·심연 리치)이 PoE1 플레이스홀더(76px)가 아닌
        # 원본 PoE2 원형 소켓(>=140px WebP)으로 해석되는지 검증한다.
        socket_nodes = [
            node
            for node in nodes
            if node["type"] == "Socket" or node.get("containsJewelSocket")
        ]
        assert socket_nodes
        observed_socket_keys = {node["frameKey"] for node in socket_nodes}
        assert {"Socket", "SinisterSocket", "DeliriumSocket", "LichSocket"} <= observed_socket_keys
        for socket_key in (
            "Socket",
            "SinisterSocket",
            "DeliriumSocket",
            "LichSocket",
            "AbyssLichSocket",
        ):
            socket_frame = frames[socket_key]
            assert {"alloc", "unalloc", "canAlloc"} <= socket_frame.keys()
            rect = socket_frame["alloc"]
            assert rect["sheet"].endswith(".webp")
            assert rect["w"] >= 140 and rect["h"] >= 140
            socket_path = tree_assets.get_tree_asset_sheet(
                game, version, manifest["sheets"][rect["sheet"]]
            )
            with Image.open(socket_path) as socket_sheet:
                x, y = rect["x"], rect["y"]
                right, bottom = x + rect["w"], y + rect["h"]
                assert 0 <= x < right <= socket_sheet.width
                assert 0 <= y < bottom <= socket_sheet.height
                assert socket_sheet.crop((x, y, right, bottom)).getbbox()


def test_archived_tree_uses_its_own_sheets() -> None:
    archive = tree_assets.get_tree_asset_manifest("poe1", "3_13")
    path = tree_assets.get_tree_asset_sheet(
        "poe1", "3_13", archive["sheets"]["skills-3.jpg"]
    )
    assert path.parent.name == "3_13"
    portrait = archive["ascendancies"]["ClassesNecromancer"]
    original = tree_assets.get_tree_asset_sheet("poe1", "3_13", portrait["sheet"])
    assert original.name == "ClassesNecromancer.png"
    with pytest.raises(FileNotFoundError):
        tree_assets.get_tree_asset_sheet("poe1", "3_13", "../skills-3.jpg")
