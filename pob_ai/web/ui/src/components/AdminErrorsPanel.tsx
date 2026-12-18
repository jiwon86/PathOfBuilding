// 운영자 대시보드 전용 실시간 에러·이상 로그 및 저장 빌드 이상 스캔 페이지 (/admin/errors)
// 서버 장애(5xx)·혼잡(503/429)·API 요청 및 화면 오류·아이템 복붙 차단·빌드 무기 누락/스킬 비활성 이상을 실시간으로 조회한다.

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Copy,
  ExternalLink,
  FileText,
  Loader2,
  RefreshCw,
  Search,
  ServerCrash,
  ShieldAlert,
  Swords,
  Wrench,
} from "lucide-react";
import { ApiError, api } from "../api";
import { copyTextToClipboard } from "../sessionStorage";
import type {
  AdminClientFilter,
  AdminClientKind,
  AdminErrorCategory,
  AdminErrorLevel,
  AdminErrorLogCounts,
  AdminErrorLogRow,
  AdminErrorLogsSummary,
  AdminSessionAnomaliesResponse,
  GameId,
} from "../types";

interface Props {
  refreshSeq: number;
  onUnauthorized: () => void;
  onForbidden: () => void;
  onError: (err: unknown) => void;
  onSummaryChange?: (counts: AdminErrorLogCounts) => void;
}

type ErrorSubTab = "stream" | "anomalies";

const PAGE_LIMIT = 40;

const CATEGORY_META: Record<
  AdminErrorCategory,
  { label: string; shortLabel: string; tone: string }
> = {
  server_error: { label: "서버 장애 (5xx)", shortLabel: "서버 장애", tone: "is-err" },
  import_anomaly: { label: "빌드·무기 이상", shortLabel: "빌드 이상", tone: "is-anomaly" },
  item_error: { label: "아이템·복붙 차단", shortLabel: "아이템 오류", tone: "is-warn" },
  client_error: { label: "API 요청 · 화면 오류", shortLabel: "클라이언트 오류", tone: "is-client" },
  capacity_busy: { label: "혼잡·한도 제한 (503/429)", shortLabel: "혼잡·제한", tone: "is-busy" },
  bot_probe: { label: "봇 스캔 (404)", shortLabel: "봇 스캔", tone: "is-client" },
};

const ANOMALY_CODE_LABELS: Record<string, string> = {
  xml_item_dropped: "XML 아이템 드랍",
  weapon1_missing_with_skill: "주무기 누락 + 스킬 존재",
  weapon1_missing_with_offhand: "주무기 누락 + 보조무기만 장착",
  weapon1_missing_all_empty: "주무기 누락 (장비 5칸+)",
  main_skill_disabled: "주 스킬 비활성",
  weapon_swap_empty_weapon1: "빈 주무기 세트 반복 전환",
};

const WINDOW_OPTIONS: Array<{ hours: number; label: string }> = [
  { hours: 1, label: "최근 1시간" },
  { hours: 6, label: "최근 6시간" },
  { hours: 24, label: "최근 24시간" },
  { hours: 72, label: "최근 3일" },
  { hours: 168, label: "최근 7일" },
  { hours: 336, label: "최근 14일" },
];

function fmtNum(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "-";
  return Math.round(v).toLocaleString();
}

function fmtIsoLocal(iso: string | null | undefined): string {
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

function fmtIsoTimeShort(iso: string | null | undefined): string {
  if (!iso) return "-";
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "-";
  return new Date(ms).toLocaleTimeString("ko-KR", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function formatErrorClientLabel(
  clientKind: AdminClientKind | null | undefined,
  mobile: boolean,
  appVersion?: string | null,
): { label: string; cls: string } {
  const ver = appVersion ? ` v${appVersion}` : "";
  if (clientKind === "desktop_overlay") {
    return { label: `앱 오버레이${ver}`, cls: "is-desktop-overlay" };
  }
  if (clientKind === "desktop_app") {
    return { label: `앱 본창${ver}`, cls: "is-desktop-app" };
  }
  if (clientKind === "mobile" || mobile) {
    return { label: "모바일", cls: "is-mobile" };
  }
  return { label: "PC 웹", cls: "is-web" };
}

export function renderDetailSection(
  row: AdminErrorLogRow,
  opts?: {
    copiedClipboard?: boolean;
    onCopyClipboard?: (text: string) => void;
  },
): React.ReactNode {
  const detail = row.detail && Object.keys(row.detail).length > 0 ? row.detail : null;
  const itemClipboard =
    typeof row.itemClipboard === "string" && row.itemClipboard.trim().length > 0
      ? row.itemClipboard
      : null;
  if (!detail && !itemClipboard) {
    return null;
  }
  const unresolvedLines =
    detail && Array.isArray(detail.unresolvedLines)
      ? (detail.unresolvedLines as string[])
      : [];
  const droppedItems =
    detail && Array.isArray(detail.droppedItems)
      ? (detail.droppedItems as Array<{ slot?: string; item?: string }>)
      : [];
  const weapon1Skills =
    detail && Array.isArray(detail.weapon1Skills)
      ? (detail.weapon1Skills as string[])
      : [];
  const otherWeapons =
    detail && detail.otherWeapons && typeof detail.otherWeapons === "object"
      ? (detail.otherWeapons as Record<string, string | null>)
      : null;
  const copiedClipboard = Boolean(opts?.copiedClipboard);

  return (
    <div className="admin-err-detail-box">
      <div className="admin-err-detail-kv">
        {row.feature && (
          <span>
            <b>기능</b> {row.feature}
          </span>
        )}
        {row.country && (
          <span>
            <b>국가</b> {row.country}
          </span>
        )}
        <span>
          <b>클라이언트</b>{" "}
          {formatErrorClientLabel(row.clientKind, row.mobile, row.appVersion).label}
        </span>
        {detail && typeof detail.className === "string" && detail.className && (
          <span>
            <b>직업</b> {detail.className}
            {typeof detail.ascendancy === "string" && detail.ascendancy !== "None"
              ? ` / ${detail.ascendancy}`
              : ""}
            {typeof detail.level === "number" ? ` Lv.${detail.level}` : ""}
          </span>
        )}
        {detail && typeof detail.sourceProvider === "string" && detail.sourceProvider && (
          <span>
            <b>출처</b> {detail.sourceProvider}
          </span>
        )}
        {detail && typeof detail.fromCharImport === "boolean" && (
          <span>
            <b>가져오기 유형</b>{" "}
            {detail.fromCharImport ? "캐릭터/poe.ninja (Unique ID)" : "일반 PoB XML"}
          </span>
        )}
        {detail && typeof detail.slot === "string" && detail.slot && (
          <span>
            <b>슬롯</b> {detail.slot}
          </span>
        )}
        {detail && typeof detail.weapon2 === "string" && detail.weapon2 && (
          <span>
            <b>보조무기</b> {detail.weapon2}
          </span>
        )}
        {detail && typeof detail.disableReason === "string" && detail.disableReason && (
          <span>
            <b>비활성 사유</b> {detail.disableReason}
          </span>
        )}
        {detail && typeof detail.boundary === "string" && detail.boundary && (
          <span>
            <b>영역</b> <code>{detail.boundary}</code>
          </span>
        )}
        {detail && typeof detail.component === "string" && detail.component && (
          <span>
            <b>컴포넌트</b> <code>{detail.component}</code>
          </span>
        )}
        {detail && typeof detail.reason === "string" && detail.reason && (
          <span>
            <b>원인</b> <code>{detail.reason}</code>
          </span>
        )}
        {detail && typeof detail.method === "string" && detail.method && (
          <span>
            <b>메서드</b> <code>.{detail.method}()</code>
          </span>
        )}
        {detail && typeof detail.build === "string" && detail.build && (
          <span>
            <b>빌드</b> <code>{detail.build}</code>
          </span>
        )}
      </div>

      {unresolvedLines.length > 0 && (
        <div className="admin-err-detail-list">
          <strong>미해석 클립보드 줄 ({unresolvedLines.length}건)</strong>
          <ul>
            {unresolvedLines.map((ln, idx) => (
              <li key={idx}>
                <code>{ln}</code>
              </li>
            ))}
          </ul>
        </div>
      )}

      {itemClipboard && (
        <div className="admin-err-clipboard-box">
          <div className="admin-err-clipboard-head">
            <strong>
              <FileText size={13} />
              <span>실패한 아이템 원문 (메모·ID 제거 · 7일 후 자동 파기)</span>
            </strong>
            <button
              type="button"
              className={`admin-err-clipboard-copy ${copiedClipboard ? "is-copied" : ""}`}
              onClick={() => opts?.onCopyClipboard?.(itemClipboard)}
            >
              {copiedClipboard ? <Check size={12} /> : <Copy size={12} />}
              <span>{copiedClipboard ? "복사됨" : "원문 복사"}</span>
            </button>
          </div>
          <pre className="admin-err-clipboard-pre">{itemClipboard}</pre>
        </div>
      )}

      {droppedItems.length > 0 && (
        <div className="admin-err-detail-list">
          <strong>원본 XML에서 누락된 아이템 ({droppedItems.length}건)</strong>
          <ul>
            {droppedItems.map((entry, idx) => (
              <li key={idx}>
                <code>{entry.slot || "-"}</code>: {entry.item || "-"}
              </li>
            ))}
          </ul>
        </div>
      )}

      {weapon1Skills.length > 0 && (
        <div className="admin-err-detail-list">
          <strong>Weapon 1 소속 스킬</strong>
          <p>{weapon1Skills.join(" / ")}</p>
        </div>
      )}

      {otherWeapons && Object.keys(otherWeapons).length > 0 && (
        <div className="admin-err-detail-list">
          <strong>다른 무기 슬롯 상태</strong>
          <ul>
            {Object.entries(otherWeapons).map(([slot, label]) => (
              <li key={slot}>
                <code>{slot}</code>: {label ?? "-"}
              </li>
            ))}
          </ul>
        </div>
      )}

      {detail && (
        <details className="admin-err-raw-json">
          <summary>원본 상세 JSON 보기</summary>
          <pre>{JSON.stringify(detail, null, 2)}</pre>
        </details>
      )}
    </div>
  );
}

export const AdminErrorsPanel: React.FC<Props> = ({
  refreshSeq,
  onUnauthorized,
  onForbidden,
  onError,
  onSummaryChange,
}) => {
  const [subTab, setSubTab] = useState<ErrorSubTab>("stream");

  // 실시간 에러 로그 스트림 상태
  const [summary, setSummary] = useState<AdminErrorLogsSummary | null>(null);
  const [items, setItems] = useState<AdminErrorLogRow[] | null>(null);
  const [total, setTotal] = useState<number | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<"all" | AdminErrorCategory>("all");
  const [levelFilter, setLevelFilter] = useState<"all" | AdminErrorLevel>("all");
  const [gameFilter, setGameFilter] = useState<"all" | GameId>("all");
  const [clientFilter, setClientFilter] = useState<AdminClientFilter>("all");
  const [hours, setHours] = useState<number>(24);
  const [queryInput, setQueryInput] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [loadingLogs, setLoadingLogs] = useState(false);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [copiedClipboardId, setCopiedClipboardId] = useState<number | null>(null);
  const copiedTimerRef = useRef<number | null>(null);

  // 저장 빌드 이상 스캔 상태
  const [anomalyGame, setAnomalyGame] = useState<"all" | GameId>("poe2");
  const [anomalies, setAnomalies] = useState<AdminSessionAnomaliesResponse | null>(null);
  const [loadingAnomalies, setLoadingAnomalies] = useState(false);
  const [localErr, setLocalErr] = useState<string | null>(null);

  // 콜백 props를 ref에 보관해 부모 리렌더 시 불필요한 재요청 루프를 차단한다.
  const callbacksRef = useRef({ onUnauthorized, onForbidden, onError, onSummaryChange });
  callbacksRef.current = { onUnauthorized, onForbidden, onError, onSummaryChange };
  const logsReqSeqRef = useRef(0);
  const anomalyReqSeqRef = useRef(0);
  const lastRefreshSeqRef = useRef(0);

  const handleFailure = useCallback((err: unknown) => {
    if (err instanceof ApiError) {
      if (err.status === 401) {
        callbacksRef.current.onUnauthorized();
        return;
      }
      if (err.status === 403 && err.code === "admin_forbidden") {
        callbacksRef.current.onForbidden();
        return;
      }
      setLocalErr(`${err.message} (HTTP ${err.status})`);
      return;
    }
    callbacksRef.current.onError(err);
  }, []);

  // 검색 입력 300ms 디바운스
  useEffect(() => {
    const timer = window.setTimeout(() => {
      const next = queryInput.trim();
      setAppliedQuery((prev) => {
        if (prev !== next) setOffset(0);
        return next;
      });
    }, 300);
    return () => window.clearTimeout(timer);
  }, [queryInput]);

  const loadLogs = useCallback(
    async (silent = false) => {
      const reqSeq = ++logsReqSeqRef.current;
      if (!silent) setLoadingLogs(true);
      try {
        const res = await api.adminErrorLogs({
          category: categoryFilter,
          level: levelFilter,
          game: gameFilter,
          client: clientFilter,
          hours,
          q: appliedQuery,
          limit: PAGE_LIMIT,
          offset,
        });
        if (reqSeq !== logsReqSeqRef.current) return;
        setLocalErr(null);
        setSummary(res?.summary ?? null);
        setItems(res?.items ?? null);
        setTotal(res?.total ?? null);
        // 24시간·전체 게임·전체 클라이언트 조회일 때 상단 탭 배지를 실시간 동기화한다.
        if (res?.summary && hours === 24 && gameFilter === "all" && clientFilter === "all") {
          callbacksRef.current.onSummaryChange?.({
            total24h: res.summary.total,
            serverErrors24h: res.summary.serverErrors,
            itemErrors24h: res.summary.itemErrors,
            importAnomalies24h: res.summary.importAnomalies,
            clientErrors24h: res.summary.clientErrors,
            capacityBusy24h: res.summary.capacityBusy,
          });
        }
      } catch (err) {
        if (reqSeq !== logsReqSeqRef.current) return;
        handleFailure(err);
      } finally {
        if (!silent && reqSeq === logsReqSeqRef.current) setLoadingLogs(false);
      }
    },
    [
      categoryFilter,
      levelFilter,
      gameFilter,
      clientFilter,
      hours,
      appliedQuery,
      offset,
      handleFailure,
    ],
  );

  const loadAnomalies = useCallback(
    async (silent = false) => {
      const reqSeq = ++anomalyReqSeqRef.current;
      if (!silent) setLoadingAnomalies(true);
      try {
        const res = await api.adminSessionAnomalies({
          game: anomalyGame,
          limit: 200,
        });
        if (reqSeq !== anomalyReqSeqRef.current) return;
        setLocalErr(null);
        setAnomalies(res);
      } catch (err) {
        if (reqSeq !== anomalyReqSeqRef.current) return;
        handleFailure(err);
      } finally {
        if (!silent && reqSeq === anomalyReqSeqRef.current) setLoadingAnomalies(false);
      }
    },
    [anomalyGame, handleFailure],
  );

  useEffect(() => {
    void loadLogs(false);
  }, [loadLogs]);

  useEffect(() => {
    void loadAnomalies(false);
  }, [loadAnomalies]);

  useEffect(() => {
    if (refreshSeq <= 0 || refreshSeq === lastRefreshSeqRef.current) return;
    lastRefreshSeqRef.current = refreshSeq;
    void loadLogs(true);
    void loadAnomalies(true);
  }, [refreshSeq, loadLogs, loadAnomalies]);

  useEffect(() => {
    return () => {
      if (copiedTimerRef.current !== null) {
        window.clearTimeout(copiedTimerRef.current);
      }
    };
  }, []);

  const handleCopyItemClipboard = useCallback(async (rowId: number, text: string) => {
    const ok = await copyTextToClipboard(text);
    if (!ok) return;
    setCopiedClipboardId(rowId);
    if (copiedTimerRef.current !== null) {
      window.clearTimeout(copiedTimerRef.current);
    }
    copiedTimerRef.current = window.setTimeout(() => {
      setCopiedClipboardId((prev) => (prev === rowId ? null : prev));
      copiedTimerRef.current = null;
    }, 1800);
  }, []);

  const hourly = summary?.hourly;
  const maxHourlyBar = useMemo(
    () =>
      Math.max(
        1,
        ...(hourly ?? []).map((h) => h.errors + h.warnings + h.anomalies),
      ),
    [hourly],
  );

  const maxClassTotal = useMemo(
    () => Math.max(1, ...(anomalies?.byClass ?? []).map((c) => c.emptyCount)),
    [anomalies],
  );

  const pageTo = total != null && items ? Math.min(total, offset + items.length) : null;

  return (
    <div className="admin-errors-page">
      {localErr && (
        <div className="admin-err-banner">
          <AlertTriangle size={15} />
          <span>{localErr}</span>
        </div>
      )}

      {/* 1. 상단 KPI 5카드 (클릭 시 카테고리 필터 즉시 적용) */}
      <section className="admin-errors-kpi-grid">
        <button
          type="button"
          className={`admin-kpi-card admin-err-kpi-btn ${
            (summary?.serverErrors ?? 0) > 0 ? "is-danger" : ""
          } ${categoryFilter === "server_error" ? "is-selected" : ""}`}
          onClick={() => {
            setSubTab("stream");
            setOffset(0);
            setCategoryFilter((prev) => (prev === "server_error" ? "all" : "server_error"));
          }}
        >
          <div className="admin-kpi-head">
            <span>서버 장애 (5xx)</span>
            <ServerCrash size={15} />
          </div>
          <strong className={`admin-kpi-val ${(summary?.serverErrors ?? 0) > 0 ? "bad" : ""}`}>
            {fmtNum(summary?.serverErrors)}
          </strong>
          <span className="admin-kpi-sub">미처리 예외 · 500/502/503</span>
        </button>

        <button
          type="button"
          className={`admin-kpi-card admin-err-kpi-btn ${
            (summary?.importAnomalies ?? 0) > 0 ? "is-warn" : ""
          } ${categoryFilter === "import_anomaly" ? "is-selected" : ""}`}
          onClick={() => {
            setSubTab("stream");
            setOffset(0);
            setCategoryFilter((prev) =>
              prev === "import_anomaly" ? "all" : "import_anomaly",
            );
          }}
        >
          <div className="admin-kpi-head">
            <span>빌드·무기 이상 감지</span>
            <Swords size={15} />
          </div>
          <strong
            className={`admin-kpi-val ${(summary?.importAnomalies ?? 0) > 0 ? "gold" : ""}`}
          >
            {fmtNum(summary?.importAnomalies)}
          </strong>
          <span className="admin-kpi-sub">주무기 누락 · 스왑 반복 · 스킬 비활성</span>
        </button>

        <button
          type="button"
          className={`admin-kpi-card admin-err-kpi-btn ${
            categoryFilter === "item_error" ? "is-selected" : ""
          }`}
          onClick={() => {
            setSubTab("stream");
            setOffset(0);
            setCategoryFilter((prev) => (prev === "item_error" ? "all" : "item_error"));
          }}
        >
          <div className="admin-kpi-head">
            <span>아이템·복붙 차단</span>
            <Wrench size={15} />
          </div>
          <strong className="admin-kpi-val">{fmtNum(summary?.itemErrors)}</strong>
          <span className="admin-kpi-sub">한글 미해석 · 베이스 미인식</span>
        </button>

        <button
          type="button"
          className={`admin-kpi-card admin-err-kpi-btn ${
            categoryFilter === "client_error" ? "is-selected" : ""
          }`}
          onClick={() => {
            setSubTab("stream");
            setOffset(0);
            setCategoryFilter((prev) => (prev === "client_error" ? "all" : "client_error"));
          }}
        >
          <div className="admin-kpi-head">
            <span>{CATEGORY_META.client_error.label}</span>
            <ShieldAlert size={15} />
          </div>
          <strong className="admin-kpi-val">{fmtNum(summary?.clientErrors)}</strong>
          <span className="admin-kpi-sub">API 4xx · 화면 로딩 · 렌더링</span>
        </button>

        <button
          type="button"
          className={`admin-kpi-card admin-err-kpi-btn ${
            categoryFilter === "capacity_busy" ? "is-selected" : ""
          }`}
          onClick={() => {
            setSubTab("stream");
            setOffset(0);
            setCategoryFilter((prev) =>
              prev === "capacity_busy" ? "all" : "capacity_busy",
            );
          }}
        >
          <div className="admin-kpi-head">
            <span>혼잡·한도 제한</span>
            <Activity size={15} />
          </div>
          <strong className="admin-kpi-val">{fmtNum(summary?.capacityBusy)}</strong>
          <span className="admin-kpi-sub">워커/번역 503 · 레이트리밋 429</span>
        </button>
      </section>

      {/* 2. 서브탭 전환 (실시간 에러·이상 로그 vs 저장 빌드 이상 스캔) */}
      <div className="admin-errors-subtabs">
        <button
          type="button"
          className={`admin-errors-subtab ${subTab === "stream" ? "active" : ""}`}
          onClick={() => setSubTab("stream")}
        >
          <AlertTriangle size={14} />
          <span>실시간 에러·이상 로그</span>
          <span className="admin-nav-pill">{fmtNum(summary?.total)}</span>
        </button>
        <button
          type="button"
          className={`admin-errors-subtab ${subTab === "anomalies" ? "active" : ""}`}
          onClick={() => setSubTab("anomalies")}
        >
          <Swords size={14} />
          <span>저장 빌드 이상 스캔 (무기 누락·스킬 오류)</span>
          {anomalies && (
            <span
              className={`admin-nav-pill ${anomalies.anomalyCount > 0 ? "is-warn" : ""}`}
            >
              {fmtNum(anomalies.anomalyCount)}건
            </span>
          )}
        </button>
      </div>

      {subTab === "stream" ? (
        <section className="admin-panel">
          <div className="admin-panel-head">
            <div className="admin-fb-title">
              <h3>실시간 에러·이상 로그 ({WINDOW_OPTIONS.find((w) => w.hours === hours)?.label ?? `${hours}시간`})</h3>
              <span className="admin-subpanel-note">
                원시 IP·쿠키·원문 빌드 코드는 저장하지 않습니다 · 실패한 공식 게임 아이템 복사본은 메모·ID 제거 후 7일간 보관
              </span>
            </div>
            <div className="admin-errors-toolbar">
              <div className="admin-users-search">
                <Search size={13} className="admin-users-search-icon" />
                <input
                  type="search"
                  className="input-field"
                  value={queryInput}
                  onChange={(e) => setQueryInput(e.target.value)}
                  placeholder="코드·메시지·경로·세션 ID 검색"
                />
              </div>

              <select
                className="input-field admin-users-sort"
                value={categoryFilter}
                onChange={(e) => {
                  setOffset(0);
                  setCategoryFilter(e.target.value as "all" | AdminErrorCategory);
                }}
                aria-label="카테고리 필터"
              >
                <option value="all">전체 카테고리</option>
                {Object.entries(CATEGORY_META).map(([key, meta]) => (
                  <option key={key} value={key}>
                    {meta.label}
                  </option>
                ))}
              </select>

              <select
                className="input-field admin-users-sort"
                value={levelFilter}
                onChange={(e) => {
                  setOffset(0);
                  setLevelFilter(e.target.value as "all" | AdminErrorLevel);
                }}
                aria-label="심각도 필터"
              >
                <option value="all">전체 심각도</option>
                <option value="error">오류 (error)</option>
                <option value="warn">경고·이상 (warn)</option>
              </select>

              <select
                className="input-field admin-users-sort"
                value={gameFilter}
                onChange={(e) => {
                  setOffset(0);
                  setGameFilter(e.target.value as "all" | GameId);
                }}
                aria-label="게임 필터"
              >
                <option value="all">전체 게임</option>
                <option value="poe2">PoE 2</option>
                <option value="poe1">PoE 1</option>
              </select>

              <select
                className="input-field admin-users-sort"
                value={clientFilter}
                onChange={(e) => {
                  setOffset(0);
                  setClientFilter(e.target.value as AdminClientFilter);
                }}
                aria-label="클라이언트 필터"
              >
                <option value="all">전체 클라이언트</option>
                <option value="desktop">데스크톱 앱</option>
                <option value="web">PC 웹</option>
                <option value="mobile">모바일</option>
              </select>

              <select
                className="input-field admin-users-sort"
                value={hours}
                onChange={(e) => {
                  setOffset(0);
                  setHours(Number(e.target.value));
                }}
                aria-label="조회 기간"
              >
                {WINDOW_OPTIONS.map((w) => (
                  <option key={w.hours} value={w.hours}>
                    {w.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* 시간대별 미니 막대 추이 + 빈발 에러 코드 칩 */}
          <div className="admin-errors-insights">
            <div className="admin-errors-hourly" aria-label="시간대별 에러·이상 추이">
              <div className="admin-errors-hourly-head">
                <span>시간대별 추이 ({hourly ? `${hourly.length}h` : "집계 미확인"})</span>
                <div className="admin-errors-hourly-legend">
                  <span>
                    <i className="dot is-err" /> 장애
                  </span>
                  <span>
                    <i className="dot is-anomaly" /> 빌드이상
                  </span>
                  <span>
                    <i className="dot is-warn" /> 경고
                  </span>
                </div>
              </div>
              <div className="admin-errors-hourly-bars">
                {hourly?.map((pt) => {
                  const totalPt = pt.errors + pt.warnings + pt.anomalies;
                  const heightPct = totalPt > 0 ? Math.max(12, Math.round((totalPt / maxHourlyBar) * 100)) : 4;
                  const errPct = totalPt > 0 ? Math.round((pt.errors / totalPt) * 100) : 0;
                  const anomPct = totalPt > 0 ? Math.round((pt.anomalies / totalPt) * 100) : 0;
                  return (
                    <div
                      key={pt.hour}
                      className="admin-errors-hourly-col"
                      title={`${fmtIsoLocal(pt.hour)} · 장애 ${pt.errors} / 빌드이상 ${pt.anomalies} / 경고 ${pt.warnings}`}
                    >
                      <div
                        className={`admin-errors-hourly-bar ${totalPt === 0 ? "is-empty" : ""}`}
                        style={{ height: `${heightPct}%` }}
                      >
                        {pt.errors > 0 && (
                          <div className="seg is-err" style={{ height: `${errPct}%` }} />
                        )}
                        {pt.anomalies > 0 && (
                          <div className="seg is-anomaly" style={{ height: `${anomPct}%` }} />
                        )}
                        {pt.warnings > 0 && (
                          <div
                            className="seg is-warn"
                            style={{ height: `${Math.max(0, 100 - errPct - anomPct)}%` }}
                          />
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
              <div className="admin-errors-hourly-ticks">
                <span>
                  {fmtIsoTimeShort(hourly?.[0]?.hour)}
                </span>
                <span>
                  {fmtIsoTimeShort(hourly?.[hourly.length - 1]?.hour)}
                </span>
              </div>
            </div>

            <div className="admin-errors-topcodes">
              <div className="admin-errors-hourly-head">
                <span>빈발 코드 Top 8</span>
                {appliedQuery && (
                  <button
                    type="button"
                    className="admin-country-filter-chip"
                    onClick={() => {
                      setQueryInput("");
                      setAppliedQuery("");
                      setOffset(0);
                    }}
                  >
                    검색 초기화 ×
                  </button>
                )}
              </div>
              {!summary?.topCodes ? (
                <div className="admin-empty-box">빈발 코드를 확인할 수 없습니다.</div>
              ) : summary.topCodes.length === 0 ? (
                <div className="admin-empty-box">집계된 에러 코드가 없습니다.</div>
              ) : (
                <div className="admin-errors-code-chips">
                  {summary.topCodes.map((row) => (
                    <button
                      key={row.code}
                      type="button"
                      className={`admin-errors-code-chip ${
                        appliedQuery === row.code ? "is-active" : ""
                      }`}
                      onClick={() => {
                        setOffset(0);
                        setQueryInput((prev) => (prev === row.code ? "" : row.code));
                      }}
                    >
                      <code>{row.code}</code>
                      <b>{fmtNum(row.count)}</b>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* 실시간 로그 목록 */}
          {loadingLogs && !items?.length ? (
            <div className="admin-empty-box">
              <Loader2 size={16} className="spin" /> 에러 로그를 불러오는 중...
            </div>
          ) : !items ? (
            <div className="admin-empty-box">에러 로그 목록을 확인할 수 없습니다.</div>
          ) : items.length === 0 ? (
            <div className="admin-empty-box">
              선택한 기간과 필터에 해당하는 에러·이상 로그가 없습니다.
            </div>
          ) : (
            <div className="admin-errors-list">
              {items.map((row) => {
                const meta = CATEGORY_META[row.category] ?? {
                  label: row.category,
                  shortLabel: row.category,
                  tone: "is-client",
                };
                const isOpen = expandedId === row.id;
                return (
                  <div
                    key={row.id}
                    className={`admin-err-row ${isOpen ? "is-open" : ""} is-lvl-${row.level}`}
                  >
                    <button
                      type="button"
                      className="admin-err-row-btn"
                      onClick={() => setExpandedId(isOpen ? null : row.id)}
                    >
                      <div className="admin-err-row-top">
                        <span className={`pill ${meta.tone}`}>{meta.shortLabel}</span>
                        {row.statusCode != null && (
                          <span
                            className={`admin-err-status ${
                              row.statusCode >= 500
                                ? "is-5xx"
                                : row.statusCode >= 400
                                  ? "is-4xx"
                                  : "is-2xx"
                            }`}
                          >
                            {row.statusCode}
                          </span>
                        )}
                        {row.game && (
                          <span className={`pill game-${row.game}`}>
                            {row.game === "poe2" ? "PoE2" : "PoE1"}
                          </span>
                        )}
                        {(row.clientKind === "desktop_overlay" ||
                          row.clientKind === "desktop_app") && (
                          <span
                            className={`admin-client-pill ${
                              formatErrorClientLabel(row.clientKind, row.mobile, row.appVersion).cls
                            }`}
                          >
                            {formatErrorClientLabel(row.clientKind, row.mobile, row.appVersion).label}
                          </span>
                        )}
                        {row.code && <code className="admin-err-code">{row.code}</code>}
                        <span className="admin-err-path">
                          {row.method ? `${row.method} ` : ""}
                          {row.path ?? ""}
                        </span>
                        <span className="admin-err-ts">{fmtIsoLocal(row.occurredAt)}</span>
                      </div>
                      <div className="admin-err-row-msg">
                        <span>{row.message}</span>
                        <span className="admin-err-row-right">
                          {typeof row.itemClipboard === "string" &&
                            row.itemClipboard.trim().length > 0 && (
                              <span
                                className="admin-err-clipboard-badge"
                                title="정제된 실패 아이템 원문이 보관되어 있습니다"
                              >
                                <FileText size={10} />
                                <span>원문</span>
                              </span>
                            )}
                          {row.country && (
                            <span className="admin-country-code-pill is-sm">
                              {row.country}
                            </span>
                          )}
                          {isOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                        </span>
                      </div>
                    </button>

                    {isOpen && (
                      <div className="admin-err-row-body">
                        {renderDetailSection(row, {
                          copiedClipboard: copiedClipboardId === row.id,
                          onCopyClipboard: (text) => void handleCopyItemClipboard(row.id, text),
                        })}
                        <div className="admin-err-row-links">
                          {row.sessionId && (
                            <a
                              href={`/b/${encodeURIComponent(row.sessionId)}`}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="btn btn-sm"
                            >
                              <ExternalLink size={12} />
                              <span>세션 열기 (/b/{row.sessionId.slice(0, 8)}…)</span>
                            </a>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {/* 페이지네이션 */}
          <div className="admin-users-pager">
            <span>
              {pageTo == null
                ? "-"
                : total === 0 ? "0건" : `${fmtNum(offset + 1)}–${fmtNum(pageTo)} / 전체 ${fmtNum(total)}건`}
            </span>
            <div className="admin-users-pager-btns">
              <button
                type="button"
                className="btn btn-sm"
                disabled={loadingLogs || offset <= 0}
                onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_LIMIT))}
              >
                <ChevronLeft size={13} />
                <span>이전</span>
              </button>
              <button
                type="button"
                className="btn btn-sm"
                disabled={loadingLogs || pageTo == null || total == null || pageTo >= total}
                onClick={() => setOffset((prev) => prev + PAGE_LIMIT)}
              >
                <span>다음</span>
                <ChevronRight size={13} />
              </button>
            </div>
          </div>
        </section>
      ) : (
        <section className="admin-panel">
          <div className="admin-panel-head">
            <div className="admin-fb-title">
              <h3>저장 빌드 이상 실시간 스캔 (무기 누락 · 주 스킬 비활성)</h3>
              <span className="admin-subpanel-note">
                최근 저장된 세션을 스캔해 주무기(Weapon 1)가 빈 채로 저장된 빌드를 즉시 찾아냅니다
                {anomalies?.scannedAt ? ` · 스캔: ${fmtIsoLocal(anomalies.scannedAt)}` : ""}
              </span>
            </div>
            <div className="admin-errors-toolbar">
              <select
                className="input-field admin-users-sort"
                value={anomalyGame}
                onChange={(e) => setAnomalyGame(e.target.value as "all" | GameId)}
                aria-label="스캔 대상 게임"
              >
                <option value="poe2">PoE 2</option>
                <option value="poe1">PoE 1</option>
                <option value="all">전체 게임</option>
              </select>
              <button
                type="button"
                className="btn btn-sm btn-gold"
                disabled={loadingAnomalies}
                onClick={() => void loadAnomalies(false)}
              >
                <RefreshCw size={13} className={loadingAnomalies ? "spin" : undefined} />
                <span>지금 다시 스캔</span>
              </button>
            </div>
          </div>

          <div className="admin-db-kpi-grid">
            <div className="admin-db-kpi">
              <span>스캔된 최근 세션</span>
              <strong>{fmtNum(anomalies?.scanned)}건</strong>
              <small>장비 5칸+ 보유 빌드 {fmtNum(anomalies?.withEquipment)}건</small>
            </div>
            <div className="admin-db-kpi">
              <span>이상 감지 빌드</span>
              <strong className={(anomalies?.anomalyCount ?? 0) > 0 ? "gold" : ""}>
                {fmtNum(anomalies?.anomalyCount)}건
              </strong>
              <small>
                장비 보유 대비{" "}
                {anomalies?.withEquipment == null || anomalies.anomalyCount == null
                  ? "-"
                  : anomalies.withEquipment
                    ? `${((anomalies.anomalyCount * 100) / anomalies.withEquipment).toFixed(1)}%`
                    : "0%"}
              </small>
            </div>
            <div className="admin-db-kpi">
              <span>주무기(Weapon 1) 누락</span>
              <strong className={(anomalies?.weapon1EmptyCount ?? 0) > 0 ? "bad" : ""}>
                {fmtNum(anomalies?.weapon1EmptyCount)}건
              </strong>
              <small>poe.ninja·캐릭터 가져오기 누락 포함</small>
            </div>
            <div className="admin-db-kpi">
              <span>주 스킬 비활성화</span>
              <strong>{fmtNum(anomalies?.mainSkillDisabledCount)}건</strong>
              <small>무기 미장착·스탯 미충족 등</small>
            </div>
          </div>

          <div className="admin-grid-2">
            {/* 직업/전직별 주무기 누락 비율 */}
            <div className="admin-subpanel">
              <div className="admin-subpanel-head">
                <h4>직업·전직별 주무기 누락 비중</h4>
                <span className="admin-subpanel-note">장비 5칸+ 빌드 기준</span>
              </div>
              {!anomalies?.byClass ? (
                <div className="admin-empty-box">직업별 집계를 확인할 수 없습니다.</div>
              ) : anomalies.byClass.length === 0 ? (
                <div className="admin-empty-box">
                  주무기가 비어 있는 장비 빌드가 없습니다.
                </div>
              ) : (
                <div className="admin-feature-list">
                  {anomalies.byClass.map((row) => {
                    const pct = Math.round((row.emptyCount / maxClassTotal) * 100);
                    return (
                      <div key={row.characterClass} className="admin-feature-row">
                        <div className="admin-feature-meta">
                          <span>{row.characterClass}</span>
                          <strong>
                            {fmtNum(row.emptyCount)} / {fmtNum(row.totalCount)}건{" "}
                            <small>({Number.isFinite(row.ratioPct) ? `${row.ratioPct.toFixed(1)}%` : "-"})</small>
                          </strong>
                        </div>
                        <div className="admin-feature-track">
                          <div
                            className="admin-feature-fill is-anomaly"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* 최근 이상 빌드 목록 */}
            <div className="admin-subpanel">
              <div className="admin-subpanel-head">
                <h4>감지된 이상 빌드 목록 (최대 60건)</h4>
                <span className="admin-subpanel-note">무기세트 반복전환·출처 포함</span>
              </div>
              {loadingAnomalies && !anomalies ? (
                <div className="admin-empty-box">
                  <Loader2 size={16} className="spin" /> 저장 빌드를 스캔하는 중...
                </div>
              ) : !anomalies?.items ? (
                <div className="admin-empty-box">이상 빌드 목록을 확인할 수 없습니다.</div>
              ) : anomalies.items.length === 0 ? (
                <div className="admin-empty-box">이상 빌드가 발견되지 않았습니다.</div>
              ) : (
                <div className="admin-anomaly-list">
                  {anomalies.items.map((item) => (
                    <div key={item.sessionId} className="admin-anomaly-row">
                      <div className="admin-anomaly-top">
                        <span className={`pill game-${item.game}`}>
                          {item.game === "poe2" ? "PoE2" : "PoE1"}
                        </span>
                        <strong>
                          {item.className}
                          {item.ascendancy && item.ascendancy !== "None"
                            ? ` / ${item.ascendancy}`
                            : ""}
                          {item.level ? ` Lv.${item.level}` : ""}
                        </strong>
                        {item.fromCharImport && (
                          <span className="pill is-import">캐릭터/poe.ninja</span>
                        )}
                        {item.weaponSetSwitches >= 3 && (
                          <span className="pill is-warn">
                            세트 전환 {item.weaponSetSwitches}회
                          </span>
                        )}
                        <span className="admin-err-ts">
                          {fmtIsoLocal(item.updatedAt)}
                        </span>
                      </div>

                      <p className="admin-anomaly-summary">{item.summaryText}</p>

                      <div className="admin-anomaly-badges">
                        {item.anomalyCodes?.map((code) => (
                          <span key={code} className="admin-anomaly-code">
                            {ANOMALY_CODE_LABELS[code] ?? code}
                          </span>
                        )) ?? "이상 코드 미확인"}
                      </div>

                      <div className="admin-anomaly-foot">
                        <span>생성: {fmtIsoLocal(item.createdAt)}</span>
                        {item.sessionId && (
                          <a
                            href={`/b/${encodeURIComponent(item.sessionId)}`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="btn btn-sm"
                          >
                            <ExternalLink size={12} />
                            <span>빌드 열기</span>
                          </a>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </section>
      )}
    </div>
  );
};
