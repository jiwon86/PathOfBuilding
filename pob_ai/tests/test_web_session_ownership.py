"""공유된 세션 URL(/b/<sid>)의 소유자 보호, 읽기 전용 차단(403), 안전 복제(/fork) 검증."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Any

from starlette.testclient import TestClient

from pob_ai.engine import Engine
from pob_ai.web import create_app


def _app(tmp_path: Path):
    return create_app(
        session_store_dir=tmp_path / "sessions",
        engine_factory=lambda game: Engine(game=game, workers=1),
    )


def _assert_read_only(response: Any) -> None:
    assert response.status_code == 403, response.text
    payload = response.json()
    assert payload["code"] == "session_read_only"
    assert response.headers.get("cache-control") == "no-store"


def test_owner_cookie_protects_session_across_visitors_and_restarts(
    tmp_path: Path, engine: Engine
) -> None:
    engine.set_class("Witch")
    engine.set_level(70)
    node_id = min(
        (node for node in engine.nodes() if node.get("pathDist")),
        key=lambda node: (node["pathDist"], node["id"]),
    )["id"]

    with TestClient(_app(tmp_path)) as owner:
        created = owner.post(
            "/api/sessions/new",
            json={"game": "poe1", "className": "Witch", "level": 70, "name": "Owner"},
        )
        assert created.status_code == 201, created.text
        assert created.headers.get("x-pob-session-access") == "owner"
        assert "pob_session_owner" in owner.cookies
        sid = created.json()["sessionId"]
        owner_cookies = dict(owner.cookies)

        # 소유자는 직접 편집과 Undo가 정상 동작한다
        patched = owner.patch(f"/api/sessions/{sid}/character", json={"level": 75})
        assert patched.status_code == 200
        assert patched.json()["summary"]["level"] == 75

        # 소유자 조회 시 owner 헤더와 Vary: Cookie 반환
        fetched = owner.get(f"/api/sessions/{sid}")
        assert fetched.status_code == 200
        assert fetched.headers.get("x-pob-session-access") == "owner"
        assert "cookie" in fetched.headers.get("vary", "").lower()

    # 재시작 후에도 비소유자(무쿠키 / 타 쿠키)는 읽기만 허용되고 모든 수정·삭제는 403 차단
    with TestClient(_app(tmp_path)) as anon_visitor:
        viewed = anon_visitor.get(f"/api/sessions/{sid}")
        assert viewed.status_code == 200
        assert viewed.headers.get("x-pob-session-access") == "shared"
        assert "cookie" in viewed.headers.get("vary", "").lower()

        # 읽기 전용 보조 기능은 방문자도 정상 이용 가능
        assert anon_visitor.get(f"/api/sessions/{sid}/export").status_code == 200
        assert anon_visitor.get(f"/api/sessions/{sid}/diagnose").status_code == 200
        assert (
            anon_visitor.get(
                f"/api/sessions/{sid}/tree/node-delta", params={"nodeId": node_id}
            ).status_code
            == 200
        )
        assert (
            anon_visitor.post(
                f"/api/sessions/{sid}/config/validate-custom-mods",
                json={"customMods": "+10 to maximum Life"},
            ).status_code
            == 200
        )

        # 모든 변경/삭제 요청은 403으로 거부되어야 함
        _assert_read_only(
            anon_visitor.patch(f"/api/sessions/{sid}/character", json={"level": 1})
        )
        _assert_read_only(
            anon_visitor.post(
                f"/api/sessions/{sid}/tree/allocate", json={"nodeId": node_id}
            )
        )
        _assert_read_only(
            anon_visitor.post(
                f"/api/sessions/{sid}/tree/batch",
                json={
                    "expectedRevision": 1,
                    "ops": [{"action": "allocate", "nodeId": node_id}],
                },
            )
        )
        _assert_read_only(anon_visitor.post(f"/api/sessions/{sid}/undo"))
        _assert_read_only(
            anon_visitor.put(f"/api/sessions/{sid}/config", json={"values": {}})
        )
        _assert_read_only(anon_visitor.delete(f"/api/sessions/{sid}"))

        # 다른 사용자 쿠키를 가진 방문자도 동일하게 차단된 뒤 /fork 로 안전 복제 가능
        forked_resp = anon_visitor.post(f"/api/sessions/{sid}/fork")
        assert forked_resp.status_code == 201, forked_resp.text
        assert forked_resp.headers.get("x-pob-session-access") == "owner"
        assert "pob_session_owner" in anon_visitor.cookies
        forked = forked_resp.json()
        fork_sid = forked["sessionId"]
        assert fork_sid != sid
        assert forked["summary"]["level"] == 75
        assert forked["history"]["revision"] == 0

        # 방문자는 자기 복사본만 자유롭게 편집 가능
        edited_fork = anon_visitor.patch(
            f"/api/sessions/{fork_sid}/character", json={"level": 99}
        )
        assert edited_fork.status_code == 200
        assert edited_fork.json()["summary"]["level"] == 99

        # 원본 빌드는 레벨·리비전·존재 여부 모두 100% 보존된다
        original_after = anon_visitor.get(f"/api/sessions/{sid}").json()
        assert original_after["summary"]["level"] == 75
        assert original_after["history"]["revision"] == 1

        # 타 사용자 쿠키로 원본 수정 시도 시 여전히 403 차단
        _assert_read_only(
            anon_visitor.patch(f"/api/sessions/{sid}/character", json={"level": 5})
        )

    # 원래 소유자는 재시작 후 기존 쿠키로 여전히 편집·삭제 가능
    with TestClient(_app(tmp_path), cookies=owner_cookies) as owner_reopened:
        owner_view = owner_reopened.get(f"/api/sessions/{sid}")
        assert owner_view.status_code == 200
        assert owner_view.headers.get("x-pob-session-access") == "owner"
        owner_edit = owner_reopened.patch(
            f"/api/sessions/{sid}/character", json={"level": 80}
        )
        assert owner_edit.status_code == 200
        assert owner_edit.json()["summary"]["level"] == 80
        deleted = owner_reopened.delete(f"/api/sessions/{sid}")
        assert deleted.status_code == 200 and deleted.json() == {"deleted": True}


def test_legacy_unowned_session_is_shared_and_forkable(tmp_path: Path) -> None:
    with TestClient(_app(tmp_path)) as owner:
        created = owner.post(
            "/api/sessions/new",
            json={"game": "poe1", "className": "Witch", "level": 40, "name": "Legacy"},
        )
        assert created.status_code == 201, created.text
        legacy_sid = created.json()["sessionId"]

    # 소유자 쿠키 기능 도입 이전에 저장된 레거시 세션(owner_hash IS NULL)을 재현한다
    with closing(sqlite3.connect(tmp_path / "sessions" / "sessions.sqlite3")) as db:
        db.execute(
            "UPDATE sessions SET owner_hash = NULL WHERE session_id = ?",
            (legacy_sid,),
        )
        db.commit()

    with TestClient(_app(tmp_path)) as client:
        viewed = client.get(f"/api/sessions/{legacy_sid}")
        assert viewed.status_code == 200
        assert viewed.headers.get("x-pob-session-access") == "shared"
        _assert_read_only(
            client.patch(f"/api/sessions/{legacy_sid}/character", json={"level": 50})
        )
        _assert_read_only(client.delete(f"/api/sessions/{legacy_sid}"))

        forked = client.post(f"/api/sessions/{legacy_sid}/fork")
        assert forked.status_code == 201
        assert forked.headers.get("x-pob-session-access") == "owner"
        fork_sid = forked.json()["sessionId"]
        assert (
            client.patch(
                f"/api/sessions/{fork_sid}/character", json={"level": 55}
            ).json()["summary"]["level"]
            == 55
        )
        assert (
            client.get(f"/api/sessions/{legacy_sid}").json()["summary"]["level"] == 40
        )
