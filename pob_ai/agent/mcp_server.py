"""The toolbox as an MCP server over stdio, for Claude Code, the Claude desktop app and other clients.

The server adds nothing of its own: it lists the toolbox's tools, passes calls on, and gives the
model the instructions. Tool calls run in worker threads, because a call into the engine blocks and
the connection has to stay responsive meanwhile.
"""

from __future__ import annotations

import json
import logging
import math
import sys
from typing import Any

import anyio
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .instructions import DESIGN_PROMPT, INSTRUCTIONS
from .report import rounded
from .toolbox import Toolbox
from .tools import create_toolbox

SERVER_NAME = "pob-ai"
_DESIGN = "design_build"


def _json_value(value: Any) -> Any:
    """Use the report's text labels for non-finite numbers and preserve finite precision."""
    if isinstance(value, float) and not math.isfinite(value):
        return rounded(value)
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def build_server(toolbox: Toolbox) -> Server:
    """An MCP server that serves ``toolbox``."""
    server: Server = Server(SERVER_NAME, instructions=INSTRUCTIONS)

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [
            types.Tool(
                name=tool.name,
                description=tool.description,
                inputSchema=tool.input_schema,
                annotations=types.ToolAnnotations(readOnlyHint=tool.read_only),
            )
            for tool in toolbox.tools
        ]

    @server.call_tool()
    async def call_tool(
        name: str, arguments: dict[str, Any]
    ) -> list[types.TextContent]:
        # A ToolError raised here reaches the model as an error result carrying its message.
        result = await anyio.to_thread.run_sync(toolbox.call, name, arguments)
        # Compact: a model reads it as well as indented JSON, at two thirds of the length.
        text = json.dumps(_json_value(result), ensure_ascii=False, allow_nan=False)
        return [types.TextContent(type="text", text=text)]

    @server.list_prompts()
    async def list_prompts() -> list[types.Prompt]:
        return [
            types.Prompt(
                name=_DESIGN,
                description="Design a Path of Exile build for a request, from idea to share code.",
                arguments=[
                    types.PromptArgument(
                        name="request",
                        description="What the build should be: a skill, a class, a playstyle, limits.",
                        required=True,
                    )
                ],
            )
        ]

    @server.get_prompt()
    async def get_prompt(
        name: str, arguments: dict[str, str] | None
    ) -> types.GetPromptResult:
        if name != _DESIGN:
            raise ValueError(f"there is no prompt named '{name}'")
        request = (arguments or {}).get("request", "").strip()
        if not request:
            raise ValueError("the design_build prompt needs a `request`")
        return types.GetPromptResult(
            messages=[
                types.PromptMessage(
                    role="user",
                    content=types.TextContent(
                        type="text", text=DESIGN_PROMPT.format(request=request)
                    ),
                )
            ]
        )

    return server


async def serve(toolbox: Toolbox) -> None:
    """Serve ``toolbox`` on this process's stdin and stdout until the client disconnects."""
    server = build_server(toolbox)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream, write_stream, server.create_initialization_options()
        )


def main() -> None:
    # stdout carries the protocol; everything else goes to stderr.
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    with create_toolbox() as toolbox:
        anyio.run(serve, toolbox)


if __name__ == "__main__":
    main()
