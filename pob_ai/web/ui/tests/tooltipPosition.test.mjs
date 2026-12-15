import assert from "node:assert/strict";
import test from "node:test";
import { computeNonOverlappingTooltipPos } from "../src/tooltipPosition.ts";

function intersectionArea(a, b) {
  const x = Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left));
  const y = Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
  return x * y;
}

test("places tooltip on the right without overlapping anchor when space allows", () => {
  const anchor = { left: 200, top: 180, right: 540, bottom: 520, width: 340, height: 340 };
  const box = { width: 348, height: 420 };
  const viewport = { width: 1440, height: 900 };
  const res = computeNonOverlappingTooltipPos(anchor, box, viewport);
  assert.equal(res.placement, "right");
  assert.equal(res.left, 550);
  const rendered = {
    left: res.left,
    top: res.top,
    right: res.left + box.width,
    bottom: res.top + box.height,
  };
  assert.equal(intersectionArea(anchor, rendered), 0);
});

test("flips to the left when right side lacks room and left side fits", () => {
  const anchor = { left: 660, top: 200, right: 1000, bottom: 540, width: 340, height: 340 };
  const box = { width: 348, height: 400 };
  const viewport = { width: 1200, height: 900 };
  const res = computeNonOverlappingTooltipPos(anchor, box, viewport);
  assert.equal(res.placement, "left");
  assert.equal(res.left, 660 - 10 - 348);
  const rendered = {
    left: res.left,
    top: res.top,
    right: res.left + box.width,
    bottom: res.top + box.height,
  };
  assert.equal(intersectionArea(anchor, rendered), 0);
});

test("falls back to top or bottom when centered anchor lacks horizontal room on narrow viewport", () => {
  const anchor = { left: 320, top: 100, right: 680, bottom: 380, width: 360, height: 280 };
  const box = { width: 348, height: 320 };
  const viewport = { width: 1000, height: 800 };
  const res = computeNonOverlappingTooltipPos(anchor, box, viewport);
  assert.equal(res.placement, "bottom");
  const rendered = {
    left: res.left,
    top: res.top,
    right: res.left + box.width,
    bottom: res.top + box.height,
  };
  assert.equal(intersectionArea(anchor, rendered), 0);
});

test("constrains maxWidth or maxHeight on tight viewport instead of overlapping anchor", () => {
  const anchor = { left: 260, top: 80, right: 600, bottom: 440, width: 340, height: 360 };
  const box = { width: 348, height: 500 };
  const viewport = { width: 920, height: 760 };
  const res = computeNonOverlappingTooltipPos(anchor, box, viewport);
  assert.equal(res.placement, "right");
  assert.ok(res.maxWidth !== undefined && res.maxWidth >= 260 && res.maxWidth <= 300);
  const renderedW = res.maxWidth ?? box.width;
  const renderedH = res.maxHeight ?? box.height;
  const rendered = {
    left: res.left,
    top: res.top,
    right: res.left + renderedW,
    bottom: res.top + renderedH,
  };
  assert.equal(intersectionArea(anchor, rendered), 0);

  // 가로 여유(<260)는 부족하지만 아래 세로 여유(>=160)가 있을 때 maxHeight 제약으로 하단 배치
  const tallAnchor = { left: 260, top: 60, right: 560, bottom: 420, width: 300, height: 360 };
  const tightHorizViewport = { width: 800, height: 700 };
  const resVert = computeNonOverlappingTooltipPos(tallAnchor, box, tightHorizViewport);
  assert.equal(resVert.placement, "bottom");
  assert.ok(resVert.maxHeight !== undefined && resVert.maxHeight >= 160);
  const renderedVert = {
    left: resVert.left,
    top: resVert.top,
    right: resVert.left + (resVert.maxWidth ?? box.width),
    bottom: resVert.top + resVert.maxHeight,
  };
  assert.equal(intersectionArea(tallAnchor, renderedVert), 0);
});
