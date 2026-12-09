"""Uniques that fit one skill unusually well, measured on real characters.

Every unique that can go into a slot is put into it in place of what is there, one at a time, on
every kept character, and the character is judged on the basis builds are compared on
(``pob_ai.validate.LIKE_FOR_LIKE``: nothing assumed about the fight). How a unique ranks among the
uniques for the slot on a character says how well it fits that build; the rank leaves out how good
the item it replaces was. A unique that ranks high on the characters using a skill and lower on the
others fits that skill more than builds in general, and one that none of them wears is an idea
none of them plays.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from pob_ai.engine import Engine
from pob_ai.ladder import Character
from pob_ai.validate import ELEMENTAL_RESISTANCE, damage_stat, nothing_assumed

from .errors import DiscoverError

#: The slots measured. Whatever goes into them any character can wear, unlike a weapon, which
#: decides which skills can be used at all.
SLOTS = ("Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1", "Belt")
#: What a unique can leave a character without that it had, when it takes the place of what is
#: worn: an attribute requirement met, room in its mana and life for what it reserves, an
#: elemental resistance at the cap. Path of Building goes on counting the gems and auras as they
#: are, so the numbers are its own before anything is fixed: what breaks is a cost of the idea.
BREAKS = ("attributes", "reservation", "resistances")
# A build is weighed as the search's balanced goal weighs it: damage times the square root of the
# effective hit pool.
_DEFENCE_WEIGHT = 0.5
# Each attribute against what the build asks for. With Crystallised Omniscience every requirement
# is one of omniscience (CalcPerform, "ReqOmni").
_ATTRIBUTES = ("Str", "Dex", "Int", "Omni")
_UNRESERVED = ("ManaUnreserved", "LifeUnreserved")
_RESISTANCES = ("FireResist", "ColdResist", "LightningResist")
_UNIQUE_RARITIES = ("UNIQUE", "RELIC")


@dataclass(frozen=True)
class UniqueFit:
    """How one unique fits the characters using the skill, next to how it fits the others."""

    title: str
    slot: str
    #: Its rank among the uniques for the slot, from 0 (the worst) to 1 (the best): the median over
    #: the characters using the skill that can wear it, and over the other characters.
    rank: float
    rank_elsewhere: float
    #: The median change of damage, of effective hit pool, and of the two weighed together, on the
    #: characters using the skill, with the unique in place of what they wear there. 0.1 is ten
    #: per cent more.
    damage: float
    hit_pool: float
    gain: float
    #: How many characters using the skill it was measured on, and how many of them wear it.
    measured: int
    worn: int
    #: For each of ``BREAKS``, on how many of those characters using it breaks that.
    breaks: Mapping[str, int] = field(default_factory=dict)

    @property
    def lead(self) -> float:
        """How much higher it ranks on the characters using the skill than on the others."""
        return self.rank - self.rank_elsewhere


@dataclass
class UniqueSurvey:
    """What ``survey_uniques`` measured."""

    skill: str
    #: Every unique measured on characters of both kinds, the one leading most first.
    fits: list[UniqueFit]
    #: How many characters using the skill were measured, and how many others.
    characters: int
    elsewhere: int
    #: Uniques left out because Path of Building cannot model all of their lines.
    unmodelled: list[str] = field(default_factory=list)
    #: Uniques measured on characters using the skill and on no other (none of those could wear
    #: it, say): with nothing to tell them against, they are not among the fits.
    not_elsewhere: list[str] = field(default_factory=list)
    #: Characters that could not be measured, by key, with the reason.
    not_measured: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _Measure:
    """One unique on one character."""

    rank: float
    damage: float
    hit_pool: float
    gain: float
    breaks: tuple[str, ...]


def survey_uniques(
    engine: Engine,
    characters: Sequence[Character],
    code: Callable[[str], str],
    skill: str,
    slots: Sequence[str] = SLOTS,
    progress: Callable[[str], None] | None = None,
) -> UniqueSurvey:
    """Measure every modelled unique for ``slots`` on every character, and rank them for ``skill``.

    ``code`` gives a character's build code by its key (``Corpus.code``). The engine is left
    holding the last character measured. A fit is told against characters using other skills, so
    ``DiscoverError`` is raised unless there are characters of both kinds.
    """
    if any(c.profile.get("game", "poe1") != engine.game for c in characters):
        raise DiscoverError(f"the character descriptions must be for {engine.game}")
    skills = sorted({_skill(character) for character in characters})
    using = [character for character in characters if _skill(character) == skill]
    if not using:
        raise DiscoverError(f"no character uses {skill}; the characters use {skills}")
    if len(using) == len(characters):
        raise DiscoverError(
            f"every character uses {skill}, and a fit is told against characters using another "
            "skill"
        )
    candidates: dict[str, list[dict[str, Any]]] | None = None
    unmodelled: set[str] = set()
    measures: dict[str, dict[tuple[str, str], _Measure]] = {}
    not_measured: dict[str, str] = {}
    for number, character in enumerate(characters, 1):
        if progress:
            progress(f"{number}/{len(characters)}: {_skill(character)}")
        engine.import_code(code(character.key))
        if candidates is None:
            candidates, unmodelled = _candidates(engine, slots)
        measured = _measure(engine, character.profile, candidates)
        if isinstance(measured, str):
            not_measured[character.key] = measured
        else:
            measures[character.key] = measured

    on_skill = [
        (_worn_titles(character), measures[character.key])
        for character in using
        if character.key in measures
    ]
    using_keys = {character.key for character in using}
    elsewhere = [
        measured for key, measured in sorted(measures.items()) if key not in using_keys
    ]
    if not on_skill or not elsewhere:
        raise DiscoverError(
            f"too few characters could be measured: {len(on_skill)} using {skill} and "
            f"{len(elsewhere)} others; not measured: {not_measured}"
        )
    fits, not_elsewhere = [], set()
    for key in sorted({key for _, measured in on_skill for key in measured}):
        slot, title = key
        mine = [
            (measured[key], title in worn)
            for worn, measured in on_skill
            if key in measured
        ]
        theirs = [measured[key] for measured in elsewhere if key in measured]
        if not theirs:
            not_elsewhere.add(title)
            continue
        fits.append(
            UniqueFit(
                title=title,
                slot=slot,
                rank=statistics.median(m.rank for m, _ in mine),
                rank_elsewhere=statistics.median(m.rank for m in theirs),
                damage=statistics.median(m.damage for m, _ in mine),
                hit_pool=statistics.median(m.hit_pool for m, _ in mine),
                gain=statistics.median(m.gain for m, _ in mine),
                measured=len(mine),
                worn=sum(wears for _, wears in mine),
                breaks={
                    kind: sum(kind in m.breaks for m, _ in mine) for kind in BREAKS
                },
            )
        )
    fits.sort(key=lambda fit: (-fit.lead, -fit.rank, fit.slot, fit.title))
    return UniqueSurvey(
        skill=skill,
        fits=fits,
        characters=len(on_skill),
        elsewhere=len(elsewhere),
        unmodelled=sorted(unmodelled),
        not_elsewhere=sorted(not_elsewhere),
        not_measured=not_measured,
    )


def _skill(character: Character) -> str:
    return character.profile["mainSkill"]["name"] or ""


def _candidates(
    engine: Engine, slots: Sequence[str]
) -> tuple[dict[str, list[dict[str, Any]]], set[str]]:
    """The uniques each slot takes that a what-if can judge, and those left out as unmodelled."""
    candidates, unmodelled = {}, set()
    for slot in slots:
        kept: dict[str, dict[str, Any]] = {}
        for unique in engine.uniques(slot=slot):
            if unique.get("changesPassiveTree"):
                continue
            if unique["unsupportedLines"]:
                unmodelled.add(unique["title"])
                continue
            # A title can stand for several bases; the engine equips the one it lists under it.
            kept.setdefault(unique["title"], unique)
        candidates[slot] = [kept[title] for title in sorted(kept)]
    return candidates, unmodelled


def _measure(
    engine: Engine,
    profile: Mapping[str, Any],
    candidates: Mapping[str, list[dict[str, Any]]],
) -> dict[tuple[str, str], _Measure] | str:
    """Every candidate on the character the engine holds; or why it cannot be measured."""
    stat = damage_stat(profile["stats"])
    wanted = measured_stats(stat)
    basis = nothing_assumed(profile["config"])
    full_dps = stat == "FullDPS"
    (reference,) = (
        outcome["stats"]
        for outcome in engine.what_if([basis], stats=wanted, full_dps=full_dps)[
            "results"
        ]
    )
    as_it_is = weighed(reference, stat)
    if as_it_is is None:
        return f"no damage or no finite hit pool with nothing assumed ({stat})"
    measured: dict[tuple[str, str], _Measure] = {}
    for slot, uniques in candidates.items():
        titles = [u["title"] for u in uniques if u["levelReq"] <= profile["level"]]
        if not titles:
            continue
        cases = [{**basis, "item": {"slot": slot, "unique": title}} for title in titles]
        outcomes = engine.what_if(cases, stats=wanted, full_dps=full_dps)["results"]
        changes = {}
        for title, outcome in zip(titles, outcomes):
            stats = outcome["stats"]
            value = weighed(stats, stat)
            if value is None:
                continue
            changes[title] = (
                stats[stat] / reference[stat] - 1,
                stats["TotalEHP"] / reference["TotalEHP"] - 1,
                value / as_it_is - 1,
                broken(stats, reference),
            )
        gains = [change[2] for change in changes.values()]
        for title, (damage, hit_pool, gain, breaks) in changes.items():
            measured[(slot, title)] = _Measure(
                _rank(gain, gains), damage, hit_pool, gain, breaks
            )
    return measured


# Shared with reasons.py, which judges lines the way a unique is judged here.


def measured_stats(stat: str) -> list[str]:
    """What a what-if has to report to weigh a build whose damage ``stat`` tells, and to say
    what an item breaks (``BREAKS``)."""
    return [
        stat,
        "TotalEHP",
        *_ATTRIBUTES,
        *(f"Req{name}" for name in _ATTRIBUTES),
        *_UNRESERVED,
        *_RESISTANCES,
    ]


def weighed(stats: Mapping[str, Any], stat: str) -> float | None:
    """Damage times the square root of the hit pool; None where either cannot be weighed."""
    damage, pool = stats.get(stat), stats.get("TotalEHP")
    if not isinstance(damage, (int, float)) or not isinstance(pool, (int, float)):
        return None
    if not (damage > 0 and pool > 0 and math.isfinite(damage) and math.isfinite(pool)):
        return None
    return float(damage) * float(pool) ** _DEFENCE_WEIGHT


def broken(stats: Mapping[str, Any], reference: Mapping[str, Any]) -> tuple[str, ...]:
    """Which of ``BREAKS`` the character had as it was (``reference``) and is without in
    ``stats``."""
    found = []
    if any(
        reference.get(name, 0) >= reference.get(f"Req{name}", 0)
        and stats.get(name, 0) < stats[f"Req{name}"]
        for name in _ATTRIBUTES
        if f"Req{name}" in stats
    ):
        found.append("attributes")
    if any(reference.get(pool, 0) >= 0 > stats.get(pool, 0) for pool in _UNRESERVED):
        found.append("reservation")
    if any(
        reference.get(resistance, 0) >= ELEMENTAL_RESISTANCE > stats.get(resistance, 0)
        for resistance in _RESISTANCES
    ):
        found.append("resistances")
    return tuple(found)


def _rank(gain: float, gains: Sequence[float]) -> float:
    """Where ``gain`` stands among ``gains`` (which hold it), from 0 to 1; ties share the middle."""
    if len(gains) == 1:
        return 0.5
    below = sum(other < gain for other in gains)
    equal = sum(other == gain for other in gains) - 1
    return (below + equal / 2) / (len(gains) - 1)


def _worn_titles(character: Character) -> set[str]:
    """The titles of the uniques the character wears (a unique is named "Title, Base")."""
    return {
        item["name"].split(",")[0]
        for item in character.profile["items"]
        if item["rarity"] in _UNIQUE_RARITIES
    }
