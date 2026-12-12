import { useEffect, useRef, useState } from "react";
import { api, requestJson } from "../api";
import type { GameId, TreeLayout } from "../types";
import type { DbAffixesData, DbCategory, DbGemDetail, DbHistory, DbIndex, DbItemDetail, DbPatchDiff, DbSocketableDetail } from "./types";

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

// 스키마 확장(v5: PoE 2 젬링 리저네어 추가 퀄리티 altQualityStats·1.0 젬링 변경 이력) 배포 시 CDN/브라우저 구 캐시를 즉시 우회한다.
export const indexPath = (game: GameId) => "/api/db/" + game + "/index?v=5";
export async function readIndex(game: GameId, signal: AbortSignal) {
  const index = await requestJson<DbIndex>(indexPath(game), { signal });
  if (index.schemaVersion !== 1 || index.game !== game) throw new Error("Unsupported PoB database index");
  setEdition(game, [index.historyMeta?.latestSnapshotId, index.pobVersion, index.treeVersion].join("/"));
  return index;
}
// 스키마 확장(v5: 패치 디프 아이콘·한글명·구분 메타 일관 첨부 및 절대 정수 필드 numericPct 제거) 배포 시 CDN 구 캐시 우회
export const historyPath = (game: GameId) => "/api/db/" + game + "/history?v=5";
export const affixesPath = (game: GameId) => "/api/db/" + game + "/affixes?v=2";
export const diffPath = (game: GameId, from: string, to: string) =>
  "/api/db/" + game + "/diff?" + new URLSearchParams({ from, to, v: "2" });

function validDiff(diff: DbPatchDiff | null | undefined, game: GameId) {
  return diff?.schemaVersion === 1 && diff.game === game && typeof diff.fromSnapshotId === "string"
    && typeof diff.toSnapshotId === "string" && diff.counts && Array.isArray(diff.entries)
    && diff.entries.every(e => e && typeof e.id === "string" && Array.isArray(e.changes));
}
export async function readHistory(game: GameId, signal: AbortSignal) {
  const archive = await requestJson<DbHistory>(historyPath(game), { signal });
  if (archive?.schemaVersion !== 1 || archive.game !== game || !Array.isArray(archive.snapshots)
    || !archive.snapshots.every(s => s && typeof s.snapshotId === "string" && Number.isFinite(s.capturedAt) && s.counts
      && [s.counts.items, s.counts.gems, s.counts.passives, s.counts.socketables].every(Number.isFinite))
    || (archive.latestDiff != null && !validDiff(archive.latestDiff, game))
    || (archive.clientGemDiff != null && !validDiff(archive.clientGemDiff, game))) {
    throw new Error("Unsupported PoB patch history response");
  }
  return archive;
}
export async function readPatchDiff(game: GameId, from: string, to: string, signal: AbortSignal) {
  const diff = await requestJson<DbPatchDiff>(diffPath(game, from, to), { signal });
  if (!validDiff(diff, game) || diff.fromSnapshotId !== from || diff.toSnapshotId !== to) {
    throw new Error("Unsupported PoB patch comparison response");
  }
  return diff;
}
export async function readAffixes(game: GameId, signal: AbortSignal) {
  const data = await requestJson<DbAffixesData>(affixesPath(game), { signal });
  if (data?.schemaVersion !== 1 || data.game !== game || !Array.isArray(data.families) || !Array.isArray(data.itemTypes)) {
    throw new Error("Unsupported PoB affixes response");
  }
  return data;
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
const MAX_DETAILS = 200;
const details = new Map<string, DbDetail>();
interface Pending { controller: AbortController; users: number; promise: Promise<DbDetail> }
const inflight = new Map<string, Pending>();
const editions = new Map<GameId, string>();

function setEdition(game: GameId, edition: string) {
  const prev = editions.get(game);
  if (prev && prev !== edition) {
    const prefix = "/api/db/" + game + "/";
    for (const key of details.keys()) if (key.startsWith(prefix)) details.delete(key);
    for (const [key, pending] of inflight) if (key.startsWith(prefix)) {
      inflight.delete(key); pending.controller.abort();
    }
  }
  editions.set(game, edition);
}
async function fetchDetail(path: string, category: DbCategory, signal: AbortSignal): Promise<DbDetail> {
  if (category === "items") return { category, value: await requestJson<DbItemDetail>(path, { signal }) };
  if (category === "gems") return { category, value: await requestJson<DbGemDetail>(path, { signal }) };
  return { category: "socketables", value: await requestJson<DbSocketableDetail>(path, { signal }) };
}
function getDetail(path: string, category: DbCategory, signal: AbortSignal) {
  const hit = details.get(path);
  if (hit) { details.delete(path); details.set(path, hit); return Promise.resolve(hit); }
  let pending = inflight.get(path);
  if (!pending) {
    const controller = new AbortController();
    const promise = fetchDetail(path, category, controller.signal).then(detail => {
      if (!controller.signal.aborted) {
        if (details.size >= MAX_DETAILS) details.delete(details.keys().next().value!);
        details.set(path, detail);
      }
      return detail;
    }).finally(() => { if (inflight.get(path)?.controller === controller) inflight.delete(path); });
    pending = { controller, promise, users: 0 };
    inflight.set(path, pending);
  }
  const entry = pending;
  entry.users++;
  // A click unmounts the preview and mounts the dock in the same React commit.
  const release = () => {
    if (--entry.users !== 0) return;
    queueMicrotask(() => {
      if (entry.users === 0 && inflight.get(path) === entry) { inflight.delete(path); entry.controller.abort(); }
    });
  };
  signal.addEventListener("abort", release, { once: true });
  return entry.promise.finally(() => signal.removeEventListener("abort", release));
}
export function detailPath(game: GameId, category: DbCategory, id: string) {
  return "/api/db/" + game + "/" + category + "/" + encodeURIComponent(id) + "?v=4";
}
export function isDetailCached(game: GameId, category: DbCategory, id: string) {
  return details.has(detailPath(game, category, id));
}
export function useDbDetail(game: GameId, category: DbCategory, id?: string) {
  const path = id && category !== "passives" ? detailPath(game, category, id) : null;
  const request = useDbResource<DbDetail>(path, signal => getDetail(path!, category, signal));
  const cached = path ? details.get(path) : undefined;
  return cached ? { ...request, data: cached, loading: false, error: undefined } : request;
}
