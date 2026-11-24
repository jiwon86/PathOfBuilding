"""별도 Python 프로세스에서 실제 Lua 워커 수와 후보별 계산 결과를 확인한다."""

import os
from pathlib import Path
import subprocess
import sys

from pob_ai.engine import Engine
from pob_ai.engine._workers import (
    BUDGET,
    available_memory,
    memory_slots,
    under_pressure,
)


def test_physical_memory_admission() -> None:
    gib = 1024**3
    assert [
        memory_slots(value) for value in (None, 4 * gib, 5 * gib - 1, 5 * gib, 6 * gib)
    ] == [0, 0, 0, 1, 2]
    assert under_pressure(4 * gib - 1) and not under_pressure(4 * gib)


def test_actual_worker_lifetimes_and_serial_equivalence() -> None:
    root = Path(__file__).resolve().parents[3]
    subprocess.run(
        [sys.executable, "-m", "pob_ai.tests.engine.test_worker_budget"],
        cwd=root,
        env={**os.environ, "POB_AI_MAX_WORKERS": "3"},
        timeout=120,
        check=True,
    )


def _verify_processes() -> None:
    cases = [{"extraMods": [f"+{n} to maximum Life"]} for n in range(144)]
    stats = ["Life", "CombinedDPS"]
    with Engine(workers=3) as owner:
        owner.new_build("worker budget")
        owner.set_level(85)
        owner.set_skills([{"gems": [{"name": "Arc", "level": 12}]}])
        start = owner.save_xml()
        free = available_memory()
        original = owner.what_if(cases, stats=stats)
        warm = [r for r in owner._batches.replicas if r is not None]
        assert BUDGET.active == 1 + len(warm) <= 3
        if memory_slots(free) >= 3 and memory_slots(available_memory()) >= 2:
            assert warm
        with owner.isolated_copy(workers=3) as child:
            assert all(r.closed and r._process.poll() is not None for r in warm)
            assert child.what_if(cases, stats=stats) == original
            active = [r for r in child._batches.replicas if r is not None]
            assert BUDGET.active == 2 + len(active) <= 3
            with child.isolated_copy() as grandchild:
                assert all(r.closed for r in active)
                assert grandchild.what_if(cases, stats=stats) == original
                assert BUDGET.active == 3 and not any(grandchild._batches.replicas)
        owner.set_level(86)
        resumed = owner.what_if(cases, stats=stats)
        parked = [r for r in owner._batches.replicas if r is not None]
        owner._batches.trim_under_pressure(5 * 1024**3 - 1, replacing=True)
        assert all(r.closed and r._process.poll() is not None for r in parked)
        assert BUDGET.active == 1
        print(
            "warm replicas",
            len(warm),
            "child replicas",
            len(active),
            "nested workers",
            3,
        )
    assert BUDGET.active == BUDGET.starting == 0
    os.environ["POB_AI_MAX_WORKERS"] = "1"
    with Engine(accelerated=False) as serial:
        serial.load_xml(start)
        assert original == serial.what_if(cases, stats=stats)
        serial.set_level(86)
        assert resumed == serial.what_if(cases, stats=stats)
        with serial.isolated_copy() as required:
            assert BUDGET.active == 2 and required.evaluate(stats) == serial.evaluate(
                stats
            )
    assert BUDGET.active == 0


if __name__ == "__main__":
    _verify_processes()
