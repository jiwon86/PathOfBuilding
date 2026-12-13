"""Only the selected skill's repeat payments and single-instance uptime change."""

from __future__ import annotations

import pytest

from pob_ai.validate import skill_cadence


def test_single_ignite_gap_does_not_apply_an_existing_penalty_twice() -> None:
    stats = {
        "Cooldown": 8.35,
        "IgniteDuration": 4.73,
        "IgniteStacksMax": 1,
        "IgniteStackPotential": 1,
        "IgniteDPS": 1000,
    }
    result = skill_cadence(stats, 4)
    assert result["requestedIntervalSec"] == 4
    assert result["effectiveIntervalSec"] == 8.35
    assert result["ignite"]["gapSec"] == pytest.approx(3.62)
    fraction = 4.73 / 8.35
    assert result["ignite"]["maxUptime"] == pytest.approx(fraction)
    assert result["ignite"]["intervalDPS"] == pytest.approx(1000 * fraction)
    stats.update(IgniteStackPotential=fraction, IgniteDPS=1000 * fraction)
    assert skill_cadence(stats, 4)["ignite"]["intervalDPS"] == pytest.approx(
        stats["IgniteDPS"]
    )
    assert skill_cadence(stats, 10)["ignite"]["intervalDPS"] == pytest.approx(473)
    stats["IgniteStacksMax"] = 2
    assert "unmodelled" in skill_cadence(stats, 10)["ignite"]


def test_upfront_capacity_continuous_drain_and_repeat_cost_are_distinct() -> None:
    stats = {
        "Life": 3000,
        "LifeUnreserved": 400,
        "LifeCost": 427,
        "LifePerSecondCost": 1283.05,
        "ESCost": 0,
        "ESPerSecondCost": 35,
    }
    assert skill_cadence(stats)["resources"]["Life"]["averagePerSecond"] == 1283.05
    pools = skill_cadence(stats, 4)["resources"]
    assert pools["Life"]["averagePerSecond"] == 106.75
    assert pools["Life"]["pobPerSecond"] == 1283.05
    assert not pools["Life"]["canPayOnce"]
    assert pools["EnergyShield"]["averagePerSecond"] == 35


def test_single_dot_uses_its_own_duration_and_not_the_total_of_all_ailments() -> None:
    stats = {
        "Duration": 3,
        "TotalDot": 200,
        "TotalDotInstance": 200,
        "TotalDotDPS": 5000,
        "ManaCost": 60,
        "ManaPerSecondCost": 15,
        "EffectiveCooldown": 5,
    }
    result = skill_cadence(stats, 2)
    assert result["singleDot"]["intervalDPS"] == 120
    assert result["resources"]["Mana"]["averagePerSecond"] == 12
    assert skill_cadence(stats)["resources"]["Mana"]["averagePerSecond"] == 15
    delayed = skill_cadence({**stats, "DurationUptime": 37.5}, 2)["singleDot"]
    assert delayed["maxUptime"] == 0.375 and delayed["gapSec"] == 5
    assert "singleDot" not in skill_cadence({**stats, "TotalDot": 900}, 2)
