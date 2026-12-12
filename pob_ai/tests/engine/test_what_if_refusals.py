"""case_refusal: per-case what-if 결과를 측정됨 / 예상한 거절 / 잘못 만든 케이스로 나눈다."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.engine import (
    Engine,
    EngineCommandError,
    EngineError,
    case_refusal,
    default_poe2_repo_root,
)

# 1_0 트리 Duelist(Master at Arms) 노드
PINPOINT = 49122  # 찍을 때 무기 세트를 골라야 하는 무료 무기 숙련
ARMOUR_EVASION = 59779  # 시작점에 붙은 평범한 노드

_needs_poe2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="PoE 2 체크아웃이 필요합니다",
)


@_needs_poe2
def test_case_refusal_reads_real_per_case_results(poe2_engine: Engine) -> None:
    poe2_engine.set_class("Duelist", "Master at Arms")
    answer = poe2_engine.what_if(
        [
            {"addNodes": [PINPOINT], "includePath": True},
            {"addNodes": [ARMOUR_EVASION]},
            {"removeNodes": [ARMOUR_EVASION]},
        ],
        stats=["Life"],
        per_case_status=True,
    )
    refused, measured, malformed = answer["results"]

    assert case_refusal(measured, expected={"unsupported_what_if"}) is None
    reason = case_refusal(refused, expected={"unsupported_what_if"})
    assert reason is not None and str(PINPOINT) in reason
    # 할당하지 않은 노드를 빼는 케이스는 호출자의 실수다. 패시브 호출자에게는 다시 올린다.
    with pytest.raises(EngineCommandError) as raised:
        case_refusal(malformed, expected={"unsupported_what_if"})
    assert raised.value.code == "invalid_argument"
    assert "not an allocated passive" in raised.value.message
    # 그 거절을 예상한 호출자에게는 사유로 돌려준다.
    assert case_refusal(malformed, expected={"invalid_argument"}) == (
        raised.value.message
    )
    # 예상하지 않은 unsupported_what_if도 마찬가지로 다시 올린다.
    with pytest.raises(EngineCommandError) as unexpected:
        case_refusal(refused, expected={"invalid_argument"})
    assert unexpected.value.code == "unsupported_what_if"


def test_case_refusal_rejects_codes_a_case_is_never_refused_with() -> None:
    measured: dict[str, Any] = {"name": None, "status": "ok", "stats": {}}
    # invalid_item·invalid_slot은 per-case 상태로도 배치 전체를 거절한다. 예상해도 오지 않는다.
    with pytest.raises(ValueError, match="invalid_item"):
        case_refusal(measured, expected={"unsupported_what_if", "invalid_item"})


def test_case_refusal_does_not_guess_an_unknown_status() -> None:
    with pytest.raises(EngineError, match="'skipped'"):
        case_refusal({"status": "skipped"}, expected={"unsupported_what_if"})
