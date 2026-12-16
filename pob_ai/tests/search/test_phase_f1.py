"""3.30 엔진에서 목표, 상시 플라스크, 혈통 및 보조 토템의 실제 비용을 검증한다."""

import math
from dataclasses import replace

import pytest
from jsonschema import Draft202012Validator

from pob_ai.agent.goalspec import GOAL_SCHEMA, goal_from_spec
from pob_ai.engine import Engine, EngineCommandError
from pob_ai.improve import UpgradeBudget, improve_build
from pob_ai.search import (
    BuildSearchOptions,
    Goal,
    SkillPackageOptions,
    TreeSearchOptions,
    balanced_goal,
    search_build,
    search_skills,
    search_tree,
)


def test_max_hit_and_movement_use_the_weakest_element_and_respect_ci(
    witch: Engine,
) -> None:
    witch.equip("Helmet", craft={"base": "Iron Circlet"})
    ci = next(
        n for n in witch.nodes(types=["Keystone"]) if n["name"] == "Chaos Inoculation"
    )
    witch.allocate(ci["id"])
    spec = {
        "max_hit_weight": 0.8,
        "movement_weight": 0.4,
        "min_phys_max_hit": 5000,
        "min_ele_max_hit": 3000,
        "min_chaos_max_hit": 8000,
    }
    assert Draft202012Validator(GOAL_SCHEMA).is_valid(spec)
    assert not Draft202012Validator(GOAL_SCHEMA).is_valid({"min_phys_max_hit": -1})
    goal = balanced_goal(
        max_hit_weight=0.8,
        movement_weight=0.4,
        min_phys_max_hit=5000,
        min_ele_max_hit=3000,
        min_chaos_max_hit=8000,
    )
    assert goal == goal_from_spec(spec)
    actual = witch.evaluate(goal.stats)["stats"]
    assert actual["ChaosMaximumHitTaken"] == math.inf
    p = actual["PhysicalMaximumHitTaken"]
    elems = [actual[k + "MaximumHitTaken"] for k in ("Fire", "Cold", "Lightning")]
    base = balanced_goal(max_hit_weight=0).objective(actual)
    assert goal.objective(actual) == pytest.approx(
        base
        * math.sqrt(p * min(elems)) ** 0.8
        * actual["EffectiveMovementSpeedMod"] ** 0.4
    )
    assert goal.shortfalls(actual)["PhysicalMaximumHitTaken"] == 5000 - p
    assert "ChaosMaximumHitTaken" not in goal.shortfalls(actual)
    assert all(
        k + "Resist" in goal.required_stats for k in ("Fire", "Cold", "Lightning")
    )
    immune = {
        **actual,
        "FireMaximumHitTaken": math.inf,
        "ColdMaximumHitTaken": 1000,
        "LightningMaximumHitTaken": 3000,
    }
    assert goal.objective(immune) == pytest.approx(
        base * math.sqrt(p * 1000) ** 0.8 * actual["EffectiveMovementSpeedMod"] ** 0.4
    )
    all_immune = {
        **actual,
        **{
            kind + "MaximumHitTaken": math.inf
            for kind in ("Physical", "Fire", "Cold", "Lightning")
        },
    }
    assert math.isfinite(goal.fitness(all_immune))
    assert goal.objective(all_immune) >= goal.objective(immune)
    assert goal.fitness({**all_immune, "CombinedDPS": 0}) == 0
    imported = balanced_goal(maximum_hit_floors={"Fire": 6000})
    imported = goal_from_spec(spec, default=imported)
    assert "FireResist" not in imported.required_stats
    assert (
        next(
            r.minimum for r in imported.requirements if r.label == "FireMaximumHitTaken"
        )
        == 6000
    )


def test_endgame_enchants_four_permanent_magic_flasks(witch: Engine) -> None:
    witch.equip("Belt", unique="Mageblood", unique_roll=1.0)
    preset = BuildSearchOptions().with_power_search(
        90, endgame=True, skill_package=False
    )
    slots = tuple(f"Flask {i}" for i in range(1, 5))
    options = replace(
        preset,
        rounds=1,
        parts=("flasks",),
        flasks=replace(preset.flasks, slots=slots, bases=0, uniques=False),
    )
    result = search_build(witch, Goal({"Armour": 1.0}), options)
    assert result.rounds[0].flasks and len(result.rounds[0].flasks.moves) == 4
    for slot in slots:
        row = witch.get_item(slot)
        assert (
            row["minUptime"] == 100 and row["flaskPermanent"] and not row["flaskActive"]
        )
        raw = row["item"]["raw"]
        assert all(
            line in raw
            for line in (
                "25% increased effect",
                "70% increased effect",
                "Gains no Charges during Effect",
            )
        )
    assert len({witch.get_item(slot)["item"]["baseName"] for slot in slots}) == 4
    granite = next(
        m
        for m in result.rounds[0].flasks.moves
        if m.item["craft"]["base"] == "Granite Flask"
    )
    unenchanted = {k: v for k, v in granite.item["craft"].items() if k != "enchant"}
    armour = witch.evaluate(["Armour"])["stats"]["Armour"]
    witch.equip(granite.slot, craft=unenchanted)
    assert witch.get_item(granite.slot)["minUptime"] == 100
    assert witch.evaluate(["Armour"])["stats"]["Armour"] < armour
    template = witch.affixes({"base": "Granite Flask"})["enchants"]["INSTILLING"][0]
    enchant = {"orb": "INSTILLING", "mod": template}
    witch.equip("Flask 5", craft={"base": "Granite Flask", "enchant": enchant})
    assert template in witch.get_item("Flask 5")["item"]["raw"]
    for base, mod in (
        ("Divine Life Flask", template),
        ("Granite Flask", "150% increased effect"),
    ):
        with pytest.raises(EngineCommandError, match="unavailable flask enchant"):
            witch.equip(
                "Flask 5", craft={"base": base, "enchant": {**enchant, "mod": mod}}
            )
    witch.unequip("Belt")
    witch.set_config({}, custom_mods="Flasks gain 60 Charges every 3 seconds")
    assert witch.get_item(granite.slot)["minUptime"] == 100
    witch.equip(granite.slot, craft=granite.item["craft"])
    timed = witch.get_item(granite.slot)
    assert 0 < timed["minUptime"] <= timed["avgUptime"] < 100


def test_new_tree_compares_available_bloodlines_with_shared_ascendancy_points(
    engine: Engine,
) -> None:
    engine.set_class("Witch")
    engine.set_level(35)
    engine.set_skills([{"gems": [{"name": "Arc", "level": 1}]}])
    preset = BuildSearchOptions().with_power_search(35, endgame=True)
    assert (
        preset.tree.search_bloodline
        and preset.skill_package
        and preset.skill_package.secondary_damage
    )
    assert (
        not TreeSearchOptions().search_bloodline
        and not SkillPackageOptions().secondary_damage
    )
    original = engine.summary()
    assert (
        original["secondaryAscendClassName"] == "None"
        and original["treeVersion"] == engine.info["latestTreeVersion"]
    )
    result = search_tree(
        engine,
        Goal({"PhysicalMaximumHitTaken": 1.0}),
        replace(preset.tree, bloodline_points=2, refinements=0),
    )
    final = engine.summary()
    available = {
        c["name"]: c["internalName"] for c in engine.classes()["secondaryAscendancies"]
    }
    selected = available[final["secondaryAscendClassName"]]
    assert selected not in {"Warden", "Warlock", "Primalist"}
    assert any(
        n.get("ascendancy") == selected and n["type"] != "AscendClassStart"
        for n in engine.nodes(allocated=True)
    )
    points = final["points"]
    assert 0 < points["secondaryAscendancyUsed"] == points["ascendancyUsed"] <= 2
    assert points["used"] <= points["available"] and not result.warnings
    assert result.fitness > result.fitness_before


def test_import_keeps_selected_bloodline_when_core_is_protected(engine: Engine) -> None:
    engine.set_class("Witch", None, "Lycia Bloodline")
    engine.set_level(35)
    engine.set_skills([{"gems": [{"name": "Arc", "level": 1}]}])
    engine.import_code(engine.export_code())
    preset = BuildSearchOptions().with_power_search(
        35, endgame=True, skill_package=False, clusters=False
    )
    outcome = improve_build(
        engine,
        UpgradeBudget.for_scope("surgical", rounds=1),
        Goal({"PhysicalMaximumHitTaken": 1.0}),
        options=replace(
            preset, parts=("tree",), tree=replace(preset.tree, refinements=0)
        ),
    )
    assert outcome.fitness > outcome.fitness_before
    assert engine.summary()["secondaryAscendClassName"] == "Lycia Bloodline"


@pytest.mark.parametrize(
    ("skill", "delivery"),
    [("Arc", "Spell Totem"), ("Lightning Arrow", "Ballista Totem")],
)
def test_independent_totems_trade_placement_time_for_sustained_damage(
    engine: Engine, skill: str, delivery: str
) -> None:
    engine.set_class("Witch" if skill == "Arc" else "Ranger")
    engine.set_level(90)
    main_slot = "Weapon 1"
    base = "Driftwood Wand" if skill == "Arc" else "Short Bow"
    engine.equip(main_slot, raw=f"Rarity: NORMAL\n{base}\nSockets: W\nImplicits: 0")
    free_slot, links = ("Body Armour", 6) if skill == "Arc" else ("Gloves", 4)
    spare = (
        "Simple Robe\nSockets: B-R-R-G-B-B"
        if links == 6
        else "Wool Gloves\nSockets: B-R-R-G"
    )
    engine.equip(free_slot, raw=f"Rarity: NORMAL\n{spare}\nImplicits: 0")
    engine.equip("Amulet", unique="Astramentis", unique_roll=1)
    for slot in ("Ring 1", "Ring 2"):
        engine.equip(slot, unique="Praxis", unique_roll=1)
    engine.set_skills(
        [
            {
                "slot": main_slot,
                "gems": [{"name": skill, "level": 4}],
                "includeInFullDPS": True,
            }
        ]
    )
    goal = Goal({"FullDPS": 1.0})
    before = engine.evaluate(goal.stats)
    if skill == "Arc":
        engine.select_skill_group(1, include_in_full_dps=False)
        assert engine.evaluate(goal.stats)["stats"]["FullDPS"] == 0
        preset = BuildSearchOptions().with_power_search(90, endgame=True)
        build = search_build(
            engine,
            goal,
            replace(
                preset,
                parts=("supports",),
                supports=replace(preset.supports, links=1),
                rounds=1,
            ),
        )
        assert build.fitness_before == pytest.approx(before["stats"]["FullDPS"])
        result = build.rounds[0].skill_package
        assert result and build.fitness == pytest.approx(result.sustained_full_dps)
    else:
        result = search_skills(engine, goal, SkillPackageOptions(secondary_damage=True))
    move = next(m for m in result.moves if m.sustained_full_dps is not None)
    assert (
        move.slot == free_slot
        and move.sustained_full_dps
        and move.sustained_full_dps > before["stats"]["FullDPS"]
    )
    linked = engine.get_skills(applied_supports=True)
    assert linked["mainSocketGroup"] == 1 and len(linked["activeTotemGroups"]) == 1
    index = linked["activeTotemGroups"][0]
    group = linked["groups"][index - 1]
    assert (
        group["includeInFullDPS"]
        and 4
        <= len(group["gems"])
        <= engine.get_item(free_slot)["item"]["largestLink"]
        == links
    )
    assert group["gems"][0]["name"] == skill
    main = engine.evaluate(["FullDPS", "ManaPerSecondCost", "ManaRegenRecovery"])
    engine.select_skill_group(index)
    assert {delivery, "Multiple Totems"}.issubset(
        engine.get_skills(applied_supports=True)["appliedSupports"]
    )
    aux = engine.evaluate(
        ["ActiveTotemLimit", "TotemDuration", "TotemPlacementTime", "ManaCost"]
    )
    stats = aux["stats"]
    assert not set(aux["warnings"] + main["warnings"]).difference(before["warnings"])
    count = group["gems"][0]["count"]
    assert count == stats["ActiveTotemLimit"] and count >= 3
    rate = math.ceil(count / 2) / stats["TotemDuration"]
    free = 1 - rate * stats["TotemPlacementTime"]
    assert move.sustained_full_dps == pytest.approx(main["stats"]["FullDPS"] * free)
    assert (
        stats["ManaCost"] * rate + main["stats"]["ManaPerSecondCost"] * free
        <= main["stats"]["ManaRegenRecovery"]
    )
    engine.select_skill_group(1)
    engine.import_code(engine.export_code())
    assert engine.get_skills(applied_supports=True)["activeTotemGroups"] == [index]
    assert engine.get_skills()["groups"][index - 1]["gems"][0]["count"] == count
    assert not search_skills(
        engine, goal, SkillPackageOptions(secondary_damage=True)
    ).moves


def test_totems_need_an_independent_link_and_recovery_for_recasting(
    engine: Engine,
) -> None:
    engine.set_class("Witch")
    engine.set_level(90)
    engine.equip(
        "Body Armour",
        raw="Rarity: NORMAL\nSimple Robe\nSockets: B-R-R-B-B-B\nImplicits: 0",
    )
    engine.equip("Amulet", unique="Astramentis", unique_roll=1.0)
    engine.set_skills(
        [
            {
                "slot": "Body Armour",
                "gems": [{"name": "Arc", "level": 1}],
                "includeInFullDPS": True,
            }
        ]
    )
    goal = Goal({"FullDPS": 1})
    allowed = {"Arc", "Spell Totem", "Multiple Totems", "Controlled Destruction"}
    opts = SkillPackageOptions(
        frozenset(g["name"] for g in engine.gems() if g["name"] not in allowed),
        secondary_damage=True,
    )
    engine.set_config({}, custom_mods="Regenerate 60 Mana per second")
    # 주 스킬의 단일 6링크에 빈 자리가 다섯이어도 별개의 토템 링크를 만들 수 없다.
    assert not search_skills(engine, goal, opts).moves
    engine.equip(
        "Gloves", raw="Rarity: NORMAL\nWool Gloves\nSockets: B-R-R-B\nImplicits: 0"
    )
    engine.set_config({}, custom_mods="Regenerate 6 Mana per second")
    main = engine.evaluate(["ManaPerSecondCost", "ManaRegenRecovery", "FullDPS"])[
        "stats"
    ]
    assert main["ManaPerSecondCost"] <= main["ManaRegenRecovery"]
    original = engine.get_skills()
    assert (
        not search_skills(engine, goal, opts).moves and engine.get_skills() == original
    )
    engine.set_config({}, custom_mods="Regenerate 60 Mana per second")
    gained = search_skills(engine, goal, opts)
    assert gained.sustained_full_dps and gained.sustained_full_dps > main["FullDPS"]
