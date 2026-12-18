"""Resolve Korean item clipboard lines against server-owned PoB dictionaries."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cached_property
from hashlib import sha256
from itertools import chain
import json
from pathlib import Path
import re
from threading import Lock
from types import MappingProxyType
from typing import Any, TypeVar

from pob_ai.games import GameId

from .db_store import DbStore, DbUnavailableError, read_verified_gzip
from .i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundle
from .item_flavour import lookup_unique_flavour
from .locales.ja.clipboard import (
    POE2_CLIPBOARD_LABELS as _JA_LABELS,
    BaseCandidate,
    JaClipboardResult,
    JaDictionary,
    UniqueBase,
    display_text,
    parse_clipboard as parse_ja_clipboard,
)
from .locales.registry import (
    REGISTERED_LOCALES,
    UNREGISTERED_CLIPBOARD_HEADERS,
    get_language_pack,
    is_capability_enabled,
)
from .pobbin import WebInputError

NORMALIZER_RELEASE = "norm-" + sha256(Path(__file__).read_bytes()).hexdigest()[:12]

_HANGUL = re.compile("[가-힣ㄱ-ㅎㅏ-ㅣ]")
# 이 모듈이 문법을 가진 클립보드 언어와 게임. 레지스트리가 다른 언어의 클립보드를
# 열려면 그 언어의 문법을 먼저 여기에 더해야 한다. 일본어 문법은 PoE 2 장비만 읽는다.
CLIPBOARD_GRAMMARS: Mapping[str, frozenset[GameId]] = MappingProxyType(
    {
        "en": frozenset({"poe1", "poe2"}),
        "ko": frozenset({"poe1", "poe2"}),
        "ja": frozenset({"poe2"}),
    }
)


def _header_languages() -> dict[str, str]:
    """공식 클래스·희귀도 라벨 → 언어 코드. 등록되지 않은 클라이언트 언어는 unknown이다.

    라벨(ClientStrings의 ItemDisplayStringClass·Rarity)은 언어팩 레지스트리가 소유한다.
    한 라벨이 두 언어를 가리키면 판별이 모호하므로 시작할 때 실패한다.
    """
    sources = [
        *(
            (code, get_language_pack(code).CLIPBOARD_HEADERS)
            for code in REGISTERED_LOCALES
        ),
        *(("unknown", headers) for headers in UNREGISTERED_CLIPBOARD_HEADERS.values()),
    ]
    languages: dict[str, str] = {}
    for code, headers in sources:
        for label in headers:
            if languages.setdefault(label, code) != code:
                raise ValueError(f"클립보드 헤더 {label!r}가 여러 언어에 있습니다")
    return languages


# 헤더가 없는 부분 복사는 문자 체계로 가른다.
_HEADER_LANGUAGES = _header_languages()
# 클라이언트 보안 검사와 같은 범위: 착용 불가 경고·구분선 뒤의 헤더까지 본다.
_HEADER_SCAN_LINES = 6
_HEADER_LABEL = re.compile(r"([^:：]{1,40})[:：]")
_KANA = re.compile("[ぁ-ゖァ-ヺｦ-ﾝ]")
_CYRILLIC = re.compile("[Ѐ-ԯ]")
_CLASS = re.compile(r"(?:아이템 (?:종류|유형|클래스)|Item Class)\s*[:：]\s*(.+)", re.I)
_RARITY = re.compile(
    r"(?:아이템 희귀도|희귀도|아이템 등급|Rarity)\s*[:：]\s*(.+)", re.I
)
_RARITIES = {"일반": "Normal", "마법": "Magic", "희귀": "Rare", "고유": "Unique"}
# The clipboard class is plural, while the DB uses the singular equipment type.
_TYPES = {
    "반지": "Ring",
    "목걸이": "Amulet",
    "허리띠": "Belt",
    "갑옷": "Body Armour",
    "장화": "Boots",
    "장갑": "Gloves",
    "투구": "Helmet",
    "방패": "Shield",
    "화살통": "Quiver",
    "활": "Bow",
    "쇠뇌": "Crossbow",
    "석궁": "Crossbow",
    "마법봉": "Wand",
    "셉터": "Sceptre",
    "집중구": "Focus",
    "지팡이": "Staff",
    "육척봉": "Quarterstaff",
    "단검": "Dagger",
    "클로": "Claw",
    "창": "Spear",
    "한손 도끼": "One Hand Axe",
    "양손 도끼": "Two Hand Axe",
    "한손 검": "One Hand Sword",
    "양손 검": "Two Hand Sword",
    "한손 철퇴": "One Hand Mace",
    "양손 철퇴": "Two Hand Mace",
    "주얼": "Jewel",
    "부적": "Talisman",
    "호신부": "Charm",
    "도리깨": "Flail",
    "버클러": "Shield",
    "덫": "Trap",
    "함정 도구": "Trap",
    "플라스크": "Flask",
    "생명력 플라스크": "Flask",
    "마나 플라스크": "Flask",
}
_POE2_COIN = "Prospero's Coin"
_CLASSES = {
    "Focus": "Foci",
    "Staff": "Staves",
    "Quarterstaff": "Quarterstaves",
    "Boots": "Boots",
    "Gloves": "Gloves",
    _POE2_COIN: "Coin",
}
_SPECIAL_CLASSES = {
    "버클러": "Bucklers",
    "생명력 플라스크": "Life Flasks",
    "마나 플라스크": "Mana Flasks",
}
_CLASS_ALIASES = {en: ko for ko, en in _SPECIAL_CLASSES.items()}
_POE2_SUBCLASSES = {
    # Client class → PoB equipment type, English class, required base suffix.
    "거대 방패": ("Shield", "Tower Shields", "Tower Shield"),
    "문양 방패": ("Shield", "Crest Shields", "Crest Shield"),
    "타지": ("Shield", "Targes", "Targe"),
    "초월의 팔": ("Transcendent Limb", "Transcendent Arm", "Arm"),
    "초월의 다리": ("Transcendent Limb", "Transcendent Leg", "Leg"),
    "낚싯대": ("Fishing Rod", "Fishing Rods", "Fishing Rod"),
    "동전": (_POE2_COIN, "Coin", _POE2_COIN),
}
_AFFIX_POOLS = {
    "Flask": "flask",
    "Charm": "charm",
    "Jewel": "jewel",
    _POE2_COIN: "coin",
}
# The index calls even Abyss, Cluster, Time-Lost and Timeless bases Jewel.
# db.export_affixes uses the same three defence codes for ordinary
# attribute jewels in both games.
_JEWEL_COLOURS = {
    "Crimson Jewel": "ruby",
    "Viridian Jewel": "emerald",
    "Cobalt Jewel": "sapphire",
    "Ruby": "ruby",
    "Emerald": "emerald",
    "Sapphire": "sapphire",
}
_PROPERTIES = {
    "아이템 레벨": "Item Level",
    "퀄리티": "Quality",
    "품질": "Quality",
    "방어도": "Armour",
    "회피": "Evasion Rating",
    "회피 수치": "Evasion Rating",
    "에너지 보호막": "Energy Shield",
    "물리 피해": "Physical Damage",
    "원소 피해": "Elemental Damage",
    "카오스 피해": "Chaos Damage",
    "공격 속도": "Attacks per Second",
    "초당 공격 횟수": "Attacks per Second",
    "치명타 확률": "Critical Strike Chance",
    "치명타 명중 확률": "Critical Strike Chance",
    "무기 사거리": "Weapon Range",
    "무기 범위": "Weapon Range",
    "수호": "Ward",
    "막기 확률": "Chance to Block",
    "홈": "Sockets",
    "소켓": "Sockets",
    "정신력": "Spirit",
}
# PoE 2 AlternateQualityTypes.Description. 소환수만 '속성 부여' 대신 '속성'으로 끝난다.
_POE2_CATALYST_QUALITY = {
    "퀄리티 (생명력 속성 부여)": "Quality (Life Modifiers)",
    "퀄리티 (마나 속성 부여)": "Quality (Mana Modifiers)",
    "퀄리티 (방어 속성 부여)": "Quality (Defence Modifiers)",
    "퀄리티 (물리 속성 부여)": "Quality (Physical Modifiers)",
    "퀄리티 (화염 속성 부여)": "Quality (Fire Modifiers)",
    "퀄리티 (냉기 속성 부여)": "Quality (Cold Modifiers)",
    "퀄리티 (번개 속성 부여)": "Quality (Lightning Modifiers)",
    "퀄리티 (카오스 속성 부여)": "Quality (Chaos Modifiers)",
    "퀄리티 (공격 속성 부여)": "Quality (Attack Modifiers)",
    "퀄리티 (시전 속성 부여)": "Quality (Caster Modifiers)",
    "퀄리티 (속도 속성 부여)": "Quality (Speed Modifiers)",
    "퀄리티 (능력치 속성 부여)": "Quality (Attribute Modifiers)",
    "퀄리티 (소환수 속성)": "Quality (Minion Modifiers)",
}
_POE2_PROPERTIES = {
    **_PROPERTIES,
    **_POE2_CATALYST_QUALITY,
    "치명타 명중 확률": "Critical Hit Chance",
    "치명타 확률": "Critical Hit Chance",
    "화염 피해": "Fire Damage",
    "냉기 피해": "Cold Damage",
    "번개 피해": "Lightning Damage",
    "재장전 시간": "Reload Time",
    "호신부 슬롯": "Charm Slots",
    "룬 수호": "Runic Ward",
    "중복 사용 제한": "Limited to",
    "적용 반경": "Radius",
}
_REQUIREMENTS = {"레벨": "Level", "힘": "Str", "민첩": "Dex", "지능": "Int"}
_AUGMENTED = re.compile(r"\((?:augmented|증가|강화됨)\)")
_REQ_MARKERS = re.compile(
    rf"(?<=\d)(?:\s*(?:{_AUGMENTED.pattern}|\((?:unmet|미충족)\)))+(?=\s|$)"
)
_INLINE_REQUIREMENTS = re.compile(r"(?:요구 ?사항|Requires|Requirements):\s*(.+)")
_CANNOT_USE = re.compile(
    r"^(?:아이템 착용 불가\.?\s*아이템 효과 미적용\.?|You cannot use this item\.?\s*Its stats will be ignored\.?)$",
    re.I,
)
_POE2_QUIVER_HINT = re.compile(
    r"(?:활 장착 시에만 장착할 수 있습니다|Can only be equipped if you are wielding a Bow)\.?"
)
_POE2_DISPLAY_AMOUNT = rf"[0-9]+(?: {_AUGMENTED.pattern})?"
_POE2_DISPLAY_DURATION = rf"[0-9]+(?:\.[0-9]+)?(?: {_AUGMENTED.pattern})?초"
_POE2_CHARGE_DISPLAY = re.compile(
    rf"사용 시 충전 {_POE2_DISPLAY_AMOUNT} 중 {_POE2_DISPLAY_AMOUNT} 소모|현재 충전량: [0-9]+"
)
_POE2_REFILL_HINT = (
    " 허리띠에 장착 중일 때만 충전이 유지됩니다. "
    "우물에서 충전하거나 몬스터를 처치해서 충전할 수 있습니다."
)
_POE2_CHARM_DISPLAY = re.compile(rf"{_POE2_DISPLAY_DURATION} 지속")
_POE2_FLASK_RECOVERY = re.compile(
    rf"{_POE2_DISPLAY_DURATION} 동안 {_POE2_DISPLAY_AMOUNT} (생명력|마나) 회복"
)
# 이 여덟 문구의 Grants 쪽만 스킬 설명이다. 명중 시 생명력 획득 등은 장비에도 존재한다.
_POE2_EQUIPMENT_STAT = re.compile(
    r"#% (?:increased|reduced) (?:Attack Speed|Cast Speed|Critical Hit Chance)"
    r"|#% (?:more|less) Spell Damage"
)
_POE2_JEWEL_HINT = re.compile(
    r"패시브 스킬 트리에서 포인트를 할당한 주얼 슬롯에 장착하십시오\."
    r"(?: 우클릭하면 슬롯에서 제거됩니다\.)?"
    r"|Place into an allocated Jewel Socket on the Passive Skill Tree\."
    r"(?: Right click to remove from the Socket\.)?"
)
_POE2_DESECRATION_HINT = re.compile(
    r"(?:[0-9]+회 훼손할 수 있습니다|훼손하면 아이템이 불안정해집니다|Can be Desecrated [0-9]+ times?)\."
)
_POE2_CORRUPTION = re.compile(
    r'\{\s*(?:타락 향상|Corruption Enhancement)(?:\s+[-—]\s+[^{}"]+)?\s*\}'
)
# ModCorrupted.lua의 CorruptionLocalIncreasedAttackSpeed1, CorruptionIncreasedCastSpeed1.
# 일반 복사는 현재 값만, 고급 복사는 표시된 범위까지 확인한다.
_POE2_CORRUPTED_SPEED = re.compile(
    r"[6-8](?:\(6-8\))?% increased Attack Speed|1[0-5](?:\(10-15\))?% increased Cast Speed"
)
# 에센스 수치 구간 기준으로 활은 한손, 석궁은 양손 무기와 같다.
_POE2_ONE_HAND_WEAPONS = {
    "Bow",
    "Dagger",
    "Flail",
    "One Hand Axe",
    "One Hand Mace",
    "One Hand Sword",
    "Spear",
}
_POE2_TWO_HAND_WEAPONS = {
    "Crossbow",
    "Quarterstaff",
    "Talisman",
    "Trap",
    "Two Hand Axe",
    "Two Hand Mace",
    "Two Hand Sword",
}
_POE2_CAPPED_GRANT = re.compile(
    r"(스킬 부여: |Grants Skill: Level )([1-9][0-9]?)((?:레벨)? [^()]+) "
    r"\((?:최대 레벨|Max Level) ([1-9][0-9]?)\)"
)
_POE2_LOCAL_MANA_LEECH = "Leeches #% of Physical Damage as Mana"
_POE2_QUIVER_MANA_ROLL = re.compile(
    r"물리 공격 피해의 (?:[89](?:\.[0-9]+)?|10(?:\.0+)?)\(8-10\)%를 마나로 흡수"
)
_UNSCALABLE = re.compile(r"\s+[—-]\s+(?:변경이 불가능한 값|Unscalable Value)$", re.I)
# Public stash prices are metadata only in their own final clipboard section.
_PRICE_SECTION = re.compile(
    r"\r?\n--------\r?\n(?:메모|Note|"
    + re.escape(display_text(_JA_LABELS["ItemDisplayStringNote"]))
    + r"):[ \t]*~(?:b/o|price)[ \t]+"
    r"[0-9]+(?:\.[0-9]+|/[1-9][0-9]*)?[ \t]+[A-Za-z][A-Za-z0-9-]*[ \t]*"
    r"(?:\r?\n[ \t]*)*\Z"
)
# PoB2 TradeSiteStats.lua has these three weapon enchant templates. The
# dictionary also lists two differently worded effects for each Korean line.
_POE2_ELEMENTAL_ENCHANTS = {
    "Adds # to # Fire Damage",
    "Adds # to # Cold Damage",
    "Adds # to # Lightning Damage",
}
# The display bundle selects one Korean translation per English stat. These
# other client stat descriptions have the same single roll (or no roll).
# Resolve via the published wording to retain every candidate and official ID.
_POE2_CLIPBOARD_WORDING = {
    "일반 정확도 #% 증가": "정확도 #% 증가",
    "일반 정확도 #% 감소": "정확도 #% 감소",
    "치명타 확률 #% 증가": "치명타 명중 확률 #% 증가",
    "치명타 확률 #% 감소": "치명타 명중 확률 #% 감소",
    "소환수 모든 원소 저항 +#%": "소환수의 모든 원소 저항 +#%",
    "소환수 효과 범위 #% 증가": "소환수의 효과 범위 #% 증가",
    "소환수 효과 범위 #% 감소": "소환수의 효과 범위 #% 감소",
    "소환수 최대 생명력 #% 감소": "소환수의 최대 생명력 #% 감소",
    "덫 투척에 대한 재사용 대기시간 회복 속도 #% 증가": "덫 투척 재사용 대기시간 회복 속도 #% 증가",
    "덫 투척에 대한 재사용 대기시간 회복 속도 #% 감소": "덫 투척 재사용 대기시간 회복 속도 #% 감소",
    "피해를 주는 상태 이상의 피해 #%만큼 가속": "피해를 주는 상태 이상이 피해를 주는 속도 #% 가속",
    "피격을 막아낼 시 피해의 #%를 받음": "막은 명중 피해의 #%를 받음",
    "명중 시 추가 연계 축적": "명중 시 추가 연계 1 축적",
    "투사체가 갈라짐": "투사체 갈라짐",
    "강화된 공격이 명중 시 적을 밀어냄": "강화된 공격 명중 시 적을 밀어냄",
}
_RUNIC_BASE_PREFIXES = ("Runemastered ", "Runeforged ")
_FLAGS = {"타락": "Corrupted", "복제": "Mirrored", "두 번 타락": "Twice Corrupted"}
# PoB reads these item statuses as additional modifiers if no explicit mods precede them.
_POE2_DISPLAY_FLAGS = {
    "반짝이 버전 고유 아이템": "Foil Unique",
    "분열된 아이템": "Fractured Item",
    "분할됨": "Split",
    "계정 귀속": "Account-bound",
    "속성 부여 불가": "Unmodifiable",
    "거래 및 속성 부여 개조 불가": "Cannot be traded or modified",
}
_POE2_FLAGS = {
    **_FLAGS,
    **_POE2_DISPLAY_FLAGS,
    "축성": "Sanctified",
    "훼손된 접두어": "Desecrated Prefix",
    "훼손된 접미어": "Desecrated Suffix",
    "미확인": "Unidentified",
}
# Only JewelRadius labels supported by PoB2's data.jewelRadii.
_POE2_JEWEL_RADII = {
    "작게": "Small",
    "중간": "Medium",
    "대형": "Large",
    "매우 넓은 반경": "Very Large",
    "변수": "Variable",
}
_MARKS = {
    "고정": "implicit",
    "고정됨": "implicit",
    "암시적": "implicit",
    "태생": "implicit",
    "implicit": "implicit",
    "제작": "crafted",
    "제작됨": "crafted",
    "crafted": "crafted",
    "인챈트": "enchant",
    "인챈트됨": "enchant",
    "enchant": "enchant",
    "분열": "fractured",
    "분열됨": "fractured",
    "fractured": "fractured",
    "룬": "rune",
    "rune": "rune",
}
_POE2_MARKS = {
    **_MARKS,
    "모독": "desecrated",
    "모독됨": "desecrated",
    "모독된": "desecrated",
    "훼손": "desecrated",
    "훼손됨": "desecrated",
    "훼손된": "desecrated",
    "desecrated": "desecrated",
    "mutated": "mutated",
}
_ADVANCED = re.compile(
    r"\{\s*(?:(분열된|모독[된됨]?|훼손[된됨]?|제작된|Fractured|Desecrated|Crafted)\s+)?"
    r"(접두어?|접미어?|Prefix|Suffix|고정|암시적|태생|Implicit|고유|Unique|바알 고유|Vaal Unique|룬|Rune)"
    r'(?: 속성 부여| 속성| Modifier| 옵션)?(?: "([^"]*)")?'
    # 한국어 ModDescriptionLineTierLevel·RankLevel·Level은 이름에 붙여 쓴다.
    r"(?: ?\((?:(?:등급|티어|Tier):\s*(\d+)|(?:단계|Rank):\s*(\d+))"
    r"(?:, (?:레벨|Lvl):\s*(\d+))?\)| ?\((?:레벨|Lvl):\s*(\d+)\))?"
    r'(?: [-—] ([^{}"]+)| *)\}'
)
_TAGS = {
    "생명력": "life",
    "마나": "mana",
    "저항": "resistance",
    "화염": "fire",
    "냉기": "cold",
    "번개": "lightning",
    "원소": "elemental",
    "물리": "physical",
    "방어": "defences",
    "공격": "attack",
    "시전": "caster",
    "속도": "speed",
    "피해": "damage",
    "치명타": "critical",
    "카오스": "chaos",
    "능력치": "attribute",
    "속성": "attribute",
    "소환수": "minion",
    "방어력": "defences",
    "방어구": "armour",
    "방어도": "armour",
    "회피": "evasion",
    "에너지 보호막": "energy_shield",
    "막기": "block",
    "젬": "gem",
    "젬 레벨": "gem",
    "플라스크": "flask",
    "호신부": "charm",
    "부적": "charm",
    "저주": "curse",
    "상태이상": "ailment",
    "상태 이상": "ailment",
    "출혈": "bleed",
    "중독": "poison",
    "오라": "aura",
    "자원": "resource",
    "드랍": "drop",
    "드롭": "drop",
    "시전자": "caster",
    "시전 피해": "caster_damage",
    "주문 피해": "caster_damage",
    "시전 속도": "caster_speed",
    "주문 치명타": "caster_critical",
    "시전 치명타": "caster_critical",
    "원소 피해": "elemental_damage",
    "물리 피해": "physical_damage",
    "카오스 피해": "chaos_damage",
    "화염 저항": "fire_resistance",
    "냉기 저항": "cold_resistance",
    "번개 저항": "lightning_resistance",
    "원소 저항": "elemental_resistance",
    "카오스 저항": "chaos_resistance",
    "소환수 피해": "minion_damage",
    "소환수 저항": "minion_resistance",
    "소환수 속도": "minion_speed",
    "소환수 공격 및 시전 속도": "minion_speed",
    "공격 속성 부여 보유": "has_attack_mod",
    "생명력 재생": "flat_life_regen",
    "생명력 플라스크": "life_flask",
    "권능 충전": "power_charge",
    "격분 충전": "frenzy_charge",
    "인내 충전": "endurance_charge",
    "지속 피해 배율": "dot_multi",
    "바알": "vaal",
}
_KNOWN_TAGS = frozenset(_TAGS.values())
_NUM = r"[0-9]+(?:\.[0-9]+)?"
# PoB2 Item.lua의 고급 복사 고정값은 현재값(기본값)이다. 현재값(최소-최대)는 유지한다.
_POE2_FIXED_ROLL = re.compile(rf"(?<=[0-9])\(-?{_NUM}\)(?![0-9.(])")
_RANGE = rf"\(-?{_NUM}--?{_NUM}\)"
_INLINE_RANGE = re.compile(rf"(?<=\d){_RANGE}")
_ROLL = re.compile(rf"{_NUM}(?:{_RANGE})?")
_SIGNED_ROLL = re.compile(rf"(?:(?<![0-9.+-])-)?{_ROLL.pattern}")
_SLOT = re.compile(rf"\{{([0-9]+)\}}|#|{_NUM}")
_SIGNATURE = re.compile(rf"{_RANGE}|{_ROLL.pattern}")
_DAMAGE_TYPES = {"화염": "fire", "냉기": "cold", "번개": "lightning", "카오스": "chaos"}
_DAMAGE_COMPONENT = re.compile(
    rf"({_NUM})(?:\s*[-~]\s*({_NUM}))?(?:\s*\((fire|cold|lightning|chaos|화염|냉기|번개|카오스)\))?"
)


def _capped_grant(text: str) -> str | None:
    # CalcSetup derives the effective level from the item's source level
    # and the wearer. PoB2's item grants span levels 1–20.
    match = _POE2_CAPPED_GRANT.fullmatch(text)
    if not match:
        return None
    prefix, current, skill, maximum = match.groups()
    if not int(current) <= int(maximum) <= 20:
        return None
    return prefix + maximum + skill


def _property_value(label: str, raw: str, *, game: GameId, kind: str) -> str | None:
    if label in ("Limited to", "Radius") and kind != "Jewel":
        return None
    if label == "Limited to":
        if raw in ("1 역사적인 순간", "1 Historic"):
            return "1 Historic"
        return raw if re.fullmatch("[1-9][0-9]?", raw) else None
    if label == "Radius":
        return raw if raw in _POE2_JEWEL_RADII.values() else _POE2_JEWEL_RADII.get(raw)
    if label == "Sockets":
        if game == "poe2" and kind == "Body Armour" and re.fullmatch(r"J(?: J)*", raw):
            return raw
        return raw if re.fullmatch(r"[RGBWAS](?:[- ][RGBWAS])*", raw) else None
    if label == "Item Level" or label in _REQUIREMENTS.values():
        return raw if re.fullmatch("[0-9]+", raw) else None
    value = _AUGMENTED.sub("(augmented)", raw)
    suffix = " (augmented)" if value.endswith(" (augmented)") else ""
    value = value.removesuffix(suffix)
    if label in _POE2_CATALYST_QUALITY.values():
        if game != "poe2" or kind not in ("Amulet", "Ring", "Jewel"):
            return None
        return value + suffix if re.fullmatch(r"\+?[1-9][0-9]?%", value) else None
    if label == "Reload Time":
        match = re.fullmatch(rf"({_NUM})\s*(초|s)?", value)
        return match[1] + ("s" if match[2] else "") + suffix if match else None
    if label == "Weapon Range":
        match = re.fullmatch(rf"({_NUM})\s*(m|미터|metres)?", value)
        return match[1] + (" metres" if match[2] else "") + suffix if match else None
    if label.endswith(" Damage"):
        parts: list[str] = []
        for part in value.split(","):
            match = _DAMAGE_COMPONENT.fullmatch(part.strip())
            if not match or (parts and label != "Elemental Damage"):
                return None
            low, high, element = match.groups()
            damage = low + ("-" + high if high else "")
            if element:
                element = _DAMAGE_TYPES.get(element, element)
                if element == "chaos":
                    if game != "poe2" or label != "Chaos Damage":
                        return None
                elif label not in ("Elemental Damage", element.title() + " Damage"):
                    return None
                damage += f" ({element})"
            parts.append(damage)
        return ", ".join(parts) + suffix
    return value + suffix if re.fullmatch(rf"\+?{_NUM}%?", value) else None


def poe2_property_value(label: str, value: str) -> str | None:
    """PoE 2 영문 속성 라벨의 값을 정규화한다. 받을 수 없는 값이면 None.

    값 문법(피해 범위·원소 표식·(augmented)·소켓 문자)은 클라이언트 언어와 무관해
    다른 언어 문법(locales/ja)이 주입받아 쓴다. 주얼 전용 라벨(Limited to, Radius)은
    그 문법들의 속성표에 없어 장비 종류를 받지 않는다. 값 안의 한국어 표기(원소 "(화염)",
    "(강화됨)", "초" 등)는 한국어 클라이언트에만 있으므로 받지 않는다.
    """
    if _HANGUL.search(value):
        return None
    return _property_value(label, value, game="poe2", kind="")


def _signature(english: str, *, exact_case: bool = False) -> str:
    signature = _SIGNATURE.sub("#", english)
    return signature if exact_case else signature.casefold()


def _affix_signature(english: str, *, exact_case: bool = False) -> str:
    # 석궁의 등급별 고정 수치를 지우면 단수와 복수 접사를 구별할 수 없다.
    if english.startswith(("Grenade Skills ", "Loads ")) and english.endswith(
        (
            " Cooldown Use",
            " Cooldown Uses",
            " additional Projectiles",
            " additional bolts",
        )
    ):
        value = _INLINE_RANGE.sub("", english)
        return value if exact_case else value.casefold()
    return _signature(english, exact_case=exact_case)


def _requires_text(fields: Iterable[tuple[str, str]]) -> str:
    parts: list[str] = []
    for label, value in fields:
        if label == "Level":
            parts.insert(0, f"Level {value}")
        else:
            parts.append(f"{value} {label}")
    return "Requires: " + ", ".join(parts)


def _inline_requirements(value: str) -> dict[str, str] | None:
    fields: dict[str, str] = {}
    for part in value.split(","):
        # Clients use both "힘 40 (미충족)" and "40 (unmet) Str".
        plain = re.sub(r"\s*\((?:unmet|미충족)\)$", "", part.strip())
        tokens = _REQ_MARKERS.sub("", plain).split()
        if len(tokens) != 2:
            return None
        key, number = tokens
        if key.isdigit():
            key, number = number, key
        label = _REQUIREMENTS.get(key, key)
        if (
            label not in _REQUIREMENTS.values()
            or label in fields
            or not re.fullmatch("[0-9]+", number)
        ):
            return None
        fields[label] = number
    return fields


@dataclass(frozen=True, slots=True)
class _Stat:
    en: str
    stat_id: str | None = None
    template: str | None = field(default=None, compare=False)


def _negated(template: str, start: int) -> bool:
    """자리 앞의 "-"가 범위("#-#", "#%-#%")가 아니라 음수 표시인지."""
    return (
        start > 0
        and template[start - 1] == "-"
        and (start == 1 or template[start - 2] not in "0123456789#%+-")
    )


def _render(row: dict[str, str], numbers: list[str], *, english: bool) -> _Stat | None:
    """Bind positional placeholders, retaining literal numbers and advanced rolls."""
    slots = [""] * row["en"].count("#")
    position = 0
    template = row["en" if english else "local"]
    tokens = list(_SLOT.finditer(template))
    if len(tokens) != len(numbers):
        return None
    negative: set[int] = set()
    for token, number in zip(tokens, numbers):
        if token[0] == "#":
            index = position
            position += 1
        elif token[1] is not None:
            index = int(token[1])
        elif number == token[0]:
            continue
        else:
            return None
        if index >= len(slots) or (slots[index] and slots[index] != number):
            return None
        slots[index] = number
        if not english and _negated(template, token.start()):
            negative.add(index)
    if not all(slots):
        return None
    # 현지어 템플릿의 "-#"는 음수 값의 크기만 보인다(PoB2 stat_descriptions의 음수 구간,
    # 예: 静止中の混沌耐性 -#% ↔ #% to Chaos Resistance while stationary). 영문 자리에
    # 부호가 없으면 값의 부호를 되살린다. 영문에 부호가 있으면 그 표기가 부호를 낸다.
    for index, token in enumerate(re.finditer("#", row["en"])):
        if index in negative and row["en"][token.start() - 1 : token.start()] not in (
            "+",
            "-",
        ):
            slots[index] = "-" + slots[index]
    if any(v.startswith("-") for v in slots):
        for value, token in zip(slots, re.finditer("#", row["en"])):
            if (
                value.startswith("-")
                and token.start()
                and row["en"][token.start() - 1] in "+-"
            ):
                return None
    values = iter(slots)
    # A future signed dictionary may carry the official ID. Never invent one
    # from an affix group / tier ID, or accept a client-provided ID.
    return _Stat(
        re.sub("#", lambda _: next(values), row["en"]),
        row.get("statId") or row.get("stat_id"),
        row["en"],
    )


@dataclass(frozen=True, slots=True)
class _Item:
    name: str
    base: str
    kind: str
    implicits: tuple[str, ...] = ()
    unique_id: str | None = None
    req_level: int = 0
    base_id: str | None = field(default=None, compare=False)
    defence_type: str | None = field(default=None, compare=False)

    def matches_implicit(self, english: str, *, exact_case: bool = False) -> bool:
        signature = _signature(english, exact_case=exact_case)
        # 색인의 summaryLines는 한 옵션도 표시 줄마다 나누어 저장한다.
        lines = "\n".join(self.implicits)
        if not exact_case:
            lines = lines.casefold()
        return f"\n{signature}\n" in f"\n{lines}\n"

    @property
    def affix_kind(self) -> str:
        if self.kind in _AFFIX_POOLS and not self.base_id:
            # Hidden unique-only bases have no ordinary affix profile.
            return ""
        if self.kind == "Jewel":
            return _JEWEL_COLOURS.get(self.base, "")
        return self.kind


@dataclass(frozen=True, slots=True)
class _Affix:
    mod_id: str
    name: str
    stats: frozenset[str]
    tags: frozenset[str]
    exact_case: bool

    def matches(self, english: str) -> bool:
        return _affix_signature(english, exact_case=self.exact_case) in self.stats


def _affix_kinds(family: dict[str, Any], tier: dict[str, Any]) -> Iterable[str]:
    pool = family["pool"]
    for item_type, weight in tier.get("weights", family["weights"]).items():
        if weight <= 0:
            continue
        kind = item_type.replace("Handed ", "Hand ")
        if kind == "Trap Tool":
            kind = "Trap"
        if pool != "desecrated" and pool != _AFFIX_POOLS.get(kind, "item"):
            continue
        if pool == "jewel":
            allowed = tier.get("defences", family.get("defences"))
            for colour in set(_JEWEL_COLOURS.values()):
                if not allowed or colour in allowed:
                    yield colour
        else:
            yield kind


def _prefer_identified(candidates: set[_Stat]) -> set[_Stat]:
    """같은 영문에 공식 stat ID가 있는 후보가 있으면 ID 없는 후보를 뺀다."""
    identified = {c.en for c in candidates if c.stat_id}
    return {c for c in candidates if c.stat_id or c.en not in identified}


def _poe2_unique_spelling(
    options: set[_Stat], native: dict[str, frozenset[str]]
) -> set[_Stat]:
    """고유의 현행·구버전 문구로 대소문자와 단수·복수만 구별한다."""
    if len({c.en.casefold() for c in options}) == 1:
        exact = {
            c
            for c in options
            if any(
                _signature(line, exact_case=True) == _signature(c.en, exact_case=True)
                for line in native[_signature(c.en)]
            )
        }
        return exact or options
    if len(options) != 2:
        return options
    # Elevore 0.5 charges / 1 charge 등. 단일 수치의 범위가 겹치면 보류한다.
    forms = {
        re.sub(r"\b(charge|second|time|Stack)s\b", r"\1", c.en).replace(
            "an additional copy", "1 additional copies"
        )
        for c in options
    }
    if len(forms) != 1:
        return options
    numbers = _ROLL.findall(_INLINE_RANGE.sub("", next(iter(forms))))
    if len(numbers) != 1:
        return options
    value = Decimal(numbers[0])
    matched = set()
    for option in options:
        for line in native[_signature(option.en)]:
            # 고정값은 'an additional copy'처럼 숫자가 없을 수도 있다.
            if line == _INLINE_RANGE.sub("", option.en):
                matched.add(option)
            elif interval := re.search(rf"\(({_NUM})-({_NUM})\)", line):
                if Decimal(interval[1]) <= value <= Decimal(interval[2]):
                    matched.add(option)
            elif (token := _ROLL.search(line)) and value == Decimal(token[0]):
                matched.add(option)
    return matched or options


def _poe2_special_roll(kind: str, scope: str, en: str) -> bool:
    """Basic-copy rolls absent from the ordinary weighted affix pool."""
    # GenesisTreeBelt* uses the breach_desecration tag, never a normal suffix.
    if scope == "desecrated" and kind == "Belt":
        return bool(
            re.fullmatch(
                r"(?:3[5-9]|4[0-9]|50)% chance to gain Archon of Undeath when you create an Offering"
                r"|(?:4[1-9]|5[0-9])% increased (Fire|Cold|Lightning) Damage if you've collected a \1 Infusion in the past 8 seconds",
                en,
            )
        )
    if scope != "explicit":
        return False
    # Swift Alloy, then Perfect Essence of Flames / Electricity. Bows share
    # the one-handed interval, whereas crossbows use the two-handed one.
    if kind == "Gloves":
        return bool(re.fullmatch(r"(?:9|1[0-2])% increased Cast Speed", en))
    if kind == "Ring":
        return bool(re.fullmatch(r"[7-9]% increased Attack Speed", en))
    if not (
        damage := re.fullmatch(
            r"Gain ([1-9][0-9])% of Damage as Extra (?:Fire|Lightning) Damage", en
        )
    ):
        return False
    roll = int(damage[1])
    return (kind in _POE2_ONE_HAND_WEAPONS and 15 <= roll <= 20) or (
        kind in _POE2_TWO_HAND_WEAPONS and 25 <= roll <= 33
    )


class _StatIndex:
    """공식 사전의 옵션 문장 색인: 현지어(또는 영문) 줄 → 영문 후보.

    언어와 무관한 부분만 담는다. 사전 행의 현지어 칸 이름(ko 번들은 "ko",
    CDN 번들은 "text")은 `field`로 받고 내부에서는 "local"로 통일한다.
    """

    def __init__(
        self, exact: Mapping[str, str], rows: Iterable[Mapping[str, Any]], field: str
    ) -> None:
        self.exact: dict[str, set[_Stat]] = defaultdict(set)
        self.templates: dict[str, list[dict[str, str]]] = defaultdict(list)
        self.english_exact = frozenset(exact)
        self.english_templates: dict[str, list[dict[str, str]]] = defaultdict(list)
        for en, local in exact.items():
            self.exact[local].add(_Stat(en))
        for row in rows:
            entry = {**row, "local": row[field]}
            self.templates[_SLOT.sub("#", entry["local"])].append(entry)
            self.english_templates[_SLOT.sub("#", row["en"])].append(entry)

    def match(self, text: str, *, english: bool = False) -> set[_Stat]:
        # 사용자가 쓴 자리표시 문자가 템플릿 자체와 맞아떨어지지 않게 한다.
        if "#" in text or "{" in text or "}" in text:
            return set()
        candidates: set[_Stat] = set()
        templates = self.english_templates if english else self.templates
        numbers = _ROLL.findall(text)
        for row in templates.get(_ROLL.sub("#", text), ()):
            if match := _render(row, numbers, english=english):
                candidates.add(match)
        # Prefer a matching template over an identical fixed translation.
        if english:
            if text in self.english_exact:
                candidates.add(_Stat(text))
        else:
            candidates.update(self.exact.get(text, ()))
        if not candidates and "-" in text:
            candidates = self._signed(text, english=english)
        return candidates

    def _signed(self, text: str, *, english: bool) -> set[_Stat]:
        # Try a signed roll only after literal "-#" and "#-#" templates.
        numbers = _SIGNED_ROLL.findall(text)
        if not any(n.startswith("-") for n in numbers):
            return set()
        key = _SIGNED_ROLL.sub("#", text)
        templates = self.english_templates if english else self.templates
        rows = list(templates.get(key, ()))
        # Some dictionaries store a signed modifier as +# in both languages.
        # Count that reading too, so "-25% to Fire Resistance" cannot silently
        # become the distinct "Fire Resistance is -25%" effect.
        if len(numbers) == 1:
            for row in templates.get(key.replace("#", "+#"), ()):
                if (english or "+#" in row["local"]) and "+#" in row["en"]:
                    rows.append({**row, "en": row["en"].replace("+#", "#")})
        return {
            stat for row in rows if (stat := _render(row, numbers, english=english))
        }


_K = TypeVar("_K")


def _grouped(pairs: Iterable[tuple[_K, str]]) -> dict[_K, frozenset[str]]:
    """(키, 영문) 쌍을 키별 영문 후보로 모은다. 동명이인은 후보 둘 이상으로 남는다."""
    grouped: dict[_K, set[str]] = defaultdict(set)
    for key, english in pairs:
        grouped[key].add(english)
    return {key: frozenset(names) for key, names in grouped.items()}


# 고유 아이템 원문(PoB 형식)의 머리글: 베이스 변형 이름 줄과 베이스 ID 줄.
_UNIQUE_BASE_LINE = re.compile(r"^\{base:([0-9,]+)\}(?:\{[^}]*\})*(.+)$", re.M)
_UNIQUE_BASE_ID = re.compile(r"^Base Type Id: (?:([0-9]+)=)?(.+)$", re.M)


def _unique_item_bases(item: Mapping[str, Any]) -> set[UniqueBase]:
    """PoB 고유 원문 하나가 허용하는 베이스. 베이스 변형({base:N})은 N번 ID와 짝짓는다."""
    head = item["raw"].split("\nImplicits:", 1)[0]
    ids = {
        int(n) if n else None: base_id for n, base_id in _UNIQUE_BASE_ID.findall(head)
    }
    # 한 베이스 변형에 아이템 변형별 이름이 따로 있을 수 있다({base:1}{variant:2}...).
    names = [
        (int(n), name)
        for spec, name in _UNIQUE_BASE_LINE.findall(head)
        for n in spec.split(",")
    ]
    if not names:
        return {UniqueBase(item["baseName"], ids.get(None))}
    return {UniqueBase(name, ids.get(n)) for n, name in names}


def _unique_bases(
    db: DbStore, clip: Mapping[str, Any]
) -> dict[str, frozenset[UniqueBase]] | None:
    """영문 고유 이름 → 그 고유가 쓰는 베이스(변형·베이스 변형 포함). DB가 없으면 None."""
    if not db.has_game("poe2"):
        return None
    index = json.loads(db.get_index_blob("poe2").raw)
    # 클립보드 사전의 베이스 ID·요구 레벨과 같은 PoB에서 만든 DB여야 조합을 믿는다.
    if (
        index["treeVersion"] != clip["treeVersion"]
        or index["pobVersion"] != clip["pobVersion"]
    ):
        raise DbUnavailableError("아이템 도감과 번역 사전의 버전이 일치하지 않습니다")
    names_by_id = {row["id"]: row["en"] for row in clip["baseCandidates"]}
    bases: dict[str, set[UniqueBase]] = defaultdict(set)
    for entry in index["items"]:
        if entry.get("kind") != "unique":
            continue
        blob = db.get_detail_blob("poe2", "items", entry["id"])
        if blob is None:
            raise DbUnavailableError("고유 아이템의 상세 정보를 확인할 수 없습니다")
        detail = json.loads(blob.raw)
        for item in (detail["item"], *(v["item"] for v in detail.get("variants", ()))):
            for base in _unique_item_bases(item):
                # 원문의 ID와 사전의 ID가 다른 베이스를 가리키면 둘 중 하나가 틀렸다.
                if (
                    base.base_id is not None
                    and names_by_id.get(base.base_id) != base.name
                ):
                    raise DbUnavailableError(
                        "고유 아이템의 베이스 ID가 번역 사전과 일치하지 않습니다"
                    )
                bases[entry["name"]].add(base)
    return {name: frozenset(rows) for name, rows in bases.items()}


def _ja_dictionary(bundle: I18nBundle, db: DbStore) -> JaDictionary:
    """PoE 2 일본어 클립보드 문법의 사전.

    이름(클래스·베이스·고유·옵션 이름)은 서버 전용 ja 클립보드 사전에서, 옵션 문장과
    스킬 이름은 같은 번들 스냅샷의 웹 사전(poe2-ja)에서, 고유-베이스 조합은 아이템 DB에서
    온다. 같은 일본어가 여러 영문을 가리키면 후보를 모두 남겨 문법이 막게 한다.
    """
    clip = bundle.clipboard_dictionary("poe2", "ja")
    body = json.loads(bundle.body("poe2", "ja"))
    index = _StatIndex(body["exactStats"], body["statTemplates"], "text")
    # levelReq가 있는 행이 PoB에 있는 베이스다. 같은 영문 이름의 PoB 베이스가 여럿이면
    # PoB는 그 이름만으로 어느 베이스인지 모르므로 ID를 함께 넘겨야 한다.
    pob_ids: dict[str, set[str]] = defaultdict(set)
    for row in clip["baseCandidates"]:
        if row["levelReq"] is not None:
            pob_ids[row["en"]].add(row["id"])
    bases: dict[str, set[BaseCandidate]] = defaultdict(set)
    for row in clip["baseCandidates"]:
        # 공식 클래스 표시명이 없는 행은 장비가 아니다(구 화폐 등).
        if row["itemClass"] is not None:
            shared = row["levelReq"] is not None and len(pob_ids[row["en"]]) > 1
            bases[row["ja"]].add(
                BaseCandidate(
                    row["en"],
                    row["itemClass"],
                    row["levelReq"],
                    row["id"] if shared else None,
                )
            )
    return JaDictionary(
        item_classes=_grouped((r["ja"], r["en"]) for r in clip["itemClasses"]),
        bases={name: frozenset(rows) for name, rows in bases.items()},
        uniques=_grouped((r["ja"], r["en"]) for r in clip["uniques"]),
        skills=_grouped((ja, en) for en, ja in body["gems"].items() if ja),
        affix_names=_grouped(
            ((r["type"], r["ja"]), r["en"]) for r in clip["affixNames"]
        ),
        unique_bases=_unique_bases(db, clip),
        stats=lambda text: frozenset(
            stat.en for stat in _prefer_identified(index.match(text))
        ),
        property_value=poe2_property_value,
    )


def _ja_result(parsed: JaClipboardResult) -> dict[str, Any]:
    """일본어 문법 결과를 한국어 경로와 같은 정규화 결과 계약으로 옮긴다."""
    lines = [
        _line(line.original, line.normalized, line.status, line.reason)
        for line in parsed.lines
    ]
    if parsed.english is None:
        result = _result("ja", lines, block_category=parsed.block_category or "other")
        # 고급 복사 판별은 일본어 머리글을 아는 문법의 판단을 쓴다.
        result["copyMode"] = parsed.copy_mode
        return result
    result = _result("ja", lines, parsed.english)
    # 서버가 PoB가 복원한 룬 효과와 대조한다(verify_clipboard_runes).
    runes = [
        _INLINE_RANGE.sub("", line.normalized.removesuffix(" (rune)"))
        for line in parsed.lines
        if line.normalized and line.normalized.endswith(" (rune)")
    ]
    if runes:
        result["runeLines"] = runes
    return result


def _registry_allows_clipboard(lang: str) -> bool:
    return is_capability_enabled(lang, "clipboard")


class _TradeClass:
    """Class-scoped client names for non-equipment. Never part of the PoB index."""

    def __init__(self, label: str, group: dict[str, Any], data: dict[str, Any]) -> None:
        self.label = label
        self.names: dict[str, set[_Item]] = defaultdict(set)
        self.prefixes = frozenset(group["prefixes"])
        self.suffixes = frozenset(group["suffixes"])
        self.cut_gems = False
        for base in group["bases"]:
            name = data["items"].get(base) or data["gems"][base]
            item = _Item(base, base, label)
            self.names[base].add(item)
            self.names[name].add(item)

    @classmethod
    def from_gems(
        cls, label: str, gems: Iterable[Mapping[str, Any]]
    ) -> "_TradeClass":
        """가공된 스킬·보조 젬. 그 클래스에 속한 젬의 영문·한국어 이름만 베이스로 인정한다."""
        group = cls(label, {"bases": (), "prefixes": (), "suffixes": ()}, {})
        group.cut_gems = True
        for gem in gems:
            item = _Item(gem["name"], gem["name"], label)
            group.names[gem["name"]].add(item)
            if gem.get("nameKo"):
                group.names[gem["nameKo"]].add(item)
        return group

    def accepts(self, rarity: str) -> bool:
        if self.cut_gems:
            return rarity == "Gem"
        if self.prefixes or self.suffixes:
            return rarity in ("Normal", "Magic", "Rare")
        return rarity in ("Normal", "Currency") or (
            rarity == "Gem" and self.label.startswith("Uncut ")
        )

    def bases(self, title: str, rarity: str) -> set[_Item]:
        if rarity != "Magic" or title in self.names:
            return self.names.get(title, set())
        # Only remove complete, class-specific affixes from the client tables.
        stems = [title]
        stems.extend(
            title[len(prefix) + 1 :]
            for prefix in self.prefixes
            if title.startswith(prefix + " ")
        )
        candidates: set[_Item] = set()
        for stem in stems:
            candidates.update(self.names.get(stem, ()))
            for suffix in self.suffixes:
                if stem.endswith(" " + suffix):
                    candidates.update(self.names.get(stem[: -len(suffix) - 1], ()))
        return candidates


class _Catalog:
    """A game-specific reverse index. Only published dictionary data is cached."""

    def __init__(self, game: GameId, bundle: I18nBundle, db: DbStore) -> None:
        self.game = game
        self._db = db
        self.types = _TYPES if game == "poe2" else {**_TYPES, "육척봉": "Staff"}
        self.marks = _POE2_MARKS if game == "poe2" else _MARKS
        self.flags = _POE2_FLAGS if game == "poe2" else _FLAGS
        self.properties = _POE2_PROPERTIES if game == "poe2" else _PROPERTIES
        data = json.loads(bundle.body(game, "ko"))
        self.trade_classes: dict[str, _TradeClass] = {}
        if game == "poe2":
            for label, group in data.get("tradeBases", {}).items():
                trade_class = _TradeClass(label, group, data)
                self.trade_classes[label] = self.trade_classes[group["ko"]] = (
                    trade_class
                )
        self.index = _StatIndex(data["exactStats"], data["statTemplates"], "ko")
        self.multiline_lengths: dict[str, set[int]] = defaultdict(set)
        for pattern in chain(
            self.index.exact,
            self.index.templates,
            self.index.english_exact,
            self.index.english_templates,
        ):
            if "\n" in pattern:
                first = _SLOT.sub("#", pattern.partition("\n")[0])
                self.multiline_lengths[first].add(pattern.count("\n") + 1)
        self.items: dict[str, set[_Item]] = defaultdict(set)
        self.item_name_lengths: frozenset[int] = frozenset()
        self.base_skills: dict[str, set[_Stat]] = defaultdict(set)
        self.augment_levels: dict[str, int] = {}
        self.unindexed_titles: dict[str, str | None] = {}
        self.affixes: dict[tuple[str, str, str], set[_Affix]] = defaultdict(set)
        self.magic_suffixes: set[str] = {""}
        self.desecrated_affixes: dict[tuple[str, str, str], set[_Affix]] = defaultdict(
            set
        )
        self.weapon_types: set[str] = set()
        self.explicit_by_kind: dict[str, set[str]] = defaultdict(set)
        self.desecrated_by_kind: dict[str, set[str]] = defaultdict(set)
        self.has_index = db.has_game(game)
        if not self.has_index:
            for en, ko in data["items"].items():
                self.items[ko].add(_Item(en, en, ""))
            # The translation dictionary collapses all three PoE2 implicit
            # variants to a single name. It cannot verify that base alone.
            if game == "poe2":
                self.items.pop("쌍보석 반지", None)
            return
        index = json.loads(db.get_index_blob(game).raw)
        affixes = json.loads(db.get_affixes_blob(game).raw)
        if (
            index["treeVersion"] != data["treeVersion"]
            or index["pobVersion"] != affixes["pobVersion"]
            or index["game"] != game
            or affixes["game"] != game
        ):
            raise DbUnavailableError(
                "아이템 도감과 번역 사전의 버전이 일치하지 않습니다"
            )
        # Older bundles have no hiddenBases. Never promote a translated title
        # to a base without a matching definition from the native game.
        hidden = index.get("hiddenBases", ()) if game == "poe2" else ()
        for entry in chain(index["items"], hidden):
            kind = entry["itemType"].replace("Handed ", "Hand ")
            # PoE2 groups both weapons under Staff in the base index, but the
            # affix weights distinguish them. PoE1 has a Staff named Quarterstaff.
            if (
                game == "poe2"
                and kind == "Staff"
                and entry["baseName"].endswith(" Quarterstaff")
            ):
                kind = "Quarterstaff"
            if entry.get("slotGroup") == "weapon":
                self.weapon_types.add(kind)
            entry_name = entry.get("name", entry["baseName"])
            # 동전 두 종은 그림만 다르다. 태생 옵션이나 요구 레벨이 다르면 구별한다.
            coin_art = (
                game == "poe2"
                and entry.get("kind") == "base"
                and kind == entry["baseName"] == _POE2_COIN
                and entry_name in (f"{_POE2_COIN} (#1)", f"{_POE2_COIN} (#2)")
                and not entry.get("summaryLines")
            )
            item = _Item(
                _POE2_COIN if coin_art else entry_name,
                entry["baseName"],
                kind,
                tuple(
                    _signature(s, exact_case=game == "poe2")
                    for s in entry.get("summaryLines", ())
                ),
                entry["id"] if entry.get("kind") == "unique" else None,
                entry.get("reqLevel", 0) if game == "poe2" else 0,
                entry.get("id") if entry.get("kind") == "base" else None,
                entry.get("defenceType"),
            )
            if game == "poe2" and not item.unique_id:
                # A grant (e.g. Shrapnel Trap) may appear only in the native
                # base and gem dictionaries. Restrict it to that base below.
                for line in entry.get("summaryLines", ()):
                    if (
                        line.startswith("Grants Skill: ")
                        and line not in self.index.english_exact
                    ):
                        ko = data["gems"].get(line.removeprefix("Grants Skill: "))
                        if ko:
                            self.base_skills["스킬 부여: " + ko].add(_Stat(line))
                            self.base_skills[line].add(_Stat(line))
            for name in (
                entry.get("nameKo"),
                entry_name,
                item.base if not item.unique_id else None,
                data["items"].get(item.name),
            ):
                if name:
                    self.items[name].add(item)
        self.item_name_lengths = frozenset(map(len, self.items))
        if game == "poe2":
            self.augment_levels = {
                row["name"]: row["reqLevel"] for row in index["socketables"]
            }
            # 가공된 젬은 클라이언트 클래스(Skill Gems·Support Gems)로 나뉜다. PoB 젬 목록의
            # 보조 여부가 그 구분과 같으므로 색인으로 두 클래스를 만들고, 한국어 클래스 이름은
            # 클라이언트 ItemClasses 번역을 쓴다.
            for label, support in (("Skill Gems", False), ("Support Gems", True)):
                trade_class = _TradeClass.from_gems(
                    label, (g for g in index["gems"] if g["support"] is support)
                )
                self.trade_classes[label] = trade_class
                self.trade_classes[data["items"][label]] = trade_class
            # Client translations can precede native unique definitions. These
            # are display names only, never evidence for a base or effect.
            for en, ko in data["items"].items():
                if ko and ko not in self.items and en not in self.items:
                    self.unindexed_titles[ko] = (
                        None if ko in self.unindexed_titles else en
                    )
        for family in affixes["families"]:
            pool = family["pool"]
            if pool == "item" or pool in _AFFIX_POOLS.values():
                names = self.affixes
            elif game == "poe2" and pool == "desecrated":
                names = self.desecrated_affixes
            else:
                continue
            # The localized copy can have two English readings differing only
            # in case (e.g. "charge" and "Charge"). Use the pool's spelling.
            exact_case = pool == "desecrated" or pool in _AFFIX_POOLS.values()
            for tier in family["tiers"]:
                labels = [s for s in (tier["affix"], tier.get("affixKo")) if s]
                if pool == "coin" and family["type"] == "Prefix" and not tier["affix"]:
                    # 동전 접두어는 이름이 없으므로 효과와 태그로 검증한다.
                    labels.append("")
                if pool != "desecrated" and family["type"] == "Suffix":
                    self.magic_suffixes.update(" " + s for s in labels)
                stats = tier["stats"]
                if pool == "coin" and len(stats) > 1:
                    # 관통처럼 PoB에서 두 줄로 나뉜 단일 효과도 번역 사전과 대조한다.
                    stats = [*stats, "\n".join(stats)]
                affix = _Affix(
                    tier["id"],
                    tier["affix"],
                    frozenset(
                        _affix_signature(s, exact_case=exact_case) for s in stats
                    ),
                    frozenset(family["tags"]),
                    exact_case,
                )
                for kind in _affix_kinds(family, tier):
                    if pool == "desecrated":
                        self.desecrated_by_kind[kind].update(affix.stats)
                    else:
                        self.explicit_by_kind[kind].update(affix.stats)
                    for label in labels:
                        names[kind, family["type"], label.removeprefix("- ")].add(affix)

    def unique_explicits(self, unique_id: str, base: str) -> dict[str, frozenset[str]]:
        # Index summaries are truncated and can also contain implicit effects.
        blob = self._db.get_detail_blob(self.game, "items", unique_id)
        if blob is None:
            return {}
        detail = json.loads(blob.raw)
        items = [detail["item"], *(v["item"] for v in detail.get("variants", ()))]
        return _grouped(
            (_signature(line), line)
            for item in items
            if item["baseName"] == base
            for line in item["explicits"]
        )

    def item_detail(self, item: _Item) -> dict[str, Any] | None:
        key = item.base_id or item.unique_id
        if key is None:
            return None
        blob = self._db.get_detail_blob(self.game, "items", key)
        if blob is None:
            raise DbUnavailableError("베이스의 상세 정보를 확인할 수 없습니다")
        return json.loads(blob.raw)["item"]

    @cached_property
    def rune_stats(self) -> frozenset[str]:
        if self.game != "poe2" or not self.has_index:
            return frozenset()
        # summaryLine에는 첫 홈의 첫 효과만 있다. 검증된 묶음을 한 번 읽고
        # 대소문자까지 PoB와 일치하는 룬 문장만 남긴다.
        raw, _ = read_verified_gzip(
            self._db.bundle_dir / self.game / "socketables.json.gz",
            self._db.manifest(self.game)["files"]["socketables"],
            what="룬 DB",
        )
        # DB가 여러 줄짜리 결속 효과를 줄마다 Bonded: 로 나누어 저장한다.
        # 이 조각들은 사전의 완전한 문장으로만 허용한다.
        fragments = {
            "Bonded: " + line
            for key in chain(self.index.english_templates, self.index.english_exact)
            if key.startswith("Bonded: ") and "\n" in key
            for line in key.removeprefix("Bonded: ").splitlines()
        }
        stats = frozenset(
            _signature(line, exact_case=True)
            for detail in json.loads(raw).values()
            for slot in detail["runeBySlot"].values()
            for line in slot["lines"]
        )
        return stats - fragments

    def stats(self, text: str, *, english: bool = False) -> set[_Stat]:
        if "#" in text or "{" in text or "}" in text:
            return set()
        if self.game == "poe2" and text.startswith("스킬 부여: 레벨 "):
            text = re.sub(r"^스킬 부여: 레벨 ([0-9]+) ", r"스킬 부여: \1레벨 ", text)
        if self.game == "poe2" and (grant := _capped_grant(text)):
            text = grant
            english = text.startswith("Grants Skill:")
        candidates = self.index.match(text, english=english)
        numbers = _ROLL.findall(text)
        key = _ROLL.sub("#", text)
        if not candidates and self.game == "poe2" and not english:
            if wording := _POE2_CLIPBOARD_WORDING.get(key):
                candidates = self.index.match(
                    wording.replace("#", numbers[0]) if numbers else wording
                )
        bonded = "Bonded: " if english else "결속됨: "
        if self.game == "poe2" and text.startswith(bonded) and text.count(":") == 1:
            # 결속 사전에는 charge만 있고 실제 룬은 charges를 쓰기도 한다.
            # 일반 옵션의 번역도 대조하되 ID는 결속 효과에 가져오지 않는다.
            for stat in self.stats(text.removeprefix(bonded), english=english):
                en = "Bonded: " + stat.en
                if any(c.en == en for c in candidates):
                    continue
                template = "Bonded: " + (stat.template or stat.en)
                # Some Bonded templates omit the sign that the game displays.
                unsigned = template.replace("+#", "#")
                signed = (
                    "+" in text
                    and "+#" in template
                    and any(
                        row["en"] == unsigned
                        for row in self.index.english_templates.get(
                            _SLOT.sub("#", unsigned), ()
                        )
                    )
                )
                # 부호나 고정 수치(예: 힘 15당)가 다른 일반 옵션을 섞지 않는다.
                if signed or (
                    _signature(en, exact_case=True) == template
                    and template in self.rune_stats
                ):
                    candidates.add(_Stat(en, template=template))
        return _prefer_identified(candidates)

    def _magic_bases(self, title: str) -> set[_Item]:
        # '석탄 화부'는 동전 제목에서만 인정한다. 접미어 표식은 공식 명칭 '석탄 때기'를 쓴다.
        if self.game == "poe2" and title == "프로스페로의 동전 - 석탄 화부":
            suffixes = self.affixes.get((_POE2_COIN, "Suffix", "Coal Stoker"), ())
            if any(
                a.mod_id == "AssassinCoinCoalStoker1" and a.name == "- Coal Stoker"
                for a in suffixes
            ):
                title = "프로스페로의 동전 - Coal Stoker"
        # "of" can belong to a base (Fists of Stone), and some suffixes
        # don't start with "of". Split only at published label boundaries.
        candidates: set[_Item] = set()
        for ending in self.magic_suffixes:
            if title.endswith(ending):
                stem = title.removesuffix(ending)
                suffix = ending.removeprefix(" ").removeprefix("- ")
                candidates.update(self._magic_stem(stem, suffix))
        return candidates

    def _magic_stem(self, stem: str, suffix: str) -> Iterable[_Item]:
        # A class header is optional. Check both generated names against
        # the same candidate base, including its pool and positive weights.
        # Probe only possible base boundaries, not the entire item catalog.
        for size in self.item_name_lengths:
            start = len(stem) - size
            if start < 0 or (start and stem[start - 1] != " "):
                continue
            prefix = stem[: start - 1] if start else ""
            for item in self.items.get(stem[start:], ()):
                if prefix and (item.affix_kind, "Prefix", prefix) not in self.affixes:
                    continue
                if suffix and (item.affix_kind, "Suffix", suffix) not in self.affixes:
                    continue
                yield item

    def bases(self, title: str, kind: str, rarity: str) -> set[_Item]:
        # Only strip one client label. Runeforged and Runemastered are real bases.
        if self.game == "poe2" and title not in self.items:
            if title.startswith(("특출난 ", "Exceptional ")) or (
                rarity == "Normal" and title.startswith(("상급 ", "Superior "))
            ):
                title = title.partition(" ")[2]
        if rarity == "Magic" and title not in self.items:
            candidates = self._magic_bases(title)
        else:
            candidates = self.items.get(title, set())
        if self.has_index:
            return {
                c
                for c in candidates
                if (not kind or c.kind == kind) and not c.unique_id
            }
        # The translation-only bundle also contains currencies and unique
        # names. Require an equipment type match in the absence of the DB.
        return {
            c
            for c in candidates
            if any(
                c.base.endswith(" " + t)
                for t in ([kind] if kind else self.types.values())
            )
        }


def _line(
    original: str,
    normalized: str | None,
    status: str = "ok",
    reason: str | None = None,
    stat_id: str | None = None,
) -> dict[str, Any]:
    return {
        "original": original,
        "normalized": normalized,
        "status": status,
        "statId": stat_id,
        "reason": reason,
    }


def _result(
    lang: str,
    lines: list[dict[str, Any]],
    raw: str | None = None,
    *,
    block_category: str = "other",
) -> dict[str, Any]:
    unresolved = [line["original"] for line in lines if line["status"] != "ok"]
    blocked = not lines or any(line["normalized"] is None for line in lines)
    result = {
        "detectedLang": lang,
        "status": "blocked" if blocked else "partial" if unresolved else "ok",
        "normalizedRaw": None
        if blocked
        else raw or "\n".join(line["normalized"] for line in lines),
        "lines": lines,
        "unresolvedLines": unresolved,
    }
    if blocked:
        # Include untouched lines when parsing stopped at the item header.
        advanced = any(
            _INLINE_RANGE.search(text)
            or _ADVANCED.fullmatch(text)
            or _POE2_CORRUPTION.fullmatch(text)
            for text in (line["original"].strip() for line in lines)
        )
        result["copyMode"] = "advanced" if advanced else "basic"
        result["blockCategory"] = block_category
    return result


def _header_language(lines: Sequence[str]) -> str | None:
    """앞쪽 줄의 공식 클래스·희귀도 라벨이 가리키는 언어.

    영문 라벨이 먼저 나와도 범위 안의 비영문 라벨이 이긴다.
    """
    filled = (s.strip() for s in lines if s.strip())
    found: list[str] = []
    for _, text in zip(range(_HEADER_SCAN_LINES), filled):
        if label := _HEADER_LABEL.match(text):
            if code := _HEADER_LANGUAGES.get(label[1].strip()):
                found.append(code)
    return next((c for c in found if c != "en"), found[0] if found else None)


def _is_latin(char: str) -> bool:
    # 영문 고유 이름의 발음 구별 기호(Mjölner 등)는 라틴 문자로 둔다.
    return char < "ɐ" or "Ḁ" <= char <= "ỿ"


def _foreign_script(raw: str) -> str | None:
    """영문 클라이언트가 쓰지 않는 문자 체계를 언어 코드로 돌려준다."""
    if raw.isascii():
        return None
    if _KANA.search(raw):
        return "ja"
    if _CYRILLIC.search(raw):
        return "ru"
    # 한자만으로는 일본어와 중국어를 가를 수 없고, 그 밖의 문자는 등록된 언어가 아니다.
    if any(c.isalpha() and not _is_latin(c) for c in raw):
        return "unknown"
    return None


def _log_class_rarities() -> dict[tuple[str, str], tuple[str, ...]]:
    """로그 판정에 쓰는 ItemClasses.Name. 정규화기의 비공식 별칭은 제외한다."""
    equipment = tuple(_RARITIES.values())
    classes = {
        "en": {
            *(_CLASSES.get(t, t + "s") for t in _TYPES.values() if t != "Flask"),
            *_SPECIAL_CLASSES.values(),
            *(label for _, label, _ in _POE2_SUBCLASSES.values()),
        },
        "ko": (_TYPES.keys() - {"석궁", "함정 도구", "플라스크"})
        | _POE2_SUBCLASSES.keys(),
        "ja": set(
            "指輪 アミュレット ベルト 鎧 靴 手袋 兜 盾 矢筒 弓 クロスボウ ワンド セプター "
            "フォーカス スタッフ クォータースタッフ 短剣 鉤爪 スピア 片手斧 両手斧 片手剣 "
            "両手剣 片手メイス 両手メイス ジュエル タリスマン チャーム フレイル バックラー "
            "トラップ ライフフラスコ マナフラスコ タワーシールド クレストシールド タージ "
            "超越の義手 超越の義足 釣り竿 コイン".split()
        ),
    }
    result = {
        (lang, name): equipment for lang, names in classes.items() for name in names
    }
    # 위 장비 표에 없는 클래스와 PoE 2 거래 검색용 클래스(_TradeClass.accepts).
    rollable = ("Normal", "Magic", "Rare")
    currency = ("Normal", "Currency")
    uncut = (*currency, "Gem")
    for en, ko, ja, rarities in (
        ("Abyss Jewels", "심연 주얼", "アビスジュエル", equipment),
        ("Rune Daggers", "룬 단검", "ルーンの短剣", equipment),
        ("Thrusting One Hand Swords", "날카로운 한손 검", "刺突剣", equipment),
        ("Warstaves", "전쟁지팡이", "ウォースタッフ", equipment),
        ("Tinctures", "팅크", "チンキ", equipment),
        ("Utility Flasks", "특수 플라스크", "ユーティリティフラスコ", equipment),
        (
            "Critical Utility Flasks",
            "강력한 특수 플라스크",
            "クリティカルユーティリティフラスコ",
            equipment,
        ),
        ("Hybrid Flasks", "하이브리드 플라스크", "ハイブリッドフラスコ", equipment),
        ("Waystones", "경로석", "ウェイストーン", rollable),
        ("Relics", "유물", "レリック", rollable),
        ("Tablet", "서판", "石板", rollable),
        ("Skill Gems", "스킬 젬", "スキルジェム", ("Gem",)),
        ("Support Gems", "보조 젬", "サポートジェム", ("Gem",)),
        ("Uncut Skill Gems", "미가공 스킬 젬", "スキルジェムの原石", uncut),
        ("Uncut Support Gems", "미가공 보조 젬", "サポートジェムの原石", uncut),
        ("Uncut Spirit Gems", "미가공 정신력 젬", "スピリットジェムの原石", uncut),
        ("Stackable Currency", "중첩 가능 화폐", "スタック可能カレンシー", currency),
        ("Map Fragments", "지도 조각", "マップフラグメント", currency),
        ("Augment", "증강물", "オーグメント", currency),
        ("Breachstones", "균열석", "ブリーチストーン", currency),
        ("Vault Keys", "금고실 열쇠", "聖廟の鍵", currency),
        ("Expedition Logbook", "탐험 일지", "エクスペディションログブック", currency),
        ("Omen", "징조", "お告げ", currency),
        ("Trial Coins", "시련 주화", "試練のコイン", currency),
        ("Pinnacle Keys", "최종 열쇠", "ピナクルキー", currency),
        ("Inscribed Ultimatum", "새겨진 결전", "刻印されたアルティメイタム", currency),
        ("Wombgifts", "생명의 결실", "母胎ギフト", currency),
    ):
        result["en", en] = result["ko", ko] = result["ja", ja] = rarities
    return result


_LOG_CLASS_RARITIES = _log_class_rarities()
_LOG_RARITIES = {
    "ko": {**_RARITIES, "젬": "Gem", "화폐": "Currency"},
    "en": {r: r for r in (*_RARITIES.values(), "Gem", "Currency")},
    "ja": {
        **{_JA_LABELS["ItemDisplayString" + r]: r for r in _RARITIES.values()},
        "ジェム": "Gem",
        "カレンシー": "Currency",
    },
}
_LOG_WARNING = {
    "ko": "아이템 착용 불가. 아이템 효과 미적용",
    "en": "You cannot use this item. Its stats will be ignored",
    "ja": _JA_LABELS["ItemPopupCannotUseItem"],
}
_LOG_UNIDENTIFIED = {
    "ko": "미확인",
    "en": "Unidentified",
    "ja": _JA_LABELS["ItemPopupUnidentified"],
}
_LOG_BODY_LABELS = {
    "ko": ("아이템 레벨", "요구 사항", "레벨|힘|민첩|지능"),
    "en": ("Item Level", "Requirements|Requires", "Level|Str|Dex|Int"),
    "ja": (
        _JA_LABELS["ItemDisplayStringItemLevel"],
        _JA_LABELS["ItemRequirementsLabel"].rstrip("："),
        "レベル|筋力|器用さ|知性",
    ),
}


def _has_item_body(body: list[str], lang: str) -> bool:
    if not body or any(
        (label := _HEADER_LABEL.match(line))
        and (
            label[1].strip() in _HEADER_LANGUAGES
            or _CLASS.fullmatch(line)
            or _RARITY.fullmatch(line)
        )
        for line in body
    ):
        return False
    if body[0] == "--------":
        return len(body) > 1 and body[1] != "--------"

    # 구분선 없이 바로 시작하는 본문은 실제 아이템 레벨·요구치만 근거로 삼는다.
    level, requirements, stat = _LOG_BODY_LABELS[lang]
    if re.fullmatch(rf"{level}\s*[:：]\s*(?:[1-9][0-9]?|100)", body[0]):
        return True
    match = re.fullmatch(rf"(?:{requirements})\s*[:：]\s*(.*)", body[0])
    if not match:
        return False
    value = match[1] or (body[1] if len(body) > 1 else "")
    field = rf"(?:{stat})\s*(?:[:：]\s*)?[0-9]{{1,4}}|[0-9]{{1,4}}\s*(?:{stat})"
    return all(
        re.fullmatch(field, _REQ_MARKERS.sub("", part.strip().removesuffix(" (unmet)")))
        for part in re.split("[,、]", value)
    )


def is_official_item_clipboard(raw: str) -> bool:
    """관리자 실패 로그용 단일 게임 아이템 복사 형식만 검사한다.

    새 베이스·옵션의 해석 실패도 진단하도록 이름과 옵션은 번들 조회 없이 구조만 본다.
    """
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    lang = _header_language(lines)
    if not lang or lang not in _LOG_RARITIES:
        return False

    # 경고는 종류·희귀도 앞이나 이름 앞에 올 수 있고, 별도 구역일 수도 있다.
    warning = _LOG_WARNING[lang]
    for i, line in enumerate(lines[:4]):
        if line in (warning, warning + ("。" if lang == "ja" else ".")):
            start = 2 if i == 3 and lines[2] == "--------" else i
            stop = i + 1
            if stop < len(lines) and lines[stop] == "--------":
                stop += 1
            del lines[start:stop]
            break
    if len(lines) < 4:
        return False
    class_label, rarity_label = get_language_pack(lang).CLIPBOARD_HEADERS
    item = re.fullmatch(rf"{class_label}\s*[:：]\s*(.+)", lines[0])
    grade = re.fullmatch(rf"{rarity_label}\s*[:：]\s*(.+)", lines[1])
    if not item or not grade or not (rarity := _LOG_RARITIES[lang].get(grade[1])):
        return False
    if rarity not in _LOG_CLASS_RARITIES.get((lang, item[1]), ()):
        return False

    named = rarity in ("Rare", "Unique") and _LOG_UNIDENTIFIED[lang] not in lines[3:]
    body_start = 4 if named else 3
    for name in lines[2:body_start]:
        if not any(c.isalpha() for c in name) or not re.fullmatch(
            r"""(?:[^\W_]|[ '"’・、,「」()-])+""", name
        ):
            return False
    return _has_item_body(lines[body_start:], lang)


def detect_clipboard_language(raw: str) -> str:
    """게임 클라이언트 언어: "en", "ko", "ja", "zh-tw", "ru" 또는 "unknown".

    영문이 아닌 공식 헤더가 가장 강한 근거다(한글 메모가 섞여도 그 언어다).
    영문 헤더는 한국어 문법도 받아들이므로 언어를 정하지 않는다. 그다음 한글이
    한 글자라도 있으면 한국어 문법이 해석하고, 해석하지 못한 줄은 그 안에서
    차단한다. 영문은 다른 언어의 헤더도 문자 체계도 없을 때만이다.
    """
    if not raw.strip():
        return "unknown"
    header = _header_language(raw.splitlines())
    if header is not None and header != "en":
        return header
    if _HANGUL.search(raw):
        return "ko"
    return _foreign_script(raw) or "en"


def _unsupported_language(lang: str, lines: Sequence[str]) -> dict[str, Any]:
    reason = "지원하지 않는 게임 언어입니다"
    return _result(
        lang,
        [
            _line(s, None, "unknown", reason) if s.strip() else _line(s, "")
            for s in lines
        ],
        block_category="unsupported_language",
    )


class _KoreanItem:
    def __init__(
        self, catalog: _Catalog, raw: list[str], *, trade: bool = False
    ) -> None:
        self.catalog = catalog
        self.raw = raw
        self.trade = trade
        self.trade_failure = ""
        self.trade_lines: list[dict[str, Any]] = []
        self.class_label = ""
        self.rarity = ""
        self.block_category = "other"
        self.lines = [
            _line(s, None, "unknown", "해석할 수 없는 줄입니다")
            if s.strip()
            else _line(s, "")
            for s in raw
        ]
        self.kind = ""
        self.affix_kind = ""
        self.bases: set[_Item] = set()
        self.variants: set[_Item] = set()
        self.item_level = ""
        self.flagged = False
        self.display_flags: set[int] = set()
        self.section = ""
        self.affix_mark = ""
        self.requirements: dict[int, tuple[str, str]] = {}
        self.reported: dict[str, str] = {}
        self.adjusted_requirements = False
        self.socket_count = 0
        self.rune_lines: dict[int, str] = {}
        self.pending_header: int | None = None
        self.affix_header: int | None = None
        self.multiline_ends: dict[int, int] = {}
        self.affixes: set[_Affix] = set()
        self.unique: _Item | None = None
        self.unique_name = ""
        self.unique_stats: dict[str, frozenset[str]] | None = None
        self.type_stats: set[str] | None = None
        self.seen_properties: set[str] = set()
        self.seen_effects: dict[tuple[str, str], int | None] = {}

    def hold(
        self,
        i: int,
        reason: str,
        *,
        ambiguous: bool = False,
        normalized: str | None = None,
        category: str = "other",
    ) -> None:
        if normalized is None and self.block_category == "other":
            self.block_category = category
        # 베이스나 홈 검증에서 나중에 보류해도 해당 옵션의 원문 줄에만 적용한다.
        for j in range(i, self.multiline_ends.get(i, i) + 1):
            self.lines[j] = _line(
                self.raw[j], normalized, "ambiguous" if ambiguous else "unknown", reason
            )

    def _headerless_reason(self, first: int, rest: list[int]) -> str | None:
        """Explain incomplete copies without turning them into item input."""
        text = self.raw[first].strip()
        if not rest:
            # A copied stat may lack the space before a signed value.
            effect = re.sub(r"(?<=[가-힣])(?=[+-][0-9])", " ", text)
            if _ROLL.search(effect) and self.catalog.stats(effect):
                return "single_mod_line"
            return None
        # Pasted tooltip fragments can list title, base and class on separate
        # lines. Require an item property too, not just a missing separator.
        if len(rest) < 3 or ":" in text:
            return None
        base = self.raw[rest[0]].strip()
        kind = self.catalog.types.get(self.raw[rest[1]].strip())
        if not kind or base not in self.catalog.items:
            return None
        for i in rest[2:]:
            key, _, value = self.raw[i].strip().partition(":")
            label = self.catalog.properties.get(key)
            if label and _property_value(
                label, value.strip(), game=self.catalog.game, kind=kind
            ):
                return "partial_item_copy"
        return None

    def parse(self) -> dict[str, Any]:
        indices = [i for i, s in enumerate(self.raw) if s.strip()]

        def next_header_line() -> int:
            # 착용 불가 경고가 종류나 희귀도 앞에 붙으면 바로 뒤 구분선까지만 뺀다.
            i = indices.pop(0)
            if indices and _CANNOT_USE.fullmatch(self.raw[i].strip()):
                self.lines[i] = _line(self.raw[i], "")
                i = indices.pop(0)
                if indices and self.raw[i].strip() == "--------":
                    self.lines[i] = _line(self.raw[i], "")
                    i = indices.pop(0)
            return i

        trade_class = None
        subclass = None
        i = next_header_line()
        if header := _CLASS.fullmatch(self.raw[i].strip()):
            value = _CLASS_ALIASES.get(header[1], header[1])
            if self.trade:
                trade_class = self.catalog.trade_classes.get(value)
            if self.catalog.game == "poe2":
                subclass = next(
                    (
                        row
                        for ko, row in _POE2_SUBCLASSES.items()
                        if value in (ko, row[1])
                    ),
                    None,
                )
            self.kind = self.catalog.types.get(value, "")
            if not self.kind:
                self.kind = next(
                    (
                        t
                        for t in self.catalog.types.values()
                        if value in (t, _CLASSES.get(t, t + "s"))
                    ),
                    "",
                )
            if trade_class:
                self.class_label = trade_class.label
            elif subclass:
                self.kind, self.class_label, _ = subclass
            elif self.kind:
                self.class_label = _SPECIAL_CLASSES.get(
                    value, _CLASSES.get(self.kind, self.kind + "s")
                )
            if self.class_label:
                self.lines[i] = _line(self.raw[i], "Item Class: " + self.class_label)
            else:
                self.block_category = "unrecognized_base"
                if self.trade and self.catalog.game == "poe2":
                    self.trade_failure = "unsupported_class"
                    return _result("ko", self.lines, block_category=self.block_category)
            if not indices:
                self.hold(i, "희귀도와 베이스가 없습니다")
                return _result("ko", self.lines, block_category="header_missing")
            i = next_header_line()
        match = _RARITY.fullmatch(self.raw[i].strip())
        rarity = _RARITIES.get(match[1], match[1].title()) if match else ""
        if self.trade and self.catalog.game == "poe2" and rarity == "Relic":
            rarity = "Unique"
        if trade_class:
            rarity = {"화폐": "Currency", "젬": "Gem"}.get(rarity, rarity)
        valid_rarity = (
            trade_class.accepts(rarity) if trade_class else rarity in _RARITIES.values()
        )
        named = rarity in ("Rare", "Unique")
        # Unidentified rares and uniques show a single base line and no title.
        if named and self.catalog.game == "poe2" and not trade_class:
            named = not any(
                self.raw[j].strip() in ("미확인", "Unidentified") for j in indices[1:]
            )
        if not valid_rarity or len(indices) < 1 + int(named):
            if match and not valid_rarity:
                self.trade_failure = "unsupported_rarity"
            self.hold(i, "희귀도 또는 베이스를 확인할 수 없습니다")
            result = _result("ko", self.lines, block_category="header_missing")
            if not header and not match and not self.trade:
                if reason := self._headerless_reason(i, indices):
                    result["reasonCode"] = result["blockCategory"] = reason
            return result
        self.rarity = rarity
        self.lines[i] = _line(self.raw[i], "Rarity: " + rarity)
        # 인게임에서 착용 불가 아이템을 복사하면 희귀도 직후에 경고 줄과 구분선(`--------`)이
        # 먼저 나오고 그 다음 섹션에 아이템 이름·베이스가 위치한다.
        # 제목/베이스 줄 인덱스가 밀리지 않도록 경고 줄과 직후 구분선을 함께 건너뛴다.
        while indices:
            head = self.raw[indices[0]].strip()
            if _CANNOT_USE.fullmatch(head) or re.fullmatch(r"-{4,}", head):
                skip_idx = indices.pop(0)
                self.lines[skip_idx] = _line(self.raw[skip_idx], "")
                continue
            break
        if len(indices) < 1 + int(named):
            self.hold(i, "희귀도 또는 베이스를 확인할 수 없습니다")
            return _result("ko", self.lines, block_category="header_missing")
        title = indices.pop(0) if named else None
        while indices and _CANNOT_USE.fullmatch(self.raw[indices[0]].strip()):
            skip_idx = indices.pop(0)
            self.lines[skip_idx] = _line(self.raw[skip_idx], "")
        if not indices:
            self.hold(i, "희귀도 또는 베이스를 확인할 수 없습니다")
            return _result("ko", self.lines, block_category="header_missing")
        base = indices.pop(0)
        if title is not None and rarity == "Rare":
            name = self.raw[title].strip()
            if re.search(r"[:：{}]|--------", name):
                return _result("ko", self.lines, block_category="header_missing")
            # Native PoB replaces Hangul with question marks. The random
            # display name has no effect on stats and remains in original.
            self.lines[title] = _line(
                self.raw[title], "Rare Item" if _HANGUL.search(name) else name
            )
        if trade_class:
            return self.parse_trade_base(trade_class, base, indices)
        self.bases = self.catalog.bases(self.raw[base].strip(), self.kind, rarity)
        if subclass:
            self.bases = {
                b
                for b in self.bases
                if b.base.endswith(subclass[2])
                or (
                    self.class_label == "Tower Shields"
                    and b.base in ("Golden Flame", "Golden Shield")
                )
            }
        if self.class_label in ("Life Flasks", "Mana Flasks"):
            self.bases = {
                b
                for b in self.bases
                if b.base.endswith(" " + self.class_label.removesuffix("s"))
                or (b.base == "Anemic Flask" and self.class_label == "Mana Flasks")
            }
        if title is not None and rarity == "Unique":
            self.identify_unique(title, self.raw[title].strip())
            if self.lines[title]["normalized"] is None:
                self.block_category = "unrecognized_base"
        if self.bases and not self.kind:
            types = {b.kind for b in self.bases}
            if len(types) == 1:
                self.kind = next(iter(types))
        affix_kinds = {b.affix_kind for b in self.bases}
        if len(affix_kinds) == 1:
            self.affix_kind = next(iter(affix_kinds))
        if self.bases and (
            rarity in ("Rare", "Magic")
            or (self.unique_name and self.catalog.game == "poe2")
        ):
            self.type_stats = self.catalog.explicit_by_kind.get(self.affix_kind)
        self.variants = self.bases
        last_separator = (
            next(
                (i for i in reversed(indices) if self.raw[i].strip() == "--------"),
                None,
            )
            if self.unique_name
            else None
        )
        effect_end = -1
        for pos, i in enumerate(indices):
            if i <= effect_end:
                continue
            after_unique = (
                i == last_separator
                and self.section == "Unique"
                and self.pending_header is None
            )
            text = self.raw[i].strip()
            self.parse_line(i, text)
            effect_end = self.multiline_ends.get(i, i)
            if after_unique or (
                self.catalog.game == "poe2"
                and self.unique_name
                and text == "--------"
                and (self.seen_effects or self.trade_lines)
            ):
                # A separate flag or socket hint can follow the flavour block.
                end = pos + 1
                while (
                    end < len(indices) and self.raw[indices[end]].strip() != "--------"
                ):
                    end += 1
                if self.flavour_tail(
                    indices[pos + 1 : end], exact_only=not after_unique
                ):
                    effect_end = indices[end - 1]
        self.close_section()
        if (
            self.catalog.game == "poe2"
            and len(self.bases) > 1
            and all(
                line["status"] == "ok" for i, line in enumerate(self.lines) if i != base
            )
        ):
            self.resolve_requirements()
        if len(self.bases) == 1:
            chosen = next(iter(self.bases))
            self.lines[base] = _line(self.raw[base], chosen.base)
            if self.rune_lines:
                detail = self.catalog.item_detail(self.unique or chosen)
                if detail is not None and self.socket_count > detail.get(
                    "maxRuneSockets", 0
                ):
                    for index in self.rune_lines:
                        self.hold(
                            index,
                            "아이템의 룬 홈 개수를 확인할 수 없습니다",
                            category="rune_conflict",
                        )
        else:
            # Without a verified base the modifier pool may itself be ambiguous.
            self.block_category = "unrecognized_base"
            self.hold(
                base,
                "아이템 종류와 태생 옵션으로 베이스를 확정할 수 없습니다",
                ambiguous=bool(self.bases),
            )
        result = _result("ko", self.lines, block_category=self.block_category)
        if self.rune_lines and result["normalizedRaw"]:
            result["runeLines"] = list(self.rune_lines.values())
        if (
            not self.trade
            and self.catalog.game == "poe2"
            and (self.requirements or self.display_flags)
            and result["normalizedRaw"]
        ):
            result["normalizedRaw"] = self.poe2_item_text()
        return result

    def parse_trade_base(
        self, group: _TradeClass, base: int, indices: list[int]
    ) -> dict[str, Any]:
        # Non-equipment has no PoB equipment modifier pool. Keep unverified
        # effects visible to the caller and never turn them into stat filters.
        self.bases = group.bases(self.raw[base].strip(), self.rarity)
        valid_requirements = True
        for i in indices:
            text = self.raw[i].strip()
            if text == "--------":
                self.parse_line(i, text)
            elif group.label == "Augment" and (
                text.startswith(
                    ("요구 사항:", "요구사항:", "Requirements:", "Requires:")
                )
                or (
                    self.section == "requirements"
                    and text.startswith(("레벨:", "Level:"))
                )
            ):
                self.parse_line(i, text)
                if self.lines[i]["status"] != "ok":
                    valid_requirements = False
        # Two distinct Warding Runes have the same Korean name. Only the
        # exact, unmodified required level distinguishes them (not item level).
        if (
            len(self.bases) > 1
            and valid_requirements
            and not self.adjusted_requirements
        ):
            level = self.reported.get("Level")
            levels = self.catalog.augment_levels
            if level and all(b.base in levels for b in self.bases):
                matches = {b for b in self.bases if str(levels[b.base]) == level}
                if len(matches) == 1:
                    self.bases = matches
        if len(self.bases) == 1:
            self.lines[base] = _line(self.raw[base], next(iter(self.bases)).base)
        return _result("ko", self.lines, block_category="unrecognized_base")

    def resolve_requirements(self) -> None:
        # Mods can raise the reported level. The item level is unrelated.
        # Prefer matching attributes when a lower-level base has been upgraded.
        level = self.reported.get("Level")
        if not level or self.adjusted_requirements or len(level) > 3:
            return
        eligible = {b for b in self.bases if b.req_level <= int(level)}
        attributes = {k.lower(): v for k, v in self.reported.items() if k != "Level"}
        if attributes:
            matching = set()
            for base in eligible:
                detail = self.catalog.item_detail(base)
                if detail is None:
                    return
                if all(
                    str(detail["requirements"].get(k)) == v
                    for k, v in attributes.items()
                ):
                    matching.add(base)
            eligible = matching
        if len(eligible) > 1:
            eligible = {b for b in eligible if b.req_level == int(level)}
        if len(eligible) == 1:
            self.bases = eligible

    def identify_unique(self, title: int, name: str) -> None:
        entries = self.catalog.items.get(name, ())
        if (
            not entries
            and self.catalog.game == "poe2"
            and self.catalog.has_index
            and self.bases
        ):
            if re.search(r"[:：{}]|--------", name):
                self.hold(title, "고유 아이템 이름 형식이 잘못되었습니다")
                return
            if name not in self.catalog.unindexed_titles:
                self.unique_name = "Unique Item"
                self.hold(
                    title,
                    "고유 이름을 확인할 수 없어 베이스와 복사한 효과만 비교합니다",
                    normalized=self.unique_name,
                )
                return
            translated = self.catalog.unindexed_titles[name]
            if not translated:
                self.hold(
                    title, "고유 이름의 영문 후보가 여러 개입니다", ambiguous=True
                )
                return
            self.unique_name = translated
        else:

            def _root_base(name_en: str) -> str:
                for prefix in _RUNIC_BASE_PREFIXES:
                    if name_en.startswith(prefix):
                        return name_en[len(prefix) :]
                return name_en

            bases = {b.base for b in self.bases}
            base_roots = {_root_base(b) for b in bases}
            options = {
                c
                for c in entries
                if c.unique_id and (c.base in bases or c.base in base_roots)
            }
            if len(options) != 1:
                self.hold(
                    title,
                    "고유 아이템 이름과 베이스를 확인할 수 없습니다",
                    ambiguous=bool(options),
                )
                return
            self.unique = next(iter(options))
            self.bases = {
                b
                for b in self.bases
                if b.base == self.unique.base or _root_base(b.base) == self.unique.base
            }
            self.unique_name = self.unique.name
        self.lines[title] = _line(self.raw[title], self.unique_name)

    def is_item_hint(self, text: str) -> bool:
        # Keep the original line in diagnostics. These exact instructions are
        # neither modifiers nor evidence of Corrupted / Desecrated state.
        if self.catalog.game != "poe2":
            return False
        if text in (
            "이 아이템을 영혼의 우물로 가져가 훼손된 속성을 드러내십시오.",
            "Take this item to the Well of Souls to reveal the Desecrated Modifier",
        ):
            return any(
                line.strip()
                in (
                    "훼손된 접두어",
                    "훼손된 접미어",
                    "Desecrated Prefix",
                    "Desecrated Suffix",
                )
                for line in self.raw
            )
        if self.kind == "Quiver":
            return bool(_POE2_QUIVER_HINT.fullmatch(text))
        if self.kind in ("Charm", "Flask") and not self.section:
            # 지속시간과 충전량, 회복량은 PoB가 베이스와 실제 옵션으로 계산한다.
            if _POE2_CHARGE_DISPLAY.fullmatch(text):
                return True
            if self.kind == "Charm":
                return bool(_POE2_CHARM_DISPLAY.fullmatch(text)) or (
                    text == "조건이 충족되면 자동으로 사용됩니다." + _POE2_REFILL_HINT
                )
            if recovery := _POE2_FLASK_RECOVERY.fullmatch(text):
                resource = "Life" if recovery[1] == "생명력" else "Mana"
                return any(
                    b.base.endswith(f" {resource} Flask")
                    or (resource == "Mana" and b.base == "Anemic Flask")
                    for b in self.bases
                )
            return text == "마시려면 우클릭하십시오." + _POE2_REFILL_HINT
        if self.kind == "Jewel":
            return bool(_POE2_JEWEL_HINT.fullmatch(text)) or (
                bool(_POE2_DESECRATION_HINT.fullmatch(text))
                and any(b.base == "Timeless Jewel" for b in self.bases)
            )
        return False

    def flavour_tail(self, indices: list[int], *, exact_only: bool) -> bool:
        """Only a final block after an advanced unique header can be unverified."""
        if not indices:
            return False
        texts = [self.raw[i].strip() for i in indices]
        if any(
            t in self.catalog.flags
            or t in self.catalog.flags.values()
            or self.is_item_hint(t)
            for t in texts
        ):
            return False
        flavour = lookup_unique_flavour(
            self.catalog.game, {"rarity": "Unique", "title": self.unique_name}
        )
        if flavour and texts in flavour:
            for i in indices:
                self.lines[i] = _line(self.raw[i], "")
            return True
        if exact_only:
            return False
        # The client dictionary may already translate the whole passage. PoB
        # ignores that trailing section; retain its line translations as usual.
        if "\n".join(texts) in self.catalog.index.exact:
            return False
        if any(re.search(r"[0-9%+{}():#]", t) for t in texts) or not re.search(
            r"[.!?…]", " ".join(texts)
        ):
            return False
        for i in indices:
            self.hold(
                i,
                "마지막 설명 문구를 확인할 수 없어 계산에서 제외했습니다",
                normalized="",
            )
        return True

    def poe2_item_text(self) -> str:
        # PoE2 reads separate "Str: 40" lines as modifiers. Preserve the line
        # translations for diagnostics, joining only the native input.
        requires = _requires_text(self.requirements.values())
        first = next(iter(self.requirements), None)
        text = "\n".join(
            requires if i == first else line["normalized"]
            for i, line in enumerate(self.lines)
            if line["normalized"] != "Requirements:"
            and i not in self.display_flags
            and (i == first or i not in self.requirements)
        )
        # PoB maps Foil Unique to RELIC but can also parse the flag as a modifier.
        if any(
            self.lines[i]["normalized"] == "Foil Unique" for i in self.display_flags
        ):
            return text.replace("Rarity: Unique", "Rarity: Relic", 1)
        return text

    def close_section(self) -> None:
        if self.pending_header is not None:
            self.hold(self.pending_header, "고급 복사 표식 다음에 효과가 없습니다")
            self.pending_header = None
        self.section = ""
        self.affix_mark = ""
        self.affix_header = None
        self.affixes.clear()

    def parse_line(self, i: int, text: str) -> None:
        if text == "--------":
            self.close_section()
            self.lines[i] = _line(self.raw[i], text)
            return
        if _CANNOT_USE.fullmatch(text) or self.is_item_hint(text):
            self.lines[i] = _line(self.raw[i], "")
            return
        if text in ("요구 사항:", "요구사항:", "Requirements:"):
            self.section = "requirements"
            self.lines[i] = _line(self.raw[i], "Requirements:")
            return
        if self.catalog.game == "poe2" and (
            inline := _INLINE_REQUIREMENTS.fullmatch(text)
        ):
            requirements = _inline_requirements(inline[1])
            if not requirements or not self.seen_properties.isdisjoint(requirements):
                self.hold(
                    i,
                    "요구 사항의 형식이 잘못되었거나 중복되었습니다",
                    category="unrecognized_property",
                )
                return
            self.seen_properties.update(requirements)
            self.reported.update(requirements)
            if _AUGMENTED.search(inline[1]):
                self.adjusted_requirements = True
            self.lines[i] = _line(self.raw[i], _requires_text(requirements.items()))
            return
        if text in self.catalog.flags or text in self.catalog.flags.values():
            self.flagged = True
            flag = self.catalog.flags.get(text, text)
            if flag == "Foil Unique" and not self.unique:
                self.hold(i, "반짝이 버전의 고유 아이템을 확인할 수 없습니다")
                return
            if flag == "Unidentified" and not self.trade:
                self.hold(i, "미확인 아이템은 감정한 뒤 다시 복사해 주세요")
                return
            if flag in _POE2_DISPLAY_FLAGS.values():
                self.display_flags.add(i)
            self.lines[i] = _line(self.raw[i], flag)
            return
        if text.endswith("}") and (match := _ADVANCED.fullmatch(text)):
            self.advanced(i, match)
            return
        if text.startswith("{"):
            self.close_section()
            if (
                self.catalog.game == "poe2"
                and self.kind in self.catalog.types.values()
                and self.kind not in ("Flask", "Charm")
                and _POE2_CORRUPTION.fullmatch(text)
            ):
                self.section = "enchant"
                self.pending_header = i
                self.lines[i] = _line(self.raw[i], "{ Corruption Enhancement }")
                return
            self.section = "invalid"
            self.hold(i, "고급 복사 표식을 확인할 수 없습니다")
            return
        key, colon, raw_value = text.partition(":")
        fields = (
            _REQUIREMENTS if self.section == "requirements" else self.catalog.properties
        )
        if colon and (key in fields or key in fields.values()):
            label = fields.get(key, key)
            raw_value = raw_value.strip()
            if self.section == "requirements":
                if _AUGMENTED.search(raw_value):
                    self.adjusted_requirements = True
                raw_value = _REQ_MARKERS.sub("", raw_value)
            value = _property_value(
                label, raw_value, game=self.catalog.game, kind=self.kind
            )
            if label == "Sockets" and value and value.startswith("J"):
                # Jewel sockets must match the unique's actual layout (Tabula Rasa).
                detail = self.catalog.item_detail(self.unique) if self.unique else None
                if not detail or "Sockets: " + value not in detail["raw"].splitlines():
                    value = None
            catalyst = label in _POE2_CATALYST_QUALITY.values()
            property_key = "Quality" if catalyst else label
            if value is not None and property_key not in self.seen_properties:
                self.seen_properties.add(property_key)
                if self.section == "requirements":
                    self.requirements[i] = (label, value)
                    self.reported[label] = value
                elif label == "Item Level":
                    self.item_level = value
                elif catalyst:
                    # 일반 접사 제작 비교에는 기폭제로 증폭된 수치를 넘기지 않는다.
                    self.flagged = True
                elif label == "Sockets" and re.fullmatch(r"S(?:[- ]S)*", value):
                    self.socket_count = value.count("S")
                self.lines[i] = _line(self.raw[i], label + ": " + value)
            else:
                self.hold(
                    i,
                    "속성이나 홈의 형식이 잘못되었거나 중복되었습니다",
                    category="unrecognized_property",
                )
            return
        if self.section == "requirements":
            self.hold(i, "해석할 수 없는 줄입니다", category="unrecognized_property")
            return
        if self.section == "invalid":
            return
        self.pending_header = None
        self.parse_effect(i, text)

    def effect_parts(self, text: str) -> tuple[str, str, bool]:
        mark = ""
        # PoE2 can put Unscalable Value on either side of the final marker.
        unscalable = False
        if self.catalog.game == "poe2":
            text, removed = _UNSCALABLE.subn("", text, count=1)
            unscalable = bool(removed)
        if text.endswith(")"):
            effect, _, suffix = text.rpartition("(")
            mark = self.catalog.marks.get(suffix[:-1], "")
            if mark:
                text = effect.rstrip()
        if not unscalable and (mark or self.catalog.game != "poe2"):
            text, removed = _UNSCALABLE.subn("", text, count=1)
            unscalable = bool(removed)
        if self.catalog.game == "poe2" and self.section and "(" in text:
            text = _POE2_FIXED_ROLL.sub("", text)
        return text, mark, unscalable

    def effect_stats(self, text: str) -> set[_Stat]:
        return self.catalog.stats(text, english=self.trade and not _HANGUL.search(text))

    def matches_corruption(self, stat: _Stat) -> bool:
        """Disambiguate only dictionary candidates with a matching ModCorrupted.lua roll."""
        en = stat.en
        kind = self.kind
        if kind == "Amulet":
            return en in {
                "Leech 3% of Physical Attack Damage as Life",
                "Leech 2% of Physical Attack Damage as Mana",
            } or bool(
                re.fullmatch(
                    r"Charms gain 0\.(?:0[89]|1[0-7]?)(?:\(0\.08-0\.17\))? charges per Second",
                    en,
                )
            )
        if kind in ("Ring", "Quiver"):
            return bool(
                re.fullmatch(r"(?:2[0-9]|30)(?:\(20-30\))?% increased Damage", en)
            )
        if kind == "Jewel":
            return en in {"Immune to Maim", "You cannot be Hindered"}
        if kind not in self.catalog.weapon_types:
            return all(b.defence_type == "ar_ev" for b in self.bases) and bool(
                re.fullmatch(
                    r"(?:1[5-9]|2[0-5])(?:\(15-25\))?% increased Armour and Evasion", en
                )
            )
        if stat.template in _POE2_ELEMENTAL_ENCHANTS:
            return _signature(en) in self.catalog.explicit_by_kind.get(kind, set())
        if en == "Bow Attacks fire an additional Arrow":
            return kind == "Bow"
        if en == "Loads an additional bolt":
            return kind == "Crossbow"
        if en == "Grants 1 Rage on Hit":
            return kind in {
                "Dagger",
                "Flail",
                "Quarterstaff",
                "Spear",
            } or kind.endswith((" Axe", " Mace", " Sword"))
        if stat.template != "Adds # to # Chaos damage" or en.count("(") not in (0, 2):
            return False
        # Bows use the one-hand roll. The trade template spells "damage" with a lowercase d.
        if kind in _POE2_ONE_HAND_WEAPONS or kind == "Claw":
            return bool(
                re.fullmatch(
                    r"Adds (?:[7-9]|1[01])(?:\(7-11\))? to 1[2-8](?:\(12-18\))? Chaos damage",
                    en,
                )
            )
        return kind in _POE2_TWO_HAND_WEAPONS and bool(
            re.fullmatch(
                r"Adds 1[0-6](?:\(10-16\))? to (?:1[7-9]|2[0-5])(?:\(17-25\))? Chaos damage",
                en,
            )
        )

    def read_effect(self, i: int, text: str) -> tuple[str, str, bool, set[_Stat]]:
        text, mark, unscalable = self.effect_parts(text)
        options = self.effect_stats(text)
        if text in self.catalog.base_skills:
            return text, mark, unscalable, options

        # 사전에 등록된 길이만 검사한다. 기본 복사는 마지막 줄에만 표식이 있고
        # PoB용 영문으로 변환한 입력은 모든 줄에 같은 표식이 있다.
        lengths = self.catalog.multiline_lengths.get(_ROLL.sub("#", text), ())
        for length in sorted(lengths, reverse=True):
            end = i + length - 1
            if end >= len(self.raw):
                continue
            tail = [line.strip() for line in self.raw[i + 1 : end + 1]]
            if any(not s or s == "--------" or s.startswith("{") for s in tail):
                continue
            parts = [self.effect_parts(s) for s in tail]
            if any(p[1:] != (mark, unscalable) for p in parts[:-1]):
                continue
            _, last_mark, last_unscalable = parts[-1]
            if (mark or unscalable) and (mark, unscalable) != (
                last_mark,
                last_unscalable,
            ):
                continue
            tail = [p[0] for p in parts]
            joined = "\n".join([text, *tail])
            combined = self.effect_stats(joined)
            if not combined:
                continue
            # 독립적으로 해석되는 연속 옵션은 각각의 거래 필터와 중복 검사를 보존한다.
            if options and all(self.effect_stats(s) for s in tail):
                # 덫의 두 번째 줄은 단독으로는 모호하고, 색인에는 첫 줄만 있다.
                # DB 상세에 두 줄이 통째로 있는 고정 효과만 결합한다.
                if (
                    self.catalog.game != "poe2"
                    or (last_mark or self.section) != "implicit"
                    or len(self.bases) != 1
                    or len(combined) != 1
                    or len(tail) != 1
                ):
                    continue
                base = next(iter(self.bases))
                en = next(iter(combined)).en
                if en not in self.catalog.index.english_exact or "\n" not in en:
                    continue
                detail = self.catalog.item_detail(base)
                if (
                    not detail
                    or f"\n{en}\n" not in "\n" + "\n".join(detail["implicits"]) + "\n"
                ):
                    continue
            self.multiline_ends[i] = end
            return joined, last_mark, last_unscalable, combined
        return text, mark, unscalable, options

    def parse_effect(self, i: int, text: str) -> None:
        text, mark, unscalable, options = self.read_effect(i, text)
        if (
            not self.trade
            and "rune" in (mark, self.section)
            and (self.catalog.game != "poe2" or not self.socket_count)
        ):
            self.hold(
                i, "룬 효과를 적용할 홈을 확인할 수 없습니다", category="rune_conflict"
            )
            return
        section_scope = (
            self.section if self.section in ("implicit", "rune", "enchant") else ""
        )
        if (
            (
                mark in ("implicit", "rune")
                and self.section in ("Prefix", "Suffix", "Unique")
            )
            or (section_scope and mark and mark != section_scope)
            or (self.affix_mark and mark and mark != self.affix_mark)
            or (mark == "mutated" and not self.unique_name)
        ):
            self.hold(
                i,
                "접사와 옵션 표식이 충돌합니다",
                category="rune_conflict"
                if "rune" in (mark, self.section)
                else "unrecognized_mod",
            )
            return
        scope = self.affix_mark or mark or section_scope or "explicit"
        if not options and text in self.catalog.base_skills:
            options = {
                c
                for c in self.catalog.base_skills[text]
                if any(b.matches_implicit(c.en) for b in self.variants)
            }
        if (
            scope == "explicit"
            and not self.section
            and self.catalog.game == "poe2"
            and any(
                c.en.startswith("Grants Skill: ")
                and any(b.matches_implicit(c.en) for b in self.variants)
                for c in options
            )
        ):
            # The client omits the implicit marker on base-granted skills.
            scope = "implicit"
        implicit = scope == "implicit"
        if implicit and self.bases:
            matching = {
                b
                for b in self.variants
                if any(b.matches_implicit(c.en) for c in options)
            }
            if matching:
                self.bases = self.bases & matching
                options = {
                    c
                    for c in options
                    if any(b.matches_implicit(c.en) for b in self.bases)
                }
                if (
                    self.catalog.game == "poe2"
                    and len(options) > 1
                    and len({c.en.casefold() for c in options}) == 1
                ):
                    options = {
                        c
                        for c in options
                        if any(
                            b.matches_implicit(c.en, exact_case=True)
                            for b in self.bases
                        )
                    } or options
        if self.affixes:
            options = {c for c in options if any(a.matches(c.en) for a in self.affixes)}
        elif self.kind == _POE2_COIN and scope == "explicit":
            # 일반 복사에서도 동전 접사 목록에 있는 효과만 허용한다.
            options = {
                c
                for c in options
                if self.type_stats
                and _affix_signature(c.en, exact_case=True) in self.type_stats
            }
        elif scope == "rune" and len(options) > 1:
            known = {
                c
                for c in options
                if _signature(c.en, exact_case=True) in self.catalog.rune_stats
            }
            if len(known) == 1:
                options = known
        elif (
            scope == "enchant"
            and len(options) > 1
            and self.catalog.game == "poe2"
            and self.bases
        ):
            known = {c for c in options if self.matches_corruption(c)}
            if len(known) == 1:
                options = known
        elif (
            len(options) > 1
            and self.kind
            and (
                scope in ("explicit", "fractured", "desecrated")
                or (scope == "crafted" and self.catalog.game == "poe2")
            )
        ):
            # Ordinary copies and unrecognized affix headers can still have one
            # verified explicit reading. Never override a matched tier above.
            if self.unique_stats is None and self.unique and self.unique.unique_id:
                self.unique_stats = self.catalog.unique_explicits(
                    self.unique.unique_id, self.unique.base
                )
            # A new unique roll may not yet be in its native detail. Use type
            # evidence only if the unique's own modifiers matched nothing.
            allowed = {
                c
                for c in options
                if self.unique_stats and _signature(c.en) in self.unique_stats
            }
            if self.catalog.game == "poe2" and len(allowed) > 1 and self.unique_stats:
                allowed = _poe2_unique_spelling(allowed, self.unique_stats)
            if not allowed and scope == "desecrated":
                dedicated = self.catalog.desecrated_by_kind.get(self.kind, set())
                allowed = {
                    c
                    for c in options
                    if _affix_signature(c.en, exact_case=True) in dedicated
                }
            if not allowed and self.type_stats:
                allowed = {
                    c
                    for c in options
                    if _affix_signature(c.en, exact_case=self.kind in _AFFIX_POOLS)
                    in self.type_stats
                }
            if (
                not allowed
                and self.catalog.game == "poe2"
                and self.rarity == "Rare"
                and not self.section
                and self.type_stats
                and len(options) == 2
            ):
                allowed = {
                    c
                    for c in options
                    if _poe2_special_roll(self.affix_kind, scope, c.en)
                }
            if len(allowed) == 1:
                options = allowed
            elif (
                self.catalog.game == "poe2"
                and self.kind == "Quiver"
                and self.unique_name
                and scope == "explicit"
                and self.section in ("", "Unique")
                and _POE2_QUIVER_MANA_ROLL.fullmatch(text)
                and {c.template for c in options}
                == {
                    "Leech #% of Physical Attack Damage as Mana",
                    _POE2_LOCAL_MANA_LEECH,
                }
            ):
                # Only UniqueManaLeechLocal2/3 in ModItemExclusive.lua have
                # this interval. The two templates have different trade IDs.
                options = {c for c in options if c.template == _POE2_LOCAL_MANA_LEECH}
        if (
            len(options) == 2
            and self.catalog.game == "poe2"
            and scope in ("implicit", "enchant")
            and self.kind in self.catalog.weapon_types
            and not self.affixes
        ):
            for candidate in options:
                if scope == "enchant" and not (
                    _POE2_CORRUPTED_SPEED.fullmatch(candidate.en)
                    and _signature(candidate.en)
                    in self.catalog.explicit_by_kind.get(self.kind, set())
                ):
                    continue
                template = candidate.template
                if (
                    template
                    and _POE2_EQUIPMENT_STAT.fullmatch(template)
                    and any(c.template == "Grants " + template for c in options)
                ):
                    options = {candidate}
                    break
        if len(options) != 1:
            category = "ambiguous_mod" if options else "unrecognized_mod"
            if (
                not options
                and not self.section
                and ":" in text
                and not text.startswith(
                    ("스킬 부여:", "Grants Skill:", "결속됨:", "Bonded:")
                )
            ):
                category = "unrecognized_property"
            self.hold(
                i,
                "영문 효과 후보가 여러 개입니다"
                if options
                else "효과를 확인할 수 없습니다",
                ambiguous=bool(options),
                category=category,
            )
            return
        stat = next(iter(options))
        if self.affixes and (
            self.affix_mark == "desecrated" or self.kind == _POE2_COIN
        ):
            # 이름과 태그가 같은 심연 또는 동전 접사도 한 표식 아래에서는 모두 같은 접사여야 한다.
            self.affixes = {a for a in self.affixes if a.matches(stat.en)}
        self.record_effect(i, stat, scope, mark, unscalable=unscalable)

    @cached_property
    def _has_mod_headers(self) -> bool:
        return any(line.lstrip().startswith("{") for line in self.raw)

    def record_effect(
        self,
        i: int,
        stat: _Stat,
        scope: str,
        mark: str,
        *,
        unscalable: bool = False,
    ) -> None:
        if stat.en.startswith("Bonded: ") and scope != "rune":
            self.hold(
                i, "결속 효과의 룬 표식을 확인할 수 없습니다", category="rune_conflict"
            )
            return
        if "level requirement" in stat.en.casefold():
            self.adjusted_requirements = True
        rolled = _INLINE_RANGE.sub("", stat.en)
        end = self.multiline_ends.get(i, i)
        if self.trade:
            # Keep literal numbers (e.g. "per 10 Strength") in the source
            # template. Only the clipboard's advanced roll ranges are removed.
            self.trade_lines.append(
                {
                    "original": "\n".join(self.raw[i : end + 1]),
                    "english": rolled,
                    "templateEn": stat.template or stat.en,
                    "scope": scope,
                    "statId": stat.stat_id,
                }
            )
        else:
            source = scope if scope in ("implicit", "rune", "enchant") else "explicit"
            # 순수·복합 접사의 같은 효과를 기본 복사에서는 표식으로 구분한다.
            # 고급 복사와 혼합 입력은 기존처럼 서로 다른 접사 헤더가 필요하다.
            if (
                self.catalog.game == "poe2"
                and self.rarity == "Rare"
                and scope in ("fractured", "desecrated", "crafted")
                and not self._has_mod_headers
            ):
                source = scope
            header = self.affix_header if source == "explicit" else None
            effect_key = (source, stat.stat_id or _signature(stat.en))
            if effect_key in self.seen_effects and (
                header is None or self.seen_effects[effect_key] in (None, header)
            ):
                self.hold(
                    i,
                    "동일 효과의 중복 여부를 확인할 수 없습니다",
                    ambiguous=True,
                    category="rune_conflict" if scope == "rune" else "ambiguous_mod",
                )
                return
            self.seen_effects[effect_key] = header
            if scope == "rune":
                self.rune_lines[i] = rolled
        # PoB reconstructs socketed augments from their *current* values.
        value = rolled if scope == "rune" else stat.en
        suffix = " — Unscalable Value" if unscalable and not self.trade else ""
        if mark:
            suffix += f" ({mark})"
        # PoB는 표식을 줄 단위로 읽는다. 번역 전후 줄 수가 달라도 원문별 진단을 보존한다.
        normalized = value.replace("\n", suffix + "\n") + suffix
        parts = normalized.split("\n", end - i)
        for j in range(i, end + 1):
            part = parts[j - i] if j - i < len(parts) else ""
            self.lines[j] = _line(self.raw[j], part, stat_id=stat.stat_id)

    def advanced(self, i: int, match: re.Match[str]) -> None:
        qualifier, kind, name, tier, rank, level, level_only, tags = match.groups()
        self.close_section()
        self.pending_header = i
        if kind in ("접두", "접두어", "Prefix"):
            self.section = "Prefix"
        elif kind in ("접미", "접미어", "Suffix"):
            self.section = "Suffix"
        elif kind in ("고유", "Unique", "바알 고유", "Vaal Unique"):
            vaal = kind in ("바알 고유", "Vaal Unique")
            if (
                not self.unique_name
                or name
                or tier
                or (vaal and (qualifier or self.catalog.game != "poe2"))
            ):
                self.section = "invalid"
                self.hold(i, "고유 속성 표식을 확인할 수 없습니다")
                return
            self.section = "Unique"
            if vaal:
                self.affix_mark = "mutated"
        else:
            self.section = _MARKS[kind.lower()]
        if self.section in ("Prefix", "Suffix"):
            self.affix_header = i
        heading = self.section.capitalize() + " Modifier"
        if self.affix_mark == "mutated":
            heading = "Vaal Unique Modifier"
        if qualifier:
            self.affix_mark = self.catalog.marks.get(
                qualifier.removesuffix("된").lower(), ""
            )
            if self.section not in ("Prefix", "Suffix") or not self.affix_mark:
                self.section = "invalid"
                self.hold(i, "게임 또는 접사에 맞지 않는 속성 표식입니다")
                return
            heading = self.affix_mark.capitalize() + " " + heading
        if self.section == "rune" and not self.trade and self.catalog.game != "poe2":
            self.hold(
                i, "이 게임의 룬 효과는 지원하지 않습니다", category="rune_conflict"
            )
            return
        if name == "" and (
            self.affix_kind != _POE2_COIN or self.section != "Prefix" or qualifier
        ):
            self.section = "invalid"
            self.hold(i, "이 접사에는 빈 이름을 사용할 수 없습니다")
            return
        if name is not None:
            labels = (
                {_TAGS.get(t.strip(), t.strip().lower()) for t in tags.split(",")}
                if tags
                else set()
            )
            label = name.removeprefix("- ")
            # A desecrated header may refer to an ordinary affix. Only consult
            # the dedicated pool under that marker, never for magic names or
            # ordinary type-based disambiguation.
            named = self.catalog.affixes.get(
                (self.affix_kind, self.section, label), set()
            )
            if self.affix_mark == "desecrated":
                named = self.catalog.desecrated_affixes.get(
                    (self.kind, self.section, label), named
                )
            if self.kind and len({a.name for a in named}) == 1:
                # An untranslated tag is safe to omit only if name and type
                # already identify the affix. Known tags still constrain it.
                labels.intersection_update(_KNOWN_TAGS)
            self.affixes = {a for a in named if labels <= a.tags}
            names = {a.name for a in self.affixes}
            if len(names) != 1:
                if not self.affixes:
                    self.affixes = named.copy()
                # Unknown affix labels are only metadata. Keep the section and
                # independently require every following effect to resolve.
                self.hold(
                    i,
                    "접사 이름을 확정할 수 없습니다",
                    ambiguous=bool(names),
                    normalized="{ " + heading + " }",
                )
                return
            heading += f' "{next(iter(names))}"'
        metadata = []
        if tier:
            metadata.append(f"Tier: {tier}")
        if rank:
            metadata.append(f"Rank: {rank}")
        if level or level_only:
            metadata.append(f"Lvl: {level or level_only}")
        if metadata:
            heading += " (" + ", ".join(metadata) + ")"
        self.lines[i] = _line(self.raw[i], "{ " + heading + " }")


@dataclass(frozen=True, slots=True)
class ClipboardAffix:
    """One advanced header with its complete rolls and candidate DB mod IDs."""

    side: str
    name: str
    tier: int | None
    lines: tuple[str, ...]
    mod_ids: frozenset[str]


@dataclass(frozen=True, slots=True)
class AffixItem:
    base_type_en: str
    kind: str
    item_level: int
    affixes: tuple[ClipboardAffix, ...]
    implicit_lines: tuple[str, ...]


class _AffixItemParser(_KoreanItem):
    """Keep header grouping while resolving both languages with the trade dictionary."""

    def __init__(self, catalog: _Catalog, raw: list[str]) -> None:
        super().__init__(catalog, raw, trade=True)
        self.groups: list[ClipboardAffix] = []
        self.implicit_lines: list[str] = []
        self.group_lines: list[str] = []
        self.tier: int | None = None

    def advanced(self, i: int, match: re.Match[str]) -> None:
        super().advanced(i, match)
        tier = match[4]
        if tier and not re.fullmatch("[1-9][0-9]{0,2}", tier):
            self.hold(i, "접사 등급을 확인할 수 없습니다")
            return
        self.tier = int(tier) if tier else None

    def record_effect(
        self,
        i: int,
        stat: _Stat,
        scope: str,
        mark: str,
        *,
        unscalable: bool = False,
    ) -> None:
        super().record_effect(i, stat, scope, mark, unscalable=unscalable)
        if unscalable or scope not in ("implicit", "explicit"):
            self.hold(i, "일반 접사만 판정할 수 있습니다")
        elif scope == "implicit":
            # 제작 비교는 엔진의 베이스 고정 옵션과 표시 줄 단위로 대조한다.
            self.implicit_lines.extend(stat.en.splitlines())
        elif self.section in ("Prefix", "Suffix") and self.affixes:
            self.group_lines.append(stat.en)
        else:
            self.hold(i, "각 접사의 이름과 위치가 있는 고급 복사가 필요합니다")

    def close_section(self) -> None:
        if self.group_lines:
            # Every effect must come from the same tier. A partial hybrid or
            # duplicated effect must not masquerade as a complete modifier.
            signatures = {_affix_signature(line) for line in self.group_lines}
            ids = frozenset(
                a.mod_id
                for a in self.affixes
                if len(self.group_lines) == len(a.stats) and a.stats == signatures
            )
            self.groups.append(
                ClipboardAffix(
                    self.section,
                    next(iter(self.affixes)).name,
                    self.tier,
                    tuple(self.group_lines),
                    ids,
                )
            )
            self.group_lines.clear()
        super().close_section()

    def read(self) -> AffixItem | None:
        result = self.parse()
        if (
            result["status"] != "ok"
            or self.rarity != "Rare"
            or self.flagged
            or len(self.bases) != 1
            or self.kind in _AFFIX_POOLS
            or not self.item_level
            or len(self.item_level) > 3
            or not 1 <= int(self.item_level) <= 100
            or not self.groups
            or any(
                not group.mod_ids or group.side not in ("Prefix", "Suffix")
                for group in self.groups
            )
        ):
            return None
        base = next(iter(self.bases))
        if not base.base_id:
            return None
        return AffixItem(
            base.base,
            base.kind,
            int(self.item_level),
            tuple(self.groups),
            tuple(self.implicit_lines),
        )


def verify_clipboard_runes(expected: Sequence[str], item: dict[str, Any]) -> None:
    """PoB can rebuild just part of a copied rune group without reporting it."""
    if not expected:
        return
    copied = Counter(expected)
    rebuilt = Counter(item.get("runeModifiers", ()))
    # A recovered rune may add Bonded display lines omitted by the clipboard.
    if (
        not any(r and r != "None" for r in item.get("runes", ()))
        or copied - rebuilt
        or any(not line.startswith("Bonded: ") for line in rebuilt - copied)
    ):
        raise WebInputError("복사한 룬 효과가 PoB에서 복원한 효과와 일치하지 않습니다")


class ItemClipboardNormalizer:
    def __init__(
        self,
        i18n: I18nBundle | None = None,
        db_store: DbStore | None = None,
        *,
        clipboard_languages: Callable[[str], bool] = _registry_allows_clipboard,
    ) -> None:
        """`clipboard_languages`는 클립보드를 받을 언어를 정한다(기본값: 레지스트리).

        비공개 언어의 문법을 실엔진으로 검증할 때만 바꾼다. 공개 여부는 레지스트리가 정한다.
        """
        self._i18n = i18n
        self._db = db_store or DbStore()
        self._lock = Lock()
        self._catalogs: dict[GameId, _Catalog] = {}
        self._clipboard_languages = clipboard_languages
        self._ja: JaDictionary | None = None

    def normalize(self, game: GameId, raw: str) -> dict[str, Any]:
        price = _PRICE_SECTION.search(raw)
        if not price:
            return self._normalize_item(game, raw)
        result = self._normalize_item(game, raw[: price.start()])
        result["lines"].extend(
            _line(s, "") for s in price[0].lstrip("\r\n").splitlines()
        )
        return result

    def _normalize_item(self, game: GameId, raw: str) -> dict[str, Any]:
        lines = raw.splitlines()
        if not raw.strip():
            return _result(
                "unknown", [_line(s, None, "unknown", "빈 입력입니다") for s in lines]
            )
        lang = detect_clipboard_language(raw)
        if not self._clipboard_languages(lang):
            return _unsupported_language(lang, lines)
        games = CLIPBOARD_GRAMMARS.get(lang)
        if games is None:
            # 레지스트리가 연 언어라도 문법이 없으면 영문으로 넘기지 않는다.
            raise LookupError(f"{lang} 클립보드 문법이 없습니다")
        if game not in games:
            # 그 게임의 문법이 없는 언어(PoE 1 일본어)는 지원하지 않는 언어로 막는다.
            return _unsupported_language(lang, lines)
        if lang == "ko":
            return _KoreanItem(self._catalog(game), lines).parse()
        if lang == "ja":
            return _ja_result(parse_ja_clipboard(raw, self._ja_dictionary()))
        # 영문 PoE 2 착용 불가 경고 줄 + 직후 구분선(`--------`)만 있을 때 PoB 엔진이 이름으로 오인하지 않도록 제거한다.
        has_warning = any(_CANNOT_USE.fullmatch(s.strip()) for s in lines[:6])
        if has_warning or (game == "poe2" and "(Max Level " in raw):
            cleaned_lines: list[dict[str, Any]] = []
            out_raw: list[str] = []
            skip_next_sep = False
            for s, original in zip(lines, raw.splitlines(keepends=True)):
                st = s.strip()
                if has_warning and _CANNOT_USE.fullmatch(st):
                    cleaned_lines.append(_line(s, ""))
                    skip_next_sep = True
                    continue
                if skip_next_sep and re.fullmatch(r"-{4,}", st):
                    cleaned_lines.append(_line(s, ""))
                    skip_next_sep = False
                    continue
                if st:
                    skip_next_sep = False
                grant = _capped_grant(st) if game == "poe2" else None
                normalized = s.replace(st, grant, 1) if grant else s
                cleaned_lines.append(_line(s, normalized))
                out_raw.append(normalized + original[len(s) :])
            if not any(line.strip() for line in out_raw):
                return _result(
                    "en",
                    [
                        _line(s, None, "unknown", "희귀도와 베이스가 없습니다")
                        for s in lines
                    ],
                    block_category="header_missing",
                )
            return _result("en", cleaned_lines, "".join(out_raw))
        # Preserve native English PoB syntax, whitespace and line endings.
        return _result("en", [_line(s, s) for s in lines], raw)

    def normalize_affix_item(self, game: GameId, raw: str) -> AffixItem | None:
        """Resolve ordinary PoE2 rare affixes for subsequent engine validation."""
        raw = _PRICE_SECTION.sub("", raw)
        if game != "poe2" or not raw.strip():
            return None
        catalog = self._catalog(game)
        if not catalog.has_index:
            raise DbUnavailableError("접사를 확인하려면 아이템 DB가 필요합니다")
        return _AffixItemParser(catalog, raw.splitlines()).read()

    def normalize_trade(self, game: GameId, raw: str) -> dict[str, Any] | None:
        """Return only verified filters. An ambiguous base cannot anchor a search."""
        item, _ = self.normalize_trade_with_diagnostics(game, raw)
        return item

    def normalize_trade_with_diagnostics(
        self, game: GameId, raw: str, *, unresolved_lines: list[str] | None = None
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Keep failed lines separate from the text-free diagnostics for log admission."""
        raw = _PRICE_SECTION.sub("", raw)
        if not raw.strip():
            return None, {
                "reason": "empty_item",
                "detectedLang": "unknown",
                "copyMode": "basic",
                "blockCategory": "header_missing",
                "unresolvedCount": 0,
                "release": NORMALIZER_RELEASE,
            }
        item = _KoreanItem(self._catalog(game), raw.splitlines(), trade=True)
        result = item.parse()
        if len(item.bases) != 1 or (item.rarity == "Unique" and not item.unique_name):
            if unresolved_lines is not None:
                unresolved_lines.extend(result["unresolvedLines"])
            lang = detect_clipboard_language(raw)
            if lang not in ("en", "ko", "unknown"):
                reason = "unsupported_language"
            elif item.trade_failure:
                reason = item.trade_failure
            elif result.get("blockCategory") == "header_missing":
                reason = "header_missing"
            elif len(item.bases) > 1:
                reason = "base_ambiguous"
            elif item.rarity == "Unique" and not item.unique_name:
                reason = "unique_unresolved"
            else:
                reason = "base_unrecognized"
            return None, {
                "reason": reason,
                "detectedLang": lang,
                "copyMode": result.get("copyMode", "basic"),
                "blockCategory": result.get("blockCategory", "unrecognized_base"),
                "unresolvedCount": len(result["unresolvedLines"]),
                "release": NORMALIZER_RELEASE,
            }
        label = item.class_label
        if not label and item.kind:
            label = _CLASSES.get(item.kind, item.kind + "s")
        return {
            "game": game,
            "rarity": item.rarity.lower(),
            "itemClassEn": label or None,
            "nameEn": item.unique_name
            if item.unique_name and item.unique_name != "Unique Item"
            else None,
            "baseTypeEn": next(iter(item.bases)).base,
            "lines": item.trade_lines,
            "unresolvedLines": result["unresolvedLines"],
        }, None

    def _ja_dictionary(self) -> JaDictionary:
        with self._lock:
            if self._ja is None:
                if self._i18n is None:
                    self._i18n = I18nBundle(DEFAULT_BUNDLE_DIR)
                self._ja = _ja_dictionary(self._i18n, self._db)
            return self._ja

    def _catalog(self, game: GameId) -> _Catalog:
        with self._lock:
            if game not in self._catalogs:
                if self._i18n is None:
                    self._i18n = I18nBundle(DEFAULT_BUNDLE_DIR)
                self._catalogs[game] = _Catalog(game, self._i18n, self._db)
            return self._catalogs[game]
