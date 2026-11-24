import json
from pathlib import Path

import mcp.types as types
from mcp import ClientSession

from pob_ai.engine import Engine
from .conftest import ARC
from .test_mcp_server import answer, converse


def test_background_matrix_replaces_imported_pins_and_exports_the_winner(
    repo_root: Path, tmp_path: Path, engine: Engine
) -> None:
    async def conversation(
        session: ClientSession, initialized: types.InitializeResult
    ) -> None:
        assert initialized.instructions and len(initialized.instructions) < 4096
        assert not (await session.call_tool("start_build", ARC)).isError
        assert not (
            await session.call_tool(
                "equip_item", {"slot": "Helmet", "unique": "Goldrim"}
            )
        ).isError
        started = answer(
            await session.call_tool(
                "run_ascendancy_matrix",
                {
                    "ascendancies": ["Assassin", "Elementalist"],
                    "finalists": 2,
                    "include_in_finals": ["Elementalist"],
                    "core_items": {"Flask 2": {"remove": True}},
                    "combat_config": {"buffDiamondShrine": True},
                    "parts": ["supports"],
                    "links": 1,
                    "rounds": 1,
                },
            )
        )
        assert started["state"] == "running"
        status = answer(await session.call_tool("search_status", {"wait_seconds": 50}))
        assert status["state"] == "finished", status
        result = status["matrix"]
        assert set(result["finalists"]) == {"Assassin", "Elementalist"}
        summary = json.loads(Path(result["summaryFile"]).read_text(encoding="utf-8"))
        assert all(r["startPoints"]["used"] == 0 for r in summary["candidates"])
        engine.import_code(Path(result["codeFiles"][result["winner"]]).read_text())
        assert engine.evaluate(["CritChance"])["stats"]["CritChance"] == 100
        assert engine.summary()["ascendClassName"] == result[
            "winner"
        ] and "item" not in engine.get_item("Helmet")
        continued = answer(
            await session.call_tool(
                "search_build", {"parts": ["supports"], "links": 1, "rounds": 1}
            )
        )
        assert continued["leftAlone"]["pinnedSlots"] == ["Flask 2"]
        assert (
            answer(await session.call_tool("search_status", {"wait_seconds": 50}))[
                "state"
            ]
            == "finished"
        )

    converse(repo_root, tmp_path, conversation)
