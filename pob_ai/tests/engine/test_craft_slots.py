"""Slot-specific craft reads must agree with equipping the same item in PoB."""

from collections.abc import Callable

import pytest

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.games import GameId


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_craft_tooltip_matches_equipment_without_replacing_it(
    game: GameId, engine_for_game: Callable[[GameId], Engine]
) -> None:
    engine = engine_for_game(game)
    slot = "Helmet"
    base = engine.item_bases(slot)[0]["name"]
    pool = engine.affixes({"base": base})
    assert "explicits" not in pool["item"]
    life = next(
        mod["id"]
        for mod in pool["affixes"]
        if mod["type"] == "Prefix" and "to maximum Life" in mod["lines"][0]
    )
    craft = {"base": base, "itemLevel": 84, "prefixes": [{"mod": life, "range": 1}]}
    current = engine.equip(slot, craft={"base": base})["item"]
    original = engine.save_xml()
    revision = engine.revision

    available = engine.affixes(craft, slot=slot)
    assert available["prefixes"]["used"] == 1
    item = available["item"]
    assert "raw" not in item
    assert item["itemLevel"] == 84 and item["properties"]
    assert "to maximum Life" in item["explicits"][0]
    assert engine.preview_craft(craft, slot) == {
        "slot": slot,
        "item": item,
        "currentItem": current,
        "hasDependentItems": False,
    }
    for read in (engine.affixes, engine.preview_craft):
        with pytest.raises(EngineCommandError) as error:
            read(craft, slot="Ring 1")
        assert error.value.code == "invalid_slot"
    assert engine.revision == revision
    assert engine.save_xml() == original

    equipped = engine.equip(slot, craft=craft)["item"]
    for field in ("implicits", "explicits", "properties", "requirements"):
        assert item[field] == equipped[field]


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_craft_accepts_inactive_weapon_set_and_finds_dependent_offhand(
    game: GameId, engine_for_game: Callable[[GameId], Engine]
) -> None:
    engine = engine_for_game(game)
    slot = "Weapon 1 Swap"
    shield = next(
        b for b in engine.item_bases("Weapon 2 Swap") if b["type"] == "Shield"
    )
    engine.equip("Weapon 2 Swap", craft={"base": shield["name"]})
    wand = next(b for b in engine.item_bases(slot) if b["type"] == "Wand")
    craft = {"base": wand["name"]}
    preview = engine.preview_craft(craft, slot)
    assert preview["currentItem"] is None and preview["hasDependentItems"]
    assert preview["item"] == engine.affixes(craft, slot=slot)["item"]
    assert engine.equip(slot, craft=craft)["item"]["baseName"] == wand["baseName"]

    # Pasted items still target active slots, even when explicitly requested.
    raw = engine.get_item(slot)["item"]["raw"]
    with pytest.raises(EngineCommandError) as error:
        engine.preview_item(raw, slot)
    assert error.value.code == "invalid_slot"
    assert "Weapon 1" in error.value.details["candidateSlots"]


def test_craft_cannot_bypass_the_third_weapon_set_lock(poe2_engine: Engine) -> None:
    craft = {"base": poe2_engine.item_bases("Weapon 1")[0]["name"]}
    for read in (poe2_engine.affixes, poe2_engine.preview_craft):
        with pytest.raises(EngineCommandError, match="Manifold Master") as error:
            read(craft, slot="Weapon 1 Set 3")
        assert error.value.code == "invalid_argument"
