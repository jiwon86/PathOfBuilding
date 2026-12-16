// /download 페이지 실제 ItemDecisionCard · SlotImpactGrid 인터랙티브 체험용 샘플 데이터
// 실제 인게임 Ctrl+Alt+C 클립보드 텍스트를 파서와 판정 규칙에 그대로 통과시켜 1:1 UI/UX를 시연한다.

import type { SlotCompareEntry } from "../types";
import type {
  CraftCandidatesResponse,
  CraftUpsideCompareOutcome,
  CraftUpsideCompareRequest,
  CraftUpsideListing,
} from "../overlay/craftUpside";
import type {
  LiveTradeFilterPayload,
  LiveTradeResult,
} from "../overlay/ItemDecisionCard";

export const DEMO_LEAGUE = "Conquerors of Wraeclast";
export const DEMO_ART_RESOLVE_URL =
  "/api/item-assets/poe2/resolve?base=Prismatic%20Ring&rarity=rare&kind=equipment";
const DEMO_FINGERPRINT = "demo-prismatic-ring-v1";

/** 실제 PoE 2 인게임 고급 복사(Ctrl+Alt+C) 형식 — 접두 3 · 접미 2 · 빈 접미 1칸 */
export const DEMO_ITEM_RAW_KO = [
  "아이템 종류: 반지",
  "아이템 희귀도: 희귀",
  "폭풍의 서약",
  "프리즘 반지",
  "--------",
  "요구 사항:",
  "레벨: 64",
  "--------",
  "아이템 레벨: 82",
  "--------",
  '{ 고정 속성 부여 "프리즘" }',
  "모든 원소 저항 +10(7-10)% (implicit)",
  "--------",
  '{ 접두어 속성 부여 "충만한" (등급: 1) — 생명력 }',
  "최대 생명력 +118(110-124)",
  '{ 접두어 속성 부여 "폭풍의" (등급: 1) — 피해, 원소, 번개, 공격 }',
  "공격 시 번개 피해 4(1-6)~68(62-74) 추가",
  '{ 접두어 속성 부여 "청금석의" (등급: 2) — 마나 }',
  "최대 마나 +112(100-119)",
  '{ 접미어 속성 부여 "- 용암" (등급: 1) — 원소, 화염, 저항 }',
  "화염 저항 +44(41-45)%",
  '{ 접미어 속성 부여 "- 폭풍" (등급: 1) — 원소, 번개, 저항 }',
  "번개 저항 +43(41-45)%",
].join("\n");

export const DEMO_ITEM_RAW_EN = [
  "Item Class: Rings",
  "Rarity: Rare",
  "Storm Pledge",
  "Prismatic Ring",
  "--------",
  "Requirements:",
  "Level: 64",
  "--------",
  "Item Level: 82",
  "--------",
  '{ Implicit Modifier "Prismatic" }',
  "+10(7-10)% to all Elemental Resistances (implicit)",
  "--------",
  '{ Prefix Modifier "Prime" (Tier: 1) — Life }',
  "+118(110-124) to maximum Life",
  '{ Prefix Modifier "Storming" (Tier: 1) — Damage, Elemental, Lightning, Attack }',
  "Adds 4(1-6) to 68(62-74) Lightning Damage to Attacks",
  '{ Prefix Modifier "Sapphire" (Tier: 2) — Mana }',
  "+112(100-119) to maximum Mana",
  '{ Suffix Modifier "of the Magma" (Tier: 1) — Elemental, Fire, Resistance }',
  "+44(41-45)% to Fire Resistance",
  '{ Suffix Modifier "of the Tempest" (Tier: 1) — Elemental, Lightning, Resistance }',
  "+43(41-45)% to Lightning Resistance",
].join("\n");

function makeAgoIso(minutesAgo: number): string {
  return new Date(Date.now() - minutesAgo * 60 * 1000).toISOString();
}

function makeDemoListings(
  prices: number[],
  prefix: string,
): CraftUpsideListing[] {
  return prices.map((priceAmount, idx) => ({
    priceAmount,
    priceCurrency: "divine",
    indexedAt: makeAgoIso(3 + idx * 14),
    accountName: `${prefix}_seller_${idx + 1}`,
    itemLevel: 81 + (idx % 3),
    corrupted: false,
    instantBuyout: true,
    itemName: idx === 0 ? "Vortex Loop" : `Miracle Band ${idx + 1}`,
    baseType: "Prismatic Ring",
  }));
}

/** 실제 ItemDecisionCard의 onLiveTradeSearch에 연결할 시연용 즉시 응답 */
export async function runDemoLiveTradeSearch(
  payload: LiveTradeFilterPayload,
): Promise<LiveTradeResult> {
  const checkedCount = Math.max(1, payload.selectedMods.length);
  const priceScale = checkedCount >= 3 ? 1 : checkedCount === 2 ? 0.68 : 0.42;
  const basePrices = [8, 9, 9.5, 10, 11, 12.5].map((p) =>
    Number((p * priceScale).toFixed(1)),
  );
  const total = checkedCount >= 3 ? 18 : checkedCount === 2 ? 64 : 192;
  return {
    ok: true,
    queryId: "demo-preview",
    tradeUrl: "https://www.pathofexile.com/trade2/search/poe2",
    total,
    listings: makeDemoListings(basePrices, "base"),
    mappedCount: payload.selectedMods.length,
    selectedModCount: payload.selectedMods.length,
    matchedModCount: payload.selectedMods.length,
    unmappedMods: [],
    queryFingerprint: DEMO_FINGERPRINT,
    checkedAtUnix: Math.floor(Date.now() / 1000),
    rateLimitWaitSecs: null,
    error: null,
  };
}

/** 실제 '엑잘 한 번 질러볼까?' 패널이 펼칠 시연용 합법 후보 목록 */
export async function runDemoCraftCandidates(): Promise<CraftCandidatesResponse> {
  const candidates: CraftCandidatesResponse["candidates"] = [
    {
      id: "demo_all_ele_res",
      side: "suffix",
      group: "AllResistances",
      tier: 1,
      tierCount: 4,
      labelKo: "모든 원소 저항 +15% (1티어)",
      labelEn: "+15% to all Elemental Resistances (T1)",
      templateEn: "+#% to all Elemental Resistances",
      scope: "explicit",
      minValue: 13,
      maxValue: 16,
      unitSuffix: "%",
      requiredLevel: 76,
      statId: "explicit.stat_all_ele_res",
    },
    {
      id: "demo_chaos_res",
      side: "suffix",
      group: "ChaosResistance",
      tier: 1,
      tierCount: 6,
      labelKo: "카오스 저항 +27% (1티어)",
      labelEn: "+27% to Chaos Resistance (T1)",
      templateEn: "+#% to Chaos Resistance",
      scope: "explicit",
      minValue: 24,
      maxValue: 27,
      unitSuffix: "%",
      requiredLevel: 78,
      statId: "explicit.stat_chaos_res",
    },
    {
      id: "demo_rarity",
      side: "suffix",
      group: "ItemFoundRarityIncrease",
      tier: 1,
      tierCount: 5,
      labelKo: "발견하는 아이템 희귀도 24% 증가 (1티어)",
      labelEn: "24% increased Rarity of Items found (T1)",
      templateEn: "#% increased Rarity of Items found",
      scope: "explicit",
      minValue: 22,
      maxValue: 25,
      unitSuffix: "%",
      requiredLevel: 75,
      statId: "explicit.stat_rarity",
    },
  ];
  return {
    eligible: true,
    unsupportedReason: null,
    game: "poe2",
    league: DEMO_LEAGUE,
    baseTypeEn: "Prismatic Ring",
    itemLevel: 82,
    prefixLimit: 3,
    prefixUsed: 3,
    suffixLimit: 3,
    suffixUsed: 2,
    openPrefixes: 0,
    openSuffixes: 1,
    materialCost: {
      methodLabelKo: "엑잘티드 오브 1회",
      methodLabelEn: "1x Exalted Orb",
      currency: "exalted",
      amount: 1,
      league: DEMO_LEAGUE,
      stale: false,
    },
    currencyRates: {
      available: true,
      league: DEMO_LEAGUE,
      baseCurrency: "divine",
      ratesToDivine: {
        divine: 1,
        exalted: 0.0085,
        chaos: 0.02,
      },
      source: "poe.ninja",
      checkedAtUnix: Math.floor(Date.now() / 1000),
      sourceUpdatedAtUnix: Math.floor(Date.now() / 1000),
      stale: false,
    },
    synergyTag: "attack",
    synergyLabelKo: "공격 · 저항 시너지 순",
    synergyLabelEn: "Attack & Resist Synergy",
    candidates,
    allCandidates: candidates,
  };
}

/** 실제 '엑잘 한 번 질러볼까?' 후보 클릭 시 반환할 호가 차이 비교 결과 */
export async function runDemoCraftCompare(
  request: CraftUpsideCompareRequest<LiveTradeFilterPayload>,
): Promise<CraftUpsideCompareOutcome> {
  const table: Record<string, { prices: number[]; total: number }> = {
    demo_all_ele_res: { prices: [15.5, 16, 17, 18, 19.5, 21], total: 8 },
    demo_chaos_res: { prices: [13.5, 14, 15, 16, 17.5, 19], total: 11 },
    demo_rarity: { prices: [12, 12.5, 13, 14, 15, 16.5], total: 14 },
  };
  const hit = table[request.candidate.id] ?? table.demo_all_ele_res;
  return {
    ok: true,
    candidateId: request.candidate.id,
    baseFingerprint: request.expectedBaseFingerprint,
    resolvedStatId: request.candidate.statId,
    queryId: `demo-${request.candidate.id}`,
    tradeUrl: "https://www.pathofexile.com/trade2/search/poe2",
    total: hit.total,
    listings: makeDemoListings(hit.prices, request.candidate.id),
    checkedAtUnix: Math.floor(Date.now() / 1000),
    rateLimitWaitSecs: null,
    error: null,
    cached: false,
  };
}

/** 실제 SlotImpactGrid + 스탯 델타 카드 시연용 비교 데이터 (반지 1 / 반지 2 전환 가능) */
export function buildDemoSlotEntries(lang: string): SlotCompareEntry[] {
  const isKo = lang === "ko";
  const isJa = lang === "ja";
  const itemName = isKo ? "폭풍의 서약" : isJa ? "嵐の誓い" : "Storm Pledge";
  const baseName = isKo ? "프리즘 반지" : isJa ? "プリズマティックリング" : "Prismatic Ring";
  const cur1Name = isKo ? "잿빛 고리" : isJa ? "灰の指輪" : "Ashen Loop";
  const cur2Name = isKo ? "고대의 매듭" : isJa ? "古の結び目" : "Ancient Coil";

  const makeRes = (fire: number, cold: number, lightning: number, chaos: number) => ({
    fire: { missing: Math.max(0, 75 - fire), overCap: Math.max(0, fire - 75) },
    cold: { missing: Math.max(0, 75 - cold), overCap: Math.max(0, cold - 75) },
    lightning: { missing: Math.max(0, 75 - lightning), overCap: Math.max(0, lightning - 75) },
    chaos: { missing: Math.max(0, 75 - chaos), overCap: Math.max(0, chaos - 75) },
  });

  return [
    {
      slot: "Ring 1",
      ok: true,
      item: { name: itemName, base: baseName, rarity: "RARE" },
      currentItem: { name: cur1Name, base: baseName, rarity: "RARE" },
      before: {
        dps: 776_100,
        ehp: 54_920,
        life: 2_722,
        es: 3_420,
        fireRes: 62,
        coldRes: 75,
        lightningRes: 64,
        chaosRes: 54,
      },
      after: {
        dps: 878_600,
        ehp: 61_440,
        life: 2_840,
        es: 3_420,
        fireRes: 96,
        coldRes: 85,
        lightningRes: 97,
        chaosRes: 54,
      },
      delta: {
        dps: 102_500,
        dpsPct: 13.2,
        ehp: 6_520,
        ehpPct: 11.9,
        life: 118,
        es: 0,
        fireRes: 34,
        coldRes: 10,
        lightningRes: 33,
        chaosRes: 0,
      },
      resistGap: {
        before: makeRes(62, 75, 64, 54),
        after: makeRes(96, 85, 97, 54),
      },
      displaced: [],
    },
    {
      slot: "Ring 2",
      ok: true,
      item: { name: itemName, base: baseName, rarity: "RARE" },
      currentItem: { name: cur2Name, base: baseName, rarity: "RARE" },
      before: {
        dps: 815_300,
        ehp: 58_100,
        life: 2_790,
        es: 3_560,
        fireRes: 75,
        coldRes: 82,
        lightningRes: 75,
        chaosRes: 68,
      },
      after: {
        dps: 878_600,
        ehp: 60_210,
        life: 2_840,
        es: 3_420,
        fireRes: 92,
        coldRes: 75,
        lightningRes: 94,
        chaosRes: 54,
      },
      delta: {
        dps: 63_300,
        dpsPct: 7.8,
        ehp: 2_110,
        ehpPct: 3.6,
        life: 50,
        es: -140,
        fireRes: 17,
        coldRes: -7,
        lightningRes: 19,
        chaosRes: -14,
      },
      resistGap: {
        before: makeRes(75, 82, 75, 68),
        after: makeRes(92, 75, 94, 54),
      },
      displaced: [],
    },
  ];
}
