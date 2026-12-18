// 빌드 가이드 열람 화면 (/g/<guideId>) — 기존 PoB 워크스페이스(워커 0) + 우측 드래그 리사이즈 가이드 패널
// - 별도 모드가 아닌 기존 POB AGENT 상단 헤더·좌측 스탯 시트·5대 탭(패시브 트리/스킬·젬/장비·룬/전투 설정/계산·진단) 그대로에
//   우측 도킹형 가이드 패널을 열고 닫으며 마우스 드래그로 너비를 자유롭게 조절할 수 있다.
// - 스킬·장비·계산 탭은 기존 SkillsTab/ItemsTab/CalcsDiagnoseTab을 readOnly(워커 0)로 그대로 재사용한다.

import React, { Suspense, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckSquare,
  ChevronDown,
  Copy,
  ExternalLink,
  Eye,
  GitCompareArrows,
  GitFork,
  Heart,
  Layers,
  Lightbulb,
  Loader2,
  Maximize2,
  Minimize2,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Pencil,
  Play,
  ScrollText,
  ShieldAlert,
  ShieldCheck,
  Target,
  X,
} from "lucide-react";
import { formatApiError } from "../api";
import { PobLoadMask } from "../components/PobLoadMask";
import { GameBadge, GggDisclaimer } from "../components/BrandPrimitives";
import {
  getClassAccentRgb,
  getClassEmblem,
  getClassFallbackKo,
  resolveSkillElementTheme,
} from "../classEmblems";
import { PassiveTreeCanvas } from "../components/PassiveTreeCanvas";
import {
  PoeCalcsScaleIcon,
  PoeCombatSwordsIcon,
  PoeGearShieldIcon,
  PoePassiveTreeIcon,
  PoeSkillGemIcon,
} from "../components/PoeIcons";
import { preloadChunk } from "../chunkPreload";
import { SectionErrorBoundary } from "../components/SectionErrorBoundary";
import { lazyWithRecovery } from "../lazyWithRecovery";
import { ResourceError } from "../db/DbNotice";
import { useI18n } from "../i18n";
import { applyDocumentSeo } from "../seoMeta";
import { copyTextToClipboard, formatRelativeTime, type WorkspaceTabId } from "../sessionStorage";
import type { AuthStatus, GameId, GemEntry, SkillGroup, SlotEntry } from "../types";
import { guideApi, type GuideDetailResponse } from "./api";
import { useGuideDrawerWidth } from "./drawerResize";
import {
  GuideGemTooltip,
  GuideSlotTooltip,
  mainGroupGem,
  useGuideAssets,
  useGuideIndex,
  useGuideLanguage,
  useGuideTree,
} from "./GuideEntity";
import { GuideRichText, GuideVideo } from "./GuideRichText";
import { compareStages, stageLayout } from "./GuideStageViewer";
import {
  AscendancyKeystoneStrip,
  FaqSummaryAnchor,
  GuideSectionHeader,
  SkillLinkTreeModule,
  StageGearDiffStrip,
} from "./GuideVisualModules";
import { diffStageGear } from "./guideVisualDiff";
import {
  BuildVisualAnchor,
  LoadoutIconTile,
  ShowcaseArtStage,
  fmtCompactStat,
} from "./GuideVisuals";
import { guideDetailPath, guideListPath } from "./route";
import { snapshotToBuildState } from "./snapshotState";
import { GUIDE_RATING_FIELDS, formatGuideTag } from "./tags";
import type { GuideFocusTarget, GuideStage, GuideStageSnapshot } from "./types";
import "./guides.css";

export interface GuideReaderPageProps {
  guideId: string;
  onWorkspaceView: (workspace: string | null, tab: WorkspaceTabId) => void;
  params: URLSearchParams;
  auth: AuthStatus | null;
  accountBuildCount?: number;
  onNavigate: (url: string, replace?: boolean) => void;
  onGoHome: () => void;
  onOpenMyBuilds: () => void;
  onOpenForkedSession: (sessionId: string, editGuideId?: string) => void;
  onEditGuide?: (guideId: string) => void;
}

const NOOP = () => {};
const GUIDE_CHECKLIST_STORAGE_KEY = "pob_guide_checklist_v1";

// 가이드 열람 초기 화면은 패시브 트리이므로 스킬·장비·계산 탭은 클릭 또는 호버 시 지연 로드한다.
const loadReaderSkillsTab = () => import("../components/SkillsTab");
const loadReaderItemsTab = () => import("../components/ItemsTab");
const loadReaderCalcsTab = () => import("../components/ConfigCalcsTab");

const SkillsTab = lazyWithRecovery(() =>
  loadReaderSkillsTab().then((mod) => ({ default: mod.SkillsTab })),
);
const ItemsTab = lazyWithRecovery(() =>
  loadReaderItemsTab().then((mod) => ({ default: mod.ItemsTab })),
);
const CalcsDiagnoseTab = lazyWithRecovery(() =>
  loadReaderCalcsTab().then((mod) => ({ default: mod.CalcsDiagnoseTab })),
);

function loadGuideChecklistState(guideId: string): Record<string, boolean> {
  try {
    const raw = window.localStorage.getItem(`${GUIDE_CHECKLIST_STORAGE_KEY}:${guideId}`);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? (parsed as Record<string, boolean>) : {};
  } catch {
    return {};
  }
}

function fmtStat(val: unknown): string {
  if (val === undefined || val === null) return "-";
  if (typeof val !== "number" || !Number.isFinite(val)) return String(val);
  if (Math.abs(val) >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`;
  if (Math.abs(val) >= 10_000) return Math.round(val).toLocaleString();
  if (Math.abs(val) >= 100) return Math.round(val).toLocaleString();
  return Number.isInteger(val) ? String(val) : val.toFixed(1);
}

function fmtInt(val: unknown): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "-";
  return Math.round(val).toLocaleString();
}

// http/https 외부 출처 URL만 안전하게 허용해 javascript: 등 스킴 주입을 차단한다.
function resolveSafeHttpUrl(raw?: string | null): { href: string; host: string } | null {
  const trimmed = (raw ?? "").trim();
  if (!trimmed || !/^https?:\/\//i.test(trimmed)) return null;
  try {
    const parsed = new URL(trimmed);
    if ((parsed.protocol !== "http:" && parsed.protocol !== "https:") || !parsed.hostname) {
      return null;
    }
    return { href: parsed.toString(), host: parsed.hostname.replace(/^www\./, "") };
  } catch {
    return null;
  }
}

export default function GuideReaderPage({
  guideId,
  onWorkspaceView,
  params,
  auth,
  onNavigate,
  onOpenForkedSession,
  onEditGuide,
}: GuideReaderPageProps) {
  const { isKo, lang, t } = useI18n();
  const [detail, setDetail] = useState<GuideDetailResponse | null>(null);
  // 상세 응답으로 현재 guideId의 게임이 확정되기 전에는 사전·키워드·에셋 요청을 보류한다.
  const resolvedGame: GameId | null =
    detail?.guide.guideId === guideId ? detail.guide.game : null;
  const { translateClass, translateGem, translateItemName } = useGuideLanguage(resolvedGame);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // PoB 워크스페이스와 동일한 탭·좌측 스탯 시트·우측 접이식 가이드 패널 상태
  const [activeTab, setActiveTab] = useState<WorkspaceTabId>("tree");
  // 모바일·태블릿(<=1100px)에서도 첫 진입 시 가이드 개요·단계 본문이 먼저 보이도록 기본 펼침 상태로 연다.
  const [guidePanelOpen, setGuidePanelOpen] = useState<boolean>(true);
  const {
    width: drawerWidth,
    dragging: drawerDragging,
    isWide: guidePanelWide,
    toggleWide: toggleGuidePanelWide,
    resetWidth: resetGuidePanelWidth,
    handleResizePointerDown,
  } = useGuideDrawerWidth();
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() =>
    typeof window !== "undefined" && window.innerWidth < 1560,
  );
  const [mobileStatsOpen, setMobileStatsOpen] = useState(false);

  const [activeStageId, setActiveStageId] = useState<string>("");
  const [comparePrevious, setComparePrevious] = useState(false);
  const [pendingItemSlot, setPendingItemSlot] = useState<string | null>(null);
  const [pendingSkillGroup, setPendingSkillGroup] = useState<number | null>(null);
  const [treeHighlight, setTreeHighlight] = useState<{ ids: number[]; seq: number } | null>(null);

  const [liking, setLiking] = useState(false);
  const [forking, setForking] = useState(false);
  const [forkError, setForkError] = useState<string | null>(null);
  const [copiedLink, setCopiedLink] = useState(false);
  const [returnedFromMobileGuide, setReturnedFromMobileGuide] = useState(false);
  const [checkedItems, setCheckedItems] = useState<Record<string, boolean>>(() =>
    loadGuideChecklistState(guideId),
  );

  useEffect(() => {
    setCheckedItems(loadGuideChecklistState(guideId));
  }, [guideId]);

  const toggleChecklistItem = (stageId: string, itemIdx: number) => {
    const key = `${stageId}:${itemIdx}`;
    setCheckedItems((prev) => {
      const next = { ...prev, [key]: !prev[key] };
      try {
        window.localStorage.setItem(
          `${GUIDE_CHECKLIST_STORAGE_KEY}:${guideId}`,
          JSON.stringify(next),
        );
      } catch {
        // 프라이빗 모드 등 저장 불가 환경에서는 현재 세션 상태만 유지
      }
      return next;
    });
  };

  const drawerScrollRef = useRef<HTMLDivElement>(null);
  const savedDrawerScrollRef = useRef(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setForkError(null);
    guideApi
      .get(guideId, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setDetail(res);
        setLoading(false);

        const stages = res.guide.document.stages ?? [];
        const queryStage = params.get("stage");
        const hashMatch = /^#stage-(.+)$/.exec(window.location.hash || "");
        const requested = queryStage || (hashMatch ? decodeURIComponent(hashMatch[1]) : "");
        const found = stages.find((s) => s.stageId === requested);
        setActiveStageId(found ? found.stageId : (stages[0]?.stageId ?? ""));
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError(formatApiError(err, isKo));
        setLoading(false);
      });
    return () => controller.abort();
  }, [guideId, isKo]);

  const guide = detail?.guide.guideId === guideId ? detail.guide : null;
  const doc = guide?.document ?? null;
  const stages: GuideStage[] = doc?.stages ?? [];

  useEffect(() => {
    if (!loading && !error && doc) onWorkspaceView(`guide:${guideId}`, activeTab);
  }, [loading, error, doc, guideId, activeTab, onWorkspaceView]);
  useEffect(() => () => onWorkspaceView(null, "tree"), [guideId, onWorkspaceView]);

  // 가이드 상세(/g/<id>)는 단일 정규 URL 정책(guides_api.py)을 따르며 이전 경로의 hreflang="ja" 잔류를 제거한다.
  useEffect(() => {
    const title = guide?.title
      ? `${guide.title} — POB AGENT`
      : isKo
        ? "빌드 가이드 — POB AGENT"
        : lang === "ja"
          ? "ビルドガイド — POB AGENT"
          : "Build Guide — POB AGENT";
    const description =
      guide?.subtitle?.trim() ||
      (isKo
        ? "PoB 기반 단계별 패시브 트리·스킬 젬·장비 빌드 가이드"
        : lang === "ja"
          ? "PoBベースの段階別パッシブツリー・スキルジェム・装備ビルドガイド"
          : "Interactive PoB-backed build guide with stage-by-stage tree, gems, and gear.");
    applyDocumentSeo({
      title,
      description,
      canonicalPath: `/g/${guideId}`,
      lang,
      availableSeoLocales: ["en"],
    });
  }, [guideId, guide?.title, guide?.subtitle, isKo, lang]);

  const activeStageIndex = useMemo(() => {
    if (stages.length === 0) return -1;
    const idx = stages.findIndex((s) => s.stageId === activeStageId);
    return idx >= 0 ? idx : 0;
  }, [stages, activeStageId]);

  const activeStage: GuideStage | null = activeStageIndex >= 0 ? stages[activeStageIndex] : null;
  const activeSnapshot: GuideStageSnapshot | null =
    activeStage?.snapshotId && doc?.snapshots ? doc.snapshots[activeStage.snapshotId] ?? null : null;

  const { previousSnapshot, previousStageTitle } = useMemo(() => {
    if (!doc || activeStageIndex <= 0) {
      return { previousSnapshot: null as GuideStageSnapshot | null, previousStageTitle: undefined as string | undefined };
    }
    for (let i = activeStageIndex - 1; i >= 0; i -= 1) {
      const snapId = stages[i]?.snapshotId;
      if (snapId && doc.snapshots[snapId]) {
        return { previousSnapshot: doc.snapshots[snapId], previousStageTitle: stages[i]?.title };
      }
    }
    return { previousSnapshot: null as GuideStageSnapshot | null, previousStageTitle: undefined as string | undefined };
  }, [doc, stages, activeStageIndex]);

  const stageLeadGearIcon = useMemo(() => {
    const diffs = diffStageGear(activeSnapshot, previousSnapshot);
    return diffs[0]?.afterSlot.item?.iconUrl ?? null;
  }, [activeSnapshot, previousSnapshot]);

  const faqHasDbRef = useMemo(
    () => Boolean(doc?.faq?.some((row) => /\[\[\s*(?:item|gem|socketable)\s*:/i.test(row.a))),
    [doc?.faq],
  );
  const faqDbIndex = useGuideIndex(resolvedGame, Boolean(guide && faqHasDbRef));

  // 기존 PoB SkillsTab·ItemsTab·CalcsDiagnoseTab(readOnly)에 넘길 BuildState 어댑터
  const syntheticBuildState = useMemo(
    () =>
      guide && activeSnapshot
        ? snapshotToBuildState(guide.guideId, guide.title, activeSnapshot)
        : null,
    [guide, activeSnapshot],
  );

  // 워커-0 정적 트리 레이아웃 및 어센던시 아트워크 에셋 로드 (캡처 시점 보존 트리 버전 사용)
  const treeResource = useGuideTree(
    resolvedGame,
    guide?.guideId,
    activeSnapshot?.treeVersion,
  );
  const heroTreeVersion =
    activeSnapshot?.treeVersion || (resolvedGame === "poe2" ? "1_0" : resolvedGame === "poe1" ? "3_30" : undefined);
  const heroAssets = useGuideAssets(resolvedGame, resolvedGame ? heroTreeVersion : undefined);

  // 현재 선택된 단계 스냅샷 기준으로 주력 젬·보조 젬·핵심 고유 장비를 직접 추출한다 (추가 API 호출 0)
  const activeStageVisual = useMemo(() => {
    const groups = activeSnapshot?.skills?.groups ?? [];
    const mainIdx = activeSnapshot?.skills?.mainSocketGroup;
    let mainGroup: SkillGroup | undefined = groups.find((g) => g.index === mainIdx);
    if (!mainGroup) {
      mainGroup = groups.find((g) => g.enabled && g.gems.some((gm) => !gm.support)) ?? groups[0];
    }
    const mainGem: GemEntry | undefined = mainGroup ? mainGroupGem(mainGroup) : undefined;
    const supports: GemEntry[] = [];
    if (mainGroup) {
      for (const gm of mainGroup.gems) {
        if (gm === mainGem || !gm.enabled || !gm.support || !gm.iconUrl) continue;
        supports.push(gm);
        if (supports.length >= 4) break;
      }
    }
    const uniques: SlotEntry[] = [];
    const seenUniques = new Set<string>();
    for (const slot of activeSnapshot?.slots ?? []) {
      const item = slot.item;
      if (!item || !item.iconUrl) continue;
      if ((item.rarity || "").toLowerCase() !== "unique") continue;
      const key = (item.title || item.name || "").trim().toLowerCase();
      if (!key || seenUniques.has(key)) continue;
      seenUniques.add(key);
      uniques.push(slot);
      if (uniques.length >= 4) break;
    }
    const tagList = mainGem?.tooltip?.tagString
      ? mainGem.tooltip.tagString.split(",").map((s) => s.trim()).filter(Boolean)
      : undefined;
    return { mainGroup, mainGem, supports, uniques, tagList };
  }, [activeSnapshot]);

  const stageDiff = useMemo(
    () => (activeSnapshot ? compareStages(activeSnapshot, previousSnapshot) : null),
    [activeSnapshot, previousSnapshot],
  );
  const diffOverlay = comparePrevious ? stageDiff : null;
  // 비교가 켜지고 유효한 diff가 있을 때만 이전 단계 클러스터 노드를 레이아웃에 병합한다.
  const showPrevious = diffOverlay ? previousSnapshot : null;
  const effectiveLayout = useMemo(
    () =>
      treeResource.data && activeSnapshot
        ? stageLayout(treeResource.data, activeSnapshot, showPrevious)
        : null,
    [treeResource.data, activeSnapshot, showPrevious],
  );

  const handleSelectStage = (stageId: string) => {
    setActiveStageId(stageId);
    setTreeHighlight(null);
    const nextParams = new URLSearchParams(params.toString());
    nextParams.set("stage", stageId);
    window.history.replaceState(
      window.history.state,
      "",
      `${guideDetailPath(guideId, nextParams)}#stage-${encodeURIComponent(stageId)}`,
    );
  };

  const handleToggleGuidePanel = (nextOpen?: boolean) => {
    const target = nextOpen !== undefined ? nextOpen : !guidePanelOpen;
    if (target) {
      setMobileStatsOpen(false);
      setReturnedFromMobileGuide(false);
      if (typeof window !== "undefined" && window.innerWidth < 1560) {
        setSidebarCollapsed(true);
      }
    } else if (typeof window !== "undefined" && window.innerWidth >= 1100) {
      // 우측 가이드 패널을 닫으면 일반 PoB 뷰처럼 좌측 스탯 시트를 자동으로 펼쳐 표시
      setSidebarCollapsed(false);
    }
    setGuidePanelOpen(target);
    if (target && savedDrawerScrollRef.current > 0) {
      const y = savedDrawerScrollRef.current;
      window.requestAnimationFrame(() => {
        if (drawerScrollRef.current) drawerScrollRef.current.scrollTop = y;
      });
    }
  };

  const handleFocusEntity = (target: GuideFocusTarget) => {
    if (
      (target.kind === "slot" || target.kind === "skill") &&
      target.stageId !== activeStage?.stageId
    ) {
      handleSelectStage(target.stageId);
    }

    if (target.kind === "passive") {
      setActiveTab("tree");
      setTreeHighlight({ ids: [target.nodeId], seq: Date.now() });
    } else if (target.kind === "slot") {
      setPendingItemSlot(target.slotName);
      setActiveTab("items");
    } else if (target.kind === "skill") {
      setPendingSkillGroup(target.groupIndex);
      setActiveTab("skills");
    }

    if (typeof window !== "undefined" && window.innerWidth <= 1100) {
      savedDrawerScrollRef.current = drawerScrollRef.current?.scrollTop ?? 0;
      setGuidePanelOpen(false);
      setReturnedFromMobileGuide(true);
    }
  };

  const handleToggleLike = async () => {
    if (!guide || liking) return;
    setLiking(true);
    try {
      const res = await guideApi.toggleLike(guide.guideId);
      setDetail((prev) =>
        prev
          ? {
              ...prev,
              guide: {
                ...prev.guide,
                likes: res.likes,
                likedByMe: res.liked,
              },
            }
          : prev,
      );
    } catch {
      // 추천 토글 실패는 조용히 무시
    } finally {
      setLiking(false);
    }
  };

  const handleForkCurrentStage = async (openEditor = false) => {
    if (!guide || !activeStage || forking) return;
    setForking(true);
    setForkError(null);
    try {
      const res = await guideApi.forkStage(guide.guideId, activeStage.stageId);
      onOpenForkedSession(res.sessionId, openEditor ? guide.guideId : undefined);
    } catch (err) {
      setForkError(formatApiError(err, isKo));
    } finally {
      setForking(false);
    }
  };

  const handleCopyGuideLink = async () => {
    const url = activeStage
      ? `${window.location.origin}${guideDetailPath(guideId)}?stage=${encodeURIComponent(activeStage.stageId)}`
      : `${window.location.origin}${guideDetailPath(guideId)}`;
    const ok = await copyTextToClipboard(url);
    if (ok) {
      setCopiedLink(true);
      window.setTimeout(() => setCopiedLink(false), 1800);
    }
  };

  if (loading) {
    return (
      <div className="gd-reader-root">
        <PobLoadMask
          variant="fullscreen"
          label={t("가이드와 빌드 스냅샷을 불러오는 중…", "Loading build guide…")}
        />
      </div>
    );
  }

  if (error || !guide || !doc) {
    return (
      <div className="gd-reader-root">
        <div className="gd-dir-shell" style={{ paddingTop: 40 }}>
          <div className="gd-empty-box">
            <AlertTriangle size={26} color="#e06c6c" />
            <h2>{t("가이드를 열 수 없습니다.", "Unable to load guide.")}</h2>
            <p>{error || t("삭제되었거나 비공개 상태인 가이드입니다.", "This guide may be private or deleted.")}</p>
            <button type="button" className="gd-btn-primary" onClick={() => onNavigate("/guides")}>
              <ArrowLeft size={14} />
              <span>{t("가이드 목록으로 돌아가기", "Back to Guides")}</span>
            </button>
          </div>
        </div>
      </div>
    );
  }

  const stats = activeSnapshot?.stats ?? {};
  const primaryDpsVal =
    Number(stats.FullDPS ?? 0) > 0
      ? stats.FullDPS
      : (stats.CombinedDPS ?? stats.TotalDPS ?? guide.keyStats?.dps);
  const primaryDpsLabel = Number(stats.FullDPS ?? 0) > 0 ? "FULL DPS" : "COMBINED DPS";
  const ehpVal = stats.TotalEHP ?? guide.keyStats?.ehp;
  const lifeVal = stats.Life ?? guide.keyStats?.life;
  const esVal = stats.EnergyShield ?? guide.keyStats?.es;
  const manaVal = stats.Mana;
  const spiritVal = stats.Spirit;
  const fireRes = Number(stats.FireResist ?? 0);
  const coldRes = Number(stats.ColdResist ?? 0);
  const lightRes = Number(stats.LightningResist ?? 0);
  const chaosRes = Number(stats.ChaosResist ?? 0);
  const hasResistStats =
    stats.FireResist !== undefined ||
    stats.ColdResist !== undefined ||
    stats.LightningResist !== undefined ||
    stats.ChaosResist !== undefined;

  const snapClass = activeSnapshot?.className || guide.className;
  // 스냅샷이 있는 단계에서는 해당 단계의 실제 전직 여부를 그대로 반영한다(초반 미전직 단계에 엔드게임 전직 강제 표시 금지).
  const snapAsc = activeSnapshot
    ? (activeSnapshot.ascendancy && activeSnapshot.ascendancy !== "None" ? activeSnapshot.ascendancy : "")
    : (guide.ascendancy && guide.ascendancy !== "None" ? guide.ascendancy : "");
  const resolveClassText = (raw: string) => {
    if (!raw) return "";
    const tr = translateClass(guide.game, raw).text;
    return isKo && tr === raw ? getClassFallbackKo(raw) : tr;
  };
  const classLabel = resolveClassText(snapClass);
  const ascLabel = snapAsc ? resolveClassText(snapAsc) : classLabel;
  const heroMainSkillRaw =
    activeSnapshot?.mainSkill || activeStageVisual.mainGem?.name || guide.mainSkill || "";
  const mainSkillLabel = heroMainSkillRaw ? translateGem(guide.game, heroMainSkillRaw).text : "";
  const heroElementTheme = resolveSkillElementTheme(activeStageVisual.tagList, heroMainSkillRaw);
  const heroAccentRgb = getClassAccentRgb(snapClass);
  const heroMainSkillIcon = activeStageVisual.mainGem?.iconUrl ?? guide.mainSkillIcon ?? null;
  const classEmblemUrl = getClassEmblem(guide.game, snapClass);

  // 히어로 핵심 수치는 선택된 단계의 실제 스냅샷 값만 표기한다(스냅샷 미연결 단계에서 엔드게임 수치 오표기 방지).
  const stageDpsRaw =
    activeSnapshot
      ? (Number(stats.FullDPS ?? 0) > 0 ? stats.FullDPS : (stats.CombinedDPS ?? stats.TotalDPS))
      : undefined;
  const prevStats = previousSnapshot?.stats;
  const prevDpsRaw = prevStats
    ? (Number(prevStats.FullDPS ?? 0) > 0 ? prevStats.FullDPS : (prevStats.CombinedDPS ?? prevStats.TotalDPS))
    : undefined;
  const dpsDeltaBadge = (() => {
    const cur = typeof stageDpsRaw === "number" ? stageDpsRaw : Number(stageDpsRaw);
    const prev = typeof prevDpsRaw === "number" ? prevDpsRaw : Number(prevDpsRaw);
    if (!Number.isFinite(cur) || !Number.isFinite(prev) || cur <= 0 || prev <= 0) return null;
    const ratio = cur / prev;
    if (Math.abs(ratio - 1) < 0.04) return null;
    if (ratio >= 2) return { text: `×${ratio.toFixed(1)}`, up: true };
    const pct = Math.round((ratio - 1) * 100);
    return { text: `${pct > 0 ? "+" : ""}${pct}%`, up: pct > 0 };
  })();
  const heroDpsText = activeSnapshot ? fmtCompactStat(stageDpsRaw, { allowZero: true }) : null;
  const heroEhpText = activeSnapshot ? fmtCompactStat(stats.TotalEHP, { allowZero: true }) : null;
  const heroLifeText = activeSnapshot ? fmtCompactStat(stats.Life, { allowZero: true }) : null;
  const heroEsText = activeSnapshot ? fmtCompactStat(stats.EnergyShield) : null;
  const hasHeroStageStats = Boolean(heroDpsText || heroEhpText || heroLifeText || heroEsText);
  const heroTimestamp = guide.publishedAt ?? guide.updatedAt;
  // 본인 가이드 열람 중 닉네임·프로필 이미지를 변경하면 새로고침 없이 작성자 배지에도 즉시 반영한다.
  const displayAuthorName = detail?.canEdit && auth?.user ? auth.user.name : guide.authorName;
  const displayAuthorAvatar =
    detail?.canEdit && auth?.user ? (auth.user.avatarUrl ?? null) : (guide.authorAvatarUrl ?? null);
  const authorInitial = (displayAuthorName || "U").trim().charAt(0).toUpperCase();
  const sourceAuthorText = (doc?.sourceAuthor ?? guide.sourceAuthor ?? "").trim();
  const safeSourceLink = resolveSafeHttpUrl(doc?.sourceUrl ?? guide.sourceUrl);
  const hasSourceCredit = Boolean(sourceAuthorText || safeSourceLink);
  // 저장된 가이드 스냅샷은 예전 형식일 수 있어 빠진 목록을 0으로 센다.
  const warningCount = activeSnapshot?.warnings?.length ?? 0;
  const configCount = activeSnapshot?.configSummary?.length ?? 0;
  const usedPassives = activeSnapshot?.tree?.allocatedIds?.length ?? 0;
  const budgetPassives = activeSnapshot?.tree?.points?.normalBudget ?? 122;
  const richTextContext = {
    game: guide.game,
    guideId: guide.guideId,
    stageId: activeStage?.stageId,
    snapshot: activeSnapshot,
    snapshots: doc.snapshots,
    stages: doc.stages,
    treeLayout: effectiveLayout,
    onFocusEntity: handleFocusEntity,
  };

  const backToGuidesUrl = guideListPath(
    guide.game === "poe1" ? new URLSearchParams({ game: "poe1" }) : undefined,
  );

  return (
    <div className="gd-reader-root">
      {/* 워크스페이스와 동일한 2단 컨텍스트 서브바 (38px) — 가이드 메타·단계 · 중앙 5대 PoB 탭 · 복사/공유 도구 */}
      <div className="topbar-unified is-subbar" role="toolbar" aria-label={t("가이드 뷰어 툴바", "Guide viewer toolbar")}>
        <div className="topbar-left">
          <button
            type="button"
            className="gd-subbar-back-btn"
            onClick={() => onNavigate(backToGuidesUrl)}
            title={t("가이드 목록으로 돌아가기", "Back to guides list")}
          >
            <ArrowLeft size={13} />
            <span>{t("목록", "Guides")}</span>
          </button>
          <span className="topbar-sep" aria-hidden="true" />
          <GameBadge game={guide.game} />
          <span className="topbar-build-name gd-reader-topbar-title" title={guide.title}>
            <span>{guide.title}</span>
          </span>
          {stages.length > 0 && (
            <select
              className="gd-topbar-stage-select"
              value={activeStage?.stageId ?? ""}
              onChange={(e) => handleSelectStage(e.target.value)}
              aria-label={t("가이드 단계 전환", "Select guide stage")}
              title={t("가이드 진행 단계 전환", "Switch guide progression stage")}
            >
              {stages.map((st, idx) => (
                <option key={st.stageId} value={st.stageId}>
                  {idx + 1}. {st.title}
                  {st.levelRange ? ` (${st.levelRange})` : ""}
                </option>
              ))}
            </select>
          )}
        </div>

        <nav className="topbar-nav" aria-label={t("워크스페이스 탭", "Workspace Tabs")}>
          <button
            type="button"
            className={`nav-tab ${activeTab === "tree" ? "active" : ""}`}
            onClick={() => setActiveTab("tree")}
          >
            <PoePassiveTreeIcon size={15} />
            <span>{t("패시브 트리", "Tree")}</span>
            {stageDiff && (
              <span
                className="nav-dot dot-good"
                title={t("이전 단계와 패시브 비교 가능", "Previous stage diff available")}
              />
            )}
          </button>
          <button
            type="button"
            className={`nav-tab ${activeTab === "skills" ? "active" : ""}`}
            onClick={() => setActiveTab("skills")}
            onMouseEnter={() => void preloadChunk(loadReaderSkillsTab)}
            onFocus={() => void preloadChunk(loadReaderSkillsTab)}
          >
            <PoeSkillGemIcon size={15} />
            <span>{t("스킬 · 젬", "Skills")}</span>
          </button>
          <button
            type="button"
            className={`nav-tab ${activeTab === "items" ? "active" : ""}`}
            onClick={() => setActiveTab("items")}
            onMouseEnter={() => void preloadChunk(loadReaderItemsTab)}
            onFocus={() => void preloadChunk(loadReaderItemsTab)}
          >
            <PoeGearShieldIcon size={15} />
            <span>{t("장비 · 룬", "Items")}</span>
          </button>
          <button
            type="button"
            className={`nav-tab ${activeTab === "config" ? "active" : ""}`}
            onClick={() => setActiveTab("config")}
          >
            <PoeCombatSwordsIcon size={15} />
            <span>{t("전투 설정", "Config")}</span>
            {configCount > 0 && <span className="nav-count">{configCount}</span>}
          </button>
          <button
            type="button"
            className={`nav-tab ${activeTab === "calcs" ? "active" : ""}`}
            onClick={() => setActiveTab("calcs")}
            onMouseEnter={() => void preloadChunk(loadReaderCalcsTab)}
            onFocus={() => void preloadChunk(loadReaderCalcsTab)}
          >
            <PoeCalcsScaleIcon size={15} />
            <span>{t("계산 · 진단", "Calcs")}</span>
            {warningCount > 0 && <span className="nav-dot dot-warn" />}
          </button>
        </nav>

        <div className="topbar-right">
          <button
            type="button"
            className={`btn btn-sm topbar-guide-btn gd-subbar-toggle-btn ${guidePanelOpen ? "btn-gold-active" : "btn-gold"}`}
            onClick={() => handleToggleGuidePanel()}
            aria-expanded={guidePanelOpen}
            title={
              guidePanelOpen
                ? t("우측 가이드 패널을 닫고 전체 PoB 뷰로 보기", "Hide right guide panel")
                : t("우측 빌드 가이드 패널 열기", "Open right guide panel")
            }
          >
            {guidePanelOpen ? <PanelRightClose size={14} /> : <PanelRightOpen size={14} />}
            <span className="gd-subbar-label-desktop">
              {guidePanelOpen ? t("가이드 닫기", "Hide Guide") : t("가이드 열기", "Open Guide")}
            </span>
            <span className="gd-subbar-label-mobile">{t("가이드", "Guide")}</span>
          </button>

          {activeStage && activeSnapshot?.hasCopyableXml && guide.visibility !== "draft" && (
            <button
              type="button"
              className="btn btn-sm btn-gold topbar-guide-btn gd-subbar-fork-btn"
              disabled={forking}
              onClick={() => void handleForkCurrentStage(false)}
              title={t(
                "현재 단계 빌드를 내 PoB 세션으로 복제해 바로 수정·계산합니다",
                "Copy this stage into an editable PoB session",
              )}
            >
              {forking ? <Loader2 size={13} className="spin" /> : <GitFork size={13} />}
              <span className="gd-subbar-label-desktop">{t("내 PoB로 복사", "Copy to PoB")}</span>
              <span className="gd-subbar-label-mobile">{t("PoB 복사", "Copy")}</span>
            </button>
          )}

          {detail?.canEdit && (
            <button
              type="button"
              className="topbar-icon-btn topbar-desktop-only"
              disabled={forking}
              title={t("가이드 편집", "Edit guide")}
              aria-label={t("가이드 편집", "Edit guide")}
              onClick={() => {
                if (onEditGuide) {
                  onEditGuide(guide.guideId);
                } else if (activeStage && activeSnapshot?.hasCopyableXml && guide.visibility !== "draft") {
                  void handleForkCurrentStage(true);
                }
              }}
            >
              <Pencil size={14} />
            </button>
          )}

          <div className="topbar-icon-group topbar-util-group gd-reader-util-group">
            <button
              type="button"
              className={`topbar-icon-btn gd-topbar-like-btn ${guide.likedByMe ? "is-liked" : ""}`}
              disabled={liking || Boolean(detail?.canEdit) || guide.visibility === "draft"}
              title={
                detail?.canEdit
                  ? t("작성자 본인의 가이드는 추천할 수 없습니다", "You cannot like your own guide")
                  : guide.visibility === "draft"
                    ? t("발행된 가이드만 추천할 수 있습니다", "Only published guides can be liked")
                    : t("이 가이드 추천하기", "Like this guide")
              }
              onClick={() => void handleToggleLike()}
              aria-pressed={guide.likedByMe}
            >
              <Heart size={13} fill={guide.likedByMe ? "currentColor" : "none"} />
              <span>{guide.likes.toLocaleString()}</span>
            </button>
            <button
              type="button"
              className={`topbar-icon-btn ${copiedLink ? "is-copied" : ""}`}
              title={copiedLink ? t("링크 복사됨", "Copied") : t("현재 단계 가이드 링크 복사", "Copy stage link")}
              aria-label={t("가이드 링크 복사", "Copy guide link")}
              onClick={() => void handleCopyGuideLink()}
            >
              {copiedLink ? <Check size={14} /> : <Copy size={14} />}
            </button>
          </div>
        </div>
      </div>

      {/* 모바일 전용 요약 스트립 */}
      <button
        type="button"
        className={`mobile-stats-strip ${mobileStatsOpen ? "is-open" : ""}`}
        aria-expanded={mobileStatsOpen}
        onClick={() => setMobileStatsOpen((v) => !v)}
      >
        <span className="mobile-stats-ident">
          <span className="sheet-level">Lv.{activeSnapshot?.level ?? 90}</span>
          <span className="mobile-stats-class">{ascLabel || classLabel}</span>
        </span>
        <span className="mobile-stats-metrics">
          <span className="mobile-stat-chip">
            <span className="k">DPS</span>
            <strong className="v gold">{fmtStat(primaryDpsVal)}</strong>
          </span>
          <span className="mobile-stat-chip">
            <span className="k">EHP</span>
            <strong className="v good">{fmtStat(ehpVal)}</strong>
          </span>
        </span>
      </button>

      {forkError && (
        <div className="workspace-error-strip" role="alert">
          <span>{forkError}</span>
          <button
            type="button"
            className="workspace-error-close"
            onClick={() => setForkError(null)}
          >
            ×
          </button>
        </div>
      )}

      {/* 기존 PoB 워크스페이스 + 우측 오버레이 리사이즈 가이드 패널 (드로어 폭 변경 시 PoB 크기 고정 유지) */}
      <div
        className="workspace"
        style={
          {
            "--guide-drawer-offset": guidePanelOpen ? `${drawerWidth}px` : "0px",
          } as React.CSSProperties
        }
      >
        {mobileStatsOpen && (
          <div
            className="mobile-sheet-backdrop mobile-stats-backdrop"
            onClick={() => setMobileStatsOpen(false)}
          />
        )}

        {/* 좌측 PoE 캐릭터 스탯 시트 */}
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
              <div className="sidebar-rail-metric" title={`${primaryDpsLabel}: ${fmtStat(primaryDpsVal)}`}>
                <span className="k">DPS</span>
                <span className="v gold">{fmtStat(primaryDpsVal)}</span>
              </div>
              <div className="sidebar-rail-metric" title={`Total EHP: ${fmtStat(ehpVal)}`}>
                <span className="k">EHP</span>
                <span className="v good">{fmtStat(ehpVal)}</span>
              </div>
              <button
                type="button"
                className={`sidebar-rail-status ${warningCount > 0 ? "is-warn" : "is-ok"}`}
                title={
                  warningCount > 0
                    ? t(`주의 ${warningCount}건 (클릭 시 계산·진단)`, `${warningCount} warnings`)
                    : t("스냅샷 정상", "Snapshot OK")
                }
                onClick={() => setActiveTab("calcs")}
              >
                {warningCount > 0 ? <ShieldAlert size={14} /> : <ShieldCheck size={14} />}
              </button>
              {activeSnapshot?.pobVersion && (
                <div className="sidebar-rail-version" title={`PoB v${activeSnapshot.pobVersion}`}>
                  v{activeSnapshot.pobVersion}
                </div>
              )}
            </div>
          ) : (
            <>
              <div className="sheet-identity">
                <div className="sheet-identity-top">
                  <div className="sheet-identity-text">
                    <span className="sheet-level">Lv.{activeSnapshot?.level ?? 90}</span>
                    <span className="sheet-asc">{ascLabel || classLabel}</span>
                    {ascLabel && classLabel && ascLabel !== classLabel && (
                      <span className="sheet-base-cls">{classLabel}</span>
                    )}
                  </div>
                  <button
                    type="button"
                    className="sidebar-collapse-btn sidebar-desktop-collapse"
                    title={t("스탯 시트 접기", "Collapse Stat Sheet")}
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
                {activeStage && (
                  <button
                    type="button"
                    className={`sheet-health-strip ${warningCount > 0 ? "is-warn" : "is-ok"}`}
                    onClick={() => setActiveTab("calcs")}
                    title={t("클릭하여 계산·진단 보기", "View snapshot stats & warnings")}
                  >
                    <Layers size={12} />
                    <span>
                      {activeStage.title}
                      {activeStage.levelRange ? ` · ${activeStage.levelRange}` : ""}
                    </span>
                  </button>
                )}
              </div>

              <div className="sheet-hero-grid">
                <div className="sheet-hero-tile">
                  <div className="sheet-hero-head">
                    <span className="sheet-hero-label">{primaryDpsLabel}</span>
                  </div>
                  <strong className="sheet-hero-val is-gold">{fmtStat(primaryDpsVal)}</strong>
                  <span className="sheet-hero-sub" title={mainSkillLabel}>
                    {mainSkillLabel || t("스킬 미지정", "No main skill")}
                  </span>
                </div>
                <div className="sheet-hero-tile">
                  <span className="sheet-hero-label">Total EHP</span>
                  <strong className="sheet-hero-val is-good">{fmtStat(ehpVal)}</strong>
                  <span className="sheet-hero-sub">{t("(유효체력)", "(Effective HP)")}</span>
                </div>
              </div>

              <div className="sheet-section">
                <div className="sheet-section-title">{t("자원 풀", "Resource Pools")}</div>
                <div className="res-gauge">
                  <div className="res-gauge-head">
                    <span className="k">{t("생명력", "Life")}</span>
                    <span className="v" style={{ color: "var(--life)" }}>
                      {fmtInt(lifeVal)}
                    </span>
                  </div>
                  <div className="res-gauge-track">
                    <div className="res-gauge-fill fill-life" style={{ width: "100%" }} />
                  </div>
                </div>
                {esVal !== undefined && Number(esVal) > 0 && (
                  <div className="res-gauge">
                    <div className="res-gauge-head">
                      <span className="k">{t("에너지 보호막", "Energy Shield")}</span>
                      <span className="v" style={{ color: "var(--es)" }}>
                        {fmtInt(esVal)}
                      </span>
                    </div>
                    <div className="res-gauge-track">
                      <div className="res-gauge-fill fill-es" style={{ width: "100%" }} />
                    </div>
                  </div>
                )}
                {manaVal !== undefined && Number(manaVal) > 0 && (
                  <div className="res-gauge">
                    <div className="res-gauge-head">
                      <span className="k">{t("마나", "Mana")}</span>
                      <span className="v" style={{ color: "var(--mana)" }}>
                        {fmtInt(manaVal)}
                      </span>
                    </div>
                    <div className="res-gauge-track">
                      <div className="res-gauge-fill fill-mana" style={{ width: "100%" }} />
                    </div>
                  </div>
                )}
                {spiritVal !== undefined && Number(spiritVal) > 0 && (
                  <div className="res-gauge">
                    <div className="res-gauge-head">
                      <span className="k">{t("정신력 (Spirit)", "Spirit")}</span>
                      <span className="v" style={{ color: "var(--spirit)" }}>
                        {fmtInt(spiritVal)}
                      </span>
                    </div>
                    <div className="res-gauge-track">
                      <div className="res-gauge-fill fill-spirit" style={{ width: "100%" }} />
                    </div>
                  </div>
                )}
              </div>

              {hasResistStats && (
                <div className="sheet-section">
                  <div className="sheet-section-title">{t("저항 & 전투 수치", "Resists & Combat")}</div>
                  <div className="resist-bar">
                    <div
                      className={`resist-chip ${fireRes < 75 ? "is-uncapped" : ""}`}
                      style={{ color: "var(--fire)" }}
                      title={t("화염 저항", "Fire Resist")}
                    >
                      {Math.round(fireRes)}%
                    </div>
                    <div
                      className={`resist-chip ${coldRes < 75 ? "is-uncapped" : ""}`}
                      style={{ color: "var(--cold)" }}
                      title={t("냉기 저항", "Cold Resist")}
                    >
                      {Math.round(coldRes)}%
                    </div>
                    <div
                      className={`resist-chip ${lightRes < 75 ? "is-uncapped" : ""}`}
                      style={{ color: "var(--lightning)" }}
                      title={t("번개 저항", "Lightning Resist")}
                    >
                      {Math.round(lightRes)}%
                    </div>
                    <div
                      className={`resist-chip ${chaosRes < 0 ? "is-uncapped" : ""}`}
                      style={{ color: "var(--chaos)" }}
                      title={t("카오스 저항", "Chaos Resist")}
                    >
                      {Math.round(chaosRes)}%
                    </div>
                  </div>
                </div>
              )}

              <div className="sheet-section">
                <div className="sheet-section-title">{t("패시브 포인트", "Passive Points")}</div>
                <div className="sheet-mini-row">
                  <span className="k">{t("할당 노드", "Allocated")}</span>
                  <span className="v">
                    {usedPassives}/{budgetPassives}
                  </span>
                </div>
              </div>

              <div className="sidebar-footer-meta">
                {activeSnapshot?.pobVersion && (
                  <div className="sidebar-pob-version">
                    {guide.game === "poe2" ? "PoB 2" : "PoB 1"} v{activeSnapshot.pobVersion}
                    {activeSnapshot.treeVersion
                      ? ` · ${activeSnapshot.treeVersion.replace(/_/g, ".")}`
                      : ""}
                  </div>
                )}
                <GggDisclaimer className="sidebar-ggg-disclaimer" />
              </div>
            </>
          )}
        </aside>

        {/* 중앙 PoB 메인 영역 — 패시브 트리·스킬·장비·설정·계산 모두 기존 PoB UI 그대로 (readOnly, 워커 0) */}
        <main className="main-area gd-reader-main">
          {!activeSnapshot || !syntheticBuildState ? (
            <div className="gd-dir-shell" style={{ paddingTop: 40 }}>
              <div className="gd-empty-box">
                <Layers size={24} className="gd-empty-icon" />
                <h2>{t("이 단계에는 캡처된 빌드 스냅샷이 없습니다.", "No build snapshot in this stage.")}</h2>
                <p>
                  {t(
                    "상단 단계 선택기 또는 우측 가이드 패널에서 다른 단계를 선택해 보세요.",
                    "Pick another stage from the top selector or guide panel.",
                  )}
                </p>
              </div>
            </div>
          ) : (
            <>
              {/* 1. 패시브 트리 탭 (풀블리드 캔버스 + 상단 단계 비교 HUD) */}
              <div
                className="tab-body no-pad gd-reader-tree-wrap"
                hidden={activeTab !== "tree"}
                style={activeTab === "tree" ? undefined : { display: "none" }}
              >
                {treeResource.error != null && (
                  <div style={{ padding: 16 }}>
                    <ResourceError cause={treeResource.error} retry={treeResource.retry} />
                  </div>
                )}
                {treeResource.loading && !effectiveLayout && (
                  <PobLoadMask
                    variant="section"
                    label={t("패시브 트리 불러오는 중…", "Loading passive tree…")}
                  />
                )}
                {effectiveLayout && (
                  <PassiveTreeCanvas
                    key={guide.guideId}
                    readOnly
                    visible={activeTab === "tree"}
                    layout={effectiveLayout}
                    allocatedIds={activeSnapshot.tree?.allocatedIds ?? []}
                    slots={activeSnapshot.slots ?? []}
                    selectedClass={activeSnapshot.className}
                    selectedAscendancy={activeSnapshot.ascendancy}
                    secondaryAscendancy={activeSnapshot.bloodline}
                    level={activeSnapshot.level}
                    treePoints={activeSnapshot.tree?.points}
                    weaponSets={activeSnapshot.tree?.weaponSets}
                    dormantWeaponSets={activeSnapshot.tree?.dormantWeaponSets}
                    activeWeaponSet={activeSnapshot.tree?.activeWeaponSet}
                    weaponSetCount={activeSnapshot.tree?.weaponSetCount}
                    attributeChoices={activeSnapshot.tree?.attributeChoices}
                    variantChoices={activeSnapshot.tree?.variantChoices}
                    masterySelections={activeSnapshot.tree?.masterySelections}
                    modifiedNodeOverrides={activeSnapshot.tree?.modifiedNodes}
                    sinOverlay={diffOverlay}
                    sinHighlight={treeHighlight}
                    onClearSinHighlight={() => setTreeHighlight(null)}
                  />
                )}

                {stageDiff && (
                  <div className="tree-diff-hud-wrap">
                    <div className="tree-diff-hud gd-tree-compare-hud">
                      <button
                        type="button"
                        className={`hud-chip ${comparePrevious ? "active is-overlay-on" : ""}`}
                        aria-pressed={comparePrevious}
                        onClick={() => setComparePrevious((v) => !v)}
                        title={t(
                          "이전 단계 대비 추가(녹색)·회수(적색)된 패시브 노드와 연결선을 색상으로 표시",
                          "Recolor nodes and paths added (green) and refunded (red) since previous stage",
                        )}
                      >
                        <GitCompareArrows size={13} />
                        <span>{t("이전 단계 비교", "Compare Prev")}</span>
                        <span className="diff-add">+{stageDiff.addIds.length}</span>
                        <span className="diff-rem">−{stageDiff.refundIds.length}</span>
                      </button>
                      {comparePrevious && (
                        <div className="gd-diff-legend" aria-label={t("단계 비교 색상 범례", "Stage comparison legend")}>
                          <span className="gd-diff-legend-item is-kept">
                            <i aria-hidden="true" />
                            {t("유지", "Kept")}
                          </span>
                          <span className="gd-diff-legend-item is-added">
                            <i aria-hidden="true" />
                            {t("추가", "Added")}
                          </span>
                          <span className="gd-diff-legend-item is-refunded">
                            <i aria-hidden="true" />
                            {t("회수", "Removed")}
                          </span>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>

              {/* 2~5. 기존 PoB 스킬·장비·전투설정·계산 탭 그대로 재사용 (readOnly · 워커 0) */}
              {activeTab !== "tree" && (
                <div className="tab-body">
                  <SectionErrorBoundary name="guide-reader-tab" resetKey={activeTab}>
                    <Suspense
                      fallback={
                        <PobLoadMask
                          variant="section"
                          label={t("탭 화면을 불러오는 중…", "Loading tab…")}
                        />
                      }
                    >
                      {activeTab === "skills" && (
                        <SkillsTab
                          visible
                          readOnly
                          state={syntheticBuildState}
                          catalogue={null}
                          busy={false}
                          initialGroupIndex={pendingSkillGroup}
                          onConsumeInitialGroup={() => setPendingSkillGroup(null)}
                          onUpdateSkills={NOOP}
                          onPatchGem={NOOP}
                        />
                      )}

                      {activeTab === "items" && (
                        <ItemsTab
                          visible
                          readOnly
                          state={syntheticBuildState}
                          busy={false}
                          initialSlot={pendingItemSlot}
                          onConsumeInitialSlot={() => setPendingItemSlot(null)}
                          onFocusTreeNode={(nodeId) => {
                            setActiveTab("tree");
                            setTreeHighlight({ ids: [nodeId], seq: Date.now() });
                          }}
                          onRefreshState={NOOP}
                          onError={NOOP}
                        />
                      )}

                      {activeTab === "config" && (
                        <div className="gd-section-card" style={{ maxWidth: 820, margin: "0 auto" }}>
                          <h2 className="gd-section-title">
                            <PoeCombatSwordsIcon size={16} />
                            <span>{t("스냅샷 전투 설정 (읽기 전용)", "Snapshot Config (Read-Only)")}</span>
                          </h2>
                          <p style={{ margin: 0, fontSize: 12.5, color: "#9e9586" }}>
                            {t(
                              "가이드 발행 시 계산에 반영된 전투 조건입니다. 직접 조건을 바꿔 보려면 상단의 [내 PoB로 복사]를 눌러 편집 세션을 여세요.",
                              "Combat conditions active when this stage was captured. Click [Copy to PoB] to modify and recalculate.",
                            )}
                          </p>
                          {activeSnapshot.configSummary.length > 0 ? (
                            <ul className="gd-checklist">
                              {activeSnapshot.configSummary.map((line, idx) => (
                                <li key={idx}>
                                  <Check size={13} className="gd-checklist-icon" />
                                  <span>{line}</span>
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <div style={{ color: "#9e9586", fontSize: 13 }}>
                              {t("기본 전투 설정이 적용된 스냅샷입니다.", "Default combat configuration applied.")}
                            </div>
                          )}
                        </div>
                      )}

                      {activeTab === "calcs" && (
                        <CalcsDiagnoseTab state={syntheticBuildState} readOnly />
                      )}
                    </Suspense>
                  </SectionErrorBoundary>
                </div>
              )}
            </>
          )}

          {/* 우측 가이드 패널이 닫혀 있을 때 PoB 뷰 우측 가장자리에서 1클릭 재개방 탭 */}
          {!guidePanelOpen && (
            <button
              type="button"
              className="gd-reopen-rail-btn"
              onClick={() => handleToggleGuidePanel(true)}
              title={t("우측 빌드 가이드 패널 펼치기", "Open Guide Panel")}
            >
              <ScrollText size={14} />
              <span>
                {returnedFromMobileGuide
                  ? t("가이드로 돌아가기", "Back to Guide")
                  : t("가이드 열기", "Guide")}
              </span>
            </button>
          )}
        </main>

        {/* 우측 접이식 · 드래그 크기조절 빌드 가이드 패널 */}
        {guidePanelOpen && (
          <aside
            className={`gd-drawer gd-reader-drawer ${drawerDragging ? "is-resizing" : ""}`}
            style={{ width: `${drawerWidth}px` }}
            aria-label={t("빌드 가이드 패널", "Build guide panel")}
          >
            {/* 왼쪽 경계 마우스 드래그 크기조절 핸들 (더블클릭 시 기본 폭 복원) */}
            <div
              className="gd-drawer-resizer"
              role="separator"
              aria-orientation="vertical"
              aria-label={t("가이드 패널 너비 조절", "Resize guide panel")}
              title={t("좌우로 드래그해 크기 조절 (더블클릭: 기본 폭)", "Drag to resize (double-click to reset)")}
              onPointerDown={handleResizePointerDown}
              onDoubleClick={resetGuidePanelWidth}
            />

            <header className="gd-drawer-head">
              <div className="gd-drawer-head-left">
                <ScrollText size={16} color="#d6b67c" aria-hidden="true" />
                <span className="gd-drawer-title">{t("빌드 가이드", "Build Guide")}</span>
                {guide.patchVersion && <span className="gd-patch-badge">{guide.patchVersion}</span>}
              </div>
              <div className="gd-drawer-head-actions">
                {activeStage && activeSnapshot?.hasCopyableXml && guide.visibility !== "draft" && (
                  <button
                    type="button"
                    className="btn btn-sm btn-gold gd-drawer-fork-btn"
                    disabled={forking}
                    onClick={() => void handleForkCurrentStage(false)}
                    title={t(
                      "현재 단계 빌드를 내 PoB 세션으로 복제해 바로 수정·계산합니다",
                      "Copy this stage into an editable PoB session",
                    )}
                  >
                    {forking ? <Loader2 size={12} className="spin" /> : <GitFork size={12} />}
                    <span className="gd-subbar-label-desktop">{t("내 PoB로 복사", "Copy to PoB")}</span>
                    <span className="gd-subbar-label-mobile">{t("PoB 복사", "Copy")}</span>
                  </button>
                )}
                <button
                  type="button"
                  className={`gd-icon-btn gd-drawer-mobile-like gd-drawer-mobile-only ${guide.likedByMe ? "is-liked" : ""}`}
                  disabled={liking || Boolean(detail?.canEdit) || guide.visibility === "draft"}
                  title={
                    detail?.canEdit
                      ? t("작성자 본인의 가이드는 추천할 수 없습니다", "You cannot like your own guide")
                      : guide.visibility === "draft"
                        ? t("발행된 가이드만 추천할 수 있습니다", "Only published guides can be liked")
                        : t("이 가이드 추천하기", "Like this guide")
                  }
                  aria-label={t("이 가이드 추천하기", "Like this guide")}
                  aria-pressed={guide.likedByMe}
                  onClick={() => void handleToggleLike()}
                >
                  <Heart size={13} fill={guide.likedByMe ? "currentColor" : "none"} />
                  <span>{guide.likes.toLocaleString()}</span>
                </button>
                <button
                  type="button"
                  className={`gd-icon-btn gd-drawer-mobile-only ${copiedLink ? "is-copied" : ""}`}
                  title={copiedLink ? t("링크 복사됨", "Copied") : t("현재 단계 가이드 링크 복사", "Copy stage link")}
                  aria-label={t("가이드 링크 복사", "Copy guide link")}
                  onClick={() => void handleCopyGuideLink()}
                >
                  {copiedLink ? <Check size={14} /> : <Copy size={14} />}
                </button>
                <button
                  type="button"
                  className="gd-icon-btn"
                  title={t("가이드 목록 보기", "All Guides")}
                  aria-label={t("가이드 목록 보기", "All Guides")}
                  onClick={() => onNavigate(backToGuidesUrl)}
                >
                  <ArrowLeft size={14} />
                </button>
                <button
                  type="button"
                  className="gd-icon-btn gd-drawer-wide-btn"
                  title={guidePanelWide ? t("기본 폭으로", "Default width") : t("넓게 읽기", "Wide reader")}
                  onClick={toggleGuidePanelWide}
                >
                  {guidePanelWide ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
                </button>
                <button
                  type="button"
                  className="gd-icon-btn gd-drawer-close-btn"
                  title={t("가이드 패널 닫기 (전체 PoB 뷰)", "Close guide panel")}
                  aria-label={t("가이드 패널 닫기 (PoB 뷰 보기)", "Close guide panel to view PoB")}
                  onClick={() => handleToggleGuidePanel(false)}
                >
                  <X size={15} />
                </button>
              </div>
            </header>

            <div ref={drawerScrollRef} className="gd-drawer-body gd-reader-drawer-body">
              {forkError && (
                <div className="gd-reader-notice-wrap">
                  <div className="gd-notice is-error" role="alert">
                    <span>{forkError}</span>
                    <button
                      type="button"
                      className="gd-icon-btn"
                      aria-label={t("오류 닫기", "Dismiss error")}
                      onClick={() => setForkError(null)}
                    >
                      <X size={13} />
                    </button>
                  </div>
                </div>
              )}
              {detail?.canEdit && (guide.visibility === "draft" || detail.hasUnpublishedChanges) && (
                <div className="gd-reader-notice-wrap">
                  <div className="gd-notice is-warn">
                    <span>
                      {guide.visibility === "draft"
                        ? t("작성자 본인만 볼 수 있는 초안 상태입니다.", "Private draft visible only to you.")
                        : t("미발행 초안 수정본이 있습니다.", "You have unpublished draft edits.")}
                    </span>
                  </div>
                </div>
              )}

              {/* 빌드 가이드 허브(/guides)와 동일한 DNA의 시네마틱 히어로 (어센던시 아트워크 + 속성 FX + 주력 젬 소켓 + 보더리스 수치) */}
              <section
                className={`gd-reader-showcase-hero is-el-${heroElementTheme.kind}`}
                style={
                  {
                    "--card-accent": heroAccentRgb,
                    "--fx-primary": heroElementTheme.primaryRgb,
                    "--fx-secondary": heroElementTheme.secondaryRgb,
                  } as React.CSSProperties
                }
              >
                <ShowcaseArtStage
                  game={guide.game}
                  className={snapClass}
                  ascendancy={snapAsc}
                  assets={heroAssets.data}
                  elementTheme={heroElementTheme}
                  variant="drawer"
                />

                <div className="gd-reader-hero-content">
                  <div className="gd-showcase-header">
                    <BuildVisualAnchor
                      game={guide.game}
                      className={snapClass}
                      classLabel={ascLabel || classLabel}
                      skillName={heroMainSkillRaw}
                      skillLabel={mainSkillLabel}
                      skillIcon={heroMainSkillIcon}
                      tooltipPreview={
                        activeStageVisual.mainGem ? (
                          <GuideGemTooltip game={guide.game} gem={activeStageVisual.mainGem} />
                        ) : undefined
                      }
                      onActivate={
                        activeStage && activeStageVisual.mainGroup
                          ? () =>
                              handleFocusEntity({
                                kind: "skill",
                                stageId: activeStage.stageId,
                                groupIndex: activeStageVisual.mainGroup!.index,
                              })
                          : undefined
                      }
                    />
                    <div className="gd-reader-hero-heading">
                      <div className="gd-eyebrow-meta">
                        <span className="gd-eyebrow-accent">{ascLabel || classLabel}</span>
                        {(ascLabel || classLabel) && mainSkillLabel && (
                          <span className="gd-eyebrow-sep">·</span>
                        )}
                        {mainSkillLabel && <span className="gd-eyebrow-skill">{mainSkillLabel}</span>}
                        {activeSnapshot && (
                          <>
                            <span className="gd-eyebrow-sep">·</span>
                            <span className="gd-eyebrow-patch">Lv.{activeSnapshot.level}</span>
                          </>
                        )}
                        {guide.patchVersion && (
                          <>
                            <span className="gd-eyebrow-sep">·</span>
                            <span className="gd-eyebrow-patch">{guide.patchVersion}</span>
                          </>
                        )}
                        {stages.length > 0 && (
                          <>
                            <span className="gd-eyebrow-sep">·</span>
                            <span className="gd-eyebrow-stage">
                              <Layers size={11} aria-hidden="true" />
                              {t(`${stages.length}단계`, `${stages.length} stages`)}
                            </span>
                          </>
                        )}
                        {doc.videoUrl.trim() && (
                          <span className="gd-eyebrow-video">
                            <Play size={10} aria-hidden="true" />
                            {t("영상", "Video")}
                          </span>
                        )}
                      </div>
                      <h1 className="gd-reader-title">{guide.title}</h1>
                      {doc.subtitle && <p className="gd-reader-subtitle">{doc.subtitle}</p>}
                    </div>
                  </div>

                  {/* 작성자 · 갱신 · 반응 지표 (인라인) */}
                  <div className="gd-reader-byline">
                    <div className="gd-card-author">
                      {displayAuthorAvatar ? (
                        <img
                          src={displayAuthorAvatar}
                          alt=""
                          className="gd-author-avatar"
                          referrerPolicy="no-referrer"
                        />
                      ) : (
                        <span className="gd-author-avatar-fallback">{authorInitial}</span>
                      )}
                      <span className="gd-author-name">{displayAuthorName}</span>
                      {heroTimestamp > 0 && (
                        <span className="gd-author-time">
                          · {formatRelativeTime(heroTimestamp, isKo)}
                        </span>
                      )}
                    </div>
                    <div className="gd-card-counters">
                      <span title={t("추천", "Likes")}>
                        <Heart size={12} aria-hidden="true" /> {guide.likes.toLocaleString()}
                      </span>
                      <span title={t("조회", "Views")}>
                        <Eye size={12} aria-hidden="true" /> {guide.views.toLocaleString()}
                      </span>
                    </div>
                  </div>

                  {/* 원작자 크레딧 및 원본 링크 바 */}
                  {hasSourceCredit && (
                    <div className="gd-source-credit-bar">
                      <span className="gd-source-credit-tag">{t("원작", "Credit")}</span>
                      <span className="gd-source-credit-name">
                        {sourceAuthorText || safeSourceLink?.host}
                      </span>
                      {safeSourceLink && (
                        <a
                          className="gd-source-credit-link"
                          href={safeSourceLink.href}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          <span>{t("원본 보기", "Original")}</span>
                          <ExternalLink size={11} aria-hidden="true" />
                        </a>
                      )}
                    </div>
                  )}

                  {/* 단계 연동 보더리스 인라인 핵심 전투 수치 */}
                  {hasHeroStageStats ? (
                    <div className="gd-inline-stats gd-reader-inline-stats">
                      {heroDpsText && (
                        <div className="gd-inline-stat is-dps">
                          <span>
                            DPS
                            {dpsDeltaBadge && (
                              <em
                                className={`gd-stat-delta ${dpsDeltaBadge.up ? "is-up" : "is-down"}`}
                                title={t("이전 단계 스냅샷 대비 변화", "Change vs previous stage")}
                              >
                                {dpsDeltaBadge.text}
                              </em>
                            )}
                          </span>
                          <strong>{heroDpsText}</strong>
                        </div>
                      )}
                      {heroEhpText && (
                        <div className="gd-inline-stat is-ehp">
                          <span>EHP</span>
                          <strong>{heroEhpText}</strong>
                        </div>
                      )}
                      {heroLifeText && (
                        <div className="gd-inline-stat is-life">
                          <span>{t("생명", "Life")}</span>
                          <strong>{heroLifeText}</strong>
                        </div>
                      )}
                      {heroEsText && (
                        <div className="gd-inline-stat is-es">
                          <span>ES</span>
                          <strong>{heroEsText}</strong>
                        </div>
                      )}
                    </div>
                  ) : !activeSnapshot ? (
                    <div className="gd-reader-nosnap-note">
                      {t("이 단계는 빌드 스냅샷이 연결되지 않았습니다.", "No build snapshot captured for this stage.")}
                    </div>
                  ) : null}

                  {/* 현재 단계 주력 보조 젬 · 핵심 고유 장비 아이콘 (호버 툴팁 · 클릭 시 좌측 PoB 탭 포커스) */}
                  {(activeStageVisual.supports.length > 0 || activeStageVisual.uniques.length > 0) && (
                    <div className="gd-inline-loadout gd-reader-inline-loadout">
                      {activeStageVisual.supports.length > 0 && (
                        <div className="gd-loadout-group">
                          <span className="gd-loadout-label">{t("주력 보조", "Supports")}</span>
                          <div className="gd-loadout-icons">
                            {activeStageVisual.supports.map((sup, idx) => {
                              const supLabel = translateGem(guide.game, sup.name).text;
                              return (
                                <LoadoutIconTile
                                  key={`rs-${idx}-${sup.name}`}
                                  iconUrl={sup.iconUrl!}
                                  label={supLabel}
                                  fallbackTitle={supLabel}
                                  variant="gem"
                                  compact
                                  tooltipPreview={<GuideGemTooltip game={guide.game} gem={sup} />}
                                  onActivate={
                                    activeStage && activeStageVisual.mainGroup
                                      ? () =>
                                          handleFocusEntity({
                                            kind: "skill",
                                            stageId: activeStage.stageId,
                                            groupIndex: activeStageVisual.mainGroup!.index,
                                          })
                                      : undefined
                                  }
                                />
                              );
                            })}
                          </div>
                        </div>
                      )}
                      {activeStageVisual.uniques.length > 0 && (
                        <div className="gd-loadout-group">
                          <span className="gd-loadout-label">{t("핵심 고유", "Core Uniques")}</span>
                          <div className="gd-loadout-icons">
                            {activeStageVisual.uniques.map((slot) => {
                              const item = slot.item!;
                              const uniqLabel = translateItemName(guide.game, item.title || item.name).text;
                              return (
                                <LoadoutIconTile
                                  key={`ru-${slot.name}`}
                                  iconUrl={item.iconUrl!}
                                  label={uniqLabel}
                                  fallbackTitle={item.baseName ? `${uniqLabel} (${item.baseName})` : uniqLabel}
                                  variant="unique"
                                  compact
                                  tooltipPreview={<GuideSlotTooltip game={guide.game} slot={slot} />}
                                  onActivate={
                                    activeStage
                                      ? () =>
                                          handleFocusEntity({
                                            kind: "slot",
                                            stageId: activeStage.stageId,
                                            slotName: slot.name,
                                          })
                                      : undefined
                                  }
                                />
                              );
                            })}
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* 보더리스 5항목 평가 미터 (내부 검은 박스 제거 · 얇은 상단 헤어라인) */}
                  <div className="gd-editorial-ratings">
                    {GUIDE_RATING_FIELDS.map((field) => {
                      const score = Math.max(0, Math.min(5, Math.round(doc.ratings?.[field.key] ?? 0)));
                      return (
                        <div key={field.key} className="gd-mini-rating" title={`${isKo ? field.ko : field.en}: ${score}/5`}>
                          <div className="gd-mini-rating-head">
                            <span className="gd-mini-rating-label">{isKo ? field.ko : field.en}</span>
                            <span className="gd-mini-rating-score">{score}</span>
                          </div>
                          <span className="gd-mini-rating-bars" aria-hidden="true">
                            {[1, 2, 3, 4, 5].map((n) => (
                              <span key={n} className={`gd-mini-bar ${n <= score ? "is-filled" : ""}`} />
                            ))}
                          </span>
                        </div>
                      );
                    })}
                  </div>

                  {/* 추천 대상 · 필수 조건 (중첩 카드 박스 대신 정갈한 헤어라인 2열/스택 메타) */}
                  {(doc.audience || doc.requirements) && (
                    <dl className="gd-editorial-meta-list">
                      {doc.audience && (
                        <div className="gd-editorial-meta-item">
                          <dt>{t("추천 대상", "Best For")}</dt>
                          <dd>
                            <GuideRichText inline text={doc.audience} {...richTextContext} />
                          </dd>
                        </div>
                      )}
                      {doc.requirements && (
                        <div className="gd-editorial-meta-item">
                          <dt>{t("필수 조건 · 예산", "Requirements")}</dt>
                          <dd>
                            <GuideRichText inline text={doc.requirements} {...richTextContext} />
                          </dd>
                        </div>
                      )}
                    </dl>
                  )}

                  {doc.tags.length > 0 && (
                    <div className="gd-inline-tags">
                      {doc.tags.map((tag) => (
                        <span key={tag} className="gd-inline-tag">
                          #{formatGuideTag(tag, isKo)}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </section>

              {stages.length > 0 && (
                <nav className="gd-stage-tabs-sticky gd-drawer-stage-sticky" aria-label={t("진행 단계", "Build stages")}>
                  {stages.map((st, idx) => {
                    const active = st.stageId === activeStage?.stageId;
                    return (
                      <button
                        key={st.stageId}
                        type="button"
                        className={`gd-stage-tab ${active ? "is-active" : ""}`}
                        aria-current={active ? "step" : undefined}
                        onClick={() => handleSelectStage(st.stageId)}
                      >
                        <span className="gd-stage-tab-num">{idx + 1}</span>
                        <span>{st.title}</span>
                        {st.levelRange && <span className="gd-stage-tab-lv">{st.levelRange}</span>}
                      </button>
                    );
                  })}
                </nav>
              )}

              <div className="gd-editorial-flow">
                {activeStage && (() => {
                  const checklistEntries = activeStage.checklist
                    .map((item) => item.trim())
                    .filter(Boolean);
                  const checkedCount = checklistEntries.reduce(
                    (acc, _item, idx) => acc + (checkedItems[`${activeStage.stageId}:${idx}`] ? 1 : 0),
                    0,
                  );
                  const showPresetBadge =
                    Boolean(activeSnapshot?.presetLabel) &&
                    activeSnapshot?.presetLabel?.trim() !== activeStage.title.trim();

                  return (
                    <section id={`stage-${activeStage.stageId}`} className="gd-editorial-section is-first">
                      <GuideSectionHeader
                        iconUrl={stageLeadGearIcon ?? activeStageVisual.uniques[0]?.item?.iconUrl ?? classEmblemUrl}
                        fallbackIcon={<PoeGearShieldIcon size={16} />}
                        eyebrow={t("STAGE PROGRESSION", "STAGE PROGRESSION")}
                        stageNum={String(activeStageIndex + 1).padStart(2, "0")}
                        title={activeStage.title}
                        rightSlot={
                          (activeStage.levelRange || showPresetBadge) && (
                            <div className="gd-stage-head-badges">
                              {activeStage.levelRange && (
                                <span className="gd-editorial-lv">{activeStage.levelRange}</span>
                              )}
                              {showPresetBadge && (
                                <span className="gd-editorial-preset">{activeSnapshot?.presetLabel}</span>
                              )}
                            </div>
                          )
                        }
                      />

                      {activeStage.goal && (
                        <div className="gd-editorial-callout is-goal">
                          <div className="gd-stage-block-label">
                            <Target size={13} aria-hidden="true" />
                            <span>{t("단계 목표", "Stage Goal")}</span>
                          </div>
                          <GuideRichText
                            text={activeStage.goal}
                            game={guide.game}
                            guideId={guide.guideId}
                            stageId={activeStage.stageId}
                            snapshot={activeSnapshot}
                            snapshots={doc.snapshots}
                            stages={doc.stages}
                            treeLayout={effectiveLayout}
                            onFocusEntity={handleFocusEntity}
                          />
                        </div>
                      )}

                      {/* 이전 단계 대비 변경된 장비 슬롯 비주얼 비교 스트립 (스냅샷 자동 비교) */}
                      <StageGearDiffStrip
                        game={guide.game}
                        stageId={activeStage.stageId}
                        activeSnapshot={activeSnapshot}
                        previousSnapshot={previousSnapshot}
                        previousStageTitle={previousStageTitle}
                        onFocusEntity={handleFocusEntity}
                      />

                      {activeStage.changes && (
                        <div className="gd-stage-block gd-editorial-prose-block">
                          <div className="gd-stage-block-label">
                            <PoeGearShieldIcon size={13} aria-hidden="true" />
                            <span>{t("핵심 장비·스킬·패시브 변경", "Key Changes & Setup")}</span>
                          </div>
                          <GuideRichText
                            text={activeStage.changes}
                            game={guide.game}
                            guideId={guide.guideId}
                            stageId={activeStage.stageId}
                            snapshot={activeSnapshot}
                            snapshots={doc.snapshots}
                            stages={doc.stages}
                            treeLayout={effectiveLayout}
                            onFocusEntity={handleFocusEntity}
                          />
                        </div>
                      )}

                      {checklistEntries.length > 0 && (
                        <div className="gd-stage-block gd-editorial-checklist-wrap">
                          <div className="gd-stage-block-label-row">
                            <div className="gd-stage-block-label is-emerald">
                              <CheckSquare size={13} aria-hidden="true" />
                              <span>{t("다음 단계 전환 체크리스트", "Next-Stage Checklist")}</span>
                            </div>
                            <span
                              className={`gd-checklist-progress ${checkedCount === checklistEntries.length ? "is-done" : ""}`}
                            >
                              {checkedCount}/{checklistEntries.length}
                            </span>
                          </div>
                          <ul className="gd-editorial-checklist">
                            {checklistEntries.map((item, i) => {
                              const done = Boolean(checkedItems[`${activeStage.stageId}:${i}`]);
                              return (
                                <li key={i} className={done ? "is-checked" : ""}>
                                  <button
                                    type="button"
                                    className={`gd-check-toggle ${done ? "is-checked" : ""}`}
                                    role="checkbox"
                                    aria-checked={done}
                                    aria-label={
                                      done
                                        ? t("체크 해제", "Uncheck item")
                                        : t("완료 체크", "Check item")
                                    }
                                    onClick={() => toggleChecklistItem(activeStage.stageId, i)}
                                  >
                                    {done && <Check size={11} strokeWidth={3} />}
                                  </button>
                                  <div className="gd-checklist-text">
                                    <GuideRichText
                                      text={item}
                                      inline
                                      game={guide.game}
                                      guideId={guide.guideId}
                                      stageId={activeStage.stageId}
                                      snapshot={activeSnapshot}
                                      snapshots={doc.snapshots}
                                      stages={doc.stages}
                                      treeLayout={effectiveLayout}
                                      onFocusEntity={handleFocusEntity}
                                    />
                                  </div>
                                </li>
                              );
                            })}
                          </ul>
                        </div>
                      )}

                      {activeStage.notes && (
                        <div className="gd-editorial-callout is-tip">
                          <div className="gd-stage-block-label is-sky">
                            <Lightbulb size={13} aria-hidden="true" />
                            <span>{t("플레이 팁 & 메모", "Tips & Notes")}</span>
                          </div>
                          <GuideRichText
                            text={activeStage.notes}
                            game={guide.game}
                            guideId={guide.guideId}
                            stageId={activeStage.stageId}
                            snapshot={activeSnapshot}
                            snapshots={doc.snapshots}
                            stages={doc.stages}
                            treeLayout={effectiveLayout}
                            onFocusEntity={handleFocusEntity}
                          />
                        </div>
                      )}
                    </section>
                  );
                })()}

                {(doc.pros.filter(Boolean).length > 0 || doc.cons.filter(Boolean).length > 0) && (
                  <section className="gd-editorial-section gd-editorial-rest-section">
                    <div className="gd-editorial-pros-cons">
                      {doc.pros.filter(Boolean).length > 0 && (
                        <div className="gd-editorial-pc-col is-pros">
                          <h3>
                            <span className="gd-pc-rune" aria-hidden="true">+</span>
                            <span>{t("장점", "Pros")}</span>
                          </h3>
                          <ul>
                            {doc.pros.filter(Boolean).map((item, i) => (
                              <li key={i}>
                                <GuideRichText inline text={item} {...richTextContext} />
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {doc.cons.filter(Boolean).length > 0 && (
                        <div className="gd-editorial-pc-col is-cons">
                          <h3>
                            <span className="gd-pc-rune" aria-hidden="true">−</span>
                            <span>{t("단점", "Cons")}</span>
                          </h3>
                          <ul>
                            {doc.cons.filter(Boolean).map((item, i) => (
                              <li key={i}>
                                <GuideRichText inline text={item} {...richTextContext} />
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  </section>
                )}

                {(doc.overview.trim() || activeSnapshot) && (
                  <section className="gd-editorial-section">
                    <GuideSectionHeader
                      iconUrl={heroMainSkillIcon}
                      fallbackIcon={<PoeSkillGemIcon size={16} />}
                      eyebrow="MECHANICS & SYNERGY"
                      title={t("빌드 메커니즘 & 운영 개요", "Mechanics & Overview")}
                    />

                    {/* Maxroll식 세로 스킬 링크 트리 + 전직·키스톤 패시브 스프라이트 배지 */}
                    {activeStage && activeSnapshot && (
                      <SkillLinkTreeModule
                        game={guide.game}
                        stageId={activeStage.stageId}
                        activeSnapshot={activeSnapshot}
                        previousSnapshot={previousSnapshot}
                        onFocusEntity={handleFocusEntity}
                      />
                    )}

                    {activeSnapshot && effectiveLayout && (
                      <AscendancyKeystoneStrip
                        game={guide.game}
                        activeSnapshot={activeSnapshot}
                        previousSnapshot={previousSnapshot}
                        treeLayout={effectiveLayout}
                        assets={heroAssets.data}
                        diffSummary={
                          stageDiff
                            ? { added: stageDiff.addIds.length, refunded: stageDiff.refundIds.length }
                            : null
                        }
                        onFocusEntity={handleFocusEntity}
                      />
                    )}

                    {doc.overview.trim() && (
                      <GuideRichText
                        text={doc.overview}
                        game={guide.game}
                        guideId={guide.guideId}
                        stageId={activeStage?.stageId}
                        snapshot={activeSnapshot}
                        snapshots={doc.snapshots}
                        stages={doc.stages}
                        treeLayout={effectiveLayout}
                        onFocusEntity={handleFocusEntity}
                      />
                    )}
                  </section>
                )}

                {doc.videoUrl.trim() && (
                  <section className="gd-editorial-section">
                    <GuideSectionHeader
                      fallbackIcon={<Play size={14} />}
                      eyebrow="GAMEPLAY SHOWCASE"
                      title={t("플레이 영상", "Showcase Video")}
                    />
                    <GuideVideo url={doc.videoUrl} />
                  </section>
                )}

                {doc.faq.filter((row) => row.q.trim() || row.a.trim()).length > 0 && (
                  <section className="gd-editorial-section">
                    <GuideSectionHeader
                      iconUrl={classEmblemUrl}
                      fallbackIcon={<ScrollText size={15} />}
                      eyebrow="FREQUENTLY ASKED QUESTIONS"
                      title={t("자주 묻는 질문 (FAQ)", "FAQ")}
                    />
                    <div className="gd-editorial-faq">
                      {doc.faq
                        .filter((row) => row.q.trim() || row.a.trim())
                        .map((row, idx) => (
                          <details key={idx} className="gd-editorial-faq-item" open={idx === 0}>
                            <summary>
                              <span className="gd-editorial-faq-q" aria-hidden="true">Q.</span>
                              <span className="gd-editorial-faq-title">
                                <GuideRichText inline text={row.q} {...richTextContext} />
                              </span>
                              <FaqSummaryAnchor
                                answerText={row.a}
                                dbIndex={faqDbIndex.data}
                                activeSnapshot={activeSnapshot}
                                previousSnapshot={previousSnapshot}
                                snapshots={doc.snapshots}
                                stages={doc.stages}
                                treeLayout={effectiveLayout}
                                assets={heroAssets.data}
                              />
                              <ChevronDown size={14} className="gd-editorial-faq-chevron" aria-hidden="true" />
                            </summary>
                            <div className="gd-editorial-faq-body">
                              <GuideRichText
                                text={row.a}
                                game={guide.game}
                                guideId={guide.guideId}
                                stageId={activeStage?.stageId}
                                snapshot={activeSnapshot}
                                snapshots={doc.snapshots}
                                stages={doc.stages}
                                treeLayout={effectiveLayout}
                                onFocusEntity={handleFocusEntity}
                              />
                            </div>
                          </details>
                        ))}
                    </div>
                  </section>
                )}
              </div>
            </div>
          </aside>
        )}
      </div>

      {/* 모바일 전용 하단 5탭 고정 내비게이션 바 (기존 PoB와 동일) */}
      <nav
        className="mobile-bottom-nav"
        aria-label={t("모바일 워크스페이스 탭", "Mobile Workspace Tabs")}
      >
        <button
          type="button"
          className={`mobile-tab-btn ${activeTab === "tree" ? "active" : ""}`}
          onClick={() => setActiveTab("tree")}
        >
          <span className="mobile-tab-icon">
            <PoePassiveTreeIcon size={18} />
          </span>
          <span>{t("트리", "Tree")}</span>
        </button>
        <button
          type="button"
          className={`mobile-tab-btn ${activeTab === "skills" ? "active" : ""}`}
          onClick={() => setActiveTab("skills")}
        >
          <span className="mobile-tab-icon">
            <PoeSkillGemIcon size={18} />
          </span>
          <span>{t("스킬", "Skills")}</span>
        </button>
        <button
          type="button"
          className={`mobile-tab-btn ${activeTab === "items" ? "active" : ""}`}
          onClick={() => setActiveTab("items")}
        >
          <span className="mobile-tab-icon">
            <PoeGearShieldIcon size={18} />
          </span>
          <span>{t("장비", "Items")}</span>
        </button>
        <button
          type="button"
          className={`mobile-tab-btn ${activeTab === "config" ? "active" : ""}`}
          onClick={() => setActiveTab("config")}
        >
          <span className="mobile-tab-icon">
            <PoeCombatSwordsIcon size={18} />
          </span>
          <span>{t("설정", "Config")}</span>
        </button>
        <button
          type="button"
          className={`mobile-tab-btn ${activeTab === "calcs" ? "active" : ""}`}
          onClick={() => setActiveTab("calcs")}
        >
          <span className="mobile-tab-icon">
            <PoeCalcsScaleIcon size={18} />
          </span>
          <span>{t("진단", "Calcs")}</span>
        </button>
      </nav>
    </div>
  );
}
