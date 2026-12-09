"""Infer automatic keyword aliases from published PoE2 stat links."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from typing import Any


_LINK = re.compile(r"\[([A-Za-z0-9_-]+)(?:\|([^\[\]|]+))?\]")
_HANGUL = re.compile(r"[가-힣]")
_LANGUAGES = (("English", "En"), ("Korean", "Ko"))
_GENERIC_ALIASES = frozenset(
    {
        "activate",
        "activated",
        "area",
        "blue",
        "break",
        "breaks",
        "broken",
        "conditional",
        "connected",
        "contribute",
        "contributes",
        "crystal",
        "damage",
        "effect",
        "extra",
        "gain",
        "gained",
        "ignore",
        "killed",
        "level",
        "levels",
        "life",
        "lose",
        "magic",
        "magnitude",
        "magnitudes",
        "mana",
        "maximum",
        "modifier",
        "modifiers",
        "natural",
        "normal",
        "primed",
        "purple",
        "rare",
        "red",
        "rerolled",
        "retaliate",
        "skill",
        "skills",
        "small",
        "spread",
        "spreads",
        "sustain",
        "total",
        "twice",
        "type",
        "weapons",
        "강도",
        "레벨",
        "마나",
        "마법",
        "모든",
        "무기",
        "무도",
        "반영",
        "범위",
        "보복",
        "생명력",
        "속성",
        "스킬",
        "시전",
        "아이템",
        "얼음",
        "일반",
        "장착",
        "주입",
        "총",
        "최대값",
        "추가",
        "피해",
        "활성화",
        "획득",
        "훼손",
        "희귀",
    }
)
# 시즌·아틀라스·지도·인카운터·몬스터·화폐 등 빌드 스탯/스킬 문맥과 무관한 키워드 자동 강조 제외 목록
_NON_BUILD_PREFIXES = (
    "Contains",
    "BreachHive",
    "UniqueShrine",
    "Foretold",
    "Obelisk",
    "Monster",
)
_NON_BUILD_AUTO_MATCH_IDS = frozenset(
    {
        "AbyssalDepths",
        "AdditionalRareMonster",
        "AzmeriSpirit",
        "BetterCurrencyMinimumLevel",
        "Biome",
        "BrokenFace",
        "Catalyst",
        "CoalescedCorruption",
        "Delirious",
        "DistilledEmotion",
        "Essence",
        "FracturingMirror",
        "FragmentedMirror",
        "Gigantic",
        "ImmuredFury",
        "IrradiatedNonAtlas",
        "LimitedRespawn",
        "MapBoss",
        "MarkofAbyssalLord",
        "NaturalSpawn",
        "Omen",
        "Pack",
        "Power",
        "PowerfulMapBoss",
        "PrecursorTower",
        "RogueExile",
        "Runic",
        "Shrine",
        "SoulEaterMonster",
        "SpiritPossessed",
        "StoneSummoningCircle",
        "Strongbox",
        "Tablet",
        "UniqueCulture",
        "UnstableDesecration",
        "Waystone",
    }
)
# stat_translations에는 없지만 스킬·전직·아이템 설명에 직접 등장하는 고유 메커니즘 키워드
_SKILL_MECHANIC_AUTO_MATCH_IDS = frozenset(
    {
        "AncientBlooms",
        "BindingChains",
        "Bloodstained",
        "Brittle",
        "BrokenStance",
        "Buckler",
        "LightningAilment",
        "MoltenFissure",
        "PhasedForm",
        "Premitigation",
        "PrimedStun",
        "RageLeech",
        "RivenArmour",
        "SunderedArmour",
        "Suppress",
        "ThornyGround",
        "Unleash",
        "Volatiles",
        "Werewolf",
        "Whirlwind",
        "WitheringGround",
        "Wyvern",
    }
)
# 특정 키워드에서만 문맥 왜곡·오탐을 일으키는 파생 별칭 차단 목록(소문자 기준)
_BLOCKED_KEYWORD_ALIASES: dict[str, frozenset[str]] = {
    "ElementalArchon": frozenset({"원소 주문"}),
    "NatureArchon": frozenset({"식물 스킬"}),
    "Stun": frozenset({"기절 준비 완료"}),
    "Charges": frozenset({"frenzy"}),
    "Fork": frozenset({"갈라진", "갈라지는", "갈라지거나"}),
    "LifeRecharge": frozenset({"recharges"}),
    "NonStackingEffect": frozenset({"over four seconds"}),
    "Resistances": frozenset({"area penalties"}),
    "WeaponSets": frozenset({"seapon set"}),
    "UniqueArrowModifierChain": frozenset({"crescendo"}),
    "UniqueArrowModifierCrit": frozenset({"diamond"}),
    "UniqueArrowModifierPierceReturn": frozenset({"reversing"}),
    "UniqueArrowModifierRarity": frozenset({"covetous"}),
    "UniqueArrowModifierSplit": frozenset({"splinter"}),
    "UniqueArrowModifierStun": frozenset({"blunt"}),
    "DamageTypes": frozenset({"모든 피해"}),
    "MaximumTotal": frozenset({"a maximum of 75"}),
    "Abyssalify": frozenset({"보존된 뼈"}),
}


def _is_non_build_keyword(keyword_id: str, row: Mapping[str, Any]) -> bool:
    """시즌·아틀라스·몬스터·미사용(DNT) 등 일반 빌드 툴팁 자동 강조 대상이 아닌 키워드를 판별한다."""
    term_en = row.get("termEn")
    def_en = row.get("definitionEn")
    if isinstance(term_en, str) and term_en.strip().startswith("[DNT"):
        return True
    if isinstance(def_en, str) and def_en.strip().startswith("DNT"):
        return True
    return keyword_id in _NON_BUILD_AUTO_MATCH_IDS or keyword_id.startswith(
        _NON_BUILD_PREFIXES
    )


def _stat_lines(payload: Any) -> Iterator[tuple[str, str]]:
    if not isinstance(payload, list):
        return
    for row in payload:
        if not isinstance(row, dict):
            continue
        ids = row.get("ids")
        if (
            not isinstance(ids, list)
            or not ids
            or not all(isinstance(stat_id, str) and stat_id for stat_id in ids)
        ):
            continue
        for source, suffix in _LANGUAGES:
            variants = row.get(source)
            if not isinstance(variants, list):
                continue
            for variant in variants:
                line = variant.get("string") if isinstance(variant, dict) else None
                if isinstance(line, str) and line.strip():
                    yield suffix, line


def has_stat_keyword_rows(payload: Any) -> bool:
    """Whether a stat file contains a usable translation variant."""
    return next(_stat_lines(payload), None) is not None


def _safe_alias(value: Any, suffix: str, *, is_title: bool = False) -> str | None:
    if not isinstance(value, str):
        return None
    alias = value.strip()
    if (
        not alias.isprintable()
        or not any(char.isalpha() for char in alias)
        or any(char in alias for char in "[]{}<>")
        or alias.casefold() in _GENERIC_ALIASES
        or (not is_title and any(char.isdigit() for char in alias))
        or (suffix == "Ko" and not _HANGUL.search(alias))
    ):
        return None
    return alias


def apply_keyword_aliases(
    entries: dict[str, dict[str, Any]], stat_payloads: Iterable[Any]
) -> dict[str, list[str]]:
    """안전한 별칭을 부여하고 영문 원문으로 판별해야 하는 한국어 동음이의어 목록을 반환한다."""
    aliases: dict[str, dict[str, dict[str, str]]] = {
        suffix: {keyword_id: {} for keyword_id in entries} for _, suffix in _LANGUAGES
    }
    stat_keywords: set[str] = set()
    non_build_ids = {
        keyword_id
        for keyword_id, row in entries.items()
        if _is_non_build_keyword(keyword_id, row)
    }

    def add_alias(
        keyword_id: str, suffix: str, value: Any, *, is_title: bool = False
    ) -> None:
        if alias := _safe_alias(value, suffix, is_title=is_title):
            blocked = _BLOCKED_KEYWORD_ALIASES.get(keyword_id)
            if blocked and alias.casefold() in blocked:
                return
            aliases[suffix][keyword_id].setdefault(alias.casefold(), alias)

    for keyword_id, row in entries.items():
        for _, suffix in _LANGUAGES:
            add_alias(keyword_id, suffix, row.get(f"term{suffix}"), is_title=True)

    for payload in stat_payloads:
        for suffix, line in _stat_lines(payload):
            for keyword_id, display in _LINK.findall(line):
                if keyword_id in entries and keyword_id not in non_build_ids:
                    stat_keywords.add(keyword_id)
                    add_alias(keyword_id, suffix, display or keyword_id)

    # 스탯 번역 파일에 없지만 스킬 설명에 등장하는 고유 메커니즘 키워드를 자동 강조 대상에 합류
    for keyword_id in _SKILL_MECHANIC_AUTO_MATCH_IDS:
        if keyword_id in entries and keyword_id not in non_build_ids:
            stat_keywords.add(keyword_id)
            term_en = entries[keyword_id].get("termEn")
            if (
                isinstance(term_en, str)
                and keyword_id != "Volatiles"
                and term_en.endswith("s")
                and not term_en.endswith("ss")
                and len(term_en) > 4
            ):
                add_alias(keyword_id, "En", term_en[:-1])

    # 지역화 용어 사전의 명시 링크는 별칭 후보로 활용하되, 다른 정의에 언급됐다는 이유만으로 자동 강조 대상으로 승격하지는 않는다.
    for row in entries.values():
        definition = row.get("definitionKo")
        if isinstance(definition, str):
            for keyword_id, display in _LINK.findall(definition):
                if keyword_id in stat_keywords:
                    add_alias(keyword_id, "Ko", display)

    ambiguous_korean: dict[str, list[str]] = {}
    for _, suffix in _LANGUAGES:
        by_keyword = aliases[suffix]
        stat_owners: dict[str, set[str]] = defaultdict(set)
        official_owners: dict[str, set[str]] = defaultdict(set)
        for keyword_id in stat_keywords:
            for alias in by_keyword[keyword_id]:
                stat_owners[alias].add(keyword_id)
            title = _safe_alias(
                entries[keyword_id].get(f"term{suffix}"), suffix, is_title=True
            )
            if title:
                blocked = _BLOCKED_KEYWORD_ALIASES.get(keyword_id)
                if not (blocked and title.casefold() in blocked):
                    official_owners[title.casefold()].add(keyword_id)

        # 공식 제목이 유일하게 소유하는 별칭은 다른 키워드의 표시 변형보다 우선한다.
        # 제목이 중복되거나 표시 변형이 경쟁하면 자동 연결 대상에서 제외한다.
        resolved: dict[str, str] = {}
        for alias, owners in stat_owners.items():
            candidates = official_owners.get(alias, owners)
            if len(candidates) == 1:
                resolved[alias] = next(iter(candidates))
            elif suffix == "Ko":
                ambiguous_korean[alias] = sorted(candidates)
        for keyword_id, row in entries.items():
            row[f"aliases{suffix}"] = [
                value
                for alias, value in by_keyword[keyword_id].items()
                if alias not in stat_owners or resolved.get(alias) == keyword_id
            ]

    for keyword_id, row in entries.items():
        row["autoMatch"] = (
            keyword_id in stat_keywords
            and keyword_id not in non_build_ids
            and bool(row["aliasesEn"] or row["aliasesKo"])
        )
    return dict(sorted(ambiguous_korean.items()))
