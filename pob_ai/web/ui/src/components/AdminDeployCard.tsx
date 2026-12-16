// 운영자 대시보드 전용 수동 배포 · 업스트림 자동화 컨트롤 카드 (/admin/updates 상단)
// GitHub Actions workflow_dispatch를 2단계 확인으로 실행하고, 컨테이너 재기동 구간에도 끊김 없이 진행 상태를 추적한다.

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Clock,
  ExternalLink,
  GitBranch,
  GitMerge,
  Layers,
  Loader2,
  Play,
  RefreshCw,
  Rocket,
  Server,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import { ApiError } from "../api";
import {
  DEFAULT_ADMIN_DEPLOY_ACTIONS,
  DEPLOY_AWAITING_TIMEOUT_MS,
  DEPLOY_POLL_INTERVAL_MS,
  fetchAdminDeployStatus,
  formatDeployActionError,
  formatDeployDuration,
  formatDeployRelativeTime,
  formatDeployTimeKo,
  formatShortSha,
  getActionConfirmSummary,
  getDeployActionShortLabel,
  getRecommendedActions,
  getRunStatusBadge,
  getTriggerEventLabel,
  isSafeGithubUrl,
  isTransientRestartError,
  resolveDeployPollTransition,
  triggerAdminDeploy,
  type AdminDeployActionId,
  type AdminDeployActionSpec,
  type AdminDeployRun,
  type AdminDeployStatusResponse,
  type AdminDeployStep,
  type AwaitingDeployRun,
} from "../adminDeployApi";

export interface AdminDeployCardProps {
  refreshSeq: number;
  poe2UpdateAvailable?: boolean;
  poe1UpdateAvailable?: boolean;
  onUnauthorized: () => void;
  onForbidden: () => void;
  onError: (err: unknown) => void;
  onDeployCompleted?: () => void;
}

interface DeployNotice {
  tone: "ok" | "warn" | "err" | "info";
  text: string;
  url?: string | null;
  urlLabel?: string;
}

function renderActionIcon(actionId: AdminDeployActionId): React.ReactNode {
  switch (actionId) {
    case "deploy_only":
      return <Rocket size={15} />;
    case "sync_poe2_and_deploy":
      return <GitBranch size={15} />;
    case "merge_cdn_and_deploy":
      return <GitMerge size={15} />;
    case "full_sync_and_deploy":
      return <Layers size={15} />;
  }
}

function renderStepIcon(step: AdminDeployStep): React.ReactNode {
  if (step.status === "in_progress") {
    return <Loader2 size={12} className="spin tone-warn" />;
  }
  if (step.status === "completed") {
    if (step.conclusion === "success") {
      return <CheckCircle2 size={12} className="tone-good" />;
    }
    if (step.conclusion === "failure" || step.conclusion === "timed_out") {
      return <XCircle size={12} className="tone-err" />;
    }
    if (step.conclusion === "cancelled") {
      return <XCircle size={12} className="tone-muted" />;
    }
    if (step.conclusion === "skipped") {
      return <Clock size={12} className="tone-muted" />;
    }
    return <Check size={12} className="tone-muted" />;
  }
  return <Clock size={12} className="tone-muted" />;
}

export const AdminDeployCard: React.FC<AdminDeployCardProps> = ({
  refreshSeq,
  poe2UpdateAvailable = false,
  poe1UpdateAvailable = false,
  onUnauthorized,
  onForbidden,
  onError,
  onDeployCompleted,
}) => {
  const [status, setStatus] = useState<AdminDeployStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [cooldownSec, setCooldownSec] = useState(0);
  const [pendingActionId, setPendingActionId] = useState<AdminDeployActionId | null>(null);
  const [triggering, setTriggering] = useState(false);
  const [awaitingRun, setAwaitingRun] = useState<AwaitingDeployRun | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const [notice, setNotice] = useState<DeployNotice | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const reqSeqRef = useRef(0);
  const hasStatusRef = useRef(false);
  const activeRunRef = useRef<AdminDeployRun | null>(null);
  const awaitingRunRef = useRef<AwaitingDeployRun | null>(null);
  const initialPollTimerRef = useRef<number | null>(null);
  const onDeployCompletedRef = useRef(onDeployCompleted);
  onDeployCompletedRef.current = onDeployCompleted;

  useEffect(() => {
    return () => {
      if (initialPollTimerRef.current !== null) {
        window.clearTimeout(initialPollTimerRef.current);
        initialPollTimerRef.current = null;
      }
    };
  }, []);

  const actions = useMemo<readonly AdminDeployActionSpec[]>(() => {
    return status?.actions?.length ? status.actions : DEFAULT_ADMIN_DEPLOY_ACTIONS;
  }, [status?.actions]);

  const pendingAction = useMemo(
    () => (pendingActionId ? (actions.find((a) => a.id === pendingActionId) ?? null) : null),
    [actions, pendingActionId],
  );

  const recommendedActions = useMemo(
    () =>
      getRecommendedActions({
        poe2UpdateAvailable,
        poe1UpdateAvailable,
        openCdnPr: status?.openCdnPr ?? null,
      }),
    [poe2UpdateAvailable, poe1UpdateAvailable, status?.openCdnPr],
  );

  const handleFatalAuthError = useCallback(
    (err: unknown): boolean => {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return true;
      }
      if (err instanceof ApiError && err.status === 403 && err.code === "admin_forbidden") {
        onForbidden();
        return true;
      }
      return false;
    },
    [onUnauthorized, onForbidden],
  );

  const loadStatus = useCallback(
    async (opts?: { refresh?: boolean; silent?: boolean; tolerateRestart?: boolean }) => {
      const refresh = Boolean(opts?.refresh);
      const silent = Boolean(opts?.silent);
      const tolerateRestart = Boolean(opts?.tolerateRestart);
      const seq = ++reqSeqRef.current;

      if (!silent) {
        if (!hasStatusRef.current) setLoading(true);
        else setRefreshing(true);
      }

      try {
        const next = await fetchAdminDeployStatus(refresh);
        if (seq !== reqSeqRef.current) return;

        hasStatusRef.current = true;
        const prevActive = activeRunRef.current;
        const prevAwaiting = awaitingRunRef.current;
        const transition = resolveDeployPollTransition({
          prevActiveRun: prevActive,
          awaiting: prevAwaiting,
          nextStatus: next,
          awaitingTimeoutMs: DEPLOY_AWAITING_TIMEOUT_MS,
        });

        activeRunRef.current = next.activeRun;
        if (transition.clearAwaiting) {
          awaitingRunRef.current = null;
          setAwaitingRun(null);
        }
        if (next.activeRun !== null) {
          setPendingActionId(null);
        }

        setStatus(next);
        setCooldownSec(Math.max(0, Math.ceil(next.cooldownRemainingSec || 0)));
        setReconnecting(false);
        setLoadError(null);

        if (transition.completedRun) {
          const done = transition.completedRun;
          const badge = getRunStatusBadge(done);
          const dur = formatDeployDuration(done.durationSec);
          const safeUrl = isSafeGithubUrl(done.htmlUrl) ? done.htmlUrl : null;
          if (done.conclusion === "success") {
            setNotice({
              tone: "ok",
              text: `#${done.runNumber} 배포 · 동기화 완료 (${dur}) — 업데이트 감시 상태를 갱신했습니다.`,
              url: safeUrl,
              urlLabel: "실행 로그",
            });
          } else if (done.conclusion === "cancelled" || done.conclusion === "skipped") {
            setNotice({
              tone: "warn",
              text: `#${done.runNumber} 워크플로우가 ${badge.label} 상태로 종료되었습니다.`,
              url: safeUrl,
              urlLabel: "실행 로그",
            });
          } else {
            setNotice({
              tone: "err",
              text: `#${done.runNumber} 워크플로우가 실패했습니다 (${badge.label}). GitHub Actions 로그를 확인하세요.`,
              url: safeUrl,
              urlLabel: "실패 로그 확인",
            });
          }
          onDeployCompletedRef.current?.();
        } else if (transition.timedOutAwaiting) {
          setNotice({
            tone: "info",
            text: "실행 요청은 접수되었으나 GitHub Actions 목록 반영이 지연되고 있습니다. 잠시 후 새로고침하거나 Actions 로그를 확인하세요.",
            url: isSafeGithubUrl(next.workflowUrl) ? next.workflowUrl : null,
            urlLabel: "Actions 열기",
          });
        }
      } catch (err) {
        if (seq !== reqSeqRef.current) return;
        if (handleFatalAuthError(err)) {
          awaitingRunRef.current = null;
          setAwaitingRun(null);
          setReconnecting(false);
          return;
        }
        // 배포/동기화 추적 중 OCI 컨테이너 재기동으로 인한 일시 단절·502/503/504는 조용히 재연결한다.
        const isTracking = activeRunRef.current !== null || awaitingRunRef.current !== null;
        if ((tolerateRestart || isTracking) && isTransientRestartError(err)) {
          setReconnecting(true);
          return;
        }
        const msg =
          err instanceof Error && err.message
            ? err.message
            : "배포 자동화 상태를 불러오지 못했습니다.";
        setLoadError(msg);
        if (!silent) {
          onError(err);
        }
      } finally {
        if (seq === reqSeqRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [handleFatalAuthError, onError],
  );

  // 최초 마운트 및 상단 대시보드 전역 새로고침(refreshSeq)에 맞춰 상태 조회
  useEffect(() => {
    const isTracking = activeRunRef.current !== null || awaitingRunRef.current !== null;
    void loadStatus({
      refresh: refreshSeq > 0,
      silent: hasStatusRef.current,
      tolerateRestart: isTracking,
    });
  }, [refreshSeq, loadStatus]);

  // 쿨다운 1초 단위 카운트다운
  useEffect(() => {
    if (cooldownSec <= 0) return;
    const timer = window.setInterval(() => {
      setCooldownSec((prev) => (prev > 1 ? prev - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [cooldownSec]);

  // 실행 대기(awaitingRun) 또는 진행 중(activeRun)일 때 5초마다 GitHub 상태를 갱신한다.
  const isTrackingRun = awaitingRun !== null || status?.activeRun != null;
  useEffect(() => {
    if (!isTrackingRun) return;
    const timer = window.setInterval(() => {
      void loadStatus({ refresh: true, silent: true, tolerateRestart: true });
    }, DEPLOY_POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [isTrackingRun, loadStatus]);

  const handleSelectAction = (actionId: AdminDeployActionId) => {
    setPendingActionId((curr) => (curr === actionId ? null : actionId));
  };

  const handleConfirmTrigger = async () => {
    if (!pendingAction || triggering) return;
    setTriggering(true);
    setNotice(null);
    setLoadError(null);
    try {
      const res = await triggerAdminDeploy(pendingAction.id);
      const nextAwaiting: AwaitingDeployRun = {
        action: res.action,
        triggeredAtMs: Date.now(),
        lastKnownRunId: status?.runs?.[0]?.id ?? null,
      };
      awaitingRunRef.current = nextAwaiting;
      setAwaitingRun(nextAwaiting);
      setPendingActionId(null);
      setCooldownSec(
        Math.max(0, Math.ceil(res.cooldownRemainingSec || status?.cooldownSec || 30)),
      );
      setNotice({
        tone: "info",
        text: `'${pendingAction.label}' 실행을 GitHub Actions에 요청했습니다. 워크플로우 시작을 확인하는 중…`,
        url: isSafeGithubUrl(res.workflowUrl) ? res.workflowUrl : null,
        urlLabel: "Actions 로그",
      });
      // GitHub가 dispatch된 실행을 목록에 등록할 수 있도록 2초 뒤 첫 상태 조회를 수행한다.
      if (initialPollTimerRef.current !== null) {
        window.clearTimeout(initialPollTimerRef.current);
      }
      initialPollTimerRef.current = window.setTimeout(() => {
        initialPollTimerRef.current = null;
        if (awaitingRunRef.current !== null || activeRunRef.current !== null) {
          void loadStatus({ refresh: true, silent: true, tolerateRestart: true });
        }
      }, 2000);
    } catch (err) {
      if (handleFatalAuthError(err)) return;
      const mapped = formatDeployActionError(err);
      if (mapped.retryAfterSec) {
        setCooldownSec(mapped.retryAfterSec);
      }
      setNotice({ tone: mapped.tone, text: mapped.message });
      if (mapped.refreshStatus) {
        setPendingActionId(null);
        void loadStatus({ refresh: true, silent: true, tolerateRestart: true });
      }
    } finally {
      setTriggering(false);
    }
  };

  const isConfigured = Boolean(status?.configured);
  const activeRun = status?.activeRun ?? null;
  const isBusy = activeRun !== null || awaitingRun !== null;
  const actionsDisabled = !isConfigured || isBusy || triggering || cooldownSec > 0;
  const recentRuns = useMemo(() => (status?.runs ?? []).slice(0, 6), [status?.runs]);
  const latestTrigger = status?.recentTriggers?.[0] ?? null;
  const safeWorkflowUrl = isSafeGithubUrl(status?.workflowUrl) ? status.workflowUrl : null;
  const openPr = status?.openCdnPr ?? null;
  const safeOpenPrUrl = isSafeGithubUrl(openPr?.htmlUrl) ? openPr.htmlUrl : null;

  // 상단 헤더 라이브 상태 배지 계산
  const headerPill = useMemo<{ label: string; tone: string }>(() => {
    if (loading && !status) return { label: "불러오는 중", tone: "is-idle" };
    if (status && !status.configured) return { label: "미설정", tone: "is-idle" };
    if (isBusy) return { label: "배포 진행 중", tone: "is-warn" };
    if (status?.fetchError || loadError) return { label: "연결 오류", tone: "is-err" };
    return { label: "연동됨", tone: "is-ok" };
  }, [loading, status, isBusy, loadError]);

  const confirmSummary = pendingAction ? getActionConfirmSummary(pendingAction) : null;

  return (
    <section className="admin-panel admin-deploy-card" aria-label="운영 서버 수동 배포 및 업스트림 자동화">
      {/* 1. 상단 헤더 바 */}
      <div className="admin-deploy-header">
        <div className="admin-deploy-header-left">
          <div className="admin-watch-title-row">
            <Rocket size={18} className="tone-gold" />
            <h2>운영 서버 수동 배포 · 업스트림 자동화</h2>
            <span className={`admin-watch-pill ${headerPill.tone}`}>{headerPill.label}</span>
            {openPr &&
              (safeOpenPrUrl ? (
                <a
                  className="admin-watch-pill is-info admin-deploy-link-pill"
                  href={safeOpenPrUrl}
                  target="_blank"
                  rel="noreferrer"
                  title={openPr.title || `CDN 번역 PR #${openPr.number}`}
                >
                  <GitMerge size={11} />
                  <span>
                    CDN 번역 PR #{openPr.number} 대기 중{openPr.isDraft ? " (초안)" : ""}
                  </span>
                  <ExternalLink size={10} />
                </a>
              ) : (
                <span className="admin-watch-pill is-info">
                  <GitMerge size={11} />
                  <span>
                    CDN 번역 PR #{openPr.number} 대기 중{openPr.isDraft ? " (초안)" : ""}
                  </span>
                </span>
              ))}
            {poe2UpdateAvailable && (
              <span className="admin-watch-pill is-warn">
                <GitBranch size={11} />
                <span>PoB 2 업스트림 신규 커밋</span>
              </span>
            )}
            {poe1UpdateAvailable && (
              <span className="admin-watch-pill is-info">
                <GitBranch size={11} />
                <span>PoB 1 업스트림 갱신</span>
              </span>
            )}
          </div>

          <div className="admin-watch-meta-row">
            <span>
              <Server size={12} /> 대상:{" "}
              <strong className="admin-mono">
                {status?.repo ?? "-"} ({status?.branch ?? "dev"})
              </strong>
            </span>
            {status?.deployed?.poe2Revision && (
              <span>
                배포 PoB 2 SHA:{" "}
                <strong className="admin-mono">
                  {formatShortSha(status.deployed.poe2Revision)}
                </strong>
              </span>
            )}
            <span>
              <Clock size={12} /> 조회: <strong>{formatDeployTimeKo(status?.fetchedAt)}</strong>
            </span>
            {latestTrigger && (
              <span>
                최근 수동 요청:{" "}
                <strong>
                  {getDeployActionShortLabel(latestTrigger.action, actions)} · {latestTrigger.actor}
                </strong>{" "}
                ({formatDeployTimeKo(latestTrigger.triggeredAt)})
              </span>
            )}
          </div>
        </div>

        <div className="admin-deploy-header-actions">
          <button
            type="button"
            className="btn btn-sm"
            disabled={refreshing || (loading && !status)}
            onClick={() =>
              void loadStatus({
                refresh: true,
                silent: false,
                tolerateRestart: isBusy,
              })
            }
          >
            {refreshing ? <Loader2 size={13} className="spin" /> : <RefreshCw size={13} />}
            <span>새로고침</span>
          </button>
          {safeWorkflowUrl && (
            <a
              className="btn btn-sm"
              href={safeWorkflowUrl}
              target="_blank"
              rel="noreferrer"
            >
              <ExternalLink size={13} />
              <span>Actions 로그</span>
            </a>
          )}
        </div>
      </div>

      {/* 컨테이너 재기동 중 자동 재연결 안내(오류 배너 대신 차분한 amber 상태 줄 표시) */}
      {reconnecting && isBusy && (
        <div className="admin-deploy-reconnect-banner" role="status">
          <Loader2 size={14} className="spin" />
          <span>운영 서버 컨테이너 재기동 중 — 자동 재연결 대기 중…</span>
        </div>
      )}

      {/* 실행 요청 · 완료 · 실패 안내 배너 */}
      {notice && (
        <div
          className={
            notice.tone === "err"
              ? "admin-err-banner admin-deploy-notice"
              : `admin-watch-notice admin-deploy-notice is-${notice.tone}`
          }
          role={notice.tone === "err" ? "alert" : "status"}
        >
          {notice.tone === "err" ? (
            <ShieldAlert size={14} />
          ) : notice.tone === "warn" ? (
            <AlertTriangle size={14} />
          ) : notice.tone === "ok" ? (
            <CheckCircle2 size={14} className="tone-good" />
          ) : (
            <Loader2 size={14} className={awaitingRun ? "spin" : ""} />
          )}
          <span className="admin-deploy-notice-text">{notice.text}</span>
          {isSafeGithubUrl(notice.url) && (
            <a
              className="admin-watch-ext"
              href={notice.url}
              target="_blank"
              rel="noreferrer"
            >
              <span>{notice.urlLabel ?? "로그 보기"}</span>
              <ExternalLink size={11} />
            </a>
          )}
        </div>
      )}

      {/* 비재기동 구간 조회 오류 안내 */}
      {!reconnecting && (status?.fetchError || loadError) && (
        <div className="admin-err-banner" role="alert">
          <AlertTriangle size={14} />
          <span>
            GitHub Actions 상태 조회 오류: {status?.fetchError || loadError}
          </span>
        </div>
      )}

      {/* 미설정 시 운영자 환경변수 · GitHub Secrets 설정 가이드 */}
      {status && !status.configured && (
        <div className="admin-deploy-unconfigured">
          <ShieldAlert size={16} className="tone-warn" />
          <div className="admin-deploy-unconfigured-body">
            <strong>수동 배포 자동화가 아직 설정되지 않았습니다.</strong>
            {status.configError ? (
              <p className="tone-err">{status.configError}</p>
            ) : (
              <p>
                OCI 운영 서버 <code>.env</code>에 <code>POB_ADMIN_DEPLOY_GITHUB_TOKEN</code>을
                설정하면 대시보드에서 원클릭 수동 배포와 업스트림 동기화를 실행할 수 있습니다.
              </p>
            )}
            <p className="admin-deploy-unconfigured-sub">
              원격 SSH 배포 완료를 위해 GitHub 저장소 Secrets에{" "}
              <code>OCI_HOST</code>, <code>OCI_USER</code>, <code>OCI_SSH_KEY</code>,{" "}
              <code>OCI_SSH_KNOWN_HOSTS</code>가 등록되어 있어야 합니다.
            </p>
          </div>
        </div>
      )}

      {/* 2. 4종 수동 배포 · 업스트림 동기화 액션 그리드 */}
      <div className="admin-deploy-actions-wrap">
        <div className="admin-deploy-actions-grid">
          {actions.map((action) => {
            const isRecommended = recommendedActions.has(action.id);
            const isSelected = pendingActionId === action.id;
            return (
              <button
                key={action.id}
                type="button"
                className={`admin-deploy-action-btn${isRecommended ? " is-recommended" : ""}${
                  isSelected ? " is-selected" : ""
                }`}
                disabled={actionsDisabled}
                aria-pressed={isSelected}
                onClick={() => handleSelectAction(action.id)}
              >
                <div className="admin-deploy-action-top">
                  <span className="admin-deploy-action-icon">{renderActionIcon(action.id)}</span>
                  <strong className="admin-deploy-action-title">{action.label}</strong>
                  {isRecommended && <span className="admin-deploy-rec-badge">추천</span>}
                </div>
                <p className="admin-deploy-action-desc">{action.description}</p>
                <div className="admin-deploy-tags">
                  <span
                    className={`admin-deploy-tag ${action.runsTests ? "is-safe" : "is-fast"}`}
                  >
                    {action.runsTests ? (
                      <>
                        <Check size={11} />
                        <span>테스트 게이트 포함</span>
                      </>
                    ) : (
                      <>
                        <Play size={11} />
                        <span>즉시 재빌드</span>
                      </>
                    )}
                  </span>
                  {action.deploysServer && (
                    <span className="admin-deploy-tag">
                      <Server size={11} />
                      <span>자동 배포</span>
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </div>

        {(cooldownSec > 0 || isBusy) && isConfigured && (
          <div className="admin-deploy-lock-hint">
            <Clock size={12} />
            <span>
              {isBusy
                ? "현재 배포 · 동기화 파이프라인이 진행 중입니다. 완료 후 다음 작업을 실행할 수 있습니다."
                : `중복 실행 방지 쿨다운 대기 중입니다 (${cooldownSec}초 후 실행 가능).`}
            </span>
          </div>
        )}

        {/* 2단계 인라인 확인 박스 (버튼 클릭 즉시 실행 금지) */}
        {pendingAction && confirmSummary && !isBusy && isConfigured && (
          <div className="admin-deploy-confirm" role="region" aria-label="배포 실행 2단계 확인">
            <div className="admin-deploy-confirm-head">
              <div className="admin-deploy-confirm-title">
                <AlertTriangle size={15} className="tone-warn" />
                <strong>실행 확인: {pendingAction.label}</strong>
                <span className="admin-watch-pill is-idle admin-mono">
                  {status?.branch ?? "dev"}
                </span>
              </div>
              <p className="admin-deploy-confirm-headline">{confirmSummary.headline}</p>
            </div>
            <ul className="admin-deploy-confirm-list">
              {confirmSummary.points.map((point) => (
                <li key={point}>{point}</li>
              ))}
            </ul>
            <div className="admin-deploy-confirm-foot">
              <span className="admin-deploy-confirm-caution">{confirmSummary.caution}</span>
              <div className="admin-deploy-confirm-btns">
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={triggering}
                  onClick={() => setPendingActionId(null)}
                >
                  취소
                </button>
                <button
                  type="button"
                  className="btn btn-gold btn-sm"
                  disabled={triggering}
                  onClick={() => void handleConfirmTrigger()}
                >
                  {triggering ? <Loader2 size={13} className="spin" /> : <Play size={13} />}
                  <span>{triggering ? "요청 전송 중…" : "실행 확인"}</span>
                </button>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* 3. 실시간 실행 진행 상황(대기 중 또는 활성 워크플로우 잡/단계 체크리스트) */}
      {isBusy && (
        <div className="admin-deploy-active">
          {activeRun ? (
            <>
              <div className="admin-deploy-active-head">
                <div className="admin-deploy-active-title">
                  <Loader2 size={15} className="spin tone-warn" />
                  <span className="admin-mono">#{activeRun.runNumber}</span>
                  <strong>{activeRun.displayTitle || activeRun.name || "배포 워크플로우"}</strong>
                  <span className="admin-watch-pill is-idle">
                    {getTriggerEventLabel(activeRun.event)}
                  </span>
                  <span className={`admin-watch-pill ${getRunStatusBadge(activeRun).tone}`}>
                    {getRunStatusBadge(activeRun).label}
                  </span>
                </div>
                <div className="admin-deploy-active-meta">
                  <span className="admin-mono">
                    경과 {formatDeployDuration(activeRun.durationSec)}
                  </span>
                  {activeRun.headSha && (
                    <span className="admin-mono">SHA {formatShortSha(activeRun.headSha)}</span>
                  )}
                  {activeRun.actor && <span>{activeRun.actor}</span>}
                  {isSafeGithubUrl(activeRun.htmlUrl) && (
                    <a
                      className="admin-watch-ext"
                      href={activeRun.htmlUrl}
                      target="_blank"
                      rel="noreferrer"
                    >
                      <span>실시간 로그</span>
                      <ExternalLink size={11} />
                    </a>
                  )}
                </div>
              </div>

              {activeRun.jobs && activeRun.jobs.length > 0 && (
                <div className="admin-deploy-jobs">
                  {activeRun.jobs.map((job) => {
                    const jobBadge = getRunStatusBadge(job);
                    return (
                      <div key={job.id || job.name} className="admin-deploy-job">
                        <div className="admin-deploy-job-head">
                          <strong>{job.name}</strong>
                          <span className={`admin-watch-pill ${jobBadge.tone}`}>
                            {jobBadge.label}
                          </span>
                          {isSafeGithubUrl(job.htmlUrl) && (
                            <a
                              className="admin-watch-ext"
                              href={job.htmlUrl}
                              target="_blank"
                              rel="noreferrer"
                            >
                              <span>잡 로그</span>
                              <ExternalLink size={10} />
                            </a>
                          )}
                        </div>
                        {job.steps.length > 0 && (
                          <ol className="admin-deploy-steps">
                            {job.steps.map((step) => (
                              <li
                                key={`${job.id}-${step.number}-${step.name}`}
                                className={`admin-deploy-step${
                                  step.status === "in_progress" ? " is-running" : ""
                                }${step.conclusion === "failure" ? " is-failed" : ""}`}
                              >
                                {renderStepIcon(step)}
                                <span className="admin-deploy-step-name">{step.name}</span>
                              </li>
                            ))}
                          </ol>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </>
          ) : (
            <div className="admin-deploy-awaiting">
              <Loader2 size={15} className="spin tone-gold" />
              <span>
                GitHub Actions에서 신규 실행(
                {awaitingRun ? getDeployActionShortLabel(awaitingRun.action, actions) : "배포"})이
                등록되기를 기다리는 중… (5초마다 자동 확인)
              </span>
              {safeWorkflowUrl && (
                <a
                  className="admin-watch-ext"
                  href={safeWorkflowUrl}
                  target="_blank"
                  rel="noreferrer"
                >
                  <span>Actions 열기</span>
                  <ExternalLink size={11} />
                </a>
              )}
            </div>
          )}
        </div>
      )}

      {/* 4. 최근 배포 · 동기화 실행 이력 (최대 6건) */}
      <div className="admin-deploy-history">
        <div className="admin-deploy-history-head">
          <div className="admin-deploy-history-title">
            <Clock size={13} />
            <span>최근 배포 · 동기화 이력</span>
          </div>
          {latestTrigger && (
            <span className="admin-deploy-trigger-chip">
              마지막 수동 트리거: {getDeployActionShortLabel(latestTrigger.action, actions)} ·{" "}
              {latestTrigger.actor} ({formatDeployRelativeTime(latestTrigger.triggeredAt) || formatDeployTimeKo(latestTrigger.triggeredAt)})
            </span>
          )}
        </div>

        {loading && !status ? (
          <div className="admin-watch-empty">
            <Loader2 size={14} className="spin" />
            <span>워크플로우 실행 이력을 불러오는 중…</span>
          </div>
        ) : recentRuns.length === 0 ? (
          <div className="admin-watch-empty">
            <span>
              {isConfigured
                ? "기록된 배포 · 동기화 워크플로우 실행 이력이 아직 없습니다."
                : "GitHub 배포 토큰을 설정하면 최근 실행 이력과 단계별 로그 링크가 표시됩니다."}
            </span>
          </div>
        ) : (
          <div className="admin-deploy-runs-table" role="list">
            {recentRuns.map((run) => {
              const badge = getRunStatusBadge(run);
              const ts = run.runStartedAt ?? run.createdAt;
              const rel = formatDeployRelativeTime(ts);
              const safeRunUrl = isSafeGithubUrl(run.htmlUrl) ? run.htmlUrl : null;
              return (
                <div key={run.id || run.runNumber} className="admin-deploy-run-row" role="listitem">
                  <div className="admin-deploy-run-main">
                    <span className="admin-deploy-run-num admin-mono">#{run.runNumber}</span>
                    <span
                      className="admin-deploy-run-title"
                      title={run.displayTitle || run.name}
                    >
                      {run.displayTitle || run.name || "배포 워크플로우"}
                    </span>
                  </div>
                  <span className="admin-deploy-run-event">{getTriggerEventLabel(run.event)}</span>
                  <span className={`admin-watch-pill ${badge.tone}`}>{badge.label}</span>
                  <span className="admin-deploy-run-sha admin-mono" title={run.headSha ?? undefined}>
                    {formatShortSha(run.headSha)}
                  </span>
                  <span className="admin-deploy-run-dur admin-mono">
                    {formatDeployDuration(run.durationSec)}
                  </span>
                  <span className="admin-deploy-run-time" title={ts ?? undefined}>
                    {formatDeployTimeKo(ts)}
                    {rel ? <small> · {rel}</small> : null}
                  </span>
                  <span className="admin-deploy-run-log">
                    {safeRunUrl ? (
                      <a
                        className="admin-watch-ext"
                        href={safeRunUrl}
                        target="_blank"
                        rel="noreferrer"
                      >
                        <span>로그</span>
                        <ExternalLink size={11} />
                      </a>
                    ) : (
                      <span className="tone-muted">-</span>
                    )}
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
};
