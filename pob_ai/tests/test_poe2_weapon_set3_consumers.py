"""엔진이 what-if 측정을 거절하는 PoE 2 무기 세트 III 변경을 진단·트리 탐색·보석 탐색·시너지
조사가 케이스별 상태(per_case_status)로 받아, 배치 전체를 잃지 않고 그 케이스만 재지 않은 채
보고하거나 건너뛰는지 실제 엔진으로 검증한다.

표시 규칙 자체는 test_poe2_weapon_set3.py가, 웹 Sin 패시브 추천은 test_web_weapon_set3.py가 맡는다.
"""

from __future__ import annotations

import pytest

from pob_ai.agent.tools.searching import summarise
from pob_ai.diagnose import audit_build
from pob_ai.discover import SynergyOptions, synthesize_synergies
from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root
from pob_ai.search import (
    BuildSearchOptions,
    BuildSearchResult,
    Goal,
    JewelSearchOptions,
    SearchRound,
    TreeSearchOptions,
    search_jewels,
    search_tree,
)

pytestmark = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="PoE 2 체크아웃이 필요합니다",
)

# 1_0 트리의 Duelist(Master at Arms) 노드
MANIFOLD_MASTER = 50042  # 찍으면 무기 세트 III가 열린다
PASSIVE_POINTS = 34463  # Manifold Master로 가는 길목
PINPOINT = 49122  # PoB가 모든 줄을 계산하는 무료 무기 숙련
# Duelist 시작점에 붙은 두 노드와, ARMOUR_EVASION을 거쳐야 닿는 노드들
ARMOUR_EVASION = 59779
ATTACK_DAMAGE = 59915
ATTACK_SPEED = 97
BEHIND_ARMOUR_EVASION = 11311
# 시작점에서 가장 가까운 빈 보석 소켓. 경로가 ARMOUR_EVASION에서 시작한다.
NEAREST_SOCKET = 11753


def _master_at_arms(engine: Engine) -> None:
    engine.set_class("Duelist", "Master at Arms")
    engine.set_level(90)
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nFelled Greatclub")
    engine.set_skills([{"gems": [{"name": "Earthquake", "level": 20}]}])


def _unmeasurable(engine: Engine, *, allocated: bool | None = None) -> set[int]:
    return {
        n["id"] for n in engine.nodes(allocated=allocated) if n.get("whatIfUnsupported")
    }


def _parked_third_set(engine: Engine) -> None:
    """세트 III에 두 노드를 찍은 뒤 Manifold Master를 빼 다시 잠근다. 두 노드는 지정만 남는다."""
    engine.allocate(MANIFOLD_MASTER)
    engine.allocate(ARMOUR_EVASION, weapon_set=3)
    engine.allocate(ATTACK_SPEED, weapon_set=3)
    engine.deallocate(MANIFOLD_MASTER)
    assert engine.allocated_tree()["dormantWeaponSets"] == {
        str(ARMOUR_EVASION): 3,
        str(ATTACK_SPEED): 3,
    }


def _automatic_level_with_third_set(engine: Engine) -> None:
    """레벨을 포인트로 정하는 빌드에서 세트 III가 가장 많은 포인트를 쓰면, Manifold Master를
    빼는 것은 레벨까지 바꾸는 전체 트리 편집이라 엔진이 그 측정을 거절한다."""
    engine.allocate(MANIFOLD_MASTER)
    engine.allocate(ARMOUR_EVASION, weapon_set=3)
    engine.allocate(ATTACK_SPEED, weapon_set=3)
    # PoB의 레벨 Auto 버튼에 해당하는 빌드 속성. 엔진 명령으로는 켤 수 없어 저장본에서 바꾼다.
    xml = engine.save_xml()
    automatic = xml.replace(
        'characterLevelAutoMode="false"', 'characterLevelAutoMode="true"'
    )
    assert automatic != xml
    engine.load_xml(automatic, "automatic level")
    assert engine.summary()["levelAutoMode"]
    assert _unmeasurable(engine, allocated=True) == {MANIFOLD_MASTER}
    with pytest.raises(EngineCommandError) as refused:
        engine.what_if([{"removeNodes": [MANIFOLD_MASTER]}], stats=["Life"])
    assert refused.value.code == "unsupported_what_if"


def test_tree_search_leaves_out_unassigned_weapon_masteries(
    poe2_engine: Engine,
) -> None:
    _master_at_arms(poe2_engine)
    # 무료 무기 숙련은 찍을 때 세트를 골라야 해서 엔진이 추가 측정을 거절한다.
    unmeasurable = _unmeasurable(poe2_engine)
    assert PINPOINT in unmeasurable
    # 본 트리를 빼 전직 노드만 찾게 해 탐색을 짧게 한다.
    main_tree = frozenset(
        n["id"] for n in poe2_engine.nodes(allocated=False) if not n.get("ascendancy")
    )
    result = search_tree(
        poe2_engine,
        Goal({"CombinedDPS": 1}),
        TreeSearchOptions(refinements=0, excluded=main_tree),
    )

    assert (PINPOINT, "Weapon Mastery: Pinpoint") in result.skipped_unmeasurable
    assert PINPOINT not in dict(result.skipped_unsupported)
    allocated = {n["id"] for n in poe2_engine.nodes(allocated=True)}
    assert unmeasurable.isdisjoint(allocated)

    # 에이전트 요약은 계산하지 못하는 줄(leftOutAsUnmodelled)과 따로 알린다.
    summary = summarise(
        BuildSearchResult(
            fitness_before=result.fitness_before,
            fitness=result.fitness,
            rounds=[SearchRound(supports=None, gear=None, tree=result)],
            code="",
            shortfalls={},
            warnings=[],
            unsupported={},
        )
    )
    assert "Weapon Mastery: Pinpoint" in summary["leftOutAsUnmeasurable"]["examples"]
    unmodelled = summary.get("leftOutAsUnmodelled", {}).get("passives", {})
    assert "Weapon Mastery: Pinpoint" not in unmodelled.get("examples", [])


def test_tree_search_does_not_path_through_parked_third_set_passives(
    poe2_engine: Engine,
) -> None:
    _master_at_arms(poe2_engine)
    _parked_third_set(poe2_engine)
    # 지정만 남은 노드와, 그 지정을 되살릴 Manifold Master는 잴 수 없다.
    parked = {ARMOUR_EVASION, ATTACK_SPEED, MANIFOLD_MASTER}
    assert parked <= _unmeasurable(poe2_engine)
    with pytest.raises(EngineCommandError) as refused:
        poe2_engine.what_if(
            [{"addNodes": [BEHIND_ARMOUR_EVASION], "includePath": True}],
            stats=["CombinedDPS"],
        )
    assert refused.value.code == "unsupported_what_if"
    # 시작점 근처의 몇 노드와 전직 노드만 남겨 탐색을 짧게 한다.
    nearby = {*parked, BEHIND_ARMOUR_EVASION, ATTACK_DAMAGE}
    excluded = frozenset(
        n["id"]
        for n in poe2_engine.nodes(allocated=False)
        if n["id"] not in nearby and not n.get("ascendancy")
    )
    result = search_tree(
        poe2_engine,
        Goal({"CombinedDPS": 1}),
        TreeSearchOptions(refinements=0, excluded=excluded),
    )

    assert parked <= {node for node, _ in result.skipped_unmeasurable}
    allocated = {n["id"] for n in poe2_engine.nodes(allocated=True)}
    assert allocated.isdisjoint({*parked, BEHIND_ARMOUR_EVASION})
    assert ATTACK_DAMAGE in allocated
    assert poe2_engine.allocated_tree()["dormantWeaponSets"] == {
        str(ARMOUR_EVASION): 3,
        str(ATTACK_SPEED): 3,
    }


def test_branch_audit_reports_branches_it_cannot_measure(poe2_engine: Engine) -> None:
    _master_at_arms(poe2_engine)
    _automatic_level_with_third_set(poe2_engine)

    audit = audit_build(poe2_engine)["branch_audit"]

    reported = {branch["root"]: branch for branch in audit["unsupported"]}
    assert set(reported) == {PASSIVE_POINTS, MANIFOLD_MASTER}
    assert audit["unsupported_count"] == 2
    # 두 가지 모두 Manifold Master 때문에 엔진이 거절했다는 사유를 그대로 싣는다.
    assert all(
        f"passive {MANIFOLD_MASTER} need a full tree edit" in branch["reason"]
        for branch in reported.values()
    )
    # 나머지 가지(세트 III 두 노드)만 측정한다.
    assert audit["tested"] == 2
    measured = audit["weakest"] + audit["partial"] + audit["protected"]
    assert measured
    assert all(MANIFOLD_MASTER not in branch["nodes"] for branch in measured)


def test_tree_search_keeps_branches_it_cannot_measure(poe2_engine: Engine) -> None:
    _master_at_arms(poe2_engine)
    _automatic_level_with_third_set(poe2_engine)
    everything = frozenset(n["id"] for n in poe2_engine.nodes(allocated=False))

    # 회수 보호를 끄면 전직 노드와 세트 III 노드도 회수 후보가 된다. 그래서 탐색은 엔진이
    # 거절하는 Manifold Master 가지까지 한 배치로 재려 하고, 그 케이스만 빼야 한다.
    search_tree(
        poe2_engine,
        Goal({"CombinedDPS": 1}),
        TreeSearchOptions(
            refinements=0, excluded=everything, preserve_passive_utility=False
        ),
    )

    allocated = {n["id"] for n in poe2_engine.nodes(allocated=True)}
    assert {PASSIVE_POINTS, MANIFOLD_MASTER} <= allocated


def test_jewel_search_avoids_sockets_behind_parked_third_set_passives(
    poe2_engine: Engine,
) -> None:
    _master_at_arms(poe2_engine)
    _parked_third_set(poe2_engine)
    sockets = [
        n
        for n in poe2_engine.nodes(allocated=False, types=["Socket"], paths=True)
        if "pathDist" in n
    ]
    nearest = min(sockets, key=lambda n: (n["pathDist"], n["id"]))
    assert nearest["id"] == NEAREST_SOCKET
    assert nearest["path"][0] == ARMOUR_EVASION
    with pytest.raises(EngineCommandError) as refused:
        poe2_engine.what_if(
            [{"addNodes": [NEAREST_SOCKET], "includePath": True}],
            stats=["CombinedDPS"],
        )
    assert refused.value.code == "unsupported_what_if"

    # 빈 소켓에 넣을 희귀 보석을 그 다음으로 가까운, 잴 수 있는 소켓에서 만든다.
    result = search_jewels(
        poe2_engine,
        Goal({"CombinedDPS": 1}),
        JewelSearchOptions(bases=1, uniques=False, rounds=1),
    )

    assert result.composed


def test_synergy_tree_probes_do_not_path_through_parked_third_set_passives(
    poe2_engine: Engine,
) -> None:
    _master_at_arms(poe2_engine)
    _parked_third_set(poe2_engine)
    code = poe2_engine.export_code()

    # 스태킹 조사마다 그 능력치 쪽으로 짧은 경로를 먼저 찍는 트리 프로브가 돈다.
    survey = synthesize_synergies(
        poe2_engine,
        Goal({"CombinedDPS": 1}),
        SynergyOptions(max_probes=12, search=BuildSearchOptions(parts=("tree",))),
    )

    assert survey.probes == 12
    assert poe2_engine.export_code() == code
