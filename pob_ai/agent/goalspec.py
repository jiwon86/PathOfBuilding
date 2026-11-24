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
        "Default: CombinedDPS × TotalEHP^0.5, capped elemental resists, usable gear/gems and "
        "sustainable skills. Imported builds preserve maximum hits for converted elements."
    ),
    "additionalProperties": False,
    "properties": {
        "defence_weight": {
            "type": "number",
            "exclusiveMinimum": 0,
            "description": "Defence exponent. Default 0.5.",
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
            "description": "Replaces offence/defence entirely: stat name to exponent.",
            "additionalProperties": {"type": "number", "exclusiveMinimum": 0},
            "minProperties": 1,
        },
        "require": {
            "type": "array",
            "description": "Add or replace a requirement. Each tolerance below minimum halves fitness.",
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
    base = balanced_goal(
        offence=spec.get(
            "offence", next(iter(default.maximize)) if default else "CombinedDPS"
        ),
        defence=spec.get("defence", "TotalEHP"),
        defence_weight=spec.get("defence_weight", 0.5),
    )
    requirements = {r.label: r for r in (default or base).requirements}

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
