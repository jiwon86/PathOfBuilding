import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Search, X } from "lucide-react";
import { formatApiError } from "../api";
import { useDbTree } from "../db/data";
import { buildRows } from "../db/rows";
import type { DbCategory } from "../db/types";
import { equipmentSlotLabel } from "../equipmentSlots";
import { useI18n } from "../i18n";
import type { BuildState, GameId, TreeLayout, TreeLayoutNode } from "../types";
import { GuideIcon, mainGroupGem, useGuideAssets, useGuideIndex, useGuideLanguage } from "./GuideEntity";
import { matchEntityPickerQuery } from "./guideAutocomplete";
import type { GuideStageSnapshot } from "./types";

interface GuideEntityPickerProps {
  open: boolean;
  game: GameId;
  stageId?: string | null;
  snapshot?: GuideStageSnapshot | null;
  state?: BuildState | null;
  treeLayout?: TreeLayout | null;
  initialQuery?: string;
  onSelect: (token: string) => void;
  onClose: () => void;
}

const tabs = [
  ["items", "장비", "Items"],
  ["gems", "젬", "Gems"],
  ["socketables", "룬·주얼", "Runes & jewels"],
  ["passives", "패시브", "Passives"],
  ["build", "내 슬롯·스킬", "My gear & skills"],
] as const;
const kinds = { items: "item", gems: "gem", socketables: "socketable" };
const pageSize = 50;

interface Choice {
  token: string;
  name: string;
  ko?: string | null;
  sub?: string | null;
  icon?: string | null;
  node?: TreeLayoutNode;
  text: string;
}

// 같은 이름이 여러 번 등장해도 정확한 ID로 삽입한다. 공백 무시·한글 자모·초성 매칭을 지원한다.
function searchChoices(choices: Choice[], input: string): Choice[] {
  const query = input.trim();
  if (!query) return choices;
  const scored: Array<{ choice: Choice; score: number }> = [];
  for (const choice of choices) {
    const score = matchEntityPickerQuery(choice, query);
    if (score > 0) scored.push({ choice, score });
  }
  scored.sort((a, b) => b.score - a.score);
  return scored.map((item) => item.choice);
}

export function GuideEntityPicker(props: GuideEntityPickerProps) {
  return props.open ? createPortal(<PickerDialog {...props} />, document.body) : null;
}

function PickerDialog({ game, stageId, snapshot, state, treeLayout, initialQuery, onSelect, onClose }: GuideEntityPickerProps) {
  const { isKo, t } = useI18n();
  const { packs, translateGem, translateItemName, translateNode } = useGuideLanguage(game, {
    alwaysLoadPack: true,
  });
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const listId = useId();
  const [category, setCategory] = useState<DbCategory | "build">("items");
  const [query, setQuery] = useState(initialQuery ?? "");
  const [cursor, setCursor] = useState(0);
  const [limit, setLimit] = useState(pageSize);
  const isTree = category === "passives";
  const isDb = !isTree && category !== "build";
  const capturedBuild = snapshot && snapshot.game === game ? snapshot : null;
  const treeSource = capturedBuild ?? (state && state.game === game ? state : null);
  const index = useGuideIndex(game, isDb);
  const supplied = treeLayout?.game === game ? treeLayout : undefined;
  const request = useDbTree(game, treeSource?.tree.treeVersion, isTree && !supplied);
  const layout = supplied ?? request.data;
  const atlas = useGuideAssets(game, isTree ? layout?.treeVersion : undefined);

  useLayoutEffect(() => {
    const el = dialog.current!;
    el.showModal();
    input.current?.focus();
    return () => el.close();
  }, []);

  const choices = useMemo<Choice[]>(() => {
    if (category !== "build") {
      const rows = buildRows(category, index.data, layout, packs[game], translateNode);
      return rows.map(row => ({
        token: category === "passives"
          ? "[[passive:" + row.node!.id + "@" + layout!.treeVersion + "]]"
          : "[[" + kinds[category] + ":" + row.id + "]]",
        name: row.name,
        ko: row.ko,
        icon: row.icon,
        node: row.node,
        sub: row.node ? (row.subKo || row.sub || "") + " · #" + row.node.id : (isKo && row.subKo) || row.sub,
        text: row.text,
      }));
    }
    if (!stageId || !capturedBuild) return [];
    const entries: Choice[] = [];
    for (const slot of capturedBuild.slots) {
      if (!slot.item) continue;
      const item = slot.item;
      const name = item.title || item.name;
      const ko = packs[game]?.items?.[name] ?? translateItemName(game, name).text;
      const sub = equipmentSlotLabel(slot.name, isKo);
      entries.push({
        token: "[[slot:" + stageId + "/" + slot.name + "]]",
        name, ko, sub, icon: item.iconUrl,
        text: [name, ko, item.baseName, item.name, slot.name, equipmentSlotLabel(slot.name, true)].join(" ").toLowerCase(),
      });
    }
    for (const group of capturedBuild.skills.groups) {
      const gem = mainGroupGem(group);
      if (!gem) continue;
      const ko = packs[game]?.gems?.[gem.name] ?? translateGem(game, gem.name).text;
      entries.push({
        token: "[[skill:" + stageId + "/" + group.index + "]]",
        name: gem.name, ko, icon: gem.iconUrl,
        sub: "#" + group.index + (group.label ? " · " + group.label : ""),
        text: [group.label, gem.name, ko, ...group.gems.map(g => g.name)].join(" ").toLowerCase(),
      });
    }
    return entries;
  }, [game, category, index.data, layout, packs, translateNode, stageId, capturedBuild, isKo, translateGem, translateItemName]);

  const results = useMemo(() => searchChoices(choices, query), [choices, query]);
  const active = Math.min(cursor, results.length - 1);
  const resource = isTree ? request : index;
  const needsSnapshot = category === "build" && (!stageId || !capturedBuild);
  const resetResults = () => {
    setCursor(0);
    setLimit(pageSize);
    if (list.current) list.current.scrollTop = 0;
  };
  useEffect(() => {
    if (active >= 0) list.current?.children[active]?.scrollIntoView({ block: "nearest" });
  }, [active]);
  const insert = (choice: Choice) => {
    onSelect(choice.token);
    onClose();
  };
  const title = t("공략에 삽입", "Insert in guide");
  return (
    <dialog ref={dialog} aria-label={title} className="guide-picker"
      onCancel={event => { event.preventDefault(); onClose(); }}
      onClick={event => { if (event.target === dialog.current) onClose(); }}
      onKeyDown={event => { if (event.key === "Escape") event.stopPropagation(); }}>
      <div className="guide-picker-panel">
        <header>
          <strong>{title}</strong>
          <button type="button" aria-label={t("닫기", "Close")} onClick={onClose}><X size={18} /></button>
        </header>
        <div className="guide-picker-tabs" role="group" aria-label={t("삽입 종류", "Reference types")}>
          {tabs.map(([key, ko, en]) => (
            <button key={key} type="button" aria-pressed={category === key}
              onClick={() => { setCategory(key); resetResults(); input.current?.focus(); }}>
              {t(ko, en)}
            </button>
          ))}
        </div>
        <div className="guide-picker-search">
          <Search size={16} aria-hidden />
          <input ref={input} value={query} placeholder={t("한글·영문 이름 또는 효과 검색", "Search Korean or English names or effects")}
            aria-label={t("공략 참조 검색", "Search references")} role="combobox" autoComplete="off"
            aria-expanded="true" aria-controls={listId} aria-autocomplete="list"
            aria-activedescendant={active >= 0 ? listId + "-" + active : undefined}
            onChange={event => { setQuery(event.currentTarget.value); resetResults(); }}
            onKeyDown={event => {
              if (event.nativeEvent.isComposing || event.keyCode === 229 || !results.length) return;
              if (event.key === "Enter") {
                event.preventDefault();
                insert(results[active]);
              } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                event.preventDefault();
                const next = Math.max(0, Math.min(results.length - 1, active + (event.key === "ArrowDown" ? 1 : -1)));
                if (next >= limit) setLimit(limit + pageSize);
                setCursor(next);
              }
            }} />
          <span aria-live="polite">{results.length.toLocaleString()}</span>
        </div>
        <div id={listId} role="listbox" aria-label={title} className="guide-picker-results" ref={list}
          onScroll={event => {
            const el = event.currentTarget;
            if (limit < results.length && el.scrollHeight - el.scrollTop - el.clientHeight < 100) setLimit(limit + pageSize);
          }}>
          {results.slice(0, limit).map((choice, i) => {
            const primary = isKo && choice.ko || choice.name;
            const alternate = isKo ? choice.name : choice.ko;
            return (
              <button type="button" key={choice.token} id={listId + "-" + i} tabIndex={-1}
                role="option" aria-selected={i === active} aria-posinset={i + 1} aria-setsize={results.length}
                onMouseDown={event => event.preventDefault()} onClick={() => insert(choice)}>
                <GuideIcon icon={choice.icon} node={choice.node} assets={atlas.data} size={32} />
                <span>{primary}{alternate && alternate !== primary && <small> ({alternate})</small>}</span>
                {choice.sub && choice.sub !== primary && <small>{choice.sub}</small>}
              </button>
            );
          })}
        </div>
        {!results.length && (
          <div role="status" className="guide-picker-empty">
            {needsSnapshot ? t("먼저 공략 단계를 선택하고 빌드를 저장하세요.", "Select a stage and capture its build first.")
              : resource.loading ? t("목록을 불러오는 중…", "Loading choices…")
              : resource.error != null ? <>{formatApiError(resource.error, isKo)} <button type="button" onClick={resource.retry}>{t("다시 시도", "Retry")}</button></>
              : t("일치하는 항목이 없습니다.", "No matching entries.")}
          </div>
        )}
      </div>
    </dialog>
  );
}
