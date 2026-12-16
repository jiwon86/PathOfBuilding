// 관리자 수동 배포 · 업스트림 자동화 UI 클라이언트/헬퍼/보안 불변식 테스트
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { ApiError } from "../src/api.ts";
import {
  DEFAULT_ADMIN_DEPLOY_ACTIONS,
  fetchAdminDeployStatus,
  formatDeployActionError,
  formatDeployDuration,
  formatDeployRelativeTime,
  formatDeployTimeKo,
  formatShortSha,
  getActionConfirmSummary,
  getRecommendedActions,
  getRunStatusBadge,
  getTriggerEventLabel,
  isActiveDeployRun,
  isSafeGithubUrl,
  isTransientRestartError,
  resolveDeployPollTransition,
  triggerAdminDeploy,
} from "../src/adminDeployApi.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const UI_ROOT = path.resolve(__dirname, "..");

function makeRun(overrides = {}) {
  return {
    id: 1001,
    runNumber: 42,
    name: "PoB AI Upstream & Deploy",
    displayTitle: "PoB AI Upstream & Deploy",
    event: "workflow_dispatch",
    status: "completed",
    conclusion: "success",
    createdAt: "2026-12-16T08:00:00Z",
    updatedAt: "2026-12-16T08:02:15Z",
    runStartedAt: "2026-12-16T08:00:00Z",
    durationSec: 135,
    headSha: "abcdef1234567890",
    actor: "admin-bot",
    htmlUrl: "https://github.com/jiwon86/AI_POB/actions/runs/1001",
    ...overrides,
  };
}

function makeStatus(overrides = {}) {
  return {
    configured: true,
    configError: null,
    repo: "jiwon86/AI_POB",
    workflow: "pob-ai-upstream-deploy.yml",
    branch: "dev",
    workflowUrl: "https://github.com/jiwon86/AI_POB/actions/workflows/pob-ai-upstream-deploy.yml",
    cooldownSec: 30,
    cooldownRemainingSec: 0,
    actions: [...DEFAULT_ADMIN_DEPLOY_ACTIONS],
    fetchedAt: "2026-12-16T08:03:00Z",
    fetchError: null,
    deployed: { poe2Revision: "123456789abcdef" },
    openCdnPr: null,
    activeRun: null,
    runs: [],
    recentTriggers: [],
    ...overrides,
  };
}

test("isSafeGithubUrl은 https://github.com/ 하위 정상 URL만 허용하고 위장·비보안 URL을 차단한다", () => {
  assert.equal(
    isSafeGithubUrl("https://github.com/jiwon86/AI_POB/actions/runs/999"),
    true,
  );
  assert.equal(isSafeGithubUrl("https://github.com/jiwon86/AI_POB/pull/17"), true);
  assert.equal(
    isSafeGithubUrl("https://github.com/jiwon86/AI_POB/actions/workflows/pob-ai-upstream-deploy.yml"),
    true,
  );

  // 프로토콜·호스트 위장·자격증명 주입·빈 경로를 모두 거부한다.
  for (const bad of [
    null,
    undefined,
    "",
    "https://github.com/",
    "http://github.com/jiwon86/AI_POB",
    "javascript:alert(1)",
    "data:text/html,<h1>x</h1>",
    "https://github.com.evil.com/jiwon86/AI_POB",
    "https://github.com@evil.com/jiwon86/AI_POB",
    "https://evil.com/?next=https://github.com/jiwon86/AI_POB",
    "https://github.com/jiwon86/AI_POB\nSet-Cookie: a=1",
  ]) {
    assert.equal(isSafeGithubUrl(bad), false, `차단 실패: ${String(bad)}`);
  }
});

test("소요 시간·KST 시각·상대 시각·SHA·배지·트리거 라벨 포맷터가 정확히 동작한다", () => {
  assert.equal(formatDeployDuration(0), "0s");
  assert.equal(formatDeployDuration(45), "45s");
  assert.equal(formatDeployDuration(59.7), "1m 0s");
  assert.equal(formatDeployDuration(135), "2m 15s");
  assert.equal(formatDeployDuration(3665), "1h 1m");
  assert.equal(formatDeployDuration(null), "-");
  assert.equal(formatDeployDuration(-5), "-");
  assert.equal(formatDeployDuration(Number.NaN), "-");

  assert.equal(formatDeployTimeKo("2026-12-16T08:03:19Z", "Asia/Seoul"), "12-16 17:03");
  assert.equal(formatDeployTimeKo("2026-12-16T15:05:00Z", "Asia/Seoul"), "12-17 00:05");
  assert.equal(formatDeployTimeKo(null), "-");
  assert.equal(formatDeployTimeKo("not-a-date"), "-");

  const baseNow = Date.parse("2026-12-16T08:30:00Z");
  assert.equal(formatDeployRelativeTime("2026-12-16T08:29:40Z", baseNow), "방금 전");
  assert.equal(formatDeployRelativeTime("2026-12-16T08:25:00Z", baseNow), "5분 전");
  assert.equal(formatDeployRelativeTime("2026-12-16T06:00:00Z", baseNow), "2시간 전");
  assert.equal(formatDeployRelativeTime("2026-12-14T08:00:00Z", baseNow), "2일 전");
  assert.equal(formatDeployRelativeTime(null, baseNow), "");

  assert.equal(formatShortSha("abcdef1234567890"), "abcdef1");
  assert.equal(formatShortSha(""), "-");
  assert.equal(formatShortSha(null), "-");

  assert.deepEqual(getRunStatusBadge({ status: "in_progress", conclusion: null }), {
    label: "진행 중",
    tone: "is-warn",
  });
  assert.deepEqual(getRunStatusBadge({ status: "queued", conclusion: null }), {
    label: "대기 중",
    tone: "is-info",
  });
  assert.deepEqual(getRunStatusBadge({ status: "completed", conclusion: "success" }), {
    label: "성공",
    tone: "is-ok",
  });
  assert.deepEqual(getRunStatusBadge({ status: "completed", conclusion: "failure" }), {
    label: "실패",
    tone: "is-err",
  });
  assert.deepEqual(getRunStatusBadge({ status: "completed", conclusion: "cancelled" }), {
    label: "취소됨",
    tone: "is-idle",
  });
  assert.equal(isActiveDeployRun({ status: "waiting" }), true);
  assert.equal(isActiveDeployRun({ status: "completed" }), false);

  assert.equal(getTriggerEventLabel("workflow_dispatch"), "수동");
  assert.equal(getTriggerEventLabel("schedule"), "6h 자동");
  assert.equal(getTriggerEventLabel("push"), "푸시");
  assert.equal(getTriggerEventLabel(null), "-");
});

test("추천 액션 및 2단계 확인 문구가 업스트림·CDN PR 상태에 맞춰 생성된다", () => {
  const recPoe2 = getRecommendedActions({
    poe2UpdateAvailable: true,
    poe1UpdateAvailable: false,
    openCdnPr: null,
  });
  assert.deepEqual([...recPoe2], ["sync_poe2_and_deploy"]);

  const recPr = getRecommendedActions({
    poe2UpdateAvailable: false,
    poe1UpdateAvailable: false,
    openCdnPr: {
      number: 19,
      title: "auto ko cdn sync",
      headSha: "111222333",
      isDraft: false,
      updatedAt: "2026-12-16T08:00:00Z",
      htmlUrl: "https://github.com/jiwon86/AI_POB/pull/19",
    },
  });
  assert.deepEqual([...recPr], ["merge_cdn_and_deploy"]);

  const recAll = getRecommendedActions({
    poe2UpdateAvailable: true,
    poe1UpdateAvailable: true,
    openCdnPr: {
      number: 19,
      title: "auto ko cdn sync",
      headSha: "111222333",
      isDraft: false,
      updatedAt: null,
      htmlUrl: null,
    },
  });
  assert.equal(recAll.has("sync_poe2_and_deploy"), true);
  assert.equal(recAll.has("merge_cdn_and_deploy"), true);
  assert.equal(recAll.has("full_sync_and_deploy"), true);

  const deployOnlyConfirm = getActionConfirmSummary(DEFAULT_ADMIN_DEPLOY_ACTIONS[0]);
  assert.match(deployOnlyConfirm.headline, /테스트 없이/);
  assert.match(deployOnlyConfirm.headline, /2~5초/);

  for (const syncAction of DEFAULT_ADMIN_DEPLOY_ACTIONS.slice(1)) {
    const confirm = getActionConfirmSummary(syncAction);
    assert.match(confirm.headline, /테스트 통과 시에만 dev 반영 및 배포/);
  }
});

test("컨테이너 재기동 일시 단절 판별(isTransientRestartError)은 인증·미설정 오류를 삼키지 않는다", () => {
  // 재기동 구간 일시 오류는 true
  assert.equal(isTransientRestartError(new TypeError("Failed to fetch")), true);
  assert.equal(isTransientRestartError(new ApiError("Bad Gateway", 502)), true);
  assert.equal(isTransientRestartError(new ApiError("Service Unavailable", 503)), true);
  assert.equal(isTransientRestartError(new ApiError("Gateway Timeout", 504)), true);
  assert.equal(isTransientRestartError(new ApiError("Origin Down", 521)), true);
  assert.equal(
    isTransientRestartError(new ApiError("HTML page", 200, "invalid_json_response")),
    true,
  );

  // 인증·권한·미설정·쿨다운·동시실행 오류는 반드시 false
  assert.equal(
    isTransientRestartError(new ApiError("Unauthorized", 401, "admin_auth_required")),
    false,
  );
  assert.equal(
    isTransientRestartError(new ApiError("Forbidden", 403, "admin_forbidden")),
    false,
  );
  assert.equal(
    isTransientRestartError(new ApiError("Unconfigured", 503, "deploy_unconfigured")),
    false,
  );
  assert.equal(
    isTransientRestartError(new ApiError("Cooldown", 429, "deploy_cooldown")),
    false,
  );
  assert.equal(isTransientRestartError(new ApiError("Busy", 409, "deploy_busy")), false);
});

test("resolveDeployPollTransition은 활성->완료 전이, 대기->활성 전이, 초고속 완료 및 타임아웃을 정확히 판별한다", () => {
  const running = makeRun({ id: 500, runNumber: 88, status: "in_progress", conclusion: null });
  const finished = makeRun({ id: 500, runNumber: 88, status: "completed", conclusion: "success" });

  // 1) 여전히 실행 중이면 완료 전이 없음
  const stillRunning = resolveDeployPollTransition({
    prevActiveRun: running,
    awaiting: null,
    nextStatus: makeStatus({ activeRun: running, runs: [running] }),
  });
  assert.equal(stillRunning.completedRun, null);

  // 2) 실행 중 -> 완료 전이 시 completedRun 반환
  const transitioned = resolveDeployPollTransition({
    prevActiveRun: running,
    awaiting: null,
    nextStatus: makeStatus({ activeRun: null, runs: [finished] }),
  });
  assert.equal(transitioned.completedRun?.id, 500);
  assert.equal(transitioned.completedRun?.conclusion, "success");

  // 3) 대기 중(awaiting) -> 활성 실행 등록 감지 시 대기 해제
  const triggerMs = Date.parse("2026-12-16T08:05:00Z");
  const awaiting = { action: "deploy_only", triggeredAtMs: triggerMs, lastKnownRunId: 499 };
  const materialized = resolveDeployPollTransition({
    prevActiveRun: null,
    awaiting,
    nextStatus: makeStatus({ activeRun: running, runs: [running] }),
    nowMs: triggerMs + 5000,
  });
  assert.equal(materialized.clearAwaiting, true);
  assert.equal(materialized.completedRun, null);
  assert.equal(materialized.timedOutAwaiting, false);

  // 4) 대기 중 직전 과거 실행(lastKnownRunId)은 새 완료로 오인하지 않는다
  const oldRun = makeRun({ id: 499, createdAt: "2026-12-16T07:50:00Z" });
  const stillWaiting = resolveDeployPollTransition({
    prevActiveRun: null,
    awaiting,
    nextStatus: makeStatus({ activeRun: null, runs: [oldRun] }),
    nowMs: triggerMs + 10_000,
  });
  assert.equal(stillWaiting.clearAwaiting, false);
  assert.equal(stillWaiting.completedRun, null);

  // 5) 대기 중 초고속 완료된 새 workflow_dispatch 실행은 완료로 감지한다
  const fastDone = makeRun({
    id: 501,
    runNumber: 89,
    event: "workflow_dispatch",
    status: "completed",
    conclusion: "failure",
    createdAt: "2026-12-16T08:05:02Z",
  });
  const fastDetected = resolveDeployPollTransition({
    prevActiveRun: null,
    awaiting,
    nextStatus: makeStatus({ activeRun: null, runs: [fastDone, oldRun] }),
    nowMs: triggerMs + 10_000,
  });
  assert.equal(fastDetected.clearAwaiting, true);
  assert.equal(fastDetected.completedRun?.id, 501);
  assert.equal(fastDetected.completedRun?.conclusion, "failure");

  // 6) 45초 경과 시 대기 타임아웃
  const timedOut = resolveDeployPollTransition({
    prevActiveRun: null,
    awaiting,
    nextStatus: makeStatus({ activeRun: null, runs: [oldRun] }),
    nowMs: triggerMs + 46_000,
  });
  assert.equal(timedOut.clearAwaiting, true);
  assert.equal(timedOut.timedOutAwaiting, true);
});

test("fetchAdminDeployStatus 및 triggerAdminDeploy가 정확한 HTTP 계약과 오류 파싱을 따른다", async () => {
  const origFetch = globalThis.fetch;
  const calls = [];
  try {
    // 1) GET /api/admin/deploy 및 ?refresh=1 확인
    globalThis.fetch = async (url, init) => {
      calls.push({ url, init });
      return new Response(JSON.stringify(makeStatus()), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    };
    const res1 = await fetchAdminDeployStatus(false);
    const res2 = await fetchAdminDeployStatus(true);
    assert.equal(res1.repo, "jiwon86/AI_POB");
    assert.equal(res2.branch, "dev");
    assert.equal(calls[0].url, "/api/admin/deploy");
    assert.equal(calls[0].init.credentials, "same-origin");
    assert.equal(calls[0].init.cache, "no-store");
    assert.equal(calls[1].url, "/api/admin/deploy?refresh=1");

    // 2) 200 OK 비JSON HTML(프록시 오류 페이지)은 invalid_json_response ApiError
    globalThis.fetch = async () =>
      new Response("<html><body>Restarting</body></html>", {
        status: 200,
        headers: { "Content-Type": "text/html" },
      });
    await assert.rejects(
      () => fetchAdminDeployStatus(true),
      (err) => err instanceof ApiError && err.code === "invalid_json_response",
    );

    // 3) POST /api/admin/deploy/trigger 202 Accepted 계약 확인
    let triggerReq = null;
    globalThis.fetch = async (url, init) => {
      triggerReq = { url, init };
      return new Response(
        JSON.stringify({
          accepted: true,
          action: "sync_poe2_and_deploy",
          branch: "dev",
          triggeredBy: "admin@example.com",
          triggeredAt: "2026-12-16T08:10:00Z",
          cooldownRemainingSec: 30,
          workflowUrl:
            "https://github.com/jiwon86/AI_POB/actions/workflows/pob-ai-upstream-deploy.yml",
        }),
        { status: 202, headers: { "Content-Type": "application/json" } },
      );
    };
    const triggered = await triggerAdminDeploy("sync_poe2_and_deploy");
    assert.equal(triggered.accepted, true);
    assert.equal(triggerReq.url, "/api/admin/deploy/trigger");
    assert.equal(triggerReq.init.method, "POST");
    assert.equal(triggerReq.init.credentials, "same-origin");
    assert.equal(triggerReq.init.headers["Content-Type"], "application/json");
    assert.deepEqual(JSON.parse(triggerReq.init.body), {
      action: "sync_poe2_and_deploy",
      confirm: true,
    });

    // 4) 429 쿨다운(Retry-After 헤더 파싱) 및 formatDeployActionError 확인
    globalThis.fetch = async () =>
      new Response(
        JSON.stringify({ error: "쿨다운 대기", code: "deploy_cooldown" }),
        {
          status: 429,
          headers: { "Content-Type": "application/json", "Retry-After": "18" },
        },
      );
    let caught429 = null;
    try {
      await triggerAdminDeploy("deploy_only");
    } catch (err) {
      caught429 = err;
    }
    assert.ok(caught429 instanceof ApiError);
    assert.equal(caught429.status, 429);
    assert.equal(caught429.code, "deploy_cooldown");
    assert.equal(caught429.retryAfter, 18);
    const mapped429 = formatDeployActionError(caught429);
    assert.equal(mapped429.tone, "warn");
    assert.equal(mapped429.retryAfterSec, 18);
    assert.match(mapped429.message, /18초/);

    // 5) 409 deploy_busy -> 상태 갱신 플래그 활성화
    const mapped409 = formatDeployActionError(
      new ApiError("이미 실행 중", 409, "deploy_busy"),
    );
    assert.equal(mapped409.tone, "warn");
    assert.equal(mapped409.refreshStatus, true);
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("UI 정적 불변식: 스파클 아이콘 금지, 2단계 확인 강제, GitHub URL 검증, AdminUpdatesPanel 연동 및 모바일 CSS 포함", () => {
  const files = [
    "src/adminDeployApi.ts",
    "src/components/AdminDeployCard.tsx",
    "src/components/AdminUpdatesPanel.tsx",
  ];
  const sparkleRe = /\b(?:Sparkles?|WandSparkles)\b|[✦✧✨]/;
  for (const rel of files) {
    const src = fs.readFileSync(path.join(UI_ROOT, rel), "utf8");
    assert.equal(sparkleRe.test(src), false, `스파클 아이콘 금지 위반: ${rel}`);
  }

  const cardSrc = fs.readFileSync(path.join(UI_ROOT, "src/components/AdminDeployCard.tsx"), "utf8");
  // 액션 클릭 시 바로 triggerAdminDeploy를 부르지 않고 2단계 확인(pendingActionId + handleConfirmTrigger)을 거친다.
  assert.match(cardSrc, /onClick=\{\(\) => handleSelectAction\(action\.id\)\}/);
  assert.match(cardSrc, /onClick=\{\(\) => void handleConfirmTrigger\(\)\}/);
  assert.match(cardSrc, /실행 확인/);
  assert.match(cardSrc, /운영 서버 컨테이너 재기동 중 — 자동 재연결 대기 중…/);
  assert.match(cardSrc, /isSafeGithubUrl/);

  const updatesSrc = fs.readFileSync(
    path.join(UI_ROOT, "src/components/AdminUpdatesPanel.tsx"),
    "utf8",
  );
  assert.match(updatesSrc, /<AdminDeployCard/);
  assert.match(updatesSrc, /onDeployCompleted=\{handleDeployCompleted\}/);
  assert.match(updatesSrc, /fetchSnapshot\(true\)/);

  const cssSrc = fs.readFileSync(path.join(UI_ROOT, "src/admin.css"), "utf8");
  assert.match(cssSrc, /\.admin-deploy-card\s*\{/);
  assert.match(cssSrc, /\.admin-deploy-actions-grid\s*\{/);
  assert.match(cssSrc, /@media \(max-width: 860px\)\s*\{[\s\S]*\.admin-deploy-actions-grid/);
});
