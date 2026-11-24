"""Tools as a model sees them: a name, a description, a JSON schema, and a function behind it.

The toolbox knows nothing about how a model is reached. An adapter (the MCP server, or a loop over a
model API) lists the tools and passes calls on; this is where arguments are checked and where failures
become messages a model can act on.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

import jsonschema

from pob_ai.diagnose import DiagnoseError
from pob_ai.discover import DiscoverError
from pob_ai.engine import EngineCommandError, EngineError, EngineStartupError
from pob_ai.companion import CompanionError
from pob_ai.improve import ImproveError
from pob_ai.search import SearchError
from pob_ai.ladder import LadderError


class ToolError(Exception):
    """A call that could not be carried out; the message tells the caller what to change."""


@dataclass(frozen=True)
class Tool:
    """One tool. ``handler`` takes the arguments (already checked against ``input_schema``)."""

    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[dict[str, Any]], dict[str, Any]]
    #: True when the tool only reads: it changes no build and starts nothing.
    read_only: bool = False


class Toolbox:
    """A set of tools and whatever has to be released when they are no longer needed."""

    def __init__(
        self, tools: Sequence[Tool], close: Callable[[], None] = lambda: None
    ) -> None:
        names = [tool.name for tool in tools]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"tools defined twice: {duplicates}")
        self._tools = {tool.name: tool for tool in tools}
        self._close = close

    @property
    def tools(self) -> list[Tool]:
        return list(self._tools.values())

    def call(
        self, name: str, arguments: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        """Run a tool. Raises ``ToolError`` for anything the caller can put right."""
        tool = self._tools.get(name)
        if tool is None:
            raise ToolError(
                f"there is no tool named '{name}'; the tools are {sorted(self._tools)}"
            )
        checked = dict(arguments or {})
        try:
            jsonschema.validate(checked, tool.input_schema)
        except jsonschema.ValidationError as error:
            where = "/".join(str(part) for part in error.absolute_path) or "arguments"
            raise ToolError(f"{name}: invalid {where}: {error.message}") from None
        try:
            return tool.handler(checked)
        except EngineCommandError as error:
            # Path of Building refused the request; its message says why and the build is unchanged.
            detail = f" {error.details}" if error.details else ""
            raise ToolError(f"{name}: {error.code}: {error.message}{detail}") from error
        except (
            CompanionError,
            DiagnoseError,
            DiscoverError,
            ImproveError,
            SearchError,
            LadderError,
        ) as error:
            raise ToolError(f"{name}: {error}") from error
        except EngineError as error:
            if name == "load_build":
                raise ToolError(
                    f"{name}: the import engine failed ({error})"
                ) from error
            if isinstance(error, EngineStartupError):
                raise ToolError(
                    f"{name}: could not start a PoB worker ({error})"
                ) from error
            # The engine process died or stopped answering; the build it held is gone.
            raise ToolError(
                f"{name}: the engine failed and its build is lost ({error}); start the build again"
            ) from error

    def close(self) -> None:
        self._close()

    def __enter__(self) -> "Toolbox":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
