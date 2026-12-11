import { useEffect, useRef, useState } from "react";
import { api, requestJson } from "../api";
import type { GameId, TreeLayout } from "../types";
import type { DbCategory, DbGemDetail, DbIndex, DbItemDetail, DbSocketableDetail } from "./types";

type Result<T> = { key: string; data: T; error?: undefined } | { key: string; error: unknown; data?: undefined };

// 키가 바뀐 렌더부터 이전 응답을 숨긴다. 공용 트리 캐시처럼 취소할 수 없는 요청도 결과를 뒤섞지 않는다.
export function useDbResource<T>(key: string | null, read: (signal: AbortSignal) => Promise<T>) {
  const [attempt, setAttempt] = useState(0);
  const [value, setValue] = useState<Result<T> | null>(null);
  const load = useRef(read);
  load.current = read;
  const requestKey = JSON.stringify([key, attempt]);
  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    void load.current(controller.signal).then(
      data => { if (!controller.signal.aborted) setValue({ key: requestKey, data }); },
      error => { if (!controller.signal.aborted) setValue({ key: requestKey, error }); },
    );
    return () => controller.abort();
  }, [key, requestKey]);
  const current = key && value?.key === requestKey ? value : null;
  return { data: current?.data, error: current?.error, loading: Boolean(key && !current),
    retry: () => setAttempt(n => n + 1) };
}

export const indexPath = (game: GameId) => "/api/db/" + game + "/index";
export async function readIndex(game: GameId, signal: AbortSignal) {
  const index = await requestJson<DbIndex>(indexPath(game), { signal });
  if (index.schemaVersion !== 1 || index.game !== game) throw new Error("Unsupported PoB database index");
  return index;
}
export function useDbTree(game: GameId, version: string | undefined, enabled: boolean) {
  const latest = useRef<Partial<Record<GameId, string>>>({});
  const requested = version && latest.current[game] !== version ? version : undefined;
  return useDbResource<TreeLayout>(enabled ? [game, requested ?? ""].join("/") : null, async () => {
    const tree = await api.getStaticTreeLayout(game, requested);
    if (!requested) latest.current[game] = tree.treeVersion;
    return tree;
  });
}
export type DbDetail = { category: "items"; value: DbItemDetail } | { category: "gems"; value: DbGemDetail }
  | { category: "socketables"; value: DbSocketableDetail };
export function useDbDetail(game: GameId, category: DbCategory, id?: string) {
  const path = id && category !== "passives" ? "/api/db/" + game + "/" + category + "/" + encodeURIComponent(id) : null;
  return useDbResource<DbDetail>(path, async signal => {
    if (category === "items") return { category, value: await requestJson<DbItemDetail>(path!, { signal }) };
    if (category === "gems") return { category, value: await requestJson<DbGemDetail>(path!, { signal }) };
    return { category: "socketables", value: await requestJson<DbSocketableDetail>(path!, { signal }) };
  });
}
