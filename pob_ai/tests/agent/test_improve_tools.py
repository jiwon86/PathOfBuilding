from pathlib import Path
from xml.etree import ElementTree as ET

import mcp.types as types
import pytest
from mcp import ClientSession

from pob_ai.agent import Toolbox, create_toolbox
from pob_ai.engine import Engine

from .conftest import ARC
from .test_mcp_server import answer, converse
from .test_search_tools import finish


def test_load_upgrade_poll_and_import_both_codes_over_stdio(
    repo_root: Path, tmp_path: Path, witch: Engine
) -> None:
    witch.set_config(custom_mods="+200 to all Attributes")
    witch.set_skills(
        [
            {
                "slot": "Boots",
                "includeInFullDPS": True,
                "gems": [{"name": "Summon Raging Spirit", "count": 5}],
            },
            {"gems": [{"name": "Flameblast"}]},
        ]
    )
    xml = ET.fromstring(witch.save_xml())
    staged = xml.find(".//Gem[@nameSpec='Flameblast']")
    assert staged is not None
    staged.set("skillStageCount", "7")

    async def conversation(session: ClientSession, _: types.InitializeResult) -> None:
        loaded = answer(
            await session.call_tool(
                "load_build", {"xml": ET.tostring(xml, encoding="unicode")}
            )
        )
        assert loaded["mainSkill"] == "Summon Raging Spirit"
        started = answer(
            await session.call_tool(
                "improve_build",
                {"scope": "surgical", "parts": ["supports"], "links": 2},
            )
        )
        assert (
            started["state"] == "running"
            and started["honest"]
            and "FullDPS" in started["goal"]["maximize"]
        )
        for _attempt in range(4):
            status = answer(
                await session.call_tool("search_status", {"wait_seconds": 30})
            )
            if status["state"] != "running":
                break
        assert status["state"] == "finished", status
        result = status["improvement"]
        assert result["improved"] and result["changes"]["supports"]["added"]
        assert "trial" not in status
        current = answer(await session.call_tool("build_report", {}))
        assert len(current["skills"]["main"]["gems"]) == 2
        paths = [Path(result[k]["codeFile"]) for k in ("before", "after")]
        assert paths[0].parent == paths[1].parent and paths[0].parent.parent == tmp_path
        assert sorted(p.name for p in paths[0].parent.iterdir()) == [
            "after.txt",
            "before.txt",
        ]
        for key, path in zip(("before", "after"), paths, strict=True):
            witch.import_code(path.read_text(encoding="ascii"))
            assert witch.evaluate(["FullDPS"])["stats"]["FullDPS"] == pytest.approx(
                result[key]["asConfigured"]["damage"]
            )
            assert (
                ET.fromstring(witch.save_xml()).find(
                    ".//Gem[@nameSpec='Flameblast'][@skillStageCount='7']"
                )
                is not None
            )

    converse(repo_root, tmp_path, conversation)


def test_partial_upgrade_goal_keeps_the_imported_damage_mechanic(
    toolbox: Toolbox, witch: Engine
) -> None:
    witch.equip("Body Armour", unique="Doryani's Prototype")
    toolbox.call("load_build", {"code": witch.export_code()})
    started = toolbox.call(
        "improve_build",
        {
            "scope": "surgical",
            "parts": ["supports"],
            "links": 2,
            "goal": {"defence_weight": 0.7},
        },
    )
    requirements = {r["label"] for r in started["goal"]["require"]}
    assert started["goal"]["maximize"]["TotalEHP"] == pytest.approx(0.35)
    assert started["goal"]["max_hit_weight"] == pytest.approx(0.35)
    assert (
        "LightningMaximumHitTaken" in requirements
        and "LightningResist" not in requirements
    )
    assert finish(toolbox)["state"] == "finished"


def test_unpublishable_upgrade_restores_the_running_session_and_steering(
    tmp_path: Path,
) -> None:
    path = tmp_path / "exports"
    path.write_text("occupied", encoding="utf-8")
    with create_toolbox(out_dir=path) as box:
        box.call("start_build", ARC)
        before = box.call("build_report")
        box.call(
            "improve_build",
            {
                "scope": "surgical",
                "parts": ["supports"],
                "links": 3,
                "keep_gems": ["Spell Echo"],
                "goal": {"require": [{"stat": "Life", "min": 9000}]},
            },
        )
        failure = finish(box)
        assert (
            failure["state"] == "failed" and "could not export both" in failure["error"]
        )
        assert box.call("build_report") == before
        started = box.call(
            "search_build", {"parts": ["supports"], "rounds": 1, "links": 2}
        )
        assert "keptGems" not in started["leftAlone"]
        assert all(row["min"] != 9000 for row in started["goal"]["require"])
        assert finish(box)["state"] == "finished"
    assert list(tmp_path.iterdir()) == [path] and path.read_text() == "occupied"
