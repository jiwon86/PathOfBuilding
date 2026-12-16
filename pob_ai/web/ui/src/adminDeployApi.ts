// 관리자 대시보드 수동 배포 · 업스트림 자동 동기화 API 클라이언트 및 순수 상태/포맷 헬퍼

import { ApiError } from "./api.ts";

export type AdminDeployActionId =
  | "deploy_only"
  | "sync_poe2_and_deploy"
  | "merge_cdn_and_deploy"
  | "full_sync_and_deploy";

export interface AdminDeployActionSpec {
  id: AdminDeployActionId;
  label: string;
  shortLabel: string;
  description: string;
  runsTests: boolean;
  deploysServer: boolean;
}

export interface AdminDeployStep {
  number: number;
  name: string;
  status: string; // queued | in_progress | completed
  conclusion: string | null; // success | failure | skipped | cancelled | null
  startedAt: string | null;
  completedAt: string | null;
}

export interface AdminDeployJob {
  id: number;
  name: string;
  status: string;
  conclusion: string | null;
  startedAt: string | null;
  completedAt: string | null;
  htmlUrl: string | null;
  steps: AdminDeployStep[];
}

export interface AdminDeployRun {
  id: number;
  runNumber: number;
  name: string;
  displayTitle: string;
  event: string; // workflow_dispatch | schedule | ...
  status: string; // queued | in_progress | waiting | pending | requested | completed
  conclusion: string | null; // success | failure | cancelled | skipped | timed_out | action_required | null
  createdAt: string | null;
  updatedAt: string | null;
  runStartedAt: string | null;
  durationSec: number | null;
  headSha: string | null;
  actor: string | null;
  htmlUrl: string | null;
  jobs?: AdminDeployJob[];
}

export interface AdminDeployOpenPr {
  number: number;
  title: string;
  headSha: string | null;
  isDraft: boolean;
  updatedAt: string | null;
  htmlUrl: string | null;
}

export interface AdminDeployTriggerRecord {
  triggeredAt: string;
  action: AdminDeployActionId;
  actor: string;
  branch: string;
}

export interface AdminDeployStatusResponse {
  configured: boolean;
  configError: string | null;
  repo: string;
  workflow: string;
  branch: string;
  workflowUrl: string;
  cooldownSec: number;
  cooldownRemainingSec: number;
  actions: AdminDeployActionSpec[];
  fetchedAt: string | null;
  fetchError: string | null;
  deployed: {
    poe2Revision: string | null;
  };
  openCdnPr: AdminDeployOpenPr | null;
  activeRun: AdminDeployRun | null;
  runs: AdminDeployRun[];
  recentTriggers: AdminDeployTriggerRecord[];
}

export interface AdminDeployTriggerResponse {
  accepted: boolean;
  action: AdminDeployActionId;
  branch: string;
  triggeredBy: string;
  triggeredAt: string;
  cooldownRemainingSec: number;
  workflowUrl: string;
}

export type AdminDeployTone = "is-ok" | "is-warn" | "is-err" | "is-info" | "is-idle";

export interface AwaitingDeployRun {
  action: AdminDeployActionId;
  triggeredAtMs: number;
  lastKnownRunId: number | null;
}

export interface DeployPollTransition {
  completedRun: AdminDeployRun | null;
  clearAwaiting: boolean;
  timedOutAwaiting: boolean;
}

export const DEPLOY_POLL_INTERVAL_MS = 5000;
export const DEPLOY_AWAITING_TIMEOUT_MS = 45000;

// GitHub Actions 진행 중 상태 집합(백엔드 _ACTIVE_RUN_STATUSES와 1:1 일치)
export const ACTIVE_DEPLOY_RUN_STATUSES: ReadonlySet<string> = new Set([
  "queued",
  "in_progress",
  "waiting",
  "pending",
  "requested",
]);

// 초기 로딩 중이거나 응답 전 기본 버튼 목록으로 사용할 액션 명세
export const DEFAULT_ADMIN_DEPLOY_ACTIONS: readonly AdminDeployActionSpec[] = [
  {
    id: "deploy_only",
    label: "운영 서버 즉시 배포",
    shortLabel: "즉시 배포",
    description:
      "현재 dev 브랜치 최신 커밋을 오사카 운영 서버에 재빌드·배포하고 헬스체크를 확인합니다.",
    runsTests: false,
    deploysServer: true,
  },
  {
    id: "sync_poe2_and_deploy",
    label: "PoB 2 업스트림 동기화 + 배포",
    shortLabel: "PoB 2 동기화",
    description:
      "최신 PoB 2 업스트림 커밋을 반영하고 호환성 게이트 테스트 통과 시에만 dev 푸시 및 운영 배포를 실행합니다.",
    runsTests: true,
    deploysServer: true,
  },
  {
    id: "merge_cdn_and_deploy",
    label: "CDN 번역 PR 머지 + 배포",
    shortLabel: "CDN 번역 반영",
    description:
      "열려 있는 한·일 CDN 번역 PR을 검증 후 테스트 통과 시 dev에 반영하고 운영 서버에 배포합니다.",
    runsTests: true,
    deploysServer: true,
  },
  {
    id: "full_sync_and_deploy",
    label: "전체 동기화 + 테스트 + 배포",
    shortLabel: "전체 자동 동기화",
    description:
      "CDN 번역 PR + PoB 1/2 업스트림을 통합 점검하고 전체 호환성 테스트 통과 시에만 dev 반영 및 운영 배포를 진행합니다.",
    runsTests: true,
    deploysServer: true,
  },
];

// 컨테이너 재기동 중 역방향 프록시/엣지가 반환할 수 있는 일시적 게이트웨이 상태 코드
const TRANSIENT_RESTART_STATUSES: ReadonlySet<number> = new Set([
  502, 503, 504, 520, 521, 522, 523, 524,
]);

/** GitHub 도메인(https://github.com/...) 링크만 안전하게 허용한다. */
export function isSafeGithubUrl(url: string | null | undefined): url is string {
  if (typeof url !== "string") return false;
  const trimmed = url.trim();
  if (!trimmed.startsWith("https://github.com/")) return false;
  if (/[\s\u0000-\u001f]/.test(trimmed)) return false;
  try {
    const parsed = new URL(trimmed);
    return (
      parsed.protocol === "https:" &&
      parsed.hostname === "github.com" &&
      !parsed.username &&
      !parsed.password &&
      parsed.pathname.length > 1
    );
  } catch {
    return false;
  }
}

/** 실행 객체가 현재 대기·실행 중인 활성 상태인지 판별한다. */
export function isActiveDeployRun(
  run: Pick<AdminDeployRun, "status"> | null | undefined,
): boolean {
  if (!run || typeof run.status !== "string") return false;
  return ACTIVE_DEPLOY_RUN_STATUSES.has(run.status);
}

/**
 * 배포 진행 중 OCI 컨테이너 재기동으로 발생한 일시적 연결 끊김/게이트웨이 오류인지 판별한다.
 * 인증(401)·권한(403)·미설정(deploy_unconfigured)·클라이언트 오류는 절대 일시 오류로 삼키지 않는다.
 */
export function isTransientRestartError(err: unknown): boolean {
  if (err instanceof ApiError) {
    if (err.code === "deploy_unconfigured") return false;
    if (err.code === "invalid_json_response") return true;
    return TRANSIENT_RESTART_STATUSES.has(err.status);
  }
  // 브라우저 fetch의 네트워크 단절(Failed to fetch / Load failed 등)은 TypeError로 발생한다.
  if (err instanceof TypeError) {
    return true;
  }
  return false;
}

/** 소요 시간(초)을 운영자 대시보드용 간결 표기(예: 45s, 2m 15s, 1h 4m)로 변환한다. */
export function formatDeployDuration(sec: number | null | undefined): string {
  if (sec === null || sec === undefined || !Number.isFinite(sec) || sec < 0) {
    return "-";
  }
  const total = Math.round(sec);
  if (total < 60) return `${total}s`;
  const mins = Math.floor(total / 60);
  const remSec = total % 60;
  if (mins < 60) return `${mins}m ${remSec}s`;
  const hours = Math.floor(mins / 60);
  const remMin = mins % 60;
  return `${hours}h ${remMin}m`;
}

/** ISO 타임스탬프를 KST 기준 MM-DD HH:mm 형식으로 변환한다. */
export function formatDeployTimeKo(
  iso: string | null | undefined,
  timeZone = "Asia/Seoul",
): string {
  if (!iso) return "-";
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "-";
  try {
    const parts = new Intl.DateTimeFormat("en-GB", {
      timeZone,
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).formatToParts(new Date(ms));
    const map: Record<string, string> = {};
    for (const p of parts) {
      if (p.type !== "literal") map[p.type] = p.value;
    }
    if (map.month && map.day && map.hour && map.minute) {
      const hour = map.hour === "24" ? "00" : map.hour;
      return `${map.month}-${map.day} ${hour}:${map.minute}`;
    }
  } catch {
    // 타임존 미지원 환경에서는 기본 로캘 문자열로 폴백한다.
  }
  return new Date(ms).toLocaleString("ko-KR", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

/** ISO 타임스탬프를 현재 시각 기준 한국어 상대 시각으로 변환한다. */
export function formatDeployRelativeTime(
  iso: string | null | undefined,
  nowMs = Date.now(),
): string {
  if (!iso) return "";
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "";
  const diffSec = Math.max(0, Math.floor((nowMs - ms) / 1000));
  if (diffSec < 60) return "방금 전";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}분 전`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}시간 전`;
  return `${Math.floor(diffSec / 86400)}일 전`;
}

/** 커밋 SHA를 7자리 단축 표기로 자른다. */
export function formatShortSha(sha: string | null | undefined): string {
  if (!sha || !sha.trim()) return "-";
  return sha.trim().slice(0, 7);
}

/** 워크플로우 실행 상태·결론에 대응하는 한글 배지 문구와 톤을 반환한다. */
export function getRunStatusBadge(
  run: Pick<AdminDeployRun, "status" | "conclusion">,
): { label: string; tone: AdminDeployTone } {
  if (isActiveDeployRun(run)) {
    if (run.status === "in_progress") {
      return { label: "진행 중", tone: "is-warn" };
    }
    if (run.status === "queued") {
      return { label: "대기 중", tone: "is-info" };
    }
    return { label: "준비 중", tone: "is-info" };
  }
  switch (run.conclusion) {
    case "success":
      return { label: "성공", tone: "is-ok" };
    case "failure":
      return { label: "실패", tone: "is-err" };
    case "timed_out":
      return { label: "시간 초과", tone: "is-err" };
    case "cancelled":
      return { label: "취소됨", tone: "is-idle" };
    case "skipped":
      return { label: "건너뜀", tone: "is-idle" };
    case "action_required":
      return { label: "확인 필요", tone: "is-warn" };
    default:
      return { label: "완료", tone: "is-idle" };
  }
}

/** GitHub Actions 트리거 이벤트를 운영자용 한글 라벨로 변환한다. */
export function getTriggerEventLabel(event: string | null | undefined): string {
  switch (event) {
    case "workflow_dispatch":
      return "수동";
    case "schedule":
      return "6h 자동";
    case "push":
      return "푸시";
    case "pull_request":
      return "PR";
    default:
      return event && event.trim() ? event : "-";
  }
}

/** 액션 ID에 대응하는 짧은 한글 라벨을 찾는다. */
export function getDeployActionShortLabel(
  actionId: AdminDeployActionId,
  actions: readonly AdminDeployActionSpec[] = DEFAULT_ADMIN_DEPLOY_ACTIONS,
): string {
  const found = actions.find((item) => item.id === actionId);
  if (found) return found.shortLabel;
  const fallback = DEFAULT_ADMIN_DEPLOY_ACTIONS.find((item) => item.id === actionId);
  return fallback ? fallback.shortLabel : actionId;
}

/** 현재 업스트림/PR 감지 상태에 따라 추천 배지를 표시할 액션 ID 집합을 계산한다. */
export function getRecommendedActions(opts: {
  poe2UpdateAvailable?: boolean;
  poe1UpdateAvailable?: boolean;
  openCdnPr: AdminDeployOpenPr | null;
}): Set<AdminDeployActionId> {
  const result = new Set<AdminDeployActionId>();
  if (opts.poe2UpdateAvailable) {
    result.add("sync_poe2_and_deploy");
  }
  if (opts.openCdnPr !== null) {
    result.add("merge_cdn_and_deploy");
  }
  if (opts.poe1UpdateAvailable) {
    result.add("full_sync_and_deploy");
  }
  return result;
}

/** 2단계 인라인 확인 박스에 표시할 작업별 핵심 안내 문구를 구성한다. */
export function getActionConfirmSummary(action: AdminDeployActionSpec): {
  headline: string;
  points: string[];
  caution: string;
} {
  if (action.id === "deploy_only") {
    return {
      headline: "테스트 없이 dev 최신 커밋을 즉시 재빌드 · 재기동 시 2~5초 일시 중단",
      points: [
        "호환성 테스트 게이트를 건너뛰고 dev 브랜치 최신 커밋을 오사카 운영 서버에 바로 반영합니다.",
        "컨테이너 재기동 중 약 2~5초간 일시 중단이 발생할 수 있으며, 기동 후 헬스체크가 자동 검증됩니다.",
      ],
      caution: "코드·데이터 변경이 사전에 검증된 경우에만 즉시 배포를 사용하세요.",
    };
  }
  if (action.id === "sync_poe2_and_deploy") {
    return {
      headline: "테스트 통과 시에만 dev 반영 및 배포 (PoB 2 업스트림 동기화)",
      points: [
        "최신 PoB 2 업스트림 커밋을 가져와 DB/스킬·아이템 호환성 테스트를 실행합니다.",
        "테스트에 실패하면 dev 브랜치와 운영 서버는 변경되지 않으며 실패 로그만 남습니다.",
      ],
      caution: "테스트 통과 후 운영 서버 컨테이너 재기동 시 2~5초간 일시 중단이 발생합니다.",
    };
  }
  if (action.id === "merge_cdn_and_deploy") {
    return {
      headline: "테스트 통과 시에만 dev 반영 및 배포 (CDN 번역 PR 머지)",
      points: [
        "열려 있는 한·일 CDN 번역 PR을 검증하고 호환성 테스트를 실행합니다.",
        "테스트 통과 시에만 PR이 dev에 반영되고 오사카 운영 서버 배포로 이어집니다.",
      ],
      caution: "열려 있는 CDN 번역 PR이 없거나 충돌이 있으면 배포 없이 종료됩니다.",
    };
  }
  return {
    headline: "테스트 통과 시에만 dev 반영 및 배포 (CDN PR + PoB 1/2 통합 동기화)",
    points: [
      "CDN 번역 PR과 PoB 1/2 업스트림 변경을 순서대로 점검한 뒤 전체 호환성 테스트를 실행합니다.",
      "모든 게이트 테스트를 통과한 경우에만 dev 푸시 및 오사카 운영 서버 배포가 진행됩니다.",
    ],
    caution: "작업량이 가장 많아 완료까지 수 분이 걸릴 수 있으며, 배포 단계에서 2~5초간 일시 중단됩니다.",
  };
}

/**
 * 폴링 응답을 직전 상태(활성 실행/실행 대기)와 비교하여
 * 완료 감지·대기 해제·타임아웃 여부를 순수하게 계산한다.
 */
export function resolveDeployPollTransition(opts: {
  prevActiveRun: AdminDeployRun | null;
  awaiting: AwaitingDeployRun | null;
  nextStatus: AdminDeployStatusResponse;
  nowMs?: number;
  awaitingTimeoutMs?: number;
}): DeployPollTransition {
  const {
    prevActiveRun,
    awaiting,
    nextStatus,
    nowMs = Date.now(),
    awaitingTimeoutMs = DEPLOY_AWAITING_TIMEOUT_MS,
  } = opts;

  // 1) 직전에 추적 중이던 활성 실행이 끝났는지 확인한다.
  if (prevActiveRun !== null) {
    if (nextStatus.activeRun !== null && nextStatus.activeRun.id === prevActiveRun.id) {
      return { completedRun: null, clearAwaiting: true, timedOutAwaiting: false };
    }
    const matched = nextStatus.runs.find((r) => r.id === prevActiveRun.id);
    if (matched && !isActiveDeployRun(matched)) {
      return { completedRun: matched, clearAwaiting: true, timedOutAwaiting: false };
    }
    if (nextStatus.activeRun === null) {
      // 목록에서 밀려났거나 즉시 종료된 경우 직전 실행을 완료 상태로 간주한다.
      return {
        completedRun: {
          ...prevActiveRun,
          status: "completed",
          conclusion: prevActiveRun.conclusion ?? "success",
        },
        clearAwaiting: true,
        timedOutAwaiting: false,
      };
    }
    return { completedRun: null, clearAwaiting: true, timedOutAwaiting: false };
  }

  // 2) 수동 트리거 직후(202 Accepted) GitHub 목록에 새 실행이 등록되기를 기다리는 구간 처리
  if (awaiting !== null) {
    if (nextStatus.activeRun !== null) {
      return { completedRun: null, clearAwaiting: true, timedOutAwaiting: false };
    }
    // 매우 빠르게 종료되어 활성 상태를 거치지 않고 완료 목록에 바로 나타난 신규 실행 탐지
    const clockSkewToleranceMs = 15_000;
    const fastCompleted = nextStatus.runs.find((r) => {
      if (isActiveDeployRun(r)) return false;
      if (awaiting.lastKnownRunId !== null && r.id === awaiting.lastKnownRunId) return false;
      if (r.event && r.event !== "workflow_dispatch") return false;
      const startedMs = Date.parse(r.createdAt ?? r.runStartedAt ?? "");
      return Number.isFinite(startedMs) && startedMs >= awaiting.triggeredAtMs - clockSkewToleranceMs;
    });
    if (fastCompleted) {
      return { completedRun: fastCompleted, clearAwaiting: true, timedOutAwaiting: false };
    }
    if (nowMs - awaiting.triggeredAtMs >= awaitingTimeoutMs) {
      return { completedRun: null, clearAwaiting: true, timedOutAwaiting: true };
    }
  }

  return { completedRun: null, clearAwaiting: false, timedOutAwaiting: false };
}

/** 수동 실행 요청 실패(ApiError 등)를 운영자 안내 문구와 후속 동작으로 변환한다. */
export function formatDeployActionError(err: unknown): {
  tone: "warn" | "err";
  message: string;
  retryAfterSec?: number;
  refreshStatus?: boolean;
} {
  if (err instanceof ApiError) {
    if (err.status === 409 || err.code === "deploy_busy") {
      return {
        tone: "warn",
        message:
          err.message ||
          "이미 배포 또는 동기화 파이프라인이 실행 중입니다. 현재 진행 상태를 불러옵니다.",
        refreshStatus: true,
      };
    }
    if (err.status === 429 || err.code === "deploy_cooldown") {
      const retry =
        typeof err.retryAfter === "number" && err.retryAfter > 0
          ? Math.ceil(err.retryAfter)
          : 30;
      return {
        tone: "warn",
        message: `재실행 쿨다운 대기 중입니다 (${retry}초 후 다시 시도 가능).`,
        retryAfterSec: retry,
      };
    }
    if (err.status === 503 || err.code === "deploy_unconfigured") {
      return {
        tone: "err",
        message:
          err.message ||
          "배포 자동화 토큰(POB_ADMIN_DEPLOY_GITHUB_TOKEN)이 서버에 설정되지 않았습니다.",
      };
    }
    if (err.status === 502) {
      return {
        tone: "err",
        message:
          err.message ||
          "GitHub Actions 실행 요청에 실패했습니다. 토큰 권한과 네트워크 상태를 확인하세요.",
      };
    }
    if (err.status === 403) {
      return {
        tone: "err",
        message:
          err.message ||
          "요청 출처 또는 관리자 보안 검증에 실패했습니다. 페이지를 새로고침한 뒤 다시 시도하세요.",
      };
    }
    if (err.status === 400) {
      return {
        tone: "err",
        message: err.message || "배포 요청 값이 올바르지 않습니다.",
      };
    }
    return {
      tone: "err",
      message: err.message || `배포 요청에 실패했습니다 (HTTP ${err.status}).`,
    };
  }
  return {
    tone: "err",
    message:
      err instanceof Error && err.message
        ? err.message
        : "배포 요청 중 알 수 없는 오류가 발생했습니다.",
  };
}

/** 관리자 배포 API 공통 JSON 요청 헬퍼(오류 JSON·Retry-After·비JSON HTML 응답 모두 처리) */
async function requestDeployJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    credentials: "same-origin",
    cache: "no-store",
    ...init,
  });

  if (!res.ok) {
    const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    const headerRetry = Number(res.headers.get("Retry-After") ?? "");
    const bodyRetry =
      typeof data.retryAfter === "number"
        ? data.retryAfter
        : typeof data.retry_after === "number"
          ? data.retry_after
          : NaN;
    const retryAfter = Number.isFinite(bodyRetry)
      ? bodyRetry
      : Number.isFinite(headerRetry) && headerRetry > 0
        ? headerRetry
        : undefined;
    throw new ApiError(
      typeof data.error === "string" && data.error.trim()
        ? data.error
        : `배포 API 요청 실패 (HTTP ${res.status})`,
      res.status,
      typeof data.code === "string" ? data.code : undefined,
      data.details && typeof data.details === "object"
        ? (data.details as Record<string, unknown>)
        : undefined,
      retryAfter,
      undefined,
      data.params && typeof data.params === "object"
        ? (data.params as Record<string, unknown>)
        : undefined,
      typeof data.traceId === "string" && data.traceId.trim()
        ? data.traceId.trim()
        : undefined,
    );
  }

  try {
    return (await res.json()) as T;
  } catch {
    throw new ApiError(
      "서버가 예상하지 못한 비JSON 응답을 반환했습니다.",
      res.status,
      "invalid_json_response",
    );
  }
}

/** 운영 배포 · 업스트림 자동화 워크플로우 현황과 열린 CDN PR 상태를 조회한다. */
export function fetchAdminDeployStatus(
  refresh = false,
  signal?: AbortSignal,
): Promise<AdminDeployStatusResponse> {
  const url = refresh ? "/api/admin/deploy?refresh=1" : "/api/admin/deploy";
  return requestDeployJson<AdminDeployStatusResponse>(url, signal ? { signal } : undefined);
}

/** 2단계 확인이 끝난 배포/동기화 액션을 GitHub Actions workflow_dispatch로 실행한다. */
export function triggerAdminDeploy(
  action: AdminDeployActionId,
): Promise<AdminDeployTriggerResponse> {
  return requestDeployJson<AdminDeployTriggerResponse>("/api/admin/deploy/trigger", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, confirm: true }),
  });
}
