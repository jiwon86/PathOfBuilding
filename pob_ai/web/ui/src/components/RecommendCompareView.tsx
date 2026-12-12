// PoB 첨부 후 빠른 핵심 1안 추천 + 다각도 빌드 방향성 제시(및 선택적 3안 비교) 대시보드

import React, { useMemo, useRef, useState } from "react";
import {
  Check,
  Compass,
  Copy,
  Download,
  ExternalLink,
  FileCode2,
  GitCompare,
  HeartPulse,
  Info,
  Play,
  Shield,
  Scale,
  Flame,
  Upload,
  X,
  Zap,
} from "lucide-react";
import { api } from "../api";
import { useCompactWorkspace } from "./TabDetailSurface";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import {
  parseRecommendEquipmentItem,
  translateDamageMetric,
  translateRecommendDirection,
  translateRecommendProgress,
  translateRecommendReason,
  translateRecommendSlot,
} from "../recommendI18n";
import type {
  RecommendDirectionEvidence,
  RecommendDirectionId,
  RecommendJobSnapshot,
  RecommendMode,
  RecommendRequestOptions,
  ServerCapacity,
  VariantResult,
} from "../types";

interface Props {
  sessionName: string;
  game: "poe1" | "poe2";
  job: RecommendJobSnapshot | null;
  startError?: string | null;
  serverCapacity?: ServerCapacity | null;
  onDismissStartError?: () => void;
  compact?: boolean;
  selectedVariantId?: string | null;
  onSelectVariant?: (variant: VariantResult) => void;
  onStartRecommend: (opts: RecommendRequestOptions) => void;
  onOpenVariant: (variant: VariantResult) => void;
  onShowTreeDiff: (variant: VariantResult) => void;
}

const DIRECTION_META: Record<
  RecommendDirectionId,
  {
    labelKo: string;
    labelEn: string;
    subtitleKo: string;
    subtitleEn: string;
    icon: React.ReactNode;
    accent: string;
  }
> = {
  balanced: {
    labelKo: "균형 핵심안 (Balanced)",
    labelEn: "Balanced Core",
    subtitleKo: "화력·생존·경고 해소를 균형 있게 개선하는 빠른 1안",
    subtitleEn: "Fast single upgrade balancing DPS, EHP, and warning fixes",
    icon: <Scale size={15} color="#c8a567" />,
    accent: "#c8a567",
  },
  damage: {
    labelKo: "화력 특화 (Damage)",
    labelEn: "Damage Focus",
    subtitleKo: "주력 스킬 DPS와 공격 효율을 최우선으로 끌어올리는 1안",
    subtitleEn: "Prioritizes primary skill DPS and offensive scaling",
    icon: <Flame size={15} color="#d96b43" />,
    accent: "#d96b43",
  },
  defence: {
    labelKo: "생존 보강 (Defence)",
    labelEn: "Defence Focus",
    subtitleKo: "EHP(유효체력)·최대 허용 피해·저항 안정화를 최우선하는 1안",
    subtitleEn: "Prioritizes TotalEHP, max hit taken, and resistance caps",
    icon: <Shield size={15} color="#5eaec2" />,
    accent: "#5eaec2",
  },
  sustain: {
    labelKo: "유지력 · 자원 (Sustain)",
    labelEn: "Sustain & Recovery",
    subtitleKo: "생명력/보호막 회복·마나·스피릿 유지력을 보완하는 1안",
    subtitleEn: "Improves recovery, leech/regen, mana, and spirit headroom",
    icon: <HeartPulse size={15} color="#6ec47e" />,
    accent: "#6ec47e",
  },
  efficiency: {
    labelKo: "효율 최적화 (Efficiency)",
    labelEn: "Efficiency",
    subtitleKo: "패시브 포인트·슬롯 대비 상승 효율이 가장 높은 1안",
    subtitleEn: "Maximizes gain per passive point and slot investment",
    icon: <Zap size={15} color="#d9bd54" />,
    accent: "#d9bd54",
  },
};

function fmtEvidenceValue(ev: RecommendDirectionEvidence): string {
  const num = fmtNum(ev.value);
  if (!ev.unit) return num;
  if (ev.unit === "%") return `${ev.value > 0 && ev.kind === "probe" ? "+" : ""}${num}%`;
  return `${num} ${ev.unit}`;
}

const VARIANT_META: Record<
  string,
  {
    titleKo: string;
    titleEn: string;
    subtitleKo: string;
    subtitleEn: string;
    icon: React.ReactNode;
    cls: string;
  }
> = {
  safe: {
    titleKo: "1. 안정·생존 우선형 (Safe)",
    titleEn: "1. Safe / Survival-First",
    subtitleKo: "최소 교체·코어 보존 · 생존/저항/경고 해소 우선",
    subtitleEn: "Minimal swaps · core preserved · prioritizes defence & warning fixes",
    icon: <Shield size={16} color="#38bdf8" />,
    cls: "safe",
  },
  balanced: {
    titleKo: "2. 균형 업그레이드형 (Balanced)",
    titleEn: "2. Balanced Upgrade",
    subtitleKo: "적정 슬롯·리펙 예산 · 화력과 생존의 실전 밸런스",
    subtitleEn: "Moderate respec & gear budget · practical DPS & EHP balance",
    icon: <Scale size={16} color="#e5b869" />,
    cls: "balanced",
  },
  endgame: {
    titleKo: "3. 고화력·엔드게임형 (Endgame)",
    titleEn: "3. Endgame Power",
    subtitleKo: "확대 예산 · PoB 실측 기준 최대 화력·시너지 극대화",
    subtitleEn: "Full budget · maximizes PoB-measured DPS & synergy",
    icon: <Flame size={16} color="#f43f5e" />,
    cls: "endgame",
  },
};

function fmtNum(val: unknown, nonfinite?: string): string {
  if (val === null || val === undefined) {
    if (nonfinite) return nonfinite === "inf" ? "∞" : nonfinite;
    return "-";
  }
  if (typeof val === "string") return val;
  if (typeof val !== "number" || !Number.isFinite(val)) return String(val);
  if (Math.abs(val) >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`;
  if (Math.abs(val) >= 10_000) return Math.round(val).toLocaleString();
  if (Math.abs(val) >= 100) return val.toFixed(1);
  return val.toFixed(2);
}

function fmtDelta(base: unknown, delta: unknown): { text: string; cls: string } {
  if (typeof delta !== "number" || !Number.isFinite(delta)) {
    return { text: "-", cls: "delta-zero" };
  }
  if (Math.abs(delta) < 1e-6) return { text: "0", cls: "delta-zero" };
  const sign = delta > 0 ? "+" : "";
  const pct =
    typeof base === "number" && base > 0 ? ` (${sign}${((delta / base) * 100).toFixed(1)}%)` : "";
  return {
    text: `${sign}${fmtNum(delta)}${pct}`,
    cls: delta > 0 ? "delta-pos" : "delta-neg",
  };
}

export const RecommendCompareView: React.FC<Props> = ({
  sessionName,
  game,
  job,
  startError = null,
  serverCapacity = null,
  onDismissStartError,
  compact = false,
  selectedVariantId = null,
  onSelectVariant,
  onStartRecommend,
  onOpenVariant,
  onShowTreeDiff,
}) => {
  const { isKo, t } = useI18n();
  const mobile = useCompactWorkspace();
  const [comparisonId, setComparisonId] = useState<string>();
  const { translateGem, translateItemName, translateNodeName, translateStatLine } = useGameI18n();
  const recI18nHelpers = useMemo(
    () => ({ game, translateGem, translateItemName, translateNodeName, translateStatLine }),
    [game, translateGem, translateItemName, translateNodeName, translateStatLine],
  );
  const [maxDivines, setMaxDivines] = useState("");
  const [maxItemDivines, setMaxItemDivines] = useState("");
  const [selectedDirection, setSelectedDirection] = useState<RecommendDirectionId>("balanced");
  const [showBudgetOpts, setShowBudgetOpts] = useState(false);
  const [pricesData, setPricesData] = useState<Record<string, unknown> | null>(null);
  const [pricesLabel, setPricesLabel] = useState<string | null>(null);
  const [pricesErr, setPricesErr] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const priceFileRef = useRef<HTMLInputElement | null>(null);

  const running = job?.status === "queued" || job?.status === "running";
  const result = job?.result ?? null;
  const isSingleMode = (result?.mode ?? "single") === "single" && (result?.variants.length ?? 0) <= 1;
  const activeDirection: RecommendDirectionId =
    (result?.direction as RecommendDirectionId | undefined) ?? selectedDirection;
  const hasPrices = pricesData !== null;
  const variants = result?.variants ?? [];
  const currentComparison = variants.find((variant) => variant.id === comparisonId) ?? variants[0];
  const comparisonVariants = mobile && currentComparison ? [currentComparison] : variants;
  const variantLabel = (variant: VariantResult) => {
    if (isSingleMode) return isKo ? DIRECTION_META[activeDirection].labelKo : DIRECTION_META[activeDirection].labelEn;
    const meta = VARIANT_META[variant.id];
    return meta ? (isKo ? meta.titleKo : meta.titleEn) : variant.id;
  };

  const handlePriceFile = async (file: File | undefined) => {
    if (!file) return;
    setPricesErr(null);
    try {
      const parsed = JSON.parse(await file.text()) as Record<string, unknown>;
      if (!parsed || typeof parsed.league !== "string" || typeof parsed.categories !== "object") {
        throw new Error(
          t(
            "유효한 시세 스냅샷 JSON(league, categories 필수)이 아닙니다",
            "Invalid price snapshot JSON (requires league and categories)",
          ),
        );
      }
      setPricesData(parsed);
      setPricesLabel(`${file.name} (${parsed.league})`);
    } catch (err) {
      setPricesData(null);
      setPricesLabel(null);
      setPricesErr(err instanceof Error ? err.message : String(err));
    }
  };

  const clearPrices = () => {
    setPricesData(null);
    setPricesLabel(null);
    setPricesErr(null);
    setMaxDivines("");
    setMaxItemDivines("");
    if (priceFileRef.current) priceFileRef.current.value = "";
  };

  const copyCode = async (id: string, code: string) => {
    await navigator.clipboard.writeText(code);
    setCopiedId(id);
    setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 2000);
  };

  const downloadCode = (id: string, code: string) => {
    const blob = new Blob([code], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${sessionName.replace(/[^a-zA-Z0-9_-]/g, "_")}_${id}_code.txt`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const buildPriceOpts = () => ({
    pricesData: pricesData ?? undefined,
    maxDivines: hasPrices && maxDivines.trim() ? Number(maxDivines) : undefined,
    maxItemDivines: hasPrices && maxItemDivines.trim() ? Number(maxItemDivines) : undefined,
  });

  const handleLaunch = (
    direction: RecommendDirectionId = selectedDirection,
    mode: RecommendMode = "single",
  ) => {
    setSelectedDirection(direction);
    onStartRecommend({
      ...buildPriceOpts(),
      mode,
      direction,
    });
  };

  const damageLabel = result?.original.damageStat
    ? t(
        `주력 피해 (${translateDamageMetric(result.original.damageStat, true)})`,
        `Primary Damage (${result.original.damageStat})`,
      )
    : t("주력 피해 (DPS)", "Primary Damage (DPS)");

  const statRows: Array<{ key: string; label: string }> = [
    { key: "damage", label: damageLabel },
    { key: "TotalEHP", label: t("EHP (유효체력)", "Total EHP (Effective HP)") },
    { key: "PhysicalMaximumHitTaken", label: t("물리 최대 허용 피해", "Physical Max Hit") },
    { key: "Life", label: t("생명력 (Life)", "Life") },
    { key: "EnergyShield", label: t("에너지 보호막 (ES)", "Energy Shield") },
    ...(game === "poe2"
      ? [{ key: "SpiritUnreserved", label: t("미점유 스피릿 (Spirit)", "Unreserved Spirit") }]
      : []),
    { key: "FireResist", label: t("화염 저항 (%)", "Fire Resist (%)") },
    { key: "ColdResist", label: t("냉기 저항 (%)", "Cold Resist (%)") },
    { key: "LightningResist", label: t("번개 저항 (%)", "Lightning Resist (%)") },
    { key: "ChaosResist", label: t("카오스 저항 (%)", "Chaos Resist (%)") },
  ];

  return (
    <div className="recommend-compare" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {/* 컴팩트 탐색 컨트롤 카드 (슬라이드오버 드로어 최적화) */}
      <div className="stat-card" style={{ padding: 12 }}>
        <div className="advisor-ctrl-head">
          <div className="advisor-dir-pills">
            {(["balanced", "damage", "defence", "sustain", "efficiency"] as RecommendDirectionId[]).map(
              (dirId) => {
                const meta = DIRECTION_META[dirId];
                const isSelected = selectedDirection === dirId;
                const shortLabel = isKo
                  ? dirId === "balanced"
                    ? "균형"
                    : dirId === "damage"
                      ? "화력"
                      : dirId === "defence"
                        ? "생존"
                        : dirId === "sustain"
                          ? "유지력"
                          : "효율"
                  : dirId.charAt(0).toUpperCase() + dirId.slice(1);
                return (
                  <button
                    key={dirId}
                    type="button"
                    disabled={running}
                    aria-pressed={isSelected}
                    className={`btn btn-sm direction-pill ${isSelected ? "is-active" : ""}`}
                    onClick={() => setSelectedDirection(dirId)}
                    title={isKo ? meta.subtitleKo : meta.subtitleEn}
                  >
                    {meta.icon}
                    <span>{shortLabel}</span>
                  </button>
                );
              },
            )}
          </div>

          <div className="advisor-launch-row">
            <button
              className="btn btn-gold btn-sm"
              style={{ flex: 1, justifyContent: "center" }}
              onClick={() => handleLaunch(selectedDirection, "single")}
              disabled={running}
            >
              <Play size={13} />
              {running
                ? t("실측 분석 중...", "Optimizing...")
                : t("빠른 핵심 1안 실행", "Run Fast 1-Variant")}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => handleLaunch("balanced", "variants")}
              disabled={running}
              title={t(
                "안정형·균형형·엔드게임형 3안을 한 번에 모두 탐색 (소요 시간 길음)",
                "Run exhaustive 3-variant search (Safe / Balanced / Endgame; slower)",
              )}
            >
              {t("3안 비교", "3-Variant")}
            </button>
            <button
              type="button"
              className={`btn btn-sm ${showBudgetOpts || hasPrices ? "direction-pill is-active" : ""}`}
              onClick={() => setShowBudgetOpts((v) => !v)}
              title={t("poe.ninja 시세 및 Divine 예산 상한 설정", "Price snapshot & Divine budget options")}
            >
              <Upload size={12} /> {hasPrices ? t("시세 적용됨", "Priced") : t("시세·예산", "Budget")}
            </button>
          </div>

          {(showBudgetOpts || hasPrices) && (
            <div className="advisor-budget-bar">
              <input
                ref={priceFileRef}
                type="file"
                accept=".json,application/json"
                style={{ display: "none" }}
                onChange={(e) => void handlePriceFile(e.target.files?.[0])}
              />
              {pricesLabel ? (
                <span className="pill ok" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                  {pricesLabel}
                  <button
                    type="button"
                    onClick={clearPrices}
                    style={{
                      background: "none",
                      border: "none",
                      color: "inherit",
                      cursor: "pointer",
                      padding: 0,
                      display: "inline-flex",
                    }}
                    title={t("시세 JSON 제거", "Remove price JSON")}
                  >
                    <X size={12} />
                  </button>
                </span>
              ) : (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => priceFileRef.current?.click()}
                  disabled={running}
                >
                  <Upload size={12} /> {t("시세 JSON 첨부", "Attach Price JSON")}
                </button>
              )}
              <input
                className="input-field"
                style={{ width: 105, padding: "4px 7px", fontSize: 12, opacity: hasPrices ? 1 : 0.5 }}
                type="number"
                min={0}
                step="any"
                disabled={!hasPrices || running}
                placeholder={t("총 예산 (Div)", "Max Div")}
                value={maxDivines}
                onChange={(e) => setMaxDivines(e.target.value)}
              />
              <input
                className="input-field"
                style={{ width: 105, padding: "4px 7px", fontSize: 12, opacity: hasPrices ? 1 : 0.5 }}
                type="number"
                min={0}
                step="any"
                disabled={!hasPrices || running}
                placeholder={t("단품 상한 (Div)", "Item Div")}
                value={maxItemDivines}
                onChange={(e) => setMaxItemDivines(e.target.value)}
              />
            </div>
          )}
        </div>
        {pricesErr && (
          <div className="error-banner" style={{ marginTop: 8 }}>
            {pricesErr}
          </div>
        )}

        {/* 추천 서버 대기열 만석 / 요청 제한 안내 */}
        {!running && serverCapacity?.recommendFull && !startError && (
          <div className="capacity-notice-banner" role="status" style={{ marginTop: 10 }}>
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
        )}

        {startError && (
          <div className="capacity-notice-banner is-error" role="alert" style={{ marginTop: 10 }}>
            <strong>{t("현재 빌드 추천을 시작할 수 없습니다", "Unable to start recommendation right now")}</strong>
            <span>{startError}</span>
            <div className="capacity-notice-actions">
              <button
                type="button"
                className="btn"
                onClick={() => {
                  onDismissStartError?.();
                  handleLaunch(selectedDirection, "single");
                }}
              >
                {t("다시 시도", "Retry")}
              </button>
              {onDismissStartError && (
                <button type="button" className="btn ghost" onClick={onDismissStartError}>
                  {t("닫기", "Dismiss")}
                </button>
              )}
            </div>
          </div>
        )}

        {/* 실시간 SSE 진행률 및 공개 서버 대기열 안내 */}
        {job && (
          <div style={{ marginTop: 12 }}>
            {job.status === "queued" && (
              <div className="recommend-queue-banner" role="status">
                <strong>
                  {job.queuePosition && job.queuePosition > 0
                    ? job.queueLength && job.queueLength > 0
                      ? t(
                          `대기열 #${job.queuePosition} / ${job.queueLength}`,
                          `Queue #${job.queuePosition} / ${job.queueLength}`,
                        )
                      : t(`대기열 #${job.queuePosition}`, `Queue #${job.queuePosition}`)
                    : t("추천 워커 대기 중", "Waiting for worker")}
                </strong>
                <span>
                  {t(
                    "현재 다른 빌드를 실측 분석 중입니다. 순서가 되면 자동으로 시작됩니다.",
                    "Another build is being analyzed. Your run will start automatically when ready.",
                  )}
                </span>
              </div>
            )}
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
              <span
                className={`pill recommend-job-state ${
                  job.status === "finished"
                    ? "ok"
                    : job.status === "failed"
                      ? "error"
                      : "caution"
                }`}
              >
                {job.status === "queued"
                  ? job.queuePosition && job.queuePosition > 0
                    ? t(`대기 중 (#${job.queuePosition})`, `Queued (#${job.queuePosition})`)
                    : t("대기 중", "Queued")
                  : job.status === "running"
                    ? t("분석 중", "Running")
                    : job.status === "finished"
                      ? t("완료", "Finished")
                      : t("실패", "Failed")}
              </span>
              <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                Job #{job.jobId} · {t(`이벤트 ${job.progress.length}건`, `${job.progress.length} events`)}
              </span>
            </div>
            <div className="progress-log">
              {job.progress.map((ev) => {
                const rawMsg = String(ev.data.message || ev.data.error || ev.event);
                const localizedMsg = translateRecommendProgress(rawMsg, recI18nHelpers, isKo);
                const variantTag = ev.data.variantId
                  ? isKo
                    ? ev.data.variantId === "safe"
                      ? "[안정형] "
                      : ev.data.variantId === "balanced"
                        ? "[균형형] "
                        : ev.data.variantId === "endgame"
                          ? "[엔드게임] "
                          : `[${String(ev.data.variantId).toUpperCase()}] `
                    : `[${String(ev.data.variantId).toUpperCase()}] `
                  : "";
                return (
                  <div key={ev.seq}>
                    [{ev.seq}] {variantTag}
                    {localizedMsg}
                  </div>
                );
              })}
            </div>
            {job.error && (
              <div className="error-banner" style={{ marginTop: 8 }}>
                {isKo
                  ? job.error
                  : job.error.includes("계산 슬롯")
                    ? "All PoB calculation slots are currently busy due to high traffic. Please try again shortly."
                    : job.error.includes("서버 종료")
                      ? "Queued recommendation stopped because the server is restarting. Please try again."
                      : job.error === "추천 작업이 중단되었습니다"
                        ? "The recommendation job was interrupted. Please try again."
                        : job.error}
              </div>
            )}
          </div>
        )}
      </div>

      {/* 원본 vs 추천안 통합 스탯 비교표 + 다각도 방향성 카드 */}
      {result && (
        <>
          <div className="stat-card" style={{ padding: 14, overflowX: "auto" }}>
            <h4 style={{ marginBottom: 10 }}>
              {isSingleMode
                ? t(
                    `원본 대비 추천 1안 핵심 수치 비교 (${DIRECTION_META[activeDirection]?.labelKo ?? activeDirection})`,
                    `Original vs. Primary Upgrade (${DIRECTION_META[activeDirection]?.labelEn ?? activeDirection})`,
                  )
                : t(
                    "원본 대비 3개 추천안 핵심 수치 비교표",
                    "Original vs. 3 Variants Stat Comparison",
                  )}
            </h4>
            {mobile && variants.length > 1 && (
              <label className="compare-variant-choice">
                {t("비교할 추천안", "Variant to compare")}
                <select value={currentComparison.id} onChange={(event) => setComparisonId(event.target.value)}>
                  {variants.map((variant) => <option key={variant.id} value={variant.id}>{variantLabel(variant)}</option>)}
                </select>
              </label>
            )}
            <table className="cmp-table">
              <thead>
                <tr>
                  <th>{t("지표", "Metric")}</th>
                  <th>{t("원본 (Original)", "Original")}</th>
                  {comparisonVariants.map((v) => <th scope="col" key={v.id}>{variantLabel(v)}</th>)}
                </tr>
              </thead>
              <tbody>
                {statRows.map((row) => {
                  const baseVal = result.original.stats[row.key];
                  const baseNonfinite = result.original.nonfinite?.[row.key];
                  return (
                    <tr key={row.key}>
                      <td style={{ color: "var(--text-muted)" }}>{row.label}</td>
                      <td style={{ fontWeight: 700 }}>{fmtNum(baseVal, baseNonfinite)}</td>
                      {comparisonVariants.map((v) => {
                        const d = fmtDelta(baseVal, v.delta[row.key]);
                        return (
                          <td key={v.id}>
                            <div style={{ fontWeight: 700 }}>
                              {fmtNum(v.stats[row.key], v.nonfinite?.[row.key])}
                            </div>
                            <div className={d.cls} style={{ fontSize: 11 }}>
                              {d.text}
                            </div>
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
                <tr>
                  <td style={{ color: "var(--text-muted)" }}>
                    {t("예상 지출 (Divine)", "Estimated Cost (Div)")}
                  </td>
                  <td>-</td>
                  {comparisonVariants.map((v) => (
                    <td key={v.id}>
                      {v.spent_divines === null
                        ? t("미지정", "Unpriced")
                        : `${v.spent_divines.toFixed(1)} Div`}
                    </td>
                  ))}
                </tr>
                <tr>
                  <td style={{ color: "var(--text-muted)" }}>
                    {t("PoB 차단 경고", "PoB Blocking Warnings")}
                  </td>
                  <td>
                    {t(
                      `${result.original.warnings.length}건`,
                      `${result.original.warnings.length}`,
                    )}
                  </td>
                  {comparisonVariants.map((v) => (
                    <td key={v.id}>
                      <span className={`pill ${v.warnings.length === 0 ? "ok" : "error"}`}>
                        {t(`${v.warnings.length}건`, `${v.warnings.length}`)}
                      </span>
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>

          {/* 추천안 상세 변경점 카드 */}
          <div className={compact || isSingleMode ? "variant-stack" : "variant-grid"}>
            {result.variants.map((v) => {
              const dirMeta = isSingleMode ? DIRECTION_META[activeDirection] : undefined;
              const meta = VARIANT_META[v.id];
              const cardTitle = dirMeta
                ? isKo
                  ? dirMeta.labelKo
                  : dirMeta.labelEn
                : meta
                  ? isKo
                    ? meta.titleKo
                    : meta.titleEn
                  : v.id;
              const cardSubtitle = dirMeta
                ? isKo
                  ? dirMeta.subtitleKo
                  : dirMeta.subtitleEn
                : meta
                  ? isKo
                    ? meta.subtitleKo
                    : meta.subtitleEn
                  : v.scope;
              const cardIcon = dirMeta?.icon ?? meta?.icon ?? <Scale size={16} />;
              const cardCls = meta?.cls ?? "balanced";
              const isSelectedCard = selectedVariantId === v.id;
              const treeAdded = v.changes?.tree?.allocated ?? [];
              const treeRefunded = v.changes?.tree?.refunded ?? [];
              const eqChanges = v.changes?.equipment ?? [];
              const supAdded = v.changes?.supports?.added ?? [];
              const supRemoved = v.changes?.supports?.removed ?? [];
              const auxAdded = v.changes?.auxiliary_skills?.added ?? [];
              const auxRemoved = v.changes?.auxiliary_skills?.removed ?? [];
              const gemAdded = v.changes?.gems?.added ?? [];
              const gemRemoved = v.changes?.gems?.removed ?? [];
              const runeChanges = v.changes?.runes ?? [];

              return (
                <div
                  key={v.id}
                  className={`variant-card ${cardCls} ${isSelectedCard ? "is-selected" : ""}`}
                  style={onSelectVariant ? { cursor: "pointer" } : undefined}
                  onClick={() => onSelectVariant?.(v)}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                    <div>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 800 }}>
                        {cardIcon}
                        <span>{cardTitle}</span>
                      </div>
                      <div style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 2 }}>
                        {cardSubtitle}
                      </div>
                    </div>
                    <span className={`pill ${v.improved ? "ok" : "caution"}`}>
                      {v.improved ? t("개선됨", "Improved") : t("원본 유지", "Retained")}
                    </span>
                  </div>

                  {v.reason && (
                    <div
                      style={{
                        fontSize: 12,
                        color: "#cbd5e1",
                        background: "rgba(255,255,255,0.03)",
                        padding: "6px 8px",
                        borderRadius: 6,
                      }}
                    >
                      {translateRecommendReason(v.reason, recI18nHelpers, isKo)}
                    </div>
                  )}

                  {/* 변경점 요약 */}
                  <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 12 }}>
                    <div>
                      <strong style={{ color: "var(--gold)" }}>
                        {t("패시브 트리:", "Passive Tree:")}
                      </strong>{" "}
                      <span className="delta-pos">
                        +{treeAdded.length} {t("할당", "alloc")}
                      </span>{" "}
                      /{" "}
                      <span className="delta-neg">
                        -{treeRefunded.length} {t("회수", "refund")}
                      </span>
                    </div>

                    {eqChanges.length > 0 && (() => {
                      const parsedEq = eqChanges.slice(0, 6).map((c) => ({
                        change: c,
                        before: parseRecommendEquipmentItem(c.before, c.slot, recI18nHelpers, isKo),
                        after: parseRecommendEquipmentItem(c.after, c.slot, recI18nHelpers, isKo),
                      }));
                      const hasSyntheticGear = parsedEq.some(
                        (row) => row.after.isSyntheticRare || row.after.isSyntheticMagic,
                      );
                      const isEndgameTier = v.id === "endgame";
                      return (
                        <div>
                          <strong style={{ color: "var(--gold)" }}>
                            {t(`장비 변경 (${eqChanges.length}건)`, `Gear Changes (${eqChanges.length})`)}
                          </strong>
                          <ul className="rec-gear-list">
                            {parsedEq.map(({ change: c, before, after }, idx) => {
                              const isSynthetic = after.isSyntheticRare || after.isSyntheticMagic;
                              const modLines = [...after.implicits, ...after.explicits];
                              return (
                                <li key={idx} className="rec-gear-row">
                                  <div className="rec-gear-line">
                                    <strong>{translateRecommendSlot(c.slot, isKo)}</strong>:{" "}
                                    <span>{before.displayName}</span> →{" "}
                                    <strong className={after.isSyntheticRare ? "rec-rare-name" : undefined}>
                                      {after.displayName}
                                    </strong>
                                    {after.isSyntheticRare && (
                                      <span
                                        className="rec-synthetic-badge"
                                        title={t(
                                          "거래소 실매물이 아니라 PoB 어픽스 풀에서 빌드 효율이 가장 높은 목표 옵션 조합으로 자동 생성된 가상 희귀 장비입니다.",
                                          "Synthetic target rare crafted from PoB's affix pool (not a live trade listing).",
                                        )}
                                      >
                                        {t("목표 희귀 (가상 크래프팅)", "Target Rare (Crafted)")}
                                        {after.itemLevel ? ` · ilvl ${after.itemLevel}` : ""}
                                      </span>
                                    )}
                                    {!after.isSyntheticRare && after.isSyntheticMagic && (
                                      <span className="rec-synthetic-badge is-magic">
                                        {t("목표 마법 (가상 크래프팅)", "Target Magic (Crafted)")}
                                      </span>
                                    )}
                                  </div>
                                  {isSynthetic && modLines.length > 0 && (
                                    <details
                                      className="rec-rare-mods"
                                      onClick={(e) => e.stopPropagation()}
                                    >
                                      <summary>
                                        {t(
                                          `목표 옵션 보기 (${modLines.length}줄)`,
                                          `View target affixes (${modLines.length} lines)`,
                                        )}
                                      </summary>
                                      <ul>
                                        {modLines.map((line, mIdx) => (
                                          <li key={mIdx}>{line}</li>
                                        ))}
                                      </ul>
                                    </details>
                                  )}
                                </li>
                              );
                            })}
                          </ul>
                          {hasSyntheticGear && (
                            <div
                              className="rec-synthetic-guide"
                              role="note"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <Info size={13} className="rec-synthetic-guide-icon" />
                              <div>
                                <strong>
                                  {t("추천 희귀·마법 장비 생성 기준 안내", "How Recommended Rare/Magic Gear Is Generated")}
                                </strong>
                                <p>
                                  {isEndgameTier
                                    ? t(
                                        "거래소 실매물이 아니라 PoB 어픽스 풀 기준(ilvl 86 · 1티어 최상급 롤 · 작업대/엘드리치 포함)으로 현재 빌드 효율을 극대화하는 종결 목표 옵션 예시입니다. 거래소에서 동일 매물을 찾기보다 핵심 유효 옵션을 추려 검색하거나 크래프팅 목표치로 참고해 주세요.",
                                        "Not a live trade listing. Synthesized from PoB's affix pool (ilvl 86 · T1 max roll · bench/eldritch enabled) as an endgame target template. Use its key mods as a trade filter or crafting target.",
                                      )
                                    : t(
                                        "거래소 실매물이 아니라 PoB 어픽스 풀 기준(기본 ilvl 84 · 2티어 · 중간 롤 50% · 접두 3 / 접미 3)으로 현재 빌드 효율을 가장 크게 올리는 목표 옵션 예시입니다. 옵션 전체를 그대로 거래소에 검색하기보다 핵심 유효 옵션 2~3개를 추려 검색하거나 크래프팅 가이드로 활용해 주세요.",
                                        "Not a live trade listing. Synthesized from PoB's affix pool (default ilvl 84 · Tier 2 · mid roll 50% · 3 prefixes / 3 suffixes) to maximize your build's efficiency. Pick the top 2–3 core mods for trade search or use it as a crafting guide.",
                                      )}
                                </p>
                              </div>
                            </div>
                          )}
                        </div>
                      );
                    })()}

                    {runeChanges.length > 0 && (
                      <div>
                        <strong style={{ color: "var(--spirit)" }}>
                          {t(
                            `PoE2 룬 변경 (${runeChanges.length}건)`,
                            `PoE2 Rune Changes (${runeChanges.length})`,
                          )}
                        </strong>
                        <ul style={{ margin: "4px 0 0 16px", padding: 0 }}>
                          {runeChanges.slice(0, 5).map((r, idx) => (
                            <li key={idx}>
                              <strong>{translateRecommendSlot(r.slot, isKo)}</strong>:{" "}
                              {(r.after ?? []).length > 0
                                ? (r.after ?? [])
                                    .map((name) => translateItemName(game, name).text)
                                    .join(", ")
                                : t("(비어 있음)", "(Empty)")}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {(supAdded.length > 0 || supRemoved.length > 0) && (
                      <div>
                        <strong style={{ color: "var(--gold)" }}>
                          {t("보조 젬 변경", "Support Gem Changes")}
                        </strong>
                        <ul style={{ margin: "4px 0 0 16px", padding: 0 }}>
                          {supAdded.map((s, idx) => (
                            <li key={`sa-${idx}`} className="delta-pos">
                              + {translateGem(game, s).text}
                            </li>
                          ))}
                          {supRemoved.map((s, idx) => (
                            <li key={`sr-${idx}`} className="delta-neg">
                              - {translateGem(game, s).text}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {(auxAdded.length > 0 || auxRemoved.length > 0) && (
                      <div>
                        <strong style={{ color: "var(--gold)" }}>
                          {t("보조 스킬·버프 변경", "Utility / Buff Changes")}
                        </strong>
                        <ul style={{ margin: "4px 0 0 16px", padding: 0 }}>
                          {auxAdded.slice(0, 5).map((a, idx) => {
                            const raw = String(a.name ?? a.skill ?? JSON.stringify(a));
                            return (
                              <li key={`aa-${idx}`} className="delta-pos">
                                + {translateGem(game, raw).text}
                              </li>
                            );
                          })}
                          {auxRemoved.slice(0, 5).map((a, idx) => {
                            const raw = String(a.name ?? a.skill ?? JSON.stringify(a));
                            return (
                              <li key={`ar-${idx}`} className="delta-neg">
                                - {translateGem(game, raw).text}
                              </li>
                            );
                          })}
                        </ul>
                      </div>
                    )}

                    {(gemAdded.length > 0 || gemRemoved.length > 0) &&
                      supAdded.length === 0 &&
                      auxAdded.length === 0 && (
                        <div>
                          <strong style={{ color: "var(--gold)" }}>
                            {t(
                              `스킬 그룹 변경 (+${gemAdded.length} / -${gemRemoved.length})`,
                              `Skill Group Changes (+${gemAdded.length} / -${gemRemoved.length})`,
                            )}
                          </strong>
                          <ul style={{ margin: "4px 0 0 16px", padding: 0 }}>
                            {gemAdded.slice(0, 4).map((g, idx) => (
                              <li key={`ga-${idx}`} className="delta-pos">
                                +{" "}
                                {(g.gems ?? [])
                                  .map((x) => translateGem(game, x.name).text)
                                  .join(" + ")}
                              </li>
                            ))}
                            {gemRemoved.slice(0, 4).map((g, idx) => (
                              <li key={`gr-${idx}`} className="delta-neg">
                                -{" "}
                                {(g.gems ?? [])
                                  .map((x) => translateGem(game, x.name).text)
                                  .join(" + ")}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                  </div>

                  {/* 액션 버튼 */}
                  <div
                    style={{
                      marginTop: "auto",
                      paddingTop: 8,
                      borderTop: "1px solid var(--border)",
                      display: "flex",
                      gap: 6,
                      flexWrap: "wrap",
                    }}
                  >
                    <button
                      className="btn btn-gold btn-sm"
                      title={t(
                        "현재 원본 빌드는 그대로 유지하고, 이 추천안을 새 탭에서 편집할 수 있게 엽니다",
                        "Keep your original build here and open this recommended build in a new tab",
                      )}
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenVariant(v);
                      }}
                    >
                      <ExternalLink size={13} /> {t("새 탭에서 열기", "Open in New Tab")}
                    </button>
                    <button
                      className={`btn btn-sm ${isSelectedCard ? "btn-gold" : ""}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onShowTreeDiff(v);
                      }}
                    >
                      <GitCompare size={13} /> {t("변경 노드 보기", "Focus Tree Diff")}
                    </button>
                    <button
                      className="btn btn-sm"
                      onClick={(e) => {
                        e.stopPropagation();
                        void copyCode(v.id, v.code);
                      }}
                    >
                      {copiedId === v.id ? <Check size={13} /> : <Copy size={13} />}
                      {copiedId === v.id
                        ? t("복사됨", "Copied")
                        : t("코드 복사", "Copy Code")}
                    </button>
                    <button
                      className="btn btn-sm"
                      onClick={(e) => {
                        e.stopPropagation();
                        downloadCode(v.id, v.code);
                      }}
                    >
                      <Download size={13} /> {t("코드 저장", "Save Code")}
                    </button>
                    {job && (
                      <a
                        className="btn btn-sm"
                        style={{ textDecoration: "none" }}
                        href={api.variantXmlUrl(job.jobId, v.id)}
                        download
                        onClick={(e) => e.stopPropagation()}
                      >
                        <FileCode2 size={13} /> {t("XML 저장", "Save XML")}
                      </a>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          {/* 다각도 빌드 방향성 제안 카드 (클릭 시 해당 방향 1안 즉시 재탐색) */}
          {result.directions && result.directions.length > 0 && (
            <div className="stat-card" style={{ padding: 14 }}>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 8,
                  flexWrap: "wrap",
                  marginBottom: 8,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <Compass size={15} color="var(--gold)" />
                  <h4 style={{ margin: 0 }}>
                    {t(
                      "빌드 확장 방향성 제안 (원하는 방향 클릭 시 1안 즉시 탐색)",
                      "Recommended Build Directions (Click any direction to run a focused upgrade)",
                    )}
                  </h4>
                </div>
                <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                  {t(
                    "※ 시험 수치는 원본 빌드 기준 단일 가상 시험(Probe)이며, 실제 장착 결과는 위 비교표에 표시됩니다.",
                    "※ Probe figures are isolated baseline tests on the original build; equipped results appear in the table above.",
                  )}
                </span>
              </div>

              <div className={compact ? "direction-stack" : "direction-grid"}>
                {result.directions.map((rawDir) => {
                  const dir = translateRecommendDirection(rawDir, recI18nHelpers, isKo);
                  const dirKey = dir.id as RecommendDirectionId;
                  const meta = DIRECTION_META[dirKey];
                  const isCurrentDir = result.direction === dir.id;
                  return (
                    <div
                      key={dir.id}
                      className={`direction-card ${isCurrentDir ? "is-current" : ""}`}
                    >
                      <div className="direction-card-head">
                        <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700 }}>
                          {meta?.icon ?? <Compass size={15} color="var(--gold)" />}
                          <span>{dir.title}</span>
                        </div>
                        {isCurrentDir && (
                          <span className="pill ok">{t("현재 추천안", "Current")}</span>
                        )}
                      </div>

                      <div className="direction-card-basis">{dir.basis}</div>

                      {dir.targets.length > 0 && (
                        <div className="direction-targets">
                          {dir.targets.map((tgt, idx) => (
                            <span key={idx} className="direction-target-chip">
                              {tgt}
                            </span>
                          ))}
                        </div>
                      )}

                      {dir.evidence.length > 0 && (
                        <div className="direction-evidence-list">
                          {dir.evidence.map((ev, idx) => (
                            <div key={idx} className={`direction-evidence-item kind-${ev.kind}`}>
                              <span className="direction-ev-tag">
                                {ev.kind === "probe"
                                  ? t("원본 시험", "Probe")
                                  : t("원본 기준", "Baseline")}
                              </span>
                              <span className="direction-ev-label">{ev.label}</span>
                              <strong className="direction-ev-val">{fmtEvidenceValue(ev)}</strong>
                            </div>
                          ))}
                        </div>
                      )}

                      <div style={{ marginTop: "auto", paddingTop: 6 }}>
                        <button
                          type="button"
                          className={`btn btn-sm ${isCurrentDir ? "" : "btn-gold"}`}
                          disabled={running}
                          onClick={() => handleLaunch(dirKey, "single")}
                        >
                          <Play size={12} />{" "}
                          {isCurrentDir
                            ? t("이 방향 다시 탐색", "Re-run Direction")
                            : t("이 방향으로 1안 생성", "Build This Direction")}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};
