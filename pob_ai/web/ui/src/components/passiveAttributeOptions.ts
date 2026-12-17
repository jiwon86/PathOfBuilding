import type { TreeAttributeOption } from "../types";

// PoE2 속성 노드 선택지의 표시 규칙. 데스크톱 선택 창과 모바일 버튼이 같은 색조와 이름을 쓰도록 한곳에 둔다.

export type AttributeOptionTone = "str" | "dex" | "int" | "other";

const BASE_ATTRIBUTES = new Map<string, { tone: AttributeOptionTone; ko: string }>([
  ["Strength", { tone: "str", ko: "힘" }],
  ["Dexterity", { tone: "dex", ko: "민첩" }],
  ["Intelligence", { tone: "int", ko: "지능" }],
]);

/** 힘·민첩·지능만 고유 색조를 쓰고, 피해·방어·비용 효율 같은 다른 선택지는 중립 색조로 둔다. */
export function attributeOptionTone(name: string): AttributeOptionTone {
  return BASE_ATTRIBUTES.get(name)?.tone ?? "other";
}

/**
 * 선택지 버튼에 보일 이름. 한국어에서 기본 속성은 짧은 이름에 +5를 붙이고(compact면 "힘 +5", 아니면 "힘 (+5)"),
 * 그 밖의 선택지는 공식 번역된 첫 능력치 줄(officialStat)을 쓴다. 공식 번역이 없으면 영어 이름을 그대로 보인다.
 */
export function attributeOptionLabel(
  option: Pick<TreeAttributeOption, "name">,
  isKo: boolean,
  compact: boolean,
  officialStat: string | null,
): string {
  if (!isKo) return option.name;
  const base = BASE_ATTRIBUTES.get(option.name);
  if (base) return compact ? `${base.ko} +5` : `${base.ko} (+5)`;
  return officialStat || option.name;
}

/** 잠긴 선택지들을 여는 노드 ID 목록(중복 제거, 처음 나온 순서). 안내 문구에 이름을 보일 때 쓴다. */
export function attributeUnlockNodeIds(
  options: readonly Pick<TreeAttributeOption, "unlockedBy">[],
  isLocked: (option: Pick<TreeAttributeOption, "unlockedBy">) => boolean,
): number[] {
  const ids: number[] = [];
  for (const option of options) {
    if (!isLocked(option)) continue;
    for (const id of option.unlockedBy ?? []) if (!ids.includes(id)) ids.push(id);
  }
  return ids;
}
