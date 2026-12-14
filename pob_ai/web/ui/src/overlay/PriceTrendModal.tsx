// 스파크라인 클릭 시 일자별 추정 시세·전일 대비 추이를 확장 모달로 보여주는 경량 팝업.
// 웹 모달과 Tauri 2 오버레이 공용으로 동작하며, 차트 외부 라이브러리 없이 순수 SVG로 렌더링한다.

import React, { useEffect, useId, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import divineOrbIcon from "../assets/currency/divine.webp";
import chaosOrbIcon from "../assets/currency/chaos.webp";
import exaltedOrbIcon from "../assets/currency/exalted.webp";
import {
  buildDailyTrendSeries,
  type DailyTrendPoint,
  type TrendCurrencyUnit,
} from "./priceTrendMath";

export interface TrendCurrencyOption {
  unit: TrendCurrencyUnit;
  value: number;
}

export interface PriceTrendModalProps {
  lang: "ko" | "en";
  itemName: string;
  league?: string | null;
  sparkline: readonly number[];
  totalChange7d?: number | null;
  currencies: TrendCurrencyOption[];
  anchorEpochSec?: number | null;
  listingCount?: number | null;
  onClose: () => void;
}

const ORB_META: Record<TrendCurrencyUnit, { icon: string; ko: string; en: string; shortKo: string; shortEn: string }> = {
  divine: { icon: divineOrbIcon, ko: "신성한 오브", en: "Divine Orb", shortKo: "디바인", shortEn: "Div" },
  exalted: { icon: exaltedOrbIcon, ko: "엑잘티드 오브", en: "Exalted Orb", shortKo: "엑잘", shortEn: "Ex" },
  chaos: { icon: chaosOrbIcon, ko: "카오스 오브", en: "Chaos Orb", shortKo: "카오스", shortEn: "C" },
};

function fmtPrice(val: number): string {
  if (val >= 1000) return Math.round(val).toLocaleString();
  if (val >= 100) return val.toFixed(1);
  if (val >= 10) return val.toFixed(1);
  if (val > 0 && val < 0.01) return "<0.01";
  return val.toFixed(2);
}

function fmtSignedPct(val: number): string {
  if (Math.abs(val) < 0.05) return "0.0%";
  return `${val > 0 ? "+" : ""}${val.toFixed(1)}%`;
}

function pctTone(val: number | null): "is-up" | "is-down" | "is-flat" {
  if (val == null || Math.abs(val) < 0.05) return "is-flat";
  return val > 0 ? "is-up" : "is-down";
}

function fmtDayCaption(daysAgo: number, isKo: boolean): string {
  if (daysAgo === 0) return isKo ? "오늘" : "Today";
  if (daysAgo === 1) return isKo ? "어제" : "1d ago";
  return isKo ? `${daysAgo}일 전` : `${daysAgo}d ago`;
}

export const PriceTrendModal: React.FC<PriceTrendModalProps> = ({
  lang,
  itemName,
  league,
  sparkline,
  totalChange7d,
  currencies,
  anchorEpochSec,
  listingCount,
  onClose,
}) => {
  const isKo = lang === "ko";
  const t = (ko: string, en: string) => (isKo ? ko : en);
  const gradId = useId();

  const [selectedUnit, setSelectedUnit] = useState<TrendCurrencyUnit>(
    () => currencies[0]?.unit ?? "exalted",
  );

  // 종목 변경 시 유효한 기본 화폐 단위로 동기화
  useEffect(() => {
    if (currencies.length > 0 && !currencies.some((c) => c.unit === selectedUnit)) {
      setSelectedUnit(currencies[0].unit);
    }
  }, [currencies, selectedUnit]);

  // 캡처 단계에서 Esc를 가로채 부모 모달(ItemCompareModal)이 함께 닫히지 않게 한다.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [onClose]);

  const activeCurrency = currencies.find((c) => c.unit === selectedUnit) ?? currencies[0] ?? null;

  const series = useMemo(
    () =>
      buildDailyTrendSeries(
        sparkline,
        activeCurrency?.value ?? null,
        anchorEpochSec,
        totalChange7d,
      ),
    [sparkline, activeCurrency?.value, anchorEpochSec, totalChange7d],
  );

  const [activeIdx, setActiveIdx] = useState<number>(() => Math.max(0, sparkline.length - 1));

  useEffect(() => {
    if (series) {
      setActiveIdx(series.points.length - 1);
    }
  }, [series?.points.length]);

  if (!series) return null;

  const { points, totalChangePct, hasEstimatedPrices, minPrice, maxPrice, minPointIndex, maxPointIndex } = series;
  const clampedIdx = Math.min(Math.max(activeIdx, 0), points.length - 1);
  const activePoint: DailyTrendPoint = points[clampedIdx];
  const trendTone = pctTone(totalChangePct);
  const strokeColor =
    trendTone === "is-up" ? "#7ee098" : trendTone === "is-down" ? "#f08a8a" : "#c8a567";
  const orbMeta = activeCurrency ? ORB_META[activeCurrency.unit] : null;

  // SVG 차트 좌표 계산
  const vbW = 520;
  const vbH = 196;
  const padL = 56;
  const padR = 20;
  const padT = 18;
  const padB = 28;
  const plotW = vbW - padL - padR;
  const plotH = vbH - padT - padB;

  const rawValues = points.map((p) => (hasEstimatedPrices ? (p.estimatedPrice as number) : p.pctFromStart));
  const dataMin = Math.min(...rawValues);
  const dataMax = Math.max(...rawValues);
  let yMin = dataMin;
  let yMax = dataMax;
  if (Math.abs(yMax - yMin) < 1e-9) {
    const pad = hasEstimatedPrices ? Math.max(Math.abs(yMax) * 0.12, 0.5) : 5;
    yMin = hasEstimatedPrices ? Math.max(0, yMin - pad) : yMin - pad;
    yMax = yMax + pad;
  } else {
    const span = yMax - yMin;
    yMin = hasEstimatedPrices ? Math.max(0, yMin - span * 0.14) : yMin - span * 0.14;
    yMax = yMax + span * 0.14;
  }
  const ySpan = yMax - yMin || 1;

  const xOf = (idx: number) =>
    points.length === 1 ? padL + plotW / 2 : padL + (idx / (points.length - 1)) * plotW;
  const yOf = (val: number) => padT + plotH - ((val - yMin) / ySpan) * plotH;

  const coords = points.map((p, i) => ({
    x: xOf(i),
    y: yOf(rawValues[i]),
    point: p,
  }));

  const linePointsAttr = coords.map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
  const baselineY = padT + plotH;
  const areaPointsAttr = `${coords[0].x.toFixed(1)},${baselineY.toFixed(1)} ${linePointsAttr} ${coords[coords.length - 1].x.toFixed(1)},${baselineY.toFixed(1)}`;

  const yTicks = [0, 1, 2, 3].map((step) => {
    const ratio = step / 3;
    const val = yMin + (1 - ratio) * ySpan;
    const y = padT + ratio * plotH;
    return {
      y,
      label: hasEstimatedPrices ? fmtPrice(val) : `${val > 0 ? "+" : ""}${val.toFixed(0)}%`,
    };
  });

  const activeCoord = coords[clampedIdx];
  const tableRowsNewestFirst = [...points].reverse();
  const isEarlyLeagueWindow = points.length < 7;

  return createPortal(
    <div
      className="ov-trend-backdrop"
      onClick={(e) => {
        e.stopPropagation();
        onClose();
      }}
    >
      <div
        className="ov-trend-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="ov-trend-modal-title"
        onClick={(e) => e.stopPropagation()}
      >
        {/* 헤더 */}
        <div className="ov-trend-head">
          <div className="ov-trend-head-text">
            <strong id="ov-trend-modal-title" className="ov-trend-title">
              {itemName}
            </strong>
            <span className="ov-trend-sub">
              {[
                league || null,
                t(`최근 ${points.length}일 일자별 추이`, `Last ${points.length} days`),
                listingCount != null && listingCount > 0
                  ? t(`매물 ${listingCount.toLocaleString()}건`, `${listingCount.toLocaleString()} listings`)
                  : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          </div>
          <div className="ov-trend-head-actions">
            {currencies.length > 1 && (
              <div className="ov-seg" role="group" aria-label={t("차트 화폐 단위", "Chart currency unit")}>
                {currencies.map((c) => {
                  const meta = ORB_META[c.unit];
                  return (
                    <button
                      key={c.unit}
                      type="button"
                      className={`ov-seg-btn ov-trend-unit-btn ${selectedUnit === c.unit ? "is-active" : ""}`}
                      aria-pressed={selectedUnit === c.unit}
                      onClick={() => setSelectedUnit(c.unit)}
                    >
                      <img src={meta.icon} alt="" width={18} height={18} className="ov-trend-unit-icon" />
                      <span>{isKo ? meta.shortKo : meta.shortEn}</span>
                    </button>
                  );
                })}
              </div>
            )}
            <button
              type="button"
              className="ov-trend-close"
              onClick={onClose}
              aria-label={t("닫기", "Close")}
              title={t("닫기 (Esc)", "Close (Esc)")}
            >
              <X size={15} />
            </button>
          </div>
        </div>

        {/* KPI 4지표 요약 스트립 */}
        <div className="ov-trend-kpis">
          <div className="ov-trend-kpi">
            <span className="ov-trend-kpi-k">{t("현재 시세", "Current")}</span>
            <span className="ov-trend-kpi-v">
              {activeCurrency && orbMeta ? (
                <>
                  <span>{fmtPrice(activeCurrency.value)}</span>
                  <img src={orbMeta.icon} alt={isKo ? orbMeta.ko : orbMeta.en} width={18} height={18} />
                </>
              ) : (
                "—"
              )}
            </span>
          </div>
          <div className="ov-trend-kpi">
            <span className="ov-trend-kpi-k">{t(`${points.length}일 변동`, `${points.length}d Change`)}</span>
            <span className={`ov-trend-kpi-v ${trendTone}`}>{fmtSignedPct(totalChangePct)}</span>
          </div>
          <div className="ov-trend-kpi">
            <span className="ov-trend-kpi-k">
              {t("기간 최고", "High")}
              {maxPointIndex != null ? ` (${points[maxPointIndex].dateLabel})` : ""}
            </span>
            <span className="ov-trend-kpi-v">
              {hasEstimatedPrices && maxPrice != null && orbMeta ? (
                <>
                  <span>{fmtPrice(maxPrice)}</span>
                  <img src={orbMeta.icon} alt="" width={18} height={18} />
                </>
              ) : maxPointIndex != null ? (
                fmtSignedPct(points[maxPointIndex].pctFromStart)
              ) : (
                "—"
              )}
            </span>
          </div>
          <div className="ov-trend-kpi">
            <span className="ov-trend-kpi-k">
              {t("기간 최저", "Low")}
              {minPointIndex != null ? ` (${points[minPointIndex].dateLabel})` : ""}
            </span>
            <span className="ov-trend-kpi-v">
              {hasEstimatedPrices && minPrice != null && orbMeta ? (
                <>
                  <span>{fmtPrice(minPrice)}</span>
                  <img src={orbMeta.icon} alt="" width={18} height={18} />
                </>
              ) : minPointIndex != null ? (
                fmtSignedPct(points[minPointIndex].pctFromStart)
              ) : (
                "—"
              )}
            </span>
          </div>
        </div>

        {/* 선택된 일자 상세 읽기 바 */}
        <div className="ov-trend-readout" aria-live="polite">
          <span className="ov-trend-readout-date">
            {activePoint.dateLabel} ({fmtDayCaption(activePoint.daysAgo, isKo)})
          </span>
          <span className="ov-trend-readout-price">
            {activePoint.estimatedPrice != null && orbMeta ? (
              <>
                <strong>{fmtPrice(activePoint.estimatedPrice)}</strong>
                <img src={orbMeta.icon} alt="" width={18} height={18} />
              </>
            ) : (
              <strong>{fmtSignedPct(activePoint.pctFromStart)}</strong>
            )}
          </span>
          <span className="ov-trend-readout-deltas">
            {activePoint.pctFromPrev != null ? (
              <span className={pctTone(activePoint.pctFromPrev)}>
                {t("전일 대비", "DoD")} {fmtSignedPct(activePoint.pctFromPrev)}
              </span>
            ) : (
              <span className="is-flat">{t("기준일", "Baseline")}</span>
            )}
            <span className="ov-trend-dot">·</span>
            <span className={pctTone(activePoint.pctFromStart)}>
              {t("누적", "Cum.")} {fmtSignedPct(activePoint.pctFromStart)}
            </span>
          </span>
        </div>

        {/* 인터랙티브 SVG 일자별 추이 차트 */}
        <div className="ov-trend-chart-wrap">
          <svg
            className="ov-trend-svg"
            viewBox={`0 0 ${vbW} ${vbH}`}
            role="img"
            aria-label={t(
              `${itemName} 최근 ${points.length}일 시세 추이 차트`,
              `${itemName} ${points.length}-day price trend chart`,
            )}
          >
            <defs>
              <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={strokeColor} stopOpacity="0.28" />
                <stop offset="100%" stopColor={strokeColor} stopOpacity="0.01" />
              </linearGradient>
            </defs>

            {/* Y축 그리드선 및 눈금 */}
            {yTicks.map((tick, idx) => (
              <g key={idx}>
                <line
                  x1={padL}
                  y1={tick.y}
                  x2={vbW - padR}
                  y2={tick.y}
                  stroke="rgba(255, 255, 255, 0.08)"
                  strokeDasharray={idx === yTicks.length - 1 ? undefined : "2 3"}
                />
                <text
                  x={padL - 8}
                  y={tick.y + 3.5}
                  textAnchor="end"
                  className="ov-trend-axis-txt"
                >
                  {tick.label}
                </text>
              </g>
            ))}

            {/* 영역 채움 + 추세선 */}
            <polygon points={areaPointsAttr} fill={`url(#${gradId})`} />
            <polyline
              fill="none"
              stroke={strokeColor}
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              points={linePointsAttr}
            />

            {/* 활성 일자 수직 크로스헤어 */}
            <line
              x1={activeCoord.x}
              y1={padT}
              x2={activeCoord.x}
              y2={baselineY}
              stroke="rgba(230, 203, 148, 0.36)"
              strokeDasharray="3 3"
            />

            {/* 포인트 노드 + X축 날짜 라벨 + 컬럼 호버 히트 영역 */}
            {coords.map((c, idx) => {
              const isSelected = idx === clampedIdx;
              const prevX = idx > 0 ? coords[idx - 1].x : padL;
              const nextX = idx < coords.length - 1 ? coords[idx + 1].x : vbW - padR;
              const hitX = idx === 0 ? padL : (prevX + c.x) / 2;
              const hitRight = idx === coords.length - 1 ? vbW - padR : (c.x + nextX) / 2;
              const showXLabel =
                points.length <= 8 || idx === 0 || idx === points.length - 1 || idx % 2 === 0;
              return (
                <g key={c.point.dateIso}>
                  {isSelected && (
                    <circle
                      cx={c.x}
                      cy={c.y}
                      r={9}
                      fill={strokeColor}
                      fillOpacity={0.18}
                    />
                  )}
                  <circle
                    cx={c.x}
                    cy={c.y}
                    r={isSelected ? 5 : 3.5}
                    fill={isSelected ? "#fbf0d0" : strokeColor}
                    stroke={isSelected ? strokeColor : "#111015"}
                    strokeWidth={isSelected ? 2 : 1.5}
                  />
                  {showXLabel && (
                    <text
                      x={c.x}
                      y={vbH - 8}
                      textAnchor={idx === 0 ? "start" : idx === points.length - 1 ? "end" : "middle"}
                      className={`ov-trend-axis-txt ${isSelected ? "is-active" : ""}`}
                    >
                      {c.point.dateLabel}
                    </text>
                  )}
                  <rect
                    x={hitX}
                    y={padT}
                    width={Math.max(12, hitRight - hitX)}
                    height={plotH + padB}
                    fill="transparent"
                    style={{ cursor: "pointer" }}
                    onMouseEnter={() => setActiveIdx(idx)}
                    onClick={() => setActiveIdx(idx)}
                  />
                </g>
              );
            })}
          </svg>
        </div>

        {/* 일자별 추이 표 (최신일 상단, 행 호버·클릭 시 차트 연동) */}
        <div className="ov-trend-table-wrap">
          <table className="ov-trend-table">
            <thead>
              <tr>
                <th>{t("일자", "Date")}</th>
                <th className="is-num">{t("추정 시세", "Est. Price")}</th>
                <th className="is-num">{t("전일 대비", "DoD")}</th>
                <th className="is-num">{t("기준일 대비", "vs Start")}</th>
              </tr>
            </thead>
            <tbody>
              {tableRowsNewestFirst.map((p) => {
                const isSelected = p.index === clampedIdx;
                return (
                  <tr
                    key={p.dateIso}
                    className={isSelected ? "is-active" : undefined}
                    onMouseEnter={() => setActiveIdx(p.index)}
                    onClick={() => setActiveIdx(p.index)}
                  >
                    <td>
                      <span className="ov-trend-td-date">{p.dateLabel}</span>
                      <span className="ov-trend-td-rel">{fmtDayCaption(p.daysAgo, isKo)}</span>
                    </td>
                    <td className="is-num">
                      {p.estimatedPrice != null && orbMeta ? (
                        <span className="ov-trend-td-price">
                          <span>{fmtPrice(p.estimatedPrice)}</span>
                          <img src={orbMeta.icon} alt="" width={18} height={18} />
                        </span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className={`is-num ${pctTone(p.pctFromPrev)}`}>
                      {p.pctFromPrev != null ? fmtSignedPct(p.pctFromPrev) : "—"}
                    </td>
                    <td className={`is-num ${pctTone(p.pctFromStart)}`}>
                      {p.index === 0 ? t("기준일", "Start") : fmtSignedPct(p.pctFromStart)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {/* 정직한 출처·집계 기간 안내 */}
        <p className="ov-trend-footnote">
          {t(
            "최근 일자별 변동률(%)과 현재 시세를 기준으로 역산한 참고 추이입니다.",
            "Daily estimates reconstructed from recent daily change (%) anchored to the current quote.",
          )}
          {isEarlyLeagueWindow &&
            ` ${t(
              `신규 리그 초반 또는 집계 부족으로 현재 ${points.length}일치 데이터만 표시됩니다.`,
              `Only ${points.length} days are currently available in this league window.`,
            )}`}
        </p>
      </div>
    </div>,
    document.body,
  );
};
