import { useEffect, useRef, useState } from "react";
import { Copy, Layers, Pencil, Plus, Trash2, X } from "lucide-react";
import { useI18n } from "../i18n";
import type { BuildPresetsState, ManagePresetRequest, PresetScope, SelectPresetRequest } from "../types";
import { presetEntries, presetScopes, scopeLabels, type PresetEntry } from "./presetEntries";

interface Props {
  presets: BuildPresetsState;
  scope: PresetScope;
  busy: boolean;
  error: string | null;
  notice?: string;
  onScope: (scope: PresetScope) => void;
  onManage: (body: ManagePresetRequest) => Promise<boolean>;
  onSelect: (body: SelectPresetRequest) => Promise<boolean>;
  onClose: () => void;
}

type Editor = { key: string; originalName: string; action: "rename" | "duplicate" | "delete"; name: string };
const stages = [["액트 1", "Act 1"], ["액트 2", "Act 2"], ["액트 3", "Act 3"], ["맵핑", "Mapping"], ["엔드게임", "Endgame"]] as const;

export default function PresetManagerModal(props: Props) {
  const { t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    const dialog = dialogRef.current!;
    const trigger = document.activeElement;
    dialog.showModal();
    headingRef.current?.focus({ preventScroll: true });
    return () => {
      dialog.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true });
    };
  }, []);

  return (
    <dialog className="preset-dialog" ref={dialogRef} aria-labelledby="preset-manager-heading"
      onCancel={(event) => { event.preventDefault(); if (!props.busy) props.onClose(); }}
      onClick={(event) => {
        if (event.target !== event.currentTarget || props.busy) return;
        const r = event.currentTarget.getBoundingClientRect();
        if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) props.onClose();
      }}>
      <header className="preset-dialog-head">
        <Layers size={23} aria-hidden="true" />
        <div>
          <h2 id="preset-manager-heading" ref={headingRef} tabIndex={-1}>{t("프리셋 관리", "Manage presets")}</h2>
          <p>{t("액트나 성장 단계에 맞춰 트리, 스킬, 장비와 전투 설정을 저장하세요.",
            "Save your tree, skills, equipment and configuration for each stage of your build.")}</p>
        </div>
        <button type="button" className="btn btn-sm" disabled={props.busy} onClick={props.onClose}
          aria-label={t("닫기", "Close")}><X size={17} /></button>
      </header>
      <div className="preset-scope-tabs" role="tablist" aria-label={t("관리 범위", "Preset scope")}>
        {presetScopes.map((scope, index) => (
          <button key={scope} type="button" role="tab" id={`preset-tab-${scope}`}
            aria-selected={scope === props.scope} aria-controls="preset-scope-panel" disabled={props.busy}
            tabIndex={scope === props.scope ? 0 : -1}
            onClick={() => props.onScope(scope)}
            onKeyDown={(event) => {
              const count = presetScopes.length;
              const next = event.key === "ArrowRight" ? (index + 1) % count
                : event.key === "ArrowLeft" ? (index + count - 1) % count
                : event.key === "Home" ? 0 : event.key === "End" ? count - 1 : -1;
              if (next < 0) return;
              event.preventDefault();
              props.onScope(presetScopes[next]);
              document.getElementById(`preset-tab-${presetScopes[next]}`)?.focus();
            }}>
            {t(...scopeLabels[scope])}
          </button>
        ))}
      </div>
      <div id="preset-scope-panel" role="tabpanel" aria-labelledby={`preset-tab-${props.scope}`}>
        <PresetScopePanel key={props.scope} {...props} />
      </div>
    </dialog>
  );
}

function PresetScopePanel({ presets, scope, busy, error, notice, onManage, onSelect }: Props) {
  const { t } = useI18n();
  const [name, setName] = useState("");
  const [activate, setActivate] = useState(true);
  const [keepClass, setKeepClass] = useState(true);
  const [editor, setEditor] = useState<Editor | null>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLHeadingElement>(null);
  const rows = presetEntries(presets, scope);
  const loadout = scope === "loadout";
  const tree = loadout || scope === "tree";
  const suggestionNames = stages.map(([ko, en]) => t(ko, en));
  const active = rows.find((row) => row.active);

  function nameError(input: string, except?: string): string | null {
    const clean = input.trim();
    if (!clean) return t("이름을 입력하세요.", "Enter a name.");
    if (Array.from(clean).length > 60) return t("이름은 60자 이내로 입력하세요.", "Use 60 characters or fewer.");
    if (/\p{Cc}/u.test(input)) return t("이름에 제어 문자를 사용할 수 없습니다.", "Remove control characters from the name.");
    if (rows.some((row) => row.key !== except && row.name === clean)) return t("이미 있는 이름입니다.", "That name is already in use.");
    return null;
  }
  function copyName(row: PresetEntry) {
    for (let i = 1; ; i++) {
      const suffix = ` ${t("복사본", "copy")}${i === 1 ? "" : ` ${i}`}`;
      const value = Array.from(row.name).slice(0, 60 - Array.from(suffix).length).join("") + suffix;
      if (!rows.some((item) => item.name === value)) return value;
    }
  }
  const newNameError = nameError(name);
  async function add(action: "create" | "duplicate") {
    if (busy || newNameError) return;
    // 대상을 생략하면 사용자가 따로 선택한 네 종류의 활성 세트 조합도 그대로 복제된다.
    const ok = await onManage({ scope, action, name: name.trim(), activate,
      ...(action === "create" && tree ? { keepClass } : {}) });
    if (ok) { setName(""); setEditor(null); }
  }
  async function applyRow(row: PresetEntry) {
    if (!editor || busy) return;
    const action = editor.action;
    if (action === "delete" ? rows.length < 2 : nameError(editor.name, action === "rename" ? row.key : undefined)) return;
    const ok = await onManage({ scope, action, ...row.target,
      ...(action === "delete" ? {} : { name: editor.name.trim() }), ...(action === "duplicate" ? { activate } : {}) });
    if (ok) { setEditor(null); listRef.current?.focus({ preventScroll: true }); }
  }
  return (
    <>
      <form className="preset-add-form" onSubmit={(event) => { event.preventDefault(); void add("duplicate"); }}>
        <label className="preset-field-label" htmlFor="preset-new-name">
          {loadout ? t("새 단계 이름", "New stage name") : t("새 세트 이름", "New set name")}
        </label>
        <input ref={nameRef} id="preset-new-name" className="input-field" value={name} disabled={busy}
          placeholder={loadout ? suggestionNames[0] : t("세트 이름", "Set name")}
          autoComplete="off" onChange={(event) => setName(event.target.value)}
          aria-invalid={Boolean(name && newNameError)} aria-describedby={name && newNameError ? "preset-name-error" : undefined} />
        {name && newNameError && <small className="preset-field-error" id="preset-name-error">{newNameError}</small>}
        {loadout && <div className="preset-name-chips" aria-label={t("추천 이름", "Suggested names")}>
          {suggestionNames.map((value) => <button type="button" key={value} disabled={busy || rows.some((r) => r.name === value)}
            onClick={() => { setName(value); nameRef.current?.focus(); }}>{value}</button>)}
        </div>}
        <p className="preset-description">
          {loadout
            ? t("현재 상태를 복제하면 선택 중인 트리·스킬·장비·전투 설정을 한 단계로 저장합니다.",
                "Copy the current selections to save the active tree, skills, equipment and configuration together.")
            : t("선택 중인 세트를 복제하거나 빈 세트로 시작할 수 있습니다.", "Copy the active set or start with an empty one.")}
        </p>
        <div className="preset-options">
          <label><input type="checkbox" checked={activate} disabled={busy} onChange={(e) => setActivate(e.target.checked)} />
            {t("추가한 뒤 바로 전환", "Switch after adding")}</label>
          {tree && <label><input type="checkbox" checked={keepClass} disabled={busy} onChange={(e) => setKeepClass(e.target.checked)} />
            {t("빈 트리에 현재 직업·전직 유지", "Keep class and ascendancy on an empty tree")}</label>}
        </div>
        <div className="preset-actions">
          <button type="submit" className="btn btn-gold" disabled={busy || Boolean(newNameError)}>
            <Copy size={14} />{t("현재 상태 복제로 추가", "Add a copy of current state")}</button>
          <button type="button" className="btn" disabled={busy || Boolean(newNameError)} onClick={() => void add("create")}>
            <Plus size={14} />{loadout ? t("빈 프리셋 추가", "Add empty loadout") : t("빈 세트 추가", "Add empty set")}</button>
        </div>
      </form>
      {error && <div className="error-banner preset-feedback" role="alert">{error}</div>}
      <div className="preset-feedback" role="status" aria-live="polite">{busy ? t("적용 중…", "Applying…") : notice}</div>
      <section className="preset-list-section">
        <h3 ref={listRef} tabIndex={-1}>{loadout ? t("저장한 프리셋", "Saved loadouts") : t("저장한 세트", "Saved sets")} <span>{rows.length}</span></h3>
        {loadout && !active && <p className="preset-description">{t("현재는 개별 세트를 조합해 사용 중입니다.", "The current selection is a custom mix of sets.")}</p>}
        <ul className="preset-list">{rows.map((row) => {
          // 충돌로 트리 번호가 재배치되더라도 이전 편집이 다른 항목에 적용되지 않게 한다.
          const edit = editor?.key === row.key && editor.originalName === row.name ? editor : null;
          const deleting = edit?.action === "delete";
          const rowError = edit && !deleting ? nameError(edit.name, edit.action === "rename" ? row.key : undefined) : null;
          return (
            <li key={row.key}>
              <div className="preset-row">
                <div className="preset-row-heading">
                  <strong>{row.name}</strong>
                  {row.active && <span className="preset-active">{t("활성", "Active")}</span>}
                  {row.nodeCount != null && <small>{t(`노드 ${row.nodeCount}개`, `${row.nodeCount} nodes`)}</small>}
                  {row.groupCount != null && <small>{t(`스킬 그룹 ${row.groupCount}개`, `${row.groupCount} skill groups`)}</small>}
                </div>
                <div className="preset-row-actions">
                  {!row.active && <button type="button" className="btn btn-sm" disabled={busy} onClick={() => { setEditor(null); void onSelect(row.select); }}>
                    {t("전환", "Switch")}</button>}
                  <button type="button" className="btn btn-sm" disabled={busy} aria-label={t(`${row.name} 이름 변경`, `Rename ${row.name}`)}
                    title={t("이름 변경", "Rename")} onClick={() => setEditor({ key: row.key, originalName: row.name, action: "rename", name: row.name })}><Pencil size={14} /></button>
                  <button type="button" className="btn btn-sm" disabled={busy} aria-label={t(`${row.name} 복제`, `Duplicate ${row.name}`)}
                    title={t("복제", "Duplicate")} onClick={() => setEditor({ key: row.key, originalName: row.name, action: "duplicate", name: copyName(row) })}><Copy size={14} /></button>
                  <button type="button" className="btn btn-sm preset-delete" disabled={busy || rows.length < 2}
                    aria-label={t(`${row.name} 삭제`, `Delete ${row.name}`)}
                    title={rows.length < 2 ? t("마지막 항목은 유지해야 합니다.", "Keep at least one entry.") : t("삭제", "Delete")}
                    onClick={() => setEditor({ key: row.key, originalName: row.name, action: "delete", name: "" })}><Trash2 size={14} /></button>
                </div>
              </div>
              {edit && <form className="preset-row-editor" onSubmit={(e) => { e.preventDefault(); void applyRow(row); }}>
                {deleting
                  ? <p>{loadout
                    ? t(`‘${row.name}’ 프리셋을 삭제할까요? 이 트리와 같은 이름의 연결 세트도 삭제될 수 있습니다.`, `Delete “${row.name}”? This removes its tree and can also remove linked sets with the same name.`)
                    : t(`‘${row.name}’ 세트를 삭제할까요?`, `Delete set “${row.name}”?`)}</p>
                  : <label className="preset-field-label">{edit.action === "rename" ? t("새 이름", "New name") : t("복사본 이름", "Copy name")}
                    <input key={edit.action} autoFocus className="input-field" value={edit.name} disabled={busy}
                      onChange={(e) => setEditor({ ...edit, name: e.target.value })} aria-invalid={Boolean(rowError)} />
                    {rowError && <small className="preset-field-error">{rowError}</small>}
                  </label>}
                <div className="preset-actions">
                  <button type="submit" className={`btn btn-sm ${deleting ? "preset-delete" : "btn-gold"}`}
                    disabled={busy || Boolean(rowError) || (edit.action === "rename" && edit.name.trim() === row.name)}>
                    {deleting ? t("삭제 확인", "Confirm deletion") : edit.action === "rename" ? t("이름 저장", "Save name") : t("복사본 추가", "Add copy")}</button>
                  <button type="button" className="btn btn-sm" disabled={busy} onClick={() => setEditor(null)}>{t("취소", "Cancel")}</button>
                </div>
              </form>}
            </li>
          );
        })}</ul>
      </section>
    </>
  );
}
