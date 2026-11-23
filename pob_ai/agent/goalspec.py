"""Goals as a model states them: the balanced goal, adjusted.

A model rarely wants to write a whole goal. It starts from ``pob_ai.search.balanced_goal`` and says
what is different for this build: how much defence counts, what else is required, which of the usual
requirements do not apply.
"""

from __future__ import annotations

import difflib
from dataclasses import replace
from typing import Any, Iterable, Mapping

from pob_ai.search import Goal, Requirement, balanced_goal

from .toolbox import ToolError

GOAL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "What the search maximises and what the build has to meet. Omitted fields keep the balanced "
        "default: CombinedDPS x TotalEHP^0.5 with capped elemental resistances, attributes for gems "
        "and items, mana and energy shield for one use of the skill, and regeneration and leech "
        "that cover the skill's cost per second in mana, life and energy shield, after what the "
        "build does to itself (Righteous Fire, say)."
    ),
    "additionalProperties": False,
    "properties": {
        "defence_weight": {
            "type": "number",
            "exclusiveMinimum": 0,
            "description": "Exponent of the defence stat; 0.5 by default, higher for a sturdier build.",
        },
        "offence": {
            "type": "string",
            "description": "Stat that measures damage. Default CombinedDPS.",
        },
        "defence": {
            "type": "string",
            "description": "Stat that measures survival. Default TotalEHP.",
        },
        "maximize": {
            "type": "object",
            "description": "Replaces offence/defence entirely: stat name to exponent.",
            "additionalProperties": {"type": "number", "exclusiveMinimum": 0},
            "minProperties": 1,
        },
        "require": {
            "type": "array",
            "description": (
                "Further requirements, or new values for the default ones (same stat). A shortfall "
                "halves fitness for every `tolerance` the stat is short."
            ),
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["stat", "min"],
                "properties": {
                    "stat": {
                        "description": "A stat, or several that count together.",
                        "anyOf": [
                            {"type": "string"},
                            {
                                "type": "array",
                                "items": {"type": "string"},
                                "minItems": 1,
                            },
                        ],
                    },
                    "min": {
                        "description": "A number, or the name of a stat to reach.",
                        "anyOf": [{"type": "number"}, {"type": "string"}],
                    },
                    "tolerance": {"type": "number", "exclusiveMinimum": 0},
                },
            },
        },
        "without": {
            "type": "array",
            "description": (
                "Default requirements that do not apply to this build, by their label "
                "(as search_status and build_report list them)."
            ),
            "items": {"type": "string"},
        },
    },
}


def goal_from_spec(spec: Mapping[str, Any] | None) -> Goal:
    """The goal a spec describes. Raises ``ToolError`` for a spec that cannot be meant."""
    spec = spec or {}
    base = balanced_goal(
        offence=spec.get("offence", "CombinedDPS"),
        defence=spec.get("defence", "TotalEHP"),
        defence_weight=spec.get("defence_weight", 0.5),
    )
    requirements = {requirement.label: requirement for requirement in base.requirements}

    dropped = list(spec.get("without", ()))
    unknown = [label for label in dropped if label not in requirements]
    if unknown:
        raise ToolError(
            f"goal.without names requirements the default goal does not have: {unknown}; "
            f"it has {sorted(requirements)}"
        )
    for label in dropped:
        del requirements[label]

    for entry in spec.get("require", ()):
        stat = entry["stat"]
        minimum = entry["min"]
        default_tolerance = (
            10.0 if isinstance(minimum, str) else max(abs(minimum) * 0.1, 1.0)
        )
        requirement = Requirement(
            stat if isinstance(stat, str) else tuple(stat),
            minimum,
            entry.get("tolerance", default_tolerance),
        )
        default = requirements.get(requirement.label)
        if default is not None:
            # A new value for a default requirement keeps how that requirement is judged (the
            # one on life sustain also counts what the build does to itself).
            requirement = replace(
                default,
                minimum=requirement.minimum,
                tolerance=requirement.tolerance,
            )
        requirements[requirement.label] = requirement

    return Goal(
        maximize=dict(spec.get("maximize") or base.maximize),
        requirements=tuple(requirements.values()),
    )


def describe_goal(goal: Goal) -> dict[str, Any]:
    """A goal in the words of the spec, for showing a model what is in effect."""
    return {
        "maximize": dict(goal.maximize),
        "require": [
            {
                "label": requirement.label,
                "min": requirement.minimum,
                "tolerance": requirement.tolerance,
            }
            for requirement in goal.requirements
        ],
    }


def check_stats(goal: Goal, reported: Iterable[str]) -> None:
    """Refuse a goal that names stats Path of Building does not report for the build.

    A misspelt stat counts as zero without any sign of it, so it is caught here. Requirement stats PoB
    only reports while something asks for them (``ReqStr``) cannot be told from a typo and pass,
    and so do the stats a goal reads only when PoB has them (net regeneration, for a build that
    damages itself): ``Goal.required_stats`` leaves those out.
    """
    known = set(reported)
    for name in goal.required_stats:
        if name in known or name.startswith("Req"):
            continue
        close = difflib.get_close_matches(name, known, n=4)
        hint = f"; close names: {close}" if close else ""
        raise ToolError(
            f"Path of Building reports no stat named '{name}' for this build{hint}. "
            "Use get_stats with a query to find the name."
        )
