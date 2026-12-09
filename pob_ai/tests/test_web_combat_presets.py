"""Combat presets apply native encounter defaults in both PoB engines."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.games import GameId
from pob_ai.web.combat_presets import combat_preset


@pytest.mark.parametrize(
    "game",
    [
        "poe1",
        pytest.param(
            "poe2",
            marks=pytest.mark.skipif(
                not (
                    default_poe2_repo_root() / "src" / "HeadlessWrapper.lua"
                ).is_file(),
                reason="PoE2 checkout is unavailable",
            ),
        ),
    ],
)
def test_encounter_presets_clear_native_boss_overrides(game: GameId) -> None:
    with Engine(game=game, workers=1) as engine:
        engine.new_build()
        options = {entry["var"]: entry for entry in engine.config_options()}
        boss_setting = options["enemyIsBoss"]
        assert boss_setting["section"] == "Enemy Stats"
        assert boss_setting["default"] == "Pinnacle"
        assert [choice["value"] for choice in boss_setting["choices"]] == [
            "None",
            "Boss",
            "Pinnacle",
            "Uber",
        ]
        assert options["enemyDamageType"]["default"] == "Average"
        boss_overrides = {
            "enemyIsBoss": "Uber",
            "enemyLevel": 85,
            "conditionEnemyRareOrUnique": True,
            "presetBossSkills": "Shaper Slam",
            "enemyDamageRollRange": 80,
        }
        engine.set_config(boss_overrides, custom_mods="+5 to maximum Life")

        honest = engine.set_config(combat_preset(engine, "honest"))
        assert honest["values"]["DisableEHPGainOnBlock"] is True
        assert honest["values"]["conditionBeenHitRecently"] is True
        assert honest["values"]["enemyIsBoss"] == "Uber"
        assert honest["values"]["presetBossSkills"] == "Shaper Slam"

        pinnacle = engine.set_config(combat_preset(engine, "pinnacle"))
        assert pinnacle["values"]["enemyIsBoss"] == "Pinnacle"
        assert pinnacle["values"]["DisableEHPGainOnBlock"] is True
        assert pinnacle["values"]["presetBossSkills"] == "None"
        assert "enemyLevel" not in pinnacle["changed"]

        engine.set_config(boss_overrides)
        mapping = engine.set_config(combat_preset(engine, "mapping"))
        assert mapping["values"]["enemyIsBoss"] == "None"
        assert mapping["values"]["presetBossSkills"] == "None"
        assert not {
            "enemyLevel",
            "conditionEnemyRareOrUnique",
            "presetBossSkills",
            "enemyDamageRollRange",
            "enemyDamageType",
        }.intersection(mapping["changed"])

        # The native boss-skill callback writes the implicit Average damage type
        # when a reset restores the editable damage-type control.
        engine.set_config(boss_overrides)
        reset = engine.set_config(combat_preset(engine, "reset"))
        assert reset["changed"] == {}
        assert reset["values"]["enemyIsBoss"] == "Pinnacle"
        assert reset["values"]["enemyDamageType"] == "Average"
        assert reset["customMods"] == "+5 to maximum Life"
