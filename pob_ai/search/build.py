"""Searching a whole build: support gems, equipment, flasks, jewels and passive tree, each in the
light of the others.

What one part provides changes what the others are worth. Rares that cap the resistances free the
tree from doing so; a unique can make other passives the good ones; supports change what the skill
costs; a jewel makes a socket worth taking. So the searches run in rounds until a round no longer
improves the build.

The decisions a search does not make come as a :class:`BuildSeed`: class, ascendancy, level, the
skills and how they are used, and the situation the build is judged in.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from copy import deepcopy
from typing import Any, Callable, Mapping, Sequence, TypeVar

from pob_ai.engine import Engine, blocking_warnings
from pob_ai.games import POE1_PROFILE, GameProfile

from ._basis import (
    combat_configuration,
    combat_fitness,
    flask_scorer,
    flasks_off_stats,
    without_temporary_flasks,
)
from .errors import SearchError
from .budget import AcquisitionBudget, PriceSource, Purchase, check_prices
from .clusters import ClusterSearchOptions, ClusterSearchResult, search_clusters
from ._sockets import main_link_limit
from ._mageblood import search_mageblood
from .gear import (
    EQUIPMENT_SLOTS,
    FLASK_SLOTS,
    WICKERMAN_SLOTS,
    GearSearchOptions,
    GearSearchResult,
    search_gear,
)
from .goal import Goal
from .rares import RareQuality
from .jewels import JewelSearchOptions, JewelSearchResult, search_jewels
from .skills import (
    SkillPackageOptions,
    SkillPackageResult,
    package_is_sustainable,
    prepare_full_dps,
    search_skills,
    sustained_full_dps,
)
from .supports import SupportSearchOptions, SupportSearchResult, search_supports
from .tree import (
    TreeSearchOptions,
    TreeSearchResult,
    allocated_passive_ids,
    search_tree,
)

# A round has to improve fitness by more than this share for another round to follow.
_WORTHWHILE_GAIN = 1e-3
_Result = TypeVar("_Result")


class _FixedPoints:
    """한 번의 전체 탐색에서 빌드를 전혀 쓰지 않고 끝난 단계만 재사용한다."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.stable: dict[str, tuple[int, object, Any]] = {}

    def run(
        self,
        part: str,
        search: Callable[..., _Result],
        *args: Any,
        basis: object = None,
        **kwargs: Any,
    ) -> _Result:
        revision = self.engine.revision
        previous = self.stable.get(part)
        if self.engine.accelerated and previous and previous[:2] == (revision, basis):
            return deepcopy(previous[2])
        result = search(*args, **kwargs)
        if self.engine.accelerated and revision == self.engine.revision:
            self.stable[part] = (revision, basis, result)
        return result


#: The parts of a build a round searches, in the order it searches them. The jewels come before
#: the tree: they say what an empty socket is worth to it.
PARTS = ("supports", "gear", "flasks", "jewels", "tree")


@dataclass(frozen=True)
class BuildSeed:
    """Where a build starts.

    ``skills`` are socket groups as ``Engine.set_skills`` takes them; the first is the main skill.
    ``config`` and ``custom_mods`` go to ``Engine.set_config``. ``bloodline`` names a secondary
    ascendancy.
    """

    class_name: str
    ascendancy: str
    level: int
    skills: Sequence[Mapping[str, Any]]
    config: Mapping[str, Any] = field(default_factory=dict)
    custom_mods: str | None = None
    name: str = "pob_ai build"
    bloodline: str | None = None

    @classmethod
    def from_gems(
        cls,
        class_name: str,
        ascendancy: str,
        level: int,
        main: str,
        auxiliary: Sequence[str],
        profile: GameProfile,
    ) -> BuildSeed:
        """Group the main skill and auxiliary gems according to the game's socket rules."""
        groups: list[dict[str, Any]] = [{"gems": [{"name": main}]}]
        if profile.equipment_links_skills:
            groups[0]["slot"] = "Body Armour"
            if auxiliary:
                groups.append({"gems": [{"name": name} for name in auxiliary]})
        else:
            groups.extend({"gems": [{"name": name}]} for name in auxiliary)
        return cls(class_name, ascendancy, level, groups)

    def start(self, engine: Engine) -> None:
        """Replace the engine's build with an empty character set up as the seed says."""
        engine.new_build(self.name)
        engine.set_class(self.class_name, self.ascendancy, self.bloodline)
        engine.set_level(self.level)
        engine.set_skills(self.skills)
        if self.config or self.custom_mods is not None:
            engine.set_config(self.config, custom_mods=self.custom_mods)


@dataclass(frozen=True)
class BuildSearchOptions:
    """The options of the searches, which of them run, and how many rounds they get at most.

    ``flasks`` are the options of ``search_gear`` for the flask slots. The tree search is given
    the jewel the jewel search of the same round composed for empty sockets. `honest` scores
    post-hit combat with requirements assessed without temporary flasks. `pinned_flasks` retain
    their item and activation state. An optional skill package fills spare sockets after the
    passive phase. Later rounds must preserve the resources needed to sustain those skills.
    """

    tree: TreeSearchOptions = TreeSearchOptions()
    gear: GearSearchOptions = GearSearchOptions()
    flasks: GearSearchOptions = GearSearchOptions(slots=FLASK_SLOTS, bases=4)
    jewels: JewelSearchOptions = JewelSearchOptions()
    supports: SupportSearchOptions = SupportSearchOptions()
    rounds: int = 2
    parts: tuple[str, ...] = PARTS
    honest: bool = False
    pinned_flasks: frozenset[str] = frozenset()
    skip_unmeasurable_flasks: bool = False
    skill_package: SkillPackageOptions | None = None
    clusters: ClusterSearchOptions | None = None
    endgame: bool = False
    stack_stats: Mapping[str, float] = field(default_factory=dict)
    prices: PriceSource | None = None
    max_divines: float | None = None
    max_item_divines: float | None = None

    def __post_init__(self) -> None:
        check_prices(self.prices, self.max_divines, self.max_item_divines)

    def for_profile(self, profile: GameProfile) -> BuildSearchOptions:
        """Resolve legacy preset slots against the game before a search pins or prices them."""
        if profile.game == "poe1":
            return self
        gear_slots = self.gear.slots
        pinned = self.pinned_flasks | self.tree.locked_sockets
        if set(EQUIPMENT_SLOTS).difference(pinned).issubset(gear_slots):
            gear_slots = tuple(s for s in gear_slots if s not in WICKERMAN_SLOTS)
        flask_slots = self.flasks.slots
        if (
            flask_slots == tuple(s for s in FLASK_SLOTS if s not in self.pinned_flasks)
            or flask_slots == FLASK_SLOTS
        ):
            flask_slots = tuple(
                s
                for s in (*profile.flask_slots, *profile.charm_slots)
                if s not in self.pinned_flasks
            )
        return replace(
            self,
            gear=replace(self.gear, slots=gear_slots),
            flasks=replace(self.flasks, slots=flask_slots),
            tree=replace(
                self.tree,
                search_bloodline=self.tree.search_bloodline and profile.has_bloodline,
            ),
            clusters=self.clusters if profile.has_clusters else None,
        )

    def with_power_search(
        self,
        level: int,
        *,
        anoint: bool = True,
        weapon_pairs: bool = True,
        bench: bool = True,
        eldritch: bool = True,
        skill_package: bool = True,
        clusters: bool = True,
        endgame: bool = False,
        profile: GameProfile = POE1_PROFILE,
    ) -> BuildSearchOptions:
        """Enable character-level equipment crafting and standalone skill selection."""

        def crafting(quality: RareQuality | None) -> RareQuality | None:
            if endgame and quality:
                return replace(
                    quality,
                    tier=1,
                    roll=1.0,
                    item_level=86,
                    bench=bench,
                    eldritch=eldritch,
                )
            return quality

        quality = crafting(self.gear.rares)
        gear = replace(
            self.gear,
            slots=(
                *EQUIPMENT_SLOTS,
                *(
                    s
                    for s in profile.extra_equipment_slots
                    if s not in self.tree.locked_sockets
                ),
            )
            if self.gear.slots == EQUIPMENT_SLOTS
            else self.gear.slots,
            anoint=anoint,
            weapon_pairs=weapon_pairs,
            scaling_bases=self.gear.scaling_bases or endgame,
            all_variants=self.gear.all_variants or endgame,
            rares=replace(
                quality, bench=bench, eldritch=eldritch and (endgame or level >= 75)
            )
            if quality
            else None,
        )
        return replace(
            self,
            gear=gear,
            endgame=endgame,
            tree=replace(self.tree, search_bloodline=True) if endgame else self.tree,
            supports=replace(self.supports, exceptional=True)
            if endgame
            else self.supports,
            jewels=replace(
                self.jewels,
                all_variants=True,
                tree_jewels=True,
                rares=crafting(self.jewels.rares),
            )
            if endgame
            else self.jewels,
            flasks=replace(
                self.flasks,
                rares=crafting(self.flasks.rares),
            )
            if endgame
            else self.flasks,
            clusters=ClusterSearchOptions(
                item_level=quality.item_level if quality else (86 if endgame else 84),
                node_counts=(8, 12) if endgame else (8,),
            )
            if clusters
            else None,
            skill_package=SkillPackageOptions(
                self.supports.excluded, secondary_damage=endgame
            )
            if skill_package
            else None,
        ).for_profile(profile)


@dataclass(frozen=True)
class SearchRound:
    """What one round did; a part that was not searched is ``None``."""

    supports: SupportSearchResult | None
    gear: GearSearchResult | None
    tree: TreeSearchResult | None
    flasks: GearSearchResult | None = None
    jewels: JewelSearchResult | None = None
    skill_package: SkillPackageResult | None = None
    clusters: ClusterSearchResult | None = None


@dataclass
class BuildSearchResult:
    """What ``search_build`` made of the build the engine holds."""

    fitness_before: float
    fitness: float
    rounds: list[SearchRound]
    #: The final build as a share code for Path of Building's "Import from code".
    code: str
    #: Requirements of the goal the final build misses, by stat.
    shortfalls: dict[str, float]
    #: PoB's warnings that say the build cannot be played as calculated.
    warnings: list[str]
    #: What PoB left out of the calculation because it cannot model it (``Engine.diagnostics``).
    unsupported: dict[str, Any]
    #: Requirements the build meets, or misses by less, only while its flasks are in use: by how
    #: much each is missed with the in-use box of every flask unticked. Flasks count as up all the
    #: time, as Path of Building counts them; this is what rests on that. Tinctures, which go into
    #: flask slots too, stay as they are.
    shortfalls_without_flasks: dict[str, float] = field(default_factory=dict)
    honest: bool = False
    spent_divines: float | None = None
    purchases: list[Purchase] = field(default_factory=list)


def search_build(
    engine: Engine,
    goal: Goal,
    options: BuildSearchOptions | None = None,
    progress: Callable[[str], None] | None = None,
    *,
    existing_items_owned: bool = False,
) -> BuildSearchResult:
    """Choose supports, equipment, flasks, jewels and passives of the engine's build for ``goal``.

    ``progress`` is told, a line at a time, how the item and tree searches are getting on and
    what every search of every round achieved (those lines carry ``->``).
    """
    options = (options or BuildSearchOptions()).for_profile(engine.profile)
    if options.prices is not None:
        market = AcquisitionBudget(
            engine,
            options.prices,
            options.max_divines,
            options.max_item_divines,
            owned=existing_items_owned,
        )
        options = replace(
            options,
            gear=replace(options.gear, market=market),
            flasks=replace(options.flasks, market=market),
            jewels=replace(options.jewels, market=market),
            supports=replace(options.supports, market=market),
            tree=replace(options.tree, market=market),
            skill_package=replace(options.skill_package, market=market)
            if options.skill_package
            else None,
        )
        original, name = engine.save_xml(), engine.summary()["name"]
        try:
            result = _run_search(engine, goal, options, progress)
            result.spent_divines, result.purchases = market.receipt()
            return result
        except BaseException:
            if not engine.closed:
                engine.load_xml(original, name)
            raise
    return _run_search(engine, goal, options, progress)


def _run_search(
    engine: Engine,
    goal: Goal,
    options: BuildSearchOptions,
    progress: Callable[[str], None] | None,
) -> BuildSearchResult:
    unknown = [part for part in options.parts if part not in PARTS]
    if unknown or not options.parts:
        raise SearchError(f"a build search runs some of {PARTS}; got {options.parts}")
    report = progress or (lambda line: None)
    if options.tree.preserved_passives is None:
        # 보존 대상은 호출자가 준 빌드의 패시브뿐이다. 한 번 정해 모든 라운드에 넘겨야 다음
        # 라운드의 트리 탐색이 앞 라운드가 찍은 노드를 사용자 노드로 보고 잠그지 않는다.
        options = replace(
            options,
            tree=replace(
                options.tree, preserved_passives=allocated_passive_ids(engine)
            ),
        )
    rounds: list[SearchRound] = []
    fixed_points = _FixedPoints(engine)
    secondary = bool(
        options.skill_package
        and options.skill_package.secondary_damage
        and "FullDPS" in goal.maximize
    )
    if secondary:
        prepare_full_dps(engine)
    retain_skills = secondary and bool(sustained_full_dps(engine))
    before_low_life = None
    with combat_configuration(engine, options.honest):
        fitness_before = fitness = combat_fitness(
            engine,
            goal,
            options.pinned_flasks,
            honest=options.honest,
            secondary_damage=secondary,
        )
        for number in range(1, options.rounds + 1):
            before = fitness
            checkpoint = (
                (engine.save_xml(), engine.summary()["name"]) if retain_skills else None
            )
            guide = goal.guided_by(options.stack_stats) if number == 1 else goal
            step = _search_round(
                engine,
                guide,
                options,
                number,
                report,
                fixed_points if guide is goal else _FixedPoints(engine),
            )
            if checkpoint:
                with without_temporary_flasks(
                    engine, options.pinned_flasks, options.honest
                ):
                    sustainable = package_is_sustainable(
                        engine, goal, before_low_life, secondary_damage=secondary
                    )
                if not sustainable:
                    engine.load_xml(*checkpoint)
                    report(
                        f"round {number}: retained the previous round to sustain its auxiliary skills"
                    )
                    break
            rounds.append(step)
            retain_skills = retain_skills or bool(
                step.skill_package and step.skill_package.moves
            )
            if before_low_life is None and step.skill_package:
                before_low_life = step.skill_package.before_low_life
            parts = [
                part
                for part in (
                    step.supports,
                    step.gear,
                    step.flasks,
                    step.jewels,
                    step.tree,
                )
                if part is not None
            ]
            fitness = (
                combat_fitness(
                    engine,
                    goal,
                    options.pinned_flasks,
                    honest=options.honest,
                    secondary_damage=secondary,
                )
                if options.honest or secondary or guide is not goal
                else step.skill_package.fitness
                if step.skill_package is not None
                else step.clusters.fitness
                if step.clusters is not None
                else parts[-1].fitness
            )
            # 제외 항목을 제거했으면 다른 파츠가 바뀐 장비와 젬을 볼 기회를 한 번 더 준다.
            if (
                guide is goal
                and not any(part.ruled_out for part in parts)
                and not fitness > before + abs(before) * _WORTHWHILE_GAIN
            ):
                break

    evaluation = engine.evaluate(goal.stats)
    return BuildSearchResult(
        fitness_before=fitness_before,
        fitness=fitness
        if options.honest or secondary
        else goal.fitness(evaluation["stats"]),
        rounds=rounds,
        code=engine.export_code(),
        shortfalls=goal.shortfalls(evaluation["stats"]),
        warnings=blocking_warnings(evaluation["warnings"]),
        unsupported=engine.diagnostics()["unsupported"],
        shortfalls_without_flasks=_resting_on_flasks(engine, goal, evaluation["stats"]),
        honest=options.honest,
    )


def _search_round(
    engine: Engine,
    goal: Goal,
    options: BuildSearchOptions,
    number: int,
    report: Callable[[str], None],
    fixed_points: _FixedPoints,
) -> SearchRound:
    supports = gear = flasks = jewels = tree = None
    skills = None
    clusters = None
    parts = set(options.parts)
    fix_penalty = options.honest and "flasks" in parts and bool(goal.requirements)
    scorer = None
    with without_temporary_flasks(
        engine,
        options.pinned_flasks,
        fix_penalty or (options.honest and bool(parts & {"supports", "gear"})),
    ):
        if "supports" in parts:
            links = options.supports
            if options.skill_package is not None:
                links = replace(links, links=main_link_limit(engine, links.links))
            supports = fixed_points.run(
                "supports", search_supports, engine, goal, links, basis=links
            )
            report(_line(number, "supports", supports.fitness_before, supports.fitness))
        if "gear" in parts:
            gear = fixed_points.run(
                "gear",
                search_gear,
                engine,
                goal,
                replace(
                    options.gear,
                    kept_supports=options.gear.kept_supports | options.supports.kept,
                    excluded_passives=options.gear.excluded_passives
                    | options.tree.excluded,
                ),
                _detail(report, number, "gear"),
            )
            report(_line(number, "gear", gear.fitness_before, gear.fitness))
        if fix_penalty:
            scorer = flask_scorer(goal, engine.evaluate(goal.stats)["stats"])

    if "flasks" in parts:
        available = tuple(
            slot for slot in options.flasks.slots if slot not in options.pinned_flasks
        )
        if available and (options.skip_unmeasurable_flasks or options.endgame):
            supported = {
                s["name"]
                for s in engine.item_slots()
                if s.get("flaskReplacementSupported")
                or (s["kind"] == "charm" and s["active"])
            }
            available = tuple(slot for slot in available if slot in supported)
        flasks = fixed_points.run(
            "flasks",
            search_gear,
            engine,
            goal,
            replace(options.flasks, slots=available),
            _detail(report, number, "flasks"),
            score=scorer,
            basis=scorer,
        )
        report(_line(number, "flasks", flasks.fitness_before, flasks.fitness))
        if options.endgame and engine.profile.has_mageblood:
            package = search_mageblood(
                engine,
                goal,
                replace(
                    options.gear,
                    slots=options.gear.slots if gear else (),
                    kept_supports=options.gear.kept_supports | options.supports.kept,
                ),
                options.flasks,
                options.pinned_flasks,
            )
            if package:
                if gear and package.belt:
                    gear.moves.append(package.belt)
                    gear.fitness = package.fitness
                flasks.moves.extend(package.flasks)
                flasks.fitness = package.fitness
                report(_line(number, "Mageblood", package.before, package.fitness))
    with without_temporary_flasks(
        engine,
        options.pinned_flasks,
        options.honest
        and (bool(parts & {"jewels", "tree"}) or options.skill_package is not None),
    ):
        tree_options = options.tree
        if "jewels" in parts:
            jewels = fixed_points.run(
                "jewels",
                search_jewels,
                engine,
                goal,
                replace(
                    options.jewels,
                    locked=options.jewels.locked | tree_options.locked_sockets,
                )
                if options.jewels.tree_jewels
                else options.jewels,
                _detail(report, number, "jewels"),
            )
            report(_line(number, "jewels", jewels.fitness_before, jewels.fitness))
            tree_options = replace(tree_options, socket_jewel=jewels.socket_jewel)
        if "tree" in parts:
            tree = fixed_points.run(
                "tree",
                search_tree,
                engine,
                goal,
                tree_options,
                _detail(report, number, "tree"),
                basis=tree_options,
            )
            report(_line(number, "tree", tree.fitness_before, tree.fitness))
            if options.clusters is not None:
                cluster_options = options.clusters
                if options.jewels.slots is not None:
                    allowed = (
                        options.jewels.slots
                        if cluster_options.slots is None
                        else options.jewels.slots & cluster_options.slots
                    )
                    cluster_options = replace(cluster_options, slots=allowed)
                clusters = fixed_points.run(
                    "clusters",
                    search_clusters,
                    engine,
                    goal,
                    cluster_options,
                    basis=tree_options,
                    honest=False,
                    tree=replace(
                        tree_options,
                        locked_sockets=tree_options.locked_sockets
                        | options.jewels.locked,
                    ),
                )
                for jewel in clusters.moves:
                    allocation = ", ".join(jewel.notables) or (
                        f"{jewel.small_passives} small passives allocated on a {jewel.craft['cluster']['nodes']}-passive jewel"
                    )
                    report(
                        f"round {number}: cluster {jewel.slot}, {allocation}, fitness {jewel.fitness:.4g}"
                    )
        if options.skill_package is not None:
            skills = fixed_points.run(
                "skills", search_skills, engine, goal, options.skill_package
            )
            for skill in skills.moves:
                report(
                    f"round {number}: skills   {skill.name} ({skill.slot}), fitness {skill.fitness:.4g}"
                )
    return SearchRound(supports, gear, tree, flasks, jewels, skills, clusters)


def _resting_on_flasks(
    engine: Engine, goal: Goal, stats: Mapping[str, Any]
) -> dict[str, float]:
    """The requirements met, or missed by less, only while the flasks are in use."""
    unticked = flasks_off_stats(engine, goal, stats)
    with_flasks = goal.shortfalls(stats)
    return {
        label: missed
        for label, missed in goal.shortfalls(unticked).items()
        if missed > with_flasks.get(label, 0.0)
    }


def _detail(
    report: Callable[[str], None], round_number: int, part: str
) -> Callable[[str], None]:
    """A progress callback for one search that says which round and part a line is about."""
    return lambda line: report(f"round {round_number}: {part:8s} {line}")


def _line(round_number: int, part: str, before: float, after: float) -> str:
    return f"round {round_number}: {part:8s} fitness {before:.4g} -> {after:.4g}"
