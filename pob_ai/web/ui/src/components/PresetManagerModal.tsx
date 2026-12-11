import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, ChevronRight, Copy, Layers, Pencil, Plus, Trash2, X } from "lucide-react";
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
const STAGES = [
  ["액트 1", "Act 1"],
  ["액트 2", "Act 2"],
  ["액트 3", "Act 3"],
  ["맵핑", "Mapping"],
  ["엔드게임", "Endgame"],
] as const;

export default function PresetManagerModal(props: Props) {
  const { t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  // 상단 통합 프리셋 진입 시에는 단순 화면으로 시작하고, 개별 탭에서 열거나 토글할 때만 5개 범위 탭을 펼친다.
  const [showAdvancedScopes, setShowAdvancedScopes] = useState(props.scope !== "loadout");

  useEffect(() => {
    if (props.scope !== "loadout") setShowAdvancedScopes(true);
  }, [props.scope]);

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
    <dialog
      className="preset-dialog"
      ref={dialogRef}
      aria-labelledby="preset-manager-heading"
      onCancel={(event) => {
        event.preventDefault();
        if (!props.busy) props.onClose();
      }}
      onClick={(event) => {
        if (event.target !== event.currentTarget || props.busy) return;
        const r = event.currentTarget.getBoundingClientRect();
        if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) {
          props.onClose();
        }
      }}
    >
      <header className="preset-dialog-head">
        <Layers size={19} aria-hidden="true" />
        <h2 id="preset-manager-heading" ref={headingRef} tabIndex={-1}>
          {props.scope === "loadout"
            ? t("프리셋 관리", "Presets")
            : `${t("프리셋 관리", "Presets")} · ${t(...scopeLabels[props.scope])}`}
        </h2>
        <button
          type="button"
          className="btn btn-sm preset-close-btn"
          disabled={props.busy}
          onClick={props.onClose}
          aria-label={t("닫기", "Close")}
        >
          <X size={16} />
        </button>
      </header>

      {showAdvancedScopes && (
        <div className="preset-scope-tabs" role="tablist" aria-label={t("관리 범위", "Preset scope")}>
          {presetScopes.map((scope, index) => (
            <button
              key={scope}
              type="button"
              role="tab"
              id={`preset-tab-${scope}`}
              aria-selected={scope === props.scope}
              aria-controls="preset-scope-panel"
              disabled={props.busy}
              tabIndex={scope === props.scope ? 0 : -1}
              onClick={() => props.onScope(scope)}
              onKeyDown={(event) => {
                const count = presetScopes.length;
                const next =
                  event.key === "ArrowRight"
                    ? (index + 1) % count
                    : event.key === "ArrowLeft"
                      ? (index + count - 1) % count
                      : event.key === "Home"
                        ? 0
                        : event.key === "End"
                          ? count - 1
                          : -1;
                if (next < 0) return;
                event.preventDefault();
                props.onScope(presetScopes[next]);
                document.getElementById(`preset-tab-${presetScopes[next]}`)?.focus();
              }}
            >
              {t(...scopeLabels[scope])}
            </button>
          ))}
        </div>
      )}

      <div id="preset-scope-panel" role="tabpanel" aria-labelledby={showAdvancedScopes ? `preset-tab-${props.scope}` : "preset-manager-heading"}>
        <PresetScopePanel key={props.scope} {...props} />
      </div>

      <footer className="preset-dialog-foot">
        <button
          type="button"
          className="preset-advanced-toggle"
          disabled={props.busy}
          aria-expanded={showAdvancedScopes}
          onClick={() => {
            if (showAdvancedScopes && props.scope !== "loadout") {
              props.onScope("loadout");
            }
            setShowAdvancedScopes((prev) => !prev);
          }}
        >
          {showAdvancedScopes ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          <span>
            {showAdvancedScopes
              ? t("개별 탭 세트 접기", "Hide per-tab sets")
              : t("트리·스킬·장비·설정 세트 따로 관리", "Manage tree / skill / item / config sets separately")}
          </span>
        </button>
      </footer>
    </dialog>
  );
}

function PresetScopePanel({ presets, scope, busy, error, notice, onManage, onSelect }: Props) {
  const { t } = useI18n();
  const [name, setName] = useState("");
  // 기본은 현재 상태 복제(액트 진행 이어가기), 필요 시 1클릭으로 빈 상태 생성으로 전환
  const [addMode, setAddMode] = useState<"duplicate" | "create">("duplicate");
  const [editor, setEditor] = useState<Editor | null>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  const rows = presetEntries(presets, scope);
  const loadout = scope === "loadout";
  const tree = loadout || scope === "tree";
  const suggestionNames = STAGES.map(([ko, en]) => t(ko, en));
  const nextSuggestion = suggestionNames.find((s) => !rows.some((r) => r.name === s)) ?? suggestionNames[0];
  const active = rows.find((row) => row.active);

  function nameError(input: string, except?: string): string | null {
    const clean = input.trim();
    if (!clean) return t("이름을 입력하세요.", "Enter a name.");
    if (Array.from(clean).length > 60) return t("이름은 60자 이내로 입력하세요.", "Use 60 characters or fewer.");
    if (/\p{Cc}/u.test(input)) return t("이름에 제어 문자를 사용할 수 없습니다.", "Remove control characters from the name.");
    if (rows.some((row) => row.key !== except && row.name === clean)) {
      return t("이미 있는 이름입니다.", "That name is already in use.");
    }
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

  async function submitNew(targetName: string, action: "duplicate" | "create" = addMode) {
    if (busy || nameError(targetName)) return;
    const ok = await onManage({
      scope,
      action,
      name: targetName.trim(),
      activate: true,
      ...(action === "create" && tree ? { keepClass: true } : {}),
    });
    if (ok) {
      setName("");
      setEditor(null);
    }
  }

  async function applyRow(row: PresetEntry) {
    if (!editor || busy) return;
    const action = editor.action;
    if (action === "delete" ? rows.length < 2 : nameError(editor.name, action === "rename" ? row.key : undefined)) {
      return;
    }
    const ok = await onManage({
      scope,
      action,
      ...row.target,
      ...(action === "delete" ? {} : { name: editor.name.trim() }),
      ...(action === "duplicate" ? { activate: true } : {}),
    });
    if (ok) setEditor(null);
  }

  return (
    <>
      {/* 1줄 빠른 추가 바: 이름 입력 + 엔터/추가 버튼 */}
      <form
        className="preset-quick-add"
        onSubmit={(event) => {
          event.preventDefault();
          void submitNew(name);
        }}
      >
        <div className="preset-input-row">
          <input
            ref={nameRef}
            id="preset-new-name"
            className="input-field"
            value={name}
            disabled={busy}
            placeholder={
              loadout
                ? t(`새 프리셋 이름 (예: ${nextSuggestion})`, `New preset name (e.g. ${nextSuggestion})`)
                : t("새 세트 이름", "New set name")
            }
            aria-label={loadout ? t("새 프리셋 이름", "New preset name") : t("새 세트 이름", "New set name")}
            autoComplete="off"
            onChange={(event) => setName(event.target.value)}
            aria-invalid={Boolean(name && newNameError)}
          />
          <button type="submit" className="btn btn-gold preset-add-submit" disabled={busy || Boolean(newNameError)}>
            <Plus size={14} />
            <span>{t("추가", "Add")}</span>
          </button>
        </div>

        {name && newNameError && <small className="preset-field-error">{newNameError}</small>}

        <div className="preset-quick-meta">
          <div className="preset-mode-switch" role="group" aria-label={t("추가 방식", "Creation mode")}>
            <button
              type="button"
              className={addMode === "duplicate" ? "is-selected" : ""}
              disabled={busy}
              onClick={() => setAddMode("duplicate")}
              title={t("현재 트리·스킬·장비·설정을 복사해 이어서 편집합니다", "Copy current build state")}
            >
              {t("현재 복제", "Copy current")}
            </button>
            <button
              type="button"
              className={addMode === "create" ? "is-selected" : ""}
              disabled={busy}
              onClick={() => setAddMode("create")}
              title={t("직업·전직만 유지하고 빈 상태로 새로 시작합니다", "Start empty (keeps class)")}
            >
              {t("빈 상태", "Empty")}
            </button>
          </div>

          {loadout && (
            <div className="preset-name-chips" aria-label={t("원클릭 단계 추가", "Quick stage presets")}>
              {suggestionNames.map((value) => {
                const exists = rows.some((r) => r.name === value);
                return (
                  <button
                    type="button"
                    key={value}
                    disabled={busy || exists}
                    title={exists ? t("이미 추가됨", "Already added") : t(`클릭하면 '${value}' 프리셋을 바로 추가합니다`, `Click to add "${value}" immediately`)}
                    onClick={() => void submitNew(value)}
                  >
                    + {value}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </form>

      {error && (
        <div className="error-banner preset-feedback" role="alert">
          {error}
        </div>
      )}
      {(busy || notice) && (
        <div className="preset-feedback" role="status" aria-live="polite">
          {busy ? t("적용 중…", "Applying…") : notice}
        </div>
      )}

      {/* 저장된 프리셋 목록 — 항목 클릭으로 즉시 전환 */}
      <section className="preset-list-section">
        <div className="preset-list-head">
          <h3>
            {loadout ? t("프리셋 목록", "Presets") : t("세트 목록", "Sets")} <span>{rows.length}</span>
          </h3>
          {loadout && !active && (
            <span className="preset-custom-hint">{t("개별 조합 중", "Custom mix")}</span>
          )}
        </div>
        <ul className="preset-list">
          {rows.map((row) => {
            const edit = editor?.key === row.key && editor.originalName === row.name ? editor : null;
            const deleting = edit?.action === "delete";
            const rowError =
              edit && !deleting ? nameError(edit.name, edit.action === "rename" ? row.key : undefined) : null;
            return (
              <li key={row.key} className={row.active ? "is-active" : ""}>
                <div className="preset-row">
                  <button
                    type="button"
                    className="preset-row-select"
                    disabled={busy || row.active}
                    onClick={() => {
                      setEditor(null);
                      void onSelect(row.select);
                    }}
                  >
                    <span className="preset-row-check" aria-hidden="true">
                      {row.active && <Check size={13} />}
                    </span>
                    <strong className="preset-row-name">{row.name}</strong>
                    {row.nodeCount != null && <small>{row.nodeCount}pt</small>}
                    {row.groupCount != null && <small>{t(`${row.groupCount}그룹`, `${row.groupCount} grp`)}</small>}
                  </button>
                  <div className="preset-row-actions">
                    <button
                      type="button"
                      className="btn btn-sm preset-icon-btn"
                      disabled={busy}
                      aria-label={t(`${row.name} 이름 변경`, `Rename ${row.name}`)}
                      title={t("이름 변경", "Rename")}
                      onClick={() =>
                        setEditor(
                          edit?.action === "rename"
                            ? null
                            : { key: row.key, originalName: row.name, action: "rename", name: row.name },
                        )
                      }
                    >
                      <Pencil size={13} />
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm preset-icon-btn"
                      disabled={busy}
                      aria-label={t(`${row.name} 복제`, `Duplicate ${row.name}`)}
                      title={t("복제", "Duplicate")}
                      onClick={() =>
                        setEditor(
                          edit?.action === "duplicate"
                            ? null
                            : { key: row.key, originalName: row.name, action: "duplicate", name: copyName(row) },
                        )
                      }
                    >
                      <Copy size={13} />
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm preset-icon-btn preset-delete"
                      disabled={busy || rows.length < 2}
                      aria-label={t(`${row.name} 삭제`, `Delete ${row.name}`)}
                      title={
                        rows.length < 2 ? t("마지막 항목은 유지해야 합니다.", "Keep at least one entry.") : t("삭제", "Delete")
                      }
                      onClick={() =>
                        setEditor(
                          edit?.action === "delete"
                            ? null
                            : { key: row.key, originalName: row.name, action: "delete", name: "" },
                        )
                      }
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                </div>
                {edit && (
                  <form
                    className="preset-row-editor"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void applyRow(row);
                    }}
                  >
                    {deleting ? (
                      <div className="preset-inline-confirm">
                        <span>{t(`‘${row.name}’ 삭제할까요?`, `Delete “${row.name}”?`)}</span>
                        <div className="preset-actions">
                          <button type="submit" className="btn btn-sm preset-delete" disabled={busy}>
                            {t("삭제", "Delete")}
                          </button>
                          <button type="button" className="btn btn-sm" disabled={busy} onClick={() => setEditor(null)}>
                            {t("취소", "Cancel")}
                          </button>
                        </div>
                      </div>
                    ) : (
                      <>
                        <div className="preset-input-row">
                          <input
                            key={edit.action}
                            autoFocus
                            className="input-field"
                            value={edit.name}
                            disabled={busy}
                            aria-label={edit.action === "rename" ? t("새 이름", "New name") : t("복사본 이름", "Copy name")}
                            onChange={(e) => setEditor({ ...edit, name: e.target.value })}
                            aria-invalid={Boolean(rowError)}
                          />
                          <button
                            type="submit"
                            className="btn btn-sm btn-gold"
                            disabled={
                              busy || Boolean(rowError) || (edit.action === "rename" && edit.name.trim() === row.name)
                            }
                          >
                            {edit.action === "rename" ? t("저장", "Save") : t("복제", "Copy")}
                          </button>
                          <button type="button" className="btn btn-sm" disabled={busy} onClick={() => setEditor(null)}>
                            {t("취소", "Cancel")}
                          </button>
                        </div>
                        {rowError && <small className="preset-field-error">{rowError}</small>}
                      </>
                    )}
                  </form>
                )}
              </li>
            );
          })}
        </ul>
      </section>
    </>
  );
}
