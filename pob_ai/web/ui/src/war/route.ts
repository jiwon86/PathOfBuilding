// 정복전 아틀라스(/war) 라우트 판별과 딥링크 쿼리(?castle=18, ?account=이름#1234, ?faction=Ezomyte) 파싱·생성.

import type { WarFaction } from "./types";

export const WAR_ROUTE_PATH = "/war";

const WAR_FACTIONS: readonly WarFaction[] = ["Ezomyte", "Maraketh", "Karui", "Neutral"];

// 성채 번호는 백엔드 /api/war/castle과 같은 0~99다. 앞자리 0이나 부호, 소수는 딥링크로 받지 않는다.
const CASTLE_PARAM_RE = /^(0|[1-9][0-9]?)$/;

// 계정 표기는 "이름#1234" 형식이며 길이 상한만 둔다(다국어 이름 허용).
const ACCOUNT_MAX_LENGTH = 64;

export interface WarQuery {
  castle: number | null;
  account: string | null;
  faction: WarFaction | null;
}

/** 현재 경로가 정복전 아틀라스(/war 또는 /war/...)인지 판별한다. */
export function isWarPath(pathname: string): boolean {
  const clean = (pathname.split(/[?#]/)[0] ?? "").replace(/\/+$/, "") || "/";
  return clean === WAR_ROUTE_PATH || clean.startsWith(`${WAR_ROUTE_PATH}/`);
}

function parseFaction(raw: string | null): WarFaction | null {
  if (!raw) return null;
  const lowered = raw.trim().toLowerCase();
  return WAR_FACTIONS.find((faction) => faction.toLowerCase() === lowered) ?? null;
}

function parseAccount(raw: string | null): string | null {
  if (raw === null) return null;
  const trimmed = raw.trim();
  if (!trimmed || trimmed.length > ACCOUNT_MAX_LENGTH) return null;
  // 제어 문자가 섞인 값은 딥링크로 받지 않는다.
  if (/[\u0000-\u001F\u007F]/.test(trimmed)) return null;
  return trimmed;
}

/** location.search(앞의 "?" 유무 무관)에서 딥링크 값을 읽는다. 형식에 맞지 않는 값은 null이다. */
export function parseWarQuery(search: string): WarQuery {
  const params = new URLSearchParams(search.startsWith("?") ? search.slice(1) : search);
  const castleRaw = params.get("castle");
  const castle = castleRaw !== null && CASTLE_PARAM_RE.test(castleRaw.trim()) ? Number(castleRaw.trim()) : null;
  return {
    castle,
    account: parseAccount(params.get("account")),
    faction: parseFaction(params.get("faction")),
  };
}

/** 딥링크 경로를 만든다. 값이 없는 항목은 생략하며 계정의 "#"은 %23으로 인코딩된다. */
export function buildWarUrl(params: {
  castle?: number | null;
  account?: string | null;
  faction?: WarFaction | null;
}): string {
  const search = new URLSearchParams();
  if (params.castle !== undefined && params.castle !== null && CASTLE_PARAM_RE.test(String(params.castle))) {
    search.set("castle", String(params.castle));
  }
  if (params.account) search.set("account", params.account);
  if (params.faction) search.set("faction", params.faction);
  const query = search.toString();
  return query ? `${WAR_ROUTE_PATH}?${query}` : WAR_ROUTE_PATH;
}
