"""PoE 2 일본어 클라이언트 Ctrl+C 문법 (Phase 1A 1차 구현).

줄 구조와 라벨은 PoE 2 1.0.0.4 ja ClientStrings 실측값(`POE2_CLIPBOARD_LABELS`)으로 읽고,
이름·옵션 번역은 `JaDictionary`로 주입받는다(1B에서 poe2-ja 번들과 연결한다).
확정할 수 없는 줄은 영문을 만들지 않고 이유를 남겨 전체를 차단한다. 추측해서
통과시키는 경로는 없다. 실물 표본 게이트를 넘기 전까지 ja clipboard 기능은 꺼져 있다.

1차 범위: 일반·희귀·고유 장비의 헤더, 이름·베이스, 속성, 요구사항, 상태어, 메모,
스킬 부여, 옵션 줄(영문 접미어 표기), 고급 복사 헤더. 마법 아이템 이름(접두·접미가
붙은 한 줄)과 플라스크·호신부 회복 줄은 명시적으로 차단한다.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

# ClientStrings Id → 일본어 원문(마크업 포함, PoE 2 1.0.0.4). 추출기가 CDN 값과 대조한다.
POE2_CLIPBOARD_LABELS: Mapping[str, str] = MappingProxyType(
    {
        "ItemDisplayStringClass": "アイテムクラス",
        "ItemDisplayStringRarity": "レアリティ",
        "ItemDisplayStringNormal": "ノーマル",
        "ItemDisplayStringMagic": "マジック",
        "ItemDisplayStringRare": "レア",
        "ItemDisplayStringUnique": "ユニーク",
        "ItemDisplayStringItemLevel": "アイテムレベル",
        "ItemDisplayStringSockets": "ソケット",
        "ItemDisplayStringNote": "メモ",
        "Quality": "[Quality|品質]",
        "ItemRequirementsLabel": "装備条件：",
        "Level": "レベル",
        "StrengthShort": "[Strength|筋力]",
        "DexterityShort": "[Dexterity|器用さ]",
        "IntelligenceShort": "[Intelligence|知性]",
        "ItemPopupCannotUseItem": "このアイテムを使用できません。アイテムの効果は無視されます",
        "ItemDescriptionQuiver": "弓装備時のみ装備可能",
        "ItemDisplayArmourArmour": "[Armour|アーマー]",
        "ItemDisplayArmourEvasionRating": "[Evasion|回避力]",
        "ItemDisplayArmourEnergyShield": "[EnergyShield|エナジーシールド]",
        "ItemDisplayShieldBlockChance": "[Block|ブロック]率",
        "ItemDisplayWeaponPhysicalDamage": "[Physical|物理]ダメージ",
        "ItemDisplayWeaponElementalDamage": "[ElementalDamage|元素]ダメージ",
        "ItemDisplayWeaponChaosDamage": "[Chaos|混沌]ダメージ",
        "ItemDisplayWeaponFireDamage": "火ダメージ",
        "ItemDisplayWeaponColdDamage": "冷気ダメージ",
        "ItemDisplayWeaponLightningDamage": "雷ダメージ",
        "ItemDisplayWeaponReloadTime": "[Reload|リロード]時間",
        "ItemDisplayBeltCharmSlots": "チャームスロット",
        "ItemDisplayArmourWard": "[Ward|ルーンワード]",
        "ItemDisplayWeaponCriticalStrikeChance": "[Critical|クリティカルヒット]率",
        "ItemDisplayWeaponAttacksPerSecond": "秒間アタック回数",
        "ItemDisplaySpiritValue": "[Spirit|スピリット]",
        "ItemPopupUnidentified": "未鑑定",
        "ItemPopupMirrored": "[Mirrored|ミラー状態]",
        "ItemPopupCorrupted": "[Corrupted|コラプト状態]",
        "ItemPopupFracturedItem": "フラクチャーアイテム",
        "QualityItem": "上質な {0}",
        "ItemDisplayGrantedSkill": "スキルを付与: <underline>{{レベル {1} {0}}}",
        "ItemDisplayGrantedSkillNoScaling": "スキルを付与: <underline>{{{0}}}",
        "ItemDisplayShamanOnly": "[ShamanOnlyMods|絆]",
        "ModDescriptionLineCrafted": "クラフト {0}",
        "ModDescriptionLineFractured": "フラクチャー {0}",
        "ModDescriptionLineDesecrated": "冒涜 {0}",
        "ModDescriptionLineImplicit": "暗黙モッド",
        "ModDescriptionLineCorruptedImplicit": "コラプトエンハンス",
        "ModDescriptionLinePrefix": "プレフィックスモッド「{0}」",
        "ModDescriptionLineSuffix": "サフィックスモッド 「{0}」",
        "ModDescriptionLineUnique": "ユニークモッド",
        "ModDescriptionLineTier": " (ティア: {0})",
        "ModDescriptionLineRank": " (ランク: {0})",
        "ModDescriptionLineLevel": " (レベル: {0})",
    }
)

_LINK = re.compile(r"\[([^\]|]+)(?:\|([^\]]+))?\]")
_UNDERLINE = re.compile(r"<\w+>\{\{(.*)\}\}")


def display_text(raw: str) -> str:
    """ClientStrings 원문의 표시 글자: [Id|글자]는 글자, [Id]는 Id, <tag>{{…}}는 안쪽."""
    return _UNDERLINE.sub(r"\1", _LINK.sub(lambda m: m[2] or m[1], raw))


def _label(string_id: str) -> str:
    return display_text(POE2_CLIPBOARD_LABELS[string_id])


def _around(string_id: str) -> tuple[str, str]:
    """`{0}` 자리 앞뒤 글자."""
    head, _, tail = _label(string_id).partition("{0}")
    return head, tail


def _word(string_id: str) -> str:
    """`{0}` 앞의 낱말에서 둘레 공백·괄호·콜론을 뗀다 (예: " (ティア: {0})" → "ティア")."""
    return _around(string_id)[0].strip(" (「:")


_RARITIES = {
    _label("ItemDisplayStringNormal"): "Normal",
    _label("ItemDisplayStringMagic"): "Magic",
    _label("ItemDisplayStringRare"): "Rare",
    _label("ItemDisplayStringUnique"): "Unique",
}
# 일본어 속성 라벨 → 영문 클립보드 라벨(PoE 2 영문 ClientStrings 표시 글자).
_PROPERTIES = {
    _label("ItemDisplayStringItemLevel"): "Item Level",
    _label("ItemDisplayStringSockets"): "Sockets",
    _label("Quality"): "Quality",
    _label("ItemDisplayArmourArmour"): "Armour",
    _label("ItemDisplayArmourEvasionRating"): "Evasion Rating",
    _label("ItemDisplayArmourEnergyShield"): "Energy Shield",
    _label("ItemDisplayShieldBlockChance"): "Block chance",
    _label("ItemDisplayWeaponPhysicalDamage"): "Physical Damage",
    _label("ItemDisplayWeaponElementalDamage"): "Elemental Damage",
    _label("ItemDisplayWeaponChaosDamage"): "Chaos Damage",
    _label("ItemDisplayWeaponFireDamage"): "Fire Damage",
    _label("ItemDisplayWeaponColdDamage"): "Cold Damage",
    _label("ItemDisplayWeaponLightningDamage"): "Lightning Damage",
    _label("ItemDisplayWeaponReloadTime"): "Reload Time",
    _label("ItemDisplayBeltCharmSlots"): "Charm Slots",
    _label("ItemDisplayArmourWard"): "Runic Ward",
    _label("ItemDisplayWeaponCriticalStrikeChance"): "Critical Hit Chance",
    _label("ItemDisplayWeaponAttacksPerSecond"): "Attacks per Second",
    _label("ItemDisplaySpiritValue"): "Spirit",
}
_REQUIREMENTS = {
    _label("Level"): "Level",
    _label("StrengthShort"): "Str",
    _label("DexterityShort"): "Dex",
    _label("IntelligenceShort"): "Int",
}
_REQUIRES = _label("ItemRequirementsLabel").rstrip(":：")
# 착용 불가 경고와 화살통 안내는 옵션이 아니다. 한국어 문법처럼 영문 결과에서 뺀다.
_CANNOT_USE = re.compile(re.escape(_label("ItemPopupCannotUseItem")) + "。?")
_QUIVER_HINT = re.compile(re.escape(_label("ItemDescriptionQuiver")) + "。?")
_FLAGS = {
    _label("ItemPopupUnidentified"): "Unidentified",
    _label("ItemPopupMirrored"): "Mirrored",
    _label("ItemPopupCorrupted"): "Corrupted",
    _label("ItemPopupFracturedItem"): "Fractured Item",
}
_SEPARATOR = "--------"
_LABELLED = re.compile(r"([^:：]{1,40})[:：]\s*(.*)")
# 고급 복사(Ctrl+Alt+C)의 옵션 값 뒤 굴림 범위. 예: "+37(30-39)".
_INLINE_RANGE = re.compile(r"(?<=[0-9])\(-?[0-9.]+-[0-9.]+\)")
# 숫자는 4자리까지만 받는다(거대한 숫자 문자열로 int 변환이 터지지 않게).
_REQUIREMENT_PART = re.compile(
    r"(?:(\D+?)\s*([0-9]{1,4})|([0-9]{1,4})\s*(\D+?))(?: \((augmented|unmet)\))?"
)
# 영문 ClientStrings에 없는 옵션 접미어는 클라이언트가 영문으로 붙인다고 보고 영문만 받는다.
_MARKER = re.compile(
    r"\s+\((implicit|rune|crafted|enchant|fractured|desecrated|augmented)\)$"
)
_QUALITY_HEAD, _ = _around("QualityItem")
_BONDED = re.compile(rf"^{re.escape(_label('ItemDisplayShamanOnly'))}[:：]?\s+")
_SKILL_SCALED = re.compile(
    re.escape(_label("ItemDisplayGrantedSkill"))
    .replace(re.escape("{1}"), "([0-9]+)")
    .replace(re.escape("{0}"), "(.+)")
)
_SKILL_FLAT = re.compile(
    re.escape(_label("ItemDisplayGrantedSkillNoScaling")).replace(
        re.escape("{0}"), "(.+)"
    )
)


def _advanced_pattern() -> re.Pattern[str]:
    origins = "|".join(
        re.escape(_word(i))
        for i in (
            "ModDescriptionLineCrafted",
            "ModDescriptionLineFractured",
            "ModDescriptionLineDesecrated",
        )
    )
    named = "|".join(
        re.escape(_word(i))
        for i in ("ModDescriptionLinePrefix", "ModDescriptionLineSuffix")
    )
    plain = "|".join(
        re.escape(_label(i))
        for i in (
            "ModDescriptionLineImplicit",
            "ModDescriptionLineCorruptedImplicit",
            "ModDescriptionLineUnique",
        )
    )
    detail = "|".join(
        re.escape(_word(i))
        for i in (
            "ModDescriptionLineTier",
            "ModDescriptionLineRank",
            "ModDescriptionLineLevel",
        )
    )
    return re.compile(
        rf"\{{\s*(?:({origins})\s+)?(?:({named})\s*「([^」]+)」|({plain}))"
        rf"(?:\s*\(({detail}):\s*([0-9]+)\))?(?:\s+[-—]\s+[^{{}}]*)?\s*\}}"
    )


_ADVANCED = _advanced_pattern()
_ADVANCED_ENGLISH = {
    _word("ModDescriptionLineCrafted"): "Crafted",
    _word("ModDescriptionLineFractured"): "Fractured",
    _word("ModDescriptionLineDesecrated"): "Desecrated",
    _word("ModDescriptionLinePrefix"): "Prefix Modifier",
    _word("ModDescriptionLineSuffix"): "Suffix Modifier",
    _label("ModDescriptionLineImplicit"): "Implicit Modifier",
    _label("ModDescriptionLineCorruptedImplicit"): "Corruption Enhancement",
    _label("ModDescriptionLineUnique"): "Unique Modifier",
    _word("ModDescriptionLineTier"): "Tier",
    _word("ModDescriptionLineRank"): "Rank",
    _word("ModDescriptionLineLevel"): "Lvl",
}

LineStatus = Literal["ok", "unknown", "ambiguous"]


@dataclass(frozen=True)
class JaLine:
    original: str
    normalized: str | None
    status: LineStatus = "ok"
    reason: str | None = None


@dataclass(frozen=True)
class BaseCandidate:
    """일본어 베이스 이름 하나가 가리킬 수 있는 영문 베이스."""

    name: str
    item_class: str  # 영문 클립보드 Item Class 값 (예: Gloves)
    # 검증된 베이스 요구 레벨. 모르면 None이고, 그 후보는 레벨로 제외하지 않는다.
    level: int | None = None
    # 같은 영문 이름의 PoB 베이스가 여럿일 때만 그 PoB 베이스 ID(Metadata/...).
    # PoB는 이 줄(Base Type Id)로 동명 베이스를 정확히 고른다.
    base_id: str | None = None


@dataclass(frozen=True)
class UniqueBase:
    """고유 아이템이 쓰는 베이스 하나. 같은 영문 이름의 PoB 베이스가 여럿이면 그 ID."""

    name: str
    base_id: str | None = None


@dataclass(frozen=True)
class JaDictionary:
    """문법이 쓰는 일본어 → 영문 사전. 값이 둘 이상이면 동명이인이다."""

    item_classes: Mapping[str, frozenset[str]]
    bases: Mapping[str, frozenset[BaseCandidate]]
    uniques: Mapping[str, frozenset[str]]
    skills: Mapping[str, frozenset[str]]
    # (Prefix|Suffix, 일본어 옵션 이름) → 영문 이름. 같은 이름의 다른 위치 옵션과 섞지 않는다.
    affix_names: Mapping[tuple[str, str], frozenset[str]]
    # 영문 고유 이름 → 그 고유가 쓰는 베이스(변형·베이스 변형 포함). 아이템 DB가 없어
    # 확인할 수 없으면 None이고, 그때 고유 아이템은 받지 않는다.
    unique_bases: Mapping[str, frozenset[UniqueBase]] | None
    stats: Callable[[str], frozenset[str]]
    # 영문 속성 라벨과 값 → 정규화한 영문 값(받을 수 없으면 None). 값 문법(피해 범위·원소
    # 표식·(augmented)·소켓 문자)은 언어와 무관해 정규화기의 영문 규칙을 주입받는다.
    property_value: Callable[[str, str], str | None]


CopyMode = Literal["advanced", "basic"]


@dataclass(frozen=True)
class JaClipboardResult:
    lines: tuple[JaLine, ...]
    block_category: str | None
    copy_mode: CopyMode

    @property
    def english(self) -> str | None:
        if self.block_category is not None:
            return None
        return "\n".join(line.normalized or "" for line in self.lines)


def parse_clipboard(raw: str, dictionary: JaDictionary) -> JaClipboardResult:
    return _JaItem(raw.splitlines(), dictionary).parse()


def _single(values: frozenset[str] | None) -> str | None:
    return next(iter(values)) if values and len(values) == 1 else None


class _JaItem:
    def __init__(self, raw: Sequence[str], dictionary: JaDictionary) -> None:
        self.raw = list(raw)
        self.d = dictionary
        self.lines = [
            JaLine(s, None, "unknown", "해석할 수 없는 줄입니다")
            if s.strip()
            else JaLine(s, "")
            for s in self.raw
        ]
        self.category: str | None = None
        self.item_class = ""
        self.level: int | None = None
        # 요구 레벨이 옵션으로 바뀌었으면 보고된 레벨로 동명이인을 가르지 않는다.
        self.level_adjusted = False
        self.seen: set[str] = set()
        self.unique: str | None = None

    def set(self, i: int, english: str) -> None:
        self.lines[i] = JaLine(self.raw[i], english)

    def hold(
        self, i: int, reason: str, *, category: str = "other", ambiguous: bool = False
    ) -> None:
        self.lines[i] = JaLine(
            self.raw[i], None, "ambiguous" if ambiguous else "unknown", reason
        )
        if self.category in (None, "other"):
            self.category = category

    def result(self) -> JaClipboardResult:
        if self.category is None and any(
            line.normalized is None for line in self.lines
        ):
            self.category = "other"
        advanced = any(
            _ADVANCED.fullmatch(s.strip()) or _INLINE_RANGE.search(s) for s in self.raw
        )
        return JaClipboardResult(
            tuple(self.lines), self.category, "advanced" if advanced else "basic"
        )

    def parse(self) -> JaClipboardResult:
        indices = [i for i, s in enumerate(self.raw) if s.strip()]
        if len(indices) < 3:
            for i in indices:
                self.hold(i, "아이템 헤더가 없습니다", category="header_missing")
            # 빈 입력도 통과시키지 않는다.
            self.category = "header_missing"
            return self.result()
        head, rarity_line, *rest = indices
        if not self.read_class(head) or not (rarity := self.read_rarity(rarity_line)):
            return self.result()
        # 착용 불가 아이템은 레어리티 다음에 경고 줄과 구분선이 먼저 온다.
        while rest and (
            _CANNOT_USE.fullmatch(self.raw[rest[0]].strip())
            or self.raw[rest[0]].strip() == _SEPARATOR
        ):
            self.set(rest.pop(0), "")
        if not rest:
            self.hold(rarity_line, "베이스가 없습니다", category="header_missing")
            return self.result()
        if rarity == "Magic":
            self.hold(
                rest[0],
                "마법 아이템 이름(접두·접미 포함)은 아직 해석하지 않습니다",
                category="unrecognized_base",
            )
            return self.result()
        named = rarity in ("Rare", "Unique")
        if len(rest) < 1 + int(named):
            self.hold(rarity_line, "베이스가 없습니다", category="header_missing")
            return self.result()
        title = rest.pop(0) if named else None
        base = rest.pop(0)
        for i in rest:
            self.parse_line(i, self.raw[i].strip())
        if title is not None:
            self.read_title(title, rarity)
        self.read_base(base, quality=rarity == "Normal")
        return self.result()

    def read_class(self, i: int) -> bool:
        match = _LABELLED.fullmatch(self.raw[i].strip())
        if not match or match[1].strip() != _label("ItemDisplayStringClass"):
            self.hold(i, "아이템 클래스 줄이 없습니다", category="header_missing")
            return False
        names = self.d.item_classes.get(match[2].strip(), frozenset())
        if len(names) != 1:
            self.hold(
                i,
                "아이템 클래스가 여럿과 겹칩니다"
                if names
                else "아이템 클래스를 알 수 없습니다",
                category="unrecognized_base",
                ambiguous=bool(names),
            )
            return False
        (english,) = names
        self.item_class = english
        self.set(i, "Item Class: " + english)
        return True

    def read_rarity(self, i: int) -> str | None:
        match = _LABELLED.fullmatch(self.raw[i].strip())
        rarity = (
            _RARITIES.get(match[2].strip())
            if match and match[1].strip() == _label("ItemDisplayStringRarity")
            else None
        )
        if rarity is None:
            self.hold(i, "레어리티를 알 수 없습니다", category="header_missing")
            return None
        self.set(i, "Rarity: " + rarity)
        return rarity

    def read_title(self, i: int, rarity: str) -> None:
        name = self.raw[i].strip()
        if re.search(r"[:：{}]", name) or name == _SEPARATOR:
            self.hold(i, "아이템 이름 줄이 아닙니다", category="header_missing")
        elif rarity == "Rare":
            # 무작위 희귀 이름은 능력치와 무관하고 원문에 남는다.
            self.set(i, "Rare Item")
        elif english := _single(self.d.uniques.get(name)):
            self.unique = english
            self.set(i, english)
        else:
            self.hold(
                i,
                "고유 아이템 이름을 확정할 수 없습니다",
                category="unrecognized_base",
                ambiguous=bool(self.d.uniques.get(name)),
            )

    def read_base(self, i: int, *, quality: bool) -> None:
        name = self.raw[i].strip()
        superior = quality and name.startswith(_QUALITY_HEAD)
        if superior:
            name = name.removeprefix(_QUALITY_HEAD).strip()
        candidates = {
            c
            for c in self.d.bases.get(name, frozenset())
            if c.item_class == self.item_class
        }
        # 같은 클래스의 동명이인은 보고된 요구 레벨로 가른다. 요구 레벨을 바꾸는 옵션이나
        # (augmented) 표기가 있으면 보고된 레벨이 베이스 레벨이 아니므로 가르지 않는다.
        # 남은 후보가 둘 이상이면 고르지 않는다.
        if len(candidates) > 1 and self.level is not None and not self.level_adjusted:
            level = self.level
            candidates = {c for c in candidates if c.level is None or c.level <= level}
        names = {c.name for c in candidates}
        # 같은 영문 이름이라도 PoB 베이스가 여럿이면(능력치·요구치가 다를 수 있다) 하나로
        # 좁혀질 때만 받는다. 좁혀지지 않으면 PoB가 임의로 고르므로 막는다.
        ids = {c.base_id for c in candidates}
        if len(names) != 1 or len(ids) != 1:
            self.hold(
                i,
                "아이템 클래스·요구 레벨로 베이스를 확정할 수 없습니다",
                category="unrecognized_base",
                ambiguous=len(candidates) > 1,
            )
            return
        english = names.pop()
        (base_id,) = ids
        if self.unique is not None and not self.unique_base(i, english, base_id):
            return
        text = "Superior " + english if superior else english
        self.set(i, text if base_id is None else f"{text}\nBase Type Id: {base_id}")

    def unique_base(self, i: int, english: str, base_id: str | None) -> bool:
        """고유 아이템이 그 베이스(동명 베이스면 그 ID)를 쓰는지 확인하고, 아니면 막는다."""
        if self.d.unique_bases is None:
            self.hold(i, "아이템 DB가 없어 고유 아이템의 베이스를 확인할 수 없습니다")
            return False
        allowed = self.d.unique_bases.get(self.unique or "", frozenset())
        if base_id is None:
            # 영문 이름이 PoB 베이스 하나뿐이면 이름으로 충분하다.
            if any(base.name == english for base in allowed):
                return True
        elif UniqueBase(english, base_id) in allowed:
            return True
        elif UniqueBase(english, None) in allowed:
            # 고유 쪽이 동명 베이스 중 어느 것인지 밝히지 않았다.
            self.hold(
                i,
                "고유 아이템이 동명 베이스 중 어느 것을 쓰는지 확인할 수 없습니다",
                category="unrecognized_base",
                ambiguous=True,
            )
            return False
        self.hold(
            i, "고유 아이템이 쓰지 않는 베이스입니다", category="unrecognized_base"
        )
        return False

    def parse_line(self, i: int, text: str) -> None:
        if text == _SEPARATOR:
            self.set(i, _SEPARATOR)
        elif _CANNOT_USE.fullmatch(text) or (
            self.item_class == "Quivers" and _QUIVER_HINT.fullmatch(text)
        ):
            self.set(i, "")
        elif english := _FLAGS.get(text):
            self.set(i, english)
        elif match := _ADVANCED.fullmatch(text):
            self.advanced(i, match)
        elif (match := _LABELLED.fullmatch(text)) and self.labelled(
            i, match[1].strip(), match[2].strip()
        ):
            pass
        else:
            self.modifier(i, text)

    def labelled(self, i: int, label: str, value: str) -> bool:
        """알려진 라벨 줄이면 처리하고 True. 모르는 라벨은 옵션 줄로 넘긴다."""
        if label == _label("ItemDisplayStringNote"):
            # 정규화기가 마지막 구역의 가격 메모(~price/~b/o)만 떼어 낸다. 여기까지 온
            # 메모는 아이템 본문 중간이나 가격이 아닌 글이라 한국어 경로처럼 막는다.
            self.hold(i, "가격 메모는 마지막 구역에서만 받습니다", category="other")
        elif label == _REQUIRES:
            self.requirements(i, value)
        elif label in self.seen and label in _PROPERTIES:
            self.hold(i, "속성이 두 번 나옵니다", category="unrecognized_property")
        elif english := _PROPERTIES.get(label):
            self.seen.add(label)
            if (canonical := self.d.property_value(english, value)) is not None:
                self.set(i, f"{english}: {canonical}")
            else:
                self.hold(
                    i, "속성 값을 읽을 수 없습니다", category="unrecognized_property"
                )
        elif skill := _SKILL_SCALED.fullmatch(f"{label}: {value}"):
            self.granted_skill(i, skill[2], f"Level {skill[1]} ")
        elif skill := _SKILL_FLAT.fullmatch(f"{label}: {value}"):
            self.granted_skill(i, skill[1], "")
        else:
            return False
        return True

    def requirements(self, i: int, value: str) -> None:
        parts: list[str] = []
        level: int | None = None
        for piece in re.split(r"\s*[,、]\s*", value):
            match = _REQUIREMENT_PART.fullmatch(piece)
            label = match and (match[1] or match[4] or "").strip()
            english = _REQUIREMENTS.get(label or "")
            # 같은 항목이 같은 줄이나 다른 줄에 다시 나오면 어느 값인지 모른다.
            if not match or english is None or english in self.seen:
                self.hold(
                    i,
                    "요구사항의 형식이 잘못되었거나 중복되었습니다",
                    category="unrecognized_property",
                )
                return
            self.seen.add(english)
            number = match[2] or match[3]
            if match[5] == "augmented":
                self.level_adjusted = True
            if english == "Level":
                level = int(number)
            marker = f" ({match[5]})" if match[5] else ""
            parts.append(
                f"Level {number}{marker}"
                if english == "Level"
                else f"{number} {english}{marker}"
            )
        if level is not None:
            self.level = level
        self.set(i, "Requires: " + ", ".join(parts))

    def granted_skill(self, i: int, name: str, level: str) -> None:
        english = _single(self.d.skills.get(name.strip()))
        if english is None:
            self.hold(
                i, "부여 스킬 이름을 확정할 수 없습니다", category="unrecognized_mod"
            )
        else:
            self.set(i, f"Grants Skill: {level}{english}")

    def advanced(self, i: int, match: re.Match[str]) -> None:
        origin, named, affix, plain, detail, number = match.groups()
        words = [_ADVANCED_ENGLISH[origin]] if origin else []
        words.append(_ADVANCED_ENGLISH[named or plain])
        if affix is not None:
            kind = _ADVANCED_ENGLISH[named].split()[0]
            english = _single(self.d.affix_names.get((kind, affix)))
            if english is None:
                self.hold(
                    i, "옵션 이름을 확정할 수 없습니다", category="unrecognized_mod"
                )
                return
            words.append(f'"{english}"')
        if detail is not None:
            words.append(f"({_ADVANCED_ENGLISH[detail]}: {number})")
        self.set(i, "{ " + " ".join(words) + " }")

    def modifier(self, i: int, text: str) -> None:
        marker = _MARKER.search(text)
        body = text[: marker.start()] if marker else text
        bonded = _BONDED.match(body)
        if bonded:
            body = body[bonded.end() :]
        candidates = self.d.stats(body)
        english = _single(candidates)
        if english is None:
            ambiguous = len(candidates) > 1
            self.hold(
                i,
                "옵션 줄을 확정할 수 없습니다",
                category="ambiguous_mod" if ambiguous else "unrecognized_mod",
                ambiguous=ambiguous,
            )
            return
        # 결속 효과는 룬에서만 온다. 룬 표식이 없거나 다른 표식이면 막는다.
        if bonded and (marker is None or marker[1] != "rune"):
            self.hold(
                i, "결속 효과의 룬 표식을 확인할 수 없습니다", category="rune_conflict"
            )
            return
        if "level requirement" in english.casefold():
            self.level_adjusted = True
        prefix = "Bonded: " if bonded else ""
        suffix = f" ({marker[1]})" if marker else ""
        self.set(i, prefix + english + suffix)
