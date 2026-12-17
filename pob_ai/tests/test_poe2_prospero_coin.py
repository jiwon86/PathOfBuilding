"""PoE 2 어쌔신 프로스페로의 동전(Prospero's Coin) 장착·불러오기·DB 어픽스 및 60267 회귀 테스트."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from pob_ai.diagnose import audit_build
from pob_ai.engine import Engine
from pob_ai.games.profile import POE1_PROFILE, POE2_PROFILE
from pob_ai.validate.profile import describe, empty_equipment_slots
from pob_ai.web.server import _item_slot_log_detail
from pob_ai.web.sessions import _STATE_BLOB_SCHEMA_VERSION


def test_game_profile_coin_slots_and_log_allowlist() -> None:
    assert POE1_PROFILE.coin_slots == ()
    assert POE2_PROFILE.coin_slots == ("Prospero's Coin 1", "Prospero's Coin 2")
    assert _item_slot_log_detail("Prospero's Coin 1") == {"slot": "Prospero's Coin 1"}
    assert _item_slot_log_detail("Prospero's Coin 2") == {"slot": "Prospero's Coin 2"}
    assert _item_slot_log_detail("Prospero's Coin 3") == {}
    # 기존 배포 전 v5 세션 상태 캐시(kind="equipment")가 재사용되지 않도록 v6 이상이어야 한다.
    assert _STATE_BLOB_SCHEMA_VERSION != "v5"


def test_poe2_prospero_coin_equip_craft_stats_and_xml_roundtrip() -> None:
    with Engine(game="poe2") as engine:
        engine.new_build()
        engine.set_class("Shadow", "Assassin")
        engine.set_level(95)

        # 프로스페로의 칼날(1053) 할당 전에는 동전 슬롯이 kind="coin", active=False로 노출된다.
        slots_before = {s["name"]: s for s in engine.item_slots()}
        assert slots_before["Prospero's Coin 1"]["kind"] == "coin"
        assert slots_before["Prospero's Coin 2"]["kind"] == "coin"
        assert slots_before["Prospero's Coin 1"]["active"] is False
        assert slots_before["Prospero's Coin 2"]["active"] is False

        # 프로스페로의 칼날 할당 후 동전 슬롯 2칸이 활성화된다.
        engine.call("tree.allocate", nodeId=1053, includePath=True)
        slots_after = {s["name"]: s for s in engine.item_slots()}
        assert slots_after["Prospero's Coin 1"]["active"] is True
        assert slots_after["Prospero's Coin 2"]["active"] is True

        # 빈 동전 슬롯은 일반 장비 누락(emptySlots)으로 오탐되지 않아야 한다.
        empty = empty_equipment_slots(engine.item_slots(), game="poe2")
        assert "Prospero's Coin 1" not in empty
        assert "Prospero's Coin 2" not in empty

        # 동전 베이스 및 어픽스 풀로 마법 동전을 제작해 장착하면 실제 스탯에 반영된다.
        bases = engine.item_bases("Prospero's Coin 1")
        assert len(bases) >= 2
        assert bases[0]["allowedRarities"] == ["NORMAL", "MAGIC"]

        affix_resp = engine.call(
            "craft.affixes", craft={"base": bases[0]["name"], "rarity": "MAGIC"}
        )
        assert affix_resp["prefixes"]["limit"] == 1
        assert affix_resp["suffixes"]["limit"] == 1
        assert len(affix_resp["affixes"]) >= 250

        str_prefix = next(
            a["id"]
            for a in affix_resp["affixes"]
            if a["type"] == "Prefix" and "Strength" in a["id"]
        )
        res_suffix = next(
            a["id"]
            for a in affix_resp["affixes"]
            if a["type"] == "Suffix" and "CoalStoker" in a["id"]
        )

        before_stats = engine.evaluate(["Str", "FireResist"])["stats"]
        equipped = engine.equip(
            "Prospero's Coin 1",
            craft={
                "base": bases[0]["name"],
                "rarity": "MAGIC",
                "prefixes": [{"mod": str_prefix, "range": 1.0}],
                "suffixes": [{"mod": res_suffix, "range": 1.0}],
            },
        )
        after_stats = engine.evaluate(["Str", "FireResist"])["stats"]

        assert equipped["kind"] == "coin"
        assert equipped["active"] is True
        assert "quality" not in equipped["item"]
        assert after_stats["Str"] > before_stats["Str"]
        assert after_stats["FireResist"] > before_stats["FireResist"]

        # PoB XML 저장/재불러오기(및 Base Type Id 없는 외부 XML) 모두 동전이 보존된다.
        xml = engine.save_xml()
        root = ET.fromstring(xml)
        items_el = root.find("Items")
        assert items_el is not None
        item2 = ET.SubElement(items_el, "Item", {"id": "999"})
        item2.text = (
            "\nRarity: MAGIC\n"
            "Prospero's Coin - Coal Stoker\n"
            "Item Level: 80\n"
            "Implicits: 0\n"
            "+20 to Dexterity\n"
            "+12% to all Elemental Resistances\n"
        )
        item_set = items_el.find("ItemSet")
        assert item_set is not None
        ET.SubElement(item_set, "Slot", {"name": "Prospero's Coin 2", "itemId": "999"})
        reloaded_xml = ET.tostring(root, encoding="unicode")

        engine.load_xml(reloaded_xml)
        coin1 = engine.get_item("Prospero's Coin 1")
        coin2 = engine.get_item("Prospero's Coin 2")
        assert coin1["kind"] == "coin" and coin1["active"] is True
        assert coin1["item"]["baseName"] == "Prospero's Coin"
        assert coin2["kind"] == "coin" and coin2["active"] is True
        assert coin2["item"]["baseName"] == "Prospero's Coin"
        assert "+20 to Dexterity" in coin2["item"]["explicits"]

        # validate.describe도 동전 장착 상태에서 오류 없이 동작한다.
        prof = describe(engine)
        assert "Prospero's Coin 1" not in prof["emptySlots"]


def test_poe2_db_export_affixes_includes_coin_pool_without_leakage() -> None:
    with Engine(game="poe2") as engine:
        engine.new_build()
        exported = engine.call("db.export_affixes")
        affixes = exported["affixes"]
        coin_rows = [row for row in affixes if row["pool"] == "coin"]
        assert len(coin_rows) >= 250
        assert all(
            list(row["weights"].keys()) == ["Prospero's Coin"] for row in coin_rows
        )
        assert any(row["type"] == "Prefix" for row in coin_rows)
        assert any(row["type"] == "Suffix" for row in coin_rows)
        # 동전 베이스가 장비·모독·주얼·플라스크·부적 풀에 섞여 나오면 안 된다.
        leaked = [
            row
            for row in affixes
            if row["pool"] != "coin" and "Prospero's Coin" in row.get("weights", {})
        ]
        assert leaked == []
        item_types = {row["type"] for row in exported["itemTypes"]}
        assert "Prospero's Coin" in item_types


def test_poe2_build_file_import_maps_assassin_coin_slots() -> None:
    with Engine(game="poe2") as engine:
        engine.new_build()
        res = engine.import_poe2_build(
            {
                "class": "Shadow",
                "ascendancy": "Assassin",
                "level": 90,
                "passives": [],
                "skills": [],
                "inventory_slots": [
                    {
                        "inventory_id": "AssassinCoin1",
                        "slot_x": 0,
                        "additional_text": "Prospero's Coin - Coal Stoker\n+20 to Strength",
                    }
                ],
            }
        )
        assert res["importReport"]["rareSlotNotes"] == 1


def test_poe2_unallocated_unlock_constraint_dependent_does_not_crash_audit() -> None:
    """PoB2의 미할당 unlockConstraint 노드(예: 60267)가 선행 노드 dependents로 누출되지 않아야 한다."""
    with Engine(game="poe2") as engine:
        engine.new_build()
        engine.set_class("Shadow", "Assassin")
        engine.set_level(95)
        engine.add_skill_groups(
            [{"label": "Main", "gems": [{"name": "Spark", "level": 20, "quality": 0}]}]
        )
        # 4914는 60267(The Cup Runneth Over)의 unlockConstraint 선행 노드다.
        # 60267을 할당하지 않은 상태에서도 dependents·what_if·audit_build가 KeyError 없이 통과해야 한다.
        engine.call("tree.allocate", nodeId=4914, includePath=True)
        alloc = {n["id"]: n for n in engine.nodes(allocated=True)}
        assert 4914 in alloc
        assert 60267 not in alloc
        assert 60267 not in (alloc[4914].get("dependents") or [])

        what_if = engine.what_if(
            [{"removeNodes": [4914], "includeDependents": True}],
            stats=("TotalDPS", "TotalEHP"),
        )
        assert len(what_if["results"]) == 1

        audit = audit_build(engine)
        assert audit["branch_audit"]["tested"] >= 1
