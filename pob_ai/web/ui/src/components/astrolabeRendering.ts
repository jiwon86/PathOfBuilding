// 키스톤과 간선은 4K까지 원본 해상도로 유지하고 성운만 작은 텍스처에서 계산한다.
const MAX_CANVAS_PIXELS = 3840 * 2160;
const MAX_PIXEL_RATIO = 2;
const NEBULA_MAX_WIDTH = 960;

export function computeRenderPixelRatio(width: number, height: number, devicePixelRatio: number): number {
  const dprCap = Math.min(devicePixelRatio || 1, MAX_PIXEL_RATIO);
  const pixelBudgetRatio = Math.sqrt(MAX_CANVAS_PIXELS / Math.max(width * height, 1));
  return Math.max(0.5, Math.min(dprCap, pixelBudgetRatio));
}

export function computeNebulaSize(width: number, height: number): { nebW: number; nebH: number } {
  const nebW = Math.max(160, Math.min(NEBULA_MAX_WIDTH, Math.round(width * 0.5)));
  const nebH = Math.max(90, Math.round(nebW * (height / Math.max(width, 1))));
  return { nebW, nebH };
}

// rAF 타임스탬프의 반올림과 작은 변동으로 정시 프레임이 빠지지 않게 한다.
const FRAME_TOLERANCE_MS = 2;

export function createFrameSchedule(fps: number) {
  const intervalMs = 1000 / fps;
  let nextMs: number | null = null;

  return {
    reset() {
      nextMs = null;
    },
    shouldRender(nowMs: number): boolean {
      nextMs ??= nowMs;
      const elapsedMs = nowMs + FRAME_TOLERANCE_MS - nextMs;
      if (elapsedMs < 0) return false;

      // 실제 렌더 시각 대신 예정 시각에서 전진하고, 이미 놓친 프레임은 건너뛴다.
      nextMs += (Math.floor(elapsedMs / intervalMs) + 1) * intervalMs;
      return true;
    },
  };
}
