"""A finished character on the latest passive tree, assembled through the bridge.

It exists so the suite exercises everything a real build has at the same time: about a hundred
passives with masteries and an ascendancy, a cluster jewel with another one nested inside it, a timeless
jewel, uniques in every slot, flasks in use, several skill groups and configuration. It is a test
subject, not a good build.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pob_ai.engine import Engine

from .helpers import (
    LARGE_CLUSTER,
    LARGE_CLUSTER_NOTABLES,
    MEDIUM_CLUSTER,
    MEDIUM_CLUSTER_NOTABLES,
    RARE_JEWEL,
    character_state,
    cluster_passives,
    nearest,
    node_by_id,
    sockets,
)

ASCENDANCY = "Elementalist"
MAIN_TREE_POINTS = 75
SKILL_GROUPS = [
    {
        "slot": "Body Armour",
        "gems": [
            {"name": name}
            for name in (
                "Arc",
                "Spell Echo",
                "Controlled Destruction",
                "Added Lightning Damage",
                "Lightning Penetration",
                "Increased Critical Strikes",
            )
        ],
    },
    {"slot": "Helmet", "gems": [{"name": "Wrath"}, {"name": "Herald of Thunder"}]},
    {
        "slot": "Gloves",
        "gems": [
            {"name": name}
            for name in (
                "Conductivity",
                "Summon Lightning Golem",
                "Flame Dash",
                "Molten Shell",
            )
        ],
    },
]
UNIQUES = {
    "Weapon 1": "Void Battery",
    "Weapon 2": "Lycosidae",
    "Helmet": "Goldrim",
    "Body Armour": "Tabula Rasa",
    "Gloves": "Lochtonial Caress",
    "Boots": "Wanderlust",
    "Amulet": "Astramentis",
    "Ring 1": "Le Heup of All",
    "Ring 2": "Berek's Grip",
    "Belt": "Headhunter",
    "Flask 1": "Atziri's Promise",
    "Flask 2": "Taste of Hate",
}
PLAIN_FLASKS = {
    "Flask 3": "Rarity: NORMAL\nGranite Flask",
    "Flask 4": "Rarity: NORMAL\nQuicksilver Flask",
    "Flask 5": "Rarity: NORMAL\nDivine Life Flask",
}
FLASKS_IN_USE = ("Flask 1", "Flask 3")
TIMELESS_JEWEL = "Lethal Pride"
CONFIG = {
    "usePowerCharges": True,
    "conditionEnemyShocked": True,
    "conditionShockEffect": 20,
    "buffOnslaught": True,
    "enemyIsBoss": "Pinnacle",
}
CUSTOM_MODS = "+50 to maximum Life\n10% increased Spell Damage"


@dataclass(frozen=True)
class CompleteBuild:
    """The assembled character: how the bridge saw it when it was built, and its saved XML."""

    state: dict[str, Any]
    xml: str
    large_socket: int
    medium_socket: int
    timeless_socket: int


def assemble(engine: Engine) -> CompleteBuild:
    """Build the character in ``engine`` and return it; the engine keeps holding it."""
    engine.new_build("complete build")
    engine.set_class("Witch", ASCENDANCY)
    engine.set_level(95)
    engine.set_skills(SKILL_GROUPS)

    _take_nearest_notables(engine, MAIN_TREE_POINTS)
    _take_masteries(engine, count=4)
    _take_ascendancy(engine, points=8)
    large_socket, medium_socket, timeless_socket = _socket_jewels(engine)

    for slot, title in UNIQUES.items():
        engine.equip(slot, unique=title)
    for slot, raw in PLAIN_FLASKS.items():
        engine.equip(slot, raw=raw)
    for slot in FLASKS_IN_USE:
        engine.set_flask_active(slot, True)
    engine.set_config(CONFIG, custom_mods=CUSTOM_MODS)

    return CompleteBuild(
        state=character_state(engine),
        xml=engine.save_xml(),
        large_socket=large_socket,
        medium_socket=medium_socket,
        timeless_socket=timeless_socket,
    )


def _take_nearest_notables(engine: Engine, points: int) -> None:
    while True:
        used = engine.summary()["points"]["used"]
        notable = nearest(engine, "Notable")
        if used + notable["pathDist"] > points:
            return
        engine.allocate(notable["id"])


def _take_masteries(engine: Engine, count: int) -> None:
    taken: set[int] = set()
    for mastery in engine.nodes(allocated=False, types=["Mastery"]):
        if len(taken) == count:
            return
        if mastery.get("pathDist") != 1:
            continue
        effect = next(
            (
                option["id"]
                for option in mastery["effects"]
                if option["id"] not in taken
            ),
            None,
        )
        if effect is not None:
            engine.allocate(mastery["id"], mastery_effect=effect)
            taken.add(effect)


def _take_ascendancy(engine: Engine, points: int) -> None:
    while True:
        used = engine.summary()["points"]["ascendancyUsed"]
        notables = [
            node
            for node in engine.nodes(allocated=False, types=["Notable"])
            if node.get("ascendancy") == ASCENDANCY
            and "pathDist" in node
            and used + node["pathDist"] <= points
        ]
        if not notables:
            return
        engine.allocate(
            min(notables, key=lambda node: (node["pathDist"], node["id"]))["id"]
        )


def _socket_jewels(engine: Engine) -> tuple[int, int, int]:
    large_socket = sockets(engine, "Large")[0]["id"]
    engine.equip(f"Jewel {large_socket}", raw=LARGE_CLUSTER)
    engine.allocate(large_socket)
    _take_cluster_notables(engine, LARGE_CLUSTER_NOTABLES)

    # The large cluster jewel has two medium sockets: one gets a cluster jewel of its own, one a plain jewel.
    medium_socket, spare_socket = (node["id"] for node in sockets(engine, "Medium")[:2])
    engine.equip(f"Jewel {medium_socket}", raw=MEDIUM_CLUSTER)
    _ensure_allocated(engine, medium_socket)
    _take_cluster_notables(engine, MEDIUM_CLUSTER_NOTABLES)
    engine.equip(f"Jewel {spare_socket}", raw=RARE_JEWEL)
    _ensure_allocated(engine, spare_socket)

    timeless_socket = sockets(engine, "none")[0]["id"]
    _ensure_allocated(engine, timeless_socket)
    engine.equip(f"Jewel {timeless_socket}", unique=TIMELESS_JEWEL)
    return large_socket, medium_socket, timeless_socket


def _take_cluster_notables(engine: Engine, names: tuple[str, ...]) -> None:
    for name in names:
        notable = next(
            node for node in cluster_passives(engine) if node["name"] == name
        )
        _ensure_allocated(engine, notable["id"])


def _ensure_allocated(engine: Engine, node_id: int) -> None:
    if not node_by_id(engine, node_id)["allocated"]:
        engine.allocate(node_id)
