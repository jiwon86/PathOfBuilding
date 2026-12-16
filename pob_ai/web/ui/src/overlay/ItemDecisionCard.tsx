// 웹(pobagent.com) 시세 판단 모달과 Tauri 2 경량 오버레이 공용
// 인게임 PoE 툴팁 + 시세 및 거래소 검색 조건 패널 (Three.js·패시브트리 등 무거운 모듈 의존 없음).

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronUp, Loader2, RefreshCw } from "lucide-react";
import divineOrbIcon from "../assets/currency/divine.webp";
import chaosOrbIcon from "../assets/currency/chaos.webp";
import exaltedOrbIcon from "../assets/currency/exalted.webp";
import { ItemTooltipHeader, ItemTooltipSeparator } from "../tooltip/ItemTooltipHeader";
import { resolveTooltipHeaderAssets } from "../tooltip/tooltipHeaderAssets";
import type {
  ClipboardNormalizationReport,
  EconomyLookupItem,
  EconomyLookupResponse,
  EconomyVariantQuote,
  GameId,
  ItemCompareSlotsResponse,
  ResistGapSummary,
  SlotCompareEntry,
} from "../types";
import type {
  EquipmentFilterKey,
  ParsedClipboardItem,
  ParsedItemProperty,
  ParsedModLine,
} from "./itemClipboardParser";
import type { ItemDecisionReport, ModNumericSpec, ModValuationRow } from "./itemDecisionRules";
import {
  CRAFT_COMPARISON_CACHE_MAX_AGE_SECS,
  CRAFT_SCAN_LIVE_INTERVAL_MS,
  computeCraftPriceDelta,
  evaluateCraftCompareBaseline,
  rankComparedCraftCandidates,
  type CraftCandidate,
  type CraftCandidatesResponse,
  type CraftPriceDeltaSummary,
  type CraftUpsideCompareOutcome,
  type CraftUpsideCompareRequest,
} from "./craftUpside";
import { PriceTrendModal } from "./PriceTrendModal";
import "./ItemDecisionCard.css";

export interface EconomyCardState {
  loading: boolean;
  data: EconomyLookupResponse | null;
  error?: string | null;
}

export interface SlotComparisonCardState {
  loading: boolean;
  data: ItemCompareSlotsResponse | null;
  activeSlot?: string | null;
  onSelectSlot?: (slot: string) => void;
  error?: string | null;
  blockedNormalization?: ClipboardNormalizationReport | null;
}

export type CorruptedFilterMode = "uncorrupted" | "corrupted" | "any";
export type TradeOnlineMode = "securable" | "online" | "any";

export interface LiveTradeFilterPayload {
  game: GameId;
  lang: "ko" | "en";
  league: string;
  raw: string;
  rarity: string;
  category: string;
  nameHint: string | null;
  baseHint: string | null;
  lockBase: boolean;
  corrupted: CorruptedFilterMode;
  minIlvl: number | null;
  onlineMode: TradeOnlineMode;
  selectedMods: Array<{
    rawLine: string;
    text: string;
    scope: string;
    /** 분열 옵션을 일반(explicit) 옵션으로 검색할 때만 명시적으로 "explicit"를 전달한다. */
    searchScope?: "explicit";
    minValue: number | null;
  }>;
  equipmentFilters?: Partial<Record<EquipmentFilterKey, number>>;
  /** 선택한 옵션이 전부 매칭 실패했을 때 사용자가 명시적으로 넓은 검색을 승인한 경우에만 true */
  allowUnmappedBroadSearch?: boolean;
}

export interface LiveTradeListing {
  priceAmount: number;
  priceCurrency: string;
  indexedAt?: string | null;
  accountName?: string | null;
  itemLevel?: number | null;
  corrupted: boolean;
  instantBuyout: boolean;
  itemName?: string | null;
  baseType?: string | null;
}

export interface LiveTradeResult {
  ok: boolean;
  queryId?: string | null;
  tradeUrl?: string | null;
  total: number;
  listings: LiveTradeListing[];
  mappedCount: number;
  /** 요청된 선택 옵션 줄 수 */
  selectedModCount?: number;
  /** 공식 거래소 사전에 매칭된 요청 줄 수 (합산 전) */
  matchedModCount?: number;
  /** 선택한 옵션이 모두 매칭 실패해 자동 넓은 검색을 보류한 상태 */
  blockedAllUnmapped?: boolean;
  unmappedMods: string[];
  queryFingerprint?: string | null;
  checkedAtUnix?: number | null;
  rateLimitWaitSecs?: number | null;
  error?: string | null;
}

export interface ItemDecisionCardProps {
  game?: GameId;
  lang: "ko" | "en";
  parsed: ParsedClipboardItem;
  decision: ItemDecisionReport;
  /** 로컬 ItemAssets에서 조회한 아이템 아트워크 URL (PoB 엔진 호출 불필요) */
  artUrl?: string | null;
  /** /api/economy/{game}/leagues에서 받은 현재 활성 리그 (희귀 아이템 거래소 링크용) */
  activeLeague?: string | null;
  economy?: EconomyCardState | null;
  slotComparison?: SlotComparisonCardState | null;
  slotLabel?: (slot: string) => string;
  compact?: boolean;
  hideSlotGrid?: boolean;
  /** 데스크톱 Tauri 오버레이에서 시스템 브라우저로 공식 거래소 URL을 열 때 사용하는 선택 핸들러 */
  onOpenTradeUrl?: (url: string) => void;
  /** 데스크톱 Tauri 오버레이에서 사용자 PC가 직접 GGG 공식 거래소 실매물 10건을 검색할 때 전달 */
  onLiveTradeSearch?: (payload: LiveTradeFilterPayload) => Promise<LiveTradeResult>;
  /** 데스크톱 오버레이에서 빈 접사 크래프팅 합법 후보를 온디맨드 1회 검증할 때 전달 */
  onLoadCraftCandidates?: (params: {
    game: GameId;
    league: string;
    raw: string;
    lang: "ko" | "en";
  }) => Promise<CraftCandidatesResponse>;
  /** 데스크톱 오버레이에서 선택한 후보 1개에 대해 기준+1 explicit 비교 검색을 단 1회 실행할 때 전달 */
  onCompareCraftCandidate?: (
    request: CraftUpsideCompareRequest<LiveTradeFilterPayload>,
  ) => Promise<CraftUpsideCompareOutcome>;
}

type CurrencyUnit = "divine" | "exalted" | "chaos";
type FilterMinRatio = 100 | 90 | 80;

const CURRENCY_META: Record<CurrencyUnit, { icon: string; ko: string; en: string }> = {
  divine: { icon: divineOrbIcon, ko: "신성한 오브", en: "Divine Orb" },
  exalted: { icon: exaltedOrbIcon, ko: "엑잘티드 오브", en: "Exalted Orb" },
  chaos: { icon: chaosOrbIcon, ko: "카오스 오브", en: "Chaos Orb" },
};

function fmtAmount(val: number): string {
  if (val >= 100) return Math.round(val).toLocaleString();
  if (val >= 10) return val.toFixed(1);
  if (val > 0 && val < 0.01) return "<0.01";
  return val.toFixed(2);
}

/** 크래프팅 재료비·호가 차이 표기: 정수(1, 12)는 소수점 없이 간결하게, 소수는 불필요한 끝자리 0을 제거한다. */
function fmtCraftAmount(val: number): string {
  if (Math.abs(val) >= 100) return Math.round(val).toLocaleString();
  if (Number.isInteger(val)) return val.toLocaleString();
  if (Math.abs(val) > 0 && Math.abs(val) < 0.05) return Number(val.toFixed(3)).toString();
  return Number(val.toFixed(2)).toString();
}

const CurrencyAmount: React.FC<{
  unit: CurrencyUnit;
  value: number;
  isKo: boolean;
  primary?: boolean;
}> = ({ unit, value, isKo, primary = false }) => {
  const meta = CURRENCY_META[unit];
  const label = isKo ? meta.ko : meta.en;
  return (
    <span
      className={`ov-orb-quote ${primary ? "is-primary" : "is-secondary"}`}
      title={`${fmtAmount(value)} ${label}`}
    >
      <span className="ov-orb-num">{fmtAmount(value)}</span>
      <img
        src={meta.icon}
        alt={label}
        width={24}
        height={24}
        className="ov-orb-icon"
        decoding="async"
      />
    </span>
  );
};

function buildCurrencyQuotes(
  item: Pick<EconomyLookupItem, "divineValue" | "exaltedValue" | "chaosValue">,
): Array<{ unit: CurrencyUnit; value: number }> {
  const div = typeof item.divineValue === "number" && Number.isFinite(item.divineValue) ? item.divineValue : null;
  const ex = typeof item.exaltedValue === "number" && Number.isFinite(item.exaltedValue) ? item.exaltedValue : null;
  const ch = typeof item.chaosValue === "number" && Number.isFinite(item.chaosValue) ? item.chaosValue : null;

  const quotes: Array<{ unit: CurrencyUnit; value: number }> = [];
  if (div != null && div >= 1) {
    quotes.push({ unit: "divine", value: div });
    if (ex != null && ex >= 0.01) quotes.push({ unit: "exalted", value: ex });
    if (ch != null && ch >= 0.01) quotes.push({ unit: "chaos", value: ch });
  } else if (ex != null && ex >= 0.1) {
    quotes.push({ unit: "exalted", value: ex });
    if (ch != null && ch >= 0.01) quotes.push({ unit: "chaos", value: ch });
    if (div != null && div >= 0.01) quotes.push({ unit: "divine", value: div });
  } else if (ch != null) {
    quotes.push({ unit: "chaos", value: ch });
    if (ex != null && ex >= 0.01) quotes.push({ unit: "exalted", value: ex });
    if (div != null && div >= 0.01) quotes.push({ unit: "divine", value: div });
  } else if (div != null) {
    quotes.push({ unit: "divine", value: div });
  }
  return quotes;
}

const MiniSparkline: React.FC<{ points: number[]; trend: "up" | "down" | "flat" }> = ({
  points,
  trend,
}) => {
  if (points.length < 2) return null;
  const w = 52;
  const h = 16;
  const pad = 2;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const coords = points
    .map((v, idx) => {
      const x = pad + (idx / (points.length - 1)) * (w - pad * 2);
      const y = h - pad - ((v - min) / span) * (h - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const stroke =
    trend === "up" ? "#7ee098" : trend === "down" ? "#f08a8a" : "#c8a567";
  return (
    <svg
      className="ov-sparkline"
      width={w}
      height={h}
      viewBox={`0 0 ${w} ${h}`}
      aria-hidden="true"
    >
      <polyline
        fill="none"
        stroke={stroke}
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
        points={coords}
      />
    </svg>
  );
};

function describeMarketVerdict(
  item: EconomyLookupItem,
  decision: ItemDecisionReport,
  isKo: boolean,
): { statusText: string; verdict: string } {
  const count = item.listingCount;
  const div = item.divineValue ?? 0;
  const ex = item.exaltedValue ?? 0;
  const ch = item.chaosValue ?? 0;
  const rolls = decision.rollSummary;

  if (item.kind === "exchange") {
    return {
      statusText:
        div >= 1
          ? isKo
            ? "고가 교환 품목"
            : "High-value exchange"
          : isKo
            ? "표준 교환 품목"
            : "Exchange item",
      verdict: isKo
        ? "화폐 거래소 기준 시세입니다. 최근 7일 추이와 거래액을 확인해 거래하세요."
        : "Standard exchange rate. Check the 7d trend and trade volume before listing.",
    };
  }

  const isHighPrice = div >= 1;
  const isMidPrice = !isHighPrice && (ex >= 15 || ch >= 20);
  const isFlood = count != null && count >= 500;

  if (isHighPrice) {
    return {
      statusText:
        rolls.perfectCount > 0
          ? isKo
            ? `고가 고유 · MAX ${rolls.perfectCount}`
            : `High-value · ${rolls.perfectCount} MAX`
          : isKo
            ? "고가 고유"
            : "High-value unique",
      verdict: isKo
        ? "디바인 단위 고가 매물입니다. 가변 롤과 미타락·소켓 조건을 정확히 맞춰 실매물을 확인하세요."
        : "Divine-tier unique. Match key variable rolls and corruption closely on the trade site.",
    };
  }
  if (isMidPrice) {
    return {
      statusText:
        rolls.perfectCount > 0
          ? isKo
            ? "중급 고유 · 상급 롤"
            : "Mid-tier · High roll"
          : isKo
            ? "중급 고유"
            : "Mid-tier unique",
      verdict: isKo
        ? rolls.perfectCount > 0
          ? `MAX 옵션이 ${rolls.perfectCount}개 있습니다. 상급 롤 매물 가격대를 따로 확인하세요.`
          : "참고 시세를 바닥선으로 보고 체크한 가변 롤 기준으로 거래소 매물을 비교하세요."
        : "Use the reference price as a floor and compare similar variable rolls.",
    };
  }
  if (isFlood && rolls.perfectCount > 0) {
    return {
      statusText: isKo ? "보급형 · MAX 롤 확인" : "Common · Check MAX",
      verdict: isKo
        ? `공급(${count?.toLocaleString()}건)이 많아 일반 롤은 최저가 구간이지만, MAX ${rolls.perfectCount}개 프리미엄 매물을 별도 확인해 보세요.`
        : `High supply (${count?.toLocaleString()}) keeps average rolls at floor, but check ${rolls.perfectCount} MAX roll premium.`,
    };
  }
  if (isFlood) {
    return {
      statusText: isKo ? "보급형 · 공급 많음" : "Common · High supply",
      verdict: isKo
        ? `공급(${count?.toLocaleString()}건)이 매우 많은 구간입니다. 최상급 롤이 아니면 하한가 빠른 처분 또는 상점·분해가 효율적입니다.`
        : `Heavily supplied (${count?.toLocaleString()} listings). Expect floor price unless top-rolled.`,
    };
  }
  return {
    statusText: isKo ? decision.marketVerdict.badgeKo : decision.marketVerdict.badgeEn,
    verdict: isKo ? decision.marketVerdict.headlineKo : decision.marketVerdict.headlineEn,
  };
}

function fmtRelativeIso(iso: string | null | undefined, isKo: boolean): string {
  if (!iso) return "";
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return "";
  return fmtRelativeUnix(Math.floor(ms / 1000), isKo) ?? "";
}

function resolveListingCurrencyUnit(raw: string): CurrencyUnit | null {
  const low = raw.trim().toLowerCase();
  if (low === "divine" || low === "div") return "divine";
  if (low === "exalted" || low === "exalt" || low === "ex") return "exalted";
  if (low === "chaos" || low === "c") return "chaos";
  return null;
}

function formatMinorCurrencyLabel(raw: string, isKo: boolean): string {
  const low = raw.trim().toLowerCase();
  const map: Record<string, [string, string]> = {
    alch: ["연금술", "Alch"],
    regal: ["제왕", "Regal"],
    vaal: ["바알", "Vaal"],
    annul: ["소멸", "Annul"],
    chance: ["기회", "Chance"],
    mirror: ["거울", "Mirror"],
    aug: ["확장", "Aug"],
    transmute: ["변환", "Trans"],
    artificer: ["장인", "Artif"],
    gcp: ["세공사", "GCP"],
  };
  const hit = map[low];
  if (hit) return isKo ? hit[0] : hit[1];
  return raw;
}

interface EquipmentPropFilterSpec {
  key: EquipmentFilterKey;
  label: string;
  valueText: string;
  augmented?: boolean;
  subTag?: string;
  numericValue: number;
  step: number;
  decimals: number;
  unitSuffix: string;
  /** true이면 수치 완화(90%/80%) 프리셋이 최소값에 반영된다(DPS·방어·정신력). */
  scalable: boolean;
  copyLabelKo: string;
  copyLabelEn: string;
}

function classifyPropertyFilterKey(
  prop: ParsedItemProperty,
  stats: ParsedClipboardItem["equipmentStats"],
  singleElemLine: boolean,
): EquipmentFilterKey | null {
  const k = prop.label.trim().toLowerCase();
  if (/^(?:physical damage|물리 피해)$/.test(k)) {
    return stats.pdps != null ? "pdps" : stats.avgDamage != null ? "damage" : null;
  }
  if (/^(?:elemental damage|원소 피해|fire damage|화염 피해|cold damage|냉기 피해|lightning damage|번개 피해)$/.test(k)) {
    return singleElemLine && stats.edps != null ? "edps" : null;
  }
  if (/^(?:critical (?:hit|strike) chance|치명타(?: 명중)? 확률)$/.test(k) && stats.crit != null) {
    return "crit";
  }
  if (/^(?:attacks per second|초당 공격 횟수|공격 속도)$/.test(k) && stats.aps != null) {
    return "aps";
  }
  if (/^(?:armour|방어도)$/.test(k) && stats.armour != null) {
    return "ar";
  }
  if (/^(?:evasion rating|회피(?: 수치)?)$/.test(k) && stats.evasion != null) {
    return "ev";
  }
  if (/^(?:energy shield|에너지 보호막)$/.test(k) && stats.energyShield != null) {
    return "es";
  }
  if (/^(?:block chance|chance to block|막기 확률)$/.test(k) && stats.block != null) {
    return "block";
  }
  if (/^(?:spirit|정신력)$/.test(k) && stats.spirit != null) {
    return "spirit";
  }
  return null;
}

function resolveModTradeScope(row: ModValuationRow): string {
  if (row.mod.isRune) return "rune";
  if (row.mod.isEnchant) return "enchant";
  if (row.mod.isImplicit) return "implicit";
  if (row.mod.isFractured) return "fractured";
  if (row.mod.isDesecrated) return "desecrated";
  if (row.mod.isCrafted) return "crafted";
  return "explicit";
}

function fmtRelativeUnix(unixSec: number | null | undefined, isKo: boolean): string | null {
  if (typeof unixSec !== "number" || !Number.isFinite(unixSec) || unixSec <= 0) return null;
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - unixSec));
  if (diffSec < 60) return isKo ? "방금 전" : "just now";
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return isKo ? `${mins}분 전` : `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 48) return isKo ? `${hrs}시간 전` : `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return isKo ? `${days}일 전` : `${days}d ago`;
}

function roundTo(val: number, decimals: number): number {
  const factor = 10 ** decimals;
  return Math.round(val * factor) / factor;
}

/** 비율(100/90/80%) 적용 시 음수 부호·소수점 정밀도(0.57 등)·실제 롤 하한을 정직하게 유지한다. */
function calcMinSearchValue(spec: ModNumericSpec, ratio: FilterMinRatio): number {
  if (ratio === 100) return spec.value;
  if (spec.hasExactRange) {
    // 실제 구간이 있으면 min..rolled 사이에서 완화한다(음수 -4도 부호를 유지하며 하한쪽으로 자연스럽게 완화).
    const span = spec.value - spec.min;
    const target = spec.value - span * ((100 - ratio) / 100);
    const rounded = spec.decimals > 0 ? roundTo(target, spec.decimals) : Math.floor(target);
    return Math.max(spec.min, Math.min(spec.max, rounded));
  }
  const scaled = (spec.value * ratio) / 100;
  return spec.decimals > 0 ? roundTo(scaled, spec.decimals) : Math.floor(scaled);
}

function clampNum(val: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, val));
}

function fmtRollRangeLabel(mod: ParsedModLine): string | null {
  if (mod.rolls.length === 0) return null;
  if (mod.rolls.length === 1) {
    const r = mod.rolls[0];
    return `${r.min}–${r.max}`;
  }
  const first = mod.rolls[0];
  const last = mod.rolls[mod.rolls.length - 1];
  return `${first.min}–${first.max} ~ ${last.min}–${last.max}`;
}

/** 활성 리그가 있을 때만 리그 경로로 연결하고, 리그 미확인 시 Standard로 추측하지 않고 검색 루트를 연다. */
function buildOfficialTradeUrl(game: GameId, isKo: boolean, league: string | null | undefined): string {
  const host = isKo ? "https://kr.pathofexile.com" : "https://www.pathofexile.com";
  const trimmed = league?.trim() ?? "";
  if (game === "poe2") {
    return trimmed
      ? `${host}/trade2/search/poe2/${encodeURIComponent(trimmed)}`
      : `${host}/trade2/search/poe2`;
  }
  return trimmed
    ? `${host}/trade/search/${encodeURIComponent(trimmed)}`
    : `${host}/trade/search`;
}

function cleanChipModLabel(row: ModValuationRow, isKo: boolean): string {
  const tag = isKo ? row.tagKo : row.tagEn;
  if (tag) return tag;
  return (
    row.mod.text
      .replace(/\s*[+-]?\d+(?:\.\d+)?(?:~\d+(?:\.\d+)?)?%?\s*(?:증가|감소|추가)?$/i, "")
      .trim() || row.mod.text
  );
}

function fmtVariantLabel(v: EconomyVariantQuote, isKo: boolean): string {
  const parts: string[] = [];
  if (v.links != null) parts.push(`${v.links}L`);
  if (v.variant) parts.push(v.variant);
  if (v.corrupted === true) parts.push(isKo ? "타락" : "Corrupted");
  if (parts.length === 0) return isKo ? "기본" : "Base";
  return parts.join(" · ");
}

export function fmtSlotDeltaLine(
  delta: number | null | undefined,
  pct: number | null | undefined,
): { text: string; tone: "is-pos" | "is-neg" | "is-zero" } {
  if (typeof delta !== "number" || !Number.isFinite(delta)) {
    return { text: "-", tone: "is-zero" };
  }
  const rounded = Math.abs(delta) < 100 ? Math.round(delta * 10) / 10 : Math.round(delta);
  if (rounded === 0) return { text: "0", tone: "is-zero" };
  const absText =
    Math.abs(rounded) >= 1_000_000
      ? `${(Math.abs(rounded) / 1_000_000).toFixed(2)}M`
      : Math.abs(rounded) >= 100
        ? Math.round(Math.abs(rounded)).toLocaleString()
        : Math.abs(rounded).toFixed(1);
  const sign = rounded > 0 ? "+" : "-";
  const pctStr =
    typeof pct === "number" && Number.isFinite(pct)
      ? ` (${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%)`
      : "";
  return {
    text: `${sign}${absText}${pctStr}`,
    tone: rounded > 0 ? "is-pos" : "is-neg",
  };
}

export interface ResistBadge {
  key: string;
  label: string;
  tone: "is-short" | "is-fixed" | "is-neutral";
}

export function summarizeResistGap(gap: ResistGapSummary | null, isKo: boolean): ResistBadge[] {
  if (!gap) return [];
  const elements: Array<{
    key: "fire" | "cold" | "lightning" | "chaos";
    ko: string;
    en: string;
  }> = [
    { key: "fire", ko: "화염", en: "Fire" },
    { key: "cold", ko: "냉기", en: "Cold" },
    { key: "lightning", ko: "번개", en: "Light" },
    { key: "chaos", ko: "카오스", en: "Chaos" },
  ];
  const badges: ResistBadge[] = [];
  for (const el of elements) {
    const beforeMissing = gap.before?.[el.key]?.missing;
    const afterMissing = gap.after?.[el.key]?.missing;
    const labelName = isKo ? el.ko : el.en;
    if (typeof afterMissing === "number" && Number.isFinite(afterMissing) && afterMissing > 0) {
      const grew =
        typeof beforeMissing === "number" && Number.isFinite(beforeMissing) && afterMissing > beforeMissing;
      badges.push({
        key: el.key,
        label: isKo
          ? `${labelName} ${Math.round(afterMissing)}% 부족${grew ? " ↑" : ""}`
          : `${labelName} -${Math.round(afterMissing)}% cap`,
        tone: "is-short",
      });
    } else if (
      typeof beforeMissing === "number" &&
      Number.isFinite(beforeMissing) &&
      beforeMissing > 0 &&
      afterMissing === 0
    ) {
      badges.push({
        key: el.key,
        label: isKo ? `${labelName} 상한 충족` : `${labelName} capped`,
        tone: "is-fixed",
      });
    }
  }
  return badges;
}

/** 다중 슬롯 교체 영향 선택 그리드 — 비교 탭 상단과 오버레이 비교 패널 양쪽에서 재사용한다. */
export const SlotImpactGrid: React.FC<{
  lang: "ko" | "en";
  entries: SlotCompareEntry[];
  activeSlot?: string | null;
  onSelectSlot?: (slot: string) => void;
  slotLabel?: (slot: string) => string;
  title?: string;
}> = ({ lang, entries, activeSlot, onSelectSlot, slotLabel, title }) => {
  if (entries.length === 0) return null;
  const isKo = lang === "ko";
  const t = (ko: string, en: string) => (isKo ? ko : en);
  const renderSlotName = (slot: string) => (slotLabel ? slotLabel(slot) : slot);

  return (
    <div className="ov-slots-section">
      {title && (
        <div className="ov-section-title">
          <span>{title}</span>
        </div>
      )}
      <div className="ov-slots-grid">
        {entries.map((entry) => {
          const isActive = activeSlot === entry.slot;
          const dps = fmtSlotDeltaLine(entry.delta?.dps, entry.delta?.dpsPct);
          const ehp = fmtSlotDeltaLine(entry.delta?.ehp, entry.delta?.ehpPct);
          const resBadges = summarizeResistGap(entry.resistGap, isKo);
          return (
            <button
              key={entry.slot}
              type="button"
              className={`ov-slot-card ${isActive ? "is-active" : ""}`}
              disabled={!entry.ok || !onSelectSlot}
              aria-pressed={isActive}
              onClick={() => onSelectSlot?.(entry.slot)}
            >
              <div className="ov-slot-top">
                <span className="ov-slot-name">{renderSlotName(entry.slot)}</span>
                <span className="ov-slot-cur" title={entry.currentItem?.name ?? undefined}>
                  {entry.currentItem?.name || t("빈 슬롯", "Empty slot")}
                </span>
              </div>
              {entry.ok ? (
                <>
                  <div className="ov-slot-metrics">
                    <div className="ov-slot-metric">
                      <span className="ov-slot-metric-k">DPS</span>
                      <span className={`ov-slot-metric-v ${dps.tone}`}>{dps.text}</span>
                    </div>
                    <div className="ov-slot-metric">
                      <span className="ov-slot-metric-k">EHP</span>
                      <span className={`ov-slot-metric-v ${ehp.tone}`}>{ehp.text}</span>
                    </div>
                  </div>
                  {resBadges.length > 0 && (
                    <div className="ov-slot-res-row">
                      {resBadges.map((b) => (
                        <span key={b.key} className={`ov-res-chip ${b.tone}`}>
                          {b.label}
                        </span>
                      ))}
                    </div>
                  )}
                  {entry.displaced.length > 0 && (
                    <div className="ov-slot-res-row">
                      <span className="ov-res-chip is-neutral">
                        {t("연동 해제:", "Empties:")} {entry.displaced.map(renderSlotName).join(", ")}
                      </span>
                    </div>
                  )}
                </>
              ) : (
                <div className="ov-slot-err">
                  {entry.errorMessage || t("이 슬롯에서 비교할 수 없습니다.", "Cannot compare in this slot.")}
                </div>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
};

export const ItemDecisionCard: React.FC<ItemDecisionCardProps> = ({
  game = "poe2",
  lang,
  parsed,
  decision,
  artUrl,
  activeLeague,
  economy,
  slotComparison,
  slotLabel,
  compact = false,
  hideSlotGrid = false,
  onOpenTradeUrl,
  onLiveTradeSearch,
  onLoadCraftCandidates,
  onCompareCraftCandidate,
}) => {
  const isKo = lang === "ko";
  const t = (ko: string, en: string) => (isKo ? ko : en);

  const normalization: ClipboardNormalizationReport | null =
    slotComparison?.data?.normalization ?? slotComparison?.blockedNormalization ?? null;

  const showNormWarning = normalization != null && normalization.status !== "ok";
  const [normOpen, setNormOpen] = useState(true);
  const [guideDetailOpen, setGuideDetailOpen] = useState(false);
  const [filterRatio, setFilterRatio] = useState<FilterMinRatio>(
    decision.initialFilterPlan.filterRatio,
  );
  const [customMins, setCustomMins] = useState<Record<string, string>>({});
  const [corruptedFilter, setCorruptedFilter] = useState<CorruptedFilterMode>(
    parsed.corrupted ? "corrupted" : "uncorrupted",
  );
  const [lockBase, setLockBase] = useState<boolean>(decision.initialFilterPlan.lockBase);
  const [onlineMode, setOnlineMode] = useState<TradeOnlineMode>(
    game === "poe2" ? "securable" : "online",
  );
  const [lockIlvl, setLockIlvl] = useState(decision.initialFilterPlan.lockIlvl);
  const [minIlvlInput, setMinIlvlInput] = useState<string>(
    parsed.itemLevel != null ? String(parsed.itemLevel) : "",
  );
  const [checkedProps, setCheckedProps] = useState<Partial<Record<EquipmentFilterKey, boolean>>>({});
  const [customPropMins, setCustomPropMins] = useState<Partial<Record<EquipmentFilterKey, string>>>({});
  const [fracturedAsExplicit, setFracturedAsExplicit] = useState<Record<string, boolean>>({});
  const [copiedKind, setCopiedKind] = useState<string | null>(null);
  const [artFailed, setArtFailed] = useState(false);
  const [trendModalOpen, setTrendModalOpen] = useState(false);
  const [readyForRaw, setReadyForRaw] = useState<string | null>(null);
  const [liveTrade, setLiveTrade] = useState<{
    loading: boolean;
    data: LiveTradeResult | null;
    fingerprint: string | null;
  }>({ loading: false, data: null, fingerprint: null });
  const [craftOpen, setCraftOpen] = useState(false);
  const [craftExpandSeq, setCraftExpandSeq] = useState(0);
  const [craftCandidates, setCraftCandidates] = useState<{
    loading: boolean;
    data: CraftCandidatesResponse | null;
    error: string | null;
    key: string | null;
  }>({ loading: false, data: null, error: null, key: null });
  const [craftCompareById, setCraftCompareById] = useState<
    Record<
      string,
      {
        loading: boolean;
        outcome: CraftUpsideCompareOutcome | null;
        error: string | null;
        fingerprint: string | null;
      }
    >
  >({});
  const [extraCraftCandidateIds, setExtraCraftCandidateIds] = useState<string[]>([]);
  const [craftPickerOpen, setCraftPickerOpen] = useState(false);
  const [craftScan, setCraftScan] = useState<{
    running: boolean;
    current: number;
    total: number;
    stopReasonKo: string | null;
    stopReasonEn: string | null;
    completedAllTop: boolean;
  }>({
    running: false,
    current: 0,
    total: 0,
    stopReasonKo: null,
    stopReasonEn: null,
    completedAllTop: false,
  });
  const liveTradeSeqRef = useRef(0);
  const craftCandidatesSeqRef = useRef(0);
  const craftCompareSeqRef = useRef(0);
  const craftCompareBusyRef = useRef(false);
  const craftScanAbortRef = useRef(false);
  const craftExpandSeqRef = useRef(0);
  const autoComparedExpandSeqRef = useRef(0);
  /** 개별 비교·스캔 재시작을 통틀어 마지막 비캐시 실조회 종료 시각을 추적해 1.2초 간격을 유지한다. */
  const lastLiveCraftFetchEndMsRef = useRef(0);
  const autoSearchedRawRef = useRef<string | null>(null);
  const lastResetRawRef = useRef<string | null>(null);

  useEffect(() => {
    setArtFailed(false);
  }, [artUrl, parsed.raw]);

  const showArtPane = Boolean(artUrl && !artFailed && !compact);

  const allModRows = useMemo(
    () => [...decision.implicitRows, ...decision.modRows],
    [decision.implicitRows, decision.modRows],
  );

  // 초기 추천 필터(스탯·옵션·비율·커스텀값) 적용 단일 함수 — 캡처 초기화와 '핵심만' 복원 공용
  const [checkedIds, setCheckedIds] = useState<Record<string, boolean>>({});
  const applyRecommendedSelection = useCallback(
    (plan: ItemDecisionReport["initialFilterPlan"]) => {
      const nextMods: Record<string, boolean> = {};
      for (const id of plan.checkedModIds) {
        nextMods[id] = true;
      }
      const nextProps: Partial<Record<EquipmentFilterKey, boolean>> = {};
      for (const key of plan.checkedPropKeys) {
        nextProps[key as EquipmentFilterKey] = true;
      }
      setCheckedIds(nextMods);
      setCheckedProps(nextProps);
      setFilterRatio(plan.filterRatio);
      setCustomMins({});
      setCustomPropMins({});
    },
    [],
  );

  // 새 아이템 원문이 들어올 때만 전체 필터 상태를 초기화해 재렌더·시세 갱신 중 사용자 편집이 지워지지 않게 한다.
  useEffect(() => {
    const resetKey = `${game}:${parsed.raw}`;
    if (lastResetRawRef.current === resetKey) return;
    lastResetRawRef.current = resetKey;
    const plan = decision.initialFilterPlan;
    applyRecommendedSelection(plan);
    setCorruptedFilter(parsed.corrupted ? "corrupted" : "uncorrupted");
    setLockBase(plan.lockBase);
    setOnlineMode(game === "poe2" ? "securable" : "online");
    setLockIlvl(plan.lockIlvl);
    setMinIlvlInput(parsed.itemLevel != null ? String(parsed.itemLevel) : "");
    setFracturedAsExplicit({});
    setCopiedKind(null);
    setTrendModalOpen(false);
    liveTradeSeqRef.current += 1;
    craftCandidatesSeqRef.current += 1;
    craftCompareSeqRef.current += 1;
    craftCompareBusyRef.current = false;
    craftScanAbortRef.current = true;
    craftExpandSeqRef.current = 0;
    autoComparedExpandSeqRef.current = 0;
    autoSearchedRawRef.current = null;
    setLiveTrade({ loading: false, data: null, fingerprint: null });
    setCraftOpen(false);
    setCraftExpandSeq(0);
    setCraftCandidates({ loading: false, data: null, error: null, key: null });
    setCraftCompareById({});
    setExtraCraftCandidateIds([]);
    setCraftPickerOpen(false);
    setCraftScan({
      running: false,
      current: 0,
      total: 0,
      stopReasonKo: null,
      stopReasonEn: null,
      completedAllTop: false,
    });
    setReadyForRaw(parsed.raw);
  }, [
    game,
    parsed.raw,
    parsed.corrupted,
    parsed.itemLevel,
    decision.initialFilterPlan,
    applyRecommendedSelection,
  ]);

  const displayName = parsed.name || parsed.baseType || t("알 수 없는 아이템", "Unknown item");
  const isRunic = game === "poe2" && parsed.isRunic;
  const { borderColor } = resolveTooltipHeaderAssets(game, parsed.headerKind, {
    lines: parsed.headerSubtitle ? "double" : "single",
    runic: isRunic,
  });
  const separator = <ItemTooltipSeparator game={game} kind={parsed.headerKind} />;
  const copyNameTarget =
    parsed.rarity === "rare" ? parsed.baseType || displayName : displayName;

  const showEconomy =
    economy != null &&
    (economy.loading ||
      economy.data != null ||
      Boolean(economy.error) ||
      decision.role === "unique_reference" ||
      decision.role === "exchange_currency");

  const ecoItem = economy?.data?.available ? economy.data.item : null;
  const variantQuotes = economy?.data?.variants ?? [];
  const currencyQuotes = useMemo(
    () => (ecoItem ? buildCurrencyQuotes(ecoItem) : []),
    [ecoItem],
  );

  const marketMeta = useMemo(
    () => (ecoItem ? describeMarketVerdict(ecoItem, decision, isKo) : null),
    [ecoItem, decision, isKo],
  );

  const change7d =
    typeof ecoItem?.priceChange7d === "number" && Number.isFinite(ecoItem.priceChange7d)
      ? ecoItem.priceChange7d
      : null;
  const sparkPoints = Array.isArray(ecoItem?.sparkline) ? ecoItem.sparkline : [];
  const sparkTrend: "up" | "down" | "flat" =
    change7d != null && change7d > 1
      ? "up"
      : change7d != null && change7d < -1
        ? "down"
        : "flat";

  const statusText =
    marketMeta?.statusText ??
    (isKo ? decision.marketVerdict.badgeKo : decision.marketVerdict.badgeEn);
  const verdictHeadline =
    marketMeta?.verdict ??
    (isKo ? decision.marketVerdict.headlineKo : decision.marketVerdict.headlineEn);

  const checkedModRows = useMemo(
    () => allModRows.filter((row) => Boolean(checkedIds[row.id])),
    [allModRows, checkedIds],
  );

  const fracturedModRows = useMemo(
    () => allModRows.filter((row) => row.mod.isFractured),
    [allModRows],
  );
  const allFracturedAsExplicit =
    fracturedModRows.length > 0 &&
    fracturedModRows.every((row) => Boolean(fracturedAsExplicit[row.id]));
  const anyFracturedAsExplicit = fracturedModRows.some((row) =>
    Boolean(fracturedAsExplicit[row.id]),
  );

  const setAllFracturedMode = useCallback(
    (asExplicit: boolean) => {
      if (!asExplicit) {
        setFracturedAsExplicit({});
        return;
      }
      const next: Record<string, boolean> = {};
      for (const row of fracturedModRows) {
        next[row.id] = true;
      }
      setFracturedAsExplicit(next);
    },
    [fracturedModRows],
  );

  const toggleSingleFracturedMode = useCallback((rowId: string) => {
    setFracturedAsExplicit((prev) => ({
      ...prev,
      [rowId]: !prev[rowId],
    }));
  }, []);

  const hasAnyAdjustableMod = useMemo(
    () => allModRows.some((row) => row.numericSpec != null),
    [allModRows],
  );

  // 구조 잠금 조건(희귀도/고유명/베이스/분열) — 타락·iLvl은 검색 초안 컨트롤이 단일 소유한다.
  const structuralLocks = useMemo(
    () =>
      decision.lockedFilters.filter(
        (rule) =>
          !rule.id.startsWith("mod_") &&
          rule.id !== "corrupted" &&
          rule.id !== "corrupted_state",
      ),
    [decision.lockedFilters],
  );

  const showConditionControls =
    parsed.rarity !== "currency" &&
    parsed.rarity !== "gem" &&
    parsed.category !== "currency" &&
    parsed.category !== "rune" &&
    parsed.category !== "soul_core" &&
    parsed.category !== "gem";

  const effectiveMinIlvl = useMemo(() => {
    const num = Number.parseInt(minIlvlInput, 10);
    if (Number.isFinite(num) && num >= 1 && num <= 100) return num;
    return parsed.itemLevel;
  }, [minIlvlInput, parsed.itemLevel]);

  const slotEntries: SlotCompareEntry[] = slotComparison?.data?.results ?? [];
  const hasSlotSection = !hideSlotGrid && slotEntries.length > 0;

  const uncertaintyNotes = isKo ? decision.uncertaintyNotesKo : decision.uncertaintyNotesEn;
  const inGameSteps = isKo ? decision.inGameStepsKo : decision.inGameStepsEn;

  const issueNormLines = useMemo(
    () => (normalization?.lines ?? []).filter((line) => line.status !== "ok"),
    [normalization],
  );

  const toggleModRow = (id: string) => {
    setCheckedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const applyRatioPreset = (ratio: FilterMinRatio) => {
    setFilterRatio(ratio);
    setCustomMins({});
    setCustomPropMins({});
  };

  const selectCoreModsOnly = () => {
    // 베이스·타락·거래 상태·직접 설정 iLvl은 유지하고 추천 옵션·스탯·비율만 복원한다.
    applyRecommendedSelection(decision.initialFilterPlan);
  };

  const clearAllMods = () => {
    setCheckedIds({});
    setCheckedProps({});
    setLockIlvl(false);
  };

  // 아이템 유형에 실제로 존재하는 상단 기본 스탯(퀄리티·물리/원소/총 DPS·치명·공속·방어도·회피·ES·막기·정신력·홈)을
  // 툴팁 내 검색 가능 필터 행으로 구성한다.
  const equipmentPropRows = useMemo<Array<{ spec: EquipmentPropFilterSpec | null; plain?: ParsedItemProperty }>>(() => {
    const stats = parsed.equipmentStats;
    const rows: Array<{ spec: EquipmentPropFilterSpec | null; plain?: ParsedItemProperty }> = [];
    const seenKeys = new Set<EquipmentFilterKey>();

    if (parsed.quality != null && parsed.quality > 0) {
      seenKeys.add("quality");
      rows.push({
        spec: {
          key: "quality",
          label: isKo ? "퀄리티" : "Quality",
          valueText: `+${parsed.quality}%`,
          augmented: true,
          numericValue: parsed.quality,
          step: 1,
          decimals: 0,
          unitSuffix: "%",
          scalable: false,
          copyLabelKo: "퀄리티",
          copyLabelEn: "Quality",
        },
      });
    }

    const elemPropCount = parsed.properties.filter((p) =>
      /^(?:elemental damage|원소 피해|fire damage|화염 피해|cold damage|냉기 피해|lightning damage|번개 피해)$/i.test(
        p.label.trim(),
      ),
    ).length;
    const singleElemLine = elemPropCount === 1;

    for (const prop of parsed.properties) {
      const fk = classifyPropertyFilterKey(prop, stats, singleElemLine);
      if (fk && !seenKeys.has(fk)) {
        seenKeys.add(fk);
        let spec: EquipmentPropFilterSpec | null = null;
        if (fk === "pdps" && stats.pdps != null) {
          spec = {
            key: "pdps",
            label: prop.label,
            valueText: prop.value,
            augmented: prop.augmented,
            subTag: `pDPS ${Math.round(stats.pdps)}`,
            numericValue: Math.round(stats.pdps),
            step: 1,
            decimals: 0,
            unitSuffix: "",
            scalable: true,
            copyLabelKo: "물리 DPS",
            copyLabelEn: "pDPS",
          };
        } else if (fk === "damage" && stats.avgDamage != null) {
          spec = {
            key: "damage",
            label: prop.label,
            valueText: prop.value,
            augmented: prop.augmented,
            numericValue: Math.round(stats.avgDamage),
            step: 1,
            decimals: 0,
            unitSuffix: "",
            scalable: true,
            copyLabelKo: "평균 피해",
            copyLabelEn: "Avg Damage",
          };
        } else if (fk === "edps" && stats.edps != null) {
          spec = {
            key: "edps",
            label: prop.label,
            valueText: prop.value,
            augmented: prop.augmented,
            subTag: `eDPS ${Math.round(stats.edps)}`,
            numericValue: Math.round(stats.edps),
            step: 1,
            decimals: 0,
            unitSuffix: "",
            scalable: true,
            copyLabelKo: "원소 DPS",
            copyLabelEn: "eDPS",
          };
        } else if (fk === "crit" && stats.crit != null) {
          spec = {
            key: "crit",
            label: prop.label,
            valueText: prop.value,
            augmented: prop.augmented,
            numericValue: stats.crit,
            step: 0.1,
            decimals: 2,
            unitSuffix: "%",
            scalable: false,
            copyLabelKo: "치명타 확률",
            copyLabelEn: "Crit",
          };
        } else if (fk === "aps" && stats.aps != null) {
          spec = {
            key: "aps",
            label: prop.label,
            valueText: prop.value,
            augmented: prop.augmented,
            numericValue: stats.aps,
            step: 0.05,
            decimals: 2,
            unitSuffix: "",
            scalable: false,
            copyLabelKo: "공격 속도",
            copyLabelEn: "APS",
          };
        } else if (fk === "ar" && stats.armour != null) {
          spec = {
            key: "ar",
            label: prop.label,
            valueText: prop.value,
            augmented: prop.augmented,
            numericValue: stats.armour,
            step: 1,
            decimals: 0,
            unitSuffix: "",
            scalable: true,
            copyLabelKo: "방어도",
            copyLabelEn: "Armour",
          };
        } else if (fk === "ev" && stats.evasion != null) {
          spec = {
            key: "ev",
            label: prop.label,
            valueText: prop.value,
            augmented: prop.augmented,
            numericValue: stats.evasion,
            step: 1,
            decimals: 0,
            unitSuffix: "",
            scalable: true,
            copyLabelKo: "회피",
            copyLabelEn: "Evasion",
          };
        } else if (fk === "es" && stats.energyShield != null) {
          spec = {
            key: "es",
            label: prop.label,
            valueText: prop.value,
            augmented: prop.augmented,
            numericValue: stats.energyShield,
            step: 1,
            decimals: 0,
            unitSuffix: "",
            scalable: true,
            copyLabelKo: "에너지 보호막",
            copyLabelEn: "ES",
          };
        } else if (fk === "block" && stats.block != null) {
          spec = {
            key: "block",
            label: prop.label,
            valueText: prop.value,
            augmented: prop.augmented,
            numericValue: stats.block,
            step: 1,
            decimals: 0,
            unitSuffix: "%",
            scalable: false,
            copyLabelKo: "막기 확률",
            copyLabelEn: "Block",
          };
        } else if (fk === "spirit" && stats.spirit != null) {
          spec = {
            key: "spirit",
            label: prop.label,
            valueText: prop.value,
            augmented: prop.augmented,
            numericValue: stats.spirit,
            step: 1,
            decimals: 0,
            unitSuffix: "",
            scalable: true,
            copyLabelKo: "정신력",
            copyLabelEn: "Spirit",
          };
        }
        if (spec) {
          rows.push({ spec });
          continue;
        }
      }
      rows.push({ spec: null, plain: prop });
    }

    // 복합 원소 피해(화염+냉기 등)가 2줄 이상이면 원소 DPS 합산 행을 준비해 하단에 배치한다.
    const extraWeaponRows: Array<{ spec: EquipmentPropFilterSpec | null }> = [];
    if (elemPropCount >= 2 && stats.edps != null && !seenKeys.has("edps")) {
      seenKeys.add("edps");
      extraWeaponRows.push({
        spec: {
          key: "edps",
          label: isKo ? "원소 DPS" : "Elemental DPS",
          valueText: `${stats.edps.toFixed(1)}`,
          augmented: true,
          numericValue: Math.round(stats.edps),
          step: 1,
          decimals: 0,
          unitSuffix: "",
          scalable: true,
          copyLabelKo: "원소 DPS",
          copyLabelEn: "eDPS",
        },
      });
    }
    // 물리+원소·물리+카오스·원소+카오스 등 복합 피해 무기에는 총 DPS 검색 행을 제공한다.
    if (
      stats.dps != null &&
      !seenKeys.has("dps") &&
      ((stats.pdps != null && stats.dps > stats.pdps + 0.5) ||
        (stats.edps != null && stats.dps > stats.edps + 0.5) ||
        (stats.pdps == null && stats.edps == null))
    ) {
      seenKeys.add("dps");
      extraWeaponRows.push({
        spec: {
          key: "dps",
          label: isKo ? "총 DPS" : "Total DPS",
          valueText: `${stats.dps.toFixed(1)}`,
          augmented: true,
          numericValue: Math.round(stats.dps),
          step: 1,
          decimals: 0,
          unitSuffix: "",
          scalable: true,
          copyLabelKo: "총 DPS",
          copyLabelEn: "DPS",
        },
      });
    }
    if (parsed.sockets && stats.socketCount != null && !seenKeys.has("sockets")) {
      seenKeys.add("sockets");
      rows.push({
        spec: {
          key: "sockets",
          label: isKo ? "홈" : "Sockets",
          valueText: parsed.sockets,
          subTag: isKo ? `${stats.socketCount}칸` : `${stats.socketCount}S`,
          numericValue: stats.socketCount,
          step: 1,
          decimals: 0,
          unitSuffix: "",
          scalable: false,
          copyLabelKo: game === "poe2" ? "룬 홈" : "홈",
          copyLabelEn: "Sockets",
        },
      });
    }
    if (game === "poe1" && stats.maxLinks != null && stats.maxLinks >= 5 && !seenKeys.has("links")) {
      seenKeys.add("links");
      rows.push({
        spec: {
          key: "links",
          label: isKo ? "연결" : "Links",
          valueText: `${stats.maxLinks}L`,
          augmented: true,
          numericValue: stats.maxLinks,
          step: 1,
          decimals: 0,
          unitSuffix: "L",
          scalable: false,
          copyLabelKo: "연결",
          copyLabelEn: "Links",
        },
      });
    }

    // 인게임 기본 속성 순서(퀄리티→피해→치명→공속→홈)를 그대로 유지한 뒤,
    // 계산된 합산 DPS 행은 상단 블록 맨 아래에 배치한다.
    if (extraWeaponRows.length > 0) {
      rows.push(...extraWeaponRows);
    }

    return rows;
  }, [parsed.quality, parsed.properties, parsed.equipmentStats, parsed.sockets, isKo, game]);

  const getEffectivePropMin = useCallback(
    (spec: EquipmentPropFilterSpec): string => {
      const custom = customPropMins[spec.key];
      if (custom !== undefined) {
        return custom;
      }
      if (spec.scalable && filterRatio !== 100) {
        const scaled = (spec.numericValue * filterRatio) / 100;
        return String(spec.decimals > 0 ? roundTo(scaled, spec.decimals) : Math.floor(scaled));
      }
      return String(spec.numericValue);
    },
    [customPropMins, filterRatio],
  );

  const activeEquipmentFilters = useMemo<Partial<Record<EquipmentFilterKey, number>>>(() => {
    const out: Partial<Record<EquipmentFilterKey, number>> = {};
    if (!showConditionControls) return out;
    for (const row of equipmentPropRows) {
      if (!row.spec || !checkedProps[row.spec.key]) continue;
      const rawStr = getEffectivePropMin(row.spec).trim();
      const num = Number.parseFloat(rawStr);
      if (Number.isFinite(num) && num > 0) {
        out[row.spec.key] = num;
      }
    }
    return out;
  }, [showConditionControls, equipmentPropRows, checkedProps, getEffectivePropMin]);

  const checkedPropCount = Object.keys(activeEquipmentFilters).length;

  const getEffectiveMin = useCallback(
    (row: ModValuationRow): string | null => {
      const spec = row.numericSpec;
      if (!spec) return null;
      if (Object.prototype.hasOwnProperty.call(customMins, row.id)) {
        const raw = customMins[row.id].trim();
        return raw || null;
      }
      return String(calcMinSearchValue(spec, filterRatio));
    },
    [customMins, filterRatio],
  );

  const resolvedLeague = economy?.data?.league?.trim() || activeLeague?.trim() || null;

  const liveTradePayload = useMemo<LiveTradeFilterPayload | null>(() => {
    if (!onLiveTradeSearch || !resolvedLeague || parsed.unidentified) return null;
    const selectedMods = checkedModRows.map((row) => {
      const minStr = getEffectiveMin(row);
      const parsedMin = minStr != null ? Number.parseFloat(minStr) : Number.NaN;
      const scope = resolveModTradeScope(row);
      const searchScope =
        row.mod.isFractured && fracturedAsExplicit[row.id] ? ("explicit" as const) : undefined;
      return {
        rawLine: row.mod.raw,
        text: row.mod.text,
        scope,
        ...(searchScope ? { searchScope } : {}),
        minValue: Number.isFinite(parsedMin) ? parsedMin : null,
      };
    });
    return {
      game,
      lang,
      league: resolvedLeague,
      raw: parsed.raw,
      rarity: parsed.rarity,
      category: parsed.category,
      nameHint: parsed.name || null,
      baseHint: parsed.baseType || null,
      lockBase,
      corrupted: showConditionControls ? corruptedFilter : "any",
      minIlvl: showConditionControls && lockIlvl && effectiveMinIlvl != null ? effectiveMinIlvl : null,
      onlineMode,
      selectedMods,
      equipmentFilters: activeEquipmentFilters,
    };
  }, [
    onLiveTradeSearch,
    resolvedLeague,
    parsed.unidentified,
    parsed.raw,
    parsed.rarity,
    parsed.category,
    parsed.name,
    parsed.baseType,
    checkedModRows,
    fracturedAsExplicit,
    getEffectiveMin,
    game,
    lang,
    lockBase,
    showConditionControls,
    corruptedFilter,
    lockIlvl,
    effectiveMinIlvl,
    onlineMode,
    activeEquipmentFilters,
  ]);

  const liveTradeFingerprint = useMemo(
    () => (liveTradePayload ? JSON.stringify(liveTradePayload) : null),
    [liveTradePayload],
  );

  const runLiveTradeSearch = useCallback(
    async (payloadOverride?: LiveTradeFilterPayload) => {
      const target = payloadOverride ?? liveTradePayload;
      if (!onLiveTradeSearch || !target) return;
      // 넓은 검색 재시도 후에도 조건 변경 여부(liveFiltersDirty)가 왜곡되지 않도록 기본 페이로드 기준 지문을 저장한다.
      const baseForFp = target.allowUnmappedBroadSearch
        ? { ...target, allowUnmappedBroadSearch: undefined }
        : target;
      const fp = JSON.stringify(baseForFp);
      const seq = ++liveTradeSeqRef.current;
      // 동일 지문 재검색 포함, 기준 검색이 새로 시작되면 이전 크래프팅 비교 결과 및 진행 중 스캔을 즉시 무효화한다.
      craftCompareSeqRef.current += 1;
      craftCompareBusyRef.current = false;
      craftScanAbortRef.current = true;
      autoComparedExpandSeqRef.current = craftExpandSeqRef.current;
      setCraftCompareById({});
      setCraftScan({
        running: false,
        current: 0,
        total: 0,
        stopReasonKo: null,
        stopReasonEn: null,
        completedAllTop: false,
      });
      setLiveTrade((prev) => ({ ...prev, loading: true }));
      try {
        const res = await onLiveTradeSearch(target);
        if (seq !== liveTradeSeqRef.current) return;
        setLiveTrade({ loading: false, data: res, fingerprint: fp });
      } catch (err) {
        if (seq !== liveTradeSeqRef.current) return;
        setLiveTrade({
          loading: false,
          data: {
            ok: false,
            total: 0,
            listings: [],
            mappedCount: 0,
            selectedModCount: target.selectedMods.length,
            matchedModCount: 0,
            blockedAllUnmapped: false,
            unmappedMods: [],
            error: String(err),
          },
          fingerprint: fp,
        });
      }
    },
    [onLiveTradeSearch, liveTradePayload],
  );

  // 데스크톱 오버레이에서 새 아이템 캡처 직후 1회 자동으로 실시간 매물 검색을 실행한다.
  useEffect(() => {
    if (!onLiveTradeSearch || !liveTradePayload) return;
    if (readyForRaw !== parsed.raw) return;
    if (autoSearchedRawRef.current === parsed.raw) return;
    autoSearchedRawRef.current = parsed.raw;
    void runLiveTradeSearch(liveTradePayload);
  }, [onLiveTradeSearch, liveTradePayload, readyForRaw, parsed.raw, runLiveTradeSearch]);

  const liveFiltersDirty = Boolean(
    onLiveTradeSearch &&
      liveTradeFingerprint &&
      liveTrade.fingerprint &&
      liveTradeFingerprint !== liveTrade.fingerprint,
  );

  // 기준 검색 조건이나 기준 검색 응답(동일 지문 재조회 포함)이 바뀌면 이전 크래프팅 비교 결과를 즉시 무효화한다.
  useEffect(() => {
    craftCompareSeqRef.current += 1;
    craftCompareBusyRef.current = false;
    craftScanAbortRef.current = true;
    setCraftCompareById({});
    setCraftScan({
      running: false,
      current: 0,
      total: 0,
      stopReasonKo: null,
      stopReasonEn: null,
      completedAllTop: false,
    });
  }, [liveTradeFingerprint, liveTrade.data]);

  // 사용자가 검색 조건을 변경하면 현재 펼침의 미실행 자동 비교 예약을 폐기한다.
  useEffect(() => {
    autoComparedExpandSeqRef.current = craftExpandSeqRef.current;
  }, [liveTradeFingerprint]);

  // 게임·리그·언어·원문이 바뀌면 이전 후보 검증 결과를 즉시 무효화해 다른 리그 후보가 남지 않게 한다.
  const craftContextKey = resolvedLeague ? `${game}:${resolvedLeague}:${lang}:${parsed.raw}` : null;
  useEffect(() => {
    craftCandidatesSeqRef.current += 1;
    craftCompareSeqRef.current += 1;
    craftCompareBusyRef.current = false;
    craftScanAbortRef.current = true;
    craftExpandSeqRef.current = 0;
    autoComparedExpandSeqRef.current = 0;
    setCraftCandidates({ loading: false, data: null, error: null, key: null });
    setCraftCompareById({});
    setExtraCraftCandidateIds([]);
    setCraftPickerOpen(false);
    setCraftScan({
      running: false,
      current: 0,
      total: 0,
      stopReasonKo: null,
      stopReasonEn: null,
      completedAllTop: false,
    });
    setCraftOpen(false);
    setCraftExpandSeq(0);
  }, [craftContextKey]);

  const anyCraftCompareLoading = useMemo(
    () => craftScan.running || Object.values(craftCompareById).some((entry) => entry.loading),
    [craftScan.running, craftCompareById],
  );

  // PoB 엔진이 승인한 전체 합법 후보(candidates + allCandidates) 풀을 통합 관리한다.
  const allVerifiedCraftCandidates = useMemo<CraftCandidate[]>(() => {
    const data = craftCandidates.data;
    if (!data?.eligible) return [];
    const seen = new Set<string>();
    const out: CraftCandidate[] = [];
    for (const c of [...data.candidates, ...(data.allCandidates ?? [])]) {
      if (!seen.has(c.id)) {
        seen.add(c.id);
        out.push(c);
      }
    }
    return out;
  }, [craftCandidates.data]);

  const displayedCraftCandidates = useMemo<CraftCandidate[]>(() => {
    const data = craftCandidates.data;
    if (!data?.eligible) return [];
    const top = data.candidates;
    const topIds = new Set(top.map((c) => c.id));
    const extras = extraCraftCandidateIds
      .filter((id) => !topIds.has(id))
      .map((id) => allVerifiedCraftCandidates.find((c) => c.id === id))
      .filter((c): c is CraftCandidate => Boolean(c));
    return [...top, ...extras];
  }, [craftCandidates.data, extraCraftCandidateIds, allVerifiedCraftCandidates]);

  const remainingCraftCandidates = useMemo<CraftCandidate[]>(() => {
    const shownIds = new Set(displayedCraftCandidates.map((c) => c.id));
    return allVerifiedCraftCandidates.filter((c) => !shownIds.has(c.id));
  }, [allVerifiedCraftCandidates, displayedCraftCandidates]);

  const craftDeltaSummariesById = useMemo<Record<string, CraftPriceDeltaSummary | null>>(() => {
    const out: Record<string, CraftPriceDeltaSummary | null> = {};
    if (!liveTrade.data || !resolvedLeague) return out;
    const currencyRates = craftCandidates.data?.currencyRates ?? null;
    for (const cand of displayedCraftCandidates) {
      const st = craftCompareById[cand.id];
      if (st?.outcome) {
        out[cand.id] = computeCraftPriceDelta({
          baseResult: liveTrade.data,
          compareOutcome: st.outcome,
          activeLeague: resolvedLeague,
          materialCost: craftCandidates.data?.materialCost ?? null,
          currencyRates,
        });
      }
    }
    return out;
  }, [
    displayedCraftCandidates,
    craftCompareById,
    liveTrade.data,
    resolvedLeague,
    craftCandidates.data?.materialCost,
    craftCandidates.data?.currencyRates,
  ]);

  const craftRanking = useMemo(() => {
    const fpById: Record<string, string | null> = {};
    for (const cand of displayedCraftCandidates) {
      fpById[cand.id] = craftCompareById[cand.id]?.outcome?.baseFingerprint ?? null;
    }
    return rankComparedCraftCandidates({
      candidates: displayedCraftCandidates,
      summariesById: craftDeltaSummariesById,
      expectedBaseFingerprint: liveTrade.data?.queryFingerprint ?? null,
      fingerprintsById: fpById,
      currencyRates: craftCandidates.data?.currencyRates ?? null,
      activeLeague: resolvedLeague,
    });
  }, [
    displayedCraftCandidates,
    craftDeltaSummariesById,
    craftCompareById,
    liveTrade.data?.queryFingerprint,
    craftCandidates.data?.currencyRates,
    resolvedLeague,
  ]);

  const canCompareCraftLive = Boolean(onLiveTradeSearch && onCompareCraftCandidate);

  const showCraftUpsideSection = Boolean(
    onLoadCraftCandidates &&
      resolvedLeague &&
      game === "poe2" &&
      !parsed.unidentified &&
      parsed.rarity === "rare" &&
      !parsed.corrupted &&
      !parsed.mirrored &&
      !parsed.hasFractured &&
      !parsed.hasDesecrated &&
      (parsed.category === "ring" ||
        parsed.category === "amulet" ||
        parsed.category === "belt") &&
      parsed.affixCapacity.certainty === "confirmed" &&
      ((parsed.affixCapacity.openPrefixes ?? 0) > 0 || (parsed.affixCapacity.openSuffixes ?? 0) > 0),
  );

  const craftBaselineReadiness = useMemo(
    () =>
      evaluateCraftCompareBaseline({
        baseLoading: liveTrade.loading,
        liveFiltersDirty,
        baseResult: liveTrade.data,
        filterContext: liveTradePayload
          ? {
              lockBase: liveTradePayload.lockBase,
              corrupted: liveTradePayload.corrupted,
              league: liveTradePayload.league,
              selectedModCount: liveTradePayload.selectedMods.length,
            }
          : null,
      }),
    [liveTrade.loading, liveTrade.data, liveFiltersDirty, liveTradePayload],
  );

  const loadCraftCandidates = useCallback(async () => {
    if (!onLoadCraftCandidates || !resolvedLeague) return;
    const key = `${game}:${resolvedLeague}:${lang}:${parsed.raw}`;
    const seq = ++craftCandidatesSeqRef.current;
    setCraftCandidates({ loading: true, data: null, error: null, key });
    try {
      const res = await onLoadCraftCandidates({
        game,
        league: resolvedLeague,
        raw: parsed.raw,
        lang,
      });
      if (seq !== craftCandidatesSeqRef.current) return;
      setCraftCandidates({ loading: false, data: res, error: null, key });
    } catch (err) {
      if (seq !== craftCandidatesSeqRef.current) return;
      setCraftCandidates({
        loading: false,
        data: null,
        error: String(err),
        key,
      });
    }
  }, [onLoadCraftCandidates, game, resolvedLeague, lang, parsed.raw]);

  const handleToggleCraftOpen = useCallback(() => {
    const next = !craftOpen;
    setCraftOpen(next);
    if (next) {
      const nextSeq = craftExpandSeqRef.current + 1;
      craftExpandSeqRef.current = nextSeq;
      setCraftExpandSeq(nextSeq);
      if (resolvedLeague && craftContextKey) {
        if (
          !craftCandidates.loading &&
          (craftCandidates.key !== craftContextKey || craftCandidates.error)
        ) {
          void loadCraftCandidates();
        }
      }
    } else {
      // 카드를 닫으면 이번 펼침의 미실행 자동 비교 예약을 즉시 폐기한다.
      autoComparedExpandSeqRef.current = craftExpandSeqRef.current;
    }
  }, [
    craftOpen,
    resolvedLeague,
    craftContextKey,
    craftCandidates.loading,
    craftCandidates.key,
    craftCandidates.error,
    loadCraftCandidates,
  ]);

  const handleCompareCraftCandidate = useCallback(
    async (candidate: CraftCandidate) => {
      if (!onCompareCraftCandidate || !liveTradePayload || !liveTrade.data) return;
      if (craftCompareBusyRef.current || anyCraftCompareLoading) return;
      if (craftCandidates.key !== craftContextKey) return;
      const verified = allVerifiedCraftCandidates.find((c) => c.id === candidate.id);
      if (!verified) return;
      const readiness = evaluateCraftCompareBaseline({
        baseLoading: liveTrade.loading,
        liveFiltersDirty,
        baseResult: liveTrade.data,
        filterContext: {
          lockBase: liveTradePayload.lockBase,
          corrupted: liveTradePayload.corrupted,
          league: liveTradePayload.league,
          selectedModCount: liveTradePayload.selectedMods.length,
        },
      });
      if (!readiness.ready) return;

      craftCompareBusyRef.current = true;
      autoComparedExpandSeqRef.current = craftExpandSeqRef.current;
      const seq = ++craftCompareSeqRef.current;
      const expectedFp = readiness.queryFingerprint;
      setCraftCompareById((prev) => ({
        ...prev,
        [candidate.id]: {
          loading: true,
          outcome: prev[candidate.id]?.outcome ?? null,
          error: null,
          fingerprint: expectedFp,
        },
      }));
      try {
        const outcome = await onCompareCraftCandidate({
          baseRequest: liveTradePayload,
          expectedBaseFingerprint: expectedFp,
          candidate: {
            id: verified.id,
            templateEn: verified.templateEn,
            scope: "explicit",
            minValue: verified.minValue,
            statId: verified.statId,
          },
        });
        if (seq !== craftCompareSeqRef.current) return;
        if (!outcome.cached) {
          lastLiveCraftFetchEndMsRef.current = Date.now();
        }
        setCraftCompareById((prev) => ({
          ...prev,
          [candidate.id]: {
            loading: false,
            outcome,
            error: null,
            fingerprint: outcome.baseFingerprint ?? expectedFp,
          },
        }));
      } catch (err) {
        if (seq !== craftCompareSeqRef.current) return;
        lastLiveCraftFetchEndMsRef.current = Date.now();
        setCraftCompareById((prev) => ({
          ...prev,
          [candidate.id]: {
            loading: false,
            outcome: null,
            error: String(err),
            fingerprint: expectedFp,
          },
        }));
      } finally {
        if (seq === craftCompareSeqRef.current) {
          craftCompareBusyRef.current = false;
        }
      }
    },
    [
      onCompareCraftCandidate,
      liveTradePayload,
      liveTrade.data,
      liveTrade.loading,
      liveFiltersDirty,
      anyCraftCompareLoading,
      craftCandidates.key,
      allVerifiedCraftCandidates,
      craftContextKey,
    ],
  );

  const handleAbortCraftScan = useCallback(() => {
    craftScanAbortRef.current = true;
  }, []);

  /**
   * 사용자가 직접 클릭했을 때만 추천 상위 3개 후보를 마지막 실조회 시각 기준 1.2초 간격으로 순차 조회한다.
   * 429·오류·기준 120초 만료·필터 변경·사용자 중단 시 즉시 멈추고 이미 조회된 결과만 표시한다.
   */
  const handleScanTopCraftCandidates = useCallback(async () => {
    if (!onCompareCraftCandidate || !liveTradePayload || !liveTrade.data) return;
    if (craftCompareBusyRef.current || anyCraftCompareLoading) return;
    if (craftCandidates.key !== craftContextKey) return;
    const targets = (craftCandidates.data?.candidates ?? []).slice(0, 3);
    if (targets.length < 2) return;

    const initReadiness = evaluateCraftCompareBaseline({
      baseLoading: liveTrade.loading,
      liveFiltersDirty,
      baseResult: liveTrade.data,
      filterContext: {
        lockBase: liveTradePayload.lockBase,
        corrupted: liveTradePayload.corrupted,
        league: liveTradePayload.league,
        selectedModCount: liveTradePayload.selectedMods.length,
      },
    });
    if (!initReadiness.ready) return;

    craftCompareBusyRef.current = true;
    craftScanAbortRef.current = false;
    autoComparedExpandSeqRef.current = craftExpandSeqRef.current;
    const seq = ++craftCompareSeqRef.current;
    const expectedFp = initReadiness.queryFingerprint;
    let stoppedKo: string | null = null;
    let stoppedEn: string | null = null;
    let completed = 0;

    setCraftScan({
      running: true,
      current: 0,
      total: targets.length,
      stopReasonKo: null,
      stopReasonEn: null,
      completedAllTop: false,
    });

    try {
      for (let idx = 0; idx < targets.length; idx += 1) {
        const cand = targets[idx];
        if (craftScanAbortRef.current || seq !== craftCompareSeqRef.current) {
          stoppedKo = "사용자 요청으로 스캔을 중단했습니다.";
          stoppedEn = "Scan cancelled by user.";
          break;
        }
        // 매 후보 실행 전 기준 시세 120초 유효성을 다시 확인한다.
        const stepReadiness = evaluateCraftCompareBaseline({
          baseLoading: false,
          liveFiltersDirty: false,
          baseResult: liveTrade.data,
          filterContext: {
            lockBase: liveTradePayload.lockBase,
            corrupted: liveTradePayload.corrupted,
            league: liveTradePayload.league,
            selectedModCount: liveTradePayload.selectedMods.length,
          },
        });
        if (!stepReadiness.ready || stepReadiness.queryFingerprint !== expectedFp) {
          stoppedKo = stepReadiness.ready
            ? "기준 검색 조건이 바뀌어 스캔을 중단했습니다."
            : stepReadiness.reasonKo;
          stoppedEn = stepReadiness.ready
            ? "Baseline changed; scan stopped."
            : stepReadiness.reasonEn;
          break;
        }

        // 동일 지문 + Rust 60초 캐시 수명 이내의 정상 조회 결과만 중복 호출 없이 재사용한다.
        const prevEntry = craftCompareById[cand.id];
        const nowSec = Math.floor(Date.now() / 1000);
        const prevCheckedAt = prevEntry?.outcome?.checkedAtUnix;
        const prevFresh =
          typeof prevCheckedAt === "number" &&
          Number.isFinite(prevCheckedAt) &&
          nowSec - prevCheckedAt < CRAFT_COMPARISON_CACHE_MAX_AGE_SECS;
        if (
          prevEntry?.outcome?.ok &&
          prevEntry.outcome.baseFingerprint === expectedFp &&
          prevFresh
        ) {
          completed += 1;
          setCraftScan((prev) => ({ ...prev, current: completed }));
          continue;
        }

        // 직전 개별 클릭·이전 스캔을 포함한 마지막 실조회(비캐시) 종료 시각 기준 1.2초 안전 간격을 유지한다.
        if (lastLiveCraftFetchEndMsRef.current > 0) {
          const waitMs =
            CRAFT_SCAN_LIVE_INTERVAL_MS - (Date.now() - lastLiveCraftFetchEndMsRef.current);
          if (waitMs > 0) {
            await new Promise<void>((resolve) => window.setTimeout(resolve, waitMs));
          }
          if (craftScanAbortRef.current || seq !== craftCompareSeqRef.current) {
            stoppedKo = "사용자 요청으로 스캔을 중단했습니다.";
            stoppedEn = "Scan cancelled by user.";
            break;
          }
          // 대기 직후에도 기준 시세 120초 만료 여부를 다시 확인한다.
          const postWaitReadiness = evaluateCraftCompareBaseline({
            baseLoading: false,
            liveFiltersDirty: false,
            baseResult: liveTrade.data,
            filterContext: {
              lockBase: liveTradePayload.lockBase,
              corrupted: liveTradePayload.corrupted,
              league: liveTradePayload.league,
              selectedModCount: liveTradePayload.selectedMods.length,
            },
          });
          if (!postWaitReadiness.ready || postWaitReadiness.queryFingerprint !== expectedFp) {
            stoppedKo = postWaitReadiness.ready
              ? "기준 검색 조건이 바뀌어 스캔을 중단했습니다."
              : postWaitReadiness.reasonKo;
            stoppedEn = postWaitReadiness.ready
              ? "Baseline changed; scan stopped."
              : postWaitReadiness.reasonEn;
            break;
          }
        }

        setCraftScan((prev) => ({ ...prev, current: idx + 1 }));
        setCraftCompareById((prev) => ({
          ...prev,
          [cand.id]: {
            loading: true,
            outcome: prev[cand.id]?.outcome ?? null,
            error: null,
            fingerprint: expectedFp,
          },
        }));

        try {
          const outcome = await onCompareCraftCandidate({
            baseRequest: liveTradePayload,
            expectedBaseFingerprint: expectedFp,
            candidate: {
              id: cand.id,
              templateEn: cand.templateEn,
              scope: "explicit",
              minValue: cand.minValue,
              statId: cand.statId,
            },
          });
          if (seq !== craftCompareSeqRef.current) return;
          setCraftCompareById((prev) => ({
            ...prev,
            [cand.id]: {
              loading: false,
              outcome,
              error: null,
              fingerprint: outcome.baseFingerprint ?? expectedFp,
            },
          }));
          if (!outcome.cached) {
            lastLiveCraftFetchEndMsRef.current = Date.now();
          }
          if (!outcome.ok) {
            stoppedKo =
              outcome.rateLimitWaitSecs != null
                ? `거래소 요청 한도 보호를 위해 스캔을 중단했습니다 (${outcome.rateLimitWaitSecs}초 대기 필요).`
                : outcome.error || "조회 오류가 발생해 스캔을 중단했습니다.";
            stoppedEn =
              outcome.rateLimitWaitSecs != null
                ? `Scan paused for trade rate limit (${outcome.rateLimitWaitSecs}s wait).`
                : outcome.error || "Scan stopped due to lookup error.";
            break;
          }
          completed += 1;
        } catch (err) {
          if (seq !== craftCompareSeqRef.current) return;
          lastLiveCraftFetchEndMsRef.current = Date.now();
          setCraftCompareById((prev) => ({
            ...prev,
            [cand.id]: {
              loading: false,
              outcome: null,
              error: String(err),
              fingerprint: expectedFp,
            },
          }));
          stoppedKo = `조회 오류로 스캔을 중단했습니다: ${String(err)}`;
          stoppedEn = `Scan stopped due to error: ${String(err)}`;
          break;
        }
      }
    } finally {
      if (seq === craftCompareSeqRef.current) {
        craftCompareBusyRef.current = false;
        setCraftScan({
          running: false,
          current: completed,
          total: targets.length,
          stopReasonKo: stoppedKo,
          stopReasonEn: stoppedEn,
          completedAllTop: stoppedKo == null && completed === targets.length,
        });
      }
    }
  }, [
    onCompareCraftCandidate,
    liveTradePayload,
    liveTrade.data,
    liveTrade.loading,
    liveFiltersDirty,
    anyCraftCompareLoading,
    craftCandidates.key,
    craftCandidates.data,
    craftContextKey,
    craftCompareById,
  ]);

  // 데스크톱 오버레이에서 사용자가 크래프팅 카드를 펼쳤을 때 시너지 1순위 후보의
  // 실시간 호가 차이를 1회 자동 조회한다 (Ctrl+D 직후 0회 유지 · 펼침당 최대 1회 · 1.2초 안전 간격 준수).
  useEffect(() => {
    if (!canCompareCraftLive || !craftOpen || craftExpandSeq <= 0) return;
    if (autoComparedExpandSeqRef.current === craftExpandSeq) return;
    if (craftCandidates.key !== craftContextKey || craftCandidates.loading) return;
    const topCandidate = craftCandidates.data?.eligible
      ? (craftCandidates.data.candidates[0] ?? null)
      : null;
    if (!topCandidate) return;
    if (!craftBaselineReadiness.ready) return;
    if (anyCraftCompareLoading || craftCompareBusyRef.current) return;
    if (!liveTradePayload || !liveTrade.data) return;

    // 동일 지문 + 60초 로컬 캐시 수명 이내의 결과가 이미 있으면 추가 호출 없이 선점 처리한다.
    const prevEntry = craftCompareById[topCandidate.id];
    const nowSec = Math.floor(Date.now() / 1000);
    const prevCheckedAt = prevEntry?.outcome?.checkedAtUnix;
    const prevFresh =
      typeof prevCheckedAt === "number" &&
      Number.isFinite(prevCheckedAt) &&
      nowSec - prevCheckedAt < CRAFT_COMPARISON_CACHE_MAX_AGE_SECS;
    if (
      prevEntry?.outcome?.ok &&
      prevEntry.outcome.baseFingerprint === craftBaselineReadiness.queryFingerprint &&
      prevFresh
    ) {
      autoComparedExpandSeqRef.current = craftExpandSeq;
      return;
    }

    let cancelled = false;
    let timerId: number | null = null;
    const expectedFp = craftBaselineReadiness.queryFingerprint;

    const runAutoCompare = () => {
      if (cancelled) return;
      if (autoComparedExpandSeqRef.current === craftExpandSeq) return;
      if (craftCompareBusyRef.current) return;
      // 1.2초 안전 대기 직후에도 기준 시세 120초 유효성과 동일 지문을 다시 확인한다.
      const freshReadiness = evaluateCraftCompareBaseline({
        baseLoading: liveTrade.loading,
        liveFiltersDirty,
        baseResult: liveTrade.data,
        filterContext: {
          lockBase: liveTradePayload.lockBase,
          corrupted: liveTradePayload.corrupted,
          league: liveTradePayload.league,
          selectedModCount: liveTradePayload.selectedMods.length,
        },
      });
      if (!freshReadiness.ready || freshReadiness.queryFingerprint !== expectedFp) {
        autoComparedExpandSeqRef.current = craftExpandSeq;
        return;
      }
      // 호출 직전에만 이번 펼침의 1회 자동 조회를 선점해 오류·429·보류 시 재시도 루프를 차단한다.
      autoComparedExpandSeqRef.current = craftExpandSeq;
      void handleCompareCraftCandidate(topCandidate);
    };

    const waitMs =
      lastLiveCraftFetchEndMsRef.current > 0
        ? Math.max(0, CRAFT_SCAN_LIVE_INTERVAL_MS - (Date.now() - lastLiveCraftFetchEndMsRef.current))
        : 0;

    if (waitMs > 0) {
      timerId = window.setTimeout(runAutoCompare, waitMs);
    } else {
      runAutoCompare();
    }

    return () => {
      cancelled = true;
      if (timerId !== null) {
        window.clearTimeout(timerId);
      }
    };
  }, [
    canCompareCraftLive,
    craftOpen,
    craftExpandSeq,
    craftCandidates.key,
    craftCandidates.loading,
    craftCandidates.data,
    craftContextKey,
    craftBaselineReadiness,
    anyCraftCompareLoading,
    liveTradePayload,
    liveTrade.data,
    liveTrade.loading,
    liveFiltersDirty,
    craftCompareById,
    handleCompareCraftCandidate,
  ]);

  const formatCheckedModFilter = (row: ModValuationRow): string => {
    const label = cleanChipModLabel(row, isKo);
    const minStr = getEffectiveMin(row);
    const baseText =
      minStr != null && row.numericSpec
        ? `${label} ≥ ${minStr}${row.numericSpec.unitSuffix}`
        : row.mod.text;
    if (row.mod.isFractured) {
      const modeTag = fracturedAsExplicit[row.id]
        ? t("일반", "Explicit")
        : t("분열", "Fractured");
      return `${baseText} (${modeTag})`;
    }
    return baseText;
  };

  const copyTextWithFeedback = async (value: string, kind: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedKind(kind);
      window.setTimeout(() => {
        setCopiedKind((prev) => (prev === kind ? null : prev));
      }, 1500);
    } catch {
      // 클립보드 권한 제한 환경 무시
    }
  };

  const handleCopyName = () => {
    void copyTextWithFeedback(copyNameTarget, "name");
  };

  const buildFilterDraftParts = () => {
    const scopeTarget =
      parsed.rarity === "rare" && !lockBase
        ? parsed.itemClassRaw || copyNameTarget
        : copyNameTarget;
    const rarityPart =
      parsed.rarity === "rare"
        ? t("희귀", "Rare")
        : parsed.rarity === "magic"
          ? t("마법", "Magic")
          : parsed.rarity === "normal"
            ? t("일반", "Normal")
            : null;
    const corruptionPart =
      showConditionControls && corruptedFilter !== "any"
        ? corruptedFilter === "corrupted"
          ? t("타락", "Corrupted")
          : t("미타락", "Uncorrupted")
        : null;
    const propDraftParts = equipmentPropRows
      .filter((r): r is { spec: EquipmentPropFilterSpec } => Boolean(r.spec && checkedProps[r.spec.key]))
      .map((r) => {
        const val = getEffectivePropMin(r.spec).trim();
        const label = isKo ? r.spec.copyLabelKo : r.spec.copyLabelEn;
        return val ? `${label} ≥ ${val}${r.spec.unitSuffix}` : null;
      })
      .filter((v): v is string => Boolean(v));
    return [
      scopeTarget,
      ...(rarityPart ? [rarityPart] : []),
      ...(corruptionPart ? [corruptionPart] : []),
      ...(lockIlvl && effectiveMinIlvl != null ? [`iLvl ≥ ${effectiveMinIlvl}`] : []),
      ...propDraftParts,
      ...checkedModRows.map(formatCheckedModFilter),
    ];
  };

  const handleCopyFilters = () => {
    void copyTextWithFeedback(buildFilterDraftParts().join(" | "), "filters");
  };

  const handleCopyCandidateDraft = (cand: CraftCandidate) => {
    const candLabel = isKo ? cand.labelKo : cand.labelEn;
    const candFilter = `${candLabel} ≥ ${cand.minValue}${cand.unitSuffix}`;
    void copyTextWithFeedback([...buildFilterDraftParts(), candFilter].join(" | "), `craft:${cand.id}`);
  };

  const tradeUrl = buildOfficialTradeUrl(game, isKo, resolvedLeague);
  const cap = parsed.affixCapacity;

  // 시세 메타데이터 1줄 조립 (테두리 칩 없이 정갈한 텍스트 구분)
  const economyMetaLine = useMemo(() => {
    if (!ecoItem) return null;
    const parts: string[] = [];
    if (resolvedLeague) parts.push(resolvedLeague);
    if (ecoItem.links != null) parts.push(`${ecoItem.links}L`);
    if (ecoItem.variant) parts.push(ecoItem.variant);
    if (ecoItem.corrupted === true) {
      parts.push(t("타락 기준", "Corrupted"));
    } else if (ecoItem.corrupted === false) {
      parts.push(t("미타락 기준", "Uncorrupted"));
    }
    if (ecoItem.kind === "unique" && ecoItem.listingCount != null) {
      parts.push(
        isKo
          ? `매물 ${ecoItem.listingCount.toLocaleString()}건`
          : `${ecoItem.listingCount.toLocaleString()} listings`,
      );
    } else if (ecoItem.kind === "exchange" && ecoItem.volumePrimaryValue != null) {
      parts.push(
        isKo
          ? `기준 거래액 ${Math.round(ecoItem.volumePrimaryValue).toLocaleString()}`
          : `Vol ${Math.round(ecoItem.volumePrimaryValue).toLocaleString()}`,
      );
    }
    const updatedRel = fmtRelativeUnix(economy?.data?.sourceUpdatedAt, isKo);
    const checkedRel = fmtRelativeUnix(economy?.data?.checkedAt, isKo);
    if (updatedRel) {
      parts.push(isKo ? `갱신 ${updatedRel}` : `Updated ${updatedRel}`);
    } else if (checkedRel) {
      parts.push(isKo ? `조회 ${checkedRel}` : `Checked ${checkedRel}`);
    }
    return parts.join(" · ");
  }, [ecoItem, resolvedLeague, economy?.data?.sourceUpdatedAt, economy?.data?.checkedAt, isKo, t]);

  const getModTierBadge = (row: ModValuationRow) => {
    const mod = row.mod;
    const isFracAsExplicit = Boolean(mod.isFractured && fracturedAsExplicit[row.id]);
    const sideLabel = mod.isFractured
      ? isFracAsExplicit
        ? t("일반", "Exp")
        : t("분열", "Frac")
      : mod.isDesecrated
        ? t("모독", "Desec")
        : mod.isCrafted
          ? t("제작", "Craft")
          : mod.affixSide === "prefix"
            ? t("접두", "P")
            : mod.affixSide === "suffix"
              ? t("접미", "S")
              : null;
    const tierLabel = mod.tier != null ? `T${mod.tier}` : null;
    if (!sideLabel && !tierLabel) return null;
    const toneClass = mod.isFractured
      ? isFracAsExplicit
        ? "is-fractured-explicit"
        : "is-fractured"
      : mod.isDesecrated
        ? "is-desecrated"
        : mod.isCrafted
          ? "is-crafted"
          : mod.affixSide === "prefix"
            ? "side-prefix"
            : mod.affixSide === "suffix"
              ? "side-suffix"
              : "side-neutral";
    const rankClass =
      mod.tier === 1 ? "is-t1" : mod.tier === 2 ? "is-t2" : "";
    const parts = [sideLabel, tierLabel].filter(Boolean).join(" ");
    const baseTip = mod.affixName ? `${parts} · ${mod.affixName}` : parts;
    const tooltip = mod.isFractured
      ? isFracAsExplicit
        ? t(
            `${baseTip} · 일반(Explicit) 옵션으로 검색 중 (클릭하여 분열 고정 전환)`,
            `${baseTip} · Searching as regular Explicit (click to switch to Fractured)`,
          )
        : t(
            `${baseTip} · 분열(Fractured) 고정 검색 중 (클릭하여 일반 옵션 검색 전환)`,
            `${baseTip} · Searching as Fractured (click to switch to regular Explicit)`,
          )
      : baseTip;
    return {
      sideLabel,
      tierLabel,
      toneClass,
      rankClass,
      tooltip,
      canToggleFractured: Boolean(mod.isFractured && showConditionControls),
      isFracAsExplicit,
    };
  };

  const implicitHasTierCol = decision.implicitRows.some((row) => getModTierBadge(row) !== null);
  const explicitHasTierCol = decision.modRows.some((row) => getModTierBadge(row) !== null);

  const renderTooltipModRow = (row: ModValuationRow, showTierCol: boolean) => {
    const checked = Boolean(checkedIds[row.id]);
    const spec = row.numericSpec;
    const hasExactRange = Boolean(spec?.hasExactRange);
    const showNumericControls = Boolean(spec && (hasExactRange || checked));
    const rangeLabel = fmtRollRangeLabel(row.mod);
    const tierBadge = getModTierBadge(row);

    const showSubRow = Boolean(showNumericControls);

    const modToneClass = row.mod.isFractured
      ? "is-fractured"
      : row.mod.isDesecrated
        ? "is-desecrated"
        : row.mod.isCrafted
          ? "is-crafted"
          : row.mod.isEnchant
            ? "is-enchant"
            : row.mod.isRune
              ? "is-rune"
              : "";

    const effectiveMin = getEffectiveMin(row);
    const parsedMinNum = effectiveMin != null ? Number.parseFloat(effectiveMin) : Number.NaN;
    const sliderNumericVal =
      spec != null
        ? clampNum(Number.isFinite(parsedMinNum) ? parsedMinNum : spec.value, spec.min, spec.max)
        : 0;
    const sliderFillPct =
      spec != null && spec.max > spec.min
        ? Math.round(((sliderNumericVal - spec.min) * 100) / (spec.max - spec.min))
        : 100;

    const handleMinValueChange = (nextVal: string) => {
      setCustomMins((prev) => ({
        ...prev,
        [row.id]: nextVal,
      }));
      if (!checked && nextVal.trim() !== "") {
        setCheckedIds((prev) => ({ ...prev, [row.id]: true }));
      }
    };

    return (
      <div
        key={row.id}
        className={`ov-tt-mod-row ${showTierCol ? "has-tier-col" : ""} ${checked ? "is-checked" : ""} tier-${row.valueTier}`}
        onClick={() => toggleModRow(row.id)}
        role="checkbox"
        aria-checked={checked}
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === " " || e.key === "Enter") {
            e.preventDefault();
            toggleModRow(row.id);
          }
        }}
      >
        <input
          type="checkbox"
          className="ov-mod-check"
          checked={checked}
          tabIndex={-1}
          aria-label={row.mod.text}
          onChange={() => {}}
        />
        {showTierCol && (
          <span
            className={`ov-tt-tier-col ${tierBadge ? "" : "is-empty"}`}
            aria-hidden={!tierBadge}
          >
            {tierBadge &&
              (tierBadge.canToggleFractured ? (
                <button
                  type="button"
                  className={`ov-tt-tier-badge is-toggleable ${tierBadge.toneClass}`}
                  title={tierBadge.tooltip}
                  aria-pressed={tierBadge.isFracAsExplicit}
                  aria-label={tierBadge.tooltip}
                  onClick={(e) => {
                    e.stopPropagation();
                    toggleSingleFracturedMode(row.id);
                  }}
                >
                  {tierBadge.sideLabel && (
                    <span className="ov-tt-tier-side">{tierBadge.sideLabel}</span>
                  )}
                  {tierBadge.tierLabel && (
                    <span className={`ov-tt-tier-num ${tierBadge.rankClass}`}>
                      {tierBadge.tierLabel}
                    </span>
                  )}
                </button>
              ) : (
                <span
                  className={`ov-tt-tier-badge ${tierBadge.toneClass}`}
                  title={tierBadge.tooltip}
                >
                  {tierBadge.sideLabel && (
                    <span className="ov-tt-tier-side">{tierBadge.sideLabel}</span>
                  )}
                  {tierBadge.tierLabel && (
                    <span className={`ov-tt-tier-num ${tierBadge.rankClass}`}>
                      {tierBadge.tierLabel}
                    </span>
                  )}
                </span>
              ))}
          </span>
        )}
        <div className="ov-tt-mod-center">
          <div className={`ov-tt-mod-text ${modToneClass}`}>{row.mod.text}</div>
          {showSubRow && spec && (
            <div
              className="ov-tt-control-grid"
              onClick={(e) => e.stopPropagation()}
              onPointerDown={(e) => e.stopPropagation()}
            >
              <div className="ov-roll-slider-wrap">
                <span className="ov-mod-range">
                  {hasExactRange ? rangeLabel || `${spec.min}–${spec.max}` : `${spec.min}–${spec.max}`}
                </span>
                <div className="ov-roll-slider-trackbox">
                  {hasExactRange && row.mod.rollPct != null && (
                    <span
                      className="ov-roll-actual-mark"
                      style={{ left: `${row.mod.rollPct}%` }}
                      title={t(`현재 아이템 롤: ${row.mod.rollPct}%`, `Item roll: ${row.mod.rollPct}%`)}
                    />
                  )}
                  <input
                    type="range"
                    className={`ov-roll-slider ${
                      checked
                        ? "is-active"
                        : row.mod.rollPct === 100
                          ? "is-max"
                          : (row.mod.rollPct ?? 0) >= 75
                            ? "is-high"
                            : ""
                    }`}
                    min={spec.min}
                    max={spec.max}
                    step={spec.step}
                    value={sliderNumericVal}
                    style={{ "--fill-pct": `${sliderFillPct}%` } as React.CSSProperties}
                    aria-label={t(`${row.mod.text} 최소 수치 슬라이더`, `${row.mod.text} minimum slider`)}
                    onChange={(e) => handleMinValueChange(e.target.value)}
                  />
                </div>
                <span className={`ov-mod-pct ${row.mod.rollPct === 100 ? "is-max" : ""}`}>
                  {hasExactRange && row.mod.rollPct != null
                    ? row.mod.rollPct === 100
                      ? "MAX"
                      : `${row.mod.rollPct}%`
                    : ""}
                </span>
              </div>
              <label
                className={`ov-min-edit ${checked ? "is-active" : "is-idle"}`}
                title={t("거래소 최소 검색 수치 직접 입력", "Edit minimum search value")}
              >
                <span className="ov-min-op">≥</span>
                <input
                  type="number"
                  className="ov-min-input"
                  value={effectiveMin ?? ""}
                  step={spec.step}
                  aria-label={t(`${row.mod.text} 최소 검색값`, `${row.mod.text} min value`)}
                  onChange={(e) => handleMinValueChange(e.target.value)}
                />
                <span className="ov-min-unit" aria-hidden={!spec.unitSuffix}>
                  {spec.unitSuffix}
                </span>
              </label>
            </div>
          )}
        </div>
        {!showTierCol && <span className="ov-tt-mod-balance" aria-hidden="true" />}
      </div>
    );
  };

  const showLiveTrade = Boolean(onLiveTradeSearch && !parsed.unidentified);
  const valuationSection = (
    <div className="ov-section">
      <div className="ov-section-kicker">
        <span className="ov-kicker-label">
          {showEconomy ? t("리그 기준 시세", "League Reference") : t("가치 진단", "Valuation")}
        </span>
        <span className={`ov-kicker-status grade-${decision.marketVerdict.grade}`}>
          {statusText}
        </span>
      </div>

      {showEconomy ? (
        <>
          {economy?.loading ? (
            <div className="ov-muted-line">
              {t("리그 시세 조회 중…", "Looking up league price…")}
            </div>
          ) : ecoItem ? (
            <>
              <div className="ov-price-row">
                {currencyQuotes.length > 0 ? (
                  <div className="ov-orb-row">
                    {currencyQuotes.map((q, idx) => (
                      <React.Fragment key={q.unit}>
                        {idx > 0 && <span className="ov-orb-sep">≈</span>}
                        <CurrencyAmount unit={q.unit} value={q.value} isKo={isKo} primary={idx === 0} />
                      </React.Fragment>
                    ))}
                  </div>
                ) : (
                  <span className="ov-muted-line">{t("가격 미표기", "N/A")}</span>
                )}
                {(change7d != null || sparkPoints.length >= 2) &&
                  (sparkPoints.length >= 2 ? (
                    <button
                      type="button"
                      className={`ov-trend-inline ov-trend-trigger is-${sparkTrend}`}
                      onClick={() => setTrendModalOpen(true)}
                      title={t(
                        `클릭하여 최근 ${sparkPoints.length}일 일자별 시세 추이 보기`,
                        `Click to inspect ${sparkPoints.length}-day daily price trend`,
                      )}
                      aria-label={t(
                        `최근 ${sparkPoints.length}일 일자별 시세 추이 열기`,
                        `Open ${sparkPoints.length}-day price trend modal`,
                      )}
                    >
                      <MiniSparkline points={sparkPoints} trend={sparkTrend} />
                      {change7d != null && (
                        <span className="ov-trend-val">
                          {change7d > 0 ? `+${change7d.toFixed(1)}%` : `${change7d.toFixed(1)}%`}
                        </span>
                      )}
                      <span className="ov-trend-days">
                        {isKo ? `${sparkPoints.length}일` : `${sparkPoints.length}d`}
                      </span>
                    </button>
                  ) : (
                    <div className={`ov-trend-inline is-${sparkTrend}`}>
                      {change7d != null && (
                        <span className="ov-trend-val">
                          {change7d > 0 ? `+${change7d.toFixed(1)}%` : `${change7d.toFixed(1)}%`}
                        </span>
                      )}
                    </div>
                  ))}
              </div>

              {economyMetaLine && <div className="ov-meta-caption">{economyMetaLine}</div>}

              {(ecoItem.lowSample || economy?.data?.stale || economy?.data?.warning) && (
                <div className="ov-warn-row">
                  {ecoItem.lowSample && <span className="ov-warn-tag">{t("표본 적음", "Low sample")}</span>}
                  {economy?.data?.stale && <span className="ov-warn-tag">{t("캐시 지연", "Stale")}</span>}
                  {economy?.data?.warning && (
                    <span className="ov-warn-text">{economy.data.warning}</span>
                  )}
                </div>
              )}

              {/* PoE 1 등 링크·변형별 시세 후보가 여러 개일 때 간결하게 비교 표시 */}
              {variantQuotes.length > 1 && (
                <div className="ov-variants-line">
                  <span className="ov-variants-k">{t("변형·링크 참고", "Variants")}</span>
                  <div className="ov-variants-items">
                    {variantQuotes.slice(0, 5).map((v, idx) => {
                      const top = buildCurrencyQuotes(v)[0];
                      if (!top) return null;
                      return (
                        <span key={idx} className="ov-variant-entry">
                          <span className="ov-variant-lbl">{fmtVariantLabel(v, isKo)}</span>
                          <CurrencyAmount unit={top.unit} value={top.value} isKo={isKo} />
                        </span>
                      );
                    })}
                  </div>
                </div>
              )}
            </>
          ) : (
            <div className="ov-muted-line">
              {economy?.error
                ? t(`시세 조회 실패: ${economy.error}`, `Lookup failed: ${economy.error}`)
                : economy?.data?.warning ||
                  t(
                    "현재 리그 기준 시세에 없는 품목입니다. 거래소에서 직접 매물을 확인하세요.",
                    "No league reference entry. Check listings directly on the trade site.",
                  )}
            </div>
          )}

          {/* 가변 롤 완성도 인라인 요약 */}
          {parsed.rarity === "unique" && decision.rollSummary.overallPct != null && (
            <div className="ov-roll-inline-summary">
              <div className="ov-roll-inline-top">
                <span className="ov-roll-inline-k">
                  {t("가변 롤 평균", "Variable Rolls")}
                </span>
                <span className="ov-roll-inline-v">
                  <strong>{decision.rollSummary.overallPct}%</strong>
                  {decision.rollSummary.perfectCount > 0 && (
                    <span className="ov-max-accent">
                      {" · "}
                      {t(`MAX ${decision.rollSummary.perfectCount}개`, `${decision.rollSummary.perfectCount} MAX`)}
                    </span>
                  )}
                </span>
              </div>
              <div className="ov-roll-track">
                <span
                  className={`ov-roll-fill ${decision.rollSummary.overallPct >= 80 ? "is-high" : ""}`}
                  style={{ width: `${decision.rollSummary.overallPct}%` }}
                />
              </div>
            </div>
          )}

          <p className="ov-verdict-line">{verdictHeadline}</p>
        </>
      ) : (
        <>
          <div className="ov-rare-summary">
            <div className="ov-rare-headline">
              <span className="ov-rare-role">
                {isKo ? decision.roleLabelKo : decision.roleLabelEn}
              </span>
              <span className="ov-rare-note">
                {t("완성품 정가 없음 · 옵션 조합 비교", "No fixed price · Compare mods")}
              </span>
            </div>

            <div className="ov-rare-facts">
              {cap.certainty === "confirmed" &&
              cap.maxPrefixes != null &&
              cap.maxSuffixes != null &&
              cap.usedPrefixes != null &&
              cap.usedSuffixes != null ? (
                <div className="ov-slot-pips-row">
                  <span className="ov-pip-group">
                    <span className="ov-pip-lbl">{t("접두", "P")}</span>
                    {Array.from({ length: cap.maxPrefixes }).map((_, idx) => (
                      <span
                        key={`p-${idx}`}
                        className={`ov-pip ${idx < (cap.usedPrefixes ?? 0) ? "is-used-p" : "is-open"}`}
                      />
                    ))}
                  </span>
                  <span className="ov-pip-group">
                    <span className="ov-pip-lbl">{t("접미", "S")}</span>
                    {Array.from({ length: cap.maxSuffixes }).map((_, idx) => (
                      <span
                        key={`s-${idx}`}
                        className={`ov-pip ${idx < (cap.usedSuffixes ?? 0) ? "is-used-s" : "is-open"}`}
                      />
                    ))}
                  </span>
                  <span className="ov-meta-caption">
                    {parsed.corrupted
                      ? t("타락 (제작 불가)", "Corrupted")
                      : isKo
                        ? `빈 접두 ${cap.openPrefixes} · 빈 접미 ${cap.openSuffixes}`
                        : `${cap.openPrefixes}P / ${cap.openSuffixes}S open`}
                  </span>
                </div>
              ) : (
                <div className="ov-meta-caption">
                  {t("일반 복사 · Ctrl+Alt+C 복사 시 접사 칸·티어 확정", "Use Ctrl+Alt+C to confirm affix slots & tiers")}
                </div>
              )}

              {(isKo ? decision.marketVerdict.ilvlNoteKo : decision.marketVerdict.ilvlNoteEn) && (
                <div className="ov-meta-caption">
                  {isKo ? decision.marketVerdict.ilvlNoteKo : decision.marketVerdict.ilvlNoteEn}
                </div>
              )}
            </div>
          </div>

          <p className="ov-verdict-line">{verdictHeadline}</p>
        </>
      )}
    </div>
  );

  return (
    <section
      className={`ov-studio ${showLiveTrade ? "has-live-trade" : ""} ${compact ? "is-compact" : ""} ${showArtPane ? "has-art" : ""}`}
      aria-label={t("아이템 시세 판단 요약", "Item price check summary")}
    >
      {/* 좌측(오버레이는 하단): 인게임 PoE 툴팁 원형 그대로 + 아트워크 + 가변 롤 슬라이더/입력 + 최하단 서사 */}
      <div
        className={`ov-poe-tt ${isRunic ? "is-runic" : ""} ${parsed.corrupted ? "is-corrupted" : ""} ${showArtPane ? "has-art" : ""}`}
        style={{ borderColor }}
      >
        <div className={showArtPane ? "ov-tt-split" : "ov-tt-main-col"}>
          {showArtPane && artUrl && (
            <div className={`ov-tt-art-pane ov-art-${parsed.rarity}`}>
              <div className="ov-tt-art-frame">
                <img
                  src={artUrl}
                  alt={displayName}
                  className="ov-tt-art-img"
                  decoding="async"
                  draggable={false}
                  onError={() => setArtFailed(true)}
                />
              </div>
            </div>
          )}

          <div className="ov-tt-main-col">
            <ItemTooltipHeader
              game={game}
              kind={parsed.headerKind}
              runic={isRunic}
              title={displayName}
              subtitle={parsed.headerSubtitle}
            />

            <div className="ov-tt-body">
              {parsed.cannotUse && (
                <>
                  <div className="ov-tt-cannot-use">
                    {t(
                      "아이템 착용 불가. 아이템 효과 미적용",
                      "You cannot use this item. Its stats will be ignored",
                    )}
                  </div>
                  {separator}
                </>
              )}
              <div className={`ov-tt-props ${showConditionControls && equipmentPropRows.some((r) => r.spec) ? "has-filters" : ""}`}>
                {parsed.itemClassRaw && <div className="ov-tt-class">{parsed.itemClassRaw}</div>}
                {equipmentPropRows.map((entry, idx) => {
                  if (!entry.spec || !showConditionControls) {
                    const label = entry.spec?.label ?? entry.plain?.label ?? "";
                    const valText = entry.spec?.valueText ?? entry.plain?.value ?? "";
                    const aug = entry.spec?.augmented ?? entry.plain?.augmented ?? false;
                    return (
                      <div key={`plain-${idx}-${label}`} className="ov-tt-prop">
                        <span className="ov-tt-prop-k">{label}:</span>{" "}
                        <span className={`ov-tt-prop-v ${aug ? "is-aug" : ""}`}>{valText}</span>
                      </div>
                    );
                  }
                  const spec = entry.spec;
                  const checked = Boolean(checkedProps[spec.key]);
                  const minVal = getEffectivePropMin(spec);
                  const toggleProp = () =>
                    setCheckedProps((prev) => ({ ...prev, [spec.key]: !prev[spec.key] }));
                  return (
                    <div
                      key={`prop-${spec.key}`}
                      className={`ov-tt-mod-row ov-tt-prop-row ${checked ? "is-checked" : ""}`}
                      onClick={toggleProp}
                      role="checkbox"
                      aria-checked={checked}
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === " " || e.key === "Enter") {
                          e.preventDefault();
                          toggleProp();
                        }
                      }}
                    >
                      <input
                        type="checkbox"
                        className="ov-mod-check ov-prop-check"
                        checked={checked}
                        tabIndex={-1}
                        aria-label={`${spec.label} ${t("검색 조건 포함", "filter")}`}
                        onChange={() => {}}
                      />
                      {checked ? (
                        <div className="ov-tt-prop-filter-grid">
                          <span className="ov-tt-prop ov-tt-prop-label-wrap">
                            <span className="ov-tt-prop-k">{spec.label}:</span>{" "}
                            <span className={`ov-tt-prop-v ${spec.augmented ? "is-aug" : ""}`}>
                              {spec.valueText}
                            </span>
                            {spec.subTag && <span className="ov-tt-prop-sub">{spec.subTag}</span>}
                          </span>
                          <label
                            className="ov-min-edit is-active is-compact"
                            onClick={(e) => e.stopPropagation()}
                            title={t(`${spec.copyLabelKo} 최소 검색값`, `Minimum ${spec.copyLabelEn}`)}
                          >
                            <span className="ov-min-op">≥</span>
                            <input
                              type="number"
                              className="ov-min-input"
                              min={0}
                              step={spec.step}
                              value={minVal}
                              placeholder={String(spec.numericValue)}
                              aria-label={`${spec.label} ${t("최소 검색값", "min value")}`}
                              onChange={(e) => {
                                const nextVal = e.target.value;
                                setCustomPropMins((prev) => ({ ...prev, [spec.key]: nextVal }));
                              }}
                            />
                            <span className="ov-min-unit" aria-hidden={!spec.unitSuffix}>
                              {spec.unitSuffix}
                            </span>
                          </label>
                        </div>
                      ) : (
                        <div className="ov-tt-prop ov-tt-prop-plain-center">
                          <span className="ov-tt-prop-k">{spec.label}:</span>{" "}
                          <span className={`ov-tt-prop-v ${spec.augmented ? "is-aug" : ""}`}>
                            {spec.valueText}
                          </span>
                          {spec.subTag && <span className="ov-tt-prop-sub">{spec.subTag}</span>}
                        </div>
                      )}
                      <span className="ov-tt-mod-balance" aria-hidden="true" />
                    </div>
                  );
                })}
              </div>

              {(parsed.itemLevel != null || parsed.requirementsText) && (
                <>
                  {separator}
                  <div className="ov-tt-meta-block">
                    {parsed.requirementsText && (
                      <div className="ov-tt-prop">
                        <span className="ov-tt-prop-k">{t("요구 사항", "Requires")}:</span>{" "}
                        <span className="ov-tt-prop-v">{parsed.requirementsText}</span>
                      </div>
                    )}
                    {parsed.itemLevel != null &&
                      (showConditionControls ? (
                        <div
                          className={`ov-tt-mod-row ov-tt-ilvl-row ${lockIlvl ? "is-checked" : ""}`}
                          onClick={() => setLockIlvl((prev) => !prev)}
                        >
                          <input
                            type="checkbox"
                            className="ov-mod-check ov-prop-check"
                            checked={lockIlvl}
                            onClick={(e) => e.stopPropagation()}
                            onChange={(e) => setLockIlvl(e.target.checked)}
                            aria-label={t("아이템 레벨 검색 조건 포함", "Include Item Level in search")}
                          />
                          {lockIlvl ? (
                            <div className="ov-tt-ilvl-grid">
                              <span className="ov-tt-ilvl-spacer" aria-hidden="true" />
                              <span className="ov-tt-prop ov-tt-ilvl-label">
                                <span className="ov-tt-prop-k">{t("아이템 레벨", "Item Level")}:</span>{" "}
                                <span className="ov-tt-prop-v">{parsed.itemLevel}</span>
                              </span>
                              <label
                                className="ov-min-edit is-active is-compact"
                                onClick={(e) => e.stopPropagation()}
                                title={t("검색 최소 아이템 레벨", "Minimum item level")}
                              >
                                <span className="ov-min-op">≥</span>
                                <input
                                  type="number"
                                  className="ov-min-input"
                                  min={1}
                                  max={100}
                                  step={1}
                                  value={minIlvlInput}
                                  placeholder={String(parsed.itemLevel)}
                                  aria-label={t("최소 아이템 레벨", "Minimum item level")}
                                  onChange={(e) => {
                                    setMinIlvlInput(e.target.value);
                                    if (e.target.value.trim() !== "") setLockIlvl(true);
                                  }}
                                />
                                <span className="ov-min-unit" aria-hidden="true" />
                              </label>
                            </div>
                          ) : (
                            <div className="ov-tt-prop ov-tt-prop-plain-center">
                              <span className="ov-tt-prop-k">{t("아이템 레벨", "Item Level")}:</span>{" "}
                              <span className="ov-tt-prop-v">{parsed.itemLevel}</span>
                            </div>
                          )}
                          <span className="ov-tt-mod-balance" aria-hidden="true" />
                        </div>
                      ) : (
                        <div className="ov-tt-prop">
                          <span className="ov-tt-prop-k">{t("아이템 레벨", "Item Level")}:</span>{" "}
                          <span className="ov-tt-prop-v">{parsed.itemLevel}</span>
                        </div>
                      ))}
                  </div>
                </>
              )}

              {parsed.enchantMods.length > 0 && (
                <>
                  {separator}
                  <div className="ov-tt-mod-group">
                    {parsed.enchantMods.map((mod, idx) => (
                      <div key={`enchant-${idx}`} className="ov-tt-prop ov-tt-prop-plain-center">
                        <span className="ov-tt-mod-text is-enchant">{mod.text}</span>
                      </div>
                    ))}
                  </div>
                </>
              )}

              {parsed.runeMods.length > 0 && (
                <>
                  {separator}
                  <div className="ov-tt-mod-group">
                    {parsed.runeMods.map((mod, idx) => (
                      <div key={`rune-${idx}`} className="ov-tt-prop ov-tt-prop-plain-center">
                        <span className="ov-tt-mod-text is-rune">{mod.text}</span>
                      </div>
                    ))}
                  </div>
                </>
              )}

              {decision.implicitRows.length > 0 && (
                <>
                  {separator}
                  <div className="ov-tt-mod-group">
                    {decision.implicitRows.map((row) =>
                      renderTooltipModRow(row, implicitHasTierCol),
                    )}
                  </div>
                </>
              )}

              {decision.modRows.length > 0 && (
                <>
                  {separator}
                  <div className="ov-tt-mod-group">
                    {decision.modRows.map((row) =>
                      renderTooltipModRow(row, explicitHasTierCol),
                    )}
                  </div>
                </>
              )}

              {(parsed.corrupted || parsed.unidentified || parsed.mirrored) && (
                <>
                  {separator}
                  <div className="ov-tt-flags">
                    {parsed.unidentified && <span className="ov-tt-flag is-red">{t("미확인", "Unidentified")}</span>}
                    {parsed.corrupted && <span className="ov-tt-flag is-red">{t("타락", "Corrupted")}</span>}
                    {parsed.mirrored && <span className="ov-tt-flag is-blue">{t("복제됨", "Mirrored")}</span>}
                  </div>
                </>
              )}

              {parsed.flavourText && (
                <>
                  {separator}
                  <div className="ov-tt-flavour">{parsed.flavourText}</div>
                </>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* 실시간 매물이 있으면 기준 시세와 가치 진단을 검색 도구 아래에 둔다. */}
      <div className="ov-market-panel">
        {showLiveTrade ? (
          <div className="ov-section ov-live-section" aria-label={t("실시간 거래소 매물", "Live Trade Listings")}>
            <div className="ov-live-head">
              <div className="ov-live-title-wrap">
                <span className="ov-sec-title">{t("실시간 거래소 시세", "Live Trade Listings")}</span>
                {liveTrade.data?.ok && (
                  <span className="ov-live-count">
                    {t(`총 ${liveTrade.data.total.toLocaleString()}건`, `${liveTrade.data.total.toLocaleString()} listed`)}
                  </span>
                )}
              </div>
              <div className="ov-live-controls">
                <div className="ov-seg" role="group" aria-label={t("매물 거래 방식", "Listing status")}>
                  {(game === "poe2"
                    ? ([
                        ["securable", t("즉시 구매", "Instant")],
                        ["online", t("온라인", "Online")],
                      ] as Array<[TradeOnlineMode, string]>)
                    : ([
                        ["online", t("온라인", "Online")],
                        ["any", t("전체", "Any")],
                      ] as Array<[TradeOnlineMode, string]>)
                  ).map(([mode, label]) => (
                    <button
                      key={mode}
                      type="button"
                      className={`ov-seg-btn ${onlineMode === mode ? "is-active" : ""}`}
                      aria-pressed={onlineMode === mode}
                      onClick={() => {
                        setOnlineMode(mode);
                        if (liveTradePayload) {
                          void runLiveTradeSearch({ ...liveTradePayload, onlineMode: mode });
                        }
                      }}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className={`ov-btn ov-live-search-btn ${liveFiltersDirty ? "is-dirty" : ""}`}
                  disabled={liveTrade.loading || !liveTradePayload}
                  onClick={() => void runLiveTradeSearch()}
                >
                  {liveTrade.loading ? (
                    <Loader2 size={12} className="spin" />
                  ) : (
                    <RefreshCw size={11} />
                  )}
                  <span>
                    {liveTrade.loading
                      ? t("검색 중…", "Searching…")
                      : liveFiltersDirty
                        ? t("조건 반영 재검색", "Re-search")
                        : t("재검색", "Refresh")}
                  </span>
                </button>
              </div>
            </div>

            {liveTrade.loading && !liveTrade.data && (
              <div className="ov-live-status">
                <Loader2 size={13} className="spin" />
                <span>
                  {t(
                    "공식 거래소에서 현재 조건과 일치하는 최저가 매물을 조회 중입니다…",
                    "Querying official trade listings matching your filters…",
                  )}
                </span>
              </div>
            )}

            {liveTrade.data?.blockedAllUnmapped && (
              <div className="ov-live-blocked-box" role="alert">
                <div className="ov-live-unmapped-head">
                  {t(
                    `선택한 옵션 ${liveTrade.data.selectedModCount ?? liveTrade.data.unmappedMods.length}개가 모두 공식 거래소 사전에 매칭되지 않아 검색을 보류했습니다.`,
                    `All ${liveTrade.data.selectedModCount ?? liveTrade.data.unmappedMods.length} selected mod(s) failed trade mapping — search paused to avoid misleading floor prices.`,
                  )}
                </div>
                {liveTrade.data.unmappedMods.length > 0 && (
                  <div className="ov-live-unmapped-list">
                    {liveTrade.data.unmappedMods.join(" · ")}
                  </div>
                )}
                {liveTradePayload && (
                  <button
                    type="button"
                    className="ov-btn ov-live-broad-btn"
                    disabled={liveTrade.loading}
                    onClick={() =>
                      void runLiveTradeSearch({
                        ...liveTradePayload,
                        allowUnmappedBroadSearch: true,
                      })
                    }
                  >
                    {t("옵션 제외하고 넓은 검색 실행", "Run Broad Search Without Mods")}
                  </button>
                )}
              </div>
            )}

            {liveTrade.data &&
              !liveTrade.data.ok &&
              !liveTrade.data.blockedAllUnmapped &&
              liveTrade.data.error && (
                <div className="ov-live-error">{liveTrade.data.error}</div>
              )}

            {liveTrade.data?.ok && liveTrade.data.unmappedMods.length > 0 && (
              <div className="ov-live-unmapped-banner" role="status">
                <div className="ov-live-unmapped-head">
                  {liveTrade.data.matchedModCount === 0
                    ? t(
                        `선택한 옵션 ${liveTrade.data.selectedModCount ?? liveTrade.data.unmappedMods.length}개 제외 · 넓은 조건으로 검색된 매물입니다`,
                        `${liveTrade.data.selectedModCount ?? liveTrade.data.unmappedMods.length} selected mod(s) excluded — showing broad search listings`,
                      )
                    : t(
                        `선택한 옵션 ${liveTrade.data.selectedModCount ?? liveTrade.data.unmappedMods.length + (liveTrade.data.matchedModCount ?? liveTrade.data.mappedCount)}개 중 ${liveTrade.data.unmappedMods.length}개 제외됨 — 아래 매물은 제외된 옵션 없이 검색된 결과입니다`,
                        `${liveTrade.data.unmappedMods.length} of ${liveTrade.data.selectedModCount ?? liveTrade.data.unmappedMods.length + (liveTrade.data.matchedModCount ?? liveTrade.data.mappedCount)} selected mod(s) skipped — listings below exclude those filters`,
                      )}
                </div>
                <div className="ov-live-unmapped-list">
                  {liveTrade.data.unmappedMods.join(" · ")}
                </div>
              </div>
            )}

            {liveTrade.data?.ok && liveTrade.data.listings.length > 0 && (
              <div className="ov-live-list">
                {liveTrade.data.listings.map((item, idx) => {
                  const unit = resolveListingCurrencyUnit(item.priceCurrency);
                  const relTime = fmtRelativeIso(item.indexedAt, isKo);
                  return (
                    <div key={`${idx}-${item.indexedAt ?? ""}-${item.priceAmount}`} className="ov-live-row">
                      <div className="ov-live-price">
                        {unit ? (
                          <CurrencyAmount unit={unit} value={item.priceAmount} isKo={isKo} />
                        ) : (
                          <span className="ov-live-minor-quote">
                            <span className="ov-orb-num">{fmtAmount(item.priceAmount)}</span>
                            <span className="ov-live-minor-unit">
                              {formatMinorCurrencyLabel(item.priceCurrency, isKo)}
                            </span>
                          </span>
                        )}
                      </div>
                      <div className="ov-live-meta">
                        {item.itemLevel != null && (
                          <span className="ov-live-ilvl">iLvl {item.itemLevel}</span>
                        )}
                        {item.corrupted && (
                          <span className="ov-live-corrupt">{t("타락", "Corrupted")}</span>
                        )}
                        {item.instantBuyout && (
                          <span className="ov-live-instant">{t("즉시", "Instant")}</span>
                        )}
                      </div>
                      <span className="ov-live-age">{relTime || "-"}</span>
                    </div>
                  );
                })}
              </div>
            )}

            {liveTrade.data?.ok && liveTrade.data.listings.length === 0 && !liveTrade.loading && (
              <div className="ov-live-empty">
                {t(
                  "현재 체크된 조건에 일치하는 매물이 없습니다. 옵션 1개를 해제하거나 80%로 완화한 뒤 [조건 반영 재검색]을 눌러 보세요.",
                  "No listings matched these filters. Uncheck 1 mod or relax to 80% and re-search.",
                )}
              </div>
            )}
          </div>
        ) : valuationSection}

        {/* 툴팁 선택과 연동되는 거래소 검색 조건 */}
        {(showConditionControls || allModRows.length > 0) && (
          <div className="ov-section">
            <div className="ov-section-kicker">
              <span className="ov-kicker-label">
                {t("거래소 검색 조건", "Trade Filter Draft")}
              </span>
              {(checkedPropCount > 0 || allModRows.length > 0) && (
                <span className="ov-meta-caption">
                  {checkedPropCount > 0
                    ? t(
                        `스탯 ${checkedPropCount} · 옵션 ${checkedModRows.length}/${allModRows.length} 선택`,
                        `${checkedPropCount} stats · ${checkedModRows.length}/${allModRows.length} mods`,
                      )
                    : t(
                        `옵션 ${checkedModRows.length}/${allModRows.length} 선택`,
                        `${checkedModRows.length}/${allModRows.length} selected`,
                      )}
                </span>
              )}
            </div>

            {(allModRows.length > 0 || checkedPropCount > 0 || equipmentPropRows.some((r) => r.spec?.scalable)) && (
              <div className="ov-form-row">
                <span className="ov-form-label">{t("수치 완화", "Min Roll")}</span>
                <div className="ov-form-control">
                  {(hasAnyAdjustableMod || equipmentPropRows.some((r) => r.spec?.scalable)) && (
                    <div
                      className="ov-seg"
                      role="group"
                      aria-label={t("검색 최소 수치 비율", "Search min ratio")}
                    >
                      {([100, 90, 80] as FilterMinRatio[]).map((r) => (
                        <button
                          key={r}
                          type="button"
                          className={`ov-seg-btn ${filterRatio === r ? "is-active" : ""}`}
                          aria-pressed={filterRatio === r}
                          onClick={() => applyRatioPreset(r)}
                        >
                          {r === 100 ? t("그대로", "100%") : `${r}%`}
                        </button>
                      ))}
                    </div>
                  )}
                  <button type="button" className="ov-link-btn" onClick={selectCoreModsOnly}>
                    {t("핵심만", "Core")}
                  </button>
                  <button type="button" className="ov-link-btn" onClick={clearAllMods}>
                    {t("해제", "Clear")}
                  </button>
                </div>
              </div>
            )}

            {showConditionControls && (
              <>
                <div className="ov-form-row">
                  <span className="ov-form-label">{t("타락 상태", "Corrupted")}</span>
                  <div
                    className="ov-seg"
                    role="group"
                    aria-label={t("타락 필터 설정", "Corrupted filter")}
                  >
                    {(
                      [
                        ["uncorrupted", t("미타락", "Clean")],
                        ["corrupted", t("타락", "Corrupt")],
                        ["any", t("무관", "Any")],
                      ] as Array<[CorruptedFilterMode, string]>
                    ).map(([mode, label]) => (
                      <button
                        key={mode}
                        type="button"
                        className={`ov-seg-btn ${mode === "corrupted" ? "is-corrupt" : ""} ${corruptedFilter === mode ? "is-active" : ""}`}
                        aria-pressed={corruptedFilter === mode}
                        onClick={() => setCorruptedFilter(mode)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>

                {fracturedModRows.length > 0 && (
                  <div className="ov-form-row">
                    <span className="ov-form-label">{t("분열 옵션", "Fractured")}</span>
                    <div
                      className="ov-seg"
                      role="group"
                      aria-label={t("분열 옵션 검색 방식", "Fractured mod search scope")}
                    >
                      <button
                        type="button"
                        className={`ov-seg-btn ${!anyFracturedAsExplicit ? "is-active" : ""}`}
                        aria-pressed={!anyFracturedAsExplicit}
                        onClick={() => setAllFracturedMode(false)}
                      >
                        {t("분열 고정", "Fractured")}
                      </button>
                      <button
                        type="button"
                        className={`ov-seg-btn ${allFracturedAsExplicit ? "is-active" : ""}`}
                        aria-pressed={allFracturedAsExplicit}
                        onClick={() => setAllFracturedMode(true)}
                      >
                        {t("일반 옵션", "As Explicit")}
                      </button>
                    </div>
                  </div>
                )}

                {onLiveTradeSearch && parsed.rarity === "rare" && parsed.baseType && (
                  <div className="ov-form-row">
                    <label className="ov-form-check-label">
                      <input
                        type="checkbox"
                        className="ov-mod-check"
                        checked={lockBase}
                        onChange={(e) => setLockBase(e.target.checked)}
                      />
                      <span className="ov-form-label">
                        {t(`베이스 고정 (${parsed.baseType})`, `Exact base (${parsed.baseType})`)}
                      </span>
                    </label>
                    <span className="ov-form-sub">
                      {lockBase ? t("동일 베이스만", "Exact base") : t("같은 부위 전체", "All in class")}
                    </span>
                  </div>
                )}

                {/* 아이템 레벨 줄이 원문에 없는 예외 경우에만 우측 폴백 입력을 표시한다 */}
                {parsed.itemLevel == null && (
                  <div className="ov-form-row">
                    <label className="ov-form-check-label">
                      <input
                        type="checkbox"
                        className="ov-mod-check"
                        checked={lockIlvl}
                        onChange={(e) => setLockIlvl(e.target.checked)}
                      />
                      <span className="ov-form-label">{t("아이템 레벨", "Item Level")}</span>
                    </label>
                    <label
                      className={`ov-min-edit ${lockIlvl ? "is-active" : "is-idle"}`}
                      title={t("검색 최소 아이템 레벨", "Minimum item level")}
                    >
                      <span className="ov-min-op">≥</span>
                      <input
                        type="number"
                        className="ov-min-input"
                        min={1}
                        max={100}
                        step={1}
                        value={minIlvlInput}
                        placeholder="80"
                        aria-label={t("최소 아이템 레벨", "Minimum item level")}
                        onChange={(e) => {
                          setMinIlvlInput(e.target.value);
                          if (e.target.value.trim() !== "") setLockIlvl(true);
                        }}
                      />
                      <span className="ov-min-unit" aria-hidden="true" />
                    </label>
                  </div>
                )}
              </>
            )}
          </div>
        )}

        {/* 빈 접사 크래프팅 호가 비교 */}
        {showCraftUpsideSection && (
          <div
            className={`ov-section ov-craft-section ${craftOpen ? "is-open" : ""}`}
            aria-label={t("엑잘 슬램 크래프팅 호가 비교", "Exalt slam craft comparison")}
          >
            <div className={`ov-craft-card ${craftOpen ? "is-open" : ""}`}>
              <button
                type="button"
                className="ov-craft-banner"
                aria-expanded={craftOpen}
                onClick={handleToggleCraftOpen}
              >
                <div className="ov-craft-banner-left">
                  <img
                    src={exaltedOrbIcon}
                    alt={t("엑잘티드 오브", "Exalted Orb")}
                    width={24}
                    height={24}
                    className="ov-craft-hero-orb"
                    decoding="async"
                  />
                  <div className="ov-craft-head-copy">
                    <span className="ov-craft-title">
                      {t("엑잘 한 번 질러볼까?", "Feeling Lucky? Slam Check")}
                    </span>
                    <span className="ov-craft-subtitle">
                      {craftOpen
                        ? canCompareCraftLive
                          ? t(
                              "시너지 1순위 1회 자동 확인 · 나머지는 클릭 시 조회",
                              "Auto-checks #1 synergy gap once · queries others on click",
                            )
                          : t(
                              "PoB 엔진 합법 후보 검증 완료 · 데스크톱 오버레이에서 실시간 이득 확인",
                              "PoB-verified legal targets · live listing gap runs in desktop overlay",
                            )
                        : t(
                            "빈 칸이 남았습니다 — 1티어 적중 시 호가가 얼마나 뛸지 확인",
                            "Open slots left — see how far listings jump if a top tier hits",
                          )}
                    </span>
                  </div>
                </div>
                <div className="ov-craft-banner-right">
                  <span className="ov-craft-open-pill">
                    {isKo
                      ? `빈 접두 ${cap.openPrefixes ?? 0} · 빈 접미 ${cap.openSuffixes ?? 0}`
                      : `${cap.openPrefixes ?? 0}P / ${cap.openSuffixes ?? 0}S`}
                  </span>
                  <span className="ov-craft-cta-chip">
                    <span>
                      {craftOpen
                        ? t("접기", "Hide")
                        : t("대박 후보 보기", "See Rolls")}
                    </span>
                    {craftOpen ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                  </span>
                </div>
              </button>

              {craftOpen && (
                <div className="ov-craft-body">
                  {craftCandidates.loading && (
                    <div className="ov-live-status">
                      <Loader2 size={13} className="spin" />
                      <span>
                        {t(
                          "현재 베이스·iLvl 기준으로 붙을 수 있는 상위 옵션을 검증 중입니다…",
                          "Checking legal top-tier open-affix targets for this base and iLvl…",
                        )}
                      </span>
                    </div>
                  )}

                  {craftCandidates.error && !craftCandidates.loading && (
                    <div className="ov-craft-note is-error">
                      <span>
                        {t(
                          `후보 검증 요청에 실패했습니다: ${craftCandidates.error}`,
                          `Candidate check failed: ${craftCandidates.error}`,
                        )}
                      </span>
                      <button
                        type="button"
                        className="ov-link-btn"
                        onClick={() => void loadCraftCandidates()}
                      >
                        {t("다시 시도", "Retry")}
                      </button>
                    </div>
                  )}

                  {craftCandidates.data && !craftCandidates.loading && (
                    <>
                      {!craftCandidates.data.eligible ? (
                        <div className="ov-craft-note">
                          {craftCandidates.data.unsupportedReason ||
                            t(
                              "현재 아이템 상태는 빈 접사 검증 미지원 대상입니다.",
                              "This item state is not supported for open-affix verification.",
                            )}
                        </div>
                      ) : (
                        <>
                          <div className="ov-craft-summary-bar">
                            <div className="ov-craft-summary-left">
                              <span className="ov-craft-verified-meta">
                                {isKo
                                  ? `PoB 검증 · 접두 ${craftCandidates.data.prefixUsed ?? "?"}/${craftCandidates.data.prefixLimit ?? "?"} · 접미 ${craftCandidates.data.suffixUsed ?? "?"}/${craftCandidates.data.suffixLimit ?? "?"}`
                                  : `PoB Verified · P ${craftCandidates.data.prefixUsed ?? "?"}/${craftCandidates.data.prefixLimit ?? "?"} · S ${craftCandidates.data.suffixUsed ?? "?"}/${craftCandidates.data.suffixLimit ?? "?"}`}
                              </span>
                              {(isKo
                                ? craftCandidates.data.synergyLabelKo
                                : craftCandidates.data.synergyLabelEn) && (
                                <span
                                  className={`ov-craft-synergy-pill syn-${craftCandidates.data.synergyTag ?? "defence"}`}
                                  title={t(
                                    "현재 붙은 명시 접사 성향에 따른 추천 순서입니다(시세 예측 아님)",
                                    "Recommended order based on existing explicit affix synergy (not a price forecast)",
                                  )}
                                >
                                  {isKo
                                    ? craftCandidates.data.synergyLabelKo
                                    : craftCandidates.data.synergyLabelEn}
                                </span>
                              )}
                            </div>
                            {craftCandidates.data.materialCost && (
                              <span className="ov-craft-cost-pill">
                                <span className="ov-craft-cost-k">
                                  {t("1회 재료비", "1x Cost")}
                                </span>
                                <img
                                  src={exaltedOrbIcon}
                                  alt={t("엑잘티드 오브", "Exalted Orb")}
                                  width={18}
                                  height={18}
                                  className="ov-craft-orb"
                                  decoding="async"
                                />
                                <strong>{fmtCraftAmount(craftCandidates.data.materialCost.amount)}</strong>
                              </span>
                            )}
                          </div>

                          {canCompareCraftLive && craftCandidates.data.candidates.length >= 2 && (
                            <div className="ov-craft-scan-bar">
                              <div className="ov-craft-scan-info">
                                {craftScan.running ? (
                                  <span className="ov-craft-scan-status is-live">
                                    <Loader2 size={11} className="spin" />
                                    {t(
                                      `안전 간격으로 상위 ${craftScan.total}개 순차 조회 중 (${craftScan.current}/${craftScan.total})…`,
                                      `Scanning top ${craftScan.total} safely (${craftScan.current}/${craftScan.total})…`,
                                    )}
                                  </span>
                                ) : craftRanking.canRank ? (
                                  <span className="ov-craft-scan-status is-done">
                                    {craftScan.completedAllTop &&
                                    craftRanking.rankedCount >=
                                      Math.min(3, craftCandidates.data.candidates.length)
                                      ? craftRanking.convertedRanking
                                        ? t(
                                            `상위 ${craftRanking.rankedCount}개 비교 완료 · 리그 환율 환산 기준 정렬`,
                                            `Top ${craftRanking.rankedCount} compared · sorted by league rate`,
                                          )
                                        : t(
                                            `상위 ${craftRanking.rankedCount}개 비교 완료 · 호가 차이 순 자동 정렬`,
                                            `Top ${craftRanking.rankedCount} compared · sorted by listing gap`,
                                          )
                                      : craftRanking.convertedRanking
                                        ? t(
                                            `조회한 후보 중 ${craftRanking.rankedCount}개 리그 환율 환산 기준 정렬`,
                                            `Ranked ${craftRanking.rankedCount} checked by league rate`,
                                          )
                                        : t(
                                            `조회한 후보 중 ${craftRanking.rankedCount}개 기준 호가 차이 순 정렬`,
                                            `Ranked among ${craftRanking.rankedCount} checked candidates`,
                                          )}
                                  </span>
                                ) : craftRanking.mixedCurrencyHold ? (
                                  <span className="ov-craft-scan-status is-warn">
                                    {t(
                                      "후보별 매물 통화가 달라 자동 순위 정렬을 보류했습니다.",
                                      "Auto-ranking held because candidate listings use mixed currencies.",
                                    )}
                                  </span>
                                ) : (
                                  <span className="ov-craft-scan-status">
                                    {craftCompareById[craftCandidates.data.candidates[0]?.id ?? ""]
                                      ?.outcome?.ok
                                      ? t(
                                          "1순위 호가 확인 완료 · 남은 상위 후보까지 순차 조회해 최고가 순으로 정렬합니다.",
                                          "#1 gap checked · scan remaining top picks to rank highest upside.",
                                        )
                                      : t(
                                          "상위 3개를 1.2초 안전 간격으로 순차 조회해 최고가 후보를 정렬합니다.",
                                          "Sequentially checks top 3 with 1.2s safe spacing to rank highest gap.",
                                        )}
                                  </span>
                                )}
                              </div>
                              {craftScan.running ? (
                                <button
                                  type="button"
                                  className="ov-btn ov-craft-scan-btn is-stop"
                                  onClick={handleAbortCraftScan}
                                >
                                  {t("스캔 중단", "Stop Scan")}
                                </button>
                              ) : (
                                <button
                                  type="button"
                                  className="ov-btn ov-craft-scan-btn"
                                  disabled={!craftBaselineReadiness.ready || anyCraftCompareLoading}
                                  onClick={() => void handleScanTopCraftCandidates()}
                                >
                                  {t(
                                    `상위 ${Math.min(3, craftCandidates.data.candidates.length)}개 최고가 스캔`,
                                    `Scan Top ${Math.min(3, craftCandidates.data.candidates.length)}`,
                                  )}
                                </button>
                              )}
                            </div>
                          )}

                          {craftScan.stopReasonKo && !craftScan.running && (
                            <div className="ov-craft-note is-warn">
                              <span>
                                {isKo ? craftScan.stopReasonKo : craftScan.stopReasonEn}
                              </span>
                            </div>
                          )}

                          {canCompareCraftLive && !craftBaselineReadiness.ready && (
                            <div className="ov-craft-note is-warn">
                              <span>
                                {isKo
                                  ? craftBaselineReadiness.reasonKo
                                  : craftBaselineReadiness.reasonEn}
                              </span>
                              {craftBaselineReadiness.reasonCode === "base_not_locked" &&
                                liveTradePayload && (
                                  <button
                                    type="button"
                                    className="ov-btn ov-craft-fix-btn"
                                    onClick={() => {
                                      setLockBase(true);
                                      void runLiveTradeSearch({
                                        ...liveTradePayload,
                                        lockBase: true,
                                      });
                                    }}
                                  >
                                    {t("베이스 고정 켜고 재검색", "Lock Base & Refresh")}
                                  </button>
                                )}
                              {craftBaselineReadiness.reasonCode === "not_uncorrupted" &&
                                liveTradePayload && (
                                  <button
                                    type="button"
                                    className="ov-btn ov-craft-fix-btn"
                                    onClick={() => {
                                      setCorruptedFilter("uncorrupted");
                                      void runLiveTradeSearch({
                                        ...liveTradePayload,
                                        corrupted: "uncorrupted",
                                      });
                                    }}
                                  >
                                    {t("미타락으로 재검색", "Search Clean")}
                                  </button>
                                )}
                              {(craftBaselineReadiness.reasonCode === "filters_dirty" ||
                                craftBaselineReadiness.reasonCode === "baseline_stale" ||
                                craftBaselineReadiness.reasonCode === "missing_fingerprint") &&
                                liveTradePayload && (
                                  <button
                                    type="button"
                                    className="ov-btn ov-craft-fix-btn"
                                    onClick={() => void runLiveTradeSearch()}
                                  >
                                    {t("기준 시세 갱신", "Refresh Base")}
                                  </button>
                                )}
                            </div>
                          )}

                          {craftRanking.orderedCandidates.length === 0 ? (
                            <div className="ov-craft-note">
                              {t(
                                "비교 가능한 단일 수치 상위 후보 옵션이 없습니다.",
                                "No verified single-value comparison candidates available.",
                              )}
                            </div>
                          ) : (
                            <div className="ov-craft-list">
                              {craftRanking.orderedCandidates.map((cand) => {
                                const state = craftCompareById[cand.id];
                                const deltaSummary = craftDeltaSummariesById[cand.id] ?? null;
                                const isTopWinner = craftRanking.topCandidateId === cand.id;
                                const rankNum = craftRanking.rankById[cand.id] ?? null;
                                const isExtraPinned = extraCraftCandidateIds.includes(cand.id);
                                const isFullTopCompared =
                                  craftScan.completedAllTop &&
                                  craftRanking.rankedCount >=
                                    Math.min(3, craftCandidates.data?.candidates.length ?? 0);
                                const renderSignedQuote = (val: number, cur: string) => {
                                  const unit = resolveListingCurrencyUnit(cur);
                                  const sign = val > 0 ? "+" : val < 0 ? "-" : "";
                                  const absStr = fmtCraftAmount(Math.abs(val));
                                  const tone =
                                    val > 0 ? "is-pos" : val < 0 ? "is-neg" : "is-zero";
                                  return (
                                    <span className={`ov-craft-val ${tone}`}>
                                      <span>
                                        {sign}
                                        {absStr}
                                      </span>
                                      {unit ? (
                                        <img
                                          src={CURRENCY_META[unit].icon}
                                          alt={isKo ? CURRENCY_META[unit].ko : CURRENCY_META[unit].en}
                                          width={18}
                                          height={18}
                                          className="ov-craft-orb"
                                          decoding="async"
                                        />
                                      ) : (
                                        <span className="ov-live-minor-unit">
                                          {formatMinorCurrencyLabel(cur, isKo)}
                                        </span>
                                      )}
                                    </span>
                                  );
                                };

                                return (
                                  <div
                                    key={cand.id}
                                    className={`ov-craft-item ${
                                      isTopWinner
                                        ? "is-top-winner"
                                        : deltaSummary?.status === "ready" &&
                                            deltaSummary.netAfterCost != null
                                          ? deltaSummary.netAfterCost > 0
                                            ? "is-hit-pos"
                                            : deltaSummary.netAfterCost < 0
                                              ? "is-hit-neg"
                                              : ""
                                          : ""
                                    }`}
                                  >
                                    <div className="ov-craft-item-head">
                                      <div className="ov-craft-item-info">
                                        <span
                                          className={`ov-craft-side-tag ${cand.side === "prefix" ? "side-prefix" : "side-suffix"} ${cand.tier === 1 ? "is-t1" : ""}`}
                                        >
                                          {cand.side === "prefix" ? t("접두", "P") : t("접미", "S")} T
                                          {cand.tier}
                                        </span>
                                        <div className="ov-craft-item-text">
                                          <span className="ov-craft-label">
                                            {isKo ? cand.labelKo : cand.labelEn}{" "}
                                            <span className="ov-craft-range">
                                              {cand.minValue}
                                              {cand.maxValue > cand.minValue
                                                ? `–${cand.maxValue}`
                                                : ""}
                                              {cand.unitSuffix}
                                            </span>
                                            {isTopWinner ? (
                                              <span className="ov-craft-winner-badge">
                                                {isFullTopCompared
                                                  ? t("최고가 후보 1위", "Top Gap #1")
                                                  : t("조회한 후보 중 1위", "#1 Checked")}
                                              </span>
                                            ) : rankNum != null ? (
                                              <span className="ov-craft-rank-tag">#{rankNum}</span>
                                            ) : null}
                                          </span>
                                          <span className="ov-craft-item-sub">
                                            {isKo
                                              ? `요구 iLvl ${cand.requiredLevel}+ · 전체 ${cand.tierCount}티어 중 T${cand.tier}`
                                              : `Req iLvl ${cand.requiredLevel}+ · T${cand.tier} of ${cand.tierCount}`}
                                          </span>
                                        </div>
                                      </div>
                                      <div className="ov-craft-item-actions">
                                        {canCompareCraftLive ? (
                                          <button
                                            type="button"
                                            className="ov-btn ov-craft-compare-btn"
                                            disabled={
                                              !craftBaselineReadiness.ready || anyCraftCompareLoading
                                            }
                                            onClick={() => void handleCompareCraftCandidate(cand)}
                                          >
                                            {state?.loading ? (
                                              <Loader2 size={11} className="spin" />
                                            ) : null}
                                            <span>
                                              {state?.loading
                                                ? t("조회 중…", "Checking…")
                                                : state?.outcome
                                                  ? t("다시 확인", "Re-check")
                                                  : t("적중 시 호가 확인", "Check Slam Gap")}
                                            </span>
                                          </button>
                                        ) : (
                                          <button
                                            type="button"
                                            className="ov-btn ov-craft-compare-btn is-copy"
                                            onClick={() => handleCopyCandidateDraft(cand)}
                                          >
                                            <span>
                                              {copiedKind === `craft:${cand.id}`
                                                ? t("복사됨", "Copied")
                                                : t("+옵션 조건 복사", "Copy +Mod")}
                                            </span>
                                          </button>
                                        )}
                                        {isExtraPinned && (
                                          <button
                                            type="button"
                                            className="ov-craft-remove-btn"
                                            aria-label={t("추가 후보 제거", "Remove added candidate")}
                                            title={t("목록에서 제거", "Remove")}
                                            onClick={() =>
                                              setExtraCraftCandidateIds((prev) =>
                                                prev.filter((id) => id !== cand.id),
                                              )
                                            }
                                          >
                                            ×
                                          </button>
                                        )}
                                      </div>
                                    </div>

                                    {state?.loading && (
                                      <div className="ov-live-status">
                                        <Loader2 size={12} className="spin" />
                                        <span>
                                          {t(
                                            "적중 시 목표 매물 호가 차이를 실시간 거래소에서 조회 중입니다…",
                                            "Checking live trade listing gap if this mod hits…",
                                          )}
                                        </span>
                                      </div>
                                    )}

                                    {state?.error && !state.loading && (
                                      <div className="ov-craft-note is-error">{state.error}</div>
                                    )}

                                    {deltaSummary && !state?.loading && (
                                      <div className="ov-craft-result">
                                        {deltaSummary.status === "ready" &&
                                        deltaSummary.currency &&
                                        deltaSummary.delta != null &&
                                        deltaSummary.baseMedian != null &&
                                        deltaSummary.targetMedian != null ? (
                                          <div className="ov-craft-kpi-grid">
                                            <div className="ov-craft-kpi">
                                              <span className="ov-craft-kpi-k">
                                                {t("목표 충족 매물의 호가 차이", "Target listing gap")}
                                              </span>
                                              <div className="ov-craft-kpi-v">
                                                {renderSignedQuote(
                                                  deltaSummary.delta,
                                                  deltaSummary.currency,
                                                )}
                                              </div>
                                              <span className="ov-craft-kpi-sub">
                                                {t(
                                                  `기준 ${fmtCraftAmount(deltaSummary.baseMedian)} → 목표 ${fmtCraftAmount(deltaSummary.targetMedian)}`,
                                                  `Base ${fmtCraftAmount(deltaSummary.baseMedian)} → ${fmtCraftAmount(deltaSummary.targetMedian)}`,
                                                )}
                                              </span>
                                            </div>

                                            <div className="ov-craft-kpi">
                                              <span className="ov-craft-kpi-k">
                                                {t("1회 재료비", "1x Material cost")}
                                              </span>
                                              <div className="ov-craft-kpi-v">
                                                {deltaSummary.materialCostAmount != null &&
                                                deltaSummary.materialCostCurrency ? (
                                                  <span className="ov-craft-val is-cost">
                                                    <span>
                                                      {fmtCraftAmount(deltaSummary.materialCostAmount)}
                                                    </span>
                                                    {(() => {
                                                      const u = resolveListingCurrencyUnit(
                                                        deltaSummary.materialCostCurrency,
                                                      );
                                                      return u ? (
                                                        <img
                                                          src={CURRENCY_META[u].icon}
                                                          alt={
                                                            isKo
                                                              ? CURRENCY_META[u].ko
                                                              : CURRENCY_META[u].en
                                                          }
                                                          width={18}
                                                          height={18}
                                                          className="ov-craft-orb"
                                                          decoding="async"
                                                        />
                                                      ) : (
                                                        <span className="ov-live-minor-unit">
                                                          {formatMinorCurrencyLabel(
                                                            deltaSummary.materialCostCurrency,
                                                            isKo,
                                                          )}
                                                        </span>
                                                      );
                                                    })()}
                                                  </span>
                                                ) : (
                                                  <span className="ov-craft-val is-zero">—</span>
                                                )}
                                              </div>
                                              <span className="ov-craft-kpi-sub">
                                                {craftCandidates.data?.materialCost
                                                  ? deltaSummary.costConverted &&
                                                    deltaSummary.convertedMaterialCostAmount != null &&
                                                    deltaSummary.currency
                                                    ? `${
                                                        isKo
                                                          ? craftCandidates.data.materialCost.methodLabelKo
                                                          : craftCandidates.data.materialCost.methodLabelEn
                                                      } (≈ ${fmtCraftAmount(
                                                        deltaSummary.convertedMaterialCostAmount,
                                                      )} ${
                                                        deltaSummary.currency === "divine"
                                                          ? "div"
                                                          : deltaSummary.currency === "exalted"
                                                            ? "ex"
                                                            : deltaSummary.currency === "chaos"
                                                              ? "c"
                                                              : deltaSummary.currency
                                                      })`
                                                    : isKo
                                                      ? craftCandidates.data.materialCost.methodLabelKo
                                                      : craftCandidates.data.materialCost.methodLabelEn
                                                  : t("원가 미확인", "Cost N/A")}
                                              </span>
                                            </div>

                                            <div
                                              className={`ov-craft-kpi is-net ${
                                                deltaSummary.netAfterCost != null
                                                  ? deltaSummary.netAfterCost > 0
                                                    ? "is-pos"
                                                    : deltaSummary.netAfterCost < 0
                                                      ? "is-neg"
                                                      : ""
                                                  : ""
                                              }`}
                                            >
                                              <span className="ov-craft-kpi-k">
                                                {t(
                                                  "적중 가정 · 비용 차감 후 차이",
                                                  "If hit · after 1x cost",
                                                )}
                                              </span>
                                              <div className="ov-craft-kpi-v">
                                                {deltaSummary.netAfterCost != null ? (
                                                  renderSignedQuote(
                                                    deltaSummary.netAfterCost,
                                                    deltaSummary.currency,
                                                  )
                                                ) : (
                                                  <span className="ov-craft-val is-zero">
                                                    {t("차감 보류", "Held")}
                                                  </span>
                                                )}
                                              </div>
                                              <span className="ov-craft-kpi-sub">
                                                {deltaSummary.netAfterCost != null
                                                  ? deltaSummary.converted
                                                    ? t("저가 5명 중앙값 · 환율 환산", "5-seller median · converted")
                                                    : t("저가 5명 중앙값", "5-seller median")
                                                  : isKo
                                                    ? deltaSummary.costDeductionHeldReasonKo || ""
                                                    : deltaSummary.costDeductionHeldReasonEn || ""}
                                              </span>
                                            </div>
                                          </div>
                                        ) : (
                                          <div className="ov-craft-note is-warn">
                                            {isKo
                                              ? deltaSummary.holdReasonKo
                                              : deltaSummary.holdReasonEn}
                                          </div>
                                        )}

                                        <div className="ov-craft-result-foot">
                                          <span className="ov-meta-caption">
                                            {isKo
                                              ? `표본: 기준 ${deltaSummary.baseSellerCount}명 · 목표 ${deltaSummary.targetSellerCount}명`
                                              : `Sample: base ${deltaSummary.baseSellerCount} · target ${deltaSummary.targetSellerCount}`}
                                            {deltaSummary.converted &&
                                            (isKo
                                              ? deltaSummary.exchangeRateNoteKo
                                              : deltaSummary.exchangeRateNoteEn)
                                              ? ` · ${
                                                  isKo
                                                    ? deltaSummary.exchangeRateNoteKo
                                                    : deltaSummary.exchangeRateNoteEn
                                                }`
                                              : ""}
                                            {deltaSummary.targetCheckedAtUnix
                                              ? ` · ${fmtRelativeUnix(deltaSummary.targetCheckedAtUnix, isKo) ?? ""}`
                                              : ""}
                                          </span>
                                          {state.outcome?.tradeUrl && (
                                            <a
                                              className="ov-craft-trade-link"
                                              href={state.outcome.tradeUrl}
                                              target="_blank"
                                              rel="noopener noreferrer"
                                              onClick={
                                                onOpenTradeUrl
                                                  ? (e) => {
                                                      e.preventDefault();
                                                      onOpenTradeUrl(state.outcome!.tradeUrl!);
                                                    }
                                                  : undefined
                                              }
                                            >
                                              {t(
                                                `목표 매물 (${state.outcome.total.toLocaleString()}건) ↗`,
                                                `Target (${state.outcome.total.toLocaleString()}) ↗`,
                                              )}
                                            </a>
                                          )}
                                        </div>
                                      </div>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          )}

                          {remainingCraftCandidates.length > 0 && (
                            <div className="ov-craft-picker-wrap">
                              <button
                                type="button"
                                className="ov-craft-picker-toggle"
                                aria-expanded={craftPickerOpen}
                                onClick={() => setCraftPickerOpen((v) => !v)}
                              >
                                {craftPickerOpen ? (
                                  <ChevronUp size={12} />
                                ) : (
                                  <ChevronDown size={12} />
                                )}
                                <span>
                                  {craftPickerOpen
                                    ? t("다른 합법 옵션 접기", "Hide other legal mods")
                                    : t(
                                        `다른 합법 옵션 고르기 (${remainingCraftCandidates.length}개)`,
                                        `Pick other legal mods (${remainingCraftCandidates.length})`,
                                      )}
                                </span>
                              </button>
                              {craftPickerOpen && (
                                <div className="ov-craft-picker-chips">
                                  {remainingCraftCandidates.map((cand) => (
                                    <button
                                      key={cand.id}
                                      type="button"
                                      className={`ov-craft-pick-chip ${cand.side === "prefix" ? "side-prefix" : "side-suffix"}`}
                                      onClick={() =>
                                        setExtraCraftCandidateIds((prev) =>
                                          prev.includes(cand.id) ? prev : [...prev, cand.id],
                                        )
                                      }
                                      title={t(
                                        "클릭하여 비교 목록에 추가",
                                        "Click to add to comparison list",
                                      )}
                                    >
                                      <span className="ov-craft-pick-side">
                                        {cand.side === "prefix" ? t("접두", "P") : t("접미", "S")} T
                                        {cand.tier}
                                      </span>
                                      <span>
                                        {isKo ? cand.labelKo : cand.labelEn} {cand.minValue}
                                        {cand.maxValue > cand.minValue ? `–${cand.maxValue}` : ""}
                                        {cand.unitSuffix}
                                      </span>
                                    </button>
                                  ))}
                                </div>
                              )}
                            </div>
                          )}

                          {!canCompareCraftLive && (
                            <div className="ov-craft-web-hint">
                              {t(
                                "실시간 거래소 호가 차이(적중 시 이득)는 사용자 PC에서 공식 거래소를 조회하는 데스크톱 오버레이에서 자동 확인됩니다.",
                                "Live trade listing gap (gain on hit) is automatically checked in the desktop overlay from your PC.",
                              )}
                            </div>
                          )}

                          <div className="ov-craft-disclaimer">
                            {t(
                              "적중을 가정한 동일 조건 호가 차이입니다. 실제 적중·판매가는 보장되지 않으며 클릭한 후보만 1회 조회합니다.",
                              "Shows listing price gap assuming the target hits. Does not guarantee hits or sale price; queries once per click.",
                            )}
                          </div>
                        </>
                      )}
                    </>
                  )}
                </div>
              )}
            </div>
          </div>
        )}

        {showLiveTrade && valuationSection}

        {/* 바로 실행 액션 + 접이식 가이드 */}
        <div className="ov-section ov-action-section">
          <div className="ov-primary-actions">
            <a
              className="ov-btn ov-btn-primary"
              href={liveTrade.data?.tradeUrl || tradeUrl}
              target="_blank"
              rel="noopener noreferrer"
              onClick={
                onOpenTradeUrl
                  ? (e) => {
                      e.preventDefault();
                      onOpenTradeUrl(liveTrade.data?.tradeUrl || tradeUrl);
                    }
                  : undefined
              }
            >
              {liveTrade.data?.tradeUrl
                ? t(
                    `공식 거래소에서 전체 보기 (${liveTrade.data.total.toLocaleString()}건) ↗`,
                    `Open Filtered Trade (${liveTrade.data.total.toLocaleString()}) ↗`,
                  )
                : resolvedLeague
                  ? t(`공식 거래소 열기 (${resolvedLeague}) ↗`, `Open Trade (${resolvedLeague}) ↗`)
                  : t("공식 거래소 열기 ↗", "Open Official Trade ↗")}
            </a>
            <div className="ov-copy-actions">
              <button type="button" className="ov-btn" onClick={handleCopyName}>
                {copiedKind === "name"
                  ? t("복사됨", "Copied")
                  : parsed.rarity === "rare"
                    ? t("베이스명 복사", "Copy Base")
                    : t("이름 복사", "Copy Name")}
              </button>
              <button type="button" className="ov-btn" onClick={handleCopyFilters}>
                {copiedKind === "filters"
                  ? t("복사됨", "Copied")
                  : t("검색 조건 복사", "Copy Draft")}
              </button>
            </div>
          </div>

          <div className="ov-action-hint">
            {liveTrade.data?.tradeUrl
              ? t(
                  "위 버튼을 누르면 체크한 조건과 최소 수치가 자동 적용된 공식 거래소 검색 결과로 바로 열립니다.",
                  "Opens the official trade site with your checked filters and minimums pre-applied.",
                )
              : t(
                  "공식 거래소는 빈 검색창으로 열립니다. 위 버튼으로 이름·조건을 복사해 확인하세요.",
                  "Opens the official trade site directly — copy the name or filter draft above to search.",
                )}
          </div>

          {(decision.relaxSuggestion || inGameSteps.length > 0) && (
            <div className="ov-guide-wrap">
              <button
                type="button"
                className="ov-guide-toggle"
                aria-expanded={guideDetailOpen}
                onClick={() => setGuideDetailOpen((v) => !v)}
              >
                {guideDetailOpen ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                {guideDetailOpen
                  ? t("검색 팁 · 인게임 가이드 접기", "Hide market tips")
                  : decision.relaxSuggestion
                    ? t(
                        `매물 적으면: ${decision.relaxSuggestion.labelKo}`,
                        `If 0 results: ${decision.relaxSuggestion.labelEn}`,
                      )
                    : t("인게임 거래소(Shift+Alt+클릭) 가이드", "In-game market guide")}
              </button>
              {guideDetailOpen && (
                <div className="ov-guide-detail">
                  {decision.relaxSuggestion && (
                    <p className="ov-summary">
                      <strong>{t("1개 완화 제안:", "Relax 1:")}</strong>{" "}
                      {isKo ? decision.relaxSuggestion.reasonKo : decision.relaxSuggestion.reasonEn}
                    </p>
                  )}
                  {inGameSteps.length > 0 && (
                    <ol className="ov-steps">
                      {inGameSteps.map((step, i) => (
                        <li key={i}>{step}</li>
                      ))}
                    </ol>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {/* 오버레이 창 전용: 유저가 [내 빌드 비교]를 눌렀을 때만 노출 */}
        {hasSlotSection && (
          <div className="ov-section">
            <SlotImpactGrid
              lang={lang}
              entries={slotEntries}
              activeSlot={slotComparison?.activeSlot}
              onSelectSlot={slotComparison?.onSelectSlot}
              slotLabel={slotLabel}
              title={t(
                `내 빌드 슬롯별 교체 영향 (${slotEntries.length}개 슬롯)`,
                `Build Slot Impact (${slotEntries.length} slot${slotEntries.length > 1 ? "s" : ""})`,
              )}
            />
          </div>
        )}

        {/* 정직한 불확실성 안내 (일반 복사 Ctrl+C 등) */}
        {uncertaintyNotes.length > 0 && (
          <div className="ov-notes" role="note">
            {uncertaintyNotes.map((note, idx) => (
              <div key={idx} className="ov-note-row">
                <span className="ov-note-dot" aria-hidden="true">•</span>
                <span>{note}</span>
              </div>
            ))}
          </div>
        )}

        {/* PoB 미반영·차단 옵션 안내 (오버레이 비교 후 문제 줄이 있을 때만 표시) */}
        {showNormWarning && normalization && (
          <div className={`ov-norm status-${normalization.status}`}>
            <button
              type="button"
              className="ov-norm-toggle"
              aria-expanded={normOpen}
              onClick={() => setNormOpen((v) => !v)}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                {normalization.status === "partial"
                  ? t("PoB 미반영 옵션 안내", "Unmodelled PoB Lines")
                  : t("해석 확인 필요", "Normalization Blocked")}
                <span className={`ov-norm-badge status-${normalization.status}`}>
                  {normalization.status === "partial"
                    ? t(
                        `${normalization.unresolvedLines.length}줄 미반영`,
                        `${normalization.unresolvedLines.length} unmodelled`,
                      )
                    : t("추측 계산 중단", "Blocked")}
                </span>
              </span>
              {normOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            </button>
            {normOpen && (
              <div className="ov-norm-body">
                {normalization.status === "partial" && (
                  <div className="ov-norm-reason" style={{ marginBottom: 4 }}>
                    {t(
                      "아래 고유/특수 옵션은 현재 PoB 엔진이 계산하지 않아 수치 변화에서 제외되었습니다.",
                      "These special mods are not currently modelled by PoB and are excluded from stat deltas.",
                    )}
                  </div>
                )}
                {issueNormLines.length > 0 ? (
                  issueNormLines.map((line, i) => (
                    <div key={`${i}-${line.original}`} className="ov-norm-line">
                      <span className={`ov-norm-line-status st-${line.status}`}>
                        {line.status === "ambiguous"
                          ? t("모호", "ambiguous")
                          : t("미계산", "unmodelled")}
                      </span>
                      <div className="ov-norm-line-text">
                        <span className="ov-norm-orig">{line.original}</span>
                        {line.reason && <span className="ov-norm-reason">{line.reason}</span>}
                      </div>
                    </div>
                  ))
                ) : (
                  <div className="ov-rule-reason">
                    {normalization.unresolvedLines.join(" / ") ||
                      t("상세 줄 정보가 없습니다.", "No line details available.")}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
      {trendModalOpen && ecoItem && sparkPoints.length >= 2 && (
        <PriceTrendModal
          lang={lang}
          itemName={displayName}
          league={economy?.data?.league ?? resolvedLeague}
          sparkline={sparkPoints}
          totalChange7d={change7d}
          currencies={currencyQuotes}
          anchorEpochSec={economy?.data?.sourceUpdatedAt ?? economy?.data?.checkedAt ?? null}
          listingCount={ecoItem.listingCount}
          onClose={() => setTrendModalOpen(false)}
        />
      )}
    </section>
  );
};
