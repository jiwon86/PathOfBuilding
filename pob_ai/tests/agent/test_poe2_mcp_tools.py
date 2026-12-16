"""PoE 2 MCP 도구 통합 회귀 테스트: 무기 제한 스킬 비활성 진단 및 비타격 DoT 스킬 호환성."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.agent import Toolbox, ToolError
from pob_ai.agent.goalspec import goal_from_spec
from pob_ai.engine import default_poe2_repo_root


def _require_poe2() -> None:
    if not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file():
        pytest.skip("requires a PoB2 checkout")


def _finish(toolbox: Toolbox, build: str = "main") -> dict[str, Any]:
    for _ in range(20):
        status = toolbox.call("search_status", {"build": build, "wait_seconds": 30})
        if status["state"] != "running":
            return status
    raise AssertionError("search did not finish in time")


def test_poe2_weapon_restricted_skill_reports_disable_reason_instead_of_escost(
    toolbox: Toolbox,
) -> None:
    _require_poe2()
    overview = toolbox.call(
        "start_build",
        {
            "game": "poe2",
            "class_name": "Monk",
            "ascendancy": "Invoker",
            "level": 90,
            "main_skill": {"gems": ["Flicker Strike"]},
        },
    )
    assert "pin=false" in overview["note"]

    # 무기가 없어 비활성 상태인 주 스킬로 기본 탐색·시너지 호출 시 ESCost 누락 대신 실제 사유를 안내한다.
    for tool_name, args in (
        ("search_build", {"parts": ["tree"], "effort": "quick", "rounds": 1}),
        ("synthesize_synergies", {"max_probes": 1}),
    ):
        with pytest.raises(ToolError) as raised:
            toolbox.call(tool_name, args)
        message = str(raised.value)
        assert "Flicker Strike" in message
        assert "weapon" in message.lower()
        assert "pin=false" in message
        assert "ESCost" not in message

    # 스킬 비용을 요구하지 않는 Life 전용 목표는 무기 미장착 상태에서도 정상 탐색을 허용한다.
    life_only = {
        "maximize": {"Life": 1},
        "without": [r.label for r in goal_from_spec(None).requirements],
    }
    started = toolbox.call(
        "search_build",
        {
            "parts": ["tree"],
            "effort": "quick",
            "rounds": 1,
            "goal": life_only,
        },
    )
    assert started["state"] == "running"
    status = _finish(toolbox)
    assert status["state"] == "finished"
    assert status["report"]["defence"]["Life"] > overview["stats"]["Life"]


def test_poe2_non_hitting_dot_skill_works_with_synthesize_and_search(
    toolbox: Toolbox,
) -> None:
    _require_poe2()
    # 소각(Incinerate)은 비타격 지속피해 스킬이라 PoB2가 *LeechGainRate를 출력하지 않는다.
    # 기본 지속 조건의 흡수량 스탯이 필수 검증에 걸려 실패하지 않아야 한다.
    toolbox.call(
        "start_build",
        {
            "game": "poe2",
            "class_name": "Sorceress",
            "ascendancy": "Stormweaver",
            "level": 90,
            "main_skill": {"gems": [{"name": "Incinerate", "level": 1}]},
        },
    )
    dot_goal = {"offence": "TotalDotDPS"}
    survey = toolbox.call("synthesize_synergies", {"goal": dot_goal, "max_probes": 1})
    assert "bundles" in survey and survey["probes"] >= 0

    started = toolbox.call(
        "search_build",
        {
            "parts": ["supports"],
            "links": 2,
            "effort": "quick",
            "rounds": 1,
            "goal": dot_goal,
        },
    )
    assert started["state"] == "running"
    status = _finish(toolbox)
    assert status["state"] == "finished"
