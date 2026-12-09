"""Native ascendancy budgets for interactive passive allocation."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root
from pob_ai.games import GameId

from ..helpers import allocated_ids


def _allocate_neighbours(engine: Engine, ascendancy: str, count: int) -> None:
    for _ in range(count):
        next_node = next(
            node
            for node in engine.nodes(
                allocated=False, max_path_dist=1, ascendancy=ascendancy
            )
            if node.get("cost", {}).get("ascendancy") == 1
        )
        engine.allocate(next_node["id"])


@pytest.mark.parametrize(
    ("game", "class_name", "ascendancy"),
    [
        ("poe1", "Witch", "Elementalist"),
        pytest.param(
            "poe2",
            "Sorceress",
            "Stormweaver",
            marks=pytest.mark.skipif(
                not (default_poe2_repo_root() / "src/HeadlessWrapper.lua").is_file(),
                reason="requires a PoB2 checkout",
            ),
        ),
    ],
)
def test_ascendancy_allocation_counts_the_entire_path(
    game: GameId, class_name: str, ascendancy: str
) -> None:
    with Engine(game=game, workers=1) as engine:
        engine.new_build()
        engine.set_class(class_name, ascendancy)
        _allocate_neighbours(engine, ascendancy, 7)
        before = engine.summary()["points"]
        assert before["ascendancyUsed"] == 7 and before["ascendancyAvailable"] == 8
        path_node = next(
            node
            for node in engine.nodes(allocated=False, ascendancy=ascendancy)
            if node.get("cost", {}).get("ascendancy") == 2
        )
        nodes_before = allocated_ids(engine)
        hover = engine.node_delta(path_node["id"], ["Life"])
        assert "exceeding limit (7/8)" in hover["reason"] and hover["pathIds"] == []
        with pytest.raises(
            EngineCommandError, match=r"requires 2 ascendancy .*\(7/8\)"
        ):
            engine.allocate(path_node["id"], weapon_set=0 if game == "poe2" else None)
        assert allocated_ids(engine) == nodes_before
        assert engine.summary()["points"] == before

        _allocate_neighbours(engine, ascendancy, 1)
        assert engine.summary()["points"]["ascendancyUsed"] == 8
        next_node = next(
            node
            for node in engine.nodes(allocated=False, ascendancy=ascendancy)
            if node.get("cost", {}).get("ascendancy") == 1
        )
        with pytest.raises(
            EngineCommandError, match=r"requires 1 ascendancy .*\(8/8\)"
        ):
            engine.allocate(next_node["id"])
        assert engine.summary()["points"]["ascendancyUsed"] == 8


def test_bloodline_shares_the_cap_and_legacy_tree_can_be_repaired(
    engine: Engine,
) -> None:
    engine.set_class("Witch", "Elementalist", "Farrul Bloodline")
    _allocate_neighbours(engine, "Elementalist", 6)
    bloodline = engine.nodes(allocated=False, ascendancy="Farrul")
    will = next(node for node in bloodline if node["name"] == "Farrul's Will")
    assert will["cost"] == {"ascendancy": 2, "secondaryAscendancy": 2}
    points = engine.allocate(will["id"])["points"]
    assert points["ascendancyUsed"] == 8 and points["secondaryAscendancyUsed"] == 2

    bloodline = engine.nodes(allocated=False, ascendancy="Farrul")
    paid = next(
        node
        for node in bloodline
        if node.get("cost", {}).get("secondaryAscendancy") == 1
    )
    with pytest.raises(EngineCommandError, match=r"requires 1 ascendancy .*\(8/8\)"):
        engine.allocate(paid["id"])
    options = [node for node in bloodline if node.get("optionOf") == will["id"]]
    assert len(options) >= 2 and all(option["cost"] == {} for option in options)
    assert engine.allocate(options[0]["id"])["points"] == points

    # Stage and reimport an allocation saved before the interactive cap was enforced.
    engine.set_tree([*allocated_ids(engine), paid["id"]])
    engine.load_xml(engine.save_xml())
    assert engine.summary()["points"]["ascendancyUsed"] == 9

    regular = next(
        node
        for node in engine.nodes(allocated=False, max_path_dist=1)
        if node.get("cost") == {"passive": 1}
    )
    assert engine.allocate(regular["id"])["points"]["ascendancyUsed"] == 9
    swapped = engine.allocate(options[1]["id"])
    assert options[0]["id"] in swapped["deallocated"]
    assert swapped["points"]["ascendancyUsed"] == 9
    assert engine.deallocate(paid["id"])["points"]["ascendancyUsed"] == 8
