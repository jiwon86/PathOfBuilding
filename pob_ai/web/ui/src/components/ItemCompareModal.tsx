// 인게임 Ctrl+C / Ctrl+Alt+C 한·영 아이템 텍스트의 시세·가치 판단을 최우선으로 제공하고,
// 유저가 필요할 때 [내 빌드 장착 비교]를 클릭한 경우에만 PoB 슬롯 비교·툴팁 Diff·장착 기능을 실행하는 모달.

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ArrowRight, ChevronDown, ChevronUp, Loader2, X } from "lucide-react";
import {
  ApiError,
  api,
  formatApiError,
  formatItemNormalizationError,
} from "../api";
import { useI18n } from "../i18n";
import {
  detectUnsupportedClipboardLocale,
  normalizeLocaleCode,
  type LocaleId,
} from "../locales/registry";
import type {
  BuildState,
  ClipboardNormalizationReport,
  EconomyLookupKind,
  EconomyLookupResponse,
  GameId,
  ItemCompareResponse,
  ItemCompareSlotsResponse,
  ItemCompareStats,
  ItemSummary,
} from "../types";
import {
  looksLikeItemClipboard,
  parseItemClipboard,
  type ParsedClipboardItem,
} from "../overlay/itemClipboardParser";
import { evaluateItemDecision, type ResistElement } from "../overlay/itemDecisionRules";
import {
  buildOverlayAffixIndex,
  type OverlayAffixIndex,
} from "../overlay/overlayAffixIndex";
import { readAffixes } from "../db/data";
import {
  ItemDecisionCard,
  SlotImpactGrid,
  fmtSlotDeltaLine,
  type EconomyCardState,
} from "../overlay/ItemDecisionCard";
import { diffItemMods, type ItemModDiff } from "./itemModDiff";
import { PoeItemTooltip, type PlayerRequirementContext } from "./PoeTooltip";
import { SlotSilhouette } from "./SlotSilhouette";

/** 인게임 Ctrl+C / Ctrl+Alt+C 한·영 아이템 텍스트인지 판별한다. */
export function looksLikeItemText(text: string): boolean {
  return looksLikeItemClipboard(text);
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  return target.isContentEditable || Boolean(target.closest("[contenteditable='true']"));
}

// 다른 모달(가져오기·내보내기·피드백)이 떠 있으면 붙여넣기는 그 모달의 몫이다. 이 모달 자신은 예외.
function anotherModalIsOpen(): boolean {
  return Array.from(document.querySelectorAll(".modal-backdrop")).some(
    (backdrop) => !backdrop.querySelector(".item-cmp-card"),
  );
}

/** 입력란 밖에서 Ctrl+V로 붙여넣은 인게임 아이템 텍스트를 넘겨받는다. 쓰는 컴포넌트가 마운트된 동안만 듣는다. */
export function useItemTextPaste(onItemText: (text: string) => void, enabled = true): void {
  const handlerRef = useRef(onItemText);
  useEffect(() => {
    handlerRef.current = onItemText;
  }, [onItemText]);
  useEffect(() => {
    if (!enabled) return;
    const onPaste = (e: ClipboardEvent) => {
      if (isEditableTarget(e.target) || anotherModalIsOpen()) return;
      const text = e.clipboardData?.getData("text/plain") ?? "";
      if (!looksLikeItemText(text)) return;
      e.preventDefault();
      handlerRef.current(text);
    };
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  }, [enabled]);
}

type StatKind = "big" | "int" | "res";
type ModalView = "price" | "compare";

interface StatCard {
  key: keyof ItemCompareStats;
  labelKey?: string;
  fallback: string;
  kind: StatKind;
  pct?: "dpsPct" | "ehpPct";
  tone?: "life" | "es" | "fire" | "cold" | "lightning" | "chaos";
}

const STAT_CARDS: StatCard[] = [
  { key: "dps", fallback: "DPS", kind: "big", pct: "dpsPct" },
  { key: "ehp", fallback: "EHP", kind: "big", pct: "ehpPct" },
  { key: "life", labelKey: "compare.stat.life", fallback: "Life", kind: "int", tone: "life" },
  { key: "es", labelKey: "compare.stat.es", fallback: "Energy Shield", kind: "int", tone: "es" },
  { key: "fireRes", labelKey: "compare.stat.fireRes", fallback: "Fire Res", kind: "res", tone: "fire" },
  { key: "coldRes", labelKey: "compare.stat.coldRes", fallback: "Cold Res", kind: "res", tone: "cold" },
  { key: "lightningRes", labelKey: "compare.stat.lightningRes", fallback: "Lightning Res", kind: "res", tone: "lightning" },
  { key: "chaosRes", labelKey: "compare.stat.chaosRes", fallback: "Chaos Res", kind: "res", tone: "chaos" },
];

function fmtStatValue(value: number, kind: StatKind): string {
  if (!Number.isFinite(value)) return "-";
  if (kind === "res") return `${Math.round(value)}%`;
  if (kind === "big") {
    if (Math.abs(value) >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
    if (Math.abs(value) < 100) return value.toFixed(1);
  }
  return Math.round(value).toLocaleString();
}

function fmtStatDelta(
  delta: number,
  kind: StatKind,
  pct: number | null | undefined,
): { text: string; pct: string; tone: string } {
  if (!Number.isFinite(delta)) return { text: "-", pct: "", tone: "delta-zero" };
  const step = kind === "big" && Math.abs(delta) < 100 ? 0.1 : 1;
  const shown = Math.round(delta / step) * step;
  if (shown === 0) return { text: "0", pct: "", tone: "delta-zero" };
  return {
    text: `${shown > 0 ? "+" : "-"}${fmtStatValue(Math.abs(shown), kind)}`,
    pct: typeof pct === "number" && Number.isFinite(pct) ? `(${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%)` : "",
    tone: shown > 0 ? "delta-pos" : "delta-neg",
  };
}

interface CompareError {
  message: string;
  lines: string[];
}

function stringList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

function extractNormalizationFromError(err: unknown): ClipboardNormalizationReport | null {
  if (!(err instanceof ApiError)) return null;
  const norm = err.details?.normalization;
  if (!norm || typeof norm !== "object") return null;
  const rec = norm as Record<string, unknown>;
  if (rec.status !== "ok" && rec.status !== "partial" && rec.status !== "blocked") return null;
  const detectedRaw = typeof rec.detectedLang === "string" ? rec.detectedLang.trim() : "";
  const detectedLang = detectedRaw ? (normalizeLocaleCode(detectedRaw) ?? "unknown") : "unknown";
  return {
    detectedLang,
    usedStatBridge: typeof rec.usedStatBridge === "boolean" ? rec.usedStatBridge : undefined,
    status: rec.status,
    copyMode:
      rec.copyMode === "advanced" || rec.copyMode === "basic" ? rec.copyMode : undefined,
    blockCategory: typeof rec.blockCategory === "string" ? rec.blockCategory : undefined,
    reasonCode: typeof rec.reasonCode === "string" ? rec.reasonCode : undefined,
    normalizedRaw: typeof rec.normalizedRaw === "string" ? rec.normalizedRaw : null,
    lines: Array.isArray(rec.lines) ? (rec.lines as ClipboardNormalizationReport["lines"]) : [],
    unresolvedLines: stringList(rec.unresolvedLines),
  };
}

type TKeyFn = (key: string, fallbackEn: string, vars?: Record<string, string | number>) => string;

function compareError(
  err: unknown,
  lang: LocaleId,
  tKey: TKeyFn,
  slotLabel: (slot: string) => string,
): CompareError {
  const isKo = lang === "ko";
  if (err instanceof ApiError) {
    if (err.code === "item_normalization_blocked") {
      return formatItemNormalizationError(err.details?.normalization, lang, "compare");
    }
    if (err.status === 409) {
      return {
        message: tKey(
          "compare.error.conflict409",
          "The build changed while comparing. Run compare again against the latest build.",
        ),
        lines: [],
      };
    }
    if (err.code === "unsupported_modifier") {
      return {
        message: tKey(
          "compare.error.unsupportedMod",
          "This item has lines Path of Building cannot calculate, so it cannot be compared:",
        ),
        lines: stringList(err.details?.unsupportedLines),
      };
    }
    if (err.code === "invalid_item_base" || err.code === "invalid_item") {
      return {
        message: tKey(
          "compare.error.invalidBase",
          "Path of Building does not recognise this item's base. Check that it is copied in game with Ctrl+C or Ctrl+Alt+C.",
        ),
        lines: [],
      };
    }
    if (err.code === "invalid_slot") {
      const slots = stringList(err.details?.candidateSlots).map(slotLabel).join(", ");
      return {
        message: slots
          ? tKey(
              "compare.error.invalidSlotWithCandidates",
              "It cannot go in that slot. Slots that fit: {slots}",
              { slots },
            )
          : tKey(
              "compare.error.noActiveSlot",
              "No active slot in this build can hold this item.",
            ),
        lines: [],
      };
    }
  }
  return { message: formatApiError(err, isKo), lines: [] };
}

/** 화폐·룬·영혼핵·젬·미확인 아이템은 장비 슬롯 비교 대상이 아니다. */
function isNonEquippableItem(parsed: ParsedClipboardItem | null): boolean {
  if (!parsed) return true;
  if (parsed.unidentified) return true;
  if (parsed.rarity === "currency" || parsed.rarity === "gem") return true;
  return (
    parsed.category === "currency" ||
    parsed.category === "rune" ||
    parsed.category === "soul_core" ||
    parsed.category === "gem"
  );
}

/** poe.ninja 참고 시세 조회가 유효한 품목인지 판별한다(고유 장비 또는 화폐·징조·에센스·룬·영혼핵 등 교환 품목). */
function resolveEconomyQueryKind(parsed: ParsedClipboardItem | null): EconomyLookupKind | null {
  if (!parsed || parsed.unidentified) return null;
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

const CompareItemColumn: React.FC<{
  game: GameId;
  label: string;
  slotName: string;
  item: ItemSummary | null;
  modDiff?: ItemModDiff;
  playerContext: PlayerRequirementContext;
}> = ({ game, label, slotName, item, modDiff, playerContext }) => {
  const { tKey } = useI18n();
  return (
    <div className="item-cmp-col">
      <span className="item-cmp-col-label">{label}</span>
      {item ? (
        <PoeItemTooltip
          game={game}
          item={item}
          modDiff={modDiff}
          slotName={slotName}
          playerContext={playerContext}
          runeLabel={tKey("compare.socketedRunes", "Socketed Runes / Soul Cores")}
        />
      ) : (
        <div className="empty-slot-placeholder item-cmp-empty">
          <SlotSilhouette game={game} slotName={slotName} className="empty-slot-art" />
          <div>{tKey("db.actions.emptySlot", "This slot is empty.")}</div>
        </div>
      )}
    </div>
  );
};

// 게임별 현재 활성 리그 및 DB 어픽스 인덱스 캐시(실패 시 null은 캐시하지 않아 다음 열기에서 재시도 가능)
const activeLeagueCache: Partial<Record<GameId, string>> = {};
const webAffixIndexCache: Partial<Record<GameId, OverlayAffixIndex>> = {};

interface Props {
  state: BuildState;
  busy: boolean;
  /** 모달 밖에서 붙여넣은 텍스트. seq가 바뀔 때마다 새 아이템으로 보고 시세 판단을 즉시 연다. */
  pasted: { text: string; seq: number };
  slotLabel: (slot: string) => string;
  playerContext: PlayerRequirementContext;
  prepareBuild?: (expectedRevision?: number) => Promise<BuildState>;
  onEquipped: (next: BuildState) => void;
  onClose: () => void;
}

export const ItemCompareModal: React.FC<Props> = ({
  state,
  busy,
  pasted,
  slotLabel,
  playerContext,
  prepareBuild,
  onEquipped,
  onClose,
}) => {
  const { lang, isKo, tKey } = useI18n();
  const [text, setText] = useState(pasted.text);
  const [activeView, setActiveView] = useState<ModalView>("price");
  const [rawEditorOpen, setRawEditorOpen] = useState(!looksLikeItemClipboard(pasted.text));

  // 온디맨드 내 빌드 비교 결과 상태 (유저가 [내 빌드 장착 비교]를 클릭할 때만 채워진다)
  const [result, setResult] = useState<ItemCompareResponse | null>(null);
  const [slotsResult, setSlotsResult] = useState<ItemCompareSlotsResponse | null>(null);
  const [blockedNorm, setBlockedNorm] = useState<ClipboardNormalizationReport | null>(null);
  const [editorInvalidKind, setEditorInvalidKind] = useState<
    | { kind: "single_mod" | "partial" }
    | { kind: "unsupported_language"; detectedLang: LocaleId | "unknown" }
    | null
  >(null);
  const [verifiedEquipRaw, setVerifiedEquipRaw] = useState<string | null>(null);
  const [comparedText, setComparedText] = useState<string | null>(null);
  const [comparedRevision, setComparedRevision] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [equipping, setEquipping] = useState(false);
  const [error, setError] = useState<{ cause: unknown } | null>(null);
  const [normOpen, setNormOpen] = useState(true);

  const [economyState, setEconomyState] = useState<EconomyCardState | null>(null);
  const [artUrl, setArtUrl] = useState<string | null>(null);
  const [activeLeague, setActiveLeague] = useState<string | null>(
    () => activeLeagueCache[state.game] ?? null,
  );
  const [capturedAffixIndex, setCapturedAffixIndex] = useState<OverlayAffixIndex | null>(
    () => webAffixIndexCache[state.game] ?? null,
  );

  const requestSeq = useRef(0);
  const economySeq = useRef(0);
  const iconSeq = useRef(0);
  const handledPaste = useRef<number | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const revision = state.history?.revision ?? null;

  // 1) 클라이언트 즉시 파싱 (< 1ms) — 시세 판단 화면은 서버 대기 없이 즉시 열린다.
  const parsed = useMemo(
    () => (looksLikeItemClipboard(text) ? parseItemClipboard(text) : null),
    [text],
  );
  const equippable = Boolean(parsed && !isNonEquippableItem(parsed));

  const lockedResistances = useMemo<ResistElement[]>(() => {
    const locked = new Set<ResistElement>();
    const s = state.stats ?? {};
    if (Number(s.FireResist ?? 75) < 75) locked.add("fire");
    if (Number(s.ColdResist ?? 75) < 75) locked.add("cold");
    if (Number(s.LightningResist ?? 75) < 75) locked.add("lightning");
    if (Number(s.ChaosResist ?? 75) < 75) locked.add("chaos");
    const activeEntry = slotsResult?.results.find((r) => r.slot === result?.slot) ?? slotsResult?.results[0];
    const afterGap = activeEntry?.resistGap?.after;
    if (afterGap) {
      if ((afterGap.fire?.missing ?? 0) > 0) locked.add("fire");
      if ((afterGap.cold?.missing ?? 0) > 0) locked.add("cold");
      if ((afterGap.lightning?.missing ?? 0) > 0) locked.add("lightning");
      if ((afterGap.chaos?.missing ?? 0) > 0) locked.add("chaos");
    }
    return Array.from(locked);
  }, [state.stats, slotsResult, result?.slot]);

  const decision = useMemo(
    () => (parsed ? evaluateItemDecision(parsed, { lockedResistances, affixIndex: capturedAffixIndex }) : null),
    [parsed, lockedResistances, capturedAffixIndex],
  );

  const modDiff = useMemo(
    () => (result ? diffItemMods(result.currentItem, result.item) : undefined),
    [result],
  );

  // 현재 게임의 활성 리그명 조회 (희귀·마법 거래소 링크가 Standard로 폴백되지 않도록 정직하게 연결)
  useEffect(() => {
    const cached = activeLeagueCache[state.game];
    if (cached) {
      setActiveLeague(cached);
      return;
    }
    setActiveLeague(null);
    const ctrl = new AbortController();
    void api
      .economyLeagues(state.game, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        const league = res.defaultLeague?.trim() || null;
        if (league) activeLeagueCache[state.game] = league;
        setActiveLeague(league);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setActiveLeague(null);
      });
    return () => ctrl.abort();
  }, [state.game]);

  // 웹 모달에서도 DB 어픽스(40~66KB)를 백그라운드 사전 캐시해 다음 붙여넣기부터 부위별 상대 강도 판정을 활성화한다.
  useEffect(() => {
    if (webAffixIndexCache[state.game]) return;
    const ctrl = new AbortController();
    void readAffixes(state.game, ctrl.signal)
      .then((data) => {
        if (ctrl.signal.aborted) return;
        const built = buildOverlayAffixIndex(data);
        if (built && built.game === state.game) {
          webAffixIndexCache[state.game] = built;
        }
      })
      .catch(() => {
        // 사전 캐시 실패 시 기본 규칙으로 안전 폴백
      });
    return () => ctrl.abort();
  }, [state.game]);

  // poe.ninja 공개 참고 시세 비동기 조회 (원본 아이템 상태 기준으로 정직하게 조회; 검색 필터와 분리)
  const fetchEconomy = useCallback(
    async (
      itemParsed: ParsedClipboardItem,
      override?: { name?: string | null; base?: string | null },
    ): Promise<EconomyLookupResponse | null> => {
      const kind = resolveEconomyQueryKind(itemParsed);
      if (!kind) {
        economySeq.current += 1;
        setEconomyState(null);
        return null;
      }
      const queryName = (override?.name || itemParsed.name || itemParsed.baseType).trim();
      if (!queryName) {
        economySeq.current += 1;
        setEconomyState(null);
        return null;
      }
      // 한글 고유는 EconomyService._canonical이 이름으로 바로 매칭하므로 불필요한 한글 base 오탐을 피한다.
      const queryBase =
        kind === "unique"
          ? override?.base?.trim() ||
            (itemParsed.lang === "en" && itemParsed.baseType && itemParsed.baseType !== queryName
              ? itemParsed.baseType.trim()
              : undefined)
          : undefined;
      const effectiveCorrupted = kind === "unique" ? itemParsed.corrupted : undefined;
      const seq = ++economySeq.current;
      setEconomyState({ loading: true, data: null, error: null });
      try {
        const data = await api.lookupEconomy(state.game, {
          name: queryName,
          kind,
          base: queryBase,
          corrupted: effectiveCorrupted,
        });
        if (seq !== economySeq.current) return null;
        setEconomyState({ loading: false, data, error: null });
        return data;
      } catch (err) {
        if (seq !== economySeq.current) return null;
        setEconomyState({ loading: false, data: null, error: formatApiError(err, isKo) });
        return null;
      }
    },
    [state.game, isKo],
  );

  // PoB 엔진 호출 없이 로컬 ItemAssets에서 아이템 아트워크 URL 즉시 조회
  const fetchItemIcon = useCallback(
    async (itemParsed: ParsedClipboardItem) => {
      const seq = ++iconSeq.current;
      const kind =
        itemParsed.rarity === "gem" || itemParsed.category === "gem"
          ? "gem"
          : itemParsed.category === "rune"
            ? "rune"
            : itemParsed.category === "soul_core"
              ? "soul_core"
              : itemParsed.rarity === "currency" || itemParsed.category === "currency"
                ? "currency"
                : itemParsed.rarity === "unique"
                  ? "unique"
                  : "equipment";
      try {
        const res = await api.resolveItemIcon(state.game, {
          name: itemParsed.name || undefined,
          base: itemParsed.baseType || undefined,
          rarity: itemParsed.rarity,
          kind,
        });
        if (seq !== iconSeq.current) return;
        setArtUrl(res.iconUrl ?? null);
      } catch {
        if (seq !== iconSeq.current) return;
        setArtUrl(null);
      }
    },
    [state.game],
  );

  // 새 아이템 진입 시: 시세 판단을 기본으로 즉시 열고, 이전 비교 결과는 비워 둔다(비교는 클릭 시 온디맨드 실행).
  const startPriceCheck = useCallback(
    (itemText: string) => {
      const trimmed = itemText.trim();
      setCapturedAffixIndex(webAffixIndexCache[state.game] ?? null);
      setText(itemText);
      requestSeq.current += 1;
      setLoading(false);
      setError(null);
      setResult(null);
      setSlotsResult(null);
      setBlockedNorm(null);
      setVerifiedEquipRaw(null);
      setComparedText(null);
      setComparedRevision(null);
      setActiveView("price");

      if (!trimmed || !looksLikeItemClipboard(trimmed)) {
        economySeq.current += 1;
        iconSeq.current += 1;
        setEconomyState(null);
        setArtUrl(null);
        setRawEditorOpen(true);
        if (trimmed) {
          const unsupportedLang = detectUnsupportedClipboardLocale(trimmed);
          if (unsupportedLang) {
            setEditorInvalidKind({ kind: "unsupported_language", detectedLang: unsupportedLang });
          } else {
            const nonEmptyLines = trimmed
              .split(/\r?\n/)
              .map((line) => line.trim())
              .filter((line) => line.length > 0 && !/^-+$/.test(line));
            setEditorInvalidKind({ kind: nonEmptyLines.length <= 1 ? "single_mod" : "partial" });
          }
        } else {
          setEditorInvalidKind(null);
        }
        return;
      }

      setEditorInvalidKind(null);
      setRawEditorOpen(false);
      setArtUrl(null);
      const itemParsed = parseItemClipboard(trimmed);
      void fetchEconomy(itemParsed);
      void fetchItemIcon(itemParsed);
    },
    [state.game, fetchEconomy, fetchItemIcon],
  );

  // 온디맨드 내 빌드 비교: 유저가 [내 빌드 장착 비교] 탭/버튼을 클릭할 때만 호출한다.
  const runBuildCompare = useCallback(
    async (itemText: string, slot?: string, keepSlotsSnapshot = false) => {
      if (!itemText.trim()) return;
      const itemParsed = looksLikeItemClipboard(itemText) ? parseItemClipboard(itemText) : null;
      if (isNonEquippableItem(itemParsed)) return;
      const seq = ++requestSeq.current;

      setLoading(true);
      setError(null);
      if (!keepSlotsSnapshot) {
        setBlockedNorm(null);
      }

      try {
        const prepared = prepareBuild ? await prepareBuild() : null;
        const atRevision = prepared?.history?.revision ?? revision;
        if (seq !== requestSeq.current) return;

        if (slot && keepSlotsSnapshot) {
          const rawForSingle = verifiedEquipRaw || itemText;
          const res = await api.compareItem(state.sessionId, { itemText: rawForSingle, slot });
          if (seq !== requestSeq.current) return;
          setResult(res);
          setVerifiedEquipRaw(res.item.rawText || rawForSingle);
          setComparedText(itemText);
          setComparedRevision(atRevision);
          return;
        }

        const slotsRes = await api.compareItemSlots(state.sessionId, {
          raw: itemText,
          expectedRevision: atRevision ?? undefined,
          ...(slot ? { slots: [slot] } : { maxSlots: 2 }),
          noInputCache: true,
        });
        if (seq !== requestSeq.current) return;
        setSlotsResult(slotsRes);
        setBlockedNorm(null);

        const okEntries = slotsRes.results.filter((entry) => entry.ok);
        // 비영문(한국어·일본어) 고유 시세가 아직 비어 있다면 서버가 확정한 영문 이름/베이스로 보강한다.
        if (
          itemParsed &&
          itemParsed.lang !== "en" &&
          resolveEconomyQueryKind(itemParsed) === "unique" &&
          !economyState?.data?.available
        ) {
          const matchedItem = okEntries[0]?.item ?? slotsRes.results[0]?.item;
          if (matchedItem?.name) {
            void fetchEconomy(itemParsed, {
              name: matchedItem.name,
              base: matchedItem.base ?? null,
            });
          }
        }

        const verifiedRaw = slotsRes.normalization?.normalizedRaw?.trim() || itemText;
        setVerifiedEquipRaw(verifiedRaw);

        if (okEntries.length === 0) {
          setResult(null);
          setComparedText(itemText);
          setComparedRevision(slotsRes.revision ?? atRevision);
          const firstErr = slotsRes.results[0];
          setError({
            cause: new ApiError(
              firstErr?.errorMessage ||
                tKey("compare.error.noActiveSlot", "No active slot in this build can hold this item."),
              400,
              firstErr?.errorCode ?? "invalid_slot",
              { candidateSlots: slotsRes.candidateSlots },
            ),
          });
          return;
        }

        const chosenEntry = slot
          ? (okEntries.find((e) => e.slot === slot) ?? okEntries[0])
          : okEntries.reduce((best, cur) =>
              (cur.delta?.dps ?? Number.NEGATIVE_INFINITY) >
              (best.delta?.dps ?? Number.NEGATIVE_INFINITY)
                ? cur
                : best,
            );

        const singleRes = await api.compareItem(state.sessionId, {
          itemText: verifiedRaw,
          slot: chosenEntry.slot,
        });
        if (seq !== requestSeq.current) return;
        setResult(singleRes);
        setVerifiedEquipRaw(singleRes.item.rawText || verifiedRaw);
        setComparedText(itemText);
        setComparedRevision(slotsRes.revision ?? atRevision);
      } catch (err) {
        if (seq !== requestSeq.current) return;
        const normFromErr = extractNormalizationFromError(err);
        if (normFromErr) {
          setBlockedNorm(normFromErr);
          setSlotsResult(null);
        }
        setResult(null);
        setComparedText(null);
        setVerifiedEquipRaw(null);
        setError({ cause: err });
      } finally {
        if (seq === requestSeq.current) setLoading(false);
      }
    },
    [state.sessionId, revision, prepareBuild, fetchEconomy, verifiedEquipRaw, economyState?.data?.available, tKey],
  );

  // 모달이 열린 상태에서도 새 Ctrl+V 시세 조회가 바로 동작하도록 처리한다.
  useEffect(() => {
    if (handledPaste.current === pasted.seq) return;
    handledPaste.current = pasted.seq;
    if (!pasted.text) {
      setRawEditorOpen(true);
      textareaRef.current?.focus();
      return;
    }
    startPriceCheck(pasted.text);
  }, [pasted.seq, pasted.text, startPriceCheck]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !equipping) onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose, equipping]);

  const textChanged = (result !== null || slotsResult !== null) && comparedText !== text;
  const buildChanged = (result !== null || slotsResult !== null) && comparedRevision !== revision;
  const stale = textChanged || buildChanged;

  const handleOpenCompareView = () => {
    if (!equippable) return;
    setActiveView("compare");
    const needsCompute = !result || stale;
    if (needsCompute && !loading) {
      void runBuildCompare(text);
    }
  };

  const handleTextareaPaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const pastedText = e.clipboardData.getData("text/plain");
    if (!looksLikeItemText(pastedText)) return;
    e.preventDefault();
    startPriceCheck(pastedText);
  };

  const handleSelectSlot = useCallback(
    (slot: string) => {
      if (loading || textChanged || !comparedText) return;
      if (slot === result?.slot && !buildChanged) return;
      const keepSnapshot = Boolean(slotsResult && !buildChanged);
      void runBuildCompare(comparedText, slot, keepSnapshot);
    },
    [loading, textChanged, comparedText, result?.slot, buildChanged, slotsResult, runBuildCompare],
  );

  const handleEquip = async () => {
    if (!result || stale || equipping || busy || blockedNorm) return;
    const equipRaw = result.item.rawText || verifiedEquipRaw;
    if (!equipRaw) return;
    setEquipping(true);
    setError(null);
    try {
      if (prepareBuild) await prepareBuild(comparedRevision ?? undefined);
      const next = await api.equipItem(state.sessionId, {
        slot: result.slot,
        raw: equipRaw,
        expectedRevision: comparedRevision ?? undefined,
      });
      onEquipped(next);
      onClose();
    } catch (err) {
      setError({ cause: err });
      setEquipping(false);
    }
  };

  const candidateSlots = result?.candidateSlots ?? slotsResult?.candidateSlots ?? [];
  const displacedList = result ? result.displaced.map(slotLabel).join(", ") : "";
  const errorView = error ? compareError(error.cause, lang, tKey, slotLabel) : null;

  const displayPastedItem = useMemo(() => {
    if (!result) return null;
    if (
      parsed?.name &&
      (result.item.name === "Rare Item" || result.item.title === "Rare Item") &&
      parsed.name !== parsed.baseType
    ) {
      return {
        ...result.item,
        name: parsed.name,
        title: parsed.name,
      };
    }
    return result.item;
  }, [result, parsed]);

  const hasMultiSlotTopBar = Boolean(result && slotsResult && slotsResult.results.length > 1);
  const compareNorm: ClipboardNormalizationReport | null =
    slotsResult?.normalization ?? blockedNorm ?? null;
  const issueNormLines = useMemo(
    () => (compareNorm?.lines ?? []).filter((line) => line.status !== "ok"),
    [compareNorm],
  );

  // 비교 탭 버튼에 표시할 1줄 요약 배지(이미 계산된 경우에만 노출)
  const compareTabBadge = useMemo(() => {
    if (!result || stale) return null;
    const dps = fmtSlotDeltaLine(result.delta.dps, result.delta.dpsPct);
    const ehp = fmtSlotDeltaLine(result.delta.ehp, result.delta.ehpPct);
    if (dps.tone !== "is-zero") return `DPS ${dps.text}`;
    if (ehp.tone !== "is-zero") return `EHP ${ehp.text}`;
    return tKey("compare.noDelta", "No delta");
  }, [result, stale, tKey]);

  return createPortal(
    <div
      className="modal-backdrop"
      onClick={() => {
        if (!equipping) onClose();
      }}
    >
      <div
        className="modal-card item-cmp-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="item-cmp-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="item-cmp-head">
          <strong id="item-cmp-title" className="item-cmp-title">
            {tKey("compare.title", "Item Price Check")}
          </strong>
          <div className="item-cmp-head-controls">
            {parsed && decision && (
              <div className="item-cmp-seg" role="tablist" aria-label={tKey("compare.viewMode.aria", "View mode")}>
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeView === "price"}
                  className={`item-cmp-seg-btn ${activeView === "price" ? "is-active" : ""}`}
                  onClick={() => setActiveView("price")}
                >
                  {tKey("compare.tab.price", "Price Check")}
                </button>
                {equippable && (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeView === "compare"}
                    className={`item-cmp-seg-btn ${activeView === "compare" ? "is-active" : ""}`}
                    onClick={handleOpenCompareView}
                  >
                    {loading && <Loader2 size={12} className="spin" />}
                    <span>{tKey("compare.tab.build", "Build Compare")}</span>
                    {compareTabBadge && <span className="item-cmp-seg-meta">{compareTabBadge}</span>}
                  </button>
                )}
              </div>
            )}
            {parsed && (
              <button
                type="button"
                className="item-cmp-paste-btn"
                onClick={() => {
                  setRawEditorOpen((prev) => {
                    const next = !prev;
                    if (next) window.setTimeout(() => textareaRef.current?.select(), 0);
                    return next;
                  });
                }}
              >
                {rawEditorOpen
                  ? tKey("compare.hideRaw", "Hide Raw")
                  : tKey("compare.pasteNew", "Paste New")}
              </button>
            )}
            <button
              type="button"
              className="drawer-close-btn"
              disabled={equipping}
              onClick={onClose}
              aria-label={tKey("common.close", "Close")}
              title={tKey("compare.closeTitle", "Close (Esc)")}
            >
              <X size={16} />
            </button>
          </div>
        </div>

        <div className="item-cmp-body">
          {/* 원문 붙여넣기 에디터: 미파싱 상태이거나 상단 [다른 아이템]을 눌렀을 때만 노출 */}
          {(!parsed || rawEditorOpen) && (
            <div className="item-cmp-editor">
              <p className="item-cmp-hint">
                {tKey(
                  "compare.hint",
                  "Copy an in-game item with Ctrl+Alt+C (recommended) or Ctrl+C to check league price, roll quality, and trade filters instantly. Build comparison runs only on demand.",
                )}
              </p>
              <textarea
                ref={textareaRef}
                className="textarea-field item-cmp-input"
                value={text}
                spellCheck={false}
                placeholder={tKey(
                  "compare.placeholder",
                  "Item Class: Body Armours\nRarity: Unique\n...",
                )}
                aria-label={tKey("compare.inputAria", "Item text")}
                onChange={(e) => {
                  setText(e.target.value);
                  if (editorInvalidKind) setEditorInvalidKind(null);
                }}
                onPaste={handleTextareaPaste}
              />
              {editorInvalidKind && (
                <div className="error-banner item-cmp-error" role="alert">
                  <span>
                    {editorInvalidKind.kind === "unsupported_language"
                      ? formatItemNormalizationError(
                          {
                            blockCategory: "unsupported_language",
                            detectedLang: editorInvalidKind.detectedLang,
                          },
                          lang,
                          "compare",
                        ).message
                      : editorInvalidKind.kind === "single_mod"
                        ? tKey(
                            "compare.error.singleMod",
                            "A single modifier line cannot be price-checked or compared. Hover over the item in game and press Ctrl+C or Ctrl+Alt+C to copy the full item.",
                          )
                        : tKey(
                            "compare.error.partialHeader",
                            "The item class and rarity header is missing. Hover over the item in game and copy the full tooltip with Ctrl+C or Ctrl+Alt+C.",
                          )}
                  </span>
                </div>
              )}
              <div className="item-cmp-actions">
                {parsed && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setRawEditorOpen(false)}
                  >
                    {tKey("common.cancel", "Cancel")}
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-sm btn-gold"
                  disabled={!text.trim()}
                  onClick={() => startPriceCheck(text)}
                >
                  {tKey("compare.checkPrice", "Check Price")}
                </button>
              </div>
            </div>
          )}

          {/* 뷰 1 (기본): 시세 · 가치 판단 전용 화면 */}
          {activeView === "price" && parsed && decision && (
            <ItemDecisionCard
              game={state.game}
              lang={isKo ? "ko" : "en"}
              parsed={parsed}
              decision={decision}
              artUrl={artUrl ?? result?.item.iconUrl ?? null}
              activeLeague={activeLeague}
              economy={economyState}
              hideSlotGrid
              onLoadCraftCandidates={api.getCraftCandidates}
            />
          )}

          {/* 뷰 2 (온디맨드): 내 빌드 장착 비교 화면 — 유저가 클릭했을 때만 계산·노출 */}
          {activeView === "compare" && equippable && (
            <div className="item-cmp-compare-pane">
              {errorView && (
                <div className="error-banner item-cmp-error" role="alert">
                  <span>{errorView.message}</span>
                  {errorView.lines.length > 0 && (
                    <ul className="item-cmp-error-lines">
                      {errorView.lines.map((line, i) => (
                        <li key={`${i}-${line}`}>{line}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              {loading && !result && (
                <div className="item-cmp-loading">
                  <Loader2 size={16} className="spin" />
                  {tKey("compare.calculating", "Calculating build slot comparison…")}
                </div>
              )}

              {result && displayPastedItem && (
                <div className={`item-cmp-result ${stale || loading ? "is-stale" : ""}`}>
                  {hasMultiSlotTopBar && slotsResult ? (
                    <SlotImpactGrid
                      lang={isKo ? "ko" : "en"}
                      entries={slotsResult.results}
                      activeSlot={result.slot}
                      onSelectSlot={handleSelectSlot}
                      slotLabel={slotLabel}
                      title={tKey(
                        "compare.selectSlotTitle",
                        "Select Slot ({count} slots compared)",
                        { count: slotsResult.results.length },
                      )}
                    />
                  ) : (
                    candidateSlots.length > 1 && (
                      <div className="item-cmp-slots" role="group" aria-label={tKey("compare.slotGroupAria", "Slot to compare")}>
                        {candidateSlots.map((slot) => (
                          <button
                            key={slot}
                            type="button"
                            className={`item-cmp-slot-chip ${slot === result.slot ? "active" : ""}`}
                            aria-pressed={slot === result.slot}
                            disabled={loading || textChanged}
                            title={slot}
                            onClick={() => handleSelectSlot(slot)}
                          >
                            {slotLabel(slot)}
                          </button>
                        ))}
                      </div>
                    )
                  )}

                  <div className="item-cmp-items">
                    <CompareItemColumn
                      game={state.game}
                      label={`${tKey("compare.equippedLabel", "Equipped")} · ${slotLabel(result.slot)}`}
                      slotName={result.slot}
                      item={result.currentItem}
                      modDiff={modDiff?.current}
                      playerContext={playerContext}
                    />
                    <ArrowRight className="item-cmp-arrow" size={18} aria-hidden="true" />
                    <CompareItemColumn
                      game={state.game}
                      label={tKey("compare.pastedItemLabel", "Pasted item")}
                      slotName={result.slot}
                      item={displayPastedItem}
                      modDiff={modDiff?.pasted}
                      playerContext={playerContext}
                    />
                  </div>

                  <div className="item-cmp-grid">
                    {STAT_CARDS.map((card) => {
                      const delta = fmtStatDelta(
                        result.delta[card.key],
                        card.kind,
                        card.pct ? result.delta[card.pct] : null,
                      );
                      return (
                        <div key={card.key} className={`item-cmp-stat ${card.tone ? `is-${card.tone}` : ""}`}>
                          <span className="item-cmp-stat-label">
                            {card.labelKey ? tKey(card.labelKey, card.fallback) : card.fallback}
                          </span>
                          <strong className={`item-cmp-stat-delta ${delta.tone}`}>
                            {delta.text}
                            {delta.pct && <span className="item-cmp-stat-pct">{delta.pct}</span>}
                          </strong>
                          <span className="item-cmp-stat-range">
                            {fmtStatValue(result.before[card.key], card.kind)} →{" "}
                            {fmtStatValue(result.after[card.key], card.kind)}
                          </span>
                        </div>
                      );
                    })}
                  </div>

                  {result.displaced.length > 0 && (
                    <div className="item-cmp-warning" role="note">
                      <span>
                        {tKey(
                          "compare.displacedWarning",
                          "Equipping this also empties {slots}.",
                          { slots: displacedList },
                        )}
                      </span>
                    </div>
                  )}
                  {stale && (
                    <p className="item-cmp-stale">
                      {textChanged
                        ? tKey("compare.staleTextChanged", "The text changed. Compare again before equipping.")
                        : tKey("compare.staleBuildChanged", "The build changed. Compare again before equipping.")}
                    </p>
                  )}
                </div>
              )}

              {/* 비교 실행 시 PoB가 미반영/차단한 줄이 있을 때만 깔끔히 안내 */}
              {compareNorm && compareNorm.status !== "ok" && (
                <div className={`ov-norm status-${compareNorm.status}`}>
                  <button
                    type="button"
                    className="ov-norm-toggle"
                    aria-expanded={normOpen}
                    onClick={() => setNormOpen((v) => !v)}
                  >
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      {compareNorm.status === "partial"
                        ? tKey("compare.norm.partialTitle", "Unmodelled PoB Lines")
                        : tKey("compare.norm.blockedTitle", "Normalization Blocked")}
                      <span className={`ov-norm-badge status-${compareNorm.status}`}>
                        {compareNorm.status === "partial"
                          ? tKey("compare.norm.partialBadge", "{count} unmodelled", {
                              count: compareNorm.unresolvedLines.length,
                            })
                          : tKey("compare.norm.blockedBadge", "Blocked")}
                      </span>
                    </span>
                    {normOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                  </button>
                  {normOpen && (
                    <div className="ov-norm-body">
                      {compareNorm.status === "partial" && (
                        <div className="ov-norm-reason" style={{ marginBottom: 4 }}>
                          {tKey(
                            "compare.norm.partialDesc",
                            "These special mods are not currently modelled by PoB and are excluded from stat deltas.",
                          )}
                        </div>
                      )}
                      {issueNormLines.length > 0 ? (
                        issueNormLines.map((line, i) => (
                          <div key={`${i}-${line.original}`} className="ov-norm-line">
                            <span className={`ov-norm-line-status st-${line.status}`}>
                              {line.status === "ambiguous"
                                ? tKey("compare.norm.statusAmbiguous", "ambiguous")
                                : tKey("compare.norm.statusUnmodelled", "unmodelled")}
                            </span>
                            <div className="ov-norm-line-text">
                              <span className="ov-norm-orig">{line.original}</span>
                              {line.reason && <span className="ov-norm-reason">{line.reason}</span>}
                            </div>
                          </div>
                        ))
                      ) : (
                        <div className="ov-rule-reason">
                          {compareNorm.unresolvedLines.join(" / ") ||
                            tKey("compare.norm.noDetails", "No line details available.")}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {activeView === "compare" && equippable && (
          <div className="item-cmp-foot">
            <div className="item-cmp-foot-left">
              <button type="button" className="btn btn-sm" onClick={() => setActiveView("price")}>
                {tKey("compare.backToPrice", "← Back to Price Check")}
              </button>
            </div>
            <div className="item-cmp-foot-right">
              <button type="button" className="btn btn-sm" disabled={equipping} onClick={onClose}>
                {tKey("common.close", "Close")}
              </button>
              <button
                type="button"
                className="btn btn-sm btn-gold"
                disabled={!result || stale || loading || equipping || busy || Boolean(blockedNorm)}
                onClick={() => void handleEquip()}
              >
                {equipping && <Loader2 size={14} className="spin" />}
                {tKey("compare.equipToSlot", "Equip to this slot")}
                {result ? ` · ${slotLabel(result.slot)}` : ""}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
};
