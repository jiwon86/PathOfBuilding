"""Find mechanic references in the current allocation, equipment and socketed skills."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pob_ai.engine import Engine

from .keyword_definitions import KEYWORD_LINK

_ITEM_PROPERTIES = {
    "armour": "Armour",
    "evasion": "Evasion",
    "energyShield": "Energy Shield",
    "ward": "Ward",
    "blockChance": "Chance to Block",
    "critChance": "Critical Strike Chance",
}


@dataclass
class MechanicReferences:
    sources: dict[str, list[str]] = field(
        default_factory=lambda: {"tree": [], "items": [], "skills": []}
    )
    same_line: Counter[str] = field(default_factory=Counter)


def _skill_lines(tooltip: dict[str, Any]) -> Iterable[str]:
    for effect in (tooltip, tooltip.get("secondary")):
        if not effect:
            continue
        yield effect.get("description") or ""
        yield effect.get("tagString") or ""
        for section in effect.get("statSets", ()):
            for stat in section["stats"]:
                yield stat["text"]


def mechanic_references(
    engine: Engine, keyword_ids: list[str], entries: Mapping[str, Any]
) -> dict[str, MechanicReferences]:
    """Count each matching source once and keep its native name for display."""
    wanted = set(keyword_ids)
    references = {key: MechanicReferences() for key in keyword_ids}
    alias_ids: dict[str, str | None] = {}
    for key, row in entries.items():
        if not row.get("autoMatch"):
            continue
        for alias in row["aliasesEn"]:
            name = alias.casefold()
            if alias_ids.setdefault(name, key) != key:
                alias_ids[name] = None
    # Match the complete stat term, e.g. Heavy Stun before Stun, even when only the
    # shorter term was asked about. Explicit native IDs take precedence over prose.
    phrases = sorted(alias_ids, key=len, reverse=True)
    pattern = (
        re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, phrases)) + r")(?!\w)", re.I)
        if phrases
        else None
    )

    def record(kind: str, name: str, lines: Iterable[str]) -> None:
        matched = {
            key
            for key in keyword_ids
            if name.casefold() == entries[key]["termEn"].casefold()
        }
        for line in lines:
            mentions = {m[1] for m in KEYWORD_LINK.finditer(line) if m[1] in entries}
            if pattern:
                for match in pattern.finditer(KEYWORD_LINK.sub(" ", line)):
                    key = alias_ids.get(match[0].casefold())
                    if key is not None:
                        mentions.add(key)
            for key in wanted & mentions:
                matched.add(key)
                references[key].same_line.update(mentions - {key})
        for key in matched:
            references[key].sources[kind].append(name)

    nodes = engine.nodes(allocated=True)
    # PoB은 화면에서 고른 세트가 아니라 주 스킬 그룹이 정한 계산 세트의 패시브만 적용한다.
    weapon_set = (
        engine.summary()["calculationWeaponSet"]
        if any(n.get("allocMode") for n in nodes)
        else None
    )
    for node in nodes:
        if node.get("allocMode") in (None, weapon_set) and node["stats"]:
            record("tree", node["name"], node["stats"])

    slots = engine.item_slots()
    inactive_slots = {slot["name"] for slot in slots if not slot["active"]}
    for slot in slots:
        item = slot.get("item")
        if not item or not slot["active"]:
            continue
        lines = [
            line
            for field in (
                "implicits",
                "explicits",
                "enchantModifiers",
                "runeModifiers",
                "grantedSkills",
            )
            for line in item.get(field, ())
        ]
        for prop, value in (item.get("properties") or {}).items():
            if prop in _ITEM_PROPERTIES and value:
                lines.append(_ITEM_PROPERTIES[prop])
        record("items", item["name"], lines)

    groups = engine.get_skills(include_tooltips=True, include_support_state=True)[
        "groups"
    ]
    for group in groups:
        if not group["enabled"] or group.get("slot") in inactive_slots:
            continue
        for gem in group["gems"]:
            if (
                gem["enabled"]
                and not gem.get("error")
                and gem.get("supported") is not False
            ):
                record("skills", gem["name"], _skill_lines(gem.get("tooltip") or {}))
    return references
