"""Real characters for judging builds against: keep them, read them, set a build next to them.

    python -m pob_ai.ladder add <page address>...   download characters from poe.ninja and keep them
    python -m pob_ai.ladder list                    what is kept
    python -m pob_ai.ladder describe                read every kept character with the engine again
    python -m pob_ai.ladder judge                   what the rules find in the kept characters
    python -m pob_ai.ladder compare <file>          a build (share code or XML) next to the kept ones

A page address is that of a character on poe.ninja's build pages. Which characters to take is for a
person to choose there: the site's search does not answer programs.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from pob_ai.engine import Engine
from pob_ai.validate import (
    COMPARED,
    LIKE_FOR_LIKE,
    Finding,
    compare,
    comparison_findings,
    damage,
    describe,
    judge,
    passes,
    peers_in_words,
    similar,
)

from .collect import add_character, describe_again, described_characters, keep_character
from .corpus import Corpus
from .errors import LadderError
from .economy import PriceTable
from .poeninja import PoeNinja, parse_character_url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pob_ai.ladder", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument(
        "--game",
        choices=("poe1", "poe2"),
        default="poe1",
        help="game for the corpus and prices",
    )
    parser.add_argument(
        "--corpus",
        type=Path,
        help="folder of the kept characters (default: pob_ai/corpus)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    imported = commands.add_parser(
        "import", help="keep a user-exported PoB code with its character page"
    )
    imported.add_argument("address")
    imported.add_argument("file", type=Path)
    prices = commands.add_parser(
        "prices", help="download a league's public item prices"
    )
    prices.add_argument("league")
    prices.add_argument("--out", type=Path, required=True)
    add = commands.add_parser("add", help="download characters and keep them")
    add.add_argument("addresses", nargs="*", help="addresses of character pages")
    add.add_argument(
        "--from", dest="file", type=Path, help="a file with one address per line"
    )
    commands.add_parser("list", help="what is kept")
    commands.add_parser(
        "describe", help="read every kept character with the engine again"
    )
    judged = commands.add_parser(
        "judge", help="what the rules find in the kept characters"
    )
    judged.add_argument("--show", action="store_true", help="list every finding")
    compared = commands.add_parser(
        "compare", help="a build next to the kept characters"
    )
    compared.add_argument(
        "file", type=Path, help="a share code or a Path of Building XML file"
    )
    args = parser.parse_args(argv)

    corpus = Corpus(args.corpus, game=args.game)
    try:
        if args.command == "prices":
            PriceTable.fetch(args.league, game=args.game).save(args.out)
            print(f"{args.league} economy snapshot written to {args.out}")
            return 0
        if args.command == "add":
            return _add(corpus, _addresses(args))
        if args.command == "import":
            character = parse_character_url(args.address)
            with Engine(game=corpus.game) as engine:
                kept = keep_character(
                    character,
                    args.file.read_text(encoding="utf-8-sig").strip(),
                    corpus,
                    engine,
                )
            print(f"kept {kept.key}  {_line(kept.profile)}")
            return 0
        if args.command == "list":
            return _list(corpus)
        if args.command == "describe":
            with Engine(game=corpus.game) as engine:
                print(f"read {describe_again(corpus, engine)} characters again")
            return 0
        if args.command == "judge":
            return _judge(corpus, args.show)
        return _compare(corpus, args.file)
    except LadderError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


def _addresses(args: argparse.Namespace) -> list[str]:
    addresses = list(args.addresses)
    if args.file:
        lines = args.file.read_text(encoding="utf-8").splitlines()
        addresses += [line.strip() for line in lines if line.strip()]
    if not addresses:
        raise LadderError("give the address of at least one character page")
    return addresses


def _line(profile: dict[str, Any]) -> str:
    return (
        f"{profile['ascendancy']:14s} {profile['level']:3d}  "
        f"{profile['mainSkill']['name'] or '-':28s} "
        f"{damage(profile):>13,.0f} dps {profile['stats'].get('TotalEHP', 0):>9,.0f} ehp"
    )


def _add(corpus: Corpus, addresses: list[str]) -> int:
    ninja, failed = PoeNinja(), 0
    with Engine(game=corpus.game) as engine:
        for address in addresses:
            try:
                kept = add_character(address, corpus, engine, ninja)
            except LadderError as error:
                failed += 1
                print(f"error: {error}", file=sys.stderr)
            else:
                print(f"kept {kept.key}  {_line(kept.profile)}")
    return 1 if failed else 0


def _list(corpus: Corpus) -> int:
    kept = corpus.characters()
    for character in kept:
        print(f"{character.key}  {_line(character.profile)}  {character.source}")
    print(f"{len(kept)} characters in {corpus.directory}")
    return 0


def _judge(corpus: Corpus, show: bool) -> int:
    kept = described_characters(corpus)
    if not kept:
        raise LadderError(f"no characters are kept in {corpus.directory}")
    found: Counter[tuple[str, str]] = Counter()
    failing = 0
    for character in kept:
        findings = judge(character.profile)
        failing += not passes(findings)
        found.update({(finding.weight, finding.rule) for finding in findings})
        if show:
            print(f"{character.key}  {_line(character.profile)}")
            _print_findings(findings)
    print(f"{len(kept)} characters, {failing} with an error")
    for (weight, rule), count in sorted(found.items(), key=lambda entry: entry[0]):
        print(f"  {weight:8s} {rule:24s} {count:3d} of {len(kept)}")
    return 0


def _compare(corpus: Corpus, file: Path) -> int:
    text = file.read_text(encoding="utf-8").strip()
    with Engine(game=corpus.game) as engine:
        if text.startswith("<"):
            engine.load_xml(text)
        else:
            engine.import_code(text)
        profile = describe(engine)
    print(_line(profile))
    findings = judge(profile)
    kept = described_characters(corpus)
    references = similar(profile, [character.profile for character in kept])
    if not references:
        _print_findings(findings)
        print(f"no kept character uses {profile['mainSkill']['name']}")
        return 0
    comparison = compare(profile, references)
    _print_findings([*findings, *comparison_findings(comparison)])
    print(
        f"\nnext to real characters using {profile['mainSkill']['name']}: "
        f"{peers_in_words(comparison)}"
    )
    print(f"  nothing assumed: {LIKE_FOR_LIKE}")
    for title, key in (("as set up", "asSetUp"), ("nothing assumed", "nothingAssumed")):
        print(
            f"  {title:24s} {'build':>12s} {'low':>12s} {'median':>12s} {'high':>12s}  ahead of"
        )
        for stat in COMPARED:
            print(f"    {stat:22s} {_position(comparison[key][stat])}")
    outside = comparison.get("outsideLevelBand")
    if outside:
        low, high = outside["levels"]
        levels = f"level {low}" if low == high else f"level {low} to {high}"
        print(
            f"  outside the level band: {outside['characters']} characters of {levels}; "
            "nothing assumed"
        )
        for stat, spread in outside["nothingAssumed"].items():
            counted = f"  of {spread['of']}" if spread["of"] else ""
            print(f"    {stat:22s} {'':>12s} {_spread(spread)}{counted}")
    for kind in ("uniques", "supports", "keystones"):
        usual = ", ".join(
            f"{entry['name']} {entry['share']:.0%}{'' if entry['has'] else ' (not in the build)'}"
            for entry in comparison["usual"][kind]
        )
        print(f"  usual {kind}: {usual}")
    return 0


def _spread(spread: dict[str, float]) -> str:
    if not spread["of"]:
        return "no character with a number to compare"
    return (
        f"{spread['low']:>12,.0f} {spread['median']:>12,.0f} {spread['high']:>12,.0f}"
    )


def _position(position: dict[str, float]) -> str:
    """A line of the comparison: the build, the characters, and how many it is ahead of."""
    line = f"{position['build']:>12,.0f} {_spread(position)}"
    if position["of"]:
        line += f"  {position['below']} of {position['of']}"
    return line


def _print_findings(findings: list[Finding]) -> None:
    for finding in findings:
        print(f"  {finding.weight:8s} {finding.rule}: {finding.message}")


if __name__ == "__main__":
    sys.exit(main())
