"""Bounded recommendation admission, SSE queue updates, and worker cleanup."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Event
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, EngineStartupError
from pob_ai.games import GameId
from pob_ai.web import create_app
from pob_ai.web.jobs import RecommendJob, RecommendJobManager, RecommendQueueClosed


async def _terminal(job: RecommendJob) -> None:
    _, queue, done = job.subscribe()
    try:
        if not done:
            while await asyncio.wait_for(queue.get(), timeout=10) is not None:
                pass
    finally:
        job.unsubscribe(queue)


def _run_job(
    jobs: RecommendJobManager, xml: str, name: str, game: GameId = "poe1"
) -> RecommendJob:
    job = jobs.start(session_id=name, game=game, xml_text=xml, build_name=name)
    asyncio.run(_terminal(job))
    return job


def _measure(engine: Engine, **_: Any) -> dict[str, Any]:
    summary = engine.summary()
    return {"name": summary["name"], "level": summary["level"]}


def _record_boots(created: list[Engine]) -> Callable[[GameId], Engine]:
    def create(game: GameId) -> Engine:
        native = Engine(game=game, workers=1)
        created.append(native)
        return native

    return create


def test_reuse_reloads_each_build_and_only_reserves_a_slot_on_boot(
    engine: Engine,
) -> None:
    created: list[Engine] = []
    boots: list[None] = []

    def recommend(native: Engine, **_: Any) -> dict[str, Any]:
        result = _measure(native)
        native.set_level(99)
        return result

    jobs = RecommendJobManager(
        engine_factory=_record_boots(created),
        recommender=recommend,
        before_spawn=lambda: boots.append(None),
    )
    try:
        engine.set_level(37)
        first = _run_job(jobs, engine.save_xml(), "First")
        engine.set_level(61)
        second = _run_job(jobs, engine.save_xml(), "Second")
        assert first.result == {"name": "First", "level": 37}
        assert second.result == {"name": "Second", "level": 61}
        assert len(created) == len(boots) == 1
        assert not created[0].closed
        assert jobs.idle_engine_count() == 1
        jobs.evict_idle()
        assert jobs.idle_engine_count() == 0
        assert created[0].closed
        assert _run_job(jobs, engine.save_xml(), "Third").status == "finished"
        assert len(created) == len(boots) == 2
        assert not created[1].closed
    finally:
        jobs.close()
    assert created[1].closed


def test_failed_engine_is_discarded_and_invalid_xml_is_not_retried(
    engine: Engine,
) -> None:
    created: list[Engine] = []

    def recommend(native: Engine, **_: Any) -> dict[str, Any]:
        if native.summary()["name"] == "Fail":
            native.call("build.set_level", level="invalid")
        return _measure(native)

    jobs = RecommendJobManager(
        engine_factory=_record_boots(created), recommender=recommend
    )
    xml = engine.save_xml()
    try:
        failed = _run_job(jobs, xml, "Fail")
        assert failed.status == "failed" and "invalid_argument" in (failed.error or "")
        assert created[0].closed
        assert _run_job(jobs, xml, "Next").status == "finished"
        assert len(created) == 2 and not created[1].closed
        invalid = _run_job(jobs, "<malformed", "Invalid")
        assert invalid.status == "failed" and invalid.error
        assert len(created) == 2 and created[1].closed
    finally:
        jobs.close()


def test_timeout_loading_a_warm_engine_reboots_once(engine: Engine) -> None:
    created: list[Engine] = []

    jobs = RecommendJobManager(
        engine_factory=_record_boots(created), recommender=_measure
    )
    xml = engine.save_xml()
    try:
        assert _run_job(jobs, xml, "First").status == "finished"
        created[0].request_timeout = 0.0001
        next_job = _run_job(jobs, xml, "Next")
        assert next_job.result == {"name": "Next", "level": engine.summary()["level"]}
        assert len(created) == 2 and created[0].closed and not created[1].closed
    finally:
        jobs.close()


def test_idle_expiry_releases_worker_without_another_request(engine: Engine) -> None:
    created: list[Engine] = []
    jobs = RecommendJobManager(
        engine_factory=_record_boots(created), recommender=_measure, idle_ttl=0.25
    )
    try:
        assert _run_job(jobs, engine.save_xml(), "Expire").status == "finished"
        assert not created[0].closed
        deadline = time.monotonic() + 5
        while not created[0].closed and time.monotonic() < deadline:
            time.sleep(0.02)
        assert created[0].closed
        assert jobs.idle_engine_count() == 0
    finally:
        jobs.close()


def test_simultaneous_jobs_own_distinct_workers_and_keep_at_most_two_idle(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "4")
    running: Queue[Engine] = Queue()
    release = Event()

    def recommend(native: Engine, **_: Any) -> dict[str, Any]:
        running.put(native)
        assert release.wait(timeout=20)
        return _measure(native)

    jobs = RecommendJobManager(recommender=recommend, max_concurrent=3)
    try:
        xml = engine.save_xml()
        pending = [
            jobs.start(session_id=name, game="poe1", xml_text=xml, build_name=name)
            for name in ("A", "B", "C")
        ]
        workers = {running.get(timeout=15) for _ in pending}
        assert jobs.runtime_counts()["idleRecommendEngines"] == 0
        jobs.evict_idle()
        assert len(workers) == 3 and not any(worker.closed for worker in workers)
        release.set()
        for job in pending:
            asyncio.run(_terminal(job))
            assert job.result and job.result["name"] == job.session_id
        assert sum(not worker.closed for worker in workers) == 2
        assert jobs.runtime_counts()["idleRecommendEngines"] == 2
    finally:
        release.set()
        jobs.close()
    assert all(worker.closed for worker in workers)


def test_other_game_can_reclaim_the_only_remaining_slot(
    poe2_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "2")
    with Engine(game="poe1", workers=1) as source:
        source.new_build()
        xml = source.save_xml()
    created: list[Engine] = []
    jobs = RecommendJobManager(
        engine_factory=_record_boots(created), recommender=_measure
    )
    try:
        assert _run_job(jobs, xml, "First").status == "finished"
        assert not created[0].closed
        second = _run_job(jobs, poe2_engine.save_xml(), "Second", "poe2")
        assert second.status == "finished", second.error
        assert [(e.game, e.closed) for e in created] == [
            ("poe1", True),
            ("poe2", False),
        ]
    finally:
        jobs.close()


def test_new_visitor_reclaims_idle_recommendation_before_live_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "2")
    created: list[Engine] = []

    with TestClient(
        create_app(engine_factory=_record_boots(created), recommender=_measure)
    ) as client:
        body = {"game": "poe1", "className": "Witch"}
        first = client.post("/api/sessions/new", json=body)
        assert first.status_code == 201, first.text
        sid = first.json()["sessionId"]
        job = client.post(f"/api/sessions/{sid}/recommend", json={}).json()
        events = client.get(f"/api/jobs/{job['jobId']}/stream")
        assert "event: finished" in events.text
        assert len(created) == 2 and not any(e.closed for e in created)
        second = client.post("/api/sessions/new", json=body)
        assert second.status_code == 201, second.text
        assert [e.closed for e in created] == [False, True, False]
    assert all(e.closed for e in created)


def test_recommend_api_queues_fifo_reuses_jobs_and_streams_new_positions() -> None:
    names = ("First", "Second", "Third", "Overflow")
    gates = {name: Event() for name in names}
    running: Queue[str] = Queue()

    def recommend(engine: Engine, **options: Any) -> dict[str, Any]:
        name = str(engine.summary()["name"])
        running.put(name)
        assert gates[name].wait(timeout=20)
        if name == "Second":
            raise ValueError("measurement refused")
        options["progress"]("balanced", "Measurement complete")
        return {"name": name}

    app = create_app(
        recommender=recommend, recommend_max_concurrent=1, recommend_max_queued=2
    )
    with TestClient(app) as client:
        try:
            paths = {}
            for name in names:
                created = client.post(
                    "/api/sessions/new",
                    json={"game": "poe1", "name": name, "className": "Witch"},
                )
                assert created.status_code == 201, created.text
                paths[name] = f"/api/sessions/{created.json()['sessionId']}/recommend"

            def submit(name: str, **body: str) -> dict[str, Any]:
                response = client.post(paths[name], json=body)
                assert response.status_code == 202, response.text
                return response.json()

            first = submit("First")
            assert len(first["jobId"]) == 32 and int(first["jobId"], 16) > 0
            assert running.get(timeout=10) == "First"
            assert (first["status"], first["queuePosition"], first["runningCount"]) == (
                "running",
                None,
                1,
            )
            second = submit("Second")
            third = submit("Third")
            assert second["queuePosition"] == 1 and second["status"] == "queued"
            assert (
                third["queuePosition"],
                third["queueLength"],
                third["runningCount"],
            ) == (2, 2, 1)
            assert submit("Second", mode="variants")["jobId"] == second["jobId"]
            assert submit("First")["jobId"] == first["jobId"]
            refused = client.post(paths["Overflow"], json={})
            assert refused.status_code == 429
            refused_body = refused.json()
            assert refused_body["code"] == "recommend_queue_full"
            assert refused_body["capacity"]["recommendFull"] is True
            assert int(refused.headers["Retry-After"]) == refused_body["retryAfter"] > 0
            full_health = client.get("/api/health").json()["capacity"]
            assert (
                full_health["recommendFull"] is True
                and full_health["recommendRunning"] == 1
                and full_health["recommendQueued"] == 2
                and full_health["recommendMaxQueued"] == 2
            )

            gates["First"].set()
            assert running.get(timeout=10) == "Second"
            third_path = f"/api/jobs/{third['jobId']}"
            advanced = client.get(third_path).json()
            assert (
                advanced["status"],
                advanced["queuePosition"],
                advanced["queueLength"],
            ) == ("queued", 1, 1)
            gates["Second"].set()
            assert running.get(timeout=10) == "Third"
            failed = client.get(f"/api/jobs/{second['jobId']}").json()
            assert (failed["status"], failed["error"]) == (
                "failed",
                "measurement refused",
            )
            gates["Third"].set()
            stream = client.get(third_path + "/stream")
            assert stream.status_code == 200
            payloads = [
                json.loads(line[6:])
                for line in stream.text.splitlines()
                if line.startswith("data: ")
            ]
            waiting = [data for data in payloads if data.get("status") == "queued"]
            assert [
                (data["queuePosition"], data["queueLength"]) for data in waiting
            ] == [(2, 2), (1, 1)]
            assert payloads[-1] == {"status": "finished", "result": {"name": "Third"}}
            done = client.get(third_path).json()
            assert (
                done["status"],
                done["queuePosition"],
                done["queueLength"],
                done["runningCount"],
            ) == ("finished", None, 0, 0)
            drained_health = client.get("/api/health").json()["capacity"]
            assert drained_health["recommendFull"] is False
        finally:
            for gate in gates.values():
                gate.set()


def test_completed_job_reads_refresh_lru_and_allow_new_session_jobs() -> None:
    def refuse_worker() -> None:
        raise RuntimeError("worker boot refused")

    jobs = RecommendJobManager(before_spawn=refuse_worker, completed_limit=2)
    try:
        first = jobs.start(session_id="A", game="poe1", xml_text="", build_name="A")
        asyncio.run(_terminal(first))
        second = jobs.start(session_id="B", game="poe1", xml_text="", build_name="B")
        asyncio.run(_terminal(second))
        assert jobs.get(first.job_id) is first

        third = jobs.start(session_id="A", game="poe1", xml_text="", build_name="A")
        assert third.job_id != first.job_id
        asyncio.run(_terminal(third))
        with pytest.raises(KeyError):
            jobs.get(second.job_id)
        assert (
            jobs.get(first.job_id).error
            == jobs.get(third.job_id).error
            == "worker boot refused"
        )
    finally:
        jobs.close()


def test_close_fails_waiting_jobs_and_joins_configured_workers() -> None:
    started: Queue[None] = Queue()
    release = Event()

    def stop_before_boot() -> None:
        started.put(None)
        assert release.wait(timeout=10)
        raise RuntimeError("worker boot refused")

    jobs = RecommendJobManager(before_spawn=stop_before_boot, max_concurrent=2)
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            a = jobs.start(session_id="A", game="poe1", xml_text="", build_name="A")
            b = jobs.start(session_id="B", game="poe1", xml_text="", build_name="B")
            started.get(timeout=5)
            started.get(timeout=5)
            queued = jobs.start(
                session_id="C", game="poe1", xml_text="", build_name="C"
            )
            assert (
                queued.snapshot()["queuePosition"],
                queued.snapshot()["runningCount"],
            ) == (1, 2)

            closing = pool.submit(jobs.close)
            asyncio.run(_terminal(queued))
            assert queued.status == "failed" and not closing.done()
            assert "서버 종료" in (queued.error or "")
            with pytest.raises(RecommendQueueClosed):
                jobs.start(session_id="D", game="poe1", xml_text="", build_name="D")
            release.set()
            closing.result(timeout=5)
            assert a.status == b.status == "failed"
            assert a.snapshot()["runningCount"] == 0
            assert started.empty()
        finally:
            release.set()
            jobs.close()


def test_worker_slot_exhaustion_returns_503_server_busy() -> None:
    def saturated(_game: str) -> Engine:
        raise EngineStartupError("all 7 process-wide PoB worker slots are in use")

    app = create_app(engine_factory=saturated)
    with TestClient(app) as client:
        response = client.post(
            "/api/sessions/new",
            json={"game": "poe1", "name": "Busy", "className": "Witch"},
        )
        assert response.status_code == 503
        body = response.json()
        assert body["code"] == "server_busy"
        assert int(response.headers["Retry-After"]) == body["retryAfter"] > 0
        assert "슬롯" in body["error"]
