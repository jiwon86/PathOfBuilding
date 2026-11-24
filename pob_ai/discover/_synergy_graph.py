"""Catalogue sources that can consume or supply the same native modifier input."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator
from itertools import zip_longest
from dataclasses import dataclass
from typing import Any

from pob_ai.search import Goal

from .interactions import InteractionIndex

RESERVED = ("condition:LowLife", "stat:LifeReserved", "stat:LifeReservedPercent")
GUARDS = ("stat:ChaosNotBypassEnergyShield", "stat:ChaosDamageTakenFromManaBeforeLife")
SHRINE_EFFECT = "stat:ShrineBuffEffect"
PER_EMPTY = "stat:FlaskChargesGeneratedPerEmptyFlask"
GENERATION = "stat:FlaskChargesGenerated"
UTILITY = "stat:UtilityFlaskChargesGenerated"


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
            "Quiver": "Weapon 2",
        }.get(kind, "Weapon 1")

    @property
    def item(self) -> dict[str, Any]:
        spec: dict[str, Any] = {"unique": self.name}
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
            abs(self.effect.get("value") or 0),
        )


def _relevant(output: str, goal: Goal) -> bool:
    stat = output.removeprefix("stat:")
    if stat in goal.maximize:
        return True
    if any("DPS" in k or "Damage" in k for k in goal.maximize):
        if any(k in stat for k in ("Damage", "Crit", "Speed", "Penetration")):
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
    ):
        self.outputs: dict[str, list[Modifier]] = defaultdict(list)
        self.payoffs: dict[str, list[Modifier]] = defaultdict(list)
        self.converters: list[Modifier] = []
        self.no_flasks: set[str] = set()
        self.matches = [
            (text.casefold(), {r["name"] for r in index.modifier_rows(text)})
            for text in (query, topic)
            if text
        ]
        for row in index.modifier_rows():
            if row["kind"] != "unique" and row.get("nodeType") not in (
                "Keystone",
                "Notable",
            ):
                continue
            if not row.get("selected", True) and not any(
                not v.startswith(("Pre ", "Legacy")) for v in row.get("variants", ())
            ):
                continue
            for effect in row["effects"]:
                if effect.get("within") or (effect.get("value") or 0) < 0:
                    continue
                mod = Modifier(
                    row, effect, skill_flags.issuperset(effect.get("skillFlags", ()))
                )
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
