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

from .anoints import search_anoint
from ._sockets import socket_space
from ._runes import rune_fillings
from ._uniques import unique_choices
from .errors import SearchError
from .budget import AcquisitionBudget
from .goal import Goal, Stats
from .rares import RareQuality, best_bases, compose_rares, weapon_kind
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
WICKERMAN_SLOTS = ("Head", "Body", "Arm", "Leg")
# Kinds of slot an item only counts in while the build allocates the socket or has the item that
# carries it.
_SOCKET_KINDS = ("jewel", "abyssal")
_MIN_RELATIVE_GAIN = 1e-9
# The rarities PoB gives uniques (relics are uniques in another frame).
_UNIQUE_RARITIES = ("UNIQUE", "RELIC")
_KALANDRA = "Kalandra's Touch"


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
    anoint: bool = False
    weapon_pairs: bool = False
    excluded_passives: frozenset[int] = frozenset()
    kept_supports: frozenset[str] = frozenset()
    scaling_bases: bool = False
    all_variants: bool = False
    physical_jewels_separately: bool = False
    market: AcquisitionBudget | None = field(default=None, repr=False)


@dataclass(frozen=True)
class GearMove:
    """The equipped item spec, or ``{"remove": True}`` for a slot the search emptied."""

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
    form: str | None = None


def _leaders(candidates: list[_Candidate], limit: int = 2) -> list[_Candidate]:
    forms: dict[str, list[_Candidate]] = {}
    for candidate in candidates:
        if candidate.form:
            chosen = forms.setdefault(candidate.form, [])
            if len(chosen) < limit and all(c.item != candidate.item for c in chosen):
                chosen.append(candidate)
    return [c for chosen in forms.values() for c in chosen]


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
    *,
    score: Callable[[Stats], float] | None = None,
) -> GearSearchResult:
    """Choose the items of the slots ``options`` names for ``goal``; the tree, the skills and the
    other slots stay as they are. Every flask the search puts in is in use.

    `progress` is told about every item that is equipped. An optional `score` measures bases,
    affixes, complete candidates and committed changes on one basis.
    """
    return _GearSearch(
        engine, goal, options or GearSearchOptions(), progress, score or goal.fitness
    ).run()


class _GearSearch:
    def __init__(
        self,
        engine: Engine,
        goal: Goal,
        options: GearSearchOptions,
        progress: Callable[[str], None] | None,
        score: Callable[[Stats], float],
    ) -> None:
        self.engine = engine
        self.goal = goal
        self.score = score
        self.options = options
        self.progress = progress
        summary = engine.summary()
        self.level: int = summary["level"]
        self.class_name: str = summary["className"]
        self.name: str = summary["name"]
        evaluation = engine.evaluate(goal.stats)
        self.fitness = self.score(evaluation["stats"])
        self.warnings: list[str] = evaluation["warnings"]
        self.main_skill = evaluation["mainSkill"].get("name")
        self.result = GearSearchResult(fitness_before=self.fitness)
        self.rejected: set[tuple[str, str]] = set()
        self.skipped: set[str] = set()
        self.viscera: dict[str, tuple[Mapping[str, Any], ...]] = {}
        self.kinds = {slot["name"]: slot["kind"] for slot in engine.item_slots()}
        skills = engine.get_skills(applied_supports=bool(options.kept_supports))
        self.groups = skills["groups"]
        self.kept_supports = options.kept_supports.intersection(
            skills.get("appliedSupports", ())
        )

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
            paired = self.options.weapon_pairs and {"Weapon 1", "Weapon 2"}.issubset(
                self.options.slots
            )
            starting_weapons = self._worn_weapons() if paired else ()
            stable: dict[str, int] = {}
            for _ in range(self.options.rounds):
                changed = False
                for slot in self.options.slots:
                    revision = self.engine.revision
                    if self.engine.accelerated and stable.get(slot) == revision:
                        continue
                    for candidate in self._ranked_for(slot):
                        if not self._improves(candidate.fitness):
                            break
                        if self._commit(slot, candidate):
                            changed = True
                            break
                    if self.engine.revision == revision:
                        stable[slot] = revision
                if not changed:
                    break
            if paired:
                self._weapon_pairs(starting_weapons)
            if self.engine.profile.has_runes:
                for slot in self.options.slots:
                    if self.kinds[slot] == "equipment":
                        self._runes(slot)
            if (
                self.engine.game == "poe1"
                and self.options.anoint
                and "Amulet" in self.options.slots
            ):
                anoint = search_anoint(
                    self.engine,
                    self.goal,
                    excluded=self.options.excluded_passives,
                    allow_unsupported=self.options.allow_unsupported,
                    score=self.score,
                )
                if anoint:
                    self.result.moves.append(
                        GearMove(
                            "Amulet",
                            anoint.name,
                            {"raw": anoint.raw, "anoint": anoint.name},
                            anoint.fitness,
                        )
                    )
                    if self.progress:
                        self.progress(
                            f"Amulet: allocated {anoint.name}, fitness {anoint.fitness:.4g}"
                        )
            return self._finish()
        except (EngineCommandError, SearchError):
            self.engine.load_xml(before, self.name)
            raise

    def _improves(self, fitness: float) -> bool:
        return fitness > self.fitness + abs(self.fitness) * _MIN_RELATIVE_GAIN

    def _runes(self, slot: str) -> None:
        """Compare legal augments on the actual worn item, preserving its mods and other sockets."""
        item = self.engine.get_item(slot).get("item")
        if not item or not item.get("runeSockets"):
            return
        pool = self.engine.runes(slot=slot)
        current = list(item.get("runes", ()))
        for index in range(item["runeSockets"]):
            choices = []
            for name, names in rune_fillings(pool, current, index, self.level):
                spec = {"raw": item["raw"], "runes": names}
                if not self.options.market or self.options.market.item(
                    slot, spec, item
                ):
                    choices.append((name, spec))
            if not choices:
                continue
            outcomes = self.engine.what_if(
                [{"item": {"slot": slot, **spec}} for _, spec in choices],
                stats=self.goal.stats,
                full_dps="FullDPS" in self.goal.stats,
            )["results"]
            candidates = [
                _Candidate(name, spec, self.score(out["stats"]))
                for (name, spec), out in zip(choices, outcomes, strict=True)
            ]
            for candidate in sorted(candidates, key=lambda c: (-c.fitness, c.name)):
                if not self._improves(candidate.fitness):
                    break
                if self._commit(slot, candidate):
                    current = candidate.item["runes"]
                    break
            if index >= len(current):
                break

    def _missing_supports(self) -> list[str]:
        if not self.kept_supports:
            return []
        applied = self.engine.get_skills(applied_supports=True)["appliedSupports"]
        return sorted(self.kept_supports.difference(applied))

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
            if missing := self._missing_supports():
                raise SearchError(
                    f"removing excluded equipment disables kept supports: {missing}"
                )
            evaluation = self.engine.evaluate(self.goal.stats)
            self.fitness = self.score(evaluation["stats"])
            self.warnings = evaluation["warnings"]

    # ------------------------------------------------------------------------------------------
    # Candidates
    # ------------------------------------------------------------------------------------------

    def _unique_exclusions(self, slot: str) -> frozenset[str] | None:
        """이번 슬롯에서 제외할 고유 이름들. None이면 고유 아이템 전체를 제외한다."""
        excluded = self.options.excluded_uniques
        if self.engine.game != "poe2" or slot not in ("Ring 1", "Ring 2"):
            return excluded
        # 앞선 슬롯에서 반지가 바뀔 수 있다. 어느 쪽을 먼저 골라도 고유 반지 복제를 추천하지 않는다.
        opposite = "Ring 2" if slot == "Ring 1" else "Ring 1"
        ring = self.engine.get_item(opposite).get("item")
        if not ring or ring["rarity"] not in _UNIQUE_RARITIES:
            return excluded
        if ring["title"] == _KALANDRA:
            return None
        return excluded | {_KALANDRA}

    def _ranked_for(
        self,
        slot: str,
        *,
        pair: bool = False,
        extra: tuple[Mapping[str, Any], ...] = (),
    ) -> list[_Candidate]:
        try:
            excluded = self._unique_exclusions(slot)
            if slot in WICKERMAN_SLOTS:
                if slot not in self.viscera:
                    self.viscera[slot] = tuple(
                        {"raw": raw} for raw in self.engine.viscera(slot)
                    )
                candidates = self._given(slot, (*self.viscera[slot], *extra), excluded)
            else:
                candidates = [
                    *self._uniques(slot, excluded),
                    *self._rares(slot, pair),
                    *self._given(slot, extra, excluded),
                ]
            if self.kinds[slot] == "flask" and self.engine.get_item(slot).get("item"):
                empty = self.engine.what_if(
                    [{"item": {"slot": slot, "remove": True}, "flasks": {slot: False}}],
                    stats=self.goal.stats,
                    full_dps="FullDPS" in self.goal.stats,
                )["results"][0]["stats"]
                candidates.append(
                    _Candidate("Empty slot", {"remove": True}, self.score(empty))
                )
        except EngineCommandError as error:
            if error.code != "unsupported_what_if":
                raise
            # Mageblood: the engine cannot judge a flask stood in for one the build holds.
            raise SearchError(
                f"the {slot} slot cannot be searched: {error.message}"
            ) from error
        if not pair:
            candidates = [c for c in candidates if (slot, c.name) not in self.rejected]
        # Ties go to the name that sorts first so that a search is repeatable.
        return sorted(candidates, key=lambda c: (-c.fitness, c.name))

    def _around(self, slot: str) -> dict[str, Any]:
        """What every what-if for the slot also says: a flask only counts while it is in use."""
        return (
            {"flasks": {slot: True}}
            if self.kinds[slot] == "flask" and self.engine.game == "poe1"
            else {}
        )

    def _uniques(self, slot: str, excluded: frozenset[str] | None) -> list[_Candidate]:
        if not self.options.uniques or excluded is None:
            return []
        if self.options.all_variants or self.options.physical_jewels_separately:
            choices = list(
                unique_choices(
                    self.engine,
                    slot,
                    self.level,
                    self.class_name,
                    excluded,
                    self.options.allow_unsupported,
                    self.skipped,
                    physical=False,
                    variants=self.options.all_variants,
                    market=self.options.market,
                )
            )
            if market := self.options.market:
                choices = [c for c in choices if market.item(slot, c.spec, c.info)]
            ranked: list[_Candidate] = []
            for start in range(0, len(choices), 100):
                batch = choices[start : start + 100]
                outcomes = self.engine.what_if(
                    [
                        {**self._around(slot), "item": {"slot": slot, **c.spec}}
                        for c in batch
                    ],
                    stats=self.goal.stats,
                    full_dps="FullDPS" in self.goal.stats,
                )["results"]
                ranked.extend(
                    _Candidate(c.name, c.spec, self.score(o["stats"]), c.form)
                    for c, o in zip(batch, outcomes)
                )
            return ranked
        forms = {}
        for unique in self.engine.uniques(slot=slot):
            if (
                unique["levelReq"] > self.level
                or unique.get("classRestriction", self.class_name) != self.class_name
            ):
                continue
            if unique["title"] in excluded or unique.get("requiresVariant"):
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
            forms[unique["title"]] = weapon_kind(unique)
        # A title can stand for several base items; the engine equips the one it lists under it.
        titles = sorted(forms)
        if titles and (market := self.options.market):
            specs = [{"unique": title} for title in titles]
            titles = [
                s["unique"]
                for s, row in zip(specs, self.engine.item_candidates(slot, specs))
                if market.item(slot, s, row)
            ]
        if not titles:
            return []
        around = self._around(slot)
        answer = self.engine.what_if(
            [{**around, "item": {"slot": slot, "unique": title}} for title in titles],
            stats=self.goal.stats,
            full_dps="FullDPS" in self.goal.stats,
        )
        return [
            _Candidate(
                title, {"unique": title}, self.score(outcome["stats"]), forms[title]
            )
            for title, outcome in zip(titles, answer["results"])
        ]

    def _rares(self, slot: str, pair: bool = False) -> list[_Candidate]:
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
            score=self.score,
            per_weapon_form=pair,
            scaling_bases=self.options.scaling_bases,
            market=self.options.market,
        )
        forms = (
            {b["name"]: weapon_kind(b) for b in self.engine.item_bases(slot)}
            if pair
            else {}
        )
        for rare in compose_rares(
            self.engine,
            self.goal,
            slot,
            bases,
            self.level,
            quality,
            around,
            score=self.score,
            market=self.options.market,
        ):
            candidates.append(
                _Candidate(
                    craft_name(rare.craft),
                    rare.item,
                    rare.fitness,
                    forms.get(rare.craft["base"]),
                )
            )
        return candidates

    def _given(
        self,
        slot: str,
        extra: tuple[Mapping[str, Any], ...],
        excluded: frozenset[str] | None,
    ) -> list[_Candidate]:
        """The items the caller asks to try in every slot, judged in this one where they fit:
        an abyssal socket takes abyss jewels only."""
        pool = (*self.options.candidates, *extra)
        if not pool:
            return []
        fits = [
            (item, row)
            for item, row in zip(pool, self.engine.item_candidates(slot, pool))
            if row["fits"]
            and (not self.options.market or self.options.market.item(slot, item, row))
            and row.get("classRestriction", self.class_name) == self.class_name
            and row["levelReq"] <= self.level
            and (not row["unsupported"] or self.options.allow_unsupported)
            and not (
                row["rarity"] in _UNIQUE_RARITIES
                and (excluded is None or row.get("title") in excluded)
            )
        ]
        items = [item for item, _ in fits]
        if not items:
            return []
        around = self._around(slot)
        answer = self.engine.what_if(
            [{**around, "item": {"slot": slot, **item}} for item in items],
            stats=self.goal.stats,
            full_dps="FullDPS" in self.goal.stats,
        )
        return [
            _Candidate(
                craft_name(item["craft"]) if "craft" in item else row["name"],
                dict(item),
                self.score(outcome["stats"]),
                weapon_kind(row),
            )
            for (item, row), outcome in zip(fits, answer["results"])
        ]

    # ------------------------------------------------------------------------------------------
    # Committing
    # ------------------------------------------------------------------------------------------

    def _commit(self, slot: str, candidate: _Candidate) -> bool:
        before = self.engine.save_xml()
        check_sockets = (
            self.engine.profile.equipment_links_skills
            and self.kinds[slot] == "equipment"
        )
        missing = (
            socket_space(self.engine.item_slots(), self.groups)[1]
            if check_sockets
            else 0
        )
        if candidate.item.get("remove"):
            equipped = self.engine.unequip(slot)
            if equipped["flaskActive"]:
                self.engine.set_flask_active(slot, False)
        else:
            equipped = self.engine.equip(slot, **candidate.item)
            if self.kinds[slot] == "flask" and self.engine.game == "poe1":
                self.engine.set_flask_active(slot, True)
        evaluation = self.engine.evaluate(self.goal.stats)
        real = self.score(evaluation["stats"])

        reason = None
        new_warnings = introduced(self.warnings, evaluation["warnings"])
        displaced = sorted(set(equipped["displaced"]).difference(self.options.slots))
        if displaced:
            reason = f"would empty slots outside the search ({', '.join(displaced)})"
        elif (
            check_sockets
            and socket_space(self.engine.item_slots(), self.groups)[1] > missing
        ):
            reason = "would remove sockets needed by an existing skill group"
        elif slot.startswith("Weapon ") and (
            evaluation["mainSkill"]["disabled"]
            or evaluation["mainSkill"]["name"] != self.main_skill
        ):
            reason = "would change or disable the selected main skill"
        elif disabled := self._missing_supports():
            reason = f"would disable kept main-skill supports: {disabled}"
        elif new_warnings:
            reason = "Path of Building warns: " + "; ".join(new_warnings)
        elif not self._improves(real):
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
        result.fitness = self.score(evaluation["stats"])
        result.shortfalls = self.goal.shortfalls(evaluation["stats"])
        result.warnings = evaluation["warnings"]
        result.skipped_unsupported = sorted(self.skipped)
        return result

    def _worn_weapons(self) -> tuple[Mapping[str, Any], ...]:
        return tuple(
            {"raw": item["raw"]}
            for slot in ("Weapon 1", "Weapon 2")
            if (item := self.engine.get_item(slot).get("item"))
        )

    def _off_hand_takes_items(self) -> bool:
        """Whether PoB accepts any item in the off hand next to the main hand held now."""
        off_hand = next(s for s in self.engine.item_slots() if s["name"] == "Weapon 2")
        return bool(off_hand["slotMeta"]["allowedItemTypes"])

    def _weapon_pairs(self, starting: tuple[Mapping[str, Any], ...]) -> None:
        engine = self.engine
        original = engine.save_xml()
        best_xml = original
        best_score = self.fitness
        best_pair: tuple[_Candidate, _Candidate | None] | None = None
        extra = starting + self._worn_weapons()
        missing = (
            socket_space(engine.item_slots(), self.groups)[1]
            if engine.profile.equipment_links_skills
            else 0
        )
        protected = {
            s["name"]: s["item"]["id"]
            for s in engine.item_slots()
            if s["kind"] == "abyssal" and s["active"] and s.get("item")
        }
        try:
            # 보조 무기를 비워야 현재 방패나 화살통 없이도 각 형태의 주 무기를 비교할 수 있다.
            if engine.get_item("Weapon 2").get("item"):
                engine.unequip("Weapon 2")
            neutral = engine.save_xml()
            mains = _leaders(self._ranked_for("Weapon 1", pair=True, extra=extra))
            for main in mains:
                engine.load_xml(neutral, self.name)
                equipped = engine.equip("Weapon 1", **main.item)
                if set(equipped["displaced"]) - {"Weapon 1", "Weapon 2"}:
                    continue
                # PoB says what the off hand takes next to this main hand: nothing next to most
                # two-handed weapons, a weapon next to one with Giant's Blood, a focus next to a
                # staff with Instruments of Power. The main hand alone comes last, so that on a tie
                # the off hand keeps an item.
                offs: list[_Candidate | None] = [None]
                if self._off_hand_takes_items():
                    offs[:0] = _leaders(
                        self._ranked_for("Weapon 2", pair=True, extra=extra)
                    )
                staged = engine.save_xml()
                for index, off in enumerate(offs):
                    if index:
                        engine.load_xml(staged, self.name)
                    if off:
                        equipped = engine.equip("Weapon 2", **off.item)
                        if set(equipped["displaced"]) - {"Weapon 2"}:
                            continue
                    actual = engine.evaluate(self.goal.stats)
                    skill = actual["mainSkill"]
                    score = self.score(actual["stats"])
                    if (
                        score > best_score * (1 + _MIN_RELATIVE_GAIN)
                        and not skill["disabled"]
                        and skill.get("name") == self.main_skill
                        and not introduced(self.warnings, actual["warnings"])
                        and not self._missing_supports()
                    ):
                        if (
                            engine.profile.equipment_links_skills
                            and socket_space(engine.item_slots(), self.groups)[1]
                            > missing
                        ):
                            continue
                        if protected and any(
                            not s["active"]
                            or s.get("item", {}).get("id") != protected[s["name"]]
                            for s in engine.item_slots()
                            if s["name"] in protected
                        ):
                            continue
                        best_xml, best_pair, best_score = (
                            engine.save_xml(),
                            (main, off),
                            score,
                        )
        except BaseException:
            if not engine.closed:
                engine.load_xml(original, self.name)
            raise
        engine.load_xml(best_xml, self.name)
        if best_pair:
            self.fitness = best_score
            self.warnings = engine.evaluate(self.goal.stats)["warnings"]
            for slot, item in zip(("Weapon 1", "Weapon 2"), best_pair):
                self.result.moves.append(
                    GearMove(
                        slot,
                        item.name if item else "(empty)",
                        item.item if item else {},
                        best_score,
                    )
                )
            if self.progress:
                self.progress(
                    f"Weapon pair: {best_pair[0].name} / {best_pair[1].name if best_pair[1] else '(empty)'}, fitness {best_score:.4g}"
                )
