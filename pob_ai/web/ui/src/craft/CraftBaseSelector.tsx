// 크래프팅 시뮬레이터 1단계: 시각적 베이스 선선택 화면 (부위·세부 유형·방어 계열·iLvl 프리셋·고정옵션 검색 지원).
import React, { useMemo, useState } from "react";
import {
  ArrowLeft,
  ChevronRight,
  ClipboardPaste,
  Hammer,
  Layers,
  Search,
  Shield,
  X,
} from "lucide-react";
import { equipmentSlotLabel } from "../equipmentSlots";
import type { LocaleId } from "../locales/registry";
import type { BuildState, GameId } from "../types";
import {
  BASE_SLOT_GROUP_TABS,
  DEFENCE_ATTRIBUTE_FILTERS,
  filterAndSortCraftBases,
  localizedItemClass,
  previewBaseImplicitLines,
  type BaseSortOrder,
} from "./craftBaseCatalog";
import type { CraftBaseDef } from "./types";
import { CraftWeightPolicyBadge } from "./CraftWeightPolicyBadge";

const ARMOUR_SLOT_GROUPS = new Set(["body", "helmet", "gloves", "boots"]);
const ILVL_PRESETS = [65, 75, 80, 82, 84] as const;
const PAGE_SIZE = 72;

export interface CraftBaseSelectorProps {
  game: GameId;
  lang: LocaleId;
  bases: readonly CraftBaseDef[];
  weightModel: "binary_equal" | "client_exact";
  initialIlvl: number;
  selectedBaseId?: string | null;
  hasActiveWorkbench: boolean;
  activeWorkbenchLabel?: string;
  craftableEquippedSlots: BuildState["slots"];
  importingSlot: boolean;
  hasActiveBuild: boolean;
  onSelectBase: (base: CraftBaseDef, itemLevel: number) => void;
  onSelectEquippedSlot: (slotName: string) => void;
  onOpenPasteModal: () => void;
  onReturnToWorkbench?: () => void;
  onReturnToBuild?: () => void;
}

export const CraftBaseSelector: React.FC<CraftBaseSelectorProps> = ({
  game,
  lang,
  bases,
  weightModel,
  initialIlvl,
  selectedBaseId,
  hasActiveWorkbench,
  activeWorkbenchLabel,
  craftableEquippedSlots,
  importingSlot,
  hasActiveBuild,
  onSelectBase,
  onSelectEquippedSlot,
  onOpenPasteModal,
  onReturnToWorkbench,
  onReturnToBuild,
}) => {
  const isKo = lang === "ko";
  const t = (ko: string, en: string, ja?: string) => {
    if (lang === "ja") return ja ?? en;
    return isKo ? ko : en;
  };

  const [slotGroup, setSlotGroup] = useState<string>("all");
  const [itemClass, setItemClass] = useState<string>("all");
  const [defenceFilter, setDefenceFilter] = useState<string>("all");
  const [search, setSearch] = useState<string>("");
  const [sortOrder, setSortOrder] = useState<BaseSortOrder>("req_desc");
  const [chosenIlvl, setChosenIlvl] = useState<number>(() =>
    Math.max(1, Math.min(100, initialIlvl || 82)),
  );
  const [visibleLimit, setVisibleLimit] = useState<number>(PAGE_SIZE);

  // 1차 부위별 베이스 개수 집계
  const countsBySlotGroup = useMemo(() => {
    const map: Record<string, number> = { all: bases.length };
    for (const b of bases) {
      map[b.slotGroup] = (map[b.slotGroup] ?? 0) + 1;
    }
    return map;
  }, [bases]);

  // 선택된 부위의 2차 세부 유형(itemClass) 목록 (2종 이상일 때만 칩 표시)
  const subClasses = useMemo(() => {
    if (slotGroup === "all") return [];
    const counts = new Map<string, number>();
    for (const b of bases) {
      if (b.slotGroup !== slotGroup) continue;
      counts.set(b.itemClass, (counts.get(b.itemClass) ?? 0) + 1);
    }
    if (counts.size <= 1) return [];
    return [...counts.entries()].sort((a, b) => b[1] - a[1]);
  }, [bases, slotGroup]);

  // 방어구(갑옷·투구·장갑·장화) 또는 방패 선택 시 2차 방어 계열(힘/민첩/지능) 칩 표시
  const availableDefenceFilters = useMemo(() => {
    const showDefence =
      ARMOUR_SLOT_GROUPS.has(slotGroup) || (slotGroup === "offhand" && itemClass === "Shield");
    if (!showDefence) return [];
    const scoped = bases.filter(
      (b) => b.slotGroup === slotGroup && (itemClass === "all" || b.itemClass === itemClass),
    );
    return DEFENCE_ATTRIBUTE_FILTERS.filter(
      (df) => df.id === "all" || scoped.some((b) => b.tags.includes(df.tag)),
    );
  }, [bases, slotGroup, itemClass]);

  const filteredBases = useMemo(
    () =>
      filterAndSortCraftBases(bases, {
        slotGroup,
        itemClass,
        defenceFilter,
        query: search,
        sortOrder,
        lang,
      }),
    [bases, slotGroup, itemClass, defenceFilter, search, sortOrder, lang],
  );

  // 현재 탭에서 검색 결과가 0건이고 전체 탭에는 일치 결과가 있을 때 빠른 전환 안내
  const allTabMatchCount = useMemo(() => {
    if (!search.trim() || (slotGroup === "all" && itemClass === "all" && defenceFilter === "all")) {
      return 0;
    }
    if (filteredBases.length > 0) return 0;
    return filterAndSortCraftBases(bases, {
      slotGroup: "all",
      itemClass: "all",
      defenceFilter: "all",
      query: search,
      sortOrder,
      lang,
    }).length;
  }, [bases, search, slotGroup, itemClass, defenceFilter, filteredBases.length, sortOrder, lang]);

  const handleSelectSlotGroup = (next: string) => {
    setSlotGroup(next);
    setItemClass("all");
    setDefenceFilter("all");
    setVisibleLimit(PAGE_SIZE);
  };

  const pasteLabel =
    game === "poe2"
      ? t("아이템 붙여넣기 (Ctrl+C)", "Paste Item (Ctrl+C)", "アイテム貼付 (Ctrl+C)")
      : t("아이템 붙여넣기 (Ctrl+Alt+C)", "Paste Item (Ctrl+Alt+C)", "アイテム貼付 (Ctrl+Alt+C)");

  return (
    <main className="craft-sim-page">
      {/* 상단 커맨드 바 & 단계 표시 */}
      <header className="craft-sim-topbar">
        <div className="craft-sim-topbar-left">
          {hasActiveWorkbench && onReturnToWorkbench ? (
            <button type="button" className="craft-sim-btn" onClick={onReturnToWorkbench}>
              <ArrowLeft size={14} />
              <span>
                {activeWorkbenchLabel
                  ? t(`작업대로 돌아가기 (${activeWorkbenchLabel})`, `Back to Bench (${activeWorkbenchLabel})`)
                  : t("작업대로 돌아가기", "Back to Bench")}
              </span>
            </button>
          ) : (
            hasActiveBuild &&
            onReturnToBuild && (
              <button type="button" className="craft-sim-btn" onClick={onReturnToBuild}>
                <ArrowLeft size={14} />
                <span>{t("빌드 장비 탭으로", "Back to Build")}</span>
              </button>
            )
          )}
          <div className="craft-sim-title-group">
            <Hammer size={17} style={{ color: "var(--cs-gold)" }} />
            <h1>{t("크래프팅 매니저", "Crafting Manager", "クラフトマネージャー")}</h1>
            <CraftWeightPolicyBadge weightModel={weightModel} lang={lang} />
          </div>
        </div>

        <div className="craft-sim-topbar-right">
          <div className="craft-step-trail" aria-label={t("제작 진행 단계", "Crafting steps")}>
            <span className="craft-step-pill is-current">
              <strong>1</strong>
              <span>{t("베이스 선택", "Choose Base")}</span>
            </span>
            <ChevronRight size={13} style={{ color: "var(--cs-dim)" }} />
            <span className="craft-step-pill">
              <strong>2</strong>
              <span>{t("화폐 보관함 크래프팅", "Currency Stash Craft")}</span>
            </span>
          </div>
          <button type="button" className="craft-sim-btn is-gold" onClick={onOpenPasteModal}>
            <ClipboardPaste size={13} />
            <span>{pasteLabel}</span>
          </button>
        </div>
      </header>

      <div className="craft-picker-shell">
        {/* 활성 PoB 빌드가 열려 있으면 장착 장비를 1클릭으로 작업대에 복제하는 빠른 진입 바 표시 */}
        {craftableEquippedSlots.length > 0 && (
          <section
            className="craft-picker-equipped-strip"
            aria-label={t("내 빌드 장착 장비 바로 크래프팅", "Craft my equipped build gear")}
          >
            <div className="craft-picker-strip-head">
              <Layers size={14} style={{ color: "var(--cs-gold)" }} />
              <strong>{t("내 빌드 장착 장비 바로 크래프팅", "Craft My Equipped Build Gear")}</strong>
              <span>
                {t(
                  "클릭하면 현재 장착 중인 장비를 복제해 바로 크래프팅 작업대로 이동합니다",
                  "Click any equipped item to clone it directly onto the crafting bench",
                )}
              </span>
            </div>
            <div className="craft-picker-equipped-list">
              {craftableEquippedSlots.map((slot) => (
                <button
                  key={slot.name}
                  type="button"
                  className="craft-picker-equipped-chip"
                  disabled={importingSlot}
                  onClick={() => onSelectEquippedSlot(slot.name)}
                >
                  {slot.item?.iconUrl && <img src={slot.item.iconUrl} alt="" loading="lazy" />}
                  <span>
                    <small>{equipmentSlotLabel(slot.name, lang)}</small>
                    <strong>{slot.item?.name}</strong>
                  </span>
                </button>
              ))}
            </div>
          </section>
        )}

        {/* 검색 · 아이템 레벨 프리셋 · 정렬 컨트롤 바 */}
        <section className="craft-picker-controls" aria-label={t("베이스 검색 및 필터", "Base search and filters")}>
          <div className="craft-picker-search-row">
            <div className="craft-picker-search-box">
              <Search size={15} className="craft-picker-search-icon" />
              <input
                type="text"
                className="craft-picker-search-input"
                placeholder={t(
                  "베이스 이름, 무기 종류, 고정 옵션 검색 (예: 루비 반지, 황혼, 화염 저항, 쌍둥이 활)…",
                  "Search base name, item class, or implicit (e.g. Ruby Ring, Dusk, Bow, Fire Resistance)…",
                )}
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setVisibleLimit(PAGE_SIZE);
                }}
                autoFocus
              />
              {search && (
                <button
                  type="button"
                  className="craft-picker-search-clear"
                  aria-label={t("검색어 지우기", "Clear search")}
                  onClick={() => setSearch("")}
                >
                  <X size={14} />
                </button>
              )}
            </div>

            <div className="craft-picker-ilvl-bar">
              <span className="craft-picker-control-label">{t("아이템 iLvl", "Item iLvl", "アイテム iLvl")}</span>
              <div className="craft-picker-ilvl-presets">
                {ILVL_PRESETS.map((lvl) => (
                  <button
                    key={lvl}
                    type="button"
                    className={`craft-sim-btn ${chosenIlvl === lvl ? "is-active" : ""}`}
                    onClick={() => setChosenIlvl(lvl)}
                  >
                    {lvl}
                  </button>
                ))}
              </div>
              <input
                type="number"
                min={1}
                max={100}
                aria-label={t("시작 아이템 레벨 직접 입력", "Custom start item level")}
                className="craft-sim-num-input"
                value={chosenIlvl}
                onChange={(e) => {
                  const n = Number.parseInt(e.target.value, 10);
                  if (Number.isFinite(n)) setChosenIlvl(Math.max(1, Math.min(100, n)));
                }}
              />
            </div>

            <select
              className="craft-sim-select craft-picker-sort-select"
              aria-label={t("베이스 정렬 기준", "Base sort order")}
              value={sortOrder}
              onChange={(e) => setSortOrder(e.target.value as BaseSortOrder)}
            >
              <option value="req_desc">{t("요구 레벨 높은 순 (엔드게임 우선)", "Highest Req Lv first")}</option>
              <option value="req_asc">{t("요구 레벨 낮은 순", "Lowest Req Lv first")}</option>
              <option value="name_asc">{t("이름순", "Name A–Z")}</option>
            </select>
          </div>

          {/* 1차 부위 카테고리 탭 */}
          <div className="craft-picker-cat-tabs" role="tablist" aria-label={t("장비 부위 선택", "Item slot categories")}>
            {BASE_SLOT_GROUP_TABS.filter((tab) => tab.id === "all" || (countsBySlotGroup[tab.id] ?? 0) > 0).map(
              (tab) => {
                const active = slotGroup === tab.id;
                const label = lang === "ja" ? tab.ja : isKo ? tab.ko : tab.en;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    className={`craft-picker-cat-tab ${active ? "is-active" : ""}`}
                    onClick={() => handleSelectSlotGroup(tab.id)}
                  >
                    <span>{label}</span>
                    <small>{countsBySlotGroup[tab.id] ?? 0}</small>
                  </button>
                );
              },
            )}
          </div>

          {/* 2차 세부 유형 칩 (무기 18종 / 보조 장비 3종) */}
          {subClasses.length > 0 && (
            <div className="craft-picker-subchips" aria-label={t("세부 장비 유형 필터", "Item sub-class filter")}>
              <button
                type="button"
                className={`craft-picker-subchip ${itemClass === "all" ? "is-active" : ""}`}
                onClick={() => {
                  setItemClass("all");
                  setDefenceFilter("all");
                  setVisibleLimit(PAGE_SIZE);
                }}
              >
                {t("전체 유형", "All types")}
              </button>
              {subClasses.map(([cls, count]) => (
                <button
                  key={cls}
                  type="button"
                  className={`craft-picker-subchip ${itemClass === cls ? "is-active" : ""}`}
                  onClick={() => {
                    setItemClass(cls);
                    setDefenceFilter("all");
                    setVisibleLimit(PAGE_SIZE);
                  }}
                >
                  <span>{localizedItemClass(cls, lang)}</span>
                  <small>{count}</small>
                </button>
              ))}
            </div>
          )}

          {/* 2차 방어 계열 칩 (갑옷·투구·장갑·장화·방패) */}
          {availableDefenceFilters.length > 1 && (
            <div className="craft-picker-subchips" aria-label={t("방어 계열 필터", "Defence attribute filter")}>
              <Shield size={13} style={{ color: "var(--cs-dim)", flexShrink: 0 }} />
              {availableDefenceFilters.map((df) => (
                <button
                  key={df.id}
                  type="button"
                  className={`craft-picker-subchip ${defenceFilter === df.id ? "is-active" : ""}`}
                  onClick={() => {
                    setDefenceFilter(df.id);
                    setVisibleLimit(PAGE_SIZE);
                  }}
                >
                  {lang === "ja" ? df.ja : isKo ? df.ko : df.en}
                </button>
              ))}
            </div>
          )}
        </section>

        {/* 결과 요약 바 */}
        <div className="craft-picker-result-bar">
          <span>
            {t(
              `총 ${filteredBases.length.toLocaleString()}개 베이스 · 카드를 클릭하면 바로 화폐 보관함 크래프팅이 열립니다`,
              `${filteredBases.length.toLocaleString()} bases · Click any card to open the Currency Stash workbench`,
            )}
          </span>
          {allTabMatchCount > 0 && (
            <button
              type="button"
              className="craft-sim-btn is-gold"
              onClick={() => {
                setSlotGroup("all");
                setItemClass("all");
                setDefenceFilter("all");
              }}
            >
              {t(
                `전체 부위에서 ${allTabMatchCount}건 검색 결과 보기`,
                `Show ${allTabMatchCount} matches across all slots`,
              )}
            </button>
          )}
        </div>

        {/* 베이스 카드 그리드 */}
        {filteredBases.length === 0 ? (
          <div className="craft-picker-empty">
            <p>{t("조건에 맞는 베이스 아이템이 없습니다.", "No base items match your current filter.")}</p>
            <button
              type="button"
              className="craft-sim-btn"
              onClick={() => {
                setSearch("");
                setSlotGroup("all");
                setItemClass("all");
                setDefenceFilter("all");
              }}
            >
              {t("필터 초기화", "Reset Filters")}
            </button>
          </div>
        ) : (
          <>
            <div className="craft-picker-grid">
              {filteredBases.slice(0, visibleLimit).map((base) => {
                const primaryName =
                  (lang === "ja" ? base.nameJa : isKo ? base.nameKo : base.name) || base.name;
                const secondaryName = primaryName !== base.name ? base.name : null;
                const implicits = previewBaseImplicitLines(base, lang);
                const maxP = base.maxPrefixes?.RARE ?? 3;
                const maxS = base.maxSuffixes?.RARE ?? 3;
                const hasSpecialLimits =
                  base.allowedRarities.includes("RARE") &&
                  base.slotGroup !== "jewel" &&
                  (maxP !== 3 || maxS !== 3);
                const isSelected = selectedBaseId === base.id;

                return (
                  <button
                    key={base.id}
                    type="button"
                    className={`craft-base-card ${isSelected ? "is-selected" : ""}`}
                    onClick={() => onSelectBase(base, Math.max(base.reqLevel || 1, chosenIlvl))}
                  >
                    <div className="craft-base-card-top">
                      <div className="craft-base-card-art">
                        {base.iconUrl ? (
                          <img src={base.iconUrl} alt="" loading="lazy" />
                        ) : (
                          <Hammer size={22} style={{ color: "var(--cs-bronze)", opacity: 0.6 }} />
                        )}
                      </div>
                      <div className="craft-base-card-title">
                        <strong>{primaryName}</strong>
                        {secondaryName && <small>{secondaryName}</small>}
                        <div className="craft-base-card-badges">
                          <span className="craft-base-badge">{localizedItemClass(base.itemClass, lang)}</span>
                          <span className="craft-base-badge">Lv.{base.reqLevel || 1}</span>
                          {base.maxSockets > 0 && (
                            <span className="craft-base-badge is-socket">
                              {t(`홈 ${base.maxSockets}`, `${base.maxSockets}S`)}
                            </span>
                          )}
                          {hasSpecialLimits && (
                            <span className="craft-base-badge is-special">
                              {t(`접두 ${maxP} · 접미 ${maxS}`, `${maxP}P / ${maxS}S`)}
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                    {implicits.length > 0 && (
                      <div className="craft-base-card-implicits">
                        {implicits.slice(0, 2).map((line, idx) => (
                          <span key={idx}>{line}</span>
                        ))}
                      </div>
                    )}
                  </button>
                );
              })}
            </div>

            {filteredBases.length > visibleLimit && (
              <div className="craft-picker-more-row">
                <button
                  type="button"
                  className="craft-sim-btn is-gold"
                  onClick={() => setVisibleLimit((prev) => prev + PAGE_SIZE)}
                >
                  {t(
                    `베이스 더 보기 (${visibleLimit} / ${filteredBases.length})`,
                    `Load more bases (${visibleLimit} / ${filteredBases.length})`,
                  )}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </main>
  );
};

export default CraftBaseSelector;
