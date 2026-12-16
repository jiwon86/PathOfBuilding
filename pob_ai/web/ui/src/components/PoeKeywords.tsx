// PoE2 인게임 스타일 점선 밑줄 매커니즘 용어 및 중첩 설명 팝업 시스템
// 공식 KeywordPopups 사전(영문·한국어)을 기반으로 툴팁 내 용어를 자동 식별하고,
// 클릭 시 우측/좌측으로 연쇄 팝업 카드를 열어 [KeywordId|텍스트] 재귀 탐색을 지원한다.

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import { TabDetailSurface, useCompactTooltipSheet } from "./TabDetailSurface";
import type { GameId, GameKeywordsPack, KeywordEntry } from "../types";

interface AnchorRect {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

interface PopupStackItem {
  id: string;
  anchorRect: AnchorRect;
  forceEn: boolean;
  preferredSide: "right" | "left";
}

interface CompiledMatcher {
  regex: RegExp | null;
  aliasToId: Map<string, string>;
  // 한국어 동음이의 용어(예: '동결' -> ['Freeze', 'Frozen'])의 후보 ID 목록
  ambiguousToIds?: Map<string, string[]>;
}

interface CompiledKeywordIndex {
  byId: Record<string, KeywordEntry>;
  byIdLower: Map<string, string>;
  en: CompiledMatcher;
  ko: CompiledMatcher;
  // 한국어 매칭 시 영문 원문(sourceEn)과 교차 검증하는 키워드별 정규식
  verifyEnById: Map<string, RegExp>;
}

interface PoeKeywordContextValue {
  index: CompiledKeywordIndex | null;
  hasOpenPopups: boolean;
  hasOpenPopupsRef: React.MutableRefObject<boolean>;
  setExternalHoverOpen: (open: boolean) => void;
  activeIds: Set<string>;
  ensureKeywords: (game: GameId) => void;
  openKeyword: (
    id: string,
    anchorEl: HTMLElement,
    opts?: { forceEn?: boolean; depth?: number; preferredSide?: "right" | "left" },
  ) => void;
  closeAll: () => void;
  closeFrom: (depth: number) => void;
}

const PoeKeywordContext = createContext<PoeKeywordContextValue | null>(null);

const MAX_POPUP_DEPTH = 4;
const POPUP_WIDTH = 308;
const POPUP_GAP = 10;
const VIEWPORT_PAD = 10;

// [KeywordId|표시텍스트] 또는 [KeywordId] 형식 파싱용 정규식
const BRACKET_LINK_RE = /\[([^\[\]|]+)(?:\|([^\[\]]+))?\]/g;
const HANGUL_CHAR_RE = /[가-힣]/;

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function buildEnMatcher(keywords: Record<string, KeywordEntry>): CompiledMatcher {
  const aliasToId = new Map<string, string>();
  const aliases: string[] = [];

  for (const entry of Object.values(keywords)) {
    if (!entry.autoMatch) continue;
    const rawList = entry.aliasesEn ?? [];
    for (const raw of rawList) {
      const clean = raw.trim();
      if (clean.length < 2 || clean.includes("{") || clean.includes("}")) continue;
      const key = clean.toLowerCase();
      if (!aliasToId.has(key)) {
        aliasToId.set(key, entry.id);
        aliases.push(clean);
      }
    }
  }

  if (aliases.length === 0) return { regex: null, aliasToId };
  // 긴 구문을 우선 매칭해 'Heavy Stun'이 'Stun'보다 먼저 잡히도록 정렬
  aliases.sort((a, b) => b.length - a.length);
  // 구형 Safari에서도 컴파일되도록 왼쪽 경계는 함께 읽고 용어만 첫 그룹에 담는다.
  const pattern = `(?:^|[^A-Za-z0-9])(${aliases.map(escapeRegExp).join("|")})(?![A-Za-z0-9])`;
  return { regex: new RegExp(pattern, "gi"), aliasToId };
}

function buildKoMatcher(
  keywords: Record<string, KeywordEntry>,
  ambiguousAliasesKo?: Record<string, string[]>,
): CompiledMatcher {
  const aliasToId = new Map<string, string>();
  const ambiguousToIds = new Map<string, string[]>();
  const singleHangul: string[] = [];
  const multiTerms: string[] = [];
  const seenTerm = new Set<string>();

  const registerTerm = (clean: string) => {
    if (seenTerm.has(clean)) return;
    seenTerm.add(clean);
    if (clean.length === 1) {
      singleHangul.push(clean);
    } else {
      multiTerms.push(clean);
    }
  };

  for (const entry of Object.values(keywords)) {
    if (!entry.autoMatch) continue;
    const rawList = entry.aliasesKo ?? [];
    for (const raw of rawList) {
      const clean = raw.trim();
      if (!clean || clean.includes("{") || clean.includes("}")) continue;
      if (!HANGUL_CHAR_RE.test(clean)) continue;
      if (!aliasToId.has(clean)) {
        aliasToId.set(clean, entry.id);
        registerTerm(clean);
      }
    }
  }

  // 원문 EN 문맥으로 disambiguate 가능한 한국어 동음이의 별칭 등록 (예: '동결' -> ['Freeze', 'Frozen'])
  if (ambiguousAliasesKo) {
    for (const [rawAlias, rawIds] of Object.entries(ambiguousAliasesKo)) {
      const clean = rawAlias.trim();
      if (!clean || !HANGUL_CHAR_RE.test(clean) || aliasToId.has(clean)) continue;
      const validIds = rawIds.filter((id) => Boolean(keywords[id]));
      if (validIds.length < 2) continue;
      ambiguousToIds.set(clean, validIds);
      registerTerm(clean);
    }
  }

  if (multiTerms.length === 0 && singleHangul.length === 0) {
    return { regex: null, aliasToId, ambiguousToIds };
  }
  multiTerms.sort((a, b) => b.length - a.length);

  const branches: string[] = [];
  if (multiTerms.length > 0) {
    // 2자 이상 한국어 용어는 좌측 한글 경계만 체크해 '포위당한'->'포위', '감전된'->'감전'을 자연스럽게 강조
    branches.push(multiTerms.map(escapeRegExp).join("|"));
  }
  if (singleHangul.length > 0) {
    // 1자 한글 용어(예: 힘)는 양쪽 한글 경계를 모두 확인해 '힘줄'·'경험' 오탐 차단
    branches.push(`(?:${singleHangul.map(escapeRegExp).join("|")})(?![가-힣])`);
  }
  const pattern = `(?:^|[^가-힣])(${branches.join("|")})`;
  return { regex: new RegExp(pattern, "g"), aliasToId, ambiguousToIds };
}

// 한국어 매칭 교차 검증 시 불규칙 굴절·변형으로 인한 누락을 막기 위한 영문 보조 변형 테이블
const VERIFY_EN_EXTRAS: Record<string, readonly string[]> = {
  HeavyStun: ["Heavily Stunned", "Heavily Stun", "Heavily Stunning"],
  Strike: ["Struck"],
  CullingStrike: ["Cullable"],
  Hazard: ["Hazardous"],
  Bleeding: ["Bleed", "Bleeds", "Bled"],
  Channelling: ["Channel", "Channels", "Channelled"],
  Knockback: ["Knocking Back", "Knocked Back", "Knocking Enemies Back"],
  Rarity: ["Normal or Magic", "Rare or Magic"],
  CooldownRecovery: ["Cooldown Recovery Speed", "Cooldown Recovery"],
  PurpleFlamesOfChayula: ["Purple Flames of Chayula"],
  RedFlamesOfChayula: ["Red Flame of Chayula"],
  BlueFlamesOfChayula: ["Blue Flame of Chayula"],
  SpiritOfTheStagPossessedPlayer: ["Spirits of the Stag"],
  SpiritOfTheBearPossessedPlayer: ["Spirits of the Bear"],
  SpiritOfTheBoarPossessedPlayer: ["Spirits of the Boar"],
  SpiritOfTheCatPossessedPlayer: ["Spirits of the Cat"],
  SpiritOfTheOwlPossessedPlayer: ["Spirits of the Owl"],
  SpiritOfTheOxPossessedPlayer: ["Spirits of the Ox"],
  SpiritOfThePrimatePossessedPlayer: ["Spirits of the Primate"],
  SpiritOfTheSerpentPossessedPlayer: ["Spirits of the Serpent"],
  SpiritOfTheWolfPossessedPlayer: ["Spirits of the Wolf"],
};

// 한국어 동음이의 오탐 차단을 위해 키워드의 유효 영문 표현 및 규칙 굴절형 정규식을 생성
function buildVerifyEnRegex(entry: KeywordEntry): RegExp | null {
  const forms = new Set<string>();
  for (const raw of entry.aliasesEn ?? []) {
    const clean = raw.trim();
    if (clean.length >= 2 && !clean.includes("{") && !clean.includes("}")) {
      forms.add(clean);
    }
  }
  const termEn = (entry.termEn ?? "").trim();
  if (termEn.length >= 2 && !termEn.includes("{") && !termEn.includes("}")) {
    forms.add(termEn);
  }
  if (forms.size === 0) return null;

  const expanded = new Set<string>(forms);
  // Freeze와 Frozen은 동음이의('동결') 판별을 위해 상호 굴절형 확장 대상에서 제외
  if (entry.id !== "Freeze" && entry.id !== "Frozen") {
    for (const form of forms) {
      const lower = form.toLowerCase();
      if (lower.endsWith("s") && lower.length > 4 && !lower.endsWith("ss")) {
        expanded.add(form.slice(0, -1));
      }
      const words = form.split(/\s+/).filter(Boolean);
      if (words.length === 0) continue;
      const last = words[words.length - 1];
      const ll = last.toLowerCase();
      const prefix = words.slice(0, -1).join(" ");
      const addLast = (w: string) => {
        expanded.add(prefix ? `${prefix} ${w}` : w);
      };
      if (ll.length >= 4) {
        if (ll.endsWith("e")) {
          addLast(`${last}d`);
          addLast(`${last}s`);
          addLast(`${last.slice(0, -1)}ing`);
        } else if (ll.endsWith("y") && !"aeiou".includes(ll[ll.length - 2] ?? "")) {
          addLast(`${last.slice(0, -1)}ied`);
          addLast(`${last.slice(0, -1)}ies`);
          addLast(`${last}ing`);
        } else if (ll.endsWith("ing")) {
          const base = last.slice(0, -3);
          if (base.length >= 3) {
            if (base.length >= 4 && base[base.length - 1] === base[base.length - 2]) {
              addLast(base.slice(0, -1));
              addLast(`${base.slice(0, -1)}ed`);
              addLast(`${base}ed`);
            } else {
              addLast(base);
              addLast(`${base}e`);
              addLast(`${base}ed`);
            }
          }
        } else if (ll.endsWith("ed")) {
          const base = last.slice(0, -2);
          if (base.length >= 3) {
            addLast(base);
            addLast(`${base}e`);
            addLast(`${base}ing`);
          }
        } else {
          addLast(`${last}s`);
          addLast(`${last}ed`);
          addLast(`${last}ing`);
          if (
            "nptgbd".includes(ll[ll.length - 1] ?? "") &&
            "aeiou".includes(ll[ll.length - 2] ?? "")
          ) {
            addLast(`${last}${last[last.length - 1]}ed`);
            addLast(`${last}${last[last.length - 1]}ing`);
          }
        }
      }
    }
  }

  for (const extra of VERIFY_EN_EXTRAS[entry.id] ?? []) {
    expanded.add(extra);
  }

  const ordered = Array.from(expanded).sort((a, b) => b.length - a.length);
  const patternParts = ordered.map((item) =>
    // 'Ice-Crystal'과 'Ice Crystal' 등 공백·하이픈 표기 차이를 모두 허용
    escapeRegExp(item).replace(/\\-| /g, "[- ]"),
  );
  return new RegExp(`(?:^|[^A-Za-z0-9])(?:${patternParts.join("|")})(?![A-Za-z0-9])`, "i");
}

function compileIndex(pack: GameKeywordsPack): CompiledKeywordIndex {
  const byId = pack.keywords ?? {};
  const byIdLower = new Map<string, string>();
  const verifyEnById = new Map<string, RegExp>();
  for (const [id, entry] of Object.entries(byId)) {
    byIdLower.set(id.toLowerCase(), id);
    if (entry.autoMatch) {
      const verifyRe = buildVerifyEnRegex(entry);
      if (verifyRe) verifyEnById.set(id, verifyRe);
    }
  }
  return {
    byId,
    byIdLower,
    en: buildEnMatcher(byId),
    ko: buildKoMatcher(byId, pack.ambiguousAliasesKo),
    verifyEnById,
  };
}

function resolveAnchorRect(el: HTMLElement): AnchorRect {
  // 툴팁·부모 팝업·씬 말풍선 전체를 앵커로 잡아 설명 카드가 본문을 가리지 않고 옆에 나란히 배치되게 함
  const host = el.closest(".poe-kw-card, .poe-tooltip, .sin-bubble") as HTMLElement | null;
  const r = (host ?? el).getBoundingClientRect();
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
}

// 개별 중첩 매커니즘 팝업 카드 (뷰포트 경계 자동 반전·클램프)
const KeywordPopupCard: React.FC<{
  item: PopupStackItem;
  depth: number;
  entry: KeywordEntry;
  index: CompiledKeywordIndex;
  activeChildId: string | null;
  onOpenChild: (
    id: string,
    el: HTMLElement,
    forceEn: boolean,
    depth: number,
    side: "right" | "left",
  ) => void;
  onCloseFrom: (depth: number) => void;
}> = ({ item, depth, entry, index, activeChildId, onOpenChild, onCloseFrom }) => {
  const { isKo } = useI18n();
  const compact = useCompactTooltipSheet();
  const cardRef = useRef<HTMLDivElement | null>(null);
  const [pos, setPos] = useState<{
    left: number;
    top: number;
    visible: boolean;
    side: "right" | "left";
  }>({
    left: 0,
    top: 0,
    visible: false,
    side: item.preferredSide,
  });

  const useKo = isKo && !item.forceEn;
  const hasKoDef = Boolean(entry.definitionKo && entry.definitionKo.trim().length > 0);
  const showKoContent = useKo && hasKoDef;
  const title = showKoContent && entry.termKo ? entry.termKo : entry.termEn || entry.id;
  const subEn =
    showKoContent && entry.termEn && entry.termEn !== title ? entry.termEn : null;
  const rawDef = showKoContent ? entry.definitionKo! : entry.definitionEn;

  useLayoutEffect(() => {
    const el = cardRef.current;
    if (!el || compact) return;
    const w = el.offsetWidth || POPUP_WIDTH;
    const h = el.offsetHeight || 180;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const a = item.anchorRect;

    // 직전 카드의 진행 방향(우측/좌측)을 우선 유지해 우측 화면에서 연쇄 팝업이 부모 툴팁을 덮지 않게 배치
    const rightX = a.right + POPUP_GAP;
    const leftX = a.left - w - POPUP_GAP;
    const fitsRight = rightX + w <= vw - VIEWPORT_PAD;
    const fitsLeft = leftX >= VIEWPORT_PAD;

    let left: number;
    let side: "right" | "left" = item.preferredSide;
    if (item.preferredSide === "left") {
      if (fitsLeft) {
        left = leftX;
        side = "left";
      } else if (fitsRight) {
        left = rightX;
        side = "right";
      } else {
        left = Math.max(VIEWPORT_PAD, Math.min(vw - w - VIEWPORT_PAD, a.left - 24 * (depth + 1)));
        side = "left";
      }
    } else if (fitsRight) {
      left = rightX;
      side = "right";
    } else if (fitsLeft) {
      left = leftX;
      side = "left";
    } else {
      left = Math.max(VIEWPORT_PAD, Math.min(vw - w - VIEWPORT_PAD, a.left + 24 * (depth + 1)));
      side = "right";
    }
    let top = a.top + (depth > 0 ? 18 : 0);
    if (top + h > vh - VIEWPORT_PAD) {
      top = Math.max(VIEWPORT_PAD, vh - h - VIEWPORT_PAD);
    }
    top = Math.max(VIEWPORT_PAD, top);

    setPos({ left, top, visible: true, side });
  }, [item.anchorRect, item.id, item.preferredSide, depth, rawDef, compact]);

  const paragraphs = useMemo(
    () =>
      rawDef
        .replace(/\r\n/g, "\n")
        .split(/\n{2,}/)
        .map((p) => p.trim())
        .filter(Boolean),
    [rawDef],
  );

  // [KeywordId|표시텍스트] 명시 하이퍼링크를 클릭 가능한 점선 밑줄 버튼으로 렌더링
  const renderDefinitionLine = (text: string) => {
    const nodes: React.ReactNode[] = [];
    let last = 0;
    BRACKET_LINK_RE.lastIndex = 0;
    let match: RegExpExecArray | null;
    let keyIdx = 0;

    while ((match = BRACKET_LINK_RE.exec(text)) !== null) {
      if (match.index > last) {
        nodes.push(<span key={keyIdx++}>{text.slice(last, match.index)}</span>);
      }
      const rawId = match[1].trim();
      const display = (match[2] ?? match[1]).trim();
      const resolvedId = index.byId[rawId]
        ? rawId
        : index.byIdLower.get(rawId.toLowerCase()) ?? null;
      const target = resolvedId ? index.byId[resolvedId] : null;
      const hasDef = Boolean(target && (target.definitionKo || target.definitionEn));

      if (resolvedId && hasDef && resolvedId !== entry.id) {
        const isActive = activeChildId === resolvedId;
        nodes.push(
          <button
            key={`kw-${keyIdx++}`}
            type="button"
            className={`poe-kw-link ${isActive ? "is-open" : ""}`}
            data-kw-id={resolvedId}
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
              onOpenChild(resolvedId, e.currentTarget, item.forceEn, depth, pos.side);
            }}
          >
            {display}
          </button>,
        );
      } else {
        nodes.push(
          <span key={`txt-${keyIdx++}`} className="poe-kw-em">
            {display}
          </span>,
        );
      }
      last = match.index + match[0].length;
    }

    if (last < text.length) {
      nodes.push(<span key={keyIdx}>{text.slice(last)}</span>);
    }
    return nodes;
  };

  return (
    <TabDetailSurface compact={compact} label={title} onClose={() => onCloseFrom(depth)}>
    <div
      ref={cardRef}
      className={`poe-kw-card ${depth > 0 ? "is-nested" : ""}`}
      data-kw-card-id={entry.id}
      data-kw-depth={depth}
      role={compact ? undefined : "dialog"}
      aria-label={compact ? undefined : title}
      style={compact ? undefined : {
        left: pos.left,
        top: pos.top,
        zIndex: 9500 + depth * 5,
        visibility: pos.visible ? "visible" : "hidden",
      }}
      onMouseDown={(e) => e.stopPropagation()}
    >
      <div className="poe-kw-head">
        <div className="poe-kw-head-titles">
          <div className="poe-kw-title">{title}</div>
          {subEn && <div className="poe-kw-sub">{subEn}</div>}
          {useKo && !hasKoDef && <span className="poe-kw-en-badge">EN 원문</span>}
        </div>
        <button
          type="button"
          className="poe-kw-close"
          aria-label={isKo ? "매커니즘 툴팁 닫기" : "Close mechanic tooltip"}
          onClick={(e) => {
            e.stopPropagation();
            onCloseFrom(depth);
          }}
        >
          <X size={13} />
        </button>
      </div>

      <div className="poe-kw-divider" aria-hidden="true" />

      <div className="poe-kw-body">
        {paragraphs.map((para, pIdx) => (
          <p key={pIdx} className="poe-kw-para">
            {para.split("\n").map((line, lIdx) => (
              <React.Fragment key={lIdx}>
                {lIdx > 0 && <br />}
                {renderDefinitionLine(line)}
              </React.Fragment>
            ))}
          </p>
        ))}
      </div>

      {!compact && depth === 0 && (
        <div className="poe-kw-foot">
          {isKo
            ? "밑줄 용어를 클릭해 연속 조회 · Esc 또는 바깥 클릭으로 닫기"
            : "Click underlined terms to inspect deeper · Esc or click outside to close"}
        </div>
      )}
    </div>
    </TabDetailSurface>
  );
};

export const PoeKeywordProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const compact = useCompactTooltipSheet();
  const [pack, setPack] = useState<GameKeywordsPack | null>(null);
  const [stack, setStack] = useState<PopupStackItem[]>([]);
  const [externalHoverOpen, setExternalHoverOpen] = useState(false);
  const fetchedRef = useRef<Set<GameId>>(new Set());
  const hasOpenPopupsRef = useRef(false);

  const hasOpenPopups = stack.length > 0 || externalHoverOpen;
  hasOpenPopupsRef.current = hasOpenPopups;

  const ensureKeywords = useCallback((game: GameId) => {
    if (game !== "poe2") return;
    if (fetchedRef.current.has(game)) return;
    fetchedRef.current.add(game);
    api
      .keywordsPack("poe2")
      .then((res) => {
        if (res && res.keywords && Object.keys(res.keywords).length > 0) {
          setPack(res);
        }
      })
      .catch(() => {
        // 일시적 오류 시 다음 진입 때 재시도 가능하도록 플래그 해제
        fetchedRef.current.delete(game);
      });
  }, []);

  const index = useMemo(() => (pack ? compileIndex(pack) : null), [pack]);

  const closeAll = useCallback(() => {
    setStack([]);
  }, []);

  const closeFrom = useCallback((depth: number) => {
    setStack((prev) => prev.slice(0, depth));
  }, []);

  const openKeyword = useCallback(
    (
      rawId: string,
      anchorEl: HTMLElement,
      opts?: { forceEn?: boolean; depth?: number; preferredSide?: "right" | "left" },
    ) => {
      if (!index) return;
      const id = index.byId[rawId] ? rawId : index.byIdLower.get(rawId.toLowerCase());
      if (!id) return;
      const entry = index.byId[id];
      if (!entry || (!entry.definitionKo && !entry.definitionEn)) return;

      const depth = opts?.depth ?? -1;
      const forceEn = Boolean(opts?.forceEn);
      const preferredSide = opts?.preferredSide ?? "right";
      const anchorRect = resolveAnchorRect(anchorEl);

      setStack((prev) => {
        const nextLevel = depth + 1;
        // 같은 위치에서 같은 키워드를 다시 클릭하면 토글로 닫음
        if (prev[nextLevel]?.id === id && prev.length === nextLevel + 1) {
          return prev.slice(0, nextLevel);
        }
        // 이미 열려 있는 상위 키워드를 재클릭하면 순환 대신 해당 깊이로 포커스 이동
        const existingIdx = prev.findIndex((item) => item.id === id);
        if (existingIdx >= 0 && existingIdx <= depth) {
          return prev.slice(0, existingIdx + 1);
        }
        const trimmed = prev.slice(0, Math.min(nextLevel, MAX_POPUP_DEPTH - 1));
        return [...trimmed, { id, anchorRect, forceEn, preferredSide }];
      });
    },
    [index],
  );

  // Esc 키(캡처 단계로 상위 드로어보다 먼저 처리) 및 바깥 클릭 시 팝업 닫기
  useEffect(() => {
    if (!hasOpenPopups || compact) return;

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        setStack((prev) => prev.slice(0, -1));
      }
    };

    const onPointerDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (!target) return;
      if (target.closest(".poe-kw-card, .poe-kw-link, [data-kw-trigger]")) {
        return;
      }
      setStack([]);
    };

    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("pointerdown", onPointerDown, true);
    return () => {
      window.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("pointerdown", onPointerDown, true);
    };
  }, [hasOpenPopups, compact]);

  const activeIds = useMemo(() => new Set(stack.map((item) => item.id)), [stack]);

  const value = useMemo<PoeKeywordContextValue>(
    () => ({
      index,
      hasOpenPopups,
      hasOpenPopupsRef,
      setExternalHoverOpen,
      activeIds,
      ensureKeywords,
      openKeyword,
      closeAll,
      closeFrom,
    }),
    [index, hasOpenPopups, activeIds, ensureKeywords, openKeyword, closeAll, closeFrom],
  );

  return (
    <PoeKeywordContext.Provider value={value}>
      {children}
      {index &&
        stack.length > 0 &&
        typeof document !== "undefined" &&
        createPortal(
          <div className="poe-kw-layer" aria-live="polite">
            {stack.map((item, depth) => {
              const entry = index.byId[item.id];
              if (!entry) return null;
              const childId = stack[depth + 1]?.id ?? null;
              return (
                <KeywordPopupCard
                  key={`${depth}-${item.id}`}
                  item={item}
                  depth={depth}
                  entry={entry}
                  index={index}
                  activeChildId={childId}
                  onOpenChild={(id, el, forceEn, parentDepth, side) =>
                    openKeyword(id, el, { forceEn, depth: parentDepth, preferredSide: side })
                  }
                  onCloseFrom={closeFrom}
                />
              );
            })}
          </div>,
          document.body,
        )}
    </PoeKeywordContext.Provider>
  );
};

export function usePoeKeywords(): PoeKeywordContextValue {
  const ctx = useContext(PoeKeywordContext);
  if (!ctx) {
    throw new Error("usePoeKeywords must be used inside PoeKeywordProvider");
  }
  return ctx;
}

// 원문 EN 스탯 줄에서 매칭된 키워드 ID 집합 추출 (한국어 동음이의 용어 해소용)
function extractMatchedEnIds(enMatcher: CompiledMatcher, sourceEn?: string): Set<string> | null {
  if (!sourceEn || !enMatcher.regex) return null;
  const matched = new Set<string>();
  enMatcher.regex.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = enMatcher.regex.exec(sourceEn)) !== null) {
    const id = enMatcher.aliasToId.get(m[1].toLowerCase());
    if (id) matched.add(id);
  }
  return matched;
}

// 패시브·장비·스킬 젬 툴팁 및 씬 말풍선에서 PoE2 매커니즘 용어에 점선 밑줄과 클릭 팝업을 입히는 인라인 렌더러
// parseBrackets=true이면 공식 정의의 [KeywordId|표시텍스트] 명시 하이퍼링크를 직접 파싱한다.
export const PoeKeywordText: React.FC<{
  game: GameId;
  text: string;
  useKo: boolean;
  sourceEn?: string;
  parseBrackets?: boolean;
  excludeKeywordId?: string | null;
}> = ({ game, text, useKo, sourceEn, parseBrackets = false, excludeKeywordId = null }) => {
  const { index, activeIds, ensureKeywords, openKeyword } = usePoeKeywords();

  useEffect(() => {
    if (game === "poe2") {
      ensureKeywords("poe2");
    }
  }, [game, ensureKeywords]);

  const segments = useMemo(() => {
    if (!text) return null;

    if (parseBrackets && text.includes("[")) {
      const out: Array<{ text: string; id?: string; emphasized?: boolean }> = [];
      let last = 0;
      BRACKET_LINK_RE.lastIndex = 0;
      let match: RegExpExecArray | null;

      while ((match = BRACKET_LINK_RE.exec(text)) !== null) {
        if (match.index > last) {
          out.push({ text: text.slice(last, match.index) });
        }
        const rawId = match[1].trim();
        const display = (match[2] ?? match[1]).trim();
        const resolvedId =
          game === "poe2" && index
            ? index.byId[rawId]
              ? rawId
              : index.byIdLower.get(rawId.toLowerCase()) ?? null
            : null;
        const target = resolvedId && index ? index.byId[resolvedId] : null;
        const hasDef = Boolean(target && (target.definitionKo || target.definitionEn));

        if (resolvedId && hasDef && resolvedId !== excludeKeywordId) {
          out.push({ text: display, id: resolvedId });
        } else {
          out.push({ text: display, emphasized: true });
        }
        last = match.index + match[0].length;
      }

      if (out.length > 0) {
        if (last < text.length) {
          out.push({ text: text.slice(last) });
        }
        return out;
      }
    }

    if (game !== "poe2" || !index) return null;
    // 한국어 UI에서도 미번역 영문 줄(한글 없음)에는 영문 matcher를 적용해 밑줄이 유지되게 함
    const matchInKo = useKo && HANGUL_CHAR_RE.test(text);
    const matcher = matchInKo ? index.ko : index.en;
    if (!matcher.regex) return null;

    let enMatchedIds: Set<string> | null | undefined;
    const hasAsciiSourceEn = Boolean(sourceEn && /[A-Za-z]/.test(sourceEn));
    const out: Array<{ text: string; id?: string; emphasized?: boolean }> = [];
    matcher.regex.lastIndex = 0;
    let last = 0;
    let match: RegExpExecArray | null;

    while ((match = matcher.regex.exec(text)) !== null) {
      const matchedText = match[1];
      const start = matcher.regex.lastIndex - matchedText.length;
      const lookupKey = matchInKo ? matchedText : matchedText.toLowerCase();
      let id = matcher.aliasToId.get(lookupKey);

      if (id && matchInKo && hasAsciiSourceEn) {
        const verifyRe = index.verifyEnById.get(id);
        if (verifyRe && !verifyRe.test(sourceEn!)) {
          id = undefined;
        }
      } else if (!id && matchInKo && matcher.ambiguousToIds) {
        const candidates = matcher.ambiguousToIds.get(lookupKey);
        if (candidates && candidates.length > 0 && sourceEn) {
          if (enMatchedIds === undefined) {
            enMatchedIds = extractMatchedEnIds(index.en, sourceEn);
          }
          if (enMatchedIds && enMatchedIds.size > 0) {
            const hits = candidates.filter((candId) => enMatchedIds!.has(candId));
            // 원문 EN에서 단 하나의 후보만 확정 매칭될 때만 연결 (예: Freeze vs Frozen)
            if (hits.length === 1) {
              id = hits[0];
            }
          }
        }
      }
      if (!id || id === excludeKeywordId) continue;

      if (start > last) {
        out.push({ text: text.slice(last, start) });
      }
      out.push({ text: matchedText, id });
      last = matcher.regex.lastIndex;
    }

    if (out.length === 0) return null;
    if (last < text.length) {
      out.push({ text: text.slice(last) });
    }
    return out;
  }, [game, index, text, useKo, sourceEn, parseBrackets, excludeKeywordId]);

  // 자동 번역기가 텍스트 노드를 교체해도 사전 로드 후 React가 직접 관리하는 요소를 교체한다.
  if (!segments) return text ? <span>{text}</span> : null;

  return (
    <>
      {segments.map((seg, i) =>
        seg.id ? (
          <button
            key={i}
            type="button"
            className={`poe-kw-link ${activeIds.has(seg.id) ? "is-open" : ""}`}
            data-kw-id={seg.id}
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
              openKeyword(seg.id!, e.currentTarget, { forceEn: !useKo, depth: -1 });
            }}
          >
            {seg.text}
          </button>
        ) : (
          <span key={i} className={seg.emphasized ? "poe-kw-em" : undefined}>
            {seg.text}
          </span>
        ),
      )}
    </>
  );
};
