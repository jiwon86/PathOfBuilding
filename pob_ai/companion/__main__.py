"""루미너리와 용병의 데스크톱 PoB 코드 두 개를 함께 내보낸다."""

import argparse
import json
from pathlib import Path

from pob_ai.engine import Engine
from . import CompanionOptions, export_pair, optimize_companion, start_actor


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Optimize a permanent Luminary mercenary and its leader together."
    )
    parser.add_argument("--leader", type=Path, help="Scion/Luminary PoB code or XML")
    parser.add_argument(
        "--mercenary", type=Path, help="PoB code or XML representing the mercenary"
    )
    parser.add_argument(
        "--mercenary-skill",
        action="append",
        default=[],
        help="Another main skill available to this mercenary",
    )
    parser.add_argument("--trials", type=int, default=64)
    parser.add_argument("--ascendancy-points", type=int, default=8)
    parser.add_argument("--require-safe-link", action="store_true")
    parser.add_argument(
        "--permanent-less-damage",
        type=int,
        help="Known permanent-hire penalty, in percent",
    )
    parser.add_argument(
        "--out", type=Path, help="Publish both codes and the report in a new directory"
    )
    args = parser.parse_args()
    with Engine(workers=1) as leader, Engine(workers=1) as merc:
        for engine, source in ((leader, args.leader), (merc, args.mercenary)):
            if source:
                contents = source.read_text(encoding="utf-8-sig").strip()
                if contents.startswith("<"):
                    engine.load_xml(contents, source.stem)
                else:
                    engine.import_code(contents, source.stem)
            else:
                start_actor(engine, leader=engine is leader)
        result = optimize_companion(
            leader,
            merc,
            CompanionOptions(
                max_trials=args.trials,
                ascendancy_points=args.ascendancy_points,
                require_safe_link=args.require_safe_link,
                permanent_less_damage=args.permanent_less_damage,
                mercenary_skills=tuple(
                    args.mercenary_skill
                    or (() if args.mercenary else ("Freezing Pulse", "Fireball"))
                ),
            ),
        )
    if args.out:
        print(export_pair(result, args.out)["reportFile"])
    else:
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
