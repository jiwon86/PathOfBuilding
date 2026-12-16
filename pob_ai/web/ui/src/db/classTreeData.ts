// PoE 1 / PoE 2 클래스 및 어센던시(전직 · 블러드라인) 트리 데이터 추출·정규화 유틸리티
// 정적 TreeLayout의 characterClasses · ascendancies · nodes를 그대로 읽어 하드코딩 없이 서브그래프를 구성한다.

import { getClassAccentRgb, getClassEmblem, sortClassesClockwise } from "../classEmblems";
import { parseGrantedSkillLine, type GrantedSkillsMap } from "../grantedSkillCatalog";
import { passivePrerequisites } from "../passiveNodeUnlock";
import type {
  GameId,
  TreeAscendancyBackdrop,
  TreeLayout,
  TreeLayoutNode,
} from "../types";

export type ClassAttribute = "str" | "dex" | "int";

export interface AscendancyEdge {
  a: TreeLayoutNode;
  b: TreeLayoutNode;
  orbitX: number | null;
  orbitY: number | null;
}

export interface AscendancyBounds {
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
  width: number;
  height: number;
  cx: number;
  cy: number;
}

export interface AscendancyVariantSelector {
  /** 선행 선택형 노드 ID (예: Master at Arms의 Lessons in War = 635) */
  nodeId: number;
  nodeName: string;
  options: Array<{ effectId: number; name: string }>;
}

export interface AscendancyEntry {
  slug: string;
  name: string;
  internalName: string;
  /** 기본 직업명 (PoE 1 블러드라인 등 보조 전직은 null) */
  className: string | null;
  isSecondary: boolean;
  /** PoE 2 대체 전직이 노드를 공유하는 원본 전직명 (예: Abyssal Lich -> Lich) */
  replacedAscendancy: string | null;
  backdrop: TreeAscendancyBackdrop | null;
  nodes: TreeLayoutNode[];
  nodeById: Map<number, TreeLayoutNode>;
  edges: AscendancyEdge[];
  /** 모든 노드와 메달을 포함하는 전체 바운딩 박스 */
  bounds: AscendancyBounds;
  /** 트리 캔버스 카메라 자동 맞춤용 바운딩 박스 (금지된 화염·살점 등 비연결 독립 노드 제외) */
  treeBounds: AscendancyBounds;
  /** 트리에 연결되지 않은 독립 전직 패시브 (예: PoE 1 금지된 화염·살점 전용 노드) */
  detachedNodes: TreeLayoutNode[];
  startNode: TreeLayoutNode | null;
  notables: TreeLayoutNode[];
  smallNodes: TreeLayoutNode[];
  variantNodeCount: number;
  freeNodeCount: number;
  grantedSkills: string[];
  /** 분기 선택(variantRequirement)을 가지는 선행 선택형 노드 목록 (예: Master at Arms) */
  variantSelectors: AscendancyVariantSelector[];
  /** 이 전직 노드가 선행 조건으로 해금하는 메인 트리 히든 노드 목록 (예: Oracle의 The Unseen Path) */
  unlocksHiddenByNodeId: Map<number, TreeLayoutNode[]>;
}

export interface BaseClassEntry {
  slug: string;
  name: string;
  attributes: readonly ClassAttribute[];
  accentRgb: string;
  emblemUrl: string | null;
  ascendancies: AscendancyEntry[];
}

export interface ClassDbCatalog {
  game: GameId;
  treeVersion: string;
  classes: BaseClassEntry[];
  secondaryAscendancies: AscendancyEntry[];
  allAscendancies: AscendancyEntry[];
  bySlug: Map<string, AscendancyEntry>;
  classBySlug: Map<string, BaseClassEntry>;
}

// 패스 오브 엑자일 직업별 기본 주 능력치(힘/민첩/지능)
const CLASS_ATTRIBUTES: Readonly<Record<string, readonly ClassAttribute[]>> = {
  Witch: ["int"],
  Sorceress: ["int"],
  Shadow: ["dex", "int"],
  Monk: ["dex", "int"],
  Ranger: ["dex"],
  Huntress: ["dex"],
  Duelist: ["str", "dex"],
  Mercenary: ["str", "dex"],
  Marauder: ["str"],
  Warrior: ["str"],
  Templar: ["str", "int"],
  Druid: ["str", "int"],
  Scion: ["str", "dex", "int"],
};

/** 백엔드 db_seo/db_store와 동일한 정규 URL 슬러그 규칙(소문자 ASCII 하이픈). */
export function toClassSlug(name: string): string {
  return name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

export function getClassAttributes(className: string | null | undefined): readonly ClassAttribute[] {
  if (!className) return [];
  return CLASS_ATTRIBUTES[className] ?? [];
}

/** PoE 2 전직·직업 분기 노드(switchableOptions)를 해당 전직 시점의 노드 데이터로 치환한다. */
function resolveSwitchableNode(
  node: TreeLayoutNode,
  className: string | null,
  ascName: string,
  internalName: string,
): TreeLayoutNode {
  const sw = node.switchableOptions;
  if (!sw) return node;
  const opt =
    sw[ascName] ??
    (internalName !== ascName ? sw[internalName] : undefined) ??
    (className ? sw[className] : undefined);
  if (!opt) return node;
  const nextIcon = opt.icon ?? node.icon;
  return {
    ...node,
    name: opt.name,
    stats: opt.stats,
    icon: nextIcon,
    iconKey: opt.icon ? nextIcon : node.iconKey,
    activeIcon: opt.icon ? nextIcon : node.activeIcon,
    inactiveIcon: opt.icon ? nextIcon : node.inactiveIcon,
    variantId: opt.id,
  };
}

/** 전직 내부 노드 간 연결선(직선 + orbitX/orbitY 곡선 호)을 추출한다. */
function buildAscendancyEdges(
  nodes: TreeLayoutNode[],
  nodeById: Map<number, TreeLayoutNode>,
): AscendancyEdge[] {
  const edges: AscendancyEdge[] = [];
  for (const n of nodes) {
    if (n.type === "ClassStart" || n.type === "Mastery" || n.type === "OnlyImage") continue;
    for (const targetId of n.linked) {
      if (targetId <= n.id) continue;
      const other = nodeById.get(targetId);
      if (!other) continue;
      if (other.type === "ClassStart" || other.type === "Mastery" || other.type === "OnlyImage") {
        continue;
      }
      const orbit = n.arcs?.[targetId] ?? other.arcs?.[n.id];
      edges.push({
        a: n,
        b: other,
        orbitX: orbit ? orbit.orbitX : null,
        orbitY: orbit ? orbit.orbitY : null,
      });
    }
  }
  return edges;
}

/** 전직 배경 메달과 모든 전직 노드를 여유 있게 감싸는 월드 좌표 바운딩 박스를 계산한다. */
function computeAscendancyBounds(
  game: GameId,
  backdrop: TreeAscendancyBackdrop | null,
  nodes: TreeLayoutNode[],
): AscendancyBounds {
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;

  if (backdrop && backdrop.width > 0 && backdrop.height > 0) {
    const hw = backdrop.width / 2;
    const hh = backdrop.height / 2;
    minX = Math.min(minX, backdrop.x - hw);
    maxX = Math.max(maxX, backdrop.x + hw);
    minY = Math.min(minY, backdrop.y - hh);
    maxY = Math.max(maxY, backdrop.y + hh);
  }

  const nodePad = game === "poe2" ? 150 : 120;
  for (const n of nodes) {
    minX = Math.min(minX, n.x - nodePad);
    maxX = Math.max(maxX, n.x + nodePad);
    minY = Math.min(minY, n.y - nodePad);
    maxY = Math.max(maxY, n.y + nodePad);
  }

  if (!Number.isFinite(minX) || !Number.isFinite(maxX)) {
    return { minX: -500, maxX: 500, minY: -500, maxY: 500, width: 1000, height: 1000, cx: 0, cy: 0 };
  }

  const width = Math.max(1, maxX - minX);
  const height = Math.max(1, maxY - minY);
  return {
    minX,
    maxX,
    minY,
    maxY,
    width,
    height,
    cx: (minX + maxX) / 2,
    cy: (minY + maxY) / 2,
  };
}

function isAscStartNode(n: TreeLayoutNode): boolean {
  return Boolean(n.isAscendancyStart || n.type === "AscendClassStart");
}

function isMajorAscNode(n: TreeLayoutNode): boolean {
  return (
    n.type === "Notable" ||
    n.type === "Keystone" ||
    Boolean(n.variantOptions?.length) ||
    Boolean(n.isFreeAllocate)
  );
}

/** 시작 노드에서의 거리 → 각도 순으로 읽기 쉽게 노드를 정렬한다. */
function sortAscNodes(nodes: TreeLayoutNode[], start: TreeLayoutNode | null, cx: number, cy: number): TreeLayoutNode[] {
  const ox = start?.x ?? cx;
  const oy = start?.y ?? cy;
  return [...nodes].sort((a, b) => {
    const typeRank = (n: TreeLayoutNode) =>
      n.type === "Keystone" ? 0 : n.type === "Notable" ? 1 : n.variantOptions?.length ? 2 : 3;
    const ra = typeRank(a);
    const rb = typeRank(b);
    if (ra !== rb) return ra - rb;
    const da = Math.hypot(a.x - ox, a.y - oy);
    const db = Math.hypot(b.x - ox, b.y - oy);
    if (Math.abs(da - db) > 80) return da - db;
    return a.name.localeCompare(b.name);
  });
}

// 부여 스킬 판정은 툴팁 칩과 같은 공용 파서(grantedSkillCatalog)를 쓴다.
// 사전이 없으면 명시 형식(PoE 2 "Grants Skill: X", PoE 1 "Grants Level 20 X")만,
// 사전이 있으면 "Grants Primal Aegis" 같은 레벨 없는 PoE 1 문구까지 센다.
function extractGrantedSkills(
  game: GameId,
  nodes: TreeLayoutNode[],
  skills: GrantedSkillsMap | null,
): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const n of nodes) {
    const statSources = [
      ...(n.stats ?? []),
      ...(n.variantOptions?.flatMap((opt) => opt.stats ?? []) ?? []),
    ];
    for (const raw of statSources) {
      for (const part of raw.split(/\r?\n/)) {
        const skill = parseGrantedSkillLine(part, game, skills)?.skillNameEn;
        if (skill && !seen.has(skill)) {
          seen.add(skill);
          out.push(skill);
        }
      }
    }
  }
  return out;
}

function findBackdrop(
  backdrops: readonly TreeAscendancyBackdrop[],
  name: string,
  internalName: string,
): TreeAscendancyBackdrop | null {
  return (
    backdrops.find((b) => b.kind !== "classCenter" && b.name === name) ??
    backdrops.find((b) => b.kind !== "classCenter" && b.name === internalName) ??
    null
  );
}

/**
 * TreeLayout에서 전체 클래스·어센던시·블러드라인 DB 카탈로그와 개별 어센던시 서브그래프를 구축한다.
 * `skills`(부여 스킬 사전)를 주면 레벨 없는 "Grants X" 부여 스킬도 `grantedSkills`에 포함한다.
 */
export function buildClassDbCatalog(
  layout: TreeLayout,
  skills: GrantedSkillsMap | null = null,
): ClassDbCatalog {
  const backdrops = layout.ascendancies ?? [];

  // 선행 노드 ID -> 해금되는 히든 노드 목록 사전 색인 (예: Oracle의 The Unseen Path)
  const hiddenByPrereq = new Map<number, TreeLayoutNode[]>();
  for (const node of layout.nodes) {
    const prereqs = passivePrerequisites(node);
    if (prereqs.length === 0) continue;
    for (const reqId of prereqs) {
      const list = hiddenByPrereq.get(reqId);
      if (list) list.push(node);
      else hiddenByPrereq.set(reqId, [node]);
    }
  }

  // 어센던시 이름별로 원본 노드를 한 번만 그룹핑해 O(N)으로 빠르게 구축한다.
  const nodesByAscKey = new Map<string, TreeLayoutNode[]>();
  for (const node of layout.nodes) {
    if (!node.ascendancy || node.type === "OnlyImage") continue;
    const bucket = nodesByAscKey.get(node.ascendancy);
    if (bucket) bucket.push(node);
    else nodesByAscKey.set(node.ascendancy, [node]);
  }

  const buildAscEntry = (
    asc: { name: string; internalName: string },
    className: string | null,
    isSecondary: boolean,
  ): AscendancyEntry => {
    const backdrop = findBackdrop(backdrops, asc.name, asc.internalName);
    const replacedAscendancy = layout.game === "poe2" ? backdrop?.replace ?? null : null;

    const candidateKeys = new Set<string>([asc.name, asc.internalName]);
    if (replacedAscendancy) candidateKeys.add(replacedAscendancy);

    const seenIds = new Set<number>();
    const nodes: TreeLayoutNode[] = [];
    for (const key of candidateKeys) {
      const list = nodesByAscKey.get(key);
      if (!list) continue;
      for (const rawNode of list) {
        if (seenIds.has(rawNode.id)) continue;
        seenIds.add(rawNode.id);
        const resolved =
          layout.game === "poe2"
            ? resolveSwitchableNode(rawNode, className, asc.name, asc.internalName)
            : rawNode;
        nodes.push(resolved);
      }
    }

    const nodeById = new Map<number, TreeLayoutNode>(nodes.map((n) => [n.id, n]));
    const edges = buildAscendancyEdges(nodes, nodeById);
    const startNode = nodes.find(isAscStartNode) ?? null;
    // 트리에 연결되지 않은 독립 전직 노드(예: PoE 1 금지된 화염·살점 전용 7종)를 분리해
    // 캔버스 카메라가 먼 좌표로 밀려 메달이 작아지는 현상을 방지한다.
    const connectedNodes = nodes.filter(
      (n) => isAscStartNode(n) || n.linked.some((targetId) => nodeById.has(targetId)),
    );
    const connectedIdSet = new Set(connectedNodes.map((n) => n.id));
    const detachedNodes = nodes.filter((n) => !connectedIdSet.has(n.id));
    const bounds = computeAscendancyBounds(layout.game, backdrop, nodes);
    const treeBounds = computeAscendancyBounds(
      layout.game,
      backdrop,
      connectedNodes.length > 0 ? connectedNodes : nodes,
    );

    const notables: TreeLayoutNode[] = [];
    const smallNodes: TreeLayoutNode[] = [];
    let variantNodeCount = 0;
    let freeNodeCount = 0;
    const unlocksHiddenByNodeId = new Map<number, TreeLayoutNode[]>();

    for (const n of nodes) {
      const hidden = hiddenByPrereq.get(n.id);
      if (hidden && hidden.length > 0) {
        unlocksHiddenByNodeId.set(n.id, hidden);
      }
      if (isAscStartNode(n)) continue;
      if (n.variantOptions?.length) variantNodeCount += 1;
      if (n.isFreeAllocate) freeNodeCount += 1;
      if (isMajorAscNode(n)) notables.push(n);
      else smallNodes.push(n);
    }

    // 조건부 분기 노드(variantRequirement)가 매달린 선택형 노드를 추출한다 (예: Master at Arms의 Lessons in War).
    const reqNodeIds = new Set<number>();
    for (const n of nodes) {
      if (n.variantRequirement?.effectId != null) {
        reqNodeIds.add(n.variantRequirement.nodeId);
      }
    }
    const variantSelectors: AscendancyVariantSelector[] = [];
    for (const reqId of reqNodeIds) {
      const parent = nodeById.get(reqId);
      if (!parent?.variantOptions?.length) continue;
      variantSelectors.push({
        nodeId: parent.id,
        nodeName: parent.name,
        options: parent.variantOptions.map((opt) => ({
          effectId: opt.effectId,
          name: opt.name,
        })),
      });
    }

    return {
      slug: toClassSlug(asc.name),
      name: asc.name,
      internalName: asc.internalName,
      className,
      isSecondary,
      replacedAscendancy,
      backdrop,
      nodes,
      nodeById,
      edges,
      bounds,
      treeBounds,
      detachedNodes,
      startNode,
      notables: sortAscNodes(notables, startNode, bounds.cx, bounds.cy),
      smallNodes: sortAscNodes(smallNodes, startNode, bounds.cx, bounds.cy),
      variantNodeCount,
      freeNodeCount,
      grantedSkills: extractGrantedSkills(layout.game, nodes, skills),
      variantSelectors,
      unlocksHiddenByNodeId,
    };
  };

  const rawClasses = layout.characterClasses?.classes ?? [];
  const sortedClasses = sortClassesClockwise(layout.game, rawClasses) as typeof rawClasses;

  const classes: BaseClassEntry[] = [];
  const allAscendancies: AscendancyEntry[] = [];
  const bySlug = new Map<string, AscendancyEntry>();
  const classBySlug = new Map<string, BaseClassEntry>();

  for (const cls of sortedClasses) {
    if (!cls || !("ascendancies" in cls) || !Array.isArray(cls.ascendancies)) continue;
    const ascEntries = cls.ascendancies.map((asc) => buildAscEntry(asc, cls.name, false));
    const entry: BaseClassEntry = {
      slug: toClassSlug(cls.name),
      name: cls.name,
      attributes: getClassAttributes(cls.name),
      accentRgb: getClassAccentRgb(cls.name),
      emblemUrl: getClassEmblem(layout.game, cls.name),
      ascendancies: ascEntries,
    };
    classes.push(entry);
    classBySlug.set(entry.slug, entry);
    for (const a of ascEntries) {
      allAscendancies.push(a);
      bySlug.set(a.slug, a);
    }
  }

  const secondaryAscendancies = (layout.characterClasses?.secondaryAscendancies ?? []).map((asc) => {
    const entry = buildAscEntry(asc, null, true);
    allAscendancies.push(entry);
    bySlug.set(entry.slug, entry);
    return entry;
  });

  return {
    game: layout.game,
    treeVersion: layout.treeVersion,
    classes,
    secondaryAscendancies,
    allAscendancies,
    bySlug,
    classBySlug,
  };
}

/**
 * 선택된 조건부 분기(variantSelections: nodeId -> effectId | null)에 따라
 * 같은 좌표에 겹치지 않는 가시 노드·연결선·주요/소형 목록을 반환한다.
 * 미선택(null/미지정) 상태에서는 인게임과 동일하게 자리표시 노드(effectId == null)만 표시한다.
 */
export function getVisibleAscendancyView(
  ascendancy: AscendancyEntry,
  variantSelections?: Readonly<Record<number, number | null | undefined>>,
): {
  nodes: TreeLayoutNode[];
  edges: AscendancyEdge[];
  notables: TreeLayoutNode[];
  smallNodes: TreeLayoutNode[];
} {
  const isNodeVisible = (n: TreeLayoutNode): boolean => {
    const req = n.variantRequirement;
    if (!req) return true;
    const activeEffect = variantSelections?.[req.nodeId] ?? null;
    return (req.effectId ?? null) === activeEffect;
  };

  if (ascendancy.variantSelectors.length === 0) {
    return {
      nodes: ascendancy.nodes,
      edges: ascendancy.edges,
      notables: ascendancy.notables,
      smallNodes: ascendancy.smallNodes,
    };
  }

  const nodes = ascendancy.nodes.filter(isNodeVisible);
  const visibleIds = new Set(nodes.map((n) => n.id));
  const edges = ascendancy.edges.filter((e) => visibleIds.has(e.a.id) && visibleIds.has(e.b.id));
  const notables = ascendancy.notables.filter((n) => visibleIds.has(n.id));
  const smallNodes = ascendancy.smallNodes.filter((n) => visibleIds.has(n.id));
  return { nodes, edges, notables, smallNodes };
}

/**
 * URL 세그먼트(id)에서 표시할 어센던시를 찾는다.
 * - 어센던시 슬러그 정확 일치 우선
 * - 기본 직업 슬러그(예: witch) 입력 시 해당 직업의 첫 번째 어센던시로 자동 연결
 * - 미지정(목록 진입) 시 첫 번째 직업의 첫 번째 어센던시 반환
 * - 특수문자만 입력되어 슬러그가 비어 버린 경우(예: "---")는 notFound 처리한다.
 */
export function resolveSelectedAscendancy(
  catalog: ClassDbCatalog,
  slug?: string,
): { ascendancy: AscendancyEntry | null; notFound: boolean; resolvedFromClass: boolean } {
  const raw = slug?.trim() ?? "";
  if (!raw) {
    const first = catalog.classes[0]?.ascendancies[0] ?? catalog.allAscendancies[0] ?? null;
    return { ascendancy: first, notFound: false, resolvedFromClass: false };
  }
  const clean = toClassSlug(raw);
  if (!clean) {
    return { ascendancy: null, notFound: true, resolvedFromClass: false };
  }
  const direct = catalog.bySlug.get(clean);
  if (direct) return { ascendancy: direct, notFound: false, resolvedFromClass: false };

  const baseCls = catalog.classBySlug.get(clean);
  if (baseCls && baseCls.ascendancies.length > 0) {
    return { ascendancy: baseCls.ascendancies[0], notFound: false, resolvedFromClass: true };
  }

  return { ascendancy: null, notFound: true, resolvedFromClass: false };
}
