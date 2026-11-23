"""tree.*: listing passive nodes and changing the allocation."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine, EngineCommandError

from ..helpers import (
    START_TYPES,
    allocated_ids,
    nearest,
    neighbour,
    reachable,
    sockets,
)


def start_ids(engine: Engine) -> list[int]:
    return sorted(
        node["id"]
        for node in engine.nodes(allocated=True)
        if node["type"] in START_TYPES
    )


def test_nodes_describe_the_whole_tree(engine: Engine) -> None:
    engine.set_class("Witch")
    nodes = engine.nodes()
    assert len(nodes) > 2000
    by_type: dict[str, int] = {}
    for node in nodes:
        by_type[node["type"]] = by_type.get(node["type"], 0) + 1
        assert isinstance(node["id"], int) and isinstance(node["stats"], list)
    assert (
        by_type["Keystone"] > 30
        and by_type["Notable"] > 500
        and by_type["Mastery"] > 100
    )
    starts = [node for node in nodes if node["allocated"]]
    assert [node["type"] for node in starts] == ["ClassStart"]
    mastery = next(node for node in nodes if node["type"] == "Mastery")
    assert mastery["stats"] == [] and len(mastery["effects"]) > 1
    assert all(effect["stats"] for effect in mastery["effects"])


def test_node_filters(engine: Engine) -> None:
    engine.set_class("Witch")
    neighbours = engine.nodes(allocated=False, max_path_dist=1)
    assert 0 < len(neighbours) < 10
    assert all(node["pathDist"] == 1 for node in neighbours)
    keystones = engine.nodes(types=["Keystone"])
    assert keystones and all(node["type"] == "Keystone" for node in keystones)


def test_allocate_takes_the_shortest_path(engine: Engine) -> None:
    engine.set_class("Witch")
    notable = nearest(engine, "Notable", min_dist=2)
    result = engine.allocate(notable["id"])
    assert len(result["allocated"]) == notable["pathDist"]
    assert result["allocated"][-1] == notable["id"]
    assert result["points"]["used"] == notable["pathDist"]
    assert sorted(allocated_ids(engine)) == sorted(result["allocated"])


def test_nodes_can_list_the_path_that_allocating_takes(engine: Engine) -> None:
    engine.set_class("Witch")
    assert all("path" not in node for node in engine.nodes(max_path_dist=4))

    listed = engine.nodes(max_path_dist=4, paths=True)
    waiting = [node for node in listed if not node["allocated"]]
    assert len(waiting) < len(listed) and len(waiting) > 10
    for node in listed:
        if node["allocated"]:
            assert "path" not in node
        else:
            assert len(node["path"]) == node["pathDist"]
            assert node["path"][-1] == node["id"]

    # The path is what allocating really takes, in that order.
    notable = nearest(engine, "Notable", min_dist=3)
    path = next(
        node["path"]
        for node in engine.nodes(types=["Notable"], paths=True)
        if node["id"] == notable["id"]
    )
    assert len(path) >= 3 and engine.allocate(notable["id"])["allocated"] == path


def test_allocating_a_node_changes_the_stats(engine: Engine) -> None:
    engine.set_class("Witch")
    intelligence = engine.evaluate(["Int"])["stats"]["Int"]
    node = min(
        (
            node
            for node in engine.nodes(allocated=False)
            if node["stats"] == ["+10 to Intelligence"] and "pathDist" in node
        ),
        key=lambda node: (node["pathDist"], node["id"]),
    )
    engine.allocate(node["id"])
    assert engine.evaluate(["Int"])["stats"]["Int"] == intelligence + 10


def test_automatic_level_follows_the_tree_and_the_stats_belong_to_it(
    engine: Engine,
) -> None:
    # PoB applies a re-derived level one recalculation late; the bridge must not hand out those stale numbers.
    engine.set_class("Witch")
    assert engine.summary()["levelAutoMode"] is True
    engine.allocate(nearest(engine, "Notable", min_dist=4)["id"])
    summary = engine.summary()
    assert summary["level"] > 1
    stats = engine.evaluate(["Life", "Mana", "Int"])["stats"]

    engine.load_xml(engine.save_xml())
    assert engine.summary()["level"] == summary["level"]
    assert engine.evaluate(["Life", "Mana", "Int"])["stats"] == stats


def test_deallocate_removes_dependent_nodes(engine: Engine) -> None:
    engine.set_class("Witch")
    notable = nearest(engine, "Notable", min_dist=3)
    path = engine.allocate(notable["id"])["allocated"]
    result = engine.deallocate(path[0])
    assert sorted(result["deallocated"]) == sorted(path)
    assert result["points"]["used"] == 0
    assert allocated_ids(engine) == []


def test_invalid_allocations_are_rejected(engine: Engine) -> None:
    engine.set_class("Witch")
    start = next(node for node in engine.nodes(allocated=True))
    neighbour = engine.nodes(allocated=False, max_path_dist=1)[0]
    engine.allocate(neighbour["id"])
    for call, argument in (
        (engine.allocate, start["id"]),
        (engine.allocate, neighbour["id"]),
        (engine.allocate, 1),
        (engine.deallocate, start["id"]),
    ):
        with pytest.raises(EngineCommandError) as raised:
            call(argument)
        assert raised.value.code == "invalid_argument"
    unallocated = nearest(engine, "Notable")
    with pytest.raises(EngineCommandError) as raised:
        engine.deallocate(unallocated["id"])
    assert raised.value.code == "invalid_argument"
    assert allocated_ids(engine) == [neighbour["id"]]


def test_mastery_needs_an_effect_and_can_change_it(engine: Engine) -> None:
    engine.set_class("Witch")
    mastery = nearest(engine, "Mastery")
    first, second = mastery["effects"][0], mastery["effects"][1]
    with pytest.raises(EngineCommandError) as raised:
        engine.allocate(mastery["id"])
    assert raised.value.code == "invalid_argument"
    with pytest.raises(EngineCommandError) as raised:
        engine.allocate(mastery["id"], mastery_effect=1)
    assert raised.value.code == "invalid_argument"
    assert allocated_ids(engine) == []

    result = engine.allocate(mastery["id"], mastery_effect=first["id"])
    assert len(result["allocated"]) == mastery["pathDist"]
    chosen = next(node for node in engine.nodes(allocated=True, types=["Mastery"]))
    assert (chosen["id"], chosen["selectedEffect"], chosen["stats"]) == (
        mastery["id"],
        first["id"],
        first["stats"],
    )

    engine.allocate(mastery["id"], mastery_effect=second["id"])
    chosen = next(node for node in engine.nodes(allocated=True, types=["Mastery"]))
    assert (chosen["selectedEffect"], chosen["stats"]) == (
        second["id"],
        second["stats"],
    )
    assert engine.summary()["points"]["used"] == mastery["pathDist"]


def test_set_tree_applies_exactly_the_requested_allocation(engine: Engine) -> None:
    engine.set_class("Witch")
    mastery = nearest(engine, "Mastery")
    effect = mastery["effects"][0]["id"]
    engine.allocate(mastery["id"], mastery_effect=effect)
    engine.allocate(nearest(engine, "Keystone")["id"])
    wanted = sorted(allocated_ids(engine))
    stats = engine.evaluate(["Life", "Mana", "Int", "Str", "Dex"])["stats"]

    engine.new_build()
    result = engine.set_tree(
        wanted,
        mastery_effects={mastery["id"]: effect},
        class_name="Witch",
        ascendancy="Elementalist",
    )
    assert result["points"]["used"] == len(wanted)
    assert sorted(allocated_ids(engine)) == wanted
    summary = engine.summary()
    assert (summary["className"], summary["ascendClassName"]) == (
        "Witch",
        "Elementalist",
    )
    assert engine.evaluate(["Life", "Mana", "Int", "Str", "Dex"])["stats"] == stats


def test_set_tree_refuses_unreachable_nodes_and_keeps_the_old_tree(
    engine: Engine,
) -> None:
    engine.set_class("Witch")
    notable = nearest(engine, "Notable", min_dist=2)
    path = engine.allocate(notable["id"])["allocated"]
    far_away = max(
        reachable(engine, "Notable"), key=lambda node: (node["pathDist"], node["id"])
    )
    mastery = nearest(engine, "Mastery")
    before = engine.evaluate(["Life", "Mana", "Int"])["stats"]

    with pytest.raises(EngineCommandError) as raised:
        engine.set_tree(path + [far_away["id"], mastery["id"]])
    assert raised.value.code == "invalid_tree"
    dropped = {
        entry["id"]: entry["reason"] for entry in raised.value.details["dropped"]
    }
    assert dropped == {
        far_away["id"]: "not connected to the class start",
        mastery["id"]: "mastery without a selected effect",
    }
    assert sorted(allocated_ids(engine)) == sorted(path)
    assert engine.evaluate(["Life", "Mana", "Int"])["stats"] == before

    with pytest.raises(EngineCommandError) as raised:
        engine.set_tree(path + [7])
    assert raised.value.code == "invalid_argument"
    assert sorted(allocated_ids(engine)) == sorted(path)


def test_ascendancy_nodes_are_allocated_like_any_other(engine: Engine) -> None:
    engine.set_class("Witch", "Elementalist")
    ascendancy_nodes = [
        node
        for node in engine.nodes(allocated=False, max_path_dist=1)
        if "ascendancy" in node
    ]
    assert ascendancy_nodes
    result = engine.allocate(ascendancy_nodes[0]["id"])
    assert (result["points"]["ascendancyUsed"], result["points"]["used"]) == (1, 0)
    # Switching ascendancy drops the nodes of the old one, as it does in the app.
    assert engine.set_class("Witch", "Necromancer")["points"]["ascendancyUsed"] == 0


def test_set_tree_refuses_start_nodes(engine: Engine) -> None:
    # PoB allocates every id it is handed. A foreign start node would connect passives the character
    # cannot reach, or a second ascendancy.
    engine.set_class("Marauder")
    marauder = start_ids(engine) + [neighbour(engine)["id"]]
    engine.set_class("Witch", "Necromancer")
    necromancer = [
        next(
            node["id"]
            for node in engine.nodes(allocated=True, types=["AscendClassStart"])
        ),
        next(
            node["id"]
            for node in engine.nodes(allocated=False, max_path_dist=1)
            if node.get("ascendancy") == "Necromancer"
        ),
    ]
    engine.set_class("Witch", "Elementalist")
    starts = start_ids(engine)
    own = neighbour(engine)["id"]
    engine.allocate(own)

    for nodes in (marauder, necromancer, starts + [own]):
        with pytest.raises(EngineCommandError) as raised:
            engine.set_tree(nodes)
        assert raised.value.code == "invalid_argument"
        assert "start node" in raised.value.message
    assert allocated_ids(engine) == [own]
    assert start_ids(engine) == starts


def test_set_tree_refuses_an_effect_for_a_mastery_outside_the_tree(
    engine: Engine,
) -> None:
    engine.set_class("Witch")
    mastery = nearest(engine, "Mastery")
    path = engine.allocate(mastery["id"], mastery_effect=mastery["effects"][0]["id"])[
        "allocated"
    ]
    without_mastery = [node for node in path if node != mastery["id"]]
    with pytest.raises(EngineCommandError) as raised:
        engine.set_tree(
            without_mastery,
            mastery_effects={mastery["id"]: mastery["effects"][0]["id"]},
        )
    assert raised.value.code == "invalid_argument"
    assert allocated_ids(engine) == sorted(path)


def test_only_one_option_of_a_multiple_choice_passive(engine: Engine) -> None:
    engine.set_class("Scion", "Ascendant")
    option = min(
        (
            node
            for node in engine.nodes(allocated=False)
            if node.get("multipleChoiceOption") and "pathDist" in node
        ),
        key=lambda node: (node["pathDist"], node["id"]),
    )
    path = engine.allocate(option["id"])["allocated"]
    points = engine.summary()["points"]
    sibling = min(
        (
            node
            for node in engine.nodes(allocated=False, max_path_dist=1)
            if node.get("multipleChoiceOption")
        ),
        key=lambda node: node["id"],
    )
    with pytest.raises(EngineCommandError) as raised:
        engine.set_tree(path + [sibling["id"]])
    assert raised.value.code == "invalid_argument"
    assert "options of the same passive" in raised.value.message
    assert allocated_ids(engine) == sorted(path)

    # Allocating the other option swaps them, as a click in PoB does, and says so.
    result = engine.allocate(sibling["id"])
    assert (result["allocated"], result["deallocated"]) == (
        [sibling["id"]],
        [option["id"]],
    )
    assert result["points"] == points


def test_refused_set_tree_leaves_the_bloodline_alone(engine: Engine) -> None:
    # PoB's own undo state does not record the secondary ascendancy; restoring a tree must not lose it.
    bloodline = engine.classes()["secondaryAscendancies"][0]
    engine.set_class("Witch", "Elementalist", bloodline["name"])
    node = min(
        (
            node
            for node in engine.nodes(allocated=False, max_path_dist=1)
            if node.get("ascendancy") == bloodline["internalName"]
        ),
        key=lambda node: node["id"],
    )
    engine.allocate(node["id"])
    tree, starts = allocated_ids(engine), start_ids(engine)
    assert engine.summary()["points"]["secondaryAscendancyUsed"] == 1

    far_away = max(
        reachable(engine, "Notable"), key=lambda node: (node["pathDist"], node["id"])
    )
    with pytest.raises(EngineCommandError) as raised:
        engine.set_tree(tree + [far_away["id"]])
    assert raised.value.code == "invalid_tree"
    engine.set_tree(tree)
    for _ in range(2):
        summary = engine.summary()
        assert summary["secondaryAscendClassName"] == bloodline["name"]
        assert summary["points"]["secondaryAscendancyUsed"] == 1
        assert (allocated_ids(engine), start_ids(engine)) == (tree, starts)
        engine.load_xml(engine.save_xml())


def test_intuitive_leap_lets_passives_in_its_radius_be_taken_alone(
    engine: Engine,
) -> None:
    engine.set_class("Witch")
    socket = sockets(engine, "none")[0]["id"]
    engine.allocate(socket)
    distance = {
        node["id"]: node["pathDist"]
        for node in engine.nodes(allocated=False)
        if node.get("pathDist", 0) >= 2
    }
    engine.equip(f"Jewel {socket}", unique="Intuitive Leap")
    covered = [
        node
        for node in engine.nodes(allocated=False, max_path_dist=1)
        if node["id"] in distance
    ]
    assert covered
    node = max(covered, key=lambda node: (distance[node["id"]], node["id"]))

    tree = allocated_ids(engine)
    result = engine.allocate(node["id"])
    assert result["allocated"] == [node["id"]]
    assert result["points"]["used"] == len(tree) + 1
    with_leap = sorted(tree + [node["id"]])
    assert allocated_ids(engine) == with_leap

    # The unconnected passive is part of the tree for set_tree and for saving ...
    engine.set_tree(with_leap)
    engine.load_xml(engine.save_xml())
    assert allocated_ids(engine) == with_leap
    # ... and falls away with the jewel that held it up.
    assert engine.unequip(f"Jewel {socket}")["deallocated"] == [node["id"]]
    assert allocated_ids(engine) == tree


def test_points_available_follow_pobs_own_level_estimate(engine: Engine) -> None:
    # PoB keeps the budget to itself; in automatic level mode it shows the lowest level that affords
    # the allocated passives. The budget reported here has to agree with that at every step.
    engine.set_class("Witch")
    points = engine.summary()["points"]
    assert (points["available"], points["used"]) == (0, 0)
    assert (points["ascendancyAvailable"], points["secondaryAscendancyAvailable"]) == (
        8,
        8,
    )
    exact = 0
    while engine.summary()["points"]["used"] < 100:
        engine.allocate(nearest(engine, "Notable")["id"])
        summary = engine.summary()
        points = summary["points"]
        assert points["available"] >= points["used"], summary
        if summary["level"] > 1:
            # One level lower would not have been enough.
            lower = engine.set_level(summary["level"] - 1)["points"]["available"]
            assert lower < points["used"], summary
            exact += 1
            # Back to automatic levelling, which set_level switched off.
            engine.load_xml(_with_automatic_level(engine.save_xml()))
    assert exact > 20

    # At the level cap: 99 levels, 23 quest points and what the build grants itself.
    points = engine.set_level(100)["points"]
    assert points["available"] == 99 + 23 + points["extra"]


def _with_automatic_level(xml: str) -> str:
    assert 'characterLevelAutoMode="false"' in xml
    return xml.replace(
        'characterLevelAutoMode="false"', 'characterLevelAutoMode="true"'
    )


def test_nodes_tell_what_allocating_them_costs(engine: Engine) -> None:
    bloodline = engine.classes()["secondaryAscendancies"][0]
    engine.set_class("Witch", "Elementalist", bloodline["name"])
    notable = nearest(engine, "Notable", min_dist=3)
    assert notable["cost"] == {"passive": notable["pathDist"]}

    ascendancy = min(
        (
            node
            for node in engine.nodes(allocated=False, types=["Notable"])
            if node.get("ascendancy") == "Elementalist"
        ),
        key=lambda node: (node["pathDist"], node["id"]),
    )
    assert ascendancy["cost"] == {"ascendancy": ascendancy["pathDist"]}
    # A bloodline passive is paid from both ascendancy budgets, as PoB counts it.
    inherited = min(
        (
            node
            for node in engine.nodes(allocated=False, max_path_dist=1)
            if node.get("ascendancy") == bloodline["internalName"]
        ),
        key=lambda node: node["id"],
    )
    assert inherited["cost"] == {"ascendancy": 1, "secondaryAscendancy": 1}

    # What a node costs is what allocating it takes from the budgets.
    before = engine.summary()["points"]
    for node in (notable, ascendancy, inherited):
        engine.allocate(node["id"])
    after = engine.summary()["points"]
    assert after["used"] - before["used"] == notable["pathDist"]
    assert (
        after["ascendancyUsed"] - before["ascendancyUsed"] == ascendancy["pathDist"] + 1
    )
    assert after["secondaryAscendancyUsed"] - before["secondaryAscendancyUsed"] == 1

    described = {node["id"]: node for node in engine.nodes()}
    assert described[notable["id"]]["cost"] == {}
    unreachable = next(node for node in described.values() if "pathDist" not in node)
    assert "cost" not in unreachable


def test_option_passives_are_free_and_name_what_they_are_an_option_of(
    engine: Engine,
) -> None:
    engine.set_class("Scion", "Ascendant")
    options = [node for node in engine.nodes() if node.get("multipleChoiceOption")]
    assert options and all("optionOf" in node for node in options)
    option = min(
        (node for node in options if "pathDist" in node),
        key=lambda node: (node["pathDist"], node["id"]),
    )
    # The option itself costs nothing; the passive it belongs to and the way there do.
    assert option["cost"] == {"ascendancy": option["pathDist"] - 1}
    path = engine.allocate(option["id"])["allocated"]
    assert option["optionOf"] in path
    assert engine.summary()["points"]["ascendancyUsed"] == option["pathDist"] - 1
    siblings = [
        node
        for node in engine.nodes(allocated=False, max_path_dist=1)
        if node.get("optionOf") == option["optionOf"]
    ]
    assert siblings and all(node["cost"] == {} for node in siblings)


def test_allocated_nodes_name_what_goes_with_them(engine: Engine) -> None:
    engine.set_class("Witch")
    notable = nearest(engine, "Notable", min_dist=3)
    path = engine.allocate(notable["id"])["allocated"]
    described = {node["id"]: node for node in engine.nodes(allocated=True)}
    assert sorted(described[path[0]]["dependents"]) == sorted(path[1:])
    assert described[notable["id"]]["dependents"] == []
    assert engine.deallocate(path[1])["deallocated"] == sorted(
        [path[1], *described[path[1]]["dependents"]]
    )
