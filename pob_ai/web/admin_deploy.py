"""관리자 페이지 수동 배포 · 업스트림 자동 동기화(GitHub Actions) 컨트롤러.

컨테이너의 read-only · non-root · cap_drop(ALL) 격리를 유지한 채
GitHub Actions `workflow_dispatch` API를 통해 배포/업스트림 동기화를 안전하게 트리거하고
실행 상태·단계별 로그 링크·열린 CDN 번역 PR 현황을 조회한다.
"""

from __future__ import annotations

from collections import deque
from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from http.client import HTTPException, HTTPSConnection
import json
import math
import os
import re
import socket
import ssl
import threading
import time
from typing import Any, Callable
from urllib.parse import quote

from .admin_update_watch import declared_poe2_revision

_GITHUB_HOST = "api.github.com"
_USER_AGENT = "PoB-AI-Admin-Deploy/1.0"
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_WORKFLOW_RE = re.compile(r"^[A-Za-z0-9_.-]+\.ya?ml$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9_./-]{1,120}$")
_SAFE_ACTOR_RE = re.compile(r"[^A-Za-z0-9._@+-]+")

_ACTIVE_RUN_STATUSES = frozenset(
    {"queued", "in_progress", "waiting", "pending", "requested"}
)

_DEFAULT_REPO = "jiwon86/AI_POB"
_DEFAULT_WORKFLOW = "pob-ai-upstream-deploy.yml"
_DEFAULT_BRANCH = "dev"
_DEFAULT_CDN_BRANCH = "auto/ko-cdn-sync"
_DEFAULT_COOLDOWN_SEC = 30
_STATUS_CACHE_TTL_SEC = 5.0
_MAX_RECENT_TRIGGERS = 10
_HTTP_TIMEOUT_SEC = 12.0


@dataclass(frozen=True)
class DeployActionSpec:
    """관리자 화면에서 허용되는 단일 배포/동기화 작업 정의."""

    id: str
    label: str
    short_label: str
    description: str
    runs_tests: bool
    deploys_server: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "shortLabel": self.short_label,
            "description": self.description,
            "runsTests": self.runs_tests,
            "deploysServer": self.deploys_server,
        }


# 허용된 워크플로우 액션 화이트리스트 (.github/workflows/pob-ai-upstream-deploy.yml과 1:1 일치)
DEPLOY_ACTIONS: tuple[DeployActionSpec, ...] = (
    DeployActionSpec(
        id="deploy_only",
        label="운영 서버 즉시 배포",
        short_label="즉시 배포",
        description="현재 dev 브랜치 최신 커밋을 오사카 운영 서버에 재빌드·배포하고 헬스체크를 확인합니다.",
        runs_tests=False,
        deploys_server=True,
    ),
    DeployActionSpec(
        id="sync_poe2_and_deploy",
        label="PoB 2 업스트림 동기화 + 배포",
        short_label="PoB 2 동기화",
        description="최신 PoB 2 업스트림 커밋을 반영하고 호환성 게이트 테스트 통과 시에만 dev 푸시 및 운영 배포를 실행합니다.",
        runs_tests=True,
        deploys_server=True,
    ),
    DeployActionSpec(
        id="merge_cdn_and_deploy",
        label="CDN 번역 PR 머지 + 배포",
        short_label="CDN 번역 반영",
        description="열려 있는 한·일 CDN 번역 PR을 검증 후 테스트 통과 시 dev에 반영하고 운영 서버에 배포합니다.",
        runs_tests=True,
        deploys_server=True,
    ),
    DeployActionSpec(
        id="full_sync_and_deploy",
        label="전체 동기화 + 테스트 + 배포",
        short_label="전체 자동 동기화",
        description="CDN 번역 PR + PoB 1/2 업스트림을 통합 점검하고 전체 호환성 테스트 통과 시에만 dev 반영 및 운영 배포를 진행합니다.",
        runs_tests=True,
        deploys_server=True,
    ),
)

DEPLOY_ACTION_IDS: frozenset[str] = frozenset(spec.id for spec in DEPLOY_ACTIONS)


class DeployError(RuntimeError):
    """배포 컨트롤러 상위 오류."""


class DeployNotConfigured(DeployError):
    """GitHub 배포 토큰 또는 필수 설정이 비어 있을 때 발생한다."""


class DeployBusy(DeployError):
    """이미 실행 중인 배포/동기화 파이프라인이 있을 때 발생한다."""

    def __init__(self, message: str, *, active_run_id: int | None = None):
        super().__init__(message)
        self.active_run_id = active_run_id


class DeployCooldown(DeployError):
    """직전 수동 실행 후 쿨다운 대기 중일 때 발생한다."""

    def __init__(self, retry_after: int):
        super().__init__(f"{retry_after}초 후에 다시 실행할 수 있습니다")
        self.retry_after = retry_after


class DeployUpstreamError(DeployError):
    """GitHub Actions API 호출이 실패했을 때 발생한다."""


# (method, path, body_bytes, headers) -> (status_code, response_bytes)
GitHubTransport = Callable[
    [str, str, bytes | None, dict[str, str]],
    tuple[int, bytes],
]


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_iso_epoch(raw: Any) -> float | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def _sanitize_actor(actor: str) -> str:
    cleaned = _SAFE_ACTOR_RE.sub("_", (actor or "").strip())
    return (cleaned[:64] or "admin").strip("_") or "admin"


def _safe_github_html_url(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    url = raw.strip()
    if url.startswith("https://github.com/"):
        return url
    return None


def _default_github_transport(
    method: str,
    path: str,
    body: bytes | None,
    headers: dict[str, str],
) -> tuple[int, bytes]:
    """고정 호스트(api.github.com)로만 HTTPS 요청을 수행한다(리다이렉트 미추적)."""
    if not path.startswith("/"):
        raise DeployUpstreamError("잘못된 GitHub API 경로입니다")
    context = ssl.create_default_context()
    try:
        with closing(
            HTTPSConnection(_GITHUB_HOST, timeout=_HTTP_TIMEOUT_SEC, context=context)
        ) as conn:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read(2 * 1024 * 1024)
            return resp.status, data
    except (OSError, HTTPException, socket.timeout, ssl.SSLError) as exc:
        raise DeployUpstreamError(f"GitHub API 연결 실패: {exc}") from exc


def _extract_github_error(status: int, raw: bytes) -> str:
    try:
        parsed = json.loads(raw.decode("utf-8", errors="replace"))
        if isinstance(parsed, dict) and isinstance(parsed.get("message"), str):
            msg = parsed["message"].strip()
            if msg:
                return f"HTTP {status} ({msg})"
    except ValueError:
        pass
    return f"HTTP {status}"


def _format_run(run: dict[str, Any], *, now_epoch: float) -> dict[str, Any]:
    status = str(run.get("status") or "unknown")
    conclusion = run.get("conclusion")
    started_at = run.get("run_started_at") or run.get("created_at")
    updated_at = run.get("updated_at")
    start_ts = _parse_iso_epoch(started_at)
    end_ts = (
        now_epoch
        if status in _ACTIVE_RUN_STATUSES
        else _parse_iso_epoch(updated_at)
    )
    duration_sec: int | None = None
    if start_ts is not None and end_ts is not None:
        duration_sec = max(0, int(round(end_ts - start_ts)))
    actor_obj = run.get("triggering_actor") or run.get("actor")
    actor_login = (
        actor_obj.get("login")
        if isinstance(actor_obj, dict) and isinstance(actor_obj.get("login"), str)
        else None
    )
    head_sha = run.get("head_sha")
    return {
        "id": int(run.get("id") or 0),
        "runNumber": int(run.get("run_number") or 0),
        "name": str(run.get("name") or ""),
        "displayTitle": str(run.get("display_title") or run.get("name") or ""),
        "event": str(run.get("event") or ""),
        "status": status,
        "conclusion": str(conclusion) if isinstance(conclusion, str) else None,
        "createdAt": run.get("created_at") if isinstance(run.get("created_at"), str) else None,
        "updatedAt": updated_at if isinstance(updated_at, str) else None,
        "runStartedAt": started_at if isinstance(started_at, str) else None,
        "durationSec": duration_sec,
        "headSha": str(head_sha) if isinstance(head_sha, str) else None,
        "actor": actor_login,
        "htmlUrl": _safe_github_html_url(run.get("html_url")),
    }


def _format_jobs(payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw_jobs = payload.get("jobs")
    if not isinstance(raw_jobs, list):
        return []
    jobs: list[dict[str, Any]] = []
    for job in raw_jobs[:8]:
        if not isinstance(job, dict):
            continue
        raw_steps = job.get("steps")
        steps: list[dict[str, Any]] = []
        if isinstance(raw_steps, list):
            for step in raw_steps[:40]:
                if not isinstance(step, dict):
                    continue
                steps.append(
                    {
                        "number": int(step.get("number") or 0),
                        "name": str(step.get("name") or ""),
                        "status": str(step.get("status") or "queued"),
                        "conclusion": (
                            str(step["conclusion"])
                            if isinstance(step.get("conclusion"), str)
                            else None
                        ),
                        "startedAt": (
                            step["started_at"]
                            if isinstance(step.get("started_at"), str)
                            else None
                        ),
                        "completedAt": (
                            step["completed_at"]
                            if isinstance(step.get("completed_at"), str)
                            else None
                        ),
                    }
                )
        jobs.append(
            {
                "id": int(job.get("id") or 0),
                "name": str(job.get("name") or ""),
                "status": str(job.get("status") or "queued"),
                "conclusion": (
                    str(job["conclusion"])
                    if isinstance(job.get("conclusion"), str)
                    else None
                ),
                "startedAt": (
                    job["started_at"]
                    if isinstance(job.get("started_at"), str)
                    else None
                ),
                "completedAt": (
                    job["completed_at"]
                    if isinstance(job.get("completed_at"), str)
                    else None
                ),
                "htmlUrl": _safe_github_html_url(job.get("html_url")),
                "steps": steps,
            }
        )
    return jobs


def _format_open_pr(items: Any) -> dict[str, Any] | None:
    if not isinstance(items, list) or not items:
        return None
    pr = items[0]
    if not isinstance(pr, dict):
        return None
    head = pr.get("head")
    head_sha = (
        str(head["sha"])
        if isinstance(head, dict) and isinstance(head.get("sha"), str)
        else None
    )
    return {
        "number": int(pr.get("number") or 0),
        "title": str(pr.get("title") or ""),
        "headSha": head_sha,
        "isDraft": bool(pr.get("draft")),
        "updatedAt": (
            pr["updated_at"] if isinstance(pr.get("updated_at"), str) else None
        ),
        "htmlUrl": _safe_github_html_url(pr.get("html_url")),
    }


class AdminDeployController:
    """GitHub Actions 기반 운영 배포 및 업스트림 동기화 제어기."""

    def __init__(
        self,
        *,
        token: str | None,
        repo: str = _DEFAULT_REPO,
        workflow: str = _DEFAULT_WORKFLOW,
        branch: str = _DEFAULT_BRANCH,
        cdn_branch: str = _DEFAULT_CDN_BRANCH,
        cooldown_sec: int = _DEFAULT_COOLDOWN_SEC,
        cache_ttl_sec: float = _STATUS_CACHE_TTL_SEC,
        transport: GitHubTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self._token = (token or "").strip() or None
        self.repo = (repo or _DEFAULT_REPO).strip()
        self.workflow = (workflow or _DEFAULT_WORKFLOW).strip()
        self.branch = (branch or _DEFAULT_BRANCH).strip()
        self.cdn_branch = (cdn_branch or _DEFAULT_CDN_BRANCH).strip()
        self.cooldown_sec = max(5, min(600, int(cooldown_sec)))
        self.cache_ttl_sec = max(0.0, float(cache_ttl_sec))
        self._transport = transport or _default_github_transport
        self._clock = clock
        self._wall_clock = wall_clock

        self._config_error = self._validate_config()
        self._lock = threading.Lock()
        self._dispatching = False
        self._last_trigger_mono: float | None = None
        self._cached_at_mono: float | None = None
        self._cached_payload: dict[str, Any] | None = None
        self._recent_triggers: deque[dict[str, str]] = deque(
            maxlen=_MAX_RECENT_TRIGGERS
        )

    @classmethod
    def from_env(
        cls, *, transport: GitHubTransport | None = None
    ) -> AdminDeployController:
        raw_cooldown = os.getenv("POB_ADMIN_DEPLOY_COOLDOWN_SEC", "").strip()
        try:
            cooldown = int(raw_cooldown) if raw_cooldown else _DEFAULT_COOLDOWN_SEC
        except ValueError:
            cooldown = _DEFAULT_COOLDOWN_SEC
        return cls(
            token=os.getenv("POB_ADMIN_DEPLOY_GITHUB_TOKEN"),
            repo=os.getenv("POB_ADMIN_DEPLOY_REPO", _DEFAULT_REPO),
            workflow=os.getenv("POB_ADMIN_DEPLOY_WORKFLOW", _DEFAULT_WORKFLOW),
            branch=os.getenv("POB_ADMIN_DEPLOY_BRANCH", _DEFAULT_BRANCH),
            cdn_branch=os.getenv("POB_ADMIN_DEPLOY_CDN_BRANCH", _DEFAULT_CDN_BRANCH),
            cooldown_sec=cooldown,
            transport=transport,
        )

    def _validate_config(self) -> str | None:
        if not _REPO_RE.fullmatch(self.repo):
            return f"POB_ADMIN_DEPLOY_REPO 형식이 올바르지 않습니다: {self.repo!r}"
        if not _WORKFLOW_RE.fullmatch(self.workflow):
            return (
                f"POB_ADMIN_DEPLOY_WORKFLOW 파일명이 올바르지 않습니다: {self.workflow!r}"
            )
        if not _BRANCH_RE.fullmatch(self.branch):
            return f"POB_ADMIN_DEPLOY_BRANCH 형식이 올바르지 않습니다: {self.branch!r}"
        if not _BRANCH_RE.fullmatch(self.cdn_branch):
            return (
                f"POB_ADMIN_DEPLOY_CDN_BRANCH 형식이 올바르지 않습니다: {self.cdn_branch!r}"
            )
        return None

    @property
    def configured(self) -> bool:
        return self._token is not None and self._config_error is None

    @property
    def workflow_url(self) -> str:
        if self._config_error is not None:
            return "https://github.com/"
        return (
            f"https://github.com/{self.repo}/actions/workflows/"
            f"{quote(self.workflow, safe='.-_')}"
        )

    def _cooldown_remaining_locked(self) -> int:
        if self._last_trigger_mono is None:
            return 0
        elapsed = self._clock() - self._last_trigger_mono
        remaining = self.cooldown_sec - elapsed
        return max(0, int(math.ceil(remaining))) if remaining > 0 else 0

    def _headers(self, *, has_body: bool = False) -> dict[str, str]:
        if not self._token:
            raise DeployNotConfigured(
                "배포 자동화 토큰(POB_ADMIN_DEPLOY_GITHUB_TOKEN)이 서버에 설정되지 않았습니다"
            )
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": _USER_AGENT,
        }
        if has_body:
            headers["Content-Type"] = "application/json"
        return headers

    def _github_get_json(self, path: str) -> Any:
        status, raw = self._transport("GET", path, None, self._headers())
        if status == 404:
            return None
        if status < 200 or status >= 300:
            raise DeployUpstreamError(_extract_github_error(status, raw))
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise DeployUpstreamError(f"GitHub JSON 응답 파싱 실패: {exc}") from exc

    def _base_payload(
        self, *, cooldown_remaining: int, recent_triggers: list[dict[str, str]]
    ) -> dict[str, Any]:
        return {
            "configured": self.configured,
            "configError": self._config_error,
            "repo": self.repo,
            "workflow": self.workflow,
            "branch": self.branch,
            "workflowUrl": self.workflow_url,
            "cooldownSec": self.cooldown_sec,
            "cooldownRemainingSec": cooldown_remaining,
            "actions": [spec.to_dict() for spec in DEPLOY_ACTIONS],
            "fetchedAt": None,
            "fetchError": None,
            "deployed": {
                "poe2Revision": declared_poe2_revision(),
            },
            "openCdnPr": None,
            "activeRun": None,
            "runs": [],
            "recentTriggers": recent_triggers,
        }

    def status(self, *, force: bool = False) -> dict[str, Any]:
        """배포 워크플로우 최근 실행 내역·활성 작업·열린 CDN 번역 PR 상태를 반환한다."""
        with self._lock:
            cooldown_rem = self._cooldown_remaining_locked()
            recent_triggers = list(self._recent_triggers)
            if not self.configured:
                return self._base_payload(
                    cooldown_remaining=cooldown_rem,
                    recent_triggers=recent_triggers,
                )
            if (
                not force
                and self._cached_payload is not None
                and self._cached_at_mono is not None
                and (self._clock() - self._cached_at_mono) < self.cache_ttl_sec
            ):
                cached = deepcopy(self._cached_payload)
                cached["cooldownRemainingSec"] = cooldown_rem
                cached["recentTriggers"] = recent_triggers
                return cached

        payload = self._base_payload(
            cooldown_remaining=cooldown_rem,
            recent_triggers=recent_triggers,
        )
        now_epoch = self._wall_clock()
        workflow_q = quote(self.workflow, safe=".-_")
        owner = self.repo.split("/", 1)[0]
        runs_path = (
            f"/repos/{self.repo}/actions/workflows/{workflow_q}/runs?per_page=8"
        )
        prs_path = (
            f"/repos/{self.repo}/pulls?state=open"
            f"&base={quote(self.branch, safe='')}"
            f"&head={quote(f'{owner}:{self.cdn_branch}', safe='')}"
            "&per_page=3"
        )

        fetch_errors: list[str] = []
        runs_data: Any = None
        try:
            runs_data = self._github_get_json(runs_path)
        except DeployUpstreamError as exc:
            fetch_errors.append(f"워크플로우 이력 조회 실패: {exc}")

        raw_runs_obj = runs_data.get("workflow_runs") if isinstance(runs_data, dict) else None
        raw_runs: list[Any] = raw_runs_obj if isinstance(raw_runs_obj, list) else []
        formatted_runs = [
            _format_run(r, now_epoch=now_epoch)
            for r in raw_runs[:8]
            if isinstance(r, dict)
        ]
        payload["runs"] = formatted_runs

        active_run = next(
            (r for r in formatted_runs if r["status"] in _ACTIVE_RUN_STATUSES),
            None,
        )
        if active_run is not None and active_run["id"] > 0:
            active_detail = dict(active_run)
            try:
                jobs_data = self._github_get_json(
                    f"/repos/{self.repo}/actions/runs/{active_run['id']}/jobs?per_page=10"
                )
                active_detail["jobs"] = (
                    _format_jobs(jobs_data) if isinstance(jobs_data, dict) else []
                )
            except DeployUpstreamError as exc:
                active_detail["jobs"] = []
                fetch_errors.append(f"실행 단계 조회 실패: {exc}")
            payload["activeRun"] = active_detail

        try:
            prs_data = self._github_get_json(prs_path)
            payload["openCdnPr"] = _format_open_pr(prs_data)
        except DeployUpstreamError as exc:
            fetch_errors.append(f"CDN PR 조회 실패: {exc}")

        payload["fetchedAt"] = _iso_now()
        payload["fetchError"] = " · ".join(fetch_errors) if fetch_errors else None

        with self._lock:
            payload["cooldownRemainingSec"] = self._cooldown_remaining_locked()
            payload["recentTriggers"] = list(self._recent_triggers)
            if not fetch_errors:
                self._cached_payload = deepcopy(payload)
                self._cached_at_mono = self._clock()
        return payload

    def trigger(self, action: str, *, actor_email: str) -> dict[str, Any]:
        """허용된 배포/동기화 액션을 GitHub Actions workflow_dispatch로 안전하게 실행한다."""
        if not self.configured:
            detail = (
                self._config_error
                or "배포 자동화 토큰(POB_ADMIN_DEPLOY_GITHUB_TOKEN)이 서버에 설정되지 않았습니다"
            )
            raise DeployNotConfigured(detail)
        if action not in DEPLOY_ACTION_IDS:
            allowed = ", ".join(sorted(DEPLOY_ACTION_IDS))
            raise ValueError(f"허용되지 않은 배포 액션입니다({action!r}). 허용값: {allowed}")

        with self._lock:
            if self._dispatching:
                raise DeployBusy("이미 배포 실행 요청을 처리하고 있습니다")
            cooldown_rem = self._cooldown_remaining_locked()
            if cooldown_rem > 0:
                raise DeployCooldown(cooldown_rem)
            self._dispatching = True

        try:
            # 1) GitHub Actions에서 동일 워크플로우가 이미 실행 중인지 확인하여 중복 실행 차단
            workflow_q = quote(self.workflow, safe=".-_")
            runs_data = self._github_get_json(
                f"/repos/{self.repo}/actions/workflows/{workflow_q}/runs?per_page=5"
            )
            if isinstance(runs_data, dict) and isinstance(
                runs_data.get("workflow_runs"), list
            ):
                for raw in runs_data["workflow_runs"]:
                    if (
                        isinstance(raw, dict)
                        and str(raw.get("status") or "") in _ACTIVE_RUN_STATUSES
                    ):
                        run_id = int(raw.get("id") or 0) or None
                        raise DeployBusy(
                            "이미 배포 또는 동기화 파이프라인이 실행 중입니다. 완료 후 다시 시도하세요.",
                            active_run_id=run_id,
                        )

            # 2) workflow_dispatch 호출
            safe_actor = _sanitize_actor(actor_email)
            dispatch_body = json.dumps(
                {
                    "ref": self.branch,
                    "inputs": {
                        "action": action,
                        "triggered_by": safe_actor,
                    },
                },
                ensure_ascii=False,
            ).encode("utf-8")
            status, raw = self._transport(
                "POST",
                f"/repos/{self.repo}/actions/workflows/{workflow_q}/dispatches",
                dispatch_body,
                self._headers(has_body=True),
            )
            if status != 204:
                raise DeployUpstreamError(
                    f"GitHub Actions 실행 요청 실패: {_extract_github_error(status, raw)}"
                )

            triggered_at = _iso_now()
            with self._lock:
                self._last_trigger_mono = self._clock()
                self._cached_payload = None
                self._cached_at_mono = None
                self._recent_triggers.appendleft(
                    {
                        "triggeredAt": triggered_at,
                        "action": action,
                        "actor": safe_actor,
                        "branch": self.branch,
                    }
                )
                next_cooldown = self._cooldown_remaining_locked()

            return {
                "accepted": True,
                "action": action,
                "branch": self.branch,
                "triggeredBy": safe_actor,
                "triggeredAt": triggered_at,
                "cooldownRemainingSec": next_cooldown,
                "workflowUrl": self.workflow_url,
            }
        finally:
            with self._lock:
                self._dispatching = False
