import type { WorkspaceTabId } from "../sessionStorage";
import { canReportMetrics, postMetric } from "./pageMetrics.ts";

const IDLE_MS = 30_000;
const FLUSH_MS = 15_000;
const INPUT_EVENTS = ["pointerdown", "pointermove", "keydown", "wheel"] as const;
type Screen = WorkspaceTabId | "site";
type Batch = Partial<Record<Screen, { views: number; activeMs: number }>>;

/** One meter per mounted public app. Only counts and elapsed time leave the browser. */
export function createEngagementMeter() {
  let screen: Screen = "site";
  let build: string | null = null;
  let pendingView = false;
  let batch: Batch = {};
  let views = 0;
  let accountedUntil = 0;
  let activeUntil = 0;
  let timer: number | null = null;

  const now = () => Math.floor(performance.now());
  const counters = () => (batch[screen] ??= { views: 0, activeMs: 0 });

  function settle(time: number) {
    const elapsed = Math.min(time, activeUntil) - accountedUntil;
    if (elapsed > 0) counters().activeMs += elapsed;
    accountedUntil = time;
  }

  function schedule() {
    if (timer === null) timer = window.setTimeout(flush, FLUSH_MS);
  }

  function flush(pause = false) {
    if (timer !== null) window.clearTimeout(timer);
    timer = null;
    const time = now();
    settle(time);
    if (pause) activeUntil = 0;
    if (Object.keys(batch).length) {
      postMetric("engagement", batch);
      batch = {};
      views = 0;
    }
    if (activeUntil > time) schedule();
  }

  function input(event: Event) {
    if (!event.isTrusted || document.hidden) return;
    const time = now();
    // Pointer movement on the passive tree can occur on every frame.
    if (event.type === "pointermove" && activeUntil - time > IDLE_MS - 500) return;
    if (!document.hasFocus()) return;
    if (time >= activeUntil) settle(time);
    activeUntil = time + IDLE_MS;
    schedule();
  }

  function countVisibleTab() {
    if (!pendingView || document.hidden) return;
    pendingView = false;
    counters().views++;
    if (++views >= 120) flush();
    else schedule();
  }

  function showWorkspace(sessionId: string | null, tab: WorkspaceTabId) {
    if (!canReportMetrics()) return;
    const next = sessionId === null ? "site" : tab;
    // Use the session ID only to distinguish two builds opened on the same tab.
    if (build === sessionId && screen === next) return;
    settle(now());
    build = sessionId;
    screen = next;
    pendingView = next !== "site";
    countVisibleTab();
  }

  function listen() {
    if (!canReportMetrics()) return;
    const pause = () => flush(true);
    const onVisibility = () => document.hidden ? pause() : countVisibleTab();
    for (const type of INPUT_EVENTS) {
      window.addEventListener(type, input, { capture: true, passive: true });
    }
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("blur", pause);
    window.addEventListener("pagehide", pause);
    return () => {
      for (const type of INPUT_EVENTS) window.removeEventListener(type, input, true);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("blur", pause);
      window.removeEventListener("pagehide", pause);
      pause();
    };
  }

  return { listen, showWorkspace };
}
