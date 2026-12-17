"""The tools a model designs builds with: looking up, setting up, searching, inspecting, judging."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from pob_ai.engine import Engine, default_repo_root
from pob_ai.games import GameId
from pob_ai.ladder import Corpus, PoeNinja

from ..builds import BuildSessions
from ..gamedata import GameData
from ..toolbox import Tool, Toolbox
from . import (
    companion,
    guides,
    inspection,
    lookup,
    presets,
    searching,
    setup,
    validation,
)
from .common import Context


#: Environment variable that names another folder for exported builds.
OUT_DIR_VARIABLE = "POB_AI_OUT"


def default_out_dir() -> Path:
    """Where exported builds go: the folder ``POB_AI_OUT`` names, else ``pob_ai/out`` in the checkout."""
    configured = os.environ.get(OUT_DIR_VARIABLE)
    return Path(configured) if configured else default_repo_root() / "pob_ai" / "out"


def create_toolbox(
    engine_factory: Callable[[], Engine] = Engine,
    out_dir: Path | None = None,
    corpus: Corpus | None = None,
    ninja: PoeNinja | None = None,
    *,
    engine_factory_for_game: Callable[[GameId], Engine] | None = None,
) -> Toolbox:
    """The full toolbox. Engines are started as builds are; ``Toolbox.close`` stops them.

    ``corpus`` holds the real characters builds are compared with (default: ``pob_ai/corpus``),
    ``ninja`` downloads further ones.
    """
    sessions = BuildSessions(
        engine_factory, engine_factory_for_game=engine_factory_for_game
    )

    def make_game_data(game: GameId) -> GameData:
        if engine_factory_for_game is not None:
            return GameData(lambda: engine_factory_for_game(game))
        if engine_factory is Engine:
            return GameData(lambda: Engine(game=game))
        return GameData(engine_factory)

    context = Context(
        data=GameData(engine_factory),
        sessions=sessions,
        out_dir=out_dir or default_out_dir(),
        corpus=corpus or Corpus(),
        ninja=ninja or PoeNinja(),
        game_data_factory=make_game_data,
    )

    def guard(tool: Tool) -> Tool:
        if "build" not in tool.input_schema["properties"]:
            return tool

        def call(arguments: dict[str, Any]) -> dict[str, Any]:
            with sessions.foreground(arguments.get("build", "main")):
                return tool.handler(arguments)

        return replace(tool, handler=call)

    return Toolbox(
        [
            guard(tool)
            for module in (
                lookup,
                setup,
                presets,
                searching,
                inspection,
                validation,
                companion,
                guides,
            )
            for tool in module.tools(context)
        ],
        close=sessions.close,
    )
