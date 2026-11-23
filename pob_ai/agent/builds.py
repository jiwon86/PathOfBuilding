"""The builds a model is working on.

Each build has an engine of its own, so several can be kept side by side and compared. A build also
remembers what the model decided for it and a search must not undo (pinned items and passives), the
goal it was last searched for, what the model told the searches to keep or not to use, and the
search that is running on it.
"""

from __future__ import annotations

import threading
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable

from pob_ai.discover import DiscoverError
from pob_ai.engine import Engine, EngineError
from pob_ai.search import BuildSearchResult, Goal, SearchError

from .steering import Steering
from .toolbox import ToolError

_JobResult = BuildSearchResult | dict[str, Any]
_RunSearch = Callable[[Callable[[str], None]], _JobResult]


class SearchJob:
    """A build search running in the background, so that a tool call never has to wait for minutes."""

    def __init__(self, run: _RunSearch) -> None:
        self.progress: list[str] = []
        self.result: _JobResult | None = None
        self.error: str | None = None
        self._started = time.monotonic()
        self._finished: float | None = None
        self._thread = threading.Thread(
            target=self._work, args=(run,), name="pob-ai-search", daemon=True
        )
        self._thread.start()

    def _work(self, run: _RunSearch) -> None:
        try:
            self.result = run(self.progress.append)
        except (SearchError, EngineError, DiscoverError, ToolError) as error:
            self.error = str(error)
        except Exception:
            # A defect in the search. It must reach whoever asks for the status, not die with the thread.
            self.error = "the search failed unexpectedly:\n" + traceback.format_exc()
        finally:
            self._finished = time.monotonic()

    @property
    def running(self) -> bool:
        return self._thread.is_alive()

    @property
    def seconds(self) -> float:
        """How long the search has been running, or ran."""
        return (self._finished or time.monotonic()) - self._started

    def wait(self, seconds: float) -> None:
        self._thread.join(seconds)


@dataclass
class BuildSession:
    """One build: its engine and what belongs to it besides the build itself."""

    name: str
    engine: Engine
    #: Item slots the model filled itself; the gear search leaves them alone.
    pinned_slots: set[str] = field(default_factory=set)
    #: Passives the model allocated itself; the tree search never gives them up.
    pinned_passives: set[int] = field(default_factory=set)
    #: Configuration the model set, for showing it back.
    config: dict[str, Any] = field(default_factory=dict)
    goal: Goal | None = None
    #: What the searches were told to keep and not to use. Like the goal, the next search goes by
    #: it unless told otherwise.
    steering: Steering = Steering()
    job: SearchJob | None = None
    start_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def require_idle(self) -> None:
        if self.job is not None and self.job.running:
            raise ToolError(
                f"build '{self.name}' is being searched; call search_status until it reports that "
                "the search has finished"
            )


class BuildSessions:
    """The builds by name. ``limit`` bounds how many engines run at once (about 0.5 GB each)."""

    def __init__(
        self, engine_factory: Callable[[], Engine] = Engine, limit: int = 3
    ) -> None:
        self._engine_factory = engine_factory
        self._limit = limit
        self._sessions: dict[str, BuildSession] = {}

    def names(self) -> list[str]:
        return sorted(self._sessions)

    def get(self, name: str) -> BuildSession:
        session = self._sessions.get(name)
        if session is None:
            existing = self.names() or "none yet"
            raise ToolError(
                f"there is no build named '{name}' (builds: {existing}); create it with start_build"
            )
        if session.engine.closed:
            del self._sessions[name]
            raise ToolError(
                f"the engine of build '{name}' has stopped and the build is lost; start it again"
            )
        return session

    def open(self, name: str) -> BuildSession:
        """A session for a build that is about to be started from scratch."""
        existing = self._sessions.get(name)
        if existing is not None and not existing.engine.closed:
            existing.require_idle()
            fresh = BuildSession(name, existing.engine)
        else:
            if len(self._sessions) >= self._limit and name not in self._sessions:
                raise ToolError(
                    f"at most {self._limit} builds are kept at a time ({self.names()}); "
                    "discard one with discard_build or reuse its name"
                )
            fresh = BuildSession(name, self._engine_factory())
        self._sessions[name] = fresh
        return fresh

    def discard(self, name: str) -> None:
        session = self._sessions.pop(name, None)
        if session is None:
            raise ToolError(
                f"there is no build named '{name}' (builds: {self.names()})"
            )
        # Closing the engine also ends a search that is running on it.
        session.engine.close()

    def close(self) -> None:
        for session in self._sessions.values():
            session.engine.close()
        self._sessions.clear()
