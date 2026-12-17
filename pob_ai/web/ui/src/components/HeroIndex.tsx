// PoE 다크 스톤 & 브론즈 미학의 메인 INDEX 검색 화면 ("Is Your Build Good?")

import React, {
  Suspense, useEffect, useMemo, useRef, useState, useSyncExternalStore,
} from "react";
import { lazyWithRecovery } from "../lazyWithRecovery";
import {
  AlertCircle,
  ArrowRight,
  Clock,
  Cloud,
  Download,
  FileCode2,
  Link2,
  Loader2,
  Paperclip,
  Plus,
  Search,
  X,
} from "lucide-react";
import { api, formatApiError } from "../api";
import { DOWNLOAD_ROUTE_PATH, isRunningInDesktopApp } from "../desktopApp";
import {
  BUILD_FILE_ACCEPT,
  detectBuildInputKind,
  detectBuildInputWarning,
  detectExternalUrlBadge,
  multilineBuildPaste,
  resolveBuildImportPayload,
  type BuildInputKind,
} from "../buildInput";
import {
  getClassAccentRgb,
  getClassEmblem,
  getClassFallbackKo,
  sortClassesClockwise,
} from "../classEmblems";
import { ClassMenuRail } from "./ClassMenuRail";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import {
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
import { scheduleAstrolabeStart } from "./astrolabeStart";
import { GggDisclaimer } from "./BrandPrimitives";
import { BuildEntryCard } from "./BuildEntryCard";
import { CapacityNoticeBanner } from "./CapacityNoticeBanner";
import { PoeFeedbackScrollIcon } from "./PoeIcons";

// Three.js 3D 성운 패시브 트리 성좌 & 실시간 AI 탐색 광맥 배경
// 로딩 중 또는 WebGL 비활성 환경에서도 구버전 와이어프레임 SVG 대신 일관된 다크 성운 배경을 유지한다.
// 장식용 캔버스라 청크를 받지 못해도 홈 전체를 새로고침(입력 유실)하지 않고 성운 배경으로 남는다.
const PoeAstrolabeCanvas = lazyWithRecovery(
  () => import("./PoeAstrolabeCanvas").then((mod) => ({ default: mod.PoeAstrolabeCanvas })),
  { reloadOnFail: false, retries: 1 },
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

interface Props {
  onOpenDb?: (path: string) => void;
  onOpenGuides?: (path: string) => void;
  onOpenDownload?: (path: string) => void;
  gamesAvailable: { poe1: boolean; poe2: boolean };
  poe1Classes?: GameCatalogue["classes"]["classes"];
  poe2Classes?: GameCatalogue["classes"]["classes"];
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

type DetectedKind = BuildInputKind;
type LoadingMode = "recommend" | "open" | "blank-poe1" | "blank-poe2" | "recent" | null;

export const HeroIndex: React.FC<Props> = ({
  onOpenDownload,
  gamesAvailable,
  poe1Classes,
  poe2Classes,
  pobVersions,
  serverCapacity,
  recentBuilds,
  auth = null,
  accountBuilds = [],
  onOpenAccountBuild,
  onLoaded,
  onResumeRecent,
  onRemoveRecent,
  onOpenFeedback,
}) => {
  const { isKo, lang, t, tKey } = useI18n();
  const { translateClass, ensurePack } = useGameI18n();
  const reducedMotion = useSyncExternalStore(
    subscribeMotionPreference,
    () => motionPreference.matches,
  );
  // 검색창이 그려지고 입력 가능해진 뒤에 Three.js 청크 요청과 WebGL 초기화를 시작한다.
  const [astrolabeStarted, setAstrolabeStarted] = useState(false);
  useEffect(() => {
    if (reducedMotion || astrolabeStarted) return;
    return scheduleAstrolabeStart(() => setAstrolabeStarted(true));
  }, [reducedMotion, astrolabeStarted]);
  const [openStartGame, setOpenStartGame] = useState<GameId | null>(null);
  const [startingBlankClass, setStartingBlankClass] = useState<{
    game: GameId;
    className: string;
  } | null>(null);
  const [query, setQuery] = useState("");
  const [omniboxFocused, setOmniboxFocused] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [loadingMode, setLoadingMode] = useState<LoadingMode>(null);
  const [loadingRecentSid, setLoadingRecentSid] = useState<string | null>(null);
  const [highlightNewBuild, setHighlightNewBuild] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const highlightTimerRef = useRef<number | null>(null);
  const highlightRafRef = useRef<number | null>(null);

  const detected = useMemo(() => detectBuildInputKind(query), [query]);
  const inputWarning = useMemo(
    () => detectBuildInputWarning(query, { isKo, lang }),
    [query, isKo, lang],
  );
  const busy = loadingMode !== null;

  const sortedPoe1Classes = useMemo(
    () => sortClassesClockwise("poe1", poe1Classes),
    [poe1Classes],
  );

  const sortedPoe2Classes = useMemo(
    () => sortClassesClockwise("poe2", poe2Classes),
    [poe2Classes],
  );

  const clearNewBuildHighlight = () => {
    if (highlightTimerRef.current !== null) {
      window.clearTimeout(highlightTimerRef.current);
      highlightTimerRef.current = null;
    }
    if (highlightRafRef.current !== null) {
      window.cancelAnimationFrame(highlightRafRef.current);
      highlightRafRef.current = null;
    }
    setHighlightNewBuild(false);
  };

  // URL/코드 미입력 상태에서 '빌드 열기'를 누르면 하단 새 빌드 버튼이 눈에 띄게 강조되도록 펄스 하이라이트를 재생한다.
  const triggerNewBuildHighlight = () => {
    clearNewBuildHighlight();
    highlightRafRef.current = window.requestAnimationFrame(() => {
      highlightRafRef.current = null;
      setHighlightNewBuild(true);
      highlightTimerRef.current = window.setTimeout(() => {
        highlightTimerRef.current = null;
        setHighlightNewBuild(false);
      }, 2600);
    });
  };

  useEffect(() => clearNewBuildHighlight, []);

  // 언어 전환 시 이미 열려 있는 PoE 2 클래스 선택기나 최근/계정 PoE 2 빌드의 직업명도 즉시 일본어 사전으로 반영한다.
  useEffect(() => {
    const hasPoe2Cards =
      openStartGame === "poe2" ||
      recentBuilds.some((b) => b.game === "poe2") ||
      accountBuilds.some((b) => b.game === "poe2");
    if (!hasPoe2Cards) return;
    if (isKo) void ensurePack("poe2", false, "ko");
    else if (lang === "ja") void ensurePack("poe2", false, "ja");
  }, [isKo, lang, openStartGame, recentBuilds, accountBuilds, ensurePack]);

  const toggleBlankClasses = (game: GameId) => {
    clearNewBuildHighlight();
    setOpenStartGame((prev) => {
      const next = prev === game ? null : game;
      if (next && (isKo || (lang === "ja" && next === "poe2"))) {
        void ensurePack(next, false, lang === "ja" && next === "poe2" ? "ja" : "ko");
      }
      return next;
    });
    setError(null);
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
      triggerNewBuildHighlight();
      setError(
        tKey(
          "hero.emptyError",
          "Paste a PoB code, link, or file — or click New PoE 1 / PoE 2 Build below to start fresh.",
        ),
      );
      inputRef.current?.focus();
      return;
    }
    setLoadingMode(autoRecommend ? "recommend" : "open");
    setError(null);
    try {
      const payload = resolveBuildImportPayload(trimmed, { game: "auto", isKo, lang });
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
    clearNewBuildHighlight();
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

  // 팝업 없이 1클릭으로 빈 빌드 즉시 시작 (PoE1/PoE2 모두 하단 캐릭터 선택 후 전직은 트리 내에서 선택)
  const startBlankBuild = async (game: GameId, className: string) => {
    setLoadingMode(game === "poe2" ? "blank-poe2" : "blank-poe1");
    setStartingBlankClass({ game, className });
    setError(null);
    try {
      const next = await api.newBuild({
        game,
        className,
        ascendancy: "None",
        level: 90,
        name: tKey("hero.newBuildName", "New Build"),
      });
      onLoaded(next, false);
    } catch (err) {
      setError(formatApiError(err, isKo));
    } finally {
      setLoadingMode(null);
      setStartingBlankClass(null);
    }
  };

  const handleFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void submitQuery(false);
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
        if (file) void submitFile(file, false);
      }}
    >
      {/* 동작 줄이기가 켜져 있으면 첫 렌더부터 정적 배경을 사용해 Three.js 로딩을 피한다.
          켜져 있지 않아도 검색창이 먼저 그려지고 입력 가능해질 때까지는 같은 정적 배경을 보여 준다. */}
      {reducedMotion || !astrolabeStarted ? (
        <AstrolabeNebulaBackdrop />
      ) : (
        <AstrolabeErrorBoundary>
          <Suspense fallback={<AstrolabeNebulaBackdrop />}>
            <PoeAstrolabeCanvas
              detectedKind={
                detected === "build"
                  ? "xml"
                  : detected === "invalid-url"
                    ? "empty"
                    : detected
              }
              isFocused={omniboxFocused}
              isDragging={dragging}
              isBusy={busy}
            />
          </Suspense>
        </AstrolabeErrorBoundary>
      )}

      {/* 중앙 검색 포털 (장식 없는 정통 PoE 스톤/브론즈 타이포그래피) */}
      <main className="index-center">
        <h1 className="index-title">
          Is Your <span className="index-title-accent">Build</span> Good?
        </h1>

        <div className="poe-ornament-rule" aria-hidden="true">
          <span className="poe-ornament-diamond" />
        </div>

        <p className="index-subtitle">
          {tKey("hero.subtitle.prefix", "Just paste a PoB share code or ")}
          <code>pobb.in</code>
          {tKey(
            "hero.subtitle.mid",
            " link. View and edit your passive tree and gear right in the browser — and find DPS & survivability upgrades powered by the ",
          )}
          <strong>{tKey("hero.subtitle.engine", "real PoB 1 & 2 engine")}</strong>
          {tKey("hero.subtitle.suffix", ".")}
        </p>

        {/* 메인 검색창(Omnibox) */}
        <form className="omnibox-wrap" onSubmit={handleFormSubmit}>
          <div className={`omnibox ${busy ? "is-busy" : ""}`}>
            <div className="omnibox-icon" aria-hidden="true">
              {detected === "invalid-url" ? (
                <AlertCircle size={17} color="#e59c45" />
              ) : detected === "url" || detected === "share-url" ? (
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
                clearNewBuildHighlight();
                if (error) setError(null);
              }}
              onPaste={(e) => {
                // 여러 줄 붙여넣기(XML 등)는 줄바꿈이 공백으로 바뀌기 전에 원문 그대로 입력값으로 둔다.
                const multiline = multilineBuildPaste(e.clipboardData.getData("text/plain"));
                if (multiline === null) return;
                e.preventDefault();
                setQuery(multiline);
                clearNewBuildHighlight();
                if (error) setError(null);
              }}
              onFocus={() => setOmniboxFocused(true)}
              onBlur={() => setOmniboxFocused(false)}
              placeholder={tKey(
                "hero.placeholder",
                "Paste PoB code, pobb.in / Maxroll / poe.ninja (/pob/) URL, XML, or .build JSON (PoE1/2)",
              )}
              aria-label={tKey(
                "hero.inputAria",
                "Paste PoB code, external share URL, XML, or .build JSON (PoE1 OR PoE2 supported)",
              )}
            />

            {detected !== "empty" && detected !== "invalid-url" && (
              <span
                className={`omnibox-kind kind-${detected === "share-url" ? "url" : detected === "build" ? "xml" : detected}`}
              >
                {detected === "share-url"
                  ? tKey("hero.badge.shareUrl", "Share URL")
                  : detected === "url"
                    ? detectExternalUrlBadge(query)
                    : detected === "xml"
                      ? "XML"
                      : detected === "build"
                        ? ".build"
                        : tKey("hero.badge.pobCode", "PoB Code")}
              </span>
            )}

            {query && !busy && (
              <button
                type="button"
                className="omnibox-icon-btn"
                title={tKey("hero.clearInput", "Clear input")}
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
              accept={BUILD_FILE_ACCEPT}
              style={{ display: "none" }}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void submitFile(file, false);
                e.currentTarget.value = "";
              }}
            />

            <button
              type="button"
              className="omnibox-icon-btn"
              disabled={busy}
              title={tKey("hero.attachTitle", "Attach .xml / .txt / .build file")}
              onClick={() => fileRef.current?.click()}
            >
              <Paperclip size={16} />
            </button>

            <button type="submit" className="omnibox-submit" disabled={busy}>
              {loadingMode === "open" || loadingMode === "recommend" ? (
                <>
                  <Loader2 size={14} className="spin" /> {tKey("hero.opening", "Opening...")}
                </>
              ) : (
                <>
                  <span>{tKey("hero.openBuild", "Open Build")}</span>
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
              onClick={() => fileRef.current?.click()}
            >
              <Paperclip size={13} />
              <span>{tKey("hero.attachFile", "Attach .xml / .txt / .build")}</span>
            </button>

            <button
              type="button"
              className={`ghost-action ${openStartGame === "poe1" ? "is-active" : ""} ${highlightNewBuild ? "is-new-build-highlight" : ""}`}
              disabled={busy || !gamesAvailable.poe1}
              aria-expanded={openStartGame === "poe1"}
              aria-controls="poe-start-classes"
              onClick={() => toggleBlankClasses("poe1")}
            >
              {loadingMode === "blank-poe1" ? (
                <Loader2 size={13} className="spin" />
              ) : (
                <Plus size={13} />
              )}
              <span>{tKey("hero.newPoe1Build", "New PoE 1 Build")}</span>
            </button>

            {gamesAvailable.poe2 && (
              <button
                type="button"
                className={`ghost-action ${openStartGame === "poe2" ? "is-active" : ""} ${highlightNewBuild ? "is-new-build-highlight" : ""}`}
                disabled={busy}
                aria-expanded={openStartGame === "poe2"}
                aria-controls="poe-start-classes"
                onClick={() => toggleBlankClasses("poe2")}
              >
                {loadingMode === "blank-poe2" ? (
                  <Loader2 size={13} className="spin" />
                ) : (
                  <Plus size={13} />
                )}
                <span>{tKey("hero.newPoe2Build", "New PoE 2 Build")}</span>
              </button>
            )}
          </div>
          {openStartGame &&
            ((openStartGame === "poe1" && gamesAvailable.poe1) ||
              (openStartGame === "poe2" && gamesAvailable.poe2)) &&
            (() => {
              const startGame = openStartGame;
              const classList = startGame === "poe2" ? sortedPoe2Classes : sortedPoe1Classes;
              return (
                <div id="poe-start-classes" className="poe2-start-classes">
                  <div className="poe2-start-classes-head">
                    <span>
                      {startGame === "poe2"
                        ? tKey(
                            "hero.pickPoe2Class",
                            "Pick a PoE 2 character to start (choose ascendancy inside the build)",
                          )
                        : tKey(
                            "hero.pickPoe1Class",
                            "Pick a PoE 1 character to start (choose ascendancy inside the build)",
                          )}
                    </span>
                  </div>
                  <ClassMenuRail
                    layout="inline"
                    rows={2}
                    firstRowCount={startGame === "poe2" ? 6 : undefined}
                    ariaLabel={
                      startGame === "poe2"
                        ? tKey("hero.pickPoe2ClassAria", "Choose PoE 2 starting class")
                        : tKey("hero.pickPoe1ClassAria", "Choose PoE 1 starting class")
                    }
                    items={classList.map((c) => {
                      const isStarting =
                        startingBlankClass?.game === startGame &&
                        startingBlankClass?.className === c.name &&
                        (loadingMode === "blank-poe1" || loadingMode === "blank-poe2");
                      const translated = translateClass(startGame, c.name).text;
                      const label =
                        isKo && translated === c.name
                          ? getClassFallbackKo(c.name)
                          : translated;
                      return {
                        id: `${startGame}:${c.name}`,
                        label,
                        iconUrl: getClassEmblem(startGame, c.name),
                        accentRgb: getClassAccentRgb(c.name),
                        active: isStarting,
                        loading: isStarting,
                        disabled: busy,
                        onClick: () => void startBlankBuild(startGame, c.name),
                      };
                    })}
                  />
                </div>
              );
            })()}

          <CapacityNoticeBanner
            serverCapacity={serverCapacity}
            context="home"
            style={{ marginTop: 12 }}
          />

          {/* Windows 데스크톱 오버레이 앱 단일 진입 링크 (앱 내부 WebView2에서는 자동 숨김) */}
          {!isRunningInDesktopApp() && (
            <div className="hero-desktop-app-wrap">
              <a
                href={DOWNLOAD_ROUTE_PATH}
                className="hero-desktop-app-link"
                onClick={(e) => {
                  if (!onOpenDownload || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) {
                    return;
                  }
                  e.preventDefault();
                  onOpenDownload(DOWNLOAD_ROUTE_PATH);
                }}
              >
                <span className="hero-desktop-app-hint">
                  {tKey(
                    "hero.desktopAppHint",
                    "Windows App · In-game Ctrl+D price check, passive guide & PoB build compare",
                  )}
                </span>
                <span className="hero-desktop-app-badge">
                  <Download size={12} aria-hidden="true" />
                  {tKey("hero.desktopAppCta", "Download")}
                </span>
              </a>
            </div>
          )}

          {(error || inputWarning) && (
            <div className="error-banner" role="alert" style={{ marginTop: 12 }}>
              {error ?? inputWarning?.message}
            </div>
          )}

          {/* 로그인 계정에 저장된 빌드 1클릭 이어쓰기 스트립 */}
          {auth?.user && accountBuilds.length > 0 && onOpenAccountBuild && (
            <section
              className="index-recent-strip index-account-strip"
              aria-label={tKey("hero.myBuilds", "My Saved Builds")}
            >
              <div className="index-recent-head">
                <span className="index-recent-title">
                  <Cloud size={12} color="var(--gold)" />
                  {tKey("hero.myAccountBuildsCount", "My Account Builds ({count}/{limit})", {
                    count: accountBuilds.length,
                    limit: auth.buildLimit,
                  })}
                </span>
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
                    <BuildEntryCard
                      key={entry.sessionId}
                      game={entry.game}
                      name={entry.name}
                      level={entry.summary?.level ?? 90}
                      className={entry.summary?.className}
                      ascendancy={entry.summary?.ascendClassName}
                      roleLabel={roleLabel}
                      updatedAtMs={entry.updatedAt * 1000}
                      variant="account"
                      isLoading={isItemBusy}
                      disabled={busy}
                      title={tKey("hero.continueEditing", "Continue editing {name}", {
                        name: entry.name,
                      })}
                      onOpen={async () => {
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
                    />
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
              aria-label={tKey("hero.recentBuilds", "Recent Builds")}
            >
              <div className="index-recent-head">
                <span className="index-recent-title">
                  <Clock size={12} />
                  {tKey("hero.recentBuilds", "Recent Builds")}
                </span>
                <span className="index-recent-hint">
                  {tKey("hero.recentHint", "Click to resume session or restore from local backup")}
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
                    <BuildEntryCard
                      key={entry.sessionId}
                      game={entry.game}
                      name={entry.name}
                      level={entry.level}
                      className={entry.className}
                      ascendancy={entry.ascendancy}
                      roleLabel={roleLabel}
                      updatedAtMs={entry.updatedAt}
                      variant="recent"
                      isLoading={isItemBusy}
                      disabled={busy}
                      title={tKey("hero.resumeBuild", "Resume {name}", { name: entry.name })}
                      onOpen={() => void handleResumeRecentClick(entry)}
                      onRemove={() => onRemoveRecent(entry.sessionId)}
                    />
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
          aria-label={tKey("hero.engineVersionsAria", "Path of Building Engine Versions")}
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
          {tKey(
            "hero.footerEngine",
            "Powered by native Path of Building 1 & 2 engines · Auto-detects Share Code / XML / .build / pobb.in / Maxroll / poe.ninja (/pob/)",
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
              <span>{tKey("nav.feedback", "Report Bug & Feedback")}</span>
            </button>
          </>
        )}
        <span className="index-footer-dot" aria-hidden="true">·</span>
        <a className="index-footer-feedback" href="/privacy">
          {tKey("hero.privacy", "Privacy Policy")}
        </a>
        <span className="index-footer-dot" aria-hidden="true">·</span>
        <a className="index-footer-feedback" href="/terms">
          {tKey("hero.terms", "Terms")}
        </a>
        {/* GGG 공식 제3자 앱 면책 문구 (최하단 소형 표기) */}
        <GggDisclaimer className="index-ggg-disclaimer" />
      </footer>

      {dragging && (
        <div className="index-drop-overlay">
          <div className="index-drop-box">
            <FileCode2 size={32} color="#c8a567" />
            <strong>
              {tKey("hero.dropTitle", "Drop your PoB .xml / .txt / .build file here")}
            </strong>
            <span>
              {tKey(
                "hero.dropSubtitle",
                "Automatically detects PoE 1 / PoE 2 and opens the build",
              )}
            </span>
          </div>
        </div>
      )}
    </div>
  );
};
