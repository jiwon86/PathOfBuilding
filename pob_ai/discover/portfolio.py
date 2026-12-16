"""Compare build hypotheses from a common seed and develop the strongest scouts."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.search import (
    BuildSearchOptions,
    Goal,
    SearchError,
    combat_fitness,
    main_link_limit,
    main_support_target,
    refund_to_budget,
)
from pob_ai.validate import (
    honest_combat_config,
    Finding,
    describe,
    judge,
    passes,
    temporary_flask_slots,
)

from .errors import DiscoverError
from .ideas import (
    Idea,
    TrialBuild,
    _around,
    _avoided,
    _built,
    _check_against,
    _labelled,
    _put_in,
)


@dataclass(frozen=True)
class Archetype:
    name: str
    ascendancy: str | None = None
    bloodline: str | None = None
    items: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    skills: tuple[Mapping[str, Any], ...] = ()
    passives: tuple[str | int, ...] = ()
    config: Mapping[str, Any] = field(default_factory=dict)
    supports: tuple[str, ...] = ()
    stack_stats: Mapping[str, float] = field(default_factory=dict)

    @classmethod
    def from_spec(cls, spec: Mapping[str, Any]) -> Archetype:
        """탐색 도구가 반환한 빌드 가설을 실행 가능한 형태로 읽는다."""
        return cls(
            spec["name"],
            spec.get("ascendancy"),
            spec.get("bloodline"),
            spec.get("items", {}),
            tuple(spec.get("skills", ())),
            tuple(spec.get("passives", ())),
            spec.get("config", {}),
            tuple(spec.get("supports", ())),
            dict(spec.get("stack_stats", {})),
        )


@dataclass(frozen=True)
class PortfolioOptions:
    search: BuildSearchOptions | None = None
    finalists: int = 1

    def __post_init__(self) -> None:
        if self.finalists not in (1, 2):
            raise DiscoverError("choose one or two finalists")


@dataclass(frozen=True)
class PortfolioStage:
    build: TrialBuild
    fitness: float
    findings: list[Finding]

    @property
    def passes(self) -> bool:
        return passes(self.findings)

    @property
    def conditions(self) -> dict[str, dict[str, Any]]:
        """Measured stats in all four conditions, including builds with no active flask."""
        profile = self.build.profile
        circumstances = profile["circumstances"]
        return {
            "asConfigured": profile["stats"],
            "nothingAssumed": circumstances["nothingAssumed"],
            "afterBeingHit": circumstances["afterBeingHit"],
            "flasksNotInUse": circumstances.get("flasksNotInUse", profile["stats"]),
        }

    @property
    def rank(self) -> tuple[bool, float]:
        return self.passes, self.fitness


@dataclass
class PortfolioEntry:
    archetype: Archetype
    scout: PortfolioStage | None = None
    final: PortfolioStage | None = None
    error: str | None = None
    pinned_passives: frozenset[int] = frozenset()


@dataclass(frozen=True)
class PortfolioResult:
    winner: PortfolioEntry
    candidates: tuple[PortfolioEntry, ...]
    finalists: tuple[PortfolioEntry, ...]


def _quick(options: BuildSearchOptions) -> BuildSearchOptions:
    def cap(bases: int | None, maximum: int) -> int:
        return maximum if bases is None else min(bases, maximum)

    return replace(
        options,
        rounds=1,
        tree=replace(
            options.tree,
            horizon=min(options.tree.horizon, 3),
            refinements=min(options.tree.refinements, 1),
        ),
        supports=replace(options.supports, passes=min(options.supports.passes, 1)),
        gear=replace(options.gear, rounds=1, bases=cap(options.gear.bases, 1)),
        jewels=replace(options.jewels, rounds=1, bases=cap(options.jewels.bases, 2)),
        flasks=replace(options.flasks, rounds=1, bases=cap(options.flasks.bases, 1)),
        clusters=replace(options.clusters, top_k=1, max_sockets=1)
        if options.clusters
        else None,
    )


def _ascend(engine: Engine, archetype: Archetype, locked: frozenset[int]) -> None:
    if archetype.ascendancy is None and archetype.bloodline is None:
        return
    seed = engine.summary()
    name = seed["className"]
    ascendancy = archetype.ascendancy or seed["ascendClassName"]
    if archetype.ascendancy and ascendancy != "None":
        owners = [
            c["name"]
            for c in engine.classes()["classes"]
            if any(
                ascendancy in (a["name"], a["internalName"]) for a in c["ascendancies"]
            )
        ]
        if len(owners) != 1:
            raise DiscoverError(f"unknown or ambiguous ascendancy '{ascendancy}'")
        name = owners[0]
    changed = engine.set_class(
        name,
        ascendancy,
        archetype.bloodline or seed["secondaryAscendClassName"],
        connect=name != seed["className"],
    )
    if changed.get("mainSkillChanged") or locked.intersection(
        changed.get("deallocated", ())
    ):
        raise DiscoverError("changing class removes a pinned passive or the main skill")


def _link(
    engine: Engine, requested: tuple[str, ...], options: BuildSearchOptions
) -> None:
    if not requested:
        return
    catalogue = {g["name"]: g for g in engine.gems(support=True)}
    limit = main_link_limit(engine, options.supports.links)
    for name in requested:
        gem = catalogue.get(name)
        if (
            not gem
            or name in options.supports.excluded
            or gem["unsupported"]
            or gem["levelReq"] > engine.summary()["level"]
        ):
            raise DiscoverError(f"support '{name}' is unavailable for this hypothesis")
        linked = engine.get_skills(applied_supports=True)
        if name in linked["appliedSupports"]:
            continue
        index, slot = main_support_target(
            linked, equipment_links_skills=engine.profile.equipment_links_skills
        )
        gems = [] if slot else linked["groups"][index - 1]["gems"]
        if any(g["name"] == name and g["enabled"] for g in gems):
            continue
        position = len(gems) + 1
        if position > limit:
            replaceable = [
                i
                for i, g in enumerate(gems, 1)
                if i <= limit
                and g["support"]
                and g["name"] not in options.supports.kept
                and g["name"] not in requested
                and not options.supports.excluded_tags.intersection(
                    catalogue[g["name"]]["tags"]
                )
            ]
            if not replaceable:
                raise DiscoverError(
                    f"no unpinned main-skill link available for '{name}'"
                )
            position = replaceable[-1]
        engine.change_gem(
            index, position, name, quality=options.supports.quality, slot=slot
        )
    _verify_supports(engine, requested)


def _verify_supports(engine: Engine, requested: tuple[str, ...]) -> None:
    if not requested:
        return
    missing = set(requested) - set(
        engine.get_skills(applied_supports=True)["appliedSupports"]
    )
    if missing:
        raise DiscoverError(
            f"supports do not apply to the main skill: {sorted(missing)}"
        )


def _pin_node(
    engine: Engine,
    node: dict[str, Any],
    label: str,
    options: BuildSearchOptions,
    pins: set[int],
    protected: frozenset[int],
) -> None:
    node_id = node["id"]
    if options.tree.excluded.intersection((node_id, *node.get("path", ()))):
        raise DiscoverError(f"{label} needs an excluded node")
    if not node["allocated"] and (pins | protected).intersection(
        engine.allocate(node_id)["deallocated"]
    ):
        raise DiscoverError(f"{label} removes a pinned passive")
    pins.add(node_id)


def _apply(
    engine: Engine, entry: PortfolioEntry, options: BuildSearchOptions, goal: Goal
) -> BuildSearchOptions:
    options = options.for_profile(engine.profile)
    arch = entry.archetype
    idea = Idea(arch.name, arch.items, arch.skills)
    avoided = _avoided(options)
    _check_against(avoided, idea)
    if options.tree.locked_sockets.intersection(arch.items):
        raise DiscoverError("hypothesis replaces a pinned item slot")
    if any(
        g.get("name") in options.supports.excluded
        for group in arch.skills
        for g in group.get("gems", ())
    ):
        raise DiscoverError("hypothesis contains an excluded gem")
    held_pins = frozenset(
        s["nodeId"]
        for s in engine.item_slots()
        if s["kind"] == "jewel"
        and s["active"]
        and s["name"] in options.tree.locked_sockets
    )
    _ascend(engine, arch, options.tree.locked | held_pins)
    around = _around(options, idea)
    refilled = frozenset(
        slot
        for part, search in (("gear", around.gear), ("flasks", around.flasks))
        if part in around.parts
        for slot in search.slots
    )
    pins: set[int] = set()
    sockets = {
        s["nodeId"]: s["name"]
        for s in engine.item_slots()
        if s["kind"] == "jewel"
        and s["name"] in arch.items
        and not arch.items[s["name"]].get("remove")
    }
    for node_id, slot in sockets.items():
        # 주얼의 반경 효과가 활성화된 뒤에 변환된 키스톤 이름을 해석한다.
        node = next(
            (
                n
                for n in engine.nodes(types=["Socket"], paths=True)
                if n["id"] == node_id
            ),
            None,
        )
        if node is None or "pathDist" not in node:
            raise DiscoverError(f"jewel socket '{slot}' is unreachable")
        _pin_node(
            engine,
            node,
            f"jewel socket '{slot}'",
            around,
            pins,
            around.tree.locked | held_pins,
        )
        pins.update(node.get("path", ()))
    _put_in(engine, idea, refilled, avoided)
    _link(engine, arch.supports, around)
    if arch.config:
        engine.set_config(arch.config)
    for wanted in arch.passives:
        matches = [
            n
            for n in engine.nodes(types=["Keystone", "Notable"], paths=True)
            if wanted in (n["id"], n["name"]) and (n["allocated"] or "pathDist" in n)
        ]
        if len(matches) != 1:
            raise DiscoverError(
                f"expected one reachable keystone or notable for '{wanted}', found {len(matches)}"
            )
        _pin_node(
            engine,
            matches[0],
            f"passive '{wanted}'",
            around,
            pins,
            around.tree.locked | held_pins,
        )
    points = engine.summary()["points"]
    if points["used"] > points["available"]:
        protected = (
            pins
            | around.tree.locked
            | {
                s["nodeId"]
                for s in engine.item_slots()
                if s["kind"] == "jewel" and s["active"] and s.get("item")
            }
        )
        if "tree" not in around.parts or not refund_to_budget(
            engine,
            goal,
            protected,
            set(),
            points["used"],
            points["available"],
            preserve_passive_utility=around.tree.preserve_passive_utility,
            allow_unsupported=around.tree.allow_unsupported,
            preserved=around.tree.preserved_passives,
        ):
            raise DiscoverError("hypothesis exceeds the available passive points")
    if (
        points["ascendancyUsed"] > points["ascendancyAvailable"]
        or points["secondaryAscendancyUsed"] > points["secondaryAscendancyAvailable"]
    ):
        raise DiscoverError("hypothesis exceeds the available ascendancy points")
    entry.pinned_passives = frozenset(pins)
    return replace(
        around,
        stack_stats=arch.stack_stats,
        tree=replace(
            around.tree,
            locked=around.tree.locked | pins,
            search_bloodline=around.tree.search_bloodline and arch.bloodline is None,
        ),
        supports=replace(
            around.supports, kept=around.supports.kept.union(arch.supports)
        ),
    )


def _stage(
    engine: Engine,
    entry: PortfolioEntry,
    goal: Goal,
    options: BuildSearchOptions,
    seed_values: Mapping[str, Any],
    progress: Callable[[str], None] | None,
) -> PortfolioStage:
    build = _built(engine, goal, options, progress)
    _verify_supports(engine, entry.archetype.supports)
    # 가설별 체크박스가 점수를 부풀리지 않도록 같은 시드의 전투 설정으로 비교한다.
    original = {key: seed_values.get(key) for key in entry.archetype.config}
    config = original.copy()
    for key, value in honest_combat_config(engine.game).items():
        config[key] = seed_values.get(key, value)
    if any(
        r.skill_package and r.skill_package.sustained_full_dps is not None
        for r in build.search.rounds
    ):
        # 주 스킬과 토템의 설치 동작을 같은 전투 설정에서 재측정해 결선 순위에 반영한다.
        saved = engine.get_config()["values"]
        try:
            engine.set_config(config)
            fitness = combat_fitness(
                engine, goal, options.pinned_flasks, secondary_damage=True
            )
        finally:
            engine.set_config({k: saved.get(k) for k in config})
    else:
        off = dict.fromkeys(
            temporary_flask_slots(engine.item_slots(), options.pinned_flasks), False
        )
        cases = engine.what_if(
            [{"config": config}, {"config": config, "flasks": off}],
            stats=goal.stats,
            full_dps="FullDPS" in goal.stats,
        )["results"]
        active, inactive = (case["stats"] for case in cases)
        fitness = goal.objective(active) * min(
            goal.requirement_penalty(active), goal.requirement_penalty(inactive)
        )
    findings = build.findings
    if any(value != original[key] for key, value in entry.archetype.config.items()):
        try:
            engine.set_config(original)
            findings = judge(describe(engine))
        finally:
            engine.set_config(entry.archetype.config)
    return PortfolioStage(build, fitness, findings)


def run_portfolio(
    engine: Engine,
    archetypes: Sequence[Archetype],
    goal: Goal,
    options: PortfolioOptions | None = None,
    progress: Callable[[str], None] | None = None,
) -> PortfolioResult:
    """Scout every hypothesis from the loaded build; leave the best completed finalist in the engine."""
    options = options or PortfolioOptions()
    names = [a.name.strip().casefold() for a in archetypes]
    if not 2 <= len(names) <= 5 or not all(names) or len(set(names)) != len(names):
        raise DiscoverError(
            "a portfolio needs 2 to 5 hypotheses with distinct nonempty names"
        )
    seed = engine.summary()
    search = (
        replace(options.search, honest=True)
        if options.search
        else BuildSearchOptions(honest=True).with_power_search(
            seed["level"], profile=engine.profile
        )
    )
    if search.tree.preserved_passives is None:
        # 시드에 원래 있던 패시브만 1회 고정해 예선(scout)이 찍은 노드가 결선(final)에서 잠기지 않게 한다.
        seed_passives = frozenset(
            node["id"]
            for node in engine.nodes(allocated=True)
            if node["type"] not in ("ClassStart", "AscendClassStart")
        )
        search = replace(
            search, tree=replace(search.tree, preserved_passives=seed_passives)
        )
    original = engine.save_xml()
    seed_values = engine.get_config()["values"]
    entries = tuple(PortfolioEntry(arch) for arch in archetypes)
    ready: list[tuple[PortfolioEntry, str, BuildSearchOptions]] = []
    finished: list[tuple[PortfolioEntry, str]] = []
    failed_candidate = (EngineCommandError, SearchError, DiscoverError)
    try:
        for entry in entries:
            engine.load_xml(original, seed["name"])
            try:
                if seed["levelAutoMode"]:
                    engine.set_level(seed["level"])
                full = _apply(engine, entry, search, goal)
                entry.scout = _stage(
                    engine,
                    entry,
                    goal,
                    _quick(full),
                    seed_values,
                    _labelled(progress, f"scout {entry.archetype.name}"),
                )
                ready.append((entry, engine.save_xml(), full))
            except failed_candidate as error:
                entry.error = f"scout: {error}"
        ready.sort(
            key=lambda row: row[0].scout.rank if row[0].scout else (), reverse=True
        )
        for entry, xml, full in ready[: options.finalists]:
            engine.load_xml(xml, seed["name"])
            try:
                entry.final = _stage(
                    engine,
                    entry,
                    goal,
                    replace(full, stack_stats={}),
                    seed_values,
                    _labelled(progress, f"final {entry.archetype.name}"),
                )
                finished.append((entry, engine.save_xml()))
            except failed_candidate as error:
                entry.error = f"final: {error}"
        if not finished:
            reasons = " | ".join(
                f"{e.archetype.name}: {e.error}" for e in entries if e.error
            )
            raise DiscoverError(f"no hypothesis completed the portfolio: {reasons}")
        finished.sort(
            key=lambda row: row[0].final.rank if row[0].final else (), reverse=True
        )
        winner, xml = finished[0]
        engine.load_xml(xml, seed["name"])
        return PortfolioResult(winner, entries, tuple(e for e, _ in finished))
    except BaseException:
        if not engine.closed:
            engine.load_xml(original, seed["name"])
        raise
