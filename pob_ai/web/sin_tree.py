"""Bounded passive recommendations that use the native tree editor's paths."""

from __future__ import annotations

from typing import Any

from pob_ai.engine import Engine
from pob_ai.validate import (
    REFUND_UTILITY_STATS,
    passive_refund_reasons,
    passive_utility_losses,
)

from .sin_metrics import ADVISOR_STATS, advisor_damage_stat, delta_pct, rank_gain

_MAX_PATH = 3
_MAX_ADDITIONS = 60
_MAX_REFUNDS = 12
_STARTS = {"ClassStart", "AscendClassStart"}


def _plain_node(node: dict[str, Any]) -> bool:
    return (
        node["type"] not in _STARTS
        and node["type"] != "Mastery"
        and not node.get("jewelSocket")
        and not node.get("multipleChoiceOption")
        and not node.get("unsupported")
    )


def _measurable(node: dict[str, Any]) -> bool:
    # 엔진이 what-if 측정을 거절하는 노드(무료 무기 숙련, 잠겨 보존된 세트 III 노드,
    # 보존 경로를 되살려야 하는 Manifold Master)는 추천 대상도 경로의 경유지도 아니다.
    return not node.get("whatIfUnsupported")


def _weapon_set_neighbors(engine: Engine, nodes: list[dict[str, Any]]) -> set[int]:
    weapon_set_nodes = {node["id"] for node in nodes if node.get("allocMode")}
    if not weapon_set_nodes:
        return set()
    return {
        linked
        for node in engine.tree_layout(include_dynamic=True)["nodes"]
        if node["id"] in weapon_set_nodes
        for linked in node["linked"]
    }


def node_recommendations(
    engine: Engine, goal: str, lang: str, *, limit: int
) -> list[dict[str, Any]]:
    """Measure independent, affordable node edits on the current passive spec."""
    if limit <= 0:
        return []

    points = engine.summary()["points"]
    remaining = {
        "passive": points["available"] - points["used"],
        "ascendancy": points["ascendancyAvailable"] - points["ascendancyUsed"],
        "secondaryAscendancy": (
            points["secondaryAscendancyAvailable"] - points["secondaryAscendancyUsed"]
        ),
    }
    nodes = engine.nodes(paths=True, max_path_dist=_MAX_PATH, refund_metadata=True)
    # PoE2 applies the editor's latest attribute choice to new travel nodes.
    # Its calculated value can differ from the unallocated node's stats.
    path_ids = {
        node["id"]
        for node in nodes
        if not node["allocated"]
        and not node.get("isAttribute")
        and _measurable(node)
        and _plain_node(node)
    }
    # Normal allocation through a PoE2 weapon-set root also promotes its existing
    # branch. A node-addition what-if only models the unallocated nodes.
    weapon_set_neighbors = _weapon_set_neighbors(engine, nodes)
    # PoE2 can automatically allocate a granted passive without using a point.
    # The node list cannot identify which passives would be reallocated by PoB.
    all_passives_paid = "normalUsed" not in points or sum(
        node["allocated"] and node["type"] not in _STARTS and not node.get("ascendancy")
        for node in nodes
    ) == sum(
        points[key]
        for key in ("normalUsed", "weaponSet1Used", "weaponSet2Used", "weaponSet3Used")
    )
    additions = []
    refunds = []
    for node in nodes:
        if not _plain_node(node):
            continue
        if node["allocated"]:
            if all_passives_paid and not (
                node.get("dependents")
                or node.get("ascendancy")
                or node.get("allocMode")
                or passive_refund_reasons(node)
            ):
                refunds.append(node)
            continue
        path = node.get("path")
        cost = node.get("cost")
        if (
            not path
            or not cost
            or path[0] in weapon_set_neighbors
            or not path_ids.issuperset(path)
        ):
            continue
        if any(remaining[pool] < price for pool, price in cost.items()):
            continue
        additions.append((cost.get("passive", 0) + cost.get("ascendancy", 0), node))

    additions.sort(
        key=lambda item: (
            item[0],
            item[1]["type"] not in {"Notable", "Keystone"},
            item[1]["id"],
        )
    )
    refunds.sort(key=lambda node: (node["type"] != "Notable", node["id"]))
    candidates = [(cost, node, False) for cost, node in additions[:_MAX_ADDITIONS]] + [
        (1, node, True) for node in refunds[:_MAX_REFUNDS]
    ]
    if not candidates:
        return []

    comparison = engine.what_if(
        [
            {"removeNodes": [node["id"]]} if refund else {"addNodes": node["path"]}
            for _, node, refund in candidates
        ],
        stats=tuple(dict.fromkeys((*ADVISOR_STATS, *REFUND_UTILITY_STATS))),
        full_dps=True,
    )
    base = comparison["base"]["stats"]
    metric = advisor_damage_stat(base)
    ranked = []
    for (cost, node, refund), measured in zip(
        candidates, comparison["results"], strict=True
    ):
        stats = measured["stats"]
        if refund and passive_utility_losses(base, stats):
            continue
        gain = rank_gain(base, stats, goal, metric)
        if gain > 0:
            ranked.append((gain / cost, node["id"], cost, node, refund, stats, gain))
    ranked.sort(key=lambda result: (-result[0], result[1]))
    return [
        {
            "kind": "node",
            "title": node["name"],
            "subtitle": _subtitle(lang, cost, refund, bool(node.get("ascendancy"))),
            "nodeId": node_id,
            "pathIds": [node_id] if refund else node["path"],
            "points": cost,
            "_gain": gain,
            "dpsDeltaPct": delta_pct(base.get(metric), stats.get(metric)),
            "ehpDeltaPct": delta_pct(base.get("TotalEHP"), stats.get("TotalEHP")),
            "canApply": True,
            "applyPayload": {
                "type": "deallocate_node" if refund else "allocate_node",
                "nodeId": node_id,
            },
        }
        for _, node_id, cost, node, refund, stats, gain in ranked[:limit]
    ]


def _subtitle(lang: str, cost: int, refund: bool, ascendancy: bool) -> str:
    if refund:
        action = "패시브 회수" if lang == "ko" else "Refund passive"
    elif ascendancy:
        action = "전직 패시브 할당" if lang == "ko" else "Allocate ascendancy passive"
    else:
        action = "패시브 할당" if lang == "ko" else "Allocate passive"
    return f"{cost}pt · {action}"
