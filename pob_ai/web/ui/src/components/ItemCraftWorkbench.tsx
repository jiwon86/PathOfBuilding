// 정식 한국어 장비 제작 작업대:
// - 엔진 craft.affixes(합법성·실시간 툴팁 권위) + DB affixes.json.gz(태그·접사명 메타) + gameI18n 한국어 번역 결합
// - 희귀도(엔진 allowedRarities 기준)·iLvl·접두/접미·티어 교체·롤 슬라이더·명시적 DPS/EHP 미리보기·장착을 한 흐름으로 제공

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ChevronDown,
  ChevronRight,
  Hammer,
  Loader2,
  Plus,
  Search,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { api, formatApiError } from "../api";
import { affixesPath, readAffixes, useDbResource } from "../db/data";
import { formatAffixTagLabel } from "../db/affixTags";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import type {
  BuildState,
  CraftAffixEntry,
  CraftAffixOption,
  CraftAffixesResponse,
  CraftPreviewResponse,
  CraftRarity,
  CraftSpec,
  ItemCompareStats,
  SlotBaseEntry,
} from "../types";
import { PoeItemTooltip, type PlayerRequirementContext } from "./PoeTooltip";
import {
  buildCraftSpec,
  buildDbAffixLookup,
  clampAffixRange,
  clampItemLevel,
  collectAvailableFeaturedTags,
  craftPoolForItemType,
  enrichAndGroupCraftAffixes,
  filterAffixFamilies,
  omitCraftMod,
  resolveAllowedRarities,
  resolveInitialRarity,
  type EnrichedCraftAffix,
} from "./craftWorkbenchHelpers";
import "./ItemCraftWorkbench.css";

interface Props {
  state: BuildState;
  slotName: string;
  slotLabel: string;
  base: SlotBaseEntry;
  initialRarity?: CraftRarity;
  playerContext: PlayerRequirementContext;
  busy: boolean;
  onBack: () => void;
  onEquip: (craft: CraftSpec, expectedRevision?: number) => Promise<void>;
}

interface SelectedAffixRow {
  mod: string;
  range: number;
  type: "Prefix" | "Suffix";
  group: string | null;
  family: string;
  level: number;
  lines: string[];
}

const ILVL_PRESETS = [65, 75, 82, 84, 86] as const;
const FAMILY_PAGE_SIZE = 60;

function fmtNum(n: number): string {
  return Math.round(n).toLocaleString();
}

function fmtSigned(n: number, suffix = ""): string {
  const rounded = Math.round(n);
  if (rounded === 0) return `0${suffix}`;
  return `${rounded > 0 ? "+" : ""}${rounded.toLocaleString()}${suffix}`;
}

function fmtPct(pct: number | null): string {
  if (pct == null || !Number.isFinite(pct) || Math.abs(pct) < 0.05) return "";
  return ` (${pct > 0 ? "+" : ""}${pct.toFixed(1)}%)`;
}

function deltaClass(val: number): string {
  if (Math.round(val) > 0) return "is-pos";
  if (Math.round(val) < 0) return "is-neg";
  return "is-flat";
}

function renderDeltaMetric(
  label: string,
  before: number,
  after: number,
  delta: number,
  opts?: { pct?: number | null; suffix?: string },
) {
  const suffix = opts?.suffix ?? "";
  return (
    <div className={`craft-delta-cell ${deltaClass(delta)}`}>
      <span className="craft-delta-label">{label}</span>
      <strong className="craft-delta-val">
        {fmtSigned(delta, suffix)}
        {opts?.pct !== undefined ? fmtPct(opts.pct) : ""}
      </strong>
      <span className="craft-delta-sub">
        {fmtNum(before)}
        {suffix} → {fmtNum(after)}
        {suffix}
      </span>
    </div>
  );
}

export const ItemCraftWorkbench: React.FC<Props> = ({
  state,
  slotName,
  slotLabel,
  base,
  initialRarity,
  playerContext,
  busy,
  onBack,
  onEquip,
}) => {
  const { isKo, t } = useI18n();
  const { translateItemName, translateStatLine } = useGameI18n();

  const allowedRarities = useMemo(() => resolveAllowedRarities(base), [base]);
  const [rarity, setRarity] = useState<CraftRarity>(() =>
    resolveInitialRarity(base, initialRarity),
  );
  const [itemLevel, setItemLevel] = useState<number>(84);
  const [ilvlInput, setIlvlInput] = useState<string>("84");
  const [itemName, setItemName] = useState<string>("");
  const [committedName, setCommittedName] = useState<string>("");
  const [prefixes, setPrefixes] = useState<SelectedAffixRow[]>([]);
  const [suffixes, setSuffixes] = useState<SelectedAffixRow[]>([]);
  // 롤 슬라이더 드래그 중에는 UI만 즉시 움직이고, 디바운스/확정 시 엔진에 반영한다.
  const [committedRanges, setCommittedRanges] = useState<Record<string, number>>({});
  const liveRangesRef = useRef<Record<string, number>>({});

  // 어픽스 탐색 UI 상태
  const [pickerSide, setPickerSide] = useState<"Prefix" | "Suffix">("Prefix");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedTag, setSelectedTag] = useState<string | null>(null);
  const [expandedFamilies, setExpandedFamilies] = useState<Set<string>>(() => new Set());
  const [visibleFamilyCount, setVisibleFamilyCount] = useState<number>(FAMILY_PAGE_SIZE);

  // 엔진 응답 상태: 반드시 현재 (sessionId, slotName, revision, committedSpecJson) 키에 묶는다.
  const [affixState, setAffixState] = useState<{ key: string; data: CraftAffixesResponse } | null>(null);
  const [loadingAffixes, setLoadingAffixes] = useState(true);
  const [affixError, setAffixError] = useState<string | null>(null);
  const [retryNonce, setRetryNonce] = useState(0);
  const [switchingRarity, setSwitchingRarity] = useState(false);

  // 선택된 접사의 티어 교체 팝오버 상태 (해당 1개 접사만 제외하고 엔진에 재질의)
  const [tierSwapTarget, setTierSwapTarget] = useState<{
    side: "Prefix" | "Suffix";
    mod: string;
    group: string | null;
    family: string;
  } | null>(null);
  const [tierSwapOptions, setTierSwapOptions] = useState<EnrichedCraftAffix[]>([]);
  const [tierSwapLoading, setTierSwapLoading] = useState(false);
  const [tierSwapError, setTierSwapError] = useState<string | null>(null);

  // 명시적 DPS/EHP 미리보기 상태
  const [previewRes, setPreviewRes] = useState<CraftPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [equipping, setEquipping] = useState(false);

  // 서버 세션별 동시 1건(compare_busy 429) 제약을 지키기 위한 직렬 실행 게이트 + 최신 1건 병합 펌프
  const mountedRef = useRef(true);
  const isKoRef = useRef(isKo);
  isKoRef.current = isKo;
  const requestQueueRef = useRef<Promise<void>>(Promise.resolve());
  const desiredAffixRef = useRef<{
    key: string;
    spec: CraftSpec;
    revision: number | undefined;
    nonce: number;
  } | null>(null);
  const affixPumpActiveRef = useRef(false);
  const previewSeqRef = useRef(0);
  const tierSwapSeqRef = useRef(0);
  const raritySeqRef = useRef(0);
  const rangeDebounceRef = useRef<number | null>(null);
  const nameDebounceRef = useRef<number | null>(null);

  const runSerialized = useCallback(<T,>(task: () => Promise<T>): Promise<T> => {
    const run = requestQueueRef.current.then(task, task);
    requestQueueRef.current = run.then(
      () => undefined,
      () => undefined,
    );
    return run;
  }, []);

  // DB 어픽스 메타데이터 로드 (실패해도 엔진 기본 접사 목록만으로 정상 제작 가능)
  const dbAffixesKey = affixesPath(state.game);
  const loadDbAffixes = useCallback(
    (signal: AbortSignal) => readAffixes(state.game, signal),
    [state.game],
  );
  const dbAffixes = useDbResource(dbAffixesKey, loadDbAffixes);

  const pool = useMemo(() => craftPoolForItemType(base.type), [base.type]);
  const dbLookup = useMemo(
    () => buildDbAffixLookup(dbAffixes.data, state.game, pool),
    [dbAffixes.data, state.game, pool],
  );

  const translateLine = useCallback(
    (enLine: string) => (isKo ? translateStatLine(state.game, enLine).text : enLine),
    [isKo, state.game, translateStatLine],
  );

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (rangeDebounceRef.current !== null) {
        window.clearTimeout(rangeDebounceRef.current);
      }
      if (nameDebounceRef.current !== null) {
        window.clearTimeout(nameDebounceRef.current);
      }
    };
  }, []);

  // 탭·검색어·태그가 바뀌면 표시 개수를 초기 페이지 크기로 되돌린다.
  useEffect(() => {
    setVisibleFamilyCount(FAMILY_PAGE_SIZE);
  }, [pickerSide, searchQuery, selectedTag]);

  const currentRevision = state.history?.revision;

  // 희귀 이름 입력은 한글 조합·연속 타이핑 중 API 과호출을 막기 위해 300ms 디바운스한다.
  useEffect(() => {
    if (nameDebounceRef.current !== null) {
      window.clearTimeout(nameDebounceRef.current);
      nameDebounceRef.current = null;
    }
    if (itemName === committedName) return;
    nameDebounceRef.current = window.setTimeout(() => {
      setCommittedName(itemName);
      nameDebounceRef.current = null;
    }, 300);
  }, [itemName, committedName]);

  // 서버 질의용 직렬화 확정 스펙 키: 슬라이더 드래그 중에는 committedRanges가 바뀌지 않으므로
  // 문자열 키가 동일하게 유지되어 220ms 디바운스 전 중복 POST를 완전히 차단한다.
  const committedSpecJson = useMemo(() => {
    const toEntries = (rows: readonly SelectedAffixRow[]): CraftAffixEntry[] =>
      rows.map((r) => ({
        mod: r.mod,
        range: clampAffixRange(committedRanges[r.mod] ?? r.range),
      }));
    return JSON.stringify(
      buildCraftSpec({
        base: base.name,
        rarity,
        itemLevel,
        name: committedName,
        prefixes: toEntries(prefixes),
        suffixes: toEntries(suffixes),
      }),
    );
  }, [base.name, rarity, itemLevel, committedName, prefixes, suffixes, committedRanges]);

  const affixRequestKey = useMemo(
    () => JSON.stringify([state.sessionId, slotName, currentRevision ?? null, committedSpecJson]),
    [state.sessionId, slotName, currentRevision, committedSpecJson],
  );

  // 장착·미리보기 제출 시에는 슬라이더 현재값(최신 range)을 그대로 사용
  const liveSpec = useMemo<CraftSpec>(() => {
    const toEntries = (rows: readonly SelectedAffixRow[]): CraftAffixEntry[] =>
      rows.map((r) => ({ mod: r.mod, range: clampAffixRange(r.range) }));
    return buildCraftSpec({
      base: base.name,
      rarity,
      itemLevel,
      name: itemName,
      prefixes: toEntries(prefixes),
      suffixes: toEntries(suffixes),
    });
  }, [base.name, rarity, itemLevel, itemName, prefixes, suffixes]);

  const specSignature = useMemo(() => JSON.stringify(liveSpec), [liveSpec]);

  // 슬롯·스펙·빌드 리비전이 바뀌면 이전 미리보기 결과와 티어 교체 팝오버를 즉시 폐기한다.
  useEffect(() => {
    previewSeqRef.current += 1;
    tierSwapSeqRef.current += 1;
    setPreviewRes(null);
    setPreviewError(null);
    setPreviewLoading(false);
    setTierSwapTarget(null);
    setTierSwapLoading(false);
  }, [state.sessionId, slotName, currentRevision, specSignature]);

  // 엔진에 현재 확정 스펙의 합법 접사 풀 + 실시간 툴팁을 직렬·최신 병합 방식으로 질의한다.
  useEffect(() => {
    const parsedSpec = JSON.parse(committedSpecJson) as CraftSpec;
    desiredAffixRef.current = {
      key: affixRequestKey,
      spec: parsedSpec,
      revision: currentRevision,
      nonce: retryNonce,
    };
    setLoadingAffixes(true);
    setAffixError(null);
    if (affixPumpActiveRef.current) return;
    affixPumpActiveRef.current = true;

    void (async () => {
      try {
        while (mountedRef.current) {
          const target = desiredAffixRef.current;
          if (!target) break;
          try {
            const res = await runSerialized(() =>
              api.craftAffixes(state.sessionId, {
                slot: slotName,
                craft: target.spec,
                ...(target.revision !== undefined ? { expectedRevision: target.revision } : {}),
              }),
            );
            if (!mountedRef.current) return;
            const latest = desiredAffixRef.current;
            if (!latest || latest.key !== target.key || latest.nonce !== target.nonce) {
              continue;
            }
            setAffixState({ key: target.key, data: res });
            setAffixError(null);
            setLoadingAffixes(false);
            break;
          } catch (err) {
            if (!mountedRef.current) return;
            const latest = desiredAffixRef.current;
            if (latest && (latest.key !== target.key || latest.nonce !== target.nonce)) {
              continue;
            }
            setAffixError(formatApiError(err, isKoRef.current));
            setLoadingAffixes(false);
            break;
          }
        }
      } finally {
        affixPumpActiveRef.current = false;
      }
    })();
  }, [affixRequestKey, committedSpecJson, currentRevision, retryNonce, runSerialized, slotName, state.sessionId]);

  // 희귀도 변경 시 엔진 실제 한도(예: Helical Ring 마법 0/2)를 조회해 초과분만 정직하게 정리한다.
  const handleChangeRarity = async (nextRarity: CraftRarity) => {
    if (!allowedRarities.includes(nextRarity) || nextRarity === rarity || switchingRarity) return;
    if (nextRarity === "NORMAL") {
      raritySeqRef.current += 1;
      setRarity("NORMAL");
      setPrefixes([]);
      setSuffixes([]);
      setItemName("");
      setCommittedName("");
      liveRangesRef.current = {};
      setCommittedRanges({});
      return;
    }
    if (nextRarity === "RARE") {
      raritySeqRef.current += 1;
      setRarity("RARE");
      return;
    }
    // MAGIC 전환: 선택 접사가 없으면 즉시 전환, 있으면 빈 MAGIC 스펙으로 엔진 실제 접두/접미 한도를 확인
    if (prefixes.length === 0 && suffixes.length === 0) {
      raritySeqRef.current += 1;
      setItemName("");
      setCommittedName("");
      setRarity("MAGIC");
      return;
    }
    const seq = ++raritySeqRef.current;
    setSwitchingRarity(true);
    setAffixError(null);
    try {
      const probe = await runSerialized(() =>
        api.craftAffixes(state.sessionId, {
          slot: slotName,
          craft: buildCraftSpec({
            base: base.name,
            rarity: "MAGIC",
            itemLevel,
            prefixes: [],
            suffixes: [],
          }),
          ...(currentRevision !== undefined ? { expectedRevision: currentRevision } : {}),
        }),
      );
      if (!mountedRef.current || seq !== raritySeqRef.current) return;
      const pLim = Math.max(0, probe.prefixes.limit);
      const sLim = Math.max(0, probe.suffixes.limit);
      const keptPrefixes = prefixes.slice(0, pLim);
      const keptSuffixes = suffixes.slice(0, sLim);
      const keptRanges: Record<string, number> = {};
      for (const r of [...keptPrefixes, ...keptSuffixes]) {
        keptRanges[r.mod] = clampAffixRange(liveRangesRef.current[r.mod] ?? r.range);
      }
      liveRangesRef.current = keptRanges;
      setCommittedRanges(keptRanges);
      setPrefixes(keptPrefixes);
      setSuffixes(keptSuffixes);
      setItemName("");
      setCommittedName("");
      setRarity("MAGIC");
    } catch (err) {
      if (!mountedRef.current || seq !== raritySeqRef.current) return;
      setAffixError(formatApiError(err, isKo));
    } finally {
      if (mountedRef.current && seq === raritySeqRef.current) {
        setSwitchingRarity(false);
      }
    }
  };

  // iLvl 변경 시 새 iLvl을 초과하는 이미 선택된 접사는 자동 제외해 엔진 거부(invalid_item)를 방지한다.
  const applyItemLevel = (nextRaw: number | string) => {
    const next = clampItemLevel(nextRaw, itemLevel);
    setItemLevel(next);
    setIlvlInput(String(next));
    setPrefixes((prev) => prev.filter((row) => row.level <= next));
    setSuffixes((prev) => prev.filter((row) => row.level <= next));
  };

  const handleAddAffix = (opt: CraftAffixOption) => {
    const row: SelectedAffixRow = {
      mod: opt.id,
      range: 0.5,
      type: opt.type,
      group: opt.group ?? null,
      family: opt.family,
      level: opt.level,
      lines: opt.lines,
    };
    liveRangesRef.current = { ...liveRangesRef.current, [opt.id]: 0.5 };
    setCommittedRanges((prev) => ({ ...prev, [opt.id]: 0.5 }));
    if (opt.type === "Prefix") {
      setPrefixes((prev) => [...prev, row]);
    } else {
      setSuffixes((prev) => [...prev, row]);
    }
  };

  const handleRemoveAffix = (side: "Prefix" | "Suffix", modId: string) => {
    if (side === "Prefix") {
      setPrefixes((prev) => prev.filter((r) => r.mod !== modId));
    } else {
      setSuffixes((prev) => prev.filter((r) => r.mod !== modId));
    }
    delete liveRangesRef.current[modId];
    setCommittedRanges((prev) => {
      if (!(modId in prev)) return prev;
      const next = { ...prev };
      delete next[modId];
      return next;
    });
  };

  const scheduleCommitRange = (modId: string, nextRange: number, immediate = false) => {
    liveRangesRef.current = { ...liveRangesRef.current, [modId]: nextRange };
    if (rangeDebounceRef.current !== null) {
      window.clearTimeout(rangeDebounceRef.current);
      rangeDebounceRef.current = null;
    }
    if (immediate) {
      setCommittedRanges({ ...liveRangesRef.current });
      return;
    }
    rangeDebounceRef.current = window.setTimeout(() => {
      setCommittedRanges({ ...liveRangesRef.current });
      rangeDebounceRef.current = null;
    }, 220);
  };

  const handleRangeChange = (
    side: "Prefix" | "Suffix",
    modId: string,
    rawPct: number,
    immediate = false,
  ) => {
    const nextRange = clampAffixRange(rawPct / 100);
    const updater = (prev: SelectedAffixRow[]) =>
      prev.map((r) => (r.mod === modId ? { ...r, range: nextRange } : r));
    if (side === "Prefix") {
      setPrefixes(updater);
    } else {
      setSuffixes(updater);
    }
    scheduleCommitRange(modId, nextRange, immediate);
  };

  // 이미 선택한 접사의 티어 교체: 해당 1개 접사만 제외하고 엔진에 합법 후보를 직렬 질의해 동일 계열 티어를 보여준다.
  const handleOpenTierSwap = async (row: SelectedAffixRow) => {
    if (tierSwapTarget?.mod === row.mod && tierSwapTarget.side === row.type) {
      tierSwapSeqRef.current += 1;
      setTierSwapTarget(null);
      setTierSwapLoading(false);
      return;
    }
    const seq = ++tierSwapSeqRef.current;
    setTierSwapTarget({
      side: row.type,
      mod: row.mod,
      group: row.group,
      family: row.family,
    });
    setTierSwapOptions([]);
    setTierSwapError(null);
    setTierSwapLoading(true);
    try {
      const reduced = omitCraftMod(liveSpec, row.type, row.mod);
      const res = await runSerialized(() =>
        api.craftAffixes(state.sessionId, {
          slot: slotName,
          craft: reduced,
          ...(currentRevision !== undefined ? { expectedRevision: currentRevision } : {}),
        }),
      );
      if (!mountedRef.current || seq !== tierSwapSeqRef.current) return;
      const sameFamily = res.affixes.filter(
        (cand) =>
          cand.type === row.type &&
          ((row.family && cand.family === row.family) ||
            (row.group && cand.group === row.group) ||
            cand.id === row.mod),
      );
      const enriched = enrichAndGroupCraftAffixes(sameFamily, dbLookup, translateLine, isKo);
      const flat = enriched.flatMap((g) => g.tiers);
      flat.sort((a, b) => b.option.level - a.option.level || a.option.id.localeCompare(b.option.id));
      setTierSwapOptions(flat);
    } catch (err) {
      if (!mountedRef.current || seq !== tierSwapSeqRef.current) return;
      setTierSwapError(formatApiError(err, isKo));
    } finally {
      if (mountedRef.current && seq === tierSwapSeqRef.current) {
        setTierSwapLoading(false);
      }
    }
  };

  const handleApplyTierSwap = (side: "Prefix" | "Suffix", oldMod: string, nextOpt: CraftAffixOption) => {
    const swap = (prev: SelectedAffixRow[]) =>
      prev.map((r) =>
        r.mod === oldMod
          ? {
              mod: nextOpt.id,
              range: r.range,
              type: nextOpt.type,
              group: nextOpt.group ?? null,
              family: nextOpt.family,
              level: nextOpt.level,
              lines: nextOpt.lines,
            }
          : r,
      );
    const prevRow = (side === "Prefix" ? prefixes : suffixes).find((r) => r.mod === oldMod);
    const keepRange = prevRow?.range ?? 0.5;
    if (side === "Prefix") {
      setPrefixes(swap);
    } else {
      setSuffixes(swap);
    }
    const nextLive = { ...liveRangesRef.current };
    delete nextLive[oldMod];
    nextLive[nextOpt.id] = keepRange;
    liveRangesRef.current = nextLive;
    setCommittedRanges(nextLive);
    setTierSwapTarget(null);
  };

  // 명시적 DPS/EHP 미리보기 실행 (직렬 게이트를 통해 동시성 429 방지)
  const handleRunPreview = async () => {
    const seq = ++previewSeqRef.current;
    setPreviewLoading(true);
    setPreviewError(null);
    try {
      const res = await runSerialized(() =>
        api.craftPreview(state.sessionId, {
          slot: slotName,
          craft: liveSpec,
          ...(currentRevision !== undefined ? { expectedRevision: currentRevision } : {}),
        }),
      );
      if (!mountedRef.current || seq !== previewSeqRef.current) return;
      setPreviewRes(res);
    } catch (err) {
      if (!mountedRef.current || seq !== previewSeqRef.current) return;
      setPreviewError(formatApiError(err, isKo));
    } finally {
      if (mountedRef.current && seq === previewSeqRef.current) {
        setPreviewLoading(false);
      }
    }
  };

  // 현재 세션·슬롯·리비전·스펙과 정확히 일치하고 오류가 없는 응답만 활성 후보·장착 근거로 인정한다.
  const isAffixSynced = Boolean(affixState && affixState.key === affixRequestKey && !affixError);
  const syncedAffixRes = isAffixSynced ? affixState!.data : null;

  const handleEquipCrafted = async () => {
    if (equipping || busy || !isAffixSynced || switchingRarity) return;
    setEquipping(true);
    try {
      const rev = previewRes?.revision ?? syncedAffixRes?.revision ?? currentRevision;
      await onEquip(liveSpec, rev);
    } finally {
      if (mountedRef.current) setEquipping(false);
    }
  };

  const enrichedFamilies = useMemo(
    () =>
      enrichAndGroupCraftAffixes(syncedAffixRes?.affixes ?? [], dbLookup, translateLine, isKo),
    [syncedAffixRes?.affixes, dbLookup, translateLine, isKo],
  );

  const featuredTags = useMemo(
    () => collectAvailableFeaturedTags(enrichedFamilies, pickerSide),
    [enrichedFamilies, pickerSide],
  );

  // 탭 전환 시 존재하지 않는 태그가 선택돼 있으면 해제
  useEffect(() => {
    if (selectedTag && !featuredTags.some((tag) => tag.key === selectedTag)) {
      setSelectedTag(null);
    }
  }, [featuredTags, selectedTag]);

  const filteredFamilies = useMemo(
    () =>
      filterAffixFamilies(enrichedFamilies, {
        side: pickerSide,
        query: searchQuery,
        tag: selectedTag,
      }),
    [enrichedFamilies, pickerSide, searchQuery, selectedTag],
  );

  const prefixLimit =
    syncedAffixRes?.prefixes.limit ??
    (!affixError ? affixState?.data.prefixes.limit : undefined) ??
    (rarity === "NORMAL" ? 0 : rarity === "MAGIC" ? 1 : 3);
  const suffixLimit =
    syncedAffixRes?.suffixes.limit ??
    (!affixError ? affixState?.data.suffixes.limit : undefined) ??
    (rarity === "NORMAL" ? 0 : rarity === "MAGIC" ? 1 : 3);
  const prefixRemaining = Math.max(0, prefixLimit - prefixes.length);
  const suffixRemaining = Math.max(0, suffixLimit - suffixes.length);
  const canAddAffixes = rarity !== "NORMAL" && (prefixRemaining > 0 || suffixRemaining > 0);
  const activeSideOpen = pickerSide === "Prefix" ? prefixRemaining > 0 : suffixRemaining > 0;

  const displayBase = base.baseName || base.name;
  const baseSuffix =
    base.baseName && base.name.length > base.baseName.length && base.name.startsWith(base.baseName)
      ? base.name.slice(base.baseName.length).trim()
      : "";
  const renderedBaseName = isKo
    ? `${translateItemName(state.game, displayBase).text}${baseSuffix ? ` ${baseSuffix}` : ""}`
    : base.name;

  // 조회 오류 상태에서는 이전 스펙의 툴팁을 현재 제작 결과로 오인하지 않도록 표시하지 않는다.
  const previewItem =
    previewRes?.item ??
    syncedAffixRes?.item ??
    (!affixError ? affixState?.data.item ?? null : null);
  // 유니크 목록 행은 unsupportedLines를 줄 수(숫자)로 보내므로 배열일 때만 줄 목록으로 쓴다.
  const unsupportedLines = Array.isArray(previewItem?.unsupportedLines) ? previewItem.unsupportedLines : [];

  const renderSelectedList = (side: "Prefix" | "Suffix", rows: SelectedAffixRow[], limit: number) => (
    <div className="craft-slot-group">
      <div className="craft-slot-group-head">
        <span className={`craft-side-pill is-${side.toLowerCase()}`}>
          {side === "Prefix" ? t("접두어", "Prefixes") : t("접미어", "Suffixes")}
        </span>
        <span className="craft-slot-count">
          {rows.length} / {limit}
        </span>
      </div>
      {rows.length === 0 ? (
        <div className="craft-slot-empty">
          {limit === 0
            ? t("일반 희귀도는 명시 옵션을 붙일 수 없습니다.", "Normal rarity cannot hold explicit affixes.")
            : t("아래 목록에서 옵션을 선택해 추가하세요.", "Select a modifier below to add.")}
        </div>
      ) : (
        rows.map((row) => {
          const meta = dbLookup.get(row.mod);
          const affixName = isKo ? meta?.affixKo ?? meta?.affixEn : meta?.affixEn;
          const pct = Math.round(clampAffixRange(row.range) * 100);
          const isSwapping = tierSwapTarget?.mod === row.mod && tierSwapTarget.side === side;
          const hasVariableRange = row.lines.some((ln) => /\(-?\d+(?:\.\d+)?\s*[-–]\s*-?\d+(?:\.\d+)?\)/.test(ln));
          return (
            <div key={row.mod} className="craft-selected-card">
              <div className="craft-selected-top">
                <div className="craft-selected-lines">
                  {row.lines.map((ln, i) => (
                    <div key={i} className="craft-selected-line">
                      {translateLine(ln)}
                    </div>
                  ))}
                  <div className="craft-selected-meta">
                    <span className="craft-ilvl-badge">iLvl {row.level}</span>
                    {affixName && <span className="craft-affix-name">{affixName}</span>}
                    {hasVariableRange && (
                      <span className="craft-roll-hint">
                        {t("확정치는 상단 툴팁 기준", "Rolled value in tooltip")}
                      </span>
                    )}
                  </div>
                </div>
                <div className="craft-selected-actions">
                  <button
                    type="button"
                    className={`craft-mini-btn ${isSwapping ? "is-active" : ""}`}
                    disabled={!isAffixSynced || switchingRarity}
                    onClick={() => void handleOpenTierSwap(row)}
                    title={t("같은 계열의 다른 요구 레벨 티어로 교체", "Switch to another legal tier in this family")}
                  >
                    {t("티어", "Tier")}
                  </button>
                  <button
                    type="button"
                    className="craft-mini-btn is-danger"
                    aria-label={t("옵션 제거", "Remove modifier")}
                    onClick={() => handleRemoveAffix(side, row.mod)}
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
              </div>

              {hasVariableRange && (
                <div className="craft-roll-row">
                  <span className="craft-roll-label">{t("롤 수치", "Roll")}</span>
                  <input
                    type="range"
                    min={0}
                    max={100}
                    step={1}
                    value={pct}
                    aria-label={t("옵션 롤 수치", "Affix roll percentage")}
                    onChange={(e) => handleRangeChange(side, row.mod, Number(e.target.value), false)}
                    onPointerUp={(e) =>
                      handleRangeChange(side, row.mod, Number((e.target as HTMLInputElement).value), true)
                    }
                    onKeyUp={(e) =>
                      handleRangeChange(side, row.mod, Number((e.target as HTMLInputElement).value), true)
                    }
                  />
                  <span className="craft-roll-pct">{pct}%</span>
                </div>
              )}

              {isSwapping && (
                <div className="craft-tier-swap-box">
                  <div className="craft-tier-swap-head">
                    <span>{t("교체 가능한 티어 (현재 iLvl·그룹 기준)", "Legal tiers for this slot")}</span>
                    <button
                      type="button"
                      className="craft-mini-btn"
                      onClick={() => setTierSwapTarget(null)}
                      aria-label={t("닫기", "Close")}
                    >
                      <X size={11} />
                    </button>
                  </div>
                  {tierSwapLoading ? (
                    <div className="craft-inline-status">
                      <Loader2 size={12} className="spin" /> {t("티어 목록 조회 중...", "Loading tiers...")}
                    </div>
                  ) : tierSwapError ? (
                    <div className="craft-inline-error">{tierSwapError}</div>
                  ) : tierSwapOptions.length === 0 ? (
                    <div className="craft-inline-status">{t("교체 가능한 다른 티어가 없습니다.", "No other legal tiers.")}</div>
                  ) : (
                    <div className="craft-tier-swap-list">
                      {tierSwapOptions.map((cand) => {
                        const active = cand.option.id === row.mod;
                        const label = isKo
                          ? cand.displayLines.join(" / ")
                          : cand.option.lines.join(" / ");
                        return (
                          <button
                            key={cand.option.id}
                            type="button"
                            className={`craft-tier-opt ${active ? "is-current" : ""}`}
                            disabled={active}
                            onClick={() => handleApplyTierSwap(side, row.mod, cand.option)}
                          >
                            <span className="craft-ilvl-badge">iLvl {cand.option.level}</span>
                            <span className="craft-tier-opt-text">{label}</span>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })
      )}
    </div>
  );

  const beforeStats: ItemCompareStats | null = previewRes?.before ?? null;
  const afterStats: ItemCompareStats | null = previewRes?.after ?? null;
  const deltaStats = previewRes?.delta ?? null;

  return (
    <div className="craft-workbench" aria-label={t("한국어 장비 제작 작업대", "Item Craft Workbench")}>
      {/* 1. 상단 바: 베이스 목록 복귀 · 베이스명 · 희귀도 · iLvl */}
      <div className="craft-wb-head">
        <button type="button" className="btn btn-sm" onClick={onBack}>
          <ArrowLeft size={12} /> {t("베이스 목록", "Bases")}
        </button>
        <div className="craft-wb-title">
          <span className={`rarity-${rarity}`} style={{ fontWeight: 700 }}>
            {renderedBaseName}
          </span>
          <span className="craft-wb-slot">{slotLabel}</span>
        </div>
      </div>

      <div className="craft-wb-controls">
        <div className="craft-control-block">
          <span className="craft-control-label">{t("희귀도", "Rarity")}</span>
          <div className="base-rarity-seg" role="group" aria-label={t("제작 희귀도", "Craft rarity")}>
            {(["NORMAL", "MAGIC", "RARE"] as const).map((rar) => {
              const allowed = allowedRarities.includes(rar);
              return (
                <button
                  key={rar}
                  type="button"
                  disabled={!allowed || switchingRarity}
                  className={`base-rarity-btn rarity-${rar} ${rarity === rar ? "is-active" : ""}`}
                  onClick={() => void handleChangeRarity(rar)}
                >
                  {rar === "NORMAL"
                    ? t("일반", "Norm")
                    : rar === "MAGIC"
                      ? t("마법", "Magic")
                      : t("희귀", "Rare")}
                </button>
              );
            })}
          </div>
        </div>

        <div className="craft-control-block">
          <label className="craft-control-label" htmlFor="craft-ilvl-input">
            {t("아이템 레벨", "Item Level")}
          </label>
          <div className="craft-ilvl-row">
            <input
              id="craft-ilvl-input"
              type="number"
              min={1}
              max={100}
              className="input-field craft-ilvl-input"
              value={ilvlInput}
              onChange={(e) => setIlvlInput(e.target.value)}
              onBlur={() => applyItemLevel(ilvlInput)}
              onKeyDown={(e) => {
                if (e.key === "Enter") applyItemLevel(ilvlInput);
              }}
            />
            <div className="craft-ilvl-presets">
              {ILVL_PRESETS.map((lv) => (
                <button
                  key={lv}
                  type="button"
                  className={`craft-preset-btn ${itemLevel === lv ? "is-active" : ""}`}
                  onClick={() => applyItemLevel(lv)}
                >
                  {lv}
                </button>
              ))}
            </div>
          </div>
        </div>

        {rarity === "RARE" && (
          <div className="craft-control-block craft-name-block">
            <label className="craft-control-label" htmlFor="craft-name-input">
              {t("아이템 이름 (선택)", "Custom Name (Optional)")}
            </label>
            <input
              id="craft-name-input"
              type="text"
              maxLength={60}
              className="input-field"
              placeholder={t("비워두면 기본 이름 사용", "Optional rare item name")}
              value={itemName}
              onChange={(e) => setItemName(e.target.value)}
            />
          </div>
        )}
      </div>

      {/* 2. 실시간 PoE 툴팁 미리보기 (실제 4K 클라이언트 헤더 재사용) */}
      <div className="craft-tooltip-stage">
        {loadingAffixes && !previewItem ? (
          <div className="craft-inline-status">
            <Loader2 size={14} className="spin" /> {t("제작 툴팁 불러오는 중...", "Building item preview...")}
          </div>
        ) : previewItem ? (
          <div className={loadingAffixes ? "craft-tooltip-updating" : ""}>
            <PoeItemTooltip
              game={state.game}
              item={previewItem}
              slotName={slotName}
              playerContext={playerContext}
            />
          </div>
        ) : null}
        {affixError && (
          <div className="craft-inline-error" role="alert">
            <span>{affixError}</span>
            <button
              type="button"
              className="craft-retry-btn"
              disabled={loadingAffixes || switchingRarity}
              onClick={() => setRetryNonce((n) => n + 1)}
            >
              {t("다시 시도", "Retry")}
            </button>
          </div>
        )}
        {unsupportedLines.length > 0 && (
          <div className="craft-warn-box">
            <strong>{t("PoB 미계산 줄 안내", "Unsupported PoB lines")}:</strong>{" "}
            {unsupportedLines.join(" / ")}
          </div>
        )}
      </div>

      {/* 3. 선택된 접두어 / 접미어 슬롯 */}
      <div className="craft-selected-grid">
        {renderSelectedList("Prefix", prefixes, prefixLimit)}
        {renderSelectedList("Suffix", suffixes, suffixLimit)}
      </div>

      {/* 4. 한국어 어픽스 검색·태그 필터·추가 패널 */}
      {canAddAffixes && (
        <div className="craft-picker-panel">
          <div className="craft-picker-head">
            <div className="craft-picker-tabs" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={pickerSide === "Prefix"}
                className={`craft-side-tab ${pickerSide === "Prefix" ? "is-active" : ""}`}
                onClick={() => setPickerSide("Prefix")}
              >
                {t(`접두어 (남은 ${prefixRemaining})`, `Prefixes (${prefixRemaining} open)`)}
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={pickerSide === "Suffix"}
                className={`craft-side-tab ${pickerSide === "Suffix" ? "is-active" : ""}`}
                onClick={() => setPickerSide("Suffix")}
              >
                {t(`접미어 (남은 ${suffixRemaining})`, `Suffixes (${suffixRemaining} open)`)}
              </button>
            </div>
            {loadingAffixes && <Loader2 size={13} className="spin" />}
          </div>

          {!activeSideOpen ? (
            <div className="craft-slot-empty">
              {pickerSide === "Prefix"
                ? t("접두어 칸이 모두 찼습니다. 접미어 탭을 선택하거나 기존 접두어를 제거하세요.", "Prefix slots are full. Switch to Suffixes or remove one.")
                : t("접미어 칸이 모두 찼습니다. 접두어 탭을 선택하거나 기존 접미어를 제거하세요.", "Suffix slots are full. Switch to Prefixes or remove one.")}
            </div>
          ) : (
            <>
              <div className="craft-search-row">
                <Search size={13} className="craft-search-icon" />
                <input
                  type="text"
                  className="input-field craft-search-input"
                  placeholder={t(
                    "한국어/영문 옵션 검색 (예: 주문 스킬, 생명력, 저항, 치명타)...",
                    "Search modifiers (e.g. spell skill, life, resistance)...",
                  )}
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                />
                {searchQuery && (
                  <button
                    type="button"
                    className="craft-clear-btn"
                    aria-label={t("검색어 지우기", "Clear search")}
                    onClick={() => setSearchQuery("")}
                  >
                    <X size={12} />
                  </button>
                )}
              </div>

              {featuredTags.length > 0 && (
                <div className="craft-tag-strip" role="group" aria-label={t("어픽스 태그 필터", "Affix tag filter")}>
                  <button
                    type="button"
                    className={`craft-tag-chip ${selectedTag === null ? "is-active" : ""}`}
                    onClick={() => setSelectedTag(null)}
                  >
                    {t("전체", "All")}
                  </button>
                  {featuredTags.map((tag) => (
                    <button
                      key={tag.key}
                      type="button"
                      className={`craft-tag-chip ${selectedTag === tag.key ? "is-active" : ""}`}
                      onClick={() => setSelectedTag((prev) => (prev === tag.key ? null : tag.key))}
                    >
                      {isKo ? tag.ko : tag.en}
                    </button>
                  ))}
                </div>
              )}

              <div className="craft-family-list">
                {affixError ? (
                  <div className="craft-slot-empty">
                    {t("옵션 조회에 실패했습니다. 상단의 '다시 시도'를 눌러 최신 목록을 불러오세요.", "Failed to load legal modifiers. Click Retry above to refresh.")}
                  </div>
                ) : filteredFamilies.length === 0 ? (
                  <div className="craft-slot-empty">
                    {loadingAffixes || !isAffixSynced
                      ? t("합법 옵션 목록을 불러오는 중...", "Loading legal modifiers...")
                      : t("현재 조건(iLvl·남은 그룹·검색어)에 맞는 옵션이 없습니다.", "No matching legal modifiers for current iLvl and filters.")}
                  </div>
                ) : (
                  <>
                  {filteredFamilies.slice(0, visibleFamilyCount).map((fam) => {
                    const top = fam.tiers[0];
                    const isExpanded = expandedFamilies.has(fam.key);
                    const hasMultiple = fam.tiers.length > 1;
                    return (
                      <div key={fam.key} className="craft-family-row">
                        <div className="craft-family-main">
                          {hasMultiple ? (
                            <button
                              type="button"
                              className="craft-expand-btn"
                              aria-expanded={isExpanded}
                              aria-label={t("티어 펼치기", "Toggle tiers")}
                              onClick={() =>
                                setExpandedFamilies((prev) => {
                                  const next = new Set(prev);
                                  if (next.has(fam.key)) next.delete(fam.key);
                                  else next.add(fam.key);
                                  return next;
                                })
                              }
                            >
                              {isExpanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                            </button>
                          ) : (
                            <span className="craft-expand-spacer" />
                          )}
                          <div className="craft-family-info">
                            <div className="craft-family-headline">{fam.headline}</div>
                            <div className="craft-family-sub">
                              <span className="craft-ilvl-badge">iLvl {top.option.level}</span>
                              {hasMultiple && (
                                <span className="craft-tier-count">
                                  {t(`${fam.tiers.length}개 티어`, `${fam.tiers.length} tiers`)}
                                </span>
                              )}
                              {fam.tags.slice(0, 3).map((tag) => (
                                <span key={tag} className="craft-inline-tag">
                                  {formatAffixTagLabel(tag, isKo)}
                                </span>
                              ))}
                            </div>
                          </div>
                          <button
                            type="button"
                            className="craft-add-btn"
                            disabled={!isAffixSynced || loadingAffixes || switchingRarity}
                            onClick={() => handleAddAffix(top.option)}
                            title={t("이 계열의 최고 요구 레벨 티어 추가", "Add highest iLvl tier in this family")}
                          >
                            <Plus size={12} /> {t("추가", "Add")}
                          </button>
                        </div>

                        {hasMultiple && isExpanded && (
                          <div className="craft-family-tiers">
                            {fam.tiers.map((tier) => {
                              const lineText = isKo
                                ? tier.displayLines.join(" / ")
                                : tier.option.lines.join(" / ");
                              const nameLabel = isKo
                                ? tier.affixKo ?? tier.affixEn
                                : tier.affixEn;
                              return (
                                <button
                                  key={tier.option.id}
                                  type="button"
                                  className="craft-tier-item"
                                  disabled={!isAffixSynced || loadingAffixes || switchingRarity}
                                  onClick={() => handleAddAffix(tier.option)}
                                >
                                  <span className="craft-ilvl-badge">iLvl {tier.option.level}</span>
                                  <span className="craft-tier-item-text">{lineText}</span>
                                  {nameLabel && <span className="craft-affix-name">{nameLabel}</span>}
                                </button>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    );
                  })}
                  {filteredFamilies.length > visibleFamilyCount && (
                    <div className="craft-load-more-row">
                      <button
                        type="button"
                        className="craft-mini-btn"
                        onClick={() => setVisibleFamilyCount((n) => n + FAMILY_PAGE_SIZE)}
                      >
                        {t(
                          `더 보기 (+${Math.min(FAMILY_PAGE_SIZE, filteredFamilies.length - visibleFamilyCount)} · 남은 ${filteredFamilies.length - visibleFamilyCount}개)`,
                          `Show more (+${Math.min(FAMILY_PAGE_SIZE, filteredFamilies.length - visibleFamilyCount)} of ${filteredFamilies.length - visibleFamilyCount})`,
                        )}
                      </button>
                      <button
                        type="button"
                        className="craft-mini-btn"
                        onClick={() => setVisibleFamilyCount(filteredFamilies.length)}
                      >
                        {t(`전체 보기 (${filteredFamilies.length}개)`, `Show all (${filteredFamilies.length})`)}
                      </button>
                    </div>
                  )}
                  </>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {/* 5. 명시적 DPS/EHP 미리보기 결과 */}
      {previewError && <div className="craft-inline-error">{previewError}</div>}
      {previewRes && beforeStats && afterStats && deltaStats && (
        <div className="craft-preview-box" aria-label={t("제작 장비 미리보기 결과", "Craft Preview Impact")}>
          <div className="craft-preview-head">
            <strong>{t("장착 시 빌드 변화 미리보기", "Build Impact Preview")}</strong>
            <span className="craft-preview-note">
              {t("실제 빌드는 아직 변경되지 않았습니다", "Build unchanged until equipped")}
            </span>
          </div>
          <div className="craft-delta-grid">
            {renderDeltaMetric("DPS", beforeStats.dps, afterStats.dps, deltaStats.dps, {
              pct: deltaStats.dpsPct,
            })}
            {renderDeltaMetric("EHP", beforeStats.ehp, afterStats.ehp, deltaStats.ehp, {
              pct: deltaStats.ehpPct,
            })}
            {renderDeltaMetric(t("생명력", "Life"), beforeStats.life, afterStats.life, deltaStats.life)}
            {renderDeltaMetric(t("에너지 보호막", "ES"), beforeStats.es, afterStats.es, deltaStats.es)}
            {renderDeltaMetric(t("화염 저항", "Fire"), beforeStats.fireRes, afterStats.fireRes, deltaStats.fireRes, { suffix: "%" })}
            {renderDeltaMetric(t("냉기 저항", "Cold"), beforeStats.coldRes, afterStats.coldRes, deltaStats.coldRes, { suffix: "%" })}
            {renderDeltaMetric(t("번개 저항", "Light"), beforeStats.lightningRes, afterStats.lightningRes, deltaStats.lightningRes, { suffix: "%" })}
            {renderDeltaMetric(t("카오스 저항", "Chaos"), beforeStats.chaosRes, afterStats.chaosRes, deltaStats.chaosRes, { suffix: "%" })}
          </div>
          {previewRes.displaced.length > 0 && (
            <div className="craft-warn-box">
              {t("장착 시 비워지는 슬롯", "Displaced slots")}: {previewRes.displaced.join(", ")}
            </div>
          )}
        </div>
      )}

      {/* 6. 하단 액션 바: 명시적 미리보기 + 장착 */}
      <div className="craft-wb-footer">
        <button
          type="button"
          className="btn btn-sm"
          disabled={previewLoading || loadingAffixes || switchingRarity || !isAffixSynced || busy || equipping}
          onClick={() => void handleRunPreview()}
        >
          {previewLoading ? <Loader2 size={12} className="spin" /> : <Sparkles size={12} />}{" "}
          {t("DPS / EHP 미리보기", "Preview DPS / EHP")}
        </button>
        <button
          type="button"
          className="btn btn-gold btn-sm"
          disabled={equipping || busy || loadingAffixes || switchingRarity || !isAffixSynced}
          onClick={() => void handleEquipCrafted()}
        >
          {equipping ? <Loader2 size={12} className="spin" /> : <Hammer size={12} />}{" "}
          {t("이 슬롯에 장착", "Equip to Slot")}
        </button>
      </div>
    </div>
  );
};
