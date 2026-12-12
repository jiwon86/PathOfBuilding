// 전투 설정(Config) 전면 개편 컴포넌트 — 전투 시나리오 바 · 확인할 전투 가정 · 빌드 연관 2열 카드 · KOR/툴팁 · 다중 커스텀 모드 블록

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Crosshair,
  Eye,
  EyeOff,
  HelpCircle,
  Languages,
  Loader2,
  Lock,
  Minus,
  Plus,
  RotateCcw,
  Search,
  Shield,
  Sparkles,
  Trash2,
  TrendingDown,
  TrendingUp,
  X,
} from "lucide-react";
import { ApiError, api } from "../api";
import { TabDetailSurface, useCompactWorkspace } from "./TabDetailSurface";
import {
  QUEST_REWARDS_SECTION,
  formatConfigValueDisplay,
  getOptionChoices,
  getOptionRowId,
  getOptionUnitHint,
  getTranslationSourceLabel,
  isQuestRewardOption,
  resolveOptionText,
  resolveSectionLabel,
  resolveSubSectionLabel,
} from "../configI18n";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import { PresetControls } from "./PresetControls";
import { PoeKeywordText } from "./PoeKeywords";
import type {
  BuildState,
  ConfigLocalizationPack,
  ConfigOptionEntry,
  CustomModBlock,
  CustomModLineError,
  GameCatalogue,
  GameId,
  PresetScope,
  SelectPresetRequest,
} from "../types";

export interface ConfigUpdateRequest {
  values?: Record<string, unknown>;
  customMods?: string;
  customModsBlocks?: CustomModBlock[];
  preset?: string;
  silentError?: boolean;
}

interface Props {
  state: BuildState;
  catalogue: GameCatalogue | null;
  busy: boolean;
  onUpdateConfig: (body: ConfigUpdateRequest) => Promise<BuildState | null>;
  onSelectPreset?: (body: SelectPresetRequest) => void;
  onOpenPresetManager?: (scope: PresetScope) => void;
  onOpenPassiveTree?: () => void;
}

interface StatDeltaToast {
  id: number;
  label: string;
  dpsLabel: string;
  dpsBefore: number;
  dpsAfter: number;
  ehpBefore: number;
  ehpAfter: number;
}

const configI18nCache = new Map<GameId, ConfigLocalizationPack>();
const mtTooltipCache = new Map<string, string>();

// PoB 기본 섹션 정렬 순서 (Quest Rewards는 좌측 네비에서 '캐릭터 진행'으로 별도 분리)
const SECTION_ORDER = [
  "General",
  "Skill Options",
  "When In Combat",
  "For Effective DPS",
  "Enemy Stats",
  "Map Modifiers and Player Debuffs",
  "Quest Rewards",
];

// 대상 등급 세그먼트 정의 (PoE 1 & PoE 2 공통 enemyIsBoss 원시값 기반)
const TARGET_TIERS = [
  { val: "None", preset: "mapping", ko: "일반 매핑", en: "Mapping" },
  { val: "Boss", preset: "boss", ko: "일반 보스", en: "Boss" },
  { val: "Pinnacle", preset: "pinnacle", ko: "피나클 보스", en: "Pinnacle" },
  { val: "Uber", preset: "uber", ko: "우버 보스", en: "Uber Boss" },
] as const;

function pickPrimaryDps(
  before: BuildState,
  after: BuildState,
): { label: string; before: number; after: number } {
  const bStats = before.stats ?? {};
  const aStats = after.stats ?? {};
  if (before.mainSkill?.minion || after.mainSkill?.minion) {
    const useFull =
      Number(bStats["Minion.FullDPS"] ?? 0) > 0 || Number(aStats["Minion.FullDPS"] ?? 0) > 0;
    const key = useFull ? "Minion.FullDPS" : "Minion.CombinedDPS";
    if (bStats[key] !== undefined || aStats[key] !== undefined) {
      return {
        label: useFull ? "Minion Full DPS" : "Minion DPS",
        before: Number(bStats[key] ?? 0),
        after: Number(aStats[key] ?? 0),
      };
    }
  }
  const useFull = Number(bStats.FullDPS ?? 0) > 0 || Number(aStats.FullDPS ?? 0) > 0;
  const key = useFull ? "FullDPS" : "CombinedDPS";
  return {
    label: useFull ? "Full DPS" : "Combined DPS",
    before: Number(bStats[key] ?? 0),
    after: Number(aStats[key] ?? 0),
  };
}

function fmtCompactDelta(n: number): string {
  const sign = n > 0 ? "+" : "";
  const abs = Math.abs(n);
  if (abs >= 1_000_000) return `${sign}${(n / 1_000_000).toFixed(2)}M`;
  if (abs >= 10_000) return `${sign}${Math.round(n).toLocaleString()}`;
  if (abs >= 100) return `${sign}${Math.round(n).toLocaleString()}`;
  return `${sign}${Number.isInteger(n) ? String(n) : n.toFixed(1)}`;
}

function formatDeltaSummary(before: number, after: number): { text: string; dir: "up" | "down" | "flat" } {
  const diff = after - before;
  if (!Number.isFinite(diff) || Math.abs(diff) < 0.05) {
    return { text: "0", dir: "flat" };
  }
  const dir = diff > 0 ? "up" : "down";
  if (before > 0.05) {
    const pct = (diff / before) * 100;
    const sign = pct > 0 ? "+" : "";
    return {
      text: `${sign}${pct.toFixed(1)}% (${fmtCompactDelta(diff)})`,
      dir,
    };
  }
  return { text: fmtCompactDelta(diff), dir };
}

function parseCustomModErrors(err: unknown): CustomModLineError[] {
  if (!(err instanceof ApiError)) return [];
  const rawLines = err.details?.lines;
  if (!Array.isArray(rawLines)) return [];
  const out: CustomModLineError[] = [];
  rawLines.forEach((item, idx) => {
    if (typeof item === "string") {
      out.push({ blockIndex: 0, lineNumber: idx + 1, text: item });
    } else if (item && typeof item === "object") {
      const rec = item as Record<string, unknown>;
      out.push({
        blockIndex: typeof rec.blockIndex === "number" ? rec.blockIndex : 0,
        lineNumber: typeof rec.lineNumber === "number" ? rec.lineNumber : idx + 1,
        text: String(rec.text ?? ""),
      });
    }
  });
  return out;
}

function normalizeServerBlocks(state: BuildState): CustomModBlock[] {
  const raw = state.config.customModsBlocks;
  if (Array.isArray(raw) && raw.length > 0) {
    return raw.map((b, i) => ({
      index: b.index ?? i,
      // 임포트된 PoB 블록의 빈 제목·앞뒤 공백 포함 문자열을 변형 없이 원형 보존
      title: typeof b.title === "string" ? b.title : "",
      enabled: b.enabled !== false,
      text: b.text ?? "",
    }));
  }
  return [
    {
      index: 0,
      title: "Default",
      enabled: true,
      text: state.config.customMods ?? "",
    },
  ];
}

// PoB 네이티브 숫자 입력 + 스텝퍼(음수/0/빈값 복원 및 정수/소수 지원)
const NumericStepperInput: React.FC<{
  value: unknown;
  placeholder: string;
  unitHint?: string | null;
  type: string;
  step?: number;
  disabled: boolean;
  compact?: boolean;
  onCommit: (next: number | null) => void;
}> = ({ value, placeholder, unitHint, type, step = 1, disabled, compact = false, onCommit }) => {
  const external =
    value === undefined || value === null || value === "" ? "" : String(value);
  const [draft, setDraft] = useState(external);
  const [focused, setFocused] = useState(false);

  const displayed = focused ? draft : external;
  const isFloat = type === "float";

  const commit = () => {
    setFocused(false);
    const raw = draft.trim();
    if (raw === external) return;
    if (raw === "") {
      onCommit(null);
      return;
    }
    const parsed = Number(raw);
    if (Number.isNaN(parsed) || !Number.isFinite(parsed)) {
      setDraft(external);
      return;
    }
    onCommit(isFloat ? parsed : Math.round(parsed));
  };

  const nudge = (delta: number) => {
    if (disabled) return;
    const baseNum =
      typeof value === "number" && Number.isFinite(value)
        ? value
        : !Number.isNaN(Number(placeholder)) && placeholder.trim() !== ""
          ? Number(placeholder)
          : 0;
    const next = isFloat ? Number((baseNum + delta).toFixed(2)) : Math.round(baseNum + delta);
    const clamped =
      type === "count" || type === "countAllowZero" ? Math.max(0, next) : next;
    onCommit(clamped);
  };

  return (
    <div className={`cfg-num-wrap ${compact ? "is-compact" : ""}`}>
      {!compact && (
        <button
          type="button"
          className="cfg-step-btn"
          disabled={disabled}
          tabIndex={-1}
          aria-label="Decrease"
          onClick={() => nudge(-step)}
        >
          <Minus size={11} />
        </button>
      )}
      <input
        className="cfg-num-input"
        value={displayed}
        placeholder={placeholder}
        disabled={disabled}
        onFocus={() => {
          setDraft(external);
          setFocused(true);
        }}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
          if (e.key === "Escape") {
            setDraft(external);
            setFocused(false);
            e.currentTarget.blur();
          }
        }}
      />
      {!compact && (
        <button
          type="button"
          className="cfg-step-btn"
          disabled={disabled}
          tabIndex={-1}
          aria-label="Increase"
          onClick={() => nudge(step)}
        >
          <Plus size={11} />
        </button>
      )}
      {unitHint && <span className="cfg-unit-pill">{unitHint}</span>}
    </div>
  );
};

// 옵션별 PoB 공식 툴팁 팝오버 (PoE2 키워드 링크 + 원문/임시번역 + 함수형 툴팁 지연 조회)
const ConfigOptionTooltipPopover: React.FC<{
  game: GameId;
  sessionId: string;
  rowId: string;
  opt: ConfigOptionEntry;
  label: string;
  labelEn: string;
  tooltip: string | null;
  tooltipEn: string | null;
  tooltipSource: string;
  isKo: boolean;
  onClose: () => void;
}> = ({
  game,
  sessionId,
  rowId,
  opt,
  label,
  labelEn,
  tooltip,
  tooltipEn,
  tooltipSource,
  isKo,
  onClose,
}) => {
  const { t } = useI18n();
  const [showEn, setShowEn] = useState(false);
  const compact = useCompactWorkspace();
  const [dynLoading, setDynLoading] = useState(false);
  const [dynTooltipEn, setDynTooltipEn] = useState<string | null>(null);
  const [dynTooltipKo, setDynTooltipKo] = useState<string | null>(null);
  const [mtLoading, setMtLoading] = useState(false);
  const [mtText, setMtText] = useState<string | null>(() => {
    const raw = tooltipEn || "";
    return raw ? mtTooltipCache.get(`${game}:${raw}`) ?? null : null;
  });
  const [mtError, setMtError] = useState<string | null>(null);

  // 함수형 툴팁(생명력 수치·선택한 보스 스킬·도적 보상 등)은 열 때마다 세션에서 최신 실측 설명 조회
  useEffect(() => {
    if (!opt.hasDynamicTooltip) return;
    let alive = true;
    setDynLoading(true);
    void api
      .configTooltip(sessionId, rowId)
      .then((res) => {
        if (!alive) return;
        setDynTooltipEn(res.tooltip ?? null);
        setDynTooltipKo(res.tooltipKo ?? null);
        if (res.tooltip) {
          const cached = mtTooltipCache.get(`${game}:${res.tooltip}`);
          if (cached) setMtText(cached);
        }
      })
      .catch(() => {})
      .finally(() => {
        if (alive) setDynLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [game, opt.hasDynamicTooltip, rowId, sessionId]);

  const effectiveEn = dynTooltipEn || tooltipEn || null;
  const effectiveKo =
    mtText ||
    dynTooltipKo ||
    (tooltipSource !== "en" && tooltipSource !== "none" ? tooltip : null);
  const resolvedSource = mtText
    ? "mt"
    : dynTooltipKo
      ? "curated"
      : tooltipSource;

  const showingKorean = isKo && !showEn && Boolean(effectiveKo);
  const displayBody = showingKorean ? effectiveKo : effectiveEn;
  const canRequestMt =
    isKo && Boolean(effectiveEn) && !effectiveKo && !mtLoading && !dynLoading;

  const autoTriedEnRef = useRef<string | null>(null);
  const handleRequestMt = async () => {
    if (!effectiveEn) return;
    const cacheKey = `${game}:${effectiveEn}`;
    const existing = mtTooltipCache.get(cacheKey);
    if (existing) {
      setMtText(existing);
      setShowEn(false);
      return;
    }
    setMtLoading(true);
    setMtError(null);
    try {
      const res = await api.tempTranslate(game, [effectiveEn]);
      const translated = res.translations?.[effectiveEn];
      if (translated) {
        mtTooltipCache.set(cacheKey, translated);
        setMtText(translated);
        setShowEn(false);
      } else {
        setMtError(t("번역 결과를 가져오지 못했습니다.", "Translation unavailable."));
      }
    } catch (e) {
      setMtError(e instanceof Error ? e.message : String(e));
    } finally {
      setMtLoading(false);
    }
  };

  // KOR 모드에서 미번역 원문 설명이 열리면 자동으로 1회 임시 번역 요청
  useEffect(() => {
    if (!canRequestMt || !effectiveEn || autoTriedEnRef.current === effectiveEn) return;
    autoTriedEnRef.current = effectiveEn;
    void handleRequestMt();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canRequestMt, effectiveEn]);

  return (
    <TabDetailSurface compact={compact} label={label} onClose={onClose}>
    <div
      className="cfg-tooltip-popover"
      role={compact ? undefined : "dialog"}
      aria-label={compact ? undefined : label}
      onClick={(e) => e.stopPropagation()}
    >
      <div className="cfg-tooltip-head">
        <div className="cfg-tooltip-titles">
          <strong className="cfg-tooltip-title">{label}</strong>
          {isKo && label !== labelEn && <span className="cfg-tooltip-en">{labelEn}</span>}
        </div>
        <button
          type="button"
          className="cfg-tooltip-close"
          aria-label={t("닫기", "Close")}
          onClick={onClose}
        >
          <X size={12} />
        </button>
      </div>

      <div className="cfg-tooltip-body">
        {dynLoading ? (
          <div className="cfg-tooltip-loading">
            <Loader2 size={13} className="spin" />{" "}
            {t("PoB 공식 설명 불러오는 중...", "Loading PoB tooltip...")}
          </div>
        ) : displayBody ? (
          <div className="cfg-tooltip-text">
            {displayBody.split("\n").map((line, i) => (
              <p key={i}>
                {game === "poe2" ? (
                  <PoeKeywordText
                    text={line}
                    game="poe2"
                    useKo={showingKorean}
                    sourceEn={effectiveEn ?? undefined}
                  />
                ) : (
                  line
                )}
              </p>
            ))}
          </div>
        ) : (
          <div className="cfg-tooltip-empty">
            {t("이 항목에는 추가 PoB 설명이 없습니다.", "No additional PoB tooltip for this option.")}
          </div>
        )}
        {mtError && <div className="cfg-tooltip-err">{mtError}</div>}
      </div>

      <div className="cfg-tooltip-foot">
        <span className="cfg-tooltip-var" title="PoB Config Key">
          {opt.var}
        </span>
        <div className="cfg-tooltip-actions">
          {effectiveEn && (
            <span className={`cfg-src-badge src-${resolvedSource}`}>
              {getTranslationSourceLabel(
                showingKorean ? resolvedSource : "en",
                isKo,
              )}
            </span>
          )}
          {canRequestMt && (
            <button
              type="button"
              className="cfg-tooltip-btn"
              onClick={() => void handleRequestMt()}
            >
              <Languages size={11} /> {t("임시 번역", "Translate")}
            </button>
          )}
          {mtLoading && (
            <span className="cfg-tooltip-btn is-busy">
              <Loader2 size={11} className="spin" /> {t("번역 중...", "Translating...")}
            </span>
          )}
          {isKo && effectiveKo && effectiveEn && (
            <button
              type="button"
              className="cfg-tooltip-btn"
              onClick={() => setShowEn((v) => !v)}
            >
              {showEn ? t("한국어 보기", "Show KOR") : t("원문 보기", "Show EN")}
            </button>
          )}
        </div>
      </div>
    </div>
    </TabDetailSurface>
  );
};

export const CombatConfigTab: React.FC<Props> = ({
  state,
  catalogue,
  busy,
  onUpdateConfig,
  onSelectPreset,
  onOpenPresetManager,
  onOpenPassiveTree,
}) => {
  const { isKo, t } = useI18n();
  const { packs, translateGem } = useGameI18n();

  const [query, setQuery] = useState("");
  const [selectedSection, setSelectedSection] = useState<string>("__all__");
  const [showAllCatalog, setShowAllCatalog] = useState(false);
  const [collapsedSections, setCollapsedSections] = useState<Record<string, boolean>>({});
  const [checksCollapsed, setChecksCollapsed] = useState(false);
  const [openTooltipId, setOpenTooltipId] = useState<string | null>(null);
  const [configPack, setConfigPack] = useState<ConfigLocalizationPack | null>(
    () => configI18nCache.get(state.game) ?? packs[state.game]?.config ?? null,
  );
  const [deltaToast, setDeltaToast] = useState<StatDeltaToast | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  // 커스텀 모드 다중 블록 편집 상태 (세션 + 세트 변경 시 자동 동기화)
  const serverBlocks = useMemo(() => normalizeServerBlocks(state), [state]);
  const serverBlocksSig = useMemo(
    () =>
      `${state.sessionId}::${state.config.activeSetId ?? "default"}::${JSON.stringify(serverBlocks)}`,
    [serverBlocks, state.config.activeSetId, state.sessionId],
  );
  const [draftBlocks, setDraftBlocks] = useState<CustomModBlock[]>(serverBlocks);
  const [lastSyncedSig, setLastSyncedSig] = useState(serverBlocksSig);
  const [customModErrors, setCustomModErrors] = useState<CustomModLineError[]>([]);
  const [customModValidOk, setCustomModValidOk] = useState(false);
  const [validatingCustom, setValidatingCustom] = useState(false);
  const [savingCustom, setSavingCustom] = useState(false);

  if (serverBlocksSig !== lastSyncedSig) {
    setLastSyncedSig(serverBlocksSig);
    setDraftBlocks(serverBlocks);
    setCustomModErrors([]);
    setCustomModValidOk(false);
  }

  const customDirty = useMemo(
    () => JSON.stringify(draftBlocks) !== JSON.stringify(serverBlocks),
    [draftBlocks, serverBlocks],
  );

  // 백엔드 전투 설정 한국어 번역팩 자동 로드 (상단 한국어 사전 새로고침에도 연동)
  const gamePackUpdatedAt = packs[state.game]?.updatedAt ?? 0;
  useEffect(() => {
    if (!isKo) return;
    let alive = true;
    const embedded = packs[state.game]?.config;
    if (embedded) {
      configI18nCache.set(state.game, embedded);
      setConfigPack(embedded);
    }
    const cached = configI18nCache.get(state.game);
    if (cached && !gamePackUpdatedAt) {
      setConfigPack(cached);
    }
    void api
      .configLocalization(state.game)
      .then((pack) => {
        if (!alive) return;
        configI18nCache.set(state.game, pack);
        setConfigPack(pack);
      })
      .catch(() => {
        // 백엔드 구버전/엔드포인트 미지원 시 내장 폴백으로 안전 동작
      });
    return () => {
      alive = false;
    };
  }, [gamePackUpdatedAt, isKo, packs, state.game]);

  // 바깥 클릭 / Esc로 열려 있는 툴팁 닫기
  useEffect(() => {
    if (!openTooltipId) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpenTooltipId(null);
    };
    const onDocClick = () => setOpenTooltipId(null);
    window.addEventListener("keydown", onKey);
    window.addEventListener("click", onDocClick);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("click", onDocClick);
    };
  }, [openTooltipId]);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
    };
  }, []);

  // PoE 2 퀘스트 보상은 패시브 트리 중앙 어센던시 링 테두리로 통합되었으므로 전투 설정 목록에서 제외한다.
  const isPoe2 = state.game === "poe2";
  const questRewardVarSet = useMemo(() => {
    const set = new Set<string>();
    for (const o of catalogue?.configOptions ?? []) {
      if (isQuestRewardOption(o)) set.add(o.var);
    }
    return set;
  }, [catalogue?.configOptions]);

  const allOptions = useMemo(() => {
    const raw = catalogue?.configOptions ?? [];
    return raw.filter((o) => {
      const sec = o.section || "";
      if (sec === "Custom Modifiers") return false;
      if (isPoe2 && sec === QUEST_REWARDS_SECTION) return false;
      return true;
    });
  }, [catalogue?.configOptions, isPoe2]);

  useEffect(() => {
    if (isPoe2 && selectedSection === QUEST_REWARDS_SECTION) {
      setSelectedSection("__all__");
    }
  }, [isPoe2, selectedSection]);

  const optionByVar = useMemo(() => {
    const map = new Map<string, ConfigOptionEntry>();
    for (const o of allOptions) {
      if (!map.has(o.var)) map.set(o.var, o);
    }
    return map;
  }, [allOptions]);

  const effectiveValues = useMemo(
    () => state.config.values ?? state.config.changed ?? {},
    [state.config.changed, state.config.values],
  );
  const placeholders = state.config.placeholders ?? {};
  const changedMap = state.config.changed ?? {};

  const getEffectiveValue = useCallback(
    (opt: ConfigOptionEntry): unknown => {
      if (opt.var in effectiveValues && effectiveValues[opt.var] !== undefined) {
        return effectiveValues[opt.var];
      }
      return opt.default;
    },
    [effectiveValues],
  );

  // 네이티브 PoB 가시성 / 비활성 세트 (백엔드 미제공 구버전이면 전체 표시 폴백)
  const hasNativeVisibility = Array.isArray(state.config.visibleOptionIds);
  const visibleIdSet = useMemo(
    () => new Set(state.config.visibleOptionIds ?? []),
    [state.config.visibleOptionIds],
  );
  const disabledIdSet = useMemo(
    () => new Set(state.config.disabledOptionIds ?? []),
    [state.config.disabledOptionIds],
  );

  // 각 옵션에 안정적 rowId와 번역 메타데이터 사전 계산
  const enrichedOptions = useMemo(() => {
    const varCounts = new Map<string, number>();
    for (const o of allOptions) {
      varCounts.set(o.var, (varCounts.get(o.var) ?? 0) + 1);
    }
    return allOptions.map((opt, idx) => {
      const resolved = resolveOptionText(opt, configPack, isKo, idx);
      const isVisibleNative = hasNativeVisibility
        ? visibleIdSet.has(resolved.rowId) || visibleIdSet.has(opt.var)
        : true;
      const isDisabledNative =
        disabledIdSet.has(resolved.rowId) || disabledIdSet.has(opt.var);
      const isModified = opt.var in changedMap;
      const sharedVar = Boolean(opt.sharedVar || (varCounts.get(opt.var) ?? 0) > 1);
      return {
        opt,
        idx,
        resolved,
        section: opt.section || "Other",
        subSection: opt.subSection || null,
        isVisibleNative,
        isDisabledNative,
        isModified,
        sharedVar,
      };
    });
  }, [allOptions, changedMap, configPack, disabledIdSet, hasNativeVisibility, isKo, visibleIdSet]);

  const visibleCount = useMemo(
    () => enrichedOptions.filter((e) => e.isVisibleNative).length,
    [enrichedOptions],
  );

  // 숨겨져 있지만 수동 변경된 항목 (고급 복원 보장)
  const hiddenModifiedItems = useMemo(
    () => enrichedOptions.filter((e) => e.isModified && !e.isVisibleNative),
    [enrichedOptions],
  );

  // 섹션 목록 + 각 섹션 표시 개수/변경 개수 계산
  const sectionStats = useMemo(() => {
    const map = new Map<string, { total: number; visible: number; modified: number }>();
    for (const item of enrichedOptions) {
      const s = map.get(item.section) ?? { total: 0, visible: 0, modified: 0 };
      s.total += 1;
      if (item.isVisibleNative) s.visible += 1;
      if (item.isModified) s.modified += 1;
      map.set(item.section, s);
    }
    const ordered = [...map.keys()].sort((a, b) => {
      const ia = SECTION_ORDER.indexOf(a);
      const ib = SECTION_ORDER.indexOf(b);
      if (ia === -1 && ib === -1) return a.localeCompare(b);
      if (ia === -1) return 1;
      if (ib === -1) return -1;
      return ia - ib;
    });
    return ordered.map((sec) => ({
      section: sec,
      ...(map.get(sec) ?? { total: 0, visible: 0, modified: 0 }),
    }));
  }, [enrichedOptions]);

  const combatSections = useMemo(
    () => sectionStats.filter((s) => s.section !== QUEST_REWARDS_SECTION),
    [sectionStats],
  );
  const questSectionStat = useMemo(
    () => sectionStats.find((s) => s.section === QUEST_REWARDS_SECTION) ?? null,
    [sectionStats],
  );

  // 변경된 항목을 전투 설정 vs 퀘스트 보상으로 분리 (PoE 2 퀘스트 보상은 패시브 트리 링에서 관리)
  const changedSplit = useMemo(() => {
    const combat: Array<[string, unknown, ConfigOptionEntry | undefined]> = [];
    const quest: Array<[string, unknown, ConfigOptionEntry | undefined]> = [];
    for (const [k, v] of Object.entries(changedMap)) {
      if (isPoe2 && (questRewardVarSet.has(k) || k.startsWith("quest"))) {
        continue;
      }
      const opt = optionByVar.get(k);
      if (opt && isQuestRewardOption(opt)) {
        quest.push([k, v, opt]);
      } else {
        combat.push([k, v, opt]);
      }
    }
    return { combat, quest };
  }, [changedMap, isPoe2, optionByVar, questRewardVarSet]);

  const activeOverrideCount = changedSplit.combat.length + changedSplit.quest.length;

  // 검색 및 표시 범위 필터 적용 (절대 80개 절단하지 않음!)
  const filteredItems = useMemo(() => {
    const q = query.trim().toLowerCase();
    return enrichedOptions.filter((item) => {
      if (selectedSection === "__changed__") {
        if (!item.isModified) return false;
      } else if (selectedSection !== "__all__") {
        if (item.section !== selectedSection) return false;
      }

      // 기본 모드: 빌드 연관(IsShown)만 표시. 단, 검색 중이거나 '변경됨' 탭이거나 '전체 사전' 토글 ON이면 숨김 항목도 검색/표시
      if (!showAllCatalog && selectedSection !== "__changed__" && !q) {
        if (!item.isVisibleNative) return false;
      }

      if (!q) return true;
      const secKo = resolveSectionLabel(item.section, configPack, true).toLowerCase();
      const subKo = item.subSection
        ? resolveSubSectionLabel(item.subSection, configPack, true, (n) =>
            translateGem(state.game, n),
          ).toLowerCase()
        : "";
      const choiceHit = item.resolved.choices.some(
        (c) =>
          c.label.toLowerCase().includes(q) ||
          c.labelEn.toLowerCase().includes(q) ||
          String(c.value).toLowerCase().includes(q),
      );
      return (
        item.opt.var.toLowerCase().includes(q) ||
        item.resolved.label.toLowerCase().includes(q) ||
        item.resolved.labelEn.toLowerCase().includes(q) ||
        item.section.toLowerCase().includes(q) ||
        secKo.includes(q) ||
        (item.subSection || "").toLowerCase().includes(q) ||
        subKo.includes(q) ||
        choiceHit
      );
    });
  }, [
    configPack,
    enrichedOptions,
    query,
    selectedSection,
    showAllCatalog,
    state.game,
    translateGem,
  ]);

  // 섹션별 -> (Skill Options인 경우) subSection별 그룹핑
  const groupedSections = useMemo(() => {
    const bySec = new Map<string, typeof filteredItems>();
    for (const item of filteredItems) {
      const list = bySec.get(item.section) ?? [];
      list.push(item);
      bySec.set(item.section, list);
    }
    const keys = [...bySec.keys()].sort((a, b) => {
      const ia = SECTION_ORDER.indexOf(a);
      const ib = SECTION_ORDER.indexOf(b);
      if (ia === -1 && ib === -1) return a.localeCompare(b);
      if (ia === -1) return 1;
      if (ib === -1) return -1;
      return ia - ib;
    });
    return keys.map((section) => {
      const items = bySec.get(section) ?? [];
      const subGroups: Array<{ subSection: string | null; items: typeof filteredItems }> = [];
      for (const item of items) {
        const last = subGroups[subGroups.length - 1];
        if (!last || last.subSection !== item.subSection) {
          subGroups.push({ subSection: item.subSection, items: [item] });
        } else {
          last.items.push(item);
        }
      }
      return {
        section,
        items,
        subGroups,
        modifiedCount: items.filter((i) => i.isModified).length,
      };
    });
  }, [filteredItems]);

  // 설정 변경 실행 + DPS/EHP 변화량 토스트 산출
  const applyConfigWithDelta = useCallback(
    async (req: ConfigUpdateRequest, actionLabel: string) => {
      const beforeSnapshot = state;
      const next = await onUpdateConfig(req);
      if (!next) return null;
      if (
        next.sessionId === beforeSnapshot.sessionId &&
        (next.config.activeSetId ?? "") === (beforeSnapshot.config.activeSetId ?? "")
      ) {
        const dps = pickPrimaryDps(beforeSnapshot, next);
        const ehpBefore = Number(beforeSnapshot.stats?.TotalEHP ?? 0);
        const ehpAfter = Number(next.stats?.TotalEHP ?? 0);
        const dpsChanged = Math.abs(dps.after - dps.before) >= 0.05;
        const ehpChanged = Math.abs(ehpAfter - ehpBefore) >= 0.5;
        if (dpsChanged || ehpChanged) {
          setDeltaToast({
            id: Date.now(),
            label: actionLabel,
            dpsLabel: dps.label,
            dpsBefore: dps.before,
            dpsAfter: dps.after,
            ehpBefore,
            ehpAfter,
          });
          if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
          toastTimerRef.current = window.setTimeout(() => setDeltaToast(null), 5500);
        }
      }
      return next;
    },
    [onUpdateConfig, state],
  );

  // 시나리오 바 파생 상태 (values/default에서 정확히 파생)
  const bossOpt = optionByVar.get("enemyIsBoss");
  const activeBossTier = String(
    (bossOpt ? getEffectiveValue(bossOpt) : effectiveValues.enemyIsBoss) ?? "Pinnacle",
  );
  const availableTierVals = useMemo(() => {
    if (!bossOpt) return new Set<string>(["None", "Boss", "Pinnacle", "Uber"]);
    return new Set(getOptionChoices(bossOpt).map((c) => String(c.value)));
  }, [bossOpt]);

  const isHonestActive =
    Boolean(effectiveValues.DisableEHPGainOnBlock) &&
    Boolean(effectiveValues.conditionBeenHitRecently);

  const handleToggleHonest = () => {
    if (isHonestActive) {
      const patch: Record<string, null> = {
        DisableEHPGainOnBlock: null,
        conditionBeenHitRecently: null,
      };
      if (optionByVar.has("conditionBeenHitByAttackRecently")) {
        patch.conditionBeenHitByAttackRecently = null;
      }
      void applyConfigWithDelta(
        { values: patch },
        t("정직한 전투 가정 해제", "Honest Combat Off"),
      );
    } else {
      void applyConfigWithDelta(
        { preset: "honest" },
        t("정직한 전투 가정 적용", "Honest Combat On"),
      );
    }
  };

  const handleSelectTier = (tier: (typeof TARGET_TIERS)[number]) => {
    // 대상 등급 전환 시 보스 스킬·강제 레벨 프리셋만 초기화하고 정직한 전투 가정은 독립 유지
    const patch: Record<string, unknown> = {
      enemyIsBoss: tier.val === String(bossOpt?.default ?? "Pinnacle") ? null : tier.val,
    };
    for (const k of [
      "enemyLevel",
      "presetBossSkills",
      "enemyDamageRollRange",
      "conditionEnemyRareOrUnique",
    ]) {
      if (optionByVar.has(k) && k in changedMap) {
        patch[k] = null;
      }
    }
    void applyConfigWithDelta(
      { values: patch },
      isKo ? `대상 등급: ${tier.ko}` : `Target: ${tier.en}`,
    );
  };

  // 상단 퀵 적 수치 필드 (실제 존재하는 옵션만 노출)
  const quickEnemyFields = useMemo(() => {
    const out: Array<{
      opt: ConfigOptionEntry;
      shortKo: string;
      shortEn: string;
      accent?: string;
      step?: number;
    }> = [];
    const pushIf = (
      varName: string,
      shortKo: string,
      shortEn: string,
      opts?: { accent?: string; step?: number; requireVisible?: boolean },
    ) => {
      const found = enrichedOptions.find((e) => e.opt.var === varName);
      if (!found) return;
      if (opts?.requireVisible && hasNativeVisibility && !found.isVisibleNative) return;
      out.push({
        opt: found.opt,
        shortKo,
        shortEn,
        accent: opts?.accent,
        step: opts?.step,
      });
    };
    pushIf("enemyLevel", "적 레벨", "Enemy Lv", { step: 1 });
    if (state.game === "poe2") {
      pushIf("enemyDistance", "거리", "Dist", { step: 5 });
    } else {
      pushIf("meleeDistance", "근접 거리", "Melee Dist", { step: 5, requireVisible: true });
      pushIf("projectileDistance", "투사체 거리", "Proj Dist", { step: 5, requireVisible: true });
    }
    pushIf("enemyFireResist", "화염 저항", "Fire Res", { accent: "var(--fire)", step: 5 });
    pushIf("enemyColdResist", "냉기 저항", "Cold Res", { accent: "var(--cold)", step: 5 });
    pushIf("enemyLightningResist", "번개 저항", "Light Res", {
      accent: "var(--lightning)",
      step: 5,
    });
    pushIf("enemyChaosResist", "카오스 저항", "Chaos Res", { accent: "var(--chaos)", step: 5 });
    pushIf("enemyArmour", "적 방어도", "Armour", { step: 500 });
    return out;
  }, [enrichedOptions, hasNativeVisibility, state.game]);

  // 커스텀 모드 문법 검사(읽기 전용) & 저장 (기존 블록 제목의 공백·빈 문자열 원형 보존)
  const normalizedDraftBlocks = () =>
    draftBlocks.map((b, index) => ({
      index,
      title: b.title,
      enabled: b.enabled,
      text: b.text,
    }));

  const handleValidateCustomMods = async () => {
    setValidatingCustom(true);
    setCustomModValidOk(false);
    try {
      const res = await api.validateCustomMods(state.sessionId, {
        customModsBlocks: normalizedDraftBlocks(),
      });
      setCustomModErrors(res.lines ?? []);
      setCustomModValidOk(res.valid);
    } catch (err) {
      const parsed = parseCustomModErrors(err);
      if (parsed.length > 0) {
        setCustomModErrors(parsed);
      } else {
        setCustomModErrors([
          {
            blockIndex: 0,
            lineNumber: 1,
            text: err instanceof Error ? err.message : String(err),
          },
        ]);
      }
    } finally {
      setValidatingCustom(false);
    }
  };

  const handleSaveCustomMods = async () => {
    setSavingCustom(true);
    setCustomModErrors([]);
    setCustomModValidOk(false);
    try {
      await applyConfigWithDelta(
        {
          customModsBlocks: normalizedDraftBlocks(),
          silentError: true,
        },
        t("커스텀 모드 적용", "Custom Modifiers Saved"),
      );
      setCustomModValidOk(true);
    } catch (err) {
      const parsed = parseCustomModErrors(err);
      if (parsed.length > 0) {
        setCustomModErrors(parsed);
      } else {
        setCustomModErrors([
          {
            blockIndex: 0,
            lineNumber: 1,
            text: err instanceof Error ? err.message : String(err),
          },
        ]);
      }
    } finally {
      setSavingCustom(false);
    }
  };

  const conditionChecks = state.config.conditionChecks ?? [];

  const renderOptionRow = (item: (typeof enrichedOptions)[number]) => {
    const { opt, resolved, isDisabledNative, isModified, isVisibleNative, sharedVar } = item;
    const effVal = getEffectiveValue(opt);
    const placeholderRaw =
      placeholders[opt.var] !== undefined && placeholders[opt.var] !== null
        ? placeholders[opt.var]
        : opt.default;
    const placeholderStr =
      placeholderRaw !== undefined && placeholderRaw !== null
        ? String(placeholderRaw)
        : t("기본", "Default");
    const unitHint = getOptionUnitHint(
      opt,
      effVal,
      placeholders[opt.var],
      state.game,
      isKo,
    );
    const hasTooltip = Boolean(resolved.tooltip || opt.hasDynamicTooltip);
    const tooltipOpen = openTooltipId === resolved.rowId;
    const defaultBool = Boolean(opt.default ?? false);

    return (
      <div
        key={resolved.rowId}
        className={`cfg-option-row ${isModified ? "is-modified" : ""} ${isDisabledNative ? "is-disabled" : ""} ${!isVisibleNative ? "is-hidden-opt" : ""}`}
      >
        <div className="cfg-option-left">
          <div className="cfg-option-title-line">
            <span className="cfg-option-label" title={`${resolved.labelEn} (${opt.var})`}>
              {resolved.label}
            </span>
            {sharedVar && (
              <span
                className="cfg-mini-badge is-shared"
                title={t(
                  `동일 저장 키(${opt.var})를 공유하는 옵션입니다.`,
                  `Shares storage key (${opt.var}) with another row.`,
                )}
              >
                {t("공유 키", "Shared")}
              </span>
            )}
            {isDisabledNative && (
              <span
                className="cfg-mini-badge is-locked"
                title={t(
                  "현재 상위 프리셋(예: 보스 스킬)에 의해 자동 잠금된 항목입니다.",
                  "Locked by another active preset (e.g. Boss Skill).",
                )}
              >
                <Lock size={9} /> {t("잠금", "Locked")}
              </span>
            )}
            {!isVisibleNative && (
              <span
                className="cfg-mini-badge is-hidden"
                title={t(
                  "현재 빌드에 직접 참조되지 않아 기본 화면에서는 숨겨진 옵션입니다.",
                  "Hidden by native PoB visibility for this build.",
                )}
              >
                {t("숨김", "Hidden")}
              </span>
            )}
          </div>

          <div className="cfg-option-tools">
            {hasTooltip && (
              <div className="cfg-tooltip-anchor">
                <button
                  type="button"
                  className={`cfg-help-btn ${tooltipOpen ? "active" : ""}`}
                  aria-label={t("설명 보기", "Show tooltip")}
                  aria-expanded={tooltipOpen}
                  onClick={(e) => {
                    e.stopPropagation();
                    setOpenTooltipId((prev) =>
                      prev === resolved.rowId ? null : resolved.rowId,
                    );
                  }}
                >
                  <HelpCircle size={12} />
                </button>
                {tooltipOpen && (
                  <ConfigOptionTooltipPopover
                    game={state.game}
                    sessionId={state.sessionId}
                    rowId={resolved.rowId}
                    opt={opt}
                    label={resolved.label}
                    labelEn={resolved.labelEn}
                    tooltip={resolved.tooltip}
                    tooltipEn={resolved.tooltipEn}
                    tooltipSource={resolved.tooltipSource}
                    isKo={isKo}
                    onClose={() => setOpenTooltipId(null)}
                  />
                )}
              </div>
            )}

            {isModified && !isDisabledNative && (
              <button
                type="button"
                className="cfg-reset-one-btn"
                disabled={busy}
                title={t("기본값으로 복원", "Restore default")}
                onClick={() =>
                  void applyConfigWithDelta({ values: { [opt.var]: null } }, resolved.label)
                }
              >
                <RotateCcw size={11} />
              </button>
            )}
          </div>
        </div>

        <div className="cfg-option-ctrl">
          {opt.type === "check" ? (
            <button
              type="button"
              role="switch"
              aria-checked={Boolean(effVal)}
              disabled={busy || isDisabledNative}
              className={`cfg-switch ${Boolean(effVal) ? "is-on" : ""}`}
              onClick={() => {
                const nextChecked = !Boolean(effVal);
                // default가 true인 항목(예: PoE2 Act 1: Clearfell)은 해제 시 false를 명시 전송
                const payloadVal = nextChecked === defaultBool ? null : nextChecked;
                void applyConfigWithDelta({ values: { [opt.var]: payloadVal } }, resolved.label);
              }}
            >
              <span className="cfg-switch-thumb" />
            </button>
          ) : opt.type === "list" && resolved.choices.length > 0 ? (
            <select
              className="cfg-select"
              value={effVal === undefined || effVal === null ? "" : String(effVal)}
              disabled={busy || isDisabledNative}
              onChange={(e) => {
                const rawVal = e.target.value;
                if (rawVal === "") {
                  void applyConfigWithDelta({ values: { [opt.var]: null } }, resolved.label);
                  return;
                }
                const matched = resolved.choices.find((c) => String(c.value) === rawVal);
                const typedVal = matched ? matched.value : rawVal;
                const isDefaultVal =
                  opt.default !== undefined &&
                  opt.default !== null &&
                  String(typedVal) === String(opt.default);
                void applyConfigWithDelta(
                  { values: { [opt.var]: isDefaultVal ? null : typedVal } },
                  resolved.label,
                );
              }}
            >
              {(opt.default === undefined || opt.default === null) && (
                <option value="">{t("(기본값)", "(Default)")}</option>
              )}
              {resolved.choices.map((c) => {
                const isDef =
                  opt.default !== undefined &&
                  opt.default !== null &&
                  String(c.value) === String(opt.default);
                return (
                  <option key={String(c.value)} value={String(c.value)}>
                    {c.label}
                    {isDef ? (isKo ? " (기본)" : " (Default)") : ""}
                  </option>
                );
              })}
            </select>
          ) : opt.type === "text" ? (
            <input
              className="cfg-text-input"
              defaultValue={effVal === undefined || effVal === null ? "" : String(effVal)}
              key={`${resolved.rowId}:${String(effVal ?? "")}`}
              placeholder={placeholderStr}
              disabled={busy || isDisabledNative}
              onBlur={(e) => {
                const next = e.target.value.trim();
                const curStr = effVal === undefined || effVal === null ? "" : String(effVal);
                if (next === curStr) return;
                void applyConfigWithDelta(
                  { values: { [opt.var]: next === "" ? null : next } },
                  resolved.label,
                );
              }}
            />
          ) : (
            <NumericStepperInput
              value={opt.var in changedMap ? changedMap[opt.var] : effVal}
              placeholder={placeholderStr}
              unitHint={unitHint}
              type={opt.type}
              step={opt.var === "enemyDistance" ? 5 : 1}
              disabled={busy || isDisabledNative}
              onCommit={(val) =>
                void applyConfigWithDelta({ values: { [opt.var]: val } }, resolved.label)
              }
            />
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="cfg-page">
      {/* 실시간 DPS / Total EHP 변화량 토스트 */}
      {deltaToast && (
        <div className="cfg-delta-toast" role="status" aria-live="polite">
          <div className="cfg-delta-toast-main">
            <span className="cfg-delta-tag">{deltaToast.label}</span>
            {(() => {
              const dpsD = formatDeltaSummary(deltaToast.dpsBefore, deltaToast.dpsAfter);
              const ehpD = formatDeltaSummary(deltaToast.ehpBefore, deltaToast.ehpAfter);
              return (
                <div className="cfg-delta-metrics">
                  {dpsD.dir !== "flat" && (
                    <span className={`cfg-delta-pill is-${dpsD.dir}`}>
                      {dpsD.dir === "up" ? <TrendingUp size={12} /> : <TrendingDown size={12} />}
                      <span>{deltaToast.dpsLabel}</span>
                      <strong>{dpsD.text}</strong>
                    </span>
                  )}
                  {ehpD.dir !== "flat" && (
                    <span className={`cfg-delta-pill is-${ehpD.dir}`}>
                      {ehpD.dir === "up" ? <TrendingUp size={12} /> : <TrendingDown size={12} />}
                      <span>Total EHP</span>
                      <strong>{ehpD.text}</strong>
                    </span>
                  )}
                </div>
              );
            })()}
          </div>
          <button
            type="button"
            className="cfg-tooltip-close"
            aria-label={t("닫기", "Dismiss")}
            onClick={() => setDeltaToast(null)}
          >
            <X size={13} />
          </button>
        </div>
      )}

      {/* ① 상단 전투 시나리오 바 (대상 등급 · 정직한 전투 · 범위별 초기화 + 핵심 적 수치 퀵 바) */}
      <section className="cfg-scenario-bar">
        <div className="cfg-scenario-row-top">
          <div className="cfg-scenario-group">
            <span className="cfg-scenario-label">
              <Crosshair size={13} color="var(--gold)" />
              {t("대상 등급", "Target Tier")}
            </span>
            <div className="cfg-tier-seg" role="group" aria-label={t("대상 등급", "Target Tier")}>
              {TARGET_TIERS.filter((tier) => availableTierVals.has(tier.val)).map((tier) => {
                const active = activeBossTier === tier.val;
                return (
                  <button
                    key={tier.val}
                    type="button"
                    disabled={busy}
                    className={`cfg-tier-btn ${active ? "active" : ""}`}
                    aria-pressed={active}
                    onClick={() => handleSelectTier(tier)}
                  >
                    {isKo ? tier.ko : tier.en}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="cfg-scenario-group">
            <button
              type="button"
              disabled={busy}
              className={`cfg-honest-toggle ${isHonestActive ? "is-active" : ""}`}
              title={t(
                "최근 피격 상태를 가정하고 막기 시 회복으로 인한 과장된 EHP를 제외합니다.",
                "Assumes recent hits and excludes recovery on block from EHP.",
              )}
              onClick={handleToggleHonest}
            >
              <Shield size={13} />
              <span>{t("정직한 전투", "Honest Combat")}</span>
              <span className="cfg-honest-pill">{isHonestActive ? "ON" : "OFF"}</span>
            </button>
          </div>

          <div className="cfg-scenario-actions">
            <PresetControls scope="config" presets={state.presets} busy={Boolean(busy)}
              onSelect={onSelectPreset} onManage={onOpenPresetManager} />
            {(!onSelectPreset || (state.presets?.configSets.length ?? 0) < 2) && state.config.activeSetTitle && (
              <span className="cfg-set-badge" title={t("현재 활성 PoB 설정 세트", "Active PoB Configuration Set")}>
                {t("세트", "Set")}: {state.config.activeSetTitle}
              </span>
            )}
            <button
              type="button"
              disabled={busy || changedSplit.combat.length === 0}
              className="cfg-action-btn"
              title={
                state.game === "poe2"
                  ? t(
                      "전투 설정만 PoB 기본값으로 초기화합니다 (퀘스트 보상은 유지됩니다).",
                      "Reset combat options only (Quest Rewards are preserved).",
                    )
                  : t("변경된 전투 설정을 PoB 기본값으로 복원합니다.", "Reset combat options to defaults.")
              }
              onClick={() =>
                void applyConfigWithDelta(
                  { preset: "reset_combat" },
                  t("전투 설정 초기화", "Combat Config Reset"),
                )
              }
            >
              <RotateCcw size={12} />
              <span>
                {state.game === "poe2"
                  ? t("전투 설정 초기화", "Reset Combat")
                  : t("설정 초기화", "Reset Config")}
              </span>
            </button>
            {state.game === "poe2" && changedSplit.quest.length > 0 && (
              <button
                type="button"
                disabled={busy}
                className="cfg-action-btn is-subtle"
                title={t(
                  "퀘스트 보상을 포함한 모든 설정을 기본값으로 초기화합니다.",
                  "Reset ALL options including Quest Rewards.",
                )}
                onClick={() =>
                  void applyConfigWithDelta(
                    { preset: "reset" },
                    t("퀘스트 포함 전체 초기화", "Full Reset"),
                  )
                }
              >
                {t("전체 초기화", "Reset All")}
              </button>
            )}
          </div>
        </div>

        {/* 핵심 적 수치 퀵 입력 & PoB 자동 기준(placeholder) 표시 */}
        {quickEnemyFields.length > 0 && (
          <div className="cfg-enemy-quick-strip">
            <div className="cfg-enemy-quick-grid">
              {quickEnemyFields.map(({ opt, shortKo, shortEn, accent, step }) => {
                const effVal = opt.var in changedMap ? changedMap[opt.var] : undefined;
                const ph =
                  placeholders[opt.var] !== undefined && placeholders[opt.var] !== null
                    ? String(placeholders[opt.var])
                    : opt.default !== undefined && opt.default !== null
                      ? String(opt.default)
                      : "-";
                const unitHint =
                  opt.var === "enemyDistance" && state.game === "poe2"
                    ? getOptionUnitHint(opt, getEffectiveValue(opt), placeholders[opt.var], state.game, isKo)
                    : null;
                const isModified = opt.var in changedMap;
                return (
                  <div
                    key={opt.var}
                    className={`cfg-quick-cell ${isModified ? "is-modified" : ""}`}
                    title={
                      isKo
                        ? `${shortKo} (PoB 자동 기준: ${ph})`
                        : `${shortEn} (PoB baseline: ${ph})`
                    }
                  >
                    <span className="cfg-quick-k" style={accent ? { color: accent } : undefined}>
                      {isKo ? shortKo : shortEn}
                    </span>
                    <NumericStepperInput
                      value={effVal}
                      placeholder={ph}
                      unitHint={unitHint}
                      type={opt.type}
                      step={step}
                      disabled={busy}
                      compact
                      onCommit={(val) =>
                        void applyConfigWithDelta(
                          { values: { [opt.var]: val } },
                          isKo ? shortKo : shortEn,
                        )
                      }
                    />
                  </div>
                );
              })}
            </div>
            <span className="cfg-enemy-quick-note">
              {t(
                "흐린 숫자는 대상 등급에 따른 PoB 기본 적 수치(디버프·관통 적용 전)입니다.",
                "Dim values are PoB baseline enemy stats before debuffs & penetration.",
              )}
            </span>
          </div>
        )}
      </section>

      {/* ② 확인할 전투 가정 배너 (엔진이 감지한 빌드 연관 미체크 조건) */}
      {conditionChecks.length > 0 && (
        <section className="cfg-checks-banner">
          <div className="cfg-checks-head">
            <button
              type="button"
              className="cfg-checks-toggle"
              onClick={() => setChecksCollapsed((v) => !v)}
            >
              {checksCollapsed ? <ChevronRight size={14} /> : <ChevronDown size={14} />}
              <Sparkles size={13} color="var(--gold-bright)" />
              <strong>
                {t(
                  `확인할 전투 가정 (${conditionChecks.length}건)`,
                  `Combat Assumptions to Review (${conditionChecks.length})`,
                )}
              </strong>
              <span className="cfg-checks-sub">
                {t(
                  "현재 빌드가 참조하지만 미체크된 조건입니다. 실제 플레이 상황에 해당하는 항목만 켜세요.",
                  "Referenced by your build but currently unchecked. Enable only what applies in practice.",
                )}
              </span>
            </button>
          </div>

          {!checksCollapsed && (
            <div className="cfg-checks-list">
              {conditionChecks.map((chk) => {
                const matchedOpt = optionByVar.get(chk.var);
                const koLabel = matchedOpt
                  ? resolveOptionText(matchedOpt, configPack, isKo).label
                  : chk.label;
                const sur = chk.surrounded;
                return (
                  <div key={chk.var} className="cfg-check-chip">
                    <div className="cfg-check-chip-info">
                      <span className="cfg-check-chip-title">{koLabel}</span>
                      {sur && (
                        <span className="cfg-check-chip-meta">
                          {t(
                            `최소 적 ${sur.minimum_enemies ?? "?"}마리${sur.radius_metres ? ` · 반경 ${sur.radius_metres.toFixed(1)}m` : ""}${sur.sources?.length ? ` · 근거: ${sur.sources.slice(0, 3).join(", ")}` : ""}`,
                            `Min ${sur.minimum_enemies ?? "?"} enemies${sur.radius_metres ? ` · ${sur.radius_metres.toFixed(1)}m` : ""}${sur.sources?.length ? ` · ${sur.sources.slice(0, 3).join(", ")}` : ""}`,
                          )}
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      className="cfg-check-apply-btn"
                      disabled={busy}
                      onClick={() =>
                        void applyConfigWithDelta({ values: { [chk.var]: true } }, koLabel)
                      }
                    >
                      <Check size={12} /> {t("켜기", "Enable")}
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* ③ 본문 3단 워크벤치: 좌측 섹션 네비 · 중앙 2열 옵션 카드 · 우측 변경 요약 & 커스텀 모드 */}
      <div className="cfg-studio-layout">
        {/* 좌측 탐색 & 검색 레일 */}
        <aside className="cfg-nav-rail">
          <div className="cfg-search-box">
            <Search size={13} className="cfg-search-icon" />
            <input
              className="cfg-search-input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t(
                "한·영 검색 (포위, 감전, 보스, Shock...)",
                "Search KOR / EN options...",
              )}
            />
            {query && (
              <button
                type="button"
                className="cfg-search-clear"
                aria-label={t("검색어 지우기", "Clear search")}
                onClick={() => setQuery("")}
              >
                <X size={12} />
              </button>
            )}
          </div>

          {/* 표시 범위 전환: 내 빌드 관련(기본) vs 전체 사전 */}
          <div className="cfg-scope-seg" role="group" aria-label={t("옵션 표시 범위", "Option Scope")}>
            <button
              type="button"
              className={`cfg-scope-btn ${!showAllCatalog ? "active" : ""}`}
              onClick={() => setShowAllCatalog(false)}
              title={t(
                "PoB 네이티브 판정으로 현재 빌드에 해당하는 옵션만 표시합니다.",
                "Show only options applicable to this build via native PoB visibility.",
              )}
            >
              <Eye size={12} />
              <span>{t(`내 빌드 (${visibleCount})`, `Relevant (${visibleCount})`)}</span>
            </button>
            <button
              type="button"
              className={`cfg-scope-btn ${showAllCatalog ? "active" : ""}`}
              onClick={() => setShowAllCatalog(true)}
              title={t(
                "숨겨진 옵션을 포함한 모든 PoB 설정 항목을 탐색합니다.",
                "Browse all PoB options including hidden ones.",
              )}
            >
              <EyeOff size={12} />
              <span>{t(`전체 (${allOptions.length})`, `All (${allOptions.length})`)}</span>
            </button>
          </div>

          <nav className="cfg-nav-list" aria-label={t("전투 설정 섹션", "Config Sections")}>
            <button
              type="button"
              className={`cfg-nav-item ${selectedSection === "__all__" ? "active" : ""}`}
              aria-pressed={selectedSection === "__all__"}
              onClick={() => setSelectedSection("__all__")}
            >
              <span>{t("전체 보기", "All Sections")}</span>
              <span className="cfg-nav-count">
                {showAllCatalog ? allOptions.length : visibleCount}
              </span>
            </button>

            <button
              type="button"
              className={`cfg-nav-item ${selectedSection === "__changed__" ? "active" : ""}`}
              aria-pressed={selectedSection === "__changed__"}
              onClick={() => setSelectedSection("__changed__")}
            >
              <span>{t("변경됨", "Modified")}</span>
              <span
                className={`cfg-nav-count ${activeOverrideCount > 0 ? "is-gold" : ""}`}
              >
                {activeOverrideCount}
              </span>
            </button>

            <div className="cfg-nav-divider">{t("전투 · 적 설정", "Combat & Enemy")}</div>

            {combatSections.map((sec) => {
              const count = showAllCatalog ? sec.total : sec.visible;
              if (count === 0 && selectedSection !== sec.section) return null;
              return (
                <button
                  key={sec.section}
                  type="button"
                  className={`cfg-nav-item ${selectedSection === sec.section ? "active" : ""}`}
                  aria-pressed={selectedSection === sec.section}
                  onClick={() => setSelectedSection(sec.section)}
                >
                  <span className="cfg-nav-label">
                    {resolveSectionLabel(sec.section, configPack, isKo)}
                  </span>
                  <span className="cfg-nav-badges">
                    {sec.modified > 0 && (
                      <span className="cfg-nav-mod-dot" title={t(`변경 ${sec.modified}건`, `${sec.modified} modified`)}>
                        {sec.modified}
                      </span>
                    )}
                    <span className="cfg-nav-count">{count}</span>
                  </span>
                </button>
              );
            })}

            {questSectionStat && (
              <>
                <div className="cfg-nav-divider">{t("캐릭터 진행", "Character Progression")}</div>
                <button
                  type="button"
                  className={`cfg-nav-item is-quest ${selectedSection === QUEST_REWARDS_SECTION ? "active" : ""}`}
                  aria-pressed={selectedSection === QUEST_REWARDS_SECTION}
                  onClick={() => setSelectedSection(QUEST_REWARDS_SECTION)}
                >
                  <span className="cfg-nav-label">
                    {resolveSectionLabel(QUEST_REWARDS_SECTION, configPack, isKo)}
                  </span>
                  <span className="cfg-nav-badges">
                    {questSectionStat.modified > 0 && (
                      <span className="cfg-nav-mod-dot">{questSectionStat.modified}</span>
                    )}
                    <span className="cfg-nav-count">
                      {showAllCatalog ? questSectionStat.total : questSectionStat.visible}
                    </span>
                  </span>
                </button>
              </>
            )}

            {isPoe2 && onOpenPassiveTree && (
              <>
                <div className="cfg-nav-divider">{t("캐릭터 진행", "Character Progression")}</div>
                <button
                  type="button"
                  className="cfg-nav-item is-quest"
                  title={t(
                    "PoE 2 영구 퀘스트 보상 19종은 패시브 트리 중앙 어센던시 테두리에서 설정합니다.",
                    "Configure all 19 PoE 2 permanent quest rewards around the central Ascendancy ring on the Passive Tree.",
                  )}
                  onClick={onOpenPassiveTree}
                >
                  <span className="cfg-nav-label">
                    {t("퀘스트 보상 (트리 링)", "Quest Rewards (Tree)")}
                  </span>
                  <span className="cfg-nav-badges">
                    <ChevronRight size={13} />
                  </span>
                </button>
              </>
            )}
          </nav>
        </aside>

        {/* 중앙: 섹션별 2열 카드 영역 */}
        <section className="cfg-cards-col">
          {/* 숨겨진 수동 변경 항목 알림 (기본 보기에서도 절대 놓치지 않게) */}
          {!showAllCatalog &&
            selectedSection !== "__changed__" &&
            !query.trim() &&
            hiddenModifiedItems.length > 0 && (
              <div className="cfg-hidden-mod-strip">
                <div className="cfg-hidden-mod-text">
                  <AlertTriangle size={13} color="var(--warn)" />
                  <span>
                    {t(
                      `현재 빌드에서 숨겨진 옵션 중 수동 변경된 항목이 ${hiddenModifiedItems.length}건 있습니다.`,
                      `${hiddenModifiedItems.length} manually modified option(s) are currently hidden by PoB visibility.`,
                    )}
                  </span>
                </div>
                <button
                  type="button"
                  className="cfg-tooltip-btn"
                  onClick={() => setSelectedSection("__changed__")}
                >
                  {t("변경됨 탭에서 확인", "Inspect in Modified")}
                </button>
              </div>
            )}

          {groupedSections.length === 0 ? (
            <div className="cfg-empty-box">
              <p>
                {query.trim()
                  ? t(
                      `"${query.trim()}"에 일치하는 설정 항목이 없습니다.`,
                      `No configuration options match "${query.trim()}".`,
                    )
                  : selectedSection === "__changed__"
                    ? t(
                        "현재 기본값에서 변경된 설정이 없습니다.",
                        "No options have been modified from defaults.",
                      )
                    : t("표시할 설정 항목이 없습니다.", "No options to display.")}
              </p>
              {!showAllCatalog && query.trim() === "" && selectedSection !== "__changed__" && (
                <button
                  type="button"
                  className="cfg-action-btn"
                  onClick={() => setShowAllCatalog(true)}
                >
                  {t("전체 옵션 사전 보기", "Show All Options")}
                </button>
              )}
            </div>
          ) : (
            groupedSections.map((group) => {
              const isCollapsed = Boolean(collapsedSections[group.section]);
              const isQuest = group.section === QUEST_REWARDS_SECTION;
              return (
                <article
                  key={group.section}
                  className={`cfg-section-card ${isQuest ? "is-quest-card" : ""}`}
                >
                  <header
                    className="cfg-section-head"
                    onClick={() =>
                      setCollapsedSections((prev) => ({
                        ...prev,
                        [group.section]: !prev[group.section],
                      }))
                    }
                  >
                    <div className="cfg-section-title-wrap">
                      {isCollapsed ? <ChevronRight size={14} /> : <ChevronDown size={14} />}
                      <h3 className="cfg-section-title">
                        {resolveSectionLabel(group.section, configPack, isKo)}
                      </h3>
                      {isKo && (
                        <span className="cfg-section-en">{group.section}</span>
                      )}
                      {isQuest && (
                        <span className="cfg-quest-pill">
                          {t("전투 초기화 시 보호됨", "Protected on combat reset")}
                        </span>
                      )}
                    </div>
                    <div className="cfg-section-counts">
                      {group.modifiedCount > 0 && (
                        <span className="cfg-sec-mod-badge">
                          {t(`변경 ${group.modifiedCount}`, `${group.modifiedCount} changed`)}
                        </span>
                      )}
                      <span className="cfg-sec-total-badge">{group.items.length}</span>
                    </div>
                  </header>

                  {!isCollapsed && (
                    <div className="cfg-section-body">
                      {group.subGroups.map((sg, sIdx) => (
                        <div key={`${sg.subSection ?? "__root__"}:${sIdx}`} className="cfg-subgroup">
                          {sg.subSection && (
                            <div className="cfg-subhead">
                              <span>
                                {resolveSubSectionLabel(
                                  sg.subSection,
                                  configPack,
                                  isKo,
                                  (name) => translateGem(state.game, name),
                                )}
                              </span>
                              {isKo && (
                                <span className="cfg-subhead-en">{sg.subSection}</span>
                              )}
                            </div>
                          )}
                          <div className="cfg-option-grid">
                            {sg.items.map((item) => renderOptionRow(item))}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </article>
              );
            })
          )}
        </section>

        {/* 우측: 적용 중인 변경 요약 + 다중 블록 커스텀 모드 편집기 */}
        <aside className="cfg-side-rail">
          {/* 적용 중인 변경 요약 카드 */}
          <div className="cfg-side-card">
            <div className="cfg-side-card-head">
              <h4>
                {t(
                  `적용 중인 변경 (${activeOverrideCount})`,
                  `Active Overrides (${activeOverrideCount})`,
                )}
              </h4>
              {changedSplit.combat.length > 0 && (
                <button
                  type="button"
                  className="cfg-tooltip-btn"
                  disabled={busy}
                  onClick={() =>
                    void applyConfigWithDelta(
                      { preset: "reset_combat" },
                      t("전투 변경 일괄 해제", "Cleared Combat Overrides"),
                    )
                  }
                >
                  <RotateCcw size={11} /> {t("전투 해제", "Clear")}
                </button>
              )}
            </div>

            {activeOverrideCount === 0 ? (
              <div className="cfg-side-empty">
                {t(
                  "모든 항목이 PoB 기본값으로 계산되고 있습니다.",
                  "All options are using PoB defaults.",
                )}
              </div>
            ) : (
              <div className="cfg-override-groups">
                {changedSplit.combat.length > 0 && (
                  <div className="cfg-override-group">
                    {changedSplit.quest.length > 0 && (
                      <div className="cfg-override-subtitle">
                        {t(`전투 설정 (${changedSplit.combat.length})`, `Combat (${changedSplit.combat.length})`)}
                      </div>
                    )}
                    <div className="override-chip-wrap">
                      {changedSplit.combat.map(([k, v, opt]) => {
                        const label = opt
                          ? resolveOptionText(opt, configPack, isKo).label
                          : k;
                        const valText = formatConfigValueDisplay(
                          opt,
                          v,
                          configPack,
                          isKo,
                          state.game,
                        );
                        return (
                          <span key={k} className="override-chip" title={`${k} = ${String(v)}`}>
                            <span className="k">{label}</span>
                            <strong className="v">{valText}</strong>
                            <button
                              type="button"
                              disabled={busy}
                              className="override-chip-x"
                              title={t("기본값으로 복원", "Restore default")}
                              onClick={() =>
                                void applyConfigWithDelta({ values: { [k]: null } }, label)
                              }
                            >
                              <X size={11} />
                            </button>
                          </span>
                        );
                      })}
                    </div>
                  </div>
                )}

                {changedSplit.quest.length > 0 && (
                  <div className="cfg-override-group">
                    <div className="cfg-override-subtitle is-quest">
                      {t(
                        `퀘스트 보상 변경 (${changedSplit.quest.length})`,
                        `Quest Rewards (${changedSplit.quest.length})`,
                      )}
                    </div>
                    <div className="override-chip-wrap">
                      {changedSplit.quest.map(([k, v, opt]) => {
                        const label = opt
                          ? resolveOptionText(opt, configPack, isKo).label
                          : k;
                        const valText = formatConfigValueDisplay(
                          opt,
                          v,
                          configPack,
                          isKo,
                          state.game,
                        );
                        return (
                          <span
                            key={k}
                            className="override-chip is-quest"
                            title={`${k} = ${String(v)}`}
                          >
                            <span className="k">{label}</span>
                            <strong className="v">{valText}</strong>
                            <button
                              type="button"
                              disabled={busy}
                              className="override-chip-x"
                              title={t("기본값으로 복원", "Restore default")}
                              onClick={() =>
                                void applyConfigWithDelta({ values: { [k]: null } }, label)
                              }
                            >
                              <X size={11} />
                            </button>
                          </span>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* 커스텀 모드 다중 블록 보존 편집기 */}
          <div className="cfg-side-card">
            <div className="cfg-side-card-head">
              <h4>{t("커스텀 모드 (Custom Modifiers)", "Custom Modifiers")}</h4>
              <button
                type="button"
                className="cfg-tooltip-btn"
                disabled={busy || savingCustom}
                onClick={() => {
                  setDraftBlocks((prev) => [
                    ...prev,
                    {
                      index: prev.length,
                      title: `Custom ${prev.length + 1}`,
                      enabled: true,
                      text: "",
                    },
                  ]);
                  setCustomModValidOk(false);
                }}
              >
                <Plus size={11} /> {t("블록 추가", "Add Block")}
              </button>
            </div>

            <div className="cfg-custom-blocks">
              {draftBlocks.map((blk, bIdx) => {
                const blkErrors = customModErrors.filter(
                  (e) => (e.blockIndex ?? 0) === bIdx,
                );
                return (
                  <div
                    key={bIdx}
                    className={`cfg-custom-block ${!blk.enabled ? "is-muted" : ""} ${blkErrors.length > 0 ? "has-error" : ""}`}
                  >
                    <div className="cfg-custom-block-head">
                      <button
                        type="button"
                        role="switch"
                        aria-checked={blk.enabled}
                        className={`cfg-switch is-sm ${blk.enabled ? "is-on" : ""}`}
                        title={
                          blk.enabled
                            ? t("블록 비활성화", "Disable block")
                            : t("블록 활성화", "Enable block")
                        }
                        onClick={() => {
                          setDraftBlocks((prev) =>
                            prev.map((x, i) =>
                              i === bIdx ? { ...x, enabled: !x.enabled } : x,
                            ),
                          );
                          setCustomModValidOk(false);
                        }}
                      >
                        <span className="cfg-switch-thumb" />
                      </button>

                      <input
                        className="cfg-custom-title-input"
                        value={blk.title}
                        maxLength={48}
                        placeholder={t("블록 이름", "Block title")}
                        onChange={(e) => {
                          const title = e.target.value;
                          setDraftBlocks((prev) =>
                            prev.map((x, i) => (i === bIdx ? { ...x, title } : x)),
                          );
                        }}
                      />

                      {draftBlocks.length > 1 && (
                        <button
                          type="button"
                          className="cfg-block-del-btn"
                          title={t("블록 삭제", "Remove block")}
                          onClick={() => {
                            setDraftBlocks((prev) => prev.filter((_, i) => i !== bIdx));
                            setCustomModErrors((prev) =>
                              prev.filter((e) => (e.blockIndex ?? 0) !== bIdx),
                            );
                          }}
                        >
                          <Trash2 size={12} />
                        </button>
                      )}
                    </div>

                    <textarea
                      className="cfg-custom-textarea"
                      rows={draftBlocks.length > 1 ? 5 : 7}
                      spellCheck={false}
                      value={blk.text}
                      placeholder={t(
                        "영문 PoB 모드 문구 (줄바꿈 구분, 예: +30% to Fire Resistance)",
                        "Enter PoB modifier lines (one per line, e.g. +30% to Fire Resistance)",
                      )}
                      onChange={(e) => {
                        const text = e.target.value;
                        setDraftBlocks((prev) =>
                          prev.map((x, i) => (i === bIdx ? { ...x, text } : x)),
                        );
                        setCustomModErrors((prev) =>
                          prev.filter((er) => (er.blockIndex ?? 0) !== bIdx),
                        );
                        setCustomModValidOk(false);
                      }}
                    />

                    {blkErrors.length > 0 && (
                      <div className="cfg-custom-error-box">
                        <div className="cfg-custom-error-title">
                          <AlertTriangle size={12} />
                          <span>
                            {t(
                              `PoB가 해석할 수 없는 문장 ${blkErrors.length}건`,
                              `${blkErrors.length} unparsed modifier line(s)`,
                            )}
                          </span>
                        </div>
                        {blkErrors.map((er, i) => (
                          <div key={i} className="cfg-custom-error-line">
                            <span className="ln">L{er.lineNumber}</span>
                            <code>{er.text}</code>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            <div className="cfg-custom-footer">
              <div className="cfg-custom-status">
                {customModValidOk && customModErrors.length === 0 && (
                  <span className="cfg-valid-ok">
                    <CheckCircle2 size={12} /> {t("문법 확인됨", "Valid")}
                  </span>
                )}
                {customDirty && !customModValidOk && (
                  <span className="cfg-dirty-hint">
                    {t("저장되지 않은 변경 있음", "Unsaved changes")}
                  </span>
                )}
              </div>
              <div className="cfg-custom-btns">
                <button
                  type="button"
                  className="cfg-action-btn"
                  disabled={busy || validatingCustom || savingCustom}
                  onClick={() => void handleValidateCustomMods()}
                >
                  {validatingCustom ? <Loader2 size={12} className="spin" /> : null}
                  <span>{t("문법 검사", "Validate")}</span>
                </button>
                <button
                  type="button"
                  className="btn btn-gold btn-sm"
                  disabled={busy || savingCustom || !customDirty}
                  onClick={() => void handleSaveCustomMods()}
                >
                  {savingCustom ? <Loader2 size={12} className="spin" /> : null}
                  <span>{t("커스텀 모드 저장", "Save Modifiers")}</span>
                </button>
              </div>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
};
