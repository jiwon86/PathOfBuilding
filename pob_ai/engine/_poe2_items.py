"""PoE 2 외부 빌드의 아이템 헤더를 PoB가 읽는 형식으로 복원한다."""

from __future__ import annotations

import re
from collections import Counter
from xml.etree import ElementTree

_EXTERNAL = re.compile(r"^[ \t]*(?:Base ID|UniqueID|Rare Name Word IDs):[ \t]*\S", re.M)
_ALIASES = {"Base ID": "Base Type Id", "UniqueID": "Unique ID"}
_SINGLE = {
    "Item Level",
    "LevelReq",
    "Quality",
    "Limited to",
    "Unique ID",
    "Base Type Id",
}


def _repair_item(raw: str) -> str:
    # PoB는 모르는 헤더부터 일반 옵션으로 저장한다. 다음 로드 때 이 옵션의
    # Sockets/Rune을 새로 생성한 상단 헤더에 다시 더하므로 원본 블록을 분리한다.
    headers: dict[str, str] = {}
    aliases: dict[str, str] = {}
    affixes: list[str] = []
    sockets: Counter[str] = Counter()
    original: Counter[str] = Counter()
    runes: list[str] = []
    original_runes: list[str] = []
    lines: list[str] = []
    insert_at: int | None = None
    in_mods = False
    for line in raw.split("\n"):
        position = len(lines)
        key, _, value = line.strip().partition(":")
        value = value.strip()
        if key in _ALIASES and value:
            aliases.setdefault(_ALIASES[key], value)
        elif key == "Rare Name Word IDs" and value:
            # 이름은 이미 별도 행에 있으며 PoB는 단어 ID를 지원하지 않는다.
            continue
        elif key == "Implicits" and value.isdecimal():
            if not in_mods:
                lines.append(f"Implicits: {value}")
                in_mods = True
        elif key == "Base Type Id" and re.match(r"\d+=", value):
            lines.append(line)
            continue
        elif key in _SINGLE and value:
            headers.setdefault(key, value)
        elif key in ("Prefix", "Suffix") and value:
            affixes.append(line)
        elif key == "Sockets" and re.fullmatch(r"[SJ][SJ \t-]*", value):
            block = original if in_mods else sockets
            for kind in ("S", "J"):
                block[kind] += value.count(kind)
        elif key == "Rune" and value:
            (original_runes if in_mods else runes).append(f"Rune: {value}")
        else:
            lines.append(line)
            continue
        if insert_at is None:
            insert_at = position

    # 같은 룬과 빈 슬롯은 정상적으로 반복될 수 있다. 종류별로 원래 슬롯을
    # 복원하고 룬 수치 재계산은 PoB의 UpdateRunes에 맡긴다.
    for key, value in aliases.items():
        headers.setdefault(key, value)
    specs = [f"{key}: {value}" for key, value in headers.items()]
    specs.extend(affixes)
    rune_count = original["S"] or sockets["S"]
    jewel_count = original["J"] or sockets["J"]
    if rune_count:
        specs.append("Sockets: S" + " S" * (rune_count - 1))
    if original["S"] and not original_runes:
        runes = runes[:rune_count]
    specs.extend(original_runes or runes)
    if jewel_count:
        specs.append("Sockets: J" + " J" * (jewel_count - 1))
    if insert_at is not None:
        lines[insert_at:insert_at] = specs
    return "\n".join(lines)


def repair_item_headers(root: ElementTree.Element) -> bool:
    changed = False
    for item in root.iterfind("Items/Item"):
        if item.text and _EXTERNAL.search(item.text):
            item.text = _repair_item(item.text)
            changed = True
    return changed
