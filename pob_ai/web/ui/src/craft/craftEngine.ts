// 인게임형 크래프팅 시뮬레이터 순수 상태 전이 엔진 (0ms 동기 실행 · 시드 재현 · 히네코라 엿보기 지원).
import type { LocaleId } from "../locales/registry.ts";
import type { ItemSummary } from "../types";
import { createPrngState, nextInt, nextRangeValue, pickWeighted, type PrngState } from "./prng.ts";
import type {
  CraftAction,
  CraftActionPreview,
  CraftAffixSide,
  CraftApplyResult,
  CraftBaseDef,
  CraftCurrencyDef,
  CraftDesecrationChoice,
  CraftDesecrationFaction,
  CraftEssenceDef,
  CraftImportedItemPayload,
  CraftItemState,
  CraftModDef,
  CraftModDiffSummary,
  CraftModDomain,
  CraftOmenDef,
  CraftOmenEffect,
  CraftPendingDesecrationSlot,
  CraftRawStatRange,
  CraftRolledImplicit,
  CraftRolledMod,
  CraftRulesBundle,
  CraftSimRarity,
  CraftSocketableDef,
  CraftSocketableStatLines,
  CraftSpendEntry,
  CraftStatLineSpec,
  CraftTargetCondition,
} from "./types";

export interface CompiledCraftRules {
  bundle: CraftRulesBundle;
  baseById: Map<string, CraftBaseDef>;
  baseByName: Map<string, CraftBaseDef>;
  modById: Map<string, CraftModDef>;
  modsByDomain: Map<CraftModDomain, CraftModDef[]>;
  currencyById: Map<string, CraftCurrencyDef>;
  omenById: Map<string, CraftOmenDef>;
  essenceById: Map<string, CraftEssenceDef>;
  socketableById: Map<string, CraftSocketableDef>;
  socketableByName: Map<string, CraftSocketableDef>;
  /** 왜곡 영향력 룬(카틀라·콜르·우트레드·보라나·스루드·메드베드 등)이 부여할 수 있는 스폰 태그 집합 */
  warpingTags: ReadonlySet<string>;
  /** 베이스(+장착 룬 추가 태그)별 자연 등장 접사의 로컬 티어 캐시 */
  baseTierCache: Map<string, Map<string, { tier: number; totalTiers: number }>>;
}

const RARE_PREFIX_WORDS = [
  ["Viper", "독사"],
  ["Dread", "공포의"],
  ["Gale", "질풍"],
  ["havoc", "대파괴"],
  ["Doom", "파멸"],
  ["Rapture", "황홀"],
  ["Sol", "태양"],
  ["Oblivion", "망각"],
  ["Bramble", "가시"],
  ["Tempest", "폭풍"],
] as const;

const RARE_SUFFIX_WORDS = [
  ["Turn", "고리"],
  ["Grip", "손아귀"],
  ["Mark", "징표"],
  ["Bane", "재앙"],
  ["Song", "노래"],
  ["Weaver", "직조자"],
  ["ward", "수호"],
  ["Edge", "칼날"],
  ["Heart", "심장"],
  ["Crown", "왕관"],
] as const;

// 서로 반대 방향 또는 배타 리치 계열을 강제해 동시 활성화할 수 없는 징조 배타 그룹
const EXCLUSIVE_OMEN_EFFECT_GROUPS: ReadonlyArray<ReadonlySet<CraftOmenEffect>> = [
  new Set(["sinistral_erasure", "dextral_erasure"]),
  new Set(["sinistral_exalt", "dextral_exalt"]),
  new Set(["sinistral_annul", "dextral_annul"]),
  new Set(["sinistral_coronation", "dextral_coronation"]),
  new Set(["sinistral_alchemy", "dextral_alchemy"]),
  new Set(["sinistral_crystallisation", "dextral_crystallisation"]),
  new Set(["sinistral_necromancy", "dextral_necromancy"]),
  new Set(["sovereign_ulaman", "liege_amanamu", "blackblooded_kurgal"]),
];

export function compileCraftRules(bundle: CraftRulesBundle): CompiledCraftRules {
  const baseById = new Map<string, CraftBaseDef>();
  const baseByName = new Map<string, CraftBaseDef>();
  for (const base of bundle.bases) {
    baseById.set(base.id, base);
    baseByName.set(base.name.toLowerCase(), base);
    baseByName.set(base.pobName.toLowerCase(), base);
    if (base.nameKo) baseByName.set(base.nameKo.toLowerCase(), base);
  }

  const modById = new Map<string, CraftModDef>();
  const modsByDomain = new Map<CraftModDomain, CraftModDef[]>();
  for (const mod of bundle.mods) {
    modById.set(mod.id, mod);
    const list = modsByDomain.get(mod.domain) ?? [];
    list.push(mod);
    modsByDomain.set(mod.domain, list);
  }

  const currencyById = new Map<string, CraftCurrencyDef>();
  for (const c of bundle.currencies) currencyById.set(c.id, c);

  const omenById = new Map<string, CraftOmenDef>();
  for (const o of bundle.omens) omenById.set(o.id, o);

  const essenceById = new Map<string, CraftEssenceDef>();
  for (const e of bundle.essences) essenceById.set(e.id, e);

  const socketableById = new Map<string, CraftSocketableDef>();
  const socketableByName = new Map<string, CraftSocketableDef>();
  const warpingTags = new Set<string>();
  for (const s of bundle.socketables) {
    socketableById.set(s.id, s);
    socketableByName.set(s.name.toLowerCase(), s);
    if (s.nameKo) socketableByName.set(s.nameKo.toLowerCase(), s);
    for (const slotSpec of Object.values(s.statsBySlot ?? {})) {
      for (const tag of slotSpec?.addsTags ?? []) {
        if (tag) warpingTags.add(tag.toLowerCase());
      }
    }
  }

  return {
    bundle,
    baseById,
    baseByName,
    modById,
    modsByDomain,
    currencyById,
    omenById,
    essenceById,
    socketableById,
    socketableByName,
    warpingTags,
    baseTierCache: new Map(),
  };
}

export function domainForBase(base: CraftBaseDef): CraftModDomain {
  const sg = base.slotGroup.toLowerCase();
  const ic = base.itemClass.toLowerCase();
  if (sg === "flask" || ic.includes("flask")) return "flask";
  if (sg === "charm" || ic.includes("charm")) return "charm";
  if (sg === "jewel" || ic.includes("jewel")) return "jewel";
  return "item";
}

/** SpawnWeight_Tags의 첫 일치(First-Match-Wins) 규칙으로 스폰 가중치를 계산한다 */
export function resolveModSpawnWeight(
  mod: CraftModDef,
  base: CraftBaseDef,
  extraTags?: readonly string[],
): number {
  const baseTags = new Set(base.tags.map((t) => t.toLowerCase()));
  if (extraTags) {
    for (const et of extraTags) {
      if (et) baseTags.add(et.toLowerCase());
    }
  }
  for (const [tag, weight] of mod.spawnWeights) {
    if (baseTags.has(tag.toLowerCase())) {
      return weight > 0 ? weight : 0;
    }
  }
  return 0;
}

/** 훼손(심연) 전용 접사의 리치/별세계 계열 태그를 판별한다 */
export function getDesecratedModFaction(mod: CraftModDef): CraftDesecrationFaction | null {
  const hasTag = (key: string) =>
    mod.tags.some((t) => t.toLowerCase() === key) ||
    mod.spawnWeights.some(([t, w]) => w > 0 && t.toLowerCase() === key);
  if (hasTag("ulaman_mod")) return "ulaman";
  if (hasTag("amanamu_mod")) return "amanamu";
  if (hasTag("kurgal_mod")) return "kurgal";
  if (hasTag("breach_desecration")) return "breach";
  return null;
}

function isWeaponOrJewelleryBase(base: CraftBaseDef): boolean {
  const sg = base.slotGroup.toLowerCase();
  const ic = base.itemClass.toLowerCase();
  return (
    sg === "weapon" ||
    sg === "ring" ||
    sg === "amulet" ||
    sg === "belt" ||
    ic === "quiver" ||
    ic === "ring" ||
    ic === "amulet" ||
    ic === "belt"
  );
}

function domainPoolForBase(compiled: CompiledCraftRules, base: CraftBaseDef): CraftModDef[] {
  const domain = domainForBase(base);
  const charmPool = compiled.modsByDomain.get("charm") ?? [];
  if (domain === "charm") {
    return charmPool.length > 0 ? charmPool : (compiled.modsByDomain.get("flask") ?? []);
  }
  return compiled.modsByDomain.get(domain) ?? [];
}

/** 왜곡 영향력 룬으로 개방되는 접사의 영향력 태그(decay/chronomancy/marksman/berserking/destruction/soul 등)를 판별한다 */
export function getModWarpingInfluenceTag(
  compiled: CompiledCraftRules,
  mod: CraftModDef,
): string | null {
  if (mod.warpingTag) {
    return mod.warpingTag.toLowerCase();
  }
  if (compiled.warpingTags.size === 0) return null;
  for (const [tag, weight] of mod.spawnWeights) {
    if (weight <= 0) continue;
    const lower = tag.toLowerCase();
    if (compiled.warpingTags.has(lower)) {
      return lower;
    }
  }
  return null;
}

export interface SocketedCraftEffects {
  extraTags: string[];
  maxPrefixesDelta: number;
  maxSuffixesDelta: number;
  maxModsDelta: number;
  activeSocketables: CraftSocketableDef[];
}

/** 현재 아이템에 장착된 룬/영혼 핵이 부여하는 추가 제작 태그와 접사 최대치 증감을 합산한다 */
export function getSocketedCraftEffects(
  compiled: CompiledCraftRules,
  item: CraftItemState,
): SocketedCraftEffects {
  const base = compiled.baseById.get(item.baseId);
  if (!base || item.sockets <= 0 || item.runes.length === 0) {
    return {
      extraTags: [],
      maxPrefixesDelta: 0,
      maxSuffixesDelta: 0,
      maxModsDelta: 0,
      activeSocketables: [],
    };
  }
  const extraTags: string[] = [];
  const seenTags = new Set<string>();
  const activeSocketables: CraftSocketableDef[] = [];
  let maxPrefixesDelta = 0;
  let maxSuffixesDelta = 0;
  let maxModsDelta = 0;

  const limit = Math.min(item.sockets, item.runes.length);
  for (let i = 0; i < limit; i += 1) {
    const runeId = item.runes[i];
    if (!runeId) continue;
    const sock = compiled.socketableById.get(runeId);
    if (!sock) continue;
    const matchedEntries = resolveSocketableEntriesForBase(sock, base);
    if (matchedEntries.length === 0) continue;
    activeSocketables.push(sock);

    // 같은 소켓의 1개 룬이 여러 augmentTypes 키에 걸쳐 중복 계상되지 않도록 소켓 단위로 취합한다.
    let sockPrefixDelta = 0;
    let sockSuffixDelta = 0;
    let sockModDelta: number | null = null;
    for (const entry of matchedEntries) {
      for (const rawTag of entry.addsTags ?? []) {
        const lower = rawTag.toLowerCase();
        if (lower && !seenTags.has(lower)) {
          seenTags.add(lower);
          extraTags.push(lower);
        }
      }
      if (typeof entry.maxPrefixesDelta === "number" && entry.maxPrefixesDelta !== 0) {
        sockPrefixDelta = entry.maxPrefixesDelta;
      }
      if (typeof entry.maxSuffixesDelta === "number" && entry.maxSuffixesDelta !== 0) {
        sockSuffixDelta = entry.maxSuffixesDelta;
      }
      if (typeof entry.maxModsDelta === "number") {
        sockModDelta = entry.maxModsDelta;
      }
    }
    maxPrefixesDelta += sockPrefixDelta;
    maxSuffixesDelta += sockSuffixDelta;
    maxModsDelta += sockModDelta ?? (sockPrefixDelta + sockSuffixDelta);
  }

  return {
    extraTags,
    maxPrefixesDelta,
    maxSuffixesDelta,
    maxModsDelta,
    activeSocketables,
  };
}

/** 현재 아이템에 장착된 룬/영혼 핵으로 추가된 제작 스폰 태그 목록을 반환한다 */
export function getSocketedExtraTags(
  compiled: CompiledCraftRules,
  item: CraftItemState,
): string[] {
  return getSocketedCraftEffects(compiled, item).extraTags;
}

/** 인게임 Ctrl+Alt+C 기준 해당 베이스(+장착 룬 추가 태그)에서 실제 등장 가능한 접사들만의 로컬 (tier, totalTiers)를 반환한다 */
export function resolveBaseModTier(
  compiled: CompiledCraftRules,
  base: CraftBaseDef | undefined,
  mod: CraftModDef,
  extraTags?: readonly string[],
): { tier: number | null; totalTiers: number | null } {
  if (mod.essenceOnly) return { tier: null, totalTiers: null };
  if (!base) return { tier: mod.tier, totalTiers: mod.totalTiers };

  const modWarpTag = getModWarpingInfluenceTag(compiled, mod);
  const tagSet = new Set<string>();
  for (const t of extraTags ?? []) {
    if (t) tagSet.add(t.toLowerCase());
  }
  if (modWarpTag) {
    tagSet.add(modWarpTag);
  }
  const effectiveExtraTags = tagSet.size > 0 ? [...tagSet].sort() : [];
  const cacheKey = effectiveExtraTags.length > 0 ? `${base.id}|${effectiveExtraTags.join(",")}` : base.id;

  let tierMap = compiled.baseTierCache.get(cacheKey);
  if (!tierMap) {
    tierMap = new Map();
    const pool = domainPoolForBase(compiled, base);
    const eligibleNatural: Array<{ mod: CraftModDef; seriesKey: string }> = [];
    const levelsBySeries = new Map<string, Set<number>>();
    for (const m of pool) {
      if (m.essenceOnly) continue;
      if (resolveModSpawnWeight(m, base, effectiveExtraTags) <= 0) continue;
      // 왜곡 영향력 모드는 동일 group을 공유하는 일반 모드(예: 장갑 치명타 확률)와 별도 티어 사다리로 계산한다.
      const warpSeries = getModWarpingInfluenceTag(compiled, m) ?? "";
      const seriesKey = `${m.affixType}:${(m.group || "").toLowerCase()}:${warpSeries}`;
      eligibleNatural.push({ mod: m, seriesKey });
      let set = levelsBySeries.get(seriesKey);
      if (!set) {
        set = new Set<number>();
        levelsBySeries.set(seriesKey, set);
      }
      set.add(m.level);
    }
    const sortedBySeries = new Map<string, number[]>();
    for (const [key, set] of levelsBySeries) {
      sortedBySeries.set(
        key,
        [...set].sort((a, b) => b - a),
      );
    }
    for (const { mod: m, seriesKey } of eligibleNatural) {
      const sorted = sortedBySeries.get(seriesKey);
      if (sorted && sorted.length > 0) {
        tierMap.set(m.id, {
          tier: sorted.indexOf(m.level) + 1,
          totalTiers: sorted.length,
        });
      }
    }
    compiled.baseTierCache.set(cacheKey, tierMap);
  }

  const found = tierMap.get(mod.id);
  if (found) return found;
  return { tier: mod.tier, totalTiers: mod.totalTiers };
}

export function getAffixLimits(
  base: CraftBaseDef,
  rarity: CraftSimRarity,
  item?: CraftItemState,
  compiled?: CompiledCraftRules,
): { maxPrefixes: number; maxSuffixes: number; maxTotal: number } {
  if (rarity === "NORMAL") return { maxPrefixes: 0, maxSuffixes: 0, maxTotal: 0 };
  const baseMaxPrefixes =
    rarity === "MAGIC" ? (base.maxPrefixes?.MAGIC ?? 1) : (base.maxPrefixes?.RARE ?? 3);
  const baseMaxSuffixes =
    rarity === "MAGIC" ? (base.maxSuffixes?.MAGIC ?? 1) : (base.maxSuffixes?.RARE ?? 3);
  const deltas =
    item && compiled
      ? getSocketedCraftEffects(compiled, item)
      : { maxPrefixesDelta: 0, maxSuffixesDelta: 0, maxModsDelta: 0 };
  const maxPrefixes = Math.max(0, baseMaxPrefixes + deltas.maxPrefixesDelta);
  const maxSuffixes = Math.max(0, baseMaxSuffixes + deltas.maxSuffixesDelta);
  const maxTotal = Math.max(0, baseMaxPrefixes + baseMaxSuffixes + deltas.maxModsDelta);
  return { maxPrefixes, maxSuffixes, maxTotal };
}

export function countItemAffixes(item: CraftItemState): { prefixes: number; suffixes: number } {
  let prefixes = 0;
  let suffixes = 0;
  for (const m of item.mods) {
    if (m.affixType === "Prefix") prefixes += 1;
    else suffixes += 1;
  }
  for (const l of item.lockedLines) {
    if (l.affixType === "Prefix") prefixes += 1;
    else if (l.affixType === "Suffix") suffixes += 1;
  }
  for (const p of item.pendingDesecration ?? []) {
    if (p.affixType === "Prefix") prefixes += 1;
    else suffixes += 1;
  }
  return { prefixes, suffixes };
}

function rollLineSpecs(
  specs: readonly CraftStatLineSpec[],
  state: PrngState,
  rawStats?: readonly CraftRawStatRange[],
): [number[][], PrngState] {
  let cur = state;
  // 원시 정수 스탯 배열이 있으면 먼저 각 원시 스탯을 1회씩 정수 추첨한 뒤 rolls 변환(negate/divide/decimals)을 적용한다.
  const rolledRaw: number[] = [];
  if (rawStats && rawStats.length > 0) {
    for (const st of rawStats) {
      let rv: number;
      [rv, cur] = nextInt(cur, Math.min(st.min, st.max), Math.max(st.min, st.max));
      rolledRaw.push(rv);
    }
  }

  const out: number[][] = [];
  for (const line of specs) {
    const lineVals: number[] = [];
    for (let i = 0; i < line.ranges.length; i += 1) {
      const tr = line.rolls?.[i];
      if (tr && typeof rolledRaw[tr.stat] === "number") {
        let v = rolledRaw[tr.stat];
        if (tr.negate) v = -v;
        if (tr.multiply && Number.isFinite(tr.multiply)) v *= tr.multiply;
        if (tr.divide && Number.isFinite(tr.divide) && tr.divide !== 0) v /= tr.divide;
        const dec = tr.decimals ?? line.decimals?.[i] ?? 0;
        const scale = 10 ** dec;
        v = tr.floor ? Math.floor(v * scale) / scale : Math.floor(v * scale + 0.5) / scale;
        lineVals.push(v);
      } else {
        const [lo, hi] = line.ranges[i];
        const dec = line.decimals?.[i] ?? 0;
        let val: number;
        [val, cur] = nextRangeValue(cur, lo, hi, dec);
        lineVals.push(val);
      }
    }
    out.push(lineVals);
  }
  return [out, cur];
}

function normalizeImportedValues(
  specs: readonly CraftStatLineSpec[],
  rawValues?: number[] | number[][],
): number[][] {
  if (Array.isArray(rawValues) && rawValues.length > 0 && Array.isArray(rawValues[0])) {
    const matrix = rawValues as number[][];
    return specs.map((spec, li) =>
      spec.ranges.map(([lo, hi], ri) => {
        const v = matrix[li]?.[ri];
        return typeof v === "number" && Number.isFinite(v) ? v : Number(((lo + hi) / 2).toFixed(spec.decimals?.[ri] ?? 0));
      }),
    );
  }
  const flat = Array.isArray(rawValues) ? (rawValues as number[]) : [];
  let cursor = 0;
  return specs.map((spec) =>
    spec.ranges.map(([lo, hi], ri) => {
      const v = flat[cursor];
      cursor += 1;
      return typeof v === "number" && Number.isFinite(v) ? v : Number(((lo + hi) / 2).toFixed(spec.decimals?.[ri] ?? 0));
    }),
  );
}

function rollRareName(state: PrngState): [string, PrngState] {
  let cur = state;
  let i1: number;
  let i2: number;
  [i1, cur] = nextInt(cur, 0, RARE_PREFIX_WORDS.length - 1);
  [i2, cur] = nextInt(cur, 0, RARE_SUFFIX_WORDS.length - 1);
  const w1 = RARE_PREFIX_WORDS[i1][0];
  const w2 = RARE_SUFFIX_WORDS[i2][0];
  return [`${w1.charAt(0).toUpperCase() + w1.slice(1)} ${w2.charAt(0).toUpperCase() + w2.slice(1)}`, cur];
}

export function createBlankCraftItem(
  compiled: CompiledCraftRules,
  baseId: string,
  itemLevel = 82,
  prngState: PrngState = createPrngState(),
): [CraftItemState, PrngState] {
  const base = compiled.baseById.get(baseId) ?? compiled.bundle.bases[0];
  if (!base) {
    throw new Error(`Unknown crafting base: ${baseId}`);
  }
  const clampedIlvl = Math.max(1, Math.min(100, Math.max(base.reqLevel || 1, Math.round(itemLevel))));
  let cur = prngState;
  const implicits: CraftRolledImplicit[] = [];
  for (const imp of base.implicits ?? []) {
    let vals: number[][];
    [vals, cur] = rollLineSpecs(imp.lines, cur, imp.stats);
    implicits.push({ modId: imp.id, values: vals });
  }
  return [
    {
      name: base.name,
      baseId: base.id,
      rarity: "NORMAL",
      itemLevel: clampedIlvl,
      quality: 0,
      sockets: 0,
      runes: [],
      corrupted: false,
      hinekoraLocked: false,
      implicits,
      mods: [],
      lockedLines: [],
      nextUid: 1,
    },
    cur,
  ];
}

export function hydrateImportedCraftItem(
  compiled: CompiledCraftRules,
  payload: CraftImportedItemPayload,
  prngState: PrngState = createPrngState(),
): [CraftItemState, PrngState] {
  const base =
    compiled.baseById.get(payload.baseId) ??
    compiled.baseByName.get(payload.baseId.toLowerCase()) ??
    compiled.bundle.bases[0];
  if (!base) {
    throw new Error(`Cannot resolve imported base: ${payload.baseId}`);
  }
  const [blank, nextPrng] = createBlankCraftItem(compiled, base.id, payload.itemLevel || 82, prngState);
  let uidSeq = 1;
  const mods: CraftRolledMod[] = [];
  for (const m of payload.mods ?? []) {
    const def = compiled.modById.get(m.modId);
    if (!def) continue;
    mods.push({
      uid: `m${uidSeq++}`,
      modId: def.id,
      affixType: m.affixType ?? def.affixType,
      values: normalizeImportedValues(def.lines, m.values),
      fractured: Boolean(m.fractured),
      desecrated: Boolean(m.desecrated || def.domain === "desecrated"),
    });
  }

  let implicits = blank.implicits;
  if (payload.implicits && payload.implicits.length > 0) {
    implicits = payload.implicits.map((imp, idx) => {
      const baseImp = base.implicits?.[idx];
      if (baseImp && (!imp.linesEn || imp.linesEn.length === 0)) {
        return {
          modId: imp.modId ?? baseImp.id,
          values: normalizeImportedValues(baseImp.lines, imp.values),
        };
      }
      if (baseImp && imp.values && (imp.values as unknown[]).length > 0) {
        return {
          modId: imp.modId ?? baseImp.id,
          values: normalizeImportedValues(baseImp.lines, imp.values),
        };
      }
      return {
        modId: imp.modId ?? `imp-${idx}`,
        values: [],
        fixedLinesEn: imp.linesEn,
        fixedLinesKo: imp.linesKo,
      };
    });
  }

  const maxSock = Math.max(base.maxSockets ?? 0, payload.sockets ?? 0, payload.runes?.length ?? 0);
  const socketCount = Math.min(6, Math.max(payload.sockets ?? 0, payload.runes?.length ?? 0, 0));
  const runes: Array<string | null> = Array.from({ length: Math.min(socketCount, Math.max(maxSock, socketCount)) }, (_, idx) => {
    const raw = payload.runes?.[idx];
    if (!raw || raw === "None") return null;
    const byId = compiled.socketableById.get(raw);
    if (byId) return byId.id;
    const byName = compiled.socketableByName.get(raw.toLowerCase());
    return byName ? byName.id : raw;
  });

  const rarity: CraftSimRarity = base.allowedRarities.includes(payload.rarity)
    ? payload.rarity
    : base.allowedRarities[base.allowedRarities.length - 1];

  return [
    {
      ...blank,
      name: payload.name?.trim() || (rarity === "RARE" ? "Imported Rare" : base.name),
      rarity,
      itemLevel: Math.max(1, Math.min(100, payload.itemLevel || 82)),
      quality: Math.max(0, Math.min(30, payload.quality ?? 0)),
      sockets: runes.length,
      runes,
      corrupted: Boolean(payload.corrupted),
      implicits,
      mods,
      lockedLines: payload.lockedLines ? [...payload.lockedLines] : [],
      nextUid: uidSeq,
    },
    nextPrng,
  ];
}

export interface CandidatePoolQuery {
  targetRarity?: CraftSimRarity;
  side?: CraftAffixSide;
  minModLevel?: number;
  requiredTag?: string | null;
  excludeModIds?: ReadonlySet<string>;
  includeEssenceOnly?: boolean;
  /** 제거 예정 모드가 있을 때 그 모드를 제외한 상태로 빈자리와 family 충돌을 계산한다 */
  ignoringModUids?: ReadonlySet<string>;
}

export interface CandidateModEntry {
  mod: CraftModDef;
  weight: number;
}

export interface CandidatePoolResult {
  candidates: CandidateModEntry[];
  totalWeight: number;
  bestTier: number | null;
  worstTier: number | null;
}

export function getEligibleCandidateMods(
  compiled: CompiledCraftRules,
  item: CraftItemState,
  query: CandidatePoolQuery = {},
): CandidatePoolResult {
  const base = compiled.baseById.get(item.baseId);
  if (!base) return { candidates: [], totalWeight: 0, bestTier: null, worstTier: null };

  const effectiveRarity = query.targetRarity ?? item.rarity;
  const limits = getAffixLimits(base, effectiveRarity, item, compiled);
  const socketedExtraTags = getSocketedExtraTags(compiled, item);
  const activeMods = query.ignoringModUids
    ? item.mods.filter((m) => !query.ignoringModUids!.has(m.uid))
    : item.mods;

  let prefixes = 0;
  let suffixes = 0;
  const usedFamilies = new Set<string>();
  const usedGroups = new Set<string>();

  for (const m of activeMods) {
    if (m.affixType === "Prefix") prefixes += 1;
    else suffixes += 1;
    const def = compiled.modById.get(m.modId);
    if (def) {
      if (def.group) usedGroups.add(def.group.toLowerCase());
      for (const fam of def.families ?? []) {
        if (fam) usedFamilies.add(fam.toLowerCase());
      }
    }
  }
  for (const l of item.lockedLines) {
    if (l.affixType === "Prefix") prefixes += 1;
    else if (l.affixType === "Suffix") suffixes += 1;
  }
  for (const p of item.pendingDesecration ?? []) {
    if (p.affixType === "Prefix") prefixes += 1;
    else suffixes += 1;
  }

  const hasTotalRoom = prefixes + suffixes < limits.maxTotal;
  const canAddPrefix = hasTotalRoom && prefixes < limits.maxPrefixes && (!query.side || query.side === "Prefix");
  const canAddSuffix = hasTotalRoom && suffixes < limits.maxSuffixes && (!query.side || query.side === "Suffix");
  if (!canAddPrefix && !canAddSuffix) {
    return { candidates: [], totalWeight: 0, bestTier: null, worstTier: null };
  }

  const pool = domainPoolForBase(compiled, base);
  const minLvl = Math.max(1, query.minModLevel ?? 1);
  const reqTag = query.requiredTag?.toLowerCase() ?? null;

  const candidates: CandidateModEntry[] = [];
  let totalWeight = 0;
  let bestTier: number | null = null;
  let worstTier: number | null = null;

  for (const mod of pool) {
    if (mod.essenceOnly && !query.includeEssenceOnly) continue;
    if (mod.affixType === "Prefix" && !canAddPrefix) continue;
    if (mod.affixType === "Suffix" && !canAddSuffix) continue;
    if (mod.level > item.itemLevel || mod.level < minLvl) continue;
    if (query.excludeModIds?.has(mod.id)) continue;
    if (mod.group && usedGroups.has(mod.group.toLowerCase())) continue;
    if (mod.families?.some((f) => f && usedFamilies.has(f.toLowerCase()))) continue;
    if (reqTag && !mod.tags.some((t) => t.toLowerCase() === reqTag)) continue;

    const weight = resolveModSpawnWeight(mod, base, socketedExtraTags);
    if (weight <= 0) continue;

    candidates.push({ mod, weight });
    totalWeight += weight;
    const localTier = resolveBaseModTier(compiled, base, mod, socketedExtraTags).tier;
    if (typeof localTier === "number") {
      bestTier = bestTier === null ? localTier : Math.min(bestTier, localTier);
      worstTier = worstTier === null ? localTier : Math.max(worstTier, localTier);
    }
  }

  return { candidates, totalWeight, bestTier, worstTier };
}

/** 훼손(영혼의 우물) 공개 시 등장 가능한 혼합 후보 풀(일반 도메인 + 훼손 전용 도메인)을 계산한다 */
export function getDesecrationCandidateMods(
  compiled: CompiledCraftRules,
  item: CraftItemState,
  opts: {
    side?: CraftAffixSide;
    minModLevel?: number;
    extraTags?: readonly string[];
    factionTag?: "ulaman_mod" | "amanamu_mod" | "kurgal_mod" | null;
    excludeModIds?: ReadonlySet<string>;
    ignoringModUids?: ReadonlySet<string>;
  } = {},
): CandidatePoolResult {
  const base = compiled.baseById.get(item.baseId);
  if (!base) return { candidates: [], totalWeight: 0, bestTier: null, worstTier: null };

  const activeMods = opts.ignoringModUids
    ? item.mods.filter((m) => !opts.ignoringModUids!.has(m.uid))
    : item.mods;

  const usedFamilies = new Set<string>();
  const usedGroups = new Set<string>();
  for (const m of activeMods) {
    const def = compiled.modById.get(m.modId);
    if (def) {
      if (def.group) usedGroups.add(def.group.toLowerCase());
      for (const fam of def.families ?? []) {
        if (fam) usedFamilies.add(fam.toLowerCase());
      }
    }
  }

  const normalPool = domainPoolForBase(compiled, base);
  const desecPool = compiled.modsByDomain.get("desecrated") ?? [];
  const combinedPool = [...desecPool, ...normalPool];
  const minLvl = Math.max(1, opts.minModLevel ?? 1);
  const factionKey = opts.factionTag?.toLowerCase() ?? null;
  const socketedExtraTags = getSocketedExtraTags(compiled, item);
  const mergedExtraTags =
    socketedExtraTags.length > 0
      ? [...socketedExtraTags, ...(opts.extraTags ?? [])]
      : opts.extraTags;

  const candidates: CandidateModEntry[] = [];
  let totalWeight = 0;
  let bestTier: number | null = null;
  let worstTier: number | null = null;
  const seenIds = new Set<string>();

  for (const mod of combinedPool) {
    if (seenIds.has(mod.id)) continue;
    seenIds.add(mod.id);
    if (mod.essenceOnly) continue;
    if (opts.side && mod.affixType !== opts.side) continue;
    if (mod.level > item.itemLevel || mod.level < minLvl) continue;
    if (opts.excludeModIds?.has(mod.id)) continue;
    if (mod.group && usedGroups.has(mod.group.toLowerCase())) continue;
    if (mod.families?.some((f) => f && usedFamilies.has(f.toLowerCase()))) continue;
    if (factionKey) {
      const matchesFaction =
        mod.domain === "desecrated" &&
        (mod.tags.some((t) => t.toLowerCase() === factionKey) ||
          mod.spawnWeights.some(([t, w]) => w > 0 && t.toLowerCase() === factionKey));
      if (!matchesFaction) continue;
    }

    const weight = resolveModSpawnWeight(mod, base, mergedExtraTags);
    if (weight <= 0) continue;

    candidates.push({ mod, weight });
    totalWeight += weight;
    const localTier = resolveBaseModTier(compiled, base, mod, mergedExtraTags).tier;
    if (typeof localTier === "number") {
      bestTier = bestTier === null ? localTier : Math.min(bestTier, localTier);
      worstTier = worstTier === null ? localTier : Math.max(worstTier, localTier);
    }
  }

  return { candidates, totalWeight, bestTier, worstTier };
}

/** 영혼의 우물 3지선다 선택지를 서로 다른 어픽스 그룹으로 추첨한다 */
function rollDesecrationChoices(
  compiled: CompiledCraftRules,
  item: CraftItemState,
  slotOpts: {
    side: CraftAffixSide;
    minModLevel: number;
    extraTags: readonly string[];
    factionTag: "ulaman_mod" | "amanamu_mod" | "kurgal_mod" | null;
    excludeModIds?: ReadonlySet<string>;
  },
  prngState: PrngState,
): [CraftDesecrationChoice[], PrngState] {
  let cur = prngState;
  const pickedMods: CraftModDef[] = [];
  const usedGroups = new Set<string>();
  const usedIds = new Set<string>(slotOpts.excludeModIds ?? []);

  const drawFrom = (entries: CandidateModEntry[]): CraftModDef | null => {
    const avail = entries.filter(
      (c) =>
        !usedIds.has(c.mod.id) &&
        (!c.mod.group || !usedGroups.has(c.mod.group.toLowerCase())),
    );
    if (avail.length === 0) return null;
    const [picked, nextP] = pickWeighted(cur, avail, (c) => c.weight);
    cur = nextP;
    if (!picked) return null;
    usedIds.add(picked.mod.id);
    if (picked.mod.group) usedGroups.add(picked.mod.group.toLowerCase());
    pickedMods.push(picked.mod);
    return picked.mod;
  };

  const fullPool = getDesecrationCandidateMods(compiled, item, {
    side: slotOpts.side,
    minModLevel: slotOpts.minModLevel,
    extraTags: slotOpts.extraTags,
    excludeModIds: slotOpts.excludeModIds,
  }).candidates;

  // 1) 리치 계열 징조(군주/군왕/검은 피)가 활성화되면 해당 계열 전용 속성을 최우선으로 채운다.
  if (slotOpts.factionTag) {
    const factionPool = getDesecrationCandidateMods(compiled, item, {
      side: slotOpts.side,
      minModLevel: slotOpts.minModLevel,
      extraTags: slotOpts.extraTags,
      factionTag: slotOpts.factionTag,
      excludeModIds: slotOpts.excludeModIds,
    }).candidates;
    while (pickedMods.length < 3) {
      if (!drawFrom(factionPool)) break;
    }
  } else {
    // 2) 뒤바뀐 빗장뼈(breach_desecration) 사용 시 별세계 속성 최소 1종을 우선 제시한다.
    const wantsBreach = slotOpts.extraTags.some((t) => t.toLowerCase() === "breach_desecration");
    if (wantsBreach) {
      const breachPool = fullPool.filter((c) => getDesecratedModFaction(c.mod) === "breach");
      drawFrom(breachPool);
    }
    // 3) 심연 전용(domain === 'desecrated') 속성이 있는 부위라면 최소 1종 이상 훼손 전용 후보를 포함시켜 영혼의 우물 체감을 재현한다.
    const abyssExclusivePool = fullPool.filter((c) => c.mod.domain === "desecrated");
    if (pickedMods.length < 3) {
      drawFrom(abyssExclusivePool);
    }
  }

  // 4) 나머지 칸을 전체 혼합 풀에서 서로 다른 그룹으로 채워 3지선다를 완성한다.
  while (pickedMods.length < 3) {
    if (!drawFrom(fullPool)) break;
  }

  // 5) 제외 목록(심연의 메아리 리롤) 때문에 3개 미만이면 이전 후보도 허용해 3개를 맞춘다.
  if (pickedMods.length < 3 && slotOpts.excludeModIds && slotOpts.excludeModIds.size > 0) {
    const fallbackPool = getDesecrationCandidateMods(compiled, item, {
      side: slotOpts.side,
      minModLevel: slotOpts.minModLevel,
      extraTags: slotOpts.extraTags,
    }).candidates;
    while (pickedMods.length < 3) {
      const avail = fallbackPool.filter(
        (c) =>
          !pickedMods.some((m) => m.id === c.mod.id) &&
          (!c.mod.group || !usedGroups.has(c.mod.group.toLowerCase())),
      );
      if (avail.length === 0) break;
      const [picked, nextP] = pickWeighted(cur, avail, (c) => c.weight);
      cur = nextP;
      if (!picked) break;
      if (picked.mod.group) usedGroups.add(picked.mod.group.toLowerCase());
      pickedMods.push(picked.mod);
    }
  }

  // 6) 위치 편향을 없애기 위해 PRNG로 3개 선택지 순서를 섞는다.
  for (let i = pickedMods.length - 1; i > 0; i -= 1) {
    let j = 0;
    [j, cur] = nextInt(cur, 0, i);
    const tmp = pickedMods[i];
    pickedMods[i] = pickedMods[j];
    pickedMods[j] = tmp;
  }

  const choices: CraftDesecrationChoice[] = [];
  for (const mod of pickedMods) {
    let vals: number[][];
    [vals, cur] = rollLineSpecs(mod.lines, cur, mod.stats);
    choices.push({
      modId: mod.id,
      affixType: mod.affixType,
      values: vals,
      faction: getDesecratedModFaction(mod),
      isAbyssExclusive: mod.domain === "desecrated",
    });
  }

  return [choices, cur];
}

export function findRemovableMods(
  compiled: CompiledCraftRules,
  item: CraftItemState,
  opts: {
    side?: CraftAffixSide;
    lowestLevelOnly?: boolean;
    desecratedOnly?: boolean;
  } = {},
): CraftRolledMod[] {
  const eligible = item.mods.filter((m) => {
    if (m.fractured) return false;
    if (opts.side && m.affixType !== opts.side) return false;
    if (opts.desecratedOnly) {
      const def = compiled.modById.get(m.modId);
      if (!m.desecrated && def?.domain !== "desecrated") return false;
    }
    return true;
  });

  if (!opts.lowestLevelOnly || eligible.length <= 1) {
    return eligible;
  }

  let minLevel = Number.POSITIVE_INFINITY;
  for (const m of eligible) {
    const lvl = compiled.modById.get(m.modId)?.level ?? 999;
    if (lvl < minLevel) minLevel = lvl;
  }
  return eligible.filter((m) => (compiled.modById.get(m.modId)?.level ?? 999) === minLevel);
}

/** 징조 토글 시 배타 방향 징조를 자동 해제한 새 무장 배열을 반환한다 */
export function toggleArmedOmen(
  compiled: CompiledCraftRules,
  currentArmed: readonly string[],
  omenId: string,
): string[] {
  if (currentArmed.includes(omenId)) {
    return currentArmed.filter((id) => id !== omenId);
  }
  const target = compiled.omenById.get(omenId);
  if (!target) return [...currentArmed];

  const conflictGroup = EXCLUSIVE_OMEN_EFFECT_GROUPS.find((grp) => grp.has(target.effect));
  const filtered = currentArmed.filter((id) => {
    if (!conflictGroup) return true;
    const other = compiled.omenById.get(id);
    return !other || !conflictGroup.has(other.effect);
  });
  return [...filtered, omenId];
}

function matchingArmedOmensForTarget(
  compiled: CompiledCraftRules,
  armedOmenIds: readonly string[],
  targetId: string,
  targetKind?: string,
): CraftOmenDef[] {
  const out: CraftOmenDef[] = [];
  for (const id of armedOmenIds) {
    const omen = compiled.omenById.get(id);
    if (!omen) continue;
    if (
      omen.appliesTo.includes(targetId) ||
      (targetKind && omen.appliesTo.includes(targetKind))
    ) {
      out.push(omen);
    }
  }
  return out;
}

function rollAndAppendMod(
  item: CraftItemState,
  mod: CraftModDef,
  prngState: PrngState,
): [CraftItemState, CraftRolledMod, PrngState] {
  const [vals, nextPrng] = rollLineSpecs(mod.lines, prngState, mod.stats);
  const rolled: CraftRolledMod = {
    uid: `m${item.nextUid}`,
    modId: mod.id,
    affixType: mod.affixType,
    values: vals,
    fractured: false,
    desecrated: mod.domain === "desecrated",
  };
  const nextItem: CraftItemState = {
    ...item,
    mods: [...item.mods, rolled],
    nextUid: item.nextUid + 1,
  };
  return [nextItem, rolled, nextPrng];
}

function resolveSocketSlotCategory(base: CraftBaseDef): string[] {
  const ic = base.itemClass.toLowerCase();
  const sg = base.slotGroup.toLowerCase();
  const keys: string[] = [ic];
  if (sg === "body") keys.push("body armour", "armour");
  else if (["helmet", "gloves", "boots"].includes(sg)) keys.push(sg, "armour");
  else if (sg === "offhand") {
    if (ic.includes("buckler")) keys.push("buckler", "shield", "armour");
    else if (ic.includes("shield")) keys.push("shield", "armour");
    else if (ic.includes("focus")) keys.push("focus", "armour");
    else if (ic.includes("quiver")) keys.push("quiver");
  } else if (
    sg === "weapon" ||
    ["bow", "crossbow", "wand", "sceptre", "staff", "quarterstaff", "spear", "flail", "dagger", "claw", "talisman"].some(
      (w) => ic.includes(w) || ic.includes("sword") || ic.includes("axe") || ic.includes("mace"),
    )
  ) {
    if (ic.includes("wand") || (ic.includes("staff") && !ic.includes("quarter")) || ic.includes("sceptre")) {
      keys.push("caster");
    } else {
      if (ic.includes("sword")) keys.push("sword");
      keys.push("weapon");
    }
  }
  return [...new Set(keys)];
}

/** 베이스 장비의 공식 augmentTypes에 정확히 일치하는 룬/영혼 핵 슬롯 효과 블록만 반환한다 */
export function resolveSocketableEntriesForBase(
  socketable: CraftSocketableDef,
  base: CraftBaseDef,
): CraftSocketableStatLines[] {
  const entries = Object.entries(socketable.statsBySlot ?? {});
  if (entries.length === 0) return [];

  // 장신구 장착 불가 룬은 반지·목걸이·허리띠에 절대 매칭하지 않는다.
  const sg = base.slotGroup.toLowerCase();
  if (
    socketable.canSocketInJewellery === false &&
    (sg === "ring" || sg === "amulet" || sg === "belt")
  ) {
    return [];
  }

  const matched: CraftSocketableStatLines[] = [];
  const seenKeys = new Set<string>();
  const pushKey = (targetKey: string) => {
    const lower = targetKey.toLowerCase();
    if (seenKeys.has(lower)) return;
    const hit = entries.find(([k]) => k.toLowerCase() === lower);
    if (hit) {
      seenKeys.add(lower);
      matched.push(hit[1]);
    }
  };

  if (base.augmentTypes && base.augmentTypes.length > 0) {
    for (const augKey of base.augmentTypes) {
      pushKey(augKey);
    }
    // 한손 검/양손 검은 공식 SoulCoreStatCategories의 'sword' 카테고리(예: 칼날의 고대 룬)도 허용한다.
    if (base.itemClass.toLowerCase().includes("sword")) {
      pushKey("sword");
    }
    return matched;
  }

  for (const key of resolveSocketSlotCategory(base)) {
    pushKey(key);
  }
  return matched;
}

export function resolveSocketableLinesForBase(
  socketable: CraftSocketableDef,
  base: CraftBaseDef,
  lang: LocaleId,
): string[] {
  const matched = resolveSocketableEntriesForBase(socketable, base);
  if (matched.length === 0) return [];
  const combined: string[] = [];
  for (const found of matched) {
    const lines =
      lang === "ko" && found.ko?.length
        ? found.ko
        : lang === "ja" && found.ja?.length
          ? found.ja
          : found.en;
    for (const line of lines) {
      if (!combined.includes(line)) combined.push(line);
    }
  }
  return combined;
}

const EMPTY_DIFF: CraftModDiffSummary = {
  addedModUids: [],
  removedModNames: [],
  rerolledModUids: [],
};

/** 실행 전과 완전히 동일한 조건으로 사용 가능 여부·징조 발동·휘틀링 제거 대상·히네코라 결과를 평가한다 */
export function evaluateCraftActionPreview(
  compiled: CompiledCraftRules,
  item: CraftItemState,
  action: CraftAction,
  armedOmenIds: readonly string[],
  prngState: PrngState,
): CraftActionPreview {
  if (action.type === "reset_normal" || action.type === "set_ilvl" || action.type === "set_quality") {
    return {
      canApply: true,
      triggeredOmens: [],
      victimModUids: [],
      candidateCount: 0,
      bestTier: null,
      worstTier: null,
    };
  }

  // 영혼의 우물(3지선다 공개 / 심연의 메아리 재굴림)은 부패의 징조로 타락된 아이템에서도 수행할 수 있다.
  if (action.type === "reveal_desecration") {
    const slot = (item.pendingDesecration ?? []).find((p) => p.uid === action.slotUid);
    if (!slot || action.choiceIndex < 0 || action.choiceIndex >= slot.choices.length) {
      return {
        canApply: false,
        reasonKo: "선택할 미공개 훼손 속성이 없습니다.",
        reasonEn: "No unrevealed desecrated modifier choice found.",
        triggeredOmens: [],
        victimModUids: [],
        candidateCount: 0,
        bestTier: null,
        worstTier: null,
      };
    }
    return {
      canApply: true,
      triggeredOmens: [],
      victimModUids: [],
      candidateCount: slot.choices.length,
      bestTier: null,
      worstTier: null,
    };
  }

  if (action.type === "reroll_desecration") {
    const slot = (item.pendingDesecration ?? []).find((p) => p.uid === action.slotUid);
    if (!slot) {
      return {
        canApply: false,
        reasonKo: "다시 굴릴 미공개 훼손 속성이 없습니다.",
        reasonEn: "No unrevealed desecrated modifier found.",
        triggeredOmens: [],
        victimModUids: [],
        candidateCount: 0,
        bestTier: null,
        worstTier: null,
      };
    }
    if (slot.rerolledWithEcho) {
      return {
        canApply: false,
        reasonKo: "이 훼손 슬롯은 이미 심연의 메아리로 1회 다시 굴렸습니다.",
        reasonEn: "This desecrated reveal was already rerolled once with Abyssal Echoes.",
        triggeredOmens: [],
        victimModUids: [],
        candidateCount: 0,
        bestTier: null,
        worstTier: null,
      };
    }
    const echoOmen = armedOmenIds
      .map((id) => compiled.omenById.get(id))
      .find((o): o is CraftOmenDef => Boolean(o && o.effect === "abyssal_echoes"));
    if (!echoOmen) {
      return {
        canApply: false,
        reasonKo: "심연의 메아리의 징조를 적용한 상태에서만 3지선다를 다시 굴릴 수 있습니다.",
        reasonEn: "Enable Omen of Abyssal Echoes to reroll Well of Souls choices once.",
        triggeredOmens: [],
        victimModUids: [],
        candidateCount: 0,
        bestTier: null,
        worstTier: null,
      };
    }
    return {
      canApply: true,
      triggeredOmens: [echoOmen],
      victimModUids: [],
      candidateCount: 3,
      bestTier: null,
      worstTier: null,
    };
  }

  if (item.corrupted) {
    return {
      canApply: false,
      reasonKo: "타락한 아이템에는 화폐를 사용할 수 없습니다.",
      reasonEn: "Cannot modify a Corrupted item.",
      triggeredOmens: [],
      victimModUids: [],
      candidateCount: 0,
      bestTier: null,
      worstTier: null,
    };
  }

  const base = compiled.baseById.get(item.baseId);
  if (!base) {
    return {
      canApply: false,
      reasonKo: "알 수 없는 베이스 아이템입니다.",
      reasonEn: "Unknown item base.",
      triggeredOmens: [],
      victimModUids: [],
      candidateCount: 0,
      bestTier: null,
      worstTier: null,
    };
  }

  let victimModUids: string[] = [];
  let candidateCount = 0;
  let bestTier: number | null = null;
  let worstTier: number | null = null;
  let triggeredOmens: CraftOmenDef[] = [];

  if (action.type === "currency") {
    const cur = compiled.currencyById.get(action.currencyId);
    if (!cur) {
      return {
        canApply: false,
        reasonKo: "지원하지 않는 화폐입니다.",
        reasonEn: "Unsupported currency.",
        triggeredOmens: [],
        victimModUids: [],
        candidateCount: 0,
        bestTier: null,
        worstTier: null,
      };
    }

    const matchingOmens = matchingArmedOmensForTarget(compiled, armedOmenIds, cur.id, cur.kind);
    const hasEffect = (ef: CraftOmenEffect) => matchingOmens.find((o) => o.effect === ef);

    if (cur.kind === "chaos") {
      if (item.rarity !== "RARE") {
        return {
          canApply: false,
          reasonKo: "혼돈의 오브는 희귀 아이템에만 사용할 수 있습니다.",
          reasonEn: "Chaos Orb requires a Rare item.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      const whittle = hasEffect("remove_lowest_level");
      const sinErase = hasEffect("sinistral_erasure");
      const dexErase = hasEffect("dextral_erasure");
      const side = sinErase ? "Prefix" : dexErase ? "Suffix" : undefined;
      const removable = findRemovableMods(compiled, item, {
        side,
        lowestLevelOnly: Boolean(whittle),
      });
      if (removable.length === 0) {
        return {
          canApply: false,
          reasonKo: side
            ? `제거 가능한 ${side === "Prefix" ? "접두어" : "접미어"}가 없습니다.`
            : "제거 가능한 비골절 속성이 없습니다.",
          reasonEn: "No removable non-fractured modifiers.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      if (whittle) triggeredOmens.push(whittle);
      if (sinErase) triggeredOmens.push(sinErase);
      else if (dexErase) triggeredOmens.push(dexErase);
      if (whittle || removable.length === 1) {
        victimModUids = removable.map((m) => m.uid);
      }
      // 제거되는 옵션 1개를 비웠을 때 새로 붙을 수 있는 후보 풀 확인
      const sampleVictim = new Set([removable[0].uid]);
      const pool = getEligibleCandidateMods(compiled, item, {
        minModLevel: cur.minModLevel,
        excludeModIds: new Set([removable[0].modId]),
        ignoringModUids: sampleVictim,
      });
      if (pool.candidates.length === 0) {
        return {
          canApply: false,
          reasonKo: `아이템 레벨(${item.itemLevel})에서 최소 모드 레벨(${cur.minModLevel}) 이상 부여 가능한 후보가 없습니다.`,
          reasonEn: `No eligible modifiers at min level ${cur.minModLevel} for iLvl ${item.itemLevel}.`,
          triggeredOmens: [],
          victimModUids,
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      candidateCount = pool.candidates.length;
      bestTier = pool.bestTier;
      worstTier = pool.worstTier;
    } else if (cur.kind === "exalt") {
      if (item.rarity !== "RARE") {
        return {
          canApply: false,
          reasonKo: "엑잘티드 오브는 희귀 아이템에만 사용할 수 있습니다.",
          reasonEn: "Exalted Orb requires a Rare item.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      const sinEx = hasEffect("sinistral_exalt");
      const dexEx = hasEffect("dextral_exalt");
      const grEx = hasEffect("greater_exalt");
      const side = sinEx ? "Prefix" : dexEx ? "Suffix" : undefined;
      const pool = getEligibleCandidateMods(compiled, item, {
        side,
        minModLevel: cur.minModLevel,
      });
      if (pool.candidates.length === 0) {
        return {
          canApply: false,
          reasonKo: side
            ? `빈 ${side === "Prefix" ? "접두어" : "접미어"} 슬롯 또는 조건에 맞는 후보가 없습니다.`
            : "더 이상 추가할 수 있는 속성 슬롯이나 레벨 조건 후보가 없습니다.",
          reasonEn: "No open affix slots or eligible modifiers.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      if (sinEx) triggeredOmens.push(sinEx);
      else if (dexEx) triggeredOmens.push(dexEx);
      if (grEx) triggeredOmens.push(grEx);
      candidateCount = pool.candidates.length;
      bestTier = pool.bestTier;
      worstTier = pool.worstTier;
    } else if (cur.kind === "transmute") {
      if (item.rarity !== "NORMAL" || !base.allowedRarities.includes("MAGIC")) {
        return {
          canApply: false,
          reasonKo: "진화의 오브는 일반(Normal) 아이템에만 사용할 수 있습니다.",
          reasonEn: "Requires a Normal item.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      const pool = getEligibleCandidateMods(compiled, item, {
        targetRarity: "MAGIC",
        minModLevel: cur.minModLevel,
      });
      if (pool.candidates.length === 0) {
        return {
          canApply: false,
          reasonKo: `아이템 레벨(${item.itemLevel})에서 최소 레벨(${cur.minModLevel}) 이상 후보가 없습니다.`,
          reasonEn: `No eligible modifiers at min level ${cur.minModLevel}.`,
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      candidateCount = pool.candidates.length;
      bestTier = pool.bestTier;
      worstTier = pool.worstTier;
    } else if (cur.kind === "augment") {
      if (item.rarity !== "MAGIC") {
        return {
          canApply: false,
          reasonKo: "확장의 오브는 마법(Magic) 아이템에만 사용할 수 있습니다.",
          reasonEn: "Requires a Magic item.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      const pool = getEligibleCandidateMods(compiled, item, {
        minModLevel: cur.minModLevel,
      });
      if (pool.candidates.length === 0) {
        return {
          canApply: false,
          reasonKo: "빈 마법 속성 슬롯이나 레벨 조건에 맞는 후보가 없습니다.",
          reasonEn: "Magic item already has full affixes or no eligible mods.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      candidateCount = pool.candidates.length;
      bestTier = pool.bestTier;
      worstTier = pool.worstTier;
    } else if (cur.kind === "regal") {
      if (item.rarity !== "MAGIC" || !base.allowedRarities.includes("RARE")) {
        return {
          canApply: false,
          reasonKo: "제왕의 오브는 희귀 승급이 가능한 마법 아이템에만 사용할 수 있습니다.",
          reasonEn: "Requires a Magic item that can become Rare.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      const sinCor = hasEffect("sinistral_coronation");
      const dexCor = hasEffect("dextral_coronation");
      const side = sinCor ? "Prefix" : dexCor ? "Suffix" : undefined;
      const pool = getEligibleCandidateMods(compiled, item, {
        targetRarity: "RARE",
        side,
        minModLevel: cur.minModLevel,
      });
      if (pool.candidates.length === 0) {
        return {
          canApply: false,
          reasonKo: `아이템 레벨(${item.itemLevel})에서 조건에 맞는 후보가 없습니다.`,
          reasonEn: "No eligible modifiers for Regal Orb.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      if (sinCor) triggeredOmens.push(sinCor);
      else if (dexCor) triggeredOmens.push(dexCor);
      candidateCount = pool.candidates.length;
      bestTier = pool.bestTier;
      worstTier = pool.worstTier;
    } else if (cur.kind === "alchemy") {
      if (item.rarity !== "NORMAL" || !base.allowedRarities.includes("RARE")) {
        return {
          canApply: false,
          reasonKo: "연금술의 오브는 희귀 승급이 가능한 일반 아이템에만 사용할 수 있습니다.",
          reasonEn: "Alchemy Orb requires a Normal item that can become Rare.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      const sinAlch = hasEffect("sinistral_alchemy");
      const dexAlch = hasEffect("dextral_alchemy");
      const pool = getEligibleCandidateMods(compiled, item, { targetRarity: "RARE" });
      if (pool.candidates.length === 0) {
        return {
          canApply: false,
          reasonKo: "부여 가능한 희귀 속성 후보가 없습니다.",
          reasonEn: "No eligible modifiers.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      if (sinAlch) triggeredOmens.push(sinAlch);
      else if (dexAlch) triggeredOmens.push(dexAlch);
      candidateCount = pool.candidates.length;
      bestTier = pool.bestTier;
      worstTier = pool.worstTier;
    } else if (cur.kind === "annul") {
      if (item.rarity === "NORMAL") {
        return {
          canApply: false,
          reasonKo: "소멸의 오브는 마법 또는 희귀 아이템에만 사용할 수 있습니다.",
          reasonEn: "Orb of Annulment requires a Magic or Rare item.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      const light = hasEffect("remove_desecrated");
      const sinAnn = hasEffect("sinistral_annul");
      const dexAnn = hasEffect("dextral_annul");
      const grAnn = hasEffect("greater_annul");
      const side = sinAnn ? "Prefix" : dexAnn ? "Suffix" : undefined;
      const removable = findRemovableMods(compiled, item, {
        side,
        desecratedOnly: Boolean(light),
      });
      const removablePending = light
        ? (item.pendingDesecration ?? []).filter((p) => !side || p.affixType === side)
        : [];
      if (removable.length === 0 && removablePending.length === 0) {
        return {
          canApply: false,
          reasonKo: light
            ? "제거할 훼손 속성이 없습니다."
            : side
              ? `제거 가능한 ${side === "Prefix" ? "접두어" : "접미어"}가 없습니다.`
              : "제거 가능한 비골절 속성이 없습니다.",
          reasonEn: "No removable modifiers match the condition.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      if (light) triggeredOmens.push(light);
      if (sinAnn) triggeredOmens.push(sinAnn);
      else if (dexAnn) triggeredOmens.push(dexAnn);
      if (grAnn) triggeredOmens.push(grAnn);
      if (removable.length === 1 || light) {
        victimModUids = removable.map((m) => m.uid);
      }
    } else if (cur.kind === "divine") {
      const blessedOmen = hasEffect("blessed_implicit");
      if (blessedOmen) {
        const hasRollableImp = base.implicits.some((imp) =>
          imp.lines.some((l) => l.ranges.some(([lo, hi]) => hi > lo)),
        );
        if (!hasRollableImp) {
          return {
            canApply: false,
            reasonKo: "수치를 재굴림할 수 있는 고정 속성(암시) 범위가 없습니다.",
            reasonEn: "No rollable implicit ranges.",
            triggeredOmens: [],
            victimModUids: [],
            candidateCount: 0,
            bestTier: null,
            worstTier: null,
          };
        }
        triggeredOmens.push(blessedOmen);
      } else {
        const hasRollable = item.mods.some((m) => {
          if (m.fractured) return false;
          const def = compiled.modById.get(m.modId);
          return def?.lines.some((l) => l.ranges.some(([lo, hi]) => hi > lo));
        });
        if (!hasRollable) {
          return {
            canApply: false,
            reasonKo: "수치를 재굴림할 수 있는 비골절 속성이 없습니다.",
            reasonEn: "No non-fractured modifiers with rollable value ranges.",
            triggeredOmens: [],
            victimModUids: [],
            candidateCount: 0,
            bestTier: null,
            worstTier: null,
          };
        }
      }
    } else if (cur.kind === "blessed") {
      const hasRollableImp = base.implicits.some((imp) =>
        imp.lines.some((l) => l.ranges.some(([lo, hi]) => hi > lo)),
      );
      if (!hasRollableImp) {
        return {
          canApply: false,
          reasonKo: "수치를 재굴림할 고정 속성(암시) 범위가 없습니다.",
          reasonEn: "No rollable implicit modifiers.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
    } else if (cur.kind === "fracture") {
      const hasFracture = item.mods.some((m) => m.fractured) || item.lockedLines.some((l) => l.fractured);
      const nonFractured = item.mods.filter((m) => !m.fractured);
      if (item.rarity !== "RARE" || hasFracture || nonFractured.length < 4) {
        return {
          canApply: false,
          reasonKo: "골절의 오브는 골절되지 않은 속성이 4개 이상인 희귀 아이템에만 사용할 수 있습니다.",
          reasonEn: "Fracturing Orb requires an unfractured Rare item with at least 4 modifiers.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
    } else if (cur.kind === "artificer") {
      if ((base.maxSockets ?? 0) <= 0 || item.sockets >= base.maxSockets) {
        return {
          canApply: false,
          reasonKo:
            (base.maxSockets ?? 0) <= 0
              ? "이 장비 부위에는 룬 소켓을 추가할 수 없습니다."
              : `이미 최대 소켓 수(${base.maxSockets}칸)에 도달했습니다.`,
          reasonEn: "Cannot add more rune sockets to this item.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
    } else if (cur.kind === "hinekora") {
      if (item.hinekoraLocked) {
        return {
          canApply: false,
          reasonKo: "이미 히네코라의 자물쇠가 적용된 상태입니다. 화폐 위에 마우스를 올려 결과를 확인하세요.",
          reasonEn: "Hinekora's Lock is already active on this item.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
    } else if (cur.kind === "desecrate") {
      if (item.rarity !== "RARE") {
        return {
          canApply: false,
          reasonKo: "훼손(심연의 뼈)은 희귀(Rare) 아이템에만 사용할 수 있습니다.",
          reasonEn: "Desecration Bones require a Rare item.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      if (
        cur.usableItemClasses &&
        cur.usableItemClasses.length > 0 &&
        !cur.usableItemClasses.includes(base.itemClass)
      ) {
        return {
          canApply: false,
          reasonKo: `이 뼈는 현재 장비 종류(${base.itemClass})에는 사용할 수 없습니다.`,
          reasonEn: `This Bone cannot be used on ${base.itemClass}.`,
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      if (cur.maxItemLevel && cur.maxItemLevel > 0 && item.itemLevel > cur.maxItemLevel) {
        return {
          canApply: false,
          reasonKo: `갉힌 뼈는 아이템 레벨 ${cur.maxItemLevel} 이하 장비에만 사용할 수 있습니다 (현재 iLvl ${item.itemLevel}).`,
          reasonEn: `Gnawed Bones can only be used on items up to iLvl ${cur.maxItemLevel} (current: ${item.itemLevel}).`,
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      const hasDesecratedAlready =
        item.mods.some((m) => m.desecrated) ||
        item.lockedLines.some((l) => l.desecrated) ||
        (item.pendingDesecration?.length ?? 0) > 0;
      const putrefaction = hasEffect("putrefaction");
      if (hasDesecratedAlready && !putrefaction) {
        return {
          canApply: false,
          reasonKo:
            "이미 훼손된 속성이 존재합니다. 영혼의 우물에서 공개하거나 빛의 징조+소멸로 제거한 뒤 다시 시도하세요.",
          reasonEn: "Item already has a Desecrated modifier (use Omen of Light + Annul to remove it first).",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      const sinNecro = hasEffect("sinistral_necromancy");
      const dexNecro = hasEffect("dextral_necromancy");
      const lichOmen =
        isWeaponOrJewelleryBase(base)
          ? hasEffect("sovereign_ulaman") ??
            hasEffect("liege_amanamu") ??
            hasEffect("blackblooded_kurgal")
          : undefined;
      const side: CraftAffixSide | undefined = putrefaction
        ? undefined
        : sinNecro
          ? "Prefix"
          : dexNecro
            ? "Suffix"
            : undefined;
      const factionTag =
        lichOmen?.effect === "sovereign_ulaman"
          ? "ulaman_mod"
          : lichOmen?.effect === "liege_amanamu"
            ? "amanamu_mod"
            : lichOmen?.effect === "blackblooded_kurgal"
              ? "kurgal_mod"
              : null;

      if (!putrefaction) {
        const limits = getAffixLimits(base, "RARE", item, compiled);
        const counts = countItemAffixes(item);
        const totalFull = counts.prefixes + counts.suffixes >= limits.maxTotal;
        const sideFull =
          totalFull ||
          (side
            ? side === "Prefix"
              ? counts.prefixes >= limits.maxPrefixes
              : counts.suffixes >= limits.maxSuffixes
            : counts.prefixes >= limits.maxPrefixes && counts.suffixes >= limits.maxSuffixes);
        if (sideFull) {
          const removable = findRemovableMods(compiled, item, { side });
          if (removable.length === 0) {
            return {
              canApply: false,
              reasonKo: side
                ? `${side === "Prefix" ? "접두어" : "접미어"} 슬롯이 가득 차 있으며 제거 가능한 비골절 속성이 없습니다.`
                : "속성 슬롯이 가득 차 있으며 제거 가능한 비골절 속성이 없습니다.",
              reasonEn: "Affix slots are full with no removable non-fractured modifier.",
              triggeredOmens: [],
              victimModUids: [],
              candidateCount: 0,
              bestTier: null,
              worstTier: null,
            };
          }
          if (removable.length === 1) {
            victimModUids = [removable[0].uid];
          }
        }
      }

      const extraTags = cur.extraTags ?? [];
      const pool = getDesecrationCandidateMods(compiled, item, {
        side,
        minModLevel: cur.minModLevel,
        extraTags,
        factionTag: null,
        ignoringModUids: putrefaction
          ? new Set(item.mods.filter((m) => !m.fractured).map((m) => m.uid))
          : undefined,
      });
      if (pool.candidates.length === 0) {
        return {
          canApply: false,
          reasonKo: `아이템 레벨(${item.itemLevel})에서 조건에 맞는 훼손 후보 속성이 없습니다.`,
          reasonEn: `No eligible desecration modifiers for iLvl ${item.itemLevel}.`,
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      if (putrefaction) triggeredOmens.push(putrefaction);
      if (!putrefaction) {
        if (sinNecro) triggeredOmens.push(sinNecro);
        else if (dexNecro) triggeredOmens.push(dexNecro);
      }
      if (lichOmen) {
        const lichPool = getDesecrationCandidateMods(compiled, item, {
          side,
          minModLevel: cur.minModLevel,
          extraTags,
          factionTag,
        });
        if (lichPool.candidates.length > 0) {
          triggeredOmens.push(lichOmen);
        }
      }
      candidateCount = pool.candidates.length;
      bestTier = pool.bestTier;
      worstTier = pool.worstTier;
    }
  } else if (action.type === "essence") {
    const ess = compiled.essenceById.get(action.essenceId);
    if (!ess) {
      return {
        canApply: false,
        reasonKo: "지원하지 않는 에센스입니다.",
        reasonEn: "Unsupported essence.",
        triggeredOmens: [],
        victimModUids: [],
        candidateCount: 0,
        bestTier: null,
        worstTier: null,
      };
    }
    const hasExplicitClassMap =
      Object.keys(ess.guaranteedModsByClass ?? {}).length > 0 ||
      Object.keys(ess.outcomesByClass ?? {}).length > 0;
    const guaranteedId =
      ess.guaranteedModsByClass[base.itemClass] ?? ess.guaranteedModsByClass[base.slotGroup];
    const guaranteedMod = guaranteedId ? compiled.modById.get(guaranteedId) : undefined;
    const socketedExtraTags = getSocketedExtraTags(compiled, item);
    const outcomeChoices = (
      ess.outcomesByClass?.[base.itemClass] ??
      ess.outcomesByClass?.[base.slotGroup] ??
      []
    ).filter((c) => {
      const m = compiled.modById.get(c.mod);
      return Boolean(m && (m.essenceOnly || resolveModSpawnWeight(m, base, socketedExtraTags) > 0));
    });
    const canFallbackByTag = !hasExplicitClassMap && Boolean(ess.categoryTag);
    if (!guaranteedMod && outcomeChoices.length === 0 && !canFallbackByTag) {
      return {
        canApply: false,
        reasonKo: "이 장비 종류에는 해당 에센스를 사용할 수 없습니다.",
        reasonEn: "This Essence does not apply to this item class.",
        triggeredOmens: [],
        victimModUids: [],
        candidateCount: 0,
        bestTier: null,
        worstTier: null,
      };
    }

    if (ess.kind === "normal_to_magic") {
      if (item.rarity !== "NORMAL" || !base.allowedRarities.includes("MAGIC")) {
        return {
          canApply: false,
          reasonKo: "이 에센스는 일반 아이템에만 사용할 수 있습니다.",
          reasonEn: "Requires a Normal item.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
    } else if (ess.kind === "magic_to_rare") {
      if (item.rarity !== "MAGIC" || !base.allowedRarities.includes("RARE")) {
        return {
          canApply: false,
          reasonKo: "이 에센스는 마법(Magic) 아이템을 희귀로 승급할 때 사용합니다.",
          reasonEn: "Requires a Magic item that can upgrade to Rare.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      if (guaranteedMod) {
        const hasConflict = item.mods.some((m) => {
          const d = compiled.modById.get(m.modId);
          return (
            d &&
            ((d.group && d.group === guaranteedMod.group) ||
              d.families.some((f) => guaranteedMod.families.includes(f)))
          );
        });
        if (hasConflict) {
          return {
            canApply: false,
            reasonKo: "이미 동일한 계열의 속성이 부여되어 있어 에센스 보장 속성을 추가할 수 없습니다.",
            reasonEn: "Item already has a modifier from the Essence's mod family.",
            triggeredOmens: [],
            victimModUids: [],
            candidateCount: 0,
            bestTier: null,
            worstTier: null,
          };
        }
      }
    } else if (ess.kind === "rare_replace_one") {
      if (item.rarity !== "RARE") {
        return {
          canApply: false,
          reasonKo: "완벽/타락 에센스는 희귀(Rare) 아이템에만 사용할 수 있습니다.",
          reasonEn: "Requires a Rare item.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      const matchingOmens = matchingArmedOmensForTarget(compiled, armedOmenIds, ess.id, "essence");
      const sinCrys = matchingOmens.find((o) => o.effect === "sinistral_crystallisation");
      const dexCrys = matchingOmens.find((o) => o.effect === "dextral_crystallisation");
      const side = sinCrys ? "Prefix" : dexCrys ? "Suffix" : undefined;
      const removable = findRemovableMods(compiled, item, { side });
      if (removable.length === 0) {
        return {
          canApply: false,
          reasonKo: "제거 가능한 비골절 속성이 없습니다.",
          reasonEn: "No removable non-fractured modifiers.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      if (sinCrys) triggeredOmens.push(sinCrys);
      else if (dexCrys) triggeredOmens.push(dexCrys);
    }
    candidateCount = guaranteedMod ? 1 : outcomeChoices.length;
    bestTier = guaranteedMod?.tier ?? null;
    worstTier = guaranteedMod?.tier ?? null;
  } else if (action.type === "socket_rune") {
    if (action.socketIndex < 0 || action.socketIndex >= item.sockets) {
      return {
        canApply: false,
        reasonKo: "먼저 장인의 오브로 룬 소켓을 뚫어야 합니다.",
        reasonEn: "Add a rune socket with an Artificer's Orb first.",
        triggeredOmens: [],
        victimModUids: [],
        candidateCount: 0,
        bestTier: null,
        worstTier: null,
      };
    }
    const existingRuneId = item.runes[action.socketIndex];
    if (existingRuneId) {
      const existingSock = compiled.socketableById.get(existingRuneId);
      if (existingSock?.isSocketBound) {
        return {
          canApply: false,
          reasonKo:
            "소켓 귀속(Socket Bound) 룬은 제거하거나 다른 룬으로 교체할 수 없습니다. (상단 되돌리기·히스토리 분기를 이용하세요)",
          reasonEn:
            "Socket Bound runes cannot be removed or replaced. (Use Undo or History branching)",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
    }
    if (action.socketableId) {
      const sock = compiled.socketableById.get(action.socketableId);
      if (!sock) {
        return {
          canApply: false,
          reasonKo: "알 수 없는 룬/영혼 핵입니다.",
          reasonEn: "Unknown socketable.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      if (resolveSocketableEntriesForBase(sock, base).length === 0) {
        return {
          canApply: false,
          reasonKo: "이 룬/영혼 핵은 현재 장비 부위에는 장착할 수 없습니다.",
          reasonEn: "This rune/soul core cannot be socketed into this item base.",
          triggeredOmens: [],
          victimModUids: [],
          candidateCount: 0,
          bestTier: null,
          worstTier: null,
        };
      }
      const limitCount = typeof sock.limit === "number" ? sock.limit : sock.limit?.count ?? null;
      const rawLimitGroupId = typeof sock.limit === "object" && sock.limit?.id ? sock.limit.id : null;
      // GenericLimit1은 같은 룬 ID 중복만 1개로 제한하고, AncientAugment·AldursLegacyLimit1처럼 명명된 그룹만 타 룬과 공유한다.
      const sharedLimitGroupId =
        rawLimitGroupId && rawLimitGroupId !== "GenericLimit1" ? rawLimitGroupId : null;
      if (limitCount && limitCount > 0) {
        const existingCount = item.runes.filter((r, idx) => {
          if (idx === action.socketIndex || !r) return false;
          if (r === sock.id) return true;
          if (sharedLimitGroupId) {
            const other = compiled.socketableById.get(r);
            const otherGroupId =
              typeof other?.limit === "object" && other.limit?.id && other.limit.id !== "GenericLimit1"
                ? other.limit.id
                : null;
            return otherGroupId === sharedLimitGroupId;
          }
          return false;
        }).length;
        if (existingCount >= limitCount) {
          return {
            canApply: false,
            reasonKo:
              (typeof sock.limit === "object" && sock.limit?.ko) ||
              `이 영혼 핵/룬은 최대 ${limitCount}개까지만 장착할 수 있습니다.`,
            reasonEn:
              (typeof sock.limit === "object" && sock.limit?.en) ||
              `Limited to ${limitCount} socketed copy.`,
            triggeredOmens: [],
            victimModUids: [],
            candidateCount: 0,
            bestTier: null,
            worstTier: null,
          };
        }
      }
    }
  }

  // 히네코라의 자물쇠가 걸려 있으면 PRNG를 전진시키지 않고 실제 다음 결과를 계산해 돌려준다.
  let hinekoraOutcome: CraftActionPreview["hinekoraOutcome"] = null;
  if (
    item.hinekoraLocked &&
    !(action.type === "currency" && compiled.currencyById.get(action.currencyId)?.kind === "hinekora")
  ) {
    const unlockedClone: CraftItemState = { ...item, hinekoraLocked: false };
    const peek = applyCraftAction(compiled, unlockedClone, action, armedOmenIds, prngState, true);
    if (peek.applied) {
      hinekoraOutcome = { nextItem: peek.item, diff: peek.diff };
    }
  }

  return {
    canApply: true,
    triggeredOmens,
    victimModUids,
    candidateCount,
    bestTier,
    worstTier,
    hinekoraOutcome,
  };
}

export function applyCraftAction(
  compiled: CompiledCraftRules,
  item: CraftItemState,
  action: CraftAction,
  armedOmenIds: readonly string[],
  prngState: PrngState,
  skipHinekoraPreview = false,
): CraftApplyResult {
  const base = compiled.baseById.get(item.baseId);
  if (!base) {
    return {
      applied: false,
      reasonKo: "알 수 없는 베이스 아이템입니다.",
      reasonEn: "Unknown base.",
      item,
      armedOmenIds: [...armedOmenIds],
      consumedOmens: [],
      spend: [],
      prngState,
      diff: EMPTY_DIFF,
      omenDepleted: false,
    };
  }

  if (action.type === "reset_normal") {
    const [fresh, nextPrng] = createBlankCraftItem(compiled, base.id, item.itemLevel, prngState);
    return {
      applied: true,
      item: fresh,
      armedOmenIds: [...armedOmenIds],
      consumedOmens: [],
      spend: [],
      prngState: nextPrng,
      diff: EMPTY_DIFF,
      omenDepleted: false,
    };
  }

  if (action.type === "set_ilvl") {
    const clamped = Math.max(1, Math.min(100, Math.max(base.reqLevel || 1, Math.round(action.itemLevel))));
    return {
      applied: true,
      item: { ...item, itemLevel: clamped, hinekoraLocked: false },
      armedOmenIds: [...armedOmenIds],
      consumedOmens: [],
      spend: [],
      prngState,
      diff: EMPTY_DIFF,
      omenDepleted: false,
    };
  }

  if (action.type === "set_quality") {
    const clamped = Math.max(0, Math.min(base.maxQuality || 20, Math.round(action.quality)));
    return {
      applied: true,
      item: { ...item, quality: clamped, hinekoraLocked: false },
      armedOmenIds: [...armedOmenIds],
      consumedOmens: [],
      spend: [],
      prngState,
      diff: EMPTY_DIFF,
      omenDepleted: false,
    };
  }

  const preview = skipHinekoraPreview
    ? evaluateCraftActionPreview(compiled, { ...item, hinekoraLocked: false }, action, armedOmenIds, prngState)
    : evaluateCraftActionPreview(compiled, item, action, armedOmenIds, prngState);

  if (!preview.canApply) {
    return {
      applied: false,
      reasonKo: preview.reasonKo,
      reasonEn: preview.reasonEn,
      item,
      armedOmenIds: [...armedOmenIds],
      consumedOmens: [],
      spend: [],
      prngState,
      diff: EMPTY_DIFF,
      omenDepleted: false,
    };
  }

  let curPrng = prngState;
  let nextItem: CraftItemState = { ...item, hinekoraLocked: false };
  const addedModUids: string[] = [];
  const removedModNames: string[] = [];
  const rerolledModUids: string[] = [];
  let fracturedModUid: string | undefined;
  const spend: CraftSpendEntry[] = [];
  const consumedOmens = preview.triggeredOmens.map((o) => o.id);

  if (action.type === "currency") {
    const cur = compiled.currencyById.get(action.currencyId)!;
    spend.push({ kind: "currency", id: cur.id, count: 1 });
    for (const om of preview.triggeredOmens) {
      spend.push({ kind: "omen", id: om.id, count: 1 });
    }
    const effects = new Set(preview.triggeredOmens.map((o) => o.effect));

    if (cur.kind === "hinekora") {
      nextItem = { ...item, hinekoraLocked: true };
    } else if (cur.kind === "artificer") {
      nextItem = {
        ...nextItem,
        sockets: nextItem.sockets + 1,
        runes: [...nextItem.runes, null],
      };
    } else if (cur.kind === "transmute") {
      nextItem = { ...nextItem, rarity: "MAGIC", name: base.name };
      const pool = getEligibleCandidateMods(compiled, nextItem, { minModLevel: cur.minModLevel });
      const [picked, p1] = pickWeighted(curPrng, pool.candidates, (c) => c.weight);
      curPrng = p1;
      if (picked) {
        let added: CraftRolledMod;
        [nextItem, added, curPrng] = rollAndAppendMod(nextItem, picked.mod, curPrng);
        addedModUids.push(added.uid);
      }
    } else if (cur.kind === "augment") {
      const pool = getEligibleCandidateMods(compiled, nextItem, { minModLevel: cur.minModLevel });
      const [picked, p1] = pickWeighted(curPrng, pool.candidates, (c) => c.weight);
      curPrng = p1;
      if (picked) {
        let added: CraftRolledMod;
        [nextItem, added, curPrng] = rollAndAppendMod(nextItem, picked.mod, curPrng);
        addedModUids.push(added.uid);
      }
    } else if (cur.kind === "regal") {
      let rareName = nextItem.name;
      if (rareName === base.name) {
        [rareName, curPrng] = rollRareName(curPrng);
      }
      nextItem = { ...nextItem, rarity: "RARE", name: rareName };
      const side = effects.has("sinistral_coronation")
        ? "Prefix"
        : effects.has("dextral_coronation")
          ? "Suffix"
          : undefined;
      const pool = getEligibleCandidateMods(compiled, nextItem, {
        side,
        minModLevel: cur.minModLevel,
      });
      const [picked, p1] = pickWeighted(curPrng, pool.candidates, (c) => c.weight);
      curPrng = p1;
      if (picked) {
        let added: CraftRolledMod;
        [nextItem, added, curPrng] = rollAndAppendMod(nextItem, picked.mod, curPrng);
        addedModUids.push(added.uid);
      }
    } else if (cur.kind === "alchemy") {
      let rareName: string;
      [rareName, curPrng] = rollRareName(curPrng);
      nextItem = { ...nextItem, rarity: "RARE", name: rareName, mods: [] };
      const limits = getAffixLimits(base, "RARE", nextItem, compiled);
      const targetTotal = Math.min(4, limits.maxTotal);
      const forcedSide: CraftAffixSide | null = effects.has("sinistral_alchemy")
        ? "Prefix"
        : effects.has("dextral_alchemy")
          ? "Suffix"
          : null;
      const forcedGoal = forcedSide === "Prefix" ? limits.maxPrefixes : forcedSide === "Suffix" ? limits.maxSuffixes : 0;

      for (let step = 0; step < targetTotal; step += 1) {
        const wantForced = forcedSide && step < forcedGoal;
        let pool = getEligibleCandidateMods(compiled, nextItem, {
          side: wantForced ? forcedSide : undefined,
        });
        if (pool.candidates.length === 0 && wantForced) {
          pool = getEligibleCandidateMods(compiled, nextItem);
        }
        if (pool.candidates.length === 0) break;
        const [picked, pNext] = pickWeighted(curPrng, pool.candidates, (c) => c.weight);
        curPrng = pNext;
        if (!picked) break;
        let added: CraftRolledMod;
        [nextItem, added, curPrng] = rollAndAppendMod(nextItem, picked.mod, curPrng);
        addedModUids.push(added.uid);
      }
    } else if (cur.kind === "exalt") {
      const side = effects.has("sinistral_exalt")
        ? "Prefix"
        : effects.has("dextral_exalt")
          ? "Suffix"
          : undefined;
      const countToAdd = effects.has("greater_exalt") ? 2 : 1;
      for (let i = 0; i < countToAdd; i += 1) {
        const pool = getEligibleCandidateMods(compiled, nextItem, {
          side,
          minModLevel: cur.minModLevel,
        });
        if (pool.candidates.length === 0) break;
        const [picked, pNext] = pickWeighted(curPrng, pool.candidates, (c) => c.weight);
        curPrng = pNext;
        if (!picked) break;
        let added: CraftRolledMod;
        [nextItem, added, curPrng] = rollAndAppendMod(nextItem, picked.mod, curPrng);
        addedModUids.push(added.uid);
      }
    } else if (cur.kind === "chaos") {
      // PoE 2 규칙: 조건에 맞는 비골절 속성 1개를 먼저 제거한 뒤 새로운 속성 1개를 추가한다.
      const side = effects.has("sinistral_erasure")
        ? "Prefix"
        : effects.has("dextral_erasure")
          ? "Suffix"
          : undefined;
      const removable = findRemovableMods(compiled, nextItem, {
        side,
        lowestLevelOnly: effects.has("remove_lowest_level"),
      });
      let victimIdx = 0;
      [victimIdx, curPrng] = nextInt(curPrng, 0, removable.length - 1);
      const victim = removable[victimIdx];
      const victimDef = compiled.modById.get(victim.modId);
      removedModNames.push(victimDef?.nameKo || victimDef?.name || victim.modId);

      nextItem = {
        ...nextItem,
        mods: nextItem.mods.filter((m) => m.uid !== victim.uid),
      };

      let pool = getEligibleCandidateMods(compiled, nextItem, {
        minModLevel: cur.minModLevel,
        excludeModIds: new Set([victim.modId]),
      });
      if (pool.candidates.length === 0) {
        pool = getEligibleCandidateMods(compiled, nextItem, { minModLevel: cur.minModLevel });
      }
      const [picked, pNext] = pickWeighted(curPrng, pool.candidates, (c) => c.weight);
      curPrng = pNext;
      if (picked) {
        let added: CraftRolledMod;
        [nextItem, added, curPrng] = rollAndAppendMod(nextItem, picked.mod, curPrng);
        addedModUids.push(added.uid);
      }
    } else if (cur.kind === "annul") {
      const side = effects.has("sinistral_annul")
        ? "Prefix"
        : effects.has("dextral_annul")
          ? "Suffix"
          : undefined;
      const desecratedOnly = effects.has("remove_desecrated");
      const countToRemove = effects.has("greater_annul") ? 2 : 1;
      for (let i = 0; i < countToRemove; i += 1) {
        const removable = findRemovableMods(compiled, nextItem, { side, desecratedOnly });
        const removablePending = desecratedOnly
          ? (nextItem.pendingDesecration ?? []).filter((p) => !side || p.affixType === side)
          : [];
        if (removable.length === 0 && removablePending.length === 0) break;
        if (removable.length > 0) {
          let idx = 0;
          [idx, curPrng] = nextInt(curPrng, 0, removable.length - 1);
          const victim = removable[idx];
          const victimDef = compiled.modById.get(victim.modId);
          removedModNames.push(victimDef?.nameKo || victimDef?.name || victim.modId);
          nextItem = {
            ...nextItem,
            mods: nextItem.mods.filter((m) => m.uid !== victim.uid),
          };
        } else if (removablePending.length > 0) {
          const targetSlot = removablePending[0];
          removedModNames.push(
            targetSlot.affixType === "Prefix" ? "미공개 훼손된 접두어" : "미공개 훼손된 접미어",
          );
          nextItem = {
            ...nextItem,
            pendingDesecration: (nextItem.pendingDesecration ?? []).filter(
              (p) => p.uid !== targetSlot.uid,
            ),
          };
        }
      }
    } else if (cur.kind === "divine" || cur.kind === "blessed") {
      const rollImplicitOnly = cur.kind === "blessed" || effects.has("blessed_implicit");
      if (rollImplicitOnly) {
        const nextImps: CraftRolledImplicit[] = [];
        for (let i = 0; i < nextItem.implicits.length; i += 1) {
          const baseImp = base.implicits[i];
          if (baseImp) {
            let vals: number[][];
            [vals, curPrng] = rollLineSpecs(baseImp.lines, curPrng, baseImp.stats);
            nextImps.push({ modId: baseImp.id, values: vals });
          } else {
            nextImps.push(nextItem.implicits[i]);
          }
        }
        nextItem = { ...nextItem, implicits: nextImps };
      } else {
        const nextMods: CraftRolledMod[] = [];
        for (const m of nextItem.mods) {
          if (m.fractured) {
            nextMods.push(m);
            continue;
          }
          const def = compiled.modById.get(m.modId);
          if (!def || !def.lines.some((l) => l.ranges.some(([lo, hi]) => hi > lo))) {
            nextMods.push(m);
            continue;
          }
          let vals: number[][];
          [vals, curPrng] = rollLineSpecs(def.lines, curPrng, def.stats);
          rerolledModUids.push(m.uid);
          nextMods.push({ ...m, values: vals });
        }
        nextItem = { ...nextItem, mods: nextMods };
      }
    } else if (cur.kind === "fracture") {
      const nonFractured = nextItem.mods.filter((m) => !m.fractured);
      let idx = 0;
      [idx, curPrng] = nextInt(curPrng, 0, nonFractured.length - 1);
      const chosen = nonFractured[idx];
      fracturedModUid = chosen.uid;
      nextItem = {
        ...nextItem,
        mods: nextItem.mods.map((m) => (m.uid === chosen.uid ? { ...m, fractured: true } : m)),
      };
    } else if (cur.kind === "desecrate") {
      const limits = getAffixLimits(base, "RARE", nextItem, compiled);
      const extraTags = cur.extraTags ?? [];
      const factionTag: CraftPendingDesecrationSlot["factionTag"] = effects.has("sovereign_ulaman")
        ? "ulaman_mod"
        : effects.has("liege_amanamu")
          ? "amanamu_mod"
          : effects.has("blackblooded_kurgal")
            ? "kurgal_mod"
            : null;

      if (effects.has("putrefaction")) {
        const keptMods = nextItem.mods.filter((m) => m.fractured);
        for (const rm of nextItem.mods) {
          if (!rm.fractured) {
            const def = compiled.modById.get(rm.modId);
            removedModNames.push(def?.nameKo || def?.name || rm.modId);
          }
        }
        nextItem = { ...nextItem, mods: keptMods, pendingDesecration: [], corrupted: true };
        const counts = countItemAffixes(nextItem);
        const totalRoom = Math.max(0, limits.maxTotal - (counts.prefixes + counts.suffixes));
        const needP = Math.min(Math.max(0, limits.maxPrefixes - counts.prefixes), totalRoom);
        const needS = Math.min(
          Math.max(0, limits.maxSuffixes - counts.suffixes),
          Math.max(0, totalRoom - needP),
        );
        const slotsToCreate: CraftAffixSide[] = [
          ...Array.from({ length: needP }, (): CraftAffixSide => "Prefix"),
          ...Array.from({ length: needS }, (): CraftAffixSide => "Suffix"),
        ];
        const created: CraftPendingDesecrationSlot[] = [];
        for (let i = 0; i < slotsToCreate.length; i += 1) {
          const slotSide = slotsToCreate[i];
          const [choices, pNext] = rollDesecrationChoices(
            compiled,
            nextItem,
            {
              side: slotSide,
              minModLevel: cur.minModLevel,
              extraTags,
              factionTag: i === 0 ? factionTag : null,
            },
            curPrng,
          );
          curPrng = pNext;
          if (choices.length > 0) {
            created.push({
              uid: `d${nextItem.nextUid}`,
              affixType: slotSide,
              minModLevel: cur.minModLevel,
              extraTags: [...extraTags],
              factionTag: i === 0 ? factionTag : null,
              choices,
              rerolledWithEcho: false,
            });
            nextItem = { ...nextItem, nextUid: nextItem.nextUid + 1 };
          }
        }
        nextItem = { ...nextItem, pendingDesecration: created };
      } else {
        const forcedSide: CraftAffixSide | null = effects.has("sinistral_necromancy")
          ? "Prefix"
          : effects.has("dextral_necromancy")
            ? "Suffix"
            : null;
        const counts = countItemAffixes(nextItem);
        let chosenSide: CraftAffixSide;
        if (forcedSide) {
          chosenSide = forcedSide;
        } else {
          const openSides: CraftAffixSide[] = [];
          if (counts.prefixes < limits.maxPrefixes) openSides.push("Prefix");
          if (counts.suffixes < limits.maxSuffixes) openSides.push("Suffix");
          if (openSides.length === 1) {
            chosenSide = openSides[0];
          } else {
            let pickSide = 0;
            [pickSide, curPrng] = nextInt(curPrng, 0, 1);
            chosenSide = pickSide === 0 ? "Prefix" : "Suffix";
          }
        }

        const sideIsFull =
          counts.prefixes + counts.suffixes >= limits.maxTotal ||
          (chosenSide === "Prefix"
            ? counts.prefixes >= limits.maxPrefixes
            : counts.suffixes >= limits.maxSuffixes);
        if (sideIsFull) {
          const removable = findRemovableMods(compiled, nextItem, { side: chosenSide });
          if (removable.length > 0) {
            let vIdx = 0;
            [vIdx, curPrng] = nextInt(curPrng, 0, removable.length - 1);
            const victim = removable[vIdx];
            const victimDef = compiled.modById.get(victim.modId);
            removedModNames.push(victimDef?.nameKo || victimDef?.name || victim.modId);
            nextItem = {
              ...nextItem,
              mods: nextItem.mods.filter((m) => m.uid !== victim.uid),
            };
          }
        }

        const [choices, pNext] = rollDesecrationChoices(
          compiled,
          nextItem,
          {
            side: chosenSide,
            minModLevel: cur.minModLevel,
            extraTags,
            factionTag,
          },
          curPrng,
        );
        curPrng = pNext;
        const newSlot: CraftPendingDesecrationSlot = {
          uid: `d${nextItem.nextUid}`,
          affixType: chosenSide,
          minModLevel: cur.minModLevel,
          extraTags: [...extraTags],
          factionTag,
          choices,
          rerolledWithEcho: false,
        };
        nextItem = {
          ...nextItem,
          pendingDesecration: [...(nextItem.pendingDesecration ?? []), newSlot],
          nextUid: nextItem.nextUid + 1,
        };
      }
    }
  } else if (action.type === "reveal_desecration") {
    const slots = nextItem.pendingDesecration ?? [];
    const targetSlot = slots.find((p) => p.uid === action.slotUid)!;
    const pickedChoice = targetSlot.choices[action.choiceIndex]!;
    const addedMod: CraftRolledMod = {
      uid: `m${nextItem.nextUid}`,
      modId: pickedChoice.modId,
      affixType: pickedChoice.affixType,
      values: pickedChoice.values,
      fractured: false,
      desecrated: true,
    };
    addedModUids.push(addedMod.uid);
    nextItem = {
      ...nextItem,
      mods: [...nextItem.mods, addedMod],
      pendingDesecration: slots.filter((p) => p.uid !== targetSlot.uid),
      nextUid: nextItem.nextUid + 1,
    };
    const addedDef = compiled.modById.get(addedMod.modId);
    if (addedDef && (nextItem.pendingDesecration?.length ?? 0) > 0) {
      const conflictGroup = addedDef.group?.toLowerCase() ?? "";
      const conflictFams = new Set((addedDef.families ?? []).map((f) => f.toLowerCase()));
      const refreshed: CraftPendingDesecrationSlot[] = [];
      for (const rem of nextItem.pendingDesecration!) {
        const hasConflict = rem.choices.some((ch) => {
          const cd = compiled.modById.get(ch.modId);
          if (!cd) return true;
          if (conflictGroup && cd.group?.toLowerCase() === conflictGroup) return true;
          return cd.families?.some((f) => conflictFams.has(f.toLowerCase())) ?? false;
        });
        if (!hasConflict) {
          refreshed.push(rem);
          continue;
        }
        const [newChoices, pNext] = rollDesecrationChoices(
          compiled,
          nextItem,
          {
            side: rem.affixType,
            minModLevel: rem.minModLevel,
            extraTags: rem.extraTags,
            factionTag: rem.factionTag,
          },
          curPrng,
        );
        curPrng = pNext;
        refreshed.push({ ...rem, choices: newChoices });
      }
      nextItem = { ...nextItem, pendingDesecration: refreshed };
    }
  } else if (action.type === "reroll_desecration") {
    for (const om of preview.triggeredOmens) {
      spend.push({ kind: "omen", id: om.id, count: 1 });
    }
    const slots = nextItem.pendingDesecration ?? [];
    const targetSlot = slots.find((p) => p.uid === action.slotUid)!;
    const prevIds = new Set(targetSlot.choices.map((c) => c.modId));
    const [newChoices, pNext] = rollDesecrationChoices(
      compiled,
      nextItem,
      {
        side: targetSlot.affixType,
        minModLevel: targetSlot.minModLevel,
        extraTags: targetSlot.extraTags,
        factionTag: targetSlot.factionTag,
        excludeModIds: prevIds,
      },
      curPrng,
    );
    curPrng = pNext;
    nextItem = {
      ...nextItem,
      pendingDesecration: slots.map((p) =>
        p.uid === targetSlot.uid ? { ...p, choices: newChoices, rerolledWithEcho: true } : p,
      ),
    };
  } else if (action.type === "essence") {
    const ess = compiled.essenceById.get(action.essenceId)!;
    spend.push({ kind: "essence", id: ess.id, count: 1 });
    for (const om of preview.triggeredOmens) {
      spend.push({ kind: "omen", id: om.id, count: 1 });
    }
    const effects = new Set(preview.triggeredOmens.map((o) => o.effect));
    const hasExplicitClassMap =
      Object.keys(ess.guaranteedModsByClass ?? {}).length > 0 ||
      Object.keys(ess.outcomesByClass ?? {}).length > 0;
    const guaranteedId =
      ess.guaranteedModsByClass[base.itemClass] ?? ess.guaranteedModsByClass[base.slotGroup];
    let guaranteedMod = guaranteedId ? compiled.modById.get(guaranteedId) : undefined;
    const socketedExtraTags = getSocketedExtraTags(compiled, nextItem);
    const outcomeChoices = (
      ess.outcomesByClass?.[base.itemClass] ??
      ess.outcomesByClass?.[base.slotGroup] ??
      []
    )
      .map((c) => ({ mod: compiled.modById.get(c.mod), weight: c.weight ?? 1 }))
      .filter((c): c is { mod: CraftModDef; weight: number } =>
        Boolean(c.mod && c.weight > 0 && (c.mod.essenceOnly || resolveModSpawnWeight(c.mod, base, socketedExtraTags) > 0)),
      );

    if (ess.kind === "normal_to_magic") {
      nextItem = { ...nextItem, rarity: "MAGIC", name: base.name, mods: [] };
    } else if (ess.kind === "magic_to_rare") {
      let rareName = nextItem.name;
      if (rareName === base.name) {
        [rareName, curPrng] = rollRareName(curPrng);
      }
      nextItem = { ...nextItem, rarity: "RARE", name: rareName };
    } else if (ess.kind === "rare_replace_one") {
      const side = effects.has("sinistral_crystallisation")
        ? "Prefix"
        : effects.has("dextral_crystallisation")
          ? "Suffix"
          : undefined;
      let removable = findRemovableMods(compiled, nextItem, { side });
      // 만약 보장 모드의 접두/접미 슬롯이 꽉 차 있다면 해당 방향에서 우선 제거해야 장착 가능하다.
      if (guaranteedMod) {
        const limits = getAffixLimits(base, "RARE", nextItem, compiled);
        const counts = countItemAffixes(nextItem);
        const sideFull =
          counts.prefixes + counts.suffixes >= limits.maxTotal ||
          (guaranteedMod.affixType === "Prefix"
            ? counts.prefixes >= limits.maxPrefixes
            : counts.suffixes >= limits.maxSuffixes);
        if (sideFull) {
          const sameSide = removable.filter((m) => m.affixType === guaranteedMod!.affixType);
          if (sameSide.length > 0) removable = sameSide;
        }
      }
      if (removable.length > 0) {
        let idx = 0;
        [idx, curPrng] = nextInt(curPrng, 0, removable.length - 1);
        const victim = removable[idx];
        const victimDef = compiled.modById.get(victim.modId);
        removedModNames.push(victimDef?.nameKo || victimDef?.name || victim.modId);
        nextItem = {
          ...nextItem,
          mods: nextItem.mods.filter((m) => m.uid !== victim.uid),
        };
      }
    }

    if (!guaranteedMod && outcomeChoices.length > 0) {
      const usedGroups = new Set<string>();
      const usedFamilies = new Set<string>();
      for (const m of nextItem.mods) {
        const d = compiled.modById.get(m.modId);
        if (d?.group) usedGroups.add(d.group.toLowerCase());
        for (const f of d?.families ?? []) if (f) usedFamilies.add(f.toLowerCase());
      }
      const limits = getAffixLimits(base, nextItem.rarity, nextItem, compiled);
      const counts = countItemAffixes(nextItem);
      const nonConflicting = outcomeChoices.filter(({ mod }) => {
        if (counts.prefixes + counts.suffixes >= limits.maxTotal) return false;
        if (mod.affixType === "Prefix" && counts.prefixes >= limits.maxPrefixes) return false;
        if (mod.affixType === "Suffix" && counts.suffixes >= limits.maxSuffixes) return false;
        if (mod.group && usedGroups.has(mod.group.toLowerCase())) return false;
        if (mod.families?.some((f) => f && usedFamilies.has(f.toLowerCase()))) return false;
        return true;
      });
      const choicesPool = nonConflicting.length > 0 ? nonConflicting : outcomeChoices;
      const [picked, p1] = pickWeighted(curPrng, choicesPool, (c) => c.weight);
      curPrng = p1;
      guaranteedMod = picked?.mod;
    } else if (!guaranteedMod && !hasExplicitClassMap && ess.categoryTag) {
      const pool = getEligibleCandidateMods(compiled, nextItem, {
        requiredTag: ess.categoryTag,
        includeEssenceOnly: true,
      });
      const [picked, p1] = pickWeighted(curPrng, pool.candidates, (c) => c.weight);
      curPrng = p1;
      guaranteedMod = picked?.mod;
    }

    if (guaranteedMod) {
      let added: CraftRolledMod;
      [nextItem, added, curPrng] = rollAndAppendMod(nextItem, guaranteedMod, curPrng);
      addedModUids.push(added.uid);
    }
  } else if (action.type === "socket_rune") {
    const nextRunes = [...nextItem.runes];
    nextRunes[action.socketIndex] = action.socketableId;
    nextItem = { ...nextItem, runes: nextRunes };
    if (action.socketableId) {
      spend.push({ kind: "socketable", id: action.socketableId, count: 1 });
    }
  }

  const remainingArmed = armedOmenIds.filter((id) => !consumedOmens.includes(id));

  return {
    applied: true,
    item: nextItem,
    armedOmenIds: remainingArmed,
    consumedOmens,
    spend,
    prngState: curPrng,
    diff: {
      addedModUids,
      removedModNames,
      rerolledModUids,
      ...(fracturedModUid ? { fracturedModUid } : {}),
    },
    omenDepleted: consumedOmens.length > 0,
  };
}

export function formatRolledLine(
  spec: CraftStatLineSpec,
  values: readonly number[] | undefined,
  lang: LocaleId,
  showRanges = false,
): string {
  // 단수형 등 특정 굴림 값 조합에 대한 고정 문구(fixedTexts) 우선 적용
  if (!showRanges && spec.fixedTexts && values && values.length > 0) {
    const matchedFixed = spec.fixedTexts.find(
      (ft) => ft.values.length === values.length && ft.values.every((v, idx) => v === values[idx]),
    );
    if (matchedFixed) {
      return lang === "ko"
        ? matchedFixed.ko || matchedFixed.en
        : lang === "ja"
          ? matchedFixed.ja || matchedFixed.en
          : matchedFixed.en;
    }
  }

  let tpl =
    lang === "ko"
      ? spec.ko || spec.en
      : lang === "ja"
        ? spec.ja || spec.en
        : spec.en;

  if (tpl.includes("{passive}")) {
    const passiveLabel =
      lang === "ko"
        ? "무작위 주요 패시브"
        : lang === "ja"
          ? "ランダムなノータブルパッシブ"
          : "a Random Notable Passive";
    tpl = tpl.replace(/\{passive\}/g, passiveLabel);
  }

  return tpl.replace(/\{(\d+)\}/g, (_m, idxStr) => {
    const idx = Number.parseInt(idxStr, 10);
    const range = spec.ranges[idx];
    const val = values?.[idx];
    const numStr =
      typeof val === "number" && Number.isFinite(val)
        ? String(val)
        : range
          ? String(range[0])
          : "0";
    if (showRanges && range && range[1] > range[0]) {
      return `${numStr}(${range[0]}–${range[1]})`;
    }
    return numStr;
  });
}

export interface InspectableCraftModRow {
  uid: string;
  modId: string;
  affixType: CraftAffixSide;
  tier: number | null;
  totalTiers: number | null;
  level: number;
  group: string;
  affixName: string;
  lines: string[];
  linesWithRange: string[];
  fractured: boolean;
  desecrated: boolean;
  faction?: CraftDesecrationFaction | null;
  warpingInfluence?: string | null;
}

export function inspectCraftItemMods(
  compiled: CompiledCraftRules,
  item: CraftItemState,
  lang: LocaleId,
): InspectableCraftModRow[] {
  const base = compiled.baseById.get(item.baseId);
  const extraTags = getSocketedExtraTags(compiled, item);
  const rows: InspectableCraftModRow[] = [];
  // 인게임 툴팁과 동일하게 항상 접두(Prefix) 먼저, 그다음 접미(Suffix) 순으로 정렬한다.
  const orderedMods = [
    ...item.mods.filter((m) => m.affixType === "Prefix"),
    ...item.mods.filter((m) => m.affixType !== "Prefix"),
  ];
  for (const m of orderedMods) {
    const def = compiled.modById.get(m.modId);
    if (!def) continue;
    const localTier = resolveBaseModTier(compiled, base, def, extraTags);
    const rawAffixName =
      lang === "ko"
        ? def.nameKo || def.name
        : lang === "ja"
          ? def.nameJa || def.name
          : def.name;
    const affixName = rawAffixName.replace(/^-\s+/, "");
    const isDesec = Boolean(m.desecrated || def.domain === "desecrated");
    rows.push({
      uid: m.uid,
      modId: m.modId,
      affixType: m.affixType,
      tier: localTier.tier,
      totalTiers: localTier.totalTiers,
      level: def.level,
      group: def.group,
      affixName,
      lines: def.lines.map((spec, idx) => formatRolledLine(spec, m.values[idx], lang, false)),
      linesWithRange: def.lines.map((spec, idx) => formatRolledLine(spec, m.values[idx], lang, true)),
      fractured: Boolean(m.fractured),
      desecrated: isDesec,
      faction: isDesec ? getDesecratedModFaction(def) : null,
      warpingInfluence: getModWarpingInfluenceTag(compiled, def),
    });
  }
  return rows;
}

/** PoB 엔진(/items/compare-slots 및 /items/equip)이 100% 파싱 가능한 표준 영문 원문(raw) 생성 */
export function buildPobRawFromCraftItem(
  compiled: CompiledCraftRules,
  item: CraftItemState,
): string {
  const base = compiled.baseById.get(item.baseId);
  if (!base) return "";

  const lines: string[] = [];
  lines.push(`Rarity: ${item.rarity}`);
  if (item.rarity === "RARE") {
    lines.push(item.name && item.name !== base.name ? item.name : "Crafted Item");
    lines.push(base.pobName || base.name);
  } else {
    lines.push(base.pobName || base.name);
  }
  if (base.id.startsWith("Metadata/")) {
    lines.push(`Base Type Id: ${base.id}`);
  }
  lines.push(`Item Level: ${item.itemLevel}`);
  if (item.quality > 0) {
    lines.push(`Quality: ${item.quality}`);
  }
  if (item.sockets > 0) {
    lines.push(`Sockets: ${Array.from({ length: item.sockets }, () => "S").join(" ")}`);
    for (let i = 0; i < item.sockets; i += 1) {
      const rId = item.runes[i];
      const sock = rId ? compiled.socketableById.get(rId) : undefined;
      lines.push(`Rune ${i + 1}: ${sock ? sock.name : "None"}`);
    }
  }

  const implicitEnLines: string[] = [];
  if (base.grantedSkills && base.grantedSkills.length > 0) {
    const alreadyHasSkillLine = item.implicits.some((imp) =>
      imp.fixedLinesEn?.some((fl) => fl.startsWith("Grants Skill:")),
    );
    if (!alreadyHasSkillLine) {
      const activeSkills = base.grantedSkillChoice
        ? base.grantedSkills.slice(0, 1)
        : base.grantedSkills;
      for (const gs of activeSkills) {
        if (gs.pobLine) implicitEnLines.push(gs.pobLine);
      }
    }
  }
  for (let i = 0; i < item.implicits.length; i += 1) {
    const imp = item.implicits[i];
    if (imp.fixedLinesEn?.length) {
      for (const fl of imp.fixedLinesEn) {
        implicitEnLines.push(...fl.split("\n").filter(Boolean));
      }
    } else {
      const baseImp = base.implicits[i];
      if (baseImp) {
        for (let li = 0; li < baseImp.lines.length; li += 1) {
          implicitEnLines.push(
            ...formatRolledLine(baseImp.lines[li], imp.values[li], "en", false)
              .split("\n")
              .filter(Boolean),
          );
        }
      }
    }
  }
  lines.push(`Implicits: ${implicitEnLines.length}`);
  lines.push(...implicitEnLines);

  // 인게임 툴팁·원문 보기·PoB 내보내기 모두 접두(Prefix) → 접미(Suffix) 순으로 통일
  const orderedRawMods = [
    ...item.mods.filter((m) => m.affixType === "Prefix"),
    ...item.mods.filter((m) => m.affixType !== "Prefix"),
  ];
  for (const m of orderedRawMods) {
    const def = compiled.modById.get(m.modId);
    if (!def) continue;
    const prefix = `${m.fractured ? "{fractured}" : ""}${m.desecrated || def.domain === "desecrated" ? "{desecrated}" : ""}`;
    for (let li = 0; li < def.lines.length; li += 1) {
      for (const physicalLine of formatRolledLine(def.lines[li], m.values[li], "en", false)
        .split("\n")
        .filter(Boolean)) {
        lines.push(`${prefix}${physicalLine}`);
      }
    }
  }
  for (const locked of item.lockedLines) {
    const lowerLocked = locked.line.toLowerCase();
    const fracPrefix =
      locked.fractured && !lowerLocked.includes("{fractured}") && !lowerLocked.includes("(fractured)")
        ? "{fractured}"
        : "";
    const desecPrefix =
      locked.desecrated && !lowerLocked.includes("{desecrated") && !lowerLocked.includes("(desecrated)")
        ? "{desecrated}"
        : "";
    lines.push(`${fracPrefix}${desecPrefix}${locked.line}`);
  }
  if (item.corrupted) {
    lines.push("Corrupted");
  }
  return lines.join("\n");
}

/** PoeItemTooltip이 네트워크 왕복 없이 0ms로 즉시 렌더링할 수 있는 ItemSummary 생성 */
export function buildItemSummaryFromCraftItem(
  compiled: CompiledCraftRules,
  item: CraftItemState,
  lang: LocaleId = "en",
): ItemSummary {
  const base = compiled.baseById.get(item.baseId);
  if (!base) {
    return { name: item.name, rarity: item.rarity };
  }

  // PoeItemTooltip은 영문 원문을 gameI18n으로 번역하거나 그대로 표시하므로 영문 표준 라인을 채운다.
  const implicits: string[] = [];
  if (base.grantedSkills && base.grantedSkills.length > 0) {
    const alreadyHasSkillLine = item.implicits.some((imp) =>
      imp.fixedLinesEn?.some((fl) => fl.startsWith("Grants Skill:")),
    );
    if (!alreadyHasSkillLine) {
      const activeSkills = base.grantedSkillChoice
        ? base.grantedSkills.slice(0, 1)
        : base.grantedSkills;
      for (const gs of activeSkills) {
        if (gs.pobLine) implicits.push(gs.pobLine);
      }
    }
  }
  for (let i = 0; i < item.implicits.length; i += 1) {
    const imp = item.implicits[i];
    if (imp.fixedLinesEn?.length) {
      for (const fl of imp.fixedLinesEn) {
        implicits.push(...fl.split("\n").filter(Boolean));
      }
    } else {
      const baseImp = base.implicits[i];
      if (baseImp) {
        for (let li = 0; li < baseImp.lines.length; li += 1) {
          implicits.push(
            ...formatRolledLine(baseImp.lines[li], imp.values[li], "en", false)
              .split("\n")
              .filter(Boolean),
          );
        }
      }
    }
  }

  const explicits: string[] = [];
  const prefixes = item.mods.filter((m) => m.affixType === "Prefix");
  const suffixes = item.mods.filter((m) => m.affixType === "Suffix");
  for (const m of [...prefixes, ...suffixes]) {
    const def = compiled.modById.get(m.modId);
    if (!def) continue;
    // 인게임 PoE 2 툴팁에서 분열/훼손(심연·균열) 줄 테두리·색상을 그대로 재현하도록 PoB 태그 접두어를 부여한다.
    const isDesecrated = Boolean(m.desecrated || def.domain === "desecrated");
    const isBreachDesecrated = isDesecrated && getDesecratedModFaction(def) === "breach";
    const tagPrefix = `${m.fractured ? "{fractured}" : ""}${
      isDesecrated ? (isBreachDesecrated ? "{desecrated:breach}" : "{desecrated}") : ""
    }`;
    for (let li = 0; li < def.lines.length; li += 1) {
      explicits.push(
        ...formatRolledLine(def.lines[li], m.values[li], "en", false)
          .split("\n")
          .filter(Boolean)
          .map((line) => `${tagPrefix}${line}`),
      );
    }
  }
  for (const locked of item.lockedLines) {
    const lowerLocked = locked.line.toLowerCase();
    const fracPrefix =
      locked.fractured && !lowerLocked.includes("{fractured}") && !lowerLocked.includes("(fractured)")
        ? "{fractured}"
        : "";
    const desecPrefix =
      locked.desecrated && !lowerLocked.includes("{desecrated") && !lowerLocked.includes("(desecrated)")
        ? "{desecrated}"
        : "";
    explicits.push(`${fracPrefix}${desecPrefix}${locked.line}`);
  }
  for (const pending of item.pendingDesecration ?? []) {
    const isBreach = pending.extraTags.includes("breach_desecration");
    const tagPrefix = isBreach
      ? "{desecrated:breach}{desecrated:unrevealed}"
      : "{desecrated:unrevealed}";
    if (lang === "ko") {
      explicits.push(
        pending.affixType === "Prefix"
          ? `${tagPrefix}드러나지 않은 훼손된 접두어 (영혼의 우물에서 공개)`
          : `${tagPrefix}드러나지 않은 훼손된 접미어 (영혼의 우물에서 공개)`,
      );
    } else if (lang === "ja") {
      explicits.push(
        pending.affixType === "Prefix"
          ? `${tagPrefix}未公開の冒涜プレフィックス`
          : `${tagPrefix}未公開の冒涜サフィックス`,
      );
    } else {
      explicits.push(
        pending.affixType === "Prefix"
          ? `${tagPrefix}Unrevealed Desecrated Prefix`
          : `${tagPrefix}Unrevealed Desecrated Suffix`,
      );
    }
  }

  const runeNames: string[] = [];
  const runeIcons: Array<string | null> = [];
  const runeModifiers: string[] = [];
  for (let i = 0; i < item.sockets; i += 1) {
    const rId = item.runes[i];
    const sock = rId ? compiled.socketableById.get(rId) : undefined;
    if (sock) {
      runeNames.push(sock.name);
      runeIcons.push(sock.iconUrl ?? null);
      runeModifiers.push(...resolveSocketableLinesForBase(sock, base, "en"));
    } else {
      runeNames.push("None");
      runeIcons.push(null);
    }
  }

  const maxModReqLvl = item.mods.reduce((acc, m) => {
    const lvl = compiled.modById.get(m.modId)?.level ?? 1;
    return Math.max(acc, Math.floor(lvl * 0.8));
  }, base.reqLevel || 0);

  return {
    name: item.rarity === "RARE" ? item.name || "Crafted Item" : base.name,
    title: item.rarity === "RARE" ? item.name || "Crafted Item" : undefined,
    baseName: base.name,
    type: base.itemClass,
    rarity: item.rarity,
    iconUrl: base.iconUrl ?? null,
    quality: item.quality > 0 ? item.quality : undefined,
    itemLevel: item.itemLevel,
    corrupted: item.corrupted || undefined,
    requirements:
      maxModReqLvl > 1 || base.reqStr || base.reqDex || base.reqInt
        ? {
            level: maxModReqLvl > 1 ? maxModReqLvl : undefined,
            str: base.reqStr || undefined,
            dex: base.reqDex || undefined,
            int: base.reqInt || undefined,
          }
        : undefined,
    runeSockets: item.sockets > 0 ? item.sockets : undefined,
    maxRuneSockets: base.maxSockets > 0 ? base.maxSockets : undefined,
    runes: item.sockets > 0 ? runeNames : undefined,
    runeIcons: item.sockets > 0 ? runeIcons : undefined,
    runeModifiers: runeModifiers.length > 0 ? runeModifiers : undefined,
    implicits,
    explicits,
    raw: buildPobRawFromCraftItem(compiled, item),
  };
}

export function matchesCraftTarget(
  compiled: CompiledCraftRules,
  item: CraftItemState,
  target: CraftTargetCondition,
): boolean {
  if (!target.groups.length) return false;
  const base = compiled.baseById.get(item.baseId);
  const extraTags = getSocketedExtraTags(compiled, item);
  const wanted = new Set(target.groups.map((g) => g.toLowerCase()));
  let matched = 0;
  const countedGroups = new Set<string>();
  for (const m of item.mods) {
    const def = compiled.modById.get(m.modId);
    if (!def || !def.group) continue;
    const gKey = def.group.toLowerCase();
    if (!wanted.has(gKey) || countedGroups.has(gKey)) continue;
    const localTier = resolveBaseModTier(compiled, base, def, extraTags).tier;
    if (target.maxTier !== null && (localTier === null || localTier > target.maxTier)) continue;
    countedGroups.add(gKey);
    matched += 1;
  }
  const threshold = Math.max(1, Math.min(target.minMatchCount || target.groups.length, target.groups.length));
  return matched >= threshold;
}
