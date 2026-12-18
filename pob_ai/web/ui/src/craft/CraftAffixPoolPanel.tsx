// 크래프팅 매니저 '등장 가능 어픽스' 탭 — DB 어픽스 화면과 동일한 접두/접미 가족별 펼침 티어 테이블 UI.
import React, { Fragment, useMemo, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Pin,
  Search,
  Tag,
  X,
} from "lucide-react";
import { formatAffixTagLabel } from "../db/affixTags";
import type { LocaleId } from "../locales/registry";
import {
  buildCraftAffixFamilies,
  formatCraftWarpingTagLabel,
  type CraftAffixPoolFamily,
} from "./craftAffixPool";
import type { CompiledCraftRules } from "./craftEngine";
import type { CraftAffixSide, CraftBaseDef, CraftModDef } from "./types";

// 옵션 문구 내 롤 범위·수치 강조용 정규식 (DB 어픽스 뷰와 동일 규격)
const STAT_NUM_RE =
  /([+-]?(?:\(\d+(?:\.\d+)?[-–~]\d+(?:\.\d+)?\)|\d+(?:\.\d+)?[-–~]\d+(?:\.\d+)?|\d+(?:\.\d+)?)%?)/g;

function renderHighlightedStat(text: string) {
  const parts = text.split(STAT_NUM_RE);
  if (parts.length <= 1) return text;
  return parts.map((part, idx) =>
    idx % 2 === 1 ? (
      <span key={idx} className="craft-pool-num">
        {part}
      </span>
    ) : (
      <Fragment key={idx}>{part}</Fragment>
    ),
  );
}

export interface CraftAffixPoolPanelProps {
  compiled: CompiledCraftRules;
  base: CraftBaseDef;
  itemLevel: number;
  candidateMods: readonly CraftModDef[];
  activeWarpingTags: readonly string[];
  currentModIds: ReadonlySet<string>;
  currentModGroups: ReadonlySet<string>;
  heldCutoffLabel?: string | null;
  targetGroups: readonly string[];
  onToggleTargetGroup: (group: string) => void;
  lang: LocaleId;
}

export const CraftAffixPoolPanel: React.FC<CraftAffixPoolPanelProps> = ({
  compiled,
  base,
  itemLevel,
  candidateMods,
  activeWarpingTags,
  currentModIds,
  currentModGroups,
  heldCutoffLabel,
  targetGroups,
  onToggleTargetGroup,
  lang,
}) => {
  const isKo = lang === "ko";
  const t = (ko: string, en: string, ja?: string) => {
    if (lang === "ja") return ja ?? en;
    return isKo ? ko : en;
  };

  const [query, setQuery] = useState("");
  const [side, setSide] = useState<"" | CraftAffixSide>("");
  const [selectedTag, setSelectedTag] = useState("");
  const [influenceOnly, setInfluenceOnly] = useState(false);
  const [showTags, setShowTags] = useState(false);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  const pool = useMemo(
    () =>
      buildCraftAffixFamilies({
        compiled,
        base,
        candidateMods,
        extraTags: activeWarpingTags,
        lang,
        currentModIds,
        currentModGroups,
        query,
        side,
        selectedTag,
        influenceOnly,
      }),
    [
      compiled,
      base,
      candidateMods,
      activeWarpingTags,
      lang,
      currentModIds,
      currentModGroups,
      query,
      side,
      selectedTag,
      influenceOnly,
    ],
  );

  const allExpanded =
    pool.allFamilies.length > 0 && pool.allFamilies.every((f) => Boolean(expanded[f.id]));

  const toggleAll = () => {
    if (allExpanded) {
      setExpanded({});
      return;
    }
    const next: Record<string, boolean> = {};
    for (const f of pool.allFamilies) next[f.id] = true;
    setExpanded(next);
  };

  const toggleFamily = (id: string) => {
    setExpanded((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const renderSection = (sectionSide: CraftAffixSide, list: CraftAffixPoolFamily[]) => {
    const isPrefix = sectionSide === "Prefix";
    const sectionTitle = isPrefix
      ? t("접두어 (Prefix)", "Prefixes")
      : t("접미어 (Suffix)", "Suffixes");

    return (
      <div className={`craft-pool-col is-${sectionSide.toLowerCase()}`}>
        <div className="craft-pool-col-head">
          <div className="craft-pool-col-title">
            <span className={`craft-affix-pill ${isPrefix ? "is-prefix" : "is-suffix"}`}>
              {isPrefix ? t("접두", "P") : t("접미", "S")}
            </span>
            <strong>{sectionTitle}</strong>
            <span className="craft-pool-count">
              {t(`${list.length}그룹`, `${list.length}`)}
            </span>
          </div>
          <div className="craft-pool-col-cols" aria-hidden="true">
            <span className="craft-pool-col-h-tier">{t("티어", "Tier")}</span>
            <span className="craft-pool-col-h-ilvl">ilvl</span>
            <span className="craft-pool-col-h-pin" />
          </div>
        </div>

        {list.length === 0 ? (
          <div className="craft-pool-empty">
            {t("조건에 맞는 등장 가능 어픽스가 없습니다.", "No matching rollable affixes.")}
          </div>
        ) : (
          <div className="craft-pool-list">
            {list.map((fam) => {
              const isOpen = Boolean(expanded[fam.id]);
              const isPinned = targetGroups.includes(fam.group);
              const pinDisabled = !isPinned && targetGroups.length >= 3;
              const tierLabel =
                fam.bestTier === fam.worstTier
                  ? `T${fam.bestTier}`
                  : `T${fam.bestTier}–T${fam.worstTier}`;
              const tierCapped = fam.bestTier > 1;
              const tierTitle = tierCapped
                ? t(
                    `현재 iLvl ${itemLevel} 기준 최고 T${fam.bestTier} (베이스 전체 T1–T${fam.baseTotalTiers})`,
                    `Best at iLvl ${itemLevel}: T${fam.bestTier} (base T1–T${fam.baseTotalTiers})`,
                  )
                : t(
                    `등장 가능 ${fam.tiers.length}개 티어 (베이스 전체 T1–T${fam.baseTotalTiers})`,
                    `${fam.tiers.length} rollable tiers (T1–T${fam.baseTotalTiers})`,
                  );

              return (
                <article
                  key={fam.id}
                  className={
                    "craft-pool-item" +
                    (isOpen ? " is-open" : "") +
                    (isPinned ? " is-pinned" : "") +
                    (fam.warpingTag ? " is-warping" : "")
                  }
                >
                  <div className="craft-pool-row-wrap">
                    <button
                      type="button"
                      className="craft-pool-row"
                      aria-expanded={isOpen}
                      onClick={() => toggleFamily(fam.id)}
                    >
                      <span className="craft-pool-chevron" aria-hidden="true">
                        {isOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                      </span>
                      <div className="craft-pool-main">
                        <span className="craft-pool-headline">
                          {renderHighlightedStat(fam.headline)}
                        </span>
                        {(fam.warpingTag || fam.isCurrentGroupOnItem) && (
                          <span className="craft-pool-inline-badges">
                            {fam.warpingTag && (
                              <span className="craft-affix-pill is-warping">
                                {formatCraftWarpingTagLabel(fam.warpingTag, isKo)}
                              </span>
                            )}
                            {fam.isCurrentGroupOnItem && (
                              <span className="craft-pool-owned-pill">
                                {t("보유 중", "On Item")}
                              </span>
                            )}
                          </span>
                        )}
                      </div>
                      <div className="craft-pool-meta-inline">
                        <span
                          className={`craft-pool-tier-badge ${tierCapped ? "is-capped" : ""}`}
                          title={tierTitle}
                        >
                          {tierLabel}
                        </span>
                        <span
                          className="craft-pool-ilvl"
                          title={t("표시된 최고 티어 요구 아이템 레벨", "Required iLvl for top shown tier")}
                        >
                          {fam.topLevel}
                        </span>
                      </div>
                    </button>
                    <button
                      type="button"
                      className={`craft-pool-pin-btn ${isPinned ? "is-active" : ""}`}
                      disabled={pinDisabled}
                      aria-pressed={isPinned}
                      title={
                        isPinned
                          ? t("목표 자동 굴림에서 제거", "Remove from Auto-Roll targets")
                          : pinDisabled
                            ? t("목표 옵션은 최대 3개까지 지정할 수 있습니다", "Up to 3 Auto-Roll targets")
                            : t("목표 자동 굴림 대상으로 추가", "Pin as Auto-Roll target")
                      }
                      onClick={() => onToggleTargetGroup(fam.group)}
                    >
                      {isPinned ? <Check size={12} /> : <Pin size={12} />}
                    </button>
                  </div>

                  {isOpen && (
                    <div className="craft-pool-tiers">
                      <div className="craft-pool-detail-meta">
                        {isKo && fam.headlineEn && fam.headlineEn !== fam.headline && (
                          <span className="craft-pool-detail-en">{fam.headlineEn}</span>
                        )}
                        <div className="craft-pool-detail-pills">
                          {fam.warpingTag && (
                            <span className="craft-affix-pill is-warping">
                              {t(
                                `${formatCraftWarpingTagLabel(fam.warpingTag, true)} 영향력`,
                                `${formatCraftWarpingTagLabel(fam.warpingTag, false)} Influence`,
                              )}
                            </span>
                          )}
                          {fam.tags.map((tg) => (
                            <span key={tg} className="craft-pool-tag-pill">
                              {formatAffixTagLabel(tg, isKo)}
                            </span>
                          ))}
                        </div>
                      </div>

                      <table className="craft-pool-table">
                        <thead>
                          <tr>
                            <th style={{ width: 46 }}>{t("티어", "Tier")}</th>
                            <th style={{ width: 42 }}>ilvl</th>
                            <th>{t("옵션 수치", "Mod Stat")}</th>
                            <th style={{ width: 96 }}>{t("어픽스명", "Affix")}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {fam.tiers.map((rt) => (
                            <tr
                              key={rt.mod.id}
                              className={
                                (rt.tier === 1 ? "is-t1" : "") +
                                (rt.isCurrentOnItem ? " is-owned" : "")
                              }
                            >
                              <td className="is-tier">
                                <span>T{rt.tier}</span>
                                {rt.isCurrentOnItem && (
                                  <small className="is-owned-mark">{t("현재", "Now")}</small>
                                )}
                              </td>
                              <td className="is-ilvl">{rt.level}</td>
                              <td className="is-stat">{renderHighlightedStat(rt.statText)}</td>
                              <td
                                className="is-name"
                                title={
                                  isKo && rt.affixNameEn && rt.affixNameEn !== rt.affixName
                                    ? rt.affixNameEn
                                    : undefined
                                }
                              >
                                {rt.affixName || "—"}
                              </td>
                            </tr>
                          ))}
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
    <div className="craft-pool-panel">
      {/* 장착된 영향력 룬 / 화폐 최소 레벨 컷오프 요약 바 */}
      {(pool.warpingFamilyCount > 0 || heldCutoffLabel) && (
        <div className="craft-pool-notice-row">
          {pool.warpingFamilyCount > 0 && (
            <button
              type="button"
              className={`craft-sim-btn craft-pool-warp-toggle ${influenceOnly ? "is-active" : ""}`}
              aria-pressed={influenceOnly}
              onClick={() => setInfluenceOnly((v) => !v)}
            >
              <span>
                {t(
                  `${activeWarpingTags.map((tg) => formatCraftWarpingTagLabel(tg, true)).join(" · ")} 영향력 어픽스 ${pool.warpingFamilyCount}그룹 개방`,
                  `${pool.warpingFamilyCount} ${activeWarpingTags.map((tg) => formatCraftWarpingTagLabel(tg, false)).join(" · ")} groups unlocked`,
                )}
              </span>
              <strong>{influenceOnly ? t("전체 보기", "Show All") : t("영향력만 보기", "Filter")}</strong>
            </button>
          )}
          {heldCutoffLabel && (
            <span className="craft-pool-cutoff-pill">{heldCutoffLabel}</span>
          )}
        </div>
      )}

      {/* DB 어픽스 화면 스타일 검색 · 접두/접미 토글 · 태그 · 전체 펼침 툴바 */}
      <div className="craft-pool-toolbar">
        <div className="craft-pool-search-wrap">
          <Search size={13} className="craft-pool-search-ico" aria-hidden="true" />
          <input
            type="text"
            className="craft-sim-select craft-pool-search-input"
            placeholder={t(
              "옵션 · 어픽스명(한/영) · 태그 검색…",
              "Search stats, affix names, or tags…",
            )}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          {query && (
            <button
              type="button"
              className="craft-pool-search-clear"
              aria-label={t("검색어 지우기", "Clear search")}
              onClick={() => setQuery("")}
            >
              <X size={12} />
            </button>
          )}
        </div>

        <div className="craft-pool-toolbar-controls">
          <div className="craft-pool-side-toggle" role="group" aria-label={t("접두/접미 필터", "Prefix/Suffix filter")}>
            {(
              [
                ["", t("전체", "All")],
                ["Prefix", t("접두", "Prefix")],
                ["Suffix", t("접미", "Suffix")],
              ] as const
            ).map(([val, label]) => (
              <button
                key={val || "all"}
                type="button"
                aria-pressed={side === val}
                onClick={() => setSide(val)}
              >
                {label}
              </button>
            ))}
          </div>

          {pool.availableFeaturedTags.length > 0 && (
            <button
              type="button"
              className={`craft-sim-btn craft-pool-tool-btn ${showTags || selectedTag ? "is-active" : ""}`}
              aria-expanded={showTags}
              onClick={() => setShowTags((v) => !v)}
            >
              <Tag size={12} />
              <span>
                {selectedTag
                  ? formatAffixTagLabel(selectedTag, isKo)
                  : t("태그", "Tags")}
              </span>
            </button>
          )}

          <button
            type="button"
            className="craft-sim-btn craft-pool-tool-btn"
            disabled={pool.allFamilies.length === 0}
            onClick={toggleAll}
            title={allExpanded ? t("모든 어픽스 티어 접기", "Collapse all tiers") : t("모든 어픽스 티어 펼치기", "Expand all tiers")}
          >
            {allExpanded ? <ChevronsDownUp size={13} /> : <ChevronsUpDown size={13} />}
            <span>{allExpanded ? t("모두 접기", "Collapse") : t("모두 펼침", "Expand")}</span>
          </button>
        </div>
      </div>

      {/* 접이식 태그 필터 칩 바 */}
      {showTags && pool.availableFeaturedTags.length > 0 && (
        <div className="craft-pool-tag-bar" role="group" aria-label={t("어픽스 태그 필터", "Affix tag filter")}>
          <button
            type="button"
            className={`craft-pool-tag-chip ${!selectedTag ? "is-active" : ""}`}
            onClick={() => setSelectedTag("")}
          >
            {t("전체 태그", "All tags")}
          </button>
          {pool.availableFeaturedTags.map((ft) => (
            <button
              key={ft.key}
              type="button"
              className={`craft-pool-tag-chip ${selectedTag === ft.key ? "is-active" : ""}`}
              onClick={() => setSelectedTag((prev) => (prev === ft.key ? "" : ft.key))}
            >
              {isKo ? ft.ko : ft.en}
            </button>
          ))}
        </div>
      )}

      {/* 접두어 / 접미어 DB 어픽스 스타일 목록 */}
      <div className="craft-pool-board">
        {(!side || side === "Prefix") && renderSection("Prefix", pool.prefixes)}
        {(!side || side === "Suffix") && renderSection("Suffix", pool.suffixes)}
      </div>
    </div>
  );
};

export default CraftAffixPoolPanel;
