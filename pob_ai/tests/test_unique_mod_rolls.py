"""고유 아이템 개별 가변 롤(`rollLines` / `mod_rolls` / `modRolls`) 엔진·웹 API 통합 검증."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.web import create_app

_NEEDS_POE2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="requires the native PoE2 checkout",
)


@_NEEDS_POE2
def test_poe2_apron_of_emiran_roll_lines_and_stat_recalculation() -> None:
    """PoE2 고유 갑옷 Apron of Emiran의 개별 롤 변경 시 로컬 방어구 수치와 캐릭터 민첩이 즉시 갱신된다."""
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        base_stats = engine.evaluate()["stats"]
        base_dex = base_stats["Dex"]

        equipped = engine.equip("Body Armour", unique="Apron of Emiran")
        item = equipped["item"]
        assert item is not None
        roll_lines = item["rollLines"]
        assert len(roll_lines) == 3
        assert (
            roll_lines[0]["appliedLine"] == "125% increased Evasion and Energy Shield"
        )
        assert roll_lines[1]["appliedLine"] == "+15 to Dexterity"
        evasion_mid = item["properties"]["evasion"]

        detail = engine.get_item("Body Armour")["item"]
        mid_dex = engine.evaluate()["stats"]["Dex"]
        assert mid_dex == pytest.approx(base_dex + 15)

        updated = engine.equip(
            "Body Armour",
            raw=detail["raw"],
            mod_rolls=[
                {"section": "explicit", "index": 1, "range": 1.0},
                {"section": "explicit", "index": 2, "range": 1.0},
            ],
        )
        updated_item = updated["item"]
        updated_rolls = updated_item["rollLines"]
        assert (
            updated_rolls[0]["appliedLine"]
            == "150% increased Evasion and Energy Shield"
        )
        assert updated_rolls[1]["appliedLine"] == "+20 to Dexterity"
        assert (
            updated_rolls[2]["appliedLine"] == "50% reduced Duration of Bleeding on You"
        )
        assert updated_item["properties"]["evasion"] > evasion_mid

        max_dex = engine.evaluate()["stats"]["Dex"]
        assert max_dex == pytest.approx(base_dex + 20)


@_NEEDS_POE2
def test_poe2_fixed_text_unique_catalog_match_and_legacy_rejection() -> None:
    """고정 수치로 가져온 고유 아이템은 카탈로그 범위 내일 때만 롤 복원·조정이 가능하고, 레거시 수치는 오매칭하지 않는다."""
    fixed_raw = (
        "Rarity: UNIQUE\n"
        "Apron of Emiran\n"
        "Hermit Garb\n"
        "Quality: 20\n"
        "Implicits: 0\n"
        "120% increased Evasion and Energy Shield\n"
        "+18 to Dexterity\n"
        "44% reduced Duration of Bleeding on You\n"
        "Bleeding you inflict is Aggravated"
    )
    legacy_raw = (
        "Rarity: UNIQUE\n"
        "Apron of Emiran\n"
        "Hermit Garb\n"
        "Quality: 20\n"
        "Implicits: 0\n"
        "120% increased Evasion and Energy Shield\n"
        "+25 to Dexterity\n"
        "44% reduced Duration of Bleeding on You\n"
        "Bleeding you inflict is Aggravated"
    )
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        fixed_slot = engine.equip("Body Armour", raw=fixed_raw)
        roll_lines = fixed_slot["item"]["rollLines"]
        assert len(roll_lines) == 3
        assert all(rl.get("fromCatalogue") is True for rl in roll_lines)
        dex_roll = next(rl for rl in roll_lines if rl["index"] == 2)
        assert dex_roll["range"] == pytest.approx(0.8)
        assert dex_roll["appliedLine"] == "+18 to Dexterity"

        detail = engine.get_item("Body Armour")["item"]
        edited = engine.equip(
            "Body Armour",
            raw=detail["raw"],
            mod_rolls=[{"section": "explicit", "index": 2, "range": 0.0}],
        )
        edited_dex = next(rl for rl in edited["item"]["rollLines"] if rl["index"] == 2)
        assert edited_dex["appliedLine"] == "+10 to Dexterity"

        legacy_slot = engine.equip("Body Armour", raw=legacy_raw)
        legacy_indices = {rl["index"] for rl in legacy_slot["item"]["rollLines"]}
        assert 2 not in legacy_indices


@_NEEDS_POE2
def test_poe2_mod_rolls_preserve_runes_and_quality() -> None:
    """PoE2 룬 소켓·퀄리티가 적용된 고유 아이템의 롤만 변경해도 기존 룬과 퀄리티가 유지된다."""
    with Engine(game="poe2", workers=1) as engine:
        engine.new_build()
        engine.equip(
            "Body Armour",
            unique="Apron of Emiran",
            rune_sockets=2,
            runes=["Desert Rune", "None"],
        )
        detail = engine.get_item("Body Armour")["item"]
        edited = engine.equip(
            "Body Armour",
            raw=detail["raw"],
            mod_rolls=[{"section": "explicit", "index": 2, "range": 1.0}],
        )
        item = edited["item"]
        assert item["runeSockets"] == 2
        assert item["runes"] == ["Desert Rune", "None"]
        assert item["quality"] == detail["quality"]
        assert (
            next(rl for rl in item["rollLines"] if rl["index"] == 2)["appliedLine"]
            == "+20 to Dexterity"
        )


def test_poe1_unique_mod_rolls_and_multi_range() -> None:
    """PoE1 고유 아이템(다중 범위 포함)의 개별 롤 조회·변경을 검증한다."""
    with Engine(game="poe1", workers=1) as engine:
        engine.new_build()
        equipped = engine.equip("Ring 1", unique="Blackheart")
        item = equipped["item"]
        assert item is not None
        roll_lines = item["rollLines"]
        assert roll_lines
        phys_roll = next(rl for rl in roll_lines if "Adds " in rl["line"])
        assert len(phys_roll["ranges"]) == 2

        detail = engine.get_item("Ring 1")["item"]
        updated = engine.equip(
            "Ring 1",
            raw=detail["raw"],
            mod_rolls=[
                {
                    "section": phys_roll["section"],
                    "index": phys_roll["index"],
                    "range": 1.0,
                }
            ],
        )
        updated_phys = next(
            rl
            for rl in updated["item"]["rollLines"]
            if rl["section"] == phys_roll["section"]
            and rl["index"] == phys_roll["index"]
        )
        assert updated_phys["appliedLine"] == updated_phys["maxLine"]
        assert updated_phys["range"] == pytest.approx(1.0)


def test_web_api_unique_mod_rolls_and_validation() -> None:
    """웹 API `/items/equip`이 유효한 modRolls를 반영하고 잘못된 요청은 400으로 거부한다."""
    with TestClient(create_app()) as client:
        created = client.post("/api/sessions/new", json={"game": "poe1", "level": 90})
        assert created.status_code == 201, created.text
        sid = created.json()["sessionId"]

        equipped = client.post(
            f"/api/sessions/{sid}/items/equip",
            json={"slot": "Ring 1", "unique": "Blackheart"},
        )
        assert equipped.status_code == 200, equipped.text
        detail = client.get(f"/api/sessions/{sid}/items/Ring%201").json()["slot"][
            "item"
        ]
        roll_line = detail["rollLines"][0]

        updated = client.post(
            f"/api/sessions/{sid}/items/equip",
            json={
                "slot": "Ring 1",
                "raw": detail["raw"],
                "modRolls": [
                    {
                        "section": roll_line["section"],
                        "index": roll_line["index"],
                        "range": 1.0,
                    }
                ],
            },
        )
        assert updated.status_code == 200, updated.text
        ring = next(s["item"] for s in updated.json()["slots"] if s["name"] == "Ring 1")
        assert ring["rollLines"][0]["appliedLine"] == ring["rollLines"][0]["maxLine"]

        for bad_payload in (
            [{"section": "crafted", "index": 1, "range": 0.5}],
            [{"section": "explicit", "index": 0, "range": 0.5}],
            [{"section": "explicit", "index": 1, "range": 1.5}],
            [{"section": "explicit", "index": 1, "range": -0.1}],
        ):
            bad = client.post(
                f"/api/sessions/{sid}/items/equip",
                json={"slot": "Ring 1", "raw": detail["raw"], "modRolls": bad_payload},
            )
            assert bad.status_code == 400
