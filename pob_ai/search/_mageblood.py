"""마법사의 피와 상시 마법 유틸리티 플라스크를 하나의 교체로 측정한다."""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from pob_ai.engine import Engine
from pob_ai.validate import temporary_flask_slots

from ._basis import combat_configuration
from .gear import GearMove, GearSearchOptions, craft_name
from .goal import Goal


@dataclass(frozen=True)
class FlaskPackage:
    before: float
    fitness: float
    belt: GearMove | None
    flasks: tuple[GearMove, ...]


def _best(
    engine: Engine, goal: Goal, slot: str, crafts: list[dict[str, Any]]
) -> dict[str, Any]:
    uptime = f"Flask{slot[-1]}MinUptime"
    measured = engine.what_if(
        [
            {"item": {"slot": slot, "craft": craft}, "flasks": {slot: False}}
            for craft in crafts
        ],
        stats=list(dict.fromkeys([*goal.stats, uptime])),
        full_dps="FullDPS" in goal.stats,
    )["results"]
    return max(zip(crafts, measured), key=lambda row: goal.fitness(row[1]["stats"]))[0]


def search_mageblood(
    engine: Engine,
    goal: Goal,
    gear: GearSearchOptions,
    flasks: GearSearchOptions,
    pinned: Collection[str],
) -> FlaskPackage | None:
    if flasks.rares is None or "Mageblood" in gear.excluded_uniques:
        return None
    belt = engine.get_item("Belt").get("item", {})
    wearing = belt.get("title") == "Mageblood"
    editable = gear.uniques and "Belt" in gear.slots
    if not wearing and not editable:
        return None
    summary = engine.summary()
    level = summary["level"]
    if not wearing and level < engine.unique("Mageblood")["requirements"]["level"]:
        return None
    available = set(flasks.slots).difference(pinned)
    targets = []
    fixed: dict[str, str] = {}
    for row in engine.item_slots():
        if row["kind"] != "flask" or not row["active"]:
            continue
        name, item = row["name"], row.get("item", {})
        if name in available and not (
            item.get("type") == "Tincture" and row.get("flaskActive")
        ):
            targets.append(name)
        elif item.get("rarity") == "MAGIC" and item.get("type") == "Flask":
            lines = engine.get_item(name)["item"]["raw"].casefold().splitlines()
            if any(line.endswith("25% increased effect") for line in lines):
                fixed[name] = item["baseName"]
    if len(targets) + len(set(fixed.values())) < 4:
        return None
    with combat_configuration(engine, True, boss=True):
        original = engine.save_xml()
        temporary = temporary_flask_slots(engine.item_slots(), pinned)
        accepted = False
        try:
            for slot in temporary:
                engine.set_flask_active(slot, False)
            baseline = engine.evaluate(goal.stats)
            before = goal.fitness(baseline["stats"])
            required = (
                gear.kept_supports.intersection(
                    engine.get_skills(applied_supports=True)["appliedSupports"]
                )
                if gear.kept_supports
                else frozenset()
            )
            left = "stat:LeftActiveMagicUtilityFlasks"
            change_belt = not wearing or engine.modifier_inputs([left])[left] < 4
            if change_belt:
                if not editable:
                    return None
                changed = engine.equip("Belt", unique="Mageblood", unique_roll=1.0)
                if changed["displaced"] or changed["deallocated"]:
                    return None
            ilvl = flasks.rares.item_level
            bases = [
                {"base": b["name"], "itemLevel": ilvl}
                for b in engine.item_bases("Flask 1")
                if b.get("utilityFlask") and b["requirements"].get("level", 0) <= level
            ]
            crafts = []
            for base, pool in zip(bases, engine.affix_pools(bases)):
                prefixes = [
                    a
                    for a in pool["affixes"]
                    if a["type"] == "Prefix"
                    and a["level"] <= ilvl
                    and a["level"] * 4 // 5 <= level
                    and "25% increased effect" in [s.casefold() for s in a["lines"]]
                ]
                if prefixes:
                    mod = max(prefixes, key=lambda a: (a["level"], a["id"]))
                    crafts.append(
                        {**base, "prefixes": [{"mod": mod["id"], "range": 1.0}]}
                    )
            used = set(fixed.values())
            selected: dict[str, dict[str, Any]] = {}
            for slot in targets:
                if len(used) >= 4:
                    break
                unused = [c for c in crafts if c["base"] not in used]
                if not unused:
                    return None
                craft = _best(engine, goal, slot, unused)
                suffixes: dict[str, dict[str, Any]] = {}
                for mod in engine.affixes(craft)["affixes"]:
                    if (
                        mod["type"] != "Suffix"
                        or mod["level"] > ilvl
                        or mod["level"] * 4 // 5 > level
                    ):
                        continue
                    current = suffixes.get(mod["family"])
                    if current is None or current["level"] < mod["level"]:
                        suffixes[mod["family"]] = mod
                craft = _best(
                    engine,
                    goal,
                    slot,
                    [
                        craft,
                        *(
                            {**craft, "suffixes": [{"mod": m["id"], "range": 1.0}]}
                            for m in suffixes.values()
                        ),
                    ],
                )
                engine.equip(slot, craft=craft)
                engine.set_flask_active(slot, False)
                selected[slot] = craft
                used.add(craft["base"])
            permanent = {
                s["item"]["baseName"]
                for s in engine.item_slots()
                if s["name"] in {*selected, *fixed}
                and s.get("flaskSustained")
                and s.get("flaskApplied")
                and s.get("flaskPermanent")
                and s["minUptimeFraction"] == 1.0
            }
            after = engine.evaluate(goal.stats)
            value = goal.fitness(after["stats"])
            if (
                len(permanent) < 4
                or value <= before + abs(before) * 1e-9
                or set(after["warnings"]).difference(baseline["warnings"])
                or baseline["mainSkill"] != after["mainSkill"]
                or required
                and not required.issubset(
                    engine.get_skills(applied_supports=True)["appliedSupports"]
                )
            ):
                return None
            package = FlaskPackage(
                before,
                value,
                GearMove(
                    "Belt",
                    "Mageblood",
                    {"unique": "Mageblood", "unique_roll": 1.0},
                    value,
                )
                if change_belt
                else None,
                tuple(
                    GearMove(s, craft_name(c), {"craft": c}, value)
                    for s, c in selected.items()
                ),
            )
            for slot in temporary:
                if slot not in selected:
                    engine.set_flask_active(slot, True)
            accepted = True
            return package
        finally:
            if not accepted and not engine.closed:
                engine.load_xml(original, summary["name"])
