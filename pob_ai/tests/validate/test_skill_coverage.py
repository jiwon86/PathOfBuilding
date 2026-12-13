"""The equipped skill's native numbers, configuration and unmapped effects."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.validate import skill_coverage

pytestmark = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)


def _coverage(engine: Engine) -> list[dict[str, Any]]:
    evaluation = engine.evaluate("all")
    return skill_coverage(
        skills=engine.get_skills(
            applied_supports=True, include_support_state=True, include_tooltips=True
        ),
        main_skill=evaluation["mainSkill"],
        stats=evaluation["stats"],
        config=engine.get_config()["changed"],
        unsupported=engine.diagnostics()["unsupported"],
        game=engine.game,
    )


def test_eviscerate_hit_and_frenzy_assumptions_are_not_a_measured_rotation(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_class("Duelist", "Master at Arms")
    engine.set_level(95)
    engine.equip(
        "Weapon 1",
        raw="Rarity: Rare\nExample Sword\nSanctuary Sword\nImplicits: 0\n"
        "Hits do not remove the Parried Debuff while in your Main Hand",
    )
    engine.set_skills(
        [
            {"gems": [{"name": "Eviscerate", "level": 20, "quality": 20}]},
            {
                "gems": [
                    {"name": "Engage", "level": 20},
                    {"name": "Charge Profusion II"},
                ]
            },
            {"gems": [{"name": "Flame Wall", "level": 18}]},
            {"gems": [{"name": "Spark", "level": 18, "enabled": False}]},
        ]
    )
    engine.set_config(
        {
            "useFrenzyCharges": True,
            "overrideFrenzyCharges": 3,
            "flameWallAddedDamage": True,
        }
    )
    before = engine.save_xml()
    rows = {row["skill"]: row for row in _coverage(engine)}
    assert before == engine.save_xml()
    assert "Spark" not in rows
    main = rows["Eviscerate"]
    assert main["main"] and main["group"] == 1
    hit = next(stat for stat in main["computed"] if stat["metric"] == "AverageDamage")
    assert (
        hit["value"] == engine.evaluate(["AverageDamage"])["stats"]["AverageDamage"] > 0
    )
    assert "hit" in hit["unit"]
    assert main["assumedByConfig"]["overrideFrenzyCharges"] == 3
    assert any(
        "damage ramp" in gap["mechanic"] and "AverageDamage" in gap["affectedMetrics"]
        for gap in main["unmodelled"]
    )
    assert any("replenishment" in gap["mechanic"] for gap in main["unmodelled"])
    engage = rows["Engage"]
    assert not engage["computed"] and not engage["main"]
    assert any(
        gap["source"] == "Engage" and "Consumes Parried" in gap["mechanic"]
        for gap in engage["unmodelled"]
    )
    assert any(
        gap.get("slot") == "Weapon 1" and "Parried" in gap["mechanic"]
        for gap in engage["unmodelled"]
    )
    assert rows["Flame Wall"]["assumedByConfig"] == {"flameWallAddedDamage": True}


def test_applied_support_can_have_unmapped_lines_alongside_item_spread(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_class("Ranger")
    engine.set_level(95)
    engine.equip(
        "Weapon 1",
        raw="Rarity: Rare\nExample Bow\nDualstring Bow\nImplicits: 0\n"
        "Ignites inflicted with this Weapon Spread to other Enemies that stay within 2 metres for 0.5 seconds",
    )
    gems = [{"name": "Spiral Volley", "level": 18}, {"name": "Fire Attunement"}]
    engine.set_skills([{"gems": [*gems, {"name": "Rageforged II"}]}])
    engine.set_config({"multiplierRage": 30, "multiplierIgniteOnEnemy": 1})
    assert not engine.diagnostics()["unsupported"]["gems"]
    main = next(row for row in _coverage(engine) if row["main"])
    assert main["assumedByConfig"]["multiplierRage"] == 30
    assert any(
        gap["source"] == "Rageforged II"
        and gap["supported"]
        and "Rage" in gap["mechanic"]
        for gap in main["unmodelled"]
    )
    assert any(
        "Example Bow" in gap["source"]
        and "Spread" in gap["mechanic"]
        and "IgniteDPS" in gap["affectedMetrics"]
        for gap in main["unmodelled"]
    )
    engine.set_skills([{"gems": [*gems, {"name": "Rageforged II", "enabled": False}]}])
    assert not any(
        gap["source"] == "Rageforged II"
        for row in _coverage(engine)
        for gap in row["unmodelled"]
    )
