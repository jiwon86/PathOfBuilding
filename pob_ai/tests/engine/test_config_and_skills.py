"""config.* and skills.*: the scenario a build is evaluated in, and its gem links."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine, EngineCommandError


def test_options_describe_pobs_configuration_tab(engine: Engine) -> None:
    options = {option["var"]: option for option in engine.config_options()}
    assert len(options) > 300
    boss = options["enemyIsBoss"]
    assert boss["type"] == "list"
    assert boss["default"] == "Pinnacle"
    assert {choice["value"] for choice in boss["choices"]} >= {
        "None",
        "Boss",
        "Pinnacle",
        "Uber",
    }
    assert options["conditionEnemyShocked"]["type"] == "check"


def test_new_builds_face_pobs_default_enemy(engine: Engine) -> None:
    config = engine.get_config()
    assert config["values"]["enemyIsBoss"] == "Pinnacle"
    assert config["customMods"] == ""


def test_changed_config_leaves_out_what_a_new_build_starts_with(engine: Engine) -> None:
    config = engine.get_config()
    assert len(config["values"]) > 10 and config["changed"] == {}

    # A ticked box and another choice are changes. An unticked box, a count of zero and the
    # default choice say what leaving the option alone says.
    engine.set_config(
        {
            "usePowerCharges": True,
            "conditionEnemyShocked": False,
            "multiplierRage": 0,
            "enemyIsBoss": "Pinnacle",
            "bandit": "Alira",
        }
    )
    config = engine.get_config()
    assert config["changed"] == {"usePowerCharges": True, "bandit": "Alira"}
    assert config["values"]["multiplierRage"] == 0
    engine.set_config({"enemyIsBoss": "Boss", "usePowerCharges": None})
    assert engine.get_config()["changed"] == {"enemyIsBoss": "Boss", "bandit": "Alira"}


def test_enemy_setting_changes_the_calculation(witch: Engine) -> None:
    against_pinnacle = witch.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"]
    config = witch.set_config({"enemyIsBoss": "None"})
    assert config["values"]["enemyIsBoss"] == "None"
    against_trash = witch.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"]
    assert against_trash > against_pinnacle > 0
    # null restores PoB's default.
    assert (
        witch.set_config({"enemyIsBoss": None})["values"]["enemyIsBoss"] == "Pinnacle"
    )
    assert witch.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"] == against_pinnacle


def test_condition_toggle_is_applied(witch: Engine) -> None:
    base = witch.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"]
    witch.set_config({"conditionEnemyShocked": True, "conditionShockEffect": 50})
    assert witch.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"] > base


def test_invalid_config_is_rejected_as_a_whole(witch: Engine) -> None:
    before = witch.get_config()
    for values in (
        {"noSuchOption": True},
        {"enemyIsBoss": "Dragon"},
        {"conditionEnemyShocked": "yes"},
        {"enemyLevel": 83.5},
    ):
        with pytest.raises(EngineCommandError) as raised:
            witch.set_config({"enemyIsBoss": "None", **values})
        assert raised.value.code == "invalid_argument"
    assert witch.get_config() == before


def test_custom_modifiers_are_applied_and_must_parse(engine: Engine) -> None:
    life = engine.evaluate(["Life"])["stats"]["Life"]
    config = engine.set_config(custom_mods="+100 to maximum Life")
    assert config["customMods"] == "+100 to maximum Life"
    assert engine.evaluate(["Life"])["stats"]["Life"] == life + 100

    with pytest.raises(EngineCommandError) as raised:
        engine.set_config(
            custom_mods="+100 to maximum Life\nGrants the power of friendship"
        )
    assert raised.value.code == "unsupported_modifier"
    assert raised.value.details == {"lines": ["Grants the power of friendship"]}
    assert engine.evaluate(["Life"])["stats"]["Life"] == life + 100


def test_skill_links_are_resolved_and_used(witch: Engine) -> None:
    skills = witch.get_skills()
    assert skills["mainSocketGroup"] == 1
    group = skills["groups"][0]
    assert group["slot"] == "Body Armour"
    assert [gem["name"] for gem in group["gems"]] == [
        "Arc",
        "Spell Echo",
        "Controlled Destruction",
        "Added Lightning Damage",
    ]
    assert [gem["support"] for gem in group["gems"]] == [False, True, True, True]
    evaluation = witch.evaluate(["CombinedDPS"])
    assert evaluation["mainSkill"] == {
        "name": "Arc",
        "disabled": False,
        "minion": False,
        "permanentMinion": False,
    }
    assert evaluation["stats"]["CombinedDPS"] > 0


def test_support_gems_change_the_damage(witch: Engine) -> None:
    linked = witch.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"]
    witch.set_skills([{"gems": [{"name": "Arc"}]}])
    assert 0 < witch.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"] < linked


def test_gem_level_and_support_suffix_are_accepted(engine: Engine) -> None:
    skills = engine.set_skills(
        [
            {
                "gems": [
                    {"name": "arc", "level": 12, "quality": 20},
                    {"name": "Spell Echo Support"},
                ]
            }
        ]
    )
    gems = skills["groups"][0]["gems"]
    assert (gems[0]["name"], gems[0]["level"], gems[0]["quality"]) == ("Arc", 12, 20)
    assert (gems[1]["name"], gems[1]["support"]) == ("Spell Echo", True)


def test_main_socket_group_selects_the_main_skill(witch: Engine) -> None:
    groups = [{"gems": [{"name": "Arc"}]}, {"gems": [{"name": "Fireball"}]}]
    witch.set_skills(groups, main_socket_group=2)
    assert witch.evaluate(["CombinedDPS"])["mainSkill"]["name"] == "Fireball"
    with pytest.raises(EngineCommandError) as raised:
        witch.set_skills(groups, main_socket_group=3)
    assert raised.value.code == "invalid_argument"


def test_invalid_skill_setups_are_rejected_without_changes(witch: Engine) -> None:
    before = witch.get_skills()
    with pytest.raises(EngineCommandError) as raised:
        witch.set_skills([{"gems": [{"name": "Arc"}, {"name": "Arcane Nonsense"}]}])
    assert raised.value.code == "unknown_gem"
    assert "Arcane Nonsense" in raised.value.message
    with pytest.raises(EngineCommandError) as raised:
        witch.set_skills([{"slot": "Left Pocket", "gems": [{"name": "Arc"}]}])
    assert raised.value.code == "invalid_argument"
    with pytest.raises(EngineCommandError) as raised:
        witch.set_skills([{"gems": []}])
    assert raised.value.code == "invalid_argument"
    assert witch.get_skills() == before


def test_skills_granted_by_passives_read_the_same_before_and_after_a_reload(
    engine: Engine,
) -> None:
    # PoB adds a socket group for a skill a passive grants and completes its bookkeeping only on load.
    engine.set_class("Witch", "Elementalist")
    bastion = next(
        node
        for node in engine.nodes(allocated=False)
        if any("Primal Aegis" in line for line in node["stats"])
    )
    engine.allocate(bastion["id"])
    skills = engine.get_skills()
    (granted,) = skills["groups"]
    assert granted["source"] == f"Tree:{bastion['id']}"
    assert [gem["name"] for gem in granted["gems"]] == ["Primal Aegis"]
    assert granted["mainActiveSkill"] == 1

    engine.load_xml(engine.save_xml())
    assert engine.get_skills() == skills
