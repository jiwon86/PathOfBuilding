// 인게임 Ctrl+C 아이템 텍스트를 붙여넣어, 장착하기 전에 DPS·EHP·생명력·에너지 보호막·저항 변화를 비교하는 모달

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, ArrowRight, ClipboardPaste, Loader2, X } from "lucide-react";
import { ApiError, api, formatApiError } from "../api";
import { useI18n } from "../i18n";
import type { BuildState, GameId, ItemCompareResponse, ItemCompareStats, ItemSummary } from "../types";
import { diffItemMods, type ItemModDiff } from "./itemModDiff";
import { PoeItemTooltip, type PlayerRequirementContext } from "./PoeTooltip";
import { SlotSilhouette } from "./SlotSilhouette";

/** 인게임 Ctrl+C 아이템 텍스트는 "Item Class:" 또는 "Rarity:" 줄을 가진다. */
export function looksLikeItemText(text: string): boolean {
  return /^(?:Item Class|Rarity):/m.test(text);
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  return target.isContentEditable || Boolean(target.closest("[contenteditable='true']"));
}

// 다른 모달(가져오기·내보내기·피드백)이 떠 있으면 붙여넣기는 그 모달의 몫이다. 이 비교 모달 자신은 예외.
function anotherModalIsOpen(): boolean {
  return Array.from(document.querySelectorAll(".modal-backdrop")).some(
    (backdrop) => !backdrop.querySelector(".item-cmp-card"),
  );
}

/** 입력란 밖에서 Ctrl+V로 붙여넣은 인게임 아이템 텍스트를 넘겨받는다. 쓰는 컴포넌트가 마운트된 동안만 듣는다. */
export function useItemTextPaste(onItemText: (text: string) => void, enabled = true): void {
  const handlerRef = useRef(onItemText);
  useEffect(() => {
    handlerRef.current = onItemText;
  }, [onItemText]);
  useEffect(() => {
    if (!enabled) return;
    const onPaste = (e: ClipboardEvent) => {
      if (isEditableTarget(e.target) || anotherModalIsOpen()) return;
      const text = e.clipboardData?.getData("text/plain") ?? "";
      if (!looksLikeItemText(text)) return;
      e.preventDefault();
      handlerRef.current(text);
    };
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  }, [enabled]);
}

type StatKind = "big" | "int" | "res";

interface StatCard {
  key: keyof ItemCompareStats;
  ko: string;
  en: string;
  kind: StatKind;
  pct?: "dpsPct" | "ehpPct";
  tone?: "life" | "es" | "fire" | "cold" | "lightning" | "chaos";
}

const STAT_CARDS: StatCard[] = [
  { key: "dps", ko: "DPS", en: "DPS", kind: "big", pct: "dpsPct" },
  { key: "ehp", ko: "EHP", en: "EHP", kind: "big", pct: "ehpPct" },
  { key: "life", ko: "생명력", en: "Life", kind: "int", tone: "life" },
  { key: "es", ko: "에너지 보호막", en: "Energy Shield", kind: "int", tone: "es" },
  { key: "fireRes", ko: "화염 저항", en: "Fire Res", kind: "res", tone: "fire" },
  { key: "coldRes", ko: "냉기 저항", en: "Cold Res", kind: "res", tone: "cold" },
  { key: "lightningRes", ko: "번개 저항", en: "Lightning Res", kind: "res", tone: "lightning" },
  { key: "chaosRes", ko: "카오스 저항", en: "Chaos Res", kind: "res", tone: "chaos" },
];

function fmtStatValue(value: number, kind: StatKind): string {
  if (!Number.isFinite(value)) return "-";
  if (kind === "res") return `${Math.round(value)}%`;
  if (kind === "big") {
    if (Math.abs(value) >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
    if (Math.abs(value) < 100) return value.toFixed(1);
  }
  return Math.round(value).toLocaleString();
}

// 보이는 단위로 반올림한 변화량으로 색을 정한다: 0은 중립, 양수 초록, 음수 빨강.
// pct는 서버가 계산한 퍼센트 값이다(5.3 = +5.3%, 기준값이 0이면 null).
function fmtStatDelta(
  delta: number,
  kind: StatKind,
  pct: number | null | undefined,
): { text: string; pct: string; tone: string } {
  if (!Number.isFinite(delta)) return { text: "-", pct: "", tone: "delta-zero" };
  const step = kind === "big" && Math.abs(delta) < 100 ? 0.1 : 1;
  const shown = Math.round(delta / step) * step;
  if (shown === 0) return { text: "0", pct: "", tone: "delta-zero" };
  return {
    text: `${shown > 0 ? "+" : "-"}${fmtStatValue(Math.abs(shown), kind)}`,
    pct: typeof pct === "number" && Number.isFinite(pct) ? `(${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%)` : "",
    tone: shown > 0 ? "delta-pos" : "delta-neg",
  };
}

interface CompareError {
  message: string;
  /** PoB가 계산하지 못하는 아이템 줄 (unsupported_modifier) */
  lines: string[];
}

function stringList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

// 비교 API 고유의 오류 코드는 서버 문구가 한 언어뿐이라 여기서 두 언어로 바꾼다. 나머지는 공통 처리.
function compareError(err: unknown, isKo: boolean, slotLabel: (slot: string) => string): CompareError {
  if (err instanceof ApiError) {
    if (err.code === "unsupported_modifier") {
      return {
        message: isKo
          ? "PoB가 계산할 수 없는 옵션이 있어 비교할 수 없습니다:"
          : "This item has lines Path of Building cannot calculate, so it cannot be compared:",
        lines: stringList(err.details?.unsupportedLines),
      };
    }
    if (err.code === "invalid_item") {
      return {
        message: isKo
          ? "PoB가 이 아이템의 베이스를 알아보지 못했습니다. 인게임에서 Ctrl+C로 복사한 영문 아이템 텍스트인지 확인해 주세요."
          : "Path of Building does not recognise this item's base. Check that it is the item text copied in game with Ctrl+C.",
        lines: [],
      };
    }
    if (err.code === "invalid_slot") {
      const slots = stringList(err.details?.candidateSlots).map(slotLabel).join(", ");
      return {
        message: slots
          ? isKo
            ? `그 슬롯에는 장착할 수 없습니다. 장착 가능한 슬롯: ${slots}`
            : `It cannot go in that slot. Slots that fit: ${slots}`
          : isKo
            ? "지금 빌드에는 이 아이템을 장착할 수 있는 활성 슬롯이 없습니다."
            : "No active slot in this build can hold this item.",
        lines: [],
      };
    }
  }
  return { message: formatApiError(err, isKo), lines: [] };
}

// 장비 탭과 같은 PoE 툴팁(아이템 아트·프레임·번역·소켓·룬·옵션·키워드 밑줄)으로 한 쪽 아이템을 그린다.
const CompareItemColumn: React.FC<{
  game: GameId;
  label: string;
  slotName: string;
  item: ItemSummary | null;
  modDiff?: ItemModDiff;
  playerContext: PlayerRequirementContext;
}> = ({ game, label, slotName, item, modDiff, playerContext }) => {
  const { t } = useI18n();
  return (
    <div className="item-cmp-col">
      <span className="item-cmp-col-label">{label}</span>
      {item ? (
        <PoeItemTooltip
          game={game}
          item={item}
          modDiff={modDiff}
          slotName={slotName}
          playerContext={playerContext}
          runeLabel={t("장착된 룬 / 소울코어", "Socketed Runes / Soul Cores")}
        />
      ) : (
        <div className="empty-slot-placeholder item-cmp-empty">
          <SlotSilhouette game={game} slotName={slotName} className="empty-slot-art" />
          <div>{t("이 슬롯은 비어 있습니다.", "This slot is empty.")}</div>
        </div>
      )}
    </div>
  );
};

interface Props {
  state: BuildState;
  busy: boolean;
  /** 모달 밖에서 붙여넣은 텍스트. seq가 바뀔 때마다 새 붙여넣기로 보고 바로 비교한다(빈 텍스트면 입력만 기다림). */
  pasted: { text: string; seq: number };
  slotLabel: (slot: string) => string;
  /** 요구 레벨·능력치 충족 여부를 툴팁에 표시하기 위한 캐릭터 정보 */
  playerContext: PlayerRequirementContext;
  prepareBuild?: (expectedRevision?: number) => Promise<BuildState>;
  onEquipped: (next: BuildState) => void;
  onClose: () => void;
}

export const ItemCompareModal: React.FC<Props> = ({
  state,
  busy,
  pasted,
  slotLabel,
  playerContext,
  prepareBuild,
  onEquipped,
  onClose,
}) => {
  const { isKo, t } = useI18n();
  const [text, setText] = useState(pasted.text);
  const [result, setResult] = useState<ItemCompareResponse | null>(null);
  const modDiff = useMemo(
    () => result ? diffItemMods(result.currentItem, result.item) : undefined,
    [result],
  );
  const [comparedText, setComparedText] = useState<string | null>(null);
  // 비교할 때의 빌드 리비전. 모달이 열린 채 Ctrl+Z/Ctrl+Y로 빌드가 바뀌면 결과를 낡은 것으로 본다.
  const [comparedRevision, setComparedRevision] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [equipping, setEquipping] = useState(false);
  // 받은 오류를 그대로 두고 그릴 때 문구로 바꾼다(언어를 바꾸면 문구도 따라 바뀜).
  const [error, setError] = useState<{ cause: unknown } | null>(null);
  const requestSeq = useRef(0);
  const handledPaste = useRef<number | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const revision = state.history?.revision ?? null;

  // 늦게 도착한 이전 요청의 응답은 버린다(슬롯 칩을 연달아 누르거나 새로 붙여넣은 경우).
  const compare = useCallback(
    async (itemText: string, slot?: string) => {
      if (!itemText.trim()) return;
      const seq = ++requestSeq.current;
      setLoading(true);
      setError(null);
      try {
        const prepared = prepareBuild ? await prepareBuild() : null;
        const atRevision = prepared?.history?.revision ?? revision;
        if (seq !== requestSeq.current) return;
        const res = await api.compareItem(state.sessionId, slot ? { itemText, slot } : { itemText });
        if (seq !== requestSeq.current) return;
        setResult(res);
        setComparedText(itemText);
        setComparedRevision(atRevision);
      } catch (err) {
        if (seq !== requestSeq.current) return;
        setResult(null);
        setComparedText(null);
        setError({ cause: err });
      } finally {
        if (seq === requestSeq.current) setLoading(false);
      }
    },
    [state.sessionId, revision, prepareBuild],
  );

  useEffect(() => {
    if (handledPaste.current === pasted.seq) return;
    handledPaste.current = pasted.seq;
    if (!pasted.text) {
      textareaRef.current?.focus();
      return;
    }
    setText(pasted.text);
    void compare(pasted.text);
  }, [pasted.seq, pasted.text, compare]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !equipping) onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose, equipping]);

  const textChanged = result !== null && comparedText !== text;
  const buildChanged = result !== null && comparedRevision !== revision;
  const stale = textChanged || buildChanged;

  const handleTextareaPaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const pastedText = e.clipboardData.getData("text/plain");
    if (!looksLikeItemText(pastedText)) return;
    e.preventDefault();
    setText(pastedText);
    void compare(pastedText);
  };

  // 비교에 쓴 원문(서버가 rawText로 그대로 돌려줌)을 비교한 슬롯에 장착한다.
  const handleEquip = async () => {
    if (!result || stale || equipping || busy) return;
    setEquipping(true);
    setError(null);
    try {
      if (prepareBuild) await prepareBuild(comparedRevision ?? undefined);
      const next = await api.equipItem(state.sessionId, { slot: result.slot, raw: result.item.rawText });
      onEquipped(next);
      onClose();
    } catch (err) {
      setError({ cause: err });
      setEquipping(false);
    }
  };

  const displacedList = result ? result.displaced.map(slotLabel).join(", ") : "";
  const errorView = error ? compareError(error.cause, isKo, slotLabel) : null;

  return createPortal(
    <div
      className="modal-backdrop"
      onClick={() => {
        if (!equipping) onClose();
      }}
    >
      <div
        className="modal-card item-cmp-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="item-cmp-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="item-cmp-head">
          <strong id="item-cmp-title" className="item-cmp-title">
            <ClipboardPaste size={15} />
            {t("아이템 복붙 비교", "Paste & Compare")}
          </strong>
          <button
            type="button"
            className="drawer-close-btn"
            disabled={equipping}
            onClick={onClose}
            aria-label={t("닫기", "Close")}
            title={t("닫기 (Esc)", "Close (Esc)")}
          >
            <X size={16} />
          </button>
        </div>
        <div className="item-cmp-body">
          <p className="item-cmp-hint">
            {t(
              "인게임에서 아이템에 마우스를 올리고 Ctrl+C로 복사한 뒤 여기에 붙여넣으면, 장착하기 전 변화를 바로 비교합니다.",
              "Copy an item in game with Ctrl+C and paste it here to see what it changes before you equip it.",
            )}
          </p>
          <textarea
            ref={textareaRef}
            className="textarea-field item-cmp-input"
            value={text}
            spellCheck={false}
            placeholder={"Item Class: Rings\nRarity: Rare\n..."}
            aria-label={t("아이템 텍스트", "Item text")}
            onChange={(e) => setText(e.target.value)}
            onPaste={handleTextareaPaste}
          />
          <div className="item-cmp-actions">
            <button
              type="button"
              className="btn btn-sm"
              disabled={loading || !text.trim()}
              onClick={() => void compare(text, result && !textChanged ? result.slot : undefined)}
            >
              {loading && <Loader2 size={14} className="spin" />}
              {t("비교", "Compare")}
            </button>
          </div>

          {errorView && (
            <div className="error-banner item-cmp-error" role="alert">
              <span>{errorView.message}</span>
              {errorView.lines.length > 0 && (
                <ul className="item-cmp-error-lines">
                  {errorView.lines.map((line, i) => (
                    <li key={`${i}-${line}`}>{line}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {loading && !result && (
            <div className="item-cmp-loading">
              <Loader2 size={16} className="spin" />
              {t("비교 중…", "Comparing…")}
            </div>
          )}

          {result && (
            <div className={`item-cmp-result ${stale || loading ? "is-stale" : ""}`}>
              {result.candidateSlots.length > 1 && (
                <div className="item-cmp-slots" role="group" aria-label={t("비교할 슬롯", "Slot to compare")}>
                  {result.candidateSlots.map((slot) => (
                    <button
                      key={slot}
                      type="button"
                      className={`item-cmp-slot-chip ${slot === result.slot ? "active" : ""}`}
                      aria-pressed={slot === result.slot}
                      disabled={loading || textChanged}
                      title={slot}
                      onClick={() => {
                        if ((slot !== result.slot || buildChanged) && comparedText) void compare(comparedText, slot);
                      }}
                    >
                      {slotLabel(slot)}
                    </button>
                  ))}
                </div>
              )}

              <div className="item-cmp-grid">
                {STAT_CARDS.map((card) => {
                  const delta = fmtStatDelta(
                    result.delta[card.key],
                    card.kind,
                    card.pct ? result.delta[card.pct] : null,
                  );
                  return (
                    <div key={card.key} className={`item-cmp-stat ${card.tone ? `is-${card.tone}` : ""}`}>
                      <span className="item-cmp-stat-label">{isKo ? card.ko : card.en}</span>
                      <strong className={`item-cmp-stat-delta ${delta.tone}`}>
                        {delta.text}
                        {delta.pct && <span className="item-cmp-stat-pct">{delta.pct}</span>}
                      </strong>
                      <span className="item-cmp-stat-range">
                        {fmtStatValue(result.before[card.key], card.kind)} →{" "}
                        {fmtStatValue(result.after[card.key], card.kind)}
                      </span>
                    </div>
                  );
                })}
              </div>

              {result.displaced.length > 0 && (
                <div className="item-cmp-warning" role="note">
                  <AlertTriangle size={14} />
                  <span>
                    {t(
                      `장착하면 ${displacedList} 슬롯의 장비가 해제됩니다.`,
                      `Equipping this also empties ${displacedList}.`,
                    )}
                  </span>
                </div>
              )}
              {stale && (
                <p className="item-cmp-stale">
                  {textChanged
                    ? t("텍스트가 바뀌었습니다. 다시 비교한 뒤 장착하세요.", "The text changed. Compare again before equipping.")
                    : t("빌드가 바뀌었습니다. 다시 비교한 뒤 장착하세요.", "The build changed. Compare again before equipping.")}
                </p>
              )}

              <div className="item-cmp-items">
                <CompareItemColumn
                  game={state.game}
                  label={`${t("현재 장착", "Equipped")} · ${slotLabel(result.slot)}`}
                  slotName={result.slot}
                  item={result.currentItem}
                  modDiff={modDiff?.current}
                  playerContext={playerContext}
                />
                <ArrowRight className="item-cmp-arrow" size={18} aria-hidden="true" />
                <CompareItemColumn
                  game={state.game}
                  label={t("붙여넣은 아이템", "Pasted item")}
                  slotName={result.slot}
                  item={result.item}
                  modDiff={modDiff?.pasted}
                  playerContext={playerContext}
                />
              </div>
            </div>
          )}
        </div>

        <div className="item-cmp-foot">
          <button type="button" className="btn btn-sm" disabled={equipping} onClick={onClose}>
            {t("닫기", "Close")}
          </button>
          <button
            type="button"
            className="btn btn-sm btn-gold"
            disabled={!result || stale || loading || equipping || busy}
            onClick={() => void handleEquip()}
          >
            {equipping && <Loader2 size={14} className="spin" />}
            {t("이 슬롯에 장착", "Equip to this slot")}
            {result ? ` · ${slotLabel(result.slot)}` : ""}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
};
