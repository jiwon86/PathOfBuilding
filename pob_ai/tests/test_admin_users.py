"""관리자 유저 관리 API(/api/admin/users), 계정 정지·강제 로그아웃·빌드/계정 삭제 검증."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Any
from urllib.parse import parse_qs, urlparse

from starlette.testclient import TestClient

from pob_ai.engine import Engine
from pob_ai.web import create_app
from pob_ai.web.auth_api import GoogleIdentity, GoogleOAuthConfig
from pob_ai.web.auth_store import AuthStore

ADMIN = "/api/admin"
ORIGIN = "https://testserver"
OWNER_EMAIL = "parkjack185@gmail.com"


def _oauth_login(client: TestClient, *, code: str, next_path: str = "/") -> str:
    start = client.get(
        "/api/auth/google/start", params={"next": next_path}, follow_redirects=False
    )
    assert start.status_code == 302, start.text
    qs = parse_qs(urlparse(start.headers["location"]).query)
    cb = client.get(
        "/api/auth/google/callback",
        params={"state": qs["state"][0], "code": code},
        follow_redirects=False,
    )
    assert cb.status_code == 302, cb.text
    return cb.headers["location"]


def _admin_client(app: Any, *, code: str = "code-owner") -> TestClient:
    client = TestClient(app, base_url=ORIGIN)
    _oauth_login(client, code=code, next_path="/admin")
    return client


def _make_oauth_app(tmp_path: Path, identities: dict[str, GoogleIdentity]) -> Any:
    async def fake_exchange(
        code: str, _verifier: str, _redirect: str, _nonce: str
    ) -> GoogleIdentity:
        return identities[code]

    return create_app(
        session_store_dir=tmp_path / "sessions",
        engine_factory=lambda game: Engine(game=game, workers=1),
        google_oauth=GoogleOAuthConfig(
            client_id="test-client-id",
            client_secret="test-client-secret",
            public_origin=ORIGIN,
        ),
        google_exchange_fn=fake_exchange,
    )


def test_admin_users_requires_admin_account_and_same_origin(tmp_path: Path) -> None:
    identities = {
        "code-owner": GoogleIdentity(
            sub="sub-owner", email=OWNER_EMAIL, name="ZedOwner"
        ),
        "code-user": GoogleIdentity(
            sub="sub-user", email="user@example.com", name="NormalUser"
        ),
    }
    app = _make_oauth_app(tmp_path, identities)
    with TestClient(app, base_url=ORIGIN) as anon:
        assert anon.get(f"{ADMIN}/users").status_code == 401
        assert (
            anon.post(
                f"{ADMIN}/users/u1/revoke-sessions", headers={"Origin": ORIGIN}
            ).status_code
            == 401
        )

    with TestClient(app, base_url=ORIGIN) as normal_user:
        _oauth_login(normal_user, code="code-user")
        assert normal_user.get(f"{ADMIN}/users").status_code == 403
        assert (
            normal_user.patch(
                f"{ADMIN}/users/u1",
                json={"displayName": "X"},
                headers={"Origin": ORIGIN},
            ).status_code
            == 403
        )

    with _admin_client(app) as admin:
        assert admin.get(f"{ADMIN}/users").status_code == 200
        # 다른 출처에서의 변경·삭제 요청은 CSRF 방어로 403 차단된다
        assert (
            admin.patch(
                f"{ADMIN}/users/u1",
                json={"displayName": "X"},
                headers={"Origin": "https://evil.example"},
            ).status_code
            == 403
        )
        assert (
            admin.delete(
                f"{ADMIN}/users/u1",
                headers={"Origin": "https://evil.example"},
            ).status_code
            == 403
        )


def test_legacy_users_db_migration_preserves_users(tmp_path: Path) -> None:
    db_path = tmp_path / "users.sqlite3"
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute(
            """
            CREATE TABLE users (
                user_id TEXT PRIMARY KEY NOT NULL,
                google_sub TEXT UNIQUE NOT NULL,
                email TEXT NOT NULL,
                display_name TEXT NOT NULL,
                custom_name INTEGER NOT NULL DEFAULT 0,
                avatar_url TEXT,
                created_at REAL NOT NULL,
                last_login_at REAL NOT NULL
            )
            """
        )
        db.execute(
            """
            INSERT INTO users
                (user_id, google_sub, email, display_name, custom_name, avatar_url, created_at, last_login_at)
            VALUES
                ('legacy-u1', 'sub-legacy', 'legacy@example.com', 'LegacyExile', 1, NULL, 100.0, 200.0),
                ('legacy-owner', 'sub-owner', 'ParkJack185@gmail.com', 'OwnerExile', 0, NULL, 110.0, 210.0)
            """
        )

    store = AuthStore(tmp_path)
    items, total = store.list_users(sort="created", now=300.0)
    assert total == 2
    by_id = {row["userId"]: row for row in items}
    assert by_id["legacy-u1"]["status"] == "active"
    assert by_id["legacy-u1"]["customName"] is True
    assert by_id["legacy-u1"]["isAdmin"] is False
    assert by_id["legacy-u1"]["isDefaultAdmin"] is False
    assert by_id["legacy-u1"]["suspendedReason"] is None
    assert by_id["legacy-u1"]["adminNote"] is None
    assert by_id["legacy-owner"]["isAdmin"] is True
    assert by_id["legacy-owner"]["isDefaultAdmin"] is True


def test_admin_users_list_filter_sort_pagination_and_overview(tmp_path: Path) -> None:
    identities = {
        "code-owner": GoogleIdentity(
            sub="sub-owner", email=OWNER_EMAIL, name="ZedOwner"
        ),
        "code-alice": GoogleIdentity(
            sub="sub-secret-alice", email="alice_100%@example.com", name="Charlie"
        ),
        "code-bob": GoogleIdentity(
            sub="sub-secret-bob", email="bob@example.com", name="Alpha"
        ),
        "code-cara": GoogleIdentity(
            sub="sub-secret-cara", email="cara@example.com", name="Bravo"
        ),
    }
    app = _make_oauth_app(tmp_path, identities)

    with TestClient(app, base_url=ORIGIN) as c_alice:
        _oauth_login(c_alice, code="code-alice")
        r1 = c_alice.post(
            "/api/sessions/new", json={"game": "poe1", "name": "Alice Build 1"}
        )
        r2 = c_alice.post(
            "/api/sessions/new", json={"game": "poe1", "name": "Alice Build 2"}
        )
        assert r1.status_code == r2.status_code == 201

    with TestClient(app, base_url=ORIGIN) as c_bob:
        _oauth_login(c_bob, code="code-bob")
        assert (
            c_bob.post(
                "/api/sessions/new", json={"game": "poe1", "name": "Bob Build"}
            ).status_code
            == 201
        )

    with TestClient(app, base_url=ORIGIN) as c_cara:
        _oauth_login(c_cara, code="code-cara")

    with _admin_client(app) as admin:
        # 1) 이름순 정렬 + 페이지네이션 검증 (Alpha, Bravo, Charlie, ZedOwner)
        page1 = admin.get(
            f"{ADMIN}/users", params={"sort": "name", "limit": 2, "offset": 0}
        )
        assert page1.status_code == 200, page1.text
        p1 = page1.json()
        assert p1["total"] == 4
        assert [u["displayName"] for u in p1["items"]] == ["Alpha", "Bravo"]
        assert p1["items"][0]["buildCount"] == 1
        assert p1["items"][1]["buildCount"] == 0

        # 민감 필드(google_sub / token_hash)는 절대 노출되지 않는다
        raw_text = page1.text
        assert "sub-secret-" not in raw_text
        assert "googleSub" not in raw_text
        assert "tokenHash" not in raw_text

        page2 = admin.get(
            f"{ADMIN}/users", params={"sort": "name", "limit": 2, "offset": 2}
        )
        p2 = page2.json()
        assert [u["displayName"] for u in p2["items"]] == ["Charlie", "ZedOwner"]
        assert p2["items"][0]["buildCount"] == 2
        assert p2["items"][1]["isAdmin"] is True
        assert p2["items"][1]["isDefaultAdmin"] is True
        alice_uid = p2["items"][0]["userId"]

        # 2) '%' 문자가 포함된 부분 검색어가 와일드카드로 오동작하지 않는지 확인
        searched = admin.get(f"{ADMIN}/users", params={"q": "100%"})
        assert searched.status_code == 200
        assert [u["userId"] for u in searched.json()["items"]] == [alice_uid]

        # 3) Alice 정지 후 상태 필터 및 overview userCounts 검증
        patched = admin.patch(
            f"{ADMIN}/users/{alice_uid}",
            json={"status": "suspended", "suspendedReason": "정책 위반"},
            headers={"Origin": ORIGIN},
        )
        assert patched.status_code == 200

        suspended_only = admin.get(f"{ADMIN}/users", params={"status": "suspended"})
        assert [u["userId"] for u in suspended_only.json()["items"]] == [alice_uid]

        active_only = admin.get(f"{ADMIN}/users", params={"status": "active"})
        assert alice_uid not in [u["userId"] for u in active_only.json()["items"]]

        ov = admin.get(f"{ADMIN}/overview")
        assert ov.status_code == 200
        uc = ov.json()["userCounts"]
        assert uc["total"] == 4
        assert uc["active"] == 3
        assert uc["suspended"] == 1
        assert uc["admins"] == 1
        assert uc["accountBuilds"] == 3


def test_admin_user_lifecycle_suspend_revoke_builds_and_delete(tmp_path: Path) -> None:
    identities = {
        "code-owner": GoogleIdentity(
            sub="sub-owner", email=OWNER_EMAIL, name="OwnerAdmin"
        ),
        "code-alice": GoogleIdentity(
            sub="sub-alice", email="alice@example.com", name="Alice Original"
        ),
        "code-bob": GoogleIdentity(sub="sub-bob", email="bob@example.com", name="Bob"),
    }
    app = _make_oauth_app(tmp_path, identities)

    with (
        TestClient(app, base_url=ORIGIN) as c_alice,
        TestClient(app, base_url=ORIGIN) as c_bob,
        _admin_client(app) as admin,
    ):
        _oauth_login(c_alice, code="code-alice")
        _oauth_login(c_bob, code="code-bob")

        owner_uid = admin.get("/api/auth/me").json()["user"]["id"]
        alice_uid = c_alice.get("/api/auth/me").json()["user"]["id"]
        bob_uid = c_bob.get("/api/auth/me").json()["user"]["id"]

        owner_b = admin.post(
            "/api/sessions/new", json={"game": "poe1", "name": "Owner Build"}
        )
        assert owner_b.status_code == 201
        owner_sid = owner_b.json()["sessionId"]

        # 기본 최고 관리자 및 본인 보호 검증 (권한 해제 · 정지 · 삭제 불가 + 소유 빌드 보존)
        for bad_payload in (
            {"isAdmin": False},
            {"status": "suspended"},
            {"isAdmin": "yes"},
        ):
            assert (
                admin.patch(
                    f"{ADMIN}/users/{owner_uid}",
                    json=bad_payload,
                    headers={"Origin": ORIGIN},
                ).status_code
                == 400
            )
        assert (
            admin.delete(
                f"{ADMIN}/users/{owner_uid}", headers={"Origin": ORIGIN}
            ).status_code
            == 400
        )
        assert admin.get(f"/api/sessions/{owner_sid}").status_code == 200

        # Bob에게 관리자 권한 부여 후 관리자 API 접근 확인 -> 다시 해제
        promo = admin.patch(
            f"{ADMIN}/users/{bob_uid}",
            json={"isAdmin": True},
            headers={"Origin": ORIGIN},
        )
        assert promo.status_code == 200 and promo.json()["user"]["isAdmin"] is True
        assert c_bob.get(f"{ADMIN}/overview").status_code == 200
        # 다른 관리자 계정이 기본 최고 관리자의 권한을 해제하려고 하면 400 차단
        assert (
            c_bob.patch(
                f"{ADMIN}/users/{owner_uid}",
                json={"isAdmin": False},
                headers={"Origin": ORIGIN},
            ).status_code
            == 400
        )
        assert (
            c_bob.delete(
                f"{ADMIN}/users/{owner_uid}",
                headers={"Origin": ORIGIN},
            ).status_code
            == 400
        )
        demote = admin.patch(
            f"{ADMIN}/users/{bob_uid}",
            json={"isAdmin": False},
            headers={"Origin": ORIGIN},
        )
        assert demote.status_code == 200 and demote.json()["user"]["isAdmin"] is False
        assert c_bob.get(f"{ADMIN}/overview").status_code == 403

        b1 = c_alice.post(
            "/api/sessions/new", json={"game": "poe1", "name": "Alice One"}
        )
        b2 = c_alice.post(
            "/api/sessions/new", json={"game": "poe1", "name": "Alice Two"}
        )
        bob_b = c_bob.post(
            "/api/sessions/new", json={"game": "poe1", "name": "Bob Keep"}
        )
        assert b1.status_code == b2.status_code == bob_b.status_code == 201
        sid1, sid2 = b1.json()["sessionId"], b2.json()["sessionId"]
        bob_sid = bob_b.json()["sessionId"]

        # 1) 상세 조회 및 유효성 검사 오류(400/404/415)
        detail = admin.get(f"{ADMIN}/users/{alice_uid}")
        assert detail.status_code == 200
        djson = detail.json()
        assert djson["user"]["activeSessions"] == 1
        assert len(djson["user"]["sessions"]) == 1
        assert "tokenHash" not in detail.text
        assert [b["sessionId"] for b in djson["builds"]] == [sid2, sid1]

        assert admin.get(f"{ADMIN}/users/missing-user").status_code == 404
        assert (
            admin.patch(
                f"{ADMIN}/users/{alice_uid}",
                content=b"{}",
                headers={"Origin": ORIGIN, "Content-Type": "text/plain"},
            ).status_code
            == 415
        )
        assert (
            admin.patch(
                f"{ADMIN}/users/{alice_uid}",
                json={"unknownField": 1},
                headers={"Origin": ORIGIN},
            ).status_code
            == 400
        )
        assert (
            admin.patch(
                f"{ADMIN}/users/{alice_uid}",
                json={"displayName": ""},
                headers={"Origin": ORIGIN},
            ).status_code
            == 400
        )

        # 2) 닉네임 변경(커스텀 고정) + 관리자 메모 저장
        updated = admin.patch(
            f"{ADMIN}/users/{alice_uid}",
            json={"displayName": "ModEdited", "adminNote": "테스트 메모"},
            headers={"Origin": ORIGIN},
        )
        assert updated.status_code == 200
        u_data = updated.json()["user"]
        assert u_data["displayName"] == "ModEdited"
        assert u_data["customName"] is True
        assert u_data["adminNote"] == "테스트 메모"

        # 3) 강제 로그아웃: 기존 세션 쿠키 즉시 무효화
        revoked = admin.post(
            f"{ADMIN}/users/{alice_uid}/revoke-sessions",
            headers={"Origin": ORIGIN},
        )
        assert revoked.status_code == 200
        assert revoked.json()["revoked"] == 1
        assert revoked.json()["user"]["activeSessions"] == 0
        assert c_alice.get("/api/auth/me").json()["user"] is None

        # 재로그인 시 custom_name=1 덕분에 Google 이름이 닉네임을 덮어쓰지 않는다
        _oauth_login(c_alice, code="code-alice")
        assert c_alice.get("/api/auth/me").json()["user"]["name"] == "ModEdited"

        # 4) 계정 정지 -> 즉시 세션 무효화 + 재로그인 차단 -> 해제 후 복구
        suspended = admin.patch(
            f"{ADMIN}/users/{alice_uid}",
            json={"status": "suspended", "suspendedReason": "스팸 제보 반복"},
            headers={"Origin": ORIGIN},
        )
        assert suspended.status_code == 200
        assert suspended.json()["user"]["status"] == "suspended"
        assert suspended.json()["user"]["suspendedReason"] == "스팸 제보 반복"
        assert suspended.json()["user"]["activeSessions"] == 0
        assert c_alice.get("/api/auth/me").json()["user"] is None

        blocked_redir = _oauth_login(c_alice, code="code-alice")
        assert "auth_error=suspended" in blocked_redir
        assert c_alice.get("/api/auth/me").json()["user"] is None

        unsuspended = admin.patch(
            f"{ADMIN}/users/{alice_uid}",
            json={"status": "active"},
            headers={"Origin": ORIGIN},
        )
        assert unsuspended.status_code == 200
        assert unsuspended.json()["user"]["status"] == "active"
        assert unsuspended.json()["user"]["suspendedReason"] is None
        assert unsuspended.json()["user"]["suspendedAt"] is None

        ok_redir = _oauth_login(c_alice, code="code-alice")
        assert ok_redir == "/"
        assert c_alice.get("/api/auth/me").json()["user"]["id"] == alice_uid

        # 5) 타 유저의 빌드는 해당 유저 경로에서 삭제 불가(404)
        assert (
            admin.delete(
                f"{ADMIN}/users/{alice_uid}/builds/{bob_sid}",
                headers={"Origin": ORIGIN},
            ).status_code
            == 404
        )
        assert admin.get(f"/api/sessions/{bob_sid}").status_code == 200

        # 6) 개별 빌드 삭제 확인
        del_one = admin.delete(
            f"{ADMIN}/users/{alice_uid}/builds/{sid1}",
            headers={"Origin": ORIGIN},
        )
        assert del_one.status_code == 200 and del_one.json() == {
            "deleted": True,
            "sessionId": sid1,
        }
        assert admin.get(f"/api/sessions/{sid1}").status_code == 404
        assert admin.get(f"/api/sessions/{sid2}").status_code == 200

        # 7) 유저 영구 삭제 -> 남은 빌드 일괄 삭제 + 계정·세션 삭제 (Bob 데이터 유지)
        del_user = admin.delete(
            f"{ADMIN}/users/{alice_uid}",
            headers={"Origin": ORIGIN},
        )
        assert del_user.status_code == 200
        assert del_user.json() == {"deleted": True, "deletedBuilds": 1}
        assert admin.get(f"{ADMIN}/users/{alice_uid}").status_code == 404
        assert admin.get(f"/api/sessions/{sid2}").status_code == 404
        assert c_alice.get("/api/auth/me").json()["user"] is None

        assert admin.get(f"{ADMIN}/users/{bob_uid}").status_code == 200
        assert admin.get(f"/api/sessions/{bob_sid}").status_code == 200
