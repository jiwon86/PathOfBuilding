// PoE2 선택형 전직 노드(variantOptions) 및 PoE1 숙련(masteryEffects) 전용 공용 선택 패널.
// 데스크톱에서는 좌측 선택 목록 + 우측 실시간 상세·스킬 프리뷰의 2단 구성을 사용해 툴팁 겹침을 원천 차단하고,
// 모바일 시트(variant="mobile-list")에서는 인라인 스킬 탭 전환과 호환되는 카드 목록을 제공한다.

import React, { useEffect, useState } from "react";
import { X } from "lucide-react";
import { useGameI18n } from "../gameI18n";
import {
  ensureGrantedSkillsMap,
  normalizeSkillKey,
  parseGrantedSkillLine,
  peekGrantedSkillEntry,
  splitSharedVariantStats,
  type GrantedSkillLookupEntry,
  type ParsedGrantedSkill,
} from "../grantedSkillCatalog";
import { useI18n } from "../i18n";
import type { GameId, TreeLayoutNode } from "../types";
import {
  GrantedSkillChipModeProvider,
  GrantedSkillDetailCard,
} from "./GrantedSkillTooltipContext";
import { StatLineContent } from "./PassiveStatLine";

export interface PassiveChoicePanelProps {
  game: GameId;
  node: TreeLayoutNode;
  isAllocated: boolean;
  currentVariantId?: number;
  currentMasteryEffectId?: number;
  usedMasteryEffects?: ReadonlySet<number>;
  busy?: boolean;
  onSelectVariant: (effectId: number) => void;
  onSelectMastery: (effectId: number) => void;
  onRefund: () => void;
  onClose: () => void;
  variant?: "desktop" | "mobile-list";
}

interface ExtractedSkillRef {
  rawLine: string;
  parsed: ParsedGrantedSkill;
  entry: GrantedSkillLookupEntry | null;
}

export const PassiveChoicePanel: React.FC<PassiveChoicePanelProps> = ({
  game,
  node,
  isAllocated,
  currentVariantId,
  currentMasteryEffectId,
  usedMasteryEffects,
  busy = false,
  onSelectVariant,
  onSelectMastery,
  onRefund,
  onClose,
  variant = "desktop",
}) => {
  const { lang, isKo, t } = useI18n();
  const useLocalizedPack = isKo || (lang === "ja" && game === "poe2");
  const { translateGem, translateNode, translateNodeById, translateStatLine } = useGameI18n();
  const [, setSkillsReadyTick] = useState(0);

  useEffect(() => {
    let alive = true;
    void ensureGrantedSkillsMap(game).then(() => {
      if (alive) setSkillsReadyTick((v) => v + 1);
    });
    return () => {
      alive = false;
    };
  }, [game]);

  const variantOpts = node.variantOptions ?? [];
  const masteryOpts =
    game === "poe1" && node.type === "Mastery" ? (node.masteryEffects ?? []) : [];
  const isVariantMode = variantOpts.length > 0;
  const isMasteryMode = !isVariantMode && masteryOpts.length > 0;

  const defaultPreviewId = isVariantMode
    ? isAllocated &&
      currentVariantId != null &&
      variantOpts.some((opt) => opt.effectId === currentVariantId)
      ? currentVariantId
      : (variantOpts[0]?.effectId ?? null)
    : isMasteryMode
      ? isAllocated &&
        currentMasteryEffectId != null &&
        masteryOpts.some((eff) => eff.id === currentMasteryEffectId)
        ? currentMasteryEffectId
        : (masteryOpts.find((eff) => !usedMasteryEffects?.has(eff.id))?.id ??
          masteryOpts[0]?.id ??
          null)
      : null;

  const [previewId, setPreviewId] = useState<number | null>(defaultPreviewId);
  const [selectedSkillIdx, setSelectedSkillIdx] = useState(0);

  useEffect(() => {
    setPreviewId(defaultPreviewId);
    setSelectedSkillIdx(0);
  }, [node.id, defaultPreviewId]);

  useEffect(() => {
    setSelectedSkillIdx(0);
  }, [previewId]);

  if (!isVariantMode && !isMasteryMode) return null;

  const nodeTitle = useLocalizedPack ? translateNode(game, node).name.text : node.name;
  const { shared, uniqueByEffect } = isVariantMode
    ? splitSharedVariantStats(variantOpts)
    : { shared: [] as string[], uniqueByEffect: new Map<number, string[]>() };

  const nodeNameKey = normalizeSkillKey(node.name);
  const allSameName =
    variantOpts.length > 1 &&
    variantOpts.every((opt) => normalizeSkillKey(opt.name) === nodeNameKey);

  const getVariantLabel = (optId: number, optName: string, idx: number) =>
    allSameName
      ? `${t("선택지", "Option")} ${idx + 1}`
      : useLocalizedPack
        ? translateNodeById(game, optId, optName).text
        : optName;

  const renderTranslatedLine = (rawLine: string, key: React.Key, compact = false) => {
    const tr = useLocalizedPack ? translateStatLine(game, rawLine) : null;
    return (
      <div key={key} className="poe-choice-stat-item">
        <StatLineContent
          game={game}
          text={tr ? tr.text : rawLine}
          sourceEn={rawLine}
          useKo={isKo}
          origin={tr ? tr.origin : "en"}
          compact={compact}
        />
      </div>
    );
  };

  // 모바일 바텀 시트 전용 카드 리스트 (스킬 칩 탭 시 시트 내부에서 인라인 스킬 상세로 전환)
  if (variant === "mobile-list") {
    if (isVariantMode) {
      return (
        <>
          {shared.length > 0 && (
            <div className="poe-choice-shared">
              {shared.map((line, i) => renderTranslatedLine(line, `m-shared-${i}`, true))}
            </div>
          )}
          <div className="poe-attr-btn-list">
            {variantOpts.map((opt, idx) => {
              const isCurrent = isAllocated && currentVariantId === opt.effectId;
              const optLabel = getVariantLabel(opt.effectId, opt.name, idx);
              const optLines = uniqueByEffect.get(opt.effectId) ?? opt.stats;
              return (
                <div
                  key={opt.effectId}
                  className={`poe-choice-card ${isCurrent ? "is-current" : ""} ${busy ? "is-disabled" : ""}`}
                  onClick={() => {
                    if (!busy) onSelectVariant(opt.effectId);
                  }}
                >
                  <div className="poe-choice-btn-head">
                    <span>{optLabel}</span>
                    <span className={`poe-choice-badge ${isCurrent ? "" : "is-action"}`}>
                      {isCurrent ? t("선택됨", "Selected") : t("선택", "Pick")}
                    </span>
                  </div>
                  {optLines.length > 0 && (
                    <div className="poe-choice-btn-stats">
                      {optLines.map((ln, li) => renderTranslatedLine(ln, li, true))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
          {isAllocated && (
            <button
              type="button"
              disabled={busy}
              className="poe-attr-sub-btn danger"
              onClick={onRefund}
            >
              {t("노드 할당 해제", "Refund Node")}
            </button>
          )}
        </>
      );
    }

    return (
      <>
        <div className="poe-attr-btn-list">
          {masteryOpts.map((eff) => {
            const isCurrent = isAllocated && currentMasteryEffectId === eff.id;
            const isUsed = !isCurrent && Boolean(usedMasteryEffects?.has(eff.id));
            return (
              <button
                key={eff.id}
                type="button"
                disabled={busy || isUsed}
                className={`poe-choice-btn ${isCurrent ? "is-current" : ""}`}
                onClick={() => onSelectMastery(eff.id)}
              >
                {(isCurrent || isUsed) && (
                  <div className="poe-choice-btn-head">
                    <span className={`poe-choice-badge ${isUsed ? "is-used" : ""}`}>
                      {isCurrent
                        ? t("선택됨", "Selected")
                        : t("다른 숙련에서 사용 중", "Used elsewhere")}
                    </span>
                  </div>
                )}
                <div className="poe-choice-btn-stats">
                  {eff.stats.map((ln, idx) => (
                    <div key={idx}>{useLocalizedPack ? translateStatLine(game, ln).text : ln}</div>
                  ))}
                </div>
              </button>
            );
          })}
        </div>
        {isAllocated && (
          <button
            type="button"
            disabled={busy}
            className="poe-attr-sub-btn danger"
            onClick={onRefund}
          >
            {t("노드 할당 해제", "Refund Node")}
          </button>
        )}
      </>
    );
  }

  // 데스크톱 2단 일체형 선택·프리뷰 패널
  const previewVariantIndex = isVariantMode
    ? Math.max(
        0,
        variantOpts.findIndex((opt) => opt.effectId === previewId),
      )
    : 0;
  const previewVariantOpt = isVariantMode ? variantOpts[previewVariantIndex] : null;
  const previewMasteryOpt = isMasteryMode
    ? (masteryOpts.find((eff) => eff.id === previewId) ?? masteryOpts[0] ?? null)
    : null;

  const previewTitle = previewVariantOpt
    ? getVariantLabel(previewVariantOpt.effectId, previewVariantOpt.name, previewVariantIndex)
    : isKo
      ? t("숙련 효과 미리보기", "Mastery Preview")
      : "Mastery Preview";

  const previewIsCurrent = previewVariantOpt
    ? isAllocated && currentVariantId === previewVariantOpt.effectId
    : previewMasteryOpt
      ? isAllocated && currentMasteryEffectId === previewMasteryOpt.id
      : false;
  const previewIsUsedElsewhere = previewMasteryOpt
    ? !previewIsCurrent && Boolean(usedMasteryEffects?.has(previewMasteryOpt.id))
    : false;

  const previewRawLines = previewVariantOpt
    ? previewVariantOpt.stats
    : previewMasteryOpt
      ? previewMasteryOpt.stats
      : [];

  const extractedSkills: ExtractedSkillRef[] = [];
  const nonSkillLines: string[] = [];
  for (const ln of previewRawLines) {
    const parsed = parseGrantedSkillLine(ln);
    if (parsed) {
      extractedSkills.push({
        rawLine: ln,
        parsed,
        entry: peekGrantedSkillEntry(game, parsed.skillNameEn),
      });
    } else {
      nonSkillLines.push(ln);
    }
  }

  const activeSkillIdx = Math.min(selectedSkillIdx, Math.max(0, extractedSkills.length - 1));
  const activeSkill = extractedSkills[activeSkillIdx] ?? null;

  return (
    <div
      className="poe-choice-backdrop"
      onClick={(ev) => {
        ev.stopPropagation();
        onClose();
      }}
      onPointerDown={(ev) => ev.stopPropagation()}
      onMouseDown={(ev) => ev.stopPropagation()}
    >
      <div
        className="poe-choice-panel"
        role="dialog"
        aria-modal="true"
        aria-label={nodeTitle}
        onClick={(ev) => ev.stopPropagation()}
        onPointerDown={(ev) => ev.stopPropagation()}
        onMouseDown={(ev) => ev.stopPropagation()}
      >
        <div className="poe-choice-panel-head">
          <div className="poe-choice-panel-title-wrap">
            <span className="poe-choice-panel-title">{nodeTitle}</span>
            <span className="poe-choice-panel-sub">
              {isVariantMode
                ? t("전직 선택 · 옵션 호버 시 우측 상세 미리보기", "Ascendancy Choice · Hover an option to preview")
                : t("숙련 효과 선택 · 효과 호버 시 상세 확인", "Mastery Selection · Hover an effect to inspect")}
            </span>
          </div>
          <button
            type="button"
            className="poe-choice-close"
            aria-label={t("닫기", "Close")}
            onClick={onClose}
          >
            <X size={15} />
          </button>
        </div>

        <div className="poe-choice-panel-body">
          {/* 좌측 칼럼: 선택지 목록 (호버 시 플로팅 포털 대신 우측 칼럼을 즉시 갱신) */}
          <div className="poe-choice-list-col">
            <GrantedSkillChipModeProvider mode="disabled">
              {isVariantMode && shared.length > 0 && (
                <div className="poe-choice-shared">
                  {shared.map((line, i) => renderTranslatedLine(line, `d-shared-${i}`, true))}
                </div>
              )}

              <div className="poe-attr-btn-list">
                {isVariantMode
                  ? variantOpts.map((opt, idx) => {
                      const isCurrent = isAllocated && currentVariantId === opt.effectId;
                      const isPreview = previewVariantOpt?.effectId === opt.effectId;
                      const optLabel = getVariantLabel(opt.effectId, opt.name, idx);
                      const optLines = uniqueByEffect.get(opt.effectId) ?? opt.stats;
                      return (
                        <button
                          key={opt.effectId}
                          type="button"
                          disabled={busy}
                          className={`poe-choice-btn ${isCurrent ? "is-current" : ""} ${isPreview ? "is-previewing" : ""}`}
                          onMouseEnter={() => setPreviewId(opt.effectId)}
                          onFocus={() => setPreviewId(opt.effectId)}
                          onClick={() => onSelectVariant(opt.effectId)}
                        >
                          <div className="poe-choice-btn-head">
                            <span>{optLabel}</span>
                            {isCurrent && (
                              <span className="poe-choice-badge">{t("선택됨", "Selected")}</span>
                            )}
                          </div>
                          {optLines.length > 0 && (
                            <div className="poe-choice-btn-stats">
                              {optLines.map((ln, li) => renderTranslatedLine(ln, li, true))}
                            </div>
                          )}
                        </button>
                      );
                    })
                  : masteryOpts.map((eff) => {
                      const isCurrent = isAllocated && currentMasteryEffectId === eff.id;
                      const isUsed = !isCurrent && Boolean(usedMasteryEffects?.has(eff.id));
                      const isPreview = previewMasteryOpt?.id === eff.id;
                      return (
                        <button
                          key={eff.id}
                          type="button"
                          disabled={busy || isUsed}
                          className={`poe-choice-btn ${isCurrent ? "is-current" : ""} ${isPreview ? "is-previewing" : ""}`}
                          onMouseEnter={() => setPreviewId(eff.id)}
                          onFocus={() => setPreviewId(eff.id)}
                          onClick={() => onSelectMastery(eff.id)}
                        >
                          {(isCurrent || isUsed) && (
                            <div className="poe-choice-btn-head">
                              <span className={`poe-choice-badge ${isUsed ? "is-used" : ""}`}>
                                {isCurrent
                                  ? t("선택됨", "Selected")
                                  : t("다른 숙련에서 사용 중", "Used elsewhere")}
                              </span>
                            </div>
                          )}
                          <div className="poe-choice-btn-stats">
                            {eff.stats.map((ln, idx) => (
                              <div key={idx}>{useLocalizedPack ? translateStatLine(game, ln).text : ln}</div>
                            ))}
                          </div>
                        </button>
                      );
                    })}
              </div>

              {isAllocated && (
                <button
                  type="button"
                  disabled={busy}
                  className="poe-attr-sub-btn danger"
                  onClick={onRefund}
                >
                  {t("노드 할당 해제", "Refund Node")}
                </button>
              )}
            </GrantedSkillChipModeProvider>
          </div>

          {/* 우측 칼럼: 현재 호버·선택 중인 옵션의 상세 스탯 및 인라인 부여 스킬 툴팁 */}
          <div className="poe-choice-preview-col">
            <div className="poe-choice-preview-head">
              <span className="poe-choice-preview-title">{previewTitle}</span>
              <span
                className={`poe-choice-badge ${previewIsCurrent ? "" : previewIsUsedElsewhere ? "is-used" : "is-preview"}`}
              >
                {previewIsCurrent
                  ? t("현재 적용 중", "Active")
                  : previewIsUsedElsewhere
                    ? t("다른 숙련에서 사용 중", "Used elsewhere")
                    : t("미리보기", "Preview")}
              </span>
            </div>

            {nonSkillLines.length > 0 && (
              <div className="poe-choice-preview-stats">
                {nonSkillLines.map((ln, idx) => renderTranslatedLine(ln, `prev-stat-${idx}`, false))}
              </div>
            )}

            {extractedSkills.length > 0 ? (
              <div className="poe-choice-preview-skills">
                {extractedSkills.length > 1 && (
                  <div className="poe-choice-skill-tabs" role="tablist">
                    {extractedSkills.map((sk, idx) => {
                      const trSk = useLocalizedPack ? translateGem(game, sk.parsed.skillNameEn) : null;
                      const tabName =
                        trSk?.origin === "official"
                          ? trSk.text
                          : sk.entry?.name || sk.parsed.skillNameEn;
                      return (
                        <button
                          key={`${sk.parsed.skillNameEn}-${idx}`}
                          type="button"
                          role="tab"
                          aria-selected={idx === activeSkillIdx}
                          className={`poe-choice-skill-tab ${idx === activeSkillIdx ? "is-active" : ""}`}
                          onClick={() => setSelectedSkillIdx(idx)}
                        >
                          {sk.entry?.iconUrl && (
                            <img src={sk.entry.iconUrl} alt="" className="poe-choice-skill-tab-img" />
                          )}
                          <span>{tabName}</span>
                        </button>
                      );
                    })}
                  </div>
                )}

                {activeSkill?.entry?.id ? (
                  <GrantedSkillDetailCard
                    game={game}
                    skillId={activeSkill.entry.id}
                    skillNameEn={activeSkill.entry.name || activeSkill.parsed.skillNameEn}
                    iconUrl={activeSkill.entry.iconUrl}
                    floating={false}
                    compact
                    className="poe-choice-skill-card"
                  />
                ) : activeSkill ? (
                  <GrantedSkillChipModeProvider mode="disabled">
                    <div className="poe-choice-preview-stats">
                      {renderTranslatedLine(activeSkill.rawLine, "prev-skill-fallback", false)}
                    </div>
                  </GrantedSkillChipModeProvider>
                ) : null}
              </div>
            ) : (
              node.flavourText && (
                <div className="poe-choice-preview-flavour">{node.flavourText}</div>
              )
            )}

            <div className="poe-choice-preview-foot">
              <span>
                {previewIsUsedElsewhere
                  ? t(
                      "이미 다른 숙련에서 선택된 효과입니다.",
                      "Already allocated on another Mastery.",
                    )
                  : t(
                      "옵션에 마우스를 올려 상세 확인 · 클릭하여 즉시 적용",
                      "Hover an option to inspect · Click to apply",
                    )}
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
