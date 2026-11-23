"""Reading a build, testing a change without making it, and handing the build over."""

from __future__ import annotations

from pathlib import Path

import pytest

from pob_ai.agent import Toolbox, ToolError
from pob_ai.engine import Engine


def test_stats_are_read_by_name_or_found_by_part_of_it(arc: Toolbox) -> None:
    named = arc.call("get_stats", {"names": ["Life", "CombinedDPS", "NoSuchStat"]})
    assert set(named["stats"]) == {"Life", "CombinedDPS"}
    assert named["notReported"] == ["NoSuchStat"]

    found = arc.call("get_stats", {"query": "suppression"})
    assert found["total"] == len(found["stats"]) >= 2
    assert all("suppression" in name.lower() for name in found["stats"])
    for arguments in ({}, {"names": ["Life"], "query": "Life"}):
        with pytest.raises(ToolError):
            arc.call("get_stats", arguments)


def test_compare_predicts_what_really_making_the_change_gives(arc: Toolbox) -> None:
    stats = ["CombinedDPS", "Life", "Mana", "ManaPerSecondCost"]
    answer = arc.call(
        "compare",
        {
            "stats": stats,
            "changes": [
                {"label": "overload", "add_passives": ["Elemental Overload"]},
                {
                    "label": "penetration",
                    "gem": {"index": 3, "name": "Lightning Penetration"},
                },
                {"label": "no echo", "gem": {"index": 2, "name": None}},
                {"label": "belt", "item": {"slot": "Belt", "unique": "Headhunter"}},
                {"label": "typo", "add_passives": ["Elemental Overlord"]},
                {
                    "label": "timeless",
                    "item": {"slot": "Belt", "unique": "Lethal Pride"},
                },
                {},
            ],
        },
    )
    assert answer["asItIs"]["stats"] == {
        name: pytest.approx(value, rel=1e-3, abs=0.06)
        for name, value in arc.call("get_stats", {"names": stats})["stats"].items()
    }
    changes = {entry["change"]: entry for entry in answer["changes"]}
    # A change the engine refuses is reported in its place; the others are still judged.
    assert "find_passives" in changes["typo"]["refused"]
    assert "refused" in changes["timeless"] and "refused" in changes["change 7"]
    assert (
        changes["penetration"]["stats"]["CombinedDPS"]
        > answer["asItIs"]["stats"]["CombinedDPS"]
    )
    assert (
        changes["no echo"]["stats"]["ManaPerSecondCost"]
        < answer["asItIs"]["stats"]["ManaPerSecondCost"]
    )

    # Nothing was changed by asking, and each prediction is what really happens.
    assert arc.call("build_report")["tree"]["keystones"] == []
    arc.call("allocate_passive", {"passive": "Elemental Overload"})
    real = arc.call("get_stats", {"names": stats})["stats"]
    assert changes["overload"]["stats"] == {
        name: pytest.approx(value, rel=1e-3, abs=0.06) for name, value in real.items()
    }


def test_compare_judges_against_the_goal_once_the_build_has_one(arc: Toolbox) -> None:
    changes = [{"label": "belt", "item": {"slot": "Belt", "unique": "Headhunter"}}]
    assert "fitness" not in arc.call("compare", {"changes": changes})["asItIs"]
    arc.call(
        "search_build",
        {
            "parts": ["supports"],
            "links": 2,
            "rounds": 1,
            "goal": {"require": [{"stat": "Life", "min": 5000}]},
        },
    )
    while arc.call("search_status", {"wait_seconds": 30})["state"] == "running":
        pass
    answer = arc.call("compare", {"changes": changes})
    assert answer["asItIs"]["requirementsMissed"]["Life"] > 0
    belt = answer["changes"][0]
    assert belt["fitness"] > answer["asItIs"]["fitness"]
    assert (
        belt["requirementsMissed"]["Life"]
        < answer["asItIs"]["requirementsMissed"]["Life"]
    )


def test_export_writes_a_share_code_that_opens_as_the_same_build(
    arc: Toolbox, shared_engine: Engine
) -> None:
    arc.call("equip_item", {"slot": "Belt", "unique": "Headhunter"})
    arc.call("allocate_passive", {"passive": "Elemental Overload"})
    stats = arc.call("get_stats", {"names": ["Life", "CombinedDPS", "Mana"]})["stats"]

    exported = arc.call("export_build", {"file_name": "arc-test_1"})
    code_file, xml_file = Path(exported["codeFile"]), Path(exported["xmlFile"])
    assert code_file.name == "arc-test_1.txt" and xml_file.name == "arc-test_1.xml"
    code = code_file.read_text(encoding="utf-8")
    assert len(code) == exported["codeLength"] > 1000 and "code" not in exported
    assert xml_file.read_text(encoding="utf-8").startswith("<?xml")

    # Another engine reads the code as the same character.
    shared_engine.import_code(code)
    assert shared_engine.evaluate(["Life", "CombinedDPS", "Mana"])["stats"] == stats

    with_code = arc.call("export_build", {"include_code": True})
    assert with_code["code"] == code and Path(with_code["codeFile"]).name == "main.txt"
    # A file name cannot leave the output folder.
    for name in ("../escape", "a/b", "", "name with spaces"):
        with pytest.raises(ToolError):
            arc.call("export_build", {"file_name": name})
