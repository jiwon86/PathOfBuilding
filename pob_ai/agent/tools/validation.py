"""Tools for judging a build: can it be played as calculated, and how does it stand next to real
characters that use the same skill?"""

from __future__ import annotations

from typing import Any

from pob_ai.ladder import (
    Character,
    Corpus,
    LadderError,
    described_characters,
    keep_character,
    parse_character_url,
)
from pob_ai.validate import (
    COMPARED,
    compare,
    comparison_findings,
    damage,
    describe,
    judge,
    passes,
    peers_in_words,
    similar,
)

from ..goalspec import USE_INTERVAL_PROPERTY, use_interval
from ..report import rounded, skill_details
from ..toolbox import Tool, ToolError
from .common import BUILD_PROPERTY, GAME_PROPERTY, Context, schema

_COLUMNS = ("build", "low", "median", "high")
_PAGE = "https://poe.ninja/poe1/builds/<league>/character/<account>/<name>"
# How many kept characters a listing shows.
_MOST_LISTED = 40


def _next_to(comparison: dict[str, Any]) -> dict[str, Any]:
    """A comparison in a form that can be read at a glance."""

    def row(position: dict[str, float]) -> list[Any]:
        """The build, then lowest, middle and highest of the characters that have the number,
        how many of those the build is ahead of, and how many they are."""
        if not position["of"]:
            # No character has a number to compare: no damage is shown for a minion skill
            # whose minion was not chosen.
            return [rounded(float(position["build"])), None, None, None, 0, 0]
        return [
            *(rounded(float(position[column])) for column in _COLUMNS),
            position["below"],
            position["of"],
        ]

    def table(positions: dict[str, dict[str, float]]) -> dict[str, list[Any]]:
        return {stat: row(positions[stat]) for stat in COMPARED}

    def usual(entries: list[dict[str, Any]]) -> list[str]:
        return [
            f"{entry['name']} {entry['share']:.0%}"
            + (", in this build" if entry["has"] else "")
            for entry in entries
        ]

    counted = comparison["usual"]
    shown: dict[str, Any] = {
        "characters": comparison["characters"],
        "peers": peers_in_words(comparison),
        "levels": comparison["levels"],
        "columns": [*_COLUMNS, "aheadOf", "of"],
        "asSetUp": table(comparison["asSetUp"]),
        # The like-for-like comparison: a character from a ladder site carries that site's
        # assumptions about the fight.
        "nothingAssumed": table(comparison["nothingAssumed"]),
        "usualUniques": usual(counted["uniques"]),
        "usualSupports": usual(counted["supports"]),
        "usualKeystones": usual(counted["keystones"]),
        "flasksInUse": [counted["flasksInUse"][column] for column in _COLUMNS],
        "jewels": [counted["jewels"][column] for column in _COLUMNS],
    }
    outside = comparison.get("outsideLevelBand")
    if outside:
        # Characters too far from the build's level to be its peers, higher or lower, with
        # nothing assumed. Level is not budget.
        shown["outsideLevelBand"] = {
            "characters": outside["characters"],
            "levels": outside["levels"],
            "columns": ["low", "median", "high", "of"],
            **{
                stat: [
                    *(rounded(float(spread[column])) for column in _COLUMNS[1:]),
                    spread["of"],
                ]
                for stat, spread in outside["nothingAssumed"].items()
                if spread["of"]
            },
        }
    return shown


def _summary(profile: dict[str, Any]) -> dict[str, Any]:
    stats = profile["stats"]
    return {
        "character": f"{profile['ascendancy']} level {profile['level']}",
        "mainSkill": profile["mainSkill"]["name"],
        "damage": rounded(float(damage(profile))),
        "damageNothingAssumed": rounded(float(damage(profile, "nothingAssumed"))),
        "TotalEHP": rounded(float(stats.get("TotalEHP", 0))),
        "Life": stats.get("Life", 0),
        "EnergyShield": stats.get("EnergyShield", 0),
    }


def _corpus_for(context: Context, game: str) -> Corpus:
    """요청한 게임(poe1/poe2)에 맞는 코퍼스를 선택한다. 구버전 PoE1 인덱스가 PoE2 조회를 막지 않게 분리한다."""
    corpus = context.corpus
    if corpus.game == game:
        return corpus
    if game == "poe2" and corpus.game == "poe1":
        return Corpus(corpus.directory / "poe2", game="poe2")
    raise ToolError(
        f"this session is configured with a {corpus.game} reference corpus and cannot read {game} references"
    )


def _kept(corpus: Corpus) -> list[Character]:
    """The real characters, refused when another version of the description made some."""
    try:
        return described_characters(corpus)
    except LadderError as error:
        raise ToolError(
            f"the kept real characters cannot be used: {error}; that is for the user to run"
        ) from error


def tools(context: Context) -> list[Tool]:
    def validate_build(arguments: dict[str, Any]) -> dict[str, Any]:
        session = context.session(arguments)
        interval = use_interval(arguments)
        profile = describe(session.engine)
        details = skill_details(session, interval, config=profile["config"])
        cadence = details.get("cadence")
        findings = judge(
            profile,
            effective_interval_sec=(
                cadence["effectiveIntervalSec"]
                if cadence and cadence["requestedIntervalSec"] is not None
                else None
            ),
        )
        # Select the game's corpus before validating description versions. A
        # stale PoE1 index says nothing about the PoE2 characters in its subfolder.
        corpus = _corpus_for(context, session.engine.game)
        references = similar(profile, [kept.profile for kept in _kept(corpus)])
        next_to: dict[str, Any]
        if references:
            comparison = compare(profile, references)
            findings = [*findings, *comparison_findings(comparison)]
            next_to = _next_to(comparison)
        else:
            skill = profile["mainSkill"]["name"]
            next_to = {
                "characters": 0,
                "note": (
                    f"No PoE2 reference uses {skill}. Use the PoE2 ladder import with a character page and a build code."
                    if session.engine.game == "poe2"
                    else f"No real character using {skill} has been imported; import_character brings one in."
                ),
            }
        return {
            "build": session.name,
            **details,
            "canBePlayedAsCalculated": passes(findings),
            "findings": [
                {
                    "weight": finding.weight,
                    "rule": finding.rule,
                    "says": finding.message,
                }
                for finding in findings
            ],
            "nextToRealCharacters": next_to,
        }

    def import_character(arguments: dict[str, Any]) -> dict[str, Any]:
        name = arguments.get("build", "main")
        if name in context.sessions.names():
            context.sessions.get(name).require_idle()
        # Downloaded before anything is replaced: a failed download leaves the build as it was.
        try:
            character = parse_character_url(arguments["url"])
            code = context.ninja.build_code(character)
        except LadderError as error:
            raise ToolError(f"import_character: {error}") from error
        session = context.sessions.open(name)
        kept = keep_character(character, code, context.corpus, session.engine)
        session.config = dict(kept.profile["config"])
        return {
            "build": name,
            **_summary(kept.profile),
            "links": kept.profile["mainSkill"]["links"],
            "flasksInUse": [
                flask["name"] for flask in kept.profile["flasks"] if flask["inUse"]
            ],
            "note": (
                "Loaded as this build, with the configuration its page exports (a ladder site's "
                "assumptions about the fight). build_report shows it and validate_build judges "
                "it. It is also kept among the real characters that builds using the same "
                "skill are set next to."
            ),
        }

    def reference_characters(arguments: dict[str, Any]) -> dict[str, Any]:
        game = arguments.get("game", "poe1")
        wanted = {
            key: arguments[key].strip().lower()
            for key in ("skill", "ascendancy")
            if key in arguments
        }
        all_kept = _kept(_corpus_for(context, game))
        found = []
        for kept in all_kept:
            profile = kept.profile
            if (
                "skill" in wanted
                and wanted["skill"] not in str(profile["mainSkill"]["name"]).lower()
            ):
                continue
            if (
                "ascendancy" in wanted
                and wanted["ascendancy"] != profile["ascendancy"].lower()
            ):
                continue
            found.append({**_summary(profile), "page": kept.source})
        found.sort(key=lambda entry: (str(entry["mainSkill"]), entry["character"]))
        answer: dict[str, Any] = {
            "total": len(found),
            "characters": found[:_MOST_LISTED],
        }
        if not found:
            if game == "poe2":
                answer["note"] = (
                    "No imported PoE2 reference characters match those filters."
                    if all_kept and wanted
                    else (
                        "None have been imported for PoE2 yet. Use the PoE2 ladder import "
                        "with a character page and a build code."
                    )
                )
            else:
                answer["note"] = (
                    "None have been imported for this. import_character takes the address of a "
                    f"character page, {_PAGE}."
                )
        return answer

    return [
        Tool(
            name="validate_build",
            description=(
                "Judge a build before calling it finished. An `error` means it cannot work as "
                "calculated: a skill that cannot be paid for, more reserved than there is, "
                "attributes below what gear and gems ask for. A `caution` means it works only if "
                "something the numbers do not show holds, or it lacks what characters usually "
                "have. A `note` says what the numbers owe to the flasks in use and to the "
                "configuration, and what Path of Building left out. Depending on flasks is no "
                "defect: a build can be made around a flask being up, and the note names the "
                "flasks and what they say keeps them up. If real characters using the same main "
                "skill have been imported, the build is also set next to them, as each is set up "
                "and with nothing assumed in the configuration (the like-for-like comparison). "
                "An optional interval changes main-skill upkeep only. Other skills and "
                "one-use costs remain separate. PoE2 skillCoverage shows calculation limits."
            ),
            input_schema=schema(
                {"build": BUILD_PROPERTY, "use_interval_sec": USE_INTERVAL_PROPERTY}
            ),
            handler=validate_build,
            read_only=True,
        ),
        Tool(
            name="import_character",
            description=(
                "Load a real character from poe.ninja as a build, by the address of its page: "
                f"{_PAGE}. Which characters to take is for you or the user to pick on "
                "poe.ninja's build pages, which list characters by class, skill and item; that "
                "search does not answer programs, only this download of one character does. The "
                "character replaces the build of that name and is kept as a reference for "
                "validate_build."
            ),
            input_schema=schema(
                {
                    "build": BUILD_PROPERTY,
                    "url": {
                        "type": "string",
                        "description": "The address of the character's page.",
                    },
                },
                required=["url"],
            ),
            handler=import_character,
        ),
        Tool(
            name="reference_characters",
            description=(
                "The real characters imported so far, with their key numbers as set up and "
                "with nothing assumed in the configuration."
            ),
            input_schema=schema(
                {
                    "game": GAME_PROPERTY,
                    "skill": {
                        "type": "string",
                        "description": "Part of the main skill's name.",
                    },
                    "ascendancy": {"type": "string"},
                }
            ),
            handler=reference_characters,
            read_only=True,
        ),
    ]
