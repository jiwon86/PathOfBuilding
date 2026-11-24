"""What a search is asked to achieve: stats to maximise and requirements the build has to meet."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

Stats = Mapping[str, float]


def _value(stats: Stats, name: str) -> float:
    """A stat as a usable number. A stat PoB leaves out, or reports as not finite, says nothing: 0."""
    value = stats.get(name, 0.0)
    return (
        float(value)
        if isinstance(value, (int, float)) and math.isfinite(value)
        else 0.0
    )


@dataclass(frozen=True)
class Requirement:
    """A stat that has to reach a minimum: a number, or another stat (``Str`` against ``ReqStr``).

    ``stat`` may name several stats that count together, as regeneration and leech do against what a
    skill costs. While searching, a shortfall does not rule a build out but costs fitness: it halves
    for every ``tolerance`` the stat is short, so the search is drawn towards meeting the requirement.
    """

    stat: str | tuple[str, ...]
    minimum: float | str
    tolerance: float

    def __post_init__(self) -> None:
        if self.tolerance <= 0:
            raise ValueError(f"requirement on {self.label}: tolerance must be positive")
        if not self.stats:
            raise ValueError("a requirement needs a stat")

    @classmethod
    def from_spec(cls, spec: Mapping[str, Any]) -> Requirement:
        """CLI와 에이전트가 공유하는 능력치 하한 및 허용 오차를 읽는다."""
        stat, minimum = spec["stat"], spec["min"]
        tolerance = 10.0 if isinstance(minimum, str) else max(abs(minimum) * 0.1, 1.0)
        return cls(
            stat if isinstance(stat, str) else tuple(stat),
            minimum,
            spec.get("tolerance", tolerance),
        )

    @property
    def stats(self) -> tuple[str, ...]:
        """The stats that count towards the minimum."""
        return (self.stat,) if isinstance(self.stat, str) else tuple(self.stat)

    @property
    def label(self) -> str:
        """The name a shortfall is reported under."""
        return "+".join(self.stats)

    def shortfall(self, stats: Stats) -> float:
        needed = (
            _value(stats, self.minimum)
            if isinstance(self.minimum, str)
            else float(self.minimum)
        )
        return max(0.0, needed - self._available(stats))

    def _available(self, stats: Stats) -> float:
        return sum(_value(stats, name) for name in self.stats)


@dataclass(frozen=True)
class _SustainRequirement(Requirement):
    """Use PoB's recovery after the build's own damage over time, when it reports it."""

    net_recovery: str

    def _available(self, stats: Stats) -> float:
        recovery, leech = self.stats
        # PoB omits net recovery when there is no build damage over time. Zero and negative net
        # values are meaningful and still take the place of the ordinary recovery.
        recovery = self.net_recovery if self.net_recovery in stats else recovery
        return _value(stats, recovery) + _value(stats, leech)


@dataclass(frozen=True)
class _MaximumHitRequirement(Requirement):
    """PoB reports infinity when a character is immune to this incoming damage."""

    def shortfall(self, stats: Stats) -> float:
        if stats.get(self.label) == math.inf:
            return 0.0
        return super().shortfall(stats)


@dataclass(frozen=True)
class Goal:
    """Maximise the weighted product of ``maximize`` (stat name to exponent) under ``requirements``."""

    maximize: Mapping[str, float]
    requirements: tuple[Requirement, ...] = ()

    def __post_init__(self) -> None:
        if not self.maximize:
            raise ValueError("a goal needs at least one stat to maximise")
        if any(weight <= 0 for weight in self.maximize.values()):
            raise ValueError("the weights of the stats to maximise must be positive")

    @property
    def stats(self) -> list[str]:
        """Every stat the goal reads, for asking the engine for exactly these."""
        names = set(self.required_stats)
        for requirement in self.requirements:
            if isinstance(requirement, _SustainRequirement):
                names.add(requirement.net_recovery)
        return sorted(names)

    @property
    def required_stats(self) -> list[str]:
        """The stat names to validate for this goal, excluding conditional net recovery outputs."""
        names = set(self.maximize)
        for requirement in self.requirements:
            names.update(requirement.stats)
            if isinstance(requirement.minimum, str):
                names.add(requirement.minimum)
        return sorted(names)

    def objective(self, stats: Stats) -> float:
        """The weighted product of the stats to maximise; requirements play no part."""
        product = 1.0
        for name, weight in self.maximize.items():
            product *= max(_value(stats, name), 0.0) ** weight
        return product

    def shortfalls(self, stats: Stats) -> dict[str, float]:
        """By how much each unmet requirement is missed, keyed by its label."""
        missed = {}
        for requirement in self.requirements:
            shortfall = requirement.shortfall(stats)
            if shortfall > 0:
                missed[requirement.label] = shortfall
        return missed

    def requirement_penalty(self, stats: Stats) -> float:
        """The fraction of the objective retained after all unmet requirements."""
        return math.prod(
            0.5 ** (r.shortfall(stats) / r.tolerance) for r in self.requirements
        )

    def fitness(self, stats: Stats) -> float:
        """The objective reduced by requirements measured on the same stats."""
        return self.objective(stats) * self.requirement_penalty(stats)


def balanced_goal(
    offence: str = "CombinedDPS",
    defence: str = "TotalEHP",
    defence_weight: float = 0.5,
    elemental_resistance: float = 75,
    *,
    maximum_hit_floors: Mapping[str, float] | None = None,
) -> Goal:
    """Damage times a root of the effective hit pool, for a character that can be played.

    The requirements are what PoB itself warns about and what a character needs to keep using its
    skill: capped elemental resistances, attributes for the equipped gems and items, enough mana and
    energy shield for a use of the main skill, and regeneration and leech that cover skill costs
    and the build's own damage over time in mana, life and energy shield. This excludes energy
    shield recharge and one-off flask recovery. Regeneration from an active flask counts for as
    long as PoB applies it, as with a life flask under Master Surgeon.
    """
    floors = maximum_hit_floors or {}
    resistances: list[Requirement] = []
    for element in ("Fire", "Cold", "Lightning"):
        if element in floors:
            floor = floors[element]
            # A finite scale makes losing immunity an infinite shortfall with zero fitness.
            tolerance = max(1.0, floor * 0.1) if math.isfinite(floor) else 1.0
            resistances.append(
                _MaximumHitRequirement(f"{element}MaximumHitTaken", floor, tolerance)
            )
        else:
            resistances.append(
                Requirement(f"{element}Resist", elemental_resistance, tolerance=15)
            )
    attributes = tuple(
        Requirement(attribute, f"Req{attribute}", tolerance=10)
        for attribute in ("Str", "Dex", "Int")
    )
    # PoB names what a pool recovers after the pool and what a skill costs it after its short name.
    sustain = tuple(
        _SustainRequirement(
            (f"{pool}RegenRecovery", f"{pool}LeechGainRate"),
            f"{cost}PerSecondCost",
            tolerance=25,
            net_recovery=f"Net{pool}Regen",
        )
        for pool, cost in (("Mana", "Mana"), ("Life", "Life"), ("EnergyShield", "ES"))
    )
    return Goal(
        maximize={offence: 1.0, defence: defence_weight},
        requirements=(
            *resistances,
            *attributes,
            Requirement("ManaUnreserved", "ManaCost", tolerance=10),
            Requirement("EnergyShield", "ESCost", tolerance=10),
            *sustain,
        ),
    )
