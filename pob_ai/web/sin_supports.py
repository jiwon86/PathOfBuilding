"""Read-only previews of a single support socket edit in the main skill group."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pob_ai.engine import Engine
from pob_ai.search import DELIVERY_TAGS, main_link_limit
from .sin_metrics import ADVISOR_STATS, advisor_damage_stat, delta_pct, rank_gain

_SCREEN_BUDGET = 256
_RECHECK_COUNT = 12
_MIN_GAIN = 1e-9
_REQUIREMENTS = (
    ("ReqStr", "Str"),
    ("ReqDex", "Dex"),
    ("ReqInt", "Int"),
    ("ManaCost", "ManaUnreserved"),
    ("LifeCost", "LifeUnreserved"),
)
_STATS = (*ADVISOR_STATS, *(stat for pair in _REQUIREMENTS for stat in pair))


def _does_not_worsen_requirements(
    base: Mapping[str, Any],
    candidate: Mapping[str, Any],
    *,
    ignore_attributes: bool,
) -> bool:
    for needed, available in _REQUIREMENTS:
        if ignore_attributes and needed.startswith("Req"):
            continue
        # A stat PoB omits for both cases does not establish a shortage.
        if available not in candidate and available not in base:
            continue
        before = max(0, base.get(needed, 0) - base.get(available, 0))
        after = max(0, candidate.get(needed, 0) - candidate.get(available, 0))
        if after > before:
            return False
    return min(0, candidate.get("SpiritUnreserved", 0)) >= min(
        0, base.get("SpiritUnreserved", 0)
    )


def _eligible_supports(catalogue: list[dict[str, Any]], level: int) -> set[str]:
    eligible = set()
    for gem in catalogue:
        if (
            gem["legacy"]
            or gem["unsupported"]
            or gem.get("fromItem")
            or gem.get("fromTree")
            or DELIVERY_TAGS.intersection(gem["tags"])
        ):
            continue
        # PATCH applies a different name at its native level, zero quality and enabled.
        default = next(
            (row for row in gem["requirements"] if row["level"] == gem["maxLevel"]),
            None,
        )
        if default is not None and default["character"] <= level:
            eligible.add(gem["name"])
    return eligible


def _candidate_sockets(
    engine: Engine,
    group: int,
    gems: list[dict[str, Any]],
    eligible: set[str],
    delivery: set[str],
    goal: str,
    metric: str,
) -> tuple[dict[int, str | None], dict[str, list[int]]]:
    options = engine.compatible_supports(group)
    if options.get("reason"):
        return {}, {}

    max_links = main_link_limit(engine, 1 + engine.profile.max_supports)
    if len(gems) < max_links:
        index = len(gems) + 1
        return {index: None}, {
            row["name"]: [index]
            for row in options["supports"]
            if row["compatible"] and row["name"] in eligible
        }

    socketed = {
        index: gem["name"]
        for index, gem in enumerate(gems, 1)
        if gem["support"] and gem["name"] not in delivery
    }
    if not socketed:
        return {}, {}
    removals = engine.what_if(
        [{"gem": {"group": group, "index": index, "name": None}} for index in socketed],
        stats=ADVISOR_STATS,
        full_dps=metric == "FullDPS",
    )
    base = removals["base"]["stats"]
    ordered = sorted(
        zip(socketed, removals["results"], strict=True),
        key=lambda pair: (-rank_gain(base, pair[1]["stats"], goal, metric), pair[0]),
    )
    candidates: dict[str, list[int]] = {}
    for index, _ in ordered:
        for row in engine.compatible_supports(group, replace_index=index)["supports"]:
            name = row["name"]
            if row["compatible"] and name in eligible and name != socketed[index]:
                candidates.setdefault(name, []).append(index)
    return socketed, candidates


def support_recommendations(
    engine: Engine, goal: str, lang: str, *, limit: int
) -> list[dict[str, Any]]:
    """Suggest independent, natively measured alternatives for one socket."""
    skills = engine.get_skills()
    group = skills["mainSocketGroup"]
    if not 1 <= group <= len(skills["groups"]):
        return []
    selected = skills["groups"][group - 1]
    if not selected["enabled"] or selected.get("noSupports"):
        return []
    if engine.profile.equipment_links_skills and selected.get("source"):
        return []

    current = engine.evaluate(ADVISOR_STATS)["stats"]
    metric = advisor_damage_stat(current)
    catalogue = engine.gems(support=True, requirements=True)
    eligible = _eligible_supports(catalogue, engine.summary()["level"])
    delivery = {
        gem["name"] for gem in catalogue if DELIVERY_TAGS.intersection(gem["tags"])
    }
    socketed, candidates = _candidate_sockets(
        engine, group, selected["gems"], eligible, delivery, goal, metric
    )
    probes = [(name, indices[0]) for name, indices in candidates.items()][
        :_SCREEN_BUDGET
    ]
    if not probes:
        return []

    def measure(
        changes: list[tuple[str, int]],
    ) -> tuple[dict[str, Any], list[tuple[float, str, int, dict[str, Any]]]]:
        response = engine.what_if(
            [
                {"gem": {"group": group, "index": index, "name": name}}
                for name, index in changes
            ],
            stats=_STATS,
            full_dps=metric == "FullDPS",
        )
        base = response["base"]["stats"]
        results = [
            (rank_gain(base, row["stats"], goal, metric), name, index, row["stats"])
            for (name, index), row in zip(changes, response["results"], strict=True)
            if _does_not_worsen_requirements(
                base,
                row["stats"],
                ignore_attributes=skills["ignoreAttributeRequirements"],
            )
        ]
        return base, results

    base, measured = measure(probes)
    if len(socketed) > 1:
        strongest = sorted(measured, key=lambda row: (-row[0], row[1], row[2]))
        alternatives = [
            (name, index)
            for gain, name, _, _ in strongest[:_RECHECK_COUNT]
            if gain > _MIN_GAIN
            for index in candidates[name][1:]
        ]
        if alternatives:
            _, measured_alternatives = measure(alternatives)
            measured.extend(measured_alternatives)

    recommendations: list[dict[str, Any]] = []
    seen: set[str] = set()
    for gain, name, index, stats in sorted(
        measured, key=lambda row: (-row[0], row[1], row[2])
    ):
        if gain <= _MIN_GAIN or len(recommendations) >= limit:
            break
        if name in seen:
            continue
        seen.add(name)
        previous = socketed[index]
        if previous is None:
            subtitle = "보조 젬 추가" if lang == "ko" else "Add support gem"
        else:
            action = "교체" if lang == "ko" else "Replace"
            subtitle = f"{action} · {previous} → {name}"
        recommendations.append(
            {
                "kind": "support",
                "title": name,
                "subtitle": subtitle,
                "removeGem": previous,
                "_gain": gain,
                "dpsDeltaPct": delta_pct(base.get(metric), stats.get(metric)),
                "ehpDeltaPct": delta_pct(base.get("TotalEHP"), stats.get("TotalEHP")),
                "canApply": True,
                "applyPayload": {
                    "type": "patch_gem",
                    "group": group,
                    "index": index,
                    "name": name,
                },
            }
        )
    return recommendations
