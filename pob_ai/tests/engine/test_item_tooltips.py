"""Equipped item tooltip fields come from each game's native item calculation."""

from typing import Any

import pytest

from pob_ai.engine import Engine, default_poe2_repo_root


def _equipped(engine: Engine) -> dict[str, dict[str, Any]]:
    return {
        slot["name"]: slot["item"] for slot in engine.item_slots() if "item" in slot
    }


def test_poe1_equipped_tooltips_include_modifiers_and_visible_socket_groups(
    engine: Engine,
) -> None:
    engine.equip(
        "Body Armour",
        raw=(
            "Rarity: RARE\nTest Plate\nAstral Plate\n"
            "Quality: 20\nSockets: R-G B-W\nItem Level: 84\n"
            "Implicits: 1\n+12% to all Elemental Resistances\n+100 to Armour\n"
            "Corrupted\nShaper Item\nElder Item"
        ),
    )
    engine.equip(
        "Ring 1",
        raw=(
            "Rarity: RARE\nTest Circle\nCoral Ring\nImplicits: 1\n"
            "+25 to maximum Life\n+50 to maximum Life\nSynthesised Item\nMirrored"
        ),
    )
    engine.equip(
        "Weapon 1",
        raw="Rarity: RARE\nTest Sword\nRusted Sword\nImplicits: 0\nAdds 2 to 5 Fire Damage",
    )
    engine.equip("Flask 1", raw="Rarity: NORMAL\nDivine Life Flask")

    items = _equipped(engine)
    armour = items["Body Armour"]
    assert armour["quality"] == 20
    assert armour["itemLevel"] == 84
    assert armour["corrupted"] is True
    assert armour["influences"] == ["Shaper", "Elder"]
    assert armour["sockets"] == [
        {"color": "R", "group": 0},
        {"color": "G", "group": 0},
        {"color": "B", "group": 1},
        {"color": "W", "group": 1},
    ]
    assert armour["gemSockets"] == 4 and armour["largestLink"] == 2
    assert armour["implicits"] == ["+12% to all Elemental Resistances"]
    assert armour["explicits"] == ["+100 to Armour"]
    assert armour["properties"]["armour"] > 100
    assert "evasion" not in armour["properties"]
    detail = engine.get_item("Body Armour")["item"]
    assert "Test Plate" in detail.pop("raw")
    assert detail == armour

    assert items["Ring 1"]["mirrored"] and items["Ring 1"]["synthesised"]
    assert "properties" not in items["Ring 1"]
    weapon = items["Weapon 1"]["properties"]
    assert (weapon["fireMin"], weapon["fireMax"]) == (2, 5)
    assert 0 < weapon["physicalMin"] < weapon["physicalMax"]
    assert weapon["critChance"] > 0 and weapon["attackRate"] > 0
    assert weapon["weaponRange"] == pytest.approx(1.1)
    flask = items["Flask 1"]["properties"]
    assert flask["lifeTotal"] > 0 and flask["duration"] > 0
    assert 0 < flask["chargesUsed"] <= flask["chargesMax"]
    assert "manaTotal" not in flask


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_poe2_equipped_tooltips_include_reload_runes_and_charm_properties() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.equip(
            "Weapon 1",
            raw=(
                "Rarity: RARE\nTest Crossbow\nMakeshift Crossbow\n"
                "Quality: 20\nItem Level: 84\nImplicits: 0\n"
                "Adds 2 to 5 Fire Damage\nTwice Corrupted"
            ),
        )
        base = engine.item_bases("Body Armour")[0]["name"]
        rune = engine.runes(base=base)["runes"][0]["name"]
        engine.equip("Body Armour", craft={"base": base, "itemLevel": 80}, runes=[rune])
        engine.equip("Flask 1", raw="Rarity: NORMAL\nColossal Life Flask")
        engine.equip("Charm 1", craft={"base": "Amethyst Charm", "itemLevel": 80})

        items = _equipped(engine)
        weapon = items["Weapon 1"]
        assert weapon["corrupted"] is True and weapon["quality"] == 20
        assert weapon["itemLevel"] == 84
        assert weapon["implicits"] == []
        assert weapon["explicits"] == ["Adds 2 to 5 Fire Damage"]
        assert weapon["properties"]["reloadTime"] == pytest.approx(0.8)
        assert weapon["properties"]["fireMin"] == 2
        assert weapon["properties"]["fireMax"] == 5
        assert "weaponRange" not in weapon["properties"]
        detail = engine.get_item("Weapon 1")["item"]
        assert "Test Crossbow" in detail.pop("raw")
        assert detail == weapon

        armour = items["Body Armour"]
        assert armour["runes"] == [rune] and armour["runeSockets"] >= 1
        assert "sockets" not in armour
        assert any(
            armour["properties"].get(stat, 0) > 0
            for stat in ("armour", "evasion", "energyShield", "ward")
        )
        flask = items["Flask 1"]["properties"]
        assert flask["lifeTotal"] > 0 and flask["duration"] > 0
        assert 0 < flask["chargesUsed"] <= flask["chargesMax"]
        charm = items["Charm 1"]
        assert charm["implicits"]
        assert charm["properties"]["duration"] > 0
        assert (
            0 < charm["properties"]["chargesUsed"] <= charm["properties"]["chargesMax"]
        )
        assert "lifeTotal" not in charm["properties"]
