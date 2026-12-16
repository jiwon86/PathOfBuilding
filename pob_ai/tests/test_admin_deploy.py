"""관리자 페이지 수동 배포 · 업스트림 자동화 API 및 워크플로우 계약 회귀 테스트."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

import pytest
from starlette.testclient import TestClient

from pob_ai.web import create_app
from pob_ai.web.admin_deploy import (
    DEPLOY_ACTION_IDS,
    AdminDeployController,
    DeployBusy,
    DeployCooldown,
    DeployNotConfigured,
    DeployUpstreamError,
)
from pob_ai.web.auth_api import AUTH_COOKIE_NAME
from pob_ai.web.auth_store import AuthStore, DEFAULT_ADMIN_EMAILS

_ORIGIN = "https://testserver"
_REPO_ROOT = Path(__file__).resolve().parents[2]
_WORKFLOW_PATH = _REPO_ROOT / ".github" / "workflows" / "pob-ai-upstream-deploy.yml"


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _FakeGitHub:
    """외부 네트워크 없이 GitHub Actions / Pulls REST API 응답을 모사하는 테스트 전송기."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any] | None]] = []
        self.runs: list[dict[str, Any]] = []
        self.jobs_by_run: dict[int, list[dict[str, Any]]] = {}
        self.pulls: list[dict[str, Any]] = []
        self.dispatch_status = 204
        self.dispatch_body: bytes = b""
        self.runs_status = 200

    def __call__(
        self,
        method: str,
        path: str,
        body: bytes | None,
        headers: dict[str, str],
    ) -> tuple[int, bytes]:
        assert headers.get("Authorization", "").startswith("Bearer ")
        parsed_body = json.loads(body.decode("utf-8")) if body else None
        self.calls.append((method, path, parsed_body))

        if method == "GET" and "/actions/workflows/" in path and "/runs" in path:
            if self.runs_status != 200:
                return self.runs_status, json.dumps({"message": "rate limit"}).encode()
            return 200, json.dumps({"workflow_runs": self.runs}).encode()

        if method == "GET" and "/actions/runs/" in path and "/jobs" in path:
            match = re.search(r"/actions/runs/(\d+)/jobs", path)
            run_id = int(match.group(1)) if match else 0
            return 200, json.dumps({"jobs": self.jobs_by_run.get(run_id, [])}).encode()

        if method == "GET" and "/pulls?" in path:
            return 200, json.dumps(self.pulls).encode()

        if method == "POST" and "/dispatches" in path:
            return self.dispatch_status, self.dispatch_body

        return 404, b'{"message":"not found"}'


def _seed_auth_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    is_admin: bool = True,
    token: str | None = "ghp_test_token_123",
    transport: _FakeGitHub | None = None,
) -> tuple[TestClient, str]:
    monkeypatch.setenv("POB_UPDATE_WATCH_ENABLED", "0")
    if token is None:
        monkeypatch.delenv("POB_ADMIN_DEPLOY_GITHUB_TOKEN", raising=False)
    else:
        monkeypatch.setenv("POB_ADMIN_DEPLOY_GITHUB_TOKEN", token)
    monkeypatch.setenv("POB_ADMIN_DEPLOY_REPO", "jiwon86/AI_POB")
    monkeypatch.setenv("POB_ADMIN_DEPLOY_WORKFLOW", "pob-ai-upstream-deploy.yml")
    monkeypatch.setenv("POB_ADMIN_DEPLOY_BRANCH", "dev")
    monkeypatch.setenv("POB_ADMIN_DEPLOY_COOLDOWN_SEC", "30")

    if transport is not None:
        monkeypatch.setattr(
            "pob_ai.web.admin_deploy._default_github_transport",
            transport,
        )

    session_dir = tmp_path / "sessions"
    session_dir.mkdir(parents=True, exist_ok=True)
    app = create_app(session_store_dir=session_dir)
    auth_store = AuthStore(session_dir)
    email = next(iter(DEFAULT_ADMIN_EMAILS)) if is_admin else "normal-user@example.com"
    user = auth_store.upsert_google_user(
        google_sub="sub-admin" if is_admin else "sub-user",
        email=email,
        display_name="Admin" if is_admin else "User",
    )
    cookie_val = auth_store.create_session(user.user_id)

    client = TestClient(app, base_url=_ORIGIN)
    return client, cookie_val


def test_controller_unconfigured_fails_loud_and_exposes_actions() -> None:
    ctrl = AdminDeployController(token=None)
    assert ctrl.configured is False
    snap = ctrl.status()
    assert snap["configured"] is False
    assert snap["configError"] is None
    assert {a["id"] for a in snap["actions"]} == DEPLOY_ACTION_IDS
    assert snap["runs"] == []
    with pytest.raises(DeployNotConfigured):
        ctrl.trigger("deploy_only", actor_email="admin@example.com")


def test_controller_rejects_malformed_repo_or_workflow_env() -> None:
    ctrl = AdminDeployController(token="tok", repo="bad repo/../../x")
    assert ctrl.configured is False
    assert ctrl.status()["configError"] is not None
    with pytest.raises(DeployNotConfigured):
        ctrl.trigger("deploy_only", actor_email="admin@example.com")


def test_controller_status_parses_active_run_jobs_and_open_cdn_pr() -> None:
    gh = _FakeGitHub()
    gh.runs = [
        {
            "id": 777,
            "run_number": 12,
            "name": "Upstream Sync & Production Deploy",
            "display_title": "Upstream Sync & Production Deploy",
            "event": "workflow_dispatch",
            "status": "in_progress",
            "conclusion": None,
            "created_at": "2026-12-16T08:00:00Z",
            "updated_at": "2026-12-16T08:01:00Z",
            "run_started_at": "2026-12-16T08:00:10Z",
            "head_sha": "a" * 40,
            "actor": {"login": "jiwon86"},
            "html_url": "https://github.com/jiwon86/AI_POB/actions/runs/777",
        },
        {
            "id": 776,
            "run_number": 11,
            "name": "Upstream Sync & Production Deploy",
            "display_title": "Upstream Sync & Production Deploy",
            "event": "schedule",
            "status": "completed",
            "conclusion": "success",
            "created_at": "2026-12-16T02:45:00Z",
            "updated_at": "2026-12-16T02:49:30Z",
            "run_started_at": "2026-12-16T02:45:00Z",
            "head_sha": "b" * 40,
            "actor": {"login": "github-actions[bot]"},
            "html_url": "https://github.com/jiwon86/AI_POB/actions/runs/776",
        },
    ]
    gh.jobs_by_run[777] = [
        {
            "id": 9001,
            "name": "업스트림 동기화 · 호환성 테스트 게이트",
            "status": "in_progress",
            "conclusion": None,
            "started_at": "2026-12-16T08:00:12Z",
            "completed_at": None,
            "html_url": "https://github.com/jiwon86/AI_POB/actions/runs/777/job/9001",
            "steps": [
                {
                    "number": 1,
                    "name": "실행 모드 결정",
                    "status": "completed",
                    "conclusion": "success",
                    "started_at": "2026-12-16T08:00:12Z",
                    "completed_at": "2026-12-16T08:00:14Z",
                }
            ],
        }
    ]
    gh.pulls = [
        {
            "number": 2,
            "title": "Refresh Korean and Japanese dictionaries and unique flavour from GGG CDN",
            "draft": True,
            "updated_at": "2026-12-16T02:23:15Z",
            "html_url": "https://github.com/jiwon86/AI_POB/pull/2",
            "head": {"sha": "c" * 40},
        }
    ]
    clk = _FakeClock()
    ctrl = AdminDeployController(
        token="tok",
        transport=gh,
        clock=clk,
        wall_clock=lambda: 1797408070.0,
    )

    first = ctrl.status()
    assert first["configured"] is True
    assert first["fetchError"] is None
    assert len(first["runs"]) == 2
    assert first["activeRun"]["id"] == 777
    assert len(first["activeRun"]["jobs"]) == 1
    assert first["activeRun"]["jobs"][0]["steps"][0]["name"] == "실행 모드 결정"
    assert first["openCdnPr"]["number"] == 2
    assert first["openCdnPr"]["isDraft"] is True

    # 5초 캐시 내에서는 GitHub API를 다시 호출하지 않아야 한다.
    calls_after_first = len(gh.calls)
    ctrl.status()
    assert len(gh.calls) == calls_after_first

    # force=True는 캐시를 무시하고 즉시 재조회한다.
    ctrl.status(force=True)
    assert len(gh.calls) > calls_after_first


def test_controller_trigger_enforces_busy_cooldown_and_sanitizes_actor() -> None:
    gh = _FakeGitHub()
    clk = _FakeClock()
    ctrl = AdminDeployController(token="tok", transport=gh, clock=clk, cooldown_sec=30)

    # 1) 정상 디스패치
    receipt = ctrl.trigger("sync_poe2_and_deploy", actor_email="admin test+1@example.com")
    assert receipt["accepted"] is True
    assert receipt["action"] == "sync_poe2_and_deploy"
    assert receipt["triggeredBy"] == "admin_test+1@example.com"
    post_call = [c for c in gh.calls if c[0] == "POST"][0]
    assert post_call[2] == {
        "ref": "dev",
        "inputs": {
            "action": "sync_poe2_and_deploy",
            "triggered_by": "admin_test+1@example.com",
        },
    }

    # 2) 쿨다운 차단
    with pytest.raises(DeployCooldown) as cd_exc:
        ctrl.trigger("deploy_only", actor_email="admin@example.com")
    assert 1 <= cd_exc.value.retry_after <= 30

    # 3) 쿨다운 만료 후 실행 중인 워크플로우가 있으면 409(DeployBusy) 차단
    clk.advance(31)
    gh.runs = [{"id": 888, "status": "in_progress"}]
    with pytest.raises(DeployBusy) as busy_exc:
        ctrl.trigger("deploy_only", actor_email="admin@example.com")
    assert busy_exc.value.active_run_id == 888

    # 4) GitHub API 오류 시 실패 전파(DeployUpstreamError)
    gh.runs = []
    gh.dispatch_status = 422
    gh.dispatch_body = b'{"message":"Workflow does not have workflow_dispatch"}'
    with pytest.raises(DeployUpstreamError):
        ctrl.trigger("deploy_only", actor_email="admin@example.com")


def test_admin_deploy_http_auth_csrf_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh = _FakeGitHub()
    client, admin_cookie = _seed_auth_client(tmp_path, monkeypatch, is_admin=True, transport=gh)
    with client:
        # 1) 미인증 요청 -> 401
        r = client.get("/api/admin/deploy")
        assert r.status_code == 401

        client.cookies.set(AUTH_COOKIE_NAME, admin_cookie)

        # 2) 다른 Origin POST -> 403 CSRF 차단
        r = client.post(
            "/api/admin/deploy/trigger",
            headers={"Origin": "https://evil.example"},
            json={"action": "deploy_only", "confirm": True},
        )
        assert r.status_code == 403

        # 3) Content-Type 누락 -> 415
        r = client.post(
            "/api/admin/deploy/trigger",
            headers={"Origin": _ORIGIN, "Content-Type": "text/plain"},
            content="{}",
        )
        assert r.status_code == 415

        # 4) confirm=false 또는 미지원 action -> 400
        r = client.post(
            "/api/admin/deploy/trigger",
            headers={"Origin": _ORIGIN},
            json={"action": "deploy_only", "confirm": False},
        )
        assert r.status_code == 400
        r = client.post(
            "/api/admin/deploy/trigger",
            headers={"Origin": _ORIGIN},
            json={"action": "drop_database", "confirm": True},
        )
        assert r.status_code == 400

        # 5) 정상 GET & POST -> 200 / 202 + 직후 재요청 429
        r = client.get("/api/admin/deploy")
        assert r.status_code == 200
        assert r.headers["cache-control"] == "no-store"
        assert r.json()["configured"] is True

        r = client.post(
            "/api/admin/deploy/trigger",
            headers={"Origin": _ORIGIN},
            json={"action": "deploy_only", "confirm": True},
        )
        assert r.status_code == 202
        assert r.json()["accepted"] is True

        r = client.post(
            "/api/admin/deploy/trigger",
            headers={"Origin": _ORIGIN},
            json={"action": "deploy_only", "confirm": True},
        )
        assert r.status_code == 429
        assert "Retry-After" in r.headers

    # 6) 비관리자 로그인 계정 -> 403 admin_forbidden
    user_client, user_cookie = _seed_auth_client(
        tmp_path / "user", monkeypatch, is_admin=False, transport=gh
    )
    with user_client:
        user_client.cookies.set(AUTH_COOKIE_NAME, user_cookie)
        r = user_client.get("/api/admin/deploy")
        assert r.status_code == 403
        assert r.json()["code"] == "admin_forbidden"

    # 7) 토큰 미설정 시 GET 200(configured=false), POST 503
    unconf_client, unconf_cookie = _seed_auth_client(
        tmp_path / "unconf", monkeypatch, is_admin=True, token=None
    )
    with unconf_client:
        unconf_client.cookies.set(AUTH_COOKIE_NAME, unconf_cookie)
        r = unconf_client.get("/api/admin/deploy")
        assert r.status_code == 200
        assert r.json()["configured"] is False

        r = unconf_client.post(
            "/api/admin/deploy/trigger",
            headers={"Origin": _ORIGIN},
            json={"action": "deploy_only", "confirm": True},
        )
        assert r.status_code == 503
        assert r.json()["code"] == "deploy_unconfigured"


def test_github_workflow_action_options_match_backend_whitelist() -> None:
    """GitHub Actions 워크플로우의 action 선택지와 백엔드 화이트리스트가 항상 일치해야 한다."""
    assert _WORKFLOW_PATH.is_file(), "pob-ai-upstream-deploy.yml 파일이 없습니다"
    text = _WORKFLOW_PATH.read_text(encoding="utf-8")
    for action_id in DEPLOY_ACTION_IDS:
        assert f"- {action_id}" in text, f"워크플로우 options에 {action_id} 누락"
    assert "run_compat_gate" in text
    assert "cancel-in-progress: false" in text
    assert "StrictHostKeyChecking=yes" in text
