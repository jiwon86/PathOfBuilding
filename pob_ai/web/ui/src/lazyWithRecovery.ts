// 배포·재빌드 직후 구버전 지연 로딩 청크(JS/CSS) 404로 화면이 검게 죽는 현상을 방지하는 복구 유틸리티

import { lazy, type ComponentType, type LazyExoticComponent } from "react";

const CHUNK_RELOAD_GUARD_KEY = "pob_agent_chunk_reload_guard";
const CHUNK_RELOAD_COOLDOWN_MS = 10_000;

const CHUNK_ERROR_PATTERNS = [
  /ChunkLoadError/i,
  /Failed to fetch dynamically imported module/i,
  /Importing a module script failed/i,
  /error loading dynamically imported module/i,
  /Unable to preload CSS/i,
  /Loading (?:CSS )?chunk/i,
  /Failed to load module script/i,
];

let preloadListenerInstalled = false;

/** 지연 로딩 JS 모듈 또는 CSS 프리로드 실패 오류인지 판별한다. */
export function isChunkLoadError(err: unknown): boolean {
  if (!err) return false;
  const name =
    typeof err === "object" && "name" in err && typeof (err as { name?: unknown }).name === "string"
      ? (err as { name: string }).name
      : "";
  const message =
    err instanceof Error
      ? err.message
      : typeof err === "string"
        ? err
        : typeof err === "object" && "message" in err && typeof (err as { message?: unknown }).message === "string"
          ? (err as { message: string }).message
          : "";
  const combined = `${name} ${message}`.trim();
  if (!combined) return false;
  return CHUNK_ERROR_PATTERNS.some((pattern) => pattern.test(combined));
}

/** 수동 새로고침 시 쿨다운 가드를 초기화한다. */
export function clearChunkReloadGuard(): void {
  try {
    window.sessionStorage.removeItem(CHUNK_RELOAD_GUARD_KEY);
  } catch {
    // 프라이빗 모드 등 sessionStorage 접근 불가 환경은 무시한다.
  }
}

/**
 * 구버전 청크 불일치 시 현재 경로를 1회 자동 새로고침해 최신 번들을 내려받는다.
 * 동일 경로에서 짧은 시간 내 반복 실패하면 무한 새로고침을 막기 위해 false를 반환한다.
 */
export function triggerChunkReloadOnce(): boolean {
  if (typeof window === "undefined") return false;
  const currentPath = `${window.location.pathname}${window.location.search}`;
  const now = Date.now();
  try {
    const raw = window.sessionStorage.getItem(CHUNK_RELOAD_GUARD_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as { path?: string; at?: number };
      if (
        parsed.path === currentPath &&
        typeof parsed.at === "number" &&
        now - parsed.at < CHUNK_RELOAD_COOLDOWN_MS
      ) {
        return false;
      }
    }
    window.sessionStorage.setItem(
      CHUNK_RELOAD_GUARD_KEY,
      JSON.stringify({ path: currentPath, at: now }),
    );
  } catch {
    // sessionStorage를 쓸 수 없으면 무한 루프 방지를 위해 자동 새로고침 대신 ErrorBoundary 복구 화면을 띄운다.
    return false;
  }
  window.location.reload();
  return true;
}

/** Vite 동적 청크/CSS 프리로드 실패 이벤트(vite:preloadError)를 전역에서 가로채 최신 빌드로 전환한다. */
export function installVitePreloadRecovery(): void {
  if (typeof window === "undefined" || preloadListenerInstalled) return;
  preloadListenerInstalled = true;
  window.addEventListener("vite:preloadError", (event) => {
    if (triggerChunkReloadOnce()) {
      event.preventDefault();
    }
  });
}

/**
 * React.lazy 래퍼: 배포 직후 구버전 청크 404가 발생하면 1회 자동 새로고침으로 복구한다.
 * 이미 재시도했거나 일반 런타임 오류라면 ErrorBoundary가 복구 UI를 표시할 수 있게 그대로 전파한다.
 */
export function lazyWithRecovery<T extends ComponentType<any>>(
  factory: () => Promise<{ default: T }>,
): LazyExoticComponent<T> {
  return lazy(async () => {
    try {
      return await factory();
    } catch (err) {
      if (isChunkLoadError(err) && triggerChunkReloadOnce()) {
        // 브라우저가 새 빌드로 새로고침되는 동안 Suspense 로딩 화면을 유지해 검정 화면/깜빡임을 막는다.
        return await new Promise<{ default: T }>(() => {});
      }
      throw err;
    }
  });
}
