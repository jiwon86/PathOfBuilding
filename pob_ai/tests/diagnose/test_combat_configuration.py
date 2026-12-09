"""Configuration hints compare existing native combat effects without editing a build."""

from typing import Any

import pytest

from pob_ai.diagnose import combat_configuration_hints
from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.web.sin_advisor import advise

_HAS_POE2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()


def _start(engine: Engine, character: str, ascendancy: str, skill: str) -> None:
    engine.new_build()
    engine.set_level(90)
    engine.set_class(character, ascendancy)
    engine.set_skills([{"gems": [{"name": skill, "level": 1}]}])


def _hints_without_editing(engine: Engine) -> list[dict[str, Any]]:
    original = engine.save_xml()
    hints = combat_configuration_hints(engine)
    assert engine.save_xml() == original
    return hints


@pytest.mark.skipif(not _HAS_POE2, reason="PoB2 checkout required")
def test_surrounded_configuration_compares_an_applied_support_and_localizes_cards() -> (
    None
):
    with Engine(game="poe2", workers=1) as engine:
        _start(engine, "Ranger", "Deadeye", "Lightning Arrow")
        engine.equip("Weapon 1", raw="Rarity: NORMAL\nDualstring Bow")
        engine.set_config({"enemyDistance": 20})
        assert not any(
            check["var"] == "conditionSurrounded"
            for check in engine.config_condition_checks()
        )

        engine.set_skills(
            [{"gems": [{"name": "Lightning Arrow"}, {"name": "Defy II"}]}]
        )
        (hint,) = _hints_without_editing(engine)
        assert hint["kind"] == "surrounded"
        assert hint["test_config"] == {"conditionSurrounded": True}
        assert hint["surrounded"] == {
            "minimum_enemies": 5,
            "radius_metres": 3,
            "enemy_distance_metres": 2,
            "sources": ["Defy II"],
        }
        assert hint["damage_gain"] > 0

        original = engine.save_xml()
        for lang, prompt, title, threshold in (
            ("ko", "빌드 약점 진단해 줘", "포위 상태 전투 설정", "3m 이내에 적이 5명"),
            (
                "en",
                "Diagnose my build",
                "Surrounded combat setting",
                "5 or more enemies within 3 m",
            ),
        ):
            response = advise(engine, prompt, lang, "auto")
            card = next(
                row for row in response["recommendations"] if row["title"] == title
            )
            assert threshold in card["subtitle"] and "Defy II" in card["subtitle"]
            assert card["dpsDeltaPct"] == pytest.approx(100 * hint["damage_gain"])
            assert not card["canApply"] and card["applyPayload"] == {
                "type": "open_tab",
                "tab": "config",
            }
        assert engine.save_xml() == original

        metric = hint["damage_stat"]
        before = engine.evaluate([metric, "ManaCost"])["stats"]
        engine.set_config(hint["test_config"])
        after = engine.evaluate([metric, "ManaCost"])["stats"]
        assert hint["damage_gain"] == pytest.approx(after[metric] / before[metric] - 1)
        assert before["ManaCost"] == after["ManaCost"] > 0
        assert _hints_without_editing(engine) == []


@pytest.mark.skipif(not _HAS_POE2, reason="PoB2 checkout required")
def test_surrounded_configuration_respects_native_automatic_range() -> None:
    with Engine(game="poe2", workers=1) as engine:
        _start(engine, "Sorceress", "Stormweaver", "Spark")
        engine.equip("Body Armour", unique="Bramblejack", variant="Current")
        engine.set_config(
            {"enemyDistance": 50},
            custom_mods="Require 5 fewer enemies to be Surrounded\n100% increased Surrounded Area of Effect",
        )
        (hint,) = _hints_without_editing(engine)
        assert hint["kind"] == "surrounded"
        assert hint["surrounded"] == {
            "minimum_enemies": 1,
            "radius_metres": 4.2,
            "enemy_distance_metres": 5,
            "sources": ["Bramblejack"],
        }
        assert hint["damage_gain"] == 0
        assert hint["life_regen_delta"] > 0
        change = hint["utility_changes"]["LifeRegenRecovery"]
        assert hint["life_regen_delta"] == pytest.approx(
            change["after"] - change["before"]
        )
        response = advise(engine, "Diagnose my build", "en", "auto")
        card = next(
            row
            for row in response["recommendations"]
            if row["title"] == "Surrounded combat setting"
        )
        assert (
            f"Life regeneration {hint['life_regen_delta']:+.1f}/s" in card["subtitle"]
        )

        # The radius includes its boundary and PoB clamps the minimum to one.
        engine.set_config({"enemyDistance": 42})
        assert not engine.get_config()["values"].get("conditionSurrounded")
        assert not any(
            check["var"] == "conditionSurrounded"
            for check in engine.config_condition_checks()
        )
        assert _hints_without_editing(engine) == []


@pytest.mark.skipif(not _HAS_POE2, reason="PoB2 checkout required")
def test_surrounded_configuration_shows_threshold_only_changes() -> None:
    with Engine(game="poe2", workers=1) as engine:
        _start(engine, "Warrior", "Titan", "Spark")
        engine.set_config(
            custom_mods="40% increased Ailment and Stun Threshold while Surrounded"
        )
        (hint,) = _hints_without_editing(engine)
        assert hint["kind"] == "surrounded"
        assert hint["damage_gain"] == hint["ehp_gain"] == 0
        assert set(hint["utility_changes"]) == {"AilmentThreshold", "StunThreshold"}

        labels = {
            "AilmentThreshold": ("상태 이상 한계치", "Ailment threshold"),
            "StunThreshold": ("기절 한계치", "Stun threshold"),
        }
        base = engine.evaluate(list(labels))["stats"]
        for index, (lang, prompt, title) in enumerate(
            (
                ("ko", "빌드 약점 진단해 줘", "포위 상태 전투 설정"),
                ("en", "Diagnose my build", "Surrounded combat setting"),
            )
        ):
            response = advise(engine, prompt, lang, "auto")
            card = next(
                row for row in response["recommendations"] if row["title"] == title
            )
            for key, names in labels.items():
                assert f"{names[index]} {0.4 * base[key]:+.1f}" in card["subtitle"]
            assert card["dpsDeltaPct"] == card["ehpDeltaPct"] == 0

        engine.set_config(hint["test_config"])
        active = engine.evaluate(list(labels))["stats"]
        for key in labels:
            assert hint["utility_changes"][key] == {
                "before": base[key],
                "after": active[key],
            }
            assert active[key] == pytest.approx(1.4 * base[key])


@pytest.mark.skipif(not _HAS_POE2, reason="PoB2 checkout required")
def test_surrounded_configuration_preserves_native_utility_units() -> None:
    with Engine(game="poe2", workers=1) as engine:
        _start(engine, "Warrior", "Titan", "Lightning Arrow")
        engine.equip("Weapon 1", raw="Rarity: NORMAL\nDualstring Bow")
        engine.set_config(
            custom_mods=(
                "20% increased Movement Speed\n"
                "30% increased Movement Speed while Surrounded\n"
                "15% chance to Block Attack Damage while Surrounded\n"
                "25% chance to Block Spell Damage while Surrounded\n"
                "+100 to Deflection Rating while Surrounded\n"
                "+100 to Accuracy Rating while Surrounded"
            )
        )
        (hint,) = _hints_without_editing(engine)
        changes = hint["utility_changes"]
        assert changes["EffectiveMovementSpeedMod"] == {"before": 1.2, "after": 1.5}
        assert changes["BlockChance"] == {"before": 0, "after": 15}
        assert changes["SpellBlockChance"] == {"before": 0, "after": 40}
        assert changes["DeflectionRating"] == {"before": 0, "after": 100}

        response = advise(engine, "Diagnose my build", "en", "auto")
        card = next(
            row
            for row in response["recommendations"]
            if row["title"] == "Surrounded combat setting"
        )
        assert "Movement speed +25.0%" in card["subtitle"]
        assert "Attack block chance +15 pp" in card["subtitle"]
        assert "Spell block chance +40 pp" in card["subtitle"]
        assert "Deflection rating +100" in card["subtitle"]
        assert "Main hand accuracy rating +100" in card["subtitle"]


@pytest.mark.skipif(not _HAS_POE2, reason="PoB2 checkout required")
@pytest.mark.parametrize(
    ("character", "ascendancy", "node_name", "kind", "expected_config"),
    [
        (
            "Sorceress",
            "Stormweaver",
            "Heavy Snows",
            "chill_stacks",
            {"conditionEnemyChilled": True, "ChillStacks": 2},
        ),
        (
            "Ranger",
            "Deadeye",
            "Gathering Winds",
            "tailwind",
            {"multiplierTailwind": 1},
        ),
        (
            "Witch",
            "Lich",
            "Eldritch Empowerment",
            "eldritch_empowerment",
            {"eldritchEmpowermentSacrifice": True},
        ),
    ],
)
def test_poe2_configuration_hints_follow_native_passive_capabilities(
    character: str,
    ascendancy: str,
    node_name: str,
    kind: str,
    expected_config: dict[str, Any],
) -> None:
    with Engine(game="poe2", workers=1) as engine:
        _start(engine, character, ascendancy, "Spark")
        if kind == "eldritch_empowerment":
            engine.set_config(custom_mods="+150 to maximum Energy Shield")
        assert _hints_without_editing(engine) == []
        node = next(
            n
            for n in engine.nodes(ascendancy=ascendancy, types=["Notable"])
            if n["name"] == node_name
        )
        engine.allocate(node["id"])

        (hint,) = _hints_without_editing(engine)
        assert hint["kind"] == kind and hint["test_config"] == expected_config
        metric = hint["damage_stat"]
        base = engine.evaluate([metric])["stats"][metric]
        engine.set_config(expected_config)
        actual = engine.evaluate([metric, "CurrentChill"])["stats"]
        assert hint["damage_gain"] == pytest.approx(actual[metric] / base - 1)
        if kind == "chill_stacks":
            assert hint["current_chill"] == 0
            assert hint["compared_chill"] == actual["CurrentChill"] > 0
            engine.set_config({"ChillStacks": 1})
        assert kind not in {entry["kind"] for entry in _hints_without_editing(engine)}


@pytest.mark.skipif(not _HAS_POE2, reason="PoB2 checkout required")
def test_poe2_infusion_condition_requires_a_native_dependent_modifier() -> None:
    with Engine(game="poe2", workers=1) as engine:
        _start(engine, "Sorceress", "Stormweaver", "Spark")
        assert _hints_without_editing(engine) == []
        engine.set_config(
            custom_mods="30% increased Damage if you have consumed an elemental Infusion Recently"
        )
        (hint,) = _hints_without_editing(engine)
        assert hint["test_config"] == {"conditionInfusionConsumedRecently": True}
        assert hint["damage_gain"] > 0


@pytest.mark.skipif(not _HAS_POE2, reason="PoB2 checkout required")
def test_poe2_discovers_recent_shock_from_echoing_thunder() -> None:
    with Engine(game="poe2", workers=1) as engine:
        _start(engine, "Sorceress", "Stormweaver", "Spark")
        option = "conditionShockedEnemyRecently"
        assert option not in {
            check["var"] for check in engine.config_condition_checks()
        }
        echoing_thunder = next(
            node["id"]
            for node in engine.nodes(types=["Notable"])
            if node["name"] == "Echoing Thunder"
        )
        engine.allocate(echoing_thunder)
        check = next(x for x in engine.config_condition_checks() if x["var"] == option)
        assert check["conditions"] == ["ShockedEnemyRecently"]
        hint = next(
            x
            for x in _hints_without_editing(engine)
            if x["test_config"] == {option: True}
        )
        assert hint["damage_gain"] > 0
        baseline = engine.save_xml()
        for prompt, language, title in (
            ("빌드 약점 진단해 줘", "ko", "최근 적 감전 유발"),
            ("Diagnose weak defences", "en", "Shocked an enemy recently"),
        ):
            response = advise(engine, prompt, language, "auto")
            card = next(x for x in response["recommendations"] if x["title"] == title)
            assert card["dpsDeltaPct"] == pytest.approx(100 * hint["damage_gain"])
            assert not card["canApply"] and card["applyPayload"] == {
                "type": "open_tab",
                "tab": "config",
            }
        assert engine.save_xml() == baseline
        engine.set_config({option: True})
        assert option not in {
            check["var"] for check in engine.config_condition_checks()
        }


def test_poe1_discovers_a_recent_condition_supplied_by_equipment() -> None:
    with Engine(game="poe1", workers=1) as engine:
        _start(engine, "Witch", "Occultist", "Arc")
        option = "conditionCastMarkRecently"
        assert option not in {
            check["var"] for check in engine.config_condition_checks()
        }
        engine.equip(
            "Ring 1",
            raw=(
                "Rarity: Rare\nConditional Ring\nIron Ring\nImplicits: 0\n"
                "30% increased Damage if you've Cast a Mark Spell Recently"
            ),
        )
        check = next(x for x in engine.config_condition_checks() if x["var"] == option)
        assert check["conditions"] == ["CastMarkRecently"]
        hint = next(
            x
            for x in _hints_without_editing(engine)
            if x["test_config"] == {option: True}
        )
        assert hint["damage_gain"] > 0
        for prompt, language in (
            ("빌드 약점 진단해 줘", "ko"),
            ("Diagnose weak defences", "en"),
        ):
            response = advise(engine, prompt, language, "auto")
            card = next(
                x for x in response["recommendations"] if x["title"] == check["label"]
            )
            assert card["dpsDeltaPct"] == pytest.approx(100 * hint["damage_gain"])
            if language == "ko":
                assert "전투 설정" in card["subtitle"]
        engine.unequip("Ring 1")
        assert option not in {
            check["var"] for check in engine.config_condition_checks()
        }


def test_poe1_channelled_infusion_requires_the_applied_native_support() -> None:
    with Engine(game="poe1", workers=1) as engine:
        _start(engine, "Witch", "Occultist", "Incinerate")
        option = "infusedChannellingInfusion"
        assert not any(
            check["var"] == option for check in engine.config_condition_checks()
        )
        engine.set_skills(
            [
                {
                    "gems": [
                        {"name": "Incinerate", "level": 1},
                        {"name": "Infused Channelling", "level": 1},
                    ]
                }
            ]
        )
        hint = next(
            x
            for x in _hints_without_editing(engine)
            if x["test_config"] == {option: True}
        )
        assert hint["ehp_gain"] > 0
        engine.set_config({option: True})
        assert not any(
            check["var"] == option for check in engine.config_condition_checks()
        )


def test_poe1_conditional_buffs_are_measured_only_for_detected_sources() -> None:
    with Engine(game="poe1", workers=1) as engine:
        _start(engine, "Witch", "Occultist", "Incinerate")
        assert _hints_without_editing(engine) == []
        engine.set_config(
            custom_mods=(
                "Soul Eater\nGain Elusive on Critical Strike\n"
                "30% increased Damage if you have killed Recently\n"
                "Gain Spirit Infusion every second while Channelling a Spell"
            )
        )
        hints = {hint["kind"]: hint for hint in _hints_without_editing(engine)}
        assert hints["soul_eater"]["damage_gain"] > 0
        assert hints["elusive"]["ehp_gain"] > 0
        assert hints["spirit_infusion"]["damage_gain"] > 0
        assert hints["conditional_effect"]["test_config"] == {
            "conditionKilledRecently": True
        }
        engine.set_config({"multiplierSoulEater": 2, "buffElusive": True})
        remaining = {hint["kind"] for hint in _hints_without_editing(engine)}
        assert remaining == {"spirit_infusion", "conditional_effect"}


def test_poe1_fortification_hint_requires_applied_fortify_support() -> None:
    with Engine(game="poe1", workers=1) as engine:
        _start(engine, "Duelist", "Champion", "Cleave")
        engine.equip("Weapon 1", raw="Rarity: NORMAL\nRusted Hatchet")
        assert _hints_without_editing(engine) == []
        engine.set_skills([{"gems": [{"name": "Cleave"}, {"name": "Fortify"}]}])
        (hint,) = _hints_without_editing(engine)
        assert hint["kind"] == "fortification"
        assert (hint["current_stacks"], hint["compared_stacks"]) == (0, 1)
        assert hint["ehp_gain"] > 0
        engine.set_config(hint["test_config"])
        assert _hints_without_editing(engine) == []
