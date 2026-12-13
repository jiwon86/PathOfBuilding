"""judge: what the rules find in a described build, and how much each finding weighs."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from pob_ai.engine import Engine
from pob_ai.validate import (
    CAUTION,
    ERROR,
    LIKE_FOR_LIKE,
    NOTE,
    Finding,
    compare,
    damage,
    describe,
    judge,
    passes,
)

from .. import real_characters
from ..conftest import ARC_LINKS
from ..helpers import melee_with_a_tincture, nearest

ARCHER = real_characters.LIGHTNING_ARROW[0]


def test_only_the_flask_dependent_fixture_loses_chaos_protection(
    described: dict[str, dict[str, Any]],
) -> None:
    reports = {
        name: found(judge(profile), "chaos-flask-uptime")
        for name, profile in described.items()
    }
    assert {name for name, rows in reports.items() if rows} == {
        real_characters.FLASK_BUILD
    }
    (warning,) = reports[real_characters.FLASK_BUILD]
    assert warning.weight == CAUTION
    assert "80.0% minimum" in warning.message and "100.0% average" in warning.message
    assert "16 unreserved life" in warning.message


def found(findings: list[Finding], rule: str) -> list[Finding]:
    return [finding for finding in findings if finding.rule == rule]


def one(findings: list[Finding], rule: str) -> Finding:
    (finding,) = found(findings, rule)
    return finding


@pytest.fixture
def archer(described: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """A copy of a real character's description for a test to alter."""
    return copy.deepcopy(described[ARCHER])


# --------------------------------------------------------------------------------------------------
# On real characters
# --------------------------------------------------------------------------------------------------


def test_real_characters_pass_what_weighs_as_an_error(
    described: dict[str, dict[str, Any]],
) -> None:
    for name, profile in described.items():
        findings = judge(profile)
        if name == real_characters.OVER_RESERVED:
            continue
        assert passes(findings), (name, [f for f in findings if f.weight == ERROR])
        # Every one of them is told what its numbers rest on.
        assert found(findings, "flasks") and found(findings, "unmodelled")


def test_export_that_cannot_be_is_an_error(
    described: dict[str, dict[str, Any]],
) -> None:
    # The one exception among the real characters: its export has every aura switched on, and
    # together they reserve more mana than it has.
    findings = judge(described[real_characters.OVER_RESERVED])
    assert not passes(findings)
    errors = [finding for finding in findings if finding.weight == ERROR]
    assert {finding.rule for finding in errors} == {"pob-warning"}
    assert any("unreserved Mana is negative" in finding.message for finding in errors)
    assert findings[: len(errors)] == errors


def test_what_an_unfinished_real_character_is_cautioned_about(
    described: dict[str, dict[str, Any]],
) -> None:
    findings = judge(described[real_characters.UNFINISHED])
    assert one(findings, "resistances").weight == CAUTION
    assert "fire 64%, cold 59%" in one(findings, "resistances").message
    # A mark it cannot pay for is not the skill it deals its damage with.
    warning = one(findings, "pob-warning")
    assert warning.weight == CAUTION and "Sniper's Mark" in warning.message
    assert one(findings, "empty-slots").message.endswith("Head, Body, Arm, Leg")


def test_no_damage_shown_is_a_caution_not_an_error(
    described: dict[str, dict[str, Any]],
) -> None:
    findings = judge(described[real_characters.SPECTRES])
    assert one(findings, "skill").weight == CAUTION
    assert "Raise Spectre" in one(findings, "skill").message
    # It cannot pay for the summon out of what is left either: used once, that is no error.
    costs = [f for f in found(findings, "pob-warning") if "Raise Spectre" in f.message]
    assert costs and all(finding.weight == CAUTION for finding in costs)
    assert passes(findings)


def test_damage_minions_deal_is_damage(engine: Engine) -> None:
    # Raging spirits come without being chosen, and what they deal is the build's damage.
    engine.set_class("Witch", "Necromancer")
    engine.set_level(90)
    gems = ["Summon Raging Spirit", "Minion Damage", "Melee Splash"]
    engine.set_skills(
        [{"slot": "Body Armour", "gems": [{"name": name} for name in gems]}]
    )
    assert not found(judge(describe(engine)), "skill")


def test_summon_that_cannot_be_paid_for_weighs_by_whether_its_minions_stay(
    engine: Engine,
) -> None:
    # Raging spirits last five seconds, so they are summoned again and again; with all of her
    # mana reserved she cannot summon them once. (Spectres stay once raised: that case is a
    # caution, above.)
    engine.set_class("Witch", "Necromancer")
    engine.set_level(90)
    engine.equip("Amulet", unique="Astramentis")
    engine.set_skills(
        [
            {
                "slot": "Body Armour",
                "gems": [{"name": "Summon Raging Spirit", "level": 1}],
            },
            {"gems": [{"name": "Wrath", "level": 1}, {"name": "Zealotry", "level": 1}]},
        ]
    )
    profile = describe(engine)
    assert profile["stats"]["ManaUnreserved"] == 0
    findings = judge(profile)
    assert not passes(findings)
    (cost,) = found(findings, "pob-warning")
    assert cost.weight == ERROR
    assert cost.message.endswith(
        "You do not have enough Mana to use: Summon Raging Spirit"
    )

    # A golem stays once summoned, however much damage it deals.
    engine.set_skills(
        [{"slot": "Body Armour", "gems": [{"name": "Summon Stone Golem"}]}]
    )
    golem = describe(engine)
    assert golem["mainSkill"]["minions"] == "permanent" and damage(golem) > 0
    golem["warnings"] = ["You do not have enough Mana to use: Summon Stone Golem"]
    assert one(judge(golem), "pob-warning").weight == CAUTION


def test_modifiers_added_by_hand_are_a_caution(witch: Engine) -> None:
    witch.set_config(custom_mods="+200 to Intelligence\n+1000 to maximum Life")
    finding = one(judge(describe(witch)), "custom-mods")
    assert finding.weight == CAUTION
    assert finding.message.startswith(
        "the numbers count 2 modifiers added by hand in the configuration, which nothing the "
        "character wears, allocates or links gives: +200 to Intelligence; +1000 to maximum "
        "Life. Without them: "
    )
    assert "effective hit pool -" in finding.message
    witch.set_config(custom_mods="+1000 to maximum Life")
    assert one(judge(describe(witch)), "custom-mods").message.startswith(
        "the numbers count 1 modifier added by hand"
    )
    witch.set_config(custom_mods="")
    assert not found(judge(describe(witch)), "custom-mods")


def test_flask_a_build_stands_on_is_reported_not_faulted(
    described: dict[str, dict[str, Any]],
) -> None:
    findings = judge(described[real_characters.FLASK_BUILD])
    flasks = one(findings, "flasks")
    assert flasks.weight == NOTE
    assert "effective hit pool -74%" in flasks.message
    assert (
        "Coruscating Elixir, Ruby Flask (Reused at the end of this Flask's effect)"
        in flasks.message
    )
    assert passes(findings)
    # What the flask does that Path of Building cannot model is said as well.
    assert "Removes all but one Life on use" in " ".join(
        described[real_characters.FLASK_BUILD]["unmodelled"]["items"]
    )


def test_assumptions_are_named_with_what_they_are_worth(
    described: dict[str, dict[str, Any]],
) -> None:
    note = one(judge(described[ARCHER]), "assumptions")
    assert note.weight == NOTE
    assert note.message.startswith(
        f"on the basis builds are compared on ({LIKE_FOR_LIKE}): damage -79%"
    )
    assert "configResonanceCount=50 (without it: damage -31%)" in note.message


def test_build_that_assumes_nothing_is_told_what_counting_alike_takes(
    archer: dict[str, Any],
) -> None:
    # A build made here assumes nothing, but life gained on block can be counted into its hit
    # pool, which the basis of comparison does not count for any build.
    archer["config"], archer["assumptions"] = {}, []
    plain = archer["circumstances"]["nothingAssumed"]
    plain.update(
        CombinedDPS=archer["stats"]["CombinedDPS"],
        TotalEHP=archer["stats"]["TotalEHP"] * 0.6,
    )
    note = one(judge(archer), "assumptions")
    assert note.message == (
        f"on the basis builds are compared on ({LIKE_FOR_LIKE}): effective hit pool -40%."
    )
    plain["TotalEHP"] = archer["stats"]["TotalEHP"]
    assert not found(judge(archer), "assumptions")


# --------------------------------------------------------------------------------------------------
# Rule by rule, on a real character's description with one thing changed
# --------------------------------------------------------------------------------------------------


def test_clean_description_has_no_errors_or_cautions(archer: dict[str, Any]) -> None:
    assert {finding.weight for finding in judge(archer)} == {NOTE}


def test_more_points_than_the_level_gives_is_an_error(archer: dict[str, Any]) -> None:
    archer["points"]["used"] = archer["points"]["available"] + 2
    archer["points"]["ascendancyUsed"] = 9
    messages = [finding.message for finding in found(judge(archer), "points")]
    assert messages == [
        "125 passive points are spent and a level 100 character has 123",
        "9 ascendancy points are spent and a level 100 character has 8",
    ]
    assert not passes(judge(archer))


def test_attributes_below_what_gear_asks_for_are_an_error(
    archer: dict[str, Any],
) -> None:
    archer["stats"]["Int"] = archer["stats"]["ReqInt"] - 12
    finding = one(judge(archer), "attributes")
    assert finding.weight == ERROR
    assert finding.message == "143 intelligence where the gear and gems ask for 155"


def test_cost_warning_weighs_by_the_skill_it_is_about(archer: dict[str, Any]) -> None:
    archer["warnings"] = ["You do not have enough Mana to use: Frenzy, Lightning Arrow"]
    assert one(judge(archer), "pob-warning").weight == ERROR
    archer["warnings"] = ["You do not have enough Mana to use: Frenzy, Blink Arrow"]
    assert one(judge(archer), "pob-warning").weight == CAUTION
    # A main skill that deals no damage is not paid for with every use.
    archer["warnings"] = ["You do not have enough Mana to use: Lightning Arrow"]
    archer["stats"]["CombinedDPS"] = archer["stats"]["FullDPS"] = 0
    assert one(judge(archer), "pob-warning").weight == CAUTION


def test_warnings_weigh_by_whether_the_build_can_be(archer: dict[str, Any]) -> None:
    cannot_be = [
        "Your unreserved Life is below 1",
        "You have too many gems in your Gloves slot",
        "You are exceeding jewel limit with the jewel Watcher's Eye",
        # PoB2: 무기 세트 포인트보다 많은 무기 세트 패시브
        "You have allocated 11 too many weapon set 1 passives",
    ]
    can_be = [
        "Ignite DPS exceeds in game limit",
        "You have more than one Aspect skill active",
    ]
    advice = [
        "You have eligible items missing an anoint: Amulet",
        # PoB2: 한쪽 무기 세트에 남은 무기 세트 포인트 안내
        "You have 3 Weapon set 2 passives available",
    ]
    archer["warnings"] = [*cannot_be, *can_be, *advice]
    findings = found(judge(archer), "pob-warning")
    assert [(f.weight, f.message.split(": ", 1)[1]) for f in findings] == [
        *((ERROR, warning) for warning in cannot_be),
        *((CAUTION, warning) for warning in can_be),
    ]


def test_warning_is_left_out_only_when_a_rule_states_it_with_numbers(
    archer: dict[str, Any],
) -> None:
    about_numbers = [
        "You have too many passive points allocated",
        "You have too many secondary ascendancy points allocated",
        "You do not meet the Strength requirement of Kaom's Heart",
        "You do not meet the Omniscience requirement of Arc",
    ]
    archer["warnings"] = list(about_numbers)
    # The description has no numbers that say the same, so nothing else would say it: the
    # warnings stay, as errors. (A description made before omniscience was read has none.)
    findings = judge(archer)
    assert not found(findings, "points") and not found(findings, "attributes")
    assert [
        (f.weight, f.message.split(": ", 1)[1]) for f in found(findings, "pob-warning")
    ] == [(ERROR, warning) for warning in about_numbers]

    # With the numbers, each is said once, by the rule that has them.
    archer["points"]["used"] = archer["points"]["available"] + 1
    archer["points"]["secondaryAscendancyUsed"] = 9
    archer["stats"].update(Str=10, Omni=13, ReqOmni=775)
    findings = judge(archer)
    assert not found(findings, "pob-warning")
    assert len(found(findings, "points")) == 2
    assert [finding.message for finding in found(findings, "attributes")] == [
        "10 strength where the gear and gems ask for 72",
        "13 omniscience where the gear and gems ask for 775",
    ]


def test_limit_of_the_game_switched_off_is_a_caution(archer: dict[str, Any]) -> None:
    assert not found(judge(archer), "limits-off")
    archer["config"]["ignoreJewelLimits"] = True
    finding = one(judge(archer), "limits-off")
    assert finding.weight == CAUTION
    assert finding.message == (
        "the configuration switches a limit of the game off (ignoreJewelLimits): jewels "
        "count beyond the number of them the game allows"
    )
    # What the numbers owe to it is said where it is known.
    archer["config"]["ignoreItemDisablers"] = True
    archer["assumptions"].append(
        {
            "option": "ignoreItemDisablers",
            "value": True,
            "damage": 0.31,
            "hitPool": 0.02,
        }
    )
    messages = [finding.message for finding in found(judge(archer), "limits-off")]
    assert len(messages) == 2
    assert messages[0].endswith(
        "items count that the game would disable. With the limit in force: damage -31%"
    )
    archer["config"]["EVBypass"] = True
    messages = [finding.message for finding in found(judge(archer), "limits-off")]
    assert messages[2] == (
        "the configuration switches a limit of the game off (EVBypass): unblocked hits do "
        "not bypass energy shield, as Emperor's Vigilance says they do"
    )


def test_cost_that_recovery_does_not_cover_is_a_caution(archer: dict[str, Any]) -> None:
    assert not found(judge(archer), "upkeep")
    archer["stats"].update(ManaPerSecondCost=310.4, ManaLeechGainRate=120.0)
    finding = one(judge(archer), "upkeep")
    assert finding.weight == CAUTION
    assert finding.message.startswith(
        "the skill costs 310 mana per second and regeneration and leech return 136"
    )
    archer["stats"].update(ESPerSecondCost=50.0)
    assert len(found(judge(archer), "upkeep")) == 2


def test_interval_changes_only_repeated_cost_and_never_hides_a_single_payment(
    archer: dict[str, Any],
) -> None:
    archer["stats"].update(
        LifeCost=427,
        LifePerSecondCost=1283,
        LifeUnreserved=400,
        NetLifeRegen=110,
        LifeLeechGainRate=0,
    )
    archer["warnings"] = [
        "You do not have enough Life to use: " + archer["mainSkill"]["name"]
    ]
    assert "1283 life" in one(judge(archer), "upkeep").message
    slower = judge(archer, effective_interval_sec=4)
    assert not found(slower, "upkeep")
    assert one(slower, "pob-warning").weight == ERROR
    faster = judge(archer, effective_interval_sec=2)
    assert "213.50 life" in one(faster, "upkeep").message
    assert archer["stats"]["LifePerSecondCost"] == 1283


def test_cost_is_set_against_what_is_left_after_the_build_damages_itself(
    archer: dict[str, Any],
) -> None:
    # The search's default goal counts the same way: net regeneration where Path of Building works
    # one out, and leech.
    stats = archer["stats"]
    regeneration = stats["ManaRegenRecovery"]
    stats.update(ManaPerSecondCost=regeneration - 1, ManaLeechGainRate=0)
    assert not found(judge(archer), "upkeep")
    # Path of Building works out every pool's net regeneration for a build that damages itself.
    stats.update(
        TotalBuildDegen=10.0,
        NetLifeRegen=stats["LifeRegenRecovery"],
        NetEnergyShieldRegen=stats["EnergyShieldRegenRecovery"],
        NetManaRegen=regeneration - 10,
    )
    finding = one(judge(archer), "upkeep")
    assert finding.weight == CAUTION
    assert finding.message.startswith(
        f"the skill costs {regeneration - 1:.0f} mana per second and regeneration and leech "
        f"return {regeneration - 10:.0f} after what the build does to itself;"
    )


def test_resistance_below_the_cap_is_a_caution(archer: dict[str, Any]) -> None:
    archer["stats"]["LightningResist"] = 74
    assert one(judge(archer), "resistances").message == (
        "below 75% resistance: lightning 74%"
    )
    # Chaos resistance is not asked for: real characters have anything from -60%.
    archer["stats"].update(LightningResist=75, ChaosResist=-60)
    assert not found(judge(archer), "resistances")


def test_hit_pool_that_ends_with_the_first_hit_is_a_caution(
    archer: dict[str, Any],
) -> None:
    pool = archer["stats"]["TotalEHP"]
    archer["circumstances"]["afterBeingHit"]["TotalEHP"] = pool * 0.9
    assert not found(judge(archer), "first-hit")
    archer["circumstances"]["afterBeingHit"]["TotalEHP"] = pool * 0.7
    finding = one(judge(archer), "first-hit")
    assert finding.weight == CAUTION and finding.message.startswith("30% of")


def test_flask_note_says_what_is_there(archer: dict[str, Any]) -> None:
    for flask in archer["flasks"]:
        flask["inUse"] = flask["applied"] = False
    assert one(judge(archer), "flasks").message == "no flask is in use"
    archer["flasks"] = []
    assert one(judge(archer), "flasks").message.startswith("the build has no flasks")


def test_mageblood_is_named_as_what_keeps_flasks_up(
    engine: Engine, described: dict[str, dict[str, Any]], archer: dict[str, Any]
) -> None:
    assert "Mageblood" not in one(judge(archer), "flasks").message
    belt = next(item for item in archer["items"] if item["slot"] == "Belt")
    belt["name"] = "Mageblood, Heavy Belt"
    assert one(judge(archer), "flasks").message.endswith(
        "Mageblood is worn, which keeps the magic utility flasks among them up whatever "
        "their boxes say"
    )
    # As it is on the real character that wears one, and with its boxes unticked: what the
    # belt keeps up still counts, so the build is not taken for one without flasks.
    spectres = one(judge(described[real_characters.SPECTRES]), "flasks")
    assert "Mageblood is worn" in spectres.message
    engine.import_code(real_characters.code(real_characters.SPECTRES))
    for flask in described[real_characters.SPECTRES]["flasks"]:
        engine.set_flask_active(flask["slot"], False)
    unticked = describe(engine)
    assert not any(flask["inUse"] for flask in unticked["flasks"])
    assert sum(flask["applied"] for flask in unticked["flasks"]) == 4
    note = one(judge(unticked), "flasks").message
    assert note.startswith("The numbers count these as up: ") and "Granite" in note


def test_tinctures_stay_active_with_the_flasks_not_in_use(engine: Engine) -> None:
    # A tincture goes into a flask slot, but it is no flask. This one's critical strike chance
    # shows in the damage, the Granite Flask in the armour.
    melee_with_a_tincture(engine)
    profile = describe(engine)
    assert [(flask["name"], flask["tincture"]) for flask in profile["flasks"]] == [
        ("Rosethorn Tincture", True),
        ("Granite Flask", False),
    ]
    unticked = profile["circumstances"]["flasksNotInUse"]
    assert unticked["CombinedDPS"] == profile["stats"]["CombinedDPS"]
    assert unticked["TotalEHP"] < profile["stats"]["TotalEHP"]
    # The tincture is worth something: with its box unticked as well the damage is lower.
    (both,) = engine.what_if(
        [{"flasks": {"Flask 1": False, "Flask 2": False}}], stats=["CombinedDPS"]
    )["results"]
    assert both["stats"]["CombinedDPS"] < unticked["CombinedDPS"]
    assert one(judge(profile), "flasks").message == (
        "The numbers count these as up: Granite Flask. The numbers count these tinctures as "
        "active, also with the flasks not in use: Rosethorn Tincture"
    )
    # Next to real characters, it has one flask in use.
    assert compare(profile, [profile])["usual"]["flasksInUse"]["build"] == 1


def test_resistance_capped_only_by_a_flask_is_a_caution(
    described: dict[str, dict[str, Any]], archer: dict[str, Any]
) -> None:
    # The Soulrend character on Coruscating Elixir: fire and lightning are capped while its
    # flasks are up and fall to 59% and 64% with their boxes unticked.
    finding = one(
        judge(described[real_characters.FLASK_BUILD]), "resistances-without-flasks"
    )
    assert finding.weight == CAUTION
    assert finding.message == (
        "at 75% or more only while the flasks are up; with their in-use boxes unticked: "
        "fire 59%, lightning 64%"
    )
    assert not found(judge(archer), "resistances-without-flasks")


def test_disabled_skill_is_an_error(archer: dict[str, Any]) -> None:
    archer["mainSkill"]["disabled"] = "Main Hand weapon is not usable with this skill"
    finding = one(judge(archer), "skill")
    assert finding.weight == ERROR
    assert finding.message == (
        "Lightning Arrow cannot be used: Main Hand weapon is not usable with this skill"
    )


def test_boundless_numbers_are_left_out_of_shares(archer: dict[str, Any]) -> None:
    # Behind full block Path of Building counts the hit pool as boundless.
    archer["circumstances"]["nothingAssumed"]["TotalEHP"] = float("inf")
    archer["circumstances"]["afterBeingHit"]["TotalEHP"] = "inf"
    findings = judge(archer)
    assert not found(findings, "first-hit")
    # The damage it loses is said, the boundless pool is not.
    assert one(findings, "assumptions").message.startswith(
        f"on the basis builds are compared on ({LIKE_FOR_LIKE}): damage -79%. "
    )


# --------------------------------------------------------------------------------------------------
# On builds made here
# --------------------------------------------------------------------------------------------------


def test_build_that_cannot_work_is_caught(witch: Engine) -> None:
    # A bare level 90 witch cannot even use her gems: they ask for more intelligence than she has.
    bare = one(judge(describe(witch)), "attributes")
    assert (
        bare.weight == ERROR
        and "intelligence where the gear and gems ask for 155" in bare.message
    )
    witch.set_config(custom_mods="+200 to Intelligence")
    assert passes(judge(describe(witch)))

    # A support that asks for strength the witch does not have.
    witch.set_skills(
        [
            {
                "slot": "Body Armour",
                "gems": [ARC_LINKS[0], {"name": "Melee Physical Damage"}],
            }
        ]
    )
    findings = judge(describe(witch))
    assert not passes(findings)
    assert (
        "strength where the gear and gems ask for"
        in one(findings, "attributes").message
    )

    # More auras than the mana holds.
    auras = ["Wrath", "Anger", "Hatred", "Grace", "Determination", "Discipline"]
    witch.set_skills(
        [
            {"slot": "Body Armour", "gems": ARC_LINKS},
            {"gems": [{"name": name} for name in auras]},
        ]
    )
    findings = judge(describe(witch))
    errors = {
        f.message.split(": ", 1)[1]
        for f in found(findings, "pob-warning")
        if f.weight == ERROR
    }
    assert "Your unreserved Mana is negative" in errors
    assert any(
        error.startswith("You do not have enough Mana to use:") and "Arc" in error
        for error in errors
    )

    # More passives than the level gives.
    witch.set_skills([{"slot": "Body Armour", "gems": ARC_LINKS}])
    witch.allocate(nearest(witch, "Notable", min_dist=4)["id"])
    witch.set_level(2)
    assert "passive points are spent" in one(judge(describe(witch)), "points").message


def test_requirement_of_omniscience_is_read_like_the_other_attributes(
    witch: Engine,
) -> None:
    # Crystallised Omniscience turns every attribute requirement into one of omniscience, which
    # a bare witch has almost none of. Path of Building warns in words; the rule has the numbers.
    witch.equip("Amulet", unique="Crystallised Omniscience")
    profile = describe(witch)
    assert profile["stats"]["Omni"] < profile["stats"]["ReqOmni"]
    assert any("Omniscience requirement" in warning for warning in profile["warnings"])

    findings = judge(profile)
    assert not passes(findings)
    (finding,) = found(findings, "attributes")
    assert finding.weight == ERROR
    assert "omniscience where the gear and gems ask for" in finding.message
    assert not found(findings, "pob-warning")


def test_bonus_that_ends_with_the_first_hit_is_found_on_a_real_item(
    engine: Engine,
) -> None:
    # Kintsugi: 35% less damage taken while the character has not been hit recently. Path of
    # Building counts that until the configuration says otherwise.
    engine.set_class("Ranger", "Deadeye")
    engine.set_level(90)
    engine.set_skills([{"slot": "Weapon 1", "gems": [{"name": "Lightning Arrow"}]}])
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nShort Bow")
    assert not found(judge(describe(engine)), "first-hit")

    engine.equip("Body Armour", unique="Kintsugi")
    finding = one(judge(describe(engine)), "first-hit")
    assert finding.weight == CAUTION
    assert 20 <= int(finding.message.split("%")[0]) <= 35
    engine.set_config({"conditionBeenHitRecently": True})
    assert not found(judge(describe(engine)), "first-hit")


def test_build_that_burns_more_than_it_recovers_is_an_error(
    engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    # A real Righteous Fire character burns itself and regenerates more than that.
    real = described[real_characters.RIGHTEOUS_FIRE]
    assert real["stats"]["TotalBuildDegen"] > 0 and real["stats"]["NetLifeRegen"] > 0
    assert not found(judge(real), "degeneration")

    # A Chieftain with nothing but the skill burns to death.
    engine.set_class("Marauder", "Chieftain")
    engine.set_level(90)
    engine.set_skills([{"slot": "Body Armour", "gems": [{"name": "Righteous Fire"}]}])
    profile = describe(engine)
    finding = one(judge(profile), "degeneration")
    assert finding.weight == ERROR and not passes(judge(profile))
    burned = profile["stats"]["TotalBuildDegen"]
    lost = -profile["stats"]["NetLifeRegen"]
    assert finding.message == (
        f"the build damages itself by {burned:.0f} per second and loses {lost:.0f} life "
        "per second after regeneration and leech"
    )
    # The skill costs nothing, so there is no upkeep to speak of.
    assert not found(judge(profile), "upkeep")
    # Leech counts as it does for the cost of a skill.
    profile["stats"]["LifeLeechGainRate"] = lost + 1
    assert not found(judge(profile), "degeneration")


def test_damage_a_pool_cannot_take_falls_through_to_life(engine: Engine) -> None:
    # Path of Building gives energy shield that regenerates all of the damage, as though it never
    # ran dry: life shows no loss. A hundred energy shield is gone at once, and life takes the rest.
    engine.set_class("Marauder", "Chieftain")
    engine.set_level(90)
    engine.set_skills([{"slot": "Body Armour", "gems": [{"name": "Righteous Fire"}]}])
    shield = "+100 to maximum Energy Shield\nRegenerate 10 Energy Shield per second\n"
    engine.set_config(custom_mods=shield + "Regenerate 1500 Life per second")
    profile = describe(engine)
    stats = profile["stats"]
    assert stats["NetLifeRegen"] == 1500 and stats["NetEnergyShieldRegen"] < -1500
    finding = one(judge(profile), "degeneration")
    assert finding.weight == ERROR
    dry = -stats["NetEnergyShieldRegen"]
    assert finding.message == (
        f"the build damages itself by {stats['TotalBuildDegen']:.0f} per second and loses "
        f"{dry - 1500:.0f} life per second after regeneration and leech, counting what energy "
        "shield cannot take"
    )
    # Leech into energy shield counts for it.
    stats["EnergyShieldLeechGainRate"] = dry
    assert not found(judge(profile), "degeneration")

    # With regeneration enough for the rest, life holds and the shield stays empty.
    engine.set_config(custom_mods=shield + "Regenerate 2000 Life per second")
    profile = describe(engine)
    finding = one(judge(profile), "degeneration")
    assert finding.weight == CAUTION
    assert finding.message == (
        f"the build damages itself by {profile['stats']['TotalBuildDegen']:.0f} per second; "
        f"energy shield loses {dry:.0f} per second after regeneration and leech and runs dry, "
        f"and life takes the rest and still gains {2000 - dry:.0f} per second"
    )


def _burning_elementalist(engine: Engine, custom_mods: str) -> None:
    engine.set_class("Witch", "Elementalist")
    engine.set_level(90)
    engine.set_skills(
        [{"slot": "Body Armour", "gems": [{"name": "Righteous Fire", "level": 1}]}]
    )
    engine.set_config(custom_mods="+135% to Fire Resistance\n" + custom_mods)


def test_a_drain_of_a_pool_of_its_own_is_no_damage(engine: Engine) -> None:
    # The Agnostic sacrifices a fifth of the mana every second to recover life. Path of Building
    # takes that from the mana's regeneration, where it is no damage: an empty pool sacrifices
    # nothing, and life is left to regenerate against the burning.
    _burning_elementalist(
        engine,
        "+5000 to maximum Mana\n70% reduced Life Recovery Rate\n"
        "Regenerate 1000 Life per Second",
    )
    engine.allocate(19732)  # The Agnostic
    profile = describe(engine)
    stats = profile["stats"]
    assert stats["NetManaRegen"] == stats["ManaRegenRecovery"] < -1000
    assert stats["TotalBuildDegen"] > 0 and stats["NetLifeRegen"] > 0
    assert not found(judge(profile), "degeneration")

    # With Mind over Matter the mana is given part of the burning as well. It drains anyway, and
    # how much of the burning an emptied pool still takes is not in the numbers.
    engine.allocate(34098)  # Mind Over Matter
    profile = describe(engine)
    stats = profile["stats"]
    share = stats["ManaRegenRecovery"] - stats["NetManaRegen"]
    assert share > 0 and stats["NetLifeRegen"] > 0
    finding = one(judge(profile), "degeneration")
    assert finding.weight == CAUTION
    assert finding.message == (
        f"the build damages itself by {stats['TotalBuildDegen']:.0f} per second; mana loses "
        f"{-stats['NetManaRegen']:.0f} per second after regeneration and leech and runs dry; "
        "it drains by more than it regenerates without the damage, so how much of it reaches "
        f"life is not worked out (life gains {stats['NetLifeRegen']:.0f} per second without it)"
    )


def test_what_mana_may_take_of_the_damage_is_not_counted_against_life(
    engine: Engine,
) -> None:
    # With Mind over Matter, part of what energy shield cannot take goes to mana; with Eldritch
    # Battery all of it does. Which share mana takes is not in the numbers, so the shield running
    # dry is not life's loss.
    _burning_elementalist(
        engine,
        "Regenerate 220 Life per second\nRegenerate 300 Mana per second\n"
        "Regenerate 10 Energy Shield per second\n+300 to maximum Energy Shield",
    )
    engine.allocate(56075)  # Eldritch Battery
    engine.allocate(34098)  # Mind Over Matter
    profile = describe(engine)
    stats = profile["stats"]
    assert stats["sharedMindOverMatter"] > 0
    lost, left = -stats["NetEnergyShieldRegen"], stats["NetLifeRegen"]
    assert lost > left > 0
    finding = one(judge(profile), "degeneration")
    assert finding.weight == CAUTION
    assert finding.message == (
        f"the build damages itself by {stats['TotalBuildDegen']:.0f} per second; energy "
        f"shield loses {lost:.0f} per second after regeneration and leech and runs dry; part "
        "of the rest is taken from mana before life, so how much of it reaches life is not "
        f"worked out (life gains {left:.0f} per second without it)"
    )
