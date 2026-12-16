import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

// Use the real overlay entry and its Vite asset imports without opening an HTTP listener.
let server, renderCard, PoeRuneTooltip, translateRuneLimit, PoeKeywordProvider, hadWindow, prevWindow;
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
  const { ItemDecisionCard } = await server.ssrLoadModule("/src/overlay/ItemDecisionCard.tsx");
  const { parseItemClipboard } = await server.ssrLoadModule("/src/overlay/itemClipboardParser.ts");
  const { evaluateItemDecision } = await server.ssrLoadModule("/src/overlay/itemDecisionRules.ts");
  const tooltipMod = await server.ssrLoadModule("/src/components/PoeTooltip.tsx");
  const kwMod = await server.ssrLoadModule("/src/components/PoeKeywords.tsx");
  PoeRuneTooltip = tooltipMod.PoeRuneTooltip;
  translateRuneLimit = tooltipMod.translateRuneLimit;
  PoeKeywordProvider = kwMod.PoeKeywordProvider;
  renderCard = (game, clipboard) => {
    const parsed = parseItemClipboard(clipboard);
    return renderToStaticMarkup(h(ItemDecisionCard, {
      game, lang: parsed.lang, parsed, decision: evaluateItemDecision(parsed),
    }));
  };
});
after(async () => {
  await server?.close();
  if (!hadWindow) {
    delete globalThis.window;
  } else {
    globalThis.window = prevWindow;
  }
});

function checkHeader(html, game, variant) {
  for (const part of ["left", "middle", "right"]) {
    const asset = `/tooltip-headers/${game}/${variant}-${part}.webp`;
    assert.ok(html.includes(asset), `Missing ${asset}`);
  }
}

test("the price card renders the runic frame, both title lines and rarity separator", () => {
  const card = renderCard("poe2", [
    "아이템 종류: 양손 철퇴", "아이템 희귀도: 고유", "흐림노르의 찬가", "룬숙련 참나무 대망치",
    "--------", "아이템 레벨: 81", "--------", "힘 +20",
  ].join("\n"));
  checkHeader(card, "poe2", "runic-unique-double");
  assert.match(card, /poe2\/sep-unique\.webp/);
  assert.match(card, /흐림노르의 찬가/);
  assert.match(card, /룬숙련 참나무 대망치/);
});

test("the price card distinguishes currency and gem textures without a duplicate subtitle", () => {
  checkHeader(renderCard("poe2", "Item Class: Skill Gems\nRarity: Gem\nSpark"), "poe2", "gem-single");
  checkHeader(renderCard("poe2", "아이템 종류: 중첩 가능 화폐\n아이템 희귀도: 화폐\n룬 아버지의 합금"), "poe2", "currency-single");
  checkHeader(renderCard("poe1", "Item Class: Rings\nRarity: Rare\nRuby Ring"), "poe1", "rare-single");
});

test("PoeRuneTooltip은 숫자 limit(1)과 문자열 limit('Limited to: 1') 모두 크래시 없이 한·영·일로 표시한다", () => {
  assert.equal(translateRuneLimit(1, true), "장착 제한: 1개");
  assert.equal(translateRuneLimit(1, false), "Limited to: 1");
  assert.equal(translateRuneLimit(1, false, true), "装備上限: 1");
  assert.equal(translateRuneLimit("Limited to: 1", true), "장착 제한: 1개");
  assert.equal(translateRuneLimit("Limited to: 1", false), "Limited to: 1");
  assert.equal(translateRuneLimit("1", true), "장착 제한: 1개");
  assert.equal(translateRuneLimit("1", false), "Limited to: 1");
  assert.equal(translateRuneLimit(null, true), null);
  assert.equal(translateRuneLimit(undefined, true), null);

  for (const limit of [1, "Limited to: 1"]) {
    const html = renderToStaticMarkup(
      h(
        PoeKeywordProvider,
        null,
        h(PoeRuneTooltip, {
          game: "poe2",
          name: "Amanamu's Gaze",
          meta: {
            name: "Amanamu's Gaze",
            type: "Soul Core",
            lines: ["+20 to Spirit"],
            levelReq: 65,
            limit,
          },
        }),
      ),
    );
    assert.match(html, /poe-rune-tt-limit/);
    assert.match(html, /장착 제한: 1개/);
  }
});
