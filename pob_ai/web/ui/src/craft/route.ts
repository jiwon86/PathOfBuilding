// 인게임형 크래프팅 시뮬레이터(/craft) 경로 판별·생성 유틸리티.
import type { GameId } from "../types";

export const CRAFT_ROUTE_PATH = "/craft";

export function isCraftPath(pathname: string): boolean {
  const clean = pathname.replace(/\/+$/, "") || "/";
  return clean === CRAFT_ROUTE_PATH || clean.startsWith(`${CRAFT_ROUTE_PATH}/`);
}

export interface CraftRouteOptions {
  game?: GameId;
  slot?: string;
  base?: string;
  ilvl?: number;
}

export function craftPath(opts?: CraftRouteOptions): string {
  if (!opts) return CRAFT_ROUTE_PATH;
  const qs = new URLSearchParams();
  if (opts.game && opts.game !== "poe2") qs.set("game", opts.game);
  if (opts.slot) qs.set("slot", opts.slot);
  if (opts.base) qs.set("base", opts.base);
  if (opts.ilvl && Number.isFinite(opts.ilvl)) qs.set("ilvl", String(Math.round(opts.ilvl)));
  const q = qs.toString();
  return q ? `${CRAFT_ROUTE_PATH}?${q}` : CRAFT_ROUTE_PATH;
}
