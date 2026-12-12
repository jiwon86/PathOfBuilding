"""Measure equipment and connected passive branches on the character as configured."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from pob_ai.engine import Engine, case_refusal
from pob_ai.validate import (
    CAUTION,
    DAMAGE_STATS,
    ERROR,
    REFUND_UTILITY_STATS,
    damage_stat,
    describe,
    judge,
    passive_refund_reasons,
    passive_utility_losses,
    share_lost,
)

from ._slots import slot_audit
from .errors import DiagnoseError
from .locks import core_locks
from .sensitivity import combat_configuration_hints, probe_sensitivity


def _branches(
    engine: Engine,
    nodes: list[dict[str, Any]],
    slots: list[dict[str, Any]],
    metric: str,
    full_dps: bool,
    branch_limit: int,
    top_n: int,
    *,
    preserve_passive_utility: bool,
) -> dict[str, Any]:
    if branch_limit < 1 or top_n < 1:
        raise DiagnoseError("branch_limit and top_n must be positive")
    allocated = {node["id"]: node for node in nodes}
    protected: set[int] = set()
    unmodelled = {
        n["id"]: list(n["unsupportedLines"]) for n in nodes if n.get("unsupportedLines")
    }
    for slot in slots:
        if not slot["active"] or "nodeId" not in slot or "item" not in slot:
            continue
        socket = allocated[slot["nodeId"]]
        item = slot["item"]
        if item.get("changesPassiveTree"):
            protected.update([socket["id"], *socket["dependents"]])
        elif item["unsupportedLines"]:
            unmodelled.setdefault(socket["id"], []).extend(item["unsupportedLines"])
    candidates = []
    for node in nodes:
        if node["type"] in {"ClassStart", "AscendClassStart"}:
            continue
        ids = sorted({node["id"], *node["dependents"]})
        if len(ids) > branch_limit or not protected.isdisjoint(ids):
            continue
        # 전직의 하위 선택지는 해제해도 포인트를 돌려주지 않는다.
        points = sum(not allocated[i].get("multipleChoiceOption", False) for i in ids)
        if not points:
            continue
        candidates.append(
            {
                "root": node["id"],
                "name": node["name"],
                "nodes": ids,
                "points": points,
                "keystones": [i for i in ids if allocated[i]["type"] == "Keystone"],
            }
        )
    report = {
        "tested": 0,
        "branch_limit": branch_limit,
        "weakest": [],
        "unranked": 0,
        "partial_count": 0,
        "partial": [],
        "protected_count": 0,
        "protected": [],
        "unsupported_count": 0,
        "unsupported": [],
    }
    if not candidates:
        return report
    stats: tuple[str, ...] = (metric, "TotalEHP")
    if preserve_passive_utility:
        stats += REFUND_UTILITY_STATS
    batch = engine.what_if(
        [{"removeNodes": [b["root"]], "includeDependents": True} for b in candidates],
        stats=stats,
        full_dps=full_dps,
        per_case_status=True,
    )
    scored = []
    partial = []
    guarded = []
    unsupported = []
    baseline = batch["base"]["stats"]
    for branch, result in zip(candidates, batch["results"], strict=True):
        # 엔진이 잴 수 없다고 거절한 가지(PoE 2 무기 세트 III를 다시 짜야 하는 변경 등)는
        # 재지 않고 엔진이 준 사유와 함께 따로 보고한다.
        reason = case_refusal(result, expected={"unsupported_what_if"})
        if reason is not None:
            unsupported.append({**branch, "reason": reason})
            continue
        for field, stat in (
            ("damage_loss_per_point", metric),
            ("ehp_loss_per_point", "TotalEHP"),
        ):
            loss = share_lost(baseline, result["stats"], stat)
            branch[field] = loss / branch["points"] if loss is not None else None
        values = [
            branch[k]
            for k in ("damage_loss_per_point", "ehp_loss_per_point")
            if branch[k] is not None
        ]
        missing = {str(i): unmodelled[i] for i in branch["nodes"] if i in unmodelled}
        if missing:
            branch["unmodelled"] = missing
            partial.append(branch)
            continue
        if preserve_passive_utility:
            reasons = {
                str(i): node_reasons
                for i in branch["nodes"]
                if (node_reasons := passive_refund_reasons(allocated[i]))
            }
            utility_losses = passive_utility_losses(baseline, result["stats"])
            if reasons or utility_losses:
                branch["refund_protection"] = reasons
                branch["utility_losses"] = utility_losses
                guarded.append(branch)
                continue
        if values:
            branch["loss_per_point"] = max(values)
            scored.append(branch)
    scored.sort(key=lambda b: (b["loss_per_point"], b["root"]))
    tested = len(candidates) - len(unsupported)
    report.update(
        tested=tested,
        weakest=scored[:top_n],
        unranked=tested - len(scored),
        partial_count=len(partial),
        partial=partial[:top_n],
        protected_count=len(guarded),
        protected=guarded[:top_n],
        unsupported_count=len(unsupported),
        unsupported=unsupported[:top_n],
    )
    return report


def _audit(
    engine: Engine,
    stats: dict[str, Any],
    slots: list[dict[str, Any]],
    nodes: list[dict[str, Any]],
    branch_limit: int,
    top_n: int,
    *,
    preserve_passive_utility: bool,
) -> dict[str, Any]:
    metric = damage_stat(stats)
    full = metric == "FullDPS" and stats.get(metric, 0) > 0
    return {
        "damage_stat": metric,
        "slot_audit": slot_audit(engine, slots, metric, full),
        "branch_audit": _branches(
            engine,
            nodes,
            slots,
            metric,
            full,
            branch_limit,
            top_n,
            preserve_passive_utility=preserve_passive_utility,
        ),
    }


def audit_build(
    engine: Engine,
    *,
    branch_limit: int = 8,
    top_n: int = 8,
    include_core: bool = False,
    preserve_passive_utility: bool = True,
) -> dict[str, Any]:
    """Rank active slots and small branches by the larger measured share of damage and EHP lost."""
    slots = engine.item_slots()
    nodes = engine.nodes(
        allocated=True, refund_metadata=include_core or preserve_passive_utility
    )
    result = _audit(
        engine,
        engine.evaluate(DAMAGE_STATS)["stats"],
        slots,
        nodes,
        branch_limit,
        top_n,
        preserve_passive_utility=preserve_passive_utility,
    )
    if include_core:
        result["core_locks"] = core_locks(engine, slots, nodes, result["slot_audit"])
    return result


def diagnose(
    engine: Engine, *, branch_limit: int = 8, top_n: int = 8
) -> dict[str, Any]:
    """Summarise validation, marginal returns, core locks and audits without changing the build."""
    profile = describe(engine)
    slots, nodes = (
        engine.item_slots(),
        engine.nodes(allocated=True, refund_metadata=True),
    )
    result = _audit(
        engine,
        profile["stats"],
        slots,
        nodes,
        branch_limit,
        top_n,
        preserve_passive_utility=True,
    )
    locks = core_locks(engine, slots, nodes, result["slot_audit"])
    locked = {s["slot"] for s in locks["slots"]}
    for row in result["slot_audit"]:
        row["core"] = row["slot"] in locked
    metric = result["damage_stat"]
    summary = {
        k: profile[k]
        for k in (
            "game",
            "pobVersion",
            "treeVersion",
            "class",
            "ascendancy",
            "level",
            "mainSkill",
        )
    }
    summary["stats"] = {
        k: profile["stats"][k]
        for k in (metric, "TotalEHP", "PhysicalMaximumHitTaken", "ManaUnreserved")
        if k in profile["stats"]
    }
    summary["findings"] = [
        asdict(f) for f in judge(profile) if f.weight in (ERROR, CAUTION)
    ]
    return {
        **result,
        "summary": summary,
        "sensitivity": probe_sensitivity(engine),
        "configuration_hints": combat_configuration_hints(engine),
        "core_locks": locks,
        "basis": "As configured. Equipment shares compare the worn item to its same base without affixes. "
        "Branch scores use the greater measured damage or EHP loss per point. Overlapping losses cannot be added.",
    }
