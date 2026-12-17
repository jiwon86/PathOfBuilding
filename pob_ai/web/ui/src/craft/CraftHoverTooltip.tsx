// 크래프팅 매니저 화폐·징조·에센스·룬 마우스 오버 전용 고정 플로팅 툴팁 (pointer-events: none, 레이아웃 이동 0px)
import React, { useLayoutEffect, useRef, useState } from "react";
import type { LocaleId } from "../locales/registry";

export type CraftHoverTooltipTone = "currency" | "omen" | "essence" | "socketable";

export interface CraftHoverTooltipData {
  tone: CraftHoverTooltipTone;
  title: string;
  subtitle?: string;
  iconUrl?: string | null;
  badges?: Array<{ label: string; variant?: "gold" | "red" | "blue" | "teal" | "muted" }>;
  descriptionLines?: string[];
  sectionLabel?: string;
  modLines?: Array<{
    prefixBadge?: string;
    prefixTone?: "prefix" | "suffix" | "muted";
    text: string;
  }>;
  statusText?: string;
  statusTone?: "ok" | "blocked" | "info";
  footerHint?: string;
  anchorRect: {
    top: number;
    left: number;
    right: number;
    bottom: number;
    width: number;
    height: number;
  };
}

export interface CraftHoverTooltipProps {
  data: CraftHoverTooltipData | null;
  lang: LocaleId;
}

const VIEWPORT_PAD = 12;
const ANCHOR_GAP = 10;

export const CraftHoverTooltip: React.FC<CraftHoverTooltipProps> = ({ data }) => {
  const boxRef = useRef<HTMLDivElement | null>(null);
  const [pos, setPos] = useState<{ top: number; left: number; ready: boolean }>({
    top: -9999,
    left: -9999,
    ready: false,
  });

  useLayoutEffect(() => {
    if (!data || !boxRef.current) return;
    const tipRect = boxRef.current.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const { anchorRect } = data;

    // 기본은 버튼 위쪽 중앙, 상단 공간이 부족하면 아래쪽, 좌우는 뷰포트 안쪽으로 클램프한다.
    let left = anchorRect.left + anchorRect.width / 2 - tipRect.width / 2;
    if (left + tipRect.width > vw - VIEWPORT_PAD) {
      left = vw - VIEWPORT_PAD - tipRect.width;
    }
    if (left < VIEWPORT_PAD) {
      left = VIEWPORT_PAD;
    }

    let top = anchorRect.top - tipRect.height - ANCHOR_GAP;
    if (top < VIEWPORT_PAD) {
      top = anchorRect.bottom + ANCHOR_GAP;
    }
    if (top + tipRect.height > vh - VIEWPORT_PAD) {
      top = Math.max(VIEWPORT_PAD, vh - VIEWPORT_PAD - tipRect.height);
    }

    setPos({ top, left, ready: true });
  }, [data]);

  if (!data) return null;

  return (
    <div
      ref={boxRef}
      role="tooltip"
      className={`craft-hover-tooltip tone-${data.tone}`}
      style={{
        top: pos.top,
        left: pos.left,
        opacity: pos.ready ? 1 : 0,
      }}
    >
      <div className="craft-hover-tooltip-head">
        {data.iconUrl && (
          <span className="craft-hover-tooltip-icon">
            <img src={data.iconUrl} alt="" />
          </span>
        )}
        <div className="craft-hover-tooltip-title-wrap">
          <strong>{data.title}</strong>
          {data.subtitle && <small>{data.subtitle}</small>}
        </div>
      </div>

      {data.badges && data.badges.length > 0 && (
        <div className="craft-hover-tooltip-badges">
          {data.badges.map((b, idx) => (
            <span key={idx} className={`craft-hover-tooltip-badge is-${b.variant ?? "muted"}`}>
              {b.label}
            </span>
          ))}
        </div>
      )}

      {data.descriptionLines && data.descriptionLines.length > 0 && (
        <div className="craft-hover-tooltip-desc">
          {data.descriptionLines.map((line, idx) => (
            <p key={idx}>{line}</p>
          ))}
        </div>
      )}

      {data.modLines && data.modLines.length > 0 && (
        <div className="craft-hover-tooltip-mods">
          {data.sectionLabel && <span className="craft-hover-tooltip-sec">{data.sectionLabel}</span>}
          <ul>
            {data.modLines.map((m, idx) => (
              <li key={idx}>
                {m.prefixBadge && (
                  <span className={`craft-hover-tooltip-mod-tag is-${m.prefixTone ?? "muted"}`}>
                    {m.prefixBadge}
                  </span>
                )}
                <span>{m.text}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {data.statusText && (
        <div className={`craft-hover-tooltip-status is-${data.statusTone ?? "info"}`}>
          {data.statusText}
        </div>
      )}

      {data.footerHint && <div className="craft-hover-tooltip-foot">{data.footerHint}</div>}
    </div>
  );
};

export default CraftHoverTooltip;
