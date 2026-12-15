// 공식 게임 언어 사전 응답(/api/i18n/<game>/<lang>)을 조회 표로 바꾸는 순수 모듈.
// 이름 표(패시브·직업·젬·아이템)는 사전을 설치할 때 만든다.
// 능력치 표(exactStats·statTemplates, 사전의 약 90%)는 처음 능력치를 번역할 때 한 번 만든다.
// 영어 화면과 이름만 쓰는 화면은 능력치 표를 만들지 않는다.

import { formatModTagSuffix } from "./locales/gameTerms.ts";
import type { LocaleId } from "./locales/registry.ts";
import type { GameLocalizationPack } from "./types";

export interface LiteralTemplateEntry {
  literals: Array<{ index: number; value: string }>;
  paramIndices: number[];
  text: string;
}

export interface StatTables {
  exactStats: Map<string, string>;
  // 숫자를 '#'으로 정규화한 영문 스탯 스켈레톤 -> 공식 한국어 템플릿 (부호 일치 우선, 무부호 폴백 분리)
  statSkeletonsExact: Map<string, string>;
  statSkeletonsUnsigned: Map<string, string>;
  // 'per 10 Strength', 'within 2m'처럼 고정 숫자가 섞인 템플릿의 O(1) 버킷 매칭 테이블
  literalTemplates: Map<string, LiteralTemplateEntry[]>;
}

export interface CompiledPack {
  pack: GameLocalizationPack;
  nodesById: Record<string, { name?: string; en?: string; stats?: string[] }>;
  nodeNames: Map<string, string>;
  classes: Map<string, string>;
  gems: Map<string, string>;
  items: Map<string, string>;
  // 처음 부를 때 능력치 표를 만들고, 이후에는 같은 표를 돌려준다.
  statTables: () => StatTables;
}

// 단일 숫자 및 장비 롤 범위 (+(10-20), (30-50), +(-1-1), (1.5-2.5) 등)를 하나의 수치 토큰으로 인식
const RANGE_OR_NUMBER_RE =
  /[+-]?(?:\([+-]?\d+(?:\.\d+)?-[+-]?\d+(?:\.\d+)?\)|\d+(?:\.\d+)?)/g;
const TEMPLATE_TOKEN_RE = /[+-]?(?:#|\{\d+\}|\d+(?:\.\d+)?)/g;
export const POB_TAG_RE = /\{[^}]+\}/g;
const BRACKET_RE = /\[([^\]]+)\]/g;
const TRAILING_MOD_TAG_RE =
  /\s*\((crafted|fractured|enchant|implicit|scourge|desecrated)\)\s*$/i;
// PoE2 승천 선택지 등 불릿(`• `)이 붙은 공식 스탯과 PoB 원문을 공통 매칭하기 위한 접두사 정규식
const LEADING_BULLET_RE = /^•\s*/;
// 앞뒤 공백, 보통 공백이 아닌 공백 문자(탭·줄바꿈·NBSP 등), 연속 공백 중 하나라도 있으면 다듬어야 한다.
const IRREGULAR_WHITESPACE_RE = /^\s|\s$|[^\S ]| {2}/;

// 앞뒤 공백을 지우고 공백을 한 칸으로 줄인 뒤 소문자로 바꾼다.
// 사전 키 대부분은 공백이 이미 한 칸씩이라 소문자 변환만 하면 같은 결과가 나온다.
export function normalizeKey(text: string): string {
  return IRREGULAR_WHITESPACE_RE.test(text)
    ? text.trim().replace(/\s+/g, " ").toLowerCase()
    : text.toLowerCase();
}

export function stripTrailingDot(key: string): string {
  return key.endsWith(".") ? key.slice(0, -1) : key;
}

export function cleanStatForLookup(
  raw: string,
  locale: LocaleId = "ko",
): { clean: string; suffix: string; suffixLocalized: string; suffixKo: string } {
  let s = raw.replace(POB_TAG_RE, "").trim();
  let suffix = "";
  let suffixLocalized = "";
  const m = s.match(TRAILING_MOD_TAG_RE);
  if (m) {
    const rawTag = m[0].trim();
    suffix = ` ${rawTag}`;
    suffixLocalized = formatModTagSuffix(m[1], rawTag, locale);
    s = s.slice(0, m.index).trim();
  }
  s = s.replace(BRACKET_RE, "$1").replace(/\s+/g, " ").trim();
  return { clean: s, suffix, suffixLocalized, suffixKo: suffixLocalized };
}

// 영문 실측 문장을 '#' 스켈레톤으로 정규화하고 추출된 수치(롤 범위 포함)를 반환
export function extractSkeleton(text: string): {
  exactSkeleton: string;
  unsignedSkeleton: string;
  numbers: string[];
} {
  const numbers: string[] = [];
  const withHash = text
    .replace(BRACKET_RE, "$1")
    .replace(RANGE_OR_NUMBER_RE, (m) => {
      numbers.push(m);
      return m.startsWith("+") ? "+#" : m.startsWith("-") ? "-#" : "#";
    })
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
  const unsignedSkeleton = withHash.replace(/[+-]#/g, "#");
  return { exactSkeleton: withHash, unsignedSkeleton, numbers };
}

function formatSignedNumber(tplSign: string, rawNum: string): string {
  if (tplSign === "+") {
    if (rawNum.startsWith("-")) return rawNum;
    return `+${rawNum.replace(/^\+/, "")}`;
  }
  if (tplSign === "-") {
    if (rawNum.startsWith("+") || rawNum.startsWith("-")) return rawNum;
    return `-${rawNum}`;
  }
  return rawNum;
}

// 다국어 템플릿의 순차 '#' 및 인덱스 '{0}', '{1}' 자리에 원본 수치를 부호 중복 없이 재삽입
export function applyLocalizedTemplate(template: string, numbers: string[]): string {
  let seqIdx = 0;
  return template.replace(
    /([+-]?)(?:\{(\d+)\}|#)/g,
    (match, tplSign: string, explicitIdx?: string) => {
      const idx = explicitIdx !== undefined ? Number(explicitIdx) : seqIdx++;
      const rawNum = numbers[idx];
      if (rawNum === undefined) return match;
      return formatSignedNumber(tplSign, rawNum);
    },
  );
}

/** 하위 호환 별칭 */
export const applyKoreanTemplate = applyLocalizedTemplate;

// 영문 키를 정규화한 표. 정규화 결과가 같은 키가 여러 개면 뒤의 값이 남는다.
function toLowerMap(obj?: Record<string, string>): Map<string, string> {
  const m = new Map<string, string>();
  if (!obj) return m;
  for (const k of Object.keys(obj)) {
    const v = obj[k];
    if (k && v) m.set(normalizeKey(k), v);
  }
  return m;
}

// 키가 없을 때만 넣고, 마침표로 끝나는 키는 마침표 없는 표기도 함께 넣는다(먼저 넣은 값이 우선).
function registerInMap(map: Map<string, string>, key: string, ko: string) {
  if (!map.has(key)) map.set(key, ko);
  const nodot = stripTrailingDot(key);
  if (nodot !== key && !map.has(nodot)) map.set(nodot, ko);
}

function registerLiteral(
  literalTemplates: Map<string, LiteralTemplateEntry[]>,
  key: string,
  entry: LiteralTemplateEntry,
) {
  const pushTo = (bucketKey: string) => {
    let arr = literalTemplates.get(bucketKey);
    if (!arr) {
      arr = [];
      literalTemplates.set(bucketKey, arr);
    }
    arr.push(entry);
  };
  pushTo(key);
  const nodot = stripTrailingDot(key);
  if (nodot !== key) pushTo(nodot);
}

// 대괄호 표기([Lightning|번개])를 벗기고 공백을 한 칸으로 줄인다. 대부분의 문장은 바꿀 것이 없다.
function cleanTemplateText(en: string): string {
  const unbracketed = en.includes("[") ? en.replace(BRACKET_RE, "$1") : en;
  return IRREGULAR_WHITESPACE_RE.test(unbracketed)
    ? unbracketed.replace(/\s+/g, " ").trim()
    : unbracketed;
}

function buildStatTables(pack: GameLocalizationPack): StatTables {
  const exactStats = toLowerMap(pack.exactStats);
  // 마침표로 끝나는 문장은 마침표 없는 표기로도 찾는다. 사전에 원래 있던 키가 우선한다.
  const dotted: string[] = [];
  for (const key of exactStats.keys()) {
    if (key.endsWith(".")) dotted.push(key);
  }
  for (const key of dotted) {
    const nodot = key.slice(0, -1);
    if (!exactStats.has(nodot)) exactStats.set(nodot, exactStats.get(key) as string);
  }
  // `• ` 불릿으로 시작하는 공식 문구는 불릿이 없는 PoB 원문으로도 찾을 수 있게 보조 등록한다(기존 키 우선).
  const bulletExactPairs: Array<[string, string]> = [];
  for (const [key, val] of exactStats.entries()) {
    if (!LEADING_BULLET_RE.test(key)) continue;
    const strippedKey = key.replace(LEADING_BULLET_RE, "").trim();
    const strippedVal = val.replace(LEADING_BULLET_RE, "").trim();
    if (strippedKey && strippedVal) bulletExactPairs.push([strippedKey, strippedVal]);
  }
  for (const [strippedKey, strippedVal] of bulletExactPairs) {
    registerInMap(exactStats, strippedKey, strippedVal);
  }

  const statSkeletonsExact = new Map<string, string>();
  const statSkeletonsUnsigned = new Map<string, string>();
  const literalTemplates = new Map<string, LiteralTemplateEntry[]>();

  const registerTemplateEntry = (cleaned: string, localized: string) => {
    const literals: Array<{ index: number; value: string }> = [];
    const paramIndices: number[] = [];
    let tokIdx = 0;

    // cleaned의 공백은 이미 정리됐고 토큰 치환은 공백을 바꾸지 않으므로 소문자 변환만 한다.
    const allNum = cleaned
      .replace(TEMPLATE_TOKEN_RE, (tok) => {
        if (tok.includes("#") || tok.includes("{")) {
          paramIndices.push(tokIdx);
        } else {
          literals.push({ index: tokIdx, value: tok.replace(/^\+/, "") });
        }
        tokIdx++;
        return "#";
      })
      .toLowerCase();

    if (paramIndices.length === 0) {
      registerInMap(exactStats, normalizeKey(cleaned), localized);
      return;
    }

    if (literals.length > 0) {
      registerLiteral(literalTemplates, allNum, { literals, paramIndices, text: localized });
    } else {
      const exact = (cleaned.includes("{") ? cleaned.replace(/\{\d+\}/g, "#") : cleaned).toLowerCase();
      const unsigned = exact.replace(/[+-]#/g, "#");
      registerInMap(statSkeletonsExact, exact, localized);
      registerInMap(statSkeletonsUnsigned, unsigned, localized);
    }
  };

  const bulletTemplatePairs: Array<[string, string]> = [];
  for (const tpl of pack.statTemplates ?? []) {
    // 비한국어 팩(ja 등)은 tpl.text만 허용해 한국어 전용 tpl.ko 필드의 클라이언트 경계 누수를 차단한다.
    const localized = pack.lang === "ko" ? (tpl.text ?? tpl.ko) : tpl.text;
    if (!tpl.en || !localized) continue;
    const cleaned = cleanTemplateText(tpl.en);
    registerTemplateEntry(cleaned, localized);
    if (LEADING_BULLET_RE.test(cleaned)) {
      const strippedEn = cleaned.replace(LEADING_BULLET_RE, "").trim();
      const strippedLoc = localized.replace(LEADING_BULLET_RE, "").trim();
      if (strippedEn && strippedLoc) bulletTemplatePairs.push([strippedEn, strippedLoc]);
    }
  }
  for (const [strippedEn, strippedLoc] of bulletTemplatePairs) {
    registerTemplateEntry(strippedEn, strippedLoc);
  }

  return { exactStats, statSkeletonsExact, statSkeletonsUnsigned, literalTemplates };
}

export function compilePack(pack: GameLocalizationPack): CompiledPack {
  let stats: StatTables | null = null;
  return {
    pack,
    nodesById: pack.nodesById ?? {},
    nodeNames: toLowerMap(pack.nodeNames),
    classes: toLowerMap(pack.classes),
    gems: toLowerMap(pack.gems),
    items: toLowerMap(pack.items),
    statTables: () => (stats ??= buildStatTables(pack)),
  };
}
