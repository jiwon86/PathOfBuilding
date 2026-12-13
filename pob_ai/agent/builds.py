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
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator
from weakref import WeakValueDictionary

from pob_ai.discover import DiscoverError
from pob_ai.companion import CompanionError
from pob_ai.engine import Engine, EngineError
from pob_ai.games import GameId, GameSelection
from pob_ai.improve import ImproveError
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
        except (
            CompanionError,
            SearchError,
            EngineError,
            DiscoverError,
            ImproveError,
            ToolError,
        ) as error:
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
    """Keep up to ``limit`` named engines and one temporary worker during an import."""

    def __init__(
        self,
        engine_factory: Callable[[], Engine] = Engine,
        limit: int = 3,
        *,
        engine_factory_for_game: Callable[[GameId], Engine] | None = None,
    ) -> None:
        self._engine_factory = engine_factory
        self._engine_factory_for_game = engine_factory_for_game
        self._limit = limit
        self._sessions: dict[str, BuildSession] = {}
        self._registry_lock = threading.RLock()
        self._import_lock = threading.Lock()
        self._foreground: WeakValueDictionary[str, threading.RLock] = (
            WeakValueDictionary()
        )

    def _new_engine(self, game: GameSelection = "auto") -> Engine:
        """게임 선택에 맞는 엔진 인스턴스를 생성한다."""
        if game in ("poe1", "poe2"):
            if self._engine_factory_for_game is not None:
                return self._engine_factory_for_game(game)
            if self._engine_factory is Engine:
                return Engine(game=game)
        return self._engine_factory()

    @contextmanager
    def temporary_engine(self, game: GameSelection = "auto") -> Iterator[Engine]:
        """재임포트 검증 등 일회성 작업용 독립 엔진을 생성하고 종료 시 정리한다."""
        engine = self._new_engine(game)
        try:
            yield engine
        finally:
            engine.close()

    def names(self) -> list[str]:
        with self._registry_lock:
            return sorted(self._sessions)

    @contextmanager
    def foreground(self, name: str) -> Iterator[None]:
        """Protect a named build for the full duration of a foreground tool call."""
        with self._registry_lock:
            lock = self._foreground.get(name)
            if lock is None:
                lock = threading.RLock()
                self._foreground[name] = lock
        with lock:
            yield

    def _check_capacity(self, name: str) -> None:
        if name not in self._sessions and len(self._sessions) >= self._limit:
            raise ToolError(
                f"at most {self._limit} builds are kept at a time ({self.names()}); "
                "discard one with discard_build or reuse its name"
            )

    @contextmanager
    def importing(
        self, name: str, *, game: GameSelection = "auto"
    ) -> Iterator[BuildSession]:
        """Publish a replacement only after PoB loading, core detection and the overview succeed."""
        with self._import_lock:
            with self._registry_lock:
                self._check_capacity(name)
                previous = self._sessions.get(name)
                if previous is not None:
                    previous.require_idle()
            candidate = BuildSession(name, self._new_engine(game))
            try:
                yield candidate
                with self._registry_lock:
                    self._check_capacity(name)
                    self._sessions[name] = candidate
            except BaseException:
                candidate.engine.close()
                raise
            if previous is not None:
                previous.engine.close()

    def get(self, name: str) -> BuildSession:
        with self._registry_lock:
            session = self._sessions.get(name)
            if session is None:
                existing = self.names() or "none yet"
                raise ToolError(
                    f"there is no build named '{name}' (builds: {existing}); create it with start_build or load_build"
                )
            if session.engine.closed:
                del self._sessions[name]
                raise ToolError(
                    f"the engine of build '{name}' has stopped and the build is lost; start it again"
                )
            return session

    def open(self, name: str, *, game: GameSelection = "auto") -> BuildSession:
        """A session for a build that is about to be started from scratch."""
        replaced_engine: Engine | None = None
        with self._registry_lock:
            self._check_capacity(name)
            existing = self._sessions.get(name)
            same_game = (
                existing is not None
                and not existing.engine.closed
                and (game == "auto" or getattr(existing.engine, "game", "poe1") == game)
            )
            if same_game:
                assert existing is not None
                existing.require_idle()
                fresh = BuildSession(name, existing.engine)
            else:
                if existing is not None and not existing.engine.closed:
                    existing.require_idle()
                    replaced_engine = existing.engine
                fresh = BuildSession(name, self._new_engine(game))
            self._sessions[name] = fresh
        if replaced_engine is not None:
            replaced_engine.close()
        return fresh

    def discard(self, name: str) -> None:
        with self._registry_lock:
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
