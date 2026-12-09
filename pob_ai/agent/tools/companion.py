"""루미너리와 용병을 두 독립 워커에서 최적화하는 도구."""

from collections.abc import Callable
from typing import Any
from uuid import uuid4

from pob_ai.companion import (
    CompanionOptions,
    export_pair,
    optimize_companion,
    start_actor,
)
from ..builds import SearchJob
from ..toolbox import Tool, ToolError
from .common import BUILD_PROPERTY, Context, schema


def tools(context: Context) -> list[Tool]:
    def optimize(args: dict[str, Any]) -> dict[str, Any]:
        name = args.get("build", "main")
        existing = name in context.sessions.names()
        if existing:
            session = context.sessions.get(name)
            if getattr(session.engine, "game", "poe1") == "poe2":
                raise ToolError(
                    "optimize_companion: Luminary companion co-optimization is only available for Path of Exile 1 builds"
                )
        else:
            with context.sessions.importing(name) as session:
                if "leader_code" in args:
                    session.engine.import_code(args["leader_code"])
                else:
                    start_actor(session.engine, leader=True)
        options = CompanionOptions(
            max_trials=args.get("max_trials", 64),
            ascendancy_points=args.get("ascendancy_points", 8),
            require_safe_link=args.get("require_safe_link", False),
            permanent_less_damage=args.get("permanent_less_damage"),
            mercenary_skills=tuple(
                args.get(
                    "mercenary_skills",
                    () if "mercenary_code" in args else ("Freezing Pulse", "Fireball"),
                )
            ),
        )

        def run(progress: Callable[[str], None]) -> dict[str, Any]:
            leader = session.engine
            original, title = leader.save_xml(), leader.summary()["name"]
            try:
                if existing and "leader_code" in args:
                    leader.import_code(args["leader_code"])
                with leader.isolated_copy(workers=1) as merc:
                    if "mercenary_code" in args:
                        merc.import_code(args["mercenary_code"])
                    else:
                        start_actor(merc, leader=False)
                    result = optimize_companion(leader, merc, options, progress)
                try:
                    files = export_pair(
                        result, context.out_dir / f"companion-{uuid4().hex}"
                    )
                except OSError as exc:
                    raise ToolError(
                        f"could not publish the companion pair: {exc}"
                    ) from exc
                trials = result.pop("trials")
                return {
                    "companion": {
                        **result,
                        **files,
                        "trialCount": len(trials),
                        "accepted": [row for row in trials if row.get("accepted")],
                    }
                }
            finally:
                leader.load_xml(original, title)

        with session.start_lock:
            session.require_idle()
            session.job = SearchJob(run)
        return {"state": "running", "build": name}

    return [
        Tool(
            "optimize_companion",
            "Co-optimize a Luminary and permanent mercenary under sustained boss conditions. Use the named leader or supply PoB codes. A new session starts a spellcaster model. Poll search_status for both desktop codes, the full report, native party buffs and upkeep. Omit an unknown hire penalty to measure pre-penalty DPS.",
            schema(
                {
                    "build": BUILD_PROPERTY,
                    "leader_code": {"type": "string", "minLength": 1},
                    "mercenary_code": {"type": "string", "minLength": 1},
                    "max_trials": {"type": "integer", "minimum": 1, "maximum": 256},
                    "ascendancy_points": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 8,
                    },
                    "permanent_less_damage": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 99,
                    },
                    "require_safe_link": {"type": "boolean"},
                    "mercenary_skills": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1},
                        "uniqueItems": True,
                    },
                }
            ),
            optimize,
        )
    ]
