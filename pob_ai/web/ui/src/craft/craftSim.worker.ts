// 크래프팅 시뮬레이터 대량 자동 굴림("목표 옵션 뜰 때까지") 및 다회차 몬테카를로 비용 분포 Web Worker.
import {
  applyCraftAction,
  compileCraftRules,
  matchesCraftTarget,
  type CompiledCraftRules,
} from "./craftEngine";
import { createPrngState, type PrngState } from "./prng";
import type {
  CraftAction,
  CraftItemState,
  CraftRulesBundle,
  CraftSpendEntry,
  CraftTargetCondition,
} from "./types";

export type CraftWorkerRequest =
  | {
      type: "init";
      bundle: CraftRulesBundle;
    }
  | {
      type: "cancel";
      jobId: number;
    }
  | {
      type: "auto_roll";
      jobId: number;
      item: CraftItemState;
      action: CraftAction;
      armedOmenIds: string[];
      /** 재충전 모드: 매 시도마다 선택한 징조를 자동 재무장하며 반복할지 여부 */
      rearmOmensEachStep: boolean;
      target: CraftTargetCondition;
      maxAttempts: number;
      prngState: PrngState;
    }
  | {
      type: "monte_carlo";
      jobId: number;
      item: CraftItemState;
      action: CraftAction;
      armedOmenIds: string[];
      rearmOmensEachStep: boolean;
      target: CraftTargetCondition;
      maxAttemptsPerTrial: number;
      trials: number;
      seed?: number;
    };

export type CraftWorkerResponse =
  | {
      type: "progress";
      jobId: number;
      completed: number;
      total: number;
    }
  | {
      type: "auto_roll_done";
      jobId: number;
      hit: boolean;
      attempts: number;
      stoppedReason?: string;
      item: CraftItemState;
      prngState: PrngState;
      totalSpend: Record<string, CraftSpendEntry>;
    }
  | {
      type: "monte_carlo_done";
      jobId: number;
      trials: number;
      successCount: number;
      successRate: number;
      meanAttemptsOnSuccess: number | null;
      p50AttemptsOnSuccess: number | null;
      p90AttemptsOnSuccess: number | null;
      meanSpendAllTrials: Record<string, number>;
    }
  | {
      type: "error";
      jobId: number;
      message: string;
    };

let compiledRules: CompiledCraftRules | null = null;
const cancelledJobs = new Set<number>();

function accumulateSpend(
  acc: Record<string, CraftSpendEntry>,
  entries: readonly CraftSpendEntry[],
): void {
  for (const e of entries) {
    const key = `${e.kind}:${e.id}`;
    const prev = acc[key];
    if (prev) prev.count += e.count;
    else acc[key] = { ...e };
  }
}

/** 자동 반복 중 마법/일반 단계에서 자동으로 진화→확장→제왕→혼돈/엑잘 체인으로 이어갈 수 있게 보조한다 */
function pickStepAction(
  compiled: CompiledCraftRules,
  item: CraftItemState,
  primaryAction: CraftAction,
): CraftAction {
  if (primaryAction.type !== "currency") return primaryAction;
  const cur = compiled.currencyById.get(primaryAction.currencyId);
  if (!cur) return primaryAction;

  // 사용자가 혼돈/엑잘 자동 반복을 눌렀는데 아이템이 일반/마법이면 기본 진화→확장→제왕 단계를 자동 경유
  if ((cur.kind === "chaos" || cur.kind === "exalt") && item.rarity === "NORMAL") {
    if (compiled.currencyById.has("alchemy")) return { type: "currency", currencyId: "alchemy" };
    if (compiled.currencyById.has("transmute")) return { type: "currency", currencyId: "transmute" };
    if (compiled.currencyById.has("transmutation")) return { type: "currency", currencyId: "transmutation" };
  }
  if ((cur.kind === "chaos" || cur.kind === "exalt") && item.rarity === "MAGIC") {
    if (compiled.currencyById.has("regal")) return { type: "currency", currencyId: "regal" };
  }
  return primaryAction;
}

self.onmessage = async (ev: MessageEvent<CraftWorkerRequest>) => {
  const msg = ev.data;
  if (msg.type === "init") {
    compiledRules = compileCraftRules(msg.bundle);
    return;
  }
  if (msg.type === "cancel") {
    cancelledJobs.add(msg.jobId);
    return;
  }
  if (!compiledRules) {
    self.postMessage({
      type: "error",
      jobId: msg.jobId,
      message: "크래프팅 규칙 팩이 아직 초기화되지 않았습니다.",
    } satisfies CraftWorkerResponse);
    return;
  }

  const compiled = compiledRules;

  if (msg.type === "auto_roll") {
    const totalSpend: Record<string, CraftSpendEntry> = {};
    let curItem = msg.item;
    let curPrng = msg.prngState;
    let curOmens = [...msg.armedOmenIds];
    let attempts = 0;
    let stoppedReason: string | undefined;
    const maxAttempts = Math.max(1, Math.min(20000, msg.maxAttempts));

    for (let i = 0; i < maxAttempts; i += 1) {
      if (i > 0 && i % 250 === 0) {
        await new Promise((r) => setTimeout(r, 0));
        if (cancelledJobs.has(msg.jobId)) {
          cancelledJobs.delete(msg.jobId);
          stoppedReason = "사용자 취소";
          break;
        }
        self.postMessage({
          type: "progress",
          jobId: msg.jobId,
          completed: i,
          total: maxAttempts,
        } satisfies CraftWorkerResponse);
      }

      if (msg.rearmOmensEachStep) {
        curOmens = [...msg.armedOmenIds];
      }
      const stepAction = pickStepAction(compiled, curItem, msg.action);
      const res = applyCraftAction(compiled, curItem, stepAction, curOmens, curPrng);
      if (!res.applied) {
        stoppedReason = res.reasonKo || "더 이상 선택한 화폐를 적용할 수 없습니다.";
        break;
      }

      attempts += 1;
      curItem = res.item;
      curPrng = res.prngState;
      curOmens = res.armedOmenIds;
      accumulateSpend(totalSpend, res.spend);

      if (matchesCraftTarget(compiled, curItem, msg.target)) {
        self.postMessage({
          type: "auto_roll_done",
          jobId: msg.jobId,
          hit: true,
          attempts,
          item: curItem,
          prngState: curPrng,
          totalSpend,
        } satisfies CraftWorkerResponse);
        return;
      }

      if (!msg.rearmOmensEachStep && msg.armedOmenIds.length > 0 && res.omenDepleted) {
        stoppedReason = "적용한 징조가 소모되어 자동 반복을 안전 정지했습니다.";
        break;
      }
    }

    self.postMessage({
      type: "auto_roll_done",
      jobId: msg.jobId,
      hit: matchesCraftTarget(compiled, curItem, msg.target),
      attempts,
      stoppedReason,
      item: curItem,
      prngState: curPrng,
      totalSpend,
    } satisfies CraftWorkerResponse);
    return;
  }

  if (msg.type === "monte_carlo") {
    const trials = Math.max(10, Math.min(10000, msg.trials));
    const maxSteps = Math.max(1, Math.min(2000, msg.maxAttemptsPerTrial));
    let prng = createPrngState(msg.seed);
    const successAttempts: number[] = [];
    const aggregateSpend: Record<string, number> = {};
    let completedTrials = 0;

    for (let t = 0; t < trials; t += 1) {
      if (t > 0 && t % 150 === 0) {
        await new Promise((r) => setTimeout(r, 0));
        if (cancelledJobs.has(msg.jobId)) {
          cancelledJobs.delete(msg.jobId);
          break;
        }
        self.postMessage({
          type: "progress",
          jobId: msg.jobId,
          completed: t,
          total: trials,
        } satisfies CraftWorkerResponse);
      }

      let curItem = msg.item;
      let curOmens = [...msg.armedOmenIds];
      for (let s = 1; s <= maxSteps; s += 1) {
        if (msg.rearmOmensEachStep) curOmens = [...msg.armedOmenIds];
        const stepAction = pickStepAction(compiled, curItem, msg.action);
        const res = applyCraftAction(compiled, curItem, stepAction, curOmens, prng);
        prng = res.prngState;
        if (!res.applied) break;
        curItem = res.item;
        curOmens = res.armedOmenIds;
        for (const sp of res.spend) {
          const k = `${sp.kind}:${sp.id}`;
          aggregateSpend[k] = (aggregateSpend[k] ?? 0) + sp.count;
        }
        if (matchesCraftTarget(compiled, curItem, msg.target)) {
          successAttempts.push(s);
          break;
        }
        if (!msg.rearmOmensEachStep && msg.armedOmenIds.length > 0 && res.omenDepleted) {
          break;
        }
      }
      completedTrials += 1;
    }

    const denom = Math.max(1, completedTrials);
    successAttempts.sort((a, b) => a - b);
    const nSucc = successAttempts.length;
    const meanOnSucc =
      nSucc > 0 ? successAttempts.reduce((acc, v) => acc + v, 0) / nSucc : null;
    const p50 = nSucc > 0 ? successAttempts[Math.min(nSucc - 1, Math.floor(nSucc * 0.5))] : null;
    const p90 = nSucc > 0 ? successAttempts[Math.min(nSucc - 1, Math.floor(nSucc * 0.9))] : null;
    const meanSpendAllTrials: Record<string, number> = {};
    for (const [k, v] of Object.entries(aggregateSpend)) {
      meanSpendAllTrials[k] = v / denom;
    }

    self.postMessage({
      type: "monte_carlo_done",
      jobId: msg.jobId,
      trials: denom,
      successCount: nSucc,
      successRate: nSucc / denom,
      meanAttemptsOnSuccess: meanOnSucc,
      p50AttemptsOnSuccess: p50,
      p90AttemptsOnSuccess: p90,
      meanSpendAllTrials,
    } satisfies CraftWorkerResponse);
  }
};
