import type { TreeLayoutNode } from "./types";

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
