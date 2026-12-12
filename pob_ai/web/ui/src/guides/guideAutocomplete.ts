// 서버 요청 0회(클라이언트 메모리 전용) 가이드 인라인 자동완성 및 한글 자모 매칭 엔진
// - 자연어 입력("번개화살", "번개홧", "번개화살을")과 명시적 트리거("[[", Ctrl+Space)를 모두 지원
// - 호환 자모 분해(겹모음·겹받침 포함)로 한글 IME 조합 중 깜빡임 방지 및 초성 검색 지원
// - 스냅샷 미캡처 단계에서 [[slot:...]] / [[skill:...]] 422 오류 토큰을 절대 생성하지 않음

import type { DbIndex } from "../db/types";
import type {
  BuildState,
  GameId,
  GameLocalizationPack,
  TreeLayout,
  TreeLayoutNode,
} from "../types";
import type { GuideStageSnapshot } from "./types";

export type AutocompleteKind = "gem" | "item" | "socketable" | "passive" | "slot" | "skill";

export interface AutocompleteEntry {
  token: string;
  kind: AutocompleteKind;
  name: string;
  ko?: string | null;
  sub?: string | null;
  icon?: string | null;
  node?: TreeLayoutNode;
  /** 현재 빌드(스냅샷 또는 라이브 세션)에 사용 중인 엔티티 여부 */
  inCurrentBuild?: boolean;
  /** 캡처된 단계 스냅샷의 실제 슬롯/스킬 참조 토큰 여부 */
  isStageRef?: boolean;
  /** 고유/액티브 등 우선 노출 가중치 힌트 */
  priorityHint?: number;
  // 사전 정규화 검색 키 (정적 인덱스 빌드 시 1회 계산)
  koCompact: string;
  enCompact: string;
  koJamo: string;
  koChosung: string;
  koWordJamo: string[];
  enWordCompact: string[];
  subCompact: string;
}

export interface AutocompleteMatch {
  entry: AutocompleteEntry;
  score: number;
  matchType: "exact" | "prefix" | "jamo-prefix" | "word" | "substring" | "chosung";
}

export interface AutocompleteTriggerResult {
  mode: "explicit" | "natural";
  replaceStart: number;
  replaceEnd: number;
  query: string;
  trailingParticle: string;
  matches: AutocompleteMatch[];
}

export interface AutocompleteSearchOptions {
  mode: "explicit" | "natural";
  limit?: number;
  kindFilter?: AutocompleteKind | "all" | "build";
  boostedNames?: ReadonlySet<string>;
  boostedNodeIds?: ReadonlySet<number>;
  recentTokens?: ReadonlySet<string>;
}

// ── 한글 자모 분해 테이블 (외부 라이브러리 의존성 0) ──────────────────────────
const CHOSUNG = [
  "ㄱ", "ㄲ", "ㄴ", "ㄷ", "ㄸ", "ㄹ", "ㅁ", "ㅂ", "ㅃ", "ㅅ",
  "ㅆ", "ㅇ", "ㅈ", "ㅉ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ",
];

const JUNGSUNG_EXPANDED = [
  "ㅏ", "ㅐ", "ㅑ", "ㅒ", "ㅓ", "ㅔ", "ㅕ", "ㅖ", "ㅗ", "ㅗㅏ",
  "ㅗㅐ", "ㅗㅣ", "ㅛ", "ㅜ", "ㅜㅓ", "ㅜㅔ", "ㅜㅣ", "ㅠ", "ㅡ", "ㅡㅣ", "ㅣ",
];

const JONGSUNG_EXPANDED = [
  "", "ㄱ", "ㄲ", "ㄱㅅ", "ㄴ", "ㄴㅈ", "ㄴㅎ", "ㄷ", "ㄹ", "ㄹㄱ",
  "ㄹㅁ", "ㄹㅂ", "ㄹㅅ", "ㄹㅌ", "ㄹㅍ", "ㄹㅎ", "ㅁ", "ㅂ", "ㅂㅅ", "ㅅ",
  "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ",
];

const COMPAT_CONSONANT_EXPAND: Record<string, string> = {
  ㄳ: "ㄱㅅ",
  ㄵ: "ㄴㅈ",
  ㄶ: "ㄴㅎ",
  ㄺ: "ㄹㄱ",
  ㄻ: "ㄹㅁ",
  ㄼ: "ㄹㅂ",
  ㄽ: "ㄹㅅ",
  ㄾ: "ㄹㅌ",
  ㄿ: "ㄹㅍ",
  ㅀ: "ㄹㅎ",
  ㅄ: "ㅂㅅ",
};

const COMPAT_VOWEL_EXPAND: Record<string, string> = {
  ㅘ: "ㅗㅏ",
  ㅙ: "ㅗㅐ",
  ㅚ: "ㅗㅣ",
  ㅝ: "ㅜㅓ",
  ㅞ: "ㅜㅔ",
  ㅟ: "ㅜㅣ",
  ㅢ: "ㅡㅣ",
};

// 자연어 조사 목록 (긴 조사 우선, 정확 일치 폴백 시에만 안전하게 분리)
const KOREAN_PARTICLES = [
  "으로", "에서", "까지", "부터", "처럼", "보다",
  "을", "를", "은", "는", "이", "가", "와", "과", "로", "의", "에", "도", "만",
];

const COMPACT_STRIP_RE = /[\s·'`"’‘\-_:.,/()\[\]{}!?~]+/g;
const HANGUL_CHAR_RE = /[\uAC00-\uD7A3\u3131-\u3163]/;
const CHOSUNG_SET = new Set(CHOSUNG);

/** 공백 및 구두점을 제거한 소문자 NFC 정규화 키 */
export function normalizeCompact(raw: string | null | undefined): string {
  if (!raw) return "";
  return raw.normalize("NFC").toLowerCase().replace(COMPACT_STRIP_RE, "");
}

/** 한글 음절·호환 자모를 겹모음·겹받침까지 분해한 문자열 ("번개홧" → "ㅂㅓㄴㄱㅐㅎㅗㅏㅅ") */
export function decomposeHangulJamo(raw: string | null | undefined): string {
  if (!raw) return "";
  const s = raw.normalize("NFC").toLowerCase();
  let out = "";
  for (let i = 0; i < s.length; i += 1) {
    const ch = s[i];
    const code = s.charCodeAt(i);
    if (code >= 0xac00 && code <= 0xd7a3) {
      const idx = code - 0xac00;
      const cho = Math.floor(idx / 588);
      const jung = Math.floor((idx % 588) / 28);
      const jong = idx % 28;
      out += CHOSUNG[cho] + JUNGSUNG_EXPANDED[jung] + JONGSUNG_EXPANDED[jong];
    } else if (COMPAT_CONSONANT_EXPAND[ch]) {
      out += COMPAT_CONSONANT_EXPAND[ch];
    } else if (COMPAT_VOWEL_EXPAND[ch]) {
      out += COMPAT_VOWEL_EXPAND[ch];
    } else if (!COMPACT_STRIP_RE.test(ch)) {
      out += ch;
    }
  }
  return out;
}

/** 한글 음절의 초성만 추출 ("번개 화살" → "ㅂㄱㅎㅅ") */
export function extractChosung(raw: string | null | undefined): string {
  if (!raw) return "";
  const s = raw.normalize("NFC");
  let out = "";
  for (let i = 0; i < s.length; i += 1) {
    const ch = s[i];
    const code = s.charCodeAt(i);
    if (code >= 0xac00 && code <= 0xd7a3) {
      out += CHOSUNG[Math.floor((code - 0xac00) / 588)];
    } else if (CHOSUNG_SET.has(ch)) {
      out += ch;
    }
  }
  return out;
}

export function isChosungOnlyQuery(raw: string): boolean {
  const compact = normalizeCompact(raw);
  if (compact.length < 2) return false;
  for (let i = 0; i < compact.length; i += 1) {
    if (!CHOSUNG_SET.has(compact[i])) return false;
  }
  return true;
}

/** 후보 엔티티 객체에 검색용 정규화 키를 1회 계산해 부착한다 */
export function makeAutocompleteEntry(
  input: Omit<
    AutocompleteEntry,
    "koCompact" | "enCompact" | "koJamo" | "koChosung" | "koWordJamo" | "enWordCompact" | "subCompact"
  >,
): AutocompleteEntry {
  const ko = input.ko ?? "";
  const en = input.name ?? "";
  const koWords = ko
    .normalize("NFC")
    .split(/[\s·\-_/]+/)
    .map((w) => decomposeHangulJamo(w))
    .filter((w) => w.length >= 2);
  const enWords = en
    .toLowerCase()
    .split(/[\s\-_/]+/)
    .map((w) => normalizeCompact(w))
    .filter((w) => w.length >= 2);

  return {
    ...input,
    koCompact: normalizeCompact(ko),
    enCompact: normalizeCompact(en),
    koJamo: decomposeHangulJamo(ko),
    koChosung: extractChosung(ko),
    koWordJamo: koWords,
    enWordCompact: enWords,
    subCompact: normalizeCompact(input.sub),
  };
}

/** 정적 게임 DB + 트리 레이아웃(일반 소형 패시브 제외)으로 클라이언트 인덱스를 1회 생성 */
export function buildStaticAutocompleteIndex(params: {
  game: GameId;
  dbIndex?: DbIndex;
  treeLayout?: TreeLayout | null;
  pack?: GameLocalizationPack;
  translateNodeName?: (node: TreeLayoutNode) => string;
  formatSlotLabel?: (slot: string) => string;
}): AutocompleteEntry[] {
  const { dbIndex, treeLayout, pack, translateNodeName } = params;
  const entries: AutocompleteEntry[] = [];

  if (dbIndex) {
    for (const gem of dbIndex.gems) {
      entries.push(
        makeAutocompleteEntry({
          token: `[[gem:${gem.id}]]`,
          kind: "gem",
          name: gem.name,
          ko: gem.nameKo || pack?.gems?.[gem.name] || null,
          sub: gem.support ? "보조 젬" : "스킬 젬",
          icon: gem.iconUrl ?? null,
          priorityHint: gem.support ? 12 : 24,
        }),
      );
    }

    for (const item of dbIndex.items) {
      entries.push(
        makeAutocompleteEntry({
          token: `[[item:${item.id}]]`,
          kind: "item",
          name: item.name,
          ko: item.nameKo || pack?.items?.[item.name] || null,
          sub: item.baseNameKo || item.baseName || item.itemType,
          icon: item.iconUrl ?? null,
          priorityHint: item.kind === "unique" ? 20 : 2,
        }),
      );
    }

    for (const sock of dbIndex.socketables) {
      entries.push(
        makeAutocompleteEntry({
          token: `[[socketable:${sock.id}]]`,
          kind: "socketable",
          name: sock.name,
          ko: sock.nameKo || pack?.items?.[sock.name] || null,
          sub: sock.baseNameKo || sock.baseName || sock.kind,
          icon: sock.iconUrl ?? null,
          priorityHint: 14,
        }),
      );
    }
  }

  if (treeLayout && treeLayout.treeVersion) {
    const seenNodeIds = new Set<number>();
    for (const node of treeLayout.nodes) {
      // 일반 소형 노드(+10 민첩 등 ~3,500개)와 시작/장식 노드는 자동완성 노이즈가 크므로 제외한다
      const nodeType = (node.type || "").toLowerCase();
      if (
        node.isAscendancyStart ||
        nodeType === "normal" ||
        nodeType === "classstart" ||
        nodeType === "ascendclassstart" ||
        nodeType === "onlyimage" ||
        nodeType === "socket"
      ) {
        continue;
      }
      if (!node.name || seenNodeIds.has(node.id)) continue;
      seenNodeIds.add(node.id);
      const idEntry = pack?.nodesById?.[String(node.variantId ?? node.id)];
      const ko =
        (idEntry && (!idEntry.en || idEntry.en.toLowerCase() === node.name.toLowerCase())
          ? idEntry.name
          : undefined) ||
        pack?.nodeNames?.[node.name] ||
        (translateNodeName ? translateNodeName(node) : undefined) ||
        null;
      const typeLabel =
        nodeType === "keystone"
          ? "핵심"
          : nodeType === "notable"
            ? "주요"
            : node.ascendancy
              ? node.ascendancy
              : node.type;
      entries.push(
        makeAutocompleteEntry({
          token: `[[passive:${node.id}@${treeLayout.treeVersion}]]`,
          kind: "passive",
          name: node.name,
          ko,
          sub: `${typeLabel} · #${node.id}`,
          node,
          priorityHint: nodeType === "keystone" ? 22 : 10,
        }),
      );
    }
  }

  return entries;
}

/**
 * 현재 단계 스냅샷(캡처 완료 시에만 slot/skill 토큰 발급) 및 라이브 빌드 부스트 집합을 계산한다.
 * - 스냅샷이 없는 단계에서는 절대 [[slot:...]] / [[skill:...]] 토큰을 생성하지 않아 발행 422 오류를 예방한다.
 */
export function buildStageAutocompleteOverlay(params: {
  game: GameId;
  stageId?: string | null;
  snapshot?: GuideStageSnapshot | null;
  liveState?: BuildState | null;
  pack?: GameLocalizationPack;
  translateItemName?: (name: string) => string;
  translateGemName?: (name: string) => string;
  slotLabel?: (slotName: string) => string;
}): {
  stageEntries: AutocompleteEntry[];
  boostedNames: Set<string>;
  boostedNodeIds: Set<number>;
} {
  const {
    game,
    stageId,
    snapshot,
    liveState,
    pack,
    translateItemName,
    translateGemName,
    slotLabel,
  } = params;
  const stageEntries: AutocompleteEntry[] = [];
  const boostedNames = new Set<string>();
  const boostedNodeIds = new Set<number>();

  // 1) 부스트 집합: 캡처된 스냅샷 우선, 미캡처 시 라이브 세션 장비·젬·할당 노드로 랭킹만 가산
  const boostSource =
    snapshot && snapshot.game === game
      ? snapshot
      : liveState && liveState.game === game
        ? liveState
        : null;

  if (boostSource) {
    for (const slot of boostSource.slots ?? []) {
      if (!slot.item) continue;
      const raw = slot.item.title || slot.item.name;
      if (raw) boostedNames.add(normalizeCompact(raw));
      if (slot.item.baseName) boostedNames.add(normalizeCompact(slot.item.baseName));
    }
    for (const group of boostSource.skills?.groups ?? []) {
      for (const gem of group.gems ?? []) {
        if (gem.name) boostedNames.add(normalizeCompact(gem.name));
      }
    }
    for (const id of boostSource.tree?.allocatedIds ?? []) {
      boostedNodeIds.add(id);
    }
  }

  // 2) 실제 스냅샷이 존재하는 단계에만 안전한 [[slot:...]] / [[skill:...]] 후보를 발급한다
  if (stageId && snapshot && snapshot.game === game) {
    for (const slot of snapshot.slots ?? []) {
      if (!slot.item) continue;
      const item = slot.item;
      const name = item.title || item.name;
      const ko = pack?.items?.[name] ?? (translateItemName ? translateItemName(name) : null);
      const sl = slotLabel ? slotLabel(slot.name) : slot.name;
      stageEntries.push(
        makeAutocompleteEntry({
          token: `[[slot:${stageId}/${slot.name}]]`,
          kind: "slot",
          name,
          ko,
          sub: sl,
          icon: item.iconUrl ?? null,
          inCurrentBuild: true,
          isStageRef: true,
          priorityHint: 30,
        }),
      );
    }

    for (const group of snapshot.skills?.groups ?? []) {
      const activeGems = group.gems.filter((g) => !g.support);
      const mainGem = activeGems[group.mainActiveSkill - 1] ?? activeGems[0] ?? group.gems[0];
      if (!mainGem) continue;
      const ko = pack?.gems?.[mainGem.name] ?? (translateGemName ? translateGemName(mainGem.name) : null);
      stageEntries.push(
        makeAutocompleteEntry({
          token: `[[skill:${stageId}/${group.index}]]`,
          kind: "skill",
          name: mainGem.name,
          ko,
          sub: `#${group.index}${group.label ? ` · ${group.label}` : ""}`,
          icon: mainGem.iconUrl ?? null,
          inCurrentBuild: true,
          isStageRef: true,
          priorityHint: 32,
        }),
      );
    }
  }

  return { stageEntries, boostedNames, boostedNodeIds };
}

/** 주어진 쿼리에 대해 정적 인덱스 + 단계 오버레이를 선형 스캔해 상위 후보를 반환 (< 1ms) */
export function searchAutocompleteEntries(
  entries: readonly AutocompleteEntry[],
  rawQuery: string,
  options: AutocompleteSearchOptions,
): AutocompleteMatch[] {
  const {
    mode,
    limit = mode === "natural" ? 6 : 10,
    kindFilter = "all",
    boostedNames,
    boostedNodeIds,
    recentTokens,
  } = options;

  const qCompact = normalizeCompact(rawQuery);
  const qJamo = decomposeHangulJamo(rawQuery);
  const qChosungOnly = isChosungOnlyQuery(rawQuery);
  const qChosung = qChosungOnly ? qCompact : "";

  const results: AutocompleteMatch[] = [];
  const emptyExplicit = mode === "explicit" && qCompact.length === 0;

  for (let i = 0; i < entries.length; i += 1) {
    const entry = entries[i];

    if (kindFilter === "build") {
      const inBuild =
        entry.isStageRef ||
        entry.inCurrentBuild ||
        (boostedNames?.has(entry.enCompact) ?? false) ||
        (entry.node ? (boostedNodeIds?.has(entry.node.id) ?? false) : false);
      if (!inBuild) continue;
    } else if (kindFilter !== "all" && entry.kind !== kindFilter) {
      continue;
    }

    const isBuildHit =
      entry.isStageRef ||
      entry.inCurrentBuild ||
      (boostedNames?.has(entry.enCompact) ?? false) ||
      (entry.node ? (boostedNodeIds?.has(entry.node.id) ?? false) : false);
    const isRecent = recentTokens?.has(entry.token) ?? false;

    if (emptyExplicit) {
      // 명시적 `[[` 직후에는 현재 빌드 장비·스킬과 최근 삽입 항목을 최우선으로 보여준다
      if (!isBuildHit && !isRecent && (entry.priorityHint ?? 0) < 20) continue;
      const base =
        (entry.isStageRef ? 420 : 0) +
        (isBuildHit ? 260 : 0) +
        (isRecent ? 140 : 0) +
        (entry.priorityHint ?? 0);
      results.push({ entry, score: base, matchType: "prefix" });
      continue;
    }

    let score = 0;
    let matchType: AutocompleteMatch["matchType"] | null = null;

    if (entry.koCompact === qCompact || entry.enCompact === qCompact) {
      score = 1000;
      matchType = "exact";
    } else if (
      (entry.koCompact && entry.koCompact.startsWith(qCompact)) ||
      (entry.enCompact && entry.enCompact.startsWith(qCompact))
    ) {
      score = 780;
      matchType = "prefix";
    } else if (qJamo.length >= 2 && entry.koJamo && entry.koJamo.startsWith(qJamo)) {
      // IME 조합 중 중간 음절("번개홧" → "번개 화살") 끊김 없는 자모 전방 일치
      score = 740;
      matchType = "jamo-prefix";
    } else if (mode === "explicit") {
      if (
        (qJamo.length >= 2 && entry.koWordJamo.some((w) => w.startsWith(qJamo))) ||
        (qCompact.length >= 2 && entry.enWordCompact.some((w) => w.startsWith(qCompact)))
      ) {
        score = 540;
        matchType = "word";
      } else if (
        (qCompact.length >= 2 && (entry.koCompact.includes(qCompact) || entry.enCompact.includes(qCompact))) ||
        (qJamo.length >= 2 && entry.koJamo.includes(qJamo))
      ) {
        score = 360;
        matchType = "substring";
      } else if (qChosungOnly && entry.koChosung) {
        if (entry.koChosung.startsWith(qChosung)) {
          score = 320;
          matchType = "chosung";
        } else if (entry.koChosung.includes(qChosung)) {
          score = 220;
          matchType = "chosung";
        }
      } else if (qCompact.length >= 2 && entry.subCompact && entry.subCompact.includes(qCompact)) {
        score = 160;
        matchType = "substring";
      }
    }

    if (!matchType) continue;

    // 순위 가산점: 현재 단계 참조 > 현재 빌드 사용 중 > 최근 삽입 > 고유/액티브 > 짧은 이름
    if (entry.isStageRef) score += 140;
    else if (isBuildHit) score += 95;
    if (isRecent) score += 45;
    score += entry.priorityHint ?? 0;
    const displayLen = (entry.ko || entry.name).length;
    score -= Math.min(36, displayLen);

    results.push({ entry, score, matchType });
  }

  results.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    return (a.entry.ko || a.entry.name).localeCompare(b.entry.ko || b.entry.name, "ko");
  });

  return results.slice(0, limit);
}

/** 커서가 이미 닫힌 [[...]] 내부, 인라인 코드(`...`), 또는 URL 안에 있는지 판별 */
function isCaretInExcludedContext(text: string, caret: number): boolean {
  const lineStart = text.lastIndexOf("\n", caret - 1) + 1;
  const lineEndRaw = text.indexOf("\n", caret);
  const lineEnd = lineEndRaw === -1 ? text.length : lineEndRaw;
  const lineBefore = text.slice(lineStart, caret);
  const lineAfter = text.slice(caret, lineEnd);

  // 1) 인라인 백틱 코드 내부
  const backticksBefore = (lineBefore.match(/`/g) ?? []).length;
  if (backticksBefore % 2 === 1) return true;

  // 2) 이미 완성된 [[...]] 내부에 커서가 들어가 있는 경우 (앞에 [[가 있고 뒤에 ]]가 닫힘)
  const lastOpen = lineBefore.lastIndexOf("[[");
  const lastClose = lineBefore.lastIndexOf("]]");
  if (lastOpen !== -1 && lastOpen > lastClose) {
    const nextClose = lineAfter.indexOf("]]");
    const nextOpen = lineAfter.indexOf("[[");
    if (nextClose !== -1 && (nextOpen === -1 || nextClose < nextOpen)) {
      return true;
    }
  }

  // 3) URL 내부
  const lastSpace = Math.max(
    lineBefore.lastIndexOf(" "),
    lineBefore.lastIndexOf("\t"),
    lineBefore.lastIndexOf("("),
  );
  const currentWord = lineBefore.slice(lastSpace + 1);
  if (/^https?:\/\//i.test(currentWord) || /^www\./i.test(currentWord)) {
    return true;
  }

  return false;
}

/** 커서 바로 오른쪽 문자가 단어 내부 문자(한글·영문·숫자)인지 확인 */
function isMidWordRight(text: string, caret: number): boolean {
  if (caret >= text.length) return false;
  const next = text[caret];
  return /[\p{L}\p{N}]/u.test(next);
}

/** 자연어 입력 시 최소 글자 수 충족 여부 (한글 2음절/자모 2자 이상, 영문 3자 이상, 순수 초성 자동 팝업 제외) */
function meetsNaturalMinLength(rawSlice: string): boolean {
  const compact = normalizeCompact(rawSlice);
  if (compact.length < 2) return false;
  if (isChosungOnlyQuery(rawSlice)) return false;
  if (HANGUL_CHAR_RE.test(compact)) {
    return compact.length >= 2;
  }
  return compact.length >= 3;
}

/**
 * 현재 텍스트와 커서 위치에서 자동완성 컨텍스트(명시적 `[[` 또는 자연어 최장 매칭 구간)를 탐지한다.
 * - UTF-16 원본 오프셋(`[replaceStart, replaceEnd)`)을 정확히 유지한다.
 */
export function detectAutocompleteContext(
  text: string,
  selectionStart: number,
  selectionEnd: number,
  entries: readonly AutocompleteEntry[],
  options: Omit<AutocompleteSearchOptions, "mode"> & { forceExplicit?: boolean } = {},
): AutocompleteTriggerResult | null {
  if (selectionStart !== selectionEnd) return null;
  const caret = selectionStart;
  if (caret < 0 || caret > text.length) return null;
  if (isCaretInExcludedContext(text, caret)) return null;

  const lineStart = text.lastIndexOf("\n", caret - 1) + 1;
  const lineBefore = text.slice(lineStart, caret);

  // 1) 명시적 `[[` 트리거 탐지 (같은 줄 내 미닫힘 `[[`)
  const openIdx = lineBefore.lastIndexOf("[[");
  const closeIdx = lineBefore.lastIndexOf("]]");
  if (openIdx !== -1 && openIdx > closeIdx) {
    const query = lineBefore.slice(openIdx + 2);
    if (query.length <= 48 && !query.includes("[") && !query.includes("]")) {
      const matches = searchAutocompleteEntries(entries, query, {
        ...options,
        mode: "explicit",
        limit: options.limit ?? 10,
      });
      return {
        mode: "explicit",
        replaceStart: lineStart + openIdx,
        replaceEnd: caret,
        query,
        trailingParticle: "",
        matches,
      };
    }
  }

  // 2) 단축키(Ctrl+Space) 등 명시적 호출
  if (options.forceExplicit) {
    const boundary = Math.max(
      lineBefore.lastIndexOf(" "),
      lineBefore.lastIndexOf("\t"),
      lineBefore.lastIndexOf("]"),
      lineBefore.lastIndexOf("("),
    );
    const start = lineStart + boundary + 1;
    const query = text.slice(start, caret);
    const matches = searchAutocompleteEntries(entries, query, {
      ...options,
      mode: "explicit",
      limit: options.limit ?? 10,
    });
    return {
      mode: "explicit",
      replaceStart: start,
      replaceEnd: caret,
      query,
      trailingParticle: "",
      matches,
    };
  }

  // 3) 자연어 자동완성: 단어 중간에 커서가 있거나 공백 직후면 자동 팝업 생략
  if (isMidWordRight(text, caret)) return null;
  if (caret === 0 || /\s/.test(text[caret - 1])) return null;

  // 커서 왼쪽 최대 28자 윈도우에서 구두점·괄호·대괄호 경계까지 잘라낸다
  const windowStart = Math.max(lineStart, caret - 28);
  const windowText = text.slice(windowStart, caret);
  let hardStop = -1;
  for (let i = windowText.length - 1; i >= 0; i -= 1) {
    if (/[\[\]()<>,;|!?→•·"'`~:]/.test(windowText[i])) {
      hardStop = i;
      break;
    }
  }
  const cleanStart = windowStart + hardStop + 1;
  const cleanSlice = text.slice(cleanStart, caret);

  // 후보 시작점 수집 (최대 4단어, 긴 구간 우선)
  const candidateStarts: number[] = [];
  if (cleanSlice.length > 0 && !/\s/.test(cleanSlice[0])) {
    candidateStarts.push(cleanStart);
  }
  for (let i = 0; i < cleanSlice.length - 1; i += 1) {
    if (/\s/.test(cleanSlice[i]) && !/\s/.test(cleanSlice[i + 1])) {
      candidateStarts.push(cleanStart + i + 1);
    }
  }
  const boundedStarts = candidateStarts.slice(-4);

  let bestNatural: AutocompleteTriggerResult | null = null;
  let bestRank = -1;

  for (const start of boundedStarts) {
    const rawSpan = text.slice(start, caret);
    if (!meetsNaturalMinLength(rawSpan)) continue;

    // 3a) 원문 그대로 자연어 전방/자모 일치 검사
    const directMatches = searchAutocompleteEntries(entries, rawSpan, {
      ...options,
      mode: "natural",
      limit: options.limit ?? 6,
    });

    if (directMatches.length > 0) {
      const topScore = directMatches[0].score;
      const spanLen = normalizeCompact(rawSpan).length;
      const rank = spanLen * 2000 + topScore;
      if (rank > bestRank) {
        bestRank = rank;
        bestNatural = {
          mode: "natural",
          replaceStart: start,
          replaceEnd: caret,
          query: rawSpan,
          trailingParticle: "",
          matches: directMatches,
        };
      }
      continue;
    }

    // 3b) 원문 일치가 없을 때만 끝 조사("을/를/은/는/으로..." 등) 분리 후 정확 일치 폴백
    for (const particle of KOREAN_PARTICLES) {
      if (!rawSpan.endsWith(particle) || rawSpan.length <= particle.length) continue;
      const stem = rawSpan.slice(0, rawSpan.length - particle.length);
      if (normalizeCompact(stem).length < 2) continue;
      const stemMatches = searchAutocompleteEntries(entries, stem, {
        ...options,
        mode: "natural",
        limit: options.limit ?? 6,
      }).filter((m) => m.matchType === "exact");

      if (stemMatches.length > 0) {
        const spanLen = normalizeCompact(stem).length;
        const rank = spanLen * 2000 + stemMatches[0].score - 10;
        if (rank > bestRank) {
          bestRank = rank;
          bestNatural = {
            mode: "natural",
            replaceStart: start,
            replaceEnd: caret - particle.length,
            query: stem,
            trailingParticle: particle,
            matches: stemMatches,
          };
        }
        break;
      }
    }
  }

  return bestNatural;
}

/** GuideEntityPicker(모달 피커)에서도 공백 무시 + 자모 전방 일치를 공유하기 위한 유틸 */
export function matchEntityPickerQuery(
  candidate: { name: string; ko?: string | null; text: string },
  rawQuery: string,
): number {
  const qCompact = normalizeCompact(rawQuery);
  if (!qCompact) return 1;
  const nameCompact = normalizeCompact(candidate.name);
  const koCompact = normalizeCompact(candidate.ko);
  const textCompact = normalizeCompact(candidate.text);

  if (koCompact === qCompact || nameCompact === qCompact) return 1000;
  if (koCompact.startsWith(qCompact) || nameCompact.startsWith(qCompact)) return 800;

  const qJamo = decomposeHangulJamo(rawQuery);
  const koJamo = decomposeHangulJamo(candidate.ko);
  if (qJamo.length >= 2 && koJamo.startsWith(qJamo)) return 740;

  if (koCompact.includes(qCompact) || nameCompact.includes(qCompact)) return 520;
  if (qJamo.length >= 2 && koJamo.includes(qJamo)) return 460;

  if (isChosungOnlyQuery(rawQuery)) {
    const koCho = extractChosung(candidate.ko);
    if (koCho.startsWith(qCompact)) return 420;
    if (koCho.includes(qCompact)) return 320;
  }

  const words = rawQuery.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (words.every((w) => candidate.text.includes(w) || textCompact.includes(normalizeCompact(w)))) {
    return 200;
  }
  return 0;
}

/** 텍스트 본문에서 `[[kind:target]]` 참조 토큰 목록을 추출한다 (에디터 하단 실시간 참조 칩 표시용) */
export function extractGuideTokens(text: string): string[] {
  if (!text) return [];
  const seen = new Set<string>();
  const out: string[] = [];
  const pattern = /\[\[\s*(?:item|gem|socketable|passive|slot|skill)\s*:[^\[\]\n]+\]\]/gi;
  for (const m of text.matchAll(pattern)) {
    const token = m[0];
    if (!seen.has(token)) {
      seen.add(token);
      out.push(token);
    }
  }
  return out;
}
