"""Evidence that an automatic passive refund can take value outside the search score."""

from __future__ import annotations

from collections.abc import Mapping
from math import isclose
from typing import Any


_HIGHER_IS_BETTER = (
    "EffectiveMovementSpeedMod",
    "SurroundedRadius",
    "PresenceRadius",
    "DeflectionRating",
    "AilmentThreshold",
    "StunThreshold",
    "StunAvoidChance",
    "InterruptStunAvoidChance",
    "EnergyShieldRecharge",
    "LifeRecoup",
    "ManaRecoup",
    "EnergyShieldRecoup",
    "PhysicalLifeRecoup",
    "FireLifeRecoup",
    "ColdLifeRecoup",
    "LightningLifeRecoup",
    "ChaosLifeRecoup",
    "LifeRegenRecovery",
    "ManaRegenRecovery",
    "EnergyShieldRegenRecovery",
    "LifeLeechGainRate",
    "ManaLeechGainRate",
    "EnergyShieldLeechGainRate",
    "ProjectileCount",
    "TwoAdditionalProjectiles",
    "ChainMax",
    "PierceCount",
)
_LOWER_IS_BETTER = (
    "EnergyShieldRechargeDelay",
    "WardRechargeDelay",
    "StunDuration",
    "BlockDuration",
    "SelfStunChance",
)
REFUND_UTILITY_STATS = (*_HIGHER_IS_BETTER, *_LOWER_IS_BETTER)


def passive_refund_reasons(
    node: Mapping[str, Any], *, allow_unsupported: bool = False
) -> tuple[str, ...]:
    """Intrinsic reasons to preserve an allocated passive during automatic refunds.

    Read nodes with ``Engine.nodes(refund_metadata=True)`` to include conditional and
    generated-skill evidence. A dormant modifier is evidence of an untested state,
    independent of what the selected score does in the current state.
    """
    if not node.get("allocated"):
        return ()
    reasons = []
    if node["type"] == "Keystone":
        reasons.append("Allocated keystone.")
    elif node["type"] == "Notable" and node.get("ascendancy"):
        reasons.append("Allocated ascendancy notable.")
    elif node["type"] == "Mastery" and node.get("selectedEffect") is not None:
        reasons.append("Allocated mastery with a selected effect.")
    if node.get("allocMode"):
        reasons.append("Allocated to a separate weapon set.")
    if node.get("clusterSocket") is not None:
        reasons.append("Part of an allocated cluster jewel subgraph.")
    if node.get("unsupported") and not allow_unsupported:
        reasons.append("PoB cannot model all modifiers of this allocated passive.")
    effects = [
        effect
        for line in node.get("modifiers", ())
        for effect in line.get("effects", ())
    ]
    if any(effect["stat"] == "stat:ExtraSkill" for effect in effects):
        reasons.append("Grants a skill.")
    dormant = sorted(
        {
            dependency["key"].split(":", 1)[-1]
            for effect in effects
            if effect.get("dormant")
            for dependency in effect.get("inputs", ())
            if dependency["key"].startswith(("condition:", "count:"))
            or dependency.get("via") == "StatThreshold"
        }
    )
    if dormant:
        reasons.append(
            "Conditional effect is dormant under the current settings ("
            + ", ".join(dormant)
            + ")."
        )
    return tuple(reasons)


def passive_utility_losses(
    before: Mapping[str, Any], after: Mapping[str, Any]
) -> tuple[str, ...]:
    """Identify reported native utility stats that worsen in the same combat state."""
    losses = []
    for stat in REFUND_UTILITY_STATS:
        old, new = before.get(stat), after.get(stat)
        if not (isinstance(old, (int, float)) and isinstance(new, (int, float))):
            continue
        worsens = new > old if stat in _LOWER_IS_BETTER else new < old
        if worsens and not isclose(old, new, rel_tol=1e-9, abs_tol=1e-9):
            losses.append(stat)
    return tuple(losses)
