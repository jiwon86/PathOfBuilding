"""Upgrade an existing PoB XML or share code and export both versions."""

import argparse
from dataclasses import replace
from pathlib import Path

from pob_ai.engine import Engine, EngineError
from pob_ai.ladder import LadderError, PriceTable
from pob_ai.search import BuildSearchOptions, RareQuality, SearchError

from . import ImproveError, UpgradeBudget, export_upgrade, improve_build


def _limit(text: str) -> int | None:
    if text == "unlimited":
        return None
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("choose zero, a positive number or unlimited")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "build", type=Path, help="PoB XML file or file containing a share code"
    )
    parser.add_argument(
        "--out-dir", type=Path, default=Path(__file__).resolve().parents[1] / "out"
    )
    parser.add_argument(
        "--scope", choices=("surgical", "moderate", "full"), default="moderate"
    )
    for flag in ("max-gear-slots", "max-flask-slots", "max-respec-points"):
        parser.add_argument("--" + flag, type=_limit, default=argparse.SUPPRESS)
    parser.add_argument("--rounds", type=int, default=argparse.SUPPRESS)
    parser.add_argument("--prices", type=Path, help="poe.ninja league price snapshot")
    parser.add_argument("--max-divines", type=float)
    parser.add_argument("--max-item-divines", type=float)
    parser.add_argument(
        "--no-preserve-core", action="store_false", dest="preserve_core"
    )
    parser.add_argument(
        "--as-configured", action="store_true", help="score the saved combat setup"
    )
    parser.add_argument("--links", type=int, choices=range(1, 7))
    parser.add_argument(
        "--endgame",
        action="store_true",
        help="Search endgame upgrades within the selected budget",
    )
    parser.add_argument(
        "--no-skill-package",
        action="store_true",
        help="Keep all imported auxiliary skills as they are",
    )
    parser.add_argument("--rare-tier", type=int, choices=range(1, 9), default=2)
    args = parser.parse_args()
    limits = {
        key: value
        for key, value in vars(args).items()
        if key.startswith("max_") or key in ("rounds", "preserve_core")
    }
    try:
        if args.prices:
            limits["prices"] = PriceTable.load(args.prices)
        budget = UpgradeBudget.for_scope(args.scope, **limits)
        text = args.build.read_text(encoding="utf-8-sig").strip()
        with Engine() as engine:
            if text.startswith("<"):
                engine.load_xml(text, args.build.stem)
            else:
                engine.import_code(text, args.build.stem)
            opts = BuildSearchOptions(honest=not args.as_configured)
            quality = RareQuality(tier=args.rare_tier)
            opts = replace(
                opts,
                gear=replace(opts.gear, rares=quality),
                flasks=replace(opts.flasks, rares=quality),
                jewels=replace(opts.jewels, rares=quality),
            ).with_power_search(
                engine.summary()["level"],
                skill_package=not args.no_skill_package,
                endgame=args.endgame,
            )
            result = improve_build(
                engine, budget, options=opts, links=args.links, progress=print
            )
            report = export_upgrade(result, args.out_dir)
    except (
        OSError,
        UnicodeError,
        ImproveError,
        SearchError,
        EngineError,
        LadderError,
    ) as exc:
        parser.exit(1, f"Upgrade failed: {exc}\n")
    print(
        f"Fitness {result.fitness_before:.8g} -> {result.fitness:.8g} (improved={result.improved}, honest={result.honest})"
    )
    if result.spent_divines is not None:
        print(f"Acquisitions: {result.spent_divines:g} divines")
        for purchase in result.purchases:
            print(f"  {purchase.slot}: {purchase.name} ({purchase.divines:g} divines)")
    if result.reason:
        print(result.reason)
    for name in ("asConfigured", "nothingAssumed", "afterBeingHit", "flasksNotInUse"):
        a, b = result.before[name], result.after[name]
        print(
            f"{name}: damage {a['damage']} -> {b['damage']}, TotalEHP {a['TotalEHP']} -> {b['TotalEHP']}"
        )
    for item in result.changes["items"]:
        old, new = item["before"] or {}, item["after"] or {}
        print(
            f"{item['slot']}: {old.get('name', '(empty)')} -> {new.get('name', '(empty)')}"
        )
    gems, tree = result.changes["supports"], result.changes["tree"]
    for skill in result.changes["auxiliary_skills"]["added"]:
        print(f"Added {skill['name']} (level {skill['level']}, {skill['slot']})")
    print(f"Supports added {gems['added']}, removed {gems['removed']}")
    print(
        f"Passives refunded {tree['refunded_points']} points {tree['refunded']}, allocated {tree['allocated']}"
    )
    for key in ("before", "after"):
        print(f"{key}: {report[key]['codeFile']}")


if __name__ == "__main__":
    main()
