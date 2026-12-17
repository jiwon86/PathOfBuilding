"""Client side of the engine bridge for one build and its read-only calculation workers."""

from __future__ import annotations

import collections
import json
import os
import queue
import subprocess
import sys
import threading
from time import monotonic, perf_counter
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path
from types import EllipsisType
from typing import Any, Iterable, Iterator, Mapping, Sequence

from ._batch import MUTATIONS, WhatIfBatches
from ._workers import BUDGET, WorkerLease, available_memory, memory_slots, worker_limit
from pob_ai.games import (
    GameId,
    GameProfile,
    GameSelection,
    detect_game_from_checkout,
    get_profile,
)

from .build_input import extract_xml, normalize_poe2_xml
from .errors import (
    EngineClosedError,
    EngineCommandError,
    EngineCrashedError,
    EngineStartupError,
    EngineTimeoutError,
)

_PACKAGE_PARENT = Path(__file__).resolve().parents[2]
_NON_FINITE = {"inf": float("inf"), "-inf": float("-inf"), "nan": float("nan")}
_STDERR_LINES_KEPT = 200


def default_repo_root() -> Path:
    """The Path of Building checkout this package lives in."""
    return _PACKAGE_PARENT


def default_poe2_repo_root() -> Path:
    """기본 PathOfBuilding-PoE2 체크아웃 경로 (POB2_REPO_ROOT 환경변수 우선)."""
    env_path = os.environ.get("POB2_REPO_ROOT")
    if env_path:
        return Path(env_path).expanduser().resolve()
    return (_PACKAGE_PARENT / "pob_ai" / "out" / "PathOfBuilding-PoE2").resolve()


def resolve_repo_root(
    repo_root: str | os.PathLike[str] | None = None,
    *,
    game: GameSelection = "auto",
) -> Path:
    """game 선택과 repo_root 인자에서 실제 PoB 체크아웃 경로를 결정한다."""
    if repo_root is not None:
        return Path(repo_root).expanduser().resolve()
    if game == "poe2":
        return default_poe2_repo_root()
    return default_repo_root()


def _without_none(**params: Any) -> dict[str, Any]:
    return {name: value for name, value in params.items() if value is not None}


def _restore_non_finite(value: Any) -> Any:
    """Stat maps carry non-finite numbers as the strings "inf", "-inf" and "nan"; turn them back."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("stats", "minionStats") and isinstance(item, dict):
                for name, stat in item.items():
                    if isinstance(stat, str) and stat in _NON_FINITE:
                        item[name] = _NON_FINITE[stat]
            else:
                _restore_non_finite(item)
    elif isinstance(value, list):
        for item in value:
            _restore_non_finite(item)
    return value


_primary_admission: ContextVar[tuple[float, bool] | None] = ContextVar(
    "pob_primary_admission", default=None
)


class Engine:
    """A running Path of Building calculation engine holding at most one build.

    The primary worker owns the build. Commands are synchronous and serialized across callers.
    Large what-if batches may use replicas. Set ``workers`` to cap total workers from 1 to 12,
    or use ``accelerated=False`` for serial reference calculations. Close the engine to release all workers.

    A command that Path of Building rejects raises ``EngineCommandError`` and leaves the build as it
    was. A worker that dies or stops answering raises ``EngineCrashedError`` or ``EngineTimeoutError``;
    the build it held is gone and a new ``Engine`` has to be created.
    """

    def __init__(
        self,
        repo_root: str | os.PathLike[str] | None = None,
        *,
        game: GameSelection = "auto",
        startup_timeout: float = 120.0,
        request_timeout: float = 300.0,
        accelerated: bool = True,
        workers: int | None = None,
        wait_for_worker: bool = True,
        _lease: WorkerLease | None = None,
    ) -> None:
        if workers is not None and (type(workers) is not int or not 1 <= workers <= 12):
            raise ValueError("workers must be between 1 and 12")
        if game not in ("auto", "poe1", "poe2"):
            raise ValueError(f"game must be 'auto', 'poe1', or 'poe2' (got {game!r})")
        self._accelerated = accelerated
        self._ambiguous_uniques: frozenset[str] | None = None
        self._startup_timeout = startup_timeout
        self._revision = 0
        self._state_lock = threading.RLock()
        budget = worker_limit()
        self._batches = WhatIfBatches(min(workers or budget, budget), workers is None)
        self._repo_root = resolve_repo_root(repo_root, game=game)
        # The checkout names its game; the worker is told it and never infers it from versions.
        try:
            checkout_game = detect_game_from_checkout(self._repo_root)
        except ValueError as error:
            raise EngineStartupError(str(error)) from error
        if game != "auto" and checkout_game != game:
            raise EngineStartupError(
                f"requested game={game!r}, but the checkout at {self._repo_root} is "
                f"Path of Building for {checkout_game!r}"
            )
        #: Seconds a command may take before the worker is stopped. May be changed between commands.
        self.request_timeout = request_timeout
        self._lock = threading.Lock()
        self._messages: queue.Queue[bytes | None] = queue.Queue()
        self._stderr_tail: collections.deque[str] = collections.deque(
            maxlen=_STDERR_LINES_KEPT
        )
        self._next_id = 0
        self._closed = False
        startup_started = perf_counter()
        capacity_timeout = startup_timeout
        admission = _primary_admission.get()
        if admission is not None and _lease is None:
            deadline, allow_wait = admission
            capacity_timeout = min(startup_timeout, deadline - monotonic())
            if capacity_timeout <= 0:
                raise EngineStartupError("interactive worker slots are in use")
            wait_for_worker = wait_for_worker and allow_wait
        self._lease = _lease or BUDGET.primary(capacity_timeout, wait=wait_for_worker)
        if admission is not None and _lease is None and monotonic() >= admission[0]:
            self._lease.release()
            raise EngineStartupError("interactive worker slots are in use")
        try:
            self._process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "pob_ai.engine.worker",
                    "--repo-root",
                    str(self._repo_root),
                    "--game",
                    checkout_game,
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=_PACKAGE_PARENT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except BaseException:
            self._lease.release()
            raise
        self._threads = [
            threading.Thread(
                target=self._pump_messages, name="pob-ai-engine-stdout", daemon=True
            ),
            threading.Thread(
                target=self._pump_diagnostics, name="pob-ai-engine-stderr", daemon=True
            ),
        ]
        try:
            for thread in self._threads:
                thread.start()
            message = self._next_message(startup_timeout)
            if message.get("event") != "ready":
                raise EngineStartupError(
                    self._with_diagnostics(str(message.get("error", message)))
                )
            #: Versions and data volumes reported by the engine (see ``engine.info``).
            self.info: dict[str, Any] = self.call("engine.info")
            #: 이 워커가 구동 중인 게임 식별자 ("poe1" 또는 "poe2"): 체크아웃이 정하고 워커가 보고한다.
            self.game: GameId = checkout_game
            #: 현재 게임에 해당하는 불변 GameProfile.
            self.profile: GameProfile = get_profile(checkout_game)
            self._batches.startup_seconds = perf_counter() - startup_started
            self._lease.ready()
            if _lease is None:
                BUDGET.register(self)
        except (EngineCrashedError, EngineTimeoutError) as error:
            self._terminate()
            raise EngineStartupError(str(error)) from error
        except BaseException:
            self._terminate()
            raise

    # ------------------------------------------------------------------------------------------
    # Process plumbing
    # ------------------------------------------------------------------------------------------

    def _pump_messages(self) -> None:
        assert self._process.stdout is not None
        for line in self._process.stdout:
            self._messages.put(line)
            del line  # A preview can echo private item lines. Don't hold them until the next read.
        self._messages.put(None)

    def _pump_diagnostics(self) -> None:
        assert self._process.stderr is not None
        for line in self._process.stderr:
            self._stderr_tail.append(line.decode("utf-8", "replace").rstrip())

    def _with_diagnostics(self, message: str) -> str:
        tail = "\n".join(self._stderr_tail)
        return f"{message}\n--- engine output ---\n{tail}" if tail else message

    def disable_diagnostic_tail(self) -> None:
        """Exclude process-wide stderr from errors after a worker changes owners."""
        # The stderr reader runs independently. Late output may still belong to the old build.
        self._stderr_tail = collections.deque(maxlen=0)

    @staticmethod
    @contextmanager
    def worker_admission(deadline: float, *, wait: bool) -> Iterator[None]:
        """Bound primary-slot waits inside a factory without limiting native startup."""
        outer = _primary_admission.get()
        if outer is not None:
            deadline, wait = min(deadline, outer[0]), wait and outer[1]
        token = _primary_admission.set((deadline, wait))
        try:
            yield
        finally:
            _primary_admission.reset(token)

    def private_dirty_bytes(self) -> int | None:
        """Private dirty resident memory of this worker, when Linux exposes its rollup."""
        if sys.platform != "linux" or self.closed or self._process.poll() is not None:
            return None
        try:
            with Path(f"/proc/{self._process.pid}/smaps_rollup").open(
                encoding="ascii"
            ) as stream:
                for line in stream:
                    if line.startswith("Private_Dirty:"):
                        fields = line.split()
                        if (
                            len(fields) == 3
                            and fields[2] == "kB"
                            and fields[1].isdecimal()
                        ):
                            return int(fields[1]) * 1024
                        break
        except OSError:
            pass  # The OS can restrict procfs or the process can exit between reads.
        return None

    def _terminate(self) -> None:
        self._closed = True
        if self._process.poll() is None:
            self._process.kill()
        self._process.wait()
        self._lease.release()
        for stream in (self._process.stdin, self._process.stdout, self._process.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass

    def _next_message(self, timeout: float) -> dict[str, Any]:
        try:
            line = self._messages.get(timeout=timeout)
        except queue.Empty:
            self._terminate()
            raise EngineTimeoutError(
                self._with_diagnostics(
                    f"the engine did not answer within {timeout:g} seconds and was stopped"
                )
            ) from None
        if line is None:
            exit_code = self._process.wait()
            self._terminate()
            raise EngineCrashedError(
                self._with_diagnostics(
                    f"the engine worker exited with code {exit_code}"
                )
            )
        try:
            message = json.loads(line)
        except ValueError:
            self._terminate()
            raise EngineCrashedError(
                self._with_diagnostics(
                    f"the engine worker sent something that is not JSON: {line[:200]!r}"
                )
            ) from None
        if not isinstance(message, dict):
            self._terminate()
            raise EngineCrashedError(
                self._with_diagnostics(
                    "the engine worker sent a JSON value that is not an object"
                )
            )
        if message.get("event") == "fatal":
            self._terminate()
            raise EngineCrashedError(
                self._with_diagnostics(
                    f"the engine bridge failed: {message.get('error')}"
                )
            )
        return message

    def call(self, command: str, /, **params: Any) -> Any:
        """Run one bridge command and return its result.

        The convenience methods below are thin wrappers around this.
        """
        with self._state_lock:
            if self._closed:
                raise EngineClosedError("the engine has been closed")
            if command in ("build.new", "build.import_code", "build.load_xml") and any(
                self._batches.replicas
            ):
                self._batches.trim_under_pressure(available_memory(), replacing=True)
            if (
                command == "calc.what_if"
                and self._accelerated
                and params.get("noInputCache") is not True
                and isinstance(params.get("cases"), list)
            ):
                cases = params.pop("cases")
                return self._batches.evaluate(
                    self, cases, {**params, "accelerate": True}
                )
            if (
                command == "items.candidates"
                and self._accelerated
                and isinstance(params.get("items"), list)
                and len(params["items"]) >= 48
                and self._batches.workers > 1
            ):
                items = params.pop("items")
                return self._batches.inspect_items(self, items, params)
            start = perf_counter()
            result = self._request(command, **params)
            if command in MUTATIONS:
                self._revision += 1
                if self._accelerated:
                    self._batches.changed(
                        command, params, perf_counter() - start, self.request_timeout
                    )
            return result

    @property
    def accelerated(self) -> bool:
        """동일한 빌드 상태에서 계산한 탐색 결과를 재사용할 수 있는가."""
        return self._accelerated

    @property
    def revision(self) -> int:
        """이 엔진에서 성공적으로 적용한 빌드 변경 명령의 일련번호."""
        return self._revision

    def _replica(self, *, reserve: int = 0) -> Engine | None:
        lease = BUDGET.replica(reserve=reserve)
        if lease is None:
            return None
        try:
            return Engine(
                self._repo_root,
                startup_timeout=self._startup_timeout,
                request_timeout=self.request_timeout,
                accelerated=False,
                workers=1,
                _lease=lease,
            )
        except BaseException:
            lease.release()
            raise

    def _can_split_item_lookup(self, command: str, cases: list[Any]) -> bool:
        specs = (
            (case.get("item") for case in cases if isinstance(case, dict))
            if command == "calc.what_if"
            else cases
        )
        titles = {
            title.lower()
            for spec in specs
            if isinstance(spec, dict) and isinstance(title := spec.get("unique"), str)
        }
        if not titles:
            return True
        if self._ambiguous_uniques is None:
            self._ambiguous_uniques = frozenset(
                self._request("items.ambiguous_uniques")["titles"]
            )
        # Multiple native bases can share a title. Leave that lookup on the original worker.
        return self._ambiguous_uniques.isdisjoint(titles)

    def _trim_idle_replicas(self) -> bool:
        if not self._state_lock.acquire(blocking=False):
            return False
        try:
            if any(self._batches.replicas):
                self._batches.close()
                return True
            return False
        finally:
            self._state_lock.release()

    def _request(self, command: str, /, **params: Any) -> Any:
        with self._lock:
            if self._closed:
                raise EngineClosedError("the engine has been closed")
            # 복제본에 재생할 원래 명령은 유지하고, 전송 직전에만 공유 코드와
            # 세션 XML을 같은 경로로 정규화한다.
            if command == "build.import_code" and self.game == "poe2":
                if isinstance(params.get("code"), str):
                    try:
                        params["xml"] = extract_xml(params.pop("code"), code_only=True)
                    except ValueError as exc:
                        raise EngineCommandError("invalid_argument", str(exc)) from exc
                    command = "build.load_xml"
            if command == "build.load_xml" and self.game == "poe2":
                if isinstance(params.get("xml"), str):
                    try:
                        params["xml"] = normalize_poe2_xml(params["xml"])
                    except ValueError as exc:
                        raise EngineCommandError("build_load_failed", str(exc)) from exc
            self._next_id += 1
            request_id = self._next_id
            request = json.dumps(
                {"id": request_id, "command": command, "params": params},
                ensure_ascii=False,
                allow_nan=False,
            )
            try:
                assert self._process.stdin is not None
                self._process.stdin.write(request.encode("utf-8") + b"\n")
                self._process.stdin.flush()
            except OSError:
                exit_code = self._process.wait()
                self._terminate()
                raise EngineCrashedError(
                    self._with_diagnostics(
                        f"the engine worker exited with code {exit_code}"
                    )
                ) from None
            message = self._next_message(self.request_timeout)
            if message.get("id") != request_id:
                self._terminate()
                raise EngineCrashedError(
                    self._with_diagnostics(
                        f"the engine answered out of order: {message!r}"
                    )
                )
        if not message.get("ok"):
            error = message.get("error") or {}
            rejected = EngineCommandError(
                str(error.get("code", "internal")),
                str(
                    error.get(
                        "message", "the engine reported an error without a message"
                    )
                ),
                error.get("details"),
                error.get("traceback"),
            )
            if (
                command == "tree.batch"
                and rejected.code == "tree_batch_rollback_failed"
            ):
                self._terminate()
                self._batches.close()
                raise EngineCrashedError(rejected.message) from rejected
            raise rejected
        result = message.get("result")
        return _restore_non_finite(result) if command.startswith("calc.") else result

    def close(self) -> None:
        """Stop the worker. Closing twice is fine."""
        with self._state_lock:
            self._batches.close()
            self._close_primary()

    def _close_primary(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                assert self._process.stdin is not None
                self._process.stdin.close()
            except OSError:
                pass
            try:
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()
            self._lease.release()
            for thread in self._threads:
                thread.join(timeout=5)
            for stream in (self._process.stdout, self._process.stderr):
                if stream is not None:
                    stream.close()

    def __enter__(self) -> "Engine":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    @property
    def closed(self) -> bool:
        """True once the engine was closed or its worker was stopped after a failure."""
        return self._closed

    @property
    def console_tail(self) -> list[str]:
        """The most recent lines Path of Building printed to its console."""
        return list(self._stderr_tail)

    # ------------------------------------------------------------------------------------------
    # Builds
    # ------------------------------------------------------------------------------------------

    def new_build(self, name: str | None = None) -> dict[str, Any]:
        """Start an empty build on the latest passive tree and return its summary."""
        return self.call("build.new", **_without_none(name=name))

    def load_xml(self, xml: str, name: str | None = None) -> dict[str, Any]:
        """Load a build from Path of Building XML and return its summary."""
        return self.call("build.load_xml", **_without_none(xml=xml, name=name))

    def save_xml(self) -> str:
        """The active build as Path of Building XML."""
        return self.call("build.save_xml")["xml"]

    def core_template(
        self, kept_supports: Iterable[str] = (), pinned_slots: Iterable[str] = ()
    ) -> str:
        """같은 트리 버전에서 주 스킬과 지정한 보조 젬을 보존하는 빈 빌드 XML."""
        return self.call(
            "build.core_template",
            supports=list(kept_supports),
            slots=list(pinned_slots),
        )["xml"]

    def import_code(self, code: str, name: str | None = None) -> dict[str, Any]:
        """Load a build from a Path of Building share code and return its summary."""
        return self.call("build.import_code", **_without_none(code=code, name=name))

    def export_code(self) -> str:
        """The active build as a share code that Path of Building's "Import from code" accepts."""
        return self.call("build.export_code")["code"]

    def export_poe2_build(
        self,
        *,
        name: str | None = None,
        author: str | None = None,
        description: str | None = None,
        lang: str | None = None,
    ) -> dict[str, Any]:
        """활성 PoE 2 빌드를 인게임 Build Planner(`.build` JSON) 형식으로 내보낸다."""
        return self.call(
            "build.export_poe2_build",
            **_without_none(name=name, author=author, description=description, lang=lang),
        )

    def import_poe2_build(
        self, build_data: dict[str, Any], *, name: str | None = None
    ) -> dict[str, Any]:
        """PoE 2 인게임 Build Planner(`.build` JSON) 데이터를 엔진 빌드로 복원한다."""
        return self.call(
            "build.import_poe2_build",
            **_without_none(build=build_data, name=name),
        )

    def party_export(self) -> dict[str, Any]:
        """현재 빌드의 정식 파티 채널과 링크별 버프 효과 백분율."""
        return self.call("party.export")

    def set_party(
        self,
        buffs: Mapping[str, str],
        *,
        modifiers: Sequence[str] = (),
        guard_life: int = 0,
        guard_rate: int = 0,
        export: bool = True,
    ) -> None:
        """파티 탭과 동반자 전용 설정 그룹을 바꾸고 다른 사용자 설정은 보존한다."""
        self.call(
            "party.set",
            buffs=dict(buffs),
            modifiers=list(modifiers),
            guardLife=guard_life,
            guardRate=guard_rate,
            export=export,
        )

    @contextmanager
    def isolated_copy(self, *, workers: int | None = None) -> Iterator[Engine]:
        """A separate worker on the same PoB installation holding this build's saved state."""
        with self._state_lock:
            self._batches.close()
            name, xml = self.summary()["name"], self.save_xml()
        with Engine(
            self._repo_root,
            startup_timeout=self._startup_timeout,
            request_timeout=self.request_timeout,
            accelerated=self.accelerated,
            workers=(None if self._batches.automatic else self._batches.workers)
            if workers is None
            else workers,
        ) as other:
            other.load_xml(xml, name)
            yield other

    def parallel_copy_limits(self, requested: int) -> tuple[int, int]:
        """원본을 보관하며 병렬로 실행할 독립 빌드 수와 빌드별 계산 워커 상한."""
        if requested < 1:
            raise ValueError("at least one parallel copy is required")
        with self._state_lock:
            self._batches.close()
            budget = worker_limit()
            with BUDGET.condition:
                outer = max(
                    1,
                    min(
                        requested,
                        budget - 1,
                        max(2, budget) - BUDGET.active,
                        memory_slots(available_memory()) - BUDGET.starting,
                    ),
                )
        return outer, min(self._batches.workers, max(1, budget // requested))

    @contextmanager
    def trial_workers(
        self,
        max_additional: int,
        *,
        items: list[dict[str, Any]],
    ) -> Iterator[tuple[Engine, ...]]:
        """Open optional workers for trials that load and mutate their own build checkpoints.

        Honor this engine's concurrency setting and keep a process-wide slot available for
        interactive builds while the caller holds the workers.
        """
        workers: list[Engine] = []
        with ExitStack() as cleanup:
            count = min(max_additional, self._batches.workers - 1)
            if self.accelerated and count > 0:
                with self._state_lock:
                    if self._can_split_item_lookup("items.candidates", items):
                        self._batches.close()
                        for _ in range(count):
                            worker = self._replica(reserve=1)
                            if worker is None:
                                break
                            workers.append(cleanup.enter_context(worker))
            yield tuple(workers)

    def summary(self) -> dict[str, Any]:
        """Name, class, level and passive point usage of the active build."""
        return self.call("build.summary")

    def set_name(self, name: str) -> dict[str, Any]:
        """Update the active build's display name without saving or reloading it."""
        return self.call("build.set_name", name=name)

    def classes(self) -> dict[str, Any]:
        """Classes, ascendancies and secondary ascendancies of the active build's passive tree."""
        return self.call("build.classes")

    def set_class(
        self,
        class_name: str,
        ascendancy: str | None = None,
        secondary_ascendancy: str | None = None,
        *,
        connect: bool = False,
    ) -> dict[str, Any]:
        """Set the class and optional ascendancies. Omitting the main ascendancy clears it.

        With ``connect=True``, use PoB's Connect Path and retain the selected skill if it survives.
        The summary includes sorted ``connected`` and ``deallocated`` passive IDs and, if the skill
        changes, its names under ``mainSkillChanged``. The path may exceed the passive point budget.
        ``displaced`` lists the item slots the change emptied (see ``set_tree``).
        """
        return self.call(
            "build.set_class",
            **_without_none(
                className=class_name,
                ascendClassName=ascendancy,
                secondaryAscendClassName=secondary_ascendancy,
                connect=connect,
            ),
        )

    def set_level(self, level: int) -> dict[str, Any]:
        """Set the character level (1-100)."""
        return self.call("build.set_level", level=level)

    def presets(self) -> dict[str, Any]:
        """The build's loadouts and the tree specs, skill sets, item sets and config sets they combine.

        ``loadouts`` are the entries of PoB's loadout dropdown, each with ``name`` (colour codes
        removed), ``rawName`` and the ``specId``, ``skillSetId``, ``itemSetId`` and ``configSetId``
        it selects. ``activeLoadout`` and ``activeLoadoutRaw`` name the loadout whose four sets are
        all active, or are ``None``. ``treeSpecs`` (ids from 1 in PoB's order), ``skillSets``,
        ``itemSets`` and ``configSets`` (PoB's set ids in its order) mark the active one and are
        followed by its id (``activeTreeSpecId`` and so on). A tree spec gives its class,
        ascendancy, tree version, ``nodeCount`` and ``ascendancyNodeCount``; a skill set its
        ``groupCount``.
        """
        return self.call("build.presets")

    def select_preset(
        self,
        *,
        loadout: str | None = None,
        tree_spec_id: int | None = None,
        skill_set_id: int | None = None,
        item_set_id: int | None = None,
        config_set_id: int | None = None,
    ) -> dict[str, Any]:
        """Switch to a loadout, to single sets by id, or to a loadout with some sets replaced.

        ``loadout`` is a loadout's ``rawName`` or ``name`` from :meth:`presets`. The build is
        recalculated; an automatic character level follows the new tree's points. Returns the
        ``summary``, the ``presets`` and ``displaced``: the item slots whose item the new sets hold
        but Path of Building took out. A call naming nothing raises :class:`ValueError`; a loadout
        or id the build does not have raises :class:`EngineCommandError` (``invalid_argument``).
        Either way the build is left as it was.
        """
        if (
            loadout is None
            and tree_spec_id is None
            and skill_set_id is None
            and item_set_id is None
            and config_set_id is None
        ):
            raise ValueError("select_preset needs a loadout or at least one set id")
        return self.call(
            "build.select_preset",
            **_without_none(
                loadout=loadout,
                treeSpecId=tree_spec_id,
                skillSetId=skill_set_id,
                itemSetId=item_set_id,
                configSetId=config_set_id,
            ),
        )

    def manage_preset(
        self,
        *,
        scope: str,
        action: str,
        name: str | None = None,
        target_id: int | None = None,
        target_loadout: str | None = None,
        keep_class: bool = True,
        activate: bool = True,
    ) -> dict[str, Any]:
        """통합 프리셋(Loadout) 및 개별 탭 세트를 생성·복제·이름 변경·삭제한다."""
        return self.call(
            "build.manage_preset",
            **_without_none(
                scope=scope,
                action=action,
                name=name,
                targetId=target_id,
                targetLoadout=target_loadout,
                keepClass=keep_class,
                activate=activate,
            ),
        )

    # ------------------------------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------------------------------

    def config_options(self, *, visibility: bool = False) -> list[dict[str, Any]]:
        """Every Configuration option, optionally with the game references that control its visibility."""
        return self.call(
            "config.options", **_without_none(visibility=visibility or None)
        )["options"]

    def get_config(self, *, include_view: bool = False) -> dict[str, Any]:
        """Current values, placeholders and custom modifier text of the active config set.

        ``values`` holds every option that has a value, the defaults a new build starts with
        included; ``changed`` only those that differ from their option's default.
        With ``include_view``, also return live control visibility, active set,
        custom modifier groups and the build's unchecked combat conditions.
        """
        return self.call(
            "config.get", **_without_none(includeView=include_view or None)
        )

    def config_tooltip(self, option_id: str) -> dict[str, Any]:
        """Read the native tooltip for one configuration row in the current build."""
        return self.call("config.tooltip", optionId=option_id)

    def validate_custom_mods(
        self,
        *,
        custom_mods: str | None = None,
        custom_mods_blocks: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Validate active modifier lines without changing the build."""
        return self.call(
            "config.validate_custom_mods",
            **_without_none(
                customMods=custom_mods, customModsBlocks=custom_mods_blocks
            ),
        )

    def config_condition_checks(self) -> list[dict[str, Any]]:
        """Unchecked native Recently/Infusion options that the player calculation uses."""
        return self.call("config.condition_checks")["checks"]

    def set_config(
        self,
        values: Mapping[str, Any] | None = None,
        custom_mods: str | None = None,
        *,
        custom_mods_blocks: Sequence[Mapping[str, Any]] | None = None,
        line_numbers: bool = False,
    ) -> dict[str, Any]:
        """Change values and custom modifiers in the active set. None restores a value's default.

        A block list retains names, enabled flags and order. Replacing flat text across
        several enabled blocks archives the originals and creates one active block.
        ``line_numbers`` includes the positions of invalid lines in flat-text errors.
        """
        return self.call(
            "config.set",
            **_without_none(
                values=dict(values) if values else None,
                customMods=custom_mods,
                customModsBlocks=custom_mods_blocks,
                lineNumbers=line_numbers or None,
            ),
        )

    # ------------------------------------------------------------------------------------------
    # Skills
    # ------------------------------------------------------------------------------------------

    def get_skills(
        self,
        *,
        applied_supports: bool = False,
        include_tooltips: bool = False,
        include_support_state: bool = False,
    ) -> dict[str, Any]:
        """Socket groups with optional equipped gem tooltips and native support state."""
        return self.call(
            "skills.get",
            **_without_none(
                appliedSupports=applied_supports or None,
                includeTooltips=include_tooltips or None,
                includeSupportState=include_support_state or None,
            ),
        )

    def compatible_supports(
        self, group: int, *, replace_index: int | None = None
    ) -> dict[str, Any]:
        """Check the live skills of a socket group against the native support catalogue."""
        return self.call(
            "skills.compatible_supports",
            group=group,
            **_without_none(replaceIndex=replace_index),
        )

    def gem_tooltip(
        self,
        name: str,
        *,
        level: int | None = None,
        quality: int | None = None,
        support: bool | None = None,
    ) -> dict[str, Any]:
        """Read one catalogue gem's tooltip without socketing it."""
        return self.call(
            "skills.gem_tooltip",
            **_without_none(name=name, level=level, quality=quality, support=support),
        )

    def gems(
        self,
        support: bool | None = None,
        *,
        types: bool = False,
        requirements: bool = False,
    ) -> list[dict[str, Any]]:
        """The gem catalogue, optionally with native skill types and ordered support type expressions."""
        return self.call(
            "skills.gems",
            **_without_none(
                support=support,
                types=(types or requirements) or None,
                requirements=requirements or None,
            ),
        )["gems"]

    def set_skills(
        self, groups: Sequence[Mapping[str, Any]], main_socket_group: int = 1
    ) -> dict[str, Any]:
        """Replace all socket groups. A group is ``{"gems": [{"name": ...}, ...], "slot": ..., "label": ...}``."""
        return self.call(
            "skills.set", groups=list(groups), mainSocketGroup=main_socket_group
        )

    def add_skill_groups(self, groups: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Append linked gem groups, retaining imported settings and the selected skill.

        Preview each group's full spec with ``what_if([{"addGroup": group}])``.
        """
        return self.call("skills.add_groups", groups=list(groups))

    def select_skill_group(
        self, group: int, *, include_in_full_dps: bool | None = None
    ) -> dict[str, Any]:
        """기존 젬 설정을 보존하며 해당 그룹의 스킬 비용과 피해를 계산한다."""
        return self.call(
            "skills.select_group",
            group=group,
            **_without_none(includeInFullDPS=include_in_full_dps),
        )

    def set_group_weapon_sets(
        self, group: int, weapon_sets: Sequence[int]
    ) -> dict[str, Any]:
        """PoE 2에서 기존 스킬 그룹 하나를 지정된 해금 무기 세트에 연결한다."""
        return self.call(
            "skills.set_group_weapon_sets", group=group, weaponSets=list(weapon_sets)
        )

    def change_gem(
        self,
        group: int,
        index: int,
        name: str | None,
        *,
        quality: int = 0,
        level: int | None = None,
        slot: str | None = None,
        skill_part: int | None = None,
        count: int | None = None,
    ) -> dict[str, Any]:
        """Replace, append or remove a gem in place. Index 1 in the next group creates a
        standalone group at the optional equipment slot. Existing groups retain their settings.
        """
        return self.call(
            "skills.change_gem",
            group=group,
            index=index,
            name=name,
            quality=quality,
            **_without_none(level=level, slot=slot, skillPart=skill_part, count=count),
        )

    def patch_gem(
        self,
        group: int,
        index: int,
        name: str | None | EllipsisType = ...,
        *,
        level: int | None = None,
        quality: int | None = None,
        enabled: bool | None = None,
        count: int | None = None,
        skill_part: int | None = None,
        support: bool | None = None,
    ) -> dict[str, Any]:
        """Edit one socket. Omit the name to keep its gem or pass None to remove it."""
        changes = _without_none(
            level=level,
            quality=quality,
            enabled=enabled,
            count=count,
            skillPart=skill_part,
            support=support,
        )
        if name is not ...:
            changes["name"] = name
        return self.call(
            "skills.change_gem", group=group, index=index, patch=True, **changes
        )

    # ------------------------------------------------------------------------------------------
    # 패시브 트리
    # ------------------------------------------------------------------------------------------

    def anoints(self) -> list[dict[str, Any]]:
        """Oil-recipe notables in the active tree, including Blight-only notables."""
        return self.call("tree.anoints")["nodes"]

    def cluster_nodes(self, socket: int) -> list[dict[str, Any]]:
        """Passives and nested sockets generated by the jewel in one outer socket."""
        return self.call("tree.cluster_nodes", socket=socket)["nodes"]

    def tree_layout(self, *, include_dynamic: bool = False) -> dict[str, Any]:
        """Node geometry, adjacency and ascendancy artwork placement for the active tree."""
        return self.call("tree.layout", includeDynamic=include_dynamic)

    def allocated_tree(self) -> dict[str, Any]:
        """Allocated nodes, passive points, and configured and dormant weapon-set assignments."""
        return self.call("tree.nodes", allocated=True)

    def nodes(
        self,
        allocated: bool | None = None,
        types: Iterable[str] | None = None,
        max_path_dist: int | None = None,
        paths: bool = False,
        ascendancy: str | None = None,
        *,
        refund_metadata: bool = False,
    ) -> list[dict[str, Any]]:
        """Passive nodes with their current state, optionally filtered.

        ``pathDist`` is the number of points it takes to allocate a node (absent when it cannot be
        reached); jewel sockets carry ``clusterJewelSize`` when they take cluster jewels. Passives that
        a cluster jewel adds are listed while that jewel sits in an allocated socket. ``paths`` adds
        to every node that can be allocated the ``path`` of nodes ``allocate`` would take for it,
        the node itself last. ``refund_metadata`` adds native parsed ``modifiers`` for allocated
        nodes, conditional effects dormant in the current main skill calculation,
        and the owning socket of a node created by a cluster jewel.
        """
        return self.call(
            "tree.nodes",
            **_without_none(
                allocated=allocated,
                types=list(types) if types is not None else None,
                maxPathDist=max_path_dist,
                paths=paths or None,
                ascendancy=ascendancy,
                refundMetadata=refund_metadata or None,
            ),
        )["nodes"]

    def set_tree(
        self,
        nodes: Iterable[int],
        mastery_effects: Mapping[int, int] | None = None,
        class_name: str | None = None,
        ascendancy: str | None = None,
    ) -> dict[str, Any]:
        """Replace the whole passive allocation; fails without changes if any node cannot be allocated.

        ``nodes`` is every passive to allocate, cluster jewel passives included. Start nodes follow
        from the class and are not listed. ``displaced`` lists the item slots the change emptied:
        PoE2 empties the active off hand when the tree stops granting the keystone it relies on
        (Giant's Blood, Instruments of Power, Lord of the Wilds).
        """
        effects = (
            {str(node_id): effect for node_id, effect in mastery_effects.items()}
            if mastery_effects
            else None
        )
        return self.call(
            "tree.set",
            **_without_none(
                nodes=list(nodes),
                masteryEffects=effects,
                className=class_name,
                ascendClassName=ascendancy,
            ),
        )

    def set_weapon_set(self, weapon_set: int) -> dict[str, Any]:
        """Switch the active weapon set, including PoE 2's unlocked third set.

        The summary's ``displaced`` lists any item slots PoB emptied in doing so.
        """
        return self.call("build.set_weapon_set", weaponSet=weapon_set)

    def allocate(
        self,
        node_id: int,
        mastery_effect: int | None = None,
        *,
        attribute: str | None = None,
        attribute_index: int | None = None,
        variant_effect: int | None = None,
        weapon_set: int | None = None,
    ) -> dict[str, Any]:
        """Allocate a node the way a click in Path of Building does.

        That is the node with the shortest path to it, or the node alone when a jewel such as Intuitive
        Leap covers it. The result lists what was ``allocated`` (the node last) and what was
        ``deallocated`` in turn (the other option of a multiple choice passive), and ``displaced`` the
        item slots PoB emptied (see ``set_tree``).
        For PoE2, ``attribute``/``attribute_index`` picks an unlocked travel option,
        ``variant_effect`` selects an effect ID from ``variantOptions``, and
        ``weapon_set`` selects Common (0) or an unlocked set.
        """
        return self.call(
            "tree.allocate",
            **_without_none(
                nodeId=node_id,
                masteryEffect=mastery_effect,
                attribute=attribute,
                attributeIndex=attribute_index,
                variantEffect=variant_effect,
                weaponSet=weapon_set,
            ),
        )

    def deallocate(self, node_id: int) -> dict[str, Any]:
        """Deallocate a node and everything that depends on it.

        The result lists the passives ``deallocated`` and the item slots PoB emptied as a consequence
        under ``displaced``: in PoE2, the active off hand once Giant's Blood no longer lets it hold a
        two-handed weapon, for example.
        """
        return self.call("tree.deallocate", nodeId=node_id)

    def apply_tree_batch(self, ops: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Apply ordered native passive clicks atomically and return their net changes."""
        return self.call("tree.batch", ops=[dict(op) for op in ops])

    def prepare_node_delta(
        self,
        node_id: int,
        stats: Sequence[str],
        *,
        attribute: str | None = None,
        weapon_set: int | None = None,
        mastery_effect: int | None = None,
        variant_effect: int | None = None,
        wait_for_worker: bool = True,
    ) -> dict[str, Any] | Callable[[], dict[str, Any]]:
        """Preview a tree click. If a full rebuild is necessary, freeze this revision
        and return its comparison to run after releasing the interactive worker. With
        wait_for_worker=False, a comparison that needs an occupied slot fails immediately.
        """
        selected = tuple(stats)
        options = _without_none(
            attribute=attribute,
            weaponSet=weapon_set,
            masteryEffect=mastery_effect,
            variantEffect=variant_effect,
        )
        with self._state_lock:
            preview = self.call(
                "calc.node_delta", nodeId=node_id, stats=selected, **options
            )
            if not preview.pop("fullBuild", False):
                return preview
            # A fresh worker loads a PoB snapshot, which does not save the last
            # attribute brush used for PoE2 travel nodes.
            path_attribute = preview.pop("pathAttributeIndex", None)
            xml, name = self.save_xml(), self.summary()["name"]
            before = self.evaluate(selected)["stats"]
            checkout = self._repo_root

        def measure() -> dict[str, Any]:
            # Node overrides cannot rebuild occupied jewel sockets, select a new
            # main skill or recalculate the character level in automatic level mode.
            with Engine(checkout, workers=1, wait_for_worker=wait_for_worker) as other:
                other.load_xml(xml, name)
                if preview["action"] == "allocate":
                    change = other.call(
                        "tree.allocate",
                        nodeId=node_id,
                        **_without_none(pathAttributeIndex=path_attribute, **options),
                    )
                    ids = change["allocated"]
                else:
                    ids = other.deallocate(node_id)["deallocated"]
                after = other.evaluate(selected)["stats"]
            return {
                **preview,
                "pathIds": ids,
                "comparison": {
                    "base": {"stats": before},
                    "results": [{"stats": after}],
                },
            }

        return measure

    def node_delta(
        self,
        node_id: int,
        stats: Sequence[str],
        *,
        attribute: str | None = None,
        weapon_set: int | None = None,
        mastery_effect: int | None = None,
        variant_effect: int | None = None,
    ) -> dict[str, Any]:
        """Measure the complete native tree click from a single build revision."""
        preview = self.prepare_node_delta(
            node_id,
            stats,
            attribute=attribute,
            weapon_set=weapon_set,
            mastery_effect=mastery_effect,
            variant_effect=variant_effect,
        )
        return preview() if callable(preview) else preview

    # ------------------------------------------------------------------------------------------
    # Items
    # ------------------------------------------------------------------------------------------

    def item_slots(self) -> list[dict[str, Any]]:
        """All item slots (equipment, flasks, jewel sockets) with what they hold.

        An item's ``baseName`` is the base name it carries; ``craftBase`` names its base as
        ``item_bases`` lists it for crafting, and is ``None`` for bases that cannot be crafted.

        The off-hand slots (``Weapon 2``, ``Weapon 2 Swap``) carry ``slotMeta``: ``mainHandSlot``,
        ``allowedItemTypes`` (what PoB accepts there next to the main hand now), ``canDualWield``
        (one of those is a weapon), ``dualWieldActive`` (PoB's calculation dual wields with this
        weapon set), ``giantsBlood``, and, when no weapon fits, ``reasonCode``
        (``giants_blood_required``, ``two_handed_main_hand`` or ``off_hand_gear_only``) and
        ``reason`` in words; both are ``None`` otherwise.
        """
        return self.call("items.slots")["slots"]

    def get_item(self, slot: str) -> dict[str, Any]:
        """The slot's state; ``item`` (with its ``raw`` text) is present when something is equipped.

        The item's ``baseName``, ``craftBase`` and the off-hand slots' ``slotMeta`` are as
        described for ``item_slots``.
        """
        return self.call("items.get", slot=slot)

    def preview_item(
        self,
        raw: str,
        slot: str | None = None,
        *,
        no_input_cache: bool = False,
        for_equip: bool = False,
    ) -> dict[str, Any]:
        """Describe a pasted item and its replacement target without changing the build.

        Return the requested or first fitting active slot, all candidate slots, the
        two item summaries and whether other occupied slots depend on this one.
        With ``for_equip=True``, validate an explicit slot as for equip, including
        inactive weapon sets, and omit the comparison candidate list.
        Set ``no_input_cache=True`` to keep new modifier lines out of PoB's parser cache.
        """
        return self.call(
            "items.preview",
            **_without_none(
                raw=raw,
                slot=slot,
                noInputCache=no_input_cache or None,
                forEquip=for_equip or None,
            ),
        )

    def preview_craft(self, craft: Mapping[str, Any], slot: str) -> dict[str, Any]:
        """Describe a craft and the item it would replace without changing the build.

        Use the same explicit slot as equip, including an inactive weapon set.
        Return both tooltips without raw text and flag occupied dependent slots.
        """
        return self.call(
            "items.preview", craft=dict(craft), slot=slot, noInputCache=True
        )

    def item_modifiers(self, item: Mapping[str, Any]) -> dict[str, Any]:
        """Inspect PoB's parsed modifiers, with one-based indices within each kind of line."""
        return self.call("items.modifiers", **dict(item))

    def equip(
        self,
        slot: str,
        raw: str | None = None,
        unique: str | None = None,
        variant: str | None = None,
        craft: Mapping[str, Any] | None = None,
        without: Sequence[int] | None = None,
        anoint: str | None = None,
        *,
        alt_variants: Sequence[str] | None = None,
        variant_groups: Mapping[str, int] | None = None,
        foulborn: Sequence[str] | None = None,
        unique_roll: float | None = None,
        mod_rolls: Sequence[Mapping[str, Any]] | None = None,
        runes: Sequence[str] | None = None,
        unique_base: str | None = None,
        flask_active: bool | None = None,
        rune_sockets: int | None = None,
    ) -> dict[str, Any]:
        """Put an item into a slot: ``raw`` item text, the title of a ``unique``, or a ``craft`` spec.

        ``alt_variants`` names successive alternate selections after ``variant``. Unspecified
        alternate slots keep the selection in the provided item.

        A craft spec takes a ``base`` from ``item_bases`` and optional ``rarity``, ``itemLevel``
        (1–100), ``prefixes`` and ``suffixes``. Each affix has a ``mod`` ID from ``affixes`` and
        an optional ``range`` from 0 to 1. Only rares accept a custom ``name``.
        For raw and unique items,
        ``without`` omits explicit lines by their one-based indices from ``item_modifiers``.
        The result includes newly allocated passive IDs in ``allocatedNodeIds``, refunded
        passive IDs in ``deallocated``, and other slots that lost their item in ``displaced``.

        Path of Exile 2 only: ``runes`` fills rune sockets in order ("None" leaves one empty).
        ``rune_sockets`` gives the item exactly that many sockets, from 0 to the item's
        ``maxRuneSockets``; the runes given fill the first ones, and without ``runes`` the item
        keeps its own runes in the sockets that remain. More runes than sockets is refused.
        """
        return self.call(
            "items.equip",
            **_without_none(
                slot=slot,
                raw=raw,
                unique=unique,
                unique_base=unique_base,
                flaskActive=flask_active,
                variant=variant,
                alt_variants=alt_variants,
                variant_groups=variant_groups,
                foulborn=foulborn,
                unique_roll=unique_roll,
                mod_rolls=[dict(entry) for entry in mod_rolls]
                if mod_rolls is not None
                else None,
                craft=dict(craft) if craft is not None else None,
                without=list(without) if without is not None else None,
                anoint=anoint,
                runes=list(runes) if runes is not None else None,
                runeSockets=rune_sockets,
            ),
        )

    def runes(
        self,
        *,
        slot: str | None = None,
        base: str | None = None,
        raw: str | None = None,
        unique: str | None = None,
        craft: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """PoE2 아이템에 장착 가능한 룬/소울코어 목록과 소켓 상한을 조회한다."""
        return self.call(
            "craft.runes",
            **_without_none(
                slot=slot,
                base=base,
                raw=raw,
                unique=unique,
                craft=dict(craft) if craft is not None else None,
            ),
        )

    def item_bases(self, slot: str) -> list[dict[str, Any]]:
        """Craftable bases for the slot, with implicits and requirements.

        ``allowedRarities`` lists the supported rarities in ascending order. Omitting
        ``rarity`` in a craft spec selects the base's default ``rarity``.

        ``name`` is what a craft spec's ``base`` takes: the name PoB's craft dialog lists the
        base under. PoE2 lists a base name that several bases share with what sets each apart,
        as ``"Two-Stone Ring (+(12-16)% to Fire and Cold Resistances)"``, and refuses the shared
        name alone. ``baseName`` is the base name the item made of it carries.

        Path of Exile 2: ``runeSockets`` is how many rune sockets Artificer's Orbs give an item of
        the base in the game (two on body armour and two-handed items, one on the others that take
        them); only corruption adds the further sockets the ``maxRuneSockets`` of an item allows.
        """
        return self.call("craft.bases", slot=slot)["bases"]

    def viscera(self, slot: str) -> list[str]:
        """해당 위커맨 부위에 장착할 수 있는 PoB 원본 아이템 텍스트."""
        return self.call("items.viscera", slot=slot)["items"]

    def cluster_options(self, base: str = "Large Cluster Jewel") -> dict[str, Any]:
        """Cluster enchants, legal notable affixes and their active-tree passive effects."""
        return self.call("craft.cluster_options", base=base)

    def item_candidates(
        self, slot: str, items: Sequence[Mapping[str, Any]], *, selection: bool = False
    ) -> list[dict[str, Any]]:
        """Resolve item specs and check them against the current equipment set."""
        return self.call(
            "items.candidates",
            slot=slot,
            items=list(items),
            **({"selection": True} if selection else {}),
        )["entries"]

    def affixes(
        self,
        craft: Mapping[str, Any],
        *,
        slot: str | None = None,
        bench: bool = False,
        eldritch_tier: int | None = None,
    ) -> dict[str, Any]:
        """The affixes a crafted item can still take at its rarity and item level.

        ``affixes`` lists them (tiers of one modifier share a ``family``; a higher ``level`` is a
        higher tier), ``prefixes`` and ``suffixes`` say how many slots the item has and uses, and
        ``item`` describes the item as it stands. Supply ``slot`` to validate the fit
        and include that slot's tooltip fields.
        """
        return self.call(
            "craft.affixes",
            craft=dict(craft),
            **_without_none(slot=slot, bench=bench or None, eldritchTier=eldritch_tier),
        )

    def affix_pools(
        self,
        crafts: Sequence[Mapping[str, Any]],
        *,
        bench: bool = False,
        eldritch_tier: int | None = None,
    ) -> list[dict[str, Any]]:
        """각 제작 아이템의 동일 단계 접사 목록을 입력 순서대로 읽는다."""
        return self.call(
            "craft.affix_pools",
            crafts=list(crafts),
            **_without_none(bench=bench or None, eldritchTier=eldritch_tier),
        )

    def unequip(self, slot: str) -> dict[str, Any]:
        """Empty a slot; passives that only the removed jewel provided are listed as ``deallocated``."""
        return self.call("items.unequip", slot=slot)

    def set_flask_active(self, slot: str, active: bool) -> dict[str, Any]:
        """Mark the flask in a slot as in use or not; flasks only take effect while in use."""
        return self.call("items.set_flask_active", slot=slot, active=active)

    def character_runes(self, *, choices: bool = False) -> dict[str, Any]:
        """PoE 2's character rune slots, the tattoos Runic Meridians opens.

        Returns ``active`` (whether the build has the effect that opens them, so their runes
        count) and ``slots`` in PoB's order, each with its ``name``, the ``rune`` tattooed there
        (``None`` when empty) and that rune's ``lines``. ``choices`` adds the runes each slot
        accepts, with their lines, ``levelReq`` and ``limit``. Raises ``invalid_argument`` on PoE 1.
        """
        return self.call(
            "items.character_runes", **_without_none(choices=choices or None)
        )

    def set_character_rune(self, slot: str, rune: str | None) -> dict[str, Any]:
        """Tattoo ``rune`` into a character rune slot, or empty it with ``None``.

        Uses PoB2's own rune selection, so exported builds keep it as ``<RuneSlot>``. A rune the
        slot does not accept raises ``invalid_item``; tattooing while the slots are locked raises
        ``invalid_argument``.
        """
        return self.call("items.set_character_rune", slot=slot, rune=rune)

    def uniques(
        self,
        item_type: str | None = None,
        slot: str | None = None,
        text: bool = False,
        *,
        choices: bool = False,
    ) -> list[dict[str, Any]]:
        """Path of Building's unique item database, optionally filtered by base type or by slot.

        ``text`` adds each unique's modifier lines (``implicits``, ``explicits``) and the lines
        Path of Building cannot model (``unsupported``).
        """
        return self.call(
            "items.uniques",
            **_without_none(
                type=item_type, slot=slot, text=text or None, choices=choices or None
            ),
        )["uniques"]

    def unique(self, title: str, *, base_name: str | None = None) -> dict[str, Any]:
        """Get native modifiers and variant choices. A base distinguishes same-title uniques."""
        return self.call(
            "items.unique", title=title, **_without_none(unique_base=base_name)
        )

    def modifier_catalogue(self) -> dict[str, Any]:
        """Static unique and latest-tree modifier lines, their variant selectors and named
        stat/condition/counter relationships. Independent of the character's equipment and tree.
        """
        return self.call("engine.modifier_catalogue")

    # ------------------------------------------------------------------------------------------
    # Calculation
    # ------------------------------------------------------------------------------------------

    def evaluate(self, stats: Sequence[str] | str | None = None) -> dict[str, Any]:
        """Stats of the active build: PoB's sidebar stats by default, ``"all"``, or the named outputs.

        ``Flask1MinUptime`` and ``Flask1AvgUptime`` (through slot 5) are percentages based on
        guaranteed periodic boss-fight charges and average charge consumption.

        ``mainSkill`` names the main skill, whether it is disabled, whether it summons minions and
        whether PoB counts those as staying (``permanentMinion``: golems, spectres, zombies).
        """
        return self.call("calc.evaluate", **_without_none(stats=stats))

    def modifier_inputs(self, keys: Sequence[str]) -> dict[str, Any]:
        """Read named inputs from the current main skill and player calculation.

        ``effect:`` reads a native modifier flag, ``uses:`` identifies a condition
        referenced by a player modifier, and ``base:`` reads a global BASE sum.
        ``flag:`` reads a skill's ModFlag bit, ``type:`` reads a native skill type,
        and ``condition:`` reports whether a condition is currently met.
        """
        return self.call("calc.modifier_inputs", keys=list(keys))

    def what_if(
        self,
        cases: Sequence[Mapping[str, Any]],
        stats: Sequence[str] | str | None = None,
        full_dps: bool = False,
        *,
        per_case_status: bool = False,
        no_input_cache: bool = False,
    ) -> dict[str, Any]:
        """Evaluate hypothetical changes without applying them (see ``calc.what_if``).

        Request the flask uptime stats to measure periodic charge generation in each case.
        An item with ``slot`` and ``remove=True`` measures emptying the slot.
        ``addGroup`` accepts a new socket group with a linked list of gems and an optional
        equipment slot, exactly as one entry to ``add_skill_groups``.

        A case may add or remove passives, stand in an item, change a gem, and name the
        circumstances it is judged in. The ``item`` uses the same spec as ``equip``, including
        its ``slot``, optional amulet ``anoint`` and ``without`` explicit line indices. Use ``{"config": {option: value}}``
        for other configuration (``None`` puts an option at its default),
        ``{"flasks": {slot: bool}}`` for which flasks count as in use, and ``{"customMods": False}``
        to omit the custom modifiers of its configuration. ``extraMods`` adds fully parsed modifier
        lines just for that case, including when the original custom modifiers are off. Jewels that change the tree itself
        (cluster, timeless, Intuitive Leap-like) cannot be stood in for and raise
        ``unsupported_what_if``; equip those and call ``evaluate``.

        A main-hand item, or a passive change that takes away a PoE2 weapon keystone, is judged
        with the off hands as really making the change leaves them (what ``equip`` and
        ``deallocate`` report under ``displaced``).

        Set ``no_input_cache=True`` for private inputs. This sends one serial batch to
        the primary worker, bypassing the case, item and modifier-line caches.

        By default a rejected case raises ``EngineCommandError``. With ``per_case_status=True``
        each result echoes the case's string ``name`` (or ``None``) in input order. Successful
        cases return ``status="ok"`` and ``stats``. Case validation errors with code
        ``unsupported_what_if``, ``invalid_argument``, ``invalid_item`` or ``invalid_slot``
        return ``status="unsupported"``, ``code`` and ``reason``; read them with
        ``case_refusal``. Batch schema and all other engine errors still raise.
        """
        # list({}) and list("") would turn a malformed envelope into a valid empty batch.
        if per_case_status and isinstance(cases, (Mapping, str, bytes, bytearray)):
            raise EngineCommandError(
                "invalid_argument", "parameter 'cases' must be an array"
            )
        return self.call(
            "calc.what_if",
            cases=list(cases),
            fullDps=full_dps,
            perCaseStatus=per_case_status,
            **_without_none(stats=stats, noInputCache=no_input_cache or None),
        )

    def diagnostics(self) -> dict[str, Any]:
        """PoB's own warnings plus everything the calculation leaves out because PoB cannot model it."""
        return self.call("calc.diagnostics")
