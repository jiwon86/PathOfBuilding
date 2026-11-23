"""survey_uniques: uniques that fit a skill unusually well, measured on real characters."""

from __future__ import annotations

import statistics
from typing import Any

import pytest

from pob_ai.discover import BREAKS, DiscoverError, survey_uniques
from pob_ai.engine import Engine
from pob_ai.ladder import Character
from pob_ai.validate import damage_stat, nothing_assumed

from .. import real_characters

ARCHERS = real_characters.LIGHTNING_ARROW[:2]
SKILL = "Lightning Arrow"
SLOT = "Gloves"


def _characters(
    described: dict[str, dict[str, Any]], names: tuple[str, ...]
) -> list[Character]:
    return [Character(name, name, described[name]) for name in names]


def _titles(profile: dict[str, Any]) -> set[str]:
    return {
        item["name"].split(",")[0]
        for item in profile["items"]
        if item["rarity"] in ("UNIQUE", "RELIC")
    }


def _changes(
    engine: Engine, profile: dict[str, Any], title: str
) -> tuple[float, float, float]:
    """What the unique does on the character, worked out here with one what-if."""
    stat = damage_stat(profile["stats"])
    basis = nothing_assumed(profile["config"])
    before, after = (
        outcome["stats"]
        for outcome in engine.what_if(
            [basis, {**basis, "item": {"slot": SLOT, "unique": title}}],
            stats=[stat, "TotalEHP"],
            full_dps=stat == "FullDPS",
        )["results"]
    )
    damage = after[stat] / before[stat] - 1
    pool = after["TotalEHP"] / before["TotalEHP"] - 1
    weighed = (after[stat] * after["TotalEHP"] ** 0.5) / (
        before[stat] * before["TotalEHP"] ** 0.5
    ) - 1
    return damage, pool, weighed


def test_uniques_are_ranked_for_a_skill_against_the_other_skills(
    engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    names = (*ARCHERS, real_characters.RIGHTEOUS_FIRE, real_characters.SPECTRES)
    survey = survey_uniques(
        engine,
        _characters(described, names),
        real_characters.code,
        SKILL,
        [SLOT],
    )

    assert survey.skill == SKILL
    assert (survey.characters, survey.elsewhere) == (2, 1)
    # Path of Building shows no damage for the spectres without one chosen: nothing to weigh.
    assert list(survey.not_measured) == [real_characters.SPECTRES]
    assert survey.not_measured[real_characters.SPECTRES].startswith("no damage")
    # What Path of Building cannot model is left out and named.
    assert survey.unmodelled
    assert not {fit.title for fit in survey.fits} & set(survey.unmodelled)

    assert survey.fits
    assert all(fit.slot == SLOT for fit in survey.fits)
    assert all(
        0 <= fit.rank <= 1 and 0 <= fit.rank_elsewhere <= 1 for fit in survey.fits
    )
    leads = [fit.lead for fit in survey.fits]
    assert leads == sorted(leads, reverse=True)

    # The numbers are what the unique does on each archer, with nothing assumed, in the middle.
    fit = next(fit for fit in survey.fits if fit.measured == 2)
    changes = []
    for name in ARCHERS:
        engine.import_code(real_characters.code(name))
        changes.append(_changes(engine, described[name], fit.title))
    damage, pool, weighed = (statistics.median(values) for values in zip(*changes))
    assert fit.damage == pytest.approx(damage)
    assert fit.hit_pool == pytest.approx(pool)
    assert fit.gain == pytest.approx(weighed)
    # Who wears it is read from the descriptions.
    for fit in survey.fits:
        if fit.measured == 2:
            assert fit.worn == sum(
                fit.title in _titles(described[name]) for name in ARCHERS
            )


def test_rank_orders_the_uniques_of_a_slot_by_what_they_do_on_the_character(
    engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    # With one archer, a unique's rank is where it stands among the gloves on that archer.
    names = (ARCHERS[0], real_characters.RIGHTEOUS_FIRE)
    survey = survey_uniques(
        engine, _characters(described, names), real_characters.code, SKILL, [SLOT]
    )
    by_gain = sorted(survey.fits, key=lambda fit: fit.gain)
    ranks = [fit.rank for fit in by_gain]
    assert ranks == sorted(ranks)
    assert all(0 <= rank <= 1 for rank in ranks) and ranks[-1] > ranks[0]
    # Uniques that do the same share the middle of their places.
    tied = [fit for fit in by_gain if fit.gain == by_gain[len(by_gain) // 2].gain]
    assert len({fit.rank for fit in tied}) == 1
    # What only the archer could wear has nothing to be told against, and is named apart.
    assert not {fit.title for fit in survey.fits} & set(survey.not_elsewhere)


def test_what_a_unique_breaks_is_counted_not_hidden(
    engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    names = (*ARCHERS, real_characters.RIGHTEOUS_FIRE)
    survey = survey_uniques(
        engine,
        _characters(described, names),
        real_characters.code,
        SKILL,
        [SLOT, "Amulet"],
    )
    fits = {fit.title: fit for fit in survey.fits}
    # The archers' amulets carry part of what lets them reserve their auras: in their place
    # Araku Tiki leaves both with more reserved than their mana holds. It is measured all the
    # same, as if that were made up elsewhere, and says so.
    tiki = fits["Araku Tiki"]
    assert tiki.measured == 2 and tiki.breaks["reservation"] == 2
    assert set(tiki.breaks) == set(BREAKS)
    # The first archer's gloves keep a resistance at the cap; the second's do not have to.
    assert fits["Abhorrent Interrogation"].breaks["resistances"] == 1


def test_a_fit_needs_characters_of_the_skill_and_of_others(
    engine: Engine, described: dict[str, dict[str, Any]]
) -> None:
    archers = _characters(described, ARCHERS)
    with pytest.raises(DiscoverError, match="no character uses Arc"):
        survey_uniques(engine, archers, real_characters.code, "Arc", [SLOT])
    with pytest.raises(DiscoverError, match="every character uses"):
        survey_uniques(engine, archers, real_characters.code, SKILL, [SLOT])
