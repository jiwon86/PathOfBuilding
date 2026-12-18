// 크래프팅 매니저 '등장 가능 어픽스' 탭용 순수 어픽스 가족(Prefix/Suffix) 그룹화·필터·정렬 로직.
import { AFFIX_TAG_KO_MAP, FEATURED_AFFIX_TAGS } from "../db/affixTags.ts";
import type { LocaleId } from "../locales/registry.ts";
import {
  formatRolledLine,
  getModWarpingInfluenceTag,
  resolveBaseModTier,
  type CompiledCraftRules,
} from "./craftEngine.ts";
import type { CraftAffixSide, CraftBaseDef, CraftModDef } from "./types";

export const CRAFT_WARPING_INFLUENCE_LABELS: Record<string, [string, string]> = {
  decay: ["부패", "Decay"],
  chronomancy: ["시간술", "Chronomancy"],
  marksman: ["지정사수", "Marksman"],
  berserking: ["광폭화", "Berserking"],
  destruction: ["파괴", "Destruction"],
  soul: ["영혼", "Soul"],
};

export function formatCraftWarpingTagLabel(tag: string, isKo: boolean): string {
  const pair = CRAFT_WARPING_INFLUENCE_LABELS[tag.toLowerCase()];
  if (pair) return isKo ? pair[0] : pair[1];
  return tag;
}

/** 스탯 템플릿을 DB 어픽스 화면과 동일한 범위 표기(예: +(100-119), (28-34)%)로 포맷한다 */
export function formatModRangeTemplate(mod: CraftModDef, lang: LocaleId): string {
  return mod.lines
    .map((spec) => {
      if (spec.fixedTexts && spec.fixedTexts.length > 0 && spec.ranges.length === 1) {
        const [lo, hi] = spec.ranges[0];
        if (lo === hi) {
          const hit = spec.fixedTexts.find((ft) => ft.values.length === 1 && ft.values[0] === lo);
          if (hit) {
            return lang === "ko"
              ? hit.ko || hit.en
              : lang === "ja"
                ? hit.ja || hit.en
                : hit.en;
          }
        }
      }
      let tpl =
        lang === "ko"
          ? spec.ko || spec.en
          : lang === "ja"
            ? spec.ja || spec.en
            : spec.en;
      if (tpl.includes("{passive}")) {
        tpl = tpl.replace(
          /\{passive\}/g,
          lang === "ko"
            ? "무작위 주요 패시브"
            : lang === "ja"
              ? "ランダムなノータブルパッシブ"
              : "a Random Notable Passive",
        );
      }
      return tpl.replace(/\{(\d+)\}/g, (_m, idxStr) => {
        const idx = Number.parseInt(idxStr, 10);
        const range = spec.ranges[idx];
        if (!range) return "0";
        const [lo, hi] = range;
        if (lo === hi) return String(lo);
        return `(${lo}–${hi})`;
      });
    })
    .filter(Boolean)
    .join(" / ");
}

export interface CraftAffixPoolTierRow {
  mod: CraftModDef;
  tier: number;
  totalTiers: number;
  level: number;
  affixName: string;
  affixNameEn: string;
  statText: string;
  statTextEn: string;
  isCurrentOnItem: boolean;
}

export interface CraftAffixPoolFamily {
  id: string;
  group: string;
  affixType: CraftAffixSide;
  warpingTag: string | null;
  tags: string[];
  tiers: CraftAffixPoolTierRow[];
  bestTier: number;
  worstTier: number;
  baseTotalTiers: number;
  topLevel: number;
  headline: string;
  headlineEn: string;
  isCurrentGroupOnItem: boolean;
  searchText: string;
}

export interface CraftAffixPoolResult {
  prefixes: CraftAffixPoolFamily[];
  suffixes: CraftAffixPoolFamily[];
  allFamilies: CraftAffixPoolFamily[];
  totalFamilyCount: number;
  warpingFamilyCount: number;
  availableFeaturedTags: Array<{ key: string; ko: string; en: string }>;
}

export interface BuildCraftAffixPoolOptions {
  compiled: CompiledCraftRules;
  base: CraftBaseDef;
  candidateMods: readonly CraftModDef[];
  extraTags: readonly string[];
  lang: LocaleId;
  currentModIds?: ReadonlySet<string>;
  currentModGroups?: ReadonlySet<string>;
  query?: string;
  side?: "" | CraftAffixSide;
  selectedTag?: string;
  influenceOnly?: boolean;
}

/** 현재 크래프팅 후보 접사 목록을 DB 어픽스 화면과 동일한 Prefix/Suffix 가족 단위 계층 구조로 묶는다 */
export function buildCraftAffixFamilies(opts: BuildCraftAffixPoolOptions): CraftAffixPoolResult {
  const {
    compiled,
    base,
    candidateMods,
    extraTags,
    lang,
    currentModIds,
    currentModGroups,
    query = "",
    side = "",
    selectedTag = "",
    influenceOnly = false,
  } = opts;

  const isKo = lang === "ko";
  const groupBuckets = new Map<
    string,
    {
      group: string;
      affixType: CraftAffixSide;
      warpingTag: string | null;
      tags: Set<string>;
      tiers: CraftAffixPoolTierRow[];
    }
  >();

  for (const mod of candidateMods) {
    const warpTag = getModWarpingInfluenceTag(compiled, mod);
    const key = `${mod.affixType}:${(mod.group || mod.id).toLowerCase()}:${warpTag ?? ""}`;
    let bucket = groupBuckets.get(key);
    if (!bucket) {
      bucket = {
        group: mod.group || mod.id,
        affixType: mod.affixType,
        warpingTag: warpTag,
        tags: new Set<string>(),
        tiers: [],
      };
      groupBuckets.set(key, bucket);
    }
    for (const tg of mod.tags ?? []) {
      if (tg) bucket.tags.add(tg.toLowerCase());
    }
    const localTier = resolveBaseModTier(compiled, base, mod, extraTags);
    const tierRank = localTier.tier ?? 1;
    const totalTiers = localTier.totalTiers ?? 1;
    const rawName =
      lang === "ko"
        ? mod.nameKo || mod.name
        : lang === "ja"
          ? mod.nameJa || mod.name
          : mod.name;
    const affixName = rawName.replace(/^-\s+/, "");
    const affixNameEn = (mod.name || "").replace(/^-\s+/, "");
    const statText = formatModRangeTemplate(mod, lang) || formatRolledLine(mod.lines[0], undefined, lang, true);
    const statTextEn = formatModRangeTemplate(mod, "en");

    bucket.tiers.push({
      mod,
      tier: tierRank,
      totalTiers,
      level: mod.level,
      affixName,
      affixNameEn,
      statText,
      statTextEn,
      isCurrentOnItem: Boolean(currentModIds?.has(mod.id)),
    });
  }

  const allUnfiltered: CraftAffixPoolFamily[] = [];
  const availableTagSet = new Set<string>();

  for (const [id, bucket] of groupBuckets) {
    // 티어 순위 오름차순(T1 → TN), 동일 티어면 요구 레벨 내림차순 정렬
    bucket.tiers.sort((a, b) => a.tier - b.tier || b.level - a.level || a.mod.id.localeCompare(b.mod.id));
    const top = bucket.tiers[0];
    const worst = bucket.tiers[bucket.tiers.length - 1];
    const tags = [...bucket.tags];
    for (const tg of tags) availableTagSet.add(tg);

    const warpBlob = bucket.warpingTag
      ? `${bucket.warpingTag} ${formatCraftWarpingTagLabel(bucket.warpingTag, true)} ${formatCraftWarpingTagLabel(bucket.warpingTag, false)}`
      : "";
    const searchParts = [
      bucket.group,
      warpBlob,
      ...tags,
      ...tags.map((tg) => AFFIX_TAG_KO_MAP[tg] ?? ""),
      ...bucket.tiers.flatMap((rt) => [rt.affixName, rt.affixNameEn, rt.statText, rt.statTextEn]),
    ];

    allUnfiltered.push({
      id,
      group: bucket.group,
      affixType: bucket.affixType,
      warpingTag: bucket.warpingTag,
      tags,
      tiers: bucket.tiers,
      bestTier: top.tier,
      worstTier: worst.tier,
      baseTotalTiers: top.totalTiers,
      topLevel: top.level,
      headline: top.statText,
      headlineEn: top.statTextEn,
      isCurrentGroupOnItem: Boolean(currentModGroups?.has(bucket.group.toLowerCase())),
      searchText: searchParts.join(" ").toLowerCase(),
    });
  }

  // 정렬: 왜곡 영향력 룬으로 개방된 어픽스 우선 → 최고 티어 요구 레벨 내림차순 → 한글/영문 가나다순
  allUnfiltered.sort((a, b) => {
    const aw = a.warpingTag ? 1 : 0;
    const bw = b.warpingTag ? 1 : 0;
    if (aw !== bw) return bw - aw;
    if (b.topLevel !== a.topLevel) return b.topLevel - a.topLevel;
    return a.headline.localeCompare(b.headline, isKo ? "ko" : "en");
  });

  const totalFamilyCount = allUnfiltered.length;
  const warpingFamilyCount = allUnfiltered.filter((f) => Boolean(f.warpingTag)).length;
  const availableFeaturedTags = FEATURED_AFFIX_TAGS.filter((ft) => availableTagSet.has(ft.key));

  const tokens = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const tagKey = selectedTag.trim().toLowerCase();
  const filterInfluence = influenceOnly && warpingFamilyCount > 0;

  const prefixes: CraftAffixPoolFamily[] = [];
  const suffixes: CraftAffixPoolFamily[] = [];
  const allFamilies: CraftAffixPoolFamily[] = [];

  for (const fam of allUnfiltered) {
    if (side && fam.affixType !== side) continue;
    if (filterInfluence && !fam.warpingTag) continue;
    if (tagKey && !fam.tags.includes(tagKey)) continue;
    if (tokens.length > 0 && !tokens.every((tok) => fam.searchText.includes(tok))) continue;

    allFamilies.push(fam);
    if (fam.affixType === "Prefix") prefixes.push(fam);
    else suffixes.push(fam);
  }

  return {
    prefixes,
    suffixes,
    allFamilies,
    totalFamilyCount,
    warpingFamilyCount,
    availableFeaturedTags,
  };
}
