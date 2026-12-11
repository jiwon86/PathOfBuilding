"""Native multi-loadout builds through the web editor, history and SQLite."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from shutil import copy2
from typing import Any
import xml.etree.ElementTree as ET

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, decode_build, default_repo_root
from pob_ai.games import GameId
from pob_ai.web import create_app, sessions
from pob_ai.web.item_assets import ItemAssets
from pob_ai.web.session_store import SessionStore

_SESSIONS = "/api/sessions"
_SETS = (
    ("Tree", "Spec"),
    ("Skills", "SkillSet"),
    ("Items", "ItemSet"),
    ("Config", "ConfigSet"),
)
_IDS = ("activeTreeSpecId", "activeSkillSetId", "activeItemSetId", "activeConfigSetId")


def _client(tmp_path: Path) -> TestClient:
    def catalogue(_url: str, _limit: int) -> bytes:
        return b'{"Spark":{"name":"Spark","release_state":"released","visual_identity":{"dds_file":"Art/2DItems/Test/Spark.dds"}}}'

    return TestClient(
        create_app(
            max_sessions=1,
            session_store_dir=tmp_path / "sessions",
            item_assets=ItemAssets(tmp_path / "artwork", fetch_bytes=catalogue),
        )
    )


def _request(
    client: TestClient, method: str, path: str, body: Any = None, *, status: int = 200
) -> dict[str, Any]:
    response = client.request(method, path, json=body)
    assert response.status_code == status, response.text
    return response.json()


def _leveling_xml(engine: Engine, count: int) -> str:
    """Combine two real progression stages, including inactive equipment and skills."""
    engine.set_class("Witch" if engine.game == "poe1" else "Sorceress")
    engine.set_skills([{"gems": [{"name": "Spark", "level": 1}]}])
    engine.set_config(custom_mods="+20 to maximum Life")
    initial = ET.fromstring(engine.save_xml())

    node = next(
        n
        for n in engine.nodes(allocated=False, max_path_dist=7)
        if n["pathDist"] == 7 and n["type"] == "Normal" and not n.get("isAttribute")
    )
    engine.allocate(node["id"])
    engine.set_skills([{"gems": [{"name": "Arc", "level": 1}]}])
    engine.equip(
        "Ring 1",
        raw="Rarity: Rare\nDawn Loop\nIron Ring\nItem Level: 30\n--------\n+32 to maximum Life",
    )
    engine.set_config(custom_mods="+60 to maximum Life")
    final = ET.fromstring(engine.save_xml())
    for section, element in _SETS:
        parent = initial.find(section)
        first = initial.find(f"{section}/{element}")
        last = final.find(f"{section}/{element}")
        assert parent is not None and first is not None and last is not None
        first.set("title", "Act 1")
        if section == "Items":
            for item in final.findall("Items/Item"):
                parent.insert(0, item)
        for index in range(2, count + 1):
            entry = deepcopy(last)
            entry.set("title", f"Act {index}")
            if element != "Spec":
                entry.set("id", str(index))
            parent.append(entry)
    return ET.tostring(initial, encoding="unicode")


def _active(state: dict[str, Any]) -> list[int]:
    return [state["presets"][key] for key in _IDS]


def _check_stage(state: dict[str, Any], index: int) -> None:
    assert _active(state) == [index] * 4
    assert state["presets"]["activeLoadout"] == f"Act {index}"
    first = index == 1
    assert state["summary"]["levelAutoMode"]
    assert state["summary"]["level"] == (1 if first else 8)
    assert state["summary"]["points"]["used"] == (0 if first else 7)
    gem = state["skills"]["groups"][0]["gems"][0]
    assert gem["name"] == ("Spark" if first else "Arc")
    ring = next(slot for slot in state["slots"] if slot["name"] == "Ring 1")
    assert (ring.get("item") is None) == first
    if not first:
        assert ring["item"]["baseName"] == "Iron Ring"
    assert state["config"]["customMods"] == f"+{20 if first else 60} to maximum Life"


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_loadout_and_individual_sets_survive_history_passivation_and_export(
    game: GameId,
    engine_for_game: Callable[[GameId], Engine],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    count = 8 if game == "poe2" else 2
    xml = _leveling_xml(engine_for_game(game), count)
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "1")
    with _client(tmp_path) as client:
        initial = _request(
            client, "POST", _SESSIONS + "/import", {"xml": xml}, status=201
        )
        path = f"{_SESSIONS}/{initial['sessionId']}"
        presets = initial["presets"]
        _check_stage(initial, 1)
        assert [entry["name"] for entry in presets["loadouts"]] == [
            f"Act {index}" for index in range(1, count + 1)
        ]
        for key in ("treeSpecs", "skillSets", "itemSets", "configSets"):
            assert len(presets[key]) == count
            assert [s["id"] for s in presets[key] if s["active"]] == [1]
        selected = _request(
            client,
            "PATCH",
            path + "/preset",
            {
                "loadout": presets["loadouts"][-1]["rawName"],
                "expectedRevision": 0,
            },
        )
        _check_stage(selected, count)
        assert selected["tree"]["allocatedIds"] != initial["tree"]["allocatedIds"]
        assert selected["stats"]["Life"] > initial["stats"]["Life"]
        assert selected["history"]["undoAction"] == "preset"
        assert selected["history"]["revision"] == 1
        _check_stage(_request(client, "POST", path + "/undo"), 1)
        _check_stage(_request(client, "POST", path + "/redo"), count)

        # Reopening the exported code evicts the original worker. Both snapshots
        # must retain the inactive sets and their actual build contents.
        exported = _request(client, "GET", path + "/export")
        assert decode_build(exported["code"]) == (game, exported["xml"])
        opened = _request(
            client,
            "POST",
            _SESSIONS + "/import",
            {"code": exported["code"]},
            status=201,
        )
        _check_stage(opened, count)
        assert opened["presets"] == selected["presets"]
        copy_path = f"{_SESSIONS}/{opened['sessionId']}"
        _check_stage(
            _request(client, "PATCH", copy_path + "/preset", {"loadout": "Act 1"}), 1
        )
        restored = _request(client, "GET", path)
        _check_stage(restored, count)
        assert restored["history"]["revision"] == 3
        expected = [count] * 4
        for i, field in enumerate(
            ("treeSpecId", "skillSetId", "itemSetId", "configSetId")
        ):
            changed = _request(client, "PATCH", path + "/preset", {field: 1})
            expected[i] = 1
            assert _active(changed) == expected
            assert changed["history"]["revision"] == 4 + i
        _check_stage(changed, 1)
        assert _active(_request(client, "POST", path + "/undo")) == [1, 1, 1, count]
        _check_stage(_request(client, "POST", path + "/redo"), 1)


def _mixed_tree_xml(engine: Engine, fixture: str) -> str:
    engine.set_class("Witch")
    document = ET.fromstring(engine.save_xml())
    tree = document.find("Tree")
    old = ET.parse(default_repo_root() / "spec/TestBuilds/3.13" / fixture).find(
        "Tree/Spec"
    )
    assert tree is not None and old is not None
    sockets = old.find("Sockets")
    assert sockets is not None
    sockets.clear()  # The jewels belong to the original fixture's item inventory.
    tree.append(old)
    return ET.tostring(document, encoding="unicode")


def test_cross_version_preset_persists_the_matching_tree_and_history(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    latest = engine.info["latestTreeVersion"]
    xml = _mixed_tree_xml(engine, "OccVortex.xml")
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "1")
    store = SessionStore(tmp_path / "sessions")
    with _client(tmp_path) as client:
        original = _request(
            client, "POST", _SESSIONS + "/import", {"xml": xml}, status=201
        )
        sid = original["sessionId"]
        path = f"{_SESSIONS}/{sid}"
        before = store.get(sid)
        assert before and before["summary"]["treeVersion"] == latest
        switched = _request(client, "PATCH", path + "/preset", {"treeSpecId": 2})
        assert switched["tree"]["treeVersion"] == "3_13"
        assert any(
            group.get("source") == "Explode" for group in switched["skills"]["groups"]
        )
        saved = store.get(sid)
        assert saved and saved["summary"]["treeVersion"] == "3_13"
        assert saved["treeStamp"] != before["treeStamp"]
        assert saved["history"]["past"][0]["treeStamp"] == before["treeStamp"]
        assert _request(client, "GET", path + "/tree-layout")["treeVersion"] == "3_13"
        _request(client, "POST", _SESSIONS + "/new", {}, status=201)
        assert _request(client, "GET", path)["presets"]["activeTreeSpecId"] == 2
    with _client(tmp_path) as client:
        undone = _request(client, "POST", path + "/undo")
        assert undone["tree"]["treeVersion"] == latest
        assert _request(client, "POST", path + "/redo")["tree"]["treeVersion"] == "3_13"
        back = _request(client, "PATCH", path + "/preset", {"treeSpecId": 1})
        assert back["tree"]["treeVersion"] == latest
        restored = store.get(sid)
        assert restored and restored["treeStamp"] == before["treeStamp"]


def test_inactive_tree_changed_since_import_cannot_be_committed(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    xml = _mixed_tree_xml(engine, "Dual Savior.xml")
    # Change a private copy of the inactive spec's data while its worker is live.
    installed = tmp_path / "src/TreeData/3_13/tree.lua"
    installed.parent.mkdir(parents=True)
    copy2(default_repo_root() / "src/TreeData/3_13/tree.lua", installed)
    monkeypatch.setattr(sessions, "resolve_repo_root", lambda **_: tmp_path)
    with _client(tmp_path) as client:
        initial = _request(
            client, "POST", _SESSIONS + "/import", {"xml": xml}, status=201
        )
        path = f"{_SESSIONS}/{initial['sessionId']}"
        saved = _request(client, "GET", path + "/export")
        with installed.open("ab") as tree:
            tree.write(b"\n-- new tree data\n")
        failure = _request(
            client, "PATCH", path + "/preset", {"treeSpecId": 2}, status=409
        )
        assert failure["code"] == "tree_data_changed"
        assert _request(client, "GET", path + "/export") == saved
        assert _request(client, "GET", path)["history"] == initial["history"]


def test_cold_preset_patch_reports_exhausted_worker_budget(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "2")
    with _client(tmp_path) as client:
        initial = _request(
            client,
            "POST",
            _SESSIONS + "/import",
            {"xml": engine.save_xml()},
            status=201,
        )
        path = f"{_SESSIONS}/{initial['sessionId']}"
    app = create_app(
        session_store_dir=tmp_path / "sessions",
        engine_factory=lambda game: Engine(game=game, startup_timeout=0.1),
    )
    # The fixture and this independent engine occupy both primary slots.
    with Engine(workers=1), TestClient(app) as client:
        response = client.patch(path + "/preset", json={"treeSpecId": 1})
        assert response.status_code == 503 and response.json()["code"] == "server_busy"
        assert int(response.headers["Retry-After"]) > 0


def test_invalid_presets_and_stale_revisions_leave_snapshot_untouched(
    tmp_path: Path,
) -> None:
    with _client(tmp_path) as client:
        initial = _request(client, "POST", _SESSIONS + "/new", {}, status=201)
        path = f"{_SESSIONS}/{initial['sessionId']}"
        original = _request(client, "GET", path + "/export")
        _request(
            client,
            "PATCH",
            _SESSIONS + "/missing/preset",
            {"treeSpecId": 1},
            status=404,
        )
        invalid: tuple[Any, ...] = (
            None,
            [],
            {},
            {"loadout": None},
            {"loadout": "  "},
            {"loadout": 2},
            {"loadout": "missing"},
            {"treeSpecId": True},
            {"skillSetId": 1.0},
            {"itemSetId": "1"},
            {"configSetId": -1},
            {"treeSpecId": 0},
            {"treeSpecId": 999},
            {"skillSetId": 1, "itemSetId": 999},
            {"configSetId": 999},
            {"skillSetId": 999},
        )
        for body in invalid:
            _request(client, "PATCH", path + "/preset", body, status=400)
        stale = _request(
            client,
            "PATCH",
            path + "/preset",
            {"treeSpecId": 1, "expectedRevision": 99},
            status=409,
        )
        assert stale["code"] == "stale_revision"
        assert _request(client, "GET", path + "/export") == original
        assert _request(client, "GET", path)["history"] == initial["history"]


@pytest.mark.parametrize("game", ["poe1", "poe2"])
def test_manage_loadout_act_lifecycle_roundtrips_and_undo_redo(
    game: GameId,
    tmp_path: Path,
) -> None:
    """새 빌드에서 액트별 통합 프리셋 생성·복제·이름변경·삭제·실행취소·내보내기 왕복을 검증한다."""
    with _client(tmp_path) as client:
        created = _request(
            client, "POST", _SESSIONS + "/new", {"game": game}, status=201
        )
        path = f"{_SESSIONS}/{created['sessionId']}"
        chosen_class = "Witch" if game == "poe1" else "Duelist"
        _request(client, "PATCH", path + "/character", {"className": chosen_class})
        _request(
            client,
            "PUT",
            path + "/skills",
            {"groups": [{"gems": [{"name": "Spark", "level": 1}]}], "mainSocketGroup": 1},
        )
        _request(
            client,
            "POST",
            path + "/items/equip",
            {
                "slot": "Ring 1",
                "raw": "Rarity: Rare\nAct One Band\nIron Ring\nItem Level: 12\n--------\n+18 to maximum Life",
            },
        )
        _request(
            client,
            "PUT",
            path + "/config",
            {"customMods": "+20 to maximum Life"},
        )

        # 1) 기본 Default 프리셋을 '액트 1'로 이름 변경
        renamed = _request(
            client,
            "POST",
            path + "/presets/manage",
            {
                "scope": "loadout",
                "action": "rename",
                "targetLoadout": "Default",
                "name": "액트 1",
            },
        )
        assert renamed["presets"]["activeLoadout"] == "액트 1"
        assert [lo["name"] for lo in renamed["presets"]["loadouts"]] == ["액트 1"]

        # 2) 현재 활성 상태를 그대로 복제해 '액트 2' 생성 (장비·스킬·설정 유실 없이 승계되어야 함)
        act2 = _request(
            client,
            "POST",
            path + "/presets/manage",
            {
                "scope": "loadout",
                "action": "duplicate",
                "name": "액트 2",
            },
        )
        assert act2["presets"]["activeLoadout"] == "액트 2"
        assert act2["summary"]["className"] == chosen_class
        assert act2["skills"]["groups"][0]["gems"][0]["name"] == "Spark"
        act2_ring = next(s for s in act2["slots"] if s["name"] == "Ring 1")
        assert act2_ring["item"] is not None
        assert act2_ring["item"]["baseName"] == "Iron Ring"
        assert act2["config"]["customMods"] == "+20 to maximum Life"

        # 3) 액트 2만 스킬·전투 설정 수정 후 액트 1과 독립 유지 확인
        _request(
            client,
            "PUT",
            path + "/skills",
            {"groups": [{"gems": [{"name": "Arc", "level": 1}]}], "mainSocketGroup": 1},
        )
        _request(
            client,
            "PUT",
            path + "/config",
            {"customMods": "+60 to maximum Life"},
        )
        back_act1 = _request(
            client, "PATCH", path + "/preset", {"loadout": "액트 1"}
        )
        assert back_act1["skills"]["groups"][0]["gems"][0]["name"] == "Spark"
        assert back_act1["config"]["customMods"] == "+20 to maximum Life"

        # 4) 빈 프리셋 '엔드게임' 생성(keepClass=True로 현재 직업 유지) + Undo/Redo 검증
        endgame = _request(
            client,
            "POST",
            path + "/presets/manage",
            {
                "scope": "loadout",
                "action": "create",
                "name": "엔드게임",
                "keepClass": True,
                "activate": True,
            },
        )
        assert endgame["presets"]["activeLoadout"] == "엔드게임"
        assert endgame["summary"]["className"] == chosen_class
        assert endgame["summary"]["points"]["used"] == 0
        assert endgame["skills"]["groups"] == []
        endgame_ring = next(s for s in endgame["slots"] if s["name"] == "Ring 1")
        assert endgame_ring.get("item") is None

        undone = _request(client, "POST", path + "/undo")
        assert undone["presets"]["activeLoadout"] == "액트 1"
        redone = _request(client, "POST", path + "/redo")
        assert redone["presets"]["activeLoadout"] == "엔드게임"

        # 5) 중간 프리셋 '액트 2' 삭제 후 새 프리셋 '액트 3' 추가 (ID 충돌 없음 검증)
        after_del = _request(
            client,
            "POST",
            path + "/presets/manage",
            {
                "scope": "loadout",
                "action": "delete",
                "targetLoadout": "액트 2",
            },
        )
        assert [lo["name"] for lo in after_del["presets"]["loadouts"]] == [
            "액트 1",
            "엔드게임",
        ]
        act3 = _request(
            client,
            "POST",
            path + "/presets/manage",
            {
                "scope": "loadout",
                "action": "duplicate",
                "targetLoadout": "액트 1",
                "name": "액트 3",
            },
        )
        assert [lo["name"] for lo in act3["presets"]["loadouts"]] == [
            "액트 1",
            "엔드게임",
            "액트 3",
        ]
        assert act3["presets"]["activeLoadout"] == "액트 3"
        assert act3["skills"]["groups"][0]["gems"][0]["name"] == "Spark"

        # 6) PoB 코드 내보내기 -> 재임포트 왕복 검증
        exported = _request(client, "GET", path + "/export")
        reopened = _request(
            client,
            "POST",
            _SESSIONS + "/import",
            {"code": exported["code"]},
            status=201,
        )
        assert [lo["name"] for lo in reopened["presets"]["loadouts"]] == [
            "액트 1",
            "엔드게임",
            "액트 3",
        ]
        assert reopened["presets"]["activeLoadout"] == "액트 3"


def test_manage_individual_sets_and_validation_guards(tmp_path: Path) -> None:
    """개별 탭(트리·스킬·장비·전투 설정) 세트 CRUD 및 입력 검증 오류 응답을 확인한다."""
    with _client(tmp_path) as client:
        created = _request(
            client, "POST", _SESSIONS + "/new", {"game": "poe2"}, status=201
        )
        path = f"{_SESSIONS}/{created['sessionId']}"

        # 마지막 1개 삭제 시도 -> 400
        for scope, extra in (
            ("loadout", {"targetLoadout": "Default"}),
            ("tree", {"targetId": 1}),
            ("skill", {"targetId": 1}),
            ("item", {"targetId": 1}),
            ("config", {"targetId": 1}),
        ):
            _request(
                client,
                "POST",
                path + "/presets/manage",
                {"scope": scope, "action": "delete", **extra},
                status=400,
            )

        # 개별 4종 세트 생성 -> 이름 변경 -> 복제 -> 삭제
        for scope, list_key, active_key in (
            ("tree", "treeSpecs", "activeTreeSpecId"),
            ("skill", "skillSets", "activeSkillSetId"),
            ("item", "itemSets", "activeItemSetId"),
            ("config", "configSets", "activeConfigSetId"),
        ):
            s1 = _request(
                client,
                "POST",
                path + "/presets/manage",
                {"scope": scope, "action": "create", "name": f"{scope}-boss"},
            )
            assert len(s1["presets"][list_key]) == 2
            created_id = s1["presets"][active_key]

            # 동일 이름 중복 생성 거부
            _request(
                client,
                "POST",
                path + "/presets/manage",
                {"scope": scope, "action": "create", "name": f"{scope}-boss"},
                status=400,
            )

            s2 = _request(
                client,
                "POST",
                path + "/presets/manage",
                {
                    "scope": scope,
                    "action": "rename",
                    "targetId": created_id,
                    "name": f"{scope}-uber",
                },
            )
            titles = [entry["title"] for entry in s2["presets"][list_key]]
            assert f"{scope}-uber" in titles

            s3 = _request(
                client,
                "POST",
                path + "/presets/manage",
                {
                    "scope": scope,
                    "action": "duplicate",
                    "targetId": created_id,
                    "name": f"{scope}-copy",
                },
            )
            assert len(s3["presets"][list_key]) == 3

            s4 = _request(
                client,
                "POST",
                path + "/presets/manage",
                {
                    "scope": scope,
                    "action": "delete",
                    "targetId": created_id,
                },
            )
            assert len(s4["presets"][list_key]) == 2

        # 잘못된 요청 및 stale revision 검증
        for bad in (
            {"scope": "unknown", "action": "create", "name": "x"},
            {"scope": "loadout", "action": "boom", "name": "x"},
            {"scope": "loadout", "action": "create", "name": "   "},
            {"scope": "loadout", "action": "create", "name": "가" * 61},
            {"scope": "tree", "action": "create", "name": "x", "keepClass": "yes"},
            {"scope": "tree", "action": "delete", "targetId": 0},
        ):
            _request(client, "POST", path + "/presets/manage", bad, status=400)

        stale = _request(
            client,
            "POST",
            path + "/presets/manage",
            {
                "scope": "tree",
                "action": "create",
                "name": "stale-test",
                "expectedRevision": 999,
            },
            status=409,
        )
        assert stale["code"] == "stale_revision"
