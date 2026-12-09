"""Looking for build ideas in the kept real characters, and making a whole build around one.

    python -m pob_ai.discover uniques --skill "Lightning Arrow"   uniques that fit the skill unusually
                                                                  well, and who wears them
    python -m pob_ai.discover try --class Ranger --ascendancy Deadeye --skill "Lightning Arrow" \\
        --unique Amulet "Natural Hierarchy"                       the build searched with the idea
                                                                  and without it

``uniques`` puts every modelled unique for the armour and jewellery slots on every kept character,
one at a time, with nothing assumed about the fight (``pob_ai.discover.uniques``); a few minutes
for forty characters. ``try`` runs the whole build search twice from the same start, with the idea
pinned and without it (``pob_ai.discover.ideas``); the two run side by side, three minutes or so
for a level 90 character.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4
from typing import Any

from pob_ai.engine import Engine, EngineCommandError
from pob_ai.games import get_profile
from pob_ai.ladder import Corpus, LadderError, described_characters
from pob_ai.search import (
    FLASK_SLOTS,
    BuildSearchOptions,
    BuildSeed,
    GearSearchOptions,
    JewelSearchOptions,
    RareQuality,
    PARTS,
    Requirement,
    SearchError,
    SupportSearchOptions,
    TreeSearchOptions,
    balanced_goal,
)
from pob_ai.validate import CAUTION, ERROR, LIKE_FOR_LIKE, damage

from .errors import DiscoverError
from .ideas import Idea, IdeaTrial, TrialBuild, try_idea
from .matrix import MatrixOptions, sweep_ascendancies
from .portfolio import Archetype
from .reasons import Explanation, explain
from .uniques import BREAKS, SLOTS, UniqueFit, UniqueSurvey, survey_uniques

# Where share codes go, as for the builds the agent exports.
_OUT = Path(__file__).resolve().parents[1] / "out"
_SHOWN = (
    "Life",
    "EnergyShield",
    "ManaUnreserved",
    "FireResist",
    "ColdResist",
    "LightningResist",
    "ChaosResist",
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pob_ai.discover", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument("--game", choices=("poe1", "poe2"), default="poe1")
    parser.add_argument(
        "--corpus",
        type=Path,
        help="folder of the kept characters (default: pob_ai/corpus)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    matrix = commands.add_parser(
        "matrix", help="rebuild ascendancies from a shared core on empty trees"
    )
    matrix.add_argument(
        "build", nargs="?", type=Path, help="PoB XML or share-code file"
    )
    matrix.add_argument("--skill", help="main gem for a new seed")
    matrix.add_argument("--level", type=int, default=90, help="level for a new seed")
    matrix.add_argument(
        "--ascendancy",
        action="append",
        dest="ascendancies",
        help="repeat to restrict the field",
    )
    matrix.add_argument(
        "--pin", action="append", default=[], help="original equipment slot to retain"
    )
    matrix.add_argument("--keep-support", action="append", default=[])
    matrix.add_argument(
        "--combat-config",
        type=Path,
        help="JSON of native combat settings for every candidate",
    )
    matrix.add_argument(
        "--core-items",
        type=Path,
        help="JSON mapping slots to equip/remove specifications",
    )
    matrix.add_argument("--variants", type=Path, help="JSON array of named archetypes")
    matrix.add_argument(
        "--variant-requirements",
        type=Path,
        help="JSON mapping variant names to lists of stat/min/tolerance requirements",
    )
    matrix.add_argument("--bloodline")
    matrix.add_argument("--bloodline-points", type=int)
    matrix.add_argument("--finalists", type=int, default=3)
    matrix.add_argument("--include-in-finals", action="append", default=[])
    matrix.add_argument("--workers", type=int, default=1)
    matrix.add_argument("--parts", choices=PARTS, nargs="+", default=PARTS)
    matrix.add_argument("--rounds", type=int, default=2)
    matrix.add_argument("--links", type=int, default=6)
    matrix.add_argument(
        "--out",
        type=Path,
        help="new directory for summary.json and finalist share codes",
    )
    uniques = commands.add_parser(
        "uniques", help="uniques that fit a skill unusually well"
    )
    uniques.add_argument("--skill", required=True, help="the main skill, by name")
    uniques.add_argument(
        "--slots", nargs="+", default=list(SLOTS), help="slots to measure"
    )
    uniques.add_argument(
        "--top", type=int, default=25, help="how many to list (default 25)"
    )
    uniques.add_argument(
        "--min-rank",
        type=float,
        default=0.75,
        help="list only uniques ranking at least this high on the skill (default 0.75)",
    )
    uniques.add_argument(
        "--unworn",
        action="store_true",
        help="list only uniques none of the characters using the skill wears",
    )
    uniques.add_argument(
        "--why",
        type=int,
        default=10,
        help="say what the lines of the first N listed are worth (default 10)",
    )
    tried = commands.add_parser(
        "try", help="a whole build searched with an idea and without it"
    )
    tried.add_argument("--class", dest="class_name", required=True)
    tried.add_argument("--ascendancy", required=True)
    tried.add_argument("--skill", required=True, help="the main skill gem")
    tried.add_argument(
        "--aura",
        action="append",
        default=[],
        help="a skill gem to run next to it, in both builds (repeatable)",
    )
    tried.add_argument("--level", type=int, default=90)
    tried.add_argument("--links", type=int, default=6)
    tried.add_argument("--rare-tier", type=int, default=2)
    tried.add_argument(
        "--no-skill-package",
        action="store_true",
        help="Keep the seeded auxiliary skills",
    )
    tried.add_argument("--rounds", type=int, default=2)
    tried.add_argument(
        "--as-configured",
        action="store_true",
        help="score both searches with the saved configuration and flask states",
    )
    tried.add_argument(
        "--unique",
        nargs=2,
        action="append",
        default=[],
        metavar=("SLOT", "TITLE"),
        help="a unique the idea puts in and the searches leave there (repeatable)",
    )
    tried.add_argument(
        "--with-skills",
        action="append",
        default=[],
        metavar="GEM,GEM",
        help="a socket group the idea adds, its gems by name (repeatable)",
    )
    tried.add_argument("--name", help="what to call the idea (default: its uniques)")
    tried.add_argument(
        "--out", type=Path, default=_OUT, help="folder for the two share codes"
    )
    tried.add_argument(
        "--one-engine",
        action="store_true",
        help="run the two searches one after the other on one engine",
    )
    args = parser.parse_args(argv)

    if args.command == "matrix":
        if bool(args.build) == bool(args.skill):
            parser.error("matrix needs one build file or --skill for a new seed")
        return _matrix(args)
    if args.command == "try":
        return _try(args)

    corpus = Corpus(args.corpus, game=args.game)

    def progress(line: str) -> None:
        print(line, file=sys.stderr, flush=True)

    try:
        characters = described_characters(corpus)
        with Engine(game=args.game) as engine:
            survey = survey_uniques(
                engine, characters, corpus.code, args.skill, args.slots, progress
            )
            listed = _listed(survey, args.min_rank, args.unworn)[: args.top]
            explanations = explain(
                engine,
                characters,
                corpus.code,
                args.skill,
                listed[: args.why],
                progress,
            )
    except (LadderError, DiscoverError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    _print(survey, listed, args.min_rank, args.unworn)
    _print_why(explanations)
    return 0


def _listed(survey: UniqueSurvey, min_rank: float, unworn: bool) -> list[UniqueFit]:
    return [
        fit for fit in survey.fits if fit.rank >= min_rank and not (unworn and fit.worn)
    ]


def _print(
    survey: UniqueSurvey, listed: list[UniqueFit], min_rank: float, unworn: bool
) -> None:
    print(
        f"{survey.skill}: measured on {survey.characters} characters using it and "
        f"{survey.elsewhere} others, nothing assumed ({LIKE_FOR_LIKE})"
    )
    for key, reason in sorted(survey.not_measured.items()):
        print(f"  not measured: {key}: {reason}")
    print(f"  left out as unmodelled: {len(survey.unmodelled)} uniques")
    if survey.not_elsewhere:
        print(
            f"  measured on no character using another skill: {len(survey.not_elsewhere)}"
        )
    print(
        "  breaks: on how many of them it leaves an attribute short, more reserved than there "
        "is, a capped resistance below the cap; the numbers are Path of Building's before "
        "anything is fixed, with gems and auras counted on"
    )
    print(
        f"\n{'lead':>6s} {'rank':>5s} {'others':>6s} {'damage':>8s} {'hit pool':>8s} "
        f"{'weighed':>8s} {'worn':>6s} {'breaks':>8s}  {'slot':12s} unique"
    )
    for fit in listed:
        breaks = "/".join(str(fit.breaks.get(kind, 0)) for kind in BREAKS)
        print(
            f"{fit.lead:+6.2f} {fit.rank:5.2f} {fit.rank_elsewhere:6.2f} "
            f"{fit.damage:+8.0%} {fit.hit_pool:+8.0%} {fit.gain:+8.0%} "
            f"{fit.worn:>2d}/{fit.measured:<3d} {breaks:>8s}  {fit.slot:12s} {fit.title}"
        )
    qualified = len(_listed(survey, min_rank, unworn))
    print(
        f"\n{qualified} of {len(survey.fits)} uniques rank at least {min_rank} on "
        f"{survey.skill}{' and are worn by none of its characters' if unworn else ''}"
    )


def _print_why(explanations: list[Explanation]) -> None:
    if not explanations:
        return
    print(
        "\nwhy: what the build loses without each line, in the middle of the characters "
        "using the skill (nothing assumed), and what the line reacts to"
    )
    for explanation in explanations:
        fit = explanation.fit
        if explanation.note:
            print(f"  {fit.title} ({fit.slot}): {explanation.note}")
            continue
        print(f"  {fit.title} ({fit.slot}), on {explanation.characters} characters")
        for line in explanation.lines:
            worth = "    —" if line.share is None else f"{line.share:+5.0%}"
            reacts = f"  [{'; '.join(line.reacts_to)}]" if line.reacts_to else ""
            note = f"  ({line.note})" if line.note else ""
            print(f"    {worth}  {line.line}{reacts}{note}")


def _try(args: argparse.Namespace) -> int:
    seed = BuildSeed.from_gems(
        args.class_name,
        args.ascendancy,
        args.level,
        args.skill,
        args.aura,
        get_profile(args.game),
    )
    rares = RareQuality(tier=args.rare_tier)
    options = BuildSearchOptions(
        honest=not args.as_configured,
        tree=TreeSearchOptions(),
        gear=GearSearchOptions(rares=rares),
        flasks=GearSearchOptions(slots=FLASK_SLOTS, rares=rares, bases=4),
        jewels=JewelSearchOptions(rares=rares),
        supports=SupportSearchOptions(links=args.links),
        rounds=args.rounds,
    ).with_power_search(args.level, skill_package=not args.no_skill_package)
    items = {slot: {"unique": title} for slot, title in args.unique}
    groups = tuple(
        {"gems": [{"name": name.strip()} for name in group.split(",") if name.strip()]}
        for group in args.with_skills
    )
    name = args.name or " + ".join(title for _, title in args.unique) or "skills"
    idea = Idea(name, items, groups)

    def progress(line: str) -> None:
        print(line, file=sys.stderr, flush=True)

    try:
        with ExitStack() as stack:
            engine = stack.enter_context(Engine(game=args.game))
            alongside = (
                None if args.one_engine else stack.enter_context(Engine(game=args.game))
            )
            seed.start(engine)
            start = engine.save_xml()
            trial = try_idea(
                engine, start, idea, balanced_goal(), options, progress, alongside
            )
    except (DiscoverError, SearchError, EngineCommandError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^a-z0-9]+", "-", f"{args.ascendancy} {args.skill} {name}".lower())
    written = {}
    for label, built in (("without", trial.without), ("with", trial.with_idea)):
        path = args.out / f"{stem.strip('-')}-{label}.txt"
        path.write_text(built.code, encoding="ascii")
        written[label] = path
    _print_trial(trial, written)
    return 0


def _matrix(args: argparse.Namespace) -> int:
    try:
        variants = (
            json.loads(args.variants.read_text(encoding="utf-8"))
            if args.variants
            else []
        )
        items = (
            json.loads(args.core_items.read_text(encoding="utf-8"))
            if args.core_items
            else {}
        )
        checks = (
            json.loads(args.variant_requirements.read_text(encoding="utf-8"))
            if args.variant_requirements
            else {}
        )
        with Engine(game=args.game) as engine:
            if args.build:
                text = args.build.read_text(encoding="utf-8-sig").strip()
                if text.startswith("<"):
                    engine.load_xml(text, args.build.stem)
                else:
                    engine.import_code(text, args.build.stem)
            else:
                BuildSeed(
                    "Scion" if engine.game == "poe1" else "Sorceress",
                    "None",
                    args.level,
                    [{"gems": [{"name": args.skill}]}],
                ).start(engine)
            search = BuildSearchOptions(
                parts=tuple(args.parts),
                rounds=args.rounds,
                supports=SupportSearchOptions(links=args.links),
            ).with_power_search(
                engine.summary()["level"],
                profile=engine.profile,
                clusters={"tree", "jewels"}.issubset(args.parts),
                skill_package={"gear", "supports"}.issubset(args.parts),
            )
            opts = MatrixOptions(
                ascendancies=tuple(args.ascendancies) if args.ascendancies else None,
                bloodline=args.bloodline,
                bloodline_points=args.bloodline_points,
                pinned_slots=tuple(args.pin),
                kept_supports=tuple(args.keep_support),
                core_items=items,
                combat_config=json.loads(
                    args.combat_config.read_text(encoding="utf-8-sig")
                )
                if args.combat_config
                else {},
                variants=tuple(Archetype.from_spec(v) for v in variants),
                variant_requirements={
                    name: tuple(Requirement.from_spec(r) for r in rows)
                    for name, rows in checks.items()
                },
                finalists=args.finalists,
                include_in_finals=tuple(args.include_in_finals),
                search=search,
                workers=args.workers,
            )
            result = sweep_ascendancies(
                engine,
                balanced_goal(),
                opts,
                lambda line: print(line, file=sys.stderr, flush=True),
            )
            output = result.export(args.out or _OUT / f"matrix-{uuid4().hex}")
        print(
            json.dumps(
                {
                    k: output[k]
                    for k in ("winner", "finalists", "summaryFile", "codeFiles")
                },
                ensure_ascii=False,
            )
        )
        return 0
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        DiscoverError,
        EngineCommandError,
        SearchError,
    ) as error:
        print(str(error), file=sys.stderr)
        return 1


def _print_trial(trial: IdeaTrial, written: dict[str, Path]) -> None:
    idea = trial.idea
    put_in = ", ".join(
        f"{slot}: {item.get('unique', 'an item')}" for slot, item in idea.items.items()
    )
    added = "; ".join(
        " + ".join(gem["name"] for gem in group["gems"]) for group in idea.skills
    )
    print(
        f"idea: {idea.name}"
        + (f" (puts in {put_in})" if put_in else "")
        + (f" (adds {added})" if added else "")
    )
    print(f"  nothing assumed: {LIKE_FOR_LIKE}\n")
    rows: list[tuple[str, Any, Any]] = [
        ("weighed by the goal", trial.without.fitness, trial.with_idea.fitness),
        ("damage", damage(trial.without.profile), damage(trial.with_idea.profile)),
        (
            "damage, nothing assumed",
            damage(trial.without.profile, "nothingAssumed"),
            damage(trial.with_idea.profile, "nothingAssumed"),
        ),
        (
            "hit pool",
            _stat(trial.without, "TotalEHP"),
            _stat(trial.with_idea, "TotalEHP"),
        ),
        (
            "hit pool, nothing assumed",
            _stat(trial.without, "TotalEHP", "nothingAssumed"),
            _stat(trial.with_idea, "TotalEHP", "nothingAssumed"),
        ),
        # What holds only until the first hit, and what rests on the flasks being up.
        (
            "hit pool, after being hit",
            _stat(trial.without, "TotalEHP", "afterBeingHit"),
            _stat(trial.with_idea, "TotalEHP", "afterBeingHit"),
        ),
        (
            "damage, flasks not in use",
            _damage(trial.without, "flasksNotInUse"),
            _damage(trial.with_idea, "flasksNotInUse"),
        ),
        (
            "hit pool, flasks not in use",
            _stat(trial.without, "TotalEHP", "flasksNotInUse"),
            _stat(trial.with_idea, "TotalEHP", "flasksNotInUse"),
        ),
        *(
            (name, _stat(trial.without, name), _stat(trial.with_idea, name))
            for name in _SHOWN
        ),
    ]
    print(f"{'':28s} {'without':>16s} {'with the idea':>16s}")
    for label, before, after in rows:
        print(f"{label:28s} {_number(before):>16s} {_number(after):>16s}")
    for label, built in (
        ("without", trial.without),
        ("with the idea", trial.with_idea),
    ):
        missed = ", ".join(
            f"{key} by {value:.0f}" for key, value in built.shortfalls.items()
        )
        print(f"\n{label}: {'passes' if built.passes else 'has an error'}")
        if missed:
            print(f"  requirements missed: {missed}")
        resting = built.search.shortfalls_without_flasks
        if resting:
            print(
                "  met only while the flasks are up: "
                + ", ".join(
                    f"{key} (short by {value:.0f})" for key, value in resting.items()
                )
            )
        for finding in built.findings:
            if finding.weight in (ERROR, CAUTION):
                print(f"  {finding.weight}: {finding.rule}: {finding.message}")
    print(
        "\nwhat the idea's lines are worth in the build made around it "
        "(what it loses without each, nothing assumed):"
    )
    for slot, lines in trial.lines.items():
        print(f"  {slot}: {idea.items[slot].get('unique', 'item')}")
        for line in lines:
            worth = "    —" if line.share is None else f"{line.share:+5.0%}"
            reacts = f"  [{'; '.join(line.reacts_to)}]" if line.reacts_to else ""
            note = f"  ({line.note})" if line.note else ""
            print(f"    {worth}  {line.line}{reacts}{note}")
    for slot, why in trial.unexplained.items():
        print(f"  {slot}: {why}")
    print("\nwith the idea:")
    _print_build(trial.with_idea, None)
    print("\nwithout it, where it differs:")
    _print_build(trial.without, trial.with_idea)
    print(f"\nshare codes: {written['with']} and {written['without']}")


def _print_build(built: TrialBuild, other: TrialBuild | None) -> None:
    main = built.profile["mainSkill"]
    if other is None or main["links"] != other.profile["mainSkill"]["links"]:
        print("  links: " + " - ".join(main["links"]))
    theirs = {
        item["slot"]: item["name"] for item in (other.profile["items"] if other else [])
    }
    for item in built.profile["items"]:
        if other is None or theirs.get(item["slot"]) != item["name"]:
            print(f"  {item['slot']}: {item['name']}")
    for flask in built.profile["flasks"]:
        if flask["applied"]:
            print(f"  {flask['slot']}: {flask['name']}")


def _stat(built: TrialBuild, name: str, circumstance: str | None = None) -> Any:
    """A number of the build, as it is or under one of its circumstances; None where the build
    has no such circumstance (no flask in use, say)."""
    if circumstance is None:
        return built.profile["stats"].get(name)
    numbers = built.profile["circumstances"].get(circumstance)
    return None if numbers is None else numbers.get(name)


def _damage(built: TrialBuild, circumstance: str) -> Any:
    if circumstance not in built.profile["circumstances"]:
        return None
    return damage(built.profile, circumstance)


def _number(value: Any) -> str:
    if isinstance(value, (int, float)):
        return f"{value:,.0f}" if abs(value) >= 10 else f"{value:,.3g}"
    return "—" if value is None else str(value)


if __name__ == "__main__":
    sys.exit(main())
