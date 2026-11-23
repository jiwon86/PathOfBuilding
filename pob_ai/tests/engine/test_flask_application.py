"""PoB selection in flask slots and protection for Blightcore passive graphs."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine, EngineCommandError

from ..helpers import RARE_JEWEL, sockets


def test_tincture_selected_in_a_flask_slot_is_reported(witch: Engine) -> None:
    slot = "Flask 1"
    tincture = witch.equip(slot, raw="Rarity: NORMAL\nPrismatic Tincture")
    assert tincture["item"]["type"] == "Tincture"
    assert tincture["flaskActive"] is False and tincture["flaskApplied"] is False

    witch.set_flask_active(slot, True)
    active = next(entry for entry in witch.item_slots() if entry["name"] == slot)
    assert active["flaskActive"] is True and active["flaskApplied"] is True

    inactive = witch.set_flask_active(slot, False)
    assert inactive["flaskActive"] is False and inactive["flaskApplied"] is False


def test_anointed_blightcore_cannot_be_stood_in_or_replaced_in_what_if(
    witch: Engine,
) -> None:
    socket = sockets(witch, "Large")[0]["id"]
    witch.allocate(socket)
    slot = next(
        entry["name"] for entry in witch.item_slots() if entry.get("nodeId") == socket
    )
    seed = (
        witch.unique("Putrid Seed")["raw"] + "\n1 Added Passive Skill is Heart and Soul"
    )
    before = {node["id"] for node in witch.nodes()}

    with pytest.raises(EngineCommandError, match="changes the passive tree") as error:
        witch.what_if([{"item": {"slot": slot, "raw": seed}}], stats=["Life"])
    assert error.value.code == "unsupported_what_if"
    assert "item" not in witch.get_item(slot)

    equipped = witch.equip(slot, raw=seed)
    assert equipped["item"]["changesPassiveTree"] is True
    assert any(
        node["id"] not in before and node["name"] == "Heart and Soul"
        for node in witch.nodes()
    )

    snapshot = witch.save_xml()
    with pytest.raises(EngineCommandError, match="changes the passive tree") as error:
        witch.what_if([{"item": {"slot": slot, "raw": RARE_JEWEL}}], stats=["Life"])
    assert error.value.code == "unsupported_what_if"
    assert witch.save_xml() == snapshot
