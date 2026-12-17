/**
 * Predicts what Path of Building does with one passive-tree click, so the tree answers at once
 * while the server confirms the clicks in one batch (`POST /api/sessions/{sid}/tree/batch`).
 *
 * The rules follow PoB2's Classes/PassiveSpec.lua: BuildNodePathsToRootNodes (the shortest path to
 * a click), GetAllocationPath and GetEffectiveAllocationPath (weapon-set paths and promotion),
 * AllocNode, DeallocNode, CountAllocNodes and the pruning of unconnected nodes in
 * BuildAllDependsAndPaths, with the server's own checks from engine/lua/passive_click.lua.
 *
 * PoB queues its path roots in Lua hash order, which a browser cannot reproduce, so when a click
 * has more than one shortest path every node of those paths is reported as uncertain. A click this
 * module cannot predict is refused with a reason, and the caller lets the server decide it alone.
 * Every server response replaces the prediction.
 */
import type {
  BuildState,
  SlotEntry,
  TreeBatchOp,
  TreeLayout,
  TreeLayoutNode,
  WeaponSetAllocMode,
  WeaponSetNumber,
} from "./types";
import {
  isAttributeChoiceOpen,
  isAttributeOptionUnlocked,
  isFreeWeaponMastery,
  isPassiveUnlocked,
  isWeaponMasteryLocked,
  MANIFOLD_MASTER_NODE_ID,
} from "./passiveNodeUnlock.ts";

export type WeaponSetMode = WeaponSetAllocMode;

type TreeState = BuildState["tree"];
type AttributeChoice = NonNullable<TreeState["attributeChoices"]>[string];
type VariantChoice = NonNullable<TreeState["variantChoices"]>[string];

/** The passive graph of one tree layout. It does not change while a session keeps its tree. */
export interface TreeGraph {
  readonly nodes: ReadonlyMap<number, TreeLayoutNode>;
  readonly links: ReadonlyMap<number, readonly number[]>;
  /** Bloodline names and internal IDs. Their nodes take both ascendancy and bloodline points. */
  readonly secondaryAscendancies: ReadonlySet<string>;
}

/** What equipped items change in the tree, read from the server's slot list. */
export interface TreeItemEffects {
  /** Nodes an item allocates for free (PoB's isGrantedPassive + isFreeAllocate). */
  readonly grantedNodeIds: ReadonlySet<number>;
  /** Intuitive Leap–like jewels: nodes in their radius are allocated alone while the socket is. */
  readonly leapRadii: ReadonlyArray<{ socketId: number; nodeIds: ReadonlySet<number> }>;
}

/** A predicted tree: the server's tree with some clicks applied on top. */
export interface TreePrediction {
  readonly allocated: ReadonlySet<number>;
  /** Weapon set of each node allocated to one (PoB allocMode 1, 2, or 3); others are normal. */
  readonly weaponSets: ReadonlyMap<number, WeaponSetNumber>;
  readonly attributeChoices: Readonly<Record<string, AttributeChoice>>;
  readonly variantChoices: Readonly<Record<string, VariantChoice>>;
  readonly masterySelections: Readonly<Record<string, number>>;
  /** PoB's spec.attributeIndex: the attribute that path attribute nodes take (null = Strength). */
  readonly attributeIndex: number | null;
  /** Nodes whose state may differ on the server because PoB could pick another equal path. */
  readonly uncertain: ReadonlySet<number>;
  /**
   * Allocated nodes of the server's tree that these rules cannot connect to a start (an alternate
   * class start, a jewel radius the slot list does not describe, nodes the layout does not draw).
   * PoB keeps them, so a prediction never prunes them; only a click on one removes it.
   */
  readonly held: ReadonlySet<number>;
}

export type UnpredictableReason =
  | "unknown_node"
  | "start_node"
  | "mastery"
  | "variant"
  | "granted_node"
  | "not_allocated"
  | "already_allocated"
  | "weapon_set_switch"
  | "weapon_set_forbidden"
  | "weapon_set_locked"
  | "dormant_conflict"
  | "unreachable"
  | "point_limit"
  | "attribute_locked";

export type OpPrediction =
  | {
      ok: true;
      prediction: TreePrediction;
      /** The clicked node, and for an allocation its path and the allocated node it starts from. */
      touched: readonly number[];
    }
  | { ok: false; reason: UnpredictableReason };

const START_TYPES = new Set(["ClassStart", "AscendClassStart"]);

const isStart = (node: TreeLayoutNode) => START_TYPES.has(node.type);

const isGlobalNode = (node: TreeLayoutNode) =>
  node.type === "Keystone" || node.type === "Socket" || node.containsJewelSocket === true;

export function buildTreeGraph(layout: TreeLayout): TreeGraph {
  const nodes = new Map<number, TreeLayoutNode>();
  // 배경 문양에는 클릭이나 경로가 없으므로 양방향 그래프에서 제외한다.
  for (const node of layout.nodes) if (node.type !== "OnlyImage") nodes.set(node.id, node);
  const sets = new Map<number, Set<number>>();
  const linkSet = (id: number) => {
    let set = sets.get(id);
    if (!set) sets.set(id, (set = new Set<number>()));
    return set;
  };
  // PoB links both ways; keep that even if one side of a pair is missing in the layout.
  for (const node of nodes.values()) {
    for (const other of node.linked) {
      if (other === node.id || !nodes.has(other)) continue;
      linkSet(node.id).add(other);
      linkSet(other).add(node.id);
    }
  }
  const links = new Map<number, readonly number[]>();
  for (const [id, set] of sets) links.set(id, [...set].sort((a, b) => a - b));
  const secondaryAscendancies = new Set<string>();
  for (const asc of layout.characterClasses?.secondaryAscendancies ?? []) {
    secondaryAscendancies.add(asc.internalName);
    secondaryAscendancies.add(asc.name);
  }
  for (const asc of layout.ascendancies ?? []) {
    if (asc.isSecondary) secondaryAscendancies.add(asc.name);
  }
  return { nodes, links, secondaryAscendancies };
}

export function readTreeItemEffects(slots: readonly SlotEntry[] | undefined): TreeItemEffects {
  const grantedNodeIds = new Set<number>();
  const leapRadii: Array<{ socketId: number; nodeIds: ReadonlySet<number> }> = [];
  for (const slot of slots ?? []) {
    const item = slot.item;
    if (!item) continue;
    if (slot.active) for (const id of item.grantedNodeIds ?? []) grantedNodeIds.add(id);
    // A radius only carries allocatableNodeIds while the jewel applies (socket allocated).
    const radii = item.jewelRadii ?? (item.jewelRadius ? [item.jewelRadius] : []);
    for (const radius of radii) {
      if (!radius.active || !radius.allocatableNodeIds?.length || slot.nodeId === undefined) continue;
      leapRadii.push({ socketId: slot.nodeId, nodeIds: new Set(radius.allocatableNodeIds) });
    }
  }
  return { grantedNodeIds, leapRadii };
}

function treeFromState(tree: TreeState, attributeIndex: number | null): TreePrediction {
  const weaponSets = new Map<number, WeaponSetNumber>();
  for (const [id, set] of Object.entries(tree.weaponSets ?? {})) {
    if (set === 1 || set === 2 || set === 3) weaponSets.set(Number(id), set);
  }
  return {
    allocated: new Set(tree.allocatedIds),
    weaponSets,
    attributeChoices: { ...(tree.attributeChoices ?? {}) },
    variantChoices: { ...(tree.variantChoices ?? {}) },
    masterySelections: { ...(tree.masterySelections ?? {}) },
    attributeIndex,
    uncertain: new Set<number>(),
    held: new Set<number>(),
  };
}

/**
 * The server's tree as a starting point for predictions. `attributeIndex` is the attribute the
 * server last gave path attribute nodes, when known (PoB keeps it between clicks).
 */
export function predictionFromState(
  graph: TreeGraph,
  items: TreeItemEffects,
  tree: TreeState,
  attributeIndex: number | null = null,
): TreePrediction {
  const start = treeFromState(tree, attributeIndex);
  const held = new Set(unsupportedNodes(new Work(graph, items, start), true));
  return { ...start, held };
}

// ---------------------------------------------------------------------------------------------
// Working copy of a prediction while one click is applied.

class Work {
  readonly graph: TreeGraph;
  readonly items: TreeItemEffects;
  readonly allocated: Set<number>;
  readonly weaponSets: Map<number, WeaponSetNumber>;
  readonly attributeChoices: Record<string, AttributeChoice>;
  readonly variantChoices: Record<string, VariantChoice>;
  readonly masterySelections: Record<string, number>;
  attributeIndex: number | null;
  readonly uncertain: Set<number>;
  readonly held: ReadonlySet<number>;

  constructor(graph: TreeGraph, items: TreeItemEffects, from: TreePrediction) {
    this.graph = graph;
    this.items = items;
    this.allocated = new Set(from.allocated);
    this.weaponSets = new Map(from.weaponSets);
    this.attributeChoices = { ...from.attributeChoices };
    this.variantChoices = { ...from.variantChoices };
    this.masterySelections = { ...from.masterySelections };
    this.attributeIndex = from.attributeIndex;
    this.uncertain = new Set(from.uncertain);
    this.held = from.held;
  }

  node(id: number): TreeLayoutNode | undefined {
    return this.graph.nodes.get(id);
  }

  links(id: number): readonly number[] {
    return this.graph.links.get(id) ?? [];
  }

  isAllocated(id: number): boolean {
    return this.allocated.has(id);
  }

  mode(id: number): WeaponSetMode {
    return this.weaponSets.get(id) ?? 0;
  }

  /** PassiveSpec:CanPathThroughAllocMode */
  canPathThrough(allocMode: WeaponSetMode, id: number): boolean {
    const nodeMode = this.mode(id);
    return nodeMode === 0 || (allocMode > 0 && nodeMode === allocMode);
  }

  unlockMet(node: TreeLayoutNode): boolean {
    return isPassiveUnlocked(node, this.allocated);
  }

  isUnallocatedGlobal(node: TreeLayoutNode): boolean {
    return !this.allocated.has(node.id) && isGlobalNode(node);
  }

  /** Nodes in the radius of an Intuitive Leap–like jewel whose socket is allocated. */
  leapNodes(): Set<number> {
    const out = new Set<number>();
    for (const radius of this.items.leapRadii) {
      if (!this.allocated.has(radius.socketId)) continue;
      for (const id of radius.nodeIds) out.add(id);
    }
    return out;
  }

  setAllocated(id: number, mode: WeaponSetMode): void {
    this.allocated.add(id);
    if (mode === 0) this.weaponSets.delete(id);
    else this.weaponSets.set(id, mode);
  }

  remove(id: number): void {
    this.allocated.delete(id);
    this.weaponSets.delete(id);
    delete this.attributeChoices[String(id)];
    delete this.variantChoices[String(id)];
    delete this.masterySelections[String(id)];
  }

  /** PassiveSpec:SwitchAttributeNode as seen in the server's attributeChoices. */
  setAttribute(node: TreeLayoutNode, index: number): void {
    const option = node.attributeOptions?.find((opt) => opt.index === index);
    if (!option) return;
    this.attributeChoices[String(node.id)] = {
      name: option.name,
      icon: option.icon ?? null,
      stats: [...option.stats],
    };
  }

  /** 선택이 없는 할당된 속성 노드: 서버는 기본 노드 자체(예: Attribute, "+5 to any Attribute")를 보낸다. */
  setBaseAttribute(node: TreeLayoutNode): void {
    this.attributeChoices[String(node.id)] = {
      name: node.name,
      icon: node.icon ?? null,
      stats: [...node.stats],
    };
  }

  /**
   * PassiveSpec:BuildAllDependsAndPaths는 해금 노드가 빠져 잠긴 선택지가 된 속성 노드의 선택을 지우고
   * 기본 노드로 되돌린다. 레이아웃에서 선택지를 찾지 못하면 판단 근거가 없어 그대로 둔다.
   */
  revertLockedAttributeChoices(): void {
    for (const [key, choice] of Object.entries(this.attributeChoices)) {
      const node = this.node(Number(key));
      const option = node?.attributeOptions?.find((opt) => opt.name === choice.name);
      if (node && option && !isAttributeOptionUnlocked(option, this.allocated)) this.setBaseAttribute(node);
    }
  }

  freeze(): TreePrediction {
    return {
      allocated: this.allocated,
      weaponSets: this.weaponSets,
      attributeChoices: this.attributeChoices,
      variantChoices: this.variantChoices,
      masterySelections: this.masterySelections,
      attributeIndex: this.attributeIndex,
      uncertain: this.uncertain,
      held: this.held,
    };
  }
}

// ---------------------------------------------------------------------------------------------
// Connections: BuildAllDependsAndPaths keeps an allocated node only when FindStartFromNode finds a
// class or ascendancy start through allocated nodes, or when a jewel supports it.

/**
 * Nodes that reach a start through allocated nodes usable in `mode`, by FindStartFromNode's rules:
 * a mastery cannot be passed through, and a step from an ascendancy node to a node outside every
 * ascendancy does not count.
 */
function nodesReachingStart(work: Work, mode: WeaponSetMode, starts: readonly number[]): Set<number> {
  const good = new Set<number>();
  const queue: number[] = [];
  // `from` steps to `to` on its way to a start.
  const canStep = (from: TreeLayoutNode, to: TreeLayoutNode) =>
    !(from.ascendancy && !to.ascendancy);
  const consider = (fromId: number, toNode: TreeLayoutNode) => {
    if (good.has(fromId) || !work.isAllocated(fromId) || !work.canPathThrough(mode, fromId)) return;
    const from = work.node(fromId);
    if (!from || !work.unlockMet(from) || isStart(from) || from.type === "Mastery" || !canStep(from, toNode)) return;
    good.add(fromId);
    queue.push(fromId);
  };
  for (const startId of starts) {
    const start = work.node(startId);
    if (!start || !work.unlockMet(start)) continue;
    for (const id of work.links(startId)) consider(id, start);
  }
  for (let i = 0; i < queue.length; i++) {
    const to = work.node(queue[i])!;
    for (const id of work.links(to.id)) consider(id, to);
  }
  return good;
}

function connectedNodes(work: Work): Set<number> {
  const starts: number[] = [];
  for (const id of work.allocated) {
    const node = work.node(id);
    if (node && isStart(node)) starts.push(id);
  }
  const reach = new Map<WeaponSetMode, Set<number>>();
  const reaching = (mode: WeaponSetMode) => {
    let set = reach.get(mode);
    if (!set) reach.set(mode, (set = nodesReachingStart(work, mode, starts)));
    return set;
  };
  const connected = new Set<number>();
  for (const id of work.allocated) {
    const node = work.node(id);
    if (!node || !work.unlockMet(node)) continue;
    if (isStart(node) || work.items.grantedNodeIds.has(id)) {
      connected.add(id);
      continue;
    }
    // The node itself is where the search starts: no mastery or ascendancy rule for this step.
    const mode = work.mode(id);
    const good = reaching(mode);
    for (const otherId of work.links(id)) {
      if (!work.isAllocated(otherId) || !work.canPathThrough(mode, otherId)) continue;
      const other = work.node(otherId);
      if (other && (isStart(other) || good.has(otherId))) {
        connected.add(id);
        break;
      }
    }
  }
  return connected;
}

/**
 * Allocated nodes PoB would drop: an unmet unlock constraint, or no connection to a start while no
 * Intuitive Leap–like jewel holds them. Held nodes are left alone.
 */
function unsupportedNodes(work: Work, bothKinds = false): number[] {
  const out = new Set<number>();
  for (const id of work.allocated) {
    const node = work.node(id);
    if (node && !work.unlockMet(node) && !work.held.has(id)) out.add(id);
  }
  // Removing a locked node can disconnect others, so prune it first and look again.
  if (out.size > 0 && !bothKinds) return [...out];
  const connected = connectedNodes(work);
  const leap = work.leapNodes();
  for (const id of work.allocated) {
    if (!connected.has(id) && !leap.has(id) && !work.held.has(id)) out.add(id);
  }
  return [...out];
}

/** Removes what BuildAllDependsAndPaths removes after a click, until nothing else goes. */
function pruneUnconnected(work: Work): Set<number> {
  const removed = new Set<number>();
  for (let drop = unsupportedNodes(work); drop.length > 0; drop = unsupportedNodes(work)) {
    for (const id of drop) {
      work.remove(id);
      removed.add(id);
    }
  }
  return removed;
}

// ---------------------------------------------------------------------------------------------
// Paths.

interface PathResult {
  /** Nodes to allocate, the clicked node first, as PoB's node.path lists them. */
  path: number[];
  root: number;
  /** Every node on some shortest path when PoB could choose another one, else empty. */
  alternatives: Set<number>;
  /** Allocated nodes a shortest path can start from. */
  candidateRoots: Set<number>;
}

/** Nodes on any shortest path to `target`, walking back over valid steps, and their roots. */
function shortestPathNodes(
  target: number,
  dist: ReadonlyMap<number, number>,
  parentsOf: (id: number) => number[],
): { nodes: Set<number>; roots: Set<number> } {
  const nodes = new Set<number>([target]);
  const roots = new Set<number>();
  const stack = [target];
  while (stack.length) {
    const id = stack.pop()!;
    for (const parent of parentsOf(id)) {
      if (dist.get(parent) === 0) {
        roots.add(parent);
      } else if (!nodes.has(parent)) {
        nodes.add(parent);
        stack.push(parent);
      }
    }
  }
  return { nodes, roots };
}

function pathResult(path: number[], root: number, all: { nodes: Set<number>; roots: Set<number> }): PathResult {
  return {
    path,
    root,
    alternatives: all.nodes.size > path.length ? all.nodes : new Set(),
    candidateRoots: all.roots.size > 0 ? all.roots : new Set([root]),
  };
}

/** PassiveSpec:BuildNodePathsToRootNodes, a multi-source 0-1 BFS, then node.path of `target`. */
function defaultPath(work: Work, target: number, leap: ReadonlySet<number>): PathResult | null {
  const UNREACHED = 1000;
  const dist = new Map<number, number>();
  const parent = new Map<number, number>();
  const root = new Map<number, number>();
  const connected = connectedNodes(work);
  const roots = [...work.allocated]
    .filter((id) => !leap.has(id) || connected.has(id))
    .sort((a, b) => a - b);
  const deque: number[] = [];
  let head = 0;
  for (const id of roots) {
    dist.set(id, 0);
    root.set(id, id);
    deque.push(id);
  }
  const distOf = (id: number) => dist.get(id) ?? UNREACHED;
  const canStep = (from: TreeLayoutNode, to: TreeLayoutNode, fromDist: number) =>
    from.type !== "Mastery" &&
    !isStart(to) &&
    (!work.isAllocated(to.id) || work.canPathThrough(work.mode(from.id), to.id)) &&
    (from.ascendancy === to.ascendancy || (fromDist === 0 && !to.ascendancy)) &&
    work.unlockMet(to);
  while (head < deque.length) {
    const nodeId = deque[head++];
    const node = work.node(nodeId);
    if (!node || !work.unlockMet(node)) continue;
    const nodeDist = distOf(nodeId);
    const nodeRootMode = work.mode(root.get(nodeId)!);
    for (const otherId of work.links(nodeId)) {
      const other = work.node(otherId);
      if (!other) continue;
      const weight = work.isAllocated(otherId) ? 0 : 1;
      const via = nodeDist + weight;
      const otherDist = distOf(otherId);
      const otherRoot = root.get(otherId);
      const preferNormalRoot =
        via === otherDist && nodeRootMode === 0 && otherRoot !== undefined && work.mode(otherRoot) !== 0;
      if ((via < otherDist || preferNormalRoot) && canStep(node, other, nodeDist)) {
        if (weight === 0) {
          // PoB pushes a free node to the front of its deque.
          deque.splice(head, 0, otherId);
        } else {
          deque.push(otherId);
        }
        dist.set(otherId, via);
        parent.set(otherId, nodeId);
        root.set(otherId, root.get(nodeId)!);
      }
    }
  }
  if (!parent.has(target)) return null;
  const path: number[] = [];
  let cur = target;
  while (parent.has(cur)) {
    path.push(cur);
    cur = parent.get(cur)!;
  }
  const parentsOf = (id: number) => {
    const node = work.node(id)!;
    const want = distOf(id) - (work.isAllocated(id) ? 0 : 1);
    return work.links(id).filter((pid) => {
      const p = work.node(pid);
      return p !== undefined && distOf(pid) === want && work.unlockMet(p) && canStep(p, node, distOf(pid));
    });
  };
  return pathResult(path, root.get(target)!, shortestPathNodes(target, dist, parentsOf));
}

/** PassiveSpec:GetAllocationPath, a BFS from roots usable in `allocMode`. */
function allocationPath(
  work: Work,
  target: number,
  allocMode: WeaponSetMode,
  allocatedOnly: boolean,
  skipRoot: number | null,
): PathResult | null {
  const dist = new Map<number, number>();
  const prev = new Map<number, number>();
  const queue: number[] = [];
  for (const id of [...work.allocated].sort((a, b) => a - b)) {
    if (id !== skipRoot && work.canPathThrough(allocatedOnly ? 0 : allocMode, id)) {
      dist.set(id, 0);
      queue.push(id);
    }
  }
  const canVisit = (other: TreeLayoutNode) => {
    if (allocatedOnly) {
      return (
        work.isAllocated(other.id) &&
        work.canPathThrough(allocMode, other.id) &&
        (work.mode(other.id) > 0 || !isStart(other))
      );
    }
    return (
      (!work.isAllocated(other.id) || work.canPathThrough(allocMode, other.id)) &&
      !(allocMode > 0 && work.isUnallocatedGlobal(other))
    );
  };
  const canStep = (from: TreeLayoutNode, to: TreeLayoutNode, fromIsRoot: boolean) =>
    work.unlockMet(to) &&
    canVisit(to) &&
    from.type !== "Mastery" &&
    !isStart(to) &&
    (from.ascendancy === to.ascendancy || (fromIsRoot && !to.ascendancy));
  for (let i = 0; i < queue.length; i++) {
    const nodeId = queue[i];
    const node = work.node(nodeId);
    if (!node || !work.unlockMet(node)) continue;
    if (nodeId === target) {
      const path: number[] = [];
      let cur = target;
      while (prev.has(cur)) {
        path.push(cur);
        cur = prev.get(cur)!;
      }
      const parentsOf = (id: number) => {
        const node = work.node(id)!;
        const want = dist.get(id)! - 1;
        return work.links(id).filter((pid) => {
          const p = work.node(pid);
          return p !== undefined && dist.get(pid) === want && work.unlockMet(p) && canStep(p, node, !prev.has(pid));
        });
      };
      return pathResult(path, cur, shortestPathNodes(target, dist, parentsOf));
    }
    for (const otherId of work.links(nodeId)) {
      const other = work.node(otherId);
      if (!other || dist.has(otherId) || !canStep(node, other, !prev.has(nodeId))) continue;
      dist.set(otherId, dist.get(nodeId)! + 1);
      prev.set(otherId, nodeId);
      queue.push(otherId);
    }
  }
  return null;
}

/** PassiveSpec:GetEffectiveAllocationPath for a click in `allocMode`. */
function effectivePath(
  work: Work,
  target: TreeLayoutNode,
  allocMode: WeaponSetMode,
  leap: ReadonlySet<number>,
): PathResult | null {
  const base = defaultPath(work, target.id, leap);
  if (!base) return null;
  if (leap.has(target.id)) {
    return { path: [target.id], root: base.root, alternatives: new Set(), candidateRoots: new Set([base.root]) };
  }
  // PoB prefers a normal root on a tie; between weapon-set roots its choice is not reproducible.
  const tiedSetRoots = [...base.candidateRoots].filter((id) => work.mode(id) !== 0);
  const normalTie = tiedSetRoots.length < base.candidateRoots.size;
  if (allocMode > 0) {
    const crossesGlobal = (path: readonly number[]) =>
      path.some((id) => {
        const node = work.node(id);
        return node !== undefined && work.isUnallocatedGlobal(node);
      });
    const needsOwnPath = (rootId: number) => {
      const mode = work.mode(rootId);
      return (mode !== 0 && mode !== allocMode) || crossesGlobal(base.path);
    };
    const chosen = needsOwnPath(base.root) ? allocationPath(work, target.id, allocMode, false, null) : base;
    if (!chosen) return null;
    // Another tied root could have sent PoB down the other branch of this choice.
    if (!normalTie && tiedSetRoots.some((id) => needsOwnPath(id) !== needsOwnPath(base.root))) {
      const other = chosen === base ? allocationPath(work, target.id, allocMode, false, null) : base;
      const alternatives = new Set([...chosen.path, ...chosen.alternatives, ...base.alternatives, ...base.path]);
      for (const id of other?.path ?? []) alternatives.add(id);
      return { ...chosen, alternatives };
    }
    return chosen;
  }
  const rootMode = work.mode(base.root);
  if (rootMode !== 0 && work.isAllocated(base.root)) {
    // A normal click through a weapon-set branch promotes that branch back to normal.
    const branchOf = (rootId: number) =>
      allocationPath(work, rootId, work.mode(rootId), true, rootId)?.path ?? [rootId];
    const rootPath = allocationPath(work, base.root, rootMode, true, base.root);
    const path = [...base.path];
    for (const id of rootPath?.path ?? [base.root]) if (!path.includes(id)) path.push(id);
    const alternatives = new Set([...base.alternatives, ...(rootPath?.alternatives ?? [])]);
    if (tiedSetRoots.length > 1) {
      // Which weapon-set branch PoB promotes depends on its tie: any of them may change set.
      for (const id of [...base.path, ...base.alternatives]) alternatives.add(id);
      for (const rootId of tiedSetRoots) for (const id of branchOf(rootId)) alternatives.add(id);
    }
    return { path, root: rootPath?.root ?? base.root, alternatives, candidateRoots: base.candidateRoots };
  }
  return base;
}

// ---------------------------------------------------------------------------------------------
// Points: CountAllocNodes and passives.lua M.points, as changes from the server's counts.

interface PointCounts {
  used: number;
  ascendancy: number;
  secondary: number;
  sockets: number;
  ws1: number;
  ws2: number;
  ws3: number;
}

function nodePoints(graph: TreeGraph, items: TreeItemEffects, id: number, mode: WeaponSetMode): PointCounts {
  const counts: PointCounts = { used: 0, ascendancy: 0, secondary: 0, sockets: 0, ws1: 0, ws2: 0, ws3: 0 };
  const node = graph.nodes.get(id);
  if (!node) return counts;
  const countsForPoints =
    !isStart(node) && !node.isFreeAllocate && !node.isMultipleChoiceOption && !items.grantedNodeIds.has(id);
  if (countsForPoints) {
    if (node.ascendancy) {
      counts.ascendancy = 1;
      if (graph.secondaryAscendancies.has(node.ascendancy)) counts.secondary = 1;
    } else {
      counts.used = 1;
    }
    if (node.type === "Socket") counts.sockets = 1;
    // 무료 할당 노드(무기 숙련 등)와 시작 노드는 무기 세트 포인트 사용량에서도 제외한다.
    if (mode === 1) counts.ws1 = 1;
    if (mode === 2) counts.ws2 = 1;
    if (mode === 3) counts.ws3 = 1;
  }
  return counts;
}

function addCounts(into: PointCounts, from: PointCounts, sign: 1 | -1): void {
  into.used += sign * from.used;
  into.ascendancy += sign * from.ascendancy;
  into.secondary += sign * from.secondary;
  into.sockets += sign * from.sockets;
  into.ws1 += sign * from.ws1;
  into.ws2 += sign * from.ws2;
  into.ws3 += sign * from.ws3;
}

function countChange(
  graph: TreeGraph,
  items: TreeItemEffects,
  before: TreePrediction,
  after: TreePrediction,
): PointCounts {
  const change: PointCounts = { used: 0, ascendancy: 0, secondary: 0, sockets: 0, ws1: 0, ws2: 0, ws3: 0 };
  const modeIn = (p: TreePrediction, id: number): WeaponSetMode => p.weaponSets.get(id) ?? 0;
  for (const id of before.allocated) {
    const was = nodePoints(graph, items, id, modeIn(before, id));
    if (!after.allocated.has(id)) {
      addCounts(change, was, -1);
    } else if (modeIn(before, id) !== modeIn(after, id)) {
      addCounts(change, was, -1);
      addCounts(change, nodePoints(graph, items, id, modeIn(after, id)), 1);
    }
  }
  for (const id of after.allocated) {
    if (!before.allocated.has(id)) addCounts(change, nodePoints(graph, items, id, modeIn(after, id)), 1);
  }
  return change;
}

/** The server's point counts with the predicted changes applied. */
export function predictPoints(
  graph: TreeGraph,
  items: TreeItemEffects,
  serverTree: TreeState,
  prediction: TreePrediction,
): Record<string, number> {
  const base = serverTree.points;
  const change = countChange(graph, items, treeFromState(serverTree, null), prediction);
  const next: Record<string, number> = { ...base };
  const num = (key: string) => (typeof base[key] === "number" ? base[key] : 0);
  next.ascendancyUsed = num("ascendancyUsed") + change.ascendancy;
  if (typeof base.secondaryAscendancyUsed === "number") {
    next.secondaryAscendancyUsed = base.secondaryAscendancyUsed + change.secondary;
  }
  if (typeof base.jewelSockets === "number") next.jewelSockets = base.jewelSockets + change.sockets;
  if (typeof base.weaponSet1Used === "number" && typeof base.weaponSet2Used === "number") {
    // PoE2: 무기 세트 I/II/(III) 포인트는 공유 풀이므로 max(ws1, ws2, ws3)만 소비 패시브에 반영한다.
    const ws1 = base.weaponSet1Used;
    const ws2 = base.weaponSet2Used;
    const ws3 = typeof base.weaponSet3Used === "number" ? base.weaponSet3Used : 0;
    const baseShared = ws1 + ws2 + ws3 - Math.max(ws1, ws2, ws3);
    const raw = num("used") + baseShared + change.used;
    const nextWs1 = ws1 + change.ws1;
    const nextWs2 = ws2 + change.ws2;
    const nextWs3 = ws3 + change.ws3;
    const nextShared = nextWs1 + nextWs2 + nextWs3 - Math.max(nextWs1, nextWs2, nextWs3);
    next.weaponSet1Used = nextWs1;
    next.weaponSet2Used = nextWs2;
    if (typeof base.weaponSet3Used === "number" || nextWs3 > 0) {
      next.weaponSet3Used = nextWs3;
    }
    next.used = raw - nextShared;
    next.normalUsed = Math.max(0, raw - nextWs1 - nextWs2 - nextWs3);
  } else {
    next.used = num("used") + change.used;
  }
  return next;
}

// ---------------------------------------------------------------------------------------------
// Clicks.

function ascendancyCostFits(
  graph: TreeGraph,
  items: TreeItemEffects,
  serverTree: TreeState,
  before: TreePrediction,
  path: readonly number[],
): boolean {
  // passive_click.lua M.path: a bloodline node needs room in both pools.
  let ascendancy = 0;
  let secondary = 0;
  for (const id of path) {
    const node = graph.nodes.get(id);
    if (
      !node?.ascendancy ||
      node.isFreeAllocate ||
      node.isMultipleChoiceOption ||
      before.allocated.has(id) ||
      items.grantedNodeIds.has(id)
    )
      continue;
    ascendancy += 1;
    if (graph.secondaryAscendancies.has(node.ascendancy)) secondary += 1;
  }
  if (ascendancy === 0) return true;
  const points = predictPoints(graph, items, serverTree, before);
  const fits = (used: string, available: string, cost: number) =>
    cost === 0 ||
    typeof points[used] !== "number" ||
    typeof points[available] !== "number" ||
    points[used] + cost <= points[available];
  return (
    fits("secondaryAscendancyUsed", "secondaryAscendancyAvailable", secondary) &&
    fits("ascendancyUsed", "ascendancyAvailable", ascendancy)
  );
}

/** The click an operation stands for, as `tree.allocate` reads it. */
function attributeIndexOf(node: TreeLayoutNode, op: TreeBatchOp): number | null {
  if (op.attributeIndex !== undefined) return op.attributeIndex;
  if (op.attribute === undefined) return null;
  const aliases: Record<string, string> = { str: "strength", dex: "dexterity", int: "intelligence" };
  const want = op.attribute.toLowerCase();
  const name = aliases[want] ?? want;
  return node.attributeOptions?.find((opt) => opt.name.toLowerCase() === name)?.index ?? null;
}

/**
 * 엔진 passive_click.pathAttribute와 같은 경로 속성 붓(brush)을 정한다. 명시 선택은 그대로 쓰고,
 * 이전 선택을 이어 쓸 때 경로의 속성 노드에서 그 선택지가 잠겨 있으면 PoB 초기값(힘 = 1)으로 되돌린다.
 * null이면 붓이 정해지지 않은 상태로, 경로 노드는 PoB처럼 힘을 받는다.
 */
function pathAttributeBrush(work: Work, path: readonly number[], explicit: number | null): number | null {
  if (explicit !== null) return explicit;
  const index = work.attributeIndex;
  if (index === null) return null;
  for (const id of path) {
    const pathNode = work.node(id);
    if (pathNode?.isAttribute && !isAttributeChoiceOpen(pathNode, index, work.allocated)) return 1;
  }
  return index;
}

/** The attribute option an allocate operation picks, if any (Strength = 1, as PoB numbers them). */
export function chosenAttributeIndex(graph: TreeGraph, op: TreeBatchOp): number | null {
  const node = graph.nodes.get(op.nodeId);
  return node ? attributeIndexOf(node, op) : null;
}

/**
 * Applies one batch operation to a prediction, the way the server's `tree.allocate` and
 * `tree.deallocate` would. `serverTree` supplies the point limits. Operations whose outcome depends
 * on what this module cannot see are refused; the caller must not batch them.
 */
export function predictOp(
  graph: TreeGraph,
  items: TreeItemEffects,
  serverTree: TreeState,
  before: TreePrediction,
  op: TreeBatchOp,
): OpPrediction {
  const node = graph.nodes.get(op.nodeId);
  if (!node) return { ok: false, reason: "unknown_node" };
  if (isStart(node)) return { ok: false, reason: "start_node" };
  // 비활성 무기 세트에 보존(dormant)된 노드는 먼저 해제해야 다시 할당할 수 있다(tree.lua:731).
  // 반대로 보존 노드 해제는 서버의 removeParked 경로로 단일 위임한다(tree.lua:874).
  if (serverTree.dormantWeaponSets?.[String(node.id)] !== undefined) {
    if (op.action === "allocate") return { ok: false, reason: "dormant_conflict" };
    return { ok: false, reason: "weapon_set_switch" };
  }
  if (node.type === "Mastery" || op.masteryEffect !== undefined) return { ok: false, reason: "mastery" };
  // 선택형 전직 노드(isMultipleChoiceVariant), 조건부 하위 노드, 다중 선택 무료 옵션은 서버 단일 트랜잭션에 위임한다.
  if (
    node.variantOptions?.length ||
    op.variantEffect !== undefined ||
    node.variantRequirement ||
    node.isMultipleChoice ||
    node.isMultipleChoiceOption
  ) {
    return { ok: false, reason: "variant" };
  }
  // 다재다능한 대가(#50042) 및 무료 무기 숙련 노드는 무기 세트 3 해금·세트당 1개 제약을 서버가 직접 확정한다.
  if (node.id === MANIFOLD_MASTER_NODE_ID) {
    if (op.action === "deallocate" && !before.allocated.has(node.id)) {
      return { ok: false, reason: "not_allocated" };
    }
    return { ok: false, reason: "weapon_set_switch" };
  }
  if (isFreeWeaponMastery(node)) {
    if (op.action === "deallocate") {
      return { ok: false, reason: before.allocated.has(node.id) ? "weapon_set_switch" : "not_allocated" };
    }
    // 다재다능한 대가 미할당 또는 공용(0) 모드 배정은 엔진이 400 invalid_argument로 거절한다.
    if (isWeaponMasteryLocked(node, before.allocated) || serverTree.weaponSetCount === 2) {
      return { ok: false, reason: "weapon_set_locked" };
    }
    if ((op.weaponSet ?? 0) === 0) {
      return { ok: false, reason: "weapon_set_forbidden" };
    }
    return { ok: false, reason: "weapon_set_switch" };
  }
  const work = new Work(graph, items, before);
  const hadUncertainty = before.uncertain.size > 0;

  if (op.action === "deallocate") {
    if (!work.isAllocated(node.id)) return { ok: false, reason: "not_allocated" };
    if (items.grantedNodeIds.has(node.id)) return { ok: false, reason: "granted_node" };
    // 선행 선택형 노드 해제 시 조건부 하위 노드 연쇄 회수를 서버에 위임한다.
    for (const candidate of graph.nodes.values()) {
      if (candidate.variantRequirement?.nodeId === node.id) {
        return { ok: false, reason: "variant" };
      }
    }
    work.remove(node.id);
    const removed = pruneUnconnected(work);
    work.revertLockedAttributeChoices();
    // Which nodes lose their connection depends on the paths before it.
    if (hadUncertainty) for (const id of removed) work.uncertain.add(id);
    return { ok: true, prediction: work.freeze(), touched: [node.id] };
  }

  const mode: WeaponSetMode = op.weaponSet ?? 0;
  // PoE 2 무기 세트 III는 다재다능한 대가(50042)가 할당되어야 사용할 수 있다(passive_click.lua:71).
  if (mode === 3) {
    const hasManifoldNode = graph.nodes.has(MANIFOLD_MASTER_NODE_ID);
    const ws3Unlocked = hasManifoldNode
      ? work.isAllocated(MANIFOLD_MASTER_NODE_ID) && serverTree.weaponSetCount !== 2
      : serverTree.weaponSetCount === 3 || work.isAllocated(MANIFOLD_MASTER_NODE_ID);
    if (!ws3Unlocked) return { ok: false, reason: "weapon_set_locked" };
  }
  const attrIdx = attributeIndexOf(node, op);
  if ((op.attribute !== undefined || op.attributeIndex !== undefined) && (attrIdx === null || !node.isAttribute)) {
    // The server refuses these; let it say why.
    return { ok: false, reason: "unreachable" };
  }
  // 잠긴 선택지를 명시적으로 고르면 엔진(passive_click.attributeIndex)이 거절하므로 일괄 전송하지 않는다.
  if (attrIdx !== null && !isAttributeChoiceOpen(node, attrIdx, work.allocated)) {
    return { ok: false, reason: "attribute_locked" };
  }
  if (mode > 0 && (node.ascendancy || isGlobalNode(node))) return { ok: false, reason: "weapon_set_forbidden" };

  if (work.isAllocated(node.id)) {
    if (op.weaponSet !== undefined && work.mode(node.id) !== mode) return { ok: false, reason: "weapon_set_switch" };
    if (attrIdx === null) return { ok: false, reason: "already_allocated" };
    // Changing the attribute of an allocated node also becomes the attribute of later paths.
    work.setAttribute(node, attrIdx);
    work.attributeIndex = attrIdx;
    return { ok: true, prediction: work.freeze(), touched: [node.id] };
  }

  const leap = work.leapNodes();
  const route = effectivePath(work, node, mode, leap);
  if (!route) return { ok: false, reason: "unreachable" };
  const path = leap.has(node.id) ? [node.id] : route.path;
  if (!ascendancyCostFits(graph, items, serverTree, before, path)) return { ok: false, reason: "point_limit" };

  const brush = pathAttributeBrush(work, path, attrIdx);
  if (brush !== null) work.attributeIndex = brush;
  const pathAttribute = work.attributeIndex ?? 1;
  for (const id of path) {
    const pathNode = graph.nodes.get(id);
    if (!pathNode) return { ok: false, reason: "unknown_node" };
    // AllocNode: ascendancy clicks and global nodes stay normal.
    work.setAllocated(id, node.ascendancy || isGlobalNode(pathNode) ? 0 : mode);
    if (pathNode.isAttribute) work.setAttribute(pathNode, pathAttribute);
  }
  if (attrIdx !== null) work.setAttribute(node, attrIdx);
  const removed = pruneUnconnected(work);

  const sideEffects = new Set<number>([...path, ...removed]);
  sideEffects.delete(node.id);
  if (route.alternatives.size > 0 || hadUncertainty) {
    for (const id of route.alternatives) if (id !== node.id) work.uncertain.add(id);
    if (hadUncertainty) for (const id of sideEffects) work.uncertain.add(id);
  }
  return { ok: true, prediction: work.freeze(), touched: [...path, route.root] };
}

/** The server's state with a prediction in place of its tree. Stats stay the server's. */
export function stateWithPrediction(
  graph: TreeGraph,
  items: TreeItemEffects,
  state: BuildState,
  prediction: TreePrediction,
): BuildState {
  const weaponSets: Record<string, WeaponSetNumber> = {};
  for (const [id, set] of prediction.weaponSets) weaponSets[String(id)] = set;
  return {
    ...state,
    tree: {
      ...state.tree,
      allocatedIds: [...prediction.allocated].sort((a, b) => a - b),
      masterySelections: { ...prediction.masterySelections },
      weaponSets,
      attributeChoices: { ...prediction.attributeChoices },
      variantChoices: { ...prediction.variantChoices },
      points: predictPoints(graph, items, state.tree, prediction),
    },
  };
}
