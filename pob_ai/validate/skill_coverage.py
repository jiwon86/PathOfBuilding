"""Evidence for the selected skill's numbers and gaps in the skills it relies on."""

from __future__ import annotations

from typing import Any

from .profile import _assumed_options

# PoB's AverageDamage includes hit chance. Neither average is the sum of a combo.
_UNITS = {
    "AverageHit": "damage/hit",
    "AverageDamage": "damage/hit attempt",
    "Speed": "actions/s",
    "TotalDPS": "damage/s",
    "CombinedDPS": "damage/s",
    "TotalDotDPS": "damage/s",
    "IgniteDPS": "damage/s",
    "IgniteDuration": "s",
    "BleedDPS": "damage/s",
    "PoisonDPS": "damage/s",
    "Cooldown": "s",
    "ManaCost": "mana/use",
    "ManaPerSecondCost": "mana/s",
    "LifeCost": "life/use",
    "LifePerSecondCost": "life/s",
    "ESCost": "energy shield/use",
    "ESPerSecondCost": "energy shield/s",
    "WardCost": "ward/use",
    "WardPerSecondCost": "ward/s",
}

# Direct links in PoB2's ConfigOptions (ifSkill and dependent options).
_SKILL_OPTIONS = {
    "Flame Wall": ("flameWallAddedDamage", "flameWallInfused"),
    "Wind Dancer": ("windDancerStacks",),
}
_WEAPON_SETS = {
    f"Weapon {hand}{suffix}": index
    for index, suffix in enumerate(("", " Swap", " Set 3"), start=1)
    for hand in (1, 2)
}
_MAX_GAPS = 12


def _gap(source: str, mechanic: str, *metrics: str) -> dict[str, Any]:
    return {"source": source, "mechanic": mechanic, "affectedMetrics": list(metrics)}


def _gem_gaps(gem: dict[str, Any]) -> list[dict[str, Any]]:
    # Native support eligibility and native stat mapping are independent. The
    # stat sets use equipped values. qualityStats is a fixed 20% preview.
    tooltip = gem.get("tooltip")
    if not tooltip:
        return []
    gaps = []
    for effect in (tooltip, tooltip.get("secondary")):
        if not effect:
            continue
        lines = dict.fromkeys(
            line["text"]
            for part in effect["statSets"]
            for line in part["stats"]
            if line["unsupported"]
        )
        name = effect["name"]
        for line in lines:
            metrics: tuple[str, ...] = ()
            if name == "Eviscerate" and "Strike" in line:
                metrics = ("AverageDamage", "TotalDPS", "CombinedDPS")
            elif name == "Engage" and "Parried" in line:
                metrics = ("FrenzyCharges", "CombinedDPS")
            elif "Frenzy Charge" in line:
                metrics = ("FrenzyCharges",)
            elif "spending additional Rage" in line:
                metrics = ("Rage",)
            gap = _gap(name, line, *metrics)
            if "supported" in gem:
                gap["supported"] = gem["supported"]
            gaps.append(gap)
    return gaps


def _item_gaps(
    items: list[dict[str, Any]], skill: str, group: dict[str, Any], ignite: bool
) -> list[dict[str, Any]]:
    """Keep the item, slot and condition with the line. Diagnostics include swaps."""
    gaps = []
    active_set = group["weaponSets"]["active"]
    for item in items:
        slot = item["slot"]
        if slot in _WEAPON_SETS and _WEAPON_SETS[slot] != active_set:
            continue
        for line in item["lines"]:
            metrics: tuple[str, ...]
            if skill == "Engage" and ("Parried" in line or "Frenzy Charge" in line):
                if ("while in Off-hand" in line and slot.startswith("Weapon 1")) or (
                    "while in your Main Hand" in line and slot.startswith("Weapon 2")
                ):
                    continue
                metrics = ("FrenzyCharges", "CombinedDPS")
            elif ignite and "Ignite" in line and "Spread" in line:
                metrics = ("IgniteDPS",)
            else:
                continue
            gaps.append({"slot": slot, **_gap("item: " + item["item"], line, *metrics)})
    return gaps


def skill_coverage(
    *,
    skills: dict[str, Any],
    main_skill: dict[str, Any],
    stats: dict[str, Any],
    config: dict[str, Any],
    unsupported: dict[str, Any],
    game: str,
) -> list[dict[str, Any]]:
    """Summarise equipped tooltip evidence and measured output without reselecting skills.

    The main row shows the fight settings in force for the evaluation. Other rows
    show only directly linked settings. Empty affectedMetrics means PoB gives no
    attribution. An unsupported line does not give the magnitude of its effect.
    """
    result = []
    for group in skills["groups"]:
        index = group["index"]
        main = index == skills["mainSocketGroup"]
        if not group["enabled"] or (
            not main and group.get("source") == "Default Attack"
        ):
            continue
        gems = [gem for gem in group["gems"] if gem["enabled"]]
        active = [gem for gem in gems if not gem["support"]]
        if not active:
            continue
        name = main_skill.get("name") if main else active[0]["name"]
        if not name:
            continue
        measured = main and not main_skill["disabled"]
        computed = [
            {"metric": key, "value": stats[key], "unit": unit}
            for key, unit in _UNITS.items()
            if measured and key in stats and (stats[key] or key == "CombinedDPS")
        ]
        options = _assumed_options(config) if main else _SKILL_OPTIONS.get(name, ())
        assumptions = {key: config[key] for key in options if key in config}
        gaps = []
        for gem in gems:
            if gem.get("supported") is False:
                continue
            gaps.extend(_gem_gaps(gem))
        for error in unsupported["gems"]:
            if error["group"] == index and any(
                gem["name"] == error["gem"] for gem in gems
            ):
                gaps.append(_gap(error["gem"], error["message"]))
        if game == "poe2":
            strikes = [gap["mechanic"] for gap in gaps if gap["source"] == name]
            if (
                name == "Eviscerate"
                and any("times per Frenzy Charge" in line for line in strikes)
                and any("per previous Strike" in line for line in strikes)
            ):
                gaps.insert(
                    0,
                    _gap(
                        name,
                        "The per-hit estimate omits the strike count, damage ramp "
                        "per previous strike and time spent engaging targets.",
                        "AverageDamage",
                        "TotalDPS",
                        "CombinedDPS",
                    ),
                )
            if (
                measured
                and config.get("useFrenzyCharges")
                and any(
                    "Frenzy Charge" in (gem.get("tooltip") or {}).get("description", "")
                    for gem in active
                )
            ):
                gaps.insert(
                    0,
                    _gap(
                        "config",
                        "Configured Frenzy Charges do not establish replenishment between uses.",
                        "FrenzyCharges",
                        "CombinedDPS",
                    ),
                )
            gaps.extend(
                _item_gaps(
                    unsupported["items"],
                    name,
                    group,
                    bool(measured and stats.get("IgniteDPS")),
                )
            )
        if not (main or gaps or assumptions or group["includeInFullDPS"]):
            continue
        result.append(
            {
                "group": index,
                "skill": name,
                "main": main,
                "computed": computed,
                "assumedByConfig": assumptions,
                "unmodelled": gaps[:_MAX_GAPS],
                **({"unmodelledCount": len(gaps)} if len(gaps) > _MAX_GAPS else {}),
            }
        )
    return result
