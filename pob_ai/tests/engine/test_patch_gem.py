"""Partial edits preserve the rest of the native socket group."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root


def test_patch_keeps_other_fields_and_the_selected_active_gem(engine: Engine) -> None:
    engine.set_class("Witch")
    engine.set_level(90)
    engine.set_skills(
        [
            {
                "mainActiveSkill": 2,
                "gems": [
                    {"name": "Arc", "level": 12},
                    {"name": "Fireball", "level": 14, "quality": 18, "count": 2},
                    {"name": "Added Lightning Damage", "level": 5},
                ],
            }
        ]
    )
    assert engine.evaluate(["CombinedDPS"])["mainSkill"]["name"] == "Fireball"

    result = engine.patch_gem(1, 1, enabled=False)
    assert result["groups"][0]["gems"][0]["enabled"] is False
    assert engine.evaluate(["CombinedDPS"])["mainSkill"]["name"] == "Fireball"
    result = engine.patch_gem(1, 2, "fireball", level=15)
    fireball = result["groups"][0]["gems"][1]
    assert (
        fireball["name"],
        fireball["level"],
        fireball["quality"],
        fireball["count"],
    ) == ("Fireball", 15, 18, 2)
    engine.patch_gem(1, 1, enabled=True)
    assert engine.evaluate(["CombinedDPS"])["mainSkill"]["name"] == "Fireball"

    before = engine.save_xml()
    for edit in ({"level": 999}, {"quality": -1}, {"count": 0}):
        with pytest.raises(EngineCommandError):
            engine.call("skills.change_gem", patch=True, group=1, index=2, **edit)
    assert engine.save_xml() == before

    cases: list[dict[str, Any]] = [
        {"gem": {"group": 1, "index": 3}},
        {"gem": {"group": 1, "index": 3, "name": None}},
    ]
    trials = engine.what_if(cases, stats=["CombinedDPS"])["results"]
    assert trials[0]["stats"] == trials[1]["stats"]
    assert engine.save_xml() == before


def test_patch_changes_the_selected_skill_part_without_relinking(
    engine: Engine,
) -> None:
    engine.set_class("Ranger")
    engine.set_level(90)
    engine.equip("Weapon 1", craft={"base": "Short Bow"})
    engine.set_skills(
        [{"gems": [{"name": "Explosive Arrow", "level": 20, "quality": 11}]}]
    )
    original = engine.get_skills()["groups"][0]["gems"][0]
    assert original["skillPart"] != 1
    before = engine.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"]
    engine.patch_gem(1, 1, skill_part=1)
    after = engine.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"]
    assert after > before
    engine.import_code(engine.export_code())
    gem = engine.get_skills()["groups"][0]["gems"][0]
    assert (gem["name"], gem["skillPart"], gem["level"], gem["quality"]) == (
        "Explosive Arrow",
        1,
        20,
        11,
    )
    assert engine.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"] == pytest.approx(
        after
    )


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_patch_edits_supports_on_a_poe2_granted_skill() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(90)
        engine.equip("Weapon 1", unique="Taryn's Shiver")
        group = next(g for g in engine.get_skills()["groups"] if g.get("source"))
        index = group["index"]
        engine.select_skill_group(index)
        engine.patch_gem(index, 2, "Rapid Casting II", quality=6)
        assert (
            "Rapid Casting II"
            in engine.get_skills(applied_supports=True)["appliedSupports"]
        )

        engine.patch_gem(index, 2, enabled=False)
        skills = engine.get_skills(applied_supports=True)
        support = skills["groups"][index - 1]["gems"][1]
        assert (support["name"], support["quality"], support["enabled"]) == (
            "Rapid Casting II",
            6,
            False,
        )
        assert "Rapid Casting II" not in skills["appliedSupports"]

        engine.patch_gem(index, 2, quality=12, enabled=True)
        engine.import_code(engine.export_code())
        skills = engine.get_skills(applied_supports=True)
        assert skills["groups"][index - 1]["gems"][1]["quality"] == 12
        assert "Rapid Casting II" in skills["appliedSupports"]

        before = engine.save_xml()
        with pytest.raises(EngineCommandError, match="only supports"):
            engine.patch_gem(index, 1, None)
        with pytest.raises(EngineCommandError, match="only supports"):
            engine.patch_gem(index, 2, "Spark")
        assert engine.save_xml() == before

        engine.patch_gem(index, 2, "Considered Casting")
        assert [
            gem["name"] for gem in engine.get_skills()["groups"][index - 1]["gems"]
        ] == ["Freezing Shards", "Considered Casting"]
        result = engine.patch_gem(index, 2, None)
        assert [gem["name"] for gem in result["groups"][index - 1]["gems"]] == [
            "Freezing Shards"
        ]


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_patch_preserves_an_imported_gem_with_an_ambiguous_name() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(90)
        engine.set_skills(
            [{"gems": [{"name": "Unleash Support", "quality": 13}, {"name": "Spark"}]}]
        )
        engine.import_code(engine.export_code())
        result = engine.patch_gem(1, 1, "unleash", enabled=False)
        gem = result["groups"][0]["gems"][0]
        assert (gem["name"], gem["support"], gem["quality"], gem["enabled"]) == (
            "Unleash",
            True,
            13,
            False,
        )
