"""The toolbox itself and the goal specs: no engine involved."""

from __future__ import annotations

from typing import Any

import pytest

from pob_ai.agent import INSTRUCTIONS, Tool, Toolbox, ToolError
from pob_ai.agent.goalspec import check_stats, describe_goal, goal_from_spec
from pob_ai.engine import EngineCommandError, EngineCrashedError, EngineStartupError
from pob_ai.search import SearchError, balanced_goal

# Claude Code cuts server instructions and tool descriptions off at this length.
DESCRIPTION_LIMIT = 4096


def echo(raises: Exception | None = None) -> Tool:
    def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        if raises is not None:
            raise raises
        return {"got": arguments}

    return Tool(
        name="echo",
        description="Gives back what it got.",
        input_schema={
            "type": "object",
            "additionalProperties": False,
            "required": ["word"],
            "properties": {
                "word": {"type": "string"},
                "times": {"type": "integer", "minimum": 1},
            },
        },
        handler=handler,
    )


def test_call_checks_arguments_against_the_schema() -> None:
    box = Toolbox([echo()])
    assert box.call("echo", {"word": "hi", "times": 2}) == {
        "got": {"word": "hi", "times": 2}
    }
    for arguments, where in (
        ({}, "arguments"),
        ({"word": 5}, "word"),
        ({"word": "hi", "times": 0}, "times"),
        ({"word": "hi", "loud": True}, "arguments"),
    ):
        with pytest.raises(ToolError) as raised:
            box.call("echo", arguments)
        assert f"echo: invalid {where}" in str(raised.value)
    with pytest.raises(ToolError) as raised:
        box.call("shout", {})
    assert "no tool named 'shout'" in str(raised.value) and "echo" in str(raised.value)


def test_failures_a_caller_can_put_right_become_tool_errors() -> None:
    refused = EngineCommandError(
        "invalid_slot", "a Ring cannot go there", {"slot": "Helmet"}
    )
    for error, text in (
        (refused, "echo: invalid_slot: a Ring cannot go there {'slot': 'Helmet'}"),
        (SearchError("the objective is zero"), "echo: the objective is zero"),
        (EngineStartupError("worker slots in use"), "could not start a PoB worker"),
        (
            EngineCrashedError("worker exited"),
            "the engine failed and its build is lost",
        ),
    ):
        with pytest.raises(ToolError) as raised:
            Toolbox([echo(raises=error)]).call("echo", {"word": "hi"})
        assert text in str(raised.value)
    # Anything else is a defect and is not dressed up as the caller's mistake.
    with pytest.raises(ZeroDivisionError):
        Toolbox([echo(raises=ZeroDivisionError())]).call("echo", {"word": "hi"})


def test_toolbox_refuses_two_tools_of_one_name_and_closes_what_it_holds() -> None:
    with pytest.raises(ValueError):
        Toolbox([echo(), echo()])
    closed = []
    with Toolbox([echo()], close=lambda: closed.append(True)) as box:
        assert [tool.name for tool in box.tools] == ["echo"]
    assert closed == [True]


def test_goal_spec_starts_from_the_balanced_goal() -> None:
    assert goal_from_spec(None) == balanced_goal()
    assert goal_from_spec({}) == balanced_goal()
    sturdy = goal_from_spec({"defence_weight": 1.0, "offence": "FullDPS"})
    assert dict(sturdy.maximize) == {"FullDPS": 1.0, "TotalEHP": 1.0}
    assert sturdy.requirements == balanced_goal().requirements
    assert dict(goal_from_spec({"maximize": {"Life": 1}}).maximize) == {"Life": 1}


def test_use_interval_changes_only_default_sustain_floors() -> None:
    stats = {
        "CombinedDPS": 100,
        "TotalEHP": 400,
        "FireResist": 75,
        "ColdResist": 75,
        "LightningResist": 75,
        "LifeCost": 427,
        "LifePerSecondCost": 854,
        "LifeRegenRecovery": 500,
        "NetLifeRegen": 95,
        "LifeLeechGainRate": 5,
        "ManaCost": 20,
        "ManaPerSecondCost": 40,
        "ManaUnreserved": 18,
        "EnergyShield": 80,
        "ESCost": 80,
        "ESPerSecondCost": 160,
    }
    goal = goal_from_spec({"use_interval_sec": 4})
    assert goal == balanced_goal(use_interval_sec=4)
    assert describe_goal(goal)["use_interval_sec"] == 4
    assert "use_interval_sec" not in describe_goal(balanced_goal())
    assert {"LifeCost", "Cooldown", "EffectiveCooldown"} <= set(goal.stats)
    assert goal.required_stats == balanced_goal().required_stats
    assert goal.objective(stats) == balanced_goal().objective(stats)
    assert goal.shortfalls(stats) == {
        "LifeRegenRecovery+LifeLeechGainRate": 6.75,
        "ManaRegenRecovery+ManaLeechGainRate": 5,
        "EnergyShieldRegenRecovery+EnergyShieldLeechGainRate": 20,
        "ManaUnreserved": 2,
    }
    assert goal.fitness(stats) == pytest.approx(
        2000 * 0.5 ** ((6.75 + 5 + 20) / 25 + 2 / 10)
    )
    slower = {**stats, "Cooldown": 8}
    assert goal.guided_by({"Str": 1}).shortfalls(slower) == {
        "ManaRegenRecovery+ManaLeechGainRate": 2.5,
        "EnergyShieldRegenRecovery+EnergyShieldLeechGainRate": 10,
        "ManaUnreserved": 2,
    }
    assert stats["LifePerSecondCost"] == 854

    adjusted = goal_from_spec(
        {"require": [{"stat": ["LifeRegenRecovery", "LifeLeechGainRate"], "min": 150}]},
        default=goal,
    )
    assert adjusted.use_interval_sec == 4
    assert adjusted.shortfalls(stats)["LifeRegenRecovery+LifeLeechGainRate"] == 50


@pytest.mark.parametrize("interval", [0, -1, True, None, float("inf"), float("nan")])
def test_invalid_use_interval_is_refused(interval: object) -> None:
    with pytest.raises(ToolError, match="use_interval_sec"):
        goal_from_spec({"use_interval_sec": interval})


def test_goal_spec_adds_retunes_and_drops_requirements() -> None:
    goal = goal_from_spec(
        {
            "require": [
                {"stat": "Life", "min": 4000},
                {"stat": "FireResist", "min": 80, "tolerance": 5},
                {"stat": ["Str", "Dex"], "min": "ReqStr"},
            ],
            "without": ["ManaUnreserved", "ManaRegenRecovery+ManaLeechGainRate"],
        }
    )
    required = {r.label: (r.minimum, r.tolerance) for r in goal.requirements}
    assert required["Life"] == (4000, 400)
    assert required["FireResist"] == (80, 5)
    assert required["ColdResist"] == (75, 15)
    assert required["Str+Dex"] == ("ReqStr", 10)
    assert "ManaUnreserved" not in required
    assert "ManaRegenRecovery+ManaLeechGainRate" not in required
    assert "LifeRegenRecovery+LifeLeechGainRate" in required

    described = describe_goal(goal)
    assert described["maximize"] == {"CombinedDPS": 1.0, "TotalEHP": 0.5}
    assert {"label": "Life", "min": 4000, "tolerance": 400} in described["require"]

    with pytest.raises(ToolError) as raised:
        goal_from_spec({"without": ["Mana"]})
    assert "ManaUnreserved" in str(raised.value)


def test_new_value_for_a_default_requirement_keeps_how_it_is_judged() -> None:
    # The default life sustain also counts what the build does to itself (net regeneration);
    # asking for more of it must not turn it into a plain sum of regeneration and leech.
    label = "LifeRegenRecovery+LifeLeechGainRate"
    goal = goal_from_spec(
        {"require": [{"stat": ["LifeRegenRecovery", "LifeLeechGainRate"], "min": 50}]}
    )
    (sustain,) = [r for r in goal.requirements if r.label == label]
    (default,) = [r for r in balanced_goal().requirements if r.label == label]
    # (A minimum given without a tolerance gets a tenth of itself, as any requirement does.)
    assert type(sustain) is type(default)
    assert (sustain.minimum, sustain.tolerance) == (50, 5)
    # Burning 300 a second with 200 regeneration: short by 150 of the 50 asked for.
    burning = {"LifeRegenRecovery": 200, "NetLifeRegen": -100, "LifeLeechGainRate": 0}
    assert sustain.shortfall(burning) == 150
    # A build that does nothing to itself has no net regeneration, and that is no shortfall.
    assert sustain.shortfall({"LifeRegenRecovery": 200, "LifeLeechGainRate": 0}) == 0
    assert "NetLifeRegen" in goal.stats and "NetLifeRegen" not in goal.required_stats


def test_goal_with_a_stat_pob_does_not_report_is_refused() -> None:
    reported = [
        "CombinedDPS",
        "TotalEHP",
        "Life",
        "FireResist",
        "ColdResist",
        "LightningResist",
    ]
    reported += ["Str", "Dex", "Int", "ManaUnreserved", "ManaCost", "ManaRegenRecovery"]
    reported += ["ManaLeechGainRate", "ManaPerSecondCost", "LifeRegenRecovery"]
    reported += ["LifeLeechGainRate", "LifePerSecondCost", "EnergyShield", "ESCost"]
    reported += [
        "EnergyShieldRegenRecovery",
        "EnergyShieldLeechGainRate",
        "ESPerSecondCost",
    ]
    # Requirements PoB reports only while something asks for the attribute are let through.
    check_stats(goal_from_spec(None), reported)
    with pytest.raises(ToolError) as raised:
        check_stats(
            goal_from_spec({"require": [{"stat": "Lyfe", "min": 4000}]}), reported
        )
    assert "'Lyfe'" in str(raised.value) and "Life" in str(raised.value)
    with pytest.raises(ToolError):
        check_stats(goal_from_spec({"offence": "CombinedDSP"}), reported)


def test_instructions_fit_where_they_are_shown() -> None:
    assert 500 < len(INSTRUCTIONS) <= DESCRIPTION_LIMIT
