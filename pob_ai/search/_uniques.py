"""PoB의 현행 유니크 선택지를 장비와 주얼 탐색에 제공한다."""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from itertools import combinations, islice, product
import re
from typing import Any

from pob_ai.engine import Engine
from .budget import AcquisitionBudget
from .rares import weapon_kind


@dataclass(frozen=True)
class UniqueChoice:
    name: str
    spec: dict[str, Any]
    form: str | None
    info: dict[str, Any] | None = None


def _current(name: str) -> bool:
    return not re.search(r"\b(?:pre[ -]\d|legacy\b|unreleased\b)", name, re.I)


def _active_auras(engine: Engine) -> set[str]:
    names = {
        gem["name"].removeprefix("Vaal ")
        for group in engine.get_skills()["groups"]
        if group.get("enabled", True)
        for gem in group["gems"]
        if gem["enabled"] and not gem["support"]
    }
    keys = {
        f"condition:AffectedBy{name.replace(' ', '')}": name.casefold()
        for name in names
    }
    return {
        keys[k] for k, active in engine.modifier_inputs(list(keys)).items() if active
    }


def _selections(
    row: dict[str, Any], auras: set[str]
) -> Iterator[tuple[str, dict[str, Any]]]:
    title, data = row["title"], row["choices"]
    test_variants = data.get("testVariants", ())
    names = list(
        dict.fromkeys(
            v for v in data["variants"] if v not in test_variants and _current(v)
        )
    )
    slots = data["altSlots"]
    if title in ("Watcher's Eye", "Sublime Vision"):
        matching = [v for v in names if v.partition(":")[0].strip().casefold() in auras]
        for size in range(1, min(slots + 1, len(matching)) + 1):
            for chosen in combinations(matching, size):
                yield (
                    " + ".join(chosen),
                    {
                        "variant": chosen[0],
                        **(
                            {
                                "alt_variants": [
                                    *chosen[1:],
                                    *(["None"] * (slots + 1 - size)),
                                ]
                            }
                            if slots
                            else {}
                        ),
                    },
                )
        return
    if data["groups"]:
        groups = data["groups"]
        labels = data["variants"]
        for ids in product(*groups.values()):
            if len(set(ids)) == len(ids) and all(labels[i - 1] in names for i in ids):
                yield (
                    " + ".join(labels[i - 1] for i in ids),
                    {"variant_groups": dict(zip(groups, ids))},
                )
    elif slots and names:
        real = [v for v in names if v != "None"]
        if slots == 1 and all(
            n.endswith((" (Low Level)", " (High Level)")) for n in real
        ):
            # 저레벨·고레벨 보조를 하나씩 조합하고 같은 보조의 중복은 피한다.
            for name in real:
                skill, tier = name.rsplit(" (", 1)
                other = next(
                    v
                    for v in real
                    if not v.endswith(tier) and v.rsplit(" (", 1)[0] != skill
                )
                yield f"{name} + {other}", {"variant": name, "alt_variants": [other]}
        elif all(re.match(r"^.+ \d+:", n) for n in real):
            # 영향력 장비 개수별 슬롯을 원본이 지정한 조합에 맞춰 교체한다.
            defaults = [data["variant"], *data["altVariants"]]
            for name in real:
                tier = name.partition(":")[0].split()[-1]
                tiers = [
                    name if v.partition(":")[0].split()[-1] == tier else v
                    for v in defaults
                ]
                yield (
                    " + ".join(tiers),
                    {"variant": tiers[0], "alt_variants": tiers[1:]},
                )
        elif len(real) <= 20 and len(real) >= slots + 1:
            for chosen in combinations(real, slots + 1):
                yield (
                    " + ".join(chosen),
                    {"variant": chosen[0], "alt_variants": list(chosen[1:])},
                )
        else:
            for name in real:
                alts = (
                    ["None"] * slots
                    if "None" in names
                    else [v for v in real if v != name][:slots]
                )
                yield name, {"variant": name, "alt_variants": alts}
    elif names:
        for name in names:
            yield name, {"variant": name}
    elif not data["variants"]:
        yield "", {}


def unique_choices(
    engine: Engine,
    slot: str,
    level: int,
    class_name: str,
    excluded: frozenset[str],
    allow_unsupported: bool,
    skipped: set[str],
    *,
    physical: bool,
    variants: bool,
    market: AcquisitionBudget | None = None,
) -> Iterator[UniqueChoice]:
    rows = engine.uniques(slot=slot, choices=True)
    auras = (
        _active_auras(engine)
        if variants
        and any(r["title"] in ("Watcher's Eye", "Sublime Vision") for r in rows)
        else set()
    )

    def proposed() -> Iterator[UniqueChoice]:
        for r in rows:
            title, data = r["title"], r["choices"]
            if market is not None and not market.admits_unique_title(title):
                # A mutation has a separate title in both PoB and the trade snapshot.
                if not (
                    variants
                    and engine.game == "poe1"
                    and market.admits_unique_title(f"Foulborn {title}")
                ):
                    continue
            if (
                title in excluded
                or data.get("legacy")
                or (not variants and r.get("requiresVariant"))
                or r["type"] == "Tincture"
                or data["physical"] != physical
                or (not physical and r.get("changesPassiveTree"))
            ):
                continue
            for name, selection in _selections(r, auras) if variants else [("", {})]:
                yield UniqueChoice(
                    f"{title} ({name})" if name else title,
                    {"unique": title, **selection},
                    weapon_kind(r),
                )

    def inspected(
        candidates: Iterator[UniqueChoice],
    ) -> Iterator[tuple[UniqueChoice, dict[str, Any]]]:
        while batch := list(islice(candidates, 100)):
            yield from zip(
                batch,
                engine.item_candidates(slot, [c.spec for c in batch], selection=True),
            )

    def current() -> Iterator[tuple[UniqueChoice, dict[str, Any]]]:
        pending = []
        for choice, info in inspected(proposed()):
            yield choice, info
            if variants:
                mods = info.get("mutations", ())
                for size in range(1, len(mods) + 1):
                    for selected in combinations(mods, size):
                        pending.append(
                            UniqueChoice(
                                f"Foulborn {choice.name} ({', '.join(selected)})",
                                {**choice.spec, "foulborn": list(selected)},
                                choice.form,
                            )
                        )
        yield from inspected(iter(pending))

    for choice, info in current():
        if (
            not info["fits"]
            or info["levelReq"] > level
            or info.get("classRestriction", class_name) != class_name
            or info["title"] in excluded
        ):
            continue
        if info["physical"] != physical or (not physical and info["treeChanging"]):
            continue
        # 캐릭터 크기는 외형 옵션이고 Passage는 PoB가 경로 할당 문구에서 분리한 표기다.
        unmodelled = [
            line
            for line in info["lines"]
            if not (
                physical
                and (
                    re.fullmatch(r"\d+% increased Character Size", line)
                    or line == "Passage"
                    and info.get("pathAllocation")
                )
            )
        ]
        if unmodelled and not allow_unsupported:
            skipped.add(choice.name)
            continue
        yield replace(choice, info=info)
