"""search_jewels and the tree search taking sockets: jewels judged where they count."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine
from pob_ai.search import (
    GearSearchOptions,
    Goal,
    JewelSearchOptions,
    SearchError,
    TreeSearchOptions,
    balanced_goal,
    search_gear,
    search_jewels,
    search_tree,
)

from ..helpers import RARE_JEWEL, sockets

GOAL = balanced_goal()
# Two bases keep the tests quick; the default composes on every base.
QUICK = JewelSearchOptions(bases=2, rounds=1)
QUICK_TREE = TreeSearchOptions(horizon=4, refinements=1)


def socket_slot(engine: Engine, node: int) -> dict:
    return next(slot for slot in engine.item_slots() if slot.get("nodeId") == node)


def test_allocated_socket_gets_a_jewel_and_an_empty_one_a_stand_in(
    witch: Engine,
) -> None:
    near, *_ = sockets(witch)
    witch.allocate(near["id"])
    taken = socket_slot(witch, near["id"])["name"]
    before = witch.evaluate(GOAL.stats)["stats"]

    result = search_jewels(witch, GOAL, QUICK)

    (move,) = result.moves
    assert move.slot == taken and result.fitness > result.fitness_before
    jewel = socket_slot(witch, near["id"])
    assert jewel["active"] and jewel["item"]["type"] == "Jewel"
    assert GOAL.fitness(witch.evaluate(GOAL.stats)["stats"]) == result.fitness
    assert GOAL.fitness(before) == result.fitness_before

    # For a socket the build has not taken: a composed rare, never a cluster or timeless jewel.
    stand_in = result.socket_jewel
    assert stand_in is not None and set(stand_in) == {"craft"}
    craft = stand_in["craft"]
    assert craft["prefixes"] or craft["suffixes"]
    bases = {base["name"]: base for base in witch.item_bases(taken)}
    assert bases[craft["base"]].get("subType") not in ("Cluster", "Timeless")


def test_tree_takes_a_socket_with_the_jewel_it_was_judged_by(witch: Engine) -> None:
    stand_in = search_jewels(witch, GOAL, QUICK).socket_jewel
    assert stand_in is not None
    without = search_tree(witch, GOAL, QUICK_TREE).fitness
    witch.set_tree([])

    result = search_tree(
        witch, GOAL, TreeSearchOptions(horizon=4, refinements=1, socket_jewel=stand_in)
    )

    assert result.socketed and result.mispredictions == []
    assert result.fitness > without
    for name in result.socketed:
        slot = next(slot for slot in witch.item_slots() if slot["name"] == name)
        assert slot["active"] and "item" in slot
        assert any(move.node == slot["nodeId"] for move in result.moves)
    # No jewel was left in a socket the build gave up.
    left = [
        slot["name"]
        for slot in witch.item_slots()
        if slot["kind"] == "jewel" and "item" in slot and not slot["active"]
    ]
    assert left == []


def test_jewel_the_build_had_is_left_where_it_is(witch: Engine) -> None:
    # A jewel in a socket the build does not allocate counts once the socket is taken. The tree
    # search may take the socket for it, but never takes the jewel out.
    near, *_ = sockets(witch)
    slot = socket_slot(witch, near["id"])["name"]
    witch.equip(slot, raw=RARE_JEWEL)

    search_tree(witch, GOAL, QUICK_TREE)

    held = socket_slot(witch, near["id"])
    assert held["item"]["name"] == "Test Shard, Cobalt Jewel"


def test_jewels_go_only_where_they_count(witch: Engine) -> None:
    near, *_ = sockets(witch)
    empty = socket_slot(witch, near["id"])["name"]
    with pytest.raises(SearchError, match="count for nothing"):
        search_gear(witch, GOAL, GearSearchOptions(slots=(empty,)))

    # An abyssal socket counts while the item that has it is worn, and takes abyss jewels only.
    # Composed from its base, the belt carries the base's abyssal socket.
    witch.equip("Belt", craft={"base": "Stygian Vise"})
    abyssal = next(
        slot
        for slot in witch.item_slots()
        if slot["kind"] == "abyssal" and slot.get("parent") == "Belt" and slot["active"]
    )
    result = search_jewels(witch, GOAL, QUICK)
    (move,) = [move for move in result.moves if move.slot == abyssal["name"]]
    filled = next(
        slot for slot in witch.item_slots() if slot["name"] == abyssal["name"]
    )
    assert (
        filled["item"]["type"] == "Jewel" and "Eye Jewel" in filled["item"]["baseName"]
    )


def test_locked_sockets_are_left_alone(witch: Engine) -> None:
    near, *_ = sockets(witch)
    witch.allocate(near["id"])
    slot = socket_slot(witch, near["id"])["name"]
    witch.equip(slot, raw=RARE_JEWEL)

    result = search_jewels(
        witch, GOAL, JewelSearchOptions(bases=2, rounds=1, locked=frozenset({slot}))
    )

    assert result.moves == []
    assert socket_slot(witch, near["id"])["item"]["name"] == "Test Shard, Cobalt Jewel"


def test_sockets_the_caller_keeps_are_left_as_they_are(witch: Engine) -> None:
    stand_in = search_jewels(witch, GOAL, QUICK).socket_jewel
    assert stand_in is not None
    every_socket = frozenset(
        slot["name"] for slot in witch.item_slots() if slot["kind"] == "jewel"
    )
    # Pinned empty: the tree search puts nothing into them.
    kept_empty = search_tree(
        witch,
        GOAL,
        TreeSearchOptions(
            horizon=4, refinements=1, socket_jewel=stand_in, locked_sockets=every_socket
        ),
    )
    assert kept_empty.socketed == []

    # Pinned with a jewel the goal has no use for: the socket stays allocated all the same.
    witch.set_tree([])
    near, *_ = sockets(witch)
    witch.allocate(near["id"])
    slot = socket_slot(witch, near["id"])["name"]
    # 힘(+10 Str)은 생명력→기절 한계치(StunThreshold)를 올려 유틸리티 보호 대상이 되므로,
    # Arc 주문 시전자에게 딜·유틸리티가 모두 0인 순수 근접 모드로 "목표에 무관한 주얼"을 구성한다.
    witch.equip(
        slot,
        raw="Rarity: RARE\nIdle Shard\nCrimson Jewel\n10% increased Physical Damage with Axes",
    )
    start = witch.save_xml()
    damage_only = Goal({"CombinedDPS": 1.0})
    search_tree(
        witch,
        damage_only,
        TreeSearchOptions(horizon=4, refinements=1, locked_sockets=frozenset({slot})),
    )
    assert socket_slot(witch, near["id"])["active"]
    # From the same start, not kept, the socket is handed back as doing nothing for the goal.
    witch.load_xml(start)
    search_tree(witch, damage_only, TreeSearchOptions(horizon=4, refinements=1))
    assert not socket_slot(witch, near["id"])["active"]


def test_jewel_that_rewrites_the_tree_is_left_alone_unless_ruled_out(
    witch: Engine,
) -> None:
    near, *_ = sockets(witch)
    witch.allocate(near["id"])
    slot = socket_slot(witch, near["id"])["name"]
    witch.equip(slot, unique="Glorious Vanity")

    # No what-if can judge it or anything in its place: it stays, and the rest is searched.
    result = search_jewels(witch, GOAL, QUICK)
    assert result.left_alone == [slot]
    assert socket_slot(witch, near["id"])["item"]["title"] == "Glorious Vanity"

    # Ruled out, it is taken out and the socket searched empty.
    result = search_jewels(
        witch,
        GOAL,
        JewelSearchOptions(
            bases=2, rounds=1, excluded_uniques=frozenset({"Glorious Vanity"})
        ),
    )
    assert result.left_alone == [] and result.ruled_out == [(slot, "Glorious Vanity")]
    assert (
        socket_slot(witch, near["id"]).get("item", {}).get("title") != "Glorious Vanity"
    )
