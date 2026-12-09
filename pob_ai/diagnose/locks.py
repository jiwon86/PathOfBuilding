"""Evidence for preserving a character's delivery method, passive tree and equipment."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from pob_ai.engine import Engine
from pob_ai.validate import DAMAGE_STATS, damage_stat, passive_refund_reasons

from ._slots import UNIQUE_RARITIES, slot_audit

_DELIVERY_TYPES = {
    "SummonsTotem",
    "TotemsAreBallistae",
    "Trapped",
    "RemoteMined",
    "Triggered",
    "Brand",
    "Aura",
    "Blessing",
}


def core_locks(
    engine: Engine,
    slots: list[dict[str, Any]],
    nodes: list[dict[str, Any]],
    audited: list[dict[str, Any]],
) -> dict[str, Any]:
    skills = engine.get_skills()
    gems: dict[str, str] = {}
    main = skills["mainSocketGroup"]
    if 1 <= main <= len(skills["groups"]):
        group = skills["groups"][main - 1]
        linked = {
            g["name"]
            for g in group["gems"]
            if group["enabled"] and g["enabled"] and g["support"]
        }
        for gem in engine.gems(support=True, types=True):
            if gem["name"] not in linked:
                continue
            adds = _DELIVERY_TYPES.intersection(gem["addsTypes"])
            if adds:
                gems[gem["name"]] = "Changes the linked skill's delivery: " + ", ".join(
                    sorted(adds)
                )
            elif "trigger" in gem["tags"]:
                gems[gem["name"]] = "Trigger support in the main skill group."

    passive_reasons: dict[int, list[str]] = defaultdict(list)
    allocated = {n["id"]: n for n in nodes}
    for node in nodes:
        if refund_reasons := passive_refund_reasons(node):
            passive_reasons[node["id"]].extend(refund_reasons)
    granted_slots: dict[str, set[str]] = defaultdict(set)
    for group in skills["groups"]:
        if not group["enabled"] or not group.get("source"):
            continue
        for linked_gem in group["gems"]:
            if not linked_gem["enabled"] or linked_gem["support"]:
                continue
            skill = linked_gem["name"]
            if (node_id := linked_gem.get("sourcePassive")) in allocated:
                passive_reasons[node_id].append(f"Grants the active skill {skill}.")
            if slot_name := linked_gem.get("sourceSlot"):
                granted_slots[slot_name].add(skill)
    assessments = {row["slot"]: row for row in audited}
    equipment = []
    unmeasured = []
    for slot in slots:
        item = slot.get("item")
        if not slot["active"] or not item:
            continue
        reasons = []
        active_skills = set(granted_slots.get(slot["name"], ()))
        if item["rarity"] in UNIQUE_RARITIES:
            active_skills.update(item.get("grantedSkills", ()))
        if active_skills:
            reasons.append("Grants active skills: " + ", ".join(sorted(active_skills)))
        if item.get("changesPassiveTree"):
            reasons.append("Changes the passive tree around the socket.")
            if slot.get("nodeId") is not None:
                passive_reasons[slot["nodeId"]].append(reasons[-1])
        if item["rarity"] in UNIQUE_RARITIES:
            reasons.extend(item.get("flaskApplicationRules", []))
        if slot.get("flaskActive") and item["type"] == "Tincture":
            reasons.append("Active tincture in the imported setup.")
        threshold = assessments.get(slot["name"], {}).get("surrounded_minimum")
        if threshold:
            reasons.append(
                "This build uses Surrounded. Replacing this item with its plain base "
                f"raises the required enemy count from {threshold['equipped']} "
                f"to {threshold['plain_base']}."
            )
        if item["rarity"] in UNIQUE_RARITIES or item["rarity"] == "RARE":
            row = assessments[slot["name"]]
            if row["status"] in {"unsupported", "partial"}:
                unmeasured.append(
                    {
                        "slot": slot["name"],
                        "status": row["status"],
                        "reason": row.get(
                            "reason", "PoB models only part of this item's modifiers."
                        ),
                        "unmodelled": row.get("unmodelled", []),
                    }
                )
            for field, label in (
                ("damage_loss", "damage"),
                ("ehp_loss", "effective hit pool"),
            ):
                loss = row.get(field)
                threshold = 0.35 if item["rarity"] == "RARE" else 0.25
                if loss is not None and loss >= threshold:
                    reasons.append(
                        f"Replacing it with the plain base loses {loss:.1%} of modelled {label}."
                    )
        if reasons:
            equipment.append(
                {"slot": slot["name"], "item": item["name"], "reasons": reasons}
            )
    return {
        "slots": equipment,
        "passives": [
            {
                "id": i,
                "name": allocated[i]["name"],
                "reason": " ".join(dict.fromkeys(passive_reasons[i])),
                **(
                    {"unmodelled": allocated[i]["unsupportedLines"]}
                    if allocated[i].get("unsupportedLines")
                    else {}
                ),
            }
            for i in sorted(passive_reasons)
        ],
        "gems": [
            {"name": name, "reason": reason} for name, reason in sorted(gems.items())
        ],
        "unmeasured": unmeasured,
    }


def detect_core_locks(engine: Engine) -> dict[str, Any]:
    """Measure mechanical dependencies and high-contribution unique and rare slots."""
    stats = engine.evaluate(DAMAGE_STATS)["stats"]
    metric = damage_stat(stats)
    slots = engine.item_slots()
    audited = slot_audit(
        engine,
        slots,
        metric,
        metric == "FullDPS" and stats.get(metric, 0) > 0,
        core_candidates_only=True,
    )
    return core_locks(
        engine, slots, engine.nodes(allocated=True, refund_metadata=True), audited
    )
