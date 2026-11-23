"""Composing rare items, and magic flasks, from Path of Building's affix pool.

An item is built for one slot of the build the engine holds: the affix that gains the most fitness
is added until nothing more helps or the item is full. How good an item may be is not for the search
to decide; :class:`RareQuality` states it. A flask takes one prefix and one suffix, as the engine's
crafting makes it magic.

Every what-if carries ``around``: what has to hold for an item in the slot to count at all, as a
flask being in use or the path to a socket the build has not allocated.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from pob_ai.engine import Engine

from .goal import Goal

_MIN_RELATIVE_GAIN = 1e-9


@dataclass(frozen=True)
class RareQuality:
    """The rares a search may assume the character can get.

    ``tier`` 1 means the best tier of every affix that an item of ``item_level`` can roll, 2 the tier
    below it, and so on. ``roll`` is where each affix sits in its range. ``prefixes`` and ``suffixes``
    cap how many of each an item carries (three is a full item).
    """

    tier: int = 2
    roll: float = 0.5
    prefixes: int = 3
    suffixes: int = 3
    item_level: int = 84

    def __post_init__(self) -> None:
        if self.tier < 1 or not 0 <= self.roll <= 1:
            raise ValueError(
                "a rare's tier starts at 1 and its roll lies between 0 and 1"
            )


@dataclass(frozen=True)
class ComposedRare:
    """A rare for a slot: the craft spec to equip it and the fitness the build would have with it."""

    craft: dict[str, Any]
    fitness: float


def best_bases(
    engine: Engine,
    goal: Goal,
    slot: str,
    level: int,
    count: int | None,
    excluded_subtypes: frozenset[str] = frozenset(),
    around: Mapping[str, Any] | None = None,
) -> list[str]:
    """The ``count`` bases that, without any affix, serve the goal best in the slot; all of them
    for ``None``, best first."""
    bases = [
        base["name"]
        for base in engine.item_bases(slot)
        if (base["requirements"].get("level") or 0) <= level
        and base.get("subType") not in excluded_subtypes
    ]
    if not bases:
        return []
    answer = engine.what_if(
        [_case(slot, {"base": base}, around) for base in bases], stats=goal.stats
    )
    ranked = sorted(
        zip(bases, answer["results"]),
        key=lambda pair: (-goal.fitness(pair[1]["stats"]), pair[0]),
    )
    return [base for base, _ in ranked[:count]]


def compose_rare(
    engine: Engine,
    goal: Goal,
    slot: str,
    base: str,
    level: int,
    quality: RareQuality,
    around: Mapping[str, Any] | None = None,
) -> ComposedRare:
    """The item of that base which serves the goal best in the slot, built affix by affix."""
    craft: dict[str, Any] = {"base": base, "prefixes": [], "suffixes": []}
    blank = engine.what_if([_case(slot, craft, around)], stats=goal.stats)
    fitness = goal.fitness(blank["results"][0]["stats"])
    while True:
        additions = _additions(engine.affixes(craft), craft, level, quality)
        if not additions:
            return ComposedRare(craft, fitness)
        answer = engine.what_if(
            [_case(slot, addition, around) for addition in additions],
            stats=goal.stats,
        )
        gained, _, best = max(
            (goal.fitness(outcome["stats"]), -index, addition)
            for index, (addition, outcome) in enumerate(
                zip(additions, answer["results"])
            )
        )
        if gained <= fitness + abs(fitness) * _MIN_RELATIVE_GAIN:
            return ComposedRare(craft, fitness)
        craft, fitness = best, gained


def _case(
    slot: str, craft: dict[str, Any], around: Mapping[str, Any] | None
) -> dict[str, Any]:
    """A what-if case with the item in the slot and what has to hold for it to count."""
    return {**(around or {}), "item": {"slot": slot, "craft": craft}}


def _additions(
    info: dict[str, Any], craft: dict[str, Any], level: int, quality: RareQuality
) -> list[dict[str, Any]]:
    """The item with one more affix, for every affix family it may still take at the allowed tier."""
    room = {
        "Prefix": min(quality.prefixes, info["prefixes"]["limit"])
        - info["prefixes"]["used"],
        "Suffix": min(quality.suffixes, info["suffixes"]["limit"])
        - info["suffixes"]["used"],
    }
    families: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for affix in info["affixes"]:
        # A character can use an item from 80% of its highest affix level on (Item:Craft).
        usable = (
            affix["level"] <= quality.item_level and affix["level"] * 4 // 5 <= level
        )
        if room[affix["type"]] > 0 and usable:
            families.setdefault((affix["type"], affix["family"]), []).append(affix)

    additions = []
    for (affix_type, _), tiers in sorted(families.items()):
        tiers.sort(key=lambda affix: (affix["level"], affix["id"]))
        chosen = tiers[max(0, len(tiers) - quality.tier)]
        field = "prefixes" if affix_type == "Prefix" else "suffixes"
        entry = {"mod": chosen["id"], "range": quality.roll}
        additions.append({**craft, field: [*craft[field], entry]})
    return additions
