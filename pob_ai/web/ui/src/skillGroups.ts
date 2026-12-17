import type { GameCatalogue, GameId, GemEntry, SkillGemPatch, SkillGroup } from "./types";

export function canAddActiveGem(gem: GameCatalogue["gems"][number], game: GameId, characterLevel: number) {
  if (gem.support || gem.fromItem || gem.fromTree) return false;
  return game === "poe1" || (
    (gem.tier ?? 0) > 0 && gem.minEngraveLevel != null && characterLevel >= gem.minEngraveLevel
  );
}

export function skillGroupReplacement(nextGroups: SkillGroup[], mainSocketGroup: number) {
  const groups = nextGroups
    .filter((g) => !g.source)
    .map((g) => ({
      label: g.label,
      ...(g.slot ? { slot: g.slot } : {}),
      enabled: g.enabled,
      includeInFullDPS: g.includeInFullDPS,
      mainActiveSkill: g.mainActiveSkill,
      // PoE 2 사용자 지정 무기 세트를 스킬 일괄 저장 시에도 유지 (잠긴 세트 III는 유효 목록만 전달)
      ...(g.weaponSets && !g.weaponSets.locked && g.weaponSets.effective.length > 0
        ? { weaponSets: g.weaponSets.effective }
        : {}),
      gems: g.gems.map((m) => ({
        name: m.name, support: m.support, level: m.level, quality: m.quality,
        enabled: m.enabled, count: m.count ?? 1,
        ...(m.skillPart ? { skillPart: m.skillPart } : {}),
      })),
    }));
  return groups.length ? { groups, mainSocketGroup } : { groups };
}

/**
 * 엔진이 거절할 것이 확실한 스킬 요청의 원인.
 * - unresolved_gem: PoB가 해석하지 못한 젬(가져온 빌드의 미지원·오타 젬). 엔진 requireResolved가 그룹 전체를 unknown_gem으로 거절한다.
 * - empty_group: 젬이 없는 사용자 그룹. 일괄 저장 시 엔진이 "group N has no gems"(invalid_argument)로 거절한다.
 */
export type SkillRequestProblem =
  | { kind: "unresolved_gem"; group: number; gemName: string; error: string }
  | { kind: "empty_group"; group: number; label: string };

function firstUnresolvedGem(group: SkillGroup, gems: SkillGroup["gems"]): SkillRequestProblem | null {
  for (const gem of gems) {
    // PoB가 젬을 찾지 못하거나 쓸 수 없을 때 errMsg를 남긴 경우
    if (typeof gem.error === "string" && gem.error.length > 0) {
      return { kind: "unresolved_gem", group: group.index, gemName: gem.name, error: gem.error };
    }
    // PoB2 SkillsTab.lua가 errMsg 없이 빈 이름으로 남긴 미해석 젬
    if (!gem.name || !gem.name.trim()) {
      return {
        kind: "unresolved_gem",
        group: group.index,
        gemName: gem.name ?? "",
        error: "Empty gem name",
      };
    }
    // 사용자 그룹(!group.source)에 skillId 전용 스킬 등 gemData 없는 항목(isGem === false)이 들어 있는 경우
    if (!group.source && gem.isGem === false) {
      return {
        kind: "unresolved_gem",
        group: group.index,
        gemName: gem.name,
        error: `Unresolved non-gem skill '${gem.name}'`,
      };
    }
  }
  return null;
}

/** 스킬 일괄 저장(PUT)이 보낼 사용자 그룹 가운데 엔진이 거절할 첫 그룹을 찾는다. 부여 그룹은 보내지 않으므로 보지 않는다. */
export function findSkillReplacementProblem(groups: SkillGroup[]): SkillRequestProblem | null {
  for (const group of groups) {
    if (group.source) continue;
    if (group.gems.length === 0) return { kind: "empty_group", group: group.index, label: group.label ?? "" };
    const unresolved = firstUnresolvedGem(group, group.gems);
    if (unresolved) return unresolved;
  }
  return null;
}

/**
 * 젬 하나를 바꾸는 패치(PATCH) 뒤에도 대상 그룹에 미해석 젬이 남는지 본다. 엔진은 패치 후 그룹 전체를 다시 검사하므로
 * 미해석 젬 자체를 제거(name: null)하거나 다른 젬으로 교체하는 패치만 통과한다. 새 그룹 추가는 기존 그룹과 무관하다.
 */
export function findGemPatchProblem(groups: SkillGroup[], patch: SkillGemPatch): SkillRequestProblem | null {
  const group = groups.find((g) => g.index === patch.group);
  if (!group) return null;
  const remaining = group.gems.filter((gem, i) => {
    if (i + 1 !== patch.index) return true;
    if (patch.name === null) return false;
    return patch.name === undefined || patch.name === gem.name;
  });
  return firstUnresolvedGem(group, remaining);
}

export function newSkillGroupPatch(groups: SkillGroup[], name: string, level?: number, quality = 0): SkillGemPatch {
  // 부여 그룹도 엔진의 그룹 번호에 포함된다. 스킬 탭은 레벨 선택을 엔진의 자동 각인에 맡긴다.
  return {
    group: groups.length + 1, index: 1, name, support: false,
    ...(level === undefined ? {} : { level }), quality, enabled: true,
  };
}

/**
 * 젬의 자연 최대 레벨(maxLevel)에 맞춰 레벨 입력 상한과 빠른 프리셋 버튼 목록을 계산한다.
 * PoE 1 Enlighten/Empower(3), Awakened(4~5), Brand Recall(6), Portal(1) 등에서
 * 존재하지 않는 레벨(18/20/21)을 보내 PATCH /skills/gem 400이 발생하는 것을 막는다.
 */
export function resolveGemLevelControls(
  gem: Pick<GemEntry, "level" | "tooltip">,
  catalogueMaxLevel?: number | null,
): { maxLevel: number; presets: number[] } {
  const rawMax = gem.tooltip?.maxLevel ?? catalogueMaxLevel;
  const naturalMax =
    typeof rawMax === "number" && Number.isFinite(rawMax) && rawMax >= 1
      ? Math.floor(rawMax)
      : null;
  const currentLevel =
    typeof gem.level === "number" && Number.isFinite(gem.level) && gem.level >= 1
      ? Math.floor(gem.level)
      : 1;

  if (naturalMax === null) {
    return { maxLevel: Math.max(30, currentLevel), presets: [1, 18, 20, 21] };
  }
  if (naturalMax === 1) {
    return { maxLevel: Math.max(1, currentLevel), presets: [1] };
  }
  if (naturalMax < 20) {
    // 최대 레벨이 20 미만인 젬은 타락(+1)까지만 안전하게 허용한다(예: Enlighten 3→4, Awakened 5→6).
    const safeMax = naturalMax + 1;
    const presets = Array.from(new Set([1, naturalMax, safeMax])).sort((a, b) => a - b);
    return { maxLevel: Math.max(safeMax, currentLevel), presets };
  }
  const safeMax = Math.max(30, naturalMax + 1, currentLevel);
  const presets = [1, 18, 20, 21].filter((lv) => lv <= safeMax);
  return { maxLevel: safeMax, presets };
}
