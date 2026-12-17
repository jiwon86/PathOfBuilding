// 크래프팅 시뮬레이터 결정적 시드 난수 생성기(xoshiro128** + SplitMix32 시딩).
// 불변 4-튜플 상태를 사용해 히네코라의 자물쇠(사전 결과 엿보기)와 분기형 Undo 재현을 100% 보장한다.

export type PrngState = readonly [number, number, number, number];

function hashSeedString(seed: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < seed.length; i += 1) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

function splitMix32(state: number): [number, number] {
  const next = (state + 0x9e3779b9) >>> 0;
  let z = next;
  z = Math.imul(z ^ (z >>> 16), 0x85ebca6b) >>> 0;
  z = Math.imul(z ^ (z >>> 13), 0xc2b2ae35) >>> 0;
  return [(z ^ (z >>> 16)) >>> 0, next];
}

export function createPrngState(seed?: number | string): PrngState {
  let sm =
    typeof seed === "number"
      ? seed >>> 0
      : typeof seed === "string" && seed.length > 0
        ? hashSeedString(seed)
        : ((Date.now() ^ Math.floor(Math.random() * 0xffffffff)) >>> 0);
  let s0: number;
  let s1: number;
  let s2: number;
  let s3: number;
  [s0, sm] = splitMix32(sm);
  [s1, sm] = splitMix32(sm);
  [s2, sm] = splitMix32(sm);
  [s3, sm] = splitMix32(sm);
  if ((s0 | s1 | s2 | s3) === 0) {
    s0 = 1;
  }
  return [s0, s1, s2, s3];
}

function rotl(x: number, k: number): number {
  return ((x << k) | (x >>> (32 - k))) >>> 0;
}

/** 32비트 부호 없는 정수 [0, 2^32 - 1] 반환 */
export function nextUint32(state: PrngState): [number, PrngState] {
  let [s0, s1, s2, s3] = state;
  const result = Math.imul(rotl(Math.imul(s1, 5) >>> 0, 7), 9) >>> 0;
  const t = (s1 << 9) >>> 0;

  s2 = (s2 ^ s0) >>> 0;
  s3 = (s3 ^ s1) >>> 0;
  s1 = (s1 ^ s2) >>> 0;
  s0 = (s0 ^ s3) >>> 0;
  s2 = (s2 ^ t) >>> 0;
  s3 = rotl(s3, 11);

  return [result, [s0, s1, s2, s3]];
}

/** [0, 1) 부동소수점 난수 반환 */
export function nextFloat(state: PrngState): [number, PrngState] {
  const [u, next] = nextUint32(state);
  return [u / 0x100000000, next];
}

/** [min, max] 양끝 포함 정수 난수 반환 */
export function nextInt(state: PrngState, min: number, max: number): [number, PrngState] {
  const lo = Math.ceil(Math.min(min, max));
  const hi = Math.floor(Math.max(min, max));
  if (hi <= lo) return [lo, state];
  const span = hi - lo + 1;
  const [f, next] = nextFloat(state);
  return [lo + Math.min(span - 1, Math.floor(f * span)), next];
}

/** 소수 자릿수(decimals)를 반영한 [min, max] 균등 수치 굴림 */
export function nextRangeValue(
  state: PrngState,
  min: number,
  max: number,
  decimals = 0,
): [number, PrngState] {
  if (max <= min) return [min, state];
  const factor = decimals > 0 ? 10 ** Math.min(decimals, 4) : 1;
  const lo = Math.round(min * factor);
  const hi = Math.round(max * factor);
  const [rolled, next] = nextInt(state, lo, hi);
  return [decimals > 0 ? Number((rolled / factor).toFixed(decimals)) : rolled, next];
}

/** 가중치 배열에서 항목 1개를 결정적으로 추첨한다 (가중치 합 > 0 가정) */
export function pickWeighted<T>(
  state: PrngState,
  items: readonly T[],
  getWeight: (item: T) => number,
): [T | null, PrngState] {
  let total = 0;
  for (const item of items) {
    const w = getWeight(item);
    if (w > 0) total += w;
  }
  if (total <= 0 || items.length === 0) return [null, state];
  const [f, next] = nextFloat(state);
  let target = f * total;
  let lastValid: T | null = null;
  for (const item of items) {
    const w = getWeight(item);
    if (w <= 0) continue;
    lastValid = item;
    target -= w;
    if (target < 0) return [item, next];
  }
  return [lastValid, next];
}

export function serializePrngState(state: PrngState): string {
  return state.map((n) => (n >>> 0).toString(16).padStart(8, "0")).join("");
}

export function parsePrngState(hex: string): PrngState | null {
  if (!/^[0-9a-fA-F]{32}$/.test(hex)) return null;
  const parts = [0, 8, 16, 24].map((idx) => Number.parseInt(hex.slice(idx, idx + 8), 16) >>> 0);
  if ((parts[0] | parts[1] | parts[2] | parts[3]) === 0) return null;
  return [parts[0], parts[1], parts[2], parts[3]];
}
