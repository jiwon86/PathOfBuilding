"""Trying an idea as a whole build: the same search, from the same start, with the idea and without.

A one-slot swap judges an idea by what it does to a build made without it, and an idea usually
costs something first (resistances, attributes, room for what is reserved) and pays only once the
rest of the build has moved to it. Here the rest moves. ``search_build`` runs twice from the same
start, once as it is and once with the idea's items pinned and the skills it needs added, and the
two finished builds are judged alike (``pob_ai.validate``): their numbers, with nothing assumed as
well, what the rules find, and what each line of the idea's items is worth in the build made
around it, which says whether the idea is what the build stands on.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Mapping

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.search import BuildSearchOptions, BuildSearchResult, Goal, search_build
from pob_ai.validate import Finding, describe, judge, passes

from .errors import DiscoverError
from .reasons import LineWorth, line_worth

# The gem fields a socket group keeps when it is set again.
_GEM_FIELDS = ("name", "level", "quality", "enabled", "count")
# The rarities Path of Building gives uniques (relics are uniques in another frame).
_UNIQUE_RARITIES = ("UNIQUE", "RELIC")


@dataclass(frozen=True)
class Idea:
    """What a build is to be made around."""

    name: str
    #: Items it puts in, by slot, as ``Engine.equip`` takes them; the searches leave them there.
    items: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    #: Socket groups it adds after the build's own, as ``Engine.set_skills`` takes them: what turns
    #: its conditions on (a mark for a line against cursed enemies, say).
    skills: tuple[Mapping[str, Any], ...] = ()


@dataclass
class TrialBuild:
    """One of the two finished builds."""

    #: A share code for Path of Building's "Import from code".
    code: str
    #: Its description (``pob_ai.validate.describe``) and what the rules find in it.
    profile: dict[str, Any]
    findings: list[Finding]
    #: What the search did and what it ended at.
    search: BuildSearchResult

    @property
    def fitness(self) -> float:
        return self.search.fitness

    @property
    def shortfalls(self) -> dict[str, float]:
        return self.search.shortfalls

    @property
    def passes(self) -> bool:
        """Whether the rules find nothing that weighs as an error."""
        return passes(self.findings)


@dataclass
class IdeaTrial:
    """The build searched without the idea and the one searched with it."""

    idea: Idea
    without: TrialBuild
    with_idea: TrialBuild
    #: What each line of the idea's items is worth in the build made with them, by slot.
    lines: dict[str, list[LineWorth]] = field(default_factory=dict)
    #: Slots whose item's lines could not be measured, with why.
    unexplained: dict[str, str] = field(default_factory=dict)


def try_idea(
    engine: Engine,
    start: str,
    idea: Idea,
    goal: Goal,
    options: BuildSearchOptions,
    progress: Callable[[str], None] | None = None,
    alongside: Engine | None = None,
) -> IdeaTrial:
    """Search the build ``start`` (Path of Building XML) holds for ``goal`` twice: as it is, and
    with ``idea`` put in and left alone by the searches.

    With ``alongside``, the search without the idea runs on that engine at the same time. The
    engine is left holding the build made with the idea; when the trial fails, it holds ``start``.
    """
    if not idea.items and not idea.skills:
        raise DiscoverError(f"the idea '{idea.name}' puts in no item and adds no skill")
    avoided = _avoided(options)
    _check_against(avoided, idea)
    around = _around(options, idea)

    def as_it_is(on: Engine) -> TrialBuild:
        on.load_xml(start)
        return _built(on, goal, options, _labelled(progress, "without"))

    # What the searches with the idea fill again if putting it in empties it: only the item
    # searches that run.
    refilled = frozenset(
        slot
        for part, searched in (("gear", around.gear), ("flasks", around.flasks))
        if part in around.parts
        for slot in searched.slots
    )

    def made_around(on: Engine) -> TrialBuild:
        on.load_xml(start)
        _put_in(on, idea, refilled, avoided)
        return _built(on, goal, around, _labelled(progress, "with"))

    try:
        if alongside is None:
            without = as_it_is(engine)
            with_idea = made_around(engine)
        else:
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(as_it_is, alongside)
                with_idea = made_around(engine)
                without = pending.result()
        lines, unexplained = _lines(engine, with_idea.profile, idea)
    except BaseException:
        # Not half an idea: the build it started from.
        engine.load_xml(start)
        raise
    return IdeaTrial(idea, without, with_idea, lines, unexplained)


def _avoided(options: BuildSearchOptions) -> frozenset[str]:
    """The uniques the searches are told to keep out, by title in any case."""
    return frozenset(
        title.casefold()
        for titles in (
            options.gear.excluded_uniques,
            options.flasks.excluded_uniques,
            options.jewels.excluded_uniques,
        )
        for title in titles
    )


def _check_against(avoided: frozenset[str], idea: Idea) -> None:
    """Refuse an idea that names a unique the searches are told to keep out, before anything
    is searched; one given as item text is caught once it is in (``_put_in``)."""
    named = sorted(
        str(item["unique"])
        for item in idea.items.values()
        if "unique" in item and str(item["unique"]).casefold() in avoided
    )
    if named:
        raise DiscoverError(
            f"the idea '{idea.name}' puts in {named}, which the searches are told to avoid"
        )


def _around(options: BuildSearchOptions, idea: Idea) -> BuildSearchOptions:
    """The options with the idea's slots left out of every search that could change them."""
    pinned = frozenset(idea.items)
    return replace(
        options,
        gear=replace(
            options.gear,
            slots=tuple(slot for slot in options.gear.slots if slot not in pinned),
        ),
        flasks=replace(
            options.flasks,
            slots=tuple(slot for slot in options.flasks.slots if slot not in pinned),
        ),
        jewels=replace(options.jewels, locked=options.jewels.locked | pinned),
        tree=replace(options.tree, locked_sockets=options.tree.locked_sockets | pinned),
    )


def _put_in(
    engine: Engine, idea: Idea, refilled: frozenset[str], avoided: frozenset[str]
) -> None:
    """Equip the idea's items (a flask in use) and add its socket groups.

    An item that empties a slot no search fills again (the off hand under a two-handed weapon,
    when the off hand is pinned) or takes passives away (a cluster jewel's) is refused: the idea
    has to say what becomes of them. So is a unique the searches are told to avoid, however the
    idea gives it.
    """
    kinds = {slot["name"]: slot["kind"] for slot in engine.item_slots()}
    # The idea's slots still to be filled; one already filled and emptied again is lost.
    pending = set(idea.items)
    for slot, item in idea.items.items():
        if slot not in kinds:
            raise DiscoverError(f"the build has no item slot named '{slot}'")
        pending.discard(slot)
        equipped = engine.equip(slot, **item)
        held = equipped["item"]
        if (
            held["rarity"] in _UNIQUE_RARITIES
            and str(held["title"]).casefold() in avoided
        ):
            raise DiscoverError(
                f"the idea's item for {slot} is {held['title']}, which the searches are told "
                "to avoid"
            )
        emptied = sorted(set(equipped["displaced"]) - refilled - pending)
        if emptied or equipped["deallocated"]:
            raise DiscoverError(
                f"the idea's item for {slot} empties {emptied or 'no slot'} and takes away "
                f"{len(equipped['deallocated'])} passives that no search puts back"
            )
        if kinds[slot] == "flask":
            # A flask is judged in use, as the searches judge flasks.
            engine.set_flask_active(slot, True)
    if idea.skills:
        _add_skills(engine, idea.skills)


def _add_skills(engine: Engine, added: tuple[Mapping[str, Any], ...]) -> None:
    skills = engine.get_skills()
    main_group = skills["groups"][skills["mainSocketGroup"] - 1]
    if main_group.get("source"):
        raise DiscoverError(
            "the main skill comes from an item or a passive; groups cannot be added around it"
        )
    # Groups Path of Building makes itself from items and passives come back on their own.
    own = [group for group in skills["groups"] if not group.get("source")]
    main = own.index(main_group) + 1
    engine.set_skills([*(_group_spec(group) for group in own), *added], main)
    after = engine.get_skills()
    still = after["groups"][after["mainSocketGroup"] - 1]
    if [gem["name"] for gem in still["gems"]] != [
        gem["name"] for gem in main_group["gems"]
    ]:
        raise DiscoverError(
            "adding the idea's skills changed the main skill: "
            f"{[gem['name'] for gem in still['gems']]}"
        )


def _group_spec(group: Mapping[str, Any]) -> dict[str, Any]:
    """A socket group as ``Engine.get_skills`` describes it, as ``Engine.set_skills`` takes it."""
    spec: dict[str, Any] = {
        "gems": [
            {name: gem[name] for name in _GEM_FIELDS if gem.get(name) is not None}
            for gem in group["gems"]
        ],
        "enabled": group["enabled"],
        "includeInFullDPS": group["includeInFullDPS"],
        "mainActiveSkill": group["mainActiveSkill"],
    }
    for name in ("slot", "label"):
        if group.get(name):
            spec[name] = group[name]
    return spec


def _built(
    engine: Engine,
    goal: Goal,
    options: BuildSearchOptions,
    progress: Callable[[str], None] | None,
) -> TrialBuild:
    result = search_build(engine, goal, options, progress)
    profile = describe(engine)
    return TrialBuild(
        code=result.code, profile=profile, findings=judge(profile), search=result
    )


def _lines(
    engine: Engine, profile: Mapping[str, Any], idea: Idea
) -> tuple[dict[str, list[LineWorth]], dict[str, str]]:
    lines: dict[str, list[LineWorth]] = {}
    unexplained: dict[str, str] = {}
    for slot, item in idea.items.items():
        if "craft" in item:
            unexplained[slot] = "a composed item has no lines to take out"
            continue
        try:
            worth = line_worth(engine, profile, slot, item)
        except EngineCommandError as error:
            if error.code != "unsupported_modifier":
                raise
            unexplained[slot] = f"its lines cannot be read: {error.message}"
            continue
        if worth is None:
            unexplained[slot] = "the build has nothing to weigh with it"
        else:
            lines[slot] = worth
    return lines, unexplained


def _labelled(
    progress: Callable[[str], None] | None, label: str
) -> Callable[[str], None] | None:
    if progress is None:
        return None
    report = progress
    return lambda line: report(f"{label}: {line}")
