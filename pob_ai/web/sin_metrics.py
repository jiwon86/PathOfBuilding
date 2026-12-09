"""Comparable native metrics for one-change advice on the same build."""

from __future__ import annotations

from collections.abc import Mapping
import math
from typing import Any

from pob_ai.validate import DAMAGE_STATS

_RESOURCE_POOLS = (("Mana", "Mana"), ("Life", "Life"), ("EnergyShield", "ES"))
ADVISOR_STATS = (
    *DAMAGE_STATS,
    "TotalEHP",
    "SpiritUnreserved",
    *(
        stat
        for pool, cost in _RESOURCE_POOLS
        for stat in (
            f"Net{pool}Regen",
            f"{pool}RegenRecovery",
            f"{pool}LeechGainRate",
            f"{cost}PerSecondCost",
        )
    ),
)


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value)


def advisor_damage_stat(stats: Mapping[str, Any]) -> str:
    """Compare the native damage fields that are actually present on the baseline."""
    return max(
        (stat for stat in DAMAGE_STATS if _finite(stats.get(stat))),
        key=stats.__getitem__,
        default="CombinedDPS",
    )


def delta_pct(base_value: Any, candidate_value: Any) -> float | None:
    if not (_finite(base_value) and _finite(candidate_value) and base_value > 0):
        return None
    return (candidate_value / base_value - 1.0) * 100.0


def _relative(
    base: Mapping[str, Any], candidate: Mapping[str, Any], stat: str
) -> float:
    before, after = base.get(stat, 0), candidate.get(stat, 0)
    if not (_finite(before) and _finite(after)):
        return 0.0
    return (after - before) / max(1.0, abs(before))


def _margin(stats: Mapping[str, Any], pool: str, cost: str) -> float:
    recovery = stats.get(f"Net{pool}Regen", stats.get(f"{pool}RegenRecovery", 0))
    leech = stats.get(f"{pool}LeechGainRate", 0)
    spent = stats.get(f"{cost}PerSecondCost", 0)
    recovered = sum(value for value in (recovery, leech) if _finite(value))
    return recovered - (spent if _finite(spent) else 0)


def rank_gain(
    base: Mapping[str, Any],
    candidate: Mapping[str, Any],
    goal: str,
    metric: str,
) -> float:
    """Rank measured changes on the requested axis using the original damage basis."""
    damage = _relative(base, candidate, metric)
    ehp = _relative(base, candidate, "TotalEHP")
    if goal == "dps":
        return damage
    if goal == "ehp":
        return ehp
    if goal == "sustain":
        margins = (
            (_margin(base, pool, cost), _margin(candidate, pool, cost))
            for pool, cost in _RESOURCE_POOLS
        )
        return sum(
            (after - before) / max(1.0, abs(before)) for before, after in margins
        ) + _relative(base, candidate, "SpiritUnreserved")
    return damage + 0.5 * ehp
