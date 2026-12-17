"""Bridge to the Path of Building calculation engine.

This is the only package that knows the engine is Lua running in a worker process. Everything else in
``pob_ai`` uses the names exported here.

    from pob_ai.engine import Engine

    with Engine() as engine:
        engine.new_build()
        engine.set_class("Witch", "Elementalist")
        print(engine.evaluate(["Life", "CombinedDPS"])["stats"])
"""

from .build_input import (
    MAX_BUILD_INPUT_BYTES,
    BuildInputTooLarge,
    decode_build,
    encode_build,
    normalize_poe2_xml,
)
from .client import Engine, default_poe2_repo_root, default_repo_root, resolve_repo_root
from .errors import (
    EngineClosedError,
    EngineCommandError,
    EngineCrashedError,
    EngineError,
    EngineStartupError,
    EngineTimeoutError,
)
from .warnings import blocking_warnings
from .what_if import case_refusal
from ._workers import WorkerStatus, worker_limit, worker_status

__all__ = [
    "MAX_BUILD_INPUT_BYTES",
    "BuildInputTooLarge",
    "Engine",
    "EngineClosedError",
    "EngineCommandError",
    "EngineCrashedError",
    "EngineError",
    "EngineStartupError",
    "EngineTimeoutError",
    "blocking_warnings",
    "case_refusal",
    "decode_build",
    "encode_build",
    "normalize_poe2_xml",
    "default_poe2_repo_root",
    "default_repo_root",
    "resolve_repo_root",
    "worker_limit",
    "worker_status",
    "WorkerStatus",
]
