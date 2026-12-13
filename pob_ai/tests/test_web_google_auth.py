"""Google OAuth 2.0(PKCE) 로그인, 계정 귀속 빌드 저장·계속 편집·축출 보호·한도 검증."""

from __future__ import annotations

import base64
from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine
from pob_ai.web import create_app
from pob_ai.web.auth_api import GoogleIdentity, GoogleOAuthConfig
from pob_ai.web.auth_store import AuthStore
from pob_ai.web.session_store import SessionStore, UserBuildLimitExceeded


def _sample_record(
    sid: str,
    *,
    name: str = "Build",
    updated_at: float = 100.0,
    owner_hash: str | None = None,
    owner_user_id: str | None = None,
) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "sessionId": sid,
        "revision": 0,
        "name": name,
        "game": "poe1",
        "xml": "<PathOfBuilding/>",
        "summary": {"className": "Witch", "ascendClassName": "None", "level": 90},
        "history": {"undo": [], "redo": []},
        "createdAt": updated_at,
        "updatedAt": updated_at,
    }
    if owner_hash is not None:
        rec["ownerHash"] = owner_hash
    if owner_user_id is not None:
        rec["ownerUserId"] = owner_user_id
    return rec


def test_auth_store_oauth_state_single_use_and_sessions(tmp_path: Path) -> None:
    store = AuthStore(tmp_path)
    state, cookie_tok = store.create_oauth_state(
        code_verifier="verifier-abc", nonce="nonce-1", next_path="/b/abc", now=1000.0
    )
    # 쿠키가 다르면 소비 거부
    assert store.consume_oauth_state(state, "wrong-cookie", now=1001.0) is None
    # 정상 소비는 1회만 성공
    rec = store.consume_oauth_state(state, cookie_tok, now=1001.0)
    assert rec is not None
    assert rec.code_verifier == "verifier-abc"
    assert rec.nonce == "nonce-1"
    assert rec.next_path == "/b/abc"
    assert store.consume_oauth_state(state, cookie_tok, now=1002.0) is None

    # 만료된 state는 거부
    exp_state, exp_cookie = store.create_oauth_state(
        code_verifier="v2", nonce="n2", next_path="/", now=1000.0
    )
    assert store.consume_oauth_state(exp_state, exp_cookie, now=2000.0) is None

    # 사용자 upsert 및 로그인 세션 생성/만료/삭제
    user = store.upsert_google_user(
        google_sub="google-sub-1",
        email="exile@example.com",
        display_name="Exile One",
        avatar_url="https://example.com/a.png",
        now=1000.0,
    )
    same = store.upsert_google_user(
        google_sub="google-sub-1",
        email="exile@example.com",
        display_name="Exile Updated",
        avatar_url=None,
        now=1010.0,
    )
    assert same.user_id == user.user_id
    assert same.display_name == "Exile Updated"

    # 닉네임 수동 변경 후 Google 재로그인 시 커스텀 닉네임이 덮어쓰이지 않아야 한다
    renamed = store.update_display_name(user.user_id, "  검성  레전드  ")
    assert renamed is not None and renamed.display_name == "검성 레전드"
    after_relogin = store.upsert_google_user(
        google_sub="google-sub-1",
        email="exile@example.com",
        display_name="Google Real Name",
        avatar_url=None,
        now=1020.0,
    )
    assert after_relogin.display_name == "검성 레전드"
    with pytest.raises(ValueError):
        store.update_display_name(user.user_id, "   ")
    with pytest.raises(ValueError):
        store.update_display_name(user.user_id, "a" * 31)

    tok = store.create_session(user.user_id, now=1000.0)
    loaded = store.get_user_by_token(tok, now=1050.0)
    assert loaded is not None and loaded.user_id == user.user_id
    assert store.delete_session(tok) is True
    assert store.get_user_by_token(tok, now=1060.0) is None


def test_session_store_protects_account_builds_from_guest_lru_and_enforces_quota(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path, limit=2, user_limit=2)

    # 계정 소유 빌드 2개 저장 (상한 2)
    store.save(
        _sample_record("acct1", name="Acct 1", updated_at=10.0, owner_user_id="user-a"),
        expected_revision=None,
    )
    store.save(
        _sample_record("acct2", name="Acct 2", updated_at=20.0, owner_user_id="user-a"),
        expected_revision=None,
    )
    with pytest.raises(UserBuildLimitExceeded):
        store.save(
            _sample_record(
                "acct3", name="Acct 3", updated_at=30.0, owner_user_id="user-a"
            ),
            expected_revision=None,
        )

    # 익명 게스트 세션이 LRU 상한(2)을 넘겨도 계정 빌드는 절대 축출되지 않는다
    for idx in range(5):
        store.save(
            _sample_record(
                f"guest{idx}",
                name=f"Guest {idx}",
                updated_at=40.0 + idx,
                owner_hash="browser-h",
            ),
            expected_revision=None,
        )
    assert store.metadata("acct1") is not None
    assert store.metadata("acct2") is not None
    assert store.metadata("guest0") is None
    assert store.metadata("guest4") is not None
    assert [row["sessionId"] for row in store.list_by_user("user-a")] == [
        "acct2",
        "acct1",
    ]

    # 게스트 빌드 일괄 편입(다른 계정 user-b, 한도 2개)
    claimed = store.claim_by_owner_hash("browser-h", "user-b")
    assert set(claimed) == {"guest3", "guest4"}
    assert store.count_by_user("user-b") == 2


def _do_google_login(
    client: TestClient,
    *,
    code: str,
    next_path: str = "/",
    captured: dict[str, Any] | None = None,
) -> str:
    start = client.get(
        "/api/auth/google/start", params={"next": next_path}, follow_redirects=False
    )
    assert start.status_code == 302, start.text
    loc = urlparse(start.headers["location"])
    assert loc.netloc == "accounts.google.com"
    qs = parse_qs(loc.query)
    state = qs["state"][0]
    challenge = qs["code_challenge"][0]
    assert qs["code_challenge_method"] == ["S256"]

    cb = client.get(
        "/api/auth/google/callback",
        params={"state": state, "code": code},
        follow_redirects=False,
    )
    assert cb.status_code == 302, cb.text
    if captured is not None:
        # PKCE S256 챌린지가 콜백 교환 시 전달된 verifier와 일치하는지 확인
        expected_challenge = (
            base64.urlsafe_b64encode(
                sha256(captured["code_verifier"].encode("ascii")).digest()
            )
            .rstrip(b"=")
            .decode("ascii")
        )
        assert challenge == expected_challenge
    return cb.headers["location"]


def test_google_oauth_unconfigured_fallback(tmp_path: Path) -> None:
    app = create_app(
        session_store_dir=tmp_path / "sessions",
        google_oauth=GoogleOAuthConfig(client_id="", client_secret=""),
    )
    with TestClient(app) as client:
        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["enabled"] is False
        assert me.json()["user"] is None
        start = client.get("/api/auth/google/start", follow_redirects=False)
        assert start.status_code == 302
        assert "auth_error=not_configured" in start.headers["location"]
        assert client.get("/api/me/builds").status_code == 401
        privacy = client.get("/privacy")
        assert privacy.status_code == 200
        assert "Privacy Policy" in privacy.text
        assert "mailto:pobagent@gmail.com" in privacy.text
        terms = client.get("/terms")
        assert terms.status_code == 200
        assert "Terms of Service" in terms.text
        assert "mailto:pobagent@gmail.com" in terms.text


def test_google_oauth_login_cross_device_edit_logout_and_claim(tmp_path: Path) -> None:
    identities = {
        "code-alice": GoogleIdentity(
            sub="sub-alice",
            email="alice@example.com",
            name="Alice",
            avatar_url="https://example.com/alice.png",
        ),
        "code-bob": GoogleIdentity(
            sub="sub-bob",
            email="bob@example.com",
            name="Bob",
        ),
    }
    captured: dict[str, Any] = {}

    async def fake_exchange(
        code: str, code_verifier: str, redirect_uri: str, expected_nonce: str
    ) -> GoogleIdentity:
        captured["code_verifier"] = code_verifier
        captured["redirect_uri"] = redirect_uri
        captured["nonce"] = expected_nonce
        return identities[code]

    oauth_cfg = GoogleOAuthConfig(
        client_id="test-client-id",
        client_secret="test-client-secret",
        public_origin="https://pobagent.com",
    )

    def make_app():
        return create_app(
            session_store_dir=tmp_path / "sessions",
            session_store_limit=2,
            user_build_limit=2,
            engine_factory=lambda game: Engine(game=game, workers=1),
            google_oauth=oauth_cfg,
            google_exchange_fn=fake_exchange,
        )

    with TestClient(make_app()) as alice_pc1:
        # 1) 로그인 전 게스트로 빌드 생성
        guest_res = alice_pc1.post(
            "/api/sessions/new",
            json={
                "game": "poe1",
                "className": "Witch",
                "level": 70,
                "name": "Pre-Login",
            },
        )
        assert guest_res.status_code == 201
        assert guest_res.headers.get("x-pob-session-scope") == "guest"
        guest_sid = guest_res.json()["sessionId"]

        # 2) 오픈 리다이렉트 방어 확인 + Google 로그인 -> 게스트 빌드 자동 편입
        redirect_to = _do_google_login(
            alice_pc1,
            code="code-alice",
            next_path="//evil.example/phish",
            captured=captured,
        )
        assert redirect_to == "/"
        assert (
            captured["redirect_uri"] == "https://pobagent.com/api/auth/google/callback"
        )

        me = alice_pc1.get("/api/auth/me").json()
        assert me["enabled"] is True
        assert me["user"]["email"] == "alice@example.com"
        assert me["buildCount"] == 1
        assert me["buildLimit"] == 2

        # 닉네임 변경 API(CSRF 차단 + 정상 변경 + /api/auth/me 즉시 반영) 검증
        assert (
            alice_pc1.patch(
                "/api/auth/profile",
                json={"name": "Blocked"},
                headers={"Origin": "https://evil.example"},
            ).status_code
            == 403
        )
        prof = alice_pc1.patch("/api/auth/profile", json={"name": "엘리스PoE"})
        assert prof.status_code == 200, prof.text
        assert prof.json()["user"]["name"] == "엘리스PoE"
        assert alice_pc1.get("/api/auth/me").json()["user"]["name"] == "엘리스PoE"

        # 3) 로그인 상태에서 2번째 빌드 생성 -> 계정 귀속 + 3번째 빌드는 한도(2) 409 거부
        acct_res = alice_pc1.post(
            "/api/sessions/new",
            json={
                "game": "poe1",
                "className": "Witch",
                "level": 85,
                "name": "Alice Main",
            },
        )
        assert acct_res.status_code == 201
        assert acct_res.headers.get("x-pob-session-scope") == "account"
        acct_sid = acct_res.json()["sessionId"]

        over_limit = alice_pc1.post(
            "/api/sessions/new",
            json={"game": "poe1", "className": "Witch", "level": 90, "name": "Third"},
        )
        assert over_limit.status_code == 409
        assert over_limit.json()["code"] == "user_build_limit_reached"

        my_builds = alice_pc1.get("/api/me/builds").json()
        assert {b["sessionId"] for b in my_builds["builds"]} == {guest_sid, acct_sid}

        # 4) 다른 기기(브라우저 쿠키 pob_session_owner 없이 pob_user_session만 보유)에서 계속 수정 가능
        alice_auth_cookie = alice_pc1.cookies.get("pob_user_session")
        assert alice_auth_cookie

        with TestClient(make_app()) as alice_mobile:
            alice_mobile.cookies.set("pob_user_session", alice_auth_cookie, path="/api")
            view = alice_mobile.get(f"/api/sessions/{acct_sid}")
            assert view.status_code == 200
            assert view.headers.get("x-pob-session-access") == "owner"
            assert view.headers.get("x-pob-session-scope") == "account"

            edited = alice_mobile.patch(
                f"/api/sessions/{acct_sid}/character",
                json={"level": 92, "name": "Alice Mobile Edit"},
            )
            assert edited.status_code == 200
            assert edited.json()["summary"]["level"] == 92
            assert edited.json()["summary"]["name"] == "Alice Mobile Edit"

        # 5) 타 출처 CSRF 로그아웃 거부, 정상 출처 로그아웃 성공 후 기존 PC에서도 계정 빌드 수정 차단
        csrf_logout = alice_pc1.post(
            "/api/auth/logout", headers={"Origin": "https://evil.example"}
        )
        assert csrf_logout.status_code == 403

        ok_logout = alice_pc1.post("/api/auth/logout")
        assert ok_logout.status_code == 200
        assert alice_pc1.get("/api/auth/me").json()["user"] is None

        # 로그아웃 후에는 예전 pob_session_owner 쿠키가 남아 있어도 계정 빌드는 읽기 전용으로 보호된다
        after_logout = alice_pc1.patch(
            f"/api/sessions/{acct_sid}/character", json={"level": 1}
        )
        assert after_logout.status_code == 403
        assert after_logout.json()["code"] == "session_read_only"

    # 6) 다른 사용자 Bob은 Alice 빌드를 읽기만 가능하며 /fork 시 Bob 계정으로 저장 + 명시적 /claim 검증
    with TestClient(make_app()) as bob:
        _do_google_login(bob, code="code-bob", next_path=f"/b/{acct_sid}")
        read_alice = bob.get(f"/api/sessions/{acct_sid}")
        assert read_alice.status_code == 200
        assert read_alice.headers.get("x-pob-session-access") == "shared"
        assert bob.delete(f"/api/sessions/{acct_sid}").status_code == 403

        forked = bob.post(f"/api/sessions/{acct_sid}/fork")
        assert forked.status_code == 201
        assert forked.headers.get("x-pob-session-scope") == "account"
        bob_sid = forked.json()["sessionId"]
        assert [b["sessionId"] for b in bob.get("/api/me/builds").json()["builds"]] == [
            bob_sid
        ]

        # Bob이 삭제하면 내 빌드에서 즉시 제거
        assert bob.delete(f"/api/sessions/{bob_sid}").status_code == 200
        assert bob.get("/api/me/builds").json()["builds"] == []

    # 7) 명시적 /claim 검증 (로그아웃 상태에서 게스트 빌드 생성 -> 다른 경로로 로그인 후 이미 편입된 상태 포함)
    with TestClient(make_app()) as charlie:
        g = charlie.post(
            "/api/sessions/new",
            json={
                "game": "poe1",
                "className": "Witch",
                "level": 60,
                "name": "Guest Claim",
            },
        )
        g_sid = g.json()["sessionId"]
        # 게스트 쿠키를 잠시 떼고 로그인한 뒤 쿠키를 다시 제시해 /claim 엔드포인트 직접 검증
        guest_cookie = charlie.cookies.get("pob_session_owner")
        assert guest_cookie
        charlie.cookies.delete("pob_session_owner", path="/api")
        _do_google_login(charlie, code="code-bob")
        charlie.cookies.set("pob_session_owner", guest_cookie, path="/api")
        claimed = charlie.post(f"/api/sessions/{g_sid}/claim")
        assert claimed.status_code == 200, claimed.text
        assert claimed.json()["status"] == "claimed"
        assert claimed.headers.get("x-pob-session-scope") == "account"
