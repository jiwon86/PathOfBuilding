import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server, RecommendCompareView, ChangeBadge, SnapshotCounts, DiffFields, splitInlineNumericDiff;
const previousWindow = globalThis.window;

before(async () => {
  globalThis.window ??= { matchMedia: () => ({ matches: false }) };
  server = await createServer({
    root: fileURLToPath(new URL("../", import.meta.url)),
    configFile: false,
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  ({ RecommendCompareView } = await server.ssrLoadModule("/src/components/RecommendCompareView.tsx"));
  ({ ChangeBadge, SnapshotCounts, DiffFields } = await server.ssrLoadModule("/src/db/DbChanges.tsx"));
  ({ splitInlineNumericDiff } = await server.ssrLoadModule("/src/db/patchTooltipDiff.ts"));
});

after(async () => {
  await server?.close();
  if (previousWindow === undefined) delete globalThis.window;
});

function renderComparison(direction, cost) {
  const original = { code: "original", stats: { Life: 1500 }, warnings: [] };
  const variant = {
    ...original, id: "balanced", scope: "surgical", improved: false, delta: {}, changes: {}, ...cost,
  };
  const job = {
    jobId: "one", status: "finished", progress: [],
    result: { mode: "single", direction, original, variants: [variant] },
  };
  return renderToStaticMarkup(h(RecommendCompareView, { game: "poe2", job }));
}

test("새 추천 방향은 잘못된 균형형 이름 대신 응답의 방향을 표시한다", () => {
  const html = renderComparison("recovery", { spent_divines: 0 });
  assert.match(html, /<th scope="col">recovery<\/th>/);
  assert.match(html, /<span>recovery<\/span>/);
  assert.match(html, /0\.0 Div/);
});

test("추천 비용이 누락되거나 null이면 미지정으로 표시하고 실제 금액은 유지한다", () => {
  for (const cost of [{}, { spent_divines: null }]) {
    const html = renderComparison("damage", cost);
    assert.match(html, /화력 특화/);
    assert.match(html, /<td>미지정<\/td>/);
  }
  assert.match(renderComparison("damage", { spent_divines: 1.25 }), /1\.3 Div/);
});

test("DB 변경 배지는 새 방향 코드를 보존하고 누락된 방향도 표시한다", () => {
  const badge = (direction) => renderToStaticMarkup(h(ChangeBadge, { direction }));
  assert.match(badge("buff"), />상향<\/span>/);
  assert.match(badge("reworked"), />reworked<\/span>/);
  assert.match(badge(undefined), />—<\/span>/);
});

test("DB 변경 집계가 비어 있어도 기준 수량이나 0으로 대체하지 않는다", () => {
  const snapshot = { counts: { items: 17, gems: 23, passives: 29, socketables: 31 } };
  const counts = (summary) => renderToStaticMarkup(h(SnapshotCounts, { snapshot, summary }));
  assert.match(counts(null), /장비 17 · 젬 23 · 패시브 29 · 룬·주얼 31/);
  assert.match(counts({ byCategory: { items: 0, gems: 2 } }), /변경 —건 · 장비 0 · 젬 2 · 패시브 — · 룬·주얼 —/);
  assert.match(counts({ total: 4 }), /변경 4건 · 장비 — · 젬 —/);
});

test("DB 설명에서 추가된 문장만 표시하고 소수점과 문장 부호를 보존한다", () => {
  const changes = [{
    field: "stats", kind: "modified", direction: "buff",
    before: "시작.\r\n끝",
    after: "시작.  1.5초 동안 지속!\t재사용 가능?\r\n끝",
  }];
  const html = renderToStaticMarkup(h(DiffFields, { changes }));
  assert.match(html, /1\.5초 동안 지속! 재사용 가능\?/);
  assert.doesNotMatch(html, /시작|끝/);
});

test("DB 수치 비교에서 부호·백분율·범위와 값 사이의 구분 문자를 보존한다", () => {
  assert.deepEqual(
    splitInlineNumericDiff("+1,234.5%−10 to 20 / -4%", "-2,345.5%−15 to 25 / +8%"),
    [
      { type: "num", before: "+1,234.5%", after: "-2,345.5%" },
      { type: "text", text: "−" },
      { type: "num", before: "10 to 20", after: "15 to 25" },
      { type: "text", text: " / " },
      { type: "num", before: "-4%", after: "+8%" },
    ],
  );
  assert.deepEqual(splitInlineNumericDiff("5%+2", "6%-3"), [
    { type: "num", before: "5%", after: "6%" },
    { type: "num", before: "+2", after: "-3" },
  ]);
  assert.deepEqual(splitInlineNumericDiff("2+3", "2+4"), [
    { type: "text", text: "2+" },
    { type: "num", before: "3", after: "4" },
  ]);
  assert.equal(splitInlineNumericDiff("버전 1.2.34", "버전 1.2.56"), null);
});
