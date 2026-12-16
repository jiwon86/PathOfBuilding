"""PoE 2 장비 룬과 무술가 '룬 경락(Runic Meridians)' 캐릭터 문신 룬 웹 API 테스트."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.web import create_app
from pob_ai.web.item_assets import ItemAssets
from pob_ai.web.localization import LocalizationCatalog

_needs_poe2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="PoE 2 체크아웃이 필요합니다",
)
RUNIC_MERIDIANS_NODE_ID = 39552


def _offline_app(root: Path) -> Any:
    def artwork(_url: str, _limit: int) -> bytes:
        return json.dumps({}).encode()

    def offline(_url: str) -> Any:
        raise ValueError("offline test i18n")

    return create_app(
        session_store_dir=root / "sessions",
        engine_factory=lambda game: Engine(game=game, workers=1),
        item_assets=ItemAssets(root / "artwork", fetch_bytes=artwork),
        localization=LocalizationCatalog(root / "i18n", fetch_json=offline),
    )


@_needs_poe2
def test_equipped_helmet_rune_choices_expose_limit_text(tmp_path: Path) -> None:
    with TestClient(_offline_app(tmp_path)) as client:
        created = client.post("/api/sessions/new", json={"game": "poe2"})
        assert created.status_code == 201, created.text
        items = f"/api/sessions/{created.json()['sessionId']}/items"
        equipped = client.post(
            f"{items}/equip",
            json={
                "slot": "Helmet",
                "craft": {"base": "Twig Circlet", "prefixes": [], "suffixes": []},
                "runeSockets": 1,
            },
        )
        assert equipped.status_code == 200, equipped.text
        detail = client.get(f"{items}/Helmet")
        assert detail.status_code == 200, detail.text
        runes = detail.json()["availableRunes"]["runes"]
        choices = {rune["name"]: rune for rune in runes}
        assert choices["Amanamu's Gaze"]["limit"] == "Limited to: 1"
        assert "limit" not in choices["Desert Rune"]


@_needs_poe2
def test_poe2_character_runes_web_api_roundtrip(tmp_path: Path) -> None:
    """룬 경락 할당 전후 캐릭터 문신 룬 조회·장착·해제 및 원소 저항 반영을 검증한다."""
    app = _offline_app(tmp_path)
    with TestClient(app) as client:
        created = client.post(
            "/api/sessions/new",
            json={
                "game": "poe2",
                "className": "Monk",
                "ascendancy": "Martial Artist",
                "level": 90,
            },
        )
        assert created.status_code == 201, created.text
        state = created.json()
        sid = state["sessionId"]

        # 룬 경락 미할당 상태: characterRunes.active는 False, 장착 시도는 400 거절
        assert state["characterRunes"]["active"] is False
        assert len(state["characterRunes"]["slots"]) == 5
        locked_set = client.post(
            f"/api/sessions/{sid}/items/character-runes",
            json={"slot": "Body Armour Rune #1", "rune": "Desert Rune"},
        )
        assert locked_set.status_code == 400

        # 룬 경락(#39552) 할당 후 5칸 활성화
        alloc = client.post(
            f"/api/sessions/{sid}/tree/allocate",
            json={"nodeId": RUNIC_MERIDIANS_NODE_ID},
        )
        assert alloc.status_code == 200, alloc.text
        alloc_state = alloc.json()
        assert alloc_state["characterRunes"]["active"] is True
        base_fire = alloc_state["stats"]["FireResist"]

        # GET /items/character-runes (선택지 포함) — {slot:path}에 가로채이지 않아야 함
        choices_res = client.get(f"/api/sessions/{sid}/items/character-runes")
        assert choices_res.status_code == 200, choices_res.text
        choices_data = choices_res.json()
        assert choices_data["active"] is True
        body_slot = next(
            s for s in choices_data["slots"] if s["name"] == "Body Armour Rune #1"
        )
        choices = {rune["name"]: rune for rune in body_slot["choices"]}
        assert choices["Craiceann's Rune of Warding"]["limit"] == "Limited to: 1"
        assert "limit" not in choices["Desert Rune"]

        # 사막 룬 문신 장착 -> 화염 저항 +14% 반영
        equipped = client.post(
            f"/api/sessions/{sid}/items/character-runes",
            json={"slot": "Body Armour Rune #1", "rune": "Desert Rune"},
        )
        assert equipped.status_code == 200, equipped.text
        eq_state = equipped.json()
        assert eq_state["stats"]["FireResist"] == base_fire + 14
        eq_body = next(
            s
            for s in eq_state["characterRunes"]["slots"]
            if s["name"] == "Body Armour Rune #1"
        )
        assert eq_body["rune"] == "Desert Rune"
        assert eq_body["lines"]

        # 비소유자 쿠키 없는 클라이언트는 403 거절
        anon = TestClient(app)
        denied = anon.post(
            f"/api/sessions/{sid}/items/character-runes",
            json={"slot": "Body Armour Rune #1", "rune": None},
        )
        assert denied.status_code == 403

        # 문신 해제 -> 원래 화염 저항 복원
        cleared = client.post(
            f"/api/sessions/{sid}/items/character-runes",
            json={"slot": "Body Armour Rune #1", "rune": None},
        )
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["stats"]["FireResist"] == base_fire
