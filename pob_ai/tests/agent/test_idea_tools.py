"""Idea trials through the public tools, including reimport and failed jobs."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest
from mcp import ClientSession, types

from pob_ai.agent import Toolbox, ToolError, create_toolbox
from pob_ai.engine import Engine
from pob_ai.validate import damage, damage_stat, describe

from .conftest import ARC
from .test_mcp_server import answer, converse
from .test_search_tools import finish

_SEARCH = {"parts": ["supports"], "rounds": 1, "effort": "quick", "links": 2}
_IDEA = {
    "name": "Natural Hierarchy with Conductivity",
    "items": {
        "Amulet": {"unique": "Natural Hierarchy"},
        "Flask 1": {"craft": {"base": "Bismuth Flask"}},
    },
    "skills": [{"label": "curse", "gems": [{"name": "Conductivity", "level": 1}]}],
}


def test_idea_trial_over_mcp_exports_both_measured_builds(
    repo_root: Path, tmp_path: Path, engine: Engine
) -> None:
    async def conversation(session: ClientSession, _: types.InitializeResult) -> Any:
        async def call(tool: str, args: dict[str, Any]) -> dict[str, Any]:
            response = await session.call_tool(tool, args)
            assert not response.isError, answer(response)
            return answer(response)

        await call("start_build", {**ARC, "custom_mods": "100% increased Spell Damage"})
        await call("equip_item", {"slot": "Belt", "unique": "Headhunter"})
        started = await call(
            "try_idea",
            {
                **_SEARCH,
                "idea": _IDEA,
                "keep_gems": ["Spell Echo"],
                "goal": {"require": [{"stat": "Life", "min": 9000}]},
            },
        )
        assert started["state"] == "running" and started["idea"] == _IDEA["name"]
        assert started["leftAlone"]["pinnedSlots"] == ["Belt"]
        for _poll in range(10):
            status = await call("search_status", {"wait_seconds": 30})
            if status["state"] != "running":
                break
        assert status["state"] == "finished", status
        assert {line.split(":")[0] for line in status["progress"]} == {
            "without",
            "with",
        }
        trial = status["trial"]
        # Polling a completed job returns the original pair of files.
        assert (await call("search_status", {}))["trial"] == trial
        assert len(list(tmp_path.iterdir())) == 1
        report = await call("build_report", {})
        pinned = {row["slot"] for row in report["items"] if row.get("pinned")}
        assert pinned == {"Amulet", "Flask 1", "Belt"}
        assert any(g.get("label") == "curse" for g in report["skills"]["others"])
        # A later search inherits the new pins along with the goal and steering.
        later = await call("search_build", _SEARCH)
        assert later["leftAlone"]["pinnedSlots"] == sorted(pinned)
        assert later["leftAlone"]["keptGems"] == ["Spell Echo"]
        assert later["goal"] == started["goal"]
        assert (await call("search_status", {"wait_seconds": 50}))[
            "state"
        ] == "finished"
        return trial

    trial = converse(repo_root, tmp_path, conversation)
    assert trial["lines"]["Amulet"] and trial["unexplained"]["Flask 1"]
    assert all(
        "share" in line and line["index"] >= 1 for line in trial["lines"]["Amulet"]
    )
    for side in ("without", "withIdea"):
        result = trial[side]
        path = Path(result["codeFile"])
        assert path.is_absolute() and path.is_relative_to(tmp_path)
        engine.import_code(path.read_text(encoding="utf-8"))
        profile = describe(engine)
        assert result["damageStat"] == damage_stat(profile["stats"])
        assert result["unmodelled"]["items"] == profile["unmodelled"]["items"]
        assert result["asConfigured"]["damage"] == pytest.approx(damage(profile))
        assert result["asConfigured"]["damage"] > result["nothingAssumed"]["damage"]
        for basis in ("nothingAssumed", "afterBeingHit", "flasksNotInUse"):
            if basis in profile["circumstances"]:
                assert result[basis]["damage"] == pytest.approx(damage(profile, basis))
                assert result[basis]["TotalEHP"] == pytest.approx(
                    profile["circumstances"][basis]["TotalEHP"]
                )
            else:
                assert basis not in result
        items = {s["name"]: s.get("item", {}).get("title") for s in engine.item_slots()}
        assert items["Belt"] == "Headhunter"
        assert (items["Amulet"] == "Natural Hierarchy") == (side == "withIdea")
        groups = engine.get_skills()["groups"]
        assert any(g.get("label") == "curse" for g in groups) == (side == "withIdea")
        assert result["requirementsMissed"]["Life"] > 0
        if side == "withIdea":
            assert result["requirementsMissedWithoutFlasks"]["FireResist"] > result[
                "requirementsMissed"
            ].get("FireResist", 0)
        else:
            assert "requirementsMissedWithoutFlasks" not in result
        assert result["passes"] == (
            not any(f["weight"] == "error" for f in result["findings"])
        )


def test_failed_trial_restores_the_live_build_and_its_settings(arc: Toolbox) -> None:
    arc.call("equip_item", {"slot": "Amulet", "unique": "Karui Ward"})
    before = arc.call("build_report")
    started = arc.call(
        "try_idea",
        {
            **_SEARCH,
            "keep_gems": ["Spell Echo"],
            "goal": {"require": [{"stat": "Life", "min": 9000}]},
            "idea": {**_IDEA, "skills": [{"gems": [{"name": "nonexistent-test-gem"}]}]},
        },
    )
    assert started["pinsToReplaceWithIdea"] == ["Amulet"]
    assert started["leftAlone"]["pinnedSlots"] == []
    failure = finish(arc)
    assert failure["state"] == "failed" and "unknown_gem" in failure["error"]
    assert arc.call("build_report") == before
    started = arc.call("search_build", _SEARCH)
    assert started["leftAlone"] == {"pinnedSlots": ["Amulet"], "pinnedPassives": []}
    assert all(rule.get("min") != 9000 for rule in started["goal"]["require"])
    assert finish(arc)["state"] == "finished"


def test_export_failure_restores_the_starting_build(tmp_path: Path) -> None:
    occupied = tmp_path / "exports"
    occupied.write_text("already a file", encoding="utf-8")
    with create_toolbox(out_dir=occupied) as box:
        box.call("start_build", ARC)
        before = box.call("build_report")
        box.call("try_idea", {**_SEARCH, "idea": _IDEA})
        failed = finish(box)
        assert failed["state"] == "failed" and "could not export" in failed["error"]
        assert box.call("build_report") == before
    assert list(tmp_path.iterdir()) == [occupied]
    assert occupied.read_text(encoding="utf-8") == "already a file"


def test_concurrent_starts_share_one_job_slot(arc: Toolbox) -> None:
    ready = Barrier(2)

    def start(tool: str) -> str:
        options = dict(_SEARCH)
        if tool == "try_idea":
            options["idea"] = _IDEA
        ready.wait(timeout=10)
        try:
            return str(arc.call(tool, options)["state"])
        except ToolError as error:
            return str(error)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(start, ("search_build", "try_idea")))
    assert results.count("running") == 1
    assert any("being searched" in result for result in results)
    assert finish(arc)["state"] == "finished"


@pytest.mark.parametrize(
    "idea",
    [
        {"name": "empty", "items": {}, "skills": []},
        {
            "name": "ambiguous item",
            "items": {"Amulet": {"unique": "Karui Ward", "raw": "x"}},
        },
    ],
)
def test_invalid_idea_is_rejected_before_a_job_starts(
    arc: Toolbox, idea: dict[str, Any]
) -> None:
    with pytest.raises(ToolError, match="try_idea: invalid"):
        arc.call("try_idea", {"idea": idea})
    assert arc.call("search_status")["state"] == "idle"
