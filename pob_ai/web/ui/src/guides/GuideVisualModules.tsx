// 가이드 열람 뷰어(/g/<id>) 본문 단조로움을 해소하는 스냅샷 자동 비주얼 모듈 세트
// - PoE 챕터 헤더 & 금색 필리그리 구분선 (GuideSectionHeader)
// - 이전 단계 → 현재 단계 장비 교체 비주얼 스트립 (StageGearDiffStrip)
// - Maxroll식 세로 스킬 링크 트리 (SkillLinkTreeModule)
// - 전직 주요 노드 · 핵심(Keystone) · 신규 패시브 배지 스트립 (AscendancyKeystoneStrip)
// - FAQ 답변 연동 스마트 시각 앵커 (FaqSummaryAnchor)

import { useMemo, useState, type ReactNode } from "react";
import { ArrowRight, Plus } from "lucide-react";
import { PoePassiveTooltip } from "../components/PoeTooltip";
import { PoeGuideScrollIcon } from "../components/PoeIcons";
import { equipmentSlotLabel } from "../equipmentSlots";
import { useI18n } from "../i18n";
import type { DbIndex } from "../db/types";
import type {
  GameId,
  GemEntry,
  TreeAssetManifest,
  TreeLayout,
  TreeLayoutNode,
} from "../types";
import {
  GuideEntityButton,
  GuideGemTooltip,
  GuideIcon,
  GuideSlotTooltip,
  mainGroupGem,
  stageNode,
  useGuideLanguage,
} from "./GuideEntity";
import {
  detectFaqVisualAnchor,
  diffStageGear,
  extractHighlightPassives,
  extractSkillLinkGroups,
  type ParsedRefToken,
} from "./guideVisualDiff";
import type { GuideFocusTarget, GuideStageSnapshot } from "./types";

function gemColorClass(color?: string): string {
  const c = (color || "").toLowerCase();
  if (c === "str" || c === "red") return "tone-str";
  if (c === "dex" || c === "green") return "tone-dex";
  if (c === "int" || c === "blue") return "tone-int";
  return "tone-white";
}

function rarityToneClass(rarity?: string): string {
  const r = (rarity || "").toLowerCase();
  if (r === "unique" || r === "relic") return "tone-unique";
  if (r === "rare") return "tone-rare";
  if (r === "magic") return "tone-magic";
  return "tone-normal";
}

/**
 * 게임 네이티브 챕터 헤더: 좌측 28px 실제 게임 아이콘 + 골드 영문 아이브로우 + 제목 + 우측으로 뻗는 금색 필리그리 선
 */
export function GuideSectionHeader({
  iconUrl,
  fallbackIcon,
  eyebrow,
  title,
  stageNum,
  rightSlot,
}: {
  iconUrl?: string | null;
  fallbackIcon?: ReactNode;
  eyebrow?: string;
  title: string;
  stageNum?: string;
  rightSlot?: ReactNode;
}) {
  return (
    <div className="gd-chapter-head">
      <div className="gd-chapter-head-main">
        {(iconUrl || fallbackIcon) && (
          <span className="gd-chapter-emblem" aria-hidden="true">
            {iconUrl ? (
              <img src={iconUrl} alt="" width={26} height={26} loading="lazy" decoding="async" />
            ) : (
              fallbackIcon
            )}
          </span>
        )}
        <div className="gd-chapter-title-stack">
          {eyebrow && <span className="gd-chapter-eyebrow">{eyebrow}</span>}
          <h2 className="gd-editorial-heading gd-chapter-title">
            {stageNum && <span className="gd-stage-num-tag">{stageNum}</span>}
            <span>{title}</span>
          </h2>
        </div>
        {rightSlot && <div className="gd-chapter-right">{rightSlot}</div>}
      </div>
      {/* 우측으로 뻗는 금색 필리그리 선 + 다이아몬드 소켓 장식 */}
      <div className="gd-chapter-filigree" aria-hidden="true">
        <span className="gd-filigree-line" />
        <svg className="gd-filigree-gem" width="14" height="10" viewBox="0 0 14 10" fill="none">
          <path d="M1 5L5.5 1.5L10 5L5.5 8.5L1 5Z" stroke="rgba(226, 192, 128, 0.72)" strokeWidth="1" fill="rgba(226, 192, 128, 0.16)" />
          <circle cx="5.5" cy="5" r="1.4" fill="#f2d694" />
          <circle cx="12.2" cy="5" r="1.2" fill="rgba(226, 192, 128, 0.55)" />
        </svg>
      </div>
    </div>
  );
}

/**
 * 이전 단계 대비 변경/신규 장착된 장비 슬롯을 `[이전 장비] → [현재 장비]` 비주얼 스트립으로 자동 렌더링
 * - 이전 장비는 호버 시 정통 PoE 툴팁만 표시(클릭 시 과거 단계로 의도치 않게 이탈하지 않음)
 * - 현재 장비는 호버 시 PoE 툴팁 + 클릭 시 좌측 PoB 장비 탭 해당 슬롯으로 포커스
 */
export function StageGearDiffStrip({
  game,
  stageId,
  activeSnapshot,
  previousSnapshot,
  previousStageTitle,
  onFocusEntity,
}: {
  game: GameId;
  stageId: string;
  activeSnapshot: GuideStageSnapshot | null;
  previousSnapshot: GuideStageSnapshot | null;
  previousStageTitle?: string;
  onFocusEntity: (target: GuideFocusTarget) => void;
}) {
  const { isKo, t } = useI18n();
  const { translateItemName } = useGuideLanguage(game);
  const [expanded, setExpanded] = useState(false);

  const changes = useMemo(
    () => diffStageGear(activeSnapshot, previousSnapshot),
    [activeSnapshot, previousSnapshot],
  );

  if (changes.length === 0) return null;
  const visibleChanges = expanded ? changes : changes.slice(0, 4);
  const hiddenCount = Math.max(0, changes.length - visibleChanges.length);

  return (
    <div className="gd-visual-module gd-gear-diff-module">
      <div className="gd-visual-module-head">
        <span className="gd-visual-module-label">
          {previousStageTitle
            ? t(`${previousStageTitle} 대비 장비 변경`, `Gear Changes vs ${previousStageTitle}`)
            : t("이전 단계 대비 장비 변경", "Gear Changes vs Previous Stage")}
        </span>
        <span className="gd-visual-module-count">
          {t(`${changes.length}부위`, `${changes.length} slots`)}
        </span>
      </div>

      <div className="gd-gear-diff-grid">
        {visibleChanges.map((ch) => {
          const slotLabel = equipmentSlotLabel(ch.slotName, isKo);
          const beforeItem = ch.beforeSlot?.item;
          const afterItem = ch.afterSlot.item!;
          const beforeLabel = beforeItem
            ? translateItemName(game, beforeItem.title || beforeItem.name).text
            : "";
          const afterLabel = translateItemName(game, afterItem.title || afterItem.name).text;
          const afterTone = rarityToneClass(afterItem.rarity);
          const beforeTone = rarityToneClass(beforeItem?.rarity);

          return (
            <div key={ch.slotName} className="gd-gear-diff-row">
              <div className="gd-gear-diff-arts">
                {ch.beforeSlot && beforeItem ? (
                  <GuideEntityButton
                    className={`gd-diff-art-box is-before ${beforeTone}`}
                    label={beforeLabel}
                    preview={<GuideSlotTooltip game={game} slot={ch.beforeSlot} />}
                  >
                    <GuideIcon icon={beforeItem.iconUrl} size={28} />
                  </GuideEntityButton>
                ) : (
                  <span
                    className="gd-diff-art-box is-empty"
                    title={t("이전 단계 미착용", "Empty in previous stage")}
                    aria-hidden="true"
                  >
                    <Plus size={14} />
                  </span>
                )}

                <ArrowRight size={13} className="gd-diff-arrow" aria-hidden="true" />

                <GuideEntityButton
                  className={`gd-diff-art-box is-after ${afterTone}`}
                  label={afterLabel}
                  preview={<GuideSlotTooltip game={game} slot={ch.afterSlot} />}
                  onActivate={() =>
                    onFocusEntity({ kind: "slot", stageId, slotName: ch.slotName })
                  }
                >
                  <GuideIcon icon={afterItem.iconUrl} size={34} />
                </GuideEntityButton>
              </div>

              <div className="gd-gear-diff-meta">
                <span className="gd-gear-diff-slot">
                  {slotLabel}
                  {ch.kind === "added" && (
                    <em className="gd-mini-new-tag">{t("신규", "NEW")}</em>
                  )}
                </span>
                <button
                  type="button"
                  className={`gd-gear-diff-name ${afterTone}`}
                  onClick={() =>
                    onFocusEntity({ kind: "slot", stageId, slotName: ch.slotName })
                  }
                  title={t("클릭해 좌측 장비 탭에서 보기", "Click to inspect in Items tab")}
                >
                  {afterLabel}
                </button>
                {beforeLabel && (
                  <span className="gd-gear-diff-from" title={beforeLabel}>
                    {t(`이전: ${beforeLabel}`, `From: ${beforeLabel}`)}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {hiddenCount > 0 && (
        <button
          type="button"
          className="gd-visual-more-btn"
          onClick={() => setExpanded(true)}
        >
          {t(`변경된 장비 ${hiddenCount}부위 더 보기`, `Show ${hiddenCount} more slot changes`)}
        </button>
      )}
    </div>
  );
}

/**
 * Maxroll식 세로 스킬 링크 트리: 주력·보조·전령 스킬 그룹을 456px 폭에 최적화해 ├ └ 연결선으로 시각화
 */
export function SkillLinkTreeModule({
  game,
  stageId,
  activeSnapshot,
  previousSnapshot,
  onFocusEntity,
}: {
  game: GameId;
  stageId: string;
  activeSnapshot: GuideStageSnapshot | null;
  previousSnapshot: GuideStageSnapshot | null;
  onFocusEntity: (target: GuideFocusTarget) => void;
}) {
  const { t } = useI18n();
  const { translateGem } = useGuideLanguage(game);

  const groups = useMemo(
    () => extractSkillLinkGroups(activeSnapshot, previousSnapshot, 4),
    [activeSnapshot, previousSnapshot],
  );

  if (groups.length === 0) return null;

  return (
    <div className="gd-visual-module gd-skill-tree-module">
      <div className="gd-visual-module-head">
        <span className="gd-visual-module-label">
          {t("현재 단계 스킬 링크 구성", "Active Stage Skill Links")}
        </span>
        <span className="gd-visual-module-count">
          {t(`${groups.length}개 스킬`, `${groups.length} setups`)}
        </span>
      </div>

      <div className="gd-skill-tree-grid">
        {groups.map((grp) => {
          const activeName = translateGem(game, grp.activeGem.name).text;
          const activeColor = gemColorClass(grp.activeGem.color);

          return (
            <div
              key={grp.groupIndex}
              className={`gd-skill-branch ${grp.isMain ? "is-main" : ""}`}
            >
              <GuideEntityButton
                className={`gd-skill-branch-root ${activeColor}`}
                label={activeName}
                preview={<GuideGemTooltip game={game} gem={grp.activeGem} />}
                onActivate={() =>
                  onFocusEntity({ kind: "skill", stageId, groupIndex: grp.groupIndex })
                }
              >
                <span className={`gd-skill-root-icon ${activeColor}`}>
                  <GuideIcon icon={grp.activeGem.iconUrl} size={26} />
                </span>
                <span className="gd-skill-root-text">
                  <span className="gd-skill-root-name-row">
                    <strong>{activeName}</strong>
                    {grp.isMain && (
                      <em className="gd-skill-role-tag is-main">{t("주력", "MAIN")}</em>
                    )}
                    {!grp.isMain && grp.isPersistent && (
                      <em className="gd-skill-role-tag is-buff">{t("상시", "BUFF")}</em>
                    )}
                  </span>
                  <small className="gd-skill-root-sub">
                    Lv.{grp.activeGem.level}
                    {grp.activeGem.quality > 0 ? ` · Q${grp.activeGem.quality}%` : ""}
                    {grp.supports.length > 0
                      ? ` · ${t(`보조 ${grp.supports.length}`, `${grp.supports.length} links`)}`
                      : ""}
                  </small>
                </span>
              </GuideEntityButton>

              {grp.supports.length > 0 && (
                <ul className="gd-skill-support-tree">
                  {grp.supports.map((item, idx) => {
                    const supName = translateGem(game, item.gem.name).text;
                    const supColor = gemColorClass(item.gem.color);
                    const isLast = idx === grp.supports.length - 1;
                    return (
                      <li key={`${grp.groupIndex}-${idx}-${item.gem.name}`} className={isLast ? "is-last" : ""}>
                        <GuideEntityButton
                          className={`gd-skill-support-btn ${supColor}`}
                          label={supName}
                          preview={<GuideGemTooltip game={game} gem={item.gem} />}
                          onActivate={() =>
                            onFocusEntity({ kind: "skill", stageId, groupIndex: grp.groupIndex })
                          }
                        >
                          <GuideIcon icon={item.gem.iconUrl} size={18} />
                          <span className="gd-skill-support-name">{supName}</span>
                          {item.isNew && (
                            <em className="gd-mini-new-tag">{t("NEW", "NEW")}</em>
                          )}
                        </GuideEntityButton>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

/**
 * 할당된 전직 주요 노드 · 핵심(Keystone) · 신규 주요(Notable) 패시브를 GGG 공식 스프라이트 원형 프레임으로 시각화
 */
export function AscendancyKeystoneStrip({
  game,
  activeSnapshot,
  previousSnapshot,
  treeLayout,
  assets,
  diffSummary,
  onFocusEntity,
}: {
  game: GameId;
  activeSnapshot: GuideStageSnapshot | null;
  previousSnapshot: GuideStageSnapshot | null;
  treeLayout: TreeLayout | null;
  assets?: TreeAssetManifest;
  diffSummary?: { added: number; refunded: number } | null;
  onFocusEntity: (target: GuideFocusTarget) => void;
}) {
  const { t } = useI18n();
  const { translateNode } = useGuideLanguage(game);

  const { ascendancyNodes, keystones, newNotables } = useMemo(
    () => extractHighlightPassives(activeSnapshot, previousSnapshot, treeLayout, 6),
    [activeSnapshot, previousSnapshot, treeLayout],
  );

  const hasAny =
    ascendancyNodes.length > 0 || keystones.length > 0 || newNotables.length > 0;
  if (!hasAny || !activeSnapshot) return null;

  const renderNodeBadge = (
    rawNode: TreeLayoutNode,
    category: "ascendancy" | "keystone" | "notable",
    isNew: boolean,
  ) => {
    const resolved = stageNode(rawNode, activeSnapshot);
    const modified = activeSnapshot.tree.modifiedNodes?.[rawNode.id];
    const variantChoice = activeSnapshot.tree.variantChoices?.[rawNode.id];
    const choice = variantChoice ?? activeSnapshot.tree.attributeChoices?.[rawNode.id];
    const displayNode: TreeLayoutNode = {
      ...resolved,
      name: modified?.name ?? choice?.name ?? resolved.name,
      stats: modified?.stats ?? choice?.stats ?? resolved.stats,
      icon: choice?.icon ?? resolved.icon,
      activeIcon: choice?.icon ?? resolved.activeIcon,
      inactiveIcon: choice?.icon ?? resolved.inactiveIcon,
      variantEffect: variantChoice?.effectId ?? resolved.variantEffect,
    };
    const label = translateNode(game, displayNode).name.text;
    const iconSize = category === "notable" ? 22 : 28;

    return (
      <GuideEntityButton
        key={rawNode.id}
        className={`gd-passive-medal is-${category}`}
        label={label}
        preview={
          <PoePassiveTooltip
            game={game}
            node={displayNode}
            assets={assets}
            lineDiffs={modified?.stats?.map((text) => ({ text }))}
          />
        }
        onActivate={() =>
          onFocusEntity({
            kind: "passive",
            nodeId: rawNode.id,
            treeVersion: activeSnapshot.treeVersion,
          })
        }
      >
        <span className={`gd-passive-medal-frame is-${category}`}>
          <GuideIcon node={displayNode} assets={assets} size={iconSize} />
        </span>
        <span className="gd-passive-medal-text">
          <span className="gd-passive-medal-name">{label}</span>
          {isNew && <em className="gd-mini-new-tag">{t("신규", "NEW")}</em>}
        </span>
      </GuideEntityButton>
    );
  };

  return (
    <div className="gd-visual-module gd-passive-showcase-module">
      <div className="gd-visual-module-head">
        <span className="gd-visual-module-label">
          {t("핵심 전직 · 키스톤 · 주요 패시브", "Ascendancy · Keystones · Highlights")}
        </span>
        {diffSummary && (diffSummary.added > 0 || diffSummary.refunded > 0) && (
          <span className="gd-visual-module-count gd-passive-delta-pill">
            <em className="is-add">+{diffSummary.added}</em>
            {diffSummary.refunded > 0 && (
              <em className="is-rem">−{diffSummary.refunded}</em>
            )}
          </span>
        )}
      </div>

      <div className="gd-passive-medal-list">
        {ascendancyNodes.map((item) => renderNodeBadge(item.node, "ascendancy", item.isNew))}
        {keystones.map((item) => renderNodeBadge(item.node, "keystone", item.isNew))}
        {newNotables.map((item) => renderNodeBadge(item.node, "notable", item.isNew))}
      </div>
    </div>
  );
}

/** 참조 토큰에서 이미 캐시된 DB 인덱스·스냅샷만으로 아이콘 URL/노드 정보를 0 API 호출로 해석 */
function resolveCachedTokenThumb(
  token: ParsedRefToken,
  ctx: {
    dbIndex?: DbIndex;
    activeSnapshot: GuideStageSnapshot | null;
    previousSnapshot: GuideStageSnapshot | null;
    snapshots?: Record<string, GuideStageSnapshot>;
    stages?: Array<{ stageId: string; snapshotId?: string | null }>;
    treeLayout?: TreeLayout | null;
  },
): { iconUrl?: string | null; node?: TreeLayoutNode; tone: string } | null {
  if (token.kind === "item") {
    const row = ctx.dbIndex?.items.find((e) => e.id === token.target);
    if (!row) return null;
    return {
      iconUrl: row.iconUrl,
      tone: row.kind === "unique" ? "tone-unique" : "tone-normal",
    };
  }
  if (token.kind === "gem") {
    const row = ctx.dbIndex?.gems.find((e) => e.id === token.target);
    if (!row) return null;
    return { iconUrl: row.iconUrl, tone: gemColorClass(row.color) };
  }
  if (token.kind === "socketable") {
    const row = ctx.dbIndex?.socketables.find((e) => e.id === token.target);
    if (!row) return null;
    return { iconUrl: row.iconUrl, tone: "tone-unique" };
  }
  if (token.kind === "passive") {
    const m = /^(\d+)/.exec(token.target);
    if (!m) return null;
    const nodeId = Number(m[1]);
    const node =
      ctx.activeSnapshot?.tree.dynamicNodes?.[nodeId] ??
      ctx.treeLayout?.nodes.find((n) => n.id === nodeId);
    if (!node) return null;
    return { node, tone: "tone-passive" };
  }
  if (token.kind === "slot" || token.kind === "skill") {
    const split = token.target.indexOf("/");
    if (split < 1) return null;
    const stId = token.target.slice(0, split);
    const key = token.target.slice(split + 1);
    const stageEntry = ctx.stages?.find((s) => s.stageId === stId);
    const snap =
      (stageEntry?.snapshotId ? ctx.snapshots?.[stageEntry.snapshotId] : undefined) ??
      ctx.activeSnapshot ??
      ctx.previousSnapshot;
    if (!snap) return null;
    if (token.kind === "slot") {
      const slot = snap.slots.find((s) => s.name === key);
      if (!slot?.item) return null;
      return { iconUrl: slot.item.iconUrl, tone: rarityToneClass(slot.item.rarity) };
    }
    const grp = snap.skills.groups.find((g) => g.index === Number(key));
    const gm: GemEntry | undefined = grp ? mainGroupGem(grp) : undefined;
    if (!gm) return null;
    return { iconUrl: gm.iconUrl, tone: gemColorClass(gm.color) };
  }
  return null;
}

/**
 * FAQ 질문 행 우측 스마트 앵커:
 * - 교체/비교 질문("A에서 B로")은 미니 [이전 → 이후] 페어 아이콘 표시
 * - 단일 참조 질문은 해당 아이콘 표시
 * - 일반 질문은 고딕 두루마리 엠블럼으로 시각 밸런스 유지
 */
export function FaqSummaryAnchor({
  answerText,
  dbIndex,
  activeSnapshot,
  previousSnapshot,
  snapshots,
  stages,
  treeLayout,
  assets,
}: {
  answerText: string;
  dbIndex?: DbIndex;
  activeSnapshot: GuideStageSnapshot | null;
  previousSnapshot: GuideStageSnapshot | null;
  snapshots?: Record<string, GuideStageSnapshot>;
  stages?: Array<{ stageId: string; snapshotId?: string | null }>;
  treeLayout?: TreeLayout | null;
  assets?: TreeAssetManifest;
}) {
  const anchor = useMemo(() => detectFaqVisualAnchor(answerText), [answerText]);
  const ctx = { dbIndex, activeSnapshot, previousSnapshot, snapshots, stages, treeLayout };

  if (anchor.kind === "pair") {
    const before = resolveCachedTokenThumb(anchor.before, ctx);
    const after = resolveCachedTokenThumb(anchor.after, ctx);
    if (before && after) {
      return (
        <span className="gd-faq-thumb-pair" aria-hidden="true">
          <span className={`gd-faq-thumb is-before ${before.tone}`}>
            <GuideIcon icon={before.iconUrl} node={before.node} assets={assets} size={18} />
          </span>
          <ArrowRight size={10} className="gd-faq-thumb-arrow" />
          <span className={`gd-faq-thumb is-after ${after.tone}`}>
            <GuideIcon icon={after.iconUrl} node={after.node} assets={assets} size={22} />
          </span>
        </span>
      );
    }
  }

  if (anchor.kind === "single") {
    const single = resolveCachedTokenThumb(anchor.token, ctx);
    if (single) {
      return (
        <span className={`gd-faq-thumb is-single ${single.tone}`} aria-hidden="true">
          <GuideIcon icon={single.iconUrl} node={single.node} assets={assets} size={22} />
        </span>
      );
    }
  }

  return (
    <span className="gd-faq-thumb is-emblem" aria-hidden="true">
      <PoeGuideScrollIcon size={15} />
    </span>
  );
}
