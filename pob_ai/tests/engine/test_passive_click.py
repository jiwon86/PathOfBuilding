"""A hover measures the same click as the native passive editor."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.engine import Engine, default_poe2_repo_root
from ..helpers import LARGE_CLUSTER, sockets


_STATS = ("CombinedDPS", "Life", "Mana", "EnergyShield", "Str", "Dex", "Int")
_POE2 = (default_poe2_repo_root() / "src/HeadlessWrapper.lua").is_file()


def _measured(preview: dict[str, Any], key: str) -> dict[str, float]:
    comparison = preview["comparison"]
    return (comparison["base"] if key == "before" else comparison["results"][0])[
        "stats"
    ]


@pytest.mark.skipif(not _POE2, reason="requires a PoB2 checkout")
def test_weapon_set_and_attribute_preview_follows_the_chosen_path() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress", "Stormweaver")
        engine.set_level(90)
        engine.set_skills([{"gems": [{"name": "Spark"}]}])
        target = next(
            n
            for n in engine.nodes(allocated=False, max_path_dist=4, paths=True)
            if n.get("isAttribute") and n["pathDist"] >= 2
        )
        xml = engine.save_xml()
        for attr, mode in [("Int", 1), ("Dex", 2), ("Str", 0)]:
            preview = engine.node_delta(
                target["id"], _STATS, attribute=attr, weapon_set=mode
            )
            assert preview["pathIds"] == target["path"]
            assert _measured(preview, "before") == engine.evaluate(_STATS)["stats"]
            assert engine.save_xml() == xml
            actual = engine.allocate(target["id"], attribute=attr, weapon_set=mode)
            assert actual["allocated"] == preview["pathIds"]
            assert _measured(preview, "after") == pytest.approx(
                engine.evaluate(_STATS)["stats"]
            )
            if mode == 2:
                before_switch = engine.what_if([{}], stats=["Dex"])["base"]["stats"][
                    "Dex"
                ]
                engine.set_weapon_set(2)
                assert (
                    engine.what_if([{}], stats=["Dex"])["base"]["stats"]["Dex"]
                    > before_switch
                )
            engine.load_xml(xml)
            xml = engine.save_xml()


def test_filled_cluster_socket_preview_includes_removed_subgraph(witch: Engine) -> None:
    socket = sockets(witch, "Large")[0]["id"]
    witch.equip(f"Jewel {socket}", raw=LARGE_CLUSTER)
    witch.allocate(socket)
    notable = next(n for n in witch.cluster_nodes(socket) if n["type"] == "Notable")
    added = witch.allocate(notable["id"])["allocated"]
    xml = witch.save_xml()
    before = witch.evaluate(_STATS)["stats"]
    pending = witch.prepare_node_delta(socket, _STATS)
    assert callable(pending)
    assert witch.save_xml() == xml
    removed = witch.deallocate(socket)["deallocated"]
    after = witch.evaluate(_STATS)["stats"]
    # Another edit may finish while the separate comparison worker is starting.
    witch.set_level(100)
    changed = witch.save_xml()
    preview = pending()
    assert {socket, *added} <= set(preview["pathIds"])
    assert _measured(preview, "before") == pytest.approx(before)
    assert set(removed) == set(preview["pathIds"])
    assert _measured(preview, "after") == pytest.approx(after)
    assert witch.save_xml() == changed


def test_mastery_preview_requires_its_effect_and_reports_whole_path(
    witch: Engine,
) -> None:
    mastery = min(
        (
            n
            for n in witch.nodes(allocated=False, types=["Mastery"], paths=True)
            if n.get("path")
        ),
        key=lambda n: n["pathDist"],
    )
    xml = witch.save_xml()
    assert "mastery" in witch.node_delta(mastery["id"], _STATS)["reason"]
    option = next(
        effect["id"] for effect in mastery["effects"] if not effect["unsupported"]
    )
    preview = witch.node_delta(mastery["id"], _STATS, mastery_effect=option)
    assert preview["pathIds"] == mastery["path"]
    assert witch.save_xml() == xml
    assert witch.allocate(mastery["id"], option)["allocated"] == preview["pathIds"]
    assert _measured(preview, "after") == pytest.approx(witch.evaluate(_STATS)["stats"])


def test_unmodelled_intermediate_node_lines_survive_the_hover(witch: Engine) -> None:
    nodes = witch.nodes(allocated=False, paths=True)
    unsupported = {
        n["id"]: n["unsupportedLines"] for n in nodes if n.get("unsupportedLines")
    }
    target = next(
        n
        for n in nodes
        if n["type"] == "Normal"
        and any(i in unsupported for i in n.get("path", [])[:-1])
    )
    preview = witch.node_delta(target["id"], _STATS)
    expected = {line for i in target["path"] for line in unsupported.get(i, [])}
    assert set(preview["unmodelledLines"]) == expected


@pytest.mark.skipif(not _POE2, reason="requires a PoB2 checkout")
def test_import_discards_previous_time_lost_jewel_modifiers() -> None:
    def ruby(strength: int) -> str:
        return (
            "Rarity: RARE\nTest Ruby\nTime-Lost Ruby\nItem Level: 79\nRadius: Small\nImplicits: 0\n"
            f"Small Passive Skills in Radius also grant +{strength} to Strength"
        )

    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Warrior")
        engine.set_level(90)
        # A Warrior socket and its nearby shield, stun and rage passives on tree 0_5.
        for node_id in (26725, 49198, 21885, 52126, 14176, 58838):
            if node_id not in {n["id"] for n in engine.nodes(allocated=True)}:
                engine.allocate(node_id)
        engine.equip("Jewel 26725", raw=ruby(4))
        saved = engine.save_xml()
        original = engine.evaluate(["Str"])["stats"]
        engine.equip("Jewel 26725", raw=ruby(1))
        assert engine.evaluate(["Str"])["stats"]["Str"] < original["Str"]
        engine.load_xml(saved)
        assert engine.evaluate(["Str"])["stats"] == original
        preview = engine.node_delta(49198, ["Str"])
        assert _measured(preview, "before") == original
