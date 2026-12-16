"""Goals as a model states them: the balanced goal, adjusted.

A model rarely wants to write a whole goal. It starts from ``pob_ai.search.balanced_goal`` and says
what is different for this build: how much defence counts, what else is required, which of the usual
requirements do not apply.
"""

from __future__ import annotations

import difflib
import sys
from dataclasses import replace
from typing import Any, Iterable, Mapping

from pob_ai.search import Goal, Requirement, balanced_goal

from .toolbox import ToolError

USE_INTERVAL_PROPERTY = {
    "type": "number",
    "exclusiveMinimum": 0,
    "description": "Seconds between main skill uses for average upkeep, bounded by cooldown. PoB stats stay unchanged.",
}


def use_interval(arguments: Mapping[str, Any]) -> float | None:
    """Read an optional interval, including calls made directly from Python."""
    if "use_interval_sec" not in arguments:
        return None
    value = arguments["use_interval_sec"]
    if type(value) not in (int, float) or not 0 < value <= sys.float_info.max:
        raise ToolError("use_interval_sec must be a finite positive number of seconds")
    return float(value)


GOAL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "Defaults to CombinedDPS × TotalEHP^0.25 × (Physical × weakest elemental max hit)^0.125 "
        "(total defence exponent 0.5) with resistance, attribute and sustain floors. "
        "Pass max_hit_weight: 0 for pure TotalEHP; movement_weight uses effective speed."
    ),
    "additionalProperties": False,
    "patternProperties": {
        "^(?:max_hit_weight|movement_weight|min_phys_max_hit|min_ele_max_hit|min_chaos_max_hit)(?![\\s\\S])": {
            "type": "number",
            "minimum": 0,
        }
    },
    "properties": {
        "use_interval_sec": USE_INTERVAL_PROPERTY,
        "defence_weight": {
            "type": "number",
            "exclusiveMinimum": 0,
            "description": "Default 0.5.",
        },
        "offence": {
            "type": "string",
            "default": "CombinedDPS",
        },
        "defence": {
            "type": "string",
            "default": "TotalEHP",
        },
        "maximize": {
            "type": "object",
            "description": "Replace all objective weights.",
            "additionalProperties": {"type": "number", "exclusiveMinimum": 0},
            "minProperties": 1,
        },
        "require": {
            "type": "array",
            "description": "Each tolerance below minimum halves fitness.",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["stat", "min"],
                "properties": {
                    "stat": {
                        "description": "Stat or sum of stats.",
                        "type": ["string", "array"],
                        "items": {"type": "string"},
                        "minItems": 1,
                    },
                    "min": {
                        "description": "Number or stat name.",
                        "type": ["number", "string"],
                    },
                    "tolerance": {"type": "number", "exclusiveMinimum": 0},
                },
            },
        },
        "without": {
            "type": "array",
            "description": "Drop default requirements by their search_status labels.",
            "items": {"type": "string"},
        },
    },
}


def goal_from_spec(
    spec: Mapping[str, Any] | None, *, default: Goal | None = None
) -> Goal:
    """The goal a spec describes. Raises ``ToolError`` for a spec that cannot be meant."""
    spec = spec or {}
    if default is not None and not spec:
        return default
    # 명시적 maximize 교체 시 max_hit_weight가 없으면 0.0을 유지하고,
    # 일반 균형 목표에서는 None을 넘겨 balanced_goal의 기본 방어 양분(TotalEHP + 최대 피격)을 적용한다.
    explicit_maximize = "maximize" in spec
    keep_default_objective = (
        default is not None
        and not explicit_maximize
        and not any(
            key in spec for key in ("defence", "defence_weight", "max_hit_weight")
        )
    )
    resolved_max_hit: float | None
    if keep_default_objective:
        assert default is not None
        resolved_max_hit = default.max_hit_weight
    elif explicit_maximize:
        resolved_max_hit = spec.get("max_hit_weight", 0.0)
    else:
        resolved_max_hit = spec.get("max_hit_weight")

    base = balanced_goal(
        offence=spec.get(
            "offence", next(iter(default.maximize)) if default else "CombinedDPS"
        ),
        defence=spec.get("defence", "TotalEHP"),
        defence_weight=spec.get("defence_weight", 0.5),
        max_hit_weight=resolved_max_hit,
        min_phys_max_hit=spec.get("min_phys_max_hit", 0.0),
        min_ele_max_hit=spec.get("min_ele_max_hit", 0.0),
        min_chaos_max_hit=spec.get("min_chaos_max_hit", 0.0),
        movement_weight=spec.get("movement_weight", 0.0),
    )
    requirements = {r.label: r for r in (default or base).requirements}
    if default:
        for requirement in base.requirements:
            if requirement.label.endswith("MaximumHitTaken"):
                old = requirements.get(requirement.label)
                if (
                    old is None
                    or isinstance(old.minimum, (int, float))
                    and old.minimum < float(requirement.minimum)
                ):
                    requirements[requirement.label] = requirement

    dropped = list(spec.get("without", ()))
    if default is not None:
        # Old saved goal specs may omit the conventional cap by its original label.
        for element in ("Fire", "Cold", "Lightning"):
            original, current = element + "Resist", element + "MaximumHitTaken"
            if (
                original not in requirements
                and original in dropped
                and current in requirements
            ):
                dropped = [current if label == original else label for label in dropped]
    unknown = [label for label in dropped if label not in requirements]
    if unknown:
        raise ToolError(
            f"goal.without names requirements the default goal does not have: {unknown}; "
            f"it has {sorted(requirements)}"
        )
    for label in dict.fromkeys(dropped):
        del requirements[label]

    for entry in spec.get("require", ()):
        requirement = Requirement.from_spec(entry)
        existing = requirements.get(requirement.label)
        if existing is not None:
            # A new value for a default requirement keeps how that requirement is judged (the
            # one on life sustain also counts what the build does to itself).
            requirement = replace(
                existing,
                minimum=requirement.minimum,
                tolerance=requirement.tolerance,
            )
        requirements[requirement.label] = requirement

    if explicit_maximize:
        maximize = dict(spec["maximize"])
    elif keep_default_objective:
        # 기본 Goal에 require/without 등만 덧붙일 때 기존 방어 가중치 양분을 그대로 보존한다.
        assert default is not None
        maximize = dict(default.maximize)
        if "offence" in spec:
            old_offence = next(iter(default.maximize))
            if spec["offence"] != old_offence:
                weight = maximize.pop(old_offence)
                if spec["offence"] in maximize:
                    raise ToolError(
                        f"goal.offence '{spec['offence']}' conflicts with an existing objective stat; "
                        "use goal.maximize or specify goal.defence explicitly"
                    )
                maximize = {spec["offence"]: weight, **maximize}
    else:
        maximize = dict(base.maximize)
    if "movement_weight" in spec:
        if spec["movement_weight"]:
            maximize["EffectiveMovementSpeedMod"] = spec["movement_weight"]
        elif not explicit_maximize:
            # 기본 Goal에 있던 이동 가중치를 명시적 movement_weight=0으로 해제할 수 있게 한다.
            maximize.pop("EffectiveMovementSpeedMod", None)
    return Goal(
        maximize=maximize,
        requirements=tuple(requirements.values()),
        max_hit_weight=default.max_hit_weight
        if keep_default_objective and default is not None
        else base.max_hit_weight,
        use_interval_sec=use_interval(spec)
        or (default.use_interval_sec if default is not None else None),
    )


def describe_goal(goal: Goal) -> dict[str, Any]:
    """A goal in the words of the spec, for showing a model what is in effect."""
    return {
        "maximize": dict(goal.maximize),
        **({"max_hit_weight": goal.max_hit_weight} if goal.max_hit_weight else {}),
        **(
            {"use_interval_sec": goal.use_interval_sec} if goal.use_interval_sec else {}
        ),
        "require": [
            {
                "label": requirement.label,
                "min": requirement.minimum,
                "tolerance": requirement.tolerance,
            }
            for requirement in goal.requirements
        ],
    }


# 주 스킬이 장비 부족 등으로 비활성화될 때 PoB가 출력을 생략하는 비용·흡수 지표.
_DISABLED_SKILL_OMITTED_STATS = frozenset(
    {
        "ESCost",
        "ESPerSecondCost",
        "ManaCost",
        "ManaPerSecondCost",
        "LifeCost",
        "LifePerSecondCost",
        "EnergyShieldLeechGainRate",
        "LifeLeechGainRate",
        "ManaLeechGainRate",
    }
)
_EQUIPMENT_DISABLE_KEYWORDS = (
    "weapon",
    "shield",
    "quiver",
    "bow",
    "staff",
    "wand",
    "mace",
    "sword",
    "axe",
    "dagger",
    "claw",
    "spear",
    "crossbow",
    "flail",
    "unarmed",
)


def check_stats(
    goal: Goal,
    reported: Iterable[str],
    *,
    main_skill: Mapping[str, Any] | None = None,
) -> None:
    """Refuse a goal that names stats Path of Building does not report for the build.

    A misspelt stat counts as zero without any sign of it, so it is caught here. Requirement stats PoB
    only reports while something asks for them (``ReqStr``) cannot be told from a typo and pass,
    and so do the stats a goal reads only when PoB has them (net regeneration, for a build that
    damages itself): ``Goal.required_stats`` leaves those out.
    """
    known = set(reported)
    missing = [
        name
        for name in goal.required_stats
        if name not in known and not name.startswith("Req")
    ]
    if not missing:
        return
    # 오타(비활성 스킬 생략 목록 밖의 미존재 스탯)는 비활성 여부와 무관하게 우선 거절한다.
    unexplained = [
        name for name in missing if name not in _DISABLED_SKILL_OMITTED_STATS
    ]
    if not unexplained and main_skill and main_skill.get("disabled"):
        # 무기·방패 제한 스킬이 비활성화되면 PoB가 ESCost 등 스킬 비용 지표를 생략한다.
        # Life 전용 목표 등 정상 경로는 보존하고, 비용 누락으로 막힌 경우에만 명확한 사유를 안내한다.
        skill_name = main_skill.get("name") or "the main skill"
        reason = main_skill.get("disableReason") or "it cannot be used as configured"
        needs_gear = any(word in reason.lower() for word in _EQUIPMENT_DISABLE_KEYWORDS)
        hint = (
            " Equip compatible starter gear with equip_item "
            "(pass pin=false so searches can upgrade it)."
            if needs_gear
            else ""
        )
        raise ToolError(
            f"Main skill '{skill_name}' is disabled ({reason}), so Path of Building "
            f"does not calculate its damage or skill costs.{hint}"
        )
    name = unexplained[0] if unexplained else missing[0]
    close = difflib.get_close_matches(name, known, n=4)
    hint = f"; close names: {close}" if close else ""
    raise ToolError(
        f"Path of Building reports no stat named '{name}' for this build{hint}. "
        "Use get_stats with a query to find the name."
    )
