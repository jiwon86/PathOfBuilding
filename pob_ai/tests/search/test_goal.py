"""Goals: what a search maximises and what it has to respect."""

from __future__ import annotations

import math
from collections.abc import Callable

import pytest

from pob_ai.engine import Engine
from pob_ai.games import GameId
from pob_ai.search import Goal, Requirement, balanced_goal

from .. import real_characters


def test_objective_is_the_weighted_product_of_the_stats() -> None:
    goal = Goal(maximize={"CombinedDPS": 1.0, "TotalEHP": 0.5})
    assert goal.objective({"CombinedDPS": 1000, "TotalEHP": 400}) == pytest.approx(
        1000 * 20
    )
    assert goal.fitness({"CombinedDPS": 1000, "TotalEHP": 400}) == pytest.approx(20000)


def test_stats_that_say_nothing_count_as_zero() -> None:
    goal = Goal(maximize={"CombinedDPS": 1.0})
    for stats in (
        {},
        {"CombinedDPS": math.nan},
        {"CombinedDPS": math.inf},
        {"CombinedDPS": -5},
    ):
        assert goal.objective(stats) == 0


def test_requirement_against_a_number_and_against_another_stat() -> None:
    capped = Requirement("FireResist", 75, tolerance=15)
    assert capped.shortfall({"FireResist": 60}) == 15
    assert capped.shortfall({"FireResist": 80}) == 0
    assert capped.shortfall({}) == 75

    usable = Requirement("Str", "ReqStr", tolerance=10)
    assert usable.shortfall({"Str": 100, "ReqStr": 155}) == 55
    assert usable.shortfall({"Str": 200, "ReqStr": 155}) == 0
    assert usable.shortfall({"Str": 14}) == 0


def test_fitness_halves_for_every_tolerance_a_requirement_is_short() -> None:
    goal = Goal(
        maximize={"CombinedDPS": 1.0},
        requirements=(
            Requirement("FireResist", 75, tolerance=15),
            Requirement("Str", "ReqStr", tolerance=10),
        ),
    )
    met = {"CombinedDPS": 800, "FireResist": 75, "Str": 50, "ReqStr": 50}
    assert goal.fitness(met) == 800 and goal.shortfalls(met) == {}

    short = {**met, "FireResist": 45, "Str": 40}
    assert goal.shortfalls(short) == {"FireResist": 30, "Str": 10}
    assert goal.fitness(short) == pytest.approx(800 / 4 / 2)
    # The objective itself does not know about requirements.
    assert goal.objective(short) == 800


def test_requirement_can_count_several_stats_together() -> None:
    sustained = Requirement(
        ("ManaRegenRecovery", "ManaLeechGainRate"), "ManaPerSecondCost", tolerance=25
    )
    assert sustained.label == "ManaRegenRecovery+ManaLeechGainRate"
    stats = {"ManaRegenRecovery": 48, "ManaLeechGainRate": 12, "ManaPerSecondCost": 110}
    assert sustained.shortfall(stats) == 50
    assert sustained.shortfall({**stats, "ManaLeechGainRate": 80}) == 0
    # A skill that costs nothing asks for nothing.
    assert sustained.shortfall({"ManaRegenRecovery": 0}) == 0

    goal = Goal(maximize={"CombinedDPS": 1.0}, requirements=(sustained,))
    assert goal.shortfalls({"CombinedDPS": 400, **stats}) == {sustained.label: 50}
    assert goal.fitness({"CombinedDPS": 400, **stats}) == pytest.approx(100)


def test_goal_names_every_stat_it_reads() -> None:
    goal = Goal(
        maximize={"CombinedDPS": 1.0},
        requirements=(
            Requirement("Str", "ReqStr", tolerance=10),
            Requirement("Life", 3000, tolerance=500),
            Requirement(
                ("LifeRegenRecovery", "LifeLeechGainRate"), "LifePerSecondCost", 25
            ),
        ),
    )
    assert goal.stats == [
        "CombinedDPS",
        "Life",
        "LifeLeechGainRate",
        "LifePerSecondCost",
        "LifeRegenRecovery",
        "ReqStr",
        "Str",
    ]


def test_goals_that_make_no_sense_are_refused() -> None:
    with pytest.raises(ValueError):
        Goal(maximize={})
    with pytest.raises(ValueError):
        Goal(maximize={"CombinedDPS": 0})
    with pytest.raises(ValueError):
        Requirement("Life", 3000, tolerance=0)
    with pytest.raises(ValueError):
        Requirement((), 3000, tolerance=1)


def test_balanced_goal_asks_for_a_character_that_can_be_played() -> None:
    goal = balanced_goal()
    assert dict(goal.maximize) == {"CombinedDPS": 1.0, "TotalEHP": 0.25}
    assert goal.max_hit_weight == 0.25
    required = {
        requirement.label: requirement.minimum for requirement in goal.requirements
    }
    assert required == {
        "FireResist": 75,
        "ColdResist": 75,
        "LightningResist": 75,
        "Str": "ReqStr",
        "Dex": "ReqDex",
        "Int": "ReqInt",
        "ManaUnreserved": "ManaCost",
        "EnergyShield": "ESCost",
        "ManaRegenRecovery+ManaLeechGainRate": "ManaPerSecondCost",
        "LifeRegenRecovery+LifeLeechGainRate": "LifePerSecondCost",
        "EnergyShieldRegenRecovery+EnergyShieldLeechGainRate": "ESPerSecondCost",
    }


@pytest.mark.parametrize(
    "game, character, skill, evasion, armour",
    [
        ("poe1", "Witch", "Arc", 2500, 2500),
        ("poe2", "Sorceress", "Spark", 1000, 5000),
    ],
)
def test_balanced_goal_values_surviving_a_hit_over_a_small_ehp_gain(
    engine_for_game: Callable[[GameId], Engine],
    game: GameId,
    character: str,
    skill: str,
    evasion: int,
    armour: int,
) -> None:
    engine = engine_for_game(game)
    engine.new_build()
    engine.set_class(character)
    engine.set_level(90)
    engine.set_skills([{"gems": [{"name": skill, "level": 1}]}])
    goal = balanced_goal()
    engine.set_config(custom_mods=f"+{evasion} to Evasion Rating")
    evasive = engine.evaluate("all")["stats"]
    engine.set_config(custom_mods=f"+{armour} to Armour")
    armoured = engine.evaluate("all")["stats"]

    assert evasive["TotalEHP"] > armoured["TotalEHP"]
    assert evasive["PhysicalMaximumHitTaken"] < armoured["PhysicalMaximumHitTaken"]
    ehp_only = balanced_goal(max_hit_weight=0)
    assert ehp_only.fitness(evasive) > ehp_only.fitness(armoured)
    assert goal.fitness(armoured) > goal.fitness(evasive)


def test_balanced_goal_preserves_explicit_defence_choices() -> None:
    assert balanced_goal(defence_weight=1).max_hit_weight == 0.5
    for goal in (balanced_goal(defence="Life"), balanced_goal(max_hit_weight=0)):
        assert goal.max_hit_weight == 0
        assert "PhysicalMaximumHitTaken" not in goal.stats
    assert balanced_goal(max_hit_weight=0.8).maximize["TotalEHP"] == 0.5


def test_non_hitting_skills_do_not_need_leech_outputs(poe2_engine: Engine) -> None:
    engine = poe2_engine
    engine.new_build()
    engine.set_class("Sorceress")
    engine.set_level(90)
    engine.set_skills([{"gems": [{"name": "Incinerate", "level": 1}]}])
    result = engine.evaluate("all")
    stats = result["stats"]
    goal = balanced_goal()
    assert not result["mainSkill"]["disabled"] and stats["TotalDotDPS"] > 0
    for pool in ("Life", "Mana", "EnergyShield"):
        name = f"{pool}LeechGainRate"
        assert name not in stats
        assert name in goal.stats and name not in goal.required_stats
        assert name in balanced_goal(offence=name).required_stats
        explicit = Goal(goal.maximize, (*goal.requirements, Requirement(name, 1, 1)))
        assert name in explicit.required_stats


def test_balanced_goal_reads_stats_the_engine_reports(veteran: Engine) -> None:
    # The names are PoB's; a renamed stat would silently count as zero.
    goal = balanced_goal()
    reported = veteran.evaluate("all")["stats"]
    predicted = veteran.what_if([{}], stats=goal.stats)["results"][0]["stats"]
    assert set(goal.stats) - set(goal.required_stats) == {
        "EnergyShieldLeechGainRate",
        "LifeLeechGainRate",
        "ManaLeechGainRate",
        "NetEnergyShieldRegen",
        "NetLifeRegen",
        "NetManaRegen",
    }
    for name in goal.required_stats:
        if name.startswith("Req"):
            # Requirements PoB only reports while something asks for the attribute.
            continue
        assert name in reported, name
        assert predicted[name] == reported[name], name
    assert reported["ManaPerSecondCost"] > 0


def test_balanced_goal_counts_net_regeneration_when_pob_reports_it() -> None:
    goal = balanced_goal()
    no_degen = {
        "CombinedDPS": 50,
        "TotalEHP": 100,
        "PhysicalMaximumHitTaken": 100,
        "FireMaximumHitTaken": 100,
        "ColdMaximumHitTaken": 100,
        "LightningMaximumHitTaken": 100,
        "FireResist": 75,
        "ColdResist": 75,
        "LightningResist": 75,
        "ManaUnreserved": 100,
        "ManaCost": 5,
        "ManaRegenRecovery": 12,
        "ManaLeechGainRate": 3,
        "ManaPerSecondCost": 15,
        "LifeRegenRecovery": 10,
        "LifeLeechGainRate": 5,
        "LifePerSecondCost": 15,
        "EnergyShield": 100,
        "ESCost": 2,
        "EnergyShieldRegenRecovery": 4,
        "EnergyShieldLeechGainRate": 6,
        "ESPerSecondCost": 10,
    }
    assert goal.shortfalls(no_degen) == {}
    assert goal.fitness(no_degen) == pytest.approx(500)

    degen = {
        **no_degen,
        "NetManaRegen": 0,
        "NetLifeRegen": -5,
        "NetEnergyShieldRegen": -10,
    }
    assert goal.shortfalls(degen) == {
        "ManaRegenRecovery+ManaLeechGainRate": 12,
        "LifeRegenRecovery+LifeLeechGainRate": 15,
        "EnergyShieldRegenRecovery+EnergyShieldLeechGainRate": 14,
    }
    assert goal.fitness(degen) == pytest.approx(500 * 0.5 ** ((12 + 15 + 14) / 25))


def test_balanced_goal_distinguishes_sustainable_righteous_fire(
    engine: Engine,
) -> None:
    goal = balanced_goal()
    life_sustain = "LifeRegenRecovery+LifeLeechGainRate"
    engine.import_code(real_characters.code(real_characters.RIGHTEOUS_FIRE))
    played = engine.evaluate(goal.stats)["stats"]
    assert played["NetLifeRegen"] > 0
    assert life_sustain not in goal.shortfalls(played)

    engine.new_build()
    engine.set_class("Marauder", "Chieftain")
    engine.set_level(90)
    engine.set_skills(
        [{"slot": "Body Armour", "gems": [{"name": "Righteous Fire", "level": 1}]}]
    )
    bare = engine.evaluate(goal.stats)["stats"]
    assert bare["LifePerSecondCost"] == 0
    assert bare["NetLifeRegen"] < 0
    assert goal.shortfalls(bare)[life_sustain] == -bare["NetLifeRegen"]

    ruby = engine.what_if(
        [
            {
                "item": {"slot": "Flask 1", "raw": "Rarity: NORMAL\nRuby Flask"},
                "flasks": {"Flask 1": True},
            }
        ],
        stats=goal.stats,
    )["results"][0]["stats"]
    assert ruby["LifeRegenRecovery"] == bare["LifeRegenRecovery"]
    assert goal.shortfalls(ruby)[life_sustain] < goal.shortfalls(bare)[life_sustain]
    assert goal.fitness(ruby) > goal.fitness(bare)
