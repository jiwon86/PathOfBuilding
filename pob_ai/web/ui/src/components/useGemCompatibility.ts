import { useEffect, useState } from "react";
import { api } from "../api";
import type { CompatibleSupportsResponse } from "../types";

type Result =
  | { key: string; status: "ready"; data: CompatibleSupportsResponse }
  | { key: string; status: "failed"; error: unknown };

export function useGemCompatibility(
  sid: string, group: number | null, replaceIndex: number | undefined, buildVersion: string,
) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<Result | null>(null);
  const key = JSON.stringify([sid, group, replaceIndex, buildVersion, attempt]);

  useEffect(() => {
    if (group === null) {
      setResult(null);
      return;
    }
    const controller = new AbortController();
    void api.compatibleSupports(sid, group, replaceIndex, controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setResult({ key, status: "ready", data });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) setResult({ key, status: "failed", error });
      },
    );
    return () => controller.abort();
  }, [sid, group, replaceIndex, key]);

  // 그룹·소켓이 바뀐 첫 렌더부터 이전 판정으로 젬을 장착할 수 없게 한다.
  return {
    result: result?.key === key ? result : null,
    retry: () => setAttempt((n) => n + 1),
    key,
  };
}
