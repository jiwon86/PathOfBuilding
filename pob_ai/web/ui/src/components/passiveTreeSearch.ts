import type { TranslatedNodeResult } from "../gameI18n";
import { passiveAnointMaterial } from "../passiveAnoint";
import { passiveUnlockAscendancy } from "../passiveNodeUnlock";
import type { GameId, TreeLayout, TreeLayoutNode } from "../types";
import { getPassiveSpecialBadges } from "./PoeTooltip";

type SearchEntry = { id: number; text: string };

export function indexPassiveNodes(
  layout: TreeLayout,
  isKo: boolean,
  translate: (game: GameId, node: TreeLayoutNode) => TranslatedNodeResult,
): SearchEntry[] {
  const index: SearchEntry[] = [];
  for (const node of layout.nodes) {
    if (node.type === "OnlyImage" || node.type === "ClassStart" ||
      (layout.game === "poe2" && node.type === "Mastery")) continue;
    const fields = [node.name, ...node.stats, passiveUnlockAscendancy(node) ?? ""];
    for (const key of new Set(node.recipe)) {
      const material = passiveAnointMaterial(layout.game, key);
      fields.push(key, material.en, material.fullEn, material.ko, material.fullKo);
    }
    for (const badge of getPassiveSpecialBadges(node, false, false)) fields.push(badge.label);
    if (node.variantOptions?.length) {
      for (const opt of node.variantOptions) {
        fields.push(opt.name, ...opt.stats);
        if (isKo) {
          const trOpt = translate(layout.game, {
            ...node,
            id: opt.effectId,
            variantEffect: opt.effectId,
            name: opt.name,
            stats: opt.stats,
            variantOptions: undefined,
          });
          fields.push(trOpt.name.text, ...trOpt.stats.map((stat) => stat.text));
        }
      }
    }
    if (node.masteryEffects?.length) {
      for (const eff of node.masteryEffects) {
        fields.push(...eff.stats);
        if (isKo) {
          const trEff = translate(layout.game, {
            ...node,
            id: -1,
            name: "",
            stats: eff.stats,
          });
          fields.push(...trEff.stats.map((stat) => stat.text));
        }
      }
    }
    if (isKo) {
      for (const badge of getPassiveSpecialBadges(node, true, false)) fields.push(badge.label);
      const translated = translate(layout.game, node);
      fields.push(translated.name.text, ...translated.stats.map((stat) => stat.text));
    }
    index.push({ id: node.id, text: fields.join("\0").toLowerCase() });
  }
  return index;
}

export function matchPassiveNodes(
  index: readonly SearchEntry[], query: string, locked: ReadonlySet<number>,
): Set<number> {
  const hits = new Set<number>();
  const q = query.trim().toLowerCase();
  if (!q || q.includes("\0")) return hits;
  for (const entry of index) {
    if (entry.text.includes(q) && !locked.has(entry.id)) hits.add(entry.id);
  }
  return hits;
}
