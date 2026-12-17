"""가이드 MCP 도구의 로컬 검색, 격리된 육성 계산, 실제 가이드 서버 계약."""

from __future__ import annotations

from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import socket
from threading import Thread
import time
from typing import Any

import pytest

from pob_ai.agent import Toolbox, ToolError
from pob_ai.agent.guide_client import (
    GuideClient,
    GuideError,
    get_public_json,
    normalize_pob_input,
)
from pob_ai.engine import Engine, decode_build, default_poe2_repo_root
from .. import real_characters
from ..test_guides_api import db_bundle_dir as db_bundle_dir
from .test_mcp_server import answer, converse


@pytest.fixture
def site(
    tmp_path: Path, db_bundle_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Any]:
    """임시 DB와 실제 PAT를 쓰는 테스트 전용 루프백 사이트."""
    import uvicorn
    from pob_ai.web import create_app
    from pob_ai.web.auth_store import AuthStore

    data = tmp_path / "site"
    store = AuthStore(data)
    user = store.upsert_google_user(
        google_sub="guide-author", email="guide@example.invalid", display_name="Author"
    )
    token, meta = store.create_personal_token(user.user_id, name="Guide MCP")
    app = create_app(
        session_store_dir=data,
        db_bundle_dir=db_bundle_dir,
        max_sessions=1,
        engine_factory=lambda game: Engine(game=game, workers=1),
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        monkeypatch.setenv("POB_DB_BUNDLE_DIR", str(db_bundle_dir))
        monkeypatch.setenv("POB_AGENT_URL", origin + "/")
        monkeypatch.setenv("POB_AGENT_API_KEY", token)
        server = uvicorn.Server(
            uvicorn.Config(app, log_config=None, access_log=False, ws="none")
        )
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while (
                not server.started and thread.is_alive() and time.monotonic() < deadline
            ):
                time.sleep(0.01)
            assert server.started
            yield store, meta
        finally:
            server.should_exit = True
            thread.join(timeout=15)
            assert not thread.is_alive()


def test_client_limits_token_to_author_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    token = "pob_pat_" + secrets.token_urlsafe(32)
    monkeypatch.setenv("POB_AGENT_API_KEY", token)
    for origin in (
        "http://pobagent.com",
        "https://user@localhost",
        "https://site.invalid/path",
    ):
        monkeypatch.setenv("POB_AGENT_URL", origin)
        with pytest.raises(GuideError, match="POB_AGENT_URL"):
            GuideClient()

    calls: list[tuple[str, bool]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            calls.append((self.path, "Authorization" in self.headers))
            if self.path == "/api/me/guides":
                self.send_response(307)
                self.send_header("Location", "/api/admin/users")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"game":"poe1"}')

        def do_POST(self) -> None:
            calls.append((self.path, "Authorization" in self.headers))
            self.send_response(401)
            self.end_headers()
            self.wfile.write(
                json.dumps({"error": self.headers.get("Authorization")}).encode()
            )

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        monkeypatch.setenv("POB_AGENT_URL", f"http://127.0.0.1:{server.server_port}")
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = GuideClient()
            with pytest.raises(GuideError, match="redirect"):
                client.request("GET", "/api/me/guides")
            with pytest.raises(GuideError, match="Unsupported"):
                client.request("GET", "/api/me/api-tokens")
            with pytest.raises(GuideError) as exc:
                client.request("POST", "/api/guides", {"title": "Demo"})
            assert token not in str(exc.value) + repr(exc.value.details)
            assert get_public_json("/api/db/poe1/index") == {"game": "poe1"}
            assert calls == [
                ("/api/me/guides", True),
                ("/api/guides", True),
                ("/api/db/poe1/index", False),
            ]
        finally:
            server.shutdown()
            thread.join()


def test_capture_input_requires_one_source() -> None:
    assert normalize_pob_input(" https://pobb.in/example ") == {
        "url": "https://pobb.in/example"
    }
    assert normalize_pob_input("<PathOfBuilding/>") == {"xml": "<PathOfBuilding/>"}
    for value in [{"code": "x", "url": "y"}, {"xml": " "}, {"file": "local"}]:
        with pytest.raises(GuideError):
            normalize_pob_input(value)


def test_local_guide_links_in_three_languages(
    toolbox: Toolbox, db_bundle_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POB_DB_BUNDLE_DIR", str(db_bundle_dir))
    monkeypatch.delenv("POB_AGENT_URL", raising=False)
    monkeypatch.delenv("POB_AGENT_API_KEY", raising=False)
    for kind, query, expected in [
        ("item", "メイジブラッド", "[[item:mageblood]]"),
        ("passive", "카오스 면역", "[[passive:11455@3_30]]"),
        ("gem", "Arc", "[[gem:arc]]"),
    ]:
        result = toolbox.call("resolve_guide_entities", {"kind": kind, "query": query})
        assert result["source"] == "local"
        assert result["matches"][0]["token"] == expected
    typo = toolbox.call(
        "resolve_guide_entities", {"query": "Mageblod", "kind": "item", "limit": 1}
    )
    assert typo["status"] == "candidates" and typo["matches"][0]["id"] == "mageblood"
    ambiguous = toolbox.call(
        "resolve_guide_entities", {"query": "Grand Spectrum", "kind": "item"}
    )
    assert ambiguous["status"] == "ambiguous"
    assert len({m["token"] for m in ambiguous["matches"]}) > 1


def test_public_lookup_without_local_db_or_token(
    site: Any, tmp_path: Path, toolbox: Toolbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POB_DB_BUNDLE_DIR", str(tmp_path / "not-installed"))
    monkeypatch.delenv("POB_AGENT_API_KEY")
    result = toolbox.call(
        "resolve_guide_entities", {"query": "Chaos Inoculation", "kind": "passive"}
    )
    assert result["source"] == "public"
    assert result["matches"][0]["token"] == "[[passive:11455@3_30]]"


def test_leveling_preserves_final_build_and_rejects_refunds(toolbox: Toolbox) -> None:
    code = real_characters.code(real_characters.LIGHTNING_ARROW[0])
    toolbox.call("load_build", {"code": code})
    before = toolbox.call("export_build", {"include_code": True})["code"]
    early = toolbox.call(
        "derive_leveling_stage",
        {
            "level": 30,
            "passive_budget": 24,
            "gem_level_cap": 5,
        },
    )
    assert early["verified"] and early["diff_removed"] == 0
    assert 0 < early["points"]["used"] <= 24
    assert early["equipment_warnings"] and early["gem_changes"]
    assert all(change["to"] <= 5 for change in early["gem_changes"])
    assert decode_build(early["code"]) == ("poe1", early["xml"])
    later = toolbox.call(
        "derive_leveling_stage",
        {
            "level": 48,
            "code": code,
            "ascendancy_budget": 2,
            "previous_passives": early["passives"],
        },
    )
    assert later["verified"] and later["diff_removed"] == 0
    assert set(early["passives"]) < set(later["passives"])
    assert later["points"]["ascendancyUsed"] <= 2
    impossible = toolbox.call(
        "derive_leveling_stage",
        {
            "level": 48,
            "previous_passives": early["passives"],
            "exclude_passives": early["passives"][:1],
        },
    )
    assert not impossible["verified"] and impossible["diff_removed"] is None
    assert impossible["constraints"][0]["code"] == "previous_excluded"
    assert "code" not in impossible
    after = toolbox.call("export_build", {"include_code": True})["code"]
    assert decode_build(after) == decode_build(before)
    with pytest.raises(ToolError, match="named build"):
        toolbox.call(
            "derive_leveling_stage", {"build": "main", "code": code, "level": 40}
        )


@pytest.mark.skipif(
    not (default_poe2_repo_root() / "src/HeadlessWrapper.lua").is_file(),
    reason="requires a PoB2 checkout",
)
def test_poe2_leveling_retains_weapon_set_and_attribute(
    poe2_engine: Engine,
    toolbox: Toolbox,
    db_bundle_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POB_DB_BUNDLE_DIR", str(db_bundle_dir))
    rune = toolbox.call(
        "resolve_guide_entities",
        {"game": "poe2", "kind": "socketable", "query": "숙달 룬"},
    )
    assert rune["matches"][0]["token"] == "[[socketable:rune--adept-rune]]"
    poe2_engine.set_class("Sorceress", "Stormweaver")
    poe2_engine.set_level(90)
    poe2_engine.set_skills(
        [
            {
                "gems": [
                    {"name": "Spark", "level": 20},
                    {"name": "Considered Casting", "level": 1},
                ]
            },
            {"gems": [{"name": "Fireball", "level": 20}]},
        ]
    )
    attr = next(
        node
        for node in poe2_engine.nodes(types=["Normal"], max_path_dist=4)
        if node.get("isAttribute")
    )
    poe2_engine.allocate(attr["id"], weapon_set=1, attribute="Intelligence")
    stage = toolbox.call(
        "derive_leveling_stage", {"level": 5, "xml": poe2_engine.save_xml()}
    )
    assert stage["verified"] and attr["id"] in stage["passives"]
    assert set(stage["weapon_sets"].values()) == {1}
    assert any(
        gem["name"] == "Fireball" and gem["unavailable"] for gem in stage["gem_changes"]
    )
    poe2_engine.import_code(stage["code"])
    assert poe2_engine.summary()["level"] == 5
    assert poe2_engine.allocated_tree()["weaponSets"] == stage["weapon_sets"]


def test_guide_lifecycle_over_stdio(
    site: Any,
    repo_root: Path,
    tmp_path: Path,
    engine: Engine,
) -> None:
    engine.set_class("Witch")
    engine.set_level(25)
    node = next(
        n
        for n in engine.nodes(allocated=False, max_path_dist=1)
        if n["type"] == "Normal"
    )
    engine.allocate(node["id"])
    code = engine.export_code()
    engine.set_tree([])
    engine.set_level(65)
    xml = engine.save_xml()

    async def conversation(session: Any, _: Any) -> None:
        async def call(name: str, **kwargs: Any) -> Any:
            result = await session.call_tool(name, kwargs)
            assert not result.isError, answer(result)
            return answer(result)

        assert (await call("list_my_guides"))["items"] == []
        link = await call("resolve_guide_entities", query="Arc", kind="gem")
        early = await call("derive_leveling_stage", code=code, level=25)
        assert early["verified"] and early["passives"] == [node["id"]]
        result = await call(
            "upsert_guide_draft",
            game="poe1",
            metadata={"title": "Arc", "overview": link["matches"][0]["token"]},
            stages=[
                {"stageId": "early", "title": "Early", "pob_input": early["code"]},
                {"stageId": "late", "title": "Late", "pob_input": {"xml": xml}},
            ],
        )
        assert result["ok"] and result["visibility"] == "draft", result
        guide_id = result["guideId"]
        snapshots = [c["snapshotId"] for c in result["captures"]]
        assert len(set(snapshots)) == 2
        audit = await call("audit_guide_quality", guide_id=guide_id, refund_threshold=0)
        assert (
            audit["validation"]["valid"]
            and audit["missingCredits"]
            and audit["missingVideo"]
        )
        assert audit["stages"][1]["passiveDiff"] == {
            "added": 0,
            "removed": 1,
            "excessiveRefunds": True,
        }
        published = await call(
            "publish_guide", guide_id=guide_id, visibility="unlisted"
        )
        assert published["visibility"] == "unlisted"
        patched = await call(
            "patch_guide_sections",
            guide_id=guide_id,
            fields={"overview": "[[gem:not-a-real-gem]]"},
            stages=[{"index": 1, "goal": "Late game"}],
        )
        assert patched["draftRev"] > result["draftRev"]
        with pytest.raises(GuideError, match="draft_conflict") as conflict:
            GuideClient().request(
                "POST",
                f"/api/guides/{guide_id}/unpublish",
                {
                    "expectedDraftRev": result["draftRev"],
                },
            )
        assert conflict.value.details["currentDraftRev"] == patched["draftRev"]
        bad = await call("audit_guide_quality", guide_id=guide_id)
        assert not bad["validation"]["valid"]
        assert bad["validation"]["brokenLinks"][0]["field"] == "overview"
        stale = await session.call_tool(
            "publish_guide",
            {
                "guide_id": guide_id,
                "visibility": "public",
                "expected_draft_rev": result["draftRev"],
            },
        )
        assert stale.isError and "draft_conflict" in answer(stale)
        fixed = await call(
            "patch_guide_sections",
            guide_id=guide_id,
            fields={"overview": "Revised"},
            republish=True,
        )
        assert fixed["ok"] and fixed["visibility"] == "unlisted"
        guide = GuideClient().request("GET", f"/api/guides/{guide_id}")["guide"]
        assert guide["document"]["stages"][1]["goal"] == "Late game"
        assert [s["snapshotId"] for s in guide["draftDocument"]["stages"]] == snapshots
        assert (await call("publish_guide", guide_id=guide_id, visibility="draft"))[
            "visibility"
        ] == "draft"
        assert len((await call("list_my_guides"))["items"]) == 1

    converse(repo_root, tmp_path, conversation)
    store, meta = site
    assert store.revoke_personal_token(meta.user_id, meta.token_id)
    with pytest.raises(GuideError, match="invalid_token"):
        GuideClient().request("GET", "/api/me/guides")


def test_partial_capture_can_resume_without_another_guide(
    site: Any,
    engine: Engine,
    toolbox: Toolbox,
) -> None:
    code = engine.export_code()
    result = toolbox.call(
        "upsert_guide_draft",
        {
            "game": "poe1",
            "metadata": {"title": "Partial"},
            "stages": [
                {"stageId": "a", "pob_input": code},
                {"stageId": "b", "pob_input": "invalid-code"},
            ],
        },
    )
    assert not result["ok"] and result["failed"] == "capture:b", result
    assert result["completed"] == ["create", "save", "capture:a"]
    retry = toolbox.call(
        "upsert_guide_draft",
        {
            "guide_id": result["guideId"],
            "stages": [{"stageId": "b", "pob_input": code}],
        },
    )
    assert retry["ok"] and retry["visibility"] == "draft"
    assert len(toolbox.call("list_my_guides")["items"]) == 1
    assert toolbox.call("audit_guide_quality", {"guide_id": result["guideId"]})[
        "validation"
    ]["valid"]
