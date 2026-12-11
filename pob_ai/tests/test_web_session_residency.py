"""Durable builds release cold snapshots and preserve in-flight session identity."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import sys
from threading import Barrier, Event
import time
from types import SimpleNamespace
from typing import Any
from weakref import ref

import pytest

from pob_ai.engine import (
    Engine,
    EngineError,
    EngineStartupError,
    default_poe2_repo_root,
    worker_status,
)
from pob_ai.games import GameId
from pob_ai.web.session_store import SessionStore
from pob_ai.web.sessions import WebSession, WebSessionManager


def _wait_until_closed(engine: Engine) -> None:
    deadline = time.monotonic() + 5
    while not engine.closed and time.monotonic() < deadline:
        time.sleep(0.02)
    assert engine.closed


def _new_witch(manager: WebSessionManager, level: int) -> WebSession:
    return manager.create_new(
        game="poe1", class_name="Witch", ascendancy="None", level=level
    )


def test_waiter_uses_first_returned_worker_while_the_oldest_is_still_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", str(worker_status()["active"] + 2))
    manager = WebSessionManager(max_sessions=2, idle_ttl=0)
    held, release, arriving = Event(), Event(), Event()
    try:
        oldest, later = _new_witch(manager, 10), _new_witch(manager, 20)

        def hold_later() -> None:
            with manager.use_engine(later):
                held.set()
                assert release.wait(10)

        def arrive() -> WebSession:
            arriving.set()
            return _new_witch(manager, 30)

        with ThreadPoolExecutor(max_workers=2) as pool:
            with manager.use_engine(oldest) as first:
                holder = pool.submit(hold_later)
                try:
                    assert held.wait(3)
                    second = later.engine
                    third = pool.submit(arrive)
                    assert arriving.wait(3)
                    with pytest.raises(TimeoutError):
                        third.result(timeout=0.2)
                    release.set()
                    received = third.result(timeout=3)
                    assert received.engine is second and later.engine is None
                    assert first.summary()["level"] == 10
                finally:
                    release.set()
                holder.result(timeout=3)
    finally:
        manager.close()


def test_queued_openers_expire_without_evicting_the_saved_build(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path, limit=1)
    manager = WebSessionManager(
        max_sessions=1, session_store=store, idle_ttl=0, admission_timeout=0.5
    )
    try:
        original = _new_witch(manager, 12)
        start = Barrier(3)

        def arrive(level: int) -> None:
            start.wait(timeout=5)
            with pytest.raises(EngineStartupError, match="worker slots are in use"):
                manager.create_new_state(
                    game="poe1", class_name="Witch", ascendancy="None", level=level
                )

        with ThreadPoolExecutor(max_workers=2) as pool, manager.use_engine(original):
            requests = [pool.submit(arrive, level) for level in (20, 30)]
            start.wait(timeout=5)
            for request in requests:
                request.result(timeout=2)
            assert [row["sessionId"] for row in store.list_metadata()] == [
                original.session_id
            ]
        assert _new_witch(manager, 40).summary_cache["level"] == 40
    finally:
        manager.close()


def test_an_external_slot_can_return_while_the_only_live_build_is_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", str(worker_status()["active"] + 2))
    manager = WebSessionManager(max_sessions=2, idle_ttl=0)
    try:
        pinned = _new_witch(manager, 10)
        with (
            ThreadPoolExecutor(max_workers=1) as pool,
            manager.use_engine(pinned) as first,
        ):
            with Engine(game="poe1", workers=1):
                waiting = pool.submit(_new_witch, manager, 20)
                with pytest.raises(TimeoutError):
                    waiting.result(timeout=0.2)
            received = waiting.result(timeout=4)
            assert received.engine is not None and received.engine is not first
            assert first.summary()["level"] == 10
    finally:
        manager.close()


def test_private_dirty_limit_applies_only_to_an_idle_handoff_and_preserves_unsaved_xml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("POB_WORKER_MAX_PRIVATE_MB", raising=False)
    manager = WebSessionManager(
        max_sessions=1, session_store=SessionStore(tmp_path), idle_ttl=0
    )
    readings: list[Engine] = []
    dirty: int | None = None

    def sample(engine: Engine) -> int | None:
        readings.append(engine)
        return dirty

    monkeypatch.setattr(Engine, "private_dirty_bytes", sample)
    try:
        first = _new_witch(manager, 10)
        worker = first.engine
        assert worker is not None and not readings
        second = _new_witch(manager, 20)
        assert readings == [worker] and second.engine is worker
        dirty = 700 * 1024**2
        third = _new_witch(manager, 30)
        assert readings == [worker, worker] and third.engine is worker
        dirty += 1024
        manager.edit(third, "character.patch", lambda e: e.set_level(31))
        with manager.use_engine(third) as e:
            e.set_level(32)
            assert e.summary()["level"] == 32 and len(readings) == 2
        fresh = _new_witch(manager, 40)
        assert readings == [worker] * 3 and worker.closed
        assert fresh.engine is not None and fresh.engine is not worker
        dirty = None
        with manager.use_engine(manager.get(third.session_id)) as restored:
            assert restored.summary()["level"] == 32 and third.history.revision == 1
        assert manager.move_history(third, "undo")["summary"]["level"] == 30
    finally:
        manager.close()


def test_oversized_donors_are_replaced_one_at_a_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", str(worker_status()["active"] + 2))
    monkeypatch.setenv("POB_WORKER_MAX_PRIVATE_MB", "2")
    boots: list[Engine] = []
    replacing, resume = Event(), Event()

    def boot(game: GameId) -> Engine:
        if len(boots) == 2:
            replacing.set()
            assert resume.wait(10)
        engine = Engine(game=game, workers=1)
        boots.append(engine)
        return engine

    manager = WebSessionManager(max_sessions=2, engine_factory=boot, idle_ttl=0)
    try:
        first, second = _new_witch(manager, 10), _new_witch(manager, 20)
        first_worker, second_worker = first.engine, second.engine
        assert first_worker is not None and second_worker is not None
        monkeypatch.setattr(Engine, "private_dirty_bytes", lambda engine: 3 * 1024**2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(_new_witch, manager, 30)
            try:
                assert replacing.wait(3)
                b = pool.submit(_new_witch, manager, 40)
                with pytest.raises(TimeoutError):
                    b.result(timeout=0.2)
                assert first_worker.closed and not second_worker.closed
            finally:
                resume.set()
            assert a.result(timeout=5).summary_cache["level"] == 30
            assert b.result(timeout=5).summary_cache["level"] == 40
            assert second_worker.closed and len(boots) == 4
    finally:
        manager.close()


def test_worker_memory_reads_only_private_dirty_kib_and_tolerates_unavailable_procfs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pob_ai.engine import client

    rollup = tmp_path / "smaps_rollup"

    def proc_path(name: str) -> Path:
        assert re.fullmatch(r"/proc/[1-9][0-9]*/smaps_rollup", name)
        return rollup

    with Engine(game="poe1", workers=1) as native:
        observed = native.private_dirty_bytes()
        if sys.platform == "linux" and Path("/proc/self/smaps_rollup").is_file():
            assert observed is not None and observed > 0
        else:
            assert observed is None
        with monkeypatch.context() as procfs:
            procfs.setattr(client, "sys", SimpleNamespace(platform="linux"))
            procfs.setattr(client, "Path", proc_path)
            assert native.private_dirty_bytes() is None
            rollup.write_text(
                "Rss: 999 kB\nPrivate_Dirty: 27 kB\nPss_Dirty: 40 kB\n",
                encoding="ascii",
            )
            assert native.private_dirty_bytes() == 27 * 1024
            rollup.write_text("Private_Dirty: unavailable\n", encoding="ascii")
            assert native.private_dirty_bytes() is None
    assert native.private_dirty_bytes() is None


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
        def get(self, sid: str, *, touch: bool = True) -> dict[str, Any] | None:
            row = super().get(sid, touch=touch)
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


def test_handoff_resets_build_and_preserves_independent_history(tmp_path: Path) -> None:
    manager = WebSessionManager(
        max_sessions=1, session_store=SessionStore(tmp_path), idle_ttl=0
    )
    try:
        old = manager.create_new(
            game="poe1",
            class_name="Witch",
            ascendancy="None",
            level=35,
            name="Private first",
        )
        manager.edit(old, "character.patch", lambda e: e.set_level(41))
        with manager.use_engine(old) as native:
            native.set_skills([{"gems": [{"name": "Arc"}], "label": "private gems"}])
            native.equip("Helmet", unique="Goldrim")
            original = native.save_xml()
        new = manager.create_new(
            game="poe1",
            class_name="Ranger",
            ascendancy="None",
            level=9,
            name="Second",
        )
        assert old.engine is None and new.engine is native and not native.closed
        assert (
            new.summary_cache["level"] == 9
            and new.summary_cache["className"] == "Ranger"
        )
        assert new.history.revision == 0 and old.history.revision == 1
        assert all(
            marker not in new.xml
            for marker in ("private gems", "Goldrim", "Private first")
        )
        imported = manager.create_from_xml(new.xml, game="poe1", name="Third")
        assert imported.engine is native and new.engine is None
        assert imported.summary_cache["level"] == 9 and imported.history.revision == 0
        with manager.use_engine(manager.get(old.session_id)) as restored:
            assert restored is native
            assert old.xml == original and "private gems" in restored.save_xml()
            assert (
                "Goldrim" in restored.save_xml() and restored.summary()["level"] == 41
            )
        assert manager.move_history(old, "undo")["summary"]["level"] == 35
        with pytest.raises(EngineError):
            manager.create_from_xml("<not-a-pob-build/>", game="poe1")
        assert native.closed and old.engine is None
        with manager.use_engine(old) as replacement:
            assert replacement is not native and replacement.summary()["level"] == 35
    finally:
        manager.close()


def test_simultaneous_arrivals_share_one_native_boot_at_capacity(
    tmp_path: Path,
) -> None:
    boots: list[Engine] = []
    start = Barrier(5)

    def boot(game: GameId) -> Engine:
        engine = Engine(game=game, workers=1)
        boots.append(engine)
        return engine

    manager = WebSessionManager(
        max_sessions=1,
        engine_factory=boot,
        session_store=SessionStore(tmp_path),
        idle_ttl=0,
    )
    try:

        def arrive(i: int) -> str:
            start.wait(timeout=10)
            return manager.create_new(
                game="poe1",
                class_name="Witch",
                ascendancy="None",
                level=20 + i,
                name=f"User {i}",
            ).session_id

        with ThreadPoolExecutor(max_workers=5) as pool:
            ids = list(pool.map(arrive, range(5)))
        assert len(boots) == 1 and len(set(ids)) == 5
        for i, sid in enumerate(ids):
            with manager.use_engine(manager.get(sid)) as worker:
                assert worker is boots[0]
                assert (
                    worker.summary()["level"] == 20 + i
                    and worker.summary()["name"] == f"User {i}"
                )
    finally:
        manager.close()
    assert all(engine.closed for engine in boots)


def test_changed_install_and_cross_game_handoff_start_a_fresh_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pob_ai.web import sessions

    tree = tmp_path / "src" / "TreeData" / "inactive" / "tree.lua"
    tree.parent.mkdir(parents=True)
    tree.write_text("-- old")
    monkeypatch.setattr(sessions, "resolve_repo_root", lambda **_: tmp_path)
    manager = WebSessionManager(max_sessions=1, idle_ttl=0)
    try:

        def create(game: GameId) -> Engine:
            cls = "Witch" if game == "poe1" else "Sorceress"
            engine = manager.create_new(
                game=game, class_name=cls, ascendancy="None", level=10
            ).engine
            assert engine is not None
            return engine

        first = create("poe1")
        tree.write_text("-- changed after boot")
        updated = create("poe1")
        assert first.closed and updated is not first
        if (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file():
            other_game = create("poe2")
            assert updated.closed and other_game is not updated
    finally:
        manager.close()
