"""Tools for reading a build, testing a change without making it, and handing the build over."""

from __future__ import annotations

from typing import Any

from pob_ai.diagnose import diagnose
from pob_ai.engine import EngineCommandError

from ..builds import BuildSession
from ..report import build_report, rounded
from ..toolbox import Tool, ToolError
from .common import (
    ALT_VARIANTS_PROPERTY,
    BUILD_PROPERTY,
    PASSIVE_PROPERTY,
    SOCKET_GROUP_PROPERTY,
    Context,
    schema,
)

# What a comparison shows when the caller does not say.
_COMPARED = (
    "CombinedDPS",
    "TotalEHP",
    "Life",
    "EnergyShield",
    "Mana",
    "ManaPerSecondCost",
    "ManaRegenRecovery",
)
_MOST_STATS = 60


def _case(
    context: Context, session: BuildSession, change: dict[str, Any]
) -> dict[str, Any]:
    data = context.data_for(getattr(session.engine, "game", "poe1"))
    case: dict[str, Any] = {}
    if change.get("add_passives"):
        case["addNodes"] = [
            data.passive_id(passive) for passive in change["add_passives"]
        ]
        case["includePath"] = True
        if change.get("mastery_effects"):
            case["masteryEffects"] = {
                str(node): effect for node, effect in change["mastery_effects"].items()
            }
    if change.get("remove_passives"):
        case["removeNodes"] = [
            data.passive_id(passive) for passive in change["remove_passives"]
        ]
        case["includeDependents"] = True
    if "item" in change:
        case["item"] = change["item"]
    if "add_group" in change:
        case["addGroup"] = change["add_group"]
    if "gem" in change:
        main_group = session.engine.get_skills()["mainSocketGroup"]
        case["gem"] = {"group": main_group, **change["gem"]}
    if not case:
        raise ToolError(
            "compare: specify passives, an item, a gem or a new linked group"
        )
    return case


def tools(context: Context) -> list[Tool]:
    def diagnose_build(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        limit = arguments.get("limit", 5)
        result = diagnose(session.engine, top_n=limit)
        sensitivity = result["sensitivity"]
        probes = {p["line"]: p for p in sensitivity["probes"]}
        directions = {
            "offence": "damage_gain",
            "defence": "ehp_gain",
            "physical_hit": "phys_max_hit_gain",
            "sustain": "mana_margin_delta",
        }
        result["sensitivity"] = {
            "damage_stat": sensitivity["damage_stat"],
            "baseline": sensitivity["baseline"],
            "mana_margin": sensitivity["mana_margin"],
            "tested": len(probes),
            **{
                name: [
                    {"line": line, field: probes[line][field]}
                    for line in sensitivity[name][:limit]
                ]
                for name, field in directions.items()
            },
        }
        slots = result["slot_audit"]
        unmeasured = [r for r in slots if r["status"] == "unsupported"]
        partial = [r for r in slots if r["status"] == "partial"]
        weakest = [
            r
            for r in slots
            if not r["core"]
            and (
                r["status"] == "empty"
                or (r["status"] == "measured" and r["contribution"] is not None)
            )
        ]
        result["slot_audit"] = {
            "total": len(slots),
            "candidates": len(weakest),
            "weakest": weakest[:limit],
            "partial_count": len(partial),
            "partial": partial[:limit],
            "unsupported_count": len(unmeasured),
            "unsupported": unmeasured[:limit],
        }
        core = result["core_locks"]
        result["core_locks"] = {
            k: {"total": len(rows), "entries": rows[:limit]}
            for k, rows in core.items()
            if k != "unmeasured"
        }
        findings = result["summary"]["findings"]
        result["summary"]["finding_count"] = len(findings)
        result["summary"]["findings"] = sorted(
            findings, key=lambda f: f["weight"] != "error"
        )[:limit]
        return {"build": session.name, **result}

    def report(arguments: dict[str, Any]) -> dict[str, Any]:
        return build_report(context.session(arguments))

    def get_stats(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        if ("names" in arguments) == ("query" in arguments):
            raise ToolError("get_stats: give either `names` or `query`")
        reported = session.engine.evaluate("all")["stats"]
        if "names" in arguments:
            names = arguments["names"]
            return {
                "stats": {name: reported[name] for name in names if name in reported},
                "notReported": [name for name in names if name not in reported],
            }
        wanted = arguments["query"].lower()
        matches = sorted(name for name in reported if wanted in name.lower())
        return {
            "total": len(matches),
            "stats": {name: reported[name] for name in matches[:_MOST_STATS]},
        }

    def compare(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        goal = session.goal
        shown = list(arguments.get("stats", _COMPARED))
        asked = sorted(set(shown) | set(goal.stats if goal else ()))
        base = session.engine.evaluate(asked)["stats"]

        def outcome(stats: dict[str, Any]) -> dict[str, Any]:
            described: dict[str, Any] = {
                "stats": {name: rounded(stats[name]) for name in shown if name in stats}
            }
            if goal is not None:
                described["fitness"] = goal.fitness(stats)
                missed = goal.shortfalls(stats)
                if missed:
                    described["requirementsMissed"] = {
                        label: rounded(shortfall) for label, shortfall in missed.items()
                    }
            return described

        results = []
        for index, change in enumerate(arguments["changes"], start=1):
            entry: dict[str, Any] = {"change": change.get("label", f"change {index}")}
            try:
                # One at a time, so that a change PoB refuses does not take the others with it.
                case = _case(context, session, change)
                answer = session.engine.what_if(
                    [case], stats=asked, full_dps="FullDPS" in asked
                )
                entry.update(outcome(answer["results"][0]["stats"]))
            except (EngineCommandError, ToolError) as error:
                entry["refused"] = str(error)
            results.append(entry)
        return {"asItIs": outcome(base), "changes": results}

    def export_build(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        file_name = arguments.get("file_name", session.name)
        context.out_dir.mkdir(parents=True, exist_ok=True)
        code = session.engine.export_code()
        code_file = context.out_dir / f"{file_name}.txt"
        xml_file = context.out_dir / f"{file_name}.xml"
        code_file.write_text(code, encoding="utf-8")
        xml_file.write_text(session.engine.save_xml(), encoding="utf-8")
        result: dict[str, Any] = {
            "codeFile": str(code_file),
            "xmlFile": str(xml_file),
            "codeLength": len(code),
            "howToOpen": "Path of Building: Import/Export Build, Import from code, paste the code file's content.",
        }
        if arguments.get("include_code"):
            result["code"] = code
        return result

    def list_builds(arguments: dict[str, Any]) -> dict[str, Any]:
        builds = []
        for name in context.sessions.names():
            with context.sessions.foreground(name):
                if name not in context.sessions.names():
                    continue
                session = context.sessions.get(name)
                entry: dict[str, Any] = {"build": name}
                if session.job is not None and session.job.running:
                    entry["state"] = "searching"
                else:
                    summary = session.engine.summary()
                    stats = session.engine.evaluate(["CombinedDPS", "TotalEHP"])[
                        "stats"
                    ]
                    entry.update(
                        state="idle",
                        character=f"{summary['ascendClassName']} level {summary['level']}",
                        CombinedDPS=rounded(stats.get("CombinedDPS", 0.0)),
                        TotalEHP=rounded(stats.get("TotalEHP", 0.0)),
                    )
                builds.append(entry)
        return {"builds": builds}

    def discard_build(arguments: dict[str, Any]) -> dict[str, Any]:
        context.sessions.discard(arguments["build"])
        return {"discarded": arguments["build"], "builds": context.sessions.names()}

    change_schema = schema(
        {
            "add_group": SOCKET_GROUP_PROPERTY,
            "label": {
                "type": "string",
                "description": "A name for the change in the answer.",
            },
            "add_passives": {
                "type": "array",
                "items": PASSIVE_PROPERTY,
                "description": "Passives to allocate, each with the path to it.",
            },
            "mastery_effects": {
                "type": "object",
                "description": "For masteries among them: mastery id to effect id.",
                "additionalProperties": {"type": "integer"},
            },
            "remove_passives": {
                "type": "array",
                "items": PASSIVE_PROPERTY,
                "description": "Passives to give up, each with what depends on it.",
            },
            "item": schema(
                {
                    "slot": {"type": "string"},
                    "unique": {"type": "string"},
                    "variant": {"type": "string"},
                    "alt_variants": ALT_VARIANTS_PROPERTY,
                    "remove": {
                        "const": True,
                        "description": "Measure emptying this slot.",
                    },
                    "raw": {"type": "string"},
                },
                required=["slot"],
            ),
            "gem": schema(
                {
                    "index": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Place in the main skill's links; one past the end adds a gem.",
                    },
                    "name": {
                        "description": "The gem to link there, or null to take the gem out.",
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                    },
                    "level": {"type": "integer", "minimum": 1},
                    "quality": {"type": "integer", "minimum": 0},
                },
                required=["index", "name"],
            ),
        }
    )

    return [
        Tool(
            name="diagnose_build",
            description="Diagnose the loaded build under its current configuration. Reports validation findings, gains from standard modifier probes, core locks, weakest replaceable slots, and low-contribution passive branches. Gains and losses are fractions. Mana margin changes are mana per second.",
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 12,
                        "description": "Maximum entries per section, default 5.",
                    },
                }
            ),
            handler=diagnose_build,
            read_only=True,
        ),
        Tool(
            name="build_report",
            description=(
                "The whole build in one answer: skills, damage, defences, what the skill costs "
                "against what recovers, attributes, every item with its modifiers, the passives "
                "by kind, Path of Building's warnings, what it could not model, and how the build "
                "stands against its goal. Read it as someone who has to play the character."
            ),
            input_schema=schema({"build": BUILD_PROPERTY}),
            handler=report,
            read_only=True,
        ),
        Tool(
            name="get_stats",
            description=(
                "Calculated stats that the report does not show. Path of Building has several "
                "hundred; `query` finds them by part of their name (e.g. Suppression, MaximumHit, "
                "Recharge), `names` reads specific ones."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "names": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                    },
                    "query": {"type": "string", "minLength": 2},
                }
            ),
            handler=get_stats,
            read_only=True,
        ),
        Tool(
            name="compare",
            description=(
                "What the build would be like with a change, without making it: passives added or "
                "given up, an item in a slot, a gem in the main skill's links or a new linked "
                "socket group (add_group). Each change is "
                "judged on its own against the build as it is. Jewels that change the tree "
                "(cluster, timeless, Intuitive Leap) cannot be judged this way; equip those."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "changes": {
                        "type": "array",
                        "items": change_schema,
                        "minItems": 1,
                        "maxItems": 20,
                    },
                    "stats": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Stats to show. Default: damage, hit pool, life, mana and its upkeep.",
                    },
                },
                required=["changes"],
            ),
            handler=compare,
            read_only=True,
        ),
        Tool(
            name="export_build",
            description=(
                "Write the build as a Path of Building share code and as XML into the project's "
                "output folder, and say where. The code opens with PoB's 'Import from code'."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "file_name": {
                        "type": "string",
                        "pattern": "^[A-Za-z0-9_-]{1,60}$",
                        "description": "File name without extension. Default: the build's name.",
                    },
                    "include_code": {
                        "type": "boolean",
                        "description": "Also return the code itself (about 8,000 characters). Default no.",
                    },
                }
            ),
            handler=export_build,
        ),
        Tool(
            name="list_builds",
            description="The builds that exist, with their character and headline numbers.",
            input_schema=schema({}),
            handler=list_builds,
            read_only=True,
        ),
        Tool(
            name="discard_build",
            description="Drop a build and free its engine. This also ends a search running on it.",
            input_schema=schema({"build": {"type": "string"}}, required=["build"]),
            handler=discard_build,
        ),
    ]
