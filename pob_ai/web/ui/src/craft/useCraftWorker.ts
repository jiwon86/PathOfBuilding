// 크래프팅 시뮬레이터 전용 Web Worker 지연 생성·작업 진행률·취소 관리 React 훅.
import { useCallback, useEffect, useRef, useState } from "react";
import type { CraftWorkerRequest, CraftWorkerResponse } from "./craftSim.worker";
import type { PrngState } from "./prng";
import type {
  CraftAction,
  CraftItemState,
  CraftRulesBundle,
  CraftSpendEntry,
  CraftTargetCondition,
} from "./types";

export interface MonteCarloSummary {
  trials: number;
  successCount: number;
  successRate: number;
  meanAttemptsOnSuccess: number | null;
  p50AttemptsOnSuccess: number | null;
  p90AttemptsOnSuccess: number | null;
  meanSpendAllTrials: Record<string, number>;
}

export interface AutoRollResult {
  hit: boolean;
  attempts: number;
  stoppedReason?: string;
  item: CraftItemState;
  prngState: PrngState;
  totalSpend: Record<string, CraftSpendEntry>;
}

export function useCraftWorker(bundle: CraftRulesBundle | null) {
  const workerRef = useRef<Worker | null>(null);
  const jobIdRef = useRef(1);
  const activeJobRef = useRef<number | null>(null);
  const onAutoRollDoneRef = useRef<((res: AutoRollResult) => void) | null>(null);

  const [running, setRunning] = useState(false);
  const [progress, setProgress] = useState<{ completed: number; total: number } | null>(null);
  const [monteCarloResult, setMonteCarloResult] = useState<MonteCarloSummary | null>(null);
  const [workerError, setWorkerError] = useState<string | null>(null);

  const ensureWorker = useCallback(() => {
    if (workerRef.current) return workerRef.current;
    const w = new Worker(new URL("./craftSim.worker.ts", import.meta.url), { type: "module" });
    w.onmessage = (ev: MessageEvent<CraftWorkerResponse>) => {
      const msg = ev.data;
      if (activeJobRef.current !== null && msg.jobId !== activeJobRef.current) return;
      if (msg.type === "progress") {
        setProgress({ completed: msg.completed, total: msg.total });
        return;
      }
      activeJobRef.current = null;
      setRunning(false);
      setProgress(null);
      if (msg.type === "error") {
        setWorkerError(msg.message);
      } else if (msg.type === "auto_roll_done") {
        onAutoRollDoneRef.current?.({
          hit: msg.hit,
          attempts: msg.attempts,
          stoppedReason: msg.stoppedReason,
          item: msg.item,
          prngState: msg.prngState,
          totalSpend: msg.totalSpend,
        });
      } else if (msg.type === "monte_carlo_done") {
        setMonteCarloResult({
          trials: msg.trials,
          successCount: msg.successCount,
          successRate: msg.successRate,
          meanAttemptsOnSuccess: msg.meanAttemptsOnSuccess,
          p50AttemptsOnSuccess: msg.p50AttemptsOnSuccess,
          p90AttemptsOnSuccess: msg.p90AttemptsOnSuccess,
        meanSpendAllTrials: msg.meanSpendAllTrials,
        });
      }
    };
    if (bundle) {
      w.postMessage({ type: "init", bundle } satisfies CraftWorkerRequest);
    }
    workerRef.current = w;
    return w;
  }, [bundle]);

  useEffect(() => {
    if (bundle && workerRef.current) {
      workerRef.current.postMessage({ type: "init", bundle } satisfies CraftWorkerRequest);
    }
  }, [bundle]);

  useEffect(() => {
    return () => {
      workerRef.current?.terminate();
      workerRef.current = null;
    };
  }, []);

  const cancel = useCallback(() => {
    const jid = activeJobRef.current;
    if (jid !== null && workerRef.current) {
      workerRef.current.postMessage({ type: "cancel", jobId: jid } satisfies CraftWorkerRequest);
    }
    activeJobRef.current = null;
    setRunning(false);
    setProgress(null);
  }, []);

  const runAutoRoll = useCallback(
    (
      params: {
        item: CraftItemState;
        action: CraftAction;
        armedOmenIds: string[];
        rearmOmensEachStep: boolean;
        target: CraftTargetCondition;
        maxAttempts: number;
        prngState: PrngState;
      },
      onDone: (res: AutoRollResult) => void,
    ) => {
      if (!bundle) return;
      const w = ensureWorker();
      const jobId = jobIdRef.current++;
      activeJobRef.current = jobId;
      onAutoRollDoneRef.current = onDone;
      setWorkerError(null);
      setRunning(true);
      setProgress({ completed: 0, total: params.maxAttempts });
      w.postMessage({
        type: "auto_roll",
        jobId,
        ...params,
      } satisfies CraftWorkerRequest);
    },
    [bundle, ensureWorker],
  );

  const runMonteCarlo = useCallback(
    (params: {
      item: CraftItemState;
      action: CraftAction;
      armedOmenIds: string[];
      rearmOmensEachStep: boolean;
      target: CraftTargetCondition;
      maxAttemptsPerTrial: number;
      trials: number;
    }) => {
      if (!bundle) return;
      const w = ensureWorker();
      const jobId = jobIdRef.current++;
      activeJobRef.current = jobId;
      setWorkerError(null);
      setRunning(true);
      setProgress({ completed: 0, total: params.trials });
      w.postMessage({
        type: "monte_carlo",
        jobId,
        ...params,
      } satisfies CraftWorkerRequest);
    },
    [bundle, ensureWorker],
  );

  return {
    running,
    progress,
    monteCarloResult,
    clearMonteCarlo: () => setMonteCarloResult(null),
    workerError,
    runAutoRoll,
    runMonteCarlo,
    cancel,
  };
}
