import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

// Use the real overlay entry and its Vite asset imports without opening an HTTP listener.
let server, renderCard, PoeItemTooltip, PoeRuneTooltip, classifyItemMod, translateRuneLimit, PoeKeywordProvider, hadWindow, prevWindow;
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
  PoeItemTooltip = tooltipMod.PoeItemTooltip;
  PoeRuneTooltip = tooltipMod.PoeRuneTooltip;
  classifyItemMod = tooltipMod.classifyItemMod;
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

test("PoeItemTooltip은 훼손(심연/균열/미공개) 옵션을 인게임 전용 테두리 클래스·헤더 심연 마크로 렌더링하고 원시 태그를 숨긴다", () => {
  // 1) 실클라이언트 HoverModBgAbyss / HoverModBgBreach / VeiledItemSymbol WebP 에셋 존재 검증
  const modsAssetDir = path.resolve(
    path.dirname(fileURLToPath(import.meta.url)),
    "../src/assets/tooltip-mods",
  );
  for (const file of [
    "hover-mod-bg-abyss.webp",
    "hover-mod-bg-breach.webp",
    "veiled-item-symbol.webp",
  ]) {
    const buf = fs.readFileSync(path.join(modsAssetDir, file));
    assert.equal(buf.subarray(0, 4).toString("ascii"), "RIFF", `Not RIFF WebP: ${file}`);
    assert.equal(buf.subarray(8, 12).toString("ascii"), "WEBP", `Not WEBP: ${file}`);
  }

  // 2) classifyItemMod 분류 검증 (desecrated가 mod-corrupt로 오분류되지 않음)
  assert.equal(classifyItemMod("{desecrated}+50 to maximum Life"), "mod-desecrated");
  assert.equal(classifyItemMod("+50 to maximum Life (desecrated)"), "mod-desecrated");
  assert.equal(classifyItemMod("최대 생명력 +50 (훼손됨)"), "mod-desecrated");
  assert.equal(
    classifyItemMod("{desecrated:breach}8% increased Maximum Life"),
    "mod-desecrated mod-desecrated-breach",
  );
  assert.equal(
    classifyItemMod("{desecrated:unrevealed}드러나지 않은 훼손된 접미어 (영혼의 우물에서 공개)"),
    "mod-desecrated is-unrevealed",
  );
  assert.equal(
    classifyItemMod("{fractured}{desecrated}+25% to Chaos Resistance"),
    "mod-fractured mod-desecrated",
  );
  assert.equal(classifyItemMod("+10% to Fire Resistance (scourge)"), "mod-corrupt");

  // 3) 실제 PoeItemTooltip 렌더링에서 클래스·헤더 좌우 심연 마크 적용 및 원시 {desecrated} 태그 미노출 검증
  const html = renderToStaticMarkup(
    h(
      PoeKeywordProvider,
      null,
      h(PoeItemTooltip, {
        game: "poe2",
        floating: false,
        item: {
          name: "Abyssal Bulwark",
          baseName: "Golden Targe",
          rarity: "RARE",
          explicits: [
            "+80 to maximum Life",
            "{desecrated}+24% to Chaos Resistance",
            "{desecrated:breach}10% increased Spirit",
            "{desecrated:unrevealed}드러나지 않은 훼손된 접미어 (영혼의 우물에서 공개)",
          ],
        },
      }),
    ),
  );
  assert.match(html, /class="item-tooltip-header is-desecrated"/);
  assert.match(html, /class="item-tooltip-header-influence is-left"/);
  assert.match(html, /class="item-tooltip-header-influence is-right"/);
  assert.match(html, /veiled-item-symbol\.webp/);
  assert.match(html, /class="poe-tt-mod mod-desecrated"/);
  assert.match(html, /class="poe-tt-mod mod-desecrated mod-desecrated-breach"/);
  assert.match(html, /class="poe-tt-mod mod-desecrated is-unrevealed"/);
  assert.doesNotMatch(html, /\{desecrated/);

  // 4) 일반 비훼손 아이템에는 헤더 심연 마크가 나타나지 않아야 한다
  const normalHtml = renderToStaticMarkup(
    h(
      PoeKeywordProvider,
      null,
      h(PoeItemTooltip, {
        game: "poe2",
        floating: false,
        item: {
          name: "Plain Bulwark",
          baseName: "Golden Targe",
          rarity: "RARE",
          explicits: ["+80 to maximum Life"],
        },
      }),
    ),
  );
  assert.doesNotMatch(normalHtml, /item-tooltip-header-influence/);

  // 5) 오버레이 ItemDecisionCard에서도 PoE 2 훼손 아이템 헤더에 심연 마크가 표시된다
  const desecCard = renderCard(
    "poe2",
    [
      "아이템 종류: 한손 검",
      "아이템 희귀도: 희귀",
      "독사의 송곳니",
      "부족장 검",
      "--------",
      "아이템 레벨: 47",
      "--------",
      "번개 피해 4~77 추가 (훼손됨)",
    ].join("\n"),
  );
  assert.match(desecCard, /class="item-tooltip-header is-desecrated"/);
  assert.match(desecCard, /veiled-item-symbol\.webp/);
});
