"""웹 계층이 PoE 2 무기 세트 III를 빠짐없이 다루는지 실제 엔진으로 검증한다.

엔진의 계산·저장·잠금 처리는 test_poe2_weapon_set3.py가 맡는다. 여기서는 웹 입력 검증,
빌드 상태 전달, 스킬 그룹 세트 지정 API, 재시작 후 유지, Sin 안내와 패시브 추천,
빈 장비 슬롯 검사를 본다.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, EngineCommandError, default_poe2_repo_root
from pob_ai.web import create_app
from pob_ai.web.item_assets import ItemAssets
from pob_ai.web.localization import LocalizationCatalog
from pob_ai.web.sin_mechanic_refs import mechanic_references
from pob_ai.web.sin_tree import node_recommendations

pytestmark = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="PoE 2 체크아웃이 필요합니다",
)

# Duelist(Master at Arms) 전직 노드. 찍으면 무기 세트 III가 열린다(1_0 트리).
MANIFOLD_MASTER = 50042
# 1_0 트리에서 Duelist 시작점에 바로 붙은 두 노드와, ARMOUR_EVASION을 거쳐야 닿는 노드
ARMOUR_EVASION = 59779  # +10 to Armour, +8 to Evasion Rating
ATTACK_DAMAGE = 59915  # 10% increased Attack Damage
ATTACK_SPEED = 97  # 3% increased Attack Speed
TWO_HANDED = "Rarity: RARE\nThird Maul\nFelled Greatclub\n--------\n+10 to Strength"


def _app(root: Path) -> Any:
    def artwork(url: str, _limit: int) -> bytes:
        assert url.endswith(("base_items.min.json", "uniques.min.json")), url
        return json.dumps(
            {
                name: {
                    "name": name,
                    "release_state": "released",
                    "visual_identity": {"dds_file": f"Art/2DItems/Test/{name}.dds"},
                }
                for name in ("Arc", "Spark")
            }
        ).encode()

    def offline(_url: str) -> Any:
        raise ValueError("Test localization catalogue is offline")

    return create_app(
        session_store_dir=root / "sessions",
        engine_factory=lambda game: Engine(game=game, workers=1),
        item_assets=ItemAssets(root / "artwork", fetch_bytes=artwork),
        localization=LocalizationCatalog(root / "i18n", fetch_json=offline),
    )


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(_app(tmp_path)) as test_client:
        yield test_client


def _ok(response: Any) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    return response.json()


def _rejected(response: Any) -> None:
    assert response.status_code == 400, response.text


def _new(
    client: TestClient,
    game: str = "poe2",
    class_name: str = "Duelist",
    ascendancy: str = "Master at Arms",
    skill: str = "Spark",
) -> tuple[str, dict[str, Any]]:
    created = client.post(
        "/api/sessions/new",
        json={
            "game": game,
            "className": class_name,
            "ascendancy": ascendancy,
            "level": 90,
            "mainSkill": {"gems": [{"name": skill, "level": 20}]},
        },
    )
    assert created.status_code == 201, created.text
    state = created.json()
    return f"/api/sessions/{state['sessionId']}", state


def _export(client: TestClient, route: str) -> str:
    return _ok(client.get(route + "/export"))["xml"]


def _revision(client: TestClient, route: str) -> int:
    return _ok(client.get(route))["history"]["revision"]


def _ask(
    client: TestClient, route: str, prompt: str, *, lang: str = "ko"
) -> dict[str, Any]:
    advice = _ok(client.post(route + "/sin/ask", json={"prompt": prompt, "lang": lang}))
    assert advice["intent"] == "character", advice
    return advice


def _third_set_build(client: TestClient) -> tuple[str, dict[str, Any]]:
    """세트 III를 열고 시작 노드 하나와 주 스킬(Spark)을 세트 III에 둔 활성 세트 III 빌드."""
    route, _ = _new(client)
    _ok(client.post(route + "/tree/allocate", json={"nodeId": MANIFOLD_MASTER}))
    _ok(
        client.post(
            route + "/tree/allocate", json={"nodeId": ARMOUR_EVASION, "weaponSet": 3}
        )
    )
    _ok(client.patch(route + "/skills/1/weapon-sets", json={"weaponSets": [3]}))
    return route, _ok(client.patch(route + "/character", json={"activeWeaponSet": 3}))


def test_weapon_set_numbers_must_be_plain_integers(client: TestClient) -> None:
    route, _ = _new(client)
    xml = _export(client, route)

    # JSON의 true·실수·숫자 문자열·null을 세트 번호로 바꿔 받지 않는다(true가 세트 1이 되던 결함).
    for value in (True, False, 2.0, 2.9, "2", None, 0, 4, -1):
        _rejected(client.patch(route + "/character", json={"activeWeaponSet": value}))
    for value in (True, 1.0, "1", -1, 4):
        _rejected(
            client.post(
                route + "/tree/allocate",
                json={"nodeId": ARMOUR_EVASION, "weaponSet": value},
            )
        )
    for text in ("4", "-1", "1.0", "true"):
        _rejected(
            client.get(
                route + "/tree/node-delta",
                params={"nodeId": ARMOUR_EVASION, "weaponSet": text},
            )
        )
    for value in (True, 1.0, "1", 4):
        _rejected(
            client.post(
                route + "/tree/batch",
                json={
                    "expectedRevision": 0,
                    "ops": [
                        {
                            "action": "allocate",
                            "nodeId": ARMOUR_EVASION,
                            "weaponSet": value,
                        }
                    ],
                },
            )
        )
    bodies: tuple[dict[str, Any], ...] = (
        {"weaponSets": []},
        {"weaponSets": [1, 1]},
        {"weaponSets": [True]},
        {"weaponSets": [0]},
        {"weaponSets": [4]},
        {"weaponSets": [1.0]},
        {"weaponSets": "1"},
        {"weaponSets": [1, 2, 3, 1]},
        {},
        {"weaponSets": [1], "group": 2},
    )
    for body in bodies:
        _rejected(client.patch(route + "/skills/1/weapon-sets", json=body))

    assert _revision(client, route) == 0
    assert _export(client, route) == xml


def test_locked_third_set_is_refused_without_changing_the_build(
    client: TestClient,
) -> None:
    route, state = _new(client)
    assert state["summary"]["weaponSetCount"] == state["tree"]["weaponSetCount"] == 2
    assert state["tree"]["dormantWeaponSets"] == {}
    xml = _export(client, route)

    _rejected(client.patch(route + "/character", json={"activeWeaponSet": 3}))
    _rejected(
        client.post(
            route + "/tree/allocate", json={"nodeId": ARMOUR_EVASION, "weaponSet": 3}
        )
    )
    _rejected(
        client.post(
            route + "/tree/batch",
            json={
                "expectedRevision": 0,
                "ops": [
                    {"action": "allocate", "nodeId": ARMOUR_EVASION, "weaponSet": 3}
                ],
            },
        )
    )
    # 미리보기는 오류 대신 닿을 수 없는 이유를 돌려준다.
    preview = _ok(
        client.get(
            route + "/tree/node-delta",
            params={"nodeId": ARMOUR_EVASION, "weaponSet": 3},
        )
    )
    assert preview["reachable"] is False and not preview["deltas"]
    assert "Manifold Master" in preview["reason"]
    _rejected(client.patch(route + "/skills/1/weapon-sets", json={"weaponSets": [3]}))

    assert _revision(client, route) == 0
    assert _export(client, route) == xml


def test_poe1_keeps_two_swaps_without_weapon_set_passives(
    client: TestClient, engine: Engine
) -> None:
    engine.set_class("Witch")
    nearest = min(
        (node for node in engine.nodes() if node.get("pathDist")),
        key=lambda node: (node["pathDist"], node["id"]),
    )["id"]
    route, state = _new(client, "poe1", "Witch", "Elementalist", "Arc")
    assert "dormantWeaponSets" not in state["tree"]
    assert "weaponSetCount" not in state["tree"]
    xml = _export(client, route)

    _rejected(client.patch(route + "/character", json={"activeWeaponSet": 3}))
    _rejected(
        client.post(route + "/tree/allocate", json={"nodeId": nearest, "weaponSet": 1})
    )
    _rejected(client.patch(route + "/skills/1/weapon-sets", json={"weaponSets": [1]}))
    assert _export(client, route) == xml
    # PoE 1의 무기 교체(세트 2)는 그대로 쓸 수 있다.
    swapped = _ok(client.patch(route + "/character", json={"activeWeaponSet": 2}))
    assert swapped["summary"]["activeWeaponSet"] == 2


def test_unlocked_third_set_reaches_tree_items_skills_and_validation(
    client: TestClient,
) -> None:
    route, _ = _new(client)
    unlocked = _ok(
        client.post(route + "/tree/allocate", json={"nodeId": MANIFOLD_MASTER})
    )
    assert unlocked["summary"]["weaponSetCount"] == 3
    assert unlocked["tree"]["weaponSetCount"] == 3

    placed = _ok(
        client.post(
            route + "/tree/allocate", json={"nodeId": ARMOUR_EVASION, "weaponSet": 3}
        )
    )
    assert placed["tree"]["weaponSets"] == {str(ARMOUR_EVASION): 3}
    assert placed["tree"]["points"]["weaponSet3Used"] == 1

    # 세트 III 노드를 지나는 다음 노드의 미리보기와 배치 할당
    preview = _ok(
        client.get(
            route + "/tree/node-delta", params={"nodeId": ATTACK_SPEED, "weaponSet": 3}
        )
    )
    assert preview["reachable"] is True and preview["reason"] is None
    assert preview["pathIds"] == [ATTACK_SPEED]
    batch = _ok(
        client.post(
            route + "/tree/batch",
            json={
                "expectedRevision": placed["history"]["revision"],
                "ops": [{"action": "allocate", "nodeId": ATTACK_SPEED, "weaponSet": 3}],
            },
        )
    )
    assert batch["tree"]["weaponSets"] == {
        str(ARMOUR_EVASION): 3,
        str(ATTACK_SPEED): 3,
    }

    # 활성 세트 III의 빈 무기 칸은 빈 장비로 검사된다.
    switched = _ok(client.patch(route + "/character", json={"activeWeaponSet": 3}))
    assert switched["summary"]["activeWeaponSet"] == 3
    assert switched["tree"]["activeWeaponSet"] == 3
    empty = set(switched["validation"]["emptySlots"])
    assert {"Weapon 1 Set 3", "Weapon 2 Set 3"} <= empty
    assert not {"Weapon 1", "Weapon 2", "Weapon 1 Swap", "Weapon 2 Swap"} & empty

    # 세트 III 주무기 칸의 양손 무기는 같은 세트의 보조 무기 칸을 채운 것으로 본다.
    armed = _ok(
        client.post(
            route + "/items/equip", json={"slot": "Weapon 1 Set 3", "raw": TWO_HANDED}
        )
    )
    empty = set(armed["validation"]["emptySlots"])
    assert not {"Weapon 1 Set 3", "Weapon 2 Set 3"} & empty

    bases = _ok(client.get(route + "/items/Weapon 2 Set 3/bases"))
    assert bases["slotMeta"]["mainHandSlot"] == "Weapon 1 Set 3"


def test_skill_group_weapon_sets_endpoint_edits_undoes_and_guards_owner(
    client: TestClient,
) -> None:
    route, state = _new(client)
    _ok(client.post(route + "/tree/allocate", json={"nodeId": MANIFOLD_MASTER}))
    before = _ok(client.get(route))["skills"]["groups"][0]["weaponSets"]

    assigned = _ok(
        client.patch(
            route + "/skills/1/weapon-sets",
            json={"weaponSets": [3], "expectedRevision": _revision(client, route)},
        )
    )
    sets = assigned["skills"]["groups"][0]["weaponSets"]
    assert sets["configured"] == sets["effective"] == [3]
    assert sets.get("inactiveReason") is None
    assert assigned["history"]["undoAction"] == "skills.weaponSets"
    # 주 스킬 그룹이 세트 III에 묶이면 화면의 세트와 상관없이 세트 III로 계산한다.
    assert assigned["summary"]["activeWeaponSet"] == 1
    assert assigned["summary"]["calculationWeaponSet"] == 3

    visitor = TestClient(client.app)
    denied = visitor.patch(route + "/skills/1/weapon-sets", json={"weaponSets": [1]})
    assert denied.status_code == 403, denied.text
    assert denied.json()["code"] == "session_read_only"

    undone = _ok(client.post(route + "/undo", json={}))
    assert undone["skills"]["groups"][0]["weaponSets"] == before


def test_relocking_parks_third_set_choices_and_reports_them(client: TestClient) -> None:
    route, state = _third_set_build(client)
    assert state["tree"]["weaponSets"] == {str(ARMOUR_EVASION): 3}

    locked = _ok(
        client.post(route + "/tree/deallocate", json={"nodeId": MANIFOLD_MASTER})
    )
    assert locked["summary"]["weaponSetCount"] == locked["tree"]["weaponSetCount"] == 2
    assert (
        locked["summary"]["activeWeaponSet"] == locked["tree"]["activeWeaponSet"] == 1
    )
    assert locked["tree"]["weaponSets"] == {}
    assert locked["tree"]["dormantWeaponSets"] == {str(ARMOUR_EVASION): 3}
    assert locked["tree"]["points"]["weaponSet3Used"] == 0
    spark = locked["skills"]["groups"][0]["weaponSets"]
    assert spark["configured"] == [3]
    assert spark["inactiveReason"] == "weapon_set_locked"

    reopened = _ok(
        client.post(route + "/tree/allocate", json={"nodeId": MANIFOLD_MASTER})
    )
    assert reopened["tree"]["weaponSets"] == {str(ARMOUR_EVASION): 3}
    assert reopened["tree"]["dormantWeaponSets"] == {}


def test_third_set_survives_a_server_restart(tmp_path: Path) -> None:
    with TestClient(_app(tmp_path)) as first:
        route, built = _third_set_build(first)
        owner = dict(first.cookies)
        xml = _export(first, route)
    assert built["summary"]["activeWeaponSet"] == 3

    with TestClient(_app(tmp_path), cookies=owner) as second:
        assert _export(second, route) == xml
        # 편집은 저장된 XML에서 엔진을 다시 연다.
        edited = _ok(second.patch(route + "/character", json={"level": 89}))
    assert edited["summary"]["level"] == 89
    assert (
        edited["summary"]["activeWeaponSet"] == edited["tree"]["activeWeaponSet"] == 3
    )
    assert edited["summary"]["weaponSetCount"] == edited["tree"]["weaponSetCount"] == 3
    assert edited["tree"]["weaponSets"] == {str(ARMOUR_EVASION): 3}
    assert edited["skills"]["groups"][0]["weaponSets"]["configured"] == [3]


def test_sin_offers_the_third_set_only_once_it_is_open(client: TestClient) -> None:
    route, _ = _new(client)
    xml = _export(client, route)

    locked = _ask(client, route, "무기 세트 3으로 바꿔줘")
    assert "Manifold Master" in locked["reply"] and not locked["recommendations"]
    english = _ask(client, route, "switch to weapon set 3", lang="en")
    assert "Manifold Master" in english["reply"] and not english["recommendations"]
    assert "1 또는 2" in _ask(client, route, "무기 세트 4로 바꿔줘")["reply"]
    assert _export(client, route) == xml

    _ok(client.post(route + "/tree/allocate", json={"nodeId": MANIFOLD_MASTER}))
    advice = _ask(client, route, "무기 세트 3으로 바꿔줘")
    (card,) = advice["recommendations"]
    assert card["canApply"] is True and card["autoApply"] is True
    assert card["applyPayload"] == {"type": "patch_character", "activeWeaponSet": 3}
    applied = _ok(client.patch(route + "/character", json={"activeWeaponSet": 3}))
    assert applied["summary"]["activeWeaponSet"] == 3
    assert "1, 2, 3" in _ask(client, route, "무기 세트 4로 바꿔줘")["reply"]


def _duelist_spark(engine: Engine) -> None:
    engine.set_class("Duelist", "Master at Arms")
    engine.set_level(90)
    engine.set_skills([{"gems": [{"name": "Spark"}]}])


def test_tree_advice_keeps_refunds_with_third_set_points(poe2_engine: Engine) -> None:
    _duelist_spark(poe2_engine)
    poe2_engine.set_config({"conditionEnemyShocked": True, "ShockStacks": 1})
    apocalypse = next(
        node["id"]
        for node in poe2_engine.nodes(types=["Notable"])
        if node["name"] == "Apocalypse"
    )
    poe2_engine.allocate(apocalypse)
    poe2_engine.allocate(MANIFOLD_MASTER)
    allocated = {node["id"] for node in poe2_engine.nodes(allocated=True)}
    third = next(n for n in (ARMOUR_EVASION, ATTACK_DAMAGE) if n not in allocated)
    poe2_engine.allocate(third, weapon_set=3)
    assert poe2_engine.summary()["points"]["weaponSet3Used"] == 1
    comparison = poe2_engine.what_if(
        [{"removeNodes": [apocalypse]}], stats=["CombinedDPS"]
    )
    assert (
        comparison["results"][0]["stats"]["CombinedDPS"]
        > comparison["base"]["stats"]["CombinedDPS"]
    )

    # 세트 III 포인트도 지불된 포인트다. 빠뜨리면 회수 추천이 통째로 꺼진다.
    cards = node_recommendations(poe2_engine, "dps", "en", limit=100)
    moves = {(card["applyPayload"]["type"], card["nodeId"]) for card in cards}
    assert ("deallocate_node", apocalypse) in moves


def _duelist_earthquake(engine: Engine) -> None:
    engine.set_class("Duelist", "Master at Arms")
    engine.set_level(90)
    engine.equip("Weapon 1", raw="Rarity: NORMAL\nFelled Greatclub")
    engine.set_skills([{"gems": [{"name": "Earthquake", "level": 20}]}])


def _unmeasurable(engine: Engine) -> set[int]:
    return {node["id"] for node in engine.nodes() if node.get("whatIfUnsupported")}


def test_tree_advice_leaves_out_unassigned_weapon_masteries(
    poe2_engine: Engine,
) -> None:
    _duelist_earthquake(poe2_engine)
    # 무료 무기 숙련은 찍을 때 세트를 골라야 해서 엔진이 추가 측정을 거절한다.
    masteries = {
        node["id"]
        for node in poe2_engine.nodes(allocated=False)
        if node.get("isWeaponMastery")
    }
    assert masteries
    assert masteries == _unmeasurable(poe2_engine)

    cards = node_recommendations(poe2_engine, "dps", "en", limit=100)
    assert cards
    assert all(masteries.isdisjoint(card["pathIds"]) for card in cards)


def test_tree_advice_skips_parked_third_set_nodes(poe2_engine: Engine) -> None:
    _duelist_earthquake(poe2_engine)
    poe2_engine.allocate(MANIFOLD_MASTER)
    poe2_engine.allocate(ARMOUR_EVASION, weapon_set=3)
    poe2_engine.deallocate(MANIFOLD_MASTER)
    parked = poe2_engine.allocated_tree()["dormantWeaponSets"]
    assert parked == {str(ARMOUR_EVASION): 3}
    # 남은 세트 III 지정 때문에 엔진은 이 노드의 일반 할당을 거절하고, 이 노드와 이 지정을
    # 되살릴 Manifold Master를 잴 수 없다고 표시한다. 이 노드를 지나는 경로도 잴 수 없다.
    unmeasurable = _unmeasurable(poe2_engine)
    assert {ARMOUR_EVASION, MANIFOLD_MASTER} <= unmeasurable
    with pytest.raises(EngineCommandError) as refused:
        poe2_engine.allocate(ARMOUR_EVASION)
    assert refused.value.code == "invalid_argument"
    with pytest.raises(EngineCommandError) as unmeasured:
        poe2_engine.what_if(
            [{"addNodes": [ATTACK_SPEED], "includePath": True}], stats=["CombinedDPS"]
        )
    assert unmeasured.value.code == "unsupported_what_if"

    cards = node_recommendations(poe2_engine, "dps", "en", limit=100)
    assert cards
    assert all(unmeasurable.isdisjoint(card["pathIds"]) for card in cards)


def test_mechanic_references_follow_the_calculated_weapon_set(
    poe2_engine: Engine,
) -> None:
    _duelist_spark(poe2_engine)
    poe2_engine.allocate(MANIFOLD_MASTER)
    poe2_engine.allocate(ATTACK_DAMAGE, weapon_set=1)
    poe2_engine.allocate(ARMOUR_EVASION, weapon_set=3)
    poe2_engine.set_group_weapon_sets(1, [3])
    poe2_engine.set_weapon_set(1)
    summary = poe2_engine.summary()
    assert (summary["activeWeaponSet"], summary["calculationWeaponSet"]) == (1, 3)

    entries = {
        "Armour": {"termEn": "Armour", "aliasesEn": ["Armour"], "autoMatch": True},
        "AttackDamage": {
            "termEn": "Attack Damage",
            "aliasesEn": ["Attack Damage"],
            "autoMatch": True,
        },
    }
    references = mechanic_references(poe2_engine, list(entries), entries)
    # PoB은 주 스킬 그룹이 정한 세트 III의 패시브만 계산에 넣는다.
    assert references["Armour"].sources["tree"] == ["Armour and Evasion"]
    assert references["AttackDamage"].sources["tree"] == []
