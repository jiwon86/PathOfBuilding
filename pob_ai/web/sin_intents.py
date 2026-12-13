"""The workspace command menu and the corresponding Sin prompts."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .sin_mechanic_query import parse_mechanic_query


@dataclass(frozen=True)
class _Command:
    labels: tuple[str, str]
    examples: tuple[str, str]
    tabs: tuple[str, ...]
    poe2_only: bool = False


# The first three matches for each tab become its quick actions.
_COMMANDS = {
    "config": _Command(
        ("전투 설정 비교", "Compare combat settings"),
        ("전투 설정을 비교해 줘", "Compare combat settings"),
        ("config",),
    ),
    "coverage": _Command(
        ("계산 근거와 한계", "Skill calculation details"),
        (
            "주력 스킬의 계산 근거와 미반영 효과는?",
            "What does PoB leave out of my skill damage?",
        ),
        ("skills", "calcs", "config"),
        poe2_only=True,
    ),
    "cadence": _Command(
        ("주력 스킬 사용 주기", "Skill timing and costs"),
        ("4초마다 쓰면?", "What if I use it every 4 seconds?"),
        ("skills", "calcs"),
    ),
    "nodes": _Command(
        ("패시브 추천", "Passive nodes"),
        ("어떤 패시브를 찍을까?", "Which passive nodes should I take?"),
        ("tree",),
    ),
    "supports": _Command(
        ("주력 보조 젬 추천", "Main skill supports"),
        ("주력 스킬에 맞는 보조 젬은?", "Which supports fit my main skill?"),
        ("skills",),
    ),
    "anoint": _Command(
        ("목걸이 성유 추천", "Amulet anoints"),
        ("목걸이에 어떤 성유를 쓸까?", "Which amulet anoint should I use?"),
        ("items",),
    ),
    "diagnose": _Command(
        ("빌드 진단", "Diagnose build"),
        ("이 빌드의 약점을 진단해 줘", "Diagnose my build's weaknesses"),
        ("calcs", "items", "config"),
    ),
    "overview": _Command(
        ("개선 후보 비교", "Compare upgrades"),
        ("지금 무엇을 먼저 올릴까?", "What should I improve first?"),
        ("tree", "skills"),
    ),
    "character": _Command(
        ("캐릭터와 전직", "Character and ascendancy"),
        ("전직 목록 보여줘", "Which ascendancies can I choose?"),
        ("tree",),
    ),
    "mechanic": _Command(
        ("게임 용어 설명", "Explain a mechanic"),
        ("감전이 뭐야?", "What is Shock?"),
        ("tree", "items", "config", "calcs"),
    ),
    "meta": _Command(
        ("부여 메타 스킬 연결", "Granted meta skill targets"),
        ("부여 메타 스킬에 연결할 젬은?", "Which gems fit my granted meta skills?"),
        ("skills",),
        poe2_only=True,
    ),
}


def examples(lang: str, *intents: str) -> list[str]:
    return [_COMMANDS[key].examples[0 if lang == "ko" else 1] for key in intents]


def command_catalogue(game: str, lang: str) -> list[dict[str, object]]:
    language = 0 if lang == "ko" else 1
    return [
        {
            "slash": "/" + name,
            "intent": name,
            "label": command.labels[language],
            "example": command.examples[language],
            "tabs": list(command.tabs),
        }
        for name, command in _COMMANDS.items()
        if game == "poe2" or not command.poe2_only
    ]


_INTENTS = {
    "diagnose": r"진단|약점|문제|오류|경고|병목|왜\s*죽|분석|\b(?:diagnos\w*|audit|warnings?|errors?|weak\w*|fix|dying|die|one[\s-]?shot\w*|squishy)\b",
    "anoint": r"성유|인챈트|목걸이|어노인트|인스틸|\b(?:anoint\w*|amulets?|instil\w*)\b",
    "supports": r"보조|서포트|링크|(?<![가-힣])젬(?!링)|\b(?:supports?|gems?|links?)\b",
    "nodes": r"노드|패시브|트리|포인트|찍|\b(?:nodes?|passives?|tree|points?)\b",
}

_BUILD_OVERVIEW = re.compile(
    r"전체\s*(?:빌드|요약|평가)|요약해|빌드.{0,16}(?:어때|봐\s*줘|평가|요약|검토|추천)"
    r"|전체적(?:으로)?.{0,12}(?:어때|어떠|평가|검토|추천)|^추천\s*해\s*줘[.!?]?$"
    r"|(?:뭘|무엇을|어떻게|어디부터)\s*(?:먼저\s*)?(?:올|챙|개선|강화|바꾸)"
    r"|(?:딜|화력|생존|방어|저항|마나|\behp\b).{0,12}"
    r"(?:올리고\s*싶|챙기고\s*싶|높이고\s*싶|올려|챙겨|높여|어떻게)"
    r"|\b(?:overview|summary|evaluate my build|review my build|how is my build|is my build (?:good|ok|okay|viable)|rate my build)\b"
    r"|\b(?:more (?:damage|dps)|get more (?:damage|dps)|what should i (?:improve|upgrade|change|do)|help\s*(?:me\s*)?(?:with\s*)?(?:my\s*)?build)\b"
    r"|\b(?:improve|upgrade|raise|boost|increase)\b.{0,32}"
    r"\b(?:build|damage|dps|defen\w*|ehp|surviv\w*|sustain|first)\b",
    re.I,
)

_TIMING = re.compile(
    r"사용\s*(?:주기|간격)|쿨(?:다운|타임)|재사용\s*(?:대기|시간)|유지율|가동률|"
    r"1회\s*(?:소모|비용)|초당\s*(?:소모|비용)|모래시계.{0,12}(?:효율|주기|점화)|"
    r"\b(?:cadence|cooldown|uptime|use interval|cost per use|hourglass efficiency)\b",
    re.I,
)
_SECONDS = re.compile(
    r"(?<![\d.])([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(?:초|s(?:ec(?:ond)?s?)?\b)",
    re.I,
)
_COVERAGE = re.compile(
    r"뻥\s*딜|계산\s*(?:근거|한계|맹점|누락)|(?:미반영|미지원|미계산)\s*(?:효과|옵션|스킬|젬)?|"
    r"반영(?:이)?\s*안\s*(?:되|된|돼)|"
    r"\b(?:unmodelled|unmodeled|skill coverage|calculation gaps?|leave out|inflated dps)\b",
    re.I,
)
_META = re.compile(
    r"메타\s*(?:스킬|젬)|부여\s*스킬.{0,10}(?:소켓|연결)|\b(?:meta (?:skills?|gems?)|called shots)\b",
    re.I,
)
_CONFIG = re.compile(
    r"전투\s*설정|전투\s*조건|\bcombat (?:settings?|config(?:uration)?|conditions?)\b",
    re.I,
)
_RUNE = re.compile(r"룬|소울\s*코어|영혼\s*핵|\b(?:runes?|soul cores?)\b", re.I)
_REFERENCE = re.compile(
    r"(?:추천\s*)?(\d{1,2})\s*번(?:째)?(?:은|는|이|가)?\s*(?:왜.*|이유.*|근거.*|자세히.*|설명.*|적용.*)?"
    r"|(?:why\s+|explain\s+|apply\s+)(?:card\s*|option\s*|recommendation\s*)?#?(\d{1,2})[?.! ]*",
    re.I,
)


def referenced_number(text: str) -> int | None:
    match = _REFERENCE.fullmatch(text)
    return int(match[1] or match[2]) if match else None


def choices(lang: str, names: tuple[str, ...]) -> list[dict[str, str]]:
    return [
        {
            "label": _COMMANDS[name].labels[0 if lang == "ko" else 1],
            "prompt": "/" + name,
        }
        for name in names
    ]


def command_parts(prompt: str) -> tuple[str | None, str]:
    text = " ".join(unicodedata.normalize("NFKC", prompt).split())
    if text.startswith("/"):
        name, _, arguments = text[1:].partition(" ")
        return name.lower() if name.lower() in _COMMANDS else "help", arguments
    return None, text


def available(name: str, game: str) -> bool:
    return name not in _COMMANDS or game == "poe2" or not _COMMANDS[name].poe2_only


def interval_from_text(text: str, *, slash: bool) -> float | None:
    """Only a single positive interval can describe one cadence scenario."""
    if slash and re.fullmatch(r"(?:\d+(?:\.\d+)?|\.\d+)", text):
        values = [text]
    else:
        values = _SECONDS.findall(text)
    if not values:
        return None
    if len(values) != 1 or not 0 < float(values[0]) < float("inf"):
        raise ValueError("Expected a single positive interval in seconds")
    return float(values[0])


def mentions_hourglass(text: str) -> bool:
    return re.search(r"모래시계|\bhourglass\b", text, re.I) is not None


def infer_intents(text: str) -> tuple[str, ...]:
    """Keep independent requests separate. Never turn a rune question into an anoint."""
    # In "보조 젬 말고 패시브만" or "passives instead of supports" the
    # excluded subject must not trigger a second, costly recommendation pass.
    requested = re.split(r"말고|제외하고|빼고", text)[-1]
    requested = re.split(
        r"\b(?:instead of|rather than|but not)\b", requested, flags=re.I
    )[0]
    # Explicit term lookups belong to the glossary even for socketable items.
    rune, meta = _RUNE.search(requested), _META.search(requested)
    if rune or meta:
        query = parse_mechanic_query(requested)
        if query and query.explicit:
            return ("help",)
    if rune:
        return ("runes",)
    if _TIMING.search(requested) or (
        _SECONDS.search(requested)
        and re.search(r"초\s*(?:마다|간격|에\s*한)|\bevery\b", requested, re.I)
    ):
        return ("cadence",)
    if _COVERAGE.search(requested):
        return ("coverage",)
    if meta:
        return ("meta",)
    if _CONFIG.search(requested):
        return ("config",)
    matched = tuple(
        key for key, pattern in _INTENTS.items() if re.search(pattern, requested, re.I)
    )
    if matched:
        return matched[:2]
    return ("overview",) if _BUILD_OVERVIEW.search(requested) else ("help",)
