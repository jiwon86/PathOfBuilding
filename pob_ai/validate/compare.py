"""Setting a described build next to real characters that use the same skill.

Numbers are compared twice: as each character is set up, and on the like-for-like basis
(``nothingAssumed``). A character taken from a ladder site carries that site's assumptions (a
shocked enemy, charges, flasks having been used), a build made here usually none, and only the
second comparison is like for like: every option about the fight at Path of Building's default,
the enemy included, and everything counted the same way. Flasks stay in use in both: they are part
of a character.

A build is set next to its peers, the characters within a few levels of it, when there are
enough of them; those outside the level band are summed up apart. Level is not budget: nothing
here knows what a character's gear cost.
"""

from __future__ import annotations

from collections import Counter
from statistics import median
from typing import Any, Iterable, Iterator, Sequence

from .profile import damage
from .rules import CAUTION, NOTE, Finding

DAMAGE = "damage"
#: Characters within this many levels of a build are its peers, if there are at least a few.
LEVEL_BAND = 5
_FEWEST_PEERS = 3
#: Numbers that are set next to each other, more being better for all of them.
COMPARED = (
    DAMAGE,
    "TotalEHP",
    "Life",
    "EnergyShield",
    "Mana",
    "FireResist",
    "ColdResist",
    "LightningResist",
    "ChaosResist",
    "PhysicalMaximumHitTaken",
)
# The numbers whose falling below every real character is said in words.
_TELLING = ((DAMAGE, "damage"), ("TotalEHP", "effective hit pool"))
# What more than this share of the real characters have is what most of them have.
_USUAL_SHARE = 0.5
_UNIQUE_RARITIES = ("UNIQUE", "RELIC")
_MOST = 8


def similar(
    profile: dict[str, Any], candidates: Iterable[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The described characters that use the same main skill as ``profile``."""
    skill = profile["mainSkill"]["name"]
    game = profile.get("game", "poe1")
    return [
        candidate
        for candidate in candidates
        if skill is not None
        and candidate.get("game", "poe1") == game
        and candidate["mainSkill"]["name"] == skill
    ]


def compare(
    profile: dict[str, Any], references: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    """Where a build stands among ``references``, and what those usually have.

    The build is compared with its peers by level when there are enough of them; the characters
    outside the level band are then only summed up, under ``outsideLevelBand``. ``levelBand``
    says which it was. Descriptions of another version than the build's are refused.
    """
    if not references:
        raise ValueError("there is nothing to compare with")
    _check_described_alike(profile, references)
    near = [
        abs(reference["level"] - profile["level"]) <= LEVEL_BAND
        for reference in references
    ]
    within = sum(near)
    by_level = within >= _FEWEST_PEERS
    if not by_level:
        near = [True] * len(references)
    peers = [reference for reference, is_near in zip(references, near) if is_near]
    outside = [reference for reference, is_near in zip(references, near) if not is_near]

    comparison: dict[str, Any] = {
        "characters": len(peers),
        "levels": _levels(peers),
        # How many characters are near the build's level, and whether they were its peers.
        "levelBand": {"levels": LEVEL_BAND, "within": within, "applied": by_level},
        "asSetUp": _positions(profile, peers, assumed=True),
        "nothingAssumed": _positions(profile, peers, assumed=False),
        "usual": {
            "uniques": _usual(profile, peers, _uniques),
            "supports": _usual(profile, peers, _supports),
            "keystones": _usual(profile, peers, lambda p: p["keystones"]),
            "flasksInUse": _count(profile, peers, _flasks_in_use),
            "jewels": _count(profile, peers, _jewels),
            "emptySlots": _count(profile, peers, lambda p: len(p["emptySlots"])),
        },
    }
    if outside:
        comparison["outsideLevelBand"] = {
            "characters": len(outside),
            "levels": _levels(outside),
            "nothingAssumed": {
                stat: _spread([_value(other, stat, False) for other in outside], stat)
                for stat in (DAMAGE, "TotalEHP")
            },
        }
    return comparison


def peers_in_words(comparison: dict[str, Any]) -> str:
    """Which characters a build was set next to, in words."""
    band, count = comparison["levelBand"], comparison["characters"]
    levels = _levels_in_words(comparison["levels"])
    if band["applied"]:
        return f"the {count} characters within {band['levels']} levels of the build ({levels})"
    within = band["within"]
    return (
        f"all {count} characters ({levels}), since {within} {'is' if within == 1 else 'are'} "
        f"within {band['levels']} levels of the build and it takes {_FEWEST_PEERS} to compare "
        "by level"
    )


def comparison_findings(comparison: dict[str, Any]) -> Iterator[Finding]:
    """What a comparison says about the build in words."""
    levels = _levels_in_words(comparison["levels"])
    for stat, name in _TELLING:
        position = comparison["nothingAssumed"][stat]
        # Without a number on either side there is nothing to say: Path of Building shows no
        # damage for a minion skill whose minion was not chosen.
        if position["of"] == 0 or (stat == DAMAGE and position["build"] <= 0):
            continue
        if position["below"] == 0 and position["build"] < position["low"]:
            yield Finding(
                "below-real-characters",
                CAUTION,
                f"with nothing assumed, its {name} ({position['build']:,.0f}) is below that of "
                f"every one of {position['of']} real characters of {levels} using the skill "
                f"({position['low']:,.0f} to {position['high']:,.0f})",
            )
    for kind, what in (
        ("uniques", "wear"),
        ("supports", "link"),
        ("keystones", "take"),
    ):
        missing = [
            f"{entry['name']} ({entry['share']:.0%})"
            for entry in comparison["usual"][kind]
            if entry["share"] > _USUAL_SHARE and not entry["has"]
        ]
        if missing:
            yield Finding(
                "unlike-real-characters",
                NOTE,
                f"most real characters using the skill {what} what this build does not: "
                + ", ".join(missing),
            )
    for kind, name in (("flasksInUse", "flasks in use"), ("jewels", "jewels")):
        counted = comparison["usual"][kind]
        if counted["build"] < counted["low"]:
            yield Finding(
                "unlike-real-characters",
                NOTE,
                f"{counted['build']} {name} where real characters using the skill have "
                f"{counted['low']} to {counted['high']}",
            )


# --------------------------------------------------------------------------------------------------


def _check_described_alike(
    profile: dict[str, Any], references: Sequence[dict[str, Any]]
) -> None:
    """Refuse descriptions that another version of ``describe`` made: they are not counted
    alike, and some numbers would be missing on one side."""
    version = profile.get("descriptionVersion")
    other = sum(
        reference.get("descriptionVersion") != version for reference in references
    )
    if other:
        raise ValueError(
            f"{other} of {len(references)} characters were described by another version of "
            f"the description than the build (version {version}); describe them again"
        )


def _levels(characters: Sequence[dict[str, Any]]) -> list[int]:
    levels = [character["level"] for character in characters]
    return [min(levels), max(levels)]


def _levels_in_words(levels: Sequence[int]) -> str:
    low, high = levels
    return f"level {low}" if low == high else f"level {low} to {high}"


def _value(profile: dict[str, Any], stat: str, assumed: bool) -> float:
    """A number of a character as it is set up, or on the like-for-like basis.

    Damage is read from the same figure on both (``damage``), the minion's for a minion skill.
    """
    circumstance = None if assumed else "nothingAssumed"
    if stat == DAMAGE:
        return damage(profile, circumstance)
    numbers = (
        profile["stats"] if assumed else profile["circumstances"]["nothingAssumed"]
    )
    return numbers.get(stat, 0)


def _spread(values: Sequence[float], stat: str) -> dict[str, float]:
    """Lowest, middle and highest of the values that say something, and how many those are.

    A damage of nothing says nothing: Path of Building shows none for a minion skill whose
    minion was not chosen (spectres), and such a character is left out of the damage it is
    compared by.
    """
    telling = sorted(value for value in values if stat != DAMAGE or value > 0)
    if not telling:
        return {"of": 0}
    return {
        "low": telling[0],
        "median": median(telling),
        "high": telling[-1],
        "of": len(telling),
    }


def _positions(
    profile: dict[str, Any], references: Sequence[dict[str, Any]], assumed: bool
) -> dict[str, dict[str, float]]:
    positions = {}
    for stat in COMPARED:
        mine = _value(profile, stat, assumed)
        theirs = [_value(reference, stat, assumed) for reference in references]
        telling = [value for value in theirs if stat != DAMAGE or value > 0]
        positions[stat] = {
            "build": mine,
            **_spread(theirs, stat),
            # How many of the real characters the build is ahead of.
            "below": sum(value < mine for value in telling),
        }
    return positions


def _uniques(profile: dict[str, Any]) -> list[str]:
    return [
        item["name"].split(",")[0]
        for item in profile["items"]
        if item["rarity"] in _UNIQUE_RARITIES
    ] + [
        flask["name"].split(",")[0]
        for flask in profile["flasks"]
        if flask["applied"] and "," in flask["name"]
    ]


def _supports(profile: dict[str, Any]) -> list[str]:
    skill = profile["mainSkill"]
    return [gem for gem in skill["links"] if gem != skill["name"]]


def _flasks_in_use(profile: dict[str, Any]) -> int:
    """The flasks the numbers count as up: ticked, or kept up by what the build wears. A tincture
    in a flask slot is no flask."""
    return sum(
        flask["applied"] and not flask["tincture"] for flask in profile["flasks"]
    )


def _jewels(profile: dict[str, Any]) -> int:
    return sum(item["kind"] in ("jewel", "abyssal") for item in profile["items"])


def _usual(
    profile: dict[str, Any], references: Sequence[dict[str, Any]], names: Any
) -> list[dict[str, Any]]:
    """The names most references have, with the share that has each and whether the build has it."""
    counted = Counter(
        name for reference in references for name in set(names(reference))
    )
    mine = set(names(profile))
    ranked = sorted(counted.items(), key=lambda entry: (-entry[1], entry[0]))
    return [
        {"name": name, "share": count / len(references), "has": name in mine}
        for name, count in ranked[:_MOST]
    ]


def _count(
    profile: dict[str, Any], references: Sequence[dict[str, Any]], counter: Any
) -> dict[str, float]:
    theirs = sorted(counter(reference) for reference in references)
    return {
        "build": counter(profile),
        "low": theirs[0],
        "median": median(theirs),
        "high": theirs[-1],
    }
