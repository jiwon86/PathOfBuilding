import assert from "node:assert/strict";
import test from "node:test";
import {
  _resetChunkRecoveryStateForTest,
  clearChunkReloadGuard,
  installVitePreloadRecovery,
  isChunkLoadError,
  isChunkReloadInProgress,
  isRecentPreloadFailure,
  lazyWithRecovery,
  normalizeThrownError,
  triggerChunkReloadOnce,
} from "../src/lazyWithRecovery.ts";

function installMockWindow(initialPath = "/guides") {
  _resetChunkRecoveryStateForTest();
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
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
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
    resetInMemoryReload() {
      // 새 문서로 실제 리로드된 상태를 시뮬레이션한다(sessionStorage는 유지).
      const snap = new Map(storage);
      _resetChunkRecoveryStateForTest();
      storage.clear();
      for (const [k, v] of snap) storage.set(k, v);
    },
    setPath(next) {
      loc.pathname = next.split("?")[0];
      loc.search = next.includes("?") ? `?${next.split("?")[1]}` : "";
    },
  };
}

test("isChunkLoadError는 Safari·프록시 502 HTML·MIME·DOM 이벤트 등 다양한 청크 로드 실패를 정확히 판별한다", () => {
  assert.equal(
    isChunkLoadError(
      new TypeError("Failed to fetch dynamically imported module: /assets/GuideDirectoryPage-abc.js"),
    ),
    true,
  );
  assert.equal(
    isChunkLoadError(new Error("Unable to preload CSS for /assets/guides-abc.css")),
    true,
  );
  assert.equal(isChunkLoadError({ name: "ChunkLoadError", message: "Loading chunk 4 failed" }), true);
  assert.equal(isChunkLoadError(new TypeError("Load failed")), true);
  assert.equal(isChunkLoadError(new SyntaxError("Unexpected token '<'")), true);
  assert.equal(isChunkLoadError(new TypeError("Failed to fetch")), true);
  assert.equal(
    isChunkLoadError(new TypeError("NetworkError when attempting to fetch resource.")),
    true,
  );
  assert.equal(
    isChunkLoadError(new TypeError("Loading module from /assets/a.js was blocked because of a disallowed MIME type")),
    true,
  );
  assert.equal(isChunkLoadError({ type: "error" }), true);

  assert.equal(isChunkLoadError(new Error("Cannot read properties of undefined")), false);
  assert.equal(isChunkLoadError(null), false);
});

test("normalizeThrownError는 비-Error 객체의 name/message를 잃지 않고 보존한다", () => {
  const plain = { name: "ChunkLoadError", message: "Loading chunk 7 failed" };
  const err = normalizeThrownError(plain);
  assert.equal(err instanceof Error, true);
  assert.equal(err.name, "ChunkLoadError");
  assert.equal(err.message, "Loading chunk 7 failed");
  assert.equal(isChunkLoadError(err), true);

  const wrapped = { payload: new TypeError("Load failed") };
  assert.equal(normalizeThrownError(wrapped).message, "Load failed");
});

test("triggerChunkReloadOnce는 동일 문서 중복 호출 시 ErrorBoundary 깜빡임을 막고, 새 문서 쿨다운 내에서는 무한 루프를 차단한다", () => {
  const env = installMockWindow("/guides");
  assert.equal(triggerChunkReloadOnce(), true);
  assert.equal(env.getReloads(), 1);
  assert.equal(isChunkReloadInProgress(), true);

  // 같은 문서에서 형제 청크가 동시에 실패하면 추가 reload 없이 true를 반환해 Suspense/로딩 마스크를 유지한다.
  assert.equal(triggerChunkReloadOnce(), true);
  assert.equal(env.getReloads(), 1);

  // 실제로 페이지가 리로드된 뒤(새 JS 문서) 10초 쿨다운 내 재실패하면 무한 루프 방지를 위해 false를 반환한다.
  env.resetInMemoryReload();
  assert.equal(isChunkReloadInProgress(), false);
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

test("installVitePreloadRecovery는 preventDefault()를 호출하지 않아 Vite import가 undefined로 resolve되는 버그를 막는다", () => {
  const env = installMockWindow("/admin/updates");
  installVitePreloadRecovery();

  const preloadEvent = {
    type: "vite:preloadError",
    defaultPrevented: false,
    preventDefault() {
      this.defaultPrevented = true;
    },
  };
  env.win.dispatchEvent(preloadEvent);
  // 중요: preventDefault()를 호출하지 않아야 Vite가 에러를 정상 reject하여 lazyWithRecovery가 처리한다.
  assert.equal(preloadEvent.defaultPrevented, false);
  assert.equal(env.getReloads(), 0);
  assert.equal(isRecentPreloadFailure(), true);
});

test("lazyWithRecovery는 일시적 네트워크 단절을 1회 재시도로 무중단 복구한다", async () => {
  const env = installMockWindow("/admin/updates");
  let calls = 0;
  const Dummy = () => null;
  const LazyComp = lazyWithRecovery(
    async () => {
      calls += 1;
      if (calls === 1) {
        throw new TypeError("Failed to fetch dynamically imported module: /assets/AdminDashboard-abc.js");
      }
      return { default: Dummy };
    },
    { retries: 1, retryDelayMs: 5 },
  );

  // React.lazy 내부 _ctor 직접 실행 검증
  const loaded = await LazyComp._payload._result();
  assert.equal(calls, 2);
  assert.equal(loaded.default, Dummy);
  assert.equal(env.getReloads(), 0);
});

test("lazyWithRecovery는 reloadOnFail=false일 때 전체 리로드 없이 ChunkLoadError를 로컬 바운더리로 전파한다", async () => {
  const env = installMockWindow("/");
  const LazyDecorative = lazyWithRecovery(
    async () => {
      throw new TypeError("Load failed");
    },
    { retries: 0, reloadOnFail: false },
  );

  await assert.rejects(
    async () => {
      await LazyDecorative._payload._result();
    },
    (err) => isChunkLoadError(err),
  );
  assert.equal(env.getReloads(), 0);
});
