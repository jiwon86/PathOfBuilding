"""Searching through the tools: a job in the background, its status, and the report at the end."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.agent import Toolbox, ToolError
from pob_ai.agent.report import REPORT_STATS
from pob_ai.engine import Engine
from pob_ai.search import balanced_goal
from pob_ai.validate import HONEST_COMBAT_CONFIG

from .conftest import ARC

# A search small enough for a test: one round, looking less far.
QUICK = {"effort": "quick", "rounds": 1, "links": 4, "rare_tier": 3}
# Stats PoB reports only for builds that have what they are about.
CONDITIONAL = {
    "BleedDPS",
    "IgniteDPS",
    "PoisonDPS",
    "AverageHit",
    "ReqStr",
    "ReqDex",
    "ReqInt",
}


def finish(toolbox: Toolbox, build: str = "main") -> dict[str, Any]:
    """Poll a search the way a model does, until it is no longer running."""
    for _ in range(20):
        status = toolbox.call("search_status", {"build": build, "wait_seconds": 30})
        if status["state"] != "running":
            return status
    raise AssertionError("the search did not finish in ten minutes")


def test_search_uses_the_post_hit_basis_by_default_and_accepts_as_configured(
    toolbox: Toolbox, witch: Engine
) -> None:
    witch.equip("Body Armour", unique="Kintsugi")
    witch.set_skills([{"slot": "Body Armour", "gems": [{"name": "Arc"}]}])
    xml = witch.save_xml()
    goal = balanced_goal()
    outcomes = witch.what_if([{"config": HONEST_COMBAT_CONFIG}], stats=goal.stats)
    configured = goal.fitness(outcomes["base"]["stats"])
    post_hit = goal.fitness(outcomes["results"][0]["stats"])
    assert 0 < post_hit < configured
    for overrides, expected in (({}, post_hit), ({"honest": False}, configured)):
        toolbox.call("load_build", {"xml": xml})
        started = toolbox.call(
            "search_build",
            {"parts": ["supports"], "links": 1, "rounds": 1, **overrides},
        )
        assert started["honest"] is overrides.get("honest", True)
        status = finish(toolbox)
        assert status["state"] == "finished"
        assert status["search"]["fitness"]["before"] == pytest.approx(expected)
        assert (
            status["report"]["goal"]["shortfalls"]
            == status["search"]["requirementsMissed"]
        )


def test_search_runs_in_the_background_and_ends_with_a_report(arc: Toolbox) -> None:
    assert arc.call("search_status")["state"] == "idle"
    arc.call("equip_item", {"slot": "Belt", "unique": "Headhunter"})
    keystone = arc.call("allocate_passive", {"passive": "Elemental Overload"})[
        "allocated"
    ][-1]
    before = arc.call("build_report")

    started = arc.call(
        "search_build", {**QUICK, "goal": {"require": [{"stat": "Life", "min": 1500}]}}
    )
    assert started["state"] == "running"
    assert started["searching"] == ["supports", "gear", "flasks", "jewels", "tree"]
    assert started["leftAlone"] == {
        "pinnedSlots": ["Belt"],
        "pinnedPassives": [keystone],
    }
    assert {"label": "Life", "min": 1500, "tolerance": 150} in started["goal"][
        "require"
    ]
    # The build belongs to the search until it is done.
    for name, arguments in (
        ("build_report", {}),
        ("equip_item", {"slot": "Ring 1", "unique": "Le Heup of All"}),
        ("search_build", {}),
    ):
        with pytest.raises(ToolError) as raised:
            arc.call(name, arguments)
        assert "being searched" in str(raised.value)

    status = finish(arc)
    assert status["state"] == "finished"
    assert len(status["progress"]) == 5 and status["seconds"] > 0
    search, report = status["search"], status["report"]
    assert search["fitness"]["after"] > search["fitness"]["before"]
    assert set(search["rounds"][0]) == {"supports", "gear", "flasks", "jewels", "tree"}
    assert search["leftOutAsUnmodelled"]["uniques"]["count"] > 0
    # The flasks the search put in are in use, and the report says so.
    flasks = [
        item for item in status["report"]["items"] if item["slot"].startswith("Flask")
    ]
    assert flasks and all(item["inUse"] for item in flasks)

    # The report is the build after the search, and what was pinned is still there.
    assert report == arc.call("build_report")
    assert report["offence"]["CombinedDPS"] > before["offence"]["CombinedDPS"]
    assert report["defence"]["Life"] > before["defence"]["Life"]
    worn = {item["slot"]: item for item in report["items"]}
    assert worn["Belt"]["name"] == "Headhunter, Leather Belt" and worn["Belt"]["pinned"]
    assert len(worn) >= 8 and all(item["mods"] is not None for item in worn.values())
    assert "Elemental Overload" in report["tree"]["keystones"]
    assert len(report["skills"]["main"]["gems"]) == 4
    assert report["goal"]["shortfalls"] == search["requirementsMissed"]
    assert any("gain its Modifiers" in line for line in report["unmodelled"]["items"])

    # A later search without a goal keeps the one the build has.
    again = arc.call("search_build", {**QUICK, "parts": ["supports"]})
    assert again["searching"] == ["supports"]
    assert {"label": "Life", "min": 1500, "tolerance": 150} in again["goal"]["require"]
    assert finish(arc)["state"] == "finished"


def test_report_reads_stats_pob_reports_and_stays_readable(arc: Toolbox) -> None:
    arc.call("search_build", {**QUICK, "parts": ["gear"]})
    report = finish(arc)["report"]
    assert set(report) >= {
        "build",
        "skills",
        "offence",
        "defence",
        "upkeep",
        "attributes",
        "items",
        "tree",
        "warnings",
        "unmodelled",
        "goal",
    }
    # A renamed stat would silently drop out of the report.
    checked = arc.call("get_stats", {"names": REPORT_STATS})
    assert set(checked["notReported"]) <= CONDITIONAL
    for section in ("offence", "defence", "upkeep", "attributes"):
        for name, value in report[section].items():
            assert checked["stats"][name] == pytest.approx(value, rel=1e-3, abs=0.06), (
                name
            )
    # Claude Code cuts tool results at 25,000 tokens; the report has to be read whole.
    assert len(str(report)) < 20_000


def test_goal_naming_a_stat_pob_does_not_report_starts_nothing(arc: Toolbox) -> None:
    with pytest.raises(ToolError) as raised:
        arc.call(
            "search_build", {**QUICK, "goal": {"require": [{"stat": "Lyfe", "min": 1}]}}
        )
    assert "'Lyfe'" in str(raised.value) and "get_stats" in str(raised.value)
    assert arc.call("search_status")["state"] == "idle"


def test_search_that_cannot_run_says_why(arc: Toolbox) -> None:
    # Arc does no damage over time here, so nothing could be seen to improve this goal.
    arc.call(
        "search_build",
        {**QUICK, "parts": ["tree"], "goal": {"maximize": {"TotalDotDPS": 1}}},
    )
    status = finish(arc)
    assert status["state"] == "failed"
    assert "objective is zero" in status["error"]
    # The build is as it was and can be worked on again.
    assert arc.call("build_report")["build"]["points"]["passives"].startswith("0/")


def test_builds_are_kept_side_by_side_up_to_a_limit(arc: Toolbox) -> None:
    arc.call("start_build", {**ARC, "build": "totems", "level": 50})
    builds = {entry["build"]: entry for entry in arc.call("list_builds")["builds"]}
    assert set(builds) >= {"main", "totems"}
    assert builds["totems"]["character"] == "Elementalist level 50"
    assert builds["main"]["CombinedDPS"] > 0

    # A search on one build leaves the other free, and discarding a build ends its search.
    arc.call("search_build", {**QUICK, "build": "totems"})
    assert arc.call("build_report")["build"]["name"] == "main"
    searching = {entry["build"]: entry for entry in arc.call("list_builds")["builds"]}
    assert searching["totems"] == {"build": "totems", "state": "searching"}
    assert arc.call("discard_build", {"build": "totems"})["discarded"] == "totems"
    with pytest.raises(ToolError) as raised:
        arc.call("search_status", {"build": "totems"})
    assert "no build named 'totems'" in str(raised.value)

    arc.call("start_build", {**ARC, "build": "second"})
    arc.call("start_build", {**ARC, "build": "third"})
    with pytest.raises(ToolError) as raised:
        arc.call("start_build", {**ARC, "build": "fourth"})
    assert "at most 3 builds" in str(raised.value)
    for name in ("second", "third"):
        arc.call("discard_build", {"build": name})


def gems(status: dict[str, Any]) -> list[str]:
    """The main skill's gems by name, from the report a finished search ends with."""
    return [gem.rsplit(" ", 1)[0] for gem in status["report"]["skills"]["main"]["gems"]]


def test_model_can_keep_and_rule_out_supports(arc: Toolbox) -> None:
    supports_only = {**QUICK, "parts": ["supports"], "links": 3}
    arc.call("search_build", supports_only)
    picked = gems(finish(arc))[2]

    # Ruling out what the last search linked works on the build as it stands ...
    started = arc.call(
        "search_build",
        {**supports_only, "keep_gems": ["Spell Echo"], "avoid_gems": [picked]},
    )
    assert started["ruledOut"] == {"gems": [picked]}
    assert started["leftAlone"]["keptGems"] == ["Spell Echo"]
    status = finish(arc)
    assert gems(status)[:2] == ["Arc", "Spell Echo"] and len(gems(status)) == 3
    assert picked not in gems(status)
    assert status["search"]["removedAsRuledOut"] == {"gems": [picked]}

    # ... and the build remembers it like its goal, until the lists are cleared.
    again = arc.call("search_build", supports_only)
    assert again["ruledOut"] == {"gems": [picked]}
    assert again["leftAlone"]["keptGems"] == ["Spell Echo"]
    status = finish(arc)
    assert picked not in gems(status) and "removedAsRuledOut" not in status["search"]
    cleared = arc.call(
        "search_build", {**supports_only, "keep_gems": [], "avoid_gems": []}
    )
    assert "ruledOut" not in cleared and "keptGems" not in cleared["leftAlone"]
    assert finish(arc)["state"] == "finished"
    # A build started anew has forgotten them as well.
    arc.call("start_build", ARC)
    assert "ruledOut" not in arc.call("search_build", supports_only)
    assert finish(arc)["state"] == "finished"


def test_model_can_rule_out_uniques_and_passives(arc: Toolbox) -> None:
    gear_and_tree = {**QUICK, "parts": ["gear", "tree"]}
    arc.call("search_build", gear_and_tree)
    report = finish(arc)["report"]
    title = next(
        item["name"].split(",")[0]
        for item in report["items"]
        if not item["name"].startswith("New Item")
    )
    # A one-handed unique can be worn in both hands.
    slots = [
        item["slot"] for item in report["items"] if item["name"].startswith(f"{title},")
    ]
    notable = report["tree"]["notables"][0]

    started = arc.call(
        "search_build",
        {**gear_and_tree, "avoid_uniques": [title], "avoid_passives": [notable]},
    )
    assert started["ruledOut"]["uniques"] == [title]
    assert [name.split(" (")[0] for name in started["ruledOut"]["passives"]] == [
        notable
    ]
    status = finish(arc)
    assert status["state"] == "finished"
    removed = status["search"]["removedAsRuledOut"]
    assert sorted(removed["uniques"]) == sorted(f"{slot}: {title}" for slot in slots)
    assert removed["passives"] == [notable] and set(removed) == {"uniques", "passives"}
    report = status["report"]
    assert not [
        item for item in report["items"] if item["name"].startswith(f"{title},")
    ]
    assert notable not in report["tree"]["notables"]
    assert len(report["items"]) >= 8 and len(report["tree"]["notables"]) >= 3


def test_passive_taken_on_the_way_can_be_pinned_afterwards(arc: Toolbox) -> None:
    taken = arc.call(
        "allocate_passive", {"passive": "Elemental Overload", "pin": False}
    )["allocated"]
    on_the_way, keystone = taken[0], taken[-1]
    assert on_the_way != keystone

    # It is allocated already, so there is nothing to allocate; the pin is what was asked for.
    again = arc.call("allocate_passive", {"passive": on_the_way})
    assert again == {"allocated": [], "alreadyAllocated": True, "pinned": True}
    unpinned = arc.call("allocate_passive", {"passive": keystone, "pin": False})
    assert unpinned == {"allocated": [], "alreadyAllocated": True, "pinned": False}

    started = arc.call("search_build", {**QUICK, "parts": ["supports"]})
    assert started["leftAlone"]["pinnedPassives"] == [on_the_way]
    assert finish(arc)["state"] == "finished"


def test_lists_that_cannot_be_meant_start_no_search(arc: Toolbox) -> None:
    pinned = arc.call("allocate_passive", {"passive": "Elemental Overload"})[
        "allocated"
    ][-1]
    arc.call("equip_item", {"slot": "Belt", "unique": "Headhunter"})
    mistakes: list[tuple[dict[str, Any], str]] = [
        # Names Path of Building does not have; a skill gem is not a support either.
        ({"keep_gems": ["Barage Suport"]}, "these are none"),
        ({"avoid_gems": ["Arc"]}, "these are none"),
        ({"avoid_uniques": ["Hedhunter"]}, "these are none"),
        ({"avoid_passives": ["No Such Notable"]}, "find_passives"),
        ({"avoid_passives": [1]}, "find_passives"),
        # A support that exists but is not linked cannot be kept.
        ({"keep_gems": ["Faster Casting"]}, "set_skills"),
        # Contradictions: kept and avoided, pinned and avoided.
        ({"keep_gems": ["Spell Echo"], "avoid_gems": ["Spell Echo"]}, "at once"),
        ({"avoid_passives": ["Elemental Overload"]}, "pinned"),
        ({"avoid_passives": [pinned]}, "pinned"),
        ({"avoid_uniques": ["Headhunter"]}, "pinned"),
    ]
    for arguments, expected in mistakes:
        with pytest.raises(ToolError) as raised:
            arc.call("search_build", {**QUICK, **arguments})
        message = str(raised.value)
        assert expected in message and next(iter(arguments)) in message, arguments
        assert arc.call("search_status")["state"] == "idle"

    # None of it was remembered.
    started = arc.call("search_build", {**QUICK, "parts": ["supports"]})
    assert "ruledOut" not in started and "keptGems" not in started["leftAlone"]
    assert finish(arc)["state"] == "finished"


def test_pinned_jewel_keeps_the_item_whose_socket_holds_it(arc: Toolbox) -> None:
    # The belt is not pinned, the abyss jewel in it is. Replacing the belt would take the socket,
    # and the jewel with it, so the gear search leaves the belt alone.
    belt = arc.call(
        "equip_item", {"slot": "Belt", "unique": "Darkness Enthroned", "pin": False}
    )["item"]
    jewel = "Rarity: RARE\nTest Eye\nSearching Eye Jewel\n+40 to maximum Life"
    pinned = arc.call("equip_item", {"slot": "Belt Abyssal Socket 1", "raw": jewel})
    assert pinned["pinned"] is True

    arc.call("search_build", {**QUICK, "parts": ["gear", "flasks", "jewels"]})
    assert finish(arc)["state"] == "finished"

    slots = {slot["slot"]: slot for slot in arc.call("list_slots")["equipment"]}
    assert slots["Belt"]["item"] == belt and "pinned" not in slots["Belt"]
    assert slots["Belt Abyssal Socket 1"]["item"] == "Test Eye, Searching Eye Jewel"
    # The other socket of the belt was the jewel search's to fill.
    assert slots["Belt Abyssal Socket 2"]["item"] is not None

    # Keeping the belt and avoiding it cannot both be asked for.
    with pytest.raises(ToolError) as raised:
        arc.call("search_build", {**QUICK, "avoid_uniques": ["Darkness Enthroned"]})
    assert "pinned" in str(raised.value)


def test_pinned_magic_flask_is_no_obstacle_to_a_search(arc: Toolbox) -> None:
    # A magic item has no title of its own; checking what is avoided must not need one.
    arc.call(
        "equip_item",
        {
            "slot": "Flask 1",
            "raw": "Rarity: MAGIC\nGranite Flask",
            "flask_in_use": True,
        },
    )
    started = arc.call(
        "search_build",
        {**QUICK, "parts": ["supports"], "avoid_uniques": ["Headhunter"]},
    )
    assert started["state"] == "running" and started["leftAlone"]["pinnedSlots"] == [
        "Flask 1"
    ]
    assert finish(arc)["state"] == "finished"
