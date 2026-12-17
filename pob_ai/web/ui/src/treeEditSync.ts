/**
 * Passive-tree clicks answer at once and reach the server in batches.
 *
 * A click is predicted with treeOptimistic.ts and queued. 450 ms after the last click the queue is
 * sent as one `POST /api/sessions/{sid}/tree/batch` (one Undo step on the server). Clicks made while
 * a batch is on its way wait for its answer and go next, with its revision. The server's answer
 * always replaces the prediction.
 *
 * A click the prediction cannot vouch for (mastery, weapon-set switch, unreachable node, point
 * limit, a node on a path PoB could choose differently) is not batched: the queue is sent first,
 * then the click goes through the caller's single-request path and the server decides it alone.
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, formatApiError } from "./api";
import {
  buildTreeGraph,
  chosenAttributeIndex,
  predictOp,
  predictionFromState,
  readTreeItemEffects,
  stateWithPrediction,
  type TreeGraph,
  type TreeItemEffects,
  type TreePrediction,
  type UnpredictableReason,
} from "./treeOptimistic";
import { isFreeWeaponMastery } from "./passiveNodeUnlock";
import type { BuildState, TreeBatchOp, TreeLayout, TreeLayoutNode, TreeSyncStatus } from "./types";

const BATCH_DELAY_MS = 450;
const MAX_BATCH_OPS = 120;
/** 503 answers in a row before the queued clicks are given up. */
const MAX_BUSY_RETRIES = 3;
const BUSY_RETRY_FALLBACK_SEC = 5;

export interface TreeToggleOptions {
  attribute?: string;
  attributeIndex?: number;
  weaponSet?: 0 | 1 | 2 | 3;
  masteryEffect?: number;
  variantEffect?: number;
}

interface TreeEditSyncParams {
  state: BuildState | null;
  layout: TreeLayout | null;
  isKo: boolean;
  onServerState: (next: BuildState) => void;
  onError: (msg: string | null) => void;
  onReloadFailed?: (sessionId: string, err: unknown) => void;
  onSingleToggle: (
    node: TreeLayoutNode,
    currentlyAllocated: boolean,
    opts?: TreeToggleOptions,
  ) => Promise<void>;
}

interface TreeEditSync {
  effectiveState: BuildState | null;
  syncStatus: TreeSyncStatus;
  handleTreeNodeToggle: (
    node: TreeLayoutNode,
    currentlyAllocated: boolean,
    opts?: TreeToggleOptions,
  ) => void;
  /** Sends every waiting click and resolves true once the server has them all. */
  flushPendingTreeOps: () => Promise<boolean>;
  /** Leaves the current session: its waiting clicks are saved in the background, not shown. */
  resetTreeSync: () => void;
  /** 공유 세션이 첫 편집 시 복사본으로 전환되면 기존 세션 ID를 새 세션 ID로 인계한다. */
  adoptForkedSession: (fromSid: string, toSid: string) => void;
  /** 동기화 불일치·저장 미확정 상태에서 서버 최신 빌드를 수동으로 다시 불러온다. */
  reloadFromServer: () => Promise<boolean>;
}

interface Click {
  node: TreeLayoutNode;
  currentlyAllocated: boolean;
  opts?: TreeToggleOptions;
  sessionId: string;
}

type BatchOutcome =
  | { kind: "ok"; next: BuildState }
  | { kind: "busy"; err: unknown; retryAfterSec: number }
  /** 409: the session changed elsewhere; nothing was applied. */
  | { kind: "conflict"; err: unknown }
  /** 400: the server refused an operation and rolled the whole batch back. */
  | { kind: "rejected"; err: unknown }
  /** 404: the session no longer exists. */
  | { kind: "gone"; err: unknown }
  /** Network failure or a server error: whether the batch was applied is unknown. */
  | { kind: "unknown"; err: unknown };

interface Flight {
  sessionId: string;
  ops: TreeBatchOp[];
  promise: Promise<BatchOutcome>;
  /** The session was left while this batch was on its way: its answer is not shown. */
  detached: boolean;
}

interface Host {
  graph(): TreeGraph | null;
  items(): TreeItemEffects;
  isKo(): boolean;
  applyServerState(next: BuildState): void;
  reportError(msg: string | null): void;
  reportReloadFailed?(sessionId: string, err: unknown): void;
  singleToggle(node: TreeLayoutNode, currentlyAllocated: boolean, opts?: TreeToggleOptions): Promise<void>;
  changed(): void;
}

const revisionOf = (state: BuildState | null | undefined) => state?.history?.revision ?? -1;

/**
 * 화면 상태 대신 쓸 서버 확정 상태를 고른다. 같은 세션의 더 새 리비전일 때만 기존 확정 상태를 유지한다.
 * 공유 빌드 복사본은 리비전이 0부터 다시 시작하므로, 원본 세션의 확정 상태(더 큰 리비전)가
 * 복사본의 실제 상태를 가리지 않도록 세션 ID가 다르면 항상 새 상태를 쓴다.
 */
export function newerConfirmedState(base: BuildState | null, state: BuildState): BuildState {
  return base && base.sessionId === state.sessionId && revisionOf(base) > revisionOf(state) ? base : state;
}

const sleep = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms));

async function postBatch(sessionId: string, expectedRevision: number, ops: TreeBatchOp[]): Promise<BatchOutcome> {
  try {
    const next = await api.batchTreeOps(sessionId, { expectedRevision, ops });
    return { kind: "ok", next };
  } catch (err) {
    if (err instanceof ApiError) {
      if (err.status === 503 || err.status === 429) {
        const sec = typeof err.retryAfter === "number" && err.retryAfter > 0 ? err.retryAfter : BUSY_RETRY_FALLBACK_SEC;
        return { kind: "busy", err, retryAfterSec: sec };
      }
      if (err.status === 409) return { kind: "conflict", err };
      if (err.status === 404) return { kind: "gone", err };
      if (err.status >= 400 && err.status < 500) return { kind: "rejected", err };
    }
    return { kind: "unknown", err };
  }
}

function opForClick(click: Click): TreeBatchOp {
  if (click.currentlyAllocated) return { action: "deallocate", nodeId: click.node.id };
  const op: TreeBatchOp = { action: "allocate", nodeId: click.node.id };
  if (click.opts?.attribute !== undefined) op.attribute = click.opts.attribute;
  if (click.opts?.attributeIndex !== undefined) op.attributeIndex = click.opts.attributeIndex;
  if (click.opts?.weaponSet !== undefined) op.weaponSet = click.opts.weaponSet;
  if (click.opts?.masteryEffect !== undefined) op.masteryEffect = click.opts.masteryEffect;
  if (click.opts?.variantEffect !== undefined) op.variantEffect = click.opts.variantEffect;
  return op;
}

/** The tree already looks the way the click asks for: sending it would only be refused. */
function alreadySatisfied(
  prediction: TreePrediction,
  op: TreeBatchOp,
  dormantWeaponSets?: BuildState["tree"]["dormantWeaponSets"],
): boolean {
  const allocated = prediction.allocated.has(op.nodeId);
  if (op.action === "deallocate") {
    // 잠긴 무기 세트 III 보존 노드는 allocatedIds에 없더라도 명시적 클릭 해제를 허용한다.
    if (dormantWeaponSets?.[String(op.nodeId)] !== undefined) return false;
    return !allocated;
  }
  if (!allocated) return false;
  if (
    op.attribute !== undefined ||
    op.attributeIndex !== undefined ||
    op.masteryEffect !== undefined ||
    op.variantEffect !== undefined
  )
    return false;
  return op.weaponSet === undefined || (prediction.weaponSets.get(op.nodeId) ?? 0) === op.weaponSet;
}

/** The attribute PoB gives path attribute nodes after these operations succeed. */
function attributeIndexAfter(ops: readonly TreeBatchOp[], graph: TreeGraph | null, before: number | null): number | null {
  let index = before;
  for (const op of ops) {
    if (op.action !== "allocate" || !graph) continue;
    index = chosenAttributeIndex(graph, op) ?? index;
  }
  return index;
}

/** 낙관적 예측 모델이 의도적으로 서버 단일 트랜잭션에 위임하는 사유 목록. */
const SERVER_DELEGATED_REASONS: ReadonlySet<UnpredictableReason> = new Set([
  "mastery",
  "variant",
  "weapon_set_switch",
]);

/** 대기 중 불확실 경로(uncertain)가 확정돼도 결과가 바뀌지 않는 정적 불가 사유. */
const STATIC_REJECTION_REASONS: ReadonlySet<UnpredictableReason> = new Set([
  "start_node",
  "weapon_set_forbidden",
  "dormant_conflict",
  "unknown_node",
]);

/** 주어진 predictOp 실패 사유를 서버 단일 요청으로 위임해야 하는지 판정한다. */
export function isServerDelegatedReason(reason: UnpredictableReason): boolean {
  return SERVER_DELEGATED_REASONS.has(reason);
}

/** 클라이언트 그래프·상태상 확정 불가한 클릭에 대해 사용자 안내 문구를 반환한다. */
export function localRejectionMessage(
  reason: UnpredictableReason,
  click: { node: TreeLayoutNode; opts?: TreeToggleOptions },
  isKo: boolean,
): string | null {
  switch (reason) {
    case "not_allocated":
    case "already_allocated":
      return null;
    case "unreachable":
      if ((click.opts?.weaponSet ?? 0) > 0) {
        return isKo
          ? "선택한 무기 세트에서 이 노드까지 연결할 수 있는 경로가 없습니다."
          : "This node cannot be reached from the allocated tree in the selected weapon set.";
      }
      return isKo
        ? "현재 할당된 패시브 트리에서 이 노드까지 연결할 수 없습니다."
        : "This node cannot be reached from the currently allocated passive tree.";
    case "point_limit":
      return isKo
        ? "전직 포인트 상한을 초과해 이 노드를 할당할 수 없습니다. 기존 전직 노드를 먼저 해제하세요."
        : "Cannot allocate this node because it exceeds the ascendancy point limit. Refund an ascendancy passive first.";
    case "weapon_set_forbidden":
      if (isFreeWeaponMastery(click.node)) {
        return isKo
          ? "무기 숙련은 무기 세트 I / II / III 모드에서 배정할 수 있습니다."
          : "Weapon Masteries must be assigned in Weapon Set I, II, or III mode.";
      }
      return isKo
        ? "키스톤·주얼 소켓·전직 노드는 무기 세트에 할당할 수 없습니다. 공용 일반 모드로 전환하세요."
        : "Keystones, jewel sockets, and ascendancy passives cannot be allocated to a weapon set. Switch to Main mode.";
    case "weapon_set_locked":
      return isKo
        ? "무기 세트 III와 무기 숙련은 '다재다능한 대가' 노드를 먼저 할당해야 사용할 수 있습니다."
        : "Weapon Set III and Weapon Masteries require allocating Manifold Master first.";
    case "dormant_conflict":
      return isKo
        ? "비활성 무기 세트에 보존된 노드입니다. 먼저 기존 보존 할당을 해제한 뒤 다시 할당하세요."
        : "This node has a dormant weapon-set allocation. Remove the inactive allocation first before allocating it again.";
    case "start_node":
      return isKo
        ? "직업·전직 시작 노드는 직접 할당하거나 해제할 수 없습니다."
        : "Class and ascendancy start nodes cannot be allocated or refunded directly.";
    case "attribute_locked":
      return isKo
        ? "잠긴 능력치 선택지입니다. 해당 선택지를 해금하는 패시브 노드를 먼저 할당하세요."
        : "This attribute option is locked. Allocate its unlocking passive node first.";
    case "granted_node":
      return isKo
        ? "장착한 아이템이나 성유로 부여된 패시브는 트리에서 직접 해제할 수 없습니다."
        : "Passives granted by equipped items or anoints cannot be refunded on the tree.";
    case "unknown_node":
      return isKo
        ? "현재 패시브 트리에서 해당 노드를 찾을 수 없습니다."
        : "That node is not present in the current passive tree.";
    default:
      return null;
  }
}

/**
 * 선행 배치 확정 후 대기 중이던 ops에서 이미 충족됐거나 더 이상 유효하지 않은(stale) 항목을 제거한다.
 * 서버 위임 사유(mastery/variant/weapon_set_switch)는 유지하고, 확정 불가(!result.ok) op는 드롭해
 * 배치 전체 롤백(400 invalid_argument)을 방지한다.
 */
export function filterQueuedTreeOps(
  graph: TreeGraph | null,
  items: TreeItemEffects,
  serverTree: BuildState["tree"],
  ops: readonly TreeBatchOp[],
  baseAttributeIndex: number | null = null,
): TreeBatchOp[] {
  if (!graph) return [...ops];
  let prediction = predictionFromState(graph, items, serverTree, baseAttributeIndex);
  const keep: TreeBatchOp[] = [];
  for (const op of ops) {
    if (alreadySatisfied(prediction, op, serverTree.dormantWeaponSets)) continue;
    const result = predictOp(graph, items, serverTree, prediction, op);
    if (result.ok) {
      keep.push(op);
      prediction = result.prediction;
    } else if (SERVER_DELEGATED_REASONS.has(result.reason)) {
      keep.push(op);
    }
  }
  return keep;
}

export class TreeSyncController {
  private sessionId: string | null = null;
  /** The newest state the server confirmed for this session. */
  private base: BuildState | null = null;
  private baseAttributeIndex: number | null = null;
  private queued: TreeBatchOp[] = [];
  private flight: Flight | null = null;
  /** Clicks made while a click is waiting on the single-request path. */
  private deferred: Click[] = [];
  private exclusive: Promise<void> | null = null;
  private debounceTimer: number | null = null;
  private retryTimer: number | null = null;
  private countdownTimer: number | null = null;
  private retryAt = 0;
  private busyStreak = 0;
  private flushing = 0;
  private failures = 0;
  private generation = 0;
  private renderWaiters: Array<() => void> = [];
  private cache: {
    base: BuildState;
    graph: TreeGraph;
    items: TreeItemEffects;
    attributeIndex: number | null;
    ops: TreeBatchOp[];
    prediction: TreePrediction;
  } | null = null;

  constructor(private readonly host: Host) {}

  // -- reading ---------------------------------------------------------------------------------

  /** Called on every render with the App's state. */
  observe(state: BuildState | null): void {
    if (!state || state.sessionId !== this.sessionId) return;
    this.base = newerConfirmedState(this.base, state);
  }

  private pendingOps(): TreeBatchOp[] {
    return this.flight ? [...this.flight.ops, ...this.queued] : [...this.queued];
  }

  private predict(base: BuildState, ops: TreeBatchOp[]): TreePrediction | null {
    const graph = this.host.graph();
    if (!graph) return null;
    const items = this.host.items();
    const cache = this.cache;
    let prediction: TreePrediction;
    let from = 0;
    if (
      cache &&
      cache.base === base &&
      cache.graph === graph &&
      cache.items === items &&
      cache.attributeIndex === this.baseAttributeIndex &&
      cache.ops.length <= ops.length &&
      cache.ops.every((op, i) => op === ops[i])
    ) {
      prediction = cache.prediction;
      from = cache.ops.length;
    } else {
      prediction = predictionFromState(graph, items, base.tree, this.baseAttributeIndex);
    }
    for (const op of ops.slice(from)) {
      // A click the server's last answer already settled, or one this model cannot place, is
      // not drawn; the server still decides it.
      if (alreadySatisfied(prediction, op, base.tree.dormantWeaponSets)) continue;
      const result = predictOp(graph, items, base.tree, prediction, op);
      if (result.ok) prediction = result.prediction;
    }
    this.cache = { base, graph, items, attributeIndex: this.baseAttributeIndex, ops, prediction };
    return prediction;
  }

  effectiveState(state: BuildState | null): BuildState | null {
    if (!state || state.sessionId !== this.sessionId) return state;
    const base = newerConfirmedState(this.base, state);
    const ops = this.pendingOps();
    const graph = this.host.graph();
    if (ops.length === 0 || !graph) return base;
    const prediction = this.predict(base, ops);
    return prediction ? stateWithPrediction(graph, this.host.items(), base, prediction) : base;
  }

  status(now: number): TreeSyncStatus {
    return {
      pendingCount: this.queued.length + (this.flight?.ops.length ?? 0) + this.deferred.length,
      syncing: this.flight !== null,
      retryInSec: this.retryAt > now ? Math.ceil((this.retryAt - now) / 1000) : 0,
    };
  }

  // -- clicks ----------------------------------------------------------------------------------

  toggle(click: Click): void {
    if (click.sessionId !== this.sessionId) this.switchSession(click.sessionId);
    if (this.exclusive || this.deferred.length > 0) {
      this.deferred.push(click);
      this.host.changed();
      return;
    }
    this.process(click);
  }

  private process(click: Click): void {
    const base = this.base;
    const graph = this.host.graph();
    if (!base || !graph || base.sessionId !== click.sessionId) {
      this.runSingle(click);
      return;
    }
    const op = opForClick(click);
    const ops = this.pendingOps();
    const prediction = this.predict(base, ops);
    if (!prediction) {
      this.runSingle(click);
      return;
    }
    if (alreadySatisfied(prediction, op, base.tree.dormantWeaponSets)) return;
    const result = predictOp(graph, this.host.items(), base.tree, prediction, op);
    if (!result.ok) {
      if (isServerDelegatedReason(result.reason)) {
        this.runSingle(click);
        return;
      }
      // 대기 중인 불확실 경로(uncertain) 결과에 따라 유효성이 달라질 수 있으면 선행 배치를 먼저 확정해 재판정한다.
      if (prediction.uncertain.size > 0 && !STATIC_REJECTION_REASONS.has(result.reason)) {
        this.runExclusive(async (generation) => {
          if (!(await this.sendQueued()) || generation !== this.generation) return;
          this.deferred.unshift(click);
        });
        return;
      }
      // 클라이언트 그래프·상태상 확정 불가한 클릭은 서버에 보내지 않고 즉시 안내만 표시한다.
      const msg = localRejectionMessage(result.reason, click, this.host.isKo());
      if (msg) this.host.reportError(msg);
      return;
    }
    if (result.touched.some((id) => prediction.uncertain.has(id))) {
      // PoB may have taken another path than the one drawn: let the server settle the queue,
      // then look at this click again against what it says.
      this.runExclusive(async (generation) => {
        if (!(await this.sendQueued()) || generation !== this.generation) return;
        this.deferred.unshift(click);
      });
      return;
    }
    this.queued.push(op);
    this.cache = {
      base,
      graph,
      items: this.host.items(),
      attributeIndex: this.baseAttributeIndex,
      ops: [...ops, op],
      prediction: result.prediction,
    };
    this.scheduleSend();
    this.host.changed();
  }

  /** Sends the queue, then hands the click to the caller's single request if still needed. */
  private runSingle(click: Click): void {
    this.runExclusive(async (generation) => {
      if (!(await this.sendQueued()) || generation !== this.generation) return;
      const base = this.base;
      const graph = this.host.graph();
      if (base && graph && base.sessionId === click.sessionId) {
        const now = predictionFromState(graph, this.host.items(), base.tree, this.baseAttributeIndex);
        const op = opForClick(click);
        if (alreadySatisfied(now, op, base.tree.dormantWeaponSets)) return;
        const check = predictOp(graph, this.host.items(), base.tree, now, op);
        if (!check.ok && !isServerDelegatedReason(check.reason)) {
          const msg = localRejectionMessage(check.reason, click, this.host.isKo());
          if (msg) this.host.reportError(msg);
          return;
        }
      }
      await this.host.singleToggle(click.node, click.currentlyAllocated, click.opts);
      if (click.opts?.attributeIndex !== undefined) this.baseAttributeIndex = click.opts.attributeIndex;
    });
  }

  private runExclusive(task: (generation: number) => Promise<void>): void {
    const generation = this.generation;
    let finish: () => void = () => {};
    const done = new Promise<void>((resolve) => {
      finish = resolve;
    });
    this.exclusive = done;
    this.host.changed();
    void (async () => {
      try {
        await task(generation);
      } catch (err) {
        if (generation === this.generation) this.host.reportError(formatApiError(err, this.host.isKo()));
      } finally {
        if (this.exclusive === done) this.exclusive = null;
        finish();
        // Deferred clicks wait for the render that shows the server's answer.
        this.host.changed();
      }
    })();
  }

  /** Called after every render: replays clicks that waited, on the state now shown. */
  afterRender(): void {
    while (!this.exclusive && this.deferred.length > 0) {
      const click = this.deferred.shift()!;
      if (click.sessionId === this.sessionId) this.process(click);
    }
    const waiters = this.renderWaiters;
    this.renderWaiters = [];
    for (const resolve of waiters) resolve();
  }

  private nextRender(): Promise<void> {
    return new Promise<void>((resolve) => {
      this.renderWaiters.push(resolve);
      this.host.changed();
    });
  }

  // -- sending ---------------------------------------------------------------------------------

  private scheduleSend(): void {
    if (this.debounceTimer !== null) window.clearTimeout(this.debounceTimer);
    this.debounceTimer = null;
    if (this.flushing > 0) {
      this.pump();
      return;
    }
    this.debounceTimer = window.setTimeout(() => {
      this.debounceTimer = null;
      this.pump();
    }, BATCH_DELAY_MS);
  }

  private pump(): void {
    if (this.flight || this.queued.length === 0 || this.retryAt > Date.now()) return;
    const base = this.base;
    const sessionId = this.sessionId;
    if (!base || !sessionId || base.sessionId !== sessionId) return;
    const revision = base.history?.revision;
    if (typeof revision !== "number") {
      this.fail(
        new Error(
          this.host.isKo()
            ? "서버 응답에 빌드 revision이 없어 트리 변경을 보낼 수 없습니다"
            : "The server state has no build revision, so tree edits cannot be sent",
        ),
        this.queued.length,
        "rejected",
      );
      return;
    }
    const ops = this.withoutSettledOps(base, this.queued);
    if (ops.length === 0) {
      this.queued = [];
      this.host.changed();
      return;
    }
    const chunk = ops.slice(0, MAX_BATCH_OPS);
    this.queued = ops.slice(MAX_BATCH_OPS);
    const generation = this.generation;
    const flight: Flight = { sessionId, ops: chunk, promise: postBatch(sessionId, revision, chunk), detached: false };
    this.flight = flight;
    void flight.promise.then((outcome) => {
      if (!flight.detached && generation === this.generation) this.finishBatch(flight, outcome);
    });
    this.host.changed();
  }

  /** 선행 배치 응답으로 이미 충족되었거나 더 이상 유효하지 않은 대기 클릭을 정리한다. */
  private withoutSettledOps(base: BuildState, ops: TreeBatchOp[]): TreeBatchOp[] {
    return filterQueuedTreeOps(
      this.host.graph(),
      this.host.items(),
      base.tree,
      ops,
      this.baseAttributeIndex,
    );
  }

  private finishBatch(flight: Flight, outcome: BatchOutcome): void {
    this.flight = null;
    if (outcome.kind === "ok") {
      this.busyStreak = 0;
      this.base = outcome.next;
      this.baseAttributeIndex = attributeIndexAfter(flight.ops, this.host.graph(), this.baseAttributeIndex);
      this.cache = null;
      this.host.applyServerState(outcome.next);
      this.host.changed();
      // Clicks made meanwhile go now, unless the user is still clicking.
      if (this.queued.length > 0 && (this.flushing > 0 || this.debounceTimer === null)) this.pump();
      return;
    }
    if (outcome.kind === "busy") {
      this.queued = [...flight.ops, ...this.queued];
      this.busyStreak += 1;
      if (this.busyStreak > MAX_BUSY_RETRIES) {
        this.fail(outcome.err, this.queued.length, "busy");
        return;
      }
      this.waitBeforeRetry(outcome.retryAfterSec);
      return;
    }
    this.fail(outcome.err, flight.ops.length + this.queued.length, outcome.kind);
  }

  private waitBeforeRetry(seconds: number): void {
    this.retryAt = Date.now() + seconds * 1000;
    if (this.retryTimer !== null) window.clearTimeout(this.retryTimer);
    this.retryTimer = window.setTimeout(() => {
      this.retryTimer = null;
      this.retryAt = 0;
      this.stopCountdown();
      this.pump();
      this.host.changed();
    }, seconds * 1000);
    this.stopCountdown();
    this.countdownTimer = window.setInterval(() => this.host.changed(), 1000);
    this.host.changed();
  }

  private stopCountdown(): void {
    if (this.countdownTimer !== null) window.clearInterval(this.countdownTimer);
    this.countdownTimer = null;
  }

  private clearTimers(): void {
    if (this.debounceTimer !== null) window.clearTimeout(this.debounceTimer);
    if (this.retryTimer !== null) window.clearTimeout(this.retryTimer);
    this.debounceTimer = null;
    this.retryTimer = null;
    this.retryAt = 0;
    this.stopCountdown();
  }

  /** Gives up the waiting clicks, shows the server's state and says why. */
  private fail(err: unknown, lost: number, kind: Exclude<BatchOutcome["kind"], "ok"> | "busy"): void {
    const sessionId = this.sessionId;
    const generation = this.generation;
    this.failures += 1;
    this.queued = [];
    this.deferred = [];
    this.cache = null;
    this.busyStreak = 0;
    this.clearTimers();
    const isKo = this.host.isKo();
    this.host.reportError(failureMessage(err, lost, kind, isKo));
    this.host.changed();
    // After a conflict or an unknown result the shown state may be stale: read the server's.
    if ((kind === "conflict" || kind === "unknown") && sessionId) {
      void api
        .getSession(sessionId)
        .then((fresh) => {
          if (generation !== this.generation || fresh.sessionId !== this.sessionId) return;
          this.base = fresh;
          this.host.applyServerState(fresh);
          this.host.changed();
        })
        .catch((reloadErr) => {
          if (generation !== this.generation || sessionId !== this.sessionId) return;
          const reloadDetail = formatApiError(reloadErr, isKo);
          this.host.reportError(
            isKo
              ? `최신 빌드 상태를 다시 불러오지 못해 현재 화면의 저장 여부가 확정되지 않았습니다: ${reloadDetail}`
              : `Could not reload the latest build state, so changes on screen remain unconfirmed: ${reloadDetail}`,
          );
          this.host.reportReloadFailed?.(sessionId, reloadErr);
        });
    }
  }

  /** 서버 최신 빌드 상태를 수동으로 다시 읽어 동기화한다. */
  async reloadFromServer(): Promise<boolean> {
    const sessionId = this.sessionId;
    const generation = this.generation;
    if (!sessionId) return false;
    const isKo = this.host.isKo();
    try {
      const fresh = await api.getSession(sessionId);
      if (generation !== this.generation || fresh.sessionId !== this.sessionId) return false;
      this.queued = [];
      this.deferred = [];
      this.cache = null;
      this.base = fresh;
      this.host.applyServerState(fresh);
      this.host.reportError(null);
      this.host.changed();
      return true;
    } catch (err) {
      if (generation === this.generation && sessionId === this.sessionId) {
        const detail = formatApiError(err, isKo);
        this.host.reportError(
          isKo
            ? `최신 빌드 상태를 다시 불러오지 못했습니다: ${detail}`
            : `Failed to reload the latest build state: ${detail}`,
        );
        this.host.reportReloadFailed?.(sessionId, err);
      }
      return false;
    }
  }

  /** Sends everything queued and waits for the answers. False when any of it failed. */
  private async sendQueued(): Promise<boolean> {
    const failuresBefore = this.failures;
    const generation = this.generation;
    this.flushing += 1;
    try {
      for (;;) {
        // The App left this session: its clicks are saved in the background.
        if (generation !== this.generation) return false;
        if (this.debounceTimer !== null) {
          window.clearTimeout(this.debounceTimer);
          this.debounceTimer = null;
        }
        if (this.flight) {
          await this.flight.promise;
          // finishBatch ran in the reaction registered before this one.
          continue;
        }
        if (this.queued.length === 0 || this.failures !== failuresBefore) break;
        const wait = this.retryAt - Date.now();
        if (wait > 0) {
          await sleep(wait + 20);
          continue;
        }
        this.pump();
        if (!this.flight && this.queued.length > 0) {
          // pump could not send (no revision or no confirmed state): not saved.
          return false;
        }
      }
    } finally {
      this.flushing -= 1;
    }
    return this.failures === failuresBefore;
  }

  /** flushPendingTreeOps: waits for clicks on the single path and replays, then sends the queue. */
  async flush(): Promise<boolean> {
    const failuresBefore = this.failures;
    const generation = this.generation;
    for (;;) {
      // Leaving the session hands its clicks to the background save.
      if (generation !== this.generation) return false;
      if (this.exclusive) {
        await this.exclusive;
        continue;
      }
      if (this.deferred.length > 0) {
        await this.nextRender();
        continue;
      }
      if (this.flight || this.queued.length > 0) {
        if (!(await this.sendQueued())) return false;
        continue;
      }
      break;
    }
    return this.failures === failuresBefore;
  }

  // -- sessions --------------------------------------------------------------------------------

  /** The App now shows `sessionId` (or nothing): earlier clicks are saved in the background. */
  switchSession(sessionId: string | null): void {
    if (sessionId === this.sessionId) return;
    this.detach();
    this.sessionId = sessionId;
  }

  /** 공유 세션이 자동 복제될 때 진행 중인 배치/대기 클릭을 끊김 없이 새 세션 ID로 이어받는다. */
  adoptForkedSession(fromSid: string, toSid: string): void {
    if (this.sessionId !== fromSid) return;
    this.sessionId = toSid;
    if (this.flight && this.flight.sessionId === fromSid) {
      this.flight.sessionId = toSid;
    }
    for (const click of this.deferred) {
      if (click.sessionId === fromSid) click.sessionId = toSid;
    }
    this.host.changed();
  }

  reset(): void {
    this.detach();
  }

  private detach(): void {
    const sessionId = this.sessionId;
    const flight = this.flight;
    const queued = this.queued;
    const revision = this.base?.history?.revision;
    this.generation += 1;
    this.clearTimers();
    this.flight = null;
    this.queued = [];
    this.deferred = [];
    this.exclusive = null;
    this.base = null;
    this.baseAttributeIndex = null;
    this.cache = null;
    this.busyStreak = 0;
    if (flight) flight.detached = true;
    if (sessionId && (flight || queued.length > 0)) {
      void this.saveInBackground(sessionId, flight, queued, revision);
    }
    this.host.changed();
    const waiters = this.renderWaiters;
    this.renderWaiters = [];
    for (const resolve of waiters) resolve();
  }

  /** Saves the clicks of a session the App has left. The answers are not shown. */
  private async saveInBackground(
    sessionId: string,
    flight: Flight | null,
    queued: TreeBatchOp[],
    baseRevision: number | undefined,
  ): Promise<void> {
    let revision = baseRevision;
    let ops = [...queued];
    if (flight) {
      const outcome = await flight.promise;
      if (outcome.kind === "ok") {
        revision = outcome.next.history?.revision;
      } else if (outcome.kind === "busy") {
        ops = [...flight.ops, ...ops];
      } else {
        this.reportBackgroundFailure(outcome, flight.ops.length + ops.length);
        return;
      }
    }
    let busyLeft = MAX_BUSY_RETRIES;
    while (ops.length > 0) {
      if (typeof revision !== "number") {
        this.reportBackgroundFailure({ kind: "unknown", err: new Error("no revision") }, ops.length);
        return;
      }
      const chunk = ops.slice(0, MAX_BATCH_OPS);
      const outcome = await postBatch(sessionId, revision, chunk);
      if (outcome.kind === "ok") {
        ops = ops.slice(MAX_BATCH_OPS);
        revision = outcome.next.history?.revision;
      } else if (outcome.kind === "busy" && busyLeft > 0) {
        busyLeft -= 1;
        await sleep(outcome.retryAfterSec * 1000);
      } else {
        this.reportBackgroundFailure(outcome, ops.length);
        return;
      }
    }
  }

  private reportBackgroundFailure(outcome: Exclude<BatchOutcome, { kind: "ok" }>, lost: number): void {
    // A session that no longer exists has nothing left to save.
    if (outcome.kind === "gone") return;
    const isKo = this.host.isKo();
    const detail = formatApiError(outcome.err, isKo);
    this.host.reportError(
      isKo
        ? `이전 빌드의 트리 변경 ${lost}건을 저장하지 못했습니다: ${detail}`
        : `Could not save ${lost} tree change(s) of the previous build: ${detail}`,
    );
  }

  dispose(): void {
    this.clearTimers();
    const waiters = this.renderWaiters;
    this.renderWaiters = [];
    for (const resolve of waiters) resolve();
  }
}

function failureMessage(
  err: unknown,
  lost: number,
  kind: Exclude<BatchOutcome["kind"], "ok">,
  isKo: boolean,
): string {
  const detail = formatApiError(err, isKo);
  switch (kind) {
    case "rejected": {
      const index = err instanceof ApiError ? err.details?.opIndex : undefined;
      const which =
        typeof index === "number" ? (isKo ? ` (${index + 1}번째 클릭)` : ` (click ${index + 1})`) : "";
      return isKo
        ? `트리 변경 ${lost}건을 적용하지 못해 되돌렸습니다${which}: ${detail}`
        : `Could not apply ${lost} tree change(s), so they were undone${which}: ${detail}`;
    }
    case "conflict":
      return isKo
        ? `다른 곳에서 빌드가 바뀌어 트리 변경 ${lost}건을 적용하지 못했습니다. 최신 빌드를 다시 불러옵니다.`
        : `The build changed elsewhere, so ${lost} tree change(s) were not applied. Reloading the latest build.`;
    case "busy":
      return isKo
        ? `서버가 혼잡해 트리 변경 ${lost}건을 저장하지 못하고 되돌렸습니다. ${detail}`
        : `The server stayed busy, so ${lost} tree change(s) were not saved and were undone. ${detail}`;
    case "gone":
      return isKo
        ? `빌드 세션을 찾을 수 없어 트리 변경 ${lost}건을 저장하지 못했습니다: ${detail}`
        : `The build session no longer exists, so ${lost} tree change(s) were not saved: ${detail}`;
    case "unknown":
      return isKo
        ? `트리 변경 ${lost}건의 저장 여부를 확인하지 못해 서버의 최신 빌드를 다시 불러옵니다: ${detail}`
        : `Could not confirm whether ${lost} tree change(s) were saved; reloading the server's build: ${detail}`;
  }
}

export function useTreeEditSync(params: TreeEditSyncParams): TreeEditSync {
  const { state, layout } = params;
  const paramsRef = useRef(params);
  paramsRef.current = params;
  const [version, setVersion] = useState(0);
  const graph = useMemo(() => (layout ? buildTreeGraph(layout) : null), [layout]);
  const slots = state?.slots;
  const items = useMemo(() => readTreeItemEffects(slots), [slots]);
  const graphRef = useRef(graph);
  graphRef.current = graph;
  const itemsRef = useRef(items);
  itemsRef.current = items;

  const controllerRef = useRef<TreeSyncController | null>(null);
  if (controllerRef.current === null) {
    controllerRef.current = new TreeSyncController({
      graph: () => graphRef.current,
      items: () => itemsRef.current,
      isKo: () => paramsRef.current.isKo,
      applyServerState: (next) => paramsRef.current.onServerState(next),
      reportError: (msg) => paramsRef.current.onError(msg),
      reportReloadFailed: (sid, err) => paramsRef.current.onReloadFailed?.(sid, err),
      singleToggle: (node, currentlyAllocated, opts) =>
        paramsRef.current.onSingleToggle(node, currentlyAllocated, opts),
      changed: () => setVersion((v) => v + 1),
    });
  }
  const controller = controllerRef.current;
  const sessionId = state?.sessionId ?? null;
  // Before observe(): a new session must not take the old one's confirmed state.
  useLayoutEffect(() => {
    controller.switchSession(sessionId);
    controller.observe(paramsRef.current.state);
  }, [controller, sessionId]);
  controller.observe(state);

  useEffect(() => {
    controller.afterRender();
  });
  useEffect(() => () => controller.dispose(), [controller]);

  // `version` changes whenever the queue or the flight does.
  const effectiveState = useMemo(
    () => controller.effectiveState(state),
    [controller, state, graph, items, version],
  );
  const { pendingCount, syncing, retryInSec } = controller.status(Date.now());
  const syncStatus = useMemo<TreeSyncStatus>(
    () => ({ pendingCount, syncing, retryInSec }),
    [pendingCount, syncing, retryInSec],
  );

  const handleTreeNodeToggle = useCallback(
    (node: TreeLayoutNode, currentlyAllocated: boolean, opts?: TreeToggleOptions) => {
      const current = paramsRef.current.state;
      if (!current) return;
      controller.toggle({ node, currentlyAllocated, opts, sessionId: current.sessionId });
    },
    [controller],
  );
  const flushPendingTreeOps = useCallback(() => controller.flush(), [controller]);
  const resetTreeSync = useCallback(() => controller.reset(), [controller]);
  const adoptForkedSession = useCallback(
    (fromSid: string, toSid: string) => controller.adoptForkedSession(fromSid, toSid),
    [controller],
  );
  const reloadFromServer = useCallback(() => controller.reloadFromServer(), [controller]);

  return {
    effectiveState,
    syncStatus,
    handleTreeNodeToggle,
    flushPendingTreeOps,
    resetTreeSync,
    adoptForkedSession,
    reloadFromServer,
  };
}
