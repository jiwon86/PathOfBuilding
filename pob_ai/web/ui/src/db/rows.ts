import type { GameLocalizationPack, TreeLayout, TreeLayoutNode } from "../types";
import { indexPassiveNodes } from "../components/passiveTreeSearch";
import type { TranslatedNodeResult } from "../gameI18n";
import type { GameId } from "../types";
import { passiveAnointMaterial } from "../passiveAnoint";
import type { DbCategory, DbIndex } from "./types";

export interface DbListRow {
  id: string;
  name: string;
  ko?: string | null;
  sub?: string | null;
  subKo?: string | null;
  icon?: string | null;
  kind: string;
  slots: string[];
  tags: string[];
  color?: string;
  materials: string[];
  text: string;
}
export const kinds: Record<string, string> = {
  unique: "유니크", base: "베이스", active: "액티브", support: "보조", rune: "룬", soul_core: "영혼핵", idol: "우상", jewel: "주얼",
  Normal: "일반", Notable: "주요", Keystone: "핵심", Mastery: "숙련", Socket: "소켓", JewelSocket: "주얼 소켓", Ascendancy: "전직",
  anoint: "성유 전용", hidden: "조건부 해금", recipe: "주입 가능", weapon: "무기", offhand: "보조 장비", body: "갑옷",
  helmet: "투구", gloves: "장갑", boots: "장화", amulet: "목걸이", ring: "반지", belt: "허리띠", flask: "플라스크", charm: "호신부",
  "body armour": "갑옷", armour: "방어구", caster: "시전자", wand: "마법봉", staff: "지팡이", sceptre: "셉터",
  bow: "활", crossbow: "석궁", focus: "집중구", shield: "방패", quiver: "화살통", spear: "창", quarterstaff: "육척봉",
  "martial weapon": "전투 무기", talisman: "부적", "jewel socket": "주얼 소켓",
  red: "빨강", green: "초록", blue: "파랑", white: "흰색", str: "힘", dex: "민첩", int: "지능",
};
type NodeLookup = (game: GameId, node: TreeLayoutNode) => TranslatedNodeResult;
const norm = (s: string) => s.trim().toLowerCase();
export function buildRows(category: DbCategory, index: DbIndex | undefined, tree: TreeLayout | undefined,
  pack: GameLocalizationPack | undefined, translate: NodeLookup): DbListRow[] {
  if (category === "passives") {
    if (!tree) return [];
    const search = new Map(indexPassiveNodes(tree, true, translate).map(entry => [entry.id, entry.text]));
    const rows: DbListRow[] = [];
    for (const node of tree.nodes) {
      const text = search.get(node.id);
      if (text === undefined) continue;
      const idEntry = pack?.nodesById?.[String(node.variantId ?? node.id)];
      const namedEntry = idEntry && (!idEntry.en || norm(idEntry.en) === norm(node.name)) ? idEntry : undefined;
      const ko = namedEntry?.name ??
        pack?.nodeNames?.[node.name] ?? translate(tree.game, node).name.text;
      const tags = [node.ascendancy, node.isAnointOnly && "anoint", (node.unlockConstraint || node.unlockConstraintNodes?.length) && "hidden",
        node.recipe?.length && "recipe"].filter((tag): tag is string => typeof tag === "string" && Boolean(tag));
      rows.push({ id: tree.treeVersion + ":" + node.id, name: node.name, ko, sub: node.ascendancy ?? node.type, kind: node.type,
        slots: [], tags, materials: node.recipe ?? [], text: [text, ko, ...(namedEntry?.stats ?? []), node.id, ...tags.map(k => kinds[k] ?? k)].join(" ").toLowerCase() });
    }
    return rows;
  }
  if (!index) return [];
  let rows: Omit<DbListRow, "text">[];
  if (category === "items") rows = index.items.map(r => ({ id: r.id, name: r.name, ko: r.nameKo, sub: r.baseName,
    subKo: r.baseNameKo, icon: r.iconUrl, kind: r.kind, slots: [r.slotGroup], tags: [r.itemType, ...(r.league ? [r.league] : [])], materials: [] }));
  else if (category === "gems") rows = index.gems.map(r => ({ id: r.id, name: r.name, ko: r.nameKo, sub: r.tagString ?? r.tags.join(", "),
    kind: r.support ? "support" : "active", icon: r.iconUrl, slots: [], tags: r.tags, color: r.color, materials: [] }));
  else rows = index.socketables.map(r => ({ id: r.id, name: r.name, ko: r.nameKo, sub: r.baseName ?? r.summaryLine,
    subKo: r.baseNameKo, icon: r.iconUrl, kind: r.kind, slots: r.slots, tags: [], materials: [] }));
  return rows.map(r => ({ ...r, text: [r.name, r.ko, r.sub, r.subKo, r.kind, kinds[r.kind], r.color, ...r.slots, ...r.tags,
    ...r.slots.map(k => kinds[k])].filter(Boolean).join(" ").toLowerCase() }));
}
export function facetLabel(key: string, value: string, game: GameId, ko: boolean) {
  if (key === "material") {
    const mat = passiveAnointMaterial(game, value);
    return ko ? mat.fullKo : mat.fullEn;
  }
  return (ko && (kinds[value] || kinds[value.toLowerCase()])) || value.replaceAll("_", " ");
}
