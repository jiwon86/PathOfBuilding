// 앵커(부모 툴팁·팝오버)와 겹치지 않도록 4방향(오른쪽 → 왼쪽 → 아래 → 위) 우선으로 툴팁 좌표를 계산한다.

export interface RectLike {
  left: number;
  top: number;
  right: number;
  bottom: number;
  width: number;
  height: number;
}

export interface BoxSize {
  width: number;
  height: number;
}

export interface ViewportSize {
  width: number;
  height: number;
}

export interface ComputedTooltipPos {
  left: number;
  top: number;
  placement: "right" | "left" | "bottom" | "top" | "fallback";
  maxWidth?: number;
  maxHeight?: number;
}

function clamp(val: number, min: number, max: number): number {
  return Math.max(min, Math.min(val, max));
}

export function computeNonOverlappingTooltipPos(
  anchor: RectLike,
  box: BoxSize,
  viewport: ViewportSize,
  gap = 10,
  pad = 10,
): ComputedTooltipPos {
  const maxFullH = Math.max(160, Math.floor(viewport.height - pad * 2));
  const maxFullW = Math.max(200, Math.floor(viewport.width - pad * 2));
  const clampedH = Math.min(box.height, maxFullH);
  const clampedW = Math.min(box.width, maxFullW);
  const needsHeightCap = box.height > maxFullH;
  const needsWidthCap = box.width > maxFullW;

  const rightLeft = anchor.right + gap;
  if (rightLeft + box.width <= viewport.width - pad) {
    return {
      left: Math.round(rightLeft),
      top: Math.round(clamp(anchor.top, pad, Math.max(pad, viewport.height - clampedH - pad))),
      placement: "right",
      ...(needsHeightCap ? { maxHeight: maxFullH } : {}),
    };
  }

  const leftLeft = anchor.left - gap - box.width;
  if (leftLeft >= pad) {
    return {
      left: Math.round(leftLeft),
      top: Math.round(clamp(anchor.top, pad, Math.max(pad, viewport.height - clampedH - pad))),
      placement: "left",
      ...(needsHeightCap ? { maxHeight: maxFullH } : {}),
    };
  }

  const centeredLeft = clamp(
    anchor.left + (anchor.width - clampedW) / 2,
    pad,
    Math.max(pad, viewport.width - clampedW - pad),
  );

  const bottomTop = anchor.bottom + gap;
  if (bottomTop + box.height <= viewport.height - pad) {
    return {
      left: Math.round(centeredLeft),
      top: Math.round(bottomTop),
      placement: "bottom",
      ...(needsWidthCap ? { maxWidth: maxFullW } : {}),
    };
  }

  const topTop = anchor.top - gap - box.height;
  if (topTop >= pad) {
    return {
      left: Math.round(centeredLeft),
      top: Math.round(topTop),
      placement: "top",
      ...(needsWidthCap ? { maxWidth: maxFullW } : {}),
    };
  }

  // 4방향 모두 원본 크기로 들어가지 않을 때는 여유가 충분한 측의 maxWidth/maxHeight를 제한해 부모 앵커를 가리지 않는다.
  const availRight = Math.floor(viewport.width - pad - (anchor.right + gap));
  const availLeft = Math.floor(anchor.left - gap - pad);
  const bestHoriz = Math.max(availRight, availLeft);

  if (bestHoriz >= 260) {
    const useRight = availRight >= availLeft;
    const maxWidth = Math.min(box.width, bestHoriz);
    return {
      left: Math.round(useRight ? anchor.right + gap : anchor.left - gap - maxWidth),
      top: Math.round(clamp(anchor.top, pad, Math.max(pad, viewport.height - clampedH - pad))),
      placement: useRight ? "right" : "left",
      maxWidth,
      ...(needsHeightCap ? { maxHeight: maxFullH } : {}),
    };
  }

  const availBottom = Math.floor(viewport.height - pad - (anchor.bottom + gap));
  const availTop = Math.floor(anchor.top - gap - pad);
  const bestVert = Math.max(availBottom, availTop);

  if (bestVert >= 160) {
    const useBottom = availBottom >= availTop;
    const maxHeight = Math.min(box.height, bestVert);
    return {
      left: Math.round(centeredLeft),
      top: Math.round(useBottom ? anchor.bottom + gap : anchor.top - gap - maxHeight),
      placement: useBottom ? "bottom" : "top",
      maxHeight,
      ...(needsWidthCap ? { maxWidth: maxFullW } : {}),
    };
  }

  return {
    left: Math.round(clamp(rightLeft, pad, Math.max(pad, viewport.width - clampedW - pad))),
    top: Math.round(clamp(anchor.top, pad, Math.max(pad, viewport.height - clampedH - pad))),
    placement: "fallback",
    ...(needsWidthCap ? { maxWidth: maxFullW } : {}),
    ...(needsHeightCap ? { maxHeight: maxFullH } : {}),
  };
}
