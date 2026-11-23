"""A finished character on the latest tree: everything a real build has, through the bridge at once."""

from __future__ import annotations

from pob_ai.engine import Engine

from ..complete_build import TIMELESS_JEWEL, UNIQUES, CompleteBuild
from ..helpers import (
    LARGE_CLUSTER_NOTABLES,
    MEDIUM_CLUSTER_NOTABLES,
    allocated_ids,
    assert_same_character,
    character_state,
    cluster_passives,
    mastery_choices,
)


def test_character_is_built_on_the_latest_tree_with_every_kind_of_part(
    veteran: Engine, complete_build: CompleteBuild
) -> None:
    summary = complete_build.state["summary"]
    assert summary["treeVersion"] == veteran.info["latestTreeVersion"]
    assert (summary["className"], summary["ascendClassName"], summary["level"]) == (
        "Witch",
        "Elementalist",
        95,
    )
    points = summary["points"]
    assert 85 <= points["used"] <= 110
    assert (points["ascendancyUsed"], points["jewelSockets"]) == (8, 4)
    assert len(complete_build.state["masteries"]) == 4

    taken = {node["name"] for node in cluster_passives(veteran) if node["allocated"]}
    assert taken >= set(LARGE_CLUSTER_NOTABLES) | set(MEDIUM_CLUSTER_NOTABLES)

    slots = {slot["name"]: slot for slot in veteran.item_slots()}
    assert {name: slots[name]["item"]["title"] for name in UNIQUES} == UNIQUES
    jewels = {
        slot["nodeId"]: slot["item"]["baseName"]
        for slot in slots.values()
        if slot["kind"] == "jewel" and "item" in slot and slot["active"]
    }
    assert jewels[complete_build.large_socket] == "Large Cluster Jewel"
    assert jewels[complete_build.medium_socket] == "Medium Cluster Jewel"
    assert (
        slots[f"Jewel {complete_build.timeless_socket}"]["item"]["title"]
        == TIMELESS_JEWEL
    )
    assert [slots[f"Flask {n}"]["flaskActive"] for n in range(1, 6)] == [
        True,
        False,
        True,
        False,
        False,
    ]

    evaluation = veteran.evaluate()
    assert evaluation["mainSkill"] == {
        "name": "Arc",
        "disabled": False,
        "minion": False,
        "permanentMinion": False,
    }
    assert evaluation["stats"]["CombinedDPS"] > 0 and evaluation["stats"]["Life"] > 0
    # Uniques with lines PoB cannot model are part of the character and are reported as such.
    assert veteran.diagnostics()["unsupported"]["items"]


def test_saved_xml_reproduces_the_built_character_exactly(
    veteran: Engine, complete_build: CompleteBuild
) -> None:
    # `veteran` was loaded from XML; the reference state was read from the character as it was built.
    assert len(complete_build.state["stats"]) > 500
    assert_same_character(complete_build.state, character_state(veteran))


def test_share_code_reproduces_the_built_character_exactly(
    veteran: Engine, complete_build: CompleteBuild
) -> None:
    code = veteran.export_code()
    veteran.new_build()
    veteran.import_code(code)
    assert_same_character(complete_build.state, character_state(veteran))


def test_reloaded_character_saves_to_the_same_xml(veteran: Engine) -> None:
    # The first save of a freshly built character spells some defaults differently; from then on it is stable.
    saved = veteran.save_xml()
    veteran.new_build()
    veteran.load_xml(saved)
    assert veteran.save_xml() == saved


def test_setting_the_tree_it_already_has_changes_nothing(
    veteran: Engine, complete_build: CompleteBuild
) -> None:
    nodes = allocated_ids(veteran)
    assert nodes == complete_build.state["nodes"]
    result = veteran.set_tree(nodes, mastery_effects=mastery_choices(veteran))
    assert result["points"] == complete_build.state["summary"]["points"]
    assert_same_character(complete_build.state, character_state(veteran))


def test_whole_tree_can_be_applied_in_one_call_to_a_character_without_it(
    veteran: Engine, complete_build: CompleteBuild
) -> None:
    # Cluster jewel passives do not exist until their sockets are allocated; one call has to cope.
    nodes = allocated_ids(veteran)
    masteries = mastery_choices(veteran)
    veteran.set_tree([])
    assert allocated_ids(veteran) == [] and cluster_passives(veteran) == []

    veteran.set_tree(nodes, mastery_effects=masteries)
    assert_same_character(complete_build.state, character_state(veteran))
