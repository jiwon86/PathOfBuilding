"""Support badges reflect the native calculated socket groups."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine, default_poe2_repo_root


def test_poe1_support_state_preserves_parts_and_skips_disabled_gems(
    engine: Engine,
) -> None:
    engine.set_class("Ranger")
    engine.set_level(90)
    engine.equip("Weapon 1", craft={"base": "Short Bow"})
    engine.set_skills(
        [
            {
                "gems": [
                    {"name": "Explosive Arrow", "level": 1},
                    {"name": "Faster Attacks", "level": 1},
                    {"name": "Faster Attacks", "level": 2},
                    {"name": "Melee Physical Damage", "level": 1},
                    {"name": "Mirage Archer", "level": 1, "enabled": False},
                ]
            },
            {
                "enabled": False,
                "gems": [
                    {"name": "Fireball", "level": 1},
                    {"name": "Added Lightning Damage", "level": 1},
                ],
            },
        ]
    )
    original = engine.save_xml()
    assert "supported" not in engine.get_skills()["groups"][0]["gems"][1]

    state = engine.call("skills.get", includeSupportState=True)
    active, superseded, linked, incompatible, disabled = state["groups"][0]["gems"]
    native = next(gem for gem in engine.gems() if gem["name"] == "Explosive Arrow")
    assert active["parts"] == native["parts"] and active["parts"]
    assert superseded["name"] == linked["name"]
    assert superseded["supported"] is False
    assert linked["supported"] is True
    assert incompatible["supported"] is False
    assert disabled["enabled"] is False and "supported" not in disabled
    assert "supported" not in state["groups"][1]["gems"][1]
    assert "usedLineageCount" not in state
    assert engine.save_xml() == original


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_poe2_support_state_counts_enabled_lineage_sockets() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(90)
        engine.set_skills(
            [
                {
                    "gems": [
                        {"name": "Spark", "level": 12},
                        {"name": "Considered Casting", "level": 1},
                        {"name": "Heavy Swing", "level": 1},
                        {"name": "Rakiata's Flow", "level": 1},
                    ]
                },
                {
                    "enabled": False,
                    "gems": [
                        {"name": "Spark", "level": 12},
                        {"name": "Rakiata's Flow", "level": 1},
                    ],
                },
            ]
        )
        original = engine.save_xml()
        state = engine.call("skills.get", includeSupportState=True)
        _, linked, incompatible, lineage = state["groups"][0]["gems"]
        assert linked["supported"] is True
        assert incompatible["supported"] is False
        assert lineage["isLineage"] and lineage["supported"] is True
        assert state["usedLineageCount"] == 1 and state["maxLineageCount"] == 1
        assert "supported" not in state["groups"][1]["gems"][1]
        assert engine.save_xml() == original

        engine.equip("Weapon 1", unique="Taryn's Shiver")
        granted = next(
            group["index"]
            for group in engine.get_skills()["groups"]
            if group["gems"][0]["name"] == "Freezing Shards"
        )
        engine.change_gem(granted, 2, "Rapid Casting II", level=1)
        group = engine.call("skills.get", includeSupportState=True)["groups"][
            granted - 1
        ]
        assert group["source"]
        assert group["gems"][1]["name"] == "Rapid Casting II"
        assert group["gems"][1]["supported"] is True
