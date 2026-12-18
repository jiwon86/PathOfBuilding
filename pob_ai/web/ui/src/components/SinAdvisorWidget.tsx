// 현대식 씬(Sin) PoB 실측 코파일럿 패널 · 3단계 표시 모드(숨김/컴팩트/동행) · 단일 카드 미리보기 · 계산 근거·사용 주기 위젯

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  BookOpen,
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  Compass,
  Crown,
  Eye,
  EyeOff,
  ExternalLink,
  Gem,
  GitBranch,
  Layers,
  Loader2,
  Maximize2,
  Minimize2,
  MoreHorizontal,
  Move,
  RotateCcw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Sparkles,
  Undo2,
  X,
} from "lucide-react";
import { ApiError, api, formatApiError } from "../api";
import sinPortraitSmUrl from "../assets/sprites/sin/portrait-sm.webp";
import { useGameI18n } from "../gameI18n";
import { useGuideDrawerWidth } from "../guides/drawerResize";
import { useI18n } from "../i18n";
import { PoeKeywordText, usePoeKeywords } from "./PoeKeywords";
import type { WorkspaceTabId } from "../sessionStorage";
import type {
  BuildState,
  SinApplyPayload,
  SinAskResponse,
  SinCadenceData,
  SinCommandSpec,
  SinCoverageData,
  SinMood,
  SinPresenceMode,
  SinRecommendation,
  SinTreeOverlay,
  TreeLayout,
  TreeLayoutNode,
} from "../types";

type SinFocus = "auto" | "dps" | "ehp" | "sustain";

interface ChatMessage {
  id: string;
  role: "user" | "sin";
  text: string;
  prompt?: string;
  source?: "user" | "chip" | "slash";
  mood?: SinMood;
  intent?: string;
  // 서버가 측정 당시 반환한 history.revision (없으면 로컬 변경 카운터 사용)
  measuredRevision?: number | null;
  measuredLocalRev?: number;
  referenceCardId?: string | null;
  ambiguousCandidates?: Array<{ label: string; prompt: string }>;
  recommendations?: SinRecommendation[];
  followups?: string[];
  error?: boolean;
}

interface AppliedRecord {
  afterRevision: number | null;
  autoApplied?: boolean;
}

interface Props {
  state: BuildState;
  treeLayout: TreeLayout | null;
  activeTab: WorkspaceTabId;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  presence: SinPresenceMode;
  onPresenceChange: (mode: SinPresenceMode) => void;
  /** DB·가이드·다른 우측 드로어가 열려 있을 때 unmount하지 않고 시각적으로만 숨긴다 */
  dockSuppressed: boolean;
  busy: boolean;
  isSharedSession?: boolean;
  onApplyRecommendation: (
    payload: SinApplyPayload,
    expectedRevision?: number,
  ) => Promise<BuildState | null>;
  onUndo?: () => Promise<void>;
  onBeforeAsk?: () => Promise<boolean>;
  onFocusTreeNodes: (nodeIds: number[]) => void;
  onUpdateSinOverlay?: (overlay: SinTreeOverlay | null) => void;
}

const SIN_POS_STORAGE_KEY = "pob_sin_anchor_v2";

// 대형 동행 스프라이트(624~813 KB x 4)는 사용자가 '동행' 모드를 켰을 때만 지연 로드한다.
let companionSpritePromise: Promise<Record<SinMood, string>> | null = null;
function loadCompanionSprites(): Promise<Record<SinMood, string>> {
  if (!companionSpritePromise) {
    companionSpritePromise = Promise.all([
      import("../assets/sprites/sin/idle.webp"),
      import("../assets/sprites/sin/thinking.webp"),
      import("../assets/sprites/sin/recommend.webp"),
      import("../assets/sprites/sin/warning.webp"),
    ]).then(
      ([idle, thinking, recommend, warning]) => ({
        idle: idle.default,
        thinking: thinking.default,
        recommend: recommend.default,
        warning: warning.default,
      }),
      (err: unknown) => {
        // 실패한 Promise를 붙잡아 두면 다시 켜도 영영 받지 못하므로 다음 요청에서 새로 받게 비운다.
        companionSpritePromise = null;
        throw err;
      },
    );
  }
  return companionSpritePromise;
}

// /api/sin/commands 응답을 game:lang 단위로 세션 내 캐시한다 (서버 단일 원본 유지).
const commandsCache = new Map<string, SinCommandSpec[]>();

interface SinAnchorPos {
  cx: number;
  bottomY: number;
}

function clampSinAnchor(pos: SinAnchorPos, figW: number, figH: number): SinAnchorPos {
  if (typeof window === "undefined") return pos;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const halfCore = Math.max(52, figW * 0.36);
  const minCx = halfCore + 10;
  const maxCx = Math.max(minCx, vw - halfCore - 10);
  const minBottomY = Math.min(vh - 10, figH + 56);
  const maxBottomY = Math.max(minBottomY, vh - 10);
  return {
    cx: Math.round(Math.max(minCx, Math.min(maxCx, pos.cx))),
    bottomY: Math.round(Math.max(minBottomY, Math.min(maxBottomY, pos.bottomY))),
  };
}

function loadSavedSinAnchor(): SinAnchorPos | null {
  try {
    const raw = window.localStorage.getItem(SIN_POS_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SinAnchorPos>;
    if (
      typeof parsed.cx === "number" &&
      Number.isFinite(parsed.cx) &&
      typeof parsed.bottomY === "number" &&
      Number.isFinite(parsed.bottomY)
    ) {
      return { cx: parsed.cx, bottomY: parsed.bottomY };
    }
  } catch {
    // 저장소 접근 불가 시 기본 위치 사용
  }
  return null;
}

function fmtNum(val: unknown): string {
  const n = Number(val ?? 0);
  if (!Number.isFinite(n) || n === 0) return "0";
  if (Math.abs(n) >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (Math.abs(n) >= 10_000) return `${(n / 1_000).toFixed(1)}K`;
  if (Math.abs(n) >= 1_000) return Math.round(n).toLocaleString();
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}

function fmtSec(val?: number | null): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return "-";
  return `${val.toFixed(2).replace(/\.?0+$/, "")}s`;
}

function fmtDelta(val?: number | null): string | null {
  if (val === null || val === undefined || !Number.isFinite(val)) return null;
  if (Math.abs(val) < 0.05) return null;
  return `${val > 0 ? "+" : ""}${val.toFixed(1)}%`;
}

function cardIdFor(msgId: string, idx: number, rec: SinRecommendation): string {
  return rec.id || `${msgId}:${idx}:${rec.kind}:${rec.nodeId ?? rec.title}`;
}

/** 이미 서버에서 받은 cadenceData 수치로 슬라이더 이동 시 엔진 재호출 없이 즉시 재계산한다. */
function previewCadenceAt(base: SinCadenceData, requestedSec: number): SinCadenceData {
  const cooldown = Math.max(0, base.cooldownSec || 0);
  const effective = Math.max(requestedSec, cooldown);
  const resources: SinCadenceData["resources"] = {};
  for (const [pool, info] of Object.entries(base.resources || {})) {
    const avg =
      info.costPerUse > 0 && effective > 0
        ? info.costPerUse / effective
        : (info.pobPerSecond ?? null);
    resources[pool] = {
      ...info,
      averagePerSecond: avg,
    };
  }
  let ignite = base.ignite;
  if (ignite && !ignite.unmodelled && typeof ignite.durationSec === "number" && effective > 0) {
    const maxUptime = Math.min(1, ignite.durationSec / effective);
    const gapSec = Math.max(0, effective - ignite.durationSec);
    const active = ignite.pobActiveStacks ?? 1;
    const intervalDPS =
      typeof ignite.pobDPS === "number" && active > 0
        ? ignite.pobDPS * Math.min(1, maxUptime / active)
        : ignite.intervalDPS;
    ignite = {
      ...ignite,
      maxUptime,
      gapSec,
      intervalDPS,
    };
  }
  let singleDot = base.singleDot;
  if (singleDot && singleDot.durationSec > 0 && effective > 0) {
    let dotInterval = effective;
    const pct = singleDot.pobDurationUptimePct;
    if (typeof pct === "number" && pct > 0 && pct < 100) {
      dotInterval = Math.max(dotInterval, (singleDot.durationSec * 100) / pct);
    }
    const maxUptime = Math.min(1, singleDot.durationSec / dotInterval);
    singleDot = {
      ...singleDot,
      applicationIntervalSec: dotInterval,
      maxUptime,
      gapSec: Math.max(0, dotInterval - singleDot.durationSec),
      intervalDPS: singleDot.pobDPS * maxUptime,
    };
  }
  return {
    ...base,
    requestedIntervalSec: requestedSec,
    effectiveIntervalSec: effective,
    costBasis: "perUse",
    resources,
    ignite,
    singleDot,
  };
}

/** 실전 사용 주기 카드 내부 인터랙티브 슬라이더 (드래그 중 엔진 호출 0) */
const SinCadenceBlock: React.FC<{
  data: SinCadenceData;
  isKo: boolean;
}> = ({ data, isKo }) => {
  const initialSec = useMemo(() => {
    const base = data.requestedIntervalSec ?? data.effectiveIntervalSec ?? data.cooldownSec;
    if (base && base > 0) return Math.min(15, Math.max(0.5, Math.round(base * 2) / 2));
    return 4;
  }, [data.cooldownSec, data.effectiveIntervalSec, data.requestedIntervalSec]);

  const [sliderSec, setSliderSec] = useState<number>(initialSec);
  const [committedSec, setCommittedSec] = useState<number | null>(data.requestedIntervalSec);

  useEffect(() => {
    setSliderSec(initialSec);
    setCommittedSec(data.requestedIntervalSec);
  }, [initialSec, data.requestedIntervalSec]);

  const activeData = useMemo(
    () => (committedSec === null && data.requestedIntervalSec === null && sliderSec === initialSec
      ? data
      : previewCadenceAt(data, sliderSec)),
    [committedSec, data, initialSec, sliderSec],
  );

  const resourceEntries = Object.entries(activeData.resources || {});
  const clampedByCooldown =
    activeData.cooldownSec > 0 &&
    activeData.requestedIntervalSec !== null &&
    activeData.cooldownSec > activeData.requestedIntervalSec + 1e-6;

  return (
    <div className="sin-cadence-box">
      <div className="sin-cadence-slider-row">
        <div className="sin-cadence-slider-head">
          <span className="sin-cadence-label">
            <Clock size={11} />
            {isKo ? "실전 시전 주기" : "Cast Interval"}
          </span>
          <strong className="sin-tabular">
            {fmtSec(sliderSec)}
            {clampedByCooldown && (
              <span className="sin-cadence-floor">
                {" → "}
                {isKo
                  ? `쿨다운 하한 ${fmtSec(activeData.effectiveIntervalSec)}`
                  : `CD floor ${fmtSec(activeData.effectiveIntervalSec)}`}
              </span>
            )}
          </strong>
        </div>
        <input
          type="range"
          className="sin-cadence-range"
          min={0.5}
          max={15}
          step={0.5}
          value={sliderSec}
          aria-label={isKo ? "실전 사용 주기(초)" : "Practical cast interval in seconds"}
          onChange={(e) => setSliderSec(Number(e.target.value))}
          onPointerUp={() => setCommittedSec(sliderSec)}
          onKeyUp={() => setCommittedSec(sliderSec)}
        />
        <div className="sin-cadence-presets">
          {[1, 2, 4, 8].map((sec) => (
            <button
              key={sec}
              type="button"
              className={`sin-cadence-preset ${Math.abs(sliderSec - sec) < 0.01 ? "active" : ""}`}
              onClick={() => {
                setSliderSec(sec);
                setCommittedSec(sec);
              }}
            >
              {sec}s
            </button>
          ))}
        </div>
      </div>

      {activeData.ignite && (
        <div className="sin-cadence-uptime-card">
          {activeData.ignite.unmodelled ? (
            <span className="sin-cadence-note">{activeData.ignite.unmodelled}</span>
          ) : (
            <>
              <div className="sin-cadence-uptime-top">
                <span>{isKo ? "단일 점화 최대 유지율" : "Single Ignite Max Uptime"}</span>
                <strong className="sin-tabular gold">
                  {((activeData.ignite.maxUptime ?? 0) * 100).toFixed(1)}%
                </strong>
              </div>
              <div className="sin-cadence-bar" aria-hidden="true">
                <div
                  className="sin-cadence-bar-fill"
                  style={{ width: `${Math.min(100, (activeData.ignite.maxUptime ?? 0) * 100)}%` }}
                />
              </div>
              <div className="sin-cadence-metrics-grid sin-tabular">
                <span>
                  {isKo ? "지속" : "Dur"} {fmtSec(activeData.ignite.durationSec)}
                </span>
                <span>
                  {isKo ? "공백" : "Gap"} {fmtSec(activeData.ignite.gapSec)}
                </span>
                {typeof activeData.ignite.pobDPS === "number" && (
                  <span>
                    PoB {fmtNum(activeData.ignite.pobDPS)} →{" "}
                    <strong>{fmtNum(activeData.ignite.intervalDPS)}</strong>
                  </span>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {activeData.singleDot && (
        <div className="sin-cadence-uptime-card">
          <div className="sin-cadence-uptime-top">
            <span>{isKo ? "단일 지속 피해 최대 유지율" : "Single DoT Max Uptime"}</span>
            <strong className="sin-tabular gold">
              {(activeData.singleDot.maxUptime * 100).toFixed(1)}%
            </strong>
          </div>
          <div className="sin-cadence-bar" aria-hidden="true">
            <div
              className="sin-cadence-bar-fill"
              style={{ width: `${Math.min(100, activeData.singleDot.maxUptime * 100)}%` }}
            />
          </div>
          <div className="sin-cadence-metrics-grid sin-tabular">
            <span>
              {isKo ? "지속" : "Dur"} {fmtSec(activeData.singleDot.durationSec)}
            </span>
            <span>
              {isKo ? "공백" : "Gap"} {fmtSec(activeData.singleDot.gapSec)}
            </span>
            <span>
              PoB {fmtNum(activeData.singleDot.pobDPS)} →{" "}
              <strong>{fmtNum(activeData.singleDot.intervalDPS)}</strong>
            </span>
          </div>
        </div>
      )}

      {resourceEntries.length > 0 && (
        <div className="sin-cadence-resources">
          {resourceEntries.map(([pool, info]) => (
            <div key={pool} className="sin-cadence-res-row sin-tabular">
              <span className="sin-cadence-res-name">{pool}</span>
              <span>
                {isKo ? "1회" : "1x"} {fmtNum(info.costPerUse)}
                {info.canPayOnce === false && (
                  <em className="sin-cadence-warn">{isKo ? " (부족)" : " (short)"}</em>
                )}
              </span>
              <span>
                {isKo ? "평균" : "Avg"} <strong>{fmtNum(info.averagePerSecond)}/s</strong>
              </span>
              {typeof info.pobPerSecond === "number" && (
                <span className="sin-cadence-pob">
                  PoB {fmtNum(info.pobPerSecond)}/s
                </span>
              )}
            </div>
          ))}
        </div>
      )}

      <div className="sin-cadence-scope">
        {isKo
          ? "주력 스킬 1회 시전 기준 · 다른 스킬 소모 제외 · PoB 원본 DPS 미변경"
          : activeData.scope}
      </div>
    </div>
  );
};

/** PoE 2 스킬별 계산 근거·전투 설정 가정·미모델링 출처 카드 블록 */
const SinCoverageBlock: React.FC<{
  data: SinCoverageData;
  isKo: boolean;
}> = ({ data, isKo }) => {
  const rawAssumptions = Object.entries(data.assumedByConfig || {});
  const questCount = rawAssumptions.filter(([k]) => k.startsWith("quest")).length;
  const combatAssumptions = rawAssumptions.filter(([k]) => !k.startsWith("quest"));
  return (
    <div className="sin-coverage-box">
      {data.computed.length > 0 && (
        <div className="sin-coverage-section">
          <div className="sin-coverage-heading">
            {isKo ? "직접 계산된 수치" : "Measured Outputs"}
          </div>
          <div className="sin-coverage-metrics sin-tabular">
            {data.computed.slice(0, 6).map((m) => (
              <div key={m.metric} className="sin-coverage-metric-pill">
                <span className="k">{m.metric}</span>
                <strong className="v">{fmtNum(m.value)}</strong>
                <span className="u">{m.unit}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {(combatAssumptions.length > 0 || questCount > 0) && (
        <div className="sin-coverage-section">
          <div className="sin-coverage-heading">
            {isKo ? "전투 설정 가정" : "Config Assumptions"}
          </div>
          <div className="sin-coverage-chips">
            {combatAssumptions.slice(0, 8).map(([k, v]) => (
              <span key={k} className="sin-coverage-chip">
                {k}: {String(v)}
              </span>
            ))}
            {questCount > 0 && (
              <span className="sin-coverage-chip">
                {isKo
                  ? `퀘스트 보상 ${questCount}건 활성화`
                  : `${questCount} quest boon(s) active`}
              </span>
            )}
          </div>
        </div>
      )}

      {data.unmodelled.length > 0 && (
        <div className="sin-coverage-section">
          <div className="sin-coverage-heading is-warn">
            {isKo
              ? `미반영 · 계산 한계 (${data.unmodelledCount ?? data.unmodelled.length}건)`
              : `Unmodelled / Limits (${data.unmodelledCount ?? data.unmodelled.length})`}
          </div>
          <ul className="sin-coverage-gaps">
            {data.unmodelled.slice(0, 5).map((g, i) => (
              <li key={`${g.source}-${i}`}>
                <span className="sin-gap-source">{g.source}</span>
                <span className="sin-gap-text">{g.mechanic}</span>
                {g.affectedMetrics.length > 0 && (
                  <span className="sin-gap-metrics">{g.affectedMetrics.join(", ")}</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
};

export const SinAdvisorWidget: React.FC<Props> = ({
  state,
  treeLayout,
  activeTab,
  open,
  onOpenChange,
  presence,
  onPresenceChange,
  dockSuppressed,
  busy,
  isSharedSession = false,
  onApplyRecommendation,
  onUndo,
  onBeforeAsk,
  onFocusTreeNodes,
  onUpdateSinOverlay,
}) => {
  const { isKo, lang, t } = useI18n();
  const { translateClass, translateGem, translateNode } = useGameI18n();
  const { openKeyword } = usePoeKeywords();

  const [menuOpen, setMenuOpen] = useState(false);
  const [customPos, setCustomPos] = useState<SinAnchorPos | null>(() => loadSavedSinAnchor());
  const [isDragging, setIsDragging] = useState(false);
  const [companionSprites, setCompanionSprites] = useState<Record<SinMood, string> | null>(null);
  const [viewport, setViewport] = useState(() => ({
    w: typeof window !== "undefined" ? window.innerWidth : 1440,
    h: typeof window !== "undefined" ? window.innerHeight : 900,
  }));
  const [focus, setFocus] = useState<SinFocus>("auto");
  const [input, setInput] = useState("");
  const [slashIndex, setSlashIndex] = useState(0);
  const [commands, setCommands] = useState<SinCommandSpec[]>(
    () => commandsCache.get(`${state.game}:${lang}`) ?? [],
  );
  const [commandsStatus, setCommandsStatus] = useState<"idle" | "loading" | "ready" | "error">(
    () => (commandsCache.has(`${state.game}:${lang}`) ? "ready" : "idle"),
  );
  const [commandsReloadSeq, setCommandsReloadSeq] = useState(0);
  const [asking, setAsking] = useState(false);
  const [mood, setMood] = useState<SinMood>("idle");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [applyingKey, setApplyingKey] = useState<string | null>(null);
  const [appliedMap, setAppliedMap] = useState<Record<string, AppliedRecord>>({});
  // 자유 입력 응답의 autoApply 제안을 즉시 적용하지 않고 1클릭 사용자 확인을 거친다.
  const [pendingAutoApply, setPendingAutoApply] = useState<{
    msgId: string;
    cardKey: string;
    title: string;
    payload: SinApplyPayload;
    measuredRevision: number | null;
  } | null>(null);
  const [undoingKey, setUndoingKey] = useState<string | null>(null);
  const [expandedEvidence, setExpandedEvidence] = useState<Record<string, boolean>>({});
  const [highlightedCardId, setHighlightedCardId] = useState<string | null>(null);
  // 단일 카드 트리 미리보기: pinnedCardKey가 있으면 고정, 아니면 hoveredCardKey 1개만 표시
  const [pinnedPreviewKey, setPinnedPreviewKey] = useState<string | null>(null);
  const [hoveredPreviewKey, setHoveredPreviewKey] = useState<string | null>(null);
  const [localBuildRev, setLocalBuildRev] = useState(0);

  // 가이드 드로어와 동일한 우측 오버레이 너비 조절·넓게 보기 훅
  const {
    width: drawerWidth,
    dragging: drawerDragging,
    isWide: drawerWide,
    toggleWide,
    resetWidth,
    handleResizePointerDown,
  } = useGuideDrawerWidth({
    storageKey: "pob_sin_drawer_width_v1",
    defaultWidth: 420,
    wideWidth: 720,
    minWidth: 320,
    wideThreshold: 580,
  });

  const panelElRef = useRef<HTMLElement>(null);
  const threadRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const cardElMapRef = useRef<Map<string, HTMLElement>>(new Map());
  const activeAskAbortRef = useRef<AbortController | null>(null);
  const dragRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    origCx: number;
    origBottomY: number;
    moved: boolean;
  } | null>(null);
  const suppressClickRef = useRef(false);

  const mountedRef = useRef(true);
  const sessionIdRef = useRef(state.sessionId);
  const busyRef = useRef(busy);
  const localRevRef = useRef(0);
  const lastStateRef = useRef(state);
  if (lastStateRef.current !== state) {
    lastStateRef.current = state;
    localRevRef.current += 1;
  }
  sessionIdRef.current = state.sessionId;
  busyRef.current = busy;

  const currentServerRev = state.history?.revision ?? null;

  useEffect(() => {
    setLocalBuildRev(localRevRef.current);
  }, [state]);

  useEffect(() => {
    mountedRef.current = true;
    const onResize = () => {
      setViewport({ w: window.innerWidth, h: window.innerHeight });
    };
    window.addEventListener("resize", onResize);
    return () => {
      mountedRef.current = false;
      activeAskAbortRef.current?.abort();
      window.removeEventListener("resize", onResize);
    };
  }, []);

  // 동행 모드 선택 시에만 대형 스프라이트(624~813KB) 지연 로드
  useEffect(() => {
    if (presence !== "companion" || companionSprites) return;
    let active = true;
    loadCompanionSprites().then(
      (loaded) => {
        if (active) setCompanionSprites(loaded);
      },
      () => {
        // 받지 못하면 작은 초상화(sinPortraitSmUrl)로 동행한다. 동행 모드를 다시 켜면 새로 받는다.
      },
    );
    return () => {
      active = false;
    };
  }, [presence, companionSprites]);

  // 명령 카탈로그: 서버 단일 원본(/api/sin/commands)을 game:lang 단위로 1회 로드 (세션/엔진 불필요)
  useEffect(() => {
    const cacheKey = `${state.game}:${lang}`;
    const cached = commandsCache.get(cacheKey);
    if (cached) {
      setCommands(cached);
      setCommandsStatus("ready");
      return;
    }
    setCommands([]);
    if (!open) {
      setCommandsStatus("idle");
      return;
    }
    setCommandsStatus("loading");
    const ctrl = new AbortController();
    void api
      .getSinCommands(state.game, lang, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        const list = Array.isArray(res.commands) ? res.commands : [];
        commandsCache.set(cacheKey, list);
        setCommands(list);
        setCommandsStatus("ready");
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (!ctrl.signal.aborted) {
          setCommandsStatus("error");
        }
      });
    return () => ctrl.abort();
  }, [state.game, lang, open, commandsReloadSeq]);

  // 메뉴 외부 클릭 시 닫기
  useEffect(() => {
    if (!menuOpen) return;
    const onDocDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocDown);
    return () => document.removeEventListener("mousedown", onDocDown);
  }, [menuOpen]);

  const errorCount = useMemo(
    () => state.validation.findings.filter((f) => f.weight === "error").length,
    [state.validation.findings],
  );
  const cautionCount = useMemo(
    () => state.validation.findings.filter((f) => f.weight === "caution").length,
    [state.validation.findings],
  );

  // BuildState만으로 0ms 즉시 계산되는 빌드 펄스 요약 (엔진 호출 0)
  const buildPulse = useMemo(() => {
    const st = state.stats ?? {};
    const hasFull = Number(st.FullDPS ?? 0) > 0;
    const dps = hasFull ? st.FullDPS : st.CombinedDPS;
    const dpsLabel = hasFull ? "Full DPS" : "DPS";
    const ehp = st.TotalEHP;
    const pts = state.tree.points;
    const freePts = Math.max(0, (pts.available ?? 0) - (pts.used ?? 0));
    const minEleRes = Math.min(
      Number(st.FireResist ?? 75),
      Number(st.ColdResist ?? 75),
      Number(st.LightningResist ?? 75),
    );
    const lowRes = Number.isFinite(minEleRes) && minEleRes < 75;
    return { dps, dpsLabel, ehp, freePts, lowRes };
  }, [state.stats, state.tree.points]);

  const nodeLookups = useMemo(() => {
    const byId = new Map<number, TreeLayoutNode>();
    const byLowerName = new Map<string, TreeLayoutNode>();
    if (treeLayout) {
      for (const n of treeLayout.nodes) {
        byId.set(n.id, n);
        if (n.name && !byLowerName.has(n.name.toLowerCase())) {
          byLowerName.set(n.name.toLowerCase(), n);
        }
      }
    }
    return { byId, byLowerName };
  }, [treeLayout]);

  // 현재 탭(activeTab)에 맞는 빠른 실행 칩 3개 (단일 카탈로그 기반, 클릭 시에만 분석 실행)
  const tabQuickChips = useMemo(() => {
    const matched = commands.filter((c) => c.tabs?.includes(activeTab));
    const ordered = matched.length >= 2 ? matched : commands;
    return ordered.slice(0, 3);
  }, [commands, activeTab]);

  // 슬래시(/) 자동완성 후보 필터
  const slashMatches = useMemo(() => {
    if (!input.startsWith("/")) return [];
    const token = input.slice(1).split(/\s+/)[0].toLowerCase();
    // 인자를 입력 중인 경우(공백 포함) 자동완성 목록을 닫아 입력을 방해하지 않음
    if (input.includes(" ")) return [];
    return commands.filter(
      (c) =>
        c.slash.toLowerCase().includes(token) ||
        c.intent.toLowerCase().includes(token) ||
        c.label.toLowerCase().includes(token),
    );
  }, [commands, input]);

  useEffect(() => {
    setSlashIndex(0);
  }, [slashMatches.length, input]);

  const buildWelcomeMessage = useCallback((): ChatMessage => {
    const text = isKo
      ? errorCount > 0
        ? `빌드에서 오류 ${errorCount}건이 감지되었습니다. 아래 항목을 눌러 실측 근거를 확인하거나 '/'로 명령을 고르세요.`
        : `현재 빌드의 근거를 실측해 보여드립니다. 아래 탭별 빠른 질문이나 '/' 명령으로 원하는 분석만 실행하세요.`
      : errorCount > 0
        ? `${errorCount} build error(s) detected. Pick an action below or type '/' to inspect measured evidence.`
        : `Ready to measure your build on demand. Pick a quick action below or type '/' to run a targeted check.`;

    return {
      id: `welcome-${state.sessionId}`,
      role: "sin",
      text,
      mood: errorCount > 0 ? "warning" : "idle",
      measuredRevision: state.history?.revision ?? null,
      measuredLocalRev: localRevRef.current,
    };
  }, [errorCount, isKo, state.history?.revision, state.sessionId]);

  // 세션(빌드)이 바뀔 때만 대화 초기화 (가이드 드로어 개폐로 초기화되지 않음!)
  useEffect(() => {
    activeAskAbortRef.current?.abort();
    setAsking(false);
    setMessages([buildWelcomeMessage()]);
    setMood(errorCount > 0 ? "warning" : "idle");
    setAppliedMap({});
    setPendingAutoApply(null);
    setExpandedEvidence({});
    setPinnedPreviewKey(null);
    setHoveredPreviewKey(null);
    setHighlightedCardId(null);
    setInput("");
    onUpdateSinOverlay?.(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.sessionId]);

  // 숨김 모드로 전환 시 트리 미리보기 오버레이 즉시 해제
  useEffect(() => {
    if (presence === "hidden" && !open) {
      setPinnedPreviewKey(null);
      setHoveredPreviewKey(null);
      onUpdateSinOverlay?.(null);
    }
  }, [presence, open, onUpdateSinOverlay]);

  // 모든 메시지의 카드 ID -> 추천 객체 맵 (단일 카드 미리보기 & 참조 카드 점프용)
  const cardByKey = useMemo(() => {
    const map = new Map<string, SinRecommendation>();
    for (const msg of messages) {
      if (!msg.recommendations) continue;
      msg.recommendations.forEach((rec, idx) => {
        map.set(cardIdFor(msg.id, idx, rec), rec);
      });
    }
    return map;
  }, [messages]);

  // 단일 카드 미리보기만 PassiveTreeCanvas에 전달 (추가 Lua 호출 0)
  const activePreviewKey = hoveredPreviewKey ?? pinnedPreviewKey;
  useEffect(() => {
    if (!onUpdateSinOverlay) return;
    if (!activePreviewKey) {
      onUpdateSinOverlay(null);
      return;
    }
    const rec = cardByKey.get(activePreviewKey);
    if (!rec || rec.kind !== "node") {
      onUpdateSinOverlay(null);
      return;
    }
    const allIds: number[] = [];
    if (rec.nodeId) allIds.push(rec.nodeId);
    for (const pid of rec.pathIds ?? []) {
      if (!allIds.includes(pid)) allIds.push(pid);
    }
    if (allIds.length === 0) {
      onUpdateSinOverlay(null);
      return;
    }
    const isRefund = rec.applyPayload?.type === "deallocate_node";
    onUpdateSinOverlay({
      addIds: isRefund ? [] : allIds,
      refundIds: isRefund ? allIds : [],
      rankedTargetIds: rec.nodeId ? [rec.nodeId] : [],
      visible: true,
    });
  }, [activePreviewKey, cardByKey, onUpdateSinOverlay]);

  // 새 메시지 도착 시 하단 스크롤
  useEffect(() => {
    if (!open || dockSuppressed) return;
    const el = threadRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, asking, open, dockSuppressed]);

  const isMobile = viewport.w <= 860;

  // 가이드 드로어와 동일하게 우측 오버레이 개방 시 워크스페이스 HUD 오프셋만 동기화 (PoB 크기는 고정)
  useEffect(() => {
    const parent = panelElRef.current?.parentElement;
    if (!parent) return;
    const activeDesktopDrawer = open && !dockSuppressed && !isMobile;
    if (activeDesktopDrawer) {
      parent.dataset.drawerOffsetOwner = "sin";
      parent.style.setProperty("--guide-drawer-offset", `${drawerWidth}px`);
    } else if (!parent.dataset.drawerOffsetOwner || parent.dataset.drawerOffsetOwner === "sin") {
      parent.style.removeProperty("--guide-drawer-offset");
      delete parent.dataset.drawerOffsetOwner;
    }
    return () => {
      if (!parent.dataset.drawerOffsetOwner || parent.dataset.drawerOffsetOwner === "sin") {
        parent.style.removeProperty("--guide-drawer-offset");
        delete parent.dataset.drawerOffsetOwner;
      }
    };
  }, [open, dockSuppressed, isMobile, drawerWidth]);

  // 데스크톱 열림 시에만 입력창 포커스 (모바일은 키보드 자동 호출 금지!)
  useEffect(() => {
    if (open && !dockSuppressed && !isMobile) {
      const id = window.setTimeout(() => inputRef.current?.focus(), 60);
      return () => window.clearTimeout(id);
    }
  }, [open, dockSuppressed, isMobile]);

  // Esc 키로 패널 닫기
  useEffect(() => {
    if (!open || dockSuppressed) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (menuOpen) {
          setMenuOpen(false);
        } else {
          onOpenChange(false);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, dockSuppressed, menuOpen, onOpenChange]);

  const displayedMood: SinMood = asking
    ? "thinking"
    : !open && errorCount > 0
      ? "warning"
      : mood;

  // 직전 응답의 유효 카드(최대 12개)를 서버 참조 해석("2번은 왜?")용으로 추출
  const collectPreviousCards = useCallback(() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const m = messages[i];
      if (m.role === "sin" && m.recommendations && m.recommendations.length > 0) {
        return m.recommendations.slice(0, 12).map((rec, idx) => ({
          id: cardIdFor(m.id, idx, rec),
          kind: rec.kind,
          title: rec.title,
        }));
      }
    }
    return [];
  }, [messages]);

  const focusReferencedCard = useCallback((cardId: string) => {
    setExpandedEvidence((prev) => ({ ...prev, [cardId]: true }));
    setHighlightedCardId(cardId);
    const el = cardElMapRef.current.get(cardId);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
    window.setTimeout(() => {
      setHighlightedCardId((cur) => (cur === cardId ? null : cur));
    }, 2400);
  }, []);

  const handleAsk = async (
    promptText: string,
    opts?: { source?: "user" | "chip" | "slash"; intervalSec?: number },
  ) => {
    const clean = promptText.trim();
    if (!clean || asking) return;
    if (!open) onOpenChange(true);

    const reqSessionId = state.sessionId;
    const reqLocalRev = localRevRef.current;
    const source = opts?.source ?? (clean.startsWith("/") ? "slash" : "user");
    const previousCards = collectPreviousCards();

    const userMsg: ChatMessage = {
      id: `u-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      role: "user",
      text: clean,
      source,
    };
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setAsking(true);
    setMood("thinking");
    setPendingAutoApply(null);
    setPinnedPreviewKey(null);
    setHoveredPreviewKey(null);

    activeAskAbortRef.current?.abort();
    const ctrl = new AbortController();
    activeAskAbortRef.current = ctrl;

    try {
      if (onBeforeAsk) {
        const synced = await onBeforeAsk();
        if (!synced || !mountedRef.current || sessionIdRef.current !== reqSessionId) {
          setAsking(false);
          setMood(errorCount > 0 ? "warning" : "idle");
          return;
        }
      }
      const res: SinAskResponse = await api.askSin(
        reqSessionId,
        {
          prompt: clean,
          lang,
          focus,
          source,
          ...(opts?.intervalSec !== undefined ? { intervalSec: opts.intervalSec } : {}),
          ...(previousCards.length > 0 ? { previousCards } : {}),
        },
        ctrl.signal,
      );
      if (!mountedRef.current || sessionIdRef.current !== reqSessionId) return;

      const nextMood: SinMood =
        res.mood === "recommend" || res.mood === "warning" || res.mood === "thinking"
          ? res.mood
          : "idle";
      const sinMsgId = `s-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
      const recs = res.recommendations ?? [];
      const measuredRevision =
        typeof res.measuredRevision === "number"
          ? res.measuredRevision
          : (state.history?.revision ?? null);

      setMood(nextMood);
      setMessages((prev) => [
        ...prev,
        {
          id: sinMsgId,
          role: "sin",
          text: res.reply,
          prompt: clean,
          source,
          mood: nextMood,
          intent: res.intent,
          measuredRevision,
          measuredLocalRev: reqLocalRev,
          referenceCardId: res.referenceCardId ?? null,
          ambiguousCandidates: res.ambiguousCandidates ?? [],
          recommendations: recs,
          followups: res.followups ?? [],
        },
      ]);

      // "2번은 왜?" 같은 직전 카드 참조 응답 시 해당 카드의 근거 펼치기 + 스크롤 강조
      if (res.intent === "reference" && res.referenceCardId) {
        focusReferencedCard(res.referenceCardId);
      }

      // 안전 규칙: 칩·슬래시·질문형은 자동 적용 금지. 사용자 자유 입력 명령도 즉시 덮어쓰지 않고 1클릭 확인 배너로 검증한다.
      const autoIdx =
        source === "user"
          ? recs.findIndex(
              (r) =>
                r.autoApply &&
                r.canApply &&
                r.applyPayload &&
                r.applyPayload.type !== "open_tab",
            )
          : -1;
      if (
        autoIdx >= 0 &&
        mountedRef.current &&
        sessionIdRef.current === reqSessionId &&
        localRevRef.current === reqLocalRev
      ) {
        const target = recs[autoIdx];
        const autoKey = cardIdFor(sinMsgId, autoIdx, target);
        setPendingAutoApply({
          msgId: sinMsgId,
          cardKey: autoKey,
          title: renderRecTitle(target).primary,
          payload: target.applyPayload!,
          measuredRevision,
        });
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      if (!mountedRef.current || sessionIdRef.current !== reqSessionId) return;
      const errText = formatApiError(err, isKo);
      setMood("warning");
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "sin",
          mood: "warning",
          error: true,
          text: isKo
            ? `엔진 측정 중 문제가 발생했습니다: ${errText}`
            : `PoB measurement failed: ${errText}`,
        },
      ]);
    } finally {
      if (mountedRef.current && sessionIdRef.current === reqSessionId) {
        setAsking(false);
      }
    }
  };

  const handleApply = async (
    key: string,
    payload: SinApplyPayload,
    expectedRevision?: number | null,
  ) => {
    if (payload.type === "open_tab") {
      await onApplyRecommendation(payload);
      if (isMobile) onOpenChange(false);
      return;
    }
    if (applyingKey || busy) return;
    setApplyingKey(key);
    try {
      const nextState = await onApplyRecommendation(
        payload,
        expectedRevision ?? undefined,
      );
      if (!nextState) {
        throw new Error(
          t(
            "변경이 반영되지 않았습니다. 빌드 동기화 상태를 확인 후 다시 시도하세요.",
            "The change was not applied. Wait for pending edits and try again.",
          ),
        );
      }
      setAppliedMap((prev) => ({
        ...prev,
        [key]: { afterRevision: nextState.history?.revision ?? null },
      }));
      setMood("recommend");
    } catch (err) {
      const isConflict = err instanceof ApiError && err.status === 409;
      const errText = isConflict
        ? t(
            "빌드가 그사이 변경되어 적용이 차단되었습니다. 최신 상태로 다시 측정해 주세요.",
            "Build changed since this measurement (409). Re-run to get updated recommendations.",
          )
        : err instanceof Error
          ? err.message
          : String(err);
      setMood("warning");
      setMessages((prev) => [
        ...prev,
        {
          id: `apply-err-${Date.now()}`,
          role: "sin",
          mood: "warning",
          error: true,
          text: errText,
        },
      ]);
    } finally {
      setApplyingKey(null);
    }
  };

  const handleUndoApplied = async (key: string) => {
    if (!onUndo || undoingKey || busy) return;
    setUndoingKey(key);
    try {
      await onUndo();
      setAppliedMap((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
    } finally {
      setUndoingKey(null);
    }
  };

  const renderRecTitle = (rec: SinRecommendation): { primary: string; secondary?: string } => {
    if (rec.kind === "support") {
      const tr = translateGem(state.game, rec.title);
      return {
        primary: tr.text,
        secondary: isKo && tr.text !== rec.title ? rec.title : undefined,
      };
    }
    if (rec.kind === "node" || rec.kind === "anoint") {
      const layoutNode =
        (rec.nodeId ? nodeLookups.byId.get(rec.nodeId) : undefined) ??
        nodeLookups.byLowerName.get(rec.title.toLowerCase());
      const fakeNode: TreeLayoutNode = layoutNode ?? {
        id: rec.nodeId ?? 0,
        name: rec.title,
        type: "Notable",
        x: 0,
        y: 0,
        stats: [],
        ascendancy: null,
        linked: [],
        group: null,
        orbit: null,
      };
      const tr = translateNode(state.game, fakeNode);
      return {
        primary: tr.name.text || rec.title,
        secondary: isKo && tr.name.text && tr.name.text !== rec.title ? rec.title : undefined,
      };
    }
    if (rec.kind === "character") {
      const payload = rec.applyPayload?.type === "patch_character" ? rec.applyPayload : null;
      if (payload?.ascendancy && payload.ascendancy !== "None") {
        const ascTr = translateClass(state.game, payload.ascendancy);
        const clsTr = payload.className ? translateClass(state.game, payload.className) : null;
        const primary =
          clsTr && clsTr.text !== ascTr.text ? `${clsTr.text} · ${ascTr.text}` : ascTr.text;
        return {
          primary,
          secondary: isKo && ascTr.text !== payload.ascendancy ? payload.ascendancy : undefined,
        };
      }
      if (payload?.className && !payload.ascendancy) {
        const clsTr = translateClass(state.game, payload.className);
        return {
          primary: clsTr.text,
          secondary: isKo && clsTr.text !== payload.className ? payload.className : undefined,
        };
      }
      return { primary: rec.title };
    }
    if (rec.kind === "mechanic") {
      return {
        primary: rec.title,
        secondary:
          isKo && rec.titleEn && rec.titleEn !== rec.title ? rec.titleEn : undefined,
      };
    }
    return { primary: rec.title };
  };

  const resolveHighlightIds = (rec: SinRecommendation): number[] => {
    const ids: number[] = [];
    if (rec.nodeId) ids.push(rec.nodeId);
    for (const pid of rec.pathIds ?? []) {
      if (!ids.includes(pid)) ids.push(pid);
    }
    if (ids.length === 0 && rec.kind === "anoint") {
      const match = nodeLookups.byLowerName.get(rec.title.toLowerCase());
      if (match) ids.push(match.id);
    }
    return ids;
  };

  const getApplyLabel = (payload: SinApplyPayload): string => {
    switch (payload.type) {
      case "allocate_node":
        return t("바로 찍기", "Allocate");
      case "deallocate_node":
        return t("노드 회수", "Refund");
      case "patch_gem":
        return t("바로 장착", "Socket");
      case "equip_anoint":
        return t("성유 적용", "Anoint");
      case "patch_config":
        return t("설정 적용", "Apply Config");
      case "patch_character":
        return t("바로 변경", "Switch");
      case "open_tab":
        return t("탭 이동", "Open Tab");
    }
  };

  const kindLabel = (kind: SinRecommendation["kind"]): string => {
    switch (kind) {
      case "node":
        return t("패시브", "Node");
      case "support":
        return t("젬", "Gem");
      case "anoint":
        return t("성유", "Anoint");
      case "character":
        return t("캐릭터", "Character");
      case "insight":
        return t("진단", "Diagnosis");
      case "mechanic":
        return t("메커니즘", "Mechanic");
      case "coverage":
        return t("계산 근거", "Coverage");
      case "cadence":
        return t("사용 주기", "Cadence");
    }
  };

  const handleLocateOnTree = (key: string, ids: number[]) => {
    setPinnedPreviewKey(key);
    onFocusTreeNodes(ids);
    if (isMobile) {
      onOpenChange(false);
    }
  };

  // 동행(companion) 모드 전용 드래그 핸들러
  const figW = 168;
  const figH = 120;
  const defaultAnchor: SinAnchorPos = useMemo(
    () =>
      clampSinAnchor(
        { cx: viewport.w - figW / 2 - 14, bottomY: viewport.h - 14 },
        figW,
        figH,
      ),
    [viewport.w, viewport.h],
  );
  const activeAnchor = useMemo(
    () => (customPos ? clampSinAnchor(customPos, figW, figH) : defaultAnchor),
    [customPos, defaultAnchor],
  );

  const handleFigurePointerDown = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0) return;
    dragRef.current = {
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      origCx: activeAnchor.cx,
      origBottomY: activeAnchor.bottomY,
      moved: false,
    };
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // 무시
    }
  };

  const handleFigurePointerMove = (e: React.PointerEvent<HTMLButtonElement>) => {
    const d = dragRef.current;
    if (!d || d.pointerId !== e.pointerId) return;
    const dx = e.clientX - d.startX;
    const dy = e.clientY - d.startY;
    if (!d.moved && Math.hypot(dx, dy) >= 6) {
      d.moved = true;
      setIsDragging(true);
    }
    if (d.moved) {
      setCustomPos(
        clampSinAnchor({ cx: d.origCx + dx, bottomY: d.origBottomY + dy }, figW, figH),
      );
    }
  };

  const handleFigurePointerEnd = (e: React.PointerEvent<HTMLButtonElement>) => {
    const d = dragRef.current;
    if (!d || d.pointerId !== e.pointerId) return;
    dragRef.current = null;
    try {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      // 무시
    }
    if (d.moved) {
      suppressClickRef.current = true;
      setIsDragging(false);
      const finalPos = clampSinAnchor(
        { cx: d.origCx + (e.clientX - d.startX), bottomY: d.origBottomY + (e.clientY - d.startY) },
        figW,
        figH,
      );
      setCustomPos(finalPos);
      try {
        window.localStorage.setItem(SIN_POS_STORAGE_KEY, JSON.stringify(finalPos));
      } catch {
        // 무시
      }
    }
  };

  const handleResetPosition = () => {
    setCustomPos(null);
    setMenuOpen(false);
    try {
      window.localStorage.removeItem(SIN_POS_STORAGE_KEY);
    } catch {
      // 무시
    }
  };

  const selectSlashCommand = (cmd: SinCommandSpec) => {
    if (cmd.slash === "/cadence" || cmd.slash === "/mechanic" || cmd.slash === "/character") {
      setInput(`${cmd.slash} `);
      inputRef.current?.focus();
    } else {
      void handleAsk(cmd.slash, { source: "slash" });
    }
  };

  if (dockSuppressed) {
    return null;
  }

  const companionSpriteUrl = companionSprites?.[displayedMood] ?? sinPortraitSmUrl;

  return (
    <>
      {/* 1. 닫힘 상태 런처 — hidden 모드에서도 ⋯ 메뉴 없이 1클릭 복귀 가능한 최소 엣지 칩 제공 */}
      {!open && presence === "hidden" && (
        <div
          style={{
            position: "fixed",
            right: 12,
            bottom: isMobile && activeTab === "tree" ? 116 : 14,
            zIndex: 45,
            display: "inline-flex",
            alignItems: "center",
            gap: 4,
            padding: "4px 6px",
            borderRadius: 999,
            background: "rgba(18, 16, 24, 0.9)",
            border: "1px solid rgba(200, 165, 103, 0.42)",
            boxShadow: "0 4px 14px rgba(0, 0, 0, 0.55)",
          }}
        >
          <button
            type="button"
            onClick={() => onOpenChange(true)}
            aria-label={t("씬 (Sin) 열기", "Open Sin Copilot")}
            title={t("씬 (Sin) 열기 (Alt+S)", "Open Sin Copilot (Alt+S)")}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 5,
              border: "none",
              background: "transparent",
              color: "#e8dfc8",
              fontSize: 11,
              fontWeight: 600,
              cursor: "pointer",
              padding: "1px 4px",
            }}
          >
            <img
              src={sinPortraitSmUrl}
              alt=""
              width={18}
              height={18}
              draggable={false}
              style={{ borderRadius: "50%" }}
            />
            <span>{t("씬 열기", "Sin")}</span>
          </button>
          <button
            type="button"
            onClick={() => onPresenceChange("compact")}
            aria-label={t("씬 플로팅 버튼 다시 표시", "Restore Sin floating button")}
            title={t("씬 플로팅 버튼 다시 표시", "Restore Sin floating button")}
            style={{
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              width: 20,
              height: 20,
              borderRadius: "50%",
              border: "1px solid rgba(200, 165, 103, 0.35)",
              background: "rgba(255, 255, 255, 0.05)",
              color: "#d4b375",
              cursor: "pointer",
              padding: 0,
            }}
          >
            <Eye size={11} />
          </button>
        </div>
      )}
      {!open && presence === "compact" && (
        <button
          type="button"
          className={`sin-compact-orb mood-${displayedMood} ${isMobile && activeTab === "tree" ? "above-tree-dock" : ""}`}
          onClick={() => onOpenChange(true)}
          aria-label={t("씬 (Sin) 열기", "Open Sin Copilot")}
          title={
            errorCount > 0
              ? t(`씬 (Sin) · 오류 ${errorCount}건 (Alt+S)`, `Sin · ${errorCount} error(s) (Alt+S)`)
              : t("씬 (Sin) 빌드 어드바이저 열기 (Alt+S)", "Open Sin Build Advisor (Alt+S)")
          }
        >
          <img
            src={sinPortraitSmUrl}
            alt="Sin"
            className="sin-compact-orb-img"
            width={40}
            height={40}
            draggable={false}
          />
          {errorCount > 0 && (
            <span className="sin-orb-badge" aria-label={t(`오류 ${errorCount}건`, `${errorCount} errors`)}>
              {errorCount}
            </span>
          )}
        </button>
      )}

      {!open && presence === "companion" && (
        isMobile ? (
          <button
            type="button"
            className={`sin-compact-orb mood-${displayedMood} ${activeTab === "tree" ? "above-tree-dock" : ""}`}
            onClick={() => onOpenChange(true)}
            aria-label={t("씬 (Sin) 열기", "Open Sin Copilot")}
          >
            <img
              src={sinPortraitSmUrl}
              alt="Sin"
              className="sin-compact-orb-img"
              width={40}
              height={40}
              draggable={false}
            />
            {errorCount > 0 && <span className="sin-orb-badge">{errorCount}</span>}
          </button>
        ) : (
          <div
            className={`sin-companion-anchor ${isDragging ? "is-dragging" : ""}`}
            style={{ left: `${activeAnchor.cx}px`, top: `${activeAnchor.bottomY}px` }}
          >
            <button
              type="button"
              className={`sin-figure-btn is-refined ${isDragging ? "is-dragging" : ""} mood-${displayedMood}`}
              onPointerDown={handleFigurePointerDown}
              onPointerMove={handleFigurePointerMove}
              onPointerUp={handleFigurePointerEnd}
              onPointerCancel={handleFigurePointerEnd}
              onClick={() => {
                if (suppressClickRef.current) {
                  suppressClickRef.current = false;
                  return;
                }
                onOpenChange(true);
              }}
              title={t(
                "클릭: 씬 열기 · 드래그: 위치 이동 (Alt+S)",
                "Click: open Sin · Drag: move (Alt+S)",
              )}
            >
              <span className="sin-figure-aura" aria-hidden="true" />
              <img
                src={companionSpriteUrl}
                alt="Sin"
                className={`sin-figure-sprite mood-${displayedMood}`}
                draggable={false}
              />
              <span className="sin-figure-caption">
                <Sparkles size={10} />
                <span>{t("씬 (Sin)", "Sin")}</span>
              </span>
              {errorCount > 0 && <span className="sin-error-badge">{errorCount}</span>}
            </button>
            {customPos && (
              /* 화면 구석으로 이동된 동행 스프라이트를 ⋯ 메뉴 없이 1클릭으로 기본 위치에 되돌린다. */
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  handleResetPosition();
                }}
                aria-label={t("씬 위치 초기화", "Reset Sin position")}
                title={t("씬 기본 위치로 되돌리기", "Reset Sin position")}
                style={{
                  position: "absolute",
                  top: 4,
                  right: 4,
                  zIndex: 3,
                  width: 22,
                  height: 22,
                  borderRadius: "50%",
                  border: "1px solid rgba(200, 165, 103, 0.55)",
                  background: "rgba(15, 13, 20, 0.88)",
                  color: "#f2d699",
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  cursor: "pointer",
                  padding: 0,
                }}
              >
                <RotateCcw size={11} />
              </button>
            )}
          </div>
        )
      )}

      {/* 2. 현대식 우측 코파일럿 드로어 (가이드 드로어와 동일한 우측 오버레이 · 좌측 경계 드래그 리사이즈 · 모바일 풀스크린) */}
      {open && (
        <aside
          ref={panelElRef}
          className={`sin-copilot-panel ${drawerDragging ? "is-resizing" : ""}`}
          style={!isMobile ? { width: `${drawerWidth}px` } : undefined}
          role="complementary"
          aria-label={t("씬 (Sin) 빌드 코파일럿", "Sin Build Copilot")}
        >
          {!isMobile && (
            <div
              className="sin-drawer-resizer"
              role="separator"
              aria-orientation="vertical"
              aria-label={t("씬 패널 너비 조절", "Resize Sin panel")}
              title={t(
                "좌우로 드래그해 크기 조절 (더블클릭: 기본 폭)",
                "Drag to resize (double-click to reset)",
              )}
              onPointerDown={handleResizePointerDown}
              onDoubleClick={resetWidth}
            />
          )}
          {/* 상단 헤더 */}
          <header className="sin-cp-head">
            <div className="sin-cp-brand">
              <div className={`sin-cp-avatar mood-${displayedMood}`}>
                <img src={sinPortraitSmUrl} alt="Sin" width={32} height={32} draggable={false} />
              </div>
              <div className="sin-cp-title-col">
                <div className="sin-cp-title-row">
                  <strong>{t("씬 (Sin)", "Sin")}</strong>
                  <span className={`sin-status-pill mood-${displayedMood}`}>
                    {asking
                      ? t("실측 중", "Measuring")
                      : errorCount > 0
                        ? t(`오류 ${errorCount}건`, `${errorCount} errors`)
                        : cautionCount > 0
                          ? t(`주의 ${cautionCount}건`, `${cautionCount} cautions`)
                          : t("정상", "Healthy")}
                  </span>
                </div>
                <span className="sin-cp-sub">
                  {state.game === "poe2" ? "PoE 2" : "PoE 1"} · {t("PoB 실측 근거 어드바이저", "PoB Evidence Advisor")}
                </span>
              </div>
            </div>

            <div className="sin-cp-head-actions">
              {presence === "hidden" && (
                <button
                  type="button"
                  className="sin-cp-icon-btn"
                  aria-label={t("씬 버튼 다시 표시", "Restore Sin button")}
                  title={t("씬 플로팅 버튼 다시 표시", "Restore Sin floating button")}
                  onClick={() => onPresenceChange("compact")}
                >
                  <Eye size={14} />
                </button>
              )}
              {presence === "companion" && customPos && !isMobile && (
                <button
                  type="button"
                  className="sin-cp-icon-btn"
                  aria-label={t("씬 위치 초기화", "Reset Position")}
                  title={t("씬 위치 초기화", "Reset Position")}
                  onClick={handleResetPosition}
                >
                  <Move size={14} />
                </button>
              )}
              {/* 명시적 더보기(⋯) 메뉴 — 숨김/컴팩트/동행 전환 (hover 전용 금지) */}
              <div className="sin-cp-menu-wrap" ref={menuRef}>
                <button
                  type="button"
                  className={`sin-cp-icon-btn ${menuOpen ? "active" : ""}`}
                  aria-label={t("씬 표시 설정 및 메뉴", "Sin display & menu")}
                  aria-expanded={menuOpen}
                  aria-haspopup="menu"
                  onClick={() => setMenuOpen((v) => !v)}
                >
                  <MoreHorizontal size={15} />
                </button>
                {menuOpen && (
                  <div className="sin-cp-menu" role="menu">
                    <div className="sin-cp-menu-label">{t("씬 표시 모드", "Sin Presence")}</div>
                    {(
                      [
                        [
                          "hidden",
                          t("씬 숨기기 (상단 아이콘만)", "Hide Sin (Toolbar only)"),
                          EyeOff,
                        ],
                        [
                          "compact",
                          t("컴팩트 오브 (기본)", "Compact Orb (Default)"),
                          Eye,
                        ],
                        [
                          "companion",
                          t("동행 스프라이트", "Companion Sprite"),
                          Sparkles,
                        ],
                      ] as Array<[SinPresenceMode, string, typeof Eye]>
                    ).map(([mode, label, Icon]) => (
                      <button
                        key={mode}
                        type="button"
                        role="menuitemradio"
                        aria-checked={presence === mode}
                        className={`sin-cp-menu-item ${presence === mode ? "active" : ""}`}
                        onClick={() => {
                          onPresenceChange(mode);
                          setMenuOpen(false);
                          if (mode === "hidden") {
                            onOpenChange(false);
                          }
                        }}
                      >
                        <Icon size={13} />
                        <span>{label}</span>
                        {presence === mode && <Check size={12} className="sin-menu-check" />}
                      </button>
                    ))}

                    <div className="sin-cp-menu-sep" />

                    {presence === "companion" && customPos && !isMobile && (
                      <button
                        type="button"
                        role="menuitem"
                        className="sin-cp-menu-item"
                        onClick={handleResetPosition}
                      >
                        <Move size={13} />
                        <span>{t("씬 위치 초기화", "Reset Position")}</span>
                      </button>
                    )}

                    <button
                      type="button"
                      role="menuitem"
                      className="sin-cp-menu-item"
                      onClick={() => {
                        setMessages([buildWelcomeMessage()]);
                        setMood(errorCount > 0 ? "warning" : "idle");
                        setAppliedMap({});
                        setPendingAutoApply(null);
                        setPinnedPreviewKey(null);
                        setHoveredPreviewKey(null);
                        onUpdateSinOverlay?.(null);
                        setMenuOpen(false);
                      }}
                    >
                      <RotateCcw size={13} />
                      <span>{t("대화 초기화", "Reset Conversation")}</span>
                    </button>
                  </div>
                )}
              </div>

              {!isMobile && (
                <button
                  type="button"
                  className="sin-cp-icon-btn"
                  aria-label={drawerWide ? t("기본 폭으로", "Dock width") : t("넓게 보기", "Wide panel")}
                  title={drawerWide ? t("기본 폭으로", "Dock width") : t("넓게 보기", "Wide panel")}
                  onClick={toggleWide}
                >
                  {drawerWide ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
                </button>
              )}

              <button
                type="button"
                className="sin-cp-icon-btn"
                aria-label={t("씬 패널 닫기", "Close Sin Panel")}
                title={t("닫기 (Esc)", "Close (Esc)")}
                onClick={() => onOpenChange(false)}
              >
                <X size={15} />
              </button>
            </div>
          </header>

          {presence === "hidden" && (
            <div
              role="status"
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 8,
                padding: "6px 12px",
                background: "rgba(200, 165, 103, 0.1)",
                borderBottom: "1px solid rgba(200, 165, 103, 0.28)",
                fontSize: 11.5,
                color: "#e6dec8",
              }}
            >
              <span>{t("플로팅 씬 버튼이 숨김 모드입니다.", "Sin floating button is currently hidden.")}</span>
              <button
                type="button"
                className="sin-btn-ghost"
                onClick={() => onPresenceChange("compact")}
                style={{ flexShrink: 0 }}
              >
                <Eye size={11} />
                <span>{t("기본 버튼 복원", "Show Orb")}</span>
              </button>
            </div>
          )}

          {/* 빌드 펄스 바 — 이미 로드된 BuildState만 사용 (엔진 호출 0) */}
          <div className="sin-pulse-strip sin-tabular" aria-label={t("현재 빌드 요약", "Current build pulse")}>
            <div className="sin-pulse-cell">
              <span className="k">{buildPulse.dpsLabel}</span>
              <strong className="v gold">{fmtNum(buildPulse.dps)}</strong>
            </div>
            <div className="sin-pulse-cell">
              <span className="k">EHP</span>
              <strong className="v">{fmtNum(buildPulse.ehp)}</strong>
            </div>
            <div className="sin-pulse-cell">
              <span className="k">{t("잔여 pt", "Free pt")}</span>
              <strong className="v">{buildPulse.freePts}</strong>
            </div>
            <div className="sin-pulse-cell">
              <span className="k">{t("저항", "Res")}</span>
              <strong className={`v ${buildPulse.lowRes ? "warn" : "ok"}`}>
                {buildPulse.lowRes ? t("부족", "Low") : t("충족", "Cap")}
              </strong>
            </div>
          </div>

          {/* 탭 문맥별 빠른 실행 칩 (서버 단일 원본 카탈로그 · 명시적 클릭 시에만 분석) */}
          <div className="sin-quick-strip" role="group" aria-label={t("빠른 실측 명령", "Quick actions")}>
            {commandsStatus === "loading" && tabQuickChips.length === 0 ? (
              <span className="sin-quick-status">
                <Loader2 size={11} className="spin" />
                <span>{t("명령 목록 불러오는 중...", "Loading commands...")}</span>
              </span>
            ) : commandsStatus === "error" && tabQuickChips.length === 0 ? (
              <span className="sin-quick-status is-err">
                <span>{t("명령 목록을 불러오지 못했습니다.", "Could not load commands.")}</span>
                <button
                  type="button"
                  className="sin-quick-retry"
                  onClick={() => setCommandsReloadSeq((n) => n + 1)}
                >
                  {t("재시도", "Retry")}
                </button>
              </span>
            ) : (
              tabQuickChips.map((cmd) => (
                <button
                  key={cmd.slash}
                  type="button"
                  className="sin-quick-chip"
                  disabled={asking}
                  onClick={() =>
                    void handleAsk(cmd.slash === "/cadence" ? "/cadence 4" : cmd.slash, {
                      source: "chip",
                    })
                  }
                  title={cmd.example}
                >
                  <span className="sin-quick-slash">{cmd.slash}</span>
                  <span>{cmd.label}</span>
                </button>
              ))
            )}
          </div>

          {/* 대화 & 근거 카드 스트림 */}
          <div className="sin-cp-stream" ref={threadRef}>
            {messages.map((msg, idx) => {
              const isLast = idx === messages.length - 1;
              const isLatestSin = msg.role === "sin" && isLast && !asking;
              const isStale =
                msg.role === "sin" &&
                ((msg.measuredRevision !== null &&
                  msg.measuredRevision !== undefined &&
                  currentServerRev !== null &&
                  msg.measuredRevision !== currentServerRev) ||
                  (msg.measuredRevision === null &&
                    msg.measuredLocalRev !== undefined &&
                    msg.measuredLocalRev !== localBuildRev));

              if (msg.role === "user") {
                return (
                  <div key={msg.id} className="sin-msg-user-row">
                    <div className="sin-msg-user">{msg.text}</div>
                  </div>
                );
              }

              return (
                <div key={msg.id} className="sin-msg-sin-row">
                  <div className={`sin-msg-sin ${msg.error ? "is-error" : ""}`}>
                    <div className="sin-msg-sin-meta">
                      <span>{t("씬 (Sin)", "Sin")}</span>
                      <span className={`sin-msg-rev ${isStale ? "is-stale" : ""}`}>
                        {isStale ? t("빌드 변경됨", "Build changed") : t("PoB 실측", "PoB measured")}
                      </span>
                      {isStale && msg.prompt && (
                        <button
                          type="button"
                          className="sin-reask-btn"
                          disabled={asking}
                          onClick={() => void handleAsk(msg.prompt!, { source: "chip" })}
                        >
                          <RotateCcw size={10} />
                          <span>{t("재측정", "Re-run")}</span>
                        </button>
                      )}
                    </div>

                    <div className="sin-msg-body">
                      {msg.text
                        .replace(/\r\n/g, "\n")
                        .split("\n")
                        .map((line, lIdx) => (
                          <React.Fragment key={lIdx}>
                            {lIdx > 0 && <br />}
                            <PoeKeywordText
                              game={state.game}
                              text={line}
                              useKo={isKo}
                              parseBrackets={msg.intent === "mechanic"}
                            />
                          </React.Fragment>
                        ))}
                    </div>

                    {/* 모호한 질문 시 최대 2개 명확화 후보 버튼 */}
                    {msg.ambiguousCandidates && msg.ambiguousCandidates.length > 0 && (
                      <div className="sin-ambiguous-row">
                        {msg.ambiguousCandidates.slice(0, 2).map((cand) => (
                          <button
                            key={cand.prompt}
                            type="button"
                            className="sin-ambiguous-btn"
                            disabled={asking}
                            onClick={() => void handleAsk(cand.prompt, { source: "chip" })}
                          >
                            <span>{cand.label}</span>
                            <ArrowRight size={11} />
                          </button>
                        ))}
                      </div>
                    )}

                    {/* 사용자 명령 자동 적용 제안 시 즉시 덮어쓰지 않고 1클릭 확인 배너 표시 */}
                    {pendingAutoApply &&
                      pendingAutoApply.msgId === msg.id &&
                      !appliedMap[pendingAutoApply.cardKey] && (
                        <div
                          role="region"
                          aria-label={t("변경 적용 확인", "Confirm build change")}
                          style={{
                            marginTop: 8,
                            padding: "8px 10px",
                            borderRadius: 5,
                            border: "1px solid rgba(200, 165, 103, 0.55)",
                            background: "rgba(200, 165, 103, 0.12)",
                            display: "flex",
                            flexDirection: "column",
                            gap: 6,
                            fontSize: 12,
                          }}
                        >
                          <div style={{ display: "flex", alignItems: "center", gap: 6, color: "#f3dcab", fontWeight: 600 }}>
                            <AlertTriangle size={13} />
                            <span>
                              {isStale
                                ? t("빌드가 변경되어 재측정 후 적용할 수 있습니다.", "Build changed. Re-run before applying.")
                                : t(
                                    `“${pendingAutoApply.title}” 변경을 빌드에 적용할까요?`,
                                    `Apply “${pendingAutoApply.title}” to your build?`,
                                  )}
                            </span>
                          </div>
                          <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                            <button
                              type="button"
                              className="sin-btn-ghost"
                              disabled={busy || applyingKey === pendingAutoApply.cardKey}
                              onClick={() => setPendingAutoApply(null)}
                            >
                              <X size={11} />
                              <span>{t("취소", "Cancel")}</span>
                            </button>
                            <button
                              type="button"
                              className="sin-btn-primary"
                              disabled={busy || isStale || applyingKey === pendingAutoApply.cardKey}
                              onClick={() => {
                                const target = pendingAutoApply;
                                setPendingAutoApply(null);
                                void handleApply(
                                  target.cardKey,
                                  target.payload,
                                  target.measuredRevision,
                                );
                              }}
                            >
                              {applyingKey === pendingAutoApply.cardKey ? (
                                <Loader2 size={11} className="spin" />
                              ) : (
                                <Check size={11} />
                              )}
                              <span>{t("적용하기", "Apply")}</span>
                            </button>
                          </div>
                        </div>
                      )}

                    {/* 구조화 4단 카드: 결론 → 전후 수치/위젯 → 근거 펼치기 → 미리보기·적용 */}
                    {msg.recommendations && msg.recommendations.length > 0 && (
                      <div className="sin-card-list">
                        {msg.recommendations.map((rec, rIdx) => {
                          const key = cardIdFor(msg.id, rIdx, rec);
                          const applied = appliedMap[key];
                          const isApplied = Boolean(applied);
                          const canUndoCard =
                            Boolean(onUndo) &&
                            !isSharedSession &&
                            isApplied &&
                            applied.afterRevision !== null &&
                            currentServerRev === applied.afterRevision;
                          const isApplying = applyingKey === key;
                          const isUndoing = undoingKey === key;
                          const { primary, secondary } = renderRecTitle(rec);
                          const dpsStr = fmtDelta(rec.dpsDeltaPct);
                          const ehpStr = fmtDelta(rec.ehpDeltaPct);
                          const highlightIds = resolveHighlightIds(rec);
                          const isNodePreview = rec.kind === "node" && highlightIds.length > 0;
                          const isPreviewActive = activePreviewKey === key;
                          const removeTr = rec.removeGem
                            ? translateGem(state.game, rec.removeGem).text
                            : null;
                          const hasEvidence = Boolean(
                            rec.evidence &&
                              ((rec.evidence.sources?.length ?? 0) > 0 ||
                                (rec.evidence.assumptions?.length ?? 0) > 0 ||
                                (rec.evidence.limitations?.length ?? 0) > 0),
                          );
                          const evidenceOpen = Boolean(expandedEvidence[key]);

                          const perPtHint =
                            rec.kind === "node" &&
                            typeof rec.points === "number" &&
                            rec.points > 1 &&
                            typeof rec.dpsDeltaPct === "number" &&
                            rec.dpsDeltaPct > 0.1
                              ? t(
                                  `1pt당 +${(rec.dpsDeltaPct / rec.points).toFixed(1)}%`,
                                  `+${(rec.dpsDeltaPct / rec.points).toFixed(1)}%/pt`,
                                )
                              : null;

                          return (
                            <article
                              key={key}
                              ref={(el) => {
                                if (el) cardElMapRef.current.set(key, el);
                                else cardElMapRef.current.delete(key);
                              }}
                              className={`sin-card kind-${rec.kind} ${rec.severity ? `sev-${rec.severity}` : ""} ${isApplied ? "is-applied" : ""} ${!isApplied && isStale ? "is-stale" : ""} ${isPreviewActive ? "is-previewing" : ""} ${highlightedCardId === key ? "is-ref-flash" : ""}`}
                              onMouseEnter={() => {
                                if (isNodePreview) setHoveredPreviewKey(key);
                              }}
                              onMouseLeave={() => {
                                if (hoveredPreviewKey === key) setHoveredPreviewKey(null);
                              }}
                              onFocus={() => {
                                if (isNodePreview) setHoveredPreviewKey(key);
                              }}
                              onBlur={() => {
                                if (hoveredPreviewKey === key) setHoveredPreviewKey(null);
                              }}
                            >
                              {/* [1] 결론 헤더 */}
                              <div className="sin-card-head">
                                <div className="sin-card-icon">
                                  {rec.iconUrl ? (
                                    <img src={rec.iconUrl} alt="" loading="lazy" />
                                  ) : rec.kind === "node" ? (
                                    <GitBranch size={13} />
                                  ) : rec.kind === "support" ? (
                                    <Gem size={13} />
                                  ) : rec.kind === "anoint" ? (
                                    <Sparkles size={13} />
                                  ) : rec.kind === "character" ? (
                                    <Crown size={13} />
                                  ) : rec.kind === "mechanic" ? (
                                    <BookOpen size={13} />
                                  ) : rec.kind === "coverage" ? (
                                    <Layers size={13} />
                                  ) : rec.kind === "cadence" ? (
                                    <Clock size={13} />
                                  ) : rec.severity === "error" ? (
                                    <ShieldAlert size={13} />
                                  ) : (
                                    <AlertTriangle size={13} />
                                  )}
                                </div>
                                <div className="sin-card-title-wrap">
                                  <div className="sin-card-title-row">
                                    <span className={`sin-kind-tag kind-${rec.kind}`}>
                                      {kindLabel(rec.kind)}
                                    </span>
                                    <strong className="sin-card-title">{primary}</strong>
                                    {typeof rec.points === "number" && rec.points > 0 && (
                                      <span className="sin-pts-tag sin-tabular">{rec.points}pt</span>
                                    )}
                                  </div>
                                  {secondary && <span className="sin-card-en">{secondary}</span>}
                                </div>
                              </div>

                              {/* [2] 전/후 수치 · 교체 · 전용 위젯 */}
                              {removeTr && (
                                <div className="sin-card-swap">
                                  <span className="old">{removeTr}</span>
                                  <ArrowRight size={11} />
                                  <span className="new">{primary}</span>
                                </div>
                              )}

                              {(dpsStr || ehpStr || perPtHint) && (
                                <div className="sin-card-deltas sin-tabular">
                                  {dpsStr && (
                                    <span className={`sin-metric-badge ${(rec.dpsDeltaPct ?? 0) >= 0 ? "is-pos" : "is-neg"}`}>
                                      DPS {dpsStr}
                                    </span>
                                  )}
                                  {ehpStr && (
                                    <span className={`sin-metric-badge is-ehp ${(rec.ehpDeltaPct ?? 0) >= 0 ? "is-pos" : "is-neg"}`}>
                                      EHP {ehpStr}
                                    </span>
                                  )}
                                  {perPtHint && <span className="sin-metric-hint">{perPtHint}</span>}
                                </div>
                              )}

                              {rec.kind === "mechanic" && rec.subtitle ? (
                                <div className="sin-mech-def">
                                  {rec.subtitle
                                    .replace(/\r\n/g, "\n")
                                    .split(/\n{2,}/)
                                    .map((p) => p.trim())
                                    .filter(Boolean)
                                    .map((para, pIdx) => (
                                      <p key={pIdx} className="sin-mech-para">
                                        {para.split("\n").map((line, lIdx) => (
                                          <React.Fragment key={lIdx}>
                                            {lIdx > 0 && <br />}
                                            <PoeKeywordText
                                              game={state.game}
                                              text={line}
                                              useKo={isKo && rec.definitionLang !== "en"}
                                              parseBrackets
                                              excludeKeywordId={rec.keywordId}
                                            />
                                          </React.Fragment>
                                        ))}
                                      </p>
                                    ))}
                                </div>
                              ) : rec.subtitle ? (
                                <p className="sin-card-sub">{rec.subtitle}</p>
                              ) : null}

                              {rec.buildContext && (
                                <div className="sin-mech-build-ctx">{rec.buildContext}</div>
                              )}

                              {rec.cadenceData && (
                                <SinCadenceBlock data={rec.cadenceData} isKo={isKo} />
                              )}

                              {rec.coverageData && (
                                <SinCoverageBlock data={rec.coverageData} isKo={isKo} />
                              )}

                              {rec.relatedKeywords && rec.relatedKeywords.length > 0 && (
                                <div className="sin-mech-related-row">
                                  {rec.relatedKeywords.slice(0, 4).map((rel) => (
                                    <button
                                      key={rel.id}
                                      type="button"
                                      className="sin-mech-related-pill"
                                      disabled={asking}
                                      onClick={() =>
                                        void handleAsk(
                                          isKo ? `${rel.id} 메커니즘 설명해줘` : `Explain ${rel.id}`,
                                          { source: "chip" },
                                        )
                                      }
                                    >
                                      {rel.label}
                                    </button>
                                  ))}
                                </div>
                              )}

                              {/* [3] 근거 펼치기 (출처·전제·한계) */}
                              {hasEvidence && rec.evidence && (
                                <div className="sin-evidence-wrap">
                                  <button
                                    type="button"
                                    className="sin-evidence-toggle"
                                    aria-expanded={evidenceOpen}
                                    onClick={() =>
                                      setExpandedEvidence((prev) => ({
                                        ...prev,
                                        [key]: !prev[key],
                                      }))
                                    }
                                  >
                                    <Activity size={11} />
                                    <span>{t("근거 · 전제 · 한계", "Evidence & Limits")}</span>
                                    {evidenceOpen ? <ChevronUp size={11} /> : <ChevronDown size={11} />}
                                  </button>
                                  {evidenceOpen && (
                                    <div className="sin-evidence-body">
                                      {rec.evidence.sources && rec.evidence.sources.length > 0 && (
                                        <div>
                                          <strong>{t("출처", "Sources")}:</strong>{" "}
                                          {rec.evidence.sources.join(" · ")}
                                        </div>
                                      )}
                                      {rec.evidence.assumptions &&
                                        rec.evidence.assumptions.length > 0 && (
                                          <div>
                                            <strong>{t("전제", "Assumptions")}:</strong>{" "}
                                            {rec.evidence.assumptions.join(" · ")}
                                          </div>
                                        )}
                                      {rec.evidence.limitations &&
                                        rec.evidence.limitations.length > 0 && (
                                          <div className="is-limit">
                                            <strong>{t("한계", "Limits")}:</strong>{" "}
                                            {rec.evidence.limitations.join(" · ")}
                                          </div>
                                        )}
                                    </div>
                                  )}
                                </div>
                              )}

                              {/* [4] 액션 바 (미리보기 · 적용 · 최신 리비전 되돌리기) */}
                              {(highlightIds.length > 0 ||
                                rec.applyPayload ||
                                (rec.kind === "mechanic" &&
                                  state.game === "poe2" &&
                                  rec.keywordId)) && (
                                <div className="sin-card-actions">
                                  {rec.kind === "mechanic" &&
                                    state.game === "poe2" &&
                                    rec.keywordId && (
                                      <button
                                        type="button"
                                        className="sin-btn-ghost"
                                        data-kw-trigger="1"
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          openKeyword(rec.keywordId!, e.currentTarget, {
                                            forceEn: !isKo,
                                            depth: -1,
                                          });
                                        }}
                                      >
                                        <BookOpen size={11} />
                                        <span>{t("공식 팝업", "Glossary")}</span>
                                      </button>
                                    )}

                                  {highlightIds.length > 0 && (
                                    <button
                                      type="button"
                                      className={`sin-btn-ghost ${pinnedPreviewKey === key ? "active" : ""}`}
                                      onClick={() => handleLocateOnTree(key, highlightIds)}
                                    >
                                      <Compass size={11} />
                                      <span>{t("트리 보기", "Locate")}</span>
                                    </button>
                                  )}

                                  {rec.applyPayload?.type === "open_tab" && (
                                    <button
                                      type="button"
                                      className="sin-btn-ghost"
                                      onClick={() =>
                                        void handleApply(key, rec.applyPayload!, msg.measuredRevision)
                                      }
                                    >
                                      <ExternalLink size={11} />
                                      <span>{getApplyLabel(rec.applyPayload)}</span>
                                    </button>
                                  )}

                                  {rec.canApply &&
                                    rec.applyPayload &&
                                    rec.applyPayload.type !== "open_tab" && (
                                      <>
                                        <button
                                          type="button"
                                          className={`sin-btn-primary ${isApplied ? "is-done" : ""}`}
                                          disabled={isApplying || busy || isApplied || isStale}
                                          onClick={() =>
                                            void handleApply(
                                              key,
                                              rec.applyPayload!,
                                              msg.measuredRevision,
                                            )
                                          }
                                        >
                                          {isApplying ? (
                                            <Loader2 size={11} className="spin" />
                                          ) : isApplied ? (
                                            <Check size={11} />
                                          ) : (
                                            <Sparkles size={11} />
                                          )}
                                          <span>
                                            {isApplied
                                              ? applied.autoApplied
                                                ? t("자동 적용됨", "Auto-applied")
                                                : t("적용됨", "Applied")
                                              : isStale
                                                ? t("재측정 필요", "Stale")
                                                : getApplyLabel(rec.applyPayload)}
                                          </span>
                                        </button>

                                        {canUndoCard && (
                                          <button
                                            type="button"
                                            className="sin-btn-ghost sin-btn-undo"
                                            disabled={isUndoing || busy}
                                            onClick={() => void handleUndoApplied(key)}
                                          >
                                            {isUndoing ? (
                                              <Loader2 size={11} className="spin" />
                                            ) : (
                                              <Undo2 size={11} />
                                            )}
                                            <span>{t("되돌리기", "Undo")}</span>
                                          </button>
                                        )}
                                      </>
                                    )}
                                </div>
                              )}
                            </article>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {/* 후속 추천 칩 (source: "chip" -> 절대 autoApply 되지 않음) */}
                  {isLatestSin && msg.followups && msg.followups.length > 0 && (
                    <div className="sin-followup-row">
                      {msg.followups.map((q) => (
                        <button
                          key={q}
                          type="button"
                          className="sin-followup-chip"
                          disabled={asking}
                          onClick={() => void handleAsk(q, { source: "chip" })}
                        >
                          {q}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}

            {asking && (
              <div className="sin-msg-sin-row">
                <div className="sin-thinking-row">
                  <Loader2 size={13} className="spin" />
                  <span>{t("PoB 엔진에서 실측하는 중...", "Measuring in PoB engine...")}</span>
                </div>
              </div>
            )}
          </div>

          {/* 하단 컴포저: 성향 칩 + 슬래시 자동완성 팝오버 + 입력창 */}
          <div className="sin-cp-composer">
            {slashMatches.length > 0 && (
              <div className="sin-slash-menu" role="listbox" aria-label={t("슬래시 명령어", "Slash commands")}>
                {slashMatches.map((cmd, idx) => (
                  <button
                    key={cmd.slash}
                    type="button"
                    role="option"
                    aria-selected={idx === slashIndex}
                    className={`sin-slash-item ${idx === slashIndex ? "active" : ""}`}
                    onMouseDown={(e) => {
                      e.preventDefault();
                      selectSlashCommand(cmd);
                    }}
                  >
                    <span className="sin-slash-cmd">{cmd.slash}</span>
                    <span className="sin-slash-label">{cmd.label}</span>
                  </button>
                ))}
              </div>
            )}

            <div className="sin-focus-row" role="group" aria-label={t("조언 목표", "Advice Goal")}>
              <Sliders size={11} className="sin-focus-ico" />
              {(
                [
                  ["auto", t("자동", "Auto")],
                  ["dps", t("화력", "DPS")],
                  ["ehp", t("생존", "EHP")],
                  ["sustain", t("유지력", "Sustain")],
                ] as Array<[SinFocus, string]>
              ).map(([val, label]) => (
                <button
                  key={val}
                  type="button"
                  className={`sin-focus-btn ${focus === val ? "active" : ""}`}
                  onClick={() => setFocus(val)}
                  disabled={asking}
                >
                  {label}
                </button>
              ))}
              {pinnedPreviewKey && (
                <button
                  type="button"
                  className="sin-clear-preview-btn"
                  onClick={() => {
                    setPinnedPreviewKey(null);
                    setHoveredPreviewKey(null);
                  }}
                >
                  <ShieldCheck size={11} />
                  <span>{t("현재만", "Clear")}</span>
                </button>
              )}
            </div>

            <form
              className="sin-input-form"
              onSubmit={(e) => {
                e.preventDefault();
                if (slashMatches.length > 0 && input.startsWith("/") && !input.includes(" ")) {
                  selectSlashCommand(slashMatches[slashIndex] ?? slashMatches[0]);
                  return;
                }
                void handleAsk(input, { source: input.startsWith("/") ? "slash" : "user" });
              }}
            >
              <input
                ref={inputRef}
                type="text"
                className="sin-input-field"
                value={input}
                disabled={asking}
                placeholder={t(
                  "'/'로 명령 선택 또는 질문 입력 (예: 4초마다 쓰면?)",
                  "Type '/' for commands or ask (e.g. /cadence 4)",
                )}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (slashMatches.length === 0) return;
                  if (e.key === "ArrowDown") {
                    e.preventDefault();
                    setSlashIndex((i) => (i + 1) % slashMatches.length);
                  } else if (e.key === "ArrowUp") {
                    e.preventDefault();
                    setSlashIndex((i) => (i - 1 + slashMatches.length) % slashMatches.length);
                  } else if (e.key === "Tab") {
                    e.preventDefault();
                    selectSlashCommand(slashMatches[slashIndex] ?? slashMatches[0]);
                  }
                }}
              />
              <button
                type="submit"
                className="sin-send-btn"
                disabled={asking || !input.trim()}
                aria-label={t("전송", "Send")}
              >
                {asking ? <Loader2 size={14} className="spin" /> : <Send size={14} />}
              </button>
            </form>
          </div>
        </aside>
      )}
    </>
  );
};
