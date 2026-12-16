"""진단용 기본값과 실제로 장착할 수 있는 주얼 변형을 구분한다."""

from collections.abc import Callable

import pytest

from pob_ai.engine import Engine
from pob_ai.games import GameId
from pob_ai.search import balanced_goal, search_jewels
from pob_ai.search._uniques import unique_choices

from ..helpers import sockets


def test_default_jewel_search_compares_playable_jewels(poe2_engine: Engine) -> None:
    engine = poe2_engine
    engine.set_class("Sorceress")
    engine.set_level(90)
    engine.set_skills([{"gems": [{"name": "Spark", "level": 1}]}])
    socket = sockets(engine, "none")[0]["id"]
    engine.allocate(socket)
    goal = balanced_goal()

    result = search_jewels(engine, goal)

    assert result.fitness > result.fitness_before
    assert result.fitness == goal.fitness(engine.evaluate(goal.stats)["stats"])
    assert engine.get_item(f"Jewel {socket}")["item"].get("title") != "From Nothing"
    assert "From Nothing" not in result.skipped_unsupported


@pytest.mark.parametrize(
    ("game", "title"), [("poe1", "Impossible Escape"), ("poe2", "From Nothing")]
)
def test_physical_search_excludes_implicit_and_explicit_test_variants(
    engine_for_game: Callable[[GameId], Engine], game: GameId, title: str
) -> None:
    engine = engine_for_game(game)
    engine.set_level(90)
    socket = sockets(engine, "none")[0]["id"]
    slot = f"Jewel {socket}"
    engine.allocate(socket)
    excluded = frozenset(r["title"] for r in engine.uniques(slot=slot)) - {title}
    summary = engine.summary()
    skipped: set[str] = set()

    def choices(variants: bool) -> list[dict]:
        return [
            choice.spec
            for choice in unique_choices(
                engine,
                slot,
                summary["level"],
                summary["className"],
                excluded,
                True,
                skipped,
                physical=True,
                variants=variants,
            )
        ]

    assert not choices(False)
    assert not skipped
    specs = choices(True)
    assert {spec["variant"] for spec in specs} == set(
        engine.unique(title)["variants"]
    ) - {"Everything (QoL Test Variant)"}
    selected = next(spec for spec in specs if spec["variant"] == "Blood Magic")
    item = engine.equip(slot, **selected)["item"]
    assert item["variant"] == "Blood Magic"
    assert item["jewelRadius"]["active"] and "jewelRadii" not in item
