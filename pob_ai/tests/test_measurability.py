"""5단계 측정 가능성 계약(pob_ai.measurability) 및 시너지 수치 변환 회귀 테스트."""

from __future__ import annotations

from pob_ai.discover._synergy_graph import Modifier, _stack_strength
from pob_ai.measurability import (
    VALID_MEASURABILITY_STATUSES,
    classify_entity_measurability,
    summarize_build_measurability,
)


def test_classify_entity_measurability_respects_priority() -> None:
    assert classify_entity_measurability(in_engine=False) == "data_only"
    assert (
        classify_entity_measurability(
            in_engine=False,
            unmodelled_lines=["x"],
            golden_status="verified",
        )
        == "data_only"
    )
    assert (
        classify_entity_measurability(
            in_engine=True,
            unmodelled_lines=["x"],
            golden_status="diverged",
        )
        == "diverged"
    )
    assert (
        classify_entity_measurability(
            in_engine=True,
            unmodelled_lines=["Some unmodelled effect"],
            golden_status="verified",
        )
        == "unmodelled_lines"
    )
    assert (
        classify_entity_measurability(in_engine=True, golden_status="verified")
        == "verified"
    )
    assert classify_entity_measurability(in_engine=True) == "modelled"
    assert VALID_MEASURABILITY_STATUSES == {
        "data_only",
        "unmodelled_lines",
        "modelled",
        "verified",
        "diverged",
    }


def test_summarize_build_measurability_counts_sources_and_lines() -> None:
    clean = summarize_build_measurability({})
    assert clean.to_dict() == {
        "status": "modelled",
        "unmodelledLineCount": 0,
        "unmodelledSources": [],
        "unmodelledLines": [],
    }

    partial = summarize_build_measurability(
        {
            "Body Armour": ["Line A", "  ", "Line B"],
            "Passives": ["Line C"],
            "Empty": [],
        }
    )
    assert partial.to_dict() == {
        "status": "unmodelled_lines",
        "unmodelledLineCount": 3,
        "unmodelledSources": ["Body Armour", "Passives"],
        "unmodelledLines": [
            "[Body Armour] Line A",
            "[Body Armour] Line B",
            "[Passives] Line C",
        ],
    }

    verified = summarize_build_measurability({}, golden_status="verified")
    assert verified.status == "verified"

    diverged = summarize_build_measurability(
        {"Weapon 1": ["Unmodelled"]}, golden_status="diverged"
    )
    assert diverged.status == "diverged"
    assert diverged.unmodelled_line_count == 1


def test_stack_strength_handles_string_percent_from_poe2_uniques() -> None:
    # PoE 2 Twisted Empyrean 등에서 percent가 문자열 '7'로 내려올 때 TypeError가 나지 않아야 한다.
    mod = Modifier(
        row={"kind": "unique", "name": "Twisted Empyrean", "itemType": "Body Armour"},
        effect={"stat": "stat:Damage", "value": "10", "type": "INC", "inputs": []},
        matches_skill=True,
    )
    score = _stack_strength((mod, {"percent": "7", "div": "2"}), {"stat:Damage"})
    assert score[-1] == 35.0
    # div=0 방어
    zero_div = _stack_strength((mod, {"percent": "7", "div": 0}), {"stat:Damage"})
    assert zero_div[-1] == 70.0
