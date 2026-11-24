"""Imported builds whose resistance, links and flask slots have mechanical roles."""

import math

import pytest

from pob_ai.diagnose import detect_core_locks
from pob_ai.engine import Engine
from pob_ai.improve import UpgradeBudget, default_improve_goal, improve_build
from pob_ai.search import BuildSearchOptions, GearSearchOptions
from pob_ai.tests.helpers import melee_with_a_tincture
from pob_ai.validate import RESISTANCE_MECHANICS, describe, judge


@pytest.mark.parametrize(
    "conversion", [False, True], ids=["prototype", "tempered-divine-flesh"]
)
def test_upgrades_keep_negative_resists_and_improve_native_hit_pools(
    engine: Engine, conversion: bool
) -> None:
    engine.set_class("Witch", "Elementalist")
    engine.set_level(90)
    engine.set_skills([{"slot": "Helmet", "gems": [{"name": "Arc", "level": 18}]}])
    engine.set_config({"enemyIsBoss": "Pinnacle", "resistancePenalty": -60})
    if conversion:
        engine.equip("Weapon 2", unique="Mahuxotl's Machination")
        engine.allocate(36634)
        engine.equip(
            "Jewel 36634", unique="Lethal Pride", variant="Rakiata (Tempered by War)"
        )
        engine.allocate(34098)
    else:
        engine.equip("Body Armour", unique="Doryani's Prototype")
    engine.import_code(engine.export_code())
    protected = ("Cold", "Lightning") if conversion else ("Lightning",)
    goal = default_improve_goal(engine)
    floors = {r.label: r.minimum for r in goal.requirements}
    before = describe(engine)
    cautions = " ".join(f.message for f in judge(before) if f.rule == "resistances")
    assert "fire" in cautions and (("cold" in cautions) == (not conversion))
    for element in protected:
        assert element.lower() not in cautions and element + "Resist" not in floors
        assert (
            floors[element + "MaximumHitTaken"]
            == before["stats"][element + "MaximumHitTaken"]
        )
        probe = engine.what_if(
            [{"extraMods": [f"+10% to {element} Resistance"]}],
            stats=["CombinedDPS", "TotalEHP", element + "MaximumHitTaken"],
        )
        original, more = probe["base"]["stats"], probe["results"][0]["stats"]
        assert (
            more[element + "MaximumHitTaken"] == original[element + "MaximumHitTaken"]
        )
        assert more["TotalEHP"] == original["TotalEHP"]
        if not conversion:
            assert more["CombinedDPS"] < original["CombinedDPS"]
    ring = {
        "raw": "Rarity: RARE\nStorm Loop\nCoral Ring\nImplicits: 1\n+25 to maximum Life\n"
        "+70 to maximum Life\n25% increased Lightning Damage\n+35% to Fire Resistance"
    }
    gear = GearSearchOptions(
        slots=("Ring 1",), uniques=False, rares=None, candidates=(ring,)
    )
    result = improve_build(
        engine,
        UpgradeBudget.for_scope("surgical", max_respec_points=0),
        options=BuildSearchOptions(parts=("gear",), honest=True, gear=gear),
    )
    assert result.improved and result.fitness > result.fitness_before
    engine.import_code(result.after_code)
    after = describe(engine)["stats"]
    for stat in (
        "CombinedDPS",
        "TotalEHP",
        *(e + "MaximumHitTaken" for e in protected),
    ):
        assert after[stat] > before["stats"][stat]
    for e in protected:
        assert after[e + "Resist"] == before["stats"][e + "Resist"] < 0


def test_hit_only_conversion_preserves_dot_warning_and_other_incoming_damage(
    witch: Engine,
) -> None:
    witch.set_config(custom_mods="100% of Cold Damage from Hits taken as Fire Damage")
    first = describe(witch)
    assert first["stats"]["ColdResistMitigatesHits"] == 0
    assert first["stats"]["ColdResistMitigatesDots"] == 1
    assert any(
        "damage over time" in f.message for f in judge(first) if f.rule == "resistances"
    )
    witch.set_config(
        custom_mods="100% of Cold Damage taken as Fire Damage\n10% of Physical Damage taken as Cold Damage\nArmour also applies to Lightning Damage taken from Hits"
    )
    current = witch.evaluate(RESISTANCE_MECHANICS)["stats"]
    assert (
        current["ColdResistMitigatesHits"]
        == current["LightningResistMitigatesHits"]
        == 1
    )
    assert {"ColdResist", "LightningResist"} <= {
        r.label for r in default_improve_goal(witch).requirements
    }
    witch.equip("Flask 1", raw="Rarity: NORMAL\nGranite Flask")
    witch.set_flask_active("Flask 1", True)
    witch.set_config(
        custom_mods="100% of Cold Damage taken as Fire Damage while using a Flask"
    )
    temporary = describe(witch)
    assert temporary["stats"]["ColdResistMitigatesHits"] == 0
    assert temporary["circumstances"]["flasksNotInUse"]["ColdResistMitigatesHits"] == 1
    assert any(
        "cold" in finding.message
        for finding in judge(temporary)
        if finding.rule == "resistances-without-flasks"
    )
    assert "ColdResist" in {r.label for r in default_improve_goal(witch).requirements}


def test_full_conversion_into_chaos_immunity_has_a_scored_hit_floor(
    witch: Engine,
) -> None:
    keystone = next(
        n for n in witch.nodes(types=["Keystone"]) if n["name"] == "Chaos Inoculation"
    )
    witch.allocate(keystone["id"])
    witch.set_config(custom_mods="100% of Cold Damage taken as Chaos Damage")
    goal = default_improve_goal(witch)
    measured = witch.what_if([{"customMods": False}], stats=goal.stats)
    protected, exposed = measured["base"]["stats"], measured["results"][0]["stats"]
    floor = next(r for r in goal.requirements if r.label == "ColdMaximumHitTaken")
    assert floor.minimum == protected["ColdMaximumHitTaken"] == math.inf
    assert floor.shortfall(protected) == 0 and math.isfinite(goal.fitness(protected))
    assert exposed["ColdMaximumHitTaken"] < math.inf
    assert floor.shortfall(exposed) == math.inf and goal.fitness(exposed) == 0


def test_imported_rare_weapon_tincture_and_exceptional_links(engine: Engine) -> None:
    melee_with_a_tincture(engine)
    engine.equip(
        "Weapon 1",
        raw="Rarity: RARE\nDoom Edge\nCorroded Blade\nImplicits: 0\n"
        "Adds 30 to 55 Physical Damage\n140% increased Physical Damage",
    )
    engine.set_skills(
        [
            {
                "slot": "Weapon 1",
                "gems": [
                    {"name": "Cleave"},
                    {"name": "Awakened Melee Physical Damage"},
                ],
            }
        ]
    )
    engine.import_code(engine.export_code())
    locks = {s["slot"]: s for s in detect_core_locks(engine)["slots"]}
    assert any("modelled damage" in reason for reason in locks["Weapon 1"]["reasons"])
    assert "Flask 1" in locks
    options = BuildSearchOptions(
        parts=("flasks",), flasks=GearSearchOptions(slots=("Flask 1",))
    )
    upgrade = improve_build(
        engine, options=options, budget=UpgradeBudget.for_scope("surgical")
    )
    assert (
        "Flask 1" in upgrade.plan["protected_slots"]
        and upgrade.plan["flask_slots"] == []
    )
    assert upgrade.plan["exceptional_supports"]
    assert engine.get_item("Flask 1")["item"]["type"] == "Tincture"
