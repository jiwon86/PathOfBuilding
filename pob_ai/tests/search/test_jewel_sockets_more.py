"""Composing jewel candidates and completing socket changes in the real engine."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine
from pob_ai.search import (
    BuildSearchOptions,
    Goal,
    JewelSearchOptions,
    RareQuality,
    SearchError,
    TreeSearchOptions,
    balanced_goal,
    search_build,
    search_jewels,
    search_tree,
)
from pob_ai.search.tree import _Snapshot, _TreeSearch

from ..helpers import RARE_JEWEL, allocated_ids, sockets


def test_default_jewel_search_composes_every_supported_base(witch: Engine) -> None:
    socket = sockets(witch)[0]["id"]
    eligible = {
        base["name"]
        for base in witch.item_bases(f"Jewel {socket}")
        if base.get("subType") in (None, "Abyss")
    }
    assert {"Cobalt Jewel", "Searching Eye Jewel"} <= eligible

    result = search_jewels(
        witch,
        Goal({"Life": 1}),
        JewelSearchOptions(rares=RareQuality(prefixes=1, suffixes=0), uniques=False),
    )

    assert set(result.composed) == eligible


def test_jewel_with_no_gain_is_not_a_stand_in(engine: Engine) -> None:
    # The default attack has DPS. Without a minion skill, minion DPS is zero.
    options = JewelSearchOptions(bases=1, uniques=False)
    result = search_jewels(engine, Goal({"Minion.CombinedDPS": 1}), options)

    assert result.fitness_before == result.fitness == 0
    assert result.socket_jewel is None


def _take_socket(engine: Engine) -> tuple[_TreeSearch, _Snapshot, str, int]:
    # Isolate cleanup from the tree search's choice of branches.
    goal = Goal({"Life": 1})
    options = TreeSearchOptions(socket_jewel={"raw": RARE_JEWEL})
    search = _TreeSearch(engine, goal, options)
    before = search._snapshot()
    assert isinstance(before, _Snapshot)
    socket = sockets(engine, "none")[0]
    node = socket["id"]
    slot = f"Jewel {node}"
    (addition,) = search._socket_additions(
        socket, socket["pathDist"], {"addNodes": [node], "includePath": True}
    )
    predicted = engine.what_if([addition.case], stats=goal.stats)["results"][0]["stats"]
    search._commit(addition, goal.fitness(predicted))
    entry = engine.get_item(slot)
    assert entry["active"] and "item" in entry
    return search, before, slot, node


def test_finishing_tree_search_clears_the_jewel_of_a_discarded_socket(
    witch: Engine,
) -> None:
    search, _, slot, node = _take_socket(witch)
    witch.deallocate(node)
    entry = witch.get_item(slot)
    assert not entry["active"] and "item" in entry

    result = search._finish()

    assert slot not in result.socketed
    assert "item" not in witch.get_item(slot)


def test_restoring_tree_search_clears_the_jewel_of_a_rolled_back_socket(
    witch: Engine,
) -> None:
    search, before, slot, _ = _take_socket(witch)

    search._restore(before)

    assert allocated_ids(witch) == sorted(before.nodes)
    entry = witch.get_item(slot)
    assert not entry["active"] and "item" not in entry


def test_exclusion_cannot_disconnect_a_locked_jewel_socket(witch: Engine) -> None:
    witch.set_level(20)
    socket = next(node for node in sockets(witch, "none") if node["pathDist"] > 1)
    slot = f"Jewel {socket['id']}"
    path = witch.allocate(socket["id"])["allocated"]
    prerequisite = path[-2]
    witch.equip(slot, raw=RARE_JEWEL)
    before = witch.get_item(slot)
    assert before["active"]
    passives = allocated_ids(witch)

    with pytest.raises(SearchError):
        search_tree(
            witch,
            Goal({"Life": 1}),
            TreeSearchOptions(
                excluded=frozenset({prerequisite}),
                locked_sockets=frozenset({slot}),
                refinements=0,
            ),
        )

    assert allocated_ids(witch) == passives
    assert witch.get_item(slot) == before


def test_build_search_passes_the_composed_jewel_to_the_tree(witch: Engine) -> None:
    options = BuildSearchOptions(
        tree=TreeSearchOptions(horizon=4, refinements=0),
        jewels=JewelSearchOptions(bases=2, uniques=False, rounds=1),
        rounds=1,
        parts=("jewels", "tree"),
    )

    result = search_build(witch, balanced_goal(), options)

    (search_round,) = result.rounds
    assert search_round.jewels is not None
    assert search_round.jewels.socket_jewel is not None
    assert search_round.tree is not None and search_round.tree.socketed
    base = search_round.jewels.socket_jewel["craft"]["base"]
    for slot in search_round.tree.socketed:
        entry = witch.get_item(slot)
        assert entry["active"] and entry["item"]["baseName"] == base
