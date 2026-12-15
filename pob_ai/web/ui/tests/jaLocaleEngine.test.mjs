import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";
import { formatItemNormalizationError } from "../src/api.ts";
import {
  applyLocalizedTemplate,
  cleanStatForLookup,
  compilePack,
  extractSkeleton,
  normalizeKey,
} from "../src/gameI18nTables.ts";
import { loadUiCatalog } from "../src/locales/catalog.ts";
import { isValidGamePackForSlot } from "../src/locales/gamePackCache.ts";
import {
  formatAllocatesNode,
  formatBonded,
  formatFromNothing,
  formatGrantsSkill,
  formatSuperiorBase,
  translateCostString,
} from "../src/locales/gameTerms.ts";
import { normalizeJaSearchKey } from "../src/locales/ja/search.ts";
import { formatDetectedLocaleName } from "../src/locales/registry.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SHARED_JA_SEARCH_VECTORS = path.resolve(
  __dirname,
  "../../../tests/locales/ja/search_vectors.json",
);
const POE2_JA_BUNDLE_PATH = path.resolve(__dirname, "../../data/i18n/poe2-ja.json.gz");

test("프론트엔드 normalizeJaSearchKey는 백엔드 공유 벡터(search_vectors.json 17건)와 100% 일치한다", () => {
  const vectors = JSON.parse(fs.readFileSync(SHARED_JA_SEARCH_VECTORS, "utf8"));
  assert.ok(Array.isArray(vectors) && vectors.length >= 17);
  for (const row of vectors) {
    assert.equal(
      normalizeJaSearchKey(row.input),
      row.expected,
      `mismatch for ${JSON.stringify(row.input)} (${row.note})`,
    );
  }
});

test("compilePack은 기존 ko({en, ko})와 신규 ja({en, text}) statTemplates 스키마를 모두 컴파일한다", () => {
  const jaPack = compilePack({
    game: "poe2",
    lang: "ja",
    updatedAt: 1,
    sources: ["cdn-japanese"],
    classes: { Witch: "ウィッチ" },
    gems: { Fireball: "ファイアボール" },
    items: { "Ruby Ring": "ルビーの指輪" },
    nodeNames: { "Chaos Inoculation": "カオスイノキュレーション" },
    exactStats: { "Cannot be Frozen": "凍結状態にならない" },
    statTemplates: [
      { en: "+# to maximum Life", text: "最大ライフ +#" },
      { en: "#% increased Fire Damage per 10 Strength", text: "ストレングス10ごとに火ダメージが{0}%増加する" },
      { en: "Cannot be Chilled", text: "冷却状態にならない" },
    ],
  });

  assert.equal(jaPack.classes.get(normalizeKey("Witch")), "ウィッチ");
  assert.equal(jaPack.gems.get(normalizeKey("Fireball")), "ファイアボール");
  assert.equal(jaPack.items.get(normalizeKey("Ruby Ring")), "ルビーの指輪");
  assert.equal(jaPack.nodeNames.get(normalizeKey("Chaos Inoculation")), "カオスイノキュレーション");

  const tables = jaPack.statTables();
  assert.equal(tables.exactStats.get("cannot be frozen"), "凍結状態にならない");
  assert.equal(tables.exactStats.get("cannot be chilled"), "冷却状態にならない");

  const skel = extractSkeleton("+42 to maximum Life");
  const tpl = tables.statSkeletonsExact.get(skel.exactSkeleton);
  assert.equal(tpl, "最大ライフ +#");
  assert.equal(applyLocalizedTemplate(tpl, skel.numbers), "最大ライフ +42");

  const litSkel = extractSkeleton("8% increased Fire Damage per 10 Strength");
  const litBucket = tables.literalTemplates.get(litSkel.unsignedSkeleton);
  assert.ok(litBucket && litBucket.length === 1);
  assert.equal(
    applyLocalizedTemplate(litBucket[0].text, [litSkel.numbers[litBucket[0].paramIndices[0]]]),
    "ストレングス10ごとに火ダメージが8%増加する",
  );

  // 기존 ko({en, ko}) 스키마 하위 호환 검증
  const koPack = compilePack({
    game: "poe2",
    lang: "ko",
    updatedAt: 1,
    sources: ["local-extract"],
    statTemplates: [{ en: "+# to maximum Life", ko: "생명력 최대치 +#" }],
  });
  const koTpl = koPack.statTables().statSkeletonsExact.get("+# to maximum life");
  assert.equal(koTpl, "생명력 최대치 +#");

  // 비한국어 팩(ja)은 tpl.ko 전용 항목을 무시해 클라이언트 경계에서 한글 누수를 차단한다.
  const leakedJaPack = compilePack({
    game: "poe2",
    lang: "ja",
    updatedAt: 1,
    sources: ["ggg-cdn"],
    statTemplates: [{ en: "+# to Life", ko: "생명력 +#" }],
  });
  assert.equal(leakedJaPack.statTables().statSkeletonsExact.get("+# to life"), undefined);
});

test("언어별 고정 어구·모드 태그·비용 포매터는 PoE2 CostTypes 18종 전체와 일치하고 한국어 누수가 없다", () => {
  const jaCrafted = cleanStatForLookup("+42 to maximum Life (crafted)", "ja");
  assert.equal(jaCrafted.clean, "+42 to maximum Life");
  assert.equal(jaCrafted.suffixLocalized, " (クラフト)");
  assert.doesNotMatch(jaCrafted.suffixLocalized, /[가-힣]/);

  const koCrafted = cleanStatForLookup("+42 to maximum Life (crafted)", "ko");
  assert.equal(koCrafted.suffixLocalized, " (제작)");

  const enFallback = cleanStatForLookup("+42 to maximum Life (crafted)", "en");
  assert.equal(enFallback.suffixLocalized, " (crafted)");

  // PoE2 1.0.0.4 공식 CostTypes.datc64 18종 전량 일치 검증
  const costCases = [
    ["12 Mana", "12 マナ"],
    ["12 Life", "12 ライフ"],
    ["12 Energy Shield", "12 エナジーシールド"],
    ["12 Rage", "12 憤怒"],
    ["12 Ward", "12 ワード"],
    ["12% Mana", "マナの 12%"],
    ["12% Life", "ライフの 12%"],
    ["12% Ward", "ワードの 12%"],
    ["12% Unreserved Mana", "未リザーブマナの 12%"],
    ["12 Mana per second", "毎秒 12 マナ"],
    ["12 Life per second", "毎秒 12 ライフ"],
    ["12% Mana per second", "毎秒マナの 12%"],
    ["12% Life per second", "毎秒ライフの 12%"],
    ["12 Energy Shield per second", "毎秒 12 エナジーシールド"],
    ["12% Energy Shield per second", "毎秒エナジーシールドの 12%"],
    ["12% Energy Shield", "エナジーシールドの 12%"],
    ["12 Rage per second", "毎秒12の憤怒"],
    ["12 Ward per second", "毎秒12のワード"],
    ["15 Mana per second, 10 Spirit", "毎秒 15 マナ, 10 スピリット"],
  ];
  for (const [enCost, jaExpected] of costCases) {
    assert.equal(translateCostString(enCost, "ja"), jaExpected, enCost);
  }
  assert.equal(translateCostString("15 Mana per second", "ko"), "초당 15 마나");

  // PoE2 1.0.0.4 실측 공식 ClientStrings/CSD 문구 확인
  assert.equal(formatSuperiorBase("ルビーの指輪", "ja"), "上質な ルビーの指輪");
  assert.equal(formatAllocatesNode("不屈", "ja"), "不屈 を割り当てる");
  assert.equal(formatGrantsSkill("15", "ファイアボール", "ja"), "スキルを付与: レベル 15 ファイアボール");
  assert.equal(formatGrantsSkill(undefined, "ファイアボール", "ja"), "スキルを付与: ファイアボール");
  assert.equal(formatBonded("最大ライフ +20", "ja"), "絆 最大ライフ +20");
  // 수동 번역 문구로 official을 위장하지 않도록 ja는 null을 반환해 번들 원문에 위임한다.
  assert.equal(formatFromNothing("カオスイノキュレーション", "ja"), null);
});

test("일본어 UI 카탈로그(ja/common.ts)와 클립보드 오류 포매터는 한국어가 누수되지 않는다", async () => {
  const jaCat = await loadUiCatalog("ja");
  assert.equal(jaCat["lang.switcher.aria"], "言語切り替え");
  assert.equal(jaCat["common.retry"], "再試行");
  for (const value of Object.values(jaCat)) {
    assert.doesNotMatch(value, /[가-힣]/);
  }

  assert.equal(formatDetectedLocaleName("zh-tw", "ja"), "繁体字中国語");
  const jaBlocked = formatItemNormalizationError(
    { blockCategory: "unsupported_language", detectedLang: "zh-tw", unresolvedLines: [] },
    "ja",
    "compare",
  );
  assert.match(jaBlocked.message, /繁体字中国語/);
  assert.match(jaBlocked.message, /比較を中止しました/);
  assert.doesNotMatch(jaBlocked.message, /[가-힣]/);

  const jaAmbig = formatItemNormalizationError(
    { blockCategory: "ambiguous_mod", copyMode: "advanced", unresolvedLines: ["最大ライフ +40"] },
    "ja",
    "equip",
  );
  assert.match(jaAmbig.message, /通常コピー\(Ctrl\+C\)/);
  assert.doesNotMatch(jaAmbig.message, /[가-힣]/);
});

test("실측 PoE 2 일본어 번들(poe2-ja.json.gz)을 프론트엔드 compilePack으로 컴파일하고 스탯·직업·아이템을 번역한다", () => {
  assert.ok(fs.existsSync(POE2_JA_BUNDLE_PATH), "poe2-ja.json.gz must exist");
  const pack = JSON.parse(zlib.gunzipSync(fs.readFileSync(POE2_JA_BUNDLE_PATH)).toString("utf8"));

  assert.equal(isValidGamePackForSlot(pack, "poe2", "ja"), true);
  assert.equal(isValidGamePackForSlot(pack, "poe2", "ko"), false);
  // 한국어 전용 외부 소스가 일본어 번들에 섞이지 않아야 한다.
  for (const src of pack.sources) {
    assert.doesNotMatch(src, /kakao|poe-game-data-ko|repoe-korean/i);
  }

  const compiled = compilePack(pack);
  assert.ok(compiled.classes.size >= 30);
  assert.ok(compiled.gems.size >= 1000);
  assert.ok(compiled.items.size >= 5000);
  assert.ok(compiled.nodeNames.size >= 2500);

  const tables = compiled.statTables();
  assert.ok(tables.exactStats.size >= 15000);
  assert.ok(tables.statSkeletonsExact.size + tables.statSkeletonsUnsigned.size >= 10000);

  // 실제 PoE 2 스탯 문장 치환 검증
  const lifeSkel = extractSkeleton("+42 to maximum Life");
  const lifeTpl =
    tables.statSkeletonsExact.get(lifeSkel.exactSkeleton) ??
    tables.statSkeletonsUnsigned.get(lifeSkel.unsignedSkeleton);
  assert.ok(lifeTpl, "poe2-ja bundle must translate '+# to maximum Life'");
  const lifeJa = applyLocalizedTemplate(lifeTpl, lifeSkel.numbers);
  assert.match(lifeJa, /42/);
  assert.match(lifeJa, /ライフ/);
  assert.doesNotMatch(lifeJa, /[가-힣]/);
});
