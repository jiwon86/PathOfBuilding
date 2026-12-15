// 빈 접사 크래프팅 조건부 호가 차이 비교(MVP Phase 1) 공용 타입 및 순수 계산 모듈.
// 확률·기대값(EV)·수익률은 계산하지 않고, 동일 조건·동일 통화·판매자 중복 제거 기반의
// '목표 충족 매물의 호가 차이(Δ)', '1회 재료비', '적중 가정 · 비용 차감 후 차이'만 산출한다.

import type { GameId } from "../types";

export const CRAFT_BASELINE_MAX_AGE_SECS = 120;
export const CRAFT_COMPARISON_CACHE_MAX_AGE_SECS = 60;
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
  /** 동일 통화·동일 리그·최신 재료비일 때만 차감, 그 외 null */
  materialCostAmount: number | null;
  materialCostCurrency: string | null;
  netAfterCost: number | null;
  costDeductionHeldReasonKo: string | null;
  costDeductionHeldReasonEn: string | null;
  baseSellerCount: number;
  targetSellerCount: number;
  baseCheckedAtUnix: number | null;
  targetCheckedAtUnix: number | null;
  holdReasonKo: string | null;
  holdReasonEn: string | null;
}

export function canonicalCurrencyKey(raw: string): string {
  const norm = raw.trim().toLowerCase();
  if (norm === "divine" || norm === "divine orb" || norm === "div") return "divine";
  if (norm === "exalted" || norm === "exalted orb" || norm === "exalt" || norm === "ex" || norm === "exa") {
    return "exalted";
  }
  if (norm === "chaos" || norm === "chaos orb" || norm === "c") return "chaos";
  return norm;
}

function roundMetric(value: number): number {
  return Math.round(value * 100) / 100;
}

interface SellerFloorSample {
  sellerCount: number;
  mixedCurrency: boolean;
  currency: string | null;
  topFive: Array<{ amount: number; currency: string }>;
}

/**
 * 양수 호가와 판매자 계정이 확인된 매물에서 통화 혼재 여부를 먼저 검사하고,
 * 단일 통화일 때만 판매자당 최저 1건으로 중복 제거한 뒤 실제 가격 오름차순 상위 5명을 추출한다.
 */
export function extractUniqueSellerFloorSample(
  listings: CraftUpsideListing[],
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

  if (currencies.size > 1) {
    const distinctSellers = new Set(valid.map((v) => v.account)).size;
    return {
      sellerCount: distinctSellers,
      mixedCurrency: true,
      currency: null,
      topFive: [],
    };
  }

  const singleCurrency = currencies.size === 1 ? Array.from(currencies)[0] : null;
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
}): CraftPriceDeltaSummary {
  const { baseResult, compareOutcome, activeLeague, materialCost } = params;
  const baseCheckedAtUnix = baseResult.checkedAtUnix ?? null;
  const targetCheckedAtUnix = compareOutcome.checkedAtUnix ?? null;

  const baseSample = extractUniqueSellerFloorSample(baseResult.listings ?? []);
  const targetSample = extractUniqueSellerFloorSample(compareOutcome.listings ?? []);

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
    netAfterCost: null,
    costDeductionHeldReasonKo: null,
    costDeductionHeldReasonEn: null,
    baseSellerCount: baseSample.sellerCount,
    targetSellerCount: targetSample.sellerCount,
    baseCheckedAtUnix,
    targetCheckedAtUnix,
    holdReasonKo,
    holdReasonEn,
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
    return emptyResult(
      "mixed_currency",
      "조회된 매물에 서로 다른 통화가 섞여 있어 환산 없는 차액 계산을 보류했습니다.",
      "Delta held because listings use mixed currencies.",
    );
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
  if (!baseCurrency || !targetCurrency || baseCurrency !== targetCurrency) {
    return emptyResult(
      "mixed_currency",
      `기준(${baseCurrency ?? "-"})과 목표(${targetCurrency ?? "-"}) 매물 통화가 달라 환산 없는 차액 계산을 보류했습니다.`,
      `Delta held because baseline (${baseCurrency ?? "-"}) and target (${targetCurrency ?? "-"}) currencies differ.`,
    );
  }

  const baseMedian = roundMetric(baseSample.topFive[2].amount);
  const targetMedian = roundMetric(targetSample.topFive[2].amount);
  const delta = roundMetric(targetMedian - baseMedian);

  let materialCostAmount: number | null = null;
  let materialCostCurrency: string | null = null;
  let netAfterCost: number | null = null;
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
    } else if (costCurrency !== baseCurrency) {
      costDeductionHeldReasonKo =
        "매물 통화와 1회 재료비 통화가 달라 환산 없는 비용 차감을 보류했습니다.";
      costDeductionHeldReasonEn =
        "Cost deduction held because listing and material currencies differ.";
    } else {
      materialCostAmount = roundMetric(materialCost.amount);
      materialCostCurrency = costCurrency;
      netAfterCost = roundMetric(delta - materialCostAmount);
    }
  } else {
    costDeductionHeldReasonKo = "1회 재료비 정보가 없어 호가 차이만 표시합니다.";
    costDeductionHeldReasonEn = "Material cost unavailable; showing listing price difference only.";
  }

  return {
    status: "ready",
    currency: baseCurrency,
    baseMedian,
    targetMedian,
    delta,
    materialCostAmount,
    materialCostCurrency,
    netAfterCost,
    costDeductionHeldReasonKo,
    costDeductionHeldReasonEn,
    baseSellerCount: baseSample.sellerCount,
    targetSellerCount: targetSample.sellerCount,
    baseCheckedAtUnix,
    targetCheckedAtUnix,
    holdReasonKo: null,
    holdReasonEn: null,
  };
}

export interface CraftCandidateRanking {
  orderedCandidates: CraftCandidate[];
  canRank: boolean;
  rankedCount: number;
  topCandidateId: string | null;
  rankById: Record<string, number>;
  mixedCurrencyHold: boolean;
}

/**
 * 동일 기준 지문·동일 통화·유효 표본(ready)이 2개 이상 모였을 때만
 * 호가 차이(Δ) 내림차순으로 정렬하고 1위(Δ > 0)를 표시한다.
 */
export function rankComparedCraftCandidates(params: {
  candidates: CraftCandidate[];
  summariesById: Record<string, CraftPriceDeltaSummary | null | undefined>;
  expectedBaseFingerprint: string | null;
  fingerprintsById: Record<string, string | null | undefined>;
}): CraftCandidateRanking {
  const { candidates, summariesById, expectedBaseFingerprint, fingerprintsById } = params;
  const expectedFp = (expectedBaseFingerprint ?? "").trim();

  const rankable: Array<{
    cand: CraftCandidate;
    index: number;
    delta: number;
    net: number;
    currency: string;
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
      rankable.push({
        cand,
        index,
        delta: summary.delta,
        net: summary.netAfterCost ?? summary.delta,
        currency: summary.currency,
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
    };
  }

  const currencies = new Set(rankable.map((entry) => entry.currency));
  if (currencies.size > 1) {
    return {
      orderedCandidates: candidates,
      canRank: false,
      rankedCount: rankable.length,
      topCandidateId: null,
      rankById: {},
      mixedCurrencyHold: true,
    };
  }

  rankable.sort((a, b) => {
    if (b.delta !== a.delta) return b.delta - a.delta;
    if (b.net !== a.net) return b.net - a.net;
    return a.index - b.index;
  });

  const rankById: Record<string, number> = {};
  rankable.forEach((entry, idx) => {
    rankById[entry.cand.id] = idx + 1;
  });
  const top = rankable[0];
  return {
    orderedCandidates: [...rankable.map((e) => e.cand), ...rest],
    canRank: true,
    rankedCount: rankable.length,
    topCandidateId: top.delta > 0 ? top.cand.id : null,
    rankById,
    mixedCurrencyHold: false,
  };
}
