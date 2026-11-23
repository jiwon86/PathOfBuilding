"""The MCP server, reached the way a client reaches it: as a child process over stdio."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable, TypeVar

import mcp.types as types
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from pob_ai.agent import INSTRUCTIONS

from .conftest import ARC

Result = TypeVar("Result")


def converse(
    repo_root: Path,
    out_dir: Path,
    conversation: Callable[[ClientSession, types.InitializeResult], Awaitable[Result]],
) -> Result:
    """Start the server as `.mcp.json` does, hold one session with it, and shut it down."""

    async def main() -> Result:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "pob_ai.agent"],
            cwd=str(repo_root),
            env={**os.environ, "POB_AI_OUT": str(out_dir)},
        )
        async with stdio_client(parameters) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                return await conversation(session, await session.initialize())

    return asyncio.run(main())


def answer(result: types.CallToolResult) -> Any:
    """What a tool answered: the parsed JSON, or the error text."""
    (content,) = result.content
    assert isinstance(content, types.TextContent)
    return content.text if result.isError else json.loads(content.text)


def test_server_introduces_itself_with_instructions_tools_and_a_prompt(
    repo_root: Path, tmp_path: Path
) -> None:
    async def conversation(
        session: ClientSession, initialized: types.InitializeResult
    ) -> None:
        assert initialized.serverInfo.name == "pob-ai"
        assert initialized.instructions == INSTRUCTIONS

        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert len(tools) >= 20
        assert tools["start_build"].inputSchema["required"] == [
            "class_name",
            "ascendancy",
            "level",
            "main_skill",
        ]
        read_only = {
            name
            for name, tool in tools.items()
            if tool.annotations and tool.annotations.readOnlyHint
        }
        assert {"find_gems", "build_report", "search_status", "compare"} <= read_only
        assert (
            not {"start_build", "equip_item", "search_build", "export_build"}
            & read_only
        )

        (prompt,) = (await session.list_prompts()).prompts
        assert prompt.name == "design_build"
        asked = await session.get_prompt(
            "design_build", {"request": "a tanky Arc witch"}
        )
        (message,) = asked.messages
        assert isinstance(message.content, types.TextContent)
        assert "a tanky Arc witch" in message.content.text

    converse(repo_root, tmp_path, conversation)


def test_build_is_set_up_inspected_and_exported_over_the_protocol(
    repo_root: Path, tmp_path: Path
) -> None:
    async def conversation(
        session: ClientSession, initialized: types.InitializeResult
    ) -> None:
        classes = answer(await session.call_tool("list_classes", {}))
        assert classes["treeVersion"].startswith("3_")

        # Mistakes come back as error results a model can read, not as broken connections.
        unknown_build = await session.call_tool("build_report", {})
        assert unknown_build.isError and "start_build" in answer(unknown_build)
        bad_arguments = await session.call_tool("find_gems", {"limit": 500})
        assert bad_arguments.isError and "500" in answer(bad_arguments)

        overview = answer(await session.call_tool("start_build", ARC))
        assert overview["mainSkill"] == "Arc" and overview["stats"]["CombinedDPS"] > 0
        belt = answer(
            await session.call_tool(
                "equip_item", {"slot": "Belt", "unique": "Headhunter"}
            )
        )
        assert belt["pinned"] is True

        report = answer(await session.call_tool("build_report", {}))
        assert report["items"][0]["name"] == "Headhunter, Leather Belt"
        assert report["offence"]["CombinedDPS"] == overview["stats"]["CombinedDPS"]

        exported = answer(
            await session.call_tool("export_build", {"file_name": "over-mcp"})
        )
        assert Path(exported["codeFile"]) == tmp_path / "over-mcp.txt"
        assert (tmp_path / "over-mcp.txt").stat().st_size == exported["codeLength"]

    converse(repo_root, tmp_path, conversation)
