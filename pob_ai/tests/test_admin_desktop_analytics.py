"""Windows 데스크톱 앱 클라이언트 식별·관리자 집계·에러 로그 필터링 단위·통합 테스트."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from pob_ai.web.admin_analytics import AnalyticsStore
from pob_ai.web.admin_error_logs import (
    initialize_error_logs_schema,
    insert_error_log,
    query_error_log_counts_24h,
    query_error_logs,
)
from pob_ai.web.auth_store import AuthStore
from pob_ai.web.http_policy import (
    ClientLimits,
    UsageMetrics,
    is_bot_user_agent,
    parse_desktop_client,
    resolve_client_kind,
    resolve_desktop_client,
)


def _make_request(
    path: str = "/",
    *,
    headers: dict[str, str] | None = None,
) -> Request:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "method": "GET",
        "scheme": "https",
        "path": path,
        "query_string": b"",
        "headers": raw_headers,
        "client": ("203.0.113.10", 12345),
        "server": ("pobagent.com", 443),
    }
    return Request(scope)


def test_parse_desktop_client_and_non_bot_rules() -> None:
    # 1. 오버레이 Rust HTTP 클라이언트 UA
    assert parse_desktop_client("POB-AGENT-Desktop/0.1.0 (Overlay)") == (
        True,
        "overlay",
        "0.1.0",
    )
    assert is_bot_user_agent("POB-AGENT-Desktop/0.1.0 (Overlay)") is False

    # 2. 메인 WebView2 창 UA
    main_ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0 "
        "POB-AGENT-Desktop/0.2.3 (MainWindow)"
    )
    assert parse_desktop_client(main_ua) == (True, "app", "0.2.3")
    assert is_bot_user_agent(main_ua) is False

    # 3. 레거시 괄호 없는 데스크톱 UA도 오버레이로 하위 호환
    assert parse_desktop_client("POB-AGENT-Desktop/0.1.0") == (True, "overlay", "0.1.0")

    # 4. UA 누락 시 네이티브 전용 경로만 폴백 허용 (시스템 브라우저 승인 경로는 제외)
    assert parse_desktop_client("", path="/api/overlay/me") == (True, "overlay", None)
    assert parse_desktop_client("", path="/api/auth/desktop/exchange") == (
        True,
        "app",
        None,
    )
    assert parse_desktop_client("", path="/api/overlay/pairing/info") == (
        False,
        None,
        None,
    )
    assert parse_desktop_client("", path="/api/overlay/auth/start") == (
        False,
        None,
        None,
    )

    # 5. 브라우저 Origin/Sec-Fetch가 있는 요청에는 경로 폴백을 적용하지 않는다
    browser_req = _make_request(
        "/api/overlay/me",
        headers={
            "user-agent": "Mozilla/5.0 Chrome/131.0.0.0",
            "sec-fetch-mode": "cors",
        },
    )
    assert resolve_desktop_client(browser_req) == (False, None, None)
    assert resolve_client_kind(browser_req) == ("web", None)

    # 6. MainWindow WebView2는 Sec-Fetch가 있어도 UA로 desktop_app 판별
    main_req = _make_request(
        "/b/abc123",
        headers={"user-agent": main_ua, "sec-fetch-mode": "navigate"},
    )
    assert resolve_client_kind(main_req) == ("desktop_app", "0.2.3")

    # 7. 일반 모바일 브라우저 판별
    mobile_req = _make_request(
        "/",
        headers={"user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"},
    )
    assert resolve_client_kind(mobile_req) == ("mobile", None)


def test_legacy_sqlite_migration_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "analytics.sqlite3"
    now = 1_750_000_000.0
    day = int(now // 86400 * 86400)
    # 데스크톱 관련 열이 없던 구버전 스키마를 먼저 생성한다.
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE daily_keys (day INTEGER PRIMARY KEY, secret BLOB)")
        conn.execute(
            """CREATE TABLE events (
                   occurred_at REAL NOT NULL, day INTEGER NOT NULL, visitor BLOB,
                   mobile INTEGER NOT NULL, pageview INTEGER NOT NULL,
                   feature TEXT, game TEXT, error INTEGER,
                   hover_busy INTEGER NOT NULL DEFAULT 0,
                   busy INTEGER NOT NULL DEFAULT 0,
                   translate_busy INTEGER NOT NULL DEFAULT 0,
                   country TEXT
               )"""
        )
        conn.execute(
            """CREATE TABLE error_logs (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   occurred_at REAL NOT NULL,
                   level TEXT NOT NULL CHECK (level IN ('error', 'warn')),
                   category TEXT NOT NULL,
                   code TEXT,
                   status_code INTEGER,
                   method TEXT,
                   path TEXT,
                   game TEXT,
                   feature TEXT,
                   country TEXT,
                   mobile INTEGER NOT NULL DEFAULT 0,
                   session_id TEXT,
                   message TEXT NOT NULL,
                   detail_json TEXT
               )"""
        )
        conn.execute("INSERT INTO daily_keys (day, secret) VALUES (?, ?)", (day, b"k" * 32))
        conn.execute(
            """INSERT INTO events
                   (occurred_at, day, visitor, mobile, pageview, feature, game, error, country)
               VALUES (?, ?, ?, 0, 1, NULL, 'poe2', NULL, 'KR')""",
            (now - 60, day, b"legacy-web-visitor"),
        )
        conn.execute(
            """INSERT INTO error_logs
                   (occurred_at, level, category, code, status_code, method, path, mobile, message)
               VALUES (?, 'warn', 'client_error', 'legacy_err', 400, 'GET', '/api/legacy', 1, 'old mobile err')""",
            (now - 30, ),
        )

    store = AnalyticsStore(tmp_path)
    # 신규 데스크톱 이벤트와 에러를 추가하면 구버전 테이블이 자동 마이그레이션된다.
    store.record(
        peer="203.0.113.50",
        mobile=False,
        feature="overlay_price_check",
        game="poe2",
        country="KR",
        desktop=True,
        desktop_surface="overlay",
        desktop_version="0.1.0",
        now=now,
    )
    store.record_error_log(
        level="warn",
        category="item_error",
        code="item_unresolved",
        status_code=422,
        method="POST",
        path="/api/overlay/trade-normalize",
        game="poe2",
        country="KR",
        client_kind="desktop_overlay",
        app_version="0.1.0",
        message="아이템 식별 실패",
        now=now,
    )

    overview = store.overview(now=now)
    assert overview["desktopApp"]["uv24h"] == 1
    assert overview["desktopApp"]["events24h"] == 1
    assert overview["desktopApp"]["overlayEvents24h"] == 1
    assert overview["summary"]["desktopRatioPct"] == 50.0

    # 레거시 NULL client_kind 모바일 행은 client='mobile'에서 계속 조회되어야 한다.
    mobile_logs = store.query_error_logs(client="mobile", hours=24, now=now)
    assert mobile_logs["total"] == 1
    assert mobile_logs["items"][0]["clientKind"] == "mobile"
    assert mobile_logs["items"][0]["appVersion"] is None

    desktop_logs = store.query_error_logs(client="desktop", hours=24, now=now)
    assert desktop_logs["total"] == 1
    assert desktop_logs["items"][0]["clientKind"] == "desktop_overlay"
    assert desktop_logs["items"][0]["appVersion"] == "0.1.0"

    counts = store.error_log_counts_24h(now=now)
    assert counts["desktop24h"] == 1
    assert counts["total24h"] == 2


def test_desktop_app_overview_and_country_client_kind(tmp_path: Path) -> None:
    store = AnalyticsStore(tmp_path)
    now = 1_750_100_000.0

    # 시간순 기록: 먼저 2일 전 데스크톱 오버레이 사용자 C (v0.1.0)
    store.record(
        peer="198.51.100.3",
        mobile=False,
        feature="overlay_craft_upside",
        game="poe2",
        country="US",
        desktop=True,
        desktop_surface="overlay",
        desktop_version="0.1.0",
        now=now - 2 * 86400,
    )
    # 데스크톱 오버레이 사용자 A (v0.2.0)
    store.record(
        peer="198.51.100.1",
        mobile=False,
        feature="overlay_session",
        country="KR",
        desktop=True,
        desktop_surface="overlay",
        desktop_version="0.2.0",
        now=now - 120,
    )
    store.record(
        peer="198.51.100.1",
        mobile=False,
        feature="overlay_price_check",
        game="poe2",
        country="KR",
        desktop=True,
        desktop_surface="overlay",
        desktop_version="0.2.0",
        now=now - 60,
    )
    # 데스크톱 메인 창 사용자 B (v0.2.0)
    store.record(
        peer="198.51.100.2",
        mobile=False,
        pageview=True,
        game="poe2",
        country="JP",
        desktop=True,
        desktop_surface="app",
        desktop_version="0.2.0",
        now=now - 30,
    )
    # 일반 PC 웹 사용자 D + 모바일 웹 사용자 E
    store.record(
        peer="198.51.100.4",
        mobile=False,
        pageview=True,
        game="poe2",
        country="KR",
        now=now - 20,
    )
    store.record(
        peer="198.51.100.5",
        mobile=True,
        pageview=True,
        game="poe1",
        country="JP",
        now=now - 10,
    )

    ov = store.overview(now=now)
    da = ov["desktopApp"]
    assert da["activeVisitors5m"] == 2
    assert da["uv24h"] == 2
    assert da["uv7d"] == 3
    assert da["events24h"] == 3
    assert da["events7d"] == 4
    assert da["overlayEvents24h"] == 2
    assert da["mainWindowEvents24h"] == 1
    assert da["sharePct24h"] == 50.0
    assert ov["summary"]["desktopRatioPct"] == 50.0

    # 버전 집계 확인
    version_map = {row["version"]: row for row in da["versions"]}
    assert version_map["0.2.0"]["uv24h"] == 2
    assert version_map["0.2.0"]["events24h"] == 3
    assert version_map["0.1.0"]["uv24h"] == 0
    assert version_map["0.1.0"]["uv7d"] == 1

    # 최근 데스크톱 활동 목록 확인
    assert len(da["recent"]) == 4
    assert da["recent"][0]["surface"] == "app"
    assert da["recent"][0]["version"] == "0.2.0"
    assert da["recent"][0]["action"] == "pageview"
    assert da["recent"][1]["surface"] == "overlay"
    assert da["recent"][1]["action"] == "overlay_price_check"

    # 국가 최근 활동에 clientKind 정확히 포함
    country_recent = ov["countries"]["recent"]
    kinds = [row["clientKind"] for row in country_recent[:4]]
    assert kinds == ["mobile", "web", "desktop_app", "desktop_overlay"]

    # 신규 기능 목록이 features에 집계되는지 확인
    feat_map = {row["name"]: row for row in ov["features"]}
    assert feat_map["overlay_price_check"]["count24h"] == 1
    assert feat_map["overlay_session"]["count24h"] == 1
    assert feat_map["overlay_craft_upside"]["count7d"] == 1


def test_overlay_store_device_activity_stats(tmp_path: Path) -> None:
    auth_store = AuthStore(tmp_path / "auth.sqlite3")
    now = time.time()

    user_active = auth_store.upsert_google_user(
        google_sub="sub-active",
        email="active@example.com",
        display_name="ActiveUser",
        avatar_url=None,
    )
    user_suspended = auth_store.upsert_google_user(
        google_sub="sub-suspended",
        email="suspended@example.com",
        display_name="SuspendedUser",
        avatar_url=None,
    )
    auth_store.admin_update_user(user_suspended.user_id, status="suspended")

    with auth_store._write() as db:
        # 24h 이내 활성 기기 1대
        db.execute(
            """INSERT INTO overlay_devices
                   (token_hash, token_id, user_id, device_name, session_id, created_at, last_used_at, expires_at)
               VALUES ('h1', 't1', ?, 'PC-1', NULL, ?, ?, ?)""",
            (user_active.user_id, now - 7200, now - 600, now + 86400),
        )
        # 3일 전 활성 기기 1대 (7d 포함, 24h 제외)
        db.execute(
            """INSERT INTO overlay_devices
                   (token_hash, token_id, user_id, device_name, session_id, created_at, last_used_at, expires_at)
               VALUES ('h2', 't2', ?, 'PC-2', NULL, ?, ?, ?)""",
            (user_active.user_id, now - 5 * 86400, now - 3 * 86400, now + 86400),
        )
        # 만료된 기기 1대 (집계 제외)
        db.execute(
            """INSERT INTO overlay_devices
                   (token_hash, token_id, user_id, device_name, session_id, created_at, last_used_at, expires_at)
               VALUES ('h3', 't3', ?, 'PC-Expired', NULL, ?, ?, ?)""",
            (user_active.user_id, now - 10 * 86400, now - 100, now - 10),
        )
        # 정지된 사용자 기기 1대 (집계 제외)
        db.execute(
            """INSERT INTO overlay_devices
                   (token_hash, token_id, user_id, device_name, session_id, created_at, last_used_at, expires_at)
               VALUES ('h4', 't4', ?, 'PC-Suspended', NULL, ?, ?, ?)""",
            (user_suspended.user_id, now - 1000, now - 100, now + 86400),
        )

    stats = auth_store.overlay.device_activity_stats(now=now)
    assert stats == {
        "pairedDevicesTotal": 2,
        "pairedDevicesActive24h": 1,
        "pairedDevicesActive7d": 2,
    }


def test_usage_metrics_middleware_tracks_desktop_requests_and_errors(
    tmp_path: Path,
) -> None:
    store = AnalyticsStore(tmp_path)
    limits = ClientLimits(public_mode=False, trusted_proxies=())

    async def ok_overlay(request: Request) -> JSONResponse:
        request.state.usage_event = ("overlay_price_check", "poe2")
        return JSONResponse({"ok": True})

    async def ok_main_page(request: Request) -> JSONResponse:
        request.state.pageview = True
        return JSONResponse({"page": "home"})

    async def fail_overlay(request: Request) -> JSONResponse:
        request.state.error_log = {
            "category": "item_error",
            "code": "item_unresolved",
            "message": "오버레이 아이템 해석 실패",
        }
        return JSONResponse({"error": "bad"}, status_code=422)

    app = Starlette(
        routes=[
            Route("/api/overlay/trade-normalize", ok_overlay, methods=["POST"]),
            Route("/", ok_main_page, methods=["GET"]),
            Route("/api/overlay/fail", fail_overlay, methods=["POST"]),
        ]
    )
    wrapped = UsageMetrics(app, store, limits)

    with TestClient(wrapped) as client:
        r1 = client.post(
            "/api/overlay/trade-normalize",
            headers={"User-Agent": "POB-AGENT-Desktop/0.3.1 (Overlay)"},
        )
        assert r1.status_code == 200

        r2 = client.get(
            "/",
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "POB-AGENT-Desktop/0.3.1 (MainWindow)"
                )
            },
        )
        assert r2.status_code == 200

        r3 = client.post(
            "/api/overlay/fail",
            headers={"User-Agent": "POB-AGENT-Desktop/0.3.1 (Overlay)"},
        )
        assert r3.status_code == 422

    ov = store.overview()
    assert ov["desktopApp"]["overlayEvents24h"] == 1
    assert ov["desktopApp"]["mainWindowEvents24h"] == 1
    assert ov["desktopApp"]["versions"][0]["version"] == "0.3.1"

    err_desktop = store.query_error_logs(client="desktop", hours=24)
    assert err_desktop["total"] == 1
    assert err_desktop["items"][0]["clientKind"] == "desktop_overlay"
    assert err_desktop["items"][0]["appVersion"] == "0.3.1"
    assert err_desktop["items"][0]["code"] == "item_unresolved"

    err_web = store.query_error_logs(client="web", hours=24)
    assert err_web["total"] == 0


def test_query_error_logs_rejects_invalid_client_filter(tmp_path: Path) -> None:
    db_path = tmp_path / "err.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.row_factory = sqlite3.Row
        initialize_error_logs_schema(db)
        insert_error_log(
            db,
            stamp=1_750_000_000.0,
            level="error",
            category="server_error",
            client_kind="desktop_app",
            app_version="0.1.0",
            message="desktop crash",
        )
        counts = query_error_log_counts_24h(db, 1_750_000_100.0)
        assert counts["desktop24h"] == 1
        with pytest.raises(ValueError, match="클라이언트 필터"):
            query_error_logs(db, 1_750_000_100.0, client="invalid_client")
