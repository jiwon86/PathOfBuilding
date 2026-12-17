"""게임 클라이언트(GGPK)에만 있는 고유 아이템의 무작위 옵션 풀을 DB 상세용 JSON으로 추출한다.

python pob_ai/scripts/extract_db_random_mod_pools.py \
    [--poe2-archive ...] [--poe1-archive ...] [--out pob_ai/web/data/db_random_mod_pools.json]

고유 전용 모드가 값→이름 조회 표의 색인을 굴리는 경우만 다룬다. 풀의 크기는 모드의 값
범위와 조회 표의 행 수가 같을 때만 인정하며, 다르면 파일을 바꾸지 않고 실패한다.
CI에는 GGPK가 없으므로 결과 JSON을 커밋하고 이 스크립트로 다시 만든다.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Iterable, Mapping, Sequence
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pob_ai.games import GameId
from pob_ai.scripts import ggpk_runtime
from pob_ai.web.locales.registry import resolve_csd_lang, resolve_dat_folder

_READER = Path(__file__).with_name("ggpk") / "random_mod_pools.mjs"
DEFAULT_OUT = (
    Path(__file__).resolve().parents[1] / "web" / "data" / "db_random_mod_pools.json"
)
# 공용 스키마(DbItemModPoolGroup)가 담는 언어. 영어가 기준이다.
LANGS = ("en", "ko", "ja")
_FOLDERS = {code: resolve_dat_folder(code) for code in LANGS}
_CSD_LANGS = {code: resolve_csd_lang(code) for code in LANGS if code != "en"}

Value = tuple[float, float]
Lookup = Callable[[int, str], str]


class PoolError(ValueError):
    """클라이언트 데이터가 기대한 풀 구조와 맞지 않는다."""


# ---------------------------------------------------------------- 클라이언트 읽기


def read_client(
    game: GameId,
    archive: Path,
    *,
    tables: Mapping[str, Sequence[str]],
    localized: Iterable[str] = (),
    csd_files: Sequence[str] = (),
    stats: Iterable[str] = (),
    runtime_dir: Path = ggpk_runtime.DEFAULT_RUNTIME_DIR,
    schema: Path | None = None,
) -> dict[str, Any]:
    """Node 판독기로 표(영어와 지정한 번역)와 스탯 설명 블록을 읽는다."""
    ggpk_runtime.ensure_extractor_runtime(runtime_dir)
    schema_path, _ = ggpk_runtime.ensure_schema_file(
        runtime_dir, schema_override=schema
    )
    translated = set(localized)
    request = {
        "runtimeDir": str(runtime_dir),
        "schemaPath": str(schema_path),
        "game": game,
        "archive": str(archive),
        "tables": [
            {
                "name": name,
                "columns": list(columns),
                "folders": [_FOLDERS[c] for c in LANGS] if name in translated else [""],
            }
            for name, columns in tables.items()
        ],
        "csd": {
            "files": list(csd_files),
            "stats": sorted(set(stats)),
            "languages": [_CSD_LANGS[c] for c in LANGS if c != "en"],
        }
        if csd_files
        else None,
    }
    result = subprocess.run(
        ["node", str(_READER)],
        input=ggpk_runtime.json_bytes(request),
        stdout=subprocess.PIPE,
        check=True,
    )
    return json.loads(result.stdout)


def table_rows(client: Mapping[str, Any], name: str, code: str = "en") -> list[dict]:
    table = client["tables"][name][_FOLDERS[code]]
    if table is None:
        raise PoolError(f"{name}: {code} 표가 클라이언트에 없습니다")
    return table["rows"]


def localized_rows(client: Mapping[str, Any], name: str) -> dict[str, list[dict]]:
    """번역 표는 영어 표와 행 수가 같아야 행 번호로 짝지을 수 있다."""
    rows = {code: table_rows(client, name, code) for code in LANGS}
    if len({len(r) for r in rows.values()}) != 1:
        raise PoolError(f"{name}: 언어별 행 수가 다릅니다")
    return rows


# ---------------------------------------------------------------- 스탯 설명 렌더링

_LINK = re.compile(r"\[([^\[\]|]+)(?:\|([^\[\]]+))?\]")
_COLOUR = re.compile(r"<[a-zA-Z0-9_]+>\{\{?([^{}]*)\}?\}")
PLACEHOLDER = re.compile(r"\{(\d*)(?::([^{}]*))?\}")
RULE = re.compile(r"#|!-?\d+|-?\d+|(?:#|-?\d+)\|(?:#|-?\d+)")
IGNORED_FUNCTIONS = {"canonical_line": 0, "canonical_stat": 1, "reminderstring": 1}
# 일반 스탯 설명(stat_descriptions·passive_skill)에 문구가 없는 스탯. 보조 젬용 문구
# ("보조받는 스킬의 명중은…")를 빌리면 뜻이 달라지므로 스탯 Id를 그대로 보여 준다.
# 1.0 클라이언트: 냉기·번개판에는 일반 문구가 있지만 화염판(상급 용암 친화력)에는 없다.
UNDESCRIBED_STATS = frozenset({"hits_ignore_enemy_fire_resistance"})


def _round(value: float, digits: int = 0) -> float:
    # PoB StatDescriber의 round(값, 자릿수)와 같은 반올림(0.5는 올림)이다.
    scale = 10**digits
    return math.floor(value * scale + 0.5) / scale


def _scaled(divisor: float, digits: int | None = None) -> Callable[[float], float]:
    return lambda v: v / divisor if digits is None else _round(v / divisor, digits)


# PoB Modules/StatDescriber.lua applySpecial과 같은 의미. 여기에 없는 함수는 실패시킨다.
_NUMERIC: dict[str, Callable[[float], float]] = {
    "negate": lambda v: -v,
    "negate_and_double": lambda v: -2 * v,
    "double": lambda v: 2 * v,
    "times_twenty": lambda v: 20 * v,
    "plus_two_hundred": lambda v: v + 200,
    "subtract_one": lambda v: v - 1,
    "divide_by_two_0dp": _scaled(2, 0),
    "divide_by_three": _scaled(3),
    "divide_by_four": _scaled(4),
    "divide_by_five": _scaled(5),
    "divide_by_ten_0dp": _scaled(10, 0),
    "divide_by_ten_1dp": _scaled(10, 1),
    "divide_by_ten_1dp_if_required": _scaled(10, 1),
    "divide_by_fifteen_0dp": _scaled(15, 0),
    "divide_by_twenty_then_double_0dp": lambda v: _round(v / 20) * 2,
    "divide_by_fifty": _scaled(50),
    "divide_by_one_hundred": _scaled(100),
    "divide_by_one_hundred_1dp": _scaled(100, 1),
    "divide_by_one_hundred_2dp": _scaled(100, 2),
    "divide_by_one_hundred_2dp_if_required": _scaled(100, 2),
    "divide_by_one_hundred_and_negate": lambda v: -v / 100,
    "per_minute_to_per_second": lambda v: math.floor(v / 60 * 10) / 10,
    "per_minute_to_per_second_0dp": _scaled(60, 0),
    "per_minute_to_per_second_1dp": _scaled(60, 1),
    "per_minute_to_per_second_2dp": _scaled(60, 2),
    "per_minute_to_per_second_2dp_if_required": _scaled(60, 2),
    "milliseconds_to_seconds": _scaled(1000),
    "milliseconds_to_seconds_0dp": _scaled(1000, 0),
    "milliseconds_to_seconds_1dp": _scaled(1000, 1),
    "milliseconds_to_seconds_2dp": _scaled(1000, 2),
    "milliseconds_to_seconds_2dp_if_required": _scaled(1000, 2),
}


def format_number(value: float | str) -> str:
    if isinstance(value, str):
        return value
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"


def plain_text(text: str) -> str:
    return _COLOUR.sub(r"\1", _LINK.sub(lambda m: m[2] or m[1], text)).replace(
        "%%", "%"
    )


def rule_matches(rule: str, value: float) -> bool:
    if rule == "#":
        return True
    if rule.startswith("!"):
        return value != int(rule[1:])
    low, _, high = rule.partition("|")
    if not _:
        return value == int(low)
    return (low == "#" or value >= int(low)) and (high == "#" or value <= int(high))


class StatTexts:
    """클라이언트 스탯 설명 블록으로 고정·범위 값의 표시 줄을 만든다.

    files는 우선순위 순서다. 앞 파일의 블록이 뒤 파일(include 대상)보다 먼저 쓰인다.
    """

    def __init__(
        self, files: Sequence[Mapping[str, Any]], lookups: Mapping[str, Lookup]
    ) -> None:
        self._lookups = lookups
        self._blocks: dict[str, Mapping[str, Any]] = {}
        for file in files:
            for block in file["blocks"]:
                for stat in block["statIds"]:
                    self._blocks.setdefault(stat, block)

    def lines(self, stats: Sequence[tuple[str, Value]], code: str) -> list[str]:
        values = dict(stats)
        if len(values) != len(stats):
            raise PoolError(f"같은 스탯이 두 번 있습니다: {stats}")
        done: set[int] = set()
        out: list[str] = []
        for stat, _ in stats:
            block = self._blocks.get(stat)
            if block is None and stat in UNDESCRIBED_STATS:
                out.append(stat)
                continue
            if block is None:
                raise PoolError(f"{stat}: 스탯 설명이 없습니다")
            if id(block) in done:
                continue
            done.add(id(block))
            out.extend(self._render(block, values, code))
        return out

    def _render(
        self, block: Mapping[str, Any], values: Mapping[str, Value], code: str
    ) -> list[str]:
        language = "English" if code == "en" else _CSD_LANGS[code]
        variants = block["langs"].get(language)
        if not variants:
            raise PoolError(f"{block['statIds']}: {language} 설명이 없습니다")
        # PoB describeStats처럼 블록의 다른 스탯은 0으로 둔다.
        vals = [values.get(stat, (0, 0)) for stat in block["statIds"]]
        for variant in variants:
            rules = variant["prefix"].split()
            if len(rules) != len(vals) or not all(RULE.fullmatch(r) for r in rules):
                raise PoolError(f"{block['statIds']}: 조건을 해석할 수 없습니다")
            if all(rule_matches(r, v[0]) for r, v in zip(rules, vals, strict=True)):
                return self._format(variant, vals, block["statIds"], code)
        raise PoolError(f"{block['statIds']} {vals}: 맞는 설명 조건이 없습니다")

    def _format(
        self,
        variant: Mapping[str, Any],
        vals: list[Value],
        stat_ids: Sequence[str],
        code: str,
    ) -> list[str]:
        shown: list[tuple[float | str, float | str]] = list(vals)
        tokens = variant["suffix"].split()
        i = 0
        while i < len(tokens):
            name = tokens[i]
            if name in IGNORED_FUNCTIONS:
                i += 1 + IGNORED_FUNCTIONS[name]
                continue
            if i + 1 >= len(tokens) or not tokens[i + 1].isdigit():
                raise PoolError(f"{stat_ids}: 함수 {name}의 대상이 없습니다")
            index = int(tokens[i + 1]) - 1
            low, high = shown[index]
            i += 2
            if name in _NUMERIC:
                a, b = _NUMERIC[name](float(low)), _NUMERIC[name](float(high))
                shown[index] = (min(a, b), max(a, b))
            elif name in self._lookups:
                if low != high:
                    raise PoolError(
                        f"{stat_ids}: 범위 값은 {name}로 조회할 수 없습니다"
                    )
                name_text = self._lookups[name](int(low), code)
                shown[index] = (name_text, name_text)
                # PoE 1 젬 색인 함수는 대상 뒤에 숫자 인자를 하나 더 받는다
                # (display_indexable_support 2 1). 이름 조회에는 쓰이지 않는다.
                while i < len(tokens) and tokens[i].isdigit():
                    i += 1
            else:
                raise PoolError(f"{stat_ids}: 모르는 설명 함수 {name}")

        counter = iter(range(len(shown)))

        def replace(match: re.Match[str]) -> str:
            index = int(match[1]) if match[1] else next(counter)
            fmt = match[2] or ""
            if fmt not in ("", "d", "+d"):
                raise PoolError(f"{stat_ids}: 모르는 숫자 형식 {fmt}")
            low, high = shown[index]
            if low == high:
                text = format_number(low)
                plus = fmt == "+d" and not isinstance(low, str) and low >= 0
                return ("+" if plus else "") + text
            if isinstance(low, str) or isinstance(high, str):
                raise PoolError(f"{stat_ids}: 이름 범위를 표시할 수 없습니다")
            if fmt == "+d":
                if high < 0:
                    return f"-({format_number(-low)}-{format_number(-high)})"
                return f"+({format_number(low)}-{format_number(high)})"
            return f"({format_number(low)}-{format_number(high)})"

        rendered = PLACEHOLDER.sub(replace, plain_text(variant["text"]))
        lines = [line.strip() for line in rendered.split("\n")]
        if not all(lines) or any(re.search(r"[{}\[\]]", line) for line in lines):
            raise PoolError(f"{stat_ids}: 표시 줄을 만들 수 없습니다 {lines}")
        return lines


# ---------------------------------------------------------------- 공용 스키마


def _group(
    key: str, titles: Sequence[str], slots: str, options: list[dict]
) -> dict[str, Any]:
    if not options:
        raise PoolError(f"{key}: 옵션이 없습니다")
    return {
        "id": key,
        "titleEn": titles[0],
        "titleKo": titles[1],
        "titleJa": titles[2],
        "slotRange": slots,
        "source": "client_ggpk",
        "options": options,
    }


def _option(
    key: str,
    labels: Mapping[str, str | None],
    lines: Mapping[str, list[str]],
    tags: list[str],
) -> dict[str, Any]:
    return {
        "id": key,
        "label": labels["en"],
        "labelKo": labels["ko"],
        "labelJa": labels["ja"],
        "lines": lines["en"],
        "linesKo": lines["ko"],
        "linesJa": lines["ja"],
        "tags": tags,
        "legacy": False,
    }


def _all_langs(render: Callable[[str], list[str]]) -> dict[str, list[str]]:
    return {code: render(code) for code in LANGS}


def _unique_mod_ranges(
    mods: Sequence[Mapping[str, Any]], stat: str, game: GameId
) -> list[tuple[str, Value]]:
    """그 스탯을 굴리는 고유 전용 모드와 값 범위."""
    found = [
        (mod["id"], (value[0], value[1]))
        for mod in mods
        for mod_stat, value in mod["stats"]
        if mod_stat == stat
    ]
    if not found:
        raise PoolError(f"{game} {stat}: 이 스탯을 쓰는 고유 모드가 없습니다")
    return found


def _check_full_range(
    ranges: Sequence[tuple[str, Value]], indices: Iterable[int], what: str
) -> None:
    # 모드가 고르는 색인 범위가 조회 표 전체(빈틈 없는 연속 번호)와 같아야 표를 풀로 쓴다.
    numbers = sorted(set(indices))
    expected = (numbers[0], numbers[-1])
    if len(numbers) != expected[1] - expected[0] + 1:
        raise PoolError(f"{what}: 표 번호에 빈틈이 있습니다")
    for mod_id, value in ranges:
        if tuple(value) != expected:
            raise PoolError(
                f"{what}: {mod_id}의 색인 범위 {value}가 표 {expected}와 다릅니다"
            )


# ---------------------------------------------------------------- PoE 2

_POE2_TABLES = {
    "Stats": ("Id",),
    "Tags": ("Id",),
    "Mods": (
        "Id",
        "GenerationType",
        *[f"Stat{k}" for k in range(1, 9)],
        *[f"Stat{k}Value" for k in range(1, 9)],
    ),
    "Affinities": (
        "AffinityTier",
        "Key",
        "Id",
        "AffinityType",
        *[f"Stat{k}" for k in range(1, 8)],
        *[f"Value{k}" for k in range(1, 8)],
    ),
    "AffinityTiers": ("Id", "AffinityCount"),
    "AffinityTypes": ("Tag",),
    "AffinityStats": ("Stat", "AffinityTier"),
    "UniqueMagesLegacy": ("Name", "DisplayText", "Stats", "StatValues"),
    "PassiveKeystoneList": ("Passive", "DisplayText"),
    "PassiveSkills": ("Id", "Stats", *[f"Stat{k}Value" for k in range(1, 6)]),
}
_POE2_LOCALIZED = ("UniqueMagesLegacy", "PassiveKeystoneList")
_POE2_CSD = (
    "Data/StatDescriptions/passive_skill_stat_descriptions.csd",
    "Data/StatDescriptions/stat_descriptions.csd",
)
_UNIQUE = 3  # ModGenerationType.Unique

# Pale Sovereign's Demand 원문: 하급·중급 1개, 상급 (0-1)개. 클라이언트에 없는 아이템 정의다.
_AFFINITY_GROUPS = {
    "Lesser": (
        "lesser-affinity",
        ("Lesser Affinity", "하위 친화력", "アフィニティ (下級)"),
        "1",
    ),
    "Medium": (
        "moderate-affinity",
        ("Moderate Affinity", "중위 친화력", "アフィニティ (中級)"),
        "1",
    ),
    "Greater": (
        "greater-affinity",
        ("Greater Affinity", "상위 친화력", "アフィニティ (上級)"),
        "0-1",
    ),
}
_AFFINITY_HANDLERS = {
    "Lesser": "lesser_affinity",
    "Medium": "medium_affinity",
    "Greater": "greater_affinity",
}


def _poe2_mods(client: Mapping[str, Any]) -> list[dict[str, Any]]:
    stat_ids = [row["Id"] for row in table_rows(client, "Stats")]
    mods = []
    for row in table_rows(client, "Mods"):
        if row["GenerationType"] != _UNIQUE:
            continue
        stats = [
            (stat_ids[row[f"Stat{k}"]], row[f"Stat{k}Value"])
            for k in range(1, 9)
            if row[f"Stat{k}"] is not None
        ]
        mods.append({"id": row["Id"], "stats": stats})
    return mods


_LEGACY_STAT = re.compile(r"local_unique_mages_legacy_\d+")
_KEYSTONE_STAT = "local_vivisection_random_keystone_index"


def _legacy_stats(mods: Sequence[Mapping[str, Any]]) -> list[str]:
    return sorted(
        {
            stat
            for mod in mods
            for stat, _ in mod["stats"]
            if _LEGACY_STAT.fullmatch(stat)
        }
    )


def _poe2_stat_ids(client: Mapping[str, Any]) -> set[str]:
    stat_ids = [row["Id"] for row in table_rows(client, "Stats")]
    wanted = {stat_ids[row["Stat"]] for row in table_rows(client, "AffinityStats")}
    wanted.update(_legacy_stats(_poe2_mods(client)))
    wanted.add(_KEYSTONE_STAT)
    for row in table_rows(client, "Affinities"):
        wanted.update(
            stat_ids[row[f"Stat{k}"]]
            for k in range(1, 8)
            if row[f"Stat{k}"] is not None
        )
    for row in table_rows(client, "UniqueMagesLegacy"):
        wanted.update(stat_ids[s] for s in row["Stats"])
    passives = table_rows(client, "PassiveSkills")
    for row in table_rows(client, "PassiveKeystoneList"):
        wanted.update(stat_ids[s] for s in passives[row["Passive"]]["Stats"])
    return wanted


def build_poe2(client: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    stat_ids = [row["Id"] for row in table_rows(client, "Stats")]
    tags = [row["Id"] for row in table_rows(client, "Tags")]
    mods = _poe2_mods(client)
    tiers = table_rows(client, "AffinityTiers")
    types = table_rows(client, "AffinityTypes")
    affinities = table_rows(client, "Affinities")
    legacies = localized_rows(client, "UniqueMagesLegacy")
    keystones = localized_rows(client, "PassiveKeystoneList")
    passives = table_rows(client, "PassiveSkills")

    by_tier: dict[str, dict[int, dict]] = {}
    for row in affinities:
        tier = tiers[row["AffinityTier"]]["Id"]
        if row["Key"] in by_tier.setdefault(tier, {}):
            raise PoolError(f"{tier} 친화도 Key {row['Key']}가 중복됩니다")
        by_tier[tier][row["Key"]] = row

    def affinity_name(tier: str) -> Lookup:
        # 친화도 이름은 영어 Id뿐이다(Affinities에는 번역 표가 없다). 번역 틀에 그대로 넣는다.
        return lambda value, code: by_tier[tier][value]["Id"]

    def display(rows: Mapping[str, list[dict]]) -> Lookup:
        return lambda value, code: plain_text(rows[code][value - 1]["DisplayText"])

    lookups: dict[str, Lookup] = {
        handler: affinity_name(tier) for tier, handler in _AFFINITY_HANDLERS.items()
    }
    lookups["mages_legacy_index"] = display(legacies)
    lookups["passive_keystone_index"] = display(keystones)
    texts = StatTexts(client["csd"], lookups)

    # ---- Pale Sovereign's Demand
    selection = {
        tiers[row["AffinityTier"]]["Id"]: stat_ids[row["Stat"]]
        for row in table_rows(client, "AffinityStats")
    }
    if set(selection) != set(_AFFINITY_GROUPS) or set(by_tier) != set(_AFFINITY_GROUPS):
        raise PoolError(f"친화도 등급이 예상과 다릅니다: {sorted(selection)}")
    affinity_groups = []
    for tier, (key, titles, slots) in _AFFINITY_GROUPS.items():
        rows = by_tier[tier]
        count = next(t["AffinityCount"] for t in tiers if t["Id"] == tier)
        if len(rows) != count:
            raise PoolError(f"{tier}: 친화도 {len(rows)}개, 등급 표 {count}개")
        stat = selection[tier]
        _check_full_range(_unique_mod_ranges(mods, stat, "poe2"), list(rows), stat)
        options = []
        for number, row in sorted(rows.items()):
            bonus = [
                (stat_ids[row[f"Stat{k}"]], (row[f"Value{k}"], row[f"Value{k}"]))
                for k in range(1, 8)
                if row[f"Stat{k}"] is not None
            ]
            granted = [(stat, (number, number))]
            options.append(
                _option(
                    f"{key}:{number}",
                    {"en": row["Id"], "ko": None, "ja": None},
                    # 보너스는 장착 개수에 따라 차례로 열리는 단계라 같은 스탯이
                    # 다른 값으로 다시 나온다. 단계마다 따로 렌더링한다.
                    _all_langs(
                        lambda code, g=granted, b=bonus: (
                            texts.lines(g, code)
                            + [line for step in b for line in texts.lines([step], code)]
                        )
                    ),
                    [tags[types[row["AffinityType"]]["Tag"]]],
                )
            )
        affinity_groups.append(_group(key, titles, slots, options))

    # ---- Mageblood: 유산 4칸, 같은 유산이 여러 번 나올 수 있다.
    legacy_stats = _legacy_stats(mods)
    legacy_options = []
    for number, row in enumerate(legacies["en"], 1):
        line = [(legacy_stats[0], (number, number))]
        effect = [
            (stat_ids[s], (v, v))
            for s, v in zip(row["Stats"], row["StatValues"], strict=True)
        ]
        lines = _all_langs(
            lambda code: texts.lines(line, code) + texts.lines(effect, code)
        )
        legacy_options.append(
            _option(
                f"mages-legacy:{number}",
                {code: lines[code][0] for code in LANGS},
                lines,
                [],
            )
        )
    for stat in legacy_stats:
        _check_full_range(
            _unique_mod_ranges(mods, stat, "poe2"),
            range(1, len(legacy_options) + 1),
            stat,
        )
    mageblood = _group(
        "modifiers",
        ("Mage's Legacy", "마법사의 유산", "メイジの遺産"),
        str(len(legacy_stats)),
        legacy_options,
    )

    # ---- Flesh Crucible: 키스톤 1개(대가 모드는 PoB 풀을 그대로 쓴다)
    keystone_stat = _KEYSTONE_STAT
    _check_full_range(
        _unique_mod_ranges(mods, keystone_stat, "poe2"),
        range(1, len(keystones["en"]) + 1),
        keystone_stat,
    )
    keystone_options = []
    for number, row in enumerate(keystones["en"], 1):
        passive = passives[row["Passive"]]
        if len(passive["Stats"]) > 5:
            raise PoolError(f"{passive['Id']}: 스탯 값 열보다 스탯이 많습니다")
        effect = [
            (stat_ids[s], (passive[f"Stat{k}Value"], passive[f"Stat{k}Value"]))
            for k, s in enumerate(passive["Stats"], 1)
        ]
        name = [(keystone_stat, (number, number))]
        lines = _all_langs(
            lambda code: texts.lines(name, code) + texts.lines(effect, code)
        )
        keystone_options.append(
            _option(
                f"keystone:{number}",
                {code: lines[code][0] for code in LANGS},
                lines,
                [],
            )
        )
    keystone = _group(
        "keystone", ("Keystones", "핵심노드", "キーストーン"), "1", keystone_options
    )

    return {
        "pale-sovereigns-demand": affinity_groups,
        "mageblood": [mageblood],
        "flesh-crucible": [keystone],
    }


def extract_poe2(archive: Path, **runtime: Any) -> dict[str, list[dict[str, Any]]]:
    tables = read_client(
        "poe2", archive, tables=_POE2_TABLES, localized=_POE2_LOCALIZED, **runtime
    )
    client = read_client(
        "poe2",
        archive,
        tables={},
        csd_files=_POE2_CSD,
        stats=_poe2_stat_ids(tables),
        **runtime,
    )
    return build_poe2({"tables": tables["tables"], "csd": client["csd"]})


# ---------------------------------------------------------------- PoE 1

_POE1_TABLES = {
    "Stats": ("Id",),
    "Mods": (
        "Id",
        "GenerationType",
        *[f"StatsKey{k}" for k in range(1, 9)],
        *[f"Stat{k}{end}" for k in range(1, 9) for end in ("Min", "Max")],
    ),
    "IndexableSupportGems": ("Index", "Name"),
    "IndexableSkillGems": ("Index", "Name1"),
    "IndexableNonActiveSupportGems": ("Index", "Name"),
    "ClientStrings": ("Id", "Text"),
}
_POE1_LOCALIZED = (
    "IndexableSupportGems",
    "IndexableSkillGems",
    "IndexableNonActiveSupportGems",
    "ClientStrings",
)
_POE1_CSD = ("Metadata/StatDescriptions/stat_descriptions.csd",)
_POE1_STATS = (
    "local_random_support_gem_index",
    "local_random_support_gem_level",
    "local_random_support_gem_index_1",
    "local_random_support_gem_level_1",
    "random_skill_gem_level_+_index",
    "random_skill_gem_level_+_level",
    *[
        f"local_pearl_random_support_gem_{n}_{part}"
        for n in (1, 2)
        for part in ("slot_index", "index", "level")
    ],
)
# PoB Export/statdesc.lua와 같이 펄 부위 이름은 이 Id로 시작하는 ClientStrings 행 순서다.
_PEARL_SLOT = re.compile(r"PelagicPearlSlotType")


def _poe1_mods(client: Mapping[str, Any]) -> list[dict[str, Any]]:
    stat_ids = [row["Id"] for row in table_rows(client, "Stats")]
    mods = []
    for row in table_rows(client, "Mods"):
        if row["GenerationType"] != _UNIQUE:
            continue
        stats = [
            (stat_ids[row[f"StatsKey{k}"]], (row[f"Stat{k}Min"], row[f"Stat{k}Max"]))
            for k in range(1, 9)
            if row[f"StatsKey{k}"] is not None
        ]
        mods.append({"id": row["Id"], "stats": stats})
    return mods


def _by_index(
    rows: Mapping[str, list[dict]], column: str, what: str
) -> dict[int, dict[str, str]]:
    """Index 열로 언어별 이름을 묶는다. 번역 표의 같은 행이 같은 Index여야 한다."""
    names: dict[int, dict[str, str]] = {}
    for i, row in enumerate(rows["en"]):
        if any(rows[code][i]["Index"] != row["Index"] for code in LANGS):
            raise PoolError(f"{what}: 언어별 Index 순서가 다릅니다")
        if row["Index"] in names:
            raise PoolError(f"{what}: Index {row['Index']}가 중복됩니다")
        names[row["Index"]] = {
            code: plain_text(rows[code][i][column]) for code in LANGS
        }
    return names


def _client_strings(client: Mapping[str, Any], pattern: re.Pattern[str]) -> list[dict]:
    """ClientStrings는 Id로 짝짓는다(언어별 행 순서가 다를 수 있다)."""
    tables = {code: table_rows(client, "ClientStrings", code) for code in LANGS}
    ids = [row["Id"] for row in tables["en"] if pattern.match(row["Id"])]
    found = []
    for key in ids:
        texts = {}
        for code in LANGS:
            matches = [row["Text"] for row in tables[code] if row["Id"] == key]
            if len(matches) != 1:
                raise PoolError(
                    f"ClientStrings {key}: {code} 행이 {len(matches)}개입니다"
                )
            texts[code] = plain_text(matches[0])
        found.append(texts)
    if not found:
        raise PoolError(f"ClientStrings {pattern.pattern}: 행이 없습니다")
    return found


def _same_ranges(
    mods: Sequence[Mapping[str, Any]], stats: Sequence[str], what: str
) -> list[Value]:
    """그 스탯 묶음을 쓰는 고유 모드들이 모두 같은 범위를 굴리는지 확인한다."""
    found = {
        tuple(tuple(dict(mod["stats"])[stat]) for stat in stats)
        for mod in mods
        if all(stat in dict(mod["stats"]) for stat in stats)
    }
    if len(found) != 1:
        raise PoolError(f"{what}: 고유 모드 범위가 하나가 아닙니다 {sorted(found)}")
    return [tuple(v) for v in next(iter(found))]


def _pool_indices(names: Mapping[int, Any], value: Value, what: str) -> list[int]:
    low, high = int(value[0]), int(value[1])
    indices = [i for i in range(low, high + 1) if i in names]
    if len(indices) != high - low + 1:
        raise PoolError(f"{what}: 색인 {low}-{high} 중 표에 없는 번호가 있습니다")
    return indices


def build_poe1(client: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    mods = _poe1_mods(client)
    supports = _by_index(
        localized_rows(client, "IndexableSupportGems"), "Name", "IndexableSupportGems"
    )
    skills = _by_index(
        localized_rows(client, "IndexableSkillGems"), "Name1", "IndexableSkillGems"
    )
    pearl_gems = _by_index(
        localized_rows(client, "IndexableNonActiveSupportGems"),
        "Name",
        "IndexableNonActiveSupportGems",
    )
    slots = _client_strings(client, _PEARL_SLOT)

    def table(names: Mapping[int, Mapping[str, str]]) -> Lookup:
        return lambda value, code: names[value][code]

    lookups = {
        "display_indexable_support": table(supports),
        "display_indexable_skill": table(skills),
        "display_indexable_non_active_support": table(pearl_gems),
        "pelagic_pearl_slot": lambda value, code: slots[value - 1][code],
    }
    texts = StatTexts(client["csd"], lookups)

    # ---- Forbidden Shako / Replica Forbidden Shako: 저레벨·고레벨 보조 젬 각 1개
    shako_groups = []
    for key, titles, index_stat, level_stat in (
        (
            "low",
            ("Low-level supports", "저레벨 보조", "低レベルサポート"),
            "local_random_support_gem_index",
            "local_random_support_gem_level",
        ),
        (
            "high",
            ("High-level supports", "고레벨 보조", "高レベルサポート"),
            "local_random_support_gem_index_1",
            "local_random_support_gem_level_1",
        ),
    ):
        index_range, level = _same_ranges(mods, (index_stat, level_stat), key)
        options = []
        for index in _pool_indices(supports, index_range, key):
            stats = [(level_stat, level), (index_stat, (index, index))]
            options.append(
                _option(
                    f"{key}:{index}",
                    supports[index],
                    _all_langs(lambda code, s=stats: texts.lines(s, code)),
                    [],
                )
            )
        shako_groups.append(_group(key, titles, "1", options))

    # ---- Replica Dragonfang's Flight: 스킬 젬 1종의 레벨
    index_range, level = _same_ranges(
        mods,
        ("random_skill_gem_level_+_index", "random_skill_gem_level_+_level"),
        "skill",
    )
    skill_options = []
    for index in _pool_indices(skills, index_range, "skill"):
        stats = [
            ("random_skill_gem_level_+_level", level),
            ("random_skill_gem_level_+_index", (index, index)),
        ]
        skill_options.append(
            _option(
                f"skill:{index}",
                skills[index],
                _all_langs(lambda code, s=stats: texts.lines(s, code)),
                [],
            )
        )
    dragonfang = _group(
        "group-1", ("Skill gems", "스킬 젬", "スキルジェム"), "1", skill_options
    )

    # ---- Pearl of Tsoatha: 부위 × 보조 젬 2개
    pearl_ranges = [
        _same_ranges(
            mods,
            tuple(
                f"local_pearl_random_support_gem_{n}_{part}"
                for part in ("slot_index", "index", "level")
            ),
            f"pearl {n}",
        )
        for n in (1, 2)
    ]
    if pearl_ranges[0] != pearl_ranges[1]:
        raise PoolError(f"펄 두 칸의 범위가 다릅니다 {pearl_ranges}")
    slot_range, gem_range, level = pearl_ranges[0]
    if (int(slot_range[0]), int(slot_range[1])) != (1, len(slots)):
        raise PoolError(
            f"펄 부위 범위 {slot_range}가 부위 이름 {len(slots)}개와 다릅니다"
        )
    pearl_options = []
    for slot in range(1, len(slots) + 1):
        for index in _pool_indices(pearl_gems, gem_range, "pearl"):
            stats = [
                ("local_pearl_random_support_gem_1_slot_index", (slot, slot)),
                ("local_pearl_random_support_gem_1_index", (index, index)),
                ("local_pearl_random_support_gem_1_level", level),
            ]
            pearl_options.append(
                _option(
                    f"pearl:{slot}:{index}",
                    {
                        code: f"{slots[slot - 1][code]} / {pearl_gems[index][code]}"
                        for code in LANGS
                    },
                    _all_langs(lambda code, s=stats: texts.lines(s, code)),
                    [slots[slot - 1]["en"]],
                )
            )
    pearl = _group(
        "modifiers", ("Modifiers", "부여 옵션", "モッド"), "2", pearl_options
    )

    return {
        "forbidden-shako": shako_groups,
        "replica-forbidden-shako": shako_groups,
        "replica-dragonfangs-flight": [dragonfang],
        "pearl-of-tsoatha": [pearl],
    }


def extract_poe1(archive: Path, **runtime: Any) -> dict[str, list[dict[str, Any]]]:
    tables = read_client(
        "poe1", archive, tables=_POE1_TABLES, localized=_POE1_LOCALIZED, **runtime
    )
    client = read_client(
        "poe1", archive, tables={}, csd_files=_POE1_CSD, stats=_POE1_STATS, **runtime
    )
    return build_poe1({"tables": tables["tables"], "csd": client["csd"]})


# ---------------------------------------------------------------- 진입점


def validate(data: Mapping[str, Any]) -> None:
    """Codex의 db_item_mod_pools가 받아들이는 형식과 같은지 확인한다."""
    for game, items in data.items():
        if game not in ("poe1", "poe2") or not isinstance(items, dict):
            raise PoolError(f"{game}: 게임 키가 올바르지 않습니다")
        for item_id, groups in items.items():
            seen = set()
            for group in groups:
                if group["source"] != "client_ggpk" or group["id"] in seen:
                    raise PoolError(f"{game}/{item_id}/{group['id']}: 그룹 형식")
                seen.add(group["id"])
                option_ids = [o["id"] for o in group["options"]]
                if len(set(option_ids)) != len(option_ids):
                    raise PoolError(f"{game}/{item_id}/{group['id']}: 옵션 id 중복")
                for option in group["options"]:
                    for field in ("lines", "linesKo", "linesJa"):
                        if not option[field] or not all(option[field]):
                            raise PoolError(f"{option['id']}: {field}가 비었습니다")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--poe2-archive", type=Path)
    parser.add_argument("--poe1-archive", type=Path)
    parser.add_argument(
        "--runtime-dir", type=Path, default=ggpk_runtime.DEFAULT_RUNTIME_DIR
    )
    parser.add_argument("--schema", type=Path)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    runtime = {"runtime_dir": args.runtime_dir, "schema": args.schema}
    try:
        archives = {
            game: ggpk_runtime.discover_client_archive(game, override)
            for game, override in (
                ("poe2", args.poe2_archive),
                ("poe1", args.poe1_archive),
            )
        }
        if missing := [game for game, path in archives.items() if path is None]:
            raise ggpk_runtime.GgpkRuntimeError(
                f"클라이언트 아카이브를 찾지 못했습니다: {missing}"
            )
        data = {
            "poe2": extract_poe2(archives["poe2"], **runtime),
            "poe1": extract_poe1(archives["poe1"], **runtime),
        }
        validate(data)
        ggpk_runtime.write_json(args.out, data, indent=1, newline=True)
    except (
        ggpk_runtime.GgpkRuntimeError,
        subprocess.CalledProcessError,
        OSError,
        PoolError,
    ) as error:
        parser.exit(1, f"{error}\n")
    for game, items in data.items():
        for item_id, groups in items.items():
            sizes = ", ".join(f"{g['id']} {len(g['options'])}" for g in groups)
            print(f"{game}/{item_id}: {sizes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
