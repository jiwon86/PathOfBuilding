import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let mathMod;
let RollSliderControl;
let PoeItemTooltip;
let PoeKeywordProvider;
let I18nProvider;
let stubbedWindow = false;

before(async () => {
  if (typeof globalThis.window === "undefined") {
    stubbedWindow = true;
    globalThis.window = {
      matchMedia: () => ({
        matches: false,
        addEventListener() {},
        removeEventListener() {},
      }),
    };
  }
  server = await createServer({
    root: fileURLToPath(new URL("../", import.meta.url)),
    configFile: false,
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  mathMod = await server.ssrLoadModule("/src/components/uniqueRollMath.ts");
  ({ RollSliderControl } = await server.ssrLoadModule("/src/components/RollSliderControl.tsx"));
  ({ PoeItemTooltip } = await server.ssrLoadModule("/src/components/PoeTooltip.tsx"));
  ({ PoeKeywordProvider } = await server.ssrLoadModule("/src/components/PoeKeywords.tsx"));
  ({ I18nProvider } = await server.ssrLoadModule("/src/i18n.tsx"));
});

after(async () => {
  await server?.close();
  if (stubbedWindow) delete globalThis.window;
});

test("단일 정수·퍼센트 범위 계산, 입력 역변환, 툴팁 미리보기 치환을 검증한다", () => {
  const dexLine = {
    section: "explicit",
    index: 2,
    line: "+(10-20) to Dexterity",
    appliedLine: "+15 to Dexterity",
    minLine: "+10 to Dexterity",
    maxLine: "+20 to Dexterity",
    range: 0.5,
    ranges: [{ min: 10, max: 20, sign: "+", decimals: 0 }],
  };

  assert.equal(mathMod.formatRollRangeLabel(dexLine), "10–20");
  const specMid = mathMod.resolveRollControlSpec(dexLine, 0.5);
  assert.deepEqual(
    { mode: specMid.mode, min: specMid.min, max: specMid.max, value: specMid.value, unitSuffix: specMid.unitSuffix, pct: specMid.pct, isMax: specMid.isMax },
    { mode: "value", min: 10, max: 20, value: 15, unitSuffix: "", pct: 50, isMax: false },
  );

  const range18 = mathMod.inputValueToRollRange(dexLine, "18");
  assert.equal(range18, 0.8);
  assert.equal(mathMod.applyRollPreviewToLine(dexLine, 0.8), "+18 to Dexterity");
  assert.equal(mathMod.applyRollPreviewToLine(dexLine, 1), "+20 to Dexterity");
  assert.equal(mathMod.inputValueToRollRange(dexLine, ""), null);
  assert.equal(mathMod.inputValueToRollRange(dexLine, "99"), 1);
  assert.equal(mathMod.inputValueToRollRange(dexLine, "-5"), 0);
});

test("소수·음수·다중 범위 라인을 처리한다", () => {
  const negLine = {
    section: "explicit",
    index: 1,
    line: "(-15--5)% to Fire Resistance",
    appliedLine: "-10% to Fire Resistance",
    minLine: "-15% to Fire Resistance",
    maxLine: "-5% to Fire Resistance",
    range: 0.5,
    ranges: [{ min: -15, max: -5, decimals: 0 }],
  };
  assert.equal(mathMod.formatRollRangeLabel(negLine), "-15–-5");
  const negSpec = mathMod.resolveRollControlSpec(negLine, 1);
  assert.equal(negSpec.mode, "value");
  assert.equal(negSpec.value, -5);
  assert.equal(negSpec.unitSuffix, "%");
  assert.equal(mathMod.applyRollPreviewToLine(negLine, 0), "-15% to Fire Resistance");

  const multiLine = {
    section: "explicit",
    index: 3,
    line: "Adds (10-15) to (20-30) Fire Damage",
    appliedLine: "Adds 13 to 25 Fire Damage",
    minLine: "Adds 10 to 20 Fire Damage",
    maxLine: "Adds 15 to 30 Fire Damage",
    range: 0.5,
    ranges: [
      { min: 10, max: 15, decimals: 0 },
      { min: 20, max: 30, decimals: 0 },
    ],
  };
  assert.equal(mathMod.formatRollRangeLabel(multiLine), "10–15 ~ 20–30");
  const multiSpec = mathMod.resolveRollControlSpec(multiLine, 1);
  assert.equal(multiSpec.mode, "percent");
  assert.equal(multiSpec.value, 100);
  assert.equal(multiSpec.unitSuffix, "%");
  assert.equal(mathMod.applyRollPreviewToLine(multiLine, 1), "Adds 15 to 30 Fire Damage");
});

test("RollSliderControl과 PoeItemTooltip이 오버레이 동일 마크업과 롤 적용 바를 렌더링한다", () => {
  const sliderHtml = renderToStaticMarkup(
    h(RollSliderControl, {
      rangeLabel: "10–20",
      actualRollPct: 50,
      sliderTone: "active",
      sliderMin: 10,
      sliderMax: 20,
      sliderStep: 1,
      sliderValue: 20,
      sliderFillPct: 100,
      sliderAriaLabel: "민첩 롤 슬라이더",
      pctLabel: "MAX",
      isMaxPct: true,
      inputActive: true,
      inputValue: 20,
      inputAriaLabel: "민첩 수치 입력",
      onSliderChange: () => {},
      onInputChange: () => {},
    }),
  );
  assert.match(sliderHtml, /ov-tt-control-grid/);
  assert.match(sliderHtml, /ov-roll-slider-wrap/);
  assert.match(sliderHtml, /ov-roll-actual-mark/);
  assert.match(sliderHtml, /ov-min-edit is-active is-no-op/);
  assert.doesNotMatch(sliderHtml, /ov-min-op/);

  const uniqueItem = {
    name: "Apron of Emiran, Hermit Garb",
    title: "Apron of Emiran",
    baseName: "Hermit Garb",
    type: "Body Armour",
    rarity: "UNIQUE",
    implicits: [],
    explicits: ["+(10-20) to Dexterity"],
    rollLines: [
      {
        section: "explicit",
        index: 1,
        line: "+(10-20) to Dexterity",
        appliedLine: "+15 to Dexterity",
        minLine: "+10 to Dexterity",
        maxLine: "+20 to Dexterity",
        range: 0.5,
        ranges: [{ min: 10, max: 20, sign: "+", decimals: 0 }],
      },
    ],
    raw: "Rarity: UNIQUE\nApron of Emiran\nHermit Garb\nImplicits: 0\n{range:0.5}+(10-20) to Dexterity",
  };

  const tooltipHtml = renderToStaticMarkup(
    h(
      I18nProvider,
      { initialLang: "ko" },
      h(
        PoeKeywordProvider,
        null,
        h(PoeItemTooltip, {
          game: "poe2",
          item: uniqueItem,
          slotName: "Body Armour",
          rollEditor: {
            draftRolls: { "explicit:1": 1 },
            dirty: true,
            applyLabel: "롤 적용",
            onChangeRoll: () => {},
            onPresetAll: () => {},
            onReset: () => {},
            onApply: () => {},
          },
        }),
      ),
    ),
  );
  assert.match(tooltipHtml, /poe-tt-mod-roll-item is-modified/);
  assert.match(tooltipHtml, /\+20 to Dexterity/);
  assert.match(tooltipHtml, /poe-tt-roll-bar/);
  assert.match(tooltipHtml, /롤 적용/);
  assert.match(tooltipHtml, /MAX/);
});
