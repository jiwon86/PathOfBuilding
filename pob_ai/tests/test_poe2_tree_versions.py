"""Release and archived PoE2 builds use their own native tree, classes and artwork."""

from copy import deepcopy
from math import hypot
from xml.etree import ElementTree

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root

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
        assert len(recipes) == 960
        assert recipes[54603] == "Cataclysm"
        assert recipes[11184] == "Zarokh's Gift"
        choices = engine.unique("Megalomaniac")["variants"]
        assert "Cataclysm" in choices
        assert "Zarokh's Gift" not in choices  # The native unique only grants notables.
        layout = {node["id"]: node for node in engine.tree_layout()["nodes"]}
        assert len(layout) == 5422
        assert layout[24655]["recipe"] == ["Fear", "Ire", "Isolation"]
        strength = engine.evaluate(["Str"])["stats"]["Str"]
        engine.equip(
            "Amulet", raw="Rarity: NORMAL\nAmber Amulet", anoint=recipes[24655]
        )
        assert engine.evaluate(["Str"])["stats"]["Str"] == strength + 10


def test_release_smith_masterwork_counts_only_connected_armour_notables() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Warrior", "Smith of Kitava")
        nodes = {n["name"]: n["id"] for n in engine.nodes(ascendancy="Smith of Kitava")}
        points = engine.summary()["points"]
        assert engine.allocate(nodes["Smith's Masterwork"])["points"] == points
        base = engine.evaluate(["Armour"])["stats"]["Armour"]
        engine.allocate(nodes["Tantalum Alloy"])
        assert engine.evaluate(["Armour"])["stats"]["Armour"] == base + 200
        engine.allocate(nodes["Leather Bindings"])
        assert engine.evaluate(["Armour"])["stats"]["Armour"] == base + 400
        engine.deallocate(nodes["Tantalum Alloy"])
        assert engine.evaluate(["Armour"])["stats"]["Armour"] == base + 200


def test_release_traveller_only_offers_options_in_its_own_tree(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_class("Ranger", "Pathfinder")
    engine.allocate(46454)
    layout = engine.tree_layout(include_dynamic=True)
    travel = next(node for node in layout["nodes"] if node["id"] == 722)
    assert [option["name"] for option in travel["attributeOptions"]] == [
        "Strength",
        "Dexterity",
        "Intelligence",
    ]
    with pytest.raises(EngineCommandError, match="unknown attribute"):
        engine.allocate(722, attribute="Damage")


@pytest.mark.parametrize("version", ["0_1", "0_2", "0_3", "0_4", "0_5"])
def test_archived_share_code_keeps_tree_and_loadout(
    poe2_engine: Engine, version: str
) -> None:
    engine = poe2_engine
    engine.set_class("Ranger", "Pathfinder")
    engine.set_level(85)
    engine.equip(
        "Amulet",
        raw="Rarity: RARE\nElder Torc\nAmber Amulet\n--------\n+23 to Strength",
    )
    engine.set_skills([{"gems": [{"name": "Spark", "level": 10, "quality": 15}]}])
    source = engine.save_xml().replace('treeVersion="1_0"', f'treeVersion="{version}"')
    assert engine.load_xml(source)["treeVersion"] == version
    engine.allocate(1140, attribute="Strength")
    stats = engine.evaluate(["Str", "CombinedDPS"])["stats"]
    code = engine.export_code()

    engine.new_build()
    restored = engine.import_code(code)
    assert restored["treeVersion"] == version
    assert restored["ascendClassName"] == "Pathfinder"
    nodes = {n["id"]: n["name"] for n in engine.nodes(allocated=True)}
    assert nodes[1140] == "Strength"
    amulet = next(s for s in engine.item_slots() if s["name"] == "Amulet")
    assert amulet["item"]["explicits"] == ["+23 to Strength"]
    gem = engine.get_skills()["groups"][0]["gems"][0]
    assert (gem["name"], gem["level"], gem["quality"]) == ("Spark", 10, 15)
    assert engine.evaluate(["Str", "CombinedDPS"])["stats"] == stats


@pytest.fixture
def native_choices(poe2_engine: Engine) -> Engine:
    if poe2_engine.info["pobVersion"] == "0.24.0":
        pytest.skip("The legacy checkout predates native passive choices")
    poe2_engine.set_level(90)
    return poe2_engine


@pytest.mark.parametrize("version", ["0_4", "0_5"])
def test_archived_traveller_unlocks_and_refunds_choices(
    native_choices: Engine, version: str
) -> None:
    engine = native_choices
    engine.set_class("Ranger", "Pathfinder")
    engine.set_skills([{"gems": [{"name": "Spark", "level": 10}]}])
    source = engine.save_xml().replace('treeVersion="1_0"', f'treeVersion="{version}"')
    engine.load_xml(source)
    assert engine.summary()["treeVersion"] == version
    travel = 1140
    static = next(n for n in engine.tree_layout()["nodes"] if n["id"] == travel)
    assert [o["unlockedBy"] for o in static["attributeOptions"][3:]] == [[46454]] * 3
    with pytest.raises(EngineCommandError, match="locked"):
        engine.allocate(travel, attribute_index=4)
    assert "locked" in engine.node_delta(travel, ["Life"], attribute="Damage")["reason"]
    engine.allocate(46454)
    before = engine.evaluate(["CombinedDPS"])["stats"]
    preview = engine.node_delta(travel, ["CombinedDPS"], attribute="Damage")
    engine.apply_tree_batch(
        [{"action": "allocate", "nodeId": travel, "attributeIndex": 4}]
    )
    damage = engine.evaluate(["CombinedDPS"])["stats"]
    assert damage["CombinedDPS"] > before["CombinedDPS"]
    assert preview["comparison"]["results"][0]["stats"] == damage
    engine.load_xml(engine.save_xml())
    assert engine.evaluate(["CombinedDPS"])["stats"] == damage
    with pytest.raises(EngineCommandError, match="full tree edit"):
        engine.what_if([{"removeNodes": [46454]}], stats=["CombinedDPS"])
    refund = engine.node_delta(46454, ["CombinedDPS"])
    engine.deallocate(46454)
    assert (
        refund["comparison"]["results"][0]["stats"]
        == engine.evaluate(["CombinedDPS"])["stats"]
    )
    dynamic = engine.tree_layout(include_dynamic=True)["nodes"]
    current = next(n for n in dynamic if n["id"] == travel)
    assert len(current["attributeOptions"]) == 3
    assert current["name"] == "Attribute"


def test_variant_descriptions_do_not_count_as_modifiers(native_choices: Engine) -> None:
    engine = native_choices
    engine.set_class("Duelist", "Knight")
    crusade = 52121
    node = next(n for n in engine.nodes(ascendancy="Knight") if n["id"] == crusade)
    common = "Skills which require Glory generate 3 Glory every 2 seconds"
    assert node["unsupportedLines"] == [common]
    entry = next(
        source
        for source in engine.modifier_catalogue()["sources"]
        if source.get("nodeId") == crusade
    )
    assert [line["line"] for line in entry["lines"]] == [common]

    option = node["variantOptions"][0]
    engine.allocate(crusade, variant_effect=option["effectId"])
    chosen = next(
        n
        for n in engine.nodes(allocated=True, refund_metadata=True)
        if n["id"] == crusade
    )
    assert [line["line"] for line in chosen["modifiers"]] == option["stats"]


def test_variant_branch_selection_refund_and_restore(native_choices: Engine) -> None:
    engine = native_choices
    engine.set_class("Duelist", "Master at Arms")
    nodes = {n["id"]: n for n in engine.tree_layout()["nodes"]}
    assert sum("variantOptions" in n for n in nodes.values()) == 15
    assert nodes[2349]["variantRequirement"] == {"nodeId": 635, "effectId": 20051}
    assert nodes[65349]["variantRequirement"] == {"nodeId": 635}
    with pytest.raises(EngineCommandError, match="cannot be reached"):
        engine.allocate(2349)
    with pytest.raises(EngineCommandError, match="does not offer"):
        engine.allocate(635, variant_effect=9999)
    engine.allocate(635, variant_effect=20051)
    engine.allocate(2349)
    engine.load_xml(engine.save_xml())
    with pytest.raises(EngineCommandError, match="previous tree was kept"):
        engine.set_tree([15479])
    active = {n["id"]: n for n in engine.tree_layout(include_dynamic=True)["nodes"]}
    assert active[635]["variantEffect"] == 20051
    assert 2349 in active and 15479 not in active and 65349 not in active
    assert engine.allocate(635, variant_effect=19007)["deallocated"] == [2349]
    with pytest.raises(EngineCommandError, match="different passive variant"):
        engine.what_if([{"addNodes": [2349]}], stats=["Life"])
    engine.allocate(15479)
    engine.set_tree([])
    assert ElementTree.fromstring(engine.save_xml()).find(".//VariantOverride") is None
    engine.set_tree([42459, 635, 2349])
    chosen = next(n for n in engine.nodes(allocated=True) if n["id"] == 635)
    assert chosen["variantEffect"] == 20051 and chosen["name"] == "Brinerot"


def test_default_variant_modifiers_match_the_actual_click(
    native_choices: Engine,
) -> None:
    engine = native_choices
    engine.set_class("Mercenary", "Gemling Legionnaire")
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nFelled Greatclub")
    engine.set_skills([{"gems": [{"name": "Earthquake", "level": 10}]}])
    # The path grants Virtuous Barrier, which only a full edit can activate.
    with pytest.raises(EngineCommandError, match="grants a skill"):
        engine.what_if([{"addNodes": [60287], "includePath": True}], stats=["Life"])
    path = engine.node_delta(60287, ["Life"])
    engine.allocate(55582)
    stats = ["CombinedDPS"]
    prediction = engine.what_if([{"addNodes": [60287]}], stats=stats)
    engine.allocate(60287)
    applied = engine.evaluate(stats)["stats"]
    assert (
        engine.evaluate(["Life"])["stats"] == path["comparison"]["results"][0]["stats"]
    )
    assert applied == prediction["results"][0]["stats"]
    assert applied["CombinedDPS"] > prediction["base"]["stats"]["CombinedDPS"]
    preview = engine.node_delta(60287, stats, variant_effect=37397)
    engine.allocate(60287, variant_effect=37397)
    assert (
        engine.evaluate(stats)["stats"] == preview["comparison"]["results"][0]["stats"]
    )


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
