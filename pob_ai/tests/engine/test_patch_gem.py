"""Partial edits preserve the rest of the native socket group."""

from __future__ import annotations

from typing import Any
from xml.etree import ElementTree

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
def test_patch_edits_supports_on_a_poe2_granted_skill(poe2_engine: Engine) -> None:
    engine = poe2_engine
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


def test_patch_repairs_a_removed_support_on_an_imported_granted_skill(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_class("Sorceress")
    engine.set_level(90)
    engine.equip("Weapon 1", unique="Taryn's Shiver")
    root = ElementTree.fromstring(engine.save_xml())
    skill = root.find("./Skills/SkillSet/Skill[@slot='Weapon 1'][@source]")
    assert skill is not None
    # Native PoB2 v0.25 export. v0.26 no longer has this support.
    skill.append(
        ElementTree.fromstring(
            '<Gem count="1" enableGlobal1="true" enableGlobal2="true" enabled="true" '
            'gemId="Metadata/Items/Gem/SupportGemCatharsis" level="1" nameSpec="Catharsis" '
            'quality="6" skillId="SupportCatharsisPlayer" variantId="CatharsisSupport"/>'
        )
    )
    xml = ElementTree.tostring(root, encoding="unicode")
    engine.load_xml(xml)
    group = next(g for g in engine.get_skills()["groups"] if g.get("source"))
    index = group["index"]
    assert "Catharsis" in group["gems"][1]["error"]

    before = engine.save_xml()
    with pytest.raises(EngineCommandError, match="only supports"):
        engine.patch_gem(index, 2, quality=10)
    with pytest.raises(EngineCommandError, match="only supports"):
        engine.patch_gem(index, 2, "Spark")
    socket = {"group": index, "index": 2}
    previews = engine.what_if(
        [{"gem": socket}, {"gem": {**socket, "name": None}}],
        stats=["CombinedDPS"],
    )["results"]
    assert previews[0]["stats"] == previews[1]["stats"]
    assert engine.save_xml() == before

    replaced = engine.patch_gem(index, 2, "Rapid Casting II")
    assert replaced["groups"][index - 1]["gems"][1]["name"] == "Rapid Casting II"
    assert (
        "Rapid Casting II"
        in engine.get_skills(applied_supports=True)["appliedSupports"]
    )
    engine.load_xml(xml)
    removed = engine.change_gem(index, 2, None)
    assert removed["groups"][index - 1]["gems"] == [group["gems"][0]]
    assert engine.evaluate(["CombinedDPS"])["stats"] == previews[0]["stats"]


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_patch_preserves_an_imported_gem_with_an_ambiguous_name(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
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
