"""HTTP session history against disposable native PoB engines."""

from __future__ import annotations

import gzip
from hashlib import sha256
import json
from pathlib import Path
from shutil import copy2
from typing import Any
import xml.etree.ElementTree as ET

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import (
    Engine,
    EngineCommandError,
    EngineError,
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


@pytest.mark.skipif(not _HAS_POE2, reason="PoE2 checkout required")
def test_poe2_saved_runes_are_rebuilt_on_cold_export_and_history_restore(
    tmp_path: Path,
) -> None:
    with _client(tmp_path) as client:
        initial = _request(
            client,
            "POST",
            _SESSIONS + "/new",
            {"game": "poe2", "level": 75},
            status=201,
        )
        sid = initial["sessionId"]
        route = f"{_SESSIONS}/{sid}"
        _request(
            client,
            "POST",
            route + "/items/equip",
            {"slot": "Boots", "unique": "Wondertrap"},
        )
        stale = _request(client, "PATCH", route + "/character", {"level": 76})
        cookies = dict(client.cookies)

    # 예전 서버가 외부 아이템을 다시 저장하면서 룬과 헤더를 중복한 경우.
    store = SessionStore(tmp_path / "sessions")
    row = store.get(sid)
    assert row is not None
    for snapshot in (row, row["history"]["past"][-1]):
        root = ET.fromstring(snapshot["xml"])
        boots = root.find("Items/Item")
        life = root.find("Build/PlayerStat[@stat='Life']")
        assert boots is not None and life is not None
        boots.text = """Rarity: UNIQUE
Wondertrap
Silk Slippers
Item Level: 65
Quality: 20
Sockets: S S
Rune: Tecrod's Gaze
Rune: Tecrod's Gaze
LevelReq: 60
Implicits: 2
{enchant}{rune}20% increased Movement Speed when on Low Life
{enchant}4% increased Movement Speed
Implicits: 2
Base ID: Metadata/Items/Armours/Boots/FourBootsInt4
UniqueID: 1234
Item Level: 65
Quality: 20
Sockets: S
Rune: Tecrod's Gaze
LevelReq: 60
20% increased Movement Speed"""
        life.set("value", "-1")
        snapshot["xml"] = ET.tostring(root, encoding="unicode")
    row["revision"] += 1
    store.save(row, expected_revision=row["revision"] - 1)

    # 같은 리비전과 트리 지문을 가진 v6 캐시는 복원한 룬을 포함하지 않는다.
    stale["history"]["revision"] = row["revision"]
    raw = json.dumps(stale).encode()
    key = json.dumps(
        ["v6", "poe2", row["summary"]["treeVersion"], row["treeStamp"], row["name"]],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    assert store.put_state_blob(
        sid,
        revision=row["revision"],
        cache_key=sha256(key).hexdigest(),
        etag=sha256(raw).hexdigest(),
        gzipped=gzip.compress(raw),
    )

    with _client(tmp_path, cookies=cookies) as client:
        for action, level in (("", 76), ("undo", 75), ("redo", 76)):
            if action:
                _request(client, "POST", f"{route}/{action}")
            # 최초 요청은 상태 조회 없이 저장 XML을 바로 내보낸다.
            exported = _request(client, "GET", route + "/export")
            root = ET.fromstring(exported["xml"])
            item = root.findtext("Items/Item")
            assert item is not None
            assert item.count("Rune: Tecrod's Gaze") == 1
            assert (
                "{enchant}{rune}10% increased Movement Speed when on Low Life" in item
            )
            assert "Base ID:" not in item and "UniqueID:" not in item
            state = _request(client, "GET", route)
            assert state["summary"]["level"] == level
            assert _slot(state, "Boots")["item"]["runes"] == ["Tecrod's Gaze"]
            life = root.find("Build/PlayerStat[@stat='Life']")
            assert (
                life is not None
                and float(life.attrib["value"]) == state["stats"]["Life"]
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


def _copy_poe2_tree(destination: Path, version: str) -> None:
    paths = [Path("src/GameVersions.lua")]
    paths.extend(
        Path("src/TreeData") / version / name
        for name in ("tree.lua", "tree.json", "sprites.lua")
    )
    for path in paths:
        source = default_poe2_repo_root() / path
        if source.exists():
            target = destination / path
            target.parent.mkdir(parents=True, exist_ok=True)
            copy2(source, target)


def _mixed_tree_xml(engine: Engine) -> str:
    engine.set_class("Witch")
    document = ET.fromstring(engine.save_xml())
    tree = document.find("Tree")
    old = ET.parse(default_repo_root() / "spec/TestBuilds/3.13/OccVortex.xml").find(
        "Tree/Spec"
    )
    assert tree is not None and old is not None
    sockets_el = old.find("Sockets")
    assert sockets_el is not None
    sockets_el.clear()
    tree.append(old)
    return ET.tostring(document, encoding="unicode")


@pytest.mark.skipif(not _HAS_POE2, reason="PoE2 체크아웃이 필요합니다")
def test_poe2_cold_reopen_and_edit_survive_upstream_tree_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PoB2 업스트림 업데이트(GameVersions·TreeData 해시 변경) 후 기존 저장 PoE2 빌드가 409 없이 복원·편집된다."""
    from pob_ai.web import sessions

    repo_copy = tmp_path / "poe2_repo"
    _copy_poe2_tree(repo_copy, "1_0")
    monkeypatch.setattr(sessions, "resolve_repo_root", lambda **_: repo_copy)

    with _client(tmp_path) as client:
        created = _request(
            client,
            "POST",
            _SESSIONS + "/new",
            {"game": "poe2", "className": "Ranger", "level": 90},
            status=201,
        )
        sid = created["sessionId"]
        route = f"{_SESSIONS}/{sid}"
        edited = _request(client, "PATCH", route + "/character", {"level": 91})
        exported = _request(client, "GET", route + "/export")
        owner_cookies = dict(client.cookies)

    store = SessionStore(tmp_path / "sessions")
    row_before = store.get(sid)
    assert row_before is not None
    old_stamp = row_before["treeStamp"]

    # 업스트림 PoB2 패치(0.24.0 → 0.25.0)처럼 GameVersions.lua와 TreeData/1_0/tree.lua 지문이 모두 바뀐 상황 재현
    with (repo_copy / "src/GameVersions.lua").open("ab") as fh:
        fh.write(b"\n-- simulated upstream PoB2 release\n")
    with (repo_copy / "src/TreeData/1_0/tree.lua").open("ab") as fh:
        fh.write(b"\n-- simulated 1_0 tree data refresh\n")

    with _client(tmp_path, cookies=owner_cookies) as client:
        reopened = _request(client, "GET", route)
        assert reopened["summary"]["level"] == 91
        assert reopened["summary"]["treeVersion"] == "1_0"
        assert reopened["history"] == edited["history"]
        assert _request(client, "GET", route + "/export") == exported
        # 읽기 전용 GET은 저장된 원본 treeStamp를 훼손하지 않는다.
        row_after_get = store.get(sid)
        assert row_after_get is not None and row_after_get["treeStamp"] == old_stamp
        # 업데이트 이전 시점 스냅샷으로의 undo는 여전히 409로 안전 차단한다.
        assert (
            _request(client, "POST", route + "/undo", status=409)["code"]
            == "tree_data_changed"
        )
        # 업그레이드 후 새 편집·undo·redo는 현재 지문으로 정상 동작한다.
        after_edit = _request(client, "PATCH", route + "/character", {"level": 92})
        assert after_edit["summary"]["level"] == 92
        assert _request(client, "POST", route + "/undo")["summary"]["level"] == 91
        assert _request(client, "POST", route + "/redo")["summary"]["level"] == 92


def test_cross_version_preset_and_inverse_undo_redo_after_tree_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, engine: Engine
) -> None:
    """트리 갱신 직후 크로스 버전 프리셋 전환과 역방향 undo/redo가 모두 거짓 409 없이 동작한다."""
    from pob_ai.web import sessions

    latest = str(engine.info["latestTreeVersion"])
    xml = _mixed_tree_xml(engine)
    repo_copy = tmp_path / "poe1_repo"
    _copy_installed_tree(repo_copy, latest)
    _copy_installed_tree(repo_copy, "3_13")
    monkeypatch.setattr(sessions, "resolve_repo_root", lambda **_: repo_copy)

    # 케이스 A: latest(변경 대상) 상태에서 재시작 후 첫 편집이 3_13 프리셋 전환 → 직후 undo/redo 성공
    with _client(tmp_path) as client:
        imported = _request(
            client, "POST", _SESSIONS + "/import", {"xml": xml}, status=201
        )
        sid_a = imported["sessionId"]
        route_a = f"{_SESSIONS}/{sid_a}"
        cookies_a = dict(client.cookies)

    # 케이스 B: 3_13 → latest 전환 이력 저장 후 latest만 갱신 → 첫 undo(3_13) 및 직후 redo(latest) 모두 성공
    with _client(tmp_path) as client:
        imported_b = _request(
            client, "POST", _SESSIONS + "/import", {"xml": xml}, status=201
        )
        sid_b = imported_b["sessionId"]
        route_b = f"{_SESSIONS}/{sid_b}"
        assert (
            _request(client, "PATCH", route_b + "/preset", {"treeSpecId": 2})["tree"][
                "treeVersion"
            ]
            == "3_13"
        )
        assert (
            _request(client, "PATCH", route_b + "/preset", {"treeSpecId": 1})["tree"][
                "treeVersion"
            ]
            == latest
        )
        cookies_b = dict(client.cookies)

    # latest 트리 파일만 갱신하고 3_13과 GameVersions.lua는 그대로 유지
    with (repo_copy / "src/TreeData" / latest / "tree.lua").open("ab") as fh:
        fh.write(b"\n-- simulated latest tree hotfix\n")

    with _client(tmp_path, cookies=cookies_a) as client:
        assert _request(client, "GET", route_a)["tree"]["treeVersion"] == latest
        assert (
            _request(client, "PATCH", route_a + "/preset", {"treeSpecId": 2})["tree"][
                "treeVersion"
            ]
            == "3_13"
        )
        assert _request(client, "POST", route_a + "/undo")["tree"]["treeVersion"] == latest
        assert _request(client, "POST", route_a + "/redo")["tree"]["treeVersion"] == "3_13"

    with _client(tmp_path, cookies=cookies_b) as client:
        assert _request(client, "GET", route_b)["tree"]["treeVersion"] == latest
        assert _request(client, "POST", route_b + "/undo")["tree"]["treeVersion"] == "3_13"
        assert _request(client, "POST", route_b + "/redo")["tree"]["treeVersion"] == latest


def test_state_blob_cache_does_not_store_mismatched_engine_output_on_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, engine: Engine
) -> None:
    """라이브 엔진 지문(B)과 디스크 지문(A)이 어긋난 롤백 조회에서 B 결과가 A 캐시 키로 저장되지 않는다."""
    from pob_ai.web import sessions

    version = str(engine.info["latestTreeVersion"])
    repo_copy = tmp_path / "repo"
    _copy_installed_tree(repo_copy, version)
    tree_file = repo_copy / "src/TreeData" / version / "tree.lua"
    bytes_a = tree_file.read_bytes()
    monkeypatch.setattr(sessions, "resolve_repo_root", lambda **_: repo_copy)

    with _client(tmp_path) as client:
        created = _request(
            client, "POST", _SESSIONS + "/new", {"level": 40}, status=201
        )
        sid = created["sessionId"]
        route = f"{_SESSIONS}/{sid}"
        revision = created["history"]["revision"]
        name = created["summary"]["name"]

    store = SessionStore(tmp_path / "sessions")
    stamp_a = sessions._observe_tree("poe1", version).content
    key_a = sessions.WebSessionManager._state_blob_storage_key(
        "poe1", version, stamp_a, name
    )
    # 디스크를 B로 변경 후 콜드 GET → 엔진은 B로 로드되고 상태 캐시도 B 키로 교체됨
    tree_file.write_bytes(bytes_a + b"\n-- tree B\n")

    with _client(tmp_path) as client:
        assert _request(client, "GET", route)["summary"]["level"] == 40
        stamp_b = sessions._observe_tree("poe1", version).content
        key_b = sessions.WebSessionManager._state_blob_storage_key(
            "poe1", version, stamp_b, name
        )
        assert store.get_state_blob(sid, revision=revision, cache_key=key_b) is not None
        assert store.get_state_blob(sid, revision=revision, cache_key=key_a) is None

        # 라이브 엔진은 B를 유지한 채 디스크 파일만 A로 롤백 후 GET → B 결과가 A 키에 오염되면 안 됨
        tree_file.write_bytes(bytes_a)
        assert _request(client, "GET", route)["summary"]["level"] == 40
        assert store.get_state_blob(sid, revision=revision, cache_key=key_a) is None
        assert store.get_state_blob(sid, revision=revision, cache_key=key_b) is not None


def test_cold_reopen_distinguishes_xml_rejection_from_worker_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, engine: Engine
) -> None:
    """트리 변경 후 콜드 복원 시 XML 거절(EngineCommandError)만 409로 반환하고, 워커 오류(EngineError)는 tree_data_changed로 오분류하지 않는다."""
    from pob_ai.web import sessions

    version = str(engine.info["latestTreeVersion"])
    repo_copy = tmp_path / "repo"
    _copy_installed_tree(repo_copy, version)
    monkeypatch.setattr(sessions, "resolve_repo_root", lambda **_: repo_copy)

    with _client(tmp_path) as client:
        created = _request(
            client, "POST", _SESSIONS + "/new", {"level": 50}, status=201
        )
        sid = created["sessionId"]
        route = f"{_SESSIONS}/{sid}"
        exported = _request(client, "GET", route + "/export")

    with (repo_copy / "src/GameVersions.lua").open("ab") as fh:
        fh.write(b"\n-- simulated upgrade\n")

    def fail_xml(_self: Engine, _xml: str, _name: str | None = None) -> dict[str, Any]:
        raise EngineCommandError(
            "load_xml_failed", "invalid tree node in upgraded schema"
        )

    def fail_worker(
        _self: Engine, _xml: str, _name: str | None = None
    ) -> dict[str, Any]:
        raise EngineError("worker timed out")

    with monkeypatch.context() as mp:
        mp.setattr(Engine, "load_xml", fail_xml)
        with _client(tmp_path) as client:
            conflict = _request(client, "GET", route, status=409)
            assert conflict["code"] == "tree_data_changed"
            assert _request(client, "GET", route + "/export") == exported

    with monkeypatch.context() as mp:
        mp.setattr(Engine, "load_xml", fail_worker)
        with _client(tmp_path) as client:
            response = client.get(route)
            assert response.status_code != 409
            body = response.json()
            assert body.get("code") != "tree_data_changed"
            assert "worker timed out" in body.get("error", "")
