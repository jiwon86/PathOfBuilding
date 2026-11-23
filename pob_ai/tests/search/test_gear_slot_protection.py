"""Gear search preserves equipment in slots outside the requested search."""

from __future__ import annotations

from pob_ai.engine import Engine
from pob_ai.search import GearSearchOptions, Goal, search_gear


def test_gear_rejects_a_weapon_that_displaces_an_unsearched_shield(
    witch: Engine,
) -> None:
    main_hand, off_hand = "Weapon 1", "Weapon 2"
    witch.equip(main_hand, raw="Rarity: NORMAL\nDriftwood Wand")
    witch.equip(off_hand, raw="Rarity: NORMAL\nTwig Spirit Shield")
    shield = witch.get_item(off_hand)
    staff = {
        "raw": "Rarity: RARE\nBright Branch\nGnarled Branch\n60% increased Spell Damage"
    }
    wand = {
        "raw": "Rarity: RARE\nBright Wand\nDriftwood Wand\n35% increased Spell Damage"
    }
    goal = Goal({"CombinedDPS": 1})
    prediction = witch.what_if(
        [{"item": {"slot": main_hand, **item}} for item in (staff, wand)],
        stats=goal.stats,
    )
    before = goal.fitness(prediction["base"]["stats"])
    staff_fitness, wand_fitness = (
        goal.fitness(outcome["stats"]) for outcome in prediction["results"]
    )
    assert staff_fitness > wand_fitness > before

    result = search_gear(
        witch,
        goal,
        GearSearchOptions(
            slots=(main_hand,), uniques=False, rares=None, candidates=(staff, wand)
        ),
    )

    (rejected,) = result.rejected
    assert rejected.slot == main_hand and off_hand in rejected.reason
    (move,) = result.moves
    assert move.slot == main_hand and move.item == wand
    assert result.fitness == wand_fitness
    assert witch.get_item(main_hand)["item"]["title"] == "Bright Wand"
    assert witch.get_item(off_hand) == shield
