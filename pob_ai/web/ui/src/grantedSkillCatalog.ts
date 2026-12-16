// 부여 스킬(Grants Skill) 문구 파싱, 선택형 전직 노드(variantOptions) 스탯 분리,
// 및 초경량 스킬 메타데이터(/api/db/{game}/skills-lookup) 온디맨드 캐시 유틸리티

import type { GameId, TreeVariantOption } from "./types";

export interface GrantedSkillLookupEntry {
  id: string;
  name: string;
  iconUrl?: string | null;
  color?: string | null;
}

export interface ParsedGrantedSkill {
  skillNameEn: string;
  levelText?: string;
}

const POB_TAG_RE = /\{[^}]+\}/g;
const TRAILING_MOD_TAG_RE =
  /\s*\((crafted|fractured|enchant|implicit|scourge|desecrated)\)\s*$/i;
const POE2_GRANTS_SKILL_RE =
  /^Grants Skill:\s*(?:Level\s+(\([+-]?\d+(?:\.\d+)?-[+-]?\d+(?:\.\d+)?\)|\d+)\s+)?(.+)$/i;
const POE1_GRANTS_SKILL_RE =
  /^Grants\s+(?:Level\s+(\d+)\s+)?(.+?)\s+Skill$/i;

export function normalizeSkillKey(text: string): string {
  return text.trim().replace(/\s+/g, " ").toLowerCase();
}

/**
 * PoB 영문 스탯 줄에서 부여 스킬 이름과 선택적 레벨 정보를 추출한다.
 * 매칭되지 않는 일반 능력치 줄이면 `null`을 반환한다.
 */
export function parseGrantedSkillLine(sourceEn: string): ParsedGrantedSkill | null {
  const clean = sourceEn
    .replace(POB_TAG_RE, "")
    .replace(TRAILING_MOD_TAG_RE, "")
    .replace(/\s+/g, " ")
    .trim();
  if (!clean) return null;

  const poe2Match = clean.match(POE2_GRANTS_SKILL_RE);
  if (poe2Match) {
    const skillNameEn = poe2Match[2].trim();
    if (!skillNameEn) return null;
    return {
      skillNameEn,
      ...(poe2Match[1] ? { levelText: poe2Match[1] } : {}),
    };
  }

  const poe1Match = clean.match(POE1_GRANTS_SKILL_RE);
  if (poe1Match) {
    const skillNameEn = poe1Match[2].trim();
    if (!skillNameEn) return null;
    return {
      skillNameEn,
      ...(poe1Match[1] ? { levelText: poe1Match[1] } : {}),
    };
  }

  return null;
}

/**
 * 선택형 전직 노드(isMultipleChoiceVariant)의 선택지들 사이에서
 * 공통 스탯 줄과 각 선택지 고유 스탯 줄을 분리한다.
 */
export function splitSharedVariantStats(options: readonly TreeVariantOption[]): {
  shared: string[];
  uniqueByEffect: Map<number, string[]>;
} {
  const uniqueByEffect = new Map<number, string[]>();
  if (options.length < 2) {
    for (const opt of options) uniqueByEffect.set(opt.effectId, opt.stats);
    return { shared: [], uniqueByEffect };
  }
  const counts = new Map<string, number>();
  for (const opt of options) {
    for (const line of new Set(opt.stats)) {
      counts.set(line, (counts.get(line) ?? 0) + 1);
    }
  }
  const shared = options[0].stats.filter((line) => counts.get(line) === options.length);
  const sharedSet = new Set(shared);
  for (const opt of options) {
    const diff = opt.stats.filter((line) => !sharedSet.has(line));
    uniqueByEffect.set(opt.effectId, diff.length > 0 ? diff : opt.stats);
  }
  return { shared, uniqueByEffect };
}

/**
 * 미할당 선택형 전직 노드의 `stats` 배열에서 PoB가 뒤에 이어붙인 선택지 목록 앞부분
 * (노드 자체 기본 설명·공통 효과 줄)만 추출한다.
 */
export function extractVariantBaseLines<T extends { text: string }>(
  rawLines: readonly T[],
  options: readonly TreeVariantOption[],
): T[] {
  if (!options.length) return [...rawLines];
  const firstOptKey = normalizeSkillKey(options[0].name);
  if (!firstOptKey) return [...rawLines];
  const firstIdx = rawLines.findIndex(
    (line) => normalizeSkillKey(line.text) === firstOptKey,
  );
  if (firstIdx < 0) return [...rawLines];
  return rawLines.slice(0, firstIdx);
}

type SkillsMap = ReadonlyMap<string, GrantedSkillLookupEntry>;

const cacheByGame = new Map<GameId, SkillsMap>();
const inflightByGame = new Map<GameId, Promise<SkillsMap | null>>();

export function peekGrantedSkillEntry(
  game: GameId,
  skillNameEn: string | null | undefined,
): GrantedSkillLookupEntry | null {
  if (!skillNameEn) return null;
  const map = cacheByGame.get(game);
  if (!map) return null;
  return map.get(normalizeSkillKey(skillNameEn)) ?? null;
}

export function ensureGrantedSkillsMap(game: GameId): Promise<SkillsMap | null> {
  const hit = cacheByGame.get(game);
  if (hit) return Promise.resolve(hit);
  const pending = inflightByGame.get(game);
  if (pending) return pending;

  let req: Promise<SkillsMap | null> | null = null;
  req = (async (): Promise<SkillsMap | null> => {
    try {
      // 아트워크 보강 번들(v8) 배포 시 구 브라우저·CDN 캐시를 즉시 우회한다.
      const res = await fetch(`/api/db/${encodeURIComponent(game)}/skills-lookup?v=8`, {
        credentials: "same-origin",
      });
      if (!res.ok) return null;
      const body = (await res.json()) as {
        skills?: Record<string, GrantedSkillLookupEntry>;
      };
      const rawSkills = body?.skills;
      if (!rawSkills || typeof rawSkills !== "object") return null;
      const next = new Map<string, GrantedSkillLookupEntry>();
      for (const [k, entry] of Object.entries(rawSkills)) {
        if (entry && typeof entry.id === "string" && typeof entry.name === "string") {
          next.set(normalizeSkillKey(k), entry);
        }
      }
      cacheByGame.set(game, next);
      return next;
    } catch {
      return null;
    } finally {
      if (inflightByGame.get(game) === req) {
        inflightByGame.delete(game);
      }
    }
  })();

  inflightByGame.set(game, req);
  return req;
}
