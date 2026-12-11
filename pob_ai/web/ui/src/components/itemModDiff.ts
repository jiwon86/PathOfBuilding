import type { ItemSummary } from "../types";

const sections = ["enchantModifiers", "implicits", "explicits", "runeModifiers"] as const;
type Section = (typeof sections)[number];
type ModSources = Pick<ItemSummary, Section>;

export interface ModChange {
  kind: "removed" | "replaced" | "added" | "changed" | "upgraded" | "downgraded";
  badge?: "new" | "changed" | { delta: string; total: boolean };
  /** 패치 이력 비교 시 변경 전 원문(문구가 같고 수치만 바뀐 경우 한 줄 인라인 수치 빗금으로 표시) */
  beforeText?: string;
}

// 같은 원문이 여러 번 나올 수 있으므로 화면에 표시되는 섹션과 줄 번호로 구분한다.
export type ItemModDiff = Record<Section, (ModChange | undefined)[]>;

export function cleanPoBModTags(line: string): string {
  return line.replace(/\{[^}]+\}/g, "").trim();
}

function isEnchantLine(line: string): boolean {
  return /\(enchant\)|\{enchant\}/i.test(line);
}

/** 툴팁과 비교가 동일한 순서로 인챈트를 분리하고 중복을 제거한다. */
export function tooltipModLines({
  implicits = [], explicits = [], enchantModifiers = [], runeModifiers = [],
}: ModSources) {
  const seen = new Set<string>();
  const enchants: string[] = [];
  for (const line of [...enchantModifiers, ...implicits.filter(isEnchantLine)]) {
    const key = cleanPoBModTags(line).toLowerCase();
    if (!key || seen.has(key)) continue;
    seen.add(key);
    enchants.push(line);
  }
  return {
    enchantModifiers: enchants,
    implicits: implicits.filter((line) => !isEnchantLine(line)),
    explicits,
    runeModifiers,
  };
}

const NUMBER = /([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(%?)/g;

function parseLine(raw: string, section: Section, index: number) {
  const text = cleanPoBModTags(raw)
    .replace(/\s*\((?:crafted|fractured|enchant|implicit|scourge|desecrated)\)$/i, "")
    .replace(/−/g, "-")
    .replace(/\s+/g, " ")
    .toLowerCase();
  const numbers: { value: number; unit: string }[] = [];
  const template = text.replace(NUMBER, (_, number: string, unit: string) => {
    numbers.push({ value: Number(number.replace(/,/g, "")), unit });
    return "#" + unit;
  });
  const ambiguous =
    /\b(?:reduced|less|lose|loses|taken|costs?)\b|-\s*\d/.test(text) ||
    /\b(?:per|every) #/.test(template);
  return { section, index, key: numbers.length + ":" + template, numbers, ambiguous };
}

type ModLine = ReturnType<typeof parseLine>;

function groupMods(item: ModSources) {
  const lines = tooltipModLines(item);
  const groups = new Map<string, ModLine[]>();
  for (const section of sections) {
    lines[section].forEach((raw, index) => {
      const line = parseLine(raw, section, index);
      const group = groups.get(line.key);
      if (group) group.push(line);
      else groups.set(line.key, [line]);
    });
  }
  return groups;
}

function sumAt(lines: ModLine[], index: number): number {
  const total = lines.reduce((sum, line) => sum + line.numbers[index].value, 0);
  return Number(total.toPrecision(12));
}

// 고정 옵션과 일반 옵션 등에 나뉜 같은 저항은 합계로 비교한다. 복합 옵션은 각 수치별로 합산한다.
function numericChange(old: ModLine[], next: ModLine[]): ModChange | undefined {
  const changes = next[0].numbers
    .map(({ unit }, i) => ({
      value: Number((sumAt(next, i) - sumAt(old, i)).toPrecision(12)),
      unit,
    }))
    .filter(({ value }) => value !== 0);
  if (!changes.length) return undefined;
  const up = changes.every(({ value }) => value > 0);
  const down = changes.every(({ value }) => value < 0);
  if (
    old.some((line) => line.ambiguous) ||
    next.some((line) => line.ambiguous) ||
    (!up && !down) ||
    changes.some(({ value }) => !Number.isFinite(value))
  ) {
    return { kind: "changed", badge: "changed" };
  }
  const delta = changes.map(({ value, unit }) => (value > 0 ? "+" : "") + value + unit).join(" / ");
  return {
    kind: up ? "upgraded" : "downgraded",
    badge: { delta, total: old.length > 1 || next.length > 1 },
  };
}

function emptyDiff(): ItemModDiff {
  return { enchantModifiers: [], implicits: [], explicits: [], runeModifiers: [] };
}

// 합계가 달라져도 양쪽에 그대로 남은 줄은 강조하지 않는다.
function changedLines(lines: ModLine[], other: ModLine[]): ModLine[] {
  if (lines.length === 1) return lines;
  const values = (line: ModLine) => line.numbers.map(({ value }) => value).join(",");
  const counts = new Map<string, number>();
  for (const line of other) {
    const key = values(line);
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  const changed = lines.filter((line) => {
    const key = values(line);
    const count = counts.get(key) ?? 0;
    if (!count) return true;
    counts.set(key, count - 1);
    return false;
  });
  // 상대편에만 줄이 늘거나 줄었다면 마지막 줄에 합계 차이를 표시한다.
  return changed.length ? changed : lines.slice(-1);
}

function mark(diff: ItemModDiff, lines: ModLine[], change: ModChange) {
  lines.forEach(({ section, index }, i) => {
    // 합계 배지는 한 번만 표시한다.
    diff[section][index] = i === lines.length - 1 ? change : { kind: change.kind };
  });
}

/** 번역 전 영문 옵션을 비교한다. 빈 슬롯에는 차이를 표시하지 않는다. */
export function diffItemMods(currentItem: ModSources | null, item: ModSources) {
  if (!currentItem) return undefined;
  const current = emptyDiff();
  const pasted = emptyDiff();
  const before = groupMods(currentItem);
  const after = groupMods(item);
  for (const [key, old] of before) {
    const next = after.get(key);
    if (!next) {
      mark(current, old, { kind: "removed" });
      continue;
    }
    const change = numericChange(old, next);
    if (!change) continue;
    mark(current, changedLines(old, next), { kind: "replaced" });
    mark(pasted, changedLines(next, old), change);
  }
  for (const [key, next] of after) {
    if (!before.has(key)) {
      mark(pasted, next, {
        kind: next.some((line) => line.ambiguous) ? "changed" : "added",
        badge: "new",
      });
    }
  }
  return { current, pasted };
}
