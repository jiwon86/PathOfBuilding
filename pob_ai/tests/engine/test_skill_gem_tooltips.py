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


def test_poe1_db_exports_granted_skills_without_offering_them_as_gems(
    engine: Engine,
) -> None:
    exported = engine.call("db.export_gems")
    assert not exported["errors"]
    rows = exported["gems"]
    grants = {
        row["effectId"]: row
        for row in rows
        if row.get("fromItem") or row.get("fromTree")
    }
    aegis = grants["PrimalAegis"]
    assert aegis["fromTree"] and aegis["name"] == "Primal Aegis"
    assert aegis["tooltip"]["statSets"] and aegis["tooltip"]["description"]
    fury = grants["RepeatingShockwave"]
    assert fury["fromItem"] and fury["name"] == "Abberath's Fury"
    assert fury["availableLevels"] == [7, 20]
    assert fury["levelTooltips"]["7"]["statSets"] != fury["tooltip"]["statSets"]
    assert all(
        not row["support"] and not row["tooltip"]["isGem"] for row in grants.values()
    )
    (cry,) = [row for row in rows if row["name"] == "Intimidating Cry"]
    assert cry["tooltip"]["isGem"]
    assert {row["name"] for row in grants.values()}.isdisjoint(
        gem["name"] for gem in engine.gems(support=False)
    )


def test_a_skill_pob_makes_up_lists_the_stats_it_has_no_text_for(
    engine: Engine,
) -> None:
    """An explode source makes PoB add an explosion skill whose stats have no description file."""
    engine.set_class("Witch")
    engine.set_skills([{"gems": [{"name": "Arc"}]}])
    engine.equip(
        "Body Armour",
        raw="Rarity: Rare\nDoom Shell\nSimple Robe\nImplicits: 0\n"
        "Enemies you Kill have a 25% chance to Explode, "
        "dealing a quarter of their maximum Life as Chaos Damage",
    )
    groups = engine.get_skills(include_tooltips=True, include_support_state=True)[
        "groups"
    ]
    explosion = next(group for group in groups if group.get("source") == "Explode")
    (gem,) = explosion["gems"]
    assert gem["name"] == "On Kill Monster Explosion" and not gem["isGem"]
    (stat_set,) = gem["tooltip"]["statSets"]
    stats = [line["text"] for line in stat_set["stats"]]
    assert "damage_cannot_be_reflected" in stats and stats == sorted(stats)
    assert all(line["undescribed"] for line in stat_set["stats"])
    arc = next(group for group in groups if group.get("source") is None)
    described = arc["gems"][0]["tooltip"]["statSets"][0]["stats"]
    assert described and not any("undescribed" in line for line in described)


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_poe2_tooltip_preserves_stat_sets_and_granted_skills(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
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
    active, linked = next(group["gems"] for group in groups if not group.get("source"))
    assert active["isGem"] and linked["isGem"]
    spark = active["tooltip"]
    assert spark["name"] == "Spark" and spark["tier"] == 1
    assert spark["effectiveLevel"] >= 18 and spark["effectiveQuality"] == 20
    assert [row["label"] for row in spark["statSets"]] == ["Base", "Cold-Infused"]
    assert any(
        line["unsupported"] for row in spark["statSets"] for line in row["stats"]
    )
    assert spark["qualityStats"] and spark["properties"]["cost"].endswith(" Mana")
    # 빌드 모드(젬링 리저네어 미할당)에서는 일반 소켓 젬에 젬링 추가 퀄리티가 적용되지 않는다.
    assert not spark.get("altQualityStats")
    # 미리보기(M.preview)에서는 PoE 2 젬링 리저네어 추가 퀄리티 효과가 기본 포함된다.
    spark_preview = engine.gem_tooltip("Spark")
    assert spark_preview.get("altQualityStats")
    assert all(
        line.get("altQuality") is True for line in spark_preview["altQualityStats"]
    )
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
