// 우측 도킹 패널(가이드 열람·작성 및 씬 코파일럿 공용) 마우스 드래그 너비 조절 훅

import { useCallback, useEffect, useState } from "react";

const DEFAULT_STORAGE_KEY = "pob_guide_drawer_width_v1";
const DEFAULT_WIDTH = 456;
const DEFAULT_WIDE_WIDTH = 760;
const DEFAULT_MIN_WIDTH = 320;
const DEFAULT_WIDE_THRESHOLD = 620;

export interface DrawerWidthOptions {
  storageKey?: string;
  defaultWidth?: number;
  wideWidth?: number;
  minWidth?: number;
  wideThreshold?: number;
}

function maxDrawerWidth(minWidth: number): number {
  if (typeof window === "undefined") return 960;
  return Math.max(minWidth, Math.min(1080, Math.floor(window.innerWidth * 0.72)));
}

function clampWidth(px: number, minWidth: number): number {
  return Math.round(Math.max(minWidth, Math.min(maxDrawerWidth(minWidth), px)));
}

function loadSavedWidth(storageKey: string, defaultWidth: number, minWidth: number): number {
  try {
    const raw = window.localStorage.getItem(storageKey);
    if (!raw) return defaultWidth;
    const parsed = Number(raw);
    if (Number.isFinite(parsed) && parsed >= minWidth) {
      return clampWidth(parsed, minWidth);
    }
  } catch {
    // storage unavailable
  }
  return defaultWidth;
}

export function useGuideDrawerWidth(options?: DrawerWidthOptions) {
  const storageKey = options?.storageKey ?? DEFAULT_STORAGE_KEY;
  const defaultWidth = options?.defaultWidth ?? DEFAULT_WIDTH;
  const wideWidth = options?.wideWidth ?? DEFAULT_WIDE_WIDTH;
  const minWidth = options?.minWidth ?? DEFAULT_MIN_WIDTH;
  const wideThreshold = options?.wideThreshold ?? DEFAULT_WIDE_THRESHOLD;

  const [width, setWidth] = useState<number>(() =>
    loadSavedWidth(storageKey, defaultWidth, minWidth),
  );
  const [dragging, setDragging] = useState(false);

  const persistWidth = useCallback(
    (next: number) => {
      const clamped = clampWidth(next, minWidth);
      setWidth(clamped);
      try {
        window.localStorage.setItem(storageKey, String(clamped));
      } catch {
        // ignore storage errors
      }
    },
    [storageKey, minWidth],
  );

  // 뷰포트 리사이즈 시 패널이 화면을 넘지 않게 보정
  useEffect(() => {
    const onResize = () => {
      setWidth((prev) => clampWidth(prev, minWidth));
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [minWidth]);

  const handleResizePointerDown = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (e.button !== 0) return;
      e.preventDefault();
      const startX = e.clientX;
      const startWidth = width;
      setDragging(true);
      document.body.style.userSelect = "none";
      document.body.style.cursor = "col-resize";

      let latestWidth = startWidth;
      const onMove = (ev: PointerEvent) => {
        // 우측 패널이므로 왼쪽으로 드래그할수록 너비가 넓어진다.
        const delta = startX - ev.clientX;
        latestWidth = clampWidth(startWidth + delta, minWidth);
        setWidth(latestWidth);
      };
      const onUp = () => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        window.removeEventListener("pointercancel", onUp);
        document.body.style.userSelect = "";
        document.body.style.cursor = "";
        setDragging(false);
        persistWidth(latestWidth);
      };
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
      window.addEventListener("pointercancel", onUp);
    },
    [width, minWidth, persistWidth],
  );

  const isWide = width >= wideThreshold;
  const toggleWide = useCallback(() => {
    persistWidth(isWide ? defaultWidth : wideWidth);
  }, [isWide, defaultWidth, wideWidth, persistWidth]);

  const resetWidth = useCallback(() => {
    persistWidth(defaultWidth);
  }, [defaultWidth, persistWidth]);

  return {
    width,
    dragging,
    isWide,
    toggleWide,
    resetWidth,
    handleResizePointerDown,
  };
}
