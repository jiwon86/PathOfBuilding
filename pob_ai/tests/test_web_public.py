"""Exercise the public beta's response and admission policies through ASGI."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest
from httpx import Response
from starlette.testclient import TestClient

from pob_ai.engine import Engine
from pob_ai.games import GameId
from pob_ai.ladder.economy import PriceTable
from pob_ai.web import create_app, http_policy


def _assert_limited(response: Response, action: str) -> None:
    assert response.status_code == 429, response.text
    assert response.json()["code"] == f"{action}_rate_limited"
    assert int(response.headers["Retry-After"]) == response.json()["retryAfter"] == 60
    assert response.headers["Cache-Control"] == "no-store"


def _finished_job(client: TestClient, started: Response) -> dict[str, Any]:
    assert started.status_code == 202, started.text
    path = f"/api/jobs/{started.json()['jobId']}"
    assert client.get(path + "/stream").status_code == 200
    job = client.get(path).json()
    assert job["status"] == "finished", job
    return job


@pytest.mark.parametrize("public_mode", [False, True], ids=["private", "public"])
def test_session_list_and_market_snapshot_boundary(
    public_mode: bool, tmp_path: Path
) -> None:
    snapshot = {"game": "poe1", "league": "Beta fixture", "categories": {}}
    price_file = tmp_path / "prices.json"
    price_file.write_text(json.dumps(snapshot), encoding="utf-8")

    def recommend(
        native: Engine, *, prices: PriceTable, max_divines: int, **_: Any
    ) -> dict[str, Any]:
        return {
            "league": prices.league,
            "budget": max_divines,
            "game": native.game,
        }

    app = create_app(
        public_mode=public_mode,
        session_store_dir=tmp_path / "sessions",
        recommender=recommend,
    )
    with TestClient(app) as client:
        created = client.post(
            "/api/sessions/new", json={"name": "Public fixture", "className": "Witch"}
        )
        assert created.status_code == 201, created.text
        session_id = created.json()["sessionId"]

        listing = client.get("/api/sessions")
        headers_only = client.head("/api/sessions")
        assert (
            headers_only.status_code
            == listing.status_code
            == (404 if public_mode else 200)
        )
        assert headers_only.content == b""
        if public_mode:
            assert session_id not in listing.text
            assert listing.headers["Cache-Control"] == "no-store"
        else:
            assert [row["sessionId"] for row in listing.json()["sessions"]] == [
                session_id
            ]

        recommend_path = f"/api/sessions/{session_id}/recommend"
        local_prices = {"pricesPath": str(price_file), "maxDivines": 3}
        if public_mode:
            refused = client.post(recommend_path, json=local_prices)
            assert refused.status_code == 400
            assert "pricesData" in refused.json()["error"]
            started = client.post(
                recommend_path, json={"pricesData": snapshot, "maxDivines": 3}
            )
        else:
            started = client.post(recommend_path, json=local_prices)
        assert _finished_job(client, started)["result"] == {
            "league": "Beta fixture",
            "budget": 3,
            "game": "poe1",
        }


def test_configured_store_limit_keeps_recent_builds_across_restart(
    tmp_path: Path,
) -> None:
    def application() -> TestClient:
        return TestClient(
            create_app(
                max_sessions=1, session_store_dir=tmp_path, session_store_limit=2
            )
        )

    def new_session(client: TestClient, name: str) -> str:
        response = client.post("/api/sessions/new", json={"name": name, "level": 1})
        assert response.status_code == 201, response.text
        return "/api/sessions/" + response.json()["sessionId"] + "/export"

    with application() as client:
        first = new_session(client, "First")
        second = new_session(client, "Second")
        assert client.get(first).status_code == 200
        third = new_session(client, "Third")

    with application() as restored:
        assert restored.get(first).status_code == 200
        assert restored.get(second).status_code == 404
        assert restored.get(third).status_code == 200


def test_public_cache_and_dist_responses(tmp_path: Path, engine: Engine) -> None:
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    index = "<!doctype html><title>PoB beta</title>"
    robots = "User-agent: *\nDisallow: /api/\n"
    sitemap = '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>\n'
    image = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aQioAAAAASUVORK5CYII="
    )
    (dist / "index.html").write_text(index, encoding="utf-8")
    (dist / "robots.txt").write_bytes(robots.encode())
    (dist / "sitemap.xml").write_bytes(sitemap.encode())
    (dist / "og-card.png").write_bytes(image)
    script = "window.ready = true;"
    (assets / "index-A1b2C3d4.js").write_text(script, encoding="utf-8")
    (assets / "index.js").write_text(script, encoding="utf-8")
    app = create_app(
        public_mode=True,
        ui_dist_dir=dist,
        db_bundle_dir=tmp_path / "empty-db",
    )

    with TestClient(app, raise_server_exceptions=False) as client:
        for path in ("/", "/b/example"):
            response = client.get(path)
            assert response.status_code == 200 and response.text == index
            assert response.headers["Cache-Control"] == "no-store"
        response = client.get("/robots.txt")
        assert response.status_code == 200 and response.text == robots
        response = client.get("/sitemap.xml")
        assert response.status_code == 200 and response.text == sitemap
        assert "xml" in response.headers["Content-Type"]
        response = client.get("/og-card.png")
        assert response.status_code == 200 and response.content == image
        assert response.headers["Content-Type"] == "image/png"
        assert response.headers["Cache-Control"] == "public, max-age=86400"
        assert (
            client.head("/og-card.png").headers["Cache-Control"]
            == "public, max-age=86400"
        )

        hashed_path = "/assets/index-A1b2C3d4.js"
        response = client.get(hashed_path)
        assert response.status_code == 200 and response.text == script
        immutable = "public, max-age=31536000, immutable"
        assert response.headers["Cache-Control"] == immutable
        headers_only = client.head(hashed_path)
        assert headers_only.status_code == 200 and headers_only.content == b""
        assert headers_only.headers["Cache-Control"] == immutable
        for path in ("/assets/index.js", "/api/health"):
            response = client.get(path)
            assert response.status_code == 200
            assert response.headers["Cache-Control"] == "no-store"

        tree_path = f"/api/tree-assets/poe1/{engine.info['latestTreeVersion']}"
        manifest = client.get(tree_path + "/manifest")
        assert manifest.status_code == 200, manifest.text
        sheet_name = next(
            name for name in manifest.json()["sheets"] if name.endswith(".png")
        )
        sheet = client.get(f"{tree_path}/sheet/{sheet_name}")
        assert sheet.status_code == 200 and sheet.content.startswith(b"\x89PNG")
        assert sheet.headers["Cache-Control"] == "public, max-age=86400"

        for path in (
            "/api/missing",
            "/assets/missing-A1b2C3d4.js",
            f"{tree_path}/sheet/missing.png",
        ):
            response = client.get(path)
            assert response.status_code == 404
            assert response.headers["Cache-Control"] == "no-store"

        assert client.post("/api/sessions/new", json=[]).status_code == 400
        (dist / "og-card.png").unlink()
        missing_card = client.get("/og-card.png")
        assert missing_card.status_code == 404
        assert missing_card.headers["Cache-Control"] == "no-store"
        (dist / "index.html").unlink()
        failed = client.get("/")
        assert failed.status_code == 500
        assert failed.headers["Cache-Control"] == "no-store"


def test_feedback_limit_uses_only_the_observed_or_trusted_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(http_policy, "monotonic", lambda: 100.0)
    app = create_app(
        public_mode=True,
        trusted_proxies=("10.10.0.0/24",),
        session_store_dir=tmp_path,
    )
    body = {"kind": "bug", "title": "화면 복원", "description": "트리 확인 요청입니다."}
    with TestClient(app, client=("192.0.2.50", 3210)) as direct:
        for number in range(1, 7):
            response = direct.post(
                "/api/feedback",
                json=body,
                headers={
                    "X-Forwarded-For": f"203.0.113.{number}",
                    "CF-Connecting-IP": f"198.51.100.{number}",
                },
            )
            if number <= 5:
                assert response.status_code == 201, response.text
            else:
                _assert_limited(response, "feedback")

    with TestClient(app, client=("10.10.0.20", 3210)) as proxied:
        for number in range(1, 7):
            response = proxied.post(
                "/api/feedback",
                json=body,
                headers={
                    "X-Forwarded-For": f"203.0.113.{number}, 198.51.100.20, 10.10.0.21",
                    "CF-Connecting-IP": f"198.51.100.{number}",
                },
            )
            if number <= 5:
                assert response.status_code == 201, response.text
            else:
                _assert_limited(response, "feedback")
        same_peer = proxied.post(
            "/api/feedback", json=body, headers={"CF-Connecting-IP": "198.51.100.20"}
        )
        _assert_limited(same_peer, "feedback")
        other_peer = proxied.post(
            "/api/feedback", json=body, headers={"CF-Connecting-IP": "198.51.100.21"}
        )
        assert other_peer.status_code == 201, other_peer.text


def test_public_write_limits_before_native_worker_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(http_policy, "monotonic", lambda: 100.0)
    native_creations: list[GameId] = []

    def create_engine(game: GameId) -> Engine:
        native_creations.append(game)
        return Engine(game=game, workers=1)

    def recommend(native: Engine, **_: Any) -> dict[str, Any]:
        return {"variants": [{"id": "balanced", "code": native.export_code()}]}

    app = create_app(
        public_mode=True,
        session_store_dir=tmp_path,
        engine_factory=create_engine,
        recommender=recommend,
    )
    with TestClient(app) as client:
        new_path = "/api/sessions/new"
        new_build = {"game": "poe1", "className": "Witch"}
        created = client.post(new_path, json=new_build)
        assert created.status_code == 201, created.text
        session_id = created.json()["sessionId"]
        recommend_path = f"/api/sessions/{session_id}/recommend"
        job = _finished_job(
            client, client.post(recommend_path, json={"mode": "variants"})
        )

        import_path = "/api/sessions/import"
        variant_path = f"/api/jobs/{job['jobId']}/open-variant"
        share = {"code": job["result"]["variants"][0]["code"]}
        variant = {"variantId": "balanced"}
        assert client.post(import_path, json=share).status_code == 201
        assert client.post(variant_path, json=variant).status_code == 201
        for _ in range(4):
            assert client.post(import_path, json={}).status_code == 400
            assert (
                client.post(variant_path, json={"variantId": "missing"}).status_code
                == 404
            )
        for _ in range(9):
            assert client.post(new_path, json={"game": "unknown"}).status_code == 400
        for _ in range(5):
            assert (
                client.post("/api/sessions/missing/recommend", json={}).status_code
                == 404
            )

        assert native_creations == ["poe1"] * 4
        for path, body, action in (
            (import_path, share, "import"),
            (variant_path, variant, "import"),
            (new_path, new_build, "new"),
            (recommend_path, {}, "recommend"),
        ):
            _assert_limited(client.post(path, json=body), action)
        assert native_creations == ["poe1"] * 4
