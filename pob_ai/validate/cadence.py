"""Main-skill use intervals, separate from PoB's native damage and cost outputs."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

_POOLS = {
    "Life": ("Life", "LifeUnreserved"),
    "Mana": ("Mana", "ManaUnreserved"),
    "ES": ("EnergyShield", "EnergyShield"),
    "Ward": ("Ward", "Ward"),
}
CADENCE_COST_STATS = ("Cooldown", "EffectiveCooldown", "LifeCost", "ManaCost", "ESCost")
CADENCE_STATS = (
    *CADENCE_COST_STATS,
    "WardCost",
    *(pool + "PerSecondCost" for pool in _POOLS),
    "Life",
    "LifeUnreserved",
    "Mana",
    "ManaUnreserved",
    "EnergyShield",
    "Ward",
    "IgniteDuration",
    "IgniteDPS",
    "IgniteStackPotential",
    "IgniteStacksMax",
    "TotalDot",
    "TotalDotInstance",
    "Duration",
    "DurationUptime",
)


def _cooldown(stats: Mapping[str, Any]) -> float:
    return max(stats.get("Cooldown", 0), stats.get("EffectiveCooldown", 0), 0)


def _effective_interval(cooldown: float, requested: float | None) -> float:
    if requested is None:
        return cooldown
    if isinstance(requested, bool) or not math.isfinite(requested) or requested <= 0:
        raise ValueError("use_interval_sec must be finite and positive")
    return max(requested, cooldown)


def average_skill_cost(
    stats: Mapping[str, Any], per_second_stat: str, use_interval_sec: float
) -> float:
    """Space out upfront payments only. A continuous drain has no per-use price."""
    interval = _effective_interval(_cooldown(stats), use_interval_sec)
    cost = stats.get(per_second_stat.removesuffix("PerSecondCost") + "Cost", 0)
    if cost > 0:
        return cost / interval
    return stats.get(per_second_stat, 0)


def _coverage(duration: float, interval: float) -> dict[str, float]:
    return {
        "durationSec": duration,
        "maxUptime": min(1.0, duration / interval),
        "gapSec": max(0.0, interval - duration),
    }


def skill_cadence(
    stats: Mapping[str, Any], use_interval_sec: float | None = None
) -> dict[str, Any]:
    """One successful application per use. Costs of other skills are outside this estimate."""
    cooldown = _cooldown(stats)
    interval = _effective_interval(cooldown, use_interval_sec)
    resources: dict[str, Any] = {}
    for pool, (maximum, available) in _POOLS.items():
        upfront = stats.get(pool + "Cost", 0)
        rate = pool + "PerSecondCost"
        native = stats.get(rate)
        if not upfront and not native:
            continue
        resources[maximum] = {
            "costPerUse": upfront,
            "maximum": stats.get(maximum),
            "available": stats.get(available),
            "canPayOnce": stats[available] >= upfront if available in stats else None,
            "pobPerSecond": native,
            "averagePerSecond": (
                average_skill_cost(stats, rate, use_interval_sec)
                if use_interval_sec is not None
                else native
            ),
        }
    result: dict[str, Any] = {
        "requestedIntervalSec": use_interval_sec,
        "cooldownSec": cooldown,
        "effectiveIntervalSec": interval or None,
        "costBasis": "perUse" if use_interval_sec is not None else "pobContinuousUse",
        "scope": "Main skill only. Other skills and combo setup costs are excluded.",
        "resources": resources,
    }
    if not interval:
        return result

    # PoB2 already weights IgniteDPS by active stacks. A config override can pin
    # that number to one even when a cooldown leaves gaps between ignites.
    duration = stats.get("IgniteDuration", 0)
    if duration > 0 and stats.get("IgniteDPS", 0) > 0:
        if stats.get("IgniteStacksMax") == 1:
            ignite = _coverage(duration, interval)
            ignite["pobDPS"] = stats["IgniteDPS"]
            active = min(1.0, stats.get("IgniteStackPotential", 0))
            if active > 0:
                ignite["pobActiveStacks"] = active
                ignite["intervalDPS"] = ignite["pobDPS"] * min(
                    1.0, ignite["maxUptime"] / active
                )
            result["ignite"] = ignite
        else:
            result["ignite"] = {"unmodelled": "Requires a known single ignite limit."}

    # TotalDotDPS mixes ailments and other sources. Only a separate, single
    # damage-over-time instance can be paired with the skill's own duration.
    dot = stats.get("TotalDot", 0)
    if (
        dot > 0
        and dot == stats.get("TotalDotInstance")
        and stats.get("Duration", 0) > 0
    ):
        # For skills whose cooldown starts after the effect, PoB's percentage
        # implies a longer cycle. Use that cycle for both uptime and downtime.
        dot_interval = interval
        uptime = stats.get("DurationUptime")
        if uptime is not None and 0 < uptime < 100:
            dot_interval = max(dot_interval, stats["Duration"] * 100 / uptime)
        effect = _coverage(stats["Duration"], dot_interval)
        effect["applicationIntervalSec"] = dot_interval
        effect["pobDPS"] = dot
        effect["intervalDPS"] = dot * effect["maxUptime"]
        result["singleDot"] = effect
    if "singleDot" in result or "ignite" in result:
        result["uptimeBasis"] = (
            "One successful application per interval. Uptime is a ceiling (0 to 1). "
            "Interval DPS limits the reported component to that ceiling. PoB totals are unchanged."
        )
    return result
