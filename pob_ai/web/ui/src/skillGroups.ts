import type { GameCatalogue, GameId, SkillGemPatch, SkillGroup } from "./types";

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

export function newSkillGroupPatch(groups: SkillGroup[], name: string, level?: number, quality = 0): SkillGemPatch {
  // 부여 그룹도 엔진의 그룹 번호에 포함된다. 스킬 탭은 레벨 선택을 엔진의 자동 각인에 맡긴다.
  return {
    group: groups.length + 1, index: 1, name, support: false,
    ...(level === undefined ? {} : { level }), quality, enabled: true,
  };
}
