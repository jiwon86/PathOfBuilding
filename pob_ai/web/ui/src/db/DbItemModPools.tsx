// DB 아이템 상세 인스펙터의 랜덤 부여 옵션 풀(modPools) 조회 패널.
import { useMemo, useState } from "react";
import { ChevronDown, ChevronUp, Dices, Eye, Search, X } from "lucide-react";
import { useI18n } from "../i18n";
import { useGameI18n } from "../gameI18n";
import type { GameId } from "../types";
import {
  MOD_POOL_INITIAL_LIMIT,
  MOD_POOL_SEARCH_THRESHOLD,
  buildResolvedModPoolModel,
  filterModPoolEntries,
  paginateModPoolEntries,
  type ResolvedModPoolEntry,
} from "./modPoolsLogic";
import { facetLabel } from "./rows";
import type { DbItemModPoolGroup } from "./types";

interface Props {
  game: GameId;
  modPools?: DbItemModPoolGroup[];
  /** 현재 툴팁에 표시 중인 PoB variant 인덱스 (미리보기 강조용) */
  activeVariantIndex?: number;
  /** 클릭 시 툴팁을 해당 variant로 전환할 수 있는 경우 전달 */
  onSelectVariant?: (variantIndex: number) => void;
}

// 어픽스·친화도 옵션 배지용 공용 태그 사전 (사전·패싯에 없는 기본 속성 태그 보완)
const MOD_POOL_TAG_KO: Record<string, string> = {
  speed: "속도",
  resistance: "저항",
  resistances: "저항",
  ailment: "상태 이상",
  ailments: "상태 이상",
  elemental: "원소",
  bleed: "출혈",
  poison: "중독",
  ignite: "점화",
  chill: "냉각",
  freeze: "동결",
  shock: "감전",
  resource: "자원",
  life: "생명력",
  mana: "마나",
  spirit: "정신력",
  defence: "방어",
  defences: "방어",
  block: "막기",
  leech: "흡수",
  attribute: "능력치",
  attributes: "능력치",
  caster_damage: "시전 피해",
  chaos_damage: "카오스 피해",
  elemental_damage: "원소 피해",
  physical_damage: "물리 피해",
  dot_multi: "지속 피해 배율",
  damage_over_time: "지속 피해",
  energy_shield: "에너지 보호막",
  gem: "젬",
  flask: "플라스크",
  charm: "호신부",
  minion: "소환수",
  critical: "치명타",
};

const MOD_POOL_TAG_JA: Record<string, string> = {
  speed: "スピード",
  resistance: "耐性",
  resistances: "耐性",
  ailment: "状態異常",
  ailments: "状態異常",
  elemental: "元素",
  bleed: "出血",
  poison: "毒",
  ignite: "発火",
  chill: "冷却",
  freeze: "凍結",
  shock: "感電",
  resource: "リソース",
  life: "ライフ",
  mana: "マナ",
  spirit: "スピリット",
  defence: "防御",
  defences: "防御",
  block: "ブロック",
  leech: "リーチ",
  attribute: "能力値",
  attributes: "能力値",
  caster_damage: "キャスターダメージ",
  chaos_damage: "混沌ダメージ",
  elemental_damage: "元素ダメージ",
  physical_damage: "物理ダメージ",
  dot_multi: "継続ダメージ倍率",
  damage_over_time: "継続ダメージ",
  energy_shield: "エナジーシールド",
  gem: "ジェム",
  flask: "フラスコ",
  charm: "チャーム",
  minion: "ミニオン",
  critical: "クリティカル",
};

export function DbItemModPools({ game, modPools, activeVariantIndex, onSelectVariant }: Props) {
  const { tKey, lang, isKo } = useI18n();
  const { translateStatLine, translateNodeName, translateGem, translateClass, translateItemName } = useGameI18n();
  const effectiveLang = lang === "ja" && game !== "poe2" ? "en" : lang;
  const useStatTranslation = isKo || (lang === "ja" && game === "poe2");

  const [selectedGroup, setSelectedGroup] = useState<string>("all");
  const [query, setQuery] = useState("");
  const [includeLegacy, setIncludeLegacy] = useState(false);
  const [expanded, setExpanded] = useState(false);

  const translateEntityText = (raw: string): string => {
    const node = translateNodeName(game, raw);
    if (node.origin === "official") return node.text;
    const gem = translateGem(game, raw);
    if (gem.origin === "official") return gem.text;
    const cls = translateClass(game, raw);
    if (cls.origin === "official") return cls.text;
    const item = translateItemName(game, raw);
    if (item.origin === "official") return item.text;
    const stat = translateStatLine(game, raw);
    if (stat.origin === "official") return stat.text;
    return raw;
  };

  const formatTagLabel = (rawTag: string): string => {
    const clean = rawTag.replaceAll("_", " ").trim();
    if (!useStatTranslation) return clean;
    const key = rawTag.trim().toLowerCase().replace(/\s+/g, "_");
    const mapped = effectiveLang === "ja" ? MOD_POOL_TAG_JA[key] : MOD_POOL_TAG_KO[key];
    if (mapped) return mapped;
    const entity = translateEntityText(clean);
    if (entity !== clean) return entity;
    const facet = facetLabel("tag", rawTag, game, effectiveLang);
    return facet.toLowerCase() !== clean.toLowerCase() ? facet : clean;
  };

  const model = useMemo(
    () =>
      buildResolvedModPoolModel(
        modPools,
        effectiveLang,
        useStatTranslation ? (line) => translateStatLine(game, line).text : undefined,
        useStatTranslation
          ? (label) => {
              // PoB variant 라벨의 "(Class) Notable" 형태(예: Forbidden Flame/Flesh)를 분해해 공식 사전에 매핑한다.
              const parenMatch = label.match(/^\(([^)]+)\)\s+(.+)$/);
              if (parenMatch) {
                const left = translateEntityText(parenMatch[1]);
                const right = translateEntityText(parenMatch[2]);
                if (left !== parenMatch[1] || right !== parenMatch[2]) {
                  return `(${left}) ${right}`;
                }
              }
              return translateEntityText(label);
            }
          : undefined,
      ),
    [
      modPools,
      effectiveLang,
      useStatTranslation,
      translateStatLine,
      translateNodeName,
      translateGem,
      translateClass,
      translateItemName,
      game,
    ],
  );

  // 선택 중인 그룹이 현재 데이터에 없으면 자동으로 전체로 복귀한다.
  const activeGroupId =
    selectedGroup === "all" || model.groups.some((g) => g.id === selectedGroup)
      ? selectedGroup
      : "all";

  const visibleBaseTotal = includeLegacy ? model.totalCount : model.activeTotal;

  const filtered = useMemo(
    () =>
      filterModPoolEntries(model.entries, {
        groupId: activeGroupId,
        query,
        includeLegacy,
        lang: effectiveLang,
      }),
    [model.entries, activeGroupId, query, includeLegacy, effectiveLang],
  );

  const { visible, hiddenCount, isTruncated } = useMemo(
    () => paginateModPoolEntries(filtered, expanded, MOD_POOL_INITIAL_LIMIT),
    [filtered, expanded],
  );

  // 여러 그룹을 "전체" 탭으로 볼 때는 그룹 헤더로 묶어 친화도 등급·접두/접미 구분을 한눈에 보여준다.
  const groupedVisible = useMemo(() => {
    const sections: Array<{
      groupId: string;
      title: string;
      slotRange: string | null;
      totalInGroup: number;
      items: ResolvedModPoolEntry[];
    }> = [];
    const byId = new Map<string, (typeof sections)[number]>();
    const filteredCounts = new Map<string, number>();
    for (const item of filtered) {
      filteredCounts.set(item.groupId, (filteredCounts.get(item.groupId) ?? 0) + 1);
    }
    for (const item of visible) {
      let sec = byId.get(item.groupId);
      if (!sec) {
        sec = {
          groupId: item.groupId,
          title: item.groupTitle,
          slotRange: item.slotRange,
          totalInGroup: filteredCounts.get(item.groupId) ?? 0,
          items: [],
        };
        byId.set(item.groupId, sec);
        sections.push(sec);
      }
      sec.items.push(item);
    }
    return sections;
  }, [filtered, visible]);

  if (model.totalCount === 0) return null;

  const showSearch = model.totalCount >= MOD_POOL_SEARCH_THRESHOLD;
  const showTabs = model.groups.length > 1;
  const singleGroup = model.groups.length === 1 ? model.groups[0] : null;
  const isFiltered = Boolean(query.trim()) || activeGroupId !== "all";
  const countLabel = isFiltered
    ? tKey("db.modPools.countFiltered", "{shown} / {total}", {
        shown: filtered.length.toLocaleString(),
        total: visibleBaseTotal.toLocaleString(),
      })
    : tKey("db.modPools.countTotal", "{count} options", {
        count: visibleBaseTotal.toLocaleString(),
      });

  const handleGroupChange = (groupId: string) => {
    setSelectedGroup(groupId);
    setExpanded(false);
  };

  const handleQueryChange = (next: string) => {
    setQuery(next);
    setExpanded(false);
  };

  return (
    <section className="db-mod-pools" aria-label={tKey("db.modPools.aria", "Possible random modifiers")}>
      <header className="db-mod-pools-head">
        <div className="db-mod-pools-title-wrap">
          <Dices size={16} aria-hidden="true" className="db-mod-pools-icon" />
          <h3>{tKey("db.modPools.title", "Random modifier pool")}</h3>
          <span className="db-mod-pools-count">{countLabel}</span>
          {singleGroup?.slotRange && (
            <span className="db-mod-pools-slot-pill">
              {tKey("db.modPools.slots", "Rolls {range}", { range: singleGroup.slotRange })}
            </span>
          )}
        </div>
        {model.legacyTotal > 0 && (
          <div className="db-mod-pools-meta">
            <button
              type="button"
              className="db-mod-pools-legacy-toggle"
              aria-pressed={includeLegacy}
              onClick={() => {
                setIncludeLegacy((v) => !v);
                setExpanded(false);
              }}
            >
              {tKey("db.modPools.includeLegacy", "Include legacy (+{count})", {
                count: model.legacyTotal.toLocaleString(),
              })}
            </button>
          </div>
        )}
      </header>

      {showTabs && (
        <div className="db-mod-pools-tabs" role="tablist" aria-label={tKey("db.modPools.title", "Random modifier pool")}>
          <button
            type="button"
            role="tab"
            className="db-mod-pools-tab"
            aria-selected={activeGroupId === "all"}
            onClick={() => handleGroupChange("all")}
          >
            <span>{tKey("common.all", "All")}</span>
            <b>{visibleBaseTotal.toLocaleString()}</b>
          </button>
          {model.groups.map((group) => {
            const count = includeLegacy ? group.totalCount : group.activeCount;
            if (count === 0 && activeGroupId !== group.id) return null;
            return (
              <button
                key={group.id}
                type="button"
                role="tab"
                className="db-mod-pools-tab"
                aria-selected={activeGroupId === group.id}
                onClick={() => handleGroupChange(group.id)}
              >
                <span>{group.title}</span>
                {group.slotRange && <em className="db-mod-pools-tab-slot">{group.slotRange}</em>}
                <b>{count.toLocaleString()}</b>
              </button>
            );
          })}
        </div>
      )}

      {showSearch && (
        <div className="db-mod-pools-search-row">
          <label className="db-mod-pools-search">
            <Search size={14} aria-hidden="true" />
            <input
              type="search"
              value={query}
              aria-label={tKey("db.modPools.searchAria", "Search possible random modifiers")}
              placeholder={tKey("db.modPools.searchPlaceholder", "Search option names or effects (EN / KO)")}
              onChange={(e) => handleQueryChange(e.target.value)}
            />
            {query && (
              <button
                type="button"
                className="db-mod-pools-search-clear"
                aria-label={tKey("db.modPools.clearSearch", "Clear search")}
                onClick={() => handleQueryChange("")}
              >
                <X size={13} aria-hidden="true" />
              </button>
            )}
          </label>
        </div>
      )}

      {filtered.length === 0 ? (
        <div className="db-mod-pools-empty">
          <p>{tKey("db.modPools.empty", "No modifiers match your search.")}</p>
          {query && (
            <button type="button" onClick={() => handleQueryChange("")}>
              {tKey("db.modPools.resetSearch", "Reset search")}
            </button>
          )}
        </div>
      ) : (
        <div className="db-mod-pools-groups">
          {groupedVisible.map((section) => {
            const showGroupHeader =
              model.groups.length > 1 || (Boolean(section.title) && section.title !== "All");
            return (
              <div key={section.groupId} className="db-mod-pools-group">
                {showGroupHeader && (
                  <div className="db-mod-pools-group-head">
                    <h4>{section.title}</h4>
                    {section.slotRange && (
                      <span className="db-mod-pools-slot-pill">
                        {tKey("db.modPools.slots", "Rolls {range}", { range: section.slotRange })}
                      </span>
                    )}
                    <small>{section.totalInGroup.toLocaleString()}</small>
                  </div>
                )}
                <ul className="db-mod-pools-list">
                  {section.items.map((item) => {
                    const canPreview = item.variantIndex != null && Boolean(onSelectVariant);
                    const isPreviewing = canPreview && activeVariantIndex === item.variantIndex;
                    return (
                      <li
                        key={item.key}
                        className={
                          "db-mod-pool-item" +
                          (item.legacy ? " is-legacy" : "") +
                          (isPreviewing ? " is-active" : "")
                        }
                      >
                        {(item.showHeading || item.legacy || item.tags.length > 0 || canPreview) && (
                          <div className="db-mod-pool-item-head">
                            {item.showHeading && (
                              <span className="db-mod-pool-item-name">
                                <strong>{item.primaryLabel}</strong>
                                {item.secondaryLabel && <small>{item.secondaryLabel}</small>}
                              </span>
                            )}
                            <span className="db-mod-pool-item-badges">
                              {item.legacy && (
                                <span className="db-mod-pool-legacy-badge">
                                  {tKey("db.modPools.legacyBadge", "Legacy")}
                                </span>
                              )}
                              {item.tags.slice(0, 3).map((tag) => (
                                <span key={tag} className="db-mod-pool-tag">
                                  {formatTagLabel(tag)}
                                </span>
                              ))}
                              {canPreview && (
                                <button
                                  type="button"
                                  className={"db-mod-pool-preview-btn" + (isPreviewing ? " is-active" : "")}
                                  onClick={() => onSelectVariant?.(item.variantIndex!)}
                                >
                                  <Eye size={12} aria-hidden="true" />
                                  <span>
                                    {isPreviewing
                                      ? tKey("db.modPools.previewing", "Viewing")
                                      : tKey("db.modPools.preview", "Preview")}
                                  </span>
                                </button>
                              )}
                            </span>
                          </div>
                        )}
                        {item.lines.length > 0 && (
                          <div className="db-mod-pool-lines">
                            {item.lines.map((line, idx) => (
                              <p key={idx} title={line.en !== line.text ? line.en : undefined}>
                                {line.text}
                              </p>
                            ))}
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </div>
            );
          })}
        </div>
      )}

      {(isTruncated || (expanded && filtered.length > MOD_POOL_INITIAL_LIMIT)) && (
        <div className="db-mod-pools-footer">
          <button
            type="button"
            className="db-mod-pools-expand-btn"
            onClick={() => setExpanded((v) => !v)}
          >
            {isTruncated ? (
              <>
                <ChevronDown size={14} aria-hidden="true" />
                <span>
                  {tKey("db.modPools.showMore", "Show all remaining ({count})", {
                    count: hiddenCount.toLocaleString(),
                  })}
                </span>
              </>
            ) : (
              <>
                <ChevronUp size={14} aria-hidden="true" />
                <span>{tKey("db.modPools.collapse", "Show fewer")}</span>
              </>
            )}
          </button>
        </div>
      )}
    </section>
  );
}
