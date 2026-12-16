// 배포·재빌드 직후 구버전 지연 로딩 청크(JS/CSS) 404 또는 일시 네트워크 단절로 화면이 깨지는 현상을 방지하는 복구 유틸리티

import { lazy, type ComponentType, type LazyExoticComponent } from "react";

const CHUNK_RELOAD_GUARD_KEY = "pob_agent_chunk_reload_guard";
const CHUNK_RELOAD_COOLDOWN_MS = 10_000;
const RECENT_PRELOAD_WINDOW_MS = 4_000;
const RELOAD_STALL_ESCAPE_MS = 4_500;
const HEALTHY_BOOT_CLEAR_MS = 5_000;
const DEFAULT_TRANSIENT_RETRY_DELAY_MS = 450;

const CHUNK_ERROR_PATTERNS = [
  /ChunkLoadError/i,
  /Failed to fetch dynamically imported module/i,
  /Importing a module script failed/i,
  /error loading dynamically imported module/i,
  /Unable to preload CSS/i,
  /Loading (?:CSS )?chunk/i,
  /Failed to load module script/i,
  // Safari / iOS WKWebView 동적 모듈 네트워크 실패
  /\bLoad failed\b/i,
  /Failed to load resource/i,
  // Cloudflare/리버스 프록시 502·503·504 HTML 응답 또는 전송 중 절단
  /Unexpected token\s*['"`]?</i,
  /expected expression,\s*got\s*['"`]?</i,
  /Unexpected end of input/i,
  /Unexpected EOF/i,
  // 일반 네트워크 오류 및 MIME 불일치
  /^TypeError:\s*Failed to fetch\b/i,
  /\bFailed to fetch\b/i,
  /NetworkError when attempting to fetch resource/i,
  /disallowed MIME type/i,
  /Expected a JavaScript(?:-or-Wasm)? module script/i,
  /Strict MIME type checking/i,
];

let preloadListenerInstalled = false;
let reloadInProgress = false;
let recentPreloadErrorAt = 0;
let healthyBootTimer: number | null = null;

/** 내부 상태 초기화 (단위 테스트 전용). */
export function _resetChunkRecoveryStateForTest(): void {
  preloadListenerInstalled = false;
  reloadInProgress = false;
  recentPreloadErrorAt = 0;
  if (healthyBootTimer !== null && typeof window !== "undefined") {
    window.clearTimeout(healthyBootTimer);
  }
  healthyBootTimer = null;
}

/** 현재 문서에서 청크 복구용 새로고침이 이미 진행 중인지 반환한다. */
export function isChunkReloadInProgress(): boolean {
  return reloadInProgress;
}

/** 직전 짧은 시간 내 Vite `vite:preloadError` 이벤트가 발생했는지 반환한다. */
export function isRecentPreloadFailure(now = Date.now()): boolean {
  return recentPreloadErrorAt > 0 && now - recentPreloadErrorAt < RECENT_PRELOAD_WINDOW_MS;
}

function extractErrorText(err: unknown): string {
  if (!err) return "";
  if (typeof err === "string") return err.trim();
  if (typeof err === "object") {
    const rec = err as {
      name?: unknown;
      message?: unknown;
      type?: unknown;
      payload?: unknown;
    };
    const parts: string[] = [];
    if (typeof rec.name === "string" && rec.name) parts.push(rec.name);
    if (typeof rec.message === "string" && rec.message) parts.push(rec.message);
    if (rec.payload && rec.payload !== err) {
      const inner = extractErrorText(rec.payload);
      if (inner) parts.push(inner);
    }
    if (parts.length > 0) return parts.join(" ").trim();
    // DOM Event({ type: "error", target: HTMLLinkElement|HTMLScriptElement }) 형태 처리
    if (rec.type === "error") return "ChunkLoadError DOM resource error";
  }
  return "";
}

/** 비-Error 객체나 원시 예외도 name/message 정보를 잃지 않고 Error 인스턴스로 정규화한다. */
export function normalizeThrownError(error: unknown): Error {
  if (error instanceof Error) return error;
  if (error && typeof error === "object") {
    const rec = error as { name?: unknown; message?: unknown; type?: unknown; payload?: unknown };
    if (rec.payload && rec.payload !== error) {
      return normalizeThrownError(rec.payload);
    }
    const msg =
      typeof rec.message === "string" && rec.message.trim()
        ? rec.message.trim()
        : rec.type === "error"
          ? "Failed to load module resource"
          : "";
    if (msg) {
      const err = new Error(msg);
      if (typeof rec.name === "string" && rec.name.trim()) {
        err.name = rec.name.trim();
      }
      return err;
    }
  }
  const text = typeof error === "string" && error.trim() ? error.trim() : "Unknown error";
  return new Error(text);
}

/** 지연 로딩 JS 모듈 또는 CSS 프리로드 실패 오류인지 판별한다. */
export function isChunkLoadError(err: unknown): boolean {
  if (!err) return false;
  if (
    typeof err === "object" &&
    "__pobChunkLoadError" in err &&
    (err as { __pobChunkLoadError?: unknown }).__pobChunkLoadError === true
  ) {
    return true;
  }
  const combined = extractErrorText(err);
  if (!combined) return false;
  return CHUNK_ERROR_PATTERNS.some((pattern) => pattern.test(combined));
}

function tagAsChunkLoadError(err: unknown): Error {
  const normalized = normalizeThrownError(err);
  if (!isChunkLoadError(normalized)) {
    normalized.name = "ChunkLoadError";
  }
  (normalized as Error & { __pobChunkLoadError?: boolean }).__pobChunkLoadError = true;
  return normalized;
}

/** 수동 새로고침 또는 정상 부팅 확인 시 쿨다운 가드와 진행 플래그를 초기화한다. */
export function clearChunkReloadGuard(): void {
  reloadInProgress = false;
  try {
    window.sessionStorage.removeItem(CHUNK_RELOAD_GUARD_KEY);
  } catch {
    // 프라이빗 모드 등 sessionStorage 접근 불가 환경은 무시한다.
  }
}

/**
 * 앱이 정상 마운트된 뒤 일정 시간이 지나면 이전 리로드 쿨다운 가드를 해제한다.
 * 같은 탭에서 이후 새 배포가 발생해도 자동 복구가 정상 동작하게 유지한다.
 */
export function markHealthyAppBoot(): void {
  if (typeof window === "undefined") return;
  if (healthyBootTimer !== null) {
    window.clearTimeout(healthyBootTimer);
  }
  healthyBootTimer = window.setTimeout(() => {
    healthyBootTimer = null;
    if (!reloadInProgress) {
      clearChunkReloadGuard();
    }
  }, HEALTHY_BOOT_CLEAR_MS);
}

/**
 * 구버전 청크 불일치 시 현재 경로를 1회 자동 새로고침해 최신 번들을 내려받는다.
 * - 동일 문서에서 이미 새로고침이 시작된 경우 true를 반환해 형제 청크가 ErrorBoundary를 깜빡이지 않게 한다.
 * - 동일 경로에서 짧은 시간 내 반복 실패하면 무한 새로고침을 막기 위해 false를 반환한다.
 */
export function triggerChunkReloadOnce(): boolean {
  if (typeof window === "undefined") return false;
  if (reloadInProgress) return true;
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
  reloadInProgress = true;
  window.location.reload();
  return true;
}

/**
 * Vite 동적 청크/CSS 프리로드 실패 이벤트(vite:preloadError)를 관찰한다.
 * 중요: Vite 6의 __vitePreload에서 event.preventDefault()를 호출하면 동적 import가 에러 대신
 * undefined로 resolve되어 .then(m => m.Foo)가 일반 TypeError를 던지고 ErrorBoundary가 오작동한다.
 * 따라서 여기서는 preventDefault()를 절대 호출하지 않고, 최근 프리로드 실패 시각만 기록한 뒤
 * 실제 재시도·새로고침·폴백 제어는 lazyWithRecovery 및 ErrorBoundary가 일관되게 처리한다.
 */
export function installVitePreloadRecovery(): void {
  if (typeof window === "undefined" || preloadListenerInstalled) return;
  preloadListenerInstalled = true;
  window.addEventListener("vite:preloadError", () => {
    recentPreloadErrorAt = Date.now();
  });
}

export interface LazyWithRecoveryOptions {
  /** 일시적 네트워크/컨테이너 재기동 단절 시 전체 리로드 전 짧은 재시도 횟수 (기본 1회) */
  retries?: number;
  /** 재시도 간 대기 시간(ms, 기본 450ms) */
  retryDelayMs?: number;
  /**
   * 청크 로드 실패 시 전체 페이지 1회 자동 새로고침을 수행할지 여부 (기본 true).
   * 툴팁·장식용 3D 캔버스 등 로컬 ErrorBoundary 폴백이 있는 영역은 false로 지정해 입력 유실을 막는다.
   */
  reloadOnFail?: boolean;
}

function waitMs(ms: number): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

/**
 * React.lazy 래퍼:
 * 1) 컨테이너 재기동·일시 네트워크 단절은 짧은 재시도(기본 1회)로 무중단 복구한다.
 * 2) 배포 직후 구버전 청크 404 등이 지속되면 reloadOnFail=true일 때 1회 자동 새로고침한다.
 * 3) beforeunload 취소 등으로 새로고침이 중단돼도 영구 정지하지 않고 제한 시간 후 ChunkLoadError로 탈출한다.
 * 4) reloadOnFail=false이거나 쿨다운 내 재실패 시 ChunkLoadError로 태그해 ErrorBoundary가 정확한 안내를 표시한다.
 */
export function lazyWithRecovery<T extends ComponentType<any>>(
  factory: () => Promise<{ default: T }>,
  options: LazyWithRecoveryOptions = {},
): LazyExoticComponent<T> {
  const retries = Math.max(0, options.retries ?? 1);
  const retryDelayMs = Math.max(0, options.retryDelayMs ?? DEFAULT_TRANSIENT_RETRY_DELAY_MS);
  const reloadOnFail = options.reloadOnFail ?? true;

  return lazy(async () => {
    let lastError: unknown;
    for (let attempt = 0; attempt <= retries; attempt += 1) {
      try {
        const mod = await factory();
        if (!mod || typeof mod !== "object" || !("default" in mod) || !mod.default) {
          throw tagAsChunkLoadError(new Error("Loaded module chunk is missing default export"));
        }
        return mod;
      } catch (err) {
        lastError = err;
        const looksLikeLoadFail = isChunkLoadError(err) || isRecentPreloadFailure();
        if (!looksLikeLoadFail || attempt >= retries) {
          break;
        }
        if (retryDelayMs > 0) {
          await waitMs(retryDelayMs);
        }
      }
    }

    const looksLikeLoadFail = isChunkLoadError(lastError) || isRecentPreloadFailure();
    if (looksLikeLoadFail) {
      const tagged = tagAsChunkLoadError(lastError);
      if (reloadOnFail && triggerChunkReloadOnce()) {
        // 새로고침 중에는 Suspense 로딩 화면을 유지하되, beforeunload 취소·오프라인 시 영구 멈춤을 방지한다.
        await waitMs(RELOAD_STALL_ESCAPE_MS);
        reloadInProgress = false;
      }
      throw tagged;
    }

    throw normalizeThrownError(lastError);
  });
}
