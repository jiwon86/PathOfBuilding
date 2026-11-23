"""Parsed item lines and their contribution to real PoB calculations."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.engine import Engine, EngineCommandError


def test_kintsugi_condition_has_the_same_effect_as_omitting_its_line(
    engine: Engine,
) -> None:
    engine.set_level(85)
    # Spell EHP isolates damage taken from Kintsugi's separate attack evasion bonus.
    engine.set_config({"enemyDamageType": "Spell"})
    spec = {"unique": "Kintsugi"}
    line = next(
        line
        for line in engine.item_modifiers(spec)["lines"]
        if "less Damage taken" in line["line"]
    )
    assert line["kind"] == "explicit" and line["supported"]
    assert line["modifiers"] == [
        {
            "name": "DamageTaken",
            "type": "MORE",
            "value": -35,
            "flags": [],
            "keywordFlags": [],
            "tags": [{"type": "Condition", "var": "BeenHitRecently", "neg": True}],
        }
    ]
    item = {"slot": "Body Armour", **spec}
    stats = ["TotalEHP", "Evasion"]
    before, after, omitted = [
        result["stats"]
        for result in engine.what_if(
            [
                {"item": item},
                {"item": item, "config": {"conditionBeenHitRecently": True}},
                {"item": {**item, "without": [line["index"]]}},
            ],
            stats=stats,
        )["results"]
    ]
    assert before["TotalEHP"] > omitted["TotalEHP"]
    assert omitted["TotalEHP"] == pytest.approx(after["TotalEHP"])
    assert omitted["Evasion"] == before["Evasion"] < after["Evasion"]
    assert "item" not in engine.get_item("Body Armour")

    engine.equip("Body Armour", unique="Kintsugi", without=[line["index"]])
    assert engine.evaluate(stats)["stats"] == pytest.approx(omitted)


def test_selected_unique_variant_controls_explicit_indices(engine: Engine) -> None:
    spec = {"unique": "Kintsugi", "variant": "Pre 3.19.0"}
    original = engine.item_modifiers(spec)
    assert original["item"]["variant"] == "Pre 3.19.0"
    assert [line["index"] for line in original["lines"]] == list(range(1, 6))
    assert original["lines"][3]["line"].startswith("20% less Damage taken")
    omitted = engine.item_modifiers({**spec, "without": [4]})
    assert omitted["item"]["variant"] == original["item"]["variant"]
    assert [line["line"] for line in omitted["lines"]] == [
        line["line"] for line in original["lines"] if line["index"] != 4
    ]


def test_raw_explicit_removal_preserves_implicit_and_uses_original_indices(
    engine: Engine,
) -> None:
    raw = (
        "Rarity: RARE\nTest Loop\nCoral Ring\nImplicits: 1\n"
        "+25 to maximum Life\n+50 to maximum Life\n+30% to Fire Resistance\n"
        "Grants the power of friendship"
    )
    original = engine.item_modifiers({"raw": raw})
    assert [(line["kind"], line["index"]) for line in original["lines"]] == [
        ("implicit", 1),
        ("explicit", 1),
        ("explicit", 2),
        ("explicit", 3),
    ]
    assert original["lines"][-1] == {
        "kind": "explicit",
        "index": 3,
        "line": "Grants the power of friendship",
        "supported": False,
        "modifiers": [],
    }
    spec = {"raw": raw, "without": [1, 3]}
    stats = ["Life", "FireResist"]
    compared = engine.what_if([{"item": {"slot": "Ring 1", **spec}}], stats=stats)
    baseline, predicted = compared["base"]["stats"], compared["results"][0]["stats"]
    assert predicted["Life"] == baseline["Life"] + 25
    assert predicted["FireResist"] == baseline["FireResist"] + 30

    engine.equip("Ring 1", raw=raw, without=[1, 3])
    assert engine.evaluate(stats)["stats"] == predicted
    saved = engine.get_item("Ring 1")["item"]
    assert saved["unsupportedLines"] == []
    assert "+50 to maximum Life" not in saved["raw"]


def test_native_enum_names_and_primitive_value_fields(engine: Engine) -> None:
    staff = engine.item_modifiers({"unique": "The Annihilating Light"})
    triple = next(
        mod
        for line in staff["lines"]
        for mod in line["modifiers"]
        if mod["name"] == "TripleDamageChance"
    )
    assert triple["value"] == 100
    assert triple["tags"] == [
        {"type": "SkillType", "skillTypeList": ["Cold", "Fire", "Lightning"]}
    ]

    ring = engine.item_modifiers({"unique": "The Taming"})
    assert ["Ailment", "Hit"] in [
        mod["keywordFlags"] for line in ring["lines"] for mod in line["modifiers"]
    ]

    boots = engine.item_modifiers({"unique": "Bubonic Trail"})
    trigger = next(
        mod
        for line in boots["lines"]
        for mod in line["modifiers"]
        if mod["name"] == "ExtraSkill"
    )
    assert trigger["value"] == {"level": 20, "skillId": "DeathWalk", "triggered": True}


def test_nested_skill_modifier_preserves_keyword_flags_and_skill_types(
    engine: Engine,
) -> None:
    gloves = engine.item_modifiers({"unique": "Black Zenith"})
    (modifier,) = next(
        line["modifiers"]
        for line in gloves["lines"]
        if line["line"] == "Socketed Projectile Spells deal 150% more Damage with Hits"
    )
    assert modifier["name"] == "ExtraSkillMod" and modifier["type"] == "LIST"
    assert modifier["value"] == {
        "mod": {
            "name": "Damage",
            "type": "MORE",
            "value": 150,
            "flags": [],
            "keywordFlags": ["Hit"],
            "tags": [
                {"type": "SkillType", "skillType": "Projectile"},
                {"type": "SkillType", "skillType": "Spell"},
            ],
        }
    }


def test_socket_property_preserves_its_index_array_and_nested_modifier(
    engine: Engine,
) -> None:
    sword = engine.item_modifiers({"unique": "Doomsower"})
    property_mod = next(
        mod
        for line in sword["lines"]
        for mod in line["modifiers"]
        if mod["name"] == "SocketProperty"
    )
    assert property_mod["tags"] == [
        {
            "type": "SocketedIn",
            "slotName": "{SlotName}",
            "keyword": "strength",
            "sockets": [1, 2, 3, 4, 5, 6],
        }
    ]
    assert property_mod["value"] == {
        "value": {
            "name": "PhysicalDamageGainAsFire",
            "type": "BASE",
            "value": 5,
            "flags": ["Attack"],
            "keywordFlags": [],
            "tags": [],
        }
    }


def test_modifier_inspection_fails_on_an_unrepresentable_native_value(
    engine: Engine,
) -> None:
    with pytest.raises(EngineCommandError, match=r"JewelFunc value\.func") as raised:
        engine.item_modifiers({"unique": "Brute Force Solution"})
    assert raised.value.code == "unsupported_modifier"


@pytest.mark.parametrize("without", [[0], [5], [1.5], [None], {"1": 1}])
def test_invalid_omissions_leave_equipped_item_unchanged(
    engine: Engine, without: Any
) -> None:
    engine.equip("Body Armour", unique="Kaom's Heart")
    before = engine.get_item("Body Armour")
    spec = {"slot": "Body Armour", "unique": "Kintsugi", "without": without}
    for command in ("items.equip", "calc.what_if"):
        params = spec if command == "items.equip" else {"cases": [{"item": spec}]}
        with pytest.raises(EngineCommandError) as raised:
            engine.call(command, **params)
        assert raised.value.code == "invalid_argument"
        assert engine.get_item("Body Armour") == before


def test_inspecting_craft_uses_its_item_spec(engine: Engine) -> None:
    spec = {"craft": {"base": "Coral Ring"}}
    result = engine.item_modifiers(spec)
    assert result["item"]["baseName"] == "Coral Ring"
    assert [line["kind"] for line in result["lines"]] == ["implicit"]
    with pytest.raises(EngineCommandError) as raised:
        engine.item_modifiers({**spec, "without": [1]})
    assert raised.value.code == "invalid_argument"


def test_omission_cannot_replace_a_variant_group_selection(engine: Engine) -> None:
    spec = {"unique": "Doedre's Tongue"}
    freeze = next(
        line
        for line in engine.item_modifiers(spec)["lines"]
        if line["line"] == "All Damage can Freeze against Cursed Enemies"
    )
    with pytest.raises(
        EngineCommandError, match="changes the item's selected variant"
    ) as raised:
        engine.equip("Amulet", unique="Doedre's Tongue", without=[freeze["index"]])
    assert raised.value.code == "invalid_argument"
    assert "item" not in engine.get_item("Amulet")
