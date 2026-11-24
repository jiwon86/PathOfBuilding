"""용병의 희귀 장비와 슬롯 해금으로 경쟁할 수 있는 고유 장비 후보."""

from __future__ import annotations

from collections.abc import Iterable
import re
from typing import Any
from pob_ai.engine import Engine


# 출발 장비에는 게임에 존재하는 베이스와 해당 베이스에 실제로 붙는 접사만 사용한다.
_BASES = {
    "Weapon 1": (
        "Sage Wand",
        ("WeaponSpellDamage", "ManaRegeneration", "IncreasedCastSpeed"),
    ),
    "Weapon 2": (
        "Fossilised Spirit Shield",
        ("IncreasedLife", "AllResistances", "ManaRegeneration"),
    ),
    "Body Armour": (
        "Simple Robe",
        ("IncreasedLife", "Intelligence", "LightningResistance", "FireResistance"),
    ),
    "Helmet": (
        "Great Crown",
        ("IncreasedLife", "Strength", "ColdResistance", "ChaosResistance"),
    ),
    "Gloves": (
        "Samite Gloves",
        ("IncreasedLife", "Dexterity", "ColdResistance", "LightningResistance"),
    ),
    "Boots": (
        "Silk Slippers",
        ("IncreasedLife", "ColdResistance", "FireResistance", "LightningResistance"),
    ),
    "Ring 1": (
        "Amethyst Ring",
        ("IncreasedLife", "Dexterity", "AllResistances", "ManaRegeneration"),
    ),
    "Ring 2": (
        "Amethyst Ring",
        ("IncreasedLife", "Strength", "AllResistances", "ManaRegeneration"),
    ),
    "Amulet": (
        "Citrine Amulet",
        ("IncreasedLife", "AllAttributes", "AllResistances", "ManaRegeneration"),
    ),
    "Belt": (
        "Heavy Belt",
        ("IncreasedLife", "Strength", "FireResistance", "ChaosResistance"),
    ),
}


def rare(engine: Engine, slot: str, tier: int = 2) -> dict[str, Any]:
    base, groups = _BASES[slot]
    spec: dict[str, Any] = {"base": base, "itemLevel": 77}
    affixes = engine.affixes(spec)["affixes"]
    for group in groups:
        matches = sorted(
            (
                a
                for a in affixes
                if a["group"] == group and a["level"] <= spec["itemLevel"]
            ),
            key=lambda a: a["level"],
            reverse=True,
        )
        if matches:
            mod = matches[min(tier, len(matches)) - 1]
            key = "prefixes" if mod["type"] == "Prefix" else "suffixes"
            spec.setdefault(key, []).append({"mod": mod["id"]})
    return {"craft": spec}


def start_actor(engine: Engine, *, leader: bool) -> None:
    """기본 비교에 사용하는 90레벨 희귀 장비 주문 캐릭터."""
    engine.new_build("Luminary leader" if leader else "Mercenary spellcaster model")
    if leader:
        engine.set_class("Scion", "Luminary")
    else:
        engine.set_class("Templar")
    engine.set_level(90)
    for slot in _BASES:
        engine.equip(slot, **rare(engine, slot))
    nodes = {
        n["name"]: n["id"]
        for n in engine.nodes(types=["Notable"])
        if not n.get("ascendancy")
    }
    for notable in (
        "Deep Wisdom",
        "Practical Application",
        "Heart and Soul",
        "Discipline and Training",
    ):
        engine.allocate(nodes[notable])
    skill = "Flame Link" if leader else "Arc"
    engine.set_skills([{"slot": "Helmet", "gems": [{"name": skill, "level": 16}]}])
    if not leader:
        engine.add_skill_groups(
            [{"slot": "Gloves", "gems": [{"name": "Clarity", "level": 12}]}]
        )


def _catalogue_rank(row: dict[str, Any], leader: bool) -> float:
    score = 0.0
    weights = (
        ((r"Light Radius", 4), (r"maximum Life", 1), (r"Mana Regeneration", 1))
        if leader
        else (
            (
                r"(?:increased|more) (?:Spell|Elemental|Lightning|Fire|Cold|Attack|Physical) Damage",
                1,
            ),
            (r"(?:Cast|Attack) Speed", 2),
            (r"Level of all .*Skill Gems", 35),
            (r"Damage to (?:Spells|Attacks)", 1),
            (r"maximum Life", 0.2),
        )
    )
    unsupported = set(row["unsupported"])
    for line in (*row["implicits"], *row["explicits"]):
        if line in unsupported:
            continue
        for pattern, weight in weights:
            if re.search(pattern, line, flags=re.I) and "reduced " not in line.lower():
                numbers = re.findall(r"\d+(?:\.\d+)?", line)
                score += min(200, max(map(float, numbers), default=1)) * weight
    return score


def gear_options(
    engine: Engine, slots: Iterable[str], *, leader: bool
) -> dict[str, list[dict[str, Any]]]:
    level = engine.summary()["level"]
    worn = {s["name"]: s.get("item", {}).get("type") for s in engine.item_slots()}
    result = {}
    for slot in slots:
        candidates = [
            (rank, row)
            for row in engine.uniques(slot=slot, text=True, choices=True)
            if row["levelReq"] <= level
            and not row["choices"].get("legacy")
            and (rank := _catalogue_rank(row, leader)) > 0
        ]
        candidates.sort(key=lambda pair: (-pair[0], pair[1]["title"]))
        ranked = [row for _, row in candidates]
        choices: list[str] = []
        if leader:
            # 시야를 올리는 같은 종류 무기도 명중·생명력 등의 높은 원시 수치에 밀리지 않게 한다.
            bright = [
                r
                for r in ranked
                if any(
                    line.lower().endswith("% increased light radius")
                    and line not in r["unsupported"]
                    for line in (*r["implicits"], *r["explicits"])
                )
            ]
            bright.sort(key=lambda r: r["type"] != worn.get(slot))
            choices.extend(r["title"] for r in bright[:2])
        choices.extend(r["title"] for r in ranked)
        # 모델링된 옵션만 순위를 매기고, 미지원 부가 옵션은 최종 파티 점수에 더하지 않는다.
        result[slot] = [
            *({"unique": title} for title in list(dict.fromkeys(choices))[:4]),
            rare(engine, slot, tier=1),
        ]
    return result
