"""Device grants never expose web build IDs. Passive reads require explicit consent."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import secrets
import sqlite3
from threading import Barrier, Event
import time
from typing import Any

import pytest
from httpx import Response
from starlette.testclient import TestClient

from pob_ai.engine import Engine
from pob_ai.games import GameId
from pob_ai.web import create_app
from pob_ai.web.admin_analytics import AnalyticsStore
from pob_ai.web.auth_api import AUTH_COOKIE_NAME, GoogleOAuthConfig
from pob_ai.web.auth_store import AuthStore
from pob_ai.web.item_clipboard_normalizer import NORMALIZER_RELEASE
from pob_ai.web.overlay_store import OverlayError

pytestmark = pytest.mark.web
_ORIGIN = {"Origin": "http://testserver"}
_FOREIGN = {"Origin": "https://other.example"}
_PAIR = "/api/overlay/pairing"
_ME = "/api/overlay/me"
_COMPARE = "/api/overlay/compare-slots"
_TRADE = "/api/overlay/trade-normalize"
_TRADE_ITEM = {
    "game": "poe2",
    "raw": "아이템 종류: 반지\n희귀도: 희귀\n죽음의 매듭\n루비 반지\n--------\n생명력 최대치 +37",
}
_REVOKE = "/api/overlay/revoke"
_DEVICES = "/api/me/overlay-devices"
_ITEM = {"raw": "Rarity: RARE\nPrivate Band\nIron Ring\n+57 to maximum Life"}


def _client(directory: Path) -> TestClient:
    app = create_app(
        session_store_dir=directory,
        max_sessions=1,
        google_oauth=GoogleOAuthConfig(public_origin="https://pobagent.com"),
    )
    return TestClient(app)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with _client(tmp_path) as browser:
        yield browser


def _login(client: TestClient, directory: Path, name: str = "Alice") -> str:
    store = AuthStore(directory)
    user = store.upsert_google_user(
        google_sub=f"sub-{name}", email=f"{name}@example.com", display_name=name
    )
    client.cookies.set(
        AUTH_COOKIE_NAME, store.create_session(user.user_id), path="/api"
    )
    return user.user_id


def _new(client: TestClient, name: str = "Arc") -> str:
    created = client.post("/api/sessions/new", json={"game": "poe1", "name": name})
    assert created.status_code == 201, created.text
    return created.json()["sessionId"]


def _start(client: TestClient) -> dict[str, Any]:
    response = client.post(
        _PAIR + "/start", json={"deviceName": "Laptop", "appVersion": "1.0"}
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def _approve(client: TestClient, code: str, sid: str, *, passive: bool = False) -> None:
    body: dict[str, Any] = {"userCode": code, "sessionId": sid}
    if passive:
        body["passiveAccess"] = True
    response = client.post(_PAIR + "/approve", headers=_ORIGIN, json=body)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"
    assert "deviceToken" not in response.text


def _pair(client: TestClient, sid: str, *, passive: bool = False) -> dict[str, Any]:
    pair = _start(client)
    _approve(client, pair["userCode"], sid, passive=passive)
    response = client.post(_PAIR + "/token", json={"deviceCode": pair["deviceCode"]})
    assert response.status_code == 200
    return response.json()


def _bearer(grant: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {grant['deviceToken']}"}


def test_overlay_migration_preserves_device_and_web_oauth_state(tmp_path: Path) -> None:
    path = tmp_path / "users.sqlite3"
    token, unselected, state, cookie = (secrets.token_urlsafe(32) for _ in range(4))
    now = time.time()
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(
            """
            CREATE TABLE users (
                user_id TEXT PRIMARY KEY NOT NULL, google_sub TEXT UNIQUE NOT NULL,
                email TEXT NOT NULL, display_name TEXT NOT NULL, avatar_url TEXT,
                created_at REAL NOT NULL, last_login_at REAL NOT NULL
            );
            INSERT INTO users VALUES ('alice', 'sub-a', 'a@example.com', 'Alice', NULL, 1, 1);
            CREATE TABLE oauth_states (
                state_hash TEXT PRIMARY KEY NOT NULL, cookie_hash TEXT NOT NULL,
                code_verifier TEXT NOT NULL, nonce TEXT NOT NULL,
                next_path TEXT NOT NULL, expires_at REAL NOT NULL
            );
            CREATE TABLE overlay_devices (
                token_hash TEXT PRIMARY KEY NOT NULL, token_id TEXT UNIQUE NOT NULL,
                user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                device_name TEXT NOT NULL, session_id TEXT NOT NULL,
                created_at REAL NOT NULL, last_used_at REAL NOT NULL, expires_at REAL NOT NULL
            );
            CREATE INDEX idx_overlay_device_user ON overlay_devices(user_id, last_used_at DESC);
            """
        )
        db.execute(
            "INSERT INTO oauth_states VALUES (?, ?, 'verifier', 'nonce', '/builds', ?)",
            (
                sha256(state.encode()).hexdigest(),
                sha256(cookie.encode()).hexdigest(),
                now + 600,
            ),
        )
        db.execute(
            "INSERT INTO overlay_devices VALUES (?, 'existing', 'alice', 'Laptop', 'arc', ?, ?, ?)",
            (sha256(token.encode()).hexdigest(), now, now, now + 600),
        )

    store = AuthStore(tmp_path)
    device = store.overlay.authenticate(token, touch=False)
    assert (device.token_id, device.user.user_id, device.session_id) == (
        "existing",
        "alice",
        "arc",
    )
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            """
            INSERT INTO overlay_devices
                (token_hash, token_id, user_id, device_name, session_id, created_at, last_used_at, expires_at)
            VALUES (?, 'new', 'alice', 'Desktop', NULL, ?, ?, ?)
            """,
            (sha256(unselected.encode()).hexdigest(), now, now, now + 600),
        )

    reopened = AuthStore(tmp_path)
    assert reopened.overlay.authenticate(token, touch=False) == device
    assert reopened.overlay.authenticate(unselected).session_id is None
    saved = reopened.consume_oauth_state(state, cookie)
    assert saved is not None
    assert (saved.code_verifier, saved.nonce, saved.next_path) == (
        "verifier",
        "nonce",
        "/builds",
    )
    assert reopened.consume_oauth_state(state, cookie) is None
    assert reopened.delete_user("alice")
    with closing(sqlite3.connect(path)) as db:
        index = db.execute("PRAGMA index_info(idx_overlay_device_user)")
        assert [row[2] for row in index] == ["user_id", "last_used_at"]
        assert db.execute("SELECT count(*) FROM overlay_devices").fetchone() == (0,)


def test_guest_trade_normalization_is_native_and_size_limited(
    client: TestClient,
) -> None:
    for headers in (_ORIGIN, {"Sec-Fetch-Site": "same-origin"}):
        denied = client.post(_TRADE, headers=headers, json=_TRADE_ITEM)
        assert denied.status_code == 403
        assert denied.json()["code"] == "native_client_required"

    headers = {"Content-Type": "application/json"}
    payload = json.dumps(_TRADE_ITEM, ensure_ascii=False).encode().ljust(8192)
    response = client.post(_TRADE, headers=headers, content=payload)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers and "죽음의 매듭" not in response.text
    item = response.json()
    assert item["game"] == "poe2" and item["rarity"] == "rare"
    assert item["itemClassEn"] == "Rings" and item["nameEn"] is None
    assert item["baseTypeEn"] == "Ruby Ring"
    assert item["lines"] == [
        {
            "original": "생명력 최대치 +37",
            "english": "+37 to maximum Life",
            "templateEn": "+# to maximum Life",
            "scope": "explicit",
            "statId": None,
        }
    ]
    oversized = client.post(_TRADE, headers=headers, content=payload + b" ")
    assert oversized.status_code == 413
    assert oversized.headers["cache-control"] == "no-store"


def test_trade_normalization_rejects_bad_input(client: TestClient) -> None:
    for body in (
        {"raw": "missing game"},
        {"game": "poe1"},
        {**_TRADE_ITEM, "game": "poe3"},
        {**_TRADE_ITEM, "raw": " \n"},
        {**_TRADE_ITEM, "raw": ["invalid"]},
        {**_TRADE_ITEM, "sessionId": "extra"},
    ):
        assert client.post(_TRADE, json=body).status_code == 400
    malformed = client.post(
        _TRADE,
        headers={"Content-Type": "application/json"},
        content=b'{"game":"poe1","raw":"\\ud800"}',
    )
    assert malformed.status_code == 400
    unresolved = client.post(_TRADE, json={"game": "poe1", "raw": "private text"})
    assert (
        unresolved.status_code == 422 and unresolved.json()["code"] == "item_unresolved"
    )
    assert "private text" not in unresolved.text


def test_unresolved_trade_with_unofficial_header_logs_only_diagnostics(
    client: TestClient, tmp_path: Path
) -> None:
    private = "PRIVATE-CLIPBOARD-123"
    response = client.post(
        _TRADE,
        json={
            "game": "poe2",
            "raw": f"아이템 종류: 반지\n희귀도: 희귀\n{private}\n{private}\n--------\n힘 +7(5-10)",
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == "item_unresolved"
    records = AnalyticsStore(tmp_path).query_error_logs()["items"]
    assert len(records) == 1
    assert private not in response.text and private not in json.dumps(records)
    row = records[0]
    assert row["code"] == "item_unresolved" and row["statusCode"] == 422
    assert row["category"] == "item_error" and row["sessionId"] is None
    assert row["itemClipboard"] is None
    assert row["game"] == "poe2" and row["feature"] == "overlay_price_check"
    assert row["detail"] == {
        "reason": "base_unrecognized",
        "detectedLang": "ko",
        "copyMode": "advanced",
        "blockCategory": "unrecognized_base",
        "unresolvedCount": 1,
        "release": NORMALIZER_RELEASE,
    }


def test_unresolved_trade_with_official_header_logs_sanitized_item(
    client: TestClient, tmp_path: Path
) -> None:
    item = (
        "아이템 종류: 반지\n아이템 희귀도: 희귀\n죽음의 매듭\n미지의 반지\n"
        "--------\n힘 +7(5-10)"
    )
    raw = item + "\nUnique ID: abc1234\nNote: PRIVATE-NOTE"
    response = client.post(_TRADE, json={"game": "poe2", "raw": raw})
    assert response.status_code == 422
    assert response.json() == {
        "code": "item_unresolved",
        "error": "아이템을 식별할 수 없습니다",
    }
    (row,) = AnalyticsStore(tmp_path).query_error_logs()["items"]
    assert row["category"] == "item_error" and row["code"] == "item_unresolved"
    assert row["feature"] == "overlay_price_check" and row["sessionId"] is None
    assert row["itemClipboard"] == item
    assert row["detail"]["unresolvedLines"] == ["미지의 반지"]
    assert row["detail"]["unresolvedCount"] == 3
    assert "abc1234" not in str(row) and "PRIVATE-NOTE" not in str(row)


def test_trade_normalization_unavailable_dictionary(tmp_path: Path) -> None:
    game_dir = tmp_path / "db" / "poe2"
    game_dir.mkdir(parents=True)
    (game_dir / "manifest.json").write_text("{}", encoding="utf-8")
    app = create_app(
        session_store_dir=tmp_path / "sessions", db_bundle_dir=game_dir.parent
    )
    with TestClient(app) as client:
        result = client.post(_TRADE, json=_TRADE_ITEM)
        assert result.status_code == 503
        assert "죽음의 매듭" not in result.text and str(tmp_path) not in result.text


def test_trade_normalization_is_rate_limited_per_ip(client: TestClient) -> None:
    for _ in range(60):
        assert client.post(_TRADE, json=_TRADE_ITEM).status_code == 200
    limited = client.post(_TRADE, json=_TRADE_ITEM)
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
    assert limited.json()["code"] == "trade_normalize_rate_limited"
    assert client.post(_COMPARE, json=_ITEM).status_code == 401
    with TestClient(client.app, client=("192.0.2.2", 4321)) as other:
        assert other.post(_TRADE, json=_TRADE_ITEM).status_code == 200


def test_browser_requests_cannot_start_pairing(client: TestClient) -> None:
    for headers in (_ORIGIN, {"Sec-Fetch-Site": "same-origin"}):
        denied = client.post(_PAIR + "/start", headers=headers, json={})
        assert denied.status_code == 403


def test_pairing_start_is_rate_limited(client: TestClient) -> None:
    for _ in range(10):
        assert client.post(_PAIR + "/start", json={}).status_code == 200
    limited = client.post(_PAIR + "/start", json={})
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0


def test_polling_denial_and_expiration(client: TestClient, tmp_path: Path) -> None:
    pair = _start(client)
    assert pair["verificationUrl"] == "https://pobagent.com/overlay/pair"
    assert pair["expiresIn"] == 600 and pair["interval"] == 5
    poll = {"deviceCode": pair["deviceCode"]}
    pending = client.post(_PAIR + "/token", json=poll)
    assert pending.status_code == 202
    assert pending.json()["status"] == "authorization_pending"
    early = client.post(_PAIR + "/token", json=poll)
    assert early.status_code == 429 and early.json()["code"] == "slow_down"
    assert int(early.headers["retry-after"]) > pair["interval"]

    code = pair["userCode"]
    assert client.get(_PAIR + "/info", params={"code": code}).status_code == 401
    deny = {"userCode": code, "decision": "deny"}
    assert (
        client.post(_PAIR + "/approve", json=deny, headers=_ORIGIN).status_code == 401
    )
    _login(client, tmp_path)
    denied = client.post(_PAIR + "/approve", json=deny, headers=_ORIGIN)
    assert denied.status_code == 200 and denied.json()["status"] == "denied"
    refused = client.post(_PAIR + "/token", json=poll)
    assert refused.status_code == 400 and refused.json()["code"] == "access_denied"

    expired = _start(client)
    with closing(sqlite3.connect(tmp_path / "users.sqlite3")) as db, db:
        db.execute("UPDATE overlay_pairings SET expires_at = 0")
    invalid = client.get(_PAIR + "/info", params={"code": expired["userCode"]})
    assert invalid.status_code == 404
    result = client.post(_PAIR + "/token", json={"deviceCode": expired["deviceCode"]})
    assert result.status_code == 400 and result.json()["code"] == "expired_token"


def test_approval_checks_account_ownership_and_origin(
    client: TestClient, tmp_path: Path
) -> None:
    guest = _new(client, "Guest")
    _login(client, tmp_path, "Bob")
    foreign = _new(client, "Bob's build")
    alice = _login(client, tmp_path)
    own = _new(client)
    pair = _start(client)
    code = pair["userCode"]
    response = client.get(_PAIR + "/info", params={"code": code})
    assert response.status_code == 200
    assert pair["deviceCode"] not in response.text
    info = response.json()
    assert info["userCode"] == code and info["deviceName"] == "Laptop"
    assert info["scope"] == "overlay:compare"
    assert info["status"] == "pending" and info["expiresAt"] > 0
    assert info["user"]["id"] == alice
    assert [b["sessionId"] for b in info["builds"]] == [own]

    approve = {"userCode": code, "sessionId": own}
    for headers in ({}, _FOREIGN):
        refused = client.post(_PAIR + "/approve", json=approve, headers=headers)
        assert refused.status_code == 403
    # The guest owner cookie is still present when the account cookie is set.
    for sid in (guest, foreign):
        refused = client.post(
            _PAIR + "/approve", json={**approve, "sessionId": sid}, headers=_ORIGIN
        )
        assert refused.status_code == 403
    _approve(client, code, own)
    replay = client.post(_PAIR + "/approve", json=approve, headers=_ORIGIN)
    assert replay.status_code == 409


def test_one_atomic_exchange_across_app_instances(
    client: TestClient, tmp_path: Path
) -> None:
    _login(client, tmp_path)
    sid = _new(client)
    pair = _start(client)
    _approve(client, pair["userCode"], sid)
    with closing(sqlite3.connect(tmp_path / "users.sqlite3")) as db:
        (record,) = db.execute("SELECT * FROM overlay_pairings").fetchall()
        for secret in (pair["userCode"], pair["deviceCode"]):
            assert secret not in repr(record)
            assert sha256(secret.encode()).hexdigest() in record

    ready = Barrier(2)

    def exchange(app: TestClient) -> Response:
        ready.wait(timeout=5)
        return app.post(_PAIR + "/token", json={"deviceCode": pair["deviceCode"]})

    with _client(tmp_path) as peer, ThreadPoolExecutor(max_workers=2) as pool:
        first, second = sorted(
            pool.map(exchange, [client, peer]), key=lambda r: r.status_code
        )
    assert first.status_code == 200 and first.headers["cache-control"] == "no-store"
    assert second.status_code == 400 and second.json()["code"] == "expired_token"
    assert "deviceToken" not in second.text
    grant = first.json()
    assert grant["status"] == "approved" and grant["scope"] == "overlay:compare"
    assert grant["user"] == {"name": "Alice"} and sid not in first.text
    assert grant["build"]["sessionId"] and grant["expiresAt"] > 0
    with closing(sqlite3.connect(tmp_path / "users.sqlite3")) as db:
        (record,) = db.execute("SELECT * FROM overlay_devices").fetchall()
        assert grant["deviceToken"] not in repr(record)
        assert sha256(grant["deviceToken"].encode()).hexdigest() in record


def test_device_can_only_compare_its_selected_build(
    client: TestClient, tmp_path: Path
) -> None:
    _login(client, tmp_path)
    initial = _new(client, "Initial")
    target = _new(client, "Target")
    route = f"/api/sessions/{target}"
    edited = client.patch(route + "/character", json={"level": 62})
    revision = edited.json()["history"]["revision"]
    xml = client.get(route + "/export").json()["xml"]
    grant = _pair(client, initial)
    other = _pair(client, target)
    auth = _bearer(grant)
    assert client.get(_ME).status_code == 401
    assert client.post(_COMPARE, json=_ITEM).status_code == 401
    assert client.post(_REVOKE).status_code == 401
    assert client.get(_ME, headers={**auth, **_ORIGIN}).status_code == 403
    assert client.post("/api/auth/logout", headers=_ORIGIN).status_code == 200
    assert client.get(_DEVICES, headers=auth).status_code == 401
    assert (
        client.patch(route + "/character", json={"level": 63}, headers=auth).status_code
        == 403
    )
    response = client.get(_ME, headers=auth)
    assert response.status_code == 200
    assert initial not in response.text and target not in response.text
    me = response.json()
    assert me["tokenId"] == grant["tokenId"] and me["deviceName"] == "Laptop"
    assert me["expiresAt"] == grant["expiresAt"] and me["user"] == {"name": "Alice"}
    builds = {b["name"]: b["sessionId"] for b in me["builds"]}
    assert builds["Initial"] == grant["build"]["sessionId"] == me["build"]["sessionId"]
    for bad in (target, other["build"]["sessionId"]):
        denied = client.patch(_ME + "/build", headers=auth, json={"sessionId": bad})
        assert denied.status_code == 403
    selected = client.patch(
        _ME + "/build", headers=auth, json={"sessionId": builds["Target"]}
    )
    assert selected.status_code == 200 and target not in selected.text
    assert selected.json()["build"]["revision"] == revision
    current = client.get(_ME, headers=auth).json()["build"]
    assert current["sessionId"] == builds["Target"]

    for bad_option in ({"sessionId": initial}, {"noInputCache": False}):
        refused = client.post(_COMPARE, headers=auth, json={**_ITEM, **bad_option})
        assert refused.status_code == 400
    stale = client.post(
        _COMPARE, headers=auth, json={**_ITEM, "expectedRevision": revision - 1}
    )
    assert stale.status_code == 409 and stale.json()["code"] == "stale_revision"
    compared = client.post(
        _COMPARE,
        headers=auth,
        json={
            **_ITEM,
            "expectedRevision": revision,
            "maxSlots": 1,
            "noInputCache": True,
        },
    )
    assert compared.status_code == 200
    assert compared.headers["cache-control"] == "no-store"
    assert "rawText" not in compared.text and target not in compared.text
    assert compared.json()["revision"] == revision
    assert compared.json()["treeVersion"] == current["treeVersion"]
    (row,) = compared.json()["results"]
    assert row["slot"] == "Ring 1" and row["delta"]["life"] > 0
    assert client.get(route + "/export").json()["xml"] == xml


def _passive_actions(directory: Path) -> list[tuple[str, str]]:
    recent = AnalyticsStore(directory).overview()["desktopApp"]["recent"]
    return [
        (event["action"], event["game"])
        for event in recent
        if event["action"] in {"overlay_passive_guide", "overlay_build_export"}
    ]


def test_passive_guide_requires_consent_and_follows_selected_build(
    client: TestClient, tmp_path: Path
) -> None:
    _login(client, tmp_path)
    first = _new(client, "First")
    second = _new(client, "Second")
    guide = "/api/overlay/passive-guide"
    export = "/api/overlay/build-planner-export"
    old = _bearer(_pair(client, first))
    for url in (guide, export):
        assert client.get(url).status_code == 401
        blocked = client.get(url, headers=old)
        assert (
            blocked.status_code == 403
            and blocked.json()["code"] == "passive_consent_required"
        )
    pair = _start(client)
    approval = {"userCode": pair["userCode"], "sessionId": first}
    assert (
        client.post(
            _PAIR + "/approve",
            headers=_ORIGIN,
            json={**approval, "passiveAccess": "yes"},
        ).status_code
        == 400
    )
    _approve(client, pair["userCode"], first, passive=True)
    grant = client.post(
        _PAIR + "/token", json={"deviceCode": pair["deviceCode"]}
    ).json()
    assert "overlay:passive" in grant["scope"].split()
    auth = {**_bearer(grant), "User-Agent": "POB-AGENT-Desktop/0.3.1 (Overlay)"}
    for url in (guide, export):
        assert client.get(url, headers={**auth, **_ORIGIN}).status_code == 403
        assert (
            client.get(url, headers=auth, params={"sessionId": second}).status_code
            == 400
        )
    assert client.get(export, headers=auth).json()["code"] == "game_mismatch"
    for query in ("?lang=fr", "?lang=ko&lang=ja"):
        assert client.get(guide + query, headers=auth).status_code == 400
    handles = {
        b["name"]: b["sessionId"]
        for b in client.get(_ME, headers=auth).json()["builds"]
    }
    for name in ("First", "Second"):
        if name == "Second":
            assert (
                client.patch(
                    _ME + "/build", headers=auth, json={"sessionId": handles[name]}
                ).status_code
                == 200
            )
        result = client.get(guide + "?lang=en", headers=auth)
        assert result.status_code == 200, result.text
        assert result.headers["cache-control"] == "no-store"
        assert first not in result.text and second not in result.text
        body = result.json()
        assert body["game"] == "poe1" and body["buildName"] == name
        assert body["buildHandle"] == handles[name]
        assert body["totalAllocated"] == 0
        assert any(n["isStart"] for n in body["nodes"])
    assert client.head(guide, headers=auth).status_code == 200
    assert client.post(_REVOKE, headers=auth).status_code == 200
    assert client.get(guide, headers=auth).status_code == 401
    # 권한 거절, 잘못된 쿼리, 게임 불일치, HEAD는 사용 횟수에서 제외한다.
    assert _passive_actions(tmp_path) == [("overlay_passive_guide", "poe1")] * 2


def test_poe2_device_exports_only_the_selected_planner(
    client: TestClient, tmp_path: Path
) -> None:
    from pob_ai.engine import default_poe2_repo_root

    if not (default_poe2_repo_root() / "src" / "HeadlessWrapper.lua").is_file():
        pytest.skip("PoE 2 checkout is not installed")
    _login(client, tmp_path)
    res = client.post(
        "/api/sessions/new",
        json={"game": "poe2", "name": "Guide", "className": "Witch"},
    )
    assert res.status_code == 201, res.text
    sid = res.json()["sessionId"]
    auth = {
        **_bearer(_pair(client, sid, passive=True)),
        "User-Agent": "POB-AGENT-Desktop/0.3.1 (Overlay)",
    }
    export = "/api/overlay/build-planner-export"
    assert client.head(export, headers=auth).status_code == 200
    result = client.get(export, headers=auth)
    assert result.status_code == 200, result.text
    assert sid not in result.text and result.headers["cache-control"] == "no-store"
    value = result.json()
    assert value["buildName"] == "Guide" and value["game"] == "poe2"
    assert value["treeVersion"] == res.json()["summary"]["treeVersion"]
    passives = json.loads(value["json"])["passives"]
    assert isinstance(passives, list) and value["nodeCount"] == len(passives)
    assert value["warnings"] == [] and value["filename"].endswith(".build")
    web = client.get(f"/api/sessions/{sid}/export/build-planner").json()
    assert {**web, "game": "poe2"} == value
    assert _passive_actions(tmp_path) == [("overlay_build_export", "poe2")]


def test_device_management_and_revoke_are_scoped_to_account(
    client: TestClient, tmp_path: Path
) -> None:
    _login(client, tmp_path)
    sid = _new(client)
    a, b, c = (_pair(client, sid) for _ in range(3))
    listed = client.get(_DEVICES)
    devices = listed.json()["devices"]
    assert {d["tokenId"] for d in devices} == {g["tokenId"] for g in (a, b, c)}
    assert all(g["deviceToken"] not in listed.text for g in (a, b, c))
    for device in devices:
        assert device["deviceName"] == "Laptop" and device["sessionId"] == sid
        assert device["buildName"] == "Arc" and device["game"] == "poe1"
        assert device["createdAt"] < device["expiresAt"] and "lastUsedAt" in device
    single = f"{_DEVICES}/{a['tokenId']}"
    for path in (single, _DEVICES):
        for headers in ({}, _FOREIGN):
            assert client.delete(path, headers=headers).status_code == 403

    _login(client, tmp_path, "Bob")
    assert client.get(_DEVICES).json()["devices"] == []
    assert client.delete(single, headers=_ORIGIN).status_code == 404
    bob = _pair(client, _new(client))
    _login(client, tmp_path)
    assert client.delete(single, headers=_ORIGIN).json()["revoked"] is True
    assert client.get(_ME, headers=_bearer(a)).status_code == 401
    assert client.get(_ME, headers=_bearer(b)).status_code == 200
    pending = _start(client)
    _approve(client, pending["userCode"], sid)
    assert client.delete(_DEVICES, headers=_ORIGIN).json()["revoked"] is True
    assert client.get(_DEVICES).json()["devices"] == []
    exchange = client.post(_PAIR + "/token", json={"deviceCode": pending["deviceCode"]})
    assert exchange.status_code == 400 and exchange.json()["code"] == "expired_token"
    for grant in (b, c):
        assert client.get(_ME, headers=_bearer(grant)).status_code == 401
    assert client.get(_ME, headers=_bearer(bob)).status_code == 200
    assert client.post(_REVOKE, headers=_bearer(bob)).json()["revoked"] is True
    assert client.post(_COMPARE, headers=_bearer(bob), json=_ITEM).status_code == 401


@pytest.mark.parametrize("cause", ["expired", "suspended", "deleted"])
def test_device_access_is_revalidated(
    client: TestClient, tmp_path: Path, cause: str
) -> None:
    uid = _login(client, tmp_path)
    sid = _new(client)
    auth = _bearer(_pair(client, sid))
    assert client.get(_ME, headers=auth).status_code == 200
    if cause == "expired":
        with closing(sqlite3.connect(tmp_path / "users.sqlite3")) as db, db:
            db.execute("UPDATE overlay_devices SET expires_at = 0")
    elif cause == "suspended":
        AuthStore(tmp_path).admin_update_user(uid, status="suspended")
    else:
        # A second app deletes the build while the first still has a resident worker.
        with _client(tmp_path) as peer:
            _login(peer, tmp_path)
            assert peer.delete(f"/api/sessions/{sid}").status_code == 200
    assert client.get(_ME, headers=auth).status_code in (401, 403)
    assert client.post(_COMPARE, headers=auth, json=_ITEM).status_code in (401, 403)
    if cause == "deleted":
        (unlinked,) = client.get(_DEVICES).json()["devices"]
        assert unlinked["sessionId"] is None and unlinked["buildName"] is None
        assert client.post(_REVOKE, headers=auth).status_code == 200
        assert client.get(_DEVICES).json()["devices"] == []


@pytest.mark.parametrize("guide", [False, True], ids=["comparison", "passive-guide"])
def test_revoking_a_device_during_worker_start_blocks_read(
    tmp_path: Path, guide: bool
) -> None:
    with _client(tmp_path) as browser:
        _login(browser, tmp_path)
        auth = _bearer(_pair(browser, _new(browser), passive=guide))

    starting, resume = Event(), Event()

    def start(game: GameId) -> Engine:
        starting.set()
        assert resume.wait(timeout=5)
        return Engine(game=game, workers=1)

    app = create_app(session_store_dir=tmp_path, engine_factory=start)
    with TestClient(app) as desktop, ThreadPoolExecutor(max_workers=1) as pool:
        if guide:
            pending = pool.submit(
                desktop.get, "/api/overlay/passive-guide", headers=auth
            )
        else:
            pending = pool.submit(desktop.post, _COMPARE, headers=auth, json=_ITEM)
        try:
            assert starting.wait(timeout=5)
            assert desktop.post(_REVOKE, headers=auth).status_code == 200
        finally:
            resume.set()
        assert pending.result(timeout=15).status_code == 401


def test_desktop_migration_keeps_old_google_grants_overlay_only(tmp_path: Path) -> None:
    state, cookie, app_state, challenge, code = (
        secrets.token_urlsafe(32) for _ in range(5)
    )
    expires = time.time() + 60
    with closing(sqlite3.connect(tmp_path / "users.sqlite3")) as db, db:
        db.executescript(
            """
            CREATE TABLE users (
                user_id TEXT PRIMARY KEY NOT NULL, google_sub TEXT UNIQUE NOT NULL,
                email TEXT NOT NULL, display_name TEXT NOT NULL, avatar_url TEXT,
                created_at REAL NOT NULL, last_login_at REAL NOT NULL
            );
            INSERT INTO users VALUES ('alice', 'sub-a', 'a@example.com', 'Alice', NULL, 1, 1);
            CREATE TABLE oauth_states (
                state_hash TEXT PRIMARY KEY NOT NULL, cookie_hash TEXT NOT NULL,
                code_verifier TEXT NOT NULL, nonce TEXT NOT NULL, next_path TEXT NOT NULL,
                expires_at REAL NOT NULL, overlay_port INTEGER, overlay_client_state TEXT,
                overlay_code_challenge TEXT, overlay_device_name TEXT, overlay_app_version TEXT
            );
            CREATE TABLE overlay_auth_codes (
                code_hash TEXT PRIMARY KEY NOT NULL,
                user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                code_challenge TEXT NOT NULL, device_name TEXT NOT NULL, app_version TEXT,
                expires_at REAL NOT NULL
            );
            """
        )
        db.execute(
            """INSERT INTO oauth_states VALUES
               (?, ?, 'verifier', 'nonce', '/', ?, 54321, ?, ?, 'Laptop', '1.0')""",
            (
                sha256(state.encode()).hexdigest(),
                sha256(cookie.encode()).hexdigest(),
                expires,
                app_state,
                challenge,
            ),
        )
        db.execute(
            "INSERT INTO overlay_auth_codes VALUES (?, 'alice', ?, 'Laptop', '1.0', ?)",
            (sha256(code.encode()).hexdigest(), challenge, expires),
        )

    AuthStore(tmp_path)
    store = AuthStore(tmp_path)
    saved = store.consume_oauth_state(state, cookie)
    assert saved is not None and saved.overlay is not None
    assert saved.overlay.port == 54321 and saved.overlay.code_challenge == challenge
    assert saved.overlay.client_state == app_state
    assert saved.overlay.desktop_web is False
    with pytest.raises(OverlayError) as denied:
        store.overlay.exchange_desktop_code(code, challenge, lambda _: None)
    assert denied.value.code == "invalid_grant"
    token, device = store.overlay.exchange_auth_code(code, challenge, lambda _: None)
    assert device.user.user_id == "alice" and device.device_name == "Laptop"
    assert store.overlay.authenticate(token, touch=False) == device
