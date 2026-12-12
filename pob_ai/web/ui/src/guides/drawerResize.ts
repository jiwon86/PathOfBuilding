// 우측 도킹 가이드 패널(열람·작성 공용) 마우스 드래그 너비 조절 훅

import { useCallback, useEffect, useState } from "react";

const STORAGE_KEY = "pob_guide_drawer_width_v1";
const DEFAULT_WIDTH = 456;
const WIDE_WIDTH = 760;
const MIN_WIDTH = 320;

function maxDrawerWidth(): number {
  if (typeof window === "undefined") return 960;
  return Math.max(MIN_WIDTH, Math.min(1080, Math.floor(window.innerWidth * 0.72)));
}

function clampWidth(px: number): number {
  return Math.round(Math.max(MIN_WIDTH, Math.min(maxDrawerWidth(), px)));
}

function loadSavedWidth(): number {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_WIDTH;
    const parsed = Number(raw);
    if (Number.isFinite(parsed) && parsed >= MIN_WIDTH) {
      return clampWidth(parsed);
    }
  } catch {
    // storage unavailable
  }
  return DEFAULT_WIDTH;
}

export function useGuideDrawerWidth() {
  const [width, setWidth] = useState<number>(() => loadSavedWidth());
  const [dragging, setDragging] = useState(false);

  const persistWidth = useCallback((next: number) => {
    const clamped = clampWidth(next);
    setWidth(clamped);
    try {
      window.localStorage.setItem(STORAGE_KEY, String(clamped));
    } catch {
      // ignore storage errors
    }
  }, []);

  // 뷰포트 리사이즈 시 패널이 화면을 넘지 않게 보정
  useEffect(() => {
    const onResize = () => {
      setWidth((prev) => clampWidth(prev));
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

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
        latestWidth = clampWidth(startWidth + delta);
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
    [width, persistWidth],
  );

  const isWide = width >= 620;
  const toggleWide = useCallback(() => {
    persistWidth(isWide ? DEFAULT_WIDTH : WIDE_WIDTH);
  }, [isWide, persistWidth]);

  const resetWidth = useCallback(() => {
    persistWidth(DEFAULT_WIDTH);
  }, [persistWidth]);

  return {
    width,
    dragging,
    isWide,
    toggleWide,
    resetWidth,
    handleResizePointerDown,
  };
}
