// 정식 한국어 장비 제작 작업대(ItemCraftWorkbench)용 순수 도우미:
// - DB 어픽스(game, pool, tier.id) 메타 조인(PoE2 플라스크·호신부 ID 중복 방어)
// - 엔진 합법 접사 우선 패밀리 묶음·검색·태그 필터(필터 후 순번을 T1으로 오표기 금지)
// - 희귀도/iLvl/롤 수치 정규화 및 단일 접사 제외 교체 스펙 생성

import { FEATURED_AFFIX_TAGS, formatAffixTagLabel } from "../db/affixTags.ts";
import type { DbAffixesData, DbAffixPool } from "../db/types.ts";
import type {
  CraftAffixEntry,
  CraftAffixOption,
  CraftRarity,
  CraftSpec,
  GameId,
  SlotBaseEntry,
} from "../types.ts";

export interface DbAffixJoinMeta {
  id: string;
  pool: DbAffixPool;
  affixEn: string;
  affixKo: string | null;
  group: string;
  tags: string[];
}

export interface EnrichedCraftAffix {
  option: CraftAffixOption;
  displayLines: string[];
  affixEn: string | null;
  affixKo: string | null;
  tags: string[];
  hasDbMeta: boolean;
}

export interface CraftAffixFamilyGroup {
  key: string;
  type: "Prefix" | "Suffix";
  group: string | null;
  family: string;
  tags: string[];
  /** 요구 아이템 레벨 내림차순 정렬(가장 높은 iLvl 티어가 0번) */
  tiers: EnrichedCraftAffix[];
  headline: string;
  headlineEn: string;
  maxLevel: number;
  searchBlob: string;
}

const VALID_RARITIES: readonly CraftRarity[] = ["NORMAL", "MAGIC", "RARE"];

/** 장비 베이스 유형을 DB affixes.json.gz의 풀 이름으로 매핑한다. */
export function craftPoolForItemType(itemType: string | null | undefined): DbAffixPool {
  if (itemType === "Flask") return "flask";
  if (itemType === "Charm") return "charm";
  if (itemType === "Prospero's Coin") return "coin";
  if (itemType === "Jewel") return "jewel";
  return "item";
}

/** DB 어픽스 번들에서 (game, pool, tier.id) 복합 키로 메타데이터 인덱스를 구축한다. */
export function buildDbAffixLookup(
  db: DbAffixesData | null | undefined,
  expectedGame: GameId,
  pool: DbAffixPool,
): Map<string, DbAffixJoinMeta> {
  const map = new Map<string, DbAffixJoinMeta>();
  if (!db || db.game !== expectedGame || !Array.isArray(db.families)) {
    return map;
  }
  for (const fam of db.families) {
    if (fam.pool !== pool) continue;
    const tags = Array.isArray(fam.tags) ? fam.tags : [];
    for (const tier of fam.tiers ?? []) {
      if (!tier?.id || map.has(tier.id)) continue;
      map.set(tier.id, {
        id: tier.id,
        pool: fam.pool,
        affixEn: tier.affix ?? "",
        affixKo: typeof tier.affixKo === "string" && tier.affixKo.trim() ? tier.affixKo.trim() : null,
        group: fam.group ?? "",
        tags,
      });
    }
  }
  return map;
}

/** 베이스 항목에서 허용 희귀도 목록을 안전하게 추출한다(엔진 allowedRarities 우선). */
export function resolveAllowedRarities(base: SlotBaseEntry): CraftRarity[] {
  if (Array.isArray(base.allowedRarities) && base.allowedRarities.length > 0) {
    const filtered = base.allowedRarities.filter((r): r is CraftRarity =>
      VALID_RARITIES.includes(r),
    );
    if (filtered.length > 0) return filtered;
  }
  if (base.type === "Flask" || base.type === "Charm" || base.type === "Prospero's Coin") {
    return ["NORMAL", "MAGIC"];
  }
  const fallback = base.rarity?.toUpperCase();
  if (fallback === "NORMAL") return ["NORMAL"];
  if (fallback === "MAGIC") return ["NORMAL", "MAGIC"];
  return ["NORMAL", "MAGIC", "RARE"];
}

/** 베이스 선택 직후 기본 희귀도를 결정한다(허용 목록 밖 희귀도는 자동 교정). */
export function resolveInitialRarity(
  base: SlotBaseEntry,
  preferred?: CraftRarity | null,
): CraftRarity {
  const allowed = resolveAllowedRarities(base);
  if (preferred && allowed.includes(preferred)) return preferred;
  const baseDef = base.rarity?.toUpperCase() as CraftRarity | undefined;
  if (baseDef && allowed.includes(baseDef)) return baseDef;
  return allowed[allowed.length - 1] ?? "RARE";
}

/** 아이템 레벨을 엔진 허용 정수 범위(1..100)로 보정한다. */
export function clampItemLevel(raw: number | string, fallback = 84): number {
  const parsed = typeof raw === "number" ? raw : Number.parseInt(String(raw).trim(), 10);
  if (!Number.isFinite(parsed)) return fallback;
  return Math.max(1, Math.min(100, Math.round(parsed)));
}

/** 롤 슬라이더 비율을 0..1 유한수로 보정한다(기본 0.5). */
export function clampAffixRange(raw: number | undefined | null): number {
  if (typeof raw !== "number" || !Number.isFinite(raw)) return 0.5;
  const clamped = Math.max(0, Math.min(1, raw));
  return Math.round(clamped * 100) / 100;
}

/** 엔진 요청용 CraftSpec 객체를 생성한다(NORMAL일 때는 명시 접사를 비운다). */
export function buildCraftSpec(params: {
  base: string;
  rarity: CraftRarity;
  itemLevel: number;
  prefixes: readonly CraftAffixEntry[];
  suffixes: readonly CraftAffixEntry[];
  name?: string;
}): CraftSpec {
  const itemLevel = clampItemLevel(params.itemLevel, 84);
  const spec: CraftSpec = {
    base: params.base,
    rarity: params.rarity,
    itemLevel,
  };
  if (params.rarity === "RARE" && params.name) {
    const cleanName = params.name.replace(/[\x00-\x1f\x7f]/g, "").trim();
    if (cleanName) spec.name = cleanName;
  }
  if (params.rarity !== "NORMAL") {
    const clean = (list: readonly CraftAffixEntry[]) =>
      list.map((entry) => ({
        mod: entry.mod,
        range: clampAffixRange(entry.range),
      }));
    if (params.prefixes.length > 0) spec.prefixes = clean(params.prefixes);
    if (params.suffixes.length > 0) spec.suffixes = clean(params.suffixes);
  }
  return spec;
}

/** 이미 선택한 접사 1개만 제외한 CraftSpec을 만들어 동일 계열 티어 교체 후보를 엔진에 질의한다. */
export function omitCraftMod(
  spec: CraftSpec,
  side: "Prefix" | "Suffix",
  modId: string,
): CraftSpec {
  const prefixes =
    side === "Prefix"
      ? (spec.prefixes ?? []).filter((entry) => entry.mod !== modId)
      : [...(spec.prefixes ?? [])];
  const suffixes =
    side === "Suffix"
      ? (spec.suffixes ?? []).filter((entry) => entry.mod !== modId)
      : [...(spec.suffixes ?? [])];
  return {
    base: spec.base,
    rarity: spec.rarity,
    itemLevel: spec.itemLevel,
    ...(spec.name ? { name: spec.name } : {}),
    ...(prefixes.length > 0 ? { prefixes } : {}),
    ...(suffixes.length > 0 ? { suffixes } : {}),
  };
}

/** 엔진 합법 접사 목록에 DB 메타·번역을 결합해 패밀리 단위로 묶는다(엔진 id/level/lines가 최우선 권위). */
export function enrichAndGroupCraftAffixes(
  affixes: readonly CraftAffixOption[],
  dbLookup: Map<string, DbAffixJoinMeta>,
  translateLine: (enLine: string) => string,
  isKo: boolean,
): CraftAffixFamilyGroup[] {
  const byFamily = new Map<string, EnrichedCraftAffix[]>();

  for (const opt of affixes) {
    const meta = dbLookup.get(opt.id);
    // 일부 PoE 2 동전 어픽스(예: - Penetrate, From the Ashes, Sacred Rituals)는 한 문장이 2줄로 나뉘어 있어
    // 줄별 번역이 원문 그대로 남으면 공백으로 합친 전체 문장으로 한 번 더 공식 번역을 조회한다.
    let displayLines = opt.lines.map((line) => {
      const translated = translateLine(line);
      return translated && translated.trim() ? translated : line;
    });
    if (
      isKo &&
      opt.lines.length > 1 &&
      displayLines.every((line, idx) => line === opt.lines[idx])
    ) {
      const joined = opt.lines.map((line) => line.trim()).filter(Boolean).join(" ");
      const translatedJoined = joined ? translateLine(joined) : "";
      if (translatedJoined && translatedJoined.trim() && translatedJoined.trim() !== joined) {
        displayLines = [translatedJoined.trim()];
      }
    }
    const enriched: EnrichedCraftAffix = {
      option: opt,
      displayLines,
      affixEn: meta?.affixEn || null,
      affixKo: meta?.affixKo || null,
      tags: meta?.tags ?? [],
      hasDbMeta: Boolean(meta),
    };
    const famKey = `${opt.type}:${opt.family || opt.group || opt.id}`;
    const bucket = byFamily.get(famKey);
    if (bucket) {
      bucket.push(enriched);
    } else {
      byFamily.set(famKey, [enriched]);
    }
  }

  const groups: CraftAffixFamilyGroup[] = [];
  for (const [key, tiers] of byFamily.entries()) {
    // 요구 아이템 레벨 내림차순(동일 레벨은 modId 사전순) — 절대 임의의 T1 라벨을 붙이지 않는다.
    tiers.sort((a, b) => {
      if (b.option.level !== a.option.level) return b.option.level - a.option.level;
      return a.option.id.localeCompare(b.option.id);
    });
    const top = tiers[0];
    const tagSet = new Set<string>();
    const searchParts: string[] = [];
    for (const t of tiers) {
      for (const tag of t.tags) tagSet.add(tag);
      for (const ln of t.displayLines) searchParts.push(ln);
      for (const ln of t.option.lines) searchParts.push(ln);
      if (t.affixKo) searchParts.push(t.affixKo);
      if (t.affixEn) searchParts.push(t.affixEn);
      if (t.option.group) searchParts.push(t.option.group);
    }
    const tags = Array.from(tagSet);
    for (const tag of tags) {
      searchParts.push(tag, formatAffixTagLabel(tag, true), formatAffixTagLabel(tag, false));
    }
    groups.push({
      key,
      type: top.option.type,
      group: top.option.group ?? null,
      family: top.option.family,
      tags,
      tiers,
      headline: isKo ? top.displayLines.join(" / ") : top.option.lines.join(" / "),
      headlineEn: top.option.lines.join(" / "),
      maxLevel: top.option.level,
      searchBlob: searchParts.join(" ").toLowerCase(),
    });
  }

  groups.sort((a, b) => {
    if (a.type !== b.type) return a.type === "Prefix" ? -1 : 1;
    if (b.maxLevel !== a.maxLevel) return b.maxLevel - a.maxLevel;
    return a.headline.localeCompare(b.headline, isKo ? "ko" : "en");
  });
  return groups;
}

/** 현재 합법 패밀리 목록에서 실제로 존재하는 추천 태그만 추려 순서대로 반환한다. */
export function collectAvailableFeaturedTags(
  families: readonly CraftAffixFamilyGroup[],
  side: "Prefix" | "Suffix",
): Array<{ key: string; ko: string; en: string; count: number }> {
  const counts = new Map<string, number>();
  for (const fam of families) {
    if (fam.type !== side) continue;
    for (const tag of fam.tags) {
      counts.set(tag, (counts.get(tag) ?? 0) + 1);
    }
  }
  return FEATURED_AFFIX_TAGS.filter((t) => (counts.get(t.key) ?? 0) > 0).map((t) => ({
    ...t,
    count: counts.get(t.key) ?? 0,
  }));
}

/** 접두/접미 탭 · 태그 칩 · 다중 키워드(공백 AND)로 패밀리를 필터링한다. */
export function filterAffixFamilies(
  families: readonly CraftAffixFamilyGroup[],
  opts: { side: "Prefix" | "Suffix"; query: string; tag: string | null },
): CraftAffixFamilyGroup[] {
  const tokens = opts.query
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean);
  return families.filter((fam) => {
    if (fam.type !== opts.side) return false;
    if (opts.tag && !fam.tags.includes(opts.tag)) return false;
    if (tokens.length > 0 && !tokens.every((tok) => fam.searchBlob.includes(tok))) {
      return false;
    }
    return true;
  });
}
