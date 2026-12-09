"""Apply one budget to the whole search and compare the actual builds on either side."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection
from dataclasses import asdict, dataclass, field, fields, replace
from typing import Any

from pob_ai.diagnose import audit_build
from pob_ai.engine import Engine, blocking_warnings
from pob_ai.search import (
    JEWEL_KINDS,
    PARTS,
    BuildSearchOptions,
    BuildSearchResult,
    Goal,
    Purchase,
    Requirement,
    balanced_goal,
    search_build,
)
from pob_ai.validate import (
    AFTER_BEING_HIT,
    DAMAGE_STATS,
    ELEMENTS,
    RESISTANCE_MECHANICS,
    damage_stat,
    describe,
    judge,
    temporary_flask_slots,
)

from .errors import ImproveError
from .plan import UpgradeBudget, main_group, plan_search


def default_improve_goal(engine: Engine) -> Goal:
    """Choose the character's measured damage metric and refuse an unusable main skill."""
    evaluation = engine.evaluate(
        (
            *DAMAGE_STATS,
            *RESISTANCE_MECHANICS,
            *(e + "MaximumHitTaken" for e in ELEMENTS),
        )
    )
    skill = evaluation["mainSkill"]
    group, _ = main_group(engine)
    if (
        skill["disabled"]
        or not group["enabled"]
        or not any(g["enabled"] and not g["support"] for g in group["gems"])
    ):
        raise ImproveError(
            f"main skill {skill.get('name', '')} is disabled: {skill.get('disableReason') or 'no enabled active skill in its group'}"
        )
    stats = evaluation["stats"]
    metric = damage_stat(stats)
    if stats.get(metric, 0) <= 0:
        hint = (
            " Select a monster in PoB first."
            if skill.get("name") == "Raise Spectre"
            else ""
        )
        raise ImproveError(
            f"main skill {skill['name']} has no measured damage ({metric} is zero).{hint}"
        )
    floors = {
        e: stats[e + "MaximumHitTaken"]
        for e in ELEMENTS
        if stats[e + "ResistMitigatesHits"] == 0
    }
    if floors:
        unticked = dict.fromkeys(temporary_flask_slots(engine.item_slots()), False)
        cases: list[dict[str, Any]] = [{"config": AFTER_BEING_HIT}]
        if unticked:
            cases.extend(
                ({"flasks": unticked}, {"flasks": unticked, "config": AFTER_BEING_HIT})
            )
        checks = engine.what_if(
            cases, stats=[e + "ResistMitigatesHits" for e in floors]
        )
        floors = {
            e: value
            for e, value in floors.items()
            if all(
                row["stats"][e + "ResistMitigatesHits"] == 0
                for row in checks["results"]
            )
        }
    return balanced_goal(offence=metric, maximum_hit_floors=floors)


def _elemental_avoidance(engine: Engine) -> tuple[str, ...]:
    ailments: tuple[str, ...] = ("Ignite", "Chill", "Freeze", "Shock")
    if engine.game == "poe1":
        ailments += ("Scorch", "Brittle", "Sap")
    return tuple(ailment + "AvoidChance" for ailment in ailments)


def _full_elemental_avoidance(engine: Engine) -> bool:
    # 원소 상태이상 전체를 상시 회피하는지는 장비 이름과 무관하게 실제 효과로 판별한다.
    unticked = dict.fromkeys(temporary_flask_slots(engine.item_slots()), False)
    avoidance = _elemental_avoidance(engine)
    checks = engine.what_if(
        [{"flasks": unticked}, {"flasks": unticked, "config": AFTER_BEING_HIT}],
        stats=avoidance,
    )
    return all(
        row["stats"][stat] >= 100
        for row in [checks["base"], *checks["results"]]
        for stat in avoidance
    )


def _profile(engine: Engine, metric: str | None = None) -> dict[str, Any]:
    profile = describe(engine)
    stat = metric or damage_stat(profile["stats"])
    summary: dict[str, Any] = {
        "mainSkill": profile["mainSkill"],
        "damageStat": stat,
        "warnings": profile["warnings"],
        "findings": [asdict(f) for f in judge(profile)],
        "attributeShortfalls": {
            attr: max(
                0, profile["stats"].get("Req" + attr, 0) - profile["stats"].get(attr, 0)
            )
            for attr in ("Str", "Dex", "Int")
        },
    }
    for name in ("asConfigured", "nothingAssumed", "afterBeingHit", "flasksNotInUse"):
        if name == "flasksNotInUse" and name not in profile["circumstances"]:
            # 검증기는 끌 임시 플라스크가 없으면 별도 계산을 생략한다.
            summary[name] = {
                **summary["asConfigured"],
                "basis": "No temporary flask is active; same as configured.",
            }
        else:
            stats = (
                profile["stats"]
                if name == "asConfigured"
                else profile["circumstances"][name]
            )
            summary[name] = {
                "damage": stats.get(stat, 0),
                "TotalEHP": stats.get("TotalEHP"),
                "elementalDefence": {
                    e: {
                        "maximumHit": stats[e + "MaximumHitTaken"],
                        "resistance": stats[e + "Resist"],
                        "hits": stats[e + "ResistMitigatesHits"],
                        "dots": stats[e + "ResistMitigatesDots"],
                        "enemyUsesResistance": stats[e + "EnemyResistEqualToYours"],
                    }
                    for e in ELEMENTS
                },
            }
    return summary


def _new_errors(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    # 능력치가 개선되어도 미충족 경고의 숫자는 바뀐다. 각 능력치의 실제 부족량을 비교한다.
    messages = {f["message"] for f in before["findings"] if f["weight"] == "error"}
    added = [
        f["message"]
        for f in after["findings"]
        if f["weight"] == "error"
        and f["rule"] != "attributes"
        and f["message"] not in messages
    ]
    for attr, missing in after["attributeShortfalls"].items():
        if missing > before["attributeShortfalls"][attr]:
            added.append(f"{attr} falls {missing:g} short of the equipped requirements")
    return added


def _lost_elemental_defence(
    before: dict[str, Any], after: dict[str, Any], goal: Goal
) -> str | None:
    protected = {r.label for r in goal.requirements}
    for basis in ("asConfigured", "afterBeingHit", "flasksNotInUse"):
        for element, old in before[basis]["elementalDefence"].items():
            if old["hits"] or element + "MaximumHitTaken" not in protected:
                continue
            new = after[basis]["elementalDefence"][element]
            if float(new["maximumHit"]) < float(old["maximumHit"]):
                return f"The {element} maximum hit fell on the {basis} basis."
            if (
                old["enemyUsesResistance"]
                and old["resistance"] < 0
                and (
                    not new["enemyUsesResistance"]
                    or new["resistance"] > old["resistance"]
                )
            ):
                return f"The candidate lost the enemy's {element} resistance penalty on the {basis} basis."
    return None


@dataclass
class _Snapshot:
    items: dict[str, dict[str, Any]]
    kinds: dict[str, str]
    nodes: dict[int, dict[str, Any]]
    points: dict[str, int]
    supports: list[str]
    granted_skills: list[dict[str, Any]]
    auxiliary_skills: list[dict[str, Any]]

    @classmethod
    def read(cls, engine: Engine) -> _Snapshot:
        slots = engine.item_slots()
        items = {}
        for slot in slots:
            if "item" in slot:
                detail = engine.get_item(slot["name"])["item"]
                items[slot["name"]] = {
                    k: detail[k]
                    for k in ("name", "raw", "variant", "runes")
                    if k in detail
                }
        group, groups = main_group(engine)
        grants = []
        for source in groups:
            if source.get("source") and source["enabled"]:
                for gem in source["gems"]:
                    if gem["enabled"] and not gem["support"]:
                        grants.append(
                            {
                                "skill": gem["name"],
                                **{
                                    k: gem[k]
                                    for k in ("sourcePassive", "sourceSlot")
                                    if k in gem
                                },
                            }
                        )
        return cls(
            items,
            {s["name"]: s["kind"] for s in slots},
            {
                n["id"]: n
                for n in engine.nodes(allocated=True)
                if n["type"] not in {"ClassStart", "AscendClassStart"}
            },
            engine.summary()["points"],
            [g["name"] for g in group["gems"] if g["support"]],
            grants,
            [
                {"name": g["name"], "level": g["level"], "slot": sg.get("slot")}
                for sg in groups
                if not sg.get("source") and sg["index"] != group["index"]
                for g in sg["gems"]
                if not g["support"]
            ],
        )

    def changes_to(self, end: _Snapshot) -> dict[str, Any]:
        names = sorted(self.items.keys() | end.items.keys())
        reselected = {
            n
            for n in self.nodes.keys() & end.nodes.keys()
            if self.nodes[n].get("selectedEffect") != end.nodes[n].get("selectedEffect")
        }
        refunded = sorted((self.nodes.keys() - end.nodes.keys()) | reselected)
        allocated = sorted((end.nodes.keys() - self.nodes.keys()) | reselected)
        before, after = Counter(self.supports), Counter(end.supports)
        return {
            "items": [
                {
                    "slot": s,
                    "kind": end.kinds.get(s) or self.kinds[s],
                    "before": self.items.get(s),
                    "after": end.items.get(s),
                }
                for s in names
                if self.items.get(s) != end.items.get(s)
            ],
            "supports": {
                "before": self.supports,
                "after": end.supports,
                "removed": list((before - after).elements()),
                "added": list((after - before).elements()),
            },
            "granted_skills": {
                "added": [
                    g for g in end.granted_skills if g not in self.granted_skills
                ],
                "removed": [
                    g for g in self.granted_skills if g not in end.granted_skills
                ],
            },
            "auxiliary_skills": {
                "added": [
                    g for g in end.auxiliary_skills if g not in self.auxiliary_skills
                ],
                "removed": [
                    g for g in self.auxiliary_skills if g not in end.auxiliary_skills
                ],
            },
            "tree": {
                "refunded_points": sum(
                    not self.nodes[n].get("multipleChoiceOption") for n in refunded
                ),
                "refunded": refunded,
                "allocated": allocated,
                "points_before": self.points,
                "points_after": end.points,
            },
        }


def _check_changes(
    changes: dict[str, Any], plan: dict[str, Any], options: BuildSearchOptions
) -> None:
    allowed = set(plan["gear_slots"] + plan["flask_slots"] + plan["jewel_slots"])
    protected = set(plan["protected_slots"])
    for item in changes["items"]:
        slot = item["slot"]
        new_jewel = (
            plan["allow_new_jewel_sockets"]
            and item["kind"] in JEWEL_KINDS
            and item["before"] is None
        )
        if slot in protected or (slot not in allowed and not new_jewel):
            raise ImproveError(
                f"search changed a slot outside the upgrade plan: {slot}"
            )
    if not set(changes["tree"]["refunded"]).issubset(plan["refundable"]):
        raise ImproveError("search refunded a passive outside the upgrade plan")
    if options.supports.kept.intersection(changes["supports"]["removed"]):
        raise ImproveError("search removed a kept support")


def _rounds(result: BuildSearchResult) -> list[dict[str, Any]]:
    rounds = []
    for round_ in result.rounds:
        steps = {}
        for name in (*PARTS, "clusters", "skill_package"):
            part = getattr(round_, name)
            if part is not None:
                steps[name] = {
                    "before": part.fitness_before,
                    "after": part.fitness,
                    "moves": len(part.moves),
                }
        rounds.append(steps)
    return rounds


@dataclass
class UpgradeResult:
    """The retained character, measurements, changes and both importable share codes."""

    improved: bool
    honest: bool
    fitness_before: float
    fitness: float
    before: dict[str, Any]
    after: dict[str, Any]
    changes: dict[str, Any]
    rounds: list[dict[str, Any]]
    plan: dict[str, Any]
    before_code: str
    after_code: str
    reason: str | None
    spent_divines: float | None = None
    purchases: list[Purchase] = field(default_factory=list)

    def report(self) -> dict[str, Any]:
        return {
            "improved": self.improved,
            "honest": self.honest,
            "reason": self.reason,
            "fitness": {"before": self.fitness_before, "after": self.fitness},
            "before": self.before,
            "after": self.after,
            "changes": self.changes,
            "plan": self.plan,
            **(
                {
                    "spent_divines": self.spent_divines,
                    "purchases": [asdict(p) for p in self.purchases],
                }
                if self.spent_divines is not None
                else {}
            ),
            "rounds": self.rounds,
        }


@dataclass(frozen=True)
class _StartingBuild:
    goal: Goal
    snapshot: _Snapshot
    profile: dict[str, Any]
    audit: dict[str, Any]

    @classmethod
    def read(cls, engine: Engine, *, preserve_core: bool) -> _StartingBuild:
        goal = default_improve_goal(engine)
        snapshot = _Snapshot.read(engine)
        profile = _profile(engine)
        audit = audit_build(
            engine,
            top_n=max(1, len(snapshot.nodes)),
            include_core=preserve_core,
            preserve_passive_utility=preserve_core,
        )
        return cls(goal, snapshot, profile, audit)


def improve_build(
    engine: Engine,
    budget: UpgradeBudget | None = None,
    goal: Goal | None = None,
    *,
    options: BuildSearchOptions | None = None,
    pinned_slots: Collection[str] = (),
    links: int | None = None,
    progress: Callable[[str], None] | None = None,
) -> UpgradeResult:
    """Improve the loaded build. Ties and regressions retain the starting character.

    By default the search uses honest combat scoring. Supply search options for candidate pools,
    exclusions or configured scoring; the budget controls rounds. Set links to override the
    imported main group's capacity.
    """
    budget = budget or UpgradeBudget()
    return _improve_loaded_build(
        engine,
        budget,
        _StartingBuild.read(engine, preserve_core=budget.preserve_core),
        goal,
        options=options,
        pinned_slots=pinned_slots,
        links=links,
        progress=progress,
    )


def _improve_loaded_build(
    engine: Engine,
    budget: UpgradeBudget,
    original: _StartingBuild,
    goal: Goal | None = None,
    *,
    options: BuildSearchOptions | None = None,
    pinned_slots: Collection[str] = (),
    links: int | None = None,
    progress: Callable[[str], None] | None = None,
) -> UpgradeResult:
    goal = goal or original.goal
    options = (
        options
        or BuildSearchOptions(honest=True).with_power_search(
            engine.summary()["level"], profile=engine.profile
        )
    ).for_profile(engine.profile)
    preserve_avoidance = (
        options.endgame and budget.preserve_core and _full_elemental_avoidance(engine)
    )
    if preserve_avoidance:
        existing = {
            r.stat
            for r in goal.requirements
            if isinstance(r.minimum, (int, float)) and r.minimum >= 100
        }
        goal = replace(
            goal,
            requirements=(
                *goal.requirements,
                *(
                    Requirement.from_spec({"stat": stat, "min": 100})
                    for stat in _elemental_avoidance(engine)
                    if stat not in existing
                ),
            ),
        )
    if links is None and options.supports.links != 6:
        links = options.supports.links
    before = original.snapshot
    profile = original.profile
    opts, plan = plan_search(
        engine,
        budget,
        options,
        set(before.nodes),
        frozenset(pinned_slots),
        links,
        audit=original.audit,
    )
    if budget.prices is not None:
        opts = replace(
            opts,
            prices=budget.prices,
            max_divines=budget.max_divines,
            max_item_divines=budget.max_item_divines,
        )
    plan["budget"] = {
        f.name: getattr(budget, f.name)
        for f in fields(budget)
        if f.name not in {"prices", "max_divines", "max_item_divines"}
    }
    if opts.prices is not None:
        plan["budget"].update(
            league=opts.prices.league,
            max_divines=opts.max_divines,
            max_item_divines=opts.max_item_divines,
        )
    if options.endgame:
        plan["preserve_full_elemental_avoidance"] = preserve_avoidance
    start, name, code = (
        engine.save_xml(),
        engine.summary()["name"],
        engine.export_code(),
    )
    try:
        search = search_build(engine, goal, opts, progress, existing_items_owned=True)
        reason = None
        if search.fitness > search.fitness_before:
            after = _Snapshot.read(engine)
            changes = before.changes_to(after)
            _check_changes(changes, plan, opts)
            final_profile = _profile(engine, metric=profile["damageStat"])
            selected = final_profile["mainSkill"]
            if selected["name"] != profile["mainSkill"]["name"] or selected.get(
                "disabled"
            ):
                reason = "The candidate changed or disabled the selected main skill."
            elif budget.preserve_core and changes["granted_skills"]["removed"]:
                lost = [g["skill"] for g in changes["granted_skills"]["removed"]]
                reason = f"The candidate lost active granted skills: {lost}."
            elif preserve_avoidance and not _full_elemental_avoidance(engine):
                reason = "The candidate lost the imported build's permanent 100% elemental ailment avoidance."
            elif warnings := sorted(
                set(blocking_warnings(final_profile["warnings"]))
                - set(profile["warnings"])
            ):
                reason = "The candidate introduced PoB warnings: " + " | ".join(
                    warnings
                )
            elif errors := _new_errors(profile, final_profile):
                reason = "The candidate introduced validation errors: " + " | ".join(
                    errors
                )
            else:
                reason = _lost_elemental_defence(profile, final_profile, goal)
        else:
            reason = "The candidate did not exceed the starting fitness."
        if reason:
            engine.load_xml(start, name)
            changes, final_profile = before.changes_to(before), profile
        old, new = profile["findings"], final_profile["findings"]
        changes["findings"] = {
            "added": [f for f in new if f not in old],
            "removed": [f for f in old if f not in new],
        }
        return UpgradeResult(
            improved=reason is None,
            honest=opts.honest,
            fitness_before=search.fitness_before,
            fitness=search.fitness if reason is None else search.fitness_before,
            before=profile,
            after=final_profile,
            changes=changes,
            rounds=_rounds(search),
            plan=plan,
            before_code=code,
            after_code=search.code if reason is None else code,
            reason=reason,
            spent_divines=(
                0.0
                if reason and search.spent_divines is not None
                else search.spent_divines
            ),
            purchases=[] if reason else search.purchases,
        )
    except BaseException:
        if not engine.closed:
            engine.load_xml(start, name)
        raise
