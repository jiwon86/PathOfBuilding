// 경량 DB 어픽스 상대 강도 인덱스 (src/overlay/* 전용, 무거운 웹 모듈 의존 없음):
// - 앱 기동 시 사전 캐시된 DB affixes.json.gz(PoE 1 ~40KB / PoE 2 ~66KB)를 읽어
//   검증된 핵심 단일 옵션 계열의 부위별 상대 티어 위치(강한 순 1..N)만 안전하게 산출한다.
// - 원칙:
//   1) 거래소 stat.id나 스폰 확률을 추론하지 않는다(PoE 2 0.26.0 가중치는 전부 1).
//   2) 일반 복사(Ctrl+C)의 티어·접두/접미·빈 접사를 추정해 확정 표기하지 않는다.
//   3) 하이브리드(다중 줄) 접사·고유/고정/인챈트/룬 옵션·복수 구간 중첩(모호)은 null을 반환해 기존 규칙으로 폴백한다.

import type { GameId } from "../types";
import type { CanonicalItemCategory, ParsedModLine } from "./itemClipboardParser";

export interface OverlayDbAffixTier {
  id: string;
  affix?: string;
  affixKo?: string | null;
  level: number;
  stats: string[];
  weights?: Record<string, number>;
}

export interface OverlayDbAffixFamily {
  id: string;
  pool: string;
  type: "Prefix" | "Suffix" | string;
  group?: string | null;
  tags?: string[];
  weights?: Record<string, number>;
  tiers: OverlayDbAffixTier[];
}

export interface OverlayDbAffixesPayload {
  game: GameId | string;
  pobVersion?: string | null;
  generatedAt?: string | null;
  families: OverlayDbAffixFamily[];
}

export interface RelativeTierBracket {
  /** 이 부위 DB 풀에서 강한 순 1-based 순위 (1 = 최상위 구간) */
  rank: number;
  /** 이 부위 DB 풀의 총 유효 구간 수 */
  total: number;
  /** 최상위 구간 여부(6티어 이상이면 상위 2구간, 2~5티어면 최상위 1구간) */
  isTopBracket: boolean;
  /** 하위 구간 여부(하위 약 35%) */
  isLowBracket: boolean;
  /** 단일 DB 티어 구간과 정확히 일치했는지 여부 */
  exactTierMatch: boolean;
}

interface IndexedTierRange {
  id: string;
  level: number;
  min: number;
  max: number;
  weightKeys: ReadonlySet<string>;
}

interface IndexedGroup {
  type: "Prefix" | "Suffix";
  group: string;
  isPercent: boolean;
  tiers: IndexedTierRange[];
}

export interface OverlayAffixIndex {
  game: GameId;
  fingerprint: string;
  /** `${type}:${group}` -> 단일 수치 범위 티어 목록 */
  groups: ReadonlyMap<string, IndexedGroup>;
}

const VERIFIED_CORE_GROUPS = new Set([
  "IncreasedLife",
  "EnergyShield",
  "LocalEnergyShield",
  "GlobalEnergyShieldPercent",
  "MovementVelocity",
  "BaseSpirit",
  "LocalPhysicalDamagePercent",
  "FireResistance",
  "ColdResistance",
  "LightningResistance",
  "ChaosResistance",
  "AllResistances",
  "AllAttributes",
  "IncreasedAttackSpeed",
  "LocalIncreasedAttackSpeed",
  "IncreasedCastSpeed",
  "CriticalStrikeChance",
  "LocalCriticalStrikeChance",
  "SpellCriticalStrikeChance",
  "AttackCriticalStrikeChance",
  "CriticalStrikeMultiplier",
  "LocalCriticalStrikeMultiplier",
  "AttackCriticalStrikeMultiplier",
  "ItemFoundRarityIncreasePrefix",
  "ItemFoundRarityIncrease",
]);

const SINGLE_RANGE_RE = /\((-?\d+(?:\.\d+)?)\s*[-–]\s*(-?\d+(?:\.\d+)?)\)/;
const SINGLE_FIXED_NUM_RE = /(?<![A-Za-z0-9.])([+-]?\d+(?:\.\d+)?)/;

function parseSingleStatInterval(statLine: string): { min: number; max: number } | null {
  // 범위 피해(Adds (x-y) to (z-w) ...)나 두 개 이상의 수치가 섞인 줄은 단일 구간 비교 대상에서 제외
  const rangeMatches = statLine.match(/\(-?\d+(?:\.\d+)?\s*[-–]\s*-?\d+(?:\.\d+)?\)/g);
  if (rangeMatches && rangeMatches.length === 1) {
    const m = SINGLE_RANGE_RE.exec(rangeMatches[0]);
    if (!m) return null;
    const a = Math.abs(Number.parseFloat(m[1]));
    const b = Math.abs(Number.parseFloat(m[2]));
    if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
    return { min: Math.min(a, b), max: Math.max(a, b) };
  }
  if (rangeMatches && rangeMatches.length > 1) return null;

  // 고정값 단일 티어(예: "35% increased Movement Speed", "+3 to Level of all Spell Skills")
  const allNums = statLine.match(/(?<![A-Za-z0-9.])[+-]?\d+(?:\.\d+)?/g);
  if (!allNums || allNums.length !== 1) return null;
  const m = SINGLE_FIXED_NUM_RE.exec(statLine);
  if (!m) return null;
  const v = Math.abs(Number.parseFloat(m[1]));
  if (!Number.isFinite(v)) return null;
  return { min: v, max: v };
}

/** DB `affixes.json.gz` 응답에서 오버레이 시세 판정용 경량 부위별 강도 인덱스를 구축한다. */
export function buildOverlayAffixIndex(
  payload: OverlayDbAffixesPayload | null | undefined,
): OverlayAffixIndex | null {
  if (!payload || (payload.game !== "poe1" && payload.game !== "poe2")) return null;
  if (!Array.isArray(payload.families) || payload.families.length === 0) return null;

  const groups = new Map<string, IndexedGroup>();
  for (const fam of payload.families) {
    if (fam.pool !== "item") continue;
    if (fam.type !== "Prefix" && fam.type !== "Suffix") continue;
    const group = (fam.group ?? "").trim();
    if (!group || !VERIFIED_CORE_GROUPS.has(group)) continue;

    const baseWeights = fam.weights ?? {};
    const tiers: IndexedTierRange[] = [];
    let isPercent = false;

    for (const tier of fam.tiers ?? []) {
      if (!Array.isArray(tier.stats) || tier.stats.length !== 1) continue;
      const line = tier.stats[0];
      if (!line) continue;
      if (line.includes("%")) isPercent = true;
      const interval = parseSingleStatInterval(line);
      if (!interval) continue;

      const rawWeights = tier.weights ?? baseWeights;
      const weightKeys = new Set<string>();
      for (const [k, w] of Object.entries(rawWeights)) {
        if (typeof w === "number" && w > 0) {
          weightKeys.add(k);
        }
      }
      if (weightKeys.size === 0) continue;

      tiers.push({
        id: tier.id,
        level: Number.isFinite(tier.level) ? tier.level : 0,
        min: interval.min,
        max: interval.max,
        weightKeys,
      });
    }

    if (tiers.length < 2) continue;
    const key = `${fam.type}:${group}`;
    const existing = groups.get(key);
    if (existing) {
      existing.tiers.push(...tiers);
    } else {
      groups.set(key, { type: fam.type, group, isPercent, tiers });
    }
  }

  return {
    game: payload.game,
    fingerprint: `${payload.game}:${payload.pobVersion ?? ""}:${payload.generatedAt ?? ""}:${payload.families.length}`,
    groups,
  };
}

function resolveWeightKeys(
  category: CanonicalItemCategory,
  itemClassRaw?: string,
): string[] {
  const cls = (itemClassRaw ?? "").toLowerCase();
  const isTwoHand = /양손|two\s*hand/i.test(cls);
  const isOneHand = /한손|one\s*hand/i.test(cls);

  switch (category) {
    case "ring":
      return ["Ring"];
    case "amulet":
      return ["Amulet"];
    case "belt":
      return ["Belt"];
    case "boots":
      return ["Boots"];
    case "gloves":
      return ["Gloves"];
    case "helmet":
      return ["Helmet"];
    case "body_armour":
      return ["Body Armour"];
    case "shield":
    case "buckler":
      return ["Shield"];
    case "focus":
      return ["Focus"];
    case "quiver":
      return ["Quiver"];
    case "wand":
      return ["Wand"];
    case "sceptre":
      return ["Sceptre"];
    case "staff":
      return ["Staff"];
    case "quarterstaff":
      return ["Quarterstaff", "Warstaff"];
    case "bow":
      return ["Bow"];
    case "crossbow":
      return ["Crossbow"];
    case "spear":
      return ["Spear"];
    case "flail":
      return ["Flail"];
    case "talisman":
      return ["Talisman"];
    case "trap":
      return ["Trap Tool"];
    case "claw":
      return ["Claw"];
    case "dagger":
      return ["Dagger"];
    case "sword":
      if (isTwoHand) return ["Two Hand Sword", "Two Handed Sword"];
      if (isOneHand) return ["One Hand Sword", "One Handed Sword"];
      return [];
    case "axe":
      if (isTwoHand) return ["Two Hand Axe", "Two Handed Axe"];
      if (isOneHand) return ["One Hand Axe", "One Handed Axe"];
      return [];
    case "mace":
      if (isTwoHand) return ["Two Hand Mace", "Two Handed Mace"];
      if (isOneHand) return ["One Hand Mace", "One Handed Mace"];
      return [];
    default:
      return [];
  }
}

const WEAPON_CATS = new Set<CanonicalItemCategory>([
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

const ARMOUR_CATS = new Set<CanonicalItemCategory>([
  "helmet",
  "body_armour",
  "gloves",
  "boots",
  "shield",
  "focus",
  "buckler",
]);

function resolveCandidateGroupKeys(
  signalKey: string,
  category: CanonicalItemCategory,
  mod: ParsedModLine,
): string[] {
  const isWeapon = WEAPON_CATS.has(category);
  const isArmour = ARMOUR_CATS.has(category);
  const txt = mod.text;
  const isPct = txt.includes("%");

  switch (signalKey) {
    case "life":
      return isPct ? [] : ["Prefix:IncreasedLife"];
    case "es":
      if (isPct) {
        return isArmour ? [] : ["Prefix:GlobalEnergyShieldPercent"];
      }
      return isArmour ? ["Prefix:LocalEnergyShield"] : ["Prefix:EnergyShield"];
    case "move_speed":
      return category === "boots" ? ["Prefix:MovementVelocity"] : [];
    case "spirit":
      return isPct ? [] : ["Prefix:BaseSpirit"];
    case "phys_pct":
      return isWeapon ? ["Prefix:LocalPhysicalDamagePercent"] : [];
    case "fire_res":
      return ["Suffix:FireResistance"];
    case "cold_res":
      return ["Suffix:ColdResistance"];
    case "lightning_res":
      return ["Suffix:LightningResistance"];
    case "chaos_res":
      return ["Suffix:ChaosResistance"];
    case "all_res":
      return ["Suffix:AllResistances"];
    case "all_attributes":
      return ["Suffix:AllAttributes"];
    case "cast_attack_speed":
      if (/(?:Cast Speed|시전 속도)/i.test(txt)) {
        return ["Suffix:IncreasedCastSpeed"];
      }
      return isWeapon ? ["Suffix:LocalIncreasedAttackSpeed"] : ["Suffix:IncreasedAttackSpeed"];
    case "crit_chance":
      if (/(?:Spell|주문)/i.test(txt)) return ["Suffix:SpellCriticalStrikeChance"];
      if (/(?:for Attacks|공격)/i.test(txt)) return ["Suffix:AttackCriticalStrikeChance"];
      return isWeapon ? ["Suffix:LocalCriticalStrikeChance"] : ["Suffix:CriticalStrikeChance"];
    case "crit_multi":
      if (/(?:for Attack|공격)/i.test(txt)) return ["Suffix:AttackCriticalStrikeMultiplier"];
      return isWeapon ? ["Suffix:LocalCriticalStrikeMultiplier"] : ["Suffix:CriticalStrikeMultiplier"];
    case "item_rarity":
      // PoE 2 반지 등에서 희귀도 접두(16-19%)와 접미(15-18%)가 겹치므로,
      // 접두/접미가 고급 복사로 확정된 경우에만 상대 순위를 조회하고 일반 복사(unknown)는 건너뛴다.
      if (mod.affixSide === "prefix") return ["Prefix:ItemFoundRarityIncreasePrefix"];
      if (mod.affixSide === "suffix") return ["Suffix:ItemFoundRarityIncrease"];
      return [];
    default:
      return [];
  }
}

/**
 * 단일 핵심 옵션 줄에 대해 현재 장비 부위(category) 기준 DB 어픽스 상대 강도를 산출한다.
 * - 하이브리드(다중 줄 접사), 비명시(고유·고정·인챈트·룬), 복수 구간이 상/중/하를 가로지르는 모호한 경우는 null 반환.
 */
export function evaluateCoreModRelativeStrength(
  index: OverlayAffixIndex | null | undefined,
  opts: {
    category: CanonicalItemCategory;
    itemClassRaw?: string;
    signalKey: string | null;
    mod: ParsedModLine;
    isMultiLineAffix: boolean;
  },
): RelativeTierBracket | null {
  if (!index || !opts.signalKey || opts.isMultiLineAffix) return null;
  const { mod } = opts;
  if (
    mod.isImplicit ||
    mod.isEnchant ||
    mod.isRune ||
    mod.affixSide === "unique" ||
    mod.numbers.length !== 1
  ) {
    return null;
  }

  const weightKeys = resolveWeightKeys(opts.category, opts.itemClassRaw);
  if (weightKeys.length === 0) return null;

  const groupKeys = resolveCandidateGroupKeys(opts.signalKey, opts.category, mod);
  if (groupKeys.length !== 1) return null;

  const group = index.groups.get(groupKeys[0]);
  if (!group) return null;

  // 고급 복사로 접두/접미가 확인됐다면 반대쪽 그룹은 즉시 배제
  if (
    (mod.affixSide === "prefix" && group.type !== "Prefix") ||
    (mod.affixSide === "suffix" && group.type !== "Suffix")
  ) {
    return null;
  }

  const eligible = group.tiers.filter((t) => weightKeys.some((wk) => t.weightKeys.has(wk)));
  if (eligible.length < 2) return null;

  // 강한 순(상한 내림차순 -> 하한 내림차순 -> iLvl 내림차순) 정렬 후 동일 구간 병합
  const sorted = [...eligible].sort(
    (a, b) => b.max - a.max || b.min - a.min || b.level - a.level,
  );
  const brackets: Array<{ min: number; max: number; rank: number }> = [];
  for (const t of sorted) {
    const prev = brackets[brackets.length - 1];
    if (prev && prev.min === t.min && prev.max === t.max) continue;
    brackets.push({ min: t.min, max: t.max, rank: brackets.length + 1 });
  }
  if (brackets.length < 2) return null;

  const exactRoll = mod.rolls.length === 1 ? mod.rolls[0] : null;
  const val = Math.abs(mod.numbers[0]);
  const eps = 1e-6;

  let matched = exactRoll
    ? brackets.filter(
        (b) =>
          Math.abs(b.min - Math.abs(exactRoll.min)) <= eps &&
          Math.abs(b.max - Math.abs(exactRoll.max)) <= eps,
      )
    : [];
  if (matched.length === 0) {
    matched = brackets.filter((b) => val + eps >= b.min && val - eps <= b.max);
  }
  if (matched.length === 0) return null;

  const total = brackets.length;
  const topCutoff = total >= 6 ? 2 : 1;
  const lowStart = total >= 6 ? Math.ceil(total * 0.65) + 1 : total;

  const bestRank = matched[0].rank;
  const worstRank = matched[matched.length - 1].rank;

  // 후보 구간이 상위/중위 또는 중위/하위 경계를 가로지르면 단정하지 않고 폴백한다.
  if (bestRank <= topCutoff && worstRank > topCutoff) return null;
  if (bestRank < lowStart && worstRank >= lowStart) return null;

  return {
    rank: bestRank,
    total,
    isTopBracket: worstRank <= topCutoff,
    isLowBracket: bestRank >= lowStart,
    exactTierMatch: matched.length === 1,
  };
}
