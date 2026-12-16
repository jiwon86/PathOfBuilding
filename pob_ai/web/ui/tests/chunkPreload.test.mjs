// 진입 의도 프리로드가 실패해도 거부를 남기지 않고 다음 시도에서 다시 받는지 확인한다.
import assert from "node:assert/strict";
import test from "node:test";
import { createChunkPreloader, preloadChunk } from "../src/chunkPreload.ts";

function deferredLoader() {
  const calls = [];
  const load = () =>
    new Promise((resolve, reject) => {
      calls.push({ resolve, reject });
    });
  return { load, calls };
}

test("createChunkPreloader는 받는 중이거나 받은 뒤에는 다시 받지 않는다", async () => {
  const { load, calls } = deferredLoader();
  const preloader = createChunkPreloader(load);
  assert.equal(preloader.started(), false);

  const first = preloader.start();
  const second = preloader.start();
  assert.equal(calls.length, 1);
  assert.equal(preloader.started(), true);

  calls[0].resolve({});
  await first;
  await second;
  await preloader.start();
  assert.equal(calls.length, 1);
  assert.equal(preloader.started(), true);
});

test("createChunkPreloader는 실패를 삼키고 다음 진입 의도에서 다시 받는다", async () => {
  const { load, calls } = deferredLoader();
  const preloader = createChunkPreloader(load);

  const failed = preloader.start();
  calls[0].reject(new TypeError("Failed to fetch dynamically imported module: /assets/SkillsTab.js"));
  await assert.doesNotReject(failed);
  assert.equal(preloader.started(), false);

  const retry = preloader.start();
  assert.equal(calls.length, 2);
  calls[1].resolve({});
  await retry;
  assert.equal(preloader.started(), true);
});

test("preloadChunk는 매번 받되 실패를 거부로 남기지 않는다", async () => {
  let calls = 0;
  const failing = () => {
    calls += 1;
    return Promise.reject(new Error("Unable to preload CSS for /assets/ItemsTab.css"));
  };
  await assert.doesNotReject(preloadChunk(failing));
  await assert.doesNotReject(preloadChunk(failing));
  assert.equal(calls, 2);
});
