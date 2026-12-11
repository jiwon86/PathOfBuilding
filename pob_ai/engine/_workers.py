"""한 Python 프로세스에서 PoB 주 워커와 보조 워커가 공유하는 실행 예산."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
import sys
from threading import Condition
from time import monotonic
from typing import TYPE_CHECKING, TypedDict
from weakref import WeakSet

from .errors import EngineStartupError

if TYPE_CHECKING:
    from .client import Engine


_GIB = 1024**3
_FREE_FLOOR = 4 * _GIB


def _default_worker_limit(cpus: int | None) -> int:
    """Half the logical CPUs, at least two and at most four.

    Eight virtual CPUs give four workers, so a web server running a recommendation engine still
    has engines left for its visitors.
    """
    return min(4, max(2, (cpus or 1) // 2))


def worker_limit() -> int:
    """How many PoB worker processes this Python process may run at once: engines that own a
    build and the replicas that share their comparisons. ``POB_AI_MAX_WORKERS`` sets it (1 to 24);
    anything else there is refused."""
    configured = os.environ.get("POB_AI_MAX_WORKERS")
    if configured is None:
        return _default_worker_limit(os.cpu_count())
    if (
        not configured.isascii()
        or not configured.isdecimal()
        or not 1 <= int(configured) <= 24
    ):
        raise ValueError("POB_AI_MAX_WORKERS must be between 1 and 24")
    return int(configured)


def primary_limit() -> int:
    """How many engines may own a build at once. Even at a limit of one, a build and the
    independent copy it requires both run."""
    return max(2, worker_limit())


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
    if sys.platform == "linux":
        available = None
        try:
            with Path("/proc/meminfo").open(encoding="ascii") as meminfo:
                for line in meminfo:
                    if line.startswith(("MemFree:", "MemAvailable:")):
                        available = int(line.split()[1]) * 1024
                        if line.startswith("MemAvailable:"):
                            break
        except OSError:
            return None
        # WSL1 exposes MemFree but lacks MemAvailable.
        if available is None:
            return None
        # Private cgroup namespaces (the Docker cgroup v2 default) expose the
        # container's memory ceiling and usage at the mount root.
        cgroup = Path("/sys/fs/cgroup")
        try:
            ceiling = (cgroup / "memory.max").read_text(encoding="ascii").strip()
            if ceiling != "max":
                used = int((cgroup / "memory.current").read_text(encoding="ascii"))
                available = min(available, max(0, int(ceiling) - used))
        except FileNotFoundError:
            pass  # No cgroup v2 memory controller at the mount root.
        return available
    if sys.platform != "win32":
        return None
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

    def primary(self, timeout: float, *, wait: bool = True) -> WorkerLease:
        deadline = monotonic() + timeout
        limit = primary_limit()
        with self.condition:
            if not wait:
                # An advisory preview must never displace a worker or jump a queued build.
                if not self.waiting and self.active < limit:
                    return self._reserve()
                raise EngineStartupError(f"all {limit} process-wide PoB worker slots are in use")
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


class WorkerStatus(TypedDict):
    """What ``worker_status`` reports; ``availableMemory`` is in bytes, ``None`` where the
    operating system does not say."""

    limit: int
    primaryLimit: int
    active: int
    starting: int
    waiting: int
    availableMemory: int | None


def worker_status() -> WorkerStatus:
    """The process-wide budget as it stands: its two limits, the workers running (``active``,
    of which ``starting`` are still booting), the engines waiting for a worker, and the physical
    memory available in bytes (``None`` where it cannot be read)."""
    limit = worker_limit()
    memory = available_memory()
    with BUDGET.condition:
        return {
            "limit": limit,
            "primaryLimit": max(2, limit),
            "active": BUDGET.active,
            "starting": BUDGET.starting,
            "waiting": BUDGET.waiting,
            "availableMemory": memory,
        }
