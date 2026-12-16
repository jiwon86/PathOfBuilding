// PoE 1 / PoE 2 게임 클라이언트 공식 4K 직업·어센던시 초상화 실루엣 배경 공용 컴포넌트
// 빌드 엔트리 카드·내 계정 빌드 드로어 등 기존 카드 구조를 유지한 채 배경 레이어로만 삽입한다.

import React from "react";
import { getClassAccentRgb } from "../classEmblems";
import portraitsManifest from "../assets/sprites/class-portraits-manifest.json";
import poe1PortraitsUrl from "../assets/sprites/poe1-class-portraits.webp";
import poe2PortraitsUrl from "../assets/sprites/poe2-class-portraits.webp";
import type { GameId } from "../types";
import "./AscendancyPortraitBackdrop.css";

interface PortraitsManifest {
  cellWidth: number;
  cellHeight: number;
  poe1: Record<string, readonly number[]>;
  poe2: Record<string, readonly number[]>;
}

const MANIFEST = portraitsManifest as PortraitsManifest;

export interface AscendancyPortraitBackdropProps {
  game: GameId;
  className?: string | null;
  ascendancy?: string | null;
  variant?: "card" | "compact";
  extraClassName?: string;
}

const POE1_ASC_ALIASES: Readonly<Record<string, string>> = {
  Raider: "Warden",
};

/** 게임·어센던시·기본 직업명 기준으로 공식 4K 초상화 스프라이트 시트 좌표를 찾는다. */
function resolvePortraitCoord(
  game: GameId,
  ascendancy: string,
  className: string,
): { sheetUrl: string; x: number; y: number } | null {
  const table = game === "poe1" ? MANIFEST.poe1 : MANIFEST.poe2;
  const normalizedAsc =
    game === "poe1" && ascendancy && POE1_ASC_ALIASES[ascendancy]
      ? POE1_ASC_ALIASES[ascendancy]
      : ascendancy;
  const coord =
    (normalizedAsc ? table[normalizedAsc] : undefined) ??
    (className ? table[className] : undefined);
  if (!coord) return null;
  return {
    sheetUrl: game === "poe1" ? poe1PortraitsUrl : poe2PortraitsUrl,
    x: coord[0],
    y: coord[1],
  };
}

export const AscendancyPortraitBackdrop: React.FC<
  AscendancyPortraitBackdropProps
> = ({
  game,
  className,
  ascendancy,
  variant = "card",
  extraClassName,
}) => {
  const cleanAsc =
    ascendancy && ascendancy !== "None" ? ascendancy.trim() : "";
  const cleanCls = (className || "").trim();
  if (!cleanAsc && !cleanCls) return null;

  const portrait = resolvePortraitCoord(game, cleanAsc, cleanCls);
  if (!portrait) return null;

  const { cellWidth, cellHeight } = MANIFEST;
  // 원본 초상화 비율(182x142)을 잘림 없이 그대로 사용해 얼굴과 어깨 실루엣이 전부 보이도록 한다.
  const cropBox = `${portrait.x} ${portrait.y} ${cellWidth} ${cellHeight}`;
  const accentRgb = getClassAccentRgb(cleanCls || cleanAsc);

  return (
    <div
      className={`asc-portrait-backdrop is-${variant}${extraClassName ? ` ${extraClassName}` : ""}`}
      style={{ "--asc-accent-rgb": accentRgb } as React.CSSProperties}
      aria-hidden="true"
    >
      <div className="asc-portrait-backdrop-glow" />
      <svg
        key={`${game}:${cleanAsc || cleanCls}:${variant}`}
        className="asc-portrait-backdrop-art"
        viewBox={cropBox}
        preserveAspectRatio="xMaxYMid meet"
      >
        <image href={portrait.sheetUrl} />
      </svg>
      <div className="asc-portrait-backdrop-scrim" />
    </div>
  );
};

export interface ClassPortraitBadgeProps {
  game: GameId;
  className?: string | null;
  ascendancy?: string | null;
  size?: number;
  title?: string;
  extraClassName?: string;
}

/** 공식 4K 직업·어센던시 초상화를 얼굴 중심 원형 아바타 뱃지로 표시한다. */
export const ClassPortraitBadge: React.FC<ClassPortraitBadgeProps> = ({
  game,
  className,
  ascendancy,
  size = 32,
  title,
  extraClassName,
}) => {
  const cleanAsc =
    ascendancy && ascendancy !== "None" ? ascendancy.trim() : "";
  const cleanCls = (className || "").trim();
  const portrait =
    cleanAsc || cleanCls ? resolvePortraitCoord(game, cleanAsc, cleanCls) : null;
  if (!portrait) return null;

  const { cellWidth, cellHeight } = MANIFEST;
  const square = Math.min(cellWidth, cellHeight);
  const offsetX = Math.round((cellWidth - square) / 2);
  const cropBox = `${portrait.x + offsetX} ${portrait.y} ${square} ${square}`;
  const accentRgb = getClassAccentRgb(cleanCls || cleanAsc);

  return (
    <span
      className={`db-class-portrait-badge${extraClassName ? ` ${extraClassName}` : ""}`}
      title={title}
      style={
        {
          width: size,
          height: size,
          minWidth: size,
          minHeight: size,
          "--asc-accent-rgb": accentRgb,
        } as React.CSSProperties
      }
      aria-hidden={title ? undefined : "true"}
    >
      <svg
        key={`badge:${game}:${cleanAsc || cleanCls}`}
        viewBox={cropBox}
        width={size}
        height={size}
        preserveAspectRatio="xMidYMid slice"
      >
        <image href={portrait.sheetUrl} />
      </svg>
    </span>
  );
};
