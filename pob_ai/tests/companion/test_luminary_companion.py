"""정식 파티 탭, 루미너리 패시브와 두 빌드의 독립 재수입을 실제 워커로 확인한다."""

from xml.etree import ElementTree as ET

import pytest

from pob_ai.companion import (
    CompanionError,
    CompanionOptions,
    MercenaryRules,
    measure_pair,
    optimize_companion,
    start_actor,
)
from pob_ai.engine import Engine
from pob_ai.companion.equipment import gear_options


def simple(engine: Engine, name: str, skill: str) -> None:
    engine.new_build(name)
    engine.set_level(90)
    engine.set_skills([{"gems": [{"name": skill, "level": 10}]}])
    engine.set_config({"enemyIsBoss": "Pinnacle", "DisableEHPGainOnBlock": True})


def test_catalogue_keeps_parsed_radius_for_the_two_actor_search(engine: Engine) -> None:
    simple(engine, "radius shortlist", "Flame Link")
    engine.equip("Weapon 1", craft={"base": "Sage Wand"})
    options = gear_options(engine, ["Weapon 1", "Helmet", "Ring 1"], leader=True)
    titles = {
        s: {r["unique"] for r in rows if "unique" in r} for s, rows in options.items()
    }
    assert "Wreath of Phrecia" in titles["Helmet"]
    assert "Eclipse Solaris" in titles["Weapon 1"]
    assert "Corona Solaris" not in titles["Weapon 1"]
    assert "Lori's Lantern" in titles["Ring 1"]
    engine.set_party({})
    before = engine.party_export()["lightRadius"]
    engine.equip("Ring 1", unique="Lori's Lantern")
    ring = engine.get_item("Ring 1")["item"]
    assert ring["unsupportedLines"] and engine.party_export()["lightRadius"] > before


def test_golden_glory_uses_signed_radius_and_preserves_native_party_channels() -> None:
    with Engine(workers=1) as leader, Engine(workers=1) as merc:
        simple(leader, "leader", "Flame Link")
        leader.set_class("Scion", "Luminary")
        leader.allocate(46479)
        leader.set_config({}, custom_mods="Flame Link has 20% increased Buff Effect")
        simple(merc, "merc", "Arc")
        first = measure_pair(leader, merc)
        assert first["linkEffect"] == 120
        leader.allocate(31517)
        normal = measure_pair(leader, merc)
        leader.equip("Ring 1", unique="Lori's Lantern")
        bright = measure_pair(leader, merc)
        assert bright["lightRadius"] > normal["lightRadius"]
        assert bright["linkEffect"] == pytest.approx(120 + bright["lightRadius"] / 2)
        assert bright["mercenary"]["CombinedDPS"] > normal["mercenary"]["CombinedDPS"]
        leader.set_config(
            {},
            custom_mods="100% reduced Light Radius\nFlame Link has 20% increased Buff Effect",
        )
        dim = measure_pair(leader, merc)
        assert dim["lightRadius"] < 0
        assert dim["linkEffect"] == pytest.approx(bright["linkEffect"] - 50)
        assert dim["mercenary"]["CombinedDPS"] < bright["mercenary"]["CombinedDPS"]
        for name, key in (
            ("Destructive Link", "MainHand.CritChance="),
            ("Protective Link", "BlockChance="),
        ):
            leader.change_gem(1, 1, name, level=10)
            split = measure_pair(leader, merc)
            assert split["link"] == name
            text = leader.party_export()["buffs"]
            assert key in text["PartyMemberStats"] and name in text["Link Skills"]
        assert (
            ET.fromstring(leader.save_xml()).find("./Import[@exportParty='true']")
            is not None
        )
        assert leader.party_export()["buffs"] == leader.party_export()["buffs"]


def test_slot_unlocks_per_unique_damage_and_both_bodyguard_branches() -> None:
    with Engine(workers=1) as leader, Engine(workers=1) as merc:
        simple(leader, "leader", "Flame Link")
        leader.set_class("Scion", "Luminary")
        leader.allocate(25944)
        if not any(n["id"] == 43645 for n in leader.nodes(allocated=True)):
            leader.allocate(43645)
        simple(merc, "merc", "Arc")
        merc.equip("Ring 1", unique="Lori's Lantern")
        merc.equip("Ring 2", unique="Le Heup of All")
        merc.equip(
            "Body Armour", raw="Rarity: RARE\nSurvey\nSimple Robe\n+80 to maximum Life"
        )
        pair = measure_pair(leader, merc, permanent_less_damage=20)
        assert {"Ring 1", "Ring 2", "Weapon 1", "Weapon 2"} <= set(pair["uniqueSlots"])
        assert pair["moreDamageFromUniques"] == 16 and set(pair["uniques"]) == {
            "Ring 1",
            "Ring 2",
        }
        assert merc.get_item("Body Armour")["item"]["rarity"] == "RARE"
        mods = [s for s in pair["modifiers"] if "more Damage" not in s]
        merc.set_party(leader.party_export()["buffs"], modifiers=mods)
        # PoB는 피해 범위를 중간 단계에서 반올림한다. 원래 엔진의 단일 16% 증폭과 대조한다.
        native = merc.what_if(
            [{"extraMods": ["16% more Damage"]}, {"extraMods": ["8% more Damage"]}],
            stats=["CombinedDPS"],
        )
        separate = [row["stats"]["CombinedDPS"] for row in native["results"]]
        assert pair["mercenary"]["CombinedDPS"] == pytest.approx(separate[0])
        assert separate[0] > separate[1]
        merc.equip("Body Armour", unique="Tabula Rasa")
        with pytest.raises(CompanionError, match="Body Armour"):
            measure_pair(leader, merc)
        merc.unequip("Body Armour")
        leader.allocate(1564)
        protected = measure_pair(leader, merc)
        assert (
            protected["hitTransfer"]
            == protected["leader"]["RadianceSentinelAllyDamageMitigation"]
            == 20
        )
        assert (
            protected["transferPool"]
            == protected["mercenary"]["Life"]
            == protected["leader"]["TotalRadianceSentinelLife"]
        )
        leader.equip("Body Armour", unique="Kaom's Heart")
        lower = measure_pair(leader, merc)
        assert (
            lower["hitTransfer"] == 0
            and lower["recoup"] == lower["mercenary"]["LifeRecoup"] == 40
        )
        assert lower["leader"].get("TotalRadianceSentinelLife", 0) == 0
        rules = MercenaryRules.from_nodes(
            leader.nodes(allocated=True, ascendancy="Luminary")
        )
        assert "Body Armour" not in rules.unique_slots


def test_mercenary_aura_and_taunt_are_shared_only_from_mercenary() -> None:
    with Engine(workers=1) as leader, Engine(workers=1) as merc:
        simple(leader, "leader", "Flame Link")
        leader.set_class("Scion", "Luminary")
        leader.allocate(46479)
        simple(merc, "merc", "Arc")
        merc.add_skill_groups([{"gems": [{"name": "Vitality", "level": 8}]}])
        before = measure_pair(leader, merc)
        leader.allocate(56292)
        after = measure_pair(leader, merc)
        assert after["auraEffect"] == 50 and after["enemyTaunted"]
        assert "Vitality\n150" in merc.party_export()["buffs"]["Aura"]
        assert (
            after["leader"]["LifeRegenRecovery"] > before["leader"]["LifeRegenRecovery"]
        )
        assert "Luminary Mercenary Taunt" in leader.save_xml()
        assert "Luminary Mercenary Taunt" not in merc.party_export()["buffs"].get(
            "EnemyMods", ""
        )


def test_joint_search_replays_both_codes_in_one_independent_worker() -> None:
    with Engine(workers=1) as leader, Engine(workers=1) as merc:
        start_actor(leader, leader=True)
        start_actor(merc, leader=False)
        merc.equip("Body Armour", unique="Tabula Rasa")
        merc.equip("Flask 1", unique="Atziri's Promise")
        result = optimize_companion(
            leader,
            merc,
            CompanionOptions(
                max_trials=12, require_safe_link=True, permanent_less_damage=25
            ),
        )
        assert (
            result["sustainable"]
            and result["linkDeathSafe"]
            and result["ascendancyPoints"] <= 8
        )
        assert set(result["repairedSlots"]) == {"Body Armour", "Flask 1"}
        assert result["score"] > result["baselineScore"]
        assert any(row.get("accepted") for row in result["trials"])
        assert all(
            "\n" not in result[k] and "\r" not in result[k]
            for k in ("leader_code", "mercenary_code")
        )
    with Engine(workers=1) as solo:
        for actor in ("mercenary", "leader"):
            solo.import_code(result[actor + "_code"])
            stats = result[actor]
            assert solo.evaluate(list(stats))["stats"] == pytest.approx(stats)
            xml = ET.fromstring(solo.save_xml())
            assert xml.find("./Import[@exportParty='true']") is not None
            if actor == "mercenary":
                assert (
                    xml.find("./Party/ImportedBuffs[@name='Link Skills']") is not None
                )
                assert solo.get_item("Body Armour")["item"]["rarity"] == "RARE"
