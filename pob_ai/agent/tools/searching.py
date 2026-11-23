"""Tools for letting the searches fill in a build, in the background."""

from __future__ import annotations

from typing import Any

from pob_ai.discover import Idea
from pob_ai.search import (
    EQUIPMENT_SLOTS,
    FLASK_SLOTS,
    PARTS,
    BuildSearchOptions,
    BuildSearchResult,
    GearSearchOptions,
    JewelSearchOptions,
    RareQuality,
    SupportSearchOptions,
    TreeSearchOptions,
    search_build,
)

from ..builds import BuildSession, SearchJob
from ..goalspec import GOAL_SCHEMA, check_stats, describe_goal, goal_from_spec
from ..report import build_report
from ..steering import (
    STEERING_PROPERTIES,
    Steering,
    check_steering,
    describe_ruled_out,
    steering_from,
)
from ..toolbox import Tool
from .common import BUILD_PROPERTY, Context, schema
from .ideas import IDEA_SCHEMA, run_trial

# How many examples of a kind a search summary lists before it only counts.
_EXAMPLES = 8
# The rarities PoB gives uniques (relics are uniques in another frame).
_UNIQUE_RARITIES = ("UNIQUE", "RELIC")

_SEARCH_PROPERTIES: dict[str, Any] = {
    "build": BUILD_PROPERTY,
    "goal": GOAL_SCHEMA,
    "parts": {
        "type": "array",
        "items": {"type": "string", "enum": list(PARTS)},
        "minItems": 1,
        "uniqueItems": True,
        "description": "What to search. Default all of them.",
    },
    "rare_tier": {
        "type": "integer",
        "minimum": 1,
        "maximum": 8,
        "description": (
            "How good the rare items are that the search may assume: 1 is the best "
            "tier of every modifier, 2 the one below (default), and so on. This is "
            "the budget: there are no prices."
        ),
    },
    "links": {
        "type": "integer",
        "minimum": 1,
        "maximum": 6,
        "description": "Gems in the main skill's socket group. Default 6.",
    },
    **STEERING_PROPERTIES,
    "exceptional_gems": {
        "type": "boolean",
        "description": "Allow awakened supports and the Enlighten kind. Default no.",
    },
    "include_unmodelled": {
        "type": "boolean",
        "description": (
            "Also consider uniques and passives with lines Path of Building cannot "
            "model. Their value is then only that of the lines it can. Default no."
        ),
    },
    "rounds": {"type": "integer", "minimum": 1, "maximum": 3},
    "effort": {
        "type": "string",
        "enum": ["quick", "normal"],
        "description": "quick looks less far and is for trying an idea out.",
    },
}


def _steering(
    context: Context, session: BuildSession, arguments: dict[str, Any]
) -> Steering:
    """What this search has to keep and must not use, checked against the build as it stands."""
    steering = steering_from(arguments, session.steering, context.data)
    skills = session.engine.get_skills()
    groups, main = skills["groups"], skills["mainSocketGroup"]
    linked = (
        {gem["name"] for gem in groups[main - 1]["gems"]}
        if 1 <= main <= len(groups)
        else set()
    )
    slots = session.engine.item_slots()
    held = {slot["name"]: slot.get("item") for slot in slots}
    # Only a unique has a title, and only a unique can be avoided by name.
    kept_uniques = {
        name: item["title"]
        for name in _kept_slots(session.pinned_slots, slots)
        if (item := held.get(name)) and item.get("rarity") in _UNIQUE_RARITIES
    }
    check_steering(steering, linked, session.pinned_passives, kept_uniques)
    return steering


def _kept_slots(
    pinned: set[str] | frozenset[str], slots: list[dict[str, Any]]
) -> set[str]:
    """The pinned slots, and the items holding a pinned abyssal jewel: replacing one would take
    the socket and the jewel with it."""
    holders = {
        slot["parent"]
        for slot in slots
        if slot["kind"] == "abyssal" and slot["name"] in pinned and "parent" in slot
    }
    return set(pinned) | holders


def _options(
    session: BuildSession, arguments: dict[str, Any], steering: Steering
) -> BuildSearchOptions:
    quick = arguments.get("effort", "normal") == "quick"
    include_unmodelled = arguments.get("include_unmodelled", False)
    rares = RareQuality(tier=arguments.get("rare_tier", 2))
    pinned = session.pinned_slots
    kept = _kept_slots(pinned, session.engine.item_slots())
    return BuildSearchOptions(
        tree=TreeSearchOptions(
            horizon=4 if quick else 6,
            refinements=2 if quick else 8,
            allow_unsupported=include_unmodelled,
            locked=frozenset(session.pinned_passives),
            excluded=steering.avoided_passives,
            # A pinned jewel keeps its socket; a socket pinned empty stays empty.
            locked_sockets=frozenset(pinned),
        ),
        gear=GearSearchOptions(
            slots=tuple(slot for slot in EQUIPMENT_SLOTS if slot not in kept),
            rares=rares,
            allow_unsupported=include_unmodelled,
            bases=1 if quick else 2,
            excluded_uniques=steering.avoided_uniques,
        ),
        flasks=GearSearchOptions(
            slots=tuple(slot for slot in FLASK_SLOTS if slot not in pinned),
            rares=rares,
            allow_unsupported=include_unmodelled,
            bases=2 if quick else 4,
            excluded_uniques=steering.avoided_uniques,
        ),
        jewels=JewelSearchOptions(
            rares=rares,
            allow_unsupported=include_unmodelled,
            bases=2 if quick else None,
            excluded_uniques=steering.avoided_uniques,
            locked=frozenset(pinned),
        ),
        supports=SupportSearchOptions(
            links=arguments.get("links", 6),
            exceptional=arguments.get("exceptional_gems", False),
            kept=steering.kept_gems,
            excluded=steering.avoided_gems,
        ),
        rounds=arguments.get("rounds", 2),
        parts=tuple(arguments.get("parts", PARTS)),
    )


def summarise(result: BuildSearchResult) -> dict[str, Any]:
    """What a search did, short enough to read at once."""
    rounds = []
    taken_off: list[str] = []
    mispredicted = 0
    left_out: dict[str, set[str]] = {"uniques": set(), "passives": set()}
    removed: dict[str, list[str]] = {"gems": [], "uniques": [], "passives": []}
    for search_round in result.rounds:
        described: dict[str, Any] = {}
        if search_round.supports is not None:
            described["supports"] = {
                "fitness": search_round.supports.fitness,
                "changes": len(search_round.supports.moves),
            }
            taken_off += [
                f"{item.gem}: {item.reason}" for item in search_round.supports.rejected
            ]
            removed["gems"] += search_round.supports.ruled_out
        for part, items in (
            ("gear", search_round.gear),
            ("flasks", search_round.flasks),
            ("jewels", search_round.jewels),
        ):
            if items is None:
                continue
            described[part] = {"fitness": items.fitness, "changes": len(items.moves)}
            taken_off += [
                f"{item.slot}: {item.name}: {item.reason}" for item in items.rejected
            ]
            left_out["uniques"].update(items.skipped_unsupported)
            removed["uniques"] += [
                f"{slot}: {title}" for slot, title in items.ruled_out
            ]
        if search_round.tree is not None:
            described["tree"] = {
                "fitness": search_round.tree.fitness,
                "changes": len(search_round.tree.moves),
            }
            if search_round.tree.socketed:
                # Sockets taken with the jewel they were judged by; the next jewel search
                # looks at them again.
                described["tree"]["socketsTaken"] = len(search_round.tree.socketed)
            mispredicted += len(search_round.tree.mispredictions)
            left_out["passives"].update(
                name for _, name in search_round.tree.skipped_unsupported
            )
            removed["passives"] += [name for _, name in search_round.tree.ruled_out]
        rounds.append(described)

    summary: dict[str, Any] = {
        "fitness": {"before": result.fitness_before, "after": result.fitness},
        "rounds": rounds,
        "requirementsMissed": result.shortfalls,
        "blockingWarnings": result.warnings,
    }
    if result.shortfalls_without_flasks:
        # Met only because the flasks count as up all the time: by how much each is missed
        # with their in-use boxes unticked.
        summary["requirementsMissedWithoutFlasks"] = result.shortfalls_without_flasks
    if any(removed.values()):
        # What the build had although it was ruled out; a search takes that out before it starts.
        summary["removedAsRuledOut"] = {
            kind: names for kind, names in removed.items() if names
        }
    if taken_off:
        # Looked best, but Path of Building warned once it was really in place, so it was undone.
        summary["takenOffAgain"] = taken_off[:_EXAMPLES]
    if mispredicted:
        summary["mispredictedPassives"] = mispredicted
    if any(left_out.values()):
        # Not considered because Path of Building cannot model all of their lines.
        summary["leftOutAsUnmodelled"] = {
            kind: {"count": len(names), "examples": sorted(names)[:_EXAMPLES]}
            for kind, names in left_out.items()
            if names
        }
    return summary


def tools(context: Context) -> list[Tool]:
    def start_search(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.sessions.get(arguments.get("build", "main"))
        with session.start_lock:
            session.require_idle()
            return start_on(session, arguments)

    def start_on(session: BuildSession, arguments: dict[str, Any]) -> dict[str, Any]:
        if "goal" in arguments:
            goal = goal_from_spec(arguments["goal"])
        else:
            goal = session.goal or goal_from_spec(None)
        engine = session.engine
        check_stats(goal, engine.evaluate("all")["stats"])
        steering = _steering(context, session, arguments)
        options = _options(session, arguments, steering)
        left_alone: dict[str, Any] = {
            "pinnedSlots": sorted(session.pinned_slots),
            "pinnedPassives": sorted(session.pinned_passives),
        }
        if steering.kept_gems:
            left_alone["keptGems"] = sorted(steering.kept_gems)
        started: dict[str, Any] = {
            "build": session.name,
            "state": "running",
            "searching": list(options.parts),
            "goal": describe_goal(goal),
            "leftAlone": left_alone,
        }
        ruled_out = describe_ruled_out(steering, context.data)
        if ruled_out:
            started["ruledOut"] = ruled_out
        started["next"] = "Call search_status until the state is finished."
        if "idea" in arguments:
            spec = arguments["idea"]
            idea = Idea(
                spec["name"], spec.get("items", {}), tuple(spec.get("skills", ()))
            )
            started["idea"] = idea.name
            replaced = session.pinned_slots.intersection(idea.items)
            if replaced:
                left_alone["pinnedSlots"] = sorted(session.pinned_slots - replaced)
                started["pinsToReplaceWithIdea"] = sorted(replaced)
            session.job = SearchJob(
                lambda progress: run_trial(
                    session, idea, goal, options, steering, context.out_dir, progress
                )
            )
        else:
            session.goal = goal
            session.steering = steering
            session.job = SearchJob(
                lambda progress: search_build(engine, goal, options, progress)
            )
        return started

    def search_status(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.sessions.get(arguments.get("build", "main"))
        job = session.job
        if job is None:
            return {
                "state": "idle",
                "note": "No search has been started on this build.",
            }
        if job.running:
            job.wait(arguments.get("wait_seconds", 30))
        status: dict[str, Any] = {
            "seconds": round(job.seconds),
            # What each part achieved so far, and the latest sign of life from the one running.
            "progress": [line for line in job.progress if "->" in line],
        }
        if job.running and job.progress and "->" not in job.progress[-1]:
            status["now"] = job.progress[-1]
        if job.running:
            return {"state": "running", **status}
        if job.error is not None or job.result is None:
            return {"state": "failed", "error": job.error, **status}
        if isinstance(job.result, dict):
            return {"state": "finished", **status, "trial": job.result}
        return {
            "state": "finished",
            **status,
            "search": summarise(job.result),
            "report": build_report(session),
        }

    return [
        Tool(
            name="search_build",
            description=(
                "Let the searches fill in what you have not decided: the support gems of the main "
                "skill, an item for every unpinned equipment and flask slot, jewels for the "
                "sockets, and the passive tree, which takes a socket when the jewel for it is "
                "worth the points. Flasks are put in use and counted as up all the time, as Path of "
                "Building counts them; what rests on that is reported. It runs in the background, "
                "a few minutes for a level 90 character, and the build cannot be changed "
                "meanwhile. The goal and the keep and avoid lists belong to the build: leave one "
                "out and the search goes by what you gave last (at first the balanced goal and "
                "empty lists); give [] to clear a list."
            ),
            input_schema=schema(_SEARCH_PROPERTIES),
            handler=start_search,
        ),
        Tool(
            name="try_idea",
            description=(
                "Search the current build twice from the same starting point and with the same goal. "
                "The first search uses the current skills and pins and may already have or choose an "
                "item from the idea. The second equips the idea's "
                "items and adds its socket groups before searching around them. An item explicitly "
                "supplied for a pinned slot replaces it on the second build. On success that build "
                "stays in the session with the idea's items pinned. The next trial starts there. "
                "On failure the original is restored. "
                "Poll search_status for both sets of stats, validation findings, the fraction lost "
                "without each item line under neutral assumptions, and the paths of both PoB share codes."
            ),
            input_schema=schema({**_SEARCH_PROPERTIES, "idea": IDEA_SCHEMA}, ["idea"]),
            handler=start_search,
        ),
        Tool(
            name="search_status",
            description=(
                "How the search on a build is doing. It waits up to `wait_seconds` for the search "
                "to finish. A build search returns its changes and build report. An idea trial "
                "returns the two builds' measurements and share code paths."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "wait_seconds": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 50,
                        "description": "Default 30.",
                    },
                }
            ),
            handler=search_status,
            read_only=True,
        ),
    ]
