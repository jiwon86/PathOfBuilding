// UI 카탈로그를 받지 못했을 때 영구히 영문에 묶이지 않고 정해진 간격으로 다시 받는지 확인한다.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { catalogRetryDelayMs } from "../src/locales/catalog.ts";

const UI_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const i18nTsx = readFileSync(path.join(UI_ROOT, "src/i18n.tsx"), "utf8");

test("catalogRetryDelayMs는 실패할수록 길게 기다리다 세 번째 뒤에는 멈춘다", () => {
  assert.equal(catalogRetryDelayMs(1), 1_500);
  assert.equal(catalogRetryDelayMs(2), 5_000);
  assert.equal(catalogRetryDelayMs(3), 15_000);
  assert.equal(catalogRetryDelayMs(4), null);
  assert.equal(catalogRetryDelayMs(0), null);
  assert.equal(catalogRetryDelayMs(1.5), null);
});

test("I18nProvider는 실패한 카탈로그를 백오프 뒤와 언어를 다시 고를 때 다시 받는다", () => {
  assert.match(
    i18nTsx,
    /if \(status === "failed"\) \{[\s\S]*?catalogRetryDelayMs\([\s\S]*?window\.setTimeout\(\(\) => \{\s*setCatalogStatus\(\(prev\) => withoutFailedStatus\(prev, lang\)\);/,
    "실패 상태는 백오프 타이머가 지워 다시 받게 해야 합니다.",
  );
  assert.match(
    i18nTsx,
    /const setLang = useCallback\(\(next: Lang\) => \{[\s\S]*?catalogFailuresRef\.current\.delete\(safeNext\);\s*setCatalogStatus\(\(prev\) => withoutFailedStatus\(prev, safeNext\)\);/,
    "사용자가 언어를 다시 고르면 실패 상태를 지워 곧바로 다시 받아야 합니다.",
  );
  assert.doesNotMatch(
    i18nTsx,
    /if \(catalogStatus\[lang\]\) return;/,
    "실패 상태에서 영구히 멈추던 조기 반환이 남아 있으면 안 됩니다.",
  );
});
