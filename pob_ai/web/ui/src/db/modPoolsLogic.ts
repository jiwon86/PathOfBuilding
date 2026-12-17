// DB 아이템 랜덤 부여 옵션 풀(modPools) 정규화·다국어 해석·검색·필터·페이지네이션 순수 로직.
import type { LocaleId } from "../locales/registry.ts";
import { normalizeJaSearchKey } from "../locales/ja/search.ts";
import type { DbItemModPoolGroup, DbItemModPoolOption } from "./types";

/** 대용량 풀(예: Megalomaniac 958종) 초기 렌더 시 한 번에 표시할 최대 항목 수 */
export const MOD_POOL_INITIAL_LIMIT = 50;

/** 이 개수 이상일 때 옵션 풀 내부 즉시 검색창을 노출한다 */
export const MOD_POOL_SEARCH_THRESHOLD = 8;

export interface ResolvedModPoolLine {
  text: string;
  en: string;
}

export interface ResolvedModPoolEntry {
  key: string;
  id: string;
  groupId: string;
  groupTitle: string;
  slotRange: string | null;
  source: DbItemModPoolGroup["source"];
  primaryLabel: string;
  secondaryLabel: string | null;
  showHeading: boolean;
  lines: ResolvedModPoolLine[];
  tags: string[];
  legacy: boolean;
  variantIndex: number | null;
  searchText: string;
  jaSearchText: string;
}

export interface ModPoolGroupSummary {
  id: string;
  title: string;
  slotRange: string | null;
  source: DbItemModPoolGroup["source"];
  activeCount: number;
  legacyCount: number;
  totalCount: number;
}

export interface ResolvedModPoolModel {
  groups: ModPoolGroupSummary[];
  entries: ResolvedModPoolEntry[];
  activeTotal: number;
  legacyTotal: number;
  totalCount: number;
  hasClientSource: boolean;
  hasPobSource: boolean;
}

export function resolveModPoolGroupTitle(group: DbItemModPoolGroup, lang: LocaleId): string {
  if (lang === "ja") {
    return (group.titleJa && group.titleJa.trim()) || group.titleEn || group.titleKo;
  }
  if (lang === "ko") {
    return (group.titleKo && group.titleKo.trim()) || group.titleEn;
  }
  return (group.titleEn && group.titleEn.trim()) || group.titleKo;
}

function normalizeForDupCheck(text: string): string {
  return text
    .trim()
    .replace(/\.+$/, "")
    .replace(/\s+/g, " ")
    .toLowerCase();
}

export function resolveModPoolOptionLines(
  option: DbItemModPoolOption,
  lang: LocaleId,
  translateStatLine?: (line: string) => string,
): ResolvedModPoolLine[] {
  const enLines = Array.isArray(option.lines) ? option.lines.filter((l) => typeof l === "string" && l.trim()) : [];
  if (lang === "ko") {
    const koLines = Array.isArray(option.linesKo) ? option.linesKo.filter((l) => typeof l === "string" && l.trim()) : [];
    if (koLines.length > 0) {
      return koLines.map((text, idx) => ({
        text,
        en: enLines[idx] ?? text,
      }));
    }
    return enLines.map((en) => ({
      text: translateStatLine ? translateStatLine(en) : en,
      en,
    }));
  }
  if (lang === "ja") {
    const jaLines = Array.isArray(option.linesJa) ? option.linesJa.filter((l) => typeof l === "string" && l.trim()) : [];
    if (jaLines.length > 0) {
      return jaLines.map((text, idx) => ({
        text,
        en: enLines[idx] ?? text,
      }));
    }
    return enLines.map((en) => ({
      text: translateStatLine ? translateStatLine(en) : en,
      en,
    }));
  }
  return enLines.map((en) => ({ text: en, en }));
}

export function buildResolvedModPoolModel(
  groups: readonly DbItemModPoolGroup[] | undefined,
  lang: LocaleId,
  translateStatLine?: (line: string) => string,
  translateLabel?: (label: string) => string,
): ResolvedModPoolModel {
  if (!groups || groups.length === 0) {
    return {
      groups: [],
      entries: [],
      activeTotal: 0,
      legacyTotal: 0,
      totalCount: 0,
      hasClientSource: false,
      hasPobSource: false,
    };
  }

  const groupSummaries: ModPoolGroupSummary[] = [];
  const entries: ResolvedModPoolEntry[] = [];
  let activeTotal = 0;
  let legacyTotal = 0;
  let hasClientSource = false;
  let hasPobSource = false;

  for (let gi = 0; gi < groups.length; gi += 1) {
    const group = groups[gi];
    if (!group || !Array.isArray(group.options) || group.options.length === 0) continue;

    const groupTitle = resolveModPoolGroupTitle(group, lang);
    const slotRange = group.slotRange && group.slotRange.trim() ? group.slotRange.trim() : null;
    if (group.source === "client_ggpk") hasClientSource = true;
    else hasPobSource = true;

    let groupActive = 0;
    let groupLegacy = 0;

    for (let oi = 0; oi < group.options.length; oi += 1) {
      const opt = group.options[oi];
      if (!opt) continue;
      const isLegacy = Boolean(opt.legacy);
      if (isLegacy) {
        groupLegacy += 1;
        legacyTotal += 1;
      } else {
        groupActive += 1;
        activeTotal += 1;
      }

      const rawLabel = (opt.label ?? "").trim();
      const koLabel = (opt.labelKo ?? "").trim();
      const jaLabel = (opt.labelJa ?? "").trim();
      const translatedLabel =
        lang !== "en" && rawLabel && !(lang === "ko" ? koLabel : jaLabel) && translateLabel
          ? translateLabel(rawLabel).trim()
          : "";
      const primaryLabel =
        lang === "ko"
          ? koLabel || translatedLabel || rawLabel
          : lang === "ja"
            ? jaLabel || translatedLabel || rawLabel
            : rawLabel || koLabel;
      const secondaryLabel =
        lang !== "en" && rawLabel && normalizeForDupCheck(rawLabel) !== normalizeForDupCheck(primaryLabel)
          ? rawLabel
          : null;

      const rawLines = resolveModPoolOptionLines(opt, lang, translateStatLine);
      const firstLineMatchesLabel =
        rawLines.length >= 1 &&
        Boolean(rawLabel) &&
        (normalizeForDupCheck(rawLabel) === normalizeForDupCheck(rawLines[0].en) ||
          normalizeForDupCheck(primaryLabel) === normalizeForDupCheck(rawLines[0].text));
      // 이름이 있는 항목(예: 핵심노드·마법사의 유산)이 첫 줄에 자기 이름을 반복한 뒤 효과 줄이 이어지면,
      // 제목을 유지하고 첫 중복 줄만 본문에서 제외해 "이름 헤더 + 효과 스탯" 구조로 깔끔하게 보여준다.
      const hasNamedTitleWithBody =
        firstLineMatchesLabel && rawLines.length > 1 && Boolean(koLabel || jaLabel);
      const lines = hasNamedTitleWithBody ? rawLines.slice(1) : rawLines;
      const showHeading = Boolean(primaryLabel) && (hasNamedTitleWithBody || !firstLineMatchesLabel || lines.length === 0);

      // 그룹명과 중복되는 태그(예: Prefix 그룹의 Prefix)나 내부 제작 태그(unveiled_mod 등)는 UI 배지에서 숨기고 검색에만 유지한다.
      const rawTags = Array.isArray(opt.tags) ? opt.tags.filter((t) => typeof t === "string" && t.trim()) : [];
      const groupEnNorm = normalizeForDupCheck(group.titleEn);
      const groupIdNorm = normalizeForDupCheck(group.id);
      const tags = rawTags.filter((tag) => {
        const tn = normalizeForDupCheck(tag);
        if (!tn || tn === groupIdNorm || tn === groupEnNorm || tn + "es" === groupEnNorm || tn + "s" === groupEnNorm) {
          return false;
        }
        if (tn === "unveiled_mod" || tn === "default" || tn === "damage") return false;
        return true;
      });
      const variantIndex =
        typeof opt.variantIndex === "number" && Number.isFinite(opt.variantIndex) ? opt.variantIndex : null;

      const searchParts = [
        group.titleEn,
        group.titleKo,
        group.titleJa,
        rawLabel,
        koLabel,
        jaLabel,
        translatedLabel,
        ...(opt.lines ?? []),
        ...(opt.linesKo ?? []),
        ...(opt.linesJa ?? []),
        ...lines.map((l) => l.text),
        ...rawTags,
      ];
      const searchText = searchParts
        .filter((s): s is string => typeof s === "string" && s.trim().length > 0)
        .join(" ")
        .toLowerCase();

      const jaSearchText =
        lang === "ja"
          ? searchParts
              .filter((s): s is string => typeof s === "string" && s.trim().length > 0)
              .map((s) => normalizeJaSearchKey(s))
              .filter(Boolean)
              .join(" ")
          : "";

      entries.push({
        key: `${group.id}::${opt.id || oi}::${gi}`,
        id: opt.id || String(oi),
        groupId: group.id,
        groupTitle,
        slotRange,
        source: group.source,
        primaryLabel,
        secondaryLabel,
        showHeading,
        lines,
        tags,
        legacy: isLegacy,
        variantIndex,
        searchText,
        jaSearchText,
      });
    }

    groupSummaries.push({
      id: group.id,
      title: groupTitle,
      slotRange,
      source: group.source,
      activeCount: groupActive,
      legacyCount: groupLegacy,
      totalCount: groupActive + groupLegacy,
    });
  }

  return {
    groups: groupSummaries,
    entries,
    activeTotal,
    legacyTotal,
    totalCount: activeTotal + legacyTotal,
    hasClientSource,
    hasPobSource,
  };
}

export interface ModPoolFilterOptions {
  groupId: string;
  query: string;
  includeLegacy: boolean;
  lang: LocaleId;
}

export function filterModPoolEntries(
  entries: readonly ResolvedModPoolEntry[],
  { groupId, query, includeLegacy, lang }: ModPoolFilterOptions,
): ResolvedModPoolEntry[] {
  const trimmed = query.trim();
  const isJa = lang === "ja";
  const tokens = trimmed
    ? trimmed
        .split(isJa ? /[\s\u3000]+/ : /\s+/)
        .filter(Boolean)
        .map((token) => ({
          lower: token.toLowerCase(),
          ja: isJa ? normalizeJaSearchKey(token) : "",
        }))
    : [];
  const fullJa = isJa && tokens.length > 1 ? normalizeJaSearchKey(trimmed) : "";

  const out: ResolvedModPoolEntry[] = [];
  for (const entry of entries) {
    if (!includeLegacy && entry.legacy) continue;
    if (groupId !== "all" && entry.groupId !== groupId) continue;
    if (tokens.length > 0) {
      const matched =
        isJa && entry.jaSearchText
          ? (Boolean(fullJa) && entry.jaSearchText.includes(fullJa)) ||
            tokens.every((t) =>
              t.ja ? entry.jaSearchText.includes(t.ja) : entry.searchText.includes(t.lower),
            )
          : tokens.every((t) => entry.searchText.includes(t.lower));
      if (!matched) continue;
    }
    out.push(entry);
  }
  return out;
}

export function paginateModPoolEntries<T>(
  entries: readonly T[],
  expanded: boolean,
  limit = MOD_POOL_INITIAL_LIMIT,
): { visible: readonly T[]; hiddenCount: number; isTruncated: boolean } {
  if (expanded || entries.length <= limit) {
    return { visible: entries, hiddenCount: 0, isTruncated: false };
  }
  return {
    visible: entries.slice(0, limit),
    hiddenCount: entries.length - limit,
    isTruncated: true,
  };
}
