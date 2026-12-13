"""Read-only interpretation of character commands for the web advisor."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import re
from typing import Any
import unicodedata

from pob_ai.engine import Engine

from .sin_character_catalog import CharacterKind, CharacterLexicon, CharacterOption

_ASCENDANCY = re.compile(r"전직|어센던[시씨]|\bascendan(?:cy|cies)\b", re.I)
_CLASS = re.compile(r"직업|클래스|\bclass(?:es)?\b", re.I)
_BLOODLINE = re.compile(r"혈통|혈맹|블러드\s*라인|\bblood\s*lines?\b", re.I)
_LEVEL = re.compile(r"레벨|렙|\b(?:levels?|lvls?)\b", re.I)
_OTHER_LEVEL = re.compile(
    r"(?:젬|스킬|장비|아이템|몹|몬스터)\s*(?:의\s*)?(?:레벨|렙)|"
    r"(?:레벨|렙)\s*(?:의\s*)?(?:젬|스킬|아이템)|"
    r"\b(?:skill|gem|item|monster)\s+level\b|\blevel\s+[0-9]+\s+(?:skill|gem|item)\b",
    re.I,
)
_WEAPON_SET = re.compile(r"무기\s*(?:세트|셋|스왑)|\bweapon\s*(?:sets?|swaps?)\b", re.I)
_VALUE = r"([+-]?[0-9]+(?:\.[0-9]+)?)"
_LEVEL_VALUE = re.compile(
    rf"(?:레벨|렙|\b(?:level|lvl)\b)\s*(?:을|를|to)?\s*{_VALUE}|"
    rf"{_VALUE}\s*(?:레벨|렙|\b(?:level|lvl)\b)",
    re.I,
)
_WEAPON_VALUE = re.compile(
    rf"(?:{_WEAPON_SET.pattern})\s*(?:을|를|to)?\s*{_VALUE}(?:\s*번)?|"
    rf"{_VALUE}\s*(?:번\s*)?(?:무기\s*(?:세트|셋|스왑)|\bweapon\s*(?:set|swap)\b)",
    re.I,
)
_MUTATION_TOPIC = re.compile(
    r"바꿔|바꾸|변경|전환|맞춰|맞추|올려|내려|설정|해제|초기화|"
    r"\b(?:change|switch|set|swap|raise|lower|clear|unassign|remove|pick|select)\b",
    re.I,
)
# A request must cover the whole utterance. Its remaining target must also
# match one complete value, so extra clauses cannot authorize an edit.
_EN_REQUEST = re.compile(
    r"(?:(?:please|i\s+want\s+you\s+to)\s+)?"
    r"(?:change|switch|set|swap|raise|lower|clear|unassign|remove|pick|select)\s+"
    r"(?:to\s+)?(?:(?:my|the)\s+)?(?:character\s+)?(.+?)(?:\s+please)?[.!]?",
    re.I,
)
_KO_REQUEST = re.compile(
    r"(?:내\s*)?(?:캐릭터(?:의)?\s*)?(.+?)\s*"
    r"(?:(?:으로|로|을|를)?\s*(?:바꿔|맞춰|올려|내려|"
    r"(?:변경|전환|설정|전직|교체|해제|초기화)\s*(?:해|시켜))|(?:으로|로)\s*해)"
    r"(?:\s*(?:줘|주세[요여]|달라|주라))?[.!。]?"
)
_NAME_LABEL = rf"(?:{_ASCENDANCY.pattern}|{_BLOODLINE.pattern}|{_CLASS.pattern})"
_NAME_CONTEXT = re.compile(
    rf"^{_NAME_LABEL}\s*(?:을|를|to\b)?\s*|\s*(?:으로|로)\s*{_NAME_LABEL}$", re.I
)
_LIST_OR_HYPOTHETICAL = re.compile(
    r"추천|목록|리스트|비교|어떤|어때|뭐\s*(?:있|가|야)|바꾸면|바꿀까|할\s*수\s*있|"
    r"하면\s*(?:어|좋|딜)|인지\s*확인|(?:에서|부터)\s*(?:바꾸|변경|전환)|만약|경우에만|"
    r"\b(?:recommend\w*|choices?|options?|list|compare|what\s+(?:if|are|is)|would\s+it|should\s+i|"
    r"if|unless|when\s+(?:i|you))\b",
    re.I,
)
_NEGATED = re.compile(
    r"말고|않(?:아|고|게|도록)|지\s*마|안\s*(?:하|해|바꿔|바꾸|변경|전환|올려|내려)|금지|"
    r"\b(?:don['’]?t|do\s+not|never|instead\s+of)\b",
    re.I,
)
_CLEAR = re.compile(r"해제|없애|삭제|\b(?:none|reset|clear|unassign|remove)\b", re.I)
_OTHER_TOPICS = re.compile(
    r"패시브|노드|보조|서포트|성유|목걸이|진단|약점|스킬|아이템|농담|번역|그려|"
    r"\b(?:passives?|nodes?|supports?|gems?|anoint\w*|diagnos\w*|skills?|items?|jokes?|translate|draw)\b",
    re.I,
)
_JOIN = re.compile(
    r"그리고|하고\s*|바꾸고\s*|한\s*다음|한다음|동시에|도\s*같이|\band\b|\bthen\b|[,;]",
    re.I,
)
_ALTERNATIVE = re.compile(r"또는|아니면|(?<=[가-힣])(?:이나|나)\s+|\bor\b|/", re.I)
_BARE_NAME = re.compile(r"[\w'’\-]+(?: [\w'’\-]+){0,5}\??")
_NUMBER = re.compile(r"[0-9]{1,3}")
_ALL_VALUES = re.compile(_VALUE)
_GAME_NAME = re.compile(r"(?:\bpoe|\bpath\s+of\s+exile|피오이)\s*([12])(?!\d)", re.I)
_INDIRECT = re.compile(
    r"라고\s*(?:하면|말|요청)|라는\s*(?:문장|표현|말|요청)|번역|인용|"
    r"(?:빌드|세션)\s*(?:이름|제목)|제목|로고|아이콘|이미지|프로필\s*사진|"
    r"\b(?:translate|quote|rename|title|logo|icon|image|avatar|(?:build|session)\s+name)\b",
    re.I,
)
_CURRENT = re.compile(
    r"현재|지금|(?:몇|뭐|어느)\s*(?:이야|예요|인가|번|렙)?|확인|\b(?:current|check|what\s+is)\b",
    re.I,
)
_FOLLOWUPS = (
    ("어센던시 뭐 있어?", "What ascendancies are available?"),
    ("레벨 95로 맞춰줘", "Set my character level to 95"),
    ("전직 선택지 비교해줘", "Which other classes can I choose?"),
)


def _text(lang: str, ko: str, en: str) -> str:
    return ko if lang == "ko" else en


def _command_target(text: str) -> str:
    if prefix := _GAME_NAME.match(text):
        text = text[prefix.end() :]
    text = " ".join(text.split())
    request = _EN_REQUEST.fullmatch(text) or _KO_REQUEST.fullmatch(text)
    return request[1] if request else ""


def _response(
    lang: str, goal: str, reply: str, cards: Sequence[dict[str, Any]] = ()
) -> dict[str, Any]:
    language = 0 if lang == "ko" else 1
    return {
        "intent": "character",
        "goal": goal,
        "mood": "recommend" if cards else "idle",
        "reply": reply,
        "recommendations": list(cards),
        "followups": [pair[language] for pair in _FOLLOWUPS],
    }


def _card(
    title: str, subtitle: str, patch: Mapping[str, Any], auto: bool
) -> dict[str, Any]:
    return {
        "kind": "character",
        "title": title,
        "subtitle": subtitle,
        "canApply": True,
        "autoApply": auto,
        "applyPayload": {"type": "patch_character", **patch},
    }


def _option_card(option: CharacterOption, lang: str, *, auto: bool) -> dict[str, Any]:
    if option.kind == "ascendancy":
        subtitle = _text(lang, "전직", "Ascendancy")
        patch = {"className": option.class_name, "ascendancy": option.name}
    elif option.kind == "bloodline":
        subtitle = _text(lang, "혈통", "Bloodline")
        patch = {"bloodline": option.name}
    else:
        subtitle = _text(lang, "직업", "Class")
        patch = {"className": option.name}
    return _card(option.display(lang), subtitle, patch, auto)


def _matches(pattern: re.Pattern[str], text: str) -> list[str]:
    return list(
        dict.fromkeys(
            group
            for match in pattern.finditer(text)
            for group in match.groups()
            if group is not None
        )
    )


def _number_response(
    engine: Engine,
    values: list[str],
    lang: str,
    goal: str,
    *,
    weapon_set: bool,
    auto: bool,
    current: bool,
) -> dict[str, Any]:
    if weapon_set and engine.game != "poe2":
        return _response(
            lang,
            goal,
            _text(
                lang,
                "이 무기 세트 전환은 PoE 2 빌드에서 사용할 수 있습니다.",
                "This weapon set switch is available for PoE 2 builds.",
            ),
        )
    summary = engine.summary() if weapon_set or current else {}
    # 무기 세트 수(2, 또는 Manifold Master로 세트 III가 열리면 3)는 PoE 2 엔진 계약이 보장한다.
    maximum = summary["weaponSetCount"] if weapon_set else 100
    if current:
        value = summary["activeWeaponSet"] if weapon_set else summary["level"]
        reply = (
            _text(
                lang,
                f"현재 활성 무기 세트는 {value}번입니다.",
                f"Your current weapon set is {value}.",
            )
            if weapon_set
            else _text(
                lang,
                f"현재 캐릭터 레벨은 {value}입니다.",
                f"Your current character level is {value}.",
            )
        )
        return _response(lang, goal, reply)
    requested = (
        int(values[0]) if len(values) == 1 and _NUMBER.fullmatch(values[0]) else None
    )
    if weapon_set and requested == 3 and maximum < 3:
        return _response(
            lang,
            goal,
            _text(
                lang,
                "무기 세트 3은 아직 잠겨 있습니다. Duelist의 Master at Arms 전직 노드"
                " Manifold Master를 찍으면 열립니다.",
                "Weapon set 3 is locked. It unlocks with Manifold Master,"
                " a Master at Arms (Duelist) ascendancy node.",
            ),
        )
    if requested is None or not 1 <= requested <= maximum:
        return _response(
            lang,
            goal,
            _text(
                lang,
                "무기 세트는 1 또는 2 하나를 지정해 주세요."
                if maximum == 2
                else "무기 세트는 1, 2, 3 중 하나를 지정해 주세요.",
                "Specify one weapon set, either 1 or 2."
                if maximum == 2
                else "Specify one weapon set: 1, 2 or 3.",
            )
            if weapon_set
            else _text(
                lang,
                "캐릭터 레벨을 1~100 사이의 정수 하나로 지정해 주세요.",
                "Specify one character level as an integer from 1 to 100.",
            ),
        )
    value = requested
    if weapon_set:
        title = _text(lang, f"무기 세트 {value}", f"Weapon set {value}")
        reply = _text(
            lang,
            f"무기 세트 {value}로 전환할 수 있습니다.",
            f"You can switch to weapon set {value}.",
        )
        patch = {"activeWeaponSet": value}
    else:
        title = _text(lang, f"캐릭터 레벨 {value}", f"Character level {value}")
        reply = _text(
            lang,
            f"캐릭터 레벨을 {value}(으)로 맞출 수 있습니다.",
            f"You can set your character level to {value}.",
        )
        patch = {"level": value}
    return _response(lang, goal, reply, [_card(title, title, patch, auto)])


def _game_mismatch(
    engine: Engine, matches: list[CharacterOption], lang: str, goal: str
) -> dict[str, Any]:
    current = "PoE 1" if engine.game == "poe1" else "PoE 2"
    other = "PoE 2" if engine.game == "poe1" else "PoE 1"
    names = ", ".join(dict.fromkeys(option.display(lang) for option in matches))
    if not names:
        return _response(
            lang,
            goal,
            _text(
                lang,
                f"요청한 게임은 {other}이고, 현재 빌드는 {current}입니다.",
                f"You asked about {other}, but the open build is for {current}.",
            ),
        )
    if len(matches) == 1 and matches[0].kind == "ascendancy":
        owner = matches[0].class_name
        return _response(
            lang,
            goal,
            _text(
                lang,
                f"{names}은(는) {other} {owner}의 전직입니다. 현재 열려 있는 빌드는 {current}입니다.",
                f"{names} is an ascendancy for {owner} in {other}. Your open build is for {current}.",
            ),
        )
    return _response(
        lang,
        goal,
        _text(
            lang,
            f"{names}은(는) {other} 선택지입니다. 현재 열려 있는 빌드는 {current}입니다.",
            f"{names} is available in {other}. Your open build is for {current}.",
        ),
    )


def _reset_response(lang: str, goal: str, kind: str, auto: bool) -> dict[str, Any]:
    if kind == "bloodline":
        title = _text(lang, "혈통 해제", "Clear bloodline")
        reply = _text(
            lang,
            "현재 혈통을 해제할 수 있습니다.",
            "You can clear the current bloodline.",
        )
        patch = {"bloodline": "None"}
    else:
        title = _text(lang, "전직 해제", "Clear ascendancy")
        reply = _text(
            lang,
            "현재 전직을 해제할 수 있습니다.",
            "You can clear the current ascendancy.",
        )
        patch = {"ascendancy": "None"}
    return _response(lang, goal, reply, [_card(title, title, patch, auto)])


def _no_bloodline(lang: str, goal: str) -> dict[str, Any]:
    return _response(
        lang,
        goal,
        _text(
            lang,
            "현재 빌드의 패시브 트리는 혈통을 지원하지 않습니다.",
            "The current build’s passive tree does not support bloodlines.",
        ),
    )


def _list_options(
    engine: Engine,
    catalogue: CharacterLexicon,
    lang: str,
    goal: str,
    kind: CharacterKind,
    owner: CharacterOption | None = None,
) -> dict[str, Any]:
    class_name = None
    if kind == "ascendancy":
        class_name = owner.name if owner else engine.summary()["className"]
        shown_name = (
            owner.display(lang)
            if owner
            else next(
                (
                    option.display(lang)
                    for option in catalogue.options(engine.game, "class")
                    if option.name == class_name
                ),
                class_name,
            )
        )
        heading = _text(
            lang,
            f"{shown_name}의 전직 선택지입니다.",
            f"These are the available ascendancies for {shown_name}.",
        )
    elif kind == "bloodline":
        heading = _text(
            lang,
            "이 트리에서 선택할 수 있는 혈통입니다.",
            "These are the bloodlines available on this tree.",
        )
    else:
        heading = _text(
            lang,
            "이 빌드의 게임에서 선택할 수 있는 직업입니다.",
            "These are the classes available in this build’s game.",
        )
    options = [
        option
        for option in catalogue.options(engine.game, kind, class_name)
        if option.native
    ]
    if not options:
        heading = _text(
            lang,
            "현재 패시브 트리에 해당 선택지가 없습니다.",
            "The current passive tree has no options in this category.",
        )
    return _response(
        lang,
        goal,
        heading,
        [_option_card(option, lang, auto=False) for option in options],
    )


def _named_response(
    engine: Engine,
    catalogue: CharacterLexicon,
    matches: list[CharacterOption],
    lang: str,
    goal: str,
    *,
    kind: CharacterKind | None,
    auto: bool,
    listing: bool,
) -> dict[str, Any]:
    candidates = [option for option in matches if not kind or option.kind == kind]
    local = [
        option for option in candidates if option.game == engine.game and option.native
    ]
    foreign = [option for option in candidates if option.game != engine.game]
    if foreign and not local:
        return _game_mismatch(engine, foreign, lang, goal)
    if kind == "bloodline" and not engine.profile.has_bloodline:
        return _no_bloodline(lang, goal)

    if kind == "ascendancy" and not local:
        owners = [option for option in matches if option.kind == "class"]
        local_owners = [
            option for option in owners if option.game == engine.game and option.native
        ]
        foreign_owners = [option for option in owners if option.game != engine.game]
        if foreign_owners and not local_owners:
            return _game_mismatch(engine, foreign_owners, lang, goal)
        if len(local_owners) == 1 and listing:
            return _list_options(engine, catalogue, lang, goal, kind, local_owners[0])

    ascendancies = [option for option in local if option.kind == "ascendancy"]
    owners = [
        option
        for option in matches
        if option.kind == "class" and option.game == engine.game and option.native
    ]
    if len(ascendancies) == 1 and owners:
        if len(owners) != 1 or owners[0].name != ascendancies[0].class_name:
            return _response(
                lang,
                goal,
                _text(
                    lang,
                    "직업과 전직이 서로 맞지 않습니다. 전직 이름을 하나만 지정해 주세요.",
                    "That class and ascendancy do not belong together. Specify one ascendancy.",
                ),
            )
        if len(local) == 2 and owners[0] in local:
            local = ascendancies

    local_names = {option.name.casefold() for option in local}
    other_targets = any(option.name.casefold() not in local_names for option in foreign)
    if len(local) > 1 or local and other_targets:
        return _response(
            lang,
            goal,
            _text(
                lang,
                "변경할 대상을 하나 골라 주세요.",
                "Choose one target to use for this change.",
            ),
            [_option_card(option, lang, auto=False) for option in local],
        )
    if local:
        option = local[0]
        return _response(
            lang,
            goal,
            _text(
                lang,
                f"{option.display(lang)} 선택지를 적용할 수 있습니다.",
                f"You can select {option.display(lang)}.",
            ),
            [_option_card(option, lang, auto=auto)],
        )
    if listing and kind:
        return _list_options(engine, catalogue, lang, goal, kind)
    return _response(
        lang,
        goal,
        _text(
            lang,
            "변경할 직업, 전직 또는 혈통 이름을 정확히 알려 주세요.",
            "Tell me the exact class, ascendancy, or bloodline to change to.",
        ),
    )


def character_response(
    engine: Engine,
    prompt: str,
    lang: str,
    goal: str,
    lexicon: Callable[[], CharacterLexicon],
    *,
    allow_auto: bool = True,
) -> dict[str, Any] | None:
    """Return character action cards only when the prompt clearly addresses the character."""
    text = unicodedata.normalize("NFKC", prompt).strip()
    if _INDIRECT.search(text):
        return None
    target = _command_target(text)
    action = bool(target)
    strong_topic = bool(_MUTATION_TOPIC.search(text))
    other_topic = bool(_OTHER_TOPICS.search(text))
    direct = action and not _LIST_OR_HYPOTHETICAL.search(text)
    weapon = bool(_WEAPON_SET.search(text))
    level = bool(_LEVEL.search(text)) and not _OTHER_LEVEL.search(text)
    bloodline = bool(_BLOODLINE.search(text))
    ascendancy = bool(_ASCENDANCY.search(text))
    base_class = bool(_CLASS.search(text))
    named_subject = bloodline or ascendancy or base_class
    if other_topic and not action and not (weapon or level or base_class or bloodline):
        return None
    catalogue: CharacterLexicon | None = None
    if not (weapon or level or named_subject):
        if (
            _OTHER_LEVEL.search(text)
            or other_topic
            and not (direct and _JOIN.search(text))
        ):
            return None
        if not (action or strong_topic or _BARE_NAME.fullmatch(text)):
            return None
        catalogue = lexicon()
        matches = catalogue.matches(text)
        if not matches:
            return None
    else:
        matches = []

    if _NEGATED.search(text):
        return _response(
            lang,
            goal,
            _text(
                lang,
                "캐릭터 변경을 실행하지 않습니다.",
                "The character will stay as it is.",
            ),
        )
    if (
        sum((weapon, level, named_subject)) > 1
        or bloodline
        and (ascendancy or base_class)
        or direct
        and other_topic
        and _JOIN.search(text)
    ):
        return _response(
            lang,
            goal,
            _text(
                lang,
                "한 번에 할 캐릭터 변경을 하나만 지정해 주세요.",
                "Specify one character change per request.",
            ),
        )
    alternative = bool(_ALTERNATIVE.search(text))
    auto = allow_auto and direct and not alternative
    requested_games = {f"poe{number}" for number in _GAME_NAME.findall(text)}
    if len(requested_games) > 1:
        return _response(
            lang,
            goal,
            _text(
                lang,
                "캐릭터 변경을 적용할 게임을 하나만 지정해 주세요.",
                "Specify one game for the character change.",
            ),
        )
    if requested_games and engine.game not in requested_games:
        if named_subject:
            matches = lexicon().matches(text)
        return _game_mismatch(
            engine,
            [option for option in matches if option.game in requested_games],
            lang,
            goal,
        )
    if weapon or level:
        pattern = _WEAPON_VALUE if weapon else _LEVEL_VALUE
        values = _matches(pattern, text)
        auto = auto and not _CLEAR.search(text) and bool(pattern.fullmatch(target))
        numbers = set(_ALL_VALUES.findall(_GAME_NAME.sub("", text)))
        if alternative or len(numbers) > 1:
            values = []
        current = (
            not action
            and bool(_CURRENT.search(text))
            and not alternative
            and len(numbers) <= 1
        )
        return _number_response(
            engine, values, lang, goal, weapon_set=weapon, auto=auto, current=current
        )

    kind: CharacterKind | None = (
        "bloodline"
        if bloodline
        else "ascendancy"
        if ascendancy
        else "class"
        if base_class
        else None
    )
    if catalogue is None:
        catalogue = lexicon()
        matches = catalogue.matches(text)
    if kind in ("bloodline", "ascendancy") and _CLEAR.search(text):
        if kind == "bloodline" and not engine.profile.has_bloodline:
            return _no_bloodline(lang, goal)
        if matches or alternative:
            return _response(
                lang,
                goal,
                _text(
                    lang,
                    "해제와 이름 선택 중 한 가지를 지정해 주세요.",
                    "Choose whether to clear the selection or name a new one.",
                ),
            )
        label = _BLOODLINE if kind == "bloodline" else _ASCENDANCY
        return _reset_response(lang, goal, kind, auto and bool(label.fullmatch(target)))
    if (
        kind is None
        and all(option.kind == "class" and option.name == "Witch" for option in matches)
        and "위치" in text
        and not re.match(r"위치(?:으)?로\s*(?:바꿔|변경|전환|해)", text)
    ):
        return None
    auto = (
        auto
        and not _CLEAR.search(text)
        and catalogue.is_name(_NAME_CONTEXT.sub("", target, count=1))
    )
    return _named_response(
        engine,
        catalogue,
        matches,
        lang,
        goal,
        kind=kind,
        auto=auto,
        listing=not direct or alternative,
    )
