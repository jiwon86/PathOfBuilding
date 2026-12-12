import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  RotateCcw,
  Search,
  Wrench,
  X,
} from "lucide-react";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import type { GameId } from "../types";
import { affixesPath, readAffixes, useDbResource } from "./data";
import { ResourceError } from "./DbNotice";
import { dbPath } from "./route";
import type { DbAffixFamily, DbAffixItemType, DbAffixPool, DbAffixTier } from "./types";

interface Props {
  game: GameId;
  params: URLSearchParams;
  navigate: (url: string, replace?: boolean) => void;
}

const SLOT_GROUP_ORDER = [
  "body",
  "helmet",
  "gloves",
  "boots",
  "offhand",
  "amulet",
  "ring",
  "belt",
  "weapon",
  "jewel",
  "flask",
  "charm",
  "other",
] as const;

const EQUIPMENT_GROUPS: ReadonlyArray<{
  key: string;
  ko: string;
  en: string;
  slots: readonly string[];
}> = [
  { key: "armour", ko: "방어구", en: "Armour", slots: ["body", "helmet", "gloves", "boots"] },
  { key: "jewellery", ko: "장신구", en: "Jewellery", slots: ["ring", "amulet", "belt"] },
  { key: "offhand", ko: "보조장비", en: "Off-hand", slots: ["offhand"] },
  { key: "weapon", ko: "무기", en: "Weapons", slots: ["weapon"] },
  { key: "consumable", ko: "주얼·플라스크·부적", en: "Jewel / Flask / Charm", slots: ["jewel", "flask", "charm", "other"] },
];

const ITEM_TYPE_KO: Record<string, string> = {
  "Body Armour": "갑옷",
  Helmet: "투구",
  Gloves: "장갑",
  Boots: "장화",
  Shield: "방패",
  Focus: "집중구",
  Buckler: "버클러",
  Quiver: "화살통",
  Ring: "반지",
  Amulet: "목걸이",
  Belt: "허리띠",
  Bow: "활",
  Crossbow: "석궁",
  Wand: "마법봉",
  Staff: "지팡이",
  Quarterstaff: "육척봉",
  Warstaff: "전투 지팡이",
  Sceptre: "셉터",
  Spear: "창",
  Flail: "도리깨",
  Talisman: "탈리스만",
  Dagger: "단검",
  Claw: "클로",
  "One Hand Axe": "한손 도끼",
  "One Handed Axe": "한손 도끼",
  "Two Hand Axe": "양손 도끼",
  "Two Handed Axe": "양손 도끼",
  "One Hand Mace": "한손 철퇴",
  "One Handed Mace": "한손 철퇴",
  "Two Hand Mace": "양손 철퇴",
  "Two Handed Mace": "양손 철퇴",
  "One Hand Sword": "한손 검",
  "One Handed Sword": "한손 검",
  "Thrusting One Handed Sword": "찌르기 검",
  "Two Hand Sword": "양손 검",
  "Two Handed Sword": "양손 검",
  Jewel: "주얼",
  Flask: "플라스크",
  Charm: "부적",
};

const DEFENCE_LABELS: Record<string, [string, string]> = {
  ar: ["방어도 (STR)", "Armour (STR)"],
  ev: ["회피 (DEX)", "Evasion (DEX)"],
  es: ["에너지 보호막 (INT)", "Energy Shield (INT)"],
  ar_ev: ["방어도/회피", "AR / EV"],
  ar_es: ["방어도/보호막", "AR / ES"],
  ev_es: ["회피/보호막", "EV / ES"],
  ar_ev_es: ["방어도/회피/보호막", "AR / EV / ES"],
  ward: ["수호 (Ward)", "Ward"],
  ruby: ["루비 (힘)", "Ruby (STR)"],
  emerald: ["에메랄드 (민첩)", "Emerald (DEX)"],
  sapphire: ["사파이어 (지능)", "Sapphire (INT)"],
};

const POOL_LABELS: Record<DbAffixPool, [string, string]> = {
  item: ["기본 (Explicit)", "Explicit"],
  desecrated: ["심연 모독 (Desecrated)", "Desecrated"],
  jewel: ["주얼", "Jewel"],
  flask: ["플라스크", "Flask"],
  charm: ["부적", "Charm"],
};

const FEATURED_TAGS: ReadonlyArray<{ key: string; ko: string; en: string }> = [
  { key: "life", ko: "생명력", en: "Life" },
  { key: "mana", ko: "마나", en: "Mana" },
  { key: "defences", ko: "방어", en: "Defences" },
  { key: "resistance", ko: "저항", en: "Resistance" },
  { key: "attribute", ko: "속성", en: "Attribute" },
  { key: "damage", ko: "피해", en: "Damage" },
  { key: "attack", ko: "공격", en: "Attack" },
  { key: "caster", ko: "시전", en: "Caster" },
  { key: "speed", ko: "속도", en: "Speed" },
  { key: "critical", ko: "치명타", en: "Critical" },
  { key: "physical", ko: "물리", en: "Physical" },
  { key: "elemental", ko: "원소", en: "Elemental" },
  { key: "fire", ko: "화염", en: "Fire" },
  { key: "cold", ko: "냉기", en: "Cold" },
  { key: "lightning", ko: "번개", en: "Lightning" },
  { key: "chaos", ko: "카오스", en: "Chaos" },
  { key: "minion", ko: "소환수", en: "Minion" },
  { key: "ailment", ko: "상태이상", en: "Ailment" },
  { key: "gem", ko: "젬 레벨", en: "Gem" },
  { key: "block", ko: "막기", en: "Block" },
];

const TAG_KO_MAP: Record<string, string> = Object.fromEntries(
  FEATURED_TAGS.map((item) => [item.key, item.ko]),
);

const ILVL_PRESETS = [0, 50, 65, 75, 81, 82, 84, 86] as const;

interface ResolvedTier {
  tier: DbAffixTier;
  rank: number;
  weight: number;
  statsDisplay: string[];
  statsEn: string[];
}

interface ResolvedFamily {
  family: DbAffixFamily;
  tiers: ResolvedTier[];
  totalWeight: number;
  maxLevel: number;
  headline: string;
  headlineEn: string;
  searchText: string;
}

function tierWeights(family: DbAffixFamily, tier: DbAffixTier): Record<string, number> {
  return tier.weights ?? family.weights;
}

function tierDefences(family: DbAffixFamily, tier: DbAffixTier): string[] | undefined {
  if (tier.defences !== undefined) {
    return tier.defences.length > 0 ? tier.defences : undefined;
  }
  return family.defences && family.defences.length > 0 ? family.defences : undefined;
}

export function DbAffixesView({ game, params, navigate }: Props) {
  const { t, isKo } = useI18n();
  const { packs, translateStatLine } = useGameI18n();
  const resource = useDbResource(affixesPath(game), (signal) => readAffixes(game, signal));
  const data = resource.data;

  const rawItemType = params.get("itemType") ?? "";
  const selectedType = useMemo(() => {
    if (!data || data.itemTypes.length === 0) return "";
    if (rawItemType === "__all__") return "__all__";
    if (rawItemType && data.itemTypes.some((it) => it.type === rawItemType)) {
      return rawItemType;
    }
    if (data.itemTypes.some((it) => it.type === "Body Armour")) return "Body Armour";
    return data.itemTypes[0].type;
  }, [data, rawItemType]);

  const activeTypeMeta: DbAffixItemType | undefined = useMemo(
    () => data?.itemTypes.find((it) => it.type === selectedType),
    [data, selectedType],
  );

  const selectedDef = useMemo(() => {
    const def = params.get("def") ?? "";
    if (!def || !activeTypeMeta?.defences.includes(def)) return "";
    return def;
  }, [params, activeTypeMeta]);

  const selectedPool = params.get("pool") ?? "";
  const selectedSide = params.get("side") ?? ""; // "" | "Prefix" | "Suffix"
  const selectedTag = params.get("tag") ?? "";
  const ilvlRaw = Number.parseInt(params.get("ilvl") ?? "0", 10);
  const maxIlvl = Number.isFinite(ilvlRaw) && ilvlRaw > 0 ? Math.min(100, ilvlRaw) : 0;
  const q = params.get("q") ?? "";

  const [draft, setDraft] = useState(q);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const composing = useRef(false);
  useEffect(() => {
    if (!composing.current) setDraft(q);
  }, [q]);

  const updateParam = useCallback(
    (updates: Record<string, string>) => {
      const next = new URLSearchParams(params);
      for (const [k, v] of Object.entries(updates)) {
        if (v) next.set(k, v);
        else next.delete(k);
      }
      navigate(dbPath(game, "affixes", undefined, next), true);
    },
    [game, navigate, params],
  );

  const resetFilters = () => {
    const next = new URLSearchParams();
    if (selectedType && selectedType !== "Body Armour") {
      next.set("itemType", selectedType);
    }
    navigate(dbPath(game, "affixes", undefined, next), true);
  };

  const formatTypeLabel = useCallback(
    (itemType: string) => (isKo ? ITEM_TYPE_KO[itemType] ?? itemType : itemType),
    [isKo],
  );

  // 한국어 번역 헬퍼 (PoB 2줄 줄바꿈 스탯은 합쳐서 공식 사전 매칭 우선 시도)
  const translateStats = useCallback(
    (stats: string[]): string[] => {
      if (!isKo) return stats;
      if (stats.length > 1) {
        const joined = stats.join(" ");
        const merged = translateStatLine(game, joined);
        if (merged.origin === "official") {
          return [merged.text];
        }
      }
      return stats.map((line) => translateStatLine(game, line).text);
    },
    [game, isKo, translateStatLine],
  );

  // 장비 슬롯 그룹별 정리
  const groupedItemTypes = useMemo(() => {
    if (!data) return [];
    const slotOrderIndex = (slot: string) => {
      const idx = SLOT_GROUP_ORDER.indexOf(slot as (typeof SLOT_GROUP_ORDER)[number]);
      return idx === -1 ? 99 : idx;
    };
    return EQUIPMENT_GROUPS.map((grp) => {
      const items = data.itemTypes
        .filter((it) => grp.slots.includes(it.slotGroup))
        .sort((a, b) => {
          const sa = slotOrderIndex(a.slotGroup);
          const sb = slotOrderIndex(b.slotGroup);
          if (sa !== sb) return sa - sb;
          return formatTypeLabel(a.type).localeCompare(formatTypeLabel(b.type), isKo ? "ko" : "en");
        });
      return { ...grp, items };
    }).filter((grp) => grp.items.length > 0);
  }, [data, formatTypeLabel, isKo]);

  // 현재 장비 유형에서 사용 가능한 풀 목록(예: PoE2 방어구 -> 기본 + 심연 모독)
  const availablePools = useMemo(() => {
    if (!data) return [];
    const set = new Set<DbAffixPool>();
    for (const fam of data.families) {
      if (selectedType === "__all__") {
        set.add(fam.pool);
        continue;
      }
      const matchesType = fam.tiers.some((tier) => (tierWeights(fam, tier)[selectedType] ?? 0) > 0);
      if (matchesType) set.add(fam.pool);
    }
    return data.pools.filter((p) => set.has(p));
  }, [data, selectedType]);

  // 필터·ilvl·검색 적용 후 접두/접미 가족 목록과 가중치 합계 계산
  const computed = useMemo(() => {
    // packs[game] 참조를 명시해 한국어 사전 로드 직후 즉시 재계산되도록 한다.
    const _packLoaded = Boolean(packs[game]);
    void _packLoaded;
    if (!data) {
      return {
        prefixes: [] as ResolvedFamily[],
        suffixes: [] as ResolvedFamily[],
        prefixWeightSum: 0,
        suffixWeightSum: 0,
        hasRealWeights: false,
        availableTags: new Set<string>(),
        totalTiers: 0,
      };
    }

    const tokens = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const prefixes: ResolvedFamily[] = [];
    const suffixes: ResolvedFamily[] = [];
    const availableTags = new Set<string>();
    let maxWeightSeen = 0;
    let totalTiers = 0;

    for (const family of data.families) {
      if (selectedPool && family.pool !== selectedPool) continue;
      if (selectedSide && family.type !== selectedSide) continue;

      const matchingTiers: Array<{ tier: DbAffixTier; weight: number }> = [];
      for (const tier of family.tiers) {
        if (maxIlvl > 0 && tier.level > maxIlvl) continue;
        const weights = tierWeights(family, tier);
        let weight = 0;
        if (selectedType === "__all__") {
          for (const w of Object.values(weights)) {
            if (w > weight) weight = w;
          }
        } else {
          weight = weights[selectedType] ?? 0;
        }
        if (weight <= 0) continue;

        if (selectedDef && selectedType !== "__all__") {
          const defs = tierDefences(family, tier);
          if (defs && !defs.includes(selectedDef)) continue;
        }
        matchingTiers.push({ tier, weight });
      }
      if (matchingTiers.length === 0) continue;

      for (const tag of family.tags) availableTags.add(tag);
      if (selectedTag && !family.tags.includes(selectedTag)) continue;

      const resolvedTiers: ResolvedTier[] = matchingTiers.map(({ tier, weight }, idx) => {
        if (weight > maxWeightSeen) maxWeightSeen = weight;
        return {
          tier,
          rank: idx + 1,
          weight,
          statsDisplay: translateStats(tier.stats),
          statsEn: tier.stats,
        };
      });

      const top = resolvedTiers[0];
      const headline = top.statsDisplay.join(" / ");
      const headlineEn = top.statsEn.join(" / ");
      const searchParts = [
        family.group,
        ...family.tags,
        ...family.tags.map((tg) => TAG_KO_MAP[tg] ?? ""),
        ...resolvedTiers.flatMap((rt) => [rt.tier.affix, ...rt.statsDisplay, ...rt.statsEn]),
      ];
      const searchText = searchParts.join(" ").toLowerCase();
      if (tokens.length > 0 && !tokens.every((tok) => searchText.includes(tok))) {
        continue;
      }

      const famWeight = resolvedTiers.reduce((acc, rt) => acc + rt.weight, 0);
      totalTiers += resolvedTiers.length;
      const entry: ResolvedFamily = {
        family,
        tiers: resolvedTiers,
        totalWeight: famWeight,
        maxLevel: top.tier.level,
        headline,
        headlineEn,
        searchText,
      };
      if (family.type === "Prefix") prefixes.push(entry);
      else suffixes.push(entry);
    }

    const prefixWeightSum = prefixes.reduce((acc, f) => acc + f.totalWeight, 0);
    const suffixWeightSum = suffixes.reduce((acc, f) => acc + f.totalWeight, 0);
    return {
      prefixes,
      suffixes,
      prefixWeightSum,
      suffixWeightSum,
      hasRealWeights: maxWeightSeen > 1,
      availableTags,
      totalTiers,
    };
  }, [
    data,
    game,
    maxIlvl,
    packs,
    q,
    selectedDef,
    selectedPool,
    selectedSide,
    selectedTag,
    selectedType,
    translateStats,
  ]);

  const allVisibleFamilies = useMemo(
    () => [...computed.prefixes, ...computed.suffixes],
    [computed.prefixes, computed.suffixes],
  );
  const allExpanded =
    allVisibleFamilies.length > 0 &&
    allVisibleFamilies.every((f) => expanded[f.family.id]);

  const toggleExpandAll = () => {
    if (allExpanded) {
      setExpanded({});
      return;
    }
    const next: Record<string, boolean> = {};
    for (const f of allVisibleFamilies) next[f.family.id] = true;
    setExpanded(next);
  };

  const toggleFamily = (fid: string) => {
    setExpanded((prev) => ({ ...prev, [fid]: !prev[fid] }));
  };

  const hasActiveFilters = Boolean(selectedDef || selectedPool || selectedSide || selectedTag || maxIlvl > 0 || q);

  if (resource.error != null) {
    return (
      <section className="db-affixes-view" aria-label={t("어픽스 DB", "Affixes DB")}>
        <ResourceError cause={resource.error} retry={resource.retry} />
      </section>
    );
  }

  if (resource.loading || !data) {
    return (
      <section className="db-affixes-view" aria-label={t("어픽스 DB", "Affixes DB")}>
        <div className="db-notice">
          {t("어픽스 크래프팅 데이터를 불러오는 중...", "Loading affix crafting data...")}
        </div>
      </section>
    );
  }

  const renderColumn = (
    side: "Prefix" | "Suffix",
    list: ResolvedFamily[],
    weightSum: number,
  ) => {
    const title = side === "Prefix" ? t("접두어 (Prefix)", "Prefixes") : t("접미어 (Suffix)", "Suffixes");
    return (
      <div className={`db-affix-col is-${side.toLowerCase()}`}>
        <div className="db-affix-col-head">
          <div className="db-affix-col-title">
            <span className={`db-affix-badge is-${side.toLowerCase()}`}>
              {side === "Prefix" ? t("접두", "P") : t("접미", "S")}
            </span>
            <h3>{title}</h3>
            <span className="db-affix-count">
              {t(`${list.length}그룹`, `${list.length} groups`)}
            </span>
          </div>
          {computed.hasRealWeights && weightSum > 0 && (
            <span className="db-affix-weight-sum">
              {t(`총 가중치 ${weightSum.toLocaleString()}`, `Total weight ${weightSum.toLocaleString()}`)}
            </span>
          )}
        </div>

        {list.length === 0 ? (
          <div className="db-affix-empty">
            {t("조건에 맞는 어픽스가 없습니다.", "No matching affixes for current filters.")}
          </div>
        ) : (
          <div className="db-affix-list">
            {list.map((item) => {
              const isOpen = Boolean(expanded[item.family.id]);
              const familyPct =
                computed.hasRealWeights && weightSum > 0
                  ? (item.totalWeight / weightSum) * 100
                  : null;
              return (
                <article
                  key={item.family.id}
                  className={`db-affix-card ${isOpen ? "is-open" : ""} ${
                    item.family.pool === "desecrated" ? "is-desecrated" : ""
                  }`}
                >
                  <button
                    type="button"
                    className="db-affix-row"
                    aria-expanded={isOpen}
                    onClick={() => toggleFamily(item.family.id)}
                  >
                    <span className="db-affix-chevron" aria-hidden="true">
                      {isOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                    </span>
                    <div className="db-affix-main">
                      <div className="db-affix-headline">{item.headline}</div>
                      {isKo && item.headlineEn !== item.headline && (
                        <div className="db-affix-sub">{item.headlineEn}</div>
                      )}
                      <div className="db-affix-tags">
                        {item.family.pool === "desecrated" && (
                          <span className="db-affix-pill is-desecrated">
                            {t("심연 모독", "Desecrated")}
                          </span>
                        )}
                        {item.family.tags.slice(0, 5).map((tag) => (
                          <span key={tag} className="db-affix-pill">
                            {isKo ? TAG_KO_MAP[tag] ?? tag : tag}
                          </span>
                        ))}
                      </div>
                    </div>
                    <div className="db-affix-stats-col">
                      <span className="db-affix-tier-badge">
                        {item.tiers.length === 1
                          ? "T1"
                          : `T1–T${item.tiers.length}`}
                      </span>
                      <span className="db-affix-ilvl">ilvl {item.maxLevel}</span>
                      {familyPct !== null && (
                        <span className="db-affix-chance">
                          {familyPct >= 10
                            ? `${familyPct.toFixed(1)}%`
                            : `${familyPct.toFixed(2)}%`}
                        </span>
                      )}
                    </div>
                  </button>

                  {isOpen && (
                    <div className="db-affix-tiers">
                      <table className="db-affix-table">
                        <thead>
                          <tr>
                            <th style={{ width: 46 }}>{t("티어", "Tier")}</th>
                            <th style={{ width: 54 }}>ilvl</th>
                            <th>{t("옵션 수치", "Mod Stat")}</th>
                            <th style={{ width: 136 }}>{t("어픽스명", "Affix")}</th>
                            <th style={{ width: 88, textAlign: "right" }}>
                              {computed.hasRealWeights ? t("가중치", "Weight") : t("출처", "Pool")}
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {item.tiers.map((rt) => {
                            const tierPct =
                              computed.hasRealWeights && weightSum > 0
                                ? (rt.weight / weightSum) * 100
                                : null;
                            const defs = tierDefences(item.family, rt.tier);
                            return (
                              <tr
                                key={rt.tier.id}
                                className={rt.rank === 1 ? "is-t1" : undefined}
                              >
                                <td className="is-tier">T{rt.rank}</td>
                                <td className="is-ilvl">{rt.tier.level}</td>
                                <td className="is-stat">
                                  <div>{rt.statsDisplay.join(" / ")}</div>
                                  {isKo &&
                                    rt.statsEn.join(" / ") !== rt.statsDisplay.join(" / ") && (
                                      <div className="is-stat-en">{rt.statsEn.join(" / ")}</div>
                                    )}
                                  {defs && defs.length > 0 && selectedType !== "__all__" && (
                                    <div className="is-stat-def">
                                      {defs
                                        .map((d) => (DEFENCE_LABELS[d]?.[isKo ? 0 : 1] ?? d))
                                        .join(" · ")}
                                    </div>
                                  )}
                                </td>
                                <td className="is-name">{rt.tier.affix || "—"}</td>
                                <td className="is-weight">
                                  {computed.hasRealWeights ? (
                                    <>
                                      <span>{rt.weight.toLocaleString()}</span>
                                      {tierPct !== null && (
                                        <small>
                                          {tierPct >= 1
                                            ? `${tierPct.toFixed(1)}%`
                                            : `${tierPct.toFixed(2)}%`}
                                        </small>
                                      )}
                                    </>
                                  ) : (
                                    <span className="is-pool-tag">
                                      {POOL_LABELS[item.family.pool]?.[isKo ? 0 : 1] ??
                                        item.family.pool}
                                    </span>
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        )}
      </div>
    );
  };

  return (
    <section className="db-affixes-view" aria-label={t("어픽스 크래프팅 DB", "Affixes Crafting DB")}>
      {/* 상단 요약 및 장비 베이스 선택기 */}
      <div className="db-affixes-top">
        <div className="db-affixes-heading">
          <div className="db-affixes-title">
            <Wrench size={18} aria-hidden="true" />
            <h2>
              {game === "poe2" ? "PoE 2" : "PoE 1"}{" "}
              {t("어픽스 · 크래프팅 DB", "Affixes & Crafting DB")}
            </h2>
            <span className="db-affixes-meta">
              {t(
                `${allVisibleFamilies.length.toLocaleString()}그룹 · ${computed.totalTiers.toLocaleString()}티어`,
                `${allVisibleFamilies.length.toLocaleString()} groups · ${computed.totalTiers.toLocaleString()} tiers`,
              )}
              {data.pobVersion ? ` · PoB ${data.pobVersion}` : ""}
            </span>
          </div>
          <div className="db-affixes-top-actions">
            {!computed.hasRealWeights && game === "poe2" && (
              <span className="db-affixes-note">
                {t(
                  "PoE 2 출현 가능 여부 기준 (실제 가중치는 GGPK 파일럿 연동 예정)",
                  "PoE 2 spawnability table (live weights pending GGPK sync)",
                )}
              </span>
            )}
            <button
              type="button"
              className="db-affix-tool-btn"
              onClick={toggleExpandAll}
              disabled={allVisibleFamilies.length === 0}
            >
              {allExpanded ? <ChevronsDownUp size={14} /> : <ChevronsUpDown size={14} />}
              <span>{allExpanded ? t("모두 접기", "Collapse all") : t("전체 펼치기", "Expand all")}</span>
            </button>
          </div>
        </div>

        {/* 장비 베이스 유형 칩 그룹 */}
        <div className="db-affixes-types" role="region" aria-label={t("장비 유형 선택", "Select equipment type")}>
          <div className="db-affix-type-group">
            <span className="db-affix-group-label">{t("보기", "Scope")}</span>
            <div className="db-affix-chip-row">
              <button
                type="button"
                className={`db-affix-chip ${selectedType === "__all__" ? "is-active" : ""}`}
                onClick={() => updateParam({ itemType: "__all__", def: "", pool: "" })}
              >
                {t("전체 장비", "All Types")}
              </button>
            </div>
          </div>
          {groupedItemTypes.map((grp) => (
            <div key={grp.key} className="db-affix-type-group">
              <span className="db-affix-group-label">{isKo ? grp.ko : grp.en}</span>
              <div className="db-affix-chip-row">
                {grp.items.map((it) => (
                  <button
                    key={it.type}
                    type="button"
                    className={`db-affix-chip ${selectedType === it.type ? "is-active" : ""}`}
                    onClick={() =>
                      updateParam({
                        itemType: it.type,
                        def: "",
                        pool: "",
                      })
                    }
                  >
                    {formatTypeLabel(it.type)}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>

        {/* 필터 툴바: 검색 + 방어 세부유형 + 풀 + ilvl + 접두/접미 */}
        <div className="db-affixes-controls">
          <div className="db-affix-search">
            <Search size={15} aria-hidden="true" />
            <input
              type="search"
              value={draft}
              placeholder={t(
                "옵션 · 어픽스명 · 태그 검색 (예: 최대 생명력, 공격 속도, +레벨, Spirit)",
                "Search stats, affix names, or tags (e.g. maximum Life, Attack Speed)",
              )}
              onCompositionStart={() => {
                composing.current = true;
              }}
              onCompositionEnd={(e) => {
                composing.current = false;
                const val = e.currentTarget.value;
                setDraft(val);
                updateParam({ q: val.trim() });
              }}
              onChange={(e) => {
                const val = e.target.value;
                setDraft(val);
                if (!composing.current) updateParam({ q: val.trim() });
              }}
            />
            {draft && (
              <button
                type="button"
                className="db-affix-clear-btn"
                aria-label={t("검색어 지우기", "Clear search")}
                onClick={() => {
                  setDraft("");
                  updateParam({ q: "" });
                }}
              >
                <X size={14} />
              </button>
            )}
          </div>

          {/* 방어/주얼 세부 베이스 필터 */}
          {activeTypeMeta && activeTypeMeta.defences.length > 1 && (
            <label className="db-affix-control">
              <span>{selectedType === "Jewel" ? t("주얼 유형", "Jewel") : t("방어 베이스", "Defence")}</span>
              <select
                value={selectedDef}
                onChange={(e) => updateParam({ def: e.target.value })}
              >
                <option value="">{t("전체", "All")}</option>
                {activeTypeMeta.defences.map((code) => (
                  <option key={code} value={code}>
                    {DEFENCE_LABELS[code]?.[isKo ? 0 : 1] ?? code}
                  </option>
                ))}
              </select>
            </label>
          )}

          {/* 풀 필터 (기본 / 심연 모독 등 2개 이상일 때) */}
          {availablePools.length > 1 && (
            <label className="db-affix-control">
              <span>{t("모드 풀", "Pool")}</span>
              <select
                value={selectedPool}
                onChange={(e) => updateParam({ pool: e.target.value })}
              >
                <option value="">{t("전체", "All")}</option>
                {availablePools.map((p) => (
                  <option key={p} value={p}>
                    {POOL_LABELS[p]?.[isKo ? 0 : 1] ?? p}
                  </option>
                ))}
              </select>
            </label>
          )}

          {/* 아이템 레벨(ilvl) 필터 */}
          <label className="db-affix-control">
            <span>ilvl ≤</span>
            <select
              value={maxIlvl ? String(maxIlvl) : ""}
              onChange={(e) => updateParam({ ilvl: e.target.value })}
            >
              {ILVL_PRESETS.map((lv) => (
                <option key={lv} value={lv ? String(lv) : ""}>
                  {lv === 0 ? t("제한 없음", "Any") : String(lv)}
                </option>
              ))}
            </select>
          </label>

          {/* 접두 / 접미 전환 */}
          <div className="db-affix-side-toggle" role="group" aria-label={t("접두/접미 필터", "Prefix/Suffix filter")}>
            {(
              [
                ["", t("접두+접미", "Both")],
                ["Prefix", t("접두어", "Prefix")],
                ["Suffix", t("접미어", "Suffix")],
              ] as const
            ).map(([val, label]) => (
              <button
                key={val || "both"}
                type="button"
                aria-pressed={selectedSide === val}
                onClick={() => updateParam({ side: val })}
              >
                {label}
              </button>
            ))}
          </div>

          {hasActiveFilters && (
            <button type="button" className="db-affix-tool-btn" onClick={resetFilters}>
              <RotateCcw size={13} />
              <span>{t("초기화", "Reset")}</span>
            </button>
          )}
        </div>

        {/* 모드 태그 칩 필터 */}
        <div className="db-affix-tag-bar" role="group" aria-label={t("모드 태그 필터", "Mod tag filter")}>
          <button
            type="button"
            className={`db-affix-tag-chip ${!selectedTag ? "is-active" : ""}`}
            onClick={() => updateParam({ tag: "" })}
          >
            {t("전체 태그", "All tags")}
          </button>
          {FEATURED_TAGS.filter((ft) => computed.availableTags.has(ft.key)).map((ft) => (
            <button
              key={ft.key}
              type="button"
              className={`db-affix-tag-chip ${selectedTag === ft.key ? "is-active" : ""}`}
              onClick={() => updateParam({ tag: selectedTag === ft.key ? "" : ft.key })}
            >
              {isKo ? ft.ko : ft.en}
            </button>
          ))}
        </div>
      </div>

      {/* 본문: 접두어 / 접미어 2열 크래프팅 보드 */}
      <div className={`db-affixes-board ${selectedSide ? "is-single" : ""}`}>
        {(!selectedSide || selectedSide === "Prefix") &&
          renderColumn("Prefix", computed.prefixes, computed.prefixWeightSum)}
        {(!selectedSide || selectedSide === "Suffix") &&
          renderColumn("Suffix", computed.suffixes, computed.suffixWeightSum)}
      </div>
    </section>
  );
}
