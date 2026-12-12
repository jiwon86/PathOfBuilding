// 홈 검색창이 먼저 그려지고 입력을 받을 수 있게 된 뒤에 성좌 배경(Three.js 청크·WebGL 컨텍스트·셰이더)을 시작한다.
// 첫 프레임을 그린 다음 브라우저가 한가할 때 시작하고, 계속 바쁜 화면에서도 ASTROLABE_IDLE_TIMEOUT_MS 안에는 시작한다.

export interface AstrolabeStartTimers {
  requestAnimationFrame(callback: FrameRequestCallback): number;
  cancelAnimationFrame(handle: number): void;
  requestIdleCallback?(callback: IdleRequestCallback, options?: IdleRequestOptions): number;
  cancelIdleCallback?(handle: number): void;
  setTimeout(handler: () => void, timeout: number): number;
  clearTimeout(handle: number): void;
}

export const ASTROLABE_IDLE_TIMEOUT_MS = 2000;
// requestIdleCallback이 없는 브라우저(Safari)는 첫 프레임 뒤 이만큼 기다렸다가 시작한다.
export const ASTROLABE_NO_IDLE_DELAY_MS = 150;

// start를 예약하고 취소 함수를 돌려준다. 취소하면 start는 불리지 않는다.
export function scheduleAstrolabeStart(
  start: () => void,
  timers: AstrolabeStartTimers = window,
): () => void {
  let cancelled = false;
  let idleHandle: number | null = null;
  let timeoutHandle: number | null = null;
  const run = () => {
    idleHandle = null;
    timeoutHandle = null;
    if (!cancelled) start();
  };
  // requestAnimationFrame은 다음 프레임을 그리기 직전에 불린다. 그 뒤의 유휴 시간은 그 프레임을 그린 다음이다.
  const frameHandle = timers.requestAnimationFrame(() => {
    if (cancelled) return;
    if (typeof timers.requestIdleCallback === "function") {
      idleHandle = timers.requestIdleCallback(run, { timeout: ASTROLABE_IDLE_TIMEOUT_MS });
    } else {
      timeoutHandle = timers.setTimeout(run, ASTROLABE_NO_IDLE_DELAY_MS);
    }
  });
  return () => {
    cancelled = true;
    timers.cancelAnimationFrame(frameHandle);
    if (idleHandle !== null) timers.cancelIdleCallback?.(idleHandle);
    if (timeoutHandle !== null) timers.clearTimeout(timeoutHandle);
  };
}
