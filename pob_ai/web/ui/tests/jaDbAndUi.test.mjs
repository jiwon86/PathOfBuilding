import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";
import { createServer } from "vite";
import { dbNeedsKoreanPack, dbNeedsLocalePack } from "../src/db/koreanPackNeed.ts";
import { formatCleanTransitionText } from "../src/db/patchVersionLabels.ts";
import { dbCategories } from "../src/db/route.ts";
import { BuildInputError, resolveBuildImportPayload } from "../src/buildInput.ts";
import { equipmentSlotLabel } from "../src/equipmentSlots.ts";
import { loadUiCatalog } from "../src/locales/catalog.ts";
import { EN_COMMON_MESSAGES } from "../src/locales/en/common.ts";
import { JA_COMMON_MESSAGES } from "../src/locales/ja/common.ts";
import { KO_COMMON_MESSAGES } from "../src/locales/ko/common.ts";
import {
  BASE_SEO_LOCALES,
  computeDocumentSeoLinks,
  isValidJaSeoText,
  shouldPreserveExistingHreflang,
} from "../src/seoMeta.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const UI_ROOT = path.resolve(__dirname, "..");
const POE2_JA_BUNDLE_PATH = path.resolve(__dirname, "../../data/i18n/poe2-ja.json.gz");

let server;
let buildRows;
let resolveJaDbItemName;
let facetLabel;
let catalogueFacets;
let facetTitle;
let filterCatalogue;
let sortCatalogue;
let buildGemPatchTooltip;
let changeName;
let formatVariantLabel;
let poe2JaPack;
let stubbedWindow = false;

before(async () => {
  poe2JaPack = JSON.parse(zlib.gunzipSync(fs.readFileSync(POE2_JA_BUNDLE_PATH)).toString("utf8"));
  if (typeof globalThis.window === "undefined") {
    stubbedWindow = true;
    globalThis.window = {
      matchMedia: () => ({
        matches: false,
        addEventListener() {},
        removeEventListener() {},
      }),
    };
  }
  server = await createServer({
    root: UI_ROOT,
    configFile: false,
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  const rowsMod = await server.ssrLoadModule("/src/db/rows.ts");
  const filtersMod = await server.ssrLoadModule("/src/db/filters.ts");
  const patchDiffMod = await server.ssrLoadModule("/src/db/patchTooltipDiff.ts");
  const changesMod = await server.ssrLoadModule("/src/db/DbChanges.tsx");
  buildRows = rowsMod.buildRows;
  resolveJaDbItemName = rowsMod.resolveJaDbItemName;
  facetLabel = rowsMod.facetLabel;
  catalogueFacets = filtersMod.catalogueFacets;
  facetTitle = filtersMod.facetTitle;
  filterCatalogue = filtersMod.filterCatalogue;
  sortCatalogue = filtersMod.sortCatalogue;
  buildGemPatchTooltip = patchDiffMod.buildGemPatchTooltip;
  changeName = changesMod.changeName;
  formatVariantLabel = changesMod.formatVariantLabel;
});

after(async () => {
  await server?.close();
  if (stubbedWindow) {
    delete globalThis.window;
  }
});

test("dbNeedsLocalePack은 EN/KO 기존 정책을 보존하고 JA는 PoE 2 DB에서만 팩을 요청한다", () => {
  for (const section of dbCategories) {
    assert.equal(dbNeedsLocalePack("poe1", section, "en"), dbNeedsKoreanPack(section, false), `en poe1 ${section}`);
    assert.equal(dbNeedsLocalePack("poe2", section, "en"), dbNeedsKoreanPack(section, false), `en poe2 ${section}`);
    assert.equal(dbNeedsLocalePack("poe1", section, "ko"), dbNeedsKoreanPack(section, true), `ko poe1 ${section}`);
    assert.equal(dbNeedsLocalePack("poe2", section, "ko"), dbNeedsKoreanPack(section, true), `ko poe2 ${section}`);
    // PoE 2 ja만 공식 일본어 팩을 요청하고 PoE 1 ja 및 미지원 언어는 추가 요청 0건이어야 한다.
    assert.equal(dbNeedsLocalePack("poe2", section, "ja"), true, `ja poe2 ${section}`);
    assert.equal(dbNeedsLocalePack("poe1", section, "ja"), false, `ja poe1 ${section}`);
    assert.equal(dbNeedsLocalePack("poe2", section, "zh-tw"), false, `zh-tw poe2 ${section}`);
    assert.equal(dbNeedsLocalePack("poe2", section, "ru"), false, `ru poe2 ${section}`);
  }
});

test("en/ko/ja 핵심 UI 카탈로그는 100% 동일한 키 집합을 가지며 ja는 지연 로딩된다", async () => {
  const enKeys = Object.keys(EN_COMMON_MESSAGES).sort();
  const koKeys = Object.keys(KO_COMMON_MESSAGES).sort();
  const jaKeys = Object.keys(JA_COMMON_MESSAGES).sort();

  assert.ok(enKeys.length >= 290, `Expected >= 290 common UI keys, got ${enKeys.length}`);
  assert.deepEqual(koKeys, enKeys, "KO_COMMON_MESSAGES keyset mismatch");
  assert.deepEqual(jaKeys, enKeys, "JA_COMMON_MESSAGES keyset mismatch");

  const extractPlaceholders = (s) => [...s.matchAll(/\{([a-zA-Z0-9_]+)\}/g)].map((m) => m[1]).sort();
  for (const key of enKeys) {
    assert.ok(EN_COMMON_MESSAGES[key].trim().length > 0, `Empty en value: ${key}`);
    assert.ok(KO_COMMON_MESSAGES[key].trim().length > 0, `Empty ko value: ${key}`);
    assert.ok(JA_COMMON_MESSAGES[key].trim().length > 0, `Empty ja value: ${key}`);
    // EN/JA UI 카탈로그에는 한국어 문자열이 절대 누수되면 안 되며, KO에서는 '도감' 표현을 쓰지 않는다.
    assert.equal(/[가-힣]/.test(EN_COMMON_MESSAGES[key]), false, `Hangul leaked in en/${key}`);
    assert.equal(/[가-힣]/.test(JA_COMMON_MESSAGES[key]), false, `Hangul leaked in ja/${key}`);
    assert.equal(KO_COMMON_MESSAGES[key].includes("도감"), false, `Forbidden '도감' in ko/${key}`);
    // 변수 보간 플레이스홀더({label}, {slots}, {count} 등)는 en/ko/ja 3개 언어에서 정확히 일치해야 한다.
    const enVars = extractPlaceholders(EN_COMMON_MESSAGES[key]);
    assert.deepEqual(extractPlaceholders(KO_COMMON_MESSAGES[key]), enVars, `Placeholder mismatch in ko/${key}`);
    assert.deepEqual(extractPlaceholders(JA_COMMON_MESSAGES[key]), enVars, `Placeholder mismatch in ja/${key}`);
  }

  // 핵심 퍼널 컴포넌트가 참조하는 모든 tKey("...") 키가 카탈로그에 실제 등록돼 있는지 정적 검증한다.
  const funnelFiles = [
    "src/App.tsx",
    "src/components/HeroIndex.tsx",
    "src/components/AccountMenu.tsx",
    "src/components/SiteHeader.tsx",
    "src/components/ImportModal.tsx",
    "src/components/ItemCompareModal.tsx",
    "src/db/DbCatalogue.tsx",
    "src/db/DbWorkspace.tsx",
    "src/db/DbInspector.tsx",
    "src/db/DbActions.tsx",
    "src/db/DbChanges.tsx",
    "src/db/DbNotice.tsx",
  ];
  const enKeySet = new Set(enKeys);
  for (const rel of funnelFiles) {
    const src = fs.readFileSync(path.join(UI_ROOT, rel), "utf8");
    for (const m of src.matchAll(/\btKey\(\s*["']([^"']+)["']/g)) {
      assert.ok(enKeySet.has(m[1]), `Missing UI catalog key '${m[1]}' referenced in ${rel}`);
    }
  }

  const loadedJa = await loadUiCatalog("ja");
  assert.equal(typeof loadedJa["nav.db"], "string");
  assert.equal(loadedJa["nav.db"], JA_COMMON_MESSAGES["nav.db"]);
  assert.equal(typeof loadedJa["db.section.items"], "string");
  assert.equal(loadedJa["db.section.items"], JA_COMMON_MESSAGES["db.section.items"]);

  // EN/KO 카탈로그는 첫 페인트 영문 깜빡임을 막기 위해 i18n.tsx에 정적 시드되고,
  // ja 카탈로그는 i18n.tsx에 정적 import되지 않고 catalog.ts에서 동적 지연 로드되어야 한다.
  const i18nSrc = fs.readFileSync(path.join(UI_ROOT, "src/i18n.tsx"), "utf8");
  const catalogSrc = fs.readFileSync(path.join(UI_ROOT, "src/locales/catalog.ts"), "utf8");
  assert.match(i18nSrc, /from\s+["']\.\/locales\/ko\/common["']/);
  assert.match(i18nSrc, /from\s+["']\.\/locales\/en\/common["']/);
  assert.equal(/locales\/ja\/common/.test(i18nSrc), false, "ja/common must stay lazy-loaded");
  assert.match(catalogSrc, /import\(["']\.\/ja\/common\.ts["']\)/);
});

test("실제 poe2-ja.json.gz 기반 DB 아이템·젬·소켓 장착물·패시브 행과 일본어 검색 정규화가 동작한다", () => {
  const rubyJa = poe2JaPack.items["Ruby Ring"];
  const ironRingJa = poe2JaPack.items["Iron Ring"];
  const sparkJa = poe2JaPack.gems["Spark"];
  const desertRuneJa = poe2JaPack.items["Desert Rune"];
  assert.ok(rubyJa && isValidJaSeoText(rubyJa, "Ruby Ring"), `Unexpected Ruby Ring JA: ${rubyJa}`);
  assert.ok(ironRingJa && isValidJaSeoText(ironRingJa, "Iron Ring"), `Unexpected Iron Ring JA: ${ironRingJa}`);
  assert.ok(sparkJa && isValidJaSeoText(sparkJa, "Spark"), `Unexpected Spark JA: ${sparkJa}`);
  assert.ok(desertRuneJa && isValidJaSeoText(desertRuneJa, "Desert Rune"), `Unexpected Desert Rune JA: ${desertRuneJa}`);

  const mockIndex = {
    game: "poe2",
    treeVersion: "0_5",
    items: [
      {
        id: "base--ruby-ring",
        kind: "base",
        name: "Ruby Ring",
        nameKo: "루비 반지",
        baseName: "Ruby Ring",
        baseNameKo: "루비 반지",
        slotGroup: "ring",
        itemType: "Ring",
        reqLevel: 16,
        summaryLines: ["+(20-30)% to Fire Resistance"],
      },
      {
        id: "base--iron-ring",
        kind: "base",
        name: "Iron Ring",
        nameKo: "철 반지",
        baseName: "Iron Ring",
        baseNameKo: "철 반지",
        slotGroup: "ring",
        itemType: "Ring",
        reqLevel: 1,
        summaryLines: ["Adds 1 to 4 Physical Damage to Attacks"],
      },
    ],
    gems: [
      {
        id: "gem--spark",
        name: "Spark",
        nameKo: "불꽃",
        support: false,
        color: "int",
        tags: ["spell", "projectile", "lightning"],
        tagString: "Spell, Projectile, Lightning",
        reqLevel: 1,
        summaryLine: "Launches unpredictable sparks",
      },
    ],
    socketables: [
      {
        id: "rune--desert-rune",
        kind: "rune",
        name: "Desert Rune",
        nameKo: "사막 룬",
        baseName: "Desert Rune",
        baseNameKo: "사막 룬",
        slots: ["weapon", "armour"],
        reqLevel: 5,
        summaryLine: "Adds Fire Damage",
      },
    ],
  };

  const noopTranslateNode = (_game, node) => ({
    name: { text: node.name, original: node.name, origin: "en" },
    stats: node.stats.map((s) => ({ text: s, original: s, isReminder: false, origin: "en" })),
    untranslatedTexts: [],
    hasMt: false,
  });

  // 1) 아이템: 히라가나·전각 공백·영문 폴백 검색 및 일본어 정렬
  const itemRowsJa = buildRows("items", mockIndex, undefined, poe2JaPack, noopTranslateNode, "ja");
  const rubyRow = itemRowsJa.find((r) => r.id === "base--ruby-ring");
  assert.equal(rubyRow?.localized, rubyJa);
  assert.ok(rubyRow?.jaSearchText);

  // 히라가나 입력으로 카타카나 아이템명 검색(るびー → ルビーの指輪)
  const hitByHiragana = filterCatalogue(itemRowsJa, new URLSearchParams("q=るびー"), "ja").filtered;
  assert.deepEqual(hitByHiragana.map((r) => r.id), ["base--ruby-ring"]);

  // 전각 공백(　)으로 분리된 다중 토큰 일본어 검색
  const hitByFullwidthSpace = filterCatalogue(itemRowsJa, new URLSearchParams("q=るびー　指輪"), "ja").filtered;
  assert.deepEqual(hitByFullwidthSpace.map((r) => r.id), ["base--ruby-ring"]);

  // 영문 폴백 검색도 일본어 UI에서 동작해야 한다
  const hitByEnglish = filterCatalogue(itemRowsJa, new URLSearchParams("q=iron ring"), "ja").filtered;
  assert.deepEqual(hitByEnglish.map((r) => r.id), ["base--iron-ring"]);

  // 일본어 UI에서 한국어 단어('루비', '베이스')는 jaSearchText에 포함되지 않아 0건이어야 한다
  assert.deepEqual(filterCatalogue(itemRowsJa, new URLSearchParams("q=루비"), "ja").filtered, []);
  assert.deepEqual(filterCatalogue(itemRowsJa, new URLSearchParams("q=베이스"), "ja").filtered, []);

  // 일본어 사전 로딩 전(pack=undefined)에도 PoE 2 ja 모드는 영문/일본어 패싯 기반 jaSearchText를 생성해 한글 검색을 차단한다
  const itemRowsJaBeforePack = buildRows("items", mockIndex, undefined, undefined, noopTranslateNode, "ja");
  assert.equal(typeof itemRowsJaBeforePack[0].jaSearchText, "string");
  assert.deepEqual(filterCatalogue(itemRowsJaBeforePack, new URLSearchParams("q=루비"), "ja").filtered, []);
  assert.deepEqual(
    filterCatalogue(itemRowsJaBeforePack, new URLSearchParams("q=ruby ring"), "ja").filtered.map((r) => r.id),
    ["base--ruby-ring"],
  );

  // Intl.Collator("ja") 기반 이름 정렬
  const sortedJa = sortCatalogue(itemRowsJa, "name", "ja");
  const expectedOrder = [...itemRowsJa]
    .sort((a, b) => new Intl.Collator("ja", { numeric: true, sensitivity: "base" }).compare(a.localized, b.localized))
    .map((r) => r.id);
  assert.deepEqual(sortedJa.map((r) => r.id), expectedOrder);

  // 동명 베이스 접미어 규칙(db_seo.py 합의 계약):
  // items[name] 정확 일치 우선, 미존재 시 kind==="base" + /^ \(.+\)$/ 접미어 + 유효 items[baseName] 조합(unique 미적용).
  assert.equal(
    resolveJaDbItemName({ "Ruby Ring": "ルビーの指輪" }, "Ruby Ring (Level 45)", "base", "Ruby Ring"),
    "ルビーの指輪 (Level 45)",
  );
  assert.equal(
    resolveJaDbItemName({ "Ruby Ring": "ルビーの指輪" }, "Ruby Ring (#1)", "base", "Ruby Ring"),
    "ルビーの指輪 (#1)",
  );
  assert.equal(
    resolveJaDbItemName(
      { "Ruby Ring (Level 45)": "上質ルビーの指輪", "Ruby Ring": "ルビーの指輪" },
      "Ruby Ring (Level 45)",
      "base",
      "Ruby Ring",
    ),
    "上質ルビーの指輪",
  );
  assert.equal(
    resolveJaDbItemName({ "Ruby Ring": "ルビーの指輪" }, "Ruby Ring (Level 45)", "unique", "Ruby Ring"),
    null,
  );
  assert.equal(
    resolveJaDbItemName({ "Soul Crystal": "ソウルクリスタル: {0}" }, "Soul Crystal (Level 45)", "base", "Soul Crystal"),
    null,
  );

  // 2) 젬: 카타카나 ↔ 히라가나 검색(すぱーく → スパーク) 및 일본어 태그 라벨
  const gemRowsJa = buildRows("gems", mockIndex, undefined, poe2JaPack, noopTranslateNode, "ja");
  assert.equal(gemRowsJa[0].localized, sparkJa);
  assert.equal(/[가-힣]/.test(gemRowsJa[0].subLocalized ?? ""), false);
  const hitGemHiragana = filterCatalogue(gemRowsJa, new URLSearchParams("q=すぱーく"), "ja").filtered;
  assert.deepEqual(hitGemHiragana.map((r) => r.id), ["gem--spark"]);

  // 3) 소켓 장착물: 실제 일본어 룬명 매칭
  const sockRowsJa = buildRows("socketables", mockIndex, undefined, poe2JaPack, noopTranslateNode, "ja");
  assert.equal(sockRowsJa[0].localized, desertRuneJa);
  const hitRune = filterCatalogue(sockRowsJa, new URLSearchParams(`q=${encodeURIComponent(desertRuneJa)}`), "ja").filtered;
  assert.deepEqual(hitRune.map((r) => r.id), ["rune--desert-rune"]);

  // 4) 패시브: nodesById / nodeNames + 전직 번역(pack.classes)
  const sampleNodeEntry = Object.entries(poe2JaPack.nodesById).find(
    ([, val]) => val && typeof val.name === "string" && typeof val.en === "string" && isValidJaSeoText(val.name, val.en),
  );
  assert.ok(sampleNodeEntry, "Expected at least one translated PoE 2 passive node in poe2-ja.json.gz");
  const [sampleNodeId, sampleNodeData] = sampleNodeEntry;
  const mockTree = {
    game: "poe2",
    treeVersion: "0_5",
    nodes: [
      {
        id: Number(sampleNodeId),
        name: sampleNodeData.en,
        type: "Notable",
        ascendancy: "Stormweaver",
        stats: ["+10 to Intelligence"],
        x: 0,
        y: 0,
      },
    ],
  };
  const passiveRowsJa = buildRows("passives", undefined, mockTree, poe2JaPack, noopTranslateNode, "ja");
  assert.equal(passiveRowsJa.length, 1);
  assert.equal(passiveRowsJa[0].localized, sampleNodeData.name);
  assert.equal(passiveRowsJa[0].subLocalized, poe2JaPack.classes["Stormweaver"]);

  // 5) 패싯 제목·라벨 일본어 출력 및 한국어 누수 0건
  const itemFacets = catalogueFacets("items", "poe2", itemRowsJa, new URLSearchParams());
  for (const facet of itemFacets) {
    const titleJa = facetTitle(facet, "ja");
    assert.ok(titleJa.length > 0);
    assert.equal(/[가-힣]/.test(titleJa), false, `Hangul leaked in facet title ${facet.key}: ${titleJa}`);
  }
  assert.equal(facetLabel("slotGroup", "ring", "poe2", "ja"), "指輪");
  assert.equal(facetLabel("tag", "lightning", "poe2", "ja"), "雷");

  // 6) KO/EN 회귀 0건(실제 KO 팩 패시브 포함) & PoE 1 JA 무개입 검증
  const itemRowsKo = buildRows("items", mockIndex, undefined, undefined, noopTranslateNode, "ko");
  assert.equal(itemRowsKo[0].localized, undefined);
  assert.equal(itemRowsKo[0].jaSearchText, undefined);
  assert.equal(itemRowsKo[0].ko, "루비 반지");

  const mockKoPack = {
    game: "poe2",
    lang: "ko",
    updatedAt: 1,
    sources: ["local-extract"],
    classes: { Stormweaver: "폭풍술사" },
    gems: {},
    items: {},
    nodeNames: { [sampleNodeData.en]: "테스트 주요 노드" },
    nodesById: {
      [sampleNodeId]: { en: sampleNodeData.en, name: "테스트 주요 노드", stats: ["지능 +10"] },
    },
    exactStats: {},
    statTemplates: [],
  };
  const passiveRowsKo = buildRows("passives", undefined, mockTree, mockKoPack, noopTranslateNode, "ko");
  assert.equal(passiveRowsKo[0].ko, "테스트 주요 노드");
  assert.equal(passiveRowsKo[0].subKo, "폭풍술사");
  assert.equal(passiveRowsKo[0].localized, undefined);
  assert.equal(passiveRowsKo[0].jaSearchText, undefined);

  const poe1Index = { ...mockIndex, game: "poe1" };
  const poe1RowsJa = buildRows("items", poe1Index, undefined, poe2JaPack, noopTranslateNode, "ja");
  assert.equal(poe1RowsJa[0].localized, undefined);
  assert.equal(poe1RowsJa[0].jaSearchText, undefined);
});

test("isValidJaSeoText와 computeDocumentSeoLinks는 서버 SSR(db_seo.py) 한정 일본어 SEO 규칙과 일치한다", () => {
  // 유효/무효 일본어 번역명 판정
  assert.equal(isValidJaSeoText("ルビーの指輪", "Ruby Ring"), true);
  assert.equal(isValidJaSeoText("スパーク", "Spark"), true);
  assert.equal(isValidJaSeoText("Ruby Ring", "Ruby Ring"), false);
  assert.equal(isValidJaSeoText("12345", "12345"), false);
  assert.equal(isValidJaSeoText("", "Ruby Ring"), false);
  assert.equal(isValidJaSeoText(null, "Ruby Ring"), false);
  assert.equal(isValidJaSeoText("ソウルクリスタル: {0}", "Soul Crystal"), false);
  assert.equal(isValidJaSeoText("[Fire|火] ダメージ", "Fire Damage"), false);
  assert.equal(isValidJaSeoText("スパーク", "スパーク"), false);

  // 1) ja.seo 비활성 강제 시: ?lang=ja 요청이어도 EN canonical 유지, hreflang="ja" 미출력 및 stale 제거 목록 포함
  const disabledRes = computeDocumentSeoLinks(
    "/db/poe2/items/base--ruby-ring",
    "ja",
    ["en", "ko", "ja"],
    ["en", "ko"],
  );
  assert.equal(disabledRes.canonicalUrl, "https://pobagent.com/db/poe2/items/base--ruby-ring");
  assert.deepEqual(
    disabledRes.alternates.map((a) => a.hreflang),
    ["en", "ko", "x-default"],
  );
  assert.ok(disabledRes.staleHreflangs.includes("ja"));

  // 2) Stage 1 Beta 기본 레지스트리(ja.seo === true): 번역된 PoE 2 상세 페이지는 자기 canonical(?lang=ja) + 상호 hreflang="ja" 발행
  const jaEnabled = ["en", "ko", "ja"];
  const translatedRes = computeDocumentSeoLinks(
    "/db/poe2/items/base--ruby-ring",
    "ja",
    ["en", "ko", "ja"],
  );
  assert.equal(translatedRes.canonicalUrl, "https://pobagent.com/db/poe2/items/base--ruby-ring?lang=ja");
  assert.deepEqual(
    translatedRes.alternates.map((a) => a.hreflang),
    ["en", "ko", "ja", "x-default"],
  );
  assert.equal(translatedRes.staleHreflangs.includes("ja"), false);

  // 3) ja SEO 활성화 상태여도 PoE 1·미번역 PoE 2 상세·affixes·history(availableSeoLocales=["en","ko"])는
  //    hreflang="ja"와 ?lang=ja canonical을 절대 발행하지 않고 staleHreflangs에 "ja"를 포함한다.
  const excludedRes = computeDocumentSeoLinks(
    "/db/poe1/items/base--ruby-ring",
    "ja",
    ["en", "ko"],
    jaEnabled,
  );
  assert.equal(excludedRes.canonicalUrl, "https://pobagent.com/db/poe1/items/base--ruby-ring");
  assert.deepEqual(
    excludedRes.alternates.map((a) => a.hreflang),
    ["en", "ko", "x-default"],
  );
  assert.ok(excludedRes.staleHreflangs.includes("ja"));

  // 4) availableSeoLocales를 생략한 일반 페이지(홈·가이드 등)는 ja SEO가 켜져 있어도 기본 EN/KO만 허용한다.
  assert.deepEqual(BASE_SEO_LOCALES, ["en", "ko"]);
  const homeDefaultRes = computeDocumentSeoLinks("/", "ja", undefined, jaEnabled);
  assert.equal(homeDefaultRes.canonicalUrl, "https://pobagent.com/");
  assert.deepEqual(
    homeDefaultRes.alternates.map((a) => a.hreflang),
    ["en", "ko", "x-default"],
  );
  assert.ok(homeDefaultRes.staleHreflangs.includes("ja"));

  // 5) EN/KO 동일 경로 초기 SSR 로드 시에만 SSR이 내려준 hreflang="ja"를 보존하고, 다른 경로 SPA 이동 시에는 제거한다.
  assert.equal(
    shouldPreserveExistingHreflang(
      "https://pobagent.com/db/poe2/items/base--ruby-ring?lang=ko",
      "/db/poe2/items/base--ruby-ring",
      "ja",
      ["ja"],
      jaEnabled,
    ),
    true,
  );
  assert.equal(
    shouldPreserveExistingHreflang(
      "https://pobagent.com/db/poe2/items/base--ruby-ring",
      "/db/poe2/items/base--iron-ring",
      "ja",
      ["ja"],
      jaEnabled,
    ),
    false,
  );
  assert.equal(
    shouldPreserveExistingHreflang(
      "https://pobagent.com/db/poe2/items/base--ruby-ring",
      "/db/poe2/items/base--ruby-ring",
      "ja",
      ["ja"],
      ["en", "ko"],
    ),
    false,
  );
});

test("buildGemPatchTooltip은 비한국어(isKo=false) 모드에서 ch.ko 한국어 문자열을 누수시키지 않는다", () => {
  const baseTooltip = {
    name: "Spark",
    support: false,
    statSets: [{ stats: [{ text: "Deals 1 to 10 Lightning Damage" }] }],
  };
  const detail = {
    defaultLevel: 20,
    availableLevels: [20],
    levelTooltips: { "20": baseTooltip },
    tooltip: baseTooltip,
  };
  const changes = [
    {
      field: "levels.20.stat.mana_cost",
      kind: "modified",
      direction: "buff",
      before: 1,
      after: 2,
      ko: { field: "마나 소모", before: "마나 +1", after: "마나 +2" },
    },
    {
      field: "altQuality.mana",
      kind: "modified",
      direction: "buff",
      before: 1,
      after: 2,
      ko: { field: "젬링 추가 퀄리티 (20%) · 마나", before: "마나 +1", after: "마나 +2" },
    },
  ];
  const nonKo = buildGemPatchTooltip(detail, changes, false);
  const allNonKoLines = [
    ...nonKo.patchStatLines.map((l) => `${l.text} ${l.beforeText ?? ""} ${l.pretranslatedKo ?? ""}`),
    ...(nonKo.tooltip.altQualityStats ?? []).map((l) => `${l.text} ${l.beforeText ?? ""} ${l.pretranslatedKo ?? ""}`),
  ].join("\n");
  assert.equal(/[가-힣]/.test(allNonKoLines), false, `Hangul leaked in non-KO patch diff: ${allNonKoLines}`);
  assert.ok(nonKo.propertyDiffs.length >= 1, "Numeric fallback propertyDiff should still be preserved");

  // KO 모드에서는 기존처럼 ch.ko 기반 한국어 프리번역 줄을 정상 생성한다.
  const ko = buildGemPatchTooltip(detail, changes, true);
  assert.ok(ko.patchStatLines.some((l) => l.text.includes("마나 +2")));
  assert.ok((ko.tooltip.altQualityStats ?? []).some((l) => l.text.includes("마나 +2")));
});

test("DbCatalogue와 사용자 노출 UI 텍스트에는 '도감' 대신 'DB'를 사용한다", () => {
  const catalogueSrc = fs.readFileSync(path.join(UI_ROOT, "src/db/DbCatalogue.tsx"), "utf8");
  assert.equal(catalogueSrc.includes("도감"), false, "DbCatalogue.tsx must use 'DB', never '도감'");
});

test("equipmentSlotLabel·changeName·formatVariantLabel은 boolean 하위 호환과 EN/KO/JA 다국어 출력을 모두 보장한다", () => {
  // boolean 하위 호환
  assert.equal(equipmentSlotLabel("Body Armour", true), "갑옷");
  assert.equal(equipmentSlotLabel("Body Armour", false), "Body Armour");
  assert.equal(equipmentSlotLabel("Flask 1", true), "플라스크 1");

  // LocaleId 확장 (ja 공식 PoE 2 장비 슬롯 용어 + 한국어 누수 0건)
  const jaSlots = [
    ["Weapon 1", "メイン武器 I"],
    ["Weapon 2 Swap", "サブ武器 II"],
    ["Helmet", "兜"],
    ["Body Armour", "鎧"],
    ["Ring 1", "指輪 1"],
    ["Flask 1", "フラスコ 1"],
    ["Charm 2", "チャーム 2"],
    ["Jewel 3", "ジュエルソケット 3"],
    ["Abyssal Socket", "アビスソケット"],
    ["Belt Abyssal Socket 1", "ベルト アビスソケット 1"],
    ["Body Armour Abyssal Socket 2", "鎧 アビスソケット 2"],
  ];
  assert.equal(equipmentSlotLabel("Belt Abyssal Socket 1", true), "허리띠 심연 소켓 1");
  for (const [enSlot, expectedJa] of jaSlots) {
    const out = equipmentSlotLabel(enSlot, "ja");
    assert.equal(out, expectedJa, `equipmentSlotLabel(${enSlot}, "ja")`);
    assert.equal(/[가-힣]/.test(out), false, `Hangul leaked in JA slot ${enSlot}: ${out}`);
    assert.equal(equipmentSlotLabel(enSlot, "en"), enSlot);
    assert.equal(equipmentSlotLabel(enSlot, "zh-tw"), enSlot);
  }

  // changeName / formatVariantLabel / formatCleanTransitionText EN/KO/JA
  assert.equal(changeName("buff", true), "상향");
  assert.equal(changeName("buff", false), "Buff");
  assert.equal(changeName("buff", "ja"), "上方修正");
  assert.equal(changeName("nerf", "ja"), "下方修正");
  assert.equal(formatVariantLabel("Current", "1_0", true), "현재 (1.0)");
  assert.equal(formatVariantLabel("Current", "1_0", false), "Current (1.0)");
  assert.equal(formatVariantLabel("Current", "1_0", "ja"), "現在 (1.0)");
  assert.equal(formatVariantLabel("Current Variant", "1_0", "ja"), "現在 1.0 Variant");
  assert.equal(formatCleanTransitionText("PoE 2 1.0", "PoE 2 1.0", "ja"), "PoE 2 1.0 最新アップデート");
  assert.equal(formatCleanTransitionText("PoE 2 1.0", "PoE 2 1.0", "ko"), "PoE 2 1.0 최근 업데이트");
  assert.equal(formatCleanTransitionText("PoE 2 1.0", "PoE 2 1.0", "en"), "PoE 2 1.0 Latest Update");
  assert.match(formatCleanTransitionText("PoE 2 1.0", "PoE 2 1.0", "ja", 1765700000), /アップデート\)$/);

  // buildInput.ts: 일본어 아이템 클립보드 헤더 감지 및 일본어 오류 메시지
  assert.throws(
    () => resolveBuildImportPayload("アイテムクラス: 指輪\nレアリティ: レア\nルビーの指輪", { mode: "code", lang: "ja" }),
    (err) => err instanceof BuildInputError && err.code === "item_clipboard" && !/[가-힣]/.test(err.message) && /装備/.test(err.message),
  );
  assert.throws(
    () => resolveBuildImportPayload("https://example.com/build", { mode: "url", lang: "ja" }),
    (err) => err instanceof BuildInputError && err.code === "unsupported_url" && !/[가-힣]/.test(err.message) && /未対応/.test(err.message),
  );

  // DbActions.tsx는 packs[game]을 쓰기 전에 pack.lang === lang을 검증해 KO→JA 전환 시 한국어 캐시 누수를 막는다.
  const dbActionsSrc = fs.readFileSync(path.join(UI_ROOT, "src/db/DbActions.tsx"), "utf8");
  assert.match(dbActionsSrc, /rawPack\.lang\s*===\s*lang/);

  // App.tsx는 PoE 2 빌드 워크스페이스 진입 시 JA 공식 사전(poe2-ja)을 자동 로드해야 한다.
  const appSrc = fs.readFileSync(path.join(UI_ROOT, "src/App.tsx"), "utf8");
  assert.match(appSrc, /lang === "ja" && studioGame === "poe2"\)\s*void ensurePack\(studioGame, false, "ja"\)/);
});
