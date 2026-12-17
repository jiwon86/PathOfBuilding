// 어센던시(전직 · 블러드라인) 전용 인게임 스타일 HTML5 Canvas 패시브 트리 렌더러 + 호버 툴팁
// 공식 전직 메달 배경 · 곡선(orbit) 연결선 · 공식 노드 아이콘/프레임 스프라이트 · 마우스 호버 PoePassiveTooltip을 제공한다.

import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Maximize2, Minus, Plus } from "lucide-react";
import { api } from "../api";
import poe2AssassinCoinSocketsUrl from "../assets/sprites/poe2-assassin-coin-sockets.webp";
import {
  computeAssassinCoinSocketPlacements,
  drawAssassinCoinSockets,
  hitTestAssassinCoinSocket,
  type AssassinCoinSocketPlacement,
} from "../components/poe2AssassinCoinSockets";
import { PoeDivider, PoePassiveTooltip } from "../components/PoeTooltip";
import { useI18n } from "../i18n";
import type { GameId, TreeAssetManifest, TreeLayoutNode, TreeSpriteRect } from "../types";
import type { AscendancyEdge, AscendancyEntry } from "./classTreeData";

interface Props {
  game: GameId;
  ascendancy: AscendancyEntry;
  /** 조건부 분기 필터가 적용된 가시 노드 목록 (미지정 시 ascendancy.nodes 전체) */
  visibleNodes?: TreeLayoutNode[];
  /** 조건부 분기 필터가 적용된 가시 연결선 목록 (미지정 시 ascendancy.edges 전체) */
  visibleEdges?: AscendancyEdge[];
  manifest?: TreeAssetManifest;
  accentRgb: string;
  /** 모바일/좁은 화면(<=860px) 여부 */
  compact?: boolean;
  /** 우측 목록 호버 시 캔버스 노드를 연동 강조 */
  externalHighlightNodeId?: number | null;
  /** 클릭·탭으로 고정 선택된 노드 ID */
  selectedNodeId?: number | null;
  /** 검색 필터에 일치하는 노드 ID 집합 (비어 있으면 강조 없음) */
  matchedNodeIds?: ReadonlySet<number>;
  /** 검색어가 입력된 상태인지 여부 (일치하지 않는 노드를 부드럽게 감광) */
  hasSearchFilter?: boolean;
  /** 노드 클릭·탭 시 고정 선택 콜백 */
  onSelectNode?: (node: TreeLayoutNode | null) => void;
  /** 목록에서 노드를 클릭해 포커스 요청할 때 증가하는 시그널 */
  focusSignal?: { nodeId: number; seq: number } | null;
}

interface Camera {
  x: number;
  y: number;
  zoom: number;
}

interface HoverState {
  node: TreeLayoutNode;
  clientX: number;
  clientY: number;
  nodeRadiusPx: number;
}

interface CoinHoverState {
  placement: AssassinCoinSocketPlacement;
  clientX: number;
  clientY: number;
  radiusPx: number;
}

// 게임·트리 버전별 스프라이트 시트 HTMLImageElement 공용 캐시
const sheetImageCache = new Map<string, HTMLImageElement>();

function getSheetImage(
  manifest: TreeAssetManifest,
  sheetKey: string,
  onReady: () => void,
): HTMLImageElement | null {
  const url = api.treeAssetSheetUrl(manifest, sheetKey);
  if (!url) return null;
  let img = sheetImageCache.get(url);
  if (!img) {
    img = new Image();
    img.decoding = "async";
    img.addEventListener("load", onReady, { once: true });
    img.src = url;
    sheetImageCache.set(url, img);
    return null;
  }
  if (!img.complete) {
    img.addEventListener("load", onReady, { once: true });
    return null;
  }
  return img.naturalWidth > 0 ? img : null;
}

// PoB1 / PoB2 PassiveTree.lua 원본 비율과 동일한 어센던시 노드 반지름·프레임 배수
function getNodeRadiusMetrics(
  n: TreeLayoutNode,
  game: GameId,
): { baseR: number; frameMult: number } {
  if (game === "poe2") {
    if (n.isAscendancyStart || n.type === "AscendClassStart") {
      return { baseR: 50, frameMult: 1.0 };
    }
    if (n.containsJewelSocket) {
      return { baseR: 80, frameMult: 1.0 };
    }
    if (n.type === "Socket") {
      return { baseR: 76, frameMult: 1.0 };
    }
    if (n.type === "Keystone") {
      return { baseR: 82, frameMult: 120 / 82 };
    }
    if (n.type === "Normal") {
      return { baseR: 37, frameMult: 80 / 37 };
    }
    return { baseR: 54, frameMult: 100 / 54 };
  }

  if (n.isAscendancyStart || n.type === "AscendClassStart") {
    return { baseR: 42, frameMult: 1.0 };
  }
  if (n.type === "Keystone") {
    return { baseR: 72, frameMult: 110 / 72 };
  }
  if (n.type === "Socket" || n.containsJewelSocket) {
    return { baseR: 62, frameMult: 78 / 62 };
  }
  if (n.type === "Notable") {
    return { baseR: 54, frameMult: 82 / 54 };
  }
  return { baseR: 38, frameMult: 56 / 38 };
}

function resolveNodeIcon(
  node: TreeLayoutNode,
  manifest: TreeAssetManifest | null,
  active: boolean,
): TreeSpriteRect | null {
  if (!manifest || node.type === "OnlyImage") return null;
  const key = active
    ? node.iconKey || node.activeIcon || node.icon || node.inactiveIcon
    : node.iconKey || node.inactiveIcon || node.icon || node.activeIcon;
  if (!key) return null;
  const entry = manifest.icons[key] || (node.icon ? manifest.icons[node.icon] : undefined);
  if (!entry) return null;
  return active ? entry.active || entry.inactive || null : entry.inactive || entry.active || null;
}

function resolveNodeFrame(
  node: TreeLayoutNode,
  manifest: TreeAssetManifest | null,
  active: boolean,
  ascendancy: AscendancyEntry,
): TreeSpriteRect | null {
  if (!manifest || node.type === "OnlyImage") return null;
  const pick = (group?: {
    alloc?: TreeSpriteRect | null;
    unalloc?: TreeSpriteRect | null;
    canAlloc?: TreeSpriteRect | null;
  }): TreeSpriteRect | null => {
    if (!group) return null;
    if (active) return group.alloc || group.canAlloc || group.unalloc || null;
    return group.canAlloc || group.unalloc || group.alloc || null;
  };

  const rawExplicitKey = node.frameKey || node.frame;
  let explicitKey = rawExplicitKey;
  if (
    (rawExplicitKey === "JewelSocketAltActive" || rawExplicitKey === "LichSocket") &&
    node.containsJewelSocket
  ) {
    explicitKey =
      ascendancy.name === "Abyssal Lich" && manifest.frames.AbyssLichSocket
        ? "AbyssLichSocket"
        : manifest.frames.LichSocket
          ? "LichSocket"
          : rawExplicitKey;
  }
  if (explicitKey && manifest.frames[explicitKey]) {
    const custom = pick(manifest.frames[explicitKey]);
    if (custom) return custom;
  }

  const ascFrames =
    manifest.ascendancyFrames?.[ascendancy.name] ??
    (node.ascendancy ? manifest.ascendancyFrames?.[node.ascendancy] : undefined) ??
    manifest.ascendancyFrames?.[ascendancy.internalName];
  const isLarge = node.type === "Notable" || node.type === "Keystone" || Boolean(node.isAscendancyStart);
  const fromAsc = pick(isLarge ? ascFrames?.large : ascFrames?.small);
  if (fromAsc) return fromAsc;

  const fromGeneric = pick(manifest.frames[isLarge ? "AscendNotable" : "AscendNormal"]);
  if (fromGeneric) return fromGeneric;

  return pick(manifest.frames[node.type]);
}

function drawSpriteCentered(
  ctx: CanvasRenderingContext2D,
  manifest: TreeAssetManifest,
  rect: TreeSpriteRect | null,
  cx: number,
  cy: number,
  diameter: number,
  onReady: () => void,
): boolean {
  if (!rect || rect.w <= 0 || rect.h <= 0) return false;
  const img = getSheetImage(manifest, rect.sheet, onReady);
  if (!img) return false;
  const scale = diameter / Math.max(rect.w, rect.h);
  const dw = rect.w * scale;
  const dh = rect.h * scale;
  ctx.drawImage(img, rect.x, rect.y, rect.w, rect.h, cx - dw / 2, cy - dh / 2, dw, dh);
  return true;
}

function appendEdgePath(
  ctx: CanvasRenderingContext2D,
  edge: AscendancyEdge,
  toScreenX: (wx: number) => number,
  toScreenY: (wy: number) => number,
): void {
  const sx1 = toScreenX(edge.a.x);
  const sy1 = toScreenY(edge.a.y);
  const sx2 = toScreenX(edge.b.x);
  const sy2 = toScreenY(edge.b.y);
  if (edge.orbitX !== null && edge.orbitY !== null) {
    const ox = toScreenX(edge.orbitX);
    const oy = toScreenY(edge.orbitY);
    const rad = Math.hypot(sx1 - ox, sy1 - oy);
    const from = Math.atan2(sy1 - oy, sx1 - ox);
    const to = Math.atan2(sy2 - oy, sx2 - ox);
    ctx.moveTo(ox + rad * Math.cos(from), oy + rad * Math.sin(from));
    ctx.arc(ox, oy, rad, from, to, Math.sin(to - from) < 0);
  } else {
    ctx.moveTo(sx1, sy1);
    ctx.lineTo(sx2, sy2);
  }
}

function supportsFineHover(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return true;
  return window.matchMedia("(hover: hover) and (pointer: fine)").matches;
}

export const DbAscendancyTreeCanvas: React.FC<Props> = ({
  game,
  ascendancy,
  visibleNodes,
  visibleEdges,
  manifest,
  accentRgb,
  compact = false,
  externalHighlightNodeId = null,
  selectedNodeId = null,
  matchedNodeIds,
  hasSearchFilter = false,
  onSelectNode,
  focusSignal = null,
}) => {
  const { lang } = useI18n();
  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const tooltipRef = useRef<HTMLDivElement>(null);
  const coinTooltipRef = useRef<HTMLDivElement>(null);
  const coinSheetImgRef = useRef<HTMLImageElement | null>(null);

  const [size, setSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
  const [drawTick, setDrawTick] = useState(0);
  const [hover, setHover] = useState<HoverState | null>(null);
  const [hoverCoin, setHoverCoin] = useState<CoinHoverState | null>(null);
  const [dragging, setDragging] = useState(false);
  const [isZoomed, setIsZoomed] = useState(false);

  const fitZoomRef = useRef(0.2);
  const camRef = useRef<Camera>({ x: ascendancy.bounds.cx, y: ascendancy.bounds.cy, zoom: 0.2 });
  const dragRef = useRef<{
    active: boolean;
    canPan: boolean;
    moved: boolean;
    startX: number;
    startY: number;
    camX: number;
    camY: number;
    pointerId: number;
  }>({ active: false, canPan: true, moved: false, startX: 0, startY: 0, camX: 0, camY: 0, pointerId: -1 });

  const requestRedraw = useCallback(() => {
    setDrawTick((t) => (t + 1) & 0x3fffffff);
  }, []);

  const detachedIds = useMemo(
    () => new Set(ascendancy.detachedNodes.map((n) => n.id)),
    [ascendancy.detachedNodes],
  );
  // 캔버스 메달 위에는 트리에 실제 연결된 노드만 그린다(금지된 화염·살점 독립 노드는 우측 목록 전용 배지로 표시).
  const activeNodes = useMemo(
    () => (visibleNodes ?? ascendancy.nodes).filter((n) => !detachedIds.has(n.id)),
    [visibleNodes, ascendancy.nodes, detachedIds],
  );
  const activeEdgesList = visibleEdges ?? ascendancy.edges;

  const renderNodes = useMemo(
    () =>
      activeNodes.map((node) => {
        const metrics = getNodeRadiusMetrics(node, game);
        const isSocket = Boolean(node.containsJewelSocket || node.type === "Socket");
        return { node, ...metrics, isSocket };
      }),
    [activeNodes, game],
  );

  // PoE 2 어쌔신(프로스페로의 칼날 1053) 전용 동전 소켓 2칸 배치
  const coinSocketPlacements = useMemo(
    () => (game === "poe2" ? computeAssassinCoinSocketPlacements(activeNodes, false) : []),
    [game, activeNodes],
  );

  useEffect(() => {
    if (coinSocketPlacements.length === 0) return;
    if (coinSheetImgRef.current?.complete && coinSheetImgRef.current.naturalWidth > 0) return;
    const img = new Image();
    img.decoding = "async";
    img.onload = () => {
      coinSheetImgRef.current = img;
      requestRedraw();
    };
    img.src = poe2AssassinCoinSocketsUrl;
    coinSheetImgRef.current = img;
  }, [coinSocketPlacements.length, requestRedraw]);

  // 컨테이너 크기를 기준으로 어센던시 메달 전체가 여유 있게 들어오는 기본 배율 계산
  const computeFitCamera = useCallback(
    (w: number, h: number): Camera => {
      // PoE 2 전직 메달(3000×3000)은 스프라이트 자체에 외곽 여백이 포함돼 있어 0.98 비율로 꽉 차게 맞춘다.
      const padRatio = game === "poe2" ? 0.98 : 0.92;
      const tb = ascendancy.treeBounds;
      const bw = Math.max(tb.width, 400);
      const bh = Math.max(tb.height, 400);
      const zoom = Math.min((w * padRatio) / bw, (h * padRatio) / bh);
      return {
        x: tb.cx,
        y: tb.cy,
        zoom: Number.isFinite(zoom) && zoom > 0 ? zoom : 0.2,
      };
    },
    [ascendancy.treeBounds, game],
  );

  // 컨테이너 크기 변화 추적
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const measure = () => {
      const rect = el.getBoundingClientRect();
      const w = Math.round(rect.width);
      const h = Math.round(rect.height);
      if (w > 0 && h > 0) {
        setSize((prev) => (prev.w === w && prev.h === h ? prev : { w, h }));
      }
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // 어센던시 전환 또는 컨테이너 리사이즈 시 자동 중앙 맞춤
  useEffect(() => {
    if (size.w <= 0 || size.h <= 0) return;
    const fit = computeFitCamera(size.w, size.h);
    fitZoomRef.current = fit.zoom;
    camRef.current = fit;
    setIsZoomed(false);
    setHover(null);
    requestRedraw();
  }, [ascendancy.slug, game, size.w, size.h, computeFitCamera, requestRedraw]);

  // 목록에서 특정 노드를 클릭해 포커스 요청 시 카메라를 부드럽게 정렬
  useEffect(() => {
    if (!focusSignal || size.w <= 0 || size.h <= 0) return;
    const node = ascendancy.nodeById.get(focusSignal.nodeId);
    if (!node) return;
    const targetZoom = Math.max(camRef.current.zoom, fitZoomRef.current * 1.35);
    const nextZoom = Math.min(targetZoom, fitZoomRef.current * 2.8);
    camRef.current = {
      x: node.x,
      y: node.y,
      zoom: nextZoom,
    };
    setIsZoomed(nextZoom > fitZoomRef.current * 1.03);
    requestRedraw();
  }, [focusSignal, ascendancy.nodeById, size.w, size.h, requestRedraw]);

  // ESC·스크롤·창 리사이즈 시 호버 툴팁 정리
  useEffect(() => {
    const clear = () => {
      setHover(null);
      setHoverCoin(null);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") clear();
    };
    window.addEventListener("scroll", clear, true);
    window.addEventListener("resize", clear);
    window.addEventListener("blur", clear);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("scroll", clear, true);
      window.removeEventListener("resize", clear);
      window.removeEventListener("blur", clear);
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  // 현재 강조 대상 노드 (호버 우선, 그다음 외부 목록 호버, 그다음 클릭 고정)
  const activeNodeId = hover?.node.id ?? externalHighlightNodeId ?? selectedNodeId ?? null;

  // 메인 캔버스 드로잉
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || size.w <= 0 || size.h <= 0) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const targetW = Math.round(size.w * dpr);
    const targetH = Math.round(size.h * dpr);
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }

    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.save();
    ctx.scale(dpr, dpr);
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";

    const viewW = size.w;
    const viewH = size.h;
    const cam = camRef.current;
    const cx = viewW / 2;
    const cy = viewH / 2;
    const toScreenX = (wx: number) => (wx - cam.x) * cam.zoom + cx;
    const toScreenY = (wy: number) => (wy - cam.y) * cam.zoom + cy;

    // 1) 다크 옵시디언 배경 + 직업 컬러 은은한 성운 글로우
    ctx.fillStyle = "#08090d";
    ctx.fillRect(0, 0, viewW, viewH);

    const glowGrad = ctx.createRadialGradient(
      cx,
      cy,
      10,
      cx,
      cy,
      Math.max(viewW, viewH) * 0.58,
    );
    glowGrad.addColorStop(0, `rgba(${accentRgb}, 0.14)`);
    glowGrad.addColorStop(0.55, `rgba(${accentRgb}, 0.04)`);
    glowGrad.addColorStop(1, "rgba(8, 9, 13, 0)");
    ctx.fillStyle = glowGrad;
    ctx.fillRect(0, 0, viewW, viewH);

    // 2) 공식 인게임 전직 메달 아트워크 배경
    const bg = ascendancy.backdrop;
    if (manifest?.ascendancies && bg) {
      const spr = manifest.ascendancies[bg.asset];
      if (spr && spr.w > 0 && spr.h > 0) {
        const img = getSheetImage(manifest, spr.sheet, requestRedraw);
        if (img) {
          const dw = bg.width * cam.zoom;
          const dh = bg.height * cam.zoom;
          const sx = toScreenX(bg.x);
          const sy = toScreenY(bg.y);
          ctx.save();
          ctx.globalAlpha = 0.96;
          ctx.drawImage(img, spr.x, spr.y, spr.w, spr.h, sx - dw / 2, sy - dh / 2, dw, dh);
          ctx.restore();
        }
      }
    }

    // 3) 곡선·직선 패시브 연결선 (어두운 외곽선 + 금빛 기본선 + 활성 노드 연결선 하이라이트)
    const normalEdges: AscendancyEdge[] = [];
    const activeEdges: AscendancyEdge[] = [];
    for (const edge of activeEdgesList) {
      if (activeNodeId !== null && (edge.a.id === activeNodeId || edge.b.id === activeNodeId)) {
        activeEdges.push(edge);
      } else {
        normalEdges.push(edge);
      }
    }

    const baseLineW = Math.max(1.8, Math.min(4.2, (game === "poe2" ? 13 : 10) * cam.zoom));
    if (normalEdges.length > 0) {
      ctx.save();
      ctx.lineCap = "round";
      ctx.beginPath();
      for (const e of normalEdges) appendEdgePath(ctx, e, toScreenX, toScreenY);
      ctx.strokeStyle = "rgba(4, 5, 9, 0.88)";
      ctx.lineWidth = baseLineW + 2.6;
      ctx.stroke();

      ctx.strokeStyle = hasSearchFilter
        ? "rgba(180, 148, 92, 0.34)"
        : "rgba(206, 172, 108, 0.72)";
      ctx.lineWidth = baseLineW;
      ctx.stroke();
      ctx.restore();
    }

    if (activeEdges.length > 0) {
      ctx.save();
      ctx.lineCap = "round";
      ctx.beginPath();
      for (const e of activeEdges) appendEdgePath(ctx, e, toScreenX, toScreenY);
      ctx.strokeStyle = "rgba(248, 214, 124, 0.96)";
      ctx.lineWidth = baseLineW + 1.4;
      ctx.shadowColor = "rgba(246, 204, 102, 0.85)";
      ctx.shadowBlur = 10;
      ctx.stroke();
      ctx.restore();
    }

    // 4) 전직 패시브 노드 (시작 -> 소형 -> 주요 -> 강조 순으로 그려 겹침 시 핵심 노드가 항상 선명)
    const sortedForDraw = [...renderNodes].sort((a, b) => {
      const rank = (n: TreeLayoutNode) => {
        if (n.id === activeNodeId) return 4;
        if (n.id === selectedNodeId) return 3;
        if (n.type === "Keystone" || n.type === "Notable") return 2;
        if (n.isAscendancyStart || n.type === "AscendClassStart") return 0;
        return 1;
      };
      return rank(a.node) - rank(b.node);
    });

    for (const item of sortedForDraw) {
      const { node, baseR, frameMult, isSocket } = item;
      const sx = toScreenX(node.x);
      const sy = toScreenY(node.y);
      const r = Math.max(4.5, baseR * cam.zoom);

      const isHovered = hover?.node.id === node.id;
      const isExternal = externalHighlightNodeId === node.id;
      const isSelected = selectedNodeId === node.id;
      const isMatched = Boolean(matchedNodeIds?.has(node.id));
      const isFocused = isHovered || isExternal || isSelected;
      const dimmed = hasSearchFilter && !isMatched && !isFocused;

      ctx.save();
      if (dimmed) ctx.globalAlpha = 0.32;

      // 검색 일치 또는 호버/고정 선택 오라 링
      if (isFocused) {
        const ringR = r * Math.max(frameMult * 0.94, 1.2) + 3;
        ctx.save();
        ctx.beginPath();
        ctx.arc(sx, sy, ringR + 4, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(246, 206, 108, 0.22)";
        ctx.fill();
        ctx.beginPath();
        ctx.arc(sx, sy, ringR, 0, Math.PI * 2);
        ctx.strokeStyle = "#f8da84";
        ctx.lineWidth = Math.max(2.2, r * 0.16);
        ctx.shadowColor = "rgba(248, 214, 118, 0.9)";
        ctx.shadowBlur = 12;
        ctx.stroke();
        ctx.restore();
      } else if (isMatched) {
        const ringR = r * Math.max(frameMult * 0.92, 1.18) + 2.5;
        ctx.save();
        ctx.beginPath();
        ctx.arc(sx, sy, ringR + 3, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(52, 211, 153, 0.2)";
        ctx.fill();
        ctx.beginPath();
        ctx.arc(sx, sy, ringR, 0, Math.PI * 2);
        ctx.strokeStyle = "#34d399";
        ctx.lineWidth = Math.max(2, r * 0.14);
        ctx.shadowColor = "rgba(52, 211, 153, 0.8)";
        ctx.shadowBlur = 10;
        ctx.stroke();
        ctx.restore();
      }

      // 공식 스프라이트 아이콘 + 전직 전용 프레임
      const showActiveFrame = isFocused || isMatched;
      const iconRect = !isSocket ? resolveNodeIcon(node, manifest ?? null, true) : null;
      const frameRect = resolveNodeFrame(node, manifest ?? null, showActiveFrame, ascendancy);

      let drewIcon = false;
      let drewFrame = false;

      if (manifest && iconRect) {
        ctx.save();
        ctx.beginPath();
        ctx.arc(sx, sy, r, 0, Math.PI * 2);
        ctx.clip();
        ctx.fillStyle = "#0a0d15";
        ctx.fillRect(sx - r, sy - r, r * 2, r * 2);
        drewIcon = drawSpriteCentered(ctx, manifest, iconRect, sx, sy, r * 2.08, requestRedraw);
        ctx.restore();
      }

      if (manifest && frameRect) {
        drewFrame = drawSpriteCentered(
          ctx,
          manifest,
          frameRect,
          sx,
          sy,
          r * 2 * frameMult,
          requestRedraw,
        );
      }

      // 스프라이트 시트 로딩 중 폴백 원형 표현
      if (!drewIcon && !drewFrame) {
        ctx.beginPath();
        ctx.arc(sx, sy, r, 0, Math.PI * 2);
        ctx.fillStyle =
          node.type === "Notable" || node.type === "Keystone"
            ? "#2d2414"
            : node.isAscendancyStart || node.type === "AscendClassStart"
              ? "#3a2c16"
              : "#181b24";
        ctx.fill();
        ctx.strokeStyle = isFocused ? "#f8da84" : "#b89658";
        ctx.lineWidth = node.type === "Notable" || node.type === "Keystone" ? 2.4 : 1.5;
        ctx.stroke();
      }

      // 선택형(variantOptions)·무료(isFreeAllocate)·히든 해금 노드의 우측 상단 작은 상태 마커
      const hasVariant = Boolean(node.variantOptions?.length);
      const hasHiddenUnlock = Boolean(ascendancy.unlocksHiddenByNodeId.get(node.id)?.length);
      if ((hasVariant || node.isFreeAllocate || hasHiddenUnlock) && r >= 8) {
        const pipX = sx + r * 0.78;
        const pipY = sy - r * 0.78;
        const pipR = Math.max(3.2, Math.min(5.2, r * 0.24));
        ctx.beginPath();
        ctx.arc(pipX, pipY, pipR, 0, Math.PI * 2);
        ctx.fillStyle = hasHiddenUnlock
          ? "#34d399"
          : node.isFreeAllocate
            ? "#38bdf8"
            : "#c084fc";
        ctx.fill();
        ctx.strokeStyle = "#08090d";
        ctx.lineWidth = 1.4;
        ctx.stroke();
      }

      ctx.restore();
    }

    // 5) PoE 2 어쌔신 프로스페로의 동전 소켓 2칸
    if (coinSocketPlacements.length > 0) {
      drawAssassinCoinSockets(ctx, coinSocketPlacements, coinSheetImgRef.current, {
        toScreenX,
        toScreenY,
        zoom: cam.zoom,
        viewW,
        viewH,
        prosperoAllocated: true,
        hoveredKey: hoverCoin?.placement.key ?? null,
        alpha: hasSearchFilter && !hoverCoin ? 0.35 : 1,
      });
    }

    ctx.restore();
  }, [
    size.w,
    size.h,
    drawTick,
    game,
    ascendancy,
    activeEdgesList,
    manifest,
    accentRgb,
    renderNodes,
    coinSocketPlacements,
    activeNodeId,
    selectedNodeId,
    externalHighlightNodeId,
    hover?.node.id,
    hoverCoin?.placement.key,
    matchedNodeIds,
    hasSearchFilter,
    requestRedraw,
  ]);

  // 포인터 좌표 -> 가장 가까운 노드 히트 테스트 (모바일·터치 탭 시 히트 반경 22px로 확대)
  const hitTest = useCallback(
    (
      localX: number,
      localY: number,
      touchBoost = false,
    ): { node: TreeLayoutNode; sx: number; sy: number; r: number } | null => {
      const cam = camRef.current;
      const cx = size.w / 2;
      const cy = size.h / 2;
      let best: { node: TreeLayoutNode; sx: number; sy: number; r: number; dist: number } | null = null;
      const minHitR = touchBoost ? 22 : 14;

      for (const item of renderNodes) {
        const sx = (item.node.x - cam.x) * cam.zoom + cx;
        const sy = (item.node.y - cam.y) * cam.zoom + cy;
        const visualR = Math.max(5, item.baseR * cam.zoom);
        const hitR = Math.max(visualR * Math.min(item.frameMult, 1.35), minHitR);
        const dist = Math.hypot(localX - sx, localY - sy);
        if (dist <= hitR && (!best || dist < best.dist)) {
          best = { node: item.node, sx, sy, r: visualR, dist };
        }
      }
      return best ? { node: best.node, sx: best.sx, sy: best.sy, r: best.r } : null;
    },
    [renderNodes, size.w, size.h],
  );

  // 마우스 휠 확대·축소 (기본 맞춤 배율에서 축소·모바일 뷰에서는 페이지 스크롤을 방해하지 않는다)
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const onWheel = (e: WheelEvent) => {
      if (compact && camRef.current.zoom <= fitZoomRef.current * 1.03) return;
      const cam = camRef.current;
      const factor = e.deltaY < 0 ? 1.14 : 1 / 1.14;
      const minZoom = fitZoomRef.current;
      const maxZoom = fitZoomRef.current * 3.4;
      const nextZoom = Math.max(minZoom, Math.min(maxZoom, cam.zoom * factor));
      if (Math.abs(nextZoom - cam.zoom) < 1e-6) return;
      e.preventDefault();

      const rect = canvas.getBoundingClientRect();
      const localX = e.clientX - rect.left;
      const localY = e.clientY - rect.top;
      const worldX = (localX - rect.width / 2) / cam.zoom + cam.x;
      const worldY = (localY - rect.height / 2) / cam.zoom + cam.y;
      camRef.current = {
        zoom: nextZoom,
        x: worldX - (localX - rect.width / 2) / nextZoom,
        y: worldY - (localY - rect.height / 2) / nextZoom,
      };
      setIsZoomed(nextZoom > fitZoomRef.current * 1.03);
      setHover(null);
      setHoverCoin(null);
      requestRedraw();
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
  }, [compact, requestRedraw]);

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0) return;
    // 터치·모바일 기본 맞춤 배율에서는 드래그 패닝을 잠가 한 손가락 세로 스와이프가 페이지 스크롤을 방해하지 않게 한다.
    const isTouchOrCompact = e.pointerType !== "mouse" || compact;
    const canPan = !isTouchOrCompact || camRef.current.zoom > fitZoomRef.current * 1.03;
    if (canPan) {
      e.currentTarget.setPointerCapture(e.pointerId);
    }
    dragRef.current = {
      active: true,
      canPan,
      moved: false,
      startX: e.clientX,
      startY: e.clientY,
      camX: camRef.current.x,
      camY: camRef.current.y,
      pointerId: e.pointerId,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const drag = dragRef.current;

    if (drag.active) {
      const dx = e.clientX - drag.startX;
      const dy = e.clientY - drag.startY;
      if (!drag.moved && Math.hypot(dx, dy) > 6) {
        drag.moved = true;
        if (drag.canPan) {
          setDragging(true);
          setHover(null);
          setHoverCoin(null);
        }
      }
      if (drag.moved && drag.canPan) {
        const zoom = camRef.current.zoom;
        camRef.current = {
          ...camRef.current,
          x: drag.camX - dx / zoom,
          y: drag.camY - dy / zoom,
        };
        requestRedraw();
        return;
      }
      if (drag.moved) return;
    }

    if (compact || e.pointerType !== "mouse" || !supportsFineHover()) return;
    const rect = canvas.getBoundingClientRect();
    const localX = e.clientX - rect.left;
    const localY = e.clientY - rect.top;
    if (coinSocketPlacements.length > 0) {
      const cam = camRef.current;
      const wx = cam.x + (localX - size.w / 2) / cam.zoom;
      const wy = cam.y + (localY - size.h / 2) / cam.zoom;
      const cHit = hitTestAssassinCoinSocket(coinSocketPlacements, wx, wy, cam.zoom, false);
      if (cHit) {
        setHover((prev) => (prev ? null : prev));
        const sx = (cHit.wx - cam.x) * cam.zoom + size.w / 2;
        const sy = (cHit.wy - cam.y) * cam.zoom + size.h / 2;
        const clientX = rect.left + sx;
        const clientY = rect.top + sy;
        const radiusPx = Math.max(8, cHit.radius * cam.zoom);
        setHoverCoin((prev) =>
          prev &&
          prev.placement.key === cHit.key &&
          Math.abs(prev.clientX - clientX) < 1 &&
          Math.abs(prev.clientY - clientY) < 1
            ? prev
            : { placement: cHit, clientX, clientY, radiusPx },
        );
        return;
      }
    }
    setHoverCoin((prev) => (prev ? null : prev));
    const hit = hitTest(localX, localY);
    if (!hit) {
      setHover((prev) => (prev ? null : prev));
      return;
    }
    const clientX = rect.left + hit.sx;
    const clientY = rect.top + hit.sy;
    setHover((prev) =>
      prev &&
      prev.node.id === hit.node.id &&
      Math.abs(prev.clientX - clientX) < 1 &&
      Math.abs(prev.clientY - clientY) < 1
        ? prev
        : { node: hit.node, clientX, clientY, nodeRadiusPx: hit.r },
    );
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const drag = dragRef.current;
    if (!drag.active) return;
    const wasDrag = drag.moved;
    drag.active = false;
    drag.moved = false;
    setDragging(false);
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    if (wasDrag) return;

    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const touchBoost = compact || e.pointerType !== "mouse";
    const hit = hitTest(e.clientX - rect.left, e.clientY - rect.top, touchBoost);
    onSelectNode?.(hit ? hit.node : null);
  };

  const handlePointerCancel = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const drag = dragRef.current;
    if (!drag.active) return;
    drag.active = false;
    drag.moved = false;
    setDragging(false);
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
  };

  const handlePointerLeave = () => {
    if (!dragRef.current.active) {
      setHover(null);
      setHoverCoin(null);
    }
  };

  const zoomBy = (factor: number) => {
    const cam = camRef.current;
    const minZoom = fitZoomRef.current;
    const maxZoom = fitZoomRef.current * 3.4;
    const nextZoom = Math.max(minZoom, Math.min(maxZoom, cam.zoom * factor));
    camRef.current = {
      ...cam,
      zoom: nextZoom,
    };
    setIsZoomed(nextZoom > fitZoomRef.current * 1.03);
    setHover(null);
    setHoverCoin(null);
    requestRedraw();
  };

  const resetView = () => {
    if (size.w <= 0 || size.h <= 0) return;
    const fit = computeFitCamera(size.w, size.h);
    fitZoomRef.current = fit.zoom;
    camRef.current = fit;
    setIsZoomed(false);
    setHover(null);
    setHoverCoin(null);
    requestRedraw();
  };

  // 호버 툴팁을 노드 우측(공간 부족 시 좌측)에 뷰포트 경계 안쪽으로 정렬
  useLayoutEffect(() => {
    const target = hover
      ? { el: tooltipRef.current, clientX: hover.clientX, clientY: hover.clientY, radiusPx: hover.nodeRadiusPx }
      : hoverCoin
        ? { el: coinTooltipRef.current, clientX: hoverCoin.clientX, clientY: hoverCoin.clientY, radiusPx: hoverCoin.radiusPx }
        : null;
    if (!target?.el) return;
    const el = target.el;
    const position = () => {
      const { width, height } = el.getBoundingClientRect();
      const pad = 10;
      const gap = Math.max(18, target.radiusPx + 14);
      const rightX = target.clientX + gap;
      const leftX = target.clientX - gap - width;
      const left = rightX + width <= window.innerWidth - pad ? rightX : leftX;
      const clampedLeft = Math.max(pad, Math.min(left, window.innerWidth - width - pad));
      const clampedTop = Math.max(
        pad,
        Math.min(target.clientY - Math.min(height * 0.35, 80), window.innerHeight - height - pad),
      );
      el.style.left = `${Math.round(clampedLeft)}px`;
      el.style.top = `${Math.round(clampedTop)}px`;
      el.style.visibility = "visible";
    };
    position();
    const ro = new ResizeObserver(position);
    ro.observe(el);
    return () => ro.disconnect();
  }, [hover, hoverCoin]);

  const useTouchCopy = compact || !supportsFineHover();
  const hintText = !useTouchCopy
    ? lang === "ko"
      ? "노드에 마우스를 올리면 상세 효과가 표시됩니다 · 클릭 고정 · 휠 확대/드래그 이동"
      : lang === "ja"
        ? "ノードにカーソルを合わせると効果を表示 · クリックで固定 · ホイール拡大/ドラッグ移動"
        : "Hover any node for in-game tooltip · Click to pin · Wheel zoom & drag to pan"
    : isZoomed
      ? lang === "ko"
        ? "노드 탭으로 효과 확인 · 드래그로 이동 · 맞춤 버튼으로 초기화"
        : lang === "ja"
          ? "タップで効果表示 · ドラッグ移動 · 全体表示でリセット"
          : "Tap node for stats · Drag to pan · Tap Fit to reset"
      : lang === "ko"
        ? "노드를 탭하면 상세 효과가 표시됩니다 · + 버튼으로 확대"
        : lang === "ja"
          ? "ノードをタップすると効果を表示 · + ボタンで拡大"
          : "Tap any node to inspect stats · Tap + to zoom in";

  const zoomInLabel = lang === "ko" ? "확대" : lang === "ja" ? "拡大" : "Zoom in";
  const zoomOutLabel = lang === "ko" ? "축소" : lang === "ja" ? "縮小" : "Zoom out";
  const resetLabel = lang === "ko" ? "전체 맞추기" : lang === "ja" ? "全体表示" : "Fit tree";
  const resetShortLabel = lang === "ko" ? "맞춤" : lang === "ja" ? "全体" : "Fit";
  const zoomGroupLabel = lang === "ko" ? "트리 확대·축소 제어" : lang === "ja" ? "ツリー拡大・縮小" : "Tree zoom controls";
  const canvasAriaLabel =
    lang === "ko"
      ? `${ascendancy.name} 어센던시 패시브 트리`
      : lang === "ja"
        ? `${ascendancy.name} アセンダンシーパッシブツリー`
        : `${ascendancy.name} passive skill tree`;

  const hoverHiddenUnlocks = hover
    ? ascendancy.unlocksHiddenByNodeId.get(hover.node.id)
    : undefined;
  // 대체 전직(Abyssal Lich)·내부명 전직(Warden/Raider)·혈통(Trialmaster) 툴팁 부제에 실제 전직 표시명을 반영한다.
  const hoverTooltipNode = useMemo(
    () => (hover ? { ...hover.node, ascendancy: ascendancy.name } : null),
    [hover, ascendancy.name],
  );

  return (
    <div className="db-asc-canvas-wrap">
      <div
        ref={containerRef}
        className={
          "db-asc-canvas-stage" +
          (dragging ? " is-dragging" : "") +
          (hover || hoverCoin ? " is-hovering" : "") +
          (isZoomed ? " is-zoomed" : "")
        }
        data-ascendancy={ascendancy.slug}
      >
        <canvas
          ref={canvasRef}
          className="db-asc-canvas"
          aria-label={canvasAriaLabel}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerCancel={handlePointerCancel}
          onPointerLeave={handlePointerLeave}
          onDoubleClick={resetView}
        />

        <div className="db-asc-canvas-controls" role="group" aria-label={zoomGroupLabel}>
          <button type="button" onClick={() => zoomBy(1.22)} title={zoomInLabel} aria-label={zoomInLabel}>
            <Plus size={16} aria-hidden="true" />
          </button>
          <button type="button" onClick={() => zoomBy(1 / 1.22)} title={zoomOutLabel} aria-label={zoomOutLabel}>
            <Minus size={16} aria-hidden="true" />
          </button>
          <button
            type="button"
            className={compact && isZoomed ? "db-asc-reset-pill" : undefined}
            onClick={resetView}
            title={resetLabel}
            aria-label={resetLabel}
          >
            <Maximize2 size={15} aria-hidden="true" />
            {compact && isZoomed && <span>{resetShortLabel}</span>}
          </button>
        </div>

        {hover && hoverTooltipNode &&
          createPortal(
            <div
              ref={tooltipRef}
              className="db-hover-box db-asc-hover-box"
              data-preview={`class-node:${hover.node.id}`}
              inert
            >
              <PoePassiveTooltip
                game={game}
                node={hoverTooltipNode}
                assets={manifest}
                unlocksHiddenNodes={hoverHiddenUnlocks}
              />
            </div>,
            document.body,
          )}

        {hoverCoin && !hover &&
          createPortal(
            <div
              ref={coinTooltipRef}
              className="db-hover-box db-asc-hover-box"
              inert
            >
              <div className="poe-quest-tooltip is-active db-coin-tooltip">
                <div className="poe-quest-plaque-wrap">
                  <div className="poe-quest-plaque">
                    <span className="poe-quest-title">
                      {lang === "ko"
                        ? `프로스페로의 동전 ${hoverCoin.placement.slotIndex}`
                        : lang === "ja"
                          ? `プロスペロのコイン ${hoverCoin.placement.slotIndex}`
                          : hoverCoin.placement.slotName}
                    </span>
                  </div>
                </div>
                <div className="poe-quest-tooltip-body">
                  <div className="poe-quest-check-stats">
                    <div className="poe-quest-stat-line is-centered">
                      {lang === "ko"
                        ? "프로스페로의 칼날 할당 시 프로스페로의 동전을 최대 2개까지 장착할 수 있습니다."
                        : lang === "ja"
                          ? "「プロスペロの刃」を割り当てると、プロスペロのコインを最大2個まで装着できます。"
                          : "Allocate Prospero's Blade to socket up to 2 Prospero's Coins here."}
                    </div>
                  </div>
                  <div className="poe-quest-unlock">
                    <PoeDivider tone="gold" />
                    <div className="poe-quest-unlock-meta">
                      <span className="poe-quest-unlock-label">
                        {lang === "ko" ? "전직 소켓" : lang === "ja" ? "アセンダンシーソケット" : "Ascendancy Socket"}
                      </span>
                      <span className="poe-quest-unlock-sep" aria-hidden="true">·</span>
                      <span className="poe-quest-act">
                        {lang === "ko" ? "어쌔신 — 프로스페로의 칼날" : "Assassin — Prospero's Blade"}
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </div>,
            document.body,
          )}
      </div>
      <div className="db-asc-canvas-hint">{hintText}</div>
    </div>
  );
};
