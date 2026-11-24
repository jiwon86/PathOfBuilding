"""Helpers shared by the test modules: finding things in the passive tree and comparing characters."""

from __future__ import annotations

import math
from typing import Any

from pob_ai.engine import Engine

START_TYPES = ("ClassStart", "AscendClassStart")
#: Passives added by cluster jewels are numbered from here on.
FIRST_CLUSTER_PASSIVE_ID = 65536

#: Stats that cover offence, defence and attributes, for comparing a prediction with the real thing.
COMPARED_STATS = [
    "Life",
    "Mana",
    "Armour",
    "Evasion",
    "EnergyShield",
    "Str",
    "Dex",
    "Int",
    "FireResist",
    "CombinedDPS",
]

LIFE_RING = "Rarity: RARE\nTest Loop\nCoral Ring\n+50 to maximum Life"
RARE_JEWEL = (
    "Rarity: RARE\nTest Shard\nCobalt Jewel\n"
    "7% increased maximum Life\n12% increased Lightning Damage"
)
# Same layout as the cluster jewels in PoB's own spec/System/TestClusterJewelGraphs_spec.lua.
LARGE_CLUSTER = (
    "Rarity: RARE\nStorm Bliss\nLarge Cluster Jewel\n"
    "Cluster Jewel Skill: affliction_lightning_damage\nCluster Jewel Node Count: 8\nImplicits: 3\n"
    "Adds 8 Passive Skills\n2 Added Passive Skills are Jewel Sockets\n"
    "Added Small Passive Skills grant: 12% increased Lightning Damage\n"
    "1 Added Passive Skill is Scintillating Idea\n1 Added Passive Skill is Storm Drinker\n"
    "1 Added Passive Skill is Stormrider"
)
LARGE_CLUSTER_NOTABLES = ("Scintillating Idea", "Storm Drinker", "Stormrider")
MEDIUM_CLUSTER = (
    "Rarity: RARE\nViper Spark\nMedium Cluster Jewel\n"
    "Cluster Jewel Skill: affliction_critical_chance\nCluster Jewel Node Count: 5\nImplicits: 3\n"
    "Adds 5 Passive Skills\n1 Added Passive Skill is a Jewel Socket\n"
    "Added Small Passive Skills grant: 15% increased Critical Strike Chance\n"
    "1 Added Passive Skill is Pressure Points\n1 Added Passive Skill is Quick Getaway"
)
MEDIUM_CLUSTER_NOTABLES = ("Pressure Points", "Quick Getaway")
# Item text carries a base's implicit only when it says so: without these lines a tincture does
# nothing.
ROSETHORN_TINCTURE = (
    "Rarity: NORMAL\nRosethorn Tincture\nImplicits: 1\n"
    "125% increased Critical Strike Chance with Melee Weapons"
)


def melee_with_a_tincture(engine: Engine) -> None:
    """A level 90 Juggernaut cleaving with a sword, a tincture of critical strike chance and a
    Granite Flask in use: one of them shows in the damage, the other in the armour."""
    engine.set_class("Marauder", "Juggernaut")
    engine.set_level(90)
    engine.set_skills([{"slot": "Weapon 1", "gems": [{"name": "Cleave"}]}])
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nCorroded Blade")
    engine.equip("Flask 1", raw=ROSETHORN_TINCTURE)
    engine.equip("Flask 2", raw="Rarity: NORMAL\nGranite Flask")
    for slot in ("Flask 1", "Flask 2"):
        engine.set_flask_active(slot, True)


def allocated_ids(engine: Engine) -> list[int]:
    """Ids of the allocated passives, sorted, without the start nodes the class implies."""
    return sorted(
        node["id"]
        for node in engine.nodes(allocated=True)
        if node["type"] not in START_TYPES
    )


def mastery_choices(engine: Engine) -> dict[int, int]:
    """The selected effect of every allocated mastery, as ``set_tree`` takes it."""
    return {
        node["id"]: node["selectedEffect"]
        for node in engine.nodes(allocated=True, types=["Mastery"])
    }


def reachable(
    engine: Engine, node_type: str, min_dist: int = 1
) -> list[dict[str, Any]]:
    """Unallocated main-tree nodes of a type that can be pathed to (bloodline nodes, for one, cannot)."""
    return [
        node
        for node in engine.nodes(allocated=False, types=[node_type])
        if "ascendancy" not in node and node.get("pathDist", 0) >= min_dist
    ]


def nearest(engine: Engine, node_type: str, min_dist: int = 1) -> dict[str, Any]:
    """The closest unallocated main-tree node of a type that costs at least ``min_dist`` points."""
    return min(
        reachable(engine, node_type, min_dist),
        key=lambda node: (node["pathDist"], node["id"]),
    )


def neighbour(engine: Engine) -> dict[str, Any]:
    """An unallocated main-tree node right next to the allocated tree."""
    return min(
        (
            node
            for node in engine.nodes(allocated=False, max_path_dist=1)
            if "ascendancy" not in node
        ),
        key=lambda node: node["id"],
    )


def sockets(engine: Engine, cluster_size: str | None = None) -> list[dict[str, Any]]:
    """Reachable jewel sockets, nearest first.

    ``cluster_size`` keeps the sockets that take a cluster jewel of that size ("Large", "Medium"),
    ``"none"`` the ones that take no cluster jewel at all.
    """
    wanted = None if cluster_size == "none" else cluster_size
    found = [
        node
        for node in engine.nodes(types=["Socket"])
        if "pathDist" in node
        and (cluster_size is None or node.get("clusterJewelSize") == wanted)
    ]
    return sorted(found, key=lambda node: (node["pathDist"], node["id"]))


def cluster_passives(engine: Engine) -> list[dict[str, Any]]:
    """The passives that socketed cluster jewels currently add to the tree."""
    return [node for node in engine.nodes() if node["id"] >= FIRST_CLUSTER_PASSIVE_ID]


def node_by_id(engine: Engine, node_id: int) -> dict[str, Any]:
    return next(node for node in engine.nodes() if node["id"] == node_id)


def differing_stats(first: dict[str, Any], second: dict[str, Any]) -> list[str]:
    """Names of the stats that are not the same in both maps (NaN counts as equal to NaN)."""
    names = []
    for name in sorted(set(first) | set(second)):
        a, b = first.get(name), second.get(name)
        both_nan = (
            isinstance(a, float)
            and isinstance(b, float)
            and math.isnan(a)
            and math.isnan(b)
        )
        if a != b and not both_nan:
            names.append(name)
    return names


def character_state(engine: Engine) -> dict[str, Any]:
    """Everything the bridge can read about the active build, for comparing two builds part by part."""
    return {
        "summary": engine.summary(),
        "stats": engine.evaluate("all")["stats"],
        "nodes": allocated_ids(engine),
        "masteries": mastery_choices(engine),
        "slots": engine.item_slots(),
        "skills": engine.get_skills(),
        "config": engine.get_config(),
    }


def assert_same_character(first: dict[str, Any], second: dict[str, Any]) -> None:
    """Two ``character_state`` results describe the same character, down to every calculated stat."""
    assert differing_stats(first["stats"], second["stats"]) == []
    for part in ("nodes", "masteries", "skills", "config"):
        assert first[part] == second[part], part
    # The name belongs to the build's file, not to the character.
    assert {**first["summary"], "name": ""} == {**second["summary"], "name": ""}
    # Item ids are handed out in load order and differ between a built and a reloaded character.
    assert [_without_item_id(slot) for slot in first["slots"]] == [
        _without_item_id(slot) for slot in second["slots"]
    ]


def _without_item_id(slot: dict[str, Any]) -> dict[str, Any]:
    if "item" not in slot:
        return slot
    return {
        **slot,
        "item": {key: value for key, value in slot["item"].items() if key != "id"},
    }


def spell_synergy_seed(engine: Engine) -> None:
    engine.new_build("Arc survey seed")
    engine.set_class("Witch")
    engine.set_level(90)
    for slot, item in {
        "Weapon 1": "Storm Wand\nImbued Wand\nSockets: B-B-B\n60% increased Spell Damage",
        "Body Armour": "Storm Shell\nVaal Regalia\nSockets: R-B-B-B\n+130 to maximum Energy Shield\n170% increased Energy Shield",
        "Helmet": "Storm Crown\nHubris Circlet\nSockets: R-B-B\n+100 to maximum Energy Shield\n140% increased Energy Shield",
        "Gloves": "Storm Hand\nSilk Gloves\n+40 to Intelligence",
        "Ring 2": "Storm Band\nSapphire Ring\n+40 to Intelligence",
    }.items():
        engine.equip(slot, raw="Rarity: RARE\n" + item)
    engine.equip("Amulet", unique="Astramentis")
    engine.equip("Ring 1", unique="Praxis")
    engine.set_skills(
        [
            {"slot": "Helmet", "gems": [{"name": "Clarity", "level": 12}]},
            {"slot": "Weapon 1", "gems": [{"name": "Arc", "level": 15}]},
        ],
        main_socket_group=2,
    )
