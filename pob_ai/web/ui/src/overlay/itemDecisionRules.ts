// 희귀도 × 역할(완성품 vs 제작용 베이스) 2축 분리 판정 및
// PoE 2 인게임 내장 마켓(Shift+Alt+클릭) 잠금/완화 비교 조건 가이드 엔진.

import type { ParsedClipboardItem, ParsedModLine } from "./itemClipboardParser";
import {
  evaluateCoreModRelativeStrength,
  type OverlayAffixIndex,
  type RelativeTierBracket,
} from "./overlayAffixIndex.ts";

export type ItemRoleAxis =
  | "unique_reference"
  | "exchange_currency"
  | "crafting_base"
  | "finished_rare"
  | "uncertain";

export type ResistElement = "fire" | "cold" | "lightning" | "chaos";

export interface MarketFilterRule {
  id: string;
  labelKo: string;
  labelEn: string;
  valueText: string;
  reasonKo: string;
  reasonEn: string;
  priority: "critical" | "high";
}

export interface RelaxSuggestion {
  labelKo: string;
  labelEn: string;
  reasonKo: string;
  reasonEn: string;
}

export interface RollPerfectionSummary {
  /** 가변 옵션(min-max 구간이 있는 옵션)의 평균 롤 완성도 0~100 (없으면 null) */
  overallPct: number | null;
  /** 100% 만땅(MAX)을 찍은 가변 옵션 개수 */
  perfectCount: number;
  /** 구간(min-max)이 확인된 가변 옵션 개수 */
  variableCount: number;
  labelKo: string | null;
  labelEn: string | null;
}

export type ModValueTier = "core" | "useful" | "secondary" | "low";

export interface ModNumericSpec {
  /** 현재 옵션의 실제 대표 수치 (부호 보존: 음수 -4는 -4 유지) */
  value: number;
  /** 슬라이더 최솟값 / 최댓값 */
  min: number;
  max: number;
  step: number;
  decimals: number;
  unitSuffix: "%" | "";
  /** true = Ctrl+Alt+C의 실제 (min-max) 가변 구간, false = 일반 복사(Ctrl+C) 50~100% 완화 범위 */
  hasExactRange: boolean;
}

export interface ModValuationRow {
  id: string;
  mod: ParsedModLine;
  /** 고급 복사에서 동일 `{ ... }` 접사 헤더에 속한 줄들을 하나로 묶는 식별자 */
  headerId: string | null;
  signalKey: string | null;
  tagKo: string | null;
  tagEn: string | null;
  valueTier: ModValueTier;
  /** 부위 기준 DB 어픽스 상대 강도 구간 (확정 불가·하이브리드·고유·일반 모호 시 null) */
  relativeBracket: RelativeTierBracket | null;
  /** 거래소 필터 기본 체크 여부 */
  defaultChecked: boolean;
  /** 조절 가능한 가변 수치 스펙 (고정·불변 옵션이나 복합 모호 수치는 null -> 체크박스만 제공) */
  numericSpec: ModNumericSpec | null;
  /** 검색 최소값 산출에 쓸 대표 수치 (하위 호환) */
  primaryValue: number | null;
  isRangeMod: boolean;
  unitSuffix: "%" | "";
}

export type MarketVerdictGrade = "high" | "check" | "budget" | "vendor" | "reference";

export interface MarketVerdict {
  grade: MarketVerdictGrade;
  badgeKo: string;
  badgeEn: string;
  headlineKo: string;
  headlineEn: string;
  ilvlNoteKo: string | null;
  ilvlNoteEn: string | null;
}

export interface InitialTradeFilterPlan {
  /** 초기 베이스 고정 여부 (모든 장비 기본 true; 화폐·젬은 false) */
  lockBase: boolean;
  /** 초기 iLvl 잠금 여부 (명확한 제작 베이스에만 true; 완성품·고유는 false) */
  lockIlvl: boolean;
  /** 초기 최소 수치 완화 비율 (고유 100%, 희귀·마법 90%) */
  filterRatio: 100 | 90 | 80;
  /** 초기 체크할 상단 장비 스탯 키 목록 (무기 DPS 자동 체크 없음) */
  checkedPropKeys: string[];
  /** 초기 체크할 모드 행 ID 목록 */
  checkedModIds: string[];
}

export interface ItemDecisionReport {
  role: ItemRoleAxis;
  roleLabelKo: string;
  roleLabelEn: string;
  summaryKo: string;
  summaryEn: string;
  lockedFilters: MarketFilterRule[];
  relaxSuggestion: RelaxSuggestion | null;
  inGameStepsKo: string[];
  inGameStepsEn: string[];
  uncertaintyNotesKo: string[];
  uncertaintyNotesEn: string[];
  highlights: Array<{
    mod: ParsedModLine;
    tagKo: string;
    tagEn: string;
    key: string;
    isHighValue: boolean;
  }>;
  /** 가변 수치 롤 완성도 요약 (Ctrl+Alt+C 기준) */
  rollSummary: RollPerfectionSummary;
  /** 고정(Implicit) 옵션 가치·필터 행 */
  implicitRows: ModValuationRow[];
  /** 명시(Explicit/Unique) 옵션 가치·필터 행 */
  modRows: ModValuationRow[];
  /** 한눈에 보는 시세/처분 판정 요약 */
  marketVerdict: MarketVerdict;
  /** 가치 판정과 분리된 초기 거래소 검색 필터 자동 추천 계획 */
  initialFilterPlan: InitialTradeFilterPlan;
}

interface ModSignal {
  key: string;
  tagKo: string;
  tagEn: string;
  re: RegExp;
  highValueThreshold?: number;
  element?: ResistElement;
}

const MOD_SIGNALS: ModSignal[] = [
  {
    key: "skill_level",
    tagKo: "스킬 레벨",
    tagEn: "Skill Level",
    re: /(?:to Level of all .+ Skills|모든 .+ 스킬(?:의)? 레벨 \+\d+|스킬 젬 레벨 \+\d+)/i,
    highValueThreshold: 3,
  },
  {
    key: "move_speed",
    tagKo: "이동 속도",
    tagEn: "Movement Speed",
    re: /(?:\d+% increased Movement Speed|이동 속도 \d+% 증가)/i,
    highValueThreshold: 25,
  },
  {
    key: "spirit",
    tagKo: "정신력",
    tagEn: "Spirit",
    re: /(?:\+\d+ to Spirit|정신력 \+\d+)/i,
    highValueThreshold: 40,
  },
  {
    key: "life",
    tagKo: "최대 생명력",
    tagEn: "Max Life",
    re: /(?:\+\d+ to maximum Life|(?:최대 생명력|생명력 최대치) \+\d+)/i,
    highValueThreshold: 80,
  },
  {
    key: "es",
    tagKo: "에너지 보호막",
    tagEn: "Energy Shield",
    re: /(?:\+\d+ to maximum Energy Shield|\d+% increased Energy Shield|(?:최대 에너지 보호막|에너지 보호막 최대치) \+\d+|에너지 보호막 \d+% 증가)/i,
    highValueThreshold: 70,
  },
  {
    key: "crit_chance",
    tagKo: "치명타 확률",
    tagEn: "Crit Chance",
    re: /(?:\d+(?:\.\d+)?% increased Critical (?:Hit|Strike) Chance|치명타(?: 명중)? 확률 \d+(?:\.\d+)?% 증가)/i,
    highValueThreshold: 30,
  },
  {
    key: "crit_multi",
    tagKo: "치명타 피해",
    tagEn: "Crit Damage",
    re: /(?:\+?\d+(?:\.\d+)?% (?:to|increased) Critical (?:Strike Multiplier|Damage Bonus)|치명타 피해 (?:보너스|배율) \+?\d+(?:\.\d+)?%)/i,
    highValueThreshold: 25,
  },
  {
    key: "cast_attack_speed",
    tagKo: "공격/시전 속도",
    tagEn: "Attack/Cast Speed",
    re: /(?:\d+(?:\.\d+)?% increased (?:Attack|Cast) Speed|(?:공격|시전) 속도 \d+(?:\.\d+)?% 증가)/i,
    highValueThreshold: 14,
  },
  {
    key: "flat_damage",
    tagKo: "추가 플랫 피해",
    tagEn: "Added Flat Damage",
    re: /(?:Adds \d+ to \d+ (?:Physical|Fire|Cold|Lightning|Chaos) Damage|(?:물리|화염|냉기|번개|카오스) 피해 \d+~\d+ 추가)/i,
    highValueThreshold: 30,
  },
  {
    key: "all_attributes",
    tagKo: "모든 능력치",
    tagEn: "All Attributes",
    re: /(?:\+\d+ to all Attributes|모든 능력치 \+\d+)/i,
    highValueThreshold: 20,
  },
  {
    key: "dual_attributes",
    tagKo: "복합 능력치",
    tagEn: "Dual Attributes",
    re: /(?:\+\d+ to (?:Strength|Dexterity|Intelligence) and (?:Strength|Dexterity|Intelligence)|(?:힘|민첩|지능) 및 (?:힘|민첩|지능) \+\d+)/i,
    highValueThreshold: 20,
  },
  {
    key: "armour_evasion_pct",
    tagKo: "방어도·회피 %",
    tagEn: "Armour & Evasion %",
    re: /(?:\d+% increased Armour and Evasion|방어도 및 회피 \d+% 증가)/i,
    highValueThreshold: 120,
  },
  {
    key: "extra_proj",
    tagKo: "추가 투사체",
    tagEn: "Extra Projectile",
    re: /(?:additional (?:Arrow|Projectile)|추가 (?:화살|투사체)|투사체 \+\d+)/i,
    highValueThreshold: 1,
  },
  {
    key: "gain_as_extra",
    tagKo: "추가 원소/카오스 피해 획득",
    tagEn: "Gain as Extra Damage",
    re: /(?:Gain \d+% of Damage as Extra (?:Fire|Cold|Lightning|Chaos|Physical) Damage|피해의 \d+%를 추가 (?:화염|냉기|번개|카오스|물리) 피해로 획득)/i,
    highValueThreshold: 20,
  },
  {
    key: "bow_crossbow_ele_pct",
    tagKo: "공격 원소 피해 %",
    tagEn: "% Ele Damage w/ Attacks",
    re: /(?:\d+% increased Elemental Damage with Attacks|공격 스킬의 원소 피해 \d+% 증가)/i,
    highValueThreshold: 50,
  },
  {
    key: "phys_pct",
    tagKo: "물리 피해 %",
    tagEn: "% Phys Damage",
    re: /(?:\d+% increased Physical Damage|물리 피해 \d+% 증가)/i,
    highValueThreshold: 100,
  },
  {
    key: "spell_ele_pct",
    tagKo: "주문/원소 피해 %",
    tagEn: "Spell/Ele Damage",
    re: /(?:\d+% increased (?:Spell|Lightning|Fire|Cold|Elemental|Chaos|Attack) Damage|(?:주문|번개|화염|냉기|원소|카오스|공격) 피해 \d+% 증가)/i,
    highValueThreshold: 60,
  },
  {
    key: "item_rarity",
    tagKo: "아이템 희귀도",
    tagEn: "Item Rarity",
    re: /(?:\d+% increased Rarity of Items found|발견하는 아이템 희귀도 \d+% 증가)/i,
    highValueThreshold: 20,
  },
  {
    key: "all_res",
    tagKo: "모든 원소 저항",
    tagEn: "All Ele Res",
    re: /(?:\+\d+% to all Elemental Resistances|모든 원소 저항 \+\d+%)/i,
    highValueThreshold: 12,
  },
  {
    key: "fire_res",
    tagKo: "화염 저항",
    tagEn: "Fire Res",
    re: /(?:\+\d+% to Fire Resistance|화염 저항 \+\d+%)/i,
    highValueThreshold: 30,
    element: "fire",
  },
  {
    key: "cold_res",
    tagKo: "냉기 저항",
    tagEn: "Cold Res",
    re: /(?:\+\d+% to Cold Resistance|냉기 저항 \+\d+%)/i,
    highValueThreshold: 30,
    element: "cold",
  },
  {
    key: "lightning_res",
    tagKo: "번개 저항",
    tagEn: "Lightning Res",
    re: /(?:\+\d+% to Lightning Resistance|번개 저항 \+\d+%)/i,
    highValueThreshold: 30,
    element: "lightning",
  },
  {
    key: "chaos_res",
    tagKo: "카오스 저항",
    tagEn: "Chaos Res",
    re: /(?:\+\d+% to Chaos Resistance|카오스 저항 \+\d+%)/i,
    highValueThreshold: 18,
    element: "chaos",
  },
];

function countLinesPerHeader(mods: readonly ParsedModLine[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const mod of mods) {
    if (!mod.headerId) continue;
    counts.set(mod.headerId, (counts.get(mod.headerId) ?? 0) + 1);
  }
  return counts;
}

function detectHighlights(
  mods: ParsedModLine[],
  parsed: ParsedClipboardItem,
  affixIndex?: OverlayAffixIndex | null,
): Array<
  ItemDecisionReport["highlights"][number] & {
    relativeBracket: RelativeTierBracket | null;
  }
> {
  const headerCounts = countLinesPerHeader(mods);
  const out: Array<
    ItemDecisionReport["highlights"][number] & {
      relativeBracket: RelativeTierBracket | null;
    }
  > = [];
  for (const mod of mods) {
    const isMultiLineAffix = Boolean(mod.headerId && (headerCounts.get(mod.headerId) ?? 0) > 1);
    for (const sig of MOD_SIGNALS) {
      if (!sig.re.test(mod.text)) continue;
      const topNum = mod.numbers.length > 0 ? Math.max(...mod.numbers.map((n) => Math.abs(n))) : 0;
      const isTierHigh = mod.tier != null && mod.tier <= 2;
      const relativeBracket =
        parsed.rarity !== "unique"
          ? evaluateCoreModRelativeStrength(affixIndex, {
              category: parsed.category,
              itemClassRaw: parsed.itemClassRaw,
              signalKey: sig.key,
              mod,
              isMultiLineAffix,
            })
          : null;
      const isHighValue = relativeBracket
        ? relativeBracket.isTopBracket || (isTierHigh && !relativeBracket.isLowBracket)
        : isTierHigh || (sig.highValueThreshold != null ? topNum >= sig.highValueThreshold : false);
      out.push({
        mod,
        tagKo: sig.tagKo,
        tagEn: sig.tagEn,
        key: sig.key,
        isHighValue,
        relativeBracket,
      });
      break;
    }
  }
  return out;
}

function summarizeRolls(parsed: ParsedClipboardItem): RollPerfectionSummary {
  const allMods = [...parsed.implicitMods, ...parsed.explicitMods];
  const variable = allMods.filter((m) => m.rollPct != null && m.rolls.some((r) => r.max > r.min));
  if (variable.length === 0) {
    return {
      overallPct: null,
      perfectCount: 0,
      variableCount: 0,
      labelKo: null,
      labelEn: null,
    };
  }
  const overallPct = Math.round(
    variable.reduce((sum, m) => sum + (m.rollPct ?? 0), 0) / variable.length,
  );
  const perfectCount = variable.filter((m) => m.rollPct === 100).length;
  let labelKo: string;
  let labelEn: string;
  if (perfectCount > 0 && overallPct >= 75) {
    labelKo = `상급 롤 · MAX ${perfectCount}개`;
    labelEn = `High roll · ${perfectCount} MAX`;
  } else if (overallPct >= 85) {
    labelKo = "최상급 롤";
    labelEn = "Top roll";
  } else if (overallPct >= 55) {
    labelKo = "중상 롤";
    labelEn = "Above-avg roll";
  } else if (overallPct >= 30) {
    labelKo = "중하 롤";
    labelEn = "Mid-low roll";
  } else {
    labelKo = "하위 롤";
    labelEn = "Low roll";
  }
  return {
    overallPct,
    perfectCount,
    variableCount: variable.length,
    labelKo,
    labelEn,
  };
}

function buildIlvlNote(ilvl: number | null): { ko: string | null; en: string | null } {
  if (ilvl == null) return { ko: null, en: null };
  if (ilvl >= 82) {
    return {
      ko: `iLvl ${ilvl} · 최상위(T1) 해금 구간`,
      en: `iLvl ${ilvl} · Top-tier (T1) bracket`,
    };
  }
  if (ilvl >= 75) {
    return {
      ko: `iLvl ${ilvl} · 엔드게임 유효 구간`,
      en: `iLvl ${ilvl} · Endgame viable bracket`,
    };
  }
  if (ilvl >= 55) {
    return {
      ko: `iLvl ${ilvl} · 중반 구간`,
      en: `iLvl ${ilvl} · Mid-progression bracket`,
    };
  }
  return {
    ko: `iLvl ${ilvl} · 초반 육성 구간`,
    en: `iLvl ${ilvl} · Early leveling bracket`,
  };
}

function countDecimals(n: number): number {
  const s = String(n);
  const dot = s.indexOf(".");
  return dot === -1 ? 0 : Math.min(2, s.length - dot - 1);
}

function roundTo(val: number, decimals: number): number {
  const factor = 10 ** decimals;
  return Math.round(val * factor) / factor;
}

/**
 * 불변(고정) 옵션과 복합 모호 수치를 안전하게 걸러내고,
 * 실제로 거래소 최소값 조절이 의미 있는 가변 수치 옵션에만 슬라이더·입력 스펙을 부여한다.
 */
function extractModNumericSpec(
  mod: ParsedModLine,
  parsed: ParsedClipboardItem,
): {
  numericSpec: ModNumericSpec | null;
  primaryValue: number | null;
  isRangeMod: boolean;
  unitSuffix: "%" | "";
} {
  const unitSuffix: "%" | "" = /%/.test(mod.text) ? "%" : "";
  const isRangeMod = /\d+\s*(?:~|to)\s*\d+/i.test(mod.text) && mod.numbers.length >= 2;
  const variableRolls = mod.rolls.filter((r) => r.max > r.min);

  // 1) 고급 복사(Ctrl+Alt+C)에서 단일 가변 구간이 확인된 경우 (예: 143(120-160)%, +20(10-20), -4(-10--4), 0.57(0.57-0.62))
  //    단, '1~21(16-22)'처럼 하한이 고정이고 상한만 가변인 복합 범위는 단일 평균값으로 왜곡하지 않고 체크만 제공한다.
  if (variableRolls.length === 1 && !isRangeMod && mod.numbers.length <= 1) {
    const r = variableRolls[0];
    const decimals = Math.max(countDecimals(r.rolled), countDecimals(r.min), countDecimals(r.max));
    const step = decimals >= 2 ? 0.01 : decimals === 1 ? 0.1 : 1;
    const spec: ModNumericSpec = {
      value: r.rolled,
      min: r.min,
      max: r.max,
      step,
      decimals,
      unitSuffix,
      hasExactRange: true,
    };
    return { numericSpec: spec, primaryValue: r.rolled, isRangeMod: false, unitSuffix };
  }

  // 2) 고급 복사(Ctrl+Alt+C)에서 양쪽 모두 가변인 플랫 피해 범위 (예: 2(2-3)~4(4-6))
  if (variableRolls.length === 2 && isRangeMod) {
    const [r0, r1] = variableRolls;
    const avgVal = roundTo((r0.rolled + r1.rolled) / 2, 1);
    const avgMin = roundTo((r0.min + r1.min) / 2, 1);
    const avgMax = roundTo((r0.max + r1.max) / 2, 1);
    if (avgMax > avgMin) {
      const spec: ModNumericSpec = {
        value: avgVal,
        min: avgMin,
        max: avgMax,
        step: 0.5,
        decimals: 1,
        unitSuffix,
        hasExactRange: true,
      };
      return { numericSpec: spec, primaryValue: avgVal, isRangeMod: true, unitSuffix };
    }
  }

  // 3) 고급 복사(Ctrl+Alt+C)인데 가변 구간(min-max)이 없다면 불변(고정) 옵션이다!
  //    예: '적에게 명중당할 시 영광 1 생성', '다레소의 춤 1 획득', '5%당 ... +5%' -> 조절 금지(체크박스만).
  if (parsed.copyKind === "advanced") {
    return { numericSpec: null, primaryValue: null, isRangeMod, unitSuffix };
  }

  // 4) 일반 복사(Ctrl+C): 고유 장비는 고정 효과와 가변 롤을 구분할 수 없으므로 억지 슬라이더를 제공하지 않는다.
  if (parsed.rarity === "unique") {
    return { numericSpec: null, primaryValue: null, isRangeMod, unitSuffix };
  }

  // 5) 일반 복사(Ctrl+C) 비고유 장비(희귀·마법): 단일 양수 수치 옵션에만 50%~100% 완화 슬라이더 제공
  if (!isRangeMod && mod.numbers.length === 1 && mod.numbers[0] > 0) {
    const val = mod.numbers[0];
    const decimals = countDecimals(val);
    const step = decimals >= 2 ? 0.01 : decimals === 1 ? 0.1 : 1;
    const minVal = decimals > 0 ? roundTo(val * 0.5, decimals) : Math.floor(val * 0.5);
    if (val > minVal) {
      const spec: ModNumericSpec = {
        value: val,
        min: Math.max(0, minVal),
        max: val,
        step,
        decimals,
        unitSuffix,
        hasExactRange: false,
      };
      return { numericSpec: spec, primaryValue: val, isRangeMod: false, unitSuffix };
    }
  }

  return { numericSpec: null, primaryValue: null, isRangeMod, unitSuffix };
}

function buildImplicitValuationRows(parsed: ParsedClipboardItem): ModValuationRow[] {
  const highlights = detectHighlights(parsed.implicitMods, parsed, null);
  const highlightByMod = new Map(highlights.map((h) => [h.mod, h]));
  return parsed.implicitMods.map((mod, i) => {
    const hl = highlightByMod.get(mod) ?? null;
    const valInfo = extractModNumericSpec(mod, parsed);
    const hasVariableRoll = Boolean(valInfo.numericSpec?.hasExactRange);
    return {
      id: `imp-${i}`,
      mod,
      headerId: mod.headerId,
      signalKey: hl?.key ?? null,
      tagKo: hl?.tagKo ?? null,
      tagEn: hl?.tagEn ?? null,
      valueTier: hasVariableRoll && (mod.rollPct ?? 0) >= 85 ? "core" : hl ? "useful" : "secondary",
      relativeBracket: null,
      defaultChecked: parsed.rarity === "unique" && hasVariableRoll,
      numericSpec: valInfo.numericSpec,
      primaryValue: valInfo.primaryValue,
      isRangeMod: valInfo.isRangeMod,
      unitSuffix: valInfo.unitSuffix,
    };
  });
}

const WEAPON_CATEGORIES = new Set([
  "bow",
  "crossbow",
  "sword",
  "axe",
  "mace",
  "spear",
  "quarterstaff",
  "flail",
  "dagger",
  "claw",
  "talisman",
  "wand",
  "staff",
  "sceptre",
  "trap",
]);

const WEAPON_DAMAGE_SIGNAL_KEYS = new Set([
  "skill_level",
  "extra_proj",
  "gain_as_extra",
  "phys_pct",
  "bow_crossbow_ele_pct",
  "spell_ele_pct",
  "flat_damage",
  "cast_attack_speed",
  "crit_chance",
  "crit_multi",
]);

const ADDITIVE_PAIRED_SIGNAL_KEYS = new Set(["phys_pct"]);

function scoreModForInitialFilter(
  row: ModValuationRow,
  parsed: ParsedClipboardItem,
  isHighValue: boolean,
): number {
  const key = row.signalKey;
  const isWeapon = WEAPON_CATEGORIES.has(parsed.category);
  let base = 10;

  if (key) {
    if (isWeapon) {
      if (key === "skill_level" || key === "extra_proj" || key === "gain_as_extra") {
        base = 96;
      } else if (parsed.category === "sceptre" && key === "spirit") {
        base = 94;
      } else if (key === "phys_pct" || key === "bow_crossbow_ele_pct" || key === "spell_ele_pct") {
        base = 92;
      } else if (key === "flat_damage") {
        base = 88;
      } else if (key === "cast_attack_speed" || key === "crit_chance" || key === "crit_multi") {
        base = 84;
      } else {
        base = 42;
      }
    } else if (parsed.category === "boots") {
      if (key === "move_speed") {
        base = 100;
      } else if (key === "life" || key === "es" || key === "spirit" || key === "armour_evasion_pct") {
        base = 82;
      } else {
        base = 72;
      }
    } else if (key === "skill_level" || key === "extra_proj" || key === "spirit") {
      base = 95;
    } else if (key === "move_speed") {
      base = 92;
    } else if (
      key === "life" ||
      key === "es" ||
      key === "gain_as_extra" ||
      key === "bow_crossbow_ele_pct" ||
      key === "flat_damage" ||
      key === "crit_chance" ||
      key === "crit_multi" ||
      key === "cast_attack_speed" ||
      key === "spell_ele_pct" ||
      key === "phys_pct"
    ) {
      base = 84;
    } else if (
      key === "all_res" ||
      key === "chaos_res" ||
      key === "all_attributes" ||
      key === "dual_attributes" ||
      key === "item_rarity" ||
      key === "armour_evasion_pct"
    ) {
      base = 76;
    } else {
      base = 70;
    }
  }

  const highBonus = isHighValue ? 12 : 0;
  const bracketBonus = row.relativeBracket
    ? row.relativeBracket.isTopBracket
      ? 8
      : row.relativeBracket.isLowBracket
        ? -8
        : 0
    : 0;
  const tierBonus = row.mod.tier != null ? Math.max(0, 12 - row.mod.tier) : 4;
  const rollBonus = row.mod.rollPct != null ? row.mod.rollPct / 40 : 1;
  return base + highBonus + bracketBonus + tierBonus + rollBonus;
}

/**
 * 가치 판정(marketVerdict)과 분리해 초기 거래소 검색에 자동 체크할 모드 ID를 산출한다.
 * - 고유: 고급 복사 검증된 가변 롤 전체 선택
 * - 마법: 접사 헤더(Affix) 단위 최대 2개 선택(2줄 하이브리드 접두어 + 1줄 접미어일 때 접미어가 탈락하지 않음)
 * - 희귀: 접사 헤더 단위 예산(최대 3개 논리 접사, 동종 물리% 합산 쌍 포함)으로 점수·선택하고 거래 필터는 효과 줄별로 반환
 */
function selectInitialCheckedModIds(
  parsed: ParsedClipboardItem,
  modRows: ModValuationRow[],
  highlightByMod: Map<ParsedModLine, ItemDecisionReport["highlights"][number]>,
): string[] {
  if (
    parsed.unidentified ||
    parsed.rarity === "unknown" ||
    parsed.rarity === "currency" ||
    parsed.rarity === "gem" ||
    parsed.rarity === "normal" ||
    modRows.length === 0
  ) {
    return [];
  }

  if (parsed.rarity === "unique") {
    // 고유 장비는 옵션 구성이 동일하고 가변 롤 수치만 다르므로, 불변 고정 옵션을 제외한 가변 롤 옵션을 전부 기본 선택한다.
    return modRows
      .filter((r) => Boolean(r.numericSpec?.hasExactRange))
      .map((r) => r.id);
  }

  if (parsed.rarity === "magic") {
    // 마법 장비는 최대 2개 접사(접두 1 + 접미 1)이므로 줄 수가 아니라 접사 헤더(headerId) 단위로 2개를 포함한다.
    const selectedIds: string[] = [];
    const seenUnits = new Set<string>();
    for (const row of modRows) {
      const unitKey = row.headerId ?? row.id;
      if (!seenUnits.has(unitKey)) {
        if (seenUnits.size >= 2) continue;
        seenUnits.add(unitKey);
      }
      selectedIds.push(row.id);
    }
    return selectedIds;
  }

  // 희귀(Rare): 우선순위 정렬 후 최대 3개 논리 접사 단위(동종 가산 쌍 포함 최대 4줄) 선택
  const isWeapon = WEAPON_CATEGORIES.has(parsed.category);
  const selectedIds: string[] = [];
  const selectedSet = new Set<string>();
  const selectedHeaderIds = new Set<string>();
  let logicalGroups = 0;

  const trySelect = (row: ModValuationRow, maxGroups: number, maxRows: number) => {
    if (selectedSet.has(row.id) || selectedIds.length >= maxRows) return;
    // 같은 하이브리드 접사 헤더의 두 번째 줄이나 동종 가산 쌍은 추가 논리 접사 예산을 소모하지 않는다.
    const sameSelectedHeader = Boolean(row.headerId && selectedHeaderIds.has(row.headerId));
    const isPairedSibling =
      row.signalKey != null &&
      ADDITIVE_PAIRED_SIGNAL_KEYS.has(row.signalKey) &&
      modRows.some((other) => selectedSet.has(other.id) && other.signalKey === row.signalKey);
    const consumesBudget = !sameSelectedHeader && !isPairedSibling;
    if (consumesBudget && logicalGroups >= maxGroups) return;
    selectedSet.add(row.id);
    selectedIds.push(row.id);
    if (row.headerId) selectedHeaderIds.add(row.headerId);
    if (consumesBudget) {
      logicalGroups += 1;
    }
    // 하이브리드 물리 피해 % + 단독 물리 피해 %처럼 동종 가산형 피해 옵션이 함께 있으면 쌍으로 묶어 합산 검색한다.
    if (row.signalKey && ADDITIVE_PAIRED_SIGNAL_KEYS.has(row.signalKey)) {
      for (const sibling of modRows) {
        if (
          sibling.id !== row.id &&
          !selectedSet.has(sibling.id) &&
          sibling.signalKey === row.signalKey &&
          selectedIds.length < maxRows
        ) {
          selectedSet.add(sibling.id);
          selectedIds.push(sibling.id);
          if (sibling.headerId) selectedHeaderIds.add(sibling.headerId);
        }
      }
    }
  };

  // 1순위: 분열(Fractured) 옵션은 제작·시세 기준점이므로 항상 우선 포함
  for (const row of modRows) {
    if (row.mod.isFractured) {
      trySelect(row, 3, 4);
    }
  }

  const remaining = modRows.filter((r) => !selectedSet.has(r.id));
  const rankRows = (list: ModValuationRow[]) =>
    list
      .map((row, idx) => ({
        row,
        idx,
        score: scoreModForInitialFilter(row, parsed, Boolean(highlightByMod.get(row.mod)?.isHighValue)),
      }))
      .sort((a, b) => b.score - a.score || a.idx - b.idx)
      .map((x) => x.row);

  // 2순위: 무기는 피해·공격/시전 옵션 우선(저티어 포함), 그 외 부위는 유효 시그널 옵션 우선
  const primaryPool = rankRows(
    remaining.filter((r) => {
      if (!r.signalKey) return false;
      if (isWeapon) {
        return (
          WEAPON_DAMAGE_SIGNAL_KEYS.has(r.signalKey) ||
          (parsed.category === "sceptre" && r.signalKey === "spirit")
        );
      }
      return true;
    }),
  );
  for (const row of primaryPool) {
    trySelect(row, 3, 4);
  }

  // 3순위: 무기에 피해 옵션이 전혀 없을 때만 기타 유효 시그널(저항·능력치·희귀도 등) 최대 2개 선택
  if (selectedIds.length === 0 && isWeapon) {
    const secondaryPool = rankRows(remaining.filter((r) => r.signalKey != null));
    for (const row of secondaryPool) {
      trySelect(row, 2, 2);
    }
  }

  // 4순위(폴백): 시그널 매칭 옵션이 전혀 없는 희귀도 0개 선택을 막기 위해 검색 가능한 수치 옵션 최대 2개 선택
  if (selectedIds.length === 0) {
    const fallbackPool = rankRows(
      remaining.filter((r) => r.numericSpec != null || r.mod.numbers.length > 0),
    );
    for (const row of fallbackPool) {
      trySelect(row, 2, 2);
    }
  }

  return selectedIds;
}

function buildModValuationRows(
  parsed: ParsedClipboardItem,
  highlights: Array<
    ItemDecisionReport["highlights"][number] & {
      relativeBracket: RelativeTierBracket | null;
    }
  >,
): ModValuationRow[] {
  const highlightByMod = new Map(highlights.map((h) => [h.mod, h]));
  const rows: ModValuationRow[] = [];

  for (let i = 0; i < parsed.explicitMods.length; i++) {
    const mod = parsed.explicitMods[i];
    const hl = highlightByMod.get(mod) ?? null;
    const relativeBracket = hl?.relativeBracket ?? null;
    const valInfo = extractModNumericSpec(mod, parsed);
    const hasVariableRoll = Boolean(valInfo.numericSpec?.hasExactRange);

    let valueTier: ModValueTier;
    if (parsed.rarity === "unique") {
      if (hasVariableRoll && (mod.rollPct ?? 0) >= 80) {
        valueTier = "core";
      } else if (hasVariableRoll) {
        valueTier = "useful";
      } else {
        valueTier = "secondary";
      }
    } else if (hl?.isHighValue || (mod.tier != null && mod.tier <= 2) || mod.isFractured) {
      valueTier = "core";
    } else if (relativeBracket?.isLowBracket) {
      valueTier = "low";
    } else if (hl) {
      valueTier = mod.tier != null && mod.tier >= 6 ? "low" : "useful";
    } else if (mod.tier != null && mod.tier >= 6) {
      valueTier = "low";
    } else {
      valueTier = "secondary";
    }

    rows.push({
      id: `exp-${i}`,
      mod,
      headerId: mod.headerId,
      signalKey: hl?.key ?? null,
      tagKo: hl?.tagKo ?? null,
      tagEn: hl?.tagEn ?? null,
      valueTier,
      relativeBracket,
      defaultChecked: false,
      numericSpec: valInfo.numericSpec,
      primaryValue: valInfo.primaryValue,
      isRangeMod: valInfo.isRangeMod,
      unitSuffix: valInfo.unitSuffix,
    });
  }

  // 가치 등급(valueTier)과 분리해 초기 거래소 검색 선택(defaultChecked)을 일괄 적용한다.
  const checkedSet = new Set(selectInitialCheckedModIds(parsed, rows, highlightByMod));
  for (const row of rows) {
    row.defaultChecked = checkedSet.has(row.id);
  }

  return rows;
}

/**
 * 파싱된 클립보드 아이템을 희귀도 × 역할 2축으로 분류하고
 * 시세 판단(롤 완성도·옵션 가치·처분 판정)과 인게임 내장 마켓 비교 조건을 생성한다.
 */
export function evaluateItemDecision(
  parsed: ParsedClipboardItem,
  opts?: {
    lockedResistances?: ResistElement[];
    affixIndex?: OverlayAffixIndex | null;
  },
): ItemDecisionReport {
  const lockedResSet = new Set<ResistElement>(opts?.lockedResistances ?? []);
  const highlights = detectHighlights(parsed.explicitMods, parsed, opts?.affixIndex);
  const highValueHighlights = highlights.filter((h) => h.isHighValue);
  const rollSummary = summarizeRolls(parsed);
  const implicitRows = buildImplicitValuationRows(parsed);
  const modRows = buildModValuationRows(parsed, highlights);
  const ilvlNote = buildIlvlNote(parsed.itemLevel);
  const uncertaintyNotesKo: string[] = [];
  const uncertaintyNotesEn: string[] = [];

  if (parsed.affixCapacity.reasonKo && parsed.affixCapacity.certainty === "unknown") {
    uncertaintyNotesKo.push(parsed.affixCapacity.reasonKo);
    uncertaintyNotesEn.push(parsed.affixCapacity.reasonEn ?? "");
  }
  if (parsed.unrecognizedSections.length > 0) {
    uncertaintyNotesKo.push(`미해석 구간 ${parsed.unrecognizedSections.length}개가 있어 해당 효과는 판정에서 제외했습니다.`);
    uncertaintyNotesEn.push(`${parsed.unrecognizedSections.length} unrecognized section(s) excluded from evaluation.`);
  }

  const defaultCheckedModIds = [
    ...implicitRows.filter((r) => r.defaultChecked).map((r) => r.id),
    ...modRows.filter((r) => r.defaultChecked).map((r) => r.id),
  ];

  // 1) 화폐 · 룬 · 영혼핵 · 젬
  if (
    parsed.rarity === "currency" ||
    parsed.rarity === "gem" ||
    parsed.category === "currency" ||
    parsed.category === "rune" ||
    parsed.category === "soul_core"
  ) {
    return {
      role: "exchange_currency",
      roleLabelKo: "교환 · 화폐 / 장착물",
      roleLabelEn: "Exchange · Currency / Socketable",
      summaryKo: "단일 정가 교환 품목입니다. 리그 참고 시세와 최근 교환량을 기준으로 즉시 판단하세요.",
      summaryEn: "Fungible exchange item. Check the league reference price and trade volume.",
      lockedFilters: [
        {
          id: "exact_name",
          labelKo: "정확한 품목명 고정",
          labelEn: "Lock exact item name",
          valueText: parsed.name || parsed.baseType,
          reasonKo: "유사한 이름의 하위/상위 티어 화폐와 혼동되지 않도록 품목명을 고정합니다.",
          reasonEn: "Keep exact item name to avoid mixing different tiers.",
          priority: "critical",
        },
      ],
      relaxSuggestion: null,
      inGameStepsKo: ["화폐 거래소 또는 참고 시세의 교환량(거래량)을 확인해 즉시 판매/구매하세요."],
      inGameStepsEn: ["Verify exchange volume and reference rate in the currency exchange."],
      uncertaintyNotesKo,
      uncertaintyNotesEn,
      highlights,
      rollSummary,
      implicitRows,
      modRows,
      marketVerdict: {
        grade: "reference",
        badgeKo: "정가 교환 품목",
        badgeEn: "Liquid Exchange",
        headlineKo: "표준 정가 교환 품목입니다. 리그 기준 시세와 최근 7일 추이·교환량을 확인해 바로 거래하세요.",
        headlineEn: "Standard fungible item. Trade directly using the league reference rate and recent volume.",
        ilvlNoteKo: ilvlNote.ko,
        ilvlNoteEn: ilvlNote.en,
      },
      initialFilterPlan: {
        lockBase: false,
        lockIlvl: false,
        filterRatio: 100,
        checkedPropKeys: [],
        checkedModIds: [],
      },
    };
  }

  // 2) 고유 장비 (Unique)
  if (parsed.rarity === "unique") {
    const lockedFilters: MarketFilterRule[] = [
      {
        id: "unique_name",
        labelKo: "고유 이름 고정",
        labelEn: "Lock Unique name",
        valueText: parsed.name || parsed.baseType,
        reasonKo: "고유 장비는 이름·변형별 시세 차이가 큽니다.",
        reasonEn: "Unique prices vary strictly by exact name and variant.",
        priority: "critical",
      },
      {
        id: "corrupted",
        labelKo: parsed.corrupted ? "타락(Corrupted) 고정" : "미타락 고정",
        labelEn: parsed.corrupted ? "Lock Corrupted" : "Lock Uncorrupted",
        valueText: parsed.corrupted ? "타락" : "미타락",
        reasonKo: parsed.corrupted
          ? "타락 고유는 바알 고정 속성 여부에 따라 시세가 극단적으로 갈립니다."
          : "미타락 고유에 타락 저가 매물이 섞이면 헐값 오판이 생깁니다.",
        reasonEn: parsed.corrupted
          ? "Corrupted uniques depend heavily on vaal implicits."
          : "Excluding corrupted listings prevents underpricing clean uniques.",
        priority: "critical",
      },
    ];
    if (parsed.sockets) {
      lockedFilters.push({
        id: "sockets",
        labelKo: "소켓 수 확인",
        labelEn: "Check socket count",
        valueText: parsed.sockets,
        reasonKo: "추가 홈(타락/바알) 여부에 따라 가격 격차가 큽니다.",
        reasonEn: "Extra sockets significantly alter unique pricing.",
        priority: "high",
      });
    }
    return {
      role: "unique_reference",
      roleLabelKo: "고유 장비 (참고 시세)",
      roleLabelEn: "Unique Item (Reference)",
      summaryKo:
        "고유 장비는 참고 시세를 기준선으로 보되, 핵심 가변 수치 롤과 미타락/홈 여부에 따라 실거래가가 크게 달라집니다.",
      summaryEn:
        "Use reference price as a baseline, then check key roll ranges, corruption, and sockets.",
      lockedFilters,
      relaxSuggestion: {
        labelKo: "하위 수치 롤 10~15% 완화",
        labelEn: "Relax roll minimums by 10–15%",
        reasonKo: "최상급 롤이 아니면 85% 수준으로 풀어야 실제 거래 가능한 매물대가 보입니다.",
        reasonEn: "Loosening non-perfect rolls shows realistic market comparables.",
      },
      inGameStepsKo: [
        "리그 참고 시세는 전체 평균 기준치입니다 — 내장 마켓에서 핵심 가변 수치만 켜고 확인하세요.",
        parsed.corrupted
          ? "타락 고유이므로 바알 고정 속성/추가 홈이 붙은 매물끼리만 비교하세요."
          : "미타락 상태로 검색해 타락 헐값 매물을 걸러내세요.",
      ],
      inGameStepsEn: [
        "Treat reference price as a league baseline — toggle key roll mods in the in-game market.",
        parsed.corrupted
          ? "Compare only against listings with matching vaal implicits or extra sockets."
          : "Filter for uncorrupted listings to avoid cheap bricked uniques.",
      ],
      uncertaintyNotesKo,
      uncertaintyNotesEn,
      highlights,
      rollSummary,
      implicitRows,
      modRows,
      marketVerdict: {
        grade: "reference",
        badgeKo:
          rollSummary.perfectCount > 0
            ? `상급 롤 확인 (MAX ${rollSummary.perfectCount})`
            : "참고 시세 기준",
        badgeEn:
          rollSummary.perfectCount > 0
            ? `Check High Roll (${rollSummary.perfectCount} MAX)`
            : "Reference Price",
        headlineKo:
          rollSummary.perfectCount > 0
            ? `MAX 가변 옵션이 ${rollSummary.perfectCount}개 있습니다. 기본 최저가보다 상급 롤 프리미엄 매물을 따로 확인하세요.`
            : rollSummary.overallPct != null && rollSummary.overallPct < 45
              ? "가변 롤이 중하위권입니다. 리그 기준 시세의 하한가 매물과 비교해 빠르게 처분하세요."
              : "리그 기준 시세를 바닥선으로 보고, 체크된 핵심 가변 롤과 미타락 조건을 유지해 시세를 확인하세요.",
        headlineEn:
          rollSummary.perfectCount > 0
            ? `${rollSummary.perfectCount} variable roll(s) hit MAX. Check high-roll listings above the base floor.`
            : rollSummary.overallPct != null && rollSummary.overallPct < 45
              ? "Below-average roll quality. Compare near the base listing floor."
              : "Use the league price as a floor and verify key variable rolls plus corruption state.",
        ilvlNoteKo: ilvlNote.ko,
        ilvlNoteEn: ilvlNote.en,
      },
      initialFilterPlan: {
        lockBase: true,
        lockIlvl: false,
        filterRatio: 90,
        checkedPropKeys: [],
        checkedModIds: defaultCheckedModIds,
      },
    };
  }

  // 3) 미확인 아이템
  if (parsed.unidentified || parsed.rarity === "unknown") {
    return {
      role: "uncertain",
      roleLabelKo: "판정 보류 (미확인/형식 불명)",
      roleLabelEn: "Deferred (Unidentified / Unknown)",
      summaryKo: "감정 전이거나 형식이 불완전해 비교군을 특정할 수 없습니다.",
      summaryEn: "Cannot determine comparable listings until identified.",
      lockedFilters: [],
      relaxSuggestion: null,
      inGameStepsKo: ["아이템을 감정한 뒤 Ctrl+Alt+C로 다시 복사해 판정하세요."],
      inGameStepsEn: ["Identify the item and copy again with Ctrl+Alt+C."],
      uncertaintyNotesKo,
      uncertaintyNotesEn,
      highlights,
      rollSummary,
      implicitRows,
      modRows,
      marketVerdict: {
        grade: "vendor",
        badgeKo: "감정 후 판정",
        badgeEn: "Identify First",
        headlineKo: "미확인 상태이거나 형식이 불완전합니다. 감정 후 Ctrl+Alt+C로 복사하면 티어·롤을 정확히 판정합니다.",
        headlineEn: "Identify the item first and copy with Ctrl+Alt+C to evaluate tiers and rolls.",
        ilvlNoteKo: ilvlNote.ko,
        ilvlNoteEn: ilvlNote.en,
      },
      initialFilterPlan: {
        lockBase: true,
        lockIlvl: false,
        filterRatio: 90,
        checkedPropKeys: [],
        checkedModIds: [],
      },
    };
  }

  // 4) 희귀도 × 역할 2축 분리: 제작용 베이스 vs 완성품
  const cap = parsed.affixCapacity;
  const openTotalConfirmed =
    cap.certainty === "confirmed" && cap.openPrefixes != null && cap.openSuffixes != null
      ? cap.openPrefixes + cap.openSuffixes
      : null;

  // 마법(Magic)은 최대 2접사(접두 1 + 접미 1)이므로 고티어/고유용 옵션이 있고 미타락이면 '제작용 베이스'로 분리!
  const isMagicCraftBase =
    parsed.rarity === "magic" &&
    !parsed.corrupted &&
    (highValueHighlights.length > 0 || (parsed.itemLevel != null && parsed.itemLevel >= 81));
  const isNormalCraftBase =
    parsed.rarity === "normal" &&
    !parsed.corrupted &&
    parsed.itemLevel != null &&
    parsed.itemLevel >= 80;
  const isFracturedCraftBase = parsed.hasFractured && !parsed.corrupted;
  const isOpenRareCraftBase =
    parsed.rarity === "rare" &&
    !parsed.corrupted &&
    highValueHighlights.length > 0 &&
    openTotalConfirmed != null &&
    openTotalConfirmed >= 2;

  const isCraftingBase =
    isMagicCraftBase || isNormalCraftBase || isFracturedCraftBase || isOpenRareCraftBase;

  const role: ItemRoleAxis = isCraftingBase ? "crafting_base" : "finished_rare";

  const lockedFilters: MarketFilterRule[] = [];

  // 잠금 1: 희귀도 분리 (특히 마법 베이스에 희귀 헐값 매물 혼입 방지!)
  if (parsed.rarity === "magic") {
    lockedFilters.push({
      id: "rarity_magic",
      labelKo: "희귀도: 마법(Magic) 고정",
      labelEn: "Lock Rarity: Magic",
      valueText: "마법 (최대 2접사)",
      reasonKo:
        "마법 베이스 검색에 희귀(Rare) 매물이 섞이면 가격이 몇십 배 왜곡됩니다. 절대 희귀와 합치지 마세요.",
      reasonEn:
        "Mixing Rare listings into a Magic crafting base search severely underprices the base.",
      priority: "critical",
    });
  } else if (parsed.rarity === "normal") {
    lockedFilters.push({
      id: "rarity_normal",
      labelKo: "희귀도: 일반(Normal) 고정",
      labelEn: "Lock Rarity: Normal",
      valueText: parsed.baseType ? `일반 · ${parsed.baseType}` : "일반",
      reasonKo: "제작용 흰 베이스는 베이스 종류와 최소 아이템 레벨이 가격의 전부입니다.",
      reasonEn: "Normal crafting bases are priced strictly by base type and minimum item level.",
      priority: "critical",
    });
  } else {
    lockedFilters.push({
      id: "category_base",
      labelKo: "베이스 유형 고정",
      labelEn: "Lock Base Type",
      valueText: parsed.baseType || parsed.itemClassRaw,
      reasonKo: isCraftingBase
        ? "제작용 베이스는 동일한 베이스·레벨 구간 매물과만 비교해야 정확합니다."
        : "초기 검색은 동일한 베이스로 비교하고, 매물이 적을 때만 베이스 고정을 해제해 같은 부위 전체로 넓히세요.",
      reasonEn: isCraftingBase
        ? "Crafting bases must be compared within the same base and iLvl bracket."
        : "Start with exact base locked; uncheck base lock only when listings are sparse.",
      priority: "critical",
    });
  }

  // 잠금 2: 타락 / 분열 상태 고정
  if (parsed.hasFractured) {
    lockedFilters.push({
      id: "fractured",
      labelKo: "분열(Fractured) 옵션 고정",
      labelEn: "Lock Fractured Mod",
      valueText: "분열 유지",
      reasonKo: "분열된 고티어 옵션은 제작 비용을 극적으로 줄여 일반 희귀와 완전히 다른 가격대입니다.",
      reasonEn: "Fractured high-tier mods trade in a separate tier from regular rares.",
      priority: "critical",
    });
  }
  lockedFilters.push({
    id: "corrupted_state",
    labelKo: parsed.corrupted ? "타락(Corrupted) 고정" : "미타락 고정",
    labelEn: parsed.corrupted ? "Lock Corrupted" : "Lock Uncorrupted",
    valueText: parsed.corrupted ? "타락" : "미타락",
    reasonKo: parsed.corrupted
      ? "타락 장비는 추가 제작·룬 교체가 막혀 있어 미타락보다 낮게 형성됩니다."
      : "미타락 제작 여지가 있는 템에 타락 매물이 섞이면 헐값으로 오판합니다.",
    reasonEn: parsed.corrupted
      ? "Corrupted rares cannot be crafted further."
      : "Keep uncorrupted locked so bricked listings do not distort price.",
    priority: "high",
  });

  // 잠금 3: 핵심 고가치 옵션 최대 2개 잠금 (동일 하이브리드 접사 헤더는 1건으로 중복 제거)
  const lockPool = highValueHighlights.length > 0 ? highValueHighlights : highlights;
  const topLockedMods: typeof lockPool = [];
  const seenLockHeaders = new Set<string>();
  for (const h of lockPool) {
    const unitKey = h.mod.headerId ?? h.mod.raw;
    if (seenLockHeaders.has(unitKey)) continue;
    seenLockHeaders.add(unitKey);
    topLockedMods.push(h);
    if (topLockedMods.length >= 2) break;
  }
  for (const h of topLockedMods) {
    lockedFilters.push({
      id: `mod_${h.key}`,
      labelKo: `${h.tagKo} 고정${h.mod.tier != null ? ` (T${h.mod.tier})` : ""}`,
      labelEn: `Lock ${h.tagEn}${h.mod.tier != null ? ` (T${h.mod.tier})` : ""}`,
      valueText: h.mod.text,
      reasonKo: "이 옵션을 풀면 완전히 다른 가격대의 저가 매물이 섞입니다.",
      reasonEn: "Dropping this core stat pulls in unrelated budget listings.",
      priority: h.isHighValue ? "critical" : "high",
    });
  }

  // 잠금 4: 확정된 빈 접사(고급 복사 시에만!)
  if (cap.certainty === "confirmed" && !parsed.corrupted && openTotalConfirmed != null && openTotalConfirmed > 0) {
    const openLabelKo = `빈 접두 ${cap.openPrefixes} · 빈 접미 ${cap.openSuffixes}`;
    const openLabelEn = `${cap.openPrefixes} open P · ${cap.openSuffixes} open S`;
    lockedFilters.push({
      id: "open_affix",
      labelKo: "제작 여지(빈 접사) 고정",
      labelEn: "Lock open affix capacity",
      valueText: openLabelKo,
      reasonKo: `${openLabelKo}(고급 복사 확정) — 6옵션 꽉 찬 완성품과 별도 가격대로 봐야 합니다.`,
      reasonEn: `${openLabelEn} (confirmed) — separate from full-mod finished items.`,
      priority: "high",
    });
  }

  // 완화 가능 조건 1개 산출 (착용자 잠금 저항은 절대 총저항으로 완화하지 않음!)
  let relaxSuggestion: RelaxSuggestion | null = null;
  const resHighlight = highlights.find((h) => {
    const sig = MOD_SIGNALS.find((s) => s.key === h.key);
    return sig?.element && sig.element !== "chaos" && !lockedResSet.has(sig.element);
  });

  if (resHighlight) {
    relaxSuggestion = {
      labelKo: `개별 ${resHighlight.tagKo} → 원소 저항 합산으로 완화`,
      labelEn: `Relax ${resHighlight.tagEn} → pseudo total elemental res`,
      reasonKo:
        "내 빌드에서 잠근 필수 저항이 아니므로, 동일 수치의 다른 원소 저항 매물까지 넓혀 실거래가를 확인하기 좋습니다.",
      reasonEn:
        "Not locked as a build-critical resistance — broadening to total elemental res finds true comparables.",
    };
  } else if (parsed.rarity === "rare" && highlights.length >= 3) {
    const third = highlights[2];
    relaxSuggestion = {
      labelKo: `3순위 옵션(${third.tagKo}) 수치 15% 완화 또는 해제`,
      labelEn: `Relax 3rd mod (${third.tagEn}) by ~15% or uncheck`,
      reasonKo:
        "매물이 0건일 때 핵심 1~2옵션은 잠그고 보조 옵션 1개만 낮춰야 시세 범위를 안전하게 파악할 수 있습니다.",
      reasonEn:
        "When 0 listings match, loosen only the tertiary stat while keeping core mods locked.",
    };
  } else if (parsed.rarity === "magic") {
    relaxSuggestion = {
      labelKo: "보조 접사(2번째 옵션)만 해제 후 베이스 최저가 확인",
      labelEn: "Uncheck secondary affix only to check base floor",
      reasonKo: "희귀도(마법)와 핵심 1옵션은 유지한 채 보조 접사만 풀어야 베이스 바닥가를 정확히 알 수 있습니다.",
      reasonEn: "Keep Magic rarity and the core stat locked; relax only the secondary stat.",
    };
  }

  const inGameStepsKo = [
    "인게임에서 아이템에 Shift+Alt+클릭으로 내장 마켓 필터를 엽니다.",
    `위 '잠금 조건' ${Math.min(3, lockedFilters.length)}개는 반드시 유지하고(이종 희귀도·타락 매물 혼합 금지) 검색하세요.`,
    relaxSuggestion
      ? `매물이 너무 적을 때만 '${relaxSuggestion.labelKo}' 1개만 먼저 풀어 가격대를 확인하세요.`
      : "매물이 0건이면 아이템 레벨 조건만 한 단계 낮춰 비교군을 찾으세요.",
  ];
  const inGameStepsEn = [
    "Press Shift+Alt+Click on the item in game to pre-fill the built-in market filter.",
    `Keep the top ${Math.min(3, lockedFilters.length)} locked rules enabled (never mix different rarities or corrupted states).`,
    relaxSuggestion
      ? `Only if too few listings appear, relax 1 rule first: ${relaxSuggestion.labelEn}.`
      : "If 0 listings appear, step down only the minimum item level bracket.",
  ];

  // 5) 희귀·마법·일반 아이템의 시세/처분 판정 등급 산출 (다중 줄 하이브리드 접사는 1개 접사로 집계)
  const coreUnitKeys = new Set(
    modRows.filter((r) => r.valueTier === "core").map((r) => r.headerId ?? r.id),
  );
  const usefulUnitKeys = new Set(
    modRows
      .filter((r) => r.valueTier === "core" || r.valueTier === "useful")
      .map((r) => r.headerId ?? r.id),
  );
  const coreRowCount = coreUnitKeys.size;
  const usefulRowCount = usefulUnitKeys.size;
  const confirmedTiers = parsed.explicitMods.map((m) => m.tier).filter((n): n is number => n != null);
  const allLowTier = confirmedTiers.length >= 2 && confirmedTiers.every((t) => t >= 6);
  const lowLevelItem = parsed.itemLevel != null && parsed.itemLevel < 55;

  let marketVerdict: MarketVerdict;
  if (isCraftingBase && (coreRowCount >= 1 || parsed.hasFractured || (parsed.itemLevel ?? 0) >= 82)) {
    marketVerdict = {
      grade: "high",
      badgeKo: "고가 베이스 확인 권장",
      badgeEn: "High-Value Base",
      headlineKo: parsed.hasFractured
        ? "분열된 미타락 제작 베이스입니다. 일반 희귀와 완전히 다른 가격대이므로 분열+핵심 옵션을 잠그고 시세를 확인하세요."
        : "제작 가치가 높은 베이스입니다. 희귀도·베이스·아이템 레벨·핵심 옵션을 반드시 잠그고 거래소 최저가를 확인하세요.",
      headlineEn:
        "High-value crafting base. Lock rarity, base type, item level, and core affixes before checking market listings.",
      ilvlNoteKo: ilvlNote.ko,
      ilvlNoteEn: ilvlNote.en,
    };
  } else if (coreRowCount >= 2 || (coreRowCount >= 1 && usefulRowCount >= 3)) {
    marketVerdict = {
      grade: "high",
      badgeKo: "유효 핵심 옵션 · 시세 확인",
      badgeEn: "Strong Mods · Check Price",
      headlineKo: `핵심 옵션 ${coreRowCount}줄을 포함해 유효 옵션이 ${usefulRowCount}줄 붙었습니다. 아래 체크된 핵심 옵션만 잠그고 80~90% 수치로 거래소를 조회하세요.`,
      headlineEn: `${coreRowCount} core and ${usefulRowCount} useful mods found. Search the checked core mods at 80–90% min values.`,
      ilvlNoteKo: ilvlNote.ko,
      ilvlNoteEn: ilvlNote.en,
    };
  } else if (lowLevelItem && allLowTier && coreRowCount === 0) {
    marketVerdict = {
      grade: "vendor",
      badgeKo: "초반 육성용 · 거래 가치 낮음",
      badgeEn: "Leveling Gear · Low Value",
      headlineKo: `아이템 레벨 ${parsed.itemLevel}에 모든 확인 옵션이 하위 등급(T6+)입니다. 엔드게임 거래 가치는 낮아 직접 착용·분해·상점 처분이 적합합니다.`,
      headlineEn: `iLvl ${parsed.itemLevel} with only low-tier (T6+) mods. Best used while leveling or salvaged/vendored.`,
      ilvlNoteKo: ilvlNote.ko,
      ilvlNoteEn: ilvlNote.en,
    };
  } else if (usefulRowCount >= 2) {
    marketVerdict = {
      grade: "check",
      badgeKo: "중급 실착 · 시세 확인",
      badgeEn: "Mid-Tier · Price Check",
      headlineKo: `유효 옵션 ${usefulRowCount}줄이 있습니다. 핵심 2줄을 80~90% 최소값으로 잠그고 매물 하한가를 확인해 보세요.`,
      headlineEn: `${usefulRowCount} useful mods detected. Lock top 2 mods at 80–90% min values to check the floor.`,
      ilvlNoteKo: ilvlNote.ko,
      ilvlNoteEn: ilvlNote.en,
    };
  } else {
    marketVerdict = {
      grade: "budget",
      badgeKo: "저가 · 처분 후보",
      badgeEn: "Budget / Salvage",
      headlineKo:
        parsed.copyKind === "normal"
          ? "두드러진 고가 핵심 옵션이 적습니다. 정확한 티어·빈 접사 확인이 필요하면 Ctrl+Alt+C로 복사해 다시 확인하세요."
          : "고티어 핵심 유효 옵션이 부족합니다. 특수 빌드 전용이 아니라면 분해·상점 처분 후보입니다.",
      headlineEn:
        parsed.copyKind === "normal"
          ? "Few standout high-value mods. Copy with Ctrl+Alt+C if you need confirmed tiers and open affixes."
          : "Lacks high-tier core mods. Likely salvage or vendor fodder unless needed for a niche build.",
      ilvlNoteKo: ilvlNote.ko,
      ilvlNoteEn: ilvlNote.en,
    };
  }

  const nonCraftRoleKo =
    parsed.rarity === "magic"
      ? "마법 장비"
      : parsed.rarity === "normal"
        ? "일반 장비"
        : "완성품 희귀";
  const nonCraftRoleEn =
    parsed.rarity === "magic"
      ? "Magic Gear"
      : parsed.rarity === "normal"
        ? "Normal Gear"
        : "Finished Rare";

  return {
    role,
    roleLabelKo: isCraftingBase ? "제작용 베이스" : nonCraftRoleKo,
    roleLabelEn: isCraftingBase ? "Crafting Base" : nonCraftRoleEn,
    summaryKo: isCraftingBase
      ? "완성품이 아닌 제작용 베이스 가격대입니다. 희귀도·베이스·핵심 옵션을 잠그지 않으면 헐값 매물과 섞입니다."
      : parsed.rarity === "magic"
        ? "마법 등급 장비입니다. 핵심 옵션이 없다면 제작 베이스나 상점·분해 후보로 판단하세요."
        : "실착·판매용 완성품 희귀입니다. 핵심 1~2옵션과 미타락 여부를 잠근 뒤 시세를 확인하세요.",
    summaryEn: isCraftingBase
      ? "Priced as a crafting base, not a finished rare. Lock rarity, base, and core mods to avoid underpricing."
      : parsed.rarity === "magic"
        ? "Magic gear. Unless it rolls a high-tier crafting mod, treat it as vendor or salvage fodder."
        : "Finished rare gear. Lock core 1–2 mods and corruption to check comparable market listings.",
    lockedFilters,
    relaxSuggestion,
    inGameStepsKo,
    inGameStepsEn,
    uncertaintyNotesKo,
    uncertaintyNotesEn,
    highlights,
    rollSummary,
    implicitRows,
    modRows,
    marketVerdict,
    initialFilterPlan: {
      lockBase: true,
      // 명확한 제작 베이스(고레벨 일반/마법, 분열 베이스)에만 iLvl을 초기 잠금하고 완성품 희귀는 OFF 유지
      lockIlvl:
        parsed.itemLevel != null &&
        !parsed.corrupted &&
        (isNormalCraftBase || isMagicCraftBase || isFracturedCraftBase),
      filterRatio: 90,
      checkedPropKeys: [],
      checkedModIds: defaultCheckedModIds,
    },
  };
}
