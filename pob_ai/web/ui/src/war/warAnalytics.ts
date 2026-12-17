// 정복전 아틀라스 클라이언트 분석: 타임랩스 프레임 복원, 점령 연대기 재구성, 공성 타겟 파인더, 관심 목록 저장.
// 전선 판정은 백엔드 war_service._graph와 같은 규칙을 쓴다(중립 이웃은 세지 않고, 중립지는 전선이 아니다).

import type {
  WarCastle,
  WarChronicleStep,
  WarEvent,
  WarFaction,
  WarFactionCode,
  WarFactionCounts,
  WarHistoryFrame,
  WarTargetFilter,
  WarWatchlist,
} from "./types";

const CODE_TO_FACTION: Record<WarFactionCode, WarFaction> = {
  E: "Ezomyte",
  M: "Maraketh",
  K: "Karui",
  N: "Neutral",
};

/** 타임랩스 프레임의 세력 코드를 세력으로 바꾼다. 모르는 코드는 계약 위반이므로 예외를 던진다. */
export function decodeFactionCode(code: string): WarFaction {
  const faction = CODE_TO_FACTION[code as WarFactionCode];
  if (!faction) throw new Error(`알 수 없는 정복전 세력 코드: ${JSON.stringify(code)}`);
  return faction;
}

export function emptyFactionCounts(): WarFactionCounts {
  return { Ezomyte: 0, Maraketh: 0, Karui: 0, Neutral: 0 };
}

export function countFactions(castles: readonly WarCastle[]): WarFactionCounts {
  const counts = emptyFactionCounts();
  for (const castle of castles) counts[castle.faction] += 1;
  return counts;
}

/**
 * 성채 목록 안에서 전선·이웃 수를 다시 계산한다. 목록에 없는 이웃은 그 시점에 없던 성채로 보고 세지 않는다.
 * 규칙은 백엔드와 같다: 아군은 같은 세력 이웃 수, 적은 중립이 아닌 이웃 중 아군이 아닌 수, 중립지는 적 0.
 */
export function recomputeFrontlines(castles: readonly WarCastle[]): WarCastle[] {
  const byIndex = new Map(castles.map((castle) => [castle.index, castle]));
  return castles.map((castle) => {
    let friendly = 0;
    let hostile = 0;
    for (const neighborIndex of castle.adjacentIndices) {
      const neighbor = byIndex.get(neighborIndex);
      if (!neighbor || neighbor.isNeutral) continue;
      if (neighbor.faction === castle.faction) friendly += 1;
      else hostile += 1;
    }
    const enemies = castle.isNeutral ? 0 : hostile;
    return { ...castle, friendlyNeighborCount: friendly, enemyNeighborCount: enemies, isFrontline: enemies > 0 };
  });
}

function asNeutral(castle: WarCastle): WarCastle {
  return {
    ...castle,
    faction: "Neutral",
    account: null,
    captured: null,
    relativeStrength: 0,
    commanders: 0,
    flags: {},
    underAttack: false,
    isNeutral: true,
  };
}

export interface WarTimelapseView {
  castles: WarCastle[];
  /** 직전 프레임과 세력이 달라진 성채. 직전 프레임에 없던 성채는 중립에서 바뀐 것으로 본다(백엔드 이벤트 규칙과 같다). */
  flippedIndices: Set<number>;
  /** 현재 지도에는 있지만 이 프레임에는 기록이 없는 성채. 지도에서 빠진다. */
  missingIndices: number[];
}

/**
 * 기록 프레임 한 장을 현재 지도(좌표·인접 관계) 위에 겹친다.
 * 프레임에는 세력·방어력·사령관·군주·공격 여부만 있으므로 점령 시각은 같은 군주가 그 시점 이전에 점령한 경우에만 남기고,
 * flags는 공격 여부만 복원한다.
 */
export function resolveTimelapseCastles(
  base: readonly WarCastle[],
  frame: WarHistoryFrame,
  prevFrame?: WarHistoryFrame | null,
): WarTimelapseView {
  const frameTime = Date.parse(frame.capturedAt);
  if (!Number.isFinite(frameTime)) throw new Error(`정복전 프레임 시각을 해석할 수 없습니다: ${frame.capturedAt}`);
  const castles: WarCastle[] = [];
  const missingIndices: number[] = [];
  for (const castle of base) {
    const tuple = frame.castles[String(castle.index)];
    if (!tuple) {
      missingIndices.push(castle.index);
      continue;
    }
    const [code, strength, commanders, account, underAttackBit] = tuple;
    const faction = decodeFactionCode(code);
    const sameHolder = castle.faction === faction && castle.account === account;
    const capturedMs = castle.captured === null ? Number.NaN : Date.parse(castle.captured);
    const underAttack = underAttackBit === 1;
    castles.push({
      ...castle,
      faction,
      account,
      relativeStrength: strength,
      commanders,
      underAttack,
      flags: underAttack ? { UnderAttack: true } : {},
      isNeutral: faction === "Neutral",
      captured: sameHolder && capturedMs <= frameTime ? castle.captured : null,
    });
  }
  const flippedIndices = new Set<number>();
  if (prevFrame) {
    for (const castle of castles) {
      const prevCode = prevFrame.castles[String(castle.index)]?.[0] ?? "N";
      if (decodeFactionCode(prevCode) !== castle.faction) flippedIndices.add(castle.index);
    }
  }
  return { castles: recomputeFrontlines(castles), flippedIndices, missingIndices };
}

/**
 * 점령 연대기: 현재 성채들을 공식 점령 시각 순서로 다시 칠하는 재구성이다(실제 기록이 아님).
 * 점령된 성채를 시간순으로 최대 maxSteps 묶음으로 나누고, 각 단계는 그때까지 점령된 성채만 현재 소유로 그린다.
 * 공격 여부는 현재 상태이므로 마지막 단계에서만 보여 주고, 마지막 단계는 현재 지도와 같다.
 */
export function buildChronicleSteps(castles: readonly WarCastle[], maxSteps = 60): WarChronicleStep[] {
  if (!Number.isInteger(maxSteps) || maxSteps < 1) throw new Error(`연대기 단계 수가 잘못되었습니다: ${maxSteps}`);
  const captured = castles
    .filter((castle) => !castle.isNeutral)
    .map((castle) => {
      const ms = castle.captured === null ? Number.NaN : Date.parse(castle.captured);
      if (!Number.isFinite(ms)) {
        throw new Error(`점령된 성채 #${castle.index}의 점령 시각이 없습니다: ${String(castle.captured)}`);
      }
      return { castle, ms };
    })
    .sort((a, b) => a.ms - b.ms || a.castle.index - b.castle.index);
  if (captured.length === 0) return [];

  const stepCount = Math.min(maxSteps, captured.length);
  const steps: WarChronicleStep[] = [];
  const shown = new Set<number>();
  let cursor = 0;
  for (let step = 0; step < stepCount; step += 1) {
    // 남은 성채를 남은 단계에 고르게 나눈다.
    const end = Math.round(((step + 1) * captured.length) / stepCount);
    const group = captured.slice(cursor, end);
    cursor = end;
    for (const entry of group) shown.add(entry.castle.index);
    const last = step === stepCount - 1;
    const drawn = castles.map((castle) => {
      if (castle.isNeutral) return castle;
      if (!shown.has(castle.index)) return asNeutral(castle);
      return last ? castle : { ...castle, underAttack: false, flags: {} };
    });
    const resolved = last ? drawn : recomputeFrontlines(drawn);
    steps.push({
      timestamp: group[group.length - 1].castle.captured as string,
      capturedIndices: group.map((entry) => entry.castle.index),
      factions: countFactions(resolved),
      castles: resolved,
    });
  }
  return steps;
}

export const DEFAULT_TARGET_FILTER: WarTargetFilter = {
  faction: "all",
  maxStrength: 1,
  minCommanders: 0,
  maxCommanders: null,
  frontlineOnly: false,
  underAttackOnly: false,
  query: "",
};

const CASTLE_QUERY_RE = /^#?(\d{1,3})$/;

/** 검색어가 성채 번호인지, 계정 일부인지 판별해 성채 한 곳과 맞춰 본다. */
export function matchesWarQuery(castle: Pick<WarCastle, "index" | "account">, query: string): boolean {
  const trimmed = query.trim();
  if (!trimmed) return true;
  const numeric = CASTLE_QUERY_RE.exec(trimmed);
  if (numeric) return castle.index === Number(numeric[1]);
  return castle.account !== null && castle.account.toLowerCase().includes(trimmed.toLowerCase());
}

/**
 * 공성 타겟: 군주가 있는 성채만 대상으로 하며(faction이 "Neutral"이면 미점령지만), 조건을 거른 뒤
 * 공격받는 중 → 전선 → 낮은 방어력 → 많은 사령관(값진 목표) → 번호 순으로 정렬한다.
 */
export function filterSiegeTargets(castles: readonly WarCastle[], filter: WarTargetFilter): WarCastle[] {
  return castles
    .filter((castle) => {
      if (filter.faction === "all") {
        if (castle.isNeutral) return false;
      } else if (castle.faction !== filter.faction) {
        return false;
      }
      if (filter.maxStrength < 1 && castle.relativeStrength > filter.maxStrength) return false;
      if (castle.commanders < filter.minCommanders) return false;
      if (filter.maxCommanders !== null && castle.commanders > filter.maxCommanders) return false;
      if (filter.frontlineOnly && !castle.isFrontline) return false;
      if (filter.underAttackOnly && !castle.underAttack) return false;
      return matchesWarQuery(castle, filter.query);
    })
    .sort(
      (a, b) =>
        Number(b.underAttack) - Number(a.underAttack) ||
        Number(b.isFrontline) - Number(a.isFrontline) ||
        a.relativeStrength - b.relativeStrength ||
        b.commanders - a.commanders ||
        a.index - b.index,
    );
}

/** 관심 목록 저장 키. 형식을 바꾸면 버전을 올린다. */
export const WAR_WATCHLIST_STORAGE_KEY = "pobagent.war.watchlist.v1";
const WATCH_CASTLE_LIMIT = 100;
const WATCH_ACCOUNT_LIMIT = 50;
const WATCH_ACCOUNT_MAX_LENGTH = 64;

export function emptyWarWatchlist(): WarWatchlist {
  return { castles: [], accounts: [] };
}

function normalizeWatchlist(raw: unknown): WarWatchlist | null {
  if (!raw || typeof raw !== "object") return null;
  const { castles, accounts } = raw as { castles?: unknown; accounts?: unknown };
  if (!Array.isArray(castles) || !Array.isArray(accounts)) return null;
  const castleSet = new Set<number>();
  for (const value of castles) {
    if (!Number.isInteger(value) || (value as number) < 0 || (value as number) > 999) return null;
    castleSet.add(value as number);
  }
  const accountSet = new Set<string>();
  for (const value of accounts) {
    if (typeof value !== "string" || !value.trim() || value.length > WATCH_ACCOUNT_MAX_LENGTH) return null;
    accountSet.add(value);
  }
  return {
    castles: [...castleSet].slice(0, WATCH_CASTLE_LIMIT),
    accounts: [...accountSet].slice(0, WATCH_ACCOUNT_LIMIT),
  };
}

type WatchlistReader = Pick<Storage, "getItem">;
type WatchlistWriter = Pick<Storage, "setItem">;

/**
 * 저장된 관심 목록을 읽는다. 저장값이 없으면 빈 목록이다.
 * 저장값이 깨졌으면 경고를 남기고 빈 목록으로 시작한다(선택 기능이라 페이지 전체를 막지 않는다).
 */
export function loadWarWatchlist(storage: WatchlistReader = globalThis.localStorage): WarWatchlist {
  const raw = storage.getItem(WAR_WATCHLIST_STORAGE_KEY);
  if (raw === null) return emptyWarWatchlist();
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    parsed = null;
  }
  const normalized = normalizeWatchlist(parsed);
  if (!normalized) {
    console.warn("[war] 저장된 관심 목록 형식이 잘못되어 빈 목록으로 시작합니다.");
    return emptyWarWatchlist();
  }
  return normalized;
}

/** 관심 목록을 저장한다. 저장소 오류(용량 초과, 차단)는 호출자에게 그대로 던진다. */
export function saveWarWatchlist(watchlist: WarWatchlist, storage: WatchlistWriter = globalThis.localStorage): void {
  storage.setItem(WAR_WATCHLIST_STORAGE_KEY, JSON.stringify(watchlist));
}

/** 성채를 관심 목록에 넣거나 뺀 새 목록. 상한을 넘으면 가장 오래 등록한 항목부터 밀려난다. */
export function toggleWatchCastle(watchlist: WarWatchlist, index: number): WarWatchlist {
  if (watchlist.castles.includes(index)) {
    return { ...watchlist, castles: watchlist.castles.filter((value) => value !== index) };
  }
  return { ...watchlist, castles: [...watchlist.castles, index].slice(-WATCH_CASTLE_LIMIT) };
}

/** 계정을 관심 목록에 넣거나 뺀 새 목록. */
export function toggleWatchAccount(watchlist: WarWatchlist, account: string): WarWatchlist {
  if (watchlist.accounts.includes(account)) {
    return { ...watchlist, accounts: watchlist.accounts.filter((value) => value !== account) };
  }
  return { ...watchlist, accounts: [...watchlist.accounts, account].slice(-WATCH_ACCOUNT_LIMIT) };
}

/** 관심 성채 또는 관심 군주가 관련된 이벤트를 성채별로 최신 1건씩 모은다(이벤트는 최신순으로 받는다). */
export function watchlistAlerts(watchlist: WarWatchlist, events: readonly WarEvent[]): Map<number, WarEvent> {
  const castles = new Set(watchlist.castles);
  const accounts = new Set(watchlist.accounts);
  const alerts = new Map<number, WarEvent>();
  for (const event of events) {
    if (alerts.has(event.castleIndex)) continue;
    const related =
      castles.has(event.castleIndex) ||
      (event.prevAccount !== null && accounts.has(event.prevAccount)) ||
      (event.newAccount !== null && accounts.has(event.newAccount));
    if (related) alerts.set(event.castleIndex, event);
  }
  return alerts;
}
