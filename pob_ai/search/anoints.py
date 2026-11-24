"""Compare oil-recipe notables on the worn amulet using the active tree."""

from collections.abc import Callable, Collection
from dataclasses import dataclass

from pob_ai.engine import Engine

from .goal import Goal, Stats
from .warnings import introduced


@dataclass(frozen=True)
class AnointMove:
    name: str
    raw: str
    fitness: float


def search_anoint(
    engine: Engine,
    goal: Goal,
    *,
    excluded: Collection[int] = (),
    allow_unsupported: bool = False,
    score: Callable[[Stats], float] | None = None,
) -> AnointMove | None:
    """Measure every eligible notable in one batch, then retain an improving real equip."""
    item = engine.get_item("Amulet").get("item")
    if not item or not item.get("anointable"):
        return None
    names = sorted(
        {
            n["name"]
            for n in engine.anoints()
            if not n["allocated"]
            and n["id"] not in excluded
            and (allow_unsupported or not n["unsupported"])
            and n["name"] not in item["anoints"]
        }
    )
    if not names:
        return None
    scoring = score or goal.fitness
    evaluation = engine.evaluate(goal.stats)
    floor = scoring(evaluation["stats"]) * (1 + 1e-9)
    raw = item["raw"]
    results = engine.what_if(
        [{"item": {"slot": "Amulet", "raw": raw, "anoint": name}} for name in names],
        stats=goal.stats,
        full_dps="FullDPS" in goal.stats,
    )["results"]
    ranked = sorted(zip(names, results), key=lambda row: -scoring(row[1]["stats"]))
    original, title = engine.save_xml(), engine.summary()["name"]
    for name, prediction in ranked:
        if scoring(prediction["stats"]) <= floor:
            break
        keep = False
        try:
            equipped = engine.equip("Amulet", raw=raw, anoint=name)
            actual = engine.evaluate(goal.stats)
            fitness = scoring(actual["stats"])
            keep = (
                fitness > floor
                and not equipped["displaced"]
                and actual["mainSkill"] == evaluation["mainSkill"]
                and not introduced(evaluation["warnings"], actual["warnings"])
            )
            if keep:
                return AnointMove(name, raw, fitness)
        finally:
            if not keep:
                engine.load_xml(original, title)
    return None
