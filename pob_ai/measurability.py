"""엔티티·빌드 수준의 5단계 측정 가능성(Measurability) 단일 도메인 계약.

요청별 시뮬레이션 거절(`what_if`의 `{status: "unsupported", reason}`)과 분리된
패치·모델·골든 검증 커버리지 계약이다(docs/INDEPENDENT_ROADMAP.md 참조).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

MeasurabilityStatus = Literal[
    "data_only",
    "unmodelled_lines",
    "modelled",
    "verified",
    "diverged",
]

VALID_MEASURABILITY_STATUSES: frozenset[str] = frozenset(
    {"data_only", "unmodelled_lines", "modelled", "verified", "diverged"}
)


@dataclass(frozen=True)
class BuildMeasurabilitySummary:
    """빌드 스냅숏 요약에 실리는 측정 가능성 상태."""

    status: MeasurabilityStatus
    unmodelled_line_count: int
    unmodelled_sources: tuple[str, ...] = ()
    unmodelled_lines: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "unmodelledLineCount": self.unmodelled_line_count,
            "unmodelledSources": list(self.unmodelled_sources),
            "unmodelledLines": list(self.unmodelled_lines),
        }


def classify_entity_measurability(
    *,
    in_engine: bool,
    unmodelled_lines: Sequence[str] = (),
    golden_status: Literal["verified", "diverged"] | None = None,
) -> MeasurabilityStatus:
    """엔티티 하나(스킬·보조젬·유니크·노드·모드)의 5단계 상태를 판정한다.

    우선순위:
    1. 엔진에 등록되지 않았으면 `data_only`
    2. 골든 실측 불일치가 확인되었으면 `diverged`
    3. PoB 계산에 미반영 줄이 있으면 `unmodelled_lines`
    4. 골든 실측과 일치하면 `verified`
    5. 그 외 PoB에서 계산되나 아직 골든 미검증이면 `modelled`
    """
    if not in_engine:
        return "data_only"
    if golden_status == "diverged":
        return "diverged"
    if any(isinstance(line, str) and line.strip() for line in unmodelled_lines):
        return "unmodelled_lines"
    if golden_status == "verified":
        return "verified"
    return "modelled"


def summarize_build_measurability(
    unmodelled: Mapping[str, Sequence[str]] | None,
    *,
    golden_status: Literal["verified", "diverged"] | None = None,
    max_lines: int = 24,
) -> BuildMeasurabilitySummary:
    """빌드 프로파일의 `validation.unmodelled` 맵을 5단계 요약 계약으로 집계한다."""
    sources: list[str] = []
    lines: list[str] = []
    total_lines = 0
    if isinstance(unmodelled, Mapping):
        for source, raw_lines in unmodelled.items():
            if not raw_lines:
                continue
            cleaned = [
                line.strip()
                for line in raw_lines
                if isinstance(line, str) and line.strip()
            ]
            if not cleaned:
                continue
            sources.append(str(source))
            total_lines += len(cleaned)
            for line in cleaned:
                if len(lines) < max_lines:
                    lines.append(f"[{source}] {line}")

    status = classify_entity_measurability(
        in_engine=True,
        unmodelled_lines=lines if total_lines > 0 else (),
        golden_status=golden_status,
    )
    return BuildMeasurabilitySummary(
        status=status,
        unmodelled_line_count=total_lines,
        unmodelled_sources=tuple(sources),
        unmodelled_lines=tuple(lines),
    )
