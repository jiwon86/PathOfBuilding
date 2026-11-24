"""Client side of the engine bridge for one build and its read-only calculation workers."""

from __future__ import annotations

import collections
import json
import os
import queue
import subprocess
import sys
import threading
from time import perf_counter
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

from ._batch import MUTATIONS, WhatIfBatches
from ._workers import BUDGET, WorkerLease, available_memory, memory_slots, worker_limit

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
        startup_timeout: float = 120.0,
        request_timeout: float = 300.0,
        accelerated: bool = True,
        workers: int | None = None,
        _lease: WorkerLease | None = None,
    ) -> None:
        if workers is not None and (type(workers) is not int or not 1 <= workers <= 12):
            raise ValueError("workers must be between 1 and 12")
        self._accelerated = accelerated
        self._startup_timeout = startup_timeout
        self._revision = 0
        self._state_lock = threading.RLock()
        budget = worker_limit()
        self._batches = WhatIfBatches(min(workers or budget, budget), workers is None)
        self._repo_root = (
            Path(repo_root).resolve() if repo_root is not None else default_repo_root()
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
        self._lease = _lease or BUDGET.primary(startup_timeout)
        try:
            self._process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "pob_ai.engine.worker",
                    "--repo-root",
                    str(self._repo_root),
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
        self._messages.put(None)

    def _pump_diagnostics(self) -> None:
        assert self._process.stderr is not None
        for line in self._process.stderr:
            self._stderr_tail.append(line.decode("utf-8", "replace").rstrip())

    def _with_diagnostics(self, message: str) -> str:
        tail = "\n".join(self._stderr_tail)
        return f"{message}\n--- engine output ---\n{tail}" if tail else message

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

        ``params`` are sent as given; the convenience methods below are thin wrappers around this.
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
                and isinstance(params.get("cases"), list)
            ):
                cases = params.pop("cases")
                return self._batches.evaluate(
                    self, cases, {**params, "accelerate": True}
                )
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

    def _replica(self) -> Engine | None:
        lease = BUDGET.replica()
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
            raise EngineCommandError(
                str(error.get("code", "internal")),
                str(
                    error.get(
                        "message", "the engine reported an error without a message"
                    )
                ),
                error.get("details"),
                error.get("traceback"),
            )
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

    def summary(self) -> dict[str, Any]:
        """Name, class, level and passive point usage of the active build."""
        return self.call("build.summary")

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

    # ------------------------------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------------------------------

    def config_options(self, *, visibility: bool = False) -> list[dict[str, Any]]:
        """Every Configuration option, optionally with the game references that control its visibility."""
        return self.call(
            "config.options", **_without_none(visibility=visibility or None)
        )["options"]

    def get_config(self) -> dict[str, Any]:
        """Current values, placeholders and custom modifier text of the active config set.

        ``values`` holds every option that has a value, the defaults a new build starts with
        included; ``changed`` only those that differ from their option's default.
        """
        return self.call("config.get")

    def set_config(
        self, values: Mapping[str, Any] | None = None, custom_mods: str | None = None
    ) -> dict[str, Any]:
        """Change config values (``None`` restores an option's default) and/or the custom modifier text."""
        return self.call(
            "config.set",
            **_without_none(
                values=dict(values) if values else None, customMods=custom_mods
            ),
        )

    # ------------------------------------------------------------------------------------------
    # Skills
    # ------------------------------------------------------------------------------------------

    def get_skills(self, *, applied_supports: bool = False) -> dict[str, Any]:
        """Socket groups of the active skill set, including the ones PoB derives from items."""
        return self.call(
            "skills.get", **_without_none(appliedSupports=applied_supports or None)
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

    # ------------------------------------------------------------------------------------------
    # 패시브 트리
    # ------------------------------------------------------------------------------------------

    def anoints(self) -> list[dict[str, Any]]:
        """Oil-recipe notables in the active tree, including Blight-only notables."""
        return self.call("tree.anoints")["nodes"]

    def cluster_nodes(self, socket: int) -> list[dict[str, Any]]:
        """Passives and nested sockets generated by the jewel in one outer socket."""
        return self.call("tree.cluster_nodes", socket=socket)["nodes"]

    def nodes(
        self,
        allocated: bool | None = None,
        types: Iterable[str] | None = None,
        max_path_dist: int | None = None,
        paths: bool = False,
        ascendancy: str | None = None,
    ) -> list[dict[str, Any]]:
        """Passive nodes with their current state, optionally filtered.

        ``pathDist`` is the number of points it takes to allocate a node (absent when it cannot be
        reached); jewel sockets carry ``clusterJewelSize`` when they take cluster jewels. Passives that
        a cluster jewel adds are listed while that jewel sits in an allocated socket. ``paths`` adds
        to every node that can be allocated the ``path`` of nodes ``allocate`` would take for it,
        the node itself last.
        """
        return self.call(
            "tree.nodes",
            **_without_none(
                allocated=allocated,
                types=list(types) if types is not None else None,
                maxPathDist=max_path_dist,
                paths=paths or None,
                ascendancy=ascendancy,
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
        from the class and are not listed.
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

    def allocate(
        self, node_id: int, mastery_effect: int | None = None
    ) -> dict[str, Any]:
        """Allocate a node the way a click in Path of Building does.

        That is the node with the shortest path to it, or the node alone when a jewel such as Intuitive
        Leap covers it. The result lists what was ``allocated`` (the node last) and what was
        ``deallocated`` in turn (the other option of a multiple choice passive).
        """
        return self.call(
            "tree.allocate",
            **_without_none(nodeId=node_id, masteryEffect=mastery_effect),
        )

    def deallocate(self, node_id: int) -> dict[str, Any]:
        """Deallocate a node and everything that depends on it."""
        return self.call("tree.deallocate", nodeId=node_id)

    # ------------------------------------------------------------------------------------------
    # Items
    # ------------------------------------------------------------------------------------------

    def item_slots(self) -> list[dict[str, Any]]:
        """All item slots (equipment, flasks, jewel sockets) with what they hold."""
        return self.call("items.slots")["slots"]

    def get_item(self, slot: str) -> dict[str, Any]:
        """The slot's state; ``item`` (with its ``raw`` text) is present when something is equipped."""
        return self.call("items.get", slot=slot)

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
    ) -> dict[str, Any]:
        """Put an item into a slot: ``raw`` item text, the title of a ``unique``, or a ``craft`` spec.

        ``alt_variants`` names successive alternate selections after ``variant``. Unspecified
        alternate slots keep the selection in the provided item.

        A craft spec makes a rare: ``{"base": name, "prefixes": [{"mod": id, "range": 0..1}],
        "suffixes": [...]}`` (see ``item_bases`` and ``affixes``). For raw and unique items,
        ``without`` omits explicit lines by their one-based indices from ``item_modifiers``.
        What Path of Building changes along with the slot is reported: ``deallocated``
        passives (those of a replaced cluster jewel, or unconnected
        ones that Intuitive Leap held up) and ``displaced`` slots (the off hand under a two-handed
        weapon).
        """
        return self.call(
            "items.equip",
            **_without_none(
                slot=slot,
                raw=raw,
                unique=unique,
                variant=variant,
                alt_variants=alt_variants,
                variant_groups=variant_groups,
                foulborn=foulborn,
                unique_roll=unique_roll,
                craft=dict(craft) if craft is not None else None,
                without=list(without) if without is not None else None,
                anoint=anoint,
            ),
        )

    def item_bases(self, slot: str) -> list[dict[str, Any]]:
        """The item bases a rare for the slot can be made from, with implicits and requirements."""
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
        bench: bool = False,
        eldritch_tier: int | None = None,
    ) -> dict[str, Any]:
        """The affixes a crafted rare can still take.

        ``affixes`` lists them (tiers of one modifier share a ``family``; a higher ``level`` is a
        higher tier), ``prefixes`` and ``suffixes`` say how many slots the item has and uses, and
        ``item`` describes the item as it stands.
        """
        return self.call(
            "craft.affixes",
            craft=dict(craft),
            **_without_none(bench=bench or None, eldritchTier=eldritch_tier),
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

    def unique(self, title: str) -> dict[str, Any]:
        """One unique with its full text and the lines Path of Building does not support."""
        return self.call("items.unique", title=title)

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
        """스킬의 조건·카운터·출력·플래그, 또는 `base:이름`으로 전역 BASE 합을 읽는다."""
        return self.call("calc.modifier_inputs", keys=list(keys))

    def what_if(
        self,
        cases: Sequence[Mapping[str, Any]],
        stats: Sequence[str] | str | None = None,
        full_dps: bool = False,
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
        """
        return self.call(
            "calc.what_if",
            cases=list(cases),
            fullDps=full_dps,
            **_without_none(stats=stats),
        )

    def diagnostics(self) -> dict[str, Any]:
        """PoB's own warnings plus everything the calculation leaves out because PoB cannot model it."""
        return self.call("calc.diagnostics")
