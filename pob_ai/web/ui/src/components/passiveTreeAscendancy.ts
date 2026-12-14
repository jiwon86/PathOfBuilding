import type { TreeLayout, TreeLayoutNode } from "../types";

type Selection = string | null | undefined;
type Ascendancy = { name: string; internalName: string };

function findAscendancy(options: Ascendancy[], name: Selection) {
  if (!name || name === "None") return;
  return options.find((a) => a.name === name) ?? options.find((a) => a.internalName === name);
}

function activeNames(options: Ascendancy[], selected: Selection) {
  const names = new Set<string>();
  if (selected && selected !== "None") {
    names.add(selected);
    const match = findAscendancy(options, selected);
    if (match) {
      names.add(match.name);
      names.add(match.internalName);
    }
  }
  return names;
}

// 빌드 요약은 표시명을 쓰지만 트리 레이아웃 노드·간선은 내부명을 쓸 수 있으므로 별칭 집합을 통합한다.
export function resolveTreeAscendancies(
  layout: Pick<TreeLayout, "game" | "characterClasses" | "ascendancies"> | null | undefined,
  className: Selection,
  ascendancy: Selection,
  bloodline?: Selection,
) {
  const classes = layout?.characterClasses?.classes ?? [];
  const secondaryOptions = layout?.characterClasses?.secondaryAscendancies ?? [];
  const current = classes.find((c) => c.name === className);
  const primary = activeNames(current?.ascendancies ?? classes.flatMap((c) => c.ascendancies), ascendancy);
  const secondary = activeNames(secondaryOptions, bloodline);
  if (layout?.game === "poe2") {
    // Abyssal Lich는 Lich 노드를 공유한다. 역방향 replaceBy는 배경 표시 여부만 제어하므로 단방향만 포함한다.
    const replacement = layout.ascendancies?.find((a) => primary.has(a.name) && a.replace);
    if (replacement?.replace) primary.add(replacement.replace);
  }
  const isPrimary = (name: Selection) => !!name && primary.has(name);
  const isSecondary = (name: Selection) => !!name && secondary.has(name);
  const isOther = (name: Selection) => !!name && !isPrimary(name) && !isSecondary(name);

  function changeFor(node: Pick<TreeLayoutNode, "ascendancy" | "type" | "isAscendancyStart" | "id">) {
    if (!isOther(node.ascendancy)) return null;
    const allocate = node.isAscendancyStart || node.type === "AscendClassStart" ? undefined : node.id;
    const sec = findAscendancy(secondaryOptions, node.ascendancy);
    if (sec) return { patch: { bloodline: sec.name }, allocate };
    for (const cls of classes) {
      const match = findAscendancy(cls.ascendancies, node.ascendancy);
      if (match) return { patch: { className: cls.name, ascendancy: match.name }, allocate };
    }
    return null;
  }

  return { isPrimary, isSecondary, isOther, changeFor };
}
