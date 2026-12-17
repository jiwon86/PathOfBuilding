"""Item bases by the name Path of Building's craft dialog lists them under, in both games.

PoB2 keys its bases by GGG's base type id and lets bases a user can pick share a display name
(#2652); PoB1 keys its bases by a name that tells them apart already."""

from __future__ import annotations

from typing import Any
from xml.etree import ElementTree

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root

HAS_POB2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()
needs_pob2 = pytest.mark.skipif(
    not HAS_POB2, reason="the PathOfBuilding-PoE2 checkout is missing"
)

SHARED = "Two-Stone Ring"
RESISTANCES = ["FireResist", "ColdResist", "LightningResist"]


@pytest.fixture
def poe2(poe2_engine: Engine) -> Engine:
    return poe2_engine


def bases_named(engine: Engine, slot: str, base_name: str) -> list[dict[str, Any]]:
    return [b for b in engine.item_bases(slot) if b["baseName"] == base_name]


@needs_pob2
def test_poe2_bases_are_listed_by_name_and_bases_sharing_one_are_told_apart(
    poe2: Engine,
) -> None:
    slots = ("Weapon 1", "Weapon 2", "Body Armour", "Ring 1", "Flask 1", "Charm 1")
    listed = {slot: poe2.item_bases(slot) for slot in slots}
    assert all(listed.values())
    assert not [
        b["name"] for bases in listed.values() for b in bases if "/" in b["name"]
    ]
    rings = bases_named(poe2, "Ring 1", SHARED)
    assert len({ring["name"] for ring in rings}) == len(rings) == 3
    # Each is listed with the implicit that sets it apart, as the craft dialog shows it.
    assert all(ring["name"] == f"{SHARED} ({ring['implicit'][0]})" for ring in rings)
    # A base that shares its name with no other keeps it.
    clubs = bases_named(poe2, "Weapon 1", "Wooden Club")
    assert [club["name"] for club in clubs] == ["Wooden Club"]


@needs_pob2
def test_poe2_each_base_sharing_a_name_is_made_predicted_and_saved_as_itself(
    poe2: Engine,
) -> None:
    for ring in bases_named(poe2, "Ring 1", SHARED):
        case = {"slot": "Ring 1", "craft": {"base": ring["name"]}}
        predicted = poe2.what_if([{"item": case}], stats=RESISTANCES)
        poe2.equip("Ring 1", craft={"base": ring["name"]})
        assert predicted["results"][0]["stats"] == poe2.evaluate(RESISTANCES)["stats"]
        item = poe2.get_item("Ring 1")["item"]
        assert item["baseName"] == SHARED
        assert item["craftBase"] == ring["name"]
        assert item["implicits"] == ring["implicit"]
    poe2.load_xml(poe2.save_xml())
    reloaded = poe2.get_item("Ring 1")["item"]
    assert (reloaded["craftBase"], reloaded["implicits"]) == (
        ring["name"],
        ring["implicit"],
    )


@needs_pob2
def test_poe2_a_shared_name_alone_is_refused_with_the_names_to_choose_from(
    poe2: Engine,
) -> None:
    with pytest.raises(EngineCommandError) as refused:
        poe2.equip("Ring 1", craft={"base": SHARED})
    assert refused.value.code == "invalid_item"
    for ring in bases_named(poe2, "Ring 1", SHARED):
        assert ring["name"] in refused.value.message
    assert "item" not in poe2.get_item("Ring 1")


@needs_pob2
@pytest.mark.parametrize("prefix", ["Exceptional", "Exceptional Superior"])
def test_poe2_exceptional_base_survives_native_xml_and_preview(
    poe2: Engine, prefix: str
) -> None:
    raw = (
        "Rarity: RARE\nIron Grasp\nStocky Mitts\nQuality: 24\n"
        "Sockets: S S\nImplicits: 0\n+32 to maximum Life"
    )
    poe2.equip("Gloves", raw=raw)
    expected = poe2.get_item("Gloves")["item"]
    assert expected["quality"] == 24 and expected["runeSockets"] == 2
    decorated = f"{prefix} Stocky Mitts"
    xml = poe2.save_xml().replace("Stocky Mitts", decorated)
    poe2.load_xml(xml)
    assert poe2.get_item("Gloves")["item"]["raw"] == expected["raw"]
    saved = poe2.save_xml()
    assert decorated not in saved
    poe2.load_xml(saved)
    assert poe2.get_item("Gloves")["item"]["raw"] == expected["raw"]
    copied = "Item Class: Gloves\n" + raw.replace("Stocky Mitts", decorated)
    preview = poe2.preview_item(copied, "Gloves")["item"]
    for field in ("baseName", "quality", "runeSockets", "explicits"):
        assert preview[field] == expected[field]


@needs_pob2
@pytest.mark.parametrize("label", ["Exceptional", "Exceptional Superior"])
def test_poe2_exceptional_requires_the_entire_native_base(
    poe2: Engine, label: str
) -> None:
    for prefix in ("Runeforged", "Runemastered"):
        base = f"{prefix} Stocky Mitts"
        raw = f"Rarity: RARE\nExceptional Grasp\n{label} {base}"
        preview = poe2.preview_item(raw, "Gloves")["item"]
        assert preview["baseName"] == base
        assert preview["title"] == "Exceptional Grasp"
        with pytest.raises(EngineCommandError) as refused:
            poe2.preview_item(raw.replace("Stocky Mitts", "Ruby Ring"), "Ring 1")
        assert refused.value.code == "invalid_item"


@needs_pob2
def test_poe2_exceptional_does_not_strip_repeated_superior(poe2: Engine) -> None:
    raw = "Rarity: RARE\nIron Grasp\nExceptional Superior Superior Stocky Mitts"
    with pytest.raises(EngineCommandError) as refused:
        poe2.preview_item(raw, "Gloves")
    assert refused.value.code == "invalid_item"


@needs_pob2
@pytest.mark.parametrize(
    ("raw", "base"),
    [
        ("Rarity: NORMAL\nRuneforged Ruby Ring", "Runeforged Stocky Mitts"),
        (
            "Rarity: NORMAL\nExceptional Runemastered Ruby Ring",
            "Runemastered Stocky Mitts",
        ),
        (
            "Rarity: MAGIC\nSanguine Runeforged Ruby Ring of the Kiln",
            "Runeforged Stocky Mitts",
        ),
    ],
)
def test_poe2_unknown_rune_base_must_not_become_its_ordinary_base(
    poe2: Engine, raw: str, base: str
) -> None:
    with pytest.raises(EngineCommandError) as refused:
        poe2.preview_item(raw)
    assert refused.value.code == "invalid_item"
    valid = raw.replace("Ruby Ring", "Stocky Mitts")
    preview = poe2.preview_item(valid, "Gloves")["item"]
    assert preview["baseName"] == base


@needs_pob2
@pytest.mark.parametrize("prefix", ["Runeforged", "Exceptional Runemastered"])
def test_poe2_unknown_rune_item_is_kept_out_of_calculations_but_saved(
    poe2: Engine, prefix: str
) -> None:
    raw = "Rarity: RARE\nLost Coil\nRuby Ring\nImplicits: 0\n+42 to Strength"
    before = poe2.evaluate(["Str"])["stats"]["Str"]
    poe2.equip("Ring 1", raw=raw)
    xml = poe2.save_xml().replace("Ruby Ring", f"{prefix} Ruby Ring")
    poe2.load_xml(xml)
    assert "item" not in poe2.get_item("Ring 1")
    assert poe2.evaluate(["Str"])["stats"]["Str"] == before
    assert f"{prefix} Ruby Ring" in poe2.save_xml()
    assert any("Ring 1" in line for line in poe2.evaluate()["warnings"])

    # PoB can reuse the missing item's original id when another slot is edited.
    poe2.equip("Ring 2", raw=raw)
    poe2.import_code(poe2.export_code())
    saved = ElementTree.fromstring(poe2.save_xml())
    items = {item.attrib["id"]: item.text or "" for item in saved.findall("Items/Item")}
    slots = {
        s.attrib["name"]: s.attrib["itemId"]
        for s in saved.findall("Items/ItemSet/Slot")
    }
    assert len(items) == 2
    assert f"{prefix} Ruby Ring" in items[slots["Ring 1"]]
    assert "+42 to Strength" in items[slots["Ring 1"]]
    assert "item" not in poe2.get_item("Ring 1")
    assert poe2.get_item("Ring 2")["item"]["baseName"] == "Ruby Ring"
    poe2.equip("Ring 1", raw=raw)
    poe2.unequip("Ring 1")
    poe2.load_xml(poe2.save_xml())
    assert not any("Ring 1" in line for line in poe2.evaluate()["warnings"])
    assert f"{prefix} Ruby Ring" in poe2.save_xml()


def test_poe1_bases_keep_the_names_pob_keys_them_by(engine: Engine) -> None:
    rings = {b["name"] for b in engine.item_bases("Ring 1")}
    assert {
        "Two-Stone Ring (Fire/Lightning)",
        "Two-Stone Ring (Cold/Lightning)",
        "Two-Stone Ring (Fire/Cold)",
    } <= rings
    for slot in ("Ring 1", "Body Armour", "Weapon 1", "Flask 1"):
        assert all(b["baseName"] == b["name"] for b in engine.item_bases(slot))
    engine.equip("Ring 1", craft={"base": "Two-Stone Ring (Fire/Lightning)"})
    ring = engine.get_item("Ring 1")["item"]
    assert ring["baseName"] == ring["craftBase"] == "Two-Stone Ring (Fire/Lightning)"
    # No rare or magic flask is made of a tincture's base.
    engine.equip("Flask 1", raw="Rarity: NORMAL\nPrismatic Tincture")
    assert engine.get_item("Flask 1")["item"]["craftBase"] is None
