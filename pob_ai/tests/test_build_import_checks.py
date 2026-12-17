"""줄바꿈이 사라진 빌드 XML이 아이템을 조용히 잃지 않고 400으로 거절되는지 검증한다."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, default_poe2_repo_root
from pob_ai.web import create_app
from pob_ai.web.build_import_checks import (
    FLATTENED_ITEMS_CODE,
    count_flattened_items,
    ensure_item_lines_intact,
)
from pob_ai.web.item_assets import ItemAssets
from pob_ai.web.localization import LocalizationCatalog
from pob_ai.web.pobbin import WebInputError

_needs_poe2 = pytest.mark.skipif(
    not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file(),
    reason="PoE 2 체크아웃이 필요합니다",
)

_HELMET = "Rarity: RARE\nGrim Keep\nImperial Greathelm\nArmour: 862\nItem Level: 82\nImplicits: 0\n+30 to maximum Life"
_RING = "Rarity: NORMAL\nIron Ring\nItem Level: 1\nImplicits: 0"


def _build_xml(*item_texts: str) -> str:
    items = "".join(
        f'<Item id="{index}">\n{text}\n</Item>' for index, text in enumerate(item_texts, 1)
    )
    return f'<PathOfBuilding2><Build level="1"/><Items activeItemSet="1">{items}<ItemSet id="1"/></Items></PathOfBuilding2>'


def _single_line_input(text: str) -> str:
    # 브라우저의 한 줄 입력칸이 붙여넣은 텍스트에 하는 일: 줄바꿈마다 공백 하나.
    return text.replace("\r\n", "\n").replace("\n", " ")


def test_counts_only_items_whose_lines_were_joined() -> None:
    intact = _build_xml(_HELMET, _RING)
    assert count_flattened_items(intact) == (0, 2)
    ensure_item_lines_intact(intact)

    flattened = _single_line_input(intact)
    assert count_flattened_items(flattened) == (2, 2)
    # 붙여넣은 뒤 입력칸을 고치면 브라우저는 줄바꿈을 공백 없이 지운다. 이 모양도 같은 손상이다.
    stripped = intact.replace("\n", "")
    assert count_flattened_items(stripped) == (2, 2)

    # 한 아이템만 손상돼도 센다. 베이스 이름만 있는 한 줄 텍스트는 PoB가 읽으므로 세지 않는다.
    mixed = _build_xml(_single_line_input(_HELMET), _RING, "Iron Ring")
    assert count_flattened_items(mixed) == (1, 3)
    assert count_flattened_items("<PathOfBuilding2><Build/></PathOfBuilding2>") == (0, 0)


def test_single_line_item_class_headers_with_or_without_rarity_are_refused() -> None:
    ring = "Item Class: Rings\r\nRarity: Normal\r\nIron Ring"
    intact = _build_xml(ring, _HELMET, "Iron Ring")
    assert count_flattened_items(intact) == (0, 3)
    ensure_item_lines_intact(intact)

    mixed = _build_xml(
        _single_line_input(ring),
        ring.replace("\r\n", ""),
        "Item Class: Gloves",
        _HELMET,
        "Iron Ring",
    )
    assert count_flattened_items(mixed) == (3, 5)
    with pytest.raises(WebInputError) as caught:
        ensure_item_lines_intact(mixed)
    assert caught.value.code == FLATTENED_ITEMS_CODE
    assert "아이템 5개 중 3개" in caught.value.public_message


def test_flattened_items_raise_a_400_input_error_with_counts() -> None:
    with pytest.raises(WebInputError) as caught:
        ensure_item_lines_intact(_build_xml(_single_line_input(_HELMET), _RING))
    assert caught.value.code == FLATTENED_ITEMS_CODE
    assert caught.value.status_code == 400
    assert "아이템 2개 중 1개" in caught.value.public_message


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


def _equipped(state: dict[str, Any]) -> dict[str, str]:
    return {
        slot["name"]: slot["item"].get("baseName") or ""
        for slot in state["slots"]
        if isinstance(slot.get("item"), dict)
    }


@_needs_poe2
def test_import_endpoint_refuses_xml_pasted_into_a_single_line_field(tmp_path: Path) -> None:
    with TestClient(_offline_app(tmp_path)) as client:
        created = client.post("/api/sessions/new", json={"game": "poe2"})
        assert created.status_code == 201, created.text
        sid = created.json()["sessionId"]
        for slot, base in (("Helmet", "Twig Circlet"), ("Body Armour", "Tattered Robe")):
            equipped = client.post(
                f"/api/sessions/{sid}/items/equip",
                json={"slot": slot, "craft": {"base": base, "prefixes": [], "suffixes": []}},
            )
            assert equipped.status_code == 200, equipped.text
        exported = client.get(f"/api/sessions/{sid}/export")
        assert exported.status_code == 200, exported.text
        xml = exported.json()["xml"]

        # 정상 경로: PoB가 저장한 XML은 아이템을 그대로 가진 채 열린다.
        intact = client.post("/api/sessions/import", json={"xml": xml})
        assert intact.status_code == 201, intact.text
        assert _equipped(intact.json()) == {"Helmet": "Twig Circlet", "Body Armour": "Tattered Robe"}

        # 한 줄 입력칸을 거친 같은 XML은 아이템을 잃은 세션을 만들지 않고 이유와 함께 거절된다.
        flattened = client.post("/api/sessions/import", json={"xml": _single_line_input(xml)})
        assert flattened.status_code == 400, flattened.text
        body = flattened.json()
        assert body["code"] == FLATTENED_ITEMS_CODE, body
        assert "줄바꿈" in body["error"], body


@_needs_poe2
def test_build_planner_json_import_runs_anomaly_detection_without_unbound_xml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """PoE2 .build(JSON) 가져오기 분기에서도 xml_text=None으로 이상 감지가 예외 없이 실행된다."""
    from pob_ai.web import server as web_server

    seen_calls: list[dict[str, Any]] = []
    real_detect = web_server.detect_import_anomalies

    def spy_detect(**kwargs: Any) -> list[dict[str, Any]]:
        seen_calls.append(kwargs)
        return real_detect(**kwargs)

    monkeypatch.setattr(web_server, "detect_import_anomalies", spy_detect)
    sample = json.dumps(
        {
            "name": "Anomaly Check Build",
            "ascendancy": "Witch1",
            "passives": ["WITCH"],
        }
    )
    with caplog.at_level("ERROR", logger="pob_ai.web.server"):
        with TestClient(_offline_app(tmp_path)) as client:
            resp = client.post("/api/sessions/import", json={"code": sample})
            assert resp.status_code == 201, resp.text
    assert len(seen_calls) == 1
    assert seen_calls[0]["raw_xml"] is None
    assert "Could not persist import anomaly log" not in caplog.text
