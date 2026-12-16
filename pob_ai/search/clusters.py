"""Screen cluster affixes together, then measure actual jewel subgraphs and their point costs."""

from __future__ import annotations

from dataclasses import dataclass, field
from collections.abc import Collection
from itertools import combinations, product
from typing import Any

from pob_ai.engine import Engine
from ._basis import combat_configuration, without_temporary_flasks

from .goal import Goal
from .tree import TreeSearchOptions, refund_to_budget
from .warnings import introduced


@dataclass(frozen=True)
class ClusterSearchOptions:
    top_k: int = 2
    max_sockets: int = 2
    max_refunds: int = 12
    item_level: int = 84
    slots: frozenset[str] | None = None
    node_counts: tuple[int, ...] = (8,)

    def __post_init__(self) -> None:
        if (
            self.top_k < 1
            or self.max_sockets < 1
            or self.max_refunds < 0
            or not 1 <= self.item_level <= 100
            or not self.node_counts
            or any(n not in range(8, 13) for n in self.node_counts)
        ):
            raise ValueError(
                "cluster search needs a positive shortlist and socket count, a nonnegative refund budget, item level 1 to 100 and node counts from 8 to 12"
            )


@dataclass(frozen=True)
class ClusterMove:
    slot: str
    craft: dict[str, Any]
    notables: tuple[str, ...]
    refunded: tuple[int, ...]
    inner_socket: str | None
    fitness: float
    small_passives: int = 0


@dataclass
class ClusterSearchResult:
    fitness_before: float
    fitness: float
    moves: list[ClusterMove] = field(default_factory=list)
    candidates: int = 0
    trials: int = 0


def eligible_cluster_sockets(
    engine: Engine, tree: TreeSearchOptions, options: ClusterSearchOptions
) -> list[dict[str, Any]]:
    slots = {s["nodeId"]: s for s in engine.item_slots() if s["kind"] == "jewel"}
    choices = []
    for n in engine.nodes(types=["Socket"], paths=True):
        slot = slots.get(n["id"])
        if not slot or n.get("clusterJewelSize") != "Large" or "pathDist" not in n:
            continue
        if (
            n["id"] in tree.locked
            or slot["name"] in tree.locked_sockets
            or options.slots is not None
            and slot["name"] not in options.slots
            or tree.excluded.intersection((n["id"], *n.get("path", ())))
            or slot.get("item", {}).get("changesPassiveTree")
        ):
            continue
        choices.append({**n, "slot": slot["name"]})
    return sorted(choices, key=lambda n: (n["pathDist"], n["id"]))


def _shortlist(
    engine: Engine, goal: Goal, options: ClusterSearchOptions, level: int
) -> list[tuple[dict[str, Any], dict[str, float]]]:
    catalogue = engine.cluster_options()
    skills = [s for s in catalogue["skills"] if s["previewable"]]

    def usable(n: dict[str, Any]) -> bool:
        return (
            n["previewable"]
            and not n.get("unsupported")
            and n["level"] <= options.item_level
            and n["level"] * 4 // 5 <= level
        )

    lines = sorted(
        {
            tuple(e["stats"])
            for s in skills
            for e in (
                s,
                *(n for n in s["notables"] if usable(n)),
                *(
                    n
                    for n in s["smallAffixes"]
                    if options.node_counts != (8,) and usable(n) and n["stats"]
                ),
            )
        }
    )
    if not lines:
        return []
    batch = engine.what_if(
        [{"extraMods": list(v)} for v in lines],
        stats=goal.stats,
        full_dps="FullDPS" in goal.stats,
    )
    base = goal.fitness(batch["base"]["stats"])
    gain = {
        v: goal.fitness(out["stats"]) - base for v, out in zip(lines, batch["results"])
    }
    ranked = []
    for skill in skills:
        mods = [n for n in skill["notables"] if usable(n)]
        weight = {n["name"]: gain[tuple(n["stats"])] for n in mods}
        prefixes = [n for n in mods if n["type"] == "Prefix"]
        suffixes = [n for n in mods if n["type"] == "Suffix"]
        prefix_sets = [
            group
            for count in range(min(2, len(prefixes)) + 1)
            for group in combinations(prefixes, count)
        ]
        suffix_sets = [(), *((n,) for n in suffixes)]
        for pre, suf in product(prefix_sets, suffix_sets):
            selected = (*pre, *suf)
            if not selected or len({n["group"] for n in selected}) != len(selected):
                continue
            estimate = (6 - len(selected)) * gain[tuple(skill["stats"])] + sum(
                weight[n["name"]] for n in selected
            )
            craft = {
                "base": catalogue["base"],
                "itemLevel": options.item_level,
                "cluster": {"skill": skill["id"], "nodes": 8},
                "prefixes": [{"mod": n["id"]} for n in pre],
                "suffixes": [{"mod": n["id"]} for n in suf],
            }
            ranked.append(
                (estimate, skill["id"], tuple(n["id"] for n in selected), craft, weight)
            )
    ranked.sort(key=lambda row: (-row[0], -len(row[2]), row[1], row[2]))
    choices = []
    for count in dict.fromkeys(options.node_counts):
        for row in ranked[: options.top_k]:
            craft = {**row[3], "cluster": {**row[3]["cluster"], "nodes": count}}
            choices.append((craft, row[4]))
        if options.node_counts == (8,):
            continue
        small_ranked = []
        for skill in skills:
            families: dict[str, dict[str, Any]] = {}
            for mod in skill["smallAffixes"]:
                if usable(mod) and (
                    mod["group"] not in families
                    or mod["level"] > families[mod["group"]]["level"]
                ):
                    families[mod["group"]] = mod

            def value(mod: dict[str, Any]) -> float:
                return gain.get(tuple(mod["stats"]), 0)

            prefixes = [m for m in families.values() if m["type"] == "Prefix"]
            suffixes = sorted(
                (
                    m
                    for m in families.values()
                    if m["type"] == "Suffix" and value(m) > 0
                ),
                key=lambda m: (-value(m), m["id"]),
            )[:2]
            best_weight = float("-inf")
            best_pre: tuple[dict[str, Any], ...] = ()
            for size in range(min(2, len(prefixes)) + 1):
                for picks in combinations(prefixes, size):
                    effect = sum(m.get("effect", 0) for m in picks)
                    weight = (
                        gain[tuple(skill["stats"])]
                        + sum(value(m) for m in (*picks, *suffixes))
                    ) * (1 + effect / 100)
                    if weight > best_weight:
                        best_weight, best_pre = weight, picks
            small_ranked.append(
                (
                    best_weight,
                    skill["id"],
                    {
                        "base": catalogue["base"],
                        "itemLevel": options.item_level,
                        "cluster": {"skill": skill["id"], "nodes": count},
                        "prefixes": [{"mod": n["id"], "range": 1.0} for n in best_pre],
                        "suffixes": [{"mod": n["id"], "range": 1.0} for n in suffixes],
                    },
                )
            )
        small_ranked.sort(key=lambda item: (-item[0], item[1]))
        choices.extend((craft, {}) for _, _, craft in small_ranked[: options.top_k])
    return choices


def search_clusters(
    engine: Engine,
    goal: Goal,
    options: ClusterSearchOptions | None = None,
    *,
    tree: TreeSearchOptions | None = None,
    honest: bool = True,
    pinned_flasks: Collection[str] = (),
) -> ClusterSearchResult:
    """Measure permanent cluster choices in combat within the original level and refund budget."""
    with (
        combat_configuration(engine, honest),
        without_temporary_flasks(engine, pinned_flasks, honest),
    ):
        return _search(
            engine, goal, options or ClusterSearchOptions(), tree or TreeSearchOptions()
        )


def _search(
    engine: Engine, goal: Goal, options: ClusterSearchOptions, tree: TreeSearchOptions
) -> ClusterSearchResult:
    summary = engine.summary()
    start = engine.evaluate(goal.stats)
    baseline = goal.fitness(start["stats"])
    result = ClusterSearchResult(baseline, baseline)
    points = summary["points"]
    affordable = points["available"] - points["used"] + options.max_refunds
    sockets = [
        n
        for n in eligible_cluster_sockets(engine, tree, options)
        if n["pathDist"] + 1 <= affordable
    ][: options.max_sockets]
    if not sockets:
        return result
    if tree.market:
        sockets = [
            s
            for s in sockets
            if tree.market.item(s["slot"], {"craft": {"base": "Large Cluster Jewel"}})
        ]
        if not sockets:
            return result
    choices = _shortlist(engine, goal, options, summary["level"])
    result.candidates = len(choices)
    if not choices:
        return result
    original = engine.save_xml()
    best_xml = original
    best = None
    best_cost: tuple[int, int] | None = None
    locked = set(tree.locked) | {
        s["nodeId"]
        for s in engine.item_slots()
        if s["kind"] == "jewel" and s["active"] and s.get("item")
    }

    def record(
        socket: dict[str, Any],
        craft: dict[str, Any],
        names: list[str],
        refunded: set[int],
        inner: str | None,
    ) -> None:
        nonlocal best_xml, best, best_cost
        evaluation = engine.evaluate(goal.stats)
        score = goal.fitness(evaluation["stats"])
        current = engine.summary()
        cost = (current["points"]["used"], len(refunded))
        saves_points = (
            options.node_counts != (8,) and best_cost is not None and cost < best_cost
        )
        if (
            (
                score > result.fitness + abs(result.fitness) * 1e-9
                or score == result.fitness
                and saves_points
            )
            and not (
                introduced(start["warnings"], evaluation["warnings"])
                if options.node_counts == (8,)
                else set(evaluation["warnings"]).difference(start["warnings"])
            )
            and evaluation["mainSkill"] == start["mainSkill"]
            and current["level"] == summary["level"]
            and current["points"]["used"]
            <= min(points["available"], current["points"]["available"])
        ):
            best_xml = engine.save_xml()
            best_cost = cost
            result.fitness = score
            best = ClusterMove(
                socket["slot"],
                craft,
                tuple(names),
                tuple(sorted(refunded)),
                inner,
                score,
                sum(
                    n["allocated"] and n["type"] == "Normal"
                    for n in engine.cluster_nodes(socket["id"])
                ),
            )

    try:
        for sock, (craft, weight) in product(sockets, choices):
            if result.trials:
                engine.load_xml(original, summary["name"])
            result.trials += 1
            slot = sock["slot"]
            old = engine.get_item(slot).get("item")
            if not sock["allocated"]:
                engine.allocate(sock["id"])
            equipped = engine.equip(slot, craft=craft)["item"]
            if equipped["requirements"].get("level", 0) > summary["level"]:
                continue
            refunded: set[int] = set()
            names: list[str] = []
            while True:
                graph = engine.cluster_nodes(sock["id"])
                targets = [
                    n
                    for n in graph
                    if (
                        n["type"] == "Notable"
                        or options.node_counts != (8,)
                        and n["type"] == "Normal"
                    )
                    and not n["allocated"]
                    and n.get("path")
                    and not tree.excluded.intersection(n["path"])
                    and not n.get("unsupported")
                ]
                if not targets:
                    break
                node = max(
                    targets,
                    key=lambda n: (
                        weight.get(n["name"], 0) / max(1, n["pathDist"]),
                        -n["pathDist"],
                        -n["id"],
                    ),
                )
                engine.allocate(node["id"])
                protect = locked | {sock["id"]} | {n["id"] for n in graph}
                if not refund_to_budget(
                    engine,
                    goal,
                    protect,
                    refunded,
                    options.max_refunds,
                    points["available"],
                    preserve_passive_utility=tree.preserve_passive_utility,
                    allow_unsupported=tree.allow_unsupported,
                    preserved=tree.preserved_passives,
                ):
                    break
                names = [
                    n["name"]
                    for n in engine.cluster_nodes(sock["id"])
                    if n["type"] == "Notable" and n["allocated"]
                ]
                record(sock, craft, names, refunded, None)
            # 보통 주얼은 남은 포인트로 닿는 내부 소켓에만 넣는다. 한정된 장비 예산도 지킨다.
            jewel = {"raw": old["raw"]} if old else tree.socket_jewel
            current_points = engine.summary()["points"]
            left = (
                min(points["available"], current_points["available"])
                - current_points["used"]
            )
            targets = [
                n
                for n in engine.cluster_nodes(sock["id"])
                if n["type"] == "Socket"
                and "pathDist" in n
                and n["pathDist"] <= left
                and not tree.excluded.intersection((n["id"], *n.get("path", ())))
                and f"Jewel {n['id']}" not in tree.locked_sockets
                and (options.slots is None or f"Jewel {n['id']}" in options.slots)
            ]
            if (names or options.node_counts != (8,)) and jewel and targets:
                target = min(targets, key=lambda n: (n["pathDist"], n["id"]))
                inner = f"Jewel {target['id']}"
                if not engine.get_item(inner).get("item") and (
                    not tree.market or tree.market.item(inner, jewel)
                ):
                    if not target["allocated"]:
                        engine.allocate(target["id"])
                    engine.equip(inner, **dict(jewel))
                    record(sock, craft, names, refunded, inner)
        engine.load_xml(best_xml, summary["name"])
    except BaseException:
        if not engine.closed:
            engine.load_xml(original, summary["name"])
        raise
    if best:
        result.moves.append(best)
    return result
