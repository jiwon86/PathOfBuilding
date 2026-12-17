import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

// 유니크 목록 행(engine items.uniques)은 unsupportedLines를 줄 수(숫자)로 보낸다(commands/items.lua).
// 그런 행이 아이템 툴팁에 들어와도 렌더링이 깨지지 않고, 줄 목록(배열)일 때만 미지원 줄로 표시하는지 확인한다.
let server, PoeItemTooltip, PoeKeywordProvider, hadWindow, prevWindow;
before(async () => {
  hadWindow = "window" in globalThis;
  prevWindow = globalThis.window;
  if (!hadWindow) {
    globalThis.window = {
      matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
      localStorage: { getItem: () => null, setItem() {} },
    };
  }
  server = await createServer({
    root: fileURLToPath(new URL("../", import.meta.url)),
    configFile: false,
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  ({ PoeItemTooltip } = await server.ssrLoadModule("/src/components/PoeTooltip.tsx"));
  ({ PoeKeywordProvider } = await server.ssrLoadModule("/src/components/PoeKeywords.tsx"));
});
after(async () => {
  await server?.close();
  if (!hadWindow) {
    delete globalThis.window;
  } else {
    globalThis.window = prevWindow;
  }
});

const line = "Your Hits can't be Evaded";
const renderItem = (unsupportedLines) =>
  renderToStaticMarkup(
    h(
      PoeKeywordProvider,
      null,
      h(PoeItemTooltip, {
        game: "poe1",
        item: {
          name: "Test Unique",
          baseName: "Leather Belt",
          rarity: "UNIQUE",
          explicits: [line, "+40 to maximum Life"],
          unsupportedLines,
        },
      }),
    ),
  );

test("숫자 unsupportedLines(유니크 목록 행의 줄 수)는 툴팁을 깨뜨리지 않고 미지원 표시도 하지 않는다", () => {
  const html = renderItem(1);
  // 작은따옴표는 마크업에서 이스케이프되므로 줄의 단어로 확인한다.
  assert.match(html, /Evaded/);
  assert.doesNotMatch(html, /mod-unsupported/);
});

test("배열 unsupportedLines는 해당 줄을 미지원으로 표시한다", () => {
  const html = renderItem([line]);
  assert.match(html, /mod-unsupported[^>]*>[^]*?Evaded/);
});
