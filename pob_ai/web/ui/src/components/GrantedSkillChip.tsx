// 부여 스킬 줄(PoE 2 'Grants Skill:' / '스킬 부여:', PoE 1 'Grants Level 20 X' / '20레벨 X 부여')을
// 공식 스킬 아이콘과 인게임 스타일 칩으로 렌더링하고,
// 스코프 모드(hover / inline / disabled)에 따라 호버 포털 또는 인라인 상세 전환을 수행한다.

import React, { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { useGameI18n } from "../gameI18n";
import {
  ensureGrantedSkillsMap,
  layoutInlineGrantedSkill,
  lookupGrantedSkillEntry,
  peekGrantedSkillsMap,
  subscribeGrantedSkillsMap,
  type GrantedSkillsMap,
  type ParsedGrantedSkill,
} from "../grantedSkillCatalog";
import { useI18n } from "../i18n";
import type { GameId } from "../types";
import {
  useGrantedSkillChipMode,
  useGrantedSkillTooltip,
} from "./GrantedSkillTooltipContext";

/**
 * 게임별 부여 스킬 사전을 구독한다. 사전이 로드되면 구독 컴포넌트가 다시 렌더링되어
 * 2단계(`Grants Primal Aegis`) 줄도 즉시 칩으로 승격된다.
 * `enabled`가 참일 때만 사전을 불러와, 부여 스킬 줄이 없는 툴팁은 요청하지 않는다.
 */
export function useGrantedSkillsMap(game: GameId, enabled = true): GrantedSkillsMap | null {
  const subscribe = useCallback(
    (onChange: () => void) => subscribeGrantedSkillsMap(game, onChange),
    [game],
  );
  const getSnapshot = useCallback(() => peekGrantedSkillsMap(game), [game]);
  const skills = useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
  useEffect(() => {
    if (enabled && !skills) void ensureGrantedSkillsMap(game);
  }, [enabled, game, skills]);
  return skills;
}

interface GrantedSkillChipProps {
  game: GameId;
  parsed: ParsedGrantedSkill;
  displayText: string;
  useKo: boolean;
  useLocalized?: boolean;
  compact?: boolean;
}

const GEM_TONES = new Set(["red", "green", "blue", "white"]);
const LEADING_PUNCTUATION_RE = /^[,.;:]/;

export const GrantedSkillChip: React.FC<GrantedSkillChipProps> = ({
  game,
  parsed,
  displayText,
  useKo,
  useLocalized = useKo,
  compact = false,
}) => {
  const { lang } = useI18n();
  const { translateGem } = useGameI18n();
  const { openSkillHover, scheduleCloseSkillHover } = useGrantedSkillTooltip();
  const { mode: chipMode, onInspect } = useGrantedSkillChipMode();
  const skills = useGrantedSkillsMap(game);
  const entry = lookupGrantedSkillEntry(skills, parsed.skillNameEn);
  const iconUrl = entry?.iconUrl ?? null;

  const [imgFailed, setImgFailed] = useState(false);
  const isHoveringRef = React.useRef(false);

  useEffect(() => {
    return () => {
      if (isHoveringRef.current) {
        isHoveringRef.current = false;
        scheduleCloseSkillHover();
      }
    };
  }, [scheduleCloseSkillHover]);

  useEffect(() => {
    setImgFailed(false);
  }, [iconUrl]);

  const isJa = lang === "ja" && useLocalized;
  const trSkill = useLocalized ? translateGem(game, parsed.skillNameEn) : null;
  const entryLocalizedName = isJa ? entry?.nameJa : useKo ? entry?.nameKo : null;
  const officialLabel =
    (trSkill?.origin === "official" ? trSkill.text : null) ||
    (typeof entryLocalizedName === "string" && entryLocalizedName.trim()
      ? entryLocalizedName.trim()
      : null);
  // 'Grants Skill: X' 번역문은 콜론 뒤가 스킬명이다. 문장형(inline)은 공식 스킬명 번역만 쓴다.
  const colonIdx = displayText.indexOf(":");
  const fallbackFromDisplay =
    parsed.layout === "prefixed" && colonIdx >= 0 ? displayText.slice(colonIdx + 1).trim() : "";
  const skillLabel = useLocalized
    ? officialLabel || fallbackFromDisplay || parsed.skillNameEn
    : parsed.skillNameEn;

  const tone = entry?.color && GEM_TONES.has(entry.color) ? entry.color : "white";
  const hasEntry = Boolean(entry?.id);
  const canHover = chipMode === "hover" && hasEntry;
  const canInlineTap = chipMode === "inline" && hasEntry && Boolean(onInspect);
  const inspectable = canHover || canInlineTap;

  const triggerInlineInspect = (ev: React.SyntheticEvent) => {
    if (!canInlineTap || !entry?.id || !onInspect) return;
    ev.stopPropagation();
    ev.preventDefault();
    onInspect({
      game,
      skillId: entry.id,
      skillNameEn: entry.name || parsed.skillNameEn,
      iconUrl: entry.iconUrl,
    });
  };

  const chip = (
    <span
      data-granted-skill-chip={entry?.id ?? parsed.skillNameEn}
      className={`poe-granted-skill-chip tone-${tone} ${inspectable ? "is-inspectable" : ""} ${canInlineTap ? "is-tap-inspect" : ""}`}
      role={canInlineTap ? "button" : undefined}
      tabIndex={canInlineTap ? 0 : undefined}
      onMouseEnter={
        canHover
          ? (ev) => {
              if (!entry?.id) return;
              isHoveringRef.current = true;
              openSkillHover({
                game,
                skillId: entry.id,
                skillNameEn: entry.name || parsed.skillNameEn,
                iconUrl: entry.iconUrl,
                anchorEl: ev.currentTarget,
              });
            }
          : undefined
      }
      onMouseLeave={
        canHover
          ? () => {
              if (!entry?.id) return;
              isHoveringRef.current = false;
              scheduleCloseSkillHover();
            }
          : undefined
      }
      onClick={canInlineTap ? triggerInlineInspect : undefined}
      onKeyDown={
        canInlineTap
          ? (ev) => {
              if (ev.key === "Enter" || ev.key === " ") {
                triggerInlineInspect(ev);
              }
            }
          : undefined
      }
    >
      {iconUrl && !imgFailed ? (
        <span className="poe-granted-skill-icon-frame" aria-hidden="true">
          <img
            src={iconUrl}
            alt=""
            className="poe-granted-skill-icon"
            loading="lazy"
            decoding="async"
            onError={() => setImgFailed(true)}
          />
        </span>
      ) : (
        <span className="poe-granted-skill-icon-frame is-fallback" aria-hidden="true">
          ◆
        </span>
      )}
      <span className="poe-granted-skill-name">{skillLabel}</span>
      {canInlineTap && (
        <span className="poe-granted-skill-tap-arrow" aria-hidden="true">
          ›
        </span>
      )}
    </span>
  );

  if (parsed.layout === "inline") {
    // PoE 1 문장형: 표시 문구 속 스킬명 자리에 칩을 넣고 앞뒤 문구(레벨·꼬리 문구)를 그대로 잇는다.
    const { before, after } = layoutInlineGrantedSkill({
      displayText,
      skillLabel,
      parsed,
      koTemplate: useLocalized && useKo && !isJa,
    });
    // 쉼표로 이어지는 꼬리 문구는 행 간격(gap) 없이 칩에 붙인다.
    const gapPx = compact ? 4 : 5;
    return (
      <span className={`poe-granted-skill-row is-inline ${compact ? "is-compact" : ""}`}>
        {before && <span className="poe-granted-skill-prefix">{before}</span>}
        {chip}
        {after && (
          <span
            className="poe-granted-skill-prefix"
            style={LEADING_PUNCTUATION_RE.test(after) ? { marginLeft: -gapPx } : undefined}
          >
            {after}
          </span>
        )}
      </span>
    );
  }

  const prefixLabel = isJa ? "スキルを付与:" : useKo ? "스킬 부여:" : "Grants Skill:";
  const levelBadge = parsed.levelText
    ? isJa
      ? `レベル ${parsed.levelText}`
      : useKo
        ? `${parsed.levelText}레벨`
        : `Lv.${parsed.levelText}`
    : null;

  return (
    <span className={`poe-granted-skill-row ${compact ? "is-compact" : ""}`}>
      <span className="poe-granted-skill-prefix">{prefixLabel}</span>
      {levelBadge && <span className="poe-granted-skill-lvl">{levelBadge}</span>}
      {chip}
      {parsed.suffixText && <span className="poe-granted-skill-prefix">{parsed.suffixText}</span>}
    </span>
  );
};
