"""지정한 장비와 주 스킬로 각 전직을 빈 트리에서 육성해 비교한다."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.search import (
    BuildSearchOptions,
    Goal,
    Requirement,
    SearchError,
    socket_space,
)
from pob_ai.validate import CAUTION, ERROR, HONEST_COMBAT_CONFIG, Finding, damage_stat

from .errors import DiscoverError
from .ideas import _labelled
from .portfolio import Archetype, PortfolioEntry, PortfolioStage, _apply, _quick, _stage


@dataclass(frozen=True)
class MatrixOptions:
    ascendancies: tuple[str, ...] | None = None
    bloodline: str | None = None
    bloodline_points: int | None = None
    pinned_slots: tuple[str, ...] = ()
    core_items: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    kept_supports: tuple[str, ...] = ()
    variants: tuple[Archetype, ...] = ()
    variant_requirements: Mapping[str, tuple[Requirement, ...]] = field(
        default_factory=dict
    )
    finalists: int = 3
    include_in_finals: tuple[str, ...] = ()
    search: BuildSearchOptions | None = None
    workers: int = 1
    combat_config: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 1 <= self.finalists <= 5 or not 1 <= self.workers <= 8:
            raise DiscoverError("choose 1–5 finalists and 1–8 workers")
        if self.bloodline_points is not None and not 0 <= self.bloodline_points <= 8:
            raise DiscoverError("bloodline_points must be between 0 and 8")
        if not isinstance(self.combat_config, Mapping):
            raise DiscoverError("combat_config must map native option names to values")
        for key, value in HONEST_COMBAT_CONFIG.items():
            if key in self.combat_config and self.combat_config[key] != value:
                raise DiscoverError(
                    f"the common post-hit setting {key} must be {value}"
                )


@dataclass(kw_only=True)
class MatrixEntry(PortfolioEntry):
    class_name: str
    variant: str
    start_points: dict[str, int] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)


def _number(value: float) -> float | str:
    return value if math.isfinite(value) else str(value)


def _metrics(stage: PortfolioStage) -> dict[str, Any]:
    profile = stage.build.profile
    stat = damage_stat(profile["stats"])
    return {
        "fitness": _number(stage.fitness),
        "passes": stage.passes,
        "damageStat": stat,
        "conditions": {
            key: {
                "DPS": _number(values.get(stat, 0)),
                "TotalEHP": _number(values["TotalEHP"]),
            }
            for key, values in stage.conditions.items()
        },
        "points": profile["points"],
        "validation": {
            "errors": sum(f.weight == ERROR for f in stage.findings),
            "cautions": sum(f.weight == CAUTION for f in stage.findings),
            "findings": [
                asdict(f) for f in stage.findings if f.weight in (ERROR, CAUTION)
            ],
        },
        "goalShortfalls": stage.build.shortfalls,
        "goalShortfallsWithoutFlasks": stage.build.search.shortfalls_without_flasks,
    }


@dataclass(frozen=True)
class MatrixResult:
    winner: MatrixEntry
    candidates: tuple[MatrixEntry, ...]
    finalists: tuple[MatrixEntry, ...]
    core: Mapping[str, Any]

    def summary(self) -> dict[str, Any]:
        names = [e.archetype.name for e in self.finalists]
        return {
            "winner": names[0],
            "core": dict(self.core),
            "finalists": names,
            "ranking": "Passing builds first, then fitness on the shared post-hit basis with temporary flask-off requirement floors.",
            "candidates": [
                {
                    "name": e.archetype.name,
                    "class": e.class_name,
                    "ascendancy": e.archetype.ascendancy,
                    "bloodline": e.archetype.bloodline,
                    "variant": e.variant,
                    "startPoints": e.start_points,
                    **({"scout": _metrics(e.scout)} if e.scout else {}),
                    **(
                        {"final": {**_metrics(e.final), **e.details}} if e.final else {}
                    ),
                    **({"error": e.error} if e.error else {}),
                }
                for e in self.candidates
            ],
        }

    def export(self, directory: Path) -> dict[str, Any]:
        """결과 JSON과 모든 결선 빌드 코드를 새 디렉터리에 함께 저장한다."""
        directory = directory.resolve()
        directory.parent.mkdir(parents=True, exist_ok=True)
        summary = self.summary()
        filenames: dict[str, str] = {}
        with TemporaryDirectory(dir=directory.parent) as scratch:
            folder = Path(scratch) / "matrix"
            folder.mkdir()
            for rank, entry in enumerate(self.finalists, 1):
                assert entry.final is not None
                filename = "winner.txt" if rank == 1 else f"finalist-{rank}.txt"
                (folder / filename).write_text(entry.final.build.code, encoding="ascii")
                filenames[entry.archetype.name] = filename
            summary["codeFiles"] = filenames
            (folder / "summary.json").write_text(
                json.dumps(summary, ensure_ascii=False, allow_nan=False, indent=2)
                + "\n",
                encoding="utf-8",
            )
            folder.rename(directory)
        return {
            **summary,
            "summaryFile": str(directory / "summary.json"),
            "codeFiles": {
                name: str(directory / path) for name, path in filenames.items()
            },
        }


def _core_items(
    engine: Engine, options: MatrixOptions
) -> tuple[dict[str, Mapping[str, Any]], set[str]]:
    items: dict[str, Mapping[str, Any]] = {}
    inactive: set[str] = set()
    for slot in options.pinned_slots:
        if slot in options.core_items:
            continue
        state = engine.get_item(slot)
        item = state.get("item")
        if item and item.get("classRestriction"):
            raise DiscoverError(
                f"core slot {slot!r} requires class {item['classRestriction']}"
            )
        if item:
            items[slot] = {
                "raw": item["raw"],
                **({"variant": item["variant"]} if item.get("variant") else {}),
                **(
                    {"alt_variants": item["altVariants"]}
                    if item.get("altVariants")
                    else {}
                ),
            }
            if state["kind"] == "flask" and not state["flaskActive"]:
                inactive.add(slot)
        else:
            items[slot] = {"remove": True}
    items.update(options.core_items)
    return items, inactive


def _entries(
    engine: Engine, options: MatrixOptions, items: Mapping[str, Mapping[str, Any]]
) -> tuple[MatrixEntry, ...]:
    classes = engine.classes()
    owners = {
        a["name"]: c["name"]
        for c in classes["classes"]
        for a in c["ascendancies"]
        if a["name"] != "None"
    }
    selected = tuple(owners) if options.ascendancies is None else options.ascendancies
    if (
        not selected
        or len(set(selected)) != len(selected)
        or set(selected) - owners.keys()
    ):
        raise DiscoverError(f"choose distinct ascendancies from {list(owners)}")
    variants = options.variants or (Archetype("Core"),)
    if set(options.variant_requirements) - {v.name for v in variants}:
        raise DiscoverError("variant requirements name an unknown variant")
    if len({v.name.strip().casefold() for v in variants}) != len(variants) or any(
        not v.name.strip() for v in variants
    ):
        raise DiscoverError("matrix variants need distinct nonempty names")
    bloodlines = {
        v
        for b in classes["secondaryAscendancies"]
        for v in (b["name"], b["internalName"])
    }
    result = []
    for v in variants:
        bloodline = v.bloodline or options.bloodline
        if (
            bloodline
            and bloodline not in bloodlines
            or (v.ascendancy and v.ascendancy not in selected)
        ):
            raise DiscoverError(
                f"unknown or unselected ascendancy or bloodline in {v.name!r}"
            )
        if v.config or (
            v.bloodline and options.bloodline and v.bloodline != options.bloodline
        ):
            raise DiscoverError(
                f"variant {v.name!r} changes the common combat configuration or fixed bloodline"
            )
        if any(slot in items and items[slot] != spec for slot, spec in v.items.items()):
            raise DiscoverError(f"variant {v.name!r} replaces a fixed core slot")
        for asc in selected:
            if v.ascendancy and asc != v.ascendancy:
                continue
            label = f"{asc} / {v.name}" if options.variants else asc
            arch = replace(
                v,
                name=label,
                ascendancy=asc,
                bloodline=bloodline,
                items={**items, **v.items},
            )
            result.append(MatrixEntry(arch, class_name=owners[asc], variant=v.name))
    if not result:
        raise DiscoverError("no ascendancies match the matrix variants")
    return tuple(result)


def _promote(ready: list[MatrixEntry], options: MatrixOptions) -> list[MatrixEntry]:
    chosen: list[MatrixEntry] = []
    for name in options.include_in_finals:
        entry = next(
            (e for e in ready if name in (e.archetype.name, e.archetype.ascendancy)),
            None,
        )
        if entry is None:
            raise DiscoverError(f"required finalist {name!r} did not complete a scout")
        if entry not in chosen:
            chosen.append(entry)
    if len(chosen) > options.finalists:
        raise DiscoverError("more required candidates than finalist places")
    for entry in ready:
        if len(chosen) < options.finalists and not any(
            e.archetype.ascendancy == entry.archetype.ascendancy for e in chosen
        ):
            chosen.append(entry)
    for entry in ready:
        if len(chosen) < options.finalists and entry not in chosen:
            chosen.append(entry)
    return chosen


def sweep_ascendancies(
    engine: Engine,
    goal: Goal,
    options: MatrixOptions | None = None,
    progress: Callable[[str], None] | None = None,
) -> MatrixResult:
    """각 클래스의 시작점에서 후보를 탐색하고 결선 우승 빌드를 엔진에 남긴다."""
    options = options or MatrixOptions()
    start, original = engine.summary(), engine.save_xml()
    main = engine.evaluate([])["mainSkill"]["name"]
    items, inactive = _core_items(engine, options)
    search = options.search or BuildSearchOptions().with_power_search(
        start["level"], profile=engine.profile
    )
    kept = tuple(dict.fromkeys((*options.kept_supports, *sorted(search.supports.kept))))
    template = engine.core_template(kept, items)
    if options.combat_config:
        # 한 번 검증한 공통 전투 조건을 스카우트, 결선과 공유 코드에 그대로 전달한다.
        with engine.isolated_copy() as common:
            common.load_xml(template)
            common.set_config(options.combat_config)
            template = common.save_xml()
    entries = _entries(engine, options, items)
    expected = {a for e in entries for a in (e.archetype.name, e.archetype.ascendancy)}
    if set(options.include_in_finals) - expected:
        raise DiscoverError("include_in_finals names an unselected candidate")
    search = replace(
        search,
        honest=True,
        tree=replace(
            search.tree,
            locked=frozenset(),
            locked_sockets=frozenset(),
            # 빈 트리에서 전직을 다시 짜므로 예선(scout)이 찍은 노드가 결선에서 사용자 노드로 잠기지 않게 한다.
            preserved_passives=frozenset(),
            bloodline_points=options.bloodline_points
            if options.bloodline_points is not None
            else search.tree.bloodline_points,
        ),
        pinned_flasks=frozenset(),
        jewels=replace(search.jewels, locked=frozenset()),
        supports=replace(search.supports, kept=frozenset(kept)),
        skill_package=replace(search.skill_package, golems=True)
        if search.skill_package
        else None,
    )
    fail = (EngineCommandError, DiscoverError, SearchError)

    def candidate_goal(entry: MatrixEntry) -> Goal:
        requirements = options.variant_requirements.get(entry.variant, ())
        return (
            replace(goal, requirements=(*goal.requirements, *requirements))
            if requirements
            else goal
        )

    def measure(
        worker: Engine,
        entry: MatrixEntry,
        individual: Goal,
        budget: BuildSearchOptions,
        phase: str,
    ) -> PortfolioStage:
        stage = _stage(
            worker,
            entry,
            individual,
            budget,
            {},
            _labelled(progress, f"{phase} {entry.archetype.name}"),
        )
        skills = worker.get_skills()
        golem_limit = worker.evaluate(["ActiveGolemLimit"])["stats"].get(
            "ActiveGolemLimit", 0
        )
        if skills["activeGolems"] > golem_limit:
            raise DiscoverError(
                f"{skills['activeGolems']} active golems exceed the native limit of {golem_limit}"
            )
        _, missing = socket_space(worker.item_slots(), skills["groups"])
        if missing:
            stage = replace(
                stage,
                findings=[
                    *stage.findings,
                    Finding(
                        "socket-capacity",
                        ERROR,
                        f"socket groups need {missing} more linked sockets",
                    ),
                ],
            )
        return stage

    outer, inner = engine.parallel_copy_limits(options.workers)
    copy_limit = inner if options.workers > 1 else None

    def scout(entry: MatrixEntry) -> BuildSearchOptions | None:
        with engine.isolated_copy(workers=copy_limit) as worker:
            try:
                worker.load_xml(template, entry.archetype.name)
                selected = worker.set_class(
                    entry.class_name,
                    entry.archetype.ascendancy,
                    entry.archetype.bloodline,
                )
                entry.start_points = selected["points"]
                if any(
                    entry.start_points[k]
                    for k in ("used", "ascendancyUsed", "secondaryAscendancyUsed")
                ):
                    raise DiscoverError("the matrix core inherited an allocation")
                individual = candidate_goal(entry)
                full = _apply(worker, entry, search, individual)
                for slot in inactive:
                    worker.set_flask_active(slot, False)
                if worker.evaluate([])["mainSkill"]["name"] != main:
                    raise DiscoverError(
                        "the selected main skill is missing from the core"
                    )
                for s in worker.item_slots():
                    if s.get("item", {}).get("classRestriction"):
                        raise DiscoverError(
                            f"class-restricted core item in {s['name']}"
                        )
                cap = full.tree.bloodline_points
                if (
                    cap is not None
                    and worker.summary()["points"]["secondaryAscendancyUsed"] > cap
                ):
                    raise DiscoverError(
                        "variant exceeds the shared bloodline point budget"
                    )
                entry.scout = measure(worker, entry, individual, _quick(full), "scout")
                return replace(full, stack_stats={})
            except fail as error:
                entry.error = f"scout: {error}"
                return None

    def finish(entry: MatrixEntry, full: BuildSearchOptions) -> None:
        assert entry.scout is not None
        with engine.isolated_copy(workers=copy_limit) as worker:
            try:
                worker.import_code(entry.scout.build.code, entry.archetype.name)
                individual = candidate_goal(entry)
                stage = measure(worker, entry, individual, full, "final")
                profile = stage.build.profile
                checks = options.variant_requirements.get(entry.variant, ())
                final_stats = worker.evaluate(individual.stats)["stats"]
                missed = {
                    r.label: r.shortfall(final_stats)
                    for r in checks
                    if r.shortfall(final_stats)
                }
                if missed:
                    raise DiscoverError(
                        f"final build misses its variant requirements: {missed}"
                    )
                if worker.evaluate([])["mainSkill"]["name"] != main:
                    raise DiscoverError("the full search changed the main skill")
                stats = profile["stats"]
                entry.details = {
                    "stats": {
                        s: _number(stats.get(s, 0))
                        for s in (
                            "Life",
                            "LifeUnreserved",
                            "EnergyShield",
                            "FireResist",
                            "ColdResist",
                            "LightningResist",
                            "ChaosResist",
                            "ManaPerSecondCost",
                            "ManaRegenRecovery",
                            "ManaLeechGainRate",
                        )
                    },
                    "flasks": profile["flasks"],
                    "mainSkill": profile["mainSkill"],
                    "items": profile["items"],
                    "otherSkills": profile["otherSkills"],
                    "variantRequirementStats": {
                        k: _number(final_stats.get(k, 0))
                        for r in checks
                        for k in r.stats
                    },
                }
                entry.final = stage
            except fail as error:
                entry.error = f"final: {error}"

    with ThreadPoolExecutor(max_workers=outer) as pool:
        budgets = {
            e.archetype.name: b
            for e, b in zip(entries, pool.map(scout, entries), strict=True)
            if b is not None
        }
        ready = sorted(
            (e for e in entries if e.scout),
            key=lambda e: e.scout.rank if e.scout else (),
            reverse=True,
        )
        if not ready:
            raise DiscoverError(
                "no matrix scout completed: "
                + " | ".join(f"{e.archetype.name}: {e.error}" for e in entries)
            )
        selected = _promote(ready, options)
        futures = [pool.submit(finish, e, budgets[e.archetype.name]) for e in selected]
        for future in futures:
            future.result()
    finished = sorted(
        (e for e in selected if e.final),
        key=lambda e: e.final.rank if e.final else (),
        reverse=True,
    )
    if not finished or any(
        not any(n in (e.archetype.name, e.archetype.ascendancy) for e in finished)
        for n in options.include_in_finals
    ):
        raise DiscoverError(
            "required matrix finalists did not finish: "
            + " | ".join(f"{e.archetype.name}: {e.error}" for e in selected if e.error)
        )
    winner = finished[0]
    assert winner.final is not None
    try:
        engine.import_code(winner.final.build.code, winner.archetype.name)
    except BaseException:
        if not engine.closed:
            engine.load_xml(original, start["name"])
        raise
    return MatrixResult(
        winner,
        entries,
        tuple(finished),
        {
            "level": start["level"],
            "treeVersion": start["treeVersion"],
            "mainSkill": main,
            "keptSupports": list(kept),
            "combatConfig": dict(options.combat_config),
            "items": items,
            "bloodlinePointLimit": search.tree.bloodline_points,
            "ascendancyCount": len({e.archetype.ascendancy for e in entries}),
        },
    )
