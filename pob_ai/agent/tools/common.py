"""What the tool modules share: the context they work in and small schema helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from pob_ai.games import GameId
from pob_ai.ladder import Corpus, PoeNinja

from ..builds import BuildSession, BuildSessions
from ..gamedata import GameData

BUILD_PROPERTY: dict[str, Any] = {
    "type": "string",
    "description": (
        "Name of the build to act on. Default 'main'; other names keep several builds side by side."
    ),
}

GAME_PROPERTY: dict[str, Any] = {
    "type": "string",
    "enum": ["poe1", "poe2"],
    "description": "Target game edition: 'poe1' (default) or 'poe2'.",
}


ALT_VARIANTS_PROPERTY = {
    "type": "array",
    "items": {"type": "string", "minLength": 1},
    "maxItems": 5,
    "description": "Alternate variant names in PoB slot order, after the primary variant.",
}


PASSIVE_PROPERTY: dict[str, Any] = {
    "description": "A passive's id, or the exact name of a keystone or notable.",
    "type": ["integer", "string"],
}


def schema(
    properties: Mapping[str, Any], required: Sequence[str] = ()
) -> dict[str, Any]:
    """An object schema that takes exactly the listed properties."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": dict(properties),
        **({"required": list(required)} if required else {}),
    }


_GEM_NAME = {"type": "string", "minLength": 1}
_GEM_LEVEL = {"type": "integer", "minimum": 1}
_GEM = schema(
    {
        "name": _GEM_NAME,
        "level": _GEM_LEVEL,
        "quality": {"type": "integer", "minimum": 0},
        "enabled": {"type": "boolean"},
        "count": _GEM_LEVEL,
        "skillPart": _GEM_LEVEL,
    },
    ["name"],
)
SOCKET_GROUP_PROPERTY = schema(
    {
        "gems": {"type": "array", "items": _GEM, "minItems": 1},
        "label": {"type": "string"},
        "slot": _GEM_NAME,
        "enabled": {"type": "boolean"},
        "includeInFullDPS": {"type": "boolean"},
        "mainActiveSkill": _GEM_LEVEL,
    },
    ["gems"],
)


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
    #: 게임별(poe1/poe2) 정적 게임 데이터 지연 생성 팩토리.
    game_data_factory: Callable[[GameId], GameData] | None = None
    _game_data_cache: dict[GameId, GameData] = field(default_factory=dict, repr=False)

    def data_for(self, game: GameId | None = None) -> GameData:
        """요청한 게임(기본 poe1)에 맞는 GameData 인스턴스를 반환한다."""
        if game is None or game == "poe1":
            return self.data
        cached = self._game_data_cache.get(game)
        if cached is not None:
            return cached
        if self.game_data_factory is None:
            return self.data
        loaded = self.game_data_factory(game)
        self._game_data_cache[game] = loaded
        return loaded

    def session(self, arguments: Mapping[str, Any]) -> BuildSession:
        """The build a call is about; it must not be in the middle of a search."""
        session = self.sessions.get(arguments.get("build", "main"))
        session.require_idle()
        return session
