// 정복전 아틀라스 읽기 전용 API 클라이언트. 전황·이력은 ETag(If-None-Match)로 변경이 없으면 304를 받는다.

import { ApiError, requestJson } from "../api";
import type {
  WarCastleDetailResponse,
  WarHistoryResponse,
  WarHistoryWindow,
  WarStateResponse,
} from "./types";

export interface WarFetchOptions {
  signal?: AbortSignal;
  /** 직전 응답의 ETag 헤더 값(따옴표 포함 그대로). */
  etag?: string | null;
}

/** 304면 data가 null이고 notModified가 true다. 호출자는 이전 데이터를 그대로 쓴다. */
export type WarConditionalResult<T> =
  | { notModified: false; data: T; etag: string | null }
  | { notModified: true; data: null; etag: string | null };

async function readErrorMessage(res: Response): Promise<string> {
  const body = (await res.json().catch(() => null)) as { error?: unknown } | null;
  return body && typeof body.error === "string" && body.error.trim() ? body.error : `요청 실패 (HTTP ${res.status})`;
}

async function fetchConditional<T>(
  url: string,
  options: WarFetchOptions,
  assertShape: (value: unknown) => asserts value is T,
): Promise<WarConditionalResult<T>> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.etag) headers["If-None-Match"] = options.etag;
  // 브라우저 HTTP 캐시가 304를 200으로 바꿔 끼우지 않도록 직접 검증한다.
  const res = await fetch(url, { credentials: "same-origin", cache: "no-store", headers, signal: options.signal });
  const etag = res.headers.get("ETag");
  if (res.status === 304) {
    if (!options.etag) throw new ApiError("조건부 요청을 보내지 않았는데 304 응답을 받았습니다.", 304);
    return { notModified: true, data: null, etag: etag ?? options.etag };
  }
  if (!res.ok) throw new ApiError(await readErrorMessage(res), res.status);
  let data: unknown;
  try {
    data = await res.json();
  } catch {
    throw new ApiError("정복전 응답이 JSON이 아닙니다.", res.status);
  }
  assertShape(data);
  return { notModified: false, data, etag };
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function assertWarState(value: unknown): asserts value is WarStateResponse {
  if (
    !isObject(value) ||
    !isObject(value.meta) ||
    !isObject(value.meta.bounds) ||
    !isObject(value.factions) ||
    !Array.isArray(value.castles) ||
    !Array.isArray(value.lords) ||
    !Array.isArray(value.fortresses) ||
    !Array.isArray(value.recentCaptures) ||
    !Array.isArray(value.recentEvents) ||
    !isObject(value.historySummary)
  ) {
    throw new ApiError("정복전 전황 응답 형식이 계약과 다릅니다.", 502);
  }
}

function assertWarHistory(value: unknown): asserts value is WarHistoryResponse {
  if (
    !isObject(value) ||
    (value.window !== "24h" && value.window !== "7d") ||
    !Array.isArray(value.frames) ||
    !Array.isArray(value.events) ||
    !isObject(value.summary)
  ) {
    throw new ApiError("정복전 이력 응답 형식이 계약과 다릅니다.", 502);
  }
}

/** 현재 전황. 아직 한 번도 수집하지 못했으면 503 ApiError. */
export function fetchWarState(options: WarFetchOptions = {}): Promise<WarConditionalResult<WarStateResponse>> {
  return fetchConditional("/api/war/state", options, assertWarState);
}

/** 기간(24h/7d) 안의 타임랩스 프레임과 이벤트. */
export function fetchWarHistory(
  window: WarHistoryWindow,
  options: WarFetchOptions = {},
): Promise<WarConditionalResult<WarHistoryResponse>> {
  return fetchConditional(`/api/war/history?window=${window}`, options, assertWarHistory);
}

/** 성채 상세. 없는 번호는 404, 형식이 틀린 번호는 400 ApiError. */
export async function fetchWarCastleDetail(
  index: number,
  options: { signal?: AbortSignal } = {},
): Promise<WarCastleDetailResponse> {
  if (!Number.isInteger(index) || index < 0 || index > 99) {
    throw new ApiError("성채 번호는 0부터 99까지의 정수여야 합니다.", 400);
  }
  const data = await requestJson<unknown>(`/api/war/castle/${index}`, {
    cache: "no-store",
    signal: options.signal,
  });
  if (!isObject(data) || !isObject(data.castle) || !Array.isArray(data.neighbors) || !Array.isArray(data.events) || !Array.isArray(data.lordCastles)) {
    throw new ApiError("정복전 성채 응답 형식이 계약과 다릅니다.", 502);
  }
  return data as unknown as WarCastleDetailResponse;
}
