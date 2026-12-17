// 정복전 아틀라스 하단 타임라인: 실시간 · 기록 타임랩스 · 점령 연대기 전환, 재생/속도, 프레임 스크러버와 이벤트 마커.
// 재생 타이머와 프레임 상태는 WarAtlasPage가 소유한다.

import React, { useMemo } from "react";
import { History, Pause, Play, Radio, ScrollText, SkipBack } from "lucide-react";
import type { LocaleId } from "../locales/registry";
import type { WarEventType, WarFaction, WarFactionCounts, WarHistoryWindow, WarPlaybackMode, WarPlaybackSpeed } from "./types";
import { fillWarText, formatWarRelativeTime, formatWarUtcShort, warFactionLabel, warText } from "./warI18n";

export interface WarTimelineEventMarker {
  frameIndex: number;
  eventType: WarEventType;
}

export interface WarTimelineBarProps {
  lang: LocaleId;
  mode: WarPlaybackMode;
  onModeChange: (mode: WarPlaybackMode) => void;
  historyWindow: WarHistoryWindow;
  onHistoryWindowChange: (window: WarHistoryWindow) => void;
  playing: boolean;
  onTogglePlay: () => void;
  speed: WarPlaybackSpeed;
  onSpeedChange: (speed: WarPlaybackSpeed) => void;
  frameIndex: number;
  frameCount: number;
  onSeekFrame: (index: number) => void;
  /** 지금 지도에 그려진 시점. */
  currentTimestamp: string | null;
  currentFactions: WarFactionCounts | null;
  snapshotCount: number;
  historyLoading: boolean;
  eventMarkers?: readonly WarTimelineEventMarker[];
}

const SPEEDS: readonly WarPlaybackSpeed[] = [1, 4, 12];
const WINDOWS: readonly WarHistoryWindow[] = ["24h", "7d"];
const FACTIONS: readonly WarFaction[] = ["Ezomyte", "Maraketh", "Karui", "Neutral"];

export const WarTimelineBar: React.FC<WarTimelineBarProps> = ({
  lang,
  mode,
  onModeChange,
  historyWindow,
  onHistoryWindowChange,
  playing,
  onTogglePlay,
  speed,
  onSpeedChange,
  frameIndex,
  frameCount,
  onSeekFrame,
  currentTimestamp,
  currentFactions,
  snapshotCount,
  historyLoading,
  eventMarkers,
}) => {
  const text = useMemo(() => warText(lang), [lang]);
  const playback = mode !== "live";
  const lastFrame = Math.max(0, frameCount - 1);
  const canPlay = playback && frameCount > 1 && !historyLoading;
  const modes: readonly { id: WarPlaybackMode; icon: typeof Radio; label: string; hint: string }[] = [
    { id: "live", icon: Radio, label: text.modeLive, hint: text.modeLiveHint },
    { id: "timelapse", icon: History, label: text.modeTimelapse, hint: text.modeTimelapseHint },
    { id: "chronicle", icon: ScrollText, label: text.modeChronicle, hint: text.modeChronicleHint },
  ];
  // 마커는 슬라이더 위치와 같은 비율로 둔다(프레임이 하나뿐이면 표시하지 않는다).
  const markers = playback && frameCount > 1 ? (eventMarkers ?? []).filter((m) => m.frameIndex >= 0 && m.frameIndex <= lastFrame) : [];

  let status: string;
  if (mode === "timelapse" && historyLoading) status = text.historyLoading;
  else if (mode === "timelapse" && frameCount === 0) status = text.historyEmpty;
  else if (mode === "live") status = text.modeLiveHint;
  else if (mode === "chronicle") status = text.modeChronicleHint;
  else status = fillWarText(text.snapshotCount, { count: snapshotCount });

  return (
    <div className="war-timeline-bar" role="group" aria-label={text.timelineAria}>
      <div className="war-timeline-modes" role="radiogroup">
        {modes.map(({ id, icon: Icon, label, hint }) => (
          <button
            key={id}
            type="button"
            role="radio"
            aria-checked={mode === id}
            title={hint}
            className={`war-timeline-mode-btn ${mode === id ? "is-active" : ""}`}
            onClick={() => onModeChange(id)}
          >
            <Icon size={13} aria-hidden="true" />
            <span>{label}</span>
          </button>
        ))}
      </div>

      {mode === "timelapse" && (
        <div className="war-timeline-modes" role="radiogroup">
          {WINDOWS.map((window) => (
            <button
              key={window}
              type="button"
              role="radio"
              aria-checked={historyWindow === window}
              className={`war-timeline-mode-btn ${historyWindow === window ? "is-active" : ""}`}
              onClick={() => onHistoryWindowChange(window)}
            >
              {window === "24h" ? text.window24h : text.window7d}
            </button>
          ))}
        </div>
      )}

      {playback && (
        <div className="war-timeline-controls">
          <button
            type="button"
            className="war-timeline-play-btn"
            title={text.restart}
            aria-label={text.restart}
            disabled={!canPlay || frameIndex === 0}
            onClick={() => onSeekFrame(0)}
          >
            <SkipBack size={14} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="war-timeline-play-btn"
            title={playing ? text.pause : text.play}
            aria-label={playing ? text.pause : text.play}
            aria-pressed={playing}
            disabled={!canPlay}
            onClick={onTogglePlay}
          >
            {playing ? <Pause size={14} aria-hidden="true" /> : <Play size={14} aria-hidden="true" />}
          </button>
          <span role="radiogroup" aria-label={text.speed} className="war-timeline-controls">
            {SPEEDS.map((value) => (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={speed === value}
                className={`war-timeline-speed-btn ${speed === value ? "is-active" : ""}`}
                onClick={() => onSpeedChange(value)}
              >
                {value}x
              </button>
            ))}
          </span>
        </div>
      )}

      <div className="war-timeline-scrubber-wrap">
        {playback && (
          <div className="war-timeline-track">
            <input
              type="range"
              className="war-timeline-slider"
              min={0}
              max={lastFrame}
              step={1}
              value={Math.min(Math.max(0, frameIndex), lastFrame)}
              disabled={frameCount <= 1 || historyLoading}
              aria-label={text.scrubberAria}
              aria-valuetext={currentTimestamp ? formatWarUtcShort(currentTimestamp) : undefined}
              onChange={(event) => onSeekFrame(Number(event.target.value))}
            />
            {markers.length > 0 && (
              <div className="war-timeline-markers" aria-hidden="true">
                {markers.map((marker, i) => (
                  <span
                    key={`${marker.frameIndex}-${marker.eventType}-${i}`}
                    className={`war-timeline-marker is-${marker.eventType.replace("_", "-")}`}
                    style={{ left: `${(marker.frameIndex / lastFrame) * 100}%` }}
                  />
                ))}
              </div>
            )}
          </div>
        )}
        <div className="war-timeline-meta">
          <span className="war-timeline-stamp">
            {currentTimestamp
              ? `${formatWarUtcShort(currentTimestamp)} · ${formatWarRelativeTime(currentTimestamp, lang)}`
              : "-"}
          </span>
          {playback && frameCount > 0 && (
            <span className="war-timeline-frame-pill">
              {fillWarText(text.frameLabel, { index: Math.min(frameIndex, lastFrame) + 1, count: frameCount })}
            </span>
          )}
          {currentFactions && (
            <span className="war-timeline-factions">
              {FACTIONS.filter((faction) => currentFactions[faction] > 0).map((faction) => (
                <span key={faction} className="war-timeline-faction-item" title={warFactionLabel(faction, lang)}>
                  <span className={`war-faction-swatch is-${faction.toLowerCase()}`} aria-hidden="true" />
                  <span>
                    {warFactionLabel(faction, lang)} {currentFactions[faction]}
                  </span>
                </span>
              ))}
            </span>
          )}
        </div>
        <div className="war-timeline-meta war-timeline-status-row">
          <span>{status}</span>
        </div>
      </div>
    </div>
  );
};
