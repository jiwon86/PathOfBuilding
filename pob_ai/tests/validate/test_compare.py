"""compare: a build next to real characters that use the same skill."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from pob_ai.engine import Engine
from pob_ai.validate import (
    CAUTION,
    COMPARED,
    NOTE,
    compare,
    comparison_findings,
    damage,
    describe,
    peers_in_words,
    similar,
)

from .. import real_characters

ARCHERS = real_characters.LIGHTNING_ARROW


@pytest.fixture
def archer_made_here(engine: Engine) -> dict[str, Any]:
    """A bare Lightning Arrow Deadeye as a search starts from: a bow, a quiver and nothing else."""
    engine.set_class("Ranger", "Deadeye")
    engine.set_level(90)
    links = ["Lightning Arrow", "Elemental Damage with Attacks", "Mirage Archer"]
    engine.set_skills(
        [{"slot": "Weapon 1", "gems": [{"name": name} for name in links]}]
    )
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nSpine Bow")
    engine.equip("Weapon 2", raw="Rarity: NORMAL\nBroadhead Arrow Quiver")
    engine.set_config(custom_mods="+200 to Dexterity")
    return describe(engine)


def test_similar_characters_use_the_same_main_skill(
    described: dict[str, dict[str, Any]], archer_made_here: dict[str, Any]
) -> None:
    found = similar(archer_made_here, described.values())
    assert found == [described[name] for name in ARCHERS]
    assert similar(described[real_characters.SPECTRES], described.values()) == [
        described[real_characters.SPECTRES]
    ]
    # A build without a main skill is like nothing.
    nameless = {**archer_made_here, "mainSkill": {"name": None, "links": []}}
    assert similar(nameless, described.values()) == []


def test_build_is_set_next_to_real_characters(
    described: dict[str, dict[str, Any]], archer_made_here: dict[str, Any]
) -> None:
    references = [described[name] for name in ARCHERS]
    comparison = compare(archer_made_here, references)
    assert comparison["characters"] == 4 and comparison["levels"] == [93, 100]
    assert (
        set(comparison["asSetUp"]) == set(comparison["nothingAssumed"]) == set(COMPARED)
    )

    # Two of the four are within five levels of the build: too few to be compared with alone,
    # and the comparison says so.
    assert "outsideLevelBand" not in comparison
    assert comparison["levelBand"] == {"levels": 5, "within": 2, "applied": False}
    assert peers_in_words(comparison) == (
        "all 4 characters (level 93 to 100), since 2 are within 5 levels of the build and "
        "it takes 3 to compare by level"
    )

    as_set_up = comparison["asSetUp"]["damage"]
    assert as_set_up["build"] == damage(archer_made_here) > 0
    assert as_set_up["low"] == min(damage(reference) for reference in references)
    assert as_set_up["low"] <= as_set_up["median"] <= as_set_up["high"]
    assert as_set_up["below"] == 0 and as_set_up["of"] == 4

    # Nothing assumed is the like-for-like comparison: the real characters lose most of their
    # damage with their configuration; the build made here assumes nothing and loses only the
    # dexterity it was given by hand, and with it half its chance to hit.
    plain = comparison["nothingAssumed"]["damage"]
    assert plain["build"] == damage(archer_made_here, "nothingAssumed")
    assert 0 < plain["build"] < as_set_up["build"]
    assert plain["high"] < as_set_up["high"] / 3 and plain["low"] < as_set_up["low"] / 3
    life = comparison["nothingAssumed"]["Life"]
    assert life["low"] == 2807 and life["high"] == 4823

    usual = comparison["usual"]
    supports = {entry["name"]: entry for entry in usual["supports"]}
    assert supports["Trinity"] == {"name": "Trinity", "share": 1.0, "has": False}
    assert supports["Elemental Damage with Attacks"]["has"] is True
    assert supports["Mirage Archer"] == {
        "name": "Mirage Archer",
        "share": 0.5,
        "has": True,
    }
    assert [entry["share"] for entry in usual["supports"]] == sorted(
        (entry["share"] for entry in usual["supports"]), reverse=True
    )
    assert {"The Taming", "Hyrri's Ire", "Dying Sun"} <= {
        entry["name"] for entry in usual["uniques"]
    }
    assert usual["flasksInUse"] == {"build": 0, "low": 5, "median": 5, "high": 5}
    assert usual["jewels"] == {"build": 0, "low": 0, "median": 9.0, "high": 13}
    assert usual["emptySlots"]["build"] > usual["emptySlots"]["high"]


def test_comparison_says_where_the_build_falls_short(
    described: dict[str, dict[str, Any]], archer_made_here: dict[str, Any]
) -> None:
    comparison = compare(archer_made_here, [described[name] for name in ARCHERS])
    findings = list(comparison_findings(comparison))
    below = [f for f in findings if f.rule == "below-real-characters"]
    assert {finding.weight for finding in below} == {CAUTION}
    assert any(
        "damage" in f.message
        and "every one of 4 real characters of level 93 to 100" in f.message
        for f in below
    )
    unlike = " | ".join(
        f.message for f in findings if f.rule == "unlike-real-characters"
    )
    assert all(f.weight == NOTE for f in findings if f.rule == "unlike-real-characters")
    # What half of them have is not what most of them have.
    assert (
        "link what this build does not: Trinity (100%), Inspiration (75%), "
        "Invert the Rules (75%) |" in unlike
    )
    assert "Bisco's Leash" not in unlike
    assert "0 flasks in use where real characters using the skill have 5 to 5" in unlike
    assert "The Taming" in unlike and "Mirage Archer" not in unlike


def test_real_character_is_not_faulted_among_its_peers(
    described: dict[str, dict[str, Any]],
) -> None:
    references = [described[name] for name in ARCHERS]
    comparison = compare(described[ARCHERS[0]], references)
    assert not [
        finding
        for finding in comparison_findings(comparison)
        if finding.rule == "below-real-characters"
    ]
    assert comparison["asSetUp"]["damage"]["below"] == 3 - (
        damage(described[ARCHERS[1]]) > damage(described[ARCHERS[0]])
    )


def test_comparison_needs_characters_to_compare_with(
    archer_made_here: dict[str, Any],
) -> None:
    with pytest.raises(ValueError):
        compare(archer_made_here, [])


def test_build_is_compared_with_its_peers_by_level(
    described: dict[str, dict[str, Any]], archer_made_here: dict[str, Any]
) -> None:
    # Three characters near the build's level and one at the top of the ladder.
    references = [copy.deepcopy(described[name]) for name in ARCHERS]
    for reference, level in zip(references, (100, 91, 93, 95)):
        reference["level"] = level
    comparison = compare(archer_made_here, references)
    assert comparison["characters"] == 3 and comparison["levels"] == [91, 95]
    peers = references[1:]
    assert comparison["asSetUp"]["damage"]["high"] == max(
        damage(peer) for peer in peers
    )
    assert comparison["usual"]["flasksInUse"]["low"] == 5

    assert comparison["levelBand"] == {"levels": 5, "within": 3, "applied": True}
    assert peers_in_words(comparison) == (
        "the 3 characters within 5 levels of the build (level 91 to 95)"
    )
    # The one outside the level band is summed up apart.
    top = references[0]
    plain = top["circumstances"]["nothingAssumed"]
    assert comparison["outsideLevelBand"] == {
        "characters": 1,
        "levels": [100, 100],
        "nothingAssumed": {
            "damage": {
                "low": plain["CombinedDPS"],
                "median": plain["CombinedDPS"],
                "high": plain["CombinedDPS"],
                "of": 1,
            },
            "TotalEHP": {
                "low": plain["TotalEHP"],
                "median": plain["TotalEHP"],
                "high": plain["TotalEHP"],
                "of": 1,
            },
        },
    }
    (below, *_) = [
        f for f in comparison_findings(comparison) if f.rule == "below-real-characters"
    ]
    assert "every one of 3 real characters of level 91 to 95" in below.message

    # Outside the band can be below the build as well: the band says nothing about what the
    # skill reaches further on.
    top_of_ladder = {**archer_made_here, "level": 100}
    for reference, level in zip(references, (100, 98, 97, 85)):
        reference["level"] = level
    below_the_band = compare(top_of_ladder, references)["outsideLevelBand"]
    assert below_the_band["characters"] == 1 and below_the_band["levels"] == [85, 85]

    # With fewer than three near it, the build is set next to all of them.
    for reference, level in zip(references, (100, 91, 100, 95)):
        reference["level"] = level
    everyone = compare(archer_made_here, references)
    assert everyone["characters"] == 4 and "outsideLevelBand" not in everyone
    assert everyone["levelBand"]["within"] == 2


def test_character_without_a_damage_figure_is_not_ranked_by_it(
    described: dict[str, dict[str, Any]],
) -> None:
    # Path of Building shows no damage for spectres that were not chosen. That is no damage of
    # zero to be ahead of or behind.
    spectres = described[real_characters.SPECTRES]
    archer = copy.deepcopy(described[ARCHERS[0]])
    archer["mainSkill"]["name"] = "Raise Spectre"
    comparison = compare(spectres, [spectres, archer])
    for basis in ("asSetUp", "nothingAssumed"):
        damage_position = comparison[basis]["damage"]
        assert damage_position["of"] == 1 and damage_position["below"] == 0
        assert damage_position["low"] == damage_position["high"] > 0
        assert comparison[basis]["TotalEHP"]["of"] == 2
    assert not [f for f in comparison_findings(comparison) if "damage" in f.message]

    alone = compare(spectres, [spectres])
    assert alone["nothingAssumed"]["damage"] == {"build": 0, "of": 0, "below": 0}
    assert not [
        f for f in comparison_findings(alone) if f.rule == "below-real-characters"
    ]


def test_minion_build_is_ranked_by_what_its_minions_deal(engine: Engine) -> None:
    engine.set_class("Witch", "Necromancer")
    engine.set_level(90)

    def raging_spirits(level: int) -> dict[str, Any]:
        gems = [
            {"name": "Summon Raging Spirit", "level": level},
            {"name": "Minion Damage"},
            {"name": "Melee Splash"},
        ]
        engine.set_skills([{"slot": "Body Armour", "gems": gems}])
        return describe(engine)

    weaker, stronger = raging_spirits(15), raging_spirits(20)
    comparison = compare(weaker, [stronger])
    for basis in ("asSetUp", "nothingAssumed"):
        position = comparison[basis]["damage"]
        assert position["of"] == 1 and position["below"] == 0
        assert 0 < position["build"] < position["low"]
    assert position["low"] == stronger["stats"]["Minion.CombinedDPS"]


def test_descriptions_of_another_version_are_not_compared(
    described: dict[str, dict[str, Any]], archer_made_here: dict[str, Any]
) -> None:
    references = [copy.deepcopy(described[name]) for name in ARCHERS]
    # A description from before the basis of comparison counted every build alike.
    del references[2]["descriptionVersion"]
    with pytest.raises(ValueError, match="1 of 4 characters were described by another"):
        compare(archer_made_here, references)
