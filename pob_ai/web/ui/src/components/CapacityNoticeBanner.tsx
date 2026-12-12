// 서버 연산 워커 / 자동 추천 대기열 혼잡 안내 배너 (홈 · 추천 비교 화면 공용)

import React from "react";
import { useI18n } from "../i18n";
import type { ServerCapacity } from "../types";

export interface CapacityNoticeBannerProps {
  serverCapacity: ServerCapacity | null | undefined;
  context: "home" | "recommend";
  style?: React.CSSProperties;
}

export const CapacityNoticeBanner: React.FC<CapacityNoticeBannerProps> = ({
  serverCapacity,
  context,
  style,
}) => {
  const { t } = useI18n();
  if (!serverCapacity) return null;

  if (context === "home") {
    if (!serverCapacity.workersFull && !serverCapacity.recommendFull) return null;
    return (
      <div className="capacity-notice-banner" role="status" style={style}>
        <strong>
          {serverCapacity.workersFull
            ? t(
                `현재 PoB 계산 요청이 순간 몰려 대기 중입니다 (연산 워커 ${serverCapacity.workersActive}/${serverCapacity.workersLimit} 가동 중)`,
                `PoB calculation engines are momentarily busy (${serverCapacity.workersActive}/${serverCapacity.workersLimit} workers active)`,
              )
            : t(
                `현재 자동 추천 대기열이 가득 찼습니다 (${serverCapacity.recommendRunning}건 분석 중 · 대기 ${serverCapacity.recommendQueued}/${serverCapacity.recommendMaxQueued})`,
                `Auto-recommend queue is currently full (${serverCapacity.recommendRunning} running · ${serverCapacity.recommendQueued}/${serverCapacity.recommendMaxQueued} queued)`,
              )}
        </strong>
        <span>
          {serverCapacity.workersFull
            ? t(
                "접속 인원 제한이 아니라 동시 연산 워커가 바쁜 상태이며, 보통 몇 초 안에 바로 처리됩니다. 잠시 후 다시 시도해 주세요.",
                "This reflects simultaneous PoB calculation slots (not a visitor cap) and usually clears within a few seconds. Please retry shortly.",
              )
            : t(
                "지금은 자동 빌드 추천을 바로 시작할 수 없습니다. 빌드 열기와 트리·장비 편집은 이용 가능하며, 추천은 잠시 후 다시 시도해 주세요.",
                "New auto-recommendations are temporarily unavailable. You can still open builds and edit passives and gear, then retry recommendation shortly.",
              )}
        </span>
      </div>
    );
  }

  if (!serverCapacity.recommendFull) return null;
  return (
    <div className="capacity-notice-banner" role="status" style={style}>
      <strong>
        {t(
          `현재 빌드 추천 대기열이 가득 찼습니다 (${serverCapacity.recommendRunning}/${serverCapacity.recommendMaxConcurrent} 실행 중 · 대기 ${serverCapacity.recommendQueued}/${serverCapacity.recommendMaxQueued})`,
          `Recommendation queue is currently full (${serverCapacity.recommendRunning}/${serverCapacity.recommendMaxConcurrent} running · ${serverCapacity.recommendQueued}/${serverCapacity.recommendMaxQueued} queued)`,
        )}
      </strong>
      <span>
        {t(
          "동시 이용자가 많아 지금 바로 추천을 시작할 수 없습니다. 잠시 후 다시 시도해 주세요. (패시브 트리·장비·스킬 편집은 계속 이용 가능합니다)",
          "Too many builds are being analyzed right now. Please try again shortly. (Tree, gear, and skill editing remain available.)",
        )}
      </span>
    </div>
  );
};
