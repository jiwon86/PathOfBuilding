"""PoE 2 quest boons in the native configuration, calculation and save file."""

from pob_ai.engine import Engine

BOONS = {
    "questPoe2VoranasBoon": ["+5% to all Elemental Resistances"],
    "questPoe2UhtredsBoon": ["+10 to Spirit"],
    "questPoe2MedvedsBoon": ["5% increased maximum Life", "5% increased maximum Mana"],
}
STATS = [
    "FireResist",
    "ColdResist",
    "LightningResist",
    "ChaosResist",
    "Spirit",
    "Life",
    "Mana",
]


def test_boons_are_optional_quest_rewards(poe2_engine: Engine) -> None:
    options = {row["var"]: row for row in poe2_engine.config_options()}
    view = poe2_engine.get_config(include_view=True)
    for key, lines in BOONS.items():
        option = options[key]
        assert option["section"] == "Quest Rewards"
        assert option["type"] == "check" and option["default"] is False
        assert option["tooltip"].splitlines() == lines
        assert option["optionId"] in view["visibleOptionIds"]
        assert view["values"][key] is False and key not in view["changed"]


def test_boons_are_measured_independently_and_saved_together(
    poe2_engine: Engine,
) -> None:
    engine = poe2_engine
    engine.set_level(90)
    baseline = engine.evaluate(STATS)["stats"]
    for key, lines in BOONS.items():
        # Existing quest rewards already increase life and mana. Let PoB stack and
        # round the new increases using the equivalent native modifier lines.
        boon, reference = engine.what_if(
            [{"config": {key: True}}, {"extraMods": lines}], STATS
        )["results"]
        assert boon["stats"] == reference["stats"] != baseline
    assert engine.evaluate(STATS)["stats"] == baseline

    enabled = dict.fromkeys(BOONS, True)
    engine.set_config(enabled)
    combined = engine.evaluate(STATS)["stats"]
    for stat in ("FireResist", "ColdResist", "LightningResist"):
        assert combined[stat] == baseline[stat] + 5
    assert combined["ChaosResist"] == baseline["ChaosResist"]
    assert combined["Spirit"] == baseline["Spirit"] + 10
    assert combined["Life"] > baseline["Life"] and combined["Mana"] > baseline["Mana"]

    engine.load_xml(engine.save_xml())
    assert engine.get_config()["changed"] == enabled
    assert engine.evaluate(STATS)["stats"] == combined
    engine.set_config(dict.fromkeys(BOONS, False))
    assert engine.evaluate(STATS)["stats"] == baseline
    assert engine.get_config()["changed"] == {}


def test_poe1_has_no_boons(engine: Engine) -> None:
    assert BOONS.keys().isdisjoint(row["var"] for row in engine.config_options())
