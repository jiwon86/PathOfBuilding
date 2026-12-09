"""A build at a glance: what a model has to read to judge whether the build could be played.

The report is meant to be read whole. It says what the build does, what it survives, what its skill
costs against what it recovers, what it wears and has allocated, what Path of Building warns about
and what it left out of the calculation.
"""

from __future__ import annotations

import math
from typing import Any

from pob_ai.engine import blocking_warnings

from .builds import BuildSession
from .gamedata import START_TYPES
from .goalspec import describe_goal

# Stats by section. The first tuple is always shown, the second only where it is not zero.
_SECTIONS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "offence": (
        ("CombinedDPS", "TotalDPS", "AverageHit", "Speed", "HitChance", "CritChance"),
        (
            "CritMultiplier",
            "TotalDotDPS",
            "IgniteDPS",
            "BleedDPS",
            "PoisonDPS",
            "FullDPS",
        ),
    ),
    "defence": (
        (
            "TotalEHP",
            "Life",
            "EnergyShield",
            "FireResist",
            "ColdResist",
            "LightningResist",
            "ChaosResist",
            "Armour",
            "Evasion",
        ),
        (
            "Ward",
            "PhysicalDamageReduction",
            "EffectiveBlockChance",
            "EffectiveSpellBlockChance",
            "EffectiveSpellSuppressionChance",
            "PhysicalMaximumHitTaken",
            "FireMaximumHitTaken",
            "ColdMaximumHitTaken",
            "LightningMaximumHitTaken",
            "ChaosMaximumHitTaken",
        ),
    ),
    # What using the skill costs and what comes back per second.
    "upkeep": (
        (
            "Mana",
            "ManaUnreserved",
            "ManaCost",
            "ManaPerSecondCost",
            "ManaRegenRecovery",
            "LifeUnreserved",
            "LifeRegenRecovery",
        ),
        (
            "ManaLeechGainRate",
            "LifeCost",
            "LifePerSecondCost",
            "LifeLeechGainRate",
            "ESCost",
            "ESPerSecondCost",
            "EnergyShieldRegenRecovery",
            "EnergyShieldLeechGainRate",
            "EnergyShieldRecharge",
        ),
    ),
    "attributes": (("Str", "Dex", "Int"), ("ReqStr", "ReqDex", "ReqInt")),
}

#: Every stat the report reads, for a check that Path of Building still reports them.
REPORT_STATS = sorted(
    {name for always, nonzero in _SECTIONS.values() for name in (*always, *nonzero)}
)


def rounded(value: Any) -> Any:
    """Round report numbers, using PoB's wire strings for non-finite values."""
    if isinstance(value, float):
        if not math.isfinite(value):
            return str(value)
        return round(value, 1) if abs(value) < 1000 else round(value)
    return value


def key_stats(session: BuildSession) -> dict[str, Any]:
    """The few numbers that tell whether a change mattered."""
    names = [
        "CombinedDPS",
        "TotalEHP",
        "Life",
        "EnergyShield",
        "Mana",
        "ManaUnreserved",
    ]
    if getattr(session.engine, "game", "poe1") == "poe2":
        names.extend(("Spirit", "SpiritUnreserved"))
    stats = session.engine.evaluate(names)["stats"]
    return {name: rounded(stats[name]) for name in names if name in stats}


def build_report(session: BuildSession) -> dict[str, Any]:
    engine = session.engine
    summary = engine.summary()
    evaluation = engine.evaluate("all")
    stats = evaluation["stats"]

    report: dict[str, Any] = {
        "build": {
            "name": session.name,
            "game": getattr(engine, "game", "poe1"),
            "class": summary["className"],
            "ascendancy": summary["ascendClassName"],
            "level": summary["level"],
            "tree": summary["treeVersion"],
            "points": {
                "passives": f"{summary['points']['used']}/{summary['points']['available']}",
                "ascendancy": f"{summary['points']['ascendancyUsed']}/{summary['points']['ascendancyAvailable']}",
            },
        },
        "skills": _skills(engine.get_skills(), evaluation["mainSkill"]),
    }
    if summary["secondaryAscendClassName"] != "None":
        report["build"]["bloodline"] = summary["secondaryAscendClassName"]

    for section, (always, nonzero) in _SECTIONS.items():
        shown = {name: rounded(stats[name]) for name in always if name in stats}
        shown.update(
            {name: rounded(stats[name]) for name in nonzero if stats.get(name)}
        )
        report[section] = shown
    if getattr(engine, "game", "poe1") == "poe2":
        for stat_name in ("Spirit", "SpiritUnreserved"):
            if stat_name in stats:
                report["upkeep"][stat_name] = rounded(stats[stat_name])

    report["items"] = _items(session)
    report["tree"] = _tree(engine.nodes(allocated=True))
    if session.config:
        report["config"] = dict(session.config)

    warnings = evaluation["warnings"]
    report["warnings"] = {
        "blocking": blocking_warnings(warnings),
        "advice": [
            warning
            for warning in warnings
            if warning not in blocking_warnings(warnings)
        ],
    }
    # What Path of Building left out of its numbers because it cannot model it.
    unsupported = engine.diagnostics()["unsupported"]
    report["unmodelled"] = {
        "items": [
            f"{entry['slot']}: {line}"
            for entry in unsupported["items"]
            for line in entry["lines"]
        ],
        "passives": [
            f"{entry['name']}: {line}"
            for entry in unsupported["passives"]
            for line in entry["lines"]
        ],
        "gems": [
            f"{entry['gem']}: {entry['message']}" for entry in unsupported["gems"]
        ],
    }

    if session.goal is not None:
        goal_stats = {name: stats[name] for name in session.goal.stats if name in stats}
        report["goal"] = {
            **describe_goal(session.goal),
            "fitness": session.goal.fitness(goal_stats),
            "shortfalls": session.goal.shortfalls(goal_stats),
        }
    return report


def _gem(gem: dict[str, Any]) -> str:
    text = f"{gem['name']} {gem['level']}/{gem['quality']}"
    return text if gem["enabled"] else text + " (disabled)"


def _skills(skills: dict[str, Any], main_skill: dict[str, Any]) -> dict[str, Any]:
    groups = []
    for group in skills["groups"]:
        described: dict[str, Any] = {"gems": [_gem(gem) for gem in group["gems"]]}
        for key in ("label", "slot", "source"):
            if group.get(key):
                described[key] = group[key]
        if not group["enabled"]:
            described["enabled"] = False
        groups.append(described)
    main = groups.pop(skills["mainSocketGroup"] - 1) if groups else {"gems": []}
    main["calculatedSkill"] = main_skill.get("name")
    if main_skill.get("disabled"):
        main["disabled"] = main_skill.get("disableReason") or True
    return {"main": main, "others": groups}


def _items(session: BuildSession) -> list[dict[str, Any]]:
    items = []
    for slot in session.engine.item_slots():
        if "item" not in slot:
            continue
        if slot["kind"] == "jewel" and not slot["active"]:
            # A jewel in a socket that is not allocated does nothing.
            continue
        detail = session.engine.get_item(slot["name"])["item"]
        described: dict[str, Any] = {
            "slot": slot["name"],
            "name": detail["name"],
            "mods": [*detail["implicits"], *detail["explicits"]],
        }
        if detail["unsupportedLines"]:
            described["unmodelled"] = detail["unsupportedLines"]
        if detail["altVariantSlots"]:
            described.update({key: detail[key] for key in ("variant", "altVariants")})
        if slot["name"] in session.pinned_slots:
            described["pinned"] = True
        if "flaskActive" in slot:
            described["inUse"] = slot["flaskActive"]
            described.update(
                {key: slot[key] for key in ("minUptime", "avgUptime", "flaskSustained")}
            )
            if slot["flaskApplied"] and not slot["flaskActive"]:
                # Applied whatever its box says: Mageblood keeps it up.
                described["keptUp"] = True
        items.append(described)
    return items


def _tree(allocated: list[dict[str, Any]]) -> dict[str, Any]:
    nodes = [node for node in allocated if node["type"] not in START_TYPES]

    def names(kind: str, ascendancy: bool) -> list[str]:
        return sorted(
            node["name"]
            for node in nodes
            if node["type"] == kind and ("ascendancy" in node) == ascendancy
        )

    return {
        "keystones": names("Keystone", False),
        "notables": names("Notable", False),
        "ascendancy": names("Notable", True),
        "masteries": sorted(
            f"{node['name']}: {'; '.join(node['stats'])}"
            for node in nodes
            if node["type"] == "Mastery"
        ),
        "smallPassives": sum(node["type"] == "Normal" for node in nodes),
        "jewelSockets": sum(node["type"] == "Socket" for node in nodes),
    }
