"""Worker lifecycle and protocol: start-up, errors, timeouts and shutdown."""

from __future__ import annotations

from pathlib import Path

import pytest

from pob_ai.engine import (
    Engine,
    EngineClosedError,
    EngineCommandError,
    EngineStartupError,
    EngineTimeoutError,
)
from pob_ai.engine.client import _restore_non_finite


def test_engine_reports_what_it_runs(shared_engine: Engine) -> None:
    info = shared_engine.info
    assert info["latestTreeVersion"].startswith("3_")
    assert info["pobVersion"]
    assert info["counts"]["uniques"] > 1000
    assert info["counts"]["gems"] > 500
    assert info["counts"]["passiveNodes"] > 2000


def test_unknown_command_is_rejected_and_engine_keeps_working(engine: Engine) -> None:
    with pytest.raises(EngineCommandError) as raised:
        engine.call("no.such_command")
    assert raised.value.code == "unknown_command"
    assert engine.summary()["className"] == "Scion"


def test_wrongly_typed_parameter_is_rejected(engine: Engine) -> None:
    with pytest.raises(EngineCommandError) as raised:
        engine.call("build.set_level", level="ninety")
    assert raised.value.code == "invalid_argument"
    assert "level" in raised.value.message


def test_commands_need_a_build_first() -> None:
    with Engine() as fresh:
        with pytest.raises(EngineCommandError) as raised:
            fresh.evaluate()
        assert raised.value.code == "no_build"
        fresh.new_build()
        assert "Life" in fresh.evaluate()["stats"]


def test_timeout_stops_the_worker_and_closes_the_engine() -> None:
    slow = Engine()
    try:
        slow.request_timeout = 0.0001
        with pytest.raises(EngineTimeoutError):
            slow.new_build()
        assert slow.closed
        with pytest.raises(EngineClosedError):
            slow.new_build()
    finally:
        slow.close()


def test_close_is_idempotent_and_final() -> None:
    engine = Engine()
    engine.new_build()
    engine.close()
    engine.close()
    assert engine.closed
    with pytest.raises(EngineClosedError):
        engine.summary()


def test_startup_fails_loudly_outside_a_pob_checkout(tmp_path: Path) -> None:
    with pytest.raises(EngineStartupError) as raised:
        Engine(repo_root=tmp_path)
    assert "not a Path of Building checkout" in str(raised.value)


def test_pob_console_output_does_not_disturb_the_protocol(
    engine: Engine, repo_root: Path
) -> None:
    # Loading a build made for an old passive tree makes PoB print while it loads that tree.
    xml = (repo_root / "spec" / "TestBuilds" / "3.13" / "OccVortex.xml").read_text(
        encoding="utf-8"
    )
    assert engine.load_xml(xml)["treeVersion"] == "3_13"
    assert any("3.13" in line for line in engine.console_tail)
    assert engine.summary()["className"] == "Witch"


def test_non_finite_stats_are_restored_only_inside_stat_maps() -> None:
    decoded = _restore_non_finite(
        {
            "stats": {
                "MaxHit": "inf",
                "Loss": "-inf",
                "Odd": "nan",
                "Life": 100,
                "Label": "inf-ish",
            },
            "results": [{"stats": {"MaxHit": "inf"}}],
            "warnings": ["inf"],
        }
    )
    assert decoded["stats"]["MaxHit"] == float("inf")
    assert decoded["stats"]["Loss"] == float("-inf")
    assert decoded["stats"]["Odd"] != decoded["stats"]["Odd"]
    assert decoded["stats"]["Life"] == 100
    assert decoded["stats"]["Label"] == "inf-ish"
    assert decoded["results"][0]["stats"]["MaxHit"] == float("inf")
    assert decoded["warnings"] == ["inf"]
