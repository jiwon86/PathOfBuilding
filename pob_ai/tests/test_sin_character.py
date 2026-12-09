"""Exercise character advice and the native editor it delegates changes to."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import default_poe2_repo_root
from pob_ai.web import create_app
from pob_ai.web.item_assets import ItemAssets
from pob_ai.web.localization import LocalizationCatalog

_HAS_POE2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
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

    app = create_app(
        item_assets=ItemAssets(tmp_path / "artwork", fetch_bytes=artwork),
        localization=LocalizationCatalog(tmp_path / "i18n", fetch_json=offline),
    )
    with TestClient(app) as test_client:
        yield test_client


def _start(
    client: TestClient, game: str, class_name: str, ascendancy: str, skill: str
) -> str:
    created = client.post(
        "/api/sessions/new",
        json={
            "game": game,
            "className": class_name,
            "ascendancy": ascendancy,
            "level": 90,
            "mainSkill": {"gems": [{"name": skill, "level": 1}]},
        },
    )
    assert created.status_code == 201, created.text
    return f"/api/sessions/{created.json()['sessionId']}"


def _ask(
    client: TestClient, session: str, prompt: str, *, lang: str = "ko"
) -> dict[str, Any]:
    response = client.post(session + "/sin/ask", json={"prompt": prompt, "lang": lang})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def _auto_command(advice: dict[str, Any]) -> dict[str, Any]:
    assert advice["intent"] == "character"
    assert "EHP" not in advice["reply"] and "DPS" not in advice["reply"]
    assert len(advice["recommendations"]) == 1
    (card,) = advice["recommendations"]
    assert card["kind"] == "character" and card["canApply"] is True
    assert card["autoApply"] is True
    command = card["applyPayload"]
    assert command["type"] == "patch_character"
    return command


def _apply(client: TestClient, session: str, command: dict[str, Any]) -> dict[str, Any]:
    payload = {key: value for key, value in command.items() if key != "type"}
    changed = client.patch(session + "/character", json=payload)
    assert changed.status_code == 200, changed.text
    return changed.json()["summary"]


@pytest.mark.skipif(not _HAS_POE2, reason="PoB2 checkout required")
def test_gemling_request_is_read_only_then_changes_the_native_character(
    client: TestClient,
) -> None:
    session = _start(client, "poe2", "Sorceress", "Stormweaver", "Spark")
    original = client.get(session + "/export").json()["xml"]
    command = _auto_command(_ask(client, session, "젬링으로 어센던시 바꿔달라"))
    assert command["className"] == "Mercenary"
    assert command["ascendancy"] == "Gemling Legionnaire"
    assert client.get(session + "/export").json()["xml"] == original

    summary = _apply(client, session, command)
    assert summary["className"] == "Mercenary"
    assert summary["ascendClassName"] == "Gemling Legionnaire"

    options = _ask(client, session, "어센던시 뭐 있어?")
    assert options["intent"] == "character"
    cards = options["recommendations"]
    assert cards and all(
        card["kind"] == "character"
        and card["canApply"] is True
        and card.get("autoApply") is False
        for card in cards
    )
    assert {card["applyPayload"]["ascendancy"] for card in cards}.issuperset(
        {"Witchhunter", "Tactician"}
    )

    weapon_set = _auto_command(_ask(client, session, "무기 세트 2로 바꿔줘"))
    assert weapon_set["activeWeaponSet"] == 2
    assert _apply(client, session, weapon_set)["activeWeaponSet"] == 2


def test_character_commands_apply_level_bloodline_and_primary_ascendancy(
    client: TestClient,
) -> None:
    session = _start(client, "poe1", "Witch", "Elementalist", "Arc")

    level = _auto_command(_ask(client, session, "레벨 95로 올려줘"))
    assert level["level"] == 95
    assert _apply(client, session, level)["level"] == 95

    bloodline = _auto_command(_ask(client, session, "Farrul Bloodline으로 바꿔줘"))
    assert bloodline["bloodline"] == "Farrul Bloodline"
    summary = _apply(client, session, bloodline)
    assert summary["secondaryAscendClassName"] == "Farrul Bloodline"
    assert summary["ascendClassName"] == "Elementalist"

    clear = _auto_command(_ask(client, session, "전직 해제해줘"))
    assert clear["ascendancy"] == "None"
    summary = _apply(client, session, clear)
    assert summary["ascendClassName"] == "None"
    assert summary["secondaryAscendClassName"] == "Farrul Bloodline"

    move = _auto_command(_ask(client, session, "Change class to Marauder", lang="en"))
    assert move["className"] == "Marauder"
    assert _apply(client, session, move)["className"] == "Marauder"


def test_character_command_accepts_a_name_from_the_korean_client_dictionary(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exported_dictionary = tmp_path / "ko-client.json"
    localized_name = "사전 검증용 감시자"
    exported_dictionary.write_text(
        json.dumps(
            {"game": "poe1", "lang": "ko", "classes": {"Warden": localized_name}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("POE1_CLIENT_DIR", str(tmp_path))
    monkeypatch.setenv("POE1_KO_DICTIONARY", str(exported_dictionary))
    published = client.get("/api/i18n/poe1/ko")
    assert published.status_code == 200, published.text
    assert published.json()["classes"]["Warden"] == localized_name

    session = _start(client, "poe1", "Witch", "Elementalist", "Arc")
    command = _auto_command(_ask(client, session, f"{localized_name}로 전직해줘"))
    assert (command["className"], command["ascendancy"]) == ("Ranger", "Warden")
    summary = _apply(client, session, command)
    assert (summary["className"], summary["ascendClassName"]) == ("Ranger", "Warden")


def test_unresolved_and_unsupported_requests_never_issue_an_automatic_change(
    client: TestClient,
) -> None:
    session = _start(client, "poe1", "Witch", "Elementalist", "Arc")
    original = client.get(session + "/export").json()["xml"]

    if _HAS_POE2:
        mismatch = _ask(client, session, "젬링 군단병으로 어센던시 바꿔줘")
        assert mismatch["intent"] == "character"
        assert "PoE 2" in mismatch["reply"]
        assert not mismatch["recommendations"]

    for prompt in (
        "오컬티스트나 네크로맨서로 전직해줘",
        "오컬티스트로 바꾸지 마",
        "레벨 95로 변경 고려 중",
        "레벨 90 또는 95로 바꿔줘",
        "레벨 90인지 확인해줘",
        "레벨 101로 올려줘",
        "무기 세트 2로 바꿔줘",
    ):
        result = _ask(client, session, prompt)
        assert not any(card.get("autoApply") for card in result["recommendations"]), (
            prompt
        )

    support = _ask(client, session, "주력 스킬 보조 젬 추천해줘")
    assert support["intent"] == "supports"

    gem_level = _ask(client, session, "젬 레벨 20으로 바꿔줘")
    assert gem_level["intent"] == "help" and not gem_level["recommendations"]

    help_result = _ask(client, session, "농담 하나 해줘")
    assert (help_result["intent"], help_result["mood"]) == ("help", "idle")
    assert not help_result["recommendations"] and help_result["followups"]
    assert "EHP" not in help_result["reply"] and "DPS" not in help_result["reply"]
    for prompt in ("Change build title to Level 20", "Change logo to Gemling"):
        unrelated = _ask(client, session, prompt, lang="en")
        assert unrelated["intent"] == "help" and not unrelated["recommendations"]
    assert client.get(session + "/export").json()["xml"] == original
