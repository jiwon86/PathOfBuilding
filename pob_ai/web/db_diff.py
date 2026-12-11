"""도감 스냅샷 두 개를 비교해 항목별 변경과 버프·너프·조정 방향을 판정한다.

입출력 없는 순수 함수만 둔다. 극성이 분명한 변경만 buff/nerf로 판정하고, 문구가 바뀌었거나
극성을 확신할 수 없거나 방향이 섞이면 adjusted로 둔다. 잘못된 buff/nerf보다 adjusted가 낫다.

스냅샷 항목(entity)의 모양: {"name": str, "fields": {경로: 스칼라}, "lines": {경로: [문구]}}
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
import math
import re
from typing import Any, Literal

ChangeDirection = Literal["buff", "nerf", "adjusted"]
EntryDirection = Literal["buff", "nerf", "adjusted", "added", "removed"]

CATEGORIES: tuple[str, ...] = ("items", "gems", "passives", "socketables")
DIRECTIONS: tuple[str, ...] = ("buff", "nerf", "adjusted", "added", "removed")


class SnapshotMismatchError(ValueError):
    """서로 다른 게임이나 스키마 버전의 스냅샷을 비교하려 할 때 발생한다."""


# 문구 속 수치: "+(4-6)" 같은 범위 또는 부호가 붙을 수 있는 단일 수. 범위 앞 부호도 수치에 포함해
# "+(10-16)"과 "+12"가 같은 틀("# to all Attributes")이 되게 한다.
_SLOT = re.compile(
    r"([+-]?)\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)|([+-]?\d+(?:\.\d+)?)"
)
# 여러 수치를 한 값으로 볼 수 있는 유일한 형태: "Adds # to # Fire Damage" 같은 피해 범위.
_DAMAGE_RANGE = re.compile(r"#\s+to\s+#[^#]*\bdamage\b")

# "20% reduced", "30% less"처럼 수치 바로 뒤에 올 때만 뒤집는다("27 Life or less"는 배율이 아니다).
_FLIPPERS = re.compile(r"#%? (?:reduced|less)\b")
# 값이 클수록 나쁜 능력치. 효율·회복·사용 횟수처럼 이름은 같아도 좋은 쪽은 제외한다.
_NEGATIVE_STATS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\btaken\b(?! recouped)"),
    # 적이 받는 피해는 _AMBIGUOUS가 먼저 거른다. 남는 것은 자신·소환수·토템이 받는 피해다.
    re.compile(r"\btakes?\b"),
    re.compile(r"\bpenalt(?:y|ies)\b"),
    re.compile(r"\bcosts?\b(?! efficiency)"),
    re.compile(r"\breservation\b(?! efficiency)"),
    re.compile(r"\brequirements?\b"),
    re.compile(r"\bcooldown\b(?! (?:recovery|use))"),
    re.compile(r"\bcharges? used\b"),
    re.compile(r"\b(?:lose|loses|loss)\b"),
    re.compile(r"\bdegenerat"),
    re.compile(r"\bchance to be\b"),
    re.compile(r"\bon you\b"),
)
# 적에게 거는 효과, 전환, 조건부 금지처럼 수치가 커질 때 좋은지 나쁜지 문구만으로 알 수 없는 줄.
_AMBIGUOUS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:nearby )?enem(?:y|ies)\b"),
    # "Enemies that are on Low Life" 같은 조건절은 대상 한정일 뿐이므로 be 동사는 넣지 않는다.
    re.compile(
        r"\benem(?:y|ies)(?: [a-z'-]+){0,4} "
        r"(?:have|has|take|takes|deal|deals|lose|loses|gain|gains|cannot|regenerate)\b"
    ),
    re.compile(
        r"\b(?:cannot|can't|unable|instead|convert(?:s|ed|ing)?|random|randomly|no)\b"
    ),
    re.compile(r"\btaken as\b|\bbefore life\b"),
    # 저주는 적에게 거는 효과라 수치 부호(-8 → -16 Armour)로 좋고 나쁨을 정할 수 없다.
    re.compile(r"\bcurse inflicts\b|\bcursed (?:enem(?:y|ies)|targets?)\b"),
    # 간격·분모("every 2 seconds", "delay between", "per 3 Strength")는 비용인지 이득인지 문장에 달렸다.
    re.compile(r"\bevery #|\bbetween\b|\bper #"),
)
_POSITIVE_STATS = re.compile(
    r"\b(?:damage|life|mana|energy shield|armour|evasion|ward|resistances?|critical|crit|"
    r"speed|accuracy|attributes?|strength|dexterity|intelligence|regenerat\w*|leech\w*|"
    r"block|suppress\w*|levels?|duration|area|radius|projectiles?|recover\w*|flasks?|"
    r"charges?|effect|efficiency|rarity|quantity|spirit|penetrat\w*|multiplier|"
    r"stun threshold|quality|avoid\w*|recouped|chance to)\b"
)

# 스칼라 필드의 극성(마지막 경로 이름 기준): +1이면 클수록 좋고, -1이면 클수록 나쁘다.
_FIELD_POLARITY: dict[str, int] = {
    "level": -1,
    "str": -1,
    "dex": -1,
    "int": -1,
    "reqLevel": -1,
    "reqStr": -1,
    "reqDex": -1,
    "reqInt": -1,
    "levelReq": -1,
    "cost": -1,
    "reservation": -1,
    "costMultiplier": -1,
    "reservationMultiplier": -1,
    "additionalReservation": -1,
    "cooldown": -1,
    "castTime": -1,
    "chargesUsed": -1,
    "reloadTime": -1,
    "damageEffectiveness": 1,
    "attackDamagePct": 1,
    "attackSpeedPct": 1,
    "critChance": 1,
    "armour": 1,
    "evasion": 1,
    "energyShield": 1,
    "ward": 1,
    "blockChance": 1,
    "attackRate": 1,
    "physicalMin": 1,
    "physicalMax": 1,
    "fireMin": 1,
    "fireMax": 1,
    "coldMin": 1,
    "coldMax": 1,
    "lightningMin": 1,
    "lightningMax": 1,
    "chaosMin": 1,
    "chaosMax": 1,
    "weaponRange": 1,
    "lifeTotal": 1,
    "manaTotal": 1,
    "chargesMax": 1,
    "storedUses": 1,
}
# 경로 이름이 "level"이어도 극성이 정해지지 않는 경우는 요구 레벨이 아닌 자리뿐이므로
# 극성 표는 "requirements.level"처럼 상위 경로를 함께 본다.
_LEVEL_LIKE_PARENTS = frozenset({"requirements"})
# 요구치·레벨·개수처럼 0이나 1 근처에서 시작하는 절대 수치. 1 → 60을 +5,900%로 보이지 않게
# 차이(numericDelta)만 적고 백분율(numericPct)은 적지 않는다.
_ABSOLUTE_FIELDS = frozenset(
    {
        "reqLevel",
        "reqStr",
        "reqDex",
        "reqInt",
        "levelReq",
        "defaultLevel",
        "gemSockets",
        "runeSockets",
        "storedUses",
    }
)


def line_template(line: str) -> tuple[str, tuple[tuple[float, float], ...]]:
    """문구의 수치를 "#"로 바꾼 틀과, 각 자리의 (최솟값, 최댓값)을 돌려준다."""
    slots: list[tuple[float, float]] = []

    def _replace(match: re.Match[str]) -> str:
        if match.group(2) is not None:
            low, high = float(match.group(2)), float(match.group(3))
            if match.group(1) == "-":
                low, high = -high, -low
        else:
            low = high = float(match.group(4))
        slots.append((min(low, high), max(low, high)))
        return "#"

    return _SLOT.sub(_replace, line), tuple(slots)


def line_polarity(template: str) -> int | None:
    """수치 틀의 극성: +1(클수록 좋음), -1(클수록 나쁨), None(확신할 수 없음)."""
    text = template.lower().strip()
    if any(pattern.search(text) for pattern in _AMBIGUOUS):
        return None
    flips = len(_FLIPPERS.findall(text))
    negatives = sum(1 for pattern in _NEGATIVE_STATS if pattern.search(text))
    if flips > 1 or negatives > 1:
        return None
    if negatives == 0 and not _POSITIVE_STATS.search(text):
        return None
    return -1 if (flips + negatives) % 2 else 1


def field_polarity(path: str) -> int | None:
    """스칼라 필드 경로의 극성. 표에 없는 필드는 None."""
    parts = path.split(".")
    name = parts[-1]
    if name in ("level", "str", "dex", "int"):
        # "levels.20.reqLevel"과 달리 "level"·"str"은 요구치 묶음 아래에서만 요구치를 뜻한다.
        return -1 if len(parts) >= 2 and parts[-2] in _LEVEL_LIKE_PARENTS else None
    return _FIELD_POLARITY.get(name)


def is_absolute_field(path: str) -> bool:
    """요구치·레벨·개수 필드인지. 이런 필드의 변경에는 백분율(numericPct)을 적지 않는다."""
    parts = path.split(".")
    name = parts[-1]
    if name in ("level", "str", "dex", "int"):
        return len(parts) >= 2 and parts[-2] in _LEVEL_LIKE_PARENTS
    return name in _ABSOLUTE_FIELDS


def _midpoint(slot: tuple[float, float]) -> float:
    return (slot[0] + slot[1]) / 2


def _number(value: float) -> int | float:
    rounded = round(value, 4)
    return int(rounded) if rounded == int(rounded) else rounded


def _numeric_summary(
    before: Sequence[tuple[float, float]], after: Sequence[tuple[float, float]]
) -> tuple[int | float | None, int | float | None]:
    """한 값으로 요약할 수 있는 변경(자리 하나 또는 피해 범위)의 차이와 백분율."""
    if not before or len(before) != len(after):
        return None, None
    old = sum(_midpoint(s) for s in before) / len(before)
    new = sum(_midpoint(s) for s in after) / len(after)
    delta = new - old
    pct = (delta / abs(old) * 100) if old else None
    return _number(delta), (round(pct, 2) if pct is not None else None)


def _slot_trend(
    before: Sequence[tuple[float, float]], after: Sequence[tuple[float, float]]
) -> int | None:
    """모든 자리가 같은 쪽으로 움직였으면 +1/-1, 섞였거나 변화가 없으면 None."""
    trends: set[int] = set()
    for (old_low, old_high), (new_low, new_high) in zip(before, after, strict=True):
        if (old_low, old_high) == (new_low, new_high):
            continue
        if new_low >= old_low and new_high >= old_high:
            trends.add(1)
        elif new_low <= old_low and new_high <= old_high:
            trends.add(-1)
        else:
            return None
    return trends.pop() if len(trends) == 1 else None


def _judge(trend: int | None, polarity: int | None) -> ChangeDirection:
    if trend is None or polarity is None:
        return "adjusted"
    return "buff" if trend * polarity > 0 else "nerf"


def _line_change(field: str, before: str, after: str) -> dict[str, Any]:
    template, old_slots = line_template(before)
    _, new_slots = line_template(after)
    summarizable = len(old_slots) == 1 or (
        len(old_slots) == 2 and _DAMAGE_RANGE.search(template.lower()) is not None
    )
    trend = _slot_trend(old_slots, new_slots) if summarizable else None
    change: dict[str, Any] = {
        "field": field,
        "kind": "modified",
        "before": before,
        "after": after,
        "direction": _judge(trend, line_polarity(template) if summarizable else None),
    }
    if summarizable:
        delta, pct = _numeric_summary(old_slots, new_slots)
        change["numericDelta"] = delta
        change["numericPct"] = pct
    return change


def _lone_line_direction(line: str, *, added: bool) -> ChangeDirection:
    """다른 줄로 바뀐 것이 아니라 줄 하나가 새로 생기거나 사라진 경우의 방향."""
    template, slots = line_template(line)
    polarity = line_polarity(template)
    if polarity is None or not slots:
        return "adjusted"
    signs = {1 if _midpoint(slot) > 0 else -1 for slot in slots if _midpoint(slot) != 0}
    if len(signs) != 1:
        return "adjusted"
    trend = signs.pop() * (1 if added else -1)
    return _judge(trend, polarity)


def _same_in_metres(old: str, new: str) -> bool:
    """단위 표기만 미터로 바뀌고 값은 같은 줄("+2 to Melee Strike Range" ↔ "+0.2 metres to …")."""
    old_template, old_slots = line_template(old)
    new_template, new_slots = line_template(new)
    if not old_slots or len(old_slots) != len(new_slots):
        return False
    for units, metres, unit_slots, metre_slots in (
        (old_template, new_template, old_slots, new_slots),
        (new_template, old_template, new_slots, old_slots),
    ):
        if " metres" in metres and metres.replace(" metres", "", 1) == units:
            return all(
                math.isclose(unit[0], metre[0] * 10, abs_tol=1e-6)
                and math.isclose(unit[1], metre[1] * 10, abs_tol=1e-6)
                for unit, metre in zip(unit_slots, metre_slots, strict=True)
            )
    return False


def _unmatched(
    before: Sequence[str], after: Sequence[str]
) -> tuple[list[str], list[str]]:
    """두 목록에서 같은 줄을 하나씩 지우고, 남은 줄을 각자의 원래 순서대로 돌려준다."""
    remaining_after = Counter(after)
    old_rest: list[str] = []
    for line in before:
        if remaining_after[line] > 0:
            remaining_after[line] -= 1
        else:
            old_rest.append(line)
    remaining_before = Counter(before)
    new_rest: list[str] = []
    for line in after:
        if remaining_before[line] > 0:
            remaining_before[line] -= 1
        else:
            new_rest.append(line)
    return old_rest, new_rest


def _take_same(
    old_rest: list[tuple[str, str]], new_rest: list[tuple[str, str]]
) -> list[tuple[str, str, str]]:
    """남은 줄끼리 맞춘다. 단위 표기만 바뀐 줄은 지우고, 같은 틀(수치만 다름)은 짝으로 돌려준다.

    줄은 (필드, 문구)이고, 짝은 (새 필드, 이전 문구, 새 문구)다. 맞춘 줄은 두 목록에서 빠진다.
    """
    for old in list(old_rest):
        same = next((new for new in new_rest if _same_in_metres(old[1], new[1])), None)
        if same is not None:
            old_rest.remove(old)
            new_rest.remove(same)
    pairs: list[tuple[str, str, str]] = []
    for old in list(old_rest):
        template = line_template(old[1])[0]
        match = next(
            (new for new in new_rest if line_template(new[1])[0] == template), None
        )
        if match is not None:
            old_rest.remove(old)
            new_rest.remove(match)
            pairs.append((match[0], old[1], match[1]))
    return pairs


def _diff_line_group(
    group: Sequence[tuple[str, Sequence[str], Sequence[str]]],
) -> list[dict[str, Any]]:
    """줄이 서로 오갈 수 있는 필드 묶음의 (필드, 이전 문구, 새 문구) 목록을 비교한다.

    필드마다 같은 줄 → 단위 표기만 바뀐 줄 → 같은 틀(수치만 다름) 순서로 맞춘 뒤, 남은 줄을 묶음의
    다른 필드와 같은 순서로 다시 맞춘다. 젬 능력치 묶음 이름이 바뀌거나 쪼개져 옮겨진 줄은 변경이 아니다.
    """
    changes: list[dict[str, Any]] = []
    removed: list[tuple[str, str]] = []
    added: list[tuple[str, str]] = []
    for field, before, after in group:
        old_rest, new_rest = _unmatched(before, after)
        old_lines = [(field, line) for line in old_rest]
        new_lines = [(field, line) for line in new_rest]
        for new_field, old, new in _take_same(old_lines, new_lines):
            changes.append(_line_change(new_field, old, new))
        removed.extend(old_lines)
        added.extend(new_lines)
    if len(group) > 1:
        for gone in list(removed):
            moved = next((new for new in added if new[1] == gone[1]), None)
            if moved is not None:
                removed.remove(gone)
                added.remove(moved)
        for new_field, old, new in _take_same(removed, added):
            changes.append(_line_change(new_field, old, new))
    # 묶음에서 줄이 빠지고 다른 줄이 들어왔다면 문구 리워크이므로 방향을 판정하지 않는다.
    rework = bool(removed) and bool(added)
    for field, line in removed:
        changes.append(
            {
                "field": field,
                "kind": "removed",
                "before": line,
                "direction": "adjusted"
                if rework
                else _lone_line_direction(line, added=False),
            }
        )
    for field, line in added:
        changes.append(
            {
                "field": field,
                "kind": "added",
                "after": line,
                "direction": "adjusted"
                if rework
                else _lone_line_direction(line, added=True),
            }
        )
    return changes


def diff_lines(
    field: str, before: Sequence[str], after: Sequence[str]
) -> list[dict[str, Any]]:
    """두 문구 목록을 같은 줄 → 단위 표기만 바뀐 줄 → 같은 틀(수치만 다름) → 남은 줄 순서로 맞춰 본다."""
    return _diff_line_group([(field, before, after)])


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _scalar_change(path: str, before: Any, after: Any) -> dict[str, Any]:
    change: dict[str, Any] = {"field": path, "direction": "adjusted"}
    if before is None:
        change.update(kind="added", after=after)
        return change
    if after is None:
        change.update(kind="removed", before=before)
        return change
    change.update(kind="modified", before=before, after=after)
    polarity = field_polarity(path)
    if _is_number(before) and _is_number(after):
        old_slots: tuple[tuple[float, float], ...] = ((float(before), float(before)),)
        new_slots: tuple[tuple[float, float], ...] = ((float(after), float(after)),)
    elif isinstance(before, str) and isinstance(after, str):
        # "20 Mana"처럼 수치가 하나 든 문자열 필드는 틀이 같을 때만 수치로 비교한다.
        old_template, old_slots = line_template(before)
        new_template, new_slots = line_template(after)
        if old_template != new_template or len(old_slots) != 1:
            return change
    else:
        return change
    change["direction"] = _judge(_slot_trend(old_slots, new_slots), polarity)
    delta, pct = _numeric_summary(old_slots, new_slots)
    change["numericDelta"] = delta
    if not is_absolute_field(path):
        change["numericPct"] = pct
    return change


_LEVEL_PATH = re.compile(r"^levels\.(\d+)\.")
# 젬 한 레벨의 능력치 묶음들(project_gem의 levels.{L}.stats.{label}, levels.{L}.primary). 패치마다
# 묶음 이름이 바뀌거나 쪼개지며 줄이 묶음 사이를 옮겨 다니므로, 같은 레벨의 묶음들은 함께 맞춘다.
_LEVEL_LINES = re.compile(r"^(levels\.\d+)\.(?:primary|stats\..+)$")


def _zero_like(value: Any) -> bool:
    """값이 없거나 0인 필드(0, "0 Mana"). 옛 PoB는 0을 적지 않았으므로 둘은 같은 값이다."""
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return value == 0
    if isinstance(value, str):
        return line_template(value)[1] == ((0.0, 0.0),)
    return False


def _levels(entity: Mapping[str, Any]) -> set[str]:
    paths = [*(entity.get("fields") or {}), *(entity.get("lines") or {})]
    return {match.group(1) for path in paths if (match := _LEVEL_PATH.match(path))}


def diff_entity(
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    *,
    field_paths: frozenset[str] | None = None,
    line_paths: frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    """한 항목의 두 버전을 비교한다. 경로 집합이 주어지면 그 안의 경로만 본다.

    레벨 묶음(`levels.{L}.…`)은 두 버전 모두 그 레벨이 있을 때만 비교한다. 최고 레벨이나 툴팁
    레벨이 바뀌어 한쪽에만 생긴 레벨은 같은 레벨끼리의 변경이 아니기 때문이다.
    """
    shared_levels = _levels(before) & _levels(after)

    def comparable(path: str, allowed: frozenset[str] | None) -> bool:
        if allowed is not None and path not in allowed:
            return False
        match = _LEVEL_PATH.match(path)
        return match is None or match.group(1) in shared_levels

    changes: list[dict[str, Any]] = []
    old_fields = before.get("fields") or {}
    new_fields = after.get("fields") or {}
    for path in sorted(set(old_fields) | set(new_fields)):
        if not comparable(path, field_paths):
            continue
        old, new = old_fields.get(path), new_fields.get(path)
        if old != new and not (_zero_like(old) and _zero_like(new)):
            changes.append(_scalar_change(path, old, new))
    old_lines = before.get("lines") or {}
    new_lines = after.get("lines") or {}
    groups: dict[str, list[tuple[str, Sequence[str], Sequence[str]]]] = {}
    for path in sorted(set(old_lines) | set(new_lines)):
        if not comparable(path, line_paths):
            continue
        match = _LEVEL_LINES.match(path)
        groups.setdefault(match.group(1) if match else path, []).append(
            (path, old_lines.get(path) or [], new_lines.get(path) or [])
        )
    for group in groups.values():
        changes.extend(_diff_line_group(group))
    return changes


# 균형이 아니라 글만 바뀌는 필드. 다른 변경이 있으면 항목 방향을 정할 때 빼고 본다.
_INFORMATIONAL_FIELDS = frozenset({"description"})


def entry_direction(changes: Iterable[Mapping[str, Any]]) -> ChangeDirection | None:
    """변경 목록 전체의 방향. 모두 buff/모두 nerf일 때만 그 방향이고, 섞이면 adjusted.

    설명 문구만 바뀐 항목은 adjusted이고, 수치 변경과 함께 바뀐 설명은 방향을 흐리지 않는다.
    """
    listed = list(changes)
    weighed = [
        change for change in listed if change.get("field") not in _INFORMATIONAL_FIELDS
    ]
    directions = {str(change["direction"]) for change in weighed or listed}
    if not directions:
        return None
    if directions == {"buff"}:
        return "buff"
    if directions == {"nerf"}:
        return "nerf"
    return "adjusted"


def _vocabulary(entities: Mapping[str, Mapping[str, Any]], key: str) -> set[str]:
    paths: set[str] = set()
    for entity in entities.values():
        paths.update((entity.get(key) or {}).keys())
    return paths


def _entity_identity(category: str, entity: Mapping[str, Any]) -> dict[str, Any]:
    """비교 항목에 싣는 스냅샷 속 구분 정보. 패시브는 인덱스 행이 없으므로 노드 종류(kind)와
    전직(ascendancy)을 스냅샷에서 가져온다."""
    if category != "passives":
        return {}
    fields = entity.get("fields") or {}
    return {
        key: fields[source]
        for key, source in (("kind", "type"), ("ascendancy", "ascendancy"))
        if fields.get(source)
    }


def diff_snapshots(
    before: Mapping[str, Any], after: Mapping[str, Any]
) -> dict[str, Any]:
    """두 스냅샷의 모든 카테고리를 비교해 방향별 건수와 바뀐 항목 목록을 돌려준다.

    한쪽 스냅샷에만 있는 필드 경로(스냅샷 형식이 넓어진 경우)는 변경으로 세지 않는다.
    """
    for key in ("schemaVersion", "game"):
        if before.get(key) != after.get(key):
            raise SnapshotMismatchError(
                f"스냅샷 {key}가 달라 비교할 수 없습니다: {before.get(key)!r} != {after.get(key)!r}"
            )
    counts = dict.fromkeys(DIRECTIONS, 0)
    entries: list[dict[str, Any]] = []
    old_categories = before.get("categories") or {}
    new_categories = after.get("categories") or {}
    for category in CATEGORIES:
        old = old_categories.get(category) or {}
        new = new_categories.get(category) or {}
        field_paths = frozenset(_vocabulary(old, "fields") & _vocabulary(new, "fields"))
        line_paths = frozenset(_vocabulary(old, "lines") & _vocabulary(new, "lines"))
        found: list[dict[str, Any]] = []
        for entity_id in set(old) | set(new):
            if entity_id not in old:
                direction: str | None = "added"
                changes: list[dict[str, Any]] = []
                entity = new[entity_id]
            elif entity_id not in new:
                direction, changes, entity = "removed", [], old[entity_id]
            else:
                changes = diff_entity(
                    old[entity_id],
                    new[entity_id],
                    field_paths=field_paths,
                    line_paths=line_paths,
                )
                direction = entry_direction(changes)
                entity = new[entity_id]
            if direction is None:
                continue
            counts[direction] += 1
            found.append(
                {
                    "category": category,
                    "id": entity_id,
                    "name": str(entity.get("name") or entity_id),
                    **_entity_identity(category, entity),
                    "direction": direction,
                    "changes": changes,
                }
            )
        found.sort(key=lambda entry: (entry["name"].casefold(), entry["id"]))
        entries.extend(found)
    return {"counts": counts, "entries": entries}


# 동명 항목(스킬/보조 젬, 유니크/베이스 아이템, 젬 티어, 룬/부적)을 카드에서 구분하는 인덱스 행 필드.
_ROW_LABEL_FIELDS: tuple[str, ...] = ("kind", "itemType", "support", "color", "tier")


def entry_labels(
    category: str,
    name: str,
    row: Mapping[str, Any] | None,
    names_ko: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    """패치 비교 항목 하나에 붙일 한국어 이름·아이콘·구분 필드.

    현재 인덱스 행이 있으면 그 행의 nameKo·iconUrl과 구분 필드(kind·itemType·support·color·tier 중
    값이 있는 것)를 쓴다. 행이 없으면(패시브, 지금은 사라진 항목) 번들의 한국어 이름표
    (카테고리 → 영문 이름 → 한국어 이름)에서 찾고, 아이콘은 없다. 모르는 한국어 이름은 null이다.
    """
    if row is None:
        return {"nameKo": (names_ko.get(category) or {}).get(name), "iconUrl": None}
    labels: dict[str, Any] = {
        "nameKo": row.get("nameKo"),
        "iconUrl": row.get("iconUrl"),
    }
    labels.update(
        (key, row[key]) for key in _ROW_LABEL_FIELDS if row.get(key) is not None
    )
    return labels


def build_patch_payload(
    game: str,
    *,
    from_meta: Mapping[str, Any],
    to_meta: Mapping[str, Any],
    diff: Mapping[str, Any],
    index_rows: Mapping[tuple[str, str], Mapping[str, Any]],
    names_ko: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    """diff_snapshots 결과를 API의 DbPatchDiffPayload로 만들고 항목마다 entry_labels를 붙인다."""
    entries = [
        {
            **entry,
            **entry_labels(
                entry["category"],
                entry["name"],
                index_rows.get((entry["category"], entry["id"])),
                names_ko,
            ),
        }
        for entry in diff["entries"]
    ]
    return {
        "schemaVersion": 1,
        "game": game,
        "fromSnapshotId": from_meta["snapshotId"],
        "toSnapshotId": to_meta["snapshotId"],
        "fromLabel": from_meta["label"],
        "toLabel": to_meta["label"],
        "counts": dict(diff["counts"]),
        "entries": entries,
    }
