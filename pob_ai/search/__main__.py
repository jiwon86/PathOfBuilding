"""Run a build search from the command line and print a share code for Path of Building.

    python -m pob_ai.search --class Witch --ascendancy Elementalist --skill Arc --level 90

The skill is linked alone; the search chooses its supports, the equipment, the flasks, the jewels
and the passives for a balanced goal (damage and effective hit pool, with capped resistances).
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from pob_ai.engine import Engine
from pob_ai.games import get_profile
from pob_ai.ladder import PriceTable

from .build import BuildSearchOptions, BuildSeed, search_build
from .gear import FLASK_SLOTS, GearSearchOptions
from .goal import balanced_goal
from .jewels import JewelSearchOptions
from .rares import RareQuality
from .supports import SupportSearchOptions
from .tree import TreeSearchOptions

_SHOWN = (
    "CombinedDPS",
    "TotalEHP",
    "Life",
    "EnergyShield",
    "Mana",
    "FireResist",
    "ColdResist",
    "LightningResist",
    "ChaosResist",
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pob_ai.search", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument("--game", choices=("poe1", "poe2"), default="poe1")
    parser.add_argument("--class", dest="class_name", required=True)
    parser.add_argument("--ascendancy", required=True)
    parser.add_argument("--skill", required=True, help="the main skill gem")
    parser.add_argument(
        "--aura",
        action="append",
        default=[],
        help="a skill gem to run next to it (repeatable)",
    )
    parser.add_argument("--level", type=int, default=90)
    parser.add_argument("--prices", type=Path, help="poe.ninja league price snapshot")
    parser.add_argument("--max-divines", type=float)
    parser.add_argument("--max-item-divines", type=float)
    parser.add_argument(
        "--endgame",
        action="store_true",
        help="Search endgame equipment, jewels, flasks and clusters",
    )
    parser.add_argument(
        "--links", type=int, default=6, help="gems in the main skill's socket group"
    )
    parser.add_argument(
        "--rare-tier",
        type=int,
        default=2,
        help="tier of the affixes on rares, 1 being the best",
    )
    parser.add_argument(
        "--defence-weight",
        type=float,
        default=0.5,
        help="defence weight split equally between effective hit pool and maximum hit taken",
    )
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument(
        "--workers",
        type=int,
        choices=range(1, 13),
        help="maximum number of PoB workers (default: automatic)",
    )
    parser.add_argument(
        "--no-skill-package",
        action="store_true",
        help="Keep the existing auxiliary skills",
    )
    parser.add_argument(
        "--as-configured",
        action="store_true",
        help="score every choice with the saved combat assumptions and flask checkboxes",
    )
    parser.add_argument(
        "--out", type=Path, help="file to write the share code to (default: print it)"
    )
    args = parser.parse_args(argv)

    profile = get_profile(args.game)
    seed = BuildSeed.from_gems(
        args.class_name, args.ascendancy, args.level, args.skill, args.aura, profile
    )
    goal = balanced_goal(defence_weight=args.defence_weight)
    rares = RareQuality(tier=args.rare_tier)
    options = BuildSearchOptions(
        prices=PriceTable.load(args.prices) if args.prices else None,
        max_divines=args.max_divines,
        max_item_divines=args.max_item_divines,
        honest=not args.as_configured,
        tree=TreeSearchOptions(),
        gear=GearSearchOptions(rares=rares),
        flasks=GearSearchOptions(slots=FLASK_SLOTS, rares=rares, bases=4),
        jewels=JewelSearchOptions(rares=rares),
        supports=SupportSearchOptions(links=args.links),
        rounds=args.rounds,
    ).with_power_search(
        args.level,
        skill_package=not args.no_skill_package,
        endgame=args.endgame,
        profile=profile,
    )

    started = time.perf_counter()
    with Engine(workers=args.workers, game=args.game) as engine:
        seed.start(engine)
        result = search_build(engine, goal, options, progress=print)
        stats = engine.evaluate(_SHOWN)["stats"]
        summary = engine.summary()
        links = [
            gem["name"]
            for gem in engine.get_skills()["groups"][summary["mainSocketGroup"] - 1][
                "gems"
            ]
        ]
        # What counts: equipment, flasks in use, jewels in allocated sockets.
        items = [
            f"{slot['name']}: {slot['item']['name']}"
            for slot in engine.item_slots()
            if "item" in slot
            and slot["active"]
            and (slot["kind"] != "flask" or slot["flaskApplied"])
        ]

    print(f"\nfinished in {time.perf_counter() - started:.0f} s")
    print(
        f"{summary['ascendClassName']} level {summary['level']}, "
        f"{summary['points']['used']}/{summary['points']['available']} passives"
    )
    if profile.game == "poe2":
        points = summary["points"]
        print(
            f"Ascendancy points planned: {points['ascendancyUsed']}/{points['ascendancyAvailable']} "
            "(completed trials unspecified)"
        )
    print("links: " + " - ".join(links))
    if result.spent_divines is not None:
        print(f"Acquisitions: {result.spent_divines:g} divines")
        for purchase in result.purchases:
            print(f"  {purchase.slot}: {purchase.name} ({purchase.divines:g} divines)")
    for item in items:
        print("  " + item)
    for name in _SHOWN:
        if name in stats:
            print(f"  {name:16s} {stats[name]:>14,.0f}")
    if result.shortfalls:
        print("requirements missed: " + str(result.shortfalls))
    if result.shortfalls_without_flasks:
        print(
            "requirements missed with no flask in use: "
            + str(result.shortfalls_without_flasks)
        )
    for warning in result.warnings:
        print("PoB warns: " + warning)
    unmodelled = sum(len(entries) for entries in result.unsupported.values())
    if unmodelled:
        print(f"{unmodelled} item(s), passive(s) or gem(s) have lines PoB cannot model")
    if args.out:
        args.out.write_text(result.code, encoding="utf-8")
        print(f"share code written to {args.out}")
    else:
        print("\n" + result.code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
