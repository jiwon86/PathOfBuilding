"""The build share route accepts native payloads and enforces byte boundaries."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, build_input, decode_build, encode_build
from pob_ai.games import GameId
from pob_ai.web import create_app, pobbin, server

_IMPORT_PATH = "/api/sessions/import"
_XML = "<PathOfBuilding><Build/><Notes>빌드 공유 예시</Notes></PathOfBuilding>"


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_native_code_and_web_import_round_trip(
    game: GameId,
    engine_for_game: Callable[[GameId], Engine],
) -> None:
    if game == "poe2" and not server.has_poe2_checkout():
        pytest.skip("PoE2 checkout is unavailable")
    class_name = "Witch" if game == "poe1" else "Sorceress"
    engine = engine_for_game(game)
    engine.new_build("빌드 공유")
    engine.set_class(class_name)
    engine.set_level(58)
    xml = engine.save_xml()
    native = engine.export_code()
    code = encode_build(xml)
    for encoded in (native, code):
        assert re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", encoded)
        assert len(encoded) % 4 == 0
        assert decode_build(encoded) == (game, xml)
    engine.import_code(code)
    assert engine.summary()["className"] == class_name
    assert engine.summary()["level"] == 58

    with TestClient(create_app()) as client:
        for incoming in (
            {"json": {"code": code.rstrip("=")}},
            {"files": {"file": ("build.xml", xml.encode("utf-8"), "application/xml")}},
        ):
            imported = client.post(_IMPORT_PATH, **incoming)
            assert imported.status_code == 201, imported.text
            state = imported.json()
            assert state["game"] == game
            assert state["summary"]["className"] == class_name
            assert state["summary"]["level"] == 58
            path = f"/api/sessions/{state['sessionId']}"
            export = client.get(path + "/export")
            assert export.status_code == 200
            data = export.json()
            assert decode_build(data["code"]) == (game, data["xml"])
            assert client.delete(path).status_code == 200


def test_import_counts_json_bytes_without_content_length(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = json.dumps({"xml": _XML}, ensure_ascii=False).encode("utf-8")
    monkeypatch.setattr(server, "_MAX_IMPORT_BODY_BYTES", len(payload) - 1)
    with TestClient(create_app()) as client:
        headers = {"content-type": "application/json"}
        for content in (payload, iter([payload[:24], payload[24:]])):
            response = client.post(_IMPORT_PATH, content=content, headers=headers)
            assert response.status_code == 413, response.text
            assert "요청 본문" in response.json()["error"]
        upload = client.post(
            _IMPORT_PATH,
            files={"file": ("build.xml", _XML.encode(), "application/xml")},
        )
        assert upload.status_code == 413
        assert "요청 본문" in upload.json()["error"]


def test_import_rejects_a_regular_upload_and_decoded_xml_over_small_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    xml = _XML.replace("</Notes>", "공유 빌드 메모입니다. " * 24 + "</Notes>")
    code = encode_build(xml)
    limit = 256
    assert len(code) < limit < len(xml.encode("utf-8"))
    monkeypatch.setattr(server, "MAX_BUILD_INPUT_BYTES", limit)
    monkeypatch.setattr(build_input, "MAX_BUILD_INPUT_BYTES", limit)

    with TestClient(create_app()) as client:
        ordinary_file = ("build.xml", xml.encode("utf-8"), "application/xml")
        upload = client.post(_IMPORT_PATH, files={"file": ordinary_file})
        assert upload.status_code == 413
        assert "빌드 파일" in upload.json()["error"]
        for body in ({"code": code}, {"xml": xml}):
            response = client.post(_IMPORT_PATH, json=body)
            assert response.status_code == 413
            assert "256" in response.json()["error"]


def test_import_keeps_game_and_request_type_errors_explicit() -> None:
    with TestClient(create_app()) as client:
        wrong_game = client.post(_IMPORT_PATH, json={"game": "poe2", "xml": _XML})
        assert wrong_game.status_code == 400
        assert "일치하지 않습니다" in wrong_game.json()["error"]
        bodies: tuple[list[object], dict[str, int]] = ([], {"code": 1})
        for body in bodies:
            wrong_shape = client.post(_IMPORT_PATH, json=body)
            assert wrong_shape.status_code == 400
            assert "error" in wrong_shape.json()


def test_pobbin_enforces_response_limit_during_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = encode_build(_XML).encode("ascii")
    visited: list[bytes] = []
    closed: list[bool] = []

    class Chunks(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            for chunk in (body[:20], body[20:40], body[40:]):
                visited.append(chunk)
                yield chunk

        async def aclose(self) -> None:
            closed.append(True)

    def response(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://pobb.in/Example/raw"
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, stream=Chunks())

    async_client = httpx.AsyncClient

    def client(**kwargs: Any) -> httpx.AsyncClient:
        return async_client(transport=httpx.MockTransport(response), **kwargs)

    monkeypatch.setattr(pobbin.httpx, "AsyncClient", client)
    monkeypatch.setattr(pobbin, "_MAX_FETCH_BYTES", 25)
    with pytest.raises(pobbin.WebInputTooLarge, match="25"):
        asyncio.run(pobbin.fetch_pobbin_code("https://pobb.in/Example"))
    assert visited == [body[:20], body[20:40]]
    assert closed == [True]

    monkeypatch.setattr(pobbin, "_MAX_FETCH_BYTES", len(body))
    assert (
        asyncio.run(pobbin.fetch_pobbin_code("https://pobb.in/Example"))
        == body.decode()
    )
