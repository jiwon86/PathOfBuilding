"""Display native before/after values for a passive-tree click."""

from __future__ import annotations

import math
from typing import Any

from .sessions import WebSession, WebSessionManager

_METRICS = (
    ("FullDPS", "Full DPS", "flat"),
    ("CombinedDPS", "Combined DPS", "flat"),
    ("Minion.CombinedDPS", "Minion DPS", "flat"),
    ("TotalEHP", "Total EHP", "flat"),
    ("Life", "Life", "flat"),
    ("EnergyShield", "Energy Shield", "flat"),
    ("Mana", "Mana", "flat"),
    ("Spirit", "Spirit", "flat"),
    ("FireResist", "Fire resistance", "pct"),
    ("ColdResist", "Cold resistance", "pct"),
    ("LightningResist", "Lightning resistance", "pct"),
    ("ChaosResist", "Chaos resistance", "pct"),
    ("PhysicalMaximumHitTaken", "Physical maximum hit", "flat"),
    ("ElementalMaximumHitTaken", "Lowest elemental maximum hit", "flat"),
    ("ChaosMaximumHitTaken", "Chaos maximum hit", "flat"),
    ("Armour", "Armour", "flat"),
    ("Evasion", "Evasion", "flat"),
    ("DeflectionRating", "Deflection rating", "flat"),
    ("BlockChance", "Block chance", "pct"),
    ("SpellBlockChance", "Spell block chance", "pct"),
    ("HitChance", "Chance to hit", "pct"),
    ("Accuracy", "Accuracy rating", "flat"),
    ("MainHand.Accuracy", "Main hand accuracy rating", "flat"),
    ("OffHand.Accuracy", "Off hand accuracy rating", "flat"),
    ("CritChance", "Critical strike chance", "pct"),
    ("Speed", "Attack / cast rate", "rate"),
    ("EffectiveMovementSpeedMod", "Effective movement speed", "pct"),
    ("ManaRegenRecovery", "Mana regeneration", "rate"),
    ("Str", "Strength", "flat"),
    ("Dex", "Dexterity", "flat"),
    ("Int", "Intelligence", "flat"),
    ("AilmentThreshold", "Ailment threshold", "flat"),
    ("StunThreshold", "Stun threshold", "flat"),
    ("SurroundedRadiusMetres", "Surrounded radius", "metres"),
    ("PresenceRadiusMetres", "Presence radius", "metres"),
    ("EnergyShieldRecharge", "Energy Shield recharge", "rate"),
    ("EnergyShieldRechargeDelay", "Energy Shield recharge delay (s)", "flat"),
    ("LifeRecoup", "Damage recouped as Life", "pct"),
    ("ManaRecoup", "Damage recouped as Mana", "pct"),
    ("EnergyShieldRecoup", "Damage recouped as Energy Shield", "pct"),
    ("LifeRegenRecovery", "Life regeneration", "rate"),
    ("EnergyShieldRegenRecovery", "Energy Shield regeneration", "rate"),
    ("LifeLeechGainRate", "Life leech", "rate"),
    ("ManaLeechGainRate", "Mana leech", "rate"),
    ("EnergyShieldLeechGainRate", "Energy Shield leech", "rate"),
)
_ELEMENTAL_HITS = (
    "FireMaximumHitTaken",
    "ColdMaximumHitTaken",
    "LightningMaximumHitTaken",
)
_NATIVE_STATS = (
    tuple(key for key, _, _ in _METRICS if key != "ElementalMaximumHitTaken")
    + _ELEMENTAL_HITS
)


def _values(stats: dict[str, Any]) -> dict[str, Any]:
    values = stats.copy()
    if "EffectiveMovementSpeedMod" in stats:
        # PoB stores a multiplier. The tooltip displays percent of base movement speed.
        values["EffectiveMovementSpeedMod"] = 100 * stats["EffectiveMovementSpeedMod"]
    if all(isinstance(stats.get(key), (int, float)) for key in _ELEMENTAL_HITS):
        values["ElementalMaximumHitTaken"] = min(stats[key] for key in _ELEMENTAL_HITS)
    return values


def node_delta(
    sessions: WebSessionManager,
    session: WebSession,
    node_id: int,
    *,
    attribute: str | None = None,
    weapon_set: int | None = None,
    mastery_effect: int | None = None,
) -> dict[str, Any]:
    with sessions.use_engine(session) as engine:
        planned = engine.prepare_node_delta(
            node_id,
            _NATIVE_STATS,
            attribute=attribute,
            weapon_set=weapon_set,
            mastery_effect=mastery_effect,
        )
    if callable(planned):
        # The frozen comparison can wait for a worker independently of live edits.
        sessions.release_worker_slot(reserve=2, exclude_sid=session.session_id)
        preview = planned()
    else:
        preview = planned
    reason = preview.get("reason")
    rows = []
    if reason is None:
        comparison = preview["comparison"]
        before = _values(comparison["base"]["stats"])
        after = _values(comparison["results"][0]["stats"])
        for key, label, unit in _METRICS:
            if key not in before and key not in after:
                continue
            first, last = before.get(key, 0), after.get(key, 0)
            if not (math.isfinite(first) and math.isfinite(last)) or math.isclose(
                first, last, rel_tol=1e-9, abs_tol=1e-7
            ):
                continue
            delta = last - first
            rows.append(
                {
                    "key": key,
                    "label": label,
                    "before": first,
                    "after": last,
                    "delta": delta,
                    "pct": 100 * delta / abs(first) if first else None,
                    "unit": unit,
                }
            )
    return {
        "nodeId": node_id,
        "action": preview["action"],
        "reachable": reason is None,
        "points": len(preview["pathIds"]),
        "pathIds": preview["pathIds"],
        "reason": reason,
        "unmodelledLines": preview["unmodelledLines"],
        "deltas": rows,
        "inactiveLines": preview.get("inactiveLines", []),
    }
