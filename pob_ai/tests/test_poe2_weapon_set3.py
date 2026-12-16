"""PoE 2 무기 세트 III의 실제 계산과 저장 경계를 검증한다."""

import json
from xml.etree import ElementTree

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root


MANIFOLD_MASTER = 50042
MALICE = 8478
CONSIDERATION = 18262
PARENT_SLOT_NAMES = ("Weapon 1", "Weapon 1 Swap", "Weapon 1 Set 3")

pytestmark = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="PoE 2 체크아웃이 필요합니다",
)


@pytest.fixture
def duelist():
    with Engine(game="poe2", workers=1, startup_timeout=90) as engine:
        engine.new_build("Weapon Set III")
        engine.set_class("Duelist", "Master at Arms")
        engine.set_level(80)
        yield engine


def skill(name: str, sets: list[int]) -> dict:
    return {
        "label": name,
        "gems": [{"name": name, "level": 1}],
        "weaponSets": sets,
        "includeInFullDPS": True,
    }


def club(name: str, strength: int) -> str:
    return f"Rarity: RARE\n{name}\nWooden Club\n--------\n+{strength} to Strength"


def skill_group(engine: Engine, label: str) -> dict:
    return next(
        group for group in engine.get_skills()["groups"] if group["label"] == label
    )


def slot(engine: Engine, name: str) -> dict:
    return next(slot for slot in engine.item_slots() if slot["name"] == name)


def test_legacy_xml_and_locked_set_reject_without_mutation(duelist: Engine) -> None:
    duelist.set_skills([{"gems": [{"name": "Spark", "level": 1}]}])
    duelist.set_weapon_set(2)
    assert duelist.summary()["weaponSetCount"] == 2
    assert duelist.summary()["activeWeaponSet"] == 2
    assert duelist.summary()["calculationWeaponSet"] == 2
    assert not any(" Set 3" in s["name"] for s in duelist.item_slots())
    before = duelist.save_xml()
    parsed = ElementTree.fromstring(before)
    assert parsed.find(".//WeaponSet3") is None
    assert parsed.find(".//ItemSet[@activeWeaponSet]") is None
    assert parsed.find(".//Skill[@set3]") is None
    assert parsed.find(".//ItemSet[@useSecondWeaponSet='true']") is not None

    for change in (
        lambda: duelist.set_weapon_set(3),
        lambda: duelist.set_group_weapon_sets(1, [3]),
        lambda: duelist.allocate(MALICE, weapon_set=1),
    ):
        with pytest.raises(EngineCommandError) as caught:
            change()
        assert caught.value.code == "invalid_argument"
    assert duelist.save_xml() == before


def test_set3_import_respects_native_and_legacy_selection_and_unlock(
    duelist: Engine,
) -> None:
    def saved_with(field: str, value: str) -> str:
        tree = ElementTree.fromstring(duelist.save_xml())
        for item_set in tree.findall(".//Items") + tree.findall(".//ItemSet"):
            for key in (
                "weaponSet",
                "activeWeaponSet",
                "useSecondWeaponSet",
                "useThirdWeaponSet",
            ):
                item_set.attrib.pop(key, None)
            item_set.set(field, value)
        return ElementTree.tostring(tree, encoding="unicode")

    duelist.load_xml(saved_with("weaponSet", "3"))
    assert duelist.summary()["activeWeaponSet"] == 1
    duelist.allocate(MANIFOLD_MASTER)
    for field, value in (
        ("weaponSet", "3"),
        ("activeWeaponSet", "3"),
        ("useThirdWeaponSet", "true"),
    ):
        duelist.set_weapon_set(1)
        duelist.load_xml(saved_with(field, value))
        assert duelist.summary()["activeWeaponSet"] == 3
        xml = ElementTree.fromstring(duelist.save_xml())
        assert xml.find(".//ItemSet[@activeWeaponSet='3']") is not None


def test_native_calculation_uses_all_three_physical_sets(duelist: Engine) -> None:
    baseline = duelist.evaluate(["Str"])["stats"]["Str"]
    duelist.allocate(MANIFOLD_MASTER)
    for bonus, name in enumerate(PARENT_SLOT_NAMES, start=1):
        duelist.equip(name, raw=club(f"Grip {bonus}", bonus * 10))
    assert (
        slot(duelist, "Weapon 2 Set 3")["slotMeta"]["mainHandSlot"] == "Weapon 1 Set 3"
    )
    attacks = {
        group["slot"]: group
        for group in duelist.get_skills()["groups"]
        if group.get("source") == "Default Attack"
    }
    for number, slot_name in enumerate(PARENT_SLOT_NAMES, 1):
        attack = attacks[slot_name]
        assert attack["gems"][0]["name"] == "Mace Strike"
        duelist.select_skill_group(attack["index"])
        assert duelist.summary()["calculationWeaponSet"] == number
        assert duelist.evaluate(["Str"])["stats"]["Str"] == baseline + 10 * number
    duelist.set_weapon_set(1)
    gems = ("Spark", "Arc", "Frostbolt")
    duelist.set_skills(
        [skill(name, [set_number]) for set_number, name in enumerate(gems, 1)]
    )
    individual, combined = [], []
    for set_number, name in enumerate(gems, 1):
        group = skill_group(duelist, name)
        assert group["weaponSets"] == {
            "active": set_number,
            "configured": [set_number],
            "effective": [set_number],
            "locked": False,
        }
        duelist.select_skill_group(group["index"])
        summary = duelist.summary()
        assert summary["activeWeaponSet"] == 1
        assert summary["calculationWeaponSet"] == set_number
        stats = duelist.evaluate(["Str", "CombinedDPS", "FullDPS"])["stats"]
        assert stats["Str"] == baseline + 10 * set_number
        assert stats["CombinedDPS"] > 0
        individual.append(stats["CombinedDPS"])
        combined.append(stats["FullDPS"])
    assert combined == pytest.approx([sum(individual)] * 3)

    group = skill_group(duelist, "Frostbolt")
    edited = duelist.set_group_weapon_sets(group["index"], [1, 3])
    assert edited["groups"][group["index"] - 1]["weaponSets"]["configured"] == [1, 3]
    assert duelist.summary()["calculationWeaponSet"] == 1
    duelist.set_weapon_set(3)
    assert duelist.summary()["calculationWeaponSet"] == 3


def test_free_masteries_are_scoped_and_batch_replacement_is_atomic(
    duelist: Engine,
) -> None:
    unlocked = duelist.allocate(MANIFOLD_MASTER)["points"]
    assert unlocked["weaponSetCount"] == 3 and unlocked["weaponSetAvailable"] == 30
    for mode in (None, 0):
        with pytest.raises(EngineCommandError) as caught:
            duelist.allocate(MALICE, weapon_set=mode)
        assert caught.value.code == "invalid_argument"

    first = duelist.allocate(MALICE, weapon_set=3)
    assert first["points"] == unlocked
    before = duelist.save_xml()
    with pytest.raises(EngineCommandError) as duplicate:
        duelist.allocate(CONSIDERATION, weapon_set=3)
    assert duplicate.value.code == "invalid_argument"
    assert duelist.save_xml() == before

    result = duelist.apply_tree_batch(
        [
            {"action": "deallocate", "nodeId": MALICE},
            {"action": "allocate", "nodeId": CONSIDERATION, "weaponSet": 3},
        ]
    )
    assert result["weaponSets"] == {str(CONSIDERATION): 3}
    assert result["points"] == unlocked
    duelist.set_weapon_set(1)
    first_spirit = duelist.evaluate(["Spirit"])["stats"]["Spirit"]
    duelist.set_weapon_set(3)
    assert duelist.evaluate(["Spirit"])["stats"]["Spirit"] > first_spirit


def test_planner_keeps_set_three_and_attribute_notes(duelist: Engine) -> None:
    duelist.allocate(MANIFOLD_MASTER)
    attr = next(
        n
        for n in duelist.nodes(allocated=False, max_path_dist=4)
        if n.get("isAttribute")
    )
    duelist.allocate(attr["id"], attribute="Strength", weapon_set=3)
    tree = ElementTree.fromstring(duelist.save_xml())
    spec = tree.find(".//Tree/Spec")
    assert spec is not None
    notes = ElementTree.SubElement(spec, "Notes")
    ElementTree.SubElement(notes, "Note", nodeId=str(attr["id"])).text = "Author's note"
    duelist.load_xml(ElementTree.tostring(tree, encoding="unicode"))
    before = duelist.save_xml()
    export = duelist.export_poe2_build()
    passives = json.loads(export["json"])["passives"]
    assert export["nodeCount"] == len(passives)
    assert [warning["code"] for warning in export["warnings"]] == [
        "weapon_set_3_experimental"
    ]
    assert any(
        node["weapon_set"] == 3
        and node.get("additional_text")
        == "Author's note\nRecommended attribute: Strength"
        for node in passives
    )
    assert duelist.save_xml() == before


def test_set_three_xml_share_and_lock_roundtrip(duelist: Engine) -> None:
    duelist.allocate(MANIFOLD_MASTER)
    attr = next(
        node
        for node in duelist.nodes(allocated=False, max_path_dist=4)
        if node.get("isAttribute")
    )
    outcome = duelist.allocate(attr["id"], attribute="Strength", weapon_set=3)
    points = outcome["points"]
    assert points["weaponSet3Used"] > 0
    assert points["used"] == points["normalUsed"] + max(
        points[f"weaponSet{s}Used"] for s in (1, 2, 3)
    )
    assert duelist.allocate(CONSIDERATION, weapon_set=3)["points"] == points
    duelist.equip("Weapon 1 Set 3", raw=club("Third Grip", 30))
    duelist.set_skills([skill("Spark", [3])])
    duelist.set_weapon_set(3)
    xml = duelist.save_xml()
    parsed = ElementTree.fromstring(xml)
    assert parsed.find(".//WeaponSet3") is not None
    assert parsed.find(".//WeaponSet1") is None
    assert parsed.find(".//ItemSet[@activeWeaponSet='3']") is not None
    assert parsed.find(".//Slot[@name='Weapon 1 Set 3']") is not None
    assert parsed.find(".//Skill[@set3='true']") is not None

    code = duelist.export_code()
    expected_stats = duelist.evaluate(["Str", "CombinedDPS"])["stats"]
    with Engine(game="poe2", workers=1, startup_timeout=90) as restored:
        restored.import_code(code)
        assert restored.summary()["activeWeaponSet"] == 3
        assert restored.evaluate(["Str", "CombinedDPS"])["stats"] == pytest.approx(
            expected_stats
        )
        locked = restored.deallocate(MANIFOLD_MASTER)
        assert locked["points"]["weaponSet3Used"] == 0
        assert locked["points"]["weaponSetCount"] == 2
        assert locked["dormantWeaponSets"][str(attr["id"])] == 3
        assert restored.summary()["activeWeaponSet"] == 1
        assert restored.summary()["calculationWeaponSet"] == 1
        assert skill_group(restored, "Spark")["weaponSets"] == {
            "active": None,
            "configured": [3],
            "effective": [],
            "inactiveReason": "weapon_set_locked",
            "locked": False,
        }
        inactive_xml = restored.save_xml()
        restored.load_xml(inactive_xml)
        assert slot(restored, "Weapon 1 Set 3")["item"] is not None
        assert restored.allocate(MANIFOLD_MASTER)["points"] == points
        assert restored.evaluate(["Str", "CombinedDPS"])["stats"] == pytest.approx(
            expected_stats
        )


def test_weapon_requirements_reduction_respects_native_item_kind(
    duelist: Engine,
) -> None:
    duelist.equip("Weapon 1", raw="Rarity: NORMAL\nZealot Greathammer")
    duelist.equip("Weapon 1 Swap", raw="Rarity: NORMAL\nSpriggan Staff")
    duelist.set_skills([{"gems": [{"name": "Spark", "level": 10}]}])
    stats = ["StrRequirementsOnWeapon 1", "IntRequirementsOnWeapon 1", "ReqInt"]
    duelist.set_weapon_set(1)
    martial_before = duelist.evaluate(stats)["stats"]
    duelist.set_weapon_set(2)
    caster_before = duelist.evaluate(stats)["stats"]
    assert martial_before["StrRequirementsOnWeapon 1"] == 91
    assert caster_before["IntRequirementsOnWeapon 1"] == 23
    duelist.allocate(MANIFOLD_MASTER)
    assert duelist.evaluate(stats)["stats"] == caster_before
    duelist.set_weapon_set(1)
    martial_after = duelist.evaluate(stats)["stats"]
    assert martial_after["StrRequirementsOnWeapon 1"] == 72
    assert martial_after["ReqInt"] == martial_before["ReqInt"]


def test_set_three_item_and_unlock_previews_match_the_applied_changes(
    duelist: Engine,
) -> None:
    duelist.allocate(MANIFOLD_MASTER)
    duelist.equip("Weapon 1 Set 3", raw=club("Third Grip", 30))
    duelist.set_skills([skill("Spark", [3])])
    duelist.set_weapon_set(3)
    stat_names = ["Str", "CombinedDPS"]
    replacement = club("New Third Grip", 45)
    measured = duelist.what_if(
        [{"item": {"slot": "Weapon 1 Set 3", "raw": replacement}}], stat_names
    )["results"][0]["stats"]
    duelist.equip("Weapon 1 Set 3", raw=replacement)
    assert duelist.evaluate(stat_names)["stats"] == pytest.approx(measured)

    before = duelist.save_xml()
    comparison = duelist.node_delta(MANIFOLD_MASTER, stat_names)["comparison"]
    assert duelist.save_xml() == before
    duelist.deallocate(MANIFOLD_MASTER)
    assert duelist.evaluate(stat_names)["stats"] == pytest.approx(
        comparison["results"][0]["stats"]
    )


def test_scalar_manifold_master_addition_and_refund_match_native_edits(
    duelist: Engine,
) -> None:
    duelist.equip("Weapon 1", raw="Rarity: NORMAL\nZealot Greathammer")
    duelist.set_skills([skill("Spark", [1]), skill("Arc", [2])])
    stat_names = [
        "Str",
        "Spirit",
        "CombinedDPS",
        "FullDPS",
        "StrRequirementsOnWeapon 1",
    ]
    before = duelist.save_xml()
    addition = duelist.what_if(
        [{"addNodes": [MANIFOLD_MASTER], "includePath": True}],
        stats=stat_names,
        full_dps=True,
    )["results"][0]["stats"]
    assert duelist.save_xml() == before
    assert addition["StrRequirementsOnWeapon 1"] == 72
    duelist.allocate(MANIFOLD_MASTER)
    assert duelist.evaluate(stat_names)["stats"] == pytest.approx(addition)

    duelist.equip("Weapon 1 Set 3", raw=club("Third Grip", 30))
    duelist.set_skills(
        [skill("Spark", [1]), skill("Arc", [2]), skill("Frostbolt", [3])],
        main_socket_group=3,
    )
    duelist.set_weapon_set(3)
    duelist.allocate(CONSIDERATION, weapon_set=1)
    unlocked_dps = duelist.evaluate(["FullDPS"])["stats"]["FullDPS"]
    before = duelist.save_xml()
    refunds = duelist.what_if(
        [
            {"removeNodes": [MANIFOLD_MASTER]},
            {"removeNodes": [MANIFOLD_MASTER], "includeDependents": True},
        ],
        stats=stat_names,
        full_dps=True,
    )["results"]
    assert duelist.save_xml() == before
    duelist.deallocate(MANIFOLD_MASTER)
    after = duelist.evaluate(stat_names)["stats"]
    assert after["StrRequirementsOnWeapon 1"] == 91
    assert after["FullDPS"] < unlocked_dps
    for refund in refunds:
        assert refund["stats"] == pytest.approx(after)


def test_unlock_preview_calculates_newly_available_full_dps(duelist: Engine) -> None:
    duelist.allocate(MANIFOLD_MASTER)
    duelist.set_skills([skill("Frostbolt", [3])])
    duelist.deallocate(MANIFOLD_MASTER)
    before = duelist.save_xml()
    comparison = duelist.what_if(
        [{"addNodes": [MANIFOLD_MASTER]}], stats=["FullDPS"], full_dps=True
    )
    assert duelist.save_xml() == before
    assert comparison["base"]["stats"].get("FullDPS", 0) == 0
    predicted = comparison["results"][0]["stats"]["FullDPS"]
    assert predicted > 0
    duelist.allocate(MANIFOLD_MASTER)
    assert duelist.evaluate(["FullDPS"])["stats"]["FullDPS"] == pytest.approx(predicted)


def test_what_if_reports_rejected_cases_alongside_real_predictions(
    duelist: Engine,
) -> None:
    duelist.allocate(MANIFOLD_MASTER)
    before = duelist.save_xml()
    mastery = {"name": "choose a set", "addNodes": [CONSIDERATION]}
    invalid = {"name": "duplicate allocation", "addNodes": [MANIFOLD_MASTER]}
    extra = {"name": "more spirit", "extraMods": ["+7 to Spirit"]}
    cases = [{}, mastery, extra, invalid, extra]
    strict = duelist.what_if([{}, extra], stats=["Spirit"])
    with pytest.raises(EngineCommandError) as rejected:
        duelist.what_if(cases, stats=["Spirit"])
    assert rejected.value.code == "unsupported_what_if"

    measured = duelist.what_if(cases, stats=["Spirit"], per_case_status=True)
    assert measured["base"] == strict["base"]
    unchanged, unsupported, increased, duplicate, repeated = measured["results"]
    assert unchanged == {"name": None, "status": "ok", **strict["results"][0]}
    assert (
        increased
        == repeated
        == {"name": extra["name"], "status": "ok", **strict["results"][1]}
    )
    assert increased["stats"]["Spirit"] == unchanged["stats"]["Spirit"] + 7
    for result, case, code, detail in (
        (unsupported, mastery, "unsupported_what_if", str(CONSIDERATION)),
        (duplicate, invalid, "invalid_argument", "already allocated"),
    ):
        assert result == {
            "name": case["name"],
            "status": "unsupported",
            "code": code,
            "reason": result["reason"],
        }
        assert detail in result["reason"]
    reordered = duelist.what_if(
        [invalid, extra, mastery], stats=["Spirit"], per_case_status=True
    )
    assert reordered["results"] == [duplicate, increased, unsupported]
    assert duelist.save_xml() == before

    duelist.allocate(CONSIDERATION, weapon_set=1)
    refund = {"name": "refund", "removeNodes": [CONSIDERATION]}
    answer = duelist.what_if([mastery, refund], stats=["Spirit"], per_case_status=True)
    assert answer["results"][0]["code"] == "invalid_argument"
    duelist.deallocate(CONSIDERATION)
    assert answer["results"][1] == {
        "name": "refund",
        "status": "ok",
        "stats": duelist.evaluate(["Spirit"])["stats"],
    }


def test_scalar_unsupported_metadata_matches_passive_validation(
    duelist: Engine,
) -> None:
    def describe(node_id: int) -> dict:
        return next(node for node in duelist.nodes() if node["id"] == node_id)

    assert not describe(MANIFOLD_MASTER).get("whatIfUnsupported")
    assert describe(CONSIDERATION)["whatIfUnsupported"] is True
    duelist.allocate(MANIFOLD_MASTER)
    attr = next(
        node
        for node in duelist.nodes(allocated=False, max_path_dist=4)
        if node.get("isAttribute")
    )
    duelist.allocate(attr["id"], attribute="Strength", weapon_set=3)
    assert not describe(attr["id"]).get("whatIfUnsupported")
    with pytest.raises(EngineCommandError) as mastery:
        duelist.what_if([{"addNodes": [CONSIDERATION]}])
    assert mastery.value.code == "unsupported_what_if"

    duelist.allocate(CONSIDERATION, weapon_set=1)
    assert not describe(CONSIDERATION).get("whatIfUnsupported")
    refund = duelist.what_if([{"removeNodes": [CONSIDERATION]}], stats=["Spirit"])
    assert refund["results"][0]["stats"]["Spirit"] < refund["base"]["stats"]["Spirit"]
    duelist.deallocate(CONSIDERATION)
    assert duelist.evaluate(["Spirit"])["stats"] == refund["results"][0]["stats"]

    duelist.deallocate(MANIFOLD_MASTER)
    parked = describe(attr["id"])
    assert parked["dormantWeaponSet"] == 3
    assert parked["whatIfUnsupported"] is True
    assert describe(MANIFOLD_MASTER)["whatIfUnsupported"] is True
    before = duelist.save_xml()
    for node_id in (attr["id"], MANIFOLD_MASTER):
        with pytest.raises(EngineCommandError) as dormant:
            duelist.what_if([{"addNodes": [node_id]}])
        assert dormant.value.code == "unsupported_what_if"
    assert duelist.save_xml() == before


def test_generated_set_three_main_skill_requires_full_gate_preview(
    duelist: Engine,
) -> None:
    duelist.allocate(MANIFOLD_MASTER)
    duelist.equip(
        "Weapon 1 Set 3",
        raw="Rarity: NORMAL\nAcrid Wand\n--------\nImplicits: 1\nGrants Skill: Level 10 Decompose",
    )
    duelist.set_skills([skill("Arc", [2]), skill("Spark", [1])])
    generated = next(
        group
        for group in duelist.get_skills()["groups"]
        if group.get("source") and group["gems"][0]["name"] == "Decompose"
    )
    duelist.select_skill_group(generated["index"], include_in_full_dps=True)
    duelist.set_weapon_set(3)

    def assert_blocked(case: dict) -> None:
        gate = next(
            node
            for node in duelist.nodes(ascendancy="Master at Arms")
            if node["id"] == MANIFOLD_MASTER
        )
        assert gate["whatIfUnsupported"] is True
        with pytest.raises(EngineCommandError) as caught:
            duelist.what_if([case])
        assert caught.value.code == "unsupported_what_if"

    assert_blocked({"removeNodes": [MANIFOLD_MASTER], "includeDependents": True})
    stats = ["CombinedDPS", "FullDPS"]
    preview = duelist.node_delta(MANIFOLD_MASTER, stats)["comparison"]["results"][0][
        "stats"
    ]
    duelist.deallocate(MANIFOLD_MASTER)
    assert duelist.evaluate(stats)["stats"] == pytest.approx(preview)
    assert_blocked({"addNodes": [MANIFOLD_MASTER]})


def test_gate_refund_uses_full_preview_when_set_three_changes_auto_level(
    duelist: Engine,
) -> None:
    duelist.new_build("Automatic level")
    duelist.set_class("Duelist", "Master at Arms")
    duelist.allocate(MANIFOLD_MASTER)
    attr = next(
        node
        for node in duelist.nodes(allocated=False, max_path_dist=14)
        if node.get("isAttribute") and node.get("pathDist", 0) >= 10
    )
    duelist.allocate(attr["id"], attribute="Strength", weapon_set=3)
    assert duelist.summary()["levelAutoMode"] is True
    assert duelist.summary()["level"] > 1
    gate = next(
        node
        for node in duelist.nodes(allocated=True, ascendancy="Master at Arms")
        if node["id"] == MANIFOLD_MASTER
    )
    assert gate["whatIfUnsupported"] is True
    with pytest.raises(EngineCommandError) as caught:
        duelist.what_if([{"removeNodes": [MANIFOLD_MASTER]}], stats=["Life"])
    assert caught.value.code == "unsupported_what_if"
    preview = duelist.node_delta(MANIFOLD_MASTER, ["Life"])["comparison"]["results"][0][
        "stats"
    ]
    duelist.deallocate(MANIFOLD_MASTER)
    assert duelist.summary()["level"] == 1
    assert duelist.evaluate(["Life"])["stats"] == pytest.approx(preview)
