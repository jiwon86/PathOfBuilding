"""Searching the item slots: which item to put in each slot, equipment, flasks and jewels alike.

Slot by slot, the search compares every unique PoB knows for the slot and the best items it can
compose for it (rares, and magic flasks), and puts the winner in if the build gets better. It goes
round the slots until none changes, because what one slot provides (resistances, attributes) changes
what the others are worth.

How an item counts depends on its slot. A flask counts while it is in use, so a flask is judged and
put in as in use. A jewel counts in a socket the build has allocated, so only those sockets are
searched; an empty socket is for the tree search to take (``jewels.py``). Jewels that rewrite the
tree around their socket cannot be judged by a what-if and are not considered.

A change is re-read from the real build. It is undone if it empties a slot outside the search, adds
a warning, or fails to improve the build as predicted. The search then checks the next candidate.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pob_ai.engine import Engine, EngineCommandError

from .errors import SearchError
from .goal import Goal
from .rares import RareQuality, best_bases, compose_rare
from .warnings import introduced

# Armour and jewellery first: they are where resistances and attributes come from. A weapon chosen
# before those are settled is chosen for its resistances and then hard to give up.
EQUIPMENT_SLOTS = (
    "Helmet",
    "Body Armour",
    "Gloves",
    "Boots",
    "Belt",
    "Amulet",
    "Ring 1",
    "Ring 2",
    "Weapon 1",
    "Weapon 2",
)
FLASK_SLOTS = ("Flask 1", "Flask 2", "Flask 3", "Flask 4", "Flask 5")
# Kinds of slot an item only counts in while the build allocates the socket or has the item that
# carries it.
_SOCKET_KINDS = ("jewel", "abyssal")
_MIN_RELATIVE_GAIN = 1e-9
# The rarities PoB gives uniques (relics are uniques in another frame).
_UNIQUE_RARITIES = ("UNIQUE", "RELIC")


@dataclass(frozen=True)
class GearSearchOptions:
    """What ``search_gear`` may put where.

    ``slots`` may be equipment, flask, jewel and abyssal slots; a socket among them has to count in
    the build (allocated, or on an item the build wears). ``rares`` states how good the items are
    that it may compose (``None`` for none): rares, and magic flasks for a flask slot. ``uniques``
    says whether PoB's uniques are considered. Uniques with lines PoB cannot model are left out
    unless ``allow_unsupported`` is set: their calculated value leaves those lines out, for better
    or worse. ``bases`` is the number of item bases per slot an item is composed on (``None`` for
    all of them), ``rounds`` how often the search goes round the slots at most. Bases of the
    ``excluded_base_subtypes`` are not used: talismans only drop corrupted and cannot be crafted
    like other items. ``excluded_uniques`` are titles the caller has ruled out: they are not
    equipped, and taken off where a searched slot holds one.
    """

    slots: tuple[str, ...] = EQUIPMENT_SLOTS
    rares: RareQuality | None = field(default_factory=RareQuality)
    uniques: bool = True
    allow_unsupported: bool = False
    bases: int | None = 2
    rounds: int = 3
    excluded_base_subtypes: frozenset[str] = frozenset({"Talisman"})
    excluded_uniques: frozenset[str] = frozenset()
    #: Items to try in every slot besides the uniques and the composed ones, as ``Engine.equip``
    #: takes them: the jewel search composes its rares once and tries them in every socket.
    candidates: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True)
class GearMove:
    """An item the search equipped: ``item`` is the spec ``Engine.equip`` took for it."""

    slot: str
    name: str
    item: dict[str, Any]
    fitness: float


@dataclass(frozen=True)
class RejectedItem:
    """An item that looked best but was taken off again, and why."""

    slot: str
    name: str
    reason: str


@dataclass
class GearSearchResult:
    """What ``search_gear`` did to the build the engine holds."""

    fitness_before: float
    fitness: float = 0.0
    moves: list[GearMove] = field(default_factory=list)
    shortfalls: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    #: Uniques left out because PoB cannot model all of their lines.
    skipped_unsupported: list[str] = field(default_factory=list)
    rejected: list[RejectedItem] = field(default_factory=list)
    #: Uniques the build wore that the caller ruled out, and that were taken off: ``(slot, title)``.
    ruled_out: list[tuple[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class _Candidate:
    name: str
    item: dict[str, Any]
    fitness: float


def craft_name(craft: Mapping[str, Any]) -> str:
    """How a composed item is named in results: its base and the ids of its affixes."""
    affixes = [
        entry["mod"]
        for entry in [*craft.get("prefixes", ()), *craft.get("suffixes", ())]
    ]
    return f"{craft['base']} ({', '.join(affixes)})" if affixes else craft["base"]


def search_gear(
    engine: Engine,
    goal: Goal,
    options: GearSearchOptions | None = None,
    progress: Callable[[str], None] | None = None,
) -> GearSearchResult:
    """Choose the items of the slots ``options`` names for ``goal``; the tree, the skills and the
    other slots stay as they are. Every flask the search puts in is in use.

    ``progress`` is told about every item that is equipped.
    """
    return _GearSearch(engine, goal, options or GearSearchOptions(), progress).run()


class _GearSearch:
    def __init__(
        self,
        engine: Engine,
        goal: Goal,
        options: GearSearchOptions,
        progress: Callable[[str], None] | None = None,
    ) -> None:
        self.engine = engine
        self.goal = goal
        self.options = options
        self.progress = progress
        summary = engine.summary()
        self.level: int = summary["level"]
        self.name: str = summary["name"]
        evaluation = engine.evaluate(goal.stats)
        self.fitness = goal.fitness(evaluation["stats"])
        self.warnings: list[str] = evaluation["warnings"]
        self.result = GearSearchResult(fitness_before=self.fitness)
        self.rejected: set[tuple[str, str]] = set()
        self.skipped: set[str] = set()
        self.kinds = {slot["name"]: slot["kind"] for slot in engine.item_slots()}

    def run(self) -> GearSearchResult:
        slots = {slot["name"]: slot for slot in self.engine.item_slots()}
        unknown = [slot for slot in self.options.slots if slot not in slots]
        if unknown:
            raise SearchError(f"the build has no item slots named {unknown}")
        idle = [
            name
            for name in self.options.slots
            if slots[name]["kind"] in _SOCKET_KINDS and not slots[name]["active"]
        ]
        if idle:
            raise SearchError(
                "a jewel in these sockets would count for nothing: the build does not allocate "
                f"them, or wears no item that has them: {idle}"
            )
        before = self.engine.save_xml()
        try:
            self._take_off_excluded()
            for _ in range(self.options.rounds):
                changed = False
                for slot in self.options.slots:
                    for candidate in self._ranked_for(slot):
                        if not self._improves(candidate.fitness):
                            break
                        if self._commit(slot, candidate):
                            changed = True
                            break
                if not changed:
                    break
            return self._finish()
        except (EngineCommandError, SearchError):
            self.engine.load_xml(before, self.name)
            raise

    def _improves(self, fitness: float) -> bool:
        return fitness > self.fitness + abs(self.fitness) * _MIN_RELATIVE_GAIN

    def _take_off_excluded(self) -> None:
        """Empty the searched slots that hold a unique the caller ruled out."""
        worn = {slot["name"]: slot.get("item") for slot in self.engine.item_slots()}
        for slot in self.options.slots:
            item = worn[slot]
            if (
                item is not None
                and item["rarity"] in _UNIQUE_RARITIES
                and item["title"] in self.options.excluded_uniques
            ):
                self.engine.unequip(slot)
                self.result.ruled_out.append((slot, item["title"]))
        if self.result.ruled_out:
            evaluation = self.engine.evaluate(self.goal.stats)
            self.fitness = self.goal.fitness(evaluation["stats"])
            self.warnings = evaluation["warnings"]

    # ------------------------------------------------------------------------------------------
    # Candidates
    # ------------------------------------------------------------------------------------------

    def _ranked_for(self, slot: str) -> list[_Candidate]:
        try:
            candidates = [*self._uniques(slot), *self._rares(slot), *self._given(slot)]
        except EngineCommandError as error:
            if error.code != "unsupported_what_if":
                raise
            # Mageblood: the engine cannot judge a flask stood in for one the build holds.
            raise SearchError(
                f"the {slot} slot cannot be searched: {error.message}"
            ) from error
        candidates = [c for c in candidates if (slot, c.name) not in self.rejected]
        # Ties go to the name that sorts first so that a search is repeatable.
        return sorted(candidates, key=lambda c: (-c.fitness, c.name))

    def _around(self, slot: str) -> dict[str, Any]:
        """What every what-if for the slot also says: a flask only counts while it is in use."""
        return {"flasks": {slot: True}} if self.kinds[slot] == "flask" else {}

    def _uniques(self, slot: str) -> list[_Candidate]:
        if not self.options.uniques:
            return []
        titles = []
        for unique in self.engine.uniques(slot=slot):
            if unique["levelReq"] > self.level:
                continue
            if unique["title"] in self.options.excluded_uniques:
                continue
            if unique.get("changesPassiveTree"):
                # A timeless jewel or one like Intuitive Leap: no what-if can judge it.
                continue
            if unique["type"] == "Tincture":
                # It goes into a flask slot, but what it costs (the mana it burns, its cooldown)
                # is in the numbers only as far as the configuration says it has burned.
                continue
            if unique["unsupportedLines"] and not self.options.allow_unsupported:
                self.skipped.add(unique["title"])
                continue
            titles.append(unique["title"])
        # A title can stand for several base items; the engine equips the one it lists under it.
        titles = sorted(set(titles))
        if not titles:
            return []
        around = self._around(slot)
        answer = self.engine.what_if(
            [{**around, "item": {"slot": slot, "unique": title}} for title in titles],
            stats=self.goal.stats,
        )
        return [
            _Candidate(title, {"unique": title}, self.goal.fitness(outcome["stats"]))
            for title, outcome in zip(titles, answer["results"])
        ]

    def _rares(self, slot: str) -> list[_Candidate]:
        quality = self.options.rares
        if quality is None:
            return []
        candidates = []
        around = self._around(slot)
        bases = best_bases(
            self.engine,
            self.goal,
            slot,
            self.level,
            self.options.bases,
            self.options.excluded_base_subtypes,
            around,
        )
        for base in bases:
            rare = compose_rare(
                self.engine, self.goal, slot, base, self.level, quality, around
            )
            candidates.append(
                _Candidate(craft_name(rare.craft), {"craft": rare.craft}, rare.fitness)
            )
        return candidates

    def _given(self, slot: str) -> list[_Candidate]:
        """The items the caller asks to try in every slot, judged in this one where they fit:
        an abyssal socket takes abyss jewels only."""
        if not self.options.candidates:
            return []
        fitting = {base["name"] for base in self.engine.item_bases(slot)}
        items = [
            item
            for item in self.options.candidates
            if "craft" not in item or item["craft"]["base"] in fitting
        ]
        if not items:
            return []
        around = self._around(slot)
        answer = self.engine.what_if(
            [{**around, "item": {"slot": slot, **item}} for item in items],
            stats=self.goal.stats,
        )
        return [
            _Candidate(
                craft_name(item["craft"]) if "craft" in item else str(item),
                dict(item),
                self.goal.fitness(outcome["stats"]),
            )
            for item, outcome in zip(items, answer["results"])
        ]

    # ------------------------------------------------------------------------------------------
    # Committing
    # ------------------------------------------------------------------------------------------

    def _commit(self, slot: str, candidate: _Candidate) -> bool:
        before = self.engine.save_xml()
        equipped = self.engine.equip(slot, **candidate.item)
        if self.kinds[slot] == "flask":
            # It was judged as in use.
            self.engine.set_flask_active(slot, True)
        evaluation = self.engine.evaluate(self.goal.stats)
        real = self.goal.fitness(evaluation["stats"])

        reason = None
        new_warnings = introduced(self.warnings, evaluation["warnings"])
        displaced = sorted(set(equipped["displaced"]).difference(self.options.slots))
        if displaced:
            reason = f"would empty slots outside the search ({', '.join(displaced)})"
        elif new_warnings:
            reason = "Path of Building warns: " + "; ".join(new_warnings)
        elif abs(real - candidate.fitness) > abs(
            candidate.fitness
        ) * _MIN_RELATIVE_GAIN and not self._improves(real):
            reason = f"predicted fitness {candidate.fitness:.6g}, really {real:.6g}"
        if reason:
            self.engine.load_xml(before, self.name)
            self.rejected.add((slot, candidate.name))
            self.result.rejected.append(RejectedItem(slot, candidate.name, reason))
            return False

        self.fitness = real
        self.warnings = evaluation["warnings"]
        self.result.moves.append(GearMove(slot, candidate.name, candidate.item, real))
        if self.progress:
            self.progress(
                f"{slot}: {candidate.name.split(' (')[0]}, fitness {real:.4g}"
            )
        return True

    def _finish(self) -> GearSearchResult:
        evaluation = self.engine.evaluate(self.goal.stats)
        result = self.result
        result.fitness = self.goal.fitness(evaluation["stats"])
        result.shortfalls = self.goal.shortfalls(evaluation["stats"])
        result.warnings = evaluation["warnings"]
        result.skipped_unsupported = sorted(self.skipped)
        return result
