// 빌드 가이드 허브(/guides)와 열람 뷰어(/g/<id>)가 공유하는 시네마틱 비주얼 프리미티브
// - 어센던시 공식 일러스트 + 메인 스킬 속성 FX 합성 배경
// - 주력 스킬 젬 소켓 + 클래스 엠블럼 코너 배지 (호버 시 정통 PoE 툴팁)
// - 핵심 보조 젬·고유 장비 아이콘 타일

import { useId, type ReactNode } from "react";
import { ScrollText } from "lucide-react";
import { api } from "../api";
import {
  getAscendancyArtKey,
  getClassEmblem,
  type SkillElementKind,
  type SkillElementTheme,
} from "../classEmblems";
import type { GameId, TreeAssetManifest } from "../types";
import { GuideEntityButton } from "./GuideEntity";
import "./guide-visuals.css";

export function fmtCompactStat(val: unknown, options?: { allowZero?: boolean }): string | null {
  if (typeof val !== "number" || !Number.isFinite(val)) return null;
  if (val < 0) return null;
  if (val === 0) return options?.allowZero ? "0" : null;
  if (val >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`;
  if (val >= 10_000) return `${(val / 1_000).toFixed(1)}K`;
  return Math.round(val).toLocaleString();
}

/** 어센던시 인물 뒤편 우측 영역에 집중 배치되는 메인 스킬 속성 태그 FX 레이어 */
export function ElementalFxOverlay({ element }: { element: SkillElementKind }) {
  const uid = useId().replace(/:/g, "");
  const boltFilterId = `gd-bolt-glow-${uid}`;

  switch (element) {
    case "lightning":
      return (
        <svg className="gd-card-fx-svg is-lightning" viewBox="0 0 640 260" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
          <defs>
            <filter id={boltFilterId} x="-20%" y="-20%" width="140%" height="140%">
              <feGaussianBlur stdDeviation="3.4" result="blur" />
              <feMerge>
                <feMergeNode in="blur" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>
          <g fill="none" strokeLinecap="round" strokeLinejoin="round" filter={`url(#${boltFilterId})`}>
            <path d="M396 10 L440 58 L418 74 L474 130 L450 148 L512 222" stroke="rgba(130, 214, 255, 0.62)" strokeWidth="2.5" />
            <path d="M440 58 L482 40 L508 58" stroke="rgba(176, 232, 255, 0.42)" strokeWidth="1.4" />
            <path d="M474 130 L526 108 L564 132 L598 114" stroke="rgba(122, 206, 255, 0.44)" strokeWidth="1.6" />
            <path d="M538 14 L570 72 L550 88 L602 152 L580 170 L632 236" stroke="rgba(104, 192, 255, 0.46)" strokeWidth="1.9" />
          </g>
          <g fill="rgba(208, 242, 255, 0.68)">
            <circle cx="474" cy="130" r="2.3" />
            <circle cx="550" cy="88" r="1.9" />
            <circle cx="602" cy="152" r="2.1" />
          </g>
        </svg>
      );
    case "fire":
      return (
        <svg className="gd-card-fx-svg is-fire" viewBox="0 0 640 260" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
          <g fill="none" strokeLinecap="round">
            <path d="M392 252 C420 194, 464 176, 486 112 C500 66, 478 36, 510 8" stroke="rgba(255, 136, 56, 0.52)" strokeWidth="2.4" />
            <path d="M484 256 C510 202, 548 168, 568 102 C582 58, 566 32, 594 6" stroke="rgba(255, 188, 86, 0.42)" strokeWidth="1.9" />
            <path d="M542 250 C570 206, 596 184, 624 128" stroke="rgba(255, 112, 46, 0.36)" strokeWidth="1.6" />
          </g>
          <g fill="rgba(255, 210, 118, 0.66)">
            <circle cx="458" cy="156" r="2.4" />
            <circle cx="508" cy="92" r="1.9" />
            <circle cx="546" cy="168" r="2.5" />
            <circle cx="590" cy="78" r="1.8" />
          </g>
        </svg>
      );
    case "cold":
      return (
        <svg className="gd-card-fx-svg is-cold" viewBox="0 0 640 260" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
          <g fill="none" stroke="rgba(166, 236, 255, 0.48)" strokeWidth="1.4">
            <polygon points="468,38 502,98 468,158 434,98" />
            <polygon points="558,68 598,136 558,204 518,136" />
            <path d="M468 20 L468 176 M418 98 L518 98 M436 56 L500 140 M500 56 L436 140" strokeOpacity="0.48" />
          </g>
          <g fill="rgba(216, 248, 255, 0.64)">
            <circle cx="468" cy="98" r="2.5" />
            <circle cx="558" cy="136" r="2.6" />
            <circle cx="606" cy="74" r="1.8" />
          </g>
        </svg>
      );
    case "chaos":
      return (
        <svg className="gd-card-fx-svg is-chaos" viewBox="0 0 640 260" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
          <g fill="none" strokeLinecap="round">
            <path d="M400 232 C448 176, 456 84, 522 50 C568 28, 608 54, 632 102" stroke="rgba(182, 114, 255, 0.5)" strokeWidth="2.3" />
            <path d="M436 246 C482 204, 506 124, 566 102 C602 88, 622 114, 636 158" stroke="rgba(86, 214, 156, 0.4)" strokeWidth="1.8" />
            <circle cx="526" cy="122" r="60" stroke="rgba(176, 108, 255, 0.26)" strokeWidth="1.2" strokeDasharray="8 6" />
          </g>
        </svg>
      );
    case "minion":
      return (
        <svg className="gd-card-fx-svg is-minion" viewBox="0 0 640 260" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
          <g fill="none" strokeLinecap="round">
            <path d="M412 240 Q458 164 502 134 T590 32" stroke="rgba(94, 224, 184, 0.46)" strokeWidth="2.1" />
            <path d="M474 246 Q522 182 562 158 T632 76" stroke="rgba(226, 200, 128, 0.34)" strokeWidth="1.6" />
            <circle cx="502" cy="134" r="42" stroke="rgba(94, 224, 184, 0.26)" strokeWidth="1.2" />
          </g>
        </svg>
      );
    case "physical":
      return (
        <svg className="gd-card-fx-svg is-physical" viewBox="0 0 640 260" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
          <g fill="none" strokeLinecap="round">
            <path d="M388 220 Q494 126 624 36" stroke="rgba(236, 116, 98, 0.48)" strokeWidth="2.8" />
            <path d="M430 238 Q526 156 634 82" stroke="rgba(234, 182, 108, 0.38)" strokeWidth="1.7" />
          </g>
        </svg>
      );
    default:
      return (
        <svg className="gd-card-fx-svg is-arcane" viewBox="0 0 640 260" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
          <g fill="none" stroke="rgba(224, 188, 118, 0.26)" strokeWidth="1.2">
            <circle cx="536" cy="126" r="82" />
            <circle cx="536" cy="126" r="54" strokeDasharray="5 5" />
          </g>
        </svg>
      );
  }
}

/** 우측 어센던시 일러스트 + 뒤편 메인 스킬 속성 광원 합성 배경 */
export function ShowcaseArtStage({
  game,
  className,
  ascendancy,
  assets,
  elementTheme,
  variant = "showcase",
  portraitFocus = "default",
}: {
  game: GameId;
  className?: string | null;
  ascendancy?: string | null;
  assets?: TreeAssetManifest;
  elementTheme: SkillElementTheme;
  variant?: "showcase" | "drawer";
  /** 계산 탭처럼 하단에 패널이 겹치는 넓은 히어로는 상반신·얼굴 초상화가 상단에 오도록 크롭한다 */
  portraitFocus?: "default" | "upper";
}) {
  const artKey = getAscendancyArtKey(game, ascendancy, className);
  const rect = artKey && assets ? assets.ascendancies?.[artKey] : undefined;
  const sheetUrl = rect && assets ? api.treeAssetSheetUrl(assets, rect.sheet) : null;

  const cropBox = rect
    ? portraitFocus === "upper"
      ? `${Math.round(rect.x + rect.w * 0.12)} ${Math.round(rect.y + rect.h * 0.25)} ${Math.round(rect.w * 0.76)} ${Math.round(rect.h * 0.48)}`
      : `${Math.round(rect.x + rect.w * 0.08)} ${Math.round(rect.y + rect.h * 0.04)} ${Math.round(rect.w * 0.84)} ${Math.round(rect.h * 0.84)}`
    : null;

  return (
    <div className={`gd-stage-backdrop ${variant === "drawer" ? "is-drawer" : ""}`} aria-hidden="true">
      <div className="gd-stage-fx-glow" />
      <ElementalFxOverlay element={elementTheme.kind} />
      {sheetUrl && cropBox && (
        <svg
          key={`${artKey || "none"}:${portraitFocus}`}
          className="gd-stage-asc-art"
          viewBox={cropBox}
          preserveAspectRatio={portraitFocus === "upper" ? "xMidYMin slice" : "xMidYMid slice"}
        >
          <image href={sheetUrl} />
        </svg>
      )}
      <div className="gd-stage-scrim" />
    </div>
  );
}

/** 주력 스킬 젬 소켓 + 클래스 엠블럼 코너 배지 (호버 시 정통 PoE 툴팁) */
export function BuildVisualAnchor({
  game,
  className,
  classLabel,
  skillName,
  skillLabel,
  skillIcon,
  tooltipPreview,
  onActivate,
  compact = false,
}: {
  game: GameId;
  className?: string | null;
  classLabel: string;
  skillName?: string | null;
  skillLabel: string;
  skillIcon?: string | null;
  tooltipPreview?: ReactNode;
  onActivate?: () => void;
  compact?: boolean;
}) {
  const emblemUrl = getClassEmblem(game, className);
  const sizeClass = compact ? "is-compact" : "";
  const effectiveLabel = skillLabel || skillName || "";

  if (skillIcon) {
    const socketInner = <img src={skillIcon} alt={effectiveLabel} loading="lazy" decoding="async" />;
    return (
      <div className={`gd-visual-anchor has-skill ${sizeClass}`}>
        {tooltipPreview ? (
          <GuideEntityButton
            className="gd-skill-socket gd-skill-socket-btn"
            label={effectiveLabel}
            preview={tooltipPreview}
            onActivate={onActivate}
          >
            {socketInner}
          </GuideEntityButton>
        ) : (
          <div className="gd-skill-socket" title={effectiveLabel}>
            {socketInner}
          </div>
        )}
        {emblemUrl && (
          <div className="gd-class-corner" title={classLabel || className || ""}>
            <img src={emblemUrl} alt="" loading="lazy" decoding="async" />
          </div>
        )}
      </div>
    );
  }

  if (emblemUrl) {
    return (
      <div className={`gd-visual-anchor is-emblem-only ${sizeClass}`} title={classLabel || className || ""}>
        <img src={emblemUrl} alt="" loading="lazy" decoding="async" />
      </div>
    );
  }

  return (
    <div className={`gd-visual-anchor is-fallback ${sizeClass}`} aria-hidden="true">
      <ScrollText size={compact ? 18 : 22} />
    </div>
  );
}

/** 주력 보조 젬·핵심 고유 장비 아이콘 타일 (호버 시 정통 PoE 툴팁) */
export function LoadoutIconTile({
  iconUrl,
  label,
  fallbackTitle,
  variant,
  compact = false,
  tooltipPreview,
  onActivate,
}: {
  iconUrl: string;
  label: string;
  fallbackTitle: string;
  variant: "gem" | "unique";
  compact?: boolean;
  tooltipPreview?: ReactNode;
  onActivate?: () => void;
}) {
  const cls = compact ? `gd-mini-icon-slot is-${variant}` : `gd-icon-tile is-${variant}`;
  if (tooltipPreview) {
    return (
      <GuideEntityButton
        className={`${cls} is-interactive`}
        label={label}
        preview={tooltipPreview}
        onActivate={onActivate}
      >
        <img src={iconUrl} alt={label} loading="lazy" decoding="async" />
      </GuideEntityButton>
    );
  }
  return (
    <span className={cls} title={fallbackTitle}>
      <img src={iconUrl} alt={label} loading="lazy" decoding="async" />
    </span>
  );
}
