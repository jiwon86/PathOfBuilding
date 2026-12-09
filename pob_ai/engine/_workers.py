"""한 Python 프로세스에서 PoB 주 워커와 보조 워커가 공유하는 실행 예산."""

from __future__ import annotations

import ctypes
import os
from threading import Condition
from time import monotonic
from typing import TYPE_CHECKING
from weakref import WeakSet

from .errors import EngineStartupError

if TYPE_CHECKING:
    from .client import Engine


_GIB = 1024**3
_FREE_FLOOR = 4 * _GIB


def worker_limit() -> int:
    configured = os.environ.get("POB_AI_MAX_WORKERS")
    if configured is None:
        return min(4, max(1, (os.cpu_count() or 1) // 4))
    if (
        not configured.isascii()
        or not configured.isdecimal()
        or not 1 <= int(configured) <= 12
    ):
        raise ValueError("POB_AI_MAX_WORKERS must be between 1 and 12")
    return int(configured)


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_uint32),
        ("load", ctypes.c_uint32),
        *(
            (name, ctypes.c_uint64)
            for name in (
                "total_physical",
                "available_physical",
                "total_page",
                "available_page",
                "total_virtual",
                "available_virtual",
                "extended_virtual",
            )
        ),
    ]


def available_memory() -> int | None:
    status = _MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return int(status.available_physical)


def memory_slots(available: int | None) -> int:
    return 0 if available is None else max(0, (available - _FREE_FLOOR) // _GIB)


def under_pressure(available: int | None) -> bool:
    return available is None or available < _FREE_FLOOR


class WorkerLease:
    def __init__(self, budget: WorkerBudget):
        self.budget = budget
        self.starting = True
        self.released = False

    def ready(self) -> None:
        with self.budget.condition:
            if self.starting:
                self.budget.starting -= 1
                self.starting = False

    def release(self) -> None:
        with self.budget.condition:
            if not self.released:
                self.ready()
                self.budget.active -= 1
                self.released = True
                self.budget.condition.notify_all()


class WorkerBudget:
    def __init__(self) -> None:
        self.condition = Condition()
        self.active = self.starting = self.waiting = 0
        self.owners: WeakSet[Engine] = WeakSet()

    def _reserve(self) -> WorkerLease:
        self.active += 1
        self.starting += 1
        return WorkerLease(self)

    def register(self, owner: Engine) -> None:
        with self.condition:
            self.owners.add(owner)

    def replica(self, *, reserve: int = 0) -> WorkerLease | None:
        with self.condition:
            if self.waiting or self.active >= worker_limit() - reserve:
                return None
            if memory_slots(available_memory()) <= self.starting:
                return None
            return self._reserve()

    def primary(self, timeout: float) -> WorkerLease:
        deadline = monotonic() + timeout
        # 단일 워커 설정에서도 원본과 독립 복사본 한 쌍은 동시에 살아 있어야 한다.
        limit = max(2, worker_limit())
        with self.condition:
            self.waiting += 1
        try:
            while True:
                with self.condition:
                    if self.active < limit and (
                        not self.active
                        or memory_slots(available_memory()) > self.starting
                    ):
                        return self._reserve()
                    owners = list(self.owners)
                # 다른 엔진의 상태 잠금과 워커 예산 잠금을 함께 잡고 종료를 기다리지 않는다.
                if any(owner._trim_idle_replicas() for owner in owners):
                    continue
                with self.condition:
                    if self.active < limit:
                        return self._reserve()
                    left = deadline - monotonic()
                    if left <= 0:
                        raise EngineStartupError(
                            f"all {limit} process-wide PoB worker slots are in use"
                        )
                    self.condition.wait(min(left, 0.25))
        finally:
            with self.condition:
                self.waiting -= 1


BUDGET = WorkerBudget()
