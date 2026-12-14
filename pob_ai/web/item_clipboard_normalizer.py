"""Resolve Korean item clipboard lines against server-owned PoB dictionaries."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
import json
import re
from threading import Lock
from typing import Any

from pob_ai.games import GameId

from .db_store import DbStore, DbUnavailableError
from .i18n_bundle import DEFAULT_BUNDLE_DIR, I18nBundle
from .item_flavour import lookup_unique_flavour

_HANGUL = re.compile("[가-힣ㄱ-ㅎㅏ-ㅣ]")
_CLASS = re.compile(r"(?:아이템 (?:종류|유형|클래스)|Item Class):\s*(.+)")
_RARITY = re.compile(r"(?:아이템 희귀도|희귀도|아이템 등급|Rarity):\s*(.+)")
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
    "플라스크": "Flask",
    "생명력 플라스크": "Flask",
    "마나 플라스크": "Flask",
}
_CLASSES = {
    "Focus": "Foci",
    "Staff": "Staves",
    "Quarterstaff": "Quarterstaves",
    "Boots": "Boots",
    "Gloves": "Gloves",
}
_SPECIAL_CLASSES = {
    "버클러": "Bucklers",
    "생명력 플라스크": "Life Flasks",
    "마나 플라스크": "Mana Flasks",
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
    "막기 확률": "Chance to Block",
    "홈": "Sockets",
    "소켓": "Sockets",
    "정신력": "Spirit",
}
_REQUIREMENTS = {"레벨": "Level", "힘": "Str", "민첩": "Dex", "지능": "Int"}
_UNMET = re.compile(r"\s*\((?:unmet|미충족)\)$")
_INLINE_REQUIREMENTS = re.compile(r"(?:요구 ?사항|Requires|Requirements):\s*(.+)")
_FLAGS = {"타락": "Corrupted", "복제": "Mirrored", "두 번 타락": "Twice Corrupted"}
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
    "desecrated": "desecrated",
}
_ADVANCED = re.compile(
    r"\{\s*(?:(분열된|모독된|Fractured|Desecrated)\s+)?"
    r"(접두어?|접미어?|Prefix|Suffix|고정|암시적|태생|Implicit|고유|Unique|룬|Rune)"
    r'(?: 속성 부여| 속성| Modifier| 옵션)?(?: "([^"]+)")?'
    r'(?: \((?:등급|티어|Tier):\s*(\d+)\))?(?: [-—] ([^{}"]+)| *)\}'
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
_RANGE = rf"\(-?{_NUM}--?{_NUM}\)"
_ROLL = re.compile(rf"{_NUM}(?:{_RANGE})?")
_SIGNED_ROLL = re.compile(rf"(?:(?<![0-9.+-])-)?{_ROLL.pattern}")
_SLOT = re.compile(rf"\{{([0-9]+)\}}|#|{_NUM}")
_SIGNATURE = re.compile(rf"{_RANGE}|{_ROLL.pattern}")


def _signature(english: str) -> str:
    return _SIGNATURE.sub("#", english).casefold()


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
        plain, count = _UNMET.subn("", part.strip())
        tokens = plain.split()
        if (
            not count
            and len(tokens) == 3
            and tokens[0].isdigit()
            and _UNMET.fullmatch(tokens[1])
        ):
            tokens.pop(1)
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


def _render(row: dict[str, str], numbers: list[str], *, english: bool) -> _Stat | None:
    """Bind positional placeholders, retaining literal numbers and advanced rolls."""
    slots = [""] * row["en"].count("#")
    position = 0
    tokens = list(_SLOT.finditer(row["en" if english else "ko"]))
    if len(tokens) != len(numbers):
        return None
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
    if not all(slots):
        return None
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
    implicits: frozenset[str] = frozenset()
    unique_id: str | None = None


@dataclass(frozen=True, slots=True)
class _Affix:
    name: str
    types: frozenset[str]
    stats: frozenset[str]
    tags: frozenset[str]


class _Catalog:
    """A game-specific reverse index. Only published dictionary data is cached."""

    def __init__(self, game: GameId, bundle: I18nBundle, db: DbStore) -> None:
        self.game = game
        self._db = db
        self.types = _TYPES if game == "poe2" else {**_TYPES, "육척봉": "Staff"}
        self.marks = _POE2_MARKS if game == "poe2" else _MARKS
        data = json.loads(bundle.body(game, "ko"))
        self.exact: dict[str, set[_Stat]] = defaultdict(set)
        self.templates: dict[str, list[dict[str, str]]] = defaultdict(list)
        self.english_exact = frozenset(data["exactStats"])
        self.english_templates: dict[str, list[dict[str, str]]] = defaultdict(list)
        self.items: dict[str, set[_Item]] = defaultdict(set)
        self.unindexed_titles: dict[str, str | None] = {}
        self.affixes: dict[tuple[str, str], set[_Affix]] = defaultdict(set)
        self.explicit_by_kind: dict[str, set[str]] = defaultdict(set)
        for en, ko in data["exactStats"].items():
            self.exact[ko].add(_Stat(en))
        for row in data["statTemplates"]:
            self.templates[_SLOT.sub("#", row["ko"])].append(row)
            self.english_templates[_SLOT.sub("#", row["en"])].append(row)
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
        for entry in index["items"]:
            kind = entry["itemType"].replace("Handed ", "Hand ")
            # PoE2 groups both weapons under Staff in the base index, but the
            # affix weights distinguish them. PoE1 has a Staff named Quarterstaff.
            if (
                game == "poe2"
                and kind == "Staff"
                and entry["baseName"].endswith(" Quarterstaff")
            ):
                kind = "Quarterstaff"
            item = _Item(
                entry["name"],
                entry["baseName"],
                kind,
                frozenset(_signature(s) for s in entry.get("summaryLines", ())),
                entry["id"] if entry["kind"] == "unique" else None,
            )
            for name in (
                entry.get("nameKo"),
                entry["name"],
                data["items"].get(item.name),
            ):
                if name:
                    self.items[name].add(item)
        if game == "poe2":
            # Client translations can precede native unique definitions. These
            # are display names only, never evidence for a base or effect.
            for en, ko in data["items"].items():
                if ko and ko not in self.items and en not in self.items:
                    self.unindexed_titles[ko] = (
                        None if ko in self.unindexed_titles else en
                    )
        for family in affixes["families"]:
            if family["pool"] != "item":
                continue
            for tier in family["tiers"]:
                weights = tier.get("weights", family["weights"])
                affix = _Affix(
                    tier["affix"],
                    frozenset(
                        k.replace("Handed ", "Hand ")
                        for k, v in weights.items()
                        if v > 0
                    ),
                    frozenset(_signature(s) for s in tier["stats"]),
                    frozenset(family["tags"]),
                )
                for kind in affix.types:
                    self.explicit_by_kind[kind].update(affix.stats)
                for label in (tier["affix"], tier.get("affixKo")):
                    if label:
                        self.affixes[family["type"], label.removeprefix("- ")].add(
                            affix
                        )

    def unique_explicits(self, unique_id: str, base: str) -> set[str]:
        # Index summaries are truncated and can also contain implicit effects.
        blob = self._db.get_detail_blob(self.game, "items", unique_id)
        if blob is None:
            return set()
        detail = json.loads(blob.raw)
        items = [detail["item"], *(v["item"] for v in detail.get("variants", ()))]
        return {
            _signature(line)
            for item in items
            if item["baseName"] == base
            for line in item["explicits"]
        }

    def stats(self, text: str, *, english: bool = False) -> set[_Stat]:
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
            candidates = self._signed_stats(text, english=english)
        identified = {c.en for c in candidates if c.stat_id}
        return {c for c in candidates if c.stat_id or c.en not in identified}

    def _signed_stats(self, text: str, *, english: bool) -> set[_Stat]:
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
                if (english or "+#" in row["ko"]) and "+#" in row["en"]:
                    rows.append({**row, "en": row["en"].replace("+#", "#")})
        return {
            stat for row in rows if (stat := _render(row, numbers, english=english))
        }

    def bases(self, title: str, kind: str, magic: bool) -> set[_Item]:
        names = {title}
        if magic and title not in self.items:
            # Magic names contain both the generated affix name and the base.
            # "Ring" itself is also a DB base. An arbitrary title ending in
            # that word must not qualify as a magic item.
            stem, separator, suffix = title.partition(" - ")
            if separator and ("Suffix", suffix) not in self.affixes:
                return set()
            names = {
                n
                for n in self.items
                if stem == n
                or (
                    stem.endswith(" " + n)
                    and ("Prefix", stem.removesuffix(" " + n)) in self.affixes
                )
            }
        candidates = {item for n in names for item in self.items.get(n, ())}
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
    lang: str, lines: list[dict[str, Any]], raw: str | None = None
) -> dict[str, Any]:
    unresolved = [line["original"] for line in lines if line["status"] != "ok"]
    blocked = not lines or any(line["normalized"] is None for line in lines)
    return {
        "detectedLang": lang,
        "status": "blocked" if blocked else "partial" if unresolved else "ok",
        "normalizedRaw": None
        if blocked
        else raw or "\n".join(line["normalized"] for line in lines),
        "lines": lines,
        "unresolvedLines": unresolved,
    }


class _KoreanItem:
    def __init__(
        self, catalog: _Catalog, raw: list[str], *, trade: bool = False
    ) -> None:
        self.catalog = catalog
        self.raw = raw
        self.trade = trade
        self.trade_lines: list[dict[str, Any]] = []
        self.class_label = ""
        self.rarity = ""
        self.lines = [
            _line(s, None, "unknown", "해석할 수 없는 줄입니다")
            if s.strip()
            else _line(s, "")
            for s in raw
        ]
        self.kind = ""
        self.bases: set[_Item] = set()
        self.variants: set[_Item] = set()
        self.section = ""
        self.affix_mark = ""
        self.requirements: dict[int, tuple[str, str]] = {}
        self.pending_header: int | None = None
        self.affixes: set[_Affix] = set()
        self.unique: _Item | None = None
        self.unique_name = ""
        self.unique_stats: set[str] | None = None
        self.type_stats: set[str] | None = None
        self.seen: set[tuple[str, str]] = set()

    def hold(
        self,
        i: int,
        reason: str,
        *,
        ambiguous: bool = False,
        normalized: str | None = None,
    ) -> None:
        self.lines[i] = _line(
            self.raw[i], normalized, "ambiguous" if ambiguous else "unknown", reason
        )

    def parse(self) -> dict[str, Any]:
        indices = [i for i, s in enumerate(self.raw) if s.strip()]
        i = indices.pop(0)
        if header := _CLASS.fullmatch(self.raw[i].strip()):
            value = header[1]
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
            if self.kind:
                self.class_label = _SPECIAL_CLASSES.get(
                    value, _CLASSES.get(self.kind, self.kind + "s")
                )
                self.lines[i] = _line(self.raw[i], "Item Class: " + self.class_label)
            if not indices:
                self.hold(i, "희귀도와 베이스가 없습니다")
                return _result("ko", self.lines)
            i = indices.pop(0)
        match = _RARITY.fullmatch(self.raw[i].strip())
        rarity = _RARITIES.get(match[1], match[1].title()) if match else ""
        named = rarity in ("Rare", "Unique")
        if rarity not in _RARITIES.values() or len(indices) < 1 + int(named):
            self.hold(i, "희귀도 또는 베이스를 확인할 수 없습니다")
            return _result("ko", self.lines)
        self.rarity = rarity
        self.lines[i] = _line(self.raw[i], "Rarity: " + rarity)
        title = indices.pop(0) if named else None
        base = indices.pop(0)
        self.bases = self.catalog.bases(
            self.raw[base].strip(), self.kind, rarity == "Magic"
        )
        if title is not None:
            name = self.raw[title].strip()
            if rarity == "Rare" and not re.search(r"[:{}]|--------", name):
                # Native PoB replaces Hangul with question marks. The random
                # display name has no effect on stats and remains in original.
                self.lines[title] = _line(
                    self.raw[title], "Rare Item" if _HANGUL.search(name) else name
                )
            elif rarity == "Unique":
                self.identify_unique(title, name)
        if self.bases and not self.kind:
            types = {b.kind for b in self.bases}
            if len(types) == 1:
                self.kind = next(iter(types))
        if self.bases and (
            rarity in ("Rare", "Magic")
            or (self.unique_name and self.catalog.game == "poe2")
        ):
            self.type_stats = self.catalog.explicit_by_kind.get(self.kind)
        self.variants = self.bases
        last_separator = (
            next(
                (i for i in reversed(indices) if self.raw[i].strip() == "--------"),
                None,
            )
            if self.unique_name
            else None
        )
        for pos, i in enumerate(indices):
            after_unique = (
                i == last_separator
                and self.section == "Unique"
                and self.pending_header is None
            )
            self.parse_line(i, self.raw[i].strip())
            if after_unique and self.flavour_tail(indices[pos + 1 :]):
                break
        self.close_section()
        if len(self.bases) == 1:
            self.lines[base] = _line(self.raw[base], next(iter(self.bases)).base)
        else:
            self.hold(
                base,
                "아이템 종류와 태생 옵션으로 베이스를 확정할 수 없습니다",
                ambiguous=bool(self.bases),
            )
        result = _result("ko", self.lines)
        if (
            not self.trade
            and self.catalog.game == "poe2"
            and self.requirements
            and result["normalizedRaw"]
        ):
            result["normalizedRaw"] = self.poe2_item_text()
        return result

    def identify_unique(self, title: int, name: str) -> None:
        entries = self.catalog.items.get(name, ())
        if (
            not entries
            and self.catalog.game == "poe2"
            and self.catalog.has_index
            and self.bases
        ):
            if re.search(r"[:{}]|--------", name):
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
            bases = {b.base for b in self.bases}
            options = {c for c in entries if c.unique_id and c.base in bases}
            if len(options) != 1:
                self.hold(
                    title,
                    "고유 아이템 이름과 베이스를 확인할 수 없습니다",
                    ambiguous=bool(options),
                )
                return
            self.unique = next(iter(options))
            self.bases = {b for b in self.bases if b.base == self.unique.base}
            self.unique_name = self.unique.name
        self.lines[title] = _line(self.raw[title], self.unique_name)

    def flavour_tail(self, indices: list[int]) -> bool:
        """Only the final, separated prose after completed unique modifiers."""
        if not indices:
            return False
        texts = [self.raw[i].strip() for i in indices]
        if any(t in _FLAGS or t in _FLAGS.values() for t in texts):
            return False
        flavour = lookup_unique_flavour(
            self.catalog.game, {"rarity": "Unique", "title": self.unique_name}
        )
        if flavour and texts in flavour:
            for i in indices:
                self.lines[i] = _line(self.raw[i], "")
            return True
        # The client dictionary may already translate the whole passage. PoB
        # ignores that trailing section; retain its line translations as usual.
        if "\n".join(texts) in self.catalog.exact:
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
        first = next(iter(self.requirements))
        return "\n".join(
            requires if i == first else line["normalized"]
            for i, line in enumerate(self.lines)
            if line["normalized"] != "Requirements:"
            and (i == first or i not in self.requirements)
        )

    def close_section(self) -> None:
        if self.pending_header is not None:
            self.hold(self.pending_header, "고급 복사 표식 다음에 효과가 없습니다")
            self.pending_header = None
        self.section = ""
        self.affix_mark = ""
        self.affixes.clear()

    def parse_line(self, i: int, text: str) -> None:
        if text == "--------":
            self.close_section()
            self.lines[i] = _line(self.raw[i], text)
            return
        if text in ("요구 사항:", "요구사항:", "Requirements:"):
            self.section = "requirements"
            self.lines[i] = _line(self.raw[i], "Requirements:")
            return
        if self.catalog.game == "poe2" and (
            inline := _INLINE_REQUIREMENTS.fullmatch(text)
        ):
            requirements = _inline_requirements(inline[1])
            if not requirements or any(
                ("property", label) in self.seen for label in requirements
            ):
                self.hold(i, "요구 사항의 형식이 잘못되었거나 중복되었습니다")
                return
            self.seen.update(("property", label) for label in requirements)
            self.lines[i] = _line(self.raw[i], _requires_text(requirements.items()))
            return
        if text in _FLAGS or text in _FLAGS.values():
            self.lines[i] = _line(self.raw[i], _FLAGS.get(text, text))
            return
        if text.endswith("}") and (match := _ADVANCED.fullmatch(text)):
            self.advanced(i, match)
            return
        if text.startswith("{"):
            self.close_section()
            self.section = "invalid"
            self.hold(i, "고급 복사 표식을 확인할 수 없습니다")
            return
        if ":" in text:
            key, _, value = text.partition(":")
            fields = _REQUIREMENTS if self.section == "requirements" else _PROPERTIES
            label = fields.get(key, key)
            requirement = (
                self.section == "requirements" and label in _REQUIREMENTS.values()
            )
            value = (
                value.strip()
                .replace("(증가)", "(augmented)")
                .replace("(강화됨)", "(augmented)")
            )
            if requirement:
                value = _UNMET.sub("", value)
            if label == "Sockets":
                valid = re.fullmatch(r"[RGBWAS](?:[- ][RGBWAS])*", value)
            elif label == "Item Level" or label in _REQUIREMENTS.values():
                valid = re.fullmatch("[0-9]+", value)
            elif label in fields.values():
                valid = re.fullmatch(
                    rf"\+?{_NUM}%?(?:[-~, ]+{_NUM})*(?: \(augmented\))?", value
                )
                value = value.replace("~", "-")
            else:
                return
            if valid and ("property", label) not in self.seen:
                self.seen.add(("property", label))
                if requirement:
                    self.requirements[i] = (label, value)
                self.lines[i] = _line(self.raw[i], label + ": " + value)
            else:
                self.hold(i, "속성이나 홈의 형식이 잘못되었거나 중복되었습니다")
            return
        if self.section in ("requirements", "invalid"):
            return
        self.pending_header = None
        mark = ""
        if text.endswith(")"):
            effect, _, suffix = text.rpartition("(")
            mark = self.catalog.marks.get(suffix[:-1], "")
            if mark:
                text = effect.rstrip()
        if not self.trade and "rune" in (mark, self.section):
            self.hold(i, "룬과 홈 효과의 중복 여부를 확인할 수 없습니다")
            return
        if (
            (
                mark in ("implicit", "rune")
                and self.section in ("Prefix", "Suffix", "Unique")
            )
            or (self.section in ("implicit", "rune") and mark and mark != self.section)
            or (self.affix_mark and mark and mark != self.affix_mark)
        ):
            self.hold(i, "접사와 옵션 표식이 충돌합니다")
            return
        scope = (
            self.affix_mark
            or mark
            or (self.section if self.section in ("implicit", "rune") else "explicit")
        )
        options = self.catalog.stats(
            text, english=self.trade and not _HANGUL.search(text)
        )
        implicit = scope == "implicit"
        if implicit and self.bases:
            matching = {
                b
                for b in self.variants
                if any(_signature(c.en) in b.implicits for c in options)
            }
            if matching:
                self.bases = self.bases & matching
                options = {
                    c
                    for c in options
                    if any(_signature(c.en) in b.implicits for b in self.bases)
                }
        if self.affixes:
            options = {
                c
                for c in options
                if any(_signature(c.en) in a.stats for a in self.affixes)
            }
        elif (
            len(options) > 1
            and self.kind
            and scope in ("explicit", "fractured", "desecrated")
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
            if not allowed and self.type_stats:
                allowed = {c for c in options if _signature(c.en) in self.type_stats}
            if len(allowed) == 1:
                options = allowed
        if len(options) != 1:
            self.hold(
                i,
                "영문 효과 후보가 여러 개입니다"
                if options
                else "효과를 확인할 수 없습니다",
                ambiguous=bool(options),
            )
            return
        stat = next(iter(options))
        if self.trade:
            # Keep literal numbers (e.g. "per 10 Strength") in the source
            # template. Only the clipboard's advanced roll ranges are removed.
            self.trade_lines.append(
                {
                    "original": self.raw[i],
                    "english": re.sub(rf"(?<=\d){_RANGE}", "", stat.en),
                    "templateEn": stat.template or stat.en,
                    "scope": scope,
                    "statId": stat.stat_id,
                }
            )
        else:
            effect_key = (
                "implicit" if implicit else "explicit",
                stat.stat_id or _signature(stat.en),
            )
            if effect_key in self.seen:
                self.hold(
                    i, "동일 효과의 중복 여부를 확인할 수 없습니다", ambiguous=True
                )
                return
            self.seen.add(effect_key)
        normalized = stat.en + (f" ({mark})" if mark else "")
        self.lines[i] = _line(self.raw[i], normalized, stat_id=stat.stat_id)

    def advanced(self, i: int, match: re.Match[str]) -> None:
        qualifier, kind, name, tier, tags = match.groups()
        self.close_section()
        self.pending_header = i
        if kind in ("접두", "접두어", "Prefix"):
            self.section = "Prefix"
        elif kind in ("접미", "접미어", "Suffix"):
            self.section = "Suffix"
        elif kind in ("고유", "Unique"):
            if not self.unique_name or name or tier:
                self.section = "invalid"
                self.hold(i, "고유 속성 표식을 확인할 수 없습니다")
                return
            self.section = "Unique"
        else:
            self.section = _MARKS[kind.lower()]
        heading = self.section.capitalize() + " Modifier"
        if qualifier:
            self.affix_mark = {"분열된": "fractured", "모독된": "desecrated"}.get(
                qualifier, qualifier.lower()
            )
            if (
                self.section not in ("Prefix", "Suffix")
                or self.affix_mark not in self.catalog.marks
            ):
                self.section = "invalid"
                self.hold(i, "게임 또는 접사에 맞지 않는 속성 표식입니다")
                return
            heading = self.affix_mark.capitalize() + " " + heading
        if self.section == "rune" and not self.trade:
            self.hold(i, "룬과 홈 효과의 중복 여부를 확인할 수 없습니다")
            return
        if name:
            labels = (
                {_TAGS.get(t.strip(), t.strip().lower()) for t in tags.split(",")}
                if tags
                else set()
            )
            named = {
                a
                for a in self.catalog.affixes.get(
                    (self.section, name.removeprefix("- ")), ()
                )
                if not self.kind or self.kind in a.types
            }
            if self.kind and len({a.name for a in named}) == 1:
                # An untranslated tag is safe to omit only if name and type
                # already identify the affix. Known tags still constrain it.
                labels.intersection_update(_KNOWN_TAGS)
            self.affixes = {a for a in named if labels <= a.tags}
            names = {a.name for a in self.affixes}
            if len(names) != 1:
                if not self.affixes:
                    self.affixes = named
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
        if tier:
            heading += f" (Tier: {tier})"
        self.lines[i] = _line(self.raw[i], "{ " + heading + " }")


class ItemClipboardNormalizer:
    def __init__(
        self, i18n: I18nBundle | None = None, db_store: DbStore | None = None
    ) -> None:
        self._i18n = i18n
        self._db = db_store or DbStore()
        self._lock = Lock()
        self._catalogs: dict[GameId, _Catalog] = {}

    def normalize(self, game: GameId, raw: str) -> dict[str, Any]:
        lines = raw.splitlines()
        if not raw.strip():
            return _result(
                "unknown", [_line(s, None, "unknown", "빈 입력입니다") for s in lines]
            )
        if not _HANGUL.search(raw):
            # Preserve native English PoB syntax, whitespace and line endings.
            return _result("en", [_line(s, s) for s in lines], raw)
        return _KoreanItem(self._catalog(game), lines).parse()

    def normalize_trade(self, game: GameId, raw: str) -> dict[str, Any] | None:
        """Return only verified filters. An ambiguous base cannot anchor a search."""
        if not raw.strip():
            return None
        item = _KoreanItem(self._catalog(game), raw.splitlines(), trade=True)
        result = item.parse()
        if len(item.bases) != 1 or (item.rarity == "Unique" and not item.unique_name):
            return None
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
        }

    def _catalog(self, game: GameId) -> _Catalog:
        with self._lock:
            if game not in self._catalogs:
                if self._i18n is None:
                    self._i18n = I18nBundle(DEFAULT_BUNDLE_DIR)
                self._catalogs[game] = _Catalog(game, self._i18n, self._db)
            return self._catalogs[game]
