"""Command line entry point for the native golden corpus."""

import argparse
import json
from pathlib import Path
import sys

from pob_ai.engine import EngineError
from pob_ai.golden.runner import CORPUS_DIR, run_corpus


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", choices=("poe1", "poe2", "all"), default="all")
    parser.add_argument("--corpus-dir", type=Path, default=CORPUS_DIR)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = run_corpus(args.corpus_dir, args.game)
    except (OSError, ValueError, EngineError) as error:
        if args.json:
            print(json.dumps({"error": str(error)}))
        else:
            print(error, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, allow_nan=False))
    else:
        for case in report["cases"]:
            print(f"{case['id']}  {case['status']}")
            for name, measurement in case["measurements"].items():
                print(
                    f"  {name}  {measurement['measured']}  expected {measurement['expected']}  delta {measurement['difference']}  tolerance {measurement['tolerance']}"
                )
        print(f"{report['verified']} verified, {report['diverged']} diverged")
    return int(report["diverged"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
