"""Rank native oil recipes on the amulet this build actually wears."""

from __future__ import annotations

from typing import Any

from pob_ai.engine import Engine
from pob_ai.validate import DAMAGE_STATS

from .sin_metrics import ADVISOR_STATS, advisor_damage_stat, delta_pct, rank_gain

_ATTRIBUTES = ("Str", "Dex", "Int", "Omni")
_RESERVATION = ("ManaUnreserved", "SpiritUnreserved")
_CASE_STATS = (
    *ADVISOR_STATS,
    *_ATTRIBUTES,
    *(f"Req{attribute}" for attribute in _ATTRIBUTES),
    "ManaUnreserved",
    "LifeUnreserved",
)


def _unmet_requirements(stats: dict[str, Any]) -> set[str]:
    # The what-if returns native outputs rather than the build's warning panel.
    unmet = {
        attribute
        for attribute in _ATTRIBUTES
        if stats.get(f"Req{attribute}", 0) > stats.get(attribute, 0)
    }
    unmet.update(pool for pool in _RESERVATION if stats.get(pool, 0) < 0)
    if stats.get("LifeUnreserved", 1) < 1:
        unmet.add("LifeUnreserved")
    return unmet


def anoint_recommendations(
    engine: Engine, goal: str, lang: str, *, limit: int
) -> list[dict[str, Any]]:
    """Compare each eligible recipe in one batch without editing the session."""
    item = engine.get_item("Amulet").get("item")
    if not item or not item.get("anointable"):
        return []

    candidates = [
        node
        for node in engine.anoints()
        if not node["allocated"]
        and not node["unsupported"]
        and node["name"] not in item["anoints"]
    ]
    if not candidates:
        return []

    metric = advisor_damage_stat(engine.evaluate(DAMAGE_STATS)["stats"])
    comparison = engine.what_if(
        [
            {"item": {"slot": "Amulet", "raw": item["raw"], "anoint": node["name"]}}
            for node in candidates
        ],
        stats=_CASE_STATS,
        full_dps=metric == "FullDPS",
    )
    base = comparison["base"]["stats"]
    unmet_before = _unmet_requirements(base)
    ranked = []
    for node, result in zip(candidates, comparison["results"], strict=True):
        stats = result["stats"]
        gain = rank_gain(base, stats, goal, metric)
        if gain > 0 and not (_unmet_requirements(stats) - unmet_before):
            ranked.append((gain, node["id"], node["name"], stats))
    ranked.sort(key=lambda row: (-row[0], row[1]))

    return [
        {
            "kind": "anoint",
            "title": name,
            "subtitle": "목걸이 성유 인챈트" if lang == "ko" else "Amulet enchantment",
            "nodeId": node_id,
            "dpsDeltaPct": delta_pct(base.get(metric), stats.get(metric)),
            "ehpDeltaPct": delta_pct(base.get("TotalEHP"), stats.get("TotalEHP")),
            "canApply": True,
            "applyPayload": {"type": "equip_anoint", "slot": "Amulet", "anoint": name},
            "_gain": gain,
        }
        for gain, node_id, name, stats in ranked[:limit]
    ]
