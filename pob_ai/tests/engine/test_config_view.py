"""Desktop Configuration reads against the active PoB build."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root
from pob_ai.games import GameId

_HAS_POE2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()
_GAMES = [
    "poe1",
    pytest.param(
        "poe2", marks=pytest.mark.skipif(not _HAS_POE2, reason="PoE2 checkout required")
    ),
]


@pytest.mark.parametrize("game", _GAMES)
def test_config_view_reads_native_order_and_option_visibility(game: GameId) -> None:
    with Engine(game=game, workers=1) as engine:
        engine.new_build()
        original = engine.save_xml()
        options = engine.config_options(visibility=True)
        ids = [option["optionId"] for option in options]
        by_var = {option["var"]: option for option in options}
        charges = by_var["overridePowerCharges"]
        assert charges["visibility"]["ifOption"] == "usePowerCharges"
        assert by_var["arcaneCloakUsedRecentlyCheck"]["subSection"] == "Arcane Cloak:"
        assert (
            by_var["arcaneCloakUsedRecentlyCheck"]["label"]
            == "Include in Mana spent Recently?"
        )
        assert by_var["enemyIsBoss"]["default"] == "Pinnacle"
        assert [choice["value"] for choice in by_var["enemyIsBoss"]["choices"]] == [
            "None",
            "Boss",
            "Pinnacle",
            "Uber",
        ]
        assert len(set(ids)) == len(options)
        assert all(option["section"] != "Custom Modifiers" for option in options)

        assert "visibleOptionIds" not in engine.get_config()
        view = engine.get_config(include_view=True)
        visible = view["visibleOptionIds"]
        assert visible == [option_id for option_id in ids if option_id in set(visible)]
        assert view["activeSetId"] == "1" and view["activeSetTitle"] == "Default"
        assert view["disabledOptionIds"] == []
        assert charges["optionId"] not in visible
        assert engine.save_xml() == original

        engine.set_config({"usePowerCharges": True})
        assert (
            charges["optionId"]
            in engine.get_config(include_view=True)["visibleOptionIds"]
        )
        assert [option["optionId"] for option in engine.config_options()] == ids


@pytest.mark.parametrize("game", _GAMES)
def test_config_tooltip_follows_active_dropdown_and_preserves_build(
    game: GameId,
) -> None:
    with Engine(game=game, workers=1) as engine:
        engine.new_build()
        options = {option["var"]: option for option in engine.config_options()}
        boss = options["presetBossSkills"]
        damage_type = options["enemyDamageType"]["optionId"]
        low_life = options["conditionLowLife"]
        assert boss["hasDynamicTooltip"] and low_life["hasDynamicTooltip"]
        assert not options["conditionEnemyShocked"]["hasDynamicTooltip"]
        original = engine.save_xml()

        tooltip = engine.config_tooltip(boss["optionId"])
        assert tooltip["optionId"] == boss["optionId"]
        assert "defaults for specific boss skills" in tooltip["tooltip"]
        assert "Shaper Slam" not in tooltip["tooltip"]
        low_life_tooltip = engine.config_tooltip(low_life["optionId"])["tooltip"]
        assert (
            "on Low Life" in low_life_tooltip and "% Life reserved" in low_life_tooltip
        )
        assert "^" not in low_life_tooltip
        assert (
            engine.config_tooltip(options["enemyChaosDamage"]["optionId"])["tooltip"]
            is None
        )
        with pytest.raises(EngineCommandError, match="unknown configuration option id"):
            engine.config_tooltip("not-a-config-row")
        assert engine.save_xml() == original

        engine.set_config({"presetBossSkills": "Shaper Slam"})
        selected = engine.save_xml()
        view = engine.get_config(include_view=True)
        assert (
            damage_type in view["visibleOptionIds"]
            and damage_type in view["disabledOptionIds"]
        )
        assert "Shaper Slam:" in engine.config_tooltip(boss["optionId"])["tooltip"]
        assert engine.save_xml() == selected

        engine.set_config({"presetBossSkills": "None"})
        assert (
            damage_type not in engine.get_config(include_view=True)["disabledOptionIds"]
        )


@pytest.mark.skipif(not _HAS_POE2, reason="PoE2 checkout required")
def test_shared_presence_var_uses_distinct_native_controls() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        rows = [
            option
            for option in engine.config_options(visibility=True)
            if option["var"] == "conditionEnemyExitedPresenceRecently"
        ]
        assert len(rows) == 2 and all(option["sharedVar"] for option in rows)
        by_gate = {option["visibility"]["ifEnemyCond"]: option for option in rows}
        entered = by_gate["EnteredPresenceRecently"]
        exited = by_gate["ExitedPresenceRecently"]
        assert entered["optionId"] != exited["optionId"]
        assert "entered" in engine.config_tooltip(entered["optionId"])["tooltip"]
        assert "exited" in engine.config_tooltip(exited["optionId"])["tooltip"]

        for active, inactive, verb in (
            (entered, exited, "entered"),
            (exited, entered, "exited"),
        ):
            engine.set_config(
                custom_mods=f"30% increased Damage against enemies that have {verb} your Presence Recently"
            )
            original = engine.save_xml()
            visible = engine.get_config(include_view=True)["visibleOptionIds"]
            assert active["optionId"] in visible and inactive["optionId"] not in visible
            assert engine.save_xml() == original


def test_config_view_uses_active_native_config_set_with_dynamic_custom_controls() -> (
    None
):
    with Engine(game="poe1", workers=1) as engine:
        engine.new_build()
        xml = ET.fromstring(engine.save_xml())
        config = xml.find("Config")
        assert config is not None
        config.set("activeConfigSet", "2")
        active = ET.SubElement(config, "ConfigSet", {"id": "2", "title": "^7Mapping"})
        ET.SubElement(
            active, "CustomModifierBlock", {"title": "Life"}
        ).text = "+5 to maximum Life"
        ET.SubElement(
            active, "CustomModifierBlock", {"title": "Other", "enabled": "false"}
        ).text = "+5 to Strength"
        ET.SubElement(active, "Input", {"name": "usePowerCharges", "boolean": "true"})
        engine.load_xml(ET.tostring(xml, encoding="unicode"))

        original = engine.save_xml()
        view = engine.get_config(include_view=True)
        assert view["activeSetId"] == "2" and view["activeSetTitle"] == "Mapping"
        assert view["customMods"] == "+5 to maximum Life"
        by_var = {option["var"]: option for option in engine.config_options()}
        assert by_var["overridePowerCharges"]["optionId"] in view["visibleOptionIds"]
        assert engine.save_xml() == original
