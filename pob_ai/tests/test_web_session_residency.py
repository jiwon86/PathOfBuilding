"""Durable builds release cold snapshots and preserve in-flight session identity."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
import time
from typing import Any
from weakref import ref

import pytest

from pob_ai.engine import Engine, EngineError, worker_status
from pob_ai.web.session_store import SessionStore
from pob_ai.web.sessions import WebSessionManager


def _wait_until_closed(engine: Engine) -> None:
    deadline = time.monotonic() + 5
    while not engine.closed and time.monotonic() < deadline:
        time.sleep(0.02)
    assert engine.closed


def test_idle_sessions_release_workers_without_interrupting_a_busy_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", str(worker_status()["active"] + 2))
    manager = WebSessionManager(session_store=SessionStore(tmp_path), idle_ttl=0.25)
    try:
        busy = manager.create_new(
            game="poe1", class_name="Witch", ascendancy="None", level=35
        )
        with manager.use_engine(busy) as active:
            active.set_level(42)
            with manager.use_engine(busy) as nested:
                assert nested is active
                assert manager.runtime_counts()["busyEngines"] == 1
            last_use = busy.updated_at
            other = manager.create_new(
                game="poe1", class_name="Witch", ascendancy="None", level=50
            )
            manager.edit(other, "character.patch", lambda engine: engine.set_level(51))
            assert other.engine is not None
            _wait_until_closed(other.engine)
            assert manager.runtime_counts()["busyEngines"] == 1
            assert manager.runtime_counts()["liveEngines"] == 1
            assert not active.closed

        assert busy.updated_at > last_use
        assert manager.runtime_counts()["busyEngines"] == 0
        _wait_until_closed(active)
        assert manager.runtime_counts()["liveEngines"] == 0
        with manager.use_engine(manager.get(busy.session_id)) as restored:
            assert restored.summary()["level"] == 42
        undone = manager.move_history(manager.get(other.session_id), "undo")
        assert undone["summary"]["level"] == 50
        manager.close_all()
        with manager.use_engine(manager.get(other.session_id)) as reopened:
            assert reopened.summary()["level"] == 50
        _wait_until_closed(reopened)
    finally:
        manager.close()


def test_disabled_expiry_and_failed_operation_reset_busy_count() -> None:
    manager = WebSessionManager(idle_ttl=0)
    try:
        session = manager.create_new(
            game="poe1", class_name="Witch", ascendancy="None", level=35
        )
        assert manager.runtime_counts()["sessionIdleTtlSec"] == 0
        session.updated_at = 0
        with pytest.raises(RuntimeError, match="interrupted"):
            with manager.use_engine(session) as engine:
                assert session.updated_at > 0
                assert manager.runtime_counts()["busyEngines"] == 1
                raise RuntimeError("interrupted")
        assert manager.runtime_counts()["busyEngines"] == 0
        session.updated_at = 0
        time.sleep(0.15)
        assert not engine.closed
    finally:
        manager.close()
    assert engine.closed


def test_release_reserves_capacity_for_a_worker_outside_the_session_manager(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline = worker_status()["active"]
    monkeypatch.setenv("POB_AI_MAX_WORKERS", str(baseline + 2))
    manager = WebSessionManager(session_store=SessionStore(tmp_path))
    try:
        assert manager.runtime_counts()["sessionIdleTtlSec"] == 900
        with Engine():
            session = manager.create_new(
                game="poe1", class_name="Witch", ascendancy="None", level=35
            )
            assert manager.runtime_counts()["liveEngines"] == 1
            with manager.use_engine(session) as active:
                active.set_level(36)

            def unavailable_snapshot(_engine: Engine) -> str:
                raise EngineError("snapshot unavailable")

            with monkeypatch.context() as failed_save:
                failed_save.setattr(Engine, "save_xml", unavailable_snapshot)
                with pytest.raises(EngineError, match="snapshot unavailable"):
                    manager.release_worker_slot()
            assert session.engine is active
            manager.release_worker_slot()
            capacity = worker_status()
            assert capacity["primaryLimit"] - capacity["active"] >= 1
            assert manager.runtime_counts()["liveEngines"] == 0
            with manager.use_engine(manager.get(session.session_id)) as restored:
                assert restored.summary()["level"] == 36
    finally:
        manager.close_all()


def test_committed_cold_sessions_are_collectible_and_reload_with_undo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "1")
    store = SessionStore(tmp_path, limit=500)
    manager = WebSessionManager(session_store=store)
    try:
        handles = []
        for level in (30, 40, 50, 60):
            session = manager.create_new(
                game="poe1", class_name="Witch", ascendancy="None", level=level
            )
            manager.edit(
                session, "character.patch", lambda engine: engine.set_level(level + 1)
            )
            handles.append((session.session_id, ref(session)))
        del session

        assert len(manager.list_sessions()) == 4
        assert [handle() is not None for _, handle in handles] == [False] * 3 + [True]

        sid = handles[0][0]
        simultaneous = Barrier(2)

        def lookup() -> object:
            simultaneous.wait(timeout=5)
            return manager.get(sid)

        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.submit(lookup), pool.submit(lookup)
            first = a.result(timeout=10)
            assert b.result(timeout=10) is first

        reloaded = manager.get(sid)
        assert reloaded is first
        assert reloaded.checkpoint().name == "New Build"
        assert manager.move_history(reloaded, "undo")["summary"]["level"] == 30
        manager.release_worker_slot()
        assert reloaded.engine is None
        assert manager.get(sid) is reloaded
        assert manager.close_session(sid)
        with pytest.raises(KeyError):
            reloaded.checkpoint()
        with pytest.raises(KeyError):
            manager.get(sid)
        assert manager.close_session(handles[1][0])
    finally:
        manager.close_all()


@pytest.mark.parametrize("durable", [False, True])
def test_passivated_native_changes_stay_resident_until_durably_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, durable: bool
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "1")
    store = SessionStore(tmp_path) if durable else None
    manager = WebSessionManager(session_store=store)
    try:
        session = manager.create_new(
            game="poe1", class_name="Witch", ascendancy="None", level=30
        )
        sid = session.session_id
        handle = ref(session)
        with manager.use_engine(session) as engine:
            engine.set_level(42)
        del session

        for _ in range(2):
            manager.release_worker_slot()
            retained = manager.get(sid)
            assert retained is handle()
            with manager.use_engine(retained) as engine:
                assert engine.summary()["level"] == 42
            del retained

        retained = manager.get(sid)
        manager.edit(retained, "character.patch", lambda engine: engine.set_level(43))
        manager.release_worker_slot()
        del retained
        assert (handle() is None) == durable
        with manager.use_engine(manager.get(sid)) as engine:
            assert engine.summary()["level"] == 43
    finally:
        manager.close_all()


@pytest.mark.parametrize("evict", [False, True])
def test_cold_lookup_cannot_publish_a_snapshot_removed_during_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, evict: bool
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "1")
    read, resume = Event(), Event()

    class PausedStore(SessionStore):
        def get(self, sid: str) -> dict[str, Any] | None:
            row = super().get(sid)
            read.set()
            if not resume.wait(timeout=15):
                raise TimeoutError("The test did not resume the SQLite snapshot lookup")
            return row

    manager = WebSessionManager(session_store=PausedStore(tmp_path, limit=1))
    try:
        session = manager.create_new(
            game="poe1", class_name="Witch", ascendancy="None", level=30
        )
        sid = session.session_id
        manager.release_worker_slot()
        del session

        with ThreadPoolExecutor(max_workers=1) as pool:
            lookup = pool.submit(manager.get, sid)
            try:
                assert read.wait(timeout=5)
                if evict:
                    manager.create_new(
                        game="poe1", class_name="Witch", ascendancy="None", level=31
                    )
                else:
                    assert manager.close_session(sid)
            finally:
                resume.set()
            with pytest.raises(KeyError):
                lookup.result(timeout=5)
    finally:
        manager.close_all()
