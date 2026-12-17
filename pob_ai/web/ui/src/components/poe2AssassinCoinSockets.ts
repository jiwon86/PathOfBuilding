// PoE 2 1.0 어쌔신 전직 '프로스페로의 칼날(1053)' 하단 공식 동전 소켓 2칸 기하 · 상태 해석 · 캔버스 렌더러
// 클라이언트 GGPK 4K 텍스처(AssassinCoinPassiveSkillScreenJewelSocket* + SocketedShadowProsperosCoin1/2)를 사용한다.

import type { ItemSummary, SlotEntry, TreeLayoutNode } from "../types.ts";

export interface CoinSpriteCellRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export const PROSPEROS_BLADE_NODE_ID = 1053;
export const COIN_SOCKET_SHEET_CELL = 216;
export const COIN_SOCKET_WORLD_SIZE = 150;
export const COIN_SOCKET_RADIUS = COIN_SOCKET_WORLD_SIZE / 2;

export type CoinSocketSpriteKey = "normal" | "canallocate" | "active" | "coin1" | "coin2";

const SPRITE_ORDER: readonly CoinSocketSpriteKey[] = [
  "normal",
  "canallocate",
  "active",
  "coin1",
  "coin2",
] as const;

export const COIN_SOCKET_SPRITES: Record<CoinSocketSpriteKey, CoinSpriteCellRect> =
  SPRITE_ORDER.reduce(
    (acc, key, idx) => {
      acc[key] = {
        x: idx * COIN_SOCKET_SHEET_CELL,
        y: 0,
        w: COIN_SOCKET_SHEET_CELL,
        h: COIN_SOCKET_SHEET_CELL,
      };
      return acc;
    },
    {} as Record<CoinSocketSpriteKey, CoinSpriteCellRect>,
  );

export const COIN_SOCKET_SHEET_SIZE = {
  w: SPRITE_ORDER.length * COIN_SOCKET_SHEET_CELL,
  h: COIN_SOCKET_SHEET_CELL,
} as const;

export interface CoinSocketSlotDef {
  index: 1 | 2;
  slotName: "Prospero's Coin 1" | "Prospero's Coin 2";
  /** 프로스페로의 칼날(1053) 중심 기준 인게임 월드 X 오프셋 */
  dx: number;
  /** 프로스페로의 칼날(1053) 중심 기준 인게임 월드 Y 오프셋 */
  dy: number;
}

export const COIN_SOCKET_SLOTS: readonly CoinSocketSlotDef[] = [
  {
    index: 1,
    slotName: "Prospero's Coin 1",
    dx: -82,
    dy: 162,
  },
  {
    index: 2,
    slotName: "Prospero's Coin 2",
    dx: 82,
    dy: 162,
  },
] as const;

export interface AssassinCoinSocketPlacement {
  key: string;
  slotIndex: 1 | 2;
  slotName: "Prospero's Coin 1" | "Prospero's Coin 2";
  anchorNodeId: number;
  wx: number;
  wy: number;
  radius: number;
  isCenterCopy: boolean;
}

export interface CoinSocketVisualState {
  unlocked: boolean;
  hasItem: boolean;
  frameKey: "normal" | "canallocate" | "active";
  coinKey: "coin1" | "coin2" | null;
  dimmed: boolean;
}

export interface DrawAssassinCoinSocketsOptions {
  toScreenX: (wx: number) => number;
  toScreenY: (wy: number) => number;
  zoom: number;
  viewW: number;
  viewH: number;
  prosperoAllocated: boolean;
  slotByName?: ReadonlyMap<string, SlotEntry>;
  hoveredKey?: string | null;
  selectedKey?: string | null;
  hoveredSlotName?: string | null;
  selectedSlotName?: string | null;
  alpha?: number;
}

/**
 * 슬롯 엔트리가 프로스페로의 동전 1/2인지 식별한다(구버전 세션 폴백 포함).
 */
export function isProsperoCoinSlotEntry(slot?: SlotEntry | null): boolean {
  return Boolean(slot && (slot.kind === "coin" || slot.name.startsWith("Prospero's Coin")));
}

/**
 * 트리 노드 목록에서 '프로스페로의 칼날(1053)'을 찾아 인게임과 동일한 하단 2칸 소켓 좌표를 계산한다.
 */
export function computeAssassinCoinSocketPlacements(
  nodes: readonly Pick<TreeLayoutNode, "id" | "x" | "y">[],
  isCenterCopy = false,
): AssassinCoinSocketPlacement[] {
  const anchor = nodes.find((n) => n.id === PROSPEROS_BLADE_NODE_ID);
  if (!anchor) return [];
  const copyTag = isCenterCopy ? "center" : "main";
  return COIN_SOCKET_SLOTS.map((slotDef) => ({
    key: `${copyTag}:${slotDef.slotName}`,
    slotIndex: slotDef.index,
    slotName: slotDef.slotName,
    anchorNodeId: PROSPEROS_BLADE_NODE_ID,
    wx: anchor.x + slotDef.dx,
    wy: anchor.y + slotDef.dy,
    radius: COIN_SOCKET_RADIUS,
    isCenterCopy,
  }));
}

/**
 * 장착된 동전 아이템 메타데이터와 슬롯 번호로부터 공식 동전 아트워크 면(coin1 왕관 / coin2 초상)을 고른다.
 */
export function resolveCoinFaceSprite(
  slotIndex: 1 | 2,
  item?: Pick<ItemSummary, "iconUrl" | "baseName" | "name"> | null,
): "coin1" | "coin2" {
  const icon = item?.iconUrl?.toLowerCase() ?? "";
  const base = item?.baseName?.toLowerCase() ?? "";
  const name = item?.name?.toLowerCase() ?? "";
  if (icon.includes("coin2") || base.includes("#2") || name.includes("#2")) {
    return "coin2";
  }
  if (icon.includes("coin1") || base.includes("#1") || name.includes("#1")) {
    return "coin1";
  }
  return slotIndex === 2 ? "coin2" : "coin1";
}

/**
 * '프로스페로의 칼날' 할당 여부와 슬롯 상태를 바탕으로 프레임·동전·감광 여부를 계산한다.
 */
export function resolveCoinSocketVisualState(
  slotIndex: 1 | 2,
  prosperoAllocated: boolean,
  slot?: SlotEntry | null,
): CoinSocketVisualState {
  const hasItem = Boolean(slot?.item);
  const unlocked = Boolean(prosperoAllocated || slot?.active);
  if (hasItem && unlocked) {
    return {
      unlocked: true,
      hasItem: true,
      frameKey: "active",
      coinKey: resolveCoinFaceSprite(slotIndex, slot?.item),
      dimmed: false,
    };
  }
  if (hasItem) {
    return {
      unlocked: false,
      hasItem: true,
      frameKey: "normal",
      coinKey: resolveCoinFaceSprite(slotIndex, slot?.item),
      dimmed: true,
    };
  }
  return {
    unlocked,
    hasItem: false,
    frameKey: unlocked ? "canallocate" : "normal",
    coinKey: null,
    dimmed: false,
  };
}

/**
 * 월드 좌표(wx, wy)에서 가장 가까운 어쌔신 동전 소켓을 히트 판정한다.
 */
export function hitTestAssassinCoinSocket(
  placements: readonly AssassinCoinSocketPlacement[],
  wx: number,
  wy: number,
  zoom: number,
  touchBoost = false,
): AssassinCoinSocketPlacement | null {
  const minWorldR = (touchBoost ? 22 : 14) / Math.max(zoom, 0.005);
  let best: AssassinCoinSocketPlacement | null = null;
  let bestD2 = Infinity;
  for (let i = 0; i < placements.length; i++) {
    const p = placements[i];
    const hitR = Math.max(p.radius * 1.04, minWorldR);
    const dx = p.wx - wx;
    if (dx > hitR || dx < -hitR) continue;
    const dy = p.wy - wy;
    if (dy > hitR || dy < -hitR) continue;
    const d2 = dx * dx + dy * dy;
    if (d2 <= hitR * hitR && d2 < bestD2) {
      bestD2 = d2;
      best = p;
    }
  }
  return best;
}

/**
 * 캔버스 위에 프로스페로의 동전 소켓 프레임·장착 동전·호버/선택 강조 링을 그린다.
 */
export function drawAssassinCoinSockets(
  ctx: CanvasRenderingContext2D,
  placements: readonly AssassinCoinSocketPlacement[],
  sheet: HTMLImageElement | null,
  opts: DrawAssassinCoinSocketsOptions,
): void {
  if (placements.length === 0) return;
  const sheetLoaded = Boolean(sheet && sheet.complete && sheet.naturalWidth > 0);
  const drawSize = COIN_SOCKET_WORLD_SIZE * opts.zoom;
  const half = drawSize / 2;
  const baseAlpha = opts.alpha ?? 1;

  for (let i = 0; i < placements.length; i++) {
    const p = placements[i];
    const sx = opts.toScreenX(p.wx);
    const sy = opts.toScreenY(p.wy);
    if (
      sx + half < -40 ||
      sx - half > opts.viewW + 40 ||
      sy + half < -40 ||
      sy - half > opts.viewH + 40
    ) {
      continue;
    }

    const slot = opts.slotByName?.get(p.slotName) ?? null;
    const visual = resolveCoinSocketVisualState(p.slotIndex, opts.prosperoAllocated, slot);
    const isHighlighted =
      opts.hoveredKey === p.key ||
      opts.selectedKey === p.key ||
      opts.hoveredSlotName === p.slotName ||
      opts.selectedSlotName === p.slotName;

    if (drawSize < 6.5) {
      ctx.save();
      ctx.globalAlpha = baseAlpha;
      ctx.beginPath();
      ctx.arc(sx, sy, Math.max(2.4, drawSize * 0.45), 0, Math.PI * 2);
      ctx.fillStyle = visual.hasItem
        ? visual.dimmed
          ? "#6f5d38"
          : "#d9b061"
        : "rgba(18, 22, 30, 0.88)";
      ctx.fill();
      ctx.strokeStyle = visual.hasItem
        ? "#ffe6a6"
        : visual.unlocked
          ? "#6b88b8"
          : "rgba(148, 163, 184, 0.62)";
      ctx.lineWidth = isHighlighted ? 1.5 : 0.9;
      ctx.stroke();
      ctx.restore();
      continue;
    }

    ctx.save();
    ctx.globalAlpha = baseAlpha;

    if (sheetLoaded && sheet) {
      const fRect = COIN_SOCKET_SPRITES[visual.frameKey];
      ctx.drawImage(
        sheet,
        fRect.x,
        fRect.y,
        fRect.w,
        fRect.h,
        sx - half,
        sy - half,
        drawSize,
        drawSize,
      );

      if (visual.coinKey) {
        const cRect = COIN_SOCKET_SPRITES[visual.coinKey];
        ctx.drawImage(
          sheet,
          cRect.x,
          cRect.y,
          cRect.w,
          cRect.h,
          sx - half,
          sy - half,
          drawSize,
          drawSize,
        );
        if (visual.dimmed) {
          ctx.beginPath();
          ctx.arc(sx, sy, drawSize * 0.31, 0, Math.PI * 2);
          ctx.fillStyle = "rgba(8, 10, 16, 0.56)";
          ctx.fill();
        }
      }
    } else {
      ctx.beginPath();
      ctx.arc(sx, sy, drawSize * 0.46, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(16, 15, 20, 0.92)";
      ctx.fill();
      ctx.strokeStyle = visual.unlocked ? "#6b88b8" : "#5e6775";
      ctx.lineWidth = Math.max(1.5, drawSize * 0.045);
      ctx.stroke();
      if (visual.hasItem) {
        ctx.beginPath();
        ctx.arc(sx, sy, drawSize * 0.3, 0, Math.PI * 2);
        ctx.fillStyle = visual.dimmed ? "#846f43" : "#d9b061";
        ctx.fill();
      }
    }

    if (isHighlighted) {
      ctx.beginPath();
      ctx.arc(sx, sy, drawSize * 0.48, 0, Math.PI * 2);
      ctx.strokeStyle = visual.unlocked ? "#f7dc94" : "rgba(186, 202, 228, 0.85)";
      ctx.lineWidth = Math.max(1.6, drawSize * 0.048);
      ctx.stroke();
    }

    ctx.restore();
  }
}
