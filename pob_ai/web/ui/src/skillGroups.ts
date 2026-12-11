import type { SkillGroup } from "./types";

export const toWritablePayload = (nextGroups: SkillGroup[]) =>
  nextGroups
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

export function withActiveGroup(groups: SkillGroup[], name: string, level?: number, quality = 0) {
  return [...toWritablePayload(groups), {
    label: "", enabled: true, includeInFullDPS: false, mainActiveSkill: 1,
    gems: [{ name, support: false, ...(level === undefined ? {} : { level }), quality, enabled: true, count: 1 }],
  }];
}
