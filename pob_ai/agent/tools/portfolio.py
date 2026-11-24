"""Publish tournament measurements, share codes and the winning session state."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from pob_ai.discover import (
    Archetype,
    PortfolioOptions,
    PortfolioResult,
    PortfolioStage,
    run_portfolio,
)
from pob_ai.search import BuildSearchOptions, Goal
from pob_ai.validate import CAUTION, ERROR

from ..builds import BuildSession
from ..steering import Steering
from ..toolbox import ToolError
from .common import schema
from .ideas import IDEA_SCHEMA, _build_result

_NAME = {"type": "string", "minLength": 1}
_ARCHETYPE = schema(
    {
        **IDEA_SCHEMA["properties"],
        "ascendancy": _NAME,
        "bloodline": _NAME,
        "stack_stats": {
            "type": "object",
            "additionalProperties": {"type": "number", "exclusiveMinimum": 0},
            "description": "First-round stat weights.",
        },
        "passives": {
            "type": "array",
            "items": {"type": ["string", "integer"], "minLength": 1},
            "uniqueItems": True,
            "description": "Reachable notable or keystone names or IDs to allocate and pin.",
        },
        "supports": {
            "type": "array",
            "items": _NAME,
            "uniqueItems": True,
            "description": "Supports to link and keep in the main group.",
        },
        "config": {
            "type": "object",
            "additionalProperties": {"type": ["boolean", "string", "number", "null"]},
        },
    },
    ["name"],
)
PORTFOLIO_PROPERTIES = {
    "archetypes": {"type": "array", "minItems": 2, "maxItems": 5, "items": _ARCHETYPE},
    "finalists": {"type": "integer", "minimum": 1, "maximum": 2, "default": 1},
}


def _measure(stage: PortfolioStage) -> dict[str, Any]:
    metrics = _build_result(stage.build)
    metrics["fitness"] = stage.fitness
    metrics["passes"] = stage.passes
    metrics["findings"] = [
        {"weight": f.weight, "rule": f.rule, "says": f.message}
        for f in stage.findings
        if f.weight in (ERROR, CAUTION)
    ]
    for condition, stats in stage.conditions.items():
        metrics[condition] = {
            "damage": stats.get(metrics["damageStat"], 0),
            "TotalEHP": stats.get("TotalEHP"),
        }
    return metrics


def _publish(result: PortfolioResult, out_dir: Path) -> dict[str, Any]:
    rows: dict[str, dict[str, Any]] = {}
    for entry in result.candidates:
        rows[entry.archetype.name] = {
            "name": entry.archetype.name,
            **({"scout": _measure(entry.scout)} if entry.scout else {}),
            **({"final": _measure(entry.final)} if entry.final else {}),
            **({"error": entry.error} if entry.error else {}),
        }
    folder = out_dir.resolve()
    destination = folder / f"portfolio-{uuid4().hex}"
    paths: dict[str, str] = {}
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=folder) as temporary:
            stage = Path(temporary) / "codes"
            stage.mkdir()
            for rank, entry in enumerate(result.finalists, 1):
                assert entry.final is not None
                filename = "winner.txt" if rank == 1 else f"finalist-{rank}.txt"
                (stage / filename).write_text(entry.final.build.code, encoding="utf-8")
                paths[entry.archetype.name] = str(destination / filename)
                rows[entry.archetype.name]["final"]["codeFile"] = str(
                    destination / filename
                )
            stage.rename(destination)
    except OSError as error:
        raise ToolError(
            f"could not export finalist share codes to {folder}: {error}"
        ) from error
    name = result.winner.archetype.name
    return {
        "winner": name,
        "codeFile": paths[name],
        "finalists": list(paths),
        "candidates": list(rows.values()),
        "codeFiles": paths,
        "ranking": "Playable builds first, then fitness under the seed's common combat settings and flask-off requirement floors.",
    }


def run_tournament(
    session: BuildSession,
    specs: list[dict[str, Any]],
    finalists: int,
    goal: Goal,
    options: BuildSearchOptions,
    steering: Steering,
    out_dir: Path,
    progress: Callable[[str], None],
) -> dict[str, Any]:
    engine = session.engine
    start, name = engine.save_xml(), engine.summary()["name"]
    archetypes = [Archetype.from_spec(spec) for spec in specs]
    result = run_portfolio(
        engine, archetypes, goal, PortfolioOptions(options, finalists), progress
    )
    try:
        published = _publish(result, out_dir)
    except Exception:
        if not engine.closed:
            engine.load_xml(start, name)
        raise
    winner = result.winner.archetype
    session.pinned_slots.update(winner.items)
    session.pinned_passives.update(result.winner.pinned_passives)
    session.goal = goal
    session.steering = replace(
        steering, kept_gems=steering.kept_gems.union(winner.supports)
    )
    for key, value in winner.config.items():
        if value is None:
            session.config.pop(key, None)
        else:
            session.config[key] = value
    return published
