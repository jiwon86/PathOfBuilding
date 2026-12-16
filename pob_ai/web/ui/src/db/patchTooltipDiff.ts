/**
 * 패치 이력(DbDiffEntry)의 변경 내역을 정통 PoE 툴팁 내부 인라인 디프
 * (빗금 제거 · 초록 상향/추가 · 주황 하향 · 금색 조정)로 투영하는 순수 변환기.
 */
import { cleanPoBModTags, tooltipModLines, type ItemModDiff, type ModChange } from "../components/itemModDiff";
import type {
  GemTooltipData,
  GemTooltipStatLine,
  ItemSummary,
  SlotRuneEntry,
  TooltipDiffKind,
  TooltipPropertyDiff,
  TreeLayoutNode,
} from "../types";
import type { DbDiffChange, DbGemDetail, DbSocketableDetail } from "./types";

const LEVEL_PROP_RE = /^levels\.(\d+)\.([^.]+)$/;
const LEVEL_LINES_RE = /^levels\.(\d+)\.(?:primary|stats(?:\.(.+))?)$/;
const SLOT_LINE_RE = /^slots\.([^.]+)$/;
const SLOT_LEVEL_RE = /^slots\.([^.]+)\.levelReq$/;

export type InlineDiffSegment =
  | { type: "text"; text: string }
  | { type: "num"; before: string; after: string };

// 부호(+/-), 천 단위 쉼표, 소수점, 범위(10-20 / 10~20 / 10–20 / 10 to 20), 뒤따르는 %를 하나의 수치 단위로 인식한다.
const NUM_PART = String.raw`(?:[+-](?=\d))?\d+(?:,\d{3})*(?:\.\d+)?`;
const NUM_TOKEN_RE = new RegExp(
  `(?:^|[^\\d.])(${NUM_PART}(?:(?:\\s*[–~-]\\s*|\\s+to\\s+)${NUM_PART})?(?:\\s*%)?)`,
  "gi",
);

function tokenizeNumbers(text: string): { statics: string[]; nums: string[] } {
  const statics: string[] = [];
  const nums: string[] = [];
  let last = 0;
  NUM_TOKEN_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = NUM_TOKEN_RE.exec(text)) !== null) {
    // 앞의 경계 문자는 본문에 남기고, %는 바로 뒤 수치의 경계로도 사용한다.
    const token = match[1];
    const end = NUM_TOKEN_RE.lastIndex;
    statics.push(text.slice(last, end - token.length));
    nums.push(token);
    last = end;
    if (token.endsWith("%")) NUM_TOKEN_RE.lastIndex -= 1;
  }
  statics.push(text.slice(last));
  return { statics, nums };
}

function normStaticChunk(chunk: string): string {
  return chunk.replace(/\s+/g, " ").replace(/\.$/, "");
}

/**
 * 변경 전·후 문구가 같은 틀이고 수치만 바뀐 경우,
 * 유지되는 텍스트와 바뀐 수치 쌍을 세그먼트로 분리한다.
 * 문구 자체가 바뀌었거나 수치 차이가 없으면 null을 반환해 2줄 비교로 폴백한다.
 */
export function splitInlineNumericDiff(before: string, after: string): InlineDiffSegment[] | null {
  const b = before.trim();
  const a = after.trim();
  if (!b || !a || b === a) return null;

  const tb = tokenizeNumbers(b);
  const ta = tokenizeNumbers(a);
  if (tb.nums.length === 0 || tb.nums.length !== ta.nums.length) return null;

  for (let i = 0; i < ta.statics.length; i += 1) {
    if (normStaticChunk(tb.statics[i]) !== normStaticChunk(ta.statics[i])) {
      return null;
    }
  }

  let anyDiff = false;
  const segments: InlineDiffSegment[] = [];
  const pushText = (chunk: string) => {
    if (!chunk) return;
    const prev = segments[segments.length - 1];
    if (prev && prev.type === "text") prev.text += chunk;
    else segments.push({ type: "text", text: chunk });
  };

  for (let i = 0; i < ta.nums.length; i += 1) {
    pushText(ta.statics[i]);
    const oldVal = tb.nums[i].trim();
    const newVal = ta.nums[i].trim();
    if (oldVal !== newVal) {
      anyDiff = true;
      segments.push({ type: "num", before: oldVal, after: newVal });
    } else {
      pushText(ta.nums[i]);
    }
  }
  pushText(ta.statics[ta.statics.length - 1]);

  return anyDiff ? segments : null;
}

const PROP_META: Record<string, { ko: string; en: string; unit?: "%" | "s" | "spirit" | "uses"; noPct?: boolean }> = {
  "properties.armour": { ko: "방어도", en: "Armour" },
  "properties.evasion": { ko: "회피", en: "Evasion" },
  "properties.energyShield": { ko: "에너지 보호막", en: "Energy Shield" },
  "properties.ward": { ko: "수호", en: "Ward" },
  "properties.blockChance": { ko: "막기 확률", en: "Block Chance", unit: "%" },
  "properties.physicalMin": { ko: "최소 물리 피해", en: "Min Physical Damage" },
  "properties.physicalMax": { ko: "최대 물리 피해", en: "Max Physical Damage" },
  "properties.critChance": { ko: "치명타 확률", en: "Critical Chance", unit: "%" },
  "properties.attackRate": { ko: "공격 속도", en: "Attacks/s" },
  "properties.weaponRange": { ko: "무기 사거리", en: "Weapon Range" },
  "properties.reloadTime": { ko: "재장전 시간", en: "Reload Time", unit: "s" },
  "properties.lifeTotal": { ko: "생명력 회복", en: "Life Recovery" },
  "properties.manaTotal": { ko: "마나 회복", en: "Mana Recovery" },
  "properties.duration": { ko: "지속시간", en: "Duration", unit: "s" },
  "properties.chargesUsed": { ko: "충전 소모", en: "Charges Used", noPct: true },
  "properties.chargesMax": { ko: "최대 충전", en: "Max Charges", noPct: true },
  "requirements.level": { ko: "요구 레벨", en: "Required Level", noPct: true },
  "requirements.str": { ko: "요구 힘", en: "Required Str", noPct: true },
  "requirements.dex": { ko: "요구 민첩", en: "Required Dex", noPct: true },
  "requirements.int": { ko: "요구 지능", en: "Required Int", noPct: true },
  gemSockets: { ko: "젬 소켓", en: "Gem Sockets", noPct: true },
  runeSockets: { ko: "룬 소켓", en: "Rune Sockets", noPct: true },
  cost: { ko: "비용", en: "Cost" },
  reservation: { ko: "점유", en: "Reservation" },
  costMultiplier: { ko: "소모 배율", en: "Cost Multiplier", unit: "%" },
  reservationMultiplier: { ko: "점유 배율", en: "Reservation Multiplier", unit: "%" },
  additionalReservation: { ko: "추가 정신력 점유", en: "Additional Spirit", unit: "spirit" },
  attackDamagePct: { ko: "공격 피해", en: "Attack Damage", unit: "%" },
  attackSpeedPct: { ko: "공격 속도", en: "Attack Speed", unit: "%" },
  damageEffectiveness: { ko: "추가 피해 효율", en: "Damage Effectiveness", unit: "%" },
  critChance: { ko: "치명타 확률", en: "Critical Chance", unit: "%" },
  cooldown: { ko: "재사용 대기시간", en: "Cooldown", unit: "s" },
  castTime: { ko: "시전 시간", en: "Cast Time", unit: "s" },
  attackTime: { ko: "공격 시간", en: "Attack Time", unit: "s" },
  storedUses: { ko: "저장 사용 횟수", en: "Stored Uses", noPct: true },
  reqLevel: { ko: "요구 레벨", en: "Required Level", noPct: true },
  reqStr: { ko: "요구 힘", en: "Required Str", noPct: true },
  reqDex: { ko: "요구 민첩", en: "Required Dex", noPct: true },
  reqInt: { ko: "요구 지능", en: "Required Int", noPct: true },
};

const SLOT_KO: Record<string, string> = {
  weapon: "무기",
  armour: "방어구",
  "body armour": "갑옷",
  helmet: "투구",
  gloves: "장갑",
  boots: "장화",
  shield: "방패",
  focus: "집중구",
  caster: "시전자",
  martial: "근접 무기",
  bow: "활",
  crossbow: "쇠뇌",
  wand: "마법봉",
  staff: "지팡이",
  sceptre: "셉터",
  quiver: "화살통",
  ring: "반지",
  amulet: "목걸이",
  belt: "허리띠",
};

function normMod(line: string): string {
  return cleanPoBModTags(line)
    .replace(/\s*\((?:crafted|fractured|enchant|implicit|scourge|desecrated)\)$/i, "")
    .replace(/−/g, "-")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
}

function changeKindOf(change: DbDiffChange): TooltipDiffKind {
  if (change.kind === "removed") return "removed";
  if (change.kind === "added") return "added";
  if (change.direction === "buff") return "upgraded";
  if (change.direction === "nerf") return "downgraded";
  return "changed";
}

function formatSigned(val: number): string {
  const rounded = Math.abs(val) >= 100 ? Math.round(val) : Number(val.toFixed(2));
  return `${rounded > 0 ? "+" : ""}${rounded}`;
}

function formatUnitValue(val: string | number | null | undefined, unit?: "%" | "s" | "spirit" | "uses", isKo = true): string {
  if (val == null) return "";
  if (typeof val === "string") return val;
  if (unit === "%") return `${val}%`;
  if (unit === "s") return `${val}${isKo ? "초" : "s"}`;
  if (unit === "spirit") return `${val}${isKo ? " 정신력" : " Spirit"}`;
  if (unit === "uses") return `${val}${isKo ? "회" : " uses"}`;
  return String(val);
}

function formatDeltaTag(change: DbDiffChange, unit?: "%" | "s" | "spirit" | "uses", noPct = false, isKo = true): string | undefined {
  if (change.kind === "added") return isKo ? "신규" : "NEW";
  if (change.kind === "removed") return isKo ? "제거" : "REMOVED";
  if (change.ko?.hideRawDelta) {
    return change.direction === "buff" ? (isKo ? "상향" : "BUFF")
      : change.direction === "nerf" ? (isKo ? "하향" : "NERF")
      : (isKo ? "조정" : "CHANGED");
  }
  if (change.numericDelta != null && Number.isFinite(change.numericDelta) && change.numericDelta !== 0) {
    const suffix = unit === "%" ? "%p" : unit === "s" ? (isKo ? "초" : "s") : "";
    const abs = formatSigned(change.numericDelta) + suffix;
    if (!noPct && change.numericPct != null && Number.isFinite(change.numericPct) && Math.abs(change.numericPct) >= 0.5) {
      return `${abs} (${formatSigned(change.numericPct)}%)`;
    }
    return abs;
  }
  return change.direction === "buff" ? (isKo ? "상향" : "BUFF")
    : change.direction === "nerf" ? (isKo ? "하향" : "NERF")
    : (isKo ? "조정" : "CHANGED");
}

function toModChangeBadge(change: DbDiffChange): ModChange["badge"] {
  if (change.kind === "added") return "new";
  if (change.numericDelta != null && Number.isFinite(change.numericDelta) && change.numericDelta !== 0) {
    return { delta: formatSigned(change.numericDelta), total: false };
  }
  return "changed";
}

function buildPropertyDiff(change: DbDiffChange, isKo: boolean): TooltipPropertyDiff | null {
  const meta = PROP_META[change.field];
  if (meta) {
    return {
      field: change.field,
      labelKo: meta.ko,
      labelEn: meta.en,
      before: change.kind !== "added" ? formatUnitValue(change.before, meta.unit, isKo) : null,
      after: change.kind !== "removed" ? formatUnitValue(change.after, meta.unit, isKo) : null,
      delta: formatDeltaTag(change, meta.unit, meta.noPct, isKo),
      direction: change.direction,
    };
  }
  const slotLvl = SLOT_LEVEL_RE.exec(change.field);
  if (slotLvl) {
    const slotKey = slotLvl[1].toLowerCase();
    const slotKo = SLOT_KO[slotKey] ?? slotLvl[1];
    return {
      field: change.field,
      labelKo: `[${slotKo}] 요구 레벨`,
      labelEn: `[${slotLvl[1]}] Req. Level`,
      before: change.before != null ? String(change.before) : null,
      after: change.after != null ? String(change.after) : null,
      delta: formatDeltaTag(change, undefined, true, isKo),
      direction: change.direction,
    };
  }
  return null;
}

/**
 * 장비(유니크·베이스·PoE1 주얼) 툴팁에 빗금 제거·상향·하향·추가 인라인 디프를 합성한다.
 */
export function buildItemPatchTooltip(
  baseItem: ItemSummary,
  changes: DbDiffChange[],
  isKo: boolean,
): { item: ItemSummary; modDiff: ItemModDiff; propertyDiffs: TooltipPropertyDiff[] } {
  const split = tooltipModLines(baseItem);
  const nextSections: Record<keyof ItemModDiff, string[]> = {
    enchantModifiers: [...split.enchantModifiers],
    implicits: [...split.implicits],
    explicits: [...split.explicits],
    runeModifiers: [...split.runeModifiers],
  };
  const modDiff: ItemModDiff = {
    enchantModifiers: [],
    implicits: [],
    explicits: [],
    runeModifiers: [],
  };
  const propertyDiffs: TooltipPropertyDiff[] = [];

  type ModSection = "enchantModifiers" | "implicits" | "explicits";
  const sectionChanges: Record<ModSection, DbDiffChange[]> = {
    enchantModifiers: [],
    implicits: [],
    explicits: [],
  };

  for (const ch of changes) {
    if (ch.field === "enchantModifiers" || ch.field === "implicits" || ch.field === "explicits") {
      sectionChanges[ch.field].push(ch);
    } else {
      const prop = buildPropertyDiff(ch, isKo);
      if (prop) propertyDiffs.push(prop);
    }
  }

  for (const section of ["enchantModifiers", "implicits", "explicits"] as const) {
    const list = sectionChanges[section];
    if (!list.length) continue;

    const currentLines = nextSections[section];
    const usedCurrent = new Set<number>();
    const mergedLines: string[] = [];
    const mergedDiffs: (ModChange | undefined)[] = [];

    // 1. 현재 아이템의 각 줄을 순회하며 일치하는 변경(modified/added)을 제자리에 배치한다.
    const consumedChanges = new Set<number>();
    currentLines.forEach((line, lineIdx) => {
      const key = normMod(line);
      const matchIdx = list.findIndex((ch, ci) => {
        if (consumedChanges.has(ci)) return false;
        const target = typeof ch.after === "string" ? ch.after : "";
        return target !== "" && normMod(target) === key;
      });
      if (matchIdx !== -1) {
        const ch = list[matchIdx];
        consumedChanges.add(matchIdx);
        usedCurrent.add(lineIdx);
        const beforeText =
          ch.kind === "modified" && typeof ch.before === "string" && ch.before.trim()
            ? ch.before
            : undefined;
        mergedLines.push(line);
        mergedDiffs.push({
          kind: changeKindOf(ch),
          badge: toModChangeBadge(ch),
          beforeText,
        });
      } else {
        mergedLines.push(line);
        mergedDiffs.push(undefined);
      }
    });

    // 2. 현재 아이템에 없는 제거/이전 패치 변경분도 툴팁 하단에 빗금·색상 표시로 추가한다.
    list.forEach((ch, ci) => {
      if (consumedChanges.has(ci)) return;
      if (ch.kind === "removed" && typeof ch.before === "string" && ch.before.trim()) {
        mergedLines.push(ch.before);
        mergedDiffs.push({ kind: "removed" });
      } else if (ch.kind === "modified") {
        const beforeStr = typeof ch.before === "string" && ch.before.trim() ? ch.before : undefined;
        const afterStr = typeof ch.after === "string" && ch.after.trim() ? ch.after : undefined;
        if (afterStr) {
          mergedLines.push(afterStr);
          mergedDiffs.push({
            kind: changeKindOf(ch),
            badge: toModChangeBadge(ch),
            beforeText: beforeStr,
          });
        } else if (beforeStr) {
          mergedLines.push(beforeStr);
          mergedDiffs.push({ kind: "removed" });
        }
      } else if (ch.kind === "added" && typeof ch.after === "string" && ch.after.trim()) {
        mergedLines.push(ch.after);
        mergedDiffs.push({ kind: "added", badge: "new" });
      }
    });

    nextSections[section] = mergedLines;
    modDiff[section] = mergedDiffs;
  }

  return {
    item: {
      ...baseItem,
      enchantModifiers: nextSections.enchantModifiers,
      implicits: nextSections.implicits,
      explicits: nextSections.explicits,
      runeModifiers: nextSections.runeModifiers,
    },
    modDiff,
    propertyDiffs,
  };
}

/**
 * 스킬·보조 젬 툴팁에 빗금 제거·상향·하향·추가 인라인 디프를 합성한다.
 */
export function buildGemPatchTooltip(
  detail: DbGemDetail,
  changes: DbDiffChange[],
  isKo: boolean,
): { tooltip: GemTooltipData; propertyDiffs: TooltipPropertyDiff[]; patchStatLines: GemTooltipStatLine[] } {
  const defaultLvl = detail.defaultLevel;
  const preferredLevel = detail.levelTooltips[String(defaultLvl)] ? defaultLvl : (detail.availableLevels[detail.availableLevels.length - 1] ?? defaultLvl);
  const rawTooltip = detail.levelTooltips[String(preferredLevel)] ?? detail.tooltip;
  const tooltip: GemTooltipData = {
    ...rawTooltip,
    statSets: (rawTooltip.statSets ?? []).map((s) => ({
      ...s,
      stats: (s.stats ?? []).map((st) => ({ ...st })),
    })),
    qualityStats: (rawTooltip.qualityStats ?? []).map((q) => ({ ...q })),
    altQualityStats: rawTooltip.altQualityStats ? rawTooltip.altQualityStats.map((q) => ({ ...q })) : undefined,
  };

  const propertyDiffs: TooltipPropertyDiff[] = [];
  const seenPropKeys = new Set<string>();
  const patchStatLines: GemTooltipStatLine[] = [];

  // 현재 표시 레벨(보통 20 또는 1)에 해당하는 레벨별 변경을 우선 선택한다.
  const levelProps = changes.filter((ch) => LEVEL_PROP_RE.test(ch.field));
  const pickLevelChanges = (propName: string): DbDiffChange | undefined => {
    const exact = levelProps.find((ch) => ch.field === `levels.${preferredLevel}.${propName}`);
    if (exact) return exact;
    const lv20 = levelProps.find((ch) => ch.field === `levels.20.${propName}`);
    if (lv20) return lv20;
    return levelProps.find((ch) => LEVEL_PROP_RE.exec(ch.field)?.[2] === propName);
  };

  for (const ch of levelProps) {
    const m = LEVEL_PROP_RE.exec(ch.field);
    if (!m) continue;
    const propName = m[2];
    if (seenPropKeys.has(propName)) continue;
    seenPropKeys.add(propName);
    const chosen = pickLevelChanges(propName);
    if (!chosen) continue;
    const lvlNum = LEVEL_PROP_RE.exec(chosen.field)?.[1];
    const meta = PROP_META[propName];
    if (!meta) continue;
    const lvlSuffix = lvlNum && Number(lvlNum) !== preferredLevel ? ` (Lv.${lvlNum})` : "";
    propertyDiffs.push({
      field: chosen.field,
      labelKo: meta.ko + lvlSuffix,
      labelEn: meta.en + lvlSuffix,
      before: chosen.kind !== "added" ? formatUnitValue(chosen.before, meta.unit, isKo) : null,
      after: chosen.kind !== "removed" ? formatUnitValue(chosen.after, meta.unit, isKo) : null,
      delta: formatDeltaTag(chosen, meta.unit, meta.noPct, isKo),
      direction: chosen.direction,
    });
  }

  const applyLineChanges = (target: GemTooltipStatLine[], list: DbDiffChange[], isAlt = false) => {
    if (!list.length) return;
    const consumed = new Set<number>();
    const next: GemTooltipStatLine[] = [];
    for (const st of target) {
      const key = normMod(st.text);
      const idx = list.findIndex((ch, ci) => {
        if (consumed.has(ci)) return false;
        const afterStr = typeof ch.after === "string" ? ch.after : "";
        return afterStr !== "" && normMod(afterStr) === key;
      });
      if (idx !== -1) {
        const ch = list[idx];
        consumed.add(idx);
        const beforeText =
          ch.kind === "modified" && typeof ch.before === "string" && ch.before.trim()
            ? ch.before
            : undefined;
        next.push({
          ...st,
          beforeText,
          diffKind: changeKindOf(ch),
          diffBadge: formatDeltaTag(ch, undefined, false, isKo),
        });
      } else {
        next.push(st);
      }
    }
    list.forEach((ch, ci) => {
      if (consumed.has(ci)) return;
      if (ch.kind === "removed" && typeof ch.before === "string" && ch.before.trim()) {
        next.push({ text: ch.before, altQuality: isAlt, diffKind: "removed" });
      } else if (ch.kind === "modified") {
        const beforeStr = typeof ch.before === "string" && ch.before.trim() ? ch.before : undefined;
        const afterStr = typeof ch.after === "string" && ch.after.trim() ? ch.after : undefined;
        if (afterStr) {
          next.push({
            text: afterStr,
            beforeText: beforeStr,
            altQuality: isAlt,
            diffKind: changeKindOf(ch),
            diffBadge: formatDeltaTag(ch, undefined, false, isKo),
          });
        } else if (beforeStr) {
          next.push({ text: beforeStr, altQuality: isAlt, diffKind: "removed" });
        }
      } else if (ch.kind === "added" && typeof ch.after === "string" && ch.after.trim()) {
        next.push({ text: ch.after, altQuality: isAlt, diffKind: "added", diffBadge: isKo ? "신규" : "NEW" });
      }
    });
    target.splice(0, target.length, ...next);
  };

  // 스냅샷 기반 줄 변경 (quality / altQuality / levels.<L>.stats.*)
  const qualityChanges = changes.filter((ch) => ch.field === "quality" || ch.field === "qualityStats");
  const altQualityLineChanges = changes.filter((ch) => ch.field === "altQuality" || ch.field === "altQualityStats");
  if (tooltip.qualityStats) applyLineChanges(tooltip.qualityStats, qualityChanges, false);
  if (altQualityLineChanges.length) {
    tooltip.altQualityStats = tooltip.altQualityStats ?? [];
    applyLineChanges(tooltip.altQualityStats, altQualityLineChanges, true);
  }

  const statLineChanges = changes.filter((ch) => {
    const m = LEVEL_LINES_RE.exec(ch.field);
    return m && Number(m[1]) === preferredLevel;
  });
  if (statLineChanges.length && tooltip.statSets && tooltip.statSets.length > 0) {
    // 첫 번째 statSet(또는 라벨 매칭 세트)에 빗금/색상 디프를 인라인 삽입한다.
    const bySet = new Map<number, DbDiffChange[]>();
    for (const ch of statLineChanges) {
      const rawLabel = LEVEL_LINES_RE.exec(ch.field)?.[2]?.replace(/#\d+$/, "").toLowerCase();
      let setIdx = 0;
      if (rawLabel) {
        const found = tooltip.statSets.findIndex((s) => (s.label ?? "").toLowerCase() === rawLabel);
        if (found >= 0) setIdx = found;
      }
      const bucket = bySet.get(setIdx) ?? [];
      bucket.push(ch);
      bySet.set(setIdx, bucket);
    }
    for (const [idx, bucket] of bySet) {
      applyLineChanges(tooltip.statSets[idx].stats, bucket, false);
    }
  }

  // 클라이언트 GGPK 1.0 실측 변경 (native.*.stat.*, levels.<L>.stat.*, altQuality.<statId>)
  const clientStatChanges = changes.filter(
    (ch) =>
      ch.field.startsWith("native.") ||
      ch.field.startsWith("altQuality.") ||
      /^levels\.\d+\.stat\./.test(ch.field),
  );
  // 동일 statId가 여러 레벨에 걸쳐 있으면 표시 레벨(preferredLevel → Lv.20 → 첫 항목) 우선 1건만 추려 툴팁을 간결하게 유지한다.
  const clientByKey = new Map<string, DbDiffChange>();
  for (const ch of clientStatChanges) {
    const dedupeKey = ch.field.replace(/^levels\.\d+\./, "levels.");
    const existing = clientByKey.get(dedupeKey);
    if (!existing) {
      clientByKey.set(dedupeKey, ch);
    } else if (ch.field.startsWith(`levels.${preferredLevel}.`)) {
      clientByKey.set(dedupeKey, ch);
    } else if (!existing.field.startsWith(`levels.${preferredLevel}.`) && ch.field.startsWith("levels.20.")) {
      clientByKey.set(dedupeKey, ch);
    }
  }
  const clientAltQualityLines: GemTooltipStatLine[] = [];
  for (const ch of clientByKey.values()) {
    const isAltClient = ch.field.startsWith("altQuality.");

    if (isAltClient && isKo && (ch.ko?.before || ch.ko?.after)) {
      // 젬링 추가 퀄리티 변경은 여러 줄이 있어도 모두 누적해 한 줄 인라인 수치 빗금으로 표시한다.
      const cleanField = ch.ko.field?.replace(/^젬링 추가 퀄리티\s*\([^)]*\)\s*·\s*/, "");
      const beforeSentence = ch.ko.before
        ? (cleanField && !ch.ko.before.includes(" ") ? `${cleanField}: ${ch.ko.before}` : ch.ko.before)
        : undefined;
      const afterSentence = ch.ko.after
        ? (cleanField && !ch.ko.after.includes(" ") ? `${cleanField}: ${ch.ko.after}` : ch.ko.after)
        : undefined;
      if (afterSentence) {
        clientAltQualityLines.push({
          text: afterSentence,
          pretranslatedKo: afterSentence,
          beforeText: beforeSentence,
          beforePretranslatedKo: beforeSentence,
          altQuality: true,
          diffKind: changeKindOf(ch),
          diffBadge: formatDeltaTag(ch, undefined, false, isKo),
        });
      } else if (beforeSentence) {
        clientAltQualityLines.push({
          text: beforeSentence,
          pretranslatedKo: beforeSentence,
          altQuality: true,
          diffKind: "removed",
        });
      }
      continue;
    }

    if (isKo && (ch.ko?.before || ch.ko?.after)) {
      const labelPrefix = ch.ko.field && ch.ko.field !== "효과 수치" ? `${ch.ko.field}: ` : "";
      const beforeLine = ch.ko.before ? labelPrefix + ch.ko.before : undefined;
      const afterLine = ch.ko.after ? labelPrefix + ch.ko.after : undefined;
      if (afterLine) {
        patchStatLines.push({
          text: afterLine,
          pretranslatedKo: afterLine,
          beforeText: beforeLine,
          beforePretranslatedKo: beforeLine,
          diffKind: changeKindOf(ch),
          diffBadge: formatDeltaTag(ch, undefined, false, isKo),
        });
      } else if (beforeLine) {
        patchStatLines.push({
          text: beforeLine,
          pretranslatedKo: beforeLine,
          diffKind: "removed",
        });
      }
    } else if (typeof ch.before === "number" || typeof ch.after === "number") {
      const statLabel = ch.field.split(".").pop()?.replaceAll("_", " ") ?? ch.field;
      propertyDiffs.push({
        field: ch.field,
        labelKo: ch.ko?.field ?? statLabel,
        labelEn: statLabel,
        before: ch.before != null ? String(ch.before) : null,
        after: ch.after != null ? String(ch.after) : null,
        delta: formatDeltaTag(ch, undefined, false, isKo),
        direction: ch.direction,
      });
    }
  }
  if (clientAltQualityLines.length > 0) {
    tooltip.altQualityStats = clientAltQualityLines;
  }

  return { tooltip, propertyDiffs, patchStatLines };
}

export interface DiffTextLine {
  text: string;
  beforeText?: string;
  diffKind?: TooltipDiffKind;
  diffBadge?: string;
}

/**
 * PoE 2 룬·영혼 핵 툴팁에 변경된 슬롯의 빗금 제거·상향·하향·추가 인라인 디프를 합성한다.
 */
export function buildRunePatchTooltip(
  detail: DbSocketableDetail,
  changes: DbDiffChange[],
  isKo: boolean,
): { slot: string; meta: SlotRuneEntry | undefined; lineDiffs: DiffTextLine[]; propertyDiffs: TooltipPropertyDiff[] } {
  const slots = detail.slotOrder?.length ? detail.slotOrder : Object.keys(detail.runeBySlot ?? {});
  const propertyDiffs: TooltipPropertyDiff[] = [];
  let targetSlot = slots[0] ?? "";
  for (const ch of changes) {
    const m = SLOT_LINE_RE.exec(ch.field) ?? SLOT_LEVEL_RE.exec(ch.field);
    if (m) {
      const matched = slots.find((s) => s.toLowerCase() === m[1].toLowerCase());
      if (matched) {
        targetSlot = matched;
        break;
      }
    }
  }
  for (const ch of changes) {
    const prop = buildPropertyDiff(ch, isKo);
    if (prop) propertyDiffs.push(prop);
  }
  const meta = detail.runeBySlot?.[targetSlot];
  const slotChanges = changes.filter((ch) => {
    const m = SLOT_LINE_RE.exec(ch.field);
    return m && m[1].toLowerCase() === targetSlot.toLowerCase();
  });

  const lineDiffs: DiffTextLine[] = [];
  const consumed = new Set<number>();
  for (const raw of meta?.lines ?? []) {
    const key = normMod(raw);
    const idx = slotChanges.findIndex((ch, ci) => {
      if (consumed.has(ci)) return false;
      const after = typeof ch.after === "string" ? ch.after : "";
      return after !== "" && normMod(after) === key;
    });
    if (idx !== -1) {
      const ch = slotChanges[idx];
      consumed.add(idx);
      const beforeText =
        ch.kind === "modified" && typeof ch.before === "string" && ch.before.trim()
          ? ch.before
          : undefined;
      lineDiffs.push({
        text: raw,
        beforeText,
        diffKind: changeKindOf(ch),
        diffBadge: formatDeltaTag(ch, undefined, false, isKo),
      });
    } else {
      lineDiffs.push({ text: raw });
    }
  }
  slotChanges.forEach((ch, ci) => {
    if (consumed.has(ci)) return;
    if (ch.kind === "removed" && typeof ch.before === "string" && ch.before.trim()) {
      lineDiffs.push({ text: ch.before, diffKind: "removed" });
    } else if (ch.kind === "modified") {
      const beforeStr = typeof ch.before === "string" && ch.before.trim() ? ch.before : undefined;
      const afterStr = typeof ch.after === "string" && ch.after.trim() ? ch.after : undefined;
      if (afterStr) {
        lineDiffs.push({
          text: afterStr,
          beforeText: beforeStr,
          diffKind: changeKindOf(ch),
          diffBadge: formatDeltaTag(ch, undefined, false, isKo),
        });
      } else if (beforeStr) {
        lineDiffs.push({ text: beforeStr, diffKind: "removed" });
      }
    } else if (ch.kind === "added" && typeof ch.after === "string" && ch.after.trim()) {
      lineDiffs.push({ text: ch.after, diffKind: "added", diffBadge: isKo ? "신규" : "NEW" });
    }
  });
  return { slot: targetSlot, meta, lineDiffs, propertyDiffs };
}

/**
 * 패시브 노드 툴팁에 변경된 스탯의 빗금 제거·상향·하향·추가 인라인 디프를 합성한다.
 */
export function buildPassivePatchLines(
  node: TreeLayoutNode,
  changes: DbDiffChange[],
  isKo: boolean,
): DiffTextLine[] {
  const statChanges = changes.filter((ch) => ch.field === "stats");
  if (!statChanges.length) return (node.stats ?? []).map((text) => ({ text }));
  const consumed = new Set<number>();
  const out: DiffTextLine[] = [];
  for (const raw of node.stats ?? []) {
    const key = normMod(raw);
    const idx = statChanges.findIndex((ch, ci) => {
      if (consumed.has(ci)) return false;
      const after = typeof ch.after === "string" ? ch.after : "";
      return after !== "" && normMod(after) === key;
    });
    if (idx !== -1) {
      const ch = statChanges[idx];
      consumed.add(idx);
      const beforeText =
        ch.kind === "modified" && typeof ch.before === "string" && ch.before.trim()
          ? ch.before
          : undefined;
      out.push({
        text: raw,
        beforeText,
        diffKind: changeKindOf(ch),
        diffBadge: formatDeltaTag(ch, undefined, false, isKo),
      });
    } else {
      out.push({ text: raw });
    }
  }
  statChanges.forEach((ch, ci) => {
    if (consumed.has(ci)) return;
    if (ch.kind === "removed" && typeof ch.before === "string" && ch.before.trim()) {
      out.push({ text: ch.before, diffKind: "removed" });
    } else if (ch.kind === "modified") {
      const beforeStr = typeof ch.before === "string" && ch.before.trim() ? ch.before : undefined;
      const afterStr = typeof ch.after === "string" && ch.after.trim() ? ch.after : undefined;
      if (afterStr) {
        out.push({
          text: afterStr,
          beforeText: beforeStr,
          diffKind: changeKindOf(ch),
          diffBadge: formatDeltaTag(ch, undefined, false, isKo),
        });
      } else if (beforeStr) {
        out.push({ text: beforeStr, diffKind: "removed" });
      }
    } else if (ch.kind === "added" && typeof ch.after === "string" && ch.after.trim()) {
      out.push({ text: ch.after, diffKind: "added", diffBadge: isKo ? "신규" : "NEW" });
    }
  });
  return out;
}
