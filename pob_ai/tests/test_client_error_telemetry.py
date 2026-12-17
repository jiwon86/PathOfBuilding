"""브라우저 렌더 오류 수집과 배포 중 정적 파일 캐시 정책을 검증한다."""

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from pob_ai.web import create_app
from pob_ai.web.admin_analytics import AnalyticsStore
from pob_ai.web.auth_api import AUTH_COOKIE_NAME
from pob_ai.web.auth_store import DEFAULT_ADMIN_EMAILS, AuthStore

ENDPOINT = "/api/client-errors"
ORIGIN = "https://testserver"
REPORT = {
    "kind": "ui_render_error",
    "boundary": "section:guide-reader-tab",
    "name": "TypeError",
    "path": "/g/:id",
}


def test_browser_reports_in_admin_feed_without_identifiers(tmp_path: Path) -> None:
    app = create_app(session_store_dir=tmp_path, public_mode=True)
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.post(
            ENDPOINT,
            json=REPORT,
            headers={
                "Origin": ORIGIN,
                "Sec-Fetch-Site": "same-origin",
                "User-Agent": "Mobile Safari private-agent",
                "Referer": ORIGIN + "/g/private-guide?token=private-token",
                "Cookie": "session=private-cookie",
            },
        )
        assert response.status_code == 204 and response.content == b""
        assert response.headers["cache-control"] == "no-store"
        chunk = dict(
            REPORT,
            kind="chunk_load_error",
            boundary="app-root",
            path="/",
            name="PrivateIdentifier",
        )
        assert (
            client.post(ENDPOINT, json=chunk, headers={"Origin": ORIGIN}).status_code
            == 204
        )

        assert client.get("/api/admin/errors").status_code == 401
        auth = AuthStore(tmp_path)
        admin = auth.upsert_google_user(
            google_sub="telemetry-test",
            email=next(iter(DEFAULT_ADMIN_EMAILS)),
            display_name="Telemetry test",
        )
        client.cookies.set(AUTH_COOKIE_NAME, auth.create_session(admin.user_id))
        feed = (
            client.get("/api/admin/errors", params={"category": "client_error"})
            .raise_for_status()
            .json()
        )
        assert feed["summary"]["total"] == feed["total"] == 2
        assert feed["summary"]["serverErrors"] == 0
        rows = {item["code"]: item for item in feed["items"]}
        assert set(rows) == {"ui_render_error", "chunk_load_error"}
        assert rows["chunk_load_error"]["detail"]["name"] == "OtherError"
        assert "PrivateIdentifier" not in str(feed)
        row = rows["ui_render_error"]
        assert row["path"] == "/g/:id" and row["clientKind"] == "mobile"
        assert row["detail"] == {"boundary": REPORT["boundary"], "name": "TypeError"}
        assert row["sessionId"] is row["statusCode"] is row["method"] is None
        assert "private-" not in str(feed)


def test_report_origin_and_content_type_are_required(tmp_path: Path) -> None:
    with TestClient(create_app(session_store_dir=tmp_path, public_mode=True)) as client:
        for headers in (
            [],
            [("Origin", "http://testserver")],
            [("Origin", "https://other.test")],
            [("Origin", ORIGIN), ("Origin", ORIGIN)],
            [("Origin", ORIGIN), ("Sec-Fetch-Site", "same-site")],
        ):
            assert (
                client.post(ENDPOINT, json=REPORT, headers=headers).status_code == 403
            )
        response = client.post(ENDPOINT, content="{}", headers={"Origin": ORIGIN})
        assert response.status_code == 415
        assert client.get(ENDPOINT).status_code == 405
    assert AnalyticsStore(tmp_path).query_error_logs()["total"] == 0


def test_invalid_reports_do_not_create_logs(tmp_path: Path) -> None:
    with TestClient(
        create_app(session_store_dir=tmp_path),
        base_url=ORIGIN,
        headers={"Origin": ORIGIN},
    ) as client:
        invalid_reports: tuple[object, ...] = (
            [],
            {},
            dict(REPORT, kind="server_error"),
            dict(REPORT, name=["TypeError"]),
            dict(REPORT, boundary="section:private-user"),
            dict(REPORT, path="/g/private-guide"),
            dict(REPORT, name="Error\nprivate-stack"),
            dict(REPORT, message="private-message"),
        )
        for body in invalid_reports:
            response = client.post(ENDPOINT, json=body)
            assert response.status_code == 400 and "private-" not in response.text
            assert response.headers["cache-control"] == "no-store"
        headers = {"Content-Type": "application/json"}
        duplicate = b'{"kind":"ui_render_error","kind":"chunk_load_error","boundary":"app-root","name":"Error","path":"/"}'
        assert (
            client.post(ENDPOINT, headers=headers, content=duplicate).status_code == 400
        )
        assert (
            client.post(
                ENDPOINT, headers=headers, content=iter([b" " * 512, b" "])
            ).status_code
            == 413
        )
    assert AnalyticsStore(tmp_path).query_error_logs()["total"] == 0


@pytest.mark.parametrize("public", [False, True])
def test_report_limit_by_peer_does_not_log_rejections(
    tmp_path: Path, public: bool
) -> None:
    app = create_app(session_store_dir=tmp_path, public_mode=public)
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        for _ in range(10):
            assert client.post(ENDPOINT, json=REPORT).status_code == 204
        limited = client.post(
            ENDPOINT, json=REPORT, headers={"X-Forwarded-For": "192.0.2.7"}
        )
        assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
        assert limited.headers["cache-control"] == "no-store"
    assert AnalyticsStore(tmp_path).query_error_logs()["total"] == 10


def test_report_storage_failure_is_observable(tmp_path: Path) -> None:
    (tmp_path / "analytics.sqlite3").write_bytes(b"invalid sqlite database")
    with TestClient(create_app(session_store_dir=tmp_path), base_url=ORIGIN) as client:
        response = client.post(ENDPOINT, json=REPORT, headers={"Origin": ORIGIN})
        assert (
            response.status_code == 503
            and response.headers["cache-control"] == "no-store"
        )
        assert "sqlite" not in response.text


def test_browser_report_accepts_allowlisted_method_and_build_id(tmp_path: Path) -> None:
    app = create_app(session_store_dir=tmp_path, public_mode=True)
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        valid = dict(
            REPORT,
            boundary="section:items",
            reason="not_a_function",
            component="Other",
            method="map",
            build="a1b2c3d4",
        )
        assert client.post(ENDPOINT, json=valid).status_code == 204
        # reason != not_a_function 인데 method 를 실어 보내거나, 미허용 메서드·빌드 형식은 400 거절
        for invalid in (
            dict(REPORT, reason="read_of_nullish", method="map"),
            dict(REPORT, method="map"),
            dict(REPORT, reason="not_a_function", method="showModal"),
            dict(REPORT, reason="not_a_function", method="privateFn"),
            dict(REPORT, reason="not_a_function", build="ABC12345"),
            dict(REPORT, reason="not_a_function", build="../evil"),
            dict(REPORT, reason="not_a_function", build="12345"),
        ):
            assert client.post(ENDPOINT, json=invalid).status_code == 400

        auth = AuthStore(tmp_path)
        admin = auth.upsert_google_user(
            google_sub="telemetry-method-test",
            email=next(iter(DEFAULT_ADMIN_EMAILS)),
            display_name="Telemetry method test",
        )
        client.cookies.set(AUTH_COOKIE_NAME, auth.create_session(admin.user_id))
        feed = (
            client.get("/api/admin/errors", params={"category": "client_error"})
            .raise_for_status()
            .json()
        )
        assert feed["total"] == 1
        row = feed["items"][0]
        assert row["detail"] == {
            "boundary": "section:items",
            "name": "TypeError",
            "reason": "not_a_function",
            "component": "Other",
            "method": "map",
            "build": "a1b2c3d4",
        }
        assert "map" in row["message"] and "a1b2c3d4" in row["message"]


@pytest.mark.parametrize("public", [False, True])
def test_static_files_and_html_cache(tmp_path: Path, public: bool) -> None:
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html>", encoding="utf-8")
    (assets / "app-1234abcd.js").write_text("export {}", encoding="utf-8")
    (assets / "page-1234abcd.html").write_text("<!doctype html>", encoding="utf-8")
    app = create_app(session_store_dir=tmp_path, ui_dist_dir=dist, public_mode=public)
    with TestClient(app) as client:
        script = "/assets/app-1234abcd.js"
        response = client.get(script)
        assert response.status_code == 200
        cached = client.get(script, headers={"If-None-Match": response.headers["etag"]})
        assert cached.status_code == 304
        for asset in (response, cached, client.head(script)):
            assert asset.headers["x-content-type-options"] == "nosniff"
            if public:
                assert (
                    asset.headers["cache-control"]
                    == "public, max-age=31536000, immutable"
                )
        for path, status in (
            ("/assets/missing-1234abcd.js", 404),
            ("/assets/page-1234abcd.html", 200),
        ):
            result = client.get(path)
            assert result.status_code == status
            assert result.headers["x-content-type-options"] == "nosniff"
            assert result.headers["cache-control"] == "no-store"
        assert client.get("/").headers["cache-control"] == "no-store"
