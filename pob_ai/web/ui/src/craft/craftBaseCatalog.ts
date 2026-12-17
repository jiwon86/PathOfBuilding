// 크래프팅 베이스 카탈로그 분류·한/영/일 라벨·고정 옵션 미리보기·필터/정렬 순수 유틸.
import type { LocaleId } from "../locales/registry.ts";
import { formatRolledLine } from "./craftEngine.ts";
import type { CraftBaseDef } from "./types";

export type BaseSortOrder = "req_desc" | "req_asc" | "name_asc";

export interface SlotGroupTabDef {
  id: string;
  ko: string;
  en: string;
  ja: string;
}

export const BASE_SLOT_GROUP_TABS: readonly SlotGroupTabDef[] = [
  { id: "all", ko: "전체", en: "All", ja: "すべて" },
  // 1) 무기
  { id: "weapon", ko: "무기", en: "Weapons", ja: "武器" },
  // 2) 보조 장비
  { id: "offhand", ko: "보조 장비", en: "Off-hand", ja: "オフハンド" },
  // 3) 방어구 (투구 · 갑옷 · 장갑 · 장화)
  { id: "helmet", ko: "투구", en: "Helmets", ja: "兜" },
  { id: "body", ko: "갑옷", en: "Body Armours", ja: "鎧" },
  { id: "gloves", ko: "장갑", en: "Gloves", ja: "手袋" },
  { id: "boots", ko: "장화", en: "Boots", ja: "靴" },
  // 4) 장신구 (반지 · 목걸이 · 허리띠)
  { id: "ring", ko: "반지", en: "Rings", ja: "指輪" },
  { id: "amulet", ko: "목걸이", en: "Amulets", ja: "アミュレット" },
  { id: "belt", ko: "허리띠", en: "Belts", ja: "ベルト" },
  // 5) 기타 (플라스크 · 호신부 · 주얼)
  { id: "flask", ko: "플라스크", en: "Flasks", ja: "フラスコ" },
  { id: "charm", ko: "호신부", en: "Charms", ja: "チャーム" },
  { id: "jewel", ko: "주얼", en: "Jewels", ja: "ジュエル" },
];

export const ITEM_CLASS_LABELS: Readonly<Record<string, { ko: string; en: string; ja: string }>> = {
  Ring: { ko: "반지", en: "Ring", ja: "指輪" },
  Amulet: { ko: "목걸이", en: "Amulet", ja: "アミュレット" },
  Belt: { ko: "허리띠", en: "Belt", ja: "ベルト" },
  "Body Armour": { ko: "갑옷", en: "Body Armour", ja: "鎧" },
  Helmet: { ko: "투구", en: "Helmet", ja: "兜" },
  Gloves: { ko: "장갑", en: "Gloves", ja: "手袋" },
  Boots: { ko: "장화", en: "Boots", ja: "靴" },
  Shield: { ko: "방패", en: "Shield", ja: "盾" },
  Focus: { ko: "집중구", en: "Focus", ja: "フォーカス" },
  Quiver: { ko: "화살통", en: "Quiver", ja: "矢筒" },
  Bow: { ko: "활", en: "Bow", ja: "弓" },
  Crossbow: { ko: "석궁", en: "Crossbow", ja: "クロスボウ" },
  Quarterstaff: { ko: "육척봉", en: "Quarterstaff", ja: "クォータースタッフ" },
  Spear: { ko: "창", en: "Spear", ja: "槍" },
  Wand: { ko: "마법봉", en: "Wand", ja: "ワンド" },
  Staff: { ko: "지팡이", en: "Staff", ja: "スタッフ" },
  Sceptre: { ko: "셉터", en: "Sceptre", ja: "セプター" },
  "One Hand Sword": { ko: "한손 검", en: "1H Sword", ja: "片手剣" },
  "Two Hand Sword": { ko: "양손 검", en: "2H Sword", ja: "両手剣" },
  "One Hand Axe": { ko: "한손 도끼", en: "1H Axe", ja: "片手斧" },
  "Two Hand Axe": { ko: "양손 도끼", en: "2H Axe", ja: "両手斧" },
  "One Hand Mace": { ko: "한손 철퇴", en: "1H Mace", ja: "片手メイス" },
  "Two Hand Mace": { ko: "양손 철퇴", en: "2H Mace", ja: "両手メイス" },
  Dagger: { ko: "단검", en: "Dagger", ja: "短剣" },
  Claw: { ko: "클로", en: "Claw", ja: "爪" },
  Flail: { ko: "도리깨", en: "Flail", ja: "フレイル" },
  Talisman: { ko: "부적", en: "Talisman", ja: "タリスマン" },
  "Trap Tool": { ko: "덫 도구", en: "Trap Tool", ja: "トラップ" },
  Flask: { ko: "플라스크", en: "Flask", ja: "フラスコ" },
  Charm: { ko: "호신부", en: "Charm", ja: "チャーム" },
  Jewel: { ko: "주얼", en: "Jewel", ja: "ジュエル" },
};

export interface DefenceFilterDef {
  id: string;
  tag: string;
  ko: string;
  en: string;
  ja: string;
}

export const DEFENCE_ATTRIBUTE_FILTERS: readonly DefenceFilterDef[] = [
  { id: "all", tag: "", ko: "전체 방어 계열", en: "All Defences", ja: "すべて" },
  { id: "str", tag: "str_armour", ko: "방어도 (힘)", en: "Armour (STR)", ja: "AR (筋力)" },
  { id: "dex", tag: "dex_armour", ko: "회피 (민첩)", en: "Evasion (DEX)", ja: "EV (器用さ)" },
  { id: "int", tag: "int_armour", ko: "에너지 보호막 (지능)", en: "ES (INT)", ja: "ES (知性)" },
  { id: "str_dex", tag: "str_dex_armour", ko: "방어도 · 회피", en: "AR / EV", ja: "AR / EV" },
  { id: "str_int", tag: "str_int_armour", ko: "방어도 · 보호막", en: "AR / ES", ja: "AR / ES" },
  { id: "dex_int", tag: "dex_int_armour", ko: "회피 · 보호막", en: "EV / ES", ja: "EV / ES" },
  { id: "str_dex_int", tag: "str_dex_int_armour", ko: "3속성 복합", en: "AR / EV / ES", ja: "3属性" },
];

export function localizedItemClass(itemClass: string, lang: LocaleId): string {
  const entry = ITEM_CLASS_LABELS[itemClass];
  if (!entry) return itemClass;
  if (lang === "ja") return entry.ja;
  return lang === "ko" ? entry.ko : entry.en;
}

export function previewBaseImplicitLines(base: CraftBaseDef, lang: LocaleId): string[] {
  const out: string[] = [];
  if (base.grantedSkills && base.grantedSkills.length > 0) {
    const shown = base.grantedSkillChoice ? base.grantedSkills.slice(0, 1) : base.grantedSkills;
    for (const gs of shown) {
      const line =
        lang === "ko"
          ? gs.ko || gs.en
          : lang === "ja"
            ? gs.ja || gs.en
            : gs.en;
      if (line) out.push(line);
    }
  }
  for (const imp of base.implicits ?? []) {
    for (const spec of imp.lines ?? []) {
      const formatted = formatRolledLine(
        spec,
        spec.ranges.map(([, hi]) => hi),
        lang,
        true,
      );
      for (const part of formatted.split("\n")) {
        const trimmed = part.trim();
        if (trimmed) out.push(trimmed);
      }
    }
  }
  return out;
}

export interface FilterCraftBasesOptions {
  slotGroup: string;
  itemClass: string;
  defenceFilter: string;
  query: string;
  sortOrder: BaseSortOrder;
  lang: LocaleId;
}

/** 부위·세부 유형·방어 계열·검색어(이름/분류/고정 옵션)로 베이스 목록을 필터링하고 정렬한다 */
export function filterAndSortCraftBases(
  bases: readonly CraftBaseDef[],
  opts: FilterCraftBasesOptions,
): CraftBaseDef[] {
  const q = opts.query.trim().toLowerCase();
  const defDef =
    opts.defenceFilter !== "all"
      ? DEFENCE_ATTRIBUTE_FILTERS.find((d) => d.id === opts.defenceFilter)
      : undefined;

  const filtered = bases.filter((b) => {
    if (opts.slotGroup !== "all" && b.slotGroup !== opts.slotGroup) return false;
    if (opts.itemClass !== "all" && b.itemClass !== opts.itemClass) return false;
    if (defDef?.tag && !b.tags.includes(defDef.tag)) return false;
    if (!q) return true;

    const impTexts = [
      ...(b.implicits ?? []).flatMap((imp) =>
        imp.lines.map((l) => `${l.ko ?? ""} ${l.en} ${l.ja ?? ""}`),
      ),
      ...(b.grantedSkills ?? []).map((gs) => `${gs.ko ?? ""} ${gs.en} ${gs.nameKo ?? ""} ${gs.name}`),
    ];
    const haystack = [
      b.name,
      b.nameKo ?? "",
      b.nameJa ?? "",
      b.itemClass,
      localizedItemClass(b.itemClass, "ko"),
      localizedItemClass(b.itemClass, "ja"),
      ...impTexts,
    ]
      .join(" ")
      .toLowerCase();
    return haystack.includes(q);
  });

  const sorted = [...filtered];
  sorted.sort((a, b) => {
    const nameA = (opts.lang === "ko" ? a.nameKo : opts.lang === "ja" ? a.nameJa : a.name) || a.name;
    const nameB = (opts.lang === "ko" ? b.nameKo : opts.lang === "ja" ? b.nameJa : b.name) || b.name;
    if (opts.sortOrder === "name_asc") {
      return nameA.localeCompare(nameB, opts.lang);
    }
    if (opts.sortOrder === "req_asc") {
      return (a.reqLevel || 0) - (b.reqLevel || 0) || nameA.localeCompare(nameB, opts.lang);
    }
    // 기본값(req_desc): 엔드게임 고티어 베이스 우선, 동일 레벨이면 고정 옵션이 있는 베이스 우선
    const lvlDiff = (b.reqLevel || 0) - (a.reqLevel || 0);
    if (lvlDiff !== 0) return lvlDiff;
    const impDiff =
      ((b.implicits?.length ?? 0) + (b.grantedSkills?.length ?? 0) > 0 ? 1 : 0) -
      ((a.implicits?.length ?? 0) + (a.grantedSkills?.length ?? 0) > 0 ? 1 : 0);
    if (impDiff !== 0) return impDiff;
    return nameA.localeCompare(nameB, opts.lang);
  });
  return sorted;
}
