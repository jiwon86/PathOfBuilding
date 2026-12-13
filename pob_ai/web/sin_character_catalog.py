"""Native character choices and the English and Korean names players use for them."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pob_ai.games import GameId

CharacterKind = Literal["class", "ascendancy", "bloodline"]

# When the other engine is unavailable these names can identify its game. Only
# a native roster can populate choices for a live build.
_KNOWN_CLASSES: dict[GameId, dict[str, tuple[str, ...]]] = {
    "poe1": {
        "Scion": ("Ascendant", "Reliquarian", "Luminary"),
        "Marauder": ("Juggernaut", "Berserker", "Chieftain"),
        "Ranger": ("Warden", "Deadeye", "Pathfinder"),
        "Witch": ("Occultist", "Elementalist", "Necromancer"),
        "Duelist": ("Slayer", "Gladiator", "Champion"),
        "Templar": ("Inquisitor", "Hierophant", "Guardian"),
        "Shadow": ("Assassin", "Trickster", "Saboteur"),
    },
    "poe2": {
        "Witch": ("Infernalist", "Blood Mage", "Lich", "Abyssal Lich"),
        "Ranger": ("Deadeye", "Pathfinder"),
        "Warrior": ("Titan", "Warbringer", "Smith of Kitava"),
        "Sorceress": ("Stormweaver", "Chronomancer", "Disciple of Varashta"),
        "Huntress": ("Amazon", "Spirit Walker", "Ritualist"),
        "Mercenary": ("Tactician", "Witchhunter", "Gemling Legionnaire"),
        "Monk": ("Martial Artist", "Invoker", "Acolyte of Chayula"),
        "Druid": ("Oracle", "Shaman"),
        "Duelist": (),
        "Shadow": (),
    },
}
_KNOWN_BLOODLINES = (
    "Chaos Bloodline",
    "Oshabi Bloodline",
    "Nameless Bloodline",
    "Catarina Bloodline",
    "Aul Bloodline",
    "Lycia Bloodline",
    "Olroth Bloodline",
    "Farrul Bloodline",
    "Delirious Bloodline",
    "Breachlord Bloodline",
    "Saresh Bloodline",
    "Velka Bloodline",
    "Abyssal Bloodline",
)

# The first spelling is the offline display name. Additional spellings include
# community abbreviations and common translations of the English names.
_KOREAN_NAMES: dict[str, tuple[str, ...]] = {
    "Scion": ("사이온",),
    "Marauder": ("머라우더", "머로더"),
    "Ranger": ("레인저",),
    "Witch": ("위치", "마녀"),
    "Duelist": ("듀얼리스트", "듀얼"),
    "Templar": ("템플러",),
    "Shadow": ("쉐도우", "섀도우"),
    "Ascendant": ("어센던트",),
    "Reliquarian": ("렐리쿼리언",),
    "Luminary": ("루미너리",),
    "Juggernaut": ("저거넛",),
    "Berserker": ("버서커",),
    "Chieftain": ("치프틴",),
    "Warden": ("워든",),
    "Deadeye": ("데드아이", "명사수"),
    "Pathfinder": ("패스파인더", "길잡이"),
    "Occultist": ("오컬티스트", "오컬"),
    "Elementalist": ("엘리멘탈리스트", "엘리"),
    "Necromancer": ("네크로맨서", "네크"),
    "Slayer": ("슬레이어",),
    "Gladiator": ("글래디에이터", "글래디"),
    "Champion": ("챔피언",),
    "Inquisitor": ("인퀴지터", "인퀴"),
    "Hierophant": ("하이로펀트", "하이로"),
    "Guardian": ("가디언",),
    "Assassin": ("어쌔신",),
    "Trickster": ("트릭스터",),
    "Saboteur": ("사보추어",),
    "Warrior": ("워리어", "전사"),
    "Sorceress": ("소서리스", "소서", "원소술사"),
    "Huntress": ("헌트리스", "여사냥꾼"),
    "Mercenary": ("머서너리", "용병"),
    "Monk": ("몽크", "수도사"),
    "Druid": ("드루이드", "드루"),
    "Infernalist": ("인퍼널리스트", "지옥술사"),
    "Blood Mage": ("블러드 메이지", "블메", "블러드메이지", "혈마법사"),
    "Lich": ("리치",),
    "Abyssal Lich": ("심연의 리치", "심연 리치"),
    "Titan": ("타이탄", "거인"),
    "Warbringer": ("워브링어", "전쟁인도자", "전쟁 인도자"),
    "Smith of Kitava": (
        "스미스 오브 키타바",
        "키타바",
        "대장장이",
        "키타바의 대장장이",
    ),
    "Stormweaver": ("스톰위버", "폭풍술사"),
    "Chronomancer": ("크로노맨서", "시간술사"),
    "Disciple of Varashta": ("디사이플 오브 바라시타", "바라시타"),
    "Amazon": ("아마존",),
    "Spirit Walker": ("스피릿 워커",),
    "Ritualist": ("리추얼리스트", "의식술사"),
    "Tactician": ("택티션", "전술가"),
    "Witchhunter": ("위치헌터", "위치 헌터", "마녀사냥꾼", "마녀 사냥꾼"),
    "Gemling Legionnaire": ("젬링 리저네어", "젬링", "젬링 군단병"),
    "Martial Artist": ("마셜 아티스트", "무술가"),
    "Invoker": ("인보커", "기원사"),
    "Acolyte of Chayula": (
        "애콜라이트 오브 차율라",
        "차율라",
        "수행사제",
        "차율라의 수행사제",
    ),
    "Oracle": ("오라클", "예언자"),
    "Shaman": ("샤먼", "주술사"),
    "Chaos Bloodline": ("혼돈 혈맹", "혼돈 혈통"),
    "Oshabi Bloodline": ("오샤비 혈맹", "오샤비 혈통", "오샤비"),
    "Nameless Bloodline": ("이름 없는 혈맹", "이름 없는 혈통"),
    "Catarina Bloodline": ("카타리나 혈맹", "카타리나 혈통", "카타리나"),
    "Aul Bloodline": ("아울 혈맹", "아울 혈통", "아울"),
    "Lycia Bloodline": ("리키아 혈맹", "리키아 혈통", "리키아"),
    "Olroth Bloodline": ("올로스 혈맹", "올로스 혈통", "올로스"),
    "Farrul Bloodline": ("페룰 혈맹", "페룰 혈통", "페룰"),
    "Delirious Bloodline": ("환영 혈맹", "환영 혈통"),
    "Breachlord Bloodline": ("균열 군주 혈맹", "균열 군주 혈통"),
    "Saresh Bloodline": ("사레쉬 혈맹", "사레쉬 혈통", "사레쉬", "강령술 혈맹"),
    "Velka Bloodline": ("벨카 혈맹", "벨카 혈통", "벨카"),
    "Abyssal Bloodline": ("심연 혈맹", "심연 혈통"),
}
_ENGLISH_ALIASES = {
    "Gemling Legionnaire": ("Gemling",),
    "Witchhunter": ("Witch Hunter",),
}

_NAME_CHARACTER = r"[a-z0-9가-힣]"
_PARTICLE = (
    r"(?:으로서|으로는|으로도|으로만|으로|로는|로도|로만|로|에게|한테|에서|에|"
    r"보다|처럼|이랑|랑|하고|와|과|이야|인가요|인가|이나|나|이|가|은|는|을|를|도|만)"
)
_HANGUL = re.compile(r"[가-힣]")


@dataclass(frozen=True)
class CharacterOption:
    game: GameId
    kind: CharacterKind
    name: str
    class_name: str | None
    name_ko: str
    native: bool = True

    def display(self, lang: str) -> str:
        return self.name_ko if lang == "ko" else self.name


def _normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _name_pattern(alias: str) -> re.Pattern[str]:
    # A Korean suffix can touch either language's name. Ordinary compound words
    # must remain whole, so 위치헌터 does not also match the class 위치.
    separator = r"\s*" if _HANGUL.search(alias) else r"\s+"
    name = separator.join(re.escape(word) for word in alias.split())
    return re.compile(
        rf"(?<!{_NAME_CHARACTER}){name}(?:(?!{_NAME_CHARACTER})"
        rf"|(?={_PARTICLE}(?!{_NAME_CHARACTER})))"
    )


def _known_choices(game: GameId) -> dict[str, Any]:
    return {
        "classes": [
            {"name": name, "ascendancies": [{"name": asc} for asc in ascendancies]}
            for name, ascendancies in _KNOWN_CLASSES[game].items()
        ],
        "secondaryAscendancies": [
            {"name": name} for name in _KNOWN_BLOODLINES if game == "poe1"
        ],
    }


class CharacterLexicon:
    """Match names and list the choices supplied by the current native tree."""

    def __init__(
        self,
        classes_by_game: Mapping[GameId, Mapping[str, Any]],
        korean_names_by_game: Mapping[GameId, Mapping[str, str]] | None = None,
    ) -> None:
        entries: list[CharacterOption] = []
        aliases: dict[str, list[CharacterOption]] = defaultdict(list)
        localizations = korean_names_by_game or {}

        def add(
            game: GameId,
            kind: CharacterKind,
            row: Mapping[str, Any],
            class_name: str | None,
            native: bool,
        ) -> None:
            name: str = row["name"]
            internal_name: str = row.get("internalName") or name
            korean = _KOREAN_NAMES.get(name, ())
            names = localizations.get(game, {})
            name_ko = (
                names.get(name)
                or names.get(internal_name)
                or (korean[0] if korean else name)
            )
            option = CharacterOption(game, kind, name, class_name, name_ko, native)
            entries.append(option)
            terms = (
                name,
                internal_name,
                name_ko,
                *korean,
                *_ENGLISH_ALIASES.get(name, ()),
            )
            for term in dict.fromkeys(_normalized(value) for value in terms):
                if term:
                    aliases[term].append(option)

        for game in _KNOWN_CLASSES:
            native = game in classes_by_game
            rows = classes_by_game[game] if native else _known_choices(game)
            for row in rows["classes"]:
                add(game, "class", row, row["name"], native)
                for asc in row["ascendancies"]:
                    add(game, "ascendancy", asc, row["name"], native)
            for row in rows.get("secondaryAscendancies") or ():
                add(game, "bloodline", row, None, native)

        self._entries = entries
        self._patterns = [
            (_name_pattern(alias), options) for alias, options in aliases.items()
        ]

    def options(
        self, game: GameId, kind: CharacterKind, class_name: str | None = None
    ) -> list[CharacterOption]:
        return [
            option
            for option in self._entries
            if option.native
            and option.game == game
            and option.kind == kind
            and (class_name is None or option.class_name == class_name)
        ]

    def is_name(self, value: str) -> bool:
        """Check whether the entire value is a known character name or alias."""
        text = _normalized(value)
        return any(pattern.fullmatch(text) for pattern, _ in self._patterns)

    def matches(self, prompt: str) -> list[CharacterOption]:
        text = _normalized(prompt)
        spans: dict[tuple[int, int], list[CharacterOption]] = defaultdict(list)
        for pattern, options in self._patterns:
            for match in pattern.finditer(text):
                spans[match.span()].extend(options)
        selected: list[CharacterOption] = []
        end = 0
        for start, stop in sorted(spans, key=lambda span: (span[0], -span[1])):
            if start >= end:
                selected.extend(spans[start, stop])
                end = stop
        return list(dict.fromkeys(selected))
