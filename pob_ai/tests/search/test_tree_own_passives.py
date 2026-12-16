"""search_tree는 호출자가 준 빌드의 패시브만 유틸리티 보존으로 지키고, 탐색이 스스로 찍은 패시브는
목표로만 판단한다. 빈 트리에서 키운 트리가 자기 노드에 잠겨 정제와 회수가 멈추던 문제의 회귀 테스트."""

from __future__ import annotations

from dataclasses import replace

import pytest

from pob_ai.engine import Engine
from pob_ai.search import (
    BuildSearchOptions,
    Goal,
    TreeSearchOptions,
    search_build,
    search_tree,
)
from pob_ai.validate import REFUND_UTILITY_STATS, passive_utility_losses

from ..conftest import ARC_LINKS
from ..helpers import START_TYPES, allocated_ids

DAMAGE = Goal(maximize={"CombinedDPS": 1.0})
QUICK = TreeSearchOptions(horizon=4, refinements=2)


def arc_witch(engine: Engine, level: int = 30) -> Engine:
    engine.new_build()
    engine.set_class("Witch", "Elementalist")
    engine.set_level(level)
    engine.set_skills([{"slot": "Body Armour", "gems": ARC_LINKS}])
    return engine


def idle_utility_branches(engine: Engine, goal: Goal) -> set[int]:
    """목표에는 아무것도 더하지 않지만 떼면 유틸리티 능력치를 잃는 할당 가지의 뿌리."""
    branches = [
        node for node in engine.nodes(allocated=True) if node["type"] not in START_TYPES
    ]
    answer = engine.what_if(
        [{"removeNodes": [n["id"]], "includeDependents": True} for n in branches],
        stats=sorted({*goal.stats, *REFUND_UTILITY_STATS}),
    )
    base = answer["base"]["stats"]
    return {
        node["id"]
        for node, outcome in zip(branches, answer["results"], strict=True)
        if goal.fitness(outcome["stats"]) >= goal.fitness(base)
        and passive_utility_losses(base, outcome["stats"])
    }


def test_a_later_round_gives_back_what_an_earlier_round_took_for_itself(
    engine: Engine,
) -> None:
    # 첫 라운드는 마나를 쌓도록 이끌려 마나 패시브를 찍는다. 피해만 보는 둘째 라운드에는 쓸모가
    # 없지만 떼면 마나 재생(ManaRegenRecovery)이 준다. 빌드는 빈 트리로 주어졌으니 그 재생은
    # 지킬 이유가 아니다: 둘째 라운드가 그 패시브를 사용자 노드로 보고 잠그면 점수를 낭비한다.
    options = BuildSearchOptions(
        parts=("tree",), rounds=1, tree=QUICK, stack_stats={"Mana": 1.0}
    )
    search_build(arc_witch(engine), DAMAGE, options)
    idle = idle_utility_branches(engine, DAMAGE)
    assert idle

    # 탐색은 반복 가능하므로 두 라운드짜리의 첫 라운드는 위와 같다.
    result = search_build(arc_witch(engine), DAMAGE, replace(options, rounds=2))
    second = result.rounds[1].tree
    assert second is not None
    given_back = {
        node for move in second.moves if move.kind == "remove" for node in move.nodes
    }
    assert idle <= given_back
    assert second.fitness > second.fitness_before


@pytest.fixture
def caster(poe2_engine: Engine) -> Engine:
    poe2_engine.set_class("Sorceress")
    poe2_engine.set_level(90)
    poe2_engine.equip(
        "Ring 1",
        raw="Rarity: Rare\nLoop\nGold Ring\nImplicits: 0\n+50 to Intelligence\n+50 to Strength\n+50 to Dexterity\n200% increased Mana Regeneration Rate",
    )
    poe2_engine.set_skills([{"gems": [{"name": "Spark", "level": 1}]}])
    poe2_engine.set_config(
        custom_mods="+1000 to maximum Energy Shield\nRegenerate 100 Life per second"
    )
    return poe2_engine


def test_only_the_callers_own_passives_keep_their_utility(caster: Engine) -> None:
    # 피해와 유효 생명력에 아무것도 더하지 않는 세 노터블: 기절 한계(StunThreshold)를 올리는 것,
    # 조건이 꺼져 있어 휴면인 것, 에너지 보호막 재충전을 당기는 것. 사용자가 찍었다면 지키고,
    # 앞선 탐색이 찍었다면 목표로만 판단해 돌려준다. 경로의 소형 노드 일부는 목표에 쓸모가 있다.
    goal = Goal({"CombinedDPS": 1, "TotalEHP": 0.5})
    notables = set()
    for name in ("Grounded in the Earth", "Echoing Thunder", "Rapid Recharge"):
        node = next(n for n in caster.nodes() if n["name"] == name and "pathDist" in n)
        caster.allocate(node["id"])
        notables.add(node["id"])
    answer = caster.what_if(
        [{"removeNodes": [node]} for node in sorted(notables)],
        stats=sorted({*goal.stats, *REFUND_UTILITY_STATS}),
    )
    base = answer["base"]["stats"]
    assert all(
        goal.fitness(outcome["stats"]) == goal.fitness(base)
        for outcome in answer["results"]
    )
    original = caster.save_xml()
    # 트리를 더 키우지 않고 돌려줄 것만 본다.
    excluded = frozenset(node["id"] for node in caster.nodes(allocated=False))

    search_tree(caster, goal, TreeSearchOptions(refinements=0, excluded=excluded))
    assert notables <= set(allocated_ids(caster))

    caster.load_xml(original)
    taken_by_a_search = TreeSearchOptions(
        refinements=0, excluded=excluded, preserved_passives=frozenset()
    )
    result = search_tree(caster, goal, taken_by_a_search)
    assert notables.isdisjoint(allocated_ids(caster))
    assert result.fitness >= result.fitness_before


def test_giving_back_passives_that_grant_points_never_overspends(
    engine: Engine,
) -> None:
    # Reliquarian의 전직 노드 일부는 패시브 포인트를 더 준다. 첫 라운드가 그 포인트까지 다 쓴 뒤
    # 둘째 라운드가 그 노드를 자기가 찍은 것으로 보고 돌려주면, 나머지 트리가 예산을 넘는데도
    # PoB는 경고하지 않는다(Codex 교차검증에서 36/34로 재현).
    engine.set_class("Scion", "Reliquarian")
    engine.set_level(30)
    engine.set_skills([{"gems": [{"name": "Fireball", "level": 1}]}])
    options = BuildSearchOptions(
        parts=("tree",),
        rounds=2,
        stack_stats={"Mana": 0.001},
        tree=TreeSearchOptions(refinements=0),
    )
    search_build(engine, Goal({"Dex": 1}), options)
    points = engine.summary()["points"]
    assert points["used"] <= points["available"]
    assert points["ascendancyUsed"] <= points["ascendancyAvailable"]


def test_giving_back_manifold_master_keeps_locked_weapon_set_passives(
    caster: Engine,
) -> None:
    # Manifold Master가 셋째 무기 세트를 연다. 그 세트의 패시브는 Manifold Master의 dependents에
    # 없어서, 탐색이 찍은 것으로 보고 돌려주면 호출자가 잠근 무기 세트 III 패시브가 말없이
    # 휴면으로 빠졌다(Codex 교차검증).
    owner = next(
        c["name"]
        for c in caster.classes()["classes"]
        if "Master at Arms"
        in (a if isinstance(a, str) else a["name"] for a in c["ascendancies"])
    )
    caster.set_class(owner, "Master at Arms")
    manifold = next(n["id"] for n in caster.nodes() if n["name"] == "Manifold Master")
    caster.allocate(manifold)
    third = [
        node["id"]
        for node in caster.nodes(allocated=False, max_path_dist=1)
        if node.get("cost") == {"passive": 1} and not node.get("isAttribute")
    ][:2]
    for node in third:
        caster.allocate(node, weapon_set=3)
    assert caster.summary()["points"]["weaponSetCount"] == 3
    excluded = frozenset(node["id"] for node in caster.nodes(allocated=False))

    search_tree(
        caster,
        Goal({"Life": 1}),
        TreeSearchOptions(
            refinements=0,
            locked=frozenset(third),
            excluded=excluded,
            preserved_passives=frozenset(),
        ),
    )
    assert {manifold, *third} <= set(allocated_ids(caster))
    assert caster.summary()["points"]["weaponSetCount"] == 3
