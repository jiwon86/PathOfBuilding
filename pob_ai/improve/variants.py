"""Recommend and compare measured upgrades to the same imported character."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import asdict, replace
from typing import Any

from pob_ai.engine import Engine
from pob_ai.search import BuildSearchOptions, Goal, PriceSource, check_prices
from pob_ai.validate import DAMAGE_STATS, RESISTANCE_MECHANICS, damage_stat

from .directions import recommendation_directions
from .errors import ImproveError
from .optimizer import (
    UpgradeResult,
    _StartingBuild,
    _improve_loaded_build,
    default_improve_goal,
)
from .plan import UpgradeBudget

RECOMMEND_DIRECTIONS = ("balanced", "damage", "defence", "sustain", "efficiency")

_STATS = (
    "TotalEHP",
    "PhysicalMaximumHitTaken",
    "FireMaximumHitTaken",
    "ColdMaximumHitTaken",
    "LightningMaximumHitTaken",
    "ChaosMaximumHitTaken",
    "Life",
    "EnergyShield",
    "Mana",
    "ManaUnreserved",
    "ManaCost",
    "ManaPerSecondCost",
    "ManaRegenRecovery",
    "FireResist",
    "ColdResist",
    "LightningResist",
    "ChaosResist",
)
_RECOVERY = (
    ("ManaPerSecondCost", "ManaRegenRecovery", "NetManaRegen"),
    ("LifePerSecondCost", "LifeRegenRecovery", "NetLifeRegen"),
    ("ESPerSecondCost", "EnergyShieldRegenRecovery", "NetEnergyShieldRegen"),
)


def _measure(engine: Engine, metric: str) -> dict[str, Any]:
    names: tuple[str, ...] = (metric, *_STATS)
    if engine.profile.has_spirit:
        names += ("Spirit", "SpiritUnreserved")
    result = engine.evaluate(names)
    values = dict(result["stats"])
    values["damage"] = values.pop(metric)
    nonfinite = {
        name: str(value) for name, value in values.items() if not math.isfinite(value)
    }
    return {
        "stats": {
            name: value if name not in nonfinite else None
            for name, value in values.items()
        },
        "warnings": result["warnings"],
        **({"nonfinite": nonfinite} if nonfinite else {}),
    }


def _gem_groups(engine: Engine) -> list[dict[str, Any]]:
    skills = engine.get_skills()
    groups = []
    for group in skills["groups"]:
        gems = group["gems"]
        source = next(
            (
                g.get("sourceSlot") or g["sourcePassive"]
                for g in gems
                if g.get("sourceSlot") or g.get("sourcePassive")
            ),
            bool(group.get("source")),
        )
        groups.append(
            {
                "label": group.get("label"),
                "slot": group.get("slot"),
                "source": source,
                "main": group["index"] == skills["mainSocketGroup"],
                "enabled": group["enabled"],
                "gems": [
                    {
                        k: g[k]
                        for k in (
                            "name",
                            "level",
                            "quality",
                            "enabled",
                            "support",
                            "skillPart",
                            "count",
                        )
                        if k in g
                    }
                    for g in gems
                ],
            }
        )
    return groups


def _gem_changes(
    before: list[dict[str, Any]], after: list[dict[str, Any]]
) -> dict[str, Any]:
    removed = before.copy()
    added = []
    for group in after:
        if group in removed:
            removed.remove(group)
        else:
            added.append(group)
    return {"added": added, "removed": removed}


def _variant_report(
    engine: Engine,
    result: UpgradeResult,
    original: dict[str, Any],
    original_gems: list[dict[str, Any]],
    variant_id: str,
    scope: str,
) -> dict[str, Any]:
    original.setdefault("findings", result.before["findings"])
    measured = _measure(engine, original["damageStat"]) if result.improved else original
    stats = measured["stats"]
    delta = {
        key: value - original["stats"][key]
        if value is not None and original["stats"].get(key) is not None
        else None
        for key, value in stats.items()
    }
    changes = dict(result.changes)
    changes["equipment"] = changes.pop("items")
    changes["gems"] = _gem_changes(original_gems, _gem_groups(engine))
    changes["runes"] = []
    for item in changes["equipment"]:
        old = (item["before"] or {}).get("runes", [])
        new = (item["after"] or {}).get("runes", [])
        if old != new:
            changes["runes"].append({"slot": item["slot"], "before": old, "after": new})
    return {
        "id": variant_id,
        "scope": scope,
        "improved": result.improved,
        "reason": result.reason,
        "stats": stats,
        "delta": delta,
        "changes": changes,
        "warnings": measured["warnings"],
        "findings": result.after["findings"],
        **({"nonfinite": measured["nonfinite"]} if "nonfinite" in measured else {}),
        "spent_divines": result.spent_divines,
        "purchases": [asdict(p) for p in result.purchases],
        "code": result.after_code if result.improved else original["code"],
    }


def _direction_goal(
    goal: Goal, direction: str, metric: str, stats: Mapping[str, Any]
) -> Goal:
    if direction == "damage":
        return replace(goal, maximize={metric: 1.0, "TotalEHP": 0.1})
    if direction == "defence":
        return replace(
            goal, maximize={metric: 0.25, "TotalEHP": 1.0}, max_hit_weight=0.5
        )
    if direction == "sustain":
        recovery_weights = {}
        for cost, recovery, net in _RECOVERY:
            baseline = stats.get(recovery) or 0
            if (
                math.isfinite(baseline)
                and baseline > 0
                and ((stats.get(cost) or 0) > 0 or (stats.get(net) or 0) < 0)
            ):
                recovery_weights[recovery] = 0.35
        spirit = stats.get("Spirit") or 0
        if spirit > 0 and spirit > (stats.get("SpiritUnreserved") or 0):
            recovery_weights["Spirit"] = 0.35
        if recovery_weights:
            return replace(goal, maximize={**goal.maximize, **recovery_weights})
    return goal


def recommend_one(
    engine: Engine,
    *,
    direction: str = "balanced",
    progress: Callable[[str, str], None] | None = None,
    prices: PriceSource | None = None,
    max_divines: float | None = None,
    max_item_divines: float | None = None,
) -> dict[str, Any]:
    """Search one bounded objective and report other directions measured on the original."""
    if direction not in RECOMMEND_DIRECTIONS:
        raise ImproveError(f"unknown recommendation direction {direction!r}")
    budget = UpgradeBudget.for_scope(
        "surgical",
        max_gear_slots=1 if direction == "efficiency" else 2,
        max_flask_slots=0 if direction == "efficiency" else 1,
        max_respec_points=4 if direction == "efficiency" else 8,
        prices=prices,
        max_divines=max_divines,
        max_item_divines=max_item_divines,
    )
    summary = engine.summary()
    xml = engine.save_xml()
    variant_id = "balanced"

    def notify(message: str) -> None:
        if progress:
            progress(variant_id, message)

    try:
        notify("Starting from the original build")
        starting = _StartingBuild.read(engine, preserve_core=budget.preserve_core)
        metric = starting.profile["damageStat"]
        original = {
            **_measure(engine, metric),
            "code": engine.export_code(),
            "damageStat": metric,
        }
        original_gems = _gem_groups(engine)
        direction_stats = {
            **original["stats"],
            **engine.evaluate(
                (
                    *RESISTANCE_MECHANICS,
                    "TotalBuildDegen",
                    *(
                        stat
                        for resource in _RECOVERY
                        for stat in resource
                        if stat not in _STATS
                    ),
                )
            )["stats"],
        }
        directions = recommendation_directions(
            engine, direction_stats, starting.audit, starting.profile["findings"]
        )
        goal = _direction_goal(starting.goal, direction, metric, direction_stats)
        options = BuildSearchOptions(honest=True).with_power_search(
            summary["level"],
            weapon_pairs=False,
            bench=False,
            eldritch=False,
            skill_package=False,
            clusters=False,
            profile=engine.profile,
        )
        options = replace(
            options,
            gear=replace(options.gear, bases=1, rounds=1),
            flasks=replace(options.flasks, bases=1, rounds=1),
            jewels=replace(options.jewels, bases=1, rounds=1),
            supports=replace(options.supports, passes=1),
            tree=replace(options.tree, horizon=4, refinements=2),
        )
        result = _improve_loaded_build(
            engine, budget, starting, goal, options=options, progress=notify
        )
        variant = _variant_report(
            engine, result, original, original_gems, variant_id, budget.scope
        )
        notify(
            "Validated upgrade"
            if result.improved
            else result.reason or "Original retained"
        )
    finally:
        if not engine.closed:
            engine.load_xml(xml, summary["name"])
    return {
        "game": engine.game,
        "mode": "single",
        "direction": direction,
        "original": original,
        "variants": [variant],
        "directions": directions,
    }


def recommend_variants(
    engine: Engine,
    *,
    progress: Callable[[str, str], None] | None = None,
    prices: PriceSource | None = None,
    max_divines: float | None = None,
    max_item_divines: float | None = None,
) -> dict[str, Any]:
    """Run three independent, price-constrained searches. The caller owns the engine exclusively.

    Flat metrics use the original configured combat basis and damage metric. A PoB infinity
    is encoded as null with its native value in `nonfinite`. A rejected upgrade retains the
    original share code, and progress callback exceptions cancel the job and restore the build.
    """
    check_prices(prices, max_divines, max_item_divines)
    base_goal = default_improve_goal(engine)
    metric = damage_stat(engine.evaluate(DAMAGE_STATS)["stats"])
    summary = engine.summary()
    xml = engine.save_xml()
    original = {
        **_measure(engine, metric),
        "code": engine.export_code(),
        "damageStat": metric,
    }
    original_gems = _gem_groups(engine)
    variants = []
    goals = (
        (
            "safe",
            "surgical",
            replace(
                base_goal, maximize={metric: 0.25, "TotalEHP": 1.0}, max_hit_weight=0.5
            ),
        ),
        ("balanced", "moderate", base_goal),
        (
            "endgame",
            "full",
            replace(base_goal, maximize={metric: 1.0, "TotalEHP": 0.1}),
        ),
    )
    shared_start: _StartingBuild | None = None
    try:
        for variant_id, scope, goal in goals:
            engine.load_xml(xml, summary["name"])
            restored_revision = engine.revision
            if progress:
                progress(variant_id, "Starting from the original build")
            budget = UpgradeBudget.for_scope(
                scope,
                prices=prices,
                max_divines=max_divines,
                max_item_divines=max_item_divines,
            )
            options = BuildSearchOptions(honest=True).with_power_search(
                summary["level"],
                profile=engine.profile,
                endgame=variant_id == "endgame",
            )
            changed_by_progress = engine.revision != restored_revision
            starting_build = shared_start if not changed_by_progress else None
            if starting_build is None:
                starting_build = _StartingBuild.read(
                    engine, preserve_core=budget.preserve_core
                )
                if not changed_by_progress:
                    shared_start = starting_build
            result = _improve_loaded_build(
                engine,
                budget,
                starting_build,
                goal,
                options=options,
                progress=(lambda message: progress(variant_id, message))
                if progress
                else None,
            )
            variants.append(
                _variant_report(
                    engine, result, original, original_gems, variant_id, scope
                )
            )
            if progress:
                progress(
                    variant_id,
                    "Validated upgrade"
                    if result.improved
                    else result.reason or "Original retained",
                )
    finally:
        if not engine.closed:
            engine.load_xml(xml, summary["name"])
    return {"game": engine.game, "original": original, "variants": variants}
