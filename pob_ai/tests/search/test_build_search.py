"""search_build: supports, equipment and passives searched in rounds, from a seed."""

from __future__ import annotations

from dataclasses import replace

import pytest

from pob_ai.engine import Engine, blocking_warnings
from pob_ai.search import (
    EQUIPMENT_SLOTS,
    PARTS,
    BuildSearchOptions,
    BuildSeed,
    GearSearchOptions,
    Goal,
    JewelSearchOptions,
    Requirement,
    SearchError,
    SupportSearchOptions,
    TreeSearchOptions,
    search_build,
)

from ..helpers import allocated_ids, melee_with_a_tincture

GOAL = Goal(
    maximize={"CombinedDPS": 1.0, "TotalEHP": 0.5},
    requirements=(
        *(
            Requirement(f"{element}Resist", 75, tolerance=15)
            for element in ("Fire", "Cold", "Lightning")
        ),
        *(
            Requirement(attribute, f"Req{attribute}", tolerance=10)
            for attribute in ("Str", "Dex", "Int")
        ),
    ),
)
SEED = BuildSeed(
    class_name="Witch",
    ascendancy="Elementalist",
    level=40,
    skills=[
        {"slot": "Body Armour", "gems": [{"name": "Arc"}]},
        {"label": "aura", "gems": [{"name": "Herald of Thunder"}]},
    ],
    config={"enemyIsBoss": "None"},
    name="searched build",
)
# Small enough to run in a test, large enough that every search has something to do.
OPTIONS = BuildSearchOptions(
    tree=TreeSearchOptions(horizon=4, refinements=1),
    gear=GearSearchOptions(slots=("Helmet", "Ring 1", "Weapon 1"), rounds=1, bases=1),
    flasks=GearSearchOptions(slots=("Flask 1", "Flask 2"), rounds=1, bases=1),
    jewels=JewelSearchOptions(bases=2, rounds=1),
    supports=SupportSearchOptions(links=4, passes=1),
    rounds=2,
)


def test_seed_starts_an_empty_character_with_its_skills(engine: Engine) -> None:
    engine.equip("Ring 1", unique="Le Heup of All")
    SEED.start(engine)
    summary = engine.summary()
    assert (summary["name"], summary["className"], summary["ascendClassName"]) == (
        "searched build",
        "Witch",
        "Elementalist",
    )
    assert summary["level"] == 40 and summary["points"]["used"] == 0
    groups = engine.get_skills()["groups"]
    assert [[gem["name"] for gem in group["gems"]] for group in groups] == [
        ["Arc"],
        ["Herald of Thunder"],
    ]
    assert engine.get_config()["values"]["enemyIsBoss"] == "None"
    assert not [slot for slot in engine.item_slots() if "item" in slot]
    assert engine.evaluate()["mainSkill"]["name"] == "Arc"


def test_build_search_improves_every_part_and_reports_what_it_did(
    engine: Engine,
) -> None:
    SEED.start(engine)
    lines: list[str] = []
    result = search_build(engine, GOAL, OPTIONS, progress=lines.append)

    # The result describes the build the engine now holds.
    evaluation = engine.evaluate(GOAL.stats)
    assert result.fitness == GOAL.fitness(evaluation["stats"]) > result.fitness_before
    assert result.shortfalls == GOAL.shortfalls(evaluation["stats"])
    assert result.warnings == blocking_warnings(evaluation["warnings"])
    assert result.unsupported == engine.diagnostics()["unsupported"]

    # Every part was searched, each starting from what the one before it left.
    summed_up = [line for line in lines if "->" in line]
    assert 1 <= len(result.rounds) <= 2
    assert len(summed_up) == len(PARTS) * len(result.rounds)
    # In between, the item and tree searches say how far they are.
    assert any("Helmet:" in line for line in lines)
    assert any("flasks   Flask 1:" in line for line in lines)
    assert any("passives, fitness" in line for line in lines)
    fitness = result.fitness_before
    for search_round in result.rounds:
        parts = (
            search_round.supports,
            search_round.gear,
            search_round.flasks,
            search_round.jewels,
            search_round.tree,
        )
        for part in parts:
            assert part is not None
            assert part.fitness_before == fitness <= part.fitness
            fitness = part.fitness
        assert search_round.tree is not None
        assert search_round.tree.mispredictions == []
    assert fitness == result.fitness
    first = result.rounds[0]
    assert first.supports and first.gear and first.flasks and first.tree
    assert first.supports.moves and first.gear.moves and first.tree.moves
    assert first.flasks.moves

    main = engine.get_skills()["groups"][0]["gems"]
    assert main[0]["name"] == "Arc" and len(main) == 4
    slots = engine.item_slots()
    worn = {
        slot["name"]
        for slot in slots
        if "item" in slot and slot["name"] in EQUIPMENT_SLOTS
    }
    assert worn == {"Helmet", "Ring 1", "Weapon 1"}
    # The flasks the search put in are in use, and only the slots it was given hold one.
    flasks = [slot for slot in slots if slot["kind"] == "flask" and "item" in slot]
    assert flasks and all(slot["flaskApplied"] for slot in flasks)
    assert {slot["name"] for slot in flasks} <= {"Flask 1", "Flask 2"}
    # Every jewel the build holds sits in a socket it allocates.
    jewels = [slot for slot in slots if slot["kind"] == "jewel" and "item" in slot]
    assert all(slot["active"] for slot in jewels)
    points = engine.summary()["points"]
    assert 0 < points["used"] <= points["available"]
    assert points["ascendancyUsed"] <= points["ascendancyAvailable"]

    # The share code is the build: importing it gives the same character.
    tree, stats = allocated_ids(engine), evaluation["stats"]
    engine.new_build()
    engine.import_code(result.code)
    assert allocated_ids(engine) == tree
    assert engine.evaluate(GOAL.stats)["stats"] == stats


def test_build_search_can_be_limited_to_some_parts(engine: Engine) -> None:
    assert PARTS == ("supports", "gear", "flasks", "jewels", "tree")
    SEED.start(engine)
    lines: list[str] = []
    only_gear = BuildSearchOptions(
        gear=GearSearchOptions(slots=("Ring 1",), rounds=1, bases=1),
        rounds=1,
        parts=("gear",),
    )
    result = search_build(engine, GOAL, only_gear, progress=lines.append)
    (search_round,) = result.rounds
    assert search_round.supports is None and search_round.tree is None
    assert search_round.flasks is None and search_round.jewels is None
    assert search_round.gear is not None and search_round.gear.moves
    assert [line for line in lines if "->" in line] == [lines[-1]]
    assert all("gear" in line for line in lines) and "Ring 1:" in lines[0]
    # The links and the tree are as the seed left them.
    assert [gem["name"] for gem in engine.get_skills()["groups"][0]["gems"]] == ["Arc"]
    assert allocated_ids(engine) == []

    for parts in ((), ("gear", "charms")):
        with pytest.raises(SearchError):
            search_build(engine, GOAL, BuildSearchOptions(parts=parts))


def test_what_rests_on_the_flasks_is_found_with_the_tinctures_active(
    engine: Engine,
) -> None:
    # A tincture goes into a flask slot, but it is no flask. The tincture is what meets the
    # requirement on critical strike chance, the Granite Flask the one on armour.
    melee_with_a_tincture(engine)
    stats = engine.evaluate(["CritChance", "Armour"])["stats"]
    goal = Goal(
        {"CombinedDPS": 1},
        (
            Requirement("CritChance", stats["CritChance"], tolerance=1),
            Requirement("Armour", stats["Armour"], tolerance=100),
        ),
    )
    # Nothing to search: one link, which the skill takes.
    options = BuildSearchOptions(
        parts=("supports",), rounds=1, supports=SupportSearchOptions(links=1)
    )

    result = search_build(engine, goal, options)

    assert result.shortfalls == {}
    assert result.shortfalls_without_flasks == {"Armour": stats["Armour"]}


def test_seed_can_name_a_bloodline(engine: Engine) -> None:
    BuildSeed(
        "Witch", "Elementalist", 40, SEED.skills, bloodline="Chaos Bloodline"
    ).start(engine)
    assert engine.summary()["secondaryAscendClassName"] == "Chaos Bloodline"


def test_build_search_goes_on_after_taking_out_what_was_ruled_out(
    engine: Engine,
) -> None:
    SEED.start(engine)
    search_build(engine, GOAL, OPTIONS)
    linked = [gem["name"] for gem in engine.get_skills()["groups"][0]["gems"][1:]]
    assert len(linked) == 3

    without = replace(
        OPTIONS,
        supports=SupportSearchOptions(links=4, passes=1, excluded=frozenset(linked)),
    )
    result = search_build(engine, GOAL, without)
    first = result.rounds[0]
    assert first.supports is not None and first.tree is not None
    assert sorted(first.supports.ruled_out) == sorted(linked)
    now = [gem["name"] for gem in engine.get_skills()["groups"][0]["gems"]]
    assert now[0] == "Arc" and len(now) == 4 and not set(now) & set(linked)

    # The round that lost its supports ended below where it began. It was not the last for that:
    # gear and tree had not yet been searched again with the new links.
    assert first.tree.fitness < result.fitness_before
    assert len(result.rounds) == 2
    second = result.rounds[1]
    assert second.supports is not None and second.supports.ruled_out == []
