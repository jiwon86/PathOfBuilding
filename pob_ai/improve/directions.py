"""Measured directions a player can choose before running an upgrade search."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from pob_ai.diagnose import probe_sensitivity
from pob_ai.engine import Engine
from pob_ai.validate import ELEMENTS

_HITS = ("Physical", *ELEMENTS, "Chaos")
_COSTS = (
    ("ManaPerSecondCost", "Mana", "mana/s"),
    ("LifePerSecondCost", "Life", "life/s"),
    ("ESPerSecondCost", "Energy shield", "energy shield/s"),
)


def _number(value: Any) -> int | float | None:
    if type(value) in (int, float) and math.isfinite(value):
        return value
    return None


def _evidence(
    label: str, value: float, unit: str, kind: str = "baseline"
) -> dict[str, Any]:
    return {"label": label, "value": value, "unit": unit, "kind": kind}


def _probes(
    sensitivity: Mapping[str, Any],
    field: str,
    label: str,
    *,
    limit: int = 2,
) -> list[dict[str, Any]]:
    positive = []
    for row in sensitivity["probes"]:
        # The universal more-damage control is a calibration probe, with no particular lever.
        if row["line"] in {"20% more Damage", "Minions deal 20% more Damage"}:
            continue
        value = _number(row[field])
        if value is not None and value > 0:
            scaled = _number(value * 100 if field != "mana_margin_delta" else value)
            if scaled is not None:
                positive.append((scaled, row["line"]))
    positive.sort(key=lambda pair: -pair[0])
    unit = "mana/s" if field == "mana_margin_delta" else "%"
    return [
        _evidence(f"{line} ({label})", value, unit, "probe")
        for value, line in positive[:limit]
    ]


def _findings(
    findings: Sequence[Mapping[str, Any]],
    rules: set[str],
) -> list[str]:
    return list(
        dict.fromkeys(
            str(row["message"])
            for row in findings
            if row.get("rule") in rules and row.get("message")
        )
    )


def _damage(
    stats: Mapping[str, Any],
    sensitivity: Mapping[str, Any],
    findings: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    metric = sensitivity["damage_stat"]
    damage = _number(stats.get(metric, stats.get("damage")))
    evidence = [_evidence(metric, damage, "DPS")] if damage is not None else []
    probes = _probes(sensitivity, "damage_gain", "damage")
    targets = _findings(
        findings, {"skill", "support-family", "lineage-limit", "gem-level"}
    )[:2]
    if probes:
        modifier = probes[0]["label"].removesuffix(" (damage)")
        targets.append(f"Compare main-skill upgrade options that add {modifier}.")
    elif not targets:
        targets.append(
            "Review compatible supports and gem levels for the selected main skill."
        )
    return {
        "id": "damage",
        "title": "Increase main-skill damage",
        "basis": f"Configured {metric}. Each probe adds one modifier to the original build.",
        "targets": targets,
        "evidence": [*evidence, *probes],
    }


def _defence(
    engine: Engine,
    stats: Mapping[str, Any],
    sensitivity: Mapping[str, Any],
    findings: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    evidence, targets = [], []
    hits = []
    weakest = None
    for damage_type in _HITS:
        hit = _number(stats.get(damage_type + "MaximumHitTaken"))
        if hit is not None:
            hits.append((hit, damage_type))
    if hits:
        value, weakest = min(hits, key=lambda pair: pair[0])
        evidence.append(_evidence(f"{weakest} maximum hit", value, "damage"))
        targets.append(
            f"Raise the {weakest.lower()} maximum hit, the lowest finite value measured."
        )
    ehp = _number(stats.get("TotalEHP"))
    if ehp is not None:
        evidence.append(_evidence("Effective hit pool", ehp, "EHP"))

    cap = engine.profile.elemental_resistance_cap
    resistances = []
    for element in ELEMENTS:
        resistance = _number(stats.get(element + "Resist"))
        if resistance is None or resistance >= cap:
            continue
        if stats.get(element + "ResistMitigatesHits") == 0:
            if stats.get(element + "ResistMitigatesDots") != 1:
                continue
            label = f"{element.lower()} resistance against damage over time"
        else:
            label = f"{element.lower()} resistance"
        resistances.append((resistance, label))
    if resistances:
        value, label = min(resistances, key=lambda pair: pair[0])
        evidence.append(_evidence(label.capitalize(), value, "%"))
        targets.insert(0, f"Raise {label} toward {cap}%.")
    targets.extend(
        _findings(
            findings, {"resistances-without-flasks", "first-hit", "chaos-flask-uptime"}
        )[:1]
    )

    field, label = (
        ("phys_max_hit_gain", "physical maximum hit")
        if weakest == "Physical" or ehp is None
        else ("ehp_gain", "effective hit pool")
    )
    probes = _probes(sensitivity, field, label)
    if not targets:
        targets.append(
            "Compare defensive passive and equipment changes by effective hit pool and maximum hit."
        )
    return {
        "id": "defence",
        "title": "Improve survivability",
        "basis": "Configured hit and resistance measurements. Probes measure a single added modifier.",
        "targets": targets,
        "evidence": [*evidence, *probes],
    }


def _sustain(
    engine: Engine,
    stats: Mapping[str, Any],
    sensitivity: Mapping[str, Any],
    findings: Sequence[Mapping[str, Any]],
) -> dict[str, Any] | None:
    rules = {"upkeep", "degeneration"}
    if engine.profile.has_spirit:
        rules.add("spirit")
    targets = _findings(findings, rules)[:2]
    evidence = []
    spent = []
    for stat, resource, unit in _COSTS:
        cost = _number(stats.get(stat))
        if cost is not None and cost > 0:
            evidence.append(_evidence(f"{resource} skill cost", cost, unit))
            spent.append(resource.lower())
    if "mana" in spent:
        margin = _number(sensitivity["mana_margin"])
        if margin is not None:
            evidence.append(
                _evidence("Mana recovery minus skill cost", margin, "mana/s")
            )
        evidence.extend(
            _probes(sensitivity, "mana_margin_delta", "mana recovery margin", limit=1)
        )
    if engine.profile.has_spirit:
        spirit = _number(stats.get("Spirit"))
        free = _number(stats.get("SpiritUnreserved"))
        if free is not None and (free < 0 or spirit is not None and spirit > free):
            evidence.append(_evidence("Unreserved Spirit", free, "Spirit"))
            targets.append(
                "Preserve Spirit for the existing persistent skills when comparing changes."
            )
    degen = _number(stats.get("TotalBuildDegen"))
    if degen is not None and degen > 0:
        evidence.append(_evidence("Self-damage", degen, "damage/s"))
        if not targets:
            targets.append(
                "Compare regeneration and leech after the build's self-damage."
            )
    if spent:
        targets.append(
            f"Compare recovery and skill cost for {' and '.join(spent)} before increasing skill speed."
        )
    if not targets:
        return None
    return {
        "id": "sustain",
        "title": "Sustain skills and reservations",
        "basis": "Configured skill spending, recovery and reservation. Recovery probes apply one added modifier.",
        "targets": targets,
        "evidence": evidence,
    }


def _efficiency(engine: Engine, audit: Mapping[str, Any]) -> dict[str, Any]:
    core = audit.get("core_locks", {})
    locked_slots = {row["slot"] for row in core.get("slots", ())}
    locked_passives = {row["id"] for row in core.get("passives", ())}
    if locked_slots:
        sockets = [row for row in engine.item_slots() if row["name"] in locked_slots]
        locked_slots.update(row["parent"] for row in sockets if "parent" in row)
        locked_passives.update(row["nodeId"] for row in sockets if "nodeId" in row)
    targets, evidence = [], []
    for row in audit.get("slot_audit", ()):
        slot = row["slot"]
        if (
            slot in locked_slots
            or row.get("core")
            or row.get("kind") not in {"equipment", "jewel", "abyssal"}
        ):
            continue
        if row["status"] == "empty":
            targets.append(f"Compare options for the open {slot} slot.")
        elif row["status"] == "measured" and not row.get("breaks"):
            contribution = _number(row.get("contribution"))
            share = _number(contribution * 100) if contribution is not None else None
            if share is None:
                continue
            targets.append(
                f"Review {slot} replacements using its measured contribution over the plain base."
            )
            evidence.append(
                _evidence(
                    f"{slot} contribution over the plain base", share, "%", "probe"
                )
            )
        if len(targets) == 2:
            break
    for branch in audit.get("branch_audit", {}).get("weakest", ()):
        if branch.get("keystones") or locked_passives.intersection(branch["nodes"]):
            continue
        loss = _number(branch.get("loss_per_point"))
        share = _number(loss * 100) if loss is not None else None
        if share is not None:
            targets.append(
                f"Review the {branch['name']} branch using its measured loss per refund point."
            )
            evidence.append(
                _evidence(
                    f"{branch['name']} loss per refunded point", share, "%", "probe"
                )
            )
            break
    if locked_slots:
        targets.append(f"Keep the core equipment in {', '.join(sorted(locked_slots))}.")
    elif protected := [
        row["name"] for kind in ("gems", "passives") for row in core.get(kind, ())
    ]:
        targets.append(f"Keep core choices such as {', '.join(protected[:3])}.")
    if not targets:
        targets.append(
            "Keep the current core and measure a small set of legal replacements."
        )
    return {
        "id": "efficiency",
        "title": "Target focused upgrades",
        "basis": "Priorities come from slot and passive comparisons on the configured build.",
        "targets": targets,
        "evidence": evidence,
    }


def recommendation_directions(
    engine: Engine,
    stats: Mapping[str, Any],
    audit: Mapping[str, Any],
    findings: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Summarize actionable choices on the original configured build without changing it."""
    sensitivity = probe_sensitivity(engine)
    measured = {**sensitivity["baseline"], **stats}
    result = [
        _damage(measured, sensitivity, findings),
        _defence(engine, measured, sensitivity, findings),
    ]
    sustain = _sustain(engine, measured, sensitivity, findings)
    if sustain is not None:
        result.append(sustain)
    result.append(_efficiency(engine, audit))
    return result
