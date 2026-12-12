// PoE 다크 스톤 & 브론즈 미학의 메인 INDEX 검색 화면 ("Is Your Build Good?")

import React, {
  Suspense, lazy, useEffect, useMemo, useRef, useState, useSyncExternalStore,
} from "react";
import {
  ArrowRight,
  Clock,
  Cloud,
  FileCode2,
  Link2,
  Loader2,
  Paperclip,
  Plus,
  Search,
  Wrench,
  X,
} from "lucide-react";
import { api, formatApiError } from "../api";
import { BRAND_NAME, BRAND_STAGE, BRAND_SUBTITLE } from "../brand";
import { useGameI18n } from "../gameI18n";
import { LangToggle, useI18n } from "../i18n";
import {
  extractShareCodeFromHash,
  formatRelativeTime,
  type RecentBuildEntry,
} from "../sessionStorage";
import type {
  AccountBuildEntry,
  AuthStatus,
  BuildState,
  FeedbackKind,
  GameCatalogue,
  GameId,
  ServerCapacity,
} from "../types";
import { AccountControl } from "./AccountMenu";
import { PoeBrandEmblem, PoeFeedbackScrollIcon } from "./PoeIcons";

// Three.js 3D 성운 패시브 트리 성좌 & 실시간 AI 탐색 광맥 배경
// 로딩 중 또는 WebGL 비활성 환경에서도 구버전 와이어프레임 SVG 대신 일관된 다크 성운 배경을 유지한다.
const PoeAstrolabeCanvas = lazy(() =>
  import("./PoeAstrolabeCanvas").then((mod) => ({ default: mod.PoeAstrolabeCanvas })),
);

const AstrolabeNebulaBackdrop: React.FC = () => (
  <div className="poe-astrolabe-backdrop" aria-hidden="true" />
);

const motionPreference = window.matchMedia("(prefers-reduced-motion: reduce)");

function subscribeMotionPreference(listener: () => void) {
  motionPreference.addEventListener("change", listener);
  return () => motionPreference.removeEventListener("change", listener);
}

// 네트워크 일시 단절 등으로 3D 청크 로드 실패 시 랜딩 페이지 전체 크래시 방지
class AstrolabeErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { hasError: boolean }
> {
  state = { hasError: false };

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  render() {
    if (this.state.hasError) {
      return <AstrolabeNebulaBackdrop />;
    }
    return this.props.children;
  }
}

import { DbLink } from "../db/DbLink";

interface Props {
  onOpenDb: (path: string) => void;
  gamesAvailable: { poe1: boolean; poe2: boolean };
  poe2Classes?: GameCatalogue["classes"]["classes"];
  onLoadPoe2Classes: () => Promise<void>;
  pobVersions?: { poe1?: string | null; poe2?: string | null };
  serverCapacity?: ServerCapacity | null;
  recentBuilds: RecentBuildEntry[];
  auth?: AuthStatus | null;
  accountBuilds?: AccountBuildEntry[];
  onOpenMyBuilds?: () => void;
  onOpenAccountBuild?: (entry: AccountBuildEntry) => Promise<void>;
  onLoaded: (state: BuildState, autoRecommend?: boolean) => void;
  onResumeRecent: (entry: RecentBuildEntry) => Promise<void>;
  onRemoveRecent: (sessionId: string) => void;
  onOpenFeedback?: (kind?: FeedbackKind) => void;
}

type DetectedKind = "empty" | "url" | "share-url" | "xml" | "code";
type LoadingMode = "recommend" | "open" | "blank-poe1" | "blank-poe2" | "recent" | null;

function detectInputKind(raw: string): DetectedKind {
  const trimmed = raw.trim();
  if (!trimmed) return "empty";
  if (extractShareCodeFromHash(trimmed)) return "share-url";
  if (/^https?:\/\/(www\.)?pobb\.in\//i.test(trimmed)) return "url";
  if (trimmed.startsWith("<")) return "xml";
  return "code";
}

export const HeroIndex: React.FC<Props> = ({
  gamesAvailable,
  poe2Classes,
  onLoadPoe2Classes,
  pobVersions,
  serverCapacity,
  recentBuilds,
  auth = null,
  accountBuilds = [],
  onOpenMyBuilds,
  onOpenAccountBuild,
  onLoaded,
  onOpenDb,
  onResumeRecent,
  onRemoveRecent,
  onOpenFeedback,
}) => {
  const { isKo, t } = useI18n();
  const { translateClass, ensurePack } = useGameI18n();
  const reducedMotion = useSyncExternalStore(
    subscribeMotionPreference,
    () => motionPreference.matches,
  );
  const [showClasses, setShowClasses] = useState(false);
  const [poe2Class, setPoe2Class] = useState("Sorceress");
  const [poe2Ascendancy, setPoe2Ascendancy] = useState("None");
  const [query, setQuery] = useState("");
  const [omniboxFocused, setOmniboxFocused] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [loadingMode, setLoadingMode] = useState<LoadingMode>(null);
  const [loadingRecentSid, setLoadingRecentSid] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const detected = useMemo(() => detectInputKind(query), [query]);
  const busy = loadingMode !== null;

  const toggleClasses = async () => {
    setShowClasses(!showClasses);
    if (showClasses) return;
    if (isKo) void ensurePack("poe2");
    setError(null);
    try {
      await onLoadPoe2Classes();
    } catch (err) {
      setError(formatApiError(err, isKo));
      setShowClasses(false);
    }
  };

  // 데스크톱에서만 검색창 자동 포커스 (모바일 첫 진입 시 가상 키보드가 화면을 가리는 현상 방지)
  useEffect(() => {
    if (typeof window !== "undefined" && window.innerWidth > 860) {
      inputRef.current?.focus();
    }
  }, []);

  const submitQuery = async (autoRecommend: boolean) => {
    const trimmed = query.trim();
    if (!trimmed) {
      setError(
        t(
          "PoB 공유코드, pobb.in 링크 또는 XML을 입력하거나 파일을 첨부해 주세요.",
          "Paste a PoB share code, pobb.in URL, or XML — or attach a .xml / .txt file.",
        ),
      );
      inputRef.current?.focus();
      return;
    }
    setLoadingMode(autoRecommend ? "recommend" : "open");
    setError(null);
    try {
      const kind = detectInputKind(trimmed);
      const shareCode = kind === "share-url" ? extractShareCodeFromHash(trimmed) : null;
      const payload =
        shareCode
          ? { code: shareCode, game: "auto" as const }
          : kind === "url"
            ? { url: trimmed, game: "auto" as const }
            : kind === "xml"
              ? { xml: trimmed, game: "auto" as const }
              : { code: trimmed, game: "auto" as const };
      const next = await api.importBuild(payload);
      onLoaded(next, autoRecommend);
    } catch (err) {
      setError(formatApiError(err, isKo));
    } finally {
      setLoadingMode(null);
    }
  };

  const handleResumeRecentClick = async (entry: RecentBuildEntry) => {
    if (busy) return;
    setLoadingMode("recent");
    setLoadingRecentSid(entry.sessionId);
    setError(null);
    try {
      await onResumeRecent(entry);
    } catch (err) {
      setError(formatApiError(err, isKo));
    } finally {
      setLoadingMode(null);
      setLoadingRecentSid(null);
    }
  };

  const submitFile = async (file: File, autoRecommend = true) => {
    setLoadingMode(autoRecommend ? "recommend" : "open");
    setError(null);
    try {
      const next = await api.importFile(file, "auto");
      onLoaded(next, autoRecommend);
    } catch (err) {
      setError(formatApiError(err, isKo));
    } finally {
      setLoadingMode(null);
    }
  };

  // 팝업 없이 1클릭으로 빈 빌드 즉시 시작 (직업·전직은 패시브 트리 내에서 바로 선택 가능)
  const startBlankBuild = async (game: GameId) => {
    setLoadingMode(game === "poe2" ? "blank-poe2" : "blank-poe1");
    setError(null);
    try {
      const next = await api.newBuild({
        game,
        className: game === "poe2" ? poe2Class : "Scion",
        ascendancy: game === "poe2" ? poe2Ascendancy : "None",
        level: 90,
        name: isKo ? "새 빌드" : "New Build",
      });
      onLoaded(next, false);
    } catch (err) {
      setError(formatApiError(err, isKo));
    } finally {
      setLoadingMode(null);
    }
  };

  const handleFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void submitQuery(true);
  };

  return (
    <div
      className={`index-portal ${dragging ? "index-dragging" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDragging(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        const file = e.dataTransfer.files?.[0];
        if (file) void submitFile(file, true);
      }}
    >
      {/* 동작 줄이기가 켜져 있으면 첫 렌더부터 정적 배경을 사용해 Three.js 로딩을 피한다. */}
      {reducedMotion ? (
        <AstrolabeNebulaBackdrop />
      ) : (
        <AstrolabeErrorBoundary>
          <Suspense fallback={<AstrolabeNebulaBackdrop />}>
            <PoeAstrolabeCanvas
              detectedKind={detected}
              isFocused={omniboxFocused}
              isDragging={dragging}
              isBusy={busy}
            />
          </Suspense>
        </AstrolabeErrorBoundary>
      )}

      {/* 상단 미니멀 헤더 (우측 상단 ENG / KOR 토글 포함) */}
      <header className="index-nav">
        <div className="index-brand">
          <PoeBrandEmblem size={18} className="index-brand-emblem" />
          <span className="index-brand-wordmark">{BRAND_NAME}</span>
          <span
            className="brand-beta-badge"
            title={t("현재 베타 버전으로 제공 중입니다", "Currently in Beta")}
          >
            {BRAND_STAGE}
          </span>
          <span className="index-brand-sep" aria-hidden="true" />
          <span className="index-brand-tag">{BRAND_SUBTITLE}</span>
        </div>

        <div className="index-nav-right">
          <div
            className="index-engine-group"
            title={t("로컬 PoB 엔진 연결 상태", "Local PoB engine status")}
          >
            <span className={`index-engine-pill ${gamesAvailable.poe1 ? "on" : ""}`}>
              <i /> PoE 1
            </span>
            <span className={`index-engine-pill ${gamesAvailable.poe2 ? "on" : ""}`}>
              <i /> PoE 2
            </span>
          </div>
          <span className="topbar-sep" aria-hidden="true" />
          {onOpenFeedback && (
            <div className="topbar-icon-group">
              <button
                type="button"
                className="topbar-icon-btn"
                onClick={() => onOpenFeedback("bug")}
                aria-label={t("버그 제보 및 건의사항", "Bug Report & Suggestions")}
                title={t("버그 제보 · 기능 건의", "Report a bug or suggest a feature")}
              >
                <PoeFeedbackScrollIcon size={15} />
              </button>
            </div>
          )}
          <DbLink onOpen={onOpenDb} />
          {onOpenMyBuilds && (
            <AccountControl
              auth={auth}
              buildCount={accountBuilds.length}
              onOpenBuilds={onOpenMyBuilds}
            />
          )}
          <LangToggle />
        </div>
      </header>

      {/* 중앙 검색 포털 (장식 없는 정통 PoE 스톤/브론즈 타이포그래피) */}
      <main className="index-center">
        <h1 className="index-title">
          Is Your <span className="index-title-accent">Build</span> Good?
        </h1>

        <div className="poe-ornament-rule" aria-hidden="true">
          <span className="poe-ornament-diamond" />
        </div>

        <p className="index-subtitle">
          {isKo ? (
            <>
              PoB 공유코드나 <code>pobb.in</code> 링크만 넣으세요. 설치 없이 웹에서 패시브 트리·장비를
              한글로 확인하고, <strong>실제 PoB 1 · 2 엔진 계산</strong>으로 딜·생존 개선안을 바로
              찾아줍니다.
            </>
          ) : (
            <>
              Just paste a PoB share code or <code>pobb.in</code> link. View and edit your passive
              tree and gear right in the browser — and find DPS &amp; survivability upgrades powered
              by the <strong>real PoB 1 &amp; 2 engine</strong>.
            </>
          )}
        </p>

        {/* 메인 검색창(Omnibox) */}
        <form className="omnibox-wrap" onSubmit={handleFormSubmit}>
          <div className={`omnibox ${busy ? "is-busy" : ""}`}>
            <div className="omnibox-icon" aria-hidden="true">
              {detected === "url" || detected === "share-url" ? (
                <Link2 size={17} color="#8888ff" />
              ) : detected === "xml" ? (
                <FileCode2 size={17} color="#c8a567" />
              ) : (
                <Search size={17} color="#9c8356" />
              )}
            </div>

            <input
              ref={inputRef}
              type="text"
              className="omnibox-input"
              value={query}
              disabled={busy}
              spellCheck={false}
              autoComplete="off"
              onChange={(e) => {
                setQuery(e.target.value);
                if (error) setError(null);
              }}
              onFocus={() => setOmniboxFocused(true)}
              onBlur={() => setOmniboxFocused(false)}
              placeholder={t(
                "피오비 입력창 (PoB 공유코드 · pobb.in 링크 · XML — PoE1 OR PoE2 지원)",
                "Paste PoB code, pobb.in URL, or XML (PoE1 OR PoE2 supported)",
              )}
              aria-label={t(
                "PoB 공유코드, pobb.in 링크 또는 XML 입력 (PoE1 OR PoE2 지원)",
                "Paste PoB code, pobb.in URL, or XML (PoE1 OR PoE2 supported)",
              )}
            />

            {detected !== "empty" && (
              <span className={`omnibox-kind kind-${detected === "share-url" ? "url" : detected}`}>
                {detected === "share-url"
                  ? t("공유 링크", "Share URL")
                  : detected === "url"
                    ? "pobb.in"
                    : detected === "xml"
                      ? "XML"
                      : t("PoB 코드", "PoB Code")}
              </span>
            )}

            {query && !busy && (
              <button
                type="button"
                className="omnibox-icon-btn"
                title={t("입력 지우기", "Clear input")}
                onClick={() => {
                  setQuery("");
                  setError(null);
                  inputRef.current?.focus();
                }}
              >
                <X size={15} />
              </button>
            )}

            <input
              ref={fileRef}
              type="file"
              accept=".xml,.txt"
              style={{ display: "none" }}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void submitFile(file, true);
                e.currentTarget.value = "";
              }}
            />

            <button
              type="button"
              className="omnibox-icon-btn"
              disabled={busy}
              title={t(".xml / .txt 파일 첨부", "Attach .xml / .txt file")}
              onClick={() => fileRef.current?.click()}
            >
              <Paperclip size={16} />
            </button>

            <button type="submit" className="omnibox-submit" disabled={busy}>
              {loadingMode === "recommend" ? (
                <>
                  <Loader2 size={14} className="spin" /> {t("분석 중...", "Analyzing...")}
                </>
              ) : (
                <>
                  <span>{t("빌드 검증 · 핵심 추천", "Analyze & Recommend")}</span>
                  <ArrowRight size={14} />
                </>
              )}
            </button>
          </div>

          {/* 검색창 하단 원클릭 액션 (불필요한 Auto/PoE1/PoE2 라디오 제거 · 빈 빌드 팝업 없이 즉시 시작) */}
          <div className="omnibox-actions omnibox-actions-centered">
            <button
              type="button"
              className="ghost-action"
              disabled={busy}
              onClick={() => void submitQuery(false)}
            >
              {loadingMode === "open" ? (
                <Loader2 size={13} className="spin" />
              ) : (
                <Wrench size={13} />
              )}
              <span>{t("웹 PoB로만 열기", "Open in Web PoB")}</span>
            </button>

            <button
              type="button"
              className="ghost-action"
              disabled={busy}
              onClick={() => fileRef.current?.click()}
            >
              <Paperclip size={13} />
              <span>{t(".xml / .txt 파일 첨부", "Attach .xml / .txt")}</span>
            </button>

            <button
              type="button"
              className="ghost-action"
              disabled={busy || !gamesAvailable.poe1}
              onClick={() => void startBlankBuild("poe1")}
            >
              {loadingMode === "blank-poe1" ? (
                <Loader2 size={13} className="spin" />
              ) : (
                <Plus size={13} />
              )}
              <span>{t("PoE 1 빈 빌드", "Blank PoE 1")}</span>
            </button>

            {gamesAvailable.poe2 && (
              <button
                type="button"
                className="ghost-action"
                disabled={busy}
                onClick={() => void startBlankBuild("poe2")}
              >
                {loadingMode === "blank-poe2" ? (
                  <Loader2 size={13} className="spin" />
                ) : (
                  <Plus size={13} />
                )}
                <span>{t("PoE 2 빈 빌드", "Blank PoE 2")}</span>
              </button>
            )}
            {gamesAvailable.poe2 && (
              <button type="button" className="ghost-action" disabled={busy}
                aria-expanded={showClasses} aria-controls="poe2-start-classes"
                onClick={() => void toggleClasses()}>
                {t("PoE 2 직업 선택", "Choose PoE 2 class")}
              </button>
            )}
          </div>
          {showClasses && gamesAvailable.poe2 && (
            <div id="poe2-start-classes" className="poe2-start-classes">
              {poe2Classes ? <>
                <label>{t("직업", "Class")}
                  <select value={poe2Class} disabled={busy} onChange={(e) => {
                    setPoe2Class(e.target.value);
                    setPoe2Ascendancy("None");
                  }}>
                    {poe2Classes.map((c) => (
                      <option key={c.name} value={c.name}>{translateClass("poe2", c.name).text}</option>
                    ))}
                  </select>
                </label>
                <label>{t("전직", "Ascendancy")}
                  <select value={poe2Ascendancy} disabled={busy} onChange={(e) => setPoe2Ascendancy(e.target.value)}>
                    <option value="None">{t("미전직", "None")}</option>
                    {poe2Classes.find((c) => c.name === poe2Class)?.ascendancies.map((a) => (
                      <option key={a.name} value={a.name}>{translateClass("poe2", a.name).text}</option>
                    ))}
                  </select>
                </label>
                {/* 선택한 직업·전직으로 바로 1.0 패시브 트리 시작 */}
                <button
                  type="button"
                  className="poe2-start-go"
                  disabled={busy}
                  onClick={() => void startBlankBuild("poe2")}
                >
                  {loadingMode === "blank-poe2" ? (
                    <Loader2 size={12} className="spin" />
                  ) : (
                    <Plus size={12} />
                  )}
                  <span>{t("이 직업으로 시작", "Start")}</span>
                </button>
              </> : <span role="status">{t("직업 목록을 불러오는 중…", "Loading classes…")}</span>}
            </div>
          )}

          {serverCapacity && (serverCapacity.workersFull || serverCapacity.recommendFull) && (
            <div className="capacity-notice-banner" role="status" style={{ marginTop: 12 }}>
              <strong>
                {serverCapacity.workersFull
                  ? t(
                      `현재 PoB 계산 요청이 순간 몰려 대기 중입니다 (연산 워커 ${serverCapacity.workersActive}/${serverCapacity.workersLimit} 가동 중)`,
                      `PoB calculation engines are momentarily busy (${serverCapacity.workersActive}/${serverCapacity.workersLimit} workers active)`,
                    )
                  : t(
                      `현재 자동 추천 대기열이 가득 찼습니다 (${serverCapacity.recommendRunning}건 분석 중 · 대기 ${serverCapacity.recommendQueued}/${serverCapacity.recommendMaxQueued})`,
                      `Auto-recommend queue is currently full (${serverCapacity.recommendRunning} running · ${serverCapacity.recommendQueued}/${serverCapacity.recommendMaxQueued} queued)`,
                    )}
              </strong>
              <span>
                {serverCapacity.workersFull
                  ? t(
                      "접속 인원 제한이 아니라 동시 연산 워커가 바쁜 상태이며, 보통 몇 초 안에 바로 처리됩니다. 잠시 후 다시 시도해 주세요.",
                      "This reflects simultaneous PoB calculation slots (not a visitor cap) and usually clears within a few seconds. Please retry shortly.",
                    )
                  : t(
                      "지금은 자동 빌드 추천을 바로 시작할 수 없습니다. '웹 PoB로만 열기'와 트리·장비 편집은 이용 가능하며, 추천은 잠시 후 다시 시도해 주세요.",
                      "New auto-recommendations are temporarily unavailable. You can still use 'Open in Web PoB' to edit passives and gear, then retry recommendation shortly.",
                    )}
              </span>
            </div>
          )}

          {error && <div className="error-banner" style={{ marginTop: 12 }}>{error}</div>}

          {/* 로그인 계정에 저장된 빌드 1클릭 이어쓰기 스트립 */}
          {auth?.user && accountBuilds.length > 0 && onOpenAccountBuild && (
            <section
              className="index-recent-strip index-account-strip"
              aria-label={t("내 계정 빌드", "My Saved Builds")}
            >
              <div className="index-recent-head">
                <span className="index-recent-title">
                  <Cloud size={12} color="var(--gold)" />
                  {t(
                    `내 계정 빌드 (${accountBuilds.length}/${auth.buildLimit})`,
                    `My Account Builds (${accountBuilds.length}/${auth.buildLimit})`,
                  )}
                </span>
                {onOpenMyBuilds && (
                  <button
                    type="button"
                    className="index-account-manage-btn"
                    onClick={onOpenMyBuilds}
                  >
                    {t("전체 관리", "Manage All")}
                  </button>
                )}
              </div>
              <div className="index-recent-grid">
                {accountBuilds.slice(0, 6).map((entry) => {
                  const isItemBusy = loadingRecentSid === entry.sessionId;
                  const roleRaw =
                    entry.summary?.ascendClassName && entry.summary.ascendClassName !== "None"
                      ? entry.summary.ascendClassName
                      : entry.summary?.className ?? "";
                  const roleLabel = roleRaw ? translateClass(entry.game, roleRaw).text : "";
                  return (
                    <div
                      key={entry.sessionId}
                      className={`index-recent-card is-account ${isItemBusy ? "is-loading" : ""}`}
                    >
                      <button
                        type="button"
                        className="index-recent-main"
                        disabled={busy}
                        onClick={async () => {
                          setLoadingMode("recent");
                          setLoadingRecentSid(entry.sessionId);
                          setError(null);
                          try {
                            await onOpenAccountBuild(entry);
                          } catch (err) {
                            setError(formatApiError(err, isKo));
                          } finally {
                            setLoadingMode(null);
                            setLoadingRecentSid(null);
                          }
                        }}
                        title={t(`${entry.name} 이어서 편집`, `Continue editing ${entry.name}`)}
                      >
                        <div className="index-recent-top">
                          <span className={`game-badge ${entry.game}`}>
                            {entry.game === "poe2" ? "PoE 2" : "PoE 1"}
                          </span>
                          <span className="index-recent-name">{entry.name}</span>
                          {isItemBusy && <Loader2 size={12} className="spin" />}
                        </div>
                        <div className="index-recent-meta">
                          <span>
                            Lv.{entry.summary?.level ?? 90}
                            {roleLabel ? ` · ${roleLabel}` : ""}
                          </span>
                          <span>{formatRelativeTime(entry.updatedAt * 1000, isKo)}</span>
                        </div>
                      </button>
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {/* 최근 작업한 빌드 1클릭 복원 스트립 */}
          {(() => {
            const accountIds = new Set(accountBuilds.map((b) => b.sessionId));
            const guestRecents = auth?.user
              ? recentBuilds.filter((r) => !accountIds.has(r.sessionId))
              : recentBuilds;
            if (guestRecents.length === 0) return null;
            return (
            <section
              className="index-recent-strip"
              aria-label={t("최근 작업한 빌드", "Recent Builds")}
            >
              <div className="index-recent-head">
                <span className="index-recent-title">
                  <Clock size={12} />
                  {t("최근 작업한 빌드", "Recent Builds")}
                </span>
                <span className="index-recent-hint">
                  {t("클릭 시 이전 세션 또는 로컬 백업에서 바로 이어서 열립니다", "Click to resume session or restore from local backup")}
                </span>
              </div>
              <div className="index-recent-grid">
                {guestRecents.map((entry) => {
                  const isItemBusy = loadingRecentSid === entry.sessionId;
                  const roleLabel =
                    entry.ascendancy && entry.ascendancy !== "None"
                      ? translateClass(entry.game, entry.ascendancy).text
                      : entry.className
                        ? translateClass(entry.game, entry.className).text
                        : "";
                  return (
                    <div
                      key={entry.sessionId}
                      className={`index-recent-card ${isItemBusy ? "is-loading" : ""}`}
                    >
                      <button
                        type="button"
                        className="index-recent-main"
                        disabled={busy}
                        onClick={() => void handleResumeRecentClick(entry)}
                        title={t(
                          `${entry.name} 이어서 열기`,
                          `Resume ${entry.name}`,
                        )}
                      >
                        <div className="index-recent-top">
                          <span className={`game-badge ${entry.game}`}>
                            {entry.game === "poe2" ? "PoE 2" : "PoE 1"}
                          </span>
                          <span className="index-recent-name">{entry.name}</span>
                          {isItemBusy && <Loader2 size={12} className="spin" />}
                        </div>
                        <div className="index-recent-meta">
                          <span>
                            Lv.{entry.level}
                            {roleLabel ? ` · ${roleLabel}` : ""}
                          </span>
                          <span>{formatRelativeTime(entry.updatedAt, isKo)}</span>
                        </div>
                      </button>
                      <button
                        type="button"
                        className="index-recent-remove"
                        disabled={busy}
                        title={t("최근 목록에서 제거", "Remove from recent list")}
                        aria-label={t("최근 목록에서 제거", "Remove from recent list")}
                        onClick={(e) => {
                          e.stopPropagation();
                          onRemoveRecent(entry.sessionId);
                        }}
                      >
                        <X size={11} />
                      </button>
                    </div>
                  );
                })}
              </div>
            </section>
            );
          })()}
        </form>
      </main>

      {/* 좌측 하단 원본 PoB 1 & 2 버전 표기 (은은한 회색) */}
      {(pobVersions?.poe1 || pobVersions?.poe2) && (
        <div
          className="index-pob-version"
          aria-label={t("원본 PoB 엔진 버전", "Path of Building Engine Versions")}
        >
          {[
            pobVersions?.poe1 ? `PoB 1 v${pobVersions.poe1}` : null,
            pobVersions?.poe2 ? `PoB 2 v${pobVersions.poe2}` : null,
          ]
            .filter(Boolean)
            .join(" · ")}
        </div>
      )}

      <footer className="index-footer">
        <span>
          {t(
            "로컬 Path of Building 1 & 2 실측 계산 엔진 기반 · 공유코드 / XML / pobb.in 자동 판별",
            "Powered by native Path of Building 1 & 2 calculation engines · Auto-detects Share Code / XML / pobb.in",
          )}
        </span>
        {onOpenFeedback && (
          <>
            <span className="index-footer-dot" aria-hidden="true">·</span>
            <button
              type="button"
              className="index-footer-feedback"
              onClick={() => onOpenFeedback("bug")}
            >
              <PoeFeedbackScrollIcon size={13} />
              <span>{t("버그 제보 · 건의", "Feedback & Bug Report")}</span>
            </button>
          </>
        )}
        <span className="index-footer-dot" aria-hidden="true">·</span>
        <a className="index-footer-feedback" href="/privacy">
          {t("개인정보처리방침", "Privacy Policy")}
        </a>
        <span className="index-footer-dot" aria-hidden="true">·</span>
        <a className="index-footer-feedback" href="/terms">
          {t("이용약관", "Terms")}
        </a>
        {/* GGG 공식 제3자 앱 면책 문구 (최하단 소형 표기) */}
        <div className="index-ggg-disclaimer">
          This product isn&apos;t affiliated with or endorsed by Grinding Gear Games in any way.
        </div>
      </footer>

      {dragging && (
        <div className="index-drop-overlay">
          <div className="index-drop-box">
            <FileCode2 size={32} color="#c8a567" />
            <strong>
              {t("여기에 PoB .xml / .txt 파일을 놓으세요", "Drop your PoB .xml / .txt file here")}
            </strong>
            <span>
              {t(
                "PoE 1 / PoE 2 자동 판별 후 즉시 분석을 시작합니다",
                "Automatically detects PoE 1 / PoE 2 and opens the build",
              )}
            </span>
          </div>
        </div>
      )}
    </div>
  );
};
