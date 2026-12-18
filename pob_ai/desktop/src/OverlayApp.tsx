// Tauri 2 로컬 전용 오버레이 창 UI — 웹 공용 파서·판정 카드(src/overlay/*)를 그대로 재사용한다.
// 장기 기기 토큰·고정 HTTPS 통신·수동 1회 클립보드 읽기는 모두 Rust 코어가 소유한다.

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import {
  AlertTriangle,
  AppWindow,
  Check,
  Download,
  FolderDown,
  FolderOpen,
  GitBranch,
  Loader2,
  Lock,
  LogOut,
  RefreshCw,
  Settings,
  ShieldAlert,
  X,
} from "lucide-react";
import type {
  ClipboardNormalizationReport,
  EconomyLookupResponse,
  GameId,
  ItemCompareSlotsResponse,
  ItemCompareStats,
} from "../../web/ui/src/types";
import { equipmentSlotLabel } from "../../web/ui/src/equipmentSlots";
import {
  LanguageDropdown,
  type LanguageOption,
} from "../../web/ui/src/components/LanguageDropdown";
import {
  detectClipboardGame,
  looksLikeItemClipboard,
  parseItemClipboard,
  type ParsedClipboardItem,
} from "../../web/ui/src/overlay/itemClipboardParser";
import { evaluateItemDecision } from "../../web/ui/src/overlay/itemDecisionRules";
import {
  buildOverlayAffixIndex,
  type OverlayAffixIndex,
  type OverlayDbAffixesPayload,
} from "../../web/ui/src/overlay/overlayAffixIndex";
import {
  ItemDecisionCard,
  SlotImpactGrid,
  fmtSlotDeltaLine,
  type EconomyCardState,
  type LiveTradeFilterPayload,
  type LiveTradeResult,
  type SlotComparisonCardState,
} from "../../web/ui/src/overlay/ItemDecisionCard";
import type {
  CraftCandidatesResponse,
  CraftUpsideCompareOutcome,
  CraftUpsideCompareRequest,
} from "../../web/ui/src/overlay/craftUpside";
import {
  DEFAULT_CRAFT_HOTKEY,
  DEFAULT_PASSIVE_HUD_HOTKEY,
  DEFAULT_PRICE_HOTKEY,
  DEFAULT_TOGGLE_APP_HOTKEY,
  type OverlayLang,
} from "./overlayHotkeys";
import type {
  PassiveHudRuntimeState,
  SaveBuildPlannerResult,
} from "./passiveHudTypes";
import {
  OverlaySettingsModal,
  type OverlayAppSettings,
} from "./OverlaySettingsModal";
import { OverlayUpdateModal } from "./OverlayUpdateModal";
import {
  createInitialUpdateStatus,
  isUpdateBusyStage,
  type UpdateCheckResult,
  type UpdateProgressEvent,
  type UpdateStatusSnapshot,
} from "./overlayUpdater";

interface PairedBuildSummary {
  sessionId: string;
  name: string;
  game: GameId;
  revision?: number;
  treeVersion?: string | null;
}

const DEFAULT_APP_SETTINGS: OverlayAppSettings = {
  lang: "ko",
  hideOnBlur: false,
  restoreClipboard: false,
  launchAtLogin: false,
  passiveHudOpacity: 86,
};

interface OverlayConnectionState {
  apiOrigin: string;
  appVersion?: string;
  hotkey: string;
  toggleAppHotkey?: string;
  passiveHudHotkey?: string;
  craftHotkey?: string;
  hotkeyConflict?: string | null;
  toggleAppHotkeyConflict?: string | null;
  passiveHudHotkeyConflict?: string | null;
  craftHotkeyConflict?: string | null;
  passiveHudVisible?: boolean;
  passiveHudClickThrough?: boolean;
  runningGame?: GameId | null;
  settings?: OverlayAppSettings;
  paired: boolean;
  userName?: string | null;
  deviceName?: string | null;
  activeBuild?: PairedBuildSummary | null;
  builds: PairedBuildSummary[];
  statusError?: string | null;
  isElevated?: boolean;
  needsAdminForGame?: boolean;
}

interface GoogleAuthUpdatePayload {
  status: "approved" | "cancelled" | "timeout" | "error";
  message?: string | null;
  state?: OverlayConnectionState | null;
}

interface ClipboardCapturePayload {
  text?: string | null;
  rejectedReason?: string | null;
  elevationRequired?: boolean;
  detectedGame?: GameId | null;
}

interface OverlayCompareOutcome {
  ok: boolean;
  data?: ItemCompareSlotsResponse | null;
  blockedNormalization?: ClipboardNormalizationReport | null;
  errorCode?: string | null;
  errorMessage?: string | null;
}

const activeLeagueCache: Partial<Record<GameId, string>> = {};
const AFFIX_INDEX_TTL_MS = 24 * 60 * 60 * 1000;
const AFFIX_RETRY_COOLDOWN_MS = 60 * 1000;
const affixIndexCache: Partial<Record<GameId, { index: OverlayAffixIndex; fetchedAt: number }>> = {};
const affixFetchInFlight: Partial<Record<GameId, boolean>> = {};
const affixLastErrorAt: Partial<Record<GameId, number>> = {};

function getCachedAffixIndex(targetGame: GameId): OverlayAffixIndex | null {
  const cached = affixIndexCache[targetGame];
  if (!cached) return null;
  if (Date.now() - cached.fetchedAt >= AFFIX_INDEX_TTL_MS) {
    delete affixIndexCache[targetGame];
    return null;
  }
  return cached.index;
}

function prefetchAffixIndexIfStale(targetGame: GameId): void {
  const now = Date.now();
  const cached = affixIndexCache[targetGame];
  if (cached && now - cached.fetchedAt < AFFIX_INDEX_TTL_MS) return;
  if (affixFetchInFlight[targetGame]) return;
  const lastErr = affixLastErrorAt[targetGame] ?? 0;
  if (lastErr && now - lastErr < AFFIX_RETRY_COOLDOWN_MS) return;

  affixFetchInFlight[targetGame] = true;
  void invoke<OverlayDbAffixesPayload>("overlay_get_db_affixes", {
    game: targetGame,
  })
    .then((payload) => {
      const built = buildOverlayAffixIndex(payload);
      if (built && built.game === targetGame) {
        affixIndexCache[targetGame] = { index: built, fetchedAt: Date.now() };
        delete affixLastErrorAt[targetGame];
      }
    })
    .catch(() => {
      affixLastErrorAt[targetGame] = Date.now();
    })
    .finally(() => {
      affixFetchInFlight[targetGame] = false;
    });
}

type OverlayViewMode = "price" | "compare";

const COMPARE_STAT_CARDS: Array<{
  key: keyof ItemCompareStats;
  ko: string;
  en: string;
  ja: string;
  kind: "big" | "int" | "res";
  pct?: "dpsPct" | "ehpPct";
}> = [
  { key: "dps", ko: "DPS", en: "DPS", ja: "DPS", kind: "big", pct: "dpsPct" },
  { key: "ehp", ko: "EHP", en: "EHP", ja: "EHP", kind: "big", pct: "ehpPct" },
  { key: "life", ko: "생명력", en: "Life", ja: "ライフ", kind: "int" },
  { key: "es", ko: "에너지 보호막", en: "Energy Shield", ja: "エナジーシールド", kind: "int" },
  { key: "fireRes", ko: "화염 저항", en: "Fire Res", ja: "火耐性", kind: "res" },
  { key: "coldRes", ko: "냉기 저항", en: "Cold Res", ja: "冷気耐性", kind: "res" },
  { key: "lightningRes", ko: "번개 저항", en: "Lightning Res", ja: "雷耐性", kind: "res" },
  { key: "chaosRes", ko: "카오스 저항", en: "Chaos Res", ja: "混沌耐性", kind: "res" },
];

function isOverlayLang(value: unknown): value is OverlayLang {
  return value === "ko" || value === "en" || value === "ja";
}

const OVERLAY_LANGUAGE_OPTIONS: readonly LanguageOption[] = [
  { code: "ko", nativeLabel: "한국어", shortLabel: "KOR" },
  { code: "en", nativeLabel: "English", shortLabel: "ENG" },
  { code: "ja", nativeLabel: "日本語", shortLabel: "JPN" },
];

function fmtStatValue(value: number, kind: "big" | "int" | "res"): string {
  if (!Number.isFinite(value)) return "-";
  if (kind === "res") return `${Math.round(value)}%`;
  if (kind === "big") {
    if (Math.abs(value) >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
    if (Math.abs(value) < 100) return value.toFixed(1);
  }
  return Math.round(value).toLocaleString();
}

function resolveIconAssetKind(parsed: ParsedClipboardItem): string {
  if (parsed.rarity === "gem" || parsed.category === "gem") return "gem";
  if (parsed.category === "rune") return "rune";
  if (parsed.category === "soul_core") return "soul_core";
  if (parsed.rarity === "currency" || parsed.category === "currency") return "currency";
  if (parsed.rarity === "unique") return "unique";
  return "equipment";
}

function resolveEconomyKind(parsed: ParsedClipboardItem): "unique" | "exchange" | null {
  if (parsed.unidentified) return null;
  if (parsed.rarity === "unique") return "unique";
  if (
    parsed.rarity === "currency" ||
    parsed.category === "currency" ||
    parsed.category === "rune" ||
    parsed.category === "soul_core"
  ) {
    return "exchange";
  }
  return null;
}

/** Google 공식 4색 G 마크 SVG */
const GoogleGIcon: React.FC = () => (
  <svg
    width="14"
    height="14"
    viewBox="0 0 18 18"
    aria-hidden="true"
    style={{ display: "block", flexShrink: 0 }}
  >
    <path
      fill="#4285F4"
      d="M17.64 9.205c0-.639-.057-1.252-.164-1.841H9v3.481h4.844a4.14 4.14 0 0 1-1.796 2.716v2.259h2.908c1.702-1.567 2.684-3.875 2.684-6.615z"
    />
    <path
      fill="#34A853"
      d="M9 18c2.43 0 4.467-.806 5.956-2.18l-2.908-2.259c-.806.54-1.837.86-3.048.86-2.344 0-4.328-1.584-5.036-3.711H.957v2.332A8.997 8.997 0 0 0 9 18z"
    />
    <path
      fill="#FBBC05"
      d="M3.964 10.71A5.41 5.41 0 0 1 3.682 9c0-.593.102-1.17.282-1.71V4.958H.957A8.996 8.996 0 0 0 0 9c0 1.452.348 2.827.957 4.042l3.007-2.332z"
    />
    <path
      fill="#EA4335"
      d="M9 3.58c1.321 0 2.508.454 3.44 1.345l2.582-2.58C13.463.891 11.426 0 9 0A8.997 8.997 0 0 0 .957 4.958L3.964 7.29C4.672 5.163 6.656 3.58 9 3.58z"
    />
  </svg>
);

function isNonEquippable(parsed: ParsedClipboardItem): boolean {
  return (
    parsed.unidentified ||
    parsed.rarity === "currency" ||
    parsed.rarity === "gem" ||
    parsed.category === "currency" ||
    parsed.category === "rune" ||
    parsed.category === "soul_core" ||
    parsed.category === "gem"
  );
}

export const OverlayApp: React.FC = () => {
  const [lang, setLang] = useState<OverlayLang>("ko");
  const cardLang: "ko" | "en" = lang === "ko" ? "ko" : "en";
  const t = useCallback(
    (ko: string, en: string, ja: string) => (lang === "ko" ? ko : lang === "ja" ? ja : en),
    [lang],
  );

  const [game, setGame] = useState<GameId>("poe2");
  // 게스트가 상단 선택창에서 직접 고른 게임은 자동 감지가 덮어쓰지 않도록 기억한다.
  const manualGameOverrideRef = useRef<GameId | null>(null);
  // 현재 캡처된 아이템 자체의 판별 게임(클립보드 구조 → OS 창/경로 → 수동/빌드 순).
  const [itemGame, setItemGame] = useState<GameId | null>(null);
  const [conn, setConn] = useState<OverlayConnectionState>({
    apiOrigin: "https://pobagent.com",
    appVersion: "0.1.0",
    hotkey: DEFAULT_PRICE_HOTKEY,
    toggleAppHotkey: DEFAULT_TOGGLE_APP_HOTKEY,
    passiveHudHotkey: DEFAULT_PASSIVE_HUD_HOTKEY,
    craftHotkey: DEFAULT_CRAFT_HOTKEY,
    settings: DEFAULT_APP_SETTINGS,
    paired: false,
    builds: [],
  });
  const [authInFlight, setAuthInFlight] = useState(false);
  const [authNotice, setAuthNotice] = useState<string | null>(null);
  const [refreshingState, setRefreshingState] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [updateModalOpen, setUpdateModalOpen] = useState(false);
  const [updateStatus, setUpdateStatus] = useState<UpdateStatusSnapshot>(() =>
    createInitialUpdateStatus("0.1.3"),
  );
  const [savingBuildPlanner, setSavingBuildPlanner] = useState(false);
  const [buildPlannerSaved, setBuildPlannerSaved] = useState<SaveBuildPlannerResult | null>(null);
  const [buildPlannerError, setBuildPlannerError] = useState<string | null>(null);
  const [passiveHudVisible, setPassiveHudVisible] = useState(false);
  const [passiveHudClickThrough, setPassiveHudClickThrough] = useState(false);
  const updateBusyRef = useRef(false);
  updateBusyRef.current =
    updateStatus.busy || isUpdateBusyStage(updateStatus.progress.stage);

  const [rawText, setRawText] = useState<string>("");
  const rawTextRef = useRef("");
  rawTextRef.current = rawText;
  const startupUpdatePromptShownRef = useRef(false);
  const openedForStartupUpdateRef = useRef(false);
  const [activeView, setActiveView] = useState<OverlayViewMode>("price");
  const [captureNotice, setCaptureNotice] = useState<string | null>(null);
  const [elevationRequired, setElevationRequired] = useState<boolean>(false);
  const [restartingAdmin, setRestartingAdmin] = useState<boolean>(false);
  const [artUrl, setArtUrl] = useState<string | null>(null);
  const [activeLeagueByGame, setActiveLeagueByGame] = useState<Partial<Record<GameId, string>>>(
    () => ({ ...activeLeagueCache }),
  );
  const [economyState, setEconomyState] = useState<EconomyCardState | null>(null);
  const [slotState, setSlotState] = useState<SlotComparisonCardState | null>(null);
  const [busyCompare, setBusyCompare] = useState(false);
  const [craftManagerBusy, setCraftManagerBusy] = useState(false);
  // 캡처 시점의 사전 캐시 DB 어픽스 인덱스 스냅샷(뒤늦은 로드로 초기 필터 덮어쓰기·2회 자동 검색 방지)
  const [capturedAffixIndex, setCapturedAffixIndex] = useState<OverlayAffixIndex | null>(null);

  const seqRef = useRef(0);
  const effectiveGame: GameId = itemGame ?? conn.activeBuild?.game ?? game;
  const activeLeague: string | null =
    activeLeagueByGame[effectiveGame] ?? activeLeagueCache[effectiveGame] ?? null;
  const buildGameMismatch = Boolean(
    conn.activeBuild && itemGame && conn.activeBuild.game !== itemGame,
  );

  const applyConnState = useCallback((next: OverlayConnectionState) => {
    setConn(next);
    if (isOverlayLang(next.settings?.lang)) {
      setLang(next.settings.lang);
    }
    if (next.isElevated) {
      setElevationRequired(false);
    } else if (next.needsAdminForGame) {
      setElevationRequired(true);
    }
    if (next.activeBuild?.game) {
      setGame(next.activeBuild.game);
    } else if (
      !manualGameOverrideRef.current &&
      (next.runningGame === "poe1" || next.runningGame === "poe2")
    ) {
      setGame(next.runningGame);
    }
  }, []);

  const refreshState = useCallback(async () => {
    setRefreshingState(true);
    try {
      const next = await invoke<OverlayConnectionState>("overlay_get_state");
      applyConnState(next);
    } catch (err) {
      setCaptureNotice(String(err));
    } finally {
      setRefreshingState(false);
    }
  }, [applyConnState]);

  useEffect(() => {
    void refreshState();
  }, [refreshState]);

  // 현재 게임의 활성 리그 조회(희귀·마법 공식 거래소 링크에 실제 리그명 반영)
  useEffect(() => {
    const cached = activeLeagueCache[effectiveGame];
    if (cached) {
      setActiveLeagueByGame((prev) =>
        prev[effectiveGame] === cached ? prev : { ...prev, [effectiveGame]: cached },
      );
      return;
    }
    let cancelled = false;
    void invoke<{ defaultLeague?: string | null }>("overlay_get_leagues", {
      game: effectiveGame,
    })
      .then((res) => {
        if (cancelled) return;
        const league = res?.defaultLeague?.trim() || null;
        if (league) {
          activeLeagueCache[effectiveGame] = league;
          setActiveLeagueByGame((prev) => ({ ...prev, [effectiveGame]: league }));
        }
      })
      .catch(() => {
        // 기본 리그 조회 실패 시 서버가 각 게임의 기본 리그로 자동 처리한다.
      });
    return () => {
      cancelled = true;
    };
  }, [effectiveGame]);

  // CSP(connect-src 'none')를 유지한 채 Rust 고정 오리진 24h 로컬 캐시에서 DB 어픽스 인덱스를 사전 준비한다.
  useEffect(() => {
    prefetchAffixIndexIfStale(effectiveGame);
  }, [effectiveGame]);

  const parsed = useMemo(
    () => (looksLikeItemClipboard(rawText) ? parseItemClipboard(rawText) : null),
    [rawText],
  );
  const decision = useMemo(
    () => (parsed ? evaluateItemDecision(parsed, { affixIndex: capturedAffixIndex }) : null),
    [parsed, capturedAffixIndex],
  );

  const analyzeClipboardText = useCallback(
    async (text: string, activeGame: GameId) => {
      if (!looksLikeItemClipboard(text)) {
        setCaptureNotice(
          t(
            "PoE 아이템 텍스트가 아닙니다. 인게임에서 아이템 위에 마우스를 올리고 Ctrl+Alt+C 또는 Ctrl+C 후 단축키를 누르세요.",
            "Clipboard does not contain a PoE item. Copy an item with Ctrl+Alt+C / Ctrl+C first.",
            "PoEのアイテムテキストではありません。ゲーム内でアイテムにカーソルを合わせて Ctrl+Alt+C または Ctrl+C を押してからショートカットを実行してください。",
          ),
        );
        return;
      }
      const seq = ++seqRef.current;
      setCaptureNotice(null);
      // 현재 캡처는 준비된 스냅샷만 즉시 사용하고, 만료·이전 실패 시에는 백그라운드에서 다음 캡처용으로 갱신한다.
      setCapturedAffixIndex(getCachedAffixIndex(activeGame));
      prefetchAffixIndexIfStale(activeGame);
      setRawText(text);
      // 시세 판단 우선: 새 아이템을 읽으면 시세 탭으로 즉시 전환하고 이전 비교 결과·이미지를 비운다.
      setActiveView("price");
      setSlotState(null);
      setBusyCompare(false);
      setArtUrl(null);
      const itemParsed = parseItemClipboard(text);
      const ecoKind = resolveEconomyKind(itemParsed);

      // 아이템 아트워크(data URI) 비동기 조회 — CSP 완화 없이 Rust가 고정 오리진에서 직접 수신
      void invoke<string | null>("overlay_resolve_item_icon", {
        game: activeGame,
        name: itemParsed.name || null,
        base: itemParsed.baseType || null,
        rarity: itemParsed.rarity,
        kind: resolveIconAssetKind(itemParsed),
      })
        .then((uri) => {
          if (seq !== seqRef.current) return;
          setArtUrl(uri ?? null);
        })
        .catch(() => {
          if (seq !== seqRef.current) return;
          setArtUrl(null);
        });

      // 공개 참고 시세(poe.ninja) 비동기 조회 — 한·영 모두 직접 조회
      if (ecoKind) {
        const queryName = (itemParsed.name || itemParsed.baseType).trim();
        const queryBase =
          ecoKind === "unique" && itemParsed.lang === "en" && itemParsed.baseType !== queryName
            ? itemParsed.baseType
            : undefined;
        setEconomyState({ loading: true, data: null, error: null });
        void invoke<EconomyLookupResponse>("overlay_lookup_economy", {
          game: activeGame,
          name: queryName,
          kind: ecoKind,
          base: queryBase ?? null,
          corrupted: ecoKind === "unique" ? itemParsed.corrupted : null,
          // 게임 전환 직후 이전 게임의 리그명이 섞이지 않도록 해당 게임 전용 캐시만 전달한다.
          league: activeLeagueCache[activeGame] ?? null,
        })
          .then((data) => {
            if (seq !== seqRef.current) return;
            setEconomyState({ loading: false, data, error: null });
          })
          .catch((err) => {
            if (seq !== seqRef.current) return;
            setEconomyState({ loading: false, data: null, error: String(err) });
          });
      } else {
        setEconomyState(null);
      }
    },
    [t],
  );

  // 온디맨드 내 빌드 비교 — 유저가 [내 빌드와 비교] 버튼을 클릭할 때만 실행한다.
  const handleRunBuildCompare = useCallback(async () => {
    if (
      !rawText ||
      !parsed ||
      !conn.paired ||
      !conn.activeBuild ||
      buildGameMismatch ||
      isNonEquippable(parsed) ||
      busyCompare
    ) {
      return;
    }
    const seq = seqRef.current;
    setBusyCompare(true);
    setCaptureNotice(null);
    setSlotState({ loading: true, data: null, activeSlot: null, blockedNormalization: null });
    try {
      const outcome = await invoke<OverlayCompareOutcome>("overlay_compare_slots", {
        raw: rawText,
      });
      if (seq !== seqRef.current) return;
      if (outcome.ok && outcome.data) {
        const firstOk = outcome.data.results.find((r) => r.ok)?.slot ?? outcome.data.results[0]?.slot ?? null;
        setSlotState({
          loading: false,
          data: outcome.data,
          activeSlot: firstOk,
          blockedNormalization: null,
        });
      } else {
        setSlotState({
          loading: false,
          data: null,
          activeSlot: null,
          error: outcome.errorMessage ?? null,
          blockedNormalization: outcome.blockedNormalization ?? null,
        });
        if (outcome.errorCode === "auth_invalid" || outcome.errorCode === "build_unavailable") {
          void refreshState();
        }
        if (outcome.errorMessage) {
          setCaptureNotice(outcome.errorMessage);
        }
      }
    } catch (err) {
      if (seq !== seqRef.current) return;
      setSlotState(null);
      setCaptureNotice(String(err));
    } finally {
      if (seq === seqRef.current) setBusyCompare(false);
    }
  }, [rawText, parsed, conn.paired, conn.activeBuild, buildGameMismatch, busyCompare, refreshState]);

  // Rust 단축키(기본 Ctrl+D)에서 지정된 overlay 창으로만 전송된 1회 클립보드 이벤트 수신
  useEffect(() => {
    const unlistenPromise = listen<ClipboardCapturePayload>("overlay-clipboard-item", (event) => {
      const payload = event.payload;
      if (payload.elevationRequired) {
        setElevationRequired(true);
        setCaptureNotice(null);
        return;
      }
      if (payload.rejectedReason) {
        setCaptureNotice(payload.rejectedReason);
        return;
      }
      if (payload.text) {
        openedForStartupUpdateRef.current = false;
        if (!updateBusyRef.current) {
          setUpdateModalOpen(false);
        }
        setElevationRequired(false);
        // 1순위: 클립보드 구조(배타 단서) → 2순위: OS 창 제목·경로 → 3순위: 게스트 수동 선택 → 4순위: 활성 빌드/기본값
        const clipboardGame = detectClipboardGame(payload.text);
        const osGame: GameId | null =
          payload.detectedGame === "poe1" || payload.detectedGame === "poe2"
            ? payload.detectedGame
            : null;
        const targetGame: GameId =
          clipboardGame ??
          osGame ??
          (!conn.activeBuild ? manualGameOverrideRef.current : null) ??
          conn.activeBuild?.game ??
          game;
        setItemGame(targetGame);
        if (!conn.activeBuild) {
          if (clipboardGame) {
            // 복사한 아이템 자체가 다른 게임으로 확정되면 이전 수동 선택을 최신 게임으로 맞춘다.
            if (manualGameOverrideRef.current && manualGameOverrideRef.current !== clipboardGame) {
              manualGameOverrideRef.current = null;
            }
            setGame(clipboardGame);
          } else if (osGame && !manualGameOverrideRef.current && osGame !== game) {
            setGame(osGame);
          }
        }
        void analyzeClipboardText(payload.text, targetGame);
      }
    });
    return () => {
      void unlistenPromise.then((fn) => fn());
    };
  }, [analyzeClipboardText, conn.activeBuild, game]);

  const handleRestartAsAdmin = async () => {
    setRestartingAdmin(true);
    setCaptureNotice(null);
    try {
      await invoke("overlay_restart_as_admin");
    } catch (err) {
      setRestartingAdmin(false);
      setCaptureNotice(String(err));
    }
  };

  // 설정·업데이트 팝업 열림 상태를 Rust 코어에 동기화해 hideOnBlur가 작업 중 창을 숨기지 않게 한다.
  useEffect(() => {
    void invoke("overlay_set_settings_open", {
      open: settingsOpen || updateModalOpen,
    }).catch(() => {});
  }, [settingsOpen, updateModalOpen]);

  // 오버레이 창이 Alt+F4·외부 숨김 등으로 닫힐 때 설정/업데이트 모달 상태를 즉시 정리한다.
  useEffect(() => {
    const unlistenPromise = listen("overlay-closed", () => {
      setSettingsOpen(false);
      if (!updateBusyRef.current) {
        setUpdateModalOpen(false);
      }
    });
    return () => {
      void unlistenPromise.then((fn) => fn());
    };
  }, []);

  // 앱 자동 업데이트 상태 초기화 및 백그라운드·트레이·진행률 이벤트 구독
  const refreshUpdateStatus = useCallback(async () => {
    try {
      const snap = await invoke<UpdateStatusSnapshot>("overlay_get_update_status");
      setUpdateStatus(snap);
      // 시작 직후 확인이 이벤트 구독보다 먼저 끝났어도 업데이트 안내 창을 놓치지 않고 1회 띄운다.
      if (
        snap.startupPromptPending &&
        snap.lastCheck?.available &&
        !startupUpdatePromptShownRef.current
      ) {
        startupUpdatePromptShownRef.current = true;
        openedForStartupUpdateRef.current = !rawTextRef.current;
        setSettingsOpen(false);
        setUpdateModalOpen(true);
      }
    } catch {
      // 브라우저 미리보기나 구버전 코어에서는 무시
    }
  }, []);

  useEffect(() => {
    void refreshUpdateStatus();
  }, [refreshUpdateStatus]);

  const handleCheckUpdate = useCallback(async () => {
    setUpdateStatus((prev) => ({
      ...prev,
      busy: true,
      progress: {
        stage: "checking",
        version: prev.lastCheck?.version ?? null,
        downloadedBytes: 0,
        totalBytes: null,
        percent: null,
        message: null,
      },
    }));
    try {
      const result = await invoke<UpdateCheckResult>("overlay_check_update");
      setUpdateStatus((prev) => ({
        ...prev,
        currentVersion: result.currentVersion || prev.currentVersion,
        lastCheck: result,
        busy: false,
        progress: {
          stage: result.error
            ? "error"
            : result.available
              ? "available"
              : "up_to_date",
          version: result.version,
          downloadedBytes: 0,
          totalBytes: null,
          percent: null,
          message: result.error,
        },
      }));
    } catch (err) {
      setUpdateStatus((prev) => ({
        ...prev,
        busy: false,
        progress: {
          stage: "error",
          version: prev.lastCheck?.version ?? null,
          downloadedBytes: 0,
          totalBytes: null,
          percent: null,
          message: String(err),
        },
      }));
    }
  }, []);

  const handleInstallUpdate = useCallback(async () => {
    setUpdateModalOpen(true);
    setSettingsOpen(false);
    setUpdateStatus((prev) => ({
      ...prev,
      busy: true,
      progress: {
        stage: "downloading",
        version: prev.lastCheck?.version ?? prev.progress.version,
        downloadedBytes: 0,
        totalBytes: null,
        percent: 0,
        message: null,
      },
    }));
    try {
      await invoke("overlay_install_update");
    } catch (err) {
      setUpdateStatus((prev) => ({
        ...prev,
        busy: false,
        progress: {
          stage: "error",
          version: prev.lastCheck?.version ?? prev.progress.version,
          downloadedBytes: prev.progress.downloadedBytes,
          totalBytes: prev.progress.totalBytes,
          percent: prev.progress.percent,
          message: String(err),
        },
      }));
    }
  }, []);

  useEffect(() => {
    const unlistenAvail = listen<UpdateCheckResult>("overlay-update-available", (event) => {
      const res = event.payload;
      setUpdateStatus((prev) => ({
        ...prev,
        currentVersion: res.currentVersion || prev.currentVersion,
        lastCheck: res,
        busy: false,
        startupPromptPending: res.available,
        progress: {
          stage: res.available ? "available" : "up_to_date",
          version: res.version,
          downloadedBytes: 0,
          totalBytes: null,
          percent: null,
          message: res.error,
        },
      }));
      // 앱 실행 시 새 버전이 감지되면 업데이트 안내 창을 자동으로 연다.
      if (res.available && !startupUpdatePromptShownRef.current) {
        startupUpdatePromptShownRef.current = true;
        openedForStartupUpdateRef.current = !rawTextRef.current;
        setSettingsOpen(false);
        setUpdateModalOpen(true);
      }
    });
    const unlistenProg = listen<UpdateProgressEvent>("overlay-update-progress", (event) => {
      const prog = event.payload;
      setUpdateStatus((prev) => ({
        ...prev,
        busy: isUpdateBusyStage(prog.stage),
        progress: prog,
      }));
    });
    const unlistenOpen = listen("overlay-open-update", () => {
      openedForStartupUpdateRef.current = false;
      setSettingsOpen(false);
      setUpdateModalOpen(true);
      void refreshUpdateStatus();
    });
    const unlistenOpenSettings = listen("overlay-open-settings", () => {
      setUpdateModalOpen(false);
      setSettingsOpen(true);
    });
    const unlistenPassiveHud = listen<PassiveHudRuntimeState>("passive-hud-state", (event) => {
      setPassiveHudVisible(Boolean(event.payload?.visible));
      setPassiveHudClickThrough(Boolean(event.payload?.clickThrough));
    });
    return () => {
      void unlistenAvail.then((fn) => fn());
      void unlistenProg.then((fn) => fn());
      void unlistenOpen.then((fn) => fn());
      void unlistenOpenSettings.then((fn) => fn());
      void unlistenPassiveHud.then((fn) => fn());
    };
  }, [refreshUpdateStatus]);

  useEffect(() => {
    if (typeof conn.passiveHudVisible === "boolean") {
      setPassiveHudVisible(conn.passiveHudVisible);
    }
    if (typeof conn.passiveHudClickThrough === "boolean") {
      setPassiveHudClickThrough(conn.passiveHudClickThrough);
    }
  }, [conn.passiveHudVisible, conn.passiveHudClickThrough]);

  useEffect(() => {
    setBuildPlannerSaved(null);
    setBuildPlannerError(null);
  }, [conn.activeBuild?.sessionId]);

  const handleSetHotkeyRecording = useCallback(async (recording: boolean) => {
    await invoke("overlay_set_hotkey_recording", { recording });
  }, []);

  const handleSavePriceHotkey = useCallback(
    async (hotkeyStr: string) => {
      const next = await invoke<OverlayConnectionState>("overlay_set_hotkey", {
        hotkey: hotkeyStr,
      });
      applyConnState(next);
    },
    [applyConnState],
  );

  const handleSaveToggleAppHotkey = useCallback(
    async (hotkeyStr: string) => {
      const next = await invoke<OverlayConnectionState>("overlay_set_toggle_app_hotkey", {
        hotkey: hotkeyStr,
      });
      applyConnState(next);
    },
    [applyConnState],
  );

  const handleSavePassiveHudHotkey = useCallback(
    async (hotkeyStr: string) => {
      const next = await invoke<OverlayConnectionState>("overlay_set_passive_hud_hotkey", {
        hotkey: hotkeyStr,
      });
      applyConnState(next);
    },
    [applyConnState],
  );

  const handleSaveCraftHotkey = useCallback(
    async (hotkeyStr: string) => {
      const next = await invoke<OverlayConnectionState>("overlay_set_craft_hotkey", {
        hotkey: hotkeyStr,
      });
      applyConnState(next);
    },
    [applyConnState],
  );

  const handleTogglePassiveHud = useCallback(async () => {
    try {
      await invoke("overlay_toggle_passive_hud");
    } catch (err) {
      setCaptureNotice(String(err));
    }
  }, []);

  const handleSavePoe2BuildPlanner = useCallback(async () => {
    setSavingBuildPlanner(true);
    setBuildPlannerError(null);
    try {
      const res = await invoke<SaveBuildPlannerResult>("overlay_save_poe2_build_planner");
      setBuildPlannerSaved(res);
    } catch (err) {
      setBuildPlannerSaved(null);
      setBuildPlannerError(String(err));
    } finally {
      setSavingBuildPlanner(false);
    }
  }, []);

  const handleOpenBuildPlannerDir = useCallback(async () => {
    try {
      await invoke("overlay_open_build_planner_dir");
    } catch (err) {
      setBuildPlannerError(String(err));
    }
  }, []);

  const handleUpdateSettings = useCallback(
    async (patch: Partial<OverlayAppSettings>) => {
      if (isOverlayLang(patch.lang)) {
        setLang(patch.lang);
      }
      const next = await invoke<OverlayConnectionState>("overlay_update_settings", {
        patch,
      });
      applyConnState(next);
    },
    [applyConnState],
  );

  const handleOpenMainApp = useCallback(async () => {
    try {
      await invoke("overlay_open_main_app");
    } catch (err) {
      setCaptureNotice(String(err));
    }
  }, []);

  const handleOpenLogsDir = useCallback(async () => {
    await invoke("overlay_open_logs_dir");
  }, []);

  const handleCopyDiagnostics = useCallback(async () => {
    const summary = await invoke<string>("overlay_get_diagnostics_summary");
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(summary);
      return true;
    }
    return false;
  }, []);

  // ESC 키 처리: 설정·업데이트 팝업이 열려 있을 때는 각 모달이 처리하고, 평소에는 오버레이 숨김
  useEffect(() => {
    if (settingsOpen || updateModalOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        void invoke("overlay_hide");
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [settingsOpen, updateModalOpen]);

  // Rust 루프백 Google OAuth 완료/취소/오류 이벤트 수신
  useEffect(() => {
    const unlistenPromise = listen<GoogleAuthUpdatePayload>("overlay-auth-updated", (event) => {
      const payload = event.payload;
      setAuthInFlight(false);
      if (payload.status === "approved" && payload.state) {
        setAuthNotice(null);
        setCaptureNotice(null);
        applyConnState(payload.state);
        return;
      }
      if (payload.message) {
        setAuthNotice(payload.message);
      }
    });
    return () => {
      void unlistenPromise.then((fn) => fn());
    };
  }, [applyConnState]);

  const handleStartGoogleLogin = async () => {
    setAuthNotice(null);
    setCaptureNotice(null);
    setAuthInFlight(true);
    try {
      await invoke("overlay_start_google_login");
    } catch (err) {
      setAuthInFlight(false);
      setAuthNotice(String(err));
    }
  };

  const handleCancelGoogleLogin = async () => {
    setAuthInFlight(false);
    try {
      await invoke("overlay_cancel_google_login");
    } catch {
      // 이미 종료된 리스너는 무시
    }
  };

  const handleRevoke = async () => {
    setAuthInFlight(false);
    setAuthNotice(null);
    try {
      const next = await invoke<OverlayConnectionState>("overlay_revoke_pairing");
      applyConnState(next);
      setSlotState(null);
    } catch (err) {
      setCaptureNotice(String(err));
    }
  };

  const handleSwitchBuild = async (opaqueSessionId: string) => {
    if (!opaqueSessionId) return;
    try {
      const next = await invoke<OverlayConnectionState>("overlay_switch_build", {
        sessionId: opaqueSessionId,
      });
      applyConnState(next);
      setSlotState(null);
      if (rawText) {
        const nextGame: GameId =
          detectClipboardGame(rawText) ?? next.activeBuild?.game ?? game;
        setItemGame(nextGame);
        void analyzeClipboardText(rawText, nextGame);
      }
    } catch (err) {
      setCaptureNotice(String(err));
    }
  };

  const handleOpenCompareTab = useCallback(() => {
    if (!parsed || isNonEquippable(parsed)) return;
    setActiveView("compare");
    if (conn.paired && conn.activeBuild && !buildGameMismatch && !slotState?.data && !busyCompare) {
      void handleRunBuildCompare();
    }
  }, [
    parsed,
    conn.paired,
    conn.activeBuild,
    buildGameMismatch,
    slotState?.data,
    busyCompare,
    handleRunBuildCompare,
  ]);

  const handleOpenTradeUrl = useCallback((url: string) => {
    void invoke("overlay_open_trade_url", { url }).catch((err) => {
      setCaptureNotice(String(err));
    });
  }, []);

  const handleLiveTradeSearch = useCallback(
    (payload: LiveTradeFilterPayload) =>
      invoke<LiveTradeResult>("overlay_trade_search", { request: payload }),
    [],
  );

  const handleLoadCraftCandidates = useCallback(
    (params: { game: GameId; league: string; raw: string; lang: "ko" | "en" }) =>
      invoke<CraftCandidatesResponse>("overlay_get_craft_candidates", params),
    [],
  );

  const handleCompareCraftCandidate = useCallback(
    (request: CraftUpsideCompareRequest<LiveTradeFilterPayload>) =>
      invoke<CraftUpsideCompareOutcome>("overlay_search_trade_craft_upside", { request }),
    [],
  );

  const equippable = Boolean(parsed && !isNonEquippable(parsed));
  // PoE 2 일반·마법·희귀 감정된 장비만 오버레이에서 크래프팅 매니저(/craft) 바로 열기 버튼을 노출한다.
  const canOpenCraft = Boolean(
    parsed &&
      rawText &&
      effectiveGame === "poe2" &&
      (parsed.rarity === "normal" || parsed.rarity === "magic" || parsed.rarity === "rare") &&
      !parsed.unidentified &&
      !isNonEquippable(parsed) &&
      parsed.category !== "coin",
  );

  const handleOpenCraftManager = useCallback(async () => {
    if (!canOpenCraft || !rawText || craftManagerBusy) return;
    setCraftManagerBusy(true);
    setCaptureNotice(null);
    try {
      await invoke("overlay_open_craft_item", {
        raw: rawText,
        game: effectiveGame,
      });
    } catch (err) {
      setCaptureNotice(String(err));
    } finally {
      setCraftManagerBusy(false);
    }
  }, [canOpenCraft, rawText, craftManagerBusy, effectiveGame]);
  const activeSlotEntry = useMemo(() => {
    const entries = slotState?.data?.results ?? [];
    if (entries.length === 0) return null;
    return entries.find((e) => e.slot === slotState?.activeSlot) ?? entries.find((e) => e.ok) ?? entries[0];
  }, [slotState]);

  const compareTabBadge = useMemo(() => {
    if (!activeSlotEntry?.ok || !activeSlotEntry.delta) return null;
    const dps = fmtSlotDeltaLine(activeSlotEntry.delta.dps, activeSlotEntry.delta.dpsPct);
    const ehp = fmtSlotDeltaLine(activeSlotEntry.delta.ehp, activeSlotEntry.delta.ehpPct);
    if (dps.tone !== "is-zero") return `DPS ${dps.text}`;
    if (ehp.tone !== "is-zero") return `EHP ${ehp.text}`;
    return t("변화 없음", "No delta", "変化なし");
  }, [activeSlotEntry, t]);

  const slotLabel = (slot: string) => equipmentSlotLabel(slot, lang);
  const toggleAppHotkey = conn.toggleAppHotkey || DEFAULT_TOGGLE_APP_HOTKEY;
  const passiveHudHotkey = conn.passiveHudHotkey || DEFAULT_PASSIVE_HUD_HOTKEY;
  const craftHotkey = conn.craftHotkey || DEFAULT_CRAFT_HOTKEY;
  const appSettings: OverlayAppSettings = {
    ...DEFAULT_APP_SETTINGS,
    ...(conn.settings ?? {}),
    lang,
  };
  const hasHotkeyConflict = Boolean(
    conn.hotkeyConflict ||
      conn.toggleAppHotkeyConflict ||
      conn.passiveHudHotkeyConflict ||
      conn.craftHotkeyConflict,
  );

  return (
    <div className="hud-shell">
      <header className="hud-titlebar" data-tauri-drag-region>
        <div className="hud-brand" data-tauri-drag-region>
          <span>POB AGENT</span>
          <span className="hud-pill">OVERLAY</span>
        </div>
        {parsed && decision && (
          <div className="hud-seg" role="tablist" aria-label={t("보기 전환", "View mode", "表示切替")}>
            <button
              type="button"
              role="tab"
              aria-selected={activeView === "price"}
              className={`hud-seg-btn ${activeView === "price" ? "is-active" : ""}`}
              onClick={() => setActiveView("price")}
            >
              {t("시세 판단", "Price Check", "相場チェック")}
            </button>
            {equippable && (
              <button
                type="button"
                role="tab"
                aria-selected={activeView === "compare"}
                className={`hud-seg-btn ${activeView === "compare" ? "is-active" : ""}`}
                onClick={handleOpenCompareTab}
              >
                {busyCompare && <Loader2 size={11} className="spin" />}
                <span>{t("내 빌드 비교", "Build Compare", "ビルド比較")}</span>
                {compareTabBadge && <span className="hud-seg-meta">{compareTabBadge}</span>}
              </button>
            )}
          </div>
        )}
        <div className="hud-controls">
          {(updateStatus.lastCheck?.available ||
            updateStatus.busy ||
            isUpdateBusyStage(updateStatus.progress.stage)) && (
            <button
              type="button"
              className={`hud-btn hud-update-pill ${updateStatus.busy ? "is-busy" : ""}`}
              onClick={() => setUpdateModalOpen(true)}
              title={t("새 버전 업데이트 열기", "Open app update", "アップデートを開く")}
            >
              {updateStatus.busy ? (
                <Loader2 size={11} className="spin" />
              ) : (
                <Download size={11} />
              )}
              <span>
                {updateStatus.progress.stage === "downloading" &&
                typeof updateStatus.progress.percent === "number"
                  ? `${Math.round(updateStatus.progress.percent)}%`
                  : updateStatus.lastCheck?.version
                    ? `v${updateStatus.lastCheck.version}`
                    : t("업데이트", "Update", "アップデート")}
              </span>
            </button>
          )}
          <button
            type="button"
            className="hud-btn hud-btn-icon"
            onClick={() => void handleOpenMainApp()}
            title={t(
              `POB AGENT 창 열기/닫기 (${toggleAppHotkey})`,
              `Toggle POB AGENT window (${toggleAppHotkey})`,
              `POB AGENT ウィンドウを開く/閉じる (${toggleAppHotkey})`,
            )}
            aria-label={t("POB AGENT 창 열기", "Open POB AGENT window", "POB AGENT ウィンドウを開く")}
          >
            <AppWindow size={13} />
          </button>
          <button
            type="button"
            className={`hud-btn hud-settings-btn ${settingsOpen ? "is-open" : ""} ${
              hasHotkeyConflict ? "has-alert" : ""
            }`}
            onClick={() => setSettingsOpen(true)}
            title={t(
              "앱 설정 (단축키 · 동작 · 진단)",
              "App Settings (Hotkeys, Behavior, Diagnostics)",
              "アプリ設定（ショートカット・動作・診断）",
            )}
            aria-label={t("앱 설정 열기", "Open app settings", "アプリ設定を開く")}
          >
            <Settings size={12} />
            <span>{t("설정", "Settings", "設定")}</span>
            {hasHotkeyConflict && <span className="hud-alert-dot" aria-hidden="true" />}
          </button>
          <LanguageDropdown
            value={lang}
            options={OVERLAY_LANGUAGE_OPTIONS}
            onChange={(next) => {
              if (isOverlayLang(next)) {
                void handleUpdateSettings({ lang: next });
              }
            }}
            ariaLabel={t("표시 언어 선택", "Select display language", "表示言語を選択")}
            compact
          />
          <button
            type="button"
            className="hud-btn hud-btn-icon"
            onClick={() => void invoke("overlay_hide")}
            title={t("숨기기 (Esc)", "Hide (Esc)", "非表示 (Esc)")}
            aria-label={t("숨기기", "Hide", "非表示")}
          >
            <X size={13} />
          </button>
        </div>
      </header>

      <div className="hud-bar">
        {conn.paired ? (
          <>
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span style={{ fontSize: 11, color: "#87e4a3", fontWeight: 700 }}>
                ● {conn.userName || t("로그인됨", "Signed in", "ログイン済み")}
              </span>
              {conn.builds.length > 0 ? (
                <select
                  className="hud-select"
                  value={conn.activeBuild?.sessionId ?? ""}
                  onChange={(e) => void handleSwitchBuild(e.target.value)}
                  aria-label={t("비교 기준 빌드 선택", "Select comparison build", "比較するビルドを選択")}
                >
                  {!conn.activeBuild && (
                    <option value="" disabled>
                      {t("비교할 빌드 선택…", "Select a build…", "比較するビルドを選択…")}
                    </option>
                  )}
                  {conn.builds.map((b) => (
                    <option key={b.sessionId} value={b.sessionId}>
                      [{b.game.toUpperCase()}] {b.name}
                    </option>
                  ))}
                </select>
              ) : (
                <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                  {t("저장된 빌드 없음", "No saved builds", "保存済みビルドなし")}
                </span>
              )}
              <button
                type="button"
                className="hud-btn hud-btn-icon"
                disabled={refreshingState}
                onClick={() => void refreshState()}
                title={t("빌드 목록 새로고침", "Refresh build list", "ビルド一覧を更新")}
                aria-label={t("빌드 목록 새로고침", "Refresh build list", "ビルド一覧を更新")}
              >
                <RefreshCw size={11} className={refreshingState ? "spin" : undefined} />
              </button>
              {conn.activeBuild && (
                <>
                  {conn.activeBuild.game === "poe2" && (
                    <button
                      type="button"
                      className="hud-btn hud-btn-gold"
                      disabled={savingBuildPlanner}
                      onClick={() => void handleSavePoe2BuildPlanner()}
                      title={t(
                        "현재 빌드를 PoE 2 인게임 Build Planner(.build) 폴더에 바로 저장",
                        "Save this build directly to PoE 2's in-game BuildPlanner folder",
                        "このビルドを PoE 2 ゲーム内 Build Planner フォルダへ直接保存",
                      )}
                    >
                      {savingBuildPlanner ? (
                        <Loader2 size={11} className="spin" />
                      ) : (
                        <FolderDown size={11} />
                      )}
                      <span>{t("빌드 플래너 적용(.build)", "Apply Build Planner (.build)", "ビルドプランナー適用(.build)")}</span>
                    </button>
                  )}
                  <button
                    type="button"
                    className={`hud-btn hud-passive-hud-btn ${passiveHudVisible ? "is-active" : ""}`}
                    onClick={() => void handleTogglePassiveHud()}
                    title={t(
                      `패시브 가이드 반투명 HUD 열기/닫기 (${passiveHudHotkey})`,
                      `Toggle translucent Passive Guide HUD (${passiveHudHotkey})`,
                      `半透明パッシブガイド HUD の開閉 (${passiveHudHotkey})`,
                    )}
                  >
                    {passiveHudClickThrough ? <Lock size={11} /> : <GitBranch size={11} />}
                    <span>
                      {passiveHudClickThrough
                        ? t("HUD 잠금 해제", "Unlock HUD", "HUD ロック解除")
                        : t("패시브 HUD", "Passive HUD", "パッシブ HUD")}
                    </span>
                  </button>
                </>
              )}
            </div>
            <button type="button" className="hud-btn" onClick={() => void handleRevoke()}>
              <LogOut size={11} />
              {t("로그아웃", "Sign Out", "ログアウト")}
            </button>
          </>
        ) : (
          <>
            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <select
                className="hud-select"
                value={effectiveGame}
                onChange={(e) => {
                  const chosen = e.target.value as GameId;
                  manualGameOverrideRef.current = chosen;
                  setGame(chosen);
                  if (rawText) {
                    setItemGame(chosen);
                    void analyzeClipboardText(rawText, chosen);
                  }
                }}
                aria-label={t("게임 선택", "Select game", "ゲームを選択")}
              >
                <option value="poe2">PoE 2</option>
                <option value="poe1">PoE 1</option>
              </select>
              <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                {t(
                  "비로그인 (시세·롤 사용 가능)",
                  "Guest (price & rolls available)",
                  "ゲスト（相場・ロール確認可能）",
                )}
              </span>
            </div>
            <button
              type="button"
              className="hud-btn hud-btn-google"
              disabled={authInFlight}
              onClick={() => void handleStartGoogleLogin()}
            >
              {authInFlight ? <Loader2 size={13} className="spin" /> : <GoogleGIcon />}
              <span>{t("Google로 로그인", "Sign in with Google", "Googleでログイン")}</span>
            </button>
          </>
        )}
      </div>

      <main className="hud-body">
        {hasHotkeyConflict && (
          <div className="hud-admin-box" role="alert">
            <div className="hud-admin-head">
              <span className="hud-admin-title">
                <AlertTriangle size={13} />
                {t("전역 단축키 충돌 감지", "Global hotkey conflict detected", "グローバルショートカットの競合を検出")}
              </span>
              <button
                type="button"
                className="hud-btn hud-btn-gold"
                onClick={() => setSettingsOpen(true)}
              >
                <Settings size={11} />
                {t("설정에서 단축키 변경", "Change in Settings", "設定で変更")}
              </button>
            </div>
            <div className="hud-admin-desc">
              {conn.hotkeyConflict && (
                <div>
                  • {t("시세 확인", "Price Check", "相場チェック")} ({conn.hotkey}): {conn.hotkeyConflict}
                </div>
              )}
              {conn.toggleAppHotkeyConflict && (
                <div>
                  • {t("POB AGENT 열기/닫기", "Toggle POB AGENT", "POB AGENT 開閉")} ({toggleAppHotkey}):{" "}
                  {conn.toggleAppHotkeyConflict}
                </div>
              )}
              {conn.passiveHudHotkeyConflict && (
                <div>
                  • {t("패시브 가이드 HUD", "Passive Guide HUD", "パッシブガイド HUD")} ({passiveHudHotkey}):{" "}
                  {conn.passiveHudHotkeyConflict}
                </div>
              )}
              {conn.craftHotkeyConflict && (
                <div>
                  • {t("인게임 크래프팅 바로 열기", "Instant Craft Hotkey", "インゲームクラフト即時起動")} (
                  {craftHotkey}): {conn.craftHotkeyConflict}
                </div>
              )}
            </div>
          </div>
        )}
        {buildPlannerSaved && (
          <div className="hud-bp-box" role="status">
            <div className="hud-bp-head">
              <span className="hud-bp-title">
                <Check size={13} />
                {t(
                  `PoE 2 Build Planner 저장 완료 (${buildPlannerSaved.nodeCount}노드)`,
                  `Saved to PoE 2 Build Planner (${buildPlannerSaved.nodeCount} nodes)`,
                  `PoE 2 Build Planner 保存完了（${buildPlannerSaved.nodeCount}ノード）`,
                )}
              </span>
              <div className="hud-bp-actions">
                <button
                  type="button"
                  className="hud-btn"
                  onClick={() => void handleOpenBuildPlannerDir()}
                >
                  <FolderOpen size={11} />
                  {t("폴더 열기", "Open Folder", "フォルダを開く")}
                </button>
                <button
                  type="button"
                  className="hud-btn hud-btn-icon"
                  onClick={() => setBuildPlannerSaved(null)}
                  aria-label={t("안내 닫기", "Dismiss", "閉じる")}
                >
                  <X size={11} />
                </button>
              </div>
            </div>
            <div className="hud-bp-desc">
              <code>{buildPlannerSaved.filename}</code> —{" "}
              {t(
                "게임에서 패시브 트리(P)를 열고 좌상단 Build Planner 아이콘에서 이 빌드를 선택(또는 다시 선택)하면 노드가 바로 강조됩니다.",
                "Open the Passive Tree (P) in game and select (or re-select) this build from the top-left Build Planner icon.",
                "ゲーム内でパッシブツリー(P)を開き、左上の Build Planner アイコンからこのビルドを選択するとノードが強調表示されます。",
              )}
            </div>
            {buildPlannerSaved.warnings.length > 0 && (
              <ul className="hud-bp-warnings">
                {buildPlannerSaved.warnings.map((w, idx) => (
                  <li key={`${w.code}-${idx}`}>
                    <AlertTriangle size={11} />
                    <span>{w.message}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
        {buildPlannerError && (
          <div className="hud-admin-box" role="alert">
            <div className="hud-admin-head">
              <span className="hud-admin-title">
                <AlertTriangle size={13} />
                {buildPlannerError.toLowerCase().includes("passive_consent_required")
                  ? t(
                      "패시브·빌드 내보내기 권한 갱신이 필요합니다",
                      "Permission update required for passive export",
                      "パッシブ・ビルド出力権限の更新が必要です",
                    )
                  : t(
                      "Build Planner 저장 실패",
                      "Failed to save Build Planner file",
                      "Build Planner の保存に失敗しました",
                    )}
              </span>
              <div style={{ display: "flex", gap: 4 }}>
                {buildPlannerError.toLowerCase().includes("passive_consent_required") && (
                  <button
                    type="button"
                    className="hud-btn hud-btn-gold"
                    disabled={authInFlight}
                    onClick={() => void handleStartGoogleLogin()}
                  >
                    {t("다시 로그인(권한 갱신)", "Re-sign in", "再ログインして更新")}
                  </button>
                )}
                <button
                  type="button"
                  className="hud-btn hud-btn-icon"
                  onClick={() => setBuildPlannerError(null)}
                >
                  <X size={11} />
                </button>
              </div>
            </div>
            <div className="hud-admin-desc">
              {buildPlannerError.toLowerCase().includes("passive_consent_required")
                ? t(
                    "기존 기기 연결에는 패시브 내보내기 동의가 포함되지 않았습니다. 위 버튼으로 다시 로그인하면 바로 사용할 수 있습니다.",
                    "Your previous device pairing did not include passive export consent. Sign in again to enable it.",
                    "既存の端末連携にはパッシブ出力の同意が含まれていません。上のボタンから再ログインすると利用できます。",
                  )
                : buildPlannerError}
            </div>
          </div>
        )}
        {authInFlight && (
          <div className="hud-pair-box" role="status">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              <span style={{ fontSize: 11.5, fontWeight: 700, color: "var(--gold-bright)" }}>
                <Loader2 size={12} className="spin" style={{ verticalAlign: "-2px", marginRight: 5 }} />
                {t(
                  "브라우저에서 Google 계정을 선택해 주세요",
                  "Choose your Google account in your browser",
                  "ブラウザでGoogleアカウントを選択してください",
                )}
              </span>
              <button
                type="button"
                className="hud-btn"
                onClick={() => void handleCancelGoogleLogin()}
              >
                {t("취소", "Cancel", "キャンセル")}
              </button>
            </div>
            <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
              {t(
                "로그인이 완료되면 별도 코드 입력 없이 오버레이에 자동으로 연결됩니다.",
                "Once signed in, the overlay connects automatically without entering any code.",
                "ログインが完了すると、コード入力なしでオーバーレイに自動接続されます。",
              )}
            </div>
          </div>
        )}

        {authNotice && <div className="hud-notice">{authNotice}</div>}
        {conn.statusError && <div className="hud-notice">{conn.statusError}</div>}
        {(elevationRequired || conn.needsAdminForGame) && !conn.isElevated && (
          <div className="hud-admin-box" role="alert">
            <div className="hud-admin-head">
              <span className="hud-admin-title">
                <ShieldAlert size={13} />
                {t(
                  "관리자 권한 실행 필요 (카카오 PoE 호환)",
                  "Administrator privileges required",
                  "管理者権限での実行が必要です",
                )}
              </span>
              <button
                type="button"
                className="hud-btn hud-btn-gold"
                disabled={restartingAdmin}
                onClick={() => void handleRestartAsAdmin()}
              >
                {restartingAdmin && <Loader2 size={11} className="spin" />}
                {t("관리자 권한으로 다시 실행", "Restart as Admin", "管理者として再起動")}
              </button>
            </div>
            <div className="hud-admin-desc">
              {t(
                `Path of Exile이 관리자 권한으로 실행 중이라 Windows 보안 정책으로 ${conn.hotkey} 자동 복사가 차단되었습니다. 위 버튼을 눌러 한 번만 승인하면 ${conn.hotkey} 즉시 검색이 정상 작동합니다.`,
                `Path of Exile is running as Administrator, so Windows UIPI blocks ${conn.hotkey} auto-copy. Restart elevated once to enable instant ${conn.hotkey} price checks.`,
                `Path of Exile が管理者権限で実行中のため、Windows の UIPI により ${conn.hotkey} 自動コピーがブロックされています。上のボタンで管理者として再起動すると ${conn.hotkey} 即時検索が利用できます。`,
              )}
            </div>
          </div>
        )}
        {captureNotice && <div className="hud-notice">{captureNotice}</div>}

        {parsed && decision ? (
          activeView === "price" ? (
            <ItemDecisionCard
              game={effectiveGame}
              lang={cardLang}
              parsed={parsed}
              decision={decision}
              artUrl={artUrl}
              activeLeague={activeLeague}
              economy={economyState}
              slotComparison={slotState}
              slotLabel={slotLabel}
              hideSlotGrid
              onOpenTradeUrl={handleOpenTradeUrl}
              onLiveTradeSearch={handleLiveTradeSearch}
              onLoadCraftCandidates={handleLoadCraftCandidates}
              onCompareCraftCandidate={handleCompareCraftCandidate}
              onOpenCraftManager={canOpenCraft ? () => void handleOpenCraftManager() : undefined}
              craftManagerBusy={craftManagerBusy}
            />
          ) : (
            <div className="hud-compare-view">
              {!conn.paired ? (
                <div className="hud-empty">
                  <strong style={{ color: "var(--gold-bright)", fontSize: 13 }}>
                    {t(
                      "내 빌드와 비교하려면 로그인이 필요합니다",
                      "Sign in to compare with your build",
                      "ビルドと比較するにはログインが必要です",
                    )}
                  </strong>
                  <div style={{ fontSize: 11.5 }}>
                    {t(
                      "상단의 [Google로 로그인]을 누르면 저장된 빌드와 즉시 DPS·EHP·저항 변화를 계산합니다.",
                      "Sign in with Google above to calculate DPS, EHP, and resistance deltas against your saved build.",
                      "上部の「Googleでログイン」から接続すると、保存済みビルドとの DPS・EHP・耐性差分を即座に計算します。",
                    )}
                  </div>
                </div>
              ) : !conn.activeBuild ? (
                <div className="hud-empty">
                  <strong style={{ color: "var(--gold-bright)", fontSize: 13 }}>
                    {t(
                      "비교할 빌드를 선택해 주세요",
                      "Select a build to compare",
                      "比較するビルドを選択してください",
                    )}
                  </strong>
                  <div style={{ fontSize: 11.5 }}>
                    {t(
                      "상단 드롭다운에서 비교 기준 빌드를 선택하면 즉시 계산할 수 있습니다.",
                      "Choose a build from the top selector to run comparison.",
                      "上部のドロップダウンから対象ビルドを選ぶとすぐに比較できます。",
                    )}
                  </div>
                </div>
              ) : buildGameMismatch && conn.activeBuild && itemGame ? (
                <div className="hud-empty">
                  <strong style={{ color: "var(--gold-bright)", fontSize: 13 }}>
                    {t(
                      `복사한 아이템(${itemGame.toUpperCase()})과 선택된 빌드(${conn.activeBuild.game.toUpperCase()})의 게임이 다릅니다`,
                      `Copied item (${itemGame.toUpperCase()}) does not match the selected build (${conn.activeBuild.game.toUpperCase()})`,
                      `コピーしたアイテム（${itemGame.toUpperCase()}）と選択中のビルド（${conn.activeBuild.game.toUpperCase()}）のゲームが異なります`,
                    )}
                  </strong>
                  <div style={{ fontSize: 11.5 }}>
                    {t(
                      `시세 판단은 ${itemGame.toUpperCase()} 기준으로 정상 조회되었습니다. 내 빌드와 비교하려면 상단에서 ${itemGame.toUpperCase()} 빌드를 선택해 주세요.`,
                      `Price check ran against ${itemGame.toUpperCase()}. Switch to a ${itemGame.toUpperCase()} build above to compare against your character.`,
                      `相場チェックは ${itemGame.toUpperCase()} 基準で正常に実行されています。ビルドと比較するには上部で ${itemGame.toUpperCase()} ビルドを選択してください。`,
                    )}
                  </div>
                </div>
              ) : busyCompare ? (
                <div className="hud-empty">
                  <Loader2 size={18} className="spin" style={{ color: "var(--gold-bright)" }} />
                  <strong style={{ color: "var(--gold-bright)", fontSize: 13 }}>
                    {t(
                      "PoB 엔진으로 슬롯 교체 영향 계산 중…",
                      "Calculating slot impact with PoB…",
                      "PoBエンジンで装備変更の影響を計算中…",
                    )}
                  </strong>
                </div>
              ) : slotState?.data ? (
                <>
                  <div className="hud-compare-head">
                    <span className="hud-compare-sub">
                      {t("비교 기준 빌드:", "Target build:", "比較対象ビルド:")}{" "}
                      <strong>
                        [{conn.activeBuild.game.toUpperCase()}] {conn.activeBuild.name}
                      </strong>
                    </span>
                    <button
                      type="button"
                      className="hud-btn hud-btn-gold"
                      disabled={busyCompare}
                      onClick={() => void handleRunBuildCompare()}
                    >
                      <RefreshCw size={11} />
                      {t("다시 계산", "Recalculate", "再計算")}
                    </button>
                  </div>
                  <SlotImpactGrid
                    lang={cardLang}
                    entries={slotState.data.results}
                    activeSlot={activeSlotEntry?.slot ?? null}
                    onSelectSlot={(slot) =>
                      setSlotState((prev) => (prev ? { ...prev, activeSlot: slot } : prev))
                    }
                    slotLabel={slotLabel}
                  />
                  {activeSlotEntry?.ok &&
                    activeSlotEntry.before &&
                    activeSlotEntry.after &&
                    activeSlotEntry.delta && (
                      <div className="hud-stat-grid">
                        {COMPARE_STAT_CARDS.map((card) => {
                          const beforeVal = activeSlotEntry.before![card.key];
                          const afterVal = activeSlotEntry.after![card.key];
                          const deltaVal = activeSlotEntry.delta![card.key];
                          const pctVal = card.pct ? activeSlotEntry.delta![card.pct] : null;
                          const step = card.kind === "big" && Math.abs(deltaVal) < 100 ? 0.1 : 1;
                          const shown = Math.round(deltaVal / step) * step;
                          const tone = shown > 0 ? "is-pos" : shown < 0 ? "is-neg" : "is-zero";
                          const deltaText =
                            shown === 0
                              ? "0"
                              : `${shown > 0 ? "+" : "-"}${fmtStatValue(Math.abs(shown), card.kind)}`;
                          return (
                            <div key={card.key} className="hud-stat-card">
                              <span className="hud-stat-label">
                                {lang === "ko" ? card.ko : lang === "ja" ? card.ja : card.en}
                              </span>
                              <span className={`hud-stat-delta ${tone}`}>
                                {deltaText}
                                {typeof pctVal === "number" && Number.isFinite(pctVal) && shown !== 0 && (
                                  <small>
                                    {" "}
                                    ({pctVal >= 0 ? "+" : ""}
                                    {pctVal.toFixed(1)}%)
                                  </small>
                                )}
                              </span>
                              <span className="hud-stat-range">
                                {fmtStatValue(beforeVal, card.kind)} → {fmtStatValue(afterVal, card.kind)}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    )}
                </>
              ) : slotState?.blockedNormalization ? (
                <div className="hud-compare-error-box" role="alert">
                  <div className="hud-compare-error-head">
                    <strong>
                      <AlertTriangle size={13} />
                      {t(
                        "일부 옵션을 해석할 수 없어 빌드 비교가 차단되었습니다",
                        "Build comparison blocked by unrecognized lines",
                        "未対応の行があるためビルド比較がブロックされました",
                      )}
                    </strong>
                    <button
                      type="button"
                      className="hud-btn"
                      onClick={() => void handleRunBuildCompare()}
                    >
                      <RefreshCw size={11} />
                      {t("다시 시도", "Retry", "再試行")}
                    </button>
                  </div>
                  {slotState.error && <div className="hud-compare-error-msg">{slotState.error}</div>}
                  {(() => {
                    const problemLines = slotState.blockedNormalization.lines.filter(
                      (line) => line.status !== "ok",
                    );
                    if (problemLines.length > 0) {
                      return (
                        <ul className="hud-compare-unresolved-list">
                          {problemLines.slice(0, 6).map((line, idx) => (
                            <li key={idx}>
                              <code>{line.original}</code>
                              {line.reason && <span> — {line.reason}</span>}
                            </li>
                          ))}
                        </ul>
                      );
                    }
                    if (slotState.blockedNormalization.unresolvedLines.length > 0) {
                      return (
                        <ul className="hud-compare-unresolved-list">
                          {slotState.blockedNormalization.unresolvedLines.slice(0, 6).map((line, idx) => (
                            <li key={idx}>
                              <code>{line}</code>
                            </li>
                          ))}
                        </ul>
                      );
                    }
                    return null;
                  })()}
                </div>
              ) : slotState?.error ? (
                <div className="hud-compare-error-box" role="alert">
                  <div className="hud-compare-error-head">
                    <strong>
                      <AlertTriangle size={13} />
                      {t(
                        "빌드 비교를 완료할 수 없습니다",
                        "Build comparison failed",
                        "ビルド比較を完了できませんでした",
                      )}
                    </strong>
                    <button
                      type="button"
                      className="hud-btn hud-btn-gold"
                      onClick={() => void handleRunBuildCompare()}
                    >
                      <RefreshCw size={11} />
                      {t("다시 시도", "Retry", "再試行")}
                    </button>
                  </div>
                  <div className="hud-compare-error-msg">{slotState.error}</div>
                </div>
              ) : (
                <div className="hud-empty">
                  <strong style={{ color: "var(--gold-bright)", fontSize: 13 }}>
                    {t(
                      "내 빌드 장착 비교 준비됨",
                      "Ready to compare with your build",
                      "ビルド比較の準備完了",
                    )}
                  </strong>
                  <button
                    type="button"
                    className="hud-btn hud-btn-gold"
                    disabled={busyCompare}
                    onClick={() => void handleRunBuildCompare()}
                  >
                    {t("내 빌드와 비교 계산", "Run Build Comparison", "ビルド比較を実行")}
                  </button>
                </div>
              )}
            </div>
          )
        ) : (
          <div className="hud-empty">
            <strong style={{ color: "var(--gold-bright)", fontSize: 13 }}>
              {t(
                "인게임 아이템 시세 확인 대기 중",
                "Ready for price check",
                "インゲーム相場チェック待機中",
              )}
            </strong>
            <div>
              {t(
                "게임에서 아이템 위에 마우스를 올리고 ",
                "Hover an item in game and press ",
                "ゲーム内でアイテムにカーソルを合わせて ",
              )}
              <kbd>{conn.hotkey}</kbd>
            </div>
            <div style={{ fontSize: 11.5 }}>
              {t(
                `내부에서 자동으로 아이템을 복사·파싱해 시세와 가변 롤을 즉시 표시합니다. (${toggleAppHotkey} 로 POB AGENT 창 열기/닫기)`,
                `Automatically copies and parses the hovered item to show price & rolls. (${toggleAppHotkey} toggles POB AGENT)`,
                `アイテムを自動コピー・解析して相場と可変ロールを即座に表示します。（${toggleAppHotkey} で POB AGENT ウィンドウを開閉）`,
              )}
            </div>
          </div>
        )}
      </main>

      <footer className="hud-foot">
        <span>
          {t(
            `${conn.hotkey} 시세 · ${craftHotkey} 크래프팅 · ${passiveHudHotkey} 패시브 HUD · ${toggleAppHotkey} 창 토글 · Esc 숨기기`,
            `${conn.hotkey} price · ${craftHotkey} craft · ${passiveHudHotkey} passive HUD · ${toggleAppHotkey} app · Esc hide`,
            `${conn.hotkey} 相場 · ${craftHotkey} クラフト · ${passiveHudHotkey} パッシブHUD · ${toggleAppHotkey} ウィンドウ · Esc 非表示`,
          )}
        </span>
        <span>
          {conn.apiOrigin.replace(/^https?:\/\//, "")}
          {conn.appVersion ? ` · v${conn.appVersion}` : ""}
        </span>
      </footer>

      <OverlaySettingsModal
        open={settingsOpen}
        lang={lang}
        appVersion={conn.appVersion || "0.1.0"}
        apiOrigin={conn.apiOrigin}
        priceHotkey={conn.hotkey}
        toggleAppHotkey={toggleAppHotkey}
        passiveHudHotkey={passiveHudHotkey}
        craftHotkey={craftHotkey}
        priceHotkeyConflict={conn.hotkeyConflict}
        toggleAppHotkeyConflict={conn.toggleAppHotkeyConflict}
        passiveHudHotkeyConflict={conn.passiveHudHotkeyConflict}
        craftHotkeyConflict={conn.craftHotkeyConflict}
        isElevated={Boolean(conn.isElevated)}
        needsAdminForGame={Boolean(conn.needsAdminForGame)}
        restartingAdmin={restartingAdmin}
        runningGame={conn.runningGame}
        settings={appSettings}
        updateStatus={updateStatus}
        onClose={() => setSettingsOpen(false)}
        onSetHotkeyRecording={handleSetHotkeyRecording}
        onSavePriceHotkey={handleSavePriceHotkey}
        onSaveToggleAppHotkey={handleSaveToggleAppHotkey}
        onSavePassiveHudHotkey={handleSavePassiveHudHotkey}
        onSaveCraftHotkey={handleSaveCraftHotkey}
        onUpdateSettings={handleUpdateSettings}
        onOpenMainApp={handleOpenMainApp}
        onRestartAsAdmin={handleRestartAsAdmin}
        onOpenLogsDir={handleOpenLogsDir}
        onCopyDiagnostics={handleCopyDiagnostics}
        onCheckUpdate={handleCheckUpdate}
        onOpenUpdateModal={() => {
          setSettingsOpen(false);
          setUpdateModalOpen(true);
        }}
      />

      <OverlayUpdateModal
        open={updateModalOpen}
        lang={lang}
        status={updateStatus}
        onClose={() => {
          setUpdateModalOpen(false);
          // 시작 시 업데이트 안내 용도로만 열렸고 본문 아이템이 없으면 오버레이도 함께 숨긴다.
          if (openedForStartupUpdateRef.current && !rawTextRef.current && !updateBusyRef.current) {
            openedForStartupUpdateRef.current = false;
            void invoke("overlay_hide").catch(() => {});
          }
        }}
        onCheckUpdate={handleCheckUpdate}
        onInstallUpdate={handleInstallUpdate}
      />
    </div>
  );
};
