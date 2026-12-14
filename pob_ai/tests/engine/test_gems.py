"""skills.gems and gem what-ifs: PoB's gem database and predicting a change of links."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root

from ..conftest import ARC_LINKS

# Damage, cost and requirements: what a different support can move.
WATCHED = ["CombinedDPS", "ManaCost", "ReqStr", "ReqDex", "ReqInt", "Life", "Mana"]


def test_new_stage_gems_use_native_sustainable_part_and_import_keeps_selection(
    engine: Engine,
) -> None:
    engine.set_class("Ranger")
    engine.set_level(90)
    engine.equip("Weapon 1", craft={"base": "Short Bow"})
    engine.set_skills([{"gems": [{"name": "Explosive Arrow", "level": 20}]}])
    stats = ["MaxExplosiveArrowFuseCalculated", "CombinedDPS"]
    sustainable = engine.evaluate(stats)["stats"]
    assert sustainable["MaxExplosiveArrowFuseCalculated"] > 0
    part = engine.get_skills()["groups"][0]["gems"][0]["skillPart"]
    gem = next(g for g in engine.gems(support=False) if g["name"] == "Explosive Arrow")
    assert "Maximum Sustainable" in gem["parts"][part - 1]

    engine.change_gem(1, 1, gem["name"], level=20, skill_part=1)
    manual = engine.evaluate(stats)["stats"]
    assert manual["CombinedDPS"] > sustainable["CombinedDPS"]
    engine.import_code(engine.export_code())
    assert engine.get_skills()["groups"][0]["gems"][0]["skillPart"] == 1
    assert engine.evaluate(stats)["stats"] == pytest.approx(manual)

    preview = engine.what_if(
        [{"gem": {"group": 1, "index": 1, "name": gem["name"], "level": 20}}],
        stats=stats,
    )
    assert preview["results"][0]["stats"] == pytest.approx(sustainable)
    with pytest.raises(EngineCommandError, match="skillPart"):
        engine.change_gem(1, 1, gem["name"], skill_part=99)


def linked(engine: Engine) -> list[str]:
    return [gem["name"] for gem in engine.get_skills()["groups"][0]["gems"]]


def test_gem_database_tells_supports_from_skills(engine: Engine) -> None:
    gems = engine.gems()
    assert len(gems) == engine.info["counts"]["gems"] or len(gems) > 500
    supports, skills = engine.gems(support=True), engine.gems(support=False, types=True)
    assert len(supports) + len(skills) == len(gems)
    assert len(supports) > 150 and all(gem["support"] for gem in supports)
    assert all("minEngraveLevel" not in gem for gem in skills)

    by_name = {gem["name"]: gem for gem in gems}
    penetration = by_name["Lightning Penetration"]
    assert penetration["support"] and "lightning" in penetration["tags"]
    assert penetration["maxLevel"] == 20 and penetration["levelReq"] > 1
    assert not by_name["Arc"]["support"]
    assert any(gem["exceptional"] for gem in supports)
    assert {
        name: by_name[name]["color"]
        for name in ("Melee Physical Damage", "Mirror Arrow", "Arc", "Portal")
    } == {
        "Melee Physical Damage": "str",
        "Mirror Arrow": "dex",
        "Arc": "int",
        "Portal": "white",
    }
    # Every listed name is one set_skills takes.
    engine.set_skills([{"gems": [{"name": "Arc"}, {"name": penetration["name"]}]}])
    assert linked(engine) == ["Arc", "Lightning Penetration"]
    assert [gem["color"] for gem in engine.get_skills()["groups"][0]["gems"]] == [
        "int",
        "int",
    ]


def test_poe2_engraving_requirements_match_automatic_gem_levels(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_class("Sorceress")
    engine.set_level(13)
    catalogue = engine.gems(types=True)
    arc = next(g for g in catalogue if g["name"] == "Arc" and g["tier"] > 0)
    spark = next(g for g in catalogue if g["name"] == "Spark" and g["tier"] > 0)
    assert (arc["levelReq"], arc["tier"], arc["minEngraveLevel"]) == (0, 5, 14)
    assert spark["minEngraveLevel"] == 0
    assert all(
        "minEngraveLevel" not in gem
        for gem in catalogue
        if gem["support"] or gem.get("fromItem") or gem.get("fromTree")
    )
    # Not every unflagged skill in the native catalogue can be engraved.
    anchor = next(g for g in catalogue if g["name"] == "Anchor Drop")
    assert anchor["tier"] == 0 and "minEngraveLevel" not in anchor
    with pytest.raises(EngineCommandError, match="not an engravable skill gem"):
        engine.set_skills([{"gems": [{"name": anchor["name"]}]}])
    with pytest.raises(EngineCommandError, match="requires a higher character level"):
        engine.patch_gem(1, 1, "Arc", support=False)
    explicit = engine.set_skills([{"gems": [{"name": "Arc", "level": 1}]}])
    assert explicit["groups"][0]["gems"][0]["level"] == 1
    engine.set_level(arc["minEngraveLevel"])
    automatic = engine.set_skills([{"gems": [{"name": "Arc"}]}])
    assert automatic["groups"][0]["gems"][0]["level"] == arc["tier"]


#: The 3.30 supports a skill gem can only be imbued with (PoB marks them imbuedOnly).
IMBUED_ONLY = {
    "Constriction",
    "Destitution",
    "Diminishment",
    "Disempower",
    "Encumbrance",
    "Impotence",
    "Lethargy",
    "Mediocrity",
    "Nullification",
    "Penance",
    "Poverty",
    "Taxation",
}


def test_supports_the_game_only_has_as_imbued_ones_are_never_offered_for_a_socket(
    witch: Engine,
) -> None:
    # PoB's gem dropdown leaves them out. Linked anyway, Constriction switches the other supports
    # off: a totem's Arc reads as self-cast, a character no one can make.
    supports = {gem["name"] for gem in witch.gems(support=True)}
    assert "Lightning Penetration" in supports
    assert not supports & IMBUED_ONLY
    compatible = {gem["name"] for gem in witch.compatible_supports(1)["supports"]}
    assert "Lightning Penetration" in compatible
    assert not compatible & IMBUED_ONLY

    before = witch.save_xml()
    with pytest.raises(EngineCommandError) as raised:
        witch.set_skills(
            [{"slot": "Body Armour", "gems": [ARC_LINKS[0], {"name": "Constriction"}]}]
        )
    assert raised.value.code == "invalid_argument"
    assert "imbued support" in raised.value.message
    with pytest.raises(EngineCommandError) as raised:
        witch.what_if([{"gem": {"group": 1, "index": 2, "name": "Constriction"}}])
    assert raised.value.code == "invalid_argument"
    assert witch.save_xml() == before
    assert linked(witch) == [gem["name"] for gem in ARC_LINKS]


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_poe2_gem_colors_include_granted_skills() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(90)
        colors = {
            "Hammer of the Gods": "str",
            "Lightning Arrow": "dex",
            "Spark": "int",
            "Considered Casting": "int",
        }
        assert {
            gem["name"]: gem["color"] for gem in engine.gems() if gem["name"] in colors
        } == colors

        engine.set_skills(
            [{"gems": [{"name": "Spark"}, {"name": "Considered Casting"}]}]
        )
        engine.equip("Weapon 1", unique="Taryn's Shiver")
        groups = engine.get_skills()["groups"]
        linked_gems = next(group["gems"] for group in groups if not group.get("source"))
        assert {gem["name"]: gem["color"] for gem in linked_gems} == {
            "Spark": "int",
            "Considered Casting": "int",
        }
        granted = next(group["gems"][0] for group in groups if group.get("source"))
        assert (granted["name"], granted["sourceSlot"], granted["color"]) == (
            "Freezing Shards",
            "Weapon 1",
            "int",
        )


def test_gem_what_if_matches_really_changing_the_links(witch: Engine) -> None:
    changes: list[tuple[dict[str, Any], list[dict[str, Any]]]] = [
        # one more support
        (
            {"group": 1, "index": 5, "name": "Lightning Penetration"},
            [*ARC_LINKS, {"name": "Lightning Penetration"}],
        ),
        # another support in place of Spell Echo
        (
            {"group": 1, "index": 2, "name": "Faster Casting"},
            [ARC_LINKS[0], {"name": "Faster Casting"}, *ARC_LINKS[2:]],
        ),
        # Spell Echo taken out
        ({"group": 1, "index": 2, "name": None}, [ARC_LINKS[0], *ARC_LINKS[2:]]),
        # a support of another attribute that does nothing for the skill but has to be worn
        (
            {"group": 1, "index": 5, "name": "Melee Physical Damage"},
            [*ARC_LINKS, {"name": "Melee Physical Damage"}],
        ),
        # level and quality
        (
            {"group": 1, "index": 1, "name": "Arc", "level": 21, "quality": 20},
            [{"name": "Arc", "level": 21, "quality": 20}, *ARC_LINKS[1:]],
        ),
    ]
    before = witch.evaluate(WATCHED)["stats"]
    answer = witch.what_if([{"gem": change} for change, _ in changes], stats=WATCHED)
    assert answer["base"]["stats"] == before
    # Asking changed nothing.
    assert linked(witch) == [gem["name"] for gem in ARC_LINKS]
    assert witch.evaluate(WATCHED)["stats"] == before

    for (change, links), outcome in zip(changes, answer["results"]):
        witch.set_skills([{"slot": "Body Armour", "gems": links}])
        assert witch.evaluate(WATCHED)["stats"] == outcome["stats"], change
        assert outcome["stats"] != before, change


def test_gem_what_if_combines_with_nodes_and_items(witch: Engine) -> None:
    case = {
        "gem": {"group": 1, "index": 5, "name": "Lightning Penetration"},
        "item": {"slot": "Body Armour", "unique": "Tabula Rasa"},
    }
    predicted = witch.what_if([case], stats=WATCHED)["results"][0]["stats"]
    witch.equip("Body Armour", unique="Tabula Rasa")
    witch.set_skills(
        [
            {
                "slot": "Body Armour",
                "gems": [*ARC_LINKS, {"name": "Lightning Penetration"}],
            }
        ]
    )
    assert witch.evaluate(WATCHED)["stats"] == predicted


def test_invalid_gem_changes_are_refused_and_leave_the_links_alone(
    witch: Engine,
) -> None:
    invalid: list[tuple[dict[str, Any], str]] = [
        ({"group": 9, "index": 1, "name": "Arc"}, "invalid_argument"),
        ({"group": 1, "index": 7, "name": "Arc"}, "invalid_argument"),
        ({"group": 1, "index": 0, "name": "Arc"}, "invalid_argument"),
        ({"group": 1, "index": 5, "name": None}, "invalid_argument"),
        ({"group": 1, "index": 5, "name": "No Such Gem"}, "unknown_gem"),
        ({"group": 1, "index": 5, "name": "Arc", "level": 0}, "invalid_argument"),
        ({"index": 1, "name": "Arc"}, "invalid_argument"),
    ]
    before = witch.evaluate(WATCHED)["stats"]
    for change, code in invalid:
        with pytest.raises(EngineCommandError) as raised:
            # A valid case first: the failing one must not leave that half applied either.
            witch.what_if(
                [
                    {"gem": {"group": 1, "index": 5, "name": "Faster Casting"}},
                    {"gem": change},
                ]
            )
        assert raised.value.code == code, change
    assert linked(witch) == [gem["name"] for gem in ARC_LINKS]
    assert witch.evaluate(WATCHED)["stats"] == before


def test_skills_granted_by_passives_cannot_be_relinked(engine: Engine) -> None:
    engine.set_class("Witch", "Elementalist")
    bastion = next(
        node
        for node in engine.nodes(allocated=False)
        if any("Primal Aegis" in line for line in node["stats"])
    )
    engine.allocate(bastion["id"])
    granted = engine.get_skills()["groups"][0]
    assert granted["source"]
    assert (granted["gems"][0]["name"], granted["gems"][0]["color"]) == (
        "Primal Aegis",
        "white",
    )
    with pytest.raises(EngineCommandError) as raised:
        engine.what_if([{"gem": {"group": 1, "index": 2, "name": "Faster Casting"}}])
    assert raised.value.code == "invalid_argument"
    assert "granted by" in raised.value.message


def test_gems_carry_the_games_description(engine: Engine) -> None:
    by_name = {gem["name"]: gem for gem in engine.gems()}
    assert "chains to other enemies" in by_name["Arc"]["description"]
    assert by_name["Lightning Penetration"]["description"].startswith("Supports")
