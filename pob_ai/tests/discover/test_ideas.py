"""try_idea: a whole build searched with an idea, next to the same search without it."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.discover import DiscoverError, Idea, line_worth, try_idea
from pob_ai.engine import Engine
from pob_ai.search import (
    BuildSearchOptions,
    GearSearchOptions,
    SupportSearchOptions,
    balanced_goal,
    search_build,
)
from pob_ai.validate import damage_stat, describe, nothing_assumed

CHAIN = Idea("chain", {"Amulet": {"unique": "Natural Hierarchy"}})
# Small enough for a test: two slots, one base, one round.
OPTIONS = BuildSearchOptions(
    gear=GearSearchOptions(slots=("Amulet", "Ring 1"), rounds=1, bases=1),
    parts=("gear",),
    rounds=1,
)


def _items(profile: dict[str, Any]) -> dict[str, str]:
    return {item["slot"]: item["name"] for item in profile["items"]}


def test_an_idea_is_tried_as_a_whole_build_next_to_the_same_search_without_it(
    witch: Engine,
) -> None:
    start = witch.save_xml()
    goal = balanced_goal()
    with Engine() as alongside:
        trial = try_idea(witch, start, CHAIN, goal, OPTIONS, alongside=alongside)

    # With the idea, the amulet is the idea's, and the search filled the rest around it.
    assert _items(trial.with_idea.profile)["Amulet"].startswith("Natural Hierarchy")
    (searched,) = trial.with_idea.search.rounds
    assert searched.gear is not None
    assert all(move.slot != "Amulet" for move in searched.gear.moves)
    # Without it, it is the search as it is: the same as searching the start by itself.
    witch.load_xml(start)
    assert search_build(witch, goal, OPTIONS).code == trial.without.code
    # A finished build is what its share code loads as, and its findings are the rules' own.
    witch.import_code(trial.with_idea.code)
    profile = describe(witch)
    assert profile["stats"] == trial.with_idea.profile["stats"]
    assert trial.with_idea.passes == all(
        finding.weight != "error" for finding in trial.with_idea.findings
    )

    # What its lines are worth is measured in the build made around it: Arc's lightning feeds
    # the chain of damage gained as extra damage of the next element.
    lines = trial.lines["Amulet"]
    assert sorted(line.index for line in lines) == [1, 2, 3, 4]
    lightning = next(line for line in lines if "Lightning Damage as Extra" in line.line)
    assert lightning.share is not None and lightning.share > 0


def test_an_idea_adds_the_skills_its_conditions_need(witch: Engine) -> None:
    start = witch.save_xml()
    curse = Idea("curse", skills=({"gems": [{"name": "Conductivity"}]},))
    options = BuildSearchOptions(
        supports=SupportSearchOptions(links=4, passes=1), parts=("supports",), rounds=1
    )

    trial = try_idea(witch, start, curse, balanced_goal(), options)

    assert ["Conductivity"] in trial.with_idea.profile["otherSkills"]
    assert ["Conductivity"] not in trial.without.profile["otherSkills"]
    for built in (trial.with_idea, trial.without):
        assert built.profile["mainSkill"]["name"] == "Arc"
    assert trial.lines == {} and trial.unexplained == {}


def test_an_idea_that_cannot_be_put_in_as_it_says_is_refused(witch: Engine) -> None:
    # A saved build, so that every snapshot holds Path of Building's serialized defaults.
    witch.load_xml(witch.save_xml())
    start = witch.save_xml()
    goal = balanced_goal()
    with pytest.raises(DiscoverError, match="puts in no item"):
        try_idea(witch, start, Idea("nothing"), goal, OPTIONS)
    avoided = BuildSearchOptions(
        gear=GearSearchOptions(
            slots=("Ring 1",), excluded_uniques=frozenset({"Natural Hierarchy"})
        ),
        parts=("gear",),
    )
    with pytest.raises(DiscoverError, match="told to avoid"):
        try_idea(witch, start, CHAIN, goal, avoided)
    # Named in another case, or given as its item text, it is the same unique.
    lower = Idea("chain", {"Amulet": {"unique": "natural hierarchy"}})
    with pytest.raises(DiscoverError, match="told to avoid"):
        try_idea(witch, start, lower, goal, avoided)
    text = Idea("chain", {"Amulet": {"raw": witch.unique("Natural Hierarchy")["raw"]}})
    with pytest.raises(DiscoverError, match="told to avoid"):
        try_idea(witch, start, text, goal, avoided)
    assert witch.save_xml() == start
    # A staff takes both hands. The shield in the off hand is no search's to put back, and one
    # the idea itself puts in first is lost as well.
    shield = {"raw": "Rarity: NORMAL\nTwig Spirit Shield"}
    staff = {"raw": "Rarity: NORMAL\nGnarled Branch"}
    both = Idea("both", {"Weapon 2": shield, "Weapon 1": staff})
    with pytest.raises(DiscoverError, match=r"empties \['Weapon 2'\]"):
        try_idea(witch, start, both, goal, OPTIONS)
    # A trial that fails leaves the build it started from.
    assert witch.save_xml() == start
    witch.equip("Weapon 2", raw=shield["raw"])
    with pytest.raises(DiscoverError, match=r"empties \['Weapon 2'\]"):
        try_idea(
            witch, witch.save_xml(), Idea("staff", {"Weapon 1": staff}), goal, OPTIONS
        )
    # The off hand is among the slots an item search may fill, but none runs.
    supports = BuildSearchOptions(parts=("supports",), rounds=1)
    with pytest.raises(DiscoverError, match=r"empties \['Weapon 2'\]"):
        try_idea(
            witch, witch.save_xml(), Idea("staff", {"Weapon 1": staff}), goal, supports
        )


def test_lines_an_item_already_goes_without_stay_out(witch: Engine) -> None:
    # Natural Hierarchy without its first line: the others are numbered as on the whole item,
    # and each is weighed with the first one still out.
    item: dict[str, Any] = {"unique": "Natural Hierarchy", "without": [1]}
    witch.equip("Amulet", unique="Natural Hierarchy", without=[1])
    profile = describe(witch)

    lines = line_worth(witch, profile, "Amulet", item)

    assert lines is not None
    assert sorted(line.index for line in lines) == [2, 3, 4]
    stat = damage_stat(profile["stats"])
    basis = nothing_assumed(profile["config"])
    worth = {}
    for kept in ([1], [1, 2]):
        (outcome,) = witch.what_if(
            [{**basis, "item": {"slot": "Amulet", **item, "without": kept}}],
            stats=[stat, "TotalEHP"],
        )["results"]
        stats = outcome["stats"]
        worth[tuple(kept)] = stats[stat] * stats["TotalEHP"] ** 0.5
    second = next(line for line in lines if line.index == 2)
    assert second.share == pytest.approx(1 - worth[(1, 2)] / worth[(1,)])
