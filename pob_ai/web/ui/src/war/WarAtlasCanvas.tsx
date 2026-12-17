// PoE 2 Conquerors of Wraeclast 2D 다크 판타지 아틀라스 전황 맵 Canvas 엔진
// - DPR 상한(2x) + 유휴 시 온디맨드 렌더, 공성전(UnderAttack)/플립 파동/카메라 이동 시에만 경량 RAF 구동
// - 세력 영역 워시, 전선 교전선, 군주 성좌 아크, 계층형 성채(대요새·요새·전초기지·미점령), 방어 게이지 아크 렌더링

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Crosshair,
  Eye,
  Flame,
  Layers,
  Map as MapIcon,
  Maximize2,
  Minus,
  Plus,
  Swords,
  Tag,
} from "lucide-react";
import type { LocaleId } from "../locales/registry";
import type { WarCastle, WarFaction, WarWatchlist } from "./types";
import { warFactionLabel, warText } from "./warI18n";
// PoE 2 공식 클라이언트에서 추출한 인게임 정복전 지도·성채·왕관·공성 스프라이트
import terrainMapUrl from "../assets/war/war-atlas-terrain.webp";
import compassRoseUrl from "../assets/war/compass-rose.webp";
import cornerDecorUrl from "../assets/war/corner-decor.webp";
import nodeFrameNormalUrl from "../assets/war/node-frame-normal.webp";
import nodeFrameCitadelUrl from "../assets/war/node-frame-citadel.webp";
import nodeShieldBgUrl from "../assets/war/node-shield-bg.webp";
import crownEzomyteUrl from "../assets/war/crown-ezomyte.webp";
import crownMarakethUrl from "../assets/war/crown-maraketh.webp";
import crownKaruiUrl from "../assets/war/crown-karui.webp";
import castleEmblemUrl from "../assets/war/castle-emblem.webp";
import siegeBadgeUrl from "../assets/war/siege-badge.webp";

type WarSpriteKey =
  | "terrain"
  | "compass"
  | "frameNormal"
  | "frameCitadel"
  | "shieldBg"
  | "crownEzomyte"
  | "crownMaraketh"
  | "crownKarui"
  | "castleEmblem"
  | "siegeBadge";

const WAR_SPRITE_URLS: Record<WarSpriteKey, string> = {
  terrain: terrainMapUrl,
  compass: compassRoseUrl,
  frameNormal: nodeFrameNormalUrl,
  frameCitadel: nodeFrameCitadelUrl,
  shieldBg: nodeShieldBgUrl,
  crownEzomyte: crownEzomyteUrl,
  crownMaraketh: crownMarakethUrl,
  crownKarui: crownKaruiUrl,
  castleEmblem: castleEmblemUrl,
  siegeBadge: siegeBadgeUrl,
};

export interface WarAtlasCanvasProps {
  lang: LocaleId;
  castles: readonly WarCastle[];
  bounds: { minX: number; maxX: number; minY: number; maxY: number };
  selectedCastleIndex: number | null;
  highlightedAccount: string | null;
  factionFilter: WarFaction | null;
  watchlist: WarWatchlist;
  flippedIndices?: ReadonlySet<number>;
  focusRequest?: { castleIndex?: number | null; account?: string | null; nonce: number } | null;
  onSelectCastle: (index: number) => void;
  onSelectEmpty?: () => void;
}

interface FactionPalette {
  core: string;
  bright: string;
  deep: string;
  glow: string;
  wash: string;
  edge: string;
}

const FACTION_PALETTE: Record<WarFaction, FactionPalette> = {
  Ezomyte: {
    core: "#14b8a6",
    bright: "#5eead4",
    deep: "#083c36",
    glow: "rgba(20, 184, 166, 0.42)",
    wash: "rgba(16, 185, 129, 0.13)",
    edge: "rgba(45, 212, 191, 0.28)",
  },
  Maraketh: {
    core: "#f59e0b",
    bright: "#fde68a",
    deep: "#592d06",
    glow: "rgba(245, 158, 11, 0.44)",
    wash: "rgba(245, 158, 11, 0.13)",
    edge: "rgba(251, 191, 36, 0.28)",
  },
  Karui: {
    core: "#ef4444",
    bright: "#fca5a5",
    deep: "#5c1111",
    glow: "rgba(239, 68, 68, 0.46)",
    wash: "rgba(239, 68, 68, 0.14)",
    edge: "rgba(248, 113, 113, 0.30)",
  },
  Neutral: {
    core: "#64748b",
    bright: "#cbd5e1",
    deep: "#171f2e",
    glow: "rgba(148, 163, 184, 0.24)",
    wash: "rgba(100, 116, 139, 0.06)",
    edge: "rgba(148, 163, 184, 0.2)",
  },
};

interface CameraState {
  cx: number;
  cy: number;
  scale: number;
}

interface HoverState {
  castle: WarCastle;
  x: number;
  y: number;
}

const MIN_SCALE = 0.55;
const MAX_SCALE = 5.5;
const FLIP_RIPPLE_MS = 950;

/** 사령관 수에 따라 성채 시각 반지름을 계층적으로 산출한다. */
function castleVisualRadius(castle: WarCastle): number {
  if (castle.isNeutral) return 9.5;
  const cmd = Math.max(0, castle.commanders);
  if (cmd >= 1000) return 18.5;
  if (cmd >= 400) return 15.5;
  if (cmd >= 120) return 13.0;
  if (cmd >= 40) return 11.2;
  return 9.8;
}

/** 다각형 경로를 그린다(요새 팔각형·육각형·마름모 표현용). */
function tracePolygon(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  radius: number,
  sides: number,
  rotation: number,
) {
  ctx.beginPath();
  for (let i = 0; i < sides; i += 1) {
    const angle = rotation + (i * Math.PI * 2) / sides;
    const px = x + Math.cos(angle) * radius;
    const py = y + Math.sin(angle) * radius;
    if (i === 0) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  }
  ctx.closePath();
}

export const WarAtlasCanvas: React.FC<WarAtlasCanvasProps> = ({
  lang,
  castles,
  bounds,
  selectedCastleIndex,
  highlightedAccount,
  factionFilter,
  watchlist,
  flippedIndices,
  focusRequest,
  onSelectCastle,
  onSelectEmpty,
}) => {
  const txt = useMemo(() => warText(lang), [lang]);
  const shellRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const [size, setSize] = useState({ width: 900, height: 600 });
  const [dragging, setDragging] = useState(false);
  const [hovered, setHovered] = useState<HoverState | null>(null);

  // 시각 레이어 토글 (인게임 지형 배경·세력 영역·전선·라벨)
  const [showTerrain, setShowTerrain] = useState(true);
  const [showTerritory, setShowTerritory] = useState(true);
  const [showFrontlines, setShowFrontlines] = useState(true);
  const [showLabels, setShowLabels] = useState(true);

  // 공식 PoE 2 인게임 스프라이트 사전 로드 (디코드 완료 즉시 캔버스 재렌더)
  const spritesRef = useRef<Partial<Record<WarSpriteKey, HTMLImageElement>>>({});
  const [spriteEpoch, setSpriteEpoch] = useState(0);

  useEffect(() => {
    let alive = true;
    for (const [key, url] of Object.entries(WAR_SPRITE_URLS) as Array<[WarSpriteKey, string]>) {
      if (spritesRef.current[key]) continue;
      const img = new Image();
      img.decoding = "async";
      img.onload = () => {
        if (!alive) return;
        spritesRef.current[key] = img;
        setSpriteEpoch((n) => n + 1);
      };
      img.src = url;
    }
    return () => {
      alive = false;
    };
  }, []);

  const watchCastleSet = useMemo(() => new Set(watchlist.castles), [watchlist.castles]);
  const watchAccountSet = useMemo(
    () => new Set(watchlist.accounts.map((a) => a.toLowerCase())),
    [watchlist.accounts],
  );
  const highlightedAccountKey = highlightedAccount ? highlightedAccount.toLowerCase() : null;

  const castleByIndex = useMemo(() => {
    const map = new Map<number, WarCastle>();
    for (const c of castles) map.set(c.index, c);
    return map;
  }, [castles]);

  // 추정 좌표(isEstimatedCoords)가 기존 성채와 완전히 겹칠 때(예: #79가 유일 인접 #30과 동일 좌표)
  // 주변 성채와 가장 여유로운 외곽 각도로 결정적 오프셋을 적용해 렌더·히트테스트·flyTo가 동일 좌표를 쓰게 한다.
  const displayCoords = useMemo(() => {
    const map = new Map<number, { x: number; y: number; shifted: boolean }>();
    for (const c of castles) {
      map.set(c.index, { x: c.blockX, y: c.blockY, shifted: false });
    }
    const centerX = (bounds.minX + bounds.maxX) / 2;
    const centerY = (bounds.minY + bounds.maxY) / 2;

    for (const c of castles) {
      if (!c.isEstimatedCoords) continue;
      let collided = false;
      for (const other of castles) {
        if (other.index === c.index) continue;
        const oPos = map.get(other.index);
        if (!oPos) continue;
        if (Math.hypot(c.blockX - oPos.x, c.blockY - oPos.y) < 1.05) {
          collided = true;
          break;
        }
      }
      if (!collided) continue;

      // 16방위 후보 중 다른 모든 성채와의 최소 거리가 가장 넓은 지점을 선택(외곽 방향 우선 가중)
      const baseAngle = Math.atan2(c.blockY - centerY, c.blockX - centerX);
      const offsetDist = 1.55;
      let bestX = c.blockX + Math.cos(baseAngle) * offsetDist;
      let bestY = c.blockY + Math.sin(baseAngle) * offsetDist;
      let bestScore = -Infinity;

      for (let step = 0; step < 16; step += 1) {
        const angle = baseAngle + (step * Math.PI * 2) / 16;
        const tx = c.blockX + Math.cos(angle) * offsetDist;
        const ty = c.blockY + Math.sin(angle) * offsetDist;
        let minDist = Infinity;
        for (const other of castles) {
          if (other.index === c.index) continue;
          const oPos = map.get(other.index);
          if (!oPos) continue;
          const d = Math.hypot(tx - oPos.x, ty - oPos.y);
          if (d < minDist) minDist = d;
        }
        // 외곽 방향 선호 보너스(소폭)로 경계 바깥에 자연스럽게 배치
        const outwardBonus = Math.cos(angle - baseAngle) * 0.12;
        const score = minDist + outwardBonus;
        if (score > bestScore) {
          bestScore = score;
          bestX = tx;
          bestY = ty;
        }
      }
      map.set(c.index, { x: bestX, y: bestY, shifted: true });
    }
    return map;
  }, [castles, bounds.minX, bounds.maxX, bounds.minY, bounds.maxY]);

  // 인접 간선을 중복 없이 1회만 구축해 매 프레임 O(E) 렌더링 최적화
  const edges = useMemo(() => {
    const list: Array<{ a: WarCastle; b: WarCastle; contested: boolean; sameFaction: WarFaction | null }> = [];
    const seen = new Set<string>();
    for (const a of castles) {
      for (const adj of a.adjacentIndices) {
        const b = castleByIndex.get(adj);
        if (!b) continue;
        const lo = Math.min(a.index, b.index);
        const hi = Math.max(a.index, b.index);
        const key = `${lo}:${hi}`;
        if (seen.has(key)) continue;
        seen.add(key);
        const contested = !a.isNeutral && !b.isNeutral && a.faction !== b.faction;
        const sameFaction = !a.isNeutral && a.faction === b.faction ? a.faction : null;
        list.push({ a, b, contested, sameFaction });
      }
    }
    return list;
  }, [castles, castleByIndex]);

  const underAttackCastles = useMemo(() => castles.filter((c) => c.underAttack), [castles]);
  const frontlineCastles = useMemo(() => castles.filter((c) => c.isFrontline), [castles]);

  // 월드 좌표계 중심 및 기본 피팅 배율 계산 (block_y는 북쪽이 위가 되도록 y축 반전 투영)
  const worldBox = useMemo(() => {
    const spanX = Math.max(6, bounds.maxX - bounds.minX);
    const spanY = Math.max(6, bounds.maxY - bounds.minY);
    const centerX = (bounds.minX + bounds.maxX) / 2;
    const centerY = (bounds.minY + bounds.maxY) / 2;
    return { spanX, spanY, centerX, centerY };
  }, [bounds]);

  const cameraRef = useRef<CameraState>({ cx: worldBox.centerX, cy: worldBox.centerY, scale: 1 });
  const targetCamRef = useRef<CameraState | null>(null);
  const cameraInitializedRef = useRef(false);
  const pointerRef = useRef<{
    active: boolean;
    moved: boolean;
    startX: number;
    startY: number;
    camStartX: number;
    camStartY: number;
    pointers: Map<number, { x: number; y: number }>;
    pinchDist: number | null;
    pinchScale: number;
  }>({
    active: false,
    moved: false,
    startX: 0,
    startY: 0,
    camStartX: 0,
    camStartY: 0,
    pointers: new Map(),
    pinchDist: null,
    pinchScale: 1,
  });

  // 플립 파동 타임스탬프 (타임랩스·연대기에서 성채가 바뀔 때 950ms 펄스)
  const flipRippleRef = useRef<{ indices: Set<number>; startedAt: number }>({
    indices: new Set(),
    startedAt: 0,
  });
  const [redrawTick, setRedrawTick] = useState(0);
  const bumpRedraw = useCallback(() => setRedrawTick((n) => n + 1), []);

  useEffect(() => {
    if (flippedIndices && flippedIndices.size > 0) {
      flipRippleRef.current = {
        indices: new Set(flippedIndices),
        startedAt: performance.now(),
      };
      bumpRedraw();
    }
  }, [flippedIndices, bumpRedraw]);

  // 컨테이너 크기 관찰
  useEffect(() => {
    const el = shellRef.current;
    if (!el) return;
    const update = () => {
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        setSize({ width: Math.round(rect.width), height: Math.round(rect.height) });
      }
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // 월드 ↔ 스크린 좌표 변환
  const basePixelsPerUnit = useMemo(() => {
    const padX = Math.max(54, size.width * 0.11);
    const padY = Math.max(58, size.height * 0.14);
    const availW = Math.max(120, size.width - padX * 2);
    const availH = Math.max(120, size.height - padY * 2);
    return Math.min(availW / worldBox.spanX, availH / worldBox.spanY);
  }, [size.width, size.height, worldBox.spanX, worldBox.spanY]);

  const worldToScreen = useCallback(
    (wx: number, wy: number, cam: CameraState = cameraRef.current) => {
      const ppu = basePixelsPerUnit * cam.scale;
      return {
        x: size.width / 2 + (wx - cam.cx) * ppu,
        y: size.height / 2 - (wy - cam.cy) * ppu,
      };
    },
    [basePixelsPerUnit, size.width, size.height],
  );

  const screenToWorld = useCallback(
    (sx: number, sy: number, cam: CameraState = cameraRef.current) => {
      const ppu = Math.max(1, basePixelsPerUnit * cam.scale);
      return {
        x: cam.cx + (sx - size.width / 2) / ppu,
        y: cam.cy - (sy - size.height / 2) / ppu,
      };
    },
    [basePixelsPerUnit, size.width, size.height],
  );

  const flyTo = useCallback(
    (next: CameraState) => {
      targetCamRef.current = {
        cx: next.cx,
        cy: next.cy,
        scale: Math.max(MIN_SCALE, Math.min(MAX_SCALE, next.scale)),
      };
      bumpRedraw();
    },
    [bumpRedraw],
  );

  // 최초 마운트 시 전체 대륙 중심 정렬
  useEffect(() => {
    if (!cameraInitializedRef.current && castles.length > 0) {
      cameraRef.current = { cx: worldBox.centerX, cy: worldBox.centerY, scale: 1 };
      cameraInitializedRef.current = true;
      bumpRedraw();
    }
  }, [castles.length, worldBox.centerX, worldBox.centerY, bumpRedraw]);

  // 외부 포커스 요청(성채 클릭 · 군주 클릭 · 딥링크 진입)에 따라 부드럽게 이동
  useEffect(() => {
    if (!focusRequest) return;
    if (typeof focusRequest.castleIndex === "number") {
      const c = castleByIndex.get(focusRequest.castleIndex);
      if (c) {
        const pt = displayCoords.get(c.index) ?? { x: c.blockX, y: c.blockY };
        flyTo({
          cx: pt.x,
          cy: pt.y,
          scale: Math.max(cameraRef.current.scale, 1.95),
        });
      }
      return;
    }
    if (focusRequest.account) {
      const key = focusRequest.account.toLowerCase();
      const owned = castles.filter((c) => c.account?.toLowerCase() === key);
      if (owned.length === 1) {
        const pt = displayCoords.get(owned[0].index) ?? { x: owned[0].blockX, y: owned[0].blockY };
        flyTo({ cx: pt.x, cy: pt.y, scale: 2.1 });
      } else if (owned.length > 1) {
        const pts = owned.map((c) => displayCoords.get(c.index) ?? { x: c.blockX, y: c.blockY });
        const minX = Math.min(...pts.map((p) => p.x));
        const maxX = Math.max(...pts.map((p) => p.x));
        const minY = Math.min(...pts.map((p) => p.y));
        const maxY = Math.max(...pts.map((p) => p.y));
        const spanX = Math.max(4, maxX - minX + 4);
        const spanY = Math.max(4, maxY - minY + 4);
        const fitScale = Math.min(worldBox.spanX / spanX, worldBox.spanY / spanY, 2.8);
        flyTo({ cx: (minX + maxX) / 2, cy: (minY + maxY) / 2, scale: Math.max(1.05, fitScale) });
      }
    }
  }, [focusRequest, castleByIndex, displayCoords, castles, worldBox.spanX, worldBox.spanY, flyTo]);

  // 마우스/터치 히트 테스트
  const pickCastleAt = useCallback(
    (sx: number, sy: number): WarCastle | null => {
      const cam = cameraRef.current;
      let best: WarCastle | null = null;
      let bestDist = Infinity;
      const scaleFactor = Math.min(1.35, Math.max(0.82, Math.sqrt(cam.scale)));
      for (const c of castles) {
        const wc = displayCoords.get(c.index) ?? { x: c.blockX, y: c.blockY };
        const pt = worldToScreen(wc.x, wc.y, cam);
        const hitR = castleVisualRadius(c) * scaleFactor + 8;
        const dx = sx - pt.x;
        const dy = sy - pt.y;
        const dist = Math.hypot(dx, dy);
        if (dist <= hitR && dist < bestDist) {
          best = c;
          bestDist = dist;
        }
      }
      return best;
    },
    [castles, displayCoords, worldToScreen],
  );

  // 메인 2D Canvas 렌더링 함수
  const drawFrame = useCallback(
    (now: number) => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const targetW = Math.max(1, Math.round(size.width * dpr));
      const targetH = Math.max(1, Math.round(size.height * dpr));
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }

      ctx.save();
      ctx.scale(dpr, dpr);
      const W = size.width;
      const H = size.height;
      const cam = cameraRef.current;
      const ppu = basePixelsPerUnit * cam.scale;
      const scaleFactor = Math.min(1.42, Math.max(0.76, Math.sqrt(cam.scale)));

      // 1단계: PoE 2 인게임 다크 판타지 워맵 지형 배경(월드 좌표 연동) + 카르토그래피 격자
      const bgGrad = ctx.createRadialGradient(W * 0.48, H * 0.46, 30, W * 0.5, H * 0.5, Math.max(W, H) * 0.78);
      bgGrad.addColorStop(0, "#14120f");
      bgGrad.addColorStop(0.58, "#0b0b0e");
      bgGrad.addColorStop(1, "#050609");
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, W, H);

      const sprites = spritesRef.current;

      // 공식 추출 Wraeclast 지형 지도(war-atlas-terrain.webp)를 성채 대륙 영역에 맞춰 월드 공간에 투영
      if (showTerrain && sprites.terrain) {
        const aspect = sprites.terrain.naturalWidth / Math.max(1, sprites.terrain.naturalHeight);
        let mapSpanX = worldBox.spanX * 1.46;
        let mapSpanY = worldBox.spanY * 1.72;
        if (mapSpanX / mapSpanY < aspect) {
          mapSpanX = mapSpanY * aspect;
        } else {
          mapSpanY = mapSpanX / aspect;
        }
        const tl = worldToScreen(worldBox.centerX - mapSpanX / 2, worldBox.centerY + mapSpanY / 2, cam);
        const br = worldToScreen(worldBox.centerX + mapSpanX / 2, worldBox.centerY - mapSpanY / 2, cam);
        const drawW = br.x - tl.x;
        const drawH = br.y - tl.y;

        ctx.save();
        ctx.globalAlpha = 0.92;
        ctx.drawImage(sprites.terrain, tl.x, tl.y, drawW, drawH);

        // 지도 외곽선을 어두운 원목 테이블 톤으로 자연스럽게 페더링(최대 축소 시에도 이음새 없음)
        const edgeGrad = ctx.createRadialGradient(
          tl.x + drawW * 0.5,
          tl.y + drawH * 0.5,
          Math.min(drawW, drawH) * 0.34,
          tl.x + drawW * 0.5,
          tl.y + drawH * 0.5,
          Math.max(drawW, drawH) * 0.56,
        );
        edgeGrad.addColorStop(0, "rgba(7, 8, 11, 0)");
        edgeGrad.addColorStop(0.75, "rgba(7, 8, 11, 0.32)");
        edgeGrad.addColorStop(1, "rgba(6, 7, 10, 0.94)");
        ctx.fillStyle = edgeGrad;
        ctx.fillRect(tl.x - 4, tl.y - 4, drawW + 8, drawH + 8);

        // 공식 황동 나침반(compass-rose.webp)을 대륙 북동 해역에 은은한 각인처럼 배치
        if (sprites.compass) {
          const compassPt = worldToScreen(worldBox.centerX + worldBox.spanX * 0.44, worldBox.centerY - worldBox.spanY * 0.36, cam);
          const cSize = Math.max(68, Math.min(220, 6.2 * ppu));
          ctx.globalAlpha = 0.24;
          ctx.drawImage(sprites.compass, compassPt.x - cSize / 2, compassPt.y - cSize / 2, cSize, cSize);
        }
        ctx.restore();
      }

      // 대륙 중심 기준 카르토그래피 격자선
      const gridStep = cam.scale >= 2.2 ? 2 : 5;
      const topLeftW = screenToWorld(0, 0, cam);
      const botRightW = screenToWorld(W, H, cam);
      const gxStart = Math.floor(topLeftW.x / gridStep) * gridStep;
      const gxEnd = Math.ceil(botRightW.x / gridStep) * gridStep;
      const gyStart = Math.floor(botRightW.y / gridStep) * gridStep;
      const gyEnd = Math.ceil(topLeftW.y / gridStep) * gridStep;

      ctx.strokeStyle = "rgba(210, 180, 120, 0.048)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (let gx = gxStart; gx <= gxEnd; gx += gridStep) {
        const sx = worldToScreen(gx, 0, cam).x;
        ctx.moveTo(sx, 0);
        ctx.lineTo(sx, H);
      }
      for (let gy = gyStart; gy <= gyEnd; gy += gridStep) {
        const sy = worldToScreen(0, gy, cam).y;
        ctx.moveTo(0, sy);
        ctx.lineTo(W, sy);
      }
      ctx.stroke();

      // 대륙 중심 아스트롤라베 나침반 링 + 방위 눈금
      const mapCenter = worldToScreen(worldBox.centerX, worldBox.centerY, cam);
      const compassR = Math.max(worldBox.spanX, worldBox.spanY) * 0.54 * ppu;
      ctx.save();
      ctx.strokeStyle = "rgba(223, 190, 120, 0.085)";
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 8]);
      ctx.beginPath();
      ctx.arc(mapCenter.x, mapCenter.y, compassR, 0, Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.beginPath();
      ctx.arc(mapCenter.x, mapCenter.y, compassR * 0.62, 0, Math.PI * 2);
      ctx.stroke();

      // 아스트롤라베 24방위 눈금 + 4방위 기호
      ctx.strokeStyle = "rgba(223, 190, 120, 0.13)";
      ctx.beginPath();
      for (let i = 0; i < 24; i += 1) {
        const ang = (i * Math.PI * 2) / 24;
        const major = i % 6 === 0;
        const r0 = compassR - (major ? 10 : 5);
        const r1 = compassR + (major ? 6 : 2);
        ctx.moveTo(mapCenter.x + Math.cos(ang) * r0, mapCenter.y + Math.sin(ang) * r0);
        ctx.lineTo(mapCenter.x + Math.cos(ang) * r1, mapCenter.y + Math.sin(ang) * r1);
      }
      ctx.stroke();

      ctx.fillStyle = "rgba(223, 190, 120, 0.22)";
      ctx.font = "700 10px Georgia, serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      const cardinals: Array<[string, number]> = [
        ["N", -Math.PI / 2],
        ["E", 0],
        ["S", Math.PI / 2],
        ["W", Math.PI],
      ];
      for (const [label, ang] of cardinals) {
        ctx.fillText(
          label,
          mapCenter.x + Math.cos(ang) * (compassR + 16),
          mapCenter.y + Math.sin(ang) * (compassR + 16),
        );
      }
      ctx.restore();

      // 모든 성채의 스크린 좌표를 1회 사전 계산 (추정 좌표 겹침 보정 반영)
      const posMap = new Map<number, { x: number; y: number; r: number }>();
      for (const c of castles) {
        const wc = displayCoords.get(c.index) ?? { x: c.blockX, y: c.blockY };
        const pt = worldToScreen(wc.x, wc.y, cam);
        posMap.set(c.index, { x: pt.x, y: pt.y, r: castleVisualRadius(c) * scaleFactor });
      }

      const activeFocusIdx = hovered?.castle.index ?? selectedCastleIndex;
      const hasFocusFilter = Boolean(factionFilter || highlightedAccountKey);

      const isCastleEmphasized = (c: WarCastle): boolean => {
        if (highlightedAccountKey) {
          return c.account?.toLowerCase() === highlightedAccountKey;
        }
        if (factionFilter) {
          return c.faction === factionFilter;
        }
        return true;
      };

      // 2단계: 세력 영토 워시(Soft Territory Influence Halos)
      if (showTerritory) {
        ctx.save();
        for (const c of castles) {
          if (c.isNeutral) continue;
          const pos = posMap.get(c.index);
          if (!pos) continue;
          if (pos.x < -180 || pos.x > W + 180 || pos.y < -180 || pos.y > H + 180) continue;
          const pal = FACTION_PALETTE[c.faction];
          const haloR = (c.commanders >= 400 ? 3.5 : 2.75) * ppu;
          const emph = isCastleEmphasized(c);
          ctx.globalAlpha = emph ? 1 : 0.2;
          const g = ctx.createRadialGradient(pos.x, pos.y, pos.r * 0.5, pos.x, pos.y, haloR);
          g.addColorStop(0, pal.wash);
          g.addColorStop(1, "rgba(0, 0, 0, 0)");
          ctx.fillStyle = g;
          ctx.beginPath();
          ctx.arc(pos.x, pos.y, haloR, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }

      // 3단계: 인접 보급로 & 전선 교전선
      ctx.save();
      for (const edge of edges) {
        const pa = posMap.get(edge.a.index);
        const pb = posMap.get(edge.b.index);
        if (!pa || !pb) continue;
        const isSelectedEdge =
          activeFocusIdx !== null &&
          (edge.a.index === activeFocusIdx || edge.b.index === activeFocusIdx);
        const emph = !hasFocusFilter || isCastleEmphasized(edge.a) || isCastleEmphasized(edge.b);

        if (isSelectedEdge) {
          // 선택/호버 성채와 직접 연결된 인접 경로 강조
          ctx.save();
          ctx.strokeStyle = edge.contested
            ? "rgba(248, 113, 113, 0.92)"
            : "rgba(223, 190, 120, 0.85)";
          ctx.lineWidth = edge.contested ? 2.8 : 2.1;
          ctx.shadowColor = edge.contested ? "rgba(239, 68, 68, 0.8)" : "rgba(223, 190, 120, 0.55)";
          ctx.shadowBlur = 8;
          ctx.beginPath();
          ctx.moveTo(pa.x, pa.y);
          ctx.lineTo(pb.x, pb.y);
          ctx.stroke();
          ctx.restore();
          continue;
        }

        ctx.globalAlpha = emph ? 1 : 0.16;
        if (edge.contested && showFrontlines) {
          // 적대 세력 간 전선 교전선 (글로우 + 점선 코어 + 중앙 교전 마커)
          ctx.save();
          ctx.strokeStyle = "rgba(239, 68, 68, 0.24)";
          ctx.lineWidth = 4.2;
          ctx.beginPath();
          ctx.moveTo(pa.x, pa.y);
          ctx.lineTo(pb.x, pb.y);
          ctx.stroke();

          ctx.strokeStyle = "rgba(251, 146, 60, 0.62)";
          ctx.lineWidth = 1.4;
          ctx.setLineDash([4, 4]);
          ctx.beginPath();
          ctx.moveTo(pa.x, pa.y);
          ctx.lineTo(pb.x, pb.y);
          ctx.stroke();
          ctx.setLineDash([]);

          // 교전선 중점 마름모 표식
          if (cam.scale >= 0.85) {
            const mx = (pa.x + pb.x) / 2;
            const my = (pa.y + pb.y) / 2;
            ctx.fillStyle = "rgba(254, 215, 170, 0.78)";
            tracePolygon(ctx, mx, my, 2.4, 4, 0);
            ctx.fill();
          }
          ctx.restore();
        } else {
          ctx.strokeStyle = edge.sameFaction
            ? FACTION_PALETTE[edge.sameFaction].edge
            : "rgba(148, 163, 184, 0.16)";
          ctx.lineWidth = 1.25;
          ctx.beginPath();
          ctx.moveTo(pa.x, pa.y);
          ctx.lineTo(pb.x, pb.y);
          ctx.stroke();
        }
      }
      ctx.restore();

      // 4단계: 강조 군주(예: 키안세르#5047, Lyrthos#5594) 소유 성채 황금 성좌 연결선
      if (highlightedAccountKey) {
        const owned = castles
          .filter((c) => c.account?.toLowerCase() === highlightedAccountKey)
          .sort((a, b) => a.blockX - b.blockX || a.blockY - b.blockY);
        if (owned.length >= 2) {
          ctx.save();
          ctx.strokeStyle = "rgba(246, 224, 152, 0.72)";
          ctx.lineWidth = 2;
          ctx.setLineDash([6, 5]);
          ctx.shadowColor = "rgba(223, 190, 120, 0.7)";
          ctx.shadowBlur = 10;
          ctx.beginPath();
          for (let i = 0; i < owned.length - 1; i += 1) {
            const p1 = posMap.get(owned[i].index);
            const p2 = posMap.get(owned[i + 1].index);
            if (!p1 || !p2) continue;
            const mx = (p1.x + p2.x) / 2;
            const my = (p1.y + p2.y) / 2 - 14;
            ctx.moveTo(p1.x, p1.y);
            ctx.quadraticCurveTo(mx, my, p2.x, p2.y);
          }
          ctx.stroke();
          ctx.restore();
        }
      }

      // 5단계: 계층형 성채 노드 + 방어 강도 아크 + 공성전/점령 파동
      const ripple = flipRippleRef.current;
      const rippleProgress =
        ripple.indices.size > 0 && ripple.startedAt > 0
          ? Math.min(1, (now - ripple.startedAt) / FLIP_RIPPLE_MS)
          : 1;

      const siegeWave = ((now % 1800) / 1800);

      // 대요새·선택 성채가 상단에 그려지도록 정렬
      const drawOrder = [...castles].sort((a, b) => {
        const score = (c: WarCastle) =>
          (c.index === selectedCastleIndex ? 100000 : 0) +
          (c.index === hovered?.castle.index ? 50000 : 0) +
          (c.underAttack ? 20000 : 0) +
          c.commanders;
        return score(a) - score(b);
      });

      for (const c of drawOrder) {
        const pos = posMap.get(c.index);
        if (!pos) continue;
        if (pos.x < -60 || pos.x > W + 60 || pos.y < -60 || pos.y > H + 60) continue;

        const pal = FACTION_PALETTE[c.faction];
        const isSelected = c.index === selectedCastleIndex;
        const isHovered = c.index === hovered?.castle.index;
        const isWatched =
          watchCastleSet.has(c.index) ||
          (c.account ? watchAccountSet.has(c.account.toLowerCase()) : false);
        const emph = isCastleEmphasized(c);

        ctx.save();
        ctx.globalAlpha = emph || isSelected || isHovered ? 1 : 0.25;

        // 5a. 타임랩스/연대기 점령 전환 파동
        if (rippleProgress < 1 && ripple.indices.has(c.index)) {
          const expand = pos.r + 4 + rippleProgress * (26 * scaleFactor);
          ctx.save();
          ctx.strokeStyle = pal.bright;
          ctx.globalAlpha = (1 - rippleProgress) * 0.9;
          ctx.lineWidth = 2.6 * (1 - rippleProgress * 0.5);
          ctx.beginPath();
          ctx.arc(pos.x, pos.y, expand, 0, Math.PI * 2);
          ctx.stroke();
          ctx.restore();
        }

        // 5b. 실시간 공성전(UnderAttack) 맥동 충격파
        if (c.underAttack) {
          const wave1 = siegeWave;
          const wave2 = (siegeWave + 0.5) % 1;
          for (const wv of [wave1, wave2]) {
            ctx.save();
            ctx.strokeStyle = "#ef4444";
            ctx.globalAlpha = (1 - wv) * 0.78;
            ctx.lineWidth = 2.2;
            ctx.beginPath();
            ctx.arc(pos.x, pos.y, pos.r + 3 + wv * 20 * scaleFactor, 0, Math.PI * 2);
            ctx.stroke();
            ctx.restore();
          }
        }

        // 5c. 대요새(commanders >= 400) 후광 + 공식 방패 문장 배경
        if (!c.isNeutral && c.commanders >= 400) {
          ctx.save();
          const aura = ctx.createRadialGradient(pos.x, pos.y, pos.r * 0.4, pos.x, pos.y, pos.r * 2.45);
          aura.addColorStop(0, pal.glow);
          aura.addColorStop(1, "rgba(0,0,0,0)");
          ctx.fillStyle = aura;
          ctx.beginPath();
          ctx.arc(pos.x, pos.y, pos.r * 2.45, 0, Math.PI * 2);
          ctx.fill();

          if (sprites.shieldBg) {
            const shieldSz = pos.r * 2.85;
            ctx.globalAlpha = 0.82;
            ctx.drawImage(sprites.shieldBg, pos.x - shieldSz / 2, pos.y - shieldSz * 0.48, shieldSz, shieldSz);
          } else {
            ctx.strokeStyle = "rgba(223, 190, 120, 0.55)";
            ctx.lineWidth = 1.4;
            tracePolygon(ctx, pos.x, pos.y, pos.r + 4.5, 8, Math.PI / 8);
            ctx.stroke();
          }
          ctx.restore();
        }

        // 5d. 성채 본체 (PoE 2 공식 금속 프레임·세력 왕관·성채 문장 스프라이트 + 방어력 아크 게이지)
        if (c.isNeutral) {
          ctx.fillStyle = "rgba(15, 19, 28, 0.88)";
          ctx.strokeStyle = pal.bright;
          ctx.lineWidth = 1.6;
          ctx.setLineDash([3, 3]);
          ctx.beginPath();
          ctx.arc(pos.x, pos.y, pos.r, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
          ctx.setLineDash([]);

          // 미점령 성채 중앙 '?' 표식
          ctx.fillStyle = "rgba(203, 213, 225, 0.88)";
          ctx.font = `700 ${Math.max(9, Math.round(pos.r * 1.05))}px system-ui, sans-serif`;
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText("?", pos.x, pos.y + 0.5);
        } else {
          const isCitadel = c.commanders >= 400;
          const isStronghold = c.commanders >= 80;
          const crownImg =
            c.faction === "Ezomyte"
              ? sprites.crownEzomyte
              : c.faction === "Maraketh"
                ? sprites.crownMaraketh
                : sprites.crownKarui;
          const frameImg = isCitadel ? sprites.frameCitadel : sprites.frameNormal;

          // 성채 원형 세력 배경 코어(어두운 금속 배경 위에 세력 광채 부여)
          const nodeGrad = ctx.createRadialGradient(
            pos.x - pos.r * 0.22,
            pos.y - pos.r * 0.22,
            1,
            pos.x,
            pos.y,
            pos.r,
          );
          nodeGrad.addColorStop(0, pal.core);
          nodeGrad.addColorStop(0.68, pal.deep);
          nodeGrad.addColorStop(1, "#07090e");

          ctx.fillStyle = nodeGrad;
          ctx.beginPath();
          ctx.arc(pos.x, pos.y, pos.r * 0.96, 0, Math.PI * 2);
          ctx.fill();

          // 내부 공식 아이콘: 대요새·요새는 세력 왕관(crown_*), 전초기지는 성채 문장(castle-emblem)
          if ((isCitadel || isStronghold) && crownImg) {
            const iconSz = pos.r * (isCitadel ? 1.56 : 1.46);
            ctx.drawImage(crownImg, pos.x - iconSz / 2, pos.y - iconSz / 2, iconSz, iconSz);
          } else if (sprites.castleEmblem) {
            const embSz = pos.r * 1.38;
            ctx.save();
            ctx.beginPath();
            ctx.arc(pos.x, pos.y, pos.r * 0.86, 0, Math.PI * 2);
            ctx.clip();
            ctx.globalAlpha = 0.86;
            ctx.drawImage(sprites.castleEmblem, pos.x - embSz / 2, pos.y - embSz / 2, embSz, embSz);
            // 전초기지 세력 색상 틴트 링으로 100% 세력 식별성 유지
            ctx.globalCompositeOperation = "color";
            ctx.fillStyle = pal.core;
            ctx.fillRect(pos.x - pos.r, pos.y - pos.r, pos.r * 2, pos.r * 2);
            ctx.restore();
          }

          // 공식 PoE 2 아틀라스 금속 베젤 링(node-frame-citadel / node-frame-normal)
          if (frameImg) {
            const frameSz = pos.r * (isCitadel ? 2.62 : 2.38);
            ctx.drawImage(frameImg, pos.x - frameSz / 2, pos.y - frameSz / 2, frameSz, frameSz);
          } else {
            ctx.strokeStyle = isSelected ? "#fff6d8" : pal.bright;
            ctx.lineWidth = isSelected ? 2.4 : 1.5;
            ctx.beginPath();
            ctx.arc(pos.x, pos.y, pos.r, 0, Math.PI * 2);
            ctx.stroke();
          }

          // 5e. 방어 강도(relative_strength) 원호 게이지 + 세력 테두리 포인트
          const strength = Math.max(0, Math.min(1, c.relativeStrength));
          const gaugeR = pos.r * (isCitadel ? 1.28 : 1.18) + 1.5;
          ctx.beginPath();
          ctx.strokeStyle = "rgba(8, 10, 15, 0.78)";
          ctx.lineWidth = 2.6;
          ctx.arc(pos.x, pos.y, gaugeR, 0, Math.PI * 2);
          ctx.stroke();

          if (strength > 0.01) {
            ctx.beginPath();
            ctx.strokeStyle = strength < 0.3 ? "#fb923c" : pal.bright;
            ctx.lineWidth = isCitadel ? 2.5 : 2.1;
            ctx.lineCap = "round";
            ctx.arc(pos.x, pos.y, gaugeR, -Math.PI / 2, -Math.PI / 2 + strength * Math.PI * 2);
            ctx.stroke();
          }

          // 5e-2. 공격받는 성채(UnderAttack) 우상단 공식 교차검 공성 배지
          if (c.underAttack && sprites.siegeBadge) {
            const badgeSz = Math.max(15, pos.r * 1.18);
            const bx = pos.x + pos.r * 0.88;
            const by = pos.y - pos.r * 0.88;
            ctx.save();
            ctx.shadowColor = "rgba(239, 68, 68, 0.9)";
            ctx.shadowBlur = 8;
            ctx.drawImage(sprites.siegeBadge, bx - badgeSz / 2, by - badgeSz / 2, badgeSz, badgeSz);
            ctx.restore();
          }
        }

        // 5f. 워치리스트 황금 핀 링
        if (isWatched) {
          ctx.strokeStyle = "#f6d57a";
          ctx.lineWidth = 1.8;
          ctx.beginPath();
          ctx.arc(pos.x, pos.y, pos.r + 6.8, 0, Math.PI * 2);
          ctx.stroke();
        }

        // 5g. 선택된 성채 조준 링
        if (isSelected) {
          ctx.strokeStyle = "#fff4cf";
          ctx.lineWidth = 2;
          ctx.shadowColor = "rgba(246, 213, 122, 0.9)";
          ctx.shadowBlur = 12;
          ctx.beginPath();
          ctx.arc(pos.x, pos.y, pos.r + 7.5, 0, Math.PI * 2);
          ctx.stroke();
        }

        ctx.restore();
      }

      // 6단계: 충돌 방지 적응형 라벨 (#index + 대요새/줌인 시 군주명)
      if (showLabels) {
        const placedBoxes: Array<{ x1: number; y1: number; x2: number; y2: number }> = [];
        // 우측 상단 HUD 버튼·좌측 하단 범례 영역을 사전 예약해 라벨이 컨트롤 뒤로 겹치지 않게 한다.
        if (W <= 980) {
          placedBoxes.push({ x1: W - 190, y1: 0, x2: W, y2: 56 });
        } else {
          placedBoxes.push({ x1: W - 64, y1: 0, x2: W, y2: 340 });
        }
        placedBoxes.push({ x1: 0, y1: H - 46, x2: Math.min(310, W * 0.72), y2: H });
        const collides = (x1: number, y1: number, x2: number, y2: number) =>
          placedBoxes.some((b) => !(x2 < b.x1 || x1 > b.x2 || y2 < b.y1 || y1 > b.y2));

        // 중요도 높은 성채부터 라벨 배치
        const labelCandidates = [...drawOrder].reverse();
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";

        for (const c of labelCandidates) {
          const pos = posMap.get(c.index);
          if (!pos) continue;
          if (pos.x < 12 || pos.x > W - 12 || pos.y < 12 || pos.y > H - 12) continue;

          const isSelected = c.index === selectedCastleIndex;
          const isHovered = c.index === hovered?.castle.index;
          const isOwnedHighlight =
            highlightedAccountKey !== null && c.account?.toLowerCase() === highlightedAccountKey;
          const isWatched = watchCastleSet.has(c.index);
          const isMajor = c.commanders >= 250 || c.underAttack || c.isNeutral;

          const shouldShow =
            isSelected ||
            isHovered ||
            isOwnedHighlight ||
            isWatched ||
            isMajor ||
            cam.scale >= 1.4;
          if (!shouldShow) continue;

          const showLord =
            Boolean(c.account) &&
            (isSelected || isHovered || isOwnedHighlight || (c.commanders >= 800 && cam.scale >= 1.1) || cam.scale >= 2.25);
          const shortAccount = c.account ? c.account.split("#")[0].slice(0, 12) : "";
          const label = showLord ? `#${c.index} ${shortAccount}` : `#${c.index}`;

          ctx.font = isSelected || isMajor ? "700 10.5px system-ui, sans-serif" : "600 10px system-ui, sans-serif";
          const textW = ctx.measureText(label).width;
          const boxW = textW + 10;
          const boxH = 16;
          const lx = pos.x;
          const ly = pos.y + pos.r + 13;
          const x1 = lx - boxW / 2;
          const y1 = ly - boxH / 2;
          const x2 = lx + boxW / 2;
          const y2 = ly + boxH / 2;

          if (!isSelected && !isHovered && !c.underAttack && collides(x1 - 2, y1 - 2, x2 + 2, y2 + 2)) {
            continue;
          }
          placedBoxes.push({ x1, y1, x2, y2 });

          ctx.save();
          ctx.globalAlpha = isCastleEmphasized(c) || isSelected || isHovered ? 0.96 : 0.35;
          ctx.fillStyle = c.underAttack
            ? "rgba(127, 29, 29, 0.9)"
            : isSelected
              ? "rgba(42, 34, 18, 0.94)"
              : "rgba(9, 12, 18, 0.84)";
          ctx.strokeStyle = c.underAttack
            ? "rgba(248, 113, 113, 0.78)"
            : isSelected || isOwnedHighlight
              ? "rgba(223, 190, 120, 0.85)"
              : "rgba(255, 255, 255, 0.16)";
          ctx.lineWidth = 1;

          // 둥근 알약 배지
          const r = 4;
          ctx.beginPath();
          ctx.moveTo(x1 + r, y1);
          ctx.lineTo(x2 - r, y1);
          ctx.quadraticCurveTo(x2, y1, x2, y1 + r);
          ctx.lineTo(x2, y2 - r);
          ctx.quadraticCurveTo(x2, y2, x2 - r, y2);
          ctx.lineTo(x1 + r, y2);
          ctx.quadraticCurveTo(x1, y2, x1, y2 - r);
          ctx.lineTo(x1, y1 + r);
          ctx.quadraticCurveTo(x1, y1, x1 + r, y1);
          ctx.closePath();
          ctx.fill();
          ctx.stroke();

          ctx.fillStyle = c.underAttack ? "#fee2e2" : isSelected ? "#fff6d8" : "#e6dfd0";
          ctx.fillText(label, lx, ly + 0.5);
          ctx.restore();
        }
      }

      ctx.restore();
    },
    [
      size.width,
      size.height,
      basePixelsPerUnit,
      screenToWorld,
      worldToScreen,
      worldBox,
      castles,
      displayCoords,
      edges,
      hovered,
      selectedCastleIndex,
      factionFilter,
      highlightedAccountKey,
      watchCastleSet,
      watchAccountSet,
      showTerrain,
      showTerritory,
      showFrontlines,
      showLabels,
      spriteEpoch,
    ],
  );

  // 온디맨드 렌더 + 활성 애니메이션(카메라 트윈 / 공성 펄스 / 플립 파동) 시에만 경량 RAF 구동
  useEffect(() => {
    let rafId = 0;
    let lastPulsePaint = 0;

    const tick = (now: number) => {
      let needsNext = false;

      // 1) 부드러운 카메라 플라이투 보간
      const target = targetCamRef.current;
      if (target) {
        const cur = cameraRef.current;
        const dx = target.cx - cur.cx;
        const dy = target.cy - cur.cy;
        const ds = target.scale - cur.scale;
        if (Math.abs(dx) < 0.015 && Math.abs(dy) < 0.015 && Math.abs(ds) < 0.008) {
          cameraRef.current = { ...target };
          targetCamRef.current = null;
        } else {
          cameraRef.current = {
            cx: cur.cx + dx * 0.2,
            cy: cur.cy + dy * 0.2,
            scale: cur.scale + ds * 0.2,
          };
          needsNext = true;
        }
      }

      // 2) 플립 파동 활성 여부
      const rippleActive =
        flipRippleRef.current.indices.size > 0 &&
        now - flipRippleRef.current.startedAt < FLIP_RIPPLE_MS;
      if (rippleActive) {
        needsNext = true;
      }

      // 3) 공성전(UnderAttack) 펄스는 탭이 보일 때만 30fps로 부드럽게 갱신
      const hasSiege = underAttackCastles.length > 0 && document.visibilityState === "visible";
      const shouldDrawNow = needsNext || !hasSiege || now - lastPulsePaint >= 33;
      if (shouldDrawNow) {
        drawFrame(now);
        lastPulsePaint = now;
      }

      if (needsNext || hasSiege) {
        rafId = window.requestAnimationFrame(tick);
      }
    };

    rafId = window.requestAnimationFrame(tick);

    const onVisChange = () => {
      if (document.visibilityState === "visible") {
        bumpRedraw();
      }
    };
    document.addEventListener("visibilitychange", onVisChange);
    return () => {
      window.cancelAnimationFrame(rafId);
      document.removeEventListener("visibilitychange", onVisChange);
    };
  }, [drawFrame, underAttackCastles.length, redrawTick, bumpRedraw]);

  // 휠 줌(커서 위치 고정)
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      targetCamRef.current = null;
      const rect = canvas.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      const before = screenToWorld(sx, sy);
      const factor = e.deltaY < 0 ? 1.16 : 1 / 1.16;
      const nextScale = Math.max(MIN_SCALE, Math.min(MAX_SCALE, cameraRef.current.scale * factor));
      const nextPpu = basePixelsPerUnit * nextScale;
      cameraRef.current = {
        cx: before.x - (sx - size.width / 2) / nextPpu,
        cy: before.y + (sy - size.height / 2) / nextPpu,
        scale: nextScale,
      };
      bumpRedraw();
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
  }, [basePixelsPerUnit, screenToWorld, size.width, size.height, bumpRedraw]);

  // 포인터 드래그·클릭·모바일 핀치 줌
  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    canvas.setPointerCapture(e.pointerId);
    targetCamRef.current = null;

    const rect = canvas.getBoundingClientRect();
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;
    const st = pointerRef.current;
    st.pointers.set(e.pointerId, { x: sx, y: sy });

    if (st.pointers.size === 2) {
      const pts = Array.from(st.pointers.values());
      st.pinchDist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
      st.pinchScale = cameraRef.current.scale;
      st.moved = true;
      setDragging(true);
      return;
    }

    st.active = true;
    st.moved = false;
    st.startX = sx;
    st.startY = sy;
    st.camStartX = cameraRef.current.cx;
    st.camStartY = cameraRef.current.cy;
    setDragging(true);
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;
    const st = pointerRef.current;

    if (st.pointers.has(e.pointerId)) {
      st.pointers.set(e.pointerId, { x: sx, y: sy });
    }

    // 두 손가락 핀치 줌
    if (st.pointers.size === 2 && st.pinchDist) {
      const pts = Array.from(st.pointers.values());
      const nextDist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
      if (nextDist > 8) {
        const nextScale = Math.max(
          MIN_SCALE,
          Math.min(MAX_SCALE, st.pinchScale * (nextDist / st.pinchDist)),
        );
        cameraRef.current = { ...cameraRef.current, scale: nextScale };
        bumpRedraw();
      }
      return;
    }

    if (st.active) {
      const dx = sx - st.startX;
      const dy = sy - st.startY;
      if (Math.hypot(dx, dy) > 4) {
        st.moved = true;
      }
      if (st.moved) {
        const ppu = Math.max(1, basePixelsPerUnit * cameraRef.current.scale);
        cameraRef.current = {
          ...cameraRef.current,
          cx: st.camStartX - dx / ppu,
          cy: st.camStartY + dy / ppu,
        };
        setHovered(null);
        bumpRedraw();
      }
      return;
    }

    // 마우스 호버 히트 체크
    if (e.pointerType !== "touch") {
      const hit = pickCastleAt(sx, sy);
      if (hit) {
        setHovered({ castle: hit, x: sx, y: sy });
      } else if (hovered) {
        setHovered(null);
      }
    }
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (canvas && canvas.hasPointerCapture(e.pointerId)) {
      canvas.releasePointerCapture(e.pointerId);
    }
    const st = pointerRef.current;
    st.pointers.delete(e.pointerId);
    if (st.pointers.size < 2) {
      st.pinchDist = null;
    }

    if (st.active && !st.moved && canvas) {
      const rect = canvas.getBoundingClientRect();
      const hit = pickCastleAt(e.clientX - rect.left, e.clientY - rect.top);
      if (hit) {
        onSelectCastle(hit.index);
      } else {
        onSelectEmpty?.();
      }
    }
    if (st.pointers.size === 0) {
      st.active = false;
      setDragging(false);
    }
  };

  const handleZoomBy = (factor: number) => {
    flyTo({
      cx: cameraRef.current.cx,
      cy: cameraRef.current.cy,
      scale: cameraRef.current.scale * factor,
    });
  };

  const handleFitAll = () => {
    flyTo({ cx: worldBox.centerX, cy: worldBox.centerY, scale: 1 });
  };

  const handleFocusUnderAttack = () => {
    if (underAttackCastles.length === 0) return;
    const currentIdx = underAttackCastles.findIndex((c) => c.index === selectedCastleIndex);
    const next = underAttackCastles[(currentIdx + 1) % underAttackCastles.length];
    onSelectCastle(next.index);
    const pt = displayCoords.get(next.index) ?? { x: next.blockX, y: next.blockY };
    flyTo({ cx: pt.x, cy: pt.y, scale: 2.2 });
  };

  const handleFocusFrontline = () => {
    if (frontlineCastles.length === 0) return;
    // 가장 방어력이 낮은 전선 성채로 포커스
    const weakest = [...frontlineCastles].sort(
      (a, b) => a.relativeStrength - b.relativeStrength || b.commanders - a.commanders,
    )[0];
    onSelectCastle(weakest.index);
    const pt = displayCoords.get(weakest.index) ?? { x: weakest.blockX, y: weakest.blockY };
    flyTo({ cx: pt.x, cy: pt.y, scale: 2.1 });
  };

  // 호버 툴팁 위치 화면 경계 클램핑
  const hoverCardStyle = useMemo<React.CSSProperties | undefined>(() => {
    if (!hovered) return undefined;
    const cardW = 248;
    const cardH = 148;
    const left = hovered.x + 18 + cardW > size.width ? Math.max(12, hovered.x - cardW - 16) : hovered.x + 18;
    const top = hovered.y - 24 + cardH > size.height ? Math.max(12, size.height - cardH - 14) : Math.max(12, hovered.y - 24);
    return { left, top };
  }, [hovered, size.width, size.height]);

  return (
    <div
      ref={shellRef}
      className={`war-canvas-shell ${dragging ? "is-dragging" : ""} ${hovered && !dragging ? "is-pointer" : ""}`}
    >
      <canvas
        ref={canvasRef}
        aria-label={txt.canvasAria}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        onPointerLeave={() => {
          if (!pointerRef.current.active) setHovered(null);
        }}
      />

      {/* PoE 2 인게임 공식 고딕 장식 코너(battlescreencornerdecor) */}
      <img src={cornerDecorUrl} alt="" className="war-canvas-corner-art tl" aria-hidden="true" />
      <img src={cornerDecorUrl} alt="" className="war-canvas-corner-art tr" aria-hidden="true" />
      <img src={cornerDecorUrl} alt="" className="war-canvas-corner-art bl" aria-hidden="true" />
      <img src={cornerDecorUrl} alt="" className="war-canvas-corner-art br" aria-hidden="true" />

      {/* 우측 상단 전술 컨트롤 HUD */}
      <div className="war-canvas-hud">
        <div className="war-hud-group" role="group" aria-label={txt.hudZoomAria}>
          <button type="button" className="war-hud-btn" title={txt.zoomIn} onClick={() => handleZoomBy(1.3)}>
            <Plus size={15} />
          </button>
          <button type="button" className="war-hud-btn" title={txt.zoomOut} onClick={() => handleZoomBy(1 / 1.3)}>
            <Minus size={15} />
          </button>
          <button type="button" className="war-hud-btn" title={txt.fitAll} onClick={handleFitAll}>
            <Maximize2 size={14} />
          </button>
        </div>

        <div className="war-hud-group" role="group" aria-label={txt.hudTacticalAria}>
          {underAttackCastles.length > 0 && (
            <button
              type="button"
              className="war-hud-btn is-siege"
              title={txt.focusUnderAttack}
              onClick={handleFocusUnderAttack}
            >
              <Flame size={15} />
              <span className="war-hud-badge">{underAttackCastles.length}</span>
            </button>
          )}
          <button
            type="button"
            className="war-hud-btn"
            title={txt.focusWeakestFrontline}
            onClick={handleFocusFrontline}
          >
            <Crosshair size={15} />
          </button>
        </div>

        <div className="war-hud-group" role="group" aria-label={txt.hudLayersAria}>
          <button
            type="button"
            className={`war-hud-btn ${showTerrain ? "is-active" : ""}`}
            title={txt.toggleTerrain}
            onClick={() => setShowTerrain((v) => !v)}
          >
            <MapIcon size={14} />
          </button>
          <button
            type="button"
            className={`war-hud-btn ${showTerritory ? "is-active" : ""}`}
            title={txt.toggleTerritory}
            onClick={() => setShowTerritory((v) => !v)}
          >
            <Layers size={14} />
          </button>
          <button
            type="button"
            className={`war-hud-btn ${showFrontlines ? "is-active" : ""}`}
            title={txt.toggleFrontlines}
            onClick={() => setShowFrontlines((v) => !v)}
          >
            <Swords size={14} />
          </button>
          <button
            type="button"
            className={`war-hud-btn ${showLabels ? "is-active" : ""}`}
            title={txt.toggleLabels}
            onClick={() => setShowLabels((v) => !v)}
          >
            {showLabels ? <Tag size={14} /> : <Eye size={14} />}
          </button>
        </div>
      </div>

      {/* 좌측 하단 범례 */}
      <div className="war-canvas-legend" aria-hidden="true">
        <span className="war-legend-item">
          <span className="war-legend-keep" />
          <span>{txt.legendCitadel}</span>
        </span>
        <span className="war-legend-item">
          <span className="war-legend-line" />
          <span>{txt.legendFrontline}</span>
        </span>
        <span className="war-legend-item">
          <span className="war-legend-ring" />
          <span>{txt.legendUnderAttack}</span>
        </span>
      </div>

      {/* 성채 마우스 호버 전술 툴팁 */}
      {hovered && !dragging && hoverCardStyle && (
        <div
          className={`war-hover-card is-${hovered.castle.faction.toLowerCase()}`}
          style={hoverCardStyle}
          role="tooltip"
        >
          <div className="war-hover-head">
            <span className="war-hover-title">
              <span>#{hovered.castle.index}</span>
              <span className={`war-badge war-badge-${hovered.castle.faction.toLowerCase()}`}>
                {warFactionLabel(hovered.castle.faction, lang)}
              </span>
            </span>
            {hovered.castle.underAttack ? (
              <span className="war-badge war-badge-siege">{txt.underAttackShort}</span>
            ) : hovered.castle.isFrontline ? (
              <span className="war-badge war-badge-frontline">{txt.frontline}</span>
            ) : (
              <span className="war-badge war-badge-interior">{txt.interior}</span>
            )}
          </div>

          <div className="war-hover-lord">
            {hovered.castle.account ?? txt.unclaimedCastle}
          </div>

          {!hovered.castle.isNeutral && (
            <>
              <div className="war-hover-metrics">
                <span>
                  {txt.strength}:{" "}
                  <strong>{Math.round(hovered.castle.relativeStrength * 100)}%</strong>
                </span>
                <span>
                  {txt.commanders}:{" "}
                  <strong>{hovered.castle.commanders.toLocaleString()}</strong>
                </span>
              </div>
              <div className="war-hover-bar">
                <div
                  className="war-hover-bar-fill"
                  style={{
                    width: `${Math.max(4, Math.round(hovered.castle.relativeStrength * 100))}%`,
                    background: FACTION_PALETTE[hovered.castle.faction].core,
                  }}
                />
              </div>
            </>
          )}

          <div className="war-hover-foot">
            <span>
              ({hovered.castle.blockX.toFixed(hovered.castle.isEstimatedCoords ? 1 : 0)},{" "}
              {hovered.castle.blockY.toFixed(hovered.castle.isEstimatedCoords ? 1 : 0)})
              {hovered.castle.isEstimatedCoords ? ` · ${txt.estimated}` : ""}
            </span>
            <span>
              {txt.adjacentCount.replace("{count}", String(hovered.castle.adjacentIndices.length))}
            </span>
          </div>
        </div>
      )}
    </div>
  );
};
