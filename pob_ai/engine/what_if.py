"""per-case what-if 결과(``Engine.what_if(..., per_case_status=True)``)를 읽는 규칙.

엔진은 케이스 하나가 거절돼도 배치를 버리지 않고, 그 케이스만 ``status="unsupported"``와
``code``·``reason``으로 돌려준다. 호출자는 그중 어떤 거절을 "측정할 수 없음"으로 보고할지
스스로 밝혀야 한다. 나머지는 호출자가 잘못 만든 케이스이므로 조용히 빼지 않고 다시 올린다.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from .errors import EngineCommandError, EngineError

# calc.what_if가 케이스별 상태로 돌려주는 거절 코드(lua/commands/calc.lua의 perCaseCodes와 같다).
# 케이스를 준비하는 동안 나는 오류만 해당하고, 다른 오류는 여전히 배치 전체를 거절한다.
_PER_CASE_CODES = frozenset(
    {"unsupported_what_if", "invalid_argument", "invalid_item", "invalid_slot"}
)


def case_refusal(result: Mapping[str, Any], *, expected: Collection[str]) -> str | None:
    """측정된 케이스면 None, ``expected``에 든 코드로 거절된 케이스면 엔진이 준 사유를 돌려준다.

    패시브 what-if는 보통 ``unsupported_what_if``(실제로 적용해야만 답할 수 있는 변경)만 예상한다.
    예상하지 않은 거절은 per-case 상태 없이 배치가 냈을 ``EngineCommandError``로 다시 올린다.
    """
    unknown = set(expected) - _PER_CASE_CODES
    if unknown:
        raise ValueError(
            f"what-if cases are never refused one by one with {sorted(unknown)}"
        )
    status = result["status"]
    if status == "ok":
        return None
    if status != "unsupported":
        raise EngineError(f"unknown what-if case status: {status!r}")
    code, reason = result["code"], result["reason"]
    if code in expected:
        return str(reason)
    raise EngineCommandError(code, reason)
