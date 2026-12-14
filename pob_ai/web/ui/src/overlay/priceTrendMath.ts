// poe.ninja 스파크라인(%)과 현재 시세를 기반으로 일자별 추정 시세·전일 대비 변동률을 계산하는 순수 유틸.
// 외부 의존성이 없어 웹·Tauri 오버레이·Node 단위 테스트에서 그대로 공유한다.

export type TrendCurrencyUnit = "divine" | "exalted" | "chaos";

export interface DailyTrendPoint {
  /** 0 = 가장 오래된 기준일, N-1 = 최신 집계일 */
  index: number;
  /** 최신 집계일로부터 며칠 전인지 (0 = 최신일) */
  daysAgo: number;
  /** YYYY-MM-DD */
  dateIso: string;
  /** MM.DD (축/표 표시용) */
  dateLabel: string;
  /** poe.ninja 기준일(index 0) 대비 누적 변동률(%) */
  pctFromStart: number;
  /** 직전 일자 대비 변동률(%): 첫날은 null */
  pctFromPrev: number | null;
  /** 현재 시세와 누적 변동률로 역산한 해당 일자 추정 가격 (역산 불가 시 null) */
  estimatedPrice: number | null;
}

export interface DailyTrendSeries {
  points: DailyTrendPoint[];
  totalChangePct: number;
  minPrice: number | null;
  maxPrice: number | null;
  minPointIndex: number | null;
  maxPointIndex: number | null;
  hasEstimatedPrices: boolean;
}

function pad2(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

function calendarDateOffset(anchorDate: Date, daysAgo: number): { iso: string; label: string } {
  // 정오(12:00) 기준 오프셋으로 서머타임(DST) 경계에서도 날짜 건너뜀/중복을 방지한다.
  const d = new Date(
    anchorDate.getFullYear(),
    anchorDate.getMonth(),
    anchorDate.getDate() - daysAgo,
    12,
    0,
    0,
    0,
  );
  const y = d.getFullYear();
  const m = pad2(d.getMonth() + 1);
  const day = pad2(d.getDate());
  return { iso: `${y}-${m}-${day}`, label: `${m}.${day}` };
}

/**
 * poe.ninja sparkline 배열([0, ..., totalChange])을 일자별 시계열로 변환한다.
 * - `sparkline[i]`는 기준일(0일차) 가격 P0 대비 변동률(%)을 의미하므로 P_i = P0 * (1 + pct_i / 100).
 * - 최신일 가격 P_now = P0 * (1 + pct_{N-1} / 100)에서 P0를 역산한다.
 * - 전일 대비 변동률은 단순 차감(pct_i - pct_{i-1})이 아니라 실제 비율 변화 (1+pct_i/100)/(1+pct_{i-1}/100) - 1 로 계산한다.
 */
export function buildDailyTrendSeries(
  sparkline: readonly number[],
  currentPrice: number | null,
  anchorEpochSec?: number | null,
  explicitTotalChange?: number | null,
): DailyTrendSeries | null {
  const clean = sparkline.filter((v) => typeof v === "number" && Number.isFinite(v));
  if (clean.length < 2) return null;

  const anchorMs =
    typeof anchorEpochSec === "number" && Number.isFinite(anchorEpochSec) && anchorEpochSec > 0
      ? anchorEpochSec * 1000
      : Date.now();
  const anchorDate = new Date(anchorMs);

  const n = clean.length;
  const lastPct = clean[n - 1];
  const denom = 1 + lastPct / 100;
  const canEstimatePrice =
    currentPrice != null &&
    Number.isFinite(currentPrice) &&
    currentPrice > 0 &&
    denom > 0.0001;
  const basePrice = canEstimatePrice ? currentPrice / denom : null;

  const points: DailyTrendPoint[] = clean.map((pct, index) => {
    const daysAgo = n - 1 - index;
    const { iso, label } = calendarDateOffset(anchorDate, daysAgo);

    let estimatedPrice: number | null = null;
    if (basePrice != null && currentPrice != null) {
      if (index === n - 1) {
        estimatedPrice = currentPrice;
      } else {
        const raw = basePrice * (1 + pct / 100);
        estimatedPrice = Number.isFinite(raw) && raw >= 0 ? raw : null;
      }
    }

    let pctFromPrev: number | null = null;
    if (index > 0) {
      const prevFactor = 1 + clean[index - 1] / 100;
      const curFactor = 1 + pct / 100;
      if (prevFactor > 0.0001 && Number.isFinite(curFactor)) {
        pctFromPrev = ((curFactor / prevFactor) - 1) * 100;
      }
    }

    return {
      index,
      daysAgo,
      dateIso: iso,
      dateLabel: label,
      pctFromStart: pct,
      pctFromPrev,
      estimatedPrice,
    };
  });

  const priced = points.filter((p) => p.estimatedPrice != null);
  let minPrice: number | null = null;
  let maxPrice: number | null = null;
  let minPointIndex: number | null = null;
  let maxPointIndex: number | null = null;

  if (priced.length > 0) {
    for (const p of priced) {
      const val = p.estimatedPrice as number;
      if (minPrice == null || val < minPrice) {
        minPrice = val;
        minPointIndex = p.index;
      }
      if (maxPrice == null || val > maxPrice) {
        maxPrice = val;
        maxPointIndex = p.index;
      }
    }
  } else {
    let minPct = Infinity;
    let maxPct = -Infinity;
    for (const p of points) {
      if (p.pctFromStart < minPct) {
        minPct = p.pctFromStart;
        minPointIndex = p.index;
      }
      if (p.pctFromStart > maxPct) {
        maxPct = p.pctFromStart;
        maxPointIndex = p.index;
      }
    }
  }

  const totalChangePct =
    typeof explicitTotalChange === "number" && Number.isFinite(explicitTotalChange)
      ? explicitTotalChange
      : lastPct;

  return {
    points,
    totalChangePct,
    minPrice,
    maxPrice,
    minPointIndex,
    maxPointIndex,
    hasEstimatedPrices: priced.length === points.length,
  };
}
