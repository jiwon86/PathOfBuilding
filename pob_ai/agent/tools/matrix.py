"""전직 비교를 백그라운드에서 실행하고 결선 결과와 공유 코드를 저장한다."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from pob_ai.discover import Archetype, MatrixOptions, sweep_ascendancies
from pob_ai.search import BuildSearchOptions, Goal, Requirement

from ..builds import BuildSession
from ..goalspec import GOAL_SCHEMA
from ..steering import Steering
from ..toolbox import ToolError
from .ideas import IDEA_SCHEMA
from .portfolio import PORTFOLIO_PROPERTIES

_NAMES = {
    "type": "array",
    "items": {"type": "string", "minLength": 1},
    "uniqueItems": True,
}
MATRIX_PROPERTIES = {
    "ascendancies": {
        **_NAMES,
        "minItems": 1,
        "description": "Omit to scout every native main ascendancy.",
    },
    "pinned_slots": {
        **_NAMES,
        "description": "Keep only these current slots with their rolls and variants.",
    },
    "core_items": IDEA_SCHEMA["properties"]["items"],
    "combat_config": {
        "type": "object",
        "additionalProperties": {"type": ["boolean", "string", "number", "null"]},
        "description": "Native PoB combat values shared by every scout, finalist and export.",
    },
    "bloodline": {"type": "string", "minLength": 1},
    "bloodline_points": {"type": "integer", "minimum": 0, "maximum": 8},
    "variants": {"type": "array", "items": PORTFOLIO_PROPERTIES["archetypes"]["items"]},
    "variant_requirements": {
        "type": "object",
        "additionalProperties": GOAL_SCHEMA["properties"]["require"],
    },
    "finalists": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
    "include_in_finals": {
        **_NAMES,
        "description": "Ascendancy or exact Ascendancy / Variant labels.",
    },
    "workers": {"type": "integer", "minimum": 1, "maximum": 8, "default": 1},
}


def run_matrix(
    session: BuildSession,
    arguments: dict[str, Any],
    goal: Goal,
    search: BuildSearchOptions,
    steering: Steering,
    out_dir: Path,
    progress: Callable[[str], None],
) -> dict[str, Any]:
    engine = session.engine
    original, name = engine.save_xml(), engine.summary()["name"]
    requirements = {
        key: tuple(Requirement.from_spec(r) for r in rows)
        for key, rows in arguments.get("variant_requirements", {}).items()
    }
    options = MatrixOptions(
        ascendancies=tuple(arguments["ascendancies"])
        if "ascendancies" in arguments
        else None,
        bloodline=arguments.get("bloodline"),
        bloodline_points=arguments.get("bloodline_points"),
        pinned_slots=tuple(arguments.get("pinned_slots", ())),
        core_items=arguments.get("core_items", {}),
        combat_config=arguments.get("combat_config", {}),
        variants=tuple(Archetype.from_spec(v) for v in arguments.get("variants", ())),
        variant_requirements=requirements,
        finalists=arguments.get("finalists", 3),
        include_in_finals=tuple(arguments.get("include_in_finals", ())),
        workers=arguments.get("workers", 1),
        search=search,
    )
    result = sweep_ascendancies(engine, goal, options, progress)
    try:
        published = result.export(out_dir / f"matrix-{uuid4().hex}")
    except OSError as error:
        engine.load_xml(original, name)
        raise ToolError(f"could not publish matrix finalists: {error}") from error
    except Exception:
        engine.load_xml(original, name)
        raise
    winner = result.winner
    session.pinned_slots = set(winner.archetype.items)
    session.pinned_passives = set(winner.pinned_passives)
    session.config = dict(engine.get_config()["changed"])
    session.goal = replace(
        goal, requirements=(*goal.requirements, *requirements.get(winner.variant, ()))
    )
    session.steering = replace(
        steering, kept_gems=steering.kept_gems.union(winner.archetype.supports)
    )
    return {
        **{
            k: published[k]
            for k in ("winner", "finalists", "codeFiles", "summaryFile", "ranking")
        },
        "candidates": [
            {
                "name": row["name"],
                **{
                    k: {
                        stat: row[k][stat]
                        for stat in ("fitness", "passes", "conditions")
                    }
                    for k in ("scout", "final")
                    if k in row
                },
                **({"error": row["error"]} if "error" in row else {}),
            }
            for row in published["candidates"]
        ],
    }
