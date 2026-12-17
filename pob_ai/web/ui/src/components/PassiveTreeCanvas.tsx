// PoE1 / PoE2 패시브 트리 60fps HTML5 Canvas 인터랙티브 렌더러 (공식 노드 아이콘·프레임 + 3안 Diff 오버레이)

import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  Calculator,
  Compass,
  FolderDown,
  HelpCircle,
  Maximize2,
  Minus,
  Plus,
  Search,
  Target,
  X,
} from "lucide-react";
import { api, isServerBusyError } from "../api";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import {
  isAttributeOptionUnlocked,
  isFreeWeaponMastery,
  isPassiveUnlocked,
  isWeaponMasteryLocked,
  isVariantPlaceholder,
  isVariantRequirementVisible,
  passivePrerequisites,
  passiveUnlockAscendancy,
} from "../passiveNodeUnlock";
import {
  GrantedSkillChipModeProvider,
  GrantedSkillDetailCard,
  useGrantedSkillTooltip,
  type SkillInspectPayload,
} from "./GrantedSkillTooltipContext";
import { PassiveChoicePanel } from "./PassiveChoicePanel";
import { indexPassiveNodes, matchPassiveNodes } from "./passiveTreeSearch";
import { attributeOptionLabel, attributeOptionTone, attributeUnlockNodeIds } from "./passiveAttributeOptions";
import { resolveTreeAscendancies } from "./passiveTreeAscendancy";
import { PresetControls } from "./PresetControls";
import { PobLoadMask } from "./PobLoadMask";
import { formatHistoryAction } from "../sessionStorage";
import poe2AssassinCoinSocketsUrl from "../assets/sprites/poe2-assassin-coin-sockets.webp";
import poe2MainCircleBonusesUrl from "../assets/sprites/poe2-main-circle-bonuses.webp";
import poe2QuestMedallionsUrl from "../assets/sprites/poe2-quest-medallions.webp";
import { AssassinCoinSocketPopover } from "./AssassinCoinSocketPopover";
import {
  PROSPEROS_BLADE_NODE_ID,
  computeAssassinCoinSocketPlacements,
  drawAssassinCoinSockets,
  hitTestAssassinCoinSocket,
  isProsperoCoinSlotEntry,
  resolveCoinSocketVisualState,
  type AssassinCoinSocketPlacement,
} from "./poe2AssassinCoinSockets";
import {
  MEDALLION_GLOW_SIZE,
  MEDALLION_ICON_SIZE,
  MEDALLION_WORLD_SIZE,
  QUEST_MEDALLION_SPRITES,
  computeQuestMedallionPlacements,
  hitTestQuestMedallion,
  resolveQuestMedallionState,
  type QuestMedallionDef,
  type QuestMedallionPlacement,
  type QuestMedallionSpriteKey,
} from "./poe2QuestMedallions";
import { PoeRedoRuneIcon, PoeUndoRuneIcon } from "./PoeIcons";
import { PoeKeywordText, usePoeKeywords } from "./PoeKeywords";
import {
  getPassiveSpecialBadges,
  PoeDivider,
  PoeItemTooltip,
  PoePassiveTooltip,
  type PassiveSpecialBadgeTone,
} from "./PoeTooltip";
import type {
  BuildPresetsState,
  BuildState,
  GameId,
  NodeDeltaResponse,
  PresetScope,
  SelectPresetRequest,
  SessionHistoryInfo,
  SinTreeOverlay,
  SlotEntry,
  TreeAssetManifest,
  TreeAttributeOption,
  TreeLayout,
  TreeLayoutNode,
  TreeSpriteRect,
  TreeSyncStatus,
  TreeVariantChoice,
  VariantResult,
  WeaponSetAllocMode,
  WeaponSetNumber,
} from "../types";

// 노드 위에 커서가 멈춘 뒤 툴팁을 띄우기까지의 시간: 트리를 훑고 지나갈 때 툴팁이 연달아 뜨며 깜빡이지 않게 한다
const HOVER_DWELL_MS = 140;
// 툴팁이 뜬 뒤 PoB 할당·해제 변화량을 서버에 묻기까지의 시간 (멈춘 뒤 합계 약 420ms, 캐시 적중 시 즉시)
const NODE_DELTA_DEBOUNCE_MS = 280;
// 휠 확대·축소 직후와 드래그를 마친 직후 호버를 쉬는 시간
const WHEEL_HOVER_COOLDOWN_MS = 320;
const DRAG_HOVER_COOLDOWN_MS = 220;
// 잠긴 속성 선택지 버튼: 누를 수 없음을 흐린 색과 커서로 보인다
const LOCKED_ATTRIBUTE_STYLE: React.CSSProperties = { opacity: 0.45, cursor: "not-allowed" };
// 호버 대기 중 이 픽셀 이상 움직이면 이동 중으로 보고 대기 타이머를 다시 잰다
const HOVER_SETTLE_MOVE_PX = 5;
// 패닝·줌 종료 후 고화질(imageSmoothingQuality="high") 정지 프레임 1회 보정까지 대기 시간
const INTERACT_SETTLE_MS = 120;
const NODE_SPRITE_MIN_RADIUS = 2.8;
const ZOOM_IN_STEP = 1.25;
// 계산 슬롯 포화(503 server_busy) 때 호버 미리보기를 쉬는 시간: Retry-After(기본 10초)에서 시작해
// 연속이면 두 배씩 늘리고 60초에서 멈춘다. 한 번이라도 성공하면 처음부터 다시 센다.
const DELTA_BUSY_BASE_SEC = 10;
const DELTA_BUSY_MAX_SEC = 60;
// 「호버 수치 계산」 토글 저장 키 (기본 OFF, 명시적 "on"일 때만 서버 계산 요청)
const HOVER_DELTA_STORAGE_KEY = "pob_ai_tree_hover_delta_v1";
// 미리보기 중인 노드와 배경 문양의 원본 알파를 유지하며 녹색으로 착색한다.
const UNLOCK_PREVIEW_FILTER = "sepia(1) saturate(3) hue-rotate(78deg)";
// 단계 비교·추천 오버레이 시 노드 아이콘·프레임 자체를 선명한 녹색/시안/적색으로 직접 착색
const DIFF_ADDED_GREEN_FILTER = "sepia(1) saturate(3.5) hue-rotate(84deg) brightness(1.12)";
const DIFF_ADDED_CYAN_FILTER = "sepia(1) saturate(3.5) hue-rotate(148deg) brightness(1.14)";
const DIFF_REFUNDED_RED_FILTER = "sepia(1) saturate(4.4) hue-rotate(-46deg) brightness(1.04)";

// 특수·히든 패시브 캔버스 라벨·링 공용 팔레트 (툴팁 배지 톤과 통일)
const SPECIAL_CANVAS_COLORS: Record<
  PassiveSpecialBadgeTone,
  { fill: string; stroke: string; text: string }
> = {
  oracle: {
    fill: "rgba(6, 78, 59, 0.90)",
    stroke: "rgba(52, 211, 153, 0.78)",
    text: "#a7f3d0",
  },
  conditional: {
    fill: "rgba(46, 16, 101, 0.90)",
    stroke: "rgba(167, 139, 250, 0.82)",
    text: "#ddd6fe",
  },
  anoint: {
    fill: "rgba(69, 26, 3, 0.90)",
    stroke: "rgba(251, 191, 36, 0.78)",
    text: "#fde68a",
  },
  sinister: {
    fill: "rgba(76, 5, 25, 0.92)",
    stroke: "rgba(251, 113, 133, 0.82)",
    text: "#fecdd3",
  },
  free: {
    fill: "rgba(12, 74, 110, 0.90)",
    stroke: "rgba(56, 189, 248, 0.78)",
    text: "#bae6fd",
  },
};

type HoverTarget = { node: TreeLayoutNode; sx: number; sy: number; isCenterCopy?: boolean };

interface PrecomputedEdge {
  a: TreeLayoutNode;
  b: TreeLayoutNode;
  orbitX: number | null;
  orbitY: number | null;
  ascendancy: string | null;
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
}

interface RenderableNode {
  node: TreeLayoutNode;
  baseR: number;
  frameMult: number;
  isSocket: boolean;
}

const isSameHoverTarget = (a: HoverTarget, b: HoverTarget) =>
  a.node.id === b.node.id && Boolean(a.isCenterCopy) === Boolean(b.isCenterCopy);

function loadHoverDeltaEnabled(): boolean {
  try {
    return window.localStorage.getItem(HOVER_DELTA_STORAGE_KEY) === "on";
  } catch {
    // 저장소를 읽을 수 없는 브라우저(프라이빗 모드 등)는 기본값(OFF)
    return false;
  }
}

interface Props {
  visible: boolean;
  readOnly?: boolean;
  pickNodeMode?: boolean;
  onPickNode?: (node: TreeLayoutNode) => void;
  modifiedNodeOverrides?: Record<string, { name?: string; stats?: string[] }>;
  sessionId?: string;
  buildState?: BuildState;
  deltaSignature?: string;
  layout: TreeLayout | null;
  allocatedIds: number[];
  slots?: SlotEntry[];
  weaponSets?: Record<string, WeaponSetNumber>;
  dormantWeaponSets?: Record<string, WeaponSetNumber>;
  attributeChoices?: Record<string, { name: string; icon?: string | null; stats?: string[] }>;
  variantChoices?: Record<string, TreeVariantChoice>;
  masterySelections?: Record<string, number>;
  activeWeaponSet?: WeaponSetNumber;
  weaponSetCount?: 2 | 3;
  allocMode?: WeaponSetAllocMode;
  onChangeAllocMode?: (mode: WeaponSetAllocMode) => void;
  treePoints?: Record<string, number>;
  selectedClass?: string | null;
  selectedAscendancy?: string | null;
  secondaryAscendancy?: string | null;
  hasBloodline?: boolean;
  level?: number;
  diffVariant?: VariantResult | null;
  focusDiffSignal?: number;
  sinOverlay?: SinTreeOverlay | null;
  sinHighlight?: { ids: number[]; seq: number } | null;
  onClearSinHighlight?: () => void;
  onToggleNode?: (
    node: TreeLayoutNode,
    currentlyAllocated: boolean,
    opts?: {
      attribute?: string;
      attributeIndex?: number;
      weaponSet?: WeaponSetAllocMode;
      masteryEffect?: number;
      variantEffect?: number;
    },
  ) => void;
  onOpenItemSlot?: (slotName: string) => void;
  onRefreshState?: (next: BuildState) => void;
  onError?: (msg: string) => void;
  onChangeCharacter?: (
    patch: {
      className?: string;
      ascendancy?: string;
      bloodline?: string;
      level?: number;
      activeWeaponSet?: WeaponSetNumber;
    },
    thenAllocateNodeId?: number,
  ) => void;
  history?: SessionHistoryInfo;
  onUndo?: () => void;
  onRedo?: () => void;
  presets?: BuildPresetsState;
  onSelectPreset?: (body: SelectPresetRequest) => void;
  onOpenPresetManager?: (scope: PresetScope) => void;
  treeSyncStatus?: TreeSyncStatus;
  configValues?: Record<string, unknown>;
  onUpdateConfig?: (body: { values: Record<string, unknown> }) => Promise<unknown> | void;
  onExportBuildPlanner?: () => void;
  exportingBuildFile?: boolean;
  busy?: boolean;
}

interface LoadedAtlas {
  game: GameId;
  treeVersion: string;
  manifest: TreeAssetManifest;
  images: Record<string, HTMLImageElement>;
  byUrl: Map<string, HTMLImageElement>;
  retriedStale?: boolean;
}

// 게임·트리 버전별 스프라이트 매니페스트 및 이미지 캐시 (핫픽스 버전 변경 시 자동 재검증)
const atlasCache = new Map<string, LoadedAtlas>();
const atlasPending = new Map<string, Promise<LoadedAtlas | null>>();
// 패시브 트리 주얼 소켓에 장착된 주얼 WebP 아트워크 이미지 캐시
const jewelImageCache = new Map<string, HTMLImageElement>();

function ensureJewelImage(url: string, onReady: () => void): HTMLImageElement | null {
  if (!url) return null;
  let img = jewelImageCache.get(url);
  if (!img) {
    img = new Image();
    img.decoding = "async";
    img.addEventListener("load", onReady, { once: true });
    img.src = url;
    jewelImageCache.set(url, img);
    return null;
  }
  if (!img.complete) {
    img.addEventListener("load", onReady, { once: true });
    return null;
  }
  return img.naturalWidth > 0 ? img : null;
}

function jewelRarityStroke(rarity?: string): string {
  const r = (rarity || "").toUpperCase();
  if (r === "UNIQUE" || r === "RELIC") return "#d97736";
  if (r === "RARE") return "#f5df78";
  if (r === "MAGIC") return "#8888ff";
  return "#cbd5e1";
}

function ensureSheetImage(
  atlas: LoadedAtlas,
  sheetKey: string,
  onImageReady: (() => void) | null,
  onStaleError: () => void,
): HTMLImageElement | null {
  const url = api.treeAssetSheetUrl(atlas.manifest, sheetKey);
  if (!url) return null;
  const cached = atlas.images[sheetKey] ?? atlas.byUrl.get(url);
  const img = cached ?? new Image();
  if (!cached || !img.complete) {
    if (onImageReady) img.addEventListener("load", onImageReady, { once: true });
    img.addEventListener("error", onStaleError, { once: true });
  }
  if (!cached) {
    img.decoding = "async";
    if (!onImageReady) img.fetchPriority = "low";
    img.src = url;
    atlas.byUrl.set(url, img);
  }
  atlas.images[sheetKey] = img;
  return img;
}

function getOrLoadAtlas(game: GameId, treeVersion: string, refresh = false): Promise<LoadedAtlas | null> {
  const key = `${game}:${treeVersion}`;
  const pending = atlasPending.get(key);
  if (pending) return pending;
  const previous = atlasCache.get(key);
  if (previous && !refresh) return Promise.resolve(previous);
  const request = api.treeAssetsManifest(game, treeVersion, refresh).then((manifest) => {
    const atlas: LoadedAtlas = {
      game, treeVersion, manifest, images: {},
      byUrl: new Map([...(previous?.byUrl ?? [])].filter(([, img]) => !img.complete || img.naturalWidth > 0)),
      retriedStale: refresh,
    };
    atlasCache.set(key, atlas);
    return atlas;
  }, () => previous ?? null).finally(() => atlasPending.delete(key));
  atlasPending.set(key, request);
  return request;
}

function resolveNodeIcon(
  node: TreeLayoutNode,
  manifest: TreeAssetManifest | null,
  active: boolean,
  canAlloc: boolean,
): TreeSpriteRect | null {
  if (!manifest) return null;
  const icons = manifest.icons;

  // PoE2 OnlyImage는 클러스터 뒤 배경 워터마크(activeEffectImage) 전용 — 일반 노드 아이콘 폴백 금지
  if (node.type === "OnlyImage") {
    const imgKey = node.activeEffectImage;
    if (!imgKey) return null;
    const entry = icons[imgKey];
    return entry ? entry.active || entry.inactive || null : null;
  }

  // 마스터리 노드는 activeIcon / inactiveIcon을 우선 참조
  if (node.type === "Mastery") {
    const activeEntry = node.activeIcon ? icons[node.activeIcon] : undefined;
    const inactiveEntry = node.inactiveIcon ? icons[node.inactiveIcon] : undefined;
    const genericEntry = node.icon ? icons[node.icon] : undefined;
    if (active) {
      return (
        activeEntry?.selected ||
        activeEntry?.active ||
        genericEntry?.selected ||
        genericEntry?.active ||
        inactiveEntry?.active ||
        genericEntry?.inactive ||
        null
      );
    }
    if (canAlloc) {
      return (
        inactiveEntry?.connected ||
        genericEntry?.connected ||
        inactiveEntry?.inactive ||
        genericEntry?.inactive ||
        activeEntry?.active ||
        null
      );
    }
    return (
      inactiveEntry?.inactive ||
      genericEntry?.inactive ||
      activeEntry?.inactive ||
      genericEntry?.active ||
      null
    );
  }

  const key = active
    ? node.iconKey || node.activeIcon || node.icon || node.inactiveIcon
    : node.iconKey || node.inactiveIcon || node.icon || node.activeIcon;
  if (!key) return null;
  const entry = icons[key] || (node.icon ? icons[node.icon] : undefined);
  if (!entry) return null;
  return active ? entry.active || entry.inactive || null : entry.inactive || entry.active || null;
}

function resolveNodeFrame(
  node: TreeLayoutNode,
  manifest: TreeAssetManifest | null,
  active: boolean,
  canAlloc: boolean,
  selectedAscendancy?: string | null,
): TreeSpriteRect | null {
  if (!manifest || node.type === "OnlyImage") return null;
  const pick = (group?: {
    alloc?: TreeSpriteRect | null;
    unalloc?: TreeSpriteRect | null;
    canAlloc?: TreeSpriteRect | null;
  }): TreeSpriteRect | null => {
    if (!group) return null;
    if (active) return group.alloc || group.canAlloc || group.unalloc || null;
    if (canAlloc) return group.canAlloc || group.unalloc || group.alloc || null;
    return group.unalloc || group.canAlloc || group.alloc || null;
  };

  // Track A의 개별 노드 frameKey가 있으면 최우선 적용 (PoE2 전직·Oracle·특수 소켓 등)
  const rawExplicitKey = node.frameKey || node.frame;
  let explicitKey = rawExplicitKey;
  // 브라우저·CDN stale-while-revalidate 캐시에 구버전 PoE2 tree-layout(frameKey)이 남아 있어도
  // 원본 PoE2 원형 소켓(Sinister/Delirium/Lich/AbyssLich)으로 즉시 매핑한다.
  if (rawExplicitKey === "BlightedNotableFrameAllocated" && node.type === "Socket") {
    const targetKey = node.name === "Zarokh's Gift" ? "DeliriumSocket" : "SinisterSocket";
    if (manifest.frames[targetKey]) explicitKey = targetKey;
  } else if (
    (rawExplicitKey === "JewelSocketAltActive" || rawExplicitKey === "LichSocket") &&
    node.containsJewelSocket
  ) {
    const targetKey =
      selectedAscendancy === "Abyssal Lich" && manifest.frames.AbyssLichSocket
        ? "AbyssLichSocket"
        : manifest.frames.LichSocket
          ? "LichSocket"
          : rawExplicitKey;
    explicitKey = targetKey;
  }
  if (explicitKey && manifest.frames[explicitKey]) {
    const custom = pick(manifest.frames[explicitKey]);
    if (custom) return custom;
  }

  if (node.ascendancy) {
    const asc = manifest.ascendancyFrames?.[node.ascendancy];
    const isLarge = node.type === "Notable" || node.type === "Keystone" || node.isAscendancyStart;
    const fromAsc = pick(isLarge ? asc?.large : asc?.small);
    if (fromAsc) return fromAsc;
    const fromGenericAsc = pick(manifest.frames[isLarge ? "AscendNotable" : "AscendNormal"]);
    if (fromGenericAsc) return fromGenericAsc;
  }

  return pick(manifest.frames[node.type]);
}

function drawSpriteCentered(
  ctx: CanvasRenderingContext2D,
  sheetImage: (key: string) => HTMLImageElement | null,
  rect: TreeSpriteRect | null,
  cx: number,
  cy: number,
  diameter: number,
): boolean {
  if (!rect || rect.w <= 0 || rect.h <= 0) return false;
  const img = sheetImage(rect.sheet);
  if (!img || !img.complete || img.naturalWidth === 0) return false;
  const scale = diameter / Math.max(rect.w, rect.h);
  const dw = rect.w * scale;
  const dh = rect.h * scale;
  ctx.drawImage(img, rect.x, rect.y, rect.w, rect.h, cx - dw / 2, cy - dh / 2, dw, dh);
  return true;
}

function drawBadgeBackground(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  width: number,
  height: number,
  radius: number,
) {
  ctx.beginPath();
  if (typeof ctx.roundRect === "function") ctx.roundRect(x, y, width, height, radius);
  else ctx.rect(x, y, width, height);
  ctx.fill();
  ctx.stroke();
}

// PoB1 / PoB2 원본 PassiveTree.lua GetNodeTargetSize 및 DrawAsset 비율 준수
function getNodeRadiusMetrics(
  n: TreeLayoutNode,
  game: GameId = "poe2",
): { baseR: number; frameMult: number } {
  if (game === "poe2") {
    // PoB2 PassiveTree.lua:821-879 (DrawAsset은 width를 반지름으로 그려 지름 = width * 2)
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
    if (n.ascendancy) {
      if (n.type === "Normal") {
        // PoB2 어센던시 소형 노드: 아이콘 반지름 37, 전용 프레임 반지름 80 (Ø160)
        return { baseR: 37, frameMult: 80 / 37 };
      }
      // PoB2 어센던시 주요 노드: 아이콘 반지름 54, 전용 프레임 반지름 100 (Ø200)
      return { baseR: 54, frameMult: 100 / 54 };
    }
    if (n.type === "Notable") {
      return { baseR: 54, frameMult: 80 / 54 };
    }
    if (n.type === "ClassStart") {
      return { baseR: 37, frameMult: 1.0 };
    }
    // PoB2 일반 소형 노드: 아이콘 반지름 37, 프레임 반지름 54 (Ø108)
    return { baseR: 37, frameMult: 54 / 37 };
  }

  // PoE1 PassiveTreeView.lua:1306 (DrawAsset = sprite.w * 1.33 반지름 기준)
  if (n.isAscendancyStart || n.type === "AscendClassStart") {
    return { baseR: 42, frameMult: 1.0 };
  }
  if (n.type === "Keystone") {
    return { baseR: 72, frameMult: 110 / 72 };
  }
  if (n.type === "Socket" || n.containsJewelSocket) {
    return { baseR: 62, frameMult: 78 / 62 };
  }
  if (n.type === "Mastery") {
    return { baseR: 56, frameMult: 70 / 56 };
  }
  if (n.type === "Notable") {
    // PoE1 어센던시·블러드라인 주요 노드는 일반 주요(77)보다 큰 전용 프레임(82)
    return n.ascendancy
      ? { baseR: 54, frameMult: 82 / 54 }
      : { baseR: 50, frameMult: 77 / 50 };
  }
  if (n.type === "ClassStart") {
    return { baseR: 50, frameMult: 1.4 };
  }
  return n.ascendancy
    ? { baseR: 38, frameMult: 56 / 38 }
    : { baseR: 36, frameMult: 52 / 36 };
}

// 실제 마우스(호버 가능 + 정밀 포인터) 환경인지 판별 — 모바일/태블릿/DevTools 모바일 에뮬레이션은 false
function supportsFineMouseHover(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return true;
  }
  return window.matchMedia("(hover: hover) and (pointer: fine)").matches;
}

// 하단 터치 인스펙트 카드 사용 여부 판별
// PC 마우스(hover: hover & pointer: fine)에서는 창 너비가 좁아도 기존 데스크톱 클릭·플로팅 툴팁 동작 유지
function shouldUseTouchInspectSheet(pointerType: string): boolean {
  if (pointerType === "touch") return true;
  if (pointerType === "mouse" || pointerType === "pen") {
    return (
      !supportsFineMouseHover() &&
      typeof window !== "undefined" &&
      window.innerWidth <= 860
    );
  }
  return !supportsFineMouseHover();
}

export const PassiveTreeCanvas: React.FC<Props> = ({
  visible,
  readOnly = false,
  pickNodeMode = false,
  onPickNode,
  modifiedNodeOverrides,
  sessionId,
  buildState,
  deltaSignature = "",
  layout,
  allocatedIds,
  slots,
  weaponSets,
  dormantWeaponSets,
  attributeChoices,
  variantChoices,
  masterySelections,
  activeWeaponSet = 1,
  weaponSetCount,
  allocMode: controlledAllocMode,
  onChangeAllocMode,
  treePoints,
  selectedClass,
  selectedAscendancy,
  secondaryAscendancy,
  hasBloodline = false,
  level = 90,
  diffVariant,
  focusDiffSignal = 0,
  sinOverlay = null,
  sinHighlight = null,
  onClearSinHighlight,
  onToggleNode,
  onOpenItemSlot,
  onRefreshState,
  onError,
  onChangeCharacter,
  history,
  onUndo,
  onRedo,
  presets,
  onSelectPreset,
  onOpenPresetManager,
  treeSyncStatus,
  configValues,
  onUpdateConfig,
  onExportBuildPlanner,
  exportingBuildFile = false,
  busy = false,
}) => {
  const { lang, isKo, t } = useI18n();
  const useLocalizedPack = isKo || (lang === "ja" && layout?.game === "poe2");
  const canEdit = !readOnly && !pickNodeMode && !!onToggleNode;
  const { packs, translateClass, translateItemName, translateNode, translateNodeById, translateStatLine } =
    useGameI18n();
  const { hasOpenPopups, hasOpenPopupsRef } = usePoeKeywords();
  const { closeSkillHoverImmediate } = useGrantedSkillTooltip();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const tooltipRef = useRef<HTMLDivElement | null>(null);
  const tooltipHoverRef = useRef(false);
  const hideTimerRef = useRef<number | null>(null);
  const [tooltipPos, setTooltipPos] = useState<{ left: number; top: number; visible: boolean }>({
    left: 0,
    top: 0,
    visible: false,
  });
  // 노드 호버 시 실시간 PoB 할당·해제 + / - 스탯 변화량 상태 및 세션별 LRU 캐시
  const [hoveredDelta, setHoveredDelta] = useState<NodeDeltaResponse | null>(null);
  const [deltaLoading, setDeltaLoading] = useState(false);
  const deltaCacheRef = useRef<Map<string, NodeDeltaResponse>>(new Map());
  // 「호버 수치 계산」 토글(브라우저에 저장, 기본 OFF): 명시적 ON일 때만 node-delta를 묻는다
  const [hoverDeltaEnabled, setHoverDeltaEnabled] = useState(loadHoverDeltaEnabled);
  const treeSyncPending = Boolean(
    treeSyncStatus && (treeSyncStatus.pendingCount > 0 || treeSyncStatus.syncing),
  );
  // 계산 슬롯 포화(503 server_busy)로 미리보기를 쉬는 종료 시각(ms), 연속 거절 횟수, 툴팁 안내 표시 여부
  const [deltaPausedUntil, setDeltaPausedUntil] = useState(0);
  const deltaBusyStreakRef = useRef(0);
  const [deltaBusyNotice, setDeltaBusyNotice] = useState(false);
  const deltaPaused = deltaPausedUntil > 0;
  const lastDeltaSigRef = useRef(deltaSignature);
  if (lastDeltaSigRef.current !== deltaSignature) {
    lastDeltaSigRef.current = deltaSignature;
    deltaCacheRef.current.clear();
  }
  // PoE2 무기 세트 할당 모드 (0=공용 일반, 1=무기 세트 I, 2=무기 세트 II, 3=무기 세트 III) 및 능력치 3택 팝오버
  const [localAllocMode, setLocalAllocMode] = useState<WeaponSetAllocMode>(0);
  const allocMode: WeaponSetAllocMode = canEdit ? controlledAllocMode ?? localAllocMode : 0;
  const setAllocMode = (mode: WeaponSetAllocMode) => {
    if (onChangeAllocMode) {
      onChangeAllocMode(mode);
    } else {
      setLocalAllocMode(mode);
    }
  };
  const [attrPicker, setAttrPicker] = useState<{
    node: TreeLayoutNode;
    left: number;
    top: number;
  } | null>(null);
  const [choicePicker, setChoicePicker] = useState<{
    node: TreeLayoutNode;
  } | null>(null);
  // PoE2 중앙 어센던시 링 테두리 퀘스트 보상 메달 호버·선택 팝오버·낙관적 반영 상태
  const [hoveredQuest, setHoveredQuest] = useState<{
    placement: QuestMedallionPlacement;
    sx: number;
    sy: number;
  } | null>(null);
  const hoveredQuestRef = useRef<{
    placement: QuestMedallionPlacement;
    sx: number;
    sy: number;
  } | null>(null);
  hoveredQuestRef.current = hoveredQuest;
  const [questPicker, setQuestPicker] = useState<{
    placement: QuestMedallionPlacement;
    left: number;
    top: number;
  } | null>(null);
  const [optimisticQuestValues, setOptimisticQuestValues] = useState<Record<string, unknown>>({});
  const questSheetImgRef = useRef<HTMLImageElement | null>(null);
  const [questSheetReady, setQuestSheetReady] = useState(false);
  const bonusRingImgRef = useRef<HTMLImageElement | null>(null);
  const [bonusRingReady, setBonusRingReady] = useState(false);

  // PoE2 어쌔신 '프로스페로의 칼날(1053)' 하단 공식 동전 소켓 2칸 호버 · 선택 팝오버 · 스프라이트 시트 상태
  const [hoveredCoinSocket, setHoveredCoinSocket] = useState<{
    placement: AssassinCoinSocketPlacement;
    sx: number;
    sy: number;
  } | null>(null);
  const hoveredCoinSocketRef = useRef<{
    placement: AssassinCoinSocketPlacement;
    sx: number;
    sy: number;
  } | null>(null);
  hoveredCoinSocketRef.current = hoveredCoinSocket;
  const [coinPicker, setCoinPicker] = useState<{
    placement: AssassinCoinSocketPlacement;
    left: number;
    top: number;
  } | null>(null);
  const coinSheetImgRef = useRef<HTMLImageElement | null>(null);
  const [coinSheetReady, setCoinSheetReady] = useState(false);
  const coinTooltipRef = useRef<HTMLDivElement | null>(null);
  const [coinTooltipPos, setCoinTooltipPos] = useState<{ left: number; top: number; visible: boolean }>({
    left: 0,
    top: 0,
    visible: false,
  });

  // 서버 configValues가 새로 내려오면 낙관적 임시 덮어쓰기를 정리한다.
  useEffect(() => {
    setOptimisticQuestValues({});
  }, [configValues]);

  // PoE2 트리일 때만 공식 퀘스트 메달 스프라이트 시트와 1.0 중앙 보너스 링 텍스처를 지연 로드한다.
  useEffect(() => {
    if (layout?.game !== "poe2" || !configValues) return;
    if (questSheetImgRef.current?.complete && questSheetImgRef.current.naturalWidth > 0) {
      setQuestSheetReady(true);
    } else {
      const img = new Image();
      img.decoding = "async";
      img.onload = () => {
        questSheetImgRef.current = img;
        setQuestSheetReady(true);
      };
      img.src = poe2QuestMedallionsUrl;
      questSheetImgRef.current = img;
    }

    if (bonusRingImgRef.current?.complete && bonusRingImgRef.current.naturalWidth > 0) {
      setBonusRingReady(true);
    } else {
      const ringImg = new Image();
      ringImg.decoding = "async";
      ringImg.onload = () => {
        bonusRingImgRef.current = ringImg;
        setBonusRingReady(true);
      };
      ringImg.src = poe2MainCircleBonusesUrl;
      bonusRingImgRef.current = ringImg;
    }
  }, [layout?.game, Boolean(configValues)]);

  // PoE2 트리일 때 어쌔신 동전 소켓 스프라이트 시트를 지연 로드한다(읽기 전용 보기 포함).
  useEffect(() => {
    if (layout?.game !== "poe2") return;
    if (coinSheetImgRef.current?.complete && coinSheetImgRef.current.naturalWidth > 0) {
      setCoinSheetReady(true);
      return;
    }
    const img = new Image();
    img.decoding = "async";
    img.onload = () => {
      coinSheetImgRef.current = img;
      setCoinSheetReady(true);
    };
    img.src = poe2AssassinCoinSocketsUrl;
    coinSheetImgRef.current = img;
  }, [layout?.game]);

  const effectiveConfigValues = useMemo(() => {
    if (!configValues) return undefined;
    if (Object.keys(optimisticQuestValues).length === 0) return configValues;
    return { ...configValues, ...optimisticQuestValues };
  }, [configValues, optimisticQuestValues]);

  const questPlacements = useMemo(() => {
    if (layout?.game !== "poe2" || !configValues) return [] as QuestMedallionPlacement[];
    const cp =
      (selectedClass && layout.centerPortraits?.[selectedClass]) ||
      (layout.centerPortraits ? Object.values(layout.centerPortraits)[0] : undefined);
    return computeQuestMedallionPlacements(cp?.x ?? 0, cp?.y ?? 0);
  }, [layout, selectedClass, Boolean(configValues)]);
  const [modeNotice, setModeNotice] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [loadedAtlas, setAtlas] = useState<LoadedAtlas | null>(null);
  const atlas = loadedAtlas && loadedAtlas.game === layout?.game && loadedAtlas.treeVersion === layout.treeVersion
    ? loadedAtlas : null;
  const tooltipAssets = atlas?.manifest;
  const cancelSheetWarmup = useRef<(() => void) | null>(null);
  const refreshAtlasRef = useRef<() => void>(() => {});
  const visibleRef = useRef(visible);
  visibleRef.current = visible;
  const browsingTreeRef = useRef(false);
  const [hovered, setHovered] = useState<HoverTarget | null>(null);
  const [hoveredPrerequisite, setHoveredPrerequisite] = useState<number | null>(null);
  const hoveredRef = useRef<HoverTarget | null>(null);
  hoveredRef.current = hovered;
  // 머무름(dwell)을 기다리는 호버 대상·기준 좌표·타이머, 휠·드래그 직후 호버를 쉬는 시각(performance.now 기준)
  const pendingHoverRef = useRef<HoverTarget | null>(null);
  const pendingHoverPosRef = useRef<{ x: number; y: number } | null>(null);
  const showTimerRef = useRef<number | null>(null);
  const suppressHoverUntilRef = useRef(0);
  // 모바일/터치에서 노드 탭 시 플로팅 호버 대신 하단 인스펙트 시트로 고정 표시
  const [mobilePinned, setMobilePinned] = useState(false);
  const mobilePinnedRef = useRef(false);
  mobilePinnedRef.current = mobilePinned;
  const [mobileChoiceTab, setMobileChoiceTab] = useState<"choices" | "info">("choices");
  const [mobileInspectedSkill, setMobileInspectedSkill] =
    useState<SkillInspectPayload | null>(null);

  useEffect(() => {
    setMobileInspectedSkill(null);
    if (mobilePinned && hovered) {
      setMobileChoiceTab(allocSet.has(hovered.node.id) ? "info" : "choices");
    }
  }, [mobilePinned, hovered?.node.id]);

  useEffect(() => {
    if (!mobilePinned) return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        setMobilePinned(false);
        setHovered(null);
      }
    };
    const onResize = () => {
      // 데스크톱 마우스 환경에서 창을 넓히거나 전환하면 모바일 하단 고정 카드 자동 해제
      if (supportsFineMouseHover() && window.innerWidth > 860) {
        setMobilePinned(false);
      }
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", onResize);
    };
  }, [mobilePinned]);

  useEffect(() => {
    if (layout?.game !== "poe2") {
      setLocalAllocMode(0);
    }
    if (!canEdit || layout?.game !== "poe2") {
      setAttrPicker(null);
      setQuestPicker(null);
      if (layout?.game !== "poe2") setCoinPicker(null);
    }
  }, [layout?.game, canEdit]);

  const commitQuestValue = (medallion: QuestMedallionDef, nextValue: unknown) => {
    if (!canEdit || !onUpdateConfig || busy) return;
    setQuestPicker(null);
    setOptimisticQuestValues((prev) => ({ ...prev, [medallion.configVar]: nextValue }));
    Promise.resolve(onUpdateConfig({ values: { [medallion.configVar]: nextValue } })).catch(() => {
      setOptimisticQuestValues((prev) => {
        const next = { ...prev };
        delete next[medallion.configVar];
        return next;
      });
    });
  };

  useEffect(() => {
    if (!attrPicker && !choicePicker && !questPicker && !coinPicker) return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        setAttrPicker(null);
        setChoicePicker(null);
        setQuestPicker(null);
        setCoinPicker(null);
        return;
      }
      if (!questPicker || !canEdit || !onUpdateConfig || busy) return;
      const med = questPicker.placement.medallion;
      const qState = resolveQuestMedallionState(med, effectiveConfigValues);
      if (!qState.engineBacked) return;
      if (med.kind === "list" && med.choices) {
        if (ev.key === "0" || ev.key === "Backspace") {
          ev.preventDefault();
          commitQuestValue(med, "None");
          return;
        }
        const num = Number(ev.key);
        if (Number.isInteger(num) && num >= 1 && num <= med.choices.length) {
          ev.preventDefault();
          commitQuestValue(med, med.choices[num - 1].engineValue);
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [attrPicker, choicePicker, questPicker, coinPicker, canEdit, onUpdateConfig, busy, effectiveConfigValues]);

  const showModeNotice = (msg: string) => {
    setModeNotice(msg);
    window.setTimeout(() => {
      setModeNotice((prev) => (prev === msg ? null : prev));
    }, 2600);
  };

  // 선택한 능력치·변형·숙련 효과 및 주얼 등으로 바뀐 실제 할당 노드의 문구를 적용한다.
  const resolveEffectiveNode = (node: TreeLayoutNode): TreeLayoutNode => {
    const attrChosen = attributeChoices?.[String(node.id)];
    const varChosen = variantChoices?.[String(node.id)];
    const modified = modifiedNodeOverrides?.[node.id];
    const masteryEffId =
      layout?.game === "poe1" && node.type === "Mastery"
        ? masterySelections?.[String(node.id)]
        : undefined;
    const masteryStats =
      masteryEffId !== undefined
        ? node.masteryEffects?.find((opt) => opt.id === masteryEffId)?.stats
        : undefined;
    if (!attrChosen && !varChosen && !modified && !masteryStats) return node;
    const nextIcon = varChosen?.icon ?? attrChosen?.icon ?? node.icon;
    return {
      ...node,
      name: modified?.name ?? varChosen?.name ?? attrChosen?.name ?? node.name,
      icon: nextIcon,
      activeIcon: varChosen?.icon ? nextIcon : node.activeIcon,
      inactiveIcon: varChosen?.icon ? nextIcon : node.inactiveIcon,
      stats:
        modified?.stats ??
        masteryStats ??
        (varChosen?.stats?.length ? varChosen.stats : undefined) ??
        (attrChosen?.stats?.length ? attrChosen.stats : node.stats),
      variantEffect: varChosen?.effectId ?? node.variantEffect,
    };
  };

  const effectiveWeaponSetCount: 2 | 3 =
    weaponSetCount === 3 || treePoints?.weaponSetCount === 3 ? 3 : 2;
  const dormantWeaponSetEntries = useMemo(
    () => Object.entries(dormantWeaponSets ?? {}),
    [dormantWeaponSets],
  );
  const dormantNodeIds = useMemo(
    () => new Set(dormantWeaponSetEntries.map(([id]) => Number(id))),
    [dormantWeaponSetEntries],
  );

  // 다재다능한 대가 해제로 무기 세트 III가 비활성화되면 브러시 모드를 즉시 공용으로 복귀한다.
  useEffect(() => {
    if (allocMode === 3 && effectiveWeaponSetCount < 3) {
      setAllocMode(0);
    }
  }, [allocMode, effectiveWeaponSetCount]);

  const getNodeWeaponSet = (nodeId: number): WeaponSetAllocMode => {
    const ws = weaponSets?.[String(nodeId)];
    return ws === 1 || ws === 2 || ws === 3 ? ws : 0;
  };

  // PoE2 규칙: 키스톤·주얼 소켓·일반 전직 노드는 공용(0) 전용 (무료 무기 숙련 7개만 무기 세트 전용 예외)
  const isWeaponSetForbidden = (node: TreeLayoutNode): boolean => {
    if (isFreeWeaponMastery(node)) return false;
    return Boolean(
      node.ascendancy ||
        node.type === "Keystone" ||
        node.type === "Socket" ||
        node.containsJewelSocket,
    );
  };

  const activeAsc = useMemo(
    () => resolveTreeAscendancies(layout, selectedClass, selectedAscendancy, secondaryAscendancy),
    [layout, selectedClass, selectedAscendancy, secondaryAscendancy],
  );

  // 현재 선택된 주/보조 전직의 포인트 상한(8/8) 초과 여부 및 동일 전직 내 도달 가능성 계산 (최단 경로 비용 포함)
  const checkAscendancyCap = (
    node: TreeLayoutNode,
  ): { exceeded: boolean; unreachable?: boolean; cost: number; used: number; avail: number } | null => {
    if (!node.ascendancy || node.isAscendancyStart || node.type === "AscendClassStart") {
      return null;
    }
    if (allocSet.has(node.id) || node.isFreeAllocate || node.isMultipleChoiceOption) return null;
    const isSecondary = activeAsc.isSecondary(node.ascendancy);
    if (!activeAsc.isPrimary(node.ascendancy) && !isSecondary) return null;

    const ascUsed = treePoints?.ascendancyUsed ?? 0;
    const ascAvail = treePoints?.ascendancyAvailable ?? 8;
    const secUsed = treePoints?.secondaryAscendancyUsed ?? 0;
    const secAvail = treePoints?.secondaryAscendancyAvailable ?? 8;

    // 동일 전직 서브그래프 내 최단 미할당 경로 0-1 BFS로 필요 전직 포인트 계산 (무료 할당·다중 선택 옵션은 0pt)
    let cost: number | null = null;
    if (layout) {
      const dist = new Map<number, number>();
      const deque: number[] = [];
      let head = 0;
      for (const n of layout.nodes) {
        if (n.ascendancy === node.ascendancy && allocSet.has(n.id) && !lockedNodeIds.has(n.id)) {
          dist.set(n.id, 0);
          deque.push(n.id);
        }
      }
      while (head < deque.length) {
        const curId = deque[head++];
        const curDist = dist.get(curId) ?? 0;
        if (curId === node.id) {
          cost = curDist;
          break;
        }
        const curNode = nodeMap.get(curId);
        if (!curNode) continue;
        for (const nbId of curNode.linked) {
          const nb = nodeMap.get(nbId);
          if (!nb || nb.ascendancy !== node.ascendancy || lockedNodeIds.has(nbId)) continue;
          const stepCost = allocSet.has(nbId) || nb.isFreeAllocate || nb.isMultipleChoiceOption ? 0 : 1;
          const nextDist = curDist + stepCost;
          const prevDist = dist.get(nbId);
          if (prevDist === undefined || nextDist < prevDist) {
            dist.set(nbId, nextDist);
            if (stepCost === 0 && head > 0) {
              deque[--head] = nbId;
            } else {
              deque.push(nbId);
            }
          }
        }
      }
      // BFS가 대상 노드에 닿지 못하면 동일 전직 내 도달 불가 상태이므로 통과시키지 않고 차단한다.
      if (cost === null) {
        return {
          exceeded: true,
          unreachable: true,
          cost: 0,
          used: isSecondary ? secUsed : ascUsed,
          avail: isSecondary ? secAvail : ascAvail,
        };
      }
    } else {
      cost = 1;
    }

    if (cost === 0) return { exceeded: false, cost: 0, used: ascUsed, avail: ascAvail };
    if (isSecondary && secUsed + cost > secAvail) {
      return { exceeded: true, cost, used: secUsed, avail: secAvail };
    }
    if (ascUsed + cost > ascAvail) {
      return { exceeded: true, cost, used: ascUsed, avail: ascAvail };
    }
    return { exceeded: false, cost, used: ascUsed, avail: ascAvail };
  };

  // 카메라 변환 상태 (월드 좌표 -> 스크린 좌표)
  const camRef = useRef({ x: 0, y: 0, zoom: 0.055 });
  const dragRef = useRef<{ active: boolean; moved: boolean; lx: number; ly: number }>({
    active: false,
    moved: false,
    lx: 0,
    ly: 0,
  });
  // 터치 멀티포인터(1손가락 팬 · 2손가락 핀치 줌) 추적 상태
  const touchPointersRef = useRef<Map<number, { x: number; y: number }>>(new Map());
  const pinchRef = useRef<{
    dist: number;
    worldMidX: number;
    worldMidY: number;
    startZoom: number;
  } | null>(null);
  const wasPinchRef = useRef(false);
  // React 재렌더링 없이 rAF로 캔버스만 직접 그리기 위한 크기·스케줄러 refs
  const canvasSizeRef = useRef<{
    canvas: HTMLCanvasElement | null;
    width: number;
    height: number;
    dpr: number;
    physW: number;
    physH: number;
  }>({ canvas: null, width: 0, height: 0, dpr: 1, physW: 0, physH: 0 });
  const rafIdRef = useRef<number | null>(null);
  const settleTimerRef = useRef<number | null>(null);
  const isInteractingRef = useRef(false);
  const drawCanvasRef = useRef<() => void>(() => {});

  // 캔버스 실제 CSS/물리 크기가 달라졌을 때만 backing store 재할당 (패닝·줌 중 GPU 텍스처 재생성 방지)
  const syncCanvasSize = (): { width: number; height: number; dpr: number } | null => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!visibleRef.current || !canvas || !wrap) return null;
    const width = wrap.clientWidth;
    const height = wrap.clientHeight;
    if (width <= 0 || height <= 0) return null;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const physW = Math.max(1, Math.floor(width * dpr));
    const physH = Math.max(1, Math.floor(height * dpr));
    const cur = canvasSizeRef.current;
    if (
      cur.canvas !== canvas ||
      cur.physW !== physW ||
      cur.physH !== physH ||
      cur.width !== width ||
      cur.height !== height ||
      cur.dpr !== dpr
    ) {
      canvas.width = physW;
      canvas.height = physH;
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      canvasSizeRef.current = { canvas, width, height, dpr, physW, physH };
    }
    return canvasSizeRef.current;
  };

  // 패닝·휠·이미지 로드 시 프레임당 최대 1회 rAF 드로우로 병합 (React 상태 갱신 없음)
  const scheduleCanvasDraw = (interacting = false) => {
    if (!visibleRef.current) return;
    if (interacting) {
      browsingTreeRef.current = true;
      isInteractingRef.current = true;
      if (settleTimerRef.current !== null) {
        window.clearTimeout(settleTimerRef.current);
      }
      settleTimerRef.current = window.setTimeout(() => {
        settleTimerRef.current = null;
        isInteractingRef.current = false;
        scheduleCanvasDraw(false);
      }, INTERACT_SETTLE_MS);
    }
    if (rafIdRef.current !== null) return;
    rafIdRef.current = window.requestAnimationFrame(() => {
      rafIdRef.current = null;
      if (visibleRef.current) drawCanvasRef.current();
    });
  };

  // 이미지 onLoad 콜백용 안정적 함수 참조 (동일 이미지에 리스너 중복 누적 방지)
  const stableRedrawCallbackRef = useRef<() => void>(() => {});
  stableRedrawCallbackRef.current = () => scheduleCanvasDraw(false);
  const stableRedrawRef = useRef<() => void>(() => stableRedrawCallbackRef.current());

  const allocSet = useMemo(() => new Set(allocatedIds), [allocatedIds]);

  // 속성 선택지의 공식 번역 능력치 줄(피해·방어·비용 효율 버튼 이름). 공식 번역이 없으면 null.
  const officialAttributeStat = (option: TreeAttributeOption): string | null => {
    const line = option.stats[0];
    if (!layout || !line || !useLocalizedPack) return null;
    const translated = translateStatLine(layout.game, line);
    return translated.origin === "official" ? translated.text : null;
  };

  // 잠긴 선택지(unlockedBy)가 있으면 여는 노드 이름과 함께 짧게 안내한다.
  const attributeLockNote = (options: readonly TreeAttributeOption[]): string | null => {
    const unlockIds = attributeUnlockNodeIds(options, (option) => !isAttributeOptionUnlocked(option, allocSet));
    if (unlockIds.length === 0 || !layout) return null;
    const names = unlockIds
      .map((id) => {
        const english = nodeMap.get(id)?.name ?? `#${id}`;
        return useLocalizedPack ? translateNodeById(layout.game, id, english).text : english;
      })
      .join(" / ");
    return t(`잠김: ${names} 할당 시 선택 가능`, `Locked: allocate ${names} to choose`);
  };

  // 주얼 소켓 nodeId -> SlotEntry 매핑 + 프로스페로의 동전 슬롯명 매핑 + 활성 주얼/성유로 직접 부여된 패시브 노드 ID 매핑
  const jewelSlotByNodeId = useMemo(() => {
    const m = new Map<number, SlotEntry>();
    for (const s of slots ?? []) {
      if (s.kind === "jewel" && typeof s.nodeId === "number") {
        m.set(s.nodeId, s);
      }
    }
    return m;
  }, [slots]);

  const coinSlotByName = useMemo(() => {
    const m = new Map<string, SlotEntry>();
    for (const s of slots ?? []) {
      if (isProsperoCoinSlotEntry(s)) {
        m.set(s.name, s);
      }
    }
    return m;
  }, [slots]);

  const prosperoAllocated = allocSet.has(PROSPEROS_BLADE_NODE_ID);

  const grantedNodeSources = useMemo(() => {
    const m = new Map<number, string[]>();
    for (const s of slots ?? []) {
      if (!s.active || !s.item?.grantedNodeIds?.length) continue;
      const srcName = s.item.title || s.item.name;
      for (const nid of s.item.grantedNodeIds) {
        const list = m.get(nid) ?? [];
        if (!list.includes(srcName)) list.push(srcName);
        m.set(nid, list);
      }
    }
    return m;
  }, [slots]);

  // 현재 호버 중인 주얼의 반경 및 비연결 할당 가능 후보(allocatableNodeIds)
  const hoveredJewelSlot = useMemo(() => {
    if (!hovered) return null;
    const s = jewelSlotByNodeId.get(hovered.node.id);
    return s?.item ? s : null;
  }, [hovered, jewelSlotByNodeId]);

  const hoveredAllocatableSet = useMemo(() => {
    const s = new Set<number>();
    if (!hoveredJewelSlot?.active || !hoveredJewelSlot.item) return s;
    const radii =
      hoveredJewelSlot.item.jewelRadii ??
      (hoveredJewelSlot.item.jewelRadius ? [hoveredJewelSlot.item.jewelRadius] : []);
    for (const jr of radii) {
      if (jr.active && jr.allocatableNodeIds) {
        for (const id of jr.allocatableNodeIds) s.add(id);
      }
    }
    return s;
  }, [hoveredJewelSlot]);
  // 공략은 이미 변경이 적용된 두 단계 사이의 차이를 전달한다. 추천에만 현재 할당 기준 필터를 적용한다.
  const addColor = readOnly ? "#4ade80" : "#22d3ee";
  const addOutline = readOnly ? "#86efac" : "#67e8f9";
  const addLabel = readOnly ? t("+추가", "+New") : t("+추천", "+Rec");
  const addedSet = useMemo(() => {
    const s = new Set<number>();
    for (const id of diffVariant?.changes?.tree?.allocated ?? []) {
      if (!allocSet.has(id)) s.add(id);
    }
    if (sinOverlay?.visible) {
      for (const id of sinOverlay.addIds) {
        if (readOnly || !allocSet.has(id)) s.add(id);
      }
    }
    return s;
  }, [allocSet, diffVariant, sinOverlay, readOnly]);

  const refundedSet = useMemo(() => {
    const s = new Set<number>();
    for (const id of diffVariant?.changes?.tree?.refunded ?? []) {
      if (allocSet.has(id)) s.add(id);
    }
    if (sinOverlay?.visible) {
      for (const id of sinOverlay.refundIds) {
        if (readOnly || allocSet.has(id)) s.add(id);
      }
    }
    return s;
  }, [allocSet, diffVariant, sinOverlay, readOnly]);

  // PoE2 조건부 히든 노드 역인덱스: 선행 노드 ID -> 해당 선행 노드에 의존하는 히든 노드 목록
  const constrainedNodes = useMemo(() => layout?.nodes.filter((n) => passivePrerequisites(n).length) ?? [], [layout]);
  const variantReqNodes = useMemo(() => layout?.nodes.filter((n) => Boolean(n.variantRequirement)) ?? [], [layout]);
  const unlockDependentsByReq = useMemo(() => {
    const map = new Map<number, TreeLayoutNode[]>();
    for (const n of constrainedNodes) {
      for (const reqId of passivePrerequisites(n)) {
        let list = map.get(reqId);
        if (!list) {
          list = [];
          map.set(reqId, list);
        }
        list.push(n);
      }
    }
    return map;
  }, [constrainedNodes]);

  // 검색·선택·할당은 실제 트리만 본다. 선행 노드에 올린 포인터는 그리기에만 영향을 준다.
  const lockedNodeIds = useMemo(() => {
    const out = new Set<number>();
    for (const node of constrainedNodes) {
      if (!isPassiveUnlocked(node, allocSet)) out.add(node.id);
    }
    for (const node of variantReqNodes) {
      if (!isVariantRequirementVisible(node, allocSet, variantChoices)) out.add(node.id);
    }
    return out;
  }, [constrainedNodes, variantReqNodes, allocSet, variantChoices]);
  const unlockPreviewIds = useMemo(() => {
    const out = new Set<number>();
    if (hoveredPrerequisite === null || lockedNodeIds.has(hoveredPrerequisite)) return out;
    for (const dep of unlockDependentsByReq.get(hoveredPrerequisite) ?? []) {
      if (lockedNodeIds.has(dep.id)) out.add(dep.id);
    }
    return out;
  }, [hoveredPrerequisite, lockedNodeIds, unlockDependentsByReq]);

  // 보고 있던 노드가 요구 노드 해제·실행 취소로 다시 숨으면 툴팁·선택 팝오버도 닫는다
  useLayoutEffect(() => {
    const pending = pendingHoverRef.current;
    if (pending && lockedNodeIds.has(pending.node.id)) cancelPendingHover();
    if (hovered && lockedNodeIds.has(hovered.node.id)) {
      dismissTreeHover();
    }
    if (attrPicker && lockedNodeIds.has(attrPicker.node.id)) setAttrPicker(null);
    if (choicePicker && lockedNodeIds.has(choicePicker.node.id)) setChoicePicker(null);
  }, [hovered, attrPicker, choicePicker, lockedNodeIds]);

  // 씬(Sin) 추천 목표 노드의 순위 배지(#1, #2, #3) 매핑
  const sinRankMap = useMemo(() => {
    const m = new Map<number, number>();
    if (sinOverlay?.visible && sinOverlay.rankedTargetIds) {
      sinOverlay.rankedTargetIds.forEach((id, idx) => {
        if (!m.has(id)) m.set(id, idx + 1);
      });
    }
    return m;
  }, [sinOverlay]);

  const sinHighlightSet = useMemo(
    () => new Set<number>(sinHighlight?.ids ?? []),
    [sinHighlight],
  );
  // 호버 중인 노드의 경로(할당 시) 또는 연쇄 해제(해제 시) 미리보기 노드 집합
  const hoverPreviewSet = useMemo(() => {
    if (!hoveredDelta || !hoveredDelta.reachable || hoveredDelta.pathIds.length <= 1) {
      return new Set<number>();
    }
    return new Set<number>(hoveredDelta.pathIds);
  }, [hoveredDelta]);

  // 혼잡 대기 시간이 끝나면 미리보기를 다시 켠다 (지금 올려 둔 노드는 바로 다시 계산)
  useEffect(() => {
    if (!deltaPausedUntil) return;
    const timer = window.setTimeout(
      () => setDeltaPausedUntil(0),
      Math.max(0, deltaPausedUntil - Date.now()),
    );
    return () => window.clearTimeout(timer);
  }, [deltaPausedUntil]);

  const toggleHoverDelta = () => {
    const next = !hoverDeltaEnabled;
    setHoverDeltaEnabled(next);
    try {
      window.localStorage.setItem(HOVER_DELTA_STORAGE_KEY, next ? "on" : "off");
    } catch {
      // 저장이 막힌 브라우저(프라이빗 모드 등)에서는 이번 화면에서만 적용
    }
  };

  // 툴팁이 뜬 노드의 실제 PoB 할당/해제 변화량을 디바운스 후 조회 (캐시 히트 시 즉시 표시)
  useEffect(() => {
    const node = hovered?.node;
    setDeltaBusyNotice(false);
    if (
      !canEdit || !visible || !hoverDeltaEnabled ||
      treeSyncPending ||
      !node ||
      !sessionId ||
      !layout ||
      node.type === "ClassStart" ||
      node.isAscendancyStart ||
      node.type === "AscendClassStart" ||
      node.type === "OnlyImage" ||
      isVariantPlaceholder(node) ||
      (node.type === "Mastery" && !allocSet.has(node.id))
    ) {
      setHoveredDelta(null);
      setDeltaLoading(false);
      return;
    }
    // 비활성 타 전직 노드는 클릭 시 전직 전환이므로 할당 변화량 조회 생략
    if (activeAsc.isOther(node.ascendancy)) {
      setHoveredDelta(null);
      setDeltaLoading(false);
      return;
    }

    // PoE2 무기 세트 브러시 모드에서 공용/타 세트 할당 노드는 클릭 시 해제가 아닌 전환·차단이므로 회수 미리보기 생략
    if (
      layout.game === "poe2" &&
      allocMode > 0 &&
      allocSet.has(node.id) &&
      getNodeWeaponSet(node.id) !== allocMode
    ) {
      setHoveredDelta(null);
      setDeltaLoading(false);
      return;
    }

    const wsParam: WeaponSetAllocMode | undefined =
      layout.game === "poe2" && allocMode > 0 && !allocSet.has(node.id) ? allocMode : undefined;
    const cacheKey = `${deltaSignature}:${node.id}:${wsParam ?? 0}`;
    const cached = deltaCacheRef.current.get(cacheKey);
    if (cached) {
      // LRU 접근 순서 갱신
      deltaCacheRef.current.delete(cacheKey);
      deltaCacheRef.current.set(cacheKey, cached);
      setHoveredDelta(cached);
      setDeltaLoading(false);
      return;
    }

    // 계산 슬롯 포화로 쉬는 동안에는 요청 타이머조차 걸지 않고 툴팁에 안내만 띄운다
    if (deltaPaused) {
      setHoveredDelta(null);
      setDeltaLoading(false);
      setDeltaBusyNotice(true);
      return;
    }

    setHoveredDelta(null);
    setDeltaLoading(true);
    const ac = new AbortController();
    const timer = window.setTimeout(() => {
      void api
        .treeNodeDelta(sessionId, node.id, { weaponSet: wsParam, signal: ac.signal })
        .then((res) => {
          if (ac.signal.aborted) return;
          deltaBusyStreakRef.current = 0;
          if (deltaCacheRef.current.size >= 200) {
            const firstKey = deltaCacheRef.current.keys().next().value;
            if (firstKey !== undefined) deltaCacheRef.current.delete(firstKey);
          }
          deltaCacheRef.current.set(cacheKey, res);
          setHoveredDelta(res);
          setDeltaLoading(false);
        })
        .catch((err: unknown) => {
          if (ac.signal.aborted) return;
          setHoveredDelta(null);
          setDeltaLoading(false);
          if (isServerBusyError(err)) {
            const streak = deltaBusyStreakRef.current;
            deltaBusyStreakRef.current = streak + 1;
            const waitSec = Math.min(
              DELTA_BUSY_MAX_SEC,
              Math.max(err.retryAfter ?? DELTA_BUSY_BASE_SEC, DELTA_BUSY_BASE_SEC * 2 ** streak),
            );
            setDeltaPausedUntil(Date.now() + waitSec * 1000);
            setDeltaBusyNotice(true);
          }
        });
    }, NODE_DELTA_DEBOUNCE_MS);

    return () => {
      window.clearTimeout(timer);
      ac.abort();
    };
  }, [
    hovered?.node.id,
    sessionId,
    deltaSignature,
    layout?.game,
    allocMode,
    allocSet,
    activeAsc,
    visible,
    canEdit,
    hoverDeltaEnabled,
    treeSyncPending,
    deltaPaused,
  ]);

  const nodeMap = useMemo(() => {
    const m = new Map<number, TreeLayoutNode>();
    if (layout) {
      for (const n of layout.nodes) m.set(n.id, n);
    }
    return m;
  }, [layout]);

  // PoE2 인게임처럼 선택된 전직(어센던시) 노드 트리를 중앙 초상화(0, 0) 위에 동일 비율로 투영
  const centerAscProjection = useMemo(() => {
    if (
      !layout ||
      layout.game !== "poe2" ||
      !selectedClass ||
      !selectedAscendancy ||
      selectedAscendancy === "None"
    ) {
      return null;
    }
    const cp = layout.centerPortraits?.[selectedClass];
    if (!cp) return null;
    const ascBg = layout.ascendancies?.find((a) => a.name === selectedAscendancy);
    if (!ascBg) return null;
    // 대체 전직(예: Abyssal Lich -> Lich)은 원본 전직 노드를 공유
    const srcNodes = layout.nodes.filter((n) => activeAsc.isPrimary(n.ascendancy));
    if (srcNodes.length === 0) return null;
    const dx = cp.x - ascBg.x;
    const dy = cp.y - ascBg.y;
    const projectedNodes = srcNodes.map((n) => ({
      ...n,
      x: n.x + dx,
      y: n.y + dy,
    }));
    const byId = new Map<number, TreeLayoutNode>();
    for (const pn of projectedNodes) byId.set(pn.id, pn);
    return { dx, dy, nodes: projectedNodes, byId };
  }, [layout, selectedClass, selectedAscendancy, activeAsc]);

  // 현재 할당 모드에서 바로 연결·할당 가능한 인접 미할당 노드 계산 (PoE2 타 무기 세트 경로·전직 포인트 상한 제외)
  const canAllocSet = useMemo(() => {
    const s = new Set<number>();
    if (!layout) return s;
    const isPoe2Ws = layout.game === "poe2" && allocMode > 0;
    const ascUsed = treePoints?.ascendancyUsed ?? 0;
    const ascAvail = treePoints?.ascendancyAvailable ?? 8;
    const secUsed = treePoints?.secondaryAscendancyUsed ?? 0;
    const secAvail = treePoints?.secondaryAscendancyAvailable ?? 8;
    for (const n of layout.nodes) {
      if (!allocSet.has(n.id) || lockedNodeIds.has(n.id)) continue;
      if (isPoe2Ws) {
        const ws = weaponSets?.[String(n.id)];
        if (ws && ws !== allocMode) continue;
      }
      for (const nb of n.linked) {
        if (allocSet.has(nb) || lockedNodeIds.has(nb)) continue;
        const nbNode = nodeMap.get(nb);
        if (nbNode && isVariantPlaceholder(nbNode)) continue;
        if (isPoe2Ws && nbNode && isWeaponSetForbidden(nbNode)) continue;
        if (nbNode?.ascendancy && !nbNode.isFreeAllocate && !nbNode.isMultipleChoiceOption) {
          if (ascUsed >= ascAvail) continue;
          if (activeAsc.isSecondary(nbNode.ascendancy) && secUsed >= secAvail) {
            continue;
          }
        }
        s.add(nb);
      }
    }
    return s;
  }, [layout, allocSet, allocMode, weaponSets, nodeMap, treePoints, activeAsc, lockedNodeIds]);

  // 사전/직업별 노드 텍스트는 유휴 시 한 번만 만들고 검색어·할당 상태는 색인을 그대로 재사용한다.
  const getSearchIndex = useMemo(() => {
    let index: ReturnType<typeof indexPassiveNodes> | undefined;
    return () => index ??= layout ? indexPassiveNodes(layout, useLocalizedPack, translateNode) : [];
  }, [layout, useLocalizedPack, translateNode]);
  const currentPack = layout && packs[layout.game];
  useEffect(() => {
    if (!visible || !layout || (useLocalizedPack && !currentPack)) return;
    if (typeof window.requestIdleCallback === "function") {
      const id = window.requestIdleCallback(getSearchIndex);
      return () => window.cancelIdleCallback(id);
    }
    const id = window.setTimeout(getSearchIndex, 0);
    return () => window.clearTimeout(id);
  }, [getSearchIndex, visible, layout, useLocalizedPack, currentPack]);
  const matchedSet = useMemo(() => search.trim()
    ? matchPassiveNodes(getSearchIndex(), search, lockedNodeIds) : new Set<number>(),
    [getSearchIndex, search, lockedNodeIds]);

  // 좌표와 스프라이트 목록은 트리별로 한 번 만든다. 같은 좌표를 그릴 때와 클릭할 때 각각 해금 상태를 확인한다.
  const effectNodes = useMemo(() => {
    if (!layout) return [] as TreeLayoutNode[];
    const hasEffect = (n: TreeLayoutNode) => n.activeEffectImage && (layout.game === "poe2" || n.type === "Mastery");
    return layout.nodes.filter(hasEffect).concat(centerAscProjection?.nodes.filter(hasEffect) ?? []);
  }, [layout, centerAscProjection]);

  const buildPrecomputedEdges = (
    nodesList: TreeLayoutNode[],
    lookup: Map<number, TreeLayoutNode>,
    dx = 0,
    dy = 0,
  ): PrecomputedEdge[] => {
    const edges: PrecomputedEdge[] = [];
    for (const n of nodesList) {
      if (n.type === "ClassStart" || n.type === "Mastery" || n.type === "OnlyImage") continue;
      for (const targetId of n.linked) {
        if (targetId <= n.id) continue;
        const other = lookup.get(targetId);
        if (!other) continue;
        if (other.type === "ClassStart" || other.type === "Mastery" || other.type === "OnlyImage") {
          continue;
        }
        // 일반 트리 ↔ 어센던시, 또는 서로 다른 어센던시 간의 내부 그래프 연결선은 표시하지 않음
        if ((n.ascendancy ?? null) !== (other.ascendancy ?? null)) continue;
        const orbit = n.arcs?.[targetId];
        edges.push({
          a: n,
          b: other,
          orbitX: orbit ? orbit.orbitX + dx : null,
          orbitY: orbit ? orbit.orbitY + dy : null,
          ascendancy: n.ascendancy ?? null,
          minX: Math.min(n.x, other.x),
          maxX: Math.max(n.x, other.x),
          minY: Math.min(n.y, other.y),
          maxY: Math.max(n.y, other.y),
        });
      }
    }
    return edges;
  };

  const mainEdges = useMemo(
    () => (layout ? buildPrecomputedEdges(layout.nodes, nodeMap) : []),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [layout, nodeMap],
  );

  const centerAscEdges = useMemo(
    () =>
      centerAscProjection
        ? buildPrecomputedEdges(
            centerAscProjection.nodes,
            centerAscProjection.byId,
            centerAscProjection.dx,
            centerAscProjection.dy,
          )
        : [],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [centerAscProjection],
  );

  const classPortraitAssets = useMemo(() => {
    const portrait = selectedClass ? layout?.centerPortraits?.[selectedClass] : undefined;
    return new Set([portrait?.defaultAsset, ...Object.values(portrait?.ascendancyAssets ?? {})]);
  }, [layout?.centerPortraits, selectedClass]);
  const hasClassStartFrame = Boolean(atlas?.manifest?.frames.ClassStart);
  const buildRenderableNodes = (nodesList: TreeLayoutNode[], game: GameId): RenderableNode[] => {
    const out: RenderableNode[] = [];
    for (const n of nodesList) {
      if (n.type === "OnlyImage") continue;
      if (game === "poe2" && n.type === "Mastery") continue;
      if (game === "poe2" && n.type === "ClassStart" && !hasClassStartFrame) continue;
      const { baseR, frameMult } = getNodeRadiusMetrics(n, game);
      out.push({
        node: n,
        baseR,
        frameMult,
        isSocket: n.type === "Socket" || Boolean(n.containsJewelSocket),
      });
    }
    return out;
  };

  const renderableMainNodes = useMemo(
    () => (layout ? buildRenderableNodes(layout.nodes, layout.game) : []),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [layout, hasClassStartFrame],
  );

  const renderableCenterNodes = useMemo(
    () =>
      layout && centerAscProjection
        ? buildRenderableNodes(centerAscProjection.nodes, layout.game)
        : [],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [layout, centerAscProjection, hasClassStartFrame],
  );

  // PoE2 어쌔신 '프로스페로의 칼날(1053)' 하단 공식 동전 소켓 2칸 (원본 트리 + 중앙 투영 어센던시 링 모두 배치)
  const mainCoinSocketPlacements = useMemo(
    () => (layout?.game === "poe2" ? computeAssassinCoinSocketPlacements(layout.nodes, false) : []),
    [layout],
  );
  const centerCoinSocketPlacements = useMemo(
    () =>
      layout?.game === "poe2" && centerAscProjection
        ? computeAssassinCoinSocketPlacements(centerAscProjection.nodes, true)
        : [],
    [layout?.game, centerAscProjection],
  );
  const coinSocketPlacements = useMemo(
    () => [...mainCoinSocketPlacements, ...centerCoinSocketPlacements],
    [mainCoinSocketPlacements, centerCoinSocketPlacements],
  );

  // 버전별 매니페스트를 공유하고 시트는 실제 그리기 경로에서 요청한다.
  useEffect(() => {
    const game = layout?.game;
    const treeVersion = layout?.treeVersion;
    if (!game || !treeVersion) {
      setAtlas(null);
      return;
    }
    let alive = true;
    let installed: LoadedAtlas | null = null;
    const show = (next: LoadedAtlas | null) => {
      if (!alive) return;
      installed = next;
      setAtlas(next);
    };
    const reload = () => {
      if (!alive || !installed || installed.retriedStale) return;
      installed.retriedStale = true;
      void getOrLoadAtlas(game, treeVersion, true).then(show);
    };
    refreshAtlasRef.current = reload;
    void getOrLoadAtlas(game, treeVersion).then(show);
    return () => { alive = false; refreshAtlasRef.current = () => {}; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layout?.game, layout?.treeVersion]);

  const fitNodes = (subset: TreeLayoutNode[]) => {
    const wrap = wrapRef.current;
    if (!wrap || subset.length === 0) return;
    let minX = Infinity,
      maxX = -Infinity,
      minY = Infinity,
      maxY = -Infinity;
    for (const n of subset) {
      if (n.x < minX) minX = n.x;
      if (n.x > maxX) maxX = n.x;
      if (n.y < minY) minY = n.y;
      if (n.y > maxY) maxY = n.y;
    }
    const w = Math.max(1, maxX - minX);
    const h = Math.max(1, maxY - minY);
    const viewW = wrap.clientWidth || wrap.getBoundingClientRect().width;
    const viewH = wrap.clientHeight || wrap.getBoundingClientRect().height;
    const zoom = Math.min((viewW * 0.82) / w, (viewH * 0.82) / h, 0.28);
    camRef.current = {
      x: (minX + maxX) / 2,
      y: (minY + maxY) / 2,
      zoom: Math.max(0.025, zoom),
    };
    dismissTreeHover();
    scheduleCanvasDraw(false);
  };

  const fittedTreeRef = useRef("");
  // 레이아웃 최초 로드 시 할당된 노드(또는 시작점/중앙 주변)로 자동 맞춤
  useEffect(() => {
    if (!visible || !layout?.nodes.length) return;
    const key = `${layout.game}:${layout.treeVersion}`;
    if (key === fittedTreeRef.current) return;
    fittedTreeRef.current = key;
    browsingTreeRef.current = false;
    const allocatedNodes = layout.nodes
      .filter((n) => allocSet.has(n.id))
      .map((n) => centerAscProjection?.byId.get(n.id) ?? n);
    if (allocatedNodes.length >= 3) {
      fitNodes(allocatedNodes);
      return;
    }
    // 빈 새 빌드인 경우 중앙(0, 0) 주변 노드 기준으로 카메라를 맞춰 PoE2 중앙 어센던시 초상화와 시작 영역이 바로 보이게 함
    const nearCenter = layout.nodes.filter(
      (n) => Math.abs(n.x) <= 3200 && Math.abs(n.y) <= 3200,
    );
    fitNodes(nearCenter.length >= 10 ? nearCenter : layout.nodes.slice(0, 600));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layout?.game, layout?.treeVersion, visible]);

  // 추천안 변경 노드 포커스 요청 시 (+추가 / -회수 노드 영역으로 부드럽게 맞춤)
  useEffect(() => {
    if (!focusDiffSignal || !layout || !diffVariant) return;
    const diffIds = new Set<number>([
      ...(diffVariant.changes?.tree?.allocated ?? []),
      ...(diffVariant.changes?.tree?.refunded ?? []),
    ]);
    const diffNodes = layout.nodes
      .filter((n) => diffIds.has(n.id))
      .map((n) => centerAscProjection?.byId.get(n.id) ?? n);
    if (diffNodes.length > 0) {
      fitNodes(diffNodes);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusDiffSignal]);

  // 씬(Sin) 조언 카드에서 [트리에서 보기] 클릭 시 해당 노드 위치로 카메라 포커스
  useEffect(() => {
    if (!sinHighlight || !sinHighlight.seq || sinHighlight.ids.length === 0 || !layout) return;
    const idSet = new Set<number>(sinHighlight.ids);
    const targets = layout.nodes
      .filter((n) => idSet.has(n.id))
      .map((n) => centerAscProjection?.byId.get(n.id) ?? n);
    if (targets.length === 0) return;
    if (targets.length === 1) {
      // 단일 추천 노드는 주변 연결 경로가 함께 보이도록 적정 줌(0.18)으로 중앙 정렬
      camRef.current = { x: targets[0].x, y: targets[0].y, zoom: 0.18 };
      dismissTreeHover();
      scheduleCanvasDraw(false);
    } else {
      fitNodes(targets);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sinHighlight?.seq, layout?.game, layout?.treeVersion]);

  // 캔버스 리사이즈·DPR 변경 시에만 backing store 크기 재동기화
  useEffect(() => {
    const wrap = wrapRef.current;
    if (!visible || !wrap) return;
    const onResize = () => {
      syncCanvasSize();
      scheduleCanvasDraw(false);
    };
    const obs = new ResizeObserver(onResize);
    obs.observe(wrap);
    window.addEventListener("resize", onResize);
    return () => {
      obs.disconnect();
      window.removeEventListener("resize", onResize);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible]);

  // React 18 passive wheel 경고 방지를 위해 네이티브 non-passive wheel 리스너 등록
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!visible || !canvas) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      // 확대·축소하는 동안 커서 아래를 지나가는 노드마다 툴팁이 뜨지 않게 호버를 닫고 잠시 쉰다
      dismissTreeHover();
      setQuestPicker(null);
      setCoinPicker(null);
      suppressHoverUntilRef.current = performance.now() + WHEEL_HOVER_COOLDOWN_MS;
      const factor = e.deltaY < 0 ? 1.15 : 0.87;
      camRef.current.zoom = Math.min(0.45, Math.max(0.018, camRef.current.zoom * factor));
      scheduleCanvasDraw(true);
    };
    const onScroll = (e: Event) => {
      // 문서나 트리의 상위 스크롤 영역이 움직이면 이전 화면 좌표에서 예약한 호버가 무효가 된다.
      if (e.target === window || e.target === document || (e.target instanceof Element && e.target.contains(canvas))) {
        dismissTreeHover();
      }
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    window.addEventListener("scroll", onScroll, true);
    return () => {
      canvas.removeEventListener("wheel", onWheel);
      window.removeEventListener("scroll", onScroll, true);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layout, visible]);

  // 메인 캔버스 명령형 드로우 함수 (드래그·휠·핀치 시 React 재렌더링 없이 rAF에서 직접 호출)
  const drawCanvas = () => {
    cancelSheetWarmup.current?.();
    cancelSheetWarmup.current = null;
    const canvas = canvasRef.current;
    if (!visibleRef.current || !canvas || !layout) return;

    let size = canvasSizeRef.current;
    if (size.canvas !== canvas || size.width <= 0 || size.height <= 0) {
      const synced = syncCanvasSize();
      if (!synced) return;
      size = canvasSizeRef.current;
    }
    const { width: viewW, height: viewH, dpr } = size;

    const ctx = canvas.getContext("2d", { alpha: false }) ?? canvas.getContext("2d");
    if (!ctx) return;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.imageSmoothingEnabled = true;
    // 패닝·줌 중에는 고속 바이리니어("low")로 60fps를 유지하고 정지 120ms 뒤 고화질("high")로 1회 보정
    ctx.imageSmoothingQuality = isInteractingRef.current ? "low" : "high";

    const cam = camRef.current;
    const cx = viewW / 2;
    const cy = viewH / 2;
    const toScreenX = (wx: number) => cx + (wx - cam.x) * cam.zoom;
    const toScreenY = (wy: number) => cy + (wy - cam.y) * cam.zoom;
    const manifest = atlas?.manifest ?? null;
    const triggerRedraw = stableRedrawRef.current;
    const triggerStaleReload = refreshAtlasRef.current;
    const requested = new Set<string>();
    const upcomingSheets = new Set<string>();
    const sheetImage = (key: string) => {
      if (!atlas) return null;
      const cached = atlas.images[key];
      if (cached?.complete || requested.has(key)) return cached ?? null;
      // 다른 뷰에서 시작한 다운로드도 완료 시 이 캔버스를 갱신한다.
      requested.add(key);
      return ensureSheetImage(atlas, key, triggerRedraw, triggerStaleReload);
    };

    // 0.0) 네이티브 트리 바탕 배경 (PoE2: #080c11 옵시디언 / PoE1: Background2·1 타일 텍스처)
    ctx.fillStyle = "#080c11";
    ctx.fillRect(0, 0, viewW, viewH);
    if (layout.game !== "poe2" && atlas && manifest?.backgrounds) {
      const tileRect = manifest.backgrounds.Background2 ?? manifest.backgrounds.Background1;
      if (tileRect && tileRect.w > 0 && tileRect.h > 0) {
        const tileImg = sheetImage(tileRect.sheet);
        if (tileImg && tileImg.complete && tileImg.naturalWidth > 0) {
          // PoB1 PassiveTreeView.lua:554 원본 타일 비율 (w * 1.33 * 2.5)
          const rawTilePx = tileRect.w * 3.325 * cam.zoom;
          const tilePx = Math.max(24, rawTilePx);
          const tilePy = Math.max(24, (tileRect.h / tileRect.w) * tilePx);
          const tileWorldW = tilePx / cam.zoom;
          const tileWorldH = tilePy / cam.zoom;
          const wx0 = cam.x - cx / cam.zoom;
          const wy0 = cam.y - cy / cam.zoom;
          const wx1 = cam.x + cx / cam.zoom;
          const wy1 = cam.y + cy / cam.zoom;
          const ix0 = Math.floor(wx0 / tileWorldW);
          const ix1 = Math.ceil(wx1 / tileWorldW);
          const iy0 = Math.floor(wy0 / tileWorldH);
          const iy1 = Math.ceil(wy1 / tileWorldH);
          for (let iy = iy0; iy <= iy1; iy++) {
            const sy = toScreenY(iy * tileWorldH);
            for (let ix = ix0; ix <= ix1; ix++) {
              const sx = toScreenX(ix * tileWorldW);
              ctx.drawImage(
                tileImg,
                tileRect.x,
                tileRect.y,
                tileRect.w,
                tileRect.h,
                Math.floor(sx),
                Math.floor(sy),
                Math.ceil(tilePx) + 1,
                Math.ceil(tilePy) + 1,
              );
            }
          }
        }
      }
    }

    // 0.1) PoE1 직업별 섹터 배경 문양 (BackgroundStr / Dex / Int / StrDex / StrInt / DexInt)
    if (layout.game === "poe1" && atlas && manifest?.backgrounds && selectedClass) {
      const classBg = layout.classBackdrops?.[selectedClass];
      const spr = classBg ? manifest.backgrounds[classBg.asset] : undefined;
      if (classBg && spr && spr.w > 0 && spr.h > 0) {
        const dw = spr.w * 2.66 * cam.zoom;
        const dh = spr.h * 2.66 * cam.zoom;
        const sx = toScreenX(classBg.x);
        const sy = toScreenY(classBg.y);
        if (
          sx + dw / 2 >= -120 &&
          sx - dw / 2 <= viewW + 120 &&
          sy + dh / 2 >= -120 &&
          sy - dh / 2 <= viewH + 120
        ) {
          const img = sheetImage(spr.sheet);
          if (img && img.complete && img.naturalWidth > 0) {
            ctx.drawImage(img, spr.x, spr.y, spr.w, spr.h, sx - dw / 2, sy - dh / 2, dw, dh);
          }
        }
      }
    }

    // 0.2) PoE2 중앙 초상화 + 회전 활성 방향 링(BGTreeActive) + 중앙 황금 나침반 프레임(BGTree)
    if (layout.game === "poe2" && atlas && manifest) {
      const cp = selectedClass ? layout.centerPortraits?.[selectedClass] : undefined;
      if (cp) {
        const sx = toScreenX(cp.x);
        const sy = toScreenY(cp.y);
        const maxDim = Math.max(cp.width, cp.height, cp.bgWidth ?? 0, cp.activeWidth ?? 0) * cam.zoom;
        if (
          sx + maxDim / 2 >= -120 &&
          sx - maxDim / 2 <= viewW + 120 &&
          sy + maxDim / 2 >= -120 &&
          sy - maxDim / 2 <= viewH + 120
        ) {
          // 1) 중앙 직업/어센던시 초상화
          const centerAssetKey =
            (selectedAscendancy && cp.ascendancyAssets?.[selectedAscendancy]) || cp.defaultAsset;
          const centerSpr = centerAssetKey ? manifest.ascendancies?.[centerAssetKey] : undefined;
          if (centerSpr && centerSpr.w > 0 && centerSpr.h > 0) {
            const img = sheetImage(centerSpr.sheet);
            if (img && img.complete && img.naturalWidth > 0) {
              const dw = cp.width * cam.zoom;
              const dh = cp.height * cam.zoom;
              ctx.drawImage(
                img,
                centerSpr.x,
                centerSpr.y,
                centerSpr.w,
                centerSpr.h,
                sx - dw / 2,
                sy - dh / 2,
                dw,
                dh,
              );
            }
          }

          // 2) 선택 직업 시작 노드를 가리키는 회전 포인터 링(BGTreeActive)
          const activeSpr = cp.activeAsset ? manifest.backgrounds?.[cp.activeAsset] : undefined;
          if (activeSpr && activeSpr.w > 0 && activeSpr.h > 0 && cp.activeWidth && cp.activeHeight) {
            const img = sheetImage(activeSpr.sheet);
            if (img && img.complete && img.naturalWidth > 0) {
              const dw = cp.activeWidth * cam.zoom;
              const dh = cp.activeHeight * cam.zoom;
              ctx.save();
              ctx.translate(sx, sy);
              if (typeof cp.startAngle === "number" && Number.isFinite(cp.startAngle)) {
                ctx.rotate(cp.startAngle);
              }
              ctx.drawImage(
                img,
                activeSpr.x,
                activeSpr.y,
                activeSpr.w,
                activeSpr.h,
                -dw / 2,
                -dh / 2,
                dw,
                dh,
              );
              ctx.restore();
            }
          }

          // 3) 중앙 황금 나침반 외곽 프레임: 1.0 퀘스트 메달 활성화 시 공식 이중 트랙 링(PassiveTreeMainCircleBonuses) 우선 사용
          const bonusRingImg = questPlacements.length > 0 ? bonusRingImgRef.current : null;
          if (
            bonusRingImg &&
            bonusRingImg.complete &&
            bonusRingImg.naturalWidth > 0 &&
            cp.bgWidth &&
            cp.bgHeight
          ) {
            const dw = cp.bgWidth * cam.zoom;
            const dh = cp.bgHeight * cam.zoom;
            ctx.drawImage(bonusRingImg, sx - dw / 2, sy - dh / 2, dw, dh);
          } else {
            const frameSpr = cp.bgAsset ? manifest.backgrounds?.[cp.bgAsset] : undefined;
            if (frameSpr && frameSpr.w > 0 && frameSpr.h > 0 && cp.bgWidth && cp.bgHeight) {
              const img = sheetImage(frameSpr.sheet);
              if (img && img.complete && img.naturalWidth > 0) {
                const dw = cp.bgWidth * cam.zoom;
                const dh = cp.bgHeight * cam.zoom;
                ctx.drawImage(
                  img,
                  frameSpr.x,
                  frameSpr.y,
                  frameSpr.w,
                  frameSpr.h,
                  sx - dw / 2,
                  sy - dh / 2,
                  dw,
                  dh,
                );
              }
            }
          }
        }
      }
    }

    // 0.3) 어센던시(전직 · 블러드라인) 배경 초상화 렌더링
    // ctx.filter("brightness(0.5)")는 매 프레임 오프스크린 필터 버퍼를 유발하므로 globalAlpha로 대체
    if (atlas && manifest?.ascendancies && layout.ascendancies?.length) {
      const dimAlpha = layout.game === "poe2" ? 0.45 : 0.5;
      for (const bg of layout.ascendancies) {
        // PoE2 대체 전직(예: Abyssal Lich ↔ Lich) 표시 규칙 준수
        if (bg.replaceBy && bg.replaceBy === selectedAscendancy) continue;
        if (bg.replace && bg.name !== selectedAscendancy) continue;
        if (
          bg.kind === "classCenter" &&
          selectedClass &&
          bg.className &&
          bg.className !== selectedClass
        ) {
          continue;
        }

        const dw = bg.width * cam.zoom;
        const dh = bg.height * cam.zoom;
        const sx = toScreenX(bg.x);
        const sy = toScreenY(bg.y);
        if (
          sx + dw / 2 < -120 ||
          sx - dw / 2 > viewW + 120 ||
          sy + dh / 2 < -120 ||
          sy - dh / 2 > viewH + 120
        ) {
          continue;
        }

        // 다른 직업의 초상화는 사용자가 트리를 탐색해 그 영역을 보거나 전직을 살펴볼 때 불러온다.
        if (layout.game === "poe2" && selectedClass && bg.className !== selectedClass && !classPortraitAssets.has(bg.asset) &&
          !browsingTreeRef.current && hovered?.node.ascendancy !== bg.name &&
          activeAsc.isOther(bg.name)) continue;
        const spr = manifest.ascendancies[bg.asset];
        if (!spr || spr.w <= 0 || spr.h <= 0) continue;
        const img = sheetImage(spr.sheet);
        if (!img || !img.complete || img.naturalWidth === 0) continue;

        const isSelected =
          bg.kind === "classCenter" ||
          activeAsc.isPrimary(bg.name) ||
          activeAsc.isSecondary(bg.name);

        ctx.globalAlpha = isSelected ? 1 : dimAlpha;
        ctx.drawImage(img, spr.x, spr.y, spr.w, spr.h, sx - dw / 2, sy - dh / 2, dw, dh);
      }
      ctx.globalAlpha = 1;
    }

    // 0.4) 패시브 클러스터 원형 그룹 배경 문양 (PoE1 PSGroupBackground1~3 / 클러스터 Alt / PoE2 group.background)
    if (atlas && manifest?.backgrounds && layout.groups?.length) {
      const worldScale = layout.game === "poe1" ? 2.66 : 2.0;
      for (const grp of layout.groups) {
        const spr = manifest.backgrounds[grp.asset];
        if (!spr || spr.w <= 0 || spr.h <= 0) continue;
        const dw = spr.w * worldScale * cam.zoom;
        const dh = spr.h * worldScale * cam.zoom;
        if (dw < 6 && dh < 6) continue;
        const sx = toScreenX(grp.x);
        const sy = toScreenY(grp.y);
        const halfH = grp.isHalf ? dh : dh / 2;
        if (
          sx + dw / 2 < -60 ||
          sx - dw / 2 > viewW + 60 ||
          sy + halfH < -60 ||
          sy - halfH > viewH + 60
        ) {
          continue;
        }
        const img = sheetImage(spr.sheet);
        if (!img || !img.complete || img.naturalWidth === 0) continue;

        if (grp.isHalf) {
          // 대형 원형 문양(PSGroupBackground3 등): 상반구 원본 + 하반구 수직 대칭 미러링
          ctx.drawImage(img, spr.x, spr.y, spr.w, spr.h, sx - dw / 2, sy - dh, dw, dh);
          ctx.save();
          ctx.translate(sx, sy);
          ctx.scale(1, -1);
          ctx.drawImage(img, spr.x, spr.y, spr.w, spr.h, -dw / 2, -dh, dw, dh);
          ctx.restore();
        } else {
          ctx.drawImage(img, spr.x, spr.y, spr.w, spr.h, sx - dw / 2, sy - dh / 2, dw, dh);
        }
      }
    }

    const canDrawNode = (id: number) => !lockedNodeIds.has(id) || unlockPreviewIds.has(id);

    // 0.5) 클러스터·주요 노드·숙련 배경 문양(activeEffectImage) — 네이티브 Layer 15(연결선·노드 뒤)
    if (manifest && effectNodes.length > 0) {
      if (layout.game === "poe2") {
        // PoE2 배경 문양은 미할당일 때 흐리고, 선행 노드를 가리키면 원래 실루엣을 녹색으로 표시한다.
        const effectDiameter = 760 * cam.zoom;
        if (effectDiameter >= 14) {
          const half = effectDiameter / 2;
          for (const n of effectNodes) {
            if (!canDrawNode(n.id)) continue;
            const sx = toScreenX(n.x);
            const sy = toScreenY(n.y);
            if (
              sx + half < -40 ||
              sx - half > viewW + 40 ||
              sy + half < -40 ||
              sy - half > viewH + 40
            ) {
              continue;
            }
            const entry = manifest.icons[n.activeEffectImage!];
            const bgRect = entry ? entry.active || entry.inactive || null : null;
            if (!bgRect) continue;
            const isAddedEff = !unlockPreviewIds.has(n.id) && addedSet.has(n.id);
            const isRefundedEff = !unlockPreviewIds.has(n.id) && refundedSet.has(n.id);
            const isAllocEff =
              n.type !== "OnlyImage" && (allocSet.has(n.id) || isAddedEff || isRefundedEff);
            const preview = unlockPreviewIds.has(n.id);
            const effFilter = preview
              ? UNLOCK_PREVIEW_FILTER
              : isAddedEff
                ? readOnly
                  ? DIFF_ADDED_GREEN_FILTER
                  : DIFF_ADDED_CYAN_FILTER
                : isRefundedEff
                  ? DIFF_REFUNDED_RED_FILTER
                  : null;
            ctx.globalAlpha = preview ? 0.65 : isAllocEff ? 0.95 : 0.15;
            if (effFilter) ctx.filter = effFilter;
            drawSpriteCentered(ctx, sheetImage, bgRect, sx, sy, effectDiameter);
            if (effFilter) ctx.filter = "none";
          }
          ctx.globalAlpha = 1;
        }
      } else {
        // PoE1: 할당된 숙련(Mastery) 노드의 masteryActiveEffect 문양 점등
        ctx.globalAlpha = 0.85;
        for (const n of effectNodes) {
          if (!canDrawNode(n.id)) continue;
          const isAllocEff = allocSet.has(n.id) || addedSet.has(n.id);
          if (!isAllocEff) continue;
          const entry = manifest.icons[n.activeEffectImage!];
          const bgRect = entry ? entry.active || entry.inactive || null : null;
          if (!bgRect || bgRect.w <= 0) continue;
          const diameter = bgRect.w * 2.66 * cam.zoom;
          if (diameter < 12) continue;
          const sx = toScreenX(n.x);
          const sy = toScreenY(n.y);
          const half = diameter / 2;
          if (
            sx + half < -40 ||
            sx - half > viewW + 40 ||
            sy + half < -40 ||
            sy - half > viewH + 40
          ) {
            continue;
          }
          drawSpriteCentered(ctx, sheetImage, bgRect, sx, sy, diameter);
        }
        ctx.globalAlpha = 1;
      }
    }

    // 1) 간선(연결선) 배치 드로우 — 수천 개 미할당/할당 선을 스타일별 단일 Path로 묶어 stroke 호출 최소화
    const edgePadWorld = Math.max(450, 220 / cam.zoom);
    const edgeMinX = cam.x - cx / cam.zoom - edgePadWorld;
    const edgeMaxX = cam.x + cx / cam.zoom + edgePadWorld;
    const edgeMinY = cam.y - cy / cam.zoom - edgePadWorld;
    const edgeMaxY = cam.y + cy / cam.zoom + edgePadWorld;

    const appendEdgeGeometry = (e: PrecomputedEdge) => {
      const sx1 = toScreenX(e.a.x);
      const sy1 = toScreenY(e.a.y);
      const sx2 = toScreenX(e.b.x);
      const sy2 = toScreenY(e.b.y);
      if (e.orbitX !== null && e.orbitY !== null) {
        const ox = toScreenX(e.orbitX);
        const oy = toScreenY(e.orbitY);
        const rad = Math.hypot(sx1 - ox, sy1 - oy);
        const from = Math.atan2(sy1 - oy, sx1 - ox);
        const to = Math.atan2(sy2 - oy, sx2 - ox);
        // 배치 패스에서 이전 간선 끝점과 직선으로 이어지지 않도록 호 시작점으로 명시 이동
        ctx.moveTo(ox + rad * Math.cos(from), oy + rad * Math.sin(from));
        ctx.arc(ox, oy, rad, from, to, Math.sin(to - from) < 0);
      } else {
        ctx.moveTo(sx1, sy1);
        ctx.lineTo(sx2, sy2);
      }
    };

    const strokeEdgeBucket = (bucket: PrecomputedEdge[], color: string, lineWidth: number) => {
      if (bucket.length === 0) return;
      ctx.beginPath();
      for (let i = 0; i < bucket.length; i++) {
        appendEdgeGeometry(bucket[i]);
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = lineWidth;
      ctx.stroke();
    };

    const drawConnectorPass = (edges: PrecomputedEdge[]) => {
      const bucketInactiveAsc: PrecomputedEdge[] = [];
      const bucketNormal: PrecomputedEdge[] = [];
      const bucketAsc: PrecomputedEdge[] = [];
      const bucketUnlockPreview: PrecomputedEdge[] = [];
      const bucketGoldAlloc: PrecomputedEdge[] = [];
      const specialEdges: PrecomputedEdge[] = [];
      const hasHoverPreview = hoverPreviewSet.size > 1;
      const hoverAction = hoveredDelta?.action;
      const isStageCompare = readOnly && (addedSet.size > 0 || refundedSet.size > 0);

      for (let i = 0; i < edges.length; i++) {
        const e = edges[i];
        if (e.maxX < edgeMinX || e.minX > edgeMaxX || e.maxY < edgeMinY || e.minY > edgeMaxY) {
          continue;
        }
        const aId = e.a.id;
        const bId = e.b.id;
        if (!canDrawNode(aId) || !canDrawNode(bId)) continue;
        if (unlockPreviewIds.has(aId) || unlockPreviewIds.has(bId)) {
          bucketUnlockPreview.push(e);
          continue;
        }
        const nAlloc = allocSet.has(aId);
        const oAlloc = allocSet.has(bId);
        const nAdded = addedSet.has(aId);
        const oAdded = addedSet.has(bId);
        const nRefunded = refundedSet.has(aId);
        const oRefunded = refundedSet.has(bId);
        const isCurrentEdge = nAlloc && oAlloc;
        // 추가 경로: 한쪽 이상이 addedSet이고 반대쪽이 현재·추가 할당 노드인 간선
        const isOverlayAddEdge =
          (nAdded && (oAlloc || oAdded) && !oRefunded) ||
          (oAdded && (nAlloc || nAdded) && !nRefunded);
        // 회수 경로: 이전 단계((alloc \ added) ∪ refunded)에서 양쪽 모두 할당돼 있던 간선
        const nInPrior = (nAlloc && !nAdded) || nRefunded;
        const oInPrior = (oAlloc && !oAdded) || oRefunded;
        const isOverlayRefundEdge = (nRefunded || oRefunded) && nInPrior && oInPrior;

        if (isCurrentEdge) {
          const m1 = getNodeWeaponSet(aId);
          const m2 = getNodeWeaponSet(bId);
          const isHoverDealloc =
            hoverAction === "deallocate" &&
            hasHoverPreview &&
            (hoverPreviewSet.has(aId) || hoverPreviewSet.has(bId));
          if (m1 !== 0 && m2 !== 0 && m1 !== m2) {
            if (isOverlayRefundEdge || isHoverDealloc) {
              specialEdges.push(e);
            } else {
              bucketNormal.push(e);
            }
          } else if (
            m1 === 0 &&
            m2 === 0 &&
            !isOverlayAddEdge &&
            !isOverlayRefundEdge &&
            !isHoverDealloc
          ) {
            bucketGoldAlloc.push(e);
          } else {
            specialEdges.push(e);
          }
          continue;
        }

        const isHoverAlloc =
          hoverAction === "allocate" &&
          hasHoverPreview &&
          ((hoverPreviewSet.has(aId) && (oAlloc || hoverPreviewSet.has(bId))) ||
            (hoverPreviewSet.has(bId) && (nAlloc || hoverPreviewSet.has(aId))));
        if (isHoverAlloc || isOverlayAddEdge || isOverlayRefundEdge) {
          specialEdges.push(e);
          continue;
        }

        if (activeAsc.isOther(e.ascendancy)) {
          bucketInactiveAsc.push(e);
        } else if (e.ascendancy) {
          bucketAsc.push(e);
        } else {
          bucketNormal.push(e);
        }
      }

      strokeEdgeBucket(bucketInactiveAsc, "rgba(110, 128, 165, 0.16)", Math.max(0.8, cam.zoom * 11));
      strokeEdgeBucket(bucketNormal, "rgba(110, 128, 165, 0.28)", Math.max(0.9, cam.zoom * 12));
      strokeEdgeBucket(bucketAsc, "rgba(175, 162, 134, 0.42)", Math.max(0.9, cam.zoom * 14));
      strokeEdgeBucket(
        bucketUnlockPreview,
        "rgba(134, 239, 172, 0.75)",
        Math.max(1.1, cam.zoom * 14),
      );
      strokeEdgeBucket(
        bucketGoldAlloc,
        isStageCompare ? "#d4a857" : "#e5b869",
        Math.max(1.8, cam.zoom * 26),
      );

      for (let i = 0; i < specialEdges.length; i++) {
        const e = specialEdges[i];
        const aId = e.a.id;
        const bId = e.b.id;
        const nAlloc = allocSet.has(aId);
        const oAlloc = allocSet.has(bId);
        const nAdded = addedSet.has(aId);
        const oAdded = addedSet.has(bId);
        const nRefunded = refundedSet.has(aId);
        const oRefunded = refundedSet.has(bId);
        const isCurrentEdge = nAlloc && oAlloc;
        const isOverlayAddEdge =
          (nAdded && (oAlloc || oAdded) && !oRefunded) ||
          (oAdded && (nAlloc || nAdded) && !nRefunded);
        const nInPrior = (nAlloc && !nAdded) || nRefunded;
        const oInPrior = (oAlloc && !oAdded) || oRefunded;
        const isOverlayRefundEdge = (nRefunded || oRefunded) && nInPrior && oInPrior;

        ctx.beginPath();
        appendEdgeGeometry(e);

        if (isCurrentEdge) {
          const m1 = getNodeWeaponSet(aId);
          const m2 = getNodeWeaponSet(bId);
          if (m1 !== 0 && m2 !== 0 && m1 !== m2) {
            ctx.strokeStyle = "rgba(110, 128, 165, 0.28)";
            ctx.lineWidth = Math.max(0.9, cam.zoom * 12);
            ctx.stroke();
          } else if (isOverlayAddEdge) {
            // 단계 비교에서 새로 추가된 할당 경로는 금색 대신 선명한 에메랄드 녹색 간선으로 표시
            ctx.save();
            ctx.strokeStyle = readOnly ? "rgba(34, 197, 94, 0.36)" : "rgba(34, 211, 238, 0.34)";
            ctx.lineWidth = Math.max(4.6, cam.zoom * 46);
            ctx.stroke();
            ctx.strokeStyle = addColor;
            ctx.lineWidth = Math.max(2.3, cam.zoom * 28);
            ctx.stroke();
            ctx.restore();
          } else {
            const edgeMode = m1 || m2;
            ctx.strokeStyle =
              edgeMode === 1
                ? "#ef4444"
                : edgeMode === 2
                  ? "#22c55e"
                  : edgeMode === 3
                    ? "#38bdf8"
                    : isStageCompare
                      ? "#d4a857"
                      : "#e5b869";
            ctx.lineWidth = Math.max(1.8, cam.zoom * 26);
            ctx.stroke();
          }

          if (isOverlayRefundEdge) {
            ctx.save();
            ctx.strokeStyle = "rgba(239, 68, 68, 0.34)";
            ctx.lineWidth = Math.max(4.2, cam.zoom * 42);
            ctx.stroke();
            ctx.strokeStyle = "#f87171";
            ctx.lineWidth = Math.max(2.1, cam.zoom * 24);
            if (cam.zoom >= 0.07) {
              ctx.setLineDash([7, 4]);
            }
            ctx.stroke();
            ctx.restore();
          }
          if (
            hoverAction === "deallocate" &&
            hasHoverPreview &&
            (hoverPreviewSet.has(aId) || hoverPreviewSet.has(bId))
          ) {
            ctx.save();
            ctx.strokeStyle = "#fb923c";
            ctx.lineWidth = Math.max(2.2, cam.zoom * 26);
            ctx.setLineDash([5, 4]);
            ctx.stroke();
            ctx.restore();
          }
        } else if (
          hoverAction === "allocate" &&
          hasHoverPreview &&
          ((hoverPreviewSet.has(aId) && (oAlloc || hoverPreviewSet.has(bId))) ||
            (hoverPreviewSet.has(bId) && (nAlloc || hoverPreviewSet.has(aId))))
        ) {
          ctx.save();
          ctx.strokeStyle = "#fde68a";
          ctx.lineWidth = Math.max(2.2, cam.zoom * 26);
          ctx.setLineDash([6, 4]);
          ctx.stroke();
          ctx.restore();
        } else if (isOverlayAddEdge) {
          ctx.save();
          ctx.strokeStyle = readOnly ? "rgba(34, 197, 94, 0.36)" : "rgba(34, 211, 238, 0.34)";
          ctx.lineWidth = Math.max(4.2, cam.zoom * 42);
          ctx.stroke();

          ctx.strokeStyle = addColor;
          ctx.lineWidth = Math.max(2.2, cam.zoom * 26);
          if (!readOnly && cam.zoom >= 0.08) {
            ctx.setLineDash([8, 4]);
          }
          ctx.stroke();
          ctx.restore();
        } else if (isOverlayRefundEdge) {
          // 이전 단계에서 회수되어 현재 미할당 상태인 경로를 선명한 적색 간선으로 표시
          ctx.save();
          ctx.strokeStyle = "rgba(239, 68, 68, 0.34)";
          ctx.lineWidth = Math.max(4.2, cam.zoom * 42);
          ctx.stroke();

          ctx.strokeStyle = "#f87171";
          ctx.lineWidth = Math.max(2.2, cam.zoom * 26);
          if (cam.zoom >= 0.07) {
            ctx.setLineDash([7, 4]);
          }
          ctx.stroke();
          ctx.restore();
        }
      }
    };

    drawConnectorPass(mainEdges);
    if (centerAscEdges.length > 0) {
      drawConnectorPass(centerAscEdges);
    }

    // 1.5) 활성 주얼 반경 링 렌더링 (다중 중심 jewelRadii 지원 · 호버 중인 주얼은 진하게 표시)
    for (const slot of jewelSlotByNodeId.values()) {
      if (!slot.active || !slot.item) continue;
      const radii =
        slot.item.jewelRadii ?? (slot.item.jewelRadius ? [slot.item.jewelRadius] : []);
      const isHoveredRadius = hoveredJewelSlot?.name === slot.name;
      for (const jr of radii) {
        if (!jr || !jr.active || !(jr.outer > 0)) continue;
        const center = nodeMap.get(jr.nodeId);
        if (!center) continue;
        const jcx = toScreenX(center.x);
        const jcy = toScreenY(center.y);
        const outerPx = jr.outer * cam.zoom;
        const innerPx = jr.inner > 0 ? jr.inner * cam.zoom : 0;
        if (outerPx < 4) continue;

        ctx.save();
        ctx.beginPath();
        ctx.arc(jcx, jcy, outerPx, 0, Math.PI * 2);
        if (innerPx > 0) {
          ctx.arc(jcx, jcy, innerPx, 0, Math.PI * 2, true);
        }
        ctx.fillStyle = isHoveredRadius
          ? "rgba(56, 189, 248, 0.14)"
          : "rgba(56, 189, 248, 0.045)";
        ctx.fill(innerPx > 0 ? "evenodd" : "nonzero");

        ctx.beginPath();
        ctx.arc(jcx, jcy, outerPx, 0, Math.PI * 2);
        ctx.strokeStyle = isHoveredRadius
          ? "rgba(125, 211, 252, 0.85)"
          : "rgba(56, 189, 248, 0.34)";
        ctx.lineWidth = isHoveredRadius ? 2.2 : 1.2;
        if (!isHoveredRadius) ctx.setLineDash([6, 4]);
        ctx.stroke();

        if (innerPx > 0) {
          ctx.beginPath();
          ctx.arc(jcx, jcy, innerPx, 0, Math.PI * 2);
          ctx.stroke();
        }
        ctx.restore();
      }
    }

    // 2) 노드 아이콘 + 프레임 그리기 — 메인/외곽 트리 + PoE2 중앙 투영 어센던시 트리 공용 패스
    const nodePadWorld = 96 / cam.zoom;
    const nodeMinX = cam.x - cx / cam.zoom - nodePadWorld;
    const nodeMaxX = cam.x + cx / cam.zoom + nodePadWorld;
    const nodeMinY = cam.y - cy / cam.zoom - nodePadWorld;
    const nodeMaxY = cam.y + cy / cam.zoom + nodePadWorld;
    const isPoe2 = layout.game === "poe2";

    const drawNodePass = (items: RenderableNode[], isCenterPass: boolean) => {
      for (let i = 0; i < items.length; i++) {
        const item = items[i];
        const n = item.node;
        if (n.x < nodeMinX || n.x > nodeMaxX || n.y < nodeMinY || n.y > nodeMaxY) continue;
        if (!canDrawNode(n.id)) continue;

        const sx = toScreenX(n.x);
        const sy = toScreenY(n.y);
        const { baseR, frameMult } = item;
        const r = Math.max(2.6, baseR * cam.zoom);

        const isAlloc = allocSet.has(n.id);
        const isGranted = grantedNodeSources.has(n.id);
        const isAllocatableByJewel = !isAlloc && hoveredAllocatableSet.has(n.id);
        const socketSlot = item.isSocket ? jewelSlotByNodeId.get(n.id) : undefined;
        const equippedJewel = socketSlot?.item ?? null;
        const isPreview = unlockPreviewIds.has(n.id);
        const isAdded = !isPreview && addedSet.has(n.id);
        const isRefunded = !isPreview && refundedSet.has(n.id);
        // 현재 할당·직접 부여 노드는 활성 외형을 유지하고, 추천 추가 노드를 겹쳐 점등
        const isActive = isAlloc || isGranted || isAdded;
        const isCanAlloc = !isAlloc && canAllocSet.has(n.id);
        const isHit = matchedSet.has(n.id);
        const isSinTarget = !isPreview && sinHighlightSet.has(n.id);
        const sinRank = sinRankMap.get(n.id);
        const isHov =
          hovered?.node.id === n.id && Boolean(hovered.isCenterCopy) === isCenterPass;

        // 씬(Sin) [트리에서 보기] 단일 포커스 스포트라이트 링
        if (isSinTarget) {
          ctx.save();
          ctx.beginPath();
          ctx.arc(sx, sy, r * frameMult + 14, 0, Math.PI * 2);
          ctx.fillStyle = "rgba(56, 232, 255, 0.2)";
          ctx.fill();
          ctx.beginPath();
          ctx.arc(sx, sy, r * frameMult + 8, 0, Math.PI * 2);
          ctx.strokeStyle = "#a5f3fc";
          ctx.lineWidth = 3;
          ctx.shadowColor = "rgba(34, 211, 238, 0.92)";
          ctx.shadowBlur = 16;
          ctx.stroke();
          ctx.restore();
        }

        // 검색 매치 외곽 링
        if (isHit) {
          ctx.beginPath();
          ctx.arc(sx, sy, r * frameMult + 4, 0, Math.PI * 2);
          ctx.strokeStyle = "#facc15";
          ctx.lineWidth = 2.4;
          ctx.stroke();
        }

        // 선행 노드를 가리키면 아직 잠긴 종속 노드를 강조한다.
        if (isPreview) {
          ctx.save();
          ctx.beginPath();
          ctx.arc(sx, sy, r * frameMult + 3, 0, Math.PI * 2);
          ctx.fillStyle = "rgba(74, 222, 128, 0.16)";
          ctx.fill();
          ctx.strokeStyle = "rgba(134, 239, 172, 0.85)";
          ctx.lineWidth = Math.max(1.4, r * 0.14);
          ctx.stroke();
          ctx.restore();
        }

        // 단계 비교·추천 노드 겹쳐보기 외곽 오라 & 링 (추가=녹색/시안, 회수=적색 오라+점선 링)
        if (isAdded) {
          ctx.save();
          const outerR = r * (r >= 4 ? frameMult : 1.45) + 3;
          ctx.beginPath();
          ctx.arc(sx, sy, outerR + 4, 0, Math.PI * 2);
          ctx.fillStyle = readOnly ? "rgba(34, 197, 94, 0.28)" : "rgba(34, 211, 238, 0.24)";
          ctx.fill();
          ctx.beginPath();
          ctx.arc(sx, sy, outerR, 0, Math.PI * 2);
          ctx.strokeStyle = addColor;
          ctx.lineWidth = Math.max(2.4, r * 0.24);
          ctx.shadowColor = readOnly ? "rgba(34, 197, 94, 0.85)" : "rgba(34, 211, 238, 0.78)";
          ctx.shadowBlur = 11;
          ctx.stroke();
          ctx.restore();
        } else if (isRefunded) {
          ctx.save();
          const outerR = r * (r >= 4 ? frameMult : 1.45) + 3;
          ctx.beginPath();
          ctx.arc(sx, sy, outerR + 4, 0, Math.PI * 2);
          ctx.fillStyle = "rgba(239, 68, 68, 0.26)";
          ctx.fill();
          ctx.beginPath();
          ctx.arc(sx, sy, outerR, 0, Math.PI * 2);
          ctx.strokeStyle = "#f87171";
          ctx.lineWidth = Math.max(2.4, r * 0.24);
          ctx.shadowColor = "rgba(239, 68, 68, 0.85)";
          ctx.shadowBlur = 11;
          ctx.setLineDash([5, 3]);
          ctx.stroke();
          ctx.restore();
        }

        // 과대망상·성유 등 활성 아이템으로 직접 부여된 패시브 노드 보라·금빛 오라 링
        if (isGranted && !isAdded && !isRefunded) {
          ctx.save();
          const grantR = r * (r >= 4 ? frameMult : 1.45) + 3;
          ctx.beginPath();
          ctx.arc(sx, sy, grantR + 3, 0, Math.PI * 2);
          ctx.fillStyle = "rgba(192, 132, 252, 0.2)";
          ctx.fill();
          ctx.beginPath();
          ctx.arc(sx, sy, grantR, 0, Math.PI * 2);
          ctx.strokeStyle = "#c084fc";
          ctx.lineWidth = Math.max(2.2, r * 0.22);
          ctx.shadowColor = "rgba(192, 132, 252, 0.8)";
          ctx.shadowBlur = 10;
          ctx.stroke();
          ctx.restore();
        } else if (isAllocatableByJewel) {
          // 무로부터 / 통제된 변태 등 반경 내 비연결 할당 가능 후보 점선 시안 링
          ctx.save();
          ctx.beginPath();
          ctx.arc(sx, sy, r * (r >= 4 ? frameMult : 1.35) + 2.5, 0, Math.PI * 2);
          ctx.strokeStyle = "rgba(103, 232, 249, 0.82)";
          ctx.lineWidth = Math.max(1.8, r * 0.18);
          ctx.setLineDash([4, 3]);
          ctx.stroke();
          ctx.restore();
        }

        // 충분히 확대된 경우 공식 GGG 아이콘 + 프레임 스프라이트 렌더링
        // 단계 비교에서 추가·회수된 노드는 프레임·아이콘 자체를 녹색/시안/적색으로 직접 착색한다
        const effNode =
          isAlloc && (n.isAttribute || Boolean(n.variantOptions?.length))
            ? resolveEffectiveNode(n)
            : n;
        const nodeWs = isAlloc ? getNodeWeaponSet(n.id) : 0;
        const isVisualActive = isActive || isRefunded;
        const spriteFilter = isPreview
          ? UNLOCK_PREVIEW_FILTER
          : isAdded
            ? readOnly
              ? DIFF_ADDED_GREEN_FILTER
              : DIFF_ADDED_CYAN_FILTER
            : isRefunded
              ? DIFF_REFUNDED_RED_FILTER
              : null;
        let drewIcon = false;
        let drewFrame = false;

        const inRange = manifest && baseR * cam.zoom * ZOOM_IN_STEP >= NODE_SPRITE_MIN_RADIUS;
        // 주얼 소켓은 원본 PoB와 동일하게 MasteryBlank 배경 원판을 생략하고 소켓 프레임만 렌더링한다
        const iconRect =
          inRange && !item.isSocket
            ? resolveNodeIcon(effNode, manifest, isVisualActive, isCanAlloc)
            : null;
        const frameRect = inRange
          ? resolveNodeFrame(effNode, manifest, isVisualActive, isCanAlloc, selectedAscendancy)
          : null;
        if (r < NODE_SPRITE_MIN_RADIUS) {
          if (iconRect && !atlas?.images[iconRect.sheet]) upcomingSheets.add(iconRect.sheet);
          if (frameRect && !atlas?.images[frameRect.sheet]) upcomingSheets.add(frameRect.sheet);
        } else if (manifest) {
          if (spriteFilter) ctx.filter = spriteFilter;

          if (iconRect) {
            if (r >= 5.5) {
              // 확대 뷰(보통 300개 미만 가시): 원형 클리핑으로 또렷한 아이콘 표현
              ctx.save();
              ctx.beginPath();
              ctx.arc(sx, sy, r, 0, Math.PI * 2);
              ctx.clip();
              ctx.fillStyle = isAdded
                ? readOnly
                  ? "#062b16"
                  : "#08293a"
                : isRefunded
                  ? "#310b12"
                  : "#0b0e16";
              ctx.fillRect(sx - r, sy - r, r * 2, r * 2);
              // PoE2 active/disabled 공용 시트는 추가 fillRect 대신 globalAlpha 감광으로 동등 표현
              if (isPoe2 && !isVisualActive && !isPreview) ctx.globalAlpha = 0.48;
              drewIcon = drawSpriteCentered(ctx, sheetImage, iconRect, sx, sy, r * 2.08);
              if (isPoe2 && !isVisualActive) ctx.globalAlpha = 1;
              ctx.restore();
            } else {
              // 축소 뷰(수천 노드 동시 가시): 노드당 stencil clip을 생략하고 프레임 내접 크기로 그려 60fps 유지
              const dimPoe2 = isPoe2 && !isVisualActive && !isPreview;
              if (dimPoe2) ctx.globalAlpha = 0.48;
              drewIcon = drawSpriteCentered(ctx, sheetImage, iconRect, sx, sy, r * 1.56);
              if (dimPoe2) ctx.globalAlpha = 1;
            }
          }

          if (frameRect) {
            drewFrame = drawSpriteCentered(
              ctx,
              sheetImage,
              frameRect,
              sx,
              sy,
              r * 2 * frameMult,
            );
          }
          if (spriteFilter) ctx.filter = "none";

          // 단계 비교·추천 노드는 축소 뷰(r < 5.5)에서도 본체 색이 즉시 구분되도록 반투명 색상 워시를 덧입힌다
          if ((isAdded || isRefunded) && (drewIcon || drewFrame)) {
            ctx.save();
            ctx.beginPath();
            ctx.arc(sx, sy, r * (drewFrame ? Math.min(frameMult * 0.78, 1.05) : 1), 0, Math.PI * 2);
            const tintAlpha = r >= 5.5 ? 0.24 : 0.42;
            ctx.fillStyle = isAdded
              ? readOnly
                ? `rgba(34, 197, 94, ${tintAlpha})`
                : `rgba(34, 211, 238, ${tintAlpha})`
              : `rgba(239, 68, 68, ${tintAlpha})`;
            ctx.fill();
            ctx.restore();
          }
        }

        // 장착된 주얼이 있는 주얼 소켓 노드는 공식 주얼 WebP 아트워크 + 희귀도 링 오버레이 렌더링
        if (equippedJewel) {
          const jImg = equippedJewel.iconUrl
            ? ensureJewelImage(equippedJewel.iconUrl, triggerRedraw)
            : null;
          // PoE2 원형 소켓은 8구슬·환영·리치 외곽 링이 가려지지 않도록 내부 홈(0.64r) 안에 주얼을 배치한다
          const jR = Math.max(r * (isPoe2 ? 0.64 : 0.92), 3.6);
          ctx.save();
          ctx.beginPath();
          ctx.arc(sx, sy, jR, 0, Math.PI * 2);
          ctx.fillStyle = "rgba(10, 9, 14, 0.92)";
          ctx.fill();
          if (jImg && jR >= 4.5) {
            ctx.save();
            ctx.beginPath();
            ctx.arc(sx, sy, jR * 0.92, 0, Math.PI * 2);
            ctx.clip();
            const drawSz = jR * 1.92;
            ctx.drawImage(jImg, sx - drawSz / 2, sy - drawSz / 2, drawSz, drawSz);
            if (!socketSlot?.active) {
              ctx.fillStyle = "rgba(8, 10, 16, 0.56)";
              ctx.fillRect(sx - jR, sy - jR, jR * 2, jR * 2);
            }
            ctx.restore();
          } else {
            // 축소 뷰에서도 주얼 장착 여부를 한눈에 알아볼 수 있는 희귀도 마름모 보석 마커
            ctx.beginPath();
            ctx.moveTo(sx, sy - jR * 0.72);
            ctx.lineTo(sx + jR * 0.72, sy);
            ctx.lineTo(sx, sy + jR * 0.72);
            ctx.lineTo(sx - jR * 0.72, sy);
            ctx.closePath();
            ctx.fillStyle = jewelRarityStroke(equippedJewel.rarity);
            ctx.fill();
          }
          ctx.beginPath();
          ctx.arc(sx, sy, jR, 0, Math.PI * 2);
          ctx.strokeStyle = socketSlot?.active
            ? jewelRarityStroke(equippedJewel.rarity)
            : "rgba(148, 163, 184, 0.55)";
          ctx.lineWidth = Math.max(isPoe2 ? 1.4 : 1.8, r * (isPoe2 ? 0.11 : 0.16));
          ctx.stroke();
          ctx.restore();
          drewIcon = true;
        }

        // 스프라이트 미로드/원거리 축소/소켓 등 폴백 원형 표시
        if (!drewIcon && !drewFrame) {
          ctx.beginPath();
          ctx.arc(sx, sy, r, 0, Math.PI * 2);
          if (isPreview) {
            ctx.fillStyle = "#166534";
            ctx.strokeStyle = "#86efac";
          } else if (isAdded) {
            ctx.fillStyle = readOnly ? "#22c55e" : "#06b6d4";
            ctx.strokeStyle = readOnly ? "#dcfce7" : addOutline;
          } else if (isRefunded) {
            ctx.fillStyle = "#ef4444";
            ctx.strokeStyle = "#fecaca";
          } else if (isAlloc) {
            ctx.fillStyle =
              n.type === "Keystone"
                ? "#f59e0b"
                : n.type === "Socket"
                  ? "#06b6d4"
                  : "#d49b42";
            ctx.strokeStyle = "#fff3d1";
          } else {
            ctx.fillStyle =
              n.type === "Keystone"
                ? "#362a1d"
                : n.type === "Notable"
                  ? "#252b3b"
                  : n.type === "Socket"
                    ? "#183340"
                    : n.type === "Mastery"
                      ? "#2c2142"
                      : "#171c28";
            ctx.strokeStyle = n.ascendancy ? "rgba(229, 184, 105, 0.55)" : "#435170";
          }
          ctx.fill();
          ctx.lineWidth = isHov ? 2.5 : Math.max(1, r * 0.22);
          ctx.stroke();
        } else if (drewIcon && !drewFrame) {
          // 아이콘은 그려졌지만 전용 프레임이 없는 경우 얇은 메탈릭 테두리 보강
          ctx.beginPath();
          ctx.arc(sx, sy, r, 0, Math.PI * 2);
          ctx.strokeStyle = isAdded
            ? addOutline
            : isRefunded
              ? "#fb7185"
              : isAlloc
                ? "#f5d487"
                : isCanAlloc
                  ? "#a88f5a"
                  : "#475569";
          ctx.lineWidth = Math.max(1.2, r * 0.14);
          ctx.stroke();
        }

        // 확대 상태에서 추천 노드 위 소형 배지(#1/#2/#3 또는 +추천 / -회수) 표시
        if ((isAdded || isRefunded) && r >= 7.5) {
          const badgeText =
            sinRank !== undefined
              ? `#${sinRank}`
              : isAdded && (n.type === "Notable" || n.type === "Keystone" || n.type === "Socket" || n.ascendancy)
                ? addLabel
                : isRefunded && (n.type === "Notable" || n.type === "Keystone" || n.ascendancy)
                  ? isKo
                    ? "-회수"
                    : "-Cut"
                  : null;
          if (badgeText) {
            ctx.save();
            ctx.font = "700 10px Pretendard, system-ui, sans-serif";
            const tw = ctx.measureText(badgeText).width;
            const bw = tw + 10;
            const bh = 15;
            const bx = sx - bw / 2;
            const by = sy - r * frameMult - bh - 4;
            ctx.fillStyle = isAdded
              ? readOnly
                ? "#052e16"
                : "rgba(8, 47, 73, 0.94)"
              : "rgba(76, 15, 29, 0.94)";
            ctx.strokeStyle = isAdded ? addColor : "#f87171";
            ctx.lineWidth = 1.2;
            drawBadgeBackground(ctx, bx, by, bw, bh, 7);
            ctx.fillStyle = isAdded
              ? readOnly
                ? "#dcfce7"
                : "#cffafe"
              : "#ffe4e6";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(badgeText, sx, by + bh / 2 + 0.5);
            ctx.restore();
          }
        }

        // PoE2 무기 세트 I(빨강) / II(초록) / III(파랑) 소속 노드 외곽 링 강조
        if (nodeWs !== 0 && !isAdded && !isRefunded) {
          ctx.beginPath();
          ctx.arc(sx, sy, r * (drewFrame ? frameMult * 0.88 : 1.12), 0, Math.PI * 2);
          ctx.strokeStyle = nodeWs === 1 ? "#ef4444" : nodeWs === 2 ? "#22c55e" : "#38bdf8";
          ctx.lineWidth = Math.max(2, r * 0.18);
          ctx.stroke();
        } else if (dormantNodeIds.has(n.id) && !isAdded && !isRefunded) {
          // 다재다능한 대가 해제로 잠긴 무기 세트 III 보존 노드는 파란 점선 링으로 구분 표시
          ctx.save();
          ctx.beginPath();
          ctx.arc(sx, sy, r * (drewFrame ? frameMult * 0.88 : 1.12), 0, Math.PI * 2);
          ctx.strokeStyle = "rgba(56, 189, 248, 0.78)";
          ctx.lineWidth = Math.max(2, r * 0.18);
          ctx.setLineDash([4, 3]);
          ctx.stroke();
          ctx.restore();
        }

        // 호버 경로/연쇄 해제 미리보기 링 (대상 노드 외 경유·종속 노드 표시)
        if (!isHov && hoverPreviewSet.has(n.id)) {
          ctx.save();
          ctx.beginPath();
          ctx.arc(sx, sy, r * (r >= 4 ? frameMult : 1.35) + 3, 0, Math.PI * 2);
          ctx.strokeStyle = hoveredDelta?.action === "deallocate" ? "#fb923c" : "#fde68a";
          ctx.lineWidth = Math.max(2, r * 0.2);
          ctx.setLineDash([4, 3]);
          ctx.stroke();
          ctx.restore();
        }

        if (r >= 10 && n.type !== "ClassStart" && n.type !== "AscendClassStart") {
          // 불길한 소켓·히든 성유·무료 할당은 호버 툴팁에서만 안내하고 캔버스 테두리·하단 라벨은 생략해 트리 시인성을 유지한다.
          const specialBadges = getPassiveSpecialBadges(n, isKo, false).filter(
            (b) => b.kind !== "sinister" && b.kind !== "anoint" && b.kind !== "free",
          );
          const showCanvasPill =
            specialBadges.length > 0 &&
            (!passiveUnlockAscendancy(n) || n.type !== "Normal" || isPreview);
          if (showCanvasPill) {
            const tone = specialBadges[0].tone;
            const pal = SPECIAL_CANVAS_COLORS[tone];
            const pillText = specialBadges.map((b) => b.shortLabel).join(" · ");
            ctx.save();
            ctx.font = "600 9.5px Pretendard, system-ui, sans-serif";
            const tw = ctx.measureText(pillText).width;
            const bw = tw + 10;
            const bh = 14;
            const bx = sx - bw / 2;
            const by = sy + r * frameMult + 4;
            ctx.fillStyle = pal.fill;
            ctx.strokeStyle = pal.stroke;
            ctx.lineWidth = 1;
            drawBadgeBackground(ctx, bx, by, bw, bh, 6);
            ctx.fillStyle = pal.text;
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(pillText, sx, by + bh / 2 + 0.5);
            ctx.restore();
          }
        }

        // 호버 하이라이트
        if (isHov) {
          ctx.beginPath();
          ctx.arc(
            sx,
            sy,
            r * (drewFrame ? (n.ascendancy ? frameMult * 0.8 : frameMult * 0.94) : 1.1),
            0,
            Math.PI * 2,
          );
          ctx.strokeStyle = "#fff8dc";
          ctx.lineWidth = 2.2;
          ctx.stroke();
        }
      }
    };

    drawNodePass(renderableMainNodes, false);
    if (renderableCenterNodes.length > 0) {
      drawNodePass(renderableCenterNodes, true);
    }

    // 2.4) PoE2 어쌔신 '프로스페로의 칼날' 하단 공식 동전 소켓 2칸 (원본 + 중앙 투영)
    if (coinSocketPlacements.length > 0) {
      drawAssassinCoinSockets(ctx, coinSocketPlacements, coinSheetImgRef.current, {
        toScreenX,
        toScreenY,
        zoom: cam.zoom,
        viewW,
        viewH,
        prosperoAllocated,
        slotByName: coinSlotByName,
        hoveredKey: hoveredCoinSocketRef.current?.placement.key ?? null,
        selectedKey: coinPicker?.placement.key ?? null,
        hoveredSlotName: hoveredCoinSocketRef.current?.placement.slotName ?? null,
        selectedSlotName: coinPicker?.placement.slotName ?? null,
      });
    }

    // 2.5) PoE2 중앙 어센던시 링 외곽 퀘스트 보상 메달 (1~5장 16종 + 엔드게임 원정 은혜 3종)
    if (questPlacements.length > 0) {
      const sheet = questSheetImgRef.current;
      const sheetLoaded = Boolean(sheet && sheet.complete && sheet.naturalWidth > 0);
      const drawSize = MEDALLION_WORLD_SIZE * cam.zoom;
      const iconSize = MEDALLION_ICON_SIZE * cam.zoom;
      const glowSize = MEDALLION_GLOW_SIZE * cam.zoom;
      const activeHoverId =
        questPicker?.placement.medallion.id ?? hoveredQuestRef.current?.placement.medallion.id ?? null;

      for (let i = 0; i < questPlacements.length; i++) {
        const p = questPlacements[i];
        const sx = toScreenX(p.wx);
        const sy = toScreenY(p.wy);
        if (
          sx + glowSize < -40 ||
          sx - glowSize > viewW + 40 ||
          sy + glowSize < -40 ||
          sy - glowSize > viewH + 40
        ) {
          continue;
        }
        const qState = resolveQuestMedallionState(p.medallion, effectiveConfigValues);
        const isHover = activeHoverId === p.medallion.id;

        if (drawSize < 6.5) {
          ctx.beginPath();
          ctx.arc(sx, sy, Math.max(2.2, drawSize * 0.48), 0, Math.PI * 2);
          ctx.fillStyle = qState.active ? "#d9b061" : "rgba(92, 82, 68, 0.72)";
          ctx.fill();
          ctx.strokeStyle = qState.active ? "#ffe6a6" : "rgba(148, 126, 94, 0.52)";
          ctx.lineWidth = 0.85;
          ctx.stroke();
          continue;
        }

        ctx.save();
        if (!qState.engineBacked && !qState.active) {
          ctx.globalAlpha = isHover ? 0.86 : 0.62;
        }

        if (sheetLoaded && sheet) {
          // 활성 메달은 공식 황금 광륜(BonusBGCanAllocate)을 먼저 그려 인게임 발광감을 재현한다.
          if (qState.active) {
            const gRect = QUEST_MEDALLION_SPRITES.bonusbgcanallocate;
            ctx.save();
            ctx.globalAlpha *= isHover ? 1 : 0.86;
            ctx.drawImage(
              sheet,
              gRect.x,
              gRect.y,
              gRect.w,
              gRect.h,
              sx - glowSize / 2,
              sy - glowSize / 2,
              glowSize,
              glowSize,
            );
            ctx.restore();
          }

          const bgKey: QuestMedallionSpriteKey = isHover ? "bonusbghover" : "bonusbg";
          const bgRect = QUEST_MEDALLION_SPRITES[bgKey];
          ctx.drawImage(
            sheet,
            bgRect.x,
            bgRect.y,
            bgRect.w,
            bgRect.h,
            sx - drawSize / 2,
            sy - drawSize / 2,
            drawSize,
            drawSize,
          );

          const icRect = QUEST_MEDALLION_SPRITES[qState.iconKey];
          ctx.save();
          if (!qState.active) {
            ctx.globalAlpha *= isHover ? 0.96 : 0.82;
          }
          ctx.drawImage(
            sheet,
            icRect.x,
            icRect.y,
            icRect.w,
            icRect.h,
            sx - iconSize / 2,
            sy - iconSize / 2,
            iconSize,
            iconSize,
          );
          ctx.restore();
        } else {
          // 스프라이트 로드 전 짧은 프레임 동안에도 원형 청동 소켓을 깔끔하게 표시한다.
          ctx.beginPath();
          ctx.arc(sx, sy, drawSize * 0.45, 0, Math.PI * 2);
          ctx.fillStyle = qState.active ? "rgba(48, 36, 18, 0.95)" : "rgba(18, 17, 20, 0.92)";
          ctx.fill();
          ctx.strokeStyle = qState.active ? "#e7c174" : "#6c5c45";
          ctx.lineWidth = Math.max(1.2, drawSize * 0.06);
          ctx.stroke();
        }

        if (isHover) {
          ctx.beginPath();
          ctx.arc(sx, sy, drawSize * 0.48, 0, Math.PI * 2);
          ctx.strokeStyle = "#f7dc94";
          ctx.lineWidth = Math.max(1.5, drawSize * 0.055);
          ctx.stroke();
        }
        ctx.restore();
      }
    }

    // 현재 화면을 먼저 그린 뒤 다음 확대 단계에서 보일 노드의 시트만 준비한다.
    if (atlas && upcomingSheets.size) {
      const warmup = () => {
        cancelSheetWarmup.current = null;
        if (!visibleRef.current || document.hidden) return;
        for (const key of upcomingSheets) {
          if (!atlas.images[key]) ensureSheetImage(atlas, key, null, triggerStaleReload);
        }
      };
      if (typeof window.requestIdleCallback === "function") {
        const id = window.requestIdleCallback(warmup);
        cancelSheetWarmup.current = () => window.cancelIdleCallback(id);
      } else {
        const id = window.setTimeout(warmup, INTERACT_SETTLE_MS);
        cancelSheetWarmup.current = () => window.clearTimeout(id);
      }
    }
  };

  drawCanvasRef.current = drawCanvas;

  // React 상태·레이아웃 변경 시 rAF 대기열을 취소하고 즉시 동기화 드로우 (클릭 0ms 피드백 유지)
  useEffect(() => {
    if (rafIdRef.current !== null) {
      window.cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
    if (!visible) {
      if (settleTimerRef.current !== null) window.clearTimeout(settleTimerRef.current);
      settleTimerRef.current = null;
      isInteractingRef.current = false;
      return;
    }
    syncCanvasSize();
    drawCanvasRef.current();
    return () => {
      cancelSheetWarmup.current?.();
      cancelSheetWarmup.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    visible,
    layout,
    nodeMap,
    centerAscProjection,
    effectNodes,
    mainEdges,
    centerAscEdges,
    renderableMainNodes,
    renderableCenterNodes,
    allocSet,
    jewelSlotByNodeId,
    grantedNodeSources,
    hoveredJewelSlot,
    hoveredAllocatableSet,
    weaponSets,
    attributeChoices,
    variantChoices,
    masterySelections,
    addedSet,
    refundedSet,
    canAllocSet,
    matchedSet,
    sinHighlightSet,
    sinRankMap,
    hoverPreviewSet,
    hoveredDelta,
    hovered,
    lockedNodeIds,
    unlockPreviewIds,
    atlas,
    selectedClass,
    selectedAscendancy,
    activeAsc,
    isKo,
    questPlacements,
    effectiveConfigValues,
    hoveredQuest,
    questPicker,
    questSheetReady,
    bonusRingReady,
    coinSocketPlacements,
    coinSlotByName,
    prosperoAllocated,
    hoveredCoinSocket,
    coinPicker,
    coinSheetReady,
  ]);

  const findQuestMedallionAt = (
    clientX: number,
    clientY: number,
    touchBoost = false,
    localPos?: { sx: number; sy: number },
  ): { placement: QuestMedallionPlacement; sx: number; sy: number } | null => {
    if (questPlacements.length === 0) return null;
    const wrap = wrapRef.current;
    if (!wrap) return null;
    let sx: number;
    let sy: number;
    let viewW: number;
    let viewH: number;
    if (localPos && canvasSizeRef.current.width > 0 && canvasSizeRef.current.height > 0) {
      sx = localPos.sx;
      sy = localPos.sy;
      viewW = canvasSizeRef.current.width;
      viewH = canvasSizeRef.current.height;
    } else {
      const rect = wrap.getBoundingClientRect();
      sx = clientX - rect.left;
      sy = clientY - rect.top;
      viewW = rect.width;
      viewH = rect.height;
    }
    const cam = camRef.current;
    const wx = cam.x + (sx - viewW / 2) / cam.zoom;
    const wy = cam.y + (sy - viewH / 2) / cam.zoom;
    const hit = hitTestQuestMedallion(questPlacements, wx, wy, cam.zoom, touchBoost);
    return hit ? { placement: hit, sx, sy } : null;
  };

  const openQuestPickerAt = (placement: QuestMedallionPlacement) => {
    const wrap = wrapRef.current;
    const wrapW = wrap?.clientWidth ?? 640;
    const wrapH = wrap?.clientHeight ?? 480;
    const popW = 356;
    const choiceCount = placement.medallion.choices?.length ?? 1;
    const popH = Math.min(390, 210 + choiceCount * 54);
    const cam = camRef.current;
    const nodeSx = wrapW / 2 + (placement.wx - cam.x) * cam.zoom;
    const nodeSy = wrapH / 2 + (placement.wy - cam.y) * cam.zoom;
    // 중앙 링의 왼쪽 메달은 왼쪽으로, 오른쪽 메달은 오른쪽으로 우선 배치해 링 본체를 덜 가린다.
    const preferLeft = placement.wx < 0 && nodeSx - popW - 22 >= 12;
    const rawLeft = preferLeft ? nodeSx - popW - 22 : nodeSx + 22;
    const left = Math.round(Math.max(12, Math.min(rawLeft, wrapW - popW - 12)));
    const top = Math.round(Math.max(12, Math.min(nodeSy - popH / 2, wrapH - popH - 12)));
    setAttrPicker(null);
    setChoicePicker(null);
    setCoinPicker(null);
    setHoveredQuest(null);
    setQuestPicker({ placement, left, top });
  };

  const findCoinSocketAt = (
    clientX: number,
    clientY: number,
    touchBoost = false,
    localPos?: { sx: number; sy: number },
  ): { placement: AssassinCoinSocketPlacement; sx: number; sy: number } | null => {
    if (coinSocketPlacements.length === 0) return null;
    const wrap = wrapRef.current;
    if (!wrap) return null;
    let sx: number;
    let sy: number;
    let viewW: number;
    let viewH: number;
    if (localPos && canvasSizeRef.current.width > 0 && canvasSizeRef.current.height > 0) {
      sx = localPos.sx;
      sy = localPos.sy;
      viewW = canvasSizeRef.current.width;
      viewH = canvasSizeRef.current.height;
    } else {
      const rect = wrap.getBoundingClientRect();
      sx = clientX - rect.left;
      sy = clientY - rect.top;
      viewW = rect.width;
      viewH = rect.height;
    }
    const cam = camRef.current;
    const wx = cam.x + (sx - viewW / 2) / cam.zoom;
    const wy = cam.y + (sy - viewH / 2) / cam.zoom;
    // 중앙 어센던시 링에 투영된 소켓을 우선 판정하고, 이어 메인 트리의 어쌔신 소켓을 판정한다.
    const centerHit = hitTestAssassinCoinSocket(centerCoinSocketPlacements, wx, wy, cam.zoom, touchBoost);
    const hit =
      centerHit ?? hitTestAssassinCoinSocket(mainCoinSocketPlacements, wx, wy, cam.zoom, touchBoost);
    return hit ? { placement: hit, sx, sy } : null;
  };

  const openCoinPickerAt = (placement: AssassinCoinSocketPlacement) => {
    const wrap = wrapRef.current;
    const wrapW = wrap?.clientWidth ?? 640;
    const wrapH = wrap?.clientHeight ?? 480;
    const popW = Math.min(368, Math.max(260, wrapW - 24));
    const popH = 420;
    const cam = camRef.current;
    const nodeSx = wrapW / 2 + (placement.wx - cam.x) * cam.zoom;
    const nodeSy = wrapH / 2 + (placement.wy - cam.y) * cam.zoom;
    const preferLeft = placement.slotIndex === 1 && nodeSx - popW - 24 >= 12;
    const rawLeft = preferLeft ? nodeSx - popW - 24 : nodeSx + 24;
    const left = Math.round(Math.max(12, Math.min(rawLeft, wrapW - popW - 12)));
    const top = Math.round(Math.max(12, Math.min(nodeSy - popH * 0.42, wrapH - popH - 12)));
    setAttrPicker(null);
    setChoicePicker(null);
    setQuestPicker(null);
    setHoveredQuest(null);
    setHoveredCoinSocket(null);
    setCoinPicker({ placement, left, top });
  };

  const findNearestNode = (
    clientX: number,
    clientY: number,
    touchBoost = false,
    localPos?: { sx: number; sy: number },
  ): HoverTarget | null => {
    const wrap = wrapRef.current;
    if (!wrap || !layout) return null;
    let sx: number;
    let sy: number;
    let viewW: number;
    let viewH: number;
    if (localPos && canvasSizeRef.current.width > 0 && canvasSizeRef.current.height > 0) {
      sx = localPos.sx;
      sy = localPos.sy;
      viewW = canvasSizeRef.current.width;
      viewH = canvasSizeRef.current.height;
    } else {
      const rect = wrap.getBoundingClientRect();
      sx = clientX - rect.left;
      sy = clientY - rect.top;
      viewW = rect.width;
      viewH = rect.height;
    }
    const cam = camRef.current;
    const wx = cam.x + (sx - viewW / 2) / cam.zoom;
    const wy = cam.y + (sy - viewH / 2) / cam.zoom;
    // 데스크톱 호버는 실제 노드 시각 반지름 기준(최소 9px)으로 빈 공간 오탐지 방지, 터치는 손가락 보정(28px)
    const minWorldR = (touchBoost ? 28 : 9) / cam.zoom;
    const quickCap = Math.max(155, minWorldR);
    let best: TreeLayoutNode | null = null;
    let bestIsCenter = false;
    let bestD2 = Infinity;

    const scan = (items: RenderableNode[], isCenterCopy: boolean) => {
      for (let i = 0; i < items.length; i++) {
        const item = items[i];
        const n = item.node;
        if (n.type === "ClassStart") continue;
        const dx = n.x - wx;
        if (dx > quickCap || dx < -quickCap) continue;
        const dy = n.y - wy;
        if (dy > quickCap || dy < -quickCap || lockedNodeIds.has(n.id)) continue;
        const hitR = Math.max(item.baseR * item.frameMult * 1.15, minWorldR);
        const d2 = dx * dx + dy * dy;
        if (d2 <= hitR * hitR && d2 < bestD2) {
          bestD2 = d2;
          best = n;
          bestIsCenter = isCenterCopy;
        }
      }
    };

    if (renderableCenterNodes.length > 0) {
      scan(renderableCenterNodes, true);
    }
    scan(renderableMainNodes, false);
    return best ? { node: best, sx, sy, isCenterCopy: bestIsCenter } : null;
  };

  const clearHideTimer = () => {
    if (hideTimerRef.current !== null) {
      window.clearTimeout(hideTimerRef.current);
      hideTimerRef.current = null;
    }
  };

  const cancelPendingHover = () => {
    if (showTimerRef.current !== null) {
      window.clearTimeout(showTimerRef.current);
      showTimerRef.current = null;
    }
    pendingHoverRef.current = null;
    pendingHoverPosRef.current = null;
  };

  // 트리를 움직이면 마우스·터치 모두 기존 대상과 열기·닫기 예약을 즉시 버린다.
  const dismissTreeHover = () => {
    cancelPendingHover();
    clearHideTimer();
    tooltipHoverRef.current = false;
    setHoveredPrerequisite(null);
    if (hoveredQuestRef.current) {
      hoveredQuestRef.current = null;
      setHoveredQuest(null);
    }
    if (hoveredCoinSocketRef.current) {
      hoveredCoinSocketRef.current = null;
      setHoveredCoinSocket(null);
    }
    if (hoveredRef.current) {
      hoveredRef.current = null;
      setHovered(null);
    }
    if (mobilePinnedRef.current) {
      mobilePinnedRef.current = false;
      setMobilePinned(false);
    }
    closeSkillHoverImmediate();
  };

  // 커서가 노드 위에서 HOVER_DWELL_MS 동안 멈춰야 툴팁을 띄운다 (훑고 지나가거나 스크롤 이동 중 팝업 차단)
  const schedulePendingHover = (hit: HoverTarget, clientX: number, clientY: number) => {
    cancelPendingHover();
    pendingHoverRef.current = hit;
    pendingHoverPosRef.current = { x: clientX, y: clientY };
    showTimerRef.current = window.setTimeout(() => {
      showTimerRef.current = null;
      const next = pendingHoverRef.current;
      pendingHoverRef.current = null;
      pendingHoverPosRef.current = null;
      if (!next || !visibleRef.current || dragRef.current.active || hasOpenPopupsRef.current || mobilePinnedRef.current) return;
      clearHideTimer();
      setHovered(next);
    }, HOVER_DWELL_MS);
  };

  useEffect(() => {
    if (visible) return;
    dismissTreeHover();
    setAttrPicker(null);
    setChoicePicker(null);
    setQuestPicker(null);
    setCoinPicker(null);
  }, [visible]);

  // 언마운트 시 rAF·정지 보정·툴팁 지연 타이머 정리
  useEffect(() => {
    return () => {
      clearHideTimer();
      cancelPendingHover();
      if (rafIdRef.current !== null) {
        window.cancelAnimationFrame(rafIdRef.current);
        rafIdRef.current = null;
      }
      if (settleTimerRef.current !== null) {
        window.clearTimeout(settleTimerRef.current);
        settleTimerRef.current = null;
      }
    };
  }, []);

  const scheduleHideTooltip = () => {
    if (mobilePinnedRef.current) return;
    clearHideTimer();
    hideTimerRef.current = window.setTimeout(() => {
      hideTimerRef.current = null;
      if (!tooltipHoverRef.current && !hasOpenPopupsRef.current && !mobilePinnedRef.current) {
        setHovered(null);
      }
    }, 150);
  };

  // 노드와 조작 가능한 툴팁 사이의 짧은 간격을 건널 때만 닫기를 잠시 미룬다.
  const ensureHideScheduled = () => {
    if (hideTimerRef.current === null) scheduleHideTooltip();
  };

  // PoE2 매커니즘 팝업이 닫혔을 때 커서가 툴팁 밖에 있으면 고정돼 있던 부모 툴팁을 자연스럽게 닫음
  useEffect(() => {
    if (!hasOpenPopups && hoveredRef.current && !tooltipHoverRef.current && !mobilePinnedRef.current) {
      scheduleHideTooltip();
    }
  }, [hasOpenPopups]);

  const classList = layout?.characterClasses?.classes ?? [];
  const secondaryAscList = layout?.characterClasses?.secondaryAscendancies ?? [];
  const currentClassObj = classList.find((c) => c.name === selectedClass) ?? classList[0];
  const currentAscOptions = currentClassObj?.ascendancies ?? [];

  // 데스크톱 클릭 및 모바일 노드 인스펙트 카드의 [할당/해제] 공통 실행기
  const executeNodeAction = (node: TreeLayoutNode, fromTouchSheet = false) => {
    if (!canEdit || busy || lockedNodeIds.has(node.id)) return;
    if (node.type === "ClassStart" || node.type === "OnlyImage") {
      setAttrPicker(null);
      setChoicePicker(null);
      return;
    }
    const change = activeAsc.changeFor(node);
    if (change && onChangeCharacter) {
      setAttrPicker(null);
      setChoicePicker(null);
      if (fromTouchSheet) {
        setMobilePinned(false);
        setHovered(null);
      }
      onChangeCharacter(change.patch, change.allocate);
      return;
    }
    if (node.isAscendancyStart || node.type === "AscendClassStart") return;
    if (isVariantPlaceholder(node)) {
      showModeNotice(
        t(
          "전쟁의 교훈에서 군벌을 선택하면 해당 군벌 패시브로 전환됩니다.",
          "Select a Warband in Lessons in War to unlock these passives.",
        ),
      );
      return;
    }

    const isAllocated = allocSet.has(node.id);
    const isDormantNode = layout?.game === "poe2" && dormantNodeIds.has(node.id);
    // 비활성 무기 세트에 보존(dormant)된 노드는 속성 팝오버를 열지 않고 즉시 보존 할당을 제거한다.
    if (isDormantNode && !isAllocated) {
      setAttrPicker(null);
      setChoicePicker(null);
      onToggleNode(node, true);
      return;
    }

    if (!isAllocated) {
      const ascCap = checkAscendancyCap(node);
      if (ascCap?.unreachable) {
        setAttrPicker(null);
        setChoicePicker(null);
        showModeNotice(
          t(
            "현재 전직 트리에서 이 노드로 연결할 수 있는 경로가 없습니다.",
            "No reachable path to this ascendancy node from your allocated passives.",
          ),
        );
        return;
      }
      if (ascCap?.exceeded) {
        setAttrPicker(null);
        setChoicePicker(null);
        showModeNotice(
          ascCap.used >= ascCap.avail
            ? t(
                `전직 포인트 상한(${ascCap.used}/${ascCap.avail})에 도달했습니다. 기존 전직 노드를 해제한 뒤 할당하세요.`,
                `Ascendancy point limit reached (${ascCap.used}/${ascCap.avail}). Refund an ascendancy passive first.`,
              )
            : t(
                `전직 포인트가 부족합니다 (${ascCap.used}/${ascCap.avail}, 경로에 ${ascCap.cost}pt 필요).`,
                `Not enough Ascendancy points (${ascCap.used}/${ascCap.avail}, path requires ${ascCap.cost}pt).`,
              ),
        );
        return;
      }
      if (layout?.game === "poe2" && allocMode > 0 && isWeaponSetForbidden(node)) {
        setAttrPicker(null);
        setChoicePicker(null);
        showModeNotice(
          t(
            "키스톤·주얼 소켓·전직 노드는 무기 세트 포인트를 사용할 수 없습니다. [공용 일반] 모드에서 할당하세요.",
            "Keystones, jewel sockets, and ascendancy passives cannot use weapon set points. Switch to Main mode.",
          ),
        );
        return;
      }
    }

    // 데스크톱에서 PoE2 스탯 선택 노드 클릭 시 인라인 3택 팝오버 표시 (보존·전직 상한 검사 통과 후에만 열기)
    if (!fromTouchSheet && layout?.game === "poe2" && node.isAttribute) {
      const wrap = wrapRef.current;
      const wrapW = wrap?.clientWidth ?? 640;
      const wrapH = wrap?.clientHeight ?? 480;
      const popW = 218;
      const popH = isAllocated ? 185 : 145;
      const cam = camRef.current;
      const nodeSx = wrapW / 2 + (node.x - cam.x) * cam.zoom;
      const nodeSy = wrapH / 2 + (node.y - cam.y) * cam.zoom;
      const left = Math.round(
        Math.max(10, Math.min(nodeSx + 18, wrapW - popW - 10)),
      );
      const top = Math.round(
        Math.max(10, Math.min(nodeSy - popH / 2, wrapH - popH - 10)),
      );
      setChoicePicker(null);
      setQuestPicker(null);
      setCoinPicker(null);
      setAttrPicker({ node, left, top });
      return;
    }

    setAttrPicker(null);

    // PoE2 선택형 전직 노드(isMultipleChoiceVariant) 및 PoE1 숙련(Mastery) 클릭 시 2단 선택·프리뷰 패널 표시
    const hasVariantChoices = Boolean(node.variantOptions?.length);
    const hasMasteryChoices =
      layout?.game === "poe1" && node.type === "Mastery" && Boolean(node.masteryEffects?.length);
    if (!fromTouchSheet && (hasVariantChoices || hasMasteryChoices)) {
      closeSkillHoverImmediate();
      dismissTreeHover();
      setQuestPicker(null);
      setCoinPicker(null);
      setChoicePicker({ node });
      return;
    }

    setChoicePicker(null);
    if (layout?.game === "poe2") {
      const nodeWs = getNodeWeaponSet(node.id);
      const isDormantNode = dormantNodeIds.has(node.id);
      if (isAllocated || isDormantNode) {
        if (isDormantNode || allocMode === 0 || nodeWs === allocMode) {
          onToggleNode(node, true);
        } else if (nodeWs === 0) {
          if (isWeaponSetForbidden(node)) {
            showModeNotice(
              t(
                "키스톤·주얼 소켓·전직 노드는 무기 세트로 전환할 수 없습니다.",
                "Keystones, jewel sockets, and ascendancy passives cannot be assigned to a weapon set.",
              ),
            );
            return;
          }
          onToggleNode(node, false, { weaponSet: allocMode });
        } else {
          showModeNotice(
            nodeWs === 1
              ? t(
                  "무기 세트 I(빨강) 전용 노드입니다. 해제하려면 [무기 I] 또는 [공용 일반] 모드로 전환하세요.",
                  "Weapon Set I (red) passive. Switch to Set I or Main mode to refund it.",
                )
              : nodeWs === 2
                ? t(
                    "무기 세트 II(초록) 전용 노드입니다. 해제하려면 [무기 II] 또는 [공용 일반] 모드로 전환하세요.",
                    "Weapon Set II (green) passive. Switch to Set II or Main mode to refund it.",
                  )
                : t(
                    "무기 세트 III(파랑) 전용 노드입니다. 해제하려면 [무기 III] 또는 [공용 일반] 모드로 전환하세요.",
                    "Weapon Set III (blue) passive. Switch to Set III or Main mode to refund it.",
                  ),
          );
        }
      } else {
        if (isFreeWeaponMastery(node) && allocMode === 0) {
          showModeNotice(
            t(
              "무기 숙련은 상단 [무기 I / II / III] 모드에서 무기 세트별로 1개씩 무료 할당할 수 있습니다.",
              "Weapon Masteries are free per weapon set. Switch to Set I / II / III mode to assign one.",
            ),
          );
          return;
        }
        // 다재다능한 대가 없이 보낸 무기 숙련 배정은 엔진이 invalid_argument로 거절하므로 미리 안내한다.
        if (isWeaponMasteryLocked(node, allocSet)) {
          showModeNotice(
            t(
              "무기 숙련은 다재다능한 대가를 먼저 할당해야 무기 세트에 배정할 수 있습니다.",
              "Allocate Manifold Master first to assign a Weapon Mastery to a weapon set.",
            ),
          );
          return;
        }
        if (allocMode > 0 && isWeaponSetForbidden(node)) {
          showModeNotice(
            t(
              "키스톤·주얼 소켓·전직 노드는 무기 세트 포인트를 사용할 수 없습니다. [공용 일반] 모드에서 할당하세요.",
              "Keystones, jewel sockets, and ascendancy passives cannot use weapon set points. Switch to Main mode.",
            ),
          );
          return;
        }
        onToggleNode(node, false, { weaponSet: allocMode });
      }
    } else {
      onToggleNode(node, isAllocated);
    }
  };

  // 2손가락 핀치 줌 초기화 헬퍼 (중점의 월드 좌표를 손가락 아래에 고정)
  const beginPinchGesture = () => {
    const wrap = wrapRef.current;
    if (!wrap || touchPointersRef.current.size < 2) return;
    const pts = Array.from(touchPointersRef.current.values());
    const p1 = pts[0];
    const p2 = pts[1];
    const rect = wrap.getBoundingClientRect();
    const midX = (p1.x + p2.x) / 2 - rect.left;
    const midY = (p1.y + p2.y) / 2 - rect.top;
    const dist = Math.max(12, Math.hypot(p2.x - p1.x, p2.y - p1.y));
    const cam = camRef.current;
    pinchRef.current = {
      dist,
      worldMidX: cam.x + (midX - rect.width / 2) / cam.zoom,
      worldMidY: cam.y + (midY - rect.height / 2) / cam.zoom,
      startZoom: cam.zoom,
    };
    wasPinchRef.current = true;
    dragRef.current.moved = true;
    dismissTreeHover();
    if (attrPicker) setAttrPicker(null);
    if (choicePicker) setChoicePicker(null);
    if (questPicker) setQuestPicker(null);
    if (coinPicker) setCoinPicker(null);
  };

  const handlePointerDown: React.PointerEventHandler<HTMLCanvasElement> = (e) => {
    const isDesktopPointer =
      e.pointerType === "mouse" || (e.pointerType === "pen" && supportsFineMouseHover());
    if (isDesktopPointer) {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      cancelPendingHover();
      dragRef.current = { active: true, moved: false, lx: e.clientX, ly: e.clientY };
      return;
    }
    // 터치: 포인터 캡처로 부드러운 팬 · 2손가락 핀치 줌 지원
    cancelPendingHover();
    setHoveredPrerequisite(null);
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // 합성 이벤트 무시
    }
    touchPointersRef.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (touchPointersRef.current.size === 1) {
      wasPinchRef.current = false;
      pinchRef.current = null;
      dragRef.current = { active: true, moved: false, lx: e.clientX, ly: e.clientY };
    } else if (touchPointersRef.current.size === 2) {
      beginPinchGesture();
    }
  };

  const handlePointerMove: React.PointerEventHandler<HTMLCanvasElement> = (e) => {
    const isDesktopPointer =
      e.pointerType === "mouse" || (e.pointerType === "pen" && supportsFineMouseHover());
    if (isDesktopPointer) {
      if (dragRef.current.active) {
        const dx = e.clientX - dragRef.current.lx;
        const dy = e.clientY - dragRef.current.ly;
        if (!dragRef.current.moved) {
          // 누른 지점에서 이동량을 누적해 느린 드래그가 노드 클릭으로 처리되지 않게 한다.
          if (Math.hypot(dx, dy) <= 3) return;
          dismissTreeHover();
          dragRef.current.moved = true;
          if (attrPicker) setAttrPicker(null);
          if (choicePicker) setChoicePicker(null);
          if (questPicker) setQuestPicker(null);
          if (coinPicker) setCoinPicker(null);
        }
        camRef.current.x -= dx / camRef.current.zoom;
        camRef.current.y -= dy / camRef.current.zoom;
        dragRef.current.lx = e.clientX;
        dragRef.current.ly = e.clientY;
        scheduleCanvasDraw(true);
        return;
      }
      // 터치 후 다시 PC 마우스를 움직이면 하단 고정 인스펙트 모드를 풀고 기존 플로팅 호버로 복귀
      if (mobilePinnedRef.current && supportsFineMouseHover()) {
        dismissTreeHover();
      } else if (mobilePinnedRef.current) {
        return;
      }
      if (hasOpenPopupsRef.current) return;
      // 휠 확대·축소나 드래그를 마친 직후에는 잠시 호버를 쉰다
      if (performance.now() < suppressHoverUntilRef.current) return;
      const localPos =
        e.target === canvasRef.current
          ? { sx: e.nativeEvent.offsetX, sy: e.nativeEvent.offsetY }
          : undefined;
      // PoE2 중앙 링 퀘스트 보상 메달 우선 판정
      const questHit = findQuestMedallionAt(e.clientX, e.clientY, false, localPos);
      if (questHit) {
        cancelPendingHover();
        clearHideTimer();
        setHoveredPrerequisite(null);
        if (hoveredRef.current) {
          hoveredRef.current = null;
          setHovered(null);
        }
        if (hoveredCoinSocketRef.current) {
          hoveredCoinSocketRef.current = null;
          setHoveredCoinSocket(null);
        }
        if (hoveredQuestRef.current?.placement.medallion.id !== questHit.placement.medallion.id) {
          setHoveredQuest(questHit);
        }
        return;
      }
      if (hoveredQuestRef.current) {
        hoveredQuestRef.current = null;
        setHoveredQuest(null);
      }
      // PoE2 어쌔신 동전 소켓은 노드(특히 바로 위의 프로스페로의 칼날)보다 먼저 호버 판정한다.
      const coinHit = findCoinSocketAt(e.clientX, e.clientY, false, localPos);
      if (coinHit) {
        cancelPendingHover();
        clearHideTimer();
        setHoveredPrerequisite(null);
        if (hoveredRef.current) {
          hoveredRef.current = null;
          setHovered(null);
        }
        if (hoveredCoinSocketRef.current?.placement.key !== coinHit.placement.key) {
          setHoveredCoinSocket(coinHit);
        }
        return;
      }
      if (hoveredCoinSocketRef.current) {
        hoveredCoinSocketRef.current = null;
        setHoveredCoinSocket(null);
      }
      const hit = findNearestNode(e.clientX, e.clientY, false, localPos);
      const current = hoveredRef.current;
      if (!hit) {
        setHoveredPrerequisite(null);
        cancelPendingHover();
        if (current && !tooltipHoverRef.current) {
          const box = tooltipRef.current?.getBoundingClientRect();
          if (box && e.clientX >= box.left - 10 && e.clientX <= box.right + 10 &&
            e.clientY >= box.top - 10 && e.clientY <= box.bottom + 10) {
            ensureHideScheduled();
          } else {
            dismissTreeHover();
          }
        }
        return;
      }
      if (current && !isSameHoverTarget(current, hit)) dismissTreeHover();
      setHoveredPrerequisite(unlockDependentsByReq.has(hit.node.id) ? hit.node.id : null);
      if (current && isSameHoverTarget(current, hit)) {
        // 같은 노드 위에서 움직이는 중: 새 객체로 다시 그리지 않는다
        cancelPendingHover();
        clearHideTimer();
        return;
      }
      const pending = pendingHoverRef.current;
      if (pending && isSameHoverTarget(pending, hit)) {
        // 같은 노드 안에서도 커서가 계속 이동 중이면 정지 시점부터 다시 잰다
        const prevPos = pendingHoverPosRef.current;
        if (
          prevPos &&
          Math.hypot(e.clientX - prevPos.x, e.clientY - prevPos.y) > HOVER_SETTLE_MOVE_PX
        ) {
          schedulePendingHover(hit, e.clientX, e.clientY);
        }
        return;
      }
      schedulePendingHover(hit, e.clientX, e.clientY);
      return;
    }

    // 터치/펜 이동 처리
    if (!touchPointersRef.current.has(e.pointerId)) return;
    touchPointersRef.current.set(e.pointerId, { x: e.clientX, y: e.clientY });

    if (touchPointersRef.current.size >= 2 && pinchRef.current) {
      const wrap = wrapRef.current;
      if (!wrap) return;
      const pts = Array.from(touchPointersRef.current.values());
      const p1 = pts[0];
      const p2 = pts[1];
      const rect = wrap.getBoundingClientRect();
      const midX = (p1.x + p2.x) / 2 - rect.left;
      const midY = (p1.y + p2.y) / 2 - rect.top;
      const dist = Math.max(12, Math.hypot(p2.x - p1.x, p2.y - p1.y));
      const nextZoom = Math.min(
        0.45,
        Math.max(0.018, pinchRef.current.startZoom * (dist / pinchRef.current.dist)),
      );
      camRef.current.zoom = nextZoom;
      camRef.current.x = pinchRef.current.worldMidX - (midX - rect.width / 2) / nextZoom;
      camRef.current.y = pinchRef.current.worldMidY - (midY - rect.height / 2) / nextZoom;
      scheduleCanvasDraw(true);
      return;
    }

    if (dragRef.current.active && touchPointersRef.current.size === 1) {
      const dx = e.clientX - dragRef.current.lx;
      const dy = e.clientY - dragRef.current.ly;
      if (!dragRef.current.moved && Math.hypot(dx, dy) > 6) {
        dragRef.current.moved = true;
        dismissTreeHover();
        if (attrPicker) setAttrPicker(null);
        if (choicePicker) setChoicePicker(null);
        if (questPicker) setQuestPicker(null);
        if (coinPicker) setCoinPicker(null);
      }
      if (dragRef.current.moved) {
        camRef.current.x -= dx / camRef.current.zoom;
        camRef.current.y -= dy / camRef.current.zoom;
        dragRef.current.lx = e.clientX;
        dragRef.current.ly = e.clientY;
        scheduleCanvasDraw(true);
      }
    }
  };

  // 드래그와 핀치 종료 후의 실제 탭만 처리한다. 공략에 삽입할 때는 편집·전직 변경을 거치지 않는다.
  const inspectOrPick = (hit: HoverTarget) => {
    clearHideTimer();
    setAttrPicker(null);
    setChoicePicker(null);
    if (pickNodeMode) {
      dismissTreeHover();
      onPickNode?.(allocSet.has(hit.node.id) ? resolveEffectiveNode(hit.node) : hit.node);
      return;
    }
    setMobilePinned(true);
    setHovered(hit);
  };

  const handlePointerUp: React.PointerEventHandler<HTMLCanvasElement> = (e) => {
    const isDesktopPointer =
      e.pointerType === "mouse" || (e.pointerType === "pen" && supportsFineMouseHover());
    if (isDesktopPointer) {
      if (!dragRef.current.active) return;
      const wasMoved = dragRef.current.moved;
      dragRef.current.active = false;
      if (wasMoved) {
        // 드래그를 마친 직후 커서 아래 노드의 툴팁이 바로 뜨지 않게 잠시 쉰다
        suppressHoverUntilRef.current = performance.now() + DRAG_HOVER_COOLDOWN_MS;
      }
      if (!wasMoved) {
        const useTouchSheet = shouldUseTouchInspectSheet(e.pointerType);
        const questHit = findQuestMedallionAt(e.clientX, e.clientY, useTouchSheet);
        if (questHit) {
          setAttrPicker(null);
          setChoicePicker(null);
          if (mobilePinnedRef.current) {
            setMobilePinned(false);
            setHovered(null);
          }
          const med = questHit.placement.medallion;
          const qState = resolveQuestMedallionState(med, effectiveConfigValues);
          if (!canEdit || !onUpdateConfig) {
            openQuestPickerAt(questHit.placement);
            return;
          }
          if (!qState.engineBacked) {
            showModeNotice(
              t(
                "이 보상은 현재 엔진 워커에서 아직 활성화되지 않았습니다.",
                "This quest reward is not active in the current engine worker yet.",
              ),
            );
            openQuestPickerAt(questHit.placement);
            return;
          }
          if (med.kind === "check" && !useTouchSheet) {
            commitQuestValue(med, !qState.active);
            return;
          }
          openQuestPickerAt(questHit.placement);
          return;
        }
        setQuestPicker(null);
        const coinHit = findCoinSocketAt(e.clientX, e.clientY, useTouchSheet);
        if (coinHit) {
          if (mobilePinnedRef.current) {
            setMobilePinned(false);
            setHovered(null);
          }
          openCoinPickerAt(coinHit.placement);
          return;
        }
        setCoinPicker(null);
        const hit = findNearestNode(e.clientX, e.clientY, useTouchSheet);
        if (!hit || hit.node.type === "ClassStart" || hit.node.type === "OnlyImage") {
          setAttrPicker(null);
          setChoicePicker(null);
          if (mobilePinnedRef.current) {
            setMobilePinned(false);
            setHovered(null);
          }
          return;
        }
        // 호버 불가 모바일 에뮬레이션 뷰포트에서만 탭 인스펙트 카드 사용; PC 마우스는 즉시 할당/해제 실행
        if (useTouchSheet || pickNodeMode) {
          inspectOrPick(hit);
          return;
        }
        setMobilePinned(false);
        executeNodeAction(hit.node, false);
      }
      return;
    }

    // 터치/펜 종료 처리
    try {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      // 무시
    }
    touchPointersRef.current.delete(e.pointerId);

    if (touchPointersRef.current.size === 1) {
      // 2손가락 핀치에서 1손가락만 남으면 남은 손가락 기준으로 이어서 팬 (실수 탭 방지)
      pinchRef.current = null;
      const remaining = Array.from(touchPointersRef.current.values())[0];
      dragRef.current = { active: true, moved: true, lx: remaining.x, ly: remaining.y };
      return;
    }

    if (touchPointersRef.current.size === 0) {
      const wasMoved = dragRef.current.moved || wasPinchRef.current;
      dragRef.current.active = false;
      pinchRef.current = null;
      wasPinchRef.current = false;

      if (!wasMoved) {
        const questHit = findQuestMedallionAt(e.clientX, e.clientY, true);
        if (questHit) {
          setMobilePinned(false);
          setHovered(null);
          openQuestPickerAt(questHit.placement);
          return;
        }
        setQuestPicker(null);
        const coinHit = findCoinSocketAt(e.clientX, e.clientY, true);
        if (coinHit) {
          setMobilePinned(false);
          setHovered(null);
          openCoinPickerAt(coinHit.placement);
          return;
        }
        setCoinPicker(null);
        const hit = findNearestNode(e.clientX, e.clientY, true);
        if (!hit || hit.node.type === "ClassStart" || hit.node.type === "OnlyImage") {
          setAttrPicker(null);
          setChoicePicker(null);
          setMobilePinned(false);
          setHovered(null);
          return;
        }
        inspectOrPick(hit);
      }
    }
  };

  const handlePointerCancel: React.PointerEventHandler<HTMLCanvasElement> = (e) => {
    dismissTreeHover();
    touchPointersRef.current.delete(e.pointerId);
    if (touchPointersRef.current.size < 2) {
      pinchRef.current = null;
    }
    if (touchPointersRef.current.size === 0) {
      dragRef.current.active = false;
      wasPinchRef.current = false;
    }
  };

  const hasAttrPicker = Boolean(attrPicker || choicePicker);
  const inspectionStatus = (nodeId: number) => {
    if (pickNodeMode) return t("공략에 이 노드 삽입", "Insert this passive in the guide");
    if (addedSet.has(nodeId)) return t("이 단계에서 추가", "Added this stage");
    if (refundedSet.has(nodeId)) return t("이 단계에서 회수", "Refunded this stage");
    if (grantedNodeSources.has(nodeId) && !allocSet.has(nodeId)) return t("장비로 부여됨", "Granted by gear");
    return allocSet.has(nodeId) ? t("할당됨", "Allocated") : t("미할당", "Unallocated");
  };
  const deltaNotice = canEdit && deltaBusyNotice
    ? t(
        "서버 혼잡으로 수치 미리보기 잠시 대기 (클릭하면 계산 슬롯이 나는 대로 적용)",
        "Server busy: stat preview paused (a click still applies once a calculation slot frees up)",
      )
    : null;
  const hoverNodeForHint = hovered?.node;
  const switchPatch = hoverNodeForHint &&
    activeAsc.changeFor(nodeMap.get(hoverNodeForHint.id) ?? hoverNodeForHint)?.patch;
  const switchName = switchPatch?.bloodline ?? switchPatch?.ascendancy;
  const switchLabel = switchPatch?.bloodline
    ? t("혈통 변경", "Switch Bloodline")
    : t("전직 변경", "Switch Ascendancy");
  const canPreviewHoveredNode = Boolean(
    hoverNodeForHint &&
      hoverNodeForHint.type !== "ClassStart" &&
      !hoverNodeForHint.isAscendancyStart &&
      hoverNodeForHint.type !== "AscendClassStart" &&
      hoverNodeForHint.type !== "OnlyImage" &&
      !isVariantPlaceholder(nodeMap.get(hoverNodeForHint.id) ?? hoverNodeForHint) &&
      !activeAsc.isOther(hoverNodeForHint.ascendancy),
  );
  const deltaHint = !canEdit || !canPreviewHoveredNode
    ? null
    : !hoverDeltaEnabled
      ? t(
          "수치 변화 계산: 하단 [호버 수치 계산] 켜기",
          "Stat impact preview: enable [Hover calc] below",
        )
      : treeSyncPending
        ? t(
            "트리 변경 동기화 후 수치 미리보기 표시",
            "Stat preview resumes after tree sync",
          )
        : null;
  // 실제 툴팁 크기를 페인트 전에 측정하여 노드 옆(오른쪽 우선 -> 왼쪽 반전 -> 상하)에 겹침 없이 정렬
  useLayoutEffect(() => {
    if (!hovered || mobilePinned || hasAttrPicker) {
      setTooltipPos((prev) => (prev.visible ? { ...prev, visible: false } : prev));
      return;
    }
    const el = tooltipRef.current;
    const wrap = wrapRef.current;
    if (!el || !wrap) return;

    const wrapW = wrap.clientWidth;
    const wrapH = wrap.clientHeight;
    const ttW = el.offsetWidth;
    const ttH = el.offsetHeight;
    const cam = camRef.current;
    const nodeSx = wrapW / 2 + (hovered.node.x - cam.x) * cam.zoom;
    const nodeSy = wrapH / 2 + (hovered.node.y - cam.y) * cam.zoom;
    const { baseR, frameMult } = getNodeRadiusMetrics(hovered.node, layout?.game);
    const visualR = Math.max(2.6, baseR * cam.zoom) * frameMult;
    const gap = Math.max(12, Math.round(visualR + 8));
    const margin = 10;

    let left: number;
    let top: number;

    if (nodeSx + gap + ttW + margin <= wrapW) {
      left = nodeSx + gap;
      top = nodeSy - ttH / 2;
    } else if (nodeSx - gap - ttW >= margin) {
      left = nodeSx - gap - ttW;
      top = nodeSy - ttH / 2;
    } else {
      left = nodeSx - ttW / 2;
      top = nodeSy - gap - ttH >= margin ? nodeSy - gap - ttH : nodeSy + gap;
    }

    const clampedLeft = Math.round(
      Math.max(margin, Math.min(left, Math.max(margin, wrapW - ttW - margin))),
    );
    const clampedTop = Math.round(
      Math.max(margin, Math.min(top, Math.max(margin, wrapH - ttH - margin))),
    );

    setTooltipPos((prev) =>
      prev.visible && prev.left === clampedLeft && prev.top === clampedTop
        ? prev
        : { left: clampedLeft, top: clampedTop, visible: true },
    );
  }, [
    hovered,
    mobilePinned,
    hasAttrPicker,
    hoveredDelta,
    deltaLoading,
    allocSet,
    addedSet,
    refundedSet,
    activeAsc,
  ]);

  // 장착된 동전 소켓 호버 툴팁 위치를 실제 DOM 크기 기준으로 뷰포트 안쪽에 정렬한다.
  useLayoutEffect(() => {
    if (!hoveredCoinSocket || coinPicker || questPicker || mobilePinned || hasAttrPicker) {
      setCoinTooltipPos((prev) => (prev.visible ? { ...prev, visible: false } : prev));
      return;
    }
    const el = coinTooltipRef.current;
    const wrap = wrapRef.current;
    if (!el || !wrap) return;
    const wrapW = wrap.clientWidth;
    const wrapH = wrap.clientHeight;
    const ttW = el.offsetWidth;
    const ttH = el.offsetHeight;
    const cam = camRef.current;
    const sx = wrapW / 2 + (hoveredCoinSocket.placement.wx - cam.x) * cam.zoom;
    const sy = wrapH / 2 + (hoveredCoinSocket.placement.wy - cam.y) * cam.zoom;
    const gap = Math.max(18, Math.round(hoveredCoinSocket.placement.radius * cam.zoom + 12));
    const margin = 12;
    const preferLeft = hoveredCoinSocket.placement.slotIndex === 1 && sx - gap - ttW >= margin;
    let left = preferLeft ? sx - gap - ttW : sx + gap;
    if (left + ttW + margin > wrapW && sx - gap - ttW >= margin) {
      left = sx - gap - ttW;
    }
    const clampedLeft = Math.round(Math.max(margin, Math.min(left, Math.max(margin, wrapW - ttW - margin))));
    const clampedTop = Math.round(Math.max(margin, Math.min(sy - ttH / 2, Math.max(margin, wrapH - ttH - margin))));
    setCoinTooltipPos((prev) =>
      prev.visible && prev.left === clampedLeft && prev.top === clampedTop
        ? prev
        : { left: clampedLeft, top: clampedTop, visible: true },
    );
  }, [hoveredCoinSocket, coinPicker, questPicker, mobilePinned, hasAttrPicker, coinSlotByName]);

  const resolveUsedMasteryEffects = (targetNodeId: number): ReadonlySet<number> => {
    const used = new Set<number>();
    if (masterySelections) {
      for (const [nidStr, effId] of Object.entries(masterySelections)) {
        if (Number(nidStr) !== targetNodeId) used.add(effId);
      }
    }
    return used;
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", flex: 1, minHeight: 0, position: "relative" }}>
      <div
        className={`tree-canvas-wrap ${layout?.game === "poe2" && allocMode > 0 ? `ws-brush-${allocMode}` : ""}`}
        ref={wrapRef}
      >
        {/* 좌측 상단 플로팅 HUD: 직업 · 전직 · 레벨 · PoE2 무기 세트 할당 컨트롤 */}
        {canEdit && <div className="tree-hud-top-left" onMouseDown={(e) => e.stopPropagation()}>
          <div className="tree-hud-bar">
            {classList.length > 0 && onChangeCharacter && (
              <div className="tree-char-controls">
                <select
                  className="select-field tree-char-select"
                  aria-label={t("직업 선택", "Select Class")}
                  value={selectedClass ?? ""}
                  disabled={busy}
                  onChange={(e) =>
                    onChangeCharacter({ className: e.target.value, ascendancy: "None" })
                  }
                >
                  {classList.map((c) => (
                    <option key={c.name} value={c.name}>
                      {layout ? translateClass(layout.game, c.name).text : c.name}
                    </option>
                  ))}
                </select>

                <select
                  className="select-field tree-char-select"
                  aria-label={t("전직(어센던시) 선택", "Select Ascendancy")}
                  value={selectedAscendancy || "None"}
                  disabled={busy}
                  onChange={(e) => {
                    const nextAsc = e.target.value;
                    onChangeCharacter({
                      className: selectedClass || currentClassObj?.name,
                      ascendancy: nextAsc,
                    });
                  }}
                >
                  <option value="None">{t("전직 없음", "No Ascendancy")}</option>
                  {currentAscOptions.map((a) => (
                    <option key={a.name} value={a.name}>
                      {layout ? translateClass(layout.game, a.name).text : a.name}
                    </option>
                  ))}
                </select>

                {hasBloodline && secondaryAscList.length > 0 && (
                  <select
                    className="select-field tree-char-select"
                    aria-label={t("블러드라인 선택", "Select Bloodline")}
                    value={secondaryAscendancy || "None"}
                    disabled={busy}
                    onChange={(e) => onChangeCharacter({ bloodline: e.target.value })}
                  >
                    <option value="None">{t("블러드라인 없음", "No Bloodline")}</option>
                    {secondaryAscList.map((s) => (
                      <option key={s.name} value={s.name}>
                        {layout ? translateClass(layout.game, s.name).text : s.name}
                      </option>
                    ))}
                  </select>
                )}

                <label className="tree-level-wrap" title={t("캐릭터 레벨", "Character Level")}>
                  <span>Lv.</span>
                  <input
                    type="number"
                    className="input-field tree-level-input"
                    min={1}
                    max={100}
                    defaultValue={level}
                    key={level}
                    disabled={busy}
                    onBlur={(e) => {
                      const v = Math.min(100, Math.max(1, Number(e.target.value) || level));
                      if (v !== level) onChangeCharacter({ level: v });
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.currentTarget.blur();
                      }
                    }}
                  />
                </label>
              </div>
            )}

            <PresetControls scope="tree" presets={presets} busy={Boolean(busy)}
              onSelect={onSelectPreset} onManage={onOpenPresetManager} />

            {/* PoE2 무기 세트 I / II / (III) 패시브 할당 모드 & 계산 적용 세트 토글 */}
            {layout?.game === "poe2" &&
              (() => {
                const ws1 = treePoints?.weaponSet1Used ?? 0;
                const ws2 = treePoints?.weaponSet2Used ?? 0;
                const ws3 = treePoints?.weaponSet3Used ?? 0;
                const wsMax = treePoints?.weaponSetAvailable ?? 24;
                // 다재다능한 대가가 활성화된 경우에만 무기 세트 III 슬롯을 표시한다.
                const showWs3 = effectiveWeaponSetCount === 3;
                const normalUsed =
                  treePoints?.normalUsed ??
                  Math.max(0, (treePoints?.used ?? 0) - Math.max(ws1, ws2, ws3));
                return (
                  <div className="tree-ws-controls">
                    <div
                      className="tree-ws-seg"
                      role="group"
                      aria-label={t("무기 세트 패시브 할당 모드", "Weapon Set Allocation Mode")}
                    >
                      <button
                        type="button"
                        className={`ws-btn ws-0 ${allocMode === 0 ? "active" : ""}`}
                        onClick={() => setAllocMode(0)}
                        title={t(
                          "공용 일반 패시브 할당·해제 (모든 무기 세트에 공통 적용)",
                          "Allocate / refund main passives shared by all weapon sets",
                        )}
                      >
                        {t("공용", "Main")} ({normalUsed})
                      </button>
                      <button
                        type="button"
                        className={`ws-btn ws-1 ${allocMode === 1 ? "active" : ""} ${ws1 > wsMax ? "is-over" : ""}`}
                        onClick={() => setAllocMode(1)}
                        title={t(
                          "무기 세트 I(빨강) 패시브 할당 및 세트 I 스탯 즉시 적용",
                          "Allocate Weapon Set I (red) passives & activate Set I stats",
                        )}
                      >
                        <span className="ws-dot ws-1" />
                        {t("무기 I", "Set I")} ({ws1}/{wsMax})
                      </button>
                      <button
                        type="button"
                        className={`ws-btn ws-2 ${allocMode === 2 ? "active" : ""} ${ws2 > wsMax ? "is-over" : ""}`}
                        onClick={() => setAllocMode(2)}
                        title={t(
                          "무기 세트 II(초록) 패시브 할당 및 세트 II 스탯 즉시 적용",
                          "Allocate Weapon Set II (green) passives & activate Set II stats",
                        )}
                      >
                        <span className="ws-dot ws-2" />
                        {t("무기 II", "Set II")} ({ws2}/{wsMax})
                      </button>
                      {showWs3 && (
                        <button
                          type="button"
                          className={`ws-btn ws-3 ${allocMode === 3 ? "active" : ""} ${ws3 > wsMax ? "is-over" : ""}`}
                          onClick={() => setAllocMode(3)}
                          title={t(
                            "무기 세트 III(파랑) 패시브 할당 및 세트 III 스탯 즉시 적용",
                            "Allocate Weapon Set III (blue) passives & activate Set III stats",
                          )}
                        >
                          <span className="ws-dot ws-3" />
                          {t("무기 III", "Set III")} ({ws3}/{wsMax})
                        </button>
                      )}
                    </div>

                    {onChangeCharacter && (
                      <div
                        className="tree-ws-seg"
                        role="group"
                        aria-label={t("스탯 계산 기준 무기 세트", "Active Weapon Set for Calculations")}
                        title={t(
                          effectiveWeaponSetCount === 3
                            ? "좌측 DPS/생존 계산에 적용할 활성 무기 세트 미리보기 (I / II / III)"
                            : "좌측 DPS/생존 계산에 적용할 활성 무기 세트 미리보기 (I / II)",
                          effectiveWeaponSetCount === 3
                            ? "Preview active weapon set in DPS & defence stats (I / II / III)"
                            : "Preview active weapon set in DPS & defence stats (I / II)",
                        )}
                      >
                        <button
                          type="button"
                          disabled={busy}
                          className={`ws-btn ws-calc ${activeWeaponSet === 1 ? "active" : ""}`}
                          onClick={() =>
                            activeWeaponSet !== 1 && onChangeCharacter({ activeWeaponSet: 1 })
                          }
                        >
                          {t("적용 I", "I")}
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          className={`ws-btn ws-calc ${activeWeaponSet === 2 ? "active" : ""}`}
                          onClick={() =>
                            activeWeaponSet !== 2 && onChangeCharacter({ activeWeaponSet: 2 })
                          }
                        >
                          {t("적용 II", "II")}
                        </button>
                        {effectiveWeaponSetCount === 3 && (
                          <button
                            type="button"
                            disabled={busy}
                            className={`ws-btn ws-calc ${activeWeaponSet === 3 ? "active" : ""}`}
                            onClick={() =>
                              activeWeaponSet !== 3 && onChangeCharacter({ activeWeaponSet: 3 })
                            }
                          >
                            {t("적용 III", "III")}
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                );
              })()}
          </div>

          {layout?.game === "poe2" && allocMode > 0 && (
            <div className={`tree-ws-banner-inline ws-${allocMode}`}>
              <span className={`ws-dot ws-${allocMode}`} />
              <span>
                {allocMode === 1
                  ? t(
                      "무기 세트 I 할당 중 · 미할당 클릭: 무기 I 배분 / 공용 분기 클릭: 전환",
                      "Weapon Set I Mode · Click to spend Set I or convert Main branch",
                    )
                  : allocMode === 2
                    ? t(
                        "무기 세트 II 할당 중 · 미할당 클릭: 무기 II 배분 / 공용 분기 클릭: 전환",
                        "Weapon Set II Mode · Click to spend Set II or convert Main branch",
                      )
                    : t(
                        "무기 세트 III 할당 중 · 미할당 클릭: 무기 III 배분 / 공용 분기 클릭: 전환",
                        "Weapon Set III Mode · Click to spend Set III or convert Main branch",
                      )}
              </span>
              <button
                type="button"
                className="tree-ws-banner-exit"
                onClick={() => setAllocMode(0)}
              >
                {t("공용 복귀", "Main")}
              </button>
            </div>
          )}
          {layout?.game === "poe2" && dormantWeaponSetEntries.length > 0 && (
            <div className="tree-ws-banner-inline ws-3">
              <span className="ws-dot ws-3" />
              <span>
                {t(
                  `무기 세트 III 잠김 · 보존된 패시브 ${dormantWeaponSetEntries.length}개 (다재다능한 대가 재할당 시 복원 · 클릭해 개별 해제 가능)`,
                  `Weapon Set III locked · ${dormantWeaponSetEntries.length} preserved passive(s) (re-allocate Manifold Master to restore or click to remove)`,
                )}
              </span>
            </div>
          )}
        </div>}

        {/* 하단 중앙 플로팅 독: 검색 · 카메라 맞춤 · 줌 컨트롤 */}
        <div className="tree-hud-bottom" onMouseDown={(e) => e.stopPropagation()}>
          <div className="tree-dock-search">
            <Search size={13} color="var(--text-muted)" />
            <input
              className="tree-dock-input"
              placeholder={t("패시브 / 스탯 검색...", "Search passives / stats...")}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            {search && (
              <>
                <span className="tree-dock-match">{matchedSet.size}</span>
                <button
                  type="button"
                  className="tree-dock-clear"
                  onClick={() => setSearch("")}
                  title={t("검색 지우기", "Clear search")}
                >
                  <X size={12} />
                </button>
              </>
            )}
          </div>

          <span className="tree-dock-sep" />

          <div className="tree-dock-btns">
            <button
              type="button"
              className="hud-chip"
              title={t("할당된 패시브 영역에 카메라 맞춤", "Fit camera to allocated passives")}
              onClick={() =>
                layout &&
                fitNodes(
                  layout.nodes
                    .filter((n) => allocSet.has(n.id))
                    .map((n) => centerAscProjection?.byId.get(n.id) ?? n),
                )
              }
            >
              <Target size={12} /> {t("할당 맞춤", "Allocated")}
            </button>
            {layout?.game === "poe2" && onExportBuildPlanner && (
              <button
                type="button"
                className="hud-chip"
                disabled={exportingBuildFile}
                title={t(
                  "PoE 2 인게임 Build Planner(.build) 파일 다운로드 — 게임 패시브 화면에 바로 강조 표시",
                  "Download PoE 2 in-game Build Planner (.build) file to highlight nodes directly in game",
                )}
                onClick={onExportBuildPlanner}
              >
                <FolderDown size={12} />{" "}
                {exportingBuildFile
                  ? t("내보내는 중…", "Exporting…")
                  : t("인게임 .build", "In-Game .build")}
              </button>
            )}
            {selectedAscendancy && selectedAscendancy !== "None" && (
              <button
                type="button"
                className="hud-chip"
                title={t("선택된 전직 영역으로 이동", "Focus selected ascendancy")}
                onClick={() => {
                  if (!layout) return;
                  if (centerAscProjection && centerAscProjection.nodes.length > 0) {
                    fitNodes(centerAscProjection.nodes);
                    return;
                  }
                  const ascNodes = layout.nodes.filter((n) => activeAsc.isPrimary(n.ascendancy));
                  if (ascNodes.length > 0) {
                    fitNodes(ascNodes);
                    return;
                  }
                  const bg = layout.ascendancies?.find((a) => a.name === selectedAscendancy);
                  if (bg) {
                    const wrap = wrapRef.current;
                    const rect = wrap?.getBoundingClientRect();
                    const zoom = rect
                      ? Math.min(
                          (rect.width * 0.65) / bg.width,
                          (rect.height * 0.65) / bg.height,
                          0.28,
                        )
                      : 0.14;
                    camRef.current = { x: bg.x, y: bg.y, zoom: Math.max(0.03, zoom) };
                    dismissTreeHover();
                    scheduleCanvasDraw(false);
                  }
                }}
              >
                <Compass size={12} /> {t("전직", "Asc.")}
              </button>
            )}
            <button
              type="button"
              className="hud-chip"
              title={t("전체 패시브 트리 보기", "Fit entire passive tree")}
              onClick={() => { browsingTreeRef.current = true; if (layout) fitNodes(layout.nodes); }}
            >
              <Maximize2 size={12} /> {t("전체", "All")}
            </button>
            {canEdit && <button
              type="button"
              className={`hud-chip ${hoverDeltaEnabled ? "active" : ""}`}
              aria-pressed={hoverDeltaEnabled}
              aria-label={t("호버 수치 계산", "Hover stat calculation")}
              title={
                hoverDeltaEnabled
                  ? t(
                      "호버 수치 계산 켜짐: 노드에 멈추면 할당·해제 변화량을 계산합니다 (클릭하면 끔)",
                      "Hover stat preview on: resting on a node calculates its stat change (click to turn off)",
                    )
                  : t(
                      "호버 수치 계산 꺼짐: 툴팁에 노드 설명만 보여 주고 서버 계산을 하지 않습니다 (클릭하면 켬)",
                      "Hover stat preview off: tooltips show the node only, with no server calculation (click to turn on)",
                    )
              }
              onClick={toggleHoverDelta}
            >
              <Calculator size={12} />
              <span className="hud-chip-long-label">{t("호버 수치 계산", "Hover calc")}</span>
              {hoverDeltaEnabled ? "ON" : "OFF"}
            </button>}
            {sinHighlightSet.size > 0 && onClearSinHighlight && (
              <button
                type="button"
                className="hud-chip sin-clear-chip"
                title={t("씬 추천 노드 표시 해제", "Clear Sin node highlight")}
                onClick={onClearSinHighlight}
              >
                <X size={12} /> {t("씬 표시", "Sin Pin")}
              </button>
            )}
          </div>

          {canEdit && onUndo && onRedo && (() => {
            const canUndo =
              (Boolean(history?.canUndo) || (treeSyncStatus?.pendingCount ?? 0) > 0) && !busy;
            const canRedo = Boolean(history?.canRedo) && !busy;
            const undoLabel = formatHistoryAction(history?.undoAction, isKo);
            const redoLabel = formatHistoryAction(history?.redoAction, isKo);
            return (
              <>
                <span className="tree-dock-sep" />
                <div className="tree-dock-history">
                  <button
                    type="button"
                    className="hud-icon-btn"
                    disabled={!canUndo}
                    onClick={onUndo}
                    aria-label={t("실행 취소", "Undo")}
                    title={
                      undoLabel
                        ? t(`실행 취소: ${undoLabel} (Ctrl+Z)`, `Undo: ${undoLabel} (Ctrl+Z)`)
                        : t("실행 취소 (Ctrl+Z)", "Undo (Ctrl+Z)")
                    }
                  >
                    <PoeUndoRuneIcon size={13} />
                  </button>
                  <button
                    type="button"
                    className="hud-icon-btn"
                    disabled={!canRedo}
                    onClick={onRedo}
                    aria-label={t("다시 실행", "Redo")}
                    title={
                      redoLabel
                        ? t(`다시 실행: ${redoLabel} (Ctrl+Y)`, `Redo: ${redoLabel} (Ctrl+Y)`)
                        : t("다시 실행 (Ctrl+Y)", "Redo (Ctrl+Y)")
                    }
                  >
                    <PoeRedoRuneIcon size={13} />
                  </button>
                </div>
              </>
            );
          })()}

          <span className="tree-dock-sep" />

          <div className="tree-dock-zoom">
            <button
              type="button"
              className="hud-icon-btn"
              title={t("축소", "Zoom out")}
              onClick={() => {
                camRef.current.zoom = Math.max(0.018, camRef.current.zoom * 0.8);
                dismissTreeHover();
                scheduleCanvasDraw(false);
              }}
            >
              <Minus size={12} />
            </button>
            <button
              type="button"
              className="hud-icon-btn"
              title={t("확대", "Zoom in")}
              onClick={() => {
                camRef.current.zoom = Math.min(0.45, camRef.current.zoom * ZOOM_IN_STEP);
                dismissTreeHover();
                scheduleCanvasDraw(false);
              }}
            >
              <Plus size={12} />
            </button>
            {canEdit && (
              <span
                className="hud-help-dot"
                title={t(
                  "클릭: 노드 할당·해제 · 드래그: 트리 이동 · 휠: 확대/축소 · Ctrl+Z/Y: 실행 취소/다시 실행",
                  "Click: Toggle passive · Drag: Pan · Wheel: Zoom · Ctrl+Z/Y: Undo/Redo",
                )}
              >
                <HelpCircle size={12} />
              </span>
            )}
          </div>
        </div>

        {!layout ? (
          <PobLoadMask
            variant="section"
            label={t("패시브 트리 좌표를 불러오는 중…", "Loading passive tree coordinates…")}
          />
        ) : (
          <canvas
            ref={canvasRef}
            style={{
              touchAction: "none",
              cursor: hoveredQuest || hoveredCoinSocket ? "pointer" : undefined,
            }}
            onPointerDown={handlePointerDown}
            onPointerMove={handlePointerMove}
            onPointerUp={handlePointerUp}
            onPointerCancel={handlePointerCancel}
            onPointerLeave={(e) => {
              if (e.pointerType === "mouse" || e.pointerType === "pen") {
                dragRef.current.active = false;
                cancelPendingHover();
                setHoveredPrerequisite(null);
                if (e.relatedTarget instanceof Node && tooltipRef.current?.contains(e.relatedTarget)) {
                  clearHideTimer();
                } else if (!mobilePinnedRef.current && !hasOpenPopupsRef.current) {
                  dismissTreeHover();
                }
              }
            }}
          />
        )}
        {/* 데스크톱 플로팅 노드 툴팁 (모바일 고정 인스펙트 모드에서는 아래 전용 바텀 카드 사용) */}
        {hovered && layout && !attrPicker && !choicePicker && !mobilePinned && (() => {
          // 장착된 주얼이 있는 주얼 소켓 호버 시 정통 PoE 아이템 툴팁 + [장비 탭에서 주얼 편집] 버튼 표시
          const hovJewelSlot = jewelSlotByNodeId.get(hovered.node.id);
          if (hovJewelSlot?.item) {
            return (
              <PoeItemTooltip
                ref={tooltipRef}
                game={layout.game}
                item={hovJewelSlot.item}
                slotName={hovJewelSlot.name}
                slotInactive={!hovJewelSlot.active}
                floating
                onMouseEnter={() => {
                  tooltipHoverRef.current = true;
                  clearHideTimer();
                }}
                onMouseLeave={() => {
                  tooltipHoverRef.current = false;
                  scheduleHideTooltip();
                }}
                footerSlot={
                  canEdit && onOpenItemSlot ? (
                    <div className="tree-jewel-tt-foot">
                      <span>
                        {hovJewelSlot.active
                          ? t("활성 주얼 소켓", "Active Jewel Socket")
                          : t("미할당 주얼 소켓", "Unallocated Jewel Socket")}
                      </span>
                      <button
                        type="button"
                        className="poe-tt-btn poe-tt-btn-mt"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpenItemSlot(hovJewelSlot.name);
                        }}
                      >
                        {t("장비 탭에서 주얼 편집", "Edit Jewel in Items")}
                      </button>
                    </div>
                  ) : undefined
                }
                style={{
                  position: "absolute",
                  pointerEvents: "auto",
                  zIndex: 25,
                  left: tooltipPos.left,
                  top: tooltipPos.top,
                  visibility: tooltipPos.visible ? "visible" : "hidden",
                }}
              />
            );
          }

          const hovNode = nodeMap.get(hovered.node.id) ?? hovered.node;
          const hovEff = allocSet.has(hovNode.id)
            ? resolveEffectiveNode(hovNode)
            : hovNode;
          const grantedSources = grantedNodeSources.get(hovNode.id);
          const hovWs = allocSet.has(hovNode.id) ? getNodeWeaponSet(hovNode.id) : 0;
          const hovPrereqs = passivePrerequisites(hovNode)
            .map((id) => nodeMap.get(id))
            .filter((req): req is TreeLayoutNode => Boolean(req))
            .map((req) => ({ node: req, allocated: allocSet.has(req.id) }));
          const hovUnlocks = unlockDependentsByReq.get(hovNode.id);
          const wsPrefix =
            hovWs === 1
              ? t("[무기 세트 I] ", "[Weapon Set I] ")
              : hovWs === 2
                ? t("[무기 세트 II] ", "[Weapon Set II] ")
                : hovWs === 3
                  ? t("[무기 세트 III] ", "[Weapon Set III] ")
                  : "";
          return (
            <PoePassiveTooltip
              ref={tooltipRef}
              game={layout.game}
              node={hovEff}
              lineDiffs={modifiedNodeOverrides?.[hovNode.id]?.stats?.map(text => ({ text }))}
              assets={tooltipAssets}
              unlockPrereqs={hovPrereqs}
              unlocksHiddenNodes={hovUnlocks}
              nodeDelta={hoveredDelta}
              deltaLoading={deltaLoading}
              deltaNotice={deltaNotice}
              deltaHint={deltaHint}
              onMouseEnter={() => {
                tooltipHoverRef.current = true;
                clearHideTimer();
              }}
              onMouseLeave={() => {
                tooltipHoverRef.current = false;
                scheduleHideTooltip();
              }}
              statusKind={
                addedSet.has(hovered.node.id)
                  ? "added"
                  : refundedSet.has(hovered.node.id)
                    ? "refunded"
                    : allocSet.has(hovered.node.id) || Boolean(grantedSources)
                      ? "allocated"
                      : "unallocated"
              }
              statusText={
                !canEdit ? wsPrefix + inspectionStatus(hovNode.id)
                : grantedSources && !allocSet.has(hovered.node.id)
                  ? t(
                      `직접 부여됨 (${grantedSources.map((s) => translateItemName(layout.game, s).text).join(", ")})`,
                      `Granted by ${grantedSources.join(", ")}`,
                    )
                  : addedSet.has(hovered.node.id)
                  ? t(
                      "추천 추가 노드 (현재 노드 유지 · 겹쳐보기)",
                      "Recommended addition (overlaid on current tree)",
                    )
                  : refundedSet.has(hovered.node.id)
                    ? t(
                        "현재 할당 유지 중 · 회수 제안 노드",
                        "Currently allocated · suggested refund",
                      )
                    : switchName
                      ? t(
                          `클릭하여 ${switchLabel} · ${translateClass(layout.game, switchName).text}`,
                          `Click to switch to ${switchName}`,
                        )
                      : isVariantPlaceholder(hovNode)
                        ? t(
                            "선행 선택 필요 (전쟁의 교훈에서 군벌 선택 시 해금)",
                            "Requires choice (select a Warband in Lessons in War to unlock)",
                          )
                      : hovNode.variantOptions?.length
                        ? allocSet.has(hovered.node.id)
                          ? t(
                              "할당됨 (클릭하여 선택지 변경 / 해제)",
                              "Allocated (click to change option or refund)",
                            )
                          : t(
                              "미할당 (클릭하여 선택지 고르기)",
                              "Unallocated (click to pick an option)",
                            )
                      : layout.game === "poe1" &&
                          hovNode.type === "Mastery" &&
                          hovNode.masteryEffects?.length
                        ? allocSet.has(hovered.node.id)
                          ? t(
                              "할당됨 (클릭하여 숙련 효과 변경 / 해제)",
                              "Allocated (click to change mastery effect or refund)",
                            )
                          : t(
                              "미할당 (클릭하여 숙련 효과 선택)",
                              "Unallocated (click to pick a mastery effect)",
                            )
                      : layout.game === "poe2" && dormantNodeIds.has(hovered.node.id)
                        ? t(
                            "[무기 세트 III 잠김] 보존됨 (다재다능한 대가 재할당 시 복원 · 클릭하여 제거)",
                            "[Weapon Set III Locked] Preserved (restore with Manifold Master or click to remove)",
                          )
                      : layout.game === "poe2" && hovered.node.isAttribute
                        ? allocSet.has(hovered.node.id)
                          ? `${wsPrefix}${t("할당됨 (클릭하여 힘·민·지 변경 / 무기 세트 전환 / 해제)", "Allocated (click to change Str/Dex/Int, switch set, or refund)")}`
                          : t(
                              `미할당 (클릭하여 ${allocMode === 1 ? "무기 세트 I" : allocMode === 2 ? "무기 세트 II" : allocMode === 3 ? "무기 세트 III" : "공용"} 힘·민·지 3중 선택 할당)`,
                              `Unallocated (click to pick Str/Dex/Int${allocMode === 1 ? " for Weapon Set I" : allocMode === 2 ? " for Weapon Set II" : allocMode === 3 ? " for Weapon Set III" : ""})`,
                            )
                        : layout.game === "poe2" && allocMode === 0 && !allocSet.has(hovered.node.id) && isFreeWeaponMastery(hovered.node)
                          ? t(
                              "무기 숙련 · 상단 [무기 I / II / III] 모드에서 세트별 1개 무료 선택",
                              "Weapon Mastery · Switch to Set I / II / III mode to pick 1 free per set",
                            )
                        : layout.game === "poe2" && allocMode > 0 && isWeaponSetForbidden(hovered.node)
                          ? t(
                              "무기 세트 할당 불가 (키스톤·주얼 소켓·전직은 공용 일반 모드 전용)",
                              "Global passive only (switch to Main mode)",
                            )
                          : allocSet.has(hovered.node.id)
                            ? layout.game === "poe2" && allocMode > 0 && hovWs === 0
                              ? t(
                                  `공용 할당됨 (클릭하여 무기 세트 ${allocMode === 1 ? "I" : allocMode === 2 ? "II" : "III"} 분기로 전환)`,
                                  `Main-tree allocated (click to convert branch to Weapon Set ${allocMode === 1 ? "I" : allocMode === 2 ? "II" : "III"})`,
                                )
                              : layout.game === "poe2" && allocMode > 0 && hovWs !== 0 && hovWs !== allocMode
                                ? `${wsPrefix}${t("할당됨 (해당 세트 또는 공용 모드에서 해제 가능)", "Allocated (switch to its set or Main mode to refund)")}`
                                : `${wsPrefix}${t("할당됨 (클릭하여 해제)", "Allocated (click to refund)")}`
                            : (() => {
                                const ascCap = checkAscendancyCap(hovered.node);
                                if (ascCap?.unreachable) {
                                  return t(
                                    "현재 전직 트리에서 연결 불가 (선행 경로 필요)",
                                    "Unreachable in current ascendancy tree",
                                  );
                                }
                                if (ascCap?.exceeded) {
                                  return ascCap.used >= ascCap.avail
                                    ? t(
                                        `전직 포인트 상한 도달 (${ascCap.used}/${ascCap.avail})`,
                                        `Ascendancy point limit reached (${ascCap.used}/${ascCap.avail})`,
                                      )
                                    : t(
                                        `전직 포인트 부족 (${ascCap.used}/${ascCap.avail}, 경로 ${ascCap.cost}pt 필요)`,
                                        `Exceeds Ascendancy limit (${ascCap.used}/${ascCap.avail}, needs ${ascCap.cost}pt)`,
                                      );
                                }
                                return t(
                                  `미할당 (클릭하여 ${allocMode === 1 ? "무기 세트 I" : allocMode === 2 ? "무기 세트 II" : allocMode === 3 ? "무기 세트 III" : "최단 경로"} 할당)`,
                                  `Unallocated (click to allocate${allocMode === 1 ? " to Weapon Set I" : allocMode === 2 ? " to Weapon Set II" : allocMode === 3 ? " to Weapon Set III" : " shortest path"})`,
                                );
                              })()
              }
              style={{
                position: "absolute",
                pointerEvents: "auto",
                zIndex: 25,
                left: tooltipPos.left,
                top: tooltipPos.top,
                visibility: tooltipPos.visible ? "visible" : "hidden",
              }}
            />
          );
        })()}

        {/* PoE2 중앙 어센던시 링 퀘스트 보상 메달 호버 툴팁 (인게임 원형 테두리 스타일) */}
        {hoveredQuest && layout?.game === "poe2" && !questPicker && !attrPicker && !choicePicker && !mobilePinned && (() => {
          const med = hoveredQuest.placement.medallion;
          const qState = resolveQuestMedallionState(med, effectiveConfigValues);
          const wrap = wrapRef.current;
          const wrapW = wrap?.clientWidth ?? 960;
          const wrapH = wrap?.clientHeight ?? 640;
          const tipW = 356;
          const tipH = med.kind === "list" ? 186 + (med.choices?.length ?? 2) * 38 : 188;
          const preferLeft = hoveredQuest.placement.wx < 0 && hoveredQuest.sx - tipW - 22 >= 12;
          const left = Math.round(
            Math.max(12, Math.min(preferLeft ? hoveredQuest.sx - tipW - 22 : hoveredQuest.sx + 22, wrapW - tipW - 12)),
          );
          const top = Math.round(Math.max(12, Math.min(hoveredQuest.sy - tipH / 2, wrapH - tipH - 12)));
          return (
            <div
              className={`poe-quest-tooltip ${qState.active ? "is-active" : "is-inactive"}`}
              style={{ left, top }}
              role="tooltip"
            >
              <div className="poe-quest-plaque-wrap">
                <div className="poe-quest-plaque">
                  <span className="poe-quest-title">{isKo ? qState.titleKo : qState.titleEn}</span>
                </div>
              </div>
              <div className="poe-quest-tooltip-body">
                {med.kind === "list" && med.choices ? (
                  <>
                    <div className="poe-quest-prompt">
                      {t("할당할 옵션을 하나 선택하십시오.", "Select one option to allocate")}
                    </div>
                    <div className="poe-quest-choice-list">
                      {med.choices.map((ch) => {
                        const isSel = qState.activeChoiceIndex === ch.index;
                        const lines = isKo ? ch.statsKo : ch.statsEn;
                        return (
                          <div
                            key={ch.index}
                            className={`poe-quest-choice-row ${isSel ? "is-selected" : ""}`}
                          >
                            <span className="poe-quest-keycap">{ch.index}</span>
                            <div className="poe-quest-choice-lines">
                              {lines.map((line, li) => (
                                <div key={li} className="poe-quest-stat-line">
                                  <PoeKeywordText game="poe2" useKo={isKo} text={line} sourceEn={ch.statsEn[li]} />
                                </div>
                              ))}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </>
                ) : (
                  <div className="poe-quest-check-stats">
                    {(isKo ? med.statsKo : med.statsEn)?.map((line, li) => (
                      <div key={li} className="poe-quest-stat-line is-centered">
                        <PoeKeywordText game="poe2" useKo={isKo} text={line} sourceEn={med.statsEn?.[li]} />
                      </div>
                    ))}
                  </div>
                )}

                <div className="poe-quest-unlock">
                  <PoeDivider tone="gold" />
                  <div className="poe-quest-unlock-meta">
                    <span className="poe-quest-unlock-label">
                      {t("해금 조건", "Unlock")}
                    </span>
                    <span className="poe-quest-unlock-sep" aria-hidden="true">·</span>
                    <span className="poe-quest-act">{isKo ? med.actKo : med.actEn}</span>
                    <span className={`poe-quest-status-text ${qState.active ? "is-on" : "is-off"}`}>
                      {qState.active ? t("할당됨", "Allocated") : t("미할당", "Unallocated")}
                    </span>
                  </div>
                  <div className="poe-quest-hint">{isKo ? med.hintKo : med.hintEn}</div>
                </div>

                <div className="poe-quest-keybar">
                  {!qState.engineBacked ? (
                    <span className="poe-quest-keybar-item is-muted">
                      {t("엔진 워커 업데이트 후 실계산 연동 예정", "Engine sync pending")}
                    </span>
                  ) : !canEdit ? (
                    <span className="poe-quest-keybar-item is-muted">
                      {t("읽기 전용 · PoB에서 편집 가능", "Read-only")}
                    </span>
                  ) : med.kind === "list" ? (
                    <>
                      <span className="poe-quest-keybar-item">
                        <kbd className="poe-quest-kbd">{t("클릭", "CLICK")}</kbd>
                        <span>{t("옵션 선택", "Choose option")}</span>
                      </span>
                      <span className="poe-quest-keybar-item">
                        <span>{t("PoB 수치 즉시 반영", "Live PoB calc")}</span>
                      </span>
                    </>
                  ) : (
                    <>
                      <span className="poe-quest-keybar-item">
                        <kbd className="poe-quest-kbd">{t("클릭", "CLICK")}</kbd>
                        <span>{qState.active ? t("보상 해제", "Disable") : t("보상 할당", "Allocate")}</span>
                      </span>
                      <span className="poe-quest-keybar-item">
                        <span>{t("PoB 수치 즉시 반영", "Live PoB calc")}</span>
                      </span>
                    </>
                  )}
                </div>
              </div>
            </div>
          );
        })()}

        {/* PoE2 중앙 어센던시 링 퀘스트 보상 선택/토글 팝오버 */}
        {questPicker && layout?.game === "poe2" && (() => {
          const med = questPicker.placement.medallion;
          const qState = resolveQuestMedallionState(med, effectiveConfigValues);
          const canMutate = canEdit && Boolean(onUpdateConfig) && qState.engineBacked;
          return (
            <div
              className={`poe-quest-picker ${qState.active ? "is-active" : "is-inactive"}`}
              style={{ left: questPicker.left, top: questPicker.top }}
              role="dialog"
              aria-label={isKo ? qState.titleKo : qState.titleEn}
              onPointerDown={(ev) => ev.stopPropagation()}
              onClick={(ev) => ev.stopPropagation()}
            >
              <div className="poe-quest-plaque-wrap">
                <div className="poe-quest-plaque is-closable">
                  <span className="poe-quest-title">{isKo ? qState.titleKo : qState.titleEn}</span>
                  <button
                    type="button"
                    className="poe-quest-close-btn"
                    aria-label={t("닫기", "Close")}
                    onClick={() => setQuestPicker(null)}
                  >
                    <X size={13} />
                  </button>
                </div>
              </div>
              <div className="poe-quest-tooltip-body">
                {med.kind === "list" && med.choices ? (
                  <>
                    <div className="poe-quest-prompt">
                      {t("할당할 옵션을 하나 선택하십시오.", "Select one option to allocate")}
                    </div>
                    <div className="poe-quest-choice-list">
                      {med.choices.map((ch) => {
                        const isSel = qState.activeChoiceIndex === ch.index;
                        const lines = isKo ? ch.statsKo : ch.statsEn;
                        return (
                          <button
                            key={ch.index}
                            type="button"
                            disabled={!canMutate || busy}
                            className={`poe-quest-choice-btn ${isSel ? "is-selected" : ""}`}
                            onClick={() => commitQuestValue(med, ch.engineValue)}
                          >
                            <span className="poe-quest-keycap">{ch.index}</span>
                            <div className="poe-quest-choice-lines">
                              <div className="poe-quest-choice-subname">
                                {isKo ? ch.titleKo : ch.titleEn}
                              </div>
                              {lines.map((line, li) => (
                                <div key={li} className="poe-quest-stat-line">
                                  <PoeKeywordText game="poe2" useKo={isKo} text={line} sourceEn={ch.statsEn[li]} />
                                </div>
                              ))}
                            </div>
                          </button>
                        );
                      })}
                    </div>
                    {canMutate && qState.active && (
                      <div className="poe-quest-action-pad">
                        <button
                          type="button"
                          disabled={busy}
                          className="poe-quest-clear-btn"
                          onClick={() => commitQuestValue(med, "None")}
                        >
                          {t("할당 해제 (미적용)", "Clear Allocation (None)")}
                        </button>
                      </div>
                    )}
                  </>
                ) : (
                  <>
                    <div className="poe-quest-check-stats">
                      {(isKo ? med.statsKo : med.statsEn)?.map((line, li) => (
                        <div key={li} className="poe-quest-stat-line is-centered">
                          <PoeKeywordText game="poe2" useKo={isKo} text={line} sourceEn={med.statsEn?.[li]} />
                        </div>
                      ))}
                    </div>
                    {canMutate && (
                      <div className="poe-quest-action-pad">
                        <button
                          type="button"
                          disabled={busy}
                          className={`poe-quest-toggle-btn ${qState.active ? "is-active" : ""}`}
                          onClick={() => commitQuestValue(med, !qState.active)}
                        >
                          {qState.active
                            ? t("보상 비활성화 (해제)", "Disable Reward")
                            : t("보상 활성화 (적용)", "Enable Reward")}
                        </button>
                      </div>
                    )}
                  </>
                )}

                <div className="poe-quest-unlock">
                  <PoeDivider tone="gold" />
                  <div className="poe-quest-unlock-meta">
                    <span className="poe-quest-unlock-label">
                      {t("해금 조건", "Unlock")}
                    </span>
                    <span className="poe-quest-unlock-sep" aria-hidden="true">·</span>
                    <span className="poe-quest-act">{isKo ? med.actKo : med.actEn}</span>
                    <span className={`poe-quest-status-text ${qState.active ? "is-on" : "is-off"}`}>
                      {qState.active ? t("할당됨", "Allocated") : t("미할당", "Unallocated")}
                    </span>
                  </div>
                  <div className="poe-quest-hint">{isKo ? med.hintKo : med.hintEn}</div>
                </div>

                {med.kind === "list" && med.choices && (
                  <div className="poe-quest-keybar">
                    <span className="poe-quest-keybar-item">
                      <kbd className="poe-quest-kbd">1–{med.choices.length}</kbd>
                      <span>{t("즉시 할당", "Quick pick")}</span>
                    </span>
                    {qState.active && (
                      <span className="poe-quest-keybar-item">
                        <kbd className="poe-quest-kbd">0</kbd>
                        <span>{t("해제", "Clear")}</span>
                      </span>
                    )}
                    <span className="poe-quest-keybar-item">
                      <kbd className="poe-quest-kbd">ESC</kbd>
                      <span>{t("닫기", "Close")}</span>
                    </span>
                  </div>
                )}
              </div>
            </div>
          );
        })()}

        {/* PoE2 어쌔신 '프로스페로의 동전' 소켓 호버 툴팁 */}
        {hoveredCoinSocket && layout?.game === "poe2" && !coinPicker && !questPicker && !attrPicker && !choicePicker && !mobilePinned && (() => {
          const hp = hoveredCoinSocket.placement;
          const hSlot = coinSlotByName.get(hp.slotName);
          const hVisual = resolveCoinSocketVisualState(hp.slotIndex, prosperoAllocated, hSlot);
          if (hSlot?.item) {
            return (
              <PoeItemTooltip
                ref={coinTooltipRef}
                game="poe2"
                item={hSlot.item}
                slotName={hSlot.name}
                slotInactive={!hVisual.unlocked}
                floating
                footerSlot={
                  <div className="tree-jewel-tt-foot">
                    <span>
                      {hVisual.unlocked
                        ? t("활성 동전 소켓", "Active Coin Socket")
                        : t("미할당 · 프로스페로의 칼날 필요", "Locked · Requires Prospero's Blade")}
                    </span>
                    {canEdit && (
                      <span className="poe-quest-keybar-item">
                        <kbd className="poe-quest-kbd">{t("클릭", "CLICK")}</kbd>
                        <span>{t("동전 제작 · 교체 · 해제", "Craft / Swap / Unequip")}</span>
                      </span>
                    )}
                  </div>
                }
                style={{
                  position: "absolute",
                  pointerEvents: "none",
                  zIndex: 28,
                  left: coinTooltipPos.left,
                  top: coinTooltipPos.top,
                  visibility: coinTooltipPos.visible ? "visible" : "hidden",
                }}
              />
            );
          }
          const wrap = wrapRef.current;
          const wrapW = wrap?.clientWidth ?? 960;
          const wrapH = wrap?.clientHeight ?? 640;
          const tipW = 336;
          const tipH = 205;
          const preferLeft = hp.slotIndex === 1 && hoveredCoinSocket.sx - tipW - 24 >= 12;
          const left = Math.round(
            Math.max(12, Math.min(preferLeft ? hoveredCoinSocket.sx - tipW - 24 : hoveredCoinSocket.sx + 24, wrapW - tipW - 12)),
          );
          const top = Math.round(Math.max(12, Math.min(hoveredCoinSocket.sy - tipH / 2, wrapH - tipH - 12)));
          const coinTitle =
            lang === "ko"
              ? `프로스페로의 동전 ${hp.slotIndex}`
              : lang === "ja"
                ? `プロスペロのコイン ${hp.slotIndex}`
                : hp.slotName;
          return (
            <div
              className={`poe-quest-tooltip ${hVisual.unlocked ? "is-active" : "is-inactive"}`}
              style={{ left, top }}
              role="tooltip"
            >
              <div className="poe-quest-plaque-wrap">
                <div className="poe-quest-plaque">
                  <span className="poe-quest-title">{coinTitle}</span>
                </div>
              </div>
              <div className="poe-quest-tooltip-body">
                <div className="poe-quest-check-stats">
                  <div className="poe-quest-stat-line is-centered">
                    {hVisual.unlocked
                      ? t(
                          "프로스페로의 동전을 최대 2개까지 장착해 타 전직 · 고유 보너스를 얻습니다.",
                          "Socket up to 2 Prospero's Coins to gain cross-class Ascendancy and unique modifiers.",
                        )
                      : t(
                          "「프로스페로의 칼날」 할당 후 고유 보스가 드롭하는 동전을 장착할 수 있습니다.",
                          "Allocate Prospero's Blade to unlock this socket for corrupted Prospero's Coins.",
                        )}
                  </div>
                </div>
                <div className="poe-quest-unlock">
                  <PoeDivider tone="gold" />
                  <div className="poe-quest-unlock-meta">
                    <span className="poe-quest-unlock-label">{t("해금 조건", "Unlock")}</span>
                    <span className="poe-quest-unlock-sep" aria-hidden="true">·</span>
                    <span className="poe-quest-act">{t("어쌔신 — 프로스페로의 칼날", "Assassin — Prospero's Blade")}</span>
                    <span className={`poe-quest-status-text ${hVisual.unlocked ? "is-on" : "is-off"}`}>
                      {hVisual.unlocked ? t("해금됨", "Unlocked") : t("잠김", "Locked")}
                    </span>
                  </div>
                </div>
                <div className="poe-quest-keybar">
                  <span className="poe-quest-keybar-item">
                    <kbd className="poe-quest-kbd">{t("클릭", "CLICK")}</kbd>
                    <span>
                      {canEdit
                        ? hVisual.unlocked
                          ? t("동전 제작 · 붙여넣기 장착", "Craft or Paste Coin")
                          : t("프로스페로의 칼날 할당 / 확인", "Allocate Prospero's Blade")
                        : t("상세 보기", "Inspect Socket")}
                    </span>
                  </span>
                </div>
              </div>
            </div>
          );
        })()}

        {/* PoE2 어쌔신 '프로스페로의 동전' 소켓 클릭 팝오버 (제작 작업대 모달 · 붙여넣기 · 해제) */}
        {coinPicker && layout?.game === "poe2" && (
          <AssassinCoinSocketPopover
            placement={coinPicker.placement}
            slot={coinSlotByName.get(coinPicker.placement.slotName)}
            prosperoAllocated={prosperoAllocated}
            canEdit={canEdit}
            busy={busy}
            buildState={buildState}
            left={coinPicker.left}
            top={coinPicker.top}
            onAllocateProsperoBlade={() => {
              const target = nodeMap.get(PROSPEROS_BLADE_NODE_ID);
              if (!target || !canEdit || busy) return;
              const change = activeAsc.changeFor(target);
              if (change && onChangeCharacter) {
                onChangeCharacter(change.patch, change.allocate);
                return;
              }
              const ascCap = checkAscendancyCap(target);
              if (ascCap?.unreachable) {
                showModeNotice(
                  t(
                    "현재 전직 트리에서 이 노드로 연결할 수 있는 경로가 없습니다.",
                    "No reachable path to this ascendancy node from your allocated passives.",
                  ),
                );
                return;
              }
              if (ascCap?.exceeded) {
                showModeNotice(
                  ascCap.used >= ascCap.avail
                    ? t(
                        `전직 포인트 상한(${ascCap.used}/${ascCap.avail})에 도달했습니다. 기존 전직 노드를 해제한 뒤 할당하세요.`,
                        `Ascendancy point limit reached (${ascCap.used}/${ascCap.avail}). Refund an ascendancy passive first.`,
                      )
                    : t(
                        `전직 포인트가 부족합니다 (${ascCap.used}/${ascCap.avail}, 경로에 ${ascCap.cost}pt 필요).`,
                        `Not enough Ascendancy points (${ascCap.used}/${ascCap.avail}, path requires ${ascCap.cost}pt).`,
                      ),
                );
                return;
              }
              onToggleNode?.(target, false);
            }}
            onRefreshState={onRefreshState}
            onOpenItemSlot={onOpenItemSlot}
            onError={onError}
            onClose={() => setCoinPicker(null)}
          />
        )}

        {/* PoE2 스탯 능력치 3중 선택 팝오버 (힘 / 민첩 / 지능 + 해제) */}
        {canEdit && attrPicker && layout?.game === "poe2" && (() => {
          const isAlloc = allocSet.has(attrPicker.node.id);
          const curChoice = attributeChoices?.[String(attrPicker.node.id)]?.name;
          const curWs = isAlloc ? getNodeWeaponSet(attrPicker.node.id) : allocMode;
          const opts = attrPicker.node.attributeOptions ?? [
            { index: 1, name: "Strength", stats: ["+5 to Strength"] },
            { index: 2, name: "Dexterity", stats: ["+5 to Dexterity"] },
            { index: 3, name: "Intelligence", stats: ["+5 to Intelligence"] },
          ];
          const lockNote = attributeLockNote(opts);
          return (
            <div
              className="poe-attr-picker"
              style={{ left: attrPicker.left, top: attrPicker.top }}
              onClick={(ev) => ev.stopPropagation()}
            >
              <div className="poe-attr-picker-head">
                <span>{t("능력치 선택", "Choose Attribute")}</span>
                <span className={`poe-attr-ws-tag ws-${curWs}`}>
                  {curWs === 1
                    ? t("무기 1", "Set I")
                    : curWs === 2
                      ? t("무기 2", "Set II")
                      : curWs === 3
                        ? t("무기 3", "Set III")
                        : t("일반", "Main")}
                </span>
              </div>
              <div className="poe-attr-btn-list">
                {opts.map((opt) => {
                  const isCurrent = isAlloc && curChoice === opt.name;
                  const locked = !isAttributeOptionUnlocked(opt, allocSet);
                  return (
                    <button
                      key={opt.index}
                      type="button"
                      disabled={busy || locked}
                      title={locked ? lockNote ?? undefined : undefined}
                      style={locked ? LOCKED_ATTRIBUTE_STYLE : undefined}
                      className={`poe-attr-btn tone-${attributeOptionTone(opt.name)} ${isCurrent ? "is-current" : ""}`}
                      onClick={() => {
                        setAttrPicker(null);
                        onToggleNode(attrPicker.node, false, {
                          attributeIndex: opt.index,
                          attribute: opt.name,
                          weaponSet: isAlloc ? curWs : allocMode,
                        });
                      }}
                    >
                      <span>{attributeOptionLabel(opt, isKo, false, officialAttributeStat(opt))}</span>
                      <span className="poe-attr-stat">
                        {locked ? t("잠김", "Locked") : isKo ? opt.name : opt.stats[0] ?? "+5"}
                      </span>
                    </button>
                  );
                })}
              </div>
              {lockNote && <div className="poe-attr-stat">{lockNote}</div>}
              {isAlloc && curWs !== allocMode && !(allocMode > 0 && isWeaponSetForbidden(attrPicker.node)) && (
                <button
                  type="button"
                  disabled={busy}
                  className="poe-attr-sub-btn"
                  onClick={() => {
                    setAttrPicker(null);
                    onToggleNode(attrPicker.node, false, {
                      weaponSet: allocMode,
                    });
                  }}
                >
                  {allocMode === 1
                    ? t("무기 세트 I로 전환", "Move to Weapon Set I")
                    : allocMode === 2
                      ? t("무기 세트 II로 전환", "Move to Weapon Set II")
                      : allocMode === 3
                        ? t("무기 세트 III로 전환", "Move to Weapon Set III")
                        : t("일반 패시브로 전환", "Promote to Main Tree")}
                </button>
              )}
              {isAlloc && (
                <button
                  type="button"
                  disabled={busy}
                  className="poe-attr-sub-btn danger"
                  onClick={() => {
                    setAttrPicker(null);
                    onToggleNode(attrPicker.node, true);
                  }}
                >
                  {t("노드 할당 해제", "Refund Node")}
                </button>
              )}
            </div>
          );
        })()}

        {/* PoE2 선택형 전직 노드(variantOptions) 및 PoE1 숙련(masteryEffects) 일체형 2단 선택·프리뷰 패널 */}
        {canEdit && choicePicker && layout && (() => {
          const targetNode = nodeMap.get(choicePicker.node.id) ?? choicePicker.node;
          const isAlloc = allocSet.has(targetNode.id);
          const curVariantId = isAlloc
            ? (variantChoices?.[String(targetNode.id)]?.effectId ?? targetNode.variantEffect)
            : undefined;
          const curMasteryId = isAlloc ? masterySelections?.[String(targetNode.id)] : undefined;
          return (
            <PassiveChoicePanel
              game={layout.game}
              node={targetNode}
              isAllocated={isAlloc}
              currentVariantId={curVariantId}
              currentMasteryEffectId={curMasteryId}
              usedMasteryEffects={resolveUsedMasteryEffects(targetNode.id)}
              busy={busy}
              onSelectVariant={(effectId) => {
                setChoicePicker(null);
                onToggleNode?.(targetNode, false, { variantEffect: effectId });
              }}
              onSelectMastery={(effectId) => {
                setChoicePicker(null);
                onToggleNode?.(targetNode, false, { masteryEffect: effectId });
              }}
              onRefund={() => {
                setChoicePicker(null);
                onToggleNode?.(targetNode, true);
              }}
              onClose={() => setChoicePicker(null)}
            />
          );
        })()}

        {/* 모바일/터치 전용 노드 인스펙트 바텀 카드 (탭 분리 · 인라인 스킬 상세 전환으로 겹침 방지) */}
        {hovered && layout && mobilePinned && (() => {
          const pinNode = nodeMap.get(hovered.node.id) ?? hovered.node;
          const isAlloc = allocSet.has(pinNode.id);
          const pinJewelSlot = jewelSlotByNodeId.get(pinNode.id);
          const pinEff = isAlloc ? resolveEffectiveNode(pinNode) : pinNode;
          const grantedSources = grantedNodeSources.get(pinNode.id);
          const pinWs = isAlloc ? getNodeWeaponSet(pinNode.id) : 0;
          const pinPrereqs = passivePrerequisites(pinNode)
            .map((id) => nodeMap.get(id))
            .filter((req): req is TreeLayoutNode => Boolean(req))
            .map((req) => ({ node: req, allocated: allocSet.has(req.id) }));
          const pinUnlocks = unlockDependentsByReq.get(pinNode.id);
          const ascCap = canEdit && !isAlloc ? checkAscendancyCap(pinNode) : null;
          const isDormantPin = layout.game === "poe2" && dormantNodeIds.has(pinNode.id) && !isAlloc;
          const isAttrNode =
            layout.game === "poe2" && Boolean(pinNode.isAttribute) && !isDormantPin && !ascCap?.exceeded;
          const hasChoicePicker =
            !isAttrNode &&
            !switchName &&
            !ascCap?.exceeded &&
            (Boolean(pinNode.variantOptions?.length) ||
              (layout.game === "poe1" &&
                pinNode.type === "Mastery" &&
                Boolean(pinNode.masteryEffects?.length)));
          const showMobileChoiceTabs = canEdit && hasChoicePicker;
          const choiceCount =
            pinNode.variantOptions?.length || pinNode.masteryEffects?.length || 0;
          const curVariantId = isAlloc
            ? (variantChoices?.[String(pinNode.id)]?.effectId ?? pinNode.variantEffect)
            : undefined;
          const curMasteryId = isAlloc ? masterySelections?.[String(pinNode.id)] : undefined;
          const attrOpts = pinNode.attributeOptions ?? [
            { index: 1, name: "Strength", stats: ["+5 to Strength"] },
            { index: 2, name: "Dexterity", stats: ["+5 to Dexterity"] },
            { index: 3, name: "Intelligence", stats: ["+5 to Intelligence"] },
          ];
          const curAttrChoice = attributeChoices?.[String(pinNode.id)]?.name;
          const attrLockNote = attributeLockNote(attrOpts);
          const closeInspect = () => {
            setMobileInspectedSkill(null);
            setMobilePinned(false);
            setHovered(null);
          };

          let primaryBtnLabel = isAlloc
            ? t("노드 해제하기", "Refund Node")
            : t("노드 할당하기", "Allocate Node");
          let primaryBtnTone: "gold" | "danger" = isAlloc ? "danger" : "gold";
          let primaryDisabled =
            busy ||
            !!pinNode.isAscendancyStart ||
            pinNode.type === "AscendClassStart" ||
            isVariantPlaceholder(pinNode);

          if (isVariantPlaceholder(pinNode)) {
            primaryBtnLabel = t(
              "전쟁의 교훈에서 군벌 선택 필요",
              "Select Warband in Lessons in War",
            );
          } else if (switchName) {
            primaryBtnLabel = `${switchLabel}: ${useLocalizedPack ? translateClass(layout.game, switchName).text : switchName}`;
            primaryBtnTone = "gold";
            primaryDisabled = busy || !onChangeCharacter;
          } else if (isDormantPin) {
            primaryBtnLabel = t("보존 할당 제거", "Remove Dormant Allocation");
            primaryBtnTone = "danger";
          } else if (ascCap?.unreachable) {
            primaryBtnLabel = t("전직 경로 연결 불가", "Unreachable in Ascendancy");
            primaryDisabled = true;
          } else if (ascCap?.exceeded) {
            primaryBtnLabel = t(
              `전직 포인트 부족 (${ascCap.used}/${ascCap.avail})`,
              `Ascendancy Limit (${ascCap.used}/${ascCap.avail})`,
            );
            primaryDisabled = true;
          } else if (layout.game === "poe2" && isAlloc && allocMode > 0 && pinWs === 0) {
            primaryBtnLabel = t(
              `무기 세트 ${allocMode === 1 ? "I" : allocMode === 2 ? "II" : "III"}로 전환`,
              `Convert to Set ${allocMode === 1 ? "I" : allocMode === 2 ? "II" : "III"}`,
            );
            primaryBtnTone = "gold";
          }

          return (
            <GrantedSkillChipModeProvider
              mode="inline"
              onInspect={(payload) => setMobileInspectedSkill(payload)}
            >
              <div
                className={`tree-mobile-inspect-sheet ${mobileInspectedSkill ? "is-skill-detail" : showMobileChoiceTabs ? "is-choice-mode" : ""}`}
                role="dialog"
                aria-label={t("노드 상세 및 할당", "Passive Node Inspector")}
                onPointerDown={(ev) => ev.stopPropagation()}
                onMouseDown={(ev) => ev.stopPropagation()}
              >
                <div className="tree-mobile-inspect-head">
                  {mobileInspectedSkill ? (
                    <button
                      type="button"
                      className="tree-mobile-back-btn"
                      onClick={() => setMobileInspectedSkill(null)}
                    >
                      <ArrowLeft size={14} />
                      <span>{t("돌아가기", "Back")}</span>
                    </button>
                  ) : (
                    <span className="tree-mobile-inspect-eyebrow">
                      {pinJewelSlot?.item
                        ? t("장착된 주얼 소켓", "Socketed Jewel")
                        : isAlloc
                          ? t("할당된 패시브", "Allocated Passive")
                          : t("미할당 패시브", "Unallocated Passive")}
                    </span>
                  )}
                  <button
                    type="button"
                    className="tree-mobile-inspect-close"
                    aria-label={t("닫기", "Close")}
                    onClick={closeInspect}
                  >
                    <X size={15} />
                  </button>
                </div>

                {!mobileInspectedSkill && showMobileChoiceTabs && (
                  <div className="tree-mobile-choice-tabs" role="tablist">
                    <button
                      type="button"
                      role="tab"
                      aria-selected={mobileChoiceTab === "choices"}
                      className={`tree-mobile-choice-tab ${mobileChoiceTab === "choices" ? "is-active" : ""}`}
                      onClick={() => setMobileChoiceTab("choices")}
                    >
                      {t(`선택지 고르기 (${choiceCount})`, `Choices (${choiceCount})`)}
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={mobileChoiceTab === "info"}
                      className={`tree-mobile-choice-tab ${mobileChoiceTab === "info" ? "is-active" : ""}`}
                      onClick={() => setMobileChoiceTab("info")}
                    >
                      {t("노드 상세", "Node Details")}
                    </button>
                  </div>
                )}

                <div className="tree-mobile-inspect-body">
                  {mobileInspectedSkill ? (
                    <GrantedSkillDetailCard
                      game={mobileInspectedSkill.game}
                      skillId={mobileInspectedSkill.skillId}
                      skillNameEn={mobileInspectedSkill.skillNameEn}
                      iconUrl={mobileInspectedSkill.iconUrl}
                      floating={false}
                      compact
                    />
                  ) : showMobileChoiceTabs && mobileChoiceTab === "choices" ? (
                    <div className="tree-mobile-choice-list">
                      <PassiveChoicePanel
                        game={layout.game}
                        node={pinNode}
                        isAllocated={isAlloc}
                        currentVariantId={curVariantId}
                        currentMasteryEffectId={curMasteryId}
                        usedMasteryEffects={resolveUsedMasteryEffects(pinNode.id)}
                        busy={busy}
                        variant="mobile-list"
                        onSelectVariant={(effectId) =>
                          onToggleNode?.(pinNode, false, { variantEffect: effectId })
                        }
                        onSelectMastery={(effectId) =>
                          onToggleNode?.(pinNode, false, { masteryEffect: effectId })
                        }
                        onRefund={() => onToggleNode?.(pinNode, true)}
                        onClose={closeInspect}
                      />
                    </div>
                  ) : pinJewelSlot?.item ? (
                    <PoeItemTooltip
                      game={layout.game}
                      item={pinJewelSlot.item}
                      slotName={pinJewelSlot.name}
                      slotInactive={!pinJewelSlot.active}
                    />
                  ) : (
                    <PoePassiveTooltip
                      game={layout.game}
                      node={pinEff}
                      lineDiffs={modifiedNodeOverrides?.[pinNode.id]?.stats?.map(text => ({ text }))}
                      assets={tooltipAssets}
                      unlockPrereqs={pinPrereqs}
                      unlocksHiddenNodes={pinUnlocks}
                      nodeDelta={hoveredDelta}
                      deltaLoading={deltaLoading}
                      deltaNotice={deltaNotice}
                      deltaHint={deltaHint}
                      statusKind={
                        addedSet.has(pinNode.id)
                          ? "added"
                          : refundedSet.has(pinNode.id)
                            ? "refunded"
                            : isAlloc || Boolean(grantedSources)
                              ? "allocated"
                              : "unallocated"
                      }
                      statusText={
                        !canEdit ? inspectionStatus(pinNode.id)
                        : isAlloc
                          ? t("현재 할당됨", "Allocated")
                          : t("미할당 · 아래 버튼으로 할당", "Unallocated · Tap below to allocate")
                      }
                    />
                  )}
                </div>

                {canEdit &&
                  !mobileInspectedSkill &&
                  !(showMobileChoiceTabs && mobileChoiceTab === "choices") && (
                    <div className="tree-mobile-inspect-actions">
                      {isAttrNode ? (
                        <>
                        <div className="tree-mobile-attr-row">
                          {attrOpts.map((opt) => {
                            const isCur = isAlloc && curAttrChoice === opt.name;
                            const locked = !isAttributeOptionUnlocked(opt, allocSet);
                            return (
                              <button
                                key={opt.index}
                                type="button"
                                disabled={busy || locked}
                                title={locked ? attrLockNote ?? undefined : undefined}
                                style={locked ? LOCKED_ATTRIBUTE_STYLE : undefined}
                                className={`poe-attr-btn tone-${attributeOptionTone(opt.name)} ${isCur ? "is-current" : ""}`}
                                onClick={() =>
                                  onToggleNode(pinNode, false, {
                                    attributeIndex: opt.index,
                                    attribute: opt.name,
                                    weaponSet: isAlloc ? pinWs : allocMode,
                                  })
                                }
                              >
                                <span>{attributeOptionLabel(opt, isKo, true, officialAttributeStat(opt))}</span>
                              </button>
                            );
                          })}
                          {isAlloc && (
                            <button
                              type="button"
                              disabled={busy}
                              className="btn btn-sm tree-mobile-refund-btn"
                              onClick={() => onToggleNode(pinNode, true)}
                            >
                              {t("해제", "Refund")}
                            </button>
                          )}
                        </div>
                        {attrLockNote && <div className="poe-attr-stat">{attrLockNote}</div>}
                        </>
                      ) : showMobileChoiceTabs ? (
                        <div className="tree-mobile-btn-row">
                          <button
                            type="button"
                            disabled={busy}
                            className="btn btn-sm btn-gold"
                            style={{ flex: 1 }}
                            onClick={() => setMobileChoiceTab("choices")}
                          >
                            {isAlloc
                              ? t("선택지 변경하기", "Change Option")
                              : t("선택지 고르기", "Choose Option")}
                          </button>
                          {isAlloc && (
                            <button
                              type="button"
                              disabled={busy}
                              className="btn btn-sm tree-mobile-refund-btn"
                              onClick={() => onToggleNode(pinNode, true)}
                            >
                              {t("해제", "Refund")}
                            </button>
                          )}
                        </div>
                      ) : (
                        <div className="tree-mobile-btn-row">
                          {pinJewelSlot?.item && onOpenItemSlot && (
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => {
                                closeInspect();
                                onOpenItemSlot(pinJewelSlot.name);
                              }}
                            >
                              {t("주얼 편집", "Edit Jewel")}
                            </button>
                          )}
                          <button
                            type="button"
                            disabled={primaryDisabled}
                            className={`btn btn-sm ${primaryBtnTone === "gold" ? "btn-gold" : "tree-mobile-refund-btn"}`}
                            style={{ flex: 1 }}
                            onClick={() => executeNodeAction(pinNode, true)}
                          >
                            {primaryBtnLabel}
                          </button>
                        </div>
                      )}
                    </div>
                  )}
              </div>
            </GrantedSkillChipModeProvider>
          );
        })()}

        {canEdit && treeSyncStatus &&
          (treeSyncStatus.pendingCount > 0 ||
            treeSyncStatus.syncing ||
            treeSyncStatus.retryInSec > 0) && (
            <div
              className={`tree-sync-pill ${treeSyncStatus.retryInSec > 0 ? "is-retry" : treeSyncStatus.syncing ? "is-syncing" : ""}`}
              role="status"
              aria-live="polite"
            >
              <span className="tree-sync-dot" aria-hidden="true" />
              <span>
                {treeSyncStatus.retryInSec > 0
                  ? t(
                      `서버 혼잡 · ${treeSyncStatus.retryInSec}초 뒤 자동 동기화 (${treeSyncStatus.pendingCount}건)`,
                      `Server busy · retrying in ${treeSyncStatus.retryInSec}s (${treeSyncStatus.pendingCount})`,
                    )
                  : treeSyncStatus.syncing
                    ? t("PoB 수치 동기화 중...", "Syncing PoB stats...")
                    : t(
                        `즉시 반영 ${treeSyncStatus.pendingCount}건 · 잠시 후 PoB 계산`,
                        `${treeSyncStatus.pendingCount} pending · syncing shortly`,
                      )}
              </span>
            </div>
          )}
        {modeNotice && <div className="tree-mode-notice">{modeNotice}</div>}
      </div>
    </div>
  );
};
