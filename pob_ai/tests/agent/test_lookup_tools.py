"""The lookup tools: what a model can find out about the game before it decides."""

from __future__ import annotations

import re

import pytest

from pob_ai.agent import INSTRUCTIONS, Toolbox, ToolError

from .test_toolbox import DESCRIPTION_LIMIT


def test_every_tool_is_described_and_takes_only_what_its_schema_names(
    toolbox: Toolbox,
) -> None:
    names = [tool.name for tool in toolbox.tools]
    assert len(names) == len(set(names)) >= 20
    for tool in toolbox.tools:
        assert 30 < len(tool.description) <= DESCRIPTION_LIMIT, tool.name
        assert tool.input_schema["type"] == "object", tool.name
        assert tool.input_schema["additionalProperties"] is False, tool.name
    # The instructions only name tools and arguments that exist.
    arguments = {
        name for tool in toolbox.tools for name in tool.input_schema["properties"]
    }
    mentioned = set(re.findall(r"\b[a-z]+_[a-z_]+\b", INSTRUCTIONS))
    assert mentioned & set(names) and mentioned & arguments
    assert mentioned <= set(names) | arguments, mentioned - set(names) - arguments


def test_classes_come_with_ascendancies_bloodlines_and_versions(
    toolbox: Toolbox,
) -> None:
    listed = toolbox.call("list_classes")
    classes = {entry["name"]: entry["ascendancies"] for entry in listed["classes"]}
    assert len(classes) == 7 and "Elementalist" in classes["Witch"]
    assert "Chaos Bloodline" in listed["bloodlines"]
    assert listed["treeVersion"].startswith("3_") and listed["pobVersion"]


def test_ascendancy_is_described_by_its_passives(toolbox: Toolbox) -> None:
    described = toolbox.call("describe_ascendancy", {"ascendancy": "elementalist"})
    assert described["ascendancy"] == "Elementalist"
    passives = {passive["name"]: passive for passive in described["passives"]}
    assert "Primal Aegis" in " ".join(passives["Bastion of Elements"]["stats"])
    assert {passive["type"] for passive in passives.values()} == {"Notable", "Normal"}
    assert all(passive["ascendancy"] == "Elementalist" for passive in passives.values())

    # Bloodlines are found by the name the game shows.
    bloodline = toolbox.call("describe_ascendancy", {"ascendancy": "Chaos Bloodline"})
    assert bloodline["passives"]
    with pytest.raises(ToolError) as raised:
        toolbox.call("describe_ascendancy", {"ascendancy": "Wizard"})
    assert "Elementalist" in str(raised.value)


def test_gems_are_found_by_name_text_tags_and_kind(toolbox: Toolbox) -> None:
    arcs = toolbox.call("find_gems", {"query": "arc", "kind": "skill"})
    assert arcs["gems"][0]["name"] == "Arc"
    assert arcs["gems"][0]["kind"] == "skill" and "lightning" in arcs["gems"][0]["tags"]
    assert "chains" in arcs["gems"][0]["description"]
    assert arcs["total"] >= len(arcs["gems"])

    chaining = toolbox.call(
        "find_gems", {"tags": ["lightning", "chaining"], "limit": 50}
    )
    assert "Arc" in [gem["name"] for gem in chaining["gems"]]
    assert all(
        {"lightning", "chaining"} <= set(gem["tags"]) for gem in chaining["gems"]
    )

    supports = toolbox.call(
        "find_gems", {"query": "totem", "kind": "support", "limit": 50}
    )
    by_name = {gem["name"]: gem for gem in supports["gems"]}
    assert all(gem["kind"] == "support" for gem in supports["gems"])
    # Supports that decide what kind of build it is are marked.
    assert by_name["Spell Totem"]["changesHowSkillIsUsed"] is True
    plain = toolbox.call("find_gems", {"query": "lightning penetration"})["gems"][0]
    assert "changesHowSkillIsUsed" not in plain
    assert toolbox.call("find_gems", {"query": "no such gem anywhere"}) == {
        "total": 0,
        "gems": [],
    }


def test_uniques_are_found_by_title_text_and_type(toolbox: Toolbox) -> None:
    found = toolbox.call("find_uniques", {"query": "headhunter"})
    belt = found["uniques"][0]
    assert (belt["title"], belt["base"], belt["type"]) == (
        "Headhunter",
        "Leather Belt",
        "Belt",
    )
    assert belt["levelReq"] == 40
    assert "+(40-55) to Strength" in belt["lines"]
    # Lines PoB leaves out of its numbers are named.
    assert any("gain its Modifiers" in line for line in belt["unmodelled"])

    rings = toolbox.call(
        "find_uniques", {"query": "mana regeneration", "item_type": "Ring", "limit": 50}
    )
    assert rings["total"] == len(rings["uniques"]) > 0
    for ring in rings["uniques"]:
        assert ring["type"] == "Ring"
        assert "mana regeneration" in " ".join(ring["lines"]).lower()
    with pytest.raises(ToolError) as raised:
        toolbox.call("find_uniques", {"item_type": "Hat"})
    assert "Helmet" in str(raised.value)


def test_passives_are_found_by_name_and_stat_text(toolbox: Toolbox) -> None:
    found = toolbox.call("find_passives", {"query": "elemental overload"})
    (keystone,) = found["passives"]
    assert (keystone["name"], keystone["type"]) == ("Elemental Overload", "Keystone")
    assert any("more Elemental Damage" in line for line in keystone["stats"])

    by_text = toolbox.call("find_passives", {"query": "maximum life", "limit": 50})
    assert by_text["total"] > 10
    assert {passive["type"] for passive in by_text["passives"]} <= {
        "Keystone",
        "Notable",
    }

    masteries = toolbox.call(
        "find_passives", {"query": "life mastery", "types": ["Mastery"], "limit": 3}
    )
    mastery = masteries["passives"][0]
    assert mastery["type"] == "Mastery" and len(mastery["effects"]) > 1
    assert all(
        isinstance(effect["id"], int) and effect["stats"]
        for effect in mastery["effects"]
    )


def test_config_options_are_found_by_what_they_ask(toolbox: Toolbox) -> None:
    found = toolbox.call("find_config_options", {"query": "enemy shocked"})
    options = {option["var"]: option for option in found["options"]}
    assert options["conditionEnemyShocked"]["type"] == "check"
    boss = toolbox.call("find_config_options", {"query": "enemyIsBoss"})["options"][0]
    assert boss["choices"] == ["None", "Boss", "Pinnacle", "Uber"]
    assert boss["default"] == "Pinnacle"
