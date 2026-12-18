"""The operator boundary, HTTP usage counters, and public build edits."""

from contextlib import ExitStack, closing
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from threading import Event
from urllib.parse import parse_qs, urlparse

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, encode_build, worker_status
from pob_ai.web import create_app
from pob_ai.web import http_policy
from pob_ai.web.auth_api import AUTH_COOKIE_NAME, GoogleIdentity, GoogleOAuthConfig
from pob_ai.web.auth_store import AuthStore
from pob_ai.web.i18n_bundle import DEFAULT_BUNDLE_DIR


ADMIN = "/api/admin"
ORIGIN = "https://testserver"
PAGEVIEW = "/api/metrics/pageview"
PAGEVIEW_HEADERS = {"Origin": ORIGIN, "X-PoB-Pageview": "1"}
DB_VIEWS = "/api/db/poe2/views"
FETCH_ONLY_ITEM = "fetch-only-item-marker"
OWNER_EMAIL = "parkjack185@gmail.com"


@pytest.fixture(autouse=True)
def _clean_webhook_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("POB_FEEDBACK_WEBHOOK_URL", raising=False)


def _grant_account_cookie(
    client: TestClient,
    session_dir: Path,
    *,
    email: str = OWNER_EMAIL,
    google_sub: str = "sub-owner-admin",
    name: str = "OwnerAdmin",
) -> str:
    store = AuthStore(session_dir)
    user = store.upsert_google_user(
        google_sub=google_sub,
        email=email,
        display_name=name,
    )
    tok = store.create_session(user.user_id)
    client.cookies.set(AUTH_COOKIE_NAME, tok)
    return tok


def _oauth_login(client: TestClient, *, code: str, next_path: str = "/admin") -> str:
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


@pytest.fixture
def view_bundle(tmp_path: Path) -> Path:
    bundle = tmp_path / "db"
    game_dir = bundle / "poe2"
    game_dir.mkdir(parents=True)
    artifacts = {
        "index": (
            "index.json.gz",
            {
                "schemaVersion": 1,
                "game": "poe2",
                "items": [{"id": FETCH_ONLY_ITEM, "name": "Fetch Only"}],
                "gems": [
                    {"id": "spark", "name": "Spark", "nameKo": "전기불꽃"},
                ],
                "socketables": [],
            },
        ),
        "items": ("items.json.gz", {FETCH_ONLY_ITEM: {"id": FETCH_ONLY_ITEM}}),
        "treeLayout": (
            "tree-layout.json.gz",
            {
                "game": "poe2",
                "treeVersion": "1_0",
                "characterClasses": {
                    "classes": [
                        {
                            "name": "Witch",
                            "ascendancies": [
                                {"name": "Blood Mage", "internalName": "Blood Mage"}
                            ],
                        }
                    ],
                    "secondaryAscendancies": [],
                },
                "nodes": [{"id": 45202, "name": "Ancestral Bond"}],
            },
        ),
        "diffNamesKo": (
            "diff-names-ko.json.gz",
            {
                "game": "poe2",
                "categories": {"passives": {"Ancestral Bond": "선대의 유대"}},
            },
        ),
    }
    files = {}
    for key, (filename, value) in artifacts.items():
        raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
        (game_dir / filename).write_bytes(gzip.compress(raw, mtime=0))
        files[key] = {
            "file": filename,
            "bytes": len(raw),
            "sha256": sha256(raw).hexdigest(),
        }
    (game_dir / "manifest.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "game": "poe2",
                "treeVersion": "1_0",
                "files": files,
                "history": {
                    "snapshots": [
                        {"snapshotId": "poe2-0_4"},
                        {"snapshotId": "poe2-0_5"},
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    return bundle


def test_spa_pageviews_require_a_beacon_and_separate_bots(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("PoB", encoding="utf-8")
    proxy = "192.0.2.20"
    app = create_app(
        ui_dist_dir=tmp_path,
        session_store_dir=tmp_path,
        db_bundle_dir=tmp_path / "empty",
        public_mode=True,
        trusted_proxies=(proxy,),
    )
    chrome = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36"
    browser = {
        "User-Agent": chrome,
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9",
        "Sec-Fetch-Dest": "document",
        "CF-IPCountry": "KR",
    }
    with TestClient(app, base_url=ORIGIN, client=(proxy, 50000)) as client:
        _grant_account_cookie(client, tmp_path)
        assert client.get("/", headers=browser).status_code == 200
        assert (
            client.get("/", headers={"User-Agent": chrome + " Mobile"}).status_code
            == 200
        )
        # Missing language, missing HTML, non-document, or known bot (even if both match).
        for path, headers in (
            ("/db", {"User-Agent": chrome, "Accept": "text/html"}),
            ("/guides", {**browser, "User-Agent": "Firefox/132.0", "Accept": "*/*"}),
            (
                "/download",
                {**browser, "User-Agent": "Edg/131.0", "Sec-Fetch-Dest": "empty"},
            ),
            ("/overlay/pair", {"User-Agent": chrome + " Googlebot/2.1"}),
        ):
            assert client.get(path, headers=headers).status_code == 200
        assert client.head("/", headers={"User-Agent": "Googlebot"}).status_code == 200
        assert (
            client.get("/admin", headers={"User-Agent": "Googlebot"}).status_code == 200
        )
        overview = client.get(ADMIN + "/overview").raise_for_status().json()
        assert overview["bots"]["pageviews24h"] == 4
        assert overview["summary"]["uv24h"] == overview["summary"]["pv24h"] == 0
        assert overview["realtime"]["activeVisitors5m"] == 0
        assert overview["countries"]["ranking"] == []

        headers = {
            **PAGEVIEW_HEADERS,
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-Dest": "empty",
            "CF-IPCountry": "US",
        }
        for ua in ("curl_cffi/0.13", chrome):
            response = client.post(
                PAGEVIEW, json={"page": "home"}, headers={**headers, "User-Agent": ua}
            )
            assert response.status_code == 204 and not response.content
            assert response.headers["cache-control"] == "no-store"
        overview = client.get(ADMIN + "/overview").raise_for_status().json()
        assert overview["bots"]["hits24h"] == overview["bots"]["pageviews24h"] == 5
        assert overview["summary"]["uv24h"] == overview["summary"]["pv24h"] == 1
        assert overview["realtime"]["activeVisitors5m"] == 1
        assert [row["code"] for row in overview["countries"]["ranking"]] == ["US"]


def test_pageview_device_attribution_and_privacy_through_proxy(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("PoB", encoding="utf-8")
    proxy = "192.0.2.20"
    peer = "198.51.100.238"
    app = create_app(
        ui_dist_dir=tmp_path, session_store_dir=tmp_path, trusted_proxies=(proxy,)
    )
    headers = {
        **PAGEVIEW_HEADERS,
        "X-Forwarded-Proto": "https",
        "X-Forwarded-For": peer,
        "CF-IPCountry": "JP",
        "User-Agent": "Mozilla/5.0 Chrome/131.0 unique-pageview-agent",
        "Referer": ORIGIN + "/b/unique-pageview-build",
        "Cookie": "probe=unique-pageview-cookie",
    }
    with TestClient(app, client=(proxy, 50000)) as client:
        # A trusted proxy alone does not turn on public-mode HTML heuristics.
        assert (
            client.get("/b/unique-pageview-build", headers=headers).status_code == 200
        )
        for page in ("build", "db", "guides", "download", "overlay_pair"):
            response = client.post(PAGEVIEW, json={"page": page}, headers=headers)
            assert response.status_code == 204
        desktop = {
            **headers,
            "User-Agent": "POB-AGENT-Desktop/1.2.3 (MainWindow) Mobile",
            "Content-Type": "application/json; charset=UTF-8",
        }
        response = client.post(
            PAGEVIEW, content=b'{"page":"home"}'.ljust(256), headers=desktop
        )
        assert response.status_code == 204
        _grant_account_cookie(client, tmp_path)
        overview = client.get(ADMIN + "/overview").raise_for_status().json()
        assert overview["bots"]["hits24h"] == 0
        assert overview["summary"]["pv24h"] == 6
        assert overview["summary"]["mobileRatioPct"] == 0
        assert overview["countries"]["recent"][0]["clientKind"] == "desktop_app"
        assert overview["desktopApp"]["recent"][0]["version"] == "1.2.3"
    for path in tmp_path.glob("analytics.sqlite3*"):
        persisted = path.read_bytes()
        assert peer.encode() not in persisted and b"unique-pageview-" not in persisted


def test_pageview_origin_headers_and_strict_body(tmp_path: Path) -> None:
    app = create_app(session_store_dir=tmp_path, public_mode=True)
    with TestClient(app, base_url=ORIGIN) as client:
        for headers in (
            {"X-PoB-Pageview": "1"},
            {"Origin": ORIGIN},
            {**PAGEVIEW_HEADERS, "Origin": "https://other.example"},
            {**PAGEVIEW_HEADERS, "Origin": "http://testserver"},
            {**PAGEVIEW_HEADERS, "X-PoB-Pageview": "0"},
            {**PAGEVIEW_HEADERS, "Sec-Fetch-Site": "same-site"},
            {**PAGEVIEW_HEADERS, "Sec-Fetch-Site": "none"},
            [*PAGEVIEW_HEADERS.items(), ("Origin", ORIGIN)],
        ):
            assert (
                client.post(
                    PAGEVIEW, json={"page": "home"}, headers=headers
                ).status_code
                == 403
            )
        body = b'{"page":"home"}'
        assert (
            client.post(PAGEVIEW, content=body, headers=PAGEVIEW_HEADERS).status_code
            == 415
        )
        json_headers = {**PAGEVIEW_HEADERS, "Content-Type": "application/json"}
        for invalid in (
            b"{",
            b"[]",
            b"{}",
            b'{"page": ["home"]}',
            b'{"page": "admin"}',
            b'{"page": "home", "page": "db"}',
            b'{"page": "/b/unique-pageview-id"}',
            b'{"page": "build", "id": "unique-pageview-id"}',
            b'{"page": "db", "url": "https://example.com/unique-pageview-url"}',
        ):
            assert (
                client.post(PAGEVIEW, content=invalid, headers=json_headers).status_code
                == 400
            )
        oversized = body.ljust(257)
        for content in (oversized, iter((oversized[:200], oversized[200:]))):
            assert (
                client.post(PAGEVIEW, content=content, headers=json_headers).status_code
                == 413
            )
        _grant_account_cookie(client, tmp_path)
        overview = client.get(ADMIN + "/overview").raise_for_status().json()
        assert overview["summary"]["pv24h"] == overview["bots"]["hits24h"] == 0
    for path in tmp_path.glob("analytics.sqlite3*"):
        assert b"unique-pageview-" not in path.read_bytes()


def test_engagement_is_anonymous_bounded_and_independent_of_pv(tmp_path: Path) -> None:
    app = create_app(session_store_dir=tmp_path, public_mode=True)
    url = "/api/metrics/engagement"
    headers = {"Origin": ORIGIN, "X-PoB-Engagement": "1"}
    batch = {"items": {"views": 3, "activeMs": 2000}}
    with TestClient(app, base_url=ORIGIN) as client:
        for bad in (PAGEVIEW_HEADERS, {**headers, "Origin": "https://other.example"}):
            assert client.post(url, json=batch, headers=bad).status_code == 403
        for invalid in (
            {},
            {"unknown": batch["items"]},
            {"items": {"views": True, "activeMs": 0}},
            {"items": {"views": 1, "activeMs": -1}},
            {"items": {"views": 121, "activeMs": 0}},
            {"site": {"views": 1, "activeMs": 0}},
            {**batch, "tree": {"views": 1, "activeMs": 59000}},
            {**batch, "sessionId": "sensitive-workspace-id"},
        ):
            assert client.post(url, json=invalid, headers=headers).status_code == 400
        assert (
            client.post(
                url, json=batch, headers={**headers, "User-Agent": "Googlebot/2.1"}
            ).status_code
            == 204
        )
        assert client.post(url, json=batch, headers=headers).status_code == 204
        _grant_account_cookie(client, tmp_path)
        overview = client.get(ADMIN + "/overview").raise_for_status().json()
        assert overview["summary"]["pv24h"] == overview["summary"]["uv24h"] == 0
        assert overview["engagement"]["activeMs24h"] == 2000
        items = next(
            t for t in overview["engagement"]["tabs"] if t["screen"] == "items"
        )
        assert items["views24h"] == 3 and items["uv24h"] == 1
    for path in tmp_path.glob("analytics.sqlite3*"):
        assert b"sensitive-workspace-id" not in path.read_bytes()


def test_pageview_limit_is_per_peer_and_excluded_from_operational_metrics(
    tmp_path: Path,
) -> None:
    proxy = "192.0.2.20"
    app = create_app(session_store_dir=tmp_path, trusted_proxies=(proxy,))
    with TestClient(app, base_url=ORIGIN, client=(proxy, 50000)) as client:
        payload = {"page": "home"}
        for _ in range(60):
            assert (
                client.post(
                    PAGEVIEW, json=payload, headers=PAGEVIEW_HEADERS
                ).status_code
                == 204
            )
        limited = client.post(PAGEVIEW, json=payload, headers=PAGEVIEW_HEADERS)
        assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
        other = {**PAGEVIEW_HEADERS, "X-Forwarded-For": "192.0.2.21"}
        assert client.post(PAGEVIEW, json=payload, headers=other).status_code == 204
        _grant_account_cookie(client, tmp_path)
        summary = client.get(ADMIN + "/overview").raise_for_status().json()["summary"]
        assert summary["rateLimit429_24h"] == 0
        assert summary["uv24h"] == 2 and summary["pv24h"] == 61


def test_db_views_validate_public_targets(tmp_path: Path, view_bundle: Path) -> None:
    proxy = "192.0.2.20"
    app = create_app(
        session_store_dir=tmp_path,
        db_bundle_dir=view_bundle,
        i18n_bundle_dir=DEFAULT_BUNDLE_DIR,
        trusted_proxies=(proxy,),
    )
    headers = {"Origin": ORIGIN, "X-Forwarded-Proto": "https"}
    with TestClient(app, base_url="http://testserver", client=(proxy, 50000)) as client:
        for path, payload in (
            ("/api/db/poe1/views", {"section": "items", "event": "list"}),
            (DB_VIEWS, {"section": "gems", "event": "detail"}),
            (DB_VIEWS, {"section": "gems", "event": "detail", "id": "spark"}),
            (DB_VIEWS, {"section": "classes", "event": "list"}),
            (DB_VIEWS, {"section": "classes", "event": "detail", "id": "blood-mage"}),
            (DB_VIEWS, {"section": "passives", "event": "detail", "id": "1_0:45202"}),
            (DB_VIEWS, {"section": "passives", "event": "detail", "id": "45202"}),
            (
                DB_VIEWS,
                {"section": "history", "event": "detail", "id": "poe2-0_4..poe2-0_5"},
            ),
        ):
            view = client.post(path, json=payload, headers=headers)
            assert view.status_code == 204, payload
            assert view.headers["cache-control"] == "no-store"
            assert not view.content

        for payload in (
            {"section": "monsters", "event": "list"},
            {"section": "items", "event": "hover"},
            {"section": "items", "event": "list", "url": "ignored"},
            {"section": "gems", "event": "list", "id": "spark"},
            {"section": "gems", "event": "detail", "id": None},
            {"section": "items", "event": "detail", "id": "spark"},
            {"section": "classes", "event": "detail", "id": "Blood Mage"},
            {"section": "classes", "event": "detail", "id": "unknown-class"},
            {"section": "passives", "event": "detail", "id": "0_5:45202"},
            {"section": "history", "event": "detail", "id": "poe2-0_4..poe2-0_6"},
        ):
            response = client.post(DB_VIEWS, json=payload)
            assert response.status_code == 400, payload
        assert (
            client.post(
                "/api/db/poe3/views", json={"section": "items", "event": "list"}
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/db/poe1/views",
                json={"section": "gems", "event": "detail", "id": "spark"},
            ).status_code
            == 400
        )
        _grant_account_cookie(client, tmp_path)
        usage = client.get(ADMIN + "/overview").json()["dbUsage"]
        summary = usage["summary"]
        assert summary["list24h"] == 2 and summary["detail24h"] == 6
        assert summary["poe1Views24h"] == 1 and summary["poe2Views24h"] == 7
        classes = next(s for s in usage["sections"] if s["section"] == "classes")
        assert classes["list24h"] == classes["detail24h"] == 1
        top_class = next(i for i in usage["topItems"] if i["section"] == "classes")
        assert top_class["id"] == "blood-mage"
        assert top_class["name"] == "Blood Mage"
        assert top_class["nameKo"] == "블러드 메이지"


def test_bot_db_views_beacon_excluded_and_counted_separately(
    tmp_path: Path, view_bundle: Path
) -> None:
    app = create_app(
        session_store_dir=tmp_path, db_bundle_dir=view_bundle, public_mode=True
    )
    bot_ua = (
        "Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36 "
        "(compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
    )
    human_ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    with TestClient(app, base_url=ORIGIN) as client:
        assert (
            client.post(
                DB_VIEWS,
                json={"section": "gems", "event": "detail", "id": "spark"},
                headers={"Origin": ORIGIN, "User-Agent": bot_ua},
            ).status_code
            == 204
        )
        assert (
            client.post(
                DB_VIEWS,
                json={"section": "gems", "event": "detail", "id": "spark"},
                headers={"Origin": ORIGIN, "User-Agent": human_ua},
            ).status_code
            == 204
        )
        _grant_account_cookie(client, tmp_path)
        overview = client.get(ADMIN + "/overview").raise_for_status().json()
        assert overview["dbUsage"]["summary"]["views24h"] == 1
        assert overview["dbUsage"]["summary"]["uv24h"] == 1
        assert len(overview["dbUsage"]["topItems"]) == 1
        assert overview["bots"]["dbViews24h"] == 1
        assert overview["bots"]["hits24h"] == 1


def test_db_view_body_and_origin_boundary(tmp_path: Path) -> None:
    app = create_app(session_store_dir=tmp_path, db_bundle_dir=tmp_path / "empty")
    with TestClient(app, base_url=ORIGIN) as client:
        payload = {"section": "history", "event": "list"}
        for headers in (
            {"Origin": "https://other.example"},
            {"Origin": "http://testserver"},
            {"Sec-Fetch-Site": "cross-site"},
            {"Origin": ORIGIN, "Sec-Fetch-Site": "same-site"},
        ):
            assert (
                client.post(DB_VIEWS, json=payload, headers=headers).status_code == 403
            )
        assert client.post(DB_VIEWS, content=b"{}").status_code == 415
        json_headers = {"Content-Type": "application/json"}
        assert (
            client.post(DB_VIEWS, content=b"{", headers=json_headers).status_code == 400
        )
        oversized = b" " * 512 + b"{}"
        for content in (oversized, iter((oversized[:300], oversized[300:]))):
            response = client.post(DB_VIEWS, content=content, headers=json_headers)
            assert response.status_code == 413


def test_db_view_rejection_does_not_increment_operational_rate_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(http_policy, "monotonic", lambda: 100.0)
    app = create_app(session_store_dir=tmp_path, db_bundle_dir=tmp_path / "empty")
    with TestClient(app, base_url=ORIGIN) as client:
        payload = {"section": "history", "event": "list"}
        for _ in range(120):
            assert client.post(DB_VIEWS, json=payload).status_code == 204
        limited = client.post(DB_VIEWS, json=payload)
        assert limited.status_code == 429 and limited.headers["retry-after"] == "60"

        _grant_account_cookie(client, tmp_path)
        overview = client.get(ADMIN + "/overview").json()
        assert overview["summary"]["rateLimit429_24h"] == 0
        assert overview["dbUsage"]["summary"]["list24h"] == 120


def test_db_analytics_fetch_codes_labels_and_privacy(
    tmp_path: Path, view_bundle: Path
) -> None:
    def forbidden_worker(game: str) -> Engine:
        raise AssertionError(f"정적 DB 조회에 엔진을 호출했습니다: {game}")

    app = create_app(
        session_store_dir=tmp_path,
        db_bundle_dir=view_bundle,
        engine_factory=forbidden_worker,
        public_mode=True,
    )
    index_url = "/api/db/poe2/index?probe=unique-db-query-marker"
    peer = "198.51.100.238"
    metadata = {
        "User-Agent": "Mobile unique-db-user-agent-marker",
        "Referer": ORIGIN + "/db/poe2/gems?ref=unique-db-referer-marker",
        "Cookie": "probe=unique-db-cookie-marker",
    }
    with TestClient(app, base_url=ORIGIN, client=(peer, 50000)) as client:
        assert client.get(ADMIN + "/overview").status_code == 401
        _grant_account_cookie(client, tmp_path)
        empty_usage = (
            client.get(ADMIN + "/overview").raise_for_status().json()["dbUsage"]
        )
        assert empty_usage["firstObservedAt"] is None

        # 읽기 트랜잭션을 유지해 조회가 기록된 WAL도 함께 검사한다.
        db_path = tmp_path / "analytics.sqlite3"
        with closing(sqlite3.connect(db_path)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT COUNT(*) FROM events").fetchone()
            for payload in (
                {"section": "gems", "event": "list"},
                {"section": "gems", "event": "detail", "id": "spark"},
                {"section": "passives", "event": "detail", "id": "1_0:45202"},
            ):
                assert (
                    client.post(DB_VIEWS, json=payload, headers=metadata).status_code
                    == 204
                )
            index = client.get(index_url, headers=metadata)
            assert index.status_code == 200
            assert "max-age=300" in index.headers["cache-control"]
            cached = client.get(
                index_url, headers={**metadata, "If-None-Match": index.headers["etag"]}
            )
            assert cached.status_code == 304
            assert client.head(index_url, headers=metadata).status_code == 200
            assert (
                client.get(
                    f"/api/db/poe2/items/{FETCH_ONLY_ITEM}", headers=metadata
                ).status_code
                == 200
            )
            assert (
                client.get("/api/db/poe2/items/missing", headers=metadata).status_code
                == 404
            )

            overview = client.get(ADMIN + "/overview")
            assert (
                overview.status_code == 200
                and overview.headers["cache-control"] == "no-store"
            )
            data = overview.json()
            assert data["summary"]["poe2Events"] == 0
            usage = data["dbUsage"]
            assert isinstance(usage["firstObservedAt"], str)
            assert len(usage["hourly"]) == 24 and len(usage["daily"]) == 14
            summary = usage["summary"]
            assert summary["views24h"] == summary["views7d"] == 3
            assert summary["fetches24h"] == summary["fetches7d"] == 3
            assert summary["fetches304_24h"] == 1
            sections = {row["section"]: row for row in usage["sections"]}
            assert sections["gems"]["list24h"] == sections["gems"]["detail24h"] == 1
            assert sections["passives"]["detail24h"] == 1
            fetches = {
                row["resource"]: (row["count24h"], row["notModified24h"])
                for row in usage["fetches"]
                if row["count24h"]
            }
            assert fetches == {"index": (2, 1), "items": (1, 0)}
            top_items = {
                (
                    row["game"],
                    row["section"],
                    row["id"],
                    row["name"],
                    row["nameKo"],
                    row["views24h"],
                    row["views7d"],
                )
                for row in usage["topItems"]
            }
            assert top_items == {
                ("poe2", "gems", "spark", "Spark", "전기불꽃", 1, 1),
                (
                    "poe2",
                    "passives",
                    "1_0:45202",
                    "Ancestral Bond",
                    "선대의 유대",
                    1,
                    1,
                ),
            }

            files = tuple(tmp_path.glob("analytics.sqlite3*"))
            assert db_path.with_name("analytics.sqlite3-wal") in files
            for path in files:
                persisted = path.read_bytes()
                for marker in (
                    peer,
                    "unique-db-query-marker",
                    "unique-db-user-agent-marker",
                    "unique-db-referer-marker",
                    "unique-db-cookie-marker",
                    FETCH_ONLY_ITEM,
                ):
                    assert marker.encode() not in persisted, path.name


def test_unauthenticated_and_non_admin_boundary_with_spa_and_cors(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text("PoB UI", encoding="utf-8")
    app = create_app(
        ui_dist_dir=tmp_path,
        session_store_dir=tmp_path,
        google_oauth=GoogleOAuthConfig(client_id="", client_secret=""),
    )
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.get("/admin").text == "PoB UI"
        me_unauth = client.get(ADMIN + "/me")
        assert me_unauth.status_code == 200
        assert me_unauth.headers["Cache-Control"] == "no-store"
        assert me_unauth.json() == {
            "authenticated": False,
            "configured": False,
            "reason": "oauth_unconfigured",
            "user": None,
        }
        for route in ("", "/", "/overview", "/feedback", "/feedback/example", "/users"):
            response = client.get(ADMIN + route)
            assert (
                response.status_code == 401
                and response.headers["Cache-Control"] == "no-store"
            )
            assert response.headers["Content-Type"].startswith("application/json")
        assert client.post(ADMIN + "/login", json={"token": ""}).status_code == 401
        preflight = client.options(
            ADMIN + "/feedback/example",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "PATCH",
            },
        )
        assert (
            preflight.status_code == 403
            and "access-control-allow-origin" not in preflight.headers
        )

        # 일반 계정은 로그인되어도 관리자 권한이 없으므로 403(forbidden)으로 차단된다.
        _grant_account_cookie(
            client,
            tmp_path,
            email="normal@example.com",
            google_sub="sub-normal",
            name="NormalExile",
        )
        me_forbidden = client.get(ADMIN + "/me")
        assert me_forbidden.status_code == 200
        assert me_forbidden.json()["authenticated"] is False
        assert me_forbidden.json()["reason"] == "forbidden"
        assert me_forbidden.json()["user"]["isAdmin"] is False
        for route in ("/overview", "/feedback", "/users"):
            assert client.get(ADMIN + route).status_code == 403
    assert not (tmp_path / "admin_sessions.sqlite3").exists()


def test_account_admin_auth_lifecycle_and_feedback(tmp_path: Path) -> None:
    identities = {
        "code-owner": GoogleIdentity(
            sub="sub-owner",
            email="ParkJack185@gmail.com",
            name="JackOwner",
            avatar_url="https://example.com/owner.png",
        ),
        "code-bob": GoogleIdentity(
            sub="sub-bob",
            email="bob@example.com",
            name="Bob",
        ),
    }

    async def fake_exchange(
        code: str, _verifier: str, _redirect: str, _nonce: str
    ) -> GoogleIdentity:
        return identities[code]

    def app():
        return create_app(
            session_store_dir=tmp_path,
            public_mode=True,
            google_oauth=GoogleOAuthConfig(
                client_id="cid", client_secret="csec", public_origin=ORIGIN
            ),
            google_exchange_fn=fake_exchange,
        )

    context = {
        "game": "poe2",
        "shareCode": encode_build(
            '<PathOfBuilding2><Build level="72"/></PathOfBuilding2>'
        ),
    }
    report = {
        "kind": "bug",
        "title": "Example report",
        "description": "Test diagnostics",
        "contact": "qa@example.invalid",
        "context": context,
    }
    with (
        TestClient(app(), base_url=ORIGIN) as client,
        TestClient(app(), base_url=ORIGIN) as bob_client,
    ):
        response = client.post("/api/feedback", json=report)
        assert response.status_code == 201
        detail = ADMIN + "/feedback/" + response.json()["id"]
        assert client.get(ADMIN + "/me").json() == {
            "authenticated": False,
            "configured": True,
            "reason": "unauthenticated",
            "user": None,
        }
        for route in (ADMIN + "/overview", ADMIN + "/feedback", detail):
            assert client.get(route).status_code == 401

        assert _oauth_login(client, code="code-owner", next_path="/admin") == "/admin"
        me_ok = client.get(ADMIN + "/me").json()
        assert me_ok["authenticated"] is True
        assert me_ok["reason"] == "ok"
        assert me_ok["user"]["email"] == "ParkJack185@gmail.com"
        assert me_ok["user"]["isAdmin"] is True

        items = client.get(
            ADMIN + "/feedback", params={"status": "open", "kind": "bug"}
        ).json()["items"]
        assert (
            len(items) == 1 and items[0]["hasShareCode"] and items[0]["game"] == "poe2"
        )
        assert {"context", "contact", "description"}.isdisjoint(items[0])
        full = client.get(detail).json()
        assert full["context"] == context and full["contact"] == report["contact"]
        assert full["hasShareCode"] and full["game"] == "poe2"
        for origin in ("https://other.example", "http://testserver"):
            assert (
                client.patch(
                    detail, json={"status": "resolved"}, headers={"Origin": origin}
                ).status_code
                == 403
            )
        assert client.get(detail).json()["status"] == "open"
        assert client.patch(detail, json={"status": "received"}).status_code == 400
        assert (
            client.patch(
                detail, json={"status": "resolved"}, headers={"Origin": ORIGIN}
            ).json()["status"]
            == "resolved"
        )
        assert client.get(ADMIN + "/feedback?status=open").json() == {"items": []}
        assert client.get(ADMIN + "/feedback?status=unknown").status_code == 400
        overview = client.get(ADMIN + "/overview").json()
        assert overview["summary"]["poe2Events"] == 1
        assert (
            next(
                row["count24h"]
                for row in overview["features"]
                if row["name"] == "feedback"
            )
            == 1
        )
        assert overview["feedbackCounts"] == {
            "total": 1,
            "resolved": 1,
            "open": 0,
            "bugsOpen": 0,
            "suggestionsOpen": 0,
        }

        # 일반 계정에 관리자 권한을 부여했다가 해제하면 즉시 반영된다.
        _oauth_login(bob_client, code="code-bob", next_path="/admin")
        bob_uid = bob_client.get("/api/auth/me").json()["user"]["id"]
        assert bob_client.get(ADMIN + "/overview").status_code == 403
        assert (
            client.patch(
                f"{ADMIN}/users/{bob_uid}",
                json={"isAdmin": True},
                headers={"Origin": ORIGIN},
            ).status_code
            == 200
        )
        assert bob_client.get(ADMIN + "/overview").status_code == 200
        assert (
            client.patch(
                f"{ADMIN}/users/{bob_uid}",
                json={"isAdmin": False},
                headers={"Origin": ORIGIN},
            ).status_code
            == 200
        )
        assert bob_client.get(ADMIN + "/overview").status_code == 403
        assert bob_client.get(ADMIN + "/me").json()["reason"] == "forbidden"

        first_cookie = client.cookies[AUTH_COOKIE_NAME]

    with TestClient(app(), base_url=ORIGIN) as restarted:
        restarted.cookies.set(AUTH_COOKIE_NAME, first_cookie)
        assert restarted.get(detail).status_code == 200
        assert (
            restarted.post(ADMIN + "/logout", headers={"Origin": ORIGIN}).status_code
            == 200
        )
        restarted.cookies.set(AUTH_COOKIE_NAME, first_cookie)
        assert restarted.get(detail).status_code == 401
        assert restarted.get(ADMIN + "/me").json()["authenticated"] is False


def test_auth_rate_limit_expires_and_is_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 100.0
    monkeypatch.setattr(http_policy, "monotonic", lambda: now)
    app = create_app(
        session_store_dir=tmp_path,
        public_mode=True,
        google_oauth=GoogleOAuthConfig(client_id="cid", client_secret="csec"),
    )
    with TestClient(app, base_url=ORIGIN) as client:
        for _ in range(20):
            assert (
                client.get("/api/auth/google/start", follow_redirects=False).status_code
                == 302
            )
        limited = client.get("/api/auth/google/start", follow_redirects=False)
        assert limited.status_code == 429 and limited.headers["retry-after"] == "60"
        now += 60
        assert (
            client.get("/api/auth/google/start", follow_redirects=False).status_code
            == 302
        )
        _grant_account_cookie(client, tmp_path)
        overview = client.get(ADMIN + "/overview").json()
        assert overview["summary"]["rateLimit429_24h"] == 1
        assert overview["realtime"]["activeVisitors5m"] == 0


def test_pageviews_session_operations_and_bounded_edits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POE2_REVISION", "a" * 40)
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "3")
    monkeypatch.setenv("POB_SESSION_IDLE_TTL", "120.5")
    (tmp_path / "index.html").write_text("PoB", encoding="utf-8")
    running, release = Event(), Event()

    def recommend(engine: Engine, **_options: object) -> dict:
        running.set()
        assert release.wait(timeout=30)
        return engine.summary()

    app = create_app(
        ui_dist_dir=tmp_path,
        session_store_dir=tmp_path,
        public_mode=True,
        recommender=recommend,
        recommend_max_concurrent=1,
    )
    with (
        TestClient(app, base_url=ORIGIN, raise_server_exceptions=False) as client,
        ExitStack() as cleanup,
    ):
        cleanup.callback(release.set)
        _grant_account_cookie(client, tmp_path)
        assert client.get("/", headers={"User-Agent": "Mobile"}).status_code == 200
        mobile = {**PAGEVIEW_HEADERS, "User-Agent": "Mobile"}
        assert (
            client.post(PAGEVIEW, json={"page": "home"}, headers=mobile).status_code
            == 204
        )
        assert client.get("/admin").status_code == 200
        assert client.head("/").status_code == 200
        assert client.get("/api/health").status_code == 200
        new = client.post("/api/sessions/new", json={"game": "poe1"})
        assert new.status_code == 201, new.text
        sid = new.json()["sessionId"]
        session = "/api/sessions/" + sid
        assert client.get("/b/" + sid).status_code == 200
        assert (
            client.post(
                PAGEVIEW, json={"page": "build"}, headers=PAGEVIEW_HEADERS
            ).status_code
            == 204
        )
        assert client.get(session + "?source=share").status_code == 200
        assert client.get(session).status_code == 200
        assert client.get("/api/sessions/missing?source=share").status_code == 404
        code = client.get(session + "/export").json()["code"]
        imported = []
        for marker in ("", "?source=share"):
            restored = client.post("/api/sessions/import" + marker, json={"code": code})
            assert restored.status_code == 201
            imported.append(restored.json()["sessionId"])
        assert (
            client.patch(session + "/character", json={"level": 62}).status_code == 200
        )
        assert (
            client.post(
                session + "/sin/ask", json={"prompt": "What is my life?"}
            ).status_code
            == 200
        )
        bounded = session + "/character"
        headers = {"Content-Type": "application/json"}
        too_long = b" " * (1024 * 1024) + b"{}"
        assert (
            client.patch(bounded, content=too_long, headers=headers).status_code == 413
        )
        assert (
            client.patch(
                bounded, content=iter((too_long[:-2], b"{}")), headers=headers
            ).status_code
            == 413
        )
        assert client.patch(bounded, content=b"{", headers=headers).status_code == 400
        assert client.get(session).json()["summary"]["level"] == 62
        for build in imported:
            submitted = client.post(f"/api/sessions/{build}/recommend", json={})
            assert submitted.status_code == 202
        assert running.wait(timeout=15)
        (tmp_path / "index.html").unlink()
        assert client.get("/").status_code == 500
        response = client.get(ADMIN + "/overview")
        assert (
            response.status_code == 200
            and response.headers["Cache-Control"] == "no-store"
        )
        overview = response.json()
        summary, live = overview["summary"], overview["realtime"]
        assert (
            summary["pv24h"] == 2
            and summary["uv24h"] == 1
            and summary["mobileRatioPct"] == 100
        )
        assert summary["poe1Events"] == 7 and summary["errors5xx_24h"] == 1
        assert (
            summary["unexpectedErrors5xx_24h"] == 1 and summary["hoverBusy503_24h"] == 0
        )
        assert live["activeVisitors5m"] == 1 and live["persistedSessions"] == 3
        assert 0 < live["liveEngines"] <= live["maxLiveEngines"] == 3
        assert live["sessionIdleTtlSec"] == 120.5
        assert live["busyEngines"] == live["idleRecommendEngines"] == 0
        workers = worker_status()
        assert live["workersActive"] == workers["active"]
        assert live["workersLimit"] == workers["primaryLimit"]
        assert live["workersWaiting"] == workers["waiting"]
        assert live["poe2Revision"] == "a" * 40 and live["games"]["poe1"]
        assert live["recommendQueued"] == live["recommendRunning"] == 1
        assert live["memoryRssMb"] > 0
        assert len(overview["hourly"]) == 24 and len(overview["daily"]) == 14
        assert {row["name"]: row["count24h"] for row in overview["features"]} == {
            "new": 1,
            "import": 1,
            "share_restore": 2,
            "sin_ask": 1,
            "feedback": 0,
            "recommend": 2,
            "item_compare": 0,
            "item_compare_slots": 0,
            "overlay_compare": 0,
            "overlay_price_check": 0,
            "overlay_craft_upside": 0,
            "overlay_session": 0,
            "desktop_login": 0,
            "desktop_heartbeat": 0,
            "desktop_download": 0,
            "overlay_passive_guide": 0,
            "overlay_build_export": 0,
            "craft_import": 0,
        }
        release.set()
        client.get(f"/api/jobs/{submitted.json()['jobId']}/stream").raise_for_status()
        after = client.get(ADMIN + "/overview").json()["realtime"]
        assert after["recommendRunning"] == 0
        assert after["idleRecommendEngines"] == 1


@pytest.mark.parametrize("ttl", ["-1", "nan"])
def test_app_rejects_invalid_session_idle_ttl(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ttl: str
) -> None:
    monkeypatch.setenv("POB_SESSION_IDLE_TTL", ttl)
    with pytest.raises(ValueError, match="idle_ttl"):
        create_app(session_store_dir=tmp_path)


def test_app_rejects_recommendations_that_exhaust_primary_workers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POB_AI_MAX_WORKERS", "2")
    with pytest.raises(ValueError, match="워커"):
        create_app(recommend_max_concurrent=2)
