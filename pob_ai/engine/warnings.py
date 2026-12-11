"""Path of Building's own warnings about a build, and which of them are more than advice."""

from __future__ import annotations

import re
from typing import Iterable

# Advice rather than a defect: the build works as calculated without acting on these.
_ADVISORY = (
    re.compile(r"You have eligible items missing an anoint"),
    # PoB2: 한쪽 무기 세트에 아직 쓰지 않은 무기 세트 포인트가 남았다는 안내다(Modules/Build.lua).
    # 쓰지 않은 포인트는 결함이 아니므로 빌드는 계산대로 작동한다.
    re.compile(r"You have \d+ Weapon set \d+ passives available$"),
)


def blocking_warnings(warnings: Iterable[str]) -> list[str]:
    """The warnings that say something in the build does not work as calculated."""
    return [
        warning
        for warning in warnings
        if not any(advice.match(warning) for advice in _ADVISORY)
    ]
