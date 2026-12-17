// PoE 2: Conquerors of Wraeclast 실시간 정복전 아틀라스 워룸 페이지(/war)
// - 상단 전황 지휘 바(3세력 영토 바·KPI 칩·LIVE 갱신 카운트다운) + 중앙 2D Canvas + 우측 5탭 전술 패널 + 하단 타임라인
// - 실시간(45초 ETag 폴링) / 기록 타임랩스(24h·7d) / 점령 연대기(Day-0 즉시 재생) 3모드와 딥링크 URL 동기화를 총괄한다.

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Crown,
  Download,
  Flame,
  RefreshCw,
  Shield,
  Swords,
  X,
} from "lucide-react";
import { DOWNLOAD_ROUTE_PATH, isWindowsDesktopBrowser } from "../desktopApp";
import { useI18n } from "../i18n";
import { applyDocumentSeo } from "../seoMeta";
import { WarAtlasCanvas } from "./WarAtlasCanvas";
import { WarIntelPanel } from "./WarIntelPanel";
import { WarTimelineBar, type WarTimelineEventMarker } from "./WarTimelineBar";
import { buildWarUrl, parseWarQuery } from "./route";
import type {
  WarCastle,
  WarCastleDetailResponse,
  WarFaction,
  WarFactionCounts,
  WarHistoryResponse,
  WarHistoryWindow,
  WarIntelTab,
  WarPlaybackMode,
  WarPlaybackSpeed,
  WarStateResponse,
  WarTargetFilter,
  WarWatchlist,
} from "./types";
import {
  buildChronicleSteps,
  DEFAULT_TARGET_FILTER,
  emptyWarWatchlist,
  loadWarWatchlist,
  resolveTimelapseCastles,
  saveWarWatchlist,
  toggleWatchAccount,
  toggleWatchCastle,
} from "./warAnalytics";
import { fetchWarCastleDetail, fetchWarHistory, fetchWarState } from "./warApi";
import {
  fillWarText,
  formatWarRelativeTime,
  formatWarUtcShort,
  warFactionLabel,
  warText,
} from "./warI18n";
import crestConquerorsUrl from "../assets/war/crest-conquerors.webp";
import "./war.css";

export interface WarAtlasPageProps {
  onNavigate?: (path: string) => void;
}

const FACTIONS_ORDER: readonly WarFaction[] = ["Ezomyte", "Maraketh", "Karui", "Neutral"];

function playbackIntervalMs(speed: WarPlaybackSpeed): number {
  if (speed === 12) return 85;
  if (speed === 4) return 220;
  return 650;
}

function safeLoadWatchlist(): WarWatchlist {
  try {
    return loadWarWatchlist();
  } catch {
    return emptyWarWatchlist();
  }
}

export const WarAtlasPage: React.FC<WarAtlasPageProps> = () => {
  const { lang } = useI18n();
  const txt = useMemo(() => warText(lang), [lang]);
  const numberLocale = lang === "ko" ? "ko-KR" : lang === "ja" ? "ja-JP" : "en-US";

  // /war 진입 및 언어 변경 시 canonical·hreflang을 서버 SSR(EN/KO 한정)과 동기화한다.
  useEffect(() => {
    applyDocumentSeo({
      title:
        lang === "ko"
          ? "PoE 2 정복전 실시간 지도 | POB AGENT"
          : "PoE 2 War Map — Conquerors of Wraeclast | POB AGENT",
      description:
        lang === "ko"
          ? "패스 오브 엑자일 2 정복전에서 세력별 영토와 전선, 공격받는 성채를 확인하세요. 성주와 요새 순위를 비교하고 지난 7일간의 점령 기록을 지도에서 다시 볼 수 있습니다."
          : "Track live frontlines and castles under siege in Path of Exile 2. Compare lords and fortresses, then replay the last seven days of captures.",
      canonicalPath: "/war",
      lang,
      availableSeoLocales: ["en", "ko"],
    });
  }, [lang]);

  // 초기 딥링크 쿼리(?castle=18, ?account=..., ?faction=...) 파싱
  const initialQuery = useMemo(() => parseWarQuery(window.location.search), []);

  // 백엔드 실시간 상태
  const [state, setState] = useState<WarStateResponse | null>(null);
  const [loadingState, setLoadingState] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [nextPollSec, setNextPollSec] = useState(45);
  const stateEtagRef = useRef<string | null>(null);
  const pollIntervalSecRef = useRef(45);

  // 선택·강조·필터 상태
  const [selectedCastleIndex, setSelectedCastleIndex] = useState<number | null>(initialQuery.castle);
  const [highlightedAccount, setHighlightedAccount] = useState<string | null>(initialQuery.account);
  const [factionFilter, setFactionFilter] = useState<WarFaction | null>(initialQuery.faction);
  const [activeTab, setActiveTab] = useState<WarIntelTab>(
    initialQuery.castle !== null ? "castle" : initialQuery.account !== null ? "rankings" : "rankings",
  );
  const [targetFilter, setTargetFilter] = useState<WarTargetFilter>(DEFAULT_TARGET_FILTER);
  const [watchlist, setWatchlist] = useState<WarWatchlist>(safeLoadWatchlist);
  const [mobileSheetOpen, setMobileSheetOpen] = useState(false);

  // 선택 성채 상세(이력·동일 군주 성채)
  const [castleDetail, setCastleDetail] = useState<WarCastleDetailResponse | null>(null);
  const [loadingCastleDetail, setLoadingCastleDetail] = useState(false);

  // 카메라 포커스 요청(외부 트리거 시 nonce 증가)
  const [focusRequest, setFocusRequest] = useState<{
    castleIndex?: number | null;
    account?: string | null;
    nonce: number;
  } | null>(null);
  const initialFocusAppliedRef = useRef(false);

  // 하단 타임라인(실시간 · 기록 타임랩스 · 점령 연대기)
  const [mode, setMode] = useState<WarPlaybackMode>("live");
  const [historyWindow, setHistoryWindow] = useState<WarHistoryWindow>("24h");
  const [historyCache, setHistoryCache] = useState<Partial<Record<WarHistoryWindow, WarHistoryResponse>>>({});
  const historyEtagRef = useRef<Partial<Record<WarHistoryWindow, string | null>>>({});
  const [historyLoading, setHistoryLoading] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<WarPlaybackSpeed>(1);
  const [frameIndex, setFrameIndex] = useState(0);

  // 복사·알림 토스트
  const [toast, setToast] = useState<string | null>(null);
  const toastTimerRef = useRef<number | null>(null);
  // Windows 웹 방문자용 오버레이 앱 안내 배지 닫기 상태 (모바일·앱 내부에서는 렌더링하지 않음)
  const [desktopCtaDismissed, setDesktopCtaDismissed] = useState<boolean>(() => {
    if (typeof window === "undefined") return true;
    try {
      return window.localStorage.getItem("pob_war_desktop_cta_dismissed_v1") === "1";
    } catch {
      return false;
    }
  });
  const showWarDesktopCta = !desktopCtaDismissed && isWindowsDesktopBrowser();
  const handleDismissDesktopCta = useCallback(() => {
    setDesktopCtaDismissed(true);
    try {
      window.localStorage.setItem("pob_war_desktop_cta_dismissed_v1", "1");
    } catch {
      // 사생활 보호 모드 등 스토리지 제한 환경에서는 메모리 상태로만 닫는다.
    }
  }, []);

  const showToast = useCallback((message: string) => {
    setToast(message);
    if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), 2400);
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
    };
  }, []);

  // /api/war/state 조회(ETag 조건부 요청)
  const loadWarState = useCallback(async (opts: { force?: boolean; silent?: boolean } = {}) => {
    if (!opts.silent) setRefreshing(true);
    try {
      const res = await fetchWarState({
        etag: opts.force ? null : stateEtagRef.current,
      });
      if (res.etag) stateEtagRef.current = res.etag;
      if (!res.notModified) {
        setState(res.data);
        pollIntervalSecRef.current = Math.max(15, res.data.meta.nextPollSec || 45);
      }
      setLoadError(null);
      setNextPollSec(pollIntervalSecRef.current);
    } catch (err) {
      const msg = err instanceof Error ? err.message : txt.loadError;
      setLoadError((prev) => (state === null ? msg : prev));
    } finally {
      setLoadingState(false);
      setRefreshing(false);
    }
  }, [state, txt.loadError]);

  // 최초 로드
  useEffect(() => {
    void loadWarState({ force: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 실시간 모드일 때 1초 카운트다운 + 주기 폴링(탭 비가시 시 중지)
  useEffect(() => {
    if (mode !== "live") return;
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "visible") return;
      setNextPollSec((prev) => {
        if (prev <= 1) {
          void loadWarState({ silent: true });
          return pollIntervalSecRef.current;
        }
        return prev - 1;
      });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [mode, loadWarState]);

  // 딥링크로 진입한 경우 첫 데이터 로드 직후 해당 성채·군주로 부드럽게 포커스
  useEffect(() => {
    if (!state || initialFocusAppliedRef.current) return;
    initialFocusAppliedRef.current = true;
    if (initialQuery.castle !== null) {
      setFocusRequest({ castleIndex: initialQuery.castle, nonce: Date.now() });
    } else if (initialQuery.account !== null) {
      setFocusRequest({ account: initialQuery.account, nonce: Date.now() });
    }
  }, [state, initialQuery.castle, initialQuery.account]);

  // /api/war/history 지연 로드(타임랩스 진입 또는 창 전환 시)
  const loadWarHistory = useCallback(async (win: WarHistoryWindow) => {
    setHistoryLoading(true);
    try {
      const res = await fetchWarHistory(win, { etag: historyEtagRef.current[win] ?? null });
      if (res.etag) historyEtagRef.current[win] = res.etag;
      if (!res.notModified) {
        setHistoryCache((prev) => ({ ...prev, [win]: res.data }));
        setFrameIndex(Math.max(0, res.data.frames.length - 1));
      }
    } catch (err) {
      console.warn("[war] 타임랩스 기록 조회 실패:", err);
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  useEffect(() => {
    if (mode !== "timelapse") return;
    void loadWarHistory(historyWindow);
  }, [mode, historyWindow, loadWarHistory]);

  // 선택 성채 상세(/api/war/castle/{index}) 조회
  useEffect(() => {
    if (selectedCastleIndex === null || !state) {
      setCastleDetail(null);
      setLoadingCastleDetail(false);
      return;
    }
    const controller = new AbortController();
    setLoadingCastleDetail(true);
    fetchWarCastleDetail(selectedCastleIndex, { signal: controller.signal })
      .then((detail) => {
        setCastleDetail(detail);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        console.warn("[war] 성채 상세 조회 실패:", err);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingCastleDetail(false);
      });
    return () => controller.abort();
  }, [selectedCastleIndex, state?.meta.lastUpdate, state]);

  // URL 딥링크 동기화(replaceState)
  useEffect(() => {
    const nextUrl = buildWarUrl({
      castle: selectedCastleIndex,
      account: highlightedAccount,
      faction: factionFilter,
    });
    const currentUrl = `${window.location.pathname}${window.location.search}`;
    if (currentUrl !== nextUrl) {
      window.history.replaceState(window.history.state, "", nextUrl);
    }
  }, [selectedCastleIndex, highlightedAccount, factionFilter]);

  // 브라우저 뒤로/앞으로 이동 시 딥링크 반영
  useEffect(() => {
    const onPopState = () => {
      const q = parseWarQuery(window.location.search);
      setSelectedCastleIndex(q.castle);
      setHighlightedAccount(q.account);
      setFactionFilter(q.faction);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  // 점령 연대기 단계 계산(Day-0에서도 즉시 시네마틱 재생 가능, 계약 위반 시 오류 상태 보존)
  const chronicleResult = useMemo<{
    steps: ReturnType<typeof buildChronicleSteps>;
    error: string | null;
  }>(() => {
    if (!state || state.castles.length === 0) return { steps: [], error: null };
    try {
      return { steps: buildChronicleSteps(state.castles, 60), error: null };
    } catch (err) {
      const msg = err instanceof Error ? err.message : txt.loadError;
      console.warn("[war] 점령 연대기 생성 실패:", err);
      return { steps: [], error: msg };
    }
  }, [state, txt.loadError]);
  const chronicleSteps = chronicleResult.steps;
  const chronicleError = chronicleResult.error;

  const currentHistory = historyCache[historyWindow] ?? null;

  // 현재 재생 모드에 따른 프레임 수
  const frameCount = useMemo(() => {
    if (mode === "timelapse") return currentHistory?.frames.length ?? 0;
    if (mode === "chronicle") return chronicleSteps.length;
    return 0;
  }, [mode, currentHistory, chronicleSteps.length]);

  const clampedFrameIndex = frameCount > 0 ? Math.min(Math.max(0, frameIndex), frameCount - 1) : 0;

  // 타임랩스 이벤트 마커(snapshotId → frameIndex 매핑)
  const eventMarkers = useMemo<WarTimelineEventMarker[]>(() => {
    if (mode !== "timelapse" || !currentHistory || currentHistory.frames.length < 2) return [];
    const idToIdx = new Map<number, number>();
    currentHistory.frames.forEach((f, idx) => idToIdx.set(f.id, idx));
    const seen = new Set<string>();
    const list: WarTimelineEventMarker[] = [];
    for (const ev of currentHistory.events) {
      const idx = idToIdx.get(ev.snapshotId);
      if (idx === undefined) continue;
      const key = `${idx}:${ev.eventType}`;
      if (seen.has(key)) continue;
      seen.add(key);
      list.push({ frameIndex: idx, eventType: ev.eventType });
    }
    return list;
  }, [mode, currentHistory]);

  // 현재 지도에 그려질 성채·세력 집계·시각·플립 파동·미기록 성채 인덱스
  const activeView = useMemo<{
    castles: readonly WarCastle[];
    factions: WarFactionCounts | null;
    timestamp: string | null;
    flippedIndices: ReadonlySet<number>;
    missingIndices: readonly number[];
  }>(() => {
    if (!state) {
      return { castles: [], factions: null, timestamp: null, flippedIndices: new Set<number>(), missingIndices: [] };
    }
    if (mode === "timelapse" && currentHistory && currentHistory.frames.length > 0) {
      const frame = currentHistory.frames[clampedFrameIndex];
      const prevFrame = clampedFrameIndex > 0 ? currentHistory.frames[clampedFrameIndex - 1] : null;
      const resolved = resolveTimelapseCastles(state.castles, frame, prevFrame);
      return {
        castles: resolved.castles,
        factions: frame.factions,
        timestamp: frame.capturedAt,
        flippedIndices: resolved.flippedIndices,
        missingIndices: resolved.missingIndices,
      };
    }
    if (mode === "chronicle" && chronicleSteps.length > 0) {
      const step = chronicleSteps[clampedFrameIndex];
      return {
        castles: step.castles,
        factions: step.factions,
        timestamp: step.timestamp,
        flippedIndices: new Set<number>(step.capturedIndices),
        missingIndices: [],
      };
    }
    return {
      castles: state.castles,
      factions: state.factions,
      timestamp: state.meta.lastUpdate ?? state.meta.fetchedAt,
      flippedIndices: new Set<number>(),
      missingIndices: [],
    };
  }, [state, mode, currentHistory, chronicleSteps, clampedFrameIndex]);

  // 재생 타이머
  useEffect(() => {
    if (!playing || mode === "live" || frameCount <= 1) return;
    const ms = playbackIntervalMs(speed);
    const id = window.setInterval(() => {
      setFrameIndex((prev) => {
        if (prev >= frameCount - 1) {
          setPlaying(false);
          return frameCount - 1;
        }
        return prev + 1;
      });
    }, ms);
    return () => window.clearInterval(id);
  }, [playing, mode, frameCount, speed]);

  // 모드 전환 핸들러
  const handleModeChange = useCallback(
    (nextMode: WarPlaybackMode) => {
      setPlaying(false);
      setMode(nextMode);
      if (nextMode === "chronicle") {
        setFrameIndex(0);
        if (chronicleSteps.length > 1) setPlaying(true);
      } else if (nextMode === "timelapse") {
        const cached = historyCache[historyWindow];
        if (cached && cached.frames.length > 0) {
          setFrameIndex(cached.frames.length - 1);
        } else {
          setFrameIndex(0);
        }
      }
    },
    [chronicleSteps.length, historyCache, historyWindow],
  );

  const handleTogglePlay = useCallback(() => {
    if (frameCount <= 1) return;
    setPlaying((prev) => {
      if (!prev && clampedFrameIndex >= frameCount - 1) {
        setFrameIndex(0);
      }
      return !prev;
    });
  }, [frameCount, clampedFrameIndex]);

  const handleSeekFrame = useCallback((idx: number) => {
    setPlaying(false);
    setFrameIndex(idx);
  }, []);

  // 성채·군주 선택 및 워치리스트 핸들러
  const handleSelectCastle = useCallback((index: number, opts?: { focusMap?: boolean }) => {
    setSelectedCastleIndex(index);
    setActiveTab("castle");
    if (opts?.focusMap) {
      setFocusRequest({ castleIndex: index, nonce: Date.now() });
    }
    if (window.innerWidth <= 980) {
      setMobileSheetOpen(true);
    }
  }, []);

  const handleSelectAccount = useCallback((account: string | null) => {
    setHighlightedAccount(account);
    if (account) {
      setFocusRequest({ account, nonce: Date.now() });
    }
  }, []);

  const storageBlockedMsg =
    lang === "ko"
      ? "브라우저 저장소가 차단되어 관심 목록이 새로고침 후 유지되지 않을 수 있습니다."
      : lang === "ja"
        ? "ブラウザの保存がブロックされており、再読み込み後にウォッチリストが保持されない場合があります。"
        : "Browser storage is blocked; watchlist changes may not persist after reload.";

  const handleToggleWatchCastle = useCallback(
    (index: number) => {
      setWatchlist((prev) => {
        const next = toggleWatchCastle(prev, index);
        try {
          saveWarWatchlist(next);
        } catch {
          showToast(storageBlockedMsg);
        }
        return next;
      });
    },
    [showToast, storageBlockedMsg],
  );

  const handleToggleWatchAccount = useCallback(
    (account: string) => {
      setWatchlist((prev) => {
        const next = toggleWatchAccount(prev, account);
        try {
          saveWarWatchlist(next);
        } catch {
          showToast(storageBlockedMsg);
        }
        return next;
      });
    },
    [showToast, storageBlockedMsg],
  );

  const handleCopyShareLink = useCallback(
    (relativeUrl: string) => {
      const absolute = `${window.location.origin}${relativeUrl}`;
      const copiedMsg =
        lang === "ko"
          ? "성채 공유 링크를 복사했습니다."
          : lang === "ja"
            ? "城塞の共有リンクをコピーしました。"
            : "Share link copied to clipboard.";
      if (navigator.clipboard?.writeText) {
        navigator.clipboard
          .writeText(absolute)
          .then(() => showToast(copiedMsg))
          .catch(() => showToast(absolute));
      } else {
        showToast(absolute);
      }
    },
    [lang, showToast],
  );

  // 상단 KPI 빠른 점프: 공격받는 성채 순환 이동
  const handleJumpUnderAttack = useCallback(() => {
    const targets = activeView.castles.filter((c) => c.underAttack);
    if (targets.length === 0) return;
    const cur = targets.findIndex((c) => c.index === selectedCastleIndex);
    const next = targets[(cur + 1) % targets.length];
    handleSelectCastle(next.index, { focusMap: true });
  }, [activeView.castles, selectedCastleIndex, handleSelectCastle]);

  // 3세력 영토 바 총합 및 비율 계산
  const totalForBar = useMemo(() => {
    if (!activeView.factions) return 1;
    const sum =
      activeView.factions.Ezomyte +
      activeView.factions.Maraketh +
      activeView.factions.Karui +
      activeView.factions.Neutral;
    return Math.max(1, sum);
  }, [activeView.factions]);

  const topLord = state?.lords[0] ?? null;

  const modePillClass =
    state?.meta.stale && mode === "live"
      ? "is-stale"
      : mode === "timelapse"
        ? "is-timelapse"
        : mode === "chronicle"
          ? "is-chronicle"
          : "";

  const modePillLabel =
    mode === "live"
      ? txt.liveBadge
      : mode === "timelapse"
        ? txt.modeTimelapse
        : txt.modeChronicle;

  const returnToLiveLabel =
    lang === "ko" ? "실시간으로 복귀" : lang === "ja" ? "リアルタイムへ戻る" : "Back to Live";

  const manualRefreshLabel =
    lang === "ko" ? "지금 갱신" : lang === "ja" ? "今すぐ更新" : "Refresh";

  const missingInFrameLabel =
    activeView.missingIndices.length > 0
      ? lang === "ko"
        ? `미기록 ${activeView.missingIndices.length}곳`
        : lang === "ja"
          ? `未記録 ${activeView.missingIndices.length}か所`
          : `${activeView.missingIndices.length} not in frame`
      : null;

  const sheetSummaryLabel =
    selectedCastleIndex !== null
      ? fillWarText(txt.castleTitle, { index: selectedCastleIndex })
      : txt.intelAria;

  return (
    <main className="war-page">
      {/* ── 상단 전황 지휘 바 ── */}
      <header className="war-topbar">
        <div className="war-topbar-row">
          <div className="war-title-group">
            <span className="war-title-crest" aria-hidden="true">
              <img src={crestConquerorsUrl} alt="" className="war-title-crest-img" />
            </span>
            <div className="war-title-text">
              <h1 className="war-title-heading">
                <span>{txt.pageTitle}</span>
                <span className={`war-live-pill ${modePillClass}`}>
                  <span className="war-live-dot" aria-hidden="true" />
                  <span>{modePillLabel}</span>
                </span>
              </h1>
              <div className="war-title-sub">
                <span>{state?.meta.league ?? "Conquerors of Wraeclast"}</span>
                {state?.meta.lastUpdate && (
                  <span>
                    · {txt.lastUpdate}: {formatWarUtcShort(state.meta.lastUpdate)} (
                    {formatWarRelativeTime(state.meta.lastUpdate, lang)})
                  </span>
                )}
              </div>
            </div>
          </div>

          {/* 우측 핵심 전술 KPI 칩 + 수동 갱신 */}
          <div className="war-kpi-strip">
            {state && state.meta.underAttackCount > 0 && (
              <button
                type="button"
                className="war-kpi-chip is-siege"
                title={txt.focusUnderAttack}
                onClick={handleJumpUnderAttack}
              >
                <Flame size={13} aria-hidden="true" />
                <span>{txt.underAttack}</span>
                <strong>{state.meta.underAttackCount}</strong>
              </button>
            )}
            {state && (
              <span className="war-kpi-chip">
                <Swords size={12} aria-hidden="true" />
                <span>{txt.frontline}</span>
                <strong>
                  {state.meta.frontlineCount}/{state.meta.capturedCastles}
                </strong>
              </span>
            )}
            {state && (
              <span className="war-kpi-chip">
                <Shield size={12} aria-hidden="true" />
                <span>{txt.commanders}</span>
                <strong>{state.meta.totalCommanders.toLocaleString(numberLocale)}</strong>
              </span>
            )}
            {topLord && (
              <button
                type="button"
                className="war-kpi-chip is-leader"
                title={txt.highlightAccount}
                onClick={() => {
                  const next = highlightedAccount === topLord.account ? null : topLord.account;
                  handleSelectAccount(next);
                  setActiveTab("rankings");
                }}
              >
                <Crown size={12} aria-hidden="true" />
                <span>{topLord.account.split("#")[0]}</span>
                <strong>{topLord.castleCount}</strong>
              </button>
            )}
            <button
              type="button"
              className="war-refresh-btn"
              disabled={refreshing}
              title={manualRefreshLabel}
              onClick={() => void loadWarState({ force: true })}
            >
              <RefreshCw size={12} className={refreshing ? "war-spin" : ""} aria-hidden="true" />
              <span>
                {mode === "live"
                  ? fillWarText(txt.nextPoll, { sec: nextPollSec })
                  : manualRefreshLabel}
              </span>
            </button>
          </div>
        </div>

        {/* 3파전 영토 점유율 바 + 세력 필터 칩 */}
        {activeView.factions && (
          <div className="war-tug-wrap">
            <div className="war-tug-legend">
              <div className="war-faction-pills" role="group" aria-label={txt.factionShare}>
                {FACTIONS_ORDER.map((faction) => {
                  const count = activeView.factions?.[faction] ?? 0;
                  if (faction === "Neutral" && count === 0) return null;
                  const pct = Math.round((count / totalForBar) * 100);
                  const active = factionFilter === faction;
                  return (
                    <button
                      key={faction}
                      type="button"
                      className={`war-faction-pill is-${faction.toLowerCase()} ${active ? "is-active" : ""}`}
                      aria-pressed={active}
                      onClick={() => setFactionFilter((prev) => (prev === faction ? null : faction))}
                    >
                      <span className={`war-faction-swatch is-${faction.toLowerCase()}`} aria-hidden="true" />
                      <span>{warFactionLabel(faction, lang)}</span>
                      <span className="war-faction-count">{count}</span>
                      <span style={{ opacity: 0.72 }}>{pct}%</span>
                    </button>
                  );
                })}
              </div>

              {(factionFilter || highlightedAccount) && (
                <div className="war-active-filters">
                  {factionFilter && (
                    <button
                      type="button"
                      className="war-filter-tag"
                      onClick={() => setFactionFilter(null)}
                    >
                      <span>{warFactionLabel(factionFilter, lang)}</span>
                      <X size={11} aria-hidden="true" />
                    </button>
                  )}
                  {highlightedAccount && (
                    <button
                      type="button"
                      className="war-filter-tag"
                      onClick={() => setHighlightedAccount(null)}
                    >
                      <Crown size={11} aria-hidden="true" />
                      <span>{highlightedAccount}</span>
                      <X size={11} aria-hidden="true" />
                    </button>
                  )}
                </div>
              )}

              {showWarDesktopCta && !factionFilter && !highlightedAccount && (
                <div className="war-desktop-cta">
                  <a href={DOWNLOAD_ROUTE_PATH} className="war-desktop-cta-link">
                    <Download size={11} aria-hidden="true" />
                    <span>
                      {lang === "ko"
                        ? "인게임 Ctrl+D 시세·DPS 오버레이 · Windows 앱"
                        : lang === "ja"
                          ? "ゲーム内 Ctrl+D 相場・DPS オーバーレイ · Windowsアプリ"
                          : "In-game Ctrl+D Price & DPS Overlay · Windows App"}
                    </span>
                  </a>
                  <button
                    type="button"
                    className="war-desktop-cta-close"
                    aria-label={lang === "ko" ? "앱 안내 닫기" : lang === "ja" ? "案内を閉じる" : "Dismiss app tip"}
                    onClick={handleDismissDesktopCta}
                  >
                    <X size={11} aria-hidden="true" />
                  </button>
                </div>
              )}
            </div>

            <div className="war-tug-bar" aria-label={txt.factionShare}>
              {FACTIONS_ORDER.map((faction) => {
                const count = activeView.factions?.[faction] ?? 0;
                if (count <= 0) return null;
                const widthPct = (count / totalForBar) * 100;
                const dimmed = factionFilter !== null && factionFilter !== faction;
                return (
                  <div
                    key={faction}
                    role="button"
                    tabIndex={0}
                    className={`war-tug-seg is-${faction.toLowerCase()} ${dimmed ? "is-dimmed" : ""}`}
                    style={{ width: `${widthPct}%` }}
                    title={`${warFactionLabel(faction, lang)}: ${count} (${Math.round(widthPct)}%)`}
                    onClick={() => setFactionFilter((prev) => (prev === faction ? null : faction))}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setFactionFilter((prev) => (prev === faction ? null : faction));
                      }
                    }}
                  />
                );
              })}
            </div>
          </div>
        )}
      </header>

      {/* ── 메인 전술실 (중앙 2D Canvas + 우측 4탭 인텔 패널) ── */}
      {loadingState && !state ? (
        <div className="war-center-state">
          <RefreshCw size={22} className="war-spin" aria-hidden="true" />
          <div>{txt.loading}</div>
        </div>
      ) : loadError && !state ? (
        <div className="war-center-state">
          <AlertTriangle size={24} color="#fca5a5" aria-hidden="true" />
          <div>{loadError}</div>
          <button
            type="button"
            className="war-btn is-active"
            onClick={() => {
              setLoadingState(true);
              void loadWarState({ force: true });
            }}
          >
            <RefreshCw size={13} aria-hidden="true" />
            <span>{txt.retry}</span>
          </button>
        </div>
      ) : state ? (
        <div className="war-body">
          <div className="war-stage">
            <WarAtlasCanvas
              lang={lang}
              castles={activeView.castles}
              bounds={state.meta.bounds}
              selectedCastleIndex={selectedCastleIndex}
              highlightedAccount={highlightedAccount}
              factionFilter={factionFilter}
              watchlist={watchlist}
              flippedIndices={activeView.flippedIndices}
              focusRequest={focusRequest}
              onSelectCastle={(idx) => handleSelectCastle(idx)}
              onSelectEmpty={() => setSelectedCastleIndex(null)}
            />

            {/* 좌측 상단 모드/지연/오류 배너 오버레이 */}
            {(mode !== "live" || state.meta.stale) && (
              <div className="war-canvas-overlay-tl">
                {mode !== "live" && (
                  <div className="war-mode-banner">
                    <span>
                      {mode === "chronicle" ? txt.modeChronicle : txt.modeTimelapse}
                      {activeView.timestamp ? ` · ${formatWarUtcShort(activeView.timestamp)}` : ""}
                      {missingInFrameLabel ? ` · ${missingInFrameLabel}` : ""}
                    </span>
                    <button
                      type="button"
                      className="war-mode-banner-btn"
                      onClick={() => handleModeChange("live")}
                    >
                      {returnToLiveLabel}
                    </button>
                  </div>
                )}
                {mode === "chronicle" && chronicleError && (
                  <div className="war-mode-banner" role="alert">
                    <AlertTriangle size={14} color="#fca5a5" aria-hidden="true" />
                    <span>{chronicleError}</span>
                  </div>
                )}
                {state.meta.stale && mode === "live" && (
                  <div className="war-mode-banner" role="status">
                    <AlertTriangle size={14} color="#fca5a5" aria-hidden="true" />
                    <span>{txt.staleNotice}</span>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* 우측 5탭 전술 패널(모바일에서는 하단 확장 시트) */}
          <aside className={`war-sidebar ${mobileSheetOpen ? "is-mobile-open" : ""}`}>
            <button
              type="button"
              className="war-mobile-sheet-bar"
              aria-expanded={mobileSheetOpen}
              onClick={() => setMobileSheetOpen((v) => !v)}
            >
              <span style={{ fontSize: 12, fontWeight: 700, color: "#f3ead4" }}>
                {sheetSummaryLabel}
              </span>
              <span className="war-mobile-sheet-handle" aria-hidden="true" />
              {mobileSheetOpen ? <ChevronDown size={16} /> : <ChevronUp size={16} />}
            </button>

            <WarIntelPanel
              lang={lang}
              activeTab={activeTab}
              onTabChange={setActiveTab}
              state={state}
              castles={activeView.castles}
              selectedCastleIndex={selectedCastleIndex}
              selectedCastleDetail={castleDetail}
              loadingCastleDetail={loadingCastleDetail}
              highlightedAccount={highlightedAccount}
              watchlist={watchlist}
              targetFilter={targetFilter}
              onTargetFilterChange={setTargetFilter}
              onSelectCastle={handleSelectCastle}
              onSelectAccount={handleSelectAccount}
              onToggleWatchCastle={handleToggleWatchCastle}
              onToggleWatchAccount={handleToggleWatchAccount}
              onCopyShareLink={handleCopyShareLink}
            />
          </aside>
        </div>
      ) : null}

      {/* ── 하단 시네마틱 타임라인 바 ── */}
      {state && (
        <WarTimelineBar
          lang={lang}
          mode={mode}
          onModeChange={handleModeChange}
          historyWindow={historyWindow}
          onHistoryWindowChange={setHistoryWindow}
          playing={playing}
          onTogglePlay={handleTogglePlay}
          speed={speed}
          onSpeedChange={setSpeed}
          frameIndex={clampedFrameIndex}
          frameCount={frameCount}
          onSeekFrame={handleSeekFrame}
          currentTimestamp={activeView.timestamp}
          currentFactions={activeView.factions}
          snapshotCount={
            mode === "timelapse"
              ? (currentHistory?.summary.snapshotCount ?? state.historySummary.snapshotCount)
              : state.historySummary.snapshotCount
          }
          historyLoading={historyLoading}
          eventMarkers={eventMarkers}
        />
      )}

      {/* 토스트 알림 */}
      {toast && (
        <div className="war-toast" role="status" aria-live="polite">
          {toast}
        </div>
      )}
    </main>
  );
};
