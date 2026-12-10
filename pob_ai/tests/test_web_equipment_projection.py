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
def client(tmp_path: Path) -> Iterator[TestClient]:
    def fetch(url: str, _limit: int) -> bytes:
        if url.endswith("/base_items.min.json"):
            images = {
                "Iron Rune": _IRON,
                _CORE_NAME: _CORE,
                "Rusted Cuirass": _CUIRASS,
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

    with TestClient(
        create_app(item_assets=ItemAssets(tmp_path, fetch_bytes=fetch))
    ) as api:
        yield api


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
    for item in (state_item, detail["slot"]["item"]):
        assert item["runes"] == names
        assert item["runeSockets"] == len(names)
        assert item["runeIcons"] == expected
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
