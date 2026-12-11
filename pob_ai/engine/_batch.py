"""동일 상태의 읽기 전용 계산을 재사용하고 큰 배치를 독립 PoB 워커에 분배한다."""

from __future__ import annotations

import json
from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from time import perf_counter
from typing import TYPE_CHECKING, Any

from .errors import EngineCommandError, EngineError
from ._workers import available_memory, memory_slots, under_pressure

if TYPE_CHECKING:
    from .client import Engine


REPLACE_BUILD = {"build.new", "build.import_code", "build.load_xml"}
MUTATIONS = REPLACE_BUILD | {
    "build.select_preset",
    "build.set_class",
    "build.set_level",
    "build.set_name",
    "build.set_weapon_set",
    "config.set",
    "party.set",
    "skills.set",
    "skills.add_groups",
    "skills.select_group",
    "skills.set_group_weapon_sets",
    "skills.change_gem",
    "tree.set",
    "tree.allocate",
    "tree.batch",
    "tree.deallocate",
    "items.equip",
    "items.unequip",
    "items.set_flask_active",
}


class WhatIfBatches:
    def __init__(self, workers: int, automatic: bool) -> None:
        self.workers = workers
        self.automatic = automatic
        self.startup_seconds = 0.0
        self.parallel_savings = 0.0
        self.case_seconds: dict[tuple[str, bool], float] = {}
        self.signature = ""
        self.base: dict[str, Any] | None = None
        self.cache: dict[str, dict[str, Any]] = {}
        self.pool: ThreadPoolExecutor | None = None
        self.replicas: list[Engine | None] = [None] * (workers - 1)
        self.changes: list[tuple[str, dict[str, Any], float]] = []
        self.synced = [0] * (self.workers - 1)
        self.pending: list[Future[None] | None] = [None] * (workers - 1)

    def changed(
        self, command: str, params: dict[str, Any], seconds: float, timeout: float
    ) -> None:
        self.cache.clear()
        self.base = None
        if self.workers == 1:
            return
        if command in REPLACE_BUILD:
            self.changes.clear()
            self.synced = [0] * (self.workers - 1)
        if command in {"build.new", "build.import_code"}:
            self.parallel_savings = 0.0
            self.case_seconds.clear()
        self.changes.append((command, deepcopy(params), seconds))
        # A confirmed write may be mirrored while the owner plans its next move.
        # Only already running replicas take work. Each has at most one replay in flight.
        if self.pool is not None:
            for i, replica in enumerate(self.replicas):
                job = self.pending[i]
                if replica is not None and (job is None or job.done()):
                    if job is not None and job.exception() is not None:
                        continue  # The comparison that needs this replica reports the error.
                    self.pending[i] = self.pool.submit(
                        self._replay, replica, self.changes[self.synced[i] :], timeout
                    )
                    self.synced[i] = len(self.changes)

    def close(self) -> None:
        if self.pool:
            self.pool.shutdown(wait=True)
        for replica in self.replicas:
            if replica is not None:
                replica.close()
        self.replicas = [None] * (self.workers - 1)
        self.synced = [0] * (self.workers - 1)
        self.pending = [None] * (self.workers - 1)
        self.pool = None

    def trim_under_pressure(
        self, available: int | None, *, replacing: bool = False
    ) -> None:
        if under_pressure(available) or (replacing and not memory_slots(available)):
            self.close()

    @staticmethod
    def _replay(
        replica: Engine,
        changes: list[tuple[str, dict[str, Any], float]],
        timeout: float,
    ) -> None:
        replica.request_timeout = timeout
        for command, params, _ in changes:
            replica.call(command, **params)

    def _shard(
        self,
        owner: Engine,
        index: int,
        command: str,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        replica = self.replicas[index]
        assert replica is not None
        pending = self.pending[index]
        if pending is not None:
            pending.result()
            self.pending[index] = None
        replica.request_timeout = owner.request_timeout
        # XML 재반입 시 PoB가 새로 만드는 그룹이 있다. 원본과 같은 변경 명령을 같은 순서로 적용한다.
        while self.synced[index] < len(self.changes):
            mutation, mutation_params, _ = self.changes[self.synced[index]]
            replica.call(mutation, **mutation_params)
            self.synced[index] += 1
        return replica._request(command, **params)

    def _measure(
        self,
        owner: Engine,
        cases: list[Any],
        options: dict[str, Any],
        operation: tuple[str, str, str] = ("calc.what_if", "cases", "results"),
    ) -> dict[str, Any]:
        command, input_key, output_key = operation
        if self.workers == 1 or not owner._can_split_item_lookup(command, cases):
            return owner._request(command, **{input_key: cases}, **options)
        if any(self.replicas):
            self.trim_under_pressure(available_memory())
        first = cases[0] if cases and isinstance(cases[0], dict) else {}
        kind = next(
            (
                k
                for k in ("item", "gem", "addGroup", "addNodes", "removeNodes")
                if k in first
            ),
            "circumstances",
        )
        shape = (
            (kind, bool(options.get("fullDps")))
            if command == "calc.what_if"
            else (command, bool(options.get("selection")))
        )
        warm = sum(replica is not None for replica in self.replicas)
        parallel = len(cases) >= (48 if warm else 96)
        size_per_worker = 24 if warm else 48
        width = min(
            self.workers, max(2, (len(cases) + size_per_worker - 1) // size_per_worker)
        )
        if parallel and self.automatic:
            if shape not in self.case_seconds and (
                self.pool is not None or len(cases) >= 256
            ):
                # 처음 만난 대형 요청의 표본도 최종 결과에 그대로 사용한다.
                sample = self._measure(owner, cases[:12], options, operation)
                tail = self._measure(owner, cases[12:], options, operation)
                sample[output_key].extend(tail[output_key])
                return sample
            # 지금까지 실측한 계산 시간과 보조 워커의 동기화 비용으로 실행 장소만 고른다.
            if warm:
                # Prefer synchronized workers for short batches. A new worker must replay the entire build.
                if width > warm + 1 and self.parallel_savings < (
                    self.startup_seconds + sum(change[2] for change in self.changes)
                ):
                    width = warm + 1
            debt = sum(
                change[2] for change in self.changes[min(self.synced[: width - 1]) :]
            )
            saving = len(cases) * self.case_seconds.get(shape, 0.0) * (1 - 1 / width)
            if not warm:
                parallel = saving > 0.055 and self.parallel_savings + saving > 2 * (
                    self.startup_seconds + debt
                )
            else:
                # Starting another replica amortizes over future batches too. Current
                # workers can take a smaller shard immediately even when expansion is costly.
                if width > warm + 1 and saving < debt + 0.012:
                    width = warm + 1
                    debt = sum(
                        change[2] for change in self.changes[min(self.synced[:warm]) :]
                    )
                parallel = saving > debt + 0.008
        if parallel:
            # 실제로 확보한 워커 수를 먼저 정한 뒤 전체 후보를 순서대로 분할한다.
            for index in range(warm, width - 1):
                replica = owner._replica()
                if replica is None:
                    width = index + 1
                    break
                self.replicas[index] = replica
        if not parallel or width == 1:
            start = perf_counter()
            answer = owner._request(command, **{input_key: cases}, **options)
            if self.automatic and len(cases) >= 8:
                elapsed = perf_counter() - start
                if len(cases) >= 96:
                    self.parallel_savings += elapsed * (1 - 1 / self.workers)
                observed = elapsed / len(cases)
                self.case_seconds[shape] = (
                    self.case_seconds.get(shape, observed) + observed
                ) / 2
            return answer
        if self.pool is None:
            self.pool = ThreadPoolExecutor(max_workers=self.workers - 1)
        size = (len(cases) + width - 1) // width
        jobs = [
            self.pool.submit(
                self._shard,
                owner,
                index,
                command,
                {**options, input_key: cases[start : start + size]},
            )
            for index, start in enumerate(range(size, len(cases), size))
        ]
        try:
            main = owner._request(command, **{input_key: cases[:size]}, **options)
            for job in jobs:
                main[output_key].extend(job.result()[output_key])
            return main
        finally:
            # 다음 변경을 복제하기 전에 직전 배치의 모든 워커가 계산을 끝내야 한다.
            for job in jobs:
                if not job.cancel():
                    job.exception()

    def inspect_items(
        self, owner: Engine, items: list[Any], options: dict[str, Any]
    ) -> dict[str, Any]:
        """Inspect each candidate on a replica of the live equipment set."""
        try:
            return self._measure(
                owner, items, options, ("items.candidates", "items", "entries")
            )
        except EngineCommandError as error:
            # Use the original worker to verify the ordered error on the unpartitioned input.
            owner._request("items.candidates", items=items, **options)
            raise EngineError(
                "an item inspection worker rejected a candidate accepted by the original"
            ) from error

    def evaluate(
        self, owner: Engine, cases: list[Any], options: dict[str, Any]
    ) -> dict[str, Any]:
        def key(obj: Any) -> str:
            return json.dumps(
                obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            )

        signature = key(options)
        if signature != self.signature:
            self.cache.clear()
            self.base = None
            self.signature = signature
        keys = [key(case) for case in cases]
        missing = {k: case for k, case in zip(keys, cases) if k not in self.cache}
        fresh: dict[str, Any] = {}
        if self.base is None or missing:
            try:
                answer = self._measure(owner, list(missing.values()), options)
            except EngineCommandError as error:
                if options.get("perCaseStatus"):
                    raise
                # 원본은 모든 입력을 먼저 검사한다. 검증 순서와 오류의 case 번호까지 보존한다.
                owner._request(
                    "calc.what_if", cases=cases, **{**options, "accelerate": False}
                )
                raise EngineError(
                    "a what-if worker rejected a case accepted by the serial calculation"
                ) from error
            self.base = answer["base"]
            fresh = dict(zip(missing, answer["results"], strict=True))
        # stats.selectors는 스칼라만 반환한다. 호출자별 사본에는 통계 맵 한 겹이면 충분하다.
        assert self.base is not None
        results = []
        for k in keys:
            row = (fresh[k] if k in fresh else self.cache[k]).copy()
            if row.get("status") != "unsupported":
                row["stats"] = row["stats"].copy()
            results.append(row)
        result = {"base": {"stats": self.base["stats"].copy()}, "results": results}
        self.cache.update(fresh)
        limit = 96 if options.get("stats") == "all" else 2048
        if len(self.cache) > limit:
            for old in list(self.cache)[: len(self.cache) - limit]:
                del self.cache[old]
        return result
