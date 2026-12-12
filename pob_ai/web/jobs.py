"""PoB 최적화 추천 작업 관리 및 SSE 진행률 브로드캐스트."""

from __future__ import annotations

import asyncio
from collections import OrderedDict, deque
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
import logging
import math
import threading
import time
from typing import Any, Callable, Literal
from uuid import uuid4

from pob_ai.engine import (
    Engine,
    EngineClosedError,
    EngineCrashedError,
    EngineStartupError,
    EngineTimeoutError,
    worker_status,
)
from pob_ai.games import GameId
from pob_ai.ladder.economy import PriceTable

from .sessions import _clean_json

RecommendMode = Literal["single", "variants"]
DEFAULT_RECOMMEND_MAX_CONCURRENT = 1
DEFAULT_RECOMMEND_MAX_QUEUED = 8
_COMPLETED_JOB_LIMIT = 32
_JobWork = Callable[[], dict[str, Any]]
_LOG = logging.getLogger(__name__)


class RecommendQueueFull(RuntimeError):
    retry_after = 15


class RecommendQueueClosed(RuntimeError):
    pass


@dataclass
class JobEvent:
    """SSE로 클라이언트에 전달되는 단일 진행률 이벤트."""

    seq: int
    event: str
    data: dict[str, Any]
    timestamp: float = field(default_factory=time.time)


@dataclass
class RecommendJob:
    """전용 PoB 엔진에서 추천안을 계산하는 백그라운드 작업."""

    job_id: str
    session_id: str
    game: GameId
    status: str = "queued"  # queued | running | finished | failed
    events: list[JobEvent] = field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    mode: RecommendMode = "single"
    direction: str | None = "balanced"
    _queue_position: int | None = field(default=None, init=False)
    _queue_length: int = field(default=0, init=False)
    _running_count: int = field(default=0, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _waiters: dict[asyncio.Queue[JobEvent | None], asyncio.AbstractEventLoop] = field(
        default_factory=dict, repr=False
    )

    def push(self, event_name: str, payload: dict[str, Any]) -> None:
        with self._lock:
            self._push_locked(event_name, payload)

    def _push_locked(self, event_name: str, payload: dict[str, Any]) -> None:
        event = JobEvent(seq=len(self.events) + 1, event=event_name, data=payload)
        self.events.append(event)
        self._notify_locked(event)

    def _notify_locked(self, event: JobEvent | None) -> None:
        for queue, loop in tuple(self._waiters.items()):
            try:
                loop.call_soon_threadsafe(queue.put_nowait, event)
            except RuntimeError:
                # A browser loop may have closed while the worker was calculating.
                del self._waiters[queue]

    def _queue_fields(self) -> dict[str, Any]:
        return {
            "queuePosition": self._queue_position,
            "queueLength": self._queue_length,
            "runningCount": self._running_count,
        }

    def _update_queue(
        self, position: int | None, length: int, running: int, *, starting: bool
    ) -> None:
        with self._lock:
            old = (self._queue_position, self._queue_length, self._running_count)
            self._queue_position, self._queue_length, self._running_count = (
                position,
                length,
                running,
            )
            if starting:
                self.status = "running"
                message = (
                    "추천안 실측을 시작합니다..."
                    if self.mode == "single"
                    else "안정형·균형형·엔드게임형 추천안 실측을 시작합니다..."
                )
                message = f"{self.game.upper()} 전용 엔진에서 {message}"
            elif position is not None and old != (position, length, running):
                message = "최적화 워커 대기 중..."
            else:
                return
            self._push_locked(
                "status",
                {"status": self.status, "message": message, **self._queue_fields()},
            )

    def _complete(self, result: dict[str, Any] | None, error: str | None) -> None:
        with self._lock:
            self.result, self.error = result, error
            self.finished_at = time.time()
            self._queue_position = None
            if error is None:
                self.status = "finished"
                self._push_locked("finished", {"status": self.status, "result": result})
            else:
                self.status = "failed"
                self._push_locked("failed", {"status": self.status, "error": error})
            self._notify_locked(None)
            self._waiters.clear()

    def subscribe(self) -> tuple[list[JobEvent], asyncio.Queue[JobEvent | None], bool]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[JobEvent | None] = asyncio.Queue()
        with self._lock:
            backlog = list(self.events)
            done = self.status in ("finished", "failed")
            if not done:
                self._waiters[queue] = loop
        return backlog, queue, done

    def unsubscribe(self, queue: asyncio.Queue[JobEvent | None]) -> None:
        with self._lock:
            self._waiters.pop(queue, None)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return _clean_json(
                {
                    "jobId": self.job_id,
                    "sessionId": self.session_id,
                    "game": self.game,
                    "mode": self.mode,
                    "direction": self.direction,
                    "status": self.status,
                    **self._queue_fields(),
                    "createdAt": self.created_at,
                    "finishedAt": self.finished_at,
                    "progress": [
                        {
                            "seq": ev.seq,
                            "event": ev.event,
                            "data": ev.data,
                            "timestamp": ev.timestamp,
                        }
                        for ev in self.events
                    ],
                    "result": self.result,
                    "error": self.error,
                }
            )


class RecommendJobManager:
    """Bound recommendation workers and admit queued sessions in FIFO order."""

    def __init__(
        self,
        *,
        engine_factory: Callable[[GameId], Engine] | None = None,
        recommender: Callable[..., dict[str, Any]] | None = None,
        before_spawn: Callable[[], None] | None = None,
        max_concurrent: int = DEFAULT_RECOMMEND_MAX_CONCURRENT,
        max_queued: int = DEFAULT_RECOMMEND_MAX_QUEUED,
        completed_limit: int = _COMPLETED_JOB_LIMIT,
        idle_ttl: float = 120.0,
    ) -> None:
        if type(max_concurrent) is not int or max_concurrent < 1:
            raise ValueError("max_concurrent must be a positive integer")
        if type(max_queued) is not int or max_queued < 0:
            raise ValueError("max_queued must be a nonnegative integer")
        if type(completed_limit) is not int or completed_limit < 1:
            raise ValueError("completed_limit must be a positive integer")
        if not math.isfinite(idle_ttl) or idle_ttl < 0:
            raise ValueError("idle_ttl must be finite and nonnegative")
        self._engine_factory = engine_factory or (lambda game: Engine(game=game))
        self._recommender = recommender
        self._before_spawn = before_spawn
        self._max_concurrent = max_concurrent
        self._max_queued = max_queued
        self._completed_limit = completed_limit
        self._executor = ThreadPoolExecutor(
            max_workers=max_concurrent, thread_name_prefix="pob-web-recommend"
        )
        self._jobs: dict[str, RecommendJob] = {}
        self._active_by_session: dict[str, RecommendJob] = {}
        self._pending: deque[tuple[RecommendJob, _JobWork]] = deque()
        self._completed: OrderedDict[str, None] = OrderedDict()
        self._running = 0
        self._closed = False
        self._lock = threading.Lock()
        self._idle_limit = min(2, max_concurrent)
        self._idle_ttl = idle_ttl
        self._idle: list[tuple[float, Engine]] = []
        self._idle_changed = threading.Condition(self._lock)
        self._reaper: threading.Thread | None = None

    def evict_idle(self, *, reserve: int | None = None) -> None:
        """Release idle recommendations first, optionally just enough for a new request."""
        with self._lock:
            if not self._idle:
                return
            count = len(self._idle)
            if reserve is not None:
                budget = worker_status()
                free = budget["primaryLimit"] - budget["active"]
                count = max(0, reserve + budget["waiting"] - free)
            victims = self._idle[:count]
            del self._idle[:count]
        # Engine shutdown can join replica workers. Never hold the queue lock here.
        for _, engine in victims:
            engine.close()

    def _reap_idle(self) -> None:
        while True:
            with self._idle_changed:
                if self._closed:
                    return
                if not self._idle:
                    self._idle_changed.wait()
                    continue
                expires, engine = self._idle[0]
                remaining = expires - time.monotonic()
                # Concurrent boots can exhaust a slot after the pre-spawn check.
                if remaining > 0 and not worker_status()["waiting"]:
                    self._idle_changed.wait(min(remaining, 0.25))
                    continue
                self._idle.pop(0)
            engine.close()

    def _return_engine(self, engine: Engine) -> None:
        with self._idle_changed:
            if (
                self._closed
                or engine.closed
                or not self._idle_ttl
                or worker_status()["waiting"]
            ):
                victim = engine
            else:
                if self._reaper is None:
                    self._reaper = threading.Thread(
                        target=self._reap_idle,
                        name="pob-web-recommend-idle",
                        daemon=True,
                    )
                    self._reaper.start()
                self._idle.append((time.monotonic() + self._idle_ttl, engine))
                self._idle_changed.notify()
                if len(self._idle) <= self._idle_limit:
                    return
                _, victim = self._idle.pop(0)
        victim.close()

    def _take_idle(self, game: GameId) -> Engine | None:
        with self._lock:
            now = time.monotonic()
            for index, (expires, engine) in enumerate(self._idle):
                if expires > now and engine.game == game and not engine.closed:
                    self._idle.pop(index)
                    return engine
        return None

    @contextmanager
    def _job_engine(
        self, game: GameId, xml_text: str, build_name: str
    ) -> Iterator[Engine]:
        engine = self._take_idle(game)
        try:
            if engine is not None:
                try:
                    # This round trip checks liveness and replaces the entire prior build.
                    engine.load_xml(xml_text, build_name)
                except (
                    EngineClosedError,
                    EngineCrashedError,
                    EngineTimeoutError,
                ) as exc:
                    engine.close()
                    engine = None
                    _LOG.warning(
                        "Replacing idle %s engine after %s", game, type(exc).__name__
                    )
            if engine is None:
                self.evict_idle(reserve=1)
                if self._before_spawn is not None:
                    self._before_spawn()
                engine = self._engine_factory(game)
                engine.load_xml(xml_text, build_name)
            yield engine
        except BaseException:
            if engine is not None:
                engine.close()
            raise
        else:
            self._return_engine(engine)

    def start(
        self,
        *,
        session_id: str,
        game: GameId,
        xml_text: str,
        build_name: str,
        mode: RecommendMode = "single",
        direction: str = "balanced",
        prices: PriceTable | None = None,
        prices_path: str | None = None,
        max_divines: float | None = None,
        max_item_divines: float | None = None,
    ) -> RecommendJob:
        with self._lock:
            if self._closed:
                raise RecommendQueueClosed("추천 서비스를 종료하는 중입니다")
            existing = self._active_by_session.get(session_id)
            if existing is not None:
                return existing
            if (
                self._running >= self._max_concurrent
                and len(self._pending) >= self._max_queued
            ):
                raise RecommendQueueFull(
                    "현재 동시 빌드 추천 대기열이 가득 차 잠시 이용할 수 없습니다. 잠시 후 다시 시도해 주세요."
                )
            job = RecommendJob(
                job_id=uuid4().hex,
                session_id=session_id,
                game=game,
                mode=mode,
                direction=direction if mode == "single" else None,
            )
            self._jobs[job.job_id] = job
            self._active_by_session[session_id] = job

            def compute() -> dict[str, Any]:
                fn = self._resolve_recommender(mode)
                resolved_prices = (
                    prices
                    if prices is not None
                    else (PriceTable.load(prices_path) if prices_path else None)
                )
                with self._job_engine(game, xml_text, build_name) as dedicated:

                    def on_progress(variant_id: str, message: str) -> None:
                        job.push(
                            "progress", {"variantId": variant_id, "message": message}
                        )

                    options: dict[str, Any] = {
                        "progress": on_progress,
                        "prices": resolved_prices,
                        "max_divines": max_divines,
                        "max_item_divines": max_item_divines,
                    }
                    if mode == "single":
                        options["direction"] = direction
                    return _clean_json(fn(dedicated, **options))

            self._pending.append((job, compute))
            self._dispatch_locked()
            return job

    def _dispatch_locked(self) -> None:
        starting: list[tuple[RecommendJob, _JobWork]] = []
        while (
            not self._closed and self._pending and self._running < self._max_concurrent
        ):
            starting.append(self._pending.popleft())
            self._running += 1

        positions = {job.job_id: pos for pos, (job, _) in enumerate(self._pending, 1)}
        starting_ids = {job.job_id for job, _ in starting}
        for job in self._jobs.values():
            job._update_queue(
                positions.get(job.job_id),
                len(self._pending),
                self._running,
                starting=job.job_id in starting_ids,
            )
        for job, work in starting:
            self._executor.submit(self._run, job, work)

    def _run(self, job: RecommendJob, work: _JobWork) -> None:
        result: dict[str, Any] | None = None
        error: str | None = "추천 작업이 중단되었습니다"
        try:
            result = work()
            error = None
        except EngineStartupError as exc:
            if "worker slots are in use" in str(exc):
                error = (
                    "현재 동시 접속자가 많아 PoB 계산 슬롯이 모두 사용 중입니다. "
                    "잠시 후 다시 추천을 시도해 주세요."
                )
            else:
                error = str(exc) or error
        except Exception as exc:
            error = str(exc) or error
        finally:
            with self._lock:
                self._running -= 1
                self._complete_locked(job, result, error)
                self._dispatch_locked()

    def _complete_locked(
        self, job: RecommendJob, result: dict[str, Any] | None, error: str | None
    ) -> None:
        job._complete(result, error)
        del self._active_by_session[job.session_id]
        self._completed[job.job_id] = None
        if len(self._completed) > self._completed_limit:
            oldest, _ = self._completed.popitem(last=False)
            del self._jobs[oldest]

    def close(self) -> None:
        """Fail waiting jobs and wait for running workers to release their engines."""
        with self._lock:
            self._closed = True
            self._idle_changed.notify()
            while self._pending:
                job, _ = self._pending.popleft()
                self._complete_locked(
                    job, None, "서버 종료로 대기 중인 추천 작업이 중단되었습니다"
                )
            self._dispatch_locked()
        self.evict_idle()
        if self._reaper is not None:
            self._reaper.join()
        self._executor.shutdown(wait=True)

    def _resolve_recommender(
        self, mode: RecommendMode
    ) -> Callable[..., dict[str, Any]]:
        if self._recommender is not None:
            return self._recommender
        from pob_ai.improve import recommend_one, recommend_variants

        return recommend_one if mode == "single" else recommend_variants

    def runtime_counts(self) -> dict[str, int]:
        with self._lock:
            now = time.monotonic()
            return {
                "recommendRunning": self._running,
                "recommendQueued": len(self._pending),
                "idleRecommendEngines": sum(
                    expires > now and not engine.closed
                    for expires, engine in self._idle
                ),
            }

    def idle_engine_count(self) -> int:
        """Return the number of warm engines available for reuse right now."""
        return self.runtime_counts()["idleRecommendEngines"]

    def capacity(self) -> dict[str, int | bool]:
        """공개 헬스체크·대기열 안내용 추천 슬롯 사용 현황을 반환한다."""
        with self._lock:
            running = self._running
            queued = len(self._pending)
        return {
            "recommendRunning": running,
            "recommendMaxConcurrent": self._max_concurrent,
            "recommendQueued": queued,
            "recommendMaxQueued": self._max_queued,
            "recommendFull": (
                running >= self._max_concurrent and queued >= self._max_queued
            ),
        }

    def get(self, job_id: str) -> RecommendJob:
        with self._lock:
            job = self._jobs.get(job_id)
            if job_id in self._completed:
                self._completed.move_to_end(job_id)
        if job is None:
            raise KeyError(
                f"추천 작업이 만료되었거나 서버 업데이트로 종료되었습니다 ({job_id}). 추천을 다시 실행해 주세요."
            )
        return job
