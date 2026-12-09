"""Support compatibility uses the active native skill and real socket groups."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root


def test_poe1_support_picker_preserves_socketed_gems(engine: Engine) -> None:
    engine.set_class("Witch")
    engine.set_level(90)
    engine.set_skills(
        [
            {"gems": [{"name": "Fireball"}, {"name": "Added Lightning Damage"}]},
            {"enabled": False, "gems": [{"name": "Spark"}]},
        ]
    )
    baseline = engine.save_xml()
    revision = engine.revision

    result = engine.compatible_supports(1)
    assert result["groupIndex"] == 1 and result["activeSkillName"] == "Fireball"
    candidates = result["supports"]
    assert [candidate["compatible"] for candidate in candidates] == sorted(
        (candidate["compatible"] for candidate in candidates), reverse=True
    )
    by_name = {candidate["name"]: candidate for candidate in candidates}
    assert by_name["Added Lightning Damage"]["reason"] == "already_socketed"
    assert by_name["Melee Physical Damage"]["reason"] == "incompatible"

    replacement = engine.compatible_supports(1, replace_index=2)
    old_gem = next(
        candidate
        for candidate in replacement["supports"]
        if candidate["name"] == "Added Lightning Damage"
    )
    assert old_gem["compatible"] and old_gem["reason"] is None
    assert old_gem["color"] == "int" and "lightning" in old_gem["tags"]
    assert engine.compatible_supports(2) == {
        "groupIndex": 2,
        "activeSkillName": None,
        "supports": [],
        "reason": "no_active_skill",
    }
    with pytest.raises(EngineCommandError, match="unknown socket group"):
        engine.compatible_supports(0)
    with pytest.raises(EngineCommandError, match="must identify a support gem"):
        engine.compatible_supports(1, replace_index=1)
    with pytest.raises(EngineCommandError, match="must be an integer"):
        engine.call("skills.compatible_supports", group=1, replaceIndex=1.5)

    assert engine.save_xml() == baseline and engine.revision == revision


def test_poe1_support_picker_keeps_the_groups_native_active_selection(
    engine: Engine,
) -> None:
    engine.set_class("Witch")
    engine.set_level(90)
    engine.set_skills(
        [
            {
                "gems": [
                    {"name": "Heavy Strike"},
                    {"name": "Fireball"},
                    {"name": "Freezing Pulse"},
                ],
                "mainActiveSkill": 2,
            },
            {"gems": [{"name": "Arc"}]},
        ],
        main_socket_group=2,
    )
    result = engine.compatible_supports(1)
    assert result["activeSkillName"] == "Fireball"
    melee = next(
        candidate
        for candidate in result["supports"]
        if candidate["name"] == "Melee Physical Damage"
    )
    assert melee["reason"] == "incompatible"


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_poe2_support_picker_checks_families_and_named_lineage_limits() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(90)
        engine.set_skills(
            [
                {
                    "gems": [
                        {"name": "Spark"},
                        {"name": "Rapid Casting II"},
                        {"name": "Rakiata's Flow"},
                    ]
                },
                {"gems": [{"name": "Spark"}]},
            ]
        )
        engine.equip("Weapon 1 Swap", unique="Taryn's Shiver")
        granted = next(
            group["index"]
            for group in engine.get_skills()["groups"]
            if group["gems"][0]["name"] == "Freezing Shards"
        )
        baseline = engine.save_xml()
        revision = engine.revision

        linked = engine.compatible_supports(1)
        by_name = {candidate["name"]: candidate for candidate in linked["supports"]}
        assert by_name["Rapid Casting II"]["reason"] == "already_socketed"
        assert by_name["Rapid Casting III"]["reason"] == "same_family"
        assert by_name["Rapid Casting III"]["gemFamily"] == ["RapidCasting"]
        assert by_name["Rapid Casting III"]["tier"] == 5
        for slot, name in [(2, "Rapid Casting III"), (3, "Rakiata's Flow")]:
            replacement = engine.compatible_supports(1, replace_index=slot)
            assert next(
                candidate["compatible"]
                for candidate in replacement["supports"]
                if candidate["name"] == name
            )

        other_group = engine.compatible_supports(2)
        by_name = {
            candidate["name"]: candidate for candidate in other_group["supports"]
        }
        assert by_name["Rakiata's Flow"]["reason"] == "lineage_limit"
        assert by_name["Rakiata's Flow"]["isLineage"]
        assert by_name["Arakaali's Lust"]["compatible"]

        from_weapon = engine.compatible_supports(granted)
        assert from_weapon["activeSkillName"] == "Freezing Shards"
        by_name = {
            candidate["name"]: candidate for candidate in from_weapon["supports"]
        }
        assert by_name["Rapid Casting II"]["compatible"]
        assert by_name["Heavy Swing"]["reason"] == "incompatible"
        assert engine.save_xml() == baseline and engine.revision == revision
