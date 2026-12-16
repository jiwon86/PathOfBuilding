"""What a search is asked to achieve: stats to maximise and requirements the build has to meet."""

from __future__ import annotations

import math
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from pob_ai.validate import CADENCE_COST_STATS, average_skill_cost

Stats = Mapping[str, float]
_ELEMENTS = ("Fire", "Cold", "Lightning")
_HIT_STATS = tuple(f"{kind}MaximumHitTaken" for kind in ("Physical", *_ELEMENTS))
STACKING_STATS = frozenset(
    (
        "Str",
        "Int",
        "Dex",
        "EnergyShield",
        "Mana",
        "ManaUnreserved",
        "Life",
        "Armour",
        "Evasion",
        "Ward",
        "Accuracy",
    )
)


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
        return max(0.0, -self.margin(stats))

    def margin(self, stats: Stats) -> float:
        """같은 요구 조건에서 사용 가능한 수치와 필요한 수치의 차이."""
        needed = (
            _value(stats, self.minimum)
            if isinstance(self.minimum, str)
            else float(self.minimum)
        )
        return self._available(stats) - needed

    def _available(self, stats: Stats) -> float:
        return sum(_value(stats, name) for name in self.stats)


@dataclass(frozen=True)
class _SustainRequirement(Requirement):
    """Use PoB's recovery after the build's own damage over time, when it reports it."""

    net_recovery: str
    per_second_cost: str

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
    max_hit_weight: float = 0.0
    use_interval_sec: float | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        if not self.maximize:
            raise ValueError("a goal needs at least one stat to maximise")
        if any(weight <= 0 for weight in self.maximize.values()):
            raise ValueError("the weights of the stats to maximise must be positive")
        if not math.isfinite(self.max_hit_weight) or self.max_hit_weight < 0:
            raise ValueError("max_hit_weight must be finite and nonnegative")
        if self.use_interval_sec is not None and (
            type(self.use_interval_sec) not in (int, float)
            or not 0 < self.use_interval_sec <= sys.float_info.max
        ):
            raise ValueError("use_interval_sec must be finite and positive")

    @property
    def stats(self) -> list[str]:
        """Every stat the goal reads, for asking the engine for exactly these."""
        names = set(self.required_stats)
        if self.use_interval_sec is not None:
            names.update(CADENCE_COST_STATS)
        for requirement in self.requirements:
            if isinstance(requirement, _SustainRequirement):
                names.update(requirement.stats)
                names.add(requirement.net_recovery)
        return sorted(names)

    @property
    def required_stats(self) -> list[str]:
        """The stat names to validate, excluding conditional recovery and cooldown outputs."""
        names = set(self.maximize)
        if self.max_hit_weight:
            names.update(_HIT_STATS)
        for requirement in self.requirements:
            if isinstance(requirement, _SustainRequirement):
                # 소각처럼 흡수량을 출력하지 않는 스킬도 있다. 직접 지정한 목표와 하한은 계속 검증한다.
                recovery, _leech = requirement.stats
                names.add(recovery)
            else:
                names.update(requirement.stats)
            if isinstance(requirement.minimum, str):
                names.add(requirement.minimum)
        return sorted(names)

    def objective(self, stats: Stats) -> float:
        """The weighted product of the stats to maximise; requirements play no part."""
        if not self.max_hit_weight and "EffectiveMovementSpeedMod" not in self.maximize:
            return math.prod(
                max(_value(stats, k), 0.0) ** w for k, w in self.maximize.items()
            )
        log_score = 0.0
        for name, weight in self.maximize.items():
            value = _value(stats, name)
            if value <= 0:
                return 0.0
            log_score += weight * math.log(value)
        if self.max_hit_weight:
            # 면역은 유한한 모든 피격량 이상의 값이어야 한다. 로그 공간에서 곱해 0×∞를 피한다.
            physical, *elements = (
                sys.float_info.max
                if stats.get(k) == math.inf
                else max(0.0, _value(stats, k))
                for k in _HIT_STATS
            )
            weakest = min(elements)
            if min(physical, weakest) == 0:
                return 0.0
            log_score += self.max_hit_weight * (
                (math.log(physical) + math.log(weakest)) / 2
            )
        return math.exp(min(log_score, math.log(sys.float_info.max)))

    def _shortfall(self, requirement: Requirement, stats: Stats) -> float:
        # Only a default sustain floor follows the main skill's cadence. Custom
        # minimums, costs per use and the objective keep their original units.
        if (
            self.use_interval_sec is not None
            and isinstance(requirement, _SustainRequirement)
            and requirement.minimum == requirement.per_second_cost
        ):
            spent = average_skill_cost(
                stats, requirement.per_second_cost, self.use_interval_sec
            )
            return max(0.0, spent - requirement._available(stats))
        return requirement.shortfall(stats)

    def shortfalls(self, stats: Stats) -> dict[str, float]:
        """By how much each unmet requirement is missed, keyed by its label."""
        missed = {}
        for requirement in self.requirements:
            shortfall = self._shortfall(requirement, stats)
            if shortfall > 0:
                missed[requirement.label] = shortfall
        return missed

    def requirement_penalty(self, stats: Stats) -> float:
        """The fraction of the objective retained after all unmet requirements."""
        return math.prod(
            0.5 ** (self._shortfall(r, stats) / r.tolerance) for r in self.requirements
        )

    def fitness(self, stats: Stats) -> float:
        """The objective reduced by requirements measured on the same stats."""
        return self.objective(stats) * self.requirement_penalty(stats)

    def guided_by(self, axes: Mapping[str, float]) -> Goal:
        """첫 라운드에서만 부족한 스태킹 능력치를 개발한다. 원래 목표는 보존한다."""
        if not axes:
            return self
        if unknown := axes.keys() - STACKING_STATS:
            raise ValueError(f"unknown stacking stats: {sorted(unknown)}")
        if any(not math.isfinite(w) or w <= 0 for w in axes.values()):
            raise ValueError("stacking weights must be finite and positive")
        return _StackGoal(
            self.maximize,
            self.requirements,
            self.max_hit_weight,
            axes,
            use_interval_sec=self.use_interval_sec,
        )


@dataclass(frozen=True)
class _StackGoal(Goal):
    axes: Mapping[str, float] = field(default_factory=dict)

    @property
    def required_stats(self) -> list[str]:
        return sorted(set(super().required_stats).union(self.axes))

    def objective(self, stats: Stats) -> float:
        # 에너지 보호막이 0인 시드도 첫 보호막 장비의 한계 이득을 비교할 수 있다.
        score = super().objective(stats)
        if score <= 0:
            return 0.0
        gain = sum(
            w * math.log1p(max(0, _value(stats, k))) for k, w in self.axes.items()
        )
        return math.exp(min(math.log(score) + gain, math.log(sys.float_info.max)))


def balanced_goal(
    offence: str = "CombinedDPS",
    defence: str = "TotalEHP",
    defence_weight: float = 0.5,
    elemental_resistance: float = 75,
    *,
    maximum_hit_floors: Mapping[str, float] | None = None,
    max_hit_weight: float | None = None,
    min_phys_max_hit: float = 0.0,
    min_ele_max_hit: float = 0.0,
    min_chaos_max_hit: float = 0.0,
    movement_weight: float = 0.0,
    use_interval_sec: float | None = None,
) -> Goal:
    """피해와 생존력을 함께 평가한다. 기본 방어 가중치는 유효 생명력과 최대 피격량에 반씩 쓴다.

    최대 피격량은 물리와 가장 약한 원소의 기하평균이다. max_hit_weight를 직접 지정하면
    두 가중치를 독립적으로 적용하며, 0을 주면 종전처럼 최대 피격량을 점수에 반영하지 않는다.

    The requirements are what PoB itself warns about and what a character needs to keep using its
    skill: capped elemental resistances, attributes for the equipped gems and items, enough mana and
    energy shield for a use of the main skill, and regeneration and leech that cover skill costs
    and the build's own damage over time in mana, life and energy shield. This excludes energy
    shield recharge and one-off flask recovery. Regeneration from an active flask counts for as
    long as PoB applies it, as with a life flask under Master Surgeon. A use interval
    changes only how much recovery the main skill requires on average.
    """
    floors = dict(maximum_hit_floors or {})
    limits = (min_phys_max_hit, min_ele_max_hit, min_chaos_max_hit, movement_weight)
    if any(not math.isfinite(x) or x < 0 for x in limits):
        raise ValueError(
            "maximum hit minimums and movement_weight must be finite and nonnegative"
        )
    resistances: list[Requirement] = []
    minimums = {
        **dict.fromkeys(_ELEMENTS, min_ele_max_hit),
        "Physical": min_phys_max_hit,
        "Chaos": min_chaos_max_hit,
    }
    for kind, minimum in minimums.items():
        if kind in _ELEMENTS and kind not in floors:
            resistances.append(
                Requirement(f"{kind}Resist", elemental_resistance, tolerance=15)
            )
        if minimum > 0 or kind in floors:
            floor = max(minimum, floors.get(kind, 0))
            tolerance = max(1.0, floor * 0.1) if math.isfinite(floor) else 1.0
            resistances.append(
                _MaximumHitRequirement(f"{kind}MaximumHitTaken", floor, tolerance)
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
            per_second_cost=f"{cost}PerSecondCost",
        )
        for pool, cost in (("Mana", "Mana"), ("Life", "Life"), ("EnergyShield", "ES"))
    )
    if max_hit_weight is None:
        max_hit_weight = defence_weight / 2 if defence == "TotalEHP" else 0.0
        defence_weight -= max_hit_weight
    maximize = {offence: 1.0, defence: defence_weight}
    if movement_weight:
        maximize["EffectiveMovementSpeedMod"] = movement_weight
    return Goal(
        maximize=maximize,
        max_hit_weight=max_hit_weight,
        use_interval_sec=use_interval_sec,
        requirements=(
            *resistances,
            *attributes,
            Requirement("ManaUnreserved", "ManaCost", tolerance=10),
            Requirement("EnergyShield", "ESCost", tolerance=10),
            *sustain,
        ),
    )
