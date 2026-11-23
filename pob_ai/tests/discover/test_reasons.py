"""explain: what the lines of a unique are worth on the characters, and what they react to."""

from __future__ import annotations

import statistics
from typing import Any

import pytest

from pob_ai.discover import UniqueFit, explain, reacts_to, survey_uniques
from pob_ai.engine import Engine
from pob_ai.ladder import Character
from pob_ai.validate import damage_stat, nothing_assumed

from .. import real_characters

ARCHERS = real_characters.LIGHTNING_ARROW[:2]
SKILL = "Lightning Arrow"
SLOT = "Gloves"


def _weighed(stats: dict[str, Any], stat: str) -> float:
    return float(stats[stat] * stats["TotalEHP"] ** 0.5)


def test_what_a_line_is_worth_is_what_the_build_loses_without_it(
    engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    names = (*ARCHERS, real_characters.RIGHTEOUS_FIRE)
    characters = [Character(name, name, described[name]) for name in names]
    survey = survey_uniques(engine, characters, real_characters.code, SKILL, [SLOT])
    fit = next(fit for fit in survey.fits if fit.measured == 2)

    (explanation,) = explain(engine, characters, real_characters.code, SKILL, [fit])

    assert explanation.fit == fit and explanation.characters == 2
    explicit = [
        line
        for line in engine.item_modifiers({"unique": fit.title})["lines"]
        if line["kind"] == "explicit"
    ]
    assert sorted(line.index for line in explanation.lines) == [
        line["index"] for line in explicit
    ]
    shares = [line.share for line in explanation.lines if line.share is not None]
    assert shares == sorted(shares, reverse=True)
    for line in explanation.lines:
        assert line.reacts_to == reacts_to(explicit[line.index - 1]["modifiers"])

    # The line worth most, worked out here: the build with the unique, and without the line.
    top = explanation.lines[0]
    lost = []
    for name in ARCHERS:
        engine.import_code(real_characters.code(name))
        stat = damage_stat(described[name]["stats"])
        basis = nothing_assumed(described[name]["config"])
        item = {"slot": SLOT, "unique": fit.title}
        whole, without = (
            outcome["stats"]
            for outcome in engine.what_if(
                [
                    {**basis, "item": item},
                    {**basis, "item": {**item, "without": [top.index]}},
                ],
                stats=[stat, "TotalEHP"],
                full_dps=stat == "FullDPS",
            )["results"]
        )
        lost.append(1 - _weighed(without, stat) / _weighed(whole, stat))
    assert top.share == pytest.approx(statistics.median(lost))


def test_a_unique_whose_lines_cannot_be_read_is_said_so(
    engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    # Brute Force Solution's jewel line is a function in Path of Building, which no answer of the
    # engine can carry; the others are explained all the same.
    readable = UniqueFit("Gluttony", "Belt", 0.5, 0.5, 0.0, 0.0, 0.0, 1, 0)
    unreadable = UniqueFit(
        "Brute Force Solution", "Belt", 0.5, 0.5, 0.0, 0.0, 0.0, 1, 0
    )
    archer = [Character(ARCHERS[0], ARCHERS[0], described[ARCHERS[0]])]

    found, missing = explain(
        engine, archer, real_characters.code, SKILL, [readable, unreadable]
    )

    assert found.lines and not found.note
    assert missing.lines == [] and missing.characters == 0
    assert missing.note.startswith("its lines cannot be read: ")


def test_what_a_line_reacts_to_is_read_from_its_modifiers(engine: Engine) -> None:
    lines = {
        line["line"]: line["modifiers"]
        for line in engine.item_modifiers({"unique": "Gluttony"})["lines"]
    }
    assert reacts_to(lines["You have Culling Strike against Cursed Enemies"]) == (
        "if enemy Cursed",
    )
    movement = next(line for line in lines if "Movement Skill" in line)
    assert reacts_to(lines[movement]) == ("if UsedMovementSkillRecently",)
    assert reacts_to(lines["You have no Armour or Maximum Energy Shield"]) == ()
    # What applies everywhere depends on nothing.
    critical = {
        line["line"]: line["modifiers"]
        for line in engine.item_modifiers({"unique": "Maligaro's Virtuosity"})["lines"]
    }
    assert reacts_to(critical["50% increased Global Critical Strike Chance"]) == ()
    # What a line gives the enemy carries its own conditions: Abhorrent Interrogation's grows
    # with the withered stacks on the enemy.
    given = [
        line["modifiers"]
        for line in engine.item_modifiers({"unique": "Abhorrent Interrogation"})[
            "lines"
        ]
        if any(modifier["name"] == "EnemyModifier" for modifier in line["modifiers"])
    ]
    assert given and any("per WitheredStack" in reacts_to(line) for line in given)
