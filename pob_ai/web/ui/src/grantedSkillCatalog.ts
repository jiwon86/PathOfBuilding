// 부여 스킬(Grants Skill) 문구 파싱, 선택형 전직 노드(variantOptions) 스탯 분리,
// 및 초경량 스킬 메타데이터(/api/db/{game}/skills-lookup) 온디맨드 캐시·구독 유틸리티

import type { GameId, TreeVariantOption } from "./types";

export interface GrantedSkillLookupEntry {
  id: string;
  name: string;
  nameKo?: string | null;
  nameJa?: string | null;
  iconUrl?: string | null;
  color?: string | null;
  support?: boolean;
  granted?: boolean;
}

/**
 * 부여 스킬 줄의 문구 배치.
 * - `prefixed`: PoE 2 `Grants Skill: [Level N] X`처럼 "스킬 부여:" 라벨 뒤에 스킬이 온다.
 * - `inline`: PoE 1 `Grants Level 20 X`, `Grants X`처럼 문장 안에 스킬명이 들어간다.
 */
export type GrantedSkillLayout = "prefixed" | "inline";

export interface ParsedGrantedSkill {
  skillNameEn: string;
  layout: GrantedSkillLayout;
  levelText?: string;
  /** 스킬명 뒤의 영문 꼬리 문구(예: "Curse Aura during Effect", ", which will be used by Shaper Memory") */
  suffixText?: string;
}

export type GrantedSkillsMap = ReadonlyMap<string, GrantedSkillLookupEntry>;

const POB_TAG_RE = /\{[^}]+\}/g;
const TRAILING_MOD_TAG_RE =
  /\s*\((crafted|fractured|enchant|implicit|scourge|desecrated)\)\s*$/i;
const POE2_GRANTS_SKILL_RE =
  /^Grants Skill:\s*(?:Level\s+(\([+-]?\d+(?:\.\d+)?-[+-]?\d+(?:\.\d+)?\)|\d+)\s+)?(.+)$/i;
// PoE 1 3.30 문구는 "Grants Level 20 Barkskin"처럼 끝의 " Skill"이 없고, 옛 문구만 " Skill"로 끝난다.
// 소문자 "Grants level 20 Affliction"도 실제 유니크 문구에 있다.
const POE1_GRANTS_LEVEL_RE = /^Grants\s+level\s+(\d+)\s+(.+?)(?:\s+Skill)?$/i;
const POE1_GRANTS_LEGACY_SKILL_RE = /^Grants\s+(.+?)\s+Skill$/i;
// 레벨·라벨 없는 "Grants X"는 숫자·퍼센트·괄호·쉼표·콜론이 없는 대문자 시작 이름일 때만 후보가 된다.
const BARE_GRANTS_RE = /^Grants ([A-Z][^\d%(),:]*)$/;
const SKILL_NAME_RE = /^[A-Z][^\d%]*$/;
const GRANTS_PREFIX_RE = /^Grants\s/i;
// 꼬리 문구 판별에서 스킬명 안에도 쓰이는 연결어(Aspect of the Cat, Thirst for Blood 등)는 제외한다.
const SKILL_NAME_CONNECTOR_WORDS = new Set(["of", "the", "for", "and", "to"]);

export function normalizeSkillKey(text: string): string {
  return text.trim().replace(/\s+/g, " ").toLowerCase();
}

function cleanStatLine(sourceEn: string): string {
  return sourceEn
    .replace(POB_TAG_RE, "")
    .replace(TRAILING_MOD_TAG_RE, "")
    .replace(/\s+/g, " ")
    .trim();
}

/** 사전 엔트리가 칩으로 승격할 수 있는 실행 스킬(비보조)인지 판별한다. */
function isActiveSkillEntry(entry: GrantedSkillLookupEntry | undefined): boolean {
  return Boolean(entry) && entry?.support !== true;
}

/** 스킬명 뒤에 남은 문구가 이름의 일부가 아니라 설명 꼬리(쉼표 절, 소문자 서술어)인지 판별한다. */
function looksLikeQualifier(rest: string): boolean {
  if (rest.startsWith(",")) return true;
  return rest
    .split(/\s+/)
    .some((word) => /^[a-z]/.test(word) && !SKILL_NAME_CONNECTOR_WORDS.has(word));
}

/**
 * 사전에 있는 최장 접두 스킬명을 찾아 꼬리 문구와 분리한다.
 * 전체가 사전에 있거나 사전이 없으면 원문 전체를 이름으로 둔다.
 */
function splitKnownSkillName(
  text: string,
  skills: GrantedSkillsMap | null | undefined,
): { name: string; suffix?: string } {
  if (!skills || isActiveSkillEntry(skills.get(normalizeSkillKey(text)))) {
    return { name: text };
  }
  for (let cut = text.length - 1; cut > 0; cut -= 1) {
    if (text[cut] !== " " && text[cut] !== ",") continue;
    const name = text.slice(0, cut).trim();
    const suffix = text.slice(cut).trim();
    if (!name || !suffix) continue;
    if (!isActiveSkillEntry(skills.get(normalizeSkillKey(name)))) continue;
    if (!looksLikeQualifier(suffix)) continue;
    return { name, suffix };
  }
  return { name: text };
}

function explicitGrant(
  rawName: string,
  levelText: string | undefined,
  layout: GrantedSkillLayout,
  skills: GrantedSkillsMap | null | undefined,
): ParsedGrantedSkill | null {
  const trimmed = rawName.trim();
  if (!trimmed) return null;
  const { name, suffix } = splitKnownSkillName(trimmed, skills);
  return {
    skillNameEn: name,
    layout,
    ...(levelText ? { levelText } : {}),
    ...(suffix ? { suffixText: suffix } : {}),
  };
}

/**
 * 스탯 줄이 부여 스킬일 수 있어 스킬 사전이 필요한지 판별한다.
 * 명시 형식이거나 2단계 후보 모양(`Grants X`)일 때만 참이라, "Grants 46 Life per Enemy Hit" 같은
 * 줄만 있는 툴팁은 사전을 요청하지 않는다.
 */
export function mayGrantSkill(sourceEn: string): boolean {
  const clean = cleanStatLine(sourceEn);
  if (!GRANTS_PREFIX_RE.test(clean)) return false;
  return parseGrantedSkillLine(clean) !== null || BARE_GRANTS_RE.test(clean);
}

/**
 * PoB 영문 스탯 줄에서 부여 스킬 이름, 레벨, 꼬리 문구를 추출한다.
 *
 * 1단계(명시 형식, 사전 없이 확정): PoE 2 `Grants Skill: [Level N] X`,
 * PoE 1 `Grants Level N X[ Skill]`, 옛 PoE 1 `Grants X Skill`.
 * 사전이 있으면 최장 접두 스킬명으로 꼬리 문구를 `suffixText`로 분리한다.
 * 2단계(`Grants X`): 사전의 비보조 스킬명과 대소문자 무시로 정확히 같을 때만 인정한다.
 * `game`을 주면 그 게임의 명시 형식만 적용한다. 일반 능력치 줄이면 `null`을 반환한다.
 */
export function parseGrantedSkillLine(
  sourceEn: string,
  game?: GameId,
  skills?: GrantedSkillsMap | null,
): ParsedGrantedSkill | null {
  const clean = cleanStatLine(sourceEn);
  if (!GRANTS_PREFIX_RE.test(clean)) return null;

  if (game !== "poe1") {
    const poe2Match = POE2_GRANTS_SKILL_RE.exec(clean);
    if (poe2Match) return explicitGrant(poe2Match[2], poe2Match[1], "prefixed", skills);
  }

  if (game !== "poe2") {
    const levelMatch = POE1_GRANTS_LEVEL_RE.exec(clean);
    if (levelMatch) return explicitGrant(levelMatch[2], levelMatch[1], "inline", skills);
    const legacyMatch = POE1_GRANTS_LEGACY_SKILL_RE.exec(clean);
    if (legacyMatch && SKILL_NAME_RE.test(legacyMatch[1])) {
      return explicitGrant(legacyMatch[1], undefined, "inline", skills);
    }
  }

  const bareMatch = BARE_GRANTS_RE.exec(clean);
  if (bareMatch && skills) {
    const name = bareMatch[1].trim();
    if (isActiveSkillEntry(skills.get(normalizeSkillKey(name)))) {
      return { skillNameEn: name, layout: "inline" };
    }
  }
  return null;
}

/**
 * `inline` 부여 스킬 줄을 [앞 문구][스킬 칩][뒤 문구]로 나눈다.
 * 표시 문구(번역 또는 원문)에 스킬 표시명이 있으면 그 자리에 칩을 넣는다.
 * 한국어 번역이 없는 줄은 공식 템플릿 배치("#레벨 X 부여", "X 부여")를 쓰고,
 * 꼬리 문구까지 번역되지 않은 줄은 원문 배치를 유지한다.
 */
export function layoutInlineGrantedSkill(input: {
  displayText: string;
  skillLabel: string;
  parsed: ParsedGrantedSkill;
  koTemplate: boolean;
}): { before: string; after: string } {
  const { displayText, skillLabel, parsed, koTemplate } = input;
  const around = (needle: string) => {
    const at = needle ? displayText.indexOf(needle) : -1;
    return at < 0
      ? null
      : { before: displayText.slice(0, at).trim(), after: displayText.slice(at + needle.length).trim() };
  };
  const byLabel = around(skillLabel);
  if (byLabel) return byLabel;
  if (koTemplate && !parsed.suffixText) {
    return { before: parsed.levelText ? `${parsed.levelText}레벨` : "", after: "부여" };
  }
  const byEnglish = around(parsed.skillNameEn);
  if (byEnglish) return byEnglish;
  return {
    before: parsed.levelText ? `Grants Level ${parsed.levelText}` : "Grants",
    after: parsed.suffixText ?? "",
  };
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

const cacheByGame = new Map<GameId, GrantedSkillsMap>();
const inflightByGame = new Map<GameId, Promise<GrantedSkillsMap | null>>();
const listenersByGame = new Map<GameId, Set<() => void>>();

/** 사전에서 스킬 엔트리를 찾는다(정규화 키 기준). */
export function lookupGrantedSkillEntry(
  skills: GrantedSkillsMap | null | undefined,
  skillNameEn: string | null | undefined,
): GrantedSkillLookupEntry | null {
  if (!skills || !skillNameEn) return null;
  return skills.get(normalizeSkillKey(skillNameEn)) ?? null;
}

export function peekGrantedSkillEntry(
  game: GameId,
  skillNameEn: string | null | undefined,
): GrantedSkillLookupEntry | null {
  return lookupGrantedSkillEntry(cacheByGame.get(game), skillNameEn);
}

/** 이미 불러온 게임별 스킬 사전을 동기로 반환한다(없으면 `null`). */
export function peekGrantedSkillsMap(game: GameId): GrantedSkillsMap | null {
  return cacheByGame.get(game) ?? null;
}

/**
 * 게임별 스킬 사전 로드 완료를 구독한다. React `useSyncExternalStore`의 subscribe로 쓸 수 있다.
 * 반환 함수로 구독을 해제한다.
 */
export function subscribeGrantedSkillsMap(game: GameId, listener: () => void): () => void {
  let listeners = listenersByGame.get(game);
  if (!listeners) {
    listeners = new Set();
    listenersByGame.set(game, listeners);
  }
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function notifyGrantedSkillsMap(game: GameId): void {
  for (const listener of [...(listenersByGame.get(game) ?? [])]) listener();
}

export function ensureGrantedSkillsMap(game: GameId): Promise<GrantedSkillsMap | null> {
  const hit = cacheByGame.get(game);
  if (hit) return Promise.resolve(hit);
  const pending = inflightByGame.get(game);
  if (pending) return pending;

  let req: Promise<GrantedSkillsMap | null> | null = null;
  req = (async (): Promise<GrantedSkillsMap | null> => {
    try {
      // 부여 스킬(트리·유니크) 엔트리와 support/granted 플래그가 추가된 사전(v9) 배포 시
      // 구 브라우저·CDN 캐시(max-age=300, stale-while-revalidate=86400)를 즉시 우회한다.
      const res = await fetch(`/api/db/${encodeURIComponent(game)}/skills-lookup?v=9`, {
        credentials: "same-origin",
      });
      if (!res.ok) {
        console.warn(`[grantedSkillCatalog] ${game} skills-lookup HTTP ${res.status}`);
        return null;
      }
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
      notifyGrantedSkillsMap(game);
      return next;
    } catch (err) {
      console.warn(`[grantedSkillCatalog] ${game} skills-lookup failed`, err);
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
