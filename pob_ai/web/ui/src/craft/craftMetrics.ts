/**
 * 크래프팅 매니저(/craft) 프라이버시 안전 배치 사용 통계 비컨.
 * - 연타 제작 시 4초 윈도우 내에서 동일 이벤트를 합산해 단일 POST(/api/craft/{game}/events)로 전송한다.
 * - 자동화 브라우저(navigator.webdriver)에서는 전송하지 않으며, 네트워크 오류 시 제작 UX에 영향을 주지 않는다.
 */
import type { GameId } from "../types";

export type CraftClientMetricEvent =
  | "select_base"
  | "apply"
  | "desecrate_reveal"
  | "autoroll"
  | "montecarlo"
  | "copy_pob"
  | "equip_build";

export interface CraftMetricPayloadItem {
  event: CraftClientMetricEvent;
  baseName?: string;
  toolId?: string;
  count?: number;
}

const FLUSH_DELAY_MS = 4000;
const MAX_BATCH_ITEMS = 20;
const MAX_ITEM_COUNT = 500;

interface PendingBatch {
  items: Map<string, CraftMetricPayloadItem>;
  timer: number | null;
}

const pendingByGame = new Map<GameId, PendingBatch>();
let lifecycleBound = false;

function itemKey(item: CraftMetricPayloadItem): string {
  return `${item.event}|${item.baseName ?? ""}|${item.toolId ?? ""}`;
}

function sendBatch(game: GameId, events: CraftMetricPayloadItem[]): void {
  if (events.length === 0) return;
  if (typeof window === "undefined" || typeof fetch !== "function") return;
  if (typeof navigator !== "undefined" && navigator.webdriver === true) return;

  void fetch(`/api/craft/${game}/events`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-POB-Craft-Event": "1",
    },
    body: JSON.stringify({ events }),
    credentials: "omit",
    referrerPolicy: "no-referrer",
    keepalive: true,
  }).catch(() => {
    // 사용 통계 전송 실패는 크래프팅 화면 동작에 영향을 주지 않는다.
  });
}

/** 대기 중인 크래프팅 통계 배치를 즉시 서버로 전송한다. */
export function flushCraftMetrics(targetGame?: GameId): void {
  const games: GameId[] = targetGame ? [targetGame] : Array.from(pendingByGame.keys());
  for (const game of games) {
    const batch = pendingByGame.get(game);
    if (!batch) continue;
    if (batch.timer !== null && typeof window !== "undefined") {
      window.clearTimeout(batch.timer);
      batch.timer = null;
    }
    if (batch.items.size === 0) continue;
    const all = Array.from(batch.items.values());
    batch.items.clear();
    for (let i = 0; i < all.length; i += MAX_BATCH_ITEMS) {
      sendBatch(game, all.slice(i, i + MAX_BATCH_ITEMS));
    }
  }
}

function ensureLifecycleFlush(): void {
  if (lifecycleBound || typeof window === "undefined") return;
  lifecycleBound = true;
  const onHidden = () => {
    if (document.visibilityState === "hidden") flushCraftMetrics();
  };
  document.addEventListener("visibilitychange", onHidden);
  window.addEventListener("pagehide", () => flushCraftMetrics());
}

/** 크래프팅 인터랙션 이벤트를 배치 큐에 적재하고 일정 간격으로 합산 전송한다. */
export function trackCraftMetric(game: GameId, item: CraftMetricPayloadItem): void {
  if (typeof window === "undefined" || typeof fetch !== "function") return;
  if (typeof navigator !== "undefined" && navigator.webdriver === true) return;
  const delta = Math.max(1, Math.min(MAX_ITEM_COUNT, Math.round(item.count ?? 1)));
  ensureLifecycleFlush();

  let batch = pendingByGame.get(game);
  if (!batch) {
    batch = { items: new Map(), timer: null };
    pendingByGame.set(game, batch);
  }
  const key = itemKey(item);
  const existing = batch.items.get(key);
  if (existing) {
    existing.count = Math.min(MAX_ITEM_COUNT, (existing.count ?? 1) + delta);
  } else {
    const clean: CraftMetricPayloadItem = { event: item.event, count: delta };
    if (item.baseName) clean.baseName = item.baseName;
    if (item.toolId) clean.toolId = item.toolId;
    batch.items.set(key, clean);
  }

  if (batch.items.size >= MAX_BATCH_ITEMS) {
    flushCraftMetrics(game);
    return;
  }
  if (batch.timer === null) {
    batch.timer = window.setTimeout(() => flushCraftMetrics(game), FLUSH_DELAY_MS);
  }
}
