"""Native gem preview and equipped tooltip data in both PoB games."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root


def test_poe1_tooltip_uses_socketed_levels_and_keeps_vaal_secondary(
    engine: Engine,
) -> None:
    engine.set_class("Witch")
    engine.set_level(90)
    engine.set_skills(
        [
            {
                "gems": [
                    {"name": "Vaal Arc", "level": 12, "quality": 20},
                    {"name": "Added Lightning Damage", "level": 1},
                ],
            },
        ]
    )
    engine.equip(
        "Weapon 1",
        raw="Rarity: Rare\nLight Finder\nDriftwood Wand\nImplicits: 0\n"
        "+1 to Level of all Lightning Spell Skill Gems",
    )
    baseline = engine.save_xml()
    default_gems = engine.get_skills()["groups"][0]["gems"]
    assert all("tooltip" not in gem and "isGem" not in gem for gem in default_gems)

    arc, support = (
        gem["tooltip"]
        for gem in engine.get_skills(include_tooltips=True)["groups"][0]["gems"]
    )
    assert arc["name"] == "Vaal Arc" and arc["isGem"] and arc["vaal"]
    assert arc["level"] == 12 and arc["effectiveLevel"] == 13
    assert arc["levelSources"] == [{"delta": 1, "source": "Global Modifiers"}]
    assert arc["properties"]["vaalSouls"] > 0
    assert arc["requirements"]["int"] > 0
    assert arc["statSets"][0]["stats"] and arc["qualityStats"]
    assert arc["secondary"]["name"] == "Arc" and not arc["secondary"]["vaal"]
    assert arc["secondary"]["properties"]["cost"].endswith(" Mana")
    assert support["support"] and support["properties"]["costMultiplier"] == 120
    assert support["properties"]["reservationMultiplier"] == 120
    assert support["statSets"][0]["stats"]

    preview = engine.gem_tooltip("Vaal Arc", level=12, quality=0, support=False)
    assert preview["effectiveLevel"] == 12 and preview["effectiveQuality"] == 0
    assert preview["statSets"] != arc["statSets"]
    with pytest.raises(EngineCommandError, match="no data for level"):
        engine.gem_tooltip("Vaal Arc", level=999)
    with pytest.raises(EngineCommandError, match="does not match"):
        engine.gem_tooltip("Vaal Arc", support=True)
    assert engine.save_xml() == baseline


def test_passive_tooltip_can_describe_a_skill_without_a_gem(engine: Engine) -> None:
    engine.set_class("Witch", "Elementalist")
    bastion = next(
        node
        for node in engine.nodes(allocated=False)
        if any("Primal Aegis" in line for line in node["stats"])
    )
    engine.allocate(bastion["id"])
    (group,) = engine.get_skills(include_tooltips=True)["groups"]
    (skill,) = group["gems"]
    tooltip = skill["tooltip"]
    assert skill["sourcePassive"] == bastion["id"] and not skill["isGem"]
    assert tooltip["name"] == "Primal Aegis" and not tooltip["isGem"]
    assert tooltip["description"] and tooltip["statSets"]


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_poe2_tooltip_preserves_stat_sets_and_granted_skills() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(90)
        engine.set_skills(
            [
                {
                    "gems": [
                        {"name": "Spark", "level": 18, "quality": 20},
                        {"name": "Considered Casting", "level": 1},
                    ],
                },
            ]
        )
        engine.equip("Weapon 1", unique="Taryn's Shiver")
        baseline = engine.save_xml()
        groups = engine.get_skills(include_tooltips=True)["groups"]
        active, linked = next(
            group["gems"] for group in groups if not group.get("source")
        )
        assert active["isGem"] and linked["isGem"]
        spark = active["tooltip"]
        assert spark["name"] == "Spark" and spark["tier"] == 1
        assert spark["effectiveLevel"] >= 18 and spark["effectiveQuality"] == 20
        assert [row["label"] for row in spark["statSets"]] == ["Base", "Cold-Infused"]
        assert any(
            line["unsupported"] for row in spark["statSets"] for line in row["stats"]
        )
        assert spark["qualityStats"] and spark["properties"]["cost"].endswith(" Mana")
        assert linked["tooltip"]["support"] and linked["tooltip"]["gemFamily"]
        granted = next(group["gems"][0] for group in groups if group.get("source"))
        assert granted["sourceSlot"] == "Weapon 1" and not granted["isGem"]
        assert granted["tooltip"]["name"] == "Freezing Shards"
        assert granted["tooltip"]["statSets"]

        aura = engine.gem_tooltip("Arctic Armour")
        assert aura["properties"]["reservation"].endswith(" Spirit")
        totem = engine.gem_tooltip("Shockwave Totem")
        assert totem["properties"]["weaponRequirements"]
        assert totem["secondary"]["name"] == "Shockwave Slam"
        assert [stat_set["label"] for stat_set in totem["secondary"]["statSets"]] == [
            "Slam",
            "Jagged Ground Eruption",
        ]
        assert engine.gem_tooltip("Summon Spectre")["name"] == "Summon Spectre"
        assert engine.gem_tooltip("Pinnacle of Power")["level"] == 20
        assert engine.save_xml() == baseline
