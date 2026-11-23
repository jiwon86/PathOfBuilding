"""What the tool modules share: the context they work in and small schema helpers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from pob_ai.ladder import Corpus, PoeNinja

from ..builds import BuildSession, BuildSessions
from ..gamedata import GameData

BUILD_PROPERTY: dict[str, Any] = {
    "type": "string",
    "description": (
        "Name of the build to act on. Default 'main'; other names keep several builds side by side."
    ),
}


PASSIVE_PROPERTY: dict[str, Any] = {
    "description": "A passive's id, or the exact name of a keystone or notable.",
    "anyOf": [{"type": "integer"}, {"type": "string"}],
}


def schema(
    properties: Mapping[str, Any], required: Sequence[str] = ()
) -> dict[str, Any]:
    """An object schema that takes exactly the listed properties."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": dict(properties),
        "required": list(required),
    }


@dataclass(frozen=True)
class Context:
    """What every tool works with."""

    data: GameData
    sessions: BuildSessions
    #: Where exported builds are written.
    out_dir: Path
    #: The real characters builds are set next to, and where further ones are downloaded from.
    corpus: Corpus
    ninja: PoeNinja

    def session(self, arguments: Mapping[str, Any]) -> BuildSession:
        """The build a call is about; it must not be in the middle of a search."""
        session = self.sessions.get(arguments.get("build", "main"))
        session.require_idle()
        return session
