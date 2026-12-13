"""Tools for reading a build, testing a change without making it, and handing the build over."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

from pob_ai.diagnose import diagnose
from pob_ai.engine import EngineCommandError, blocking_warnings
from pob_ai.validate import CADENCE_STATS, describe, judge, passes, skill_cadence

from ..builds import BuildSession
from ..goalspec import USE_INTERVAL_PROPERTY, use_interval
from ..report import build_report, rounded, skill_details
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
_ROUNDTRIP_STATS = (
    "CombinedDPS",
    "TotalDPS",
    "FullDPS",
    "IgniteDPS",
    "TotalDotDPS",
    "AverageDamage",
    "TotalEHP",
    "Life",
    "EnergyShield",
    "Mana",
    "ManaUnreserved",
    "Spirit",
    "SpiritUnreserved",
)


def _stats_match(original: Any, reloaded: Any) -> bool:
    if original == reloaded:
        return True
    if not isinstance(original, (int, float)) or not isinstance(reloaded, (int, float)):
        return False
    if not (math.isfinite(original) and math.isfinite(reloaded)):
        return math.isnan(original) and math.isnan(reloaded)
    return math.isclose(original, reloaded, rel_tol=1e-3, abs_tol=0.5)


def _verify_export_roundtrip(
    context: Context, session: BuildSession, code: str
) -> dict[str, Any]:
    """내보낸 공유 코드를 새 엔진 세션에 재임포트해 수치·스킬 슬롯·검증 경고 일치 여부를 검증한다."""
    orig_profile = describe(session.engine)
    orig_findings = judge(orig_profile)
    orig_skills = session.engine.get_skills()
    # describe()는 profile.STATS만 수집하므로 AverageDamage·IgniteDPS·FullDPS까지 직접 평가해 비교한다.
    orig_stats = session.engine.evaluate(list(_ROUNDTRIP_STATS))["stats"]
    game = session.engine.game

    with context.sessions.temporary_engine(game) as fresh:
        fresh.import_code(code, session.name)
        reloaded_profile = describe(fresh)
        reloaded_findings = judge(reloaded_profile)
        reloaded_skills = fresh.get_skills()
        reloaded_stats = fresh.evaluate(list(_ROUNDTRIP_STATS))["stats"]

    orig_passes = passes(orig_findings)
    reloaded_passes = passes(reloaded_findings)
    orig_used = orig_skills.get("usedSkillSlots")
    reloaded_used = reloaded_skills.get("usedSkillSlots")
    used_slots_match = orig_used == reloaded_used
    orig_groups = len(orig_skills["groups"])
    reloaded_groups = len(reloaded_skills["groups"])
    groups_match = orig_groups == reloaded_groups

    checked_stats: list[str] = []
    stats_diff: dict[str, dict[str, Any]] = {}
    for stat in _ROUNDTRIP_STATS:
        if stat not in orig_stats and stat not in reloaded_stats:
            continue
        checked_stats.append(stat)
        before_val = orig_stats.get(stat)
        after_val = reloaded_stats.get(stat)
        if not _stats_match(before_val, after_val):
            stats_diff[stat] = {
                "original": rounded(before_val),
                "reloaded": rounded(after_val),
            }

    orig_blocking = set(blocking_warnings(orig_profile["warnings"]))
    reloaded_blocking = set(blocking_warnings(reloaded_profile["warnings"]))
    new_blocking = sorted(reloaded_blocking - orig_blocking)

    orig_finding_keys = {(f.weight, f.rule, f.message) for f in orig_findings}
    reloaded_finding_keys = {(f.weight, f.rule, f.message) for f in reloaded_findings}
    new_findings = [
        {"weight": w, "rule": r, "says": m}
        for w, r, m in sorted(reloaded_finding_keys - orig_finding_keys)
    ]
    resolved_findings = [
        {"weight": w, "rule": r, "says": m}
        for w, r, m in sorted(orig_finding_keys - reloaded_finding_keys)
    ]

    verification: dict[str, Any] = {
        "ok": (
            orig_passes == reloaded_passes
            and used_slots_match
            and groups_match
            and not stats_diff
            and not new_blocking
            and not new_findings
            and not resolved_findings
        ),
        "originalPasses": orig_passes,
        "reloadedPasses": reloaded_passes,
        "groupCount": {
            "original": orig_groups,
            "reloaded": reloaded_groups,
            "matches": groups_match,
        },
        "checkedStats": checked_stats,
        "statsDiff": stats_diff,
        "newBlockingWarnings": new_blocking,
        "newFindings": new_findings,
    }
    if orig_used is not None or reloaded_used is not None:
        verification["usedSkillSlots"] = {
            "original": orig_used,
            "reloaded": reloaded_used,
            "matches": used_slots_match,
        }
    if resolved_findings:
        verification["resolvedFindings"] = resolved_findings
    return verification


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
        return build_report(
            context.session(arguments), use_interval_sec=use_interval(arguments)
        )

    def get_stats(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        if ("names" in arguments) == ("query" in arguments):
            raise ToolError("get_stats: give either `names` or `query`")
        interval = use_interval(arguments)
        evaluation = session.engine.evaluate("all")
        reported = evaluation["stats"]
        details = skill_details(session, interval, evaluation=evaluation)
        if "names" in arguments:
            names = arguments["names"]
            return {
                **details,
                "stats": {name: reported[name] for name in names if name in reported},
                "notReported": [name for name in names if name not in reported],
            }
        wanted = arguments["query"].lower()
        matches = sorted(name for name in reported if wanted in name.lower())
        return {
            **details,
            "total": len(matches),
            "stats": {name: reported[name] for name in matches[:_MOST_STATS]},
        }

    def compare(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        goal = session.goal
        interval = use_interval(arguments)
        if goal is not None:
            if interval is None:
                interval = goal.use_interval_sec
            else:
                goal = replace(goal, use_interval_sec=interval)
        shown = list(arguments.get("stats", _COMPARED))
        with_cadence = session.engine.game == "poe2" or interval is not None
        asked = sorted(
            set(shown).union(
                goal.stats if goal else (), CADENCE_STATS if with_cadence else ()
            )
        )
        base = session.engine.evaluate(asked)["stats"]

        def outcome(stats: dict[str, Any]) -> dict[str, Any]:
            described: dict[str, Any] = {
                "stats": {name: rounded(stats[name]) for name in shown if name in stats}
            }
            if with_cadence:
                described["cadence"] = skill_cadence(stats, interval)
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
        if arguments.get("verify_roundtrip"):
            result["roundtripVerification"] = _verify_export_roundtrip(
                context, session, code
            )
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
                "stands against its goal. PoE2 skillCoverage separates measured outputs, "
                "configuration assumptions and effects outside the calculation."
            ),
            input_schema=schema(
                {"build": BUILD_PROPERTY, "use_interval_sec": USE_INTERVAL_PROPERTY}
            ),
            handler=report,
            read_only=True,
        ),
        Tool(
            name="get_stats",
            description=(
                "Calculated stats that the report does not show. Path of Building has several "
                "hundred; `query` finds them by part of their name (e.g. Suppression, MaximumHit, "
                "Recharge), `names` reads specific ones. PoE2 also shows skillCoverage and "
                "main-skill cadence separately from the native stats."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "use_interval_sec": USE_INTERVAL_PROPERTY,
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
                    "use_interval_sec": USE_INTERVAL_PROPERTY,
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
                "output folder, and say where. The code opens with PoB's 'Import from code'. "
                "Pass verify_roundtrip=true to reload the exported code in a fresh engine and "
                "verify stats, skill slots and validation findings match."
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
                    "verify_roundtrip": {
                        "type": "boolean",
                        "description": "Reload exported code in a clean engine and verify roundtrip integrity. Default false.",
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
