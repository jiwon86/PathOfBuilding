"""HTTP session history against disposable native PoB engines."""

from __future__ import annotations

from pathlib import Path
from shutil import copy2
from typing import Any
import xml.etree.ElementTree as ET

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import (
    Engine,
    decode_build,
    default_poe2_repo_root,
    default_repo_root,
)
from pob_ai.web import create_app
from pob_ai.web.item_assets import ItemAssets
from pob_ai.web.session_store import SessionStore

from .helpers import LARGE_CLUSTER, cluster_passives, nearest, sockets

_HAS_POE2 = (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file()
_SESSIONS = "/api/sessions"


def _client(tmp_path: Path, *, cookies: dict[str, str] | None = None) -> TestClient:
    # These cases use real PoB workers. The unrelated artwork catalogue stays local.
    def catalogue(_url: str, _size: int) -> bytes:
        return b'{"Spark":{"name":"Spark","release_state":"released","visual_identity":{"dds_file":"Art/2DItems/Test/Spark.dds"}}}'

    return TestClient(
        create_app(
            session_store_dir=tmp_path / "sessions",
            engine_factory=lambda game: Engine(game=game, workers=1),
            item_assets=ItemAssets(tmp_path / "artwork", fetch_bytes=catalogue),
        ),
        cookies=cookies,
    )


def _request(
    client: TestClient,
    method: str,
    route: str,
    payload: dict[str, Any] | None = None,
    *,
    status: int = 200,
) -> dict[str, Any]:
    response = client.request(method, route, json=payload)
    assert response.status_code == status, response.text
    return response.json()


def _history(
    state: dict[str, Any],
    revision: int,
    undo: int,
    redo: int,
    *,
    previous: str | None = None,
    next_action: str | None = None,
) -> None:
    assert state["history"] == {
        "revision": revision,
        "canUndo": undo > 0,
        "canRedo": redo > 0,
        "undoCount": undo,
        "redoCount": redo,
        "undoAction": previous,
        "redoAction": next_action,
    }


def _slot(state: dict[str, Any], name: str) -> dict[str, Any]:
    return next(slot for slot in state["slots"] if slot["name"] == name)


def test_poe1_history_restores_mastery_selection_and_cluster_dependents(
    tmp_path: Path,
    engine: Engine,
) -> None:
    engine.set_class("Witch")
    engine.set_level(90)
    mastery = nearest(engine, "Mastery")
    first, second = [effect["id"] for effect in mastery["effects"][:2]]
    engine.allocate(mastery["id"], mastery_effect=first)
    socket = sockets(engine, "Large")[0]["id"]
    engine.allocate(socket)
    engine.equip(f"Jewel {socket}", raw=LARGE_CLUSTER)
    notable = next(
        node["id"]
        for node in cluster_passives(engine)
        if node["name"] == "Scintillating Idea"
    )
    xml = engine.save_xml()

    with _client(tmp_path) as client:
        initial = _request(
            client, "POST", _SESSIONS + "/import", {"xml": xml}, status=201
        )
        route = f"{_SESSIONS}/{initial['sessionId']}"
        mastery_id = str(mastery["id"])
        _history(initial, 0, 0, 0)
        assert initial["tree"]["masterySelections"][mastery_id] == first
        assert notable not in initial["tree"]["allocatedIds"]

        changed = _request(
            client,
            "POST",
            route + "/tree/allocate",
            {"nodeId": mastery["id"], "masteryEffect": second},
        )
        _history(changed, 1, 1, 0, previous="tree.allocate")
        assert changed["tree"]["masterySelections"][mastery_id] == second
        reverted_mastery = _request(client, "POST", route + "/undo")
        _history(reverted_mastery, 2, 0, 1, next_action="tree.allocate")
        assert reverted_mastery["tree"] == initial["tree"]
        reapplied_mastery = _request(client, "POST", route + "/redo")
        _history(reapplied_mastery, 3, 1, 0, previous="tree.allocate")
        assert reapplied_mastery["tree"] == changed["tree"]

        allocated = _request(
            client, "POST", route + "/tree/allocate", {"nodeId": notable}
        )
        _history(allocated, 4, 2, 0, previous="tree.allocate")
        assert (
            notable in allocated["tree"]["allocatedIds"]
            and allocated["tree"]["hasDynamicNodes"]
        )

        collapsed = _request(
            client, "POST", route + "/tree/deallocate", {"nodeId": socket}
        )
        _history(collapsed, 5, 3, 0, previous="tree.deallocate")
        assert not {socket, notable}.intersection(collapsed["tree"]["allocatedIds"])
        assert not collapsed["tree"]["hasDynamicNodes"]

        restored = _request(client, "POST", route + "/undo")
        _history(
            restored, 6, 2, 1, previous="tree.allocate", next_action="tree.deallocate"
        )
        assert restored["tree"] == allocated["tree"]
        assert (
            _slot(restored, f"Jewel {socket}")["item"]["name"]
            == _slot(allocated, f"Jewel {socket}")["item"]["name"]
        )
        collapsed_again = _request(client, "POST", route + "/redo")
        _history(collapsed_again, 7, 3, 0, previous="tree.deallocate")
        assert collapsed_again["tree"] == collapsed["tree"]


@pytest.mark.skipif(not _HAS_POE2, reason="PoE2 checkout required")
def test_poe2_history_restores_weapon_set_attribute_and_granted_sockets(
    tmp_path: Path,
    poe2_engine: Engine,
) -> None:
    poe2_engine.set_class("Sorceress")
    poe2_engine.set_level(90)
    poe2_engine.set_skills([{"gems": [{"name": "Spark", "level": 6}]}])
    socket = sockets(poe2_engine, "none")[0]["id"]
    poe2_engine.allocate(socket)
    attr = min(
        (
            node
            for node in poe2_engine.nodes(allocated=False, max_path_dist=6)
            if node.get("isAttribute")
        ),
        key=lambda node: (node["pathDist"], node["id"]),
    )["id"]
    xml = poe2_engine.save_xml()

    with _client(tmp_path) as client:
        initial = _request(
            client, "POST", _SESSIONS + "/import", {"xml": xml}, status=201
        )
        route = f"{_SESSIONS}/{initial['sessionId']}"
        slot = f"Jewel {socket}"
        node_id = str(attr)
        _history(initial, 0, 0, 0)
        intelligence = _request(
            client,
            "POST",
            route + "/tree/allocate",
            {"nodeId": attr, "attribute": "Intelligence", "weaponSet": 1},
        )
        _history(intelligence, 1, 1, 0, previous="tree.allocate")
        assert intelligence["tree"]["weaponSets"][node_id] == 1
        strength = _request(
            client,
            "POST",
            route + "/tree/allocate",
            {"nodeId": attr, "attribute": "Strength"},
        )
        _history(strength, 2, 2, 0, previous="tree.allocate")
        assert strength["tree"]["attributeChoices"][node_id]["name"] == "Strength"
        assert strength["tree"]["weaponSets"][node_id] == 1
        assert strength["stats"]["Str"] == intelligence["stats"]["Str"] + 5

        voices = _request(
            client,
            "POST",
            route + "/items/equip",
            {"slot": slot, "unique": "Voices", "variant": "2 Sinister Sockets"},
        )
        _history(voices, 3, 3, 0, previous="items.equip")
        granted_ids = set(_slot(voices, slot)["item"]["grantedNodeIds"])
        assert len(granted_ids) == 2 and granted_ids <= set(
            voices["tree"]["allocatedIds"]
        )
        swapped = _request(
            client, "PATCH", route + "/character", {"activeWeaponSet": 2}
        )
        _history(swapped, 4, 4, 0, previous="character.patch")
        assert (
            swapped["tree"]["activeWeaponSet"] == 2
            and swapped["stats"]["Str"] < voices["stats"]["Str"]
        )
        removed = _request(client, "POST", route + "/items/unequip", {"slot": slot})
        _history(removed, 5, 5, 0, previous="items.unequip")
        assert granted_ids.isdisjoint(removed["tree"]["allocatedIds"])

        restored_jewel = _request(client, "POST", route + "/undo")
        _history(
            restored_jewel,
            6,
            4,
            1,
            previous="character.patch",
            next_action="items.unequip",
        )
        assert restored_jewel["tree"] == swapped["tree"]
        assert set(_slot(restored_jewel, slot)["item"]["grantedNodeIds"]) == granted_ids
        restored_set = _request(client, "POST", route + "/undo")
        _history(
            restored_set, 7, 3, 2, previous="items.equip", next_action="character.patch"
        )
        assert restored_set["tree"] == voices["tree"]
        assert restored_set["stats"]["Str"] == voices["stats"]["Str"]
        reapplied_set = _request(client, "POST", route + "/redo")
        _history(
            reapplied_set,
            8,
            4,
            1,
            previous="character.patch",
            next_action="items.unequip",
        )
        assert reapplied_set["tree"] == swapped["tree"]


def test_history_records_changes_across_tabs_and_rolls_back_failed_edits(
    tmp_path: Path,
) -> None:
    with _client(tmp_path) as client:
        initial = _request(
            client,
            "POST",
            _SESSIONS + "/new",
            {"className": "Witch", "level": 84},
            status=201,
        )
        route = f"{_SESSIONS}/{initial['sessionId']}"
        _request(client, "POST", route + "/undo", status=409)
        _request(client, "POST", route + "/redo", status=409)
        assert client.put(route + "/skills", json=[]).status_code == 400
        _request(
            client,
            "POST",
            route + "/items/flask",
            {"slot": "Flask 1", "active": "false"},
            status=400,
        )
        _history(_request(client, "GET", route), 0, 0, 0)

        groups = [
            {
                "gems": [
                    {"name": "Arc", "level": 5},
                    {"name": "Lightning Penetration Support", "level": 1},
                ]
            }
        ]
        changed = _request(
            client, "PUT", route + "/skills", {"groups": groups, "mainSocketGroup": 1}
        )
        _history(changed, 1, 1, 0, previous="skills.update")
        patch = {"group": 1, "index": 2, "enabled": False, "quality": 0}
        disabled = _request(client, "PATCH", route + "/skills/gem", patch)
        _history(disabled, 2, 2, 0, previous="skills.gem")
        assert disabled["skills"]["groups"][0]["gems"][1]["enabled"] is False
        same = _request(client, "PATCH", route + "/skills/gem", patch)
        _history(same, 2, 2, 0, previous="skills.gem")

        equipped = _request(
            client,
            "POST",
            route + "/items/equip",
            {
                "slot": "Flask 1",
                "raw": "Rarity: NORMAL\nDivine Life Flask",
                "flaskActive": False,
            },
        )
        _history(equipped, 3, 3, 0, previous="items.equip")
        activated = _request(
            client, "POST", route + "/items/flask", {"slot": "Flask 1", "active": True}
        )
        _history(activated, 4, 4, 0, previous="items.flask")
        config = _request(
            client,
            "PUT",
            route + "/config",
            {"values": {"targetBrandedEnemy": False, "enemyPhysicalDamage": 0}},
        )
        _history(config, 5, 5, 0, previous="config.update")
        assert config["config"]["values"]["targetBrandedEnemy"] is False
        assert type(config["config"]["values"]["enemyPhysicalDamage"]) is int
        assert config["config"]["values"]["enemyPhysicalDamage"] == 0

        _request(client, "GET", route + "/export")
        _history(_request(client, "GET", route), 5, 5, 0, previous="config.update")
        restored_flask = _request(client, "POST", route + "/undo")
        _history(
            restored_flask, 6, 4, 1, previous="items.flask", next_action="config.update"
        )
        assert _slot(restored_flask, "Flask 1")["flaskActive"] is True

        _request(
            client,
            "PUT",
            route + "/skills",
            {"groups": [{"gems": [{"name": "Spark"}]}], "mainSocketGroup": 999},
            status=400,
        )
        rolled_back = _request(client, "GET", route)
        _history(
            rolled_back, 6, 4, 1, previous="items.flask", next_action="config.update"
        )
        assert rolled_back["mainSkill"]["name"] == "Arc"
        assert rolled_back["skills"]["groups"][0]["gems"][1]["enabled"] is False

        branched = _request(
            client, "PATCH", route + "/character", {"level": 83, "expectedRevision": 6}
        )
        _history(branched, 7, 5, 0, previous="character.patch")
        _request(client, "POST", route + "/redo", status=409)

        stale_edit = _request(
            client,
            "PATCH",
            route + "/character",
            {"level": 82, "expectedRevision": 6},
            status=409,
        )
        stale_undo = _request(
            client, "POST", route + "/undo", {"expectedRevision": 6}, status=409
        )
        assert stale_edit["code"] == stale_undo["code"] == "stale_revision"
        current = _request(client, "GET", route)
        _history(current, 7, 5, 0, previous="character.patch")
        assert current["summary"]["level"] == 83


def test_history_and_native_xml_survive_restart_then_permanent_delete(
    tmp_path: Path,
) -> None:
    with _client(tmp_path) as client:
        session = _request(
            client, "POST", _SESSIONS + "/new", {"name": "Original build"}, status=201
        )
        other = _request(
            client, "POST", _SESSIONS + "/new", {"name": "Other build"}, status=201
        )
        route = f"{_SESSIONS}/{session['sessionId']}"
        other_route = f"{_SESSIONS}/{other['sessionId']}"
        changed = _request(
            client,
            "PUT",
            route + "/config",
            {"values": {"targetBrandedEnemy": False, "enemyPhysicalDamage": 0}},
        )
        _history(changed, 1, 1, 0, previous="config.update")
        renamed = _request(
            client, "PATCH", route + "/character", {"name": "History build"}
        )
        _history(renamed, 2, 2, 0, previous="character.patch")
        earlier = _request(client, "POST", route + "/undo")
        _history(
            earlier, 3, 1, 1, previous="config.update", next_action="character.patch"
        )
        assert earlier["summary"]["name"] == "Original build"
        _history(_request(client, "GET", other_route), 0, 0, 0)
        owner_cookies = dict(client.cookies)

    with _client(tmp_path, cookies=owner_cookies) as client:
        previous = _request(client, "GET", route)
        _history(
            previous, 3, 1, 1, previous="config.update", next_action="character.patch"
        )
        assert (
            previous["sessionId"] == session["sessionId"]
            and previous["summary"]["name"] == "Original build"
        )
        assert previous["config"]["values"]["targetBrandedEnemy"] is False
        assert previous["config"]["values"]["enemyPhysicalDamage"] == 0
        current = _request(client, "POST", route + "/redo")
        _history(current, 4, 2, 0, previous="character.patch")
        assert current["summary"]["name"] == "History build"

        exported = _request(client, "GET", route + "/export")
        assert exported["filename"] == "History_build.xml"
        game, decoded = decode_build(exported["code"])
        assert game == "poe1" and ET.canonicalize(decoded) == ET.canonicalize(
            exported["xml"]
        )
        root = ET.fromstring(decoded)
        false_input = root.find(".//ConfigSet/Input[@name='targetBrandedEnemy']")
        zero_input = root.find(".//ConfigSet/Input[@name='enemyPhysicalDamage']")
        assert false_input is not None and false_input.get("boolean") == "false"
        assert zero_input is not None and zero_input.get("number") == "0"
        assert _request(client, "DELETE", route) == {"deleted": True}

    with _client(tmp_path) as client:
        _request(client, "GET", route, status=404)
        survivor = _request(client, "GET", other_route)
        _history(survivor, 0, 0, 0)
        assert (
            survivor["sessionId"] == other["sessionId"]
            and survivor["summary"]["name"] == "Other build"
        )


def test_history_conflict_preserves_saved_build_after_tree_files_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pob_ai.web import sessions

    monkeypatch.setattr(sessions, "resolve_repo_root", lambda **_: tmp_path)
    versions = tmp_path / "src" / "GameVersions.lua"
    versions.parent.mkdir()
    versions.write_text("-- initial", encoding="utf-8")
    with _client(tmp_path) as client:
        initial = _request(
            client, "POST", _SESSIONS + "/new", {"level": 30}, status=201
        )
        route = f"{_SESSIONS}/{initial['sessionId']}"
        edited = _request(client, "PATCH", route + "/character", {"level": 31})
        saved = _request(client, "GET", route + "/export")
        owner_cookies = dict(client.cookies)
        versions.write_text("-- updated version data", encoding="utf-8")
        conflict = _request(client, "POST", route + "/undo", status=409)
        assert conflict["code"] == "tree_data_changed"
        assert _request(client, "GET", route)["history"] == edited["history"]
    with _client(tmp_path, cookies=owner_cookies) as restored:
        # 서버 재시작 후 업스트림 트리 파일이 갱신돼도 XML이 정상 로드되면 기존 빌드는 그대로 열리고
        # 이전 트리 시점의 undo만 409(tree_data_changed)로 차단한다.
        reopened = _request(restored, "GET", route)
        assert reopened["summary"]["level"] == 31
        assert reopened["history"] == edited["history"]
        assert _request(restored, "GET", route + "/export") == saved
        assert (
            _request(restored, "POST", route + "/undo", status=409)["code"]
            == "tree_data_changed"
        )
        # 재오픈 후 새 편집은 현재 트리 지문으로 정상 커밋되고, 방금 한 편집의 undo/redo도 동작한다.
        post_upgrade = _request(restored, "PATCH", route + "/character", {"level": 32})
        assert post_upgrade["summary"]["level"] == 32
        undone = _request(restored, "POST", route + "/undo")
        assert undone["summary"]["level"] == 31
        assert _request(restored, "POST", route + "/redo")["summary"]["level"] == 32


def _copy_installed_tree(destination: Path, version: str) -> None:
    paths = [Path("src/GameVersions.lua")]
    paths.extend(
        Path("src/TreeData") / version / name
        for name in ("tree.lua", "tree.json", "sprites.lua")
    )
    for path in paths:
        source = default_repo_root() / path
        if source.exists():
            target = destination / path
            target.parent.mkdir(parents=True, exist_ok=True)
            copy2(source, target)


def test_persistent_history_survives_identical_tree_file_replacement(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    engine: Engine,
) -> None:
    from pob_ai.web import sessions

    monkeypatch.setenv("POB_AI_MAX_WORKERS", "1")
    version = str(engine.info["latestTreeVersion"])
    original, relocated = tmp_path / "original", tmp_path / "relocated"
    _copy_installed_tree(original, version)
    _copy_installed_tree(relocated, version)
    file = Path("src/TreeData") / version / "tree.lua"
    assert (original / file).read_bytes() == (relocated / file).read_bytes()
    assert (original / file).stat().st_ino != (relocated / file).stat().st_ino

    root = original
    monkeypatch.setattr(sessions, "resolve_repo_root", lambda **_: root)
    with _client(tmp_path) as client:
        initial = _request(
            client, "POST", _SESSIONS + "/new", {"level": 30}, status=201
        )
        route = f"{_SESSIONS}/{initial['sessionId']}"
        edited = _request(client, "PATCH", route + "/character", {"level": 31})
        export = _request(client, "GET", route + "/export")
        owner_cookies = dict(client.cookies)

    root = relocated
    with _client(tmp_path, cookies=owner_cookies) as client:
        restored = _request(client, "GET", route)
        assert restored["history"] == edited["history"]
        assert restored["summary"]["level"] == 31
        undone = _request(client, "POST", route + "/undo")
        assert undone["summary"]["level"] == 30
        reapplied = _request(client, "POST", route + "/redo")
        assert reapplied["summary"]["level"] == 31
        assert _request(client, "GET", route + "/export") == export

        # With one worker, opening another session passivates the recovered build.
        _request(client, "POST", _SESSIONS + "/new", {"level": 25}, status=201)
        with (relocated / file).open("ab") as tree:
            tree.write(b"\n-- changed tree content for the stale snapshot regression\n")
        # 업스트림 트리 파일 갱신 후 콜드 복원 시 XML은 정상 로드되고, 이전 스탬프 undo만 차단한다.
        assert _request(client, "GET", route)["summary"]["level"] == 31
        assert (
            _request(client, "POST", route + "/undo", status=409)["code"]
            == "tree_data_changed"
        )

    with _client(tmp_path) as client:
        assert _request(client, "GET", route)["summary"]["level"] == 31
        assert _request(client, "GET", route + "/export") == export


def test_legacy_tree_stamps_migrate_on_history_save_from_original_install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    engine: Engine,
) -> None:
    from pob_ai.web import sessions

    version = str(engine.info["latestTreeVersion"])
    original, relocated = tmp_path / "original", tmp_path / "relocated"
    _copy_installed_tree(original, version)
    _copy_installed_tree(relocated, version)

    root = original
    monkeypatch.setattr(sessions, "resolve_repo_root", lambda **_: root)
    with _client(tmp_path) as client:
        initial = _request(
            client, "POST", _SESSIONS + "/new", {"level": 30}, status=201
        )
        sid = initial["sessionId"]
        route = f"{_SESSIONS}/{sid}"
        _request(client, "PATCH", route + "/character", {"level": 31})
        _request(client, "PATCH", route + "/character", {"level": 32})
        exported = _request(client, "GET", route + "/export")
        owner_cookies = dict(client.cookies)

    # Build the pre-SHA session row and history shapes through the normal store.
    src = original / "src"
    tree_dir = src / "TreeData" / version
    legacy: list[list[int] | None] = []
    for path in (
        src / "GameVersions.lua",
        *(tree_dir / f for f in ("tree.lua", "tree.json", "sprites.lua")),
    ):
        if path.is_file():
            stat = path.stat()
            legacy.append(
                [stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino]
            )
        else:
            legacy.append(None)
    store = SessionStore(tmp_path / "sessions")
    row = store.get(sid)
    assert row is not None
    expected_stamp = row["treeStamp"]
    row["treeStamp"] = legacy
    for step in row["history"]["past"]:
        step["treeStamp"] = legacy
    row["revision"] += 1
    store.save(row, expected_revision=row["revision"] - 1)

    root = relocated
    with _client(tmp_path, cookies=owner_cookies) as client:
        assert _request(client, "GET", route)["summary"]["level"] == 32
        assert _request(client, "GET", route + "/export") == exported
        assert (
            _request(client, "POST", route + "/undo", status=409)["code"]
            == "tree_data_changed"
        )

    root = original
    with _client(tmp_path, cookies=owner_cookies) as client:
        assert _request(client, "GET", route)["summary"]["level"] == 32
        unchanged = store.get(sid)
        assert unchanged is not None and unchanged["treeStamp"] == legacy
        assert _request(client, "POST", route + "/undo")["summary"]["level"] == 31
    migrated = store.get(sid)
    assert migrated is not None and migrated["treeStamp"] == expected_stamp
    assert migrated["history"]["past"][0]["treeStamp"] == expected_stamp
    assert migrated["history"]["future"][0]["treeStamp"] == expected_stamp

    root = relocated
    with _client(tmp_path, cookies=owner_cookies) as client:
        assert _request(client, "GET", route)["summary"]["level"] == 31
        assert _request(client, "POST", route + "/undo")["summary"]["level"] == 30
        assert _request(client, "POST", route + "/redo")["summary"]["level"] == 31
        assert _request(client, "POST", route + "/redo")["summary"]["level"] == 32


def test_history_keeps_the_latest_forty_edits(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        initial = _request(client, "POST", _SESSIONS + "/new", {"level": 1}, status=201)
        route = f"{_SESSIONS}/{initial['sessionId']}"
        for level in range(2, 43):
            latest = _request(client, "PATCH", route + "/character", {"level": level})
        _history(latest, 41, 40, 0, previous="character.patch")
        previous = _request(client, "POST", route + "/undo")
        assert previous["summary"]["level"] == 41
        _history(
            previous,
            42,
            39,
            1,
            previous="character.patch",
            next_action="character.patch",
        )


def test_switch_to_another_ascendancy_and_allocate_is_one_edit(
    tmp_path: Path,
    engine: Engine,
) -> None:
    engine.set_class("Witch", "Elementalist")
    target = min(
        (
            node
            for node in engine.nodes(ascendancy="Elementalist", types=["Notable"])
            if node.get("pathDist")
        ),
        key=lambda node: (node["pathDist"], node["id"]),
    )["id"]

    with _client(tmp_path) as client:
        initial = _request(
            client,
            "POST",
            _SESSIONS + "/new",
            {"className": "Witch", "ascendancy": "Occultist"},
            status=201,
        )
        route = f"{_SESSIONS}/{initial['sessionId']}"
        patch = {"ascendancy": "Elementalist", "allocateNodeId": target}
        applied = _request(client, "PATCH", route + "/character", patch)
        assert applied["summary"]["ascendClassName"] == "Elementalist"
        assert target in applied["tree"]["allocatedIds"]
        _history(applied, 1, 1, 0, previous="character.patch")

        undone = _request(client, "POST", route + "/undo")
        assert undone["summary"]["ascendClassName"] == "Occultist"
        assert undone["tree"]["allocatedIds"] == initial["tree"]["allocatedIds"]
        _request(
            client,
            "PATCH",
            route + "/character",
            {**patch, "allocateNodeId": 2147483647},
            status=400,
        )
        after_failure = _request(client, "GET", route)
        assert after_failure["summary"]["ascendClassName"] == "Occultist"
        assert after_failure["tree"]["allocatedIds"] == initial["tree"]["allocatedIds"]
        assert after_failure["history"] == undone["history"]
        redone = _request(client, "POST", route + "/redo")
        assert redone["summary"]["ascendClassName"] == "Elementalist"
        assert redone["tree"]["allocatedIds"] == applied["tree"]["allocatedIds"]
