import assert from "node:assert/strict";
import test from "node:test";
import { createEngagementMeter } from "../src/utils/engagementMetrics.ts";

function browser(t, webdriver = false) {
  let time = 0;
  const calls = [];
  const listeners = new Map();
  const timers = new Map();
  const events = {
    addEventListener: (key, handler) => listeners.set(key, handler),
    removeEventListener: (key) => listeners.delete(key),
  };
  const doc = { ...events, hidden: false, focused: true, hasFocus: () => doc.focused };
  const globals = {
    navigator: { webdriver },
    document: doc,
    window: {
      ...events,
      setTimeout(fn, delay) {
        timers.set(fn, time + delay);
        return fn;
      },
      clearTimeout: (fn) => timers.delete(fn),
    },
    performance: { now: () => time },
    fetch: async (url, options) => calls.push({ url, ...options }),
  };
  for (const [name, value] of Object.entries(globals)) {
    const prev = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, { configurable: true, value });
    t.after(() => {
      if (prev) Object.defineProperty(globalThis, name, prev);
      else delete globalThis[name];
    });
  }
  function advance(ms) {
    const end = time + ms;
    while (timers.size) {
      const [callback, at] = timers.entries().next().value;
      if (at > end) break;
      timers.delete(callback);
      time = at;
      callback();
    }
    time = end;
  }
  const emit = (type, isTrusted = true) => listeners.get(type)?.({ type, isTrusted });
  return { calls, emit, doc, advance, timers, listeners };
}

test("tab changes, returning to a workspace and opening another build count once without identifiers", (t) => {
  const { calls, emit, advance, timers, listeners } = browser(t);
  const meter = createEngagementMeter();
  const stop = meter.listen();
  meter.showWorkspace("private-a", "tree");
  meter.showWorkspace("private-a", "tree");
  emit("pointerdown");
  advance(1200);
  meter.showWorkspace("private-a", "skills");
  advance(1800);
  meter.showWorkspace(null, "tree");
  advance(900);
  meter.showWorkspace("private-a", "skills");
  meter.showWorkspace("private-b", "skills");
  assert.equal(calls.length, 0);
  emit("pagehide");
  stop();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/api/metrics/engagement");
  assert.equal(calls[0].credentials, "omit");
  assert.equal(calls[0].referrerPolicy, "no-referrer");
  assert.equal(calls[0].headers["X-POB-Engagement"], "1");
  assert.deepEqual(JSON.parse(calls[0].body), {
    tree: { views: 1, activeMs: 1200 },
    skills: { views: 3, activeMs: 1800 },
    site: { views: 0, activeMs: 900 },
  });
  assert.equal(timers.size + listeners.size, 0);
});

test("no time before input or after idle, blur or hiding, even across periodic flushes", (t) => {
  const { calls, emit, doc, advance, timers } = browser(t);
  const meter = createEngagementMeter();
  const stop = meter.listen();
  emit("keydown", false);
  advance(40_000);
  assert.equal(calls.length, 0);
  emit("wheel");
  advance(10_000);
  emit("pointermove");
  advance(120_000);
  assert.equal(timers.size, 0);
  assert.equal(calls.reduce((ms, call) => ms + JSON.parse(call.body).site.activeMs, 0), 40_000);
  emit("pointerdown");
  advance(1100);
  doc.focused = false;
  emit("blur");
  assert.deepEqual(JSON.parse(calls.at(-1).body), { site: { views: 0, activeMs: 1100 } });
  const before = calls.length;
  emit("keydown");
  advance(2000);
  doc.hidden = true;
  emit("visibilitychange");
  meter.showWorkspace("id", "config");
  emit("wheel");
  advance(40_000);
  assert.equal(calls.length, before);
  doc.hidden = false;
  doc.focused = true;
  emit("visibilitychange");
  advance(2000);
  emit("keydown");
  advance(500);
  stop();
  assert.deepEqual(JSON.parse(calls.at(-1).body), { config: { views: 1, activeMs: 500 } });
});

test("automated clients neither collect nor submit engagement", (t) => {
  const { calls, listeners, advance } = browser(t, true);
  const meter = createEngagementMeter();
  meter.listen();
  meter.showWorkspace("id", "tree");
  advance(60_000);
  assert.equal(calls.length + listeners.size, 0);
});
