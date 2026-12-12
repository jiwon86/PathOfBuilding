// 상세 계산 · 실측 병목 진단(Calcs & Diagnose) 탭 + 개편된 CombatConfigTab 재노출

import React, { useEffect, useMemo, useState } from "react";
import { Activity, CheckCircle2, ExternalLink, History, Lock, ShieldAlert } from "lucide-react";
import { api } from "../api";
import { useGameI18n } from "../gameI18n";
import { useI18n } from "../i18n";
import { formatFindingBadge, translateFindingMessage } from "../validationI18n";
import type { BuildState, PatchImpactChange, PatchImpactEntry, PatchImpactReport } from "../types";

export { CombatConfigTab as ConfigTab } from "./CombatConfigTab";
export type { ConfigUpdateRequest } from "./CombatConfigTab";

/* ============================================================
   상세 계산 & 실측 병목 진단 탭 (시각 바 차트 + 구조화 카드)
   ============================================================ */

interface StatSpec {
  key: string;
  labelKo: string;
  labelEn: string;
  format?: "num" | "pct" | "multPct" | "int";
}

function formatCalcValue(val: unknown, fmt: StatSpec["format"] = "num"): string {
  if (val === undefined || val === null) return "-";
  if (typeof val !== "number" || !Number.isFinite(val)) return String(val);
  if (fmt === "multPct") {
    const bonus = Math.round((val - 1) * 100);
    return `${bonus >= 0 ? "+" : ""}${bonus}%`;
  }
  if (fmt === "pct") return `${val.toFixed(1)}%`;
  if (fmt === "int") return Math.round(val).toLocaleString();
  if (Math.abs(val) >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`;
  if (Math.abs(val) >= 1_000) return Math.round(val).toLocaleString();
  return val.toFixed(2);
}

interface DiagBranchRow {
  root: number;
  name: string;
  points: number;
  damage_loss_per_point?: number | null;
  ehp_loss_per_point?: number | null;
  loss_per_point?: number | null;
}

interface DiagSlotRow {
  slot: string;
  kind?: string;
  status?: "empty" | "measured" | "partial" | "unsupported" | string;
  item?: string | null;
  damage_loss?: number | null;
  ehp_loss?: number | null;
  contribution?: number | null;
  core?: boolean;
}

interface DiagProbeRow {
  line?: string;
  label?: string;
  damage_gain?: number | null;
  ehp_gain?: number | null;
  phys_max_hit_gain?: number | null;
  [k: string]: unknown;
}

export const CalcsDiagnoseTab: React.FC<{ state: BuildState; readOnly?: boolean }> = ({
  state,
  readOnly = false,
}) => {
  const { isKo, t } = useI18n();
  const { translateGem, translateItemName, translateStatLine } = useGameI18n();
  const [diag, setDiag] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  // 워커 점유 없이 현재 빌드의 패치 변경 영향(장비·젬·패시브 + 미반영 줄)을 자동 조회한다.
  const [impact, setImpact] = useState<PatchImpactReport | null>(null);
  const [impactLoading, setImpactLoading] = useState(false);
  const [impactErr, setImpactErr] = useState<string | null>(null);
  const [impactFrom, setImpactFrom] = useState<string>("");
  const [impactTo, setImpactTo] = useState<string>("");
  const impactRev = state.history?.revision ?? 0;

  useEffect(() => {
    setImpactFrom("");
    setImpactTo("");
  }, [state.sessionId]);

  useEffect(() => {
    if (readOnly) return;
    const ac = new AbortController();
    setImpactLoading(true);
    setImpactErr(null);
    const opts: { from?: string; to?: string; signal: AbortSignal } = { signal: ac.signal };
    if (impactFrom && impactTo && impactFrom !== impactTo) {
      opts.from = impactFrom;
      opts.to = impactTo;
    }
    void api
      .patchImpact(state.sessionId, opts)
      .then((res) => {
        if (!ac.signal.aborted) {
          setImpact(res);
          setImpactLoading(false);
        }
      })
      .catch((e: unknown) => {
        if (ac.signal.aborted) return;
        setImpactErr(e instanceof Error ? e.message : String(e));
        setImpactLoading(false);
      });
    return () => ac.abort();
  }, [state.sessionId, impactRev, impactFrom, impactTo]);

  const formatImpactDirection = (dir: string) => {
    if (dir === "buff") return t("상향", "Buff");
    if (dir === "nerf") return t("하향", "Nerf");
    if (dir === "added") return t("신규", "Added");
    if (dir === "removed") return t("제거", "Removed");
    return t("조정", "Adjusted");
  };

  const formatImpactChangeLine = (ch: PatchImpactChange) => {
    if (isKo && ch.ko) {
      const label = ch.ko.field ? `${ch.ko.field}: ` : "";
      const body =
        ch.ko.before && ch.ko.after
          ? `${ch.ko.before} → ${ch.ko.after}`
          : ch.ko.after || ch.ko.before || "";
      const delta = ch.ko.delta ? ` (${ch.ko.delta})` : "";
      return `${label}${body}${delta}`.trim();
    }
    const label = ch.field ? `${ch.field}: ` : "";
    const before = ch.before !== undefined && ch.before !== null ? String(ch.before) : "";
    const after = ch.after !== undefined && ch.after !== null ? String(ch.after) : "";
    if (before && after) return `${label}${before} → ${after}`;
    return `${label}${after || before}`.trim();
  };

  const dbDetailHref = (entry: PatchImpactEntry) =>
    `/db/${state.game}/${entry.category}/${encodeURIComponent(entry.id)}`;

  const runDiagnose = async () => {
    setLoading(true);
    setErr(null);
    try {
      setDiag(await api.diagnose(state.sessionId));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  };

  const s = state.stats;
  const statGroups: Array<{ title: string; rows: StatSpec[] }> = [
    {
      title: t("공격 지표", "Offence"),
      rows: [
        { key: "FullDPS", labelKo: "전체 합산 DPS (Full DPS)", labelEn: "Full DPS" },
        { key: "CombinedDPS", labelKo: "주력 스킬 DPS", labelEn: "Combined DPS" },
        { key: "TotalDPS", labelKo: "타격 DPS", labelEn: "Hit DPS" },
        { key: "TotalDotDPS", labelKo: "지속 피해 DPS", labelEn: "DoT DPS" },
        { key: "AverageHit", labelKo: "평균 타격 피해", labelEn: "Average Hit" },
        { key: "Speed", labelKo: "초당 공격/시전 횟수", labelEn: "Attack / Cast Rate" },
        { key: "HitChance", labelKo: "명중률", labelEn: "Hit Chance", format: "pct" },
        { key: "CritChance", labelKo: "치명타 확률", labelEn: "Crit Chance", format: "pct" },
        { key: "CritMultiplier", labelKo: "치명타 피해 배율", labelEn: "Crit Multiplier" },
      ],
    },
    {
      title: t("방어 및 경감", "Defence & Mitigation"),
      rows: [
        { key: "TotalEHP", labelKo: "EHP (유효체력)", labelEn: "Total EHP", format: "int" },
        { key: "Life", labelKo: "최대 생명력", labelEn: "Life", format: "int" },
        { key: "EnergyShield", labelKo: "에너지 보호막", labelEn: "Energy Shield", format: "int" },
        { key: "Armour", labelKo: "방어도", labelEn: "Armour", format: "int" },
        { key: "Evasion", labelKo: "회피", labelEn: "Evasion", format: "int" },
        { key: "PhysicalDamageReduction", labelKo: "물리 피해 경감", labelEn: "Phys DR", format: "pct" },
        { key: "EffectiveBlockChance", labelKo: "공격 막기 확률", labelEn: "Block Chance", format: "pct" },
        { key: "EffectiveSpellBlockChance", labelKo: "주문 막기 확률", labelEn: "Spell Block", format: "pct" },
        { key: "EffectiveSpellSuppressionChance", labelKo: "주문 피해 억제", labelEn: "Spell Suppress", format: "pct" },
        ...(state.game === "poe2"
          ? [
              { key: "DeflectChance", labelKo: "편향 확률 (Deflect)", labelEn: "Deflect Chance", format: "pct" as const },
              { key: "DeflectionRating", labelKo: "편향 수치", labelEn: "Deflection Rating", format: "int" as const },
            ]
          : []),
      ],
    },
    {
      title: t("자원 · 유지력 · 기동", "Resources, Recovery & Speed"),
      rows: [
        { key: "ManaUnreserved", labelKo: "비점유 마나", labelEn: "Unreserved Mana", format: "int" },
        { key: "ManaCost", labelKo: "스킬 마나 소모", labelEn: "Mana Cost" },
        { key: "ManaRegenRecovery", labelKo: "마나 초당 재생", labelEn: "Mana Regen /s" },
        { key: "LifeRegenRecovery", labelKo: "생명력 초당 재생", labelEn: "Life Regen /s" },
        { key: "LifeLeechGainRate", labelKo: "생명력 흡수율", labelEn: "Life Leech /s" },
        ...(state.game === "poe2"
          ? [
              { key: "SpiritUnreserved", labelKo: "비점유 정신력", labelEn: "Unreserved Spirit", format: "int" as const },
              { key: "Spirit", labelKo: "최대 정신력", labelEn: "Total Spirit", format: "int" as const },
            ]
          : []),
        { key: "EffectiveMovementSpeedMod", labelKo: "이동 속도 보너스", labelEn: "Movement Speed", format: "multPct" },
        { key: "Str", labelKo: "힘 (Strength)", labelEn: "Strength", format: "int" },
        { key: "Dex", labelKo: "민첩 (Dexterity)", labelEn: "Dexterity", format: "int" },
        { key: "Int", labelKo: "지능 (Intelligence)", labelEn: "Intelligence", format: "int" },
      ],
    },
  ];

  // 단발 최대 허용 피해 시각화 데이터
  const maxHits = [
    { key: "PhysicalMaximumHitTaken", label: t("물리", "Phys"), color: "#c8b79f" },
    { key: "FireMaximumHitTaken", label: t("화염", "Fire"), color: "var(--fire)" },
    { key: "ColdMaximumHitTaken", label: t("냉기", "Cold"), color: "var(--cold)" },
    { key: "LightningMaximumHitTaken", label: t("번개", "Light"), color: "var(--lightning)" },
    { key: "ChaosMaximumHitTaken", label: t("카오스", "Chaos"), color: "var(--chaos)" },
  ].map((row) => ({
    ...row,
    value: Number(s[row.key] ?? 0),
  }));
  const maxHitPeak = Math.max(1, ...maxHits.map((m) => (Number.isFinite(m.value) ? m.value : 0)));

  // 진단 결과 구조화 파싱
  const branchAudit = (diag?.branch_audit ?? null) as { weakest?: DiagBranchRow[] } | null;
  const slotAudit = (diag?.slot_audit ?? null) as DiagSlotRow[] | null;
  const sensitivityRaw = diag?.sensitivity as Record<string, unknown> | DiagProbeRow[] | null;
  const sensitivityProbes: Array<{ label: string; dpsPct: number; ehpPct: number }> = useMemo(() => {
    if (!sensitivityRaw) return [];
    const list: DiagProbeRow[] = Array.isArray(sensitivityRaw)
      ? sensitivityRaw
      : Array.isArray((sensitivityRaw as { probes?: DiagProbeRow[] }).probes)
        ? (sensitivityRaw as { probes: DiagProbeRow[] }).probes
        : [];
    return list
      .map((p) => {
        const label = String(p.line ?? p.label ?? "");
        const dpsPct = typeof p.damage_gain === "number" ? p.damage_gain * 100 : 0;
        const ehpPct = typeof p.ehp_gain === "number" ? p.ehp_gain * 100 : 0;
        return { label, dpsPct, ehpPct };
      })
      .filter((p) => p.label && (Math.abs(p.dpsPct) > 0.05 || Math.abs(p.ehpPct) > 0.05))
      .sort(
        (a, b) =>
          Math.max(Math.abs(b.dpsPct), Math.abs(b.ehpPct)) -
          Math.max(Math.abs(a.dpsPct), Math.abs(a.ehpPct)),
      )
      .slice(0, 8);
  }, [sensitivityRaw]);

  return (
    <div className="calcs-page" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* 단발 최대 허용 피해 (Max Hit Taken) 시각 바 차트 */}
      <div className="stat-card">
        <h4>{t("속성별 단발 최대 허용 피해 (Max Hit Taken)", "Maximum Hit Taken by Damage Type")}</h4>
        <div className="maxhit-bar-grid">
          {maxHits.map((m) => {
            const pct = Number.isFinite(m.value) ? Math.min(100, (m.value / maxHitPeak) * 100) : 100;
            return (
              <div key={m.key} className="maxhit-row">
                <span className="maxhit-label" style={{ color: m.color }}>
                  {m.label}
                </span>
                <div className="maxhit-track">
                  <div
                    className="maxhit-fill"
                    style={{ width: `${Math.max(4, pct)}%`, background: m.color }}
                  />
                </div>
                <strong className="maxhit-val">{formatCalcValue(m.value, "int")}</strong>
              </div>
            );
          })}
        </div>
      </div>

      {/* 3단 핵심 계산 지표 카드 */}
      <div className="variant-grid">
        {statGroups.map((g) => (
          <div key={g.title} className="stat-card">
            <h4>{g.title}</h4>
            {g.rows
              .filter((r) => s[r.key] !== undefined && s[r.key] !== null)
              .map((r) => (
                <div key={r.key} className="stat-row">
                  <span className="k">{isKo ? r.labelKo : r.labelEn}</span>
                  <span className="v">{formatCalcValue(s[r.key], r.format)}</span>
                </div>
              ))}
          </div>
        ))}
      </div>

      {/* 빌드 정직성 검증 카드 */}
      <div className="stat-card">
        <div className="calcs-card-head" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
          <h4 style={{ margin: 0 }}>
            {t("빌드 정직성 검증 (Validation)", "Build Validation Findings")}
          </h4>
          <span className={`pill ${state.validation.canBePlayedAsCalculated ? "ok" : "error"}`}>
            {state.validation.canBePlayedAsCalculated ? (
              <>
                <CheckCircle2 size={12} /> {t("플레이 가능 (오류 0건)", "Playable (0 Errors)")}
              </>
            ) : (
              <>
                <ShieldAlert size={12} /> {t("오류 수정 필요", "Needs Fixes")}
              </>
            )}
          </span>
        </div>
        {state.validation.findings.length === 0 ? (
          <div style={{ color: "var(--good)", fontSize: 12.5 }}>
            {t("검출된 경고나 주의 사항이 없습니다.", "No validation errors or cautions found.")}
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {state.validation.findings.map((f, i) => (
              <div
                key={i}
                className="validation-finding"
                style={{ display: "flex", gap: 8, alignItems: "baseline", fontSize: 12.5 }}
                title={isKo ? `[${f.weight.toUpperCase()} · ${f.rule}] ${f.message}` : undefined}
              >
                <span
                  className={`pill ${f.weight === "error" ? "error" : f.weight === "caution" ? "caution" : ""}`}
                  style={{ flexShrink: 0 }}
                >
                  {formatFindingBadge(f.weight, f.rule, isKo)}
                </span>
                <span>
                  {isKo
                    ? translateFindingMessage(f, {
                        game: state.game,
                        translateGem,
                        translateItemName,
                        translateStatLine,
                      })
                    : f.message}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 내 빌드 패치 영향 리포트 (워커 점유 0 · 스냅샷 + 1.0 클라이언트 실측 대조 + 미반영 줄) */}
      {!readOnly && (
      <div className="stat-card patch-impact-card">
        <div className="calcs-card-head" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, marginBottom: 10 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <History size={14} style={{ color: "var(--gold)" }} />
            <h4 style={{ margin: 0 }}>
              {t("내 빌드 패치 영향 리포트 (Patch Impact)", "Build Patch Impact Report")}
            </h4>
          </div>
          {impact && impact.snapshots.length >= 2 && (
            <div className="patch-impact-range">
              <select
                className="input-field patch-impact-select"
                aria-label={t("이전 기준 버전", "From snapshot")}
                value={impactFrom || impact.transition?.fromSnapshotId || ""}
                onChange={(e) => {
                  const nextFrom = e.target.value;
                  setImpactFrom(nextFrom);
                  if (!impactTo && impact.transition?.toSnapshotId) {
                    setImpactTo(impact.transition.toSnapshotId);
                  }
                }}
              >
                {impact.snapshots.map((sn) => (
                  <option key={sn.snapshotId} value={sn.snapshotId}>
                    {sn.label}
                  </option>
                ))}
              </select>
              <span className="patch-impact-arrow">→</span>
              <select
                className="input-field patch-impact-select"
                aria-label={t("비교 대상 버전", "To snapshot")}
                value={impactTo || impact.transition?.toSnapshotId || ""}
                onChange={(e) => {
                  const nextTo = e.target.value;
                  setImpactTo(nextTo);
                  if (!impactFrom && impact.transition?.fromSnapshotId) {
                    setImpactFrom(impact.transition.fromSnapshotId);
                  }
                }}
              >
                {impact.snapshots.map((sn) => (
                  <option key={sn.snapshotId} value={sn.snapshotId}>
                    {sn.label}
                  </option>
                ))}
              </select>
              {(impactFrom || impactTo) && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    setImpactFrom("");
                    setImpactTo("");
                  }}
                >
                  {t("최신", "Latest")}
                </button>
              )}
            </div>
          )}
        </div>

        {impactErr && <div className="error-box">{impactErr}</div>}
        {impactLoading && !impact && (
          <div style={{ color: "var(--text-muted)", fontSize: 12.5 }}>
            {t("패치 변경 이력을 대조하는 중...", "Checking patch history for this build...")}
          </div>
        )}
        {impact && (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div className="patch-impact-summary">
              {impact.transition?.fromLabel && impact.transition?.toLabel && (
                <span className="patch-impact-period">
                  {impact.transition.fromLabel} → {impact.transition.toLabel}
                </span>
              )}
              {impact.clientGemTransition && (
                <span className="patch-impact-source-badge">
                  {t("1.0 클라이언트 젬 실측 포함", "Includes 1.0 Client Gem Diff")}
                </span>
              )}
              <span className="pill error">
                {t(`하향 ${impact.counts.nerf}`, `Nerf ${impact.counts.nerf}`)}
              </span>
              <span className="pill caution">
                {t(`조정 ${impact.counts.adjusted}`, `Adjusted ${impact.counts.adjusted}`)}
              </span>
              <span className="pill ok">
                {t(`상향 ${impact.counts.buff}`, `Buff ${impact.counts.buff}`)}
              </span>
              {impact.measurability.unmodelledLineCount > 0 && (
                <span className="meas-chip is-unmodelled">
                  {t(
                    `PoB 미반영 ${impact.measurability.unmodelledLineCount}줄`,
                    `${impact.measurability.unmodelledLineCount} unmodelled`,
                  )}
                </span>
              )}
            </div>

            {!impact.available ? (
              <div style={{ color: "var(--text-muted)", fontSize: 12.5 }}>
                {t(
                  "이 게임의 패치 비교 스냅샷이 아직 준비되지 않았습니다.",
                  "No patch comparison snapshot is available for this game yet.",
                )}
              </div>
            ) : impact.counts.total === 0 ? (
              <div style={{ color: "var(--good)", fontSize: 12.5 }}>
                {t(
                  "현재 빌드의 장착 장비·소켓 젬·할당 패시브 중 이 구간에서 변경된 항목이 없습니다.",
                  "None of your equipped items, socketed gems, or allocated passives changed in this patch range.",
                )}
              </div>
            ) : (
              <div className="patch-impact-groups">
                {(
                  [
                    ["gems", t("스킬 · 보조 젬", "Skill & Support Gems"), impact.affected.gems],
                    ["items", t("장착 장비", "Equipped Items"), impact.affected.items],
                    ["passives", t("할당 패시브", "Allocated Passives"), impact.affected.passives],
                  ] as const
                )
                  .filter(([, , list]) => list.length > 0)
                  .map(([key, title, list]) => (
                    <div key={key} className="patch-impact-section">
                      <div className="patch-impact-sec-title">
                        {title} ({list.length})
                      </div>
                      <div className="patch-impact-list">
                        {list.map((entry, idx) => (
                          <div key={`${entry.source}:${entry.id}:${idx}`} className="patch-impact-row">
                            <div className="patch-impact-row-head">
                              <span
                                className={`pill ${
                                  entry.direction === "nerf" || entry.direction === "removed"
                                    ? "error"
                                    : entry.direction === "buff" || entry.direction === "added"
                                      ? "ok"
                                      : "caution"
                                }`}
                              >
                                {formatImpactDirection(entry.direction)}
                              </span>
                              <strong className="patch-impact-name">
                                {isKo && entry.nameKo ? entry.nameKo : entry.name}
                              </strong>
                              {isKo && entry.nameKo && entry.nameKo !== entry.name && (
                                <span className="patch-impact-en">{entry.name}</span>
                              )}
                              {entry.slot && (
                                <span className="patch-impact-meta">{entry.slot}</span>
                              )}
                              {entry.source === "client_1_0" && (
                                <span className="patch-impact-meta is-client">1.0 실측</span>
                              )}
                              <a
                                href={dbDetailHref(entry)}
                                target="_blank"
                                rel="noreferrer"
                                className="patch-impact-link"
                                title={t("DB 상세 페이지에서 전체 변경 이력 보기", "Open full change history in DB")}
                              >
                                <span>DB</span>
                                <ExternalLink size={11} />
                              </a>
                            </div>
                            {entry.changes.length > 0 && (
                              <ul className="patch-impact-changes">
                                {entry.changes.slice(0, 4).map((ch, ci) => (
                                  <li key={ci}>{formatImpactChangeLine(ch)}</li>
                                ))}
                                {entry.changes.length > 4 && (
                                  <li className="is-more">
                                    {t(
                                      `외 ${entry.changes.length - 4}건 더 보기 (DB 링크 참조)`,
                                      `+${entry.changes.length - 4} more changes (see DB)`,
                                    )}
                                  </li>
                                )}
                              </ul>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
              </div>
            )}

            {impact.measurability.unmodelledLineCount > 0 && (
              <div className="patch-impact-unmodelled">
                <div className="patch-impact-sec-title" style={{ color: "#f6c478" }}>
                  {t(
                    `PoB 계산 미반영 옵션 (${impact.measurability.unmodelledLineCount}줄)`,
                    `Unmodelled Option Lines (${impact.measurability.unmodelledLineCount})`,
                  )}
                </div>
                <ul className="patch-impact-changes">
                  {(impact.measurability.unmodelledLines ?? []).map((line, idx) => (
                    <li key={idx}>{line}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>
      )}

      {/* 실측 병목 & 한계효용 진단 대시보드 */}
      {!readOnly && (
      <div className="stat-card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <div className="calcs-card-head" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
          <div>
            <h4 style={{ margin: 0 }}>
              {t("실측 병목 · 슬롯 기여도 · 저효율 패시브 진단", "Measured Bottleneck, Slot & Passive Audit")}
            </h4>
            <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
              {t(
                "실제 PoB 엔진으로 장비·패시브 분기·스탯 한계효용을 개별 제거/주입 측정합니다",
                "Measures real marginal gains, slot contributions, and weakest passive branches in PoB",
              )}
            </span>
          </div>
          <button type="button" className="btn btn-sm btn-gold" onClick={runDiagnose} disabled={loading}>
            <Activity size={13} />{" "}
            {loading
              ? t("실측 진단 중...", "Running Diagnosis...")
              : t("병목 진단 실행", "Run Diagnosis")}
          </button>
        </div>

        {err && <div className="error-banner">{err}</div>}

        {diag && (
          <div className="diag-grid">
            {/* 한계효용 민감도 */}
            {sensitivityProbes.length > 0 && (
              <div className="diag-subcard">
                <div className="diag-subcard-title">
                  {t("스탯 한계효용 민감도 (투자 효율 순)", "Stat Marginal Sensitivity")}
                </div>
                <div className="diag-bar-list">
                  {sensitivityProbes.map((p) => {
                    const primary = Math.abs(p.dpsPct) >= Math.abs(p.ehpPct) ? p.dpsPct : p.ehpPct;
                    const isEhp = Math.abs(p.ehpPct) > Math.abs(p.dpsPct);
                    return (
                      <div key={p.label} className="diag-bar-row">
                        <span className="k">{p.label}</span>
                        <div className="diag-bar-track">
                          <div
                            className={`diag-bar-fill ${isEhp ? "is-ehp" : "is-dps"}`}
                            style={{ width: `${Math.min(100, Math.max(6, Math.abs(primary) * 4))}%` }}
                          />
                        </div>
                        <span className={`v ${primary >= 0 ? "delta-pos" : "delta-neg"}`}>
                          {primary >= 0 ? "+" : ""}
                          {primary.toFixed(1)}% {isEhp ? "EHP" : "DPS"}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* 저효율 패시브 분기 */}
            {branchAudit?.weakest && branchAudit.weakest.length > 0 && (
              <div className="diag-subcard">
                <div className="diag-subcard-title">
                  {t("포인트 대비 저효율 패시브 분기", "Lowest-Efficiency Passive Branches")}
                </div>
                <div className="diag-table">
                  {branchAudit.weakest.slice(0, 6).map((b) => (
                    <div key={b.root} className="diag-table-row">
                      <span className="name">
                        {b.name} <small>({b.points}pt)</small>
                      </span>
                      <span className="num">
                        DPS {b.damage_loss_per_point != null ? `${(b.damage_loss_per_point * 100).toFixed(2)}%/pt` : "-"}
                      </span>
                      <span className="num">
                        EHP {b.ehp_loss_per_point != null ? `${(b.ehp_loss_per_point * 100).toFixed(2)}%/pt` : "-"}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* 장비 슬롯 기여도 */}
            {slotAudit && slotAudit.length > 0 && (
              <div className="diag-subcard" style={{ gridColumn: "1 / -1" }}>
                <div className="diag-subcard-title">
                  {t("장비 슬롯별 기여도 (코어 잠금 포함)", "Equipment Slot Contribution Audit")}
                </div>
                <div className="diag-slot-grid">
                  {slotAudit.slice(0, 12).map((row) => (
                    <div key={row.slot} className={`diag-slot-tile ${row.core ? "is-core" : ""}`}>
                      <div className="diag-slot-head">
                        <strong>{row.slot}</strong>
                        {row.core ? (
                          <span className="pill caution" style={{ padding: "0 5px", fontSize: 10 }}>
                            <Lock size={9} /> Core
                          </span>
                        ) : row.status === "empty" ? (
                          <span className="pill" style={{ padding: "0 5px", fontSize: 10 }}>
                            {t("비어 있음", "Empty")}
                          </span>
                        ) : null}
                      </div>
                      <div className="diag-slot-metrics">
                        <span>
                          DPS{" "}
                          <strong>
                            {row.damage_loss != null ? `${(row.damage_loss * 100).toFixed(1)}%` : "-"}
                          </strong>
                        </span>
                        <span>
                          EHP{" "}
                          <strong>
                            {row.ehp_loss != null ? `${(row.ehp_loss * 100).toFixed(1)}%` : "-"}
                          </strong>
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* 파워유저용 접이식 원본 JSON */}
            <details style={{ gridColumn: "1 / -1", fontSize: 11.5, color: "var(--text-muted)" }}>
              <summary style={{ cursor: "pointer" }}>
                {t("원본 JSON 진단 데이터 펼치기", "Inspect raw diagnosis JSON")}
              </summary>
              <pre
                style={{
                  margin: "8px 0 0",
                  maxHeight: 280,
                  overflow: "auto",
                  background: "#0a090c",
                  padding: 10,
                  borderRadius: 3,
                  border: "1px solid var(--border)",
                  fontSize: 11,
                }}
              >
                {JSON.stringify(diag, null, 2)}
              </pre>
            </details>
          </div>
        )}
      </div>
      )}
    </div>
  );
};
