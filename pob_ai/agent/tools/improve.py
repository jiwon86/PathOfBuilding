"""Budget schema and transactional publication of an upgrade in an agent session."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from pob_ai.improve import UpgradeBudget, export_upgrade, improve_build
from pob_ai.search import BuildSearchOptions, Goal

from ..builds import BuildSession
from ..steering import Steering

_LIMIT = {"type": ["integer", "null"], "minimum": 0}
UPGRADE_PROPERTIES: dict[str, Any] = {
    "scope": {
        "type": "string",
        "enum": ["surgical", "moderate", "full"],
        "default": "moderate",
    },
    "max_gear_slots": {
        **_LIMIT,
        "description": "Distinct equipment and jewel slots across all rounds. Null is unlimited.",
    },
    "max_flask_slots": {
        **_LIMIT,
        "description": "Distinct flask slots across all rounds.",
    },
    "max_respec_points": {
        **_LIMIT,
        "description": "Original passive points available to refund.",
    },
    "preserve_core": {"type": "boolean", "default": True},
    "links": {
        "type": "integer",
        "minimum": 1,
        "maximum": 6,
        "description": "Default uses the main group's available linked sockets.",
    },
}


def upgrade_budget(arguments: dict[str, Any]) -> UpgradeBudget:
    return UpgradeBudget.for_scope(
        arguments.get("scope", "moderate"),
        **{
            k: arguments[k]
            for k in (
                "max_gear_slots",
                "max_flask_slots",
                "max_respec_points",
                "rounds",
                "preserve_core",
            )
            if k in arguments
        },
    )


def run_upgrade(
    session: BuildSession,
    budget: UpgradeBudget,
    goal: Goal,
    options: BuildSearchOptions,
    steering: Steering,
    links: int | None,
    out_dir: Path,
    progress: Callable[[str], None],
) -> dict[str, Any]:
    engine = session.engine
    xml, name = engine.save_xml(), engine.summary()["name"]
    result = improve_build(
        engine,
        budget,
        goal,
        options=options,
        pinned_slots=session.pinned_slots,
        links=links,
        progress=progress,
    )
    try:
        report = export_upgrade(result, out_dir)
    except BaseException:
        engine.load_xml(xml, name)
        raise
    session.goal, session.steering = goal, steering
    return {"improvement": report}
