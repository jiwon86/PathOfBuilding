"""Native equipment choices and socketed artwork exposed by the web API."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import default_poe2_repo_root
from pob_ai.web import create_app
from pob_ai.web.item_assets import ItemAssets
from pob_ai.web.sessions import WebSessionManager

_REQUIRES_POE2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires the native PoE2 checkout",
)
_IRON = "Art/2DItems/Currency/Runes/EnhanceRune"
_CORE = "Art/2DItems/Currency/SoulCores/NewSoulCoreEnergyShield"
_CORE_NAME = "Atmohua's Soul Core of Retreat"
_CUIRASS = "Art/2DItems/Armours/BodyArmours/Basetypes/BodyStr01"
_RING = "Art/2DItems/Rings/Basetypes/IronRing"


@pytest.fixture
def artwork(tmp_path: Path) -> ItemAssets:
    def fetch(url: str, _limit: int) -> bytes:
        if url.endswith("/base_items.min.json"):
            images = {
                "Iron Rune": _IRON,
                _CORE_NAME: _CORE,
                "Rusted Cuirass": _CUIRASS,
                "Iron Ring": _RING,
                "Two-Stone Ring": _RING,
            }
        elif url.endswith("/uniques.min.json"):
            images = {"Kalandra's Touch": "Art/2DItems/Rings/MirrorRing"}
        else:
            raise AssertionError(f"Unexpected catalogue request {url}")
        return json.dumps(
            {
                name: {"name": name, "visual_identity": {"dds_file": path + ".dds"}}
                for name, path in images.items()
            }
        ).encode()

    return ItemAssets(tmp_path, fetch_bytes=fetch)


@pytest.fixture
def client(artwork: ItemAssets) -> Iterator[TestClient]:
    with TestClient(create_app(item_assets=artwork)) as api:
        yield api


@pytest.mark.parametrize("game", ["poe1", pytest.param("poe2", marks=_REQUIRES_POE2)])
def test_pasted_item_comparison_matches_equipping_and_preserves_the_build(
    client: TestClient, game: str
) -> None:
    session = client.post("/api/sessions/new", json={"game": game, "level": 62})
    route = f"/api/sessions/{session.json()['sessionId']}"
    compare = route + "/items/compare"
    original = client.post(
        route + "/items/equip",
        json={
            "slot": "Ring 1",
            "raw": "Rarity: RARE\nOld Band\nIron Ring\n+10 to maximum Life",
        },
    ).json()
    xml = client.get(route + "/export").json()["xml"]
    vendor_mod = "Item sells for much more to vendors"
    raw = (
        "Item Class: Rings\r\nRarity: Rare\r\nNew Band\r\nIron Ring\r\n--------\r\n"
        f"Item Level: 80\r\n--------\r\n{vendor_mod} (implicit)\r\n--------\r\n"
        "+50 to maximum Life\r\n+30% to Fire Resistance\r\n"
    )
    response = client.post(compare, json={"itemText": raw})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["slot"] == "Ring 1" and result["candidateSlots"] == [
        "Ring 1",
        "Ring 2",
    ]
    pasted, current = result["item"], result["currentItem"]
    for item, title in ((pasted, "New Band"), (current, "Old Band")):
        assert item["name"] == item["title"] == title
        assert item["base"] == item["baseName"] == "Iron Ring"
        assert item["rarity"] == "RARE" and item["type"] == "Ring"
        assert (
            item["imageUrl"]
            == item["iconUrl"]
            == f"/api/item-assets/{game}/image/{_RING}.webp"
        )
        assert item["mods"] == item["implicits"] + item["explicits"]
    assert pasted["rawText"] == raw and pasted["itemLevel"] == 80
    assert pasted["implicits"] == pasted["unsupportedLines"] == [vendor_mod]
    assert pasted["explicits"] == ["+50 to maximum Life", "+30% to Fire Resistance"]
    assert current["mods"] == ["+10 to maximum Life"]
    assert (
        current["rawText"]
        == client.get(route + "/items/Ring 1").json()["slot"]["item"]["raw"]
    )
    old = next(row["item"] for row in original["slots"] if row["name"] == "Ring 1")
    assert {key: current[key] for key in old} == {**old, "name": "Old Band"}
    assert result["displaced"] == [] and result["delta"]["fireRes"] == 30
    second = client.post(compare, json={"itemText": raw, "slot": "Ring 2"}).json()
    assert second["slot"] == "Ring 2" and second["currentItem"] is None
    assert second["delta"]["life"] > result["delta"]["life"] > 0
    for invalid in (
        {},
        {"itemText": 5},
        {"itemText": " "},
        {"itemText": "not an item"},
        {"itemText": "Rarity: Rare\nNew Band\nNonexistent Base"},
        {"itemText": raw, "slot": None},
    ):
        assert client.post(compare, json=invalid).status_code == 400
    mismatch = client.post(compare, json={"itemText": raw, "slot": "Gloves"})
    assert mismatch.status_code == 400 and mismatch.json()["code"] == "invalid_slot"
    assert mismatch.json()["details"]["candidateSlots"] == result["candidateSlots"]
    unchanged = client.get(route).json()
    assert (
        unchanged["slots"] == original["slots"]
        and unchanged["history"] == original["history"]
    )
    assert client.get(route + "/export").json()["xml"] == xml

    equipped = client.post(
        route + "/items/equip",
        json={"slot": result["slot"], "raw": result["item"]["rawText"]},
    ).json()
    new = next(row["item"] for row in equipped["slots"] if row["name"] == "Ring 1")
    # The comparison keeps its short display name. Only equipped items have a live ID.
    assert "id" not in pasted
    for key, value in new.items():
        if key not in {"name", "id"}:
            assert pasted[key] == value
    for key, stat in (
        ("dps", "CombinedDPS"),
        ("ehp", "TotalEHP"),
        ("life", "Life"),
        ("es", "EnergyShield"),
        ("fireRes", "FireResist"),
        ("coldRes", "ColdResist"),
        ("lightningRes", "LightningResist"),
        ("chaosRes", "ChaosResist"),
    ):
        before, after = original["stats"][stat], equipped["stats"][stat]
        assert result["before"][key] == pytest.approx(before)
        assert result["after"][key] == pytest.approx(after)
        assert result["delta"][key] == pytest.approx(after - before)
        if key in ("dps", "ehp"):
            assert result["delta"][key + "Pct"] == pytest.approx(
                100 * (after - before) / before
            )


def test_pasted_armour_includes_native_socket_groups_and_properties(
    client: TestClient,
) -> None:
    session = client.post("/api/sessions/new", json={"game": "poe1", "level": 62})
    items = f"/api/sessions/{session.json()['sessionId']}/items"
    raw = (
        "Item Class: Body Armours\r\nRarity: Rare\r\nDoom Shroud\r\nPlate Vest\r\n--------\r\n"
        "Quality: +20% (augmented)\r\nArmour: 30 (augmented)\r\n--------\r\n"
        "Requirements:\r\nLevel: 10\r\nStr: 12\r\n--------\r\nSockets: R-G-B\r\n--------\r\n"
        "Item Level: 80\r\n--------\r\n+50 to maximum Life\r\n"
        "+30% to Fire Resistance (crafted)\r\n--------\r\nCorrupted\r\n"
    )
    response = client.post(items + "/compare", json={"itemText": raw})
    assert response.status_code == 200, response.text
    pasted = response.json()["item"]
    assert pasted["properties"]["armour"] == 30 and pasted["quality"] == 20
    assert pasted["requirements"]["str"] == 12 and pasted["corrupted"]
    assert pasted["sockets"] == [{"color": color, "group": 0} for color in "RGB"]
    assert pasted["imageUrl"] is None and pasted["iconUrl"] is None


def test_comparison_reports_displacement_without_touching_the_native_revision(
    artwork: ItemAssets,
) -> None:
    sessions = WebSessionManager(item_assets=artwork)
    try:
        session = sessions.create_new(
            game="poe1",
            class_name="Witch",
            ascendancy="None",
            level=65,
            main_skill={"gems": [{"name": "Clarity", "level": 1}]},
        )
        with sessions.use_engine(session) as engine:
            engine.equip("Weapon 2", craft={"base": "Yew Spirit Shield"})
            before = engine.save_xml(), engine.revision, session.history
        result = sessions.compare_item(session, "Rarity: NORMAL\nFishing Rod")
        assert result["displaced"] == ["Weapon 2"]
        assert "id" not in result["item"] and "properties" in result["item"]
        assert result["before"]["dps"] == 0 and result["delta"]["dpsPct"] is None
        assert session.engine is engine
        assert (engine.save_xml(), engine.revision, session.history) == before
        assert engine.get_item("Weapon 2")["item"]["baseName"] == "Yew Spirit Shield"
    finally:
        sessions.close()


@_REQUIRES_POE2
def test_socketable_icons_match_socket_positions_in_state_and_detail(
    client: TestClient,
) -> None:
    session = client.post("/api/sessions/new", json={"game": "poe2"})
    assert session.status_code == 201, session.text
    items = f"/api/sessions/{session.json()['sessionId']}/items"
    bases = client.get(items + "/Body Armour/bases").json()["bases"]
    assert all(not row["name"].startswith("Metadata/") for row in bases)
    cuirass = next(row for row in bases if row["name"] == "Rusted Cuirass")
    assert cuirass["iconUrl"] == "/api/item-assets/poe2/image/" + _CUIRASS + ".webp"
    names = ["Iron Rune", "None", "Glacial Rune", _CORE_NAME]
    response = client.post(
        items + "/equip",
        json={
            "slot": "Body Armour",
            "craft": {"base": cuirass["name"]},
            "runes": names,
        },
    )
    assert response.status_code == 200, response.text
    state_item = next(
        slot["item"]
        for slot in response.json()["slots"]
        if slot["name"] == "Body Armour"
    )
    detail = client.get(items + "/Body Armour").json()
    prefix = "/api/item-assets/poe2/image/"
    expected = [prefix + _IRON + ".webp", None, None, prefix + _CORE + ".webp"]
    equipped = detail["slot"]["item"]
    comparison = client.post(items + "/compare", json={"itemText": equipped["raw"]})
    assert comparison.status_code == 200, comparison.text
    result = comparison.json()
    for item in (state_item, equipped, result["item"], result["currentItem"]):
        assert item["runes"] == names
        assert item["runeSockets"] == len(names)
        assert item["runeIcons"] == expected
        assert item["runeModifiers"] == state_item["runeModifiers"]
        assert item["properties"] == state_item["properties"]
        assert item["iconUrl"] == cuirass["iconUrl"]
    choices = {row["name"]: row for row in detail["availableRunes"]["runes"]}
    assert choices["Iron Rune"]["iconUrl"] == expected[0]
    assert choices[_CORE_NAME]["iconUrl"] == expected[-1]
    assert choices[_CORE_NAME]["type"] == "SoulCore" and choices[_CORE_NAME]["lines"]
    assert choices["Glacial Rune"]["iconUrl"] is None
    assert "slotMeta" not in detail


@_REQUIRES_POE2
def test_explicit_rune_socket_count_and_failed_edits(client: TestClient) -> None:
    session = client.post("/api/sessions/new", json={"game": "poe2"})
    assert session.status_code == 201, session.text
    route = f"/api/sessions/{session.json()['sessionId']}"
    edit = {
        "slot": "Body Armour",
        "craft": {"base": "Rusted Cuirass"},
        "runes": ["Iron Rune", _CORE_NAME],
        "runeSockets": 3,
    }
    equipped = client.post(route + "/items/equip", json=edit)
    assert equipped.status_code == 200, equipped.text
    history = equipped.json()["history"]
    detail_url = route + "/items/Body Armour"
    detail = client.get(detail_url).json()
    item = detail["slot"]["item"]
    assert item["runeSockets"] == 3
    assert item["runes"] == ["Iron Rune", _CORE_NAME, "None"]
    assert len(item["runeIcons"]) == 3 and item["runeIcons"][2] is None
    assert item["maxRuneSockets"] == detail["availableRunes"]["sockets"]

    for invalid in (1, item["maxRuneSockets"] + 1):
        rejected = client.post(
            route + "/items/equip",
            json={
                **edit,
                "runeSockets": invalid,
                "expectedRevision": history["revision"],
            },
        )
        assert rejected.status_code == 400, rejected.text
        assert rejected.json()["code"] == "invalid_argument"
        assert client.get(detail_url).json()["slot"]["item"] == item
    assert client.get(route).json()["history"] == history


@_REQUIRES_POE2
def test_shared_display_name_keeps_its_artwork_and_equips_the_selected_base(
    client: TestClient,
) -> None:
    created = client.post("/api/sessions/new", json={"game": "poe2"})
    created.raise_for_status()
    route = f"/api/sessions/{created.json()['sessionId']}"
    detail = route + "/items/Ring 1"
    title = "Two-Stone Ring"
    rows = [
        row
        for row in client.get(detail + "/bases").json()["bases"]
        if row.get("baseName") == title
    ]
    choices = {row["name"] for row in rows}
    assert len(choices) == len(rows) == 3
    assert {row["iconUrl"] for row in rows} == {
        f"/api/item-assets/poe2/image/{_RING}.webp"
    }
    for pair in ("Fire and Cold", "Fire and Lightning", "Cold and Lightning"):
        choice = next(name for name in choices if pair in name)
        equipped = client.post(
            route + "/items/equip", json={"slot": "Ring 1", "craft": {"base": choice}}
        )
        assert equipped.status_code == 200, equipped.text
        item = client.get(detail).json()["slot"]["item"]
        assert item["craftBase"] == choice and item["baseName"] == title
        assert pair + " Resistances" in item["raw"]
    history = equipped.json()["history"]
    rejected = client.post(
        route + "/items/equip", json={"slot": "Ring 1", "craft": {"base": title}}
    )
    assert rejected.status_code == 400 and rejected.json()["code"] == "invalid_item"
    assert all(choice in rejected.text for choice in choices)
    assert client.get(detail).json()["slot"]["item"] == item
    assert client.get(route).json()["history"] == history


@pytest.mark.parametrize(
    ("game", "club"),
    [
        ("poe1", "Driftwood Club"),
        pytest.param("poe2", "Wooden Club", marks=_REQUIRES_POE2),
    ],
)
def test_offhand_choices_follow_each_weapon_set(
    client: TestClient, game: str, club: str
) -> None:
    session = client.post("/api/sessions/new", json={"game": game})
    assert session.status_code == 201, session.text
    state = session.json()
    items = f"/api/sessions/{state['sessionId']}/items"
    helmet = next(row for row in state["slots"] if row["name"] == "Helmet")
    assert helmet.get("item") is None
    empty = client.get(items + "/Helmet")
    assert empty.status_code == 200 and empty.json()["slot"].get("item") is None
    for slot, base in (
        ("Weapon 1", club),
        ("Weapon 2", club),
        ("Weapon 1 Swap", "Crude Bow"),
    ):
        response = client.post(
            items + "/equip", json={"slot": slot, "craft": {"base": base}}
        )
        assert response.status_code == 200, response.text
    slots = {row["name"]: row for row in response.json()["slots"]}
    for offhand, main_hand, dual in (
        ("Weapon 2", "Weapon 1", True),
        ("Weapon 2 Swap", "Weapon 1 Swap", False),
    ):
        choices = client.get(f"{items}/{offhand}/bases").json()
        detail = client.get(f"{items}/{offhand}").json()
        meta = choices["slotMeta"]
        assert meta == detail["slotMeta"] == slots[offhand]["slotMeta"]
        assert meta["mainHandSlot"] == main_hand
        assert meta["canDualWield"] is dual and meta["dualWieldActive"] is dual
        listed_types = {row["type"] for row in choices["bases"] + choices["uniques"]}
        assert listed_types <= set(meta["allowedItemTypes"])
        assert all(
            {"name", "type", "weaponForm", "iconUrl"} <= row.keys()
            for row in choices["bases"]
        )
        assert choices["uniques"] and all(
            {"title", "baseName", "levelReq", "iconUrl"} <= row.keys()
            for row in choices["uniques"]
        )
        if dual:
            assert {slots[main_hand]["item"]["type"], "Shield"} <= listed_types
            assert "Quiver" not in meta["allowedItemTypes"]
            shield = next(
                row["name"] for row in choices["bases"] if row["type"] == "Shield"
            )
            shielded = client.post(
                items + "/equip", json={"slot": offhand, "craft": {"base": shield}}
            )
            assert shielded.status_code == 200, shielded.text
            shield_meta = next(
                row["slotMeta"]
                for row in shielded.json()["slots"]
                if row["name"] == offhand
            )
            assert shield_meta["canDualWield"] is True
            assert shield_meta["dualWieldActive"] is False
        else:
            assert meta["allowedItemTypes"] == ["Quiver"]
    armour = client.get(items + "/Body Armour/bases").json()
    assert "slotMeta" not in armour
    assert armour["bases"] and all(
        base["weaponForm"] is None for base in armour["bases"]
    )
