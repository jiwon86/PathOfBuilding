"""Catalogue sources that can consume or supply the same native modifier input."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from itertools import zip_longest
from dataclasses import dataclass
from typing import Any

from pob_ai.search import STACKING_STATS, Goal

from .interactions import InteractionIndex
from ._synergy_puzzles import PuzzleIndex

RESERVED = ("condition:LowLife", "stat:LifeReserved", "stat:LifeReservedPercent")
GUARDS = ("stat:ChaosNotBypassEnergyShield", "stat:ChaosDamageTakenFromManaBeforeLife")
SHRINE_EFFECT = "stat:ShrineBuffEffect"
PER_EMPTY = "stat:FlaskChargesGeneratedPerEmptyFlask"
GENERATION = "stat:FlaskChargesGenerated"
UTILITY = "stat:UtilityFlaskChargesGenerated"
_HIT_DAMAGE = {
    element + bound
    for element in ("Physical", "Fire", "Cold", "Lightning", "Chaos")
    for bound in ("Min", "Max")
}


@dataclass
class Modifier:
    row: dict[str, Any]
    effect: dict[str, Any]
    matches_skill: bool

    @property
    def name(self) -> str:
        return self.row["name"]

    @property
    def output(self) -> str:
        return self.effect["stat"]

    @property
    def inputs(self) -> tuple[str, ...]:
        return tuple(
            d["key"]
            for d in self.effect["inputs"]
            if not d.get("negated") and d.get("actor") in (None, "player")
        )

    @property
    def slot(self) -> str | None:
        kind = self.row.get("itemType")
        if kind in ("Body Armour", "Helmet", "Gloves", "Boots", "Amulet", "Belt"):
            return kind
        if kind is None or kind == "Jewel":
            return None
        return {
            "Flask": "Flask 1",
            "Tincture": "Flask 1",
            "Ring": "Ring 1",
            "Shield": "Weapon 2",
            "Focus": "Weapon 2",
            "Charm": "Charm 1",
            "Quiver": "Weapon 2",
        }.get(kind, "Weapon 1")

    @property
    def item(self) -> dict[str, Any]:
        spec: dict[str, Any] = {"unique": self.name}
        selections = self.row.get("variantSelections")
        if selections:
            selected = next((s for s in selections if s["selected"]), selections[0])
            spec["variant_groups"] = {str(selected["group"]): selected["id"]}
            return spec
        variants = self.row.get("variants", ())
        if variants and (
            self.row.get("grantedKeystone") or not self.row.get("selected", True)
        ):
            variant = next(v for v in variants if not v.startswith(("Pre ", "Legacy")))
            if self.row.get("altVariantSlots"):
                spec["alt_variants"] = [variant]
            else:
                spec["variant"] = variant
        return spec

    @property
    def strength(self) -> tuple[bool, bool, bool, float]:
        return (
            self.matches_skill,
            self.effect["type"] == "MORE",
            self.row.get("nodeType") == "Keystone",
            abs(_num(self.effect.get("value"), 0.0)),
        )

    def fits_with(self, other: Modifier) -> bool:
        if self.name == other.name:
            return False
        if {self.slot, other.slot} == {"Weapon 1", "Weapon 2"}:
            main, off = (self, other) if self.slot == "Weapon 1" else (other, self)
            form = main.row.get("weaponForm")
            return (
                form == "bow"
                if off.row.get("weaponForm") == "quiver"
                else form in ("one-hand", "wand")
            )
        if self.slot != other.slot or self.slot in (None, "Ring 1"):
            return True
        form = self.row.get("weaponForm")
        return (
            self.slot == "Weapon 1"
            and form in ("one-hand", "wand")
            and form == other.row.get("weaponForm")
        )


def _num(value: Any, default: float) -> float:
    """PoB Lua에서 숫자 문자열(예: '7')로 올 수 있는 수치 필드를 안전하게 실수로 변환한다."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return default
    return default


def _stack_strength(
    pair: tuple[Modifier, dict[str, Any]],
    hit_outputs: set[str],
) -> tuple[bool, bool, bool, bool, float]:
    payoff, dep = pair
    value = _num(payoff.effect.get("value"), 0.0)
    percent = _num(dep.get("percent"), 1.0)
    div = _num(dep.get("div"), 1.0)
    return (
        payoff.row["kind"] == "support" or bool(payoff.effect.get("skillFlags")),
        not any(
            k.startswith("condition:") and "{Hand}" not in k for k in payoff.inputs
        ),
        payoff.output.removeprefix("stat:") in _HIT_DAMAGE,
        payoff.output in hit_outputs,
        value * percent / (div if div != 0.0 else 1.0),
    )


def _relevant(output: str, goal: Goal) -> bool:
    stat = output.removeprefix("stat:")
    if stat in goal.maximize:
        return True
    if any("DPS" in k or "Damage" in k for k in goal.maximize):
        if stat in _HIT_DAMAGE or any(
            k in stat for k in ("Damage", "Crit", "Speed", "Penetration")
        ):
            return True
    return "TotalEHP" in goal.maximize and any(
        k in stat
        for k in ("EnergyShield", "Life", "Armour", "Evasion", "Block", "DamageTaken")
    )


class Graph:
    def __init__(
        self,
        index: InteractionIndex,
        goal: Goal,
        query: str | None,
        topic: str | None,
        skill_flags: set[str],
        hit_outputs: set[str],
    ):
        self.hit_outputs = hit_outputs
        self.outputs: dict[str, list[Modifier]] = defaultdict(list)
        self.payoffs: dict[str, list[Modifier]] = defaultdict(list)
        self.scaling: dict[str, list[tuple[Modifier, dict[str, Any]]]] = defaultdict(
            list
        )
        self.converters: list[Modifier] = []
        self.puzzles = PuzzleIndex()
        self.no_flasks: set[str] = set()
        self.matches = [
            (text.casefold(), {r["name"] for r in index.modifier_rows(text)})
            for text in (query, topic)
            if text
        ]
        for row in index.modifier_rows():
            if row["kind"] not in ("unique", "support") and row.get("nodeType") not in (
                "Keystone",
                "Notable",
            ):
                continue
            if not row.get("selected", True) and not any(
                not v.startswith(("Pre ", "Legacy")) for v in row.get("variants", ())
            ):
                continue
            if (
                row.get("variantGroups")
                and not row.get("selected")
                and not row.get("variantSelections")
            ):
                continue
            for effect in row["effects"]:
                if effect.get("within"):
                    continue
                mod = Modifier(
                    row, effect, skill_flags.issuperset(effect.get("skillFlags", ()))
                )
                versions = row.get("versions", ())
                if (not versions or "Current" in versions) and not any(
                    "(Pre " in selector for selector in mod.item.get("alt_variants", ())
                ):
                    self.puzzles.add(mod, _relevant(mod.output, goal))
                if row.get("itemKeystone") or (effect.get("value") or 0) < 0:
                    continue
                if (
                    row.get("selected", True)
                    and mod.matches_skill
                    and _relevant(mod.output, goal)
                ):
                    for dep in effect["inputs"]:
                        if (
                            dep["via"] in ("PerStat", "PercentStat")
                            and dep["key"].removeprefix("stat:") in STACKING_STATS
                            and dep.get("actor") in (None, "player", "parent")
                            and not dep.get("list")
                            and not dep.get("negated")
                            and all(
                                d["key"].split(":")[1] in skill_flags
                                for d in effect["inputs"]
                                if d["key"] in ("skillType:Attack", "skillType:Spell")
                            )
                        ):
                            self.scaling[dep["key"]].append((mod, dep))
                if row["kind"] == "support":
                    continue
                self.outputs[mod.output].append(mod)
                if effect.get("reservesLife") and row.get("selected", True):
                    self.converters.append(mod)
                if any(
                    (d["key"] == "condition:UsingFlask" and d.get("negated"))
                    or d["key"] == "condition:AffectedByNoFlasks"
                    for d in effect["inputs"]
                ):
                    self.no_flasks.add(mod.name)
                if _relevant(mod.output, goal) or mod.output == SHRINE_EFFECT:
                    for dep in mod.inputs:
                        self.payoffs[dep].append(mod)

    def wanted(self, *mods: Modifier, extra: Iterable[str] = ()) -> bool:
        names = {m.name for m in mods} | set(extra)
        return all(
            names.intersection(matches) or any(text in s.casefold() for s in names)
            for text, matches in self.matches
        )

    def distinct(self, mods: list[Modifier]) -> Iterator[Modifier]:
        seen = set()
        for mod in sorted(mods, key=lambda m: m.strength, reverse=True):
            key = (mod.name, str(mod.item), mod.row.get("nodeId"))
            if key not in seen:
                seen.add(key)
                yield mod

    def shrine_pairs(self) -> Iterator[tuple[Modifier, Modifier]]:
        grants = [
            m
            for key, sources in self.outputs.items()
            if key.startswith("condition:") and "Shrine" in key
            for m in sources
        ]
        by_source: dict[tuple[str, str], list[tuple[Modifier, Modifier]]] = defaultdict(
            list
        )
        for payoff in self.distinct(self.outputs[SHRINE_EFFECT]):
            for grant in self.distinct(grants):
                if payoff.name != grant.name and self.wanted(payoff, grant):
                    by_source[payoff.name, grant.name].append((payoff, grant))
        for variants in zip_longest(*by_source.values()):
            yield from (pair for pair in variants if pair is not None)

    def stacks(
        self, usable: Callable[[Modifier], bool]
    ) -> Iterator[tuple[Modifier, dict[str, Any], list[Modifier]]]:
        """스케일링 종류와 보상 소스를 순회해 한 아이템이 조사 예산을 독점하지 않게 한다."""
        lanes = []
        primary = (
            "stat:Str",
            "stat:Dex",
            "stat:Int",
            "stat:ManaUnreserved",
            "stat:EnergyShield",
            "stat:Mana",
        )
        for key in sorted(
            self.scaling,
            key=lambda k: primary.index(k) if k in primary else len(primary),
        ):
            effects = self.scaling[key]
            providers = [
                m
                for m in self.outputs[key.removesuffix("Unreserved")]
                if m.row.get("selected", True)
                and (m.slot or m.row.get("itemType") == "Jewel")
                and m.slot != "Flask 1"
                and not m.inputs
                and (m.effect.get("value") or 0) > 0
                and m.effect["type"] in ("BASE", "INC", "MORE")
            ]
            flat = [
                m
                for m in self.distinct(
                    [m for m in providers if m.effect["type"] == "BASE"]
                )
                if usable(m)
            ]
            percent = [
                m
                for m in self.distinct(
                    [m for m in providers if m.effect["type"] != "BASE"]
                )
                if usable(m)
            ]
            converters = [
                m
                for m in self.distinct(
                    [
                        m
                        for m in self.outputs[key.removesuffix("Unreserved")]
                        if m.row.get("selected", True)
                        and m.row["kind"] == "unique"
                        and any(
                            d["via"] == "RadiusConversion"
                            or (
                                d["via"] == "PerStat"
                                and d["key"].removeprefix("stat:") in STACKING_STATS
                            )
                            for d in m.effect["inputs"]
                        )
                    ]
                )
                if usable(m)
            ]
            by_payoff = []
            seen = set()
            for p, dep in sorted(
                effects,
                key=lambda p: _stack_strength(p, self.hit_outputs),
                reverse=True,
            ):
                if p.name in seen or p.row.get("itemType") == "Jewel" or not usable(p):
                    continue
                seen.add(p.name)
                candidates = []
                for supplier in (m for m in flat if p.fits_with(m)):
                    amp = next(
                        (
                            m
                            for m in percent
                            if m.name not in (p.name, supplier.name)
                            and m.slot not in (p.slot, supplier.slot)
                        ),
                        None,
                    )
                    for group in ([supplier], [supplier, amp] if amp else []):
                        if group and self.wanted(
                            p, *group, extra=(key, key.removeprefix("stat:"))
                        ):
                            candidates.append((p, dep, group))
                    if len(candidates) >= 6:
                        break
                for supplier in (*converters, *percent):
                    if p.fits_with(supplier) and self.wanted(p, supplier, extra=(key,)):
                        candidates.append((p, dep, [supplier]))
                if p.row.get("weaponForm") in ("one-hand", "wand"):
                    offhand = next((m for m in providers if m.name == p.name), None)
                    if offhand:
                        for supplier in flat:
                            if supplier.slot not in (
                                "Weapon 1",
                                "Weapon 2",
                            ) and self.wanted(p, supplier, extra=(key,)):
                                candidates.append((p, dep, [supplier, offhand]))
                                break
                if candidates:
                    by_payoff.append(candidates)
            if by_payoff:
                lanes.append(
                    [entry for row in zip_longest(*by_payoff) for entry in row if entry]
                )
        for row in zip_longest(*lanes):
            yield from (entry for entry in row if entry)

    def direct_pairs(self) -> Iterator[tuple[Modifier, Modifier, str]]:
        groups = []
        for key, consumers in self.payoffs.items():
            if key in RESERVED or "Shrine" in key:
                continue
            providers = list(self.outputs.get(key, ()))
            if key.startswith("count:") and key.endswith("Charge"):
                name = key.split(":")[1]
                providers.extend(self.outputs.get("stat:" + name + "sMin", ()))
            if not providers:
                continue

            def shortlist(mods: list[Modifier]) -> list[Modifier]:
                candidates = list(self.distinct(mods))
                return [
                    m
                    for i, m in enumerate(candidates)
                    if i < 5 or (self.matches and self.wanted(m))
                ][:25]

            pairs = [
                (p, e, key)
                for p in shortlist(consumers)
                for e in shortlist(providers)
                if p.name != e.name
                and (not p.slot or p.slot != e.slot or p.slot in ("Ring 1", "Weapon 1"))
                and not e.inputs
                and self.wanted(p, e)
            ]
            if pairs:
                groups.append(pairs)
        groups.sort(key=lambda group: group[0][0].strength, reverse=True)
        # 서로 다른 입력을 한 차례씩 먼저 조사한다.
        for i in range(max(map(len, groups), default=0)):
            for group in groups:
                if i < len(group):
                    yield group[i]
