import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { formatItemNormalizationError } from "../src/api.ts";
import {
  interpolateMessage,
  loadUiCatalog,
  resolveKeyedMessage,
} from "../src/locales/catalog.ts";
import {
  PackRequestSequenceGuard,
  canLoadGamePackLocale,
  gamePackCacheKey,
  isValidGamePackForSlot,
  resolvePackLocale,
} from "../src/locales/gamePackCache.ts";
import {
  LOCALE_ORDER,
  LOCALE_SPECS,
  detectUnsupportedClipboardLocale,
  formatDetectedLocaleName,
  isLocaleCapabilityEnabled,
  listEnabledLocales,
  normalizeLocaleCode,
  parseCanonicalLocaleCode,
  resolveInitialUiLocale,
} from "../src/locales/registry.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const LOCALES_ROOT = path.resolve(__dirname, "../src/locales");

test("언어팩 레지스트리는 en/ko GA, ja Stage 1 Beta(db·ui·seo 활성 / clipboard·overlay 잠금), zh-tw/ru internal 정책을 지킨다", () => {
  assert.deepEqual(LOCALE_ORDER, ["en", "ko", "ja", "zh-tw", "ru"]);
  const enabledUi = listEnabledLocales("ui").map((s) => s.code);
  const enabledSeo = listEnabledLocales("seo").map((s) => s.code);
  const enabledDb = listEnabledLocales("db").map((s) => s.code);
  const enabledClipboard = listEnabledLocales("clipboard").map((s) => s.code);
  const enabledOverlay = listEnabledLocales("overlay").map((s) => s.code);

  assert.deepEqual(enabledUi, ["en", "ko", "ja"]);
  assert.deepEqual(enabledSeo, ["en", "ko", "ja"]);
  assert.deepEqual(enabledDb, ["en", "ko", "ja"]);
  assert.deepEqual(enabledClipboard, ["en", "ko"]);
  assert.deepEqual(enabledOverlay, ["en", "ko"]);

  assert.equal(LOCALE_SPECS.ja.maturity, "beta");
  assert.equal(isLocaleCapabilityEnabled("ja", "db"), true);
  assert.equal(isLocaleCapabilityEnabled("ja", "ui"), true);
  assert.equal(isLocaleCapabilityEnabled("ja", "seo"), true);
  assert.equal(isLocaleCapabilityEnabled("ja", "clipboard"), false);
  assert.equal(isLocaleCapabilityEnabled("ja", "overlay"), false);

  for (const code of ["zh-tw", "ru"]) {
    const spec = LOCALE_SPECS[code];
    assert.equal(spec.maturity, "internal");
    for (const cap of ["db", "clipboard", "ui", "seo", "overlay"]) {
      assert.equal(isLocaleCapabilityEnabled(code, cap), false);
    }
  }
  // 대만 공식 시장은 비공개 인증 또는 영문 리다이렉트이므로 글로벌 거래소 호스트를 null로 유지한다.
  assert.equal(LOCALE_SPECS["zh-tw"].tradeHost, null);
  assert.equal(LOCALE_SPECS.ja.tradeHost, "jp.pathofexile.com");
  assert.equal(LOCALE_SPECS.ru.tradeHost, "ru.pathofexile.com");
});

test("parseCanonicalLocaleCode와 normalizeLocaleCode는 엄격한 정규 코드와 브라우저 별칭을 구분하고 비문자열에 안전하다", () => {
  assert.equal(parseCanonicalLocaleCode("ko"), "ko");
  assert.equal(parseCanonicalLocaleCode("ZH-TW"), "zh-tw");
  assert.equal(parseCanonicalLocaleCode("ko-KR"), null);
  assert.equal(parseCanonicalLocaleCode("ko_anything"), null);
  assert.equal(parseCanonicalLocaleCode(123), null);

  assert.equal(normalizeLocaleCode("ko-KR"), "ko");
  assert.equal(normalizeLocaleCode("en_US"), "en");
  assert.equal(normalizeLocaleCode("ja-JP"), "ja");
  assert.equal(normalizeLocaleCode("jp"), "ja");
  assert.equal(normalizeLocaleCode("zh_TW"), "zh-tw");
  assert.equal(normalizeLocaleCode("zh-Hant-TW"), "zh-tw");
  assert.equal(normalizeLocaleCode("zh-HK"), "zh-tw");
  assert.equal(normalizeLocaleCode("ru_RU"), "ru");
  assert.equal(normalizeLocaleCode("zh-CN"), null);
  assert.equal(normalizeLocaleCode("de-DE"), null);
  assert.equal(normalizeLocaleCode(""), null);
  assert.equal(normalizeLocaleCode(123), null);
});

test("resolveInitialUiLocale은 URL·저장값은 정규 코드만 허용하고 비활성(internal) 언어를 절대 선택하지 않는다", () => {
  // 미공개 언어(zh-tw/ru)는 쿼리·저장값·브라우저 모두 en으로 안전 폴백한다.
  assert.deepEqual(resolveInitialUiLocale("?lang=zh-tw", "ru", ["ru-RU", "zh-TW"]), {
    lang: "en",
    persistFromQuery: false,
  });
  // Stage 1 Beta(ja.ui=true): ?lang=ja 쿼리와 ja-JP 브라우저는 ja를 선택한다.
  assert.deepEqual(resolveInitialUiLocale("?lang=ja", "en", ["en-US"]), {
    lang: "ja",
    persistFromQuery: true,
  });
  assert.deepEqual(resolveInitialUiLocale("", null, ["ja-JP", "ko-KR"]), {
    lang: "ja",
    persistFromQuery: false,
  });
  // 비활성 ru를 건너뛰고 활성 차순위 ko를 선택한다.
  assert.deepEqual(resolveInitialUiLocale("", null, ["ru-RU", "ko-KR"]), {
    lang: "ko",
    persistFromQuery: false,
  });
  // SSR 계약 일치: ?lang=ko-KR이나 ?lang=ko_anything은 URL에서 정규 코드로 취급·저장하지 않는다.
  assert.deepEqual(resolveInitialUiLocale("?lang=ko-KR", null, ["en-US"]), {
    lang: "en",
    persistFromQuery: false,
  });
  assert.deepEqual(resolveInitialUiLocale("?lang=ko_anything", null, ["en-US"]), {
    lang: "en",
    persistFromQuery: false,
  });
  // [en-US, ko-KR]은 최우선 활성 언어인 en을 유지한다.
  assert.deepEqual(resolveInitialUiLocale("", null, ["en-US", "ko-KR"]), {
    lang: "en",
    persistFromQuery: false,
  });
  // ?lang=ko 쿼리는 최우선으로 적용되고 저장 플래그를 켠다.
  assert.deepEqual(resolveInitialUiLocale("?lang=ko", "en", ["en-US"]), {
    lang: "ko",
    persistFromQuery: true,
  });
});

test("UI 카탈로그 지연 로딩과 resolveKeyedMessage는 로드 중 누락을 오집계하지 않고 로드 후 누락만 집계한다", async () => {
  const enCat = await loadUiCatalog("en");
  const koCat = await loadUiCatalog("ko");
  const jaCat = await loadUiCatalog("ja");
  const ruCat = await loadUiCatalog("ru");

  assert.deepEqual(Object.keys(koCat).sort(), Object.keys(enCat).sort());
  assert.deepEqual(Object.keys(jaCat).sort(), Object.keys(enCat).sort());
  assert.deepEqual(ruCat, {});

  assert.equal(interpolateMessage("Wait {sec}s ({code})", { sec: 5, code: "503" }), "Wait 5s (503)");

  const missing = [];
  // 카탈로그가 undefined(로딩 중)이면 영문 폴백을 반환하되 누락 집계는 하지 않는다.
  const whileLoading = resolveKeyedMessage("ko", undefined, "common.retry", "Retry", undefined, (loc, key) =>
    missing.push(`${loc}:${key}`),
  );
  assert.equal(whileLoading, "Retry");
  assert.deepEqual(missing, []);

  // 로드 완료 후 존재하는 키는 번역문을 반환한다.
  const hit = resolveKeyedMessage("ko", koCat, "common.retry", "Retry", undefined, (loc, key) =>
    missing.push(`${loc}:${key}`),
  );
  assert.equal(hit, "다시 시도");
  const ariaHit = resolveKeyedMessage(
    "ko",
    koCat,
    "lang.switcher.aria",
    "Language switcher",
    undefined,
    (loc, key) => missing.push(`${loc}:${key}`),
  );
  assert.equal(ariaHit, "언어 전환");
  assert.deepEqual(missing, []);

  // 로드 완료 후 없는 키는 영문 폴백과 함께 1회 누락으로 기록된다.
  const miss = resolveKeyedMessage("ko", koCat, "nonexistent.key", "Fallback {n}", { n: 3 }, (loc, key) =>
    missing.push(`${loc}:${key}`),
  );
  assert.equal(miss, "Fallback 3");
  assert.deepEqual(missing, ["ko:nonexistent.key"]);

  // en 로케일은 기본 기준 언어이므로 누락 집계를 하지 않는다.
  resolveKeyedMessage("en", enCat, "nonexistent.key", "Fallback", undefined, (loc, key) =>
    missing.push(`${loc}:${key}`),
  );
  assert.deepEqual(missing, ["ko:nonexistent.key"]);
});

test("게임 사전 팩 캐시는 game:locale 단위로 격리되고 단조 시퀀스로 느린 이전 응답을 차단한다", () => {
  assert.equal(gamePackCacheKey("poe2", "ko"), "poe2:ko");
  assert.notEqual(gamePackCacheKey("poe2", "ko"), gamePackCacheKey("poe2", "ja"));

  assert.equal(canLoadGamePackLocale("ko"), true);
  assert.equal(canLoadGamePackLocale("en"), false);
  assert.equal(canLoadGamePackLocale("ja"), true);
  assert.equal(canLoadGamePackLocale("zh-tw"), false);
  assert.equal(canLoadGamePackLocale("ru"), false);

  // 영어 UI에서도 alwaysLoadPack 호환을 위해 기본 팩 언어는 ko로 해석한다.
  assert.equal(resolvePackLocale("en"), "ko");
  assert.equal(resolvePackLocale("ko"), "ko");
  assert.equal(resolvePackLocale("en", "ja"), "ja");

  // 다른 게임, 다른 언어, 비정규 접두어 문자열, 비문자열 응답은 모두 슬롯 적재를 거부한다.
  assert.equal(
    isValidGamePackForSlot({ game: "poe2", lang: "ko", updatedAt: 1, sources: [] }, "poe2", "ko"),
    true,
  );
  assert.equal(
    isValidGamePackForSlot({ game: "poe2", lang: "ja", updatedAt: 1, sources: [] }, "poe2", "ko"),
    false,
  );
  assert.equal(
    isValidGamePackForSlot({ game: "poe2", lang: "ko-not-an-id", updatedAt: 1, sources: [] }, "poe2", "ko"),
    false,
  );
  assert.equal(
    isValidGamePackForSlot({ game: "poe2", lang: 123, updatedAt: 1, sources: [] }, "poe2", "ko"),
    false,
  );
  assert.equal(
    isValidGamePackForSlot({ game: "poe1", lang: "ko", updatedAt: 1, sources: [] }, "poe2", "ko"),
    false,
  );

  // 같은 키의 새 요청이 시작되면 이전 시퀀스는 무효화되고 다른 키는 영향받지 않는다.
  const guard = new PackRequestSequenceGuard();
  const s1 = guard.begin("poe2:ko");
  const sOther = guard.begin("poe1:ko");
  const s2 = guard.begin("poe2:ko");
  assert.equal(guard.isLatest("poe2:ko", s1), false);
  assert.equal(guard.isLatest("poe2:ko", s2), true);
  assert.equal(guard.isLatest("poe1:ko", sOther), true);
});

test("formatItemNormalizationError는 unsupported_language 차단을 감지 언어별로 한/영 정확히 안내한다", () => {
  assert.equal(formatDetectedLocaleName("ja", true), "일본어");
  assert.equal(formatDetectedLocaleName("zh-tw", true), "중국어 번체");
  assert.equal(formatDetectedLocaleName("ru", false), "Russian");
  assert.equal(formatDetectedLocaleName("unknown", true), null);

  const jaKo = formatItemNormalizationError(
    { blockCategory: "unsupported_language", detectedLang: "ja", unresolvedLines: ["アイテムクラス: 兜"] },
    true,
    "compare",
  );
  assert.match(jaKo.message, /일본어/);
  assert.match(jaKo.message, /비교를 중단했습니다/);
  assert.doesNotMatch(jaKo.message, /Ctrl\+Alt\+C/);

  const twEn = formatItemNormalizationError(
    { blockCategory: "unsupported_language", detectedLang: "zh-tw", unresolvedLines: ["物品種類: 頭盔"] },
    false,
    "equip",
  );
  assert.match(twEn.message, /Traditional Chinese/);
  assert.match(twEn.message, /equipping was stopped/);
  assert.doesNotMatch(twEn.message, /[가-힣]/);

  const unknownKo = formatItemNormalizationError(
    { blockCategory: "unsupported_language", detectedLang: "unknown", unresolvedLines: [] },
    true,
    "equip",
  );
  assert.match(unknownKo.message, /지원하지 않는 언어/);
  assert.match(unknownKo.message, /한국어·영어/);
});

test("detectUnsupportedClipboardLocale은 미지원 외국어 헤더·문자 체계를 정확히 식별하고 한/영 부분 복사는 null을 유지한다", () => {
  assert.equal(detectUnsupportedClipboardLocale("アイテムクラス: 指輪\nレアリティ: レア"), "ja");
  assert.equal(detectUnsupportedClipboardLocale("物品種類：戒指\n稀有度：稀有"), "zh-tw");
  assert.equal(detectUnsupportedClipboardLocale("Класс предмета: Кольца\nРедкость: Редкий"), "ru");
  // 혼합 헤더(영문 헤더 + 번체 헤더 + 한글 메모)도 명시적 외국어 헤더를 우선 식별한다.
  assert.equal(
    detectUnsupportedClipboardLocale("Item Class: Rings\n稀有度：稀有\n金戒指\n--------\n附註：한글"),
    "zh-tw",
  );
  // 라틴 문자권 미등록 공식 클라이언트(FR/DE/ES/PT)는 unknown으로 식별한다.
  assert.equal(detectUnsupportedClipboardLocale("Classe d'objet : Anneaux\nRareté : Rare"), "unknown");
  assert.equal(detectUnsupportedClipboardLocale("Gegenstandsklasse: Ringe\nSeltenheit: Selten"), "unknown");
  assert.equal(detectUnsupportedClipboardLocale("Clase de objeto: Anillos\nRareza: Raro"), "unknown");
  assert.equal(detectUnsupportedClipboardLocale("Classe do Item: Anéis\nRaridade: Raro"), "unknown");
  // 한자 전용·태국어 헤더 없는 조각은 unknown으로 식별한다.
  assert.equal(detectUnsupportedClipboardLocale("物品等級: 83\n已汙染"), "unknown");
  assert.equal(detectUnsupportedClipboardLocale("ระดับไอเทม: 83"), "unknown");
  // 한국어·영어 부분 복사(헤더 누락)는 미지원 언어가 아니므로 null을 반환한다.
  assert.equal(detectUnsupportedClipboardLocale("생명력 최대치 +70"), null);
  assert.equal(detectUnsupportedClipboardLocale("+70 to maximum Life\nMjölner"), null);
});

function walkCodeFiles(rootDir) {
  const out = [];
  for (const entry of fs.readdirSync(rootDir, { withFileTypes: true })) {
    const full = path.join(rootDir, entry.name);
    if (entry.isDirectory()) {
      out.push(...walkCodeFiles(full));
    } else if (/\.(ts|tsx|mjs|js)$/.test(entry.name)) {
      out.push(full);
    }
  }
  return out;
}

function findCrossLocaleImports(fileDir, ownerDir, source, localeDirs, localesRoot) {
  const importRe =
    /(?:import|export)\s+(?:[^'"]*from\s+)?['"]([^'"]+)['"]|import\(\s*['"]([^'"]+)['"]\s*\)/g;
  const violations = [];
  for (const match of source.matchAll(importRe)) {
    const spec = match[1] ?? match[2] ?? "";
    if (!spec.startsWith(".")) continue;
    const resolved = path.resolve(fileDir, spec);
    for (const other of localeDirs) {
      if (other === ownerDir) continue;
      const otherDir = path.join(localesRoot, other);
      if (resolved === otherDir || resolved.startsWith(otherDir + path.sep)) {
        violations.push(spec);
      }
    }
  }
  return violations;
}

test("언어팩 격리 규칙: src/locales/<langA> 하위 파일은 재귀적으로 다른 언어팩 디렉터리·파일을 직접 import하지 않는다", () => {
  const entries = fs.readdirSync(LOCALES_ROOT, { withFileTypes: true });
  const localeDirs = entries.filter((e) => e.isDirectory()).map((e) => e.name);
  assert.ok(localeDirs.includes("en") && localeDirs.includes("ko"));

  for (const dir of localeDirs) {
    const dirPath = path.join(LOCALES_ROOT, dir);
    for (const filePath of walkCodeFiles(dirPath)) {
      const src = fs.readFileSync(filePath, "utf8");
      const violations = findCrossLocaleImports(
        path.dirname(filePath),
        dir,
        src,
        localeDirs,
        LOCALES_ROOT,
      );
      assert.deepEqual(
        violations,
        [],
        `${path.relative(LOCALES_ROOT, filePath)} must not import another locale pack`,
      );
    }
  }

  // 경계 탐지기 자체 검증: 폴더 직접 import("../ko"), 하위 파일 import, 중첩 경로 우회를 모두 적발하고 공용/내부 import는 허용한다.
  const nestedEnDir = path.join(LOCALES_ROOT, "en", "nested");
  const sample = `
    import "../registry.ts";
    import "./localHelper.ts";
    import "../../ko";
    import "../../ko/common.ts";
    const dyn = () => import("../../ja/index.ts");
  `;
  const detected = findCrossLocaleImports(
    nestedEnDir,
    "en",
    sample,
    ["en", "ko", "ja"],
    LOCALES_ROOT,
  );
  assert.deepEqual(detected, ["../../ko", "../../ko/common.ts", "../../ja/index.ts"]);
});
