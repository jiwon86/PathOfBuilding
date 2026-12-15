"""The web craft editor previews native rolls before an owner commits them."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.web import create_app
from pob_ai.web.item_assets import ItemAssets

_REQUIRES_POE2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires the native PoE2 checkout",
)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    def catalogue(_url: str, _limit: int) -> bytes:
        return (
            b'{"ring":{"name":"Ruby Ring","visual_identity":'
            b'{"dds_file":"Art/2DItems/Rings/Basetypes/RubyRing.dds"}}}'
        )

    app = create_app(
        session_store_dir=tmp_path / "sessions",
        engine_factory=lambda game: Engine(game=game, workers=1),
        item_assets=ItemAssets(tmp_path / "art", fetch_bytes=catalogue),
    )
    with TestClient(app) as api:
        yield api


def _new(client: TestClient, game: str = "poe1") -> str:
    created = client.post("/api/sessions/new", json={"game": game, "level": 90})
    assert created.status_code == 201, created.text
    return f"/api/sessions/{created.json()['sessionId']}"


def _read(response: Any, status: int = 200) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["cache-control"] == "no-store"
    assert '"raw":' not in response.text and '"rawText":' not in response.text
    return response.json()


@pytest.mark.parametrize(
    ("game", "life", "cold"),
    [("poe1", 114, 46), pytest.param("poe2", 119, 41, marks=_REQUIRES_POE2)],
)
def test_craft_choices_and_preview_match_the_equipped_roll(
    client: TestClient, game: str, life: int, cold: int
) -> None:
    route = _new(client, game)
    original = client.get(route).json()
    xml = client.get(route + "/export").json()["xml"]
    bases = client.get(route + "/items/Ring 1/bases").json()["bases"]
    ruby = next(base for base in bases if base["name"] == "Ruby Ring")
    assert "RARE" in ruby["allowedRarities"]
    affixes = route + "/items/craft/affixes"
    preview = route + "/items/craft/preview"
    craft: dict[str, Any] = {
        "base": ruby["name"],
        "rarity": "RARE",
        "name": "Draft Band",
        "itemLevel": 100,
    }
    body = {"slot": "Ring 1", "craft": craft, "expectedRevision": 0}
    empty = _read(client.post(affixes, json=body))
    assert empty["slot"] == "Ring 1" and empty["revision"] == 0
    assert empty["prefixes"] == empty["suffixes"] == {"used": 0, "limit": 3}
    options = {row["id"]: row for row in empty["affixes"]}
    prefix, suffix = options["IncreasedLife7"], options["ColdResist8"]
    assert prefix["type"] == "Prefix" and suffix["type"] == "Suffix"
    for option in (prefix, suffix):
        assert option["lines"] and option["family"] and 0 < option["level"] <= 100

    # Use opposite endpoints of the native tiers so a default midpoint cannot pass.
    craft["prefixes"] = [{"mod": prefix["id"], "range": 1.0}]
    craft["suffixes"] = [{"mod": suffix["id"], "range": 0.0}]
    selected = _read(client.post(affixes, json=body))
    assert selected["prefixes"] == selected["suffixes"] == {"used": 1, "limit": 3}
    assert prefix["group"] not in {row.get("group") for row in selected["affixes"]}
    result = _read(client.post(preview, json=body))
    assert result["slot"] == "Ring 1" and result["revision"] == 0
    assert result["currentItem"] is None and result["displaced"] == []
    unchanged = client.get(route).json()
    assert unchanged["history"] == original["history"]
    assert unchanged["slots"] == original["slots"]
    assert client.get(route + "/export").json()["xml"] == xml

    response = client.post(route + "/items/equip", json=body)
    assert response.status_code == 200, response.text
    equipped = response.json()
    assert equipped["history"]["revision"] == 1
    ring = next(row["item"] for row in equipped["slots"] if row["name"] == "Ring 1")
    for item in (selected["item"], result["item"], ring):
        assert item["baseName"] == "Ruby Ring" and item["title"] == "Draft Band"
        assert item["iconUrl"] and item["iconUrl"] == ruby["iconUrl"]
        assert item["implicits"] == ruby["implicit"]
        assert item["explicits"] == [
            f"+{life} to maximum Life",
            f"+{cold}% to Cold Resistance",
        ]
    for key, stat in (("life", "Life"), ("coldRes", "ColdResist")):
        before, after = original["stats"][stat], equipped["stats"][stat]
        assert result["before"][key] == pytest.approx(before)
        assert result["after"][key] == pytest.approx(after)
        assert result["delta"][key] == pytest.approx(after - before)
        assert after > before
    for endpoint in (affixes, preview, route + "/items/equip"):
        stale = _read(client.post(endpoint, json=body), 409)
        assert stale["code"] == "stale_revision"


def test_shared_craft_reads_report_displacement_without_editing(
    client: TestClient,
) -> None:
    route = _new(client)
    equip = route + "/items/equip"
    for slot, base in (
        ("Weapon 1", "Rusted Sword"),
        ("Weapon 2", "Bronze Tower Shield"),
    ):
        response = client.post(equip, json={"slot": slot, "craft": {"base": base}})
        assert response.status_code == 200, response.text
    xml = client.get(route + "/export").json()["xml"]
    client.cookies.clear()
    assert client.get(route).headers["x-pob-session-access"] == "shared"
    body = {"slot": "Weapon 1", "craft": {"base": "Abyssal Axe"}}
    choices = _read(client.post(route + "/items/craft/affixes", json=body))
    assert choices["affixes"] and choices["revision"] == 2
    result = _read(client.post(route + "/items/craft/preview", json=body))
    assert result["revision"] == 2
    assert result["currentItem"]["baseName"] == "Rusted Sword"
    assert result["displaced"] == ["Weapon 2"]
    assert _read(client.post(equip, json=body), 403)["code"] == "session_read_only"
    assert client.get(route + "/export").json()["xml"] == xml


def test_craft_reads_validate_the_slot_spec_and_byte_limit(client: TestClient) -> None:
    route = _new(client)
    flasks = client.get(route + "/items/Flask 1/bases").json()["bases"]
    assert flasks and all(
        "MAGIC" in base["allowedRarities"] and "RARE" not in base["allowedRarities"]
        for base in flasks
    )
    body = {"slot": "Ring 1", "craft": {"base": "Ruby Ring"}}
    at_limit = json.dumps(body).encode().ljust(64 * 1024)
    for action in ("affixes", "preview"):
        url = route + "/items/craft/" + action
        for invalid in (
            {**body, "slot": "Gloves"},
            {**body, "expectedRevision": False},
            {**body, "raw": "Rarity: NORMAL\nIron Ring"},
            {**body, "craft": {"base": "Ruby Ring", "prefixes": {}}},
            {
                **body,
                "craft": {
                    "base": "Ruby Ring",
                    "prefixes": [{"mod": "IncreasedLife7", "range": True}],
                },
            },
            {
                **body,
                "craft": {
                    "base": "Ruby Ring",
                    "prefixes": [{"mod": "IncreasedLife7", "range": 1.1}],
                },
            },
        ):
            _read(client.post(url, json=invalid), 400)
        _read(client.post(url, content=at_limit))
        _read(client.post(url, content=at_limit + b" "), 413)
    assert client.get(route).json()["history"]["revision"] == 0


def test_rejected_craft_details_stay_out_of_error_logs(
    client: TestClient, tmp_path: Path
) -> None:
    route = _new(client)
    marker = "PrivateDraftMod"
    body = {
        "slot": "Ring 1",
        "craft": {"base": "Ruby Ring", "prefixes": [{"mod": marker}]},
    }
    for action in ("craft/affixes", "craft/preview", "equip"):
        response = client.post(route + "/items/" + action, json=body)
        assert response.status_code == 400 and response.json()["code"] == "invalid_item"
        assert marker in response.json()["error"]

    with closing(sqlite3.connect(tmp_path / "sessions" / "analytics.sqlite3")) as db:
        rows = db.execute(
            "SELECT feature, message, detail_json FROM error_logs WHERE code='invalid_item'"
        ).fetchall()
    assert {row[0] for row in rows} == {
        "item_craft_affixes",
        "item_craft_preview",
        "item_equip",
    }
    assert marker not in str(rows)
