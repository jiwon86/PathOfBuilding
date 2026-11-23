"""Bridge to the Path of Building calculation engine.

This is the only package that knows the engine is Lua running in a worker process. Everything else in
``pob_ai`` uses the names exported here.

    from pob_ai.engine import Engine

    with Engine() as engine:
        engine.new_build()
        engine.set_class("Witch", "Elementalist")
        print(engine.evaluate(["Life", "CombinedDPS"])["stats"])
"""

from .client import Engine, default_repo_root
from .errors import (
    EngineClosedError,
    EngineCommandError,
    EngineCrashedError,
    EngineError,
    EngineStartupError,
    EngineTimeoutError,
)
from .warnings import blocking_warnings

__all__ = [
    "Engine",
    "EngineClosedError",
    "EngineCommandError",
    "EngineCrashedError",
    "EngineError",
    "EngineStartupError",
    "EngineTimeoutError",
    "blocking_warnings",
    "default_repo_root",
]
