"""Explore the game before choosing a character, using PoB's actual catalogues."""

from pob_ai.agent import Toolbox


def test_follow_both_directions_and_browse_blind_spots_without_a_seed(
    toolbox: Toolbox,
) -> None:
    topic = {"query": "stat:Str", "kind": "unique", "limit": 2}
    inputs = toolbox.call("find_interactions", {**topic, "role": "input"})
    outputs = toolbox.call("find_interactions", {**topic, "role": "output"})
    assert all(
        any(i["key"] == "stat:Str" for e in r["effects"] for i in e["inputs"])
        for r in inputs["evidence"]
    )
    assert all(
        any(e["stat"] == "stat:Str" for e in r["effects"]) for r in outputs["evidence"]
    )
    assert len(inputs["evidence"]) == len(outputs["evidence"]) == 2
    unknown = toolbox.call("find_interactions", {"parse": "unmodelled", "limit": 2})
    assert unknown["total"] == toolbox.call("find_interactions")["unmodelledLines"]
    assert all(r["line"] and not r["effects"] for r in unknown["evidence"])


def test_follow_a_native_skill_type_across_gem_support_and_passive(
    toolbox: Toolbox,
) -> None:
    arc = toolbox.call(
        "find_interactions", {"query": "Arc", "kind": "skill", "limit": 1}
    )["evidence"][0]
    assert arc["name"] == "Arc" and "Spell" in arc["skillTypes"]
    spell_totem = toolbox.call(
        "find_interactions", {"query": "Spell Totem", "kind": "support", "limit": 1}
    )["evidence"][0]
    assert spell_totem["requiresTypes"] == ["Spell", "Totemable", "AND"]
    assert "InbuiltTrigger" in spell_totem["excludesTypes"]
    users = toolbox.call(
        "find_interactions", {"query": "skillType:Spell", "kind": "passive"}
    )
    assert any(
        i["key"] == "skillType:Spell" and i["via"] == "SkillType"
        for r in users["evidence"]
        for effect in r["effects"]
        for i in effect["inputs"]
    )


def test_condition_leads_to_configuration_without_counting_it_as_a_source_of_that_buff(
    toolbox: Toolbox,
) -> None:
    found = toolbox.call(
        "find_interactions", {"query": "condition:FullMana", "kind": "config"}
    )
    option = next(r for r in found["evidence"] if r["name"] == "conditionFullMana")
    assert option["parse"] == "configuration" and option["effects"] == []
    assert option["visibility"]["ifCond"] == "FullMana"


def test_overview_leads_to_topics_and_their_game_evidence(toolbox: Toolbox) -> None:
    overview = toolbox.call("find_interactions")
    assert overview["mode"] == "overview" and overview["treeVersion"].startswith("3_")
    assert all(
        overview["sources"][k]
        for k in ("skill", "support", "unique", "passive", "ascendancy", "mastery")
    )
    families = {f["id"]: f for f in overview["families"]}
    assert {
        "defence",
        "offence",
        "resources",
        "skills",
        "conditions",
        "scaling",
    } <= families.keys()
    assert all(
        f["topics"] and f["total"] >= len(f["topics"]) for f in families.values()
    )
    routes = overview["connections"]
    assert len({(r["fromFamily"], r["toFamily"]) for r in routes}) > 2
    assert all(
        r["fromFamily"] != r["toFamily"]
        and r["example"]["line"]
        and r["example"]["kind"] != "config"
        for r in routes
    )
    first = toolbox.call("find_interactions", {"family": "defence", "limit": 1})
    second = toolbox.call(
        "find_interactions",
        {"family": "defence", "limit": 1, "offset": first["nextOffset"]},
    )
    assert first["total"] == second["total"] > 1
    topic = first["topics"][0]["key"]
    assert topic != second["topics"][0]["key"]
    detail = toolbox.call("find_interactions", {"query": topic, "limit": 2})
    assert 0 < len(detail["evidence"]) <= 2
    assert all(row["line"] and row["name"] for row in detail["evidence"])


def test_stat_dependency_connects_an_attribute_to_a_defence(toolbox: Toolbox) -> None:
    item = toolbox.call(
        "find_interactions", {"query": "Shaper's Touch", "kind": "unique"}
    )
    row = next(
        row
        for row in item["evidence"]
        if row["selected"] and "Energy Shield per 10 Strength" in row["line"]
    )
    effect = next(
        effect for effect in row["effects"] if effect["stat"] == "stat:EnergyShield"
    )
    assert any(
        i["key"] == "stat:Str" and i["via"] == "PerStat" for i in effect["inputs"]
    )
    assert {"stat:Str", "stat:EnergyShield"} <= {t["key"] for t in item["related"]}
    attr = toolbox.call(
        "find_interactions", {"query": "stat:Str", "kind": "unique", "limit": 2}
    )
    assert attr["total"] > 2


def test_skill_tags_variants_and_unparsed_text_keep_their_provenance(
    toolbox: Toolbox,
) -> None:
    gem = toolbox.call("find_interactions", {"query": "Spell Totem", "kind": "support"})
    assert any(
        r["name"] == "Spell Totem" and "totem" in r["tags"] for r in gem["evidence"]
    )
    claw = toolbox.call(
        "find_interactions",
        {"query": "The Covetous Dark random shrine", "kind": "unique"},
    )
    assert any(
        "Incarnation of Dread: Random Shrine" in r["variants"]
        and "non-blinded" in r["line"].lower()
        and not r["selected"]
        for r in claw["evidence"]
    )
    gull = toolbox.call(
        "find_interactions", {"query": "The Gull duration shrine", "kind": "unique"}
    )
    assert any(
        r["parse"] == "unmodelled" and not r["effects"] for r in gull["evidence"]
    )
    missing = toolbox.call("find_interactions", {"query": "unfindable-nonsense-xyzzy"})
    assert (
        missing["total"] == 0 and missing["evidence"] == [] and not missing["related"]
    )
