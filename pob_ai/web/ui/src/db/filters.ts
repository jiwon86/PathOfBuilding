import type { LocaleId } from "../locales/registry.ts";
import { normalizeJaSearchKey } from "../locales/ja/search.ts";
import type { GameId } from "../types";
import type { DbCategory } from "./types";
import type { DbListRow } from "./rows";

const slots = ["weapon","offhand","helmet","body","gloves","boots","amulet","ring","belt","flask","charm","jewel","other"];
const commonTags = ["attack","spell","projectile","melee","minion","fire","cold","lightning","chaos","physical","duration","meta","trigger","curse"];
const armourSlots = new Set(["helmet","body","gloves","boots","offhand"]);
export type FacetKey = "kind" | "slotGroup" | "type" | "defence" | "color" | "tag" | "ascendancy" | "material" | "changed";
const keys: FacetKey[] = ["kind","slotGroup","type","defence","color","tag","ascendancy","material","changed"];
export interface Facet { key: FacetKey; ko: string; en: string; ja?: string; options: string[]; select?: boolean }

export function facetTitle(facet: Facet, langOrIsKo: boolean | LocaleId): string {
  if (typeof langOrIsKo === "boolean") return langOrIsKo ? facet.ko : facet.en;
  if (langOrIsKo === "ko") return facet.ko;
  if (langOrIsKo === "ja") return facet.ja ?? facet.en;
  return facet.en;
}

function values(row: DbListRow, key: FacetKey): readonly string[] {
  switch (key) {
    case "kind": return row.groups.includes(row.kind) ? row.groups : [...row.groups,row.kind];
    case "slotGroup": return row.slots;
    case "tag": return row.tags;
    case "material": return row.materials;
    case "changed": return row.latest || row.legacy ? ["1"] : [];
    default: { const v = row[key]; return v ? [v] : []; }
  }
}
export function catalogueFacets(category: DbCategory, game: GameId, rows: DbListRow[], params: URLSearchParams): Facet[] {
  const all = (key: FacetKey, within = rows) => [...new Set(within.flatMap(row => [...values(row,key)]))].filter(Boolean).sort();
  const slot = params.get("slotGroup");
  if (category === "items") {
    const result: Facet[] = [{key:"kind",ko:"희귀도",en:"Rarity",ja:"レアリティ",options:["unique","base"]},
      {key:"slotGroup",ko:"부위",en:"Slot",ja:"部位",options:slots.filter(s=>s !== "other" || rows.some(r=>r.slots.includes(s)))}];
    if (slot || params.has("type")) result.push({key:"type",ko:"세부 유형",en:"Item type",ja:"詳細タイプ",options:all("type",rows.filter(r=>!slot || r.slots.includes(slot)))});
    if (armourSlots.has(slot ?? "") || params.has("defence")) result.push({key:"defence",ko:"방어 유형",en:"Defence",ja:"防御タイプ",options:["ar","ev","es","ar_ev","ar_es","ev_es","ar_ev_es","ward"]});
    return result;
  }
  if (category === "gems") return [
    {key:"kind",ko:"젬 종류",en:"Gem type",ja:"ジェム種類",options:["active","support",...(game === "poe2" ? ["lineage"] : ["vaal","awakened"])]},
    {key:"color",ko:"속성",en:"Attribute",ja:"属性",options:["str","dex","int","white"]},
    {key:"tag",ko:"태그",en:"Tags",ja:"タグ",options:commonTags}
  ];
  if (category === "passives") return [
    {key:"kind",ko:"패시브 유형",en:"Passive type",ja:"パッシブ種類",options:["Keystone","Notable","ascendancy","hidden","anoint","sinister"]},
    {key:"ascendancy",ko:"전직",en:"Ascendancy",ja:"アセンダンシー",options:all("ascendancy"),select:true},
    {key:"material",ko:"주입 재료",en:"Anoint material",ja:"アノイント素材",options:all("material"),select:true}
  ];
  const base: Facet[] = [{key:"kind",ko:"종류",en:"Type",ja:"種類",options:game === "poe1" ? ["unique-jewel","base-jewel"] : ["rune","soul_core","idol"]}];
  if (game === "poe2") base.push({key:"slotGroup",ko:"적용 부위",en:"Applies to",ja:"適用部位",options:all("slotGroup")});
  return base;
}
export function filterCatalogue(rows: DbListRow[], params: URLSearchParams, lang?: LocaleId) {
  const rawQuery = (params.get("q") ?? "").trim();
  const isJa = lang === "ja";
  // 일본어 UI에서는 전각 공백(　)을 포함해 토큰 분리 후 카타카나·히라가나·중점·전각 정규화 매칭을 적용한다.
  const rawWords = rawQuery ? rawQuery.split(isJa ? /[\s\u3000]+/ : /\s+/).filter(Boolean) : [];
  const words = rawWords.map((w) => ({
    lower: w.toLowerCase(),
    ja: isJa ? normalizeJaSearchKey(w) : "",
  }));
  const fullJaQuery = isJa && rawWords.length > 1 ? normalizeJaSearchKey(rawQuery) : "";
  const active = keys.filter(k => params.get(k));
  const matches = (r: DbListRow,k: FacetKey) => values(r,k).includes(params.get(k)!);
  const filtered: DbListRow[] = [];
  const counts = new Map<FacetKey,Map<string,number>>();
  for (const key of keys) counts.set(key,new Map());
  for (const row of rows) {
    if (words.length > 0) {
      const matched =
        isJa && row.jaSearchText !== undefined
          ? (Boolean(fullJaQuery) && row.jaSearchText.includes(fullJaQuery)) ||
            words.every((w) => (w.ja ? row.jaSearchText!.includes(w.ja) : row.jaSearchText!.includes(w.lower)))
          : words.every((w) => row.text.includes(w.lower));
      if (!matched) continue;
    }
    const miss = active.filter(k=>!matches(row,k));
    if (!miss.length) filtered.push(row);
    if (miss.length > 1) continue;
    for (const key of miss.length ? miss : keys) {
      const c = counts.get(key)!;
      c.set("",(c.get("") ?? 0)+1);
      for (const v of new Set(values(row,key))) c.set(v,(c.get(v) ?? 0)+1);
    }
  }
  return {filtered,counts};
}
export function sortCatalogue(rows: DbListRow[], order: string, langOrIsKo: boolean | LocaleId): DbListRow[] {
  if (!["name","level-asc","level-desc","change"].includes(order)) return rows;
  const uiLang: LocaleId = typeof langOrIsKo === "boolean" ? (langOrIsKo ? "ko" : "en") : langOrIsKo;
  const col = new Intl.Collator(uiLang === "ko" ? "ko" : uiLang === "ja" ? "ja" : "en", { numeric:true, sensitivity:"base" });
  const displayName = (r: DbListRow) =>
    (uiLang === "ja" ? r.localized : uiLang === "ko" ? r.ko : null) || r.name;
  const named = (a: DbListRow,b: DbListRow)=>col.compare(displayName(a),displayName(b));
  const rank = (r: DbListRow)=> r.latest ? 2 : r.legacy ? 1 : 0;
  return [...rows].sort((a,b)=>{
    if (order === "level-asc" || order === "level-desc") {
      if (a.level == null || b.level == null) return Number(a.level == null)-Number(b.level == null) || named(a,b);
      return (a.level-b.level)*(order==="level-desc"?-1:1) || named(a,b);
    }
    return (order==="change" ? rank(b)-rank(a) : 0) || named(a,b);
  });
}
