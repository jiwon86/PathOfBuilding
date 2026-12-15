// 홈 포털에서 내 계정 빌드·최근 작업 빌드 카드를 공용으로 렌더링하는 카드 컴포넌트

import React from "react";
import { Loader2, X } from "lucide-react";
import { useI18n } from "../i18n";
import { formatRelativeTime } from "../sessionStorage";
import type { GameId } from "../types";
import { AscendancyPortraitBackdrop } from "./AscendancyPortraitBackdrop";
import { GameBadge } from "./BrandPrimitives";

export interface BuildEntryCardProps {
  game: GameId;
  name: string;
  level: number;
  className?: string | null;
  ascendancy?: string | null;
  roleLabel?: string;
  updatedAtMs: number;
  variant?: "account" | "recent";
  isLoading?: boolean;
  disabled?: boolean;
  title?: string;
  onOpen: () => void;
  onRemove?: () => void;
}

export const BuildEntryCard: React.FC<BuildEntryCardProps> = ({
  game,
  name,
  level,
  className = null,
  ascendancy = null,
  roleLabel = "",
  updatedAtMs,
  variant = "recent",
  isLoading = false,
  disabled = false,
  title,
  onOpen,
  onRemove,
}) => {
  const { isKo, t } = useI18n();
  return (
    <div
      className={`index-recent-card${variant === "account" ? " is-account" : ""}${isLoading ? " is-loading" : ""}`}
    >
      <AscendancyPortraitBackdrop
        game={game}
        className={className}
        ascendancy={ascendancy}
        variant="card"
      />
      <button
        type="button"
        className="index-recent-main"
        disabled={disabled}
        onClick={onOpen}
        title={title}
      >
        <div className="index-recent-top">
          <GameBadge game={game} />
          <span className="index-recent-name">{name}</span>
          {isLoading && <Loader2 size={12} className="spin" />}
        </div>
        <div className="index-recent-meta">
          <span>
            Lv.{level}
            {roleLabel ? ` · ${roleLabel}` : ""}
          </span>
          <span>{formatRelativeTime(updatedAtMs, isKo)}</span>
        </div>
      </button>
      {onRemove && (
        <button
          type="button"
          className="index-recent-remove"
          disabled={disabled}
          title={t("최근 목록에서 제거", "Remove from recent list")}
          aria-label={t("최근 목록에서 제거", "Remove from recent list")}
          onClick={(e) => {
            e.stopPropagation();
            onRemove();
          }}
        >
          <X size={11} />
        </button>
      )}
    </div>
  );
};
