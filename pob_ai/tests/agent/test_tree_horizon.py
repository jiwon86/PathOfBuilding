"""MCP 빌드 탐색은 PoE 2 트리에서 가까운 소형 노드 너머의 노터블까지 본다."""

from __future__ import annotations

from dataclasses import replace

import pytest

from pob_ai.agent.builds import BuildSession
from pob_ai.agent.steering import Steering
from pob_ai.agent.tools.searching import _options
from pob_ai.engine import Engine
from pob_ai.search import TreeSearchOptions, balanced_goal, search_tree

# 저항은 장비가 채운 것으로 둔다: 점수가 저항 부족 벌점이 아니라 피해와 생존력을 본다.
GEAR = (
    "+150% to all Elemental Resistances\n+30% to Chaos Resistance\n"
    "+150 to maximum Life\n+200 to maximum Energy Shield"
)


def spark_sorceress(engine: Engine) -> Engine:
    engine.new_build()
    engine.set_class("Sorceress", "Stormweaver")
    engine.set_level(90)
    engine.equip(
        "Ring 1",
        raw="Rarity: Rare\nLoop\nGold Ring\nImplicits: 0\n+50 to Intelligence\n+50 to Strength\n+50 to Dexterity\n200% increased Mana Regeneration Rate",
    )
    engine.set_skills([{"gems": [{"name": "Spark", "level": 19}]}])
    engine.set_config(custom_mods=GEAR)
    return engine


def test_poe2_build_search_looks_past_the_nearest_small_passives(
    poe2_engine: Engine,
) -> None:
    # 가까운 소형 노드가 늘 조금씩 개선하는 동안 horizon 밖의 노터블은 평가되지 않는다. PoE 2는
    # 노터블 묶음 사이가 멀어서 기본 horizon(6)으로는 먼 피해 노터블을 끝내 보지 못했다.
    seed = spark_sorceress(poe2_engine).save_xml()
    session = BuildSession("spark", poe2_engine)
    tree = _options(session, {"effort": "quick"}, Steering()).tree
    goal = balanced_goal()

    near = search_tree(
        poe2_engine,
        goal,
        replace(tree, horizon=TreeSearchOptions().horizon),
    )
    poe2_engine.load_xml(seed)
    far = search_tree(poe2_engine, goal, tree)
    assert tree.horizon > TreeSearchOptions().horizon
    assert far.fitness > 1.2 * near.fitness


@pytest.mark.parametrize(
    ("game", "quick", "normal"), [("poe1", 4, 6), ("poe2", 12, 12)]
)
def test_tree_horizon_follows_the_game(
    engine: Engine, poe2_engine: Engine, game: str, quick: int, normal: int
) -> None:
    # PoE 1은 그대로 두고 PoE 2만 넓힌다: PoE 1은 9와 12의 결과가 엇갈렸다.
    session = BuildSession("build", poe2_engine if game == "poe2" else engine)
    horizons = [
        _options(session, {"effort": effort}, Steering()).tree.horizon
        for effort in ("quick", "normal")
    ]
    assert horizons == [quick, normal]
