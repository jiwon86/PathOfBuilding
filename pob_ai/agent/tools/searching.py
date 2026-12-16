"""Tools for letting the searches fill in a build, in the background."""

from __future__ import annotations

from typing import Any
from dataclasses import asdict, replace

from pob_ai.discover import Idea, SynergyOptions, synthesize_synergies
from pob_ai.improve import default_improve_goal
from pob_ai.ladder import PriceTable
from pob_ai.search import (
    EQUIPMENT_SLOTS,
    WICKERMAN_SLOTS,
    FLASK_SLOTS,
    PARTS,
    BuildSearchOptions,
    BuildSearchResult,
    GearSearchOptions,
    JewelSearchOptions,
    RareQuality,
    SupportSearchOptions,
    TreeSearchOptions,
    balanced_goal,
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
from .improve import UPGRADE_PROPERTIES, run_upgrade, upgrade_budget
from .matrix import MATRIX_PROPERTIES, run_matrix
from .portfolio import PORTFOLIO_PROPERTIES, run_tournament
from .search_schema import compound_search_schema

# How many examples of a kind a search summary lists before it only counts.
_EXAMPLES = 8
# The rarities PoB gives uniques (relics are uniques in another frame).
_UNIQUE_RARITIES = ("UNIQUE", "RELIC")

_PRICE_PROPERTIES = {
    "prices": {
        "type": "string",
        "minLength": 1,
        "description": "League price snapshot path.",
    },
    "max_divines": {"type": "number", "minimum": 0},
    "max_item_divines": {"type": "number", "minimum": 0},
}

_SEARCH_PROPERTIES: dict[str, Any] = {
    "endgame": {
        "type": "boolean",
        "description": "Top crafts, bloodlines, Mageblood flasks and FullDPS totems.",
    },
    "build": BUILD_PROPERTY,
    "clusters": {
        "type": "boolean",
        "description": "Search large clusters with tree and jewels.",
    },
    "anoint": {
        "type": "boolean",
        "default": True,
    },
    "weapon_pairs": {
        "type": "boolean",
        "default": True,
    },
    "bench": {
        "type": "boolean",
        "default": True,
    },
    "eldritch": {
        "type": "boolean",
        "default": True,
    },
    "skill_package": {
        "type": "boolean",
        "description": "Fit auxiliary skills to sockets and resources when searching gear and supports.",
    },
    "honest": {
        "type": "boolean",
        "description": "Use post-hit defences and check requirements without temporary unpinned flasks.",
        "default": True,
    },
    "goal": GOAL_SCHEMA,
    "parts": {
        "type": "array",
        "items": {"enum": list(PARTS)},
        "minItems": 1,
        "uniqueItems": True,
        "description": "Defaults to all parts.",
    },
    "rare_tier": {
        "type": "integer",
        "minimum": 1,
        "maximum": 8,
        "description": "Affix tier. Tier 1 is best.",
        "default": 2,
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
        "description": "Include partially modelled uniques and passives.",
    },
    "rounds": {"type": "integer", "minimum": 1, "maximum": 3},
    "effort": {
        "enum": ["quick", "normal"],
        "description": "Quick reduces search depth.",
    },
}


def _steering(
    context: Context, session: BuildSession, arguments: dict[str, Any]
) -> Steering:
    """What this search has to keep and must not use, checked against the build as it stands."""
    data = context.data_for(getattr(session.engine, "game", "poe1"))
    steering = steering_from(arguments, session.steering, data)
    skills = session.engine.get_skills(applied_supports=bool(steering.kept_gems))
    groups, main = skills["groups"], skills["mainSocketGroup"]
    linked = (
        {gem["name"] for gem in groups[main - 1]["gems"]}
        if 1 <= main <= len(groups)
        else set()
    )
    linked.update(skills.get("appliedSupports", ()))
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


def _tree_horizon(game: str, quick: bool) -> int:
    """How many points away the tree search judges notables with their paths.

    PoE 2의 노터블 묶음은 서로 멀어서, 가까운 소형 노드가 계속 개선으로 잡히는 동안 6칸 밖의
    목적지는 한 번도 평가되지 않았다. 장비로 저항을 채운 90레벨 시드의 실측(2026-12-16)에서
    정제 8회 기준 Spark 95.8k→164.1k, Titan 101.3k→109.8k(horizon 6→12)였고 16은 12와 같은
    결과에 시간만 더 들었다. 정제 2회에서도 12가 9보다 3~21% 나았고 시간은 0.5~1.6초 더 들었다.
    PoE 1은 9와 12의 결과가 엇갈려 그대로 둔다.
    """
    if game == "poe2":
        return 12
    return 4 if quick else 6


def _options(
    session: BuildSession, arguments: dict[str, Any], steering: Steering
) -> BuildSearchOptions:
    quick = arguments.get("effort", "normal") == "quick"
    include_unmodelled = arguments.get("include_unmodelled", False)
    rares = RareQuality(tier=arguments.get("rare_tier", 2))
    pinned = session.pinned_slots
    kept = _kept_slots(pinned, session.engine.item_slots())
    return BuildSearchOptions(
        prices=PriceTable.load(arguments["prices"]) if "prices" in arguments else None,
        max_divines=arguments.get("max_divines"),
        max_item_divines=arguments.get("max_item_divines"),
        honest=arguments.get("honest", True),
        pinned_flasks=frozenset(session.pinned_slots),
        tree=TreeSearchOptions(
            horizon=_tree_horizon(getattr(session.engine, "game", "poe1"), quick),
            refinements=2 if quick else 8,
            allow_unsupported=include_unmodelled,
            locked=frozenset(session.pinned_passives),
            excluded=steering.avoided_passives,
            # A pinned jewel keeps its socket; a socket pinned empty stays empty.
            locked_sockets=frozenset(pinned),
        ),
        gear=GearSearchOptions(
            slots=tuple(
                slot
                for slot in (*EQUIPMENT_SLOTS, *WICKERMAN_SLOTS)
                if slot not in kept
            ),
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
    ).with_power_search(
        session.engine.summary()["level"],
        endgame=arguments.get("endgame", False),
        anoint=arguments.get("anoint", True),
        weapon_pairs=arguments.get("weapon_pairs", True),
        bench=arguments.get("bench", True),
        eldritch=arguments.get("eldritch", True),
        skill_package=arguments.get(
            "skill_package",
            {"gear", "supports"}.issubset(arguments.get("parts", PARTS)),
        ),
        clusters=arguments.get(
            "clusters", {"tree", "jewels"}.issubset(arguments.get("parts", PARTS))
        ),
    )


def summarise(result: BuildSearchResult) -> dict[str, Any]:
    """What a search did, short enough to read at once."""
    rounds = []
    skills_added: list[dict[str, Any]] = []
    taken_off: list[str] = []
    mispredicted = 0
    left_out: dict[str, set[str]] = {"uniques": set(), "passives": set()}
    unmeasurable: set[str] = set()
    removed: dict[str, list[str]] = {"gems": [], "uniques": [], "passives": []}
    for number, search_round in enumerate(result.rounds, 1):
        described: dict[str, Any] = {}
        if search_round.skill_package is not None:
            if search_round.skill_package.sustained_full_dps is not None:
                described["sustainedFullDPS"] = (
                    search_round.skill_package.sustained_full_dps
                )
            skills_added.extend(
                {
                    "round": number,
                    **{k: v for k, v in asdict(m).items() if v is not None},
                }
                for m in search_round.skill_package.moves
            )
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
            unmeasurable.update(
                name for _, name in search_round.tree.skipped_unmeasurable
            )
            removed["passives"] += [name for _, name in search_round.tree.ruled_out]
        rounds.append(described)

    summary: dict[str, Any] = {
        **(
            {
                "spent_divines": result.spent_divines,
                "purchases": [asdict(p) for p in result.purchases],
            }
            if result.spent_divines is not None
            else {}
        ),
        "honest": result.honest,
        "fitness": {"before": result.fitness_before, "after": result.fitness},
        "rounds": rounds,
        "requirementsMissed": result.shortfalls,
        "blockingWarnings": result.warnings,
    }
    if skills_added:
        summary["auxiliarySkillsAdded"] = skills_added
    clusters = [
        asdict(m) for r in result.rounds if r.clusters for m in r.clusters.moves
    ]
    if clusters:
        summary["clusterJewels"] = clusters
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
    if unmeasurable:
        # 엔진이 what-if 측정을 거절해 고려하지 않은 패시브: 전체 트리 편집이 필요한 PoE 2 무기
        # 세트 변경(세트가 정해지지 않은 무료 무기 숙련, 잠겨 보존된 세트 III 패시브와 그것을
        # 지나야 닿는 패시브).
        summary["leftOutAsUnmeasurable"] = {
            "count": len(unmeasurable),
            "examples": sorted(unmeasurable)[:_EXAMPLES],
        }
    return summary


def tools(context: Context) -> list[Tool]:
    def synthesize(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        goal = (
            goal_from_spec(arguments["goal"])
            if "goal" in arguments
            else session.goal or balanced_goal()
        )
        evaluation = session.engine.evaluate("all")
        check_stats(goal, evaluation["stats"], main_skill=evaluation["mainSkill"])
        survey = synthesize_synergies(
            session.engine,
            goal,
            SynergyOptions(
                arguments.get("query"),
                arguments.get("topic"),
                arguments.get("limit", 8),
                arguments.get("max_probes", SynergyOptions.max_probes),
                _options(session, {}, session.steering),
            ),
            index=context.data_for(
                getattr(session.engine, "game", "poe1")
            ).interactions,
        )
        bundles = []
        for bundle in survey.bundles:
            arch = bundle.archetype
            spec = {k: v for k, v in asdict(arch).items() if v}
            for k in ("skills", "passives", "supports"):
                if k in spec:
                    spec[k] = list(spec[k])
            combined = bundle.with_requirements(goal)
            require = [
                {
                    "stat": r.stat if isinstance(r.stat, str) else list(r.stat),
                    "min": r.minimum,
                    "tolerance": r.tolerance,
                }
                for r in combined.requirements
            ]
            missing = sorted(
                {r.label for r in balanced_goal().requirements}
                - {r.label for r in combined.requirements}
            )
            bundles.append(
                {
                    "archetype": spec,
                    "goal": {
                        "maximize": dict(goal.maximize),
                        "max_hit_weight": goal.max_hit_weight,
                        **(
                            {"use_interval_sec": goal.use_interval_sec}
                            if goal.use_interval_sec
                            else {}
                        ),
                        "without": missing,
                        "require": require,
                    },
                    "requirements": [
                        {"stat": r.stat, "min": r.minimum, "tolerance": r.tolerance}
                        for r in bundle.requirements
                    ],
                    "roles": [
                        {
                            "name": p.name,
                            "role": p.role,
                            "inputs": list(p.inputs),
                            "outputs": list(p.outputs),
                            "evidence": p.evidence,
                        }
                        for p in bundle.roles
                    ],
                    "causalChain": list(bundle.causal_chain),
                    "baselineFitness": bundle.baseline_fitness,
                    "bundleFitness": bundle.bundle_fitness,
                    "pieceGains": bundle.piece_gains,
                    "synergyExcess": bundle.synergy_excess,
                    "sustainedFlasks": bundle.sustained_flasks,
                    **(
                        {
                            "measuredStats": bundle.measured_stats,
                            "withoutPiece": bundle.without_piece,
                        }
                        if bundle.measured_stats
                        else {}
                    ),
                }
            )
        return {
            "bundles": bundles,
            "probes": survey.probes,
            "rejected": survey.rejected,
        }

    def start_search(
        arguments: dict[str, Any], *, upgrade: bool = False, matrix: bool = False
    ) -> dict[str, Any]:
        session = context.sessions.get(arguments.get("build", "main"))
        with session.start_lock:
            session.require_idle()
            return start_on(session, arguments, upgrade, matrix)

    def start_on(
        session: BuildSession, arguments: dict[str, Any], upgrade: bool, matrix: bool
    ) -> dict[str, Any]:
        engine = session.engine
        goal = session.goal
        if "goal" in arguments or goal is None:
            spec = arguments.get("goal", {})
            goal = goal_from_spec(
                spec, default=default_improve_goal(engine) if upgrade else None
            )
        evaluation = engine.evaluate("all")
        known = dict(evaluation["stats"])
        if upgrade:
            known.update(engine.evaluate(goal.required_stats)["stats"])
        check_stats(goal, known, main_skill=evaluation["mainSkill"])
        planning = session
        if matrix:
            # 가져온 전직의 고정 슬롯과 패시브가 새 클래스의 검색 공간을 제한하지 않게 한다.
            planning = replace(
                session,
                pinned_slots=set(),
                pinned_passives=set(),
                steering=replace(session.steering, kept_gems=frozenset()),
            )
        steering = _steering(context, planning, arguments)
        options = _options(planning, arguments, steering)
        if matrix:
            session.job = SearchJob(
                lambda progress: {
                    "matrix": run_matrix(
                        session,
                        arguments,
                        goal,
                        options,
                        steering,
                        context.out_dir,
                        progress,
                    )
                }
            )
            return {
                "state": "running",
                "build": session.name,
                "honest": True,
                "goal": describe_goal(goal),
                "next": "Poll search_status for all scouts and exported finalists.",
            }
        left_alone: dict[str, Any] = {
            "pinnedSlots": sorted(session.pinned_slots),
            "pinnedPassives": sorted(session.pinned_passives),
        }
        if steering.kept_gems:
            left_alone["keptGems"] = sorted(steering.kept_gems)
        started: dict[str, Any] = {
            "build": session.name,
            "honest": options.honest,
            "state": "running",
            "searching": list(options.parts),
            "goal": describe_goal(goal),
            "leftAlone": left_alone,
        }
        ruled_out = describe_ruled_out(
            steering, context.data_for(getattr(session.engine, "game", "poe1"))
        )
        if ruled_out:
            started["ruledOut"] = ruled_out
        started["next"] = "Call search_status until the state is finished."
        if upgrade:
            budget = upgrade_budget(arguments)
            started["scope"] = arguments.get("scope", "moderate")
            session.job = SearchJob(
                lambda progress: run_upgrade(
                    session,
                    budget,
                    goal,
                    options,
                    steering,
                    arguments.get("links"),
                    context.out_dir,
                    progress,
                )
            )
        elif "archetypes" in arguments:
            started["honest"] = True
            started["archetypes"] = [a["name"] for a in arguments["archetypes"]]
            session.job = SearchJob(
                lambda progress: {
                    "portfolio": run_tournament(
                        session,
                        arguments["archetypes"],
                        arguments.get("finalists", 1),
                        goal,
                        options,
                        steering,
                        context.out_dir,
                        progress,
                    )
                }
            )
        elif "idea" in arguments:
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
                lambda progress: {
                    "trial": run_trial(
                        session,
                        idea,
                        goal,
                        options,
                        steering,
                        context.out_dir,
                        progress,
                    )
                }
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
            return {"state": "finished", **status, **job.result}
        return {
            "state": "finished",
            **status,
            "search": summarise(job.result),
            "report": build_report(session),
        }

    return [
        Tool(
            name="synthesize_synergies",
            description=(
                "Find super-additive PoB combinations, including full incoming damage conversion and "
                "charge chains. Shows joint stats and removal trials for these puzzles. Replay the "
                "returned archetype and goal with run_portfolio."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "goal": GOAL_SCHEMA,
                    "query": {"type": "string", "minLength": 1},
                    "topic": {"type": "string", "minLength": 1},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 25},
                    "max_probes": {"type": "integer", "minimum": 1, "maximum": 200},
                }
            ),
            handler=synthesize,
            read_only=True,
        ),
        Tool(
            name="search_build",
            description=(
                "Search unpinned supports, equipment, flasks, jewels and passives. Poll search_status "
                "while the build is busy. Omitted goal and steering lists retain their session values. "
                "Use [] to clear a list."
            ),
            input_schema=schema({**_SEARCH_PROPERTIES, **_PRICE_PROPERTIES}),
            handler=start_search,
        ),
        Tool(
            name="try_idea",
            description=(
                "Compare two searches from the same build and goal. The baseline keeps current skills "
                "and pins and may select the idea's items. The trial applies its groups and items, "
                "replacing even explicit pins. Success keeps the trial with its items pinned; failure "
                "restores the original. Poll search_status for both codes, stats, validation and "
                "neutral item-line ablations."
            ),
            input_schema=compound_search_schema(
                schema({**_SEARCH_PROPERTIES, "idea": IDEA_SCHEMA}, ["idea"])
            ),
            handler=start_search,
        ),
        Tool(
            name="run_ascendancy_matrix",
            description="Compare ascendancies from empty trees.",
            input_schema=compound_search_schema(
                schema(
                    {
                        **{
                            k: v for k, v in _SEARCH_PROPERTIES.items() if k != "honest"
                        },
                        **MATRIX_PROPERTIES,
                    }
                )
            ),
            handler=lambda arguments: start_search(arguments, matrix=True),
        ),
        Tool(
            name="run_portfolio",
            description=(
                "Scout 2–5 named hypotheses. Fully develop the top one or two under common combat "
                "settings. Poll search_status for both stages and finalist codes. Keep the winning build and pins."
            ),
            input_schema=compound_search_schema(
                schema(
                    {
                        **{
                            k: v for k, v in _SEARCH_PROPERTIES.items() if k != "honest"
                        },
                        **PORTFOLIO_PROPERTIES,
                    },
                    ["archetypes"],
                )
            ),
            handler=start_search,
        ),
        Tool(
            name="improve_build",
            description=(
                "Upgrade within slot and refund budgets. Poll search_status for measured changes and both codes."
            ),
            input_schema=compound_search_schema(
                schema(
                    {**_SEARCH_PROPERTIES, **UPGRADE_PROPERTIES, **_PRICE_PROPERTIES}
                )
            ),
            handler=lambda arguments: start_search(arguments, upgrade=True),
        ),
        Tool(
            name="search_status",
            description=(
                "How the search on a build is doing. It waits up to `wait_seconds` for the search "
                "to finish. A build search returns its changes and build report. An idea trial "
                "or an upgrade returns the two builds' measurements and share code paths. A portfolio "
                "returns its winner, each hypothesis's measurements and the finalists' share code paths."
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
