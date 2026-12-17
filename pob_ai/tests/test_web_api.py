"""웹 PoB(PoE1 + PoE2) Starlette REST/SSE 백엔드 통합 테스트."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
import json
from pathlib import Path
import re
import sqlite3
from threading import Event
import time
from typing import Any
import xml.etree.ElementTree as ET

import pytest
from starlette.testclient import TestClient
from starlette.types import Message, Scope

from pob_ai.engine import (
    Engine,
    default_poe2_repo_root,
    default_repo_root,
    worker_status,
)
from pob_ai.games import GameId
from pob_ai.validate import honest_combat_config
from pob_ai.web import create_app
from pob_ai.web import sessions as web_sessions
from pob_ai.web.auth_api import AUTH_COOKIE_NAME
from pob_ai.web.auth_store import AuthStore
from pob_ai.web.item_assets import ItemAssets
from pob_ai.web.keywords import KeywordCatalog
from pob_ai.web.localization import LocalizationCatalog
from pob_ai.web.pobbin import WebInputError, parse_pobbin_id

from .helpers import LARGE_CLUSTER, sockets

REPO_ROOT = Path(__file__).resolve().parents[2]
POE1_SAMPLE = (
    REPO_ROOT
    / "pob_ai"
    / "out"
    / "discovery-v2-benchmarks"
    / "reliquarian-gemini-masterpiece"
    / "winner.txt"
)
POE2_SAMPLE = REPO_ROOT / "pob_ai" / "out" / "poe2-stormweaver-spark.txt"
HAS_POE2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()
_ART_WEBP = bytes.fromhex(
    "524946461e000000574542505650384c110000002f000000000750b7f6d5adff8188e87f0000"
)
_ART_PATH = "Art/2DItems/Test/"
_GEM_ART_PATH = "Art/2DItems/Gems/Test/"


@pytest.mark.skipif(not HAS_POE2, reason="requires the native PoE2 checkout")
def test_catalogue_reloads_character_choices_after_an_installed_tree_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, item_artwork: ItemAssets
) -> None:
    versions = tmp_path / "src" / "GameVersions.lua"
    versions.parent.mkdir()
    native_versions = (default_poe2_repo_root() / "src" / versions.name).read_bytes()
    versions.write_bytes(native_versions)
    monkeypatch.setattr(web_sessions, "resolve_repo_root", lambda **_: tmp_path)
    sessions = web_sessions.WebSessionManager(item_assets=item_artwork)
    try:
        initial = sessions.get_catalogue("poe2")["classes"]
        assert sessions.cached_character_classes("poe2") == initial
        versions.write_bytes(native_versions + b"\n-- staged upstream change\n")
        assert sessions.cached_character_classes("poe2") is None
        refreshed = sessions.get_catalogue("poe2")["classes"]
        assert refreshed["classes"]
        assert sessions.cached_character_classes("poe2") == refreshed
    finally:
        sessions.close_all()


def test_game_keyword_dictionary_http_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POE2_CLIENT_DIR", str(tmp_path))
    calls: list[str] = []

    def get_json(url: str) -> Any:
        calls.append(url)
        if url.endswith("/keywords.min.json"):
            return {
                "Surrounded": {
                    "term": "Surrounded",
                    "definition": "Counts [Presence|nearby] enemies.",
                },
                "Presence": {"term": "Presence", "definition": "An area around you."},
            }
        return [
            {"ids": ["while_surrounded"], "English": [{"string": "While [Surrounded]"}]}
        ]

    def get_page(url: str) -> str:
        calls.append(url)
        if "/kr/" in url:
            names = (
                "포위",
                "존재감",
                "",
                "주변",
                "의 적을 셉니다.",
                "자신 주변의 영역.",
            )
        else:
            names = (
                "Surrounded",
                "Presence",
                "Counts ",
                "nearby",
                " enemies.",
                "An area around you.",
            )
        first, second, prefix, display, body, other = names
        return (
            f'<a class="strong fontinSmallCaps" href="Surrounded">{first}</a>'
            f'<div class="fontinRegular">{prefix}<span class="KeywordPopups" data-hover="?s=p">{display}</span>{body}</div>'
            f'<a class="strong fontinSmallCaps" href="Presence">{second}</a>'
            f'<div class="fontinRegular">{other}</div>'
        )

    route = "/api/games/poe2/keywords"
    with TestClient(
        create_app(
            keywords=KeywordCatalog(tmp_path, fetch_json=get_json, fetch_html=get_page)
        )
    ) as client:
        poe1 = client.get("/api/games/poe1/keywords?refresh=1")
        assert poe1.status_code == 200 and poe1.json()["keywords"] == {}
        assert poe1.json()["sources"] == [] and poe1.json()["unavailableSources"] == []
        assert client.get("/api/games/unknown/keywords").status_code == 400
        assert client.get(route + "?refresh=yes").status_code == 400
        assert calls == []
        response = client.get(route)
        assert (
            response.status_code == 200
            and response.headers["cache-control"] == "no-store"
        )
        data = response.json()
        assert data["game"] == "poe2" and type(data["updatedAt"]) is int
        assert set(data["sources"]) == {
            "repoe-keywords",
            "poe2db-ko-keywords",
            "repoe-stat-translations",
        }
        assert data["unavailableSources"] == []
        assert data["ambiguousAliasesKo"] == {}
        assert data["keywords"]["Surrounded"] == {
            "id": "Surrounded",
            "termEn": "Surrounded",
            "termKo": "포위",
            "definitionEn": "Counts [Presence|nearby] enemies.",
            "definitionKo": "[Presence|주변]의 적을 셉니다.",
            "aliasesEn": ["Surrounded"],
            "aliasesKo": ["포위"],
            "autoMatch": True,
        }
        assert not data["keywords"]["Presence"]["autoMatch"]
        count = len(calls)
        assert client.get(route).json() == data and len(calls) == count
        assert (
            client.get(route + "?refresh=1").status_code == 200 and len(calls) > count
        )


@pytest.fixture
def item_artwork(tmp_path: Path) -> ItemAssets:
    def fetch(url: str, _size_limit: int) -> bytes:
        if url.endswith("/base_items.min.json"):
            data: dict[str, Any] = {
                "Metadata/Items/Rings/Test1": {
                    "name": "Iron Ring",
                    "release_state": "released",
                    "visual_identity": {"dds_file": _ART_PATH + "IronRing.dds"},
                }
            }
            for gem in (
                "Arc",
                "Spark",
                "Lightning Penetration Support",
                "Considered Casting",
            ):
                data[f"Metadata/Items/Gems/{gem}"] = {
                    "name": gem,
                    "release_state": "released",
                    "visual_identity": {"dds_file": f"{_GEM_ART_PATH}{gem}.dds"},
                }
            return json.dumps(data).encode()
        if url.endswith("/uniques.min.json"):
            data = {
                "Ring1": {
                    "name": "Blackheart",
                    "is_alternate_art": False,
                    "visual_identity": {"dds_file": _ART_PATH + "Blackheart.dds"},
                }
            }
            return json.dumps(data).encode()
        if url.endswith(("IronRing.webp", "Blackheart.webp")) or _GEM_ART_PATH in url:
            return _ART_WEBP
        raise AssertionError(f"Unexpected artwork source: {url}")

    return ItemAssets(cache_dir=tmp_path / "artwork", fetch_bytes=fetch)


def _make_stub_recommender():
    """SSE 진행률·추천 결과·open-variant 계약 검증용 결정적 추천기."""

    def _recommend(
        engine: Any,
        *,
        direction: str | None = None,
        progress: Any = None,
        prices: Any = None,
        max_divines: float | None = None,
        max_item_divines: float | None = None,
    ) -> dict[str, Any]:
        base_code = engine.export_code().strip()
        base_eval = engine.evaluate("all")
        base_stats = base_eval.get("stats", {})
        base_warnings = base_eval.get("warnings", [])
        variants: list[dict[str, Any]] = []
        scopes = [
            ("safe", "tree_and_gems"),
            ("balanced", "tree_gems_and_gear"),
            ("endgame", "full_endgame"),
        ]
        if direction is not None:
            scopes = [scopes[1]]
        for idx, (vid, scope) in enumerate(scopes, start=1):
            if callable(progress):
                progress(vid, f"{vid} 후보 실측 완료 ({idx}/{len(scopes)})")
            variants.append(
                {
                    "id": vid,
                    "scope": scope,
                    "improved": True,
                    "reason": f"{vid} 테스트 최적화안",
                    "stats": {
                        "damage": base_stats.get("CombinedDPS", 0.0),
                        **dict(base_stats),
                    },
                    "delta": {
                        "damage": 1000.0 * idx,
                        "Life": 50.0 * idx,
                        "TotalEHP": 500.0 * idx,
                    },
                    "changes": {
                        "tree": {"allocated": [], "refunded": []},
                        "equipment": [],
                        "supports": {
                            "before": [],
                            "after": [],
                            "added": [],
                            "removed": [],
                        },
                        "auxiliary_skills": {"added": [], "removed": []},
                        "gems": {"added": [], "removed": []},
                        "runes": [],
                    },
                    "warnings": list(base_warnings),
                    "spent_divines": float(idx * 2),
                    "purchases": [],
                    "code": base_code,
                }
            )
        return {
            **(
                {"mode": "single", "direction": direction}
                if direction is not None
                else {}
            ),
            "game": engine.game,
            "original": {
                "code": base_code,
                "damageStat": "CombinedDPS",
                "stats": {
                    "damage": base_stats.get("CombinedDPS", 0.0),
                    **dict(base_stats),
                },
                "warnings": list(base_warnings),
            },
            "variants": variants,
        }

    return _recommend


def test_pobbin_ssrf_guard() -> None:
    """허용된 pobb.in 호스트만 통과하고 내부망·타 도메인은 거부해야 한다."""
    assert parse_pobbin_id("https://pobb.in/AbCd_1234") == "AbCd_1234"
    assert parse_pobbin_id("https://www.pobb.in/xyz-9876/raw") == "xyz-9876"

    for bad in [
        "http://127.0.0.1:8765/AbCd1234",
        "http://localhost/AbCd1234",
        "https://evil.example.com/AbCd1234",
        "file:///etc/passwd",
        "https://pobb.in/",
        "https://pobb.in/../../etc/passwd",
    ]:
        with pytest.raises(WebInputError):
            parse_pobbin_id(bad)


def test_health_and_invalid_import() -> None:
    app = create_app(max_sessions=2, recommender=_make_stub_recommender())
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        body = health.json()
        assert body["ok"] is True
        assert body["games"]["poe1"] is True
        assert body["games"]["poe2"] == HAS_POE2

        bad = client.post("/api/sessions/import", json={"code": "not-a-valid-pob-code"})
        assert bad.status_code == 400
        assert "error" in bad.json()


def test_health_reports_installed_manifest_versions_without_starting_an_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POB2_REPO_ROOT", str(tmp_path))
    version = ET.parse(default_repo_root() / "manifest.xml").find("Version")
    assert version is not None

    def no_engine(_game: str) -> Engine:
        pytest.fail("Health must read manifests without starting a worker")

    with TestClient(create_app(engine_factory=no_engine)) as client:

        def versions() -> dict[str, str | None]:
            response = client.get("/api/health")
            response.raise_for_status()
            return response.json()["versions"]

        assert versions() == {"poe1": version.get("number"), "poe2": None}
        manifest = tmp_path / "manifest.xml"
        for number in ("0.24.0", "1.0.0"):
            manifest.write_text(
                f'<PoBVersion><Version number="{number}"/></PoBVersion>',
                encoding="utf-8",
            )
            assert versions()["poe2"] == number
        manifest.write_bytes(b'<PoBVersion><Version number="incomplete"/>')
        assert versions()["poe2"] is None


def test_tree_batch_rejects_bad_inputs_before_opening_a_session(tmp_path: Path) -> None:
    route = "/api/sessions/missing/tree/batch"
    op = {"action": "allocate", "nodeId": 1}
    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        for body in [
            [],
            {"ops": [op]},
            {"expectedRevision": True, "ops": [op]},
            {"expectedRevision": -1, "ops": [op]},
            {"expectedRevision": 0, "ops": []},
            {"expectedRevision": 0, "ops": [op] * 121},
        ]:
            res = client.post(route, json=body)
            assert res.status_code == 400 and res.json()["code"] == "invalid_argument"
            assert res.json()["error"] and res.json()["details"] == {}
        for invalid in [
            {},
            {"action": "refund", "nodeId": 2},
            {"action": "allocate", "nodeId": False},
            {**op, "weaponSet": 4},
            {**op, "masteryEffect": None},
            {**op, "variantEffect": -1},
            {**op, "variantEffect": "bad"},
            {**op, "action": "deallocate", "variantEffect": 1},
            {**op, "attributeIndex": 0},
            {**op, "attribute": ""},
            {**op, "attribute": "   "},
            {**op, "attribute": "x" * 65},
            {**op, "attribute": 123},
            {**op, "action": "deallocate", "attribute": "Str"},
        ]:
            res = client.post(route, json={"expectedRevision": 0, "ops": [op, invalid]})
            assert res.status_code == 400 and res.json()["details"]["opIndex"] == 1
            assert res.json()["details"].get("action") == invalid.get("action")
            if type(invalid.get("nodeId")) is int:
                assert res.json()["details"]["nodeId"] == invalid["nodeId"]
        malformed = client.post(
            route, content=b"{", headers={"Content-Type": "application/json"}
        )
        assert (
            malformed.status_code == 400
            and malformed.json()["code"] == "invalid_argument"
        )
        assert (
            client.post(
                route, json={"expectedRevision": 0, "ops": [op] * 120}
            ).status_code
            == 404
        )


def test_tree_batch_is_one_revision_and_one_undo(
    witch: Engine,
    tmp_path: Path,
    item_artwork: ItemAssets,
) -> None:
    node = next(
        n
        for n in witch.nodes(allocated=False, max_path_dist=3, paths=True)
        if n["type"] == "Normal" and n["pathDist"] == 3
    )
    target = node["id"]
    with TestClient(
        create_app(session_store_dir=tmp_path, item_assets=item_artwork)
    ) as client:
        original = client.post(
            "/api/sessions/import", json={"xml": witch.save_xml()}
        ).json()
        route = f"/api/sessions/{original['sessionId']}"
        batch = route + "/tree/batch"
        ops = [
            {"action": "allocate", "nodeId": target},
            {"action": "deallocate", "nodeId": target},
        ]
        response = client.post(batch, json={"ops": ops, "expectedRevision": 0})
        assert response.status_code == 200, response.text
        changed = response.json()
        assert changed.keys() == original.keys()
        assert changed["history"]["revision"] == changed["history"]["undoCount"] == 1
        assert changed["history"]["undoAction"] == "tree.batch"
        assert set(changed["tree"]["allocatedIds"]) - set(
            original["tree"]["allocatedIds"]
        ) == set(node["path"][:-1])
        stale = client.post(batch, json={"ops": ops, "expectedRevision": 0})
        assert stale.status_code == 409 and stale.json()["code"] == "stale_revision"
        duplicate = client.post(
            batch, json={"ops": [ops[0], ops[0]], "expectedRevision": 1}
        )
        assert duplicate.status_code == 400
        assert duplicate.json()["details"] == {
            "opIndex": 1,
            "action": "allocate",
            "nodeId": target,
        }
        current = client.get(route).json()
        assert (
            current["tree"] == changed["tree"]
            and current["history"] == changed["history"]
        )
        undo = client.post(route + "/undo", json={"expectedRevision": 1}).json()
        assert undo["tree"] == original["tree"] and undo["history"]["undoCount"] == 0
        redo = client.post(route + "/redo", json={"expectedRevision": 2}).json()
        assert redo["tree"] == changed["tree"] and redo["history"]["revision"] == 3
        same = client.post(batch, json={"ops": ops, "expectedRevision": 3}).json()
        assert same["tree"] == redo["tree"] and same["history"] == redo["history"]


def test_tree_batch_detects_a_changed_tree_before_applying_clicks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    item_artwork: ItemAssets,
) -> None:
    monkeypatch.setattr(web_sessions, "resolve_repo_root", lambda **_: tmp_path)
    versions = tmp_path / "src" / "GameVersions.lua"
    versions.parent.mkdir()
    versions.write_text("-- before", encoding="utf-8")
    with TestClient(
        create_app(session_store_dir=tmp_path / "sessions", item_assets=item_artwork)
    ) as client:
        created = client.post("/api/sessions/new", json={"level": 20}).json()
        route = f"/api/sessions/{created['sessionId']}"
        exported = client.get(route + "/export").json()
        versions.write_text("-- changed tree data", encoding="utf-8")
        fixed = created["tree"]["allocatedIds"][0]
        result = client.post(
            route + "/tree/batch",
            json={
                "expectedRevision": 0,
                "ops": [{"action": "deallocate", "nodeId": fixed}],
            },
        )
        assert (
            result.status_code == 409 and result.json()["code"] == "tree_data_changed"
        )
        assert client.get(route + "/export").json() == exported


@pytest.mark.skipif(not HAS_POE2, reason="requires the PoE2 checkout")
def test_tree_batch_rejected_on_a_new_web_build_keeps_its_attribute_brush(
    poe2_engine: Engine,
    tmp_path: Path,
    item_artwork: ItemAssets,
) -> None:
    poe2_engine.set_class("Sorceress")
    attributes = sorted(
        (
            n
            for n in poe2_engine.nodes(allocated=False)
            if n.get("isAttribute") and n.get("pathDist")
        ),
        key=lambda n: (n["pathDist"], n["id"]),
    )
    first = attributes[0]["id"]
    start = poe2_engine.nodes(allocated=True, types=["ClassStart"])[0]["id"]
    with TestClient(
        create_app(session_store_dir=tmp_path, item_assets=item_artwork)
    ) as client:
        new = client.post(
            "/api/sessions/new", json={"game": "poe2", "level": 60}
        ).json()
        batch = f"/api/sessions/{new['sessionId']}/tree/batch"
        pick = {"action": "allocate", "nodeId": first, "attribute": "Int"}
        before = client.post(batch, json={"ops": [pick], "expectedRevision": 0}).json()
        assert before["tree"]["attributeChoices"][str(first)]["name"] == "Intelligence"
        bad = client.post(
            batch,
            json={
                "expectedRevision": 1,
                "ops": [
                    {**pick, "attribute": "Str"},
                    {"action": "deallocate", "nodeId": start},
                ],
            },
        )
        assert bad.status_code == 400 and bad.json()["details"]["opIndex"] == 1
        other = next(
            n["id"] for n in attributes if n["id"] not in before["tree"]["allocatedIds"]
        )
        after = client.post(
            batch,
            json={
                "expectedRevision": 1,
                "ops": [{"action": "allocate", "nodeId": other}],
            },
        ).json()
        assert after["history"]["revision"] == 2
        assert {
            after["tree"]["attributeChoices"][str(n)]["name"] for n in (other, first)
        } == {"Intelligence"}


def test_node_delta_route_matches_allocate_and_cascading_refund(
    witch: Engine, item_artwork: ItemAssets
) -> None:
    with TestClient(create_app(item_assets=item_artwork)) as client:
        response = client.post(
            "/api/sessions/import", json={"game": "poe1", "xml": witch.save_xml()}
        )
        assert response.status_code == 201, response.text
        state = response.json()
        route = f"/api/sessions/{state['sessionId']}"
        preview_url = route + "/tree/node-delta"
        target = next(
            n
            for n in witch.nodes(allocated=False, max_path_dist=4, paths=True)
            if n["type"] == "Normal" and n["pathDist"] >= 3
        )
        start = next(n["id"] for n in witch.nodes(allocated=True, types=["ClassStart"]))
        foreign = next(
            n["id"] for n in witch.nodes(ascendancy="Juggernaut", types=["Notable"])
        )
        assert client.get(preview_url).status_code == 400
        assert (
            client.get(
                preview_url, params={"nodeId": target["id"], "weaponSet": 4}
            ).status_code
            == 400
        )
        # 세트 1~3은 형식상 받되, PoE 1에는 무기 세트 패시브가 없다고 엔진이 알린다.
        poe1_set = client.get(
            preview_url, params={"nodeId": target["id"], "weaponSet": 3}
        ).json()
        assert not poe1_set["reachable"] and poe1_set["deltas"] == []
        assert "Path of Exile 2" in poe1_set["reason"]
        assert (
            client.get(
                "/api/sessions/missing/tree/node-delta", params={"nodeId": start}
            ).status_code
            == 404
        )
        xml = client.get(route + "/export").json()["xml"]
        for blocked in (start, foreign):
            unavailable = client.get(preview_url, params={"nodeId": blocked}).json()
            assert not unavailable["reachable"] and unavailable["reason"]
            assert unavailable["points"] == 0 and unavailable["deltas"] == []
        response = client.get(preview_url, params={"nodeId": target["id"]})
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        allocation = response.json()
        assert allocation["action"] == "allocate" and allocation["reachable"]
        assert allocation["pathIds"] == target["path"]
        assert allocation["points"] == len(target["path"])
        assert allocation["reason"] is None
        assert client.get(route + "/export").json()["xml"] == xml
        allocated = client.post(
            route + "/tree/allocate", json={"nodeId": target["id"]}
        ).json()
        measured = next(
            row for row in allocation["deltas"] if row["key"] == "CombinedDPS"
        )
        assert measured["before"] == pytest.approx(state["stats"]["CombinedDPS"])
        assert measured["after"] == pytest.approx(allocated["stats"]["CombinedDPS"])
        assert measured["pct"] == pytest.approx(
            100 * measured["delta"] / measured["before"]
        )
        root = target["path"][0]
        refund = client.get(preview_url, params={"nodeId": root}).json()
        assert refund["action"] == "deallocate" and refund["reachable"]
        assert set(refund["pathIds"]) == set(target["path"])
        difference = next(
            row for row in refund["deltas"] if row["key"] == "CombinedDPS"
        )
        assert difference["delta"] == pytest.approx(-measured["delta"])
        actual = client.post(route + "/tree/deallocate", json={"nodeId": root}).json()
        assert difference["after"] == pytest.approx(actual["stats"]["CombinedDPS"])


def test_hover_protects_other_visitors_and_leaves_storage_read_only(
    witch: Engine,
    item_artwork: ItemAssets,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limit = worker_status()["active"] + 2
    monkeypatch.setenv("POB_AI_MAX_WORKERS", str(limit))
    socket = sockets(witch, "Large")[0]["id"]
    witch.equip(f"Jewel {socket}", raw=LARGE_CLUSTER)
    witch.allocate(socket)
    class_start = witch.nodes(allocated=True, types=["ClassStart"])[0]["id"]
    with TestClient(
        create_app(session_store_dir=tmp_path, item_assets=item_artwork)
    ) as client:
        first = client.post("/api/sessions/import", json={"xml": witch.save_xml()})
        second = client.post("/api/sessions/new", json={"className": "Witch"})
        assert first.status_code == second.status_code == 201
        one, two = first.json()["sessionId"], second.json()["sessionId"]
        hover = f"/api/sessions/{one}/tree/node-delta"

        def active(client: TestClient) -> set[str]:
            return {
                s["sessionId"]
                for s in client.get("/api/sessions").json()["sessions"]
                if s["active"]
            }

        with closing(sqlite3.connect(tmp_path / "sessions.sqlite3")) as db:
            db.execute("""CREATE TRIGGER reject_hover_write BEFORE UPDATE ON sessions
                          BEGIN SELECT RAISE(ABORT, 'hover wrote to SQLite'); END""")
        assert active(client) == {one, two}
        busy = client.get(hover, params={"nodeId": socket})
        assert busy.status_code == 503 and busy.json()["code"] == "server_busy"
        assert int(busy.headers["Retry-After"]) == busy.json()["retryAfter"] > 0
        assert client.get(hover, params={"nodeId": class_start}).status_code == 200
        assert active(client) == {one, two}
        monkeypatch.setenv("POB_AI_MAX_WORKERS", str(limit + 1))
        preview = client.get(hover, params={"nodeId": socket})
        assert preview.status_code == 200 and socket in preview.json()["pathIds"]
        assert active(client) == {one, two}

    # A cold snapshot lookup and restoration must also avoid writing the durable LRU.
    app = create_app(
        session_store_dir=tmp_path, item_assets=item_artwork, max_sessions=1
    )
    with TestClient(app, base_url="https://testserver") as client:

        async def aborted(sid: str, *, after_lookup: bool) -> list[int]:
            events: list[Message] = []
            if after_lookup:
                events.append({"type": "http.request", "body": b""})
            events.append({"type": "http.disconnect"})
            statuses: list[int] = []

            async def receive() -> Message:
                return events.pop(0)

            async def send(message: Message) -> None:
                if message["type"] == "http.response.start":
                    statuses.append(message["status"])

            scope: Scope = {
                "type": "http",
                "method": "GET",
                "scheme": "http",
                "path": f"/api/sessions/{sid}/tree/node-delta",
                "headers": [],
                "query_string": f"nodeId={class_start}".encode(),
                "http_version": "1.1",
            }
            await app(scope, receive, send)
            return statuses

        assert asyncio.run(aborted("missing", after_lookup=False)) == [499]
        assert asyncio.run(aborted(one, after_lookup=True)) == [499]
        assert not active(client)
        assert client.get(hover, params={"nodeId": class_start}).status_code == 200
        cold = client.get(
            f"/api/sessions/{two}/tree/node-delta", params={"nodeId": class_start}
        )
        assert cold.status_code == 503 and cold.json()["code"] == "server_busy"
        assert active(client) == {one}
        # An actual SQLite failure on exactly the same route is an unexpected 503.
        with closing(sqlite3.connect(tmp_path / "sessions.sqlite3")) as db:
            db.execute("ALTER TABLE sessions RENAME TO unavailable")
            try:
                unavailable = client.get(hover, params={"nodeId": class_start})
                assert unavailable.status_code == 503
                assert unavailable.json()["code"] == "session_store_unavailable"
            finally:
                db.execute("ALTER TABLE unavailable RENAME TO sessions")
        # 기본 최고 관리자 계정 세션 쿠키로 운영 집계를 조회한다.
        admin_store = AuthStore(tmp_path)
        admin_user = admin_store.upsert_google_user(
            google_sub="sub-hover-admin",
            email="parkjack185@gmail.com",
            display_name="OwnerAdmin",
        )
        client.cookies.set(
            AUTH_COOKIE_NAME, admin_store.create_session(admin_user.user_id)
        )
        summary = client.get("/api/admin/overview").json()["summary"]
        assert summary["hoverBusy503_24h"] == 2
        assert summary["unexpectedErrors5xx_24h"] == 1 and summary["errors5xx_24h"] == 3


def test_new_session_process_capacity_timeout_keeps_the_last_saved_build(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    item_artwork: ItemAssets,
) -> None:
    baseline = worker_status()["active"]
    limit = max(2, baseline + 1)
    monkeypatch.setenv("POB_AI_MAX_WORKERS", str(limit))

    def factory(game: GameId) -> Engine:
        return Engine(game=game, workers=1, startup_timeout=15)

    def app():
        return create_app(
            session_store_dir=tmp_path,
            session_store_limit=1,
            engine_factory=factory,
            item_assets=item_artwork,
        )

    with TestClient(app()) as client:
        original = client.post("/api/sessions/new", json={"level": 11})
        assert original.status_code == 201
        sid = original.json()["sessionId"]
        owner_cookies = dict(client.cookies)
    with TestClient(app(), cookies=owner_cookies) as client:
        with ExitStack() as external:
            for _ in range(limit - baseline):
                external.enter_context(Engine(game="poe1", workers=1))
            start = time.monotonic()
            rejected = client.post("/api/sessions/new", json={"level": 22})
            assert (
                time.monotonic() - start < 10
            )  # The native startup timeout is independently 15 s.
            assert (
                rejected.status_code == 503 and rejected.json()["code"] == "server_busy"
            )
            assert (
                int(rejected.headers["Retry-After"])
                == rejected.json()["retryAfter"]
                > 0
            )
            assert [
                s["sessionId"] for s in client.get("/api/sessions").json()["sessions"]
            ] == [sid]
            batch = client.post(
                f"/api/sessions/{sid}/tree/batch",
                json={
                    "expectedRevision": 0,
                    "ops": [{"action": "allocate", "nodeId": 1}],
                },
            )
            assert batch.status_code == 503 and batch.json()["code"] == "server_busy"
            assert int(batch.headers["Retry-After"]) == batch.json()["retryAfter"] > 0
        accepted = client.post("/api/sessions/new", json={"level": 22})
        assert accepted.status_code == 201 and accepted.json()["summary"]["level"] == 22
        assert [
            s["sessionId"] for s in client.get("/api/sessions").json()["sessions"]
        ] == [accepted.json()["sessionId"]]


def test_initial_http_state_is_ready_before_a_new_build_evicts_the_last_one(
    tmp_path: Path, item_artwork: ItemAssets, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(
        session_store_dir=tmp_path,
        session_store_limit=1,
        max_sessions=1,
        item_assets=item_artwork,
    )
    with TestClient(app) as client:
        first = client.post("/api/sessions/new", json={"level": 11})
        assert first.status_code == 201
        first_id = first.json()["sessionId"]
        snapshot, resume = Event(), Event()
        read_config = Engine.get_config

        def observed_config(
            engine: Engine, *, include_view: bool = False
        ) -> dict[str, Any]:
            result = read_config(engine, include_view=include_view)
            if include_view:
                snapshot.set()
                assert resume.wait(10)
            return result

        monkeypatch.setattr(Engine, "get_config", observed_config)
        with ThreadPoolExecutor(max_workers=1) as pool:
            arrival = pool.submit(client.post, "/api/sessions/new", json={"level": 22})
            try:
                assert snapshot.wait(5)
                with closing(sqlite3.connect(tmp_path / "sessions.sqlite3")) as db:
                    assert db.execute("SELECT session_id FROM sessions").fetchall() == [
                        (first_id,)
                    ]
            finally:
                resume.set()
            created = arrival.result(timeout=5)
        assert created.status_code == 201 and created.json()["summary"]["level"] == 22
        assert [
            s["sessionId"] for s in client.get("/api/sessions").json()["sessions"]
        ] == [created.json()["sessionId"]]


@pytest.mark.skipif(not HAS_POE2, reason="requires a PoB2 checkout")
def test_surrounded_tooltip_reports_native_radius_movement_defences_and_accuracy(
    item_artwork: ItemAssets,
    poe2_engine: Engine,
) -> None:
    poe2_engine.set_class("Warrior", "Titan")
    poe2_engine.set_level(90)
    poe2_engine.set_config(
        {"conditionSurrounded": True},
        custom_mods="+200 to Evasion Rating\nGain Deflection Rating equal to 50% of Evasion Rating",
    )
    nodes = {n["name"]: n["id"] for n in poe2_engine.nodes(types=["Notable"])}
    for name in ("Tactical Retreat", "Favourable Odds", "Frantic Fighter"):
        poe2_engine.allocate(nodes[name])
    presence = min(
        (
            n
            for n in poe2_engine.nodes(allocated=False, paths=True)
            if n.get("path") and n["stats"] == ["20% increased Presence Area of Effect"]
        ),
        key=lambda n: n["pathDist"],
    )
    cases = (
        (nodes["Tactical Retreat"], {"EffectiveMovementSpeedMod": "pct"}),
        (
            nodes["Favourable Odds"],
            {"DeflectionRating": "flat", "AilmentThreshold": "flat"},
        ),
        (
            nodes["Frantic Fighter"],
            {"HitChance": "pct", "MainHand.Accuracy": "flat"},
        ),
        (nodes["Paranoia"], {"SurroundedRadiusMetres": "metres"}),
        (presence["id"], {"PresenceRadiusMetres": "metres"}),
    )
    xml = poe2_engine.save_xml()
    with TestClient(create_app(item_assets=item_artwork)) as client:
        response = client.post(
            "/api/sessions/import", json={"game": "poe2", "xml": xml}
        )
        assert response.status_code == 201
        route = f"/api/sessions/{response.json()['sessionId']}"
        initial = client.get(route + "/export").json()["xml"]
        for node_id, units in cases:
            preview = client.get(
                route + "/tree/node-delta", params={"nodeId": node_id}
            ).json()
            rows = {r["key"]: r for r in preview["deltas"]}
            before = poe2_engine.evaluate(list(units))["stats"]
            if preview["action"] == "allocate":
                poe2_engine.allocate(node_id)
            else:
                poe2_engine.deallocate(node_id)
            after = poe2_engine.evaluate(list(units))["stats"]
            for key, unit in units.items():
                scale = 100 if key == "EffectiveMovementSpeedMod" else 1
                assert rows[key]["unit"] == unit
                assert rows[key]["before"] == pytest.approx(before[key] * scale)
                assert rows[key]["after"] == pytest.approx(after[key] * scale)
            poe2_engine.load_xml(xml)
        assert client.get(route + "/export").json()["xml"] == initial


@pytest.mark.parametrize(
    ("game", "class_name", "skill"),
    [
        ("poe1", "Witch", "Arc"),
        pytest.param(
            "poe2",
            "Sorceress",
            "Spark",
            marks=pytest.mark.skipif(not HAS_POE2, reason="PoB2 체크아웃이 필요합니다"),
        ),
    ],
)
def test_workspace_catalogue_and_native_combat_presets(
    game: str, class_name: str, skill: str, item_artwork: ItemAssets
) -> None:
    with TestClient(create_app(item_assets=item_artwork)) as client:
        response = client.get(f"/api/games/{game}/catalogue")
        assert response.status_code == 200, response.text
        catalogue = response.json()
        assert {p["id"] for p in catalogue["configPresets"]} == {
            "honest",
            "pinnacle",
            "mapping",
            "boss",
            "uber",
            "reset_combat",
            "reset",
        }
        assert all(
            p[key]
            for p in catalogue["configPresets"]
            for key in ("labelKo", "labelEn", "descriptionKo", "descriptionEn")
        )
        boss = next(
            row for row in catalogue["configOptions"] if row["var"] == "enemyIsBoss"
        )
        assert boss["section"] == "Enemy Stats" and boss["default"] == "Pinnacle"
        assert [entry["value"] for entry in boss["choices"]] == [
            "None",
            "Boss",
            "Pinnacle",
            "Uber",
        ]
        assert all(entry["label"] for entry in boss["choices"])
        assert (
            next(g for g in catalogue["gems"] if g["name"] == skill)["color"] == "int"
        )
        assert {g["color"] for g in catalogue["gems"]} >= {"str", "dex", "int"}

        created = client.post(
            "/api/sessions/new",
            json={
                "game": game,
                "className": class_name,
                "level": 60,
                "mainSkill": {"gems": [{"name": skill, "level": 1}]},
            },
        )
        assert created.status_code == 201, created.text
        initial = created.json()
        assert initial["skills"]["groups"][0]["gems"][0]["color"] == "int"
        assert boss["optionId"] in initial["config"]["visibleOptionIds"]
        assert initial["config"]["activeSetId"] == "1"
        assert isinstance(initial["config"]["conditionChecks"], list)
        expected_blank_boons = (
            {
                "questPoe2VoranasBoon": True,
                "questPoe2UhtredsBoon": True,
                "questPoe2MedvedsBoon": True,
            }
            if game == "poe2"
            else {}
        )
        assert initial["config"]["changed"] == expected_blank_boons
        for boon_key in expected_blank_boons:
            assert initial["config"]["values"][boon_key] is True
        assert {
            "Str",
            "Dex",
            "Int",
            "Armour",
            "Evasion",
            "MovementSpeedMod",
        } <= initial["stats"].keys()

        route = f"/api/sessions/{initial['sessionId']}/config"

        def configure(**body: Any) -> dict[str, Any]:
            result = client.put(route, json=body)
            assert result.status_code == 200, result.text
            return result.json()["config"]

        by_var = {row["var"]: row for row in catalogue["configOptions"]}
        low = client.get(route + "/tooltip/" + by_var["conditionLowLife"]["optionId"])
        assert low.status_code == 200, low.text
        life = low.json()
        threshold = re.search(r"(\d+(?:\.\d+)?%) Life reserved", life["tooltip"])
        assert threshold and threshold[1] in life["tooltipKo"]
        assert "낮은 생명력" in life["tooltipKo"]
        configure(values={"presetBossSkills": "Shaper Slam"})
        selected = client.get(
            route + "/tooltip/" + by_var["presetBossSkills"]["optionId"]
        )
        assert selected.status_code == 200, selected.text
        assert "Shaper Slam" in selected.json()["tooltip"]
        assert "우주의 상처" in selected.json()["tooltipKo"]
        assert "100%" in selected.json()["tooltipKo"]
        assert client.get(route + "/tooltip/unknown-option").status_code == 404

        custom = "+10 to maximum Life"
        configure(values={"enemyIsBoss": "Uber", "enemyLevel": 70}, customMods=custom)
        honest = configure(preset="honest")
        assert honest["values"]["enemyIsBoss"] == "Uber"
        assert all(
            honest["values"][key] == value
            for key, value in honest_combat_config(initial["game"]).items()
        )
        pinnacle = configure(preset="pinnacle")
        assert pinnacle["values"]["enemyIsBoss"] == "Pinnacle"
        assert "enemyLevel" not in pinnacle["changed"]
        mapping = configure(preset="mapping", values={"enemyLevel": 68})
        assert mapping["values"]["enemyIsBoss"] == "None"
        assert mapping["changed"]["enemyLevel"] == 68
        for preset, native in (("boss", "Boss"), ("uber", "Uber")):
            assert configure(preset=preset)["values"]["enemyIsBoss"] == native
        explicit: bool | str
        if game == "poe2":
            progress = next(
                row["var"]
                for row in catalogue["configOptions"]
                if row["section"] == "Quest Rewards" and row.get("default") is True
            )
            explicit = False
        else:
            progress, explicit = "bandit", "Alira"
        configure(values={progress: explicit})
        scoped = configure(preset="reset_combat")
        assert scoped["changed"] == {**expected_blank_boons, progress: explicit}
        assert scoped["customMods"] == custom
        assert client.put(route, json={"preset": "unsupported"}).status_code == 400
        reset = configure(preset="reset")
        assert reset["changed"] == {}
        assert reset["customMods"] == custom


def test_config_editor_preserves_groups_and_reports_physical_line_numbers(
    item_artwork: ItemAssets,
    engine: Engine,
) -> None:
    document = ET.fromstring(engine.save_xml())
    config = document.find("Config")
    assert config is not None
    config.set("activeConfigSet", "2")
    alternate = ET.SubElement(config, "ConfigSet", id="2", title="Boss setup")
    for title, enabled, text in (
        ("Kept note", "false", "This archived note is not a modifier"),
        ("Life", "true", "+10 to maximum Life"),
    ):
        ET.SubElement(
            alternate, "CustomModifierBlock", title=title, enabled=enabled
        ).text = text

    with TestClient(create_app(item_assets=item_artwork)) as client:
        imported = client.post(
            "/api/sessions/import",
            json={"xml": ET.tostring(document, encoding="unicode")},
        )
        assert imported.status_code == 201, imported.text
        state = imported.json()
        route = f"/api/sessions/{state['sessionId']}"
        editor = route + "/config"
        cfg = state["config"]
        assert (cfg["activeSetId"], cfg["activeSetTitle"]) == ("2", "Boss setup")
        note, life = cfg["customModsBlocks"]
        assert (note["index"], note["enabled"], life["index"]) == (0, False, 1)
        assert cfg["customMods"] == life["text"]
        original = client.get(route + "/export").json()["xml"]

        bad_text = "unused phrase\r\n\r\nunused phrase"
        group = {**life, "text": bad_text}
        body = {"customModsBlocks": [note, group]}
        errors = [
            {"blockIndex": 1, "lineNumber": line, "text": "unused phrase"}
            for line in (1, 3)
        ]
        checked = client.post(editor + "/validate-custom-mods", json=body)
        assert checked.json() == {"valid": False, "lines": errors}
        failed = client.put(editor, json={**body, "values": {"enemyIsBoss": "Uber"}})
        assert failed.status_code == 400
        assert failed.json()["code"] == "unsupported_modifier"
        assert failed.json()["details"]["lines"] == errors
        legacy_error = client.put(editor, json={"customMods": bad_text})
        assert legacy_error.status_code == 400
        assert legacy_error.json()["details"]["lines"][1] == {
            "lineNumber": 3,
            "text": "unused phrase",
        }
        assert client.put(editor, json={"customModsBlocks": {}}).status_code == 400
        assert (
            client.put(
                editor, json={"customMods": "", "customModsBlocks": []}
            ).status_code
            == 400
        )
        assert client.get(route + "/export").json()["xml"] == original

        blocks = [note, {**life, "text": "+15 to maximum Life"}]
        assert client.post(
            editor + "/validate-custom-mods", json={"customModsBlocks": blocks}
        ).json() == {"valid": True, "lines": []}
        saved = client.put(editor, json={"customModsBlocks": blocks}).json()
        assert saved["config"]["customModsBlocks"] == blocks
        assert saved["stats"]["Life"] == state["stats"]["Life"] + 5
        # A flat-text caller still replaces the active text and retains the inactive note.
        legacy = client.put(editor, json={"customMods": "+20 to maximum Life"}).json()
        assert legacy["config"]["customModsBlocks"] == [
            note,
            {**life, "text": "+20 to maximum Life"},
        ]
        after = ET.fromstring(client.get(route + "/export").json()["xml"])
        saved_inactive = after.find("Config/ConfigSet[@id='1']")
        original_inactive = ET.fromstring(original).find("Config/ConfigSet[@id='1']")
        assert saved_inactive is not None and original_inactive is not None
        assert ET.tostring(saved_inactive) == ET.tostring(original_inactive)
        note_path = "Config/ConfigSet[@id='2']/CustomModifierBlock[@title='Kept note']"
        saved_note, original_note = (
            after.find(note_path),
            ET.fromstring(original).find(note_path),
        )
        assert saved_note is not None and original_note is not None
        assert ET.tostring(saved_note) == ET.tostring(original_note)

        two_active = [
            *blocks,
            {
                "index": 2,
                "title": "Strength",
                "enabled": True,
                "text": "+5 to Strength",
            },
        ]
        grouped = client.put(editor, json={"customModsBlocks": two_active}).json()[
            "config"
        ]
        same = client.put(editor, json={"customMods": grouped["customMods"]}).json()[
            "config"
        ]
        assert same["customModsBlocks"] == two_active
        replaced = client.put(
            editor, json={"customMods": "+12 to maximum Life"}
        ).json()["config"]
        assert replaced["customMods"] == "+12 to maximum Life"
        assert replaced["customModsBlocks"] == [
            *[{**block, "enabled": False} for block in two_active],
            {
                "index": 3,
                "title": "Default",
                "enabled": True,
                "text": replaced["customMods"],
            },
        ]


def test_config_translations_work_with_offline_terms_and_keep_native_choice_values(
    tmp_path: Path,
    item_artwork: ItemAssets,
) -> None:
    def offline(_url: str) -> Any:
        raise OSError("test source offline")

    localization = LocalizationCatalog(tmp_path, fetch_json=offline)
    keywords = KeywordCatalog(tmp_path, fetch_json=offline, fetch_html=offline)
    with TestClient(
        create_app(
            item_assets=item_artwork, localization=localization, keywords=keywords
        )
    ) as client:
        bad = client.get("/api/games/unknown/config-i18n")
        assert bad.status_code == 400
        catalog = client.get("/api/games/poe1/catalogue").json()
        boss = next(r for r in catalog["configOptions"] if r["var"] == "enemyIsBoss")
        response = client.get("/api/games/poe1/config-i18n")
        assert response.status_code == 200, response.text
        pack = response.json()
        assert pack["fingerprint"] and pack["sections"]["Enemy Stats"]
        translated = pack["options"][boss["optionId"]]
        assert translated["label"] != boss["label"]
        assert set(translated["choices"]) == {
            choice["value"] for choice in boss["choices"]
        }


def test_workspace_rename_survives_worker_passivation_and_export(
    monkeypatch: pytest.MonkeyPatch, item_artwork: ItemAssets
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "1")
    with TestClient(create_app(max_sessions=1, item_assets=item_artwork)) as client:
        created = client.post(
            "/api/sessions/new",
            json={
                "name": "Before",
                "className": "Witch",
                "level": 42,
                "mainSkill": {"gems": [{"name": "Fireball", "level": 1}]},
            },
        )
        assert created.status_code == 201, created.text
        old = created.json()
        sid = old["sessionId"]
        route = f"/api/sessions/{sid}"
        invalid = client.patch(route + "/character", json={"name": "\n", "level": 60})
        assert invalid.status_code == 400

        renamed = client.patch(route + "/character", json={"name": "  보스 빌드  "})
        assert renamed.status_code == 200, renamed.text
        state = renamed.json()
        assert state["summary"] == {**old["summary"], "name": "보스 빌드"}
        assert state["stats"] == old["stats"]
        assert state["skills"] == old["skills"]

        assert (
            client.post("/api/sessions/new", json={"name": "Other"}).status_code == 201
        )
        parked = next(
            s
            for s in client.get("/api/sessions").json()["sessions"]
            if s["sessionId"] == sid
        )
        assert parked["name"] == "보스 빌드" and not parked["active"]
        assert client.get(route).json()["summary"]["name"] == "보스 빌드"
        assert client.get(route + "/export").json()["filename"] == "보스_빌드.xml"


@pytest.mark.parametrize(
    "game",
    [
        "poe1",
        pytest.param(
            "poe2",
            marks=pytest.mark.skipif(not HAS_POE2, reason="PoB2 체크아웃이 필요합니다"),
        ),
    ],
)
def test_workspace_items_expose_art_and_hover_details(
    item_artwork: ItemAssets, game: str
) -> None:
    with TestClient(create_app(item_assets=item_artwork)) as client:
        created = client.post("/api/sessions/new", json={"game": game, "level": 40})
        assert created.status_code == 201, created.text
        route = f"/api/sessions/{created.json()['sessionId']}/items"
        equipped = client.post(
            route + "/equip",
            json={
                "slot": "Ring 1",
                "raw": "Rarity: Rare\nTest Loop\nIron Ring\nItem Level: 84\n"
                "Implicits: 1\nAdds 1 to 4 Physical Damage to Attacks\n"
                "+25 to maximum Life\nCorrupted",
            },
        )
        assert equipped.status_code == 200, equipped.text
        item = next(
            slot["item"]
            for slot in equipped.json()["slots"]
            if slot["name"] == "Ring 1"
        )
        assert item["baseName"] == "Iron Ring" and item["corrupted"] is True
        assert item["itemLevel"] == 84
        assert "Adds 1 to 4 Physical Damage to Attacks" in item["implicits"]
        assert "+25 to maximum Life" in item["explicits"]
        url = f"/api/item-assets/{game}/image/{_ART_PATH}IronRing.webp"
        assert item["iconUrl"] == url

        detail = client.get(route + "/Ring%201").json()["slot"]["item"]
        assert detail["iconUrl"] == url and "Test Loop" in detail["raw"]
        assert detail["implicits"] == item["implicits"]
        choices = client.get(route + "/Ring%201/bases").json()
        assert (
            next(
                base["iconUrl"]
                for base in choices["bases"]
                if base["name"] == "Iron Ring"
            )
            == url
        )
        if game == "poe1":
            unique = next(
                row for row in choices["uniques"] if row["title"] == "Blackheart"
            )
            assert unique["iconUrl"].endswith("/Blackheart.webp")

        image = client.get(url)
        assert image.status_code == 200 and image.content == _ART_WEBP
        assert image.headers["content-type"] == "image/webp"
        assert image.headers["cache-control"] == "public, max-age=604800"
        assert client.get(url.replace(".webp", ".json")).status_code == 400


@pytest.mark.parametrize(
    ("game", "spectrum_bases", "test_default"),
    [
        (
            "poe1",
            ["Crimson Jewel", "Cobalt Jewel", "Viridian Jewel"],
            "Impossible Escape",
        ),
        pytest.param(
            "poe2",
            ["Emerald", "Ruby", "Sapphire"],
            "From Nothing",
            marks=pytest.mark.skipif(not HAS_POE2, reason="PoE2 checkout required"),
        ),
    ],
)
def test_unique_picker_uses_the_exact_native_base_and_preserves_failed_edits(
    item_artwork: ItemAssets,
    game: str,
    spectrum_bases: list[str],
    test_default: str,
) -> None:
    with TestClient(create_app(item_assets=item_artwork)) as client:
        state = client.post("/api/sessions/new", json={"game": game}).json()
        route = f"/api/sessions/{state['sessionId']}"
        items = route + "/items"
        slot = next(row["name"] for row in state["slots"] if row["kind"] == "jewel")
        mega = client.get(items + "/unique/Megalomaniac").json()["item"]
        assert len(mega["variants"]) > 100 and mega["altVariantSlots"] == 2
        assert mega["enchantModifiers"] if game == "poe2" else mega["explicits"]
        assert "iconUrl" in mega and "unsupportedLines" in mega
        url = items + "/unique/Grand Spectrum"
        for base in spectrum_bases:
            selected = client.get(url, params={"baseName": base}).json()["item"]
            assert selected["baseName"] == base
            result = client.post(
                items + "/equip",
                json={"slot": slot, "unique": "Grand Spectrum", "baseName": base},
            )
            assert result.status_code == 200, result.text
            worn = next(s["item"] for s in result.json()["slots"] if s["name"] == slot)
            assert (worn["baseName"], worn["explicits"]) == (
                base,
                selected["explicits"],
            )

        before = client.get(route + "/export").json()["xml"]
        assert client.get(url, params={"baseName": "Diamond Ring"}).status_code == 404
        refused = client.post(
            items + "/equip", json={"slot": slot, "unique": test_default}
        )
        assert (
            refused.status_code == 400
            and refused.json()["details"]["requiresVariant"] is True
        )
        assert (
            client.post(
                items + "/equip",
                json={"slot": slot, "unique": "Grand Spectrum", "flaskActive": True},
            ).status_code
            == 400
        )
        assert client.get(route + "/export").json()["xml"] == before


@pytest.mark.skipif(not HAS_POE2, reason="PoE2 checkout required")
def test_fixed_roll_jewel_and_native_grouped_item_edit_through_web(
    item_artwork: ItemAssets,
    poe2_engine: Engine,
) -> None:
    socket = sockets(poe2_engine, "none")[0]["id"]
    slot = f"Jewel {socket}"
    poe2_engine.allocate(socket)
    poe2_engine.equip(
        slot,
        raw="Rarity: UNIQUE\nMegalomaniac\nDiamond\nItem Level: 81\nImplicits: 2\n{enchant}Allocates Ruin\n{enchant}Allocates Adaptable Assault\n+17 to maximum Life\nCorrupted",
    )
    xml = poe2_engine.save_xml()
    with TestClient(create_app(item_assets=item_artwork)) as client:
        initial = client.post("/api/sessions/import", json={"xml": xml}).json()
        route = f"/api/sessions/{initial['sessionId']}"
        items = route + "/items"
        detail = client.get(f"{items}/{slot}").json()["slot"]["item"]
        assert "Variant: " not in detail["raw"]
        assert detail["variant"] == "Ruin" and detail["altVariants"] == [
            "Adaptable Assault"
        ]
        assert len(detail["variants"]) > 800 and detail["altVariantSlots"] == 1
        request = {"slot": slot, "raw": detail["raw"], "variant": "Abasement"}
        assert (
            client.post(
                items + "/equip",
                json={**request, "altVariants": ["Ruin", "Zone of Control"]},
            ).status_code
            == 400
        )
        assert (
            client.get(f"{items}/{slot}").json()["slot"]["item"]["raw"] == detail["raw"]
        )
        saved = client.post(items + "/equip", json={**request, "altVariants": ["Ruin"]})
        assert saved.status_code == 200, saved.text
        edited = client.get(f"{items}/{slot}").json()["slot"]["item"]
        assert edited["enchantModifiers"] == ["Allocates Abasement", "Allocates Ruin"]
        assert {n["name"] for n in edited["grantedPassives"]} == {"Abasement", "Ruin"}
        assert edited["explicits"] == ["+17 to maximum Life"]
        assert edited["corrupted"] and edited["itemLevel"] == 81
        assert "Variant: " not in edited["raw"]
        reloaded = client.post(
            "/api/sessions/import",
            json={"xml": client.get(route + "/export").json()["xml"]},
        ).json()
        again = client.get(
            f"/api/sessions/{reloaded['sessionId']}/items/{slot}"
        ).json()["slot"]["item"]
        assert (
            again["raw"] == edited["raw"]
            and again["grantedNodeIds"] == edited["grantedNodeIds"]
        )

        title = "Atziri's Splendour"
        catalogue = client.get(f"{items}/unique/{title}").json()["item"]
        groups = {"1": 3, "2": 6}
        assert all(
            option in catalogue["choices"]["groups"][group]
            for group, option in groups.items()
        )
        body = {"slot": "Body Armour", "unique": title}
        for invalid in ([3, 6], {"1": 9999}, {"01": 3}):
            assert (
                client.post(
                    items + "/equip", json={**body, "variantGroups": invalid}
                ).status_code
                == 400
            )
        assert (
            client.post(
                items + "/equip", json={**body, "variantGroups": groups}
            ).status_code
            == 200
        )
        armour = client.get(items + "/Body Armour").json()["slot"]["item"]
        assert armour["variantGroups"] == groups
        assert any(line.endswith("also Boots") for line in armour["explicits"])


@pytest.mark.skipif(not HAS_POE2, reason="PoE2 checkout required")
def test_web_equipment_changes_report_all_voices_socket_allocations(
    item_artwork: ItemAssets,
    poe2_engine: Engine,
) -> None:
    socket = sockets(poe2_engine, "none")[0]["id"]
    poe2_engine.allocate(socket)
    xml = poe2_engine.save_xml()

    with TestClient(create_app(item_assets=item_artwork)) as client:
        state = client.post("/api/sessions/import", json={"xml": xml}).json()
        items = f"/api/sessions/{state['sessionId']}/items"
        slot = f"Jewel {socket}"
        before = set(state["tree"]["allocatedIds"])
        result = client.post(
            items + "/equip",
            json={"slot": slot, "unique": "Voices", "variant": "4 Sinister Sockets"},
        )
        assert result.status_code == 200, result.text
        active = result.json()
        granted = sorted(set(active["tree"]["allocatedIds"]) - before)
        assert len(granted) == 4
        assert active["itemChange"] == {
            "slot": slot,
            "allocated": granted,
            "deallocated": [],
            "displaced": [],
        }
        result = client.post(items + "/unequip", json={"slot": slot})
        assert result.status_code == 200, result.text
        removed = result.json()
        assert set(removed["tree"]["allocatedIds"]) == before
        assert removed["itemChange"] == {
            "slot": slot,
            "allocated": [],
            "deallocated": granted,
            "displaced": [],
        }


@pytest.mark.parametrize(
    ("game", "class_name", "active", "support_name"),
    [
        ("poe1", "Witch", "Arc", "Lightning Penetration"),
        pytest.param(
            "poe2",
            "Sorceress",
            "Spark",
            "Considered Casting",
            marks=pytest.mark.skipif(not HAS_POE2, reason="PoB2 체크아웃이 필요합니다"),
        ),
    ],
)
def test_workspace_links_and_previews_native_gem_tooltips(
    item_artwork: ItemAssets, game: str, class_name: str, active: str, support_name: str
) -> None:
    with TestClient(create_app(item_assets=item_artwork)) as client:
        created = client.post(
            "/api/sessions/new",
            json={
                "game": game,
                "className": class_name,
                "level": 90,
                "mainSkill": {
                    "gems": [
                        {"name": active, "level": 5},
                        {"name": support_name, "level": 1},
                    ]
                },
            },
        )
        assert created.status_code == 201, created.text
        state = created.json()
        route = f"/api/sessions/{state['sessionId']}"
        equipped = state["skills"]["groups"][0]["gems"]

        catalogue = client.get(f"/api/games/{game}/catalogue").json()["gems"]
        for gem, name, is_support in zip(
            equipped, (active, support_name), (False, True), strict=True
        ):
            tooltip = gem["tooltip"]
            assert (tooltip["name"], tooltip["support"], tooltip["level"]) == (
                name,
                is_support,
                gem["level"],
            )
            assert any(s["stats"] for s in tooltip["statSets"])
            assert gem["iconUrl"].startswith(
                f"/api/item-assets/{game}/image/{_GEM_ART_PATH}"
            )
            assert (
                next(
                    row
                    for row in catalogue
                    if (row["name"], row["support"]) == (name, is_support)
                )["iconUrl"]
                == gem["iconUrl"]
            )
            image = client.get(gem["iconUrl"])
            assert image.status_code == 200 and image.content == _ART_WEBP

        url = route + "/skills/gem-tooltip"
        preview = client.get(
            url, params={"name": active, "level": 10, "quality": 20, "support": "0"}
        )
        assert preview.status_code == 200, preview.text
        assert preview.json()["iconUrl"] == equipped[0]["iconUrl"]
        assert preview.json()["tooltip"]["level"] == 10
        assert preview.json()["tooltip"]["quality"] == 20
        assert (
            preview.json()["tooltip"]["statSets"] != equipped[0]["tooltip"]["statSets"]
        )
        assert (
            client.get(url, params={"name": support_name, "support": "1"}).json()[
                "tooltip"
            ]["support"]
            is True
        )
        assert (
            client.get(url, params={"name": support_name, "support": "0"}).status_code
            == 400
        )
        assert (
            client.get(url, params={"name": active, "level": "bad"}).status_code == 400
        )
        assert (
            client.get(url, params={"name": active, "support": "yes"}).status_code
            == 400
        )
        assert client.get(url).status_code == 400
        assert client.get(route).json()["skills"] == state["skills"]


@pytest.mark.parametrize(
    ("game", "class_name", "active", "linked", "wrong_type"),
    [
        ("poe1", "Witch", "Arc", "Lightning Penetration", "Melee Physical Damage"),
        pytest.param(
            "poe2",
            "Sorceress",
            "Spark",
            "Considered Casting",
            "Rapid Attacks I",
            marks=pytest.mark.skipif(not HAS_POE2, reason="PoB2 체크아웃이 필요합니다"),
        ),
    ],
)
def test_skill_drawer_lists_native_supports_and_patches_one_socket(
    item_artwork: ItemAssets,
    game: str,
    class_name: str,
    active: str,
    linked: str,
    wrong_type: str,
) -> None:
    with TestClient(create_app(item_assets=item_artwork)) as client:
        created = client.post(
            "/api/sessions/new",
            json={
                "game": game,
                "className": class_name,
                "level": 90,
                "mainSkill": {
                    "gems": [
                        {"name": active, "level": 5, "quality": 8},
                        {"name": linked, "level": 1},
                    ]
                },
            },
        )
        assert created.status_code == 201, created.text
        state = created.json()
        route = f"/api/sessions/{state['sessionId']}/skills"
        before = state["skills"]["groups"][0]["gems"]
        assert before[1]["supported"] is True
        if game == "poe2":
            assert state["skills"]["usedLineageCount"] == 0

        supports = route + "/1/supports"
        response = client.get(supports)
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["groupIndex"] == 1 and payload["activeSkillName"] == active
        choices = {row["name"]: row for row in payload["supports"]}
        assert choices[linked]["reason"] == "already_socketed"
        assert choices[wrong_type]["reason"] == "incompatible"
        flags = [row["compatible"] for row in payload["supports"]]
        assert flags == sorted(flags, reverse=True) and any(flags)

        response = client.get(supports, params={"replaceIndex": 2})
        assert response.status_code == 200, response.text
        refreshed = {row["name"]: row for row in response.json()["supports"]}
        assert refreshed[linked]["compatible"] is True
        assert refreshed[linked]["reason"] is None and refreshed[linked]["iconUrl"]
        assert (
            client.get(supports, params={"replaceIndex": "invalid"}).status_code == 400
        )

        def patch(index: int, **updates: Any) -> list[dict[str, Any]]:
            result = client.patch(
                route + "/gem", json={"group": 1, "index": index, **updates}
            )
            assert result.status_code == 200, result.text
            return result.json()["skills"]["groups"][0]["gems"]

        changed = patch(1, level=7)
        assert changed[0]["name"] == active and changed[0]["quality"] == 8
        assert changed[0]["level"] == 7 and changed[1]["name"] == linked
        disabled = patch(2, enabled=False)
        assert (
            disabled[1]["enabled"] is False
            and disabled[1]["level"] == before[1]["level"]
        )
        assert len(patch(2, name=None)) == 1
        added = patch(2, name=linked, level=1)
        assert added[1]["supported"] is True and added[1]["enabled"] is True

        assert (
            client.patch(
                route + "/gem", json={"group": 1, "index": 3, "enabled": False}
            ).status_code
            == 400
        )
        assert client.get(supports).json()["activeSkillName"] == active


@pytest.mark.skipif(not HAS_POE2, reason="PoB2 체크아웃이 필요합니다")
def test_skill_drawer_edits_supports_of_a_poe2_granted_skill(
    item_artwork: ItemAssets,
) -> None:
    with TestClient(create_app(item_assets=item_artwork)) as client:
        created = client.post(
            "/api/sessions/new",
            json={
                "game": "poe2",
                "className": "Sorceress",
                "level": 90,
                "mainSkill": {"gems": [{"name": "Spark", "level": 10}]},
            },
        )
        assert created.status_code == 201, created.text
        route = f"/api/sessions/{created.json()['sessionId']}"
        equipped = client.post(
            route + "/items/equip",
            json={"slot": "Weapon 1", "unique": "Taryn's Shiver"},
        )
        assert equipped.status_code == 200, equipped.text
        group = next(
            g
            for g in equipped.json()["skills"]["groups"]
            if g.get("source") and g["gems"][0]["name"] == "Freezing Shards"
        )
        index = group["index"]
        original = group["gems"][0]
        assert original["isGem"] is False

        def patch(socket: int, **updates: Any) -> list[dict[str, Any]]:
            result = client.patch(
                route + "/skills/gem", json={"group": index, "index": socket, **updates}
            )
            assert result.status_code == 200, result.text
            return next(
                g["gems"]
                for g in result.json()["skills"]["groups"]
                if g["index"] == index
            )

        loaded = patch(2, name="Rapid Casting II")
        assert (
            loaded[0]["name"] == original["name"]
            and loaded[0]["sourceSlot"] == "Weapon 1"
        )
        assert (
            loaded[1]["name"] == "Rapid Casting II" and loaded[1]["supported"] is True
        )
        disabled = patch(2, enabled=False)
        assert (
            disabled[1]["name"] == "Rapid Casting II"
            and disabled[1]["enabled"] is False
        )
        assert len(patch(2, name=None)) == 1
        protected = client.patch(
            route + "/skills/gem", json={"group": index, "index": 1, "name": None}
        )
        assert protected.status_code == 400


@pytest.mark.skipif(not HAS_POE2, reason="PoB2 체크아웃이 필요합니다")
def test_poe2_skill_selection_and_append_preserve_granted_links_and_weapon_sets(
    tmp_path: Path, item_artwork: ItemAssets
) -> None:
    app = create_app(session_store_dir=tmp_path / "sessions", item_assets=item_artwork)
    with TestClient(app) as client:
        created = client.post(
            "/api/sessions/new",
            json={
                "game": "poe2",
                "className": "Sorceress",
                "level": 90,
                "mainSkill": {"gems": [{"name": "Spark"}]},
            },
        )
        assert created.status_code == 201, created.text
        route = f"/api/sessions/{created.json()['sessionId']}"

        def edit(method: str, path: str, **body: Any) -> dict[str, Any]:
            response = client.request(method, route + path, json=body)
            assert response.status_code == 200, response.text
            return response.json()["skills"]

        empty = edit("PUT", "/skills", groups=[])
        assert empty["groups"] == []
        edit("PATCH", "/skills/gem", group=1, index=1, name="Spark", support=False)
        edit("PATCH", "/skills/1/weapon-sets", weaponSets=[1])
        equipped = edit(
            "POST", "/items/equip", slot="Weapon 1 Swap", unique="Taryn's Shiver"
        )
        granted = next(g for g in equipped["groups"] if g.get("source"))
        index = granted["index"]
        edit("PATCH", "/skills/gem", group=index, index=2, name="Rapid Casting II")
        selected = edit("PUT", "/skills", mainSocketGroup=index)
        added = edit(
            "PATCH",
            "/skills/gem",
            group=len(selected["groups"]) + 1,
            index=1,
            name="Arc",
            support=False,
        )
        assert added["groups"][-1]["gems"][0]["name"] == "Arc"
        for skills in (selected, added):
            assert skills["mainSocketGroup"] == index
            assert skills["groups"][0]["weaponSets"]["effective"] == [1]
            main = skills["groups"][index - 1]
            assert main["weaponSets"]["effective"] == [2]
            assert [gem["name"] for gem in main["gems"]] == [
                "Freezing Shards",
                "Rapid Casting II",
            ]


def test_poe1_full_web_pob_flow_and_recommend(item_artwork: ItemAssets) -> None:
    """PoE1 빌드 임포트 → 트리 레이아웃 → 편집 → 진단 → 내보내기 → 3안 추천/SSE → 버전 열기."""
    if not POE1_SAMPLE.is_file():
        pytest.skip(f"PoE1 샘플 빌드가 없습니다: {POE1_SAMPLE}")
    code = POE1_SAMPLE.read_text(encoding="utf-8").strip()

    app = create_app(
        max_sessions=3, recommender=_make_stub_recommender(), item_assets=item_artwork
    )
    with TestClient(app) as client:
        # 1. 자동 게임 감지 임포트
        imp = client.post(
            "/api/sessions/import",
            json={"code": code, "game": "auto", "name": "Reliquarian Test"},
        )
        assert imp.status_code == 201, imp.text
        state = imp.json()
        sid = state["sessionId"]
        assert state["game"] == "poe1"
        assert state["profile"]["hasClusters"] is True
        assert state["profile"]["hasRunes"] is False
        assert state["stats"]["CombinedDPS"] > 0
        assert len(state["tree"]["allocatedIds"]) > 10

        # 게임 힌트 불일치 거부 검증
        mismatch = client.post(
            "/api/sessions/import",
            json={"code": code, "game": "poe2"},
        )
        assert mismatch.status_code == 400

        # 2. 패시브 트리 실좌표 레이아웃 + 스프라이트 매니페스트/시트 검증
        layout_res = client.get(f"/api/sessions/{sid}/tree-layout")
        assert layout_res.status_code == 200, layout_res.text
        layout = layout_res.json()
        assert layout["game"] == "poe1"
        assert len(layout["nodes"]) > 1000
        sample_node = layout["nodes"][0]
        assert {"id", "x", "y", "type", "name", "linked"}.issubset(sample_node.keys())
        assert any(n.get("iconKey") or n.get("icon") for n in layout["nodes"])

        manifest_res = client.get(
            f"/api/tree-assets/poe1/{layout['treeVersion']}/manifest"
        )
        assert manifest_res.status_code == 200, manifest_res.text
        manifest = manifest_res.json()
        assert len(manifest["icons"]) > 500
        assert len(manifest["frames"]) >= 4
        assert len(layout.get("ascendancies", [])) >= 19
        assert len(manifest.get("ascendancies", {})) >= 19
        first_asc = layout["ascendancies"][0]
        asc_rect = manifest["ascendancies"][first_asc["asset"]]
        asc_sheet_res = client.get(
            f"/api/tree-assets/poe1/{layout['treeVersion']}/sheet/{manifest['sheets'][asc_rect['sheet']]}"
        )
        assert asc_sheet_res.status_code == 200
        assert asc_sheet_res.content[:4] == b"RIFF"
        first_sheet = next(iter(manifest["sheets"].values()))
        sheet_res = client.get(
            f"/api/tree-assets/poe1/{layout['treeVersion']}/sheet/{first_sheet}"
        )
        assert sheet_res.status_code == 200
        assert len(sheet_res.content) > 1024

        # 3. Config Honest 프리셋 적용 & 진단
        cfg_res = client.put(
            f"/api/sessions/{sid}/config",
            json={"preset": "honest", "values": {}},
        )
        assert cfg_res.status_code == 200, cfg_res.text
        diag_res = client.get(f"/api/sessions/{sid}/diagnose")
        assert diag_res.status_code == 200, diag_res.text
        diag = diag_res.json()
        assert "basis" in diag
        assert "branch_audit" in diag
        assert "core_locks" in diag
        assert "damage_stat" in diag

        # 4. 내보내기 라운드트립
        exp_res = client.get(f"/api/sessions/{sid}/export")
        assert exp_res.status_code == 200
        exp = exp_res.json()
        assert exp["game"] == "poe1"
        assert "<PathOfBuilding" in exp["xml"]
        assert len(exp["code"]) > 40

        # 5. 비동기 3안 추천 실행 + 폴링 + SSE 스트림 + 추천 버전 새 세션 열기
        rec_res = client.post(
            f"/api/sessions/{sid}/recommend", json={"mode": "variants"}
        )
        assert rec_res.status_code == 202, rec_res.text
        job_id = rec_res.json()["jobId"]

        deadline = time.time() + 30.0
        job_data: dict[str, Any] = {}
        while time.time() < deadline:
            poll = client.get(f"/api/jobs/{job_id}")
            assert poll.status_code == 200
            job_data = poll.json()
            if job_data["status"] in ("finished", "failed"):
                break
            time.sleep(0.1)
        assert job_data["status"] == "finished", job_data
        assert job_data["mode"] == "variants"
        variants = job_data["result"]["variants"]
        assert [v["id"] for v in variants] == ["safe", "balanced", "endgame"]

        sse = client.get(f"/api/jobs/{job_id}/stream")
        assert sse.status_code == 200
        assert "event: progress" in sse.text
        assert "event: finished" in sse.text

        opened = client.post(
            f"/api/jobs/{job_id}/open-variant",
            json={"variantId": "balanced", "name": "Balanced Copy"},
        )
        assert opened.status_code == 201, opened.text
        opened_state = opened.json()
        assert opened_state["sessionId"] != sid
        assert opened_state["game"] == "poe1"

        # 추천안 직접 XML 다운로드 검증
        xml_res = client.get(f"/api/jobs/{job_id}/variants/balanced/xml")
        assert xml_res.status_code == 200, xml_res.text
        assert "<PathOfBuilding" in xml_res.text
        assert "attachment" in xml_res.headers.get("content-disposition", "")

        # 만료·없는 추천 작업 조회 시 repr 따옴표 없는 명확한 404 코드 반환 검증
        missing_job = client.get("/api/jobs/nonexistent_job_id")
        assert missing_job.status_code == 404
        missing_body = missing_job.json()
        assert missing_body["code"] == "recommend_job_not_found"
        assert not missing_body["error"].startswith("'")
        assert not missing_body["error"].endswith("'")

        # 시세 JSON 없이 디바인 예산 전달 시 400 거부, 유효한 pricesData 동반 시 202 허용
        no_price_budget = client.post(
            f"/api/sessions/{sid}/recommend",
            json={"maxDivines": 5},
        )
        assert no_price_budget.status_code == 400

        with_price_budget = client.post(
            f"/api/sessions/{sid}/recommend",
            json={
                "maxDivines": 5,
                "pricesData": {
                    "league": "TestLeague",
                    "game": "poe1",
                    "categories": {"UniqueArmour": []},
                },
            },
        )
        assert with_price_budget.status_code == 202, with_price_budget.text


def test_single_recommendation_settings_and_variant_exports(
    item_artwork: ItemAssets,
) -> None:
    app = create_app(recommender=_make_stub_recommender(), item_assets=item_artwork)
    with TestClient(app) as client:
        initial = client.post(
            "/api/sessions/new",
            json={
                "game": "poe1",
                "className": "Witch",
                "level": 1,
                "mainSkill": {"gems": [{"name": "Fireball", "level": 1}]},
            },
        )
        assert initial.status_code == 201, initial.text
        recommend = f"/api/sessions/{initial.json()['sessionId']}/recommend"
        for invalid in ({"mode": "fast"}, {"direction": "speed"}, ["single"]):
            response = client.post(recommend, json=invalid)
            assert response.status_code == 400, response.text
            assert "jobId" not in response.json()

        for options, expected in (
            ({}, "balanced"),
            ({"mode": "single", "direction": "sustain"}, "sustain"),
        ):
            response = client.post(recommend, json=options)
            assert response.status_code == 202, response.text
            job = response.json()
            assert (job["mode"], job["direction"]) == ("single", expected)
            job_path = f"/api/jobs/{job['jobId']}"
            stream = client.get(f"{job_path}/stream")
            assert stream.status_code == 200, stream.text
            assert "event: progress" in stream.text and "event: finished" in stream.text
            finished = client.get(job_path).json()["result"]
            assert (finished["mode"], finished["direction"]) == ("single", expected)
            assert [variant["id"] for variant in finished["variants"]] == ["balanced"]

        xml = client.get(f"{job_path}/variants/balanced/xml")
        assert xml.status_code == 200 and "<PathOfBuilding" in xml.text
        opened = client.post(f"{job_path}/open-variant", json={"variantId": "balanced"})
        assert opened.status_code == 201 and opened.json()["game"] == "poe1"


def test_low_worker_passivation_and_base_layout_isolation(
    monkeypatch: pytest.MonkeyPatch,
    item_artwork: ItemAssets,
) -> None:
    """POB_AI_MAX_WORKERS=2 환경에서 다중 세션·추천·최신 기본 레이아웃이 데드락 없이 동작한다."""
    if not POE1_SAMPLE.is_file():
        pytest.skip(f"PoE1 샘플 빌드가 없습니다: {POE1_SAMPLE}")
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "2")
    code = POE1_SAMPLE.read_text(encoding="utf-8").strip()

    app = create_app(
        max_sessions=3, recommender=_make_stub_recommender(), item_assets=item_artwork
    )
    with TestClient(app) as client:
        s1 = client.post("/api/sessions/import", json={"code": code, "name": "S1"})
        assert s1.status_code == 201, s1.text
        sid1 = s1.json()["sessionId"]

        s2 = client.post("/api/sessions/import", json={"code": code, "name": "S2"})
        assert s2.status_code == 201, s2.text
        sid2 = s2.json()["sessionId"]

        # s1이 패시베이션되어도 재조회 시 XML에서 투명하게 복원되어야 함
        revived = client.get(f"/api/sessions/{sid1}")
        assert revived.status_code == 200, revived.text
        assert revived.json()["stats"]["CombinedDPS"] > 0

        # 세션 구버전 레이아웃을 먼저 요청해도 /api/games/poe1/tree-layout은 최신 기본판을 반환해야 함
        _ = client.get(f"/api/sessions/{sid2}/tree-layout")
        base_layout = client.get("/api/games/poe1/tree-layout")
        assert base_layout.status_code == 200, base_layout.text
        assert len(base_layout.json()["nodes"]) > 1000

        # POB_AI_MAX_WORKERS=2에서도 추천 잡이 대기/타임아웃 없이 즉시 완료되어야 함
        rec = client.post(f"/api/sessions/{sid2}/recommend", json={})
        assert rec.status_code == 202, rec.text
        jid = rec.json()["jobId"]
        deadline = time.time() + 20.0
        snap: dict[str, Any] = {}
        while time.time() < deadline:
            snap = client.get(f"/api/jobs/{jid}").json()
            if snap["status"] in ("finished", "failed"):
                break
            time.sleep(0.1)
        assert snap["status"] == "finished", snap


@pytest.mark.skipif(not HAS_POE2, reason="PoB2 체크아웃이 필요합니다")
def test_poe2_multipart_upload_tree_runes_and_diagnose(
    item_artwork: ItemAssets,
) -> None:
    """PoE2 파일 업로드 임포트 → 4900+ 노드 트리 레이아웃 → 룬 슬롯 조회 → PoE2 진단."""
    if not POE2_SAMPLE.is_file():
        pytest.skip(f"PoE2 샘플 빌드가 없습니다: {POE2_SAMPLE}")
    raw_bytes = POE2_SAMPLE.read_bytes()

    app = create_app(
        max_sessions=2, recommender=_make_stub_recommender(), item_assets=item_artwork
    )
    with TestClient(app) as client:
        imp = client.post(
            "/api/sessions/import",
            data={"game": "auto"},
            files={"file": ("stormweaver-spark.txt", raw_bytes, "text/plain")},
        )
        assert imp.status_code == 201, imp.text
        state = imp.json()
        sid = state["sessionId"]
        assert state["game"] == "poe2"
        assert state["profile"]["hasRunes"] is True
        assert state["profile"]["hasSpirit"] is True
        assert state["profile"]["hasClusters"] is False

        layout_res = client.get(f"/api/sessions/{sid}/tree-layout")
        assert layout_res.status_code == 200, layout_res.text
        layout = layout_res.json()
        assert layout["game"] == "poe2"
        assert len(layout["nodes"]) > 3000
        assert any(n.get("iconKey") or n.get("icon") for n in layout["nodes"])

        poe2_manifest_res = client.get(
            f"/api/tree-assets/poe2/{layout['treeVersion']}/manifest"
        )
        assert poe2_manifest_res.status_code == 200, poe2_manifest_res.text
        poe2_manifest = poe2_manifest_res.json()
        assert len(poe2_manifest["icons"]) > 300
        assert len(poe2_manifest.get("sheetVersions", {})) >= 1
        assert len(layout.get("centerPortraits", {})) >= 6
        assert len(layout.get("ascendancies", [])) >= 12
        assert len(poe2_manifest.get("ascendancies", {})) >= 12
        storm = next(a for a in layout["ascendancies"] if a["name"] == "Stormweaver")
        storm_rect = poe2_manifest["ascendancies"][storm["asset"]]
        storm_sheet = poe2_manifest["sheets"][storm_rect["sheet"]]
        storm_ver = poe2_manifest["sheetVersions"][storm_rect["sheet"]]
        storm_res = client.get(
            f"/api/tree-assets/poe2/{layout['treeVersion']}/sheet/{storm_sheet}?v={storm_ver}"
        )
        assert storm_res.status_code == 200
        assert storm_res.content[:4] == b"RIFF"
        # 구 토큰 요청 시 409 Conflict로 구 캐시 오염 방지 검증
        stale_res = client.get(
            f"/api/tree-assets/poe2/{layout['treeVersion']}/sheet/{storm_sheet}?v=stale-token"
        )
        assert stale_res.status_code == 409
        poe2_sheet = next(iter(poe2_manifest["sheets"].values()))
        poe2_sheet_res = client.get(
            f"/api/tree-assets/poe2/{layout['treeVersion']}/sheet/{poe2_sheet}"
        )
        assert poe2_sheet_res.status_code == 200
        assert len(poe2_sheet_res.content) > 1024

        # PoE2 룬 정보 포함 장비 슬롯 상세 조회
        slot_res = client.get(f"/api/sessions/{sid}/items/Body%20Armour")
        assert slot_res.status_code == 200, slot_res.text
        slot_data = slot_res.json()
        assert "availableRunes" in slot_data

        # PoE2 diagnose 실측 통과 확인
        diag_res = client.get(f"/api/sessions/{sid}/diagnose")
        assert diag_res.status_code == 200, diag_res.text
        diag = diag_res.json()
        assert "basis" in diag
        assert "branch_audit" in diag
        assert "core_locks" in diag
        assert diag["branch_audit"]["tested"] >= 10
        assert json.dumps(diag)


@pytest.mark.skipif(not HAS_POE2, reason="PathOfBuilding-PoE2 체크아웃이 필요합니다")
def test_poe2_variant_allocate_switch_delta_and_layout_metadata(
    tmp_path: Path,
    item_artwork: ItemAssets,
) -> None:
    """PoE2 선택형 전직(variantEffect) 할당·전환·연쇄 회수·델타와 PoE1/2 레이아웃 메타데이터를 검증한다."""
    with TestClient(
        create_app(
            session_store_dir=tmp_path,
            item_assets=item_artwork,
        )
    ) as client:
        created = client.post(
            "/api/sessions/new",
            json={
                "game": "poe2",
                "className": "Duelist",
                "ascendancy": "Master at Arms",
                "level": 90,
            },
        )
        assert created.status_code == 201, created.text
        state = created.json()
        sid = state["sessionId"]

        layout_res = client.get(f"/api/sessions/{sid}/tree-layout")
        assert layout_res.status_code == 200, layout_res.text
        nodes_by_id = {n["id"]: n for n in layout_res.json()["nodes"]}
        assert nodes_by_id[34566].get("isMultipleChoice") is True
        for opt_id in (37, 1718, 49874):
            assert nodes_by_id[opt_id].get("isMultipleChoiceOption") is True

        # node-delta가 variantEffect를 전달해 시뮬레이션하는지 확인
        delta_res = client.get(
            f"/api/sessions/{sid}/tree/node-delta?nodeId=60287&variantEffect=37397"
        )
        assert delta_res.status_code == 200, delta_res.text
        assert delta_res.json()["nodeId"] == 60287

        # 635(Lessons in War) -> Brinerot(20051) 선택 할당
        alloc_res = client.post(
            f"/api/sessions/{sid}/tree/allocate",
            json={"nodeId": 635, "variantEffect": 20051},
        )
        assert alloc_res.status_code == 200, alloc_res.text
        alloc_state = alloc_res.json()
        assert alloc_state["tree"]["variantChoices"]["635"]["effectId"] == 20051
        assert alloc_state["tree"]["variantChoices"]["635"]["name"] == "Brinerot"

        # Brinerot 조건부 하위 노드(2349 Deadly Current) 할당 후 Redblade(19007)로 전환 시 자동 회수 검증
        dep_res = client.post(
            f"/api/sessions/{sid}/tree/allocate",
            json={"nodeId": 2349},
        )
        assert dep_res.status_code == 200, dep_res.text
        assert 2349 in dep_res.json()["tree"]["allocatedIds"]

        switch_res = client.post(
            f"/api/sessions/{sid}/tree/allocate",
            json={"nodeId": 635, "variantEffect": 19007},
        )
        assert switch_res.status_code == 200, switch_res.text
        switched = switch_res.json()
        assert switched["tree"]["variantChoices"]["635"]["effectId"] == 19007
        assert switched["tree"]["variantChoices"]["635"]["name"] == "Redblade"
        assert 2349 not in switched["tree"]["allocatedIds"]

        # batch 엔드포인트도 variantEffect 전환을 정상 처리해야 한다
        batch_res = client.post(
            f"/api/sessions/{sid}/tree/batch",
            json={
                "expectedRevision": switched["history"]["revision"],
                "ops": [{"action": "allocate", "nodeId": 635, "variantEffect": 19993}],
            },
        )
        assert batch_res.status_code == 200, batch_res.text
        batched = batch_res.json()
        assert batched["tree"]["variantChoices"]["635"]["effectId"] == 19993
        assert batched["tree"]["variantChoices"]["635"]["name"] == "Mutewind"

        # PoE1 정적 레이아웃에 숙련 효과 목록(masteryEffects)이 노출되는지 확인
        poe1_created = client.post("/api/sessions/new", json={"game": "poe1"})
        assert poe1_created.status_code == 201, poe1_created.text
        poe1_sid = poe1_created.json()["sessionId"]
        poe1_layout = client.get(f"/api/sessions/{poe1_sid}/tree-layout").json()
        masteries = [n for n in poe1_layout["nodes"] if n["type"] == "Mastery"]
        assert masteries and any(len(m.get("masteryEffects") or []) > 0 for m in masteries)


def test_db_skills_lookup_returns_granted_skill_icons_and_etag(tmp_path: Path) -> None:
    """초경량 /api/db/{game}/skills-lookup이 부여 스킬 아이콘·ID·ETag 304를 반환한다."""
    from pob_ai.web.db_store import DbStore

    store = DbStore()
    if not store.has_game("poe2"):
        pytest.skip("PoE2 DB 번들이 필요합니다")

    with TestClient(
        create_app(
            session_store_dir=tmp_path,
            db_store=store,
        )
    ) as client:
        res = client.get("/api/db/poe2/skills-lookup")
        assert res.status_code == 200, res.text
        etag = res.headers.get("etag")
        assert etag
        not_mod = client.get(
            "/api/db/poe2/skills-lookup", headers={"If-None-Match": etag}
        )
        assert not_mod.status_code == 304

        payload = res.json()
        assert payload["game"] == "poe2"
        skills = payload["skills"]
        molten = skills["forge of the molten one"]
        assert molten["id"] == "forge-of-the-molten-one"
        assert molten["iconUrl"]

        gem_res = client.get(f"/api/db/poe2/gems/{molten['id']}")
        assert gem_res.status_code == 200, gem_res.text
        assert gem_res.json()["tooltip"]["name"] == "Forge of the Molten One"


def test_equip_rejects_malformed_types_as_400_and_overlay_error_logs_code(
    tmp_path: Path,
) -> None:
    """items/equip의 비정상 타입 입력은 500 대신 400으로 거절되고, OverlayError는 실제 코드로 기록된다."""
    from pob_ai.web.admin_analytics import AnalyticsStore

    with TestClient(
        create_app(
            session_store_dir=tmp_path,
        )
    ) as client:
        created = client.post(
            "/api/sessions/new",
            json={"game": "poe2", "className": "Witch"},
        )
        assert created.status_code == 201, created.text
        sid = created.json()["sessionId"]

        for bad_payload in (
            {"slot": "Body Armour", "raw": "Rarity: Normal\nTattered Robe\n", "runes": 123},
            {"slot": "Body Armour", "raw": "Rarity: Normal\nTattered Robe\n", "runes": True},
            {"slot": "Belt", "unique": "Ingenuity", "variantGroups": [1, 2]},
            {"slot": "Flask 1", "raw": "Rarity: Normal\nLesser Life Flask\n", "flaskActive": "yes"},
        ):
            res = client.post(f"/api/sessions/{sid}/items/equip", json=bad_payload)
            assert res.status_code == 400, f"{bad_payload} -> {res.status_code} {res.text}"

        # OverlayError는 http_403 대신 실제 OverlayError.code를 error_logs에 남긴다.
        ov_res = client.post(
            "/api/overlay/trade-normalize",
            json={"game": "poe2", "raw": "Rarity: Normal\nIron Ring\n"},
            headers={"Origin": "https://evil.example"},
        )
        assert ov_res.status_code == 403
        assert ov_res.json()["code"] == "native_client_required"

    analytics = AnalyticsStore(tmp_path)
    rows = analytics.query_error_logs(limit=20)["items"]
    assert not any(r["statusCode"] == 500 for r in rows), rows
    assert any(
        r["path"] == "/api/overlay/trade-normalize" and r["code"] == "native_client_required"
        for r in rows
    ), rows


def test_tree_batch_and_node_delta_delegate_dynamic_attribute_options_to_engine(
    tmp_path: Path,
) -> None:
    """보관 트리(0_5)의 4~6번 속성 옵션과 1_0 미지원 옵션 판정을 HTTP가 막지 않고 Lua 엔진에 위임한다."""
    from pob_ai.engine import Engine

    # 1) 보관 트리 0_5 패스파인더 XML 생성 (노드 1140의 4번 옵션 Damage는 46454로 잠금/해금)
    eng = Engine(game="poe2")
    try:
        eng.new_build("Ranger")
        eng.set_class("Ranger", "Pathfinder")
        eng.set_skills([{"gems": [{"name": "Spark", "level": 10}]}])
        xml_1_0 = eng.save_xml()
        xml_0_5 = xml_1_0.replace('treeVersion="1_0"', 'treeVersion="0_5"')
    finally:
        eng.close()

    with TestClient(create_app(session_store_dir=tmp_path)) as client:
        # 1_0 트리에서는 노드 722에 Damage/4번 옵션을 넣으면 HTTP가 아닌 Lua 엔진이 거절(400)한다.
        s1 = client.post("/api/sessions/import", json={"xml": xml_1_0}).raise_for_status().json()
        sid1 = s1["sessionId"]
        rev1 = s1["history"]["revision"]
        bad_1_0 = client.post(
            f"/api/sessions/{sid1}/tree/batch",
            json={
                "expectedRevision": rev1,
                "ops": [{"action": "allocate", "nodeId": 722, "attributeIndex": 4, "attribute": "Damage"}],
            },
        )
        assert bad_1_0.status_code == 400 and bad_1_0.json()["code"] == "invalid_argument"

        # 0_5 보관 트리: 46454 해금 전에는 4번(Damage) 배치 및 node-delta가 잠금으로 거절/안내된다.
        s0 = client.post("/api/sessions/import", json={"xml": xml_0_5}).raise_for_status().json()
        sid0 = s0["sessionId"]
        rev0 = s0["history"]["revision"]
        locked_batch = client.post(
            f"/api/sessions/{sid0}/tree/batch",
            json={
                "expectedRevision": rev0,
                "ops": [{"action": "allocate", "nodeId": 1140, "attributeIndex": 4, "attribute": "Damage"}],
            },
        )
        assert locked_batch.status_code == 400 and "locked" in locked_batch.text.lower()
        locked_delta = client.get(
            f"/api/sessions/{sid0}/tree/node-delta",
            params={"nodeId": 1140, "attribute": "Damage"},
        )
        assert locked_delta.status_code == 200
        assert locked_delta.json()["reachable"] is False
        assert "locked" in (locked_delta.json().get("reason") or "").lower()

        # 46454 해금 후: 불일치(index=4 + attribute="Str")는 Lua가 거절, 정상 조합은 batch·node-delta 모두 성공!
        unlocked = client.post(
            f"/api/sessions/{sid0}/tree/batch",
            json={"expectedRevision": rev0, "ops": [{"action": "allocate", "nodeId": 46454}]},
        ).raise_for_status().json()
        rev_u = unlocked["history"]["revision"]

        mismatch = client.post(
            f"/api/sessions/{sid0}/tree/batch",
            json={
                "expectedRevision": rev_u,
                "ops": [{"action": "allocate", "nodeId": 1140, "attributeIndex": 4, "attribute": "Str"}],
            },
        )
        assert mismatch.status_code == 400

        delta_ok = client.get(
            f"/api/sessions/{sid0}/tree/node-delta",
            params={"nodeId": 1140, "attribute": "Damage"},
        )
        assert delta_ok.status_code == 200, delta_ok.text
        assert delta_ok.json()["reachable"] is True
        assert any(d["key"] == "CombinedDPS" and d["delta"] > 0 for d in delta_ok.json()["deltas"])

        applied = client.post(
            f"/api/sessions/{sid0}/tree/batch",
            json={
                "expectedRevision": rev_u,
                "ops": [{"action": "allocate", "nodeId": 1140, "attributeIndex": 4, "attribute": "Damage"}],
            },
        )
        assert applied.status_code == 200, applied.text
        assert 1140 in applied.json()["tree"]["allocatedIds"]
