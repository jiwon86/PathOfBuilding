"""items.*: equipping items and reading PoB's unique database."""

from __future__ import annotations

import glob
from pathlib import Path
from typing import Any

import pytest

from pob_ai.engine import Engine, EngineCommandError

from .. import real_characters
from ..helpers import LARGE_CLUSTER, LIFE_RING, sockets


def test_slots_cover_equipment_flasks_and_jewel_sockets(engine: Engine) -> None:
    slots = {slot["name"]: slot for slot in engine.item_slots()}
    for name in (
        "Weapon 1",
        "Weapon 2",
        "Helmet",
        "Body Armour",
        "Gloves",
        "Boots",
        "Amulet",
        "Ring 1",
        "Ring 2",
        "Belt",
    ):
        assert (
            slots[name]["kind"] == "equipment"
            and slots[name]["active"]
            and "item" not in slots[name]
        )
    assert slots["Flask 1"]["kind"] == "flask"
    sockets = [slot for slot in slots.values() if slot["kind"] == "jewel"]
    assert len(sockets) > 20
    assert all(
        slot["name"] == f"Jewel {slot['nodeId']}" and not slot["active"]
        for slot in sockets
    )


def test_equipping_a_unique_by_title_changes_the_character(engine: Engine) -> None:
    life = engine.evaluate(["Life"])["stats"]["Life"]
    slot = engine.equip("Body Armour", unique="Kaom's Heart")
    assert slot["item"]["title"] == "Kaom's Heart"
    assert slot["item"]["rarity"] == "UNIQUE"
    assert slot["item"]["type"] == "Body Armour"
    assert engine.evaluate(["Life"])["stats"]["Life"] >= life + 500

    held = engine.get_item("Body Armour")
    assert held["item"]["title"] == "Kaom's Heart"
    assert (
        "Kaom's Heart" in held["item"]["raw"] and "maximum Life" in held["item"]["raw"]
    )


def test_equipping_raw_item_text(engine: Engine) -> None:
    life = engine.evaluate(["Life"])["stats"]["Life"]
    slot = engine.equip("Ring 1", raw=LIFE_RING)
    assert (slot["item"]["rarity"], slot["item"]["baseName"], slot["item"]["type"]) == (
        "RARE",
        "Coral Ring",
        "Ring",
    )
    assert slot["item"]["unsupportedLines"] == []
    assert engine.evaluate(["Life"])["stats"]["Life"] == life + 50

    assert "item" not in engine.unequip("Ring 1")
    assert engine.evaluate(["Life"])["stats"]["Life"] == life


def test_flasks_only_count_while_in_use(engine: Engine) -> None:
    armour = engine.evaluate(["Armour"])["stats"]["Armour"]
    slot = engine.equip("Flask 1", raw="Rarity: NORMAL\nGranite Flask")
    assert slot["kind"] == "flask" and slot["flaskActive"] is False
    assert engine.evaluate(["Armour"])["stats"]["Armour"] == armour

    assert slot["flaskApplied"] is False
    ticked = engine.set_flask_active("Flask 1", True)
    assert ticked["flaskActive"] is True and ticked["flaskApplied"] is True
    assert engine.evaluate(["Armour"])["stats"]["Armour"] > armour
    assert engine.set_flask_active("Flask 1", False)["flaskApplied"] is False
    assert engine.evaluate(["Armour"])["stats"]["Armour"] == armour

    for slot_name in ("Helmet", "Flask 2"):
        with pytest.raises(EngineCommandError) as raised:
            engine.set_flask_active(slot_name, True)
        assert raised.value.code == "invalid_argument"


def test_flasks_mageblood_applies_count_with_their_box_unticked(engine: Engine) -> None:
    # A real character on Mageblood: its magic utility flasks apply whatever their boxes say;
    # its unique flask only while ticked.
    engine.import_code(real_characters.code(real_characters.SPECTRES))
    for slot in engine.item_slots():
        if slot["kind"] == "flask" and "item" in slot:
            engine.set_flask_active(slot["name"], False)
    flasks = [slot for slot in engine.item_slots() if slot["kind"] == "flask"]
    assert not any(slot["flaskActive"] for slot in flasks)
    assert {slot["item"]["rarity"]: slot["flaskApplied"] for slot in flasks} == {
        "UNIQUE": False,
        "MAGIC": True,
    }
    assert sum(slot["flaskApplied"] for slot in flasks) == 4


def test_lines_pob_cannot_model_are_reported(engine: Engine) -> None:
    slot = engine.equip("Ring 1", raw=LIFE_RING + "\nGrants the power of friendship")
    assert slot["item"]["unsupportedLines"] == ["Grants the power of friendship"]
    diagnostics = engine.diagnostics()
    assert diagnostics["unsupported"]["items"] == [
        {
            "slot": "Ring 1",
            "item": slot["item"]["name"],
            "lines": ["Grants the power of friendship"],
        }
    ]


def test_invalid_items_and_slots_are_rejected_without_changes(engine: Engine) -> None:
    engine.equip("Ring 1", raw=LIFE_RING)
    cases: list[tuple[dict[str, Any], str]] = [
        (
            {"slot": "Ring 1", "raw": "Rarity: RARE\nNope\nNot A Real Base"},
            "invalid_item",
        ),
        ({"slot": "Helmet", "raw": LIFE_RING}, "invalid_slot"),
        ({"slot": "Left Pocket", "raw": LIFE_RING}, "invalid_argument"),
        ({"slot": "Ring 1", "unique": "Ring of Imaginary Power"}, "invalid_argument"),
        ({"slot": "Ring 1"}, "invalid_argument"),
        (
            {"slot": "Ring 1", "raw": LIFE_RING, "unique": "Kaom's Heart"},
            "invalid_argument",
        ),
    ]
    for arguments, code in cases:
        with pytest.raises(EngineCommandError) as raised:
            engine.equip(**arguments)
        assert raised.value.code == code, arguments
    assert engine.get_item("Ring 1")["item"]["baseName"] == "Coral Ring"
    assert "item" not in engine.get_item("Helmet")


@pytest.mark.parametrize(
    "raw",
    [
        "Item Class: Gloves",
        "Rarity: RARE\nIron Grasp\nStocky Mitts\n{ Prefix Modifier",
        "Rarity: RARE\nIron Grasp\nStocky Mitts\nSpirit: 25",
        "Rarity: RARE\nIron Grasp\nStocky Mitts\nCharm Slots: 2",
    ],
)
def test_poe2_invalid_item_headers_preserve_equipment(
    poe2_engine: Engine, raw: str
) -> None:
    engine = poe2_engine
    engine.equip("Gloves", raw="Rarity: NORMAL\nStocky Mitts")
    before = engine.save_xml()
    with pytest.raises(EngineCommandError) as rejected:
        engine.equip("Gloves", raw=raw)
    assert rejected.value.code == "invalid_item"
    assert engine.save_xml() == before


def test_poe2_custom_item_name_is_literal_and_unknown_stats_stay_visible(
    poe2_engine: Engine,
) -> None:
    raw = "Item Class:  Gloves\nRarity: RARE\nDoom 10% Hand\nStocky Mitts\nDoom: 10%\nDoom: 5%"
    item = poe2_engine.preview_item(raw, "Gloves")["item"]
    assert item["title"] == "Doom 10% Hand"
    assert item["unsupportedLines"] == ["Doom: 5%"]


def test_poe2_native_item_properties_and_advanced_copy(poe2_engine: Engine) -> None:
    for slot, base, properties in (
        ("Weapon 1", "Rattling Sceptre", "Spirit: 100"),
        ("Belt", "Rawhide Belt", "Charm Slots: 1\nImplicits: 1\nHas 1 Charm Slot"),
    ):
        poe2_engine.equip(slot, raw=f"Rarity: NORMAL\n{base}\n{properties}")
        assert properties.splitlines()[0] in poe2_engine.get_item(slot)["item"]["raw"]
    raw = "Rarity: RARE\nIron Grasp\nStocky Mitts\n{ Prefix Modifier }\n+12 to maximum Life"
    item = poe2_engine.preview_item(raw, "Gloves")["item"]
    assert "+12 to maximum Life" in item["explicits"]


def test_replacing_items_does_not_pile_them_up(engine: Engine) -> None:
    for title in ("Kaom's Heart", "Tabula Rasa", "Kaom's Heart", "Tabula Rasa"):
        engine.equip("Body Armour", unique=title)
    assert engine.save_xml().count("<Item ") == 1
    engine.unequip("Body Armour")
    assert engine.save_xml().count("<Item ") == 0


def test_unique_variants_are_selectable(engine: Engine) -> None:
    variants = engine.unique("Lethal Pride")["variants"]
    assert len(variants) > 1
    assert engine.unique("Lethal Pride")["variant"] in variants
    with pytest.raises(EngineCommandError) as raised:
        engine.equip("Body Armour", unique="Kaom's Heart", variant="No Such Variant")
    assert raised.value.code == "invalid_argument"


def test_unique_database_can_be_filtered(engine: Engine) -> None:
    everything = engine.uniques()
    assert len(everything) == engine.info["counts"]["uniques"]
    amulets = engine.uniques(item_type="Amulet")
    assert 20 < len(amulets) < len(everything)
    assert all(unique["type"] == "Amulet" for unique in amulets)
    for_slot = engine.uniques(slot="Amulet")
    assert [unique["title"] for unique in for_slot] == [
        unique["title"] for unique in amulets
    ]

    flagged = next(unique for unique in everything if unique["unsupportedLines"] > 0)
    detail = engine.unique(flagged["title"])
    assert len(detail["unsupportedLines"]) == flagged["unsupportedLines"]
    assert all(line in detail["raw"] for line in detail["unsupportedLines"])


def test_flask_buff_lines_pob_cannot_model_are_reported(engine: Engine) -> None:
    # 플라스크(PoE2에서는 참) 버프 줄은 아이템 문구가 아니라 베이스 데이터에서 온다. Corundum Flask의
    # 두 번째 버프 줄은 PoB가 읽지 못해 계산에서 빠지므로, 다른 줄처럼 계산되지 않는 줄로 보고한다.
    line = "Cannot be Stunned if you've been Stunned during Effect"
    slot = engine.equip("Flask 1", raw="Rarity: NORMAL\nCorundum Flask")
    assert slot["item"]["unsupportedLines"] == [line]
    assert engine.diagnostics()["unsupported"]["items"] == [
        {"slot": "Flask 1", "item": slot["item"]["name"], "lines": [line]}
    ]
    # 버프 줄을 모두 읽을 수 있는 베이스는 아무것도 보고하지 않는다.
    ruby = engine.equip("Flask 1", raw="Rarity: NORMAL\nRuby Flask")
    assert ruby["item"]["unsupportedLines"] == []
    assert engine.diagnostics()["unsupported"]["items"] == []


def test_timeless_jewel_needs_real_zlib_and_leaves_no_cache_behind(
    engine: Engine, repo_root: Path
) -> None:
    # The conquered-passive tables are zlib-compressed; stock headless PoB cannot read them at all.
    engine.set_class("Marauder")
    socket = min(
        (node for node in engine.nodes(types=["Socket"]) if "pathDist" in node),
        key=lambda node: (node["pathDist"], node["id"]),
    )
    engine.allocate(socket["id"])
    before = {node["id"]: node["stats"] for node in engine.nodes()}

    slot = engine.equip(f"Jewel {socket['id']}", unique="Lethal Pride")
    assert slot["kind"] == "jewel" and slot["active"]
    after = {node["id"]: node["stats"] for node in engine.nodes()}
    conquered = [node_id for node_id in after if after[node_id] != before[node_id]]
    assert len(conquered) > 10

    cache_files = glob.glob(
        str(repo_root / "src" / "Data" / "TimelessJewelData" / "*.bin")
    )
    assert cache_files == []


def test_jewel_sockets_say_which_cluster_jewels_they_take(engine: Engine) -> None:
    engine.set_class("Witch")
    large, plain = sockets(engine, "Large"), sockets(engine, "none")
    assert large and plain
    slots = {
        slot["nodeId"]: slot for slot in engine.item_slots() if slot["kind"] == "jewel"
    }
    assert all(node["id"] in slots for node in large + plain)
    # Sockets inside a cluster jewel are not on the tree until one is socketed, but their slots exist.
    assert sockets(engine, "Medium") == []
    engine.equip(f"Jewel {large[0]['id']}", raw=LARGE_CLUSTER)
    engine.allocate(large[0]["id"])
    nested = sockets(engine, "Medium")
    assert len(nested) == 2 and all(node["id"] in slots for node in nested)


def test_uniques_can_be_listed_with_their_modifier_text(engine: Engine) -> None:
    plain = {unique["title"]: unique for unique in engine.uniques(slot="Belt")}
    assert "explicits" not in plain["Headhunter"]

    listed = {
        unique["title"]: unique for unique in engine.uniques(slot="Belt", text=True)
    }
    assert set(listed) == set(plain)
    belt = listed["Headhunter"]
    assert belt["implicits"] == ["+(25-40) to maximum Life"]
    assert "+(40-55) to Strength" in belt["explicits"]
    # The lines PoB cannot model are among the explicits, word for word.
    assert len(belt["unsupported"]) == belt["unsupportedLines"] == 2
    assert set(belt["unsupported"]) <= set(belt["explicits"])


def test_item_in_a_slot_comes_with_the_lines_of_its_variant(engine: Engine) -> None:
    engine.equip("Belt", unique="Headhunter")
    item = engine.get_item("Belt")["item"]
    assert item["implicits"] == ["+(25-40) to maximum Life"]
    assert "+(40-55) to Dexterity" in item["explicits"]
    assert all(line in item["raw"] for line in item["implicits"] + item["explicits"])

    # A crafted rare shows the values its affixes rolled.
    engine.equip("Ring 1", raw=LIFE_RING)
    ring = engine.get_item("Ring 1")["item"]
    assert (ring["implicits"], ring["explicits"]) == ([], ["+50 to maximum Life"])
