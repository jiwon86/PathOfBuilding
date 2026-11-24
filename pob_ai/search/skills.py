"""Search for affordable auxiliary groups, including life-reserving linked buffs."""

from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

from pob_ai.engine import Engine
from pob_ai.validate import chaos_guard_flasks

from ._sockets import socket_space
from .goal import Goal, Stats, balanced_goal
from .warnings import introduced


@dataclass(frozen=True)
class SkillPackageOptions:
    excluded: frozenset[str] = frozenset()
    golems: bool = False


@dataclass(frozen=True)
class SkillMove:
    name: str
    level: int
    slot: str
    fitness: float
    supports: tuple[dict[str, Any], ...] = ()


@dataclass
class SkillPackageResult:
    fitness_before: float
    fitness: float
    moves: list[SkillMove] = field(default_factory=list)
    before_low_life: dict[str, float] | None = None


_resources = balanced_goal()
_chaos_defences = {
    "ChaosEnergyShieldBypass",
    "ChaosMaximumHitTaken",
    "EnergyShield",
    "ManaUnreserved",
    "ManaCost",
    "ChaosMindOverMatter",
    "sharedMindOverMatter",
}
_sustain = tuple(
    r
    for r in _resources.requirements
    if r.minimum
    in {
        "ManaCost",
        "ESCost",
        "ManaPerSecondCost",
        "LifePerSecondCost",
        "ESPerSecondCost",
    }
)


def _sustainable(stats: Stats) -> bool:
    if stats.get("TotalBuildDegen", 0) > 0 and stats.get("NetLifeRegen", 0) < 0:
        return False
    return stats.get("LifeUnreserved", 0) >= max(
        1, stats.get("LifeCost", 0) + 1
    ) and all(r.shortfall(stats) == 0 for r in _sustain)


def _guard_stats(slots: list[dict[str, Any]]) -> dict[str, str]:
    return {
        s["name"]: s["name"].replace(" ", "") + "MinUptime"
        for s in chaos_guard_flasks(slots)
    }


def package_is_sustainable(
    engine: Engine, goal: Goal, before_low_life: Stats | None
) -> bool:
    """Recheck the active skill costs and the protection used to reserve life."""
    names = set(_resources.stats) | {"LifeUnreserved", "LifeCost", "TotalBuildDegen"}
    guards = _guard_stats(engine.item_slots()) if before_low_life else {}
    if before_low_life:
        names.update(
            goal.stats, _chaos_defences, guards.values(), ("Life", "LowLifePercentage")
        )
    stats = engine.evaluate(sorted(names))["stats"]
    return _sustainable(stats) and (
        before_low_life is None
        or _safe_reservation(engine, stats, before_low_life, goal, guards)
    )


def _usable_levels(
    gem: dict[str, Any], stats: Stats, level: int, ignore_attributes: bool
) -> list[dict[str, Any]]:
    return [
        r
        for r in gem["requirements"]
        if r["character"] <= level
        and (
            ignore_attributes
            or all(r[a] <= stats.get(a, 0) for a in ("Str", "Dex", "Int"))
        )
    ]


def _candidates(
    gems: list[dict[str, Any]],
    used: set[str],
    evaluation: dict[str, Any],
    level: int,
    golems: bool = False,
    ignore_attributes: bool = False,
) -> list[tuple[str, int]]:
    stats = evaluation["stats"]
    curses = evaluation["curses"]
    names = {c["name"] for c in curses}
    found: list[tuple[str, int]] = []
    for gem in gems:
        types = set(gem["skillTypes"])
        name = gem["name"]
        if (
            name in used
            or name in names
            or gem["legacy"]
            or gem["unsupported"]
            or gem["vaal"]
        ):
            continue
        if types & {"Hex", "Mark"} and "AppliesCurse" in types:
            if len(curses) >= stats.get("EnemyCurseLimit", 0) or (
                "Mark" in types and any(c["mark"] for c in curses)
            ):
                continue
        elif not (
            {"HasReservation", "Buff"} <= types
            or "Banner" in types
            or (golems and "Golem" in types)
        ):
            continue
        usable = _usable_levels(gem, stats, level, ignore_attributes)
        if usable:
            levels = usable if usable[-1].get("flatReservation") else usable[-1:]
            found.extend((name, r["level"]) for r in reversed(levels))
    return found


def _reserves_low_life(stats: Stats, before: Stats) -> bool:
    return (
        stats["LifeUnreserved"] < before["LifeUnreserved"]
        and stats["LifeUnreserved"] <= stats["Life"] * stats["LowLifePercentage"] / 100
    )


def _life_reservation_groups(
    engine: Engine, gems: list[dict[str, Any]], *, item_slot: str | None = None
) -> list[dict[str, Any]]:
    """Legal reservation groups for physical free links or a life-reserving item socket."""
    linked = engine.get_skills()
    groups = linked["groups"]
    ignore_attributes = linked["ignoreAttributeRequirements"]
    free, missing = socket_space(engine.item_slots(), groups)
    if missing:
        return []
    stats = engine.evaluate(["Str", "Dex", "Int"])["stats"]
    level = engine.summary()["level"]
    used = {g["name"] for group in groups for g in group["gems"]}
    supports = [
        {"name": g["name"], "level": levels[-1]["level"]}
        for g in gems
        if g.get("reservesLife") and g["support"] and not g["legacy"]
        if (levels := _usable_levels(g, stats, level, ignore_attributes))
    ]
    found = []
    for g in gems:
        if (
            g["support"]
            or g["name"] in used
            or g["legacy"]
            or g["unsupported"]
            or g["vaal"]
        ):
            continue
        if not {"Buff", "HasReservation"}.issubset(g["skillTypes"]):
            continue
        levels = _usable_levels(g, stats, level, ignore_attributes)
        if not levels:
            continue
        active = {"name": g["name"], "level": levels[-1]["level"]}
        for slot, space in free.items():
            if item_slot is not None:
                if slot == item_slot and space:
                    found.append({"slot": slot, "gems": [active]})
            elif space >= 2:
                found.extend(
                    {"slot": slot, "gems": [active, support]} for support in supports
                )
    return found


def _safe_reservation(
    engine: Engine,
    candidate: Stats,
    before: Stats,
    goal: Goal,
    guards: dict[str, str],
    group: dict[str, Any] | None = None,
) -> bool:
    life = candidate["LifeUnreserved"]
    if not _reserves_low_life(candidate, before):
        return True
    defence = candidate
    gaps = {slot: False for slot, stat in guards.items() if candidate[stat] < 100}
    if gaps:
        # 플라스크가 끊긴 순간에도 남는 방어를 같은 오라 구성에서 다시 계산한다.
        case: dict[str, Any] = {"flasks": gaps}
        if group is not None:
            case["addGroup"] = group
        defence = engine.what_if(
            [case],
            stats=sorted(_chaos_defences),
        )["results"][0]["stats"]
    if defence["ChaosEnergyShieldBypass"] == 0 and defence["EnergyShield"] > 0:
        return True
    if defence["ChaosMindOverMatter"] + defence["sharedMindOverMatter"] >= 100:
        if (
            defence["ManaUnreserved"] - defence.get("ManaCost", 0)
            >= before["LifeUnreserved"] - life
        ):
            return True
    # 직접 받는 카오스 피해는 요청한 최대 피격 기준, 또는 변경 전의 최대 피격량을 지켜야 한다.
    floors = [r for r in goal.requirements if r.stats == ("ChaosMaximumHitTaken",)]
    chaos_hit = float(defence["ChaosMaximumHitTaken"])
    return (
        life >= 250
        and chaos_hit > 0
        and (
            all(
                r.shortfall({**candidate, "ChaosMaximumHitTaken": chaos_hit}) == 0
                for r in floors
            )
            if floors
            else chaos_hit >= float(before["ChaosMaximumHitTaken"])
        )
    )


def _package_stats(goal: Goal, guards: dict[str, str]) -> list[str]:
    return sorted(
        set(goal.stats)
        | set(_resources.stats)
        | {
            "Life",
            "LifeUnreserved",
            "LifeCost",
            "TotalBuildDegen",
            "LowLifePercentage",
            "EnemyCurseLimit",
        }
        | _chaos_defences
        | set(guards.values())
    )


def best_life_reservation(
    engine: Engine,
    goal: Goal,
    gems: list[dict[str, Any]],
    baseline: Stats,
    *,
    low_life: bool,
    item_slot: str | None = None,
) -> tuple[dict[str, Any], Stats] | None:
    """The best sustainable life-reserving buff on the available links, without editing the build."""
    groups = _life_reservation_groups(engine, gems, item_slot=item_slot)
    if not groups:
        return None
    guards = _guard_stats(engine.item_slots())
    stats = _package_stats(goal, guards)
    batch = engine.what_if(
        [{"addGroup": g} for g in groups], stats=stats, full_dps="FullDPS" in stats
    )
    before = batch["base"]["stats"]
    measured = [(g, r["stats"]) for g, r in zip(groups, batch["results"], strict=True)]
    if item_slot and low_life:
        free, _ = socket_space(engine.item_slots(), engine.get_skills()["groups"])
        if free.get(item_slot, 0) >= 2:
            # 방패의 점유 효율 때문에 단일 오라로는 저생명력에 닿지 않을 수 있다.
            pairs = []
            for (a, first), (b, second) in combinations(measured, 2):
                remaining = (
                    first["LifeUnreserved"]
                    + second["LifeUnreserved"]
                    - before["LifeUnreserved"]
                )
                if (
                    0
                    < remaining
                    <= before["Life"] * before["LowLifePercentage"] / 100 + 1
                ):
                    pairs.append({"slot": item_slot, "gems": [*a["gems"], *b["gems"]]})
            if pairs:
                more = engine.what_if(
                    [{"addGroup": g} for g in pairs],
                    stats=stats,
                    full_dps="FullDPS" in stats,
                )
                measured.extend(
                    (g, r["stats"]) for g, r in zip(pairs, more["results"], strict=True)
                )
    for group, out in sorted(
        measured, key=lambda result: goal.fitness(result[1]), reverse=True
    ):
        if out["LifeUnreserved"] >= before["LifeUnreserved"] or (
            low_life and not _reserves_low_life(out, before)
        ):
            continue
        if _sustainable(out) and _safe_reservation(
            engine, out, baseline, goal, guards, group
        ):
            return group, out
    return None


def search_skills(
    engine: Engine, goal: Goal, options: SkillPackageOptions | None = None
) -> SkillPackageResult:
    """Keep each real gain in its own socket group, leaving all existing groups intact."""
    options = options or SkillPackageOptions()
    equipment = engine.item_slots()
    guards = _guard_stats(equipment)
    stats = _package_stats(goal, guards)
    if options.golems:
        stats.append("ActiveGolemLimit")
    evaluation = engine.evaluate(stats)
    fitness = goal.fitness(evaluation["stats"])
    result = SkillPackageResult(fitness, fitness)
    summary = engine.summary()
    catalogue = None
    arrogance: dict[str, Any] | None = None
    reserving: set[str] = set()
    curse_gems: set[str] = set()
    golem_gems: set[str] = set()
    while True:
        linked = engine.get_skills()
        groups = linked["groups"]
        free, missing = socket_space(equipment, groups)
        slots = sorted(s for s, n in free.items() if n > 0)
        if missing or not slots:
            return result
        if catalogue is None:
            gems = engine.gems(types=True, requirements=True)
            catalogue = [g for g in gems if not g["support"]]
            arrogance = next(
                g for g in gems if g["support"] and g["name"] == "Arrogance"
            )
            reserving = {
                g["name"] for g in catalogue if "HasReservation" in g["skillTypes"]
            }
            curse_gems = {
                g["name"] for g in catalogue if "AppliesCurse" in g["skillTypes"]
            }
            if options.golems:
                golem_gems = {
                    g["name"] for g in catalogue if "Golem" in g["skillTypes"]
                }
        golems_used = linked["activeGolems"] if options.golems else 0
        used = {g["name"] for group in groups for g in group["gems"]} | set(
            options.excluded
        )
        candidates = _candidates(
            catalogue,
            used,
            evaluation,
            summary["level"],
            options.golems,
            linked["ignoreAttributeRequirements"],
        )
        levels = (
            _usable_levels(
                arrogance,
                evaluation["stats"],
                summary["level"],
                linked["ignoreAttributeRequirements"],
            )
            if arrogance and "Arrogance" not in options.excluded
            else []
        )
        support = (
            {"name": "Arrogance", "level": levels[-1]["level"]} if levels else None
        )
        cases: list[dict[str, Any]] = []
        for name, level in candidates:
            gem = {"name": name, "level": level}
            for slot in slots:
                cases.append({"addGroup": {"slot": slot, "gems": [gem]}})
                if support and free[slot] >= 2 and name in reserving:
                    cases.append({"addGroup": {"slot": slot, "gems": [gem, support]}})
        if not cases:
            return result
        batch = engine.what_if(cases, stats=stats, full_dps="FullDPS" in goal.stats)[
            "results"
        ]
        floor = result.fitness * (1 + 1e-9)
        ranked = sorted(
            (
                (goal.fitness(out["stats"]), i)
                for i, out in enumerate(batch)
                if _sustainable(out["stats"])
                and golems_used
                + (cases[i]["addGroup"]["gems"][0]["name"] in golem_gems)
                <= out["stats"].get("ActiveGolemLimit", 0)
            ),
            key=lambda row: (-row[0], row[1]),
        )
        original = engine.save_xml()
        for score, index in ranked:
            if score <= floor:
                return result
            change = cases[index]["addGroup"]
            gem = change["gems"][0]
            reservation_basis = result.before_low_life or evaluation["stats"]
            if not _safe_reservation(
                engine, batch[index]["stats"], reservation_basis, goal, guards, change
            ):
                continue
            keep = False
            try:
                engine.add_skill_groups([change])
                actual = engine.evaluate(stats)
                gain = goal.fitness(actual["stats"])
                active_curses = {c["name"] for c in actual["curses"]}
                keep = (
                    gain > floor
                    and _sustainable(actual["stats"])
                    and _safe_reservation(
                        engine, actual["stats"], reservation_basis, goal, guards
                    )
                    and actual["mainSkill"] == evaluation["mainSkill"]
                    and not introduced(evaluation["warnings"], actual["warnings"])
                    and {c["name"] for c in evaluation["curses"]}.issubset(
                        active_curses
                    )
                    and (gem["name"] not in curse_gems or gem["name"] in active_curses)
                )
                if keep:
                    if result.before_low_life is None and _reserves_low_life(
                        actual["stats"], evaluation["stats"]
                    ):
                        result.before_low_life = {
                            k: evaluation["stats"][k]
                            for k in ("LifeUnreserved", "ChaosMaximumHitTaken")
                        }
                    result.moves.append(
                        SkillMove(
                            gem["name"],
                            gem["level"],
                            change["slot"],
                            gain,
                            tuple(change["gems"][1:]),
                        )
                    )
                    result.fitness, evaluation = gain, actual
                    break
            finally:
                if not keep:
                    engine.load_xml(original, summary["name"])
        else:
            return result
