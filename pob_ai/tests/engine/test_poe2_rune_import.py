from xml.etree import ElementTree as ET

import pytest

from pob_ai.engine import Engine, EngineCommandError, decode_build, encode_build


_BOOTS = """Rarity: UNIQUE
Wondertrap
Silk Slippers"""
_EXTERNAL = """Base ID: Metadata/Items/Armours/Boots/FourBootsInt4
UniqueID: 1234
Item Level: 65
Quality: 20"""
_RUNE = "Rune: Tecrod's Gaze"


def test_external_headers_keep_duplicate_runes_empty_slots_and_other_items() -> None:
    native = """Rarity: RARE
Test Name
Test Base
Base Type Id: 1=First
Base Type Id: 2=Second
Sockets: J J
Implicits: 0
Note: Base ID: stays here"""
    xml = f"""<PathOfBuilding2><Build/><Items>
<Item id="1">{_BOOTS}
{_EXTERNAL}
Sockets: S S S
{_RUNE}
Rune: None
{_RUNE}
Implicits: 0
Implicits: 0
20% increased Movement Speed<ModRange id="1" range="0.75"/></Item>
<Item id="2">{native}</Item>
</Items><Notes>UniqueID: untouched &amp; 번개</Notes></PathOfBuilding2>"""
    game, repaired = decode_build(encode_build(xml))
    assert game == "poe2"
    assert decode_build(repaired) == (game, repaired)
    tree = ET.fromstring(repaired)
    boots = tree.find("Items/Item")
    assert boots is not None and boots.text
    assert "Base Type Id: Metadata/Items/Armours/Boots/FourBootsInt4" in boots.text
    assert "Unique ID: 1234" in boots.text
    assert f"Sockets: S S S\n{_RUNE}\nRune: None\n{_RUNE}" in boots.text
    assert boots.text.count("Implicits:") == 1
    mod = boots.find("ModRange")
    assert mod is not None and mod.attrib == {"id": "1", "range": "0.75"}
    assert tree.findtext("Items/Item[@id='2']") == native
    assert tree.findtext("Notes") == "UniqueID: untouched & 번개"
    poe1 = xml.replace("PathOfBuilding2", "PathOfBuilding")
    assert decode_build(poe1) == ("poe1", poe1)


def test_native_xml_is_unchanged_and_jewel_sockets_are_repaired_separately() -> None:
    xml = """<PathOfBuilding2><Build/><Items><Item>Rarity: RARE
Test Name
Test Base
Unique ID: native
Sockets: S S
Rune: None
Rune: None
Sockets: J J J J
Implicits: 1
Grants Skill: Level 1 Test
{metadata}
+20 to Strength</Item></Items></PathOfBuilding2>"""
    native = xml.format(metadata="Note: UniqueID: in a note")
    assert decode_build(native) == ("poe2", native)
    damaged = xml.format(
        metadata="Base ID: Metadata/Items/Test\nRare Name Word IDs: 12,34\nSockets: J"
    )
    item = ET.fromstring(decode_build(damaged)[1]).findtext("Items/Item")
    assert item
    assert "Rare Name Word IDs:" not in item
    assert "Sockets: S S\nRune: None\nRune: None\nSockets: J\nImplicits: 1" in item
    assert item.endswith("Grants Skill: Level 1 Test\n+20 to Strength")


@pytest.mark.parametrize("as_code", [False, True])
def test_engine_rebuilds_rune_stats_and_stops_accumulating_sockets(
    poe2_engine: Engine,
    as_code: bool,
) -> None:
    tree = ET.fromstring(poe2_engine.save_xml())
    items = tree.find("Items")
    assert items is not None
    # 앞쪽에는 빈칸이 섞인 누적 결과, 일반 옵션 사이에는 외부 원본이 남아 있다.
    ET.SubElement(items, "Item", id="1").text = f"""{_BOOTS}
Unique ID: native
Item Level: 65
Sockets: S S S
{_RUNE}
Rune: None
{_RUNE}
Implicits: 2
{{enchant}}{{rune}}20% increased Movement Speed when on Low Life
{{enchant}}4% increased Movement Speed
Implicits: 2
{_EXTERNAL}
Sockets: S
{_RUNE}
LevelReq: 60
20% increased Movement Speed"""
    xml = ET.tostring(tree, encoding="unicode")
    if as_code:
        poe2_engine.import_code(encode_build(xml))
    else:
        poe2_engine.load_xml(xml)
    saved = poe2_engine.save_xml()
    boots = ET.fromstring(saved).findtext("Items/Item")
    assert boots
    assert "Base ID:" not in boots and "UniqueID:" not in boots
    assert "Unique ID: native" in boots
    assert boots.count("Sockets:") == boots.count("Rune:") == 1
    assert f"Sockets: S\n{_RUNE}\n" in boots
    assert boots.count("Implicits:") == 1
    assert "{enchant}{rune}10% increased Movement Speed when on Low Life" in boots
    assert "{enchant}4% increased Movement Speed" in boots
    poe2_engine.load_xml(saved)
    assert ET.fromstring(poe2_engine.save_xml()).findtext("Items/Item") == boots


def test_poe2_import_code_rejects_raw_xml_and_keeps_current_build(
    poe2_engine: Engine,
) -> None:
    xml = poe2_engine.save_xml()
    poe2_engine.set_level(72)
    with pytest.raises(EngineCommandError) as error:
        poe2_engine.import_code(xml)
    assert error.value.code == "invalid_argument"
    assert poe2_engine.summary()["level"] == 72
