"""현재 트리에 할당한 패시브 원문으로 용병의 장비와 전투 규칙을 판독한다."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from collections.abc import Iterable, Mapping
from typing import Any


class CompanionError(ValueError):
    """두 캐릭터를 요청한 조건에서 실제로 계산할 수 없다."""


class IneligiblePair(CompanionError):
    """이 장비·패시브·스킬 조합은 계산 가능한 후보가 될 수 없다."""


_SLOTS = {
    "Weapons": ("Weapon 1", "Weapon 2"),
    "Shields": ("Weapon 2",),
    "Quivers": ("Weapon 2",),
    "Rings": ("Ring 1", "Ring 2"),
    "Helmets": ("Helmet",),
    "Amulets": ("Amulet",),
    "Gloves": ("Gloves",),
    "Belts": ("Belt",),
    "Boots": ("Boots",),
}


@dataclass
class MercenaryRules:
    unique_slots: set[str] = field(default_factory=set)
    permanent_hire: bool = False
    damage_per_unique: int = 0
    damage_increase: int = 0
    life_increase: int = 0
    aura_effect: int = 0
    taunt_on_hit: bool = False
    hit_transfer: int = 0
    recoup: int = 0
    link_death_safe: bool = False
    infinite_attachment: bool = False

    @classmethod
    def from_nodes(cls, nodes: Iterable[Mapping[str, Any]]) -> MercenaryRules:
        result = cls()
        for node in nodes:
            if node.get("ascendancy") != "Luminary" or not node.get("allocated"):
                continue
            line = " ".join(node["stats"])
            result.permanent_hire |= "hire a Mercenary permanently" in line
            result.link_death_safe |= "the Link owner does not also die" in line
            result.infinite_attachment |= "infinite Attachment Duration" in line
            result.taunt_on_hit |= "Mercenary Taunts on Hit" in line
            if match := re.search(
                r"Mercenary can equip Unique (.*?)(?: Your |$)", line
            ):
                for kind in re.split(r", | and ", match[1]):
                    if kind not in _SLOTS:
                        raise CompanionError(
                            f"unknown mercenary unique equipment kind: {kind}"
                        )
                    result.unique_slots.update(_SLOTS[kind])
            for attr, pattern in (
                (
                    "damage_per_unique",
                    r"Minions deal (\d+)% more Damage for each Unique",
                ),
                ("damage_increase", r"Minions deal (\d+)% increased Damage"),
                ("life_increase", r"Minions have (\d+)% increased maximum Life"),
                (
                    "aura_effect",
                    r"Mercenary has (\d+)% increased effect of Non-Curse Auras",
                ),
                ("hit_transfer", r"higher than your own, (\d+)% of Damage from Hits"),
                (
                    "recoup",
                    r"lower than your own, (\d+)% of Damage they take is Recouped",
                ),
            ):
                if value := re.search(pattern, line):
                    setattr(result, attr, getattr(result, attr) + int(value[1]))
        if not result.permanent_hire:
            raise CompanionError(
                "the Luminary must allocate the passive that allows permanent hire"
            )
        return result

    def unique_equipment(self, slots: Iterable[Mapping[str, Any]]) -> dict[str, str]:
        uniques = {}
        for slot in slots:
            item = slot.get("item")
            if not item or not slot["active"]:
                continue
            name = slot["name"].removesuffix(" Swap")
            if item["rarity"] in ("UNIQUE", "RELIC") and name in self.unique_slots:
                uniques[name] = item["name"]
            elif item["rarity"] != "RARE":
                raise IneligiblePair(
                    f"{name} cannot equip {item['rarity']} {item['name']} with these passives"
                )
        return uniques

    def modifiers(
        self, unique_count: int, penalty: int | None, recoup: int
    ) -> list[str]:
        lines: list[str] = []
        for value, stat, minion in (
            (self.life_increase, "increased maximum Life", "have"),
            (self.damage_increase, "increased Damage", "deal"),
            (self.damage_per_unique * unique_count, "more Damage", "deal"),
            (penalty, "less Damage", "deal"),
        ):
            if value:
                lines.extend((f"{value}% {stat}", f"Minions {minion} {value}% {stat}"))
        if self.aura_effect:
            lines.append(
                f"{self.aura_effect}% increased effect of Non-Curse Auras from your Skills"
            )
        if recoup:
            lines.append(f"{recoup}% of Damage taken Recouped as Life")
        return lines
