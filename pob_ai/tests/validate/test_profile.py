"""describe: what a build is, read from the engine once."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.engine import Engine
from pob_ai.validate import (
    CIRCUMSTANCE_STATS,
    DESCRIPTION_VERSION,
    STATS,
    damage,
    describe,
    share_lost,
)

from .. import real_characters
from ..conftest import ARC_LINKS
from ..helpers import character_state

ARCHER = real_characters.LIGHTNING_ARROW[0]
# Configuration that is not an assumption about a fight: what the character chose, and how Path
# of Building is told to count.
CHARACTER = {"bandit", "pantheonMajorGod", "pantheonMinorGod", "resistancePenalty"}
COUNTING = {"DisableEHPGainOnBlock", "EHPUnluckyWorstOf"}
# How every build is counted on the basis of comparison.
COUNTED_ALIKE = {"DisableEHPGainOnBlock": True}
RAGING_SPIRITS = ["Summon Raging Spirit", "Minion Damage", "Melee Splash"]


def assumed(config: dict[str, Any]) -> list[str]:
    return [
        option
        for option in config
        if option not in CHARACTER | COUNTING and not option.endswith("Mode")
    ]


def like_for_like(config: dict[str, Any]) -> dict[str, Any]:
    """The configuration changes that make the basis builds are compared on."""
    return {
        **{option: None for option in config if option not in CHARACTER},
        **COUNTED_ALIKE,
    }


def test_description_says_what_a_real_character_is(
    engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    profile = described[ARCHER]
    engine.import_code(real_characters.code(ARCHER))
    assert profile["descriptionVersion"] == DESCRIPTION_VERSION
    assert (profile["class"], profile["ascendancy"], profile["level"]) == (
        "Ranger",
        "Deadeye",
        100,
    )
    assert profile["treeVersion"] == engine.info["latestTreeVersion"]
    assert profile["points"]["used"] == profile["points"]["available"] == 123
    skill = profile["mainSkill"]
    assert skill["name"] == "Lightning Arrow" and "disabled" not in skill
    assert len(skill["links"]) == 6 and "Lightning Arrow" in skill["links"]
    assert profile["otherSkills"] and all(profile["otherSkills"])

    # The numbers are the engine's, as the character is set up.
    assert profile["stats"] == engine.evaluate(STATS)["stats"]
    assert damage(profile) == profile["stats"]["CombinedDPS"] > 1e6
    assert profile["warnings"] == engine.evaluate()["warnings"]

    # What it wears: the second weapon set and the flasks are not among the items.
    worn = {item["slot"]: item for item in profile["items"]}
    assert {"Weapon 1", "Weapon 2", "Helmet", "Body Armour", "Belt", "Head"} <= set(
        worn
    )
    assert not any("Swap" in slot or slot.startswith("Flask") for slot in worn)
    assert sum(item["kind"] in ("jewel", "abyssal") for item in profile["items"]) >= 5
    # A foil unique is a "relic" to Path of Building.
    assert worn["Belt"]["rarity"] == "RELIC" and worn["Belt"]["unmodelled"]
    assert profile["emptySlots"] == []

    assert [flask["slot"] for flask in profile["flasks"]] == [
        f"Flask {number}" for number in range(1, 6)
    ]
    assert all(flask["inUse"] and flask["applied"] for flask in profile["flasks"])
    assert all(
        flask["useLines"] == ["Used when Charges reach full"]
        for flask in profile["flasks"]
    )
    # What was set for this character, without the defaults every build starts with.
    assert profile["config"] == engine.get_config()["changed"]
    assert profile["config"]["conditionEnemyShocked"] is True
    assert "enemyIsBoss" not in profile["config"]
    assert profile["unmodelled"]["items"] and profile["unmodelled"]["passives"]
    assert all(
        line.split(": ", 1)[1].strip() for line in profile["unmodelled"]["passives"]
    )


def test_describing_leaves_the_build_as_it_is(engine: Engine) -> None:
    engine.import_code(real_characters.code(real_characters.FLASK_BUILD))
    before = character_state(engine)
    describe(engine)
    assert character_state(engine) == before


def test_circumstances_are_what_really_changing_them_gives(
    engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    profile, code = described[ARCHER], real_characters.code(ARCHER)
    circumstances = profile["circumstances"]
    assert set(circumstances) == {"afterBeingHit", "flasksNotInUse", "nothingAssumed"}
    # This character has no Full DPS, so there is none to work out again, and no minion.
    compared = [
        stat
        for stat in CIRCUMSTANCE_STATS
        if stat not in ("FullDPS", "Minion.CombinedDPS")
    ]
    assert all(set(numbers) == set(compared) for numbers in circumstances.values())

    engine.import_code(code)
    for flask in profile["flasks"]:
        engine.set_flask_active(flask["slot"], False)
    assert engine.evaluate(compared)["stats"] == circumstances["flasksNotInUse"]

    # Nothing assumed: what the character is stays, what the fight is like goes, and the
    # numbers are counted as every build's are.
    engine.import_code(code)
    engine.set_config(like_for_like(profile["config"]), custom_mods="")
    assert engine.evaluate(compared)["stats"] == circumstances["nothingAssumed"]
    kept = engine.get_config()["values"]
    assert kept["bandit"] == profile["config"]["bandit"]
    assert kept["DisableEHPGainOnBlock"] is True

    engine.import_code(code)
    engine.set_config(
        {"conditionBeenHitRecently": True, "conditionBeenHitByAttackRecently": True}
    )
    assert engine.evaluate(compared)["stats"] == circumstances["afterBeingHit"]

    # The flasks and the assumptions carry a good part of this character's numbers.
    stats = profile["stats"]
    assert share_lost(stats, circumstances["flasksNotInUse"], "TotalEHP") > 0.2  # type: ignore[operator]
    assert share_lost(stats, circumstances["nothingAssumed"], "CombinedDPS") > 0.5  # type: ignore[operator]


def test_assumptions_are_weighed_one_at_a_time(
    engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    profile = described[ARCHER]
    assumptions = profile["assumptions"]
    assert 3 <= len(assumptions) <= 8
    weights = [
        max(abs(entry.get("damage", 0)), abs(entry.get("hitPool", 0)))
        for entry in assumptions
    ]
    assert weights == sorted(weights, reverse=True) and weights[-1] >= 0.02
    assert {entry["option"] for entry in assumptions} <= set(assumed(profile["config"]))

    # The heaviest one, for this archer: what the Trinity support is assumed to have built up.
    heaviest = assumptions[0]
    assert heaviest["option"] == "configResonanceCount"
    assert heaviest["value"] == profile["config"]["configResonanceCount"]
    engine.import_code(real_characters.code(ARCHER))
    engine.set_config({heaviest["option"]: None})
    without = engine.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"]
    assert heaviest["damage"] == pytest.approx(
        1 - without / profile["stats"]["CombinedDPS"], abs=1e-4
    )


def test_build_with_nothing_set_up_has_nothing_to_take_away(witch: Engine) -> None:
    profile = describe(witch)
    assert profile["mainSkill"] == {
        "name": "Arc",
        "links": [gem["name"] for gem in ARC_LINKS],
    }
    assert profile["flasks"] == [] and profile["items"] == []
    assert profile["config"] == {} and profile["assumptions"] == []
    assert profile["customMods"] == []
    # It is compared on the same basis as every other build, and loses nothing on it.
    assert set(profile["circumstances"]) == {"afterBeingHit", "nothingAssumed"}
    stats = profile["stats"]
    # (Full DPS is worked out again only for a build that has one.)
    assert profile["circumstances"]["nothingAssumed"] == {
        stat: stats[stat]
        for stat in CIRCUMSTANCE_STATS
        if stat in stats and stat != "FullDPS"
    }
    assert damage(profile, "nothingAssumed") == damage(profile) > 0
    assert {"Weapon 1", "Weapon 2", "Helmet", "Belt", "Head", "Leg"} <= set(
        profile["emptySlots"]
    )
    assert "Weapon 1 Swap" not in profile["emptySlots"]
    assert "bloodline" not in profile and "Minion.CombinedDPS" not in stats


def test_weapon_for_both_hands_leaves_no_empty_slot_beside_it(witch: Engine) -> None:
    witch.equip("Weapon 1", raw="Rarity: NORMAL\nDriftwood Wand")
    assert "Weapon 2" in describe(witch)["emptySlots"]
    witch.equip("Weapon 1", raw="Rarity: NORMAL\nGnarled Branch")
    profile = describe(witch)
    assert (
        "Weapon 2" not in profile["emptySlots"]
        and "Weapon 1" not in profile["emptySlots"]
    )


def test_characters_path_of_building_shows_no_damage_for(
    described: dict[str, dict[str, Any]],
) -> None:
    # Chaos Inoculation and spectres: one life, and no damage until a spectre is chosen.
    spectres = described[real_characters.SPECTRES]
    assert spectres["stats"]["Life"] == 1 and spectres["stats"]["EnergyShield"] > 3000
    assert spectres["mainSkill"]["name"] == "Raise Spectre" and damage(spectres) == 0
    assert "Chaos Inoculation" in spectres["keystones"]
    # Spectres stay once they are raised.
    assert spectres["mainSkill"]["minions"] == "permanent"


def test_damage_of_a_minion_skill_is_what_its_minions_deal(engine: Engine) -> None:
    engine.set_class("Witch", "Necromancer")
    engine.set_level(90)
    engine.set_skills(
        [{"slot": "Body Armour", "gems": [{"name": name} for name in RAGING_SPIRITS]}]
    )
    profile = describe(engine)
    stats = profile["stats"]
    assert stats["CombinedDPS"] == 0 and stats["Minion.Life"] > 0
    assert damage(profile) == stats["Minion.CombinedDPS"] > 0
    plain = profile["circumstances"]["nothingAssumed"]
    assert damage(profile, "nothingAssumed") == plain["Minion.CombinedDPS"] > 0
    # Raging spirits last a few seconds and have to be summoned again and again.
    assert profile["mainSkill"]["minions"] == "temporary"


def test_flask_that_is_not_in_use_is_described_so(engine: Engine) -> None:
    engine.import_code(real_characters.code(ARCHER))
    engine.set_flask_active("Flask 2", False)
    profile = describe(engine)
    in_use = {flask["slot"]: flask["inUse"] for flask in profile["flasks"]}
    assert in_use == {f"Flask {n}": n != 2 for n in range(1, 6)}
    # Without Mageblood, what is applied is what is ticked.
    assert all(flask["applied"] == flask["inUse"] for flask in profile["flasks"])


def test_what_the_character_chose_stays_on_the_basis_of_comparison(
    witch: Engine,
) -> None:
    # Helping Alira gives every elemental resistance 15%: a choice of the character, which no
    # comparison takes away.
    witch.set_config({"bandit": "Alira"})
    profile = describe(witch)
    assert profile["config"] == {"bandit": "Alira"}
    plain = profile["circumstances"]["nothingAssumed"]
    assert plain["FireResist"] == profile["stats"]["FireResist"]
    witch.set_config({"bandit": None})
    assert describe(witch)["stats"]["FireResist"] == plain["FireResist"] - 15


def test_nothing_gained_when_hit_counts_on_the_basis_of_comparison(
    engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    # The chieftain recovers life when hit, which makes a pool of several hits last far longer.
    # Path of Building counts that unless told not to. Real characters come told not to, a build
    # made here does not, and the basis counts it for neither.
    name = real_characters.RIGHTEOUS_FIRE
    engine.import_code(real_characters.code(name))
    engine.set_config({"DisableEHPGainOnBlock": None})
    counted = describe(engine)
    assert counted["stats"]["TotalEHP"] > described[name]["stats"]["TotalEHP"] * 1.2
    engine.set_config(like_for_like(counted["config"]), custom_mods="")
    plain = counted["circumstances"]["nothingAssumed"]
    assert engine.evaluate(["TotalEHP"])["stats"]["TotalEHP"] == plain["TotalEHP"]


def test_custom_modifiers_are_described_and_left_off_the_basis(witch: Engine) -> None:
    witch.set_config(custom_mods="+1000 to maximum Life\n100% increased Spell Damage")
    profile = describe(witch)
    assert profile["customMods"] == [
        "+1000 to maximum Life",
        "100% increased Spell Damage",
    ]
    without = profile["circumstances"]["withoutCustomMods"]
    assert without["Life"] <= profile["stats"]["Life"] - 1000
    assert without["CombinedDPS"] < profile["stats"]["CombinedDPS"]
    # The basis of comparison has no modifiers added by hand.
    witch.set_config(custom_mods="")
    plain = describe(witch)
    assert (
        profile["circumstances"]["nothingAssumed"]
        == (plain["circumstances"]["nothingAssumed"])
    )
    assert without == {
        stat: value
        for stat, value in plain["stats"].items()
        if stat in CIRCUMSTANCE_STATS and stat != "FullDPS"
    }


def test_switching_a_limit_off_is_an_assumption(witch: Engine) -> None:
    # Emperor's Vigilance lets unblocked hits bypass energy shield. Telling Path of Building
    # to switch that off is not a way of counting: on the basis of comparison it holds again.
    witch.equip("Weapon 2", unique="Emperor's Vigilance")
    in_force = describe(witch)
    witch.set_config({"EVBypass": True})
    switched_off = describe(witch)
    assert switched_off["config"] == {"EVBypass": True}
    assert switched_off["stats"]["TotalEHP"] > in_force["stats"]["TotalEHP"] * 1.05
    assert (
        switched_off["circumstances"]["nothingAssumed"]
        == in_force["circumstances"]["nothingAssumed"]
    )
    (owed,) = switched_off["assumptions"]
    assert owed["option"] == "EVBypass" and owed["hitPool"] > 0.05


def test_ways_of_counting_are_the_same_for_every_build_compared(
    engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    profile = described[ARCHER]
    engine.import_code(real_characters.code(ARCHER))
    # Counted otherwise for this build alone: unluckily, and with what is gained when hit.
    engine.set_config({"EHPUnluckyWorstOf": 4, "DisableEHPGainOnBlock": None})
    otherwise = describe(engine)
    assert otherwise["config"]["EHPUnluckyWorstOf"] == 4
    assert otherwise["stats"]["TotalEHP"] < profile["stats"]["TotalEHP"]
    assert (
        otherwise["circumstances"]["nothingAssumed"]
        == profile["circumstances"]["nothingAssumed"]
    )
    # Neither is an assumption about the fight.
    assert not {entry["option"] for entry in otherwise["assumptions"]} & COUNTING
