import type { GameId, GameLocalizationPack, TreeLayout, TreeLayoutNode } from "../types";
import type { TranslatedNodeResult } from "../gameI18n";
import type { LocaleId } from "../locales/registry.ts";
import { normalizeJaSearchKey } from "../locales/ja/search.ts";
import { isValidJaSeoText } from "../seoMeta.ts";
import { indexPassiveNodes } from "../components/passiveTreeSearch";
import { passiveAnointMaterial } from "../passiveAnoint";
import { passivePrerequisites, passiveUnlockAscendancy } from "../passiveNodeUnlock";
import type { ChangeDirection, DbCategory, DbIndex } from "./types";

export interface DbListRow {
  id: string; name: string; ko?: string | null; sub?: string | null; subKo?: string | null;
  /** 비한국어 다국어(예: PoE 2 ja) 표시명·보조명. 기존 ko/subKo 계약과 분리 보관한다. */
  localized?: string | null; subLocalized?: string | null;
  icon?: string | null;
  kind: string; slots: string[]; tags: string[]; groups: string[]; materials: string[]; color?: string;
  type?: string; defence?: string | null; level?: number; ascendancy?: string | null; node?: TreeLayoutNode;
  lines: string[]; latest?: ChangeDirection | null; legacy?: boolean; modPoolCount?: number; text: string;
  /** 일본어(ja) 검색 정규화(NFKC·카타카나→히라가나·중점/공백 제거) 적용 색인 문자열 */
  jaSearchText?: string;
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
// PoE 2 1.0.0.4 공식 일본어 ItemClasses·ClientStrings 용어 기반 패싯 라벨 표
const japanese: Record<string, string> = {
  unique: "ユニーク", base: "ベース", active: "スキルジェム", support: "サポートジェム", rune: "ルーン", soul_core: "ソウルコア", idol: "アイドル", jewel: "ジュエル",
  normal: "ノーマル", notable: "ノータブル", keystone: "キーストーン", mastery: "マスタリー", socket: "ソケット", jewelsocket: "ジュエルソケット", ascendancy: "アセンダンシー", ascendclassstart: "アセンダンシー開始",
  anoint: "アノイント専用", hidden: "隠し・オラクル", sinister: "不吉なソケット", recipe: "アノイント可能", weapon: "武器", offhand: "オフハンド", body: "鎧",
  helmet: "兜", gloves: "手袋", boots: "靴", amulet: "アミュレット", ring: "指輪", belt: "ベルト", flask: "フラスコ", charm: "チャーム", other: "その他",
  "body armour": "鎧", armour: "防具", caster: "キャスター", wand: "ワンド", staff: "スタッフ", sceptre: "セプター", spear: "スピア",
  bow: "弓", crossbow: "クロスボウ", focus: "フォーカス", shield: "盾", buckler: "バックラー", quiver: "矢筒", quarterstaff: "クォータースタッフ", talisman: "タリスマン",
  dagger: "短剣", claw: "鉤爪", flail: "フレイル", trap: "トラップ", "fishing rod": "釣り竿", "one handed sword": "片手剣", "two handed sword": "両手剣",
  "one hand sword": "片手剣", "two hand sword": "両手剣", "one handed axe": "片手斧", "two handed axe": "両手斧",
  "one hand axe": "片手斧", "two hand axe": "両手斧", "one handed mace": "片手メイス", "two handed mace": "両手メイス",
  "one hand mace": "片手メイス", "two hand mace": "両手メイス", "martial weapon": "武具", "martial weapon wand or staff": "武具・ワンド・スタッフ", "jewel socket": "ジュエルソケット",
  red: "筋力", green: "器用さ", blue: "知性", white: "白", str: "筋力", dex: "器用さ", int: "知性",
  attack: "アタック", spell: "スペル", projectile: "投射物", melee: "近接", minion: "ミニオン", fire: "火", cold: "冷気", lightning: "雷",
  chaos: "混沌", physical: "物理", duration: "持続時間", meta: "メタ", trigger: "トリガー", curse: "呪い", lineage: "リネージュ", vaal: "ヴァール", awakened: "覚醒",
  area: "範囲", critical: "クリティカル", aura: "オーラ", movement: "移動", strike: "ストライク", slam: "スラム", support_gem: "サポートジェム",
  ar: "アーマー", ev: "回避力", es: "エナジーシールド", ar_ev: "アーマー・回避力", ar_es: "アーマー・ES", ev_es: "回避力・ES", ar_ev_es: "アーマー・回避力・ES", ward: "ルーンワード",
  "unique-jewel": "ユニークジュエル", "base-jewel": "ベースジュエル",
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
const poe2GemTagJa: Record<string, string> = {
  ammunition: "弾薬", area: "効果範囲", banner: "バナー", bear: "熊", buff: "バフ",
  chaining: "連鎖", channelling: "チャネリング", command: "コマンド", companion: "コンパニオン", conditional: "条件付き",
  detonator: "起爆", dexterity: "器用さ", grants_active_skill: "スキルを付与", grenade: "グレネード", hazard: "ハザード",
  herald: "ヘラルド", intelligence: "知性", invocation: "祈願", mark: "呪印", nova: "ノヴァ",
  orb: "オーブ", persistent: "永続", plant: "植物", remnant: "残滓",
  shapeshift: "変身", stages: "ステージ", storm: "ストーム", strength: "筋力", support: "サポート",
  totem: "トーテム", travel: "トラベル", warcry: "ウォークライ", wind: "風", wolf: "狼", wyvern: "ワイバーン",
};
const poe2GemTagEn: Record<string, string> = {
  area: "AoE", grants_active_skill: "Grants active skill", stages: "Staged", support: "Support", wolf: "Werewolf",
};
const poe2GemTagAliases: Record<string, string> = { aoe: "area", staged: "stages", werewolf: "wolf" };

const norm = (s: string) => s.trim().toLowerCase();
const titleCase = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const toUiLang = (langOrIsKo: boolean | LocaleId): LocaleId =>
  typeof langOrIsKo === "boolean" ? (langOrIsKo ? "ko" : "en") : langOrIsKo;

export function facetLabel(
  key: string,
  value: string,
  game: GameId,
  langOrIsKo: boolean | LocaleId,
  classes?: Record<string, string>,
) {
  const uiLang = toUiLang(langOrIsKo);
  const ko = uiLang === "ko";
  const ja = uiLang === "ja";
  if (key === "material") {
    const mat = passiveAnointMaterial(game, value);
    return ko ? mat.fullKo : mat.fullEn;
  }
  if (key === "ascendancy" && (ko || ja) && classes) {
    // 공식 사전(pack.classes)에서 전직 번역명을 우선 조회한다.
    const exact = classes[value];
    if (exact) return exact;
    const target = norm(value);
    for (const [en, localizedName] of Object.entries(classes)) {
      if (norm(en) === target && localizedName) return localizedName;
    }
  }
  if (key === "tag" && game === "poe2") {
    // 필터와 검색 주소에는 원래 태그 키를 유지하고, 표시할 때만 별칭을 맞춘다.
    const tag = norm(value);
    const canonical = poe2GemTagAliases[tag] ?? tag;
    const en = poe2GemTagEn[canonical] ?? titleCase(canonical.replaceAll("_", " "));
    if (ko) return poe2GemTagKo[canonical] ?? korean[canonical] ?? en;
    if (ja) return poe2GemTagJa[canonical] ?? japanese[canonical] ?? en;
    return en;
  }
  const table = ko ? korean : ja ? japanese : english;
  const label = table[value.toLowerCase()];
  const name = value.replaceAll("_", " ");
  return label || titleCase(name);
}

function buildJaSearchText(parts: Array<string | null | undefined>): string {
  return parts
    .filter((p): p is string => typeof p === "string" && p.trim().length > 0)
    .map((p) => normalizeJaSearchKey(p))
    .filter(Boolean)
    .join(" ");
}

const BASE_SUFFIX_RE = /^ \(.+\)$/;

/**
 * PoE 2 DB 아이템(items)의 일본어 표시명을 서버 SSR(db_seo.py)·게이트와 동일한 규칙으로 해석한다.
 * 1) `items[name]` 정확 일치 우선
 * 2) 키가 없고 `kind === "base"`이며 `name`이 `baseName + " (...)"` 형태일 때,
 *    `items[baseName]` 자체가 유효한 JA 번역이면 `<jaBase><suffix>`를 조합한다(unique에는 미적용).
 */
export function resolveJaDbItemName(
  items: Readonly<Record<string, string>> | undefined,
  name: string,
  kind: string,
  baseName?: string | null,
): string | null {
  if (!items) return null;
  const exact = items[name];
  if (exact) return exact;
  if (kind !== "base" || !baseName || !name.startsWith(baseName)) return null;
  const suffix = name.slice(baseName.length);
  if (!BASE_SUFFIX_RE.test(suffix)) return null;
  const baseJa = items[baseName];
  if (!isValidJaSeoText(baseJa, baseName)) return null;
  return `${baseJa.trim()}${suffix}`;
}

type NodeLookup = (game: GameId, node: TreeLayoutNode) => TranslatedNodeResult;
export function buildRows(
  category: DbCategory,
  index: DbIndex | undefined,
  tree: TreeLayout | undefined,
  pack: GameLocalizationPack | undefined,
  translate: NodeLookup,
  lang: LocaleId = "ko",
): DbListRow[] {
  const isJaPoe2 = lang === "ja" && (tree?.game ?? index?.game) === "poe2";
  const jaPack = isJaPoe2 && pack?.lang === "ja" ? pack : undefined;

  if (category === "passives") {
    if (!tree) return [];
    const search = new Map(indexPassiveNodes(tree, true, translate).map(entry => [entry.id, entry.text]));
    const rows: DbListRow[] = [];
    for (const node of tree.nodes) {
      const text = search.get(node.id);
      if (text === undefined) continue;
      const idEntry = pack?.nodesById?.[String(node.variantId ?? node.id)];
      const namedEntry = idEntry && (!idEntry.en || norm(idEntry.en) === norm(node.name)) ? idEntry : undefined;
      const koPack = pack?.lang === "ko" ? pack : undefined;
      const koIdEntry = koPack?.nodesById?.[String(node.variantId ?? node.id)];
      const koNamedEntry = koIdEntry && (!koIdEntry.en || norm(koIdEntry.en) === norm(node.name)) ? koIdEntry : undefined;
      const ko = koNamedEntry?.name ?? koPack?.nodeNames?.[node.name] ?? (lang !== "ja" ? translate(tree.game, node).name.text : undefined);
      const ascKo = node.ascendancy
        ? facetLabel("ascendancy", node.ascendancy, tree.game, true, koPack?.classes)
        : undefined;
      const subKo = ascKo && ascKo !== node.ascendancy ? ascKo : korean[norm(node.type)];
      const jaIdEntry = jaPack?.nodesById?.[String(node.variantId ?? node.id)];
      const jaNamedEntry = jaIdEntry && (!jaIdEntry.en || norm(jaIdEntry.en) === norm(node.name)) ? jaIdEntry : undefined;
      const localized = jaPack ? (jaNamedEntry?.name ?? jaPack.nodeNames?.[node.name] ?? null) : undefined;
      const ascJa = jaPack && node.ascendancy
        ? facetLabel("ascendancy", node.ascendancy, tree.game, "ja", jaPack.classes)
        : undefined;
      const subLocalized = jaPack
        ? (ascJa && ascJa !== node.ascendancy ? ascJa : japanese[norm(node.type)])
        : undefined;
      const groups = [node.type, node.ascendancy && "ascendancy", node.isAnointOnly && "anoint", node.sinister && "sinister",
        (passivePrerequisites(node).length || passiveUnlockAscendancy(node) || node.isAnointOnly) && "hidden"].filter((g): g is string => typeof g === "string" && Boolean(g));
      const jaSearchText = isJaPoe2
        ? buildJaSearchText([
            localized,
            ascJa,
            ...(jaNamedEntry?.stats ?? []),
            node.name,
            String(node.id),
            ...groups.map((k) => japanese[k.toLowerCase()] ?? k),
            ...groups,
          ])
        : undefined;
      rows.push({
        id: tree.treeVersion + ":" + node.id,
        name: node.name,
        ko,
        sub: node.ascendancy ?? node.type,
        subKo,
        ...(isJaPoe2 ? { localized, subLocalized, jaSearchText } : {}),
        kind: node.type,
        ascendancy: node.ascendancy,
        node,
        groups,
        slots: [],
        tags: [...groups, ...(node.ascendancy ? [node.ascendancy] : []), ...(node.recipe?.length ? ["recipe"] : [])],
        materials: node.recipe ?? [],
        lines: node.stats,
        text: [
          text,
          ko,
          ascKo,
          ...((koPack ? koNamedEntry : namedEntry)?.stats ?? []),
          node.id,
          ...groups.map(k => korean[k.toLowerCase()] ?? k),
        ].filter(Boolean).join(" ").toLowerCase(),
      });
    }
    return rows;
  }
  if (!index) return [];
  let rows: Omit<DbListRow, "text">[];
  if (category === "items") rows = index.items.map(r => {
    const localized = jaPack ? resolveJaDbItemName(jaPack.items, r.name, r.kind, r.baseName) : undefined;
    const subLocalized = jaPack && r.baseName ? (jaPack.items?.[r.baseName] ?? null) : undefined;
    return {
      id: r.id, name: r.name, ko: r.nameKo, sub: r.baseName, subKo: r.baseNameKo,
      ...(isJaPoe2 ? { localized, subLocalized } : {}),
      kind: r.kind, icon: r.iconUrl, groups: [r.kind], slots: [r.slotGroup], type: r.itemType, defence: r.defenceType, level: r.reqLevel,
      tags: [r.itemType, ...(r.league ? [r.league] : [])], materials: [], lines: r.summaryLines ?? [], latest: r.latestChange, legacy: r.hasLegacyHistory, modPoolCount: r.modPoolCount,
    };
  });
  else if (category === "gems") rows = index.gems.map(r => {
    const sub = r.tagString ?? r.tags.join(", ");
    const subKo = index.game === "poe2"
      ? sub.split(",").filter(tag => tag.trim()).map(tag => facetLabel("tag", tag, index.game, true)).join(", ")
      : undefined;
    const localized = jaPack ? (jaPack.gems?.[r.name] ?? null) : undefined;
    const subLocalized = jaPack
      ? sub.split(",").filter(tag => tag.trim()).map(tag => facetLabel("tag", tag, index.game, "ja")).join(", ")
      : undefined;
    return {
      id: r.id, name: r.name, ko: r.nameKo, sub, subKo,
      ...(isJaPoe2 ? { localized, subLocalized } : {}),
      kind: r.support ? "support" : "active",
      groups: [r.support ? "support" : "active", ...(r.isLineage ? ["lineage"] : []),
        ...(r.vaal || r.tags.includes("vaal") ? ["vaal"] : []), ...(r.tags.includes("awakened") ? ["awakened"] : [])],
      icon: r.iconUrl, slots: [], tags: r.tags, color: r.color, level: r.reqLevel, materials: [], lines: r.summaryLine ? [r.summaryLine] : [], latest: r.latestChange,
    };
  });
  else rows = index.socketables.map(r => {
    const localized = jaPack ? (jaPack.items?.[r.name] ?? null) : undefined;
    const subLocalized = jaPack && r.baseName ? (jaPack.items?.[r.baseName] ?? null) : undefined;
    return {
      id: r.id, name: r.name, ko: r.nameKo, sub: r.baseName, subKo: r.baseNameKo,
      ...(isJaPoe2 ? { localized, subLocalized } : {}),
      kind: r.kind,
      icon: r.iconUrl, slots: r.slots, tags: [], groups: [r.kind === "jewel" ? (r.id.startsWith("jewel--base--") ? "base-jewel" : "unique-jewel") : r.kind],
      materials: [], level: r.reqLevel, lines: r.summaryLine ? [r.summaryLine] : [], latest: r.latestChange, modPoolCount: r.modPoolCount,
    };
  });
  return rows.map(r => {
    const jaSearchText = isJaPoe2
      ? buildJaSearchText([
          r.localized,
          r.subLocalized,
          r.name,
          r.sub,
          ...r.lines.map((line) => jaPack?.exactStats?.[line] ?? line),
          ...r.tags.map((tag) => category === "gems" ? facetLabel("tag", tag, index.game, "ja") : japanese[norm(tag)]),
          ...r.tags,
          ...[...r.groups, ...r.slots].map((k) => japanese[norm(k)]),
          ...r.groups,
          ...r.slots,
        ])
      : undefined;
    return {
      ...r,
      ...(isJaPoe2 ? { jaSearchText } : {}),
      text: [r.name, r.ko, r.sub, r.subKo, r.color, ...r.lines, ...r.tags, ...r.groups, ...r.slots,
        ...r.tags.map(tag => category === "gems" && index.game === "poe2" ? facetLabel("tag", tag, index.game, true) : korean[norm(tag)]),
        ...[...r.groups, ...r.slots].map(k => korean[norm(k)])].filter(Boolean).join(" ").toLowerCase(),
    };
  });
}
