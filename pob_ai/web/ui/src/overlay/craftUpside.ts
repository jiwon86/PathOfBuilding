// 빈 접사 크래프팅 조건부 호가 차이 비교(MVP Phase 1+) 공용 타입 및 순수 계산 모듈.
// 확률·기대값(EV)·수익률은 계산하지 않고, 동일 조건·판매자 중복 제거 기반의
// '목표 충족 매물의 호가 차이(Δ)', '1회 재료비', '적중 가정 · 비용 차감 후 차이'만 산출한다.
// 서로 다른 화폐가 섞여 있거나 재료비 통화가 다를 때는 같은 리그의 최신 poe.ninja 환율이 있을 때만 환산하고,
// 환율 부재·만료·리그 불일치·미지 통화인 경우에는 임의 추정 없이 명시적으로 보류(fail-loud)한다.

import type { GameId } from "../types";

export const CRAFT_BASELINE_MAX_AGE_SECS = 120;
export const CRAFT_COMPARISON_CACHE_MAX_AGE_SECS = 60;
export const CRAFT_CURRENCY_RATES_MAX_AGE_SECS = 86400;
export const CRAFT_MIN_UNIQUE_SELLERS = 5;
export const CRAFT_SCAN_LIVE_INTERVAL_MS = 1200;

export type CraftSynergyTag = "caster" | "attack" | "minion" | "defence";

export interface CraftMaterialCost {
  methodLabelKo: string;
  methodLabelEn: string;
  currency: string;
  amount: number;
  league: string;
  stale: boolean;
}

export interface CraftCurrencyRates {
  available: boolean;
  league: string;
  baseCurrency: "divine";
  /** 각 통화 1개당 Divine 환산가 (예: divine=1, exalted=0.0085 -> 1 div ≈ 117.6 ex) */
  ratesToDivine: Record<string, number>;
  source: "poe.ninja" | string;
  checkedAtUnix: number | null;
  sourceUpdatedAtUnix: number | null;
  stale: boolean;
}

export interface CraftCandidate {
  id: string;
  side: "prefix" | "suffix";
  group: string;
  tier: number;
  tierCount: number;
  labelKo: string;
  labelEn: string;
  templateEn: string;
  scope: "explicit";
  minValue: number;
  maxValue: number;
  unitSuffix: "%" | "";
  requiredLevel: number;
  statId: string | null;
}

export interface CraftCandidatesResponse {
  eligible: boolean;
  unsupportedReason: string | null;
  game: GameId | string;
  league: string;
  baseTypeEn: string | null;
  itemLevel: number | null;
  prefixLimit: number | null;
  prefixUsed: number | null;
  suffixLimit: number | null;
  suffixUsed: number | null;
  openPrefixes: number;
  openSuffixes: number;
  materialCost: CraftMaterialCost | null;
  /** 같은 리그 poe.ninja 화폐 환율 (혼용 통화·재료비 환산 계산용, 없으면 단일 통화만 계산) */
  currencyRates?: CraftCurrencyRates | null;
  synergyTag?: CraftSynergyTag | null;
  synergyLabelKo?: string | null;
  synergyLabelEn?: string | null;
  candidates: CraftCandidate[];
  /** PoB 엔진 검증을 통과한 전체 비교 가능 합법 단일 옵션 목록(시너지 순, 최대 24개) */
  allCandidates?: CraftCandidate[];
}

export interface CraftUpsideCandidateInput {
  id: string;
  templateEn: string;
  scope: "explicit";
  minValue: number;
  statId: string | null;
}

export interface CraftUpsideCompareRequest<TBaseReq = unknown> {
  baseRequest: TBaseReq;
  expectedBaseFingerprint: string;
  candidate: CraftUpsideCandidateInput;
}

export interface CraftUpsideListing {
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

export interface CraftUpsideCompareOutcome {
  ok: boolean;
  candidateId: string;
  baseFingerprint: string | null;
  resolvedStatId: string | null;
  queryId: string | null;
  tradeUrl: string | null;
  total: number;
  listings: CraftUpsideListing[];
  checkedAtUnix: number | null;
  rateLimitWaitSecs: number | null;
  error: string | null;
  /** 60초 로컬 비교 캐시에서 즉시 반환된 응답이면 true */
  cached?: boolean;
}

export interface CraftBaselineSnapshot {
  ok: boolean;
  total?: number;
  listings: CraftUpsideListing[];
  mappedCount?: number;
  selectedModCount?: number;
  unmappedMods: string[];
  blockedAllUnmapped?: boolean;
  queryFingerprint?: string | null;
  checkedAtUnix?: number | null;
}

export interface CraftBaselineFilterContext {
  lockBase: boolean;
  corrupted: string;
  league: string;
  selectedModCount?: number;
}

export type CraftBaselineReadiness =
  | { ready: true; queryFingerprint: string }
  | {
      ready: false;
      reasonCode:
        | "loading"
        | "no_base_result"
        | "filters_dirty"
        | "base_not_locked"
        | "not_uncorrupted"
        | "no_selected_mods"
        | "empty_base_listings"
        | "unmapped_base"
        | "missing_fingerprint"
        | "baseline_stale";
      reasonKo: string;
      reasonEn: string;
    };

export type CraftDeltaStatus =
  | "ready"
  | "insufficient_sample"
  | "mixed_currency"
  | "stale_or_changed"
  | "unmapped_base"
  | "rate_limited"
  | "error";

export interface CraftPriceDeltaSummary {
  status: CraftDeltaStatus;
  currency: string | null;
  baseMedian: number | null;
  targetMedian: number | null;
  /** 목표 충족 매물 호가 - 기준 매물 호가 (음수 그대로 유지) */
  delta: number | null;
  /** 실제 1회 재료비 수량·통화 (차감 보류 시 null) */
  materialCostAmount: number | null;
  materialCostCurrency: string | null;
  /** 재료비를 표시 통화로 환산한 값 (원 통화와 표시 통화가 다를 때만 설정) */
  convertedMaterialCostAmount?: number | null;
  netAfterCost: number | null;
  costDeductionHeldReasonKo: string | null;
  costDeductionHeldReasonEn: string | null;
  baseSellerCount: number;
  targetSellerCount: number;
  baseCheckedAtUnix: number | null;
  targetCheckedAtUnix: number | null;
  holdReasonKo: string | null;
  holdReasonEn: string | null;
  /** 표본 혼재·기준/목표 통화 차이·재료비 환산 중 하나라도 적용되었으면 true */
  converted?: boolean;
  /** 재료비를 환율 환산해 차감했으면 true */
  costConverted?: boolean;
  /** 다중 후보 환산 비교용 Divine 기준 호가 차이 */
  deltaDivine?: number | null;
  /** 다중 후보 환산 비교용 Divine 기준 차감 후 차이 */
  netAfterCostDivine?: number | null;
  /** 환산에 사용된 환율 안내 문구 */
  exchangeRateNoteKo?: string | null;
  exchangeRateNoteEn?: string | null;
}

const CURRENCY_ALIASES: Record<string, string> = {
  divine: "divine",
  "divine orb": "divine",
  div: "divine",
  exalted: "exalted",
  "exalted orb": "exalted",
  exalt: "exalted",
  ex: "exalted",
  exa: "exalted",
  chaos: "chaos",
  "chaos orb": "chaos",
  c: "chaos",
  alch: "alch",
  alchemy: "alch",
  "orb of alchemy": "alch",
  "orb-of-alchemy": "alch",
  regal: "regal",
  "regal orb": "regal",
  "regal-orb": "regal",
  annul: "annul",
  annulment: "annul",
  "orb of annulment": "annul",
  "orb-of-annulment": "annul",
  vaal: "vaal",
  "vaal orb": "vaal",
  "vaal-orb": "vaal",
  mirror: "mirror",
  "mirror of kalandra": "mirror",
  "mirror-of-kalandra": "mirror",
  mir: "mirror",
  chance: "chance",
  "orb of chance": "chance",
  "orb-of-chance": "chance",
  gcp: "gcp",
  gemcutter: "gcp",
  "gemcutter's prism": "gcp",
  "gemcutters-prism": "gcp",
  aug: "aug",
  "orb of augmentation": "aug",
  "orb-of-augmentation": "aug",
  transmute: "transmute",
  "orb of transmutation": "transmute",
  "orb-of-transmutation": "transmute",
  alt: "alt",
  alteration: "alt",
  "orb of alteration": "alt",
  "orb-of-alteration": "alt",
  scour: "scour",
  "orb of scouring": "scour",
  "orb-of-scouring": "scour",
  fusing: "fusing",
  fuse: "fusing",
  "orb of fusing": "fusing",
  "orb-of-fusing": "fusing",
  jewellers: "jewellers",
  jew: "jewellers",
  "jeweller's orb": "jewellers",
  "jewellers-orb": "jewellers",
  chromatic: "chromatic",
  chrome: "chromatic",
  chrom: "chromatic",
  "chromatic orb": "chromatic",
  "chromatic-orb": "chromatic",
  chisel: "chisel",
  "cartographer's chisel": "chisel",
  "cartographers-chisel": "chisel",
  blessed: "blessed",
  "blessed orb": "blessed",
  "blessed-orb": "blessed",
  artificer: "artificer",
  artificers: "artificer",
  "artificer's orb": "artificer",
  "artificers-orb": "artificer",
  "lesser-jewellers": "lesser-jewellers",
  "lesser-jewellers-orb": "lesser-jewellers",
  "lesser jeweller's orb": "lesser-jewellers",
  "greater-jewellers": "greater-jewellers",
  "greater-jewellers-orb": "greater-jewellers",
  "greater jeweller's orb": "greater-jewellers",
  "perfect-jewellers": "perfect-jewellers",
  "perfect-jewellers-orb": "perfect-jewellers",
  "perfect jeweller's orb": "perfect-jewellers",
  fracturing: "fracturing",
  "fracturing-orb": "fracturing",
  "fracturing orb": "fracturing",
  "hinekoras-lock": "hinekoras-lock",
  "hinekora's lock": "hinekoras-lock",
};

const SHORT_CURRENCY_UNIT: Record<string, string> = {
  divine: "div",
  exalted: "ex",
  chaos: "c",
  alch: "alch",
  regal: "regal",
  annul: "annul",
  vaal: "vaal",
  mirror: "mirror",
  chance: "chance",
  gcp: "gcp",
};

export function canonicalCurrencyKey(raw: string): string {
  const norm = raw.trim().toLowerCase();
  return CURRENCY_ALIASES[norm] ?? norm;
}

function roundMetric(value: number): number {
  const rounded = Math.round(value * 100) / 100;
  return Object.is(rounded, -0) ? 0 : rounded;
}

function roundCostMetric(value: number): number {
  if (Math.abs(value) > 0 && Math.abs(value) < 0.05) {
    const rounded = Math.round(value * 1000) / 1000;
    return Object.is(rounded, -0) ? 0 : rounded;
  }
  return roundMetric(value);
}

type RateFailureKind = "missing" | "unavailable" | "stale" | "league_mismatch";

interface ResolvedCurrencyRates {
  usable: boolean;
  failureKind: RateFailureKind | null;
  source: string;
  rates: Map<string, number>;
}

/**
 * 활성 리그와 일치하고 최신(서버 stale=false 및 checkedAtUnix 24시간 이내)이며 양수 유한값만 담은 환율 조회기를 구성한다.
 * 환율이 없거나 만료·리그 불일치이면 usable=false를 반환해 호출부가 명시적으로 보류하도록 한다.
 */
function resolveCurrencyRates(
  currencyRates: CraftCurrencyRates | null | undefined,
  activeLeague: string | null | undefined,
  nowUnix?: number,
): ResolvedCurrencyRates {
  const source = currencyRates?.source?.trim() || "poe.ninja";
  if (!currencyRates) {
    return { usable: false, failureKind: "missing", source, rates: new Map() };
  }
  const effectiveNow = nowUnix ?? Math.floor(Date.now() / 1000);
  // 백엔드가 만료/갱신 실패 시 available=false와 stale=true를 함께 반환하므로 stale 판정을 먼저 적용한다.
  if (currencyRates.stale) {
    return { usable: false, failureKind: "stale", source, rates: new Map() };
  }
  if (
    typeof currencyRates.checkedAtUnix === "number" &&
    Number.isFinite(currencyRates.checkedAtUnix) &&
    effectiveNow - currencyRates.checkedAtUnix > CRAFT_CURRENCY_RATES_MAX_AGE_SECS
  ) {
    return { usable: false, failureKind: "stale", source, rates: new Map() };
  }
  if (!currencyRates.available || currencyRates.baseCurrency !== "divine") {
    return { usable: false, failureKind: "unavailable", source, rates: new Map() };
  }
  const expectedLeague = (activeLeague ?? "").trim().toLowerCase();
  const rateLeague = (currencyRates.league ?? "").trim().toLowerCase();
  if (!expectedLeague || !rateLeague || expectedLeague !== rateLeague) {
    return { usable: false, failureKind: "league_mismatch", source, rates: new Map() };
  }

  const rates = new Map<string, number>();
  rates.set("divine", 1);
  if (currencyRates.ratesToDivine && typeof currencyRates.ratesToDivine === "object") {
    for (const [rawKey, rawVal] of Object.entries(currencyRates.ratesToDivine)) {
      const key = canonicalCurrencyKey(rawKey);
      if (!key || typeof rawVal !== "number" || !Number.isFinite(rawVal) || rawVal <= 0) {
        continue;
      }
      rates.set(key, rawVal);
    }
  }
  if (rates.size <= 1) {
    return { usable: false, failureKind: "unavailable", source, rates: new Map() };
  }
  return { usable: true, failureKind: null, source, rates };
}

function getRateToDivine(resolved: ResolvedCurrencyRates, currency: string): number | null {
  if (!resolved.usable) return null;
  const key = canonicalCurrencyKey(currency);
  if (!key) return null;
  const val = resolved.rates.get(key);
  return typeof val === "number" && Number.isFinite(val) && val > 0 ? val : null;
}

function formatRatePair(currency: string, rateToDiv: number): string {
  const unit = SHORT_CURRENCY_UNIT[currency] ?? currency;
  if (rateToDiv >= 1) {
    const divCount = rateToDiv >= 10 ? Math.round(rateToDiv).toLocaleString() : Number(rateToDiv.toFixed(1)).toString();
    return `1 ${unit} ≈ ${divCount} div`;
  }
  const perDiv = 1 / rateToDiv;
  const countStr = perDiv >= 10 ? Math.round(perDiv).toLocaleString() : Number(perDiv.toFixed(1)).toString();
  return `1 div ≈ ${countStr} ${unit}`;
}

function buildExchangeRateNote(
  resolved: ResolvedCurrencyRates,
  involvedCurrencies: Iterable<string>,
): { ko: string; en: string } {
  const priority = ["exalted", "chaos", "annul", "mirror", "vaal", "regal", "alch"];
  const unique = Array.from(
    new Set(
      Array.from(involvedCurrencies)
        .map((c) => canonicalCurrencyKey(c))
        .filter((c) => c && c !== "divine" && resolved.rates.has(c)),
    ),
  );
  unique.sort((a, b) => {
    const ia = priority.indexOf(a);
    const ib = priority.indexOf(b);
    if (ia !== -1 && ib !== -1) return ia - ib;
    if (ia !== -1) return -1;
    if (ib !== -1) return 1;
    return a.localeCompare(b);
  });
  const pairs = unique.slice(0, 2).map((cur) => formatRatePair(cur, resolved.rates.get(cur)!));
  const detail = pairs.length > 0 ? ` (${pairs.join(" · ")})` : "";
  return {
    ko: `리그 환율 환산${detail}`,
    en: `League rate${detail}`,
  };
}

function describeRateFailure(
  kind: RateFailureKind | null,
  unratedCurrencies: string[],
  context: "listing" | "cost",
): { ko: string; en: string } {
  if (unratedCurrencies.length > 0) {
    const list = unratedCurrencies.join(", ");
    if (context === "cost") {
      return {
        ko: `환율이 확인되지 않은 통화(${list})라 비용 차감을 보류했습니다.`,
        en: `Cost deduction held because exchange rate is unavailable for ${list}.`,
      };
    }
    return {
      ko: `환율이 확인되지 않은 통화(${list})가 섞여 있어 차액 계산을 보류했습니다.`,
      en: `Delta held because listings include unrated currency (${list}).`,
    };
  }
  if (kind === "stale") {
    return context === "cost"
      ? {
          ko: "리그 화폐 환율이 최신이 아니어서 다른 통화 비용 차감을 보류했습니다.",
          en: "Cost deduction held because league currency rates are stale.",
        }
      : {
          ko: "리그 화폐 환율이 최신이 아니어서 혼용 통화 차액 계산을 보류했습니다.",
          en: "Delta held because league currency rates are stale.",
        };
  }
  if (kind === "league_mismatch") {
    return context === "cost"
      ? {
          ko: "환율 리그와 검색 리그가 달라 다른 통화 비용 차감을 보류했습니다.",
          en: "Cost deduction held because exchange rate league does not match.",
        }
      : {
          ko: "환율 리그와 검색 리그가 달라 혼용 통화 차액 계산을 보류했습니다.",
          en: "Delta held because exchange rate league does not match.",
        };
  }
  return context === "cost"
    ? {
        ko: "매물 통화와 1회 재료비 통화가 달라 환산 없는 비용 차감을 보류했습니다.",
        en: "Cost deduction held because listing and material currencies differ.",
      }
    : {
        ko: "조회된 매물에 서로 다른 통화가 섞여 있고 환율 정보가 없어 차액 계산을 보류했습니다.",
        en: "Delta held because listings use mixed currencies without exchange rates.",
      };
}

export interface SellerFloorSample {
  sellerCount: number;
  mixedCurrency: boolean;
  currency: string | null;
  topFive: Array<{ amount: number; currency: string }>;
  converted: boolean;
  sourceCurrencies: string[];
  unratedCurrencies: string[];
}

/**
 * 양수 호가와 판매자 계정이 확인된 매물에서 판매자당 최저 1건으로 중복 제거한 뒤
 * 실제 가격 오름차순 상위 5명을 추출한다.
 * - 단일 통화이면 원 통화 그대로 계산(반올림 오차 없음).
 * - 여러 통화가 섞여 있으면 같은 리그 최신 poe.ninja 환율이 모든 통화를 지원할 때만 Divine 기준으로 통일 정렬하고,
 *   그렇지 않으면 mixedCurrency=true로 보류한다.
 */
export function extractUniqueSellerFloorSample(
  listings: CraftUpsideListing[],
  options?: {
    currencyRates?: CraftCurrencyRates | null;
    activeLeague?: string | null;
    nowUnix?: number;
  },
): SellerFloorSample {
  const valid: Array<{ account: string; amount: number; currency: string }> = [];
  const currencies = new Set<string>();

  for (const item of listings) {
    if (typeof item.priceAmount !== "number" || !Number.isFinite(item.priceAmount) || item.priceAmount <= 0) {
      continue;
    }
    const currency = canonicalCurrencyKey(item.priceCurrency || "");
    if (!currency) continue;
    const account = (item.accountName ?? "").trim().toLowerCase();
    if (!account) continue;
    currencies.add(currency);
    valid.push({ account, amount: item.priceAmount, currency });
  }

  const sourceCurrencies = Array.from(currencies).sort();

  if (currencies.size > 1) {
    const resolved = resolveCurrencyRates(
      options?.currencyRates,
      options?.activeLeague,
      options?.nowUnix,
    );
    const unrated = resolved.usable
      ? sourceCurrencies.filter((cur) => getRateToDivine(resolved, cur) === null)
      : [];
    if (!resolved.usable || unrated.length > 0) {
      const distinctSellers = new Set(valid.map((v) => v.account)).size;
      return {
        sellerCount: distinctSellers,
        mixedCurrency: true,
        currency: null,
        topFive: [],
        converted: false,
        sourceCurrencies,
        unratedCurrencies: unrated,
      };
    }

    // 모든 통화가 유효 환율을 가지므로 Divine 기준으로 판매자별 최저 매물 1건만 남긴다.
    const bySellerDivine = new Map<string, number>();
    for (const entry of valid) {
      const rate = getRateToDivine(resolved, entry.currency)!;
      const amountDivine = entry.amount * rate;
      const prev = bySellerDivine.get(entry.account);
      if (prev === undefined || amountDivine < prev) {
        bySellerDivine.set(entry.account, amountDivine);
      }
    }
    const sortedDivine = Array.from(bySellerDivine.values()).sort((a, b) => a - b);
    const topFive = sortedDivine.slice(0, CRAFT_MIN_UNIQUE_SELLERS).map((amount) => ({
      amount,
      currency: "divine",
    }));

    return {
      sellerCount: sortedDivine.length,
      mixedCurrency: false,
      currency: "divine",
      topFive,
      converted: true,
      sourceCurrencies,
      unratedCurrencies: [],
    };
  }

  const singleCurrency = currencies.size === 1 ? sourceCurrencies[0] : null;
  const bySeller = new Map<string, number>();
  for (const entry of valid) {
    const prev = bySeller.get(entry.account);
    if (prev === undefined || entry.amount < prev) {
      bySeller.set(entry.account, entry.amount);
    }
  }

  const sortedAmounts = Array.from(bySeller.values()).sort((a, b) => a - b);
  const topFive =
    singleCurrency != null
      ? sortedAmounts.slice(0, CRAFT_MIN_UNIQUE_SELLERS).map((amount) => ({
          amount,
          currency: singleCurrency,
        }))
      : [];

  return {
    sellerCount: sortedAmounts.length,
    mixedCurrency: false,
    currency: singleCurrency,
    topFive,
    converted: false,
    sourceCurrencies,
    unratedCurrencies: [],
  };
}

/**
 * 현재 기준 실시간 검색 결과가 크래프팅 1회 비교의 안전한 기준군인지 검증한다.
 */
export function evaluateCraftCompareBaseline(params: {
  baseLoading: boolean;
  liveFiltersDirty: boolean;
  baseResult: CraftBaselineSnapshot | null;
  filterContext: CraftBaselineFilterContext | null;
  nowUnix?: number;
}): CraftBaselineReadiness {
  const { baseLoading, liveFiltersDirty, baseResult, filterContext } = params;
  const nowUnix = params.nowUnix ?? Math.floor(Date.now() / 1000);

  if (baseLoading) {
    return {
      ready: false,
      reasonCode: "loading",
      reasonKo: "기준 거래소 시세를 조회 중입니다.",
      reasonEn: "Loading baseline trade listings.",
    };
  }
  if (!baseResult || !baseResult.ok || !filterContext) {
    return {
      ready: false,
      reasonCode: "no_base_result",
      reasonKo: "먼저 기준 거래소 시세를 정상 조회해야 비교할 수 있습니다.",
      reasonEn: "Run a successful baseline trade search first.",
    };
  }
  if (liveFiltersDirty) {
    return {
      ready: false,
      reasonCode: "filters_dirty",
      reasonKo: "검색 조건이 변경되었습니다. [조건 반영 재검색]으로 기준 시세를 먼저 갱신해 주세요.",
      reasonEn: "Filters changed. Refresh the baseline trade search first.",
    };
  }
  if (!filterContext.lockBase) {
    return {
      ready: false,
      reasonCode: "base_not_locked",
      reasonKo: "동일 베이스 비교를 위해 [베이스 고정]을 켜고 기준 시세를 다시 조회해 주세요.",
      reasonEn: "Enable Exact Base and refresh baseline search to compare.",
    };
  }
  if (filterContext.corrupted !== "uncorrupted") {
    return {
      ready: false,
      reasonCode: "not_uncorrupted",
      reasonKo: "미타락 기준 매물에서만 호가 차이를 비교할 수 있습니다.",
      reasonEn: "Baseline search must be filtered to Uncorrupted listings.",
    };
  }
  const effectiveSelectedMods =
    filterContext.selectedModCount ?? baseResult.selectedModCount ?? baseResult.mappedCount;
  if (effectiveSelectedMods !== undefined && effectiveSelectedMods <= 0) {
    return {
      ready: false,
      reasonCode: "no_selected_mods",
      reasonKo: "최소 1개 이상의 옵션을 체크해 기준 시세를 조회해야 비교할 수 있습니다.",
      reasonEn: "Select at least 1 mod in baseline search before comparing.",
    };
  }
  if ((baseResult.listings?.length ?? 0) === 0 || baseResult.total === 0) {
    return {
      ready: false,
      reasonCode: "empty_base_listings",
      reasonKo: "기준 매물이 0건이라 호가 차이를 비교할 수 없습니다. 조건을 완화해 기준 시세를 먼저 확보해 주세요.",
      reasonEn: "Baseline has 0 listings. Relax filters and refresh baseline first.",
    };
  }
  if (baseResult.blockedAllUnmapped || (baseResult.unmappedMods?.length ?? 0) > 0) {
    return {
      ready: false,
      reasonCode: "unmapped_base",
      reasonKo: "기준 검색에 미매핑 또는 넓은 검색이 포함되어 비교를 보류했습니다.",
      reasonEn: "Comparison paused because baseline search has unmapped or broad filters.",
    };
  }
  const fp = (baseResult.queryFingerprint ?? "").trim();
  if (!fp) {
    return {
      ready: false,
      reasonCode: "missing_fingerprint",
      reasonKo: "기준 검색 조건 지문이 없어 비교를 보류했습니다. [재검색]을 눌러 주세요.",
      reasonEn: "Missing baseline query fingerprint. Refresh baseline search.",
    };
  }
  if (
    typeof baseResult.checkedAtUnix === "number" &&
    Number.isFinite(baseResult.checkedAtUnix) &&
    nowUnix - baseResult.checkedAtUnix > CRAFT_BASELINE_MAX_AGE_SECS
  ) {
    return {
      ready: false,
      reasonCode: "baseline_stale",
      reasonKo: "기준 시세가 2분 이상 지났습니다. [재검색]으로 최신 기준을 받아 주세요.",
      reasonEn: "Baseline search is older than 2 minutes. Refresh before comparing.",
    };
  }

  return { ready: true, queryFingerprint: fp };
}

/**
 * 기준 매물과 목표 옵션 1개 추가 매물의 저가 5명 중앙값(3번째) 호가 차이를 계산한다.
 */
export function computeCraftPriceDelta(params: {
  baseResult: CraftBaselineSnapshot;
  compareOutcome: CraftUpsideCompareOutcome;
  activeLeague: string;
  materialCost: CraftMaterialCost | null;
  currencyRates?: CraftCurrencyRates | null;
  nowUnix?: number;
}): CraftPriceDeltaSummary {
  const { baseResult, compareOutcome, activeLeague, materialCost, currencyRates, nowUnix } = params;
  const baseCheckedAtUnix = baseResult.checkedAtUnix ?? null;
  const targetCheckedAtUnix = compareOutcome.checkedAtUnix ?? null;

  const resolvedRates = resolveCurrencyRates(currencyRates, activeLeague, nowUnix);
  const sampleOpts = { currencyRates, activeLeague, nowUnix };
  const baseSample = extractUniqueSellerFloorSample(baseResult.listings ?? [], sampleOpts);
  const targetSample = extractUniqueSellerFloorSample(compareOutcome.listings ?? [], sampleOpts);

  const emptyResult = (
    status: CraftDeltaStatus,
    holdReasonKo: string,
    holdReasonEn: string,
  ): CraftPriceDeltaSummary => ({
    status,
    currency: null,
    baseMedian: null,
    targetMedian: null,
    delta: null,
    materialCostAmount: null,
    materialCostCurrency: null,
    convertedMaterialCostAmount: null,
    netAfterCost: null,
    costDeductionHeldReasonKo: null,
    costDeductionHeldReasonEn: null,
    baseSellerCount: baseSample.sellerCount,
    targetSellerCount: targetSample.sellerCount,
    baseCheckedAtUnix,
    targetCheckedAtUnix,
    holdReasonKo,
    holdReasonEn,
    converted: false,
    costConverted: false,
    deltaDivine: null,
    netAfterCostDivine: null,
    exchangeRateNoteKo: null,
    exchangeRateNoteEn: null,
  });

  if (!compareOutcome.ok) {
    if (compareOutcome.rateLimitWaitSecs != null) {
      return emptyResult(
        "rate_limited",
        compareOutcome.error ||
          `공식 거래소 요청 한도에 도달했습니다. ${compareOutcome.rateLimitWaitSecs}초 후 다시 시도해 주세요.`,
        compareOutcome.error ||
          `Official trade rate limit reached. Try again in ${compareOutcome.rateLimitWaitSecs}s.`,
      );
    }
    return emptyResult(
      "error",
      compareOutcome.error || "목표 조건 거래소 조회에 실패했습니다.",
      compareOutcome.error || "Failed to query official trade listings for this target.",
    );
  }

  if (baseResult.blockedAllUnmapped || (baseResult.unmappedMods?.length ?? 0) > 0) {
    return emptyResult(
      "unmapped_base",
      "기준 검색에 미매핑·넓은 검색 조건이 포함되어 차액을 보류했습니다.",
      "Delta held because baseline search excludes unmapped filters.",
    );
  }

  const baseFp = (baseResult.queryFingerprint ?? "").trim();
  const cmpFp = (compareOutcome.baseFingerprint ?? "").trim();
  if (!baseFp || !cmpFp || baseFp !== cmpFp) {
    return emptyResult(
      "stale_or_changed",
      "기준 검색 조건이 변경되어 이전 비교 결과를 무효화했습니다. 다시 비교해 주세요.",
      "Baseline conditions changed. Run comparison again.",
    );
  }

  if (baseSample.mixedCurrency || targetSample.mixedCurrency) {
    const unrated = Array.from(
      new Set([...baseSample.unratedCurrencies, ...targetSample.unratedCurrencies]),
    );
    const reason = describeRateFailure(resolvedRates.failureKind, unrated, "listing");
    return emptyResult("mixed_currency", reason.ko, reason.en);
  }

  if (
    baseSample.sellerCount < CRAFT_MIN_UNIQUE_SELLERS ||
    targetSample.sellerCount < CRAFT_MIN_UNIQUE_SELLERS
  ) {
    return emptyResult(
      "insufficient_sample",
      `표본 부족으로 차액을 보류했습니다 (판매자 기준 ${baseSample.sellerCount}명 · 목표 ${targetSample.sellerCount}명, 각 ${CRAFT_MIN_UNIQUE_SELLERS}명 이상 필요).`,
      `Insufficient sample to compare (baseline ${baseSample.sellerCount} sellers · target ${targetSample.sellerCount} sellers; need ${CRAFT_MIN_UNIQUE_SELLERS}+ each).`,
    );
  }

  const baseCurrency = baseSample.currency;
  const targetCurrency = targetSample.currency;
  if (!baseCurrency || !targetCurrency) {
    return emptyResult(
      "mixed_currency",
      "매물 통화를 확인할 수 없어 차액 계산을 보류했습니다.",
      "Delta held because listing currency could not be determined.",
    );
  }

  const allListingCurrencies = new Set<string>([
    ...baseSample.sourceCurrencies,
    ...targetSample.sourceCurrencies,
  ]);
  const involvedRateCurrencies = new Set<string>();

  let displayCurrency: string;
  let baseExact: number;
  let targetExact: number;
  let listingConverted = false;
  let deltaDivineExact: number | null = null;

  if (!baseSample.converted && !targetSample.converted && baseCurrency === targetCurrency) {
    // 기준·목표 모두 단일 동일 통화: 원 통화 그대로 계산하고 환율이 있으면 순위 비교용 Divine 차이만 병행 산출한다.
    displayCurrency = baseCurrency;
    baseExact = baseSample.topFive[2].amount;
    targetExact = targetSample.topFive[2].amount;
    const nativeRate = getRateToDivine(resolvedRates, displayCurrency);
    if (nativeRate !== null) {
      deltaDivineExact = (targetExact - baseExact) * nativeRate;
    }
  } else {
    // 표본 내 혼재 또는 기준↔목표 통화 불일치: 최신 poe.ninja 환율로 양쪽 중앙값을 Divine 환산 후 자연스러운 표시 통화로 통일한다.
    const baseRate = getRateToDivine(resolvedRates, baseCurrency);
    const targetRate = getRateToDivine(resolvedRates, targetCurrency);
    if (!resolvedRates.usable || baseRate === null || targetRate === null) {
      const unrated: string[] = [];
      if (resolvedRates.usable) {
        if (baseRate === null) unrated.push(baseCurrency);
        if (targetRate === null && targetCurrency !== baseCurrency) unrated.push(targetCurrency);
      }
      const reason = describeRateFailure(resolvedRates.failureKind, unrated, "listing");
      return emptyResult("mixed_currency", reason.ko, reason.en);
    }

    const baseDivine = baseSample.topFive[2].amount * baseRate;
    const targetDivine = targetSample.topFive[2].amount * targetRate;
    deltaDivineExact = targetDivine - baseDivine;

    if (allListingCurrencies.has("divine") || Math.max(baseDivine, targetDivine) >= 1) {
      displayCurrency = "divine";
    } else if (
      allListingCurrencies.has("exalted") &&
      getRateToDivine(resolvedRates, "exalted") !== null
    ) {
      displayCurrency = "exalted";
    } else if (
      allListingCurrencies.has("chaos") &&
      getRateToDivine(resolvedRates, "chaos") !== null
    ) {
      displayCurrency = "chaos";
    } else {
      displayCurrency = "divine";
    }

    const displayRate = getRateToDivine(resolvedRates, displayCurrency)!;
    baseExact = baseDivine / displayRate;
    targetExact = targetDivine / displayRate;
    listingConverted = true;
    for (const c of allListingCurrencies) {
      involvedRateCurrencies.add(c);
    }
    involvedRateCurrencies.add(displayCurrency);
  }

  const deltaExact = targetExact - baseExact;
  const baseMedian = roundMetric(baseExact);
  const targetMedian = roundMetric(targetExact);
  const delta = roundMetric(deltaExact);

  let materialCostAmount: number | null = null;
  let materialCostCurrency: string | null = null;
  let convertedMaterialCostAmount: number | null = null;
  let netAfterCost: number | null = null;
  let netAfterCostDivineExact: number | null = null;
  let costConverted = false;
  let costDeductionHeldReasonKo: string | null = null;
  let costDeductionHeldReasonEn: string | null = null;

  if (materialCost && Number.isFinite(materialCost.amount) && materialCost.amount > 0) {
    const costCurrency = canonicalCurrencyKey(materialCost.currency);
    const sameLeague =
      Boolean(activeLeague.trim()) &&
      materialCost.league.trim().toLowerCase() === activeLeague.trim().toLowerCase();
    if (materialCost.stale) {
      costDeductionHeldReasonKo = "재료비 시세가 최신이 아니어서 비용 차감을 보류했습니다.";
      costDeductionHeldReasonEn = "Cost deduction held because material price data is stale.";
    } else if (!sameLeague) {
      costDeductionHeldReasonKo = "재료비 리그와 검색 리그가 달라 비용 차감을 보류했습니다.";
      costDeductionHeldReasonEn = "Cost deduction held due to league mismatch.";
    } else if (costCurrency === displayCurrency) {
      materialCostAmount = roundMetric(materialCost.amount);
      materialCostCurrency = costCurrency;
      const netExact = deltaExact - materialCost.amount;
      netAfterCost = roundMetric(netExact);
      const displayRate = getRateToDivine(resolvedRates, displayCurrency);
      if (displayRate !== null) {
        netAfterCostDivineExact = netExact * displayRate;
      }
    } else {
      // 매물 표시 통화와 1회 재료비 통화가 다를 때 최신 poe.ninja 환율로 환산 차감한다.
      const costRate = getRateToDivine(resolvedRates, costCurrency);
      const displayRate = getRateToDivine(resolvedRates, displayCurrency);
      if (resolvedRates.usable && costRate !== null && displayRate !== null) {
        const costInDisplayExact = materialCost.amount * (costRate / displayRate);
        const netExact = deltaExact - costInDisplayExact;
        materialCostAmount = roundMetric(materialCost.amount);
        materialCostCurrency = costCurrency;
        convertedMaterialCostAmount = roundCostMetric(costInDisplayExact);
        netAfterCost = roundMetric(netExact);
        netAfterCostDivineExact = netExact * displayRate;
        costConverted = true;
        involvedRateCurrencies.add(costCurrency);
        involvedRateCurrencies.add(displayCurrency);
      } else {
        const unrated: string[] = [];
        if (resolvedRates.usable) {
          if (costRate === null) unrated.push(costCurrency);
          if (displayRate === null && displayCurrency !== costCurrency) unrated.push(displayCurrency);
        }
        const reason = describeRateFailure(resolvedRates.failureKind, unrated, "cost");
        costDeductionHeldReasonKo = reason.ko;
        costDeductionHeldReasonEn = reason.en;
      }
    }
  } else {
    costDeductionHeldReasonKo = "1회 재료비 정보가 없어 호가 차이만 표시합니다.";
    costDeductionHeldReasonEn = "Material cost unavailable; showing listing price difference only.";
  }

  const converted = listingConverted || costConverted;
  const note = converted ? buildExchangeRateNote(resolvedRates, involvedRateCurrencies) : null;

  return {
    status: "ready",
    currency: displayCurrency,
    baseMedian,
    targetMedian,
    delta,
    materialCostAmount,
    materialCostCurrency,
    convertedMaterialCostAmount,
    netAfterCost,
    costDeductionHeldReasonKo,
    costDeductionHeldReasonEn,
    baseSellerCount: baseSample.sellerCount,
    targetSellerCount: targetSample.sellerCount,
    baseCheckedAtUnix,
    targetCheckedAtUnix,
    holdReasonKo: null,
    holdReasonEn: null,
    converted,
    costConverted,
    deltaDivine: deltaDivineExact,
    netAfterCostDivine: netAfterCostDivineExact,
    exchangeRateNoteKo: note?.ko ?? null,
    exchangeRateNoteEn: note?.en ?? null,
  };
}

export interface CraftCandidateRanking {
  orderedCandidates: CraftCandidate[];
  canRank: boolean;
  rankedCount: number;
  topCandidateId: string | null;
  rankById: Record<string, number>;
  mixedCurrencyHold: boolean;
  convertedRanking: boolean;
}

/**
 * 동일 기준 지문·유효 표본(ready)이 2개 이상 모였을 때 호가 차이(Δ) 내림차순으로 정렬하고 1위(Δ > 0)를 표시한다.
 * - 후보별 표시 통화가 다르면 summary.deltaDivine 또는 같은 리그 최신 currencyRates로 Divine 기준 비교한다.
 * - 환산이 불가능한 통화가 하나라도 있으면 임의 비교 없이 mixedCurrencyHold=true로 보류한다.
 */
export function rankComparedCraftCandidates(params: {
  candidates: CraftCandidate[];
  summariesById: Record<string, CraftPriceDeltaSummary | null | undefined>;
  expectedBaseFingerprint: string | null;
  fingerprintsById: Record<string, string | null | undefined>;
  currencyRates?: CraftCurrencyRates | null;
  activeLeague?: string | null;
  nowUnix?: number;
}): CraftCandidateRanking {
  const {
    candidates,
    summariesById,
    expectedBaseFingerprint,
    fingerprintsById,
    currencyRates,
    activeLeague,
    nowUnix,
  } = params;
  const expectedFp = (expectedBaseFingerprint ?? "").trim();
  const resolvedRates = resolveCurrencyRates(currencyRates, activeLeague, nowUnix);

  const rankable: Array<{
    cand: CraftCandidate;
    index: number;
    delta: number;
    net: number;
    currency: string;
    deltaDivine: number | null;
    netDivine: number | null;
  }> = [];
  const rest: CraftCandidate[] = [];

  candidates.forEach((cand, index) => {
    const summary = summariesById[cand.id];
    const fp = (fingerprintsById[cand.id] ?? "").trim();
    if (
      expectedFp &&
      fp === expectedFp &&
      summary &&
      summary.status === "ready" &&
      summary.currency &&
      summary.delta != null &&
      Number.isFinite(summary.delta)
    ) {
      const rate = getRateToDivine(resolvedRates, summary.currency);
      const deltaDivine =
        typeof summary.deltaDivine === "number" && Number.isFinite(summary.deltaDivine)
          ? summary.deltaDivine
          : rate !== null
            ? summary.delta * rate
            : null;
      const netVal = summary.netAfterCost ?? summary.delta;
      const netDivine =
        typeof summary.netAfterCostDivine === "number" && Number.isFinite(summary.netAfterCostDivine)
          ? summary.netAfterCostDivine
          : rate !== null
            ? netVal * rate
            : deltaDivine;
      rankable.push({
        cand,
        index,
        delta: summary.delta,
        net: netVal,
        currency: summary.currency,
        deltaDivine,
        netDivine,
      });
    } else {
      rest.push(cand);
    }
  });

  if (rankable.length < 2) {
    return {
      orderedCandidates: candidates,
      canRank: false,
      rankedCount: rankable.length,
      topCandidateId: null,
      rankById: {},
      mixedCurrencyHold: false,
      convertedRanking: false,
    };
  }

  const currencies = new Set(rankable.map((entry) => entry.currency));
  let convertedRanking = false;

  if (currencies.size > 1) {
    const allHaveDivine = rankable.every(
      (entry) => entry.deltaDivine !== null && Number.isFinite(entry.deltaDivine),
    );
    if (!allHaveDivine) {
      return {
        orderedCandidates: candidates,
        canRank: false,
        rankedCount: rankable.length,
        topCandidateId: null,
        rankById: {},
        mixedCurrencyHold: true,
        convertedRanking: false,
      };
    }
    convertedRanking = true;
    rankable.sort((a, b) => {
      const da = a.deltaDivine!;
      const db = b.deltaDivine!;
      if (db !== da) return db - da;
      const na = a.netDivine ?? da;
      const nb = b.netDivine ?? db;
      if (nb !== na) return nb - na;
      return a.index - b.index;
    });
  } else {
    rankable.sort((a, b) => {
      if (b.delta !== a.delta) return b.delta - a.delta;
      if (b.net !== a.net) return b.net - a.net;
      return a.index - b.index;
    });
  }

  const rankById: Record<string, number> = {};
  rankable.forEach((entry, idx) => {
    rankById[entry.cand.id] = idx + 1;
  });
  const top = rankable[0];
  const topScore = convertedRanking ? top.deltaDivine! : top.delta;
  return {
    orderedCandidates: [...rankable.map((e) => e.cand), ...rest],
    canRank: true,
    rankedCount: rankable.length,
    topCandidateId: topScore > 0 ? top.cand.id : null,
    rankById,
    mixedCurrencyHold: false,
    convertedRanking,
  };
}
