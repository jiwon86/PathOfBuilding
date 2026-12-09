"""Pair published Korean and English game text by source identity."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
import re
from typing import Any

from pob_ai.games import GameId

from .localization_templates import INDEXED_SLOT, valid_stat_template

_TRADE_EN = "https://www.pathofexile.com"
_TRADE_KO = "https://poe.kakaogames.com"
_REPOE = "https://repoe-fork.github.io"
_GAME_DATA = "https://raw.githubusercontent.com/west-duo/poe-game-data/master"
_HANGUL = re.compile(r"[가-힣]")
_NODE_HASH = re.compile(r"[a-z_]+\.stat_(\d+)\|(\d{1,5})\Z")
_RADIUS_EN = re.compile(
    r"(?:Passive Skills|Passives) in Radius of (.+?) can be Allocated\b"
)
_RADIUS_KO = re.compile(r"반경 (.+?) 내 패시브 스킬")
_ALLOCATES_EN = re.compile(r"Allocates (.+)\Z")
_ALLOCATES_KO = re.compile(r"할당 (.+)\Z")
_LINK = re.compile(r"\[([^\[\]|]+)(?:\|([^\[\]]+))?\]")
_FIELDS = ("nodesById", "nodeNames", "classes", "gems", "items", "stats", "gemText")

FetchJSON = Callable[[str], Any]
ParsePair = Callable[[Any, Any], dict[str, dict[str, Any]]]


class LocalizationSourceError(ValueError):
    """The configured upstream sources did not provide a usable dictionary."""


def _name(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return _LINK.sub(lambda match: match[2] or match[1], value).strip()


def _translated(before: Any, after: Any) -> tuple[str, str] | None:
    en, ko = _name(before), _name(after)
    if en and en != ko and _HANGUL.search(ko):
        return en, ko
    return None


def _unique_pairs(pairs: Iterable[tuple[str, str]]) -> dict[str, str]:
    result: dict[str, str] = {}
    ambiguous: set[str] = set()
    for en, ko in pairs:
        if en in result and result[en] != ko:
            ambiguous.add(en)
        result[en] = ko
    return {en: ko for en, ko in result.items() if en not in ambiguous}


def _same_ids(
    en: dict[str, Any], ko: dict[str, Any]
) -> Iterator[tuple[str, dict[str, Any], dict[str, Any]]]:
    for key, left in en.items():
        right = ko.get(key)
        if isinstance(left, dict) and isinstance(right, dict):
            yield key, left, right


def _field_pairs(
    en: dict[str, Any], ko: dict[str, Any], field: str
) -> Iterator[tuple[str, str]]:
    for _, left, right in _same_ids(en, ko):
        if pair := _translated(left.get(field), right.get(field)):
            yield pair


def _trade_entries(payload: Any) -> Iterator[tuple[str, dict[str, Any]]]:
    groups = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(groups, list):
        raise LocalizationSourceError("Invalid trade dictionary groups")
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("id"), str):
            continue
        entries = group.get("entries")
        if not isinstance(entries, list):
            continue
        for item in entries:
            if isinstance(item, dict):
                yield group["id"], item


def _trade_index(payload: Any, *, items: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {}
    duplicates: set[str] = set()
    for group, entry in _trade_entries(payload):
        row_id = entry.get("id")
        if items and row_id is None:
            # The trade item search identifies maps with a numeric type and a discriminator.
            item_type, disc = entry.get("type"), entry.get("disc")
            if (
                isinstance(item_type, str)
                and item_type.isdecimal()
                and isinstance(disc, str)
            ):
                row_id = f"{disc}|{item_type}"
        if not isinstance(row_id, str) or not row_id:
            continue
        key = f"{group}/{row_id}"
        if key in result and result[key] != entry:
            duplicates.add(key)
        result[key] = entry
    return {key: value for key, value in result.items() if key not in duplicates}


def _parse_trade_items(en: Any, ko: Any, *, static: bool = False) -> dict[str, Any]:
    index_en, index_ko = (
        _trade_index(en, items=not static),
        _trade_index(ko, items=not static),
    )
    pairs: dict[str, list[tuple[str, str]]] = {"gems": [], "items": []}
    for key, left, right in _same_ids(index_en, index_ko):
        group = key.split("/", 1)[0]
        dest = "gems" if group in {"gem", "LineageSupportGems"} else "items"
        for field in ("text", "name", "type") if not static else ("text",):
            if pair := _translated(left.get(field), right.get(field)):
                pairs[dest].append(pair)
    return {key: _unique_pairs(values) for key, values in pairs.items()}


def _parse_trade_stats(en: Any, ko: Any) -> dict[str, Any]:
    names: list[tuple[str, str]] = []
    ids: dict[str, dict[str, str]] = {}
    stats: list[tuple[str, str]] = []
    for _, left, right in _same_ids(_trade_index(en), _trade_index(ko)):
        if not (pair := _translated(left.get("text"), right.get("text"))):
            continue
        source, target = pair
        count = source.count("#")
        # Trade provides no slot indices. Two or more numbers can change order in localization.
        if count <= 1 and count == target.count("#"):
            stats.append(pair)
        match = _NODE_HASH.fullmatch(left["id"])
        if match is None:
            continue
        stat, node_id = match.groups()
        if stat == "2954116742":
            name_en, name_ko = (
                _ALLOCATES_EN.fullmatch(source),
                _ALLOCATES_KO.fullmatch(target),
            )
        elif stat == "2422708892":
            name_en, name_ko = _RADIUS_EN.match(source), _RADIUS_KO.match(target)
        else:
            continue
        if name_en and name_ko:
            names.append((name_en[1], name_ko[1]))
            ids[node_id] = {"name": name_ko[1], "en": name_en[1]}
    return {
        "nodesById": ids,
        "nodeNames": _unique_pairs(names),
        "stats": _unique_pairs(stats),
    }


def _parse_repoe_tree(en: Any, ko: Any) -> dict[str, Any]:
    en_nodes = en.get("passives") if isinstance(en, dict) else None
    ko_nodes = ko.get("passives") if isinstance(ko, dict) else None
    if not isinstance(en_nodes, dict) or not isinstance(ko_nodes, dict):
        raise LocalizationSourceError("Invalid RePoE passive tree")
    ids, names = {}, []
    for key, left, right in _same_ids(en_nodes, ko_nodes):
        if left.get("id") != right.get("id") or left.get("hash") != right.get("hash"):
            continue
        if pair := _translated(left.get("name"), right.get("name")):
            names.append(pair)
            ids[key] = {"name": pair[1], "en": pair[0]}
    return {"nodesById": ids, "nodeNames": _unique_pairs(names)}


def _parse_repoe_names(
    en: Any, ko: Any, *, field: str, output: str, id_field: str | None = None
) -> dict[str, Any]:
    def group(entries: Any) -> dict[str, Any]:
        if id_field is None and isinstance(entries, dict):
            return entries
        values = entries.values() if isinstance(entries, dict) else entries
        if id_field is None or not isinstance(entries, (list, dict)):
            raise LocalizationSourceError("Invalid RePoE name dictionary")
        pairs: dict[str, Any] = {}
        duplicates: set[str] = set()
        for entry in values:
            key = entry.get(id_field) if isinstance(entry, dict) else None
            if isinstance(key, str) and isinstance(entry.get(field), str):
                if key in pairs and pairs[key].get(field) != entry[field]:
                    duplicates.add(key)
                pairs[key] = entry
        return {key: entry for key, entry in pairs.items() if key not in duplicates}

    return {output: _unique_pairs(_field_pairs(group(en), group(ko), field))}


def _gem_texts(pairs: Iterable[tuple[str, str]]) -> dict[str, str]:
    # The web client collapses whitespace for exact lookup and retains the Korean text as displayed.
    return _unique_pairs(
        (" ".join(en.split()), ko.replace("\r\n", "\n")) for en, ko in pairs
    )


def _parse_repoe_gems(en: Any, ko: Any) -> dict[str, Any]:
    if not isinstance(en, dict) or not isinstance(ko, dict):
        raise LocalizationSourceError("Invalid RePoE gem dictionary")
    descriptions: list[tuple[str, str]] = []
    for _, left, right in _same_ids(en, ko):
        base_item = left.get("base_item")
        if (
            isinstance(base_item, dict)
            and base_item.get("experience_type") == "GemProgressionPlayTest"
        ):
            # Development gems can reuse a playable gem's English text with different localization.
            continue
        left_skill, right_skill = left.get("active_skill"), right.get("active_skill")
        if (
            isinstance(left_skill, dict)
            and isinstance(right_skill, dict)
            and isinstance(left_skill.get("id"), str)
            and left_skill["id"] == right_skill.get("id")
            and (
                pair := _translated(
                    left_skill.get("description"), right_skill.get("description")
                )
            )
        ):
            descriptions.append(pair)
        left_support, right_support = left.get("support_gem"), right.get("support_gem")
        if (
            left.get("is_support") is True
            and right.get("is_support") is True
            and isinstance(left_support, dict)
            and isinstance(right_support, dict)
            and (
                pair := _translated(
                    left_support.get("support_text"), right_support.get("support_text")
                )
            )
        ):
            descriptions.append(pair)
    return {
        "gems": _unique_pairs(_field_pairs(en, ko, "display_name")),
        "gemText": _gem_texts(descriptions),
    }


def _repoe_stat_index(data: Any, language: str) -> dict[str, dict[str, Any]]:
    if not isinstance(data, list):
        raise LocalizationSourceError("Invalid RePoE stat dictionary")
    entries: dict[str, dict[str, Any]] = {}
    duplicates: set[str] = set()
    for item in data:
        if not isinstance(item, dict) or not isinstance(item.get("ids"), list):
            continue
        values = item.get(language)
        if not isinstance(values, list):
            continue
        for variant in values:
            if not isinstance(variant, dict):
                continue
            key = json.dumps(
                [item["ids"], variant.get("condition"), variant.get("index_handlers")],
                sort_keys=True,
            )
            if key in entries and entries[key].get("string") != variant.get("string"):
                duplicates.add(key)
            entries[key] = variant
    return {key: value for key, value in entries.items() if key not in duplicates}


def _parse_repoe_stats(en: Any, ko: Any) -> dict[str, Any]:
    pairs: list[tuple[str, str]] = []
    for _, left, right in _same_ids(
        _repoe_stat_index(en, "English"), _repoe_stat_index(ko, "Korean")
    ):
        if not (pair := _translated(left.get("string"), right.get("string"))):
            continue
        source = _repoe_indexed_text(pair[0], left.get("format"))
        target = _repoe_indexed_text(pair[1], right.get("format"))
        if source is not None and target is not None:
            pairs.append((source, target))
    return {"stats": _indexed_stat_dictionary(pairs)}


def _repoe_indexed_text(text: str, slots: Any) -> str | None:
    allowed = (
        {
            str(i): slot.removesuffix("#")
            for i, slot in enumerate(slots)
            if slot in ("#", "+#")
        }
        if isinstance(slots, list)
        else {}
    )
    if set(INDEXED_SLOT.findall(text)) - allowed.keys():
        return None
    return INDEXED_SLOT.sub(lambda match: allowed[match[1]] + match[0], text)


def _indexed_stat_pair(en: str, ko: str) -> tuple[str, str] | None:
    """Express the Korean slots in terms of English left-to-right captures."""
    if not en or not _HANGUL.search(ko) or "#" in en or "#" in ko:
        return None
    order_en = INDEXED_SLOT.findall(en)
    order_ko = INDEXED_SLOT.findall(ko)
    positions = {index: pos for pos, index in enumerate(order_en)}
    if len(positions) != len(order_en) or sorted(order_en) != sorted(order_ko):
        return None
    source = INDEXED_SLOT.sub("#", en)
    if not positions:
        if any(char in source or char in ko for char in "{}"):
            return None
        return source, ko
    if order_en == order_ko:
        target = INDEXED_SLOT.sub("#", ko)
    else:
        target = INDEXED_SLOT.sub(lambda match: f"{{{positions[match[1]]}}}", ko)
    return (source, target) if valid_stat_template(source, target) else None


def _indexed_stat_dictionary(pairs: Iterable[tuple[str, str]]) -> dict[str, str]:
    full: list[tuple[str, str]] = []
    fragments: list[tuple[str, str]] = []
    for en, ko in pairs:
        if pair := _indexed_stat_pair(en, ko):
            full.append(pair)
        en_lines, ko_lines = en.splitlines(), ko.splitlines()
        if len(en_lines) == len(ko_lines) and len(en_lines) > 1:
            for left, right in zip(en_lines, ko_lines, strict=True):
                # Reuse a line only if both languages carry the same indexed values on that line.
                if pair := _indexed_stat_pair(left.strip(), right.strip()):
                    fragments.append(pair)
    full_sources = {en for en, _ in full}
    return {
        **_unique_pairs(full),
        **_unique_pairs(pair for pair in fragments if pair[0] not in full_sources),
    }


def _export_pairs(data: Any) -> Iterator[tuple[str, str]]:
    if not isinstance(data, dict):
        raise LocalizationSourceError("Invalid exported dictionary")
    for ko, values in data.items():
        for en in values if isinstance(values, list) else (values,):
            if pair := _translated(en, ko):
                yield pair


def _parse_export_stats(data: Any) -> dict[str, Any]:
    pairs: list[tuple[str, str]] = []
    for en, ko in _export_pairs(data):
        indexes = INDEXED_SLOT.findall(en)
        count = len(indexes)
        if (
            ko.count("#") != count
            or set(indexes) != {str(index) for index in range(count)}
            or "{" in ko
            or "}" in ko
        ):
            continue
        # The export uses anonymous Korean slots in the source's numeric index order.
        slots = (f"{{{index}}}" for index in range(count))
        target = re.sub("#", lambda _: next(slots), ko)
        pairs.append((en, target))
    return {"stats": _indexed_stat_dictionary(pairs)}


def _parse_export_names(data: Any, *, output: str) -> dict[str, Any]:
    return {output: _unique_pairs(_export_pairs(data))}


def _parse_export_gem_texts(data: Any) -> dict[str, Any]:
    return {"gemText": _gem_texts(_export_pairs(data))}


def _export_entries(data: Any, field: str) -> Iterator[dict[str, Any]]:
    rows = data.get(field) if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise LocalizationSourceError(f"Invalid exported {field} dictionary")
    yield from (row for row in rows if isinstance(row, dict))


def _export_name(row: dict[str, Any]) -> tuple[str, str] | None:
    name = row.get("name")
    return (
        _translated(name.get("en"), name.get("kr")) if isinstance(name, dict) else None
    )


def _parse_export_classes(data: Any) -> dict[str, Any]:
    pairs = []
    for row in _export_entries(data, "classes"):
        if pair := _export_name(row):
            pairs.append(pair)
        if isinstance(entries := row.get("ascendancies"), list):
            for ascendancy in entries:
                if isinstance(ascendancy, dict) and (pair := _export_name(ascendancy)):
                    pairs.append(pair)
    return {"classes": _unique_pairs(pairs)}


def _parse_export_passives(data: Any) -> dict[str, Any]:
    ids: dict[str, dict[str, str]] = {}
    names = []
    for row in _export_entries(data, "passives"):
        if not (pair := _export_name(row)):
            continue
        names.append(pair)
        if type(graph_id := row.get("graphId")) is int and 0 < graph_id < 65536:
            ids[str(graph_id)] = {"name": pair[1], "en": pair[0]}
    return {"nodesById": ids, "nodeNames": _unique_pairs(names)}


def build_online_dictionary(game: GameId, fetch_json: FetchJSON) -> dict[str, Any]:
    """Use real translated rows only, leaving unmatched names available in English."""
    trade = "trade2" if game == "poe2" else "trade"
    tasks: list[tuple[str, Callable[[], dict[str, Any]]]] = []

    def add_pair(source: str, en: str, ko: str, parser: ParsePair) -> None:
        tasks.append((source, lambda: parser(fetch_json(en), fetch_json(ko))))

    def add_export(source: str, parser: Callable[[Any], dict[str, Any]]) -> None:
        url = f"{_GAME_DATA}/{game}/{source}.json"
        tasks.append((f"poe-game-data-ko/{source}", lambda: parser(fetch_json(url))))

    for file, parser in (
        ("stats", _parse_trade_stats),
        ("static", partial(_parse_trade_items, static=True)),
        ("items", _parse_trade_items),
    ):
        route = f"/api/{trade}/data/{file}"
        add_pair(f"kakao-{trade}/{file}", _TRADE_EN + route, _TRADE_KO + route, parser)
    if game == "poe1":
        for file, parser in (
            ("passive_skill_trees/Default", _parse_repoe_tree),
            (
                "characters",
                partial(
                    _parse_repoe_names,
                    field="name",
                    output="classes",
                    id_field="metadata_id",
                ),
            ),
            ("gems", _parse_repoe_gems),
            ("base_items", partial(_parse_repoe_names, field="name", output="items")),
            (
                "uniques",
                partial(
                    _parse_repoe_names, field="name", output="items", id_field="id"
                ),
            ),
            ("stat_translations", _parse_repoe_stats),
        ):
            route = f"/{file}.min.json"
            add_pair(
                f"repoe-korean/{file}",
                _REPOE + route,
                _REPOE + "/Korean" + route,
                parser,
            )
    else:
        add_export("passives", _parse_export_passives)
        add_export("dict/gem-descriptions", _parse_export_gem_texts)
        add_export("dict/gem-labels", _parse_export_gem_texts)
    for file, output in (
        ("gems", "gems"),
        ("items", "items"),
        ("uniques", "items"),
        ("currency", "items"),
    ):
        add_export(f"dict/{file}", partial(_parse_export_names, output=output))
    add_export("classes", _parse_export_classes)
    add_export("dict/stats", _parse_export_stats)
    add_export("stat-variants", _parse_export_stats)
    if game == "poe2":
        for source in ("dict/skill-stats", "skill-stat-variants", "dict/augment-stats"):
            add_export(source, _parse_export_stats)
    for source in (
        "stats-extra",
        "stats-extra-variants",
        "composed",
        "composed-variants",
    ):
        add_export(source, _parse_export_stats)

    translated: dict[str, dict[str, Any]] = {field: {} for field in _FIELDS}
    sources: list[str] = []
    unavailable: list[str] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = [(source, pool.submit(loader)) for source, loader in tasks]
        for source, future in pending:
            try:
                pair = future.result()
            except (OSError, ValueError):
                unavailable.append(source)
                continue
            if any(pair.values()):
                sources.append(source.split("/", 1)[0])
                for field, entries in pair.items():
                    for key, value in entries.items():
                        translated[field].setdefault(key, value)
    if not sources:
        raise LocalizationSourceError(
            "No Korean localization source returned matching entries"
        )
    stats = translated.pop("stats")
    exact = {en: ko for en, ko in stats.items() if "#" not in en}

    def exact_key(text: str) -> str:
        return " ".join(text.split()).lower().removesuffix(".")

    known = {exact_key(en) for en in exact}
    for en, ko in translated.pop("gemText").items():
        key = exact_key(en)
        if key not in known:
            exact[en] = ko
            known.add(key)
    return {
        **translated,
        "sources": list(dict.fromkeys(sources)),
        "unavailableSources": unavailable,
        "exactStats": exact,
        "statTemplates": [
            {"en": en, "ko": ko} for en, ko in stats.items() if "#" in en
        ],
    }
