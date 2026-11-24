from dataclasses import replace

import pytest

from pob_ai.engine import Engine
from pob_ai.search import (
    BuildSearchOptions,
    GearSearchOptions,
    Goal,
    SkillPackageOptions,
    search_build,
    search_anoint,
    search_gear,
    search_skills,
    WICKERMAN_SLOTS,
)


def test_full_equipment_search_can_select_real_wickerman_parts(witch: Engine) -> None:
    full = BuildSearchOptions().with_power_search(90)
    assert set(WICKERMAN_SLOTS) <= set(full.gear.slots)
    limited = BuildSearchOptions(
        gear=GearSearchOptions(slots=("Helmet",))
    ).with_power_search(90)
    assert limited.gear.slots == ("Helmet",)
    slots = ("Head", "Body")
    result = search_gear(
        witch,
        Goal({"CombinedDPS": 1, "Life": 1}),
        GearSearchOptions(slots=slots, rounds=1),
    )
    assert {m.slot for m in result.moves} == set(slots)
    for slot in slots:
        assert witch.get_item(slot)["item"]["type"] == "Viscera" and witch.viscera(slot)


def test_two_hands_trade_together_or_keep_the_starting_staff(witch: Engine) -> None:
    def item(name: str, base: str, life: int) -> dict[str, str]:
        return {"raw": f"Rarity: RARE\n{name}\n{base}\n+{life} to maximum Life"}

    witch.equip("Weapon 1", raw=item("Oak Shell", "Gnarled Branch", 100)["raw"])
    opts = GearSearchOptions(
        slots=("Weapon 1", "Weapon 2"),
        uniques=False,
        rares=None,
        candidates=(
            item("Twig", "Driftwood Wand", 60),
            item("Bark", "Splintered Tower Shield", 70),
        ),
    )
    goal = Goal({"Life": 1})
    single = search_gear(witch, goal, opts)
    assert not single.moves
    assert not search_gear(
        witch, goal, replace(opts, weapon_pairs=True, slots=("Weapon 1",))
    ).moves
    pair = search_gear(witch, goal, replace(opts, weapon_pairs=True))
    assert pair.fitness == pytest.approx(single.fitness + 30)
    assert witch.get_item("Weapon 1")["item"]["title"] == "Twig"
    assert witch.get_item("Weapon 2")["item"]["title"] == "Bark"


def test_anoint_search_compares_worn_amulet_and_respects_passive_exclusions(
    witch: Engine,
) -> None:
    witch.equip("Amulet", unique="Karui Ward")
    goal = Goal({"EnemyCurseLimit": 1})
    node = next(n for n in witch.anoints() if n["name"] == "Whispers of Doom")
    assert search_anoint(witch, goal, excluded={node["id"]}) is None
    move = search_anoint(witch, goal)
    assert move and move.name == node["name"] and move.fitness == 2
    assert witch.get_item("Amulet")["item"]["title"] == "Karui Ward"


def test_skills_share_socket_reservation_and_curse_limits(witch: Engine) -> None:
    raw = "Rarity: RARE\nTest Vest\nSimple Robe\nSockets: B-B-B"
    witch.equip("Body Armour", raw=raw)
    witch.set_config(
        custom_mods="+200 to all Attributes\nRegenerate 400 Mana per second"
    )
    witch.set_skills([{"slot": "Body Armour", "gems": [{"name": "Arc"}]}])
    old = witch.get_skills()["groups"][0]
    goal = Goal({"CombinedDPS": 1})
    all_except_mine = frozenset(
        g["name"]
        for g in witch.gems(False)
        if g["name"] != "Pyroclast Mine of Sabotage"
    )
    assert not search_skills(witch, goal, SkillPackageOptions(all_except_mine)).moves
    result = search_skills(witch, goal)
    assert result.fitness > result.fitness_before and len(result.moves) == 2
    assert witch.get_skills()["groups"][0] == old
    assert all(m.slot == "Body Armour" for m in result.moves)
    evaluation = witch.evaluate(
        ["Mana", "ManaCost", "ManaUnreserved", "EnemyCurseLimit"]
    )
    stats = evaluation["stats"]
    assert len(evaluation["curses"]) == stats["EnemyCurseLimit"] == 1
    assert stats["ManaCost"] <= stats["ManaUnreserved"] < stats["Mana"]
    assert not evaluation["warnings"] and not search_skills(witch, goal).moves
    search_build(
        witch,
        goal,
        BuildSearchOptions(
            parts=("supports",), rounds=1, skill_package=SkillPackageOptions()
        ),
    )
    assert witch.get_skills()["groups"][0] == old
    cramped = {
        "raw": "Rarity: RARE\nTiny Vest\nSimple Robe\nSockets: B\n+80 to maximum Life"
    }
    gear = search_gear(
        witch,
        Goal({"Life": 1}),
        GearSearchOptions(
            slots=("Body Armour",), uniques=False, rares=None, candidates=(cramped,)
        ),
    )
    assert not gear.moves and any("sockets" in row.reason for row in gear.rejected)
