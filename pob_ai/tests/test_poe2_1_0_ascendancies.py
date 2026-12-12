"""PoE 2 1.0 전직 패치(pob_ai/engine/lua/poe2_1_0_ascendancies.lua)와 캐릭터 문신 룬 칸 명령을
실제 PoB2 엔진으로 검증한다.

PoB2 0.24.0이 읽지 못하는 Expert Planning의 "+1 Cooldown Use"와 Way of the Stonefist의
장갑 요구치 무시만 패치가 계산하고, Fists of Stone 변환 두 줄은 계산하지 않은 줄로 남는다.
Runic Meridians와 Idolatry는 PoB2가 스스로 계산한다(골든 케이스 poe2_1_0_ascendancies.json).
"""

from __future__ import annotations

import re

import pytest

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root

_needs_poe2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="PoE 2 체크아웃이 필요합니다",
)

# 1_0 트리의 전직 노드
RUNIC_MERIDIANS = 39552  # Martial Artist: 몸에 룬을 새기는 칸 다섯
IDOLATRY = 56489  # Spirit Walker: 장비의 Idol과 그 밖의 증강 수에 비례하는 효과
STONEFIST = 39595  # Martial Artist: 장갑 능력치 요구 무시와 Fists of Stone 변환
EXPERT_PLANNING = 58418  # Infiltrator: 즉발이 아닌 쿨다운 스킬의 사용 횟수 +1

# PoB2가 모델링하지 못하고 패치도 지어내지 않는 Way of the Stonefist의 줄
FISTS_OF_STONE = [
    "Gloves you equip have their Base Type transformed to Fists of Stone while"
    " equipped, and",
    "their Explicit Modifiers are transformed into more powerful related Modifiers",
]
RUNE_SLOTS = [
    "Helmet Rune #1",
    "Body Armour Rune #1",
    "Body Armour Rune #2",
    "Gloves Rune #1",
    "Boots Rune #1",
]
RESISTS = ["FireResist", "ColdResist", "LightningResist"]
# 레벨 90 캐릭터의 기본 원소 저항: 엔드게임 페널티 -60%와 캠페인 보상 +10%
BASE_RESIST = -50


def _stored_uses(engine: Engine) -> int:
    return engine.evaluate(["StoredUses"])["stats"]["StoredUses"]


@_needs_poe2
def test_only_the_fists_of_stone_lines_stay_unmodelled(poe2_engine: Engine) -> None:
    nodes = {node["id"]: node for node in poe2_engine.nodes()}

    assert "unsupportedLines" not in nodes[EXPERT_PLANNING]
    assert nodes[STONEFIST]["unsupportedLines"] == FISTS_OF_STONE
    # PoB2가 스스로 읽는 두 노드는 패치와 상관없이 모두 계산된다.
    assert "unsupportedLines" not in nodes[RUNIC_MERIDIANS]
    assert "unsupportedLines" not in nodes[IDOLATRY]


@_needs_poe2
def test_expert_planning_adds_a_use_only_to_non_instant_cooldown_skills(
    poe2_engine: Engine,
) -> None:
    poe2_engine.set_class("Shadow", "Infiltrator")
    poe2_engine.set_level(90)
    # Frost Bomb: 0.8초 시전, 쿨다운 6초에 한 번 저장되는 주문
    poe2_engine.set_skills([{"gems": [{"name": "Frost Bomb", "level": 10}]}])
    assert _stored_uses(poe2_engine) == 1
    poe2_engine.allocate(EXPERT_PLANNING)
    assert _stored_uses(poe2_engine) == 2

    # Emergency Reload는 쿨다운이 있는 즉발(Instant) 스킬이라 사용 횟수가 늘지 않는다.
    poe2_engine.equip("Weapon 1", raw="Rarity: NORMAL\nBombard Crossbow")
    poe2_engine.set_skills([{"gems": [{"name": "Emergency Reload", "level": 10}]}])
    assert _stored_uses(poe2_engine) == 1
    poe2_engine.deallocate(EXPERT_PLANNING)
    assert _stored_uses(poe2_engine) == 1


@_needs_poe2
def test_stonefist_ignores_only_the_gloves_requirements(poe2_engine: Engine) -> None:
    poe2_engine.set_class("Monk", "Martial Artist")
    poe2_engine.set_level(90)
    poe2_engine.equip("Gloves", raw="Rarity: NORMAL\nKnightly Mitts")  # 힘 80
    poe2_engine.equip("Boots", raw="Rarity: NORMAL\nReefsteel Greaves")  # 힘 60
    before = poe2_engine.evaluate(["ReqStr"])
    assert before["stats"]["ReqStr"] == 80
    assert any("Knightly Mitts" in warning for warning in before["warnings"])

    poe2_engine.allocate(STONEFIST)
    after = poe2_engine.evaluate(["ReqStr"])
    # 장갑의 요구치만 빠지고 장화의 요구치와 경고는 남는다.
    assert after["stats"]["ReqStr"] == 60
    assert not any("Knightly Mitts" in warning for warning in after["warnings"])
    assert any("Reefsteel Greaves" in warning for warning in after["warnings"])


@_needs_poe2
def test_character_rune_slots_open_with_runic_meridians(poe2_engine: Engine) -> None:
    poe2_engine.set_class("Monk", "Martial Artist")
    poe2_engine.set_level(90)
    locked = poe2_engine.character_runes()
    assert locked["active"] is False
    assert [slot["name"] for slot in locked["slots"]] == RUNE_SLOTS
    assert all(slot["rune"] is None for slot in locked["slots"])
    with pytest.raises(EngineCommandError) as refused:
        poe2_engine.set_character_rune("Body Armour Rune #1", "Desert Rune")
    assert refused.value.code == "invalid_argument"
    assert "Runic Meridians" in refused.value.message

    poe2_engine.allocate(RUNIC_MERIDIANS)
    opened = poe2_engine.character_runes(choices=True)
    assert opened["active"] is True
    choices = {
        slot["name"]: {rune["name"] for rune in slot["choices"]}
        for slot in opened["slots"]
    }
    # 방어구 어디에나 새기는 룬과 몸통에만 새기는 룬
    assert all("Desert Rune" in names for names in choices.values())
    assert "Craiceann's Rune of Warding" in choices["Body Armour Rune #1"]
    assert "Craiceann's Rune of Warding" not in choices["Helmet Rune #1"]

    tattooed = poe2_engine.set_character_rune("Body Armour Rune #1", "Desert Rune")
    assert tattooed == {
        "name": "Body Armour Rune #1",
        "rune": "Desert Rune",
        "lines": [
            "+14% to Fire Resistance",
            "Bonded: +20 to maximum Life",
            "Bonded: +20 to maximum Mana",
        ],
    }
    poe2_engine.set_character_rune("Helmet Rune #1", "Glacial Rune")
    resists = poe2_engine.evaluate(RESISTS)["stats"]
    assert resists == {
        "FireResist": BASE_RESIST + 14,
        "ColdResist": BASE_RESIST + 14,
        "LightningResist": BASE_RESIST,
    }


@_needs_poe2
def test_character_rune_refusals_leave_the_slot_unchanged(poe2_engine: Engine) -> None:
    poe2_engine.set_class("Monk", "Martial Artist")
    poe2_engine.set_level(90)
    poe2_engine.allocate(RUNIC_MERIDIANS)
    poe2_engine.set_character_rune("Helmet Rune #1", "Glacial Rune")
    for slot, rune, code in (
        ("Helmet Rune #1", "Craiceann's Rune of Warding", "invalid_item"),
        ("Helmet Rune #1", "No Such Rune", "invalid_item"),
        ("Helmet", "Desert Rune", "invalid_argument"),
    ):
        with pytest.raises(EngineCommandError) as refused:
            poe2_engine.set_character_rune(slot, rune)
        assert refused.value.code == code
    helmet = poe2_engine.character_runes()["slots"][0]
    assert (helmet["name"], helmet["rune"]) == ("Helmet Rune #1", "Glacial Rune")

    emptied = poe2_engine.set_character_rune("Helmet Rune #1", None)
    assert emptied == {"name": "Helmet Rune #1", "rune": None, "lines": []}
    assert poe2_engine.evaluate(["ColdResist"])["stats"]["ColdResist"] == BASE_RESIST


@_needs_poe2
def test_character_runes_survive_xml_and_stop_counting_when_locked(
    poe2_engine: Engine,
) -> None:
    poe2_engine.set_class("Monk", "Martial Artist")
    poe2_engine.set_level(90)
    poe2_engine.allocate(RUNIC_MERIDIANS)
    poe2_engine.set_character_rune("Body Armour Rune #1", "Desert Rune")
    poe2_engine.set_character_rune("Body Armour Rune #2", "Desert Rune")
    xml = poe2_engine.save_xml()
    assert re.findall(r'<RuneSlot[^>]*runeName="Desert Rune"[^>]*/>', xml) == [
        '<RuneSlot runeName="Desert Rune" slotName="Body Armour Rune #1"/>',
        '<RuneSlot runeName="Desert Rune" slotName="Body Armour Rune #2"/>',
    ]

    poe2_engine.load_xml(xml, "tattooed")
    restored = poe2_engine.character_runes()["slots"]
    assert [slot["rune"] for slot in restored] == [
        None,
        "Desert Rune",
        "Desert Rune",
        None,
        None,
    ]
    fire = poe2_engine.evaluate(["FireResist"])["stats"]["FireResist"]
    assert fire == BASE_RESIST + 28

    # 칸을 여는 효과가 빠지면 새긴 룬은 남아 있어도 계산에 들어가지 않는다(PoB2 CalcSetup).
    poe2_engine.deallocate(RUNIC_MERIDIANS)
    locked = poe2_engine.character_runes()
    assert locked["active"] is False
    assert locked["slots"][1]["rune"] == "Desert Rune"
    assert poe2_engine.evaluate(["FireResist"])["stats"]["FireResist"] == BASE_RESIST


def test_character_rune_slots_exist_only_in_poe2(engine: Engine) -> None:
    with pytest.raises(EngineCommandError) as refused:
        engine.character_runes()
    assert refused.value.code == "invalid_argument"
    assert "Path of Exile 2" in refused.value.message
