// 한 화면 영역의 렌더·청크 실패가 최상위 AppErrorBoundary로 번지지 않게 격리했는지 소스 기준으로 확인한다.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  CLIENT_ERROR_METHODS,
  classifyClientErrorReason,
  extractSafeComponentName,
  extractSafeNotAFunctionMethod,
  sanitizeClientBuildId,
  sanitizeTelemetryPagePath,
} from "../src/clientErrorTelemetry.ts";

const UI_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel) => readFileSync(path.join(UI_ROOT, rel), "utf8");

const appTsx = read("src/App.tsx");
const readerTsx = read("src/guides/GuideReaderPage.tsx");
const tooltipTsx = read("src/components/GrantedSkillTooltipContext.tsx");
const heroTsx = read("src/components/HeroIndex.tsx");
const sinTsx = read("src/components/SinAdvisorWidget.tsx");

// Codex(Track 3) 서버 텔레메트리 화이트리스트와 맞춘 고정 섹션 이름(name={activeTab}은 탭 이름 넷).
const APP_SECTIONS = [
  "admin",
  "overlay-pair",
  "db",
  "craft",
  "war",
  "guides",
  "download",
  "tree",
  "sin-advisor",
  "guide-editor",
  "import-modal",
  "preset-modal",
  "feedback-modal",
];

function sectionNames(source) {
  return [...source.matchAll(/<SectionErrorBoundary name="([^"]+)"/g)].map((m) => m[1]);
}

test("App.tsx는 지연 로드하는 하위 앱·탭·모달마다 고정 이름의 섹션 경계를 둔다", () => {
  assert.deepEqual(sectionNames(appTsx).sort(), [...APP_SECTIONS].sort());
  assert.match(
    appTsx,
    /<SectionErrorBoundary[\s\S]*?name=\{activeTab\}[\s\S]*?resetKey=\{`\$\{state\.sessionId\}:\$\{activeTab\}`\}/,
  );
  // 섹션 경계 밖에 남은 Suspense가 없어야 한다: 모든 Suspense 바로 앞 줄이 경계를 연다.
  const lines = appTsx.split("\n");
  lines.forEach((line, i) => {
    if (!/<Suspense\b/.test(line)) return;
    const opener = /<SectionErrorBoundary\b/.test(line) ? line : lines[i - 1];
    assert.match(opener, /<SectionErrorBoundary\b/, `App.tsx:${i + 1}의 Suspense가 섹션 경계 밖에 있습니다.`);
  });
});

test("프리로드는 실패해도 거부를 남기지 않고 다음 진입 의도에서 다시 받는다", () => {
  for (const [file, source] of [
    ["App.tsx", appTsx],
    ["GuideReaderPage.tsx", readerTsx],
  ]) {
    assert.doesNotMatch(source, /void load\w+\(\)/, `${file}에 거부를 처리하지 않는 프리로드가 남아 있습니다.`);
  }
  assert.match(appTsx, /const workspaceTreePreload = createChunkPreloader\(loadTreeCompareStudio\);/);
  assert.match(appTsx, /workspaceSecondaryWarmup\.started\(\)/);
  assert.doesNotMatch(appTsx, /workspaceTreePreloaded|workspaceTabsWarmed/);
});

test("가이드 탭은 섹션 경계로 격리하고 예전 형식 스냅샷의 빠진 목록을 0으로 센다", () => {
  assert.match(readerTsx, /<SectionErrorBoundary name="guide-reader-tab" resetKey=\{activeTab\}>/);
  assert.match(readerTsx, /activeSnapshot\?\.warnings\?\.length \?\? 0/);
  assert.match(readerTsx, /activeSnapshot\?\.configSummary\?\.length \?\? 0/);
  assert.match(readerTsx, /activeSnapshot\?\.tree\?\.allocatedIds\?\.length \?\? 0/);
  assert.match(readerTsx, /activeSnapshot\?\.tree\?\.points\?\.normalBudget \?\? 122/);
});

test("부여 스킬 툴팁은 실패해도 페이지를 새로고침하지 않고 카드 안에서 알린다", () => {
  assert.doesNotMatch(tooltipTsx, /React\.lazy\(/);
  assert.match(
    tooltipTsx,
    /const LazyPoeGemTooltip = lazyWithRecovery\([\s\S]*?\{ reloadOnFail: false \},\s*\);/,
  );
  assert.match(
    tooltipTsx,
    /<SectionErrorBoundary name="granted-skill-tooltip" resetKey=\{skillId\} fallback=\{unavailable\}>/,
  );
  assert.match(tooltipTsx, /const content = gemData\?\.tooltip \?/);
});

test("홈의 장식 캔버스는 청크 실패 때 페이지를 새로고침하지 않고 성운 배경으로 남는다", () => {
  assert.match(
    heroTsx,
    /const PoeAstrolabeCanvas = lazyWithRecovery\([\s\S]*?\{ reloadOnFail: false, retries: 1 \},\s*\);/,
  );
  assert.match(heroTsx, /<AstrolabeErrorBoundary>\s*<Suspense fallback=\{<AstrolabeNebulaBackdrop \/>\}>/);
});

test("동행 스프라이트를 받지 못하면 실패를 붙잡아 두지 않고 다시 받을 수 있다", () => {
  assert.match(sinTsx, /\(err: unknown\) => \{[\s\S]*?companionSpritePromise = null;\s*throw err;/);
  assert.doesNotMatch(sinTsx, /void loadCompanionSprites\(\)\.then\(\(loaded\) => \{/);
  assert.match(sinTsx, /companionSprites\?\.\[displayedMood\] \?\? sinPortraitSmUrl/);
});

test("클라이언트 오류 텔레메트리 분류기는 원문·스택을 노출하지 않고 허용 열거형만 반환한다", () => {
  assert.equal(
    classifyClientErrorReason(new TypeError("Cannot read properties of undefined (reading 'implicits')")),
    "read_of_nullish",
  );
  assert.equal(
    classifyClientErrorReason(new TypeError("dialog.showModal is not a function")),
    "dialog_api",
  );
  assert.equal(
    classifyClientErrorReason(new TypeError("foo.bar is not a function")),
    "not_a_function",
  );
  assert.equal(
    classifyClientErrorReason(new TypeError("slots is not iterable")),
    "not_iterable",
  );
  assert.equal(
    classifyClientErrorReason(new Error("Rendered more hooks than during the previous render.")),
    "invalid_hook",
  );
  const notFound = new Error("Failed to execute 'removeChild' on 'Node'");
  notFound.name = "NotFoundError";
  assert.equal(classifyClientErrorReason(notFound), "dom_mutation");
  assert.equal(
    classifyClientErrorReason(new TypeError("Failed to fetch dynamically imported module"), false),
    "chunk_load",
  );
  assert.equal(classifyClientErrorReason(new Error("secret user build name")), "other");

  const stack = [
    "    at UnknownPrivateWidget (https://pobagent.com/assets/index.js:1:2)",
    "    at PoeItemTooltip (https://pobagent.com/assets/items.js:10:20)",
    "    at ItemsTab (https://pobagent.com/assets/items.js:30:40)",
    "    at App (https://pobagent.com/assets/index.js:50:60)",
  ].join("\n");
  assert.equal(extractSafeComponentName(stack), "PoeItemTooltip");
  assert.equal(extractSafeComponentName("    at SecretName (x.js:1:1)"), "Other");
  assert.equal(extractSafeComponentName(undefined), "Other");
  assert.equal(sanitizeTelemetryPagePath("/b/abc123?secret=1"), "/b/:id");

  // not_a_function 허용 메서드 추출 및 원문·미허용 식별자 차단 검증
  assert.equal(
    extractSafeNotAFunctionMethod(new TypeError("(item?.unsupportedLines ?? []).map is not a function"), "not_a_function"),
    "map",
  );
  assert.equal(
    extractSafeNotAFunctionMethod(
      new TypeError("undefined is not a function (near '...e.toLowerCase...')"),
      "not_a_function",
    ),
    "toLowerCase",
  );
  assert.equal(
    extractSafeNotAFunctionMethod(new TypeError("e.secretPrivateFn is not a function"), "not_a_function"),
    undefined,
  );
  assert.equal(
    extractSafeNotAFunctionMethod(new TypeError("dialog.showModal is not a function"), "dialog_api"),
    undefined,
  );
  assert.equal(
    extractSafeNotAFunctionMethod(new TypeError("dialog.showModal is not a function"), "not_a_function"),
    undefined,
  );
  assert.equal(
    extractSafeNotAFunctionMethod(new TypeError("e.map is not a function"), "read_of_nullish"),
    undefined,
  );
  assert.equal(sanitizeClientBuildId("a1b2c3d4"), "a1b2c3d4");
  assert.equal(sanitizeClientBuildId("DEV"), "dev");
  assert.equal(sanitizeClientBuildId("bad-build"), undefined);
  assert.equal(sanitizeClientBuildId("12345"), undefined);

  // 백엔드 admin_error_logs.py의 _UI_ERROR_METHODS와 프론트 CLIENT_ERROR_METHODS 완전 일치 불변량
  const adminPy = readFileSync(path.join(UI_ROOT, "..", "admin_error_logs.py"), "utf8");
  const methodsBlock = adminPy.match(/_UI_ERROR_METHODS\s*=\s*frozenset\(\s*\{([\s\S]*?)\}\s*\)/);
  assert.ok(methodsBlock, "_UI_ERROR_METHODS 블록이 존재해야 한다");
  const backendMethods = [...methodsBlock[1].matchAll(/"([A-Za-z0-9_]+)"/g)].map((m) => m[1]).sort();
  assert.deepEqual([...CLIENT_ERROR_METHODS].sort(), backendMethods);
});
