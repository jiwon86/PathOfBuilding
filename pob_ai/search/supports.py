"""Searching the support gems of the main skill.

Supports that hold the build back are taken out, free links are filled with the support that gains
the most, and then every support is tried against every other one for its place. As with the other
searches, a change is re-read from the real build and undone when PoB warns about something new or the
prediction did not hold.

Supports that change how a skill is used are a different matter. PoB puts a number on a spell linked
to Cast when Stunned, but whether the character is ever stunned is not in that number. Such supports
decide what kind of build this is; the search neither links them nor touches the ones that are linked.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from pob_ai.engine import Engine

from ._sockets import main_link_limit, main_support_target
from .errors import SearchError
from .budget import AcquisitionBudget
from .goal import Goal
from .warnings import introduced

_MIN_RELATIVE_GAIN = 1e-9
# How many supports are tried for one place before it is left as it is.
_ATTEMPTS = 3
#: Gem tags of supports that turn a skill into something used differently: triggered, cast by a
#: totem, trap, mine or brand, or reserved as an aura.
DELIVERY_TAGS = frozenset(
    {"trigger", "totem", "trap", "mine", "brand", "aura", "blessing"}
)
# PoE 2의 재사용 대기시간, 연계 등 사용 조건, 영광 요구량은 계통이 달라도 운용을 바꾼다.
_POE2_USAGE_TYPES = frozenset({"Cooldown", "HasUsageCondition", "CanGainGlory"})


@dataclass(frozen=True)
class SupportSearchOptions:
    """Which supports ``search_supports`` may link.

    ``links`` is the size of the main socket group, the skill gems in it included. New supports are
    linked at their highest level with ``quality``. ``exceptional`` admits awakened supports and the
    Enlighten kind, which are far rarer than ordinary gems. ``passes`` bounds how often every place
    is tried against every support. Supports with one of the ``excluded_tags`` are neither linked nor,
    where the build already has them, replaced. ``kept`` names further supports the search leaves
    alone in the same way. ``excluded`` names supports the links must not have: they are never
    linked, and taken out where the build has them, whatever their tags. What a number does not
    show about a support (what it does to clearing speed, say) is for the caller to judge.
    """

    links: int = 6
    quality: int = 20
    exceptional: bool = False
    passes: int = 3
    excluded_tags: frozenset[str] = DELIVERY_TAGS
    kept: frozenset[str] = frozenset()
    excluded: frozenset[str] = frozenset()
    market: AcquisitionBudget | None = field(default=None, repr=False)


@dataclass(frozen=True)
class SupportMove:
    """A change of the main socket group: ``gem`` linked at ``index`` (``None``: taken out)."""

    index: int
    gem: str | None
    replaced: str | None
    fitness: float


@dataclass(frozen=True)
class RejectedSupport:
    """A support that looked best but was unlinked again, and why."""

    gem: str
    reason: str


@dataclass
class SupportSearchResult:
    """What ``search_supports`` did to the build the engine holds."""

    fitness_before: float
    fitness: float = 0.0
    moves: list[SupportMove] = field(default_factory=list)
    shortfalls: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    rejected: list[RejectedSupport] = field(default_factory=list)
    #: Supports the build had that the caller ruled out, and that were taken out for that reason.
    ruled_out: list[str] = field(default_factory=list)


def search_supports(
    engine: Engine, goal: Goal, options: SupportSearchOptions | None = None
) -> SupportSearchResult:
    """Choose the support gems of the build's main skill for ``goal``; the skill gems stay."""
    return _SupportSearch(engine, goal, options or SupportSearchOptions()).run()


class _SupportSearch:
    def __init__(
        self, engine: Engine, goal: Goal, options: SupportSearchOptions
    ) -> None:
        self.engine = engine
        self.goal = goal
        self.options = options
        self.quality = options.quality if engine.game == "poe1" else 0
        both = sorted(options.kept & options.excluded)
        if both:
            raise SearchError(f"supports cannot be both kept and excluded: {both}")
        skills = engine.get_skills()
        self.name = engine.summary()["name"]
        self._select_group(skills)
        self.link_limit = (
            main_link_limit(engine, options.links)
            if not engine.profile.equipment_links_skills
            or skills["groups"][skills["mainSocketGroup"] - 1].get("source")
            else options.links
        )
        self.no_supports = (
            bool(skills["groups"][self.main - 1].get("noSupports"))
            if self.new_slot is None
            else False
        )
        evaluation = engine.evaluate(goal.stats)
        self.fitness = goal.fitness(evaluation["stats"])
        self.warnings: list[str] = evaluation["warnings"]
        self.result = SupportSearchResult(fitness_before=self.fitness)
        self.rejected: set[str] = set()
        level = engine.summary()["level"]
        supports = engine.gems(
            support=True, types=engine.profile.unique_support_family_per_group
        )
        self.families = {
            gem["name"]: set(gem["gemFamily"])
            for gem in supports
            if gem.get("gemFamily")
        }
        self.unavailable_lineages: set[str] = set()
        if engine.profile.lineage_global_limit:
            used = Counter(
                gem["name"]
                for group in skills["groups"]
                if group["enabled"] and group["index"] != self.main
                for gem in group["gems"]
                if gem["support"] and gem["enabled"]
            )
            self.unavailable_lineages = {
                gem["name"]
                for gem in supports
                if gem.get("isLineage")
                and used[gem["name"]] >= skills.get("maxLineageCount", 0)
            }
        #: Supports the search leaves where they are and does not link itself.
        self.kept = {
            gem["name"]
            for gem in supports
            if options.excluded_tags.intersection(gem["tags"])
            or (
                engine.game == "poe2"
                and _POE2_USAGE_TYPES.intersection(gem["addsTypes"])
            )
        } | set(options.kept)
        self.candidates = [
            gem["name"]
            for gem in supports
            if not gem["legacy"]
            and not gem.get("fromItem")
            and not gem.get("fromTree")
            # PoE 2에서 0티어 일반 보조는 새로 각인할 수 없다. 혈통 보조는 별도로 획득한다.
            and (engine.game != "poe2" or gem.get("tier") != 0 or gem.get("isLineage"))
            and not gem["unsupported"]
            and gem["levelReq"] <= level
            and gem["name"] not in self.kept
            and gem["name"] not in options.excluded
            and (options.exceptional or not gem["exceptional"])
        ]

    def run(self) -> SupportSearchResult:
        if self.no_supports:
            return self._finish()
        self._unlink_excluded()
        self._drop_harmful()
        self._fill()
        stable: dict[int, int] = {}
        for _ in range(self.options.passes):
            if not self._swap(stable):
                break
        return self._finish()

    # ------------------------------------------------------------------------------------------

    def _improves(self, fitness: float) -> bool:
        return fitness > self.fitness + abs(self.fitness) * _MIN_RELATIVE_GAIN

    def _replaceable(self, gem: dict[str, Any]) -> bool:
        return gem["support"] and gem["name"] not in self.kept

    def _linkable(self, index: int) -> list[str]:
        linked = {gem["name"] for gem in self._gems}
        families = {
            family
            for position, gem in enumerate(self._gems, 1)
            if position != index
            for family in self.families.get(gem["name"], ())
        }
        return [
            name
            for name in self.candidates
            if name not in linked
            and name not in self.rejected
            and name not in self.unavailable_lineages
            and not families.intersection(self.families.get(name, ()))
        ]

    def _predict(self, changes: list[dict[str, Any]]) -> list[float]:
        # PoB groups incompatible supports with equivalent socket effects and requirements.
        # Keep the logical candidate list intact for tie breaking and rejection records.
        if not changes:
            return []
        answer = self.engine.what_if(
            [
                {
                    "gem": {
                        "group": self.main,
                        **({"slot": self.new_slot} if self.new_slot else {}),
                        **change,
                    }
                }
                for change in changes
            ],
            stats=self.goal.stats,
            full_dps="FullDPS" in self.goal.stats,
        )
        return [self.goal.fitness(outcome["stats"]) for outcome in answer["results"]]

    def _unlink_excluded(self) -> None:
        """Take out the supports the caller ruled out, whatever the number says about them."""
        gems = self._gems
        ruled_out = [
            (index, gem["name"])
            for index, gem in enumerate(gems, start=1)
            if gem["support"] and gem["name"] in self.options.excluded
        ]
        if not ruled_out:
            return
        for index, _ in reversed(ruled_out):
            self._change(index, None)
        evaluation = self.engine.evaluate(self.goal.stats)
        self.fitness = self.goal.fitness(evaluation["stats"])
        self.warnings = evaluation["warnings"]
        # Taken out from the last place down, which is the order that replays on the links.
        for index, name in reversed(ruled_out):
            self.result.moves.append(SupportMove(index, None, name, self.fitness))
        self.result.ruled_out = [name for _, name in ruled_out]

    def _drop_harmful(self) -> None:
        """Take out supports the build is better off without."""
        while True:
            places = [
                index
                for index, gem in enumerate(self._gems, start=1)
                if self._replaceable(gem)
            ]
            fitnesses = self._predict(
                [{"index": index, "name": None} for index in places]
            )
            best = max(zip(fitnesses, places), default=None)
            if best is None or not self._improves(best[0]):
                return
            if not self._commit(best[1], None, best[0]):
                return

    def _fill(self) -> None:
        """Link the best support into every free place."""
        while len(self._gems) < self.link_limit:
            if not self._link_best(len(self._gems) + 1):
                return

    def _swap(self, stable: dict[int, int]) -> bool:
        """Try every support against the others for its place; True if anything changed."""
        changed = False
        for index, gem in enumerate(list(self._gems), start=1):
            if self._replaceable(gem):
                revision = self.engine.revision
                if self.engine.accelerated and stable.get(index) == revision:
                    continue
                changed |= self._link_best(index)
                if self.engine.revision == revision:
                    stable[index] = revision
        return changed

    def _link_best(self, index: int) -> bool:
        """Put the support that gains the most at ``index``, if any gains at all.

        A support that has to be unlinked again makes way for the next best, a few times over: the
        reason may be the support (an attribute it needs) or the place (no socket left for it), and
        in the second case trying every support there is would be a waste.
        """
        for _ in range(_ATTEMPTS):
            names = self._linkable(index)
            if market := self.options.market:
                names = [
                    n
                    for n in names
                    if market.gems(
                        [{"name": n, "quality": self.quality}],
                        None if self.new_slot else self.main,
                        index,
                    )
                ]
            fitnesses = self._predict(
                [
                    {"index": index, "name": name, "quality": self.quality}
                    for name in names
                ]
            )
            # Ties go to the name that sorts first so that a search is repeatable.
            best = min(
                zip(fitnesses, names),
                key=lambda pair: (-pair[0], pair[1]),
                default=None,
            )
            if best is None or not self._improves(best[0]):
                return False
            if self._commit(index, best[1], best[0]):
                return True
            # The best one was unlinked again; the next best gets its turn.
        return False

    def _commit(self, index: int, name: str | None, predicted: float) -> bool:
        before = self.engine.save_xml()
        gems = self._gems
        replaced = gems[index - 1]["name"] if index <= len(gems) else None
        self._change(index, name)
        evaluation = self.engine.evaluate(self.goal.stats)
        real = self.goal.fitness(evaluation["stats"])

        reason = None
        new_warnings = introduced(self.warnings, evaluation["warnings"])
        if new_warnings:
            reason = "Path of Building warns: " + "; ".join(new_warnings)
        elif abs(real - predicted) > abs(
            predicted
        ) * _MIN_RELATIVE_GAIN and not self._improves(real):
            reason = f"predicted fitness {predicted:.6g}, really {real:.6g}"
        if reason:
            self.engine.load_xml(before, self.name)
            self._select_group(self.engine.get_skills())
            if name is not None:
                self.rejected.add(name)
                self.result.rejected.append(RejectedSupport(name, reason))
            return False

        self.fitness = real
        self.warnings = evaluation["warnings"]
        self.result.moves.append(SupportMove(index, name, replaced, real))
        return True

    def _change(self, index: int, name: str | None) -> None:
        skills = self.engine.change_gem(
            self.main, index, name, quality=self.quality, slot=self.new_slot
        )
        self._select_group(skills)

    def _select_group(self, skills: dict[str, Any]) -> None:
        self.main, self.new_slot = main_support_target(
            skills, equipment_links_skills=self.engine.profile.equipment_links_skills
        )
        self._gems: list[dict[str, Any]] = (
            [] if self.new_slot else skills["groups"][self.main - 1]["gems"]
        )

    def _finish(self) -> SupportSearchResult:
        evaluation = self.engine.evaluate(self.goal.stats)
        result = self.result
        result.fitness = self.goal.fitness(evaluation["stats"])
        result.shortfalls = self.goal.shortfalls(evaluation["stats"])
        result.warnings = evaluation["warnings"]
        return result
