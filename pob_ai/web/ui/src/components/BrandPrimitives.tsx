// 화면 전반에서 공통으로 사용하는 브랜드·게임 배지·피드백·면책 UI 프리미티브

import React from "react";
import { BRAND_NAME, BRAND_STAGE, GGG_DISCLAIMER } from "../brand";
import { useI18n } from "../i18n";
import type { GameId } from "../types";
import { PoeFeedbackScrollIcon } from "./PoeIcons";

export const GameBadge: React.FC<{ game: GameId; className?: string }> = ({
  game,
  className = "",
}) => (
  <span className={`game-badge ${game}${className ? ` ${className}` : ""}`}>
    {game === "poe2" ? "PoE 2" : "PoE 1"}
  </span>
);

export const BetaBadge: React.FC<{ compact?: boolean; className?: string }> = ({
  compact = false,
  className = "",
}) => {
  const { t } = useI18n();
  return (
    <span
      className={`brand-beta-badge${compact ? " is-compact" : ""}${className ? ` ${className}` : ""}`}
      title={t("현재 베타 버전으로 제공 중입니다", "Currently in Beta")}
    >
      {BRAND_STAGE}
    </span>
  );
};

export const WorkspaceBrand: React.FC<{
  onClick: () => void;
  title?: string;
}> = ({ onClick, title }) => (
  <>
    <button
      type="button"
      className="brand-title brand-home-btn"
      title={title}
      onClick={onClick}
    >
      {BRAND_NAME}
    </button>
    <BetaBadge compact />
  </>
);

export const FeedbackIconButton: React.FC<{
  onClick: () => void;
  className?: string;
  size?: number;
}> = ({ onClick, className = "", size = 15 }) => {
  const { t } = useI18n();
  return (
    <button
      type="button"
      className={`topbar-icon-btn${className ? ` ${className}` : ""}`}
      onClick={onClick}
      aria-label={t("버그 제보 및 건의사항", "Bug Report & Suggestions")}
      title={t("버그 제보 · 기능 건의", "Report a bug or suggest a feature")}
    >
      <PoeFeedbackScrollIcon size={size} />
    </button>
  );
};

export const GggDisclaimer: React.FC<{ className?: string }> = ({
  className = "sidebar-ggg-disclaimer",
}) => <div className={className}>{GGG_DISCLAIMER}</div>;
