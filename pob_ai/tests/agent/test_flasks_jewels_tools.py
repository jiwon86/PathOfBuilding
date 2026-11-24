"""Flask and jewel searches through the real agent toolbox."""

from __future__ import annotations

import json
from pathlib import Path

from mcp import ClientSession, types

from pob_ai.agent import Toolbox
from pob_ai.agent.report import rounded

from .conftest import ARC
from .test_mcp_server import answer, converse
from .test_search_tools import QUICK, finish


def test_flask_search_preserves_the_pinned_item_and_its_activation(
    arc: Toolbox,
) -> None:
    # The cold flask contributes no armour. An armour candidate would replace it if the
    # search considered Flask 1 before the free slots.
    slot = "Flask 1"
    flask = arc.call(
        "equip_item", {"slot": slot, "unique": "Taste of Hate", "flask_in_use": False}
    )

    started = arc.call(
        "search_build",
        {**QUICK, "parts": ["flasks"], "goal": {"maximize": {"Armour": 1}}},
    )
    assert started["leftAlone"]["pinnedSlots"] == [slot]
    status = finish(arc)
    assert status["state"] == "finished", status

    slots = {entry["slot"]: entry for entry in arc.call("list_slots")["equipment"]}
    assert slots[slot] == {
        "slot": slot,
        "item": flask["item"],
        "pinned": True,
        "inUse": False,
        "minUptime": 0,
        "avgUptime": 0,
        "flaskSustained": False,
    }
    assert any(
        entry["item"] and entry["inUse"]
        for name, entry in slots.items()
        if name.startswith("Flask ") and name != slot
    )


def test_tree_search_keeps_the_socket_of_a_pinned_jewel(arc: Toolbox) -> None:
    sockets = arc.call(
        "find_passives",
        {"query": "Basic Jewel Socket", "types": ["Socket"], "limit": 2},
    )["passives"]
    pinned, unpinned = (socket["id"] for socket in sockets)
    pinned_slot, unpinned_slot = f"Jewel {pinned}", f"Jewel {unpinned}"
    # Identical jewels that add no damage. Pin the item only, so the other socket shows
    # that this search really does give back a socket without a useful jewel.
    jewel = "Rarity: RARE\nIdle Shard\nCobalt Jewel\n4% increased Rarity of Items found"
    for node, pin in ((pinned, True), (unpinned, False)):
        arc.call("allocate_passive", {"passive": node, "pin": False})
        arc.call("equip_item", {"slot": f"Jewel {node}", "raw": jewel, "pin": pin})
    before = {slot["slot"]: slot for slot in arc.call("list_slots")["jewelSockets"]}
    assert before[pinned_slot]["allocated"] and before[unpinned_slot]["allocated"]

    started = arc.call(
        "search_build",
        {**QUICK, "parts": ["tree"], "goal": {"maximize": {"CombinedDPS": 1}}},
    )
    assert started["leftAlone"] == {"pinnedSlots": [pinned_slot], "pinnedPassives": []}
    status = finish(arc)
    assert status["state"] == "finished", status

    after = {slot["slot"]: slot for slot in arc.call("list_slots")["jewelSockets"]}
    assert after[pinned_slot]["allocated"]
    assert after[pinned_slot]["item"] == before[pinned_slot]["item"]
    assert not after[unpinned_slot]["allocated"]


def test_report_stat_labels_preserve_nonfinite_values() -> None:
    for label in ("inf", "-inf", "nan"):
        assert rounded(float(label)) == label
    assert rounded(32.64) == 32.6
    assert rounded(1234.6) == 1235


def test_boundless_ehp_is_returned_as_strict_json_over_mcp(
    repo_root: Path, tmp_path: Path
) -> None:
    async def conversation(
        session: ClientSession, initialized: types.InitializeResult
    ) -> None:
        started = await session.call_tool("start_build", ARC)
        assert not started.isError

        # These modifiers let PoB model recovery on block that exceeds incoming damage.
        updated = answer(
            await session.call_tool(
                "set_config",
                {
                    "values": {"DisableEHPGainOnBlock": False},
                    "custom_mods": (
                        "+50000 to maximum Life\n"
                        "+75% chance to Block Attack Damage\n"
                        "+75% chance to Block Spell Damage\n"
                        "Recover 10000 Life when you Block"
                    ),
                },
            ),
        )
        assert updated["after"]["TotalEHP"] == "inf"

        report = answer(await session.call_tool("build_report", {}))
        assert report["defence"]["TotalEHP"] == "inf"

        raw = answer(await session.call_tool("get_stats", {"names": ["TotalEHP"]}))
        # answer() uses Python's permissive decoder. Strict re-encoding rejects any
        # bare Infinity or NaN sent by the server.
        encoded = json.dumps(raw, allow_nan=False)
        assert json.loads(encoded)["stats"]["TotalEHP"] == "inf"

    converse(repo_root, tmp_path, conversation)
