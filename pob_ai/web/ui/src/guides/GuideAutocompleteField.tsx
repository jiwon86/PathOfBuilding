// 무부하(서버 요청 0회) 자연어·[[ 인라인 자동완성 텍스트 입력 컴포넌트 + 실시간 참조 칩 스트립
// - "번개화살"처럼 자연어 입력 시 커서 바로 아래에 후보 팝오버 표시 (Tab / 클릭 / ↑↓+Enter로 [[...]] 토큰 치환)
// - 한글 IME 조합 보호 (compositionstart/end + isComposing + keyCode 229 + Safari Enter 방어)
// - document.execCommand("insertText") 우선 사용으로 브라우저 네이티브 Ctrl+Z 실행 취소 보존

import React, {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import type { GameId, TreeAssetManifest, TreeLayout } from "../types";
import { useI18n } from "../i18n";
import { GuideIcon } from "./GuideEntity";
import { GuideRichText } from "./GuideRichText";
import {
  detectAutocompleteContext,
  extractGuideTokens,
  searchAutocompleteEntries,
  type AutocompleteEntry,
  type AutocompleteKind,
  type AutocompleteTriggerResult,
} from "./guideAutocomplete";
import type { GuideDocument, GuideStage, GuideStageSnapshot } from "./types";

export interface GuideAutocompleteFieldProps {
  multiline?: boolean;
  rows?: number;
  className?: string;
  value: string;
  placeholder?: string;
  ariaLabel?: string;
  /** 필드 식별 키 (단계·문서·필드 전환 시 스테일 팝오버 자동 취소) */
  contextKey: string;
  entries: readonly AutocompleteEntry[];
  boostedNames?: ReadonlySet<string>;
  boostedNodeIds?: ReadonlySet<number>;
  recentTokens?: ReadonlySet<string>;
  assets?: TreeAssetManifest;
  onChange: (nextValue: string) => void;
  onFocusElement?: (el: HTMLTextAreaElement | HTMLInputElement) => void;
  onInsertedToken?: (token: string) => void;
  /** 단일 행 입력에서 자동완성이 닫힌 상태로 Enter를 누를 때 호출 (체크리스트 빠른 행 추가용) */
  onEnterKey?: () => void;
}

type ExplicitFilter = "all" | "build" | "gem" | "item" | "socketable" | "passive";

interface CaretCoords {
  left: number;
  top: number;
  bottom: number;
  lineHeight: number;
}

// ── 단일 히든 미러 div 재사용으로 커서 화면 좌표 계산 (DOM 스래싱 방지) ──────
let sharedMirrorEl: HTMLDivElement | null = null;

const MIRROR_STYLE_PROPS = [
  "direction",
  "boxSizing",
  "overflowX",
  "overflowY",
  "borderTopWidth",
  "borderRightWidth",
  "borderBottomWidth",
  "borderLeftWidth",
  "borderStyle",
  "paddingTop",
  "paddingRight",
  "paddingBottom",
  "paddingLeft",
  "fontStyle",
  "fontVariant",
  "fontWeight",
  "fontStretch",
  "fontSize",
  "fontSizeAdjust",
  "lineHeight",
  "fontFamily",
  "textAlign",
  "textTransform",
  "textIndent",
  "textDecoration",
  "letterSpacing",
  "wordSpacing",
  "tabSize",
  "wordBreak",
  "overflowWrap",
] as const;

function getMirrorElement(): HTMLDivElement {
  if (sharedMirrorEl && document.body.contains(sharedMirrorEl)) {
    return sharedMirrorEl;
  }
  const div = document.createElement("div");
  div.setAttribute("aria-hidden", "true");
  div.style.position = "fixed";
  div.style.top = "-9999px";
  div.style.left = "-9999px";
  div.style.visibility = "hidden";
  div.style.pointerEvents = "none";
  div.style.zIndex = "-1";
  document.body.appendChild(div);
  sharedMirrorEl = div;
  return div;
}

function measureCaretCoords(
  el: HTMLTextAreaElement | HTMLInputElement,
  caretPos: number,
): CaretCoords {
  const rect = el.getBoundingClientRect();
  const computed = window.getComputedStyle(el);
  const mirror = getMirrorElement();
  const isTextarea = el.tagName === "TEXTAREA";

  for (const prop of MIRROR_STYLE_PROPS) {
    mirror.style[prop] = computed[prop];
  }
  mirror.style.width = `${el.clientWidth}px`;
  mirror.style.whiteSpace = isTextarea ? "pre-wrap" : "pre";
  mirror.style.wordWrap = isTextarea ? "break-word" : "normal";

  const clamped = Math.max(0, Math.min(caretPos, el.value.length));
  const beforeText = el.value.slice(0, clamped);
  mirror.textContent = beforeText;

  const marker = document.createElement("span");
  marker.textContent = el.value.slice(clamped, clamped + 1) || "\u200b";
  mirror.appendChild(marker);

  const lineHeightRaw = parseFloat(computed.lineHeight);
  const fontSizeRaw = parseFloat(computed.fontSize) || 13;
  const lineHeight = Number.isFinite(lineHeightRaw) ? lineHeightRaw : Math.round(fontSizeRaw * 1.48);

  const x = rect.left + marker.offsetLeft - el.scrollLeft;
  const y = rect.top + marker.offsetTop - el.scrollTop;

  mirror.textContent = "";

  return {
    left: Math.max(rect.left + 4, Math.min(x, rect.right - 20)),
    top: Math.max(rect.top, Math.min(y, rect.bottom)),
    bottom: Math.max(rect.top + lineHeight, Math.min(y + lineHeight, rect.bottom + 4)),
    lineHeight,
  };
}

function kindMeta(kind: AutocompleteKind, isKo: boolean): { label: string; cls: string } {
  switch (kind) {
    case "skill":
      return { label: isKo ? "단계 스킬" : "Stage Skill", cls: "is-stage" };
    case "slot":
      return { label: isKo ? "단계 장비" : "Stage Gear", cls: "is-stage" };
    case "gem":
      return { label: isKo ? "젬" : "Gem", cls: "is-gem" };
    case "item":
      return { label: isKo ? "장비" : "Item", cls: "is-item" };
    case "socketable":
      return { label: isKo ? "룬·주얼" : "Rune/Jewel", cls: "is-sock" };
    case "passive":
      return { label: isKo ? "패시브" : "Passive", cls: "is-passive" };
  }
}

const EXPLICIT_TABS: Array<{ key: ExplicitFilter; ko: string; en: string }> = [
  { key: "all", ko: "전체", en: "All" },
  { key: "build", ko: "내 빌드", en: "Build" },
  { key: "gem", ko: "젬", en: "Gems" },
  { key: "item", ko: "장비", en: "Items" },
  { key: "socketable", ko: "룬", en: "Runes" },
  { key: "passive", ko: "패시브", en: "Passives" },
];

export function GuideAutocompleteField({
  multiline = true,
  rows = 3,
  className,
  value,
  placeholder,
  ariaLabel,
  contextKey,
  entries,
  boostedNames,
  boostedNodeIds,
  recentTokens,
  assets,
  onChange,
  onFocusElement,
  onInsertedToken,
  onEnterKey,
}: GuideAutocompleteFieldProps) {
  const { isKo, t } = useI18n();
  const listId = useId();

  const inputRef = useRef<HTMLTextAreaElement | HTMLInputElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const isComposingRef = useRef(false);
  const justEndedCompositionAtRef = useRef(0);
  const suppressRef = useRef<{ start: number; query: string } | null>(null);
  const pendingPickRef = useRef<{
    entry: AutocompleteEntry;
    replaceStart: number;
    replaceEnd: number;
    expectedSlice: string;
  } | null>(null);
  const applyingInsertRef = useRef(false);

  const [trigger, setTrigger] = useState<AutocompleteTriggerResult | null>(null);
  const [explicitFilter, setExplicitFilter] = useState<ExplicitFilter>("all");
  const [activeIndex, setActiveIndex] = useState<number>(-1);
  const [popoverPos, setPopoverPos] = useState<{
    left: number;
    top: number;
    maxHeight: number;
    dockedBottom?: boolean;
  } | null>(null);

  // 단계·문서·필드가 바뀌면 스테일 팝오버 즉시 정리
  useEffect(() => {
    setTrigger(null);
    setActiveIndex(-1);
    setExplicitFilter("all");
    suppressRef.current = null;
    pendingPickRef.current = null;
  }, [contextKey]);

  const displayedMatches = useMemo(() => {
    if (!trigger) return [];
    if (trigger.mode === "natural" || explicitFilter === "all") {
      return trigger.matches;
    }
    return searchAutocompleteEntries(entries, trigger.query, {
      mode: "explicit",
      limit: 10,
      kindFilter: explicitFilter,
      boostedNames,
      boostedNodeIds,
      recentTokens,
    });
  }, [trigger, explicitFilter, entries, boostedNames, boostedNodeIds, recentTokens]);

  const closePopover = useCallback(() => {
    setTrigger(null);
    setActiveIndex(-1);
    setExplicitFilter("all");
  }, []);

  const evaluateAtCaret = useCallback(
    (
      el: HTMLTextAreaElement | HTMLInputElement,
      textVal: string,
      opts?: { forceExplicit?: boolean },
    ) => {
      if (applyingInsertRef.current) return;
      const start = el.selectionStart ?? textVal.length;
      const end = el.selectionEnd ?? textVal.length;

      const detected = detectAutocompleteContext(textVal, start, end, entries, {
        boostedNames,
        boostedNodeIds,
        recentTokens,
        forceExplicit: opts?.forceExplicit,
      });

      if (!detected) {
        setTrigger(null);
        setActiveIndex(-1);
        suppressRef.current = null;
        return;
      }

      // Esc로 닫은 동일 자연어 구간은 문자가 바뀌기 전까지 재표시하지 않는다
      if (
        detected.mode === "natural" &&
        suppressRef.current &&
        suppressRef.current.start === detected.replaceStart &&
        suppressRef.current.query === detected.query
      ) {
        setTrigger(null);
        return;
      }
      suppressRef.current = null;

      setTrigger(detected);
      // 자연어 모드에서는 Enter 줄바꿈 오작동 방지를 위해 기본 선택을 비워두고,
      // 명시적 `[[` / Ctrl+Space 모드에서는 첫 항목을 바로 선택해 Enter로 즉시 삽입 가능하게 한다.
      setActiveIndex(detected.mode === "explicit" && detected.matches.length > 0 ? 0 : -1);
      if (detected.mode === "natural") {
        setExplicitFilter("all");
      }
    },
    [entries, boostedNames, boostedNodeIds, recentTokens],
  );

  // 팝오버 화면 위치 계산 (커서 바로 아래 · 하단 공간 부족 시 위로 자동 플립 · 모바일 하단 도킹)
  const updatePopoverPosition = useCallback(() => {
    const el = inputRef.current;
    if (!trigger || !el || !document.contains(el)) {
      setPopoverPos(null);
      return;
    }

    const vv = window.visualViewport;
    const vw = vv?.width ?? window.innerWidth;
    const vh = vv?.height ?? window.innerHeight;
    const vTop = vv?.offsetTop ?? 0;

    if (vw <= 680) {
      setPopoverPos({
        left: 8,
        top: vTop + vh - 252,
        maxHeight: 240,
        dockedBottom: true,
      });
      return;
    }

    const coords = measureCaretCoords(el, trigger.replaceStart);
    const popWidth = 340;
    const estHeight = Math.min(310, Math.max(150, popoverRef.current?.offsetHeight ?? 260));
    const pad = 10;

    const spaceBelow = vTop + vh - coords.bottom - pad;
    const spaceAbove = coords.top - vTop - pad;
    const placeAbove = spaceBelow < Math.min(200, estHeight) && spaceAbove > spaceBelow;

    const left = Math.max(pad, Math.min(coords.left, vw - popWidth - pad));
    if (placeAbove) {
      const maxH = Math.max(130, Math.min(310, spaceAbove - 6));
      const actualH = Math.min(estHeight, maxH);
      setPopoverPos({
        left,
        top: Math.max(vTop + pad, coords.top - actualH - 6),
        maxHeight: maxH,
      });
    } else {
      const maxH = Math.max(130, Math.min(310, spaceBelow - 6));
      setPopoverPos({
        left,
        top: Math.min(vTop + vh - 120, coords.bottom + 4),
        maxHeight: maxH,
      });
    }
  }, [trigger]);

  useLayoutEffect(() => {
    updatePopoverPosition();
  }, [updatePopoverPosition, displayedMatches.length]);

  useEffect(() => {
    if (!trigger) return;
    const onReposition = () => updatePopoverPosition();
    const onOutsideDown = (e: MouseEvent) => {
      const target = e.target as Node | null;
      if (
        target &&
        (inputRef.current?.contains(target) || popoverRef.current?.contains(target))
      ) {
        return;
      }
      closePopover();
    };
    window.addEventListener("resize", onReposition);
    window.addEventListener("scroll", onReposition, true);
    window.visualViewport?.addEventListener("resize", onReposition);
    window.addEventListener("mousedown", onOutsideDown, true);
    return () => {
      window.removeEventListener("resize", onReposition);
      window.removeEventListener("scroll", onReposition, true);
      window.visualViewport?.removeEventListener("resize", onReposition);
      window.removeEventListener("mousedown", onOutsideDown, true);
    };
  }, [trigger, updatePopoverPosition, closePopover]);

  // 활성 후보가 스크롤 영역 안에 보이도록 유지
  useEffect(() => {
    if (activeIndex < 0 || !popoverRef.current) return;
    const item = popoverRef.current.querySelector<HTMLElement>(
      `[data-ac-index="${activeIndex}"]`,
    );
    item?.scrollIntoView({ block: "nearest" });
  }, [activeIndex]);

  /**
   * 선택된 엔티티 토큰으로 정확한 UTF-16 구간 `[replaceStart, replaceEnd)`을 치환한다.
   * - `execCommand("insertText")`를 우선 시도해 브라우저 Ctrl+Z 실행 취소 이력을 보존한다.
   */
  const commitReplacement = useCallback(
    (
      entry: AutocompleteEntry,
      replaceStart: number,
      replaceEnd: number,
      expectedSlice?: string,
    ) => {
      const el = inputRef.current;
      if (!el || !document.contains(el)) return;

      const currentVal = el.value;
      const safeStart = Math.max(0, Math.min(replaceStart, currentVal.length));
      const safeEnd = Math.max(safeStart, Math.min(replaceEnd, currentVal.length));
      if (
        expectedSlice !== undefined &&
        currentVal.slice(safeStart, safeEnd) !== expectedSlice
      ) {
        // 다른 입력으로 구간이 변했으면 스테일 치환을 막고 종료한다
        closePopover();
        return;
      }

      const token = entry.token;
      const nextCursor = safeStart + token.length;

      applyingInsertRef.current = true;
      closePopover();

      let usedNativeUndo = false;
      try {
        el.focus();
        el.setSelectionRange(safeStart, safeEnd);
        if (typeof document.execCommand === "function") {
          const prevVal = el.value;
          const ok = document.execCommand("insertText", false, token);
          if (ok && el.value !== prevVal) {
            usedNativeUndo = true;
            onChange(el.value);
          }
        }
      } catch {
        usedNativeUndo = false;
      }

      if (!usedNativeUndo) {
        const nextVal = currentVal.slice(0, safeStart) + token + currentVal.slice(safeEnd);
        onChange(nextVal);
      }

      onInsertedToken?.(token);
      window.requestAnimationFrame(() => {
        applyingInsertRef.current = false;
        if (inputRef.current && document.contains(inputRef.current)) {
          inputRef.current.focus();
          inputRef.current.setSelectionRange(nextCursor, nextCursor);
        }
      });
    },
    [closePopover, onChange, onInsertedToken],
  );

  const selectCandidate = useCallback(
    (entry: AutocompleteEntry) => {
      if (!trigger || !inputRef.current) return;
      const el = inputRef.current;
      const expectedSlice = el.value.slice(trigger.replaceStart, trigger.replaceEnd);

      // 한글 IME 마지막 음절 조합 중 클릭 시: 먼저 blur로 조합을 안전하게 종료시킨 뒤 치환한다("번개 화살살" 중복 방지)
      if (isComposingRef.current) {
        pendingPickRef.current = {
          entry,
          replaceStart: trigger.replaceStart,
          replaceEnd: trigger.replaceEnd,
          expectedSlice,
        };
        el.blur();
        return;
      }

      commitReplacement(entry, trigger.replaceStart, trigger.replaceEnd, expectedSlice);
    },
    [trigger, commitReplacement],
  );

  const handleCompositionStart = () => {
    isComposingRef.current = true;
  };

  const handleCompositionEnd = (
    e: React.CompositionEvent<HTMLTextAreaElement | HTMLInputElement>,
  ) => {
    isComposingRef.current = false;
    justEndedCompositionAtRef.current = performance.now();
    const el = e.currentTarget;

    if (pendingPickRef.current) {
      const pending = pendingPickRef.current;
      pendingPickRef.current = null;
      window.requestAnimationFrame(() => {
        if (!inputRef.current) return;
        // 조합 확정 후 실제 커서 끝을 기준으로 끝 오프셋 보정
        const finalizedCaret = inputRef.current.selectionEnd ?? pending.replaceEnd;
        const endPos = Math.max(pending.replaceEnd, finalizedCaret);
        commitReplacement(pending.entry, pending.replaceStart, endPos);
      });
      return;
    }

    // 조합 확정 직후 실제 커서·값 기준으로 후보 최신화
    window.requestAnimationFrame(() => {
      if (inputRef.current && document.activeElement === inputRef.current) {
        evaluateAtCaret(inputRef.current, inputRef.current.value);
      }
    });
  };

  const handleChange = (e: React.ChangeEvent<HTMLTextAreaElement | HTMLInputElement>) => {
    const el = e.currentTarget;
    const nextVal = el.value;
    onFocusElement?.(el);
    onChange(nextVal);
    if (!applyingInsertRef.current) {
      evaluateAtCaret(el, nextVal);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement | HTMLInputElement>) => {
    const el = e.currentTarget;

    // Ctrl+Space: 언제든 명시적 인라인 자동완성 열기
    if (e.ctrlKey && e.code === "Space") {
      e.preventDefault();
      evaluateAtCaret(el, el.value, { forceExplicit: true });
      return;
    }

    // 한글 IME 조합 중 키 이벤트(및 macOS Safari compositionend 직후 1회 Enter)는 절대 가로채지 않는다
    if (isComposingRef.current || e.nativeEvent.isComposing || e.keyCode === 229) {
      return;
    }
    if (e.key === "Enter" && performance.now() - justEndedCompositionAtRef.current < 40) {
      return;
    }

    if (!trigger) {
      if (!multiline && e.key === "Enter" && onEnterKey) {
        e.preventDefault();
        onEnterKey();
      }
      return;
    }

    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      if (trigger.mode === "natural") {
        suppressRef.current = { start: trigger.replaceStart, query: trigger.query };
      }
      closePopover();
      return;
    }

    if (displayedMatches.length === 0) return;

    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((prev) => (prev + 1 >= displayedMatches.length ? 0 : prev + 1));
      return;
    }

    if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((prev) => (prev <= 0 ? displayedMatches.length - 1 : prev - 1));
      return;
    }

    if (e.key === "Tab") {
      e.preventDefault();
      const targetIdx = activeIndex >= 0 && activeIndex < displayedMatches.length ? activeIndex : 0;
      selectCandidate(displayedMatches[targetIdx].entry);
      return;
    }

    if (e.key === "Enter") {
      // 자연어 모드에서 방향키로 명시적으로 고르지 않았다면(activeIndex === -1) 평범한 줄바꿈을 유지한다
      if (activeIndex >= 0 && activeIndex < displayedMatches.length) {
        e.preventDefault();
        selectCandidate(displayedMatches[activeIndex].entry);
      } else if (trigger.mode === "natural") {
        closePopover();
      }
    }
  };

  const handleFocus = (e: React.FocusEvent<HTMLTextAreaElement | HTMLInputElement>) => {
    onFocusElement?.(e.currentTarget);
  };

  const handleClick = (e: React.MouseEvent<HTMLTextAreaElement | HTMLInputElement>) => {
    if (isComposingRef.current) return;
    if (trigger) {
      evaluateAtCaret(e.currentTarget, e.currentTarget.value);
    }
  };

  const handleKeyUp = (e: React.KeyboardEvent<HTMLTextAreaElement | HTMLInputElement>) => {
    if (isComposingRef.current) return;
    if (
      e.key === "ArrowDown" ||
      e.key === "ArrowUp" ||
      e.key === "Escape" ||
      e.key === "Tab" ||
      e.key === "Enter"
    ) {
      return;
    }
    if (trigger) {
      evaluateAtCaret(e.currentTarget, e.currentTarget.value);
    }
  };

  const setMergedRef = (node: HTMLTextAreaElement | HTMLInputElement | null) => {
    inputRef.current = node;
  };

  const isOpen = Boolean(trigger && popoverPos && (trigger.mode === "explicit" || displayedMatches.length > 0));
  const activeOptionId =
    isOpen && activeIndex >= 0 && activeIndex < displayedMatches.length
      ? `${listId}-opt-${activeIndex}`
      : undefined;

  const sharedInputProps = {
    ref: setMergedRef as never,
    className: className ?? (multiline ? "gd-textarea" : "gd-input"),
    value,
    placeholder,
    "aria-label": ariaLabel,
    "aria-autocomplete": "list" as const,
    "aria-expanded": isOpen,
    "aria-controls": isOpen ? listId : undefined,
    "aria-activedescendant": activeOptionId,
    onFocus: handleFocus,
    onChange: handleChange,
    onKeyDown: handleKeyDown,
    onKeyUp: handleKeyUp,
    onClick: handleClick,
    onCompositionStart: handleCompositionStart,
    onCompositionEnd: handleCompositionEnd,
  };

  return (
    <>
      {multiline ? (
        <textarea {...sharedInputProps} rows={rows} />
      ) : (
        <input {...sharedInputProps} type="text" />
      )}

      {isOpen &&
        trigger &&
        popoverPos &&
        createPortal(
          <div
            ref={popoverRef}
            className={`gd-ac-popover ${popoverPos.dockedBottom ? "is-mobile-dock" : ""}`}
            style={{
              left: `${popoverPos.left}px`,
              top: `${popoverPos.top}px`,
              maxHeight: `${popoverPos.maxHeight}px`,
            }}
          >
            {trigger.mode === "explicit" ? (
              <div className="gd-ac-head is-explicit">
                <div className="gd-ac-filter-tabs" role="tablist" aria-label={t("종류 필터", "Filter kind")}>
                  {EXPLICIT_TABS.map((tab) => (
                    <button
                      key={tab.key}
                      type="button"
                      role="tab"
                      aria-selected={explicitFilter === tab.key}
                      className={explicitFilter === tab.key ? "is-active" : ""}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => {
                        setExplicitFilter(tab.key);
                        setActiveIndex(0);
                      }}
                    >
                      {isKo ? tab.ko : tab.en}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="gd-ac-head">
                <span className="gd-ac-query-label">
                  {t(`"${trigger.query}" 링크로 변환`, `Link "${trigger.query}"`)}
                  {trigger.trailingParticle && (
                    <em className="gd-ac-particle"> (+{trigger.trailingParticle})</em>
                  )}
                </span>
                <span className="gd-ac-count" aria-live="polite">
                  {displayedMatches.length}
                </span>
              </div>
            )}

            <div
              id={listId}
              role="listbox"
              aria-label={t("아이템·젬·패시브 자동완성", "Entity autocomplete")}
              className="gd-ac-list"
            >
              {displayedMatches.length === 0 ? (
                <div className="gd-ac-empty" role="status">
                  {t("일치하는 아이템·젬·패시브가 없습니다.", "No matching items, gems, or passives.")}
                </div>
              ) : (
                displayedMatches.map((match, idx) => {
                  const { entry } = match;
                  const primary = (isKo && entry.ko) || entry.name;
                  const secondary = isKo && entry.ko && entry.ko !== entry.name ? entry.name : entry.ko;
                  const badge = kindMeta(entry.kind, isKo);
                  const isSelected = idx === activeIndex;
                  const isInBuild = Boolean(
                    !entry.isStageRef &&
                      (entry.inCurrentBuild ||
                        boostedNames?.has(entry.enCompact) ||
                        (entry.node && boostedNodeIds?.has(entry.node.id))),
                  );

                  return (
                    <button
                      key={entry.token}
                      id={`${listId}-opt-${idx}`}
                      data-ac-index={idx}
                      type="button"
                      role="option"
                      tabIndex={-1}
                      aria-selected={isSelected}
                      className={`gd-ac-option ${isSelected ? "is-active" : ""}`}
                      onMouseEnter={() => setActiveIndex(idx)}
                      onMouseDown={(e) => {
                        // IME 조합 중이 아닐 때만 focus 유지를 위해 preventDefault
                        if (!isComposingRef.current) {
                          e.preventDefault();
                        }
                        selectCandidate(entry);
                      }}
                    >
                      <span className="gd-ac-icon">
                        <GuideIcon icon={entry.icon} node={entry.node} assets={assets} size={22} />
                      </span>
                      <span className="gd-ac-main">
                        <span className="gd-ac-name-row">
                          <strong className="gd-ac-name">{primary}</strong>
                          {secondary && secondary !== primary && (
                            <span className="gd-ac-alt">{secondary}</span>
                          )}
                        </span>
                        {entry.sub && (
                          <span className="gd-ac-sub">{entry.sub}</span>
                        )}
                      </span>
                      <span className="gd-ac-badges">
                        {isInBuild && (
                          <span className="gd-ac-badge is-build">{t("내 빌드", "Equipped")}</span>
                        )}
                        <span className={`gd-ac-badge ${badge.cls}`}>{badge.label}</span>
                      </span>
                    </button>
                  );
                })
              )}
            </div>

            <div className="gd-ac-foot">
              {trigger.mode === "natural" ? (
                <span>
                  <kbd>Tab</kbd> {t("삽입", "Insert")} · <kbd>↑↓</kbd> {t("선택", "Navigate")} ·{" "}
                  <kbd>Enter</kbd> {activeIndex >= 0 ? t("삽입", "Insert") : t("줄바꿈", "Newline")} ·{" "}
                  <kbd>Esc</kbd> {t("닫기", "Dismiss")}
                </span>
              ) : (
                <span>
                  <kbd>Enter</kbd>/<kbd>Tab</kbd> {t("삽입", "Insert")} · <kbd>↑↓</kbd> {t("이동", "Move")} ·{" "}
                  <kbd>Esc</kbd> {t("닫기", "Close")}
                </span>
              )}
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}

/** 입력칸 바로 아래에 현재 본문에 포함된 `[[...]]` 토큰을 [아이콘] 이름 + 호버 툴팁 칩으로 실시간 표시 */
export function GuideFieldReferenceStrip({
  text,
  game,
  guideId,
  stageId,
  snapshot,
  snapshots,
  stages,
  treeLayout,
}: {
  text: string;
  game: GameId;
  guideId?: string;
  stageId?: string;
  snapshot?: GuideStageSnapshot | null;
  snapshots?: GuideDocument["snapshots"];
  stages?: GuideStage[];
  treeLayout?: TreeLayout | null;
}) {
  const { t } = useI18n();
  const tokens = useMemo(() => extractGuideTokens(text), [text]);
  if (tokens.length === 0) return null;

  return (
    <div className="gd-ref-strip" aria-label={t("삽입된 참조 미리보기", "Inserted references preview")}>
      <span className="gd-ref-strip-label">{t("참조", "Links")}</span>
      <div className="gd-ref-strip-chips">
        <GuideRichText
          text={tokens.join(" ")}
          inline
          game={game}
          guideId={guideId}
          stageId={stageId}
          snapshot={snapshot}
          snapshots={snapshots}
          stages={stages}
          treeLayout={treeLayout}
        />
      </div>
    </div>
  );
}
