// 패시브 툴팁 및 선택형 전직 노드(isMultipleChoiceVariant)의 스탯 줄 공용 컴포넌트.
// 부여 스킬 줄(PoE 2 'Grants Skill:', PoE 1 'Grants Level 20 X', 사전에 있는 'Grants X')은
// 공식 아이콘과 호버 툴팁을 가진 GrantedSkillChip으로 자동 승격한다.

import React from "react";
import { useGameI18n, type TranslationOrigin } from "../gameI18n";
import {
  extractVariantBaseLines,
  mayGrantSkill,
  normalizeSkillKey,
  parseGrantedSkillLine,
  splitSharedVariantStats,
} from "../grantedSkillCatalog";
import { useI18n } from "../i18n";
import type { GameId, TreeLayoutNode } from "../types";
import { GrantedSkillChip, useGrantedSkillsMap } from "./GrantedSkillChip";
import { PoeKeywordText } from "./PoeKeywords";

export interface StatLineContentProps {
  game: GameId;
  text: string;
  sourceEn: string;
  useKo: boolean;
  useLocalized?: boolean;
  origin?: TranslationOrigin;
  compact?: boolean;
}

export const StatLineContent: React.FC<StatLineContentProps> = ({
  game,
  text,
  sourceEn,
  useKo,
  useLocalized = useKo,
  origin,
  compact = false,
}) => {
  // "Grants ..." 줄만 스킬 사전을 구독·요청하고, 사전 로드 후 2단계 문구도 칩으로 다시 판정한다.
  const grantsCandidate = mayGrantSkill(sourceEn);
  const skills = useGrantedSkillsMap(game, grantsCandidate);
  const parsed = grantsCandidate ? parseGrantedSkillLine(sourceEn, game, skills) : null;
  if (parsed) {
    return (
      <GrantedSkillChip
        game={game}
        parsed={parsed}
        displayText={text}
        useKo={useKo}
        useLocalized={useLocalized}
        compact={compact}
      />
    );
  }
  return (
    <>
      <PoeKeywordText game={game} text={text} useKo={useKo} sourceEn={sourceEn} />
      {useKo && origin === "mt" && (
        <span className="poe-tt-mt-tag" title="임시 기계 번역">
          임시
        </span>
      )}
    </>
  );
};

function splitNodeStatLines(stats: readonly string[]): Array<{ text: string; isReminder: boolean }> {
  const out: Array<{ text: string; isReminder: boolean }> = [];
  for (const raw of stats) {
    for (const part of raw.split(/\r?\n/)) {
      const text = part.trim();
      if (!text) continue;
      const isReminder = text.startsWith("(") && text.endsWith(")") && text.length > 10;
      out.push({ text, isReminder });
    }
  }
  return out;
}

interface PassiveVariantOptionsPreviewProps {
  game: GameId;
  node: TreeLayoutNode;
  useKo: boolean;
  useLocalized?: boolean;
}

export const PassiveVariantOptionsPreview: React.FC<PassiveVariantOptionsPreviewProps> = ({
  game,
  node,
  useKo,
  useLocalized = useKo,
}) => {
  const { t } = useI18n();
  const { translateNodeById, translateStatLine } = useGameI18n();
  const options = node.variantOptions ?? [];
  const rawLines = splitNodeStatLines(node.stats);
  const baseLines = extractVariantBaseLines(rawLines, options);
  const baseKeySet = new Set(baseLines.map((line) => normalizeSkillKey(line.text)));

  const { shared, uniqueByEffect } = splitSharedVariantStats(options);
  const extraShared = shared.filter((line) => !baseKeySet.has(normalizeSkillKey(line)));
  const nodeNameKey = normalizeSkillKey(node.name);
  const allSameName =
    options.length > 1 && options.every((opt) => normalizeSkillKey(opt.name) === nodeNameKey);

  const renderTranslatedLine = (rawLine: string, isReminder: boolean, key: React.Key) => {
    const tr = useLocalized ? translateStatLine(game, rawLine) : null;
    const text = tr ? tr.text : rawLine;
    const origin: TranslationOrigin = tr ? tr.origin : "en";
    return (
      <div key={key} className={isReminder ? "poe-tt-reminder" : "poe-tt-mod"}>
        <StatLineContent
          game={game}
          text={text}
          sourceEn={rawLine}
          useKo={useKo}
          useLocalized={useLocalized}
          origin={origin}
        />
      </div>
    );
  };

  return (
    <div className="poe-tt-mods">
      {baseLines.map((line, i) => renderTranslatedLine(line.text, line.isReminder, `base-${i}`))}
      {extraShared.map((line, i) => renderTranslatedLine(line, false, `shared-${i}`))}
      {options.length > 0 && (
        <div className="poe-tt-variant-list">
          {options.map((opt, idx) => {
            const titleText = allSameName
              ? `${t("선택지", "Option")} ${idx + 1}`
              : useLocalized
                ? translateNodeById(game, opt.effectId, opt.name).text
                : opt.name;
            const optLines = uniqueByEffect.get(opt.effectId) ?? opt.stats;
            return (
              <div key={opt.effectId} className="poe-tt-variant-opt">
                <div className="poe-tt-variant-opt-title">{titleText}</div>
                <div className="poe-tt-variant-opt-stats">
                  {optLines.map((ln, lineIdx) =>
                    renderTranslatedLine(ln, false, `opt-${opt.effectId}-${lineIdx}`),
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
