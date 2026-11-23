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
from typing import Any, Callable, Mapping, Sequence

from pob_ai.engine import Engine, blocking_warnings

from .errors import SearchError
from .gear import FLASK_SLOTS, GearSearchOptions, GearSearchResult, search_gear
from .goal import Goal
from .jewels import JewelSearchOptions, JewelSearchResult, search_jewels
from .supports import SupportSearchOptions, SupportSearchResult, search_supports
from .tree import TreeSearchOptions, TreeSearchResult, search_tree

# A round has to improve fitness by more than this share for another round to follow.
_WORTHWHILE_GAIN = 1e-3
# Path of Building's item type for the tinctures that go into flask slots.
_TINCTURE = "Tincture"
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
    the jewel the jewel search of the same round composed for empty sockets.
    """

    tree: TreeSearchOptions = TreeSearchOptions()
    gear: GearSearchOptions = GearSearchOptions()
    flasks: GearSearchOptions = GearSearchOptions(slots=FLASK_SLOTS, bases=4)
    jewels: JewelSearchOptions = JewelSearchOptions()
    supports: SupportSearchOptions = SupportSearchOptions()
    rounds: int = 2
    parts: tuple[str, ...] = PARTS


@dataclass(frozen=True)
class SearchRound:
    """What one round did; a part that was not searched is ``None``."""

    supports: SupportSearchResult | None
    gear: GearSearchResult | None
    tree: TreeSearchResult | None
    flasks: GearSearchResult | None = None
    jewels: JewelSearchResult | None = None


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


def search_build(
    engine: Engine,
    goal: Goal,
    options: BuildSearchOptions | None = None,
    progress: Callable[[str], None] | None = None,
) -> BuildSearchResult:
    """Choose supports, equipment, flasks, jewels and passives of the engine's build for ``goal``.

    ``progress`` is told, a line at a time, how the item and tree searches are getting on and
    what every search of every round achieved (those lines carry ``->``).
    """
    options = options or BuildSearchOptions()
    unknown = [part for part in options.parts if part not in PARTS]
    if unknown or not options.parts:
        raise SearchError(f"a build search runs some of {PARTS}; got {options.parts}")
    report = progress or (lambda line: None)
    fitness_before = fitness = goal.fitness(engine.evaluate(goal.stats)["stats"])
    rounds: list[SearchRound] = []
    for number in range(1, options.rounds + 1):
        before = fitness
        supports = gear = flasks = jewels = tree = None
        if "supports" in options.parts:
            supports = search_supports(engine, goal, options.supports)
            report(_line(number, "supports", supports.fitness_before, supports.fitness))
            fitness = supports.fitness
        if "gear" in options.parts:
            gear = search_gear(
                engine, goal, options.gear, _detail(report, number, "gear")
            )
            report(_line(number, "gear", gear.fitness_before, gear.fitness))
            fitness = gear.fitness
        if "flasks" in options.parts:
            flasks = search_gear(
                engine, goal, options.flasks, _detail(report, number, "flasks")
            )
            report(_line(number, "flasks", flasks.fitness_before, flasks.fitness))
            fitness = flasks.fitness
        tree_options = options.tree
        if "jewels" in options.parts:
            jewels = search_jewels(
                engine, goal, options.jewels, _detail(report, number, "jewels")
            )
            report(_line(number, "jewels", jewels.fitness_before, jewels.fitness))
            fitness = jewels.fitness
            tree_options = replace(tree_options, socket_jewel=jewels.socket_jewel)
        if "tree" in options.parts:
            tree = search_tree(
                engine, goal, tree_options, _detail(report, number, "tree")
            )
            report(_line(number, "tree", tree.fitness_before, tree.fitness))
            fitness = tree.fitness
        rounds.append(SearchRound(supports, gear, tree, flasks, jewels))
        # A round that took out what the caller ruled out may end below where it began and still
        # not be the last: the other parts have not seen what took the place of it.
        forced = any(
            part is not None and part.ruled_out
            for part in (supports, gear, flasks, jewels, tree)
        )
        if not forced and not fitness > before + abs(before) * _WORTHWHILE_GAIN:
            break

    evaluation = engine.evaluate(goal.stats)
    return BuildSearchResult(
        fitness_before=fitness_before,
        fitness=goal.fitness(evaluation["stats"]),
        rounds=rounds,
        code=engine.export_code(),
        shortfalls=goal.shortfalls(evaluation["stats"]),
        warnings=blocking_warnings(evaluation["warnings"]),
        unsupported=engine.diagnostics()["unsupported"],
        shortfalls_without_flasks=_resting_on_flasks(engine, goal, evaluation["stats"]),
    )


def _resting_on_flasks(
    engine: Engine, goal: Goal, stats: Mapping[str, Any]
) -> dict[str, float]:
    """The requirements met, or missed by less, only while the flasks are in use."""
    # Tinctures go into flask slots too, but they are no flasks: they stay as they are.
    ticked = [
        slot["name"]
        for slot in engine.item_slots()
        if slot["kind"] == "flask"
        and slot.get("flaskActive")
        and "item" in slot
        and slot["item"]["type"] != _TINCTURE
    ]
    if not ticked:
        return {}
    unticked = engine.what_if(
        [{"flasks": {slot: False for slot in ticked}}], stats=goal.stats
    )["results"][0]["stats"]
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
