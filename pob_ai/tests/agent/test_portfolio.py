from pathlib import Path

import mcp.types as types
from mcp import ClientSession

from pob_ai.engine import Engine

from .conftest import ARC
from .test_mcp_server import answer, converse


def test_portfolio_over_stdio_publishes_importable_finalists_and_keeps_winner(
    repo_root: Path, tmp_path: Path, engine: Engine
) -> None:
    async def conversation(
        session: ClientSession, initialized: types.InitializeResult
    ) -> None:
        assert initialized.instructions and len(initialized.instructions) <= 4096
        assert all(
            len(t.description or "") <= 4096 for t in (await session.list_tools()).tools
        )
        answer(await session.call_tool("start_build", {**ARC, "level": 90}))
        started = answer(
            await session.call_tool(
                "run_portfolio",
                {
                    "archetypes": [
                        {"name": "Seed"},
                        {
                            "name": "Life",
                            "items": {"Amulet": {"unique": "Bloodgrip"}},
                            "passives": ["Heart and Soul"],
                        },
                    ],
                    "finalists": 2,
                    "parts": ["supports"],
                    "links": 2,
                    "rounds": 1,
                    "goal": {"maximize": {"Life": 1}},
                },
            )
        )
        assert (
            isinstance(started, dict)
            and started["state"] == "running"
            and started["honest"]
        ), started
        status = answer(await session.call_tool("search_status", {"wait_seconds": 50}))
        assert status["state"] == "finished", status
        result = status["portfolio"]
        assert result["winner"] == "Life" and result["finalists"] == ["Life", "Seed"]
        for candidate in result["candidates"]:
            for stage in ("scout", "final"):
                assert {
                    "fitness",
                    "passes",
                    "asConfigured",
                    "nothingAssumed",
                    "afterBeingHit",
                    "flasksNotInUse",
                    "findings",
                } <= candidate[stage].keys()
            code = Path(result["codeFiles"][candidate["name"]])
            assert code.parent.parent == tmp_path and code.parent.name.startswith(
                "portfolio-"
            )
            engine.import_code(code.read_text(encoding="utf-8"))
            assert ("item" in engine.get_item("Amulet")) == (
                candidate["name"] == result["winner"]
            )
        continued = answer(
            await session.call_tool(
                "search_build", {"parts": ["supports"], "links": 2, "rounds": 1}
            )
        )
        assert (
            continued["goal"] == started["goal"]
            and "Amulet" in continued["leftAlone"]["pinnedSlots"]
        )
        assert continued["leftAlone"]["pinnedPassives"]
        assert (
            answer(await session.call_tool("search_status", {"wait_seconds": 50}))[
                "state"
            ]
            == "finished"
        )

    converse(repo_root, tmp_path, conversation)
