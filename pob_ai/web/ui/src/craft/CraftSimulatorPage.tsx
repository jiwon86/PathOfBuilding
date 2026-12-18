// 인게임 화폐 보관함형 크래프팅 시뮬레이터(/craft) 메인 페이지 컴포넌트.
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronRight,
  ClipboardPaste,
  Coins,
  Copy,
  Dices,
  Hammer,
  Layers,
  Loader2,
  Lock,
  Pin,
  Play,
  Redo2,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldAlert,
  Skull,
  Square,
  Undo2,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { api, formatApiError } from "../api";
import { PobLoadMask } from "../components/PobLoadMask";
import { PoeItemTooltip } from "../components/PoeTooltip";
import { applyDocumentSeo } from "../seoMeta";
import { equipmentSlotLabel } from "../equipmentSlots";
import { useI18n } from "../i18n";
import type { BuildState, GameId, SlotCompareEntry } from "../types";
import { isCraftAudioMuted, playCraftSfx, setCraftAudioMuted } from "./craftAudio";
import { flushCraftMetrics, trackCraftMetric } from "./craftMetrics";
import {
  applyCraftAction,
  buildItemSummaryFromCraftItem,
  buildPobRawFromCraftItem,
  compileCraftRules,
  countItemAffixes,
  createBlankCraftItem,
  evaluateCraftActionPreview,
  formatRolledLine,
  getAffixLimits,
  getEligibleCandidateMods,
  getModWarpingInfluenceTag,
  getSocketedCraftEffects,
  hydrateImportedCraftItem,
  inspectCraftItemMods,
  resolveBaseModTier,
  resolveModSpawnWeight,
  resolveSocketableEntriesForBase,
  resolveSocketableLinesForBase,
  toggleArmedOmen,
  type CompiledCraftRules,
} from "./craftEngine";
import { createPrngState, type PrngState } from "./prng";
import { craftPath } from "./route";
import type { DesktopCraftHandoffPayload } from "./desktopHandoff";
import { CraftBaseSelector } from "./CraftBaseSelector";
import { CraftAffixPoolPanel } from "./CraftAffixPoolPanel";
import { formatCraftWarpingTagLabel, formatModRangeTemplate } from "./craftAffixPool";
import { CraftHoverTooltip, type CraftHoverTooltipData } from "./CraftHoverTooltip";
import { CraftWeightPolicyBadge } from "./CraftWeightPolicyBadge";
import type {
  CraftAction,
  CraftBaseDef,
  CraftCurrencyDef,
  CraftEconomySnapshot,
  CraftEssenceDef,
  CraftHistoryNode,
  CraftItemState,
  CraftModDiffSummary,
  CraftOmenDef,
  CraftRulesBundle,
  CraftSocketableDef,
  CraftSpendEntry,
} from "./types";
import { useCraftWorker } from "./useCraftWorker";
import "./craft-simulator.css";

export interface CraftSimulatorPageProps {
  address: string;
  activeBuild: BuildState | null;
  onNavigate: (url: string, replace?: boolean) => void;
  onReturnToBuild?: () => void;
  onEquipToBuild?: (slot: string, raw: string, expectedRevision?: number) => Promise<void>;
  desktopHandoff?: DesktopCraftHandoffPayload | null;
  onConsumeDesktopHandoff?: (id: number) => void;
}

type HeldTool =
  | { type: "currency"; id: string }
  | { type: "essence"; id: string }
  | null;

type ExpandableSectionKey = "currency" | "desecrate" | "omen" | "essence" | "socketable";
type InspectorSubTab = "ledger" | "autoroll" | "pool";

const DESECRATION_FACTION_LABEL: Record<string, [string, string]> = {
  ulaman: ["울라만", "Ulaman"],
  amanamu: ["아마나무", "Amanamu"],
  kurgal: ["쿠르갈", "Kurgal"],
  breach: ["별세계", "Otherworldly"],
};

const rulesMemoryCache = new Map<GameId, CraftRulesBundle>();

const LEFT_CURRENCY_KINDS = new Set(["transmute", "augment", "alchemy", "regal", "alteration", "scour"]);
const RIGHT_MAIN_KINDS = new Set(["exalt", "chaos", "annul", "divine", "blessed"]);
const RIGHT_SPECIAL_KINDS = new Set(["fracture", "artificer", "hinekora"]);

const EMPTY_DIFF: CraftModDiffSummary = {
  addedModUids: [],
  removedModNames: [],
  rerolledModUids: [],
};

function mergeSpendMap(
  base: Record<string, CraftSpendEntry>,
  entries: readonly CraftSpendEntry[],
): Record<string, CraftSpendEntry> {
  const next = { ...base };
  for (const e of entries) {
    if (e.count <= 0) continue;
    const key = `${e.kind}:${e.id}`;
    const prev = next[key];
    next[key] = prev ? { ...prev, count: prev.count + e.count } : { ...e };
  }
  return next;
}

function fmtSignedInt(val: number, suffix = ""): string {
  const r = Math.round(val);
  if (r === 0) return `0${suffix}`;
  return `${r > 0 ? "+" : ""}${r.toLocaleString()}${suffix}`;
}

function fmtPct(pct: number | null | undefined): string {
  if (pct == null || !Number.isFinite(pct) || Math.abs(pct) < 0.05) return "";
  return ` (${pct > 0 ? "+" : ""}${pct.toFixed(1)}%)`;
}

export const CraftSimulatorPage: React.FC<CraftSimulatorPageProps> = ({
  address,
  activeBuild,
  onNavigate,
  onReturnToBuild,
  onEquipToBuild,
  desktopHandoff = null,
  onConsumeDesktopHandoff,
}) => {
  const { isKo, lang } = useI18n();
  const t = useCallback((ko: string, en: string, ja?: string) => {
    if (lang === "ja") return ja ?? en;
    return isKo ? ko : en;
  }, [isKo, lang]);

  const queryParams = useMemo(() => {
    const qIndex = address.indexOf("?");
    return new URLSearchParams(qIndex >= 0 ? address.slice(qIndex + 1) : "");
  }, [address]);

  const game: GameId = queryParams.get("game") === "poe1" ? "poe1" : "poe2";
  const slotParam = queryParams.get("slot") ?? "";
  const baseParam = queryParams.get("base") ?? "";
  const ilvlParam = queryParams.get("ilvl");

  const [bundle, setBundle] = useState<CraftRulesBundle | null>(() => rulesMemoryCache.get(game) ?? null);
  const [bundleLoading, setBundleLoading] = useState(!rulesMemoryCache.has(game));
  const [bundleError, setBundleError] = useState<string | null>(null);

  const [economy, setEconomy] = useState<CraftEconomySnapshot | null>(null);
  const [selectedLeague, setSelectedLeague] = useState<string>("");

  const [muted, setMuted] = useState(() => isCraftAudioMuted());
  // 우측 제작 도구 팔레트 접기/펼치기 상태 (화폐·징조 기본 펼침, 에센스·훼손·룬 확장 가능)
  const [expandedPanels, setExpandedPanels] = useState<Record<ExpandableSectionKey, boolean>>({
    currency: true,
    desecrate: false,
    omen: true,
    essence: false,
    socketable: false,
  });
  const togglePanel = (key: ExpandableSectionKey) =>
    setExpandedPanels((prev) => ({ ...prev, [key]: !prev[key] }));
  const [subTab, setSubTab] = useState<InspectorSubTab>("ledger");
  const [heldTool, setHeldTool] = useState<HeldTool>(null);
  const [pinHeldTool, setPinHeldTool] = useState(false);
  const [hoveredTool, setHoveredTool] = useState<HeldTool>(null);
  const [hoverTip, setHoverTip] = useState<CraftHoverTooltipData | null>(null);
  const [armedOmenIds, setArmedOmenIds] = useState<string[]>([]);
  const [autoRearmOmens, setAutoRearmOmens] = useState(false);

  // 크래프팅 페이지 이탈 시 대기 중인 배치 사용 통계를 즉시 전송한다.
  useEffect(() => () => flushCraftMetrics(game), [game]);

  // 스크롤·단계 전환 시 플로팅 호버 툴팁 잔상을 즉시 정리한다.
  useEffect(() => {
    if (!hoverTip) return;
    const hide = () => setHoverTip(null);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    return () => {
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, [hoverTip]);

  // 히스토리 트리 및 현재 활성 스냅샷 노드
  const [historyNodes, setHistoryNodes] = useState<CraftHistoryNode[]>([]);
  const [currentNodeId, setCurrentNodeId] = useState<string>("");
  const [redoStack, setRedoStack] = useState<string[]>([]);
  const [sessionTotalSpend, setSessionTotalSpend] = useState<Record<string, CraftSpendEntry>>({});

  // 시각 피드백 상태
  const [wellFlash, setWellFlash] = useState<"slam" | "reject" | null>(null);
  const [recentAddedUids, setRecentAddedUids] = useState<Set<string>>(new Set());
  const [bannerNotice, setBannerNotice] = useState<{ kind: "info" | "warn" | "error"; text: string } | null>(null);
  const flashTimerRef = useRef<number | null>(null);
  const highlightTimerRef = useRef<number | null>(null);

  // 진행 단계 (1단계 베이스 선선택 → 2단계 화폐 보관함 크래프팅) 및 모달·검색 상태
  const [stage, setStage] = useState<"select_base" | "workbench">(() =>
    desktopHandoff || slotParam || baseParam ? "workbench" : "select_base",
  );
  const [pasteModalOpen, setPasteModalOpen] = useState(false);
  const [pasteDraft, setPasteDraft] = useState("");
  const [pasteBusy, setPasteBusy] = useState(false);
  const [pasteError, setPasteError] = useState<string | null>(null);
  const [essenceSearch, setEssenceSearch] = useState("");
  const [runeSearch, setRuneSearch] = useState("");
  const [activeSocketIdx, setActiveSocketIdx] = useState(0);
  const [copiedRaw, setCopiedRaw] = useState(false);

  // 목표 자동 굴림 & 몬테카를로 설정
  const [targetGroups, setTargetGroups] = useState<string[]>([]);
  const [targetMaxTier, setTargetMaxTier] = useState<number | null>(2);
  const [autoRollLimit, setAutoRollLimit] = useState<number>(500);
  const [mcTrials, setMcTrials] = useState<number>(2000);

  // 활성 빌드 슬롯 연동 · 데스크톱 handoff 반입 및 디바운스 PoB 비교 상태
  const [targetEquipSlot, setTargetEquipSlot] = useState<string>(slotParam);
  const [importingSlot, setImportingSlot] = useState(false);
  const [importingHandoff, setImportingHandoff] = useState(false);
  const [equippingBusy, setEquippingBusy] = useState(false);
  const [pobComparing, setPobComparing] = useState(false);
  const [pobCompareResults, setPobCompareResults] = useState<SlotCompareEntry[]>([]);
  const [pobCompareError, setPobCompareError] = useState<string | null>(null);
  const lastImportedKeyRef = useRef<string>("");
  const lastConsumedHandoffIdRef = useRef<number | null>(null);
  const handoffReqSeqRef = useRef(0);
  const handoffAbortRef = useRef<AbortController | null>(null);
  const isMountedRef = useRef(true);
  const hasCurrentItemRef = useRef(false);
  const onConsumeDesktopHandoffRef = useRef(onConsumeDesktopHandoff);
  onConsumeDesktopHandoffRef.current = onConsumeDesktopHandoff;

  // 마우스 추적 화폐 스프라이트 ref (리렌더 없이 transform 직접 갱신)
  const cursorOrbRef = useRef<HTMLDivElement | null>(null);
  const pointerPosRef = useRef<{ x: number; y: number; visible: boolean }>({
    x: -100,
    y: -100,
    visible: false,
  });

  const compiled: CompiledCraftRules | null = useMemo(
    () => (bundle ? compileCraftRules(bundle) : null),
    [bundle],
  );

  const worker = useCraftWorker(bundle);

  // SEO 문서 제목 갱신
  useEffect(() => {
    applyDocumentSeo({
      title: t(
        "PoE 2 크래프팅 매니저 — 화폐·징조·에센스·PoB 연동 | POB AGENT",
        "PoE 2 Crafting Manager — Currency, Omens, Essences & PoB Delta | POB AGENT",
        "PoE 2 クラフトマネージャー — 通貨・オーメン・PoB連携 | POB AGENT",
      ),
      description: t(
        "인게임 화폐 보관함과 동일하게 진화·제왕·완벽한 엑잘·혼돈·휘틀링의 징조·에센스를 직접 바르고 내 PoB 빌드의 DPS·EHP 상승량을 실시간 확인하세요.",
        "Craft items just like the in-game PoE 2 Currency Stash Tab with Tiered Orbs, Omens, Essences, and live PoB DPS/EHP build comparison.",
      ),
      canonicalPath: "/craft",
      lang,
      availableSeoLocales: ["en", "ko", "ja"],
    });
  }, [lang, t]);

  // 규칙 번들 로드
  const loadRules = useCallback(() => {
    const cached = rulesMemoryCache.get(game);
    if (cached) {
      setBundle(cached);
      setBundleLoading(false);
      setBundleError(null);
      return;
    }
    const ctrl = new AbortController();
    setBundleLoading(true);
    setBundleError(null);
    api
      .craftRules(game, ctrl.signal)
      .then((res) => {
        rulesMemoryCache.set(game, res);
        setBundle(res);
        setBundleLoading(false);
      })
      .catch((err) => {
        if (ctrl.signal.aborted) return;
        setBundleError(formatApiError(err, isKo));
        setBundleLoading(false);
      });
    return () => ctrl.abort();
  }, [game, isKo]);

  useEffect(() => loadRules(), [loadRules]);

  // 기본 활성 리그 시세 자동 로드 (상단 드롭다운 노출 없이 가계부 계산에 자동 반영)
  useEffect(() => {
    const ctrl = new AbortController();
    api
      .economyLeagues(game, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        if (!selectedLeague && res.defaultLeague) {
          setSelectedLeague(res.defaultLeague);
        }
      })
      .catch(() => {});
    return () => ctrl.abort();
  }, [game]);

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .craftEconomy(game, selectedLeague || undefined, ctrl.signal)
      .then((res) => {
        if (!ctrl.signal.aborted) setEconomy(res);
      })
      .catch(() => {});
    return () => ctrl.abort();
  }, [game, selectedLeague]);

  const resetHistoryWithItem = useCallback(
    (item: CraftItemState, prng: PrngState, labelKo: string, labelEn: string) => {
      const rootNode: CraftHistoryNode = {
        id: `n-${Date.now()}-0`,
        parentId: null,
        labelKo,
        labelEn,
        item,
        prngState: prng,
        stepSpend: [],
        branchSpend: {},
        diff: EMPTY_DIFF,
        timestamp: Date.now(),
      };
      setHistoryNodes([rootNode]);
      setCurrentNodeId(rootNode.id);
      setRedoStack([]);
      setRecentAddedUids(new Set());
      worker.clearMonteCarlo();
    },
    [worker],
  );

  // 언마운트 시 진행 중인 데스크톱 handoff 요청만 안전하게 정리한다.
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      handoffAbortRef.current?.abort();
    };
  }, []);

  // 클립보드 붙여넣기·데스크톱 앱 handoff가 공유하는 인게임 아이템 정상 반입 경로
  const importCraftItemFromText = useCallback(
    async (text: string, source: "paste" | "desktop", signal?: AbortSignal): Promise<boolean> => {
      if (!compiled) return false;
      const trimmed = text.trim();
      if (!trimmed) return false;
      const res = await api.craftImportText({ game, text: trimmed }, signal);
      if (signal?.aborted || !isMountedRef.current) return false;
      const [hydrated, nextP] = hydrateImportedCraftItem(compiled, res.item, createPrngState());
      const base = compiled.baseById.get(hydrated.baseId);
      if (base?.equipSlots[0]) setTargetEquipSlot(base.equipSlots[0]);
      setHeldTool(null);
      resetHistoryWithItem(
        hydrated,
        nextP,
        source === "desktop"
          ? `인게임 연동 (${hydrated.name})`
          : `클립보드 반입 (${hydrated.name})`,
        source === "desktop"
          ? `Desktop Handoff (${hydrated.name})`
          : `Imported (${hydrated.name})`,
      );
      setStage("workbench");
      if (res.warnings?.length) {
        setBannerNotice({ kind: "warn", text: res.warnings[0] });
      } else {
        setBannerNotice({
          kind: "info",
          text:
            source === "desktop"
              ? t(
                  "데스크톱 앱에서 전달한 인게임 아이템을 작업대에 불러왔습니다.",
                  "Loaded in-game item from desktop app onto the crafting bench.",
                  "デスクトップアプリから送られたゲーム内アイテムを作業台に読み込みました。",
                )
              : t(
                  "인게임 아이템을 작업대에 정확히 불러왔습니다.",
                  "Imported item onto the crafting bench.",
                  "ゲーム内アイテムを作業台に読み込みました。",
                ),
        });
      }
      return true;
    },
    [compiled, game, resetHistoryWithItem, t],
  );

  // 데스크톱 앱에서 전달된 인게임 아이템 원문을 규칙 번들 준비 즉시 작업대로 자동 반입한다.
  useEffect(() => {
    if (!compiled || compiled.bundle.game !== game || !desktopHandoff) return;
    if (desktopHandoff.game !== game) return;
    if (lastConsumedHandoffIdRef.current === desktopHandoff.id) return;

    const handoffId = desktopHandoff.id;
    const handoffRaw = desktopHandoff.raw;
    const handoffKey = `handoff:${handoffId}`;

    lastConsumedHandoffIdRef.current = handoffId;
    lastImportedKeyRef.current = handoffKey;
    onConsumeDesktopHandoffRef.current?.(handoffId);

    handoffAbortRef.current?.abort();
    const ctrl = new AbortController();
    handoffAbortRef.current = ctrl;
    const reqSeq = ++handoffReqSeqRef.current;

    setImportingHandoff(true);
    setStage("workbench");

    void importCraftItemFromText(handoffRaw, "desktop", ctrl.signal)
      .then((ok) => {
        if (!ok || !isMountedRef.current || reqSeq !== handoffReqSeqRef.current) return;
        lastImportedKeyRef.current = handoffKey;
      })
      .catch((err) => {
        if (ctrl.signal.aborted || !isMountedRef.current || reqSeq !== handoffReqSeqRef.current) {
          return;
        }
        setBannerNotice({ kind: "error", text: formatApiError(err, isKo) });
        setPasteDraft(handoffRaw);
        if (!hasCurrentItemRef.current) {
          if (lastImportedKeyRef.current === handoffKey) {
            lastImportedKeyRef.current = "";
          }
          setStage("select_base");
        }
      })
      .finally(() => {
        if (isMountedRef.current && reqSeq === handoffReqSeqRef.current) {
          setImportingHandoff(false);
        }
      });
  }, [compiled, game, desktopHandoff, importCraftItemFromText, isKo]);

  // 초기 아이템 또는 URL(?slot=... / ?base=...) 세팅
  useEffect(() => {
    if (!compiled) return;

    // 1) 장비 탭에서 넘어온 활성 빌드 슬롯 자동 반입
    if (slotParam && activeBuild && activeBuild.game === game) {
      const importKey = `${activeBuild.sessionId}:${slotParam}:${activeBuild.history?.revision ?? 0}`;
      if (lastImportedKeyRef.current === importKey) return;
      lastImportedKeyRef.current = importKey;
      setImportingSlot(true);
      setTargetEquipSlot(slotParam);
      api
        .craftImportSlot(activeBuild.sessionId, slotParam)
        .then((res) => {
          const [hydrated, nextP] = hydrateImportedCraftItem(compiled, res.item, createPrngState());
          resetHistoryWithItem(
            hydrated,
            nextP,
            `장착 장비 불러옴 (${equipmentSlotLabel(slotParam, lang)})`,
            `Loaded equipped item (${slotParam})`,
          );
          setStage("workbench");
          if (res.warnings?.length) {
            setBannerNotice({ kind: "warn", text: res.warnings[0] });
          } else {
            setBannerNotice({
              kind: "info",
              text: t(
                `현재 빌드의 [${equipmentSlotLabel(slotParam, lang)}] 장착 장비를 복제해 작업대에 올렸습니다.`,
                `Cloned equipped [${slotParam}] onto the crafting bench.`,
              ),
            });
          }
        })
        .catch((err) => {
          setBannerNotice({ kind: "error", text: formatApiError(err, isKo) });
          if (historyNodes.length === 0) {
            setStage("select_base");
          }
        })
        .finally(() => setImportingSlot(false));
      return;
    }

    // 2) URL ?base=... 로 진입한 경우 해당 베이스를 즉시 작업대에 올리고 2단계로 진입
    if (baseParam) {
      const baseKey = `base:${baseParam}:${ilvlParam ?? ""}`;
      if (historyNodes.length > 0 && lastImportedKeyRef.current === baseKey) {
        setStage("workbench");
        return;
      }
      const targetBase =
        compiled.baseById.get(baseParam) ?? compiled.baseByName.get(baseParam.toLowerCase());
      if (!targetBase) {
        setStage("select_base");
        return;
      }
      lastImportedKeyRef.current = baseKey;
      const ilvl = ilvlParam ? Number.parseInt(ilvlParam, 10) || 82 : 82;
      const [blank, p1] = createBlankCraftItem(compiled, targetBase.id, ilvl);
      setTargetEquipSlot(targetBase.equipSlots[0] ?? "");
      resetHistoryWithItem(
        blank,
        p1,
        `${targetBase.nameKo || targetBase.name} (iLvl ${blank.itemLevel})`,
        `${targetBase.name} (iLvl ${blank.itemLevel})`,
      );
      setStage("workbench");
      return;
    }

    // 3) 파라미터 없이 /craft로 직접 진입한 경우 베이스 선선택 화면(1단계)을 먼저 연다
    //    (단, 데스크톱 handoff 대기·반입 중이거나 handoff로 불러온 작업대가 열려 있으면 유지한다)
    if (
      !slotParam &&
      !baseParam &&
      !desktopHandoff &&
      !importingHandoff &&
      !lastImportedKeyRef.current.startsWith("handoff:")
    ) {
      setStage("select_base");
    }
  }, [compiled, slotParam, baseParam, ilvlParam, activeBuild?.sessionId, game]);

  const currentNode = useMemo(
    () => historyNodes.find((n) => n.id === currentNodeId) ?? historyNodes[historyNodes.length - 1] ?? null,
    [historyNodes, currentNodeId],
  );
  const currentItem = currentNode?.item ?? null;
  hasCurrentItemRef.current = Boolean(currentItem);
  const currentBase: CraftBaseDef | null = useMemo(
    () => (compiled && currentItem ? compiled.baseById.get(currentItem.baseId) ?? null : null),
    [compiled, currentItem],
  );

  // 포인터 추적 커서 스프라이트 (60~120fps 직접 DOM 이동)
  useEffect(() => {
    if (!heldTool) {
      if (cursorOrbRef.current) cursorOrbRef.current.style.transform = "translate3d(-120px, -120px, 0)";
      return;
    }
    let rafId = 0;
    const syncPos = () => {
      rafId = 0;
      const el = cursorOrbRef.current;
      if (!el) return;
      const { x, y, visible } = pointerPosRef.current;
      el.style.transform = visible
        ? `translate3d(${x + 12}px, ${y + 12}px, 0)`
        : "translate3d(-120px, -120px, 0)";
    };
    const onMove = (e: PointerEvent) => {
      if (e.pointerType === "touch") return;
      pointerPosRef.current = { x: e.clientX, y: e.clientY, visible: true };
      if (!rafId) rafId = window.requestAnimationFrame(syncPos);
    };
    const onBlur = () => {
      pointerPosRef.current.visible = false;
      syncPos();
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    window.addEventListener("blur", onBlur);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("blur", onBlur);
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [heldTool]);

  // 키보드 단축키: Esc 화폐 내려놓기, Ctrl+Z 실행 취소, Ctrl+Y 다시 실행
  const handleUndo = useCallback(() => {
    if (!currentNode || !currentNode.parentId) return;
    setRedoStack((prev) => [currentNode.id, ...prev]);
    setCurrentNodeId(currentNode.parentId);
    setRecentAddedUids(new Set());
  }, [currentNode]);

  const handleRedo = useCallback(() => {
    if (redoStack.length === 0) return;
    const [nextId, ...rest] = redoStack;
    if (historyNodes.some((n) => n.id === nextId)) {
      setCurrentNodeId(nextId);
      setRedoStack(rest);
    }
  }, [redoStack, historyNodes]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.key === "Escape" && heldTool) {
        setHeldTool(null);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !e.shiftKey) {
        e.preventDefault();
        handleUndo();
      } else if (
        ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") ||
        ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "z")
      ) {
        e.preventDefault();
        handleRedo();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [heldTool, handleUndo, handleRedo]);

  const triggerFlash = useCallback((kind: "slam" | "reject") => {
    setWellFlash(null);
    if (flashTimerRef.current) window.clearTimeout(flashTimerRef.current);
    window.requestAnimationFrame(() => {
      setWellFlash(kind);
      flashTimerRef.current = window.setTimeout(() => setWellFlash(null), 230);
    });
  }, []);

  const commitTransition = useCallback(
    (
      action: CraftAction,
      labelKo: string,
      labelEn: string,
      opts?: { keepToolHeld?: boolean; overrideArmedOmenIds?: readonly string[] },
    ) => {
      if (!compiled || !currentNode) return;
      const effectiveArmed = opts?.overrideArmedOmenIds ?? armedOmenIds;
      const res = applyCraftAction(
        compiled,
        currentNode.item,
        action,
        effectiveArmed,
        currentNode.prngState,
      );
      if (!res.applied) {
        triggerFlash("reject");
        playCraftSfx("reject");
        setBannerNotice({
          kind: "error",
          text: (isKo ? res.reasonKo : res.reasonEn) || res.reasonKo || "적용할 수 없습니다.",
        });
        return;
      }

      const isHighTier =
        (action.type === "currency" &&
          ["perfect", "greater", "special"].includes(compiled.currencyById.get(action.currencyId)?.tier ?? "")) ||
        (action.type === "currency" &&
          ["divine", "fracture", "hinekora", "desecrate"].includes(
            compiled.currencyById.get(action.currencyId)?.kind ?? "",
          )) ||
        action.type === "reveal_desecration";

      triggerFlash("slam");
      playCraftSfx(isHighTier ? "high_slam" : "slam");

      const nextBranchSpend = mergeSpendMap(currentNode.branchSpend, res.spend);
      setSessionTotalSpend((prev) => mergeSpendMap(prev, res.spend));

      // 관리자 크래프팅 사용 추이 집계(배치 합산 비컨)
      if (action.type === "reveal_desecration") {
        trackCraftMetric(game, { event: "desecrate_reveal" });
      } else {
        for (const spent of res.spend) {
          if (spent.count <= 0) continue;
          const toolId =
            spent.kind === "currency"
              ? `${compiled.currencyById.get(spent.id)?.kind === "desecrate" ? "desecrate" : "currency"}:${spent.id}`
              : spent.kind === "omen"
                ? `omen:${spent.id}`
                : spent.kind === "essence"
                  ? `essence:${spent.id}`
                  : `rune:${spent.id}`;
          trackCraftMetric(game, { event: "apply", toolId, count: spent.count });
        }
      }

      const nextNode: CraftHistoryNode = {
        id: `n-${Date.now()}-${historyNodes.length}`,
        parentId: currentNode.id,
        labelKo,
        labelEn,
        item: res.item,
        prngState: res.prngState,
        stepSpend: res.spend,
        branchSpend: nextBranchSpend,
        diff: res.diff,
        timestamp: Date.now(),
      };
      setHistoryNodes((prev) => [...prev.slice(-140), nextNode]);
      setCurrentNodeId(nextNode.id);
      setRedoStack([]);

      const highlighted = new Set([...res.diff.addedModUids, ...res.diff.rerolledModUids]);
      setRecentAddedUids(highlighted);
      if (highlightTimerRef.current) window.clearTimeout(highlightTimerRef.current);
      highlightTimerRef.current = window.setTimeout(() => setRecentAddedUids(new Set()), 680);

      // 징조 소진 안전 브레이크: 자동 재적용이 꺼져 있는데 적용 중인 징조가 소모되면 연타 실수를 막기 위해 화폐 선택을 해제한다.
      if (res.omenDepleted && !autoRearmOmens) {
        setArmedOmenIds(res.armedOmenIds);
        setHeldTool(null);
        setBannerNotice({
          kind: "warn",
          text: t(
            "적용한 징조가 발동·소모되어 무보정 연타 실수를 막기 위해 화폐 선택을 일시 해제했습니다.",
            "Active Omen was consumed — paused held currency to prevent an unintended un-omened slam.",
          ),
        });
        return;
      }

      if (!autoRearmOmens) {
        setArmedOmenIds(res.armedOmenIds);
      }
      setBannerNotice(null);

      if (!opts?.keepToolHeld && !pinHeldTool) {
        setHeldTool(null);
      }
    },
    [compiled, currentNode, armedOmenIds, autoRearmOmens, game, isKo, triggerFlash, historyNodes.length, pinHeldTool, t],
  );

  // 현재 활성/호버 중인 도구의 사전 실행 평가(휘틀링 제거 대상 및 히네코라 예지 포함)
  const activeInspectTool = hoveredTool ?? heldTool;
  const activeAction: CraftAction | null = useMemo(() => {
    if (!activeInspectTool) return null;
    return activeInspectTool.type === "currency"
      ? { type: "currency", currencyId: activeInspectTool.id }
      : { type: "essence", essenceId: activeInspectTool.id };
  }, [activeInspectTool]);

  const activePreview = useMemo(() => {
    if (!compiled || !currentNode || !activeAction) return null;
    return evaluateCraftActionPreview(
      compiled,
      currentNode.item,
      activeAction,
      armedOmenIds,
      currentNode.prngState,
    );
  }, [compiled, currentNode, activeAction, armedOmenIds]);

  // 휘틀링의 징조가 켜져 있을 때는 화폐를 아직 안 집었어도 혼돈 기준 제거 대상을 항상 하이라이트한다!
  const whittlingVictimUids = useMemo(() => {
    if (activePreview && activePreview.victimModUids.length > 0) {
      return new Set(activePreview.victimModUids);
    }
    if (!compiled || !currentNode) return new Set<string>();
    const hasWhittleArmed = armedOmenIds.some(
      (id) => compiled.omenById.get(id)?.effect === "remove_lowest_level",
    );
    if (!hasWhittleArmed) return new Set<string>();
    const chaosCur =
      compiled.currencyById.get("chaos") ??
      compiled.bundle.currencies.find((c) => c.kind === "chaos");
    if (!chaosCur) return new Set<string>();
    const prev = evaluateCraftActionPreview(
      compiled,
      currentNode.item,
      { type: "currency", currencyId: chaosCur.id },
      armedOmenIds,
      currentNode.prngState,
    );
    return new Set(prev.victimModUids);
  }, [activePreview, compiled, currentNode, armedOmenIds]);

  const itemSummary = useMemo(
    () => (compiled && currentItem ? buildItemSummaryFromCraftItem(compiled, currentItem, lang) : null),
    [compiled, currentItem, lang],
  );

  const inspectedMods = useMemo(
    () => (compiled && currentItem ? inspectCraftItemMods(compiled, currentItem, lang === "ja" && game === "poe2" ? "ja" : isKo ? "ko" : "en") : []),
    [compiled, currentItem, lang, game, isKo],
  );

  // 활성 PoB 빌드 슬롯 디바운스(260ms) 단일 비행 DPS/EHP 비교
  const candidateEquipSlots = useMemo(() => {
    if (!currentBase) return [];
    if (activeBuild && activeBuild.game === game) {
      const validSlots = new Set(activeBuild.slots.map((s) => s.name));
      const matched = currentBase.equipSlots.filter((s) => validSlots.has(s));
      if (matched.length > 0) return matched.slice(0, 2);
    }
    return currentBase.equipSlots.slice(0, 2);
  }, [currentBase, activeBuild, game]);

  useEffect(() => {
    if (candidateEquipSlots.length > 0 && !candidateEquipSlots.includes(targetEquipSlot)) {
      setTargetEquipSlot(candidateEquipSlots[0]);
    }
  }, [candidateEquipSlots, targetEquipSlot]);

  useEffect(() => {
    if (!activeBuild || activeBuild.game !== game || !itemSummary?.raw || candidateEquipSlots.length === 0) {
      setPobCompareResults([]);
      setPobCompareError(null);
      setPobComparing(false);
      return;
    }
    const ctrl = new AbortController();
    setPobComparing(true);
    const timer = window.setTimeout(() => {
      api
        .compareItemSlots(
          activeBuild.sessionId,
          {
            raw: itemSummary.raw!,
            slots: candidateEquipSlots,
            expectedRevision: activeBuild.history?.revision,
            noInputCache: true,
          },
          ctrl.signal,
        )
        .then((res) => {
          if (ctrl.signal.aborted) return;
          setPobCompareResults(res.results ?? []);
          setPobCompareError(null);
          setPobComparing(false);
        })
        .catch((err) => {
          if (ctrl.signal.aborted) return;
          setPobCompareError(formatApiError(err, isKo));
          setPobComparing(false);
        });
    }, 260);

    return () => {
      window.clearTimeout(timer);
      ctrl.abort();
    };
  }, [activeBuild?.sessionId, activeBuild?.game, activeBuild?.history?.revision, game, itemSummary?.raw, candidateEquipSlots, isKo]);

  // 화폐 분류 (좌측 승급 / 우측 추가·제거·수치 / 우측 특수 / 훼손 심연의 뼈)
  const groupedCurrencies = useMemo(() => {
    if (!compiled) return { left: [], rightMain: [], rightSpecial: [], desecrate: [] };
    const left: CraftCurrencyDef[] = [];
    const rightMain: CraftCurrencyDef[] = [];
    const rightSpecial: CraftCurrencyDef[] = [];
    const desecrate: CraftCurrencyDef[] = [];
    for (const c of compiled.bundle.currencies) {
      if (c.kind === "desecrate") desecrate.push(c);
      else if (LEFT_CURRENCY_KINDS.has(c.kind)) left.push(c);
      else if (RIGHT_SPECIAL_KINDS.has(c.kind)) rightSpecial.push(c);
      else if (RIGHT_MAIN_KINDS.has(c.kind)) rightMain.push(c);
      else rightSpecial.push(c);
    }
    return { left, rightMain, rightSpecial, desecrate };
  }, [compiled]);

  // 현재 베이스에 사용 가능한 에센스 목록
  const applicableEssences = useMemo(() => {
    if (!compiled || !currentBase) return [];
    const q = essenceSearch.trim().toLowerCase();
    return compiled.bundle.essences.filter((ess) => {
      const hasClassMap =
        Object.keys(ess.guaranteedModsByClass ?? {}).length > 0 ||
        Object.keys(ess.outcomesByClass ?? {}).length > 0;
      const modId =
        ess.guaranteedModsByClass[currentBase.itemClass] ??
        ess.guaranteedModsByClass[currentBase.slotGroup];
      const outcomes = (
        ess.outcomesByClass?.[currentBase.itemClass] ??
        ess.outcomesByClass?.[currentBase.slotGroup] ??
        []
      ).filter((c) => {
        const m = compiled.modById.get(c.mod);
        return Boolean(m && (m.essenceOnly || resolveModSpawnWeight(m, currentBase) > 0));
      });
      if (!modId && outcomes.length === 0 && (hasClassMap || !ess.categoryTag)) return false;
      if (!q) return true;
      const mod = modId
        ? compiled.modById.get(modId)
        : outcomes[0]
          ? compiled.modById.get(outcomes[0].mod)
          : undefined;
      const blob = [
        ess.name,
        ess.nameKo,
        ess.categoryTag,
        mod?.name,
        mod?.nameKo,
        ...(mod?.lines.map((l) => `${l.en} ${l.ko ?? ""}`) ?? []),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return blob.includes(q);
    });
  }, [compiled, currentBase, essenceSearch]);

  const socketedEffects = useMemo(
    () => (compiled && currentItem ? getSocketedCraftEffects(compiled, currentItem) : null),
    [compiled, currentItem],
  );
  const activeWarpingTags = socketedEffects?.extraTags ?? [];

  // 현재 베이스에 장착 가능한 룬 / 영혼 핵 목록
  const applicableSocketables = useMemo(() => {
    if (!compiled || !currentBase) return [];
    const q = runeSearch.trim().toLowerCase();
    return compiled.bundle.socketables.filter((s) => {
      const lines = resolveSocketableLinesForBase(s, currentBase, isKo ? "ko" : "en");
      if (lines.length === 0) return false;
      if (!q) return true;
      const entries = resolveSocketableEntriesForBase(s, currentBase);
      const tagWords = entries
        .flatMap((e) => e.addsTags ?? [])
        .map((tg) => `${tg} ${formatCraftWarpingTagLabel(tg, true)} ${formatCraftWarpingTagLabel(tg, false)}`)
        .join(" ");
      return `${s.name} ${s.nameKo ?? ""} ${lines.join(" ")} ${tagWords}`.toLowerCase().includes(q);
    });
  }, [compiled, currentBase, runeSearch, isKo]);

  // 현재 베이스에 등장 가능한 전체 후보 접사 목록 (목표 자동 굴림 & 등장 가능 어픽스 탭 공용)
  const candidatePoolAll = useMemo(() => {
    if (!compiled || !currentItem || !currentBase) return [];
    const minModLevel =
      heldTool?.type === "currency"
        ? compiled.currencyById.get(heldTool.id)?.minModLevel ?? 1
        : 1;
    // 빈 희귀 상태 기준으로 현재 iLvl + 장착 룬 태그 + 화폐 컷오프에서 뜰 수 있는 전체 후보를 보여준다.
    const virtualRare: CraftItemState = {
      ...currentItem,
      rarity: currentBase.allowedRarities.includes("RARE") ? "RARE" : "MAGIC",
      mods: [],
      lockedLines: [],
    };
    const pool = getEligibleCandidateMods(compiled, virtualRare, { minModLevel });
    return pool.candidates.map((c) => c.mod);
  }, [compiled, currentItem, currentBase, heldTool]);

  const candidateAffixFamilyCount = useMemo(() => {
    if (!compiled) return 0;
    const keys = new Set<string>();
    for (const mod of candidatePoolAll) {
      const warpTag = getModWarpingInfluenceTag(compiled, mod) ?? "";
      keys.add(`${mod.affixType}:${(mod.group || mod.id).toLowerCase()}:${warpTag}`);
    }
    return keys.size;
  }, [compiled, candidatePoolAll]);

  const currentModIdSet = useMemo(
    () => new Set((currentItem?.mods ?? []).map((m) => m.modId)),
    [currentItem?.mods],
  );

  const currentModGroupSet = useMemo(() => {
    const out = new Set<string>();
    if (!compiled || !currentItem) return out;
    for (const m of currentItem.mods) {
      const grp = compiled.modById.get(m.modId)?.group;
      if (grp) out.add(grp.toLowerCase());
    }
    return out;
  }, [compiled, currentItem]);

  const heldCutoffLabel = useMemo(() => {
    if (!compiled || heldTool?.type !== "currency") return null;
    const cur = compiled.currencyById.get(heldTool.id);
    if (!cur || cur.minModLevel <= 1) return null;
    const name = (isKo ? cur.nameKo : cur.name) || cur.name;
    return isKo
      ? `${name} 최소 레벨 컷오프 적용 (Lv.${cur.minModLevel}+)`
      : `${name} cutoff active (Lv.${cur.minModLevel}+)`;
  }, [compiled, heldTool, isKo]);

  const handleToggleTargetGroup = useCallback((group: string) => {
    setTargetGroups((prev) => {
      if (prev.includes(group)) return prev.filter((g) => g !== group);
      if (prev.length >= 3) return prev;
      return [...prev, group];
    });
  }, []);

  const distinctTargetableGroups = useMemo(() => {
    const map = new Map<
      string,
      { group: string; sampleLine: string; affixType: string; warpingTag: string | null; topLevel: number }
    >();
    const targetLang = lang === "ja" && game === "poe2" ? "ja" : isKo ? "ko" : "en";
    for (const mod of candidatePoolAll) {
      if (!mod.group) continue;
      const existing = map.get(mod.group);
      if (existing && existing.topLevel >= mod.level) continue;
      const sampleLine = formatModRangeTemplate(mod, targetLang) || mod.group;
      const warpingTag = compiled ? getModWarpingInfluenceTag(compiled, mod) : null;
      map.set(mod.group, {
        group: mod.group,
        sampleLine,
        affixType: mod.affixType,
        warpingTag,
        topLevel: mod.level,
      });
    }
    return [...map.values()].sort((a, b) => {
      const aw = a.warpingTag ? 1 : 0;
      const bw = b.warpingTag ? 1 : 0;
      if (aw !== bw) return bw - aw;
      if (a.affixType !== b.affixType) return a.affixType === "Prefix" ? -1 : 1;
      return b.topLevel - a.topLevel;
    });
  }, [candidatePoolAll, compiled, game, isKo, lang]);

  // 가계부 시세 합산 (미확인 항목은 0 처리하지 않고 unpricedCount로 분리!)
  const computeSpendValuation = useCallback(
    (spendMap: Record<string, CraftSpendEntry>) => {
      let divineTotal = 0;
      let exaltedTotal = 0;
      let pricedKinds = 0;
      let unpricedItems = 0;
      const rows: Array<{
        key: string;
        name: string;
        iconUrl?: string | null;
        count: number;
        divineEach: number | null;
        exaltedEach: number | null;
      }> = [];

      for (const [key, entry] of Object.entries(spendMap)) {
        if (!compiled || entry.count <= 0) continue;
        const meta =
          entry.kind === "currency"
            ? compiled.currencyById.get(entry.id)
            : entry.kind === "omen"
              ? compiled.omenById.get(entry.id)
              : entry.kind === "essence"
                ? compiled.essenceById.get(entry.id)
                : compiled.socketableById.get(entry.id);
        const dispName = (isKo ? meta?.nameKo : meta?.name) || meta?.name || entry.id;
        const price =
          economy?.prices?.[entry.id] ??
          (meta?.economyName ? economy?.prices?.[meta.economyName] : undefined) ??
          (meta?.name ? economy?.prices?.[meta.name] : undefined);
        const divEach = price?.divine ?? null;
        const exEach =
          price?.exalted ??
          (divEach !== null && economy?.divineToExalted ? divEach * economy.divineToExalted : null);
        if (divEach !== null) {
          divineTotal += divEach * entry.count;
          if (exEach !== null) exaltedTotal += exEach * entry.count;
          pricedKinds += 1;
        } else {
          unpricedItems += entry.count;
        }
        rows.push({
          key,
          name: dispName,
          iconUrl: meta?.iconUrl,
          count: entry.count,
          divineEach: divEach,
          exaltedEach: exEach,
        });
      }
      rows.sort((a, b) => (b.divineEach ?? 0) * b.count - (a.divineEach ?? 0) * a.count || b.count - a.count);
      return { rows, divineTotal, exaltedTotal, pricedKinds, unpricedItems };
    },
    [compiled, economy, isKo],
  );

  const branchValuation = useMemo(
    () => computeSpendValuation(currentNode?.branchSpend ?? {}),
    [computeSpendValuation, currentNode?.branchSpend],
  );

  // 몬테카를로 시뮬레이션 시행당 평균 기대 비용(Div/Ex 환산 + 주요 소모 화폐 아이콘)
  const monteCarloValuation = useMemo(() => {
    const mc = worker.monteCarloResult;
    if (!mc) return null;
    const spendMap: Record<string, CraftSpendEntry> = {};
    for (const [key, count] of Object.entries(mc.meanSpendAllTrials ?? {})) {
      if (!(count > 0)) continue;
      const sep = key.indexOf(":");
      if (sep <= 0) continue;
      const kind = key.slice(0, sep) as CraftSpendEntry["kind"];
      const id = key.slice(sep + 1);
      spendMap[key] = { kind, id, count };
    }
    return computeSpendValuation(spendMap);
  }, [computeSpendValuation, worker.monteCarloResult]);

  const pickUpTool = (tool: NonNullable<HeldTool>) => {
    if (heldTool && heldTool.type === tool.type && heldTool.id === tool.id) {
      setHeldTool(null);
      return;
    }
    setHeldTool(tool);
    playCraftSfx("pickup");
  };

  const handleSlamWell = (e: React.MouseEvent) => {
    if (!heldTool || !compiled) {
      setBannerNotice({
        kind: "info",
        text: t(
          "먼저 좌·우 보관함의 화폐나 에센스를 우클릭(또는 클릭)해 집은 뒤 중앙 아이템을 클릭하세요.",
          "Right-click (or click) a currency or essence first, then click the center item to apply.",
        ),
      });
      return;
    }
    const keepHeld = e.shiftKey || pinHeldTool;
    if (heldTool.type === "currency") {
      const cur = compiled.currencyById.get(heldTool.id);
      commitTransition(
        { type: "currency", currencyId: heldTool.id },
        cur?.nameKo || cur?.name || heldTool.id,
        cur?.name || heldTool.id,
        { keepToolHeld: keepHeld },
      );
    } else {
      const ess = compiled.essenceById.get(heldTool.id);
      commitTransition(
        { type: "essence", essenceId: heldTool.id },
        ess?.nameKo || ess?.name || heldTool.id,
        ess?.name || heldTool.id,
        { keepToolHeld: keepHeld },
      );
    }
  };

  const handlePasteImport = async () => {
    if (!compiled || !pasteDraft.trim()) return;
    setPasteBusy(true);
    setPasteError(null);
    try {
      await importCraftItemFromText(pasteDraft, "paste");
      setPasteModalOpen(false);
      setPasteDraft("");
    } catch (err) {
      setPasteError(formatApiError(err, isKo));
    } finally {
      setPasteBusy(false);
    }
  };

  const handleLoadEquippedSlot = (slotName: string) => {
    if (!activeBuild) return;
    onNavigate(craftPath({ game, slot: slotName }), true);
  };

  const handleEquipCraftedToBuild = async () => {
    if (!onEquipToBuild || !activeBuild || !itemSummary?.raw || !targetEquipSlot) return;
    setEquippingBusy(true);
    try {
      await onEquipToBuild(targetEquipSlot, itemSummary.raw, activeBuild.history?.revision);
      trackCraftMetric(game, { event: "equip_build" });
      playCraftSfx("success");
      setBannerNotice({
        kind: "info",
        text: t(
          `제작한 아이템을 내 빌드의 [${equipmentSlotLabel(targetEquipSlot, lang)}] 슬롯에 장착했습니다!`,
          `Equipped crafted item into [${targetEquipSlot}]!`,
        ),
      });
    } catch (err) {
      setBannerNotice({ kind: "error", text: formatApiError(err, isKo) });
    } finally {
      setEquippingBusy(false);
    }
  };

  const heldMeta = useMemo(() => {
    if (!compiled || !heldTool) return null;
    return heldTool.type === "currency"
      ? compiled.currencyById.get(heldTool.id) ?? null
      : compiled.essenceById.get(heldTool.id) ?? null;
  }, [compiled, heldTool]);

  // 활성 빌드의 크래프팅 가능 장착 슬롯 목록 (유니크 제외 일반/마법/희귀 장착 슬롯)
  const craftableEquippedSlots = useMemo(() => {
    if (!activeBuild || activeBuild.game !== game) return [];
    return activeBuild.slots.filter((s) => {
      if (!s.item) return false;
      const r = (s.item.rarity || "").toUpperCase();
      return r === "NORMAL" || r === "MAGIC" || r === "RARE";
    });
  }, [activeBuild, game]);

  const handlePickBaseFromSelector = (base: CraftBaseDef, itemLevel: number) => {
    if (!compiled) return;
    const clampedIlvl = Math.max(1, Math.min(100, Math.max(base.reqLevel || 1, Math.round(itemLevel))));
    const [blank, p1] = createBlankCraftItem(compiled, base.id, clampedIlvl);
    if (base.equipSlots[0]) setTargetEquipSlot(base.equipSlots[0]);
    lastImportedKeyRef.current = `base:${base.name}:${blank.itemLevel}`;
    setHeldTool(null);
    resetHistoryWithItem(
      blank,
      p1,
      `${base.nameKo || base.name} (iLvl ${blank.itemLevel})`,
      `${base.name} (iLvl ${blank.itemLevel})`,
    );
    setStage("workbench");
    trackCraftMetric(game, { event: "select_base", baseName: base.name });
    onNavigate(craftPath({ game, base: base.name, ilvl: blank.itemLevel }), true);
  };

  const pasteButtonLabel =
    game === "poe2"
      ? t("아이템 붙여넣기 (Ctrl+C)", "Paste Item (Ctrl+C)", "アイテム貼付 (Ctrl+C)")
      : t("아이템 붙여넣기 (Ctrl+Alt+C)", "Paste Item (Ctrl+Alt+C)", "アイテム貼付 (Ctrl+Alt+C)");

  const renderPasteModal = () =>
    pasteModalOpen ? (
      <div className="craft-modal-backdrop" onClick={() => setPasteModalOpen(false)}>
        <div className="craft-modal" onClick={(e) => e.stopPropagation()}>
          <div className="craft-card-head">
            <h2>{t("인게임 아이템 붙여넣어 크래프팅 이어하기", "Import In-Game Item to Craft")}</h2>
            <button type="button" className="craft-sim-btn" onClick={() => setPasteModalOpen(false)}>
              <X size={14} />
            </button>
          </div>
          <p style={{ margin: 0, fontSize: 12, color: "var(--cs-dim)" }}>
            {game === "poe2"
              ? t(
                  "PoE 2 인게임 아이템 위에서 Ctrl+C로 복사한 한글·영문 텍스트(PoE 2는 Ctrl+C가 기본 고급 설명 복사입니다)나 PoB 원문을 붙여넣으세요.",
                  "Paste PoE 2 in-game item text copied with Ctrl+C (advanced copy by default in PoE 2) or PoB raw text.",
                )
              : t(
                  "인게임 아이템 위에서 Ctrl+Alt+C(고급 설명 복사 권장) 또는 Ctrl+C로 복사한 한글·영문 텍스트나 PoB 원문을 붙여넣으세요.",
                  "Paste in-game Ctrl+Alt+C (recommended for exact tiers) or Ctrl+C item text (KO/EN) or PoB raw text.",
                )}
          </p>
          <textarea
            value={pasteDraft}
            onChange={(e) => setPasteDraft(e.target.value)}
            placeholder={t("아이템 종류: 반지\n희귀도: 희귀\n...", "Item Class: Rings\nRarity: Rare\n...")}
            autoFocus
          />
          {pasteError && <div style={{ color: "#fca5a5", fontSize: 12 }}>{pasteError}</div>}
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
            <button type="button" className="craft-sim-btn" onClick={() => setPasteModalOpen(false)}>
              {t("취소", "Cancel")}
            </button>
            <button
              type="button"
              className="craft-sim-btn is-gold"
              disabled={pasteBusy || !pasteDraft.trim()}
              onClick={() => void handlePasteImport()}
            >
              {pasteBusy ? <Loader2 size={13} className="spin" /> : <ClipboardPaste size={13} />}
              <span>{t("작업대로 불러오기", "Load onto Bench")}</span>
            </button>
          </div>
        </div>
      </div>
    ) : null;

  const waitingDesktopHandoff = Boolean(
    importingHandoff ||
      (desktopHandoff &&
        desktopHandoff.game === game &&
        lastConsumedHandoffIdRef.current !== desktopHandoff.id),
  );

  if (bundleLoading || ((importingSlot || waitingDesktopHandoff) && !currentItem)) {
    return (
      <main className="craft-sim-page">
        <PobLoadMask
          variant="section"
          label={
            waitingDesktopHandoff
              ? t(
                  "인게임 아이템을 작업대로 불러오는 중…",
                  "Loading in-game item onto bench…",
                  "ゲーム内アイテムを作業台に読み込み中…",
                )
              : importingSlot
                ? t("장착 장비를 작업대로 불러오는 중…", "Loading equipped item onto bench…")
                : t("인게임 크래프팅 규칙 팩을 불러오는 중…", "Loading crafting rules pack…")
          }
        />
      </main>
    );
  }

  if (bundleError || !compiled) {
    return (
      <main className="craft-sim-page" style={{ padding: 32 }}>
        <div className="craft-card" style={{ maxWidth: 560, margin: "24px auto" }}>
          <h2>{t("크래프팅 규칙 팩을 불러오지 못했습니다", "Could not load crafting rules")}</h2>
          <p style={{ color: "var(--cs-dim)", fontSize: 13 }}>
            {bundleError || t("지원 준비 중인 게임 버전입니다.", "Rules pack unavailable.")}
          </p>
          <div>
            <button type="button" className="craft-sim-btn is-gold" onClick={() => loadRules()}>
              <RotateCcw size={14} /> {t("다시 시도", "Retry")}
            </button>
          </div>
        </div>
      </main>
    );
  }

  // 1단계: 베이스 선선택 화면 (/craft 직접 진입 또는 '베이스 변경' 클릭 시 표시)
  if (stage === "select_base" || !currentItem || !currentBase) {
    const activeBenchLabel = currentBase
      ? (isKo ? currentBase.nameKo : currentBase.name) || currentBase.name
      : undefined;
    return (
      <>
        {bannerNotice && (
          <div
            role="alert"
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 10,
              flexWrap: "wrap",
              padding: "10px 18px",
              fontSize: 12.5,
              borderBottom:
                bannerNotice.kind === "error"
                  ? "1px solid rgba(248, 113, 113, 0.42)"
                  : "1px solid rgba(223, 190, 127, 0.3)",
              background:
                bannerNotice.kind === "error"
                  ? "rgba(127, 29, 29, 0.38)"
                  : "rgba(34, 28, 20, 0.85)",
              color:
                bannerNotice.kind === "error"
                  ? "#fecaca"
                  : bannerNotice.kind === "warn"
                    ? "#fde68a"
                    : "#a5f3fc",
            }}
          >
            <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
              <ShieldAlert size={15} />
              <span>{bannerNotice.text}</span>
            </span>
            <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              {pasteDraft.trim() && (
                <button
                  type="button"
                  className="craft-sim-btn"
                  onClick={() => {
                    setPasteError(bannerNotice.kind === "error" ? bannerNotice.text : null);
                    setPasteModalOpen(true);
                  }}
                >
                  <ClipboardPaste size={13} />
                  <span>{t("전달된 원문 확인", "Inspect Pasted Text")}</span>
                </button>
              )}
              <button
                type="button"
                className="craft-sim-btn"
                onClick={() => setBannerNotice(null)}
                aria-label={t("안내 닫기", "Dismiss notice")}
              >
                <X size={13} />
              </button>
            </span>
          </div>
        )}
        <CraftBaseSelector
          game={game}
          lang={lang}
          bases={compiled.bundle.bases}
          weightModel={compiled.bundle.weightModel}
          initialIlvl={currentItem?.itemLevel ?? (ilvlParam ? Number.parseInt(ilvlParam, 10) || 82 : 82)}
          selectedBaseId={currentBase?.id ?? null}
          hasActiveWorkbench={Boolean(currentItem && currentBase)}
          activeWorkbenchLabel={activeBenchLabel}
          craftableEquippedSlots={craftableEquippedSlots}
          importingSlot={importingSlot}
          hasActiveBuild={Boolean(activeBuild && activeBuild.game === game)}
          onSelectBase={handlePickBaseFromSelector}
          onSelectEquippedSlot={handleLoadEquippedSlot}
          onOpenPasteModal={() => setPasteModalOpen(true)}
          onReturnToWorkbench={currentItem && currentBase ? () => setStage("workbench") : undefined}
          onReturnToBuild={onReturnToBuild}
        />
        {renderPasteModal()}
      </>
    );
  }

  const affixCounts = countItemAffixes(currentItem);
  const affixLimits = getAffixLimits(currentBase, currentItem.rarity, currentItem, compiled);
  const selectedCompare =
    pobCompareResults.find((r) => r.slot === targetEquipSlot) ?? pobCompareResults[0] ?? null;

  const divineCurrencyMeta =
    compiled.currencyById.get("divine") ??
    compiled.bundle.currencies.find((c) => c.kind === "divine" && c.tier === "normal");
  const exaltedCurrencyMeta =
    compiled.currencyById.get("exalt") ??
    compiled.bundle.currencies.find((c) => c.kind === "exalt" && c.tier === "normal");

  const renderCurrencyAmount = (
    kind: "divine" | "exalt",
    amount: number,
    opts?: { muted?: boolean; zeroFallback?: boolean },
  ) => {
    const meta = kind === "divine" ? divineCurrencyMeta : exaltedCurrencyMeta;
    const fullName =
      kind === "divine"
        ? t("신성한 오브", "Divine Orb", "神のオーブ")
        : t("엑잘티드 오브", "Exalted Orb", "高貴なオーブ");
    const shortUnit = kind === "divine" ? "Div" : "Ex";
    const formatted = opts?.zeroFallback
      ? "0"
      : kind === "divine"
        ? amount >= 100
          ? amount.toFixed(1)
          : amount.toFixed(2)
        : amount >= 100
          ? Math.round(amount).toLocaleString()
          : amount.toFixed(1);
    return (
      <span
        className={`craft-cost-token is-${kind} ${opts?.muted ? "is-muted" : ""}`}
        title={`${formatted} ${fullName}`}
        aria-label={`${formatted} ${fullName}`}
      >
        {meta?.iconUrl ? (
          <img src={meta.iconUrl} alt={fullName} width={16} height={16} />
        ) : (
          <span className="craft-cost-unit-fallback">{shortUnit}</span>
        )}
        <strong>{formatted}</strong>
      </span>
    );
  };

  const readAnchorRect = (el: HTMLElement) => {
    const r = el.getBoundingClientRect();
    return {
      top: r.top,
      left: r.left,
      right: r.right,
      bottom: r.bottom,
      width: r.width,
      height: r.height,
    };
  };

  const openCurrencyTooltip = (
    cur: CraftCurrencyDef,
    prev: ReturnType<typeof evaluateCraftActionPreview>,
    el: HTMLElement,
  ) => {
    const dispName = (isKo ? cur.nameKo : cur.name) || cur.name;
    const rawDesc = (isKo ? cur.descKo : cur.descEn) || cur.descEn || "";
    const badges: CraftHoverTooltipData["badges"] = [];
    if (cur.kind === "desecrate") {
      badges.push({ label: t("훼손 (심연의 뼈)", "Desecration Bone"), variant: "teal" });
      if (cur.maxItemLevel && cur.maxItemLevel > 0) {
        badges.push({ label: `iLvl ≤ ${cur.maxItemLevel}`, variant: "muted" });
      } else if (cur.minModLevel > 1) {
        badges.push({ label: t(`고대 (최소 Lv.${cur.minModLevel}+)`, `Ancient (Lv.${cur.minModLevel}+)`), variant: "gold" });
      } else if (cur.extraTags?.includes("breach_desecration")) {
        badges.push({ label: t("별세계(균열) 속성", "Otherworldly (Breach)"), variant: "blue" });
      } else {
        badges.push({ label: t("보존됨 (전 레벨)", "Preserved (Any iLvl)"), variant: "muted" });
      }
    } else if (cur.tier === "greater") {
      badges.push({
        label: cur.minModLevel > 1 ? t(`상급 (최소 Lv.${cur.minModLevel}+)`, `Greater (Lv.${cur.minModLevel}+)`) : t("상급", "Greater"),
        variant: "blue",
      });
    } else if (cur.tier === "perfect") {
      badges.push({
        label: cur.minModLevel > 1 ? t(`완벽 (최소 Lv.${cur.minModLevel}+)`, `Perfect (Lv.${cur.minModLevel}+)`) : t("완벽", "Perfect"),
        variant: "gold",
      });
    } else {
      badges.push({ label: t("화폐", "Currency"), variant: "muted" });
    }
    if (prev.triggeredOmens.length > 0) {
      badges.push({
        label: prev.triggeredOmens.map((o) => (isKo ? o.nameKo : o.name) || o.name).join(" + "),
        variant: "red",
      });
    }
    const boneSlotSummary =
      cur.kind === "desecrate" && cur.usableItemClasses?.length
        ? cur.usableItemClasses.includes("Bow")
          ? t("무기 · 화살통", "Weapons & Quiver")
          : cur.usableItemClasses.includes("Body Armour")
            ? t("방어구 · 방패 · 집중구", "Armour, Shields & Focus")
            : cur.usableItemClasses.includes("Ring")
              ? t("반지 · 목걸이 · 허리띠", "Rings, Amulets & Belts")
              : cur.usableItemClasses.includes("Jewel")
                ? t("주얼", "Jewels")
                : cur.usableItemClasses.join(", ")
        : null;
    const statusText = !prev.canApply
      ? (isKo ? prev.reasonKo : prev.reasonEn) || prev.reasonKo
      : prev.candidateCount > 0
        ? prev.bestTier !== null && prev.worstTier !== null
          ? t(
              `현재 장비 가능 후보 ${prev.candidateCount}종 (T${prev.bestTier}~T${prev.worstTier})`,
              `${prev.candidateCount} eligible mods (T${prev.bestTier}–T${prev.worstTier})`,
            )
          : t(`현재 장비 가능 후보 ${prev.candidateCount}종`, `${prev.candidateCount} eligible outcomes`)
        : t("현재 장비에 바로 적용 가능", "Ready to apply to current item");

    setHoverTip({
      tone: cur.kind === "desecrate" ? "socketable" : "currency",
      title: dispName,
      subtitle: isKo && cur.nameKo && cur.nameKo !== cur.name ? cur.name : undefined,
      iconUrl: cur.iconUrl,
      badges,
      descriptionLines: rawDesc
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean),
      sectionLabel: boneSlotSummary ? t("적용 가능 장비", "Usable on") : undefined,
      modLines: boneSlotSummary ? [{ text: boneSlotSummary }] : undefined,
      statusText,
      statusTone: prev.canApply ? "ok" : "blocked",
      footerHint:
        cur.kind === "desecrate"
          ? t("클릭으로 집기 → 좌측 희귀 아이템 클릭 시 영혼의 우물 3지선다 열림", "Click to pick up → click Rare item on left to open Well of Souls 3-pick")
          : t("클릭/우클릭으로 집기 → 좌측 아이템 클릭 적용", "Click/Right-click to pick up → click item on left"),
      anchorRect: readAnchorRect(el),
    });
  };

  const openOmenTooltip = (omen: CraftOmenDef, active: boolean, el: HTMLElement) => {
    const dispName = (isKo ? omen.nameKo : omen.name) || omen.name;
    const rawDesc = (isKo ? omen.descKo : omen.descEn) || omen.descEn || "";
    const linkedNames = omen.appliesTo
      .map((cid) => {
        const c = compiled.currencyById.get(cid);
        return c ? (isKo ? c.nameKo : c.name) || c.name : cid;
      })
      .filter(Boolean);
    setHoverTip({
      tone: "omen",
      title: dispName,
      subtitle: isKo && omen.nameKo && omen.nameKo !== omen.name ? omen.name : undefined,
      iconUrl: omen.iconUrl,
      badges: [
        { label: t("징조 (Omen)", "Omen"), variant: "red" },
        {
          label: active ? t("현재 적용 중", "Active") : t("클릭 시 적용", "Click to enable"),
          variant: active ? "gold" : "muted",
        },
      ],
      descriptionLines: rawDesc
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean),
      sectionLabel: linkedNames.length > 0 ? t("연동 화폐", "Applies to") : undefined,
      modLines:
        linkedNames.length > 0
          ? [{ text: linkedNames.join(" · ") }]
          : undefined,
      footerHint: t("클릭하여 적용/해제 · 같은 방향 징조는 자동 교체됩니다", "Click to toggle · conflicting directional Omens swap automatically"),
      anchorRect: readAnchorRect(el),
    });
  };

  const openEssenceTooltip = (ess: CraftEssenceDef, el: HTMLElement) => {
    const dispName = (isKo ? ess.nameKo : ess.name) || ess.name;
    const tierLabelMap: Record<CraftEssenceDef["tier"], [string, string]> = {
      lesser: ["하위 에센스", "Lesser Essence"],
      normal: ["일반 에센스", "Essence"],
      greater: ["상위 에센스", "Greater Essence"],
      perfect: ["완벽한 에센스", "Perfect Essence"],
      corrupted: ["타락 에센스", "Corrupted Essence"],
      alloy: ["합금 에센스", "Alloy Essence"],
    };
    const kindDescMap: Record<CraftEssenceDef["kind"], [string, string]> = {
      normal_to_magic: [
        "일반 아이템을 지정 속성이 보장된 마법 아이템으로 업그레이드합니다.",
        "Upgrades a Normal item to Magic with a guaranteed modifier.",
      ],
      magic_to_rare: [
        "마법 아이템을 지정 속성이 보장된 희귀 아이템으로 업그레이드합니다.",
        "Upgrades a Magic item to Rare with a guaranteed modifier.",
      ],
      rare_replace_one: [
        "희귀 아이템의 무작위 속성 1개를 제거하고 지정 속성으로 교체합니다.",
        "Removes a random modifier from a Rare item and replaces it with a guaranteed modifier.",
      ],
    };
    const [tierKo, tierEn] = tierLabelMap[ess.tier] ?? ["에센스", "Essence"];
    const [kindKo, kindEn] = kindDescMap[ess.kind] ?? ["", ""];
    const customDesc = (isKo ? ess.descKo : ess.descEn) || "";

    const modId =
      ess.guaranteedModsByClass[currentBase.itemClass] ??
      ess.guaranteedModsByClass[currentBase.slotGroup];
    const guaranteedMod = modId ? compiled.modById.get(modId) : undefined;
    const outcomes = (
      ess.outcomesByClass?.[currentBase.itemClass] ??
      ess.outcomesByClass?.[currentBase.slotGroup] ??
      []
    )
      .map((c) => compiled.modById.get(c.mod))
      .filter((m): m is NonNullable<typeof m> =>
        Boolean(m && (m.essenceOnly || resolveModSpawnWeight(m, currentBase) > 0)),
      );

    const modLines: NonNullable<CraftHoverTooltipData["modLines"]> = [];
    if (guaranteedMod) {
      for (const l of guaranteedMod.lines) {
        modLines.push({
          prefixBadge: guaranteedMod.affixType === "Prefix" ? t("접두", "P") : t("접미", "S"),
          prefixTone: guaranteedMod.affixType === "Prefix" ? "prefix" : "suffix",
          text: formatRolledLine(l, l.ranges.map(([, hi]) => hi), isKo ? "ko" : "en", true),
        });
      }
    } else if (outcomes.length > 0) {
      if (ess.display?.lines?.length) {
        for (const dl of ess.display.lines) {
          modLines.push({
            prefixBadge: t(`${outcomes.length}종`, `${outcomes.length}x`),
            prefixTone: "muted",
            text: formatRolledLine(dl, dl.ranges.map(([, hi]) => hi), isKo ? "ko" : "en", true),
          });
        }
      }
      for (const om of outcomes.slice(0, 5)) {
        const lineText = om.lines
          .map((l) => formatRolledLine(l, l.ranges.map(([, hi]) => hi), isKo ? "ko" : "en", true))
          .join(" / ");
        modLines.push({
          prefixBadge: om.affixType === "Prefix" ? t("접두", "P") : t("접미", "S"),
          prefixTone: om.affixType === "Prefix" ? "prefix" : "suffix",
          text: lineText,
        });
      }
      if (outcomes.length > 5) {
        modLines.push({
          text: t(`외 ${outcomes.length - 5}종 후보 중 1개 부여`, `…and ${outcomes.length - 5} more possible outcomes`),
        });
      }
    }

    const prev = evaluateCraftActionPreview(
      compiled,
      currentItem,
      { type: "essence", essenceId: ess.id },
      armedOmenIds,
      currentNode!.prngState,
    );

    const baseDisp = (isKo ? currentBase.nameKo : currentBase.name) || currentBase.name;
    setHoverTip({
      tone: "essence",
      title: dispName,
      subtitle: isKo && ess.nameKo && ess.nameKo !== ess.name ? ess.name : undefined,
      iconUrl: ess.iconUrl,
      badges: [
        {
          label: t(tierKo, tierEn),
          variant: ess.tier === "perfect" || ess.tier === "corrupted" ? "gold" : "blue",
        },
        {
          label:
            ess.kind === "rare_replace_one"
              ? t("희귀 1옵션 교체", "Rare Replace 1")
              : ess.kind === "magic_to_rare"
                ? t("마법 → 희귀", "Magic → Rare")
                : t("일반 → 마법", "Normal → Magic"),
          variant: "muted",
        },
      ],
      descriptionLines: (customDesc || t(kindKo, kindEn))
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean),
      sectionLabel:
        modLines.length > 0
          ? t(`현재 장비(${baseDisp}) 보장 속성`, `Guaranteed mod on ${baseDisp}`)
          : undefined,
      modLines,
      statusText: prev.canApply
        ? t("현재 장비에 적용 가능", "Ready to apply to current item")
        : (isKo ? prev.reasonKo : prev.reasonEn) || prev.reasonKo,
      statusTone: prev.canApply ? "ok" : "blocked",
      footerHint: t("클릭으로 집기 → 좌측 아이템 클릭 적용 · 더블클릭 즉시 적용", "Click to pick up · Double-click to apply immediately"),
      anchorRect: readAnchorRect(el),
    });
  };

  const resolveTargetSocketIndex = (item: CraftItemState, preferredIdx: number): number => {
    if (item.sockets <= 0) return 0;
    const clamped = Math.min(preferredIdx, item.sockets - 1);
    const curId = item.runes[clamped];
    const curBound = Boolean(curId && compiled.socketableById.get(curId)?.isSocketBound);
    if (!curBound) return clamped;
    // 선택된 소켓이 귀속 룬으로 잠겨 있으면 비어 있거나 교체 가능한 다른 소켓을 자동 선택한다.
    for (let i = 0; i < item.sockets; i += 1) {
      if (!item.runes[i]) return i;
    }
    for (let i = 0; i < item.sockets; i += 1) {
      const rid = item.runes[i];
      if (!rid || !compiled.socketableById.get(rid)?.isSocketBound) return i;
    }
    return clamped;
  };

  const openSocketableTooltip = (sock: CraftSocketableDef, el: HTMLElement) => {
    const dispName = (isKo ? sock.nameKo : sock.name) || sock.name;
    const entries = resolveSocketableEntriesForBase(sock, currentBase);
    const lines = resolveSocketableLinesForBase(sock, currentBase, isKo ? "ko" : "en");
    const bondedLines = entries.flatMap((entry) => {
      const b = entry.bonded;
      if (!b) return [];
      return (isKo && b.ko?.length ? b.ko : lang === "ja" && b.ja?.length ? b.ja : b.en) ?? [];
    });
    const addedTags = [...new Set(entries.flatMap((e) => e.addsTags ?? []))];
    const suffixDelta = entries.reduce((acc, e) => Math.max(acc, e.maxSuffixesDelta ?? 0), 0);
    const limitBadge =
      typeof sock.limit === "number"
        ? t(`장비당 최대 ${sock.limit}개`, `Limit: ${sock.limit}`)
        : sock.limit
          ? (isKo ? sock.limit.ko : sock.limit.en) || t(`동일 룬 최대 ${sock.limit.count}개`, `Limit: ${sock.limit.count}`)
          : null;
    const baseDisp = (isKo ? currentBase.nameKo : currentBase.name) || currentBase.name;
    const targetIdx = resolveTargetSocketIndex(currentItem, activeSocketIdx);
    const sockPreview =
      currentItem.sockets > 0 && currentNode
        ? evaluateCraftActionPreview(
            compiled,
            currentItem,
            { type: "socket_rune", socketIndex: targetIdx, socketableId: sock.id },
            armedOmenIds,
            currentNode.prngState,
          )
        : null;
    const modLines: NonNullable<CraftHoverTooltipData["modLines"]> = lines.map((text) => ({ text }));
    for (const bLine of bondedLines) {
      modLines.push({
        prefixBadge: t("결속", "Bonded"),
        prefixTone: "muted",
        text: bLine,
      });
    }
    setHoverTip({
      tone: "socketable",
      title: dispName,
      subtitle: isKo && sock.nameKo && sock.nameKo !== sock.name ? sock.name : undefined,
      iconUrl: sock.iconUrl,
      badges: [
        {
          label: sock.kind === "soul_core" ? t("영혼 핵", "Soul Core") : t("룬", "Rune"),
          variant: "teal",
        },
        ...addedTags.map((tg) => ({
          label: t(`${formatCraftWarpingTagLabel(tg, true)} 속성 개방`, `Unlocks ${formatCraftWarpingTagLabel(tg, false)}`),
          variant: "gold" as const,
        })),
        ...(suffixDelta > 0
          ? [{ label: t(`접미어 최대 +${suffixDelta}`, `+${suffixDelta} Max Suffix`), variant: "gold" as const }]
          : []),
        ...(sock.isSocketBound
          ? [{ label: t("소켓 귀속 (교체 불가)", "Socket Bound"), variant: "red" as const }]
          : []),
        ...(limitBadge ? [{ label: limitBadge, variant: "muted" as const }] : []),
      ],
      sectionLabel: t(`현재 장비(${baseDisp}) 장착 효과`, `Socket effect on ${baseDisp}`),
      modLines,
      statusText:
        currentItem.sockets === 0
          ? t("먼저 '장인의 오브로 소켓 뚫기'로 홈을 추가하세요.", "Add a socket with Artificer's Orb first.")
          : sockPreview && !sockPreview.canApply
            ? (isKo ? sockPreview.reasonKo : sockPreview.reasonEn) || sockPreview.reasonKo
            : t(`클릭 시 소켓 #${targetIdx + 1}에 즉시 장착`, `Click to socket into #${targetIdx + 1}`),
      statusTone: currentItem.sockets === 0 || (sockPreview && !sockPreview.canApply) ? "blocked" : "ok",
      anchorRect: readAnchorRect(el),
    });
  };

  const renderOrbSocket = (cur: CraftCurrencyDef) => {
    const isHeld = heldTool?.type === "currency" && heldTool.id === cur.id;
    const prev = evaluateCraftActionPreview(
      compiled,
      currentItem,
      { type: "currency", currencyId: cur.id },
      armedOmenIds,
      currentNode!.prngState,
    );
    const spent = currentNode?.branchSpend[`currency:${cur.id}`]?.count ?? 0;
    const dispName = (isKo ? cur.nameKo : cur.name) || cur.name;
    const tierBadge =
      cur.kind === "desecrate"
        ? cur.maxItemLevel && cur.maxItemLevel > 0
          ? "≤64"
          : cur.minModLevel >= 40
            ? "40+"
            : cur.extraTags?.includes("breach_desecration")
              ? t("균열", "Brc")
              : null
        : cur.tier === "greater"
          ? "II"
          : cur.tier === "perfect"
            ? "III"
            : null;
    const tierTagClass =
      cur.kind === "desecrate"
        ? cur.minModLevel >= 40
          ? "is-perfect"
          : cur.extraTags?.includes("breach_desecration")
            ? "is-greater"
            : "is-lesser"
        : `is-${cur.tier}`;

    return (
      <button
        key={cur.id}
        type="button"
        aria-label={dispName}
        className={
          `craft-orb-socket tier-${cur.tier}` +
          (cur.kind === "desecrate" ? " is-desecrate-bone" : "") +
          (isHeld ? " is-held" : "") +
          (!prev.canApply ? " is-inapplicable" : "")
        }
        onClick={() => pickUpTool({ type: "currency", id: cur.id })}
        onContextMenu={(e) => {
          e.preventDefault();
          pickUpTool({ type: "currency", id: cur.id });
        }}
        onPointerEnter={(e) => {
          setHoveredTool({ type: "currency", id: cur.id });
          openCurrencyTooltip(cur, prev, e.currentTarget);
        }}
        onPointerLeave={() => {
          setHoveredTool((prevTool) => (prevTool?.type === "currency" && prevTool.id === cur.id ? null : prevTool));
          setHoverTip(null);
        }}
      >
        {cur.iconUrl ? (
          <img src={cur.iconUrl} alt={dispName} loading="lazy" />
        ) : (
          <span className="craft-orb-fallback">{dispName.slice(0, 4)}</span>
        )}
        {tierBadge && (
          <span className={`craft-orb-tier-tag ${tierTagClass}`}>{tierBadge}</span>
        )}
        {spent > 0 && <span className="craft-orb-spent-tag">×{spent}</span>}
      </button>
    );
  };

  return (
    <main
      className="craft-sim-page"
      onContextMenu={(e) => {
        // 보드 빈 공간에서 우클릭하면 들고 있는 화폐를 인게임처럼 내려놓는다.
        if (heldTool && !(e.target as HTMLElement).closest(".craft-orb-socket")) {
          e.preventDefault();
          setHeldTool(null);
        }
      }}
    >
      {/* 상단 커맨드 바 */}
      <header className="craft-sim-topbar">
        <div className="craft-sim-topbar-left">
          {activeBuild && onReturnToBuild && (
            <button type="button" className="craft-sim-btn" onClick={onReturnToBuild}>
              <ArrowLeft size={14} />
              <span>{t("빌드 장비 탭으로", "Back to Build")}</span>
            </button>
          )}
          <div className="craft-sim-title-group">
            <Hammer size={17} style={{ color: "var(--cs-gold)" }} />
            <h1>{t("크래프팅 매니저", "Crafting Manager", "クラフトマネージャー")}</h1>
            <CraftWeightPolicyBadge weightModel={compiled.bundle.weightModel} lang={lang} />
          </div>
        </div>

        <div className="craft-sim-topbar-center">
          {craftableEquippedSlots.length > 0 && (
            <label className="craft-sim-inline-label">
              <span>{t("내 장착 장비 불러오기:", "My equipped gear:")}</span>
              <select
                className="craft-sim-select"
                value={slotParam && craftableEquippedSlots.some((s) => s.name === slotParam) ? slotParam : ""}
                disabled={importingSlot}
                onChange={(e) => {
                  if (e.target.value) handleLoadEquippedSlot(e.target.value);
                }}
              >
                <option value="">{t("슬롯 선택…", "Choose slot…")}</option>
                {craftableEquippedSlots.map((s) => (
                  <option key={s.name} value={s.name}>
                    {equipmentSlotLabel(s.name, lang)} — {s.item?.name}
                  </option>
                ))}
              </select>
            </label>
          )}

          <button
            type="button"
            className="craft-sim-btn"
            onClick={() => {
              setHeldTool(null);
              setStage("select_base");
            }}
          >
            <Layers size={13} />
            <span>
              {t("베이스 변경", "Change Base")} ({(isKo ? currentBase.nameKo : currentBase.name) || currentBase.name})
            </span>
          </button>

          <label className="craft-sim-inline-label">
            <span>iLvl</span>
            <input
              type="number"
              min={1}
              max={100}
              className="craft-sim-num-input"
              value={currentItem.itemLevel}
              onChange={(e) => {
                const nextLvl = Number.parseInt(e.target.value, 10);
                if (Number.isFinite(nextLvl)) {
                  commitTransition(
                    { type: "set_ilvl", itemLevel: nextLvl },
                    `아이템 레벨 ${nextLvl}`,
                    `Set iLvl ${nextLvl}`,
                    { keepToolHeld: true },
                  );
                }
              }}
            />
          </label>

          <button type="button" className="craft-sim-btn is-gold" onClick={() => setPasteModalOpen(true)}>
            <ClipboardPaste size={13} />
            <span>{pasteButtonLabel}</span>
          </button>
        </div>

        <div className="craft-sim-topbar-right">
          <button
            type="button"
            className="craft-sim-btn"
            disabled={!currentNode?.parentId}
            onClick={handleUndo}
            title="Ctrl+Z"
          >
            <Undo2 size={13} /> {t("되돌리기", "Undo")}
          </button>
          <button
            type="button"
            className="craft-sim-btn"
            disabled={redoStack.length === 0}
            onClick={handleRedo}
            title="Ctrl+Y"
          >
            <Redo2 size={13} />
          </button>
          <button
            type="button"
            className="craft-sim-btn"
            onClick={() =>
              commitTransition(
                { type: "reset_normal" },
                "일반 베이스로 초기화",
                "Reset to blank Normal base",
                { keepToolHeld: true },
              )
            }
            title={t("연습용 초기화: 현재 베이스를 깨끗한 일반(Normal) 상태로 되돌립니다 (화폐 미소모)", "Practice reset: reset item to a clean Normal base")}
          >
            <RotateCcw size={13} /> {t("일반 초기화", "Reset Base")}
          </button>
          <button
            type="button"
            className="craft-sim-btn"
            aria-label={muted ? t("효과음 켜기", "Unmute SFX") : t("효과음 끄기", "Mute SFX")}
            onClick={() => {
              const next = !muted;
              setMuted(next);
              setCraftAudioMuted(next);
            }}
          >
            {muted ? <VolumeX size={14} /> : <Volume2 size={14} />}
          </button>
        </div>
      </header>

      {/* 본문 2단 레이아웃: 좌측 단일 아이템+툴팁·PoB 성능·가계부 / 우측 화폐·징조·확장형 에센스·룬 */}
      <div className="craft-sim-layout">
        {/* 좌측: 단일 아이템+툴팁 직접 제작 타겟 · 티어 상세 · 활성 빌드 DPS/EHP 비교 · 가계부/시뮬레이션 */}
        <section
          className="craft-item-column"
          aria-label={t("제작 대상 아이템 및 빌드 비교 인스펙터", "Crafting Target Item & Build Delta Inspector")}
        >
          <div className="craft-card">
            <div className="craft-card-head">
              <div style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <h2>{t("제작 대상 아이템", "Crafting Target Item")}</h2>
                <span className="craft-well-affix-pips">
                  <span>
                    {t("접두", "P")} {affixCounts.prefixes}/{affixLimits.maxPrefixes}
                  </span>
                  <span>·</span>
                  <span>
                    {t("접미", "S")} {affixCounts.suffixes}/{affixLimits.maxSuffixes}
                  </span>
                </span>
                {activeWarpingTags.map((tag) => (
                  <span key={tag} className="craft-affix-pill is-warping">
                    {t(`${formatCraftWarpingTagLabel(tag, true)} 영향력`, `${formatCraftWarpingTagLabel(tag, false)} Influence`)}
                  </span>
                ))}
                {(socketedEffects?.maxSuffixesDelta ?? 0) > 0 && (
                  <span className="craft-affix-pill is-t1">
                    {t(`접미어 +${socketedEffects!.maxSuffixesDelta}`, `+${socketedEffects!.maxSuffixesDelta} Suffix`)}
                  </span>
                )}
                {currentItem.hinekoraLocked && (
                  <span className="craft-inline-lock-tag">
                    <Lock size={10} />
                    <span>{t("히네코라 예지 활성", "Hinekora Active")}</span>
                  </span>
                )}
              </div>
              <div style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
                {currentItem.sockets > 0 && (
                  <div className="craft-well-sockets" aria-label={t("룬 소켓 현황", "Rune sockets")}>
                    {Array.from({ length: currentItem.sockets }, (_, idx) => {
                      const rId = currentItem.runes[idx];
                      const sock = rId ? compiled.socketableById.get(rId) : undefined;
                      return (
                        <span
                          key={idx}
                          className="craft-well-socket-dot"
                          title={sock ? (isKo ? sock.nameKo || sock.name : sock.name) : t("빈 소켓", "Empty socket")}
                        >
                          {sock?.iconUrl && <img src={sock.iconUrl} alt="" />}
                        </span>
                      );
                    })}
                  </div>
                )}
                <button
                  type="button"
                  className="craft-sim-btn"
                  onClick={() => {
                    const raw = buildPobRawFromCraftItem(compiled, currentItem);
                    void navigator.clipboard.writeText(raw).then(() => {
                      trackCraftMetric(game, { event: "copy_pob" });
                      setCopiedRaw(true);
                      window.setTimeout(() => setCopiedRaw(false), 1600);
                    });
                  }}
                >
                  {copiedRaw ? <Check size={12} /> : <Copy size={12} />}
                  <span>{copiedRaw ? t("복사됨", "Copied") : t("PoB 원문 복사", "Copy PoB Raw")}</span>
                </button>
              </div>
            </div>

            {/* 단일 아이템 이미지 + PoE 툴팁 통합 제작 타겟 (여기에 화폐·에센스를 직접 클릭해 바른다) */}
            {itemSummary && (
              <div
                role="button"
                tabIndex={0}
                aria-label={t(
                  "제작 대상 아이템 — 선택한 화폐나 에센스를 클릭해 바르기",
                  "Crafting target item — click to apply held currency or essence",
                )}
                className={
                  `craft-item-target rarity-${currentItem.rarity.toLowerCase()}` +
                  (heldTool ? " is-armed-cursor" : "") +
                  (currentItem.hinekoraLocked ? " is-hinekora" : "") +
                  (wellFlash ? ` flash-${wellFlash}` : "")
                }
                onClick={(e) => {
                  // 툴팁 내부의 '원문 보기' 등 버튼 클릭 시에는 화폐를 바르지 않는다.
                  if ((e.target as HTMLElement).closest("button, a, input, select, textarea")) {
                    return;
                  }
                  handleSlamWell(e);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    if ((e.target as HTMLElement).closest("button, a, input, select, textarea")) {
                      return;
                    }
                    e.preventDefault();
                    handleSlamWell(e as unknown as React.MouseEvent);
                  }
                }}
              >
                <div className="craft-tooltip-wrap">
                  <PoeItemTooltip game={game} item={itemSummary} floating={false} />
                </div>
                <div className={`craft-item-target-foot ${heldMeta ? "is-armed" : ""}`}>
                  {heldMeta ? (
                    <>
                      {heldMeta.iconUrl && <img src={heldMeta.iconUrl} alt="" />}
                      <span>
                        {t(
                          `[${heldMeta.nameKo || heldMeta.name}] 적용 — 위 아이템·툴팁 영역 클릭 (Shift+클릭 연타)`,
                          `Apply [${heldMeta.name}] — click item/tooltip above (Shift+click to repeat)`,
                        )}
                      </span>
                    </>
                  ) : (
                    <span>
                      {t(
                        "우측 화폐·에센스를 선택한 뒤 위 아이템·툴팁 영역을 클릭하면 바로 적용됩니다",
                        "Pick a currency or essence on the right, then click the item/tooltip above to apply",
                      )}
                    </span>
                  )}
                </div>
              </div>
            )}

            {/* 가변 높이 알림(휘틀링 제거 대상 · 히네코라 예지 결과)은 좌측 아이템 카드 아래에 배치해 우측 화폐 그리드 높이를 절대 흔들지 않는다 */}
            {(whittlingVictimUids.size > 0 || activePreview?.hinekoraOutcome) && (
              <div
                className={
                  "craft-item-alerts" + (activePreview?.hinekoraOutcome ? " is-hinekora" : "")
                }
              >
                {whittlingVictimUids.size > 0 && (
                  <div className="craft-whittle-alert">
                    <ShieldAlert size={13} style={{ verticalAlign: "text-bottom", marginRight: 4 }} />
                    {t("휘틀링 확정 제거 대상: ", "Whittling target to remove: ")}
                    {inspectedMods
                      .filter((m) => whittlingVictimUids.has(m.uid))
                      .map((m) => `[${m.tier !== null ? `T${m.tier}` : "Ess"} · Lv.${m.level}] ${m.lines.join(" / ")}`)
                      .join(" | ")}
                  </div>
                )}
                {activePreview?.hinekoraOutcome && (
                  <div className="craft-hinekora-preview-lines">
                    <strong>{t("[히네코라의 자물쇠 예지 결과]", "[Hinekora's Lock Foreseen Outcome]")}</strong>
                    {inspectCraftItemMods(
                      compiled,
                      activePreview.hinekoraOutcome.nextItem,
                      isKo ? "ko" : "en",
                    ).map((m) => (
                      <span key={m.uid}>
                        • [{m.affixType === "Prefix" ? "P" : "S"} · {m.tier !== null ? `T${m.tier}` : "Ess"}] {m.lines.join(" / ")}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* 영혼의 우물(Well of Souls) 3지선다 훼손 공개 패널 */}
            {(currentItem.pendingDesecration?.length ?? 0) > 0 && (() => {
              const pendingSlots = currentItem.pendingDesecration!;
              const activeSlot = pendingSlots[0];
              const echoOmenDef = compiled.bundle.omens.find((o) => o.effect === "abyssal_echoes");
              const echoArmed = Boolean(echoOmenDef && armedOmenIds.includes(echoOmenDef.id));
              return (
                <div className="craft-well-of-souls" role="region" aria-label={t("영혼의 우물 훼손 속성 공개", "Well of Souls Desecration Reveal")}>
                  <div className="craft-well-of-souls-head">
                    <div className="craft-well-of-souls-title">
                      <Skull size={15} style={{ color: "#34d399" }} />
                      <strong>{t("영혼의 우물 — 훼손 속성 공개", "Well of Souls — Reveal Desecrated Mod")}</strong>
                      <span className={`craft-affix-pill ${activeSlot.affixType === "Prefix" ? "is-prefix" : "is-suffix"}`}>
                        {activeSlot.affixType === "Prefix" ? t("접두", "Prefix") : t("접미", "Suffix")}
                      </span>
                      {pendingSlots.length > 1 && (
                        <span className="craft-affix-pill is-desecrated">
                          {t(`남은 미공개 ${pendingSlots.length}개`, `${pendingSlots.length} left`)}
                        </span>
                      )}
                    </div>
                    {echoOmenDef && (
                      <button
                        type="button"
                        className={`craft-sim-btn ${echoArmed && !activeSlot.rerolledWithEcho ? "is-emerald" : ""}`}
                        disabled={activeSlot.rerolledWithEcho}
                        onClick={() => {
                          const nextOmens = echoArmed
                            ? armedOmenIds
                            : [...armedOmenIds, echoOmenDef.id];
                          commitTransition(
                            { type: "reroll_desecration", slotUid: activeSlot.uid },
                            "심연의 메아리 (3지선다 다시 굴리기)",
                            "Omen of Abyssal Echoes (Reroll 3 Choices)",
                            { keepToolHeld: true, overrideArmedOmenIds: nextOmens },
                          );
                        }}
                      >
                        <RefreshCw size={12} />
                        <span>
                          {activeSlot.rerolledWithEcho
                            ? t("메아리 리롤 사용됨", "Echo Reroll Used")
                            : echoArmed
                              ? t("심연의 메아리로 3지선다 다시 굴리기", "Reroll 3 Choices (Abyssal Echoes)")
                              : t("심연의 메아리 사용 (1회 리롤)", "Use Abyssal Echoes (Reroll)")}
                        </span>
                      </button>
                    )}
                  </div>
                  <p className="craft-well-of-souls-sub">
                    {t(
                      "아래 3개 훼손 속성 중 원하는 1개를 클릭해 아이템에 각인하세요.",
                      "Choose 1 of the 3 desecrated modifiers below to imprint onto the item.",
                    )}
                  </p>
                  <div className="craft-desecrate-choices">
                    {activeSlot.choices.map((ch, idx) => {
                      const modDef = compiled.modById.get(ch.modId);
                      if (!modDef) return null;
                      const localTier = resolveBaseModTier(compiled, currentBase, modDef, activeWarpingTags);
                      const modName = (
                        isKo ? modDef.nameKo || modDef.name : modDef.name
                      ).replace(/^-\s+/, "");
                      const facLabel = ch.faction
                        ? DESECRATION_FACTION_LABEL[ch.faction]
                        : null;
                      return (
                        <button
                          key={`${activeSlot.uid}-${idx}-${ch.modId}`}
                          type="button"
                          className={`craft-desecrate-choice ${ch.isAbyssExclusive ? "is-abyss" : ""}`}
                          onClick={() =>
                            commitTransition(
                              { type: "reveal_desecration", slotUid: activeSlot.uid, choiceIndex: idx },
                              `영혼의 우물 공개 (${modName})`,
                              `Reveal Desecrated (${modDef.name})`,
                              { keepToolHeld: false },
                            )
                          }
                        >
                          <div className="craft-affix-row-meta">
                            <span className={`craft-affix-pill ${ch.affixType === "Prefix" ? "is-prefix" : "is-suffix"}`}>
                              {ch.affixType === "Prefix" ? t("접두", "Prefix") : t("접미", "Suffix")}
                            </span>
                            {ch.isAbyssExclusive ? (
                              <span className="craft-affix-pill is-desecrated">
                                {facLabel
                                  ? t(`훼손 · ${facLabel[0]}`, `Desecrated · ${facLabel[1]}`)
                                  : t("훼손 전용", "Abyssal")}
                              </span>
                            ) : (
                              <span className={`craft-affix-pill ${localTier.tier === 1 ? "is-t1" : "is-tier"}`}>
                                {localTier.tier !== null ? `T${localTier.tier}/${localTier.totalTiers}` : "Mod"}
                              </span>
                            )}
                            <span style={{ color: "var(--cs-dim)" }}>Lv.{modDef.level}</span>
                            {modName && <strong style={{ color: "#e8f7ee" }}>{modName}</strong>}
                          </div>
                          <div className="craft-affix-lines">
                            {modDef.lines.map((spec, li) => (
                              <span key={li}>
                                {formatRolledLine(spec, ch.values[li], isKo ? "ko" : "en", true)}
                              </span>
                            ))}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              );
            })()}

            {inspectedMods.length > 0 && (
              <div className="craft-affix-breakdown">
                {inspectedMods.map((row) => {
                  const isVictim = whittlingVictimUids.has(row.uid);
                  const isAdded = recentAddedUids.has(row.uid);
                  const facLabel = row.faction ? DESECRATION_FACTION_LABEL[row.faction] : null;
                  return (
                    <div
                      key={row.uid}
                      className={
                        "craft-affix-row" +
                        (row.fractured ? " is-fractured" : "") +
                        (row.desecrated ? " is-desecrated" : "") +
                        (row.warpingInfluence ? " is-warping" : "") +
                        (isVictim ? " is-victim" : "") +
                        (isAdded ? " is-added" : "")
                      }
                    >
                      <div className="craft-affix-row-meta">
                        <span className={`craft-affix-pill ${row.affixType === "Prefix" ? "is-prefix" : "is-suffix"}`}>
                          {row.affixType === "Prefix" ? t("접두", "Prefix") : t("접미", "Suffix")}
                        </span>
                        <span className={`craft-affix-pill ${row.tier === 1 ? "is-t1" : "is-tier"}`}>
                          {row.tier !== null ? `T${row.tier}/${row.totalTiers}` : t("에센스", "Essence")}
                        </span>
                        <span style={{ color: "var(--cs-dim)" }}>Lv.{row.level}</span>
                        {row.affixName && <strong style={{ color: "#e5dac3" }}>{row.affixName}</strong>}
                        {row.warpingInfluence && (
                          <span className="craft-affix-pill is-warping">
                            {formatCraftWarpingTagLabel(row.warpingInfluence, isKo)}
                          </span>
                        )}
                        {row.desecrated && (
                          <span className="craft-affix-pill is-desecrated">
                            {facLabel
                              ? t(`훼손 · ${facLabel[0]}`, `Desecrated · ${facLabel[1]}`)
                              : t("훼손", "Desecrated")}
                          </span>
                        )}
                        {row.fractured && (
                          <span className="craft-affix-pill is-t1">{t("골절 고정", "Fractured")}</span>
                        )}
                        {isVictim && (
                          <span className="craft-affix-pill is-victim">
                            {t("제거 예정", "Removal Target")}
                          </span>
                        )}
                      </div>
                      <div className="craft-affix-lines">
                        {row.linesWithRange.map((line, i) => (
                          <span key={i}>{line}</span>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* 활성 PoB 빌드 실시간 DPS / EHP 비교 및 즉시 장착 */}
          <div className="craft-card">
            <div className="craft-card-head">
              <h3>{t("내 빌드 장착 시 실시간 성능 변화", "Live PoB Build Impact")}</h3>
              {activeBuild && activeBuild.game === game && candidateEquipSlots.length > 0 && (
                <div style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
                  {candidateEquipSlots.length > 1 && (
                    <select
                      className="craft-sim-select"
                      value={targetEquipSlot}
                      onChange={(e) => setTargetEquipSlot(e.target.value)}
                    >
                      {candidateEquipSlots.map((sl) => (
                        <option key={sl} value={sl}>
                          {equipmentSlotLabel(sl, lang)}
                        </option>
                      ))}
                    </select>
                  )}
                  {onEquipToBuild && (
                    <button
                      type="button"
                      className="craft-sim-btn is-gold"
                      disabled={equippingBusy || (currentItem.mods.length === 0 && currentItem.rarity !== "NORMAL")}
                      onClick={() => void handleEquipCraftedToBuild()}
                    >
                      {equippingBusy ? <Loader2 size={13} className="spin" /> : <Hammer size={13} />}
                      <span>
                        {t(
                          `내 빌드에 적용 (${equipmentSlotLabel(targetEquipSlot, lang)})`,
                          `Equip to ${targetEquipSlot}`,
                        )}
                      </span>
                    </button>
                  )}
                </div>
              )}
            </div>

            {!activeBuild || activeBuild.game !== game ? (
              <p style={{ margin: 0, fontSize: 12, color: "var(--cs-dim)" }}>
                {t(
                  "상단 POB 탭에서 빌드를 열어두면, 제작 중인 아이템의 실시간 DPS·EHP 상승량 비교와 1클릭 장착을 바로 사용할 수 있습니다.",
                  "Open a PoB build in the planner to see live DPS/EHP deltas and 1-click equip while crafting.",
                )}
              </p>
            ) : pobComparing ? (
              <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--cs-dim)" }}>
                <Loader2 size={14} className="spin" />
                <span>{t("PoB 엔진에서 DPS·생존력 변화를 계산하는 중…", "Calculating PoB DPS & EHP delta…")}</span>
              </div>
            ) : pobCompareError ? (
              <p style={{ margin: 0, fontSize: 12, color: "#fca5a5" }}>{pobCompareError}</p>
            ) : selectedCompare?.delta ? (
              <div className="craft-pob-delta-grid">
                <div className={`craft-pob-metric ${selectedCompare.delta.dps > 0 ? "is-pos" : selectedCompare.delta.dps < 0 ? "is-neg" : ""}`}>
                  <span>Full DPS</span>
                  <strong>
                    {fmtSignedInt(selectedCompare.delta.dps)}
                    {fmtPct(selectedCompare.delta.dpsPct)}
                  </strong>
                </div>
                <div className={`craft-pob-metric ${selectedCompare.delta.ehp > 0 ? "is-pos" : selectedCompare.delta.ehp < 0 ? "is-neg" : ""}`}>
                  <span>Total EHP</span>
                  <strong>
                    {fmtSignedInt(selectedCompare.delta.ehp)}
                    {fmtPct(selectedCompare.delta.ehpPct)}
                  </strong>
                </div>
                <div className={`craft-pob-metric ${selectedCompare.delta.life > 0 ? "is-pos" : selectedCompare.delta.life < 0 ? "is-neg" : ""}`}>
                  <span>{t("생명력", "Life")}</span>
                  <strong>{fmtSignedInt(selectedCompare.delta.life)}</strong>
                </div>
                <div className={`craft-pob-metric ${selectedCompare.delta.es > 0 ? "is-pos" : selectedCompare.delta.es < 0 ? "is-neg" : ""}`}>
                  <span>{t("에너지 보호막", "Energy Shield")}</span>
                  <strong>{fmtSignedInt(selectedCompare.delta.es)}</strong>
                </div>
              </div>
            ) : (
              <p style={{ margin: 0, fontSize: 12, color: "var(--cs-dim)" }}>
                {t("비교할 슬롯 데이터가 없습니다.", "No slot comparison available for this base.")}
              </p>
            )}
          </div>

          {/* 하단 소모한 재화 기록 / 목표 자동 굴림 / 등장 가능 어픽스 탭 */}
          <div className="craft-card">
            <div className="craft-subtabs" role="tablist">
              <button
                type="button"
                className={`craft-sim-btn ${subTab === "ledger" ? "is-active" : ""}`}
                onClick={() => setSubTab("ledger")}
              >
                <Coins size={13} />
                <span>{t("소모한 재화 기록", "Spend & History", "消費履歴")}</span>
              </button>
              <button
                type="button"
                className={`craft-sim-btn ${subTab === "autoroll" ? "is-active" : ""}`}
                onClick={() => setSubTab("autoroll")}
              >
                <Play size={13} />
                <span>{t("목표 자동 굴림 · 기대 비용", "Auto-Roll & Cost Sim")}</span>
              </button>
              <button
                type="button"
                className={`craft-sim-btn ${subTab === "pool" ? "is-active" : ""}`}
                onClick={() => setSubTab("pool")}
              >
                <Search size={13} />
                <span>
                  {t("등장 가능 어픽스", "Rollable Affixes", "付与可能モッド")} ({candidateAffixFamilyCount})
                </span>
              </button>
            </div>

            {subTab === "ledger" && (
              <div style={{ display: "grid", gap: 10 }}>
                <div className="craft-ledger-summary">
                  <span className="craft-ledger-summary-main">
                    <strong>{t("현재 아이템 누적 소모:", "Current branch spend:")}</strong>
                    {branchValuation.pricedKinds > 0 ? (
                      <span className="craft-cost-group">
                        {branchValuation.divineTotal >= 0.01 ? (
                          <>
                            {renderCurrencyAmount("divine", branchValuation.divineTotal)}
                            {branchValuation.exaltedTotal > 0 && (
                              <span className="craft-cost-sep" aria-hidden="true">·</span>
                            )}
                            {branchValuation.exaltedTotal > 0 &&
                              renderCurrencyAmount("exalt", branchValuation.exaltedTotal, { muted: true })}
                          </>
                        ) : (
                          renderCurrencyAmount("exalt", branchValuation.exaltedTotal)
                        )}
                      </span>
                    ) : (
                      <span className="craft-cost-group">
                        {renderCurrencyAmount("exalt", 0, { muted: true, zeroFallback: true })}
                      </span>
                    )}
                  </span>
                  {branchValuation.unpricedItems > 0 && (
                    <small style={{ color: "var(--cs-dim)" }}>
                      {t(`시세 미확인 재료 ${branchValuation.unpricedItems}개 별도`, `${branchValuation.unpricedItems} unpriced items`)}
                    </small>
                  )}
                </div>

                {branchValuation.rows.length > 0 && (
                  <ul className="craft-ledger-list">
                    {branchValuation.rows.map((r) => {
                      const divCost = r.divineEach !== null ? r.divineEach * r.count : null;
                      const exCost = r.exaltedEach !== null ? r.exaltedEach * r.count : null;
                      return (
                        <li key={r.key} className="craft-ledger-item">
                          <span style={{ display: "inline-flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                            {r.iconUrl && <img src={r.iconUrl} alt="" width={18} height={18} />}
                            <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                              {r.name}
                            </span>
                          </span>
                          <span className="craft-ledger-item-right">
                            <strong>×{r.count.toLocaleString()}</strong>
                            {divCost !== null && divCost >= 0.01
                              ? renderCurrencyAmount("divine", divCost, { muted: true })
                              : exCost !== null && exCost > 0
                                ? renderCurrencyAmount("exalt", exCost, { muted: true })
                                : null}
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                )}

                <div style={{ fontSize: 11.5, color: "var(--cs-dim)", fontWeight: 650 }}>
                  {t(`제작 히스토리 (${historyNodes.length}단계 — 클릭 시 해당 시점으로 분기 이동)`, `History (${historyNodes.length} steps — click to branch from snapshot)`)}
                </div>
                <ul className="craft-history-list">
                  {[...historyNodes].reverse().slice(0, 40).map((node) => (
                    <li
                      key={node.id}
                      className={`craft-history-item ${node.id === currentNode?.id ? "is-current" : ""}`}
                      onClick={() => {
                        setCurrentNodeId(node.id);
                        setRedoStack([]);
                      }}
                    >
                      <span>{isKo ? node.labelKo : node.labelEn}</span>
                      <small style={{ color: "var(--cs-dim)" }}>
                        {node.item.rarity} · {node.item.mods.length} {t("옵션", "mods")}
                      </small>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {subTab === "autoroll" && (
              <div style={{ display: "grid", gap: 10 }}>
                <div style={{ fontSize: 12, color: "var(--cs-dim)" }}>
                  {t(
                    "현재 들고 있는 화폐(및 적용 중인 징조)를 반복 적용해 목표 어픽스가 뜰 때까지 자동 굴리거나 2,000회 기대 비용 분포를 계산합니다.",
                    "Repeat the currently held currency (and active Omens) until target affixes hit, or simulate expected cost across 2,000 trials.",
                  )}
                </div>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                  <select
                    className="craft-sim-select"
                    style={{ flex: 1, minWidth: 180 }}
                    value=""
                    onChange={(e) => {
                      const g = e.target.value;
                      if (g && !targetGroups.includes(g)) {
                        setTargetGroups((prev) => [...prev.slice(0, 2), g]);
                      }
                    }}
                  >
                    <option value="">{t("+ 목표 옵션 계열 추가 (최대 3개)…", "+ Add target affix group…")}</option>
                    {distinctTargetableGroups.map((g) => (
                      <option key={g.group} value={g.group}>
                        [{g.warpingTag ? `${formatCraftWarpingTagLabel(g.warpingTag, isKo)} · ` : ""}
                        {g.affixType === "Prefix" ? t("접두", "P") : t("접미", "S")}] {g.sampleLine}
                      </option>
                    ))}
                  </select>
                  <select
                    className="craft-sim-select"
                    value={targetMaxTier ?? ""}
                    onChange={(e) => setTargetMaxTier(e.target.value ? Number.parseInt(e.target.value, 10) : null)}
                  >
                    <option value="1">{t("T1만 인정", "T1 only")}</option>
                    <option value="2">{t("T1~T2 인정", "T1–T2")}</option>
                    <option value="3">{t("T1~T3 인정", "T1–T3")}</option>
                    <option value="">{t("티어 무관", "Any tier")}</option>
                  </select>
                </div>

                {targetGroups.length > 0 && (
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {targetGroups.map((g) => {
                      const info = distinctTargetableGroups.find((x) => x.group === g);
                      return (
                        <span key={g} className="craft-held-pill">
                          <span>{info?.sampleLine || g}</span>
                          <button
                            type="button"
                            style={{ background: "none", border: 0, color: "inherit", cursor: "pointer", padding: 0 }}
                            onClick={() => setTargetGroups((prev) => prev.filter((x) => x !== g))}
                          >
                            <X size={12} />
                          </button>
                        </span>
                      );
                    })}
                  </div>
                )}

                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                  <label className="craft-sim-inline-label">
                    <span>{t("최대 시도", "Max tries")}</span>
                    <input
                      type="number"
                      min={10}
                      max={10000}
                      className="craft-sim-num-input"
                      style={{ width: 68 }}
                      value={autoRollLimit}
                      onChange={(e) => setAutoRollLimit(Number.parseInt(e.target.value, 10) || 500)}
                    />
                  </label>
                  <label className="craft-sim-inline-label">
                    <span>{t("시뮬 횟수", "Trials")}</span>
                    <input
                      type="number"
                      min={100}
                      max={5000}
                      className="craft-sim-num-input"
                      style={{ width: 68 }}
                      value={mcTrials}
                      onChange={(e) => setMcTrials(Number.parseInt(e.target.value, 10) || 2000)}
                    />
                  </label>
                </div>

                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  {worker.running ? (
                    <button type="button" className="craft-sim-btn is-gold" onClick={worker.cancel}>
                      <Square size={13} />
                      <span>
                        {t("중단", "Stop")} ({worker.progress?.completed ?? 0}/{worker.progress?.total ?? 0})
                      </span>
                    </button>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="craft-sim-btn is-gold"
                        disabled={!heldTool || targetGroups.length === 0}
                        onClick={() => {
                          if (!heldTool || !currentNode) return;
                          const action: CraftAction =
                            heldTool.type === "currency"
                              ? { type: "currency", currencyId: heldTool.id }
                              : { type: "essence", essenceId: heldTool.id };
                          trackCraftMetric(game, { event: "autoroll" });
                          worker.runAutoRoll(
                            {
                              item: currentNode.item,
                              action,
                              armedOmenIds,
                              rearmOmensEachStep: true,
                              target: {
                                groups: targetGroups,
                                maxTier: targetMaxTier,
                                minMatchCount: targetGroups.length,
                              },
                              maxAttempts: autoRollLimit,
                              prngState: currentNode.prngState,
                            },
                            (res) => {
                              const spendEntries = Object.values(res.totalSpend);
                              const nextBranchSpend = mergeSpendMap(currentNode.branchSpend, spendEntries);
                              setSessionTotalSpend((prev) => mergeSpendMap(prev, spendEntries));
                              const nextNode: CraftHistoryNode = {
                                id: `n-${Date.now()}-auto`,
                                parentId: currentNode.id,
                                labelKo: `자동 굴림 ${res.attempts}회 (${res.hit ? "목표 달성!" : "상한 정지"})`,
                                labelEn: `Auto-roll ${res.attempts}x (${res.hit ? "Hit!" : "Stopped"})`,
                                item: res.item,
                                prngState: res.prngState,
                                stepSpend: spendEntries,
                                branchSpend: nextBranchSpend,
                                diff: EMPTY_DIFF,
                                timestamp: Date.now(),
                              };
                              setHistoryNodes((prev) => [...prev.slice(-140), nextNode]);
                              setCurrentNodeId(nextNode.id);
                              setRedoStack([]);
                              playCraftSfx(res.hit ? "success" : "reject");
                              setBannerNotice({
                                kind: res.hit ? "info" : "warn",
                                text: res.hit
                                  ? t(`${res.attempts}회 만에 목표 옵션을 달성했습니다!`, `Hit target in ${res.attempts} attempts!`)
                                  : res.stoppedReason || t(`${res.attempts}회 내 목표 미달성`, `Did not hit within ${res.attempts} attempts`),
                              });
                            },
                          );
                        }}
                      >
                        <Play size={13} />
                        <span>{t("현재 장비에 목표 뜰 때까지 굴리기", "Auto-Roll Until Target Hits")}</span>
                      </button>
                      <button
                        type="button"
                        className="craft-sim-btn"
                        disabled={!heldTool || targetGroups.length === 0}
                        onClick={() => {
                          if (!heldTool || !currentNode) return;
                          const action: CraftAction =
                            heldTool.type === "currency"
                              ? { type: "currency", currencyId: heldTool.id }
                              : { type: "essence", essenceId: heldTool.id };
                          trackCraftMetric(game, { event: "montecarlo" });
                          worker.runMonteCarlo({
                            item: currentNode.item,
                            action,
                            armedOmenIds,
                            rearmOmensEachStep: true,
                            target: {
                              groups: targetGroups,
                              maxTier: targetMaxTier,
                              minMatchCount: targetGroups.length,
                            },
                            maxAttemptsPerTrial: autoRollLimit,
                            trials: mcTrials,
                          });
                        }}
                      >
                        <Dices size={13} />
                        <span>{t("기대 비용 몬테카를로 추정", "Estimate Expected Cost")}</span>
                      </button>
                    </>
                  )}
                </div>

                {worker.monteCarloResult && (
                  <div className="craft-pob-delta-grid">
                    <div className="craft-pob-metric">
                      <span>{t(`${autoRollLimit}회 예산 내 성공률`, `Success rate (≤${autoRollLimit} tries)`)}</span>
                      <strong>{(worker.monteCarloResult.successRate * 100).toFixed(1)}%</strong>
                    </div>
                    <div className="craft-pob-metric">
                      <span>{t("성공 시 중앙값(P50) / P90", "Median (P50) / P90 tries")}</span>
                      <strong>
                        {worker.monteCarloResult.p50AttemptsOnSuccess ?? "—"} /{" "}
                        {worker.monteCarloResult.p90AttemptsOnSuccess ?? "—"} {t("회", "tries")}
                      </strong>
                    </div>
                    {monteCarloValuation && (monteCarloValuation.pricedKinds > 0 || monteCarloValuation.rows.length > 0) && (
                      <div className="craft-pob-metric craft-mc-cost-metric">
                        <span>{t("시행당 평균 기대 소모", "Mean expected cost / trial")}</span>
                        <div className="craft-mc-cost-row">
                          {monteCarloValuation.pricedKinds > 0 && (
                            <span className="craft-cost-group">
                              {monteCarloValuation.divineTotal >= 0.01 ? (
                                <>
                                  {renderCurrencyAmount("divine", monteCarloValuation.divineTotal)}
                                  {monteCarloValuation.exaltedTotal > 0 && (
                                    <span className="craft-cost-sep" aria-hidden="true">·</span>
                                  )}
                                  {monteCarloValuation.exaltedTotal > 0 &&
                                    renderCurrencyAmount("exalt", monteCarloValuation.exaltedTotal, { muted: true })}
                                </>
                              ) : (
                                renderCurrencyAmount("exalt", monteCarloValuation.exaltedTotal)
                              )}
                            </span>
                          )}
                          <span className="craft-mc-cost-items">
                            {monteCarloValuation.rows.slice(0, 3).map((r) => (
                              <span key={r.key} className="craft-cost-token is-muted" title={r.name}>
                                {r.iconUrl && <img src={r.iconUrl} alt={r.name} width={15} height={15} />}
                                <strong>×{r.count >= 10 ? r.count.toFixed(0) : r.count.toFixed(1)}</strong>
                              </span>
                            ))}
                          </span>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {subTab === "pool" && (
              <CraftAffixPoolPanel
                compiled={compiled}
                base={currentBase}
                itemLevel={currentItem.itemLevel}
                candidateMods={candidatePoolAll}
                activeWarpingTags={activeWarpingTags}
                currentModIds={currentModIdSet}
                currentModGroups={currentModGroupSet}
                heldCutoffLabel={heldCutoffLabel}
                targetGroups={targetGroups}
                onToggleTargetGroup={handleToggleTargetGroup}
                lang={lang}
              />
            )}
          </div>
        </section>

        {/* 우측: 화폐 보관함 · 징조 · 확장형(Expandable) 에센스 & 룬 팔레트 */}
        <aside className="craft-tools-column" aria-label={t("화폐·징조·에센스·룬 제작 팔레트", "Currency, Omen, Essence & Rune Palette")}>
          <div className="craft-stash-board">
            <div className="craft-stash-hint-bar">
              <span>
                {t(
                  "우클릭(또는 클릭)으로 오브 집기 → 좌측 아이템·툴팁 클릭으로 적용 · Shift+클릭 연타 · Esc 해제",
                  "Right-click orb to pick up → Click item/tooltip on the left to apply · Shift+click to repeat · Esc to drop",
                )}
              </span>
              <div style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                {heldMeta && (
                  <span className="craft-held-pill">
                    {heldMeta.iconUrl && <img src={heldMeta.iconUrl} alt="" />}
                    <span>{(isKo ? heldMeta.nameKo : heldMeta.name) || heldMeta.name}</span>
                    <button
                      type="button"
                      style={{ background: "none", border: 0, color: "inherit", cursor: "pointer", padding: 0, display: "inline-flex" }}
                      aria-label={t("화폐 내려놓기", "Drop currency")}
                      onClick={() => setHeldTool(null)}
                    >
                      <X size={13} />
                    </button>
                  </span>
                )}
                <button
                  type="button"
                  className={`craft-sim-btn ${pinHeldTool ? "is-active" : ""}`}
                  aria-pressed={pinHeldTool}
                  onClick={() => setPinHeldTool((v) => !v)}
                  title={t("켜두면 Shift 키를 누르지 않아도 화폐가 손에 계속 유지됩니다(모바일·연타 편의)", "Keep currency held on cursor without holding Shift")}
                >
                  <Pin size={13} />
                  <span>{t("연속 바르기 고정", "Pin Orb (Shift)")}</span>
                </button>
              </div>
            </div>

            {/* 고정 높이(38px) 상시 표시 상태바 — 화폐 호버 시 하단 버튼 그리드가 위아래로 밀리며 깜빡이지 않도록 레이아웃 높이를 고정한다 */}
            <div
              className={
                "craft-action-banner" +
                (activePreview && !activePreview.canApply ? " is-blocked" : "") +
                (activePreview?.hinekoraOutcome ? " is-hinekora" : "") +
                (!activePreview && !bannerNotice ? " is-idle" : "")
              }
              aria-live="polite"
            >
              {activePreview && activeInspectTool ? (
                <>
                  <span className="craft-action-banner-left">
                    <strong>
                      {activeInspectTool.type === "currency"
                        ? (isKo
                            ? compiled.currencyById.get(activeInspectTool.id)?.nameKo
                            : compiled.currencyById.get(activeInspectTool.id)?.name) || activeInspectTool.id
                        : (isKo
                            ? compiled.essenceById.get(activeInspectTool.id)?.nameKo
                            : compiled.essenceById.get(activeInspectTool.id)?.name) || activeInspectTool.id}
                    </strong>
                    {activePreview.triggeredOmens.length > 0 && (
                      <>
                        {" + "}
                        <span style={{ color: "#ffb4a8" }}>
                          {activePreview.triggeredOmens
                            .map((o) => (isKo ? o.nameKo : o.name) || o.name)
                            .join(" + ")}
                        </span>
                      </>
                    )}
                  </span>
                  <span
                    className="craft-action-banner-right"
                    title={
                      !activePreview.canApply
                        ? (isKo ? activePreview.reasonKo : activePreview.reasonEn) || activePreview.reasonKo
                        : undefined
                    }
                  >
                    {!activePreview.canApply ? (
                      <span style={{ color: "#fca5a5" }}>
                        {(isKo ? activePreview.reasonKo : activePreview.reasonEn) || activePreview.reasonKo}
                      </span>
                    ) : activePreview.candidateCount > 0 ? (
                      <span style={{ color: "var(--cs-gold)" }}>
                        {activePreview.bestTier !== null && activePreview.worstTier !== null
                          ? t(
                              `가능 후보 ${activePreview.candidateCount}종 (T${activePreview.bestTier}~T${activePreview.worstTier})`,
                              `${activePreview.candidateCount} eligible mods (T${activePreview.bestTier}–T${activePreview.worstTier})`,
                            )
                          : t(
                              `가능 후보 ${activePreview.candidateCount}종`,
                              `${activePreview.candidateCount} eligible outcomes`,
                            )}
                      </span>
                    ) : (
                      <span style={{ color: "#86efac" }}>{t("적용 가능", "Ready to apply")}</span>
                    )}
                  </span>
                </>
              ) : bannerNotice ? (
                <span
                  className="craft-action-banner-left"
                  style={{
                    color:
                      bannerNotice.kind === "error"
                        ? "#fca5a5"
                        : bannerNotice.kind === "warn"
                          ? "#fcd34d"
                          : "#a5f3fc",
                  }}
                  title={bannerNotice.text}
                >
                  {bannerNotice.text}
                </span>
              ) : (
                <span className="craft-action-banner-left" style={{ color: "var(--cs-dim)" }}>
                  {t(
                    "화폐에 마우스를 올리면 적용 가능 여부와 후보 수를 미리 확인할 수 있습니다.",
                    "Hover a currency orb to preview eligibility and candidate mod counts.",
                  )}
                </span>
              )}
            </div>

            {/* 확장형 섹션 1: 화폐 보관함 (일반·상급·완벽·특수) */}
            <div className={`craft-accordion ${expandedPanels.currency ? "is-open" : ""}`}>
              <button
                type="button"
                className="craft-accordion-head"
                aria-expanded={expandedPanels.currency}
                onClick={() => togglePanel("currency")}
              >
                <span className="craft-accordion-title">
                  {expandedPanels.currency ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                  <Coins size={14} style={{ color: "var(--cs-gold)" }} />
                  <strong>{t("화폐 (일반 · 상급 · 완벽 · 특수)", "Currency (Normal · Greater · Perfect · Special)")}</strong>
                </span>
                <span className="craft-accordion-badge">
                  {groupedCurrencies.left.length + groupedCurrencies.rightMain.length + groupedCurrencies.rightSpecial.length}
                </span>
              </button>

              {expandedPanels.currency && (
                <div className="craft-accordion-body">
                  <div className="craft-currency-sections">
                    <div className="craft-wing-group">
                      <span className="craft-wing-label">
                        {t("희귀도 승급 · 기초 제작 (II=상급 / III=완벽)", "Rarity Upgrade (II=Greater / III=Perfect)")}
                      </span>
                      <div className="craft-socket-grid">
                        {groupedCurrencies.left.map(renderOrbSocket)}
                      </div>
                    </div>
                    <div className="craft-wing-group">
                      <span className="craft-wing-label">
                        {t("속성 추가 · 교체 · 제거 · 수치", "Add · Chaos · Annul · Divine")}
                      </span>
                      <div className="craft-socket-grid">
                        {groupedCurrencies.rightMain.map(renderOrbSocket)}
                      </div>
                    </div>
                    {groupedCurrencies.rightSpecial.length > 0 && (
                      <div className="craft-wing-group">
                        <span className="craft-wing-label">
                          {t("골절 · 소켓 · 히네코라", "Fracture · Sockets · Lock")}
                        </span>
                        <div className="craft-socket-grid">
                          {groupedCurrencies.rightSpecial.map(renderOrbSocket)}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>

            {/* 확장형 섹션 2: PoE 2 징조(Omen) 적용 */}
            {compiled.bundle.omens.length > 0 && (
              <div className={`craft-accordion ${expandedPanels.omen ? "is-open" : ""}`}>
                <div className="craft-accordion-head-row">
                  <button
                    type="button"
                    className="craft-accordion-head"
                    aria-expanded={expandedPanels.omen}
                    onClick={() => togglePanel("omen")}
                  >
                    <span className="craft-accordion-title">
                      {expandedPanels.omen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                      <ShieldAlert size={14} style={{ color: "#eb8b7a" }} />
                      <strong>{t("징조 (Omen) 적용", "Active Omens")}</strong>
                    </span>
                    <span className={`craft-accordion-badge ${armedOmenIds.length > 0 ? "is-armed" : ""}`}>
                      {armedOmenIds.length > 0
                        ? t(`${armedOmenIds.length}개 적용 중`, `${armedOmenIds.length} active`)
                        : `${compiled.bundle.omens.length}`}
                    </span>
                  </button>
                  {expandedPanels.omen && (
                    <label className="craft-sim-inline-label craft-accordion-inline-opt" style={{ cursor: "pointer" }}>
                      <input
                        type="checkbox"
                        checked={autoRearmOmens}
                        onChange={(e) => setAutoRearmOmens(e.target.checked)}
                      />
                      <span>{t("연타 시 자동 재적용", "Auto-reapply")}</span>
                    </label>
                  )}
                </div>

                {expandedPanels.omen && (
                  <div className="craft-accordion-body">
                    <div className="craft-omen-list">
                      {compiled.bundle.omens.map((omen) => {
                        const armed = armedOmenIds.includes(omen.id);
                        const disp = (isKo ? omen.nameKo : omen.name) || omen.name;
                        return (
                          <button
                            key={omen.id}
                            type="button"
                            className="craft-omen-btn"
                            aria-pressed={armed}
                            onPointerEnter={(e) => openOmenTooltip(omen, armed, e.currentTarget)}
                            onPointerLeave={() => setHoverTip(null)}
                            onClick={(e) => {
                              const next = toggleArmedOmen(compiled, armedOmenIds, omen.id);
                              setArmedOmenIds(next);
                              if (!armed) playCraftSfx("omen");
                              openOmenTooltip(omen, !armed, e.currentTarget);
                            }}
                          >
                            {omen.iconUrl && <img src={omen.iconUrl} alt="" loading="lazy" />}
                            <span>{disp}</span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* 확장형 섹션 3: 에센스 (Essences) */}
            <div className={`craft-accordion ${expandedPanels.essence ? "is-open" : ""}`}>
              <button
                type="button"
                className="craft-accordion-head"
                aria-expanded={expandedPanels.essence}
                onClick={() => togglePanel("essence")}
              >
                <span className="craft-accordion-title">
                  {expandedPanels.essence ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                  <Dices size={14} style={{ color: "#93c5fd" }} />
                  <strong>{t("에센스", "Essences")}</strong>
                </span>
                <span className="craft-accordion-badge">
                  {t(`${applicableEssences.length}종`, `${applicableEssences.length}`)}
                </span>
              </button>

              {expandedPanels.essence && (
                <div className="craft-accordion-body" style={{ display: "grid", gap: 10 }}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flex: 1 }}>
                      <Search size={14} style={{ color: "var(--cs-dim)" }} />
                      <input
                        type="text"
                        className="craft-sim-select"
                        style={{ flex: 1 }}
                        placeholder={t("에센스 이름 또는 보장 옵션 검색…", "Search essence or guaranteed mod…")}
                        value={essenceSearch}
                        onChange={(e) => setEssenceSearch(e.target.value)}
                      />
                    </div>
                    <button
                      type="button"
                      className="craft-sim-btn is-gold"
                      disabled={!heldTool || heldTool.type !== "essence"}
                      onClick={handleSlamWell}
                    >
                      <Hammer size={13} /> {t("선택한 에센스 즉시 적용", "Apply Selected Essence")}
                    </button>
                  </div>
                  <div className="craft-catalog-scroll">
                    {applicableEssences.map((ess) => {
                      const isHeld = heldTool?.type === "essence" && heldTool.id === ess.id;
                      const modId =
                        ess.guaranteedModsByClass[currentBase.itemClass] ??
                        ess.guaranteedModsByClass[currentBase.slotGroup];
                      const outcomes = (
                        ess.outcomesByClass?.[currentBase.itemClass] ??
                        ess.outcomesByClass?.[currentBase.slotGroup] ??
                        []
                      ).filter((c) => {
                        const m = compiled.modById.get(c.mod);
                        return Boolean(m && (m.essenceOnly || resolveModSpawnWeight(m, currentBase) > 0));
                      });
                      const displaySpec = ess.display?.lines?.[0];
                      const mod = modId
                        ? compiled.modById.get(modId)
                        : outcomes[0]
                          ? compiled.modById.get(outcomes[0].mod)
                          : undefined;
                      const modDesc = displaySpec
                        ? formatRolledLine(
                            displaySpec,
                            displaySpec.ranges.map(([, hi]) => hi),
                            isKo ? "ko" : "en",
                            true,
                          )
                        : mod?.lines[0]
                          ? (outcomes.length > 1 ? `[${outcomes.length}종 결과] ` : "") +
                            formatRolledLine(
                              mod.lines[0],
                              mod.lines[0].ranges.map(([, hi]) => hi),
                              isKo ? "ko" : "en",
                              true,
                            )
                          : ess.categoryTag || "";
                      return (
                        <button
                          key={ess.id}
                          type="button"
                          className={`craft-catalog-row ${isHeld ? "is-held" : ""}`}
                          onPointerEnter={(e) => {
                            setHoveredTool({ type: "essence", id: ess.id });
                            openEssenceTooltip(ess, e.currentTarget);
                          }}
                          onPointerLeave={() => {
                            setHoveredTool((prevTool) =>
                              prevTool?.type === "essence" && prevTool.id === ess.id ? null : prevTool,
                            );
                            setHoverTip(null);
                          }}
                          onClick={() => pickUpTool({ type: "essence", id: ess.id })}
                          onDoubleClick={() => {
                            commitTransition(
                              { type: "essence", essenceId: ess.id },
                              ess.nameKo || ess.name,
                              ess.name,
                              { keepToolHeld: true },
                            );
                          }}
                        >
                          {ess.iconUrl && <img src={ess.iconUrl} alt="" loading="lazy" />}
                          <span className="craft-catalog-row-text">
                            <strong>{(isKo ? ess.nameKo : ess.name) || ess.name}</strong>
                            <small>{modDesc}</small>
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>

            {/* 확장형 섹션 4: 훼손 크래프팅 (심연의 뼈 — 턱뼈·갈비뼈·빗장뼈·두개골) */}
            {groupedCurrencies.desecrate.length > 0 && (() => {
              const matchingBones = groupedCurrencies.desecrate.filter(
                (b) => !b.usableItemClasses?.length || b.usableItemClasses.includes(currentBase.itemClass),
              );
              const otherBones = groupedCurrencies.desecrate.filter(
                (b) => b.usableItemClasses?.length && !b.usableItemClasses.includes(currentBase.itemClass),
              );
              return (
                <div className={`craft-accordion is-desecrate-accordion ${expandedPanels.desecrate ? "is-open" : ""}`}>
                  <button
                    type="button"
                    className="craft-accordion-head"
                    aria-expanded={expandedPanels.desecrate}
                    onClick={() => togglePanel("desecrate")}
                  >
                    <span className="craft-accordion-title">
                      {expandedPanels.desecrate ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                      <Skull size={14} style={{ color: "#34d399" }} />
                      <strong>{t("훼손 크래프팅 (심연의 뼈 · 영혼의 우물)", "Desecration (Abyssal Bones · Well of Souls)")}</strong>
                    </span>
                    <span className="craft-accordion-badge is-desecrated">
                      {matchingBones.length > 0
                        ? t(`사용 가능 ${matchingBones.length}종`, `${matchingBones.length} usable`)
                        : `${groupedCurrencies.desecrate.length}`}
                    </span>
                  </button>

                  {expandedPanels.desecrate && (
                    <div className="craft-accordion-body">
                      <div className="craft-currency-sections">
                        {matchingBones.length > 0 ? (
                          <div className="craft-wing-group is-desecrate-group">
                            <span className="craft-wing-label" style={{ color: "#6ee7b7" }}>
                              {t(
                                `현재 장비(${(isKo ? currentBase.nameKo : currentBase.name) || currentBase.name}) 훼손 뼈 (≤64=갉힌 / 40+=고대)`,
                                `Usable Bones for ${currentBase.name} (≤64=Gnawed / 40+=Ancient)`,
                              )}
                            </span>
                            <div className="craft-socket-grid">
                              {matchingBones.map(renderOrbSocket)}
                            </div>
                          </div>
                        ) : (
                          <p style={{ margin: 0, fontSize: 11.5, color: "var(--cs-dim)" }}>
                            {t(
                              "현재 장비 종류(플라스크·호신부 등)에는 심연의 뼈를 사용할 수 없습니다.",
                              "Abyssal Bones cannot be used on this item class.",
                            )}
                          </p>
                        )}
                        {otherBones.length > 0 && (
                          <div className="craft-wing-group">
                            <span className="craft-wing-label">
                              {t("기타 부위 훼손 뼈 (무기 턱뼈 · 방어구 갈비뼈 · 장신구 빗장뼈 · 주얼 두개골)", "Other Slot Bones (Jawbone · Rib · Collarbone · Cranium)")}
                            </span>
                            <div className="craft-socket-grid">
                              {otherBones.map(renderOrbSocket)}
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              );
            })()}

            {/* 확장형 섹션 5: 룬 · 영혼 핵 (소켓 가능 베이스일 때 표시) */}
            {currentBase.maxSockets > 0 && (
              <div className={`craft-accordion ${expandedPanels.socketable ? "is-open" : ""}`}>
                <button
                  type="button"
                  className="craft-accordion-head"
                  aria-expanded={expandedPanels.socketable}
                  onClick={() => togglePanel("socketable")}
                >
                  <span className="craft-accordion-title">
                    {expandedPanels.socketable ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                    <Layers size={14} style={{ color: "var(--cs-teal)" }} />
                    <strong>{t("룬 · 영혼 핵", "Runes & Soul Cores")}</strong>
                  </span>
                  <span className="craft-accordion-badge">
                    {t(`홈 ${currentItem.sockets}/${currentBase.maxSockets}`, `${currentItem.sockets}/${currentBase.maxSockets} sockets`)}
                  </span>
                </button>

                {expandedPanels.socketable && (
                  <div className="craft-accordion-body" style={{ display: "grid", gap: 10 }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                      <div style={{ display: "inline-flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                        {currentItem.sockets === 0 ? (
                          <button
                            type="button"
                            className="craft-sim-btn is-gold"
                            onClick={() => {
                              const artId =
                                compiled.bundle.currencies.find((c) => c.kind === "artificer")?.id ??
                                "artificer";
                              commitTransition(
                                { type: "currency", currencyId: artId },
                                "장인의 오브 (소켓 추가)",
                                "Artificer's Orb (+1 Socket)",
                                { keepToolHeld: true },
                              );
                            }}
                          >
                            <Hammer size={13} /> {t("장인의 오브로 소켓 뚫기", "Add Socket with Artificer's Orb")}
                          </button>
                        ) : (
                          <>
                            {Array.from({ length: currentItem.sockets }, (_, idx) => {
                              const rId = currentItem.runes[idx];
                              const sock = rId ? compiled.socketableById.get(rId) : undefined;
                              const isBound = Boolean(sock?.isSocketBound);
                              return (
                                <button
                                  key={idx}
                                  type="button"
                                  className={`craft-sim-btn ${activeSocketIdx === idx ? "is-active" : ""}`}
                                  onClick={() => setActiveSocketIdx(idx)}
                                  title={
                                    sock
                                      ? `${(isKo ? sock.nameKo : sock.name) || sock.name}${isBound ? (isKo ? " (소켓 귀속)" : " (Socket Bound)") : ""}`
                                      : t("빈 소켓", "Empty socket")
                                  }
                                >
                                  {isBound && <Lock size={11} />}
                                  <span>{t(`소켓 #${idx + 1}`, `Socket #${idx + 1}`)}</span>
                                </button>
                              );
                            })}
                            {currentItem.sockets < currentBase.maxSockets && (
                              <button
                                type="button"
                                className="craft-sim-btn"
                                onClick={() => {
                                  const artId =
                                    compiled.bundle.currencies.find((c) => c.kind === "artificer")?.id ??
                                    "artificer";
                                  commitTransition(
                                    { type: "currency", currencyId: artId },
                                    "장인의 오브 (소켓 추가)",
                                    "Artificer's Orb (+1 Socket)",
                                    { keepToolHeld: true },
                                  );
                                }}
                              >
                                + {t("장인의 오브", "Artificer's Orb")}
                              </button>
                            )}
                            {(() => {
                              const safeIdx = Math.min(activeSocketIdx, Math.max(0, currentItem.sockets - 1));
                              const selId = currentItem.runes[safeIdx];
                              const selBound = Boolean(selId && compiled.socketableById.get(selId)?.isSocketBound);
                              return (
                                <button
                                  type="button"
                                  className="craft-sim-btn"
                                  disabled={!selId || selBound}
                                  title={
                                    selBound
                                      ? t(
                                          "소켓 귀속 룬은 비울 수 없습니다. 상단 되돌리기(Ctrl+Z)를 사용하세요.",
                                          "Socket Bound runes cannot be removed. Use Undo (Ctrl+Z).",
                                        )
                                      : undefined
                                  }
                                  onClick={() =>
                                    commitTransition(
                                      { type: "socket_rune", socketIndex: safeIdx, socketableId: null },
                                      `소켓 #${safeIdx + 1} 비우기`,
                                      `Clear Socket #${safeIdx + 1}`,
                                      { keepToolHeld: true },
                                    )
                                  }
                                >
                                  {selBound ? t("귀속됨 (해제 불가)", "Socket Bound") : t("선택 소켓 비우기", "Empty Socket")}
                                </button>
                              );
                            })()}
                          </>
                        )}
                      </div>
                      <input
                        type="text"
                        className="craft-sim-select"
                        placeholder={t("룬 · 영혼 핵 효과 검색…", "Search rune or soul core…")}
                        value={runeSearch}
                        onChange={(e) => setRuneSearch(e.target.value)}
                      />
                    </div>
                    <div className="craft-catalog-scroll">
                      {applicableSocketables.map((sock) => {
                        const entries = resolveSocketableEntriesForBase(sock, currentBase);
                        const lines = resolveSocketableLinesForBase(sock, currentBase, isKo ? "ko" : "en");
                        const addedTags = [...new Set(entries.flatMap((e) => e.addsTags ?? []))];
                        const suffixDelta = entries.reduce((acc, e) => Math.max(acc, e.maxSuffixesDelta ?? 0), 0);
                        return (
                          <button
                            key={sock.id}
                            type="button"
                            className={`craft-catalog-row ${currentItem.sockets === 0 ? "is-disabled" : ""} ${addedTags.length > 0 || suffixDelta > 0 ? "is-warping-rune" : ""}`}
                            aria-disabled={currentItem.sockets === 0}
                            onPointerEnter={(e) => openSocketableTooltip(sock, e.currentTarget)}
                            onPointerLeave={() => setHoverTip(null)}
                            onClick={() => {
                              if (currentItem.sockets === 0) return;
                              const targetIdx = resolveTargetSocketIndex(currentItem, activeSocketIdx);
                              commitTransition(
                                {
                                  type: "socket_rune",
                                  socketIndex: targetIdx,
                                  socketableId: sock.id,
                                },
                                `${sock.nameKo || sock.name} 장착`,
                                `Socket ${sock.name}`,
                                { keepToolHeld: true },
                              );
                              // 다음 빈 소켓이 있으면 자동으로 선택을 넘겨 2소켓 연속 장착을 편하게 만든다.
                              for (let nextIdx = 0; nextIdx < currentItem.sockets; nextIdx += 1) {
                                if (nextIdx !== targetIdx && !currentItem.runes[nextIdx]) {
                                  setActiveSocketIdx(nextIdx);
                                  break;
                                }
                              }
                            }}
                          >
                            {sock.iconUrl && <img src={sock.iconUrl} alt="" loading="lazy" />}
                            <span className="craft-catalog-row-text">
                              <span style={{ display: "flex", alignItems: "center", gap: 4, flexWrap: "wrap" }}>
                                <strong>{(isKo ? sock.nameKo : sock.name) || sock.name}</strong>
                                {addedTags.map((tg) => (
                                  <span key={tg} className="craft-affix-pill is-warping">
                                    {formatCraftWarpingTagLabel(tg, isKo)}
                                  </span>
                                ))}
                                {suffixDelta > 0 && (
                                  <span className="craft-affix-pill is-t1">
                                    {t(`접미 +${suffixDelta}`, `+${suffixDelta}S`)}
                                  </span>
                                )}
                              </span>
                              <small>{lines.join(" · ")}</small>
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </aside>
      </div>

      {/* 화폐·징조·에센스·룬 마우스 오버 플로팅 툴팁 (pointer-events: none) */}
      <CraftHoverTooltip data={hoverTip} lang={lang} />

      {/* 포인터 추적 화폐 스프라이트 */}
      <div className="craft-cursor-orb" ref={cursorOrbRef} aria-hidden="true">
        {heldMeta?.iconUrl && <img src={heldMeta.iconUrl} alt="" />}
      </div>

      {/* 인게임 아이템 붙여넣기 모달 */}
      {renderPasteModal()}
    </main>
  );
};

export default CraftSimulatorPage;
