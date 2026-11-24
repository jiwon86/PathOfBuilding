"""A paired build search as an agent tool, including the two importable results."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable
from uuid import uuid4

from pob_ai.discover import Idea, IdeaTrial, TrialBuild, try_idea
from pob_ai.search import BuildSearchOptions, Goal
from pob_ai.validate import CAUTION, ERROR, LIKE_FOR_LIKE, damage, damage_stat

from ..builds import BuildSession
from ..steering import Steering
from ..toolbox import ToolError
from .common import ALT_VARIANTS_PROPERTY, SOCKET_GROUP_PROPERTY, schema

_NAME = {"type": "string", "minLength": 1}
_POSITIVE = {"type": "integer", "minimum": 1}
_AFFIXES = {
    "type": "array",
    "items": schema(
        {"mod": _NAME, "range": {"type": "number", "minimum": 0, "maximum": 1}},
        ["mod"],
    ),
}
_LINE_OPTIONS = {
    "variant": _NAME,
    "alt_variants": ALT_VARIANTS_PROPERTY,
    "without": {"type": "array", "items": _POSITIVE, "uniqueItems": True},
}
_ITEM = {
    "type": "object",
    "unevaluatedProperties": False,
    "oneOf": [
        {
            "properties": {"unique": _NAME, "raw": _NAME, **_LINE_OPTIONS},
            "oneOf": [{"required": ["unique"]}, {"required": ["raw"]}],
        },
        {
            "properties": {
                "craft": schema(
                    {
                        "base": _NAME,
                        "name": _NAME,
                        "prefixes": _AFFIXES,
                        "suffixes": _AFFIXES,
                    },
                    ["base"],
                )
            },
            "required": ["craft"],
        },
        {"properties": {"remove": {"const": True}}, "required": ["remove"]},
    ],
}
IDEA_SCHEMA = schema(
    {
        "name": _NAME,
        "items": {
            "type": "object",
            "propertyNames": _NAME,
            "additionalProperties": _ITEM,
            "description": 'Equipment by exact slot name. Use {"remove": true} to keep a slot empty.',
        },
        "skills": {
            "type": "array",
            "items": SOCKET_GROUP_PROPERTY,
            "description": "Extra socket groups, for example a mark that enables an item's modifier.",
        },
    },
    ["name"],
)
IDEA_SCHEMA["anyOf"] = [
    {"required": ["items"], "properties": {"items": {"minProperties": 1}}},
    {"required": ["skills"], "properties": {"skills": {"minItems": 1}}},
]


def _build_result(build: TrialBuild) -> dict[str, Any]:
    profile = build.profile
    stats = profile["stats"]
    result: dict[str, Any] = {
        "fitness": build.fitness,
        "honest": build.search.honest,
        "damageStat": damage_stat(stats),
        "asConfigured": {"damage": damage(profile), "TotalEHP": stats.get("TotalEHP")},
        "passes": build.passes,
        "requirementsMissed": build.shortfalls,
        "blockingWarnings": build.search.warnings,
        "findings": [
            {"weight": finding.weight, "rule": finding.rule, "says": finding.message}
            for finding in build.findings
            if finding.weight in (ERROR, CAUTION)
        ],
    }
    for name in ("nothingAssumed", "afterBeingHit", "flasksNotInUse"):
        if name in profile["circumstances"]:
            result[name] = {
                "damage": damage(profile, name),
                "TotalEHP": profile["circumstances"][name].get("TotalEHP"),
            }
    if any(profile["unmodelled"].values()):
        result["unmodelled"] = {
            kind: lines for kind, lines in profile["unmodelled"].items() if lines
        }
    if build.search.shortfalls_without_flasks:
        result["requirementsMissedWithoutFlasks"] = (
            build.search.shortfalls_without_flasks
        )
    return result


def _export(trial: IdeaTrial, out_dir: Path) -> dict[str, Any]:
    without, with_idea = _build_result(trial.without), _build_result(trial.with_idea)
    result = {
        "name": trial.idea.name,
        "without": without,
        "withIdea": with_idea,
        "nothingAssumedMeans": LIKE_FOR_LIKE,
        "lineShareMeans": "Fraction of damage × √TotalEHP lost when removing that line under nothingAssumed.",
        "lines": {
            slot: [
                {
                    "index": line.index,
                    "line": line.line,
                    "share": line.share,
                    "reactsTo": list(line.reacts_to),
                    **({"note": line.note} if line.note else {}),
                }
                for line in lines
            ]
            for slot, lines in trial.lines.items()
        },
        "unexplained": trial.unexplained,
    }
    # Publish the pair together. Each trial owns its files, even across sessions or server restarts.
    folder = out_dir.resolve()
    destination = folder / f"idea-{uuid4().hex}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=folder) as temporary:
            pair = Path(temporary) / "codes"
            pair.mkdir()
            for name, build, summary in (
                ("without.txt", trial.without, without),
                ("with.txt", trial.with_idea, with_idea),
            ):
                (pair / name).write_text(build.code, encoding="utf-8")
                summary["codeFile"] = str(destination / name)
            pair.rename(destination)
    except OSError as error:
        raise ToolError(
            f"could not export the two PoB share codes to {folder}: {error}"
        ) from error
    return result


def run_trial(
    session: BuildSession,
    idea: Idea,
    goal: Goal,
    options: BuildSearchOptions,
    steering: Steering,
    out_dir: Path,
    progress: Callable[[str], None],
) -> dict[str, Any]:
    engine = session.engine
    start = engine.save_xml()
    trial = try_idea(engine, start, idea, goal, options, progress=progress)
    try:
        result = _export(trial, out_dir)
    except Exception:
        # Discovery restores failed searches. Exporting a completed trial is this layer's job.
        if not engine.closed:
            engine.load_xml(start)
        raise
    session.pinned_slots.update(idea.items)
    session.goal = goal
    session.steering = steering
    return result
