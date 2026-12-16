import assert from "node:assert/strict";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

test("관리자 에러 로그는 응답 전 0건으로 단정하지 않고 API와 화면 오류를 함께 안내한다", async () => {
  const server = await createServer({
    root: fileURLToPath(new URL("../", import.meta.url)),
    configFile: false,
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  try {
    const { AdminErrorsPanel } = await server.ssrLoadModule("/src/components/AdminErrorsPanel.tsx");
    const html = renderToStaticMarkup(createElement(AdminErrorsPanel, { refreshSeq: 0 }));
    assert.match(html, /API 요청 · 화면 오류/);
    assert.match(html, /화면 로딩 · 렌더링/);
    assert.doesNotMatch(html, /시간대별 추이 \(0h\)|해당하는 에러·이상 로그가 없습니다/);
  } finally {
    await server.close();
  }
});
