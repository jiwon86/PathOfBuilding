"""Composing rare items, and magic flasks, from Path of Building's affix pool.

An item is built for one slot of the build the engine holds: the affix that gains the most fitness
is added until nothing more helps or the item is full. How good an item may be is not for the search
to decide; :class:`RareQuality` states it. A flask takes one prefix and one suffix, as the engine's
crafting makes it magic. In Path of Exile 2 the item then takes runes the same way, one socket at a
time, in as many rune sockets as Artificer's Orbs give its base in the game.

Every what-if carries ``around``: what has to hold for an item in the slot to count at all, as a
flask being in use or the path to a socket the build has not allocated.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any, Mapping

from pob_ai.engine import Engine
from ._runes import rune_fillings
from .budget import AcquisitionBudget

from .goal import Goal, Stats

_MIN_RELATIVE_GAIN = 1e-9


@dataclass(frozen=True)
class RareQuality:
    """The rares a search may assume the character can get.

    ``tier`` 1 means the best tier of every affix that an item of ``item_level`` can roll, 2 the tier
    below it, and so on. ``roll`` is where each affix sits in its range. ``prefixes`` and ``suffixes``
    cap how many of each an item carries. A bench craft consumes one of those affixes. Eldritch
    implicits use one slot on each side with Exceptional, Grand, Greater or Lesser currency at
    tiers 1, 2, 3 or 4 and below.
    """

    tier: int = 2
    roll: float = 0.5
    prefixes: int = 3
    suffixes: int = 3
    item_level: int = 84
    bench: bool = False
    eldritch: bool = False

    def __post_init__(self) -> None:
        if self.tier < 1 or not 0 <= self.roll <= 1:
            raise ValueError(
                "a rare's tier starts at 1 and its roll lies between 0 and 1"
            )


@dataclass(frozen=True)
class ComposedRare:
    """A rare for a slot: the craft spec, the runes in its sockets (Path of Exile 2) and the
    fitness the build would have with it."""

    craft: dict[str, Any]
    fitness: float
    runes: tuple[str, ...] = ()

    @property
    def item(self) -> dict[str, Any]:
        """The item spec that equips it."""
        return _rare_item(self.craft, self.runes)


def permanent_flask_crafts(
    engine: Engine, level: int, item_level: int
) -> list[dict[str, Any]]:
    """마법사의 피에 쓸 플라스크의 실제 접두 및 효과 증폭 인챈트를 함께 고른다."""
    bases = [
        {"base": b["name"], "itemLevel": item_level}
        for b in engine.item_bases("Flask 1")
        if b.get("utilityFlask") and b["requirements"].get("level", 0) <= level
    ]
    crafts = []
    for base, pool in zip(bases, engine.affix_pools(bases), strict=True):
        effect = next(
            (
                line
                for line in pool.get("enchants", {}).get("ENKINDLING", ())
                if line.partition("/")[0].casefold().endswith("% increased effect")
            ),
            None,
        )
        prefixes = [
            a
            for a in pool["affixes"]
            if a["type"] == "Prefix"
            and a["level"] <= item_level
            and a["level"] * 4 // 5 <= level
            and any(line.casefold() == "25% increased effect" for line in a["lines"])
        ]
        if effect and prefixes:
            mod = max(prefixes, key=lambda a: (a["level"], a["id"]))
            crafts.append(
                {
                    **base,
                    "prefixes": [{"mod": mod["id"], "range": 1.0}],
                    "enchant": {"orb": "ENKINDLING", "mod": effect, "range": 1.0},
                }
            )
    return crafts


def weapon_kind(row: Mapping[str, Any]) -> str | None:
    """What an item is in the weapon slots, so that weapon pairs compare the leading few of each
    kind: its weapon form ("one-hand", "two-hand", "bow", "wand", "shield", "quiver"), or else its
    item type. PoE2's caster staves, wands and sceptres and its foci have no weapon form, as they
    are not weapons, but a pair can hold them all the same."""
    return row.get("weaponForm") or row.get("type")


def best_bases(
    engine: Engine,
    goal: Goal,
    slot: str,
    level: int,
    count: int | None,
    excluded_subtypes: frozenset[str] = frozenset(),
    around: Mapping[str, Any] | None = None,
    *,
    score: Callable[[Stats], float] | None = None,
    per_weapon_form: bool = False,
    scaling_bases: bool = False,
    market: AcquisitionBudget | None = None,
) -> list[str]:
    """The ``count`` bases that, without any affix, serve the goal best in the slot; all of them
    for ``None``, best first. With ``scaling_bases``, include eligible bases whose implicit
    changes explicit affix limits or magnitudes."""
    entries = {
        base["name"]: base
        for base in engine.item_bases(slot)
        if (base["requirements"].get("level") or 0) <= level
        and base.get("subType") not in excluded_subtypes
        and (not market or market.item(slot, {"craft": {"base": base["name"]}}))
    }
    bases = list(entries)
    if not bases or count == 0:
        return []
    answer = engine.what_if(
        [_case(slot, {"base": base}, around) for base in bases],
        stats=goal.stats,
        full_dps="FullDPS" in goal.stats,
    )
    fitness = score or goal.fitness
    ranked = sorted(
        zip(bases, answer["results"]),
        key=lambda pair: (-fitness(pair[1]["stats"]), pair[0]),
    )
    if per_weapon_form:
        seen: set[str] = set()
        leaders = []
        for base, _ in ranked:
            kind = weapon_kind(entries[base])
            if kind and kind not in seen:
                leaders.append(base)
                seen.add(kind)
    else:
        leaders = [base for base, _ in ranked[:count]]
    if scaling_bases:
        leaders.extend(
            base
            for base, _ in ranked
            if entries[base].get("scalesAffixes") and base not in leaders
        )
    return leaders


def compose_rare(
    engine: Engine,
    goal: Goal,
    slot: str,
    base: str,
    level: int,
    quality: RareQuality,
    around: Mapping[str, Any] | None = None,
    *,
    score: Callable[[Stats], float] | None = None,
    market: AcquisitionBudget | None = None,
) -> ComposedRare:
    """The item of that base which serves the goal best in the slot, built affix by affix."""
    return compose_rares(
        engine, goal, slot, [base], level, quality, around, score=score, market=market
    )[0]


def compose_rares(
    engine: Engine,
    goal: Goal,
    slot: str,
    bases: list[str],
    level: int,
    quality: RareQuality,
    around: Mapping[str, Any] | None = None,
    *,
    score: Callable[[Stats], float] | None = None,
    market: AcquisitionBudget | None = None,
) -> list[ComposedRare]:
    """각 베이스의 독립적인 그리디 탐색에서 같은 단계의 후보를 함께 계산한다.

    In Path of Exile 2 each rare then takes runes; ``market`` keeps those to the runes the budget
    admits.
    """
    if not bases:
        return []
    if engine.game == "poe2" and (quality.bench or quality.eldritch):
        quality = replace(quality, bench=False, eldritch=False)
    if not engine.accelerated and len(bases) > 1:
        return [
            compose_rare(
                engine,
                goal,
                slot,
                base,
                level,
                quality,
                around,
                score=score,
                market=market,
            )
            for base in bases
        ]

    evaluate_score = score or goal.fitness

    def measure(cases: list[dict[str, Any]]) -> list[float]:
        if not cases:
            return []
        answer = engine.what_if(
            cases, stats=goal.stats, full_dps="FullDPS" in goal.stats
        )
        return [evaluate_score(r["stats"]) for r in answer["results"]]

    def fitnesses(crafts: list[dict[str, Any]]) -> list[float]:
        return measure([_case(slot, c, around) for c in crafts])

    crafts: list[dict[str, Any]] = [
        {"base": b, "prefixes": [], "suffixes": []} for b in bases
    ]
    if quality.bench or quality.eldritch:
        for craft in crafts:
            craft["itemLevel"] = quality.item_level
    scores = fitnesses(crafts)
    active = list(range(len(crafts)))
    tier = min(6, quality.tier + 2) if quality.eldritch else None
    while active:
        active_crafts = [crafts[i] for i in active]
        pools = (
            engine.affix_pools(active_crafts, bench=quality.bench, eldritch_tier=tier)
            if len(active) > 1
            else [
                engine.affixes(
                    active_crafts[0], bench=quality.bench, eldritch_tier=tier
                )
            ]
        )
        groups = [
            _additions(pool, craft, level, quality)
            for pool, craft in zip(pools, active_crafts, strict=True)
        ]
        measured = fitnesses([item for group in groups for item in group])
        next_active = []
        offset = 0
        for i, group in zip(active, groups, strict=True):
            if not group:
                continue
            best = max(range(len(group)), key=lambda j: measured[offset + j])
            gained = measured[offset + best]
            offset += len(group)
            if gained <= scores[i] + abs(scores[i]) * _MIN_RELATIVE_GAIN:
                continue
            crafts[i], scores[i] = group[best], gained
            next_active.append(i)
        active = next_active
    runes = _fill_rune_sockets(
        engine, slot, crafts, scores, level, around, measure, market
    )
    return [
        ComposedRare(c, s, tuple(r))
        for c, s, r in zip(crafts, scores, runes, strict=True)
    ]


def _fill_rune_sockets(
    engine: Engine,
    slot: str,
    crafts: list[dict[str, Any]],
    scores: list[float],
    level: int,
    around: Mapping[str, Any] | None,
    measure: Callable[[list[dict[str, Any]]], list[float]],
    market: AcquisitionBudget | None,
) -> list[list[str]]:
    """The runes for each craft, put in one socket at a time while a rune still gains fitness; the
    craft gets a socket for each. A base takes as many as Artificer's Orbs give it in the game
    (``runeSockets``), not the further ones only corruption adds. ``scores`` becomes the fitness
    with the runes."""
    runes: list[list[str]] = [[] for _ in crafts]
    if not engine.profile.has_runes:
        return runes
    sockets = {b["name"]: b.get("runeSockets") or 0 for b in engine.item_bases(slot)}
    active = [i for i, craft in enumerate(crafts) if sockets[craft["base"]]]
    pools = {i: engine.runes(craft=crafts[i]) for i in active}
    while active:
        cases, fillings = [], []
        for i in active:
            for _, names in rune_fillings(pools[i], runes[i], len(runes[i]), level):
                if market and not market.item(slot, _rare_item(crafts[i], names)):
                    continue
                cases.append(_case(slot, crafts[i], around, names))
                fillings.append((i, names))
        best: dict[int, tuple[float, list[str]]] = {}
        for (i, names), value in zip(fillings, measure(cases), strict=True):
            if i not in best or value > best[i][0]:
                best[i] = (value, names)
        next_active = []
        for i in active:
            if i not in best:
                continue
            gained, names = best[i]
            if gained <= scores[i] + abs(scores[i]) * _MIN_RELATIVE_GAIN:
                continue
            scores[i], runes[i] = gained, names
            if len(names) < sockets[crafts[i]["base"]]:
                next_active.append(i)
        active = next_active
    return runes


def _rare_item(craft: dict[str, Any], runes: Sequence[str]) -> dict[str, Any]:
    """The item spec of a craft with runes: each rune brings its own socket."""
    return {"craft": craft, "runes": list(runes)} if runes else {"craft": craft}


def _case(
    slot: str,
    craft: dict[str, Any],
    around: Mapping[str, Any] | None,
    runes: Sequence[str] = (),
) -> dict[str, Any]:
    """A what-if case with the item in the slot and what has to hold for it to count."""
    return {**(around or {}), "item": {"slot": slot, **_rare_item(craft, runes)}}


def _additions(
    info: dict[str, Any], craft: dict[str, Any], level: int, quality: RareQuality
) -> list[dict[str, Any]]:
    """The item with one more affix, for every affix family it may still take at the allowed tier."""
    prefix_limit, suffix_limit = info["prefixes"]["limit"], info["suffixes"]["limit"]
    # 반대쪽 한도를 채우고도 남는 제작 예산만 네 번째 접사에 넘긴다.
    prefixes, suffixes = quality.prefixes, quality.suffixes
    if prefix_limit > 3 and prefixes:
        prefixes += max(0, quality.suffixes - suffix_limit)
    if suffix_limit > 3 and suffixes:
        suffixes += max(0, quality.prefixes - prefix_limit)
    room = {
        "Prefix": min(prefixes, prefix_limit) - info["prefixes"]["used"],
        "Suffix": min(suffixes, suffix_limit) - info["suffixes"]["used"],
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
    bench: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for mod in info.get("enhancements", ()):
        if mod["level"] > quality.item_level:
            continue
        if mod["kind"] == "bench":
            if room[mod["type"]] > 0 and mod["level"] * 4 // 5 <= level:
                bench.setdefault((mod["group"], mod["family"]), []).append(mod)
        else:
            additions.append(
                {**craft, mod["kind"]: {"mod": mod["id"], "range": quality.roll}}
            )
    for tiers in bench.values():
        tiers.sort(key=lambda mod: (mod["level"], int(mod["id"])), reverse=True)
        chosen = tiers[min(quality.tier, len(tiers)) - 1]
        additions.append(
            {**craft, "bench": {"mod": chosen["id"], "range": quality.roll}}
        )
    return additions
