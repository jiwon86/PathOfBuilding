import type { GameId, GameLocalizationPack, TreeLayout, TreeLayoutNode } from "../types";
import type { TranslatedNodeResult } from "../gameI18n";
import { indexPassiveNodes } from "../components/passiveTreeSearch";
import { passiveAnointMaterial } from "../passiveAnoint";
import { passivePrerequisites, passiveUnlockAscendancy } from "../passiveNodeUnlock";
import type { ChangeDirection, DbCategory, DbIndex } from "./types";

export interface DbListRow {
  id: string; name: string; ko?: string | null; sub?: string | null; subKo?: string | null; icon?: string | null;
  kind: string; slots: string[]; tags: string[]; groups: string[]; materials: string[]; color?: string;
  type?: string; defence?: string | null; level?: number; ascendancy?: string | null; node?: TreeLayoutNode;
  lines: string[]; latest?: ChangeDirection | null; legacy?: boolean; text: string;
}
const korean: Record<string, string> = {
  unique: "유니크", base: "베이스", active: "스킬 젬", support: "보조 젬", rune: "룬", soul_core: "영혼 핵", idol: "우상", jewel: "주얼",
  normal: "일반", notable: "주요", keystone: "핵심", mastery: "숙련", socket: "소켓", jewelsocket: "주얼 소켓", ascendancy: "전직", ascendclassstart: "전직 시작",
  anoint: "성유 전용", hidden: "히든·오라클", sinister: "불길한 소켓", recipe: "주입 가능", weapon: "무기", offhand: "보조 장비", body: "갑옷",
  helmet: "투구", gloves: "장갑", boots: "장화", amulet: "목걸이", ring: "반지", belt: "허리띠", flask: "플라스크", charm: "호신부", other: "기타",
  "body armour": "갑옷", armour: "방어구", caster: "시전자", wand: "마법봉", staff: "지팡이", sceptre: "셉터", spear: "창",
  bow: "활", crossbow: "석궁", focus: "집중구", shield: "방패", buckler: "소형 방패", quiver: "화살통", quarterstaff: "육척봉", talisman: "부적",
  dagger: "단검", claw: "클로", flail: "도리깨", "fishing rod": "낚싯대", "one handed sword": "한손 검", "two handed sword": "양손 검",
  "one hand sword": "한손 검", "two hand sword": "양손 검", "one handed axe": "한손 도끼", "two handed axe": "양손 도끼",
  "one hand axe": "한손 도끼", "two hand axe": "양손 도끼", "one handed mace": "한손 철퇴", "two handed mace": "양손 철퇴",
  "one hand mace": "한손 철퇴", "two hand mace": "양손 철퇴", "martial weapon": "전투 무기", "martial weapon wand or staff": "전투 무기·마법봉·지팡이", "jewel socket": "주얼 소켓",
  tincture: "팅크", graft: "접목", viscera: "내장", "transcendent limb": "초월의 사지",
  red: "힘", green: "민첩", blue: "지능", white: "흰색", str: "힘", dex: "민첩", int: "지능",
  attack: "공격", spell: "주문", projectile: "투사체", melee: "근접", minion: "소환수", fire: "화염", cold: "냉기", lightning: "번개",
  chaos: "카오스", physical: "물리", duration: "지속시간", meta: "메타", trigger: "발동", curse: "저주", lineage: "혈통", vaal: "바알", awakened: "각성",
  area: "범위", critical: "치명타", aura: "오라", movement: "이동", strike: "타격", slam: "강타", support_gem: "보조 젬",
  ar: "방어도", ev: "회피", es: "에너지 보호막", ar_ev: "방어도·회피", ar_es: "방어도·보호막", ev_es: "회피·보호막", ar_ev_es: "방어도·회피·보호막", ward: "수호",
  "unique-jewel": "유니크 주얼", "base-jewel": "베이스 주얼",
};
const english: Record<string,string> = {
  str: "Strength", dex: "Dexterity", int: "Intelligence", active: "Skill gems", support: "Support gems",
  hidden: "Hidden / Oracle", anoint: "Anoint only", sinister: "Sinister sockets", ascendclassstart: "Ascendancy start", "unique-jewel": "Unique jewels", "base-jewel": "Base jewels",
  ar: "Armour", ev: "Evasion", es: "Energy shield", ar_ev: "Armour / evasion", ar_es: "Armour / ES", ev_es: "Evasion / ES", ar_ev_es: "Armour / evasion / ES",
};

// PoE 2 클라이언트의 공식 젬 태그 문구를 사용한다. 스킬 부여는 내부 태그의 표시명이다.
const poe2GemTagKo: Record<string, string> = {
  ammunition: "탄약", area: "효과 범위", banner: "깃발", bear: "곰", buff: "버프",
  chaining: "연쇄", channelling: "집중 유지", command: "명령", companion: "반려수", conditional: "조건부",
  detonator: "기폭 장치", dexterity: "민첩", grants_active_skill: "스킬 부여", grenade: "유탄", hazard: "위해 요소",
  herald: "전령", intelligence: "지능", invocation: "기원", mark: "징표", merging: "합쳐짐", nova: "폭발",
  orb: "보주", payoff: "청산", persistent: "유지형", plant: "식물", remnant: "잔류물", repeatable: "반복 가능",
  shapeshift: "형태 변환", stages: "단계", storm: "태풍", strength: "힘", support: "보조", sustained: "지속형",
  totem: "토템", travel: "이동 전용", warcry: "함성", wind: "바람", wolf: "늑대인간", wyvern: "와이번",
};
const poe2GemTagEn: Record<string, string> = {
  area: "AoE", grants_active_skill: "Grants active skill", stages: "Staged", support: "Support", wolf: "Werewolf",
};
const poe2GemTagAliases: Record<string, string> = { aoe: "area", staged: "stages", werewolf: "wolf" };

const norm = (s: string) => s.trim().toLowerCase();
const titleCase = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function facetLabel(
  key: string,
  value: string,
  game: GameId,
  ko: boolean,
  classes?: Record<string, string>,
) {
  if (key === "material") {
    const mat = passiveAnointMaterial(game, value);
    return ko ? mat.fullKo : mat.fullEn;
  }
  if (key === "ascendancy" && ko && classes) {
    // 공식 사전(pack.classes)에서 전직 한국어명을 우선 조회한다.
    const exact = classes[value];
    if (exact) return exact;
    const target = norm(value);
    for (const [en, koName] of Object.entries(classes)) {
      if (norm(en) === target && koName) return koName;
    }
  }
  if (key === "tag" && game === "poe2") {
    // 필터와 검색 주소에는 원래 태그 키를 유지하고, 표시할 때만 별칭을 맞춘다.
    const tag = norm(value);
    const canonical = poe2GemTagAliases[tag] ?? tag;
    const en = poe2GemTagEn[canonical] ?? titleCase(canonical.replaceAll("_", " "));
    return ko ? poe2GemTagKo[canonical] ?? korean[canonical] ?? en : en;
  }
  const label = (ko ? korean : english)[value.toLowerCase()];
  const name = value.replaceAll("_", " ");
  return label || titleCase(name);
}
type NodeLookup = (game: GameId, node: TreeLayoutNode) => TranslatedNodeResult;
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
      const ko = namedEntry?.name ?? pack?.nodeNames?.[node.name] ?? translate(tree.game, node).name.text;
      const ascKo = node.ascendancy
        ? facetLabel("ascendancy", node.ascendancy, tree.game, true, pack?.classes)
        : undefined;
      const subKo = ascKo && ascKo !== node.ascendancy ? ascKo : korean[norm(node.type)];
      const groups = [node.type, node.ascendancy && "ascendancy", node.isAnointOnly && "anoint", node.sinister && "sinister",
        (passivePrerequisites(node).length || passiveUnlockAscendancy(node) || node.isAnointOnly) && "hidden"].filter((g): g is string => typeof g === "string" && Boolean(g));
      rows.push({ id: tree.treeVersion + ":" + node.id, name: node.name, ko, sub: node.ascendancy ?? node.type, subKo, kind: node.type,
        ascendancy: node.ascendancy, node, groups, slots: [], tags: [...groups,...(node.ascendancy ? [node.ascendancy] : []),...(node.recipe?.length ? ["recipe"] : [])], materials: node.recipe ?? [], lines: node.stats,
        text: [text, ko, ascKo, ...(namedEntry?.stats ?? []), node.id, ...groups.map(k => korean[k.toLowerCase()] ?? k)].filter(Boolean).join(" ").toLowerCase() });
    }
    return rows;
  }
  if (!index) return [];
  let rows: Omit<DbListRow, "text">[];
  if (category === "items") rows = index.items.map(r => ({ id:r.id, name:r.name, ko:r.nameKo, sub:r.baseName, subKo:r.baseNameKo,
    kind:r.kind, icon:r.iconUrl, groups:[r.kind], slots:[r.slotGroup], type:r.itemType, defence:r.defenceType, level:r.reqLevel,
    tags:[r.itemType, ...(r.league ? [r.league] : [])], materials:[], lines:r.summaryLines ?? [], latest:r.latestChange, legacy:r.hasLegacyHistory }));
  else if (category === "gems") rows = index.gems.map(r => {
    const sub = r.tagString ?? r.tags.join(", ");
    const subKo = index.game === "poe2"
      ? sub.split(",").filter(tag => tag.trim()).map(tag => facetLabel("tag", tag, index.game, true)).join(", ")
      : undefined;
    return { id:r.id, name:r.name, ko:r.nameKo, sub, subKo, kind:r.support ? "support" : "active",
      groups:[r.support ? "support" : "active", ...(r.isLineage ? ["lineage"] : []),
      ...(r.vaal || r.tags.includes("vaal") ? ["vaal"] : []), ...(r.tags.includes("awakened") ? ["awakened"] : [])],
      icon:r.iconUrl, slots:[], tags:r.tags, color:r.color, level:r.reqLevel, materials:[], lines:r.summaryLine ? [r.summaryLine] : [], latest:r.latestChange };
  });
  else rows = index.socketables.map(r => ({ id:r.id, name:r.name, ko:r.nameKo, sub:r.baseName, subKo:r.baseNameKo, kind:r.kind,
    icon:r.iconUrl, slots:r.slots, tags:[], groups:[r.kind === "jewel" ? (r.id.startsWith("jewel--base--") ? "base-jewel" : "unique-jewel") : r.kind],
    materials:[], level:r.reqLevel, lines:r.summaryLine ? [r.summaryLine] : [], latest:r.latestChange }));
  return rows.map(r => ({ ...r, text: [r.name,r.ko,r.sub,r.subKo,r.color,...r.lines,...r.tags,...r.groups,...r.slots,
    ...r.tags.map(tag => category === "gems" && index.game === "poe2" ? facetLabel("tag", tag, index.game, true) : korean[norm(tag)]),
    ...[...r.groups,...r.slots].map(k=>korean[norm(k)])].filter(Boolean).join(" ").toLowerCase() }));
}
