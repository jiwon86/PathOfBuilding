"""고유 아이템 원문에서 패치 이력과 실제로 고를 수 있는 옵션을 분리한다."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
import json
from pathlib import Path
import re
from typing import Any

from pob_ai.games import GameId

_CLIENT_DATA = Path(__file__).with_name("data") / "db_random_mod_pools.json"
_PATCH = re.compile(r"(?:Current|(?:Pre[ .])?\d+(?:\.\d+)+[a-z]?\.?)", re.I)
_LEGACY = re.compile(r"\bPre[ .]\d+\.\d+", re.I)
_TAGGED = re.compile(r"^((?:\{[^{}]*\})+)(.+)$")
_SELECTOR = re.compile(r"\{(variant|group|version|base):([\d, ]+)\}")
_ALT = re.compile(r"Has Alt Variant(?: \w+)?: true")
_PLACEHOLDERS = {
    "None",
    "Everything (QoL Test Variant)",
    "One Modifier remaining",
    "Two Modifiers remaining",
}

_TITLES = {
    "modifiers": ("Modifiers", "부여 옵션", "モッド"),
    "prefix": ("Prefixes", "접두어", "プレフィックス"),
    "suffix": ("Suffixes", "접미어", "サフィックス"),
    "penalty": ("Penalties", "불이익", "ペナルティ"),
    "keystone": ("Keystones", "핵심노드", "キーストーン"),
    "skill": ("Granted skills", "부여 스킬", "付与スキル"),
    "desecrated": ("Desecrated modifiers", "모독 속성", "冒涜モッド"),
    "resistance": ("Maximum resistances", "최대 저항", "最大耐性"),
    "level": ("Skill levels", "스킬 레벨", "スキルレベル"),
    "base": ("Ring bases", "반지 베이스", "指輪のベース"),
    "charge": ("Charges", "충전", "チャージ"),
    "templar": ("High Templars", "고위 템플러", "ハイテンプラー"),
    "devotion": ("Devotion", "헌신", "献身"),
    "veiled": ("Veiled modifiers", "장막 속성", "ヴェールモッド"),
    "on-kill": ("Recovery on kill", "처치 시 회복", "撃破時の回復"),
    "low": ("Low-level supports", "저레벨 보조", "低レベルサポート"),
    "high": ("High-level supports", "고레벨 보조", "高レベルサポート"),
    "sockets": ("Abyssal sockets", "심연 홈", "アビスソケット"),
    "murderous": ("Murderous Eye", "살인적인 눈", "マーダラスアイ"),
    "searching": ("Searching Eye", "탐색하는 눈", "サーチングアイ"),
}


def _pool(key: str, slots: str | None, source: str) -> dict[str, Any]:
    if key.startswith("group-"):
        number = key.removeprefix("group-")
        titles = (f"Group {number}", f"옵션 그룹 {number}", f"グループ {number}")
    elif key.startswith("equipped-"):
        count = key.removeprefix("equipped-")
        titles = (f"{count} items equipped", f"{count}개 장착", f"{count}個装備")
    else:
        titles = _TITLES[key]
    return {
        "id": key,
        "titleEn": titles[0],
        "titleKo": titles[1],
        "titleJa": titles[2],
        "slotRange": slots,
        "source": source,
        "options": [],
    }


def _option(
    key: str, label: str, lines: list[str], tags: list[str], legacy: bool
) -> dict[str, Any]:
    return {
        "id": key,
        "label": label,
        "labelKo": None,
        "labelJa": None,
        "lines": lines,
        "linesKo": None,
        "linesJa": None,
        "tags": tags,
        "legacy": legacy,
    }


def _group(
    item_id: str, label: str, groups: tuple[int, ...], slots: int
) -> tuple[str, str | None]:
    # 같은 옵션이 여러 슬롯에 들어가는 {group:1,2}는 하나의 풀이다.
    if groups:
        return "group-" + "-".join(map(str, groups)), str(len(groups))
    # 구형 PoB 포맷은 서로 독립된 선택도 한 Variant 목록에 직렬화한다.
    if item_id == "heart-of-the-well":
        return ("prefix" if label.startswith("Prefix ") else "suffix"), "2"
    if item_id == "flesh-crucible":
        return ("penalty" if " less " in label else "keystone"), "1"
    if item_id == "sunsplinter":
        return ("resistance" if label.startswith("Max Res:") else "level"), "1"
    if item_id == "the-unborn-lich":
        return ("skill" if label.startswith("His ") else "desecrated"), None
    if item_id == "precursors-emblem":
        return ("charge", "3") if " - " in label else ("base", "1")
    if item_id == "militant-faith":
        return (
            ("templar", "1") if re.search(r" \((?!Pre )", label) else ("devotion", "2")
        )
    if item_id == "tombfist":
        if label.startswith("Murderous:"):
            return "murderous", "1"
        if label.startswith("Searching:"):
            return "searching", "1"
        return "sockets", "1"
    if item_id == "cinderswallow-urn":
        return ("on-kill" if label.endswith(" on Kill") else "veiled"), "1"
    if item_id in ("forbidden-shako", "replica-forbidden-shako"):
        return ("low" if label.endswith("(Low Level)") else "high"), "1"
    if item_id == "bound-by-destiny":
        threshold = re.search(r" (\d+):", label)
        if threshold:
            return f"equipped-{threshold[1]}", "1"
    if item_id == "morior-invictus":
        # 첫 슬롯은 방어 수치의 버전 선택에 사용된다.
        return "modifiers", str(slots - 1) if slots > 1 else None
    if item_id in ("watchers-eye", "the-balance-of-terror"):
        return "modifiers", "2-3"
    if item_id == "the-covetous-dark":
        return "modifiers", "0-2"
    if item_id == "triumvirate-authority":
        return "modifiers", "3-4"
    if item_id == "voranas-march":
        return "modifiers", None
    return "modifiers", str(slots)


def _tags(item_id: str, label: str) -> list[str]:
    if item_id in ("heart-of-the-well", "grip-of-kulemak", "bound-by-destiny"):
        return [label.partition(" ")[0]]
    if item_id in ("forbidden-flame", "forbidden-flesh") and label.startswith("("):
        return [label[1:].partition(")")[0]]
    for separator in (": ", " - ", " / "):
        if separator in label:
            return [label.partition(separator)[0]]
    return []


def _effect_label(item_id: str, label: str, effects: list[str]) -> str:
    # PoB에 남은 이전 버전의 라벨보다 실제 옵션 수치와 상태 이상을 우선한다.
    if item_id == "sunsplinter" and label.startswith("Level:"):
        levels = [
            re.fullmatch(r"\+(\d+) to Level of all (\w+) Skills", s) for s in effects
        ]
        if all(levels):
            return "Level: " + ", ".join(f"{m[1]} {m[2]}" for m in levels if m)
    if (
        item_id == "the-unborn-lich"
        and label == "Spell Physical Damage and Bleed Chance"
        and any("Pin Buildup" in line for line in effects)
    ):
        return "Spell Physical Damage and Pin Buildup"
    return label


def _variant_pools(
    detail: Mapping[str, Any], extra_lines: Mapping[str, list[str]]
) -> list[dict[str, Any]]:
    item_id = detail["id"]
    raw = detail["item"].get("raw") or ""
    if "Variant:" not in raw:
        return []
    rows = raw.splitlines()
    labels = [
        s.removeprefix("Variant: ").strip() for s in rows if s.startswith("Variant: ")
    ]
    if not any(not _PATCH.fullmatch(label) for label in labels):
        return []
    versions = [s[9:] for s in rows if s.startswith("Version: ")]
    current = versions.index("Current") + 1 if "Current" in versions else len(versions)
    # Base Variant 단독 선택은 룬 제작 베이스 교체다. 고유 옵션에 더하지 않는다.
    bases = [s[14:] for s in rows if s.startswith("Base Variant: ")]
    regular = bases.index("Regular Base") + 1 if "Regular Base" in bases else 1
    slots = 1 + sum(1 for s in rows if _ALT.fullmatch(s))
    previews = {v["index"]: v["label"] for v in detail.get("variants", ())}
    lines: dict[int, list[str]] = defaultdict(list)
    old: dict[int, list[str]] = defaultdict(list)
    groups: dict[int, tuple[int, ...]] = {}
    # 이 머리글 앞의 {variant:...}는 베이스 이름이다(Precursor's Emblem 등).
    start = next((i + 1 for i, s in enumerate(rows) if s.startswith("Implicits:")), 0)
    for row in rows[start:]:
        if "{variant:" not in row:
            continue
        match = _TAGGED.match(row)
        if not match:
            continue
        selectors = {
            name: tuple(int(n) for n in ids.split(","))
            for name, ids in _SELECTOR.findall(match[1])
        }
        if "base" in selectors and regular not in selectors["base"]:
            continue
        target = (
            old
            if "version" in selectors and current not in selectors["version"]
            else lines
        )
        for index in selectors.get("variant", ()):
            # Against the Darkness에는 실제 라벨이 없는 번호 28이 함께 기록된다.
            if 1 <= index <= len(labels):
                target[index].append(match[2])
                if "group" in selectors:
                    groups[index] = selectors["group"]

    # PoB의 The Dark Monarch 원문은 마지막 두 미니언에 같은 번호를 쓴다.
    if (
        item_id == "the-dark-monarch"
        and labels[-2:] == ["Living Lightning", "Holy Armaments"]
        and not lines[len(labels)]
    ):
        previous = lines[len(labels) - 1]
        lines[len(labels)] = [s for s in previous if "Holy Armaments" in s]
        lines[len(labels) - 1] = [s for s in previous if "Holy Armaments" not in s]
        previews.pop(len(labels) - 1, None)
        previews.pop(len(labels), None)

    result: dict[str, dict[str, Any]] = {}
    for index, label in enumerate(labels, 1):
        if _PATCH.fullmatch(label) or label in _PLACEHOLDERS:
            continue
        effects = extra_lines.get(label) or lines[index] or old[index]
        if not effects:
            continue
        legacy = bool(_LEGACY.search(label)) or not lines[index]
        label = _effect_label(item_id, label, effects)
        key, count = _group(item_id, label, groups.get(index, ()), slots)
        if key not in result:
            result[key] = _pool(key, count, "pob_variant")
        option = _option(f"v:{index}", label, effects, _tags(item_id, label), legacy)
        if previews.get(index) == label:
            option["variantIndex"] = index
        result[key]["options"].append(option)
    return list(result.values())


def pob_mod_pools(
    detail: Mapping[str, Any], exported: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """PoB의 변형 목록과 별도 제작 선택지를 상세 응답 형식으로 변환한다."""
    pools = _variant_pools(detail, exported.get("variantLines") or {})
    for special in exported.get("specialModPools", ()):
        pool = _pool(special["id"], special["slotRange"], "pob_special")
        pool["options"] = [
            _option(o["id"], o["label"], o["lines"], o["tags"], False)
            for o in special["options"]
        ]
        pools.append(pool)
    return pools


def _client_pools(game: GameId) -> dict[str, list[dict[str, Any]]] | None:
    if not _CLIENT_DATA.is_file():
        return None
    data = json.loads(_CLIENT_DATA.read_bytes())
    if not isinstance(data, dict) or not isinstance(data.get(game, {}), dict):
        raise ValueError(f"{_CLIENT_DATA}의 {game} 옵션 풀 형식이 올바르지 않습니다")
    if game not in data:
        return None
    items = data[game]
    for item_id, groups in items.items():
        seen: set[str] = set()
        if not isinstance(groups, list):
            raise ValueError(f"{game}/{item_id} 옵션 풀은 목록이어야 합니다")
        for group in groups:
            if (
                group["source"] != "client_ggpk"
                or group["id"] in seen
                or not isinstance(group["options"], list)
                or not group["options"]
            ):
                raise ValueError(f"{game}/{item_id}의 클라이언트 옵션 풀을 확인하세요")
            seen.add(group["id"])
    return items


def _merge_pools(
    detail: Mapping[str, Any], client: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    previous = detail.get("modPools", [])
    if client is None:
        return previous
    # 보충 파일에서 삭제된 그룹은 남기지 않는다. 덮어썼던 PoB 선택지는
    # 원문에서 복원하고 기존 엔진이 확장한 줄은 유지한다.
    groups: dict[str, dict[str, Any]] = {}
    if any(pool["source"] == "client_ggpk" for pool in previous):
        groups = {pool["id"]: pool for pool in _variant_pools(detail, {})}
    for pool in previous:
        if pool["source"] != "client_ggpk":
            groups[pool["id"]] = pool
    for pool in client:
        groups[pool["id"]] = pool
    return list(groups.values())


def attach_mod_pools(
    game: GameId,
    index: Mapping[str, list[dict[str, Any]]],
    details: Mapping[str, dict[str, dict[str, Any]]],
) -> None:
    """동일 그룹은 클라이언트 데이터로 교체하고 주얼과 목록에 반영한다."""
    client = _client_pools(game)
    counts: dict[str, int] = {}
    for row in index["items"]:
        if row.get("kind") != "unique":
            continue
        item_id = row["id"]
        detail = details["items"][item_id]
        row.pop("modPoolCount", None)
        groups = _merge_pools(
            detail, client.get(item_id, []) if client is not None else None
        )
        if not groups:
            detail.pop("modPools", None)
            continue
        detail["modPools"] = groups
        count = sum(
            not option.get("legacy", False)
            for group in groups
            for option in group["options"]
        )
        if count:
            row["modPoolCount"] = counts[item_id] = count

    if game == "poe1":
        for row in index["socketables"]:
            socket_id = row["id"]
            if not socket_id.startswith("jewel--"):
                continue
            item_id = socket_id.removeprefix("jewel--")
            row.pop("modPoolCount", None)
            pools = details["items"].get(item_id, {}).get("modPools")
            if pools:
                details["socketables"][socket_id]["modPools"] = pools
                if item_id in counts:
                    row["modPoolCount"] = counts[item_id]
            else:
                details["socketables"][socket_id].pop("modPools", None)
