// 'Grants Skill:' / '스킬 부여:' 줄을 공식 스킬 아이콘과 인게임 스타일 칩으로 렌더링하고,
// 스코프 모드(hover / inline / disabled)에 따라 호버 포털 또는 인라인 상세 전환을 수행한다.

import React, { useEffect, useState } from "react";
import { useGameI18n } from "../gameI18n";
import {
  ensureGrantedSkillsMap,
  parseGrantedSkillLine,
  peekGrantedSkillEntry,
  type GrantedSkillLookupEntry,
} from "../grantedSkillCatalog";
import { useI18n } from "../i18n";
import type { GameId } from "../types";
import {
  useGrantedSkillChipMode,
  useGrantedSkillTooltip,
} from "./GrantedSkillTooltipContext";

interface GrantedSkillChipProps {
  game: GameId;
  sourceEn: string;
  displayText: string;
  useKo: boolean;
  useLocalized?: boolean;
  compact?: boolean;
}

const GEM_TONES = new Set(["red", "green", "blue", "white"]);

export const GrantedSkillChip: React.FC<GrantedSkillChipProps> = ({
  game,
  sourceEn,
  displayText,
  useKo,
  useLocalized = useKo,
  compact = false,
}) => {
  const { lang } = useI18n();
  const { translateGem } = useGameI18n();
  const { openSkillHover, scheduleCloseSkillHover } = useGrantedSkillTooltip();
  const { mode: chipMode, onInspect } = useGrantedSkillChipMode();
  const parsed = parseGrantedSkillLine(sourceEn);
  const skillNameEn = parsed?.skillNameEn ?? "";

  const [entry, setEntry] = useState<GrantedSkillLookupEntry | null>(() =>
    peekGrantedSkillEntry(game, skillNameEn),
  );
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
    const immediate = peekGrantedSkillEntry(game, skillNameEn);
    setEntry(immediate);
    if (!skillNameEn || immediate) return;
    let alive = true;
    void ensureGrantedSkillsMap(game).then(() => {
      if (alive) {
        setEntry(peekGrantedSkillEntry(game, skillNameEn));
      }
    });
    return () => {
      alive = false;
    };
  }, [game, skillNameEn]);

  if (!parsed) {
    return <>{displayText}</>;
  }

  const trSkill = useLocalized ? translateGem(game, parsed.skillNameEn) : null;
  const colonIdx = displayText.indexOf(":");
  const fallbackFromDisplay = colonIdx >= 0 ? displayText.slice(colonIdx + 1).trim() : "";
  const skillLabel = useLocalized
    ? trSkill?.origin === "official"
      ? trSkill.text
      : fallbackFromDisplay || parsed.skillNameEn
    : parsed.skillNameEn;

  const isJa = lang === "ja" && useLocalized;
  const prefixLabel = isJa ? "スキルを付与:" : useKo ? "스킬 부여:" : "Grants Skill:";
  const levelBadge = parsed.levelText
    ? isJa
      ? `レベル ${parsed.levelText}`
      : useKo
        ? `${parsed.levelText}레벨`
        : `Lv.${parsed.levelText}`
    : null;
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

  return (
    <span className={`poe-granted-skill-row ${compact ? "is-compact" : ""}`}>
      <span className="poe-granted-skill-prefix">{prefixLabel}</span>
      {levelBadge && <span className="poe-granted-skill-lvl">{levelBadge}</span>}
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
        {entry?.iconUrl && !imgFailed ? (
          <span className="poe-granted-skill-icon-frame" aria-hidden="true">
            <img
              src={entry.iconUrl}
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
    </span>
  );
};
