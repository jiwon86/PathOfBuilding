// 오버레이 ItemDecisionCard 및 웹 PoB 고유 아이템 롤 편집 공용 슬라이더·숫자 입력 컴포넌트

import React from "react";
import "./RollSliderControl.css";

export interface RollSliderControlProps {
  rangeLabel: string;
  actualRollPct?: number | null;
  actualRollTitle?: string;
  sliderTone?: "active" | "max" | "high" | "default";
  sliderMin: number;
  sliderMax: number;
  sliderStep: number;
  sliderValue: number;
  sliderFillPct: number;
  sliderAriaLabel: string;
  pctLabel: string;
  isMaxPct?: boolean;
  inputActive?: boolean;
  inputValue: string | number;
  inputStep?: number;
  inputMin?: number;
  inputMax?: number;
  inputAriaLabel: string;
  inputTitle?: string;
  operator?: string;
  unitSuffix?: string;
  disabled?: boolean;
  onSliderChange: (nextVal: string) => void;
  onInputChange: (nextVal: string) => void;
  onInputBlur?: () => void;
  onInputKeyDown?: (event: React.KeyboardEvent<HTMLInputElement>) => void;
}

export const RollSliderControl: React.FC<RollSliderControlProps> = ({
  rangeLabel,
  actualRollPct,
  actualRollTitle,
  sliderTone = "default",
  sliderMin,
  sliderMax,
  sliderStep,
  sliderValue,
  sliderFillPct,
  sliderAriaLabel,
  pctLabel,
  isMaxPct = false,
  inputActive = false,
  inputValue,
  inputStep,
  inputMin,
  inputMax,
  inputAriaLabel,
  inputTitle,
  operator,
  unitSuffix,
  disabled = false,
  onSliderChange,
  onInputChange,
  onInputBlur,
  onInputKeyDown,
}) => {
  const toneClass =
    sliderTone === "active"
      ? "is-active"
      : sliderTone === "max"
        ? "is-max"
        : sliderTone === "high"
          ? "is-high"
          : "";

  const clampedFill = Math.max(0, Math.min(100, Math.round(sliderFillPct)));
  const clampedMark =
    actualRollPct != null ? Math.max(0, Math.min(100, Math.round(actualRollPct))) : null;

  return (
    <div
      className="ov-tt-control-grid"
      onClick={(e) => e.stopPropagation()}
      onPointerDown={(e) => e.stopPropagation()}
    >
      <div className="ov-roll-slider-wrap">
        <span className="ov-mod-range">{rangeLabel}</span>
        <div className="ov-roll-slider-trackbox">
          {clampedMark != null && (
            <span
              className="ov-roll-actual-mark"
              style={{ left: `${clampedMark}%` }}
              title={actualRollTitle}
            />
          )}
          <input
            type="range"
            className={`ov-roll-slider ${toneClass}`.trim()}
            min={sliderMin}
            max={sliderMax}
            step={sliderStep}
            value={sliderValue}
            disabled={disabled}
            style={{ "--fill-pct": `${clampedFill}%` } as React.CSSProperties}
            aria-label={sliderAriaLabel}
            onChange={(e) => onSliderChange(e.target.value)}
          />
        </div>
        <span className={`ov-mod-pct ${isMaxPct ? "is-max" : ""}`}>{pctLabel}</span>
      </div>
      <label
        className={`ov-min-edit ${inputActive ? "is-active" : "is-idle"} ${operator ? "" : "is-no-op"}`.trim()}
        title={inputTitle}
      >
        {operator && <span className="ov-min-op">{operator}</span>}
        <input
          type="number"
          className="ov-min-input"
          value={inputValue}
          step={inputStep ?? sliderStep}
          min={inputMin}
          max={inputMax}
          disabled={disabled}
          aria-label={inputAriaLabel}
          onChange={(e) => onInputChange(e.target.value)}
          onBlur={onInputBlur}
          onKeyDown={onInputKeyDown}
        />
        <span className="ov-min-unit" aria-hidden={!unitSuffix}>
          {unitSuffix ?? ""}
        </span>
      </label>
    </div>
  );
};
