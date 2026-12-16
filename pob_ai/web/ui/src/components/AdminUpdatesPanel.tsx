// 운영자 대시보드 전용 원격 패치·업스트림·고유 누락 감시 페이지 (/admin/updates)
// GGPK 없이 운영 서버에서 주기적으로 점검한 PoB 업스트림·GGG 패치노트·공식 거래소/RePoE 신규 고유·DB 건전성을 조회하고 즉시 점검을 실행한다.

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Bell,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Database,
  ExternalLink,
  GitBranch,
  Loader2,
  Newspaper,
  Radar,
  RefreshCw,
  ShieldAlert,
  Terminal,
} from "lucide-react";
import { ApiError, api } from "../api";
import { copyTextToClipboard } from "../sessionStorage";
import { AdminDeployCard } from "./AdminDeployCard";
import type {
  AdminUpdateWatchAlert,
  AdminUpdateWatchAlertKind,
  AdminUpdateWatchGame,
  AdminUpdateWatchResponse,
  AdminUpdateWatchStatus,
  AdminUpdateWatchSummary,
  GameId,
} from "../types";

interface Props {
  refreshSeq: number;
  onUnauthorized: () => void;
  onForbidden: () => void;
  onError: (err: unknown) => void;
  onSummaryChange?: (summary: AdminUpdateWatchSummary | null) => void;
}

const STATUS_META: Record<
  AdminUpdateWatchStatus,
  { label: string; tone: "is-ok" | "is-warn" | "is-err" | "is-idle" }
> = {
  ok: { label: "최신 정상", tone: "is-ok" },
  attention: { label: "확인 필요", tone: "is-warn" },
  error: { label: "점검 오류", tone: "is-err" },
  never_run: { label: "아직 미실행", tone: "is-idle" },
};

const ALERT_KIND_LABELS: Record<AdminUpdateWatchAlertKind, string> = {
  pob_release: "PoB 릴리즈",
  pob_commit: "PoB 커밋",
  patch_note: "공식 패치노트",
  cdn_patch: "CDN 패치",
  missing_uniques: "미반영 고유",
  overlay_retire: "오버레이 퇴역",
  db_health: "DB 건전성",
  source_error: "원격 소스 오류",
};

const GAME_LABELS: Record<GameId, string> = {
  poe2: "Path of Exile 2",
  poe1: "Path of Exile 1",
};

function fmtNum(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "-";
  return Math.round(v).toLocaleString();
}

function fmtIsoKo(iso: string | null | undefined): string {
  if (!iso) return "-";
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "-";
  return new Date(ms).toLocaleString("ko-KR", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

function fmtInterval(sec: number): string {
  if (!Number.isFinite(sec) || sec <= 0) return "-";
  if (sec < 60) return `${Math.round(sec)}초`;
  if (sec < 3600) return `${Math.round(sec / 60)}분`;
  const h = Math.floor(sec / 3600);
  const m = Math.round((sec % 3600) / 60);
  return m > 0 ? `${h}시간 ${m}분` : `${h}시간`;
}

function shortSha(sha: string | null | undefined): string {
  if (!sha) return "-";
  return sha.slice(0, 9);
}

function isSafeExternalUrl(url: string | null | undefined): url is string {
  if (!url) return false;
  return url.startsWith("https://") || url.startsWith("http://");
}

function severityTone(sev: "info" | "warn" | "error"): string {
  if (sev === "error") return "is-err";
  if (sev === "warn") return "is-warn";
  return "is-info";
}

function alertKindLabel(kind: string): string {
  return ALERT_KIND_LABELS[kind as AdminUpdateWatchAlertKind] ?? kind;
}

function hasGameDetails(data: AdminUpdateWatchGame | undefined): data is AdminUpdateWatchGame {
  return Boolean(
    data?.game && typeof data.upstream?.updateAvailable === "boolean" &&
    data.cdnPatch && data.health && data.overlay?.retiredCandidates &&
    data.remoteUniques?.tradeMissingSample && data.remoteUniques.repoeMissingSample &&
    data.patchNotes,
  );
}

// 수동 점검과 주기 조회 모두 불완전한 응답을 '최신 정상'으로 해석하지 않는다.
function watchSummary(data: AdminUpdateWatchResponse | null) {
  if (
    !data?.summary || !STATUS_META[data.status]?.label || data.status !== data.summary.status ||
    !Number.isFinite(data.summary.newAlertCount) || !Number.isFinite(data.summary.attentionCount) ||
    !data.alerts || !hasGameDetails(data.games?.poe1) || !hasGameDetails(data.games?.poe2)
  ) return null;
  return data.summary;
}

const GameWatchCard: React.FC<{ game: GameId; data?: AdminUpdateWatchGame }> = ({ game, data }) => {
  if (!hasGameDetails(data)) {
    return (
      <article className="admin-panel admin-watch-game-card">
        <h3 className="admin-watch-h3">{GAME_LABELS[game]}</h3>
        <p className="admin-watch-inline-err">게임별 점검 결과를 확인할 수 없습니다.</p>
      </article>
    );
  }
  const isPoe2 = data.game === "poe2";
  const up = data.upstream;
  const ru = data.remoteUniques;
  const h = data.health;
  const hasHealthIssue = h.iconMissing > 0 || h.iconBlank > 0 || h.exportErrors > 0;
  const hasUniquesGap = ru.tradeMissingCount > 0 || ru.repoeMissingCount > 0;
  const hasRetire = data.overlay.retiredCandidates.length > 0;

  return (
    <article className="admin-panel admin-watch-game-card">
      <div className="admin-panel-head">
        <h3 className="admin-watch-h3">
          <span className={`admin-watch-game-tag ${isPoe2 ? "is-poe2" : "is-poe1"}`}>
            {data.game.toUpperCase()}
          </span>
          <span>{GAME_LABELS[data.game]}</span>
        </h3>
        <div className="admin-watch-card-badges">
          <span className={`admin-watch-pill ${up.updateAvailable ? "is-warn" : "is-ok"}`}>
            {up.updateAvailable ? "업스트림 갱신 있음" : "PoB 최신"}
          </span>
          {hasUniquesGap && (
            <span className="admin-watch-pill is-warn">
              미반영 고유 {fmtNum(Math.max(ru.tradeMissingCount, ru.repoeMissingCount))}
            </span>
          )}
          {hasRetire && (
            <span className="admin-watch-pill is-info">
              퇴역 후보 {fmtNum(data.overlay.retiredCandidates.length)}
            </span>
          )}
        </div>
      </div>

      {/* 1. 업스트림 PoB vs 현재 배포 비교 */}
      <div className="admin-watch-section">
        <div className="admin-watch-section-head">
          <GitBranch size={13} />
          <span>업스트림 PoB · 배포 버전</span>
          {up.repo && (
            <a
              className="admin-watch-ext"
              href={`https://github.com/${up.repo}`}
              target="_blank"
              rel="noreferrer"
              title={up.repo}
            >
              <span>{up.repo.split("/").pop() ?? up.repo}</span>
              <ExternalLink size={11} />
            </a>
          )}
        </div>
        <div className="admin-watch-kv-grid">
          <div className="admin-watch-kv">
            <span>배포 PoB / 트리</span>
            <strong>
              {data.deployedPobVersion ?? "-"} / {data.deployedTreeVersion ?? "-"}
            </strong>
            {data.deployedRevision && (
              <small className="admin-mono">SHA {shortSha(data.deployedRevision)}</small>
            )}
          </div>
          <div className="admin-watch-kv">
            <span>업스트림 최신 릴리즈</span>
            <strong>
              {isSafeExternalUrl(up.latestReleaseUrl) && up.latestReleaseTag ? (
                <a href={up.latestReleaseUrl} target="_blank" rel="noreferrer">
                  {up.latestReleaseTag}
                </a>
              ) : (
                up.latestReleaseTag ?? "-"
              )}
            </strong>
            <small>{fmtIsoKo(up.latestReleaseAt)}</small>
          </div>
          <div className="admin-watch-kv">
            <span>업스트림 dev 커밋</span>
            <strong className="admin-mono">{shortSha(up.devSha)}</strong>
            <small title={up.devMessage ?? undefined}>
              {up.devCommittedAt ? fmtIsoKo(up.devCommittedAt) : "-"}
            </small>
          </div>
          <div className="admin-watch-kv">
            <span>라이브 CDN 패치</span>
            <strong className="admin-mono">{data.cdnPatch.version ?? "-"}</strong>
            <small>
              {data.cdnPatch.error
                ? data.cdnPatch.error
                : data.cdnPatch.version
                  ? "GGG 패치 CDN 응답"
                  : "미조회"}
            </small>
          </div>
        </div>
        {up.devMessage && (
          <p className="admin-watch-commit-msg" title={up.devMessage}>
            최근 커밋: {up.devMessage}
          </p>
        )}
        {up.error && <div className="admin-watch-inline-err">{up.error}</div>}
      </div>

      {/* 2. 원격 거래소 / RePoE 신규 고유 대조 */}
      <div className="admin-watch-section">
        <div className="admin-watch-section-head">
          <Radar size={13} />
          <span>공식 거래소 · RePoE 고유 대조</span>
        </div>
        <div className="admin-watch-stat-row">
          <div className="admin-watch-mini-stat">
            <span>서버 DB 고유</span>
            <strong>{fmtNum(ru.dbUniqueCount)}</strong>
          </div>
          <div className="admin-watch-mini-stat">
            <span>공식 거래소</span>
            <strong>{fmtNum(ru.tradeUniqueCount)}</strong>
            <small className={ru.tradeMissingCount > 0 ? "tone-warn" : "tone-good"}>
              {ru.tradeError
                ? "조회 오류"
                : ru.tradeMissingCount > 0
                  ? `미반영 ${fmtNum(ru.tradeMissingCount)}건`
                  : (ru.tradeExcludedCount ?? 0) > 0
                    ? `누락 없음 (제외 ${fmtNum(ru.tradeExcludedCount)}건)`
                    : "누락 없음"}
            </small>
          </div>
          <div className="admin-watch-mini-stat">
            <span>RePoE</span>
            <strong>{fmtNum(ru.repoeUniqueCount)}</strong>
            <small className={ru.repoeMissingCount > 0 ? "tone-warn" : "tone-good"}>
              {ru.repoeError
                ? "조회 오류"
                : ru.repoeMissingCount > 0
                  ? `미반영 ${fmtNum(ru.repoeMissingCount)}건`
                  : (ru.repoeExcludedCount ?? 0) > 0
                    ? `누락 없음 (제외 ${fmtNum(ru.repoeExcludedCount)}건)`
                    : "누락 없음"}
            </small>
          </div>
        </div>

        {ru.tradeError && <div className="admin-watch-inline-err">거래소: {ru.tradeError}</div>}
        {ru.repoeError && <div className="admin-watch-inline-err">RePoE: {ru.repoeError}</div>}

        {ru.tradeMissingSample.length > 0 && (
          <details className="admin-watch-details">
            <summary>
              공식 거래소 미반영 고유 후보 ({fmtNum(ru.tradeMissingCount)}건
              {ru.tradeMissingCount > ru.tradeMissingSample.length
                ? ` 중 상위 ${ru.tradeMissingSample.length}건`
                : ""}
              )
            </summary>
            <ul className="admin-watch-sample-list">
              {ru.tradeMissingSample.map((item) => (
                <li key={`${item.category}-${item.name}-${item.baseType}`}>
                  <strong>{item.name}</strong>
                  <span>
                    {item.baseType} · {item.category}
                  </span>
                </li>
              ))}
            </ul>
          </details>
        )}

        {ru.repoeMissingSample.length > 0 && (
          <details className="admin-watch-details">
            <summary>
              RePoE 미반영 고유 후보 ({fmtNum(ru.repoeMissingCount)}건
              {ru.repoeMissingCount > ru.repoeMissingSample.length
                ? ` 중 상위 ${ru.repoeMissingSample.length}건`
                : ""}
              )
            </summary>
            <ul className="admin-watch-sample-list">
              {ru.repoeMissingSample.map((item) => (
                <li key={`${item.itemClass}-${item.name}`}>
                  <strong>{item.name}</strong>
                  <span>{item.itemClass}</span>
                </li>
              ))}
            </ul>
          </details>
        )}

        {((ru.tradeExcludedSample?.length ?? 0) > 0 || (ru.repoeExcludedSample?.length ?? 0) > 0) && (
          <details className="admin-watch-details is-muted">
            <summary>
              알려진 제외 항목 — 거래소 {fmtNum(ru.tradeExcludedCount ?? 0)}건 · RePoE{" "}
              {fmtNum(ru.repoeExcludedCount ?? 0)}건 (레이스 보상·미공개·레거시)
            </summary>
            <ul className="admin-watch-sample-list">
              {(ru.tradeExcludedSample ?? []).map((item) => (
                <li key={`tx-${item.name}`}>
                  <strong>{item.name}</strong>
                  <span>
                    거래소 · {item.reason}
                  </span>
                </li>
              ))}
              {(ru.repoeExcludedSample ?? []).map((item) => (
                <li key={`rx-${item.name}`}>
                  <strong>{item.name}</strong>
                  <span>
                    RePoE · {item.reason}
                  </span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>

      {/* 3. 운영 DB · i18n · 오버레이 건전성 */}
      <div className="admin-watch-section">
        <div className="admin-watch-section-head">
          <Database size={13} />
          <span>운영 DB · 한국어 사전 · 보강 오버레이</span>
        </div>
        <div className="admin-watch-health-chips">
          <span className="admin-watch-chip">장비 {fmtNum(h.items)}</span>
          <span className="admin-watch-chip">젬 {fmtNum(h.gems)}</span>
          <span className="admin-watch-chip">소켓 {fmtNum(h.socketables)}</span>
          <span className={`admin-watch-chip ${h.iconMissing > 0 ? "is-err" : "is-ok"}`}>
            아이콘 누락 {fmtNum(h.iconMissing)}
          </span>
          <span className={`admin-watch-chip ${h.iconBlank > 0 ? "is-warn" : "is-ok"}`}>
            빈 아이콘 {fmtNum(h.iconBlank)}
          </span>
          <span className={`admin-watch-chip ${h.exportErrors > 0 ? "is-warn" : "is-ok"}`}>
            DB 오류 {fmtNum(h.exportErrors)}
          </span>
          <span className="admin-watch-chip">
            KO 사전 아이템 {fmtNum(h.i18nItems)} · 젬 {fmtNum(h.i18nGems)}
          </span>
          <span className="admin-watch-chip">
            KO 서사 {fmtNum(h.flavourWithKo)} / {fmtNum(h.flavourTotal)}
          </span>
          {isPoe2 && (
            <span className={`admin-watch-chip ${hasRetire ? "is-info" : ""}`}>
              1.0 보강 고유 {fmtNum(data.overlay.count)}종
            </span>
          )}
        </div>
        {hasHealthIssue && (
          <p className="admin-watch-note tone-warn">
            운영 번들에 아이콘 누락 또는 추출 오류가 있습니다. DB 재빌드 로그를 확인하세요.
          </p>
        )}
        {hasRetire && (
          <details className="admin-watch-details" open>
            <summary>업스트림 반영 완료 — 오버레이 퇴역 후보 ({data.overlay.retiredCandidates.length}건)</summary>
            <ul className="admin-watch-sample-list">
              {data.overlay.retiredCandidates.map((entry) => (
                <li key={entry}>
                  <strong>{entry}</strong>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>

      {/* 4. GGG 공식 패치노트 */}
      <div className="admin-watch-section">
        <div className="admin-watch-section-head">
          <Newspaper size={13} />
          <span>GGG 공식 패치노트 (최신 {data.patchNotes.length}건)</span>
        </div>
        {data.patchNotesError ? (
          <div className="admin-watch-inline-err">{data.patchNotesError}</div>
        ) : data.patchNotes.length === 0 ? (
          <p className="admin-watch-note">아직 수집된 패치노트가 없습니다.</p>
        ) : (
          <ul className="admin-watch-notes-list">
            {data.patchNotes.map((note) => (
              <li key={note.id || note.url}>
                {isSafeExternalUrl(note.url) ? (
                  <a href={note.url} target="_blank" rel="noreferrer">
                    <span>{note.title}</span>
                    <ExternalLink size={11} />
                  </a>
                ) : (
                  <span>{note.title}</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </article>
  );
};

export const AdminUpdatesPanel: React.FC<Props> = ({
  refreshSeq,
  onUnauthorized,
  onForbidden,
  onError,
  onSummaryChange,
}) => {
  const [data, setData] = useState<AdminUpdateWatchResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [manualChecking, setManualChecking] = useState(false);
  const [cooldownSec, setCooldownSec] = useState(0);
  const [actionNotice, setActionNotice] = useState<{
    tone: "ok" | "warn" | "err";
    text: string;
  } | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const reqSeqRef = useRef(0);

  const handleApiError = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      if (err instanceof ApiError && err.status === 403 && err.code === "admin_forbidden") {
        onForbidden();
        return;
      }
      onError(err);
    },
    [onUnauthorized, onForbidden, onError],
  );

  const applySnapshot = useCallback((res: AdminUpdateWatchResponse) => {
    const summary = watchSummary(res);
    setData(res);
    setCooldownSec(Math.max(0, Math.ceil(res?.cooldownRemainingSec || 0)));
    onSummaryChange?.(summary);
    return summary;
  }, [onSummaryChange]);

  const fetchSnapshot = useCallback(
    async (silent = false) => {
      const seq = ++reqSeqRef.current;
      if (!silent) setLoading(true);
      try {
        const res = await api.adminUpdateWatch();
        if (seq !== reqSeqRef.current) return;
        applySnapshot(res);
        if (!res?.checking) setActionNotice(null);
      } catch (err) {
        if (seq !== reqSeqRef.current) return;
        handleApiError(err);
      } finally {
        if (!silent && seq === reqSeqRef.current) {
          setLoading(false);
        }
      }
    },
    [handleApiError, applySnapshot],
  );

  useEffect(() => {
    void fetchSnapshot(data !== null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshSeq]);

  // 쿨다운 카운트다운(초 단위)
  useEffect(() => {
    if (cooldownSec <= 0) return;
    const timer = window.setInterval(() => {
      setCooldownSec((prev) => (prev > 1 ? prev - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [cooldownSec]);

  // 백그라운드 스케줄러나 다른 탭에서 점검이 진행 중이면 완료될 때까지 3초마다 상태를 다시 읽는다.
  useEffect(() => {
    if (!data?.checking || manualChecking) return;
    const timer = window.setInterval(() => {
      void fetchSnapshot(true);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [data?.checking, manualChecking, fetchSnapshot]);

  const handleRunManualCheck = async () => {
    setManualChecking(true);
    setActionNotice(null);
    try {
      const res = await api.adminUpdateWatchCheck();
      const summary = applySnapshot(res);
      if (res?.status === "error") {
        setActionNotice({
          tone: "err",
          text: res.lastError || "원격 점검 중 일부 소스에서 오류가 발생했습니다.",
        });
      } else if (!summary || summary.status === "never_run") {
        setActionNotice({ tone: "warn", text: "원격 점검 결과를 확인할 수 없습니다." });
      } else if (summary.newAlertCount > 0) {
        setActionNotice({
          tone: "warn",
          text: `원격 점검 완료 — 새 변경 항목 ${summary.newAlertCount}건 감지됨`,
        });
      } else if (summary.attentionCount > 0) {
        setActionNotice({
          tone: "warn",
          text: `원격 점검 완료 — 확인 필요 항목 ${summary.attentionCount}건`,
        });
      } else {
        setActionNotice({
          tone: "ok",
          text: "원격 점검 완료 — 새 패치나 누락 항목이 없습니다.",
        });
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        const retry =
          typeof err.retryAfter === "number" && err.retryAfter > 0 ? Math.ceil(err.retryAfter) : 30;
        setCooldownSec(retry);
        setActionNotice({
          tone: "warn",
          text: `잠시 후 다시 점검할 수 있습니다 (${retry}초 대기).`,
        });
      } else if (err instanceof ApiError && err.status === 409) {
        setActionNotice({
          tone: "warn",
          text: "이미 원격 점검이 실행 중입니다. 완료되면 자동으로 갱신됩니다.",
        });
        void fetchSnapshot(true);
      } else {
        handleApiError(err);
      }
    } finally {
      setManualChecking(false);
    }
  };

  const handleCopyCommand = async (key: string, cmd: string) => {
    const ok = await copyTextToClipboard(cmd);
    if (ok) {
      setCopiedKey(key);
      window.setTimeout(() => {
        setCopiedKey((curr) => (curr === key ? null : curr));
      }, 1800);
    }
  };

  const sortedAlerts = useMemo(() => {
    if (!data?.alerts) return null;
    const weight = (a: AdminUpdateWatchAlert) =>
      (a.isNew ? 0 : 10) + (a.severity === "error" ? 0 : a.severity === "warn" ? 1 : 2);
    return [...data.alerts].sort((a, b) => weight(a) - weight(b));
  }, [data?.alerts]);

  const handleDeployCompleted = useCallback(() => {
    void fetchSnapshot(true);
  }, [fetchSnapshot]);

  const summary = watchSummary(data);
  const statusMeta = summary
    ? STATUS_META[summary.status]
    : { label: "상태 미확인", tone: "is-warn" };
  const isCheckingNow = manualChecking || Boolean(data?.checking);
  const isCheckDisabled = isCheckingNow || cooldownSec > 0;

  return (
    <div className="admin-watch-root">
      {/* 0. 운영 서버 수동 배포 · 업스트림 자동화 컨트롤 카드 */}
      <AdminDeployCard
        refreshSeq={refreshSeq}
        poe2UpdateAvailable={data?.games?.poe2?.upstream?.updateAvailable}
        poe1UpdateAvailable={data?.games?.poe1?.upstream?.updateAvailable}
        onUnauthorized={onUnauthorized}
        onForbidden={onForbidden}
        onError={onError}
        onDeployCompleted={handleDeployCompleted}
      />

      {loading && !data ? (
        <div className="admin-panel admin-watch-loading">
          <Loader2 size={18} className="spin" />
          <span>원격 패치·데이터 감시 상태를 불러오는 중…</span>
        </div>
      ) : (
        <>
          {/* 1. 상단 제어·요약 바 */}
          <section className="admin-panel admin-watch-hero">
        <div className="admin-watch-hero-left">
          <div className="admin-watch-title-row">
            <Radar size={18} className="tone-gold" />
            <h2>운영 서버 원격 패치 · 데이터 감시</h2>
            <span className={`admin-watch-pill ${statusMeta.tone}`}>{statusMeta.label}</span>
            {summary && summary.newAlertCount > 0 && (
              <span className="admin-watch-pill is-warn">
                신규 {fmtNum(summary.newAlertCount)}건
              </span>
            )}
          </div>
          <p className="admin-watch-subtitle">
            GGPK 없이 운영 서버에서 업스트림 PoB1/PoB2, GGG 공식 패치노트·거래소, RePoE, 서버 DB 건전성을 주기적으로 대조합니다.
          </p>
          <div className="admin-watch-meta-row">
            <span>
              <Clock size={12} /> 마지막 점검: <strong>{fmtIsoKo(data?.lastCheckedAt)}</strong>
            </span>
            <span>
              다음 자동 점검:{" "}
              <strong>
                {data?.schedulerEnabled ? fmtIsoKo(data?.nextCheckAt) : "수동 모드"}
              </strong>
            </span>
            <span>
              주기:{" "}
              <strong>
                {data?.schedulerEnabled ? fmtInterval(data.intervalSec) : "비활성"}
              </strong>
            </span>
            <span>
              <Bell size={12} /> 웹훅 알림:{" "}
              <strong className={data?.webhookConfigured ? "tone-good" : "tone-muted"}>
                {data?.webhookConfigured ? "연동됨" : "미설정"}
              </strong>
            </span>
          </div>
        </div>
        <div className="admin-watch-hero-actions">
          <button
            type="button"
            className="btn btn-gold btn-sm"
            disabled={isCheckDisabled}
            onClick={() => void handleRunManualCheck()}
          >
            {isCheckingNow ? (
              <Loader2 size={14} className="spin" />
            ) : (
              <RefreshCw size={14} />
            )}
            <span>
              {isCheckingNow
                ? "원격 점검 중…"
                : cooldownSec > 0
                  ? `재점검 대기 (${cooldownSec}s)`
                  : "지금 원격 점검"}
            </span>
          </button>
        </div>
      </section>

      {actionNotice && (
        <div
          className={actionNotice.tone === "err" ? "admin-err-banner" : "admin-watch-notice"}
          role={actionNotice.tone === "err" ? "alert" : "status"}
        >
          {actionNotice.tone === "err" ? (
            <ShieldAlert size={14} />
          ) : actionNotice.tone === "warn" ? (
            <AlertTriangle size={14} />
          ) : (
            <CheckCircle2 size={14} />
          )}
          <span>{actionNotice.text}</span>
        </div>
      )}

      {data?.lastError && actionNotice?.text !== data.lastError && (
        <div className="admin-err-banner" role="alert">
          <ShieldAlert size={15} />
          <span>최근 점검 오류: {data.lastError}</span>
        </div>
      )}

      {/* 2. 현재 확인 필요 / 신규 경보 목록 */}
      <section className="admin-panel">
        <div className="admin-panel-head">
          <h3 className="admin-watch-h3">
            <AlertTriangle size={15} />
            <span>
              현재 경보 · 확인 항목 ({fmtNum(sortedAlerts?.length)}건)
            </span>
          </h3>
          {data?.status === "never_run" && (
            <span className="admin-watch-hint">
              아직 원격 점검 이력이 없습니다. 우측 상단 [지금 원격 점검]을 눌러 첫 기준선을 기록하세요.
            </span>
          )}
        </div>
        {!sortedAlerts || (!summary && sortedAlerts.length === 0) ? (
          <div className="admin-watch-empty">현재 경보를 확인할 수 없습니다.</div>
        ) : sortedAlerts.length === 0 ? (
          <div className="admin-watch-empty">
            <CheckCircle2 size={16} className="tone-good" />
            <span>
              {data?.status === "never_run"
                ? "최초 원격 점검 전입니다."
                : "현재 확인이 필요한 신규 패치·업스트림 업데이트·미반영 고유 경보가 없습니다."}
            </span>
          </div>
        ) : (
          <ul className="admin-watch-alert-list">
            {sortedAlerts.map((alert) => (
              <li
                key={alert.id}
                className={`admin-watch-alert-item ${severityTone(alert.severity)} ${
                  alert.isNew ? "is-new" : ""
                }`}
              >
                <div className="admin-watch-alert-top">
                  {alert.isNew && <span className="admin-watch-new-tag">NEW</span>}
                  <span
                    className={`admin-watch-game-tag ${
                      alert.game === "poe2" ? "is-poe2" : "is-poe1"
                    }`}
                  >
                    {alert.game?.toUpperCase() ?? "-"}
                  </span>
                  <span className={`admin-watch-pill ${severityTone(alert.severity)}`}>
                    {alertKindLabel(alert.kind)}
                  </span>
                  <strong className="admin-watch-alert-title">{alert.title}</strong>
                  {isSafeExternalUrl(alert.url) && (
                    <a
                      className="admin-watch-ext"
                      href={alert.url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      원문
                      <ExternalLink size={11} />
                    </a>
                  )}
                </div>
                <p className="admin-watch-alert-detail">{alert.detail}</p>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* 3. PoE 2 / PoE 1 게임별 상세 비교 카드 */}
      {data && (
        <section className="admin-grid-2">
          <GameWatchCard game="poe2" data={data.games?.poe2} />
          <GameWatchCard game="poe1" data={data.games?.poe1} />
        </section>
      )}

      {/* 4. 최근 감지 이력 + 로컬 GGPK 1회 반영 명령어 */}
      <section className="admin-grid-2">
        <article className="admin-panel">
          <div className="admin-panel-head">
            <h3 className="admin-watch-h3">
              <Clock size={15} />
              <span>최근 변경 감지 이력 ({fmtNum(data?.recentEvents?.length)}건)</span>
            </h3>
          </div>
          {!data?.recentEvents ? (
            <div className="admin-watch-empty">최근 변경 이력을 확인할 수 없습니다.</div>
          ) : !data.recentEvents.length ? (
            <div className="admin-watch-empty">
              <span>직전 점검 대비 새로 기록된 변경 이력이 아직 없습니다.</span>
            </div>
          ) : (
            <ul className="admin-watch-events-list">
              {data.recentEvents.map((ev, idx) => (
                <li key={`${ev.detectedAt}-${ev.game}-${ev.kind}-${idx}`}>
                  <div className="admin-watch-event-head">
                    <span className="admin-mono">{fmtIsoKo(ev.detectedAt)}</span>
                    <span
                      className={`admin-watch-game-tag ${
                        ev.game === "poe2" ? "is-poe2" : "is-poe1"
                      }`}
                    >
                      {ev.game?.toUpperCase() ?? "-"}
                    </span>
                    <span className={`admin-watch-pill ${severityTone(ev.severity)}`}>
                      {alertKindLabel(ev.kind)}
                    </span>
                    {isSafeExternalUrl(ev.url) && (
                      <a
                        className="admin-watch-ext"
                        href={ev.url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        링크 <ExternalLink size={10} />
                      </a>
                    )}
                  </div>
                  <strong>{ev.title}</strong>
                  <p>{ev.detail}</p>
                </li>
              ))}
            </ul>
          )}
        </article>

        <article className="admin-panel">
          <div className="admin-panel-head">
            <h3 className="admin-watch-h3">
              <Terminal size={15} />
              <span>한국어 사전 · DB 동기화 명령어</span>
            </h3>
          </div>
          <p className="admin-watch-subtitle">
            한국어 사전·서사는 GGG 패치 CDN(<code>--from-cdn</code>)으로 GGPK 없이 원격 자동/수동 추출할 수 있으며, 필요 시 로컬 GGPK 명령어도 함께 지원합니다.
          </p>
          {data?.recommendedCommands && (
            <div className="admin-watch-cmd-list">
              {(
                [
                  ...(data.recommendedCommands.i18nSyncCdn
                    ? ([
                        [
                          "i18nSyncCdn",
                          "1. 원격 CDN 한국어 동기화 (GGPK 불필요 · 무인 지원)",
                          data.recommendedCommands.i18nSyncCdn,
                        ],
                      ] as const)
                    : []),
                  ["i18nSync", "2. 로컬 GGPK 한국어·서사 동기화", data.recommendedCommands.i18nSync],
                  ["dbRebuild", "3. DB 번들 재빌드 · 이력 캡처", data.recommendedCommands.dbRebuild],
                  ["iconCheck", "4. 아이콘 누락 전수 검증", data.recommendedCommands.iconCheck],
                ] as const
              ).map(([key, label, cmd]) => (
                <div className="admin-watch-cmd-item" key={key}>
                  <div className="admin-watch-cmd-head">
                    <span>{label}</span>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => void handleCopyCommand(key, cmd)}
                    >
                      {copiedKey === key ? <Check size={12} /> : <Copy size={12} />}
                      <span>{copiedKey === key ? "복사됨" : "복사"}</span>
                    </button>
                  </div>
                  <code>{cmd}</code>
                </div>
              ))}
            </div>
          )}
        </article>
      </section>
        </>
      )}
    </div>
  );
};
