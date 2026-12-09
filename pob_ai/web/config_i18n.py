"""Assemble a Korean view of each game's native Configuration catalogue."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, TypedDict

from pob_ai.games import GameId

from .config_i18n_templates import (
    choice_template,
    label_template,
    subsection_template,
    tooltip_template,
)
from .config_korean_skill_tooltips import SKILL_TOOLTIPS
from .config_korean_text import CHOICES, LABELS, TOOLTIPS
from .config_korean_tooltip_templates import korean_config_tooltip

_SECTION_KO = {
    "General": "일반",
    "Skill Options": "스킬 옵션",
    "When In Combat": "전투 중 조건",
    "For Effective DPS": "유효 DPS",
    "Enemy Stats": "적 및 보스 능력치",
    "Map Modifiers and Player Debuffs": "지도 속성 및 플레이어 약화 효과",
    "Quest Rewards": "퀘스트 보상",
    "Custom Modifiers": "사용자 지정 속성",
    "Other": "기타",
}
_HANGUL = re.compile(r"[가-힣]")
_BRACKET = re.compile(r"\[(?:[^\[\]|]+\|)?([^\[\]|]+)\]")
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_TIER = re.compile(r" (?:i|ii|iii)$", re.IGNORECASE)


class _OptionTranslation(TypedDict, total=False):
    label: str
    labelSource: str
    tooltip: str
    tooltipSource: str
    choices: dict[str, str]


class ConfigTranslations(TypedDict):
    fingerprint: str
    sections: dict[str, str]
    subSections: dict[str, str]
    options: dict[str, _OptionTranslation]


def _key(text: str) -> str:
    return " ".join(_BRACKET.sub(r"\1", text).split()).casefold()


def _label_key(text: str) -> str:
    return _key(text).rstrip("?:").rstrip()


def _korean(value: object) -> bool:
    return isinstance(value, str) and bool(_HANGUL.search(value))


def _index(pairs: Iterable[tuple[str, str]]) -> dict[str, str]:
    values: dict[str, set[str]] = {}
    for english, korean in pairs:
        if english and _korean(korean):
            values.setdefault(_key(english), set()).add(korean)
    return {
        english: next(iter(matches))
        for english, matches in values.items()
        if len(matches) == 1
    }


def _pairs(data: object) -> Iterable[tuple[str, str]]:
    if isinstance(data, Mapping):
        for english, korean in data.items():
            if isinstance(english, str) and isinstance(korean, str):
                yield english, korean


def _keyword_terms(data: object) -> Iterable[tuple[str, str]]:
    if isinstance(data, Mapping):
        for row in data.values():
            if isinstance(row, Mapping):
                english, korean = row.get("termEn"), row.get("termKo")
                if isinstance(english, str) and isinstance(korean, str):
                    yield english, korean


def _for_game(data: Mapping[str, Any] | None, game: GameId) -> Mapping[str, Any]:
    if data is None or data.get("game", game) != game:
        return {}
    return data


def _stat_templates(data: object) -> dict[str, str]:
    if not isinstance(data, list):
        return {}
    pairs = []
    for row in data:
        if not isinstance(row, Mapping):
            continue
        english, korean = row.get("en"), row.get("ko")
        if (
            isinstance(english, str)
            and isinstance(korean, str)
            and english.count("#") == korean.count("#") == 1
            and not _NUMBER.search(english)
        ):
            pairs.append((english, korean))
    return _index(pairs)


class _Official:
    def __init__(
        self,
        localization: Mapping[str, Any],
        keywords: Mapping[str, Any],
    ) -> None:
        self.stats = _index(_pairs(localization.get("exactStats")))
        self.stat_templates = _stat_templates(localization.get("statTemplates"))
        self.gems = _index(_pairs(localization.get("gems")))
        self.gem_tiers = _index(
            (_TIER.sub("", english), _TIER.sub("", korean))
            for english, korean in self.gems.items()
            if _TIER.search(english) and _TIER.search(korean)
        )
        self.names = _index(
            (
                *_pairs(localization.get("gems")),
                *_pairs(localization.get("items")),
                *_pairs(localization.get("classes")),
                *_pairs(localization.get("nodeNames")),
                *_keyword_terms(keywords.get("keywords")),
            )
        )

    def noun(self, text: str) -> str | None:
        key = _key(text)
        if key.endswith(" shrine") or key.startswith("blood shrine of "):
            return self.stats.get(key) or self.names.get(key)
        return self.names.get(key)

    def heading(self, text: str) -> str | None:
        key = _key(text)
        if gem := self.gems.get(key):
            return gem
        if support := self.gems.get(f"{key} support"):
            return support
        if key.endswith(" support") and (
            gem := self.gems.get(key.removesuffix(" support"))
            or self.gem_tiers.get(key.removesuffix(" support"))
        ):
            return f"{gem} 보조"
        return self.gem_tiers.get(key) or self.names.get(key)

    def stat(self, text: str) -> str | None:
        key = _key(text)
        if exact := self.stats.get(key):
            return exact
        matches = list(_NUMBER.finditer(key))
        if len(matches) != 1:
            return None
        number = matches[0]
        pattern = key[: number.start()] + "#" + key[number.end() :]
        if translated := self.stat_templates.get(pattern):
            return translated.replace("#", number[0])
        return None

    def choice(self, text: str) -> str | None:
        if exact := self.noun(text) or self.stat(text):
            return exact
        if "\n" not in text:
            return None
        translated = []
        for line in text.splitlines():
            if not (term := self.stat(line)):
                return None
            translated.append(term)
        return "\n".join(translated)


def _curated(texts: Mapping[str, str], text: str) -> str | None:
    for key in (text, text.strip(), text.strip().rstrip("?:").rstrip()):
        if _korean(value := texts.get(key)):
            return value
    return None


def _label(english: str, game: GameId, official: _Official) -> tuple[str, str] | None:
    if curated := _curated(LABELS, english):
        return curated, "curated"
    bare = english.strip().rstrip("?:").rstrip()
    if exact := official.stat(bare) or official.noun(bare):
        return exact, "official"
    if translated := label_template(game, _label_key(english), official.noun):
        return translated, "template"
    return None


def _tooltip(english: str, game: GameId, official: _Official) -> tuple[str, str] | None:
    if curated := _curated(TOOLTIPS, english) or _curated(SKILL_TOOLTIPS, english):
        return curated, "curated"
    if exact := official.stats.get(_key(english)):
        return exact, "official"
    if translated := korean_config_tooltip(english):
        return translated, "template"
    if "\n" not in english and (
        translated := tooltip_template(game, _key(english).rstrip("."), official.noun)
    ):
        return translated, "template"
    return None


def _choice_key(value: object) -> str | None:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (str, int, float)):
        return str(value)
    return None


def _option(
    entry: Mapping[str, Any], game: GameId, official: _Official
) -> _OptionTranslation:
    result: _OptionTranslation = {}
    label = entry.get("label")
    if isinstance(label, str) and (translated := _label(label, game, official)):
        result["label"], result["labelSource"] = translated
    tooltip = entry.get("tooltip")
    if isinstance(tooltip, str) and (translated := _tooltip(tooltip, game, official)):
        result["tooltip"], result["tooltipSource"] = translated
    choices: dict[str, str] = {}
    for choice in entry.get("choices") or ():
        key = _choice_key(choice.get("value"))
        english = choice.get("label")
        if key is not None and isinstance(english, str):
            translated_choice = (
                _curated(CHOICES, english)
                or official.choice(english)
                or choice_template(_label_key(english))
            )
            if translated_choice:
                choices[key] = translated_choice
    if choices:
        result["choices"] = choices
    return result


def _source_stamp(data: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: data[key]
        for key in ("sources", "unavailableSources", "fingerprint")
        if key in data
    }


def config_translations(
    game: GameId,
    options: Sequence[Mapping[str, Any]],
    localization: Mapping[str, Any] | None,
    keywords: Mapping[str, Any] | None,
) -> ConfigTranslations:
    """Translate only verified text, leaving unresolved fields to the native UI fallback."""
    localization = _for_game(localization, game)
    keywords = _for_game(keywords, game)
    official = _Official(localization, keywords)
    sections = {"Custom Modifiers": _SECTION_KO["Custom Modifiers"]}
    subsections: dict[str, str] = {}
    translated: dict[str, _OptionTranslation] = {}
    for entry in options:
        section = entry.get("section") or "Other"
        if isinstance(section, str) and section in _SECTION_KO:
            sections[section] = _SECTION_KO[section]
        sub = entry.get("subSection")
        if isinstance(sub, str) and sub not in subsections:
            bare = sub.strip().rstrip("?:").rstrip()
            subsection = (
                official.heading(bare)
                or _curated(LABELS, sub)
                or subsection_template(_label_key(sub), official.noun)
            )
            if subsection:
                subsections[sub] = subsection
        option_id = entry.get("optionId")
        if isinstance(option_id, str) and (option := _option(entry, game, official)):
            translated[option_id] = option

    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "game": game,
                "native": list(options),
                "sources": [_source_stamp(localization), _source_stamp(keywords)],
                "translated": [sections, subsections, translated],
            },
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return {
        "fingerprint": fingerprint,
        "sections": sections,
        "subSections": subsections,
        "options": translated,
    }
