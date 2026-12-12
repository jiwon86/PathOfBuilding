import assert from "node:assert/strict";
import test from "node:test";
import {
  ASTROLABE_IDLE_TIMEOUT_MS,
  ASTROLABE_NO_IDLE_DELAY_MS,
  scheduleAstrolabeStart,
} from "../src/components/astrolabeStart.ts";

// 브라우저의 프레임·유휴·타이머 대기열을 테스트가 직접 돌린다.
function createClock({ idle = true } = {}) {
  const queues = { frame: new Map(), idle: new Map(), timeout: new Map() };
  const requests = [];
  let nextId = 1;
  const add = (kind, callback, detail) => {
    const id = nextId++;
    queues[kind].set(id, callback);
    requests.push([kind, detail]);
    return id;
  };
  const timers = {
    requestAnimationFrame: (callback) => add("frame", callback),
    cancelAnimationFrame: (id) => queues.frame.delete(id),
    setTimeout: (callback, ms) => add("timeout", callback, ms),
    clearTimeout: (id) => queues.timeout.delete(id),
  };
  if (idle) {
    timers.requestIdleCallback = (callback, options) => add("idle", callback, options);
    timers.cancelIdleCallback = (id) => queues.idle.delete(id);
  }
  const run = (kind) => {
    const due = [...queues[kind].values()];
    queues[kind].clear();
    for (const callback of due) callback();
  };
  return { timers, run, pending: (kind) => queues[kind].size, requests };
}

test("the home canvas starts only after the first frame is drawn and the page is idle", () => {
  const clock = createClock();
  let started = 0;
  scheduleAstrolabeStart(() => started++, clock.timers);
  assert.equal(started, 0);
  assert.equal(clock.pending("idle"), 0);

  clock.run("frame");
  assert.equal(started, 0);
  assert.deepEqual(clock.requests.at(-1), ["idle", { timeout: ASTROLABE_IDLE_TIMEOUT_MS }]);

  clock.run("idle");
  assert.equal(started, 1);
});

test("leaving the home page before the canvas starts cancels it", () => {
  for (const leaveAfterFrame of [false, true]) {
    const clock = createClock();
    let started = 0;
    const cancel = scheduleAstrolabeStart(() => started++, clock.timers);
    if (leaveAfterFrame) clock.run("frame");
    cancel();
    // 예약해 둔 프레임·유휴 콜백도 지운다.
    assert.equal(clock.pending("frame") + clock.pending("idle"), 0, `leaveAfterFrame=${leaveAfterFrame}`);
    clock.run("frame");
    clock.run("idle");
    assert.equal(started, 0, `leaveAfterFrame=${leaveAfterFrame}`);
  }
});

test("browsers without requestIdleCallback start a short delay after the first frame", () => {
  const clock = createClock({ idle: false });
  let started = 0;
  scheduleAstrolabeStart(() => started++, clock.timers);
  clock.run("frame");
  assert.equal(started, 0);
  assert.deepEqual(clock.requests.at(-1), ["timeout", ASTROLABE_NO_IDLE_DELAY_MS]);
  clock.run("timeout");
  assert.equal(started, 1);
});
