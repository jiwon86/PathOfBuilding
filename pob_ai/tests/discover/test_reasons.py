"""explain: what the lines of a unique are worth on the characters, and what they react to."""

from __future__ import annotations

import statistics
from typing import Any

import pytest

from pob_ai.discover import UniqueFit, explain, line_worth, reacts_to, survey_uniques
from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.ladder import Character
from pob_ai.validate import damage_stat, describe, nothing_assumed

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


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="PoE 2 체크아웃이 필요합니다",
)
def test_a_line_that_cannot_be_taken_out_alone_leaves_the_others_measured(
    poe2_engine: Engine,
) -> None:
    # Atziri's Splendour의 변형 그룹 줄은 빼면 고른 그룹이 바뀌어 엔진이 그 케이스를 거절한다.
    # 줄 전체를 한 배치로 재도 그 줄들만 사유와 함께 남고, 나머지 줄은 그대로 측정된다.
    item: dict[str, Any] = {
        "unique": "Atziri's Splendour",
        "variant_groups": {"1": 3, "2": 6},
    }
    poe2_engine.set_class("Witch", "Infernalist")
    poe2_engine.set_level(90)
    poe2_engine.set_skills([{"gems": [{"name": "Spark", "level": 20}]}])
    poe2_engine.equip("Body Armour", **item)
    profile = describe(poe2_engine)

    lines = line_worth(poe2_engine, profile, "Body Armour", item)

    assert lines is not None
    refused = [line for line in lines if line.share is None]
    measured = [line for line in lines if line.share is not None]
    assert refused and measured
    note = (
        "cannot be taken out by itself: "
        "omitting these modifiers changes the item's selected variant group"
    )
    assert all(line.note == note for line in refused)
    # 측정된 줄의 몫은 그 줄 하나만 뺀 what-if로 잰 값과 같다.
    top = max(measured, key=lambda line: line.share or 0.0)
    stat = damage_stat(profile["stats"])
    basis = nothing_assumed(profile["config"])
    worn = {"slot": "Body Armour", **item}
    whole, without = (
        outcome["stats"]
        for outcome in poe2_engine.what_if(
            [
                {**basis, "item": worn},
                {**basis, "item": {**worn, "without": [top.index]}},
            ],
            stats=[stat, "TotalEHP"],
            full_dps=stat == "FullDPS",
        )["results"]
    )
    assert top.share == pytest.approx(
        1 - _weighed(without, stat) / _weighed(whole, stat)
    )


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
