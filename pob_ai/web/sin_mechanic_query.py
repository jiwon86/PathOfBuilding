"""Recognize glossary questions and resolve only names present in the selected game."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


_HANGUL = re.compile(r"[가-힣]")
_ACTION = re.compile(
    r"추천|진단|분석해|평가해|(?:변경|수정|교체|장착|착용|적용|할당|초기화)\s*해"
    r"|바꿔|바꾸고\s*싶|(?:올리|높이|챙기|끼우|찍|강화하|개선하)고\s*싶"
    r"|(?:올려|높여|끼워|찍어)\s*(?:줘|주세요)"
    r"|(?:어떻게|뭘|어디부터)\s*(?:먼저\s*)?(?:올리|올려|올릴|높이|챙기|찍|바꾸)"
    r"|\b(?:recommend\w*|suggest\w*|diagnos\w*|audit\w*|best|should\s+i)\b"
    r"|\b(?:how\s+(?:can|do)\s+i|i\s+want\s+to|please)\s+"
    r"(?:change|swap|equip|replace|allocate|raise|boost|increase|improve|upgrade)\b"
    r"|^(?:change|swap|equip|replace|allocate|raise|boost|increase|improve|upgrade)\s",
    re.I,
)
_BARE_SENTENCE = re.compile(
    r"\b(?:i|me|my|we|us|our|you|your|he|she|they|theirs|it|is|are|was|were|"
    r"do|does|did|has|have|like|want|need|think|enjoy|works?)\b"
    r"|(?:좋아(?:요|해요|해)?|싫어(?:요|해요|해)?|있(?:어|어요|다)|없(?:어|어요|다)|"
    r"같(?:아|아요|다)|좋겠습니다|부족(?:해요?|하다)|약하다|높다|낮다|쓰(?:자|고 있다)|"
    r"했(?:어|어요|다)|(?:이|입니)다)$",
    re.I,
)
_KO_TELL = r"(?:설명(?:해(?:\s*(?:줘|주세요|줄래|요))?|\s*좀)?|알려\s*(?:줘|주세요))"
_KO_WHAT = (
    r"(?:뭐야|뭐예요|뭐에요|뭐지|뭔가요|무엇(?:이야|인가요)?"
    r"|뭔지(?:\s*알려\s*(?:줘|주세요))?)"
)
_KO_MECHANIC = (
    r"(?:메커니즘|매커니즘|메카니즘|매카니즘|기전|작동\s*(?:방식|원리)|정의|뜻)"
)
_BUILD_CONTEXT = re.compile(
    r"^(?:내|이|현재)\s+빌드(?:에서|에|의)(?:는)?\s+"
    r"|\s+(?:in|on|for)\s+(?:my|this|the current)\s+build$",
    re.I,
)
_EXPLANATIONS = tuple(
    re.compile(pattern, re.I)
    for pattern in (
        r"^(?:what(?:'s|\s+is)\s+(?:the\s+)?)?difference\s+between(?:\s+(.+))?$",
        r"^(?:please\s+)?compare(?:\s+(.+))?$",
        r"^how\s+(?:does|do)\s+(.+?)\s+(?:work|function|apply|trigger)$",
        r"^(?:does|do)\s+(.+?)\s+(?:apply|trigger)$",
        r"^(?:is|are)\s+(.+?)\s+(?:active|applied|enabled)$",
        r"^what\s+(?:does|do)\s+(.+?)\s+mean$",
        r"^(?:what(?:'s|\s+(?:is|are))|(?:please\s+|(?:can|could|would)\s+you\s+)?"
        r"(?:explain|define|describe|tell\s+me\s+about))"
        r"(?:\s+(?:mechanics?(?=\s+please$|$)|(.+?)(?:\s+mechanics?)?))?(?:\s+please)?$",
        r"^(.+?)\s+mechanics?$",
        rf"^(.*?)\s*(?:어떤\s*)?(?:차이점?|비교)(?:가|는|을|를|야)?\s*(?:{_KO_WHAT}|{_KO_TELL})?$",
        r"^(.*?)\s*(?:뭐가|어떻게)\s*달라(?:요)?$",
        r"^(.*?)\s*어떻게\s*(?:작동|발동|적용|계산)\s*"
        r"(?:해요?|하나요|하는지|돼요?|되나요|되는지|됩니까)?(?:\s*알려\s*줘)?$",
        r"^(.*?)\s*(?:적용|발동)\s*(?:돼요?|되나요|되는지|됩니까)$",
        rf"^(.*?)\s*(?:무슨\s*뜻(?:이야|인가요|이에요)|{_KO_WHAT}|이란|란)$",
        rf"^(.*?)\s*(?:(?:{_KO_MECHANIC}|(?:적용|발동)\s*상태)(?:을|를)?\s*)?{_KO_TELL}$",
        rf"^(.*?)\s*{_KO_MECHANIC}$",
    )
)
_VERSUS = re.compile(r"\s+(?:vs\.?|versus)\s+", re.I)
_SUBJECT_JOIN = re.compile(
    r"\s+(?:and|or|versus|vs\.?|와|과|이랑|랑|하고|및|그리고|또는)\s+"
    r"|(?<=[가-힣])(?:이랑|하고|와|과|랑)\s+|\s*[,/&]\s*",
    re.I,
)
_KO_PARTICLE = re.compile(
    r"(?<=[가-힣])\s*(?:에\s*(?:대해(?:서)?|관해(?:서)?)|에게는|에서는|으로는|에는|"
    r"으로|이란|라는|란|은|는|이|가|을|를|의|에|와|과|랑)$"
)
_ARTICLE = re.compile(r"^(?:the|a|an)\s+", re.I)


@dataclass(frozen=True)
class MechanicQuery:
    explicit: bool
    subjects: tuple[str, ...]


def _clean(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def _subject(text: str) -> str:
    return text.strip(" \"'`“”‘’:。.!?…")


def _qualifies(subject: str) -> bool:
    # A one-syllable Hangul word may be a complete term. A lone Latin letter or digit is not.
    return bool(_HANGUL.search(subject)) or sum(char.isalpha() for char in subject) >= 2


def parse_mechanic_query(prompt: str) -> MechanicQuery | None:
    """Recognize an explanation request or an exact, unadorned glossary lookup candidate."""
    text = _clean(prompt).replace("’", "'").rstrip(" .!?。…")
    if not text or _ACTION.search(text):
        return None

    explanation = _BUILD_CONTEXT.sub("", text)
    for pattern in _EXPLANATIONS:
        if match := pattern.fullmatch(explanation):
            subject = _subject(match[1] or "")
            return MechanicQuery(True, (subject,) if subject else ())

    subject = _subject(text)
    if not _qualifies(subject) or _BARE_SENTENCE.search(subject):
        return None
    return MechanicQuery(bool(_VERSUS.search(subject)), (subject,))


def _term_key(value: Any) -> str:
    return _clean(value).replace("’", "'").casefold() if isinstance(value, str) else ""


def _keyword_index(pack: Mapping[str, Any]) -> dict[str, list[str]]:
    rows = pack.get("keywords")
    if not isinstance(rows, dict):
        return {}
    published_ids: dict[str, list[str]] = {}
    canonical: dict[str, list[str]] = {}
    mechanic_names: dict[str, list[str]] = {}
    aliases: dict[str, list[str]] = {}
    ambiguous_ko: dict[str, list[str]] = {}
    ids = set()

    def index(table: dict[str, list[str]], value: Any, keyword_id: str) -> None:
        name = _term_key(value)
        if _qualifies(name):
            targets = table.setdefault(name, [])
            if keyword_id not in targets:
                targets.append(keyword_id)

    for keyword_id, row in rows.items():
        if not isinstance(keyword_id, str) or not isinstance(row, dict):
            continue
        ids.add(keyword_id)
        index(published_ids, keyword_id, keyword_id)
        names = mechanic_names if row.get("autoMatch") is True else canonical
        for field in (row.get("termEn"), row.get("termKo")):
            index(names, field, keyword_id)
        for field in (row.get("aliasesEn"), row.get("aliasesKo")):
            if isinstance(field, list):
                for alias in field:
                    index(aliases, alias, keyword_id)

    ambiguous = pack.get("ambiguousAliasesKo")
    if isinstance(ambiguous, dict):
        for alias, targets in ambiguous.items():
            if isinstance(targets, list):
                for keyword_id in targets:
                    if isinstance(keyword_id, str) and keyword_id in ids:
                        index(ambiguous_ko, alias, keyword_id)
    return {**aliases, **canonical, **mechanic_names, **ambiguous_ko, **published_ids}


def _lookup(subject: str, index: dict[str, list[str]], explicit: bool) -> list[str]:
    key = _term_key(_subject(subject))
    if key in index or not explicit:
        return index.get(key, [])
    key = _KO_PARTICLE.sub("", key)
    return index.get(key) or index.get(_ARTICLE.sub("", key), [])


def _resolve_subject(
    subject: str, index: dict[str, list[str]], explicit: bool
) -> list[str]:
    if known := _lookup(subject, index, explicit):
        return known
    if not explicit:
        return []

    # Preserve a complete published name first, including names with an internal "and".
    # Split an explicit compound only when every fragment is a known subject.
    matched: list[str] = []
    while True:
        for separator in reversed(list(_SUBJECT_JOIN.finditer(subject))):
            if known := _lookup(subject[: separator.start()], index, True):
                matched.extend(known)
                subject = subject[separator.end() :]
                break
        else:
            return []
        if known := _lookup(subject, index, True):
            return [*matched, *known]


def match_mechanics(query: MechanicQuery, pack: Mapping[str, Any]) -> list[str]:
    """Find up to three distinct IDs using exact names, aliases and comparison grammar."""
    index = _keyword_index(pack)
    matches = (
        keyword_id
        for subject in query.subjects
        for keyword_id in _resolve_subject(subject, index, query.explicit)
    )
    return list(dict.fromkeys(matches))[:3]
