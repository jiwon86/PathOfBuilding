"""The operator boundary, HTTP usage counters, and public build edits."""

from contextlib import ExitStack
from pathlib import Path
import secrets
from threading import Event

import pytest
from starlette.testclient import TestClient

from pob_ai.engine import Engine, encode_build, worker_status
from pob_ai.web import create_app
from pob_ai.web import http_policy


ADMIN = "/api/admin"
ORIGIN = "https://testserver"


@pytest.fixture
def token(monkeypatch: pytest.MonkeyPatch) -> str:
    value = secrets.token_urlsafe(32)
    monkeypatch.setenv("POB_ADMIN_TOKEN", value)
    monkeypatch.delenv("POB_FEEDBACK_WEBHOOK_URL", raising=False)
    return value


def test_disabled_admin_stays_closed_with_spa_and_cors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("POB_ADMIN_TOKEN", raising=False)
    (tmp_path / "index.html").write_text("PoB UI", encoding="utf-8")
    with TestClient(
        create_app(ui_dist_dir=tmp_path, session_store_dir=tmp_path)
    ) as client:
        assert client.get("/admin").text == "PoB UI"
        for route in ("", "/", "/me", "/overview", "/feedback", "/feedback/example"):
            response = client.get(ADMIN + route)
            assert (
                response.status_code == 404
                and response.headers["Cache-Control"] == "no-store"
            )
            assert response.headers["Content-Type"].startswith("application/json")
        assert client.post(ADMIN + "/login", json={"token": ""}).status_code == 404
        preflight = client.options(
            ADMIN + "/feedback/example",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "PATCH",
            },
        )
        assert (
            preflight.status_code == 404
            and "access-control-allow-origin" not in preflight.headers
        )
    assert not (tmp_path / "admin_sessions.sqlite3").exists()


def test_admin_cookie_and_feedback_lifecycle(
    tmp_path: Path, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def app():
        return create_app(session_store_dir=tmp_path, public_mode=True)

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
    with TestClient(app(), base_url=ORIGIN) as client:
        response = client.post("/api/feedback", json=report)
        assert response.status_code == 201
        detail = ADMIN + "/feedback/" + response.json()["id"]
        assert client.get(ADMIN + "/me").json() == {
            "authenticated": False,
            "configured": True,
        }
        for route in (ADMIN + "/overview", ADMIN + "/feedback", detail):
            assert client.get(route).status_code == 401
        login = client.post(
            ADMIN + "/login", json={"token": token}, headers={"Origin": ORIGIN}
        )
        assert login.status_code == 200 and login.json()["authenticated"]
        cookie = login.headers["set-cookie"].lower()
        assert all(
            part in cookie
            for part in (
                "httponly",
                "samesite=strict",
                "secure",
                "path=/api/admin",
                "max-age=28800",
            )
        )
        assert token not in login.text and token not in cookie
        assert client.get(ADMIN + "/me").json()["authenticated"] is True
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
        first_cookie = client.cookies["pob_admin_session"]

    with TestClient(app(), base_url=ORIGIN) as restarted:
        restarted.cookies.set("pob_admin_session", first_cookie)
        assert restarted.get(detail).status_code == 200
        assert (
            restarted.post(ADMIN + "/logout", headers={"Origin": ORIGIN}).status_code
            == 200
        )
        restarted.cookies.set("pob_admin_session", first_cookie)
        assert restarted.get(detail).status_code == 401
        restarted.cookies.clear()
        restarted.post(ADMIN + "/login", json={"token": token}).raise_for_status()
        before_rotation = restarted.cookies["pob_admin_session"]
    monkeypatch.setenv("POB_ADMIN_TOKEN", secrets.token_urlsafe(32))
    with TestClient(app(), base_url=ORIGIN) as rotated:
        rotated.cookies.set("pob_admin_session", before_rotation)
        assert rotated.get(detail).status_code == 401


def test_login_rate_limit_expires_and_is_counted(
    tmp_path: Path, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 100.0
    monkeypatch.setattr(http_policy, "monotonic", lambda: now)
    with TestClient(create_app(session_store_dir=tmp_path), base_url=ORIGIN) as client:
        for _ in range(5):
            assert (
                client.post(ADMIN + "/login", json={"token": "invalid"}).status_code
                == 401
            )
        limited = client.post(ADMIN + "/login", json={"token": token})
        assert limited.status_code == 429 and limited.headers["retry-after"] == "60"
        now += 60
        assert client.post(ADMIN + "/login", json={"token": token}).status_code == 200
        overview = client.get(ADMIN + "/overview").json()
        assert overview["summary"]["rateLimit429_24h"] == 1
        assert overview["realtime"]["activeVisitors5m"] == 0


def test_pageviews_session_operations_and_bounded_edits(
    tmp_path: Path, token: str, monkeypatch: pytest.MonkeyPatch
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
        client.post(ADMIN + "/login", json={"token": token}).raise_for_status()
        assert client.get("/", headers={"User-Agent": "Mobile"}).status_code == 200
        assert client.get("/admin").status_code == 200
        assert client.head("/").status_code == 200
        assert client.get("/api/health").status_code == 200
        new = client.post("/api/sessions/new", json={"game": "poe1"})
        assert new.status_code == 201, new.text
        sid = new.json()["sessionId"]
        session = "/api/sessions/" + sid
        assert client.get("/b/" + sid).status_code == 200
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
