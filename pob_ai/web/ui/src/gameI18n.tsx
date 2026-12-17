// PoE1 · PoE2 공식 다국어 사전 자동 동기화 + O(1) 스탯 템플릿 치환 + 한국어 임시 기계번역 캐시 컨텍스트

import React, { createContext, useCallback, useContext, useMemo, useRef, useState } from "react";
import { api, formatApiError } from "./api";
import {
  applyLocalizedTemplate,
  cleanStatForLookup,
  compilePack,
  extractSkeleton,
  normalizeKey,
  POB_TAG_RE,
  stripTrailingDot,
  type CompiledPack,
} from "./gameI18nTables";
import { useI18n, type LocaleId } from "./i18n";
import {
  PackRequestSequenceGuard,
  canLoadGamePackLocale,
  gamePackCacheKey,
  isValidGamePackForSlot,
  resolvePackLocale,
  type GamePackCacheKey,
} from "./locales/gamePackCache";
import {
  formatAllocatesNode,
  formatBonded,
  formatFromNothing,
  formatGrantsItem,
  formatGrantsSkill,
  formatSuperiorBase,
  translateCostString,
} from "./locales/gameTerms";
import type { GameId, GameLocalizationPack, TreeLayoutNode } from "./types";

export type TranslationOrigin = "official" | "mt" | "en";

export { translateCostString };

export function translateCostStringKo(raw: string): string {
  return translateCostString(raw, "ko");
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
  ensurePack: (game: GameId, refresh?: boolean, targetLocale?: LocaleId) => Promise<void>;
  translateClass: (game: GameId, name?: string | null) => TranslatedText;
  translateGem: (game: GameId, name: string) => TranslatedText;
  translateItemName: (game: GameId, name: string) => TranslatedText;
  translateNodeName: (game: GameId, name: string) => TranslatedText;
  translateNodeById: (game: GameId, id: number | undefined, fallbackName: string) => TranslatedText;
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
  translateNodeById: (_g, _id, fallbackName) => EMPTY_TEXT(fallbackName),
  translateStatLine: (_g, line) => EMPTY_TEXT(line.replace(POB_TAG_RE, "").trim()),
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
  const { lang, isKo } = useI18n();
  const activePackLocale = resolvePackLocale(lang);
  // 현재 UI 언어가 비영문이며 db 기능이 활성화된 경우에만 사전 번역 결과를 렌더링한다.
  const canTranslatePack = canLoadGamePackLocale(lang);
  // `${game}:${locale}` 단위로 컴파일된 사전을 격리 캐시해 언어 전환 시 교차 오염을 차단한다.
  const installed = useRef<Partial<Record<GamePackCacheKey, CompiledPack>>>({});
  const [compiledByKey, setCompiledByKey] = useState<Partial<Record<GamePackCacheKey, CompiledPack>>>(
    installed.current,
  );
  const [loadingByKey, setLoadingByKey] = useState<Partial<Record<GamePackCacheKey, boolean>>>({});
  // 원본 오류 객체를 보관하고 표시 시점의 현재 언어로 포맷해 요청 도중 언어 전환 시 잔여 영문/한글 오류를 막는다.
  const [errorCauseByKey, setErrorCauseByKey] = useState<Partial<Record<GamePackCacheKey, unknown>>>({});
  const [mtMap, setMtMap] = useState<Record<string, string>>({});
  const mtMapRef = useRef<Record<string, string>>({});
  mtMapRef.current = mtMap;
  const mtInflightRef = useRef<Map<string, Promise<{ ok: boolean; error?: string }>>>(new Map());
  const inflightRef = useRef<Map<GamePackCacheKey, Promise<void>>>(new Map());
  const seqGuardRef = useRef(new PackRequestSequenceGuard());

  // 활성 언어 슬롯의 팩·로딩·오류만 기존 GameId 뷰로 투영한다.
  const compiled = useMemo<Partial<Record<GameId, CompiledPack>>>(
    () => ({
      poe1: compiledByKey[gamePackCacheKey("poe1", activePackLocale)],
      poe2: compiledByKey[gamePackCacheKey("poe2", activePackLocale)],
    }),
    [compiledByKey, activePackLocale],
  );
  const packs = useMemo(
    () => ({ poe1: compiled.poe1?.pack, poe2: compiled.poe2?.pack }),
    [compiled],
  );
  const loadingGame = useMemo<Partial<Record<GameId, boolean>>>(
    () => ({
      poe1: Boolean(loadingByKey[gamePackCacheKey("poe1", activePackLocale)]),
      poe2: Boolean(loadingByKey[gamePackCacheKey("poe2", activePackLocale)]),
    }),
    [loadingByKey, activePackLocale],
  );
  const errorGame = useMemo<Partial<Record<GameId, string | null>>>(() => {
    const formatSlotError = (cause: unknown): string | null => {
      if (cause == null) return null;
      if (cause === "invalid_pack_format") {
        return isKo
          ? "언어 사전 응답 형식을 확인할 수 없습니다."
          : "Could not verify the localization pack response.";
      }
      return formatApiError(cause, isKo);
    };
    return {
      poe1: formatSlotError(errorCauseByKey[gamePackCacheKey("poe1", activePackLocale)]),
      poe2: formatSlotError(errorCauseByKey[gamePackCacheKey("poe2", activePackLocale)]),
    };
  }, [errorCauseByKey, activePackLocale, isKo]);

  const ensurePack = useCallback(
    async (game: GameId, refresh = false, targetLocale?: LocaleId) => {
      const packLocale = resolvePackLocale(lang, targetLocale);
      if (!canLoadGamePackLocale(packLocale)) return;
      const cacheKey = gamePackCacheKey(game, packLocale);
      if (!refresh) {
        const pending = inflightRef.current.get(cacheKey);
        if (pending) return pending;
        if (installed.current[cacheKey]) return;
      }
      const reqSeq = seqGuardRef.current.begin(cacheKey);
      setLoadingByKey((prev) => ({ ...prev, [cacheKey]: true }));
      setErrorCauseByKey((prev) => ({ ...prev, [cacheKey]: null }));
      const req = api
        .localizationPack(game, refresh, packLocale)
        .then((pack) => {
          if (!seqGuardRef.current.isLatest(cacheKey, reqSeq)) return;
          if (!isValidGamePackForSlot(pack, game, packLocale)) {
            setErrorCauseByKey((prev) => ({ ...prev, [cacheKey]: "invalid_pack_format" }));
            return;
          }
          installed.current = { ...installed.current, [cacheKey]: compilePack(pack) };
          setCompiledByKey(installed.current);
        })
        .catch((err) => {
          if (!seqGuardRef.current.isLatest(cacheKey, reqSeq)) return;
          setErrorCauseByKey((prev) => ({
            ...prev,
            [cacheKey]: err,
          }));
        })
        .finally(() => {
          if (seqGuardRef.current.isLatest(cacheKey, reqSeq)) {
            setLoadingByKey((prev) => ({ ...prev, [cacheKey]: false }));
            if (inflightRef.current.get(cacheKey) === req) {
              inflightRef.current.delete(cacheKey);
            }
          }
        });
      inflightRef.current.set(cacheKey, req);
      return req;
    },
    [lang],
  );

  const lookupMt = useCallback(
    (game: GameId, original: string): string | undefined => {
      // 임시 기계번역 캐시는 한국어 전용이며 다른 언어(ja 등)로 누수되지 않는다.
      if (!isKo) return undefined;
      return mtMap[`${game}:ko:${original}`];
    },
    [mtMap, isKo],
  );

  const translateClass = useCallback(
    (game: GameId, name?: string | null): TranslatedText => {
      const orig = name ?? "";
      if (!canTranslatePack || !orig || orig === "None") return EMPTY_TEXT(orig);
      const c = compiled[game];
      const hit = c?.classes.get(normalizeKey(orig));
      if (hit) return { text: hit, original: orig, origin: "official" };
      const mt = lookupMt(game, orig);
      if (mt) return { text: mt, original: orig, origin: "mt" };
      return EMPTY_TEXT(orig);
    },
    [compiled, canTranslatePack, lookupMt],
  );

  const translateGem = useCallback(
    (game: GameId, name: string): TranslatedText => {
      if (!canTranslatePack || !name) return EMPTY_TEXT(name);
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
    [compiled, canTranslatePack, lookupMt],
  );

  const translateItemName = useCallback(
    (game: GameId, name: string): TranslatedText => {
      if (!canTranslatePack || !name) return EMPTY_TEXT(name);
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
            const formatted = formatSuperiorBase(baseHit, lang);
            if (formatted) return { text: formatted, original: name, origin: "official" };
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
        // PoE 2 프로스페로의 동전 마법 이름("Prospero's Coin - <전직 주요 노드명>") 공식 사전 결합
        const coinDashIdx = name.indexOf(" - ");
        if (coinDashIdx > 0) {
          const basePart = name.slice(0, coinDashIdx).trim();
          const suffixPart = name.slice(coinDashIdx + 3).trim();
          if (normalizeKey(basePart) === "prospero's coin" && suffixPart) {
            const baseHit = c.items.get(normalizeKey(basePart));
            const nodeHit = c.nodeNames.get(normalizeKey(suffixPart));
            if (baseHit && nodeHit) {
              return { text: `${baseHit} - ${nodeHit}`, original: name, origin: "official" };
            }
          }
        }
      }
      const mt = lookupMt(game, name);
      if (mt) return { text: mt, original: name, origin: "mt" };
      return EMPTY_TEXT(name);
    },
    [compiled, canTranslatePack, lang, lookupMt],
  );

  const translateNodeName = useCallback(
    (game: GameId, name: string): TranslatedText => {
      const trimmed = (name || "").trim();
      if (!canTranslatePack || !trimmed) return EMPTY_TEXT(trimmed);
      const c = compiled[game];
      if (c) {
        const hit = c.nodeNames.get(normalizeKey(trimmed));
        if (hit) return { text: hit, original: trimmed, origin: "official" };
      }
      const mt = lookupMt(game, trimmed);
      if (mt) return { text: mt, original: trimmed, origin: "mt" };
      return EMPTY_TEXT(trimmed);
    },
    [compiled, canTranslatePack, lookupMt],
  );

  const translateNodeById = useCallback(
    (game: GameId, id: number | undefined, fallbackName: string): TranslatedText => {
      const trimmed = (fallbackName || "").trim();
      if (!canTranslatePack || !trimmed) return EMPTY_TEXT(trimmed);
      const c = compiled[game];
      if (c) {
        const rawById = id !== undefined ? c.nodesById[String(id)] : undefined;
        const byId =
          rawById && (!rawById.en || normalizeKey(rawById.en) === normalizeKey(trimmed))
            ? rawById
            : undefined;
        const hit = byId?.name ?? c.nodeNames.get(normalizeKey(trimmed));
        if (hit) return { text: hit, original: trimmed, origin: "official" };
      }
      const mt = lookupMt(game, trimmed);
      if (mt) return { text: mt, original: trimmed, origin: "mt" };
      return EMPTY_TEXT(trimmed);
    },
    [compiled, canTranslatePack, lookupMt],
  );

  const translateFlavourLine = useCallback(
    (game: GameId, line: string): TranslatedText => {
      const trimmed = line.trim();
      if (!canTranslatePack || !trimmed) return EMPTY_TEXT(line);
      const c = compiled[game];
      if (c) {
        // 공식 플레이버 텍스트가 exactStats에 수록된 경우 임시 번역보다 우선 반환한다
        const { exactStats } = c.statTables();
        const key = normalizeKey(trimmed);
        const exact = exactStats.get(key) ?? exactStats.get(stripTrailingDot(key));
        if (exact) return { text: exact, original: line, origin: "official" };
      }
      const mt = lookupMt(game, trimmed);
      return mt ? { text: mt, original: line, origin: "mt" } : EMPTY_TEXT(line);
    },
    [compiled, canTranslatePack, lookupMt],
  );

  const translateStatLine = useCallback(
    function translateStatLine(game: GameId, line: string): TranslatedText {
      const orig = line.replace(POB_TAG_RE, "").trim();
      if (!canTranslatePack || !orig) return EMPTY_TEXT(orig);
      const c = compiled[game];
      const { clean, suffixLocalized } = cleanStatForLookup(line, lang);
      if (c && clean) {
        // 능력치 표는 이 줄에서 처음 필요할 때 만들어진다.
        const { exactStats, statSkeletonsExact, statSkeletonsUnsigned, literalTemplates } =
          c.statTables();
        const lowerClean = normalizeKey(clean);
        const exact =
          exactStats.get(lowerClean) ?? exactStats.get(stripTrailingDot(lowerClean));
        if (exact) {
          return { text: `${exact}${suffixLocalized}`, original: orig, origin: "official" };
        }
        const { exactSkeleton, unsignedSkeleton, numbers } = extractSkeleton(clean);
        const tpl =
          statSkeletonsExact.get(exactSkeleton) ??
          statSkeletonsExact.get(stripTrailingDot(exactSkeleton)) ??
          statSkeletonsUnsigned.get(unsignedSkeleton) ??
          statSkeletonsUnsigned.get(stripTrailingDot(unsignedSkeleton));
        if (tpl) {
          return {
            text: `${applyLocalizedTemplate(tpl, numbers)}${suffixLocalized}`,
            original: orig,
            origin: "official",
          };
        }
        // 고정 숫자(예: per 10 Strength, within 2m)가 포함된 템플릿 버킷 검증 매칭
        const candidates =
          literalTemplates.get(unsignedSkeleton) ??
          literalTemplates.get(stripTrailingDot(unsignedSkeleton));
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
                text: `${applyLocalizedTemplate(entry.text, paramNumbers)}${suffixLocalized}`,
                original: orig,
                origin: "official",
              };
            }
          }
        }
        // 'Allocates <Notable>' 성유/과대망상 인챈트 및 무로부터(From Nothing) 반경 문구 공식 노드명 치환
        const allocMatch = clean.match(/^Allocates\s+(.+)$/i);
        if (allocMatch) {
          const localizedNode = c.nodeNames.get(normalizeKey(allocMatch[1]));
          if (localizedNode) {
            const formatted = formatAllocatesNode(localizedNode, lang);
            if (formatted) {
              return {
                text: `${formatted}${suffixLocalized}`,
                original: orig,
                origin: "official",
              };
            }
          }
        }
        const fromNothingMatch = clean.match(
          /^Passives in radius of (.+) can be Allocated\s+without being connected to your tree$/i,
        );
        if (fromNothingMatch) {
          const ks = fromNothingMatch[1].trim();
          const localizedKs = c.nodeNames.get(normalizeKey(ks)) ?? ks;
          const formatted = formatFromNothing(localizedKs, lang);
          if (formatted) {
            return {
              text: `${formatted}${suffixLocalized}`,
              original: orig,
              origin: "official",
            };
          }
        }
        // PoE2 1.0.0 공식 ClientStrings(ItemDisplayGrantedSkill) 형식에 맞춰 'Grants Skill:' 문구를 공식 번역한다
        const grantMatch = clean.match(
          /^Grants Skill:\s*(?:Level\s+(\([+-]?\d+(?:\.\d+)?-[+-]?\d+(?:\.\d+)?\)|\d+)\s+)?(.+)$/i,
        );
        if (grantMatch) {
          const levelPart = grantMatch[1];
          const skillName = grantMatch[2].trim();
          const skillKey = normalizeKey(skillName);
          const localizedSkill = c.gems.get(skillKey) ?? c.items.get(skillKey);
          if (localizedSkill) {
            const formatted = formatGrantsSkill(levelPart, localizedSkill, lang);
            if (formatted) {
              return {
                text: `${formatted}${suffixLocalized}`,
                original: orig,
                origin: "official",
              };
            }
          }
        }
        // 'Grants Item:' 문구는 공식 아이템·노드명 사전을 조회해 한국어 표기로 변환한다
        const grantItemMatch = clean.match(/^Grants Item:\s*(.+)$/i);
        if (grantItemMatch) {
          const itemName = grantItemMatch[1].trim();
          const itemKey = normalizeKey(itemName);
          const localizedItem =
            c.items.get(itemKey) ?? c.gems.get(itemKey) ?? c.nodeNames.get(itemKey);
          if (localizedItem) {
            const formatted = formatGrantsItem(localizedItem, lang);
            if (formatted) {
              return {
                text: `${formatted}${suffixLocalized}`,
                original: orig,
                origin: "official",
              };
            }
          }
        }
      }
      // 전체 문장의 공식 번역을 우선하고, 없으면 결속 효과의 본문을 사전에서 찾는다.
      const bonded = orig.match(/^Bonded:\s*(.+)$/is);
      if (bonded) {
        const effect = translateStatLine(game, bonded[1]);
        if (effect.origin === "official") {
          const formatted = formatBonded(effect.text, lang);
          if (formatted) {
            return { text: formatted, original: orig, origin: "official" };
          }
        }
      }
      const mt = lookupMt(game, orig);
      if (mt) return { text: mt, original: orig, origin: "mt" };
      return EMPTY_TEXT(orig);
    },
    [compiled, canTranslatePack, lang, lookupMt],
  );

  const translateNode = useCallback(
    (game: GameId, node: TreeLayoutNode): TranslatedNodeResult => {
      const origName = node.name || `Node #${node.id}`;
      const rawLines = splitPassiveStatLines(node.stats);
      if (!canTranslatePack) {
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
      // PoE2 선택형 전직 노드(isMultipleChoiceVariant)의 선택된 effectId와 분기 노드(isSwitchable) variantId를 우선 조회한다
      const variantEffectById =
        typeof node.variantEffect === "number" ? c?.nodesById[String(node.variantEffect)] : undefined;
      const switchById =
        typeof node.variantId === "number" ? c?.nodesById[String(node.variantId)] : undefined;
      const variantById =
        variantEffectById &&
        (!variantEffectById.en || normalizeKey(variantEffectById.en) === normalizeKey(origName))
          ? variantEffectById
          : switchById;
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
        // 미할당 선택형 노드의 stats에 섞여 들어오는 선택지 이름(예: Redblade/Mutewind/Brinerot)을 공식 노드명으로 치환한다
        const variantOptionNameMap = new Map<string, string>();
        if (c && node.variantOptions?.length) {
          for (const opt of node.variantOptions) {
            const k = normalizeKey(opt.name);
            if (!k || variantOptionNameMap.has(k)) continue;
            const rawOpt = c.nodesById[String(opt.effectId)];
            const optById =
              rawOpt && (!rawOpt.en || normalizeKey(rawOpt.en) === k) ? rawOpt : undefined;
            const locName = optById?.name ?? c.nodeNames.get(k);
            if (locName) variantOptionNameMap.set(k, locName);
          }
        }
        statsRes = [];
        let idx = 0;
        while (idx < rawLines.length) {
          const line = rawLines[idx];
          let tr = translateStatLine(game, line.text);
          if (tr.origin !== "official" && variantOptionNameMap.size > 0) {
            const optName = variantOptionNameMap.get(normalizeKey(line.text));
            if (optName) {
              tr = { text: optName, original: line.text, origin: "official" };
            }
          }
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
    [compiled, canTranslatePack, lookupMt, translateClass, translateStatLine],
  );

  const requestTempTranslate = useCallback(
    async (game: GameId, texts: string[]): Promise<{ ok: boolean; error?: string }> => {
      // 임시 기계번역 엔드포인트는 현재 한국어 전용이다.
      if (lang !== "ko") {
        return {
          ok: false,
          error: "Temporary machine translation is currently available for Korean only.",
        };
      }
      const cacheKey = gamePackCacheKey(game, "ko");
      if (!installed.current[cacheKey] || inflightRef.current.has(cacheKey)) {
        return { ok: false, error: "공식 번역이 로드된 뒤 다시 시도해 주세요." };
      }
      const unique = Array.from(
        new Set(
          texts
            .map((s) => s.trim())
            .filter((s) => s.length > 0 && !mtMapRef.current[`${game}:ko:${s}`]),
        ),
      ).sort();
      if (unique.length === 0) return { ok: true };
      const reqKey = `${game}:ko\u0000${unique.join("\u0000")}`;
      const existing = mtInflightRef.current.get(reqKey);
      if (existing) return existing;

      // 동일 문장 묶음의 동시 중복 호출을 병합하고 결과를 메모리 캐시에 반영한다.
      const run = (async (): Promise<{ ok: boolean; error?: string }> => {
        try {
          const res = await api.tempTranslate(game, unique);
          setMtMap((prev) => {
            const next = { ...prev };
            for (const [en, ko] of Object.entries(res.translations ?? {})) {
              if (en && ko) next[`${game}:ko:${en}`] = ko;
            }
            mtMapRef.current = next;
            return next;
          });
          return { ok: true };
        } catch (err) {
          return {
            ok: false,
            error: formatApiError(err, true),
          };
        } finally {
          mtInflightRef.current.delete(reqKey);
        }
      })();
      mtInflightRef.current.set(reqKey, run);
      return run;
    },
    [lang],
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
    translateNodeById,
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
