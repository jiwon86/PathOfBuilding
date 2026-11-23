"""Flask search through the real Path of Building engine."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine
from pob_ai.search import (
    BuildSearchOptions,
    GearSearchOptions,
    Goal,
    Requirement,
    SearchError,
    search_build,
    search_gear,
)


def test_flask_part_applies_resistance_and_reports_the_inactive_shortfall(
    witch: Engine,
) -> None:
    witch.set_config(custom_mods="+110% to Fire Resistance")
    witch.equip("Flask 1", raw="Rarity: NORMAL\nDivine Life Flask")
    locked = witch.get_item("Flask 1")
    goal = Goal(
        {"FireResist": 1},
        (Requirement("FireResist", 75, tolerance=15),),
    )
    options = BuildSearchOptions(
        parts=("flasks",),
        rounds=1,
        flasks=GearSearchOptions(slots=("Flask 2",), bases=1, uniques=False),
    )

    result = search_build(witch, goal, options)

    searched = result.rounds[0].flasks
    assert searched is not None
    (move,) = searched.moves
    assert move.slot == "Flask 2"
    flask = witch.get_item(move.slot)
    assert flask["item"]["baseName"] == "Ruby Flask"
    assert flask["flaskActive"] and flask["flaskApplied"]
    assert witch.get_item("Flask 1") == locked
    assert "item" not in witch.get_item("Flask 3")
    stats = witch.evaluate(goal.stats)["stats"]
    assert result.fitness == goal.fitness(stats) > result.fitness_before
    assert result.shortfalls == {}
    assert result.shortfalls_without_flasks == {"FireResist": 25}

    witch.import_code(result.code)
    assert witch.get_item(move.slot)["flaskApplied"]
    assert witch.evaluate(goal.stats)["stats"] == stats


def test_crafted_flask_affixes_are_scored_while_the_flask_is_active(
    witch: Engine,
) -> None:
    goal = Goal({"Armour": 1})
    witch.equip("Flask 1", raw="Rarity: NORMAL\nGranite Flask")
    witch.set_flask_active("Flask 1", True)
    plain = witch.evaluate(goal.stats)["stats"]["Armour"]
    witch.unequip("Flask 1")
    options = GearSearchOptions(slots=("Flask 1",), bases=1, uniques=False, rounds=1)

    result = search_gear(witch, goal, options)

    (move,) = result.moves
    assert move.item["craft"]["suffixes"]
    flask = witch.get_item("Flask 1")
    assert flask["item"]["baseName"] == "Granite Flask"
    assert flask["item"]["rarity"] == "MAGIC"
    assert flask["flaskActive"] and flask["flaskApplied"]
    assert result.fitness == witch.evaluate(goal.stats)["stats"]["Armour"] > plain


def test_flask_search_leaves_a_disabled_slot_empty(witch: Engine) -> None:
    witch.equip("Belt", craft={"base": "Micro-Distillery Belt"})
    goal = Goal({"Armour": 1})
    before = witch.save_xml()

    result = search_gear(
        witch,
        goal,
        GearSearchOptions(slots=("Flask 5",), bases=1, uniques=False),
    )

    assert result.moves == []
    assert result.fitness == result.fitness_before
    assert "item" not in witch.get_item("Flask 5")
    assert witch.save_xml() == before


def test_failed_flask_search_restores_an_excluded_flask(witch: Engine) -> None:
    unique = "Rumi's Concoction"
    witch.equip("Belt", unique="Mageblood")
    witch.equip("Flask 1", unique=unique)
    witch.set_flask_active("Flask 1", True)
    # Use a saved build so both snapshots contain PoB's serialized defaults.
    witch.load_xml(witch.save_xml())
    flask = witch.get_item("Flask 1")
    before = witch.save_xml()
    options = GearSearchOptions(
        slots=("Flask 1",),
        bases=1,
        uniques=False,
        excluded_uniques=frozenset({unique}),
    )

    with pytest.raises(SearchError, match=r"Flask 1.*Mageblood"):
        search_gear(witch, Goal({"Armour": 1}), options)

    assert witch.get_item("Flask 1") == flask
    assert witch.save_xml() == before


def test_flask_search_rejects_a_mageblood_replacement_without_mutating_the_build(
    witch: Engine,
) -> None:
    witch.equip("Belt", unique="Mageblood")
    witch.equip("Flask 1", raw="Rarity: MAGIC\nGranite Flask")
    flask = witch.get_item("Flask 1")
    assert not flask["flaskActive"] and flask["flaskApplied"]
    before = witch.evaluate(["Armour"])

    with pytest.raises(SearchError, match=r"Flask 1.*Mageblood"):
        search_gear(
            witch,
            Goal({"Armour": 1}),
            GearSearchOptions(slots=("Flask 1",), bases=1, uniques=False),
        )

    assert witch.get_item("Flask 1") == flask
    assert witch.evaluate(["Armour"]) == before
