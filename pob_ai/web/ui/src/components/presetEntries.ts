import type { BuildPresetsState, ManagePresetRequest, PresetScope, SelectPresetRequest } from "../types";

export const presetScopes = ["loadout", "tree", "skill", "item", "config"] as const;
export const scopeLabels: Record<PresetScope, [string, string]> = {
  loadout: ["통합 프리셋 (액트·단계)", "Loadouts (stages)"],
  tree: ["패시브 트리", "Passive tree"],
  skill: ["스킬", "Skills"],
  item: ["장비", "Items"],
  config: ["전투 설정", "Configuration"],
};

export interface PresetEntry {
  key: string;
  name: string;
  active: boolean;
  nodeCount?: number;
  groupCount?: number;
  target: Pick<ManagePresetRequest, "targetId" | "targetLoadout">;
  select: SelectPresetRequest;
}

const scopeFields = {
  tree: ["treeSpecs", "treeSpecId"],
  skill: ["skillSets", "skillSetId"],
  item: ["itemSets", "itemSetId"],
  config: ["configSets", "configSetId"],
} as const;

/** 표시명이 같은 색상 코드 프리셋도 원래 이름으로 구분한다. 개별 세트는 네이티브 ID를 사용한다. */
export function presetEntries(presets: BuildPresetsState, scope: PresetScope): PresetEntry[] {
  if (scope === "loadout") {
    return presets.loadouts.map((lo) => ({
      key: lo.rawName,
      name: lo.name,
      active: presets.activeLoadoutRaw != null
        ? presets.activeLoadoutRaw === lo.rawName
        : presets.activeLoadout === lo.name,
      target: { targetLoadout: lo.rawName },
      select: { loadout: lo.rawName },
    }));
  }
  const [list, field] = scopeFields[scope];
  return presets[list].map((set) => ({
    ...set,
    key: String(set.id),
    name: set.title,
    target: { targetId: set.id },
    select: { [field]: set.id },
  }));
}
