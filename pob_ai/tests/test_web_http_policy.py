"""HTTP 오류 로그의 개인정보 보호와 스캔 요청 분류를 검증한다."""

from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.testclient import TestClient

from pob_ai.web import create_app
from pob_ai.web.admin_analytics import AnalyticsStore
from pob_ai.web.http_policy import ClientLimits, UsageMetrics


@pytest.mark.parametrize("with_ui", [False, True])
def test_scan_404s_are_separate_from_missing_resources(
    tmp_path: Path, with_ui: bool
) -> None:
    dist = tmp_path / "dist"
    if with_ui:
        dist.mkdir()
        (dist / "index.html").write_text("<!doctype html>", encoding="utf-8")
    app = create_app(session_store_dir=tmp_path, ui_dist_dir=dist)
    with TestClient(app) as client:
        for path in (
            "/api/models",
            "/api/pricing",
            "/api/pricing/other",
            "/api/sessions/missing",
            "/api/jobs/missing",
        ):
            assert client.get(path).status_code == 404

    store = AnalyticsStore(tmp_path)
    probes = store.query_error_logs(category="bot_probe")
    assert {row["path"] for row in probes["items"]} == {"/api/models", "/api/pricing"}
    assert probes["summary"]["botProbes"] == 2
    assert probes["summary"]["clientErrors"] == 3
    assert store.error_log_counts_24h()["botProbes24h"] == 2


def test_registered_routes_and_operational_failures_are_not_probes(
    tmp_path: Path,
) -> None:
    store = AnalyticsStore(tmp_path)

    async def models(request: Request) -> Response:
        return Response(status_code=int(request.query_params["status"]))

    app = Starlette(routes=[Route("/api/models", models)])
    wrapped = UsageMetrics(
        app, store=store, limits=ClientLimits(public_mode=True, trusted_proxies=())
    )
    with TestClient(wrapped, headers={"User-Agent": "curl/8.7.1"}) as client:
        for status in (404, 429, 500):
            assert client.get(f"/api/models?status={status}").status_code == status
    assert {
        row["statusCode"]: row["category"] for row in store.query_error_logs()["items"]
    } == {404: "client_error", 429: "capacity_busy", 500: "server_error"}


def test_unhandled_errors_keep_only_safe_metadata_and_shared_trace(
    tmp_path: Path,
) -> None:
    store = AnalyticsStore(tmp_path)

    async def fail(request: Request) -> Response:
        if request.url.path == "/api/item":
            request.state.trace_id = "a" * 32
            request.state.error_log = {
                "category": "item_error",
                "code": "invalid_item",
                "message": "private-message-marker",
                "detail": {"message": "private-detail-marker"},
            }
        raise RuntimeError("private-exception-marker")

    async def server_error(request: Request, _exc: Exception) -> Response:
        return JSONResponse(
            {"traceId": getattr(request.state, "trace_id", None)}, status_code=500
        )

    app = Starlette(
        routes=[Route("/api/fail", fail), Route("/api/item", fail)],
        middleware=[
            Middleware(
                UsageMetrics,
                store=store,
                limits=ClientLimits(public_mode=True, trusted_proxies=()),
            )
        ],
        exception_handlers={500: server_error},
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        first = client.get("/api/fail", headers={"X-Trace-Id": "private-header-marker"})
        second = client.get("/api/item")
    assert first.status_code == second.status_code == 500
    rows = {row["path"]: row for row in store.query_error_logs()["items"]}
    assert "private-" not in str(rows)
    assert first.json()["traceId"] and first.json()["traceId"] != "a" * 32
    assert rows["/api/fail"]["detail"] == first.json()
    assert rows["/api/fail"]["category"] == "server_error"
    assert rows["/api/fail"]["code"] == "RuntimeError"
    assert rows["/api/item"]["detail"] == second.json() == {"traceId": "a" * 32}
    assert rows["/api/item"]["category"] == "server_error"
    assert rows["/api/item"]["code"] == "invalid_item"
