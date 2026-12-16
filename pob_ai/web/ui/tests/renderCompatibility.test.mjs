import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server, PoeKeywordProvider, GuideRichText;
before(async () => {
  // TabDetailSurface가 모듈을 읽을 때 화면 폭을 조회한다.
  globalThis.window = { matchMedia: () => ({ matches: false }) };
  server = await createServer({
    root: fileURLToPath(new URL("../", import.meta.url)),
    configFile: false,
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  ({ PoeKeywordProvider } = await server.ssrLoadModule("/src/components/PoeKeywords.tsx"));
  ({ GuideRichText } = await server.ssrLoadModule("/src/guides/GuideRichText.tsx"));
});
after(() => {
  delete globalThis.window;
  return server?.close();
});

test("키워드 사전 로드 전에도 자동 번역 대상 텍스트가 모두 인라인 요소 안에 있다", async () => {
  const { PoeKeywordText } = await server.ssrLoadModule("/src/components/PoeKeywords.tsx");
  const render = (text, parseBrackets = false) => renderToStaticMarkup(
    h(PoeKeywordProvider, null, h(PoeKeywordText, { game: "poe2", useKo: true, text, parseBrackets })),
  );
  assert.equal(render("감전된 적"), "<span>감전된 적</span>");
  assert.equal(
    render("적에게 [Shock|감전] 적용", true),
    '<span>적에게 </span><span class="poe-kw-em">감전</span><span> 적용</span>',
  );
});

function renderGuide(text, inline = false) {
  return renderToStaticMarkup(h(PoeKeywordProvider, null, h(GuideRichText, { game: "poe2", text, inline })));
}

test("공략 표의 이스케이프한 세로줄과 연속 빈 셀을 보존한다", () => {
  const html = renderGuide([
    "| A\\|B | C | D | E |",
    "| --- | --- | --- | --- |",
    "| 왼쪽\\|오른쪽 ||| _끝_ |",
    "||a\\|\\|b|c||",
  ].join("\n"));
  assert.ok(html.includes('<th scope="col">A|B</th>'));
  assert.ok(html.includes("<tr><td>왼쪽|오른쪽</td><td></td><td></td><td><em>끝</em></td></tr>"));
  assert.ok(html.includes("<tr><td></td><td>a||b</td><td>c</td><td></td></tr>"));
});

test("공략 강조는 단어 안 밑줄을 건너뛰고 인접한 강조와 유니코드 경계를 구별한다", () => {
  const text = "foo_bar_baz 한_글_ 𐐀_abc_ _xyz_한 **bold**_em_ ⚡_힘_ 🐉_용_ a_*nested*_ `_code_`";
  assert.equal(
    renderGuide(text, true),
    '<span class="guide-rich-text">foo_bar_baz 한_글_ 𐐀_abc_ _xyz_한 <strong>bold</strong><em>em</em> ⚡<em>힘</em> 🐉<em>용</em> a_<em>nested</em>_ <code>_code_</code></span>',
  );
});

test("네이티브 모달 API가 없는 환경에서도 프리셋 창이 제목과 함께 열린다", async () => {
  const { default: PresetManagerModal } = await server.ssrLoadModule("/src/components/PresetManagerModal.tsx");
  const html = renderToStaticMarkup(h(PresetManagerModal, { presets: { loadouts: [] }, scope: "loadout" }));
  assert.match(html, /<dialog [^>]*open=""/);
  assert.match(html, /<dialog [^>]*aria-modal="true"/);
  assert.match(html, /<dialog [^>]*aria-labelledby="preset-manager-heading"/);
  assert.match(html, /<h2 id="preset-manager-heading"[^>]*>프리셋 관리<\/h2>/);
});
