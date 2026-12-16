"""The tools for what a model decides itself: the character, its skills, and what it pins."""

from __future__ import annotations

import pytest

from pob_ai.agent import Toolbox, ToolError
from pob_ai.engine import default_poe2_repo_root

from .conftest import ARC


def test_start_build_shows_whether_the_skill_works(toolbox: Toolbox) -> None:
    overview = toolbox.call("start_build", ARC)
    assert overview["build"] == "main"
    assert overview["character"] == "Elementalist (Witch) level 40"
    assert (overview["mainSkill"], overview["links"]) == ("Arc", ["Arc", "Spell Echo"])
    assert overview["stats"]["CombinedDPS"] > 0 and overview["passivePoints"] > 40
    assert "note" not in overview

    # A bow skill deals no damage until a bow is equipped, and the answer says so.
    archer = {
        "class_name": "Ranger",
        "ascendancy": "Deadeye",
        "level": 40,
        "main_skill": {"gems": ["Lightning Arrow"]},
    }
    overview = toolbox.call("start_build", archer)
    assert overview["stats"]["CombinedDPS"] == 0
    assert "No usable weapon equipped" in overview["note"]
    assert "pin=false" in overview["note"]
    bow = toolbox.call(
        "equip_item", {"slot": "Weapon 1", "raw": "Rarity: NORMAL\nShort Bow"}
    )
    assert bow["after"]["CombinedDPS"] > 0 == bow["before"]["CombinedDPS"]


def test_start_build_takes_a_bloodline_gem_levels_and_configuration(
    toolbox: Toolbox,
) -> None:
    toolbox.call(
        "start_build",
        {
            **ARC,
            "bloodline": "Chaos Bloodline",
            "main_skill": {"gems": [{"name": "Arc", "level": 21, "quality": 20}]},
            "config": {"enemyIsBoss": "None"},
        },
    )
    report = toolbox.call("build_report")
    assert report["build"]["bloodline"] == "Chaos Bloodline"
    assert report["skills"]["main"]["gems"] == ["Arc 21/20"]
    assert report["config"] == {"enemyIsBoss": "None"}


def test_start_build_refuses_what_the_game_does_not_have(toolbox: Toolbox) -> None:
    for change, text in (
        ({"class_name": "Wizard"}, "unknown class"),
        ({"ascendancy": "Juggernaut"}, "unknown ascendancy"),
        ({"main_skill": {"gems": ["Arc of Imagination"]}}, "unknown_gem"),
        ({"bloodline": "Royal Bloodline"}, "unknown secondary ascendancy"),
    ):
        with pytest.raises(ToolError) as raised:
            toolbox.call("start_build", {**ARC, **change})
        assert text in str(raised.value), change
    with pytest.raises(ToolError):
        toolbox.call("start_build", {**ARC, "level": 101})


def test_skills_and_configuration_can_be_changed(arc: Toolbox) -> None:
    overview = arc.call(
        "set_skills",
        {
            "main_skill": {"gems": ["Arc", "Lightning Penetration", "Spell Totem"]},
            "other_skills": [{"label": "curse", "gems": ["Conductivity"]}],
        },
    )
    assert overview["links"] == ["Arc", "Lightning Penetration", "Spell Totem"]
    skills = arc.call("build_report")["skills"]
    assert skills["others"] == [{"gems": ["Conductivity 20/0"], "label": "curse"}]

    changed = arc.call("set_config", {"values": {"enemyIsBoss": "None"}})
    assert changed["config"] == {"enemyIsBoss": "None"}
    assert changed["after"]["CombinedDPS"] > changed["before"]["CombinedDPS"]
    # null puts an option back to PoB's default.
    restored = arc.call("set_config", {"values": {"enemyIsBoss": None}})
    assert restored["config"] == {}
    assert restored["after"]["CombinedDPS"] == changed["before"]["CombinedDPS"]
    with pytest.raises(ToolError):
        arc.call("set_config", {})
    with pytest.raises(ToolError) as raised:
        arc.call("set_config", {"values": {"enemyIsBoss": "Dragon"}})
    assert "invalid_argument" in str(raised.value)


def test_equipped_items_are_pinned_and_described(arc: Toolbox) -> None:
    belt = arc.call("equip_item", {"slot": "Belt", "unique": "Headhunter"})
    assert belt["item"] == "Headhunter, Leather Belt" and belt["pinned"] is True
    assert "+(40-55) to Strength" in belt["mods"]
    assert any("gain its Modifiers" in line for line in belt["unmodelled"])
    assert belt["after"]["Life"] > belt["before"]["Life"]

    # Flasks are searched as well, so a flask put in by hand is pinned like any item; it counts
    # once in use.
    flask = arc.call(
        "equip_item",
        {
            "slot": "Flask 1",
            "raw": "Rarity: NORMAL\nGranite Flask",
            "flask_in_use": True,
        },
    )
    assert flask["pinned"] is True and flask["inUse"] is True
    unpinned = arc.call(
        "equip_item",
        {"slot": "Flask 2", "raw": "Rarity: NORMAL\nJade Flask", "pin": False},
    )
    assert unpinned["pinned"] is False and unpinned["inUse"] is False

    slots = {slot["slot"]: slot for slot in arc.call("list_slots")["equipment"]}
    assert slots["Belt"] == {
        "slot": "Belt",
        "item": "Headhunter, Leather Belt",
        "pinned": True,
    }
    assert slots["Flask 1"]["inUse"] is True and slots["Flask 1"]["pinned"] is True
    assert "pinned" not in slots["Flask 2"] and slots["Ring 1"]["item"] is None

    emptied = arc.call("unequip_item", {"slot": "Belt"})
    assert emptied["after"]["Life"] == belt["before"]["Life"]
    assert emptied["pinned"] is False
    slots = {slot["slot"]: slot for slot in arc.call("list_slots")["equipment"]}
    assert slots["Belt"] == {"slot": "Belt", "item": None}

    # A slot can be kept empty: pinned with nothing in it, the searches leave it so.
    kept_empty = arc.call("unequip_item", {"slot": "Flask 2", "pin": True})
    assert kept_empty["pinned"] is True
    slots = {slot["slot"]: slot for slot in arc.call("list_slots")["equipment"]}
    assert slots["Flask 2"] == {
        "slot": "Flask 2",
        "item": None,
        "pinned": True,
        "inUse": False,
        "minUptime": 0,
        "avgUptime": 0,
        "flaskSustained": False,
    }

    for arguments in (
        {"slot": "Belt"},
        {"slot": "Belt", "unique": "Headhunter", "raw": "Rarity: NORMAL\nLeather Belt"},
        {"slot": "Belt", "unique": "Kaom's Heart"},
        {"slot": "Left Pocket", "unique": "Headhunter"},
        {"slot": "Belt", "unique": "Belt of Imagination"},
        # Only a flask is in use or not; refused before anything is put in.
        {"slot": "Belt", "unique": "Headhunter", "flask_in_use": True},
    ):
        with pytest.raises(ToolError):
            arc.call("equip_item", arguments)
    slots = {slot["slot"]: slot for slot in arc.call("list_slots")["equipment"]}
    assert slots["Belt"] == {"slot": "Belt", "item": None}


def test_passives_are_allocated_by_name_or_id_and_pinned(arc: Toolbox) -> None:
    keystone = arc.call("find_passives", {"query": "elemental overload"})["passives"][0]
    taken = arc.call("allocate_passive", {"passive": "elemental overload"})
    assert taken["allocated"][-1] == keystone["id"] and taken["pinned"] is True
    assert taken["passivePoints"].startswith(f"{len(taken['allocated'])}/")
    assert taken["after"]["CombinedDPS"] != taken["before"]["CombinedDPS"]

    # A mastery goes by id with the effect to select.
    mastery = next(
        passive
        for passive in arc.call(
            "find_passives", {"query": "mastery", "types": ["Mastery"], "limit": 50}
        )["passives"]
        if passive["effects"]
    )
    effect = mastery["effects"][0]["id"]
    with pytest.raises(ToolError):
        arc.call("allocate_passive", {"passive": mastery["id"]})
    chosen = arc.call(
        "allocate_passive", {"passive": mastery["id"], "mastery_effect": effect}
    )
    assert chosen["allocated"][-1] == mastery["id"]

    assert arc.call("build_report")["tree"]["keystones"] == ["Elemental Overload"]
    given_up = arc.call("deallocate_passive", {"passive": keystone["id"]})
    assert keystone["id"] in given_up["deallocated"]
    assert given_up["after"]["CombinedDPS"] < given_up["before"]["CombinedDPS"]
    assert arc.call("build_report")["tree"]["keystones"] == []

    with pytest.raises(ToolError) as raised:
        arc.call("allocate_passive", {"passive": "No Such Passive"})
    assert "find_passives" in str(raised.value)
    # Two notables share this name; the answer lists them instead of picking one.
    with pytest.raises(ToolError) as raised:
        arc.call("allocate_passive", {"passive": "Sanctuary"})
    assert "several passives" in str(raised.value)


def test_jewel_sockets_show_up_once_allocated_or_filled(arc: Toolbox) -> None:
    assert arc.call("list_slots")["jewelSockets"] == []
    socket = arc.call("find_passives", {"types": ["Socket"], "limit": 50})["passives"]
    # The nearest socket to the witch: take whichever costs the fewest points.
    costs = {}
    for candidate in socket:
        answer = arc.call(
            "compare",
            {"changes": [{"add_passives": [candidate["id"]]}], "stats": ["Int"]},
        )["changes"][0]
        if "refused" not in answer:
            costs[candidate["id"]] = answer
    assert costs
    node = min(costs)
    arc.call("allocate_passive", {"passive": node})
    (listed,) = arc.call("list_slots")["jewelSockets"]
    assert listed["slot"] == f"Jewel {node}" and listed["allocated"] is True

    jewel = arc.call(
        "equip_item",
        {
            "slot": listed["slot"],
            "raw": "Rarity: RARE\nTest Shard\nCobalt Jewel\n7% increased maximum Life",
        },
    )
    # Jewels are searched too, so one put in by hand is pinned.
    assert jewel["pinned"] is True and jewel["after"]["Life"] > jewel["before"]["Life"]
    (listed,) = arc.call("list_slots")["jewelSockets"]
    assert listed["item"] == "Test Shard, Cobalt Jewel"


def test_equip_tool_anoints_and_pins_the_amulet(arc: Toolbox) -> None:
    result = arc.call(
        "equip_item",
        {"slot": "Amulet", "unique": "Karui Ward", "anoint": "Whispers of Doom"},
    )
    assert result["pinned"] and result["anoints"] == ["Whispers of Doom"]


def test_poe2_dot_skill_overview_reports_total_dot_dps_instead_of_missing_weapon(
    toolbox: Toolbox,
) -> None:
    if not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file():
        pytest.skip("requires a PoB2 checkout")
    overview = toolbox.call(
        "start_build",
        {
            "game": "poe2",
            "class_name": "Sorceress",
            "ascendancy": "Stormweaver",
            "level": 90,
            "main_skill": {"gems": [{"name": "Incinerate", "level": 1}]},
        },
    )
    assert overview["stats"]["TotalDotDPS"] > 0
    assert "TotalDotDPS" in overview["note"]
    assert "weapon" not in overview["note"].lower()
