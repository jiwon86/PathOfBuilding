"""Item bases by the name Path of Building's craft dialog lists them under, in both games.

PoB2 keys its bases by GGG's base type id and lets bases a user can pick share a display name
(#2652); PoB1 keys its bases by a name that tells them apart already."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root

HAS_POB2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()
needs_pob2 = pytest.mark.skipif(
    not HAS_POB2, reason="the PathOfBuilding-PoE2 checkout is missing"
)

SHARED = "Two-Stone Ring"
RESISTANCES = ["FireResist", "ColdResist", "LightningResist"]


@pytest.fixture(scope="module")
def poe2_engine() -> Iterator[Engine]:
    if not HAS_POB2:
        pytest.skip("the PathOfBuilding-PoE2 checkout is missing")
    with Engine(game="poe2", workers=1) as engine:
        yield engine


@pytest.fixture
def poe2(poe2_engine: Engine) -> Engine:
    poe2_engine.new_build()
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
