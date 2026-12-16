"""search_gear and the rares it composes, on the latest game data."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine
from pob_ai.search import (
    GearSearchOptions,
    Goal,
    RareQuality,
    Requirement,
    SearchError,
    balanced_goal,
    search_gear,
)
from pob_ai.search.rares import best_bases, compose_rare

from ..conftest import ARC_LINKS

LIFE = Goal(maximize={"Life": 1.0})
CAPPED = Goal(
    maximize={"CombinedDPS": 1.0},
    requirements=tuple(
        Requirement(f"{element}Resist", 75, tolerance=15)
        for element in ("Fire", "Cold", "Lightning")
    ),
)
JEWELLERY = ("Amulet", "Ring 1", "Ring 2")


def arc_witch(engine: Engine, level: int = 70) -> Engine:
    engine.new_build()
    engine.set_class("Witch", "Elementalist")
    engine.set_level(level)
    engine.set_skills([{"slot": "Body Armour", "gems": ARC_LINKS}])
    return engine


def fitness(engine: Engine, goal: Goal) -> float:
    return goal.fitness(engine.evaluate(goal.stats)["stats"])


def equipped(engine: Engine) -> dict[str, dict]:
    return {
        slot["name"]: slot["item"]
        for slot in engine.item_slots()
        if slot["kind"] == "equipment" and "item" in slot
    }


@pytest.mark.parametrize("all_variants", [False, True])
def test_poe2_kalandra_can_copy_a_rare_but_is_not_chosen_to_copy_a_unique(
    poe2_engine: Engine, all_variants: bool
) -> None:
    engine = poe2_engine
    engine.new_build()
    engine.set_class("Witch", "Blood Mage")
    engine.set_level(90)
    engine.set_skills([{"gems": [{"name": "Spark", "level": 1}]}])
    mirror = "Kalandra's Touch"
    options = GearSearchOptions(
        slots=("Ring 2",),
        rounds=1,
        rares=None,
        all_variants=all_variants,
        excluded_uniques=frozenset(
            r["title"] for r in engine.uniques(slot="Ring 2") if r["title"] != mirror
        ),
    )
    engine.equip("Ring 1", unique="Blistering Bond")
    copied = engine.what_if(
        [{"item": {"slot": "Ring 2", "unique": mirror}}], stats=LIFE.stats
    )["results"][0]["stats"]
    assert LIFE.fitness(copied) > fitness(engine, LIFE)
    assert not search_gear(engine, LIFE, options).moves
    assert "Ring 2" not in equipped(engine)

    engine.equip(
        "Ring 1", raw="Rarity: Rare\nLoop\nRuby Ring\nImplicits: 0\n+50 to maximum Life"
    )
    assert search_gear(engine, LIFE, options).moves
    assert equipped(engine)["Ring 2"]["title"] == mirror


def test_poe2_search_does_not_add_a_unique_opposite_a_worn_kalandra(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.new_build()
    engine.set_class("Witch", "Blood Mage")
    engine.set_level(90)
    engine.equip("Ring 2", unique="Kalandra's Touch")
    options = GearSearchOptions(
        slots=("Ring 1",),
        rares=None,
        uniques=False,
        allow_unsupported=True,
        candidates=({"unique": "Blistering Bond"},),
    )
    assert not search_gear(engine, LIFE, options).moves
    assert equipped(engine)["Ring 2"]["title"] == "Kalandra's Touch"


def test_rare_is_composed_affix_by_affix_for_the_goal(engine: Engine) -> None:
    arc_witch(engine)
    quality = RareQuality(tier=1, prefixes=2, suffixes=1)
    rare = compose_rare(engine, LIFE, "Ring 1", "Coral Ring", 70, quality)
    affixes = rare.craft["prefixes"] + rare.craft["suffixes"]
    assert 1 <= len(rare.craft["prefixes"]) <= 2 and len(rare.craft["suffixes"]) <= 1
    assert all(entry["range"] == quality.roll for entry in affixes)
    assert any("Life" in entry["mod"] for entry in rare.craft["prefixes"])

    before = fitness(engine, LIFE)
    engine.equip("Ring 1", craft=rare.craft)
    assert fitness(engine, LIFE) == rare.fitness > before
    # Affixes that do nothing for the goal are not put on.
    assert engine.get_item("Ring 1")["item"]["unsupportedLines"] == []
    for entry in affixes:
        without = {
            **rare.craft,
            "prefixes": [e for e in rare.craft["prefixes"] if e is not entry],
            "suffixes": [e for e in rare.craft["suffixes"] if e is not entry],
        }
        answer = engine.what_if(
            [{"item": {"slot": "Ring 1", "craft": without}}], stats=LIFE.stats
        )
        assert LIFE.fitness(answer["results"][0]["stats"]) < rare.fitness


def test_rare_quality_and_character_level_limit_the_tiers(engine: Engine) -> None:
    arc_witch(engine)
    best = compose_rare(engine, LIFE, "Ring 1", "Coral Ring", 70, RareQuality(tier=1))
    lesser = compose_rare(engine, LIFE, "Ring 1", "Coral Ring", 70, RareQuality(tier=3))
    low_roll = compose_rare(
        engine, LIFE, "Ring 1", "Coral Ring", 70, RareQuality(tier=1, roll=0.0)
    )
    assert best.fitness > lesser.fitness
    assert best.fitness > low_roll.fitness

    # A low character cannot use the high tiers: the item's level requirement follows its affixes.
    arc_witch(engine, level=20)
    early = compose_rare(engine, LIFE, "Ring 1", "Coral Ring", 20, RareQuality(tier=1))
    slot = engine.equip("Ring 1", craft=early.craft)
    assert early.craft["prefixes"] and slot["item"]["requirements"]["level"] <= 20
    assert early.craft["prefixes"] != best.craft["prefixes"]


def test_bases_are_ranked_by_what_they_do_for_the_goal(engine: Engine) -> None:
    arc_witch(engine)
    (ring,) = best_bases(engine, LIFE, "Ring 1", 70, count=1)
    implicit = next(
        base["implicit"] for base in engine.item_bases("Ring 1") if base["name"] == ring
    )
    assert any("maximum Life" in line for line in implicit)
    # Bases the character cannot wear yet are not offered, nor the excluded kinds.
    amulets = best_bases(engine, LIFE, "Amulet", 1, 200, frozenset({"Talisman"}))
    listed = {base["name"]: base for base in engine.item_bases("Amulet")}
    assert amulets and len(amulets) < len(listed)
    assert all(listed[name].get("subType") != "Talisman" for name in amulets)
    assert all(
        (listed[name]["requirements"].get("level") or 0) <= 1 for name in amulets
    )


def test_gear_search_fills_slots_and_works_towards_the_requirements(
    engine: Engine,
) -> None:
    arc_witch(engine)
    before = engine.evaluate(CAPPED.stats)["stats"]
    result = search_gear(engine, CAPPED, GearSearchOptions(slots=JEWELLERY, rounds=2))

    worn = equipped(engine)
    assert set(worn) == set(JEWELLERY)
    assert result.fitness == fitness(engine, CAPPED) > result.fitness_before
    after = engine.evaluate(CAPPED.stats)["stats"]
    assert after["CombinedDPS"] > before["CombinedDPS"]
    for element in ("Fire", "Cold", "Lightning"):
        assert after[f"{element}Resist"] > before[f"{element}Resist"]
    assert result.shortfalls == CAPPED.shortfalls(after)
    assert result.rejected == []

    # The moves say what was equipped, in a form that equips it again.
    last = {move.slot: move for move in result.moves}
    assert set(last) == set(JEWELLERY)
    arc_witch(engine)
    for slot in JEWELLERY:
        engine.equip(slot, **last[slot].item)
    assert fitness(engine, CAPPED) == result.fitness


def test_gear_search_is_repeatable(engine: Engine) -> None:
    options = GearSearchOptions(slots=("Ring 1", "Belt"), rounds=2)
    first = search_gear(arc_witch(engine), CAPPED, options)
    second = search_gear(arc_witch(engine), CAPPED, options)
    assert first.moves == second.moves and first.fitness == second.fitness


def test_uniques_and_rares_can_be_searched_alone(engine: Engine) -> None:
    arc_witch(engine)
    search_gear(engine, CAPPED, GearSearchOptions(slots=("Belt", "Helmet"), rares=None))
    assert {item["rarity"] for item in equipped(engine).values()} == {"UNIQUE"}

    arc_witch(engine)
    search_gear(
        engine, CAPPED, GearSearchOptions(slots=("Belt", "Helmet"), uniques=False)
    )
    assert {item["rarity"] for item in equipped(engine).values()} == {"RARE"}


def test_uniques_pob_cannot_model_are_left_out_and_reported(engine: Engine) -> None:
    arc_witch(engine)
    options = GearSearchOptions(slots=("Belt",), rares=None)
    result = search_gear(engine, CAPPED, options)
    assert "Headhunter" in result.skipped_unsupported
    assert equipped(engine)["Belt"]["unsupportedLines"] == []

    arc_witch(engine)
    allowed = GearSearchOptions(slots=("Belt",), rares=None, allow_unsupported=True)
    assert search_gear(engine, CAPPED, allowed).skipped_unsupported == []


def test_item_pob_warns_about_is_taken_off_again(engine: Engine) -> None:
    # Six gems are linked in the body armour; Kaom's Heart has no sockets, which only shows once it
    # is really worn.
    arc_witch(engine)
    engine.set_skills(
        [
            {
                "slot": "Body Armour",
                "gems": [
                    *ARC_LINKS,
                    {"name": "Lightning Penetration"},
                    {"name": "Faster Casting"},
                ],
            }
        ]
    )
    predicted = engine.what_if(
        [{"item": {"slot": "Body Armour", "unique": "Kaom's Heart"}}], stats=LIFE.stats
    )
    assert LIFE.fitness(predicted["results"][0]["stats"]) > fitness(engine, LIFE)

    options = GearSearchOptions(slots=("Body Armour",), rares=None)
    result = search_gear(engine, LIFE, options)
    rejected = {item.name: item.reason for item in result.rejected}
    assert "too many gems" in rejected["Kaom's Heart"]
    worn = equipped(engine).get("Body Armour")
    assert worn is None or worn["title"] != "Kaom's Heart"
    assert not [warning for warning in result.warnings if "too many gems" in warning]


def test_gear_search_refuses_slots_the_build_does_not_have(engine: Engine) -> None:
    arc_witch(engine)
    with pytest.raises(SearchError):
        search_gear(engine, CAPPED, GearSearchOptions(slots=("Left Pocket",)))
    assert equipped(engine) == {}


def test_caller_can_rule_out_uniques(engine: Engine) -> None:
    belts = GearSearchOptions(slots=("Belt",), rares=None)
    search_gear(arc_witch(engine), CAPPED, belts)
    first = equipped(engine)["Belt"]["title"]

    # Ruled out while the build wears it: it comes off, and the next best takes its place.
    without = GearSearchOptions(
        slots=("Belt",), rares=None, excluded_uniques=frozenset({first})
    )
    result = search_gear(engine, CAPPED, without)
    second = equipped(engine)["Belt"]["title"]
    assert second != first and result.ruled_out == [("Belt", first)]
    assert result.fitness == fitness(engine, CAPPED)

    # A build that never wore it ends with the same belt, and nothing had to come off.
    fresh = search_gear(arc_witch(engine), CAPPED, without)
    assert equipped(engine)["Belt"]["title"] == second and fresh.ruled_out == []

    # Only the searched slots are touched.
    rings = GearSearchOptions(
        slots=("Ring 1",), rares=None, excluded_uniques=frozenset({second})
    )
    assert search_gear(engine, CAPPED, rings).ruled_out == []
    assert equipped(engine)["Belt"]["title"] == second


def test_flask_search_leaves_tinctures_out(engine: Engine) -> None:
    engine.set_class("Duelist", "Slayer")
    engine.set_level(90)
    engine.set_skills([{"slot": "Weapon 1", "gems": [{"name": "Cyclone"}]}])
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nCorsair Sword")
    goal = balanced_goal()
    # A tincture goes into a flask slot, and this one adds to the build ...
    answer = engine.what_if(
        [
            {
                "item": {"slot": "Flask 1", "unique": "The Battle Within"},
                "flasks": {"Flask 1": True},
            }
        ],
        stats=goal.stats,
    )
    assert goal.fitness(answer["results"][0]["stats"]) > goal.fitness(
        answer["base"]["stats"]
    )
    # ... but the mana it burns is not in the numbers, so the flask search leaves it out. (The
    # unique flasks are ruled out here, so that only tinctures are left to choose from. This one
    # has a line Path of Building does not model, so unmodelled lines are let in: it is left out
    # for being a tincture.)
    flasks = frozenset(
        unique["title"]
        for unique in engine.uniques(slot="Flask 1")
        if unique["type"] != "Tincture"
    )
    result = search_gear(
        engine,
        goal,
        GearSearchOptions(
            slots=("Flask 1",),
            rares=None,
            excluded_uniques=flasks,
            allow_unsupported=True,
        ),
    )
    assert result.moves == [] and "item" not in engine.get_item("Flask 1")
    assert "The Battle Within" not in result.skipped_unsupported
