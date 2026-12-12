"""Searching the jewels: what to socket, and what an empty socket would be worth.

The sockets the build has allocated, and the abyssal sockets of the items it wears, are searched like
any item slot (``search_gear``): every unique that fits and that a what-if can judge, against rare
jewels. The rares are composed once per search, on every base, and tried in every socket: a rare
jewel does the same wherever it sits, and composing it anew for each socket cost two minutes a round
on a character with four. Every base, because the plain jewels are equal without affixes and differ
in which affixes they can take.

A socket the build has not allocated is for the tree search to take, as the path to it plus a jewel
in it. The rares are composed for the nearest such socket, with the path to it in every what-if, and
the best of them is the jewel the tree search judges an empty socket by (``socket_jewel``). The
jewel that ends up in a socket the tree took is searched again by the next round.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Any

from pob_ai.engine import Engine, case_refusal

from ._uniques import UniqueChoice, unique_choices
from .budget import AcquisitionBudget
from .errors import SearchError
from .gear import GearMove, GearSearchOptions, GearSearchResult, search_gear
from .goal import Goal
from .rares import RareQuality, best_bases, compose_rares

#: The kinds of item slot a jewel goes into: a socket of the tree, an abyssal socket of an item.
JEWEL_KINDS = ("jewel", "abyssal")
# Jewels that are not composed: cluster jewels and blightcores add passives of their own, timeless
# jewels rewrite the passives around them, and charms do not go into sockets of the tree.
_NOT_COMPOSED = frozenset({"Cluster", "Blightcore", "Timeless", "Charm"})
_MIN_RELATIVE_GAIN = 1e-9
_MIN_PARALLEL_TRIALS = 40
_MAX_ADDITIONAL_TRIAL_WORKERS = 3


@dataclass(frozen=True)
class JewelSearchOptions:
    """How ``search_jewels`` chooses jewels.

    ``rares``, ``uniques``, ``allow_unsupported``, ``rounds`` and ``excluded_uniques`` mean what
    they mean for ``GearSearchOptions``. ``bases`` is how many bases a rare is composed on
    (``None``: all of them). Sockets named in ``locked`` are left as they are. ``stand_in`` asks for
    the jewel an empty socket is judged by (``JewelSearchResult.socket_jewel``).
    """

    rares: RareQuality | None = RareQuality()
    uniques: bool = True
    allow_unsupported: bool = False
    bases: int | None = None
    rounds: int = 2
    excluded_uniques: frozenset[str] = frozenset()
    locked: frozenset[str] = frozenset()
    stand_in: bool = True
    slots: frozenset[str] | None = None
    all_variants: bool = False
    tree_jewels: bool = False
    market: AcquisitionBudget | None = field(default=None, repr=False)


@dataclass
class JewelSearchResult(GearSearchResult):
    """What ``search_jewels`` did, and the jewel the tree search may judge an empty socket by."""

    #: An item spec as ``Engine.equip`` takes it, or None when the build has no empty socket it
    #: could take or no jewel adds anything there.
    socket_jewel: dict[str, Any] | None = None
    #: The bases rares were composed on, best first.
    composed: list[str] = field(default_factory=list)
    #: Sockets whose jewel rewrites the tree (a cluster or timeless jewel, say): a what-if can judge
    #: neither it nor anything in its place, so they stay as they are.
    left_alone: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Composed:
    """The rares composed for one socket, best first, and whether that socket is empty."""

    crafts: list[dict[str, Any]] = field(default_factory=list)
    bases: list[str] = field(default_factory=list)
    #: The best of them when they were composed for an empty socket and add something to it.
    stand_in: dict[str, Any] | None = None


def search_jewels(
    engine: Engine,
    goal: Goal,
    options: JewelSearchOptions | None = None,
    progress: Callable[[str], None] | None = None,
) -> JewelSearchResult:
    """Choose the jewels of the sockets the engine's build allocates, and compose the jewel an
    empty socket would be worth having.

    The tree, the equipment and the sockets in ``options.locked`` stay as they are, and so do
    sockets holding a jewel that rewrites the tree unless the caller ruled that jewel out.
    ``progress`` is told about every jewel that is put in.
    """
    options = options or JewelSearchOptions()
    searched_slots, left_alone = [], []
    for slot in engine.item_slots():
        if (
            slot["kind"] not in JEWEL_KINDS
            or not slot["active"]
            or slot["name"] in options.locked
            or (options.slots is not None and slot["name"] not in options.slots)
        ):
            continue
        item = slot.get("item") or {}
        if item.get("changesPassiveTree") and not (
            options.tree_jewels and item.get("physicalJewel")
        ):
            if options.tree_jewels:
                left_alone.append(slot["name"])
                continue
            if item.get("title") not in options.excluded_uniques:
                left_alone.append(slot["name"])
                continue
            # Ruled out: the item search takes it out first, and the socket is searched empty.
        searched_slots.append(slot)
    sockets = tuple(slot["name"] for slot in searched_slots)
    # A socket a rare can be judged in as it stands, for when the build has no empty one.
    plain = tuple(
        slot["name"]
        for slot in searched_slots
        if not (slot.get("item") or {}).get("changesPassiveTree")
    )
    composed = (
        _compose(engine, goal, options.rares, options.bases, plain, options.market)
        if options.rares is not None and (sockets or options.stand_in)
        else _Composed()
    )
    if options.tree_jewels and sockets:
        result = _physical_search(
            engine, goal, options, searched_slots, composed, progress
        )
    elif sockets:
        searched = search_gear(
            engine,
            goal,
            GearSearchOptions(
                slots=sockets,
                rares=None,
                uniques=options.uniques,
                allow_unsupported=options.allow_unsupported,
                rounds=options.rounds,
                excluded_uniques=options.excluded_uniques,
                all_variants=options.all_variants,
                candidates=tuple({"craft": craft} for craft in composed.crafts),
                market=options.market,
            ),
            progress,
        )
        result = JewelSearchResult(**vars(searched))
    else:
        evaluation = engine.evaluate(goal.stats)
        fitness = goal.fitness(evaluation["stats"])
        result = JewelSearchResult(
            fitness_before=fitness,
            fitness=fitness,
            shortfalls=goal.shortfalls(evaluation["stats"]),
            warnings=evaluation["warnings"],
        )
    if options.stand_in:
        result.socket_jewel = composed.stand_in
    result.composed = list(composed.bases)
    result.left_alone = left_alone
    return result


def _physical_value(
    engine: Engine,
    slot: str,
    choice: UniqueChoice,
    goal: Goal,
    baseline: dict[str, Any],
) -> float | None:
    changed = engine.equip(slot, **choice.spec)
    if changed["displaced"] or changed["deallocated"]:
        return None
    evaluation = engine.evaluate(goal.stats)
    value = goal.fitness(evaluation["stats"])
    if evaluation["mainSkill"] != baseline["mainSkill"] or set(
        evaluation["warnings"]
    ).difference(baseline["warnings"]):
        return None
    return value


def _physical_trials(
    engine: Engine,
    candidates: list[UniqueChoice],
    slot: str,
    goal: Goal,
    baseline: dict[str, Any],
    start: str,
    name: str,
) -> Iterator[float | None]:
    for choice in candidates:
        # The serial caller can save a winning build before restoring the checkpoint.
        yield _physical_value(engine, slot, choice, goal, baseline)
        engine.load_xml(start, name)


def _parallel_physical_trials(
    engine: Engine,
    candidates: list[UniqueChoice],
    slot: str,
    goal: Goal,
    baseline: dict[str, Any],
    start: str,
    name: str,
) -> list[float | None] | None:
    if len(candidates) < _MIN_PARALLEL_TRIALS:
        return None
    with engine.trial_workers(
        _MAX_ADDITIONAL_TRIAL_WORKERS, items=[choice.spec for choice in candidates]
    ) as workers:
        if not workers:
            return None
        width = len(workers) + 1

        def measure(worker: Engine, shard: int) -> list[float | None]:
            if shard:
                worker.load_xml(start, name)
            first = len(candidates) * shard // width
            last = len(candidates) * (shard + 1) // width
            return list(
                _physical_trials(
                    worker, candidates[first:last], slot, goal, baseline, start, name
                )
            )

        with ThreadPoolExecutor(max_workers=len(workers)) as executor:
            pending = [
                executor.submit(measure, worker, i)
                for i, worker in enumerate(workers, 1)
            ]
            values = measure(engine, 0)
            for job in pending:
                values.extend(job.result())
            return values


def _physical_search(
    engine: Engine,
    goal: Goal,
    options: JewelSearchOptions,
    sockets: list[dict[str, Any]],
    composed: _Composed,
    progress: Callable[[str], None] | None,
) -> JewelSearchResult:
    summary = engine.summary()
    initial = engine.evaluate(goal.stats)
    result = JewelSearchResult(fitness_before=goal.fitness(initial["stats"]))
    skipped: set[str] = set()
    regular = GearSearchOptions(
        rares=None,
        uniques=options.uniques,
        allow_unsupported=options.allow_unsupported,
        excluded_uniques=options.excluded_uniques,
        candidates=tuple({"craft": c} for c in composed.crafts),
        all_variants=options.all_variants,
        physical_jewels_separately=True,
        market=options.market,
        rounds=1,
    )
    original = engine.save_xml()
    try:
        for _ in range(options.rounds):
            moves_before = len(result.moves)
            for socket in sockets:
                slot = socket["name"]
                start = engine.save_xml()
                baseline = engine.evaluate(goal.stats)
                best = goal.fitness(baseline["stats"])
                winner = start
                move = None
                worn = engine.get_item(slot).get("item", {})
                ruled_out = worn.get("title") in options.excluded_uniques
                if ruled_out:
                    removal = engine.unequip(slot)
                    if removal["deallocated"] or removal["displaced"]:
                        engine.load_xml(start, summary["name"])
                        continue
                    result.ruled_out.append((slot, worn["title"]))
                    start = winner = engine.save_xml()
                    baseline = engine.evaluate(goal.stats)
                    best = goal.fitness(baseline["stats"])
                can_trial = True
                if worn.get("physicalJewel") and not ruled_out:
                    removed = engine.unequip(slot)
                    can_trial = not removed["deallocated"] and not removed["displaced"]
                if can_trial:
                    ordinary = search_gear(
                        engine, goal, replace(regular, slots=(slot,))
                    )
                    skipped.update(ordinary.skipped_unsupported)
                    after = engine.evaluate(goal.stats)
                    if (
                        ordinary.moves
                        and ordinary.fitness > best + abs(best) * _MIN_RELATIVE_GAIN
                        and not set(after["warnings"]).difference(baseline["warnings"])
                        and baseline["mainSkill"] == after["mainSkill"]
                    ):
                        move = ordinary.moves[-1]
                        best, winner = ordinary.fitness, engine.save_xml()
                engine.load_xml(start, summary["name"])
                if options.uniques and socket["kind"] == "jewel":
                    candidates = [
                        c
                        for c in unique_choices(
                            engine,
                            slot,
                            summary["level"],
                            summary["className"],
                            options.excluded_uniques,
                            options.allow_unsupported,
                            skipped,
                            physical=True,
                            variants=options.all_variants,
                            market=options.market,
                        )
                        if options.market is None
                        or options.market.item(slot, c.spec, c.info)
                    ]
                    parallel_values = _parallel_physical_trials(
                        engine, candidates, slot, goal, baseline, start, summary["name"]
                    )
                    values: Iterable[float | None] = (
                        parallel_values
                        if parallel_values is not None
                        else _physical_trials(
                            engine,
                            candidates,
                            slot,
                            goal,
                            baseline,
                            start,
                            summary["name"],
                        )
                    )
                    physical_winner = None
                    # The threshold is relative to the best value encountered so far.
                    for c, value in zip(candidates, values, strict=True):
                        if (
                            value is None
                            or not value > best + abs(best) * _MIN_RELATIVE_GAIN
                        ):
                            continue
                        best = value
                        move = GearMove(slot, c.name, c.spec, value)
                        if parallel_values is not None:
                            physical_winner = c
                        else:
                            winner = engine.save_xml()
                    if physical_winner is not None:
                        replay = _physical_value(
                            engine, slot, physical_winner, goal, baseline
                        )
                        if replay != best:
                            raise SearchError(
                                f"{slot}: physical jewel {physical_winner.name} "
                                f"scored {best:.10g} in trials and {replay} on verification"
                            )
                        winner = engine.save_xml()
                if move:
                    engine.load_xml(winner, summary["name"])
                    result.moves.append(move)
                    if progress:
                        progress(f"{slot}: {move.name}, fitness {best:.4g}")
            if len(result.moves) == moves_before:
                break
    except BaseException:
        if not engine.closed:
            engine.load_xml(original, summary["name"])
        raise
    final = engine.evaluate(goal.stats)
    result.fitness = goal.fitness(final["stats"])
    result.shortfalls = goal.shortfalls(final["stats"])
    result.warnings = final["warnings"]
    result.skipped_unsupported = sorted(skipped)
    return result


def _compose(
    engine: Engine,
    goal: Goal,
    quality: RareQuality,
    bases: int | None,
    sockets: tuple[str, ...],
    market: AcquisitionBudget | None,
) -> _Composed:
    """Rares composed on every base for the nearest empty socket the build could take, with the
    path to it; for the first of ``sockets`` when there is no such socket."""
    opening = _nearest_opening(engine, goal)
    if opening is not None:
        slot, around = opening.slot, opening.case
    elif sockets:
        slot, around = sockets[0], {}
    else:
        return _Composed()
    level = engine.summary()["level"]
    leaders = best_bases(
        engine, goal, slot, level, bases, _NOT_COMPOSED, around, market=market
    )
    rares = compose_rares(engine, goal, slot, leaders, level, quality, around)
    # Best first; the bases came best first with ties by name, and a stable sort keeps that.
    rares.sort(key=lambda rare: -rare.fitness)
    crafts = [rare.craft for rare in rares]
    names = [craft["base"] for craft in crafts]
    if opening is None or not rares:
        return _Composed(crafts, names)
    best = rares[0]
    without = opening.fitness
    if not best.fitness > without + abs(without) * _MIN_RELATIVE_GAIN:
        return _Composed(crafts, names)
    return _Composed(crafts, names, {"craft": best.craft})


@dataclass(frozen=True)
class _Opening:
    """엔진이 잴 수 있는 가장 가까운 빈 소켓: 아이템 슬롯, 경로째 찍는 케이스, 보석 없이 그 경로만
    찍었을 때의 적합도."""

    slot: str
    case: dict[str, Any]
    fitness: float


def _nearest_opening(engine: Engine, goal: Goal) -> _Opening | None:
    """가까운 빈 소켓부터 경로째 재 보고, 엔진이 잴 수 있는 첫 소켓을 고른다. 경로에 PoE 2 무기
    세트 변경이 걸리면 엔진이 그 케이스를 거절한다."""
    empty = {
        slot["nodeId"]: slot["name"]
        for slot in engine.item_slots()
        if slot["kind"] == "jewel" and "item" not in slot
    }
    reachable = sorted(
        (node["pathDist"], node["id"])
        for node in engine.nodes(allocated=False, types=["Socket"])
        if node.get("cost") is not None and node["id"] in empty
    )
    for _, node in reachable:
        case = {"addNodes": [node], "includePath": True}
        (outcome,) = engine.what_if(
            [case],
            stats=goal.stats,
            full_dps="FullDPS" in goal.stats,
            per_case_status=True,
        )["results"]
        if case_refusal(outcome, expected={"unsupported_what_if"}) is None:
            return _Opening(empty[node], case, goal.fitness(outcome["stats"]))
    return None
