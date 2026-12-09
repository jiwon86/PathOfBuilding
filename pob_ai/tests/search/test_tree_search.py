"""search_tree: spending passive and ascendancy points for a goal, on the latest tree."""

from __future__ import annotations

from dataclasses import dataclass, replace

import pytest

from pob_ai.engine import Engine
from pob_ai.search import (
    Goal,
    Requirement,
    SearchError,
    TreeSearchOptions,
    TreeSearchResult,
    search_tree,
)
from pob_ai.validate import REFUND_UTILITY_STATS, passive_utility_losses

from ..conftest import ARC_LINKS
from ..helpers import START_TYPES, allocated_ids, nearest

LEVEL = 30
DAMAGE = Goal(maximize={"CombinedDPS": 1.0})
QUICK = TreeSearchOptions(horizon=4, refinements=2)


def arc_witch(engine: Engine, level: int = LEVEL) -> Engine:
    engine.new_build()
    engine.set_class("Witch", "Elementalist")
    engine.set_level(level)
    engine.set_skills([{"slot": "Body Armour", "gems": ARC_LINKS}])
    return engine


def fitness(engine: Engine, goal: Goal) -> float:
    return goal.fitness(engine.evaluate(goal.stats)["stats"])


def test_trimming_preserves_mana_for_reserved_build(engine: Engine) -> None:
    engine.set_class("Templar")
    engine.set_level(40)
    engine.equip("Amulet", unique="Astramentis")
    engine.set_skills(
        [
            {"gems": [{"name": name, "level": 1}]}
            for name in ("Arc", "Determination", "Purity of Elements")
        ]
    )
    stats = ["ManaCost", "ManaUnreserved"]
    assert (
        "You do not have enough Mana to use: Arc" in engine.evaluate(stats)["warnings"]
    )
    sovereignty = next(
        n
        for n in engine.nodes(types=["Notable"])
        if n["name"] == "Sovereignty" and "pathDist" in n
    )
    engine.allocate(sovereignty["id"])
    baseline = engine.evaluate(stats)
    assert baseline["stats"]["ManaUnreserved"] >= baseline["stats"]["ManaCost"]

    # 목표에 직접 기여하지 않는 예약 노드도 실제 스킬에 필요할 수 있다.
    search_tree(
        engine,
        Goal(maximize={"ReqStr": 1}),
        TreeSearchOptions(horizon=2, refinements=1),
    )
    final = engine.evaluate(stats)
    assert final["stats"]["ManaUnreserved"] >= final["stats"]["ManaCost"]
    assert set(final["warnings"]) <= set(baseline["warnings"])


@dataclass(frozen=True)
class Searched:
    result: TreeSearchResult
    nodes: list[int]
    xml: str


@pytest.fixture(scope="module")
def searched(shared_engine: Engine) -> Searched:
    """One search for damage on a level 30 Arc witch, shared by the tests that only look at it."""
    result = search_tree(arc_witch(shared_engine), DAMAGE, QUICK)
    return Searched(result, allocated_ids(shared_engine), shared_engine.save_xml())


def test_search_spends_the_points_better_than_taking_the_nearest_notables(
    engine: Engine, searched: Searched
) -> None:
    arc_witch(engine)
    available = engine.summary()["points"]["available"]
    while True:
        notable = nearest(engine, "Notable")
        if engine.summary()["points"]["used"] + notable["pathDist"] > available:
            break
        engine.allocate(notable["id"])
    baseline = fitness(engine, DAMAGE)

    result = searched.result
    assert result.fitness > 1.5 * baseline > 0
    assert result.fitness > result.fitness_before
    points = result.points
    assert points["used"] <= points["available"] == available
    assert 0 < points["ascendancyUsed"] <= points["ascendancyAvailable"]


def test_result_describes_the_build_the_engine_holds(
    engine: Engine, searched: Searched
) -> None:
    engine.load_xml(searched.xml)
    result = searched.result
    assert result.fitness == fitness(engine, DAMAGE)
    assert result.points == engine.summary()["points"]
    assert result.warnings == engine.evaluate()["warnings"]
    assert result.shortfalls == {}

    # Replaying the moves gives the same tree.
    held: set[int] = set()
    for move in result.moves:
        if move.kind == "allocate":
            held |= set(move.nodes)
        else:
            held -= set(move.nodes)
    assert sorted(held) == searched.nodes == allocated_ids(engine)


def test_every_move_was_predicted_exactly_and_additions_only_improve(
    searched: Searched,
) -> None:
    result = searched.result
    assert result.mispredictions == []
    previous = result.fitness_before
    for move in result.moves:
        if move.kind == "allocate":
            assert move.fitness > previous, move
        previous = move.fitness
    assert previous == result.fitness


def test_search_is_repeatable(engine: Engine, searched: Searched) -> None:
    result = search_tree(arc_witch(engine), DAMAGE, QUICK)
    assert allocated_ids(engine) == searched.nodes
    assert result.fitness == searched.result.fitness
    assert result.moves == searched.result.moves


def test_requirements_steer_the_search(engine: Engine, searched: Searched) -> None:
    engine.load_xml(searched.xml)
    life_for_damage = engine.evaluate(["Life"])["stats"]["Life"]
    sturdy = Goal(
        maximize={"CombinedDPS": 1.0},
        requirements=(Requirement("Life", life_for_damage + 200, tolerance=50),),
    )
    result = search_tree(arc_witch(engine), sturdy, QUICK)
    life = engine.evaluate(["Life"])["stats"]["Life"]
    assert life > life_for_damage
    assert result.shortfalls.get("Life", 0) == max(0, life_for_damage + 200 - life)
    assert allocated_ids(engine) != searched.nodes


def test_goal_idle_passives_keep_measured_utility_unless_rebuilding(
    engine: Engine,
) -> None:
    arc_witch(engine)
    node = next(
        node
        for node in engine.nodes(allocated=False, types=["Notable"])
        if node["name"] == "Deep Wisdom"
    )
    allocated = engine.allocate(node["id"])["allocated"]
    answer = engine.what_if(
        [{"removeNodes": [allocated[0]], "includeDependents": True}],
        stats=(*DAMAGE.stats, *REFUND_UTILITY_STATS),
    )
    before, after = answer["base"]["stats"], answer["results"][0]["stats"]
    assert DAMAGE.fitness(before) == DAMAGE.fitness(after)
    assert "ManaRegenRecovery" in passive_utility_losses(before, after)
    original = engine.save_xml()

    result = search_tree(engine, DAMAGE, QUICK)
    assert set(allocated) <= set(allocated_ids(engine))
    assert result.fitness > result.fitness_before

    engine.load_xml(original)
    free = replace(QUICK, preserve_passive_utility=False)
    result = search_tree(engine, DAMAGE, free)
    assert result.moves[0].kind == "remove" and set(result.moves[0].nodes) == set(
        allocated
    )

    engine.load_xml(original)
    search_tree(engine, DAMAGE, replace(free, locked=frozenset(allocated)))
    assert set(allocated) <= set(allocated_ids(engine))


def test_refining_never_makes_the_tree_worse(
    engine: Engine, searched: Searched
) -> None:
    grown = search_tree(
        arc_witch(engine), DAMAGE, TreeSearchOptions(horizon=4, refinements=0)
    )
    assert not [move for move in grown.moves if move.kind == "remove"]
    assert searched.result.fitness >= grown.fitness


def test_refining_gives_up_small_branches_only(engine: Engine) -> None:
    # A detour of a dozen points to a notable that adds a little damage, taken before the search.
    arc_witch(engine, level=45)
    far = [
        node
        for node in engine.nodes(allocated=False, types=["Notable"], paths=True)
        if "ascendancy" not in node and 12 <= node.get("pathDist", 0) <= 16
    ]
    cases = [
        {"addNodes": nodes}
        for node in far
        for nodes in (node["path"][:-1], node["path"])
    ]
    answer = engine.what_if(cases, stats=DAMAGE.stats)
    base = DAMAGE.fitness(answer["base"]["stats"])
    reached = [DAMAGE.fitness(outcome["stats"]) for outcome in answer["results"]]
    detour = min(
        ((whole - base) / node["pathDist"], node["id"])
        for node, way, whole in zip(far, reached[0::2], reached[1::2])
        if whole > way
    )[1]
    engine.allocate(detour)
    search_tree(engine, DAMAGE, TreeSearchOptions(horizon=4, refinements=0))
    assert detour in allocated_ids(engine)

    # Per point, the weakest branch of this tree is a large one: most of that detour.
    limit = 4
    branches = [
        node for node in engine.nodes(allocated=True) if node["type"] not in START_TYPES
    ]
    answer = engine.what_if(
        [{"removeNodes": [node["id"]], "includeDependents": True} for node in branches],
        stats=DAMAGE.stats,
    )
    held = DAMAGE.fitness(answer["base"]["stats"])
    weakest = min(
        zip(branches, answer["results"]),
        key=lambda pair: (
            (held - DAMAGE.fitness(pair[1]["stats"]))
            / (1 + len(pair[0]["dependents"])),
            pair[0]["id"],
        ),
    )[0]
    assert 1 + len(weakest["dependents"]) > limit

    # Refining leaves it alone all the same. Giving up a large branch means growing that much of
    # the tree again for a single attempt, and on a whole character the weakest branch per point
    # is often the one everything hangs on.
    lines: list[str] = []
    options = TreeSearchOptions(horizon=4, refinements=2, branch_limit=limit)
    search_tree(engine, DAMAGE, options, progress=lines.append)
    given_up = [
        int(line.rsplit("(", 1)[1].split()[0])
        for line in lines
        if line.startswith("trying without")
    ]
    assert given_up and all(size <= limit for size in given_up)


def test_passives_pob_cannot_model_are_left_out_and_reported(engine: Engine) -> None:
    arc_witch(engine)
    unsupported = min(
        (
            node
            for node in engine.nodes(allocated=False, types=["Notable", "Keystone"])
            if node["unsupported"] and "ascendancy" not in node and "pathDist" in node
        ),
        key=lambda node: (node["pathDist"], node["id"]),
    )
    engine.set_level(max(LEVEL, unsupported["pathDist"] + 5))
    options = TreeSearchOptions(horizon=unsupported["pathDist"], refinements=0)
    result = search_tree(engine, DAMAGE, options)
    assert (unsupported["id"], unsupported["name"]) in result.skipped_unsupported
    taken = [
        node for node in engine.nodes(allocated=True) if node["type"] not in START_TYPES
    ]
    assert taken and not any(node["unsupported"] for node in taken)


def test_ascendant_gets_one_option_per_choice(engine: Engine) -> None:
    engine.new_build()
    engine.set_class("Scion", "Ascendant")
    engine.set_level(LEVEL)
    engine.set_skills([{"slot": "Body Armour", "gems": ARC_LINKS}])
    result = search_tree(engine, DAMAGE, QUICK)
    assert result.mispredictions == []
    options = [node for node in engine.nodes(allocated=True) if "optionOf" in node]
    assert options
    assert len({node["optionOf"] for node in options}) == len(options)
    assert result.points["ascendancyUsed"] <= result.points["ascendancyAvailable"]


def test_reliquarian_cannot_swap_a_locked_ascendancy_option(engine: Engine) -> None:
    engine.set_class("Scion", "Reliquarian")
    engine.set_level(12)
    engine.set_skills([{"gems": [{"name": "Fireball", "level": 1}]}])
    engine.set_config(custom_mods="+150% to all Elemental Resistances")
    nodes = {node["name"]: node for node in engine.nodes() if "optionOf" in node}
    brass_dome = nodes["The Brass Dome"]["id"]
    crown = nodes["Crown of the Inward Eye"]["id"]
    path = frozenset(engine.allocate(brass_dome)["allocated"])
    xml = engine.save_xml()
    goal = Goal(maximize={"FireResist": 1, "Life": 1})

    search_tree(engine, goal, TreeSearchOptions(locked=path, refinements=0))
    assert brass_dome in allocated_ids(engine)
    assert crown not in allocated_ids(engine)

    engine.load_xml(xml)
    result = search_tree(
        engine, goal, TreeSearchOptions(locked=path - {brass_dome}, refinements=0)
    )
    assert crown in allocated_ids(engine)
    assert brass_dome not in allocated_ids(engine)
    assert not any(
        move.kind == "remove" and brass_dome in move.nodes for move in result.moves
    )


def test_search_needs_a_build_whose_objective_can_move(engine: Engine) -> None:
    # Arc deals no damage over time, so nothing could be seen to improve this goal.
    arc_witch(engine)
    with pytest.raises(SearchError) as raised:
        search_tree(engine, Goal(maximize={"TotalDotDPS": 1.0}), QUICK)
    assert "objective is zero" in str(raised.value)
    assert allocated_ids(engine) == []


def test_search_refuses_a_tree_that_is_already_overspent(engine: Engine) -> None:
    arc_witch(engine, level=LEVEL)
    engine.allocate(nearest(engine, "Notable", min_dist=3)["id"])
    engine.set_level(2)
    tree = allocated_ids(engine)
    with pytest.raises(SearchError) as raised:
        search_tree(engine, DAMAGE, QUICK)
    assert "more passives allocated" in str(raised.value)
    assert allocated_ids(engine) == tree


def test_caller_can_rule_out_passives(engine: Engine, searched: Searched) -> None:
    # A notable the free search took, and the small passive before it that it hangs on.
    engine.load_xml(searched.xml)
    taken = {node["id"]: node for node in engine.nodes(allocated=True)}
    step = min(
        (
            node
            for node in taken.values()
            if node["type"] == "Normal"
            and any(taken[other]["type"] == "Notable" for other in node["dependents"])
        ),
        key=lambda node: (len(node["dependents"]), node["id"]),
    )
    notable = next(
        other for other in step["dependents"] if taken[other]["type"] == "Notable"
    )
    excluding = TreeSearchOptions(
        horizon=4, refinements=2, excluded=frozenset({step["id"]})
    )

    # The build that has it gives it back first, with what hangs on it ...
    result = search_tree(engine, DAMAGE, excluding)
    assert result.ruled_out == [(step["id"], step["name"])]
    first = result.moves[0]
    assert first.kind == "remove" and {step["id"], notable} <= set(first.nodes)
    assert step["id"] not in allocated_ids(engine)
    assert result.fitness == fitness(engine, DAMAGE)
    assert result.points["used"] <= result.points["available"]

    # ... and a search from scratch neither takes it nor goes through it for the notable.
    result = search_tree(arc_witch(engine), DAMAGE, excluding)
    assert result.ruled_out == [] and allocated_ids(engine)
    assert step["id"] not in allocated_ids(engine)

    # Ruling it out while a locked passive hangs on it is a contradiction; the tree stays.
    engine.load_xml(searched.xml)
    conflicting = TreeSearchOptions(
        locked=frozenset({notable}), excluded=frozenset({step["id"]})
    )
    with pytest.raises(SearchError) as raised:
        search_tree(engine, DAMAGE, conflicting)
    assert "locked" in str(raised.value)
    assert allocated_ids(engine) == searched.nodes
