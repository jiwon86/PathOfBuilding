"""PoB 최적화 추천 작업 관리 및 SSE 진행률 브로드캐스트."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import threading
import time
from typing import Any, Callable, Literal
from uuid import uuid4

from pob_ai.engine import Engine
from pob_ai.games import GameId
from pob_ai.ladder.economy import PriceTable

from .sessions import _clean_json

RecommendMode = Literal["single", "variants"]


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
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[JobEvent | None]]] = (
        field(default_factory=list, repr=False)
    )

    def push(self, event_name: str, payload: dict[str, Any]) -> None:
        with self._lock:
            ev = JobEvent(seq=len(self.events) + 1, event=event_name, data=payload)
            self.events.append(ev)
            waiters = list(self._waiters)
        for loop, queue in waiters:
            loop.call_soon_threadsafe(queue.put_nowait, ev)

    def close_waiters(self) -> None:
        with self._lock:
            waiters = list(self._waiters)
            self._waiters.clear()
        for loop, queue in waiters:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    def subscribe(self) -> tuple[list[JobEvent], asyncio.Queue[JobEvent | None], bool]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[JobEvent | None] = asyncio.Queue()
        with self._lock:
            backlog = list(self.events)
            done = self.status in ("finished", "failed")
            if not done:
                self._waiters.append((loop, queue))
        return backlog, queue, done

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
    """동시 실행 상한(기본 1건씩 순차 실행)을 두어 메모리(WorkerBudget)를 안전하게 보호한다."""

    def __init__(
        self,
        *,
        engine_factory: Callable[[GameId], Engine] | None = None,
        recommender: Callable[..., dict[str, Any]] | None = None,
        before_spawn: Callable[[], None] | None = None,
    ) -> None:
        self._engine_factory = engine_factory or (lambda game: Engine(game=game))
        self._recommender = recommender
        self._before_spawn = before_spawn
        self._jobs: dict[str, RecommendJob] = {}
        self._lock = threading.Lock()
        self._run_semaphore = threading.Semaphore(1)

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
        job_id = uuid4().hex[:12]
        job = RecommendJob(
            job_id=job_id,
            session_id=session_id,
            game=game,
            mode=mode,
            direction=direction if mode == "single" else None,
        )
        with self._lock:
            self._jobs[job_id] = job

        def worker() -> None:
            job.push(
                "status", {"status": "queued", "message": "최적화 워커 대기 중..."}
            )
            with self._run_semaphore:
                job.status = "running"
                message = (
                    "추천안 실측을 시작합니다..."
                    if mode == "single"
                    else "안정형·균형형·엔드게임형 추천안 실측을 시작합니다..."
                )
                job.push(
                    "status",
                    {
                        "status": "running",
                        "message": f"{game.upper()} 전용 엔진에서 {message}",
                    },
                )
                try:
                    fn = self._resolve_recommender(mode)
                    resolved_prices = (
                        prices
                        if prices is not None
                        else (PriceTable.load(prices_path) if prices_path else None)
                    )
                    if self._before_spawn is not None:
                        self._before_spawn()
                    with self._engine_factory(game) as dedicated:
                        dedicated.load_xml(xml_text, build_name)

                        def on_progress(variant_id: str, message: str) -> None:
                            job.push(
                                "progress",
                                {"variantId": variant_id, "message": message},
                            )

                        options: dict[str, Any] = {
                            "progress": on_progress,
                            "prices": resolved_prices,
                            "max_divines": max_divines,
                            "max_item_divines": max_item_divines,
                        }
                        if mode == "single":
                            options["direction"] = direction
                        result = fn(dedicated, **options)
                    job.result = _clean_json(result)
                    job.status = "finished"
                    job.finished_at = time.time()
                    job.push("finished", {"status": "finished", "result": job.result})
                except Exception as exc:
                    job.error = str(exc)
                    job.status = "failed"
                    job.finished_at = time.time()
                    job.push("failed", {"status": "failed", "error": job.error})
                finally:
                    job.close_waiters()

        threading.Thread(
            target=worker, name=f"pob-web-rec-{job_id}", daemon=True
        ).start()
        return job

    def _resolve_recommender(
        self, mode: RecommendMode
    ) -> Callable[..., dict[str, Any]]:
        if self._recommender is not None:
            return self._recommender
        from pob_ai.improve import recommend_one, recommend_variants

        return recommend_one if mode == "single" else recommend_variants

    def get(self, job_id: str) -> RecommendJob:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise KeyError(f"추천 작업을 찾을 수 없습니다: {job_id}")
        return job
