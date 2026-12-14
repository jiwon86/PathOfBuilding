import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

// Use the real overlay entry and its Vite asset imports without opening an HTTP listener.
let server, renderCard;
before(async () => {
  server = await createServer({
    root: fileURLToPath(new URL("../", import.meta.url)),
    configFile: false,
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  const { ItemDecisionCard } = await server.ssrLoadModule("/src/overlay/ItemDecisionCard.tsx");
  const { parseItemClipboard } = await server.ssrLoadModule("/src/overlay/itemClipboardParser.ts");
  const { evaluateItemDecision } = await server.ssrLoadModule("/src/overlay/itemDecisionRules.ts");
  renderCard = (game, clipboard) => {
    const parsed = parseItemClipboard(clipboard);
    return renderToStaticMarkup(h(ItemDecisionCard, {
      game, lang: parsed.lang, parsed, decision: evaluateItemDecision(parsed),
    }));
  };
});
after(() => server?.close());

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
