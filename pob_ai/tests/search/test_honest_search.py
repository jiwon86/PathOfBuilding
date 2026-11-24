"""Search bases compared with the same situations in the real PoB engine."""

from dataclasses import replace

import pytest

from pob_ai.engine import Engine
from pob_ai.search import (
    BuildSearchOptions,
    GearSearchOptions,
    Goal,
    Requirement,
    SearchError,
    search_build,
)
from pob_ai.validate import HONEST_COMBAT_CONFIG, temporary_flask_slots


def test_after_hit_fitness_and_restored_export(witch: Engine) -> None:
    witch.equip("Body Armour", unique="Kintsugi")
    witch.set_config({"DisableEHPGainOnBlock": True})
    config = witch.get_config()
    expected = witch.what_if([{"config": HONEST_COMBAT_CONFIG}], stats=["TotalEHP"])
    configured = expected["base"]["stats"]["TotalEHP"]
    after_hit = expected["results"][0]["stats"]["TotalEHP"]
    assert 0 < after_hit < configured
    idle = BuildSearchOptions(
        parts=("gear",), gear=GearSearchOptions(slots=()), honest=True
    )
    goal = Goal({"TotalEHP": 1})
    result = search_build(witch, goal, idle)
    assert result.fitness_before == pytest.approx(after_hit)
    assert result.fitness == pytest.approx(after_hit)
    assert witch.get_config() == config
    witch.import_code(result.code)
    assert witch.get_config()["changed"] == config["changed"]
    assert witch.evaluate(["TotalEHP"])["stats"]["TotalEHP"] == pytest.approx(
        configured
    )
    witch.set_config({"conditionBeenHitRecently": False})
    explicit = witch.get_config()
    wanted = witch.what_if(
        [{"config": {"conditionBeenHitByAttackRecently": True}}], stats=["TotalEHP"]
    )
    assert search_build(witch, goal, idle).fitness == pytest.approx(
        wanted["results"][0]["stats"]["TotalEHP"]
    )
    assert witch.get_config() == explicit


def test_rejected_permanent_search_restores_flasks_and_combat_config(
    witch: Engine,
) -> None:
    witch.equip("Flask 1", craft={"base": "Bismuth Flask"})
    witch.set_flask_active("Flask 1", True)
    config, flask = witch.get_config(), witch.get_item("Flask 1")
    with pytest.raises(SearchError, match="no item slots"):
        search_build(
            witch,
            Goal({"Life": 1}),
            BuildSearchOptions(
                honest=True, parts=("gear",), gear=GearSearchOptions(slots=("No slot",))
            ),
        )
    assert witch.get_config() == config and witch.get_item("Flask 1") == flask


def test_only_temporary_flasks_count_as_temporary_even_with_the_box_ticked(
    witch: Engine,
) -> None:
    witch.equip("Belt", unique="Mageblood")
    witch.equip("Flask 1", craft={"base": "Granite Flask"})
    witch.equip("Flask 2", unique="Coruscating Elixir")
    witch.equip("Flask 3", craft={"base": "Divine Mana Flask"})
    witch.equip("Flask 4", unique="Sap of the Seasons")
    for slot in ("Flask 1", "Flask 2", "Flask 3", "Flask 4"):
        witch.set_flask_active(slot, True)
    slots = witch.item_slots()
    assert temporary_flask_slots(slots) == ["Flask 2", "Flask 3"]
    assert temporary_flask_slots(slots, {"Flask 2"}) == ["Flask 3"]


_GOAL = Goal(
    {"CombinedDPS": 1},
    (
        Requirement("FireResist", 75, 15),
        Requirement("ManaRegenRecovery", "ManaPerSecondCost", 10),
    ),
)
_BISMUTH = {"craft": {"base": "Bismuth Flask"}}
_LAVIANGA = {"unique": "Lavianga's Spirit"}
_SILVER = {"craft": {"base": "Silver Flask"}}


def test_flask_scores_a_shortfall_created_by_its_own_cast_speed(witch: Engine) -> None:
    witch.set_config(custom_mods="Regenerate 85 Mana per second")
    goal = Goal(
        {"CombinedDPS": 1}, (Requirement("ManaRegenRecovery", "ManaPerSecondCost", 2),)
    )
    comparison = witch.what_if(
        [{"item": {"slot": "Flask 1", **_SILVER}, "flasks": {"Flask 1": True}}],
        stats=goal.stats,
    )
    off, active = comparison["base"]["stats"], comparison["results"][0]["stats"]
    assert not goal.shortfalls(off) and goal.shortfalls(active)
    assert goal.objective(active) > goal.objective(off) and goal.fitness(
        active
    ) < goal.fitness(off)
    options = BuildSearchOptions(
        honest=True,
        parts=("flasks",),
        flasks=GearSearchOptions(
            slots=("Flask 1",), rares=None, uniques=False, candidates=(_SILVER,)
        ),
    )
    result = search_build(witch, goal, options)
    assert "item" not in witch.get_item("Flask 1")
    assert result.fitness == pytest.approx(goal.fitness(off))
    witch.equip("Flask 1", craft=_SILVER["craft"])
    witch.set_flask_active("Flask 1", True)
    result = search_build(
        witch, goal, replace(options, flasks=GearSearchOptions(slots=()))
    )
    assert (
        result.fitness_before == result.fitness == pytest.approx(goal.fitness(active))
    )


@pytest.mark.parametrize("pinned", [False, True])
def test_two_rounds_pay_for_resists_and_mana_with_the_chosen_flask_basis(
    witch: Engine, pinned: bool
) -> None:
    witch.set_config(custom_mods="+110% to Fire Resistance")
    for slot, spec in (("Flask 1", _BISMUTH), ("Flask 2", _LAVIANGA)):
        witch.equip(slot, **spec)
        witch.set_flask_active(slot, True)
    ring = "Rarity: RARE\n{}\nIron Ring\nImplicits: 0\n{}"
    rings = tuple(
        {"raw": ring.format(name, lines)}
        for name, lines in (
            (
                "Recovery Loop",
                "+35% to Fire Resistance\nRegenerate 120 Mana per second",
            ),
            ("Speed Loop", "20% increased Cast Speed"),
        )
    )
    pins = frozenset({"Flask 1", "Flask 2"}) if pinned else frozenset()
    options = BuildSearchOptions(
        honest=True,
        pinned_flasks=pins,
        parts=("gear", "flasks"),
        rounds=2,
        gear=GearSearchOptions(
            slots=("Ring 1",), rares=None, uniques=False, candidates=rings
        ),
        flasks=GearSearchOptions(
            slots=("Flask 3",),
            rares=None,
            uniques=False,
            candidates=(_BISMUTH, _LAVIANGA, _SILVER),
        ),
    )
    before = witch.evaluate(_GOAL.stats)["stats"]
    off = witch.what_if(
        [{"flasks": {"Flask 1": False, "Flask 2": False}}], stats=_GOAL.stats
    )["results"][0]["stats"]
    assert not _GOAL.shortfalls(before) and len(_GOAL.shortfalls(off)) == 2
    result = search_build(witch, _GOAL, options)
    assert len(result.rounds) == 2
    assert result.fitness_before == pytest.approx(
        _GOAL.objective(before) * _GOAL.requirement_penalty(before if pinned else off)
    )
    assert witch.get_item("Ring 1")["item"]["title"] == (
        "Speed Loop" if pinned else "Recovery Loop"
    )
    assert witch.get_item("Flask 3")["item"]["baseName"] == "Silver Flask"
    assert all(witch.get_item(f"Flask {i}")["flaskActive"] for i in (1, 2, 3))
    active = witch.evaluate(_GOAL.stats)["stats"]
    off = witch.what_if(
        [{"flasks": {"Flask 1": pinned, "Flask 2": pinned, "Flask 3": False}}],
        stats=_GOAL.stats,
    )["results"][0]["stats"]
    assert _GOAL.shortfalls(off) == {}
    assert result.fitness == pytest.approx(
        _GOAL.objective(active) * _GOAL.requirement_penalty(off)
    )
    assert result.shortfalls == _GOAL.shortfalls(active)


def test_flask_candidates_cannot_buy_fitness_with_permanent_requirements(
    witch: Engine,
) -> None:
    witch.set_config(custom_mods="+110% to Fire Resistance")
    goal = Goal({"Life": 1}, _GOAL.requirements)
    skip = frozenset(
        u["title"]
        for u in witch.uniques(slot="Flask 1")
        if u["title"] != _LAVIANGA["unique"]
    )
    options = BuildSearchOptions(
        honest=True,
        parts=("flasks",),
        flasks=GearSearchOptions(
            slots=("Flask 1", "Flask 2"),
            bases=1,
            excluded_uniques=skip,
            candidates=(_BISMUTH,),
        ),
    )
    honest = search_build(witch, goal, options)
    assert "item" not in witch.get_item("Flask 1") and "item" not in witch.get_item(
        "Flask 2"
    )
    assert honest.fitness == honest.fitness_before
    assert honest.rounds[0].flasks is not None and not honest.rounds[0].flasks.rejected
    configured = search_build(witch, goal, replace(options, honest=False))
    assert configured.fitness > configured.fitness_before and not configured.shortfalls
