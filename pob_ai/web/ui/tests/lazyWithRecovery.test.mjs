import assert from "node:assert/strict";
import test from "node:test";
import {
  clearChunkReloadGuard,
  installVitePreloadRecovery,
  isChunkLoadError,
  triggerChunkReloadOnce,
} from "../src/lazyWithRecovery.ts";

function installMockWindow(initialPath = "/guides") {
  const storage = new Map();
  const listeners = new Map();
  let reloads = 0;
  const loc = {
    pathname: initialPath.split("?")[0],
    search: initialPath.includes("?") ? `?${initialPath.split("?")[1]}` : "",
    reload() {
      reloads += 1;
    },
  };
  const win = {
    location: loc,
    sessionStorage: {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
      removeItem: (k) => storage.delete(k),
    },
    addEventListener(type, fn) {
      const list = listeners.get(type) ?? [];
      list.push(fn);
      listeners.set(type, list);
    },
    dispatchEvent(evt) {
      for (const fn of listeners.get(evt.type) ?? []) {
        fn(evt);
      }
      return !evt.defaultPrevented;
    },
  };
  globalThis.window = win;
  return {
    win,
    loc,
    getReloads: () => reloads,
    setPath(next) {
      loc.pathname = next.split("?")[0];
      loc.search = next.includes("?") ? `?${next.split("?")[1]}` : "";
    },
  };
}

test("isChunkLoadError는 Vite·브라우저 동적 청크 및 CSS 프리로드 실패를 정확히 판별한다", () => {
  assert.equal(
    isChunkLoadError(new TypeError("Failed to fetch dynamically imported module: /assets/GuideDirectoryPage-abc.js")),
    true,
  );
  assert.equal(
    isChunkLoadError(new Error("Unable to preload CSS for /assets/guides-abc.css")),
    true,
  );
  assert.equal(isChunkLoadError({ name: "ChunkLoadError", message: "Loading chunk 4 failed" }), true);
  assert.equal(isChunkLoadError(new Error("Cannot read properties of undefined")), false);
  assert.equal(isChunkLoadError(null), false);
});

test("triggerChunkReloadOnce는 동일 경로 1회만 새로고침하고 무한 루프를 차단한다", () => {
  const env = installMockWindow("/guides");
  assert.equal(triggerChunkReloadOnce(), true);
  assert.equal(env.getReloads(), 1);

  // 쿨다운 내 동일 경로 재발 시 무한 새로고침 차단 -> ErrorBoundary가 복구 UI를 표시할 수 있게 false 반환
  assert.equal(triggerChunkReloadOnce(), false);
  assert.equal(env.getReloads(), 1);

  // 다른 경로에서는 정상 복구
  env.setPath("/db/poe2/items");
  assert.equal(triggerChunkReloadOnce(), true);
  assert.equal(env.getReloads(), 2);

  // 가드 초기화 후 재시도 허용
  clearChunkReloadGuard();
  assert.equal(triggerChunkReloadOnce(), true);
  assert.equal(env.getReloads(), 3);
});

test("installVitePreloadRecovery는 vite:preloadError를 가로채 기본 오류를 막고 1회 새로고침한다", () => {
  const env = installMockWindow("/guides");
  installVitePreloadRecovery();

  const firstEvent = {
    type: "vite:preloadError",
    defaultPrevented: false,
    preventDefault() {
      this.defaultPrevented = true;
    },
  };
  env.win.dispatchEvent(firstEvent);
  assert.equal(firstEvent.defaultPrevented, true);
  assert.equal(env.getReloads(), 1);

  // 쿨다운 내 2차 발생 시에는 preventDefault하지 않아 무한 루프 방지
  const secondEvent = {
    type: "vite:preloadError",
    defaultPrevented: false,
    preventDefault() {
      this.defaultPrevented = true;
    },
  };
  env.win.dispatchEvent(secondEvent);
  assert.equal(secondEvent.defaultPrevented, false);
  assert.equal(env.getReloads(), 1);
});
