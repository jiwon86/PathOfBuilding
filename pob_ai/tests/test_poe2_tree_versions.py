"""Release and archived PoE2 builds use their own native tree, classes and artwork."""

from copy import deepcopy
from math import hypot
from xml.etree import ElementTree

import pytest

from pob_ai.engine import Engine, default_poe2_repo_root

pytestmark = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src/TreeData/1_0/tree.lua").is_file(),
    reason="requires the installed PoE2 release tree",
)


def test_release_classes_calculate_and_allocate_without_a_weapon() -> None:
    with Engine(game="poe2", workers=1) as engine:
        assert engine.new_build()["treeVersion"] == "1_0"
        classes = engine.classes()["classes"]
        choices = {c["name"]: {a["name"] for a in c["ascendancies"]} for c in classes}
        assert {"Master at Arms", "Knight"} <= choices["Duelist"]
        assert {"Assassin", "Infiltrator"} <= choices["Shadow"]
        assert "Spirit Walker" in choices["Huntress"]
        assert "Martial Artist" in choices["Monk"]
        for name, ascendancies in choices.items():
            engine.new_build()
            for ascendancy in sorted(ascendancies):
                summary = engine.set_class(name, ascendancy)
                assert (summary["className"], summary["ascendClassName"]) == (
                    name,
                    ascendancy,
                )
                engine.set_tree([])
                node = next(
                    n
                    for n in engine.nodes(allocated=False, max_path_dist=1)
                    if n["type"] == "Normal"
                    and not n.get("ascendancy")
                    and not n.get("isAttribute")
                )
                assert node["id"] in engine.allocate(node["id"])["allocated"]
                stats = engine.evaluate(["Life", "CombinedDPS"])["stats"]
                assert stats["Life"] > 0 and stats["CombinedDPS"] > 0


def test_release_distillations_feed_anoints_and_unique_choices() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        recipes = {n["id"]: n["name"] for n in engine.anoints()}
        assert recipes[54603] == "Cataclysm"
        assert recipes[11184] == "Zarokh's Gift"
        choices = engine.unique("Megalomaniac")["variants"]
        assert "Cataclysm" in choices
        assert "Zarokh's Gift" not in choices  # The native unique only grants notables.


def test_release_smith_masterwork_counts_only_connected_armour_notables() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Warrior", "Smith of Kitava")
        nodes = {n["name"]: n["id"] for n in engine.nodes(ascendancy="Smith of Kitava")}
        engine.allocate(nodes["Smith's Masterwork"])
        base = engine.evaluate(["Armour"])["stats"]["Armour"]
        engine.allocate(nodes["Tantalum Alloy"])
        assert engine.evaluate(["Armour"])["stats"]["Armour"] == base + 200
        engine.allocate(nodes["Leather Bindings"])
        assert engine.evaluate(["Armour"])["stats"]["Armour"] == base + 400
        engine.deallocate(nodes["Tantalum Alloy"])
        assert engine.evaluate(["Armour"])["stats"]["Armour"] == base + 200


def test_poe2_orbits_and_archived_tree_presets() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        layout = engine.tree_layout()
        by_id = {n["id"]: n for n in layout["nodes"]}
        curves = [
            (n, by_id[int(other)], arc)
            for n in by_id.values()
            for other, arc in n.get("arcs", {}).items()
        ]
        assert curves
        for n, target, arc in curves:
            assert target["id"] in n["linked"] and target["id"] > n["id"]
            x, y = arc["orbitX"], arc["orbitY"]
            assert hypot(n["x"] - x, n["y"] - y) == pytest.approx(
                hypot(target["x"] - x, target["y"] - y), abs=0.01
            )
        assert all(
            str(n["group"]) in layout["groupCenters"]
            for n in by_id.values()
            if n["group"] is not None
        )
        engine.set_class("Ranger", "Pathfinder")
        doc = ElementTree.fromstring(engine.save_xml())
        tree = doc.find("Tree")
        assert tree is not None
        spec = tree.find("Spec")
        assert spec is not None
        spec.set("title", "Release")
        old = deepcopy(spec)
        old.set("title", "Archived")
        old.set("treeVersion", "0_5")
        tree.append(old)
        engine.load_xml(ElementTree.tostring(doc, encoding="unicode"))
        engine.select_preset(tree_spec_id=2)
        old_layout = engine.tree_layout()
        assert old_layout["treeVersion"] == "0_5"
        assert "Duelist" not in {
            c["name"] for c in old_layout["characterClasses"]["classes"]
        }
        assert (
            old_layout["centerPortraits"]["Ranger"]["defaultAsset"] == "ClassesRanger"
        )
        stats = engine.evaluate(["Life", "CombinedDPS"])["stats"]
        assert stats["Life"] > 0 and stats["CombinedDPS"] > 0
        engine.load_xml(engine.save_xml())
        assert engine.evaluate(["Life", "CombinedDPS"])["stats"] == stats
        engine.select_preset(tree_spec_id=1)
        assert engine.summary()["treeVersion"] == "1_0"
