"""Granted PoE 2 meta skill advice uses the live build and ordinary gem edits."""

from __future__ import annotations

import pytest

from pob_ai.engine import Engine
from pob_ai.web.sin_meta import meta_response


@pytest.fixture
def deadeye(poe2_engine: Engine) -> Engine:
    poe2_engine.set_class("Ranger", "Deadeye")
    poe2_engine.set_level(90)
    poe2_engine.set_skills([{"gems": [{"name": "Lightning Arrow"}]}])
    poe2_engine.equip("Weapon 1", raw="Rarity: NORMAL\nDualstring Bow")
    return poe2_engine


def _called_shots(engine: Engine) -> int:
    engine.allocate(59913)
    return next(
        group["index"]
        for group in engine.get_skills()["groups"]
        if group.get("source") == "Tree:59913"
    )


def test_meta_advice_previews_compatible_active_and_appends_it(deadeye: Engine) -> None:
    group = _called_shots(deadeye)
    deadeye.patch_gem(group, 2, "Charged Mark", support=True)
    before = deadeye.save_xml(), deadeye.revision
    answer = meta_response(deadeye, "en", "balanced")
    assert (deadeye.save_xml(), deadeye.revision) == before
    assert answer["intent"] == "meta" and answer["goal"] == "balanced"
    assert answer["mood"] == "recommend" and len(answer["followups"]) == 3
    assert "compatible" in answer["reply"].lower()
    cards = answer["recommendations"]
    assert 1 <= len(cards) <= 3
    allowed = {
        row["name"]
        for row in deadeye.compatible_supports(group)["compatibleActives"]
        if row["compatible"]
    }
    for card in cards:
        assert card["title"] in allowed and "Called Shots" in card["subtitle"]
        assert card["kind"] == "support" and card["canApply"]
        assert "autoApply" not in card and "dpsDeltaPct" not in card
        assert card["evidence"]["sources"] and card["evidence"]["limitations"]
        assert card["applyPayload"] == {
            "type": "patch_gem",
            "group": group,
            "index": 3,
            "support": False,
            "name": card["title"],
        }

    mark = next(card for card in cards if card["title"] == "Sniper's Mark")
    patch = mark["applyPayload"].copy()
    patch.pop("type")
    updated = deadeye.patch_gem(**patch)["groups"][group - 1]["gems"]
    assert [gem["name"] for gem in updated] == [
        "Called Shots",
        "Charged Mark",
        "Sniper's Mark",
    ]
    assert updated[-1]["support"] is False
    following = meta_response(deadeye, "ko", "dps")
    assert "호환" in following["reply"]
    assert following["recommendations"]
    for card in following["recommendations"]:
        assert card["title"] != "Sniper's Mark"
        assert card["applyPayload"]["index"] == 4


def test_non_granted_meta_and_granted_attack_are_ineligible(deadeye: Engine) -> None:
    deadeye.add_skill_groups([{"gems": [{"name": "Blasphemy"}]}])
    answer = meta_response(deadeye, "en", "balanced")
    assert answer["mood"] == "idle" and not answer["recommendations"]
    assert "granted meta skill" in answer["reply"]


def test_meta_advice_respects_character_level(deadeye: Engine) -> None:
    _called_shots(deadeye)
    deadeye.set_level(1)
    before = deadeye.save_xml(), deadeye.revision
    low = meta_response(deadeye, "en", "dps")
    assert not low["recommendations"] and "level" in low["reply"]
    assert (deadeye.save_xml(), deadeye.revision) == before


def test_first_meta_target_consumes_a_skill_slot(deadeye: Engine) -> None:
    _called_shots(deadeye)
    skills = deadeye.get_skills()
    remaining = skills["skillSlots"] - skills["usedSkillSlots"]
    deadeye.add_skill_groups([{"gems": [{"name": "Spark"}]} for _ in range(remaining)])
    no_slot = meta_response(deadeye, "en", "dps")
    assert not no_slot["recommendations"] and "slot" in no_slot["reply"]

    # One freed slot allows the first active, then the group already occupies it.
    deadeye.patch_gem(1, 1, enabled=False)
    first = meta_response(deadeye, "en", "dps")["recommendations"][0]
    payload = first["applyPayload"].copy()
    payload.pop("type")
    linked = deadeye.patch_gem(**payload)
    assert linked["usedSkillSlots"] == linked["skillSlots"]
    assert meta_response(deadeye, "en", "dps")["recommendations"]


def test_meta_advice_never_replaces_an_occupied_socket(deadeye: Engine) -> None:
    group = _called_shots(deadeye)
    for index, name in enumerate(
        [
            "Sniper's Mark",
            "Charged Mark",
            "Rapid Casting II",
            "Clarity I",
            "Cannibalism I",
        ],
        2,
    ):
        deadeye.patch_gem(group, index, name, support=index > 2)
    before = deadeye.save_xml(), deadeye.revision
    full = meta_response(deadeye, "ko", "dps")
    assert not full["recommendations"] and "빈" in full["reply"]
    assert (deadeye.save_xml(), deadeye.revision) == before
