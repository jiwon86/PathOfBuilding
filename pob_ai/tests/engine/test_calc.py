"""calc.*: reading the calculation and asking what-if questions."""

from __future__ import annotations

from typing import Any
from xml.etree import ElementTree

import pytest

from pob_ai.engine import Engine, EngineCommandError

from .. import real_characters
from ..helpers import COMPARED_STATS as COMPARED
from ..helpers import LIFE_RING, nearest, neighbour, sockets


def test_extra_mods_match_real_config_and_preserve_each_case(witch: Engine) -> None:
    existing = "+100 to maximum Life"
    extra = ["+250 to maximum Life", "20% more Damage"]
    stats = ["Life", "CombinedDPS"]
    witch.set_config(custom_mods=existing)
    root = ElementTree.fromstring(witch.save_xml())
    group = root.find(".//ConfigSet")
    assert group is not None
    ElementTree.SubElement(
        group, "CustomModifierBlock", title="Unused", enabled="false"
    ).text = "+400 to maximum Life"
    witch.load_xml(ElementTree.tostring(root, encoding="unicode"))

    def saved_groups() -> list[tuple[str | None, str | None, str]]:
        return [
            (g.get("title"), g.get("enabled"), (g.text or "").strip())
            for g in ElementTree.fromstring(witch.save_xml()).findall(
                ".//CustomModifierBlock"
            )
        ]

    groups = saved_groups()
    assert ("Unused", "false", "+400 to maximum Life") in groups
    config = witch.get_config()
    before = witch.evaluate(stats)["stats"]
    predicted = witch.what_if(
        [{"extraMods": extra}, {"extraMods": extra, "customMods": False}, {}],
        stats=stats,
    )
    assert witch.get_config() == config
    assert saved_groups() == groups
    assert witch.evaluate(stats)["stats"] == predicted["base"]["stats"] == before
    assert predicted["results"][2]["stats"] == before
    for result, lines in zip(predicted["results"], ([existing, *extra], extra)):
        witch.set_config(custom_mods="\n".join(lines))
        assert result["stats"] == witch.evaluate(stats)["stats"]
        assert result["stats"]["CombinedDPS"] > before["CombinedDPS"]


@pytest.mark.parametrize(
    ("bad", "code"),
    [
        (["  "], "unsupported_modifier"),
        (["no such PoB modifier"], "unsupported_modifier"),
        (["20% more Damage\n+100 to maximum Life"], "unsupported_modifier"),
        (None, "invalid_argument"),
        ([2], "invalid_argument"),
        ({}, "invalid_argument"),
        ("20% more Damage", "invalid_argument"),
    ],
)
def test_invalid_extra_mods_leave_the_build_intact(
    witch: Engine, bad: Any, code: str
) -> None:
    before = witch.get_config()
    with pytest.raises(EngineCommandError) as caught:
        witch.what_if([{"extraMods": ["20% more Damage"]}, {"extraMods": bad}])
    assert caught.value.code == code and witch.get_config() == before


def test_per_case_status_keeps_schema_and_other_engine_errors_batch_wide(
    engine: Engine,
) -> None:
    for params, code in (
        ({"cases": {}}, "invalid_argument"),
        ({"cases": [{}, []]}, "invalid_argument"),
        ({"cases": [{}], "stats": {}}, "invalid_argument"),
        ({"cases": [{}], "fullDps": "yes"}, "invalid_argument"),
        (
            {"cases": [{}, {"extraMods": ["no such PoB modifier"]}]},
            "unsupported_modifier",
        ),
    ):
        with pytest.raises(EngineCommandError) as caught:
            engine.call("calc.what_if", perCaseStatus=True, **params)
        assert caught.value.code == code
    empty_object: Any = {}
    with pytest.raises(EngineCommandError, match="must be an array"):
        engine.what_if(empty_object, per_case_status=True)
    assert engine.what_if([], stats=["Life"], per_case_status=True) == {
        "base": {"stats": engine.evaluate(["Life"])["stats"]},
        "results": [],
    }


def test_default_stats_are_pobs_sidebar(witch: Engine) -> None:
    evaluation = witch.evaluate()
    stats = evaluation["stats"]
    for name in (
        "Life",
        "Mana",
        "Str",
        "Dex",
        "Int",
        "FireResist",
        "ColdResist",
        "LightningResist",
        "ChaosResist",
        "CombinedDPS",
        "TotalEHP",
    ):
        assert isinstance(stats[name], (int, float)), name
    assert stats["CombinedDPS"] > 0 and stats["Life"] > 0
    assert evaluation["mainSkill"]["name"] == "Arc"
    assert isinstance(evaluation["warnings"], list)
    assert "minionStats" not in evaluation


def test_stats_can_be_named_or_all(witch: Engine) -> None:
    assert set(witch.evaluate(["Life", "NoSuchStat"])["stats"]) == {"Life"}
    everything = witch.evaluate("all")["stats"]
    assert len(everything) > 300
    assert everything["Life"] == witch.evaluate(["Life"])["stats"]["Life"]
    with pytest.raises(EngineCommandError) as raised:
        witch.evaluate("some")
    assert raised.value.code == "invalid_argument"


def test_repo_spec_assertion_holds_through_the_bridge(engine: Engine) -> None:
    # Same setup and expectation as spec/System/TestAttacks_spec.lua, "creates an item and has the correct crit chance".
    assert engine.evaluate(["CritChance"])["stats"]["CritChance"] == 0
    engine.equip(
        "Weapon 1",
        raw="New Item\nMaraketh Bow\nCrafted: true\nPrefix: None\nPrefix: None\nPrefix: None\nSuffix: None\nSuffix: None\nSuffix: None\n"
        "Quality: 20\nSockets: G-G-G-G-G-G\nLevelReq: 71\nImplicits: 1\n{tags:speed}10% increased Movement Speed",
    )
    stats = engine.evaluate(["CritChance", "HitChance"])["stats"]
    assert stats["CritChance"] == pytest.approx(
        5.5 * stats["HitChance"] / 100, rel=1e-12
    )


def test_what_if_node_matches_the_real_allocation_and_changes_nothing(
    witch: Engine,
) -> None:
    node = neighbour(witch)
    before = witch.evaluate(COMPARED)["stats"]
    answer = witch.what_if([{"addNodes": [node["id"]]}], stats=COMPARED)
    assert answer["base"]["stats"] == before
    predicted = answer["results"][0]["stats"]
    assert predicted != before
    assert witch.evaluate(COMPARED)["stats"] == before
    assert witch.summary()["points"]["used"] == 0

    witch.allocate(node["id"])
    assert witch.evaluate(COMPARED)["stats"] == predicted


def test_what_if_with_path_matches_allocating_the_path(witch: Engine) -> None:
    notable = nearest(witch, "Notable", min_dist=3)
    alone, with_path = witch.what_if(
        [
            {"addNodes": [notable["id"]]},
            {"addNodes": [notable["id"]], "includePath": True},
        ],
        stats=COMPARED,
    )["results"]
    witch.allocate(notable["id"])
    assert witch.evaluate(COMPARED)["stats"] == with_path["stats"]
    assert alone["stats"] != with_path["stats"]


def test_what_if_removing_nodes(witch: Engine) -> None:
    before = witch.evaluate(COMPARED)["stats"]
    notable = nearest(witch, "Notable", min_dist=2)
    path = witch.allocate(notable["id"])["allocated"]
    answer = witch.what_if(
        [{"removeNodes": [path[0]], "includeDependents": True}], stats=COMPARED
    )
    assert answer["results"][0]["stats"] == before
    assert witch.summary()["points"]["used"] == len(path)


def test_what_if_item_matches_really_equipping_it(witch: Engine) -> None:
    witch.equip("Body Armour", unique="Tabula Rasa")
    cases = [
        {"item": {"slot": "Body Armour", "unique": "Kaom's Heart"}},
        {"item": {"slot": "Ring 1", "raw": LIFE_RING}},
    ]
    answer = witch.what_if(cases, stats=COMPARED)
    assert witch.get_item("Body Armour")["item"]["title"] == "Tabula Rasa"
    assert "item" not in witch.get_item("Ring 1")
    assert answer["results"][1]["stats"]["Life"] == answer["base"]["stats"]["Life"] + 50

    witch.equip("Body Armour", unique="Kaom's Heart")
    assert witch.evaluate(COMPARED)["stats"] == answer["results"][0]["stats"]


def test_what_if_combines_nodes_and_items(witch: Engine) -> None:
    node = min(
        (
            node
            for node in witch.nodes(allocated=False)
            if node["stats"] == ["+10 to Intelligence"] and "pathDist" in node
        ),
        key=lambda node: (node["pathDist"], node["id"]),
    )
    base = witch.evaluate(["Int", "Life"])["stats"]
    combined = witch.what_if(
        [{"addNodes": [node["id"]], "item": {"slot": "Ring 1", "raw": LIFE_RING}}],
        stats=["Int", "Life"],
    )["results"][0]["stats"]
    # Intelligence grants mana, not life, so the two changes show up independently.
    assert combined == {"Int": base["Int"] + 10, "Life": base["Life"] + 50}


def test_what_if_mastery_needs_its_effect(witch: Engine) -> None:
    mastery = min(
        (
            node
            for node in witch.nodes(allocated=False, types=["Mastery"])
            if "pathDist" in node
        ),
        key=lambda node: (node["pathDist"], node["id"]),
    )
    with pytest.raises(EngineCommandError) as raised:
        witch.what_if([{"addNodes": [mastery["id"]], "includePath": True}])
    assert raised.value.code == "invalid_argument"
    effect = mastery["effects"][0]["id"]
    predicted = witch.what_if(
        [
            {
                "addNodes": [mastery["id"]],
                "includePath": True,
                "masteryEffects": {str(mastery["id"]): effect},
            }
        ],
        stats=COMPARED,
    )["results"][0]["stats"]
    witch.allocate(mastery["id"], mastery_effect=effect)
    assert witch.evaluate(COMPARED)["stats"] == predicted


def test_invalid_what_if_cases_are_rejected(witch: Engine) -> None:
    node = neighbour(witch)
    witch.allocate(node["id"])
    invalid: list[dict[str, Any]] = [
        {"addNodes": [node["id"]]},
        {"addNodes": [7]},
        {"removeNodes": [neighbour(witch)["id"]]},
        {"item": {"slot": "Helmet", "raw": LIFE_RING}},
        {"item": {"slot": "Ring 1", "raw": "Rarity: RARE\nNope\nNot A Real Base"}},
    ]
    for case in invalid:
        with pytest.raises(EngineCommandError) as raised:
            witch.what_if([{"addNodes": []}, case])
        assert raised.value.code in (
            "invalid_argument",
            "invalid_slot",
            "invalid_item",
        ), case
    assert witch.what_if([])["results"] == []


def test_full_dps_is_only_computed_on_request(witch: Engine) -> None:
    witch.set_skills([{"includeInFullDPS": True, "gems": [{"name": "Arc"}]}])
    node = neighbour(witch)
    case = [{"addNodes": [node["id"]]}]
    fast = witch.what_if(case, stats=["FullDPS", "CombinedDPS"])
    full = witch.what_if(case, stats=["FullDPS", "CombinedDPS"], full_dps=True)
    assert "FullDPS" not in fast["results"][0]["stats"]
    assert full["results"][0]["stats"]["FullDPS"] > 0
    assert (
        fast["results"][0]["stats"]["CombinedDPS"]
        == full["results"][0]["stats"]["CombinedDPS"]
    )


def test_diagnostics_report_what_pob_flags(engine: Engine) -> None:
    engine.set_class("Witch")
    engine.set_skills([{"gems": [{"name": "Arc"}]}])
    diagnostics = engine.diagnostics()
    # A level 1 character cannot meet the attribute requirement of a level 20 gem.
    assert any("requirement" in warning for warning in diagnostics["warnings"])
    assert diagnostics["mainSkill"] == {
        "name": "Arc",
        "disabled": False,
        "minion": False,
        "permanentMinion": False,
    }
    assert diagnostics["points"]["used"] == 0
    assert diagnostics["unsupported"] == {"items": [], "passives": [], "gems": []}


def test_diagnostics_list_unmodelled_passives(engine: Engine) -> None:
    engine.set_class("Witch")
    unsupported = min(
        (
            node
            for node in engine.nodes(allocated=False)
            if node["unsupported"]
            and "ascendancy" not in node
            and "pathDist" in node
            and node["type"] != "Mastery"
        ),
        key=lambda node: (node["pathDist"], node["id"]),
    )
    engine.allocate(unsupported["id"])
    reported = engine.diagnostics()["unsupported"]["passives"]
    assert [entry["id"] for entry in reported] == [unsupported["id"]]
    assert reported[0]["lines"] and all(
        line in unsupported["stats"] for line in reported[0]["lines"]
    )


def test_what_if_with_path_takes_what_allocating_takes_under_intuitive_leap(
    witch: Engine,
) -> None:
    socket = sockets(witch, "none")[0]["id"]
    witch.allocate(socket)
    distance = {
        node["id"]: node["pathDist"]
        for node in witch.nodes(allocated=False)
        if node.get("pathDist", 0) >= 2
    }
    witch.equip(f"Jewel {socket}", unique="Intuitive Leap")
    node = max(
        (
            node
            for node in witch.nodes(allocated=False, max_path_dist=1)
            if node["id"] in distance
        ),
        key=lambda node: (distance[node["id"]], node["id"]),
    )
    # Intuitive Leap lets the passive be taken without the path to it; the prediction must not add it.
    predicted = witch.what_if(
        [{"addNodes": [node["id"]], "includePath": True}], stats="all"
    )
    alone = witch.what_if([{"addNodes": [node["id"]]}], stats="all")
    assert predicted["results"][0]["stats"] == alone["results"][0]["stats"]
    assert predicted["results"][0]["stats"] != predicted["base"]["stats"]

    expected = {name: predicted["results"][0]["stats"][name] for name in COMPARED}
    witch.allocate(node["id"])
    assert witch.evaluate(COMPARED)["stats"] == expected


def test_what_if_swapping_an_option_has_to_name_the_one_it_replaces(
    engine: Engine,
) -> None:
    engine.set_class("Scion", "Ascendant")
    engine.set_level(90)
    option = min(
        (
            node
            for node in engine.nodes(allocated=False)
            if node.get("multipleChoiceOption") and "pathDist" in node
        ),
        key=lambda node: (node["pathDist"], node["id"]),
    )
    engine.allocate(option["id"])
    first, second = sorted(
        node["id"]
        for node in engine.nodes(allocated=False, max_path_dist=1)
        if node.get("multipleChoiceOption")
    )[:2]
    for case in ({"addNodes": [first]}, {"addNodes": [first, second]}):
        with pytest.raises(EngineCommandError) as raised:
            engine.what_if([case])
        assert raised.value.code == "invalid_argument"
        assert "option" in raised.value.message

    predicted = engine.what_if(
        [{"addNodes": [first], "removeNodes": [option["id"]]}], stats=COMPARED
    )
    assert predicted["results"][0]["stats"] != predicted["base"]["stats"]
    engine.allocate(first)
    assert engine.evaluate(COMPARED)["stats"] == predicted["results"][0]["stats"]


def test_nodes_name_the_lines_pob_cannot_model(engine: Engine) -> None:
    engine.set_class("Ranger", "Deadeye")
    by_name = {
        node["name"]: node
        for node in engine.nodes()
        if node.get("ascendancy") == "Deadeye" and node["type"] == "Notable"
    }
    # Wholly modelled passives carry no list at all.
    munitions = by_name["Endless Munitions"]
    assert munitions["unsupported"] is False and "unsupportedLines" not in munitions
    # A partly modelled one names what is left out, which is a subset of its lines.
    far_shot = by_name["Far Shot"]
    assert far_shot["unsupported"] is True
    assert far_shot["unsupportedLines"] == ["Projectile Barrages have no spread"]
    assert set(far_shot["unsupportedLines"]) < set(far_shot["stats"])


STATE = [*COMPARED, "TotalEHP", "CritChance"]


def test_what_if_judges_the_build_under_other_configuration(veteran: Engine) -> None:
    # The finished character assumes power charges, a shocked enemy and Onslaught.
    before = veteran.evaluate(STATE)["stats"]
    config = veteran.get_config()
    cases: list[dict[str, Any]] = [
        {"config": {"usePowerCharges": None, "conditionEnemyShocked": None}},
        {"config": {"conditionBeenHitRecently": True, "enemyIsBoss": "None"}},
        {"config": {"buffOnslaught": False}},
    ]
    answer = veteran.what_if(cases, stats=STATE)
    assert answer["base"]["stats"] == before
    predictions = [outcome["stats"] for outcome in answer["results"]]
    assert all(prediction != before for prediction in predictions)
    # Asking changed nothing.
    assert veteran.get_config() == config
    assert veteran.evaluate(STATE)["stats"] == before

    for case, predicted in zip(cases, predictions):
        veteran.set_config(case["config"])
        assert veteran.evaluate(STATE)["stats"] == predicted, case
        veteran.set_config({var: config["values"].get(var) for var in case["config"]})
        assert veteran.evaluate(STATE)["stats"] == before


def test_what_if_judges_the_build_with_other_flasks_in_use(veteran: Engine) -> None:
    def in_use() -> dict[str, bool]:
        return {
            slot["name"]: slot["flaskActive"]
            for slot in veteran.item_slots()
            if slot["kind"] == "flask"
        }

    flasks = in_use()
    assert sorted(slot for slot, active in flasks.items() if active) == [
        "Flask 1",
        "Flask 3",
    ]
    before = veteran.evaluate(STATE)["stats"]
    cases: list[dict[str, Any]] = [
        {"flasks": {"Flask 1": False, "Flask 3": False}},
        {"flasks": {"Flask 2": True}},
        # Circumstances combine with each other and with changes to the build.
        {
            "flasks": {"Flask 1": False},
            "config": {"usePowerCharges": None},
            "item": {"slot": "Ring 1", "raw": LIFE_RING},
        },
    ]
    answer = veteran.what_if(cases, stats=STATE)
    without, with_third, combined = (outcome["stats"] for outcome in answer["results"])
    assert without != before and with_third != before and combined != before
    assert in_use() == flasks and veteran.evaluate(STATE)["stats"] == before

    veteran.set_flask_active("Flask 2", True)
    assert veteran.evaluate(STATE)["stats"] == with_third
    veteran.set_flask_active("Flask 2", False)
    for slot in ("Flask 1", "Flask 3"):
        veteran.set_flask_active(slot, False)
    assert veteran.evaluate(STATE)["stats"] == without
    veteran.set_flask_active("Flask 3", True)
    veteran.set_config({"usePowerCharges": None})
    veteran.equip("Ring 1", raw=LIFE_RING)
    assert veteran.evaluate(STATE)["stats"] == combined


def test_what_if_judges_the_build_without_its_custom_modifiers(veteran: Engine) -> None:
    config = veteran.get_config()
    assert config["customMods"] == "+50 to maximum Life\n10% increased Spell Damage"
    before = veteran.evaluate(STATE)["stats"]
    without, counted, combined = (
        outcome["stats"]
        for outcome in veteran.what_if(
            [
                {"customMods": False},
                {"customMods": True},
                {"customMods": False, "config": {"usePowerCharges": None}},
            ],
            stats=STATE,
        )["results"]
    )
    # The fifty life count with the character's increases to life.
    assert without["Life"] < before["Life"] - 50
    assert counted == before and combined != without
    # Asking changed nothing.
    assert veteran.get_config() == config
    assert veteran.evaluate(STATE)["stats"] == before

    veteran.set_config(custom_mods="")
    assert veteran.evaluate(STATE)["stats"] == without
    veteran.set_config({"usePowerCharges": None})
    assert veteran.evaluate(STATE)["stats"] == combined


def test_flask_cannot_be_stood_in_where_mageblood_applies_flasks(
    engine: Engine,
) -> None:
    # Mageblood applies the magic utility flasks the build really holds: Path of Building reads
    # them from the item slots, so a flask stood in would be judged next to the one it replaces.
    engine.import_code(real_characters.code(real_characters.SPECTRES))
    with pytest.raises(EngineCommandError) as raised:
        engine.what_if(
            [{"item": {"slot": "Flask 2", "craft": {"base": "Granite Flask"}}}],
            stats=["TotalEHP"],
        )
    assert raised.value.code == "unsupported_what_if"
    assert "Mageblood" in raised.value.message
    # What else the build holds, and which boxes are ticked, can still be asked about.
    assert engine.what_if(
        [
            {"item": {"slot": "Ring 1", "raw": LIFE_RING}},
            {"flasks": {"Flask 1": False}},
        ],
        stats=["TotalEHP"],
    )["results"]


def test_main_skill_says_whether_its_minions_stay(engine: Engine) -> None:
    # Path of Building's skill data marks the minions that stay. It counts the zombie that
    # falls from the sky among them (its minions have no duration), although it dies on impact.
    engine.set_class("Witch", "Necromancer")
    engine.set_level(90)
    for gem, minion, permanent in (
        ("Arc", False, False),
        ("Summon Raging Spirit", True, False),
        ("Summon Skeletons", True, False),
        ("Raise Zombie", True, True),
        ("Summon Stone Golem", True, True),
        ("Raise Zombie of Falling", True, True),
    ):
        engine.set_skills([{"slot": "Body Armour", "gems": [{"name": gem}]}])
        main = engine.evaluate(["Life"])["mainSkill"]
        assert (main["name"], main["minion"], main["permanentMinion"]) == (
            gem,
            minion,
            permanent,
        )


def test_circumstances_that_cannot_be_meant_are_rejected(veteran: Engine) -> None:
    before = veteran.evaluate(STATE)["stats"]
    mistakes: tuple[dict[str, Any], ...] = (
        {"config": {"noSuchOption": True}},
        {"config": {"usePowerCharges": "yes"}},
        {"config": {"enemyIsBoss": "Dragon"}},
        {"config": ["usePowerCharges"]},
        {"flasks": {"Helmet": True}},
        {"flasks": {"Flask 1": "on"}},
        {"flasks": ["Flask 1"]},
        {"customMods": "off"},
    )
    for case in mistakes:
        with pytest.raises(EngineCommandError) as raised:
            veteran.what_if([case], stats=STATE)
        assert raised.value.code == "invalid_argument", case
    veteran.unequip("Flask 5")
    with pytest.raises(EngineCommandError) as raised:
        veteran.what_if([{"flasks": {"Flask 5": True}}], stats=STATE)
    assert "empty" in raised.value.message
    assert veteran.what_if([{"flasks": {"Flask 5": False}}], stats=STATE)["results"]
    assert veteran.evaluate(STATE)["stats"] == before


def test_flask_stood_in_for_an_empty_slot_can_count_as_in_use(veteran: Engine) -> None:
    # Trying a flask in a slot the build has nothing in: the stand-in has to be usable, or a
    # flask could only ever be judged by really equipping it. (A jade flask: the character
    # has a granite flask in use, and two of a kind do not add up.)
    jade = "Rarity: NORMAL\nJade Flask"
    veteran.unequip("Flask 5")
    before = veteran.evaluate(STATE)["stats"]
    carried, in_use = (
        outcome["stats"]
        for outcome in veteran.what_if(
            [
                {"item": {"slot": "Flask 5", "raw": jade}},
                {
                    "item": {"slot": "Flask 5", "raw": jade},
                    "flasks": {"Flask 5": True},
                },
            ],
            stats=STATE,
        )["results"]
    )
    assert carried == before and in_use["Evasion"] > before["Evasion"]
    assert veteran.evaluate(STATE)["stats"] == before
    assert "item" not in veteran.get_item("Flask 5")

    veteran.equip("Flask 5", raw=jade)
    assert veteran.evaluate(STATE)["stats"] == carried
    veteran.set_flask_active("Flask 5", True)
    assert veteran.evaluate(STATE)["stats"] == in_use

    # The stand-in only vouches for its own slot.
    veteran.unequip("Flask 4")
    with pytest.raises(EngineCommandError) as raised:
        veteran.what_if(
            [
                {
                    "item": {"slot": "Flask 5", "raw": jade},
                    "flasks": {"Flask 4": True},
                }
            ],
            stats=STATE,
        )
    assert "the Flask 4 slot is empty" in raised.value.message
