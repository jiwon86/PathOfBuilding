import { Plus, Settings2 } from "lucide-react";
import { useI18n } from "../i18n";
import type { BuildPresetsState, PresetScope, SelectPresetRequest } from "../types";
import { presetEntries } from "./presetEntries";
import "./preset-manager.css";

const labels: Record<PresetScope, [string, string]> = {
  loadout: ["프리셋", "Loadout"], tree: ["트리", "Tree"], skill: ["스킬 세트", "Skill set"],
  item: ["장비 세트", "Item set"], config: ["설정 세트", "Config set"],
};


const selectLabels: Record<PresetScope, [string, string]> = {
  loadout: ["빌드 통합 프리셋 선택", "Select Build Loadout"], tree: ["패시브 트리 스펙 선택", "Select Passive Tree Spec"],
  skill: ["스킬 세트 선택", "Select Skill Set"], item: ["장비 세트 선택", "Select Item Set"],
  config: ["전투 설정 세트 선택", "Select Configuration Set"],
};
const manageLabels: Record<PresetScope, [string, string]> = {
  loadout: ["프리셋 관리", "Manage loadouts"], tree: ["트리 세트 관리", "Manage tree sets"],
  skill: ["스킬 세트 관리", "Manage skill sets"], item: ["장비 세트 관리", "Manage item sets"],
  config: ["전투 설정 세트 관리", "Manage config sets"],
};

interface Props {
  scope: PresetScope;
  presets?: BuildPresetsState;
  busy: boolean;
  placement?: "topbar" | "strip";
  onSelect?: (body: SelectPresetRequest) => void;
  onManage?: (scope: PresetScope) => void;
}

export function PresetControls({ scope, presets, busy, placement, onSelect, onManage }: Props) {
  const { t } = useI18n();
  if (!presets) return null;
  const entries = presetEntries(presets, scope);
  const active = entries.find((entry) => entry.active);
  const hasSelect = Boolean(onSelect && (entries.length > 1 || (entries.length === 1 && !active)));
  if (!hasSelect && !onManage) return null;
  const name = t(...labels[scope]);
  const manageLabel = t(...manageLabels[scope]);
  return (
    <div className={`preset-controls${placement === "topbar" ? " topbar-preset-desktop" : ""}`}>
      {hasSelect && (
        <label className={`preset-select-chip${placement === "topbar" ? " is-topbar" : scope === "tree" ? " is-tree" : ""}`}>
          <span className="preset-select-label">{name}</span>
          <select className="select-field preset-select-control" value={active?.key ?? ""} disabled={busy}
            aria-label={t(...selectLabels[scope])}
            onChange={(e) => {
              const entry = entries.find((row) => row.key === e.target.value);
              if (entry && !entry.active) onSelect?.(entry.select);
            }}>
            {!active && <option value="">{t("개별 조합", "Custom mix")}</option>}
            {entries.map((row) => <option key={row.key} value={row.key}>{row.name}{row.nodeCount != null ? ` (${row.nodeCount}pt)` : ""}</option>)}
          </select>
        </label>
      )}
      {onManage && (
        <button type="button" className="preset-manage-button" disabled={busy}
          aria-label={manageLabel} title={manageLabel} aria-haspopup="dialog" onClick={() => onManage(scope)}>
          {hasSelect ? <Settings2 size={14} /> : <><Plus size={14} /><span>{name}</span></>}
        </button>
      )}
    </div>
  );
}
