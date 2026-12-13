"""Sin uses live skill evidence without changing the selected skill or build."""

from __future__ import annotations

import json

import pytest

from pob_ai.engine import Engine
from pob_ai.validate import CADENCE_STATS, skill_cadence
from pob_ai.web.sin_evidence import cadence_response, coverage_response


def test_coverage_keeps_main_first_and_distinguishes_assumptions_from_gaps(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_class("Ranger")
    engine.set_level(95)
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nDualstring Bow")
    engine.set_skills(
        [
            {"gems": [{"name": "Flame Wall", "level": 18}]},
            {
                "gems": [
                    {"name": "Spiral Volley", "level": 18},
                    {"name": "Fire Attunement"},
                    {"name": "Rageforged II"},
                ]
            },
        ],
        main_socket_group=2,
    )
    engine.set_config({"multiplierRage": 30, "flameWallAddedDamage": True})
    before = engine.save_xml()
    answer = coverage_response(engine, "ko", "dps")
    assert answer["intent"] == "coverage" and answer["goal"] == "dps"
    assert "미반영" in answer["reply"] and len(answer["followups"]) == 3
    assert "tooltip" not in json.dumps(answer, allow_nan=False)
    main, related = answer["recommendations"]
    for card in (main, related):
        assert card["kind"] == "coverage" and card["canApply"] is False
        assert "applyPayload" not in card
    data = main["coverageData"]
    assert data["main"] and data["group"] == 2 and data["skill"] == "Spiral Volley"
    measured = {entry["metric"]: entry["value"] for entry in data["computed"]}
    assert (
        measured["AverageDamage"]
        == engine.evaluate(["AverageDamage"])["stats"]["AverageDamage"]
    )
    assert data["assumedByConfig"]["multiplierRage"] == 30
    assert any(
        gap["source"] == "Rageforged II" and gap["supported"]
        for gap in data["unmodelled"]
    )
    assert main["evidence"]["limitations"] and main["evidence"]["assumptions"]
    other = related["coverageData"]
    assert other["skill"] == "Flame Wall" and not other["computed"]
    assert other["assumedByConfig"] == {"flameWallAddedDamage": True}
    assert engine.save_xml() == before


def test_cadence_reports_the_cooldown_and_only_an_ignite_ceiling(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_class("Ranger")
    engine.set_level(95)
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nDualstring Bow")
    engine.set_skills(
        [
            {
                "gems": [
                    {"name": "Spiral Volley", "level": 18},
                    {"name": "Fire Attunement"},
                    {"name": "Hourglass"},
                ]
            }
        ]
    )
    before = engine.save_xml()
    answer = cadence_response(engine, "en", "sustain", 4)
    assert answer["intent"] == "cadence" and answer["goal"] == "sustain"
    assert "cooldown" in answer["reply"] and "summary" not in answer
    (card,) = answer["recommendations"]
    assert card["kind"] == "cadence" and card["canApply"] is False
    assert "applyPayload" not in card
    data = card["cadenceData"]
    assert data == skill_cadence(engine.evaluate(CADENCE_STATS)["stats"], 4)
    assert data["effectiveIntervalSec"] == data["cooldownSec"] > 4
    assert data["ignite"]["maxUptime"] < 1 and data["ignite"]["gapSec"] > 0
    assert "upper limit" in " ".join(card["evidence"]["assumptions"])
    assert engine.save_xml() == before


def test_cadence_separates_upfront_payment_from_average_and_native_costs(
    witch: Engine,
) -> None:
    witch.set_skills(
        [
            {"gems": [{"name": "Arc"}]},
            {"gems": [{"name": "Wrath", "level": 1}, {"name": "Zealotry", "level": 1}]},
        ]
    )
    before = witch.save_xml()
    preview = cadence_response(witch, "ko", "sustain", 30)
    assert preview["mood"] == "warning" and "1회" in preview["reply"]
    mana = preview["recommendations"][0]["cadenceData"]["resources"]["Mana"]
    assert not mana["canPayOnce"] and mana["available"] == 0
    assert mana["averagePerSecond"] == mana["costPerUse"] / 30
    native = cadence_response(witch, "ko", "sustain", None)
    data = native["recommendations"][0]["cadenceData"]
    assert data["costBasis"] == "pobContinuousUse"
    assert data["resources"]["Mana"]["averagePerSecond"] == mana["pobPerSecond"]
    with pytest.raises(ValueError, match="use_interval_sec"):
        cadence_response(witch, "ko", "sustain", 0)
    assert witch.save_xml() == before


def test_cadence_does_not_treat_reservation_as_repeat_payments(witch: Engine) -> None:
    witch.set_skills([{"gems": [{"name": "Wrath"}]}])
    answer = cadence_response(witch, "en", "sustain", 8)
    assert "no per-use" in answer["reply"]
    assert answer["recommendations"][0]["cadenceData"]["resources"] == {}


@pytest.mark.parametrize("enabled", [False, True])
def test_no_active_main_never_uses_pobs_fallback_attack(
    poe2_engine: Engine, enabled: bool
) -> None:
    # A disabled gem falls back to Punch. An enabled bow skill needs a bow.
    poe2_engine.set_level(95)
    poe2_engine.set_skills([{"gems": [{"name": "Spiral Volley", "enabled": enabled}]}])
    for answer in (
        coverage_response(poe2_engine, "en", "balanced"),
        cadence_response(poe2_engine, "en", "balanced", 4),
    ):
        assert answer["mood"] == "warning" and not answer["recommendations"]
        assert "No main skill" in answer["reply"]
