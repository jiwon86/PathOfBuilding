"""Marginal returns on a fixed, configured PoB character."""

from __future__ import annotations

from typing import Any

from pob_ai.engine import Engine
from pob_ai.validate import DAMAGE_STATS, damage_stat, share_lost

_PROBES = (
    "100% increased Damage",
    "20% more Damage",
    "20% increased Attack and Cast Speed",
    "100% increased Critical Strike Chance",
    "+30% to Critical Strike Multiplier",
    "Damage Penetrates 15% Elemental Resistances",
    "+2 to Level of all Skill Gems",
    "+500 to Accuracy Rating",
    "+500 to maximum Life",
    "30% increased maximum Life",
    "+500 to maximum Energy Shield",
    "30% increased maximum Energy Shield",
    "+3000 to Armour",
    "+3000 to Evasion Rating",
    "+20% chance to Suppress Spell Damage",
    "+5% to all maximum Elemental Resistances",
    "Regenerate 50 Mana per second",
)
_MINION_PROBES = (
    "Minions deal 100% increased Damage",
    "Minions deal 20% more Damage",
    "Minions have 20% increased Attack and Cast Speed",
    "Minions have 100% increased Critical Strike Chance",
    "Minions have +30% to Critical Strike Multiplier",
    "Minions Penetrate 15% Elemental Resistances",
    "Minions have +500 to Accuracy Rating",
)
_MANA = ("ManaRegenRecovery", "NetManaRegen", "ManaLeechGainRate", "ManaPerSecondCost")


def _gain(base: dict[str, Any], changed: dict[str, Any], stat: str) -> float | None:
    loss = share_lost(base, changed, stat)
    return -loss if loss is not None else None


def _mana_margin(stats: dict[str, Any]) -> float | None:
    regen = stats.get("NetManaRegen", stats.get("ManaRegenRecovery"))
    if regen is None:
        return None
    return regen + stats.get("ManaLeechGainRate", 0) - stats.get("ManaPerSecondCost", 0)


def probe_sensitivity(engine: Engine) -> dict[str, Any]:
    """Measure every probe in one batch, with the original config, flasks and main damage metric."""
    evaluation = engine.evaluate(DAMAGE_STATS)
    metric = damage_stat(evaluation["stats"])
    probes = _PROBES + (_MINION_PROBES if evaluation["mainSkill"].get("minion") else ())
    batch = engine.what_if(
        [{"extraMods": [line]} for line in probes],
        stats=(metric, "TotalEHP", "PhysicalMaximumHitTaken", *_MANA),
        full_dps=metric == "FullDPS" and evaluation["stats"].get(metric, 0) > 0,
    )
    base = batch["base"]["stats"]
    margin = _mana_margin(base)
    rows: list[dict[str, Any]] = []
    for line, result in zip(probes, batch["results"], strict=True):
        stats = result["stats"]
        changed_margin = _mana_margin(stats)
        rows.append(
            {
                "line": line,
                "damage_gain": _gain(base, stats, metric),
                "ehp_gain": _gain(base, stats, "TotalEHP"),
                "phys_max_hit_gain": _gain(base, stats, "PhysicalMaximumHitTaken"),
                "mana_margin_delta": changed_margin - margin
                if changed_margin is not None and margin is not None
                else None,
            }
        )

    def ranked(field: str) -> list[str]:
        valid = [row for row in rows if row[field] is not None]
        return [
            row["line"] for row in sorted(valid, key=lambda r: r[field], reverse=True)
        ]

    return {
        "damage_stat": metric,
        "baseline": base,
        "mana_margin": margin,
        "probes": rows,
        "offence": ranked("damage_gain"),
        "defence": ranked("ehp_gain"),
        "physical_hit": ranked("phys_max_hit_gain"),
        "sustain": ranked("mana_margin_delta"),
    }
