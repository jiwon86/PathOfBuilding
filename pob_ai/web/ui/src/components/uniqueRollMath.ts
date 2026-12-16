// 고유(Unique) 아이템 가변 롤 수치 계산·범위 라벨·실시간 툴팁 미리보기 유틸

import type { ItemRollLine, ItemRollSection } from "../types";

const RANGE_TOKEN_RE = /([+-]?)\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)/g;
const NUMBER_TOKEN_RE = /[+-]?\d+(?:\.\d+)?/g;

export interface RollControlSpec {
  mode: "value" | "percent";
  min: number;
  max: number;
  step: number;
  decimals: number;
  value: number;
  unitSuffix: string;
  fillPct: number;
  actualMarkPct: number;
  pct: number;
  isMax: boolean;
}

export function rollLineKey(section: ItemRollSection, index: number): string {
  return `${section}:${index}`;
}

export function clampRollFraction(value: number): number {
  if (!Number.isFinite(value)) return 0.5;
  const clamped = Math.max(0, Math.min(1, value));
  return Math.round(clamped * 1_000_000) / 1_000_000;
}

function countNumberDecimals(n: number): number {
  if (!Number.isFinite(n)) return 0;
  const s = String(n);
  const dot = s.indexOf(".");
  return dot >= 0 ? Math.min(2, s.length - dot - 1) : 0;
}

function roundToDecimals(n: number, decimals: number): number {
  const res = decimals <= 0 ? Math.floor(n + 0.5) : Math.floor(n * 10 ** decimals + 0.5) / 10 ** decimals;
  return res === 0 ? 0 : res;
}

function extractNumbers(text: string): number[] {
  const matches = text.match(NUMBER_TOKEN_RE);
  if (!matches) return [];
  return matches.map((m) => Number.parseFloat(m)).filter((v) => Number.isFinite(v));
}

function numberSkeleton(text: string): string {
  return text.replace(NUMBER_TOKEN_RE, "#").replace(/\s+/g, " ").trim().toLowerCase();
}

// PoB가 카탈리스트·타락 배율 등을 적용해 minLine/maxLine 숫자를 바꾼 경우 실제 표시 범위 [min, max]를 추출한다.
function resolveSingleBounds(rollLine: ItemRollLine): [number, number] | null {
  if (rollLine.ranges.length !== 1) return null;
  const r = rollLine.ranges[0];
  const rawV0 = r.sign === "-" ? -r.min : r.min;
  const rawV1 = r.sign === "-" ? -r.max : r.max;

  if (rollLine.minLine && rollLine.maxLine) {
    const skel0 = numberSkeleton(rollLine.minLine);
    const skel1 = numberSkeleton(rollLine.maxLine);
    if (skel0 === skel1) {
      const nums0 = extractNumbers(rollLine.minLine);
      const nums1 = extractNumbers(rollLine.maxLine);
      if (nums0.length === nums1.length && nums0.length >= 1) {
        const diffs: number[] = [];
        for (let i = 0; i < nums0.length; i += 1) {
          if (Math.abs(nums0[i] - nums1[i]) > 1e-9) diffs.push(i);
        }
        if (diffs.length === 1) {
          const idx = diffs[0];
          return [nums0[idx], nums1[idx]];
        }
      }
    }
  }
  return [rawV0, rawV1];
}

function resolveUnitSuffix(rollLine: ItemRollLine): string {
  if (/\(-?\d+(?:\.\d+)?--?\d+(?:\.\d+)?\)%/.test(rollLine.line)) return "%";
  if (rollLine.appliedLine && /\d%/.test(rollLine.appliedLine) && !/%/.test(rollLine.line.replace(RANGE_TOKEN_RE, ""))) {
    return "%";
  }
  return "";
}

export function formatRollRangeLabel(rollLine: ItemRollLine): string {
  const single = resolveSingleBounds(rollLine);
  if (single) {
    const [b0, b1] = single;
    return `${b0}–${b1}`;
  }
  return rollLine.ranges
    .map((r) => {
      const a = r.sign === "-" ? -r.min : r.min;
      const b = r.sign === "-" ? -r.max : r.max;
      return `${a}–${b}`;
    })
    .join(" ~ ");
}

export function resolveRollControlSpec(rollLine: ItemRollLine, draftRange: number): RollControlSpec {
  const frac = clampRollFraction(draftRange);
  const actualFrac = clampRollFraction(rollLine.range);
  const pct = Math.round(frac * 100);
  const actualMarkPct = Math.round(actualFrac * 100);
  const isMax = Math.abs(frac - 1) <= 1e-4;

  const single = resolveSingleBounds(rollLine);
  if (single && single[0] < single[1]) {
    const [min, max] = single;
    const baseDecimals = rollLine.ranges[0]?.decimals ?? 0;
    const decimals = Math.min(
      2,
      Math.max(baseDecimals, countNumberDecimals(min), countNumberDecimals(max)),
    );
    const step = decimals > 0 ? Number((10 ** -decimals).toFixed(decimals)) : 1;
    const rawVal = min + frac * (max - min);
    const value = Math.max(min, Math.min(max, roundToDecimals(rawVal, decimals)));
    return {
      mode: "value",
      min,
      max,
      step,
      decimals,
      value,
      unitSuffix: resolveUnitSuffix(rollLine),
      fillPct: pct,
      actualMarkPct,
      pct,
      isMax,
    };
  }

  return {
    mode: "percent",
    min: 0,
    max: 100,
    step: 1,
    decimals: 0,
    value: pct,
    unitSuffix: "%",
    fillPct: pct,
    actualMarkPct,
    pct,
    isMax,
  };
}

export function inputValueToRollRange(rollLine: ItemRollLine, rawText: string): number | null {
  const trimmed = rawText.trim();
  if (!trimmed || trimmed === "-" || trimmed === "+") return null;
  const num = Number.parseFloat(trimmed);
  if (!Number.isFinite(num)) return null;
  const spec = resolveRollControlSpec(rollLine, rollLine.range);
  if (spec.mode === "percent") {
    const clampedPct = Math.max(0, Math.min(100, num));
    return clampRollFraction(clampedPct / 100);
  }
  const span = spec.max - spec.min;
  if (span <= 0) return 0.5;
  const clamped = Math.max(spec.min, Math.min(spec.max, num));
  return clampRollFraction((clamped - spec.min) / span);
}

export function sliderValueToRollRange(rollLine: ItemRollLine, sliderRaw: string): number | null {
  return inputValueToRollRange(rollLine, sliderRaw);
}

export function applyRollPreviewToLine(rollLine: ItemRollLine, draftRange: number): string {
  const frac = clampRollFraction(draftRange);
  if (Math.abs(frac - clampRollFraction(rollLine.range)) < 1e-6 && rollLine.appliedLine) {
    return rollLine.appliedLine;
  }

  const single = resolveSingleBounds(rollLine);
  let idx = 0;
  return rollLine.line
    .replace(RANGE_TOKEN_RE, (_full, sign: string, minStr: string, maxStr: string) => {
      const r = rollLine.ranges[idx];
      const decimals = r?.decimals ?? Math.max(
        minStr.includes(".") ? minStr.split(".")[1].length : 0,
        maxStr.includes(".") ? maxStr.split(".")[1].length : 0,
      );
      let val: number;
      if (single && idx === 0 && rollLine.ranges.length === 1) {
        const effDecimals = Math.min(
          2,
          Math.max(decimals, countNumberDecimals(single[0]), countNumberDecimals(single[1])),
        );
        val = roundToDecimals(single[0] + frac * (single[1] - single[0]), effDecimals);
      } else {
        const minNum = Number.parseFloat(minStr);
        const maxNum = Number.parseFloat(maxStr);
        let raw = minNum + frac * (maxNum - minNum);
        if (sign === "-") raw = -raw;
        val = roundToDecimals(raw, Math.min(2, decimals));
      }
      idx += 1;
      if (sign === "+" && val > 0) return `+${val}`;
      return String(val);
    })
    .replace(/\s+/g, " ")
    .trim();
}
