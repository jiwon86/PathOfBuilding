"""Search for affordable auxiliary groups, including life-reserving linked buffs."""

import math
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

from pob_ai.engine import Engine
from .budget import AcquisitionBudget
from pob_ai.validate import chaos_guard_flasks

from ._sockets import reserve_link, socket_space
from .goal import Goal, Stats, balanced_goal
from .supports import DELIVERY_TAGS
from .warnings import introduced


@dataclass(frozen=True)
class SkillPackageOptions:
    excluded: frozenset[str] = frozenset()
    golems: bool = False
    secondary_damage: bool = False
    market: AcquisitionBudget | None = field(default=None, repr=False)


@dataclass(frozen=True)
class SkillMove:
    name: str
    level: int
    slot: str
    fitness: float
    supports: tuple[dict[str, Any], ...] = ()
    sustained_full_dps: float | None = None


@dataclass
class SkillPackageResult:
    fitness_before: float
    fitness: float
    moves: list[SkillMove] = field(default_factory=list)
    before_low_life: dict[str, float] | None = None
    sustained_full_dps: float | None = None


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
    if "SpiritUnreserved" in stats and stats["SpiritUnreserved"] < 0:
        return False
    if stats.get("TotalBuildDegen", 0) > 0 and stats.get("NetLifeRegen", 0) < 0:
        return False
    return stats.get("LifeUnreserved", 0) >= max(
        1, stats.get("LifeCost", 0) + 1
    ) and all(r.shortfall(stats) == 0 for r in _sustain)


_TOTEM_GROUP = "Auxiliary Totems"
_TOTEM_STATS = (
    "ActiveTotemLimit",
    "TotemDuration",
    "TotemPlacementTime",
    "ManaCost",
    "LifeCost",
    "ESCost",
    "FullDPS",
)


def _totem_rotation(main: Stats, totem: Stats, count: int) -> float | None:
    """동시에 두 기씩 갱신하는 동안 자력 시전과 그 흡수도 함께 멎는다."""
    duration, placement = (
        totem.get("TotemDuration", 0),
        totem.get("TotemPlacementTime", 0),
    )
    if not (
        count > 0
        and count == totem.get("ActiveTotemLimit")
        and duration > 0
        and placement > 0
    ):
        return None
    casts = math.ceil(count / 2) / duration
    free = 1 - casts * placement
    if not 0 < free < 1 or not _sustainable(main):
        return None
    for pool, cost, available in (
        ("Mana", "Mana", "ManaUnreserved"),
        ("Life", "Life", "LifeUnreserved"),
        ("EnergyShield", "ES", "EnergyShield"),
    ):
        per_use = totem.get(cost + "Cost", 0)
        if per_use + (pool == "Life") > main.get(available, 0):
            return None
        regen = main.get("Net" + pool + "Regen", main.get(pool + "RegenRecovery", 0))
        recovered = regen + free * main.get(pool + "LeechGainRate", 0)
        if (
            free * main.get(cost + "PerSecondCost", 0) + casts * per_use
            > recovered + 1e-9
        ):
            return None
    return free


def _totem_uptime(
    engine: Engine, linked: dict[str, Any], group: dict[str, Any], main: Stats
) -> float | None:
    index = group["index"]
    if (
        not group["enabled"]
        or not group["includeInFullDPS"]
        or _space_after_totems(engine.item_slots(), linked["groups"], group)[1]
    ):
        return None
    try:
        engine.select_skill_group(index)
        active = engine.get_skills(applied_supports=True)
        if active["activeTotemGroups"] != [index] or not {
            g["name"] for g in group["gems"] if g["support"]
        }.issubset(active["appliedSupports"]):
            return None
        return _totem_rotation(
            main, engine.evaluate(_TOTEM_STATS)["stats"], group["gems"][0]["count"]
        )
    finally:
        engine.select_skill_group(linked["mainSocketGroup"])


def _existing_totems(groups: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next(
        (
            g
            for g in groups
            if g.get("label") == _TOTEM_GROUP
            and g["gems"]
            and any(z["name"] == "Multiple Totems" for z in g["gems"])
        ),
        None,
    )


def sustained_full_dps(engine: Engine) -> float | None:
    """추가한 토템의 재설치 시간을 뺀 합산 피해. 해당 그룹이 없으면 별도 보정이 없다."""
    linked = engine.get_skills(applied_supports=True)
    group = _existing_totems(linked["groups"])
    if not group:
        return None
    if not linked.get("mainDelivery") or linked["activeTotemGroups"] != [
        group["index"]
    ]:
        return 0.0
    names = set(_resources.stats) | {
        "FullDPS",
        "LifeUnreserved",
        "LifeCost",
        "TotalBuildDegen",
    }
    main = engine.evaluate(sorted(names))["stats"]
    fraction = _totem_uptime(engine, linked, group, main)
    return main["FullDPS"] * (fraction or 0.0)


def _totem_links(
    equipment: list[dict[str, Any]], groups: list[dict[str, Any]]
) -> dict[str, int]:
    # 같은 연결에 남은 소켓은 독립 토템용이 아니다. 미지정 그룹도 나머지 링크에 들어가야 한다.
    links = {}
    for row in equipment:
        if row["kind"] == "equipment" and row["active"] and "item" in row:
            for size in sorted(set(row["item"]["socketLinks"]), reverse=True):
                if (
                    4 <= size <= 6
                    and not reserve_link(equipment, groups, row["name"], size)[1]
                ):
                    links[row["name"]] = size
                    break
    return links


def _space_after_totems(
    equipment: list[dict[str, Any]], groups: list[dict[str, Any]], group: dict[str, Any]
) -> tuple[dict[str, int], int]:
    others = [g for g in groups if g["index"] != group["index"]]
    slot = group["slot"]
    row = next((r for r in equipment if r["name"] == slot and r["active"]), {})
    for size in sorted(set(row.get("item", {}).get("socketLinks", ()))):
        if size >= max(4, len(group["gems"])):
            free, missing = reserve_link(equipment, others, slot, size)
            if not missing:
                return free, 0
    return {}, len(group["gems"])


def prepare_full_dps(engine: Engine) -> None:
    """명시적으로 합산 피해를 요구한 빈 시드는 주 그룹을 단독 기준으로 먼저 잰다."""
    linked = engine.get_skills()
    if linked["groups"] and not any(
        g["enabled"] and g["includeInFullDPS"] for g in linked["groups"]
    ):
        engine.select_skill_group(linked["mainSocketGroup"], include_in_full_dps=True)


def _next_totem_support(
    engine: Engine,
    group: int,
    gems: list[dict[str, Any]],
    levels: dict[str, int],
    main: Stats,
    count: int,
    current_dps: float,
    warnings: list[str],
    market: AcquisitionBudget | None,
) -> dict[str, Any] | None:
    used = {g["name"] for g in gems}
    extras: list[dict[str, Any]] = [
        {"name": n, "level": level, "quality": 20}
        for n, level in levels.items()
        if n not in used
    ]
    index = len(gems) + 1
    if market:
        extras = [g for g in extras if market.gems([g], group, index)]
    if not extras:
        return None
    trials = engine.what_if(
        [{"gem": {"group": group, "index": index, **extra}} for extra in extras],
        stats=_TOTEM_STATS,
        full_dps=True,
    )["results"]
    ranked = []
    for extra, trial in zip(extras, trials, strict=True):
        stats = trial["stats"]
        available = _totem_rotation(main, stats, count)
        value = stats["FullDPS"] * (available or 0)
        if value > current_dps * (1 + 1e-9):
            ranked.append((value, extra))
    for _, extra in sorted(ranked, key=lambda row: (-row[0], row[1]["name"])):
        engine.change_gem(group, index, **extra)
        applied = engine.get_skills(applied_supports=True)["appliedSupports"]
        required = {g["name"] for g in gems[1:]} | {extra["name"]}
        if required.issubset(applied) and not introduced(
            warnings, engine.evaluate([])["warnings"]
        ):
            return extra
    if ranked:
        engine.change_gem(group, index, None)
    return None


def _secondary_damage(
    engine: Engine,
    goal: Goal,
    options: SkillPackageOptions,
    equipment: list[dict[str, Any]],
    stats: list[str],
    evaluation: dict[str, Any],
) -> SkillMove | None:
    linked = engine.get_skills(applied_supports=True)
    delivery = {"spell": "Spell Totem", "bow": "Ballista Totem"}.get(
        linked.get("mainDelivery", "")
    )
    if (
        not delivery
        or linked["activeTotemGroups"]
        or evaluation["stats"].get("Cooldown", 0) > 0
    ):
        return None
    main = linked["mainSocketGroup"]
    groups = linked["groups"]
    primary = groups[main - 1]
    active = [g for g in primary["gems"] if g["enabled"] and not g["support"]]
    if (
        primary.get("source")
        or len(active) != 1
        or active[0]["name"] != evaluation["mainSkill"]["name"]
        or active[0]["count"] != 1
    ):
        return None
    gem = {
        k: active[0][k]
        for k in ("name", "level", "quality", "skillPart")
        if k in active[0]
    }
    if {gem["name"], delivery, "Multiple Totems"} & options.excluded:
        return None
    free = _totem_links(equipment, groups)
    if not free:
        return None
    summary = engine.summary()
    levels: dict[str, int] = {}
    for support in engine.gems(support=True, requirements=True):
        name = support["name"]
        if support["legacy"] or support["unsupported"] or name in options.excluded:
            continue
        if name not in (delivery, "Multiple Totems") and DELIVERY_TAGS.intersection(
            support["tags"]
        ):
            continue
        usable = _usable_levels(
            support,
            evaluation["stats"],
            summary["level"],
            linked["ignoreAttributeRequirements"],
        )
        if usable:
            levels[name] = usable[-1]["level"]
    if delivery not in levels or "Multiple Totems" not in levels:
        return None
    original = engine.save_xml()
    best_xml, best_move = original, None
    highest = goal.fitness(evaluation["stats"])
    try:
        for attempt, slot in enumerate(sorted(free)):
            if attempt:
                engine.load_xml(original, summary["name"])
            gems = [
                gem,
                *(
                    {"name": n, "level": levels[n], "quality": 20}
                    for n in (delivery, "Multiple Totems")
                ),
            ]
            if options.market and not options.market.gems(gems):
                continue
            added = engine.add_skill_groups(
                [
                    {
                        "slot": slot,
                        "label": _TOTEM_GROUP,
                        "gems": gems,
                        "includeInFullDPS": True,
                    }
                ]
            )
            index = added["mainSocketGroup"]
            group = next(
                g
                for g in added["groups"]
                if g.get("slot") == slot and g.get("label") == _TOTEM_GROUP
            )
            engine.select_skill_group(group["index"])
            applied = engine.get_skills(applied_supports=True)
            if applied["activeTotemGroups"] != [group["index"]] or not {
                delivery,
                "Multiple Totems",
            }.issubset(applied["appliedSupports"]):
                continue
            count = int(
                engine.evaluate(["ActiveTotemLimit"])["stats"].get(
                    "ActiveTotemLimit", 0
                )
            )
            if not count:
                continue
            engine.change_gem(
                group["index"],
                1,
                gem["name"],
                level=gem["level"],
                quality=gem["quality"],
                skill_part=gem.get("skillPart"),
                count=count,
            )
            while True:
                totem = engine.evaluate(_TOTEM_STATS)
                engine.select_skill_group(index)
                actual = engine.evaluate(stats)
                fraction = _totem_rotation(actual["stats"], totem["stats"], count)
                if (
                    fraction
                    and actual["mainSkill"] == evaluation["mainSkill"]
                    and set(totem["warnings"] + actual["warnings"]).issubset(
                        evaluation["warnings"]
                    )
                ):
                    sustained = actual["stats"]["FullDPS"] * fraction
                    score = goal.fitness({**actual["stats"], "FullDPS": sustained})
                    if score > highest * (1 + 1e-9):
                        highest, best_xml = score, engine.save_xml()
                        best_move = SkillMove(
                            gem["name"],
                            gem["level"],
                            slot,
                            score,
                            tuple(gems[1:]),
                            sustained,
                        )
                if len(gems) == free[slot]:
                    break
                engine.select_skill_group(group["index"])
                best = _next_totem_support(
                    engine,
                    group["index"],
                    gems,
                    levels,
                    actual["stats"],
                    count,
                    totem["stats"]["FullDPS"] * (fraction or 0),
                    evaluation["warnings"],
                    options.market,
                )
                if best is None:
                    break
                gems.append(best)
    except BaseException:
        engine.load_xml(original, summary["name"])
        raise
    engine.load_xml(best_xml, summary["name"])
    return best_move


def _guard_stats(slots: list[dict[str, Any]]) -> dict[str, str]:
    return {
        s["name"]: s["name"].replace(" ", "") + "MinUptime"
        for s in chaos_guard_flasks(slots)
    }


def package_is_sustainable(
    engine: Engine,
    goal: Goal,
    before_low_life: Stats | None,
    *,
    secondary_damage: bool = False,
) -> bool:
    """Recheck the active skill costs and the protection used to reserve life."""
    names = set(_resources.stats) | {"LifeUnreserved", "LifeCost", "TotalBuildDegen"}
    if engine.profile.has_spirit:
        names.add("SpiritUnreserved")
    guards = _guard_stats(engine.item_slots()) if before_low_life else {}
    if before_low_life:
        names.update(
            goal.stats, _chaos_defences, guards.values(), ("Life", "LowLifePercentage")
        )
    stats = engine.evaluate(sorted(names))["stats"]
    if secondary_damage and sustained_full_dps(engine) == 0:
        return False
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
        and (gem["support"] or r["level"] >= gem.get("tier", 1))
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
            or gem.get("fromItem")
            or gem.get("fromTree")
            or gem.get("tier") == 0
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
            if len({r.get("spiritReservationFlat") for r in usable}) > 1:
                levels = usable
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
    if engine.profile.has_spirit:
        stats.append("SpiritUnreserved")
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
    if options.secondary_damage and "FullDPS" in goal.maximize:
        prepare_full_dps(engine)
    result = _search_groups(engine, goal, options)
    if options.secondary_damage and "FullDPS" in goal.maximize:
        result.sustained_full_dps = sustained_full_dps(engine)
        if result.sustained_full_dps is not None:
            stats = engine.evaluate(goal.stats)["stats"]
            result.fitness = goal.fitness(
                {**stats, "FullDPS": result.sustained_full_dps}
            )
    return result


def _search_groups(
    engine: Engine, goal: Goal, options: SkillPackageOptions
) -> SkillPackageResult:
    equipment = engine.item_slots()
    guards = _guard_stats(equipment)
    stats = _package_stats(goal, guards)
    if options.golems:
        stats.append("ActiveGolemLimit")
    if options.secondary_damage:
        stats.append("Cooldown")
    evaluation = engine.evaluate(stats)
    fitness = goal.fitness(evaluation["stats"])
    result = SkillPackageResult(fitness, fitness)
    if (
        engine.profile.equipment_links_skills
        and options.secondary_damage
        and "FullDPS" in goal.maximize
    ):
        move = _secondary_damage(engine, goal, options, equipment, stats, evaluation)
        if move:
            result.moves.append(move)
            evaluation = engine.evaluate(stats)
            result.fitness = goal.fitness(evaluation["stats"])
    summary = engine.summary()
    catalogue = None
    arrogance: dict[str, Any] | None = None
    reserving: set[str] = set()
    curse_gems: set[str] = set()
    golem_gems: set[str] = set()
    while True:
        linked = engine.get_skills()
        groups = linked["groups"]
        totems = _existing_totems(groups) if options.secondary_damage else None
        free: dict[str, int]
        if not engine.profile.equipment_links_skills:
            if not groups or linked["usedSkillSlots"] >= linked["skillSlots"]:
                return result
            free, missing = {}, 0
            slots = [""]
        elif totems:
            free, missing = _space_after_totems(equipment, groups, totems)
            slots = sorted(s for s, n in free.items() if n > 0)
        else:
            free, missing = socket_space(equipment, groups)
            slots = sorted(s for s, n in free.items() if n > 0)
        if missing or not slots:
            return result
        if catalogue is None:
            gems = engine.gems(types=True, requirements=True)
            catalogue = [g for g in gems if not g["support"]]
            if engine.profile.equipment_links_skills:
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
                cases.append(
                    {"addGroup": {**({"slot": slot} if slot else {}), "gems": [gem]}}
                )
                if support and free[slot] >= 2 and name in reserving:
                    cases.append({"addGroup": {"slot": slot, "gems": [gem, support]}})
        if options.market:
            cases = [c for c in cases if options.market.gems(c["addGroup"]["gems"])]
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
                    and (
                        not totems
                        or _totem_uptime(
                            engine, engine.get_skills(), totems, actual["stats"]
                        )
                        is not None
                    )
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
                            change.get("slot", "Skill gem"),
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
