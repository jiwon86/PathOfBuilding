"""외부 PoB 공유 URL(Maxroll·poe.ninja·pob.codes 등) 및 PoE2 인게임 .build 양방향 지원 검증."""

from __future__ import annotations

import asyncio
import gzip
import json
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, default_poe2_repo_root, encode_build
from pob_ai.tests.ladder_site import LadderSite
from pob_ai.web import (
    WebInputError,
    create_app,
    decode_pob_input,
    fetch_pobbin_code,
    is_poe2_build_planner_json,
    parse_poe2_build_planner_json,
    pobbin,
    resolve_external_build_url,
    server,
)
from pob_ai.web.pobbin import (
    _MAX_FETCH_BYTES,
    WebInputTooLarge,
    external_build_provider,
)

HAS_POE2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()


def test_public_input_error_params_exclude_raw_details() -> None:
    error = WebInputError(
        "잘못된 입력입니다",
        params={
            "url": "https://private.example",
            "provider": "private.example",
            "upstreamStatus": "private-response",
            "kind": "private-kind",
            "expected": "private-game",
            "detected": "poe2",
        },
    )
    assert (error.code, error.status_code) == ("invalid_input", 400)
    assert error.params == {"detected": "poe2"}


def test_resolve_external_build_url_supported_hosts_and_ssrf_guards() -> None:
    cases = [
        ("https://pobb.in/AbCd_1234", ("pobb.in", "https://pobb.in/AbCd_1234/raw")),
        (
            "https://www.pobb.in/pob/AbCd_1234",
            ("pobb.in", "https://pobb.in/AbCd_1234/raw"),
        ),
        (
            "https://maxroll.gg/poe2/pob/abc123",
            ("maxroll.gg", "https://maxroll.gg/poe2/api/pob/abc123"),
        ),
        (
            "https://maxroll.gg/poe/pob/xyz789",
            ("maxroll.gg", "https://maxroll.gg/poe/api/pob/xyz789"),
        ),
        (
            "https://poe.ninja/poe2/pob/9ab12",
            ("poe.ninja", "https://poe.ninja/poe2/pob/raw/9ab12"),
        ),
        (
            "https://poe2.ninja/pob/9ab12",
            ("poe.ninja", "https://poe.ninja/poe2/pob/raw/9ab12"),
        ),
        (
            "https://poe.ninja/poe1/pob/1cd34",
            ("poe.ninja", "https://poe.ninja/poe1/pob/raw/1cd34"),
        ),
        (
            "https://pob.codes/b/testBuild1",
            ("pob.codes", "https://api.pob.codes/testBuild1/raw"),
        ),
        (
            "https://poe2db.tw/pob/sample99",
            ("poe2db.tw", "https://poe2db.tw/pob/sample99/raw"),
        ),
        (
            "https://poedb.tw/pob/sample11",
            ("poedb.tw", "https://poedb.tw/pob/sample11/raw"),
        ),
        (
            "https://pastebin.com/AbCdEf12",
            ("pastebin.com", "https://pastebin.com/raw/AbCdEf12"),
        ),
        (
            "https://rentry.co/poe2guide",
            ("rentry.co", "https://rentry.co/paste/poe2guide/raw"),
        ),
    ]
    for url, expected in cases:
        assert resolve_external_build_url(url) == expected
        assert external_build_provider(url) == expected[0]

    # Maxroll 자체 플래너 및 Mobalytics 가이드는 .build/PoB 코드 안내 메시지와 함께 차단
    for provider, path in (
        ("maxroll.gg", "poe2/planner/6p120abc"),
        ("maxroll.gg", "poe/build-guides/Example"),
        ("mobalytics.gg", "poe-2/builds/spark-stormweaver"),
    ):
        with pytest.raises(WebInputError, match=r"\.build") as error:
            resolve_external_build_url(f"https://{provider}/{path}")
        assert (error.value.code, error.value.status_code) == (
            "unsupported_guide_url",
            400,
        )
        assert error.value.params == {"provider": provider}

    # SSRF / 사설망 / 포트 / 경로 순회 차단
    for bad in [
        "http://127.0.0.1:8765/AbCd1234",
        "http://localhost/AbCd1234",
        "https://user:pass@pobb.in/AbCd1234",
        "https://pobb.in:8443/AbCd1234",
        "https://evil.example.com/AbCd1234",
        "file:///etc/passwd",
        "https://pobb.in/../../etc/passwd",
        "https://maxroll.gg/poe2/pob/",
    ]:
        with pytest.raises(WebInputError):
            resolve_external_build_url(bad)


def test_poe_ninja_share_paths_and_aliases() -> None:
    for link, game in (
        ("https://poe.ninja/pob/abc_123", "poe1"),
        ("http://www.poe2.ninja/pob/raw/abc_123/", "poe2"),
        ("https://www.poe.ninja/poe2/pob/raw/abc_123?view=tree#stats", "poe2"),
        ("https://poe2.ninja/poe1/pob/abc_123", "poe1"),
    ):
        assert resolve_external_build_url(link) == (
            "poe.ninja",
            f"https://poe.ninja/{game}/pob/raw/abc_123",
        )


def test_external_build_provider_never_returns_untrusted_authorities() -> None:
    assert (
        external_build_provider("https://WWW.POE2.NINJA/builds/league") == "poe.ninja"
    )
    for url in (
        "poe.ninja/pob/123",
        "//poe.ninja/pob/123",
        "file://poe.ninja/pob/123",
        "https://poe.ninja.invalid/pob/123",
        "https://example@poe.ninja/pob/123",
        "https://poe.ninja:bad/pob/123",
        "https://[invalid/pob/123",
    ):
        assert external_build_provider(url) is None
        with pytest.raises(WebInputError) as error:
            resolve_external_build_url(url)
        assert (error.value.code, error.value.status_code) == (
            "unsupported_url_host",
            400,
        )
        assert error.value.params == {}
        assert url not in error.value.public_message


@pytest.mark.parametrize(
    ("provider", "path"),
    [
        ("pobb.in", "private-id!"),
        ("maxroll.gg", "poe/pob/private-id!"),
        ("pob.codes", "b/private-id!"),
        ("poe2db.tw", "pob/private-id!"),
        ("poedb.tw", "private-id"),
        ("pastebin.com", "private-id!"),
        ("rentry.co", "paste/private-id!"),
    ],
)
def test_invalid_url_discloses_only_provider_and_kind(provider: str, path: str) -> None:
    with pytest.raises(WebInputError) as error:
        resolve_external_build_url(f"https://{provider}/{path}?private-query")
    assert (error.value.code, error.value.status_code) == ("invalid_provider_url", 400)
    assert error.value.params == {"provider": provider, "kind": "format"}
    assert "private-" not in str(error.value)
    assert "private-" not in error.value.public_message


@pytest.mark.parametrize(
    "path",
    [
        "/pob/raw",
        "/poe2/pob/raw/",
        "/poe1/pob/raw/overview/code?type=exp",
        "/poe2/pob/abc123/extra",
        "/poe2/pob//abc123",
        "/pob/abc123;param",
        "/pob/raw/abc%2F123",
    ],
)
def test_poe_ninja_rejects_incomplete_or_malformed_shares(path: str) -> None:
    with pytest.raises(WebInputError) as error:
        resolve_external_build_url("https://poe.ninja" + path)
    assert error.value.code == "invalid_provider_url"
    assert error.value.params == {"provider": "poe.ninja", "kind": "format"}


@pytest.mark.parametrize(
    ("url", "page"),
    [
        (
            "https://poe.ninja/poe2/builds/league/character/Example%230001/Spark",
            "캐릭터",
        ),
        ("https://www.poe.ninja/poe1/builds/league/character/Example/Arrow/", "캐릭터"),
        ("https://poe2.ninja/builds/league?class=Witch", "빌드 목록"),
    ],
)
def test_poe_ninja_pages_explain_how_to_export(url: str, page: str) -> None:
    assert external_build_provider(url) == "poe.ninja"
    with pytest.raises(WebInputError) as error:
        resolve_external_build_url(url)
    assert (error.value.code, error.value.status_code) == ("invalid_provider_url", 400)
    assert error.value.params == {
        "provider": "poe.ninja",
        "kind": "character" if page == "캐릭터" else "list",
    }
    message = str(error.value)
    assert f"poe.ninja {page} 주소입니다." in message
    assert "PoB 공유 링크 또는 내보내기 코드를 복사해 붙여넣어 주세요." in message
    assert "Example" not in message


def test_fetch_failure_exposes_provider_and_http_status_only(
    monkeypatch: pytest.MonkeyPatch, ladder_site: LadderSite, tmp_path: Path
) -> None:
    # Exercise HTTPX against the local site after validating the real share URL.
    def local_address(url: str) -> tuple[str, str]:
        provider, raw_url = resolve_external_build_url(url)
        assert raw_url.startswith("https://poe.ninja/")
        return provider, ladder_site.url + raw_url.removeprefix("https://poe.ninja")

    monkeypatch.setattr(pobbin, "resolve_external_build_url", local_address)
    url = "https://poe2.ninja/pob/private-share"
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        failure = client.post("/api/sessions/import", json={"url": url})
        assert failure.status_code == 502
        assert failure.json()["code"] == "upstream_fetch_failed"
        assert failure.json()["params"] == {
            "provider": "poe.ninja",
            "upstreamStatus": 404,
        }
        assert "private-share" not in failure.text
        assert ladder_site.requests[-1].path == "/poe2/pob/raw/private-share"

        monkeypatch.setattr(
            server, "fetch_pobbin_code", partial(fetch_pobbin_code, timeout=0)
        )
        timeout = client.post("/api/sessions/import", json={"url": url})
        assert timeout.status_code == 504
        assert timeout.json()["code"] == "upstream_fetch_failed"
        assert timeout.json()["params"] == {"provider": "poe.ninja"}
        assert "private-share" not in timeout.text
        assert failure.json()["traceId"] != timeout.json()["traceId"]


def test_fetch_external_build_code_handles_json_wrapped_and_gzip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def make_client_cls(body: bytes, *, encoding: str = "identity") -> type[Any]:
        class _FakeStream:
            def __init__(self) -> None:
                self.status_code = 200
                self.headers = {"content-encoding": encoding}

            async def __aenter__(self) -> _FakeStream:
                return self

            async def __aexit__(self, *_args: object) -> None:
                return None

            async def aiter_raw(self):
                yield body

        class _FakeAsyncClient:
            def __init__(self, **_kwargs: object) -> None:
                pass

            async def __aenter__(self) -> _FakeAsyncClient:
                return self

            async def __aexit__(self, *_args: object) -> None:
                return None

            def stream(self, _method: str, _url: str) -> _FakeStream:
                return _FakeStream()

        return _FakeAsyncClient

    # Maxroll API처럼 JSON 문자열("eNr...")로 래핑 + gzip 압축된 응답 처리 검증
    payload = gzip.compress(json.dumps("eNrTestShareCode123").encode("utf-8"))
    monkeypatch.setattr(httpx, "AsyncClient", make_client_cls(payload, encoding="gzip"))
    assert (
        asyncio.run(fetch_pobbin_code("https://maxroll.gg/poe2/pob/abc123"))
        == "eNrTestShareCode123"
    )

    # 압축 해제 후 최대 허용 바이트를 넘기는 gzip 폭탄 차단 검증
    huge_payload = gzip.compress(b"A" * (_MAX_FETCH_BYTES + 1024))
    monkeypatch.setattr(
        httpx, "AsyncClient", make_client_cls(huge_payload, encoding="gzip")
    )
    with pytest.raises(WebInputTooLarge):
        asyncio.run(fetch_pobbin_code("https://pobb.in/AbCd1234"))

    for body, encoding in (
        (payload[:-4], "gzip"),
        (b"secret", "private-encoding"),
        (b"\xff", "identity"),
        (b'{"private-field":', "identity"),
        (b"", "identity"),
    ):
        monkeypatch.setattr(
            httpx, "AsyncClient", make_client_cls(body, encoding=encoding)
        )
        with pytest.raises(WebInputError) as error:
            asyncio.run(fetch_pobbin_code("https://pobb.in/private-id"))
        assert (error.value.code, error.value.status_code) == (
            "upstream_fetch_failed",
            502,
        )
        assert error.value.params == {"provider": "pobb.in"}
        assert "private-" not in error.value.public_message


def test_parse_poe2_build_planner_json_validation() -> None:
    sample = json.dumps(
        {
            "name": "Spark Test",
            "ascendancy": "Witch1",
            "passives": ["WITCH", {"id": "Spell Damage", "weapon_set": 1}],
            "skills": [],
        }
    )
    assert is_poe2_build_planner_json(sample) is True
    assert is_poe2_build_planner_json("<PathOfBuilding2/>") is False
    parsed = parse_poe2_build_planner_json(sample)
    assert parsed["name"] == "Spark Test"

    for text in ("{", '{"name": "OnlyName"}', '{"passives": "not-a-list"}'):
        with pytest.raises(WebInputError) as error:
            parse_poe2_build_planner_json(text)
        assert (error.value.code, error.value.status_code) == (
            "invalid_build_file",
            400,
        )


def test_decode_input_reports_safe_file_code_and_game_errors() -> None:
    xml = "<PathOfBuilding><Build/></PathOfBuilding>"
    code = encode_build(xml)
    assert decode_pob_input(code) == ("poe1", xml)
    for value in ("private-code!", code[:-8]):
        with pytest.raises(WebInputError, match="공유 코드") as invalid:
            decode_pob_input(value)
        assert (invalid.value.code, invalid.value.status_code) == (
            "invalid_share_code",
            400,
        )
        assert value not in invalid.value.public_message
    for value in (
        "<private-xml>",
        '<PathOfBuilding><Build targetVersion="1.0private-version"/></PathOfBuilding>',
        '{"private-field":',
        "\ud800",
    ):
        with pytest.raises(WebInputError) as invalid:
            decode_pob_input(value)
        assert (invalid.value.code, invalid.value.status_code) == (
            "invalid_build_file",
            400,
        )
        assert "private-" not in invalid.value.public_message
    with pytest.raises(WebInputError) as mismatch:
        decode_pob_input(code, game="poe2")
    assert (mismatch.value.code, mismatch.value.status_code) == ("game_mismatch", 400)
    assert mismatch.value.params == {"expected": "poe2", "detected": "poe1"}


@pytest.mark.skipif(not HAS_POE2, reason="PoE 2 checkout is not installed")
def test_poe2_build_planner_http_export_and_import_roundtrip(tmp_path: Path) -> None:
    app = create_app(
        session_store_dir=tmp_path / "sessions",
        engine_factory=lambda game: Engine(game=game, workers=1),
    )
    with TestClient(app) as client:
        # 1) PoE1 빌드에서는 .build 내보내기 거부(400)
        poe1_created = client.post(
            "/api/sessions/new",
            json={"game": "poe1", "className": "Witch", "level": 70, "name": "PoE1"},
        )
        assert poe1_created.status_code == 201
        poe1_sid = poe1_created.json()["sessionId"]
        assert (
            client.get(f"/api/sessions/{poe1_sid}/export/build-planner").status_code
            == 400
        )

        # 2) PoE2 빌드 생성 + 패시브(무기세트) + 스킬 + 고유장비 장착
        poe2_created = client.post(
            "/api/sessions/new",
            json={
                "game": "poe2",
                "className": "Witch",
                "ascendancy": "Infernalist",
                "level": 90,
                "name": "Infernalist Spark",
            },
        )
        assert poe2_created.status_code == 201, poe2_created.text
        sid = poe2_created.json()["sessionId"]

        layout = client.get(f"/api/sessions/{sid}/tree-layout").json()
        # Witch 시작 노드 인근 1-hop 스몰 패시브와 Infernalist 1-hop 패시브 찾기
        witch_start = next(
            n
            for n in layout["nodes"]
            if n.get("type") == "ClassStart" and n.get("name") == "WITCH"
        )
        small_nid = next(
            nid
            for nid in witch_start["linked"]
            if any(
                n["id"] == nid
                and not n.get("ascendancy")
                and n.get("type") not in ("ClassStart", "AscendClassStart")
                for n in layout["nodes"]
            )
        )
        alloc = client.post(
            f"/api/sessions/{sid}/tree/allocate",
            json={"nodeId": small_nid, "weaponSet": 1},
        )
        assert alloc.status_code == 200, alloc.text

        skills_res = client.put(
            f"/api/sessions/{sid}/skills",
            json={
                "groups": [
                    {
                        "gems": [
                            {"name": "Spark", "level": 19, "quality": 10},
                            {"name": "Considered Casting", "level": 1, "quality": 0},
                        ]
                    }
                ],
                "mainSocketGroup": 1,
            },
        )
        assert skills_res.status_code == 200, skills_res.text

        helm_res = client.post(
            f"/api/sessions/{sid}/items/equip",
            json={"slot": "Helmet", "unique": "Goldrim"},
        )
        assert helm_res.status_code == 200, helm_res.text

        # 3) 인게임 .build JSON 내보내기 검증
        exp = client.get(f"/api/sessions/{sid}/export/build-planner")
        assert exp.status_code == 200, exp.text
        exp_payload = exp.json()
        assert exp_payload["filename"].endswith(".build")
        exported_json = json.loads(exp_payload["json"])
        assert exported_json["ascendancy"] == "Witch1"
        assert len(exported_json["skills"]) >= 1
        assert any(
            s.get("inventory_id") == "Helm1" for s in exported_json["inventory_slots"]
        )

        # Maxroll/Mobalytics 스타일 희귀 무기 슬롯 메모 추가 후 multipart .build 파일 업로드 검증
        exported_json["inventory_slots"].append(
            {
                "inventory_id": "Weapon1",
                "slot_x": 0,
                "additional_text": "<rgb(255,255,119)>{<b>{Sample Wand\nAttuned Wand}}\n+2 to Level of all Spell Skills",
            }
        )
        modified_text = json.dumps(exported_json, ensure_ascii=False)

        # game=poe1 힌트를 주면 거부(400)
        bad_game = client.post(
            "/api/sessions/import",
            json={"game": "poe1", "xml": modified_text},
        )
        assert bad_game.status_code == 400

        imported = client.post(
            "/api/sessions/import",
            files={
                "file": (
                    "maxroll_test.build",
                    modified_text.encode("utf-8"),
                    "application/json",
                )
            },
            data={"game": "auto"},
        )
        assert imported.status_code == 201, imported.text
        imp_state = imported.json()
        assert imp_state["game"] == "poe2"
        assert imp_state["summary"]["className"] == "Witch"
        assert imp_state["summary"]["ascendClassName"] == "Infernalist"
        assert imp_state["summary"]["points"]["weaponSet1Used"] == 1

        notice = imp_state["importNotice"]
        assert notice["kind"] == "poe2_build_planner"
        assert notice["allocatedPassives"] >= 1
        assert notice["importedSkills"] == 1
        assert notice["equippedUniques"] == 1
        assert notice["rareSlotNotes"] == 1
