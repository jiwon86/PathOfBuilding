// POB AGENT 썸네일 엠블럼 기반 공용 로드마스크 — 페이지 전환·지연 청크·세션 복구 시 텍스트 단독 플래시 방지

import React from "react";
import pobEmblemUrl from "../assets/brand/pob-emblem.webp";
import "./PobLoadMask.css";

export type PobLoadMaskVariant = "fullscreen" | "section" | "compact";

export interface PobLoadMaskProps {
  /** 사용자에게 표시할 현재 전환/로딩 상태 문구 */
  label: string;
  /** 선택적 보조 설명 (세션 복구 등) */
  detail?: string;
  /** 화면 점유 범위: fullscreen(라우트/세션 전환), section(워크스페이스 탭/DB 본문), compact(상세 패널) */
  variant?: PobLoadMaskVariant;
  className?: string;
}

export const PobLoadMask: React.FC<PobLoadMaskProps> = ({
  label,
  detail,
  variant = "fullscreen",
  className,
}) => {
  const showBrandTitle = variant !== "compact";
  return (
    <div
      className={`pob-loadmask is-${variant}${className ? ` ${className}` : ""}`}
      role="status"
      aria-live="polite"
      aria-busy="true"
    >
      <div className="pob-loadmask-inner">
        <div className="pob-loadmask-stage" aria-hidden="true">
          <span className="pob-loadmask-aura" />
          <span className="pob-loadmask-ring-outer" />
          <span className="pob-loadmask-ring-arc" />
          <div className="pob-loadmask-medallion">
            <img
              src={pobEmblemUrl}
              alt=""
              className="pob-loadmask-emblem"
              draggable={false}
              decoding="async"
              fetchPriority="high"
            />
            <span className="pob-loadmask-sheen" />
          </div>
        </div>

        <div className="pob-loadmask-copy">
          {showBrandTitle && <span className="pob-loadmask-brand">POB AGENT</span>}
          <strong className="pob-loadmask-label">{label}</strong>
          {detail && <span className="pob-loadmask-detail">{detail}</span>}
        </div>

        <div className="pob-loadmask-track" aria-hidden="true">
          <span className="pob-loadmask-bar" />
        </div>
      </div>
    </div>
  );
};

export default PobLoadMask;
