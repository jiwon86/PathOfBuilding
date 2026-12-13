// 상세 계산 · 실측 병목 진단(Calcs & Diagnose) 탭 + 개편된 CombatConfigTab 재노출

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  History,
  Loader2,
  Lock,
  ShieldAlert,
} from "lucide-react";
import { api } from "../api";
import calcsAuditBgUrl from "../assets/calcs/calcs-audit-bg.webp";
import calcsHeroBgUrl from "../assets/calcs/calcs-hero-bg.webp";
import {
  getAscendancyArtKey,
  getClassAccentRgb,
  resolveSkillElementTheme,
} from "../classEmblems";
import { DiffFields } from "../db/DbChanges";
import {
  formatCleanSnapshotLabel,
  formatCleanTransitionText,
  selectDistinctGameSnapshots,
} from "../db/patchVersionLabels";
import type { DbDiffChange } from "../db/types";
import { equipmentSlotLabel } from "../equipmentSlots";
import { useGameI18n } from "../gameI18n";
import { mainGroupGem, useGuideAssets } from "../guides/GuideEntity";
import { BuildVisualAnchor, ShowcaseArtStage } from "../guides/GuideVisuals";
import { useI18n } from "../i18n";
import { formatFindingBadge, translateFindingMessage } from "../validationI18n";
import type {
  BuildState,
  PatchImpactChange,
  PatchImpactEntry,
  PatchImpactReport,
  PatchImpactSnapshot,
} from "../types";

export { CombatConfigTab as ConfigTab } from "./CombatConfigTab";
export type { ConfigUpdateRequest } from "./CombatConfigTab";

/* ============================================================
   상세 계산 & 실측 병목 진단 탭 (현대식 프로덕트 섹션 + 아트워크 배경 + 한글 패치 디프)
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

/** 게임 버전(예: 0.5, 1.0)이 2개 이상이면 공용 유틸로 동일 게임 버전 중복을 최신 1개로 합친다. */
function selectComparableSnapshots(snapshots: PatchImpactSnapshot[]): {
  list: PatchImpactSnapshot[];
  dedupedByGameVersion: boolean;
} {
  return selectDistinctGameSnapshots(snapshots);
}

/** 서버가 유저 친화 라벨을 아직 보내지 않은 경우에도 PoB 내부 버전을 전면에 노출하지 않도록 정리한다. */
function fallbackSnapshotLabel(
  sn: PatchImpactSnapshot,
  game: BuildState["game"],
  isKo: boolean,
  cleanGameVersionOnly = false,
): string {
  return formatCleanSnapshotLabel(sn, game, isKo, cleanGameVersionOnly);
}

function fallbackTransitionRange(
  impact: PatchImpactReport,
  isKo: boolean,
  cleanGameVersionOnly = false,
): { display: string; technical?: string } {
  const tr = impact.transition;
  if (!tr) return { display: "" };
  const technical =
    tr.technicalRange ||
    (tr.fromLabel && tr.toLabel ? `${tr.fromLabel} → ${tr.toLabel}` : undefined);
  const byId = new Map(impact.snapshots.map((sn) => [sn.snapshotId, sn]));
  const fromSnap = tr.fromSnapshotId ? byId.get(tr.fromSnapshotId) : undefined;
  const toSnap = tr.toSnapshotId ? byId.get(tr.toSnapshotId) : undefined;
  if (
    cleanGameVersionOnly &&
    fromSnap &&
    toSnap &&
    fromSnap.gameVersion &&
    toSnap.gameVersion &&
    fromSnap.gameVersion !== toSnap.gameVersion
  ) {
    return {
      display: `${fallbackSnapshotLabel(fromSnap, impact.game, isKo, true)} → ${fallbackSnapshotLabel(toSnap, impact.game, isKo, true)}`,
      technical,
    };
  }
  const fromServer = isKo ? tr.displayRangeKo : tr.displayRangeEn;
  if (fromServer && fromServer.trim()) {
    return { display: fromServer, technical };
  }
  if (fromSnap && toSnap) {
    const left = fallbackSnapshotLabel(fromSnap, impact.game, isKo);
    const right = fallbackSnapshotLabel(toSnap, impact.game, isKo);
    return { display: `${left} → ${right}`, technical };
  }
  return {
    display: formatCleanTransitionText(tr.fromLabel ?? "", tr.toLabel ?? "", isKo),
    technical,
  };
}

/** PatchImpactChange를 DB 공용 <DiffFields> 입력 형식으로 정규화한다. */
function normalizeImpactChanges(
  changes: PatchImpactChange[],
  isGemling: boolean,
): DbDiffChange[] {
  const out: DbDiffChange[] = [];
  for (const ch of changes) {
    const field = String(ch.field || "");
    if (
      !isGemling &&
      (field === "altQuality" || field === "altQualityStats" || field.startsWith("altQuality."))
    ) {
      continue;
    }
    const rawKind = ch.kind;
    const kind: DbDiffChange["kind"] =
      rawKind === "added" || rawKind === "removed" || rawKind === "modified"
        ? rawKind
        : ch.before == null && ch.after != null
          ? "added"
          : ch.before != null && ch.after == null
            ? "removed"
            : "modified";
    const rawDir = ch.direction;
    const direction: DbDiffChange["direction"] =
      rawDir === "buff" || rawDir === "added"
        ? "buff"
        : rawDir === "nerf" || rawDir === "removed"
          ? "nerf"
          : "adjusted";
    const before =
      typeof ch.before === "string" || typeof ch.before === "number" ? ch.before : null;
    const after =
      typeof ch.after === "string" || typeof ch.after === "number" ? ch.after : null;
    out.push({
      field,
      kind,
      direction,
      before,
      after,
      numericDelta: ch.numericDelta ?? null,
      numericPct: ch.numericPct ?? null,
      ko: ch.ko,
    });
  }
  return out;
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
  const { translateClass, translateGem, translateItemName, translateNode, translateStatLine } =
    useGameI18n();
  const [diag, setDiag] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  // 워커 점유 없이 현재 빌드의 패치 변경 영향(장비·젬·패시브 + 미반영 줄)을 자동 조회한다.
  const [impact, setImpact] = useState<PatchImpactReport | null>(null);
  const [impactLoading, setImpactLoading] = useState(false);
  const [impactErr, setImpactErr] = useState<string | null>(null);
  const [impactFrom, setImpactFrom] = useState<string>("");
  const [impactTo, setImpactTo] = useState<string>("");
  const [expandedEntries, setExpandedEntries] = useState<Record<string, boolean>>({});
  const [collapsed, setCollapsed] = useState<{
    maxhit: boolean;
    matrix: boolean;
    validation: boolean;
    impact: boolean;
    audit: boolean;
  }>({
    maxhit: false,
    matrix: false,
    validation: false,
    impact: false,
    audit: false,
  });
  const toggleSection = (key: "maxhit" | "matrix" | "validation" | "impact" | "audit") => {
    setCollapsed((prev) => ({ ...prev, [key]: !prev[key] }));
  };
  const impactRev = state.history?.revision ?? 0;

  // 빌드 가이드 히어로와 동일한 어센던시 공식 아트워크 + 메인 스킬 속성 FX 합성 리소스
  const treeAssets = useGuideAssets(
    state.game,
    state.tree.treeVersion || state.summary.treeVersion || undefined,
  );
  const mainGem = useMemo(() => {
    const groups = state.skills?.groups ?? [];
    const activeGroup =
      groups.find((g) => g.index === state.skills?.mainSocketGroup) ??
      groups.find((g) => g.enabled) ??
      groups[0];
    return activeGroup ? mainGroupGem(activeGroup) : undefined;
  }, [state.skills]);
  const mainSkillRaw = state.mainSkill?.name || mainGem?.name || "";
  const heroAccentRgb = useMemo(
    () => getClassAccentRgb(state.summary.className),
    [state.summary.className],
  );
  const heroElementTheme = useMemo(() => {
    const tags = (mainGem?.tooltip?.tagString ?? "")
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);
    return resolveSkillElementTheme(tags, mainSkillRaw);
  }, [mainGem?.tooltip?.tagString, mainSkillRaw]);
  const hasAscendancyArt = useMemo(() => {
    const artKey = getAscendancyArtKey(
      state.game,
      state.summary.ascendClassName,
      state.summary.className,
    );
    return Boolean(artKey && treeAssets.data?.ascendancies?.[artKey]);
  }, [state.game, state.summary.ascendClassName, state.summary.className, treeAssets.data]);
  const heroStyle = {
    "--card-accent": heroAccentRgb,
    "--fx-primary": heroElementTheme.primaryRgb,
    "--fx-secondary": heroElementTheme.secondaryRgb,
  } as React.CSSProperties;

  const validationSectionRef = useRef<HTMLElement>(null);
  const impactSectionRef = useRef<HTMLElement>(null);

  useEffect(() => {
    setImpactFrom("");
    setImpactTo("");
    setExpandedEntries({});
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
  }, [readOnly, state.sessionId, impactRev, impactFrom, impactTo]);

  const comparableSnaps = useMemo(
    () => selectComparableSnapshots(impact?.snapshots ?? []),
    [impact?.snapshots],
  );

  const handleImpactFromChange = (nextFrom: string) => {
    const snaps = comparableSnaps.list;
    const currentTo = impactTo || impact?.transition?.toSnapshotId || "";
    const fromIdx = snaps.findIndex((sn) => sn.snapshotId === nextFrom);
    const toIdx = snaps.findIndex((sn) => sn.snapshotId === currentTo);
    let nextTo = currentTo;
    if (fromIdx >= 0 && (toIdx <= fromIdx || !nextTo)) {
      const candidate = snaps[Math.min(snaps.length - 1, fromIdx + 1)];
      if (candidate && candidate.snapshotId !== nextFrom) {
        nextTo = candidate.snapshotId;
      }
    }
    setExpandedEntries({});
    setImpactFrom(nextFrom);
    if (nextTo) setImpactTo(nextTo);
  };

  const handleImpactToChange = (nextTo: string) => {
    const snaps = comparableSnaps.list;
    const currentFrom = impactFrom || impact?.transition?.fromSnapshotId || "";
    const toIdx = snaps.findIndex((sn) => sn.snapshotId === nextTo);
    const fromIdx = snaps.findIndex((sn) => sn.snapshotId === currentFrom);
    let nextFrom = currentFrom;
    if (toIdx >= 0 && (fromIdx < 0 || fromIdx >= toIdx || !nextFrom)) {
      const candidate = snaps[Math.max(0, toIdx - 1)];
      if (candidate && candidate.snapshotId !== nextTo) {
        nextFrom = candidate.snapshotId;
      }
    }
    setExpandedEntries({});
    setImpactTo(nextTo);
    if (nextFrom) setImpactFrom(nextFrom);
  };

  const isGemling =
    state.game === "poe2" && state.summary.ascendClassName === "Gemling Legionnaire";

  const formatImpactDirection = (dir: string) => {
    if (dir === "buff") return t("상향", "Buff");
    if (dir === "nerf") return t("하향", "Nerf");
    if (dir === "added") return t("신규", "Added");
    if (dir === "removed") return t("제거", "Removed");
    return t("조정", "Adjusted");
  };

  // PoB 미반영 옵션 줄(`[items] Helmet: ...`, `[passives] ...`, `[gems] ...`)을 출처·명칭·본문으로 분리해 한글화한다.
  const formatUnmodelledLine = (
    rawLine: string,
  ): { tag?: string; subject?: string; text: string } => {
    if (!isKo) return { text: rawLine };
    const m = /^\[(items|gems|passives|skills|config)\]\s*([^:]+):\s*(.+)$/i.exec(rawLine.trim());
    if (!m) {
      return { text: translateStatLine(state.game, rawLine).text };
    }
    const kind = m[1].toLowerCase();
    const rawSubj = m[2].trim();
    const rawBody = m[3].trim();
    const body = translateStatLine(state.game, rawBody).text;
    if (kind === "items") {
      const slotKo = equipmentSlotLabel(rawSubj, true);
      const subject = slotKo !== rawSubj ? slotKo : translateItemName(state.game, rawSubj).text;
      return { tag: "장비", subject, text: body };
    }
    if (kind === "gems" || kind === "skills") {
      return { tag: "젬", subject: translateGem(state.game, rawSubj).text, text: body };
    }
    if (kind === "passives") {
      const nodeKo = translateNode(state.game, {
        id: 0,
        name: rawSubj,
        type: "Notable",
        x: 0,
        y: 0,
        stats: [],
        ascendancy: null,
        linked: [],
        group: null,
        orbit: null,
      }).name.text;
      return { tag: "패시브", subject: nodeKo || rawSubj, text: body };
    }
    return { tag: "설정", subject: rawSubj, text: body };
  };

  const dbDetailHref = (entry: PatchImpactEntry) =>
    `/db/${state.game}/${entry.category}/${encodeURIComponent(entry.id)}`;

  const runDiagnose = async () => {
    setCollapsed((prev) => (prev.audit ? { ...prev, audit: false } : prev));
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
  const statGroups: Array<{ title: string; accent: "offence" | "defence" | "resource"; rows: StatSpec[] }> = [
    {
      title: t("공격 지표", "Offence"),
      accent: "offence",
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
      accent: "defence",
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
      accent: "resource",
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

  // 단발 최대 허용 피해 시각화 데이터 (+ 속성별 현재 저항/경감 컨텍스트 함께 노출)
  const physDr = Number(s.PhysicalDamageReduction ?? 0);
  const fireRes = Number(s.FireResist ?? 0);
  const coldRes = Number(s.ColdResist ?? 0);
  const lightRes = Number(s.LightningResist ?? 0);
  const chaosRes = Number(s.ChaosResist ?? 0);

  const maxHits = [
    {
      key: "PhysicalMaximumHitTaken",
      kind: "phys",
      label: t("물리", "Physical"),
      color: "#d4c3a3",
      gradient: "linear-gradient(90deg, #7d6d56 0%, #d4c3a3 100%)",
      mitigationText: `DR ${Math.round(physDr)}%`,
      mitigationWarn: physDr < 15,
    },
    {
      key: "FireMaximumHitTaken",
      kind: "fire",
      label: t("화염", "Fire"),
      color: "var(--fire)",
      gradient: "linear-gradient(90deg, #9a2f1e 0%, #ef6b4a 100%)",
      mitigationText: `${Math.round(fireRes)}%`,
      mitigationWarn: fireRes < 75,
    },
    {
      key: "ColdMaximumHitTaken",
      kind: "cold",
      label: t("냉기", "Cold"),
      color: "var(--cold)",
      gradient: "linear-gradient(90deg, #1d5d8c 0%, #64b8f0 100%)",
      mitigationText: `${Math.round(coldRes)}%`,
      mitigationWarn: coldRes < 75,
    },
    {
      key: "LightningMaximumHitTaken",
      kind: "lightning",
      label: t("번개", "Lightning"),
      color: "var(--lightning)",
      gradient: "linear-gradient(90deg, #917420 0%, #f0cd5e 100%)",
      mitigationText: `${Math.round(lightRes)}%`,
      mitigationWarn: lightRes < 75,
    },
    {
      key: "ChaosMaximumHitTaken",
      kind: "chaos",
      label: t("카오스", "Chaos"),
      color: "var(--chaos)",
      gradient: "linear-gradient(90deg, #6d2870 0%, #d470d8 100%)",
      mitigationText: `${Math.round(chaosRes)}%`,
      mitigationWarn: chaosRes < 0,
    },
  ].map((row) => ({
    ...row,
    value: Number(s[row.key] ?? 0),
  }));

  const finiteHits = maxHits.filter((m) => Number.isFinite(m.value) && m.value > 0);
  const maxHitPeak = Math.max(1, ...finiteHits.map((m) => m.value));
  const weakestHit =
    finiteHits.length > 0
      ? finiteHits.reduce((min, cur) => (cur.value < min.value ? cur : min), finiteHits[0])
      : maxHits[0];
  const hasDistinctWeakest =
    finiteHits.length > 1 && finiteHits.some((m) => Math.abs(m.value - weakestHit.value) > 1);

  // 히어로 핵심 수치 계산
  const hasFullDps = Number(s.FullDPS ?? 0) > 0;
  const heroDpsVal = hasFullDps ? s.FullDPS : s.CombinedDPS;
  const heroDpsLabel = hasFullDps
    ? t("전체 합산 DPS", "Full DPS")
    : t("주력 스킬 DPS", "Combined DPS");
  const classDisplay =
    state.summary.ascendClassName && state.summary.ascendClassName !== "None"
      ? translateClass(state.game, state.summary.ascendClassName).text
      : translateClass(state.game, state.summary.className).text;
  const mainSkillDisplay = state.mainSkill?.name
    ? translateGem(state.game, state.mainSkill.name).text
    : null;
  const errorCount = state.validation.findings.filter((f) => f.weight === "error").length;
  const cautionCount = state.validation.findings.filter((f) => f.weight === "caution").length;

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
        const raw = String(p.line ?? p.label ?? "");
        const label = isKo && raw ? translateStatLine(state.game, raw).text : raw;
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
  }, [sensitivityRaw, isKo, state.game, translateStatLine]);

  // 패치 영향 라벨·그룹 가공
  const transitionMeta = impact
    ? fallbackTransitionRange(impact, isKo, comparableSnaps.dedupedByGameVersion)
    : null;
  const clientGemLabel = impact?.clientGemTransition
    ? (isKo
        ? impact.clientGemTransition.displayRangeKo
        : impact.clientGemTransition.displayRangeEn) ||
      t("1.0 클라이언트 젬 실측 포함", "Includes 1.0 Client Gem Diff")
    : null;

  return (
    <div className="calcs-page">
      {/* 1. 히어로 텔레메트리 + 단발 최대 허용 피해 스펙트럼 섹션 (빌드 가이드와 동일한 어센던시+속성 FX 합성) */}
      <section
        className={`calcs-hero ${hasAscendancyArt ? "has-asc-art" : ""}`}
        style={heroStyle}
        aria-label={t("빌드 계산 및 생존 요약", "Build telemetry and survivability overview")}
      >
        <div className="calcs-hero-art" aria-hidden="true">
          <img src={calcsHeroBgUrl} alt="" decoding="async" />
        </div>
        <ShowcaseArtStage
          game={state.game}
          className={state.summary.className}
          ascendancy={state.summary.ascendClassName}
          assets={treeAssets.data}
          elementTheme={heroElementTheme}
          portraitFocus="upper"
        />

        <div className="calcs-hero-content">
          <div className="calcs-hero-top">
            <div className="calcs-hero-ident">
              <BuildVisualAnchor
                game={state.game}
                className={state.summary.className}
                classLabel={classDisplay}
                skillName={mainSkillRaw}
                skillLabel={mainSkillDisplay || mainSkillRaw}
                skillIcon={mainGem?.iconUrl}
                compact
              />
              <div className="calcs-hero-heading">
                <span className="calcs-eyebrow">
                  {state.game === "poe2" ? "POE 2" : "POE 1"} ·{" "}
                  {t("POB 실측 텔레메트리", "POB ENGINE TELEMETRY")}
                </span>
                <h2 className="calcs-hero-title">
                  <span>
                    Lv.{state.summary.level} {classDisplay}
                  </span>
                  {mainSkillDisplay && (
                    <>
                      <span className="calcs-title-dot" aria-hidden="true">
                        ·
                      </span>
                      <span className="calcs-title-skill">{mainSkillDisplay}</span>
                    </>
                  )}
                </h2>
              </div>
            </div>

            <button
              type="button"
              className={`calcs-status-pill ${state.validation.canBePlayedAsCalculated ? "is-ok" : "is-err"}`}
              onClick={() => {
                setCollapsed((prev) => ({ ...prev, validation: false }));
                window.requestAnimationFrame(() =>
                  validationSectionRef.current?.scrollIntoView({
                    behavior: "smooth",
                    block: "start",
                  }),
                );
              }}
            >
              {state.validation.canBePlayedAsCalculated ? (
                <>
                  <CheckCircle2 size={13} />
                  <span>{t("플레이 가능 · 오류 0건", "Playable · 0 Errors")}</span>
                </>
              ) : (
                <>
                  <ShieldAlert size={13} />
                  <span>
                    {t(`오류 ${errorCount}건 수정 필요`, `${errorCount} Error(s) to Fix`)}
                  </span>
                </>
              )}
            </button>
          </div>

          {/* 4열 핵심 KPI 필러 */}
          <div className="calcs-kpi-strip">
            <div className="calcs-kpi">
              <span className="calcs-kpi-label">{heroDpsLabel}</span>
              <strong className="calcs-kpi-val is-gold">{formatCalcValue(heroDpsVal)}</strong>
              <span className="calcs-kpi-sub">
                {t("평균 타격", "Avg Hit")} {formatCalcValue(s.AverageHit)} ·{" "}
                {formatCalcValue(s.Speed)}/s
              </span>
            </div>

            <div className="calcs-kpi">
              <span className="calcs-kpi-label">{t("유효 체력 (EHP)", "Effective HP")}</span>
              <strong className="calcs-kpi-val is-good">
                {formatCalcValue(s.TotalEHP, "int")}
              </strong>
              <span className="calcs-kpi-sub">
                {t("생명력", "Life")} {formatCalcValue(s.Life, "int")}
                {Number(s.EnergyShield ?? 0) > 0
                  ? ` · ES ${formatCalcValue(s.EnergyShield, "int")}`
                  : ""}
              </span>
            </div>

            <div className="calcs-kpi">
              <span className="calcs-kpi-label">
                {t("최저 단발 허용 피해", "Weakest Max Hit")}
              </span>
              <strong className="calcs-kpi-val" style={{ color: weakestHit.color }}>
                {formatCalcValue(weakestHit.value, "int")}
              </strong>
              <span className="calcs-kpi-sub">
                {weakestHit.label} ({weakestHit.mitigationText})
              </span>
            </div>

            <div className="calcs-kpi">
              <span className="calcs-kpi-label">
                {readOnly ? t("검증 요약", "Validation") : t("검증 · 패치 영향", "Health & Patch")}
              </span>
              <strong className="calcs-kpi-val">
                {!readOnly && impact?.available
                  ? impact.counts.total > 0
                    ? t(`변경 ${impact.counts.total}건`, `${impact.counts.total} Changed`)
                    : t("패치 변동 없음", "No Patch Changes")
                  : errorCount > 0
                    ? t(`오류 ${errorCount}건`, `${errorCount} Errors`)
                    : t("정상", "Healthy")}
              </strong>
              <span className="calcs-kpi-sub">
                {t(`오류 ${errorCount} · 주의 ${cautionCount}`, `${errorCount} Err · ${cautionCount} Caution`)}
                {!readOnly && impact?.available && impact.counts.total > 0 && (
                  <>
                    {" · "}
                    <button
                      type="button"
                      className="calcs-inline-jump"
                      onClick={() => {
                        setCollapsed((prev) => ({ ...prev, impact: false }));
                        window.requestAnimationFrame(() =>
                          impactSectionRef.current?.scrollIntoView({
                            behavior: "smooth",
                            block: "start",
                          }),
                        );
                      }}
                    >
                      {t("리포트 보기", "Jump to report")}
                    </button>
                  </>
                )}
              </span>
            </div>
          </div>

          {/* 통합 단발 최대 허용 피해 (Max Hit Taken) 스펙트럼 — 접기/펼치기 지원 */}
          <div className={`calcs-maxhit-panel ${collapsed.maxhit ? "is-collapsed" : ""}`}>
            <button
              type="button"
              className="calcs-maxhit-head calcs-collapse-trigger"
              aria-expanded={!collapsed.maxhit}
              onClick={() => toggleSection("maxhit")}
            >
              <div className="calcs-maxhit-head-text">
                <h3>{t("속성별 단발 최대 허용 피해", "Maximum Hit Taken by Damage Type")}</h3>
                {collapsed.maxhit ? (
                  <p>
                    {t(
                      `최저 ${weakestHit.label} ${formatCalcValue(weakestHit.value, "int")} · 최고 ${formatCalcValue(maxHitPeak, "int")}`,
                      `Lowest ${weakestHit.label} ${formatCalcValue(weakestHit.value, "int")} · Peak ${formatCalcValue(maxHitPeak, "int")}`,
                    )}
                  </p>
                ) : (
                  <p>
                    {t(
                      "단일 적중으로 즉사하지 않고 버틸 수 있는 속성별 한계치와 현재 경감·저항 수치",
                      "Largest single hit survived per damage type alongside current mitigation & resistance",
                    )}
                  </p>
                )}
              </div>
              <div className="calcs-maxhit-head-right">
                <span className="calcs-maxhit-badge">Max Hit Taken</span>
                <span className="calcs-chevron-chip" aria-hidden="true">
                  {collapsed.maxhit ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
                </span>
              </div>
            </button>

            {!collapsed.maxhit && (
              <div className="calcs-maxhit-rows">
                {maxHits.map((m) => {
                  const pct = Number.isFinite(m.value)
                    ? Math.min(100, (m.value / maxHitPeak) * 100)
                    : 100;
                  const isWeakest = hasDistinctWeakest && m.key === weakestHit.key;
                  return (
                    <div
                      key={m.key}
                      className={`calcs-maxhit-row ${isWeakest ? "is-weakest" : ""}`}
                    >
                      <div className="calcs-maxhit-ident">
                        <span
                          className="calcs-elem-dot"
                          style={{ background: m.color, boxShadow: `0 0 8px ${m.color}` }}
                          aria-hidden="true"
                        />
                        <span className="calcs-maxhit-name" style={{ color: m.color }}>
                          {m.label}
                        </span>
                        <span
                          className={`calcs-mit-pill ${m.mitigationWarn ? "is-warn" : ""}`}
                          title={
                            m.kind === "phys"
                              ? t("물리 피해 경감률", "Physical Damage Reduction")
                              : t("현재 속성 저항", "Current Resistance")
                          }
                        >
                          {m.mitigationText}
                        </span>
                      </div>

                      <div className="calcs-maxhit-track">
                        <div
                          className="calcs-maxhit-fill"
                          style={{ width: `${Math.max(4, pct)}%`, background: m.gradient }}
                        />
                      </div>

                      <div className="calcs-maxhit-val-col">
                        <strong className="calcs-maxhit-val">
                          {formatCalcValue(m.value, "int")}
                        </strong>
                        {isWeakest && (
                          <span className="calcs-weak-tag">{t("최저", "LOW")}</span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </section>

      {/* 2. 3열 에디토리얼 핵심 계산 지표 매트릭스 */}
      <section
        className={`calcs-section ${collapsed.matrix ? "is-collapsed" : ""}`}
        aria-label={t("핵심 전투 지표", "Core combat telemetry")}
      >
        <div className="calcs-sec-head">
          <button
            type="button"
            className="calcs-sec-toggle"
            aria-expanded={!collapsed.matrix}
            onClick={() => toggleSection("matrix")}
          >
            <div>
              <span className="calcs-sec-eyebrow">
                {t("세부 계산 지표", "COMBAT BREAKDOWN")}
              </span>
              <h3 className="calcs-sec-title">
                {t("공격 · 방어 · 유지력 매트릭스", "Offence, Defence & Sustain")}
              </h3>
            </div>
            <span className="calcs-chevron-chip" aria-hidden="true">
              {collapsed.matrix ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
            </span>
          </button>
        </div>

        {!collapsed.matrix && (
          <div className="calcs-matrix-grid">
            {statGroups.map((g) => (
              <div key={g.title} className={`calcs-matrix-col accent-${g.accent}`}>
                <h4 className="calcs-matrix-title">{g.title}</h4>
                <div className="calcs-matrix-rows">
                  {g.rows
                    .filter((r) => s[r.key] !== undefined && s[r.key] !== null)
                    .map((r) => (
                      <div key={r.key} className="calcs-matrix-row">
                        <span className="k">{isKo ? r.labelKo : r.labelEn}</span>
                        <span className="v">{formatCalcValue(s[r.key], r.format)}</span>
                      </div>
                    ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* 3. 빌드 정직성 검증 섹션 */}
      <section
        ref={validationSectionRef}
        className={`calcs-section ${collapsed.validation ? "is-collapsed" : ""}`}
        aria-label={t("빌드 정직성 검증", "Build validation")}
      >
        <div className="calcs-sec-head">
          <button
            type="button"
            className="calcs-sec-toggle"
            aria-expanded={!collapsed.validation}
            onClick={() => toggleSection("validation")}
          >
            <div>
              <span className="calcs-sec-eyebrow">{t("정직성 검사", "BUILD INTEGRITY")}</span>
              <h3 className="calcs-sec-title">
                {t("빌드 정직성 검증", "Build Validation Findings")}
              </h3>
            </div>
            <div className="calcs-sec-head-meta">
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
              <span className="calcs-chevron-chip" aria-hidden="true">
                {collapsed.validation ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
              </span>
            </div>
          </button>
        </div>

        {!collapsed.validation &&
          (state.validation.findings.length === 0 ? (
            <div className="calcs-valid-ok">
              <CheckCircle2 size={15} />
              <span>
                {t(
                  "검출된 경고나 주의 사항이 없습니다. 계산된 수치 그대로 플레이할 수 있습니다.",
                  "No validation errors or cautions found. This build is playable as calculated.",
                )}
              </span>
            </div>
          ) : (
            <div className="calcs-finding-list">
              {state.validation.findings.map((f, i) => (
                <div
                  key={i}
                  className={`calcs-finding-row is-${f.weight}`}
                  title={isKo ? `[${f.weight.toUpperCase()} · ${f.rule}] ${f.message}` : undefined}
                >
                  <span
                    className={`pill ${f.weight === "error" ? "error" : f.weight === "caution" ? "caution" : ""}`}
                  >
                    {formatFindingBadge(f.weight, f.rule, isKo)}
                  </span>
                  <span className="calcs-finding-msg">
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
          ))}
      </section>

      {/* 4. 내 빌드 패치 영향 리포트 섹션 (한글 DiffFields 공용 + 유저 친화 패치 버전 + 접기/펼치기) */}
      {!readOnly && (
        <section
          ref={impactSectionRef}
          className={`calcs-section calcs-impact-section ${collapsed.impact ? "is-collapsed" : ""}`}
          aria-label={t("내 빌드 패치 영향 리포트", "Build patch impact report")}
        >
          <div className="calcs-sec-head is-wrap">
            <button
              type="button"
              className="calcs-sec-toggle is-inline"
              aria-expanded={!collapsed.impact}
              onClick={() => toggleSection("impact")}
            >
              <div>
                <span className="calcs-sec-eyebrow">
                  <History size={11} /> {t("패치 변경점 추적", "PATCH IMPACT TRACKER")}
                </span>
                <h3 className="calcs-sec-title">
                  {t("내 빌드 패치 영향 리포트", "Build Patch Impact Report")}
                </h3>
              </div>
              {collapsed.impact && impact && (
                <div className="calcs-collapsed-pills">
                  {impact.counts.nerf > 0 && (
                    <span className="pill error">
                      {t(`하향 ${impact.counts.nerf}`, `Nerf ${impact.counts.nerf}`)}
                    </span>
                  )}
                  {impact.counts.adjusted > 0 && (
                    <span className="pill caution">
                      {t(`조정 ${impact.counts.adjusted}`, `Adjusted ${impact.counts.adjusted}`)}
                    </span>
                  )}
                  {impact.counts.buff > 0 && (
                    <span className="pill ok">
                      {t(`상향 ${impact.counts.buff}`, `Buff ${impact.counts.buff}`)}
                    </span>
                  )}
                  {impact.counts.total === 0 && (
                    <span className="pill ok">{t("변동 없음", "No Changes")}</span>
                  )}
                </div>
              )}
            </button>

            <div className="calcs-sec-head-controls">
              {!collapsed.impact && impact && comparableSnaps.list.length >= 2 && (
                <div className="patch-impact-range">
                  <select
                    className="input-field patch-impact-select"
                    aria-label={t("이전 기준 패치", "From patch")}
                    value={impactFrom || impact.transition?.fromSnapshotId || ""}
                    onChange={(e) => handleImpactFromChange(e.target.value)}
                  >
                    {comparableSnaps.list.map((sn, snIdx) => (
                      <option
                        key={sn.snapshotId}
                        value={sn.snapshotId}
                        disabled={snIdx === comparableSnaps.list.length - 1}
                      >
                        {fallbackSnapshotLabel(
                          sn,
                          impact.game,
                          isKo,
                          comparableSnaps.dedupedByGameVersion,
                        )}
                      </option>
                    ))}
                  </select>
                  <span className="patch-impact-arrow">→</span>
                  <select
                    className="input-field patch-impact-select"
                    aria-label={t("비교 대상 패치", "To patch")}
                    value={impactTo || impact.transition?.toSnapshotId || ""}
                    onChange={(e) => handleImpactToChange(e.target.value)}
                  >
                    {comparableSnaps.list.map((sn, snIdx) => (
                      <option key={sn.snapshotId} value={sn.snapshotId} disabled={snIdx === 0}>
                        {fallbackSnapshotLabel(
                          sn,
                          impact.game,
                          isKo,
                          comparableSnaps.dedupedByGameVersion,
                        )}
                      </option>
                    ))}
                  </select>
                  {(impactFrom || impactTo) && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        setExpandedEntries({});
                        setImpactFrom("");
                        setImpactTo("");
                      }}
                    >
                      {t("최신", "Latest")}
                    </button>
                  )}
                </div>
              )}

              <button
                type="button"
                className="calcs-chevron-btn"
                aria-expanded={!collapsed.impact}
                aria-label={
                  collapsed.impact
                    ? t("패치 영향 리포트 펼치기", "Expand patch impact report")
                    : t("패치 영향 리포트 접기", "Collapse patch impact report")
                }
                onClick={() => toggleSection("impact")}
              >
                {collapsed.impact ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
              </button>
            </div>
          </div>

          {!collapsed.impact && (
            <>
              {impactErr && <div className="error-box">{impactErr}</div>}
              {impactLoading && !impact && (
                <div className="calcs-muted-note">
                  {t("패치 변경 이력을 대조하는 중...", "Checking patch history for this build...")}
                </div>
              )}

              {impact && (
                <div className={`calcs-impact-body ${impactLoading ? "is-loading" : ""}`}>
                  <div className="patch-impact-summary">
                    {transitionMeta?.display && (
                      <span
                        className="patch-impact-period"
                        title={
                          transitionMeta.technical
                            ? t(
                                `데이터 기준: ${transitionMeta.technical}`,
                                `Data reference: ${transitionMeta.technical}`,
                              )
                            : undefined
                        }
                      >
                        {transitionMeta.display}
                      </span>
                    )}
                    {impactLoading && (
                      <span className="patch-impact-loading-pill">
                        <Loader2 size={11} className="spin" />
                        <span>{t("비교 중...", "Updating...")}</span>
                      </span>
                    )}
                    {clientGemLabel && (
                      <span className="patch-impact-source-badge">{clientGemLabel}</span>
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
                    <div className="calcs-muted-note">
                      {t(
                        "이 게임의 패치 비교 스냅샷이 아직 준비되지 않았습니다.",
                        "No patch comparison snapshot is available for this game yet.",
                      )}
                    </div>
                  ) : impact.counts.total === 0 ? (
                    <div className="calcs-valid-ok">
                      <CheckCircle2 size={15} />
                      <span>
                        {t(
                          "현재 빌드의 장착 장비·소켓 젬·할당 패시브 중 이 구간에서 변경된 항목이 없습니다.",
                          "None of your equipped items, socketed gems, or allocated passives changed in this patch range.",
                        )}
                      </span>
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
                              {title} <span>({list.length})</span>
                            </div>
                            <div className="patch-impact-list">
                              {list.map((entry, idx) => {
                                const rowKey = `${entry.source}:${entry.id}:${idx}`;
                                const normalized = normalizeImpactChanges(entry.changes, isGemling);
                                const isExpanded = Boolean(expandedEntries[rowKey]);
                                const visibleChanges = isExpanded
                                  ? normalized
                                  : normalized.slice(0, 4);
                                const hiddenCount = Math.max(0, normalized.length - 4);
                                const slotText = entry.slot
                                  ? equipmentSlotLabel(entry.slot, isKo)
                                  : null;

                                return (
                                  <div
                                    key={rowKey}
                                    className={`patch-impact-row is-${entry.direction}`}
                                  >
                                    <div className="patch-impact-row-head">
                                      <span
                                        className={`pill ${
                                          entry.direction === "nerf" ||
                                          entry.direction === "removed"
                                            ? "error"
                                            : entry.direction === "buff" ||
                                                entry.direction === "added"
                                              ? "ok"
                                              : "caution"
                                        }`}
                                      >
                                        {formatImpactDirection(entry.direction)}
                                      </span>
                                      {entry.iconUrl && (
                                        <img
                                          src={entry.iconUrl}
                                          alt=""
                                          className="patch-impact-icon"
                                          width={22}
                                          height={22}
                                          loading="lazy"
                                          decoding="async"
                                        />
                                      )}
                                      <strong className="patch-impact-name">
                                        {isKo && entry.nameKo ? entry.nameKo : entry.name}
                                      </strong>
                                      {isKo && entry.nameKo && entry.nameKo !== entry.name && (
                                        <span className="patch-impact-en">{entry.name}</span>
                                      )}
                                      {slotText && (
                                        <span className="patch-impact-meta">{slotText}</span>
                                      )}
                                      {entry.source === "client_1_0" && (
                                        <span className="patch-impact-meta is-client">
                                          {t("1.0 실측", "1.0 Client")}
                                        </span>
                                      )}
                                      {normalized.length > 0 && (
                                        <span className="patch-impact-meta is-count">
                                          {t(`변경 ${normalized.length}건`, `${normalized.length} changes`)}
                                        </span>
                                      )}
                                      <a
                                        href={dbDetailHref(entry)}
                                        target="_blank"
                                        rel="noreferrer"
                                        className="patch-impact-link"
                                        title={t(
                                          "DB 상세 페이지에서 전체 변경 이력 보기",
                                          "Open full change history in DB",
                                        )}
                                      >
                                        <span>{t("DB 상세", "DB")}</span>
                                        <ExternalLink size={11} />
                                      </a>
                                    </div>

                                    {visibleChanges.length > 0 && (
                                      <div className="calcs-diff-wrap">
                                        <DiffFields changes={visibleChanges} game={state.game} />
                                        {hiddenCount > 0 && (
                                          <button
                                            type="button"
                                            className="patch-impact-expand-btn"
                                            onClick={() =>
                                              setExpandedEntries((prev) => ({
                                                ...prev,
                                                [rowKey]: !prev[rowKey],
                                              }))
                                            }
                                          >
                                            {isExpanded ? (
                                              <>
                                                <ChevronUp size={13} />
                                                <span>{t("변경 내역 접기", "Show fewer")}</span>
                                              </>
                                            ) : (
                                              <>
                                                <ChevronDown size={13} />
                                                <span>
                                                  {t(
                                                    `외 ${hiddenCount}건 더 보기`,
                                                    `Show ${hiddenCount} more`,
                                                  )}
                                                </span>
                                              </>
                                            )}
                                          </button>
                                        )}
                                      </div>
                                    )}
                                  </div>
                                );
                              })}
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
                      <ul className="calcs-unmodelled-list">
                        {(impact.measurability.unmodelledLines ?? []).map((line, idx) => {
                          const parsed = formatUnmodelledLine(line);
                          return (
                            <li key={idx}>
                              {parsed.tag && <span className="calcs-unmod-tag">{parsed.tag}</span>}
                              {parsed.subject && (
                                <strong className="calcs-unmod-subj">{parsed.subject}</strong>
                              )}
                              <span className="calcs-unmod-text">{parsed.text}</span>
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </section>
      )}

      {/* 5. 실측 병목 & 한계효용 진단 섹션 (아트워크 배경 배너 + 접기/펼치기 + 구조화 결과) */}
      {!readOnly && (
        <section
          className={`calcs-audit-section ${collapsed.audit ? "is-collapsed" : ""}`}
          aria-label={t("실측 병목 진단", "Measured bottleneck audit")}
        >
          <div className={`calcs-audit-banner ${collapsed.audit ? "is-collapsed" : ""}`}>
            <div className="calcs-audit-art" aria-hidden="true">
              <img src={calcsAuditBgUrl} alt="" loading="lazy" decoding="async" />
              <div className="calcs-audit-scrim" />
            </div>

            <div className="calcs-audit-banner-body">
              <button
                type="button"
                className="calcs-audit-copy calcs-collapse-trigger"
                aria-expanded={!collapsed.audit}
                onClick={() => toggleSection("audit")}
              >
                <span className="calcs-eyebrow">
                  {t("실측 엔진 오딧", "MEASURED ENGINE AUDIT")}
                </span>
                <h3>
                  {t(
                    "실측 병목 · 슬롯 기여도 · 저효율 패시브 진단",
                    "Measured Bottleneck, Slot & Passive Audit",
                  )}
                </h3>
                {!collapsed.audit && (
                  <p>
                    {t(
                      "실제 PoB 엔진에서 장비·패시브 분기·스탯 한계효용을 하나씩 제거·주입해 진짜 투자 효율을 측정합니다.",
                      "Measures real marginal stat gains, equipment slot contributions, and lowest-efficiency passive branches in PoB.",
                    )}
                  </p>
                )}
              </button>

              <div className="calcs-audit-actions">
                <button
                  type="button"
                  className="btn btn-gold calcs-audit-cta"
                  onClick={runDiagnose}
                  disabled={loading}
                >
                  <Activity size={14} />
                  <span>
                    {loading
                      ? t("실측 진단 중...", "Running Diagnosis...")
                      : t("병목 진단 실행", "Run Diagnosis")}
                  </span>
                </button>
                <button
                  type="button"
                  className="calcs-chevron-btn"
                  aria-expanded={!collapsed.audit}
                  aria-label={
                    collapsed.audit
                      ? t("병목 진단 섹션 펼치기", "Expand audit section")
                      : t("병목 진단 섹션 접기", "Collapse audit section")
                  }
                  onClick={() => toggleSection("audit")}
                >
                  {collapsed.audit ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
                </button>
              </div>
            </div>
          </div>

          {!collapsed.audit && err && <div className="error-banner">{err}</div>}

          {!collapsed.audit && diag && (
            <div className="diag-grid calcs-audit-results">
              {/* 한계효용 민감도 */}
              {sensitivityProbes.length > 0 && (
                <div className="diag-subcard">
                  <div className="diag-subcard-title">
                    {t("스탯 한계효용 민감도 (투자 효율 순)", "Stat Marginal Sensitivity")}
                  </div>
                  <div className="diag-bar-list">
                    {sensitivityProbes.map((p) => {
                      const primary =
                        Math.abs(p.dpsPct) >= Math.abs(p.ehpPct) ? p.dpsPct : p.ehpPct;
                      const isEhp = Math.abs(p.ehpPct) > Math.abs(p.dpsPct);
                      return (
                        <div key={p.label} className="diag-bar-row">
                          <span className="k" title={p.label}>
                            {p.label}
                          </span>
                          <div className="diag-bar-track">
                            <div
                              className={`diag-bar-fill ${isEhp ? "is-ehp" : "is-dps"}`}
                              style={{
                                width: `${Math.min(100, Math.max(6, Math.abs(primary) * 4))}%`,
                              }}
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
                    {branchAudit.weakest.slice(0, 6).map((b) => {
                      const branchName = isKo
                        ? translateNode(state.game, {
                            id: b.root,
                            name: b.name,
                            type: "Notable",
                            x: 0,
                            y: 0,
                            stats: [],
                            ascendancy: null,
                            linked: [],
                            group: null,
                            orbit: null,
                          }).name.text || b.name
                        : b.name;
                      return (
                        <div key={b.root} className="diag-table-row">
                          <span className="name">
                            {branchName} <small>({b.points}pt)</small>
                          </span>
                          <span className="num">
                            DPS{" "}
                            {b.damage_loss_per_point != null
                              ? `${(b.damage_loss_per_point * 100).toFixed(2)}%/pt`
                              : "-"}
                          </span>
                          <span className="num">
                            EHP{" "}
                            {b.ehp_loss_per_point != null
                              ? `${(b.ehp_loss_per_point * 100).toFixed(2)}%/pt`
                              : "-"}
                          </span>
                        </div>
                      );
                    })}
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
                          <strong>{equipmentSlotLabel(row.slot, isKo)}</strong>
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
                              {row.damage_loss != null
                                ? `${(row.damage_loss * 100).toFixed(1)}%`
                                : "-"}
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
              <details
                style={{ gridColumn: "1 / -1", fontSize: 11.5, color: "var(--text-muted)" }}
              >
                <summary style={{ cursor: "pointer" }}>
                  {t("원본 JSON 진단 데이터 펼치기", "Inspect raw diagnosis JSON")}
                </summary>
                <pre className="calcs-raw-json">{JSON.stringify(diag, null, 2)}</pre>
              </details>
            </div>
          )}
        </section>
      )}
    </div>
  );
};
