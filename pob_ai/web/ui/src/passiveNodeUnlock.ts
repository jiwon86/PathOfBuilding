import type { TreeAttributeOption, TreeLayoutNode } from "./types";

const noPrerequisites: readonly number[] = [];

// 새 트리와 기존에 캐시된 트리에서 같은 선행 노드 목록을 읽는다.
export function passivePrerequisites(node: TreeLayoutNode): readonly number[] {
  return node.unlockConstraint?.nodes ?? node.unlockConstraintNodes ?? noPrerequisites;
}

export function passiveUnlockAscendancy(node: TreeLayoutNode): string | undefined {
  return node.unlockConstraint ? node.unlockConstraint.ascendancy : node.unlockConstraintAscendancy;
}

// 전직 이름은 배지·검색에만 쓰며, 해금은 실제 선행 패시브 할당으로 결정한다.
export function isPassiveUnlocked(node: TreeLayoutNode, allocated: ReadonlySet<number>): boolean {
  return passivePrerequisites(node).every((id) => allocated.has(id));
}

/**
 * PoE2 0.4/0.5 트리의 잠긴 속성 선택지(피해·방어·비용 효율)는 unlockedBy 노드 중 하나가 할당돼야 고를 수 있다.
 * PoB PassiveSpec:IsUnlockedAttributeForNodeId와 같은 판정이다(목록이 있으면 하나 이상 할당 필요).
 */
export function isAttributeOptionUnlocked(
  option: Pick<TreeAttributeOption, "unlockedBy">,
  allocated: ReadonlySet<number>,
): boolean {
  return !option.unlockedBy || option.unlockedBy.some((id) => allocated.has(id));
}

/**
 * 속성 노드의 index번 선택지를 지금 고를 수 있는지 판정한다.
 * 동적 레이아웃은 잠긴 선택지를 목록에서 빼므로, 목록에 없는 번호는 잠긴 것으로 본다.
 * 선택지 목록 자체가 없는 레이아웃은 판단할 근거가 없어 막지 않는다(서버가 최종 판정).
 */
export function isAttributeChoiceOpen(
  node: Pick<TreeLayoutNode, "attributeOptions">,
  index: number,
  allocated: ReadonlySet<number>,
): boolean {
  if (!node.attributeOptions) return true;
  const option = node.attributeOptions.find((opt) => opt.index === index);
  return option !== undefined && isAttributeOptionUnlocked(option, allocated);
}

/** PoE 2 Master at Arms '다재다능한 대가'(Manifold Master). 무기 세트 III와 무료 무기 숙련을 해금한다. */
export const MANIFOLD_MASTER_NODE_ID = 50042;

/** Master at Arms의 무료 무기 숙련 노드(무기 세트 I/II/III마다 1개씩 무료 배정). */
export function isFreeWeaponMastery(node: Pick<TreeLayoutNode, "isFreeAllocate" | "ascendancy">): boolean {
  return Boolean(node.isFreeAllocate && node.ascendancy === "Master at Arms");
}

/**
 * 무료 무기 숙련은 다재다능한 대가가 할당돼 있어야 무기 세트에 배정할 수 있다.
 * 엔진 weapon_set3_passives.lua masteryError의 첫 조건과 같으며, 이 상태에서 보낸 할당은 400으로 거절된다.
 */
export function isWeaponMasteryLocked(
  node: Pick<TreeLayoutNode, "isFreeAllocate" | "ascendancy">,
  allocated: ReadonlySet<number>,
): boolean {
  return isFreeWeaponMastery(node) && !allocated.has(MANIFOLD_MASTER_NODE_ID);
}

// 선행 선택 노드가 아직 미할당일 때만 보이는 예고 플레이스홀더(예: Warband: Introduction 등)
export function isVariantPlaceholder(node: TreeLayoutNode): boolean {
  return Boolean(node.variantRequirement && node.variantRequirement.effectId == null);
}

// PoB2 PassiveSpec:IsNodeVariantVisible과 동일한 조건부 전직 분기 가시성 판정
export function isVariantRequirementVisible(
  node: TreeLayoutNode,
  allocated: ReadonlySet<number>,
  variantChoices?: Readonly<Record<string, { effectId?: number }>>,
): boolean {
  const req = node.variantRequirement;
  if (!req) return true;
  const activeEffect = allocated.has(req.nodeId)
    ? (variantChoices?.[String(req.nodeId)]?.effectId ?? null)
    : null;
  return (req.effectId ?? null) === activeEffect;
}
