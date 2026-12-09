"""Sin's build examples use the active native PoB snapshot."""

import pytest

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.web.sin_mechanic_context import mechanic_build_context

_HAS_POE2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()


def _start(engine: Engine, ascendancy: str, skill: str) -> None:
    engine.new_build()
    engine.set_level(90)
    engine.set_class("Witch", ascendancy)
    engine.set_skills([{"gems": [{"name": skill, "level": 1}]}])


@pytest.mark.skipif(not _HAS_POE2, reason="PoB2 checkout required")
def test_poe2_range_evidence_follows_native_auto_and_manual_surrounded() -> None:
    with Engine(game="poe2", workers=1) as engine:
        _start(engine, "Lich", "Spark")
        requested = [
            "Surrounded",
            "Presence",
            "Fortification",
            "SpellSuppression",
            "unknown",
            "Presence",
        ]
        original = engine.save_xml()
        context = mechanic_build_context(engine, requested, "en")
        assert engine.save_xml() == original
        assert list(context) == ["Surrounded", "Presence"]
        surrounded, tab = context["Surrounded"]
        assert tab == "config"
        assert "Enemies required 5" in surrounded
        assert "Surrounded radius 3 m" in surrounded
        assert "Configured target distance 2 m" in surrounded
        assert "Surrounded inactive" in surrounded
        assert "within Presence" in context["Presence"][0]

        engine.set_config(
            {"enemyDistance": 30},
            custom_mods="Require 5 fewer enemies to be Surrounded",
        )
        context = mechanic_build_context(engine, requested, "en")
        assert "Enemies required 1" in context["Surrounded"][0]
        assert "Surrounded automatically" in context["Surrounded"][0]
        assert "within Presence" in context["Presence"][0]

        engine.set_config({"enemyDistance": 55, "conditionSurrounded": True})
        original = engine.save_xml()
        context = mechanic_build_context(engine, requested, "ko")
        assert engine.save_xml() == original
        assert "수동 포위 설정 적용 중" in context["Surrounded"][0]
        assert "설정된 대상 거리 5.5m" in context["Surrounded"][0]
        assert "접근 반경 4m" in context["Presence"][0]
        assert "접근 범위 밖" in context["Presence"][0]


@pytest.mark.skipif(not _HAS_POE2, reason="PoB2 checkout required")
def test_poe2_ailment_inputs_are_separate_from_applied_effects() -> None:
    with Engine(game="poe2", workers=1) as engine:
        _start(engine, "Lich", "Spark")
        requested = [
            "Shock",
            "Chill",
            "Deflect",
            "Spirit",
            "AilmentThreshold",
            "Rage",
            "Suppress",
        ]
        context = mechanic_build_context(engine, requested, "en")
        assert "Shock effect applied to the enemy 0%" in context["Shock"][0]
        assert "Enemy shock checkbox off in Config" in context["Shock"][0]
        assert "Chill effect applied to the enemy 0%" in context["Chill"][0]
        assert "Deflect chance 0%" in context["Deflect"][0]
        assert (
            context["Spirit"][1] == "calcs"
            and "Unreserved Spirit" in context["Spirit"][0]
        )
        assert "elemental ailment threshold" in context["AilmentThreshold"][0]
        assert "Rage" not in context and "Suppress" not in context

        engine.set_config(
            {
                "conditionEnemyShocked": True,
                "conditionShockEffect": 13,
                "conditionEnemyChilled": True,
                "conditionEnemyChilledEffect": 17,
                "multiplierRage": 7,
            }
        )
        original = engine.save_xml()
        context = mechanic_build_context(engine, requested, "en")
        assert engine.save_xml() == original
        assert "Shock magnitude entered in Config 13%" in context["Shock"][0]
        assert "Chill magnitude entered in Config 17%" in context["Chill"][0]
        stats = engine.evaluate(["CurrentShock", "CurrentChill", "Rage"])["stats"]
        assert (
            f"Shock effect applied to the enemy {stats['CurrentShock']:g}%"
            in context["Shock"][0]
        )
        assert (
            f"Chill effect applied to the enemy {stats['CurrentChill']:g}%"
            in context["Chill"][0]
        )
        assert "Rage entered in Config 7" in context["Rage"][0]
        assert "Rage" not in stats and "Rage applied" not in context["Rage"][0]


@pytest.mark.skipif(not _HAS_POE2, reason="PoB2 checkout required")
def test_poe2_frozen_assumption_does_not_stand_in_for_freeze_buildup() -> None:
    with Engine(game="poe2", workers=1) as engine:
        _start(engine, "Lich", "Ice Nova")
        requested = ["Freeze", "Frozen"]
        context = mechanic_build_context(engine, requested, "en")
        native = engine.evaluate(["FreezeBuildupAvg"])["stats"]["FreezeBuildupAvg"]
        assert native > 0
        freeze = context["Freeze"][0]
        assert "average freeze buildup per hit " in freeze and freeze.endswith("%")
        displayed = float(freeze.rsplit(" ", 1)[1].removesuffix("%"))
        assert displayed > 0 and displayed == pytest.approx(native, rel=0.005)
        assert context["Freeze"][1] == "calcs"
        assert "Enemy frozen checkbox off in Config" in context["Frozen"][0]
        assert context["Frozen"][1] == "config"

        engine.set_config({"conditionEnemyFrozen": True})
        original = engine.save_xml()
        frozen = mechanic_build_context(engine, ["Frozen"], "ko")["Frozen"][0]
        assert engine.save_xml() == original
        assert "전투 설정에서 동결된 적을 가정함" in frozen
        assert "축적" not in frozen


def test_poe1_mechanic_context_reads_only_supported_game_evidence() -> None:
    with Engine(game="poe1", workers=1) as engine:
        _start(engine, "Elementalist", "Arc")
        engine.set_config(
            {"buffFortification": True, "overrideFortification": 12},
            custom_mods="+100 to maximum Energy Shield",
        )
        original = engine.save_xml()
        context = mechanic_build_context(
            engine,
            [
                "Armour",
                "EnergyShield",
                "ESRechargeRate",
                "Accuracy",
                "CriticalStrike",
                "Block",
                "SpellSuppression",
                "Fortification",
                "Leech",
                "Recoup",
                "Surrounded",
                "Deflect",
                "Spirit",
            ],
            "en",
        )
        assert engine.save_xml() == original
        assert "Armour 0" in context["Armour"][0]
        assert "Recharge delay 2s" in context["EnergyShield"][0]
        assert "Recharge rate" in context["ESRechargeRate"][0]
        assert (
            "Accuracy rating" in context["Accuracy"][0]
            and "Attack hit chance" not in context["Accuracy"][0]
        )
        assert "Critical hit chance" in context["CriticalStrike"][0]
        assert "Spell block chance 0%" in context["Block"][0]
        assert "Effective spell suppression chance 0%" in context["SpellSuppression"][0]
        assert (
            "Fortification stacks applied 12" in context["Fortification"][0]
            and context["Fortification"][1] == "config"
        )
        assert "Life leech 0/s" in context["Leech"][0]
        assert "Life recoup 0%" in context["Recoup"][0]
        assert {"Surrounded", "Deflect", "Spirit"}.isdisjoint(context)

        engine.set_config({"buffFortification": False})
        fortification, _ = mechanic_build_context(engine, ["Fortification"], "en")[
            "Fortification"
        ]
        assert "Fortification inactive" in fortification
        assert "Fortification stacks applied" not in fortification
