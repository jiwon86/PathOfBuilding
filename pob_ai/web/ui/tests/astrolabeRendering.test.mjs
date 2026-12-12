import assert from "node:assert/strict";
import test from "node:test";
import {
  computeNebulaSize,
  computeRenderPixelRatio,
  createFrameSchedule,
} from "../src/components/astrolabeRendering.ts";

test("native and high-DPI 4K keep full detail with a smaller nebula texture", () => {
  for (const [width, height, dpr] of [[3840, 2160, 1], [1920, 1080, 2]]) {
    const ratio = computeRenderPixelRatio(width, height, dpr);
    assert.deepEqual([width * ratio, height * ratio], [3840, 2160]);
    assert.deepEqual(computeNebulaSize(width, height), { nebW: 960, nebH: 540 });
  }
  assert.equal(computeRenderPixelRatio(2560, 1440, 2), 1.5);
  assert.equal(computeRenderPixelRatio(390, 844, 3), 2);
});

test("scene and nebula keep their cadence across display refresh rates", () => {
  for (const hz of [60, 75, 90, 120, 144, 165]) {
    const scene = createFrameSchedule(60);
    const nebula = createFrameSchedule(15);
    let frames = 0;
    let clouds = 0;
    for (let i = 0; i < hz * 4; i++) {
      const now = (i * 1000) / hz;
      if (!scene.shouldRender(now)) continue;
      frames++;
      if (nebula.shouldRender(now)) clouds++;
    }
    assert.deepEqual([frames, clouds], [240, 60], `${hz} Hz`);
  }
});

test("missed frames are skipped and a restart draws immediately", () => {
  const scene = createFrameSchedule(60);
  assert.equal(scene.shouldRender(0), true);
  assert.equal(scene.shouldRender(1000), true);
  assert.equal(scene.shouldRender(1005), false);
  scene.reset();
  assert.equal(scene.shouldRender(1006), true);
  assert.equal(scene.shouldRender(1011), false);
});
