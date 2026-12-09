"""PoB의 전환량과 충전 등치 관계를 연결해 함께 측정할 조각을 고른다."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import combinations, combinations_with_replacement, zip_longest
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ._synergy_graph import Modifier


@dataclass(frozen=True)
class Part:
    mod: Modifier
    role: str
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    roll: int | None = None


@dataclass(frozen=True)
class Puzzle:
    parts: tuple[Part, ...]
    element: str = ""
    charge: str = ""
    auras: tuple[str, ...] = ()
    spirit_step: float = 0


def _round_robin(groups: Iterable[Iterator[Puzzle]]) -> Iterator[Puzzle]:
    for batch in zip_longest(*groups):
        yield from (p for p in batch if p is not None)


def _extreme(mod: Modifier, *, lowest: bool) -> tuple[float, int | None]:
    value = mod.effect.get("value", 0)
    ends = [(mod.effect.get("roll0", value), 0), (mod.effect.get("roll1", value), 1)]
    amount, roll = (min if lowest else max)(ends)
    return amount, roll if amount != value or ends[0][0] != ends[1][0] else None


def placements(
    mods: Sequence[Modifier], locked: frozenset[str] = frozenset()
) -> list[str | None] | None:
    slots: list[str | None] = []
    for mod in mods:
        slot = mod.slot
        if slot is not None and (slot in slots or slot in locked):
            if slot == "Ring 1":
                slot = "Ring 2"
            elif slot == "Weapon 1" and mod.row.get("weaponForm") in (
                "one-hand",
                "wand",
            ):
                slot = "Weapon 2"
            else:
                return None
            if slot in slots or slot in locked:
                return None
        slots.append(slot)
    weapons = [m for m in mods if m.slot in ("Weapon 1", "Weapon 2")]
    if len(weapons) == 2:
        a, b = weapons
        if a.name != b.name and not a.fits_with(b):
            return None
    if sum(bool(m.row.get("grantedKeystone")) for m in mods) > 1:
        return None
    return slots


def _distinct(mods: Iterable[Modifier]) -> list[Modifier]:
    seen = set()
    found = []
    for m in mods:
        key = (m.name, repr(m.item), m.row.get("nodeId"), m.row.get("grantedKeystone"))
        if key not in seen:
            seen.add(key)
            found.append(m)
    return found


class PuzzleIndex:
    def __init__(self) -> None:
        self.resist_payoffs: dict[str, list[Modifier]] = defaultdict(list)
        self.shifts: dict[str, list[Modifier]] = defaultdict(list)
        self.penalties: dict[str, list[Modifier]] = defaultdict(list)
        self.mirrors: list[Modifier] = []
        self.supplies: dict[str, list[Modifier]] = defaultdict(list)
        self.edges: dict[str, list[tuple[str, Modifier]]] = defaultdict(list)
        self.activators: dict[str, list[Modifier]] = defaultdict(list)
        self.rewards: dict[str, list[Modifier]] = defaultdict(list)
        self.spirit_sources: list[Modifier] = []
        self.spirit_payoffs: list[tuple[Modifier, float]] = []

    def add(self, mod: Modifier, goal_output: bool) -> None:
        name = mod.output.removeprefix("stat:")
        effect = mod.effect
        if mod.row["kind"] == "support" or mod.slot == "Flask 1":
            return
        if mod.row["kind"] == "unique" and mod.slot and mod.row.get("selected", True):
            if (
                name == "Spirit"
                and effect["type"] == "BASE"
                and not effect["inputs"]
                and effect.get("value", 0) > 0
            ):
                self.spirit_sources.append(mod)
            if goal_output and mod.matches_skill:
                for dep in effect["inputs"]:
                    if (
                        dep["key"] == "stat:Spirit"
                        and dep["via"] == "PerStat"
                        and dep.get("div", 0) > 0
                    ):
                        self.spirit_payoffs.append((mod, dep["div"]))
        if found := re.fullmatch(r"Enemy(\w+)ResistEqualToYours", name):
            self.resist_payoffs[found[1]].append(mod)
        elif found := re.fullmatch(r"(\w+)DamageTakenAs(\w+)", name):
            if effect["type"] == "BASE" and all(
                d["key"].startswith("condition:AffectedBy")
                and not d.get("negated")
                and d.get("actor") in (None, "player")
                for d in effect["inputs"]
            ):
                self.shifts[found[1]].append(mod)
        elif found := re.fullmatch(r"(\w+)Resist", name):
            if (
                effect["type"] == "BASE"
                and not effect["inputs"]
                and _extreme(mod, lowest=True)[0] < 0
            ):
                self.penalties[found[1]].append(mod)
        elif name == "ReflectOppositeRing":
            self.mirrors.append(mod)
        elif found := re.fullmatch(r"(\w+)ChargesMax", name):
            if (
                effect["type"] == "BASE"
                and not effect["inputs"]
                and effect.get("value", 0) > 0
            ):
                self.supplies[found[1]].append(mod)
        elif found := re.fullmatch(
            r"Maximum(\w+)Charges(Is|Equals)Maximum(\w+)Charges", name
        ):
            source, dest = (
                (found[3], found[1]) if found[2] == "Is" else (found[1], found[3])
            )
            if not effect["inputs"]:
                self.edges[source].append((dest, mod))
        elif found := re.fullmatch(r"HaveMaximum(\w+)Charges", name):
            if not effect["inputs"]:
                self.activators[found[1]].append(mod)
        if goal_output and mod.matches_skill and effect.get("value", 0) > 0:
            for dep in effect["inputs"]:
                found = re.fullmatch(r"count:(\w+)Charge", dep["key"])
                if (
                    found
                    and dep["via"] == "Multiplier"
                    and not dep.get("actor")
                    and not dep.get("negated")
                ):
                    self.rewards[found[1]].append(mod)

    def spirit(self, wanted: Callable[..., bool]) -> Iterator[Puzzle]:
        providers = _distinct(
            sorted(self.spirit_sources, key=lambda m: -m.effect["value"])
        )
        for payoff, step in self.spirit_payoffs:
            for source in providers:
                if source.name == payoff.name or placements((payoff, source)) is None:
                    continue
                if wanted(payoff, source, extra=("Spirit", "정신력", "stat:Spirit")):
                    yield Puzzle(
                        (
                            Part(payoff, "payoff", payoff.inputs, (payoff.output,)),
                            Part(source, "supplier", (), ("stat:Spirit",)),
                        ),
                        spirit_step=step,
                    )

    def conversions(self, wanted: Callable[..., bool]) -> Iterator[Puzzle]:
        for element, payoffs in self.resist_payoffs.items():
            keys = (
                (element, "Elemental")
                if element in ("Fire", "Cold", "Lightning")
                else (element,)
            )
            shifts = _distinct(
                m
                for k in keys
                for m in self.shifts[k]
                if not m.output.endswith("As" + element)
            )
            amps = _distinct(
                sorted(
                    (
                        m
                        for k in keys
                        for m in self.penalties[k]
                        if m.row["kind"] == "unique"
                    ),
                    key=lambda m: _extreme(m, lowest=True)[0],
                )
            )
            labels = (
                "DamageTakenAs",
                element + "DamageTakenAsOther",
                "damage taken as",
                "conversion",
                "피해 전환",
            )
            if not wanted(*payoffs, *shifts, *amps, *self.mirrors, extra=labels):
                continue
            amounts = [_extreme(m, lowest=False)[0] for m in shifts]
            lanes = []
            for n in range(1, min(6, len(shifts)) + 1):
                for indices in combinations(range(len(shifts)), n):
                    total = sum(amounts[i] for i in indices)
                    if total < 100 or total - min(amounts[i] for i in indices) >= 100:
                        continue
                    group = [shifts[i] for i in indices]
                    grants = [
                        m.row.get("grantedKeystone") or m.row.get("itemKeystone")
                        for m in group
                    ]
                    if (
                        len({m.name for m in group}) != n
                        or placements(group) is None
                        or len([g for g in grants if g])
                        != len({g for g in grants if g})
                    ):
                        continue
                    for payoff in payoffs:
                        lanes.append(
                            self._amplified(
                                element, payoff, group, amps, labels, wanted
                            )
                        )
            yield from _round_robin(lanes)

    def _amplified(
        self,
        element: str,
        payoff: Modifier,
        shifts: list[Modifier],
        amps: list[Modifier],
        labels: tuple[str, ...],
        wanted: Callable[..., bool],
    ) -> Iterator[Puzzle]:
        auras = tuple(dict.fromkeys(k for m in shifts for k in m.inputs))
        layers = [
            Part(m, "conversion", m.inputs, (m.output,), _extreme(m, lowest=False)[1])
            for m in shifts
        ]
        resist = "stat:" + element + "Resist"
        for count in (1, 2):
            for negatives in combinations([*amps, *self.mirrors], count):
                if any(m in self.mirrors for m in negatives) and not any(
                    m.slot == "Ring 1" and m not in self.mirrors for m in negatives
                ):
                    continue
                mods = (payoff, *shifts, *negatives)
                if not 5 <= len(mods) + len(auras) <= 8 or len(
                    {m.name for m in mods}
                ) != len(mods):
                    continue
                if placements(mods) is None or not wanted(
                    *mods, extra=(*labels, *auras)
                ):
                    continue
                parts = [Part(payoff, "payoff", (resist,), (payoff.output,)), *layers]
                parts.extend(
                    Part(
                        m,
                        "amplifier",
                        (resist,) if m in self.mirrors else (),
                        (resist,),
                        _extreme(m, lowest=True)[1],
                    )
                    for m in negatives
                )
                yield Puzzle(tuple(parts), element=element, auras=auras)

    def _paths(
        self, root: str, path: tuple[tuple[str, Modifier], ...] = ()
    ) -> Iterator[tuple[tuple[str, Modifier], ...]]:
        current = path[-1][0] if path else root
        for dest, mod in self.edges[current]:
            if dest == root or any(dest == d or mod.name == m.name for d, m in path):
                continue
            extended = (*path, (dest, mod))
            yield extended
            if len(extended) < 3:
                yield from self._paths(root, extended)

    def charges(self, wanted: Callable[..., bool]) -> Iterator[Puzzle]:
        lanes = []
        rewards_by_charge = {
            name: _distinct(
                sorted(
                    values,
                    key=lambda m: (
                        len(m.effect["inputs"]) == 1,
                        m.effect["type"] == "MORE",
                        m.output in ("stat:Damage", "stat:Speed"),
                        m.strength,
                    ),
                    reverse=True,
                )
            )
            for name, values in self.rewards.items()
        }
        for root, suppliers in self.supplies.items():
            for path in self._paths(root):
                dest = path[-1][0]
                # 한도 등치만으로 대체 충전이 생기지는 않는다. 실제로 해당 카운터를 채우는 공급만 연결한다.
                for active in self.activators[dest]:
                    rewards = rewards_by_charge.get(dest, ())
                    lanes.append(
                        _round_robin(
                            [
                                self._charged(
                                    root, path, active, reward, suppliers, wanted
                                )
                                for reward in rewards
                            ]
                        )
                    )
        for plan in _round_robin(lanes):
            yield plan
            if len(plan.parts) >= 7:
                continue
            # 같은 충전에서 다른 출력을 얻는 두 번째 보상도 자체 모드 제거 실험을 거친다.
            primary = plan.parts[0]
            mods = [p.mod for p in plan.parts]
            names = {m.name for m in mods}
            for reward in rewards_by_charge[plan.charge]:
                if (
                    reward.output == primary.mod.output
                    or reward.name in names
                    or placements([*mods, reward]) is None
                ):
                    continue
                extra = Part(reward, "payoff", reward.inputs, (reward.output,))
                yield Puzzle((*plan.parts, extra), charge=plan.charge)
                break

    def _charged(
        self,
        root: str,
        path: tuple[tuple[str, Modifier], ...],
        active: Modifier,
        reward: Modifier,
        suppliers: list[Modifier],
        wanted: Callable[..., bool],
    ) -> Iterator[Puzzle]:
        dest = path[-1][0]
        counter = f"count:{dest}Charge"
        root_stat = f"stat:{root}ChargesMax"
        links = [reward, *(m for _, m in path), active]
        labels = (
            "charge",
            "charge chain",
            "충전",
            counter,
            root_stat,
            *(m.output for m in links),
        )
        if len({m.name for m in links}) != len(links) or placements(links) is None:
            return
        providers = _distinct(
            sorted(
                suppliers,
                key=lambda m: (
                    m.row["kind"] != "passive",
                    m.row["kind"] == "ascendancy",
                    -m.effect["value"],
                    m.name,
                ),
            )
        )
        if not wanted(*links, *providers, extra=labels):
            return
        for count in (1, 2):
            if not 5 <= len(links) + count <= 7:
                continue
            for supply in combinations_with_replacement(providers, count):
                if (
                    count == 2
                    and supply[0].name == supply[1].name
                    and not (
                        supply[0] is supply[1]
                        and (
                            supply[0].slot == "Ring 1"
                            or supply[0].row.get("weaponForm") in ("one-hand", "wand")
                        )
                    )
                ):
                    continue
                mods = [*links, *supply]
                if {s.name for s in supply}.intersection(
                    m.name for m in links
                ) or placements(mods) is None:
                    continue
                if not wanted(*mods, extra=labels):
                    continue
                parts = [Part(reward, "payoff", reward.inputs, (reward.output,))]
                parts.extend(Part(m, "supplier", (), (root_stat,)) for m in supply)
                previous = root_stat
                for name, bridge in path:
                    next_stat = f"stat:{name}ChargesMax"
                    parts.append(Part(bridge, "bridge", (previous,), (next_stat,)))
                    previous = next_stat
                parts.append(Part(active, "activator", (previous,), (counter,)))
                yield Puzzle(tuple(parts), charge=dest)
