// POB AGENT 메인 애플리케이션 — 통합 슬림 헤더 · PoE 캐릭터 스탯 시트 · 풀블리드 패시브 트리 스튜디오

import React, { Suspense, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronUp,
  Cloud,
  Copy,
  Home,
  Layers,
  Loader2,
  MoreHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  ScrollText,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import {
  ApiError,
  api,
  clearSessionAccessCache,
  formatApiError,
  formatErrorDiagnostic,
  getSessionScope,
  isSessionShared,
  resolveActiveSessionId,
  setSessionForkListener,
  type SessionScope,
} from "./api";
import {
  AccountControl,
  MyBuildsDrawer,
  type BulkDeleteResult,
} from "./components/AccountMenu";
import { BRAND_NAME } from "./brand";
import { PobLoadMask } from "./components/PobLoadMask";
import { SiteHeader } from "./components/SiteHeader";
import { isDbPath, removeBuildParams } from "./db/route";
import { isDownloadPath } from "./desktopApp";
import { reportPageview } from "./utils/pageMetrics";
import { createEngagementMeter } from "./utils/engagementMetrics";
import { guideApi } from "./guides/api";
import { guideDetailPath, isGuidesPath, parseGuideRoute } from "./guides/route";
import type { MyGuideSummary } from "./guides/types";
import {
  GameBadge,
  GggDisclaimer,
} from "./components/BrandPrimitives";
import type { ConfigUpdateRequest } from "./components/ConfigCalcsTab";
import { PresetControls } from "./components/PresetControls";
import { HeroIndex } from "./components/HeroIndex";
import {
  PoeAtlasOracleIcon,
  PoeCalcsScaleIcon,
  PoeCombatSwordsIcon,
  PoeFeedbackScrollIcon,
  PoeGearShieldIcon,
  PoePassiveTreeIcon,
  PoeRedoRuneIcon,
  PoeScrollExportIcon,
  PoeScrollImportIcon,
  PoeSkillGemIcon,
  PoeSyncRuneIcon,
  PoeUndoRuneIcon,
  PoeWaystoneLinkIcon,
} from "./components/PoeIcons";
import { usePoeKeywords } from "./components/PoeKeywords";
import { useTreeEditSync } from "./treeEditSync";
import { useGameI18n } from "./gameI18n";
import { LangToggle, useI18n } from "./i18n";
import { applyDocumentSeo } from "./seoMeta";
import {
  buildShareUrl,
  clearVariantOrigin,
  copyTextToClipboard,
  findRecentBuild,
  formatHistoryAction,
  loadRecentBuilds,
  loadVariantOrigin,
  parseSessionIdFromLocation,
  parseShareCodeFromLocation,
  removeRecentBuild,
  saveVariantOrigin,
  syncBrowserUrlForSession,
  upsertRecentBuild,
  type RecentBuildEntry,
  type VariantOriginEntry,
  type WorkspaceTabId,
} from "./sessionStorage";
import { createChunkPreloader, preloadChunk } from "./chunkPreload";
import { SectionErrorBoundary } from "./components/SectionErrorBoundary";
import { lazyWithRecovery } from "./lazyWithRecovery";
import sinPortraitSmUrl from "./assets/sprites/sin/portrait-sm.webp";
import { translatePobWarning } from "./validationI18n";
import { isWarPath } from "./war/route";
import { craftPath, isCraftPath } from "./craft/route";
import {
  POB_DESKTOP_CRAFT_HANDOFF_EVENT,
  POB_DESKTOP_CRAFT_HANDOFF_KEY,
  consumePendingDesktopCraftHandoff,
  parseDesktopCraftHandoff,
  type DesktopCraftHandoffPayload,
} from "./craft/desktopHandoff";
import type {
  AccountBuildEntry,
  AuthStatus,
  BuildState,
  FeedbackKind,
  GameCatalogue,
  GameId,
  RecommendJobSnapshot,
  RecommendRequestOptions,
  SelectPresetRequest,
  ManagePresetRequest,
  PresetScope,
  ServerCapacity,
  SinApplyPayload,
  SinPresenceMode,
  SinTreeOverlay,
  TreeLayout,
  TreeLayoutNode,
  VariantResult,
  WeaponSetAllocMode,
  WeaponSetNumber,
} from "./types";

// 운영자 대시보드는 /admin 진입 시에만 지연 로드(일반 사용자 번들 크기 0 증가)
const AdminDashboard = lazyWithRecovery(() =>
  import("./components/AdminDashboard").then((mod) => ({ default: mod.AdminDashboard })),
);

// 데스크톱 오버레이 기기 페어링 승인 화면도 /overlay/pair 진입 시에만 지연 로드
const OverlayPairPage = lazyWithRecovery(() =>
  import("./overlay/OverlayPairPage").then((mod) => ({ default: mod.OverlayPairPage })),
);

const DbWorkspace = lazyWithRecovery(() => import("./db/DbWorkspace"));
const DesktopDownloadPage = lazyWithRecovery(() => import("./components/DesktopDownloadPage"));
// 정복전 아틀라스(/war)는 진입 시에만 지연 로드한다.
const WarAtlasPage = lazyWithRecovery(() =>
  import("./war/WarAtlasPage").then((mod) => ({ default: mod.WarAtlasPage })),
);
const CraftSimulatorPage = lazyWithRecovery(() => import("./craft/CraftSimulatorPage"));
const GuideDirectoryPage = lazyWithRecovery(() => import("./guides/GuideDirectoryPage"));
const GuideReaderPage = lazyWithRecovery(() => import("./guides/GuideReaderPage"));
const GuideDrawerEditor = lazyWithRecovery(() => import("./guides/GuideDrawerEditor"));
const PresetManagerModal = lazyWithRecovery(() => import("./components/PresetManagerModal"));

// 홈(/)·가이드·DB 초기 진입 JS 축소를 위해 워크스페이스 탭·추천·모달 청크를 경로별로 분리하고 진입 의도 시 프리로드한다.
const loadTreeCompareStudio = () => import("./components/TreeCompareStudio");
const loadSkillsTab = () => import("./components/SkillsTab");
const loadItemsTab = () => import("./components/ItemsTab");
const loadConfigCalcsTab = () => import("./components/ConfigCalcsTab");
const loadSinAdvisorWidget = () => import("./components/SinAdvisorWidget");
const loadImportPanel = () => import("./components/ImportModal");
const loadFeedbackModal = () => import("./components/FeedbackModal");

const TreeCompareStudio = lazyWithRecovery(() =>
  loadTreeCompareStudio().then((mod) => ({ default: mod.TreeCompareStudio })),
);
const SkillsTab = lazyWithRecovery(() =>
  loadSkillsTab().then((mod) => ({ default: mod.SkillsTab })),
);
const ItemsTab = lazyWithRecovery(() =>
  loadItemsTab().then((mod) => ({ default: mod.ItemsTab })),
);
const ConfigTab = lazyWithRecovery(() =>
  loadConfigCalcsTab().then((mod) => ({ default: mod.ConfigTab })),
);
const CalcsDiagnoseTab = lazyWithRecovery(() =>
  loadConfigCalcsTab().then((mod) => ({ default: mod.CalcsDiagnoseTab })),
);
const SinAdvisorWidget = lazyWithRecovery(() =>
  loadSinAdvisorWidget().then((mod) => ({ default: mod.SinAdvisorWidget })),
);
const ImportPanel = lazyWithRecovery(() =>
  loadImportPanel().then((mod) => ({ default: mod.ImportPanel })),
);
const FeedbackModal = lazyWithRecovery(() =>
  loadFeedbackModal().then((mod) => ({ default: mod.FeedbackModal })),
);

// 프리로드가 실패해도 거부를 남기지 않고, 시작 표시를 되돌려 다음 진입 의도에서 다시 받는다.
const workspaceTreePreload = createChunkPreloader(loadTreeCompareStudio);
const workspaceSecondaryWarmup = createChunkPreloader(() =>
  Promise.all([loadSinAdvisorWidget(), loadSkillsTab(), loadItemsTab(), loadConfigCalcsTab()]),
);

function preloadWorkspaceTree(): void {
  void workspaceTreePreload.start();
}

function preloadWorkspaceTab(tab: WorkspaceTabId): void {
  if (tab === "tree") {
    preloadWorkspaceTree();
  } else if (tab === "skills") {
    void preloadChunk(loadSkillsTab);
  } else if (tab === "items") {
    void preloadChunk(loadItemsTab);
  } else if (tab === "config" || tab === "calcs") {
    void preloadChunk(loadConfigCalcsTab);
  }
}

function warmWorkspaceSecondaryChunks(): void {
  void workspaceSecondaryWarmup.start();
}

function isHeroWorkspaceTrigger(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;
  return Boolean(
    target.closest(
      ".omnibox-input, .omnibox-submit, .omnibox-icon-btn, .ghost-action, .start-class-card, .build-entry-card",
    ),
  );
}

const SIN_PRESENCE_STORAGE_KEY = "pob_sin_presence_v1";

function loadSavedSinPresence(): SinPresenceMode {
  try {
    const raw = window.localStorage.getItem(SIN_PRESENCE_STORAGE_KEY);
    if (raw === "hidden" || raw === "compact" || raw === "companion") {
      return raw;
    }
  } catch {
    // 저장소 접근 불가 시 기본 컴팩트 모드 사용
  }
  return "compact";
}

function isAdminLocation(): boolean {
  if (typeof window === "undefined") return false;
  const p = window.location.pathname;
  return p === "/admin" || p.startsWith("/admin/");
}

function isOverlayPairLocation(): boolean {
  if (typeof window === "undefined") return false;
  const p = window.location.pathname;
  return p === "/overlay/pair" || p.startsWith("/overlay/pair/");
}

type TabId = WorkspaceTabId;

function isEditableEventTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  if (target.isContentEditable) return true;
  return Boolean(target.closest("[contenteditable='true']"));
}

function fmtStat(val: unknown): string {
  if (val === undefined || val === null) return "-";
  if (typeof val !== "number") return String(val);
  if (!Number.isFinite(val)) return String(val);
  if (Math.abs(val) >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`;
  if (Math.abs(val) >= 10_000) return Math.round(val).toLocaleString();
  if (Math.abs(val) >= 100) return Math.round(val).toLocaleString();
  return Number.isInteger(val) ? String(val) : val.toFixed(1);
}

function fmtInt(val: unknown): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "-";
  return Math.round(val).toLocaleString();
}

function pctBar(unreserved: unknown, total: unknown): number {
  const u = Number(unreserved ?? 0);
  const t = Number(total ?? 0);
  if (!Number.isFinite(u) || !Number.isFinite(t) || t <= 0) return 0;
  return Math.max(0, Math.min(100, Math.round((u / t) * 100)));
}

export const App: React.FC = () => {
  const [adminRoute, setAdminRoute] = useState<boolean>(() => isAdminLocation());
  const [overlayPairRoute, setOverlayPairRoute] = useState<boolean>(() => isOverlayPairLocation());

  useEffect(() => {
    const onPop = () => {
      setAdminRoute(isAdminLocation());
      setOverlayPairRoute(isOverlayPairLocation());
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  // 연결된 PC 관리 단독 경로(/overlay/pair) 진입도 실제 브라우저 JS 페이지뷰로 집계한다.
  useEffect(() => {
    if (overlayPairRoute) {
      reportPageview(window.location.pathname);
      return createEngagementMeter().listen();
    }
  }, [overlayPairRoute]);

  // 관리자(/admin) 또는 페어링(/overlay/pair) 단독 화면에서 데스크톱 크래프팅 handoff가 도착하면 MainApp으로 전환해 수신한다.
  useEffect(() => {
    if (!adminRoute && !overlayPairRoute) return;
    const readHostPayload = () =>
      parseDesktopCraftHandoff(
        (window as unknown as Record<string, unknown>)[POB_DESKTOP_CRAFT_HANDOFF_KEY],
      );
    const activateMain = (payload: DesktopCraftHandoffPayload) => {
      (window as unknown as Record<string, unknown>)[POB_DESKTOP_CRAFT_HANDOFF_KEY] = payload;
      setAdminRoute(false);
      setOverlayPairRoute(false);
    };
    const buffered = readHostPayload();
    if (buffered) {
      activateMain(buffered);
      return;
    }
    const onHandoff = (ev: Event) => {
      const detail = (ev as CustomEvent<unknown>).detail;
      const payload = parseDesktopCraftHandoff(detail) ?? readHostPayload();
      if (payload) activateMain(payload);
    };
    window.addEventListener(POB_DESKTOP_CRAFT_HANDOFF_EVENT, onHandoff);
    return () => window.removeEventListener(POB_DESKTOP_CRAFT_HANDOFF_EVENT, onHandoff);
  }, [adminRoute, overlayPairRoute]);

  if (overlayPairRoute) {
    return (
      <SectionErrorBoundary name="overlay-pair">
        <Suspense fallback={<PobLoadMask variant="fullscreen" label="연결된 PC 관리 화면을 여는 중…" />}>
          <OverlayPairPage
            onExit={() => {
              window.history.pushState(null, "", "/");
              setOverlayPairRoute(false);
            }}
            onGoDownload={() => {
              window.history.pushState(null, "", "/download");
              setOverlayPairRoute(false);
            }}
          />
        </Suspense>
      </SectionErrorBoundary>
    );
  }

  if (adminRoute) {
    return (
      <SectionErrorBoundary name="admin">
        <Suspense fallback={<PobLoadMask variant="fullscreen" label="관리자 화면을 여는 중…" />}>
          <AdminDashboard
            onExitAdmin={() => {
              window.history.pushState(null, "", "/");
              setAdminRoute(false);
            }}
          />
        </Suspense>
      </SectionErrorBoundary>
    );
  }

  return (
    <MainApp
      onOpenOverlayPair={() => {
        window.history.pushState(null, "", "/overlay/pair");
        setOverlayPairRoute(true);
      }}
    />
  );
};

const MainApp: React.FC<{ onOpenOverlayPair: () => void }> = ({ onOpenOverlayPair }) => {
  const { lang, isKo, t, tKey } = useI18n();
  const {
    packs,
    loadingGame,
    ensurePack,
    translateClass,
    translateGem,
    translateItemName,
    translateStatLine,
  } = useGameI18n();
  const { ensureKeywords, closeAll: closeKeywordPopups } = usePoeKeywords();
  const [gamesAvailable, setGamesAvailable] = useState({ poe1: true, poe2: false });
  const [pobVersions, setPobVersions] = useState<{ poe1?: string | null; poe2?: string | null }>({});
  const [serverCapacity, setServerCapacity] = useState<ServerCapacity | null>(null);
  const [state, setState] = useState<BuildState | null>(null);
  const [activeTab, setActiveTab] = useState<TabId>("tree");
  const [address, setAddress] = useState(() => window.location.pathname + window.location.search);
  // pushState/replaceState do not emit popstate. Keep the route observed by PV in sync.
  const syncSessionAddress = (sessionId: string | null, pushHistory = false) => {
    syncBrowserUrlForSession(sessionId, { pushHistory });
    setAddress(window.location.pathname + window.location.search);
  };
  const currentPathname = address.split("?")[0] || "/";
  useEffect(() => {
    reportPageview(currentPathname);
  }, [currentPathname]);
  const dbOpen = isDbPath(currentPathname);
  const guidesOpen = isGuidesPath(currentPathname);
  const downloadOpen = isDownloadPath(currentPathname);
  const warOpen = isWarPath(currentPathname);
  const craftOpen = isCraftPath(currentPathname);
  const subAppOpen = dbOpen || guidesOpen || downloadOpen || warOpen || craftOpen;
  const [engagement] = useState(createEngagementMeter);
  const visibleBuild = subAppOpen ? null : state?.sessionId ?? null;
  const visibleTab = visibleBuild ? activeTab : "tree";
  useEffect(() => engagement.listen(), [engagement]);
  useEffect(() => {
    engagement.showWorkspace(visibleBuild, visibleTab);
  }, [engagement, visibleBuild, visibleTab]);
  const guideRoute = useMemo(
    () => (guidesOpen ? parseGuideRoute(address) : null),
    [guidesOpen, address],
  );
  useEffect(() => {
    if (downloadOpen) {
      applyDocumentSeo({
        title: isKo
          ? "Windows 앱 다운로드 — POB AGENT"
          : lang === "ja"
            ? "Windowsアプリ ダウンロード — POB AGENT"
            : "Download Windows App — POB AGENT",
        description: isKo
          ? "PoE 1 & 2 인게임 Ctrl+D 실시간 시세·크래프팅 호가 비교와 내 빌드 즉시 비교를 지원하는 POB AGENT Windows 데스크톱 앱을 다운로드하세요."
          : lang === "ja"
            ? "PoE 1 & 2 ゲーム内 Ctrl+D 相場チェック・クラフト期待値・ビルド比較対応の POB AGENT Windows デスクトップアプリをダウンロード。"
            : "Download the POB AGENT Windows desktop app for in-game Ctrl+D price checks, open-affix crafting upside, and live PoB build comparison.",
        canonicalPath: "/download",
        lang,
      });
      return;
    }
    if (warOpen) {
      applyDocumentSeo({
        title: isKo
          ? "PoE 2 정복전 실시간 아틀라스 맵 — POB AGENT"
          : lang === "ja"
            ? "PoE 2 征服戦リアルタイムアトラスマップ — POB AGENT"
            : "PoE 2 Conquerors of Wraeclast Live War Map — POB AGENT",
        description: isKo
          ? "Conquerors of Wraeclast 성채 점령 현황을 세력 지도·전선·타임랩스·군주 랭킹·공성 타겟 파인더로 실시간 확인하세요."
          : lang === "ja"
            ? "Conquerors of Wraeclast の城塞占領状況を勢力マップ・前線・タイムラプス・君主ランキング・攻城ターゲット検索でリアルタイムに確認できます。"
            : "Track Conquerors of Wraeclast castle control live with a faction atlas, frontlines, timelapse replay, lord rankings and a siege target finder.",
        canonicalPath: "/war",
        lang,
      });
      return;
    }
    if (subAppOpen) return;
    if (state) {
      document.title = `${state.summary.name} — POB AGENT`;
      return;
    }
    applyDocumentSeo({
      title: isKo
        ? "POB AGENT (BETA) — PoE 1 & PoE 2 한글 웹 PoB · 빌드 분석 · 통합 DB"
        : lang === "ja"
          ? "POB AGENT (BETA) — PoE 1 & PoE 2 日本語対応Web版PoB・ビルド分析・公式DB"
          : "POB AGENT (BETA) — Is Your Build Good? (PoE1 & PoE2)",
      description: isKo
        ? "설치 없는 웹/모바일 Path of Building 1 & 2 — PoB 공유코드·pobb.in·Maxroll·인게임 .build 지원, 한글 패시브·장비·스킬 통합 DB 및 업그레이드 추천."
        : lang === "ja"
          ? "インストール不要のWeb/モバイル版Path of Building — PoB共有コード・pobb.in・Maxroll・.build対応、PoE2公式日本語DB（装備・スキルジェム・パッシブ）をブラウザですぐ利用できます。"
          : "No-install Web Path of Building for PoE 1 & 2 powered by the real upstream PoB engine — passive tree diff, gear/runes, item & gem DB, and upgrade recommendations.",
      canonicalPath: "/",
      lang,
    });
  }, [subAppOpen, downloadOpen, warOpen, state, isKo, lang]);
  useEffect(() => {
    if (!dbOpen) return;
    const url = new URL(location.href);
    if (removeBuildParams(url)) {
      history.replaceState(history.state, "", url);
      setAddress(url.pathname + url.search);
    }
  }, [address, dbOpen]);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileStatsOpen, setMobileStatsOpen] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [advisorOpen, setAdvisorOpen] = useState(false);
  const [guideDrawerOpen, setGuideDrawerOpen] = useState(false);
  const [sinOpen, setSinOpen] = useState(false);
  const [sinPresence, setSinPresence] = useState<SinPresenceMode>(() => loadSavedSinPresence());
  const [editingGuideId, setEditingGuideId] = useState<string | null>(null);
  const [pickNodeMode, setPickNodeMode] = useState(false);
  const [pickedNode, setPickedNode] = useState<{
    nodeId: number;
    treeVersion?: string;
    seq: number;
  } | null>(null);
  const [editingName, setEditingName] = useState(false);
  const [nameDraft, setNameDraft] = useState("");
  const [importModalMode, setImportModalMode] = useState<"code" | "url" | "file" | "new" | null>(
    null,
  );
  const [exportModal, setExportModal] = useState<{
    code: string;
    xml: string;
    filename: string;
  } | null>(null);
  const [copiedExport, setCopiedExport] = useState(false);
  const [copiedExportLink, setCopiedExportLink] = useState(false);
  const [exportingBuildFile, setExportingBuildFile] = useState(false);
  const [copiedShareLink, setCopiedShareLink] = useState(false);
  const [busy, setBusy] = useState(false);
  const [isSharedSession, setIsSharedSession] = useState(false);
  const [sessionScope, setSessionScope] = useState<SessionScope | null>(null);
  const [variantOrigin, setVariantOrigin] = useState<VariantOriginEntry | null>(null);
  const [forkingBuild, setForkingBuild] = useState(false);
  const [claimingBuild, setClaimingBuild] = useState(false);
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [accountBuilds, setAccountBuilds] = useState<AccountBuildEntry[]>([]);
  const [accountBuildsLoading, setAccountBuildsLoading] = useState(false);
  const [accountBuildsError, setAccountBuildsError] = useState<string | null>(null);
  const [myGuides, setMyGuides] = useState<MyGuideSummary[]>([]);
  const [myGuidesLoading, setMyGuidesLoading] = useState(false);
  const [myGuidesError, setMyGuidesError] = useState<string | null>(null);
  const [myBuildsOpen, setMyBuildsOpen] = useState(false);
  const [bannerError, setBannerErrorState] = useState<string | null>(null);
  const [bannerRetryAction, setBannerRetryAction] = useState<{
    label: string;
    run: () => void;
  } | null>(null);
  const [recentErrors, setRecentErrors] = useState<string[]>([]);
  const [presetManagerScope, setPresetManagerScope] = useState<PresetScope | null>(null);
  const presetRequestPending = useRef(false);
  const [feedbackModalKind, setFeedbackModalKind] = useState<FeedbackKind | null>(null);
  const [appToast, setAppToast] = useState<{ text: string; tone?: "info" | "ok" } | null>(null);
  const [recentBuilds, setRecentBuilds] = useState<RecentBuildEntry[]>(() => loadRecentBuilds());
  const [restoringKind, setRestoringKind] = useState<"share" | "session" | null>(() => {
    if (
      isDbPath(window.location.pathname) ||
      isGuidesPath(window.location.pathname) ||
      isDownloadPath(window.location.pathname) ||
      isWarPath(window.location.pathname) ||
      isCraftPath(window.location.pathname)
    ) {
      return null;
    }
    if (parseShareCodeFromLocation()) return "share";
    if (parseSessionIdFromLocation()) return "session";
    return null;
  });

  // 게임별 정적 카탈로그 및 트리 레이아웃 캐시
  const [catalogues, setCatalogues] = useState<Partial<Record<GameId, GameCatalogue>>>({});
  const [loadedTree, setLoadedTree] = useState<{ key: string; layout: TreeLayout } | null>(null);
  const [treeLoadError, setTreeLoadError] = useState<{ key: string; cause: unknown } | null>(null);
  const [treeLoadAttempt, setTreeLoadAttempt] = useState(0);
  const [visitedTreeSession, setVisitedTreeSession] = useState<string | null>(null);

  // 빌드 추천 작업 & 트리 Diff 오버레이 상태
  const [recJob, setRecJob] = useState<RecommendJobSnapshot | null>(null);
  const [recError, setRecError] = useState<string | null>(null);
  const [diffVariant, setDiffVariant] = useState<VariantResult | null>(null);
  // 씬(Sin) 조언 카드에서 요청한 패시브 트리 노드 강조(시안 비콘) 및 추천 노드 겹쳐보기 오버레이 상태
  const [sinHighlight, setSinHighlight] = useState<{ ids: number[]; seq: number } | null>(null);
  const [sinOverlay, setSinOverlay] = useState<SinTreeOverlay | null>(null);
  // 패시브 트리 주얼 소켓 클릭 시 장비 탭에서 바로 열 슬롯 이름
  const [pendingItemSlot, setPendingItemSlot] = useState<string | null>(null);
  // 데스크톱 앱에서 전달된 인게임 아이템 크래프팅 handoff 1회성 상태
  const [pendingCraftHandoff, setPendingCraftHandoff] =
    useState<DesktopCraftHandoffPayload | null>(null);
  // PoE2 무기 세트 할당 모드 (0=공용 일반, 1=무기 세트 I, 2=무기 세트 II) — 탭 전환에도 유지
  const [allocMode, setAllocMode] = useState<WeaponSetAllocMode>(0);
  const sseRef = useRef<EventSource | null>(null);
  // 비동기 씬/전투 설정 응답이 홈 복귀·세션/스펙 전환 이후 화면을 덮어쓰지 않도록 추적
  const activeSessionIdRef = useRef<string | null>(null);
  activeSessionIdRef.current = state?.sessionId ?? null;
  const latestStateRef = useRef<BuildState | null>(null);
  latestStateRef.current = state;
  const applyServerState = (next: BuildState) => {
    latestStateRef.current = next;
    setState(next);
  };
  const configReqSeqRef = useRef(0);
  const toastTimerRef = useRef<number | null>(null);
  const shareCopyTimerRef = useRef<number | null>(null);
  const lastBackedUpKeyRef = useRef<string>("");
  const backupSeqRef = useRef(0);
  const historyInFlightRef = useRef(false);

  const showToast = (text: string, tone: "info" | "ok" = "info") => {
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    setAppToast({ text, tone });
    toastTimerRef.current = window.setTimeout(() => {
      setAppToast(null);
      toastTimerRef.current = null;
    }, 2400);
  };

  // 버그 제보 컨텍스트 첨부용 최근 클라이언트 오류 링 버퍼 (공개 코드·상태·추적 ID만 보관, 원문·클립보드 줄 제외)
  const recordClientError = (diag: string | null) => {
    const cleaned = (diag ?? "").trim();
    if (!cleaned) return;
    setRecentErrors((prev) => {
      if (prev[prev.length - 1] === cleaned) return prev;
      return [...prev.filter((item) => item !== cleaned), cleaned].slice(-5);
    });
  };

  const setBannerError = (
    msg: string | null,
    opts?: { retry?: { label: string; run: () => void } | null; cause?: unknown },
  ) => {
    setBannerErrorState(msg);
    setBannerRetryAction(msg ? (opts?.retry ?? null) : null);
    if (msg && opts?.cause !== undefined) {
      recordClientError(formatErrorDiagnostic(opts.cause));
    }
  };

  useEffect(() => {
    const onWinError = (ev: ErrorEvent) => {
      const name = ev.error instanceof Error ? ev.error.name : "WindowError";
      recordClientError(`runtime:${name}`);
    };
    const onUnhandledRejection = (ev: PromiseRejectionEvent) => {
      recordClientError(formatErrorDiagnostic(ev.reason) ?? "runtime:UnhandledRejection");
    };
    window.addEventListener("error", onWinError);
    window.addEventListener("unhandledrejection", onUnhandledRejection);
    return () => {
      window.removeEventListener("error", onWinError);
      window.removeEventListener("unhandledrejection", onUnhandledRejection);
    };
  }, []);

  const refreshHealth = () => {
    void api
      .health()
      .then((h) => {
        setGamesAvailable(h.games);
        if (h.versions) setPobVersions(h.versions);
        if (h.capacity) setServerCapacity(h.capacity);
      })
      .catch(() => {});
  };

  const refreshAccountBuilds = async () => {
    setAccountBuildsLoading(true);
    setAccountBuildsError(null);
    try {
      const res = await api.myBuilds();
      setAccountBuilds(res.builds);
      setAuth((prev) =>
        prev ? { ...prev, buildCount: res.count, buildLimit: res.limit } : prev,
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAccountBuilds([]);
        setAuth((prev) => (prev ? { ...prev, user: null, buildCount: 0 } : prev));
      } else {
        setAccountBuildsError(formatApiError(err, isKo));
        recordClientError(formatErrorDiagnostic(err));
      }
    } finally {
      setAccountBuildsLoading(false);
    }
  };

  const refreshMyGuides = async () => {
    setMyGuidesLoading(true);
    setMyGuidesError(null);
    try {
      const res = await guideApi.listMine();
      setMyGuides(res.items);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setMyGuides([]);
      } else {
        setMyGuidesError(formatApiError(err, isKo));
        recordClientError(formatErrorDiagnostic(err));
      }
    } finally {
      setMyGuidesLoading(false);
    }
  };

  const refreshAuth = async () => {
    try {
      const status = await api.authMe();
      setAuth(status);
      if (status.user) {
        void refreshAccountBuilds();
        void refreshMyGuides();
      } else {
        setAccountBuilds([]);
        setMyGuides([]);
      }
    } catch {
      // 인증 상태 조회 실패 시 게스트 모드로 안전 유지
    }
  };

  useEffect(() => {
    refreshHealth();
    void refreshAuth();
    // Google OAuth 콜백 오류 쿼리 파라미터 처리 후 주소창 정리
    try {
      const url = new URL(window.location.href);
      const authErr = url.searchParams.get("auth_error");
      if (authErr) {
        url.searchParams.delete("auth_error");
        window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
        const msg =
          authErr === "cancelled"
            ? t("Google 로그인이 취소되었습니다.", "Google sign-in was cancelled.")
            : authErr === "invalid_state"
              ? t("로그인 요청이 만료되었습니다. 다시 시도해 주세요.", "Sign-in session expired. Please try again.")
              : authErr === "not_configured"
                ? t("Google 로그인이 아직 서버에 설정되지 않았습니다.", "Google sign-in is not configured on this server yet.")
                : authErr === "suspended"
                  ? t("정지된 계정입니다. 관리자에게 문의해 주세요.", "This account has been suspended. Please contact an administrator.")
                  : t("Google 로그인 중 오류가 발생했습니다. 다시 시도해 주세요.", "Google sign-in failed. Please try again.");
        setBannerError(msg);
      }
    } catch {
      // 안전 무시
    }
    return () => {
      sseRef.current?.close();
      if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
      if (shareCopyTimerRef.current !== null) window.clearTimeout(shareCopyTimerRef.current);
    };
    // 최초 마운트 시 1회 실행
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 홈 화면이거나 추천 대기열/워커 포화 안내가 떠 있을 때만 20초 간격으로 수용량 상태를 갱신
  const shouldPollCapacity =
    (!state && !subAppOpen) ||
    Boolean(serverCapacity?.recommendFull || serverCapacity?.workersFull || recError);
  useEffect(() => {
    if (!shouldPollCapacity) return;
    const timer = window.setInterval(refreshHealth, 20_000);
    return () => window.clearInterval(timer);
  }, [shouldPollCapacity]);

  async function loadCatalogue(game: GameId) {
    if (catalogues[game]) return;
    const cat = await api.catalogue(game);
    setCatalogues((prev) => ({ ...prev, [game]: cat }));
  }

  const studioGame = state?.game;
  useEffect(() => {
    if (!studioGame) return;
    if (isKo) void ensurePack(studioGame, false, "ko");
    else if (lang === "ja" && studioGame === "poe2") void ensurePack(studioGame, false, "ja");
  }, [isKo, lang, studioGame, ensurePack]);

  // 세션 복구 또는 워크스페이스 진입 시 트리 청크를 즉시 프리로드하고, 유휴 시간에 보조 탭·어드바이저를 예열한다.
  useEffect(() => {
    if (restoringKind || state) {
      preloadWorkspaceTree();
    }
  }, [restoringKind, state]);

  useEffect(() => {
    if (!state || subAppOpen || workspaceSecondaryWarmup.started()) return;
    const win = window as Window & {
      requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number;
      cancelIdleCallback?: (id: number) => void;
    };
    if (typeof win.requestIdleCallback === "function") {
      const id = win.requestIdleCallback(() => warmWorkspaceSecondaryChunks(), { timeout: 1400 });
      return () => win.cancelIdleCallback?.(id);
    }
    const timer = window.setTimeout(() => warmWorkspaceSecondaryChunks(), 700);
    return () => window.clearTimeout(timer);
  }, [state, subAppOpen]);

  // 세션이 열리면 해당 게임 카탈로그 및 PoE2 매커니즘 용어 사전을 자동 로드
  useEffect(() => {
    if (!state) return;
    if (!catalogues[state.game]) {
      void loadCatalogue(state.game).catch(() => {});
    }
    if (state.game === "poe2") {
      ensureKeywords("poe2");
    }
  }, [state?.game, ensureKeywords]);

  // 탭 또는 세션 전환 시 열려 있던 PoE2 매커니즘 중첩 팝업을 깔끔히 닫음
  useEffect(() => {
    closeKeywordPopups();
  }, [activeTab, subAppOpen, state?.sessionId, state?.game, closeKeywordPopups]);

  const studioSession = state?.sessionId;
  const dynamicTree = state?.tree.hasDynamicNodes === true;
  const activeTreeVersion = state?.summary.treeVersion;
  const activeClassName = state?.summary.className ?? "";
  const activeAscendancy = state?.summary.ascendClassName ?? "";
  const treeVisible = !subAppOpen && activeTab === "tree";
  const treeStarted = Boolean(studioSession && (treeVisible || visitedTreeSession === studioSession));
  useEffect(() => {
    if (treeVisible && studioSession) setVisitedTreeSession(studioSession);
  }, [treeVisible, studioSession]);

  // 정적 트리는 게임·버전 단위로 공유한다. 주얼 효과와 스펙이 반영된 레이아웃은 이 빌드에만 속한다.
  const dynamicKey = useMemo(() => dynamicTree && state ? JSON.stringify([
    state.presets?.activeTreeSpecId, activeClassName, activeAscendancy, state.summary.secondaryAscendClassName,
    state.slots.filter((s) => s.kind === "jewel" && s.item).map((s) => [s.name, s.active, s.item]),
    state.tree.allocatedIds.filter((id) => id >= 0x10000),
    state.tree.variantChoices,
  ]) : "", [dynamicTree, state?.presets?.activeTreeSpecId, activeClassName, activeAscendancy,
    state?.summary.secondaryAscendClassName, state?.slots, state?.tree.allocatedIds, state?.tree.variantChoices]);
  const layoutKey = JSON.stringify([studioSession, studioGame, activeTreeVersion, dynamicKey]);
  const treeLayout = loadedTree?.key === layoutKey ? loadedTree.layout : null;
  useEffect(() => {
    if (!studioSession || !studioGame || !treeStarted) return;
    let current = true;
    const read = async () => {
      if (dynamicTree) return api.treeLayout(studioSession, true);
      try {
        return await api.getStaticTreeLayout(studioGame, activeTreeVersion);
      } catch (error) {
        // 공개 아카이브에 없는 구버전 트리는 그 빌드를 연 PoB에서 읽는다.
        if (!current || !(error instanceof ApiError && error.status === 404 && activeTreeVersion)) throw error;
        return api.treeLayout(studioSession, false);
      }
    };
    void read().then((layout) => {
      if (current) {
        setTreeLoadError(null);
        setLoadedTree({ key: layoutKey, layout });
      }
    }, (cause) => {
      if (current) setTreeLoadError({ key: layoutKey, cause });
    });
    return () => { current = false; };
  }, [studioGame, studioSession, treeStarted, activeTreeVersion, dynamicTree, layoutKey, treeLoadAttempt]);

  // PoE2 직업·전직별 분기 시작/어센던시 노드(isSwitchable)를 현재 캐릭터 직업·전직 기준으로 즉시 치환 (PoB2 PassiveSpec.lua:1547 기준)
  const effectiveTreeLayout = useMemo<TreeLayout | null>(() => {
    if (!treeLayout) return null;
    if (treeLayout.game !== "poe2") return treeLayout;
    const cls = activeClassName;
    const asc = activeAscendancy && activeAscendancy !== "None" ? activeAscendancy : "";
    if (!cls && !asc) return treeLayout;
    let changed = false;
    const nextNodes = treeLayout.nodes.map((n) => {
      const sw = n.switchableOptions;
      if (!sw) return n;
      const opt = (cls ? sw[cls] : undefined) ?? (asc ? sw[asc] : undefined);
      if (!opt) return n;
      changed = true;
      const nextIcon = opt.icon ?? n.icon;
      return {
        ...n,
        name: opt.name,
        stats: opt.stats,
        icon: nextIcon,
        activeIcon: opt.icon ? nextIcon : n.activeIcon,
        inactiveIcon: opt.icon ? nextIcon : n.inactiveIcon,
        variantId: opt.id,
      };
    });
    return changed ? { ...treeLayout, nodes: nextNodes } : treeLayout;
  }, [treeLayout, activeClassName, activeAscendancy]);

  const subscribeJob = (jobId: string, targetSid: string) => {
    sseRef.current?.close();
    const es = new EventSource(`/api/jobs/${jobId}/stream`);
    sseRef.current = es;

    const refresh = () => {
      if (activeSessionIdRef.current !== targetSid) {
        es.close();
        return;
      }
      void api
        .getJob(jobId)
        .then((snap) => {
          if (activeSessionIdRef.current !== targetSid) {
            es.close();
            return;
          }
          setRecJob(snap);
          if (snap.status === "finished" && snap.result?.variants?.length) {
            setDiffVariant((prev) => {
              if (prev) return prev;
              const best =
                snap.result!.variants.find((v) => v.improved && v.id === "balanced") ??
                snap.result!.variants.find((v) => v.improved) ??
                snap.result!.variants[0];
              return best ?? null;
            });
          }
          if (snap.status === "finished" || snap.status === "failed") {
            es.close();
          }
        })
        .catch((err) => {
          if (activeSessionIdRef.current !== targetSid) {
            es.close();
            return;
          }
          // 배포 재시작·TTL 만료로 작업이 사라진 경우 무한 재연결을 멈추고 재시도 안내 표시
          if (err instanceof ApiError && err.status === 404) {
            es.close();
            setRecJob(null);
            setRecError(formatApiError(err, isKo));
          }
        });
    };
    es.addEventListener("status", refresh);
    es.addEventListener("progress", refresh);
    es.addEventListener("finished", refresh);
    es.addEventListener("failed", refresh);
    es.onerror = () => {
      refresh();
    };
  };

  const handleSingleToggleNode = async (
    node: TreeLayoutNode,
    currentlyAllocated: boolean,
    opts?: {
      attribute?: string;
      attributeIndex?: number;
      weaponSet?: WeaponSetAllocMode;
      masteryEffect?: number;
      variantEffect?: number;
    },
  ) => {
    const cur = latestStateRef.current;
    if (!cur) return;
    const targetSid = cur.sessionId;
    configReqSeqRef.current += 1;
    setBusy(true);
    setBannerError(null);
    try {
      let next: BuildState;
      if (currentlyAllocated) {
        next = await api.deallocateNode(targetSid, node.id);
      } else {
        // 같은 무기 세트에 이미 다른 무료 무기 숙련이 할당돼 있으면 해제+할당 2-op 배치로 원자 교체한다.
        const targetWs = opts?.weaponSet;
        const isFreeMastery =
          cur.game === "poe2" &&
          Boolean(node.isFreeAllocate && node.ascendancy === "Master at Arms") &&
          (targetWs === 1 || targetWs === 2 || targetWs === 3);
        const existingMasteryId = isFreeMastery
          ? cur.tree.allocatedIds.find((id) => {
              if (id === node.id) return false;
              if (cur.tree.weaponSets?.[String(id)] !== targetWs) return false;
              const other = treeLayout?.nodes.find((n) => n.id === id);
              return Boolean(other?.isFreeAllocate && other.ascendancy === "Master at Arms");
            })
          : undefined;
        if (existingMasteryId !== undefined && targetWs) {
          next = await api.batchTreeOps(targetSid, {
            expectedRevision: cur.history?.revision ?? 0,
            ops: [
              { action: "deallocate", nodeId: existingMasteryId },
              { action: "allocate", nodeId: node.id, weaponSet: targetWs },
            ],
          });
        } else {
          next = await api.allocateNode(targetSid, node.id, opts);
        }
      }
      if (activeSessionIdRef.current === targetSid || activeSessionIdRef.current === next.sessionId) {
        applyServerState(next);
      }
    } catch (err) {
      if (activeSessionIdRef.current === targetSid) {
        setBannerError(formatApiError(err, isKo));
      }
    } finally {
      setBusy(false);
    }
  };

  // 패시브 트리 0ms 낙관적 예측 + 450ms 디바운스 배치 동기화 훅
  const {
    effectiveState,
    syncStatus: treeSyncStatus,
    handleTreeNodeToggle,
    flushPendingTreeOps,
    resetTreeSync,
    adoptForkedSession,
    reloadFromServer: reloadTreeFromServer,
  } = useTreeEditSync({
    state,
    layout: effectiveTreeLayout,
    isKo,
    onServerState: applyServerState,
    onError: (msg) => setBannerError(msg),
    onReloadFailed: (_sid, err) => {
      recordClientError(formatErrorDiagnostic(err));
      setBannerRetryAction({
        label: isKo ? "최신 빌드 다시 불러오기" : "Reload build",
        run: () => void reloadTreeFromServer(),
      });
    },
    onSingleToggle: handleSingleToggleNode,
  });

  const hasUnsavedTreeEdits = treeSyncStatus.pendingCount > 0 || treeSyncStatus.syncing;
  useEffect(() => {
    if (!hasUnsavedTreeEdits) return;
    // 대기 중이거나 저장 중인 트리 편집이 있을 때만 브라우저의 이탈 확인을 요청한다.
    const warnBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", warnBeforeUnload);
    return () => window.removeEventListener("beforeunload", warnBeforeUnload);
  }, [hasUnsavedTreeEdits]);

  const handleStartRecommend = async (
    opts: RecommendRequestOptions = {},
    targetSession?: BuildState,
  ) => {
    if (!targetSession) {
      if (!(await flushPendingTreeOps())) return;
    }
    const s = targetSession ?? latestStateRef.current;
    if (!s) return;
    setBannerError(null);
    setRecError(null);
    setActiveTab("tree");
    setGuideDrawerOpen(false);
    setSinOpen(false);
    setAdvisorOpen(true);
    setDiffVariant(null);
    try {
      const snap = await api.startRecommend(s.sessionId, opts);
      if (activeSessionIdRef.current !== s.sessionId) return;
      setRecJob(snap);
      subscribeJob(snap.jobId, s.sessionId);
    } catch (err) {
      if (activeSessionIdRef.current === s.sessionId) {
        const msg = formatApiError(err, isKo);
        setRecError(msg);
        setBannerError(msg);
        if (err instanceof ApiError && (err.status === 429 || err.status === 503)) {
          if (err.capacity) {
            setServerCapacity((prev) => ({
              recommendRunning: err.capacity?.recommendRunning ?? prev?.recommendRunning ?? 0,
              recommendMaxConcurrent:
                err.capacity?.recommendMaxConcurrent ?? prev?.recommendMaxConcurrent ?? 1,
              recommendQueued: err.capacity?.recommendQueued ?? prev?.recommendQueued ?? 0,
              recommendMaxQueued: err.capacity?.recommendMaxQueued ?? prev?.recommendMaxQueued ?? 0,
              recommendFull: err.capacity?.recommendFull ?? prev?.recommendFull ?? false,
              workersActive: prev?.workersActive ?? 0,
              workersLimit: prev?.workersLimit ?? 0,
              workersWaiting: prev?.workersWaiting ?? 0,
              workersFull: prev?.workersFull ?? false,
            }));
          }
          refreshHealth();
        }
      }
    }
  };

  const handleLoaded = (
    next: BuildState,
    autoRecommend = false,
    initialTab: TabId = "tree",
    knownCode?: string,
    replaceSessionId?: string,
    opts?: { pushHistory?: boolean; preserveBannerError?: boolean },
  ) => {
    preloadWorkspaceTab(initialTab);
    if (initialTab !== "tree") preloadWorkspaceTree();
    resetTreeSync();
    configReqSeqRef.current += 1;
    applyServerState(next);
    setPresetManagerScope(null);
    setImportModalMode(null);
    setRecJob(null);
    setRecError(null);
    setDiffVariant(null);
    setSinHighlight(null);
    setSinOverlay(null);
    setAllocMode(0);
    setEditingName(false);
    if (!opts?.preserveBannerError) {
      setBannerError(null);
    }
    setIsSharedSession(isSessionShared(next.sessionId));
    setSessionScope(getSessionScope(next.sessionId));
    setVariantOrigin(loadVariantOrigin(next.sessionId));
    if (getSessionScope(next.sessionId) === "account") {
      void refreshAccountBuilds();
    }
    setActiveTab(initialTab);
    setAdvisorOpen(autoRecommend);
    if (!isDbPath(window.location.pathname)) {
      syncSessionAddress(next.sessionId, opts?.pushHistory);
    }
    setRecentBuilds(
      upsertRecentBuild(
        {
          sessionId: next.sessionId,
          game: next.game,
          name: next.summary.name,
          className: next.summary.className,
          ascendancy: next.summary.ascendClassName,
          level: next.summary.level,
          code: knownCode,
          tab: initialTab,
          updatedAt: Date.now(),
        },
        replaceSessionId,
      ),
    );
    if (next.importNotice?.kind === "poe2_build_planner") {
      const r = next.importNotice;
      const skippedPartsKo: string[] = [];
      const skippedPartsEn: string[] = [];
      if (r.skippedPassives > 0) {
        skippedPartsKo.push(`패시브 ${r.skippedPassives}개 미적용`);
        skippedPartsEn.push(`${r.skippedPassives} passives skipped`);
      }
      if (r.skippedSkills > 0) {
        skippedPartsKo.push(`스킬 ${r.skippedSkills}개 미적용`);
        skippedPartsEn.push(`${r.skippedSkills} skills skipped`);
      }
      if (r.rareSlotNotes > 0) {
        skippedPartsKo.push(`희귀 장비 ${r.rareSlotNotes}슬롯 메모 보존`);
        skippedPartsEn.push(`${r.rareSlotNotes} non-unique slots saved as notes`);
      }
      const extraKo = skippedPartsKo.length > 0 ? ` · ${skippedPartsKo.join(", ")}` : "";
      const extraEn = skippedPartsEn.length > 0 ? ` (${skippedPartsEn.join(", ")})` : "";
      const hasSkipped = r.skippedPassives > 0 || r.skippedSkills > 0;
      showToast(
        t(
          `.build 불러오기 완료 (패시브 ${r.allocatedPassives}개 · 스킬 ${r.importedSkills}개 · 고유장비 ${r.equippedUniques}개${extraKo})`,
          `Imported .build (passives ${r.allocatedPassives}, skills ${r.importedSkills}, uniques ${r.equippedUniques})${extraEn}`,
        ),
        hasSkipped ? "info" : "ok",
      );
    }
    if (autoRecommend) {
      void handleStartRecommend({ mode: "single", direction: "balanced" }, next);
    }
  };

  // 세션 ID로 복구 (서버 404일 때만 로컬 백업 코드로 재임포트, 409 충돌/5xx/네트워크 오류는 즉시 사용자에게 표시)
  const restoreSessionById = async (
    sid: string,
    fallbackEntry: RecentBuildEntry | null,
    announceRestore: boolean,
    fromDirectUrl = false,
    acceptsResult?: () => boolean,
    pushHistory = false,
    preserveBannerError = false,
  ): Promise<void> => {
    try {
      const restored = await api.getSession(
        sid,
        fromDirectUrl ? { source: "share" } : undefined,
      );
      if (acceptsResult && !acceptsResult()) return;
      handleLoaded(
        restored,
        false,
        fallbackEntry?.tab ?? "tree",
        fallbackEntry?.code,
        undefined,
        { pushHistory, preserveBannerError },
      );
      if (announceRestore) {
        showToast(t("이전 작업 세션을 복구했습니다", "Restored previous session"), "ok");
      }
      return;
    } catch (err) {
      if (acceptsResult && !acceptsResult()) return;
      const isNotFound = err instanceof ApiError && err.status === 404;
      if (isNotFound && fallbackEntry?.code) {
        const reimported = await api.importBuild({
          code: fallbackEntry.code,
          game: fallbackEntry.game,
          name: fallbackEntry.name,
        });
        if (acceptsResult && !acceptsResult()) return;
        handleLoaded(
          reimported,
          false,
          fallbackEntry.tab ?? "tree",
          fallbackEntry.code,
          sid,
          { pushHistory, preserveBannerError },
        );
        showToast(
          t("로컬 백업에서 빌드를 복구했습니다", "Restored build from local backup"),
          "ok",
        );
        return;
      }
      throw err;
    }
  };

  // 초기 진입(F5 새로고침 또는 #pob= 공유 링크) 및 런타임 해시 변경 시 빌드 자동 복구
  const bootImportShareCode = async (code: string, isInitialMount: boolean) => {
    if (isInitialMount) {
      setRestoringKind("share");
    } else {
      setBusy(true);
    }
    setBannerError(null);
    try {
      const next = await api.importBuild({ code, game: "auto" }, { source: "share" });
      handleLoaded(next, false, "tree", code);
      showToast(t("공유 링크에서 빌드를 불러왔습니다", "Loaded build from share link"), "ok");
    } catch (err) {
      const isTransient =
        !(err instanceof ApiError) ||
        err.status === 429 ||
        err.status === 502 ||
        err.status === 503 ||
        err.status === 504 ||
        err.status >= 500;
      // 429/5xx·네트워크 일시 장애 때는 #pob= 해시를 지우지 않고 재시도 경로를 유지한다.
      if (!activeSessionIdRef.current && !isTransient) {
        syncSessionAddress(null);
      }
      setBannerError(formatApiError(err, isKo), {
        cause: err,
        retry: isTransient
          ? {
              label: t("공유 링크 다시 불러오기", "Retry share link"),
              run: () => void bootImportShareCode(code, false),
            }
          : null,
      });
    } finally {
      if (isInitialMount) {
        setRestoringKind(null);
      } else {
        setBusy(false);
      }
    }
  };

  useEffect(() => {
    let cancelled = false;
    const isSubRoute =
      isDbPath(window.location.pathname) ||
      isGuidesPath(window.location.pathname) ||
      isDownloadPath(window.location.pathname) ||
      isWarPath(window.location.pathname) ||
      isCraftPath(window.location.pathname);
    const initialShareCode = !isSubRoute && parseShareCodeFromLocation();
    const initialSid = !isSubRoute ? parseSessionIdFromLocation() : null;
    const wantsGuideDrawer =
      !isSubRoute && new URLSearchParams(window.location.search).get("guide") === "edit";

    if (initialShareCode) {
      void bootImportShareCode(initialShareCode, true);
    } else if (initialSid) {
      const cached = findRecentBuild(initialSid);
      setRestoringKind("session");
      void restoreSessionById(
        initialSid,
        cached,
        true,
        true,
        () => !cancelled && parseSessionIdFromLocation() === initialSid,
        false,
        true,
      )
        .then(() => {
          // 가이드 작성 드로어에서 로그인하고 돌아온 경우 드로어를 바로 다시 연다
          if (!cancelled && wantsGuideDrawer) {
            handleToggleGuideDrawer(true);
          }
        })
        .catch((err) => {
          if (cancelled) return;
          // 404 등 복구 불가 시 홈 경로로 정리하되, 409/5xx 등 실제 오류 원인은 그대로 노출
          if (err instanceof ApiError && err.status === 404) {
            syncSessionAddress(null);
          }
          setBannerError(
            err instanceof ApiError
              ? formatApiError(err, isKo)
              : err instanceof Error
                ? err.message
                : t("이전 세션을 복구하지 못했습니다.", "Failed to restore previous session."),
          );
        })
        .finally(() => {
          if (!cancelled) setRestoringKind(null);
        });
    }

    const onHashChange = () => {
      const isSubRoute =
        isDbPath(window.location.pathname) || isGuidesPath(window.location.pathname);
      const nextCode = !isSubRoute && parseShareCodeFromLocation();
      if (nextCode) {
        void bootImportShareCode(nextCode, false);
      }
    };
    window.addEventListener("hashchange", onHashChange);
    return () => {
      cancelled = true;
      window.removeEventListener("hashchange", onHashChange);
    };
    // 최초 마운트 시 1회만 부트 복구 실행
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 공유된 원본 빌드를 처음 수정할 때 백엔드 /fork 응답에 맞춰 UI 세션과 URL을 복사본으로 즉시 전환한다
  useEffect(() => {
    setSessionForkListener((sourceSid, forked, applied, editFailed) => {
      if (
        activeSessionIdRef.current !== sourceSid &&
        activeSessionIdRef.current !== forked.sessionId
      ) {
        return;
      }
      adoptForkedSession(sourceSid, forked.sessionId);
      const finalState = applied ?? forked;
      applyServerState(finalState);
      setIsSharedSession(false);
      setSessionScope(getSessionScope(finalState.sessionId));
      if (getSessionScope(finalState.sessionId) === "account") {
        void refreshAccountBuilds();
      }
      if (
        !isDbPath(window.location.pathname) &&
        !isGuidesPath(window.location.pathname) &&
        !isDownloadPath(window.location.pathname) &&
        !isWarPath(window.location.pathname) &&
        !isCraftPath(window.location.pathname)
      ) {
        syncSessionAddress(finalState.sessionId);
      }
      setRecentBuilds(
        upsertRecentBuild(
          {
            sessionId: finalState.sessionId,
            game: finalState.game,
            name: finalState.summary.name,
            className: finalState.summary.className,
            ascendancy: finalState.summary.ascendClassName,
            level: finalState.summary.level,
            tab: activeTab,
            updatedAt: Date.now(),
          },
          sourceSid,
        ),
      );
      if (editFailed) {
        showToast(
          t(
            "공유 빌드를 내 복사본으로 복제했으나, 방금 수정은 적용되지 않았습니다.",
            "Copied shared build into your own session, but the edit was not applied.",
          ),
          "info",
        );
      } else {
        showToast(
          t(
            "공유된 빌드를 나만의 복사본으로 복제해 수정했습니다 (원본 보호)",
            "Copied shared build into your own session (original stays untouched)",
          ),
          "ok",
        );
      }
    });
    return () => setSessionForkListener(null);
    // 최신 state·콜백을 ref/클로저로 참조하며 리스너는 한 번만 등록
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [adoptForkedSession]);

  // 세션·탭 변경 시 URL(`/b/{sid}`)과 최근 빌드 메타데이터 즉시 동기화
  useEffect(() => {
    if (!state) return;
    if (
      !isDbPath(window.location.pathname) &&
      !isGuidesPath(window.location.pathname) &&
      !isDownloadPath(window.location.pathname) &&
      !isWarPath(window.location.pathname) &&
      !isCraftPath(window.location.pathname)
    ) {
      syncSessionAddress(state.sessionId);
    }
    setRecentBuilds(
      upsertRecentBuild({
        sessionId: state.sessionId,
        game: state.game,
        name: state.summary.name,
        className: state.summary.className,
        ascendancy: state.summary.ascendClassName,
        level: state.summary.level,
        tab: activeTab,
        updatedAt: Date.now(),
      }),
    );
  }, [
    state?.sessionId,
    state?.game,
    state?.summary.name,
    state?.summary.className,
    state?.summary.ascendClassName,
    state?.summary.level,
    activeTab,
  ]);

  // 빌드 변경 시 디바운스 백그라운드 export로 로컬 백업 공유코드를 최신화 (서버 404 복구 안전망)
  // effect cleanup flag + 단조 증가 시퀀스로 이전 revision의 늦은 export 응답이 최신 백업을 덮어쓰지 못하게 차단
  const backupSyncKey = state
    ? `${state.sessionId}:${state.history?.revision ?? "na"}:${state.tree.allocatedIds.length}:${state.summary.name}:${state.summary.level}:${state.summary.ascendClassName}`
    : "";
  useEffect(() => {
    if (!state || !backupSyncKey || lastBackedUpKeyRef.current === backupSyncKey) return;
    let cancelled = false;
    const backupSeq = ++backupSeqRef.current;
    const targetSid = state.sessionId;
    const snapshotMeta = {
      game: state.game,
      name: state.summary.name,
      className: state.summary.className,
      ascendancy: state.summary.ascendClassName,
      level: state.summary.level,
    };
    const timer = window.setTimeout(() => {
      if (cancelled) return;
      void api
        .exportSession(targetSid)
        .then((exp) => {
          if (
            cancelled ||
            backupSeqRef.current !== backupSeq ||
            activeSessionIdRef.current !== targetSid
          ) {
            return;
          }
          lastBackedUpKeyRef.current = backupSyncKey;
          setRecentBuilds(
            upsertRecentBuild({
              sessionId: targetSid,
              ...snapshotMeta,
              code: exp.code,
              updatedAt: Date.now(),
            }),
          );
        })
        .catch(() => {});
    }, 650);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [backupSyncKey]);

  const handleResumeRecent = async (entry: RecentBuildEntry) => {
    preloadWorkspaceTree();
    await restoreSessionById(entry.sessionId, entry, false);
  };

  const handleRemoveRecent = (sessionId: string) => {
    setRecentBuilds(removeRecentBuild(sessionId));
  };

  const handleManualFork = async () => {
    if (!state || busy || forkingBuild) return;
    const sourceSid = state.sessionId;
    setForkingBuild(true);
    setBannerError(null);
    try {
      const forked = await api.forkSession(sourceSid);
      if (activeSessionIdRef.current !== sourceSid) return;
      handleLoaded(forked, false, activeTab, undefined, sourceSid);
      showToast(
        t(
          "내 빌드로 복제되었습니다. 이제 자유롭게 수정할 수 있습니다.",
          "Copied into your own build. You can now edit freely.",
        ),
        "ok",
      );
    } catch (err) {
      if (activeSessionIdRef.current === sourceSid) {
        setBannerError(formatApiError(err, isKo));
      }
    } finally {
      setForkingBuild(false);
    }
  };

  const handleUndo = async () => {
    if (
      !state ||
      isSharedSession ||
      busy ||
      historyInFlightRef.current ||
      (!state.history?.canUndo && treeSyncStatus.pendingCount === 0)
    ) {
      return;
    }
    const targetSid = state.sessionId;
    historyInFlightRef.current = true;
    configReqSeqRef.current += 1;
    setBusy(true);
    setBannerError(null);
    try {
      if (!(await flushPendingTreeOps())) return;
      const cur = latestStateRef.current;
      if (!cur || cur.sessionId !== targetSid || !cur.history?.canUndo) return;
      const expectedRev = cur.history.revision;
      const actionLabel = formatHistoryAction(cur.history.undoAction, isKo);
      const next = await api.undoSession(targetSid, expectedRev);
      if (activeSessionIdRef.current !== targetSid) return;
      applyServerState(next);
      showToast(
        actionLabel
          ? t(`실행 취소: ${actionLabel}`, `Undone: ${actionLabel}`)
          : t("실행 취소됨", "Undone"),
      );
    } catch (err) {
      if (activeSessionIdRef.current === targetSid) {
        if (err instanceof ApiError && err.code === "history_empty") {
          showToast(t("더 이상 되돌릴 변경 기록이 없습니다", "Nothing to undo"));
        } else {
          setBannerError(formatApiError(err, isKo));
        }
      }
    } finally {
      historyInFlightRef.current = false;
      setBusy(false);
    }
  };

  const handleRedo = async () => {
    if (!state || isSharedSession || busy || historyInFlightRef.current || !state.history?.canRedo) return;
    const targetSid = state.sessionId;
    historyInFlightRef.current = true;
    configReqSeqRef.current += 1;
    setBusy(true);
    setBannerError(null);
    try {
      if (!(await flushPendingTreeOps())) return;
      const cur = latestStateRef.current;
      if (!cur || cur.sessionId !== targetSid || !cur.history?.canRedo) return;
      const expectedRev = cur.history.revision;
      const actionLabel = formatHistoryAction(cur.history.redoAction, isKo);
      const next = await api.redoSession(targetSid, expectedRev);
      if (activeSessionIdRef.current !== targetSid) return;
      applyServerState(next);
      showToast(
        actionLabel
          ? t(`다시 실행: ${actionLabel}`, `Redone: ${actionLabel}`)
          : t("다시 실행됨", "Redone"),
      );
    } catch (err) {
      if (activeSessionIdRef.current === targetSid) {
        if (err instanceof ApiError && err.code === "history_empty") {
          showToast(t("다시 실행할 변경 기록이 없습니다", "Nothing to redo"));
        } else {
          setBannerError(formatApiError(err, isKo));
        }
      }
    } finally {
      historyInFlightRef.current = false;
      setBusy(false);
    }
  };

  // 전역 Ctrl+Z / Ctrl+Y(및 Ctrl+Shift+Z) 단축키 (입력 필드 포커스·모달 열림 시 엄격히 비활성화, 한글 IME 포함)
  const undoRef = useRef(handleUndo);
  const redoRef = useRef(handleRedo);
  undoRef.current = handleUndo;
  redoRef.current = handleRedo;
  useEffect(() => {
    if (!state || subAppOpen || importModalMode || exportModal || editingName || feedbackModalKind || presetManagerScope) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      if (isEditableEventTarget(e.target)) return;
      const key = e.key.toLowerCase();
      const isZ = key === "z" || e.code === "KeyZ";
      const isY = key === "y" || e.code === "KeyY";
      if (isZ && !e.shiftKey) {
        if (isSharedSession || (!state.history?.canUndo && treeSyncStatus.pendingCount === 0)) return;
        e.preventDefault();
        void undoRef.current();
      } else if ((isY && !e.shiftKey) || (isZ && e.shiftKey)) {
        if (isSharedSession || !state.history?.canRedo) return;
        e.preventDefault();
        void redoRef.current();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [state, subAppOpen, treeSyncStatus.pendingCount, importModalMode, exportModal, editingName, feedbackModalKind, presetManagerScope]);

  const handleCopyShareLink = async () => {
    if (!state || busy) return;
    const targetSid = state.sessionId;
    const targetKey = backupSyncKey;
    const shareSeq = ++backupSeqRef.current;
    setBusy(true);
    setBannerError(null);
    try {
      if (!(await flushPendingTreeOps())) return;
      const cur = latestStateRef.current;
      if (!cur || cur.sessionId !== targetSid) return;
      const exp = await api.exportSession(targetSid);
      const shareUrl = buildShareUrl(exp.code);
      if (backupSeqRef.current === shareSeq && activeSessionIdRef.current === targetSid) {
        lastBackedUpKeyRef.current = targetKey;
        setRecentBuilds(
          upsertRecentBuild({
            sessionId: targetSid,
            game: cur.game,
            name: cur.summary.name,
            className: cur.summary.className,
            ascendancy: cur.summary.ascendClassName,
            level: cur.summary.level,
            code: exp.code,
            tab: activeTab,
            updatedAt: Date.now(),
          }),
        );
      }
      const copied = await copyTextToClipboard(shareUrl);
      if (copied) {
        setCopiedShareLink(true);
        if (shareCopyTimerRef.current !== null) window.clearTimeout(shareCopyTimerRef.current);
        shareCopyTimerRef.current = window.setTimeout(() => {
          setCopiedShareLink(false);
          shareCopyTimerRef.current = null;
        }, 2000);
        showToast(t("웹 공유 링크가 복사되었습니다", "Share link copied to clipboard"), "ok");
      } else {
        // 클립보드 권한 차단 시 내보내기 모달을 열어 직접 복사할 수 있게 안내
        setExportModal(exp);
        setCopiedExport(false);
        setCopiedExportLink(false);
        showToast(
          t("클립보드 자동 복사가 차단되어 내보내기 창을 열었습니다", "Clipboard blocked — opened export dialog"),
        );
      }
    } catch (err) {
      setBannerError(formatApiError(err, isKo));
    } finally {
      setBusy(false);
    }
  };

  const handleExport = async () => {
    if (!state) return;
    const targetSid = state.sessionId;
    setBusy(true);
    try {
      if (!(await flushPendingTreeOps())) return;
      if (activeSessionIdRef.current !== targetSid) return;
      setExportModal(await api.exportSession(targetSid));
      setCopiedExport(false);
      setCopiedExportLink(false);
    } catch (err) {
      setBannerError(formatApiError(err, isKo));
    } finally {
      setBusy(false);
    }
  };

  const handleExportPoE2Build = async () => {
    if (!state || state.game !== "poe2" || exportingBuildFile) return;
    const targetSid = state.sessionId;
    setExportingBuildFile(true);
    try {
      if (!(await flushPendingTreeOps())) return;
      if (activeSessionIdRef.current !== targetSid) return;
      const expBuild = await api.exportPoE2Build(targetSid, lang);
      const blob = new Blob([expBuild.json], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = expBuild.filename;
      a.click();
      URL.revokeObjectURL(url);
      const warnSuffix =
        expBuild.warnings && expBuild.warnings.length > 0
          ? ` — ${expBuild.warnings.map((w) => w.message).join(" / ")}`
          : "";
      showToast(
        t(
          `${expBuild.filename} 다운로드 완료 (Documents\\My Games\\Path of Exile 2\\BuildPlanner\\ 폴더에 넣으면 인게임에서 열립니다)${warnSuffix}`,
          `Downloaded ${expBuild.filename} — drop into Documents/My Games/Path of Exile 2/BuildPlanner/ for the in-game planner${warnSuffix}`,
        ),
        "ok",
      );
    } catch (err) {
      setBannerError(formatApiError(err, isKo));
    } finally {
      setExportingBuildFile(false);
    }
  };

  const handleChangeCharacter = async (
    patch: {
      name?: string;
      className?: string;
      ascendancy?: string;
      bloodline?: string;
      level?: number;
      activeWeaponSet?: WeaponSetNumber;
    },
    thenAllocateNodeId?: number,
  ) => {
    if (!state) return;
    const targetSid = state.sessionId;
    configReqSeqRef.current += 1;
    setBusy(true);
    setBannerError(null);
    try {
      if (!(await flushPendingTreeOps())) return;
      if (activeSessionIdRef.current !== targetSid) return;
      // 타 전직 노드 원클릭 전환+할당도 서버 단일 트랜잭션(allocateNodeId)으로 처리해 1회 Undo 원자성 보장
      const next = await api.patchCharacter(targetSid, {
        ...patch,
        ...(thenAllocateNodeId !== undefined ? { allocateNodeId: thenAllocateNodeId } : {}),
      });
      if (activeSessionIdRef.current === targetSid || activeSessionIdRef.current === next.sessionId) {
        applyServerState(next);
      }
    } catch (err) {
      if (activeSessionIdRef.current === targetSid) {
        setBannerError(formatApiError(err, isKo));
      }
    } finally {
      setBusy(false);
    }
  };

  const reportEditError = async (sourceSid: string, err: unknown) => {
    // 복사 직후에는 렌더링보다 먼저 최신 상태의 세션 ID가 바뀐다.
    const targetSid = resolveActiveSessionId(sourceSid);
    if (latestStateRef.current?.sessionId !== targetSid) return;
    let detail = formatApiError(err, isKo);
    if (err instanceof ApiError && err.status === 409 && (err.code === "stale_revision" || err.code === "history_conflict")) {
      // 순번이 달라진 그룹에 편집을 재시도하지 않고 최신 상태를 보여준다.
      try {
        const fresh = await api.getSession(targetSid);
        if (latestStateRef.current?.sessionId !== targetSid) return;
        applyServerState(fresh);
        detail = t("다른 변경이 먼저 저장됐습니다. 최신 목록을 확인하고 다시 시도해 주세요.",
          "Another change was saved first. Review the updated list and try again.");
      } catch (refreshError) {
        detail += " " + t("최신 목록을 불러오지 못했습니다.", "The list could not be refreshed.") + " " + formatApiError(refreshError, isKo);
      }
    }
    if (latestStateRef.current?.sessionId === targetSid) setBannerError(detail);
  };

  const runSkillChange = async (request: (sid: string, revision: number) => Promise<BuildState>) => {
    if (!state || busy) return;
    const targetSid = state.sessionId;
    // 트리 저장으로 부여 그룹의 순번이 바뀔 수 있으므로 클릭한 화면의 리비전을 유지한다.
    const revision = state.history?.revision;
    configReqSeqRef.current += 1;
    setBusy(true);
    setBannerError(null);
    try {
      if (!(await flushPendingTreeOps()) || activeSessionIdRef.current !== targetSid) return;
      const current = latestStateRef.current;
      if (current?.sessionId !== targetSid || revision === undefined || current.history?.revision !== revision) {
        setBannerError(t("빌드가 변경되었습니다. 스킬 목록을 다시 확인해 주세요.",
          "The build changed. Review the updated skills before editing."));
        return;
      }
      const next = await request(targetSid, revision);
      if (activeSessionIdRef.current === targetSid || activeSessionIdRef.current === next.sessionId) {
        applyServerState(next);
      }
    } catch (err) {
      await reportEditError(targetSid, err);
    } finally {
      setBusy(false);
    }
  };

  // 트리 변경을 먼저 저장한 뒤 서버가 확인한 최종 리비전에서 프리셋을 편집한다.
  const runPresetChange = async (
    request: (sid: string, revision?: number) => Promise<BuildState>,
    message: (next: BuildState) => string,
  ): Promise<boolean> => {
    if (!state || busy || presetRequestPending.current) return false;
    const targetSid = state.sessionId;
    presetRequestPending.current = true;
    configReqSeqRef.current += 1;
    setBusy(true);
    setBannerError(null);
    setAppToast(null);
    try {
      if (!(await flushPendingTreeOps())) return false;
      const current = latestStateRef.current;
      if (!current || current.sessionId !== targetSid) return false;
      const next = await request(targetSid, current.history?.revision);
      if (activeSessionIdRef.current !== targetSid && activeSessionIdRef.current !== next.sessionId) {
        return false;
      }
      setDiffVariant(null);
      setSinOverlay(null);
      setSinHighlight(null);
      applyServerState(next);
      showToast(message(next), "ok");
      return true;
    } catch (err) {
      await reportEditError(targetSid, err);
      return false;
    } finally {
      presetRequestPending.current = false;
      setBusy(false);
    }
  };

  const handleSelectPreset = (body: SelectPresetRequest) => runPresetChange(
    (sid) => api.selectPreset(sid, body),
    ({ presets }) => {
      const label = body.loadout ? presets?.activeLoadout || body.loadout
        : body.treeSpecId != null ? presets?.treeSpecs.find((s) => s.id === body.treeSpecId)?.title
        : body.skillSetId != null ? presets?.skillSets.find((s) => s.id === body.skillSetId)?.title
        : body.itemSetId != null ? presets?.itemSets.find((s) => s.id === body.itemSetId)?.title
        : presets?.configSets.find((s) => s.id === body.configSetId)?.title;
      return label ? t(`‘${label}’로 전환했습니다.`, `Switched to “${label}”.`) : t("전환했습니다.", "Selection updated.");
    },
  );

  const handleManagePreset = (body: ManagePresetRequest) => runPresetChange(
    (sid, expectedRevision) => api.managePreset(sid, { ...body, expectedRevision }),
    () => {
      switch (body.action) {
        case "create": return t(`‘${body.name}’ 항목을 추가했습니다.`, `Added “${body.name}”.`);
        case "duplicate": return t(`‘${body.name}’ 복사본을 추가했습니다.`, `Added a copy named “${body.name}”.`);
        case "rename": return t(`‘${body.name}’ 이름으로 저장했습니다.`, `Saved the name “${body.name}”.`);
        case "delete": return t("삭제했습니다.", "Entry deleted.");
      }
    },
  );

  const handleChangeAllocMode = (mode: WeaponSetAllocMode) => {
    setAllocMode(mode);
    // PoE2에서 무기 세트 I/II/III 브러시를 선택하면 계산 기준 무기 세트도 함께 동기화하여 스탯 변화를 즉시 표시
    const wsCount = state?.summary.weaponSetCount ?? state?.tree.weaponSetCount ?? 2;
    const curActiveWs = state?.summary.activeWeaponSet ?? state?.tree.activeWeaponSet ?? 1;
    if (
      state?.game === "poe2" &&
      (mode === 1 || mode === 2 || (mode === 3 && wsCount === 3)) &&
      curActiveWs !== mode
    ) {
      void handleChangeCharacter({ activeWeaponSet: mode });
    }
  };

  const handleUpdateConfig = async (
    body: ConfigUpdateRequest,
  ): Promise<BuildState | null> => {
    if (!state) return null;
    const targetSid = state.sessionId;
    const reqSeq = ++configReqSeqRef.current;
    const { silentError, ...payload } = body;
    setBusy(true);
    if (!silentError) setBannerError(null);
    try {
      if (!(await flushPendingTreeOps())) return null;
      if (activeSessionIdRef.current !== targetSid || configReqSeqRef.current !== reqSeq) {
        return null;
      }
      const next = await api.updateConfig(targetSid, payload);
      // 세션 전환이나 후속 스펙/설정 요청 이후 늦게 도착한 응답은 폐기
      if (
        (activeSessionIdRef.current !== targetSid && activeSessionIdRef.current !== next.sessionId) ||
        configReqSeqRef.current !== reqSeq
      ) {
        return null;
      }
      applyServerState(next);
      return next;
    } catch (err) {
      if (activeSessionIdRef.current === targetSid && configReqSeqRef.current === reqSeq) {
        if (!silentError) {
          setBannerError(formatApiError(err, isKo));
        }
      }
      if (silentError) throw err;
      return null;
    } finally {
      if (configReqSeqRef.current === reqSeq) {
        setBusy(false);
      }
    }
  };

  const handleCommitBuildName = () => {
    setEditingName(false);
    const trimmed = nameDraft.trim();
    if (!state || !trimmed || trimmed === state.summary.name) return;
    void handleChangeCharacter({ name: trimmed });
  };

  // 모바일 오버레이 시트(스탯 요약 · 더보기 메뉴) 닫기 공통 처리
  const closeMobileSheets = () => {
    setMobileStatsOpen(false);
    setMobileMenuOpen(false);
  };

  const openPresetManager = (scope: PresetScope) => {
    closeMobileSheets();
    setBannerError(null);
    setAppToast(null);
    setPresetManagerScope(scope);
  };

  const selectWorkspaceTab = (tab: TabId) => {
    if (tab !== "tree") {
      void flushPendingTreeOps();
    }
    setActiveTab(tab);
    closeMobileSheets();
  };

  const handleGoHome = () => {
    resetTreeSync();
    sseRef.current?.close();
    configReqSeqRef.current += 1;
    syncSessionAddress(null);
    latestStateRef.current = null;
    setState(null);
    setPresetManagerScope(null);
    setRecJob(null);
    setRecError(null);
    setDiffVariant(null);
    setSinHighlight(null);
    setSinOverlay(null);
    setAllocMode(0);
    setAdvisorOpen(false);
    setGuideDrawerOpen(false);
    setSinOpen(false);
    setEditingGuideId(null);
    setPickNodeMode(false);
    setEditingName(false);
    setIsSharedSession(false);
    setSessionScope(null);
    setVariantOrigin(null);
    closeMobileSheets();
    setBannerError(null);
    setRecentBuilds(loadRecentBuilds());
  };

  // Esc 키로 모바일 스탯 시트 / 더보기 메뉴 닫기
  useEffect(() => {
    if (!mobileStatsOpen && !mobileMenuOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        closeMobileSheets();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileStatsOpen, mobileMenuOpen]);

  const handleChangeSinPresence = (mode: SinPresenceMode) => {
    setSinPresence(mode);
    try {
      window.localStorage.setItem(SIN_PRESENCE_STORAGE_KEY, mode);
    } catch {
      // 무시
    }
    if (mode === "hidden") {
      setSinOverlay(null);
    }
  };

  // 상단 전용 씬 버튼: 가이드 드로어와 동일하게 우측 오버레이 단일 슬롯을 전환한다.
  const handleToggleSinPanel = (forceOpen?: boolean) => {
    if (!state) return;
    const nextOpen = forceOpen !== undefined ? forceOpen : !sinOpen;
    if (nextOpen) {
      closeMobileSheets();
      setGuideDrawerOpen(false);
      setPickNodeMode(false);
      setAdvisorOpen(false);
      if (typeof window !== "undefined" && window.innerWidth < 1560) {
        setSidebarCollapsed(true);
      }
      void preloadChunk(loadSinAdvisorWidget);
    }
    setSinOpen(nextOpen);
  };

  // 보조 단축키 Alt+S (입력창·IME·모달 개방 중에는 차단)
  useEffect(() => {
    if (!state || subAppOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (!e.altKey || e.ctrlKey || e.metaKey || e.repeat || e.isComposing) return;
      if (e.key.toLowerCase() !== "s") return;
      if (
        importModalMode ||
        exportModal ||
        editingName ||
        feedbackModalKind ||
        presetManagerScope ||
        myBuildsOpen
      ) {
        return;
      }
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      e.preventDefault();
      setSinOpen((prev) => {
        const next = !prev;
        if (next) {
          closeMobileSheets();
          setGuideDrawerOpen(false);
          setPickNodeMode(false);
          setAdvisorOpen(false);
          if (typeof window !== "undefined" && window.innerWidth < 1560) {
            setSidebarCollapsed(true);
          }
          void preloadChunk(loadSinAdvisorWidget);
        }
        return next;
      });
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    state,
    subAppOpen,
    importModalMode,
    exportModal,
    editingName,
    feedbackModalKind,
    presetManagerScope,
    myBuildsOpen,
  ]);

  const handleAdvisorButtonClick = () => {
    if (!state) return;
    closeMobileSheets();
    setSinOpen(false);
    if (activeTab !== "tree") {
      setActiveTab("tree");
      setGuideDrawerOpen(false);
      setPickNodeMode(false);
      setAdvisorOpen(true);
      if (!recJob) {
        void handleStartRecommend({ mode: "single", direction: "balanced" });
      }
      return;
    }
    if (advisorOpen) {
      setAdvisorOpen(false);
      return;
    }
    setGuideDrawerOpen(false);
    setPickNodeMode(false);
    setAdvisorOpen(true);
    if (!recJob) {
      void handleStartRecommend({ mode: "single", direction: "balanced" });
    }
  };

  const handleToggleGuideDrawer = (forceOpen?: boolean, targetGuideId?: string | null) => {
    const nextOpen = forceOpen !== undefined ? forceOpen : !guideDrawerOpen;
    if (nextOpen) {
      closeMobileSheets();
      setAdvisorOpen(false);
      setSinOpen(false);
      if (typeof window !== "undefined" && window.innerWidth < 1560) {
        setSidebarCollapsed(true);
      }
      if (targetGuideId !== undefined) {
        setEditingGuideId(targetGuideId);
      }
      if (auth?.user) {
        void refreshMyGuides();
      }
    } else {
      setPickNodeMode(false);
    }
    setGuideDrawerOpen(nextOpen);
  };

  const handleOpenVariant = async (variant: VariantResult) => {
    if (!recJob) return;
    const sourceSid = state?.sessionId ?? null;
    const sourceName = state?.summary.name ?? "Build";
    const tag =
      recJob.result?.mode === "single" && recJob.result?.direction
        ? recJob.result.direction.toUpperCase()
        : variant.id.toUpperCase();
    // 클릭 제스처 안에서 동기적으로 새 탭을 먼저 열어 브라우저 팝업 차단을 방지
    let popup: Window | null = null;
    try {
      popup = window.open("", "_blank");
      if (popup && popup.document) {
        const loadingText = t(
          "추천 빌드를 새 탭에서 여는 중...",
          "Opening recommended build in a new tab...",
        );
        popup.document.title = `${BRAND_NAME} — ${loadingText}`;
        popup.document.body.style.cssText =
          "margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#0e0d12;color:#e6d3a7;font-family:system-ui,-apple-system,sans-serif;font-size:14px;";
        popup.document.body.textContent = loadingText;
      }
    } catch {
      popup = null;
    }
    setBusy(true);
    setBannerError(null);
    try {
      const next = await api.openVariant(
        recJob.jobId,
        variant.id,
        `${sourceName} [${tag}]`,
      );
      if (sourceSid) {
        saveVariantOrigin(next.sessionId, {
          sessionId: sourceSid,
          name: sourceName,
          tag,
          createdAt: Date.now(),
        });
      }
      setRecentBuilds(
        upsertRecentBuild({
          sessionId: next.sessionId,
          game: next.game,
          name: next.summary.name,
          className: next.summary.className,
          ascendancy: next.summary.ascendClassName,
          level: next.summary.level,
          code: variant.code,
          tab: "tree",
          updatedAt: Date.now(),
        }),
      );
      if (popup && !popup.closed) {
        popup.location.replace(`/b/${encodeURIComponent(next.sessionId)}`);
        try {
          popup.opener = null;
        } catch {
          // 일부 브라우저 환경의 opener 초기화 제한은 무시
        }
        popup.focus();
        showToast(
          t(
            "추천안을 새 탭에서 열었습니다. 현재 탭의 원본 빌드는 그대로 유지됩니다.",
            "Opened recommendation in a new tab. Your original build stays intact here.",
          ),
          "ok",
        );
      } else {
        handleLoaded(next, false, "tree", variant.code, undefined, { pushHistory: true });
        showToast(
          t(
            "팝업이 차단되어 현재 탭에서 열었습니다. 상단 버튼이나 뒤로가기로 원본 빌드로 돌아갈 수 있습니다.",
            "Popup blocked — opened in this tab. Use the top bar or browser Back to return to the original build.",
          ),
          "info",
        );
      }
    } catch (err) {
      if (popup && !popup.closed) {
        try {
          popup.close();
        } catch {
          // 안전 무시
        }
      }
      setBannerError(formatApiError(err, isKo));
    } finally {
      setBusy(false);
    }
  };

  const handleOpenAccountBuild = async (entry: AccountBuildEntry) => {
    preloadWorkspaceTree();
    setMyBuildsOpen(false);
    setBusy(true);
    setBannerError(null);
    try {
      await restoreSessionById(
        entry.sessionId,
        findRecentBuild(entry.sessionId),
        false,
        false,
        undefined,
        true,
      );
      if (subAppOpen) {
        setAddress(`/b/${encodeURIComponent(entry.sessionId)}`);
      }
    } catch (err) {
      setBannerError(formatApiError(err, isKo));
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteAccountBuild = async (sid: string) => {
    await api.deleteSession(sid);
    setAccountBuilds((prev) => prev.filter((item) => item.sessionId !== sid));
    setRecentBuilds(removeRecentBuild(sid));
    setAuth((prev) =>
      prev ? { ...prev, buildCount: Math.max(0, prev.buildCount - 1) } : prev,
    );
    if (activeSessionIdRef.current === sid) {
      handleGoHome();
    }
    showToast(t("내 계정에서 빌드를 삭제했습니다", "Deleted build from your account"), "ok");
  };

  // 다건 선택 삭제: 순차 삭제로 SQLite 잠금 경합을 피하고 성공·실패 건을 한 번에 반영한다.
  const handleDeleteAccountBuilds = async (
    sids: string[],
    onProgress?: (done: number, total: number) => void,
  ): Promise<BulkDeleteResult> => {
    const deletedIds: string[] = [];
    const failedIds: string[] = [];
    let firstError: string | null = null;
    for (let i = 0; i < sids.length; i += 1) {
      const sid = sids[i];
      try {
        await api.deleteSession(sid);
        deletedIds.push(sid);
      } catch (err) {
        failedIds.push(sid);
        if (!firstError) firstError = formatApiError(err, isKo);
      }
      onProgress?.(i + 1, sids.length);
    }
    if (deletedIds.length > 0) {
      const deletedSet = new Set(deletedIds);
      setAccountBuilds((prev) => prev.filter((item) => !deletedSet.has(item.sessionId)));
      let nextRecent: RecentBuildEntry[] = [];
      for (const sid of deletedIds) {
        nextRecent = removeRecentBuild(sid);
      }
      setRecentBuilds(nextRecent);
      setAuth((prev) =>
        prev ? { ...prev, buildCount: Math.max(0, prev.buildCount - deletedIds.length) } : prev,
      );
      if (activeSessionIdRef.current && deletedSet.has(activeSessionIdRef.current)) {
        handleGoHome();
      }
    }
    if (failedIds.length === 0 && deletedIds.length > 0) {
      showToast(
        t(
          `${deletedIds.length}개의 빌드를 삭제했습니다`,
          `Deleted ${deletedIds.length} build(s)`,
        ),
        "ok",
      );
    } else if (deletedIds.length > 0 && failedIds.length > 0) {
      showToast(
        t(
          `${deletedIds.length}개 삭제 완료, ${failedIds.length}개 삭제 실패`,
          `Deleted ${deletedIds.length}, failed ${failedIds.length}`,
        ),
        "info",
      );
    }
    return { deletedIds, failedIds, errorMessage: firstError };
  };

  const handleClaimCurrentBuild = async () => {
    if (!state || !auth?.user || claimingBuild || busy) return;
    setClaimingBuild(true);
    setBannerError(null);
    try {
      await api.claimSession(state.sessionId);
      setSessionScope("account");
      setIsSharedSession(false);
      await refreshAccountBuilds();
      showToast(
        t("이 빌드를 내 Google 계정에 저장했습니다", "Saved this build to your Google account"),
        "ok",
      );
    } catch (err) {
      setBannerError(formatApiError(err, isKo));
    } finally {
      setClaimingBuild(false);
    }
  };

  const handleUpdateNickname = async (name: string) => {
    const res = await api.updateAuthProfile(name);
    setAuth((prev) => (prev ? { ...prev, user: res.user } : prev));
    showToast(t("닉네임을 변경했습니다", "Nickname updated"), "ok");
  };

  const handleUploadAvatar = async (file: Blob | File, filename?: string) => {
    const res = await api.uploadAuthAvatar(file, filename);
    setAuth((prev) => (prev ? { ...prev, user: res.user } : prev));
    showToast(t("프로필 이미지를 변경했습니다", "Profile picture updated"), "ok");
  };

  const handleResetAvatar = async () => {
    const res = await api.resetAuthAvatar();
    setAuth((prev) => (prev ? { ...prev, user: res.user } : prev));
    showToast(
      t("기본 프로필 이미지로 복원했습니다", "Restored default profile picture"),
      "ok",
    );
  };

  const handleLogout = async () => {
    await api.authLogout();
    clearSessionAccessCache();
    setAuth((prev) => (prev ? { ...prev, user: null, buildCount: 0 } : prev));
    setAccountBuilds([]);
    setMyGuides([]);
    setMyBuildsOpen(false);
    if (state && sessionScope === "account") {
      setIsSharedSession(true);
      setSessionScope("shared");
    }
    showToast(t("로그아웃했습니다", "Signed out"), "info");
  };

  const handleReturnToOriginal = async () => {
    if (!variantOrigin || busy) return;
    setBusy(true);
    setBannerError(null);
    try {
      await restoreSessionById(
        variantOrigin.sessionId,
        findRecentBuild(variantOrigin.sessionId),
        false,
        false,
        undefined,
        true,
      );
      showToast(t("원본 빌드로 돌아왔습니다", "Returned to original build"), "ok");
    } catch (err) {
      setBannerError(formatApiError(err, isKo));
    } finally {
      setBusy(false);
    }
  };

  // 씬(Sin) 어드바이저 카드에서 [트리에서 보기] 클릭 시 패시브 트리로 이동 및 노드 비콘 강조
  const handleFocusSinTreeNodes = (nodeIds: number[]) => {
    if (nodeIds.length === 0) return;
    setActiveTab("tree");
    setSinHighlight({ ids: nodeIds, seq: Date.now() });
  };

  const navigateDb = (path: string, replace = false) => {
    const cleanPath = path.split("?")[0] ?? "";
    if (cleanPath === "/overlay/pair" || cleanPath.startsWith("/overlay/pair/")) {
      closeMobileSheets();
      closeKeywordPopups();
      onOpenOverlayPair();
      return;
    }
    const onSubRoute =
      isDbPath(location.pathname) ||
      isGuidesPath(location.pathname) ||
      isDownloadPath(location.pathname) ||
      isWarPath(location.pathname) ||
      isCraftPath(location.pathname);
    const returnSid = latestStateRef.current?.sessionId ?? (onSubRoute ? history.state?.dbReturnSid : null);
    if (replace) history.replaceState({ dbReturnSid: returnSid }, "", path);
    else history.pushState({ dbReturnSid: returnSid }, "", path);
    closeMobileSheets();
    closeKeywordPopups();
    setRestoringKind(null);
    setAddress(path);
  };
  const navigateDbRef = useRef(navigateDb);
  navigateDbRef.current = navigateDb;

  // 데스크톱 앱(Tauri main 창)에서 전달하는 인게임 아이템 크래프팅 handoff 수신 (콜드·웜 스타트 모두 대응)
  useEffect(() => {
    const acceptHandoff = (payload: DesktopCraftHandoffPayload | null) => {
      if (!payload) return;
      setPendingCraftHandoff(payload);
      const target = craftPath({ game: payload.game });
      const pathname = window.location.pathname;
      const currentLocation = pathname + window.location.search;
      const params = new URLSearchParams(window.location.search);
      const needsRouteSync =
        !isCraftPath(pathname) ||
        params.has("slot") ||
        params.has("base") ||
        currentLocation !== target;
      if (needsRouteSync) {
        navigateDbRef.current(target, isCraftPath(pathname));
      }
    };

    // 1) 콜드 스타트 대응: 리액트 마운트 전에 도착한 전역 버퍼를 1회성으로 소비한다.
    acceptHandoff(consumePendingDesktopCraftHandoff());

    // 2) 웜 스타트 대응: 커스텀 이벤트 수신 시 전역 버퍼도 즉시 삭제해 중복 소비를 차단한다.
    const onDesktopCraftHandoff = (ev: Event) => {
      const detail = (ev as CustomEvent<unknown>).detail;
      const buffered = consumePendingDesktopCraftHandoff();
      acceptHandoff(parseDesktopCraftHandoff(detail) ?? buffered);
    };

    window.addEventListener(POB_DESKTOP_CRAFT_HANDOFF_EVENT, onDesktopCraftHandoff);
    return () =>
      window.removeEventListener(POB_DESKTOP_CRAFT_HANDOFF_EVENT, onDesktopCraftHandoff);
  }, []);
  const changeLocation = () => {
    const path = location.pathname + location.search;
    setAddress(path);
    closeKeywordPopups();
    if (
      isDbPath(location.pathname) ||
      isGuidesPath(location.pathname) ||
      isDownloadPath(location.pathname) ||
      isWarPath(location.pathname) ||
      isCraftPath(location.pathname) ||
      isAdminLocation() ||
      isOverlayPairLocation()
    ) {
      return;
    }
    const sid = parseSessionIdFromLocation();
    if (sid && sid !== latestStateRef.current?.sessionId) {
      setRestoringKind("session");
      const stillHere = () => parseSessionIdFromLocation() === sid;
      void restoreSessionById(sid, findRecentBuild(sid), false, false, stillHere).catch((err: unknown) => {
        if (!stillHere()) return;
        const isNotFound = err instanceof ApiError && err.status === 404;
        if (isNotFound) {
          // 사라진 세션 URL과 이전 빌드가 혼재하지 않도록 현재 활성 세션(또는 홈) URL로 맞춘다.
          const currentSid = latestStateRef.current?.sessionId ?? null;
          syncSessionAddress(currentSid);
        }
        setBannerError(formatApiError(err, isKo), {
          cause: err,
          retry: isNotFound
            ? null
            : {
                label: t("다시 불러오기", "Retry"),
                run: () => changeLocation(),
              },
        });
      }).finally(() => { if (stillHere()) setRestoringKind(null); });
    } else if (!sid && location.pathname === "/" && latestStateRef.current && !location.hash) {
      handleGoHome();
    }
  };
  const handleOpenForkedGuideSession = (sessionId: string, editGuideId?: string) => {
    preloadWorkspaceTree();
    setBusy(true);
    setBannerError(null);
    void restoreSessionById(sessionId, null, false, false, undefined, true)
      .then(() => {
        setAddress(`/b/${encodeURIComponent(sessionId)}`);
        if (editGuideId) {
          handleToggleGuideDrawer(true, editGuideId);
        }
      })
      .catch((err) => {
        setBannerError(formatApiError(err, isKo));
      })
      .finally(() => {
        setBusy(false);
      });
  };
  const handleEditMyGuide = async (guide: MyGuideSummary) => {
    setMyBuildsOpen(false);
    if (guide.sourceSessionId) {
      if (state && state.sessionId === guide.sourceSessionId) {
        if (subAppOpen) exitDb();
        handleToggleGuideDrawer(true, guide.guideId);
        return;
      }
      setBusy(true);
      setBannerError(null);
      try {
        await restoreSessionById(guide.sourceSessionId, null, false, false, undefined, true);
        setAddress(`/b/${encodeURIComponent(guide.sourceSessionId)}`);
        handleToggleGuideDrawer(true, guide.guideId);
        return;
      } catch (err) {
        // 429/503·네트워크 일시 장애를 삼키고 다른 빌드로 편집기를 열면 오캡처 위험이 있으므로 즉시 중단·재시도 안내
        const isNotFound = err instanceof ApiError && err.status === 404;
        if (!isNotFound) {
          setBannerError(formatApiError(err, isKo), {
            cause: err,
            retry: {
              label: t("가이드 원본 다시 불러오기", "Retry loading guide build"),
              run: () => void handleEditMyGuide(guide),
            },
          });
          return;
        }
        // 원본 세션이 만료된 경우 다른 빌드로 임의 연결하지 않고 공략 상세 페이지에서 명시적으로 복제·편집하게 안내한다.
        showToast(
          t(
            "원본 빌드 세션이 만료되어 공략 상세로 이동했습니다. 공략에서 복제해 이어서 편집할 수 있습니다.",
            "Original build session expired. Opened guide page so you can fork and continue editing safely.",
          ),
          "info",
        );
        navigateDb(guideDetailPath(guide.guideId));
        return;
      } finally {
        setBusy(false);
      }
    }
    navigateDb(guideDetailPath(guide.guideId));
  };
  const handleDeleteMyGuide = async (guideId: string) => {
    await guideApi.remove(guideId);
    setMyGuides((prev) => prev.filter((item) => item.guideId !== guideId));
    if (editingGuideId === guideId) {
      setEditingGuideId(null);
    }
    showToast(t("가이드를 삭제했습니다", "Deleted guide"), "ok");
  };

  const handleDeleteMyGuides = async (
    guideIds: string[],
    onProgress?: (done: number, total: number) => void,
  ): Promise<BulkDeleteResult> => {
    const deletedIds: string[] = [];
    const failedIds: string[] = [];
    let firstError: string | null = null;
    for (let i = 0; i < guideIds.length; i += 1) {
      const gid = guideIds[i];
      try {
        await guideApi.remove(gid);
        deletedIds.push(gid);
      } catch (err) {
        failedIds.push(gid);
        if (!firstError) firstError = formatApiError(err, isKo);
      }
      onProgress?.(i + 1, guideIds.length);
    }
    if (deletedIds.length > 0) {
      const deletedSet = new Set(deletedIds);
      setMyGuides((prev) => prev.filter((item) => !deletedSet.has(item.guideId)));
      if (editingGuideId && deletedSet.has(editingGuideId)) {
        setEditingGuideId(null);
      }
    }
    if (failedIds.length === 0 && deletedIds.length > 0) {
      showToast(
        t(
          `${deletedIds.length}개의 가이드를 삭제했습니다`,
          `Deleted ${deletedIds.length} guide(s)`,
        ),
        "ok",
      );
    } else if (deletedIds.length > 0 && failedIds.length > 0) {
      showToast(
        t(
          `${deletedIds.length}개 삭제 완료, ${failedIds.length}개 삭제 실패`,
          `Deleted ${deletedIds.length}, failed ${failedIds.length}`,
        ),
        "info",
      );
    }
    return { deletedIds, failedIds, errorMessage: firstError };
  };
  const locationHandler = useRef(changeLocation);
  locationHandler.current = changeLocation;
  useEffect(() => {
    const pop = () => locationHandler.current();
    window.addEventListener("popstate", pop);
    return () => window.removeEventListener("popstate", pop);
  }, []);
  const exitDb = () => {
    const sid = latestStateRef.current?.sessionId ?? history.state?.dbReturnSid;
    history.pushState(null, "", sid ? "/b/" + encodeURIComponent(sid) : "/");
    changeLocation();
  };
  const prepareDbBuild = async (revision?: number) => {
    const sid = state?.sessionId;
    const source = location.pathname + location.search;
    if (!sid || busy || !(await flushPendingTreeOps())) throw new Error(t("빌드 편집을 먼저 완료해 주세요.", "Finish the pending build edit first."));
    const current = latestStateRef.current;
    if (!current || current.sessionId !== sid || !isDbPath(location.pathname) || source !== location.pathname + location.search ||
        (revision !== undefined && current.history?.revision !== revision)) {
      throw new Error(t("빌드가 변경되었습니다. 다시 확인해 주세요.", "The build changed. Check your selection again."));
    }
    return current;
  };

  // 씬(Sin) 어드바이저 추천 카드 원클릭 적용 (노드 할당/회수 · 젬 교체 · 성유 · 전투 설정 · 캐릭터 · 탭 이동)
  const handleApplySinRecommendation = async (
    payload: SinApplyPayload,
    expectedRevision?: number,
  ): Promise<BuildState | null> => {
    if (!state) return null;
    if (payload.type === "open_tab") {
      selectWorkspaceTab(payload.tab);
      return state;
    }
    const targetSid = state.sessionId;
    setBusy(true);
    setBannerError(null);
    try {
      // 대기 중인 트리 편집 동기화가 실패하면 성공으로 오인하지 않고 명시적으로 예외를 발생시킨다.
      if (!(await flushPendingTreeOps())) {
        throw new Error(
          t(
            "대기 중인 패시브 트리 변경을 먼저 동기화하지 못했습니다. 잠시 후 다시 시도하세요.",
            "Could not sync pending passive tree edits. Please try again shortly.",
          ),
        );
      }
      if (activeSessionIdRef.current !== targetSid) return null;
      let next: BuildState;
      switch (payload.type) {
        case "allocate_node":
          next = await api.allocateNode(
            targetSid,
            payload.nodeId,
            expectedRevision !== undefined ? { expectedRevision } : undefined,
          );
          if (activeSessionIdRef.current === targetSid || activeSessionIdRef.current === next.sessionId) {
            setSinHighlight({ ids: [payload.nodeId], seq: Date.now() });
          }
          break;
        case "deallocate_node":
          next = await api.deallocateNode(
            targetSid,
            payload.nodeId,
            expectedRevision !== undefined ? { expectedRevision } : undefined,
          );
          break;
        case "patch_gem":
          next = await api.patchSkillGem(targetSid, {
            group: payload.group,
            index: payload.index,
            name: payload.name,
            ...(payload.support !== undefined ? { support: payload.support } : {}),
            ...(expectedRevision !== undefined ? { expectedRevision } : {}),
          });
          break;
        case "equip_anoint":
          next = await api.equipItem(targetSid, {
            slot: payload.slot || "Amulet",
            anoint: payload.anoint,
            ...(expectedRevision !== undefined ? { expectedRevision } : {}),
          });
          break;
        case "patch_config":
          next = await api.updateConfig(targetSid, {
            values: payload.values,
            ...(expectedRevision !== undefined ? { expectedRevision } : {}),
          });
          break;
        case "patch_character":
          next = await api.patchCharacter(targetSid, {
            ...(payload.className !== undefined ? { className: payload.className } : {}),
            ...(payload.ascendancy !== undefined ? { ascendancy: payload.ascendancy } : {}),
            ...(payload.bloodline !== undefined ? { bloodline: payload.bloodline } : {}),
            ...(payload.level !== undefined ? { level: payload.level } : {}),
            ...(payload.activeWeaponSet !== undefined
              ? { activeWeaponSet: payload.activeWeaponSet }
              : {}),
            ...(expectedRevision !== undefined ? { expectedRevision } : {}),
          });
          break;
      }
      if (activeSessionIdRef.current === targetSid || activeSessionIdRef.current === next.sessionId) {
        applyServerState(next);
        return next;
      }
      return null;
    } catch (err) {
      if (activeSessionIdRef.current === targetSid) {
        setBannerError(formatApiError(err, isKo), { cause: err });
      }
      throw err;
    } finally {
      setBusy(false);
    }
  };

  const activeCatalogue = state ? catalogues[state.game] ?? null : null;
  const stats = state?.stats ?? {};
  const errorCount =
    state?.validation.findings.filter((f) => f.weight === "error").length ?? 0;
  const cautionCount =
    state?.validation.findings.filter((f) => f.weight === "caution").length ?? 0;
  // PoE 2 퀘스트 보상은 패시브 트리 중앙 링에서 관리하므로 전투 설정 탭 변경 배지에서 제외한다.
  const configOverrideCount = Object.keys(state?.config.changed ?? {}).filter(
    (k) => !(state?.game === "poe2" && k.startsWith("quest")),
  ).length;
  const recRunning = recJob?.status === "running" || recJob?.status === "queued";
  const recReady = recJob?.status === "finished" && Boolean(recJob.result);

  const primaryDpsVal =
    Number(stats.FullDPS ?? 0) > 0 ? stats.FullDPS : stats.CombinedDPS;
  const primaryDpsLabel = Number(stats.FullDPS ?? 0) > 0 ? "Full DPS" : "Combined DPS";
  const unmodelledEntries = useMemo(() => {
    const map = state?.validation.unmodelled ?? {};
    const out: Array<{ source: string; line: string }> = [];
    for (const [source, lines] of Object.entries(map)) {
      for (const line of lines ?? []) {
        out.push({ source, line });
      }
    }
    return out;
  }, [state?.validation.unmodelled]);
  const unmodelledLineCount =
    state?.summary.measurability?.unmodelledLineCount ?? unmodelledEntries.length;
  const measurabilityStatus =
    state?.summary.measurability?.status ??
    (unmodelledLineCount > 0 ? "unmodelled_lines" : "modelled");
  const primaryDpsDisplay =
    unmodelledLineCount > 0 && Number(primaryDpsVal ?? 0) > 0
      ? `≥ ${fmtStat(primaryDpsVal)}`
      : fmtStat(primaryDpsVal);

  const fireRes = Number(stats.FireResist ?? 0);
  const coldRes = Number(stats.ColdResist ?? 0);
  const lightRes = Number(stats.LightningResist ?? 0);
  const chaosRes = Number(stats.ChaosResist ?? 0);
  const eleMaxHit = Math.min(
    Number(stats.FireMaximumHitTaken ?? 0),
    Number(stats.ColdMaximumHitTaken ?? 0),
    Number(stats.LightningMaximumHitTaken ?? 0),
  );

  const strVal = Number(stats.Str ?? 0);
  const dexVal = Number(stats.Dex ?? 0);
  const intVal = Number(stats.Int ?? 0);
  const reqStr = Number(stats.ReqStr ?? 0);
  const reqDex = Number(stats.ReqDex ?? 0);
  const reqInt = Number(stats.ReqInt ?? 0);

  const activeSiteGame: GameId = (() => {
    if (dbOpen) {
      const m = /^\/db\/(poe1|poe2)(?:\/|$)/.exec(address.split("?")[0]);
      if (m) return m[1] as GameId;
    }
    if (guidesOpen) {
      const g = guideRoute?.params.get("game");
      if (g === "poe1" || g === "poe2") return g;
    }
    return state?.game ?? "poe2";
  })();

  return (
    <div className="app-shell">
      {/* 전 페이지 고정 최상단 글로벌 헤더 (44px) — 홈 · 워크스페이스 · 가이드 · DB 이동 시 언마운트 없이 동일 골조 유지 */}
      <SiteHeader
        activeSection={
          dbOpen ? "db" : guidesOpen ? "guides" : craftOpen ? "craft" : warOpen ? "war" : downloadOpen ? "download" : "home"
        }
        activeGame={activeSiteGame}
        gamesAvailable={gamesAvailable}
        hasReturn={Boolean(state || history.state?.dbReturnSid)}
        auth={auth}
        accountBuildCount={accountBuilds.length}
        onGoHome={() => {
          if (subAppOpen) {
            history.pushState(null, "", "/");
            setAddress("/");
          }
          handleGoHome();
        }}
        onGoPlanner={() => {
          if (subAppOpen) exitDb();
        }}
        onNavigate={navigateDb}
        onOpenMyBuilds={() => {
          setMyBuildsOpen(true);
          void refreshAccountBuilds();
          void refreshMyGuides();
        }}
        onOpenFeedback={(kind) => setFeedbackModalKind(kind ?? "bug")}
      />
      {/* 워크스페이스 전용 컨텍스트 서브바 (38px) — 빌드 메타·프리셋 · 중앙 5대 PoB 탭 · 빌드 도구 */}
      {state && !subAppOpen && (
        <div className="topbar-unified is-subbar" role="toolbar" aria-label={t("워크스페이스 툴바", "Workspace toolbar")}>
          <div className="topbar-left">
            <GameBadge game={state.game} />
            {editingName ? (
              <input
                className="topbar-name-input"
                value={nameDraft}
                autoFocus
                maxLength={64}
                onChange={(e) => setNameDraft(e.target.value)}
                onBlur={handleCommitBuildName}
                onKeyDown={(e) => {
                  if (e.key === "Enter") handleCommitBuildName();
                  if (e.key === "Escape") setEditingName(false);
                }}
              />
            ) : (
              <button
                type="button"
                className="topbar-build-name"
                title={tKey("ws.renameBuild", "Click to rename build")}
                onClick={() => {
                  setNameDraft(state.summary.name);
                  setEditingName(true);
                }}
              >
                <span>{state.summary.name}</span>
                <Pencil size={11} className="topbar-name-pencil" />
              </button>
            )}
            <PresetControls scope="loadout" placement="topbar" presets={state.presets} busy={busy}
              onSelect={handleSelectPreset} onManage={openPresetManager} />
          </div>

          <nav className="topbar-nav" aria-label={tKey("ws.tabsAria", "Workspace Tabs")}>
            <button
              type="button"
              className={`nav-tab ${activeTab === "tree" ? "active" : ""}`}
              onClick={() => selectWorkspaceTab("tree")}
              onMouseEnter={() => preloadWorkspaceTab("tree")}
              onFocus={() => preloadWorkspaceTab("tree")}
            >
              <PoePassiveTreeIcon size={15} />
              <span>{tKey("ws.tab.tree", "Tree")}</span>
              {diffVariant && <span className="nav-dot dot-good" title={`Diff: ${diffVariant.id}`} />}
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === "skills" ? "active" : ""}`}
              onClick={() => selectWorkspaceTab("skills")}
              onMouseEnter={() => preloadWorkspaceTab("skills")}
              onFocus={() => preloadWorkspaceTab("skills")}
            >
              <PoeSkillGemIcon size={15} />
              <span>{tKey("ws.tab.skills", "Skills")}</span>
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === "items" ? "active" : ""}`}
              onClick={() => selectWorkspaceTab("items")}
              onMouseEnter={() => preloadWorkspaceTab("items")}
              onFocus={() => preloadWorkspaceTab("items")}
            >
              <PoeGearShieldIcon size={15} />
              <span>{tKey("ws.tab.items", "Items")}</span>
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === "config" ? "active" : ""}`}
              onClick={() => selectWorkspaceTab("config")}
              onMouseEnter={() => preloadWorkspaceTab("config")}
              onFocus={() => preloadWorkspaceTab("config")}
            >
              <PoeCombatSwordsIcon size={15} />
              <span>{tKey("ws.tab.config", "Config")}</span>
              {configOverrideCount > 0 && (
                <span className="nav-count">{configOverrideCount}</span>
              )}
            </button>
            <button
              type="button"
              className={`nav-tab ${activeTab === "calcs" ? "active" : ""}`}
              onClick={() => selectWorkspaceTab("calcs")}
              onMouseEnter={() => preloadWorkspaceTab("calcs")}
              onFocus={() => preloadWorkspaceTab("calcs")}
            >
              <PoeCalcsScaleIcon size={15} />
              <span>{tKey("ws.tab.calcs", "Calcs")}</span>
              {errorCount > 0 ? (
                <span className="nav-dot dot-error" />
              ) : cautionCount > 0 ? (
                <span className="nav-dot dot-warn" />
              ) : null}
            </button>
          </nav>

          <div className="topbar-right">
            <button
              type="button"
              className={`btn btn-sm topbar-desktop-only topbar-sin-btn ${sinOpen ? "btn-gold-active" : ""} ${sinPresence === "hidden" && !sinOpen ? "is-quiet" : ""}`}
              aria-pressed={sinOpen}
              aria-label={tKey("ws.sinToggleAria", "Toggle Sin Copilot")}
              onClick={() => handleToggleSinPanel()}
              title={
                sinPresence === "hidden"
                  ? t("씬 (Sin) 일시 열기 · 현재 숨김 모드 (Alt+S)", "Open Sin temporarily · Hidden mode (Alt+S)")
                  : t("씬 (Sin) 빌드 근거 코파일럿 열기/닫기 (Alt+S)", "Toggle Sin Build Copilot (Alt+S)")
              }
            >
              <img
                src={sinPortraitSmUrl}
                alt=""
                className="topbar-sin-avatar"
                width={16}
                height={16}
                draggable={false}
              />
              <span>{sinOpen ? tKey("ws.sinHide", "Hide Sin") : tKey("ws.sin", "Sin")}</span>
              {sinPresence !== "hidden" && errorCount > 0 && !sinOpen && (
                <span className="nav-dot dot-error" />
              )}
            </button>
            <button
              type="button"
              className={`btn btn-sm topbar-desktop-only topbar-guide-btn ${guideDrawerOpen ? "btn-gold-active" : ""}`}
              onClick={() => handleToggleGuideDrawer()}
              title={t(
                "우측에 가이드 작성 패널을 열어 현재 빌드와 프리셋으로 가이드를 작성합니다",
                "Toggle right-docked guide authoring drawer",
              )}
            >
              <ScrollText size={14} />
              <span>
                {guideDrawerOpen
                  ? tKey("ws.hideGuide", "Hide Guide")
                  : tKey("ws.writeGuide", "Write Guide")}
              </span>
            </button>
            <button
              type="button"
              className={`btn btn-sm topbar-advisor-btn ${advisorOpen && activeTab === "tree" ? "btn-gold-active" : "btn-gold"}`}
              onClick={handleAdvisorButtonClick}
              title={t(
                "실제 PoB 엔진으로 핵심 1안과 방향성 추천 열기/닫기",
                "Open/toggle PoB-measured upgrade advisor drawer",
              )}
            >
              {recRunning ? (
                <Loader2 size={14} className="spin" />
              ) : (
                <PoeAtlasOracleIcon size={15} />
              )}
              <span>
                {recJob?.status === "queued" && recJob.queuePosition && recJob.queuePosition > 0
                  ? tKey("ws.queuePosition", "Queue #{pos}...", { pos: recJob.queuePosition })
                  : recRunning
                    ? tKey("ws.analyzing", "Analyzing...")
                    : advisorOpen && activeTab === "tree"
                      ? tKey("ws.hideAdvisor", "Hide Advisor")
                      : recReady
                        ? tKey("ws.viewAdvisor", "View Advisor")
                        : tKey("ws.adviseBuild", "Advise Build")}
              </span>
              {recReady && !advisorOpen && <span className="nav-dot dot-good" />}
            </button>

            <span className="topbar-sep topbar-desktop-only" aria-hidden="true" />

            {(() => {
              const canUndo =
                !isSharedSession &&
                (Boolean(state.history?.canUndo) || treeSyncStatus.pendingCount > 0) &&
                !busy;
              const canRedo = !isSharedSession && Boolean(state.history?.canRedo) && !busy;
              const undoLabel = formatHistoryAction(state.history?.undoAction, isKo);
              const redoLabel = formatHistoryAction(state.history?.redoAction, isKo);
              return (
                <div
                  className="topbar-icon-group topbar-desktop-only"
                  role="group"
                  aria-label={tKey("ws.editHistoryAria", "Edit History")}
                >
                  <button
                    type="button"
                    className="topbar-icon-btn"
                    disabled={!canUndo}
                    onClick={() => void handleUndo()}
                    aria-label={tKey("ws.undo", "Undo")}
                    title={
                      undoLabel
                        ? `${tKey("ws.undo", "Undo")}: ${undoLabel} (Ctrl+Z)`
                        : `${tKey("ws.undo", "Undo")} (Ctrl+Z)`
                    }
                  >
                    <PoeUndoRuneIcon size={15} />
                  </button>
                  <button
                    type="button"
                    className="topbar-icon-btn"
                    disabled={!canRedo}
                    onClick={() => void handleRedo()}
                    aria-label={tKey("ws.redo", "Redo")}
                    title={
                      redoLabel
                        ? `${tKey("ws.redo", "Redo")}: ${redoLabel} (Ctrl+Y)`
                        : `${tKey("ws.redo", "Redo")} (Ctrl+Y)`
                    }
                  >
                    <PoeRedoRuneIcon size={15} />
                  </button>
                </div>
              );
            })()}

            <div className="topbar-icon-group topbar-util-group">
              <button
                type="button"
                className={`topbar-icon-btn topbar-mobile-keep ${copiedShareLink ? "is-copied" : ""}`}
                onClick={() => void handleCopyShareLink()}
                disabled={busy}
                aria-label={tKey("ws.copyShareLink", "Copy Web Share Link")}
                title={
                  copiedShareLink
                    ? tKey("ws.shareLinkCopied", "Share link copied")
                    : `${tKey("ws.copyShareLink", "Copy Web Share Link")} (#pob=...)`
                }
              >
                {copiedShareLink ? <Check size={14} /> : <PoeWaystoneLinkIcon size={15} />}
              </button>
              <button
                type="button"
                className="topbar-icon-btn topbar-desktop-only"
                onClick={() => setImportModalMode("code")}
                title={tKey("ws.importCodeXml", "Import PoB Code / XML")}
              >
                <PoeScrollImportIcon size={15} />
              </button>
              <button
                type="button"
                className="topbar-icon-btn topbar-desktop-only"
                onClick={() => void handleExport()}
                disabled={busy}
                title={tKey("ws.exportCodeXml", "Export Code / XML")}
              >
                <PoeScrollExportIcon size={15} />
              </button>
              {(isKo || (lang === "ja" && state.game === "poe2")) && (
                <button
                  type="button"
                  className="topbar-icon-btn topbar-desktop-only"
                  disabled={Boolean(loadingGame[state.game])}
                  onClick={() =>
                    void ensurePack(state.game, true, lang === "ja" && state.game === "poe2" ? "ja" : "ko")
                  }
                  title={
                    packs[state.game]?.sources?.length
                      ? `${tKey("ws.syncDictTitle", "Sync official localization dictionary")} (${packs[state.game]!.sources.join(", ")})`
                      : tKey("ws.syncDictTitle", "Sync official localization dictionary")
                  }
                >
                  <PoeSyncRuneIcon
                    size={15}
                    className={loadingGame[state.game] ? "spin" : undefined}
                  />
                </button>
              )}
            </div>
            <button
              type="button"
              className={`topbar-icon-btn topbar-mobile-more ${mobileMenuOpen ? "is-active" : ""}`}
              aria-label={tKey("ws.openMoreMenu", "Open more menu")}
              aria-expanded={mobileMenuOpen}
              onClick={() => {
                setMobileStatsOpen(false);
                setNameDraft(state.summary.name);
                setMobileMenuOpen((v) => !v);
              }}
            >
              {mobileMenuOpen ? <X size={16} /> : <MoreHorizontal size={16} />}
            </button>
          </div>
        </div>
      )}

      {/* 모바일 전용 실시간 캐릭터 요약 스트립 (탭 시 풀폭 스탯 시트 펼침) */}
      {state && !subAppOpen && (
        <button
          type="button"
          className={`mobile-stats-strip ${mobileStatsOpen ? "is-open" : ""}`}
          aria-expanded={mobileStatsOpen}
          onClick={() => {
            setMobileMenuOpen(false);
            setMobileStatsOpen((v) => !v);
          }}
        >
          <span className="mobile-stats-ident">
            <span className="sheet-level">Lv.{state.summary.level}</span>
            <span className="mobile-stats-class">
              {state.summary.ascendClassName && state.summary.ascendClassName !== "None"
                ? translateClass(state.game, state.summary.ascendClassName).text
                : translateClass(state.game, state.summary.className).text}
            </span>
          </span>
          <span className="mobile-stats-metrics">
            <span className="mobile-stat-chip">
              <span className="k">DPS</span>
              <strong className="v gold">{primaryDpsDisplay}</strong>
            </span>
            <span className="mobile-stat-chip">
              <span className="k">EHP</span>
              <strong className="v good">{fmtStat(stats.TotalEHP)}</strong>
            </span>
            <span
              className={`mobile-stat-health ${errorCount > 0 ? "is-err" : cautionCount > 0 ? "is-warn" : "is-ok"}`}
            >
              {errorCount > 0 ? (
                <>
                  <ShieldAlert size={11} />
                  <span>{errorCount}</span>
                </>
              ) : cautionCount > 0 ? (
                <>
                  <ShieldAlert size={11} />
                  <span>{cautionCount}</span>
                </>
              ) : (
                <ShieldCheck size={11} />
              )}
            </span>
          </span>
          <span className="mobile-stats-chevron" aria-hidden="true">
            {mobileStatsOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
          </span>
        </button>
      )}

      {state?.presets && !subAppOpen && (
        <div className="mobile-preset-strip">
          <PresetControls scope="loadout" placement="strip" presets={state.presets} busy={busy}
            onSelect={handleSelectPreset} onManage={openPresetManager} />
        </div>
      )}

      {state && !subAppOpen && isSharedSession && (
        <div className="workspace-shared-strip" role="status">
          <span>
            {auth?.user
              ? tKey(
                  "ws.sharedBannerAccount",
                  "Viewing a shared build. Any edit automatically saves a copy to your account without changing the original.",
                )
              : tKey(
                  "ws.sharedBannerGuest",
                  "Viewing a shared build. Any edit creates your own copy and leaves the original untouched.",
                )}
          </span>
          <button
            type="button"
            className="btn btn-sm btn-gold"
            disabled={busy || forkingBuild}
            onClick={() => void handleManualFork()}
          >
            {forkingBuild ? <Loader2 size={12} className="spin" /> : null}
            <span>
              {auth?.user
                ? tKey("ws.forkToAccount", "Fork to My Account")
                : tKey("ws.forkMyCopy", "Fork My Copy")}
            </span>
          </button>
        </div>
      )}

      {state && !subAppOpen && !isSharedSession && auth?.user && sessionScope === "guest" && (
        <div className="workspace-claim-strip" role="status">
          <span>
            {tKey(
              "ws.claimBanner",
              "This build is stored only in this browser. Save it to your account to keep editing from any device.",
            )}
          </span>
          <button
            type="button"
            className="btn btn-sm btn-gold"
            disabled={busy || claimingBuild}
            onClick={() => void handleClaimCurrentBuild()}
          >
            {claimingBuild ? <Loader2 size={12} className="spin" /> : <Cloud size={12} />}
            <span>{tKey("ws.claimToAccount", "Save to My Account")}</span>
          </button>
        </div>
      )}

      {state &&
        !subAppOpen &&
        !isSharedSession &&
        variantOrigin &&
        variantOrigin.sessionId !== state.sessionId && (
          <div className="workspace-origin-strip" role="status">
            <span>
              {t(
                `원본 빌드 '${variantOrigin.name}'에서 생성된 추천안입니다.`,
                `Recommended variant opened from '${variantOrigin.name}'.`,
              )}
            </span>
            <div className="workspace-origin-actions">
              <button
                type="button"
                className="btn btn-sm btn-gold"
                disabled={busy}
                onClick={() => void handleReturnToOriginal()}
              >
                <ArrowLeft size={12} />
                <span>{t("원본 빌드로 돌아가기", "Return to Original")}</span>
              </button>
              <button
                type="button"
                className="workspace-error-close"
                aria-label={t("안내 닫기", "Dismiss notice")}
                onClick={() => {
                  clearVariantOrigin(state.sessionId);
                  setVariantOrigin(null);
                }}
              >
                ×
              </button>
            </div>
          </div>
        )}

      {bannerError && (
        <div className="workspace-error-strip" role="alert">
          <span>{bannerError}</span>
          <div className="workspace-error-actions">
            {bannerRetryAction && (
              <button
                type="button"
                className="workspace-error-report"
                onClick={bannerRetryAction.run}
              >
                {bannerRetryAction.label}
              </button>
            )}
            <button
              type="button"
              className="workspace-error-report"
              onClick={() => setFeedbackModalKind("bug")}
            >
              {tKey("ws.reportIssue", "Report issue")}
            </button>
            <button
              type="button"
              className="workspace-error-close"
              onClick={() => setBannerError(null)}
            >
              ×
            </button>
          </div>
        </div>
      )}

      {appToast && (
        <div className={`app-toast tone-${appToast.tone ?? "info"}`} role="status" aria-live="polite">
          {appToast.tone === "ok" && <Check size={13} />}
          <span>{appToast.text}</span>
        </div>
      )}

      {dbOpen && <SectionErrorBoundary name="db" resetKey={address}><Suspense fallback={<PobLoadMask variant="fullscreen" label={tKey("ws.openingDb", "Opening DB…")} />}>
        <DbWorkspace address={address} defaultGame={state?.game ?? "poe2"} navigate={navigateDb}
          onExit={exitDb} hasReturn={Boolean(state || history.state?.dbReturnSid)} bridge={{
            state, prepare: prepareDbBuild,
            apply: (next) => {
              if (activeSessionIdRef.current === next.sessionId) { configReqSeqRef.current++; applyServerState(next); }
            },
            created: (next, foreground) => {
              if (foreground && !latestStateRef.current && isDbPath(location.pathname)) {
                handleLoaded(next);
                history.replaceState({ dbReturnSid: next.sessionId }, "", location.href);
              } else {
                setRecentBuilds(upsertRecentBuild({ sessionId: next.sessionId, game: next.game, name: next.summary.name,
                  className: next.summary.className, ascendancy: next.summary.ascendClassName, level: next.summary.level,
                  tab: "tree", updatedAt: Date.now() }));
                showToast(t("DB에서 생성한 빌드를 최근 빌드에 저장했습니다.", "Saved the new build to recent builds."), "ok");
              }
            },
            focusPassive: (id) => { exitDb(); handleFocusSinTreeNodes([id]); },
            editSlot: (slot) => { exitDb(); setActiveTab("items"); setPendingItemSlot(slot ?? null); },
          }} />
      </Suspense></SectionErrorBoundary>}
      {guidesOpen && guideRoute && (
        <SectionErrorBoundary name="guides" resetKey={address}>
          <Suspense fallback={<PobLoadMask variant="fullscreen" label={tKey("ws.openingGuides", "Opening guides…")} />}>
            {guideRoute.kind === "list" ? (
              <GuideDirectoryPage
                params={guideRoute.params}
                defaultGame={state?.game ?? "poe2"}
                auth={auth}
                accountBuildCount={accountBuilds.length}
                hasReturn={Boolean(state || history.state?.dbReturnSid)}
                onNavigate={navigateDb}
                onExit={exitDb}
                onOpenMyBuilds={() => {
                  setMyBuildsOpen(true);
                  void refreshAccountBuilds();
                  void refreshMyGuides();
                }}
                onStartWriteFromCurrentBuild={
                  state
                    ? () => {
                        exitDb();
                        handleToggleGuideDrawer(true);
                      }
                    : undefined
                }
              />
            ) : !guideRoute.invalid && guideRoute.guideId ? (
              <GuideReaderPage
                guideId={guideRoute.guideId}
                onWorkspaceView={engagement.showWorkspace}
                params={guideRoute.params}
                auth={auth}
                accountBuildCount={accountBuilds.length}
                onNavigate={navigateDb}
                onGoHome={() => {
                  history.pushState(null, "", "/");
                  setAddress("/");
                  handleGoHome();
                }}
                onOpenMyBuilds={() => {
                  setMyBuildsOpen(true);
                  void refreshAccountBuilds();
                  void refreshMyGuides();
                }}
                onOpenForkedSession={handleOpenForkedGuideSession}
                onEditGuide={(gid) => {
                  const matched = myGuides.find((g) => g.guideId === gid);
                  if (matched) {
                    void handleEditMyGuide(matched);
                  } else if (state) {
                    exitDb();
                    handleToggleGuideDrawer(true, gid);
                  } else {
                    setEditingGuideId(gid);
                    setGuideDrawerOpen(true);
                    exitDb();
                  }
                }}
              />
            ) : (
              <div className="gd-dir-shell" style={{ paddingTop: 40 }}>
                <div className="gd-empty-box">
                  <h2>{t("존재하지 않는 가이드 주소입니다.", "Unknown guide address.")}</h2>
                  <button type="button" className="gd-btn-primary" onClick={() => navigateDb("/guides", true)}>
                    {t("가이드 목록으로", "Browse Guides")}
                  </button>
                </div>
              </div>
            )}
          </Suspense>
        </SectionErrorBoundary>
      )}
      {downloadOpen && (
        <SectionErrorBoundary name="download">
          <Suspense
            fallback={
              <PobLoadMask
                variant="fullscreen"
                label={tKey("ws.openingDownload", "Opening Windows app download…")}
              />
            }
          >
            <DesktopDownloadPage
              onGoHome={() => {
                history.pushState(null, "", "/");
                setAddress("/");
                handleGoHome();
              }}
              onNavigate={navigateDb}
              onOpenFeedback={(kind) => setFeedbackModalKind(kind ?? "bug")}
            />
          </Suspense>
        </SectionErrorBoundary>
      )}
      {warOpen && (
        <SectionErrorBoundary name="war">
          <Suspense
            fallback={
              <PobLoadMask variant="fullscreen" label={tKey("ws.openingWar", "Opening War Atlas…")} />
            }
          >
            <WarAtlasPage onNavigate={navigateDb} />
          </Suspense>
        </SectionErrorBoundary>
      )}
      {craftOpen && (
        <SectionErrorBoundary name="craft" resetKey={address}>
          <Suspense
            fallback={
              <PobLoadMask
                variant="fullscreen"
                label={t("인게임 크래프팅 시뮬레이터를 여는 중…", "Opening Crafting Simulator…")}
              />
            }
          >
            <CraftSimulatorPage
              address={address}
              activeBuild={state}
              onNavigate={navigateDb}
              desktopHandoff={pendingCraftHandoff}
              onConsumeDesktopHandoff={(id) =>
                setPendingCraftHandoff((prev) => (prev?.id === id ? null : prev))
              }
              onReturnToBuild={
                state
                  ? () => {
                      exitDb();
                      setActiveTab("items");
                    }
                  : undefined
              }
              onEquipToBuild={
                state
                  ? async (slot, raw, expectedRevision) => {
                      const next = await api.equipItem(state.sessionId, {
                        slot,
                        raw,
                        ...(expectedRevision !== undefined ? { expectedRevision } : {}),
                      });
                      configReqSeqRef.current += 1;
                      applyServerState(next);
                      showToast(
                        t("제작한 장비를 현재 빌드에 장착했습니다.", "Equipped crafted item to current build."),
                        "ok",
                      );
                    }
                  : undefined
              }
            />
          </Suspense>
        </SectionErrorBoundary>
      )}
      {!state ? (
        subAppOpen ? null : restoringKind ? (
          <PobLoadMask
            variant="fullscreen"
            label={
              restoringKind === "share"
                ? t("공유 링크에서 빌드를 불러오는 중…", "Loading build from share link…")
                : t("이전 작업 세션을 복구하는 중…", "Restoring previous session…")
            }
            detail={t(
              "실제 PoB 엔진으로 패시브 · 장비 · 전투 수치를 복원하고 있습니다.",
              "Rehydrating passives, gear, and combat stats in the native PoB engine.",
            )}
          />
        ) : (
          <div
            style={{ display: "contents" }}
            onPointerDownCapture={(e) => {
              if (isHeroWorkspaceTrigger(e.target)) preloadWorkspaceTree();
            }}
            onInputCapture={(e) => {
              if (isHeroWorkspaceTrigger(e.target)) preloadWorkspaceTree();
            }}
          >
            <HeroIndex
              onOpenDb={navigateDb}
              onOpenGuides={navigateDb}
              onOpenDownload={navigateDb}
              gamesAvailable={gamesAvailable}
              poe1Classes={catalogues.poe1?.classes.classes}
              poe2Classes={catalogues.poe2?.classes.classes}
              pobVersions={pobVersions}
              serverCapacity={serverCapacity}
              recentBuilds={recentBuilds}
              auth={auth}
              accountBuilds={accountBuilds}
              onOpenMyBuilds={() => {
                setMyBuildsOpen(true);
                void refreshAccountBuilds();
                void refreshMyGuides();
              }}
              onOpenAccountBuild={handleOpenAccountBuild}
              onLoaded={handleLoaded}
              onResumeRecent={handleResumeRecent}
              onRemoveRecent={handleRemoveRecent}
              onOpenFeedback={(kind) => setFeedbackModalKind(kind ?? "bug")}
            />
          </div>
        )
      ) : (
        <div className="workspace" hidden={subAppOpen} style={subAppOpen ? { display: "none" } : undefined}>
          {mobileStatsOpen && (
            <div
              className="mobile-sheet-backdrop mobile-stats-backdrop"
              onClick={() => setMobileStatsOpen(false)}
            />
          )}
          {/* 접기 가능한 PoE 캐릭터 스탯 시트 좌측 사이드바 (모바일에서는 풀폭 오버레이 드로어) */}
          <aside
            className={`sidebar ${sidebarCollapsed && !mobileStatsOpen ? "is-collapsed" : ""} ${mobileStatsOpen ? "is-mobile-open" : ""}`}
          >
            {sidebarCollapsed && !mobileStatsOpen ? (
              <div className="sidebar-rail">
                <button
                  type="button"
                  className="sidebar-rail-btn"
                  title={t("스탯 시트 펼치기", "Expand Stat Sheet")}
                  onClick={() => setSidebarCollapsed(false)}
                >
                  <PanelLeftOpen size={15} />
                </button>
                <div className="sidebar-rail-divider" />
                <div className="sidebar-rail-metric" title={`${primaryDpsLabel}: ${primaryDpsDisplay}`}>
                  <span className="k">DPS</span>
                  <span className="v gold">{primaryDpsDisplay}</span>
                </div>
                <div className="sidebar-rail-metric" title={`Total EHP: ${fmtStat(stats.TotalEHP)}`}>
                  <span className="k">EHP</span>
                  <span className="v good">{fmtStat(stats.TotalEHP)}</span>
                </div>
                <button
                  type="button"
                  className={`sidebar-rail-status ${errorCount > 0 ? "is-err" : cautionCount > 0 ? "is-warn" : "is-ok"}`}
                  title={t(
                    `오류 ${errorCount} · 주의 ${cautionCount} (클릭 시 진단 탭)`,
                    `Errors ${errorCount} · Cautions ${cautionCount}`,
                  )}
                  onClick={() => selectWorkspaceTab("calcs")}
                >
                  {errorCount > 0 ? <ShieldAlert size={14} /> : <ShieldCheck size={14} />}
                </button>
                {pobVersions[state.game] && (
                  <div
                    className="sidebar-rail-version"
                    title={`${state.game === "poe2" ? "PoB 2" : "PoB 1"} v${pobVersions[state.game]}`}
                  >
                    v{pobVersions[state.game]}
                  </div>
                )}
              </div>
            ) : (
              <>
                {/* 캐릭터 정체성 & 검증 상태 바 */}
                <div className="sheet-identity">
                  <div className="sheet-identity-top">
                    <div className="sheet-identity-text">
                      <span className="sheet-level">Lv.{state.summary.level}</span>
                      <span className="sheet-asc">
                        {state.summary.ascendClassName && state.summary.ascendClassName !== "None"
                          ? translateClass(state.game, state.summary.ascendClassName).text
                          : translateClass(state.game, state.summary.className).text}
                      </span>
                      {state.summary.ascendClassName &&
                        state.summary.ascendClassName !== "None" && (
                          <span className="sheet-base-cls">
                            {translateClass(state.game, state.summary.className).text}
                          </span>
                        )}
                    </div>
                    <button
                      type="button"
                      className="sidebar-collapse-btn sidebar-desktop-collapse"
                      title={t("사이드바 접기", "Collapse sidebar")}
                      onClick={() => setSidebarCollapsed(true)}
                    >
                      <PanelLeftClose size={14} />
                    </button>
                    <button
                      type="button"
                      className="sidebar-collapse-btn sidebar-mobile-close"
                      aria-label={t("캐릭터 스탯 닫기", "Close character stats")}
                      onClick={() => setMobileStatsOpen(false)}
                    >
                      <X size={15} />
                    </button>
                  </div>

                  <button
                    type="button"
                    className={`sheet-health-strip ${errorCount > 0 ? "is-err" : cautionCount > 0 ? "is-warn" : "is-ok"}`}
                    onClick={() => selectWorkspaceTab("calcs")}
                    title={tKey("ws.clickDiagnosisTitle", "Click to view validation & diagnosis")}
                  >
                    {errorCount > 0 ? <ShieldAlert size={12} /> : <ShieldCheck size={12} />}
                    <span>
                      {errorCount === 0 && cautionCount === 0
                        ? tKey("ws.validPlayable", "Valid · Playable as calculated")
                        : tKey("ws.errorsCautions", "{errors} errors · {cautions} cautions", {
                            errors: errorCount,
                            cautions: cautionCount,
                          })}
                    </span>
                  </button>
                </div>

                {/* 핵심 2대 지표 히어로 카드 (DPS / EHP) */}
                <div className="sheet-hero-grid">
                  <div className="sheet-hero-tile">
                    <div className="sheet-hero-head">
                      <span className="sheet-hero-label">{primaryDpsLabel}</span>
                      {unmodelledLineCount > 0 && (
                        <button
                          type="button"
                          className="meas-chip is-unmodelled"
                          onClick={() => selectWorkspaceTab("calcs")}
                          title={[
                            t(
                              `PoB 계산에 아직 미반영된 옵션 ${unmodelledLineCount}줄이 있습니다. 클릭하여 상세 확인.`,
                              `${unmodelledLineCount} option line(s) are not modelled in PoB yet. Click for details.`,
                            ),
                            ...unmodelledEntries
                              .slice(0, 4)
                              .map((e) => `• [${e.source}] ${e.line}`),
                          ].join("\n")}
                        >
                          {tKey("ws.unmodelledCount", "{count} unmod.", {
                            count: unmodelledLineCount,
                          })}
                        </button>
                      )}
                      {unmodelledLineCount === 0 && measurabilityStatus === "verified" && (
                        <span
                          className="meas-chip is-verified"
                          title={t("골든 코퍼스 인게임 실측과 일치 검증됨", "Verified against Golden Corpus in-game observations")}
                        >
                          {tKey("ws.verified", "Verified")}
                        </span>
                      )}
                      {measurabilityStatus === "diverged" && (
                        <button
                          type="button"
                          className="meas-chip is-diverged"
                          onClick={() => selectWorkspaceTab("calcs")}
                          title={t("인게임 실측과 차이가 확인된 메커니즘이 포함되었습니다.", "Includes a mechanic with known divergence from in-game observations.")}
                        >
                          {tKey("ws.diverged", "Diverged")}
                        </button>
                      )}
                    </div>
                    <strong className="sheet-hero-val is-gold">{primaryDpsDisplay}</strong>
                    <span className="sheet-hero-sub" title={state.mainSkill.name}>
                      {state.mainSkill.name
                        ? translateGem(state.game, state.mainSkill.name).text
                        : tKey("ws.noMainSkill", "No main skill")}
                    </span>
                  </div>
                  <div className="sheet-hero-tile">
                    <span className="sheet-hero-label">Total EHP</span>
                    <strong className="sheet-hero-val is-good">{fmtStat(stats.TotalEHP)}</strong>
                    <span className="sheet-hero-sub">{tKey("ws.effectiveHp", "(Effective HP)")}</span>
                  </div>
                </div>

                {/* 자원 게이지 (Life / ES / Mana / Spirit) */}
                <div className="sheet-section">
                  <div className="sheet-section-title">
                    {tKey("ws.section.resources", "Resource Pools")}
                  </div>
                  <div className="res-gauge">
                    <div className="res-gauge-head">
                      <span className="k">{tKey("compare.stat.life", "Life")}</span>
                      <span className="v" style={{ color: "var(--life)" }}>
                        {fmtInt(stats.LifeUnreserved)} / {fmtInt(stats.Life)}
                      </span>
                    </div>
                    <div className="res-gauge-track">
                      <div
                        className="res-gauge-fill fill-life"
                        style={{ width: `${pctBar(stats.LifeUnreserved, stats.Life)}%` }}
                      />
                    </div>
                  </div>

                  {Number(stats.EnergyShield ?? 0) > 0 && (
                    <div className="res-gauge">
                      <div className="res-gauge-head">
                        <span className="k">{tKey("compare.stat.es", "Energy Shield")}</span>
                        <span className="v" style={{ color: "var(--es)" }}>
                          {fmtInt(stats.EnergyShield)}
                        </span>
                      </div>
                      <div className="res-gauge-track">
                        <div className="res-gauge-fill fill-es" style={{ width: "100%" }} />
                      </div>
                    </div>
                  )}

                  <div className="res-gauge">
                    <div className="res-gauge-head">
                      <span className="k">{tKey("ws.stat.mana", "Mana")}</span>
                      <span className="v" style={{ color: "var(--mana)" }}>
                        {fmtInt(stats.ManaUnreserved)} / {fmtInt(stats.Mana)}
                      </span>
                    </div>
                    <div className="res-gauge-track">
                      <div
                        className="res-gauge-fill fill-mana"
                        style={{ width: `${pctBar(stats.ManaUnreserved, stats.Mana)}%` }}
                      />
                    </div>
                  </div>

                  {state.profile.hasSpirit && (
                    <div className="res-gauge">
                      <div className="res-gauge-head">
                        <span className="k">{tKey("ws.stat.spirit", "Spirit")}</span>
                        <span className="v" style={{ color: "var(--spirit)" }}>
                          {fmtInt(stats.SpiritUnreserved)} / {fmtInt(stats.Spirit)}
                        </span>
                      </div>
                      <div className="res-gauge-track">
                        <div
                          className="res-gauge-fill fill-spirit"
                          style={{ width: `${pctBar(stats.SpiritUnreserved, stats.Spirit)}%` }}
                        />
                      </div>
                    </div>
                  )}
                </div>

                {/* 핵심 능력치 3칩 (힘 / 민첩 / 지능 + 요구치 부족 경고) */}
                <div className="sheet-attr-grid">
                  <div
                    className={`sheet-attr-chip tone-str ${reqStr > 0 && strVal < reqStr ? "is-short" : ""}`}
                    title={reqStr > 0 ? `Req Str: ${reqStr}` : "Strength"}
                  >
                    <span className="k">{tKey("ws.stat.str", "STR")}</span>
                    <strong className="v">{fmtInt(strVal)}</strong>
                    {reqStr > 0 && strVal < reqStr && (
                      <span className="req-warn">/{fmtInt(reqStr)}</span>
                    )}
                  </div>
                  <div
                    className={`sheet-attr-chip tone-dex ${reqDex > 0 && dexVal < reqDex ? "is-short" : ""}`}
                    title={reqDex > 0 ? `Req Dex: ${reqDex}` : "Dexterity"}
                  >
                    <span className="k">{tKey("ws.stat.dex", "DEX")}</span>
                    <strong className="v">{fmtInt(dexVal)}</strong>
                    {reqDex > 0 && dexVal < reqDex && (
                      <span className="req-warn">/{fmtInt(reqDex)}</span>
                    )}
                  </div>
                  <div
                    className={`sheet-attr-chip tone-int ${reqInt > 0 && intVal < reqInt ? "is-short" : ""}`}
                    title={reqInt > 0 ? `Req Int: ${reqInt}` : "Intelligence"}
                  >
                    <span className="k">{tKey("ws.stat.int", "INT")}</span>
                    <strong className="v">{fmtInt(intVal)}</strong>
                    {reqInt > 0 && intVal < reqInt && (
                      <span className="req-warn">/{fmtInt(reqInt)}</span>
                    )}
                  </div>
                </div>

                {/* 저항 & 전투 요약 */}
                <div className="sheet-section">
                  <div className="sheet-section-title">
                    {tKey("ws.section.resistsCombat", "Resists & Combat")}
                  </div>
                  <div className="resist-bar">
                    <div
                      className={`resist-chip ${fireRes < 75 ? "is-uncapped" : ""}`}
                      style={{ color: "var(--fire)" }}
                      title={tKey("compare.stat.fireRes", "Fire Res")}
                    >
                      {Math.round(fireRes)}%
                    </div>
                    <div
                      className={`resist-chip ${coldRes < 75 ? "is-uncapped" : ""}`}
                      style={{ color: "var(--cold)" }}
                      title={tKey("compare.stat.coldRes", "Cold Res")}
                    >
                      {Math.round(coldRes)}%
                    </div>
                    <div
                      className={`resist-chip ${lightRes < 75 ? "is-uncapped" : ""}`}
                      style={{ color: "var(--lightning)" }}
                      title={tKey("compare.stat.lightningRes", "Lightning Res")}
                    >
                      {Math.round(lightRes)}%
                    </div>
                    <div
                      className={`resist-chip ${chaosRes < 0 ? "is-uncapped" : ""}`}
                      style={{ color: "var(--chaos)" }}
                      title={tKey("compare.stat.chaosRes", "Chaos Res")}
                    >
                      {Math.round(chaosRes)}%
                    </div>
                  </div>
                  <div className="sheet-mini-grid">
                    <div className="sheet-mini-row">
                      <span className="k">{tKey("ws.stat.rate", "Rate")}</span>
                      <span className="v">{fmtStat(stats.Speed)}/s</span>
                    </div>
                    <div className="sheet-mini-row">
                      <span className="k">{tKey("ws.stat.crit", "Crit")}</span>
                      <span className="v">{fmtStat(stats.CritChance)}%</span>
                    </div>
                    <div className="sheet-mini-row">
                      <span className="k">{tKey("ws.stat.physMax", "Phys Max")}</span>
                      <span className="v">{fmtStat(stats.PhysicalMaximumHitTaken)}</span>
                    </div>
                    <div className="sheet-mini-row">
                      <span className="k">{tKey("ws.stat.eleMax", "Ele Max")}</span>
                      <span className="v">{fmtStat(eleMaxHit)}</span>
                    </div>
                    <div className="sheet-mini-row">
                      <span className="k">{tKey("ws.stat.chaosMax", "Chaos")}</span>
                      <span className="v">{fmtStat(stats.ChaosMaximumHitTaken)}</span>
                    </div>
                    {Number(stats.Armour ?? 0) > 0 && (
                      <div className="sheet-mini-row">
                        <span className="k">{tKey("ws.stat.armour", "Armour")}</span>
                        <span className="v">{fmtStat(stats.Armour)}</span>
                      </div>
                    )}
                    {Number(stats.Evasion ?? 0) > 0 && (
                      <div className="sheet-mini-row">
                        <span className="k">{tKey("ws.stat.evasion", "Evasion")}</span>
                        <span className="v">{fmtStat(stats.Evasion)}</span>
                      </div>
                    )}
                  </div>
                </div>

                {/* 패시브 & PoE2 무기 세트 포인트 */}
                <div className="sheet-section">
                  <div className="sheet-section-title">
                    {tKey("ws.section.passives", "Passive Points")}
                  </div>
                  <div
                    className="stat-row"
                    title={
                      state.game === "poe2"
                        ? t(
                            "PoE2 총 소모 포인트 = 공용 패시브 + max(무기 세트 I, 무기 세트 II)",
                            "PoE2 total passives = Main + max(Weapon Set I, Weapon Set II)",
                          )
                        : undefined
                    }
                  >
                    <span className="k">{tKey("ws.passivesTotalAsc", "Total / Asc.")}</span>
                    <span className="v">
                      {state.tree.points.used}/{state.tree.points.available} ·{" "}
                      {state.tree.points.ascendancyUsed}/{state.tree.points.ascendancyAvailable}
                    </span>
                  </div>
                  {state.game === "poe2" &&
                    (() => {
                      const ws1 = state.tree.points.weaponSet1Used ?? 0;
                      const ws2 = state.tree.points.weaponSet2Used ?? 0;
                      const ws3 = state.tree.points.weaponSet3Used ?? 0;
                      const wsCount: 2 | 3 =
                        state.summary.weaponSetCount === 3 ||
                        state.tree.weaponSetCount === 3 ||
                        state.tree.points.weaponSetCount === 3
                          ? 3
                          : 2;
                      // 다재다능한 대가가 활성화된 경우에만 사이드바 무기 세트 III를 표시한다.
                      const showWs3 = wsCount === 3;
                      const wsMax = state.tree.points.weaponSetAvailable ?? 24;
                      const maxWsUsed = wsCount === 3 ? Math.max(ws1, ws2, ws3) : Math.max(ws1, ws2);
                      const normalUsed =
                        state.tree.points.normalUsed ??
                        Math.max(0, (state.tree.points.used ?? 0) - maxWsUsed);
                      const activeWs = state.summary.activeWeaponSet ?? state.tree.activeWeaponSet ?? 1;
                      const activeCounts: Array<[WeaponSetNumber, number]> =
                        wsCount === 3
                          ? [
                              [1, ws1],
                              [2, ws2],
                              [3, ws3],
                            ]
                          : [
                              [1, ws1],
                              [2, ws2],
                            ];
                      const spareSets = activeCounts
                        .filter(([, used]) => used < maxWsUsed)
                        .map(([setNum, used]) => ({
                          setNum,
                          spare: maxWsUsed - used,
                        }));
                      return (
                        <div className="sidebar-ws-box">
                          <div className="stat-row" style={{ marginBottom: 5 }}>
                            <span className="k">{tKey("ws.passivesMain", "Main Passives")}</span>
                            <span className="v">{normalUsed}</span>
                          </div>
                          <div className="sidebar-ws-row">
                            <button
                              type="button"
                              disabled={busy}
                              className={`sidebar-ws-pill ws-1 ${activeWs === 1 ? "is-active" : ""} ${ws1 > wsMax ? "is-over" : ""}`}
                              onClick={() => {
                                handleChangeAllocMode(1);
                                selectWorkspaceTab("tree");
                              }}
                              title={t(
                                "클릭 시 무기 세트 I 활성화 및 빨간색 패시브 할당 모드로 전환",
                                "Activate Weapon Set I & switch tree to Weapon Set I mode",
                              )}
                            >
                              <span>{tKey("ws.weaponSet1", "Set I")}</span>
                              <strong>
                                {ws1}/{wsMax}
                              </strong>
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              className={`sidebar-ws-pill ws-2 ${activeWs === 2 ? "is-active" : ""} ${ws2 > wsMax ? "is-over" : ""}`}
                              onClick={() => {
                                handleChangeAllocMode(2);
                                selectWorkspaceTab("tree");
                              }}
                              title={t(
                                "클릭 시 무기 세트 II 활성화 및 초록색 패시브 할당 모드로 전환",
                                "Activate Weapon Set II & switch tree to Weapon Set II mode",
                              )}
                            >
                              <span>{tKey("ws.weaponSet2", "Set II")}</span>
                              <strong>
                                {ws2}/{wsMax}
                              </strong>
                            </button>
                            {showWs3 && (
                              <button
                                type="button"
                                disabled={busy}
                                className={`sidebar-ws-pill ws-3 ${activeWs === 3 ? "is-active" : ""} ${ws3 > wsMax ? "is-over" : ""}`}
                                onClick={() => {
                                  handleChangeAllocMode(3);
                                  selectWorkspaceTab("tree");
                                }}
                                title={t(
                                  "클릭 시 무기 세트 III 활성화 및 파란색 패시브 할당 모드로 전환",
                                  "Activate Weapon Set III & switch tree to Weapon Set III mode",
                                )}
                              >
                                <span>{tKey("ws.weaponSet3", "Set III")}</span>
                                <strong>
                                  {ws3}/{wsMax}
                                </strong>
                              </button>
                            )}
                          </div>
                          {spareSets.length > 0 && (
                            <div className="sidebar-ws-hint">
                              {spareSets
                                .map(({ setNum, spare }) => {
                                  const roman = setNum === 1 ? "I" : setNum === 2 ? "II" : "III";
                                  return tKey("ws.weaponSetFree", "Set {roman} +{spare} free", {
                                    roman,
                                    spare,
                                  });
                                })
                                .join(" · ")}
                            </div>
                          )}
                        </div>
                      );
                    })()}
                </div>

                {/* 차단 경고가 있을 때만 컴팩트 알림 표시 */}
                {state.warnings.blocking.length > 0 && (
                  <div className="sheet-blocking-box">
                    {state.warnings.blocking.slice(0, 2).map((w, i) => (
                      <div key={i} title={isKo ? w : undefined}>
                        •{" "}
                        {isKo
                          ? translatePobWarning(w, {
                              game: state.game,
                              translateGem,
                              translateItemName,
                              translateStatLine,
                            })
                          : w}
                      </div>
                    ))}
                  </div>
                )}

                {/* 좌측 하단 원본 PoB 버전 및 GGG 공식 면책 문구 표기 */}
                <div className="sidebar-footer-meta">
                  {pobVersions[state.game] && (
                    <div className="sidebar-pob-version">
                      {state.game === "poe2" ? "PoB 2" : "PoB 1"} v{pobVersions[state.game]}
                      {state.summary.treeVersion
                        ? ` · ${state.summary.treeVersion.replace(/_/g, ".")}`
                        : ""}
                    </div>
                  )}
                  <GggDisclaimer className="sidebar-ggg-disclaimer" />
                </div>
              </>
            )}
          </aside>

          {/* 우측 메인 콘텐츠 (패시브 트리는 100% 풀블리드) */}
          <main className="main-area">
            {treeStarted && <div className="tab-body no-pad" hidden={!treeVisible}
              style={treeVisible ? undefined : { display: "none" }}>
              {treeLoadError?.key === layoutKey ? (
                <div className="error-banner" role="alert">
                  {formatApiError(treeLoadError.cause, isKo)}{" "}
                  <button className="btn btn-sm" type="button" onClick={() => {
                    setTreeLoadError(null);
                    setTreeLoadAttempt((n) => n + 1);
                  }}>{t("트리 다시 불러오기", "Retry loading tree")}</button>
                </div>
              ) : (
                <SectionErrorBoundary name="tree" resetKey={state.sessionId}>
                  <Suspense
                    fallback={
                      <PobLoadMask
                        variant="section"
                        label={tKey("ws.preparingTree", "Preparing Passive Tree Studio…")}
                      />
                    }
                  >
                    <TreeCompareStudio key={state.sessionId} visible={treeVisible}
                      state={effectiveState ?? state}
                      treeLayout={effectiveTreeLayout}
                      recJob={recJob}
                      recError={recError}
                      serverCapacity={serverCapacity}
                      onClearRecError={() => setRecError(null)}
                      diffVariant={diffVariant}
                      sinOverlay={sinOverlay}
                      sinHighlight={sinHighlight}
                      allocMode={allocMode}
                      advisorOpen={advisorOpen}
                      busy={busy}
                      treeSyncStatus={treeSyncStatus}
                      onChangeAllocMode={handleChangeAllocMode}
                      onChangeAdvisorOpen={setAdvisorOpen}
                      onSelectDiffVariant={setDiffVariant}
                      onToggleSinOverlay={() =>
                        setSinOverlay((prev) => (prev ? { ...prev, visible: !prev.visible } : null))
                      }
                      onClearSinOverlay={() => setSinOverlay(null)}
                      onClearSinHighlight={() => setSinHighlight(null)}
                      onStartRecommend={(opts) => void handleStartRecommend(opts)}
                      onOpenVariant={(v) => void handleOpenVariant(v)}
                      onToggleNode={(n, alloc, opts) => handleTreeNodeToggle(n, alloc, opts)}
                      onOpenItemSlot={(slotName) => {
                        void flushPendingTreeOps();
                        setPendingItemSlot(slotName);
                        setActiveTab("items");
                      }}
                      onChangeCharacter={(patch, allocId) =>
                        void handleChangeCharacter(patch, allocId)
                      }
                      onRefreshState={(next) => {
                        configReqSeqRef.current += 1;
                        applyServerState(next);
                      }}
                      onError={setBannerError}
                      onUndo={isSharedSession ? undefined : () => void handleUndo()}
                      onRedo={isSharedSession ? undefined : () => void handleRedo()}
                      onSelectPreset={handleSelectPreset}
                      onOpenPresetManager={openPresetManager}
                      onUpdateConfig={handleUpdateConfig}
                      onExportBuildPlanner={
                        state.game === "poe2" ? () => void handleExportPoE2Build() : undefined
                      }
                      exportingBuildFile={exportingBuildFile}
                      pickNodeMode={guideDrawerOpen && pickNodeMode}
                      onPickNode={(node) => {
                        setPickedNode({
                          nodeId: node.id,
                          treeVersion: state.tree.treeVersion || effectiveTreeLayout?.treeVersion,
                          seq: Date.now(),
                        });
                        showToast(
                          t(`패시브 노드 #${node.id}을 가이드에 삽입했습니다`, `Inserted passive #${node.id} into guide`),
                          "ok",
                        );
                      }}
                    />
                  </Suspense>
                </SectionErrorBoundary>
              )}
            </div>}

            {activeTab !== "tree" && (
              <div className="tab-body">
                <SectionErrorBoundary name={activeTab} resetKey={`${state.sessionId}:${activeTab}`}>
                  <Suspense
                    fallback={
                      <PobLoadMask
                        variant="section"
                        label={t("탭 화면을 불러오는 중…", "Loading workspace tab…")}
                      />
                    }
                  >
                    {activeTab === "skills" && (
                      <SkillsTab
                        visible={!subAppOpen}
                        state={state}
                        catalogue={activeCatalogue}
                        busy={busy}
                        onSelectPreset={handleSelectPreset}
                        onOpenPresetManager={openPresetManager}
                        onUpdateSkills={(body) => void runSkillChange((sid, expectedRevision) =>
                          api.updateSkills(sid, { ...body, expectedRevision }))}
                        onPatchGem={(body) => void runSkillChange((sid, expectedRevision) =>
                          api.patchSkillGem(sid, { ...body, expectedRevision }))}
                        onSetGroupWeaponSets={(group, weaponSets) => void runSkillChange((sid, expectedRevision) =>
                          api.setSkillGroupWeaponSets(sid, group, weaponSets, expectedRevision))}
                        onError={setBannerError}
                      />
                    )}

                    {activeTab === "items" && (
                      <ItemsTab
                        visible={!subAppOpen}
                        state={state}
                        busy={busy}
                        initialSlot={pendingItemSlot}
                        onConsumeInitialSlot={() => setPendingItemSlot(null)}
                        onFocusTreeNode={(nodeId) => handleFocusSinTreeNodes([nodeId])}
                        onRefreshState={(next) => {
                          configReqSeqRef.current += 1;
                          applyServerState(next);
                        }}
                        onChangeWeaponSet={(ws) => void handleChangeCharacter({ activeWeaponSet: ws })}
                        onSelectPreset={handleSelectPreset}
                        onOpenPresetManager={openPresetManager}
                        onOpenCraftSimulator={
                          state.game === "poe2"
                            ? (slot, baseName) =>
                                navigateDb(craftPath({ game: state.game, slot, base: baseName }))
                            : undefined
                        }
                        onError={setBannerError}
                      />
                    )}

                    {activeTab === "config" && (
                      <ConfigTab
                        state={state}
                        catalogue={activeCatalogue}
                        busy={busy}
                        onUpdateConfig={handleUpdateConfig}
                        onSelectPreset={handleSelectPreset}
                        onOpenPresetManager={openPresetManager}
                        onOpenPassiveTree={() => selectWorkspaceTab("tree")}
                      />
                    )}

                    {activeTab === "calcs" && <CalcsDiagnoseTab state={state} />}
                  </Suspense>
                </SectionErrorBoundary>
              </div>
            )}
          </main>

          {guideDrawerOpen && (
            <SectionErrorBoundary name="guide-editor">
              <Suspense fallback={null}>
                <GuideDrawerEditor
                  open={guideDrawerOpen}
                  state={effectiveState ?? state}
                  treeLayout={effectiveTreeLayout}
                  auth={auth}
                  myGuides={myGuides}
                  initialGuideId={editingGuideId}
                  pickNodeMode={pickNodeMode}
                  pickedNode={pickedNode}
                  onTogglePickNodeMode={setPickNodeMode}
                  onFlushPendingTreeOps={flushPendingTreeOps}
                  onRefreshMyGuides={refreshMyGuides}
                  onOpenGuidePage={navigateDb}
                  onClose={() => handleToggleGuideDrawer(false)}
                />
              </Suspense>
            </SectionErrorBoundary>
          )}

          {/* 씬(Sin) 코파일럿: .workspace 내부에 상시 마운트해 가이드/DB 전환 시에도 대화 수명을 보존한다 */}
          <SectionErrorBoundary name="sin-advisor">
            <Suspense fallback={null}>
              <SinAdvisorWidget
                state={state}
                treeLayout={effectiveTreeLayout}
                activeTab={activeTab}
                open={sinOpen}
                onOpenChange={handleToggleSinPanel}
                presence={sinPresence}
                onPresenceChange={handleChangeSinPresence}
                dockSuppressed={subAppOpen || guideDrawerOpen || (advisorOpen && activeTab === "tree")}
                busy={busy}
                isSharedSession={isSharedSession}
                onApplyRecommendation={handleApplySinRecommendation}
                onUndo={isSharedSession ? undefined : handleUndo}
                onBeforeAsk={flushPendingTreeOps}
                onFocusTreeNodes={handleFocusSinTreeNodes}
                onUpdateSinOverlay={setSinOverlay}
              />
            </Suspense>
          </SectionErrorBoundary>
        </div>
      )}

      {/* 모바일 전용 하단 5탭 고정 내비게이션 바 (<=860px) */}
      {state && !subAppOpen && (
        <nav
          className="mobile-bottom-nav"
          aria-label={tKey("ws.mobileTabsAria", "Mobile Workspace Tabs")}
        >
          <button
            type="button"
            className={`mobile-tab-btn ${activeTab === "tree" ? "active" : ""}`}
            onClick={() => selectWorkspaceTab("tree")}
          >
            <span className="mobile-tab-icon">
              <PoePassiveTreeIcon size={18} />
              {diffVariant && <span className="mobile-tab-dot dot-good" />}
            </span>
            <span>{tKey("ws.tabShort.tree", "Tree")}</span>
          </button>
          <button
            type="button"
            className={`mobile-tab-btn ${activeTab === "skills" ? "active" : ""}`}
            onClick={() => selectWorkspaceTab("skills")}
          >
            <span className="mobile-tab-icon">
              <PoeSkillGemIcon size={18} />
            </span>
            <span>{tKey("ws.tabShort.skills", "Skills")}</span>
          </button>
          <button
            type="button"
            className={`mobile-tab-btn ${activeTab === "items" ? "active" : ""}`}
            onClick={() => selectWorkspaceTab("items")}
          >
            <span className="mobile-tab-icon">
              <PoeGearShieldIcon size={18} />
            </span>
            <span>{tKey("ws.tabShort.items", "Items")}</span>
          </button>
          <button
            type="button"
            className={`mobile-tab-btn ${activeTab === "config" ? "active" : ""}`}
            onClick={() => selectWorkspaceTab("config")}
          >
            <span className="mobile-tab-icon">
              <PoeCombatSwordsIcon size={18} />
              {configOverrideCount > 0 && (
                <span className="mobile-tab-badge">{configOverrideCount}</span>
              )}
            </span>
            <span>{tKey("ws.tabShort.config", "Config")}</span>
          </button>
          <button
            type="button"
            className={`mobile-tab-btn ${activeTab === "calcs" ? "active" : ""}`}
            onClick={() => selectWorkspaceTab("calcs")}
          >
            <span className="mobile-tab-icon">
              <PoeCalcsScaleIcon size={18} />
              {errorCount > 0 ? (
                <span className="mobile-tab-dot dot-error" />
              ) : cautionCount > 0 ? (
                <span className="mobile-tab-dot dot-warn" />
              ) : null}
            </span>
            <span>{tKey("ws.tabShort.calcs", "Calcs")}</span>
          </button>
        </nav>
      )}

      {/* 모바일 탑바 더보기(⋯) 유틸리티 바텀 시트 */}
      {state && mobileMenuOpen && (() => {
        const canUndo =
          !isSharedSession &&
          (Boolean(state.history?.canUndo) || treeSyncStatus.pendingCount > 0) &&
          !busy;
        const canRedo = !isSharedSession && Boolean(state.history?.canRedo) && !busy;
        const undoLabel = formatHistoryAction(state.history?.undoAction, isKo);
        const redoLabel = formatHistoryAction(state.history?.redoAction, isKo);
        return (
          <div
            className="mobile-sheet-backdrop mobile-menu-backdrop"
            onClick={() => setMobileMenuOpen(false)}
          >
            <div
              className="mobile-menu-sheet"
              role="dialog"
              aria-modal="true"
              aria-label={t("빌드 도구 및 설정 메뉴", "Build Tools & Settings Menu")}
              onClick={(e) => e.stopPropagation()}
            >
              <div className="mobile-menu-head">
                <strong>{t("빌드 도구 · 설정", "Build Tools & Settings")}</strong>
                <button
                  type="button"
                  className="topbar-icon-btn"
                  aria-label={t("메뉴 닫기", "Close menu")}
                  onClick={() => setMobileMenuOpen(false)}
                >
                  <X size={16} />
                </button>
              </div>

              {/* Google 계정 · 내 빌드 */}
              {auth && (auth.enabled || auth.user) && (
                <div className="mobile-menu-account">
                  <AccountControl
                    auth={auth}
                    buildCount={accountBuilds.length}
                    onOpenBuilds={() => {
                      setMobileMenuOpen(false);
                      setMyBuildsOpen(true);
                      void refreshAccountBuilds();
                    }}
                  />
                </div>
              )}

              {/* 빌드 이름 변경 */}
              <div className="mobile-menu-rename">
                <input
                  className="input-field"
                  value={nameDraft}
                  maxLength={64}
                  aria-label={t("빌드 이름", "Build name")}
                  onChange={(e) => setNameDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      handleCommitBuildName();
                      setMobileMenuOpen(false);
                    }
                  }}
                />
                <button
                  type="button"
                  className="btn btn-sm btn-gold"
                  onClick={() => {
                    handleCommitBuildName();
                    setMobileMenuOpen(false);
                  }}
                >
                  {t("이름 저장", "Rename")}
                </button>
              </div>

              {/* 실행 취소 / 다시 실행 */}
              <div className="mobile-menu-row-2">
                <button
                  type="button"
                  className="mobile-menu-action"
                  disabled={!canUndo}
                  onClick={() => {
                    setMobileMenuOpen(false);
                    void handleUndo();
                  }}
                >
                  <PoeUndoRuneIcon size={16} />
                  <span>
                    {undoLabel ? t(`실행 취소 (${undoLabel})`, `Undo (${undoLabel})`) : t("실행 취소", "Undo")}
                  </span>
                </button>
                <button
                  type="button"
                  className="mobile-menu-action"
                  disabled={!canRedo}
                  onClick={() => {
                    setMobileMenuOpen(false);
                    void handleRedo();
                  }}
                >
                  <PoeRedoRuneIcon size={16} />
                  <span>
                    {redoLabel ? t(`다시 실행 (${redoLabel})`, `Redo (${redoLabel})`) : t("다시 실행", "Redo")}
                  </span>
                </button>
              </div>

              {/* 공유 · 가져오기 · 내보내기 · 사전 · 버그 제보 */}
              <div className="mobile-menu-list">
                <button
                  type="button"
                  className="mobile-menu-action"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    handleToggleSinPanel(true);
                  }}
                >
                  <img
                    src={sinPortraitSmUrl}
                    alt=""
                    className="topbar-sin-avatar"
                    width={16}
                    height={16}
                    draggable={false}
                  />
                  <span>
                    {sinPresence === "hidden"
                      ? t("씬 (Sin) 열기 · 현재 숨김", "Open Sin · Hidden")
                      : t("씬 (Sin) 코파일럿 열기", "Open Sin Copilot")}
                  </span>
                </button>
                {sinPresence === "hidden" && (
                  <button
                    type="button"
                    className="mobile-menu-action"
                    onClick={() => {
                      handleChangeSinPresence("compact");
                      setMobileMenuOpen(false);
                    }}
                  >
                    <Sparkles size={16} />
                    <span>{t("씬 버튼 다시 표시", "Restore Sin Button")}</span>
                  </button>
                )}
                <button
                  type="button"
                  className="mobile-menu-action"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    handleToggleGuideDrawer(true);
                  }}
                >
                  <ScrollText size={16} />
                  <span>{t("이 빌드로 가이드 쓰기", "Write Guide from Build")}</span>
                </button>
                <button
                  type="button"
                  className="mobile-menu-action"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    navigateDb(`/guides?game=${state.game}`);
                  }}
                >
                  <ScrollText size={16} />
                  <span>{t("빌드 가이드 목록 보기", "Browse Build Guides")}</span>
                </button>
                {state.presets && <button type="button" className="mobile-menu-action" disabled={busy}
                  aria-haspopup="dialog" onClick={() => openPresetManager("loadout")}>
                  <Layers size={16} /><span>{t("프리셋 관리", "Manage loadouts")}</span>
                </button>}
                <button
                  type="button"
                  className="mobile-menu-action"
                  disabled={busy}
                  onClick={() => {
                    setMobileMenuOpen(false);
                    void handleCopyShareLink();
                  }}
                >
                  <PoeWaystoneLinkIcon size={16} />
                  <span>{t("웹 공유 링크 복사 (#pob=...)", "Copy Web Share Link (#pob=...)")}</span>
                </button>
                <button
                  type="button"
                  className="mobile-menu-action"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    setImportModalMode("code");
                  }}
                >
                  <PoeScrollImportIcon size={16} />
                  <span>{t("PoB 공유코드 / XML 가져오기", "Import PoB Code / XML")}</span>
                </button>
                <button
                  type="button"
                  className="mobile-menu-action"
                  disabled={busy}
                  onClick={() => {
                    setMobileMenuOpen(false);
                    void handleExport();
                  }}
                >
                  <PoeScrollExportIcon size={16} />
                  <span>{t("공유코드 / XML 내보내기", "Export Code / XML")}</span>
                </button>
                {(isKo || (lang === "ja" && state.game === "poe2")) && (
                  <button
                    type="button"
                    className="mobile-menu-action"
                    disabled={Boolean(loadingGame[state.game])}
                    onClick={() => {
                      setMobileMenuOpen(false);
                      void ensurePack(
                        state.game,
                        true,
                        lang === "ja" && state.game === "poe2" ? "ja" : "ko",
                      );
                    }}
                  >
                    <PoeSyncRuneIcon
                      size={16}
                      className={loadingGame[state.game] ? "spin" : undefined}
                    />
                    <span>
                      {tKey("ws.syncDictTitle", "Sync official localization dictionary")}
                    </span>
                  </button>
                )}
                <button
                  type="button"
                  className="mobile-menu-action"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    setFeedbackModalKind("bug");
                  }}
                >
                  <PoeFeedbackScrollIcon size={16} />
                  <span>{t("버그 제보 · 기능 건의", "Bug Report & Suggestions")}</span>
                </button>
              </div>

              <div className="mobile-menu-foot">
                <LangToggle placement="up" align="left" />
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={handleGoHome}
                >
                  <Home size={14} />
                  <span>{t("메인 화면", "Home")}</span>
                </button>
              </div>
            </div>
          </div>
        );
      })()}

      {importModalMode && (
        <SectionErrorBoundary name="import-modal" onDismiss={() => setImportModalMode(null)}>
          <Suspense fallback={null}>
            <ImportPanel
              gamesAvailable={gamesAvailable}
              initialMode={importModalMode}
              onLoaded={handleLoaded}
              onClose={() => setImportModalMode(null)}
            />
          </Suspense>
        </SectionErrorBoundary>
      )}

      {state?.presets && presetManagerScope && (
        <SectionErrorBoundary name="preset-modal" onDismiss={() => setPresetManagerScope(null)}>
          <Suspense fallback={null}>
            <PresetManagerModal key={state.sessionId} presets={state.presets} scope={presetManagerScope} busy={busy}
              error={bannerError} notice={appToast?.text} onScope={openPresetManager}
              onManage={handleManagePreset} onSelect={handleSelectPreset} onClose={() => setPresetManagerScope(null)} />
          </Suspense>
        </SectionErrorBoundary>
      )}

      {feedbackModalKind && (
        <SectionErrorBoundary name="feedback-modal" onDismiss={() => setFeedbackModalKind(null)}>
          <Suspense fallback={null}>
            <FeedbackModal
              state={state}
              activeTab={activeTab}
              recentErrors={recentErrors}
              initialKind={feedbackModalKind}
              onClose={() => setFeedbackModalKind(null)}
              onSubmitted={(saved) =>
                showToast(
                  saved.kind === "bug"
                    ? t(`버그 제보 접수 완료 (${saved.id})`, `Bug report received (${saved.id})`)
                    : t(`기능 건의 접수 완료 (${saved.id})`, `Suggestion received (${saved.id})`),
                  "ok",
                )
              }
            />
          </Suspense>
        </SectionErrorBoundary>
      )}

      {exportModal && (() => {
        const shareUrl = buildShareUrl(exportModal.code);
        const hasWeaponSet3Xml =
          /Weapon [12] Set 3|<WeaponSet3\b|activeWeaponSet="3"|set3="true"/.test(exportModal.xml);
        return (
          <div className="modal-backdrop" onClick={() => setExportModal(null)}>
            <div className="modal-card" onClick={(e) => e.stopPropagation()}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong style={{ color: "var(--gold)", fontSize: 15 }}>
                  {t("PoB 공유 링크 · 코드 · XML 내보내기", "Export Share Link / PoB Code / XML")}
                </strong>
                <button className="btn btn-sm" onClick={() => setExportModal(null)}>
                  {t("닫기", "Close")}
                </button>
              </div>
              {hasWeaponSet3Xml && (
                <div
                  className="tree-ws-banner-inline ws-3"
                  style={{ margin: 0, fontSize: 11.5, lineHeight: 1.45 }}
                >
                  <span className="ws-dot ws-3" />
                  <span>
                    {t(
                      "이 빌드는 PoB Agent 선행 구현 기능인 마스터 앳 암즈 무기 세트 III 데이터를 포함합니다. 웹 공유 링크는 세트 III까지 완전히 보존되지만, 공식 데스크톱 PoB2 정식 지원 전까지 일부 세트 III 슬롯·스킬 설정이 공식 PoB에서 무시될 수 있습니다.",
                      "This build includes PoB Agent's early Weapon Set III data for Master at Arms. Web share links preserve Set III in full, but official desktop PoB2 may ignore Set III slots/skills until upstream adds native support.",
                    )}
                  </span>
                </div>
              )}
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                  {t(
                    `웹 공유 링크 (서버 저장 없이 즉시 열림 · ${shareUrl.length.toLocaleString()}자)`,
                    `Stateless Web Share Link (opens anywhere · ${shareUrl.length.toLocaleString()} chars)`,
                  )}
                </span>
                <div style={{ display: "flex", gap: 6 }}>
                  <input
                    className="input-field"
                    readOnly
                    value={shareUrl}
                    onFocus={(e) => e.currentTarget.select()}
                    style={{ fontFamily: "ui-monospace, Consolas, monospace", fontSize: 11.5 }}
                  />
                  <button
                    type="button"
                    className="btn btn-gold btn-sm"
                    style={{ flexShrink: 0 }}
                    onClick={async () => {
                      const ok = await copyTextToClipboard(shareUrl);
                      if (ok) {
                        setCopiedExportLink(true);
                        showToast(t("웹 공유 링크가 복사되었습니다", "Share link copied to clipboard"), "ok");
                      }
                    }}
                  >
                    {copiedExportLink ? <Check size={14} /> : <PoeWaystoneLinkIcon size={15} />}
                    {copiedExportLink
                      ? t("링크 복사됨", "Link Copied")
                      : t("웹 공유 링크 복사", "Copy Share Link")}
                  </button>
                </div>
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                  {t("PoB 원본 공유코드", "Native PoB Share Code")}
                </span>
                <textarea className="textarea-field" readOnly value={exportModal.code} />
              </label>
              <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={async () => {
                    const ok = await copyTextToClipboard(exportModal.code);
                    if (ok) setCopiedExport(true);
                  }}
                >
                  {copiedExport ? <Check size={14} /> : <Copy size={14} />}
                  {copiedExport
                    ? t("복사 완료", "Copied")
                    : t("공유코드 복사", "Copy Share Code")}
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    const blob = new Blob([exportModal.xml], { type: "application/xml" });
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement("a");
                    a.href = url;
                    a.download = exportModal.filename;
                    a.click();
                    URL.revokeObjectURL(url);
                  }}
                >
                  <PoeScrollExportIcon size={15} /> {exportModal.filename} {t("다운로드", "Download")}
                </button>
                {state?.game === "poe2" && (
                  <button
                    type="button"
                    className="btn btn-sm btn-gold"
                    disabled={exportingBuildFile}
                    onClick={() => void handleExportPoE2Build()}
                  >
                    {exportingBuildFile ? (
                      <Loader2 size={14} className="spin" />
                    ) : (
                      <PoeScrollExportIcon size={15} />
                    )}
                    {t("PoE 2 인게임 .build 다운로드", "Download In-Game .build")}
                  </button>
                )}
              </div>
            </div>
          </div>
        );
      })()}

      {auth && auth.user && (
        <MyBuildsDrawer
          open={myBuildsOpen}
          auth={auth}
          builds={accountBuilds}
          guides={myGuides}
          loading={accountBuildsLoading}
          guidesLoading={myGuidesLoading}
          buildsError={accountBuildsError}
          guidesError={myGuidesError}
          busy={busy}
          currentSessionId={state?.sessionId ?? null}
          onClose={() => setMyBuildsOpen(false)}
          onRefresh={() => void refreshAccountBuilds()}
          onRefreshGuides={() => void refreshMyGuides()}
          onOpenBuild={(entry) => void handleOpenAccountBuild(entry)}
          onDeleteBuild={handleDeleteAccountBuild}
          onDeleteBuilds={handleDeleteAccountBuilds}
          onOpenGuide={(g) => {
            setMyBuildsOpen(false);
            navigateDb(guideDetailPath(g.guideId));
          }}
          onEditGuide={(g) => void handleEditMyGuide(g)}
          onDeleteGuide={handleDeleteMyGuide}
          onDeleteGuides={handleDeleteMyGuides}
          onUpdateNickname={handleUpdateNickname}
          onUploadAvatar={handleUploadAvatar}
          onResetAvatar={handleResetAvatar}
          onLogout={handleLogout}
        />
      )}
    </div>
  );
};
