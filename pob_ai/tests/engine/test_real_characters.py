"""The engine on real characters: what people play in the league the latest tree belongs to."""

from __future__ import annotations

import math

import pytest

from pob_ai.engine import Engine

from .. import real_characters

LIMB_SLOTS = ("Head", "Body", "Arm", "Leg")
# The line of a limb item that scales what the gloves or the boots give.
SCALES_ANOTHER_ITEM = "bonuses gained from Equipped"


def differing(engine: Engine, stated: dict[str, float]) -> list[str]:
    """The numbers an export states that the engine does not arrive at."""
    ours = engine.evaluate(list(stated))["stats"]
    return [
        stat
        for stat, value in stated.items()
        if isinstance(ours.get(stat), (int, float))
        and math.isfinite(value)
        and ours[stat] != pytest.approx(value, rel=1e-6, abs=1e-6)
    ]


@pytest.mark.parametrize("name", real_characters.NAMES)
def test_real_characters_load_on_the_latest_tree(engine: Engine, name: str) -> None:
    summary = engine.import_code(real_characters.code(name))
    assert summary["treeVersion"] == engine.info["latestTreeVersion"]
    points = summary["points"]
    assert 100 < points["used"] <= points["available"]
    assert points["ascendancyUsed"] == points["ascendancyAvailable"] == 8

    evaluation = engine.evaluate(["Life", "TotalEHP"])
    assert evaluation["stats"]["Life"] >= 1 and evaluation["stats"]["TotalEHP"] > 1000
    assert evaluation["mainSkill"]["name"] and not evaluation["mainSkill"]["disabled"]
    assert sum("item" in slot for slot in engine.item_slots()) >= 15
    assert engine.diagnostics()["unsupported"]["gems"] == []


@pytest.mark.parametrize("name", real_characters.NAMES)
def test_engine_reproduces_the_numbers_a_characters_export_states(
    engine: Engine, name: str
) -> None:
    # poe.ninja calculates every character with Path of Building and writes the outcome into the
    # build code. The bridge loads the same code and has to arrive at the same numbers.
    stated = real_characters.stated_stats(name)
    assert sum(math.isfinite(value) for value in stated.values()) > 80
    engine.import_code(real_characters.code(name))

    # One thing was calculated differently when these exports were made: a limb item that
    # scales the bonuses of gloves or boots did nothing until upstream repaired it (#10484,
    # five days before the download). The character that wears one differs by exactly that.
    scaling = [
        slot
        for slot in LIMB_SLOTS
        if any(
            SCALES_ANOTHER_ITEM in line
            for line in engine.get_item(slot).get("item", {}).get("implicits", [])
        )
    ]
    assert bool(scaling) == (name == real_characters.FLASK_BUILD)
    if scaling:
        assert differing(engine, stated)
        for slot in scaling:
            engine.unequip(slot)
    assert differing(engine, stated) == []
