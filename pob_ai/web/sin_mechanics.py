"""Explain game rules alongside evidence from the build open in Sin's session."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from pob_ai.engine import Engine

from .keyword_definitions import KEYWORD_LINK
from .keywords import KeywordCatalog
from .sin_mechanic_context import mechanic_build_context
from .sin_mechanic_query import match_mechanics, parse_mechanic_query
from .sin_mechanic_refs import MechanicReferences, mechanic_references
from .sin_mechanics_poe1 import POE1_MECHANICS, POE2_ONLY_TERMS


def _label(entry: Mapping[str, Any], korean: bool) -> str:
    return (entry["termKo"] if korean else "") or entry["termEn"]


def _related(
    keyword_id: str,
    entries: Mapping[str, Any],
    text: str,
    refs: MechanicReferences,
) -> list[str]:
    row = entries[keyword_id]
    targets = [m[1] for m in KEYWORD_LINK.finditer(text)]
    targets.extend(m[1] for m in KEYWORD_LINK.finditer(row["definitionEn"]))
    # Both range checks use the current build's configured target distance.
    if keyword_id in ("Surrounded", "Presence"):
        targets.append("Presence" if keyword_id == "Surrounded" else "Surrounded")
    targets.extend(sorted(refs.same_line, key=lambda k: (-refs.same_line[k], k)))
    if len(set(targets) - {keyword_id}) < 2:
        targets.extend(
            key
            for key, other in entries.items()
            if key != keyword_id
            and any(
                m[1] == keyword_id for m in KEYWORD_LINK.finditer(other["definitionEn"])
            )
        )
    return [
        key for key in dict.fromkeys(targets) if key in entries and key != keyword_id
    ][:5]


def _source_text(refs: MechanicReferences, korean: bool) -> str:
    labels = {
        "tree": ("할당 패시브", "allocated passives"),
        "items": ("장비", "equipped items"),
        "skills": ("장착 스킬·보조", "equipped skills/supports"),
    }
    parts = []
    for tab, names in refs.sources.items():
        ko, en = labels[tab]
        qty = f"{ko} {len(names)}개" if korean else f"{len(names)} {en}"
        sample = ", ".join(sorted(set(names), key=str.casefold)[:2])
        parts.append(f"{qty} ({sample})" if sample else qty)
    prefix = (
        "이 용어를 언급하는 항목은 " if korean else "References in this build include "
    )
    return prefix + ", ".join(parts) + ("입니다." if korean else ".")


def _answer(
    goal: str,
    reply: str,
    cards: list[dict[str, Any]],
    followups: list[str],
    korean: bool,
) -> dict[str, Any]:
    options = [
        *followups,
        "방어도와 회피 차이" if korean else "Compare Armour and Evasion",
        "어떤 패시브를 찍을까?" if korean else "Which passive nodes should I take?",
    ]
    return {
        "intent": "mechanic",
        "goal": goal,
        "mood": "idle",
        "reply": reply,
        "recommendations": cards,
        "followups": [
            *list(dict.fromkeys(options))[:2],
            "이 빌드의 약점을 진단해 줘"
            if korean
            else "Diagnose my build's weaknesses",
        ],
    }


def mechanic_response(
    engine: Engine,
    prompt: str,
    lang: str,
    goal: str,
    existing_intent: str,
    load_keywords: Callable[[], Mapping[str, Any]] | None,
) -> dict[str, Any] | None:
    query = parse_mechanic_query(prompt)
    if query is None:
        return None
    korean = lang == "ko"
    if not query.subjects:
        return _answer(
            goal,
            "어떤 용어가 궁금한가요?"
            if korean
            else "Which mechanic would you like to explore?",
            [],
            [],
            korean,
        )

    excluded: list[str] = []
    pack: Mapping[str, Any]
    if engine.game == "poe1":
        pack = POE1_MECHANICS
        scoped = {**pack["keywords"], **POE2_ONLY_TERMS["keywords"]}
        matches = match_mechanics(query, {"keywords": scoped})
        ids = [key for key in matches if key in pack["keywords"]]
        excluded = [_label(scoped[key], korean) for key in matches if key not in ids]
    else:
        pack = load_keywords() if load_keywords else KeywordCatalog().get("poe2")
        ids = match_mechanics(query, pack)

    entries = pack["keywords"]
    game_name = "PoE 1" if engine.game == "poe1" else "PoE 2"
    notes: list[str] = []
    if excluded:
        outside_terms = ", ".join(excluded)
        notes.append(
            f"‘{outside_terms}’은 PoE 2 전용 메커니즘입니다. 현재 열린 빌드는 PoE 1입니다."
            if korean
            else f"The rules for {outside_terms} belong to PoE 2. Your current build is in PoE 1."
        )
    if not ids:
        if not excluded:
            if not query.explicit or existing_intent != "help":
                return None
            notes.append(
                f"{game_name} 용어집에서 질문에 해당하는 설명을 찾지 못했습니다. 게임에 표시된 용어명을 입력해 주세요."
                if korean
                else f"I couldn't find that term in the {game_name} glossary. Try the name shown in game."
            )
        return _answer(goal, " ".join(notes), [], [], korean)

    measured = mechanic_build_context(engine, ids, lang)
    references = mechanic_references(engine, ids, entries)
    cards: list[dict[str, Any]] = []
    related: list[str] = []
    for key in ids:
        row = entries[key]
        use_ko = korean and bool(row["definitionKo"])
        text = row["definitionKo"] if use_ko else row["definitionEn"]
        refs = references[key]
        context, tab = measured.get(key, ("", None))
        if not tab:
            tab = next((t for t, names in refs.sources.items() if names), None)
        neighbors = _related(key, entries, text, refs)
        related.extend(neighbors)
        cards.append(
            {
                "kind": "mechanic",
                "keywordId": key,
                "title": _label(row, korean),
                "titleEn": row["termEn"],
                "subtitle": text,
                "definitionLang": "ko" if use_ko else "en",
                "buildContext": "\n".join(
                    filter(None, (context, _source_text(refs, korean)))
                ),
                "relatedKeywords": [
                    {"id": n, "label": _label(entries[n], korean)} for n in neighbors
                ],
                "severity": "info",
                "canApply": False,
                "applyPayload": {"type": "open_tab", "tab": tab} if tab else None,
            }
        )
    if len(cards) == 1:
        notes.insert(0, cards[0]["subtitle"].splitlines()[0])
    else:
        # Show both interpretations of a homonym, or the terms selected for comparison.
        titles = [
            f"{c['title']} ({c['titleEn']})"
            if korean and c["title"] != c["titleEn"]
            else c["title"]
            for c in cards
        ]
        notes.insert(
            0,
            f"{game_name}의 {' · '.join(titles)} 설명과 현재 빌드의 적용 상태입니다."
            if korean
            else f"Here is how {' and '.join(titles)} work in {game_name} and how they relate to your build.",
        )
    if pack.get("stale"):
        notes.append(
            "용어 설명은 마지막으로 저장한 사전을 사용했습니다."
            if korean
            else "The glossary is from the last saved snapshot."
        )
    questions = []
    homonyms = pack.get("ambiguousAliasesKo")
    for key in dict.fromkeys(related):
        if key in ids:
            continue
        label = _label(entries[key], korean)
        if isinstance(homonyms, dict) and label in homonyms:
            label = key
        questions.append(f"{label} 설명해 줘" if korean else f"Explain {label}")
    return _answer(goal, " ".join(notes), cards, questions, korean)
