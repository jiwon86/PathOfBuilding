"""Errors raised by the engine bridge."""

from __future__ import annotations

from typing import Any


class EngineError(Exception):
    """Base class for every failure of the Path of Building engine bridge."""


class EngineStartupError(EngineError):
    """The engine worker could not be started or Path of Building failed to boot inside it."""


class EngineCommandError(EngineError):
    """The engine rejected a command; the worker is still running and its build is unchanged.

    ``code`` is a stable category such as ``invalid_argument``, ``no_build``, ``build_load_failed``,
    ``invalid_item``, ``invalid_slot``, ``invalid_tree``, ``unknown_gem``, ``unsupported_modifier``,
    ``unsupported_what_if`` (the question cannot be answered without applying the change),
    ``engine_error`` (Path of Building reported an error of its own) or ``internal``.
    """

    def __init__(
        self, code: str, message: str, details: Any = None, traceback: str | None = None
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = details
        self.traceback = traceback


class EngineCrashedError(EngineError):
    """The engine worker exited or broke the protocol; the engine object can no longer be used."""


class EngineTimeoutError(EngineError):
    """The engine did not answer in time and its worker was killed; start a new engine to continue."""


class EngineClosedError(EngineError):
    """The engine was used after it had been closed."""
