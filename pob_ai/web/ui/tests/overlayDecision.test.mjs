// PoE 1/2 한·영 클립보드 파서, 2축 의사결정 엔진, 경량 오버레이 모듈 격리 단위 테스트
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import {
  detectClipboardGame,
  looksLikeItemClipboard,
  parseItemClipboard,
} from "../src/overlay/itemClipboardParser.ts";
import { evaluateItemDecision } from "../src/overlay/itemDecisionRules.ts";
import {
  buildOverlayAffixIndex,
  evaluateCoreModRelativeStrength,
} from "../src/overlay/overlayAffixIndex.ts";
import {
  canonicalCurrencyKey,
  computeCraftPriceDelta,
  evaluateCraftCompareBaseline,
  extractUniqueSellerFloorSample,
  rankComparedCraftCandidates,
} from "../src/overlay/craftUpside.ts";
import { buildDailyTrendSeries } from "../src/overlay/priceTrendMath.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test("looksLikeItemClipboard: 한·영 아이템 텍스트만 인식하고 일반 문장은 거부한다", () => {
  assert.equal(looksLikeItemClipboard("Item Class: Rings\nRarity: Rare\nTest Ring\nRuby Ring"), true);
  assert.equal(looksLikeItemClipboard("아이템 종류: 반지\n아이템 희귀도: 희귀\n폭풍 고리\n루비 반지"), true);
  assert.equal(looksLikeItemClipboard("그냥 일반 채팅 문장입니다."), false);
  assert.equal(looksLikeItemClipboard(""), false);
});

test("한글 PoE 2 마법 +5 번개 마법봉(Ctrl+C 일반 복사): 제작용 베이스 분리 + 마법 잠금 + 빈 접사는 정직하게 '모름'", () => {
  const sample = [
    "아이템 종류: 마법봉",
    "아이템 희귀도: 마법",
    "번개 마법봉",
    "--------",
    "요구 사항:",
    "레벨: 78",
    "지능: 151",
    "--------",
    "아이템 레벨: 82",
    "--------",
    "모든 번개 주문 스킬의 레벨 +5",
    "시전 속도 19% 증가",
  ].join("\n");

  const parsed = parseItemClipboard(sample);
  assert.equal(parsed.lang, "ko");
  assert.equal(parsed.copyKind, "normal");
  assert.equal(parsed.rarity, "magic");
  assert.equal(parsed.category, "wand");
  assert.equal(parsed.itemLevel, 82);
  // 마법은 접두 1 + 접미 1(최대 2) 상한이지만 일반 복사에서는 빈 접사를 추정하지 않고 unknown 유지
  assert.equal(parsed.affixCapacity.maxPrefixes, 1);
  assert.equal(parsed.affixCapacity.maxSuffixes, 1);
  assert.equal(parsed.affixCapacity.maxTotal, 2);
  assert.equal(parsed.affixCapacity.certainty, "unknown");
  assert.equal(parsed.affixCapacity.openPrefixes, null);

  const decision = evaluateItemDecision(parsed);
  assert.equal(decision.role, "crafting_base");
  assert.ok(
    decision.lockedFilters.some((f) => f.id === "rarity_magic"),
    "마법 베이스 검색 시 희귀 매물 혼입을 막는 마법 희귀도 잠금이 있어야 한다",
  );
  assert.ok(
    decision.uncertaintyNotesKo.some((n) => n.includes("Ctrl+Alt+C")),
    "일반 복사에서는 Ctrl+Alt+C 안내가 포함되어야 한다",
  );
});

const advancedRareRing = [
  "Item Class: Rings",
  "Rarity: Rare",
  "Storm Spiral",
  "Ruby Ring",
  "--------",
  "Item Level: 81",
  "--------",
  '{ Implicit Modifier "Ruby" }',
  "+28% to Fire Resistance (implicit)",
  "--------",
  '{ Prefix Modifier "Hale" (Tier: 2) }',
  "+96 to maximum Life",
  '{ Suffix Modifier "of the Magma" (Tier: 1) }',
  "+44% to Fire Resistance",
  '{ Suffix Modifier "of the Tempest" (Tier: 2) }',
  "+36% to Lightning Resistance",
].join("\n");

test("시세 패널은 감정된 데스크톱 장비에서만 실시간 매물을 맨 위에 표시한다", async (t) => {
  const server = await createServer({
    root: path.resolve(__dirname, ".."),
    configFile: false,
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  t.after(() => server.close());
  const { ItemDecisionCard } = await server.ssrLoadModule("/src/overlay/ItemDecisionCard.tsx");
  const desktop = { onLiveTradeSearch: assert.fail };
  const unique = "Item Class: Belts\nRarity: Unique\nHeadhunter\nHeavy Belt\n--------\nItem Level: 84";
  function sections(raw, props = {}) {
    const parsed = parseItemClipboard(raw);
    const html = renderToStaticMarkup(createElement(ItemDecisionCard, {
      game: "poe2", lang: "en", parsed, decision: evaluateItemDecision(parsed),
      activeLeague: "Standard", onLoadCraftCandidates: assert.fail, ...props,
    }));
    const panel = html.split('class="ov-market-panel">')[1];
    assert.ok(panel);
    if (props.onLiveTradeSearch && !parsed.unidentified) {
      assert.match(panel.slice(0, 80), /^<div class="ov-section ov-live-section"/);
    }
    return panel.match(/ov-live-section|Trade Filter Draft|ov-craft-section|League Reference|Valuation|ov-action-section/g);
  }
  assert.deepEqual(sections(advancedRareRing, desktop), [
    "ov-live-section", "Trade Filter Draft", "ov-craft-section", "Valuation", "ov-action-section",
  ]);
  assert.deepEqual(sections(advancedRareRing), [
    "Valuation", "Trade Filter Draft", "ov-craft-section", "ov-action-section",
  ]);
  const economy = { loading: true, data: null };
  assert.deepEqual(sections(unique, { ...desktop, economy }), [
    "ov-live-section", "Trade Filter Draft", "League Reference", "ov-action-section",
  ]);
  assert.deepEqual(sections(unique, { economy }), ["League Reference", "Trade Filter Draft", "ov-action-section"]);
  assert.deepEqual(sections(unique + "\n--------\nUnidentified", { ...desktop, economy }), [
    "League Reference", "Trade Filter Draft", "ov-action-section",
  ]);
});

test("영문 고급 복사(Ctrl+Alt+C) 희귀 반지: 빈 접사 확정 + 내 빌드 잠금 저항(화염)은 절대 완화하지 않음", () => {
  const parsed = parseItemClipboard(advancedRareRing);
  assert.equal(parsed.lang, "en");
  assert.equal(parsed.copyKind, "advanced");
  assert.equal(parsed.rarity, "rare");
  assert.equal(parsed.category, "ring");
  assert.equal(parsed.affixCapacity.certainty, "confirmed");
  assert.equal(parsed.affixCapacity.usedPrefixes, 1);
  assert.equal(parsed.affixCapacity.usedSuffixes, 2);
  assert.equal(parsed.affixCapacity.openPrefixes, 2);
  assert.equal(parsed.affixCapacity.openSuffixes, 1);
  assert.equal(parsed.implicitMods.length, 1);
  assert.equal(parsed.explicitMods.length, 3);
  assert.equal(parsed.explicitMods[1].tier, 1);

  // 화염 저항이 내 빌드에서 잠겨 있으면 화염 대신 잠기지 않은 번개 저항만 완화 후보로 제시해야 한다.
  const decisionLockedFire = evaluateItemDecision(parsed, { lockedResistances: ["fire"] });
  assert.equal(decisionLockedFire.role, "crafting_base");
  assert.ok(decisionLockedFire.relaxSuggestion?.labelEn.includes("Lightning Res"));
  assert.ok(!decisionLockedFire.relaxSuggestion?.labelEn.includes("Fire Res"));

  // 화염·번개 모두 잠겨 있으면 원소 저항 합산 완화 제안을 하지 않고 3순위 옵션 완화로 전환해야 한다.
  const decisionLockedBoth = evaluateItemDecision(parsed, { lockedResistances: ["fire", "lightning"] });
  assert.ok(!decisionLockedBoth.relaxSuggestion?.labelEn.includes("pseudo total elemental res"));
});

test("한글 고유 장비(타락 vs 미타락): unique_reference 역할 + 타락 고정 필터 반영", () => {
  const sample = [
    "아이템 종류: 허리띠",
    "아이템 희귀도: 고유",
    "헤드헌터",
    "무거운 허리띠",
    "--------",
    "아이템 레벨: 84",
    "--------",
    "힘 +35 (고정)",
    "--------",
    "최대 생명력 +52",
    "타락",
  ].join("\n");

  const parsed = parseItemClipboard(sample);
  assert.equal(parsed.rarity, "unique");
  assert.equal(parsed.name, "헤드헌터");
  assert.equal(parsed.baseType, "무거운 허리띠");
  assert.equal(parsed.corrupted, true);

  const decision = evaluateItemDecision(parsed);
  assert.equal(decision.role, "unique_reference");
  const corruptedLock = decision.lockedFilters.find((f) => f.id === "corrupted");
  assert.ok(corruptedLock);
  assert.equal(corruptedLock.valueText, "타락");
});

test("한글 화폐 / 영혼 핵: exchange_currency 역할 분류", () => {
  const sample = [
    "아이템 종류: 중첩 가능 화폐",
    "아이템 희귀도: 화폐",
    "신성한 오브",
    "--------",
    "중첩 개수: 1/20",
  ].join("\n");

  const parsed = parseItemClipboard(sample);
  assert.equal(parsed.rarity, "currency");
  assert.equal(parsed.category, "currency");
  const decision = evaluateItemDecision(parsed);
  assert.equal(decision.role, "exchange_currency");
});

test("미확인 아이템: 판정 보류(uncertain) 및 빈 접사 unknown 유지", () => {
  const sample = [
    "아이템 종류: 반지",
    "아이템 희귀도: 희귀",
    "자수정 반지",
    "--------",
    "아이템 레벨: 80",
    "--------",
    "미확인",
  ].join("\n");

  const parsed = parseItemClipboard(sample);
  assert.equal(parsed.unidentified, true);
  assert.equal(parsed.affixCapacity.certainty, "unknown");
  const decision = evaluateItemDecision(parsed);
  assert.equal(decision.role, "uncertain");
});

test("PoE 2 공식 한국어 문구(희귀도:/아이템 희귀도:, 생명력 최대치 +92, 모든 번개 주문 스킬 레벨 +5, 치명타 명중 확률)를 정확히 인식한다", () => {
  const sample = [
    "아이템 종류: 반지",
    "희귀도: 희귀",
    "폭풍의 고리",
    "루비 반지",
    "--------",
    "아이템 레벨: 81",
    "--------",
    "화염 저항 +25% (고정)",
    "--------",
    "생명력 최대치 +92",
    "치명타 명중 확률 35% 증가",
    "화염 저항 +38%",
  ].join("\n");

  assert.equal(looksLikeItemClipboard(sample), true);
  const parsed = parseItemClipboard(sample);
  assert.equal(parsed.rarity, "rare");
  assert.equal(parsed.name, "폭풍의 고리");
  assert.equal(parsed.baseType, "루비 반지");

  const decision = evaluateItemDecision(parsed, { lockedResistances: ["fire"] });
  assert.equal(decision.role, "finished_rare");
  assert.ok(decision.highlights.some((h) => h.key === "life" && h.isHighValue));
  assert.ok(decision.highlights.some((h) => h.key === "crit_chance" && h.isHighValue));

  const wandSample = [
    "아이템 종류: 마법봉",
    "아이템 희귀도: 마법",
    "번개 마법봉",
    "--------",
    "아이템 레벨: 82",
    "--------",
    "모든 번개 주문 스킬 레벨 +5",
  ].join("\n");
  const wandDecision = evaluateItemDecision(parseItemClipboard(wandSample));
  assert.equal(wandDecision.role, "crafting_base");
  assert.ok(wandDecision.highlights.some((h) => h.key === "skill_level" && h.isHighValue));
});

test("실제 PoE 2 한국어 클라이언트 Ctrl+Alt+C 실물 복사(룬 문자 손아귀 / 철제 반지)를 100% 정확히 파싱한다", () => {
  const realSample = [
    "아이템 종류: 반지",
    "아이템 희귀도: 희귀",
    "룬 문자 손아귀",
    "철제 반지",
    "--------",
    "요구 사항: 레벨 12",
    "--------",
    "아이템 레벨: 17",
    "--------",
    "{ 고정 속성 부여 — 피해, 물리, 공격 }",
    "공격 시 물리 피해 1~4 추가",
    "--------",
    '{ 접두어 속성 부여 "윤이 나는" (등급: 8) — 피해, 물리, 공격 }',
    "공격 시 물리 피해 2(2-3)~4(4-6) 추가",
    '{ 접두어 속성 부여 "타닥대는" (등급: 7) — 피해, 원소, 번개, 공격 }',
    "공격 시 번개 피해 1~21(16-22) 추가",
    '{ 접두어 속성 부여 "충전된" (등급: 6) — 피해, 원소, 번개 }',
    "번개 피해 9(8-12)% 증가",
    '{ 접미어 속성 부여 "- 흡수" (등급: 6) — 마나 }',
    "처치한 적 하나당 마나 2(2-3) 획득",
    '{ 접미어 속성 부여 "- 새끼용" (등급: 8) — 원소, 화염, 저항 }',
    "화염 저항 +8(6-10)%",
  ].join("\n");

  const parsed = parseItemClipboard(realSample);
  assert.equal(parsed.lang, "ko");
  assert.equal(parsed.copyKind, "advanced");
  assert.equal(parsed.name, "룬 문자 손아귀");
  assert.equal(parsed.baseType, "철제 반지");
  assert.equal(parsed.itemLevel, 17);
  assert.equal(parsed.implicitMods.length, 1);
  assert.equal(parsed.implicitMods[0].text, "공격 시 물리 피해 1~4 추가");
  assert.equal(parsed.explicitMods.length, 5);
  assert.equal(parsed.explicitMods[0].text, "공격 시 물리 피해 2~4 추가");
  assert.equal(parsed.explicitMods[0].tier, 8);
  assert.equal(parsed.explicitMods[1].text, "공격 시 번개 피해 1~21 추가");
  assert.equal(parsed.explicitMods[2].text, "번개 피해 9% 증가");
  assert.equal(parsed.affixCapacity.certainty, "confirmed");
  assert.equal(parsed.affixCapacity.usedPrefixes, 3);
  assert.equal(parsed.affixCapacity.usedSuffixes, 2);
  assert.equal(parsed.affixCapacity.openPrefixes, 0);
  assert.equal(parsed.affixCapacity.openSuffixes, 1);
});

const rareQuarterstaffHeader = [
  "아이템 종류: 육척봉",
  "아이템 희귀도: 희귀",
  "고통 주문",
  "우아한 육척봉",
  "--------",
  "아이템 레벨: 81",
  "--------",
];

test("PoE 2 고급 복사는 훼손된 접미어를 따로 세고 고정 속성과 화염 인챈트를 유지한다", () => {
  const sample = [
    ...rareQuarterstaffHeader,
    "화염 피해 15~26 추가 (enchant)",
    "--------",
    "{ 고정 속성 부여 — 피해, 물리, 공격 }",
    "공격 시 물리 피해 1~4 추가",
    "--------",
    '{ 접두어 속성 부여 "번뜩이는" (등급: 5) — 피해, 물리, 공격 }',
    "물리 피해 17(13-20)~30(23-34) 추가",
    '{ 훼손된 접미어 속성 부여 "- 울라만" — 자원, 생명력 }',
    "스킬의 마나 소모의 16(15-20)%가 생명력 소모로 전환",
    '{ 접미어 속성 부여 "- 광휘" (등급: 1) — 공격 }',
    "정확도 +114",
    "시야 반경 10% 증가",
    "--------",
    "메모: ~b/o 9 divine",
  ].join("\n");

  for (const qualifier of ["훼손된", "훼손", "훼손됨", "모독된"]) {
    const parsed = parseItemClipboard(sample.replace("훼손된", qualifier));
    assert.equal(parsed.hasDesecrated, true, qualifier);
    assert.deepEqual(parsed.enchantMods.map((m) => m.text), ["화염 피해 15~26 추가"]);
    assert.deepEqual(parsed.implicitMods.map((m) => m.text), ["공격 시 물리 피해 1~4 추가"]);
    assert.deepEqual(parsed.explicitMods.map((m) => [m.text, m.affixSide, m.isDesecrated]), [
      ["물리 피해 17~30 추가", "prefix", false],
      ["스킬의 마나 소모의 16%가 생명력 소모로 전환", "suffix", true],
      ["정확도 +114", "suffix", false],
      ["시야 반경 10% 증가", "suffix", false],
    ]);
    assert.equal(parsed.explicitMods[1].affixName, "- 울라만");
    assert.equal(parsed.explicitMods[1].tier, null);
    assert.equal(parsed.explicitMods[2].tier, 1);
    assert.equal(parsed.affixCapacity.certainty, "confirmed");
    assert.equal(parsed.affixCapacity.usedPrefixes, 1);
    assert.equal(parsed.affixCapacity.usedSuffixes, 2);
    assert.equal(parsed.affixCapacity.openSuffixes, 1);
    assert.deepEqual(parsed.unrecognizedSections, []);
  }
});

test("PoE 2 일반 복사는 훼손·모독 태그만 제거하고 해당 줄에 표시한다", () => {
  for (const tag of ["훼손된", "훼손", "훼손됨", "모독", "모독됨", "desecrated"]) {
    const parsed = parseItemClipboard([
      ...rareQuarterstaffHeader,
      `치명타 확률 22% 증가 (${tag})`,
      "냉기 저항 +23%",
    ].join("\n"));
    assert.equal(parsed.hasDesecrated, true, tag);
    assert.deepEqual(parsed.explicitMods.map((m) => [m.text, m.isDesecrated]), [
      ["치명타 확률 22% 증가", true],
      ["냉기 저항 +23%", false],
    ]);
  }
});

test("별도 훼손됨은 아이템에만 표시하고 한·영 보관함 가격 메모는 옵션에서 제외한다", () => {
  for (const lines of [
    ["메모: ~b/o 9 divine", "--------", "훼손됨"],
    ["--------", "훼손됨", "--------", "Note: ~price 9 divine"],
  ]) {
    const parsed = parseItemClipboard([...rareQuarterstaffHeader, "공격 속도 27% 증가", ...lines].join("\n"));
    assert.equal(parsed.hasDesecrated, true);
    assert.deepEqual(parsed.explicitMods.map((m) => [m.text, m.isDesecrated]), [["공격 속도 27% 증가", false]]);
    assert.deepEqual(parsed.unrecognizedSections, []);
  }
});

test("실제 PoE 2 한국어 고유 갑옷 Ctrl+Alt+C 실물 복사(다레소의 저항 / 검투사 방어구)와 플레이버 텍스트를 정상 파싱한다", () => {
  const realUnique = [
    "아이템 종류: 갑옷",
    "아이템 희귀도: 고유",
    "다레소의 저항",
    "검투사 방어구",
    "--------",
    "방어도: 595 (augmented)",
    "회피: 542 (augmented)",
    "--------",
    "요구 사항: 레벨 58, 51 힘, 51 민첩",
    "--------",
    "아이템 레벨: 70",
    "--------",
    "{ 고정 속성 부여 }",
    "적에게 명중당할 시 영광 1 생성",
    "--------",
    "{ 고유 속성 부여 — 방어도, 회피 }",
    "방어도 및 회피 143(120-160)% 증가",
    "{ 고유 속성 부여 — 능력치 }",
    "힘 및 민첩 +20(10-20)",
    "{ 고유 속성 부여 }",
    "격분 충전을 소모할 때마다 다레소의 춤 1 획득",
    "{ 고유 속성 부여 }",
    "명중으로 피해를 받을 때 다레소의 춤 1 상실",
    "{ 고유 속성 부여 }",
    "원소 피해 명중을 튕겨낼 확률 5%당 해당 원소 피해에 적용되는 방어도의 비율 +5%",
    "--------",
    "다레소는 박자에 맞춰 움직이며 바르쿨의 분노를 피했다. 바르쿨은 도끼를",
    "휘두르고 또 휘두르며 맹목적으로 전진하다 다레소의 함정에 빠졌다.",
    "바르쿨은 투기장의 여느 야수들처럼 다레소에게 배가 갈렸고, 손에서 도끼를 떨어뜨렸다.",
  ].join("\n");

  const parsed = parseItemClipboard(realUnique);
  assert.equal(parsed.rarity, "unique");
  assert.equal(parsed.name, "다레소의 저항");
  assert.equal(parsed.baseType, "검투사 방어구");
  assert.equal(parsed.copyKind, "advanced");
  assert.equal(parsed.itemLevel, 70);
  assert.equal(parsed.implicitMods.length, 1);
  assert.equal(parsed.explicitMods.length, 5);
  assert.equal(parsed.properties.length, 2);
  assert.equal(parsed.properties[0].label, "방어도");
  assert.equal(parsed.properties[0].value, "595");
  assert.equal(parsed.properties[0].augmented, true);
  assert.equal(parsed.requirementsText, "레벨 58, 51 힘, 51 민첩");
  assert.ok(parsed.flavourText && parsed.flavourText.includes("다레소는 박자에 맞춰 움직이며"));
  assert.equal(parsed.unrecognizedSections.length, 0);
  // 가변 수치 구간(143/120-160 -> 58%, 20/10-20 -> 100% MAX) 롤 완성도 계산 검증
  assert.equal(parsed.explicitMods[0].rollPct, 58);
  assert.equal(parsed.explicitMods[1].rollPct, 100);
  const decision = evaluateItemDecision(parsed);
  assert.equal(decision.role, "unique_reference");
  assert.equal(decision.rollSummary.overallPct, 79);
  assert.equal(decision.rollSummary.perfectCount, 1);
  assert.equal(decision.implicitRows.length, 1);
  assert.equal(decision.modRows.length, 5);
  assert.equal(decision.modRows[1].valueTier, "core");
  assert.equal(decision.modRows[1].defaultChecked, true);

  // 불변 고정값(영광 1 생성, 다레소의 춤 1 획득/상실, 5%당 +5%)에는 수치 조절 스펙(슬라이더·입력)이 절대 생기면 안 된다.
  assert.equal(decision.implicitRows[0].numericSpec, null, "고정 속성 '영광 1 생성'은 불변값이므로 조절 불가여야 한다");
  assert.equal(decision.modRows[2].numericSpec, null, "다레소의 춤 1 획득은 불변값이므로 조절 불가여야 한다");
  assert.equal(decision.modRows[3].numericSpec, null, "다레소의 춤 1 상실은 불변값이므로 조절 불가여야 한다");
  assert.equal(decision.modRows[4].numericSpec, null, "5%당 +5% 고유 고정 효과는 조절 불가여야 한다");

  // 가변 롤이 있는 두 줄만 정확한 수치 스펙을 가진다.
  assert.deepEqual(decision.modRows[0].numericSpec, {
    value: 143,
    min: 120,
    max: 160,
    step: 1,
    decimals: 0,
    unitSuffix: "%",
    hasExactRange: true,
  });
  assert.deepEqual(decision.modRows[1].numericSpec, {
    value: 20,
    min: 10,
    max: 20,
    step: 1,
    decimals: 0,
    unitSuffix: "",
    hasExactRange: true,
  });
});

test("정규식 엣지케이스: 속성명과 동일한 단어로 시작하는 명시 옵션·태그·음수/소수/콤마/범위를 누락 없이 파싱한다", () => {
  const sample = [
    "아이템 종류: 갑옷",
    "아이템 희귀도: 희귀",
    "천둥의 외투",
    "끔찍한 로브",
    "--------",
    "에너지 보호막: 316 (강화됨)",
    "--------",
    "요구 사항:",
    "레벨: 78",
    "지능: 151 (미충족)",
    "--------",
    "아이템 레벨: 82",
    "--------",
    "방어도 85% 증가 (분열됨)",
    "에너지 보호막 85% 증가 (모독됨)",
    "정신력 +45",
    "공격 명중 시 받는 물리 피해 -4(-10--4)",
    "공격 시 물리 피해 12~24 추가",
    "플라스크가 초당 0.57(0.57-0.62) 충전 획득",
    "명중률 +1,250",
  ].join("\n");

  const parsed = parseItemClipboard(sample);
  assert.equal(parsed.explicitMods.length, 7, "방어도/에너지 보호막/정신력 등으로 시작하는 명시 옵션이 속성 정규식에 오탐으로 잘리면 안 된다");
  assert.equal(parsed.hasFractured, true);
  assert.equal(parsed.hasDesecrated, true);
  assert.equal(parsed.explicitMods[0].text, "방어도 85% 증가");
  assert.equal(parsed.explicitMods[1].text, "에너지 보호막 85% 증가");
  assert.equal(parsed.explicitMods[2].text, "정신력 +45");
  assert.equal(parsed.explicitMods[3].text, "공격 명중 시 받는 물리 피해 -4");
  assert.deepEqual(parsed.explicitMods[3].numbers, [-4]);
  assert.deepEqual(parsed.explicitMods[4].numbers, [12, 24]);
  assert.deepEqual(parsed.explicitMods[5].numbers, [0.57]);
  assert.deepEqual(parsed.explicitMods[6].numbers, [1250]);

  const decision = evaluateItemDecision(parsed);
  assert.equal(decision.role, "crafting_base", "분열 미타락 장비는 제작용 베이스로 분류되어야 한다");
  assert.ok(decision.highlights.some((h) => h.key === "spirit" && h.isHighValue));
  assert.ok(decision.highlights.some((h) => h.key === "es" && h.isHighValue));
  assert.ok(decision.highlights.some((h) => h.key === "flat_damage"));
});

test("툴팁 옵션 Diff 시각 구분 불변량: 신규(NEW)와 기존 수치 상승(+N)은 서로 다른 색상 규칙을 유지한다", () => {
  const css = fs.readFileSync(path.resolve(__dirname, "../src/styles.css"), "utf8");
  const addedMatch = /\.poe-tt-mod\.is-diff-added\s*\{[^}]*color:\s*([^;]+);/.exec(css);
  const upgradedMatch = /\.poe-tt-mod\.is-diff-upgraded\s*\{[^}]*color:\s*([^;]+);/.exec(css);
  assert.ok(addedMatch && upgradedMatch, "is-diff-added와 is-diff-upgraded 각각 독립 색상 선언이 있어야 한다");
  assert.notEqual(
    addedMatch[1].trim().toLowerCase(),
    upgradedMatch[1].trim().toLowerCase(),
    "신규(NEW)와 수치 상승(+N)이 같은 색으로 뭉개지면 안 된다",
  );
  assert.ok(css.includes(".poe-tt-mod.is-diff-added .poe-tt-diff-badge"));
  assert.ok(css.includes(".poe-tt-mod.is-diff-upgraded .poe-tt-diff-badge"));
});

test("경량 오버레이 번들 불변량: src/overlay/* 는 Three.js·PassiveTree·DbWorkspace 등 무거운 모듈을 import하지 않는다", () => {
  const overlayDir = path.resolve(__dirname, "../src/overlay");
  const files = fs.readdirSync(overlayDir).filter((f) => /\.(ts|tsx)$/.test(f));
  assert.ok(files.length >= 3);
  const forbidden = /(?:from\s+["']three["']|PassiveTree|DbWorkspace|GuideEditor|SinAdvisor)/;
  for (const file of files) {
    const src = fs.readFileSync(path.join(overlayDir, file), "utf8");
    assert.equal(forbidden.test(src), false, `${file} must stay lightweight without heavy web modules`);
  }
});

test("아이템 의사결정 카드·스크롤바 시각 불변량: 실제 화폐 오브 이미지 사용, AI 장식 아이콘 금지, 다크 브론즈 스크롤바 적용", () => {
  const cardSrc = fs.readFileSync(path.resolve(__dirname, "../src/overlay/ItemDecisionCard.tsx"), "utf8");
  const sliderSrc = fs.readFileSync(path.resolve(__dirname, "../src/components/RollSliderControl.tsx"), "utf8");
  const modalSrc = fs.readFileSync(path.resolve(__dirname, "../src/components/ItemCompareModal.tsx"), "utf8");
  const css = fs.readFileSync(path.resolve(__dirname, "../src/styles.css"), "utf8");

  // 실제 화폐 오브 이미지(디바인·카오스·엑잘티드) 연결 및 파일 실존 + 크기 통일 확인
  for (const orb of ["divine.webp", "chaos.webp", "exalted.webp"]) {
    assert.ok(cardSrc.includes(orb), `ItemDecisionCard.tsx must import ${orb}`);
    const orbPath = path.resolve(__dirname, "../src/assets/currency", orb);
    assert.ok(fs.existsSync(orbPath) && fs.statSync(orbPath).size > 500, `${orb} asset must exist`);
  }
  assert.ok(
    cardSrc.includes("width={24}") && cardSrc.includes("height={24}"),
    "Currency orb icons must use a unified 24x24 size",
  );

  // AI 느낌의 장식용 루시드 아이콘 재유입 차단
  const forbiddenIcons = /\b(Sparkles|Coins|ShieldAlert|HelpCircle|SlidersHorizontal|ClipboardPaste)\b/;
  assert.equal(forbiddenIcons.test(cardSrc), false, "ItemDecisionCard.tsx must not use decorative AI-style icons");
  assert.equal(forbiddenIcons.test(sliderSrc), false, "RollSliderControl.tsx must not use decorative AI-style icons");
  assert.equal(forbiddenIcons.test(modalSrc), false, "ItemCompareModal.tsx must not use decorative AI-style icons");

  // 전역 다크 color-scheme 및 커스텀 다크 브론즈 스크롤바 유지
  assert.ok(css.includes("color-scheme: dark;"), "styles.css must set color-scheme: dark");
  assert.ok(css.includes("*::-webkit-scrollbar-thumb"), "styles.css must style custom webkit scrollbar thumb");
  assert.ok(css.includes("@supports not selector(::-webkit-scrollbar)"), "Firefox scrollbar fallback must not override Blink webkit scrollbar");

  // 시세 판단 기본 + 온디맨드 비교 + 롤 슬라이더·직접 입력 동시 지원 불변량
  assert.ok(
    modalSrc.includes('useState<ModalView>("price")'),
    "ItemCompareModal must open in price-check view by default",
  );
  const cardAndSliderSrc = `${cardSrc}\n${sliderSrc}`;
  assert.ok(
    cardSrc.includes("RollSliderControl") &&
      cardAndSliderSrc.includes('type="range"') &&
      cardAndSliderSrc.includes('type="number"'),
    "ItemDecisionCard must provide both roll slider (range) and direct numeric input (number)",
  );
  // 툴팁 중앙 대칭 정렬 + 단일 규격 84×26px 숫자 입력 + 단일 헤더 모달 + 타락/iLvl 필터 불변량
  const cardCss = fs.readFileSync(path.resolve(__dirname, "../src/overlay/ItemDecisionCard.css"), "utf8");
  const sliderCss = fs.readFileSync(path.resolve(__dirname, "../src/components/RollSliderControl.css"), "utf8");
  const combinedCardCss = `${cardCss}\n${sliderCss}`;
  assert.ok(
    cardCss.includes("grid-template-columns: 20px minmax(0, 1fr) 20px"),
    "Tooltip mod rows must use a symmetric 20px-1fr-20px grid so centered text aligns with header/properties",
  );
  assert.ok(
    cardCss.includes(".ov-tt-mod-row.has-tier-col") &&
      cardCss.includes("grid-template-columns: 20px 58px minmax(0, 1fr)"),
    "Tooltip mod rows with tiers must render a dedicated tier column immediately to the right of the checkbox",
  );
  assert.ok(
    cardSrc.includes("ov-tt-tier-col") &&
      cardSrc.includes("ov-tt-tier-badge") &&
      !cardSrc.includes("ov-tt-meta-txt") &&
      cardSrc.indexOf('className="ov-mod-check"') < cardSrc.indexOf("ov-tt-tier-col") &&
      cardSrc.indexOf("ov-tt-tier-col") < cardSrc.indexOf('className="ov-tt-mod-center"'),
    "Tier badge must sit in its dedicated column right after the checkbox, not inline to the right of mod text",
  );
  assert.ok(
    combinedCardCss.includes("width: 84px;") && combinedCardCss.includes("height: 26px;"),
    "All numeric min inputs (.ov-min-edit) must share a unified 84x26px box size",
  );
  assert.ok(
    cardSrc.includes("ov-tt-ilvl-row") &&
      cardAndSliderSrc.includes("ov-tt-control-grid") &&
      cardAndSliderSrc.includes("ov-min-edit") &&
      cardSrc.includes("is-corrupt") &&
      cardSrc.includes("ov-trend-trigger") &&
      cardSrc.includes("PriceTrendModal"),
    "ItemDecisionCard must align tooltip inputs in ov-tt-control-grid, style Corrupted in red, and open PriceTrendModal",
  );
  assert.equal(cardSrc.includes("만땅"), false, "ItemDecisionCard must use MAX consistently instead of 만땅");
  assert.equal(cardSrc.includes("poe.ninja"), false, "ItemDecisionCard must not surface poe.ninja branding in user copy");
  assert.ok(
    !modalSrc.includes("item-cmp-rawbar") && modalSrc.includes("item-cmp-seg"),
    "ItemCompareModal must consolidate mode switching into the single modal header without redundant rawbar",
  );
});

test("일자별 시세 추이 역산(buildDailyTrendSeries): 2일(리그 초반)·7일(PoE 1) 가격 역산과 전일 대비 비율 계산을 정확히 검증한다", () => {
  // 2026-12-14 09:00 KST (= 2026-12-14T00:00:00Z) 기준
  const anchorSec = Date.UTC(2026, 11, 14, 0, 0, 0) / 1000;

  // PoE 2 다레소의 저항 (2일치: [0, 13.8], 현재 7.97 Ex)
  const daresso = buildDailyTrendSeries([0, 13.8], 7.97, anchorSec, 13.8);
  assert.ok(daresso);
  assert.equal(daresso.points.length, 2);
  assert.equal(daresso.hasEstimatedPrices, true);
  assert.equal(daresso.points[0].daysAgo, 1);
  assert.equal(daresso.points[1].daysAgo, 0);
  assert.ok(Math.abs((daresso.points[0].estimatedPrice ?? 0) - 7.0035) < 0.01);
  assert.equal(daresso.points[1].estimatedPrice, 7.97);
  assert.equal(daresso.points[0].pctFromPrev, null);
  assert.ok(Math.abs((daresso.points[1].pctFromPrev ?? 0) - 13.8) < 0.01);

  // PoE 1 Mageblood (7일치: [0, 9.15, 15.23, 21.61, 31.89, 22.27, 21.55], 현재 320 Div)
  const mb = buildDailyTrendSeries([0, 9.15, 15.23, 21.61, 31.89, 22.27, 21.55], 320, anchorSec, 21.55);
  assert.ok(mb);
  assert.equal(mb.points.length, 7);
  assert.equal(mb.maxPointIndex, 4, "5일차(+31.89%)가 기간 최고점이어야 한다");
  assert.equal(mb.minPointIndex, 0, "기준일(0%)이 기간 최저점이어야 한다");
  assert.ok(Math.abs((mb.points[0].estimatedPrice ?? 0) - 263.266) < 0.05);
  assert.ok(Math.abs((mb.points[4].estimatedPrice ?? 0) - 347.22) < 0.1);
  // 2일차 -> 3일차 전일 대비 변동률은 단순 차감(6.08%)이 아니라 실제 비율(1.1523/1.0915 - 1 ≈ +5.57%)이어야 한다.
  assert.ok(Math.abs((mb.points[2].pctFromPrev ?? 0) - 5.57) < 0.05);

  // 극단적 폭락(-100% 이하)에서는 NaN/Infinity 없이 추정 가격만 null로 안전 처리한다.
  const crashed = buildDailyTrendSeries([0, -100], 1, anchorSec, -100);
  assert.ok(crashed);
  assert.equal(crashed.hasEstimatedPrices, false);
  assert.equal(crashed.points[0].estimatedPrice, null);
});

test("수치 스펙(numericSpec) 경계 검증: 음수 부호·소수 정밀도 보존, 한쪽 고정 혼합 범위 및 일반 복사 고유는 슬라이더 차단", () => {
  const advancedEdge = [
    "아이템 종류: 반지",
    "아이템 희귀도: 희귀",
    "검증 고리",
    "철제 반지",
    "--------",
    "아이템 레벨: 82",
    "--------",
    '{ 접두어 속성 부여 "A" (등급: 3) }',
    "공격 명중 시 받는 물리 피해 -4(-10--4)",
    '{ 접두어 속성 부여 "B" (등급: 2) }',
    "플라스크가 초당 0.57(0.57-0.62) 충전 획득",
    '{ 접두어 속성 부여 "C" (등급: 7) }',
    "공격 시 번개 피해 1~21(16-22) 추가",
    '{ 접두어 속성 부여 "D" (등급: 8) }',
    "공격 시 물리 피해 2(2-3)~4(4-6) 추가",
  ].join("\n");

  const edgeDecision = evaluateItemDecision(parseItemClipboard(advancedEdge));
  assert.deepEqual(edgeDecision.modRows[0].numericSpec, {
    value: -4,
    min: -10,
    max: -4,
    step: 1,
    decimals: 0,
    unitSuffix: "",
    hasExactRange: true,
  });
  assert.deepEqual(edgeDecision.modRows[1].numericSpec, {
    value: 0.57,
    min: 0.57,
    max: 0.62,
    step: 0.01,
    decimals: 2,
    unitSuffix: "",
    hasExactRange: true,
  });
  assert.equal(
    edgeDecision.modRows[2].numericSpec,
    null,
    "한쪽만 가변인 혼합 범위(1~21(16-22))는 단일 최소값 입력이 왜곡되므로 체크박스만 허용한다",
  );
  assert.deepEqual(edgeDecision.modRows[3].numericSpec, {
    value: 3,
    min: 3,
    max: 4.5,
    step: 0.5,
    decimals: 1,
    unitSuffix: "",
    hasExactRange: true,
  });

  // 일반 복사(Ctrl+C) 고유 장비는 가변/불변 판별이 불가하므로 슬라이더·입력 생성 금지
  const normalUnique = [
    "아이템 종류: 갑옷",
    "아이템 희귀도: 고유",
    "다레소의 저항",
    "검투사 방어구",
    "--------",
    "아이템 레벨: 70",
    "--------",
    "적에게 명중당할 시 영광 1 생성 (고정)",
    "--------",
    "방어도 및 회피 143% 증가",
    "격분 충전을 소모할 때마다 다레소의 춤 1 획득",
  ].join("\n");
  const uniqueNormDecision = evaluateItemDecision(parseItemClipboard(normalUnique));
  assert.equal(uniqueNormDecision.implicitRows[0].numericSpec, null);
  assert.equal(uniqueNormDecision.modRows[0].numericSpec, null);
  assert.equal(uniqueNormDecision.modRows[1].numericSpec, null);
});

test("저등급 초반 희귀(룬 문자 손아귀 iLvl 17, T6~T8)는 초반 육성용(vendor) 판정과 롤 %를 반환한다", () => {
  const sample = [
    "아이템 종류: 반지",
    "아이템 희귀도: 희귀",
    "룬 문자 손아귀",
    "철제 반지",
    "--------",
    "요구 사항: 레벨 12",
    "--------",
    "아이템 레벨: 17",
    "--------",
    '{ 접두어 속성 부여 "윤이 나는" (등급: 8) — 피해, 물리, 공격 }',
    "공격 시 물리 피해 2(2-3)~4(4-6) 추가",
    '{ 접두어 속성 부여 "타닥대는" (등급: 7) — 피해, 원소, 번개, 공격 }',
    "공격 시 번개 피해 1~21(16-22) 추가",
    '{ 접미어 속성 부여 "- 새끼용" (등급: 8) — 원소, 화염, 저항 }',
    "화염 저항 +8(6-10)%",
  ].join("\n");

  const parsed = parseItemClipboard(sample);
  assert.equal(parsed.explicitMods[0].rollPct, 0);
  assert.equal(parsed.explicitMods[1].rollPct, 83);
  assert.equal(parsed.explicitMods[2].rollPct, 50);
  const decision = evaluateItemDecision(parsed);
  assert.equal(decision.marketVerdict.grade, "vendor");
});

test("Tauri 2 권한 정합성: build.rs에 등록된 모든 overlay_* 커맨드가 overlay-local.json에 허용되고 windows는 overlay만 포함한다", () => {
  const buildRs = fs.readFileSync(path.resolve(__dirname, "../../../desktop/src-tauri/build.rs"), "utf8");
  const capJson = JSON.parse(
    fs.readFileSync(
      path.resolve(__dirname, "../../../desktop/src-tauri/capabilities/overlay-local.json"),
      "utf8",
    ),
  );
  assert.deepEqual(capJson.windows, ["overlay"], "원격 main 창에는 권한이 부여되면 안 된다");
  const cmdMatches = Array.from(buildRs.matchAll(/"(overlay_[a-z0-9_]+)"/g), (m) => m[1]);
  assert.ok(cmdMatches.length >= 9, "build.rs에 overlay_* 커맨드가 선언되어 있어야 한다");
  for (const cmd of cmdMatches) {
    const perm = `allow-${cmd.replaceAll("_", "-")}`;
    assert.ok(
      capJson.permissions.includes(perm),
      `overlay-local.json에 ${cmd} 커맨드 권한(${perm})이 누락되었습니다`,
    );
  }
  const overlayUi = fs.readFileSync(
    path.resolve(__dirname, "../../../desktop/src/OverlayApp.tsx"),
    "utf8",
  );
  assert.equal(overlayUi.includes("1회 읽기"), false, "1회 읽기 버튼은 Ctrl+D 통합으로 제거되어야 한다");
  assert.ok(overlayUi.includes("GoogleGIcon"), "Google 로그인 버튼은 공식 Google G 아이콘을 사용해야 한다");
  assert.ok(overlayUi.includes("overlay_set_hotkey"), "사용자 지정 단축키 설정 커맨드가 연결되어 있어야 한다");
  assert.ok(overlayUi.includes("overlay_trade_search"), "사용자 PC 직접 거래소 검색 커맨드가 연결되어 있어야 한다");
});

test("분열된 접미어 헤더({ 분열된 접미어 속성 부여 ... }) 및 속성 (fire)/(augmented) 꼬리표를 정확히 파싱한다", () => {
  const sample = [
    "아이템 종류: 육척봉",
    "아이템 희귀도: 희귀",
    "고통 주문",
    "우아한 육척봉",
    "--------",
    "퀄리티: +20% (augmented)",
    "물리 피해: 204-350 (augmented)",
    "화염 피해: 59-97 (fire)",
    "치명타 명중 확률: 12.00%",
    "초당 공격 횟수: 1.35",
    "--------",
    "요구 사항: 레벨 58, 192 (augmented) 민첩, 77 (augmented) 지능",
    "--------",
    "홈: S S",
    "--------",
    "아이템 레벨: 62",
    "--------",
    '{ 접두어 속성 부여 "화염" (등급: 4) — 피해, 원소, 화염, 공격 }',
    "화염 피해 59(51-64)~97(77-98) 추가",
    '{ 분열된 접미어 속성 부여 "- 광휘" (등급: 1) — 공격 }',
    "공격 속도 22(20-23)% 증가 (fractured)",
  ].join("\n");

  const parsed = parseItemClipboard(sample);
  assert.equal(parsed.unrecognizedSections.length, 0);
  assert.equal(parsed.requirementsText, "레벨 58, 192 민첩, 77 지능");
  assert.equal(
    parsed.properties.find((p) => p.label === "화염 피해")?.value,
    "59-97",
  );
  assert.equal(parsed.hasFractured, true);
  assert.equal(parsed.explicitMods.length, 2);
  assert.equal(parsed.explicitMods[1].affixSide, "suffix");
  assert.equal(parsed.explicitMods[1].tier, 1);
  assert.equal(parsed.explicitMods[1].isFractured, true);
  assert.equal(parsed.explicitMods[1].text, "공격 속도 22% 증가");

  // 아이템 유형별 기본 스탯(pDPS/eDPS/총 DPS/치명/공속/룬 홈) 계산 검증
  assert.equal(parsed.quality, 20);
  assert.equal(parsed.equipmentStats.pdps, 374);
  assert.equal(parsed.equipmentStats.edps, 105.3);
  assert.equal(parsed.equipmentStats.dps, 479.3);
  assert.equal(parsed.equipmentStats.crit, 12);
  assert.equal(parsed.equipmentStats.aps, 1.35);
  assert.equal(parsed.equipmentStats.socketCount, 2);
  assert.equal(parsed.equipmentStats.maxLinks, null);
  assert.equal(parsed.equipmentStats.armour, null);
});

test("PoE 2 공식 한글 무기 분류(쇠뇌·부적·함정 도구)와 원소 태그·스킬 부여·룬 줄을 정확히 분류한다", () => {
  const crossbow = parseItemClipboard(
    [
      "아이템 종류: 쇠뇌",
      "아이템 희귀도: 희귀",
      "폭풍 쇠뇌",
      "팽팽한 석궁",
      "--------",
      "물리 피해: 40-80 (증가)",
      "원소 피해: 24-48 (화염), 15-30 (냉기)",
      "치명타 명중 확률: 5.00%",
      "초당 공격 횟수: 1.60",
      "재장전 시간: 0.75",
      "홈: S S",
      "--------",
      "요구사항: 레벨 45, 50 (증가) 힘, 50 민첩",
      "--------",
      "아이템 레벨: 70",
      "--------",
      "물리 피해 20% 증가 (룬)",
      "--------",
      "볼트 속도 25% 증가 (고정)",
      "--------",
      "물리 피해 110% 증가",
    ].join("\n"),
  );
  assert.equal(crossbow.category, "crossbow");
  assert.equal(crossbow.requirementsText, "레벨 45, 50 힘, 50 민첩");
  assert.equal(crossbow.properties.find((p) => p.label === "원소 피해")?.value, "24-48, 15-30");
  assert.equal(crossbow.properties.find((p) => p.label === "원소 피해")?.augmented, true);
  assert.equal(crossbow.runeMods.length, 1);
  assert.equal(crossbow.runeMods[0].isRune, true);
  assert.equal(crossbow.implicitMods.length, 1);
  assert.equal(crossbow.explicitMods.length, 1);

  const talisman = parseItemClipboard(
    [
      "아이템 종류: 부적",
      "아이템 희귀도: 희귀",
      "야수의 이빨",
      "재껍질 부적",
      "--------",
      "물리 피해: 60-110",
      "치명타 명중 확률: 8.00%",
      "초당 공격 횟수: 1.30",
      "--------",
      "아이템 레벨: 78",
      "--------",
      "스킬 부여: 18레벨 시체 불덩이",
      "--------",
      "공격 속도 18% 증가",
    ].join("\n"),
  );
  assert.equal(talisman.category, "talisman");
  assert.equal(talisman.implicitMods.length, 1);
  assert.equal(talisman.implicitMods[0].text, "스킬 부여: 18레벨 시체 불덩이");
  assert.equal(talisman.explicitMods.length, 1);

  const trap = parseItemClipboard(
    [
      "아이템 종류: 함정 도구",
      "아이템 희귀도: 일반",
      "항아리 덫",
      "--------",
      "아이템 레벨: 65",
    ].join("\n"),
  );
  assert.equal(trap.category, "trap");
});

test("룬 장비 헤더는 화폐나 고유 아이템 이름이 아닌 장비 베이스를 기준으로 결정한다", () => {
  const alloy = parseItemClipboard("아이템 종류: 중첩 가능 화폐\n아이템 희귀도: 화폐\n룬 아버지의 합금");
  const eye = parseItemClipboard("아이템 종류: 방패\n아이템 희귀도: 고유\n룬 아버지의 눈\n덕망 있는 방어자");
  const namedRing = parseItemClipboard("Item Class: Rings\nRarity: Rare\nRuneforged Eye\nRuby Ring");
  assert.equal(alloy.isRunic, false);
  assert.equal(eye.isRunic, false);
  assert.equal(namedRing.isRunic, false);
});

test("룬 장비 헤더는 한영 접두사가 붙은 베이스와 룬 아버지의 갑옷에 적용된다", () => {
  const gloves = parseItemClipboard("아이템 종류: 장갑\n희귀도: 희귀\n강철 손아귀\n특출난 룬벼림 다부진 미트");
  const ring = parseItemClipboard("Item Class: Rings\nRarity: Magic\nSanguine Runeforged Ruby Ring of the Kiln");
  const armour = parseItemClipboard("아이템 종류: 갑옷\n희귀도: 일반\n룬 아버지의 탐욕스러운 사슬옷");
  assert.equal(gloves.isRunic, true);
  assert.equal(ring.isRunic, true);
  assert.equal(armour.isRunic, true);
});

test("클립보드 헤더는 젬·화폐·퀘스트·점술 카드·포일을 구분하되 거래용 분류와 베이스를 보존한다", () => {
  const gem = parseItemClipboard("아이템 종류: 스킬 젬\n희귀도: 젬\n화염구");
  const rune = parseItemClipboard("Item Class: Socketables\nRarity: Normal\nIron Rune");
  const core = parseItemClipboard("아이템 종류: 영혼 핵\n희귀도: 일반\n아즈카파의 영혼 핵");
  const quest = parseItemClipboard("아이템 종류: 퀘스트 아이템\n희귀도: 일반\n약품 상자");
  const card = parseItemClipboard("Item Class: Divination Cards\nRarity: Divination Card\nThe Doctor");
  const foil = parseItemClipboard("Item Class: Belts\nRarity: Relic\nHeadhunter\nLeather Belt");
  assert.equal(gem.headerKind, "gem");
  assert.equal(rune.headerKind, "currency");
  assert.equal(core.headerKind, "currency");
  assert.equal(quest.headerKind, "quest");
  assert.equal(card.headerKind, "currency");
  assert.equal(card.category, "other");
  assert.equal(foil.headerKind, "foil");
  assert.equal(foil.headerSubtitle, "Leather Belt");
  assert.equal(foil.rarity, "unknown");
  assert.equal(foil.baseType, "Headhunter");
});

test("룬숙련 고유(흐림노르의 찬가)의 변경 불가 접미사·룬 헤더 판별과 착용 불가 마법 무기(톱니의 몬탄테) 헤더 파싱을 정확히 처리한다", () => {
  const runicUnique = parseItemClipboard(
    [
      "아이템 종류: 양손 철퇴",
      "아이템 희귀도: 고유",
      "흐림노르의 찬가",
      "룬숙련 참나무 대망치",
      "--------",
      "퀄리티: +1% (augmented)",
      "물리 피해: 198-365 (augmented)",
      "치명타 명중 확률: 5.00%",
      "초당 공격 횟수: 1.05",
      "홈: S S",
      "--------",
      "요구 사항: 레벨 55, 233 힘",
      "--------",
      "아이템 레벨: 73",
      "--------",
      "직접 사용하는 강타 스킬이 추가 여진 유발 — 변경이 불가능한 값",
    ].join("\n"),
  );
  assert.equal(runicUnique.isRunic, true);
  assert.equal(runicUnique.cannotUse, false);
  assert.equal(runicUnique.name, "흐림노르의 찬가");
  assert.equal(runicUnique.baseType, "룬숙련 참나무 대망치");
  assert.equal(
    runicUnique.explicitMods[0].text,
    "직접 사용하는 강타 스킬이 추가 여진 유발",
  );

  const cannotUseMagic = parseItemClipboard(
    [
      "아이템 종류: 양손 검",
      "아이템 희귀도: 마법",
      "아이템 착용 불가. 아이템 효과 미적용",
      "톱니의 몬탄테",
      "--------",
      "물리 피해: 107-160 (augmented)",
      "치명타 명중 확률: 6.50%",
      "초당 공격 횟수: 1.15",
      "--------",
      "요구 사항: 레벨 56, 154 힘, 110 민첩",
      "--------",
      "아이템 레벨: 57",
      "--------",
      "공격 효과 범위 20% 증가 (implicit)",
      "--------",
      "물리 피해 60% 증가",
    ].join("\n"),
  );
  assert.equal(cannotUseMagic.cannotUse, true);
  assert.equal(cannotUseMagic.isRunic, false);
  assert.equal(cannotUseMagic.name, "톱니의 몬탄테");
  assert.equal(cannotUseMagic.baseType, "톱니의 몬탄테");
  const decision = evaluateItemDecision(cannotUseMagic);
  assert.equal(decision.roleLabelKo, "마법 장비");

  // 실물 PoE 2 착용 불가 포맷: 경고 줄 직후 `--------` 구분선이 오고 다음 섹션에 이름·베이스가 위치
  const cannotUseRareSeparated = parseItemClipboard(
    [
      "아이템 종류: 쇠뇌",
      "아이템 희귀도: 희귀",
      "아이템 착용 불가. 아이템 효과 미적용",
      "--------",
      "적의 중심부",
      "거추장스러운 석궁",
      "--------",
      "물리 피해: 44-171 (augmented)",
      "냉기 피해: 3-5 (cold)",
      "치명타 명중 확률: 5.00%",
      "초당 공격 횟수: 1.50",
      "재장전 시간: 0.90",
      "--------",
      "요구 사항: 레벨 54, 127 힘 (unmet), 127 민첩 (unmet)",
      "--------",
      "아이템 레벨: 64",
      "--------",
      "{ 고정 속성 부여 }",
      "쇠뇌 토템 수 제한 +1",
      "--------",
      '{ 접두어 속성 부여 "톱니의" (등급: 6) — 피해, 물리, 공격 }',
      "물리 피해 71(65-84)% 증가",
    ].join("\n"),
  );
  assert.equal(cannotUseRareSeparated.cannotUse, true);
  assert.equal(cannotUseRareSeparated.rarity, "rare");
  assert.equal(cannotUseRareSeparated.category, "crossbow");
  assert.equal(cannotUseRareSeparated.name, "적의 중심부");
  assert.equal(cannotUseRareSeparated.baseType, "거추장스러운 석궁");
  assert.equal(cannotUseRareSeparated.itemLevel, 64);
  assert.equal(cannotUseRareSeparated.implicitMods.length, 1);
  assert.equal(cannotUseRareSeparated.explicitMods.length, 1);

  const cannotUseMagicSeparated = parseItemClipboard(
    [
      "아이템 종류: 양손 검",
      "아이템 희귀도: 마법",
      "아이템 착용 불가. 아이템 효과 미적용",
      "--------",
      "톱니의 몬탄테",
      "--------",
      "물리 피해: 107-160 (augmented)",
      "--------",
      "아이템 레벨: 57",
    ].join("\n"),
  );
  assert.equal(cannotUseMagicSeparated.cannotUse, true);
  assert.equal(cannotUseMagicSeparated.name, "톱니의 몬탄테");
  assert.equal(cannotUseMagicSeparated.baseType, "톱니의 몬탄테");
});

test("초기 거래소 검색 룰: 베이스 고정 기본 ON, 저티어 무기도 피해 옵션 자동 체크(주력 DPS 비활성), 고유 80% 이상 롤만 체크", () => {
  // 1) 실물 스크린샷 사례: 적의 중심부 / 거추장스러운 석궁 (T6~T10 저티어 희귀 석궁)
  const crossbow = parseItemClipboard(
    [
      "아이템 종류: 쇠뇌",
      "아이템 희귀도: 희귀",
      "아이템 착용 불가. 아이템 효과 미적용",
      "--------",
      "적의 중심부",
      "거추장스러운 석궁",
      "--------",
      "물리 피해: 44-171 (augmented)",
      "냉기 피해: 3-5 (cold)",
      "치명타 명중 확률: 5.00%",
      "초당 공격 횟수: 1.50",
      "재장전 시간: 0.90",
      "--------",
      "요구 사항: 레벨 54, 127 힘 (unmet), 127 민첩 (unmet)",
      "--------",
      "아이템 레벨: 64",
      "--------",
      "{ 고정 속성 부여 }",
      "쇠뇌 토템 수 제한 +1",
      "--------",
      '{ 접두어 속성 부여 "약한" (등급: 8) — 피해, 물리, 공격 }',
      "물리 피해 19(15-19)% 증가",
      "정확도 +17(16-20)",
      '{ 접두어 속성 부여 "차가운" (등급: 10) — 피해, 원소, 냉기, 공격 }',
      "냉기 피해 3(2-3)~5(4-6) 추가",
      '{ 접두어 속성 부여 "사나운" (등급: 6) — 피해, 물리, 공격 }',
      "물리 피해 71(65-84)% 증가",
      '{ 접미어 속성 부여 "- 약탈" (등급: 5) — 생명력 }',
      "처치한 적 하나당 생명력 24(19-28) 획득",
      '{ 접미어 속성 부여 "- 흡수" (등급: 4) — 마나 }',
      "처치한 적 하나당 마나 19(15-20) 획득",
    ].join("\n"),
  );
  const xbowDecision = evaluateItemDecision(crossbow);
  assert.equal(xbowDecision.initialFilterPlan.lockBase, true);
  assert.equal(xbowDecision.initialFilterPlan.lockIlvl, false);
  assert.deepEqual(xbowDecision.initialFilterPlan.checkedPropKeys, []);
  assert.equal(xbowDecision.marketVerdict.grade, "budget");
  const checkedTexts = xbowDecision.modRows
    .filter((r) => r.defaultChecked)
    .map((r) => r.mod.text);
  assert.deepEqual(checkedTexts, [
    "물리 피해 19% 증가",
    "냉기 피해 3~5 추가",
    "물리 피해 71% 증가",
  ]);
  assert.equal(xbowDecision.implicitRows[0].defaultChecked, false);

  // 2) 저티어 마법 무기(톱니의 몬탄테 T7): 베이스 고정 + 명시 옵션 체크
  const magicSword = parseItemClipboard(
    [
      "아이템 종류: 양손 검",
      "아이템 희귀도: 마법",
      "아이템 착용 불가. 아이템 효과 미적용",
      "--------",
      "톱니의 몬탄테",
      "--------",
      "물리 피해: 107-160 (augmented)",
      "--------",
      "아이템 레벨: 57",
      "--------",
      '{ 접두어 속성 부여 "톱니의" (등급: 7) — 피해, 물리, 공격 }',
      "물리 피해 60(50-64)% 증가",
    ].join("\n"),
  );
  const magicDecision = evaluateItemDecision(magicSword);
  assert.equal(magicDecision.initialFilterPlan.lockBase, true);
  assert.equal(magicDecision.initialFilterPlan.lockIlvl, false);
  assert.equal(magicDecision.modRows[0].defaultChecked, true);

  // 3) 고유 장비(흐림노르의 찬가): 고정 속성 포함 가변 롤 전체 자동 체크 + 90% 완화, 불변 옵션(여진)만 제외
  const hrimnor = parseItemClipboard(
    [
      "아이템 종류: 양손 철퇴",
      "아이템 희귀도: 고유",
      "흐림노르의 찬가",
      "룬숙련 참나무 대망치",
      "--------",
      "아이템 레벨: 73",
      "--------",
      "{ 고정 속성 부여 — 기절 }",
      "유발하는 기절 축적 37(20-40)% 증가",
      "--------",
      "{ 고유 속성 부여 — 피해, 물리, 공격 }",
      "물리 피해 104(80-120)% 증가",
      "{ 고유 속성 부여 — 능력치 }",
      "힘 +10(10-15)",
      "{ 고유 속성 부여 — 생명력 }",
      "처치한 적 하나당 생명력 14(10-20) 획득",
      "{ 고유 속성 부여 }",
      "직접 사용하는 강타 스킬이 추가 여진 유발 — 변경이 불가능한 값",
    ].join("\n"),
  );
  const hrimnorDecision = evaluateItemDecision(hrimnor);
  assert.equal(hrimnorDecision.initialFilterPlan.lockBase, true);
  assert.equal(hrimnorDecision.initialFilterPlan.filterRatio, 90);
  assert.equal(hrimnorDecision.implicitRows[0].defaultChecked, true);
  assert.deepEqual(
    hrimnorDecision.modRows.filter((r) => r.defaultChecked).map((r) => r.mod.text),
    [
      "물리 피해 104% 증가",
      "힘 +10",
      "처치한 적 하나당 생명력 14 획득",
    ],
  );
  assert.deepEqual(hrimnorDecision.initialFilterPlan.checkedModIds, [
    "imp-0",
    "exp-0",
    "exp-1",
    "exp-2",
  ]);

  // 4) 시그널 매칭이 전혀 없는 잡옵 희귀도 0개 선택 금지(폴백 2개)
  const fallbackRare = parseItemClipboard(
    [
      "아이템 종류: 반지",
      "아이템 희귀도: 희귀",
      "소박한 고리",
      "철제 반지",
      "--------",
      "아이템 레벨: 30",
      "--------",
      "정확도 +24",
      "처치한 적 하나당 생명력 12 획득",
      "처치한 적 하나당 마나 8 획득",
    ].join("\n"),
  );
  const fbDecision = evaluateItemDecision(fallbackRare);
  assert.equal(fbDecision.initialFilterPlan.lockBase, true);
  assert.equal(fbDecision.initialFilterPlan.checkedModIds.length, 2);
});

test("PoE 2 카오스 무기·화살통·무궁한 주얼(A-1/A-2/A-3): 속성·타락 향상 인챈트·안내문 회귀 검증", () => {
  // A-1: 카오스 피해 (chaos) 태그가 속성·DPS로 정상 파싱되고 미해석 구간을 남기지 않는다.
  const chaosBow = parseItemClipboard(
    [
      "아이템 종류: 활",
      "아이템 희귀도: 희귀",
      "공허의 활",
      "광신자 활",
      "--------",
      "카오스 피해: 28-64 (chaos)",
      "치명타 명중 확률: 5.00%",
      "초당 공격 횟수: 1.20",
      "--------",
      "아이템 레벨: 80",
      "--------",
      '{ 접두어 속성 부여 "공허의" (등급: 3) — 피해, 카오스, 공격 }',
      "공격 시 카오스 피해 12(10-14)~28(24-30) 추가",
    ].join("\n"),
  );
  assert.equal(chaosBow.properties[0]?.label, "카오스 피해");
  assert.equal(chaosBow.properties[0]?.value, "28-64");
  assert.equal(chaosBow.properties[0]?.augmented, true);
  assert.equal(chaosBow.equipmentStats.avgDamage, 46);
  assert.equal(chaosBow.equipmentStats.dps, 55.2);
  assert.deepEqual(chaosBow.unrecognizedSections, []);

  // A-2: 화살통 (최대 레벨 N) 스킬 부여, 소수 마나 흡수 롤, 활 장착 안내문 제외
  const quiver = parseItemClipboard(
    [
      "아이템 종류: 화살통",
      "아이템 희귀도: 희귀",
      "폭풍의 화살통",
      "관통 화살통",
      "--------",
      "요구 사항: 레벨 64",
      "--------",
      "아이템 레벨: 81",
      "--------",
      "스킬 부여: 12레벨 마나 폭풍 (최대 레벨 18)",
      "--------",
      '{ 접미어 속성 부여 "- 흡수" (등급: 2) — 마나 }',
      "물리 공격 피해의 8.9(8-10)%를 마나로 흡수",
      "--------",
      "활 장착 시에만 장착할 수 있습니다.",
    ].join("\n"),
  );
  assert.equal(quiver.category, "quiver");
  assert.equal(quiver.implicitMods.length, 1);
  assert.equal(quiver.implicitMods[0].text, "스킬 부여: 12레벨 마나 폭풍 (최대 레벨 18)");
  assert.equal(quiver.implicitMods[0].grantedSkillLevel, 12);
  assert.equal(quiver.implicitMods[0].grantedSkillMaxLevel, 18);
  assert.equal(quiver.explicitMods.length, 1);
  assert.equal(quiver.explicitMods[0].text, "물리 공격 피해의 8.9%를 마나로 흡수");
  assert.deepEqual(quiver.explicitMods[0].rolls, [{ rolled: 8.9, min: 8, max: 10, pct: 45 }]);
  assert.deepEqual(quiver.unrecognizedSections, []);

  // A-3: 무궁한 주얼 — 아이템 레벨 뒤에 중복 사용 제한·적용 반경 + 타락 향상 + 장착/훼손 안내문이 와도 정확히 분류
  const timelessKo = parseItemClipboard(
    [
      "아이템 종류: 주얼",
      "아이템 희귀도: 고유",
      "죽지 않는 증오",
      "무궁한 주얼",
      "--------",
      "아이템 레벨: 79",
      "--------",
      "중복 사용 제한: 1 역사적인 순간",
      "적용 반경: 매우 넓은 반경",
      "--------",
      "{ 타락 향상 — 능력치 }",
      "힘 +4(4-6)",
      "--------",
      "{ 고유 속성 부여 }",
      "바알의 영광을 기리며 4,210명을 제물로 바침",
      "--------",
      "그들의 증오는 세월이 흘러도 식지 않았다.",
      "--------",
      "패시브 스킬 트리에서 포인트를 할당한 주얼 슬롯에 장착하십시오. 우클릭하면 슬롯에서 제거됩니다.",
      "--------",
      "4회 훼손할 수 있습니다.",
      "훼손하면 아이템이 불안정해집니다.",
      "--------",
      "타락",
    ].join("\n"),
  );
  assert.equal(timelessKo.category, "jewel");
  assert.equal(timelessKo.rarity, "unique");
  assert.equal(timelessKo.corrupted, true);
  assert.deepEqual(
    timelessKo.properties.map((p) => `${p.label}: ${p.value}`),
    ["중복 사용 제한: 1 역사적인 순간", "적용 반경: 매우 넓은 반경"],
  );
  assert.equal(timelessKo.enchantMods.length, 1);
  assert.equal(timelessKo.enchantMods[0].text, "힘 +4");
  assert.deepEqual(timelessKo.enchantMods[0].rolls, [{ rolled: 4, min: 4, max: 6, pct: 0 }]);
  assert.equal(timelessKo.explicitMods.length, 1);
  assert.equal(timelessKo.explicitMods[0].text, "바알의 영광을 기리며 4,210명을 제물로 바침");
  assert.equal(timelessKo.flavourText, "그들의 증오는 세월이 흘러도 식지 않았다.");
  assert.deepEqual(timelessKo.unrecognizedSections, []);

  // A-3 영문 변형: 긴 prefix 안내문(Place into ...)과 복합 스탯(Desecration makes this item unstable) 보존 검증
  const timelessEn = parseItemClipboard(
    [
      "Item Class: Jewels",
      "Rarity: Unique",
      "Undying Hate",
      "Timeless Jewel",
      "--------",
      "Limited to: 1 Historic",
      "Radius: Very Large",
      "--------",
      "Item Level: 79",
      "--------",
      "{ Corruption Enhancement — Attribute }",
      "+6(4-6) to Strength",
      "--------",
      "{ Unique Modifier }",
      "Glorifying the defilement of 4,210 souls in tribute to Amanamu",
      "Passives in radius are Conquered by the Abyssals",
      "Desecration makes this item unstable",
      "--------",
      "Place into an allocated Jewel Socket on the Passive Skill Tree. Right click to remove from the Socket.",
      "--------",
      "Can be Desecrated 4 times.",
    ].join("\n"),
  );
  assert.equal(timelessEn.enchantMods.length, 1);
  assert.equal(timelessEn.enchantMods[0].text, "+6 to Strength");
  assert.deepEqual(timelessEn.enchantMods[0].rolls, [{ rolled: 6, min: 4, max: 6, pct: 100 }]);
  assert.equal(timelessEn.explicitMods.length, 3);
  assert.equal(timelessEn.explicitMods[2].text, "Desecration makes this item unstable");
  assert.equal(timelessEn.flavourText, null);
  assert.deepEqual(timelessEn.unrecognizedSections, []);
});

test("접사 헤더(headerId) 단위 판정: 2줄 하이브리드 마법 접두어가 접미어를 탈락시키지 않고, 희귀 T1 하이브리드 1개가 핵심 2개로 과대평가되지 않는다", () => {
  // 1) 마법 2줄 하이브리드 접두어 + 1줄 접미어: 3줄 모두 선택되어야 함(기존 slice(0, 2) 접미어 탈락 버그 회귀)
  const magicHybrid = parseItemClipboard(
    [
      "아이템 종류: 양손 검",
      "아이템 희귀도: 마법",
      "아이템 레벨: 78",
      "--------",
      '{ 접두어 속성 부여 "군주의" (등급: 2) — 피해, 물리, 공격 }',
      "물리 피해 68(65-74)% 증가",
      "정확도 +155(150-174)",
      '{ 접미어 속성 부여 "- 경축" (등급: 1) — 공격, 속도 }',
      "공격 속도 24(23-25)% 증가",
    ].join("\n"),
  );
  assert.equal(magicHybrid.explicitMods.length, 3);
  assert.ok(magicHybrid.explicitMods[0].headerId);
  assert.equal(magicHybrid.explicitMods[0].headerId, magicHybrid.explicitMods[1].headerId);
  assert.notEqual(magicHybrid.explicitMods[0].headerId, magicHybrid.explicitMods[2].headerId);
  const magicDecision = evaluateItemDecision(magicHybrid);
  assert.deepEqual(
    magicDecision.modRows.filter((r) => r.defaultChecked).map((r) => r.mod.text),
    ["물리 피해 68% 증가", "정확도 +155", "공격 속도 24% 증가"],
  );

  // 2) 완성품 희귀(5접사: 빈 접사 1개 -> 제작 베이스 아님)에 T1 2줄 하이브리드 접두어 1개 + 저티어 잡옵 4개:
  //    핵심 접사 1개(2개가 아님)로 집계되어 finished_rare에서 high로 과대평가되지 않는다.
  const rareSingleHybrid = parseItemClipboard(
    [
      "아이템 종류: 양손 검",
      "아이템 희귀도: 희귀",
      "무명 검",
      "몬탄테",
      "--------",
      "아이템 레벨: 82",
      "--------",
      '{ 접두어 속성 부여 "독재자의" (등급: 1) — 피해, 물리, 공격 }',
      "물리 피해 76(75-79)% 증가",
      "정확도 +180(175-200)",
      '{ 접두어 속성 부여 "약한" (등급: 8) — 공격 }',
      "정확도 +24(20-30)",
      '{ 접미어 속성 부여 "- 약탈" (등급: 7) — 생명력 }',
      "처치한 적 하나당 생명력 12(10-15) 획득",
      '{ 접미어 속성 부여 "- 흡수" (등급: 7) — 마나 }',
      "처치한 적 하나당 마나 8(6-10) 획득",
      '{ 접미어 속성 부여 "- 경감" (등급: 7) }',
      "적 기절 한계치 10(8-12)% 감소",
    ].join("\n"),
  );
  const rareDecision = evaluateItemDecision(rareSingleHybrid);
  assert.equal(rareDecision.role, "finished_rare");
  assert.notEqual(
    rareDecision.marketVerdict.grade,
    "high",
    "T1 2줄 하이브리드 접사 1개만으로 핵심 2줄(high)로 과대평가되면 안 된다",
  );
});

test("DB 어픽스 부위별 상대 강도(overlayAffixIndex): PoE 1 +85 생명력은 반지 최상위권(2/8) vs 갑옷 중위권(7/13), PoE 2 일반 복사 희귀도 17%는 단정 금지", () => {
  const poe1Path = path.resolve(__dirname, "../../../out/db/poe1/affixes.json.gz");
  const poe2Path = path.resolve(__dirname, "../../../out/db/poe2/affixes.json.gz");
  assert.ok(fs.existsSync(poe1Path) && fs.existsSync(poe2Path), "로컬 DB affixes.json.gz 번들이 필요합니다");

  const poe1Idx = buildOverlayAffixIndex(JSON.parse(zlib.gunzipSync(fs.readFileSync(poe1Path)).toString("utf8")));
  const poe2Idx = buildOverlayAffixIndex(JSON.parse(zlib.gunzipSync(fs.readFileSync(poe2Path)).toString("utf8")));
  assert.ok(poe1Idx && poe2Idx);

  const poe1Ring = parseItemClipboard(
    [
      "Item Class: Rings",
      "Rarity: Rare",
      "Blood Band",
      "Ruby Ring",
      "--------",
      "Item Level: 84",
      "--------",
      "+85 to maximum Life",
    ].join("\n"),
  );
  const poe1Armour = parseItemClipboard(
    [
      "Item Class: Body Armours",
      "Rarity: Rare",
      "Blood Plate",
      "Astral Plate",
      "--------",
      "Item Level: 84",
      "--------",
      "+85 to maximum Life",
    ].join("\n"),
  );
  const poe1ArmourLow = parseItemClipboard(
    [
      "Item Class: Body Armours",
      "Rarity: Rare",
      "Weak Plate",
      "Astral Plate",
      "--------",
      "Item Level: 84",
      "--------",
      "+35 to maximum Life",
    ].join("\n"),
  );

  const ringDec = evaluateItemDecision(poe1Ring, { affixIndex: poe1Idx });
  const armourDec = evaluateItemDecision(poe1Armour, { affixIndex: poe1Idx });
  const armourLowDec = evaluateItemDecision(poe1ArmourLow, { affixIndex: poe1Idx });

  assert.equal(ringDec.modRows[0].relativeBracket?.rank, 2);
  assert.equal(ringDec.modRows[0].relativeBracket?.total, 8);
  assert.equal(ringDec.modRows[0].relativeBracket?.isTopBracket, true);
  assert.equal(ringDec.modRows[0].valueTier, "core");

  assert.equal(armourDec.modRows[0].relativeBracket?.rank, 7);
  assert.equal(armourDec.modRows[0].relativeBracket?.total, 13);
  assert.equal(armourDec.modRows[0].relativeBracket?.isTopBracket, false);
  assert.equal(armourDec.modRows[0].valueTier, "useful");

  assert.equal(armourLowDec.modRows[0].relativeBracket?.isLowBracket, true);
  assert.equal(armourLowDec.modRows[0].valueTier, "low");

  // PoE 2 일반 복사 반지 희귀도 17%는 접두(16-19)와 접미(15-18)가 겹치므로 단정하지 않고 null 폴백 + unknown 유지
  const poe2NormalRarity = parseItemClipboard(
    [
      "아이템 종류: 반지",
      "아이템 희귀도: 희귀",
      "행운의 고리",
      "루비 반지",
      "--------",
      "아이템 레벨: 82",
      "--------",
      "발견하는 아이템 희귀도 17% 증가",
    ].join("\n"),
  );
  assert.equal(poe2NormalRarity.affixCapacity.certainty, "unknown");
  const poe2NormDec = evaluateItemDecision(poe2NormalRarity, { affixIndex: poe2Idx });
  assert.equal(poe2NormDec.modRows[0].relativeBracket, null);

  // 고급 복사로 접두 확정 시에는 정확히 최상위(1/3)로 판별
  const poe2AdvRarity = parseItemClipboard(
    [
      "아이템 종류: 반지",
      "아이템 희귀도: 희귀",
      "행운의 고리",
      "루비 반지",
      "--------",
      "아이템 레벨: 82",
      "--------",
      '{ 접두어 속성 부여 "용의" (등급: 1) — 희귀도 }',
      "발견하는 아이템 희귀도 17(16-19)% 증가",
    ].join("\n"),
  );
  const relAdv = evaluateCoreModRelativeStrength(poe2Idx, {
    category: poe2AdvRarity.category,
    itemClassRaw: poe2AdvRarity.itemClassRaw,
    signalKey: "item_rarity",
    mod: poe2AdvRarity.explicitMods[0],
    isMultiLineAffix: false,
  });
  assert.equal(relAdv?.rank, 1);
  assert.equal(relAdv?.total, 3);
  assert.equal(relAdv?.isTopBracket, true);
});

test("미매핑 보호 및 DB 사전 캐시 UI 불변량: 매물 상단 경고·전부 미매핑 보류·overlay_get_db_affixes 연결", () => {
  const cardSrc = fs.readFileSync(path.resolve(__dirname, "../src/overlay/ItemDecisionCard.tsx"), "utf8");
  const overlaySrc = fs.readFileSync(path.resolve(__dirname, "../../../desktop/src/OverlayApp.tsx"), "utf8");

  assert.ok(cardSrc.includes("blockedAllUnmapped"), "전부 미매핑 보류 카드가 있어야 한다");
  assert.ok(cardSrc.includes("allowUnmappedBroadSearch: true"), "명시적 넓은 검색 재시도 경로가 있어야 한다");
  const bannerIdx = cardSrc.indexOf("ov-live-unmapped-banner");
  const listIdx = cardSrc.indexOf("ov-live-list");
  assert.ok(bannerIdx > 0 && listIdx > bannerIdx, "미매핑 경고 배너는 매물 목록 상단에 표시되어야 한다");
  assert.ok(overlaySrc.includes("overlay_get_db_affixes"), "오버레이 앱이 CSP 안전한 Rust IPC로 DB 어픽스를 사전 캐시해야 한다");
});

test("빈 접사 크래프팅 호가 차이(computeCraftPriceDelta): 판매자 중복 제거·5명 중앙값·음수 차감 보존·보류 경계 검증", () => {
  const mkListings = (entries) =>
    entries.map(([accountName, priceAmount, priceCurrency]) => ({
      accountName,
      priceAmount,
      priceCurrency,
      corrupted: false,
      instantBuyout: true,
    }));

  const baseListings = mkListings([
    ["sellerD", 10, "exalted"],
    ["sellerA", 5, "exalted"],
    ["sellerE", 12, "exalted"],
    ["sellerA", 3, "exalted"], // 같은 판매자 더 저렴한 매물 -> 3으로 1건 축약
    ["sellerB", 6, "exalted"],
    ["sellerZ", 40, "exalted"], // 비정렬 고가 매물 -> 가격 오름차순 상위 5명에서 제외되어야 함
    ["sellerC", 8, "exalted"],
    ["", 1, "exalted"], // 판매자 계정 누락 -> 제외
    ["sellerF", 0, "exalted"], // 비양수 호가 -> 제외
  ]);
  const sample = extractUniqueSellerFloorSample(baseListings);
  assert.equal(sample.sellerCount, 6);
  assert.equal(sample.mixedCurrency, false);
  assert.deepEqual(
    sample.topFive.map((q) => q.amount),
    [3, 6, 8, 10, 12],
  );

  const baseResult = {
    ok: true,
    listings: baseListings,
    unmappedMods: [],
    blockedAllUnmapped: false,
    queryFingerprint: "fp-base-01",
    checkedAtUnix: 1700000100,
  };
  const targetListings = mkListings([
    ["t1", 15, "exalted"],
    ["t2", 18, "exalted"],
    ["t3", 20, "exalted"],
    ["t4", 24, "exalted"],
    ["t5", 30, "exalted"],
  ]);
  const cost = {
    methodLabelKo: "엑잘티드 오브 1개",
    methodLabelEn: "1x Exalted Orb",
    currency: "exalted",
    amount: 1,
    league: "Conquerors of Wraeclast",
    stale: false,
  };

  // 기준 5명 [3, 6, 8, 10, 12] -> 중앙값 8; 목표 [15, 18, 20, 24, 30] -> 중앙값 20; Δ=+12, 차감 후=+11
  const okDelta = computeCraftPriceDelta({
    baseResult,
    compareOutcome: {
      ok: true,
      candidateId: "p-life-t1",
      baseFingerprint: "fp-base-01",
      resolvedStatId: "explicit.stat_life",
      queryId: "q1",
      tradeUrl: "https://example.invalid/q1",
      total: 40,
      listings: targetListings,
      checkedAtUnix: 1700000110,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: "Conquerors of Wraeclast",
    materialCost: cost,
  });
  assert.equal(okDelta.status, "ready");
  assert.equal(okDelta.baseMedian, 8);
  assert.equal(okDelta.targetMedian, 20);
  assert.equal(okDelta.delta, 12);
  assert.equal(okDelta.materialCostAmount, 1);
  assert.equal(okDelta.netAfterCost, 11);

  // 음수 차감값도 숨기지 않고 그대로 보존한다 (Δ=+0.5, 비용=1 -> net=-0.5)
  const negDelta = computeCraftPriceDelta({
    baseResult,
    compareOutcome: {
      ok: true,
      candidateId: "p-small",
      baseFingerprint: "fp-base-01",
      resolvedStatId: "explicit.stat_life",
      queryId: "q2",
      tradeUrl: null,
      total: 10,
      listings: mkListings([
        ["t1", 7, "exalted"],
        ["t2", 8, "exalted"],
        ["t3", 8.5, "exalted"],
        ["t4", 9, "exalted"],
        ["t5", 10, "exalted"],
      ]),
      checkedAtUnix: 1700000112,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: "Conquerors of Wraeclast",
    materialCost: cost,
  });
  assert.equal(negDelta.status, "ready");
  assert.equal(negDelta.delta, 0.5);
  assert.equal(negDelta.netAfterCost, -0.5);

  // 매물 통화(divine) != 재료비 통화(exalted) -> 호가 차이는 표시하되 환산 없는 비용 차감은 보류
  const divBase = {
    ...baseResult,
    listings: mkListings([
      ["a1", 2, "divine"],
      ["a2", 3, "divine"],
      ["a3", 4, "divine"],
      ["a4", 5, "divine"],
      ["a5", 6, "divine"],
    ]),
  };
  const divDelta = computeCraftPriceDelta({
    baseResult: divBase,
    compareOutcome: {
      ok: true,
      candidateId: "p-div",
      baseFingerprint: "fp-base-01",
      resolvedStatId: "explicit.stat_life",
      queryId: "q3",
      tradeUrl: null,
      total: 12,
      listings: mkListings([
        ["b1", 5, "divine"],
        ["b2", 6, "divine"],
        ["b3", 7, "divine"],
        ["b4", 8, "divine"],
        ["b5", 9, "divine"],
      ]),
      checkedAtUnix: 1700000115,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: "Conquerors of Wraeclast",
    materialCost: cost,
  });
  assert.equal(divDelta.status, "ready");
  assert.equal(divDelta.delta, 3);
  assert.equal(divDelta.netAfterCost, null);
  assert.ok(divDelta.costDeductionHeldReasonKo);

  // 표본 부족 (<5명) 보류
  const lowSample = computeCraftPriceDelta({
    baseResult,
    compareOutcome: {
      ok: true,
      candidateId: "p-low",
      baseFingerprint: "fp-base-01",
      resolvedStatId: "explicit.stat_life",
      queryId: "q4",
      tradeUrl: null,
      total: 4,
      listings: mkListings([
        ["b1", 10, "exalted"],
        ["b2", 12, "exalted"],
        ["b3", 14, "exalted"],
        ["b4", 16, "exalted"],
      ]),
      checkedAtUnix: 1700000116,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: "Conquerors of Wraeclast",
    materialCost: cost,
  });
  assert.equal(lowSample.status, "insufficient_sample");
  assert.equal(lowSample.delta, null);

  // 혼합 통화 보류
  const mixed = computeCraftPriceDelta({
    baseResult,
    compareOutcome: {
      ok: true,
      candidateId: "p-mix",
      baseFingerprint: "fp-base-01",
      resolvedStatId: "explicit.stat_life",
      queryId: "q5",
      tradeUrl: null,
      total: 5,
      listings: mkListings([
        ["b1", 10, "exalted"],
        ["b2", 12, "exalted"],
        ["b3", 14, "exalted"],
        ["b4", 1, "divine"],
        ["b5", 2, "divine"],
      ]),
      checkedAtUnix: 1700000117,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: "Conquerors of Wraeclast",
    materialCost: cost,
  });
  assert.equal(mixed.status, "mixed_currency");

  // 지문 불일치 보류
  const fpMismatch = computeCraftPriceDelta({
    baseResult,
    compareOutcome: {
      ok: true,
      candidateId: "p-stale",
      baseFingerprint: "fp-old",
      resolvedStatId: "explicit.stat_life",
      queryId: "q6",
      tradeUrl: null,
      total: 20,
      listings: targetListings,
      checkedAtUnix: 1700000118,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: "Conquerors of Wraeclast",
    materialCost: cost,
  });
  assert.equal(fpMismatch.status, "stale_or_changed");

  // 기준 검색 조건 준비 상태 검증 (120초 경과·베이스 미고정·타락·옵션 0개·기준 0매물·미매핑 차단)
  const freshCtx = {
    lockBase: true,
    corrupted: "uncorrupted",
    league: "Conquerors of Wraeclast",
    selectedModCount: 2,
  };
  assert.equal(
    evaluateCraftCompareBaseline({
      baseLoading: false,
      liveFiltersDirty: false,
      baseResult,
      filterContext: freshCtx,
      nowUnix: 1700000190,
    }).ready,
    true,
  );
  assert.equal(
    evaluateCraftCompareBaseline({
      baseLoading: false,
      liveFiltersDirty: false,
      baseResult,
      filterContext: { ...freshCtx, selectedModCount: 0 },
      nowUnix: 1700000150,
    }).ready,
    false,
  );
  assert.equal(
    evaluateCraftCompareBaseline({
      baseLoading: false,
      liveFiltersDirty: false,
      baseResult: { ...baseResult, listings: [], total: 0 },
      filterContext: freshCtx,
      nowUnix: 1700000150,
    }).ready,
    false,
  );
  assert.equal(
    evaluateCraftCompareBaseline({
      baseLoading: false,
      liveFiltersDirty: false,
      baseResult,
      filterContext: freshCtx,
      nowUnix: 1700000250,
    }).ready,
    false,
  );
  assert.equal(
    evaluateCraftCompareBaseline({
      baseLoading: false,
      liveFiltersDirty: false,
      baseResult,
      filterContext: { ...freshCtx, lockBase: false },
      nowUnix: 1700000150,
    }).ready,
    false,
  );
  assert.equal(
    evaluateCraftCompareBaseline({
      baseLoading: false,
      liveFiltersDirty: false,
      baseResult: { ...baseResult, unmappedMods: ["알 수 없는 옵션"] },
      filterContext: freshCtx,
      nowUnix: 1700000150,
    }).ready,
    false,
  );
});

test("분열→일반 검색 전환 및 크래프팅 호가 비교 UI·IPC 불변량", () => {
  const cardSrc = fs.readFileSync(path.resolve(__dirname, "../src/overlay/ItemDecisionCard.tsx"), "utf8");
  const overlaySrc = fs.readFileSync(path.resolve(__dirname, "../../../desktop/src/OverlayApp.tsx"), "utf8");

  // 분열 옵션 일반 검색 전환 UI 및 searchScope 계약
  assert.ok(cardSrc.includes("fracturedAsExplicit"));
  assert.ok(cardSrc.includes('searchScope?: "explicit"'));
  assert.ok(cardSrc.includes("분열 고정") && cardSrc.includes("일반 옵션"));
  assert.ok(cardSrc.includes("is-fractured-explicit"));

  // 크래프팅 호가 비교 정직 명칭 및 허위 확률/EV 금지
  assert.ok(cardSrc.includes("목표 충족 매물의 호가 차이"));
  assert.ok(cardSrc.includes("1회 재료비"));
  assert.ok(cardSrc.includes("적중 가정 · 비용 차감 후 차이"));
  assert.equal(cardSrc.includes("기대값"), false);
  assert.equal(cardSrc.includes("수익률"), false);

  // Desktop IPC 연결 및 league 전달 보강
  assert.ok(overlaySrc.includes("overlay_get_craft_candidates"));
  assert.ok(overlaySrc.includes("overlay_search_trade_craft_upside"));
  assert.ok(overlaySrc.includes("league: activeLeagueCache[activeGame]"));

  // MVP 개선(시너지 배지·상위 3개 순차 스캔·중단·다른 합법 옵션 피커·펼침 시 1순위 1회 자동 확인) 불변량
  assert.ok(cardSrc.includes("엑잘 한 번 질러볼까?"));
  assert.ok(cardSrc.includes("최고가 스캔") && cardSrc.includes("스캔 중단"));
  assert.ok(cardSrc.includes("다른 합법 옵션 고르기"));
  assert.ok(cardSrc.includes("최고가 후보 1위") && cardSrc.includes("조회한 후보 중 1위"));
  assert.ok(
    cardSrc.includes("craftExpandSeq") && cardSrc.includes("autoComparedExpandSeqRef"),
    "크래프팅 카드 펼침별 1순위 1회 자동 조회 선점 가드가 있어야 한다",
  );
  assert.ok(
    cardSrc.includes("window.clearTimeout(timerId)"),
    "닫힘·캡처·필터·재검색 시 자동 비교 1.2초 대기 예약을 폐기해야 한다",
  );
  assert.ok(
    cardSrc.includes("시너지 1순위 1회 자동 확인"),
    "데스크톱 펼침 안내 문구에 시너지 1순위 1회 자동 확인 동작이 명시되어야 한다",
  );
});

test("빈 접사 호가 비교 자동 순위 정렬(rankComparedCraftCandidates): 동일 통화·지문만 정렬, 혼합 통화·비양수 1위 보류", () => {
  const mkCand = (id, labelKo) => ({
    id,
    side: "suffix",
    group: id,
    tier: 1,
    tierCount: 6,
    labelKo,
    labelEn: id,
    templateEn: "+#%",
    scope: "explicit",
    minValue: 20,
    maxValue: 25,
    unitSuffix: "%",
    requiredLevel: 80,
    statId: null,
  });
  const mkSummary = (status, delta, currency, netAfterCost = delta != null ? delta - 1 : null) => ({
    status,
    currency,
    baseMedian: 10,
    targetMedian: delta != null ? 10 + delta : null,
    delta,
    materialCostAmount: 1,
    materialCostCurrency: currency,
    netAfterCost,
    costDeductionHeldReasonKo: null,
    costDeductionHeldReasonEn: null,
    baseSellerCount: 5,
    targetSellerCount: 5,
    baseCheckedAtUnix: 1700000100,
    targetCheckedAtUnix: 1700000105,
    holdReasonKo: null,
    holdReasonEn: null,
  });

  const cands = [mkCand("a", "A"), mkCand("b", "B"), mkCand("c", "C")];

  // 동일 지문·동일 통화 3건 -> Δ 내림차순 정렬 (b: +18 > c: +5 > a: +2), 1위 b
  const ranked = rankComparedCraftCandidates({
    candidates: cands,
    summariesById: {
      a: mkSummary("ready", 2, "exalted"),
      b: mkSummary("ready", 18, "exalted"),
      c: mkSummary("ready", 5, "exalted"),
    },
    expectedBaseFingerprint: "fp-1",
    fingerprintsById: { a: "fp-1", b: "fp-1", c: "fp-1" },
  });
  assert.equal(ranked.canRank, true);
  assert.equal(ranked.rankedCount, 3);
  assert.equal(ranked.topCandidateId, "b");
  assert.deepEqual(
    ranked.orderedCandidates.map((c) => c.id),
    ["b", "c", "a"],
  );
  assert.equal(ranked.rankById.b, 1);

  // 모든 Δ가 0 이하이면 순위는 매기되 '최고가 후보 1위'(topCandidateId)는 표시하지 않는다.
  const allNonPos = rankComparedCraftCandidates({
    candidates: cands,
    summariesById: {
      a: mkSummary("ready", -2, "exalted"),
      b: mkSummary("ready", 0, "exalted"),
    },
    expectedBaseFingerprint: "fp-1",
    fingerprintsById: { a: "fp-1", b: "fp-1" },
  });
  assert.equal(allNonPos.canRank, true);
  assert.equal(allNonPos.topCandidateId, null);

  // 통화가 다르면(exalted vs divine) 자동 정렬 보류
  const mixed = rankComparedCraftCandidates({
    candidates: cands,
    summariesById: {
      a: mkSummary("ready", 15, "exalted"),
      b: mkSummary("ready", 2, "divine"),
    },
    expectedBaseFingerprint: "fp-1",
    fingerprintsById: { a: "fp-1", b: "fp-1" },
  });
  assert.equal(mixed.canRank, false);
  assert.equal(mixed.mixedCurrencyHold, true);
  assert.equal(mixed.topCandidateId, null);

  // 다른 지문 응답은 순위 산정에서 제외 -> 유효 1건뿐이므로 정렬 보류
  const stale = rankComparedCraftCandidates({
    candidates: cands,
    summariesById: {
      a: mkSummary("ready", 15, "exalted"),
      b: mkSummary("ready", 30, "exalted"),
    },
    expectedBaseFingerprint: "fp-2",
    fingerprintsById: { a: "fp-2", b: "fp-old" },
  });
  assert.equal(stale.canRank, false);
  assert.equal(stale.rankedCount, 1);
  assert.equal(stale.topCandidateId, null);
});

test("빈 접사 호가 비교 화폐 혼용 환산(poe.ninja 환율): 표본 내 혼재·기준/목표 통화 차이·재료비 환산 차감·다중 후보 정렬 및 fail-loud 검증", () => {
  const mkListings = (entries) =>
    entries.map(([accountName, priceAmount, priceCurrency]) => ({
      accountName,
      priceAmount,
      priceCurrency,
      corrupted: false,
      instantBuyout: true,
    }));

  const league = "Conquerors of Wraeclast";
  const nowUnix = Math.floor(Date.now() / 1000);
  // 1 div = 100 ex (exalted=0.01), 1 div = 200 c (chaos=0.005)
  const freshRates = {
    available: true,
    league,
    baseCurrency: "divine",
    ratesToDivine: {
      divine: 1,
      exalted: 0.01,
      chaos: 0.005,
      artificer: 0.002,
      fracturing: 0.5,
    },
    source: "poe.ninja",
    checkedAtUnix: nowUnix - 60,
    sourceUpdatedAtUnix: nowUnix - 120,
    stale: false,
  };
  const cost = {
    methodLabelKo: "엑잘티드 오브 1개",
    methodLabelEn: "1x Exalted Orb",
    currency: "exalted",
    amount: 1,
    league,
    stale: false,
  };

  // 통화 슬러그 정규화 및 상위 화폐(greater-exalted-orb) 오매핑 방지 확인
  assert.equal(canonicalCurrencyKey("artificers"), "artificer");
  assert.equal(canonicalCurrencyKey("fracturing-orb"), "fracturing");
  assert.equal(canonicalCurrencyKey("greater-jewellers-orb"), "greater-jewellers");
  assert.equal(canonicalCurrencyKey("greater-exalted-orb"), "greater-exalted-orb");
  assert.notEqual(canonicalCurrencyKey("greater-exalted-orb"), "exalted");

  // 1) 표본 내 혼재(exalted + divine): 동일 판매자가 150ex(1.5div)와 1div 모두 올렸으면 저렴한 1div로 축약
  const mixedBaseListings = mkListings([
    ["s1", 80, "exalted"], // 0.8 div
    ["s2", 150, "exalted"], // 1.5 div (같은 판매자 더 싼 1 div로 대체되어야 함)
    ["s2", 1, "divine"], // 1.0 div
    ["s3", 90, "exalted"], // 0.9 div
    ["s4", 1.2, "divine"], // 1.2 div
    ["s5", 1.5, "divine"], // 1.5 div
  ]);
  const mixedSample = extractUniqueSellerFloorSample(mixedBaseListings, {
    currencyRates: freshRates,
    activeLeague: league,
  });
  assert.equal(mixedSample.mixedCurrency, false);
  assert.equal(mixedSample.converted, true);
  assert.equal(mixedSample.currency, "divine");
  assert.equal(mixedSample.sellerCount, 5);
  // 오름차순: [0.8, 0.9, 1.0, 1.2, 1.5] -> 중앙값 1.0 div
  assert.deepEqual(
    mixedSample.topFive.map((q) => Number(q.amount.toFixed(2))),
    [0.8, 0.9, 1, 1.2, 1.5],
  );

  // 2) 기준(혼재 중앙값 1.0 div) vs 목표(순수 divine 중앙값 3.0 div) + 재료비(1 exalted = 0.01 div) 차감
  const baseSnap = {
    ok: true,
    listings: mixedBaseListings,
    unmappedMods: [],
    blockedAllUnmapped: false,
    queryFingerprint: "fp-mix-1",
    checkedAtUnix: 1700000100,
  };
  const convertedDelta = computeCraftPriceDelta({
    baseResult: baseSnap,
    compareOutcome: {
      ok: true,
      candidateId: "c-div",
      baseFingerprint: "fp-mix-1",
      resolvedStatId: "explicit.stat_life",
      queryId: "q-mix-1",
      tradeUrl: null,
      total: 12,
      listings: mkListings([
        ["t1", 2, "divine"],
        ["t2", 2.5, "divine"],
        ["t3", 3, "divine"],
        ["t4", 3.5, "divine"],
        ["t5", 4, "divine"],
      ]),
      checkedAtUnix: 1700000110,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: league,
    materialCost: cost,
    currencyRates: freshRates,
  });
  assert.equal(convertedDelta.status, "ready");
  assert.equal(convertedDelta.currency, "divine");
  assert.equal(convertedDelta.converted, true);
  assert.equal(convertedDelta.costConverted, true);
  assert.equal(convertedDelta.baseMedian, 1);
  assert.equal(convertedDelta.targetMedian, 3);
  assert.equal(convertedDelta.delta, 2);
  assert.equal(convertedDelta.materialCostAmount, 1);
  assert.equal(convertedDelta.materialCostCurrency, "exalted");
  assert.equal(convertedDelta.convertedMaterialCostAmount, 0.01);
  assert.equal(convertedDelta.netAfterCost, 1.99);
  assert.match(convertedDelta.exchangeRateNoteKo ?? "", /1 div ≈ 100 ex/);

  // 3) 기준(순수 exalted 50ex) vs 목표(순수 divine 2div) -> divine 기준 Δ=+1.5 div, 차감 후=+1.49 div
  const exToDiv = computeCraftPriceDelta({
    baseResult: {
      ...baseSnap,
      listings: mkListings([
        ["b1", 30, "exalted"],
        ["b2", 40, "exalted"],
        ["b3", 50, "exalted"],
        ["b4", 60, "exalted"],
        ["b5", 70, "exalted"],
      ]),
    },
    compareOutcome: {
      ok: true,
      candidateId: "c-ex-to-div",
      baseFingerprint: "fp-mix-1",
      resolvedStatId: "explicit.stat_res",
      queryId: "q-ex-div",
      tradeUrl: null,
      total: 10,
      listings: mkListings([
        ["t1", 1.5, "divine"],
        ["t2", 1.8, "divine"],
        ["t3", 2, "divine"],
        ["t4", 2.2, "divine"],
        ["t5", 2.5, "divine"],
      ]),
      checkedAtUnix: 1700000112,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: league,
    materialCost: cost,
    currencyRates: freshRates,
  });
  assert.equal(exToDiv.status, "ready");
  assert.equal(exToDiv.currency, "divine");
  assert.equal(exToDiv.baseMedian, 0.5);
  assert.equal(exToDiv.targetMedian, 2);
  assert.equal(exToDiv.delta, 1.5);
  assert.equal(exToDiv.netAfterCost, 1.49);

  // 4) 1 div 미만 chaos + exalted 혼용 -> exalted 표시 통화 선택 (chaos 40c=20ex -> target 60ex, Δ=+40ex, net=+39ex)
  const lowMixed = computeCraftPriceDelta({
    baseResult: {
      ...baseSnap,
      listings: mkListings([
        ["b1", 20, "chaos"],
        ["b2", 30, "chaos"],
        ["b3", 40, "chaos"], // 0.2 div = 20 ex
        ["b4", 50, "chaos"],
        ["b5", 60, "chaos"],
      ]),
    },
    compareOutcome: {
      ok: true,
      candidateId: "c-low",
      baseFingerprint: "fp-mix-1",
      resolvedStatId: "explicit.stat_mana",
      queryId: "q-low",
      tradeUrl: null,
      total: 10,
      listings: mkListings([
        ["t1", 40, "exalted"],
        ["t2", 50, "exalted"],
        ["t3", 60, "exalted"], // 0.6 div
        ["t4", 70, "exalted"],
        ["t5", 80, "exalted"],
      ]),
      checkedAtUnix: 1700000114,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: league,
    materialCost: cost,
    currencyRates: freshRates,
  });
  assert.equal(lowMixed.status, "ready");
  assert.equal(lowMixed.currency, "exalted");
  assert.equal(lowMixed.baseMedian, 20);
  assert.equal(lowMixed.targetMedian, 60);
  assert.equal(lowMixed.delta, 40);
  assert.equal(lowMixed.netAfterCost, 39);
  assert.equal(lowMixed.costConverted, false);
  assert.equal(lowMixed.converted, true);

  // 5) 다중 후보 환산 정렬: 후보 A(+40 ex = +0.4 div) vs 후보 B(+1.5 div) -> B가 1위!
  const mkCand = (id) => ({
    id,
    side: "suffix",
    group: id,
    tier: 1,
    tierCount: 5,
    labelKo: id,
    labelEn: id,
    templateEn: "+#%",
    scope: "explicit",
    minValue: 10,
    maxValue: 20,
    unitSuffix: "%",
    requiredLevel: 75,
    statId: null,
  });
  const rankedMixed = rankComparedCraftCandidates({
    candidates: [mkCand("c-low"), mkCand("c-ex-to-div")],
    summariesById: { "c-low": lowMixed, "c-ex-to-div": exToDiv },
    expectedBaseFingerprint: "fp-mix-1",
    fingerprintsById: { "c-low": "fp-mix-1", "c-ex-to-div": "fp-mix-1" },
    currencyRates: freshRates,
    activeLeague: league,
  });
  assert.equal(rankedMixed.canRank, true);
  assert.equal(rankedMixed.convertedRanking, true);
  assert.equal(rankedMixed.mixedCurrencyHold, false);
  assert.equal(rankedMixed.topCandidateId, "c-ex-to-div");
  assert.deepEqual(
    rankedMixed.orderedCandidates.map((c) => c.id),
    ["c-ex-to-div", "c-low"],
  );

  // 6) Fail-loud 검증: 미지원 통화(greater-exalted-orb), stale 환율, 리그 불일치 환율은 반드시 보류한다.
  const unratedMix = computeCraftPriceDelta({
    baseResult: baseSnap,
    compareOutcome: {
      ok: true,
      candidateId: "c-unrated",
      baseFingerprint: "fp-mix-1",
      resolvedStatId: "explicit.stat_x",
      queryId: "q-unrated",
      tradeUrl: null,
      total: 6,
      listings: mkListings([
        ["u1", 1, "divine"],
        ["u2", 2, "divine"],
        ["u3", 3, "divine"],
        ["u4", 4, "divine"],
        ["u5", 1, "greater-exalted-orb"],
      ]),
      checkedAtUnix: 1700000116,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: league,
    materialCost: cost,
    currencyRates: freshRates,
  });
  assert.equal(unratedMix.status, "mixed_currency");
  assert.match(unratedMix.holdReasonKo ?? "", /greater-exalted-orb/);

  const staleRateDelta = computeCraftPriceDelta({
    baseResult: baseSnap,
    compareOutcome: {
      ok: true,
      candidateId: "c-stale",
      baseFingerprint: "fp-mix-1",
      resolvedStatId: "explicit.stat_x",
      queryId: "q-stale",
      tradeUrl: null,
      total: 6,
      listings: mkListings([
        ["t1", 2, "divine"],
        ["t2", 2.5, "divine"],
        ["t3", 3, "divine"],
        ["t4", 3.5, "divine"],
        ["t5", 4, "divine"],
      ]),
      checkedAtUnix: 1700000116,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: league,
    materialCost: cost,
    // 서버 계약(available=false + stale=true)에서도 stale 안내 문구가 우선 표시되어야 한다.
    currencyRates: { ...freshRates, available: false, ratesToDivine: {}, stale: true },
  });
  assert.equal(staleRateDelta.status, "mixed_currency");
  assert.match(staleRateDelta.holdReasonKo ?? "", /최신이 아니/);

  // 탭 장시간 유지로 checkedAtUnix가 24시간 초과한 캐시 환율도 stale 보류 처리되어야 한다.
  const expiredTabRateDelta = computeCraftPriceDelta({
    baseResult: baseSnap,
    compareOutcome: {
      ok: true,
      candidateId: "c-expired-tab",
      baseFingerprint: "fp-mix-1",
      resolvedStatId: "explicit.stat_x",
      queryId: "q-exp",
      tradeUrl: null,
      total: 6,
      listings: mkListings([
        ["t1", 2, "divine"],
        ["t2", 2.5, "divine"],
        ["t3", 3, "divine"],
        ["t4", 3.5, "divine"],
        ["t5", 4, "divine"],
      ]),
      checkedAtUnix: nowUnix,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: league,
    materialCost: cost,
    currencyRates: { ...freshRates, checkedAtUnix: nowUnix - 86401, stale: false },
    nowUnix,
  });
  assert.equal(expiredTabRateDelta.status, "mixed_currency");
  assert.match(expiredTabRateDelta.holdReasonKo ?? "", /최신이 아니/);

  const wrongLeagueRateDelta = computeCraftPriceDelta({
    baseResult: {
      ...baseSnap,
      listings: mkListings([
        ["a1", 2, "divine"],
        ["a2", 3, "divine"],
        ["a3", 4, "divine"],
        ["a4", 5, "divine"],
        ["a5", 6, "divine"],
      ]),
    },
    compareOutcome: {
      ok: true,
      candidateId: "c-wrong-league",
      baseFingerprint: "fp-mix-1",
      resolvedStatId: "explicit.stat_x",
      queryId: "q-wl",
      tradeUrl: null,
      total: 6,
      listings: mkListings([
        ["t1", 5, "divine"],
        ["t2", 6, "divine"],
        ["t3", 7, "divine"],
        ["t4", 8, "divine"],
        ["t5", 9, "divine"],
      ]),
      checkedAtUnix: 1700000116,
      rateLimitWaitSecs: null,
      error: null,
    },
    activeLeague: league,
    materialCost: cost,
    currencyRates: { ...freshRates, league: "Standard" },
  });
  assert.equal(wrongLeagueRateDelta.status, "ready");
  assert.equal(wrongLeagueRateDelta.delta, 3);
  assert.equal(wrongLeagueRateDelta.netAfterCost, null);
  assert.match(wrongLeagueRateDelta.costDeductionHeldReasonKo ?? "", /리그/);
});

// 클립보드 구조 기반 게임 판별. 단서와 공통 문자열은 PoE 1 3.30.0.9.2 · PoE 2 1.0.0.4 공식
// ClientStrings·ItemClasses(en/ko/ja) 대조 결과를 따른다.
const GAME_SKELETONS = {
  en: ["Item Class: Rings", "Rarity: Rare", "Doom Knot", "Ruby Ring", "Item Level: 83", "+37 to maximum Life"],
  ko: ["아이템 종류: 반지", "아이템 희귀도: 희귀", "죽음의 매듭", "루비 반지", "아이템 레벨: 83", "생명력 최대치 +37"],
  ja: ["アイテムクラス: 指輪", "レアリティ: レア", "破滅の結び目", "ルビーの指輪", "アイテムレベル: 83", "最大ライフ +37"],
};

/** 공용 반지 골격의 이름 블록 뒤에 단서 줄(또는 여러 줄)을 별도 섹션으로 넣는다. */
function withClue(lang, clue) {
  const [cls, rarity, name, base, ilvl, mod] = GAME_SKELETONS[lang];
  return [cls, rarity, name, base, "--------", clue, "--------", ilvl, "--------", mod].join("\n");
}

/** 공용 반지 골격의 아이템 종류 값만 바꾼다. */
function withItemClass(lang, itemClass) {
  const [cls, ...rest] = GAME_SKELETONS[lang];
  return [cls.replace(/[:：].*$/, `: ${itemClass}`), ...rest.slice(0, 3), "--------", ...rest.slice(3)].join("\n");
}

test("detectClipboardGame: 두 게임 공통 구조와 공통 문자열만 있으면 추측하지 않고 null", () => {
  const shared = [
    ...Object.keys(GAME_SKELETONS).map((lang) => withClue(lang, GAME_SKELETONS[lang][3])),
    // 한국어 희귀도 라벨은 두 게임 모두 '아이템 희귀도'이며, 비공식 '희귀도:' 표기도 단서가 아니다.
    withClue("ko", "루비 반지").replace("아이템 희귀도:", "희귀도:"),
    // 단독 요구 사항 줄(ItemPopupRequirements)은 두 게임 공통이다.
    withClue("en", "Requirements:\nLevel: 48\nDex: 23"),
    withClue("ko", "요구사항:\n레벨: 48\n민첩: 23"),
    withClue("ko", "요구 사항:\n레벨: 48\n민첩: 23"),
    withClue("ja", "装備要求:\nレベル: 48\n器用さ: 23"),
    // 훼손 속성 헤더(ModDescriptionLineDesecrated)는 PoE 1에도 있다.
    withClue("en", '{ Desecrated Prefix Modifier "Hale" (Tier: 1) }\n+37 to maximum Life'),
    withClue("ko", '{ 훼손된 접두어 속성 부여 "건강한" (등급: 1) }\n생명력 최대치 +37'),
    // 영향력·결합 표시는 두 게임 공통이다.
    withClue("en", "Shaper Item"),
    withClue("ko", "결합된 아이템"),
    // PoE 2에도 'Ward' 문자열이 남아 있어 PoE 1의 'Ward:'는 단서가 아니다.
    withClue("en", "Ward: 120"),
    // PoE 1 상점 갱신 안내 형식('Requires: {0} x{1}')은 요구치 줄이 아니다.
    withClue("en", "Requires: Exalted Orb x1"),
    // 같은 이름이 두 게임에 있는 아이템 종류(한국어 '부적'은 PoE 1 Charms이자 PoE 2 Talismans)
    withItemClass("en", "Charms"),
    withItemClass("ja", "チャーム"),
    withItemClass("ko", "부적"),
    withItemClass("en", "Staves"),
    withItemClass("ko", "지팡이"),
    // 홈 문자가 두 게임을 섞거나 PoB가 해석하지 않는 문자면 단서가 아니다.
    withClue("en", "Sockets: S R"),
    withClue("en", "Sockets: D"),
  ];
  for (const raw of shared) {
    assert.equal(detectClipboardGame(raw), null, raw);
    assert.equal(parseItemClipboard(raw).detectedGame, null, raw);
  }
});

test("detectClipboardGame: PoE 2에만 있는 한·영·일 단서를 각각 poe2로 판별한다", () => {
  const clues = {
    en: [
      "Requires: Level 33, 82 Dex",
      "Requires: Level 33, 115 (unmet) Dex",
      "Critical Hit Chance: 5.00%",
      "Block chance: 25%",
      "Runic Ward: 100",
      "Waystone Tier: 15",
      "Spirit: 100",
      "Charm Slots: 2",
      "Reload Time: 0.80",
      "Grants Skill: Level 11 Fireball",
      "Bonded: +5% to Fire Resistance",
      "Desecrated Prefix",
      "Sanctified",
      "Sockets: S S S",
      "Sockets: J J J J J J",
      '{ Crafted Prefix Modifier "Upgraded" }',
      "{ Corruption Enhancement }",
      "{ Enhancement }",
      "{ Vaal Unique Modifier }",
    ],
    ko: [
      "요구 사항: 레벨 48, 민첩 23",
      "치명타 명중 확률: 5.00%",
      "룬 수호: 100",
      "경로석 등급: 15",
      "정신력: 100",
      "호신부 슬롯: 2",
      "재장전 시간: 0.80",
      "스킬 부여: 11레벨 화염구",
      "결속됨: 화염 저항 +5%",
      "훼손된 접미어",
      "축성",
      "홈: S S",
      '{ 제작된 접두어 속성 부여 "강화된" }',
      "{ 타락 향상 }",
      "{ 바알 고유 속성 }",
    ],
    ja: [
      "装備条件：レベル 30, 知性 40",
      "クリティカルヒット率: 5.00%",
      "ルーンワード: 100",
      "ウェイストーンティア: 15",
      "スピリット: 100",
      "チャームスロット: 2",
      "リロード時間: 0.80",
      "スキルを付与: レベル 11 ファイアボール",
      "絆 火耐性 +5%",
      "冒涜プレフィックス",
      "聖別化",
      "ダブルコラプト状態",
      "ソケット: S S",
      "{ クラフト プレフィックスモッド「強化」 }",
      "{ コラプトエンハンス }",
    ],
  };
  for (const [lang, lines] of Object.entries(clues)) {
    for (const clue of lines) {
      assert.equal(detectClipboardGame(withClue(lang, clue)), "poe2", `${lang}: ${clue}`);
    }
  }
  const classes = {
    en: ["Quarterstaves", "Crossbows", "Spears", "Flails", "Foci", "Bucklers", "Talismans", "Waystones", "Augment", "Tablet"],
    ko: ["육척봉", "쇠뇌", "창", "도리깨", "집중구", "버클러", "호신부", "경로석", "증강물", "서판"],
    ja: ["クォータースタッフ", "クロスボウ", "スピア", "フレイル", "フォーカス", "タリスマン", "ウェイストーン", "石板"],
  };
  for (const [lang, names] of Object.entries(classes)) {
    for (const name of names) {
      assert.equal(detectClipboardGame(withItemClass(lang, name)), "poe2", `${lang}: ${name}`);
    }
  }
});

test("detectClipboardGame: PoE 1에만 있는 한·영·일 단서를 각각 poe1로 판별한다", () => {
  const clues = {
    en: [
      "Critical Strike Chance: 5.00%",
      "Chance to Block: 25%",
      "Map Tier: 16",
      "Veiled Prefix",
      "Sockets: R-G-B W",
      "Sockets: A",
      '{ Master Crafted Prefix Modifier "Upgraded" }',
      "{ Corruption Implicit Modifier }",
      "{ Enchantment Modifier }",
      "{ Foulborn Unique Modifier }",
    ],
    ko: [
      "치명타 확률: 5.00%",
      "지도 등급: 16",
      "장막 접미어",
      "홈: R-G-B",
      '{ 대가의 제작 접두어 속성 부여 "강화된" }',
      "{ 타락 고정 속성 부여 }",
      "{ 속성 부여 인챈트 }",
    ],
    ja: [
      "クリティカル率: 5.00%",
      "マップティア: 16",
      "ヴェールサフィックス",
      "二重コラプト",
      "ソケット: R-G",
      "{ マスタークラフト プレフィックスモッド「強化」 }",
      "{ コラプト暗黙モッド }",
    ],
  };
  for (const [lang, lines] of Object.entries(clues)) {
    for (const clue of lines) {
      assert.equal(detectClipboardGame(withClue(lang, clue)), "poe1", `${lang}: ${clue}`);
    }
  }
  const classes = {
    en: ["Maps", "Shields", "Tinctures", "Warstaves", "Thrusting One Hand Swords", "Rune Daggers"],
    ko: ["지도", "방패", "팅크", "전쟁지팡이", "날카로운 한손 검", "룬 단검"],
    ja: ["マップ", "盾", "チンキ", "ウォースタッフ", "刺突剣"],
  };
  for (const [lang, names] of Object.entries(classes)) {
    for (const name of names) {
      assert.equal(detectClipboardGame(withItemClass(lang, name)), "poe1", `${lang}: ${name}`);
    }
  }
});

test("detectClipboardGame: 두 게임 단서가 함께 나오면 null, 줄바꿈·폭 없는 공백은 판별에 영향이 없다", () => {
  assert.equal(detectClipboardGame(withClue("en", "Spirit: 100\nCritical Strike Chance: 5.00%")), null);
  assert.equal(detectClipboardGame(withClue("ko", "홈: S S\n치명타 확률: 5.00%")), null);
  assert.equal(detectClipboardGame(withItemClass("en", "Quarterstaves").replace("Item Level: 83", "Map Tier: 16")), null);
  assert.equal(detectClipboardGame(withClue("ja", "スピリット: 100\nクリティカルヒット率: 5.00%")), "poe2");
  const crlf = withClue("en", "Critical Hit Chance: 5.00%").replace(/\n/g, "\r\n");
  assert.equal(detectClipboardGame(crlf), "poe2");
  assert.equal(detectClipboardGame(`​${withClue("en", "Map Tier: 16")}`), "poe1");
  assert.equal(detectClipboardGame(""), null);
});

test("parseItemClipboard.detectedGame: 실제 형태의 한·영·일 복사본을 게임별로 판별한다", () => {
  const poe2Bow = [
    "Item Class: Bows",
    "Rarity: Rare",
    "Woe Strike",
    "Recurve Bow",
    "--------",
    "Quality: +20% (augmented)",
    "Physical Damage: 41-76 (augmented)",
    "Critical Hit Chance: 5.00%",
    "Attacks per Second: 1.10",
    "--------",
    "Requires: Level 33, 82 Dex",
    "--------",
    "Sockets: S S",
    "--------",
    "Item Level: 79",
    "--------",
    "+20 to Dexterity",
  ].join("\n");
  const poe1Bow = [
    "Item Class: Bows",
    "Rarity: Rare",
    "Woe Strike",
    "Recurve Bow",
    "--------",
    "Quality: +20% (augmented)",
    "Physical Damage: 41-76 (augmented)",
    "Critical Strike Chance: 6.50%",
    "Attacks per Second: 1.10",
    "--------",
    "Requirements:",
    "Level: 33",
    "Dex: 82",
    "--------",
    "Sockets: G-G-G R",
    "--------",
    "Item Level: 79",
    "--------",
    "+20 to Dexterity",
  ].join("\n");
  const poe2Quarterstaff = [
    "아이템 종류: 육척봉",
    "아이템 희귀도: 희귀",
    "고통 주문",
    "우아한 육척봉",
    "--------",
    "물리 피해: 41~76",
    "치명타 명중 확률: 10.00%",
    "초당 공격 횟수: 1.40",
    "--------",
    "요구 사항: 레벨 52, 민첩 54, 지능 54",
    "--------",
    "홈: S S",
    "--------",
    "아이템 레벨: 81",
  ].join("\n");
  const poe1Dagger = [
    "아이템 종류: 단검",
    "아이템 희귀도: 희귀",
    "고통 주문",
    "도살자의 단검",
    "--------",
    "물리 피해: 25~98",
    "치명타 확률: 6.50%",
    "초당 공격 횟수: 1.50",
    "--------",
    "요구사항:",
    "레벨: 64",
    "민첩: 87",
    "지능: 87",
    "--------",
    "홈: G-B-G",
    "--------",
    "아이템 레벨: 84",
  ].join("\n");
  const poe2Sceptre = [
    "アイテムクラス: セプター",
    "レアリティ: レア",
    "破滅の印",
    "不動のセプター",
    "--------",
    "スピリット: 100",
    "--------",
    "装備条件：レベル 30, 知性 40",
    "--------",
    "アイテムレベル: 82",
    "--------",
    "スピリット +30",
  ].join("\n");
  const poe1Map = [
    "アイテムクラス: マップ",
    "レアリティ: レア",
    "暗黒の領域",
    "墓地のマップ",
    "--------",
    "マップティア: 16",
    "--------",
    "アイテムレベル: 83",
  ].join("\n");
  const cases = [
    [poe2Bow, "poe2", "en"],
    [poe1Bow, "poe1", "en"],
    [poe2Quarterstaff, "poe2", "ko"],
    [poe1Dagger, "poe1", "ko"],
    [poe2Sceptre, "poe2", "ja"],
    [poe1Map, "poe1", "ja"],
  ];
  for (const [raw, game, lang] of cases) {
    const parsed = parseItemClipboard(raw);
    assert.equal(parsed.lang, lang);
    assert.equal(parsed.detectedGame, game, raw.split("\n")[3]);
    assert.equal(detectClipboardGame(raw), game);
  }
});
