// PoE1 · PoE2 공식 한국어 사전 자동 동기화 + O(1) 스탯 템플릿 치환 + 임시 기계번역 캐시 컨텍스트

import React, { createContext, useCallback, useContext, useMemo, useRef, useState } from "react";
import { api } from "./api";
import { useI18n } from "./i18n";
import type { GameId, GameLocalizationPack, TreeLayoutNode } from "./types";

export type TranslationOrigin = "official" | "mt" | "en";

export function translateCostStringKo(raw: string): string {
  return raw
    .split(",")
    .map((part) => {
      const value = part.trim();
      const perSecond = / per second$/i.test(value);
      const translated = value
        .replace(/ per second$/i, "")
        .replace(/\bMana\b/g, "마나")
        .replace(/\bLife\b/g, "생명력")
        .replace(/\bSpirit\b/g, "정신력")
        .replace(/\bRage\b/g, "격노")
        .replace(/\bEnergy Shield\b/g, "에너지 보호막")
        .replace(/\bRunic Ward\b/g, "룬 수호")
        .replace(/\bSouls?\b/g, "영혼");
      return perSecond ? `초당 ${translated}` : translated;
    })
    .join(", ");
}

export interface TranslatedText {
  text: string;
  original: string;
  origin: TranslationOrigin;
}

export interface TranslatedStatLine extends TranslatedText {
  isReminder: boolean;
}

export interface TranslatedNodeResult {
  name: TranslatedText;
  ascendancy?: TranslatedText;
  stats: TranslatedStatLine[];
  hasUntranslated: boolean;
  untranslatedTexts: string[];
  hasMt: boolean;
}

interface LiteralTemplateEntry {
  literals: Array<{ index: number; value: string }>;
  paramIndices: number[];
  ko: string;
}

interface CompiledPack {
  pack: GameLocalizationPack;
  nodesById: Record<string, { name?: string; en?: string; stats?: string[] }>;
  nodeNames: Map<string, string>;
  classes: Map<string, string>;
  gems: Map<string, string>;
  items: Map<string, string>;
  exactStats: Map<string, string>;
  // 숫자를 '#'으로 정규화한 영문 스탯 스켈레톤 -> 공식 한국어 템플릿 (부호 일치 우선, 무부호 폴백 분리)
  statSkeletonsExact: Map<string, string>;
  statSkeletonsUnsigned: Map<string, string>;
  // 'per 10 Strength', 'within 2m'처럼 고정 숫자가 섞인 템플릿의 O(1) 버킷 매칭 테이블
  literalTemplates: Map<string, LiteralTemplateEntry[]>;
}

// 단일 숫자 및 장비 롤 범위 (+(10-20), (30-50), +(-1-1), (1.5-2.5) 등)를 하나의 수치 토큰으로 인식
const RANGE_OR_NUMBER_RE =
  /[+-]?(?:\([+-]?\d+(?:\.\d+)?-[+-]?\d+(?:\.\d+)?\)|\d+(?:\.\d+)?)/g;
const TEMPLATE_TOKEN_RE = /[+-]?(?:#|\{\d+\}|\d+(?:\.\d+)?)/g;
const POB_TAG_RE = /\{[^}]+\}/g;
const BRACKET_RE = /\[([^\]]+)\]/g;
const TRAILING_MOD_TAG_RE =
  /\s*\((crafted|fractured|enchant|implicit|scourge|desecrated)\)\s*$/i;

const MOD_TAG_KO: Record<string, string> = {
  crafted: "(제작)",
  fractured: "(분열)",
  enchant: "(인챈트)",
  implicit: "(고정)",
  scourge: "(스컬지)",
  desecrated: "(모독)",
};

function normalizeKey(text: string): string {
  return text.trim().replace(/\s+/g, " ").toLowerCase();
}

function stripTrailingDot(key: string): string {
  return key.endsWith(".") ? key.slice(0, -1) : key;
}

function cleanStatForLookup(raw: string): { clean: string; suffix: string; suffixKo: string } {
  let s = raw.replace(POB_TAG_RE, "").trim();
  let suffix = "";
  let suffixKo = "";
  const m = s.match(TRAILING_MOD_TAG_RE);
  if (m) {
    suffix = ` ${m[0].trim()}`;
    const tagKey = m[1].toLowerCase();
    suffixKo = ` ${MOD_TAG_KO[tagKey] ?? m[0].trim()}`;
    s = s.slice(0, m.index).trim();
  }
  s = s.replace(BRACKET_RE, "$1").replace(/\s+/g, " ").trim();
  return { clean: s, suffix, suffixKo };
}

// 영문 실측 문장을 '#' 스켈레톤으로 정규화하고 추출된 수치(롤 범위 포함)를 반환
function extractSkeleton(text: string): {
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

// 한국어 템플릿의 순차 '#' 및 인덱스 '{0}', '{1}' 자리에 원본 수치를 부호 중복 없이 재삽입
function applyKoreanTemplate(koTemplate: string, numbers: string[]): string {
  let seqIdx = 0;
  return koTemplate.replace(
    /([+-]?)(?:\{(\d+)\}|#)/g,
    (match, tplSign: string, explicitIdx?: string) => {
      const idx = explicitIdx !== undefined ? Number(explicitIdx) : seqIdx++;
      const rawNum = numbers[idx];
      if (rawNum === undefined) return match;
      return formatSignedNumber(tplSign, rawNum);
    },
  );
}

function compilePack(pack: GameLocalizationPack): CompiledPack {
  const toLowerMap = (obj?: Record<string, string>) => {
    const m = new Map<string, string>();
    if (!obj) return m;
    for (const [k, v] of Object.entries(obj)) {
      if (k && v) m.set(normalizeKey(k), v);
    }
    return m;
  };

  const exactStats = toLowerMap(pack.exactStats);
  const statSkeletonsExact = new Map<string, string>();
  const statSkeletonsUnsigned = new Map<string, string>();
  const literalTemplates = new Map<string, LiteralTemplateEntry[]>();

  const registerExact = (key: string, ko: string) => {
    if (!exactStats.has(key)) exactStats.set(key, ko);
    const nodot = stripTrailingDot(key);
    if (nodot !== key && !exactStats.has(nodot)) exactStats.set(nodot, ko);
  };

  for (const [k, v] of Array.from(exactStats.entries())) {
    const nodot = stripTrailingDot(k);
    if (nodot !== k && !exactStats.has(nodot)) exactStats.set(nodot, v);
  }

  const registerInMap = (map: Map<string, string>, key: string, ko: string) => {
    if (!map.has(key)) map.set(key, ko);
    const nodot = stripTrailingDot(key);
    if (nodot !== key && !map.has(nodot)) map.set(nodot, ko);
  };

  const registerLiteral = (key: string, entry: LiteralTemplateEntry) => {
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
  };

  for (const tpl of pack.statTemplates ?? []) {
    if (!tpl.en || !tpl.ko) continue;
    const cleaned = tpl.en.replace(BRACKET_RE, "$1").replace(/\s+/g, " ").trim();
    const literals: Array<{ index: number; value: string }> = [];
    const paramIndices: number[] = [];
    let tokIdx = 0;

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
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();

    if (paramIndices.length === 0) {
      registerExact(normalizeKey(cleaned), tpl.ko);
      continue;
    }

    if (literals.length > 0) {
      registerLiteral(allNum, { literals, paramIndices, ko: tpl.ko });
    } else {
      const exact = cleaned
        .replace(/\{\d+\}/g, "#")
        .replace(/\s+/g, " ")
        .trim()
        .toLowerCase();
      const unsigned = exact.replace(/[+-]#/g, "#");
      registerInMap(statSkeletonsExact, exact, tpl.ko);
      registerInMap(statSkeletonsUnsigned, unsigned, tpl.ko);
    }
  }

  return {
    pack,
    nodesById: pack.nodesById ?? {},
    nodeNames: toLowerMap(pack.nodeNames),
    classes: toLowerMap(pack.classes),
    gems: toLowerMap(pack.gems),
    items: toLowerMap(pack.items),
    exactStats,
    statSkeletonsExact,
    statSkeletonsUnsigned,
    literalTemplates,
  };
}

function splitPassiveStatLines(stats: string[]): Array<{ text: string; isReminder: boolean }> {
  const out: Array<{ text: string; isReminder: boolean }> = [];
  for (const raw of stats) {
    for (const part of raw.split(/\r?\n/)) {
      const text = part.trim();
      if (!text) continue;
      const isReminder = text.startsWith("(") && text.endsWith(")") && text.length > 10;
      out.push({ text, isReminder });
    }
  }
  return out;
}

interface GameI18nContextValue {
  packs: Partial<Record<GameId, GameLocalizationPack>>;
  loadingGame: Partial<Record<GameId, boolean>>;
  errorGame: Partial<Record<GameId, string | null>>;
  ensurePack: (game: GameId, refresh?: boolean) => Promise<void>;
  translateClass: (game: GameId, name?: string | null) => TranslatedText;
  translateGem: (game: GameId, name: string) => TranslatedText;
  translateItemName: (game: GameId, name: string) => TranslatedText;
  translateNodeName: (game: GameId, name: string) => TranslatedText;
  translateStatLine: (game: GameId, line: string) => TranslatedText;
  translateFlavourLine: (game: GameId, line: string) => TranslatedText;
  translateNode: (game: GameId, node: TreeLayoutNode) => TranslatedNodeResult;
  requestTempTranslate: (
    game: GameId,
    texts: string[],
  ) => Promise<{ ok: boolean; error?: string }>;
}

const EMPTY_TEXT = (original: string): TranslatedText => ({
  text: original,
  original,
  origin: "en",
});

const GameI18nContext = createContext<GameI18nContextValue>({
  packs: {},
  loadingGame: {},
  errorGame: {},
  ensurePack: async () => {},
  translateClass: (_g, name) => EMPTY_TEXT(name ?? ""),
  translateGem: (_g, name) => EMPTY_TEXT(name),
  translateItemName: (_g, name) => EMPTY_TEXT(name),
  translateNodeName: (_g, name) => EMPTY_TEXT(name),
  translateStatLine: (_g, line) => EMPTY_TEXT(line),
  translateFlavourLine: (_g, line) => EMPTY_TEXT(line),
  translateNode: (_g, node) => ({
    name: EMPTY_TEXT(node.name || `Node #${node.id}`),
    stats: splitPassiveStatLines(node.stats).map((s) => ({
      text: s.text,
      original: s.text,
      origin: "en",
      isReminder: s.isReminder,
    })),
    hasUntranslated: false,
    untranslatedTexts: [],
    hasMt: false,
  }),
  requestTempTranslate: async () => ({ ok: false, error: "Provider missing" }),
});

export const GameI18nProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isKo } = useI18n();
  // 새 사전 응답만 컴파일한다. 다른 게임의 사전 도착이나 언어 전환으로 재컴파일하지 않는다.
  const installed = useRef<Partial<Record<GameId, CompiledPack>>>({});
  const [compiled, setCompiled] = useState(installed.current);
  const packs = useMemo(() => ({ poe1: compiled.poe1?.pack, poe2: compiled.poe2?.pack }), [compiled]);
  const [loadingGame, setLoadingGame] = useState<Partial<Record<GameId, boolean>>>({});
  const [errorGame, setErrorGame] = useState<Partial<Record<GameId, string | null>>>({});
  const [mtMap, setMtMap] = useState<Record<string, string>>({});
  const mtMapRef = useRef<Record<string, string>>({});
  mtMapRef.current = mtMap;
  const mtInflightRef = useRef<Map<string, Promise<{ ok: boolean; error?: string }>>>(new Map());
  const inflightRef = useRef<Partial<Record<GameId, Promise<void>>>>({});

  const ensurePack = useCallback(
    async (game: GameId, refresh = false) => {
      if (inflightRef.current[game]) return inflightRef.current[game];
      if (!refresh && installed.current[game]) return;
      setLoadingGame((prev) => ({ ...prev, [game]: true }));
      setErrorGame((prev) => ({ ...prev, [game]: null }));
      const req = api
        .localizationPack(game, refresh)
        .then((pack) => {
          if (pack.game !== game || pack.lang !== "ko" || !Array.isArray(pack.sources)) {
            throw new Error("한국어 사전 응답을 확인할 수 없습니다.");
          }
          installed.current = { ...installed.current, [game]: compilePack(pack) };
          setCompiled(installed.current);
        })
        .catch((err) => {
          setErrorGame((prev) => ({
            ...prev,
            [game]: err instanceof Error ? err.message : String(err),
          }));
        })
        .finally(() => {
          setLoadingGame((prev) => ({ ...prev, [game]: false }));
          delete inflightRef.current[game];
        });
      inflightRef.current[game] = req;
      return req;
    },
    [],
  );

  const lookupMt = useCallback(
    (game: GameId, original: string): string | undefined => {
      return mtMap[`${game}:${original}`];
    },
    [mtMap],
  );

  const translateClass = useCallback(
    (game: GameId, name?: string | null): TranslatedText => {
      const orig = name ?? "";
      if (!isKo || !orig || orig === "None") return EMPTY_TEXT(orig);
      const c = compiled[game];
      const hit = c?.classes.get(normalizeKey(orig));
      if (hit) return { text: hit, original: orig, origin: "official" };
      const mt = lookupMt(game, orig);
      if (mt) return { text: mt, original: orig, origin: "mt" };
      return EMPTY_TEXT(orig);
    },
    [compiled, isKo, lookupMt],
  );

  const translateGem = useCallback(
    (game: GameId, name: string): TranslatedText => {
      if (!isKo || !name) return EMPTY_TEXT(name);
      const c = compiled[game];
      const key = normalizeKey(name);
      const supportKey = key.endsWith(" support") ? null : `${key} support`;
      const hit =
        c?.gems.get(key) ??
        (supportKey ? c?.gems.get(supportKey) : undefined) ??
        c?.items.get(key) ??
        (supportKey ? c?.items.get(supportKey) : undefined);
      if (hit) return { text: hit, original: name, origin: "official" };
      const mt = lookupMt(game, name);
      if (mt) return { text: mt, original: name, origin: "mt" };
      return EMPTY_TEXT(name);
    },
    [compiled, isKo, lookupMt],
  );

  const translateItemName = useCallback(
    (game: GameId, name: string): TranslatedText => {
      if (!isKo || !name) return EMPTY_TEXT(name);
      const c = compiled[game];
      if (c) {
        const key = normalizeKey(name);
        const hit = c.items.get(key) ?? c.gems.get(key);
        if (hit) return { text: hit, original: name, origin: "official" };
        // "Superior <Base>" 접두어 처리
        if (key.startsWith("superior ")) {
          const baseOnly = name.slice(9).trim();
          const baseHit = c.items.get(normalizeKey(baseOnly));
          if (baseHit) {
            return { text: `상급 ${baseHit}`, original: name, origin: "official" };
          }
        }
        // "UniqueTitle, BaseName" 쉼표 결합 표기 분할 매칭
        const commaIdx = name.indexOf(", ");
        if (commaIdx > 0) {
          const left = name.slice(0, commaIdx).trim();
          const right = name.slice(commaIdx + 2).trim();
          const leftHit = c.items.get(normalizeKey(left));
          const rightHit = c.items.get(normalizeKey(right));
          if (leftHit && rightHit) {
            return { text: `${leftHit}, ${rightHit}`, original: name, origin: "official" };
          }
          if (leftHit || rightHit) {
            return {
              text: `${leftHit ?? left}, ${rightHit ?? right}`,
              original: name,
              origin: "official",
            };
          }
        }
      }
      const mt = lookupMt(game, name);
      if (mt) return { text: mt, original: name, origin: "mt" };
      return EMPTY_TEXT(name);
    },
    [compiled, isKo, lookupMt],
  );

  const translateNodeName = useCallback(
    (game: GameId, name: string): TranslatedText => {
      const trimmed = (name || "").trim();
      if (!isKo || !trimmed) return EMPTY_TEXT(trimmed);
      const c = compiled[game];
      if (c) {
        const hit = c.nodeNames.get(normalizeKey(trimmed));
        if (hit) return { text: hit, original: trimmed, origin: "official" };
      }
      const mt = lookupMt(game, trimmed);
      if (mt) return { text: mt, original: trimmed, origin: "mt" };
      return EMPTY_TEXT(trimmed);
    },
    [compiled, isKo, lookupMt],
  );

  const translateFlavourLine = useCallback(
    (game: GameId, line: string): TranslatedText => {
      const trimmed = line.trim();
      if (!isKo || !trimmed) return EMPTY_TEXT(line);
      const c = compiled[game];
      if (c) {
        // 공식 플레이버 텍스트가 exactStats에 수록된 경우 임시 번역보다 우선 반환한다
        const key = normalizeKey(trimmed);
        const exact = c.exactStats.get(key) ?? c.exactStats.get(stripTrailingDot(key));
        if (exact) return { text: exact, original: line, origin: "official" };
      }
      const mt = lookupMt(game, trimmed);
      return mt ? { text: mt, original: line, origin: "mt" } : EMPTY_TEXT(line);
    },
    [compiled, isKo, lookupMt],
  );

  const translateStatLine = useCallback(
    function translateStatLine(game: GameId, line: string): TranslatedText {
      const orig = line.replace(POB_TAG_RE, "").trim();
      if (!isKo || !orig) return EMPTY_TEXT(orig);
      const c = compiled[game];
      const { clean, suffixKo } = cleanStatForLookup(line);
      if (c && clean) {
        const lowerClean = normalizeKey(clean);
        const exact =
          c.exactStats.get(lowerClean) ?? c.exactStats.get(stripTrailingDot(lowerClean));
        if (exact) {
          return { text: `${exact}${suffixKo}`, original: orig, origin: "official" };
        }
        const { exactSkeleton, unsignedSkeleton, numbers } = extractSkeleton(clean);
        const tpl =
          c.statSkeletonsExact.get(exactSkeleton) ??
          c.statSkeletonsExact.get(stripTrailingDot(exactSkeleton)) ??
          c.statSkeletonsUnsigned.get(unsignedSkeleton) ??
          c.statSkeletonsUnsigned.get(stripTrailingDot(unsignedSkeleton));
        if (tpl) {
          return {
            text: `${applyKoreanTemplate(tpl, numbers)}${suffixKo}`,
            original: orig,
            origin: "official",
          };
        }
        // 고정 숫자(예: per 10 Strength, within 2m)가 포함된 템플릿 버킷 검증 매칭
        const candidates =
          c.literalTemplates.get(unsignedSkeleton) ??
          c.literalTemplates.get(stripTrailingDot(unsignedSkeleton));
        if (candidates) {
          for (const entry of candidates) {
            const matched = entry.literals.every(
              (lit) =>
                lit.index < numbers.length &&
                numbers[lit.index].replace(/^\+/, "") === lit.value,
            );
            if (matched) {
              const paramNumbers = entry.paramIndices.map((pi) => numbers[pi] ?? "#");
              return {
                text: `${applyKoreanTemplate(entry.ko, paramNumbers)}${suffixKo}`,
                original: orig,
                origin: "official",
              };
            }
          }
        }
        // 'Allocates <Notable>' 성유/과대망상 인챈트 및 무로부터(From Nothing) 반경 문구 공식 노드명 치환
        const allocMatch = clean.match(/^Allocates\s+(.+)$/i);
        if (allocMatch) {
          const koNode = c.nodeNames.get(normalizeKey(allocMatch[1]));
          if (koNode) {
            return {
              text: `${koNode} 할당${suffixKo}`,
              original: orig,
              origin: "official",
            };
          }
        }
        const fromNothingMatch = clean.match(
          /^Passives in radius of (.+) can be Allocated\s+without being connected to your tree$/i,
        );
        if (fromNothingMatch) {
          const ks = fromNothingMatch[1].trim();
          const koKs = c.nodeNames.get(normalizeKey(ks)) ?? ks;
          return {
            text: `${koKs} 반경 내 패시브 스킬을 트리에 연결하지 않고 할당 가능${suffixKo}`,
            original: orig,
            origin: "official",
          };
        }
        // PoE2 1.0.0 공식 ClientStrings(ItemDisplayGrantedSkill) 형식에 맞춰 'Grants Skill:' 문구를 공식 번역한다
        const grantMatch = clean.match(
          /^Grants Skill:\s*(?:Level\s+(\([+-]?\d+(?:\.\d+)?-[+-]?\d+(?:\.\d+)?\)|\d+)\s+)?(.+)$/i,
        );
        if (grantMatch) {
          const levelPart = grantMatch[1];
          const skillName = grantMatch[2].trim();
          const skillKey = normalizeKey(skillName);
          const koSkill = c.gems.get(skillKey) ?? c.items.get(skillKey);
          if (koSkill) {
            const levelText = levelPart ? `${levelPart}레벨 ` : "";
            return {
              text: `스킬 부여: ${levelText}${koSkill}${suffixKo}`,
              original: orig,
              origin: "official",
            };
          }
        }
      }
      // 전체 문장의 공식 번역을 우선하고, 없으면 결속 효과의 본문을 사전에서 찾는다.
      const bonded = orig.match(/^Bonded:\s*(.+)$/is);
      if (bonded) {
        const effect = translateStatLine(game, bonded[1]);
        if (effect.origin === "official") {
          return { text: `결속됨: ${effect.text}`, original: orig, origin: "official" };
        }
      }
      const mt = lookupMt(game, orig);
      if (mt) return { text: mt, original: orig, origin: "mt" };
      return EMPTY_TEXT(orig);
    },
    [compiled, isKo, lookupMt],
  );

  const translateNode = useCallback(
    (game: GameId, node: TreeLayoutNode): TranslatedNodeResult => {
      const origName = node.name || `Node #${node.id}`;
      const rawLines = splitPassiveStatLines(node.stats);
      if (!isKo) {
        return {
          name: EMPTY_TEXT(origName),
          ascendancy: node.ascendancy ? EMPTY_TEXT(node.ascendancy) : undefined,
          stats: rawLines.map((s) => ({
            text: s.text,
            original: s.text,
            origin: "en",
            isReminder: s.isReminder,
          })),
          hasUntranslated: false,
          untranslatedTexts: [],
          hasMt: false,
        };
      }

      const c = compiled[game];
      // PoE2 직업·전직별 분기 노드(isSwitchable)는 변형 고유 ID(variantId)를 우선 확인한 뒤 슬롯 ID로 폴백한다
      const variantById =
        typeof node.variantId === "number" ? c?.nodesById[String(node.variantId)] : undefined;
      const rawById =
        variantById && (!variantById.en || normalizeKey(variantById.en) === normalizeKey(origName))
          ? variantById
          : c?.nodesById[String(node.id)];
      // 패치 간 노드 해시 재사용 시 오번역 방지: 소스가 검증한 영문명(en)과 현재 노드명이 다르면 ID 매칭을 건너뜀
      const byId =
        rawById && (!rawById.en || normalizeKey(rawById.en) === normalizeKey(origName))
          ? rawById
          : undefined;

      // 1) 노드명 번역: node.id 공식 매핑 -> 영문 노드명 공식 매핑 -> 임시 번역 -> 영문 원문
      let nameRes: TranslatedText;
      const officialName = byId?.name ?? c?.nodeNames.get(normalizeKey(origName));
      if (officialName) {
        nameRes = { text: officialName, original: origName, origin: "official" };
      } else {
        const mtName = lookupMt(game, origName);
        nameRes = mtName
          ? { text: mtName, original: origName, origin: "mt" }
          : EMPTY_TEXT(origName);
      }

      // 2) 어센던시명 번역
      const ascRes = node.ascendancy ? translateClass(game, node.ascendancy) : undefined;

      // 3) 노드 스탯 번역: node.id 공식 한국어 스탯 우선 -> 단일 줄 매칭 -> PoB 줄바꿈(2~3줄 래핑) 통합 매칭 -> 임시 번역 -> 영문 원문
      let statsRes: TranslatedStatLine[];
      if (byId?.stats && byId.stats.length > 0) {
        const koSplit = splitPassiveStatLines(byId.stats);
        statsRes = koSplit.map((koLine, idx) => ({
          text: koLine.text,
          original: rawLines[idx]?.text ?? koLine.text,
          origin: "official" as const,
          isReminder: koLine.isReminder,
        }));
      } else {
        statsRes = [];
        let idx = 0;
        while (idx < rawLines.length) {
          const line = rawLines[idx];
          const tr = translateStatLine(game, line.text);
          if (tr.origin !== "official" && !line.isReminder) {
            let merged = false;
            // PoB2 노드 설명이 긴 한 문장을 2~3줄로 래핑해 저장한 경우 통합 문장이 공식 사전에 정확히 일치할 때만 병합
            for (const span of [2, 3]) {
              if (idx + span > rawLines.length) break;
              const slice = rawLines.slice(idx, idx + span);
              if (slice.some((p) => p.isReminder)) break;
              const joined = slice.map((p) => p.text).join(" ").replace(/\s+/g, " ").trim();
              const joinedTr = translateStatLine(game, joined);
              if (joinedTr.origin === "official") {
                statsRes.push({ ...joinedTr, isReminder: false });
                idx += span;
                merged = true;
                break;
              }
            }
            if (merged) continue;
          }
          statsRes.push({ ...tr, isReminder: line.isReminder });
          idx += 1;
        }
      }

      const untranslated: string[] = [];
      if (nameRes.origin === "en" && /[a-zA-Z]/.test(nameRes.original)) {
        untranslated.push(nameRes.original);
      }
      for (const s of statsRes) {
        if (s.origin === "en" && /[a-zA-Z]/.test(s.original)) {
          untranslated.push(s.original);
        }
      }
      const hasMt = nameRes.origin === "mt" || statsRes.some((s) => s.origin === "mt");

      return {
        name: nameRes,
        ascendancy: ascRes,
        stats: statsRes,
        hasUntranslated: untranslated.length > 0,
        untranslatedTexts: Array.from(new Set(untranslated)),
        hasMt,
      };
    },
    [compiled, isKo, lookupMt, translateClass, translateStatLine],
  );

  const requestTempTranslate = useCallback(
    async (game: GameId, texts: string[]): Promise<{ ok: boolean; error?: string }> => {
      if (!installed.current[game] || inflightRef.current[game]) {
        return { ok: false, error: "공식 번역이 로드된 뒤 다시 시도해 주세요." };
      }
      const unique = Array.from(
        new Set(
          texts
            .map((s) => s.trim())
            .filter((s) => s.length > 0 && !mtMapRef.current[`${game}:${s}`]),
        ),
      ).sort();
      if (unique.length === 0) return { ok: true };
      const reqKey = `${game}\u0000${unique.join("\u0000")}`;
      const existing = mtInflightRef.current.get(reqKey);
      if (existing) return existing;

      // 동일 문장 묶음의 동시 중복 호출을 병합하고 결과를 메모리 캐시에 반영한다.
      const run = (async (): Promise<{ ok: boolean; error?: string }> => {
        try {
          const res = await api.tempTranslate(game, unique);
          setMtMap((prev) => {
            const next = { ...prev };
            for (const [en, ko] of Object.entries(res.translations ?? {})) {
              if (en && ko) next[`${game}:${en}`] = ko;
            }
            mtMapRef.current = next;
            return next;
          });
          return { ok: true };
        } catch (err) {
          return {
            ok: false,
            error: err instanceof Error ? err.message : String(err),
          };
        } finally {
          mtInflightRef.current.delete(reqKey);
        }
      })();
      mtInflightRef.current.set(reqKey, run);
      return run;
    },
    [],
  );

  const value: GameI18nContextValue = {
    packs,
    loadingGame,
    errorGame,
    ensurePack,
    translateClass,
    translateGem,
    translateItemName,
    translateNodeName,
    translateStatLine,
    translateFlavourLine,
    translateNode,
    requestTempTranslate,
  };

  return <GameI18nContext.Provider value={value}>{children}</GameI18nContext.Provider>;
};

export function useGameI18n(): GameI18nContextValue {
  return useContext(GameI18nContext);
}
