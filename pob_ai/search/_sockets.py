"""Physical socket capacity shared by gear, main links and standalone skills."""

from functools import cache
from typing import Any

from pob_ai.engine import Engine

from .errors import SearchError


def socket_space(
    slots: list[dict[str, Any]], groups: list[dict[str, Any]]
) -> tuple[dict[str, int], int]:
    """Largest additional linked group each slot can fit, and existing socket shortfall."""
    links = {
        slot["name"]: (slot.get("item") or {}).get("socketLinks", [])
        for slot in slots
        if slot["kind"] == "equipment" and slot["active"]
    }
    capacities = tuple(n for sizes in links.values() for n in sizes)
    positions: dict[str, tuple[int, ...]] = {}
    start = 0
    for slot, sizes in links.items():
        positions[slot] = tuple(range(start, start + len(sizes)))
        start += len(sizes)
    anywhere = tuple(range(len(capacities)))
    fixed, floating = [], []
    for group in groups:
        if group.get("source") or not group["gems"]:
            continue
        size, slot = len(group["gems"]), group.get("slot")
        if not slot:
            floating.append((size, anywhere))
        elif slot in positions:
            fixed.append((size, positions[slot]))

    def missing(extra: tuple[int, tuple[int, ...]] | None = None) -> int:
        locked = [*fixed, extra] if extra else fixed
        needs = sorted(locked, reverse=True) + sorted(floating, reverse=True)

        @cache
        def fit(i: int, left: tuple[int, ...]) -> int:
            if i == len(needs):
                return 0
            size, allowed = needs[i]
            choices = sorted(
                (j for j in allowed if left[j]),
                key=lambda j: (left[j] < size, abs(left[j] - size)),
            )
            if not choices:
                return size + fit(i + 1, left)
            best = sum(n for n, _ in needs[i:])
            floor = max(0, best - sum(left))
            tried: set[int] = set()
            for j in choices:
                if left[j] in tried:
                    continue
                tried.add(left[j])
                taken = min(size, left[j])
                rest = (*left[:j], left[j] - taken, *left[j + 1 :])
                best = min(best, size - taken + fit(i + 1, rest))
                if best == floor:
                    break
            return best

        return fit(0, capacities)

    shortfall = missing()
    free = {slot: 0 for slot in links}
    if not shortfall:
        for slot, sizes in links.items():
            for size in range(max(sizes, default=0), 0, -1):
                if not missing((size, positions[slot])):
                    free[slot] = size
                    break
    return free, shortfall


def reserve_link(
    slots: list[dict[str, Any]], groups: list[dict[str, Any]], slot: str, size: int
) -> tuple[dict[str, int], int]:
    """독립 피해 그룹의 물리 링크 하나를 전용으로 두고 나머지 그룹을 배치한다."""
    remaining = []
    for row in slots:
        if row["name"] == slot:
            item = row.get("item") or {}
            sizes = list(item.get("socketLinks", ()))
            if not row["active"] or size not in sizes:
                return {}, size
            sizes.remove(size)
            row = {**row, "item": {**item, "socketLinks": sizes}}
        remaining.append(row)
    return socket_space(remaining, groups)


def main_support_target(
    skills: dict[str, Any], *, equipment_links_skills: bool = True
) -> tuple[int, str | None]:
    """주 스킬을 보조할 편집 가능 그룹 번호와 새 그룹에 필요한 장비 슬롯."""
    groups, index = skills["groups"], skills["mainSocketGroup"]
    if not 1 <= index <= len(groups):
        raise SearchError("the build has no main socket group")
    main = groups[index - 1]
    if not equipment_links_skills or not main.get("source"):
        return index, None
    slot = main.get("slot")
    if not slot or not any(g.get("sourceSlot") == slot for g in main["gems"]):
        raise SearchError("the main skill has no equipment slot for support gems")
    for group in groups:
        if (
            group["enabled"]
            and group.get("slot") == slot
            and not group.get("source")
            and all(g["support"] for g in group["gems"])
        ):
            return group["index"], None
    return len(groups) + 1, slot


def main_link_limit(engine: Engine, limit: int) -> int:
    skills = engine.get_skills()
    groups = skills["groups"]
    if not engine.profile.equipment_links_skills:
        if groups and groups[skills["mainSocketGroup"] - 1].get("noSupports"):
            return 0
        return min(limit, 1 + engine.profile.max_supports)
    if not groups:
        return limit
    main = groups[skills["mainSocketGroup"] - 1]
    slots = engine.item_slots()
    held = {s["name"]: s["item"] for s in slots if s["active"] and s.get("item")}
    slot = main.get("slot")
    if slot and slot not in held:
        return limit
    target = main
    if (
        main.get("source")
        and slot
        and any(g.get("sourceSlot") == slot for g in main["gems"])
    ):
        target_index, _ = main_support_target(skills)
        target = next((g for g in groups if g["index"] == target_index), None)
    free, _ = socket_space(slots, [g for g in groups if g is not target])
    if slot:
        return max(0, min(limit, held[slot]["largestLink"], free.get(slot, 0)))
    capacity = max(
        (
            min(n, held[s]["largestLink"])
            for s, n in free.items()
            if s in held and held[s]["gemSockets"]
        ),
        default=limit,
    )
    return min(limit, capacity)
