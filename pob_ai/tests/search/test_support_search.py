"""search_supports: the support gems of the main skill."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine
from pob_ai.search import (
    DELIVERY_TAGS,
    Goal,
    Requirement,
    SearchError,
    SupportSearchOptions,
    search_supports,
)

from ..conftest import ARC_LINKS

DAMAGE = Goal(maximize={"CombinedDPS": 1.0})
STARTING_LINKS = [gem["name"] for gem in ARC_LINKS]


def links(engine: Engine) -> list[str]:
    group = engine.get_skills()["groups"][engine.summary()["mainSocketGroup"] - 1]
    return [gem["name"] for gem in group["gems"]]


def fitness(engine: Engine, goal: Goal) -> float:
    return goal.fitness(engine.evaluate(goal.stats)["stats"])


def delivery_supports(engine: Engine) -> set[str]:
    return {
        gem["name"]
        for gem in engine.gems(support=True)
        if DELIVERY_TAGS & set(gem["tags"])
    }


def test_free_links_are_filled_and_weak_supports_replaced(witch: Engine) -> None:
    aura = {"label": "aura", "gems": [{"name": "Wrath"}, {"name": "Enlighten"}]}
    witch.set_skills([{"slot": "Body Armour", "gems": ARC_LINKS}, aura])
    before = fitness(witch, DAMAGE)

    result = search_supports(witch, DAMAGE)
    linked = links(witch)
    assert linked[0] == "Arc" and len(linked) == 6 == len(set(linked))
    assert result.fitness == fitness(witch, DAMAGE) > before == result.fitness_before
    assert result.rejected == []
    # New supports come with the quality the options ask for; other groups are left as they were.
    groups = witch.get_skills()["groups"]
    new = [gem for gem in groups[0]["gems"] if gem["name"] not in STARTING_LINKS]
    assert new and all(gem["quality"] == 20 for gem in new)
    assert [gem["name"] for gem in groups[1]["gems"]] == ["Wrath", "Enlighten"]
    assert groups[1]["label"] == "aura"

    # The moves, applied in order to the starting links, give the final ones.
    replay = list(STARTING_LINKS)
    for move in result.moves:
        if move.gem is None:
            assert replay.pop(move.index - 1) == move.replaced
        elif move.index > len(replay):
            replay.append(move.gem)
        else:
            assert replay[move.index - 1] == move.replaced
            replay[move.index - 1] = move.gem
    assert replay == linked


def test_supports_that_change_how_the_skill_is_used_are_left_alone(
    witch: Engine,
) -> None:
    delivery = delivery_supports(witch)
    assert {"Cast when Stunned", "Spell Totem", "Trap", "Blastchain Mine"} <= delivery

    # They are not linked ...
    search_supports(witch, DAMAGE)
    assert not set(links(witch)) & delivery
    # ... and one the build already has stays where it is.
    totem = [ARC_LINKS[0], {"name": "Spell Totem"}]
    witch.set_skills([{"slot": "Body Armour", "gems": totem}])
    search_supports(witch, DAMAGE, SupportSearchOptions(links=4))
    assert links(witch)[:2] == ["Arc", "Spell Totem"] and len(links(witch)) == 4


def test_number_alone_would_make_the_skill_a_triggered_one(
    veteran: Engine,
) -> None:
    # Why delivery supports are excluded by default: on a finished character PoB's number for Arc is
    # highest with Cast when Stunned linked, which says nothing about how often that would cast.
    damage = Goal(maximize={"CombinedDPS": 1.0})
    predicted = veteran.what_if(
        [
            {"gem": {"group": 1, "index": 2, "name": name, "quality": 20}}
            for name in ("Cast when Stunned", "Spell Echo")
        ],
        stats=damage.stats,
    )["results"]
    assert damage.fitness(predicted[0]["stats"]) > damage.fitness(predicted[1]["stats"])

    search_supports(veteran, damage)
    assert not set(links(veteran)) & delivery_supports(veteran)


def test_supports_the_build_is_better_off_without_are_taken_out(witch: Engine) -> None:
    usable = Goal(
        maximize={"CombinedDPS": 1.0},
        requirements=(Requirement("Str", "ReqStr", tolerance=10),),
    )
    strength_support = [ARC_LINKS[0], {"name": "Melee Physical Damage"}]
    witch.set_skills([{"slot": "Body Armour", "gems": strength_support}])
    assert usable.shortfalls(witch.evaluate(usable.stats)["stats"])["Str"] > 50

    result = search_supports(witch, usable, SupportSearchOptions(links=2))
    first = result.moves[0]
    assert (first.index, first.gem, first.replaced) == (
        2,
        None,
        "Melee Physical Damage",
    )
    linked = links(witch)
    assert len(linked) == 2 and "Melee Physical Damage" not in linked
    assert result.shortfalls == {}


def test_support_search_is_repeatable(witch: Engine) -> None:
    first = search_supports(witch, DAMAGE, SupportSearchOptions(links=5))
    chosen = links(witch)
    witch.set_skills([{"slot": "Body Armour", "gems": ARC_LINKS}])
    second = search_supports(witch, DAMAGE, SupportSearchOptions(links=5))
    assert links(witch) == chosen and second.moves == first.moves


def test_links_without_a_socket_are_unlinked_again(witch: Engine) -> None:
    # Gloves have four sockets. PoB only says so once a fifth gem is really linked.
    witch.equip("Gloves", craft={"base": "Silk Gloves"})
    witch.set_skills([{"slot": "Gloves", "gems": ARC_LINKS}])
    result = search_supports(witch, DAMAGE, SupportSearchOptions(links=6))
    assert len(links(witch)) == 4
    assert result.rejected
    assert all("too many gems" in rejected.reason for rejected in result.rejected)
    assert not [warning for warning in result.warnings if "too many gems" in warning]
    assert result.fitness == fitness(witch, DAMAGE) >= result.fitness_before


def test_support_search_needs_a_main_skill_with_links(engine: Engine) -> None:
    engine.set_class("Witch", "Elementalist")
    bastion = next(
        node
        for node in engine.nodes(allocated=False)
        if any("Primal Aegis" in line for line in node["stats"])
    )
    engine.allocate(bastion["id"])
    with pytest.raises(SearchError):
        search_supports(engine, DAMAGE)


def test_caller_can_keep_and_rule_out_supports(witch: Engine) -> None:
    # What the search links when left alone ...
    search_supports(witch, DAMAGE, SupportSearchOptions(links=3))
    free_choice = links(witch)
    assert "Faster Casting" not in free_choice
    favourite = free_choice[1]

    # ... loses a support the caller rules out, although the build has it and the number likes it.
    without = SupportSearchOptions(links=3, excluded=frozenset({favourite}))
    result = search_supports(witch, DAMAGE, without)
    assert result.ruled_out == [favourite]
    first = result.moves[0]
    assert (first.index, first.gem, first.replaced) == (2, None, favourite)
    chosen = links(witch)
    assert favourite not in chosen and len(chosen) == 3
    assert result.fitness == fitness(witch, DAMAGE)
    # Nothing is left to take out when the search runs again.
    assert search_supports(witch, DAMAGE, without).ruled_out == []
    assert links(witch) == chosen

    # A support the caller keeps stays where it is, whatever would do more in its place.
    kept = [ARC_LINKS[0], {"name": "Faster Casting"}]
    witch.set_skills([{"slot": "Body Armour", "gems": kept}])
    options = SupportSearchOptions(
        links=3, kept=frozenset({"Faster Casting"}), excluded=frozenset({favourite})
    )
    result = search_supports(witch, DAMAGE, options)
    chosen = links(witch)
    assert chosen[:2] == ["Arc", "Faster Casting"] and len(chosen) == 3
    assert favourite not in chosen
    assert all(move.replaced != "Faster Casting" for move in result.moves)

    # Kept and ruled out at once is a contradiction, and nothing is changed for it.
    both = frozenset({"Faster Casting"})
    with pytest.raises(SearchError) as raised:
        search_supports(witch, DAMAGE, SupportSearchOptions(kept=both, excluded=both))
    assert "Faster Casting" in str(raised.value)
    assert links(witch) == chosen


def test_ruling_a_support_out_overrides_what_its_tags_say(witch: Engine) -> None:
    # A totem support is the caller's decision either way: left alone by default, gone when
    # the caller says so.
    totem = [ARC_LINKS[0], {"name": "Spell Totem"}, {"name": "Faster Casting"}]
    witch.set_skills([{"slot": "Body Armour", "gems": totem}])
    options = SupportSearchOptions(links=3, excluded=frozenset({"Spell Totem"}))
    result = search_supports(witch, DAMAGE, options)
    assert result.ruled_out == ["Spell Totem"]
    assert "Spell Totem" not in links(witch) and len(links(witch)) == 3
