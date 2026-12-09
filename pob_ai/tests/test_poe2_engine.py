"""PoE2 헤드리스 엔진 브리지 및 GameProfile 계약 통합 테스트."""

from __future__ import annotations

from xml.etree import ElementTree

import pytest

from pob_ai.engine import (
    Engine,
    EngineCommandError,
    default_poe2_repo_root,
)
from pob_ai.games import POE1_PROFILE, POE2_PROFILE, get_profile

POB2_ROOT = default_poe2_repo_root()
HAS_POB2 = (POB2_ROOT / "src" / "HeadlessWrapper.lua").is_file()


def test_game_profiles_contract() -> None:
    """PoE1과 PoE2 GameProfile이 핵심 제약을 정확히 구분한다."""
    assert get_profile("poe1") is POE1_PROFILE
    assert get_profile("poe2") is POE2_PROFILE
    assert POE1_PROFILE.flask_slots == ("Flask 1", "Flask 2", "Flask 3", "Flask 4", "Flask 5")
    assert POE1_PROFILE.charm_slots == ()
    assert POE1_PROFILE.equipment_links_skills is True
    assert POE2_PROFILE.flask_slots == ("Flask 1", "Flask 2")
    assert POE2_PROFILE.charm_slots == ("Charm 1", "Charm 2", "Charm 3")
    assert POE2_PROFILE.has_spirit is True
    assert POE2_PROFILE.has_runes is True
    assert POE2_PROFILE.equipment_links_skills is False
    assert POE2_PROFILE.max_supports == 5
    assert POE2_PROFILE.unique_support_family_per_group is True
    assert POE2_PROFILE.lineage_global_limit is True


@pytest.mark.skipif(not HAS_POB2, reason="PathOfBuilding-PoE2 체크아웃이 없습니다")
def test_poe2_engine_end_to_end() -> None:
    """PoB2 체크아웃 부팅·젬 메타데이터·크래프트·유니크·참·룬·카탈로그·라운드트립을 검증한다."""
    with Engine(game="poe2", workers=1, startup_timeout=90.0) as e:
        assert e.game == "poe2"
        assert e.profile is POE2_PROFILE
        assert e.info["game"] == "poe2"
        assert str(e.info["liveTargetVersion"]).startswith("0_")

        e.new_build("PoE2 Phase1 Test")
        e.set_level(90)
        e.set_class("Sorceress", "Stormweaver")

        # 1. gems(types=True, requirements=True)에서 gemFamily / isLineage / PoE2 능력치 요구치 검증
        gems = e.gems(types=True, requirements=True)
        assert len(gems) > 500
        with_family = [g for g in gems if g.get("support") and g.get("gemFamily")]
        with_lineage = [g for g in gems if g.get("support") and g.get("isLineage")]
        assert len(with_family) > 10, "PoE2 보조 젬의 gemFamily 메타데이터가 노출되어야 합니다"
        assert len(with_lineage) > 0, "PoE2 Lineage 보조 젬의 isLineage 플래그가 노출되어야 합니다"

        # 2. 스킬 설정 및 Spirit / DPS 계산
        e.set_skills([
            {
                "gems": [
                    {"name": "Spark", "level": 20, "quality": 20},
                    {"name": "Considered Casting", "level": 1, "quality": 0},
                ]
            }
        ])
        ev = e.evaluate(["CombinedDPS", "Life", "Mana", "Spirit", "SpiritUnreserved"])
        assert ev["stats"]["CombinedDPS"] > 0
        assert ev["stats"]["Spirit"] >= 100

        # 3. 슬롯 목록(2플라스크 + 3참), 플라스크/참 베이스 조회
        slots = e.item_slots()
        slot_by_name = {s["name"]: s for s in slots}
        assert "Flask 1" in slot_by_name and "Flask 2" in slot_by_name
        assert "Flask 3" not in slot_by_name
        assert slot_by_name["Charm 1"]["kind"] == "charm"
        assert len(e.item_bases("Flask 1")) > 0
        assert len(e.item_bases("Flask 2")) > 0
        assert len(e.item_bases("Charm 1")) > 0

        # 4. 유니크 장착 및 items.uniques(choices=True)
        uniques = e.uniques(choices=True)
        assert len(uniques) > 100
        ba_unique = next(u["title"] for u in uniques if u["type"] == "Body Armour")
        equipped_u = e.equip("Body Armour", unique=ba_unique)
        assert equipped_u["item"]["title"] == ba_unique

        # 5. 레어 크래프트 + 참 장착 + 네이티브 룬 조회/장착/what_if
        ba_base = e.item_bases("Body Armour")[0]["name"]
        afs = e.affixes({"base": ba_base, "itemLevel": 80})
        pref = next(a["id"] for a in afs["affixes"] if a["type"] == "Prefix")
        suf = next(a["id"] for a in afs["affixes"] if a["type"] == "Suffix")
        craft_spec = {
            "base": ba_base,
            "itemLevel": 80,
            "prefixes": [{"mod": pref, "range": 1.0}],
            "suffixes": [{"mod": suf, "range": 1.0}],
        }
        rune_pool = e.runes(base=ba_base)
        assert rune_pool["sockets"] >= 1
        assert len(rune_pool["runes"]) > 5
        chosen_rune = rune_pool["runes"][0]["name"]

        # 합법 룬 장착 및 what_if 검증
        what_if_res = e.what_if(
            [
                {
                    "item": {
                        "slot": "Body Armour",
                        "craft": craft_spec,
                        "runes": [chosen_rune],
                    }
                }
            ],
            ["Life", "EnergyShield", "Armour", "FireResist", "ColdResist", "LightningResist"],
        )
        assert len(what_if_res["results"]) == 1

        eq_rune = e.equip("Body Armour", craft=craft_spec, runes=[chosen_rune])
        assert eq_rune["item"]["runeSockets"] >= 1
        assert chosen_rune in eq_rune["item"]["runes"]

        # 과도한 룬 소켓 수 거부 확인
        with pytest.raises(EngineCommandError):
            e.equip("Body Armour", craft=craft_spec, runes=[chosen_rune] * (rune_pool["sockets"] + 2))

        charm_base = e.item_bases("Charm 1")[0]["name"]
        eq_charm = e.equip("Charm 1", craft={"base": charm_base, "itemLevel": 80})
        assert eq_charm["item"]["baseName"] == charm_base

        # 6. modifier_catalogue 및 공유 코드 라운드트립
        cat = e.modifier_catalogue()
        assert len(cat["sources"]) > 500
        code = e.export_code().strip()
        assert "\n" not in code and "\r" not in code
        e.import_code(code)
        assert e.evaluate(["CombinedDPS"])["stats"]["CombinedDPS"] > 0


@pytest.mark.skipif(not HAS_POB2, reason="requires a PoB2 checkout")
def test_poe2_center_portraits_follow_the_passive_tree_version() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        portraits = engine.tree_layout()["centerPortraits"]
        sorceress = portraits["Sorceress"]
        assert (sorceress["x"], sorceress["y"]) == (0, 0)
        assert (sorceress["width"], sorceress["height"]) == (3000, 3000)
        assert sorceress["defaultAsset"] == "ClassesSorceress"
        assert sorceress["ascendancyAssets"]["Stormweaver"] == "ClassesStormweaver"
        assert portraits["Druid"]["defaultAsset"] == "ClassesDruid"

        engine.set_class("Ranger", "Pathfinder")
        assert engine.tree_layout(include_dynamic=True)["centerPortraits"] == portraits
        root = ElementTree.fromstring(engine.save_xml())
        spec = root.find("./Tree/Spec")
        assert spec is not None
        spec.set("treeVersion", "0_1")
        engine.load_xml(ElementTree.tostring(root, encoding="unicode"))
        archived = engine.tree_layout()
        assert archived["treeVersion"] == "0_1"
        assert "Druid" not in archived["centerPortraits"]
        ranger = archived["centerPortraits"]["Ranger"]
        assert ranger["defaultAsset"] == "ClassesRanger"
        assert ranger["ascendancyAssets"]["Pathfinder"] == "ClassesPathfinder"


@pytest.mark.skipif(not HAS_POB2, reason="requires a PoB2 checkout")
def test_poe2_tree_replacement_keeps_weapon_sets_on_success_and_rollback() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        assert engine.set_level(35)["points"]["available"] == 42
        nodes = [
            n["id"] for n in engine.nodes(allocated=False, max_path_dist=1)
            if n["type"] == "Normal" and n["pathDist"] == 1
        ][:2]
        assert engine.set_tree(nodes)["points"]["used"] == 2
        root = ElementTree.fromstring(engine.save_xml())
        spec = root.find(".//Tree/Spec")
        assert spec is not None
        for number, node_id in enumerate(nodes, 1):
            ElementTree.SubElement(spec, f"WeaponSet{number}", nodes=str(node_id))
        engine.load_xml(ElementTree.tostring(root, encoding="unicode"))
        assert engine.set_tree(nodes)["points"]["used"] == 1
        distant = next(
            n["id"] for n in engine.nodes(allocated=False)
            if n["type"] == "Notable" and n.get("pathDist", 0) > 5
        )
        with pytest.raises(EngineCommandError, match="previous tree was kept"):
            engine.set_tree([nodes[0], distant])
        saved = ElementTree.fromstring(engine.save_xml())
        for number, node_id in enumerate(nodes, 1):
            group = saved.find(f".//Tree/Spec/WeaponSet{number}")
            assert group is not None and group.get("nodes") == str(node_id)


@pytest.mark.skipif(not HAS_POB2, reason="requires a PoB2 checkout")
def test_poe2_attribute_choice_and_weapon_set_allocation() -> None:
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(35)
        layout = engine.tree_layout()
        attr_layout = next(n for n in layout["nodes"] if n.get("isAttribute"))
        assert [opt["name"] for opt in attr_layout["attributeOptions"]] == [
            "Strength",
            "Dexterity",
            "Intelligence",
        ]

        target_attr = min(
            (n for n in engine.nodes(allocated=False, max_path_dist=6) if n.get("isAttribute")),
            key=lambda n: n["pathDist"],
        )
        base = engine.evaluate(["Str", "Dex", "Int"])["stats"]

        # 무기 세트 1로 지능(+5) 선택 할당 후 같은 노드에서 힘(+5)으로 즉시 전환
        r1 = engine.allocate(target_attr["id"], attribute="Intelligence", weapon_set=1)
        assert r1["points"]["weaponSet1Used"] >= 1
        assert r1["points"]["weaponSetAvailable"] >= 24
        s_int = engine.evaluate(["Str", "Dex", "Int"])["stats"]
        assert s_int["Int"] >= base["Int"] + 5

        engine.allocate(target_attr["id"], attribute="Strength")
        s_str = engine.evaluate(["Str", "Dex", "Int"])["stats"]
        assert s_str["Str"] == s_int["Str"] + 5
        assert s_str["Int"] == s_int["Int"] - 5

        # 활성 무기 세트를 II로 전환하면 무기 세트 I 패시브 보너스가 해제됨
        engine.set_weapon_set(2)
        s_ws2 = engine.evaluate(["Str", "Dex", "Int"])["stats"]
        assert s_ws2["Str"] < s_str["Str"]

        # 키스톤은 무기 세트 할당 불가(실패 명시)
        keystone = next(n for n in layout["nodes"] if n["type"] == "Keystone")
        with pytest.raises(EngineCommandError, match="cannot be allocated to a weapon set"):
            engine.allocate(keystone["id"], weapon_set=1)

        # 별도 무기 세트 II 분기 할당 및 공용 + max(ws1, ws2) 포인트 집계 검증
        other_branch = next(
            n for n in engine.nodes(allocated=False, max_path_dist=3)
            if n["type"] == "Normal" and not n.get("isAttribute") and n["pathDist"] == 1
        )
        r2 = engine.allocate(other_branch["id"], weapon_set=2)
        pts2 = r2["points"]
        assert pts2["weaponSet1Used"] >= 1
        assert pts2["weaponSet2Used"] >= 1
        assert pts2["normalUsed"] >= 0
        assert pts2["used"] == pts2["normalUsed"] + max(
            pts2["weaponSet1Used"], pts2["weaponSet2Used"]
        )

        # 이미 할당된 공용 일반 다중 노드 분기를 무기 세트 II로 통째로 전환 검증
        engine.new_build()
        engine.set_class("Sorceress")
        engine.set_level(35)
        start_neighbors = [
            n for n in engine.nodes(allocated=False, max_path_dist=1)
            if n["type"] == "Normal" and n["pathDist"] == 1
        ]
        assert len(start_neighbors) >= 2
        branch_a_root = start_neighbors[0]["id"]
        engine.allocate(branch_a_root, weapon_set=0)
        branch_a_child = next(
            n["id"] for n in engine.nodes(allocated=False, max_path_dist=1)
            if n["type"] == "Normal" and n["id"] != start_neighbors[1]["id"]
        )
        r_norm = engine.allocate(branch_a_child, weapon_set=0)
        assert r_norm["points"]["normalUsed"] == 2
        assert r_norm["points"]["weaponSet1Used"] == 0
        # 루트 노드를 무기 세트 I로 전환하면 하위 분기(2개 노드)가 함께 무기 세트 I로 일괄 전환됨
        r_conv = engine.allocate(branch_a_root, weapon_set=1)
        assert r_conv["points"]["normalUsed"] == 0
        assert r_conv["points"]["weaponSet1Used"] == 2
        assert r_conv["points"]["used"] == 2
        # 반대편 시작 분기를 무기 세트 II로 할당하면 쌍 포인트 공유로 총 사용 포인트(used)는 그대로 2 유지
        r_ws2 = engine.allocate(start_neighbors[1]["id"], weapon_set=2)
        assert r_ws2["points"]["weaponSet1Used"] == 2
        assert r_ws2["points"]["weaponSet2Used"] == 1
        assert r_ws2["points"]["used"] == 2
