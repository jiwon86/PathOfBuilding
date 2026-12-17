// 인게임 Path of Exile 1 & 2 원본 규격을 따르는 패시브/아이템 툴팁 컴포넌트 (KOR 공식 번역 · 임시 번역 · 원문 보기 지원)

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Check, Languages, Loader2, RotateCcw, SlidersHorizontal } from "lucide-react";
import { translateCostString, useGameI18n, type TranslatedText } from "../gameI18n";
import { useI18n } from "../i18n";
import { passivePrerequisites, passiveUnlockAscendancy } from "../passiveNodeUnlock";
import {
  CurrencyTooltipHeader,
  ItemTooltipHeader,
  ItemTooltipSeparator,
  NormalItemTooltipHeader,
} from "../tooltip/ItemTooltipHeader";
import { isRunicEquipmentBase, resolveTooltipHeaderKind } from "../tooltip/runicEquipment";
import type {
  GameId,
  GemSocketColor,
  GemTooltipData,
  GemTooltipProperties,
  GemTooltipStatLine,
  ItemRollLine,
  ItemRollSection,
  ItemSocketEntry,
  ItemSummary,
  NodeDeltaResponse,
  NodeStatDelta,
  SlotRuneEntry,
  TooltipDiffKind,
  TooltipPatchBanner,
  TooltipPropertyDiff,
  TreeAssetManifest,
  TreeLayoutNode,
} from "../types";
import { cleanPoBModTags, tooltipModLines, type ItemModDiff, type ModChange } from "./itemModDiff";
import { RollSliderControl } from "./RollSliderControl";
import {
  applyRollPreviewToLine,
  clampRollFraction,
  formatRollRangeLabel,
  inputValueToRollRange,
  resolveRollControlSpec,
  rollLineKey,
  sliderValueToRollRange,
} from "./uniqueRollMath";
import { splitInlineNumericDiff, type DiffTextLine } from "../db/patchTooltipDiff";
import { FlavourText, useFlavourText } from "./FlavourText";
import { PassiveAnointRecipe } from "./PassiveAnointRecipe";
import { PassiveVariantOptionsPreview, StatLineContent } from "./PassiveStatLine";
import { PoeKeywordText } from "./PoeKeywords";
import { slotPlaceholderUrl } from "./SlotSilhouette";

export const PoeDivider: React.FC<{ tone?: string }> = ({ tone = "gold" }) => (
  <div className={`poe-tt-divider tone-${tone}`} aria-hidden="true">
    <span className="poe-tt-divider-pip" />
  </div>
);

const PATCH_DIR_LABELS: Record<TooltipPatchBanner["direction"], [string, string]> = {
  buff: ["상향", "Buff"],
  nerf: ["하향", "Nerf"],
  adjusted: ["조정", "Adjusted"],
  added: ["신규", "Added"],
  removed: ["삭제", "Removed"],
};

// 패치 이력 호버 툴팁 상단에 비교 버전과 방향 배지를 간결하게 표시한다.
const PatchBannerStrip: React.FC<{ banner: TooltipPatchBanner; useKo: boolean }> = ({ banner, useKo }) => (
  <div className={`poe-tt-patch-banner dir-${banner.direction}`}>
    <span className={`poe-tt-patch-pill dir-${banner.direction}`}>
      {PATCH_DIR_LABELS[banner.direction][useKo ? 0 : 1]}
    </span>
    <span className="poe-tt-patch-label">{banner.label}</span>
  </div>
);

// 패치 이력 호버 툴팁 내 기본 수치(방어도·비용·쿨타임·공격 피해 등)의 빗금 전후 비교 블록.
const PatchPropertyDiffs: React.FC<{ diffs: TooltipPropertyDiff[]; useKo: boolean }> = ({ diffs, useKo }) => {
  if (!diffs.length) return null;
  return (
    <div className="poe-tt-prop-diffs">
      <div className="poe-tt-section-label">
        {useKo ? "변경된 수치" : "Changed Values"}
      </div>
      {diffs.map((d, idx) => (
        <div key={d.field + idx} className={`poe-tt-prop-diff-row dir-${d.direction}`}>
          <span className="k">{useKo ? d.labelKo : d.labelEn}:</span>
          <span className="vals">
            {d.before && <del className="is-diff-removed">{d.before}</del>}
            {d.before && d.after && <span className="arrow" aria-hidden="true">→</span>}
            {d.after && (
              <strong className={d.direction === "buff" ? "is-diff-upgraded" : d.direction === "nerf" ? "is-diff-downgraded" : "is-diff-changed"}>
                {d.after}
              </strong>
            )}
            {d.delta && <span className="poe-tt-diff-badge">{d.delta}</span>}
          </span>
        </div>
      ))}
    </div>
  );
};

// 문구 틀은 같고 수치만 바뀐 변경은 한 줄 안에서 구 수치만 빗금 처리하고 새 수치를 바로 옆에 표기한다.
// 문구·메커니즘 자체가 바뀐 경우에만 이전 줄(전체 빨간 빗금) + 새 줄 2줄로 폴백한다.
const DiffModLine: React.FC<{
  game: GameId;
  useKo: boolean;
  afterText: string;
  afterSourceEn: string;
  beforeText?: string;
  beforeSourceEn?: string;
  diffKind?: TooltipDiffKind | ModChange["kind"];
  baseClassName: string;
  badge?: React.ReactNode;
  trailing?: React.ReactNode;
}> = ({
  game,
  useKo,
  afterText,
  afterSourceEn,
  beforeText,
  beforeSourceEn,
  diffKind,
  baseClassName,
  badge,
  trailing,
}) => {
  if (beforeText && beforeText.trim() && diffKind && diffKind !== "removed" && diffKind !== "added") {
    const segments = splitInlineNumericDiff(beforeText, afterText);
    if (segments) {
      return (
        <div className={`${baseClassName} is-inline-num-diff is-diff-${diffKind}`}>
          {segments.map((seg, idx) =>
            seg.type === "text" ? (
              <PoeKeywordText
                key={idx}
                game={game}
                text={seg.text}
                useKo={useKo}
                sourceEn={afterSourceEn}
              />
            ) : (
              <span key={idx} className="poe-tt-num-diff">
                <del className="poe-tt-num-old">{seg.before}</del>
                <span className="poe-tt-num-arrow" aria-hidden="true">→</span>
                <ins className="poe-tt-num-new">{seg.after}</ins>
              </span>
            ),
          )}
          {badge}
          {trailing}
        </div>
      );
    }
    return (
      <>
        <div className={`${baseClassName} is-diff-removed`}>
          <PoeKeywordText
            game={game}
            text={beforeText}
            useKo={useKo}
            sourceEn={beforeSourceEn ?? beforeText}
          />
        </div>
        <div className={`${baseClassName} is-diff-${diffKind}`}>
          <PoeKeywordText
            game={game}
            text={afterText}
            useKo={useKo}
            sourceEn={afterSourceEn}
          />
          {badge}
          {trailing}
        </div>
      </>
    );
  }
  const diffClass = diffKind ? ` is-diff-${diffKind}` : "";
  return (
    <div className={`${baseClassName}${diffClass}`}>
      <StatLineContent game={game} text={afterText} sourceEn={afterSourceEn} useKo={useKo} />
      {badge}
      {trailing}
    </div>
  );
};

export type PassiveSpecialBadgeTone =
  | "oracle"
  | "conditional"
  | "anoint"
  | "sinister"
  | "free";

export interface PassiveSpecialBadge {
  kind: PassiveSpecialBadgeTone;
  tone: PassiveSpecialBadgeTone;
  label: string;
  shortLabel: string;
}

/** 특수·히든 패시브 유형에 따른 라벨·색상 배지 목록 반환 (툴팁·캔버스 공용) */
export function getPassiveSpecialBadges(
  node: TreeLayoutNode,
  isKo: boolean,
  showOriginal = false,
  translatedAsc?: string,
): PassiveSpecialBadge[] {
  const ko = isKo && !showOriginal;
  const badges: PassiveSpecialBadge[] = [];

  const asc = passiveUnlockAscendancy(node);
  if (asc) {
    const ascKo = asc === "Oracle" ? "오라클" : translatedAsc || asc;
    badges.push({
      kind: "oracle",
      tone: "oracle",
      label: ko ? `${ascKo} 히든` : `${asc} Hidden`,
      shortLabel: ko ? `${ascKo} 히든` : asc,
    });
  } else if (passivePrerequisites(node).length > 0) {
    badges.push({
      kind: "conditional",
      tone: "conditional",
      label: ko ? "조건부 히든" : "Conditional Hidden",
      shortLabel: ko ? "조건부 히든" : "Hidden",
    });
  }

  if (node.isAnointOnly) {
    badges.push({
      kind: "anoint",
      tone: "anoint",
      label: ko ? "히든 성유" : "Hidden Anoint",
      shortLabel: ko ? "히든 성유" : "Anoint",
    });
  }

  if (node.sinister) {
    badges.push({
      kind: "sinister",
      tone: "sinister",
      label: ko ? "불길한 소켓" : "Sinister Socket",
      shortLabel: ko ? "불길한 소켓" : "Sinister",
    });
  }

  if (node.isFreeAllocate) {
    badges.push({
      kind: "free",
      tone: "free",
      label: ko ? "무료 할당" : "Free Allocate",
      shortLabel: ko ? "무료" : "Free",
    });
  }

  return badges;
}

function passiveThemeClass(node: TreeLayoutNode): string {
  if (node.ascendancy) return "ascendancy";
  if (node.type === "Keystone") return "keystone";
  if (node.type === "Notable") return "notable";
  if (node.type === "Mastery") return "mastery";
  if (node.type === "Socket" || node.containsJewelSocket) return "socket";
  return "normal";
}

function passiveTypeLabel(
  node: TreeLayoutNode,
  isKo: boolean,
  showOriginal: boolean,
  translatedAsc?: string,
): string {
  const ko = isKo && !showOriginal;
  if (node.ascendancy) {
    const ascLabel = ko && translatedAsc ? translatedAsc : node.ascendancy;
    if (!ko) return `${ascLabel} · ${node.type}`;
    const typeKo =
      node.type === "Keystone"
        ? "핵심"
        : node.type === "Notable"
          ? "주요"
          : node.type === "AscendClassStart"
            ? "전직 시작"
            : "소형";
    return `${ascLabel} · ${typeKo}`;
  }
  if (node.type === "Keystone") return ko ? "핵심 패시브" : "Keystone Passive";
  if (node.type === "Notable") return ko ? "주요 패시브" : "Notable Passive";
  if (node.type === "Mastery") return ko ? "숙련" : "Mastery";
  if (node.type === "Socket" || node.containsJewelSocket) return ko ? "주얼 소켓" : "Jewel Socket";
  return ko ? "패시브 스킬" : "Passive Skill";
}

// PoE 원본 스탯 문자열의 내부 줄바꿈을 분리하고 괄호 안내문(리마인더)을 구분
function parseRawStatLines(stats: string[]): Array<{ text: string; isReminder: boolean }> {
  const out: Array<{ text: string; isReminder: boolean }> = [];
  for (const raw of stats) {
    for (const part of raw.split(/\r?\n/)) {
      const text = part.trim();
      if (!text) continue;
      const isReminder = text.startsWith("(") && text.endsWith(")") && text.length > 10;
      out.push({ text, isReminder });
    }
  }
  return out;
}

// 패시브 노드 호버 변화량(Node Power / Stat Diff) 한국어 라벨 및 포맷 유틸
const NODE_DELTA_LABELS_KO: Record<string, string> = {
  FullDPS: "전체 DPS",
  CombinedDPS: "주력 스킬 DPS",
  "Minion.CombinedDPS": "소환수 DPS",
  TotalEHP: "EHP (유효체력)",
  Life: "생명력",
  EnergyShield: "에너지 보호막",
  Mana: "마나",
  Spirit: "정신력",
  FireResist: "화염 저항",
  ColdResist: "냉기 저항",
  LightningResist: "번개 저항",
  ChaosResist: "카오스 저항",
  PhysicalMaximumHitTaken: "물리 Max Hit",
  ElementalMaximumHitTaken: "원소 Max Hit",
  ChaosMaximumHitTaken: "카오스 Max Hit",
  Armour: "방어도",
  Evasion: "회피",
  BlockChance: "막기 확률",
  SpellBlockChance: "주문 막기",
  CritChance: "치명타 확률",
  Speed: "공격·시전 속도",
  ManaRegenRecovery: "마나 회복/초",
  LifeRegenRecovery: "생명력 재생/초",
  EnergyShieldRegenRecovery: "ES 재생/초",
  LifeLeechGainRate: "생명력 흡수/초",
  ManaLeechGainRate: "마나 흡수/초",
  EnergyShieldLeechGainRate: "ES 흡수/초",
  StunThreshold: "기절 한계치",
  AilmentThreshold: "상태 이상 한계치",
  DeflectionRating: "튕겨내기 평점",
  EffectiveMovementSpeedMod: "이동 속도",
  HitChance: "명중률",
  "MainHand.Accuracy": "주 무기 명중",
  "OffHand.Accuracy": "보조 무기 명중",
  Accuracy: "명중",
  SurroundedRadiusMetres: "포위 반경",
  SurroundedRadius: "포위 반경",
  PresenceRadiusMetres: "존재감 반경",
  PresenceRadius: "존재감 반경",
  EnergyShieldRecharge: "ES 재충전/초",
  EnergyShieldRechargeDelay: "ES 재충전 지연",
  LifeRecoup: "생명력 회복 전환",
  ManaRecoup: "마나 회복 전환",
  EnergyShieldRecoup: "ES 회복 전환",
  Str: "힘",
  Dex: "민첩",
  Int: "지능",
};

// 수치가 낮아질수록 이득인 스탯 (예: ES 재충전 시작 지연 시간)
const LOWER_IS_BETTER_DELTA_KEYS = new Set<string>(["EnergyShieldRechargeDelay"]);

function formatDeltaValue(row: NodeStatDelta): string {
  const sign = row.delta > 0 ? "+" : "";
  const abs = Math.abs(row.delta);
  const unit = row.unit ?? "flat";
  let numStr: string;
  if (unit === "pct") {
    numStr = `${sign}${Number.isInteger(row.delta) ? row.delta : row.delta.toFixed(1)}%`;
  } else if (unit === "mult" || (row.key === "EffectiveMovementSpeedMod" && unit !== "pct")) {
    const pctPts = row.delta * 100;
    const rounded = Math.abs(pctPts - Math.round(pctPts)) < 0.05 ? Math.round(pctPts) : Number(pctPts.toFixed(1));
    numStr = `${sign}${rounded}%`;
  } else if (unit === "metres" || row.key === "SurroundedRadiusMetres" || row.key === "PresenceRadiusMetres") {
    numStr = `${sign}${row.delta.toFixed(1)}m`;
  } else if (unit === "rate") {
    numStr = `${sign}${abs >= 10 ? row.delta.toFixed(1) : row.delta.toFixed(2)}/s`;
  } else if (unit === "sec" || row.key === "EnergyShieldRechargeDelay") {
    numStr = `${sign}${abs >= 10 ? row.delta.toFixed(1) : row.delta.toFixed(2)}s`;
  } else if (abs >= 1_000_000) {
    numStr = `${sign}${(row.delta / 1_000_000).toFixed(2)}M`;
  } else if (abs >= 100) {
    numStr = `${sign}${Math.round(row.delta).toLocaleString()}`;
  } else if (Number.isInteger(row.delta)) {
    numStr = `${sign}${row.delta}`;
  } else {
    numStr = `${sign}${row.delta.toFixed(1)}`;
  }
  if (
    row.pct !== null &&
    row.pct !== undefined &&
    Number.isFinite(row.pct) &&
    Math.abs(row.pct) >= 0.05
  ) {
    const pSign = row.pct > 0 ? "+" : "";
    return `${numStr} (${pSign}${row.pct.toFixed(1)}%)`;
  }
  return numStr;
}

// KOR 모드에서 미번역 원문이 노출될 때 자동으로 1회 임시 번역을 요청하고 중복 루프를 방지하는 공용 훅
function useAutoTempTranslate(
  enabled: boolean,
  game: GameId,
  texts: string[],
  resetKey: string,
) {
  const { packs, loadingGame, errorGame, ensurePack, requestTempTranslate } = useGameI18n();
  const pack = packs[game];
  const loading = Boolean(loadingGame[game]);
  const packError = enabled && !pack && !loading ? errorGame[game] : null;
  const canTranslate = enabled && Boolean(pack) && !loading;
  const packLoading = enabled && !canTranslate && !packError;
  const [mtBusy, setMtBusy] = useState(false);
  const [mtErr, setMtErr] = useState<string | null>(null);
  const attemptedSigRef = useRef<string>("");
  const requestId = useRef(0);
  const textsRef = useRef(texts);
  textsRef.current = texts;
  const sig = texts.length > 0 ? `${game}\u0000${texts.join("\u0000")}` : "";

  useEffect(() => {
    if (enabled && !pack && !loading && !packError) void ensurePack(game);
  }, [enabled, game, pack, loading, packError, ensurePack]);

  useEffect(() => {
    setMtErr(null);
    setMtBusy(false);
    attemptedSigRef.current = "";
    return () => { requestId.current += 1; };
  }, [resetKey]);

  const translate = useCallback(async (signature: string, source: string[]) => {
    const id = ++requestId.current;
    attemptedSigRef.current = signature;
    setMtBusy(true);
    setMtErr(null);
    const res = await requestTempTranslate(game, source);
    // 원문을 보는 동안에도 같은 항목의 요청을 마무리하고, 이전 항목의 응답은 버린다.
    if (id !== requestId.current) return;
    setMtBusy(false);
    if (!res.ok) setMtErr(res.error || "임시 번역 실패");
  }, [game, requestTempTranslate]);

  useEffect(() => {
    if (!canTranslate || !sig || attemptedSigRef.current === sig) return;
    // 짧게 스쳐 지나간 툴팁은 번역을 요청하지 않는다.
    const timer = window.setTimeout(() => {
      if (attemptedSigRef.current !== sig) void translate(sig, textsRef.current);
    }, 80);
    return () => window.clearTimeout(timer);
  }, [canTranslate, sig, resetKey, translate]);

  const handleTempTranslate = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (canTranslate && !mtBusy && textsRef.current.length) void translate(sig, textsRef.current);
  };

  const retryPack = (e: React.MouseEvent) => {
    e.stopPropagation();
    void ensurePack(game);
  };
  return { canTranslate, packLoading, packError, retryPack, mtBusy, mtErr: canTranslate ? mtErr : null, handleTempTranslate };
}

function TooltipPackStatus({ loading, error, retry }: {
  loading: boolean;
  error?: string | null;
  retry: (event: React.MouseEvent) => void;
}) {
  if (error) {
    return (
      <button type="button" className="poe-tt-btn" onClick={retry} title={error}>
        한국어 사전 다시 불러오기
      </button>
    );
  }
  if (loading) {
    return (
      <span className="poe-tt-origin-note is-mt-busy" role="status">
        <Loader2 size={10} className="spin" /> 공식 번역 불러오는 중...
      </span>
    );
  }
  return null;
}

interface PassiveTooltipProps {
  game: GameId;
  node: TreeLayoutNode;
  assets?: TreeAssetManifest;
  statusText?: string;
  statusKind?: "added" | "refunded" | "allocated" | "unallocated";
  /** 이 노드를 해금하는 데 필요한 선행 노드 목록 */
  unlockPrereqs?: Array<{ node: TreeLayoutNode; allocated: boolean }>;
  /** 이 노드가 선행 조건으로 해금하는 히든 노드 목록 */
  unlocksHiddenNodes?: TreeLayoutNode[];
  nodeDelta?: NodeDeltaResponse | null;
  deltaLoading?: boolean;
  /** 변화량 대신 보여 줄 안내 (예: 계산 슬롯 포화로 미리보기 대기 중) */
  deltaNotice?: string | null;
  /** 호버 수치 계산이 꺼져 있거나 로컬 편집 대기 중일 때 하단에 띄우는 짧은 안내 */
  deltaHint?: string | null;
  /** 패치 이력 비교 호버 시 툴팁 상단 배너 및 스탯 줄별 빗금/상향/하향 디프 */
  patchBanner?: TooltipPatchBanner;
  lineDiffs?: DiffTextLine[];
  style?: React.CSSProperties;
  onMouseEnter?: React.MouseEventHandler<HTMLDivElement>;
  onMouseLeave?: React.MouseEventHandler<HTMLDivElement>;
}

export const PoePassiveTooltip = React.forwardRef<HTMLDivElement, PassiveTooltipProps>(
  (
    {
      game,
      node,
      assets,
      statusText,
      statusKind,
      unlockPrereqs,
      unlocksHiddenNodes,
      nodeDelta,
      deltaLoading,
      deltaNotice,
      deltaHint,
      patchBanner,
      lineDiffs,
      style,
      onMouseEnter,
      onMouseLeave,
    },
    ref,
  ) => {
    const { isKo, lang } = useI18n();
    const { translateNode, translateStatLine } = useGameI18n();
    const [showOriginal, setShowOriginal] = useState(false);

    // 노드가 바뀌면 원문 토글 초기화
    useEffect(() => {
      setShowOriginal(false);
    }, [node.id, game]);

    const theme = passiveThemeClass(node);
    const tr = translateNode(game, node);
    const rawLines = parseRawStatLines(node.stats);
    const isJaPoe2 = lang === "ja" && game === "poe2";
    const useKoText = isKo && !showOriginal;
    const useLocalized = (isKo || isJaPoe2) && !showOriginal;
    const flavour = useFlavourText(game, useKoText, node.flavourText);
    const pending = Array.from(new Set([...tr.untranslatedTexts, ...flavour.untranslated]));
    const displayName = !useLocalized ? node.name || `Node #${node.id}` : tr.name.text;
    const displayStats = !useLocalized
      ? rawLines.map((l) => ({ ...l, original: l.text, origin: "en" as const }))
      : tr.stats;
    const specialBadges = getPassiveSpecialBadges(node, isKo, showOriginal, tr.ascendancy?.text);

    const { canTranslate, packLoading, packError, retryPack, mtBusy, mtErr, handleTempTranslate } = useAutoTempTranslate(
      isKo && !showOriginal,
      game,
      pending,
      `${game}:node:${node.id}`,
    );

    return (
      <div
        ref={ref}
        className={`poe-tooltip poe-tt-${theme}`}
        style={style}
        role="tooltip"
        onMouseEnter={onMouseEnter}
        onMouseLeave={onMouseLeave}
      >
        <div className="poe-tt-header">
          <span className="poe-tt-cap poe-tt-cap-l" aria-hidden="true" />
          <div className="poe-tt-title-block">
            <div className="poe-tt-title">
              {displayName}
              {isKo && !showOriginal && tr.name.origin === "mt" && (
                <span className="poe-tt-mt-tag" title="임시 기계 번역">
                  임시
                </span>
              )}
            </div>
            <div className="poe-tt-subtitle">
              {passiveTypeLabel(node, isKo, showOriginal, tr.ascendancy?.text)}
            </div>
            {specialBadges.length > 0 && (
              <div className="poe-tt-badge-row">
                {specialBadges.map((b) => (
                  <span key={b.kind} className={`poe-tt-badge badge-${b.tone}`}>
                    {b.label}
                  </span>
                ))}
              </div>
            )}
          </div>
          <span className="poe-tt-cap poe-tt-cap-r" aria-hidden="true" />
        </div>

        <div className="poe-tt-body">
          {patchBanner && (
            <>
              <PatchBannerStrip banner={patchBanner} useKo={useKoText} />
              <PoeDivider tone={theme} />
            </>
          )}
          {lineDiffs && lineDiffs.length > 0 ? (
            <div className="poe-tt-mods">
              {lineDiffs.map((ld, i) => {
                const trLine = useLocalized ? translateStatLine(game, ld.text) : null;
                const trBefore = ld.beforeText && useLocalized ? translateStatLine(game, ld.beforeText) : null;
                return (
                  <DiffModLine
                    key={i}
                    game={game}
                    useKo={useKoText}
                    afterText={trLine ? trLine.text : ld.text}
                    afterSourceEn={ld.text}
                    beforeText={ld.beforeText ? (trBefore ? trBefore.text : ld.beforeText) : undefined}
                    beforeSourceEn={ld.beforeText}
                    diffKind={ld.diffKind}
                    baseClassName="poe-tt-mod"
                    badge={ld.diffBadge ? <span className="poe-tt-diff-badge">{ld.diffBadge}</span> : null}
                  />
                );
              })}
            </div>
          ) : Boolean(node.variantOptions?.length) && typeof node.variantEffect !== "number" ? (
            <PassiveVariantOptionsPreview
              game={game}
              node={node}
              useKo={useKoText}
              useLocalized={useLocalized}
            />
          ) : displayStats.length > 0 ? (
            <div className="poe-tt-mods">
              {displayStats.map((line, i) => (
                <div key={i} className={line.isReminder ? "poe-tt-reminder" : "poe-tt-mod"}>
                  <StatLineContent
                    game={game}
                    text={line.text}
                    sourceEn={line.original}
                    useKo={useKoText}
                    useLocalized={useLocalized}
                    origin={line.origin}
                  />
                </div>
              ))}
            </div>
          ) : (
            <div className="poe-tt-reminder">
              {isKo && !showOriginal ? "직접 스탯 없음" : "No direct stat modifiers"}
            </div>
          )}

          {node.recipe && node.recipe.length > 0 && (
            <PassiveAnointRecipe game={game} recipe={node.recipe} useKo={useKoText} assets={assets} />
          )}

          {flavour.lines.length > 0 && (
            <>
              <PoeDivider tone={theme} />
              <FlavourText lines={flavour.lines} />
            </>
          )}

          {/* 불길한 주얼 소켓 및 조건부 히든 해금 조건·대상 안내 */}
          {node.sinister && (
            <div className="poe-tt-reminder">
              {useKoText
                ? "반경 주얼 효과가 적용되지 않는 독립 소켓입니다."
                : "Detached socket: jewel radius effects do not apply."}
            </div>
          )}

          {unlockPrereqs && unlockPrereqs.length > 0 && (
            <div className="poe-tt-hidden-box">
              <div className="poe-tt-hidden-title">
                {useKoText ? "해금 조건" : "Unlock Requirements"}
              </div>
              <div className="poe-tt-hidden-list">
                {unlockPrereqs.map((req) => {
                  const reqName = useLocalized
                    ? translateNode(game, req.node).name.text
                    : req.node.name || `Node #${req.node.id}`;
                  return (
                    <span
                      key={req.node.id}
                      className={`poe-tt-hidden-req ${req.allocated ? "is-met" : "is-missing"}`}
                    >
                      {req.allocated ? "✓" : "○"} {reqName}
                    </span>
                  );
                })}
              </div>
            </div>
          )}

          {unlocksHiddenNodes && unlocksHiddenNodes.length > 0 && (
            <div className="poe-tt-hidden-box">
              <div className="poe-tt-hidden-title">
                {useKoText ? "히든 해금 선행" : "Unlocks Hidden Passives"}
              </div>
              <div className="poe-tt-hidden-summary">
                {unlocksHiddenNodes.length > 5
                  ? useKoText
                    ? `오라클 히든 노드 ${unlocksHiddenNodes.length}개 해금`
                    : `Reveals ${unlocksHiddenNodes.length} hidden Oracle passives`
                  : unlocksHiddenNodes
                      .map((hn) =>
                        useLocalized
                          ? translateNode(game, hn).name.text
                          : hn.name || `Node #${hn.id}`,
                      )
                      .join(", ")}
              </div>
            </div>
          )}

          {/* PoB 실시간 할당·해제 시 + / - 스탯 변화량 (데스크톱 PoB Node Power 스타일) */}
          {(deltaLoading || nodeDelta || deltaNotice) && (
            <>
              <PoeDivider tone={theme} />
              <div className="poe-tt-delta-section">
                {deltaNotice && !deltaLoading && !nodeDelta ? (
                  <div className="poe-tt-delta-empty is-busy">{deltaNotice}</div>
                ) : deltaLoading && !nodeDelta ? (
                  <div className="poe-tt-delta-loading">
                    <Loader2 size={11} className="spin" />
                    <span>{isKo ? "할당·해제 변화량 계산 중..." : "Calculating stat impact..."}</span>
                  </div>
                ) : nodeDelta && !nodeDelta.reachable ? (
                  <div className="poe-tt-delta-empty">
                    {nodeDelta.reason ||
                      (nodeDelta.action === "deallocate"
                        ? isKo
                          ? "해제할 수 없는 노드입니다."
                          : "Cannot deallocate this node."
                        : isKo
                          ? "현재 트리에서 도달할 수 없는 노드입니다."
                          : "Not reachable from current tree.")}
                  </div>
                ) : nodeDelta ? (
                  <>
                    <div className="poe-tt-delta-head">
                      <span
                        className={`poe-tt-delta-action ${nodeDelta.action === "deallocate" ? "is-dealloc" : "is-alloc"}`}
                      >
                        {nodeDelta.action === "deallocate"
                          ? isKo
                            ? "해제 시 변화"
                            : "Removing this node"
                          : isKo
                            ? "할당 시 변화"
                            : "Allocating this node"}
                      </span>
                      <span className="poe-tt-delta-pts">
                        {nodeDelta.action === "deallocate"
                          ? nodeDelta.points > 1
                            ? isKo
                              ? `연쇄 ${nodeDelta.points} pt 회수`
                              : `Refunds ${nodeDelta.points} pts`
                            : isKo
                              ? "1 pt 회수"
                              : "Refunds 1 pt"
                          : nodeDelta.points > 1
                            ? isKo
                              ? `경로 포함 ${nodeDelta.points} pt`
                              : `${nodeDelta.points} pts (incl. path)`
                            : isKo
                              ? "1 pt"
                              : "1 pt"}
                      </span>
                    </div>

                    {nodeDelta.deltas.length > 0 ? (
                      <div className="poe-tt-delta-list">
                        {nodeDelta.deltas.slice(0, 12).map((row) => {
                          const invert = LOWER_IS_BETTER_DELTA_KEYS.has(row.key);
                          const isGood = invert ? row.delta < 0 : row.delta > 0;
                          const isBad = invert ? row.delta > 0 : row.delta < 0;
                          const label = isKo
                            ? NODE_DELTA_LABELS_KO[row.key] ?? row.label
                            : row.label;
                          return (
                            <div key={row.key} className="poe-tt-delta-row">
                              <span className="poe-tt-delta-label">{label}</span>
                              <span
                                className={`poe-tt-delta-val ${isGood ? "is-pos" : isBad ? "is-neg" : ""}`}
                              >
                                {formatDeltaValue(row)}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      <div className="poe-tt-delta-empty">
                        {isKo
                          ? "현재 전투 설정 기준 직접 수치 변화 없음"
                          : "No direct stat change under current config"}
                      </div>
                    )}

                    {nodeDelta.inactiveLines && nodeDelta.inactiveLines.length > 0 && (
                      <div
                        className="poe-tt-delta-inactive"
                        title={nodeDelta.inactiveLines.join("\n")}
                      >
                        {isKo
                          ? `ⓘ 현재 전투 조건에서 비활성 효과 ${nodeDelta.inactiveLines.length}줄`
                          : `ⓘ ${nodeDelta.inactiveLines.length} line(s) inactive under current combat config`}
                      </div>
                    )}

                    {nodeDelta.unmodelledLines && nodeDelta.unmodelledLines.length > 0 && (
                      <div
                        className="poe-tt-delta-warn"
                        title={nodeDelta.unmodelledLines.join("\n")}
                      >
                        {isKo
                          ? `⚠ PoB 미계산 효과 ${nodeDelta.unmodelledLines.length}줄 포함`
                          : `⚠ Includes ${nodeDelta.unmodelledLines.length} unmodelled line(s)`}
                      </div>
                    )}
                  </>
                ) : null}
              </div>
            </>
          )}

          {statusText && <>
            <PoeDivider tone={theme} />
            <div className={`poe-tt-status status-${statusKind ?? ""}`}>{statusText}</div>
          </>}
          {deltaHint && !deltaLoading && !nodeDelta && !deltaNotice && (
            <div className="poe-tt-delta-hint">{deltaHint}</div>
          )}

          {/* KOR/JA(PoE2) 툴팁 액션 바: 원문 보기 / 미번역 시 임시 번역(KO 전용) */}
          {(isKo || isJaPoe2) && (
            <div className="poe-tt-actions">
              <button
                type="button"
                className={`poe-tt-btn ${showOriginal ? "is-active" : ""}`}
                onClick={(e) => {
                  e.stopPropagation();
                  setShowOriginal((v) => !v);
                }}
              >
                {showOriginal
                  ? isJaPoe2
                    ? "翻訳を表示"
                    : "번역 보기"
                  : isJaPoe2
                    ? "原文を表示"
                    : "원문 보기"}
              </button>
              {isKo && (
                <>
                  <TooltipPackStatus loading={packLoading} error={packError} retry={retryPack} />
                  {canTranslate && mtBusy && (
                    <span className="poe-tt-origin-note is-mt-busy">
                      <Loader2 size={10} className="spin" /> 임시 번역 중...
                    </span>
                  )}
                  {canTranslate && !mtBusy && pending.length > 0 && (
                    <button
                      type="button"
                      className="poe-tt-btn poe-tt-btn-mt"
                      onClick={(e) => void handleTempTranslate(e)}
                    >
                      <Languages size={10} /> 임시 번역
                    </button>
                  )}
                  {canTranslate && !mtBusy && (tr.hasMt || flavour.hasMt) && (
                    <span className="poe-tt-origin-note is-mt-applied">임시 번역 적용됨</span>
                  )}
                </>
              )}
            </div>
          )}
          {mtErr && <div className="poe-tt-mt-err">{mtErr}</div>}
        </div>
      </div>
    );
  },
);
PoePassiveTooltip.displayName = "PoePassiveTooltip";

// PoB 태그({fractured}, {desecrated}, {desecrated:breach}, {desecrated:unrevealed})와 인게임 접미 표기를 분석해 툴팁 줄 클래스를 조합한다.
export function classifyItemMod(line: string): string {
  const lower = line.toLowerCase();
  const classes: string[] = [];
  if (lower.includes("(crafted)") || lower.includes("{crafted}")) classes.push("mod-crafted");
  if (lower.includes("(fractured)") || lower.includes("{fractured}")) classes.push("mod-fractured");
  if (lower.includes("(enchant)") || lower.includes("{enchant}")) classes.push("mod-enchant");
  if (lower.includes("(scourge)") || lower.includes("{scourge}")) classes.push("mod-corrupt");

  const isBreachDesecrated =
    lower.includes("{desecrated:breach}") || lower.includes("(desecrated:breach)");
  const isUnrevealedDesecrated =
    lower.includes("{desecrated:unrevealed}") ||
    /^(?:unrevealed\s+)?desecrated\s+(?:prefix|suffix)\b/i.test(cleanPoBModTags(line)) ||
    line.includes("드러나지 않은 훼손된") ||
    line.includes("未公開の冒涜");
  const isDesecrated =
    isBreachDesecrated ||
    isUnrevealedDesecrated ||
    lower.includes("{desecrated}") ||
    lower.includes("(desecrated)") ||
    /\((?:훼손|모독)[된됨]?\)/.test(line);

  if (isDesecrated) {
    classes.push(isBreachDesecrated ? "mod-desecrated mod-desecrated-breach" : "mod-desecrated");
    if (isUnrevealedDesecrated) classes.push("is-unrevealed");
  }
  return classes.join(" ");
}

interface TranslatedItemModLine {
  raw: string;
  cls: string;
  unsupported: boolean;
  tr: TranslatedText;
  // 원본 섹션 배열의 줄 인덱스(병합 시 [i, i+1] 등)를 보존해 modDiff 매핑 어긋남을 방지한다.
  sourceIndices: number[];
}

// PoB가 긴 아이템·룬 옵션을 2~3줄로 래핑해 저장한 경우, 단일 줄 공식 매칭 실패 시 인접 줄을 공백 결합해 공식 사전 일치 시에만 병합한다.
function translateItemModLines(
  rawLines: string[],
  game: GameId,
  translateStatLine: (game: GameId, line: string) => TranslatedText,
  options: {
    classify?: (raw: string) => string;
    unsupportedSet?: ReadonlySet<string>;
    sectionDiff?: (ModChange | undefined)[];
  } = {},
): TranslatedItemModLine[] {
  const classify = options.classify ?? (() => "");
  const { unsupportedSet, sectionDiff } = options;
  const result: TranslatedItemModLine[] = [];
  let idx = 0;

  while (idx < rawLines.length) {
    const raw = rawLines[idx];
    const cls = classify(raw);
    const tr = translateStatLine(game, raw);

    if (tr.origin !== "official") {
      let merged = false;
      for (const span of [2, 3]) {
        if (idx + span > rawLines.length) break;
        const slice = rawLines.slice(idx, idx + span);
        // 서로 다른 특수 모드 분류(예: 제작 + 분열)를 가로질러 병합하지 않는다.
        const specialClasses = new Set(slice.map(classify).filter(Boolean));
        if (specialClasses.size > 1) break;
        // 아이템 비교 diff 상태가 서로 다르거나 인라인 이전 원문(beforeText)이 있는 줄은 병합하지 않는다.
        if (sectionDiff) {
          const diffKinds = new Set(slice.map((_, offset) => sectionDiff[idx + offset]?.kind ?? ""));
          if (diffKinds.size > 1) break;
          if (slice.some((_, offset) => Boolean(sectionDiff[idx + offset]?.beforeText))) break;
        }
        const joined = slice
          .map((line) => cleanPoBModTags(line))
          .filter(Boolean)
          .join(" ")
          .replace(/\s+/g, " ")
          .trim();
        if (!joined) continue;
        const joinedTr = translateStatLine(game, joined);
        if (joinedTr.origin === "official") {
          const sourceIndices = Array.from({ length: span }, (_, offset) => idx + offset);
          const mergedCls = specialClasses.size === 1 ? Array.from(specialClasses)[0] : cls;
          const unsupported = Boolean(
            unsupportedSet &&
              (unsupportedSet.has(joined.toLowerCase()) ||
                slice.some((line) => unsupportedSet.has(cleanPoBModTags(line).toLowerCase()))),
          );
          result.push({
            raw: joined,
            cls: mergedCls,
            unsupported,
            tr: joinedTr,
            sourceIndices,
          });
          idx += span;
          merged = true;
          break;
        }
      }
      if (merged) continue;
    }

    result.push({
      raw,
      cls,
      unsupported: Boolean(unsupportedSet?.has(cleanPoBModTags(raw).toLowerCase())),
      tr,
      sourceIndices: [idx],
    });
    idx += 1;
  }

  return result;
}

const ITEM_TYPE_KO: Record<string, string> = {
  "Body Armour": "갑옷",
  Helmet: "투구",
  Gloves: "장갑",
  Boots: "장화",
  Shield: "방패",
  Quiver: "화살통",
  Focus: "집중구",
  Buckler: "버클러",
  Amulet: "목걸이",
  Ring: "반지",
  Belt: "허리띠",
  Flask: "플라스크",
  Charm: "참",
  "Prospero's Coin": "프로스페로의 동전",
  Jewel: "주얼",
  Wand: "마법봉",
  Staff: "지팡이",
  Quarterstaff: "육척봉",
  Bow: "활",
  Crossbow: "석궁",
  Claw: "클로",
  Dagger: "단검",
  Sceptre: "셉터",
  "One Handed Sword": "한손 검",
  "Two Handed Sword": "양손 검",
  "One Handed Axe": "한손 도끼",
  "Two Handed Axe": "양손 도끼",
  "One Handed Mace": "한손 철퇴",
  "Two Handed Mace": "양손 철퇴",
  Spear: "창",
  Flail: "도리깨",
};

const INFLUENCE_KO: Record<string, string> = {
  Shaper: "쉐이퍼 아이템",
  Elder: "엘더 아이템",
  Crusader: "십자군 아이템",
  Redeemer: "대속자 아이템",
  Hunter: "사냥꾼 아이템",
  Warlord: "전쟁군주 아이템",
  "Searing Exarch": "작열의 총주교 아이템",
  "Eater of Worlds": "세계 포식자 아이템",
};

function socketColorClass(color: string): string {
  const c = color.toUpperCase();
  if (c === "R") return "color-str";
  if (c === "G") return "color-dex";
  if (c === "B") return "color-int";
  if (c === "A") return "color-abyss";
  return "color-white";
}

// PoE 인게임 2열 지그재그 소켓·링크 오버레이 (아이템 아트워크 위 직접 표기)
const ArtSocketOverlay: React.FC<{ sockets: ItemSocketEntry[] }> = ({ sockets }) => {
  const list = sockets.slice(0, 6);
  if (list.length === 0) return null;

  // 1~3소켓 단일열 vs 4~6소켓 2열 지그재그 (인게임 PoE 순번: 0-1 / 3-2 / 4-5)
  const useTwoCol = list.length >= 4;
  if (!useTwoCol) {
    return (
      <div className="poe-tt-art-sockets is-single-col" aria-hidden="true">
        {list.map((sock, i) => {
          const linkedPrev = i > 0 && list[i - 1].group === sock.group;
          return (
            <React.Fragment key={i}>
              {i > 0 && (
                <span
                  className={linkedPrev ? "poe-art-link-v" : "poe-art-gap-v"}
                />
              )}
              <span className={`poe-art-sock ${socketColorClass(sock.color)}`} />
            </React.Fragment>
          );
        })}
      </div>
    );
  }

  // 2열 지그재그 셀 배치: 행 0=[0,1], 행 1=[3,2], 행 2=[4,5]
  const coords: Array<{ row: number; col: number }> = [
    { row: 0, col: 0 },
    { row: 0, col: 1 },
    { row: 1, col: 1 },
    { row: 1, col: 0 },
    { row: 2, col: 0 },
    { row: 2, col: 1 },
  ];
  const rows = Math.ceil(list.length / 2);
  const stepX = 24;
  const stepY = 24;
  const pad = 11;
  const svgW = pad * 2 + stepX;
  const svgH = pad * 2 + (rows - 1) * stepY;

  return (
    <div
      className="poe-tt-art-sockets is-two-col"
      style={{ width: svgW, height: svgH }}
      aria-hidden="true"
    >
      <svg className="poe-art-links-svg" width={svgW} height={svgH} viewBox={`0 0 ${svgW} ${svgH}`}>
        {list.map((sock, i) => {
          if (i === 0 || list[i - 1].group !== sock.group) return null;
          const a = coords[i - 1];
          const b = coords[i];
          return (
            <line
              key={`l-${i}`}
              x1={pad + a.col * stepX}
              y1={pad + a.row * stepY}
              x2={pad + b.col * stepX}
              y2={pad + b.row * stepY}
              stroke="#d4b375"
              strokeWidth="3.2"
              strokeLinecap="round"
            />
          );
        })}
      </svg>
      {list.map((sock, i) => {
        const c = coords[i];
        return (
          <span
            key={i}
            className={`poe-art-sock is-abs ${socketColorClass(sock.color)}`}
            style={{ left: pad + c.col * stepX, top: pad + c.row * stepY }}
          />
        );
      })}
    </div>
  );
};

// PoE2 인게임 장비 아트워크 위 원형 룬 / 소울코어 소켓 오버레이 (실제 RePoE 룬 아트워크 + 빈 소켓 홈 + 호버 상세 연동)
export interface Poe2RuneSocketSlot {
  name: string | null;
  iconUrl?: string | null;
}

export interface Poe2RuneHoverTarget {
  socketIndex: number;
  name: string | null;
  iconUrl?: string | null;
  anchorEl: HTMLElement;
}

const RUNE_TYPE_KO: Record<string, string> = {
  Rune: "룬",
  "Soul Core": "영혼 핵",
  Talisman: "탈리스만",
  Idol: "우상",
  Augment: "장착물",
};

function translateRuneType(rawType?: string | null, isKo?: boolean): string {
  if (!rawType) return isKo ? "룬 / 소울코어" : "Augment";
  if (!isKo) return rawType;
  return RUNE_TYPE_KO[rawType] ?? rawType;
}

/** 룬 장착 제한(문자열 "Limited to: 1" 또는 PoB2 원본 정수 1)을 언어에 맞게 안전하게 포맷한다. */
export function translateRuneLimit(
  rawLimit: string | number | null | undefined,
  isKo: boolean,
  isJa = false,
): string | null {
  if (rawLimit === null || rawLimit === undefined) return null;
  if (typeof rawLimit === "number") {
    if (!Number.isFinite(rawLimit) || rawLimit <= 0) return null;
    if (isKo) return `장착 제한: ${rawLimit}개`;
    if (isJa) return `装備上限: ${rawLimit}`;
    return `Limited to: ${rawLimit}`;
  }
  const text = String(rawLimit).trim();
  if (!text) return null;
  const limitedMatch = text.match(/^Limited to:\s*(\d+)(?:\s+(.+))?$/i);
  if (limitedMatch) {
    const count = limitedMatch[1];
    const qualifier = limitedMatch[2]?.trim();
    if (isKo) return qualifier ? `장착 제한: ${count}개 (${qualifier})` : `장착 제한: ${count}개`;
    if (isJa) return qualifier ? `装備上限: ${count} (${qualifier})` : `装備上限: ${count}`;
    return text;
  }
  if (/^\d+$/.test(text)) {
    if (isKo) return `장착 제한: ${text}개`;
    if (isJa) return `装備上限: ${text}`;
    return `Limited to: ${text}`;
  }
  return text;
}

function itemTooltipLabel(original: string, translation: TranslatedText, useKo: boolean) {
  if (!useKo) return original;
  if (translation.origin !== "mt") return translation.text;
  return <>{translation.text}<span className="poe-tt-mt-tag">임시</span></>;
}

export interface PoeRuneTooltipProps {
  floating?: boolean;
  game: GameId;
  name: string | null;
  iconUrl?: string | null;
  meta?: SlotRuneEntry | null;
  fallbackLines?: string[];
  slotLabel?: string;
  socketIndex?: number;
  playerLevel?: number;
  loading?: boolean;
  /** 패치 이력 비교 호버 시 툴팁 배너·수치 디프·줄별 빗금/상향/하향 */
  patchBanner?: TooltipPatchBanner;
  propertyDiffs?: TooltipPropertyDiff[];
  lineDiffs?: DiffTextLine[];
  style?: React.CSSProperties;
  onMouseEnter?: React.MouseEventHandler<HTMLDivElement>;
  onMouseLeave?: React.MouseEventHandler<HTMLDivElement>;
}

// PoE 2 마우스 호버 플로팅 룬 / 영혼 핵 상세 정보 툴팁
export const PoeRuneTooltip = React.forwardRef<HTMLDivElement, PoeRuneTooltipProps>(
  (
    {
      game,
      name,
      iconUrl,
      meta,
      fallbackLines = [],
      floating = true,
      slotLabel,
      socketIndex,
      playerLevel,
      loading = false,
      patchBanner,
      propertyDiffs,
      lineDiffs,
      style,
      onMouseEnter,
      onMouseLeave,
    },
    ref,
  ) => {
    const { isKo, lang } = useI18n();
    const { translateItemName, translateStatLine } = useGameI18n();
    const [imgFailed, setImgFailed] = useState(false);
    const isJaPoe2 = lang === "ja" && game === "poe2";
    const useLocalized = isKo || isJaPoe2;

    const resolvedIcon = (iconUrl || meta?.iconUrl || null) && !imgFailed ? (iconUrl || meta?.iconUrl || null) : null;
    useEffect(() => {
      setImgFailed(false);
    }, [iconUrl, meta?.iconUrl, name]);

    const isFilled = Boolean(name && name !== "None");
    if (!isFilled) {
      const subtitle = slotLabel && typeof socketIndex === "number" ? `${slotLabel} · #${socketIndex + 1}` : slotLabel;
      return (
        <div
          ref={ref}
          className={floating ? "poe-rune-tooltip" : "poe-rune-tooltip is-inline"}
          role={floating ? "tooltip" : "group"}
          style={style}
          onMouseEnter={onMouseEnter}
          onMouseLeave={onMouseLeave}
        >
          <NormalItemTooltipHeader
            game={game}
            title={isKo ? "빈 룬 소켓" : "Empty Rune Socket"}
            subtitle={subtitle}
          />
          <div className="poe-rune-tt-body">
            <div className="poe-rune-tt-info poe-rune-tt-note">
              <span className="poe-rune-tt-orb is-empty" aria-hidden="true">
                <span className="poe2-rune-socket-pit" />
              </span>
              {isKo
                ? "슬롯을 클릭해 룬 또는 영혼 핵을 장착할 수 있습니다."
                : "Click this slot to socket a Rune or Soul Core."}
            </div>
          </div>
        </div>
      );
    }

    const rawName = name!;
    const trName = translateItemName(game, rawName);
    const subEn = useLocalized && trName.text !== rawName ? rawName : null;
    const rawLines = meta && meta.lines.length > 0 ? meta.lines : fallbackLines;
    const translatedLines = translateItemModLines(rawLines, game, translateStatLine);
    const levelReq = meta?.levelReq ?? 0;
    const levelShort = playerLevel !== undefined && levelReq > 0 && playerLevel < levelReq;
    const separator = <ItemTooltipSeparator game={game} kind="currency" />;

    return (
      <div
        ref={ref}
        className={floating ? "poe-rune-tooltip" : "poe-rune-tooltip is-inline"}
        role={floating ? "tooltip" : "group"}
        style={style}
        onMouseEnter={onMouseEnter}
        onMouseLeave={onMouseLeave}
      >
        <CurrencyTooltipHeader game={game} title={itemTooltipLabel(rawName, trName, useLocalized)} />
        <div className="poe-rune-tt-body">
          <div className="poe-rune-tt-info">
            <span className="poe-rune-tt-orb" aria-hidden="true">
              {resolvedIcon ? (
                <img
                  src={resolvedIcon}
                  alt=""
                  decoding="async"
                  draggable={false}
                  onError={() => setImgFailed(true)}
                />
              ) : (
                <span className="poe2-rune-socket-glyph" />
              )}
            </span>
            {subEn && <span className="poe-rune-tt-sub">{subEn}</span>}
            <span className="poe-rune-tt-type">{translateRuneType(meta?.type, isKo)}</span>
          </div>
          {patchBanner && (
            <>
              <PatchBannerStrip banner={patchBanner} useKo={isKo} />
              {separator}
            </>
          )}
          {propertyDiffs && propertyDiffs.length > 0 && (
            <>
              <PatchPropertyDiffs diffs={propertyDiffs} useKo={isKo} />
              {separator}
            </>
          )}
          {(slotLabel || levelReq > 0) && (
            <div className="poe-rune-tt-meta">
              {slotLabel && (
                <span>
                  {isKo ? "적용 부위:" : "Slot:"} <strong>{slotLabel}</strong>
                  {typeof socketIndex === "number" ? ` #${socketIndex + 1}` : ""}
                </span>
              )}
              {levelReq > 0 && (
                <span>
                  {isKo ? "요구 레벨:" : "Requires Level"}{" "}
                  <strong className={levelShort ? "is-short" : undefined}>{levelReq}</strong>
                </span>
              )}
            </div>
          )}

          {lineDiffs && lineDiffs.length > 0 ? (
            <>
              {(slotLabel || levelReq > 0) && separator}
              <div className="poe-rune-tt-lines">
                {lineDiffs.map((ld, idx) => {
                  const sourceEn = cleanPoBModTags(ld.text);
                  const tr = useLocalized ? translateStatLine(game, sourceEn) : null;
                  const beforeEn = ld.beforeText ? cleanPoBModTags(ld.beforeText) : undefined;
                  const trBefore = beforeEn && useLocalized ? translateStatLine(game, beforeEn) : null;
                  return (
                    <DiffModLine
                      key={idx}
                      game={game}
                      useKo={isKo}
                      afterText={tr ? tr.text : sourceEn}
                      afterSourceEn={sourceEn}
                      beforeText={beforeEn ? (trBefore ? trBefore.text : beforeEn) : undefined}
                      beforeSourceEn={beforeEn}
                      diffKind={ld.diffKind}
                      baseClassName="poe-rune-tt-mod poe-tt-mod"
                      badge={ld.diffBadge ? <span className="poe-tt-diff-badge">{ld.diffBadge}</span> : null}
                    />
                  );
                })}
              </div>
            </>
          ) : translatedLines.length > 0 ? (
            <>
              {(slotLabel || levelReq > 0) && separator}
              <div className="poe-rune-tt-lines">
                {translatedLines.map((itemLine, idx) => (
                  <div key={idx} className="poe-rune-tt-mod">
                    <PoeKeywordText
                      game={game}
                      text={useLocalized ? itemLine.tr.text : cleanPoBModTags(itemLine.raw)}
                      useKo={isKo}
                      sourceEn={cleanPoBModTags(itemLine.raw)}
                    />
                  </div>
                ))}
              </div>
            </>
          ) : loading ? (
            <div className="poe-rune-tt-loading">
              <Loader2 size={12} className="spin" />
              <span>{isKo ? "룬 효과 불러오는 중..." : "Loading rune effect..."}</span>
            </div>
          ) : (
            <div className="poe-rune-tt-note">
              {isKo ? "슬롯을 선택하면 상세 룬 효과를 확인할 수 있습니다." : "Select slot to view full rune stats."}
            </div>
          )}

          {(translateRuneLimit(meta?.limit, isKo, isJaPoe2) || meta?.isSocketBound) && (
            <>
              {separator}
              {(() => {
                const limitLabel = translateRuneLimit(meta?.limit, isKo, isJaPoe2);
                return limitLabel ? <div className="poe-rune-tt-limit">{limitLabel}</div> : null;
              })()}
              {meta?.isSocketBound && (
                <div className="poe-rune-tt-note">
                  {isKo ? "장착 후 교체 불가 (소켓 고정)" : "Bound to socket once placed"}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    );
  },
);
PoeRuneTooltip.displayName = "PoeRuneTooltip";

export const Poe2RuneSocketOverlay: React.FC<{
  slots: Poe2RuneSocketSlot[];
  size?: "doll" | "tooltip";
  game?: GameId;
  onSocketHover?: (target: Poe2RuneHoverTarget) => void;
  onSocketLeave?: () => void;
}> = ({ slots, size = "tooltip", game = "poe2", onSocketHover, onSocketLeave }) => {
  const { isKo } = useI18n();
  const { translateItemName } = useGameI18n();
  const [failedIcons, setFailedIcons] = useState<Set<string>>(() => new Set());

  if (slots.length === 0) return null;
  const visible = slots.slice(0, 6);
  const layoutClass =
    visible.length <= 2 ? "is-single-col" : visible.length === 3 ? "is-tri-col" : "is-two-col";
  const interactive = Boolean(onSocketHover);

  return (
    <div
      className={`poe2-rune-overlay is-${size} ${layoutClass}`}
      aria-label={isKo ? `룬 소켓 ${visible.length}칸` : `${visible.length} Rune Socket(s)`}
    >
      {visible.map((slot, idx) => {
        const filled = Boolean(slot.name && slot.name !== "None");
        const iconUrl =
          filled && slot.iconUrl && !failedIcons.has(slot.iconUrl) ? slot.iconUrl : null;
        const displayTitle = filled
          ? isKo
            ? translateItemName(game, slot.name!).text
            : slot.name!
          : isKo
            ? "빈 룬 소켓"
            : "Empty Rune Socket";
        return (
          <span
            key={idx}
            className={`poe2-rune-socket ${filled ? "is-filled" : "is-empty"} ${interactive ? "is-hoverable" : ""}`}
            title={interactive ? undefined : displayTitle}
            onMouseEnter={
              onSocketHover
                ? (e) => {
                    onSocketHover({
                      socketIndex: idx,
                      name: filled ? slot.name! : null,
                      iconUrl: iconUrl ?? slot.iconUrl ?? null,
                      anchorEl: e.currentTarget,
                    });
                  }
                : undefined
            }
            onMouseLeave={onSocketLeave}
          >
            {iconUrl ? (
              <img
                src={iconUrl}
                alt={displayTitle}
                className="poe2-rune-socket-img"
                loading="lazy"
                decoding="async"
                draggable={false}
                onError={() =>
                  setFailedIcons((prev) => {
                    if (prev.has(iconUrl)) return prev;
                    const next = new Set(prev);
                    next.add(iconUrl);
                    return next;
                  })
                }
              />
            ) : filled ? (
              <span className="poe2-rune-socket-glyph" aria-hidden="true" />
            ) : (
              <span className="poe2-rune-socket-pit" aria-hidden="true" />
            )}
          </span>
        );
      })}
    </div>
  );
};

export interface PlayerRequirementContext {
  level?: number;
  str?: number;
  dex?: number;
  int?: number;
}

function modDiffBadge(badge: ModChange["badge"], useKo: boolean) {
  if (!badge) return null;
  let label: string;
  if (badge === "new") label = "NEW";
  else if (badge === "changed") label = useKo ? "변경" : "Changed";
  else {
    const total = badge.total ? (useKo ? "합계 " : "Total ") : "";
    label = `${total}(${badge.delta})`;
  }
  return <span className="poe-tt-diff-badge">{label}</span>;
}

export interface UniqueRollEditorProps {
  draftRolls: Record<string, number>;
  busy?: boolean;
  dirty: boolean;
  applyLabel?: string;
  onChangeRoll: (section: ItemRollSection, index: number, range: number) => void;
  onPresetAll: (range: number) => void;
  onReset: () => void;
  onApply?: () => void;
}

interface ItemTooltipProps {
  game: GameId;
  item?: ItemSummary;
  modDiff?: ItemModDiff;
  /** 패치 이력 비교 호버 시 상단 버전 배너 및 기본 수치 디프 */
  patchBanner?: TooltipPatchBanner;
  propertyDiffs?: TooltipPropertyDiff[];
  slotName?: string;
  name?: string;
  baseName?: string;
  rarity?: string;
  runes?: string[];
  implicits?: string[];
  explicits?: string[];
  enchantModifiers?: string[];
  runeLabel?: string;
  playerContext?: PlayerRequirementContext;
  slotInactive?: boolean;
  rollEditor?: UniqueRollEditorProps;
  footerSlot?: React.ReactNode;
  floating?: boolean;
  hideArt?: boolean;
  style?: React.CSSProperties;
  onMouseEnter?: React.MouseEventHandler<HTMLDivElement>;
  onMouseLeave?: React.MouseEventHandler<HTMLDivElement>;
  onRuneHover?: (target: Poe2RuneHoverTarget) => void;
  onRuneLeave?: () => void;
}

export const PoeItemTooltip = React.forwardRef<HTMLDivElement, ItemTooltipProps>(
  (
    {
      game,
      item,
      modDiff,
      patchBanner,
      propertyDiffs,
      slotName,
      name: propName,
      baseName: propBaseName,
      rarity: propRarity,
      runes: propRunes,
      implicits: propImplicits,
      explicits: propExplicits,
      enchantModifiers: propEnchantModifiers,
      runeLabel = "Socketed Runes",
      playerContext,
      slotInactive = false,
      rollEditor,
      footerSlot,
      floating = false,
      hideArt = false,
      style,
      onMouseEnter,
      onMouseLeave,
      onRuneHover,
      onRuneLeave,
    },
    ref,
  ) => {
    const { isKo, lang } = useI18n();
    const {
      translateItemName,
      translateNodeName,
      translateStatLine,
    } = useGameI18n();
    const [showOriginal, setShowOriginal] = useState(false);
    const [artFailed, setArtFailed] = useState(false);
    const [fallbackFailed, setFallbackFailed] = useState(false);
    const [editingInputs, setEditingInputs] = useState<Record<string, string>>({});

    const name = propName ?? item?.title ?? item?.name ?? item?.baseName ?? "";
    const baseName = propBaseName ?? item?.baseName;
    const rarity = propRarity ?? item?.rarity ?? "NORMAL";
    const rawRunes = propRunes ?? item?.runes ?? [];
    const rawRuneIcons = item?.runeIcons ?? [];
    const runeSockets = item?.runeSockets ?? 0;
    const totalRuneSlots = Math.max(runeSockets, rawRunes.length);
    const runeSocketSlots: Poe2RuneSocketSlot[] = useMemo(
      () =>
        Array.from({ length: totalRuneSlots }, (_, idx) => {
          const rName = rawRunes[idx];
          const isFilled = Boolean(rName && rName !== "None");
          return {
            name: isFilled ? rName : null,
            iconUrl: isFilled ? rawRuneIcons[idx] ?? null : null,
          };
        }),
      [totalRuneSlots, rawRunes, rawRuneIcons],
    );
    const filledRuneEntries = runeSocketSlots
      .map((s, socketIndex) => ({ ...s, socketIndex }))
      .filter((s): s is { name: string; iconUrl: string | null; socketIndex: number } => Boolean(s.name));
    const runes = filledRuneEntries.map((s) => s.name);
    const runeModifierLines = useMemo(
      () =>
        translateItemModLines(item?.runeModifiers ?? [], game, translateStatLine, {
          classify: () => "poe-tt-rune-effect-line",
          sectionDiff: modDiff?.runeModifiers,
        }),
      [item?.runeModifiers, game, translateStatLine, modDiff?.runeModifiers],
    );
    const emptyRuneSocketCount = Math.max(0, runeSocketSlots.length - filledRuneEntries.length);
    const lines = tooltipModLines({
      implicits: propImplicits ?? item?.implicits,
      explicits: propExplicits ?? item?.explicits,
      enchantModifiers: propEnchantModifiers ?? item?.enchantModifiers,
    });
    const canAttachRolls =
      !modDiff &&
      !patchBanner &&
      !propImplicits &&
      !propExplicits &&
      !propEnchantModifiers &&
      Boolean(item?.rollLines?.length);
    const { sectionRollMap, displayLines } = useMemo(() => {
      const emptyRolls: Record<"enchantModifiers" | "implicits" | "explicits", Array<ItemRollLine | undefined>> = {
        enchantModifiers: [],
        implicits: [],
        explicits: [],
      };
      if (!canAttachRolls || !item?.rollLines?.length) {
        return { sectionRollMap: emptyRolls, displayLines: lines };
      }
      const byKey = new Map<string, ItemRollLine>();
      for (const rl of item.rollLines) {
        byKey.set(rollLineKey(rl.section, rl.index), rl);
      }
      const rawEnchants = item.enchantModifiers ?? [];
      const rawImplicits = item.implicits ?? [];
      const rawExplicits = item.explicits ?? [];
      const isEnch = (line: string) => /\(enchant\)|\{enchant\}/i.test(line);

      const seen = new Set<string>();
      const enchantSources: Array<{ line: string; roll?: ItemRollLine }> = [];
      const pushEnchant = (line: string, section: ItemRollSection, index: number) => {
        const key = cleanPoBModTags(line).toLowerCase();
        if (!key || seen.has(key)) return;
        seen.add(key);
        enchantSources.push({ line, roll: byKey.get(rollLineKey(section, index)) });
      };
      rawEnchants.forEach((line, i) => pushEnchant(line, "enchant", i + 1));
      rawImplicits.forEach((line, i) => {
        if (isEnch(line)) pushEnchant(line, "implicit", i + 1);
      });

      const implicitSources = rawImplicits
        .map((line, i) => ({ line, roll: byKey.get(rollLineKey("implicit", i + 1)) }))
        .filter((entry) => !isEnch(entry.line));
      const explicitSources = rawExplicits.map((line, i) => ({
        line,
        roll: byKey.get(rollLineKey("explicit", i + 1)),
      }));

      const resolveDisplayText = (entry: { line: string; roll?: ItemRollLine }): string => {
        if (!entry.roll) return entry.line;
        const rk = rollLineKey(entry.roll.section, entry.roll.index);
        const draftFrac = rollEditor ? (rollEditor.draftRolls[rk] ?? entry.roll.range) : entry.roll.range;
        const preview = applyRollPreviewToLine(entry.roll, draftFrac);
        const suffixMatch = entry.line.match(/\s*(\((?:crafted|fractured|enchant|scourge|desecrated)\))$/i);
        const tagPrefixMatch = entry.line.match(/^((?:\{[^}]+\})+)/);
        const prefix = tagPrefixMatch ? tagPrefixMatch[1].replace(/\{range:[^}]+\}/g, "") : "";
        const suffix = suffixMatch && !preview.toLowerCase().endsWith(suffixMatch[1].toLowerCase()) ? ` ${suffixMatch[1]}` : "";
        return `${prefix}${preview}${suffix}`;
      };

      return {
        sectionRollMap: {
          enchantModifiers: enchantSources.map((s) => s.roll),
          implicits: implicitSources.map((s) => s.roll),
          explicits: explicitSources.map((s) => s.roll),
        },
        displayLines: {
          enchantModifiers: enchantSources.map(resolveDisplayText),
          implicits: implicitSources.map(resolveDisplayText),
          explicits: explicitSources.map(resolveDisplayText),
          runeModifiers: lines.runeModifiers,
        },
      };
    }, [canAttachRolls, item?.rollLines, item?.enchantModifiers, item?.implicits, item?.explicits, lines, rollEditor]);
    // 유니크 목록 행(items.uniques)은 unsupportedLines를 줄 수(숫자)로 보내므로 배열일 때만 읽는다.
    const unsupportedSet = useMemo(
      () =>
        new Set(
          (Array.isArray(item?.unsupportedLines) ? item.unsupportedLines : []).map((u) =>
            cleanPoBModTags(u).trim().toLowerCase(),
          ),
        ),
      [item?.unsupportedLines],
    );
    const grantedPassives = item?.grantedPassives ?? [];
    const props = item?.properties;
    const reqs = item?.requirements;
    const sockets: ItemSocketEntry[] = item?.sockets ?? [];
    const influences = item?.influences ?? [];

    const primaryArtUrl = item?.iconUrl || null;
    const fallbackArtUrl = slotName ? slotPlaceholderUrl(game, slotName) : null;
    const activeArtUrl = !hideArt
      ? !artFailed && primaryArtUrl
        ? primaryArtUrl
        : !fallbackFailed && fallbackArtUrl
          ? fallbackArtUrl
          : null
      : null;
    const isFallbackArt = Boolean(activeArtUrl && activeArtUrl !== primaryArtUrl);

    useEffect(() => {
      setShowOriginal(false);
      setArtFailed(false);
      setFallbackFailed(false);
      setEditingInputs({});
    }, [name, baseName, game, primaryArtUrl, fallbackArtUrl, item?.raw]);

    const headerKind = resolveTooltipHeaderKind({ rarity, category: item?.type });
    const theme = headerKind === "foil" ? "relic" : headerKind === "normal" ? "item-normal" : headerKind;
    const isJaPoe2 = lang === "ja" && game === "poe2";
    const useKo = isKo && !showOriginal;
    const useLocalized = (isKo || isJaPoe2) && !showOriginal;

    const flavour = useFlavourText(game, useKo, item?.flavourText, item?.flavourTextKo);
    const trName = translateItemName(game, name);
    const trBase = baseName ? translateItemName(game, baseName) : null;
    const subtitle = baseName && trBase && !name.includes(baseName)
      ? itemTooltipLabel(baseName, trBase, useLocalized)
      : undefined;
    const trRunes = runes.map((r) => translateItemName(game, r));

    const enchantLines = translateItemModLines(displayLines.enchantModifiers, game, translateStatLine, {
      classify: classifyItemMod,
      unsupportedSet,
      sectionDiff: modDiff?.enchantModifiers,
    });
    const implicitLines = translateItemModLines(displayLines.implicits, game, translateStatLine, {
      classify: classifyItemMod,
      unsupportedSet,
      sectionDiff: modDiff?.implicits,
    });
    const explicitLines = translateItemModLines(displayLines.explicits, game, translateStatLine, {
      classify: classifyItemMod,
      unsupportedSet,
      sectionDiff: modDiff?.explicits,
    });

    const renderMod = (section: keyof ItemModDiff) => (m: TranslatedItemModLine) => {
      const sectionDiffs = modDiff?.[section];
      const matchedDiffs = sectionDiffs
        ? m.sourceIndices
            .map((sourceIdx) => sectionDiffs[sourceIdx])
            .filter((entry): entry is ModChange => Boolean(entry))
        : [];
      const diff = matchedDiffs.find((entry) => entry.badge !== undefined) ?? matchedDiffs[0];
      const cls = section === "enchantModifiers" ? "mod-enchant" : m.cls;
      const sourceEn = cleanPoBModTags(m.raw);
      const beforeEn = diff?.beforeText ? cleanPoBModTags(diff.beforeText) : undefined;
      const trBefore = beforeEn && useLocalized ? translateStatLine(game, beforeEn) : null;
      const diffLine = (
        <DiffModLine
          key={m.sourceIndices[0]}
          game={game}
          useKo={useKo}
          afterText={useLocalized ? cleanPoBModTags(m.tr.text) : sourceEn}
          afterSourceEn={sourceEn}
          beforeText={beforeEn ? (trBefore ? trBefore.text : beforeEn) : undefined}
          beforeSourceEn={beforeEn}
          diffKind={diff?.kind}
          baseClassName={`poe-tt-mod ${cls} ${m.unsupported ? "mod-unsupported" : ""}`.trim()}
          badge={modDiffBadge(diff?.badge, useKo)}
          trailing={
            <>
              {m.unsupported && (
                <span className="poe-tt-unsup-tag">{useKo ? "PoB 미계산" : "Unmodelled"}</span>
              )}
              {section !== "runeModifiers" && useKo && m.tr.origin === "mt" && (
                <span className="poe-tt-mt-tag">임시</span>
              )}
            </>
          }
        />
      );

      if (rollEditor && canAttachRolls && section !== "runeModifiers") {
        const rollsForSection = sectionRollMap[section];
        const matchedRoll = m.sourceIndices
          .map((idx) => rollsForSection[idx])
          .find((rl): rl is ItemRollLine => Boolean(rl));
        if (matchedRoll) {
          const rk = rollLineKey(matchedRoll.section, matchedRoll.index);
          const draftRange = clampRollFraction(rollEditor.draftRolls[rk] ?? matchedRoll.range);
          const isModified = Math.abs(draftRange - clampRollFraction(matchedRoll.range)) > 1e-4;
          const spec = resolveRollControlSpec(matchedRoll, draftRange);
          const rangeLabel = formatRollRangeLabel(matchedRoll);
          const actualPct = spec.actualMarkPct;
          const sliderTone = isModified
            ? "active"
            : spec.isMax
              ? "max"
              : spec.pct >= 75
                ? "high"
                : "default";
          const displayLineText = useLocalized ? m.tr.text : sourceEn;

          return (
            <div
              key={`roll:${m.sourceIndices[0]}`}
              className={`poe-tt-mod-roll-item ${isModified ? "is-modified" : ""}`}
            >
              {diffLine}
              <RollSliderControl
                rangeLabel={rangeLabel}
                actualRollPct={actualPct}
                actualRollTitle={
                  useKo ? `현재 적용 롤: ${actualPct}%` : `Current item roll: ${actualPct}%`
                }
                sliderTone={sliderTone}
                sliderMin={spec.min}
                sliderMax={spec.max}
                sliderStep={spec.step}
                sliderValue={spec.value}
                sliderFillPct={spec.fillPct}
                sliderAriaLabel={
                  useKo ? `${displayLineText} 롤 슬라이더` : `${displayLineText} roll slider`
                }
                pctLabel={spec.isMax ? "MAX" : `${spec.pct}%`}
                isMaxPct={spec.isMax}
                inputActive={isModified}
                inputValue={editingInputs[rk] ?? spec.value}
                inputStep={spec.step}
                inputMin={spec.min}
                inputMax={spec.max}
                inputAriaLabel={
                  useKo ? `${displayLineText} 수치 입력` : `${displayLineText} value input`
                }
                inputTitle={
                  useKo
                    ? spec.mode === "percent"
                      ? "롤 비율(0~100%) 직접 입력"
                      : `수치 직접 입력 (${spec.min}–${spec.max})`
                    : spec.mode === "percent"
                      ? "Edit roll percentage (0–100%)"
                      : `Edit roll value (${spec.min}–${spec.max})`
                }
                unitSuffix={spec.unitSuffix}
                disabled={rollEditor.busy}
                onSliderChange={(nextVal) => {
                  const nextRange = sliderValueToRollRange(matchedRoll, nextVal);
                  if (nextRange === null) return;
                  setEditingInputs((prev) => {
                    if (!(rk in prev)) return prev;
                    const next = { ...prev };
                    delete next[rk];
                    return next;
                  });
                  rollEditor.onChangeRoll(matchedRoll.section, matchedRoll.index, nextRange);
                }}
                onInputChange={(nextVal) => {
                  setEditingInputs((prev) => ({ ...prev, [rk]: nextVal }));
                  const nextRange = inputValueToRollRange(matchedRoll, nextVal);
                  if (nextRange !== null) {
                    rollEditor.onChangeRoll(matchedRoll.section, matchedRoll.index, nextRange);
                  }
                }}
                onInputBlur={() => {
                  setEditingInputs((prev) => {
                    if (!(rk in prev)) return prev;
                    const next = { ...prev };
                    delete next[rk];
                    return next;
                  });
                }}
                onInputKeyDown={(e) => {
                  if (e.key === "Enter" && rollEditor.dirty && !rollEditor.busy && rollEditor.onApply) {
                    e.preventDefault();
                    setEditingInputs({});
                    rollEditor.onApply();
                  }
                }}
              />
            </div>
          );
        }
      }

      return diffLine;
    };

    const untranslated = [...flavour.untranslated];
    if (isKo) {
      if (headerKind !== "rare" && trName.origin === "en" && /[a-zA-Z]/.test(trName.original)) {
        untranslated.push(trName.original);
      }
      if (trBase && trBase.origin === "en" && /[a-zA-Z]/.test(trBase.original)) {
        untranslated.push(trBase.original);
      }
      for (const r of trRunes) {
        if (r.origin === "en" && /[a-zA-Z]/.test(r.original)) untranslated.push(r.original);
      }
      for (const m of [...enchantLines, ...implicitLines, ...explicitLines]) {
        if (m.tr.origin === "en" && /[a-zA-Z]/.test(m.tr.original)) {
          untranslated.push(m.tr.original);
        }
      }
    }
    const uniqueUntranslated = Array.from(new Set(untranslated));
    const hasMt =
      flavour.hasMt ||
      trName.origin === "mt" ||
      trBase?.origin === "mt" ||
      trRunes.some((r) => r.origin === "mt") ||
      enchantLines.some((m) => m.tr.origin === "mt") ||
      implicitLines.some((m) => m.tr.origin === "mt") ||
      explicitLines.some((m) => m.tr.origin === "mt");

    const { canTranslate, packLoading, packError, retryPack, mtBusy, mtErr, handleTempTranslate } = useAutoTempTranslate(
      isKo && !showOriginal,
      game,
      uniqueUntranslated,
      `${game}:item:${name}:${baseName ?? ""}`,
    );

    // PoE 인게임 속성 섹션 조립 (아이템 종류, 퀄리티, 방어력/무기피해/플라스크 수치)
    const propLines: React.ReactNode[] = [];
    if (item?.type) {
      propLines.push(
        <div key="type" className="poe-tt-prop-type">
          {useKo ? ITEM_TYPE_KO[item.type] ?? item.type : item.type}
        </div>,
      );
    }
    if (item?.quality && item.quality > 0) {
      propLines.push(
        <div key="quality" className="poe-tt-prop-row">
          <span className="k">{useKo ? "퀄리티:" : "Quality:"}</span>{" "}
          <span className="v aug">+{item.quality}%</span>
        </div>,
      );
    }
    if (props) {
      if (props.blockChance && props.blockChance > 0) {
        propLines.push(
          <div key="block" className="poe-tt-prop-row">
            <span className="k">{useKo ? "막기 확률:" : "Chance to Block:"}</span>{" "}
            <span className="v">{Math.round(props.blockChance)}%</span>
          </div>,
        );
      }
      if (props.armour && props.armour > 0) {
        propLines.push(
          <div key="armour" className="poe-tt-prop-row">
            <span className="k">{useKo ? "방어도:" : "Armour:"}</span>{" "}
            <span className="v aug">{Math.round(props.armour).toLocaleString()}</span>
          </div>,
        );
      }
      if (props.evasion && props.evasion > 0) {
        propLines.push(
          <div key="evasion" className="poe-tt-prop-row">
            <span className="k">{useKo ? "회피:" : "Evasion Rating:"}</span>{" "}
            <span className="v aug">{Math.round(props.evasion).toLocaleString()}</span>
          </div>,
        );
      }
      if (props.energyShield && props.energyShield > 0) {
        propLines.push(
          <div key="es" className="poe-tt-prop-row">
            <span className="k">{useKo ? "에너지 보호막:" : "Energy Shield:"}</span>{" "}
            <span className="v aug">{Math.round(props.energyShield).toLocaleString()}</span>
          </div>,
        );
      }
      if (props.ward && props.ward > 0) {
        propLines.push(
          <div key="ward" className="poe-tt-prop-row">
            <span className="k">{useKo ? "수호:" : "Ward:"}</span>{" "}
            <span className="v aug">{Math.round(props.ward).toLocaleString()}</span>
          </div>,
        );
      }
      if ((props.physicalMax ?? 0) > 0) {
        propLines.push(
          <div key="phys" className="poe-tt-prop-row">
            <span className="k">{useKo ? "물리 피해:" : "Physical Damage:"}</span>{" "}
            <span className="v aug">
              {Math.round(props.physicalMin ?? 0)}–{Math.round(props.physicalMax ?? 0)}
            </span>
          </div>,
        );
      }
      const eleRanges: React.ReactNode[] = [];
      if ((props.fireMax ?? 0) > 0) {
        eleRanges.push(
          <span key="fire" className="v-fire">
            {Math.round(props.fireMin ?? 0)}–{Math.round(props.fireMax ?? 0)}
          </span>,
        );
      }
      if ((props.coldMax ?? 0) > 0) {
        eleRanges.push(
          <span key="cold" className="v-cold">
            {Math.round(props.coldMin ?? 0)}–{Math.round(props.coldMax ?? 0)}
          </span>,
        );
      }
      if ((props.lightningMax ?? 0) > 0) {
        eleRanges.push(
          <span key="light" className="v-light">
            {Math.round(props.lightningMin ?? 0)}–{Math.round(props.lightningMax ?? 0)}
          </span>,
        );
      }
      if (eleRanges.length > 0) {
        propLines.push(
          <div key="ele" className="poe-tt-prop-row">
            <span className="k">{useKo ? "원소 피해:" : "Elemental Damage:"}</span>{" "}
            {eleRanges.map((el, i) => (
              <React.Fragment key={i}>
                {i > 0 && <span className="k">, </span>}
                {el}
              </React.Fragment>
            ))}
          </div>,
        );
      }
      if ((props.chaosMax ?? 0) > 0) {
        propLines.push(
          <div key="chaos" className="poe-tt-prop-row">
            <span className="k">{useKo ? "카오스 피해:" : "Chaos Damage:"}</span>{" "}
            <span className="v-chaos">
              {Math.round(props.chaosMin ?? 0)}–{Math.round(props.chaosMax ?? 0)}
            </span>
          </div>,
        );
      }
      if (props.critChance && props.critChance > 0) {
        propLines.push(
          <div key="crit" className="poe-tt-prop-row">
            <span className="k">{useKo ? "치명타 확률:" : "Critical Strike Chance:"}</span>{" "}
            <span className="v">{props.critChance.toFixed(2)}%</span>
          </div>,
        );
      }
      if (props.attackRate && props.attackRate > 0) {
        propLines.push(
          <div key="aps" className="poe-tt-prop-row">
            <span className="k">{useKo ? "초당 공격 횟수:" : "Attacks per Second:"}</span>{" "}
            <span className="v">{props.attackRate.toFixed(2)}</span>
          </div>,
        );
      }
      if (props.weaponRange && props.weaponRange > 0) {
        propLines.push(
          <div key="wrange" className="poe-tt-prop-row">
            <span className="k">{useKo ? "무기 사거리:" : "Weapon Range:"}</span>{" "}
            <span className="v">
              {Number(props.weaponRange.toFixed(1))} {useKo ? "미터" : "metres"}
            </span>
          </div>,
        );
      }
      if (props.reloadTime && props.reloadTime > 0) {
        propLines.push(
          <div key="reload" className="poe-tt-prop-row">
            <span className="k">{useKo ? "재장전 시간:" : "Reload Time:"}</span>{" "}
            <span className="v">{props.reloadTime.toFixed(2)}s</span>
          </div>,
        );
      }
      if ((props.lifeTotal ?? 0) > 0) {
        propLines.push(
          <div key="flife" className="poe-tt-prop-row">
            <span className="k">{useKo ? "생명력 회복:" : "Recovers Life:"}</span>{" "}
            <span className="v">{Math.round(props.lifeTotal ?? 0).toLocaleString()}</span>
            {props.duration ? (
              <span className="k">
                {" "}
                ({props.duration.toFixed(2)}
                {useKo ? "초" : "s"})
              </span>
            ) : null}
          </div>,
        );
      }
      if ((props.manaTotal ?? 0) > 0) {
        propLines.push(
          <div key="fmana" className="poe-tt-prop-row">
            <span className="k">{useKo ? "마나 회복:" : "Recovers Mana:"}</span>{" "}
            <span className="v">{Math.round(props.manaTotal ?? 0).toLocaleString()}</span>
            {props.duration && !(props.lifeTotal ?? 0) ? (
              <span className="k">
                {" "}
                ({props.duration.toFixed(2)}
                {useKo ? "초" : "s"})
              </span>
            ) : null}
          </div>,
        );
      }
      if (props.duration && !(props.lifeTotal ?? 0) && !(props.manaTotal ?? 0)) {
        propLines.push(
          <div key="fdur" className="poe-tt-prop-row">
            <span className="k">{useKo ? "지속시간:" : "Lasts:"}</span>{" "}
            <span className="v">
              {props.duration.toFixed(2)} {useKo ? "초" : "Seconds"}
            </span>
          </div>,
        );
      }
      if (props.chargesUsed && props.chargesMax) {
        propLines.push(
          <div key="fchg" className="poe-tt-prop-row">
            <span className="k">{useKo ? "충전 소모:" : "Charges:"}</span>{" "}
            <span className="v">
              {props.chargesUsed} / {props.chargesMax}
            </span>
          </div>,
        );
      }
    }

    // 요구 사항(레벨·힘·민첩·지능) — 캐릭터 미충족 시 PoE 원본 빨강 강조
    const reqParts: React.ReactNode[] = [];
    if (reqs?.level && reqs.level > 0) {
      const short = playerContext?.level !== undefined && playerContext.level < reqs.level;
      reqParts.push(
        <span key="lvl">
          {useKo ? "레벨" : "Level"}{" "}
          <span className={short ? "v-req-short" : "v"}>{reqs.level}</span>
        </span>,
      );
    }
    if (reqs?.str && reqs.str > 0) {
      const short = playerContext?.str !== undefined && playerContext.str < reqs.str;
      reqParts.push(
        <span key="str">
          <span className={short ? "v-req-short" : "v"}>{reqs.str}</span>{" "}
          {useKo ? "힘" : "Str"}
        </span>,
      );
    }
    if (reqs?.dex && reqs.dex > 0) {
      const short = playerContext?.dex !== undefined && playerContext.dex < reqs.dex;
      reqParts.push(
        <span key="dex">
          <span className={short ? "v-req-short" : "v"}>{reqs.dex}</span>{" "}
          {useKo ? "민첩" : "Dex"}
        </span>,
      );
    }
    if (reqs?.int && reqs.int > 0) {
      const short = playerContext?.int !== undefined && playerContext.int < reqs.int;
      reqParts.push(
        <span key="int">
          <span className={short ? "v-req-short" : "v"}>{reqs.int}</span>{" "}
          {useKo ? "지능" : "Int"}
        </span>,
      );
    }

    const hasPropsBlock = propLines.length > 0;
    const hasMetaBlock = reqParts.length > 0 || Boolean(item?.itemLevel && item.itemLevel > 0);
    // 아트워크 패널이 있을 때는 PoE1 소켓을 아트워크 위에 직접 표기하므로 본문에는 룬 목록만 표시
    const showBodySockets = !activeArtUrl && sockets.length > 0;
    const hasRuneSection = runes.length > 0 || emptyRuneSocketCount > 0;
    const hasSocketsOrRunes = showBodySockets || hasRuneSection;
    const hasStatusFlags = Boolean(
      item?.corrupted || item?.mirrored || item?.synthesised || influences.length > 0,
    );

    const sections: React.ReactNode[] = [];
    if (patchBanner) {
      sections.push(<PatchBannerStrip key="patch-banner" banner={patchBanner} useKo={useKo} />);
    }
    if (propertyDiffs && propertyDiffs.length > 0) {
      sections.push(<PatchPropertyDiffs key="prop-diffs" diffs={propertyDiffs} useKo={useKo} />);
    }
    if (hasPropsBlock) {
      sections.push(
        <div key="props" className="poe-tt-props">
          {propLines}
        </div>,
      );
    }
    if (hasMetaBlock) {
      sections.push(
        <div key="reqs" className="poe-tt-props">
          {item?.itemLevel && item.itemLevel > 0 && (
            <div className="poe-tt-prop-row">
              <span className="k">{useKo ? "아이템 레벨:" : "Item Level:"}</span>{" "}
              <span className="v">{item.itemLevel}</span>
            </div>
          )}
          {reqParts.length > 0 && (
            <div className="poe-tt-prop-row">
              <span className="k">{useKo ? "요구 사항:" : "Requires"}</span>{" "}
              {reqParts.map((part, idx) => (
                <React.Fragment key={idx}>
                  {idx > 0 && <span className="k">, </span>}
                  {part}
                </React.Fragment>
              ))}
            </div>
          )}
        </div>,
      );
    }
    if (hasSocketsOrRunes) {
      sections.push(
        <div key="sockets" className="poe-tt-mods">
          {showBodySockets && (
            <div className="poe-tt-socket-strip" title={useKo ? "장착 소켓 및 링크" : "Sockets & Links"}>
              {sockets.map((sock, i) => {
                const linkedToPrev = i > 0 && sockets[i - 1].group === sock.group;
                return (
                  <React.Fragment key={i}>
                    {i > 0 && (
                      <span className={linkedToPrev ? "socket-link-bar" : "poe-tt-socket-gap"} />
                    )}
                    <span className={`socket-orb ${socketColorClass(sock.color)}`} />
                  </React.Fragment>
                );
              })}
            </div>
          )}
          {hasRuneSection && (
            <>
              <div className="poe-tt-section-label">
                {runeLabel} ({runes.length}/{runeSocketSlots.length})
              </div>
              {trRunes.map((r, idx) => {
                const entry = filledRuneEntries[idx];
                const runeIcon = entry?.iconUrl;
                return (
                  <div
                    key={idx}
                    className={`poe-tt-mod mod-rune poe-tt-rune-row ${onRuneHover ? "is-hoverable" : ""}`}
                    onMouseEnter={
                      onRuneHover && entry
                        ? (e) =>
                            onRuneHover({
                              socketIndex: entry.socketIndex,
                              name: entry.name,
                              iconUrl: entry.iconUrl,
                              anchorEl: e.currentTarget,
                            })
                        : undefined
                    }
                    onMouseLeave={onRuneLeave}
                  >
                    {runeIcon && (
                      <img
                        src={runeIcon}
                        alt=""
                        className="poe-tt-rune-mini-icon"
                        loading="lazy"
                        decoding="async"
                      />
                    )}
                    <span>
                      <PoeKeywordText
                        game={game}
                        text={useLocalized ? r.text : r.original}
                        useKo={useKo}
                        sourceEn={r.original}
                      />
                      {useKo && r.origin === "mt" && <span className="poe-tt-mt-tag">임시</span>}
                    </span>
                  </div>
                );
              })}
              {runeModifierLines.length > 0 && (
                <div className="poe-tt-rune-effects">
                  {runeModifierLines.map(renderMod("runeModifiers"))}
                </div>
              )}
              {emptyRuneSocketCount > 0 && (
                <div className="poe-tt-rune-empty-note">
                  {useKo
                    ? `빈 룬 소켓 ${emptyRuneSocketCount}칸`
                    : `${emptyRuneSocketCount} empty rune socket${emptyRuneSocketCount > 1 ? "s" : ""}`}
                </div>
              )}
            </>
          )}
        </div>,
      );
    }
    if (enchantLines.length > 0) {
      sections.push(
        <div key="enchants" className="poe-tt-mods">
          {enchantLines.map(renderMod("enchantModifiers"))}
        </div>,
      );
    }
    if (grantedPassives.length > 0 && !slotInactive) {
      sections.push(
        <div key="granted-passives" className="poe-tt-granted-box">
          <div className="poe-tt-granted-head">
            {useKo ? "직접 부여 패시브 효과 (실측 반영)" : "Granted Passive Effects (Active)"}
          </div>
          {grantedPassives.map((gp) => {
            const koNode = translateNodeName(game, gp.name);
            return (
              <div key={gp.id} className="poe-tt-granted-item">
                <div className="poe-tt-granted-name">
                  {useLocalized ? koNode.text : gp.name}
                  {useLocalized && koNode.text !== gp.name && (
                    <span className="poe-tt-granted-en"> ({gp.name})</span>
                  )}
                </div>
                {gp.stats.map((st, sIdx) => {
                  const trSt = translateStatLine(game, st);
                  const cleanEn = cleanPoBModTags(st);
                  return (
                    <div key={sIdx} className="poe-tt-granted-stat">
                      •{" "}
                      <StatLineContent
                        game={game}
                        text={useLocalized ? trSt.text : cleanEn}
                        sourceEn={cleanEn}
                        useKo={useKo}
                        useLocalized={useLocalized}
                        origin={useLocalized ? trSt.origin : "en"}
                        compact
                      />
                    </div>
                  );
                })}
              </div>
            );
          })}
        </div>,
      );
    }
    if (implicitLines.length > 0) {
      sections.push(
        <div key="implicits" className="poe-tt-mods">
          {implicitLines.map(renderMod("implicits"))}
        </div>,
      );
    }
    if (explicitLines.length > 0) {
      sections.push(
        <div key="explicits" className="poe-tt-mods">
          {explicitLines.map(renderMod("explicits"))}
        </div>,
      );
    } else if (!hasPropsBlock && !hasSocketsOrRunes && enchantLines.length === 0 && implicitLines.length === 0) {
      sections.push(
        <div key="empty-base" className="poe-tt-reminder">
          {useKo ? "일반 베이스 아이템" : "Normal Base Item"}
        </div>,
      );
    }
    if (slotInactive) {
      sections.push(
        <div key="inactive-warn" className="poe-tt-inactive-warn">
          {useKo
            ? "패시브 트리에 주얼 소켓이 미할당 상태여서 능력치가 적용되지 않습니다."
            : "Jewel socket is not allocated on the passive tree — modifiers are inactive."}
        </div>,
      );
    }
    if (hasStatusFlags) {
      sections.push(
        <div key="flags" className="poe-tt-flags">
          {item?.corrupted && (
            <div className="poe-tt-flag-corrupted">{useKo ? "타락" : "Corrupted"}</div>
          )}
          {item?.mirrored && (
            <div className="poe-tt-flag-mirrored">{useKo ? "복제됨" : "Mirrored"}</div>
          )}
          {item?.synthesised && (
            <div className="poe-tt-flag-synth">{useKo ? "결합됨" : "Synthesised"}</div>
          )}
          {influences.length > 0 && (
            <div className="poe-tt-flag-influence">
              {influences.map((inf) => (useKo ? INFLUENCE_KO[inf] ?? inf : `${inf} Item`)).join(" · ")}
            </div>
          )}
        </div>,
      );
    }

    const equipmentBase = baseName || (headerKind === "normal" || headerKind === "magic" ? name : null);
    const isRunic =
      game === "poe2" &&
      headerKind !== "currency" &&
      headerKind !== "quest" &&
      headerKind !== "gem" &&
      isRunicEquipmentBase(equipmentBase);
    // PoE 2 인게임처럼 훼손(공개·미공개) 옵션을 보유한 장비는 헤더 좌우에 심연 마크를 표시한다.
    const isDesecratedItem =
      game === "poe2" &&
      (influences.some((inf) => inf.toLowerCase() === "desecrated") ||
        [...enchantLines, ...implicitLines, ...explicitLines].some((line) =>
          line.cls.includes("mod-desecrated"),
        ));
    const separator = <ItemTooltipSeparator game={game} kind={headerKind} />;

    return (
      <div
        ref={ref}
        className={`poe-tooltip poe-tt-item poe-tt-${theme} ${isRunic ? "is-runic" : ""} ${activeArtUrl ? "has-item-art" : ""} ${item?.corrupted ? "is-corrupted" : ""} ${floating ? "is-floating" : ""}`}
        style={style}
        role={floating ? "tooltip" : "group"}
        aria-label={useLocalized ? trName.text : name}
        onMouseEnter={onMouseEnter}
        onMouseLeave={onMouseLeave}
      >
        {/* 좌측 통합 아이템 아트워크 쇼케이스 (PoE 트레이드/인게임 소켓·룬 오버레이 결합) */}
        {activeArtUrl && (
          <div className={`poe-tt-art-pane poe-tt-art-${theme}`}>
            <div className="poe-tt-art-frame">
              <img
                src={activeArtUrl}
                alt={useLocalized ? trName.text : name}
                className={`poe-tt-art-img ${isFallbackArt ? "is-fallback" : ""}`}
                decoding="async"
                draggable={false}
                onError={() => {
                  if (!isFallbackArt) setArtFailed(true);
                  else setFallbackFailed(true);
                }}
              />
              {sockets.length > 0 && <ArtSocketOverlay sockets={sockets} />}
              {runeSocketSlots.length > 0 && (
                <Poe2RuneSocketOverlay
                  slots={runeSocketSlots}
                  size="tooltip"
                  game={game}
                  onSocketHover={onRuneHover}
                  onSocketLeave={onRuneLeave}
                />
              )}
            </div>
          </div>
        )}

        {/* 우측 정통 PoE 아이템 헤더·능력치·모드 본문 */}
        <div className="poe-tt-main-col">
          <ItemTooltipHeader
            game={game}
            kind={headerKind}
            runic={isRunic}
            desecrated={isDesecratedItem}
            title={itemTooltipLabel(name, trName, useLocalized)}
            subtitle={subtitle}
          />

          <div className="poe-tt-body">
            {sections.map((sec, idx) => (
              <React.Fragment key={idx}>
                {idx > 0 && separator}
                {sec}
              </React.Fragment>
            ))}

            {flavour.lines.length > 0 && (
              <>
                {separator}
                <FlavourText lines={flavour.lines} />
              </>
            )}

            {rollEditor && canAttachRolls && (item?.rollLines?.length ?? 0) > 0 && (
              <>
                {separator}
                <div className="poe-tt-roll-bar" role="group" aria-label={useKo ? "고유 가변 롤 조절" : "Unique Variable Rolls"}>
                  <div className="poe-tt-roll-presets">
                    <span className="poe-tt-roll-label">
                      <SlidersHorizontal size={11} />
                      <span>{useKo ? "가변 롤" : "Rolls"}</span>
                    </span>
                    <button
                      type="button"
                      className="poe-tt-roll-preset-btn"
                      disabled={rollEditor.busy}
                      onClick={() => {
                        setEditingInputs({});
                        rollEditor.onPresetAll(0);
                      }}
                    >
                      {useKo ? "최소" : "Min"}
                    </button>
                    <button
                      type="button"
                      className="poe-tt-roll-preset-btn"
                      disabled={rollEditor.busy}
                      onClick={() => {
                        setEditingInputs({});
                        rollEditor.onPresetAll(0.5);
                      }}
                    >
                      {useKo ? "중간" : "Mid"}
                    </button>
                    <button
                      type="button"
                      className="poe-tt-roll-preset-btn"
                      disabled={rollEditor.busy}
                      onClick={() => {
                        setEditingInputs({});
                        rollEditor.onPresetAll(1);
                      }}
                    >
                      {useKo ? "최대" : "Max"}
                    </button>
                  </div>
                  <div className="poe-tt-roll-actions">
                    {rollEditor.dirty && (
                      <button
                        type="button"
                        className="poe-tt-btn"
                        disabled={rollEditor.busy}
                        onClick={() => {
                          setEditingInputs({});
                          rollEditor.onReset();
                        }}
                      >
                        <RotateCcw size={10} />
                        <span>{useKo ? "되돌리기" : "Reset"}</span>
                      </button>
                    )}
                    {rollEditor.onApply && (
                      <button
                        type="button"
                        className="btn btn-gold btn-sm poe-tt-roll-apply-btn"
                        disabled={rollEditor.busy || !rollEditor.dirty}
                        onClick={() => {
                          setEditingInputs({});
                          rollEditor.onApply?.();
                        }}
                      >
                        {rollEditor.busy ? <Loader2 size={11} className="spin" /> : <Check size={11} />}
                        <span>{rollEditor.applyLabel ?? (useKo ? "롤 적용" : "Apply Rolls")}</span>
                      </button>
                    )}
                  </div>
                </div>
              </>
            )}

            {footerSlot && (
              <>
                {separator}
                <div className="poe-tt-footer-slot">{footerSlot}</div>
              </>
            )}

            {(isKo || isJaPoe2) && (
              <>
                {separator}
                <div className="poe-tt-actions">
                  <button
                    type="button"
                    className={`poe-tt-btn ${showOriginal ? "is-active" : ""}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      setShowOriginal((v) => !v);
                    }}
                  >
                    {showOriginal
                      ? isJaPoe2
                        ? "翻訳を表示"
                        : "번역 보기"
                      : isJaPoe2
                        ? "原文を表示"
                        : "원문 보기"}
                  </button>
                  {isKo && (
                    <>
                      <TooltipPackStatus loading={packLoading} error={packError} retry={retryPack} />
                      {canTranslate && mtBusy && (
                        <span className="poe-tt-origin-note is-mt-busy">
                          <Loader2 size={10} className="spin" /> 임시 번역 중...
                        </span>
                      )}
                      {canTranslate && !mtBusy && uniqueUntranslated.length > 0 && (
                        <button
                          type="button"
                          className="poe-tt-btn poe-tt-btn-mt"
                          onClick={(e) => void handleTempTranslate(e)}
                        >
                          <Languages size={10} /> 임시 번역
                        </button>
                      )}
                      {canTranslate && !mtBusy && hasMt && (
                        <span className="poe-tt-origin-note is-mt-applied">임시 번역 적용됨</span>
                      )}
                    </>
                  )}
                </div>
                {isKo && mtErr && <div className="poe-tt-mt-err">{mtErr}</div>}
              </>
            )}
          </div>
        </div>
      </div>
    );
  },
);
PoeItemTooltip.displayName = "PoeItemTooltip";

// =====================================================================
// PoE 정통 스킬 젬 & 보조 젬 통합 아트워크 + 툴팁 (PoE1 / PoE2 공용)
// =====================================================================

const GEM_TAG_KO: Record<string, string> = {
  Spell: "주문",
  Attack: "공격",
  Projectile: "투사체",
  Fire: "화염",
  Cold: "냉기",
  Lightning: "번개",
  Chaos: "카오스",
  Physical: "물리",
  Elemental: "원소",
  AoE: "효과 범위",
  "Area of Effect": "효과 범위",
  Melee: "근접",
  Strike: "타격",
  Slam: "강타",
  Bow: "활",
  Crossbow: "석궁",
  Spear: "창",
  Quarterstaff: "육척봉",
  Minion: "소환수",
  Totem: "토템",
  Trap: "덫",
  Mine: "지뢰",
  Brand: "낙인",
  Curse: "저주",
  Hex: "주술",
  Mark: "징표",
  Aura: "오라",
  Herald: "전령",
  Warcry: "함성",
  Guard: "방어",
  Travel: "이동",
  Movement: "이동",
  Blink: "점멸",
  Channelling: "집중 유지",
  Duration: "지속시간",
  Trigger: "발동",
  Meta: "메타",
  Persistent: "지속",
  Buff: "버프",
  Support: "보조",
  Vaal: "바알",
  Golem: "골렘",
  Nova: "폭발",
  Orb: "보주",
  Chaining: "연쇄",
  Hazard: "위험 지대",
  Payoff: "대가",
  Shapeshift: "변신",
  Bear: "곰",
  Wolf: "늑대",
  Primal: "원시",
  Companion: "동료",
  Lineage: "혈통",
  Exceptional: "특출",
  Critical: "치명타",
  Link: "연결",
  Banner: "깃발",
  Stance: "태세",
  Retaliation: "보복",
  Awakened: "각성",
  Arcane: "비전",
  Blessing: "축복",
  Ammunition: "탄약",
  Grenade: "수류탄",
  Fissure: "균열",
  Command: "지휘",
  Plant: "식물",
  ColdDamage: "냉기",
  Pact: "맹약",
  Prismatic: "분광",
};

const GEM_WEAPON_REQUIREMENT_KO: Record<string, string> = {
  ...ITEM_TYPE_KO,
  "Any Martial Weapon": "모든 전투 무기",
  "Any Melee Martial Weapon": "모든 근접 전투 무기",
  "Any Melee Martial Weapon or Unarmed": "모든 근접 전투 무기 또는 비무장",
  "Any Shield": "모든 방패",
  "Any non-Talisman Martial Weapon": "부적을 제외한 모든 전투 무기",
  "Any non-Talisman Melee Martial Weapon": "부적을 제외한 모든 근접 전투 무기",
  "Armoured Shield": "방어도 방패",
  "One Hand Mace": ITEM_TYPE_KO["One Handed Mace"],
  "Two Hand Mace": ITEM_TYPE_KO["Two Handed Mace"],
  Talisman: "부적",
  Unarmed: "비무장",
};

const GEM_SET_HEADING_KO: Record<string, string> = { "Poison Cloud": "중독 구름" };
const INTERNAL_SUPPORT_SET = /^(?:Support[A-Z][A-Za-z0-9]+Player|[A-Z][A-Za-z0-9]+Support)$/;

const GEM_SOURCE_KO: Record<string, string> = {
  Item: "아이템",
  "Global Modifiers": "전역 속성",
  Supports: "보조 젬",
  Corruption: "타락",
  "Socket Colour": "소켓 색상",
};

function translateGemTokens(
  source: string,
  lookup: (token: string) => TranslatedText,
  fallback?: Record<string, string>,
): string {
  return source
    .split(",")
    .map((part) => {
      const trimmed = part.trim();
      const translated = lookup(trimmed);
      return translated.origin === "official" ? translated.text : fallback?.[trimmed] ?? trimmed;
    })
    .join(", ");
}

function translateGemTypeKo(gemType: string | undefined, isSupport: boolean, isLineage: boolean): string {
  if (isLineage) return "혈통 보조 젬";
  if (isSupport) return "보조 젬";
  if (!gemType) return "스킬 젬";
  const lower = gemType.toLowerCase();
  if (lower.includes("spirit")) return "정신력 젬";
  if (lower.includes("meta")) return "메타 젬";
  if (lower.includes("support")) return "보조 젬";
  if (lower.includes("skill")) return "스킬 젬";
  return GEM_TAG_KO[gemType] ?? gemType;
}

// 아트워크 미보유 부여 스킬용 보석 컷팅 SVG 폴백
const GemCrystalFallback: React.FC<{ color: GemSocketColor; support?: boolean }> = ({
  color,
  support,
}) => {
  const palette: Record<GemSocketColor, [string, string, string]> = {
    str: ["#ff9696", "#c82d2d", "#5a0e0e"],
    dex: ["#9df5ab", "#26943f", "#0d3d19"],
    int: ["#9ecbff", "#2c66c8", "#0e2452"],
    white: ["#ffffff", "#c2bcb0", "#4b4740"],
  };
  const [hi, mid, lo] = palette[color] ?? palette.white;
  return (
    <svg className="poe-tt-gem-fallback-svg" viewBox="0 0 64 64" aria-hidden="true">
      <defs>
        <radialGradient id={`gem-g-${color}-${support ? "s" : "a"}`} cx="36%" cy="30%" r="68%">
          <stop offset="0%" stopColor={hi} />
          <stop offset="55%" stopColor={mid} />
          <stop offset="100%" stopColor={lo} />
        </radialGradient>
      </defs>
      {support ? (
        <circle
          cx="32"
          cy="32"
          r="22"
          fill={`url(#gem-g-${color}-s)`}
          stroke={hi}
          strokeOpacity="0.65"
          strokeWidth="2"
        />
      ) : (
        <polygon
          points="32,6 54,22 46,54 18,54 10,22"
          fill={`url(#gem-g-${color}-a)`}
          stroke={hi}
          strokeOpacity="0.65"
          strokeWidth="2"
        />
      )}
      <polygon
        points="32,14 43,25 38,44 26,44 21,25"
        fill="#ffffff"
        fillOpacity="0.16"
      />
    </svg>
  );
};

// PoB에 설명 문구가 없는 스탯(엔진의 `undescribed`): 원시 스탯 ID를 흐리게, 그렇다는 라벨과 함께 보인다.
// 원시 ID는 번역 사전에도 임시 번역에도 넘기지 않는다.
const UndescribedStat: React.FC<{ statId: string; useKo: boolean }> = ({ statId, useKo }) => (
  <>
    <code className="poe-tt-undescribed-id">{statId}</code>
    <span className="poe-tt-undescribed-tag">{useKo ? "PoB 설명 없음" : "No PoB description"}</span>
  </>
);

interface GemTooltipProps {
  game: GameId;
  tooltip: GemTooltipData;
  iconUrl?: string | null;
  playerContext?: PlayerRequirementContext;
  floating?: boolean;
  compact?: boolean;
  loading?: boolean;
  /** 패치 이력 비교 호버 시 버전 배너·속성 디프·추가 빗금/변경 스탯 줄 */
  patchBanner?: TooltipPatchBanner;
  propertyDiffs?: TooltipPropertyDiff[];
  patchStatLines?: GemTooltipStatLine[];
  style?: React.CSSProperties;
  onMouseEnter?: React.MouseEventHandler<HTMLDivElement>;
  onMouseLeave?: React.MouseEventHandler<HTMLDivElement>;
}

export const PoeGemTooltip = React.forwardRef<HTMLDivElement, GemTooltipProps>(
  (
    {
      game,
      tooltip,
      iconUrl,
      playerContext,
      floating = false,
      compact = false,
      loading = false,
      patchBanner,
      propertyDiffs,
      patchStatLines,
      style,
      onMouseEnter,
      onMouseLeave,
    },
    ref,
  ) => {
    const { isKo, lang } = useI18n();
    const { translateGem, translateStatLine } = useGameI18n();
    const [showOriginal, setShowOriginal] = useState(false);
    const [imgFailed, setImgFailed] = useState(false);

    useEffect(() => {
      setShowOriginal(false);
      setImgFailed(false);
    }, [tooltip.name, tooltip.level, tooltip.quality, iconUrl, game]);

    const isJaPoe2 = lang === "ja" && game === "poe2";
    const useKo = isKo && !showOriginal;
    const useLocalized = (isKo || isJaPoe2) && !showOriginal;
    const color: GemSocketColor = tooltip.color ?? "white";
    const isLineage = Boolean(tooltip.isLineage);
    const isSupport = Boolean(tooltip.support);
    const theme = resolveTooltipHeaderKind({ isGem: true, isLineage });
    const separator = <ItemTooltipSeparator game={game} kind={theme} />;

    const localizedTooltipName = (data: GemTooltipData): string | null => {
      const raw = isKo ? data.nameKo : isJaPoe2 ? data.nameJa : null;
      return typeof raw === "string" && raw.trim() ? raw.trim() : null;
    };
    const localizedTooltipDesc = (data: GemTooltipData): string | null => {
      const raw = isKo ? data.descriptionKo : isJaPoe2 ? data.descriptionJa : null;
      return typeof raw === "string" && raw.trim() ? raw.trim() : null;
    };
    const translateGemHeading = (label: string, fallbackData?: GemTooltipData): TranslatedText => {
      const gem = translateGem(game, label);
      if (gem.origin === "official") return gem;
      const stat = translateStatLine(game, label);
      if (stat.origin === "official") return stat;
      const embedded = fallbackData && label === fallbackData.name ? localizedTooltipName(fallbackData) : null;
      if (embedded) {
        return { text: embedded, original: label, origin: "official" };
      }
      // This PoB-only projectile title uses two terms present in the game dictionary.
      if (game === "poe2" && label === "Ballista Bolt") {
        const ballista = translateStatLine(game, "Ballista");
        const bolt = translateStatLine(game, "Bolt");
        if (ballista.origin === "official" && bolt.origin === "official") {
          return { text: `${ballista.text} ${bolt.text}`, original: label, origin: "official" };
        }
      }
      return gem.origin === "mt" ? gem : stat;
    };
    const translateGemDescription = (data: GemTooltipData): TranslatedText => {
      const raw = data.description ?? "";
      const tr = translateGemStat(raw);
      if (tr.origin === "official") return tr;
      const embedded = localizedTooltipDesc(data);
      if (embedded) {
        return { text: embedded, original: raw, origin: "official" };
      }
      return tr;
    };
    const translateGemStat = (raw: string): TranslatedText => {
      const whole = translateStatLine(game, raw);
      if (whole.origin === "official" || !raw.includes("\n")) return whole;
      // PoB sometimes joins separate CSD lines in a single tooltip stat.
      const parts = raw.split(/\r?\n/).map((line) => translateStatLine(game, line));
      if (parts.some((part) => part.origin === "en" && /[a-zA-Z]/.test(part.original))) {
        return whole;
      }
      if (parts.every((part) => part.origin === "en")) return whole;
      return {
        original: whole.original,
        text: parts.map((part) => part.text).join("\n"),
        origin: parts.some((part) => part.origin === "mt") ? "mt" : "official",
      };
    };
    const getSetHeading = (data: GemTooltipData, index: number) => {
      const sets = data.statSets;
      const label = sets?.[index]?.label;
      if (!label || label === data.name || !(index > 0 || (sets?.length ?? 0) > 1)) return;
      return label;
    };
    const isInternalSupportSet = (label: string) => game === "poe2" && INTERNAL_SUPPORT_SET.test(label);
    const trName = translateGemHeading(tooltip.name, tooltip);
    const gemTypeText = useKo
      ? translateGemTypeKo(tooltip.gemType, isSupport, isLineage)
      : tooltip.gemType || (isLineage ? "Lineage Support Gem" : isSupport ? "Support Gem" : "Skill Gem");

    // 미번역 텍스트 수집 (원문 보기 / 임시 번역 버튼용)
    const collectUntranslated = (): { untranslated: string[]; hasMt: boolean } => {
      const missing: string[] = [];
      let anyMt = false;
      const track = (tr: { origin: string; original: string }) => {
        if (tr.origin === "mt") anyMt = true;
        if (tr.origin === "en" && /[a-zA-Z]/.test(tr.original)) missing.push(tr.original);
      };
      if (isKo) {
        track(trName);
        const inspectData = (data: GemTooltipData) => {
          if (data.description) track(translateGemDescription(data));
          for (const [index, set] of (data.statSets ?? []).entries()) {
            const label = getSetHeading(data, index);
            if (label && !isInternalSupportSet(label) && !GEM_SET_HEADING_KO[label]) {
              track(translateGemHeading(label));
            }
            for (const s of set.stats ?? []) {
              if (!s.undescribed) track(translateGemStat(s.text));
            }
          }
          for (const q of data.qualityStats ?? []) {
            if (!q.undescribed) track(translateGemStat(q.text));
          }
          for (const q of data.altQualityStats ?? []) {
            if (!q.undescribed) track(translateGemStat(q.text));
          }
          if (data.secondary) {
            track(translateGemHeading(data.secondary.name));
            inspectData(data.secondary);
          }
        };
        inspectData(tooltip);
      }
      return { untranslated: Array.from(new Set(missing)), hasMt: anyMt };
    };

    const { untranslated: uniqueUntranslated, hasMt } = collectUntranslated();

    const { canTranslate, packLoading, packError, retryPack, mtBusy, mtErr, handleTempTranslate } = useAutoTempTranslate(
      isKo && !showOriginal,
      game,
      uniqueUntranslated,
      `${game}:gem:${tooltip.name}:${tooltip.level ?? ""}:${tooltip.quality ?? ""}`,
    );

    const renderPropertyRows = (
      data: GemTooltipData,
      propsObj: GemTooltipProperties | undefined,
      includeLevelQuality: boolean,
    ): React.ReactNode[] => {
      const rows: React.ReactNode[] = [];
      if (data.legacy) {
        rows.push(
          <div key="legacy" className="poe-tt-flag-corrupted">
            {useKo ? "레거시 젬 (스탠다드 전용)" : "Legacy Gem"}
          </div>,
        );
      }
      if (data.tagString) {
        rows.push(
          <div key="tags" className="poe-tt-prop-type">
            {useLocalized
              ? translateGemTokens(
                  data.tagString,
                  (token) => translateStatLine(game, token),
                  useKo ? GEM_TAG_KO : undefined,
                )
              : data.tagString}
          </div>,
        );
      }
      if (data.gemFamily && data.gemFamily.length > 0) {
        rows.push(
          <div key="fam" className="poe-tt-prop-row">
            <span className="k">{useKo ? "계통:" : "Category:"}</span>{" "}
            <span className="v">
              {useLocalized
                ? translateGemTokens(data.gemFamily.join(", "), translateGemHeading)
                : data.gemFamily.join(", ")}
            </span>
          </div>,
        );
      }
      if (data.tier && data.tier > 0 && !data.isLineage) {
        rows.push(
          <div key="tier" className="poe-tt-prop-row">
            <span className="k">{useKo ? "티어:" : "Tier:"}</span>{" "}
            <span className="v">{data.tier}</span>
          </div>,
        );
      }
      if (includeLevelQuality && data.level !== undefined && !(game === "poe2" && data.support)) {
        const effLvl = data.effectiveLevel ?? data.level;
        const isBoosted = effLvl !== data.level;
        const isMax = Boolean(data.maxLevel && data.level >= data.maxLevel);
        rows.push(
          <div key="lvl" className="poe-tt-prop-row">
            <span className="k">{useKo ? "레벨:" : "Level:"}</span>{" "}
            <span className={`v ${isBoosted ? "aug" : ""}`}>
              {effLvl}
              {!isBoosted && isMax ? (useKo ? " (최대)" : " (Max)") : ""}
            </span>
          </div>,
        );
        if (isBoosted && data.levelSources && data.levelSources.length > 0) {
          rows.push(
            <div key="lvl-src" className="poe-tt-prop-sub">
              {useKo ? `젬 기본 ${data.level}` : `${data.level} from Gem`}
              {data.levelSources.map((s, idx) => (
                <span key={idx} className={s.delta > 0 ? "aug" : "neg"}>
                  {" "}
                  ({s.delta > 0 ? `+${s.delta}` : s.delta}{" "}
                  {useKo ? GEM_SOURCE_KO[s.source] ?? s.source : s.source})
                </span>
              ))}
            </div>,
          );
        }
      }
      if (propsObj) {
        if (data.support) {
          if (
            propsObj.costMultiplier &&
            propsObj.reservationMultiplier &&
            propsObj.costMultiplier === propsObj.reservationMultiplier
          ) {
            rows.push(
              <div key="cmul" className="poe-tt-prop-row">
                <span className="k">
                  {useKo ? "비용 및 점유 배율:" : "Cost & Reservation Multiplier:"}
                </span>{" "}
                <span className="v">{Math.round(propsObj.costMultiplier)}%</span>
              </div>,
            );
          } else {
            if (propsObj.costMultiplier) {
              rows.push(
                <div key="costm" className="poe-tt-prop-row">
                  <span className="k">{useKo ? "비용 배율:" : "Cost Multiplier:"}</span>{" "}
                  <span className="v">{Math.round(propsObj.costMultiplier)}%</span>
                </div>,
              );
            }
            if (propsObj.reservationMultiplier) {
              rows.push(
                <div key="resm" className="poe-tt-prop-row">
                  <span className="k">{useKo ? "점유 배율:" : "Reservation Multiplier:"}</span>{" "}
                  <span className="v">{Math.round(propsObj.reservationMultiplier)}%</span>
                </div>,
              );
            }
          }
          if (propsObj.additionalReservation) {
            rows.push(
              <div key="addres" className="poe-tt-prop-row">
                <span className="k">{useKo ? "추가 점유:" : "Additional Reservation:"}</span>{" "}
                <span className="v">
                  {Math.round(propsObj.additionalReservation)} {useKo ? "정신력" : "Spirit"}
                </span>
              </div>,
            );
          }
        }
        if (propsObj.reservation) {
          rows.push(
            <div key="res" className="poe-tt-prop-row">
              <span className="k">
                {data.support
                  ? useKo
                    ? "점유 덮어쓰기:"
                    : "Reservation Override:"
                  : useKo
                    ? "점유:"
                    : "Reservation:"}
              </span>{" "}
              <span className="v">
                {useLocalized
                  ? translateCostString(propsObj.reservation, isJaPoe2 ? "ja" : "ko")
                  : propsObj.reservation}
              </span>
            </div>,
          );
        }
        if (propsObj.cost) {
          rows.push(
            <div key="cost" className="poe-tt-prop-row">
              <span className="k">{useKo ? "비용:" : "Cost:"}</span>{" "}
              <span className="v">
                {useLocalized
                  ? translateCostString(propsObj.cost, isJaPoe2 ? "ja" : "ko")
                  : propsObj.cost}
              </span>
            </div>,
          );
        }
        if (propsObj.cooldown && propsObj.cooldown > 0) {
          rows.push(
            <div key="cd" className="poe-tt-prop-row">
              <span className="k">{useKo ? "재사용 대기시간:" : "Cooldown Time:"}</span>{" "}
              <span className="v">
                {propsObj.cooldown.toFixed(2)} {useKo ? "초" : "sec"}
                {propsObj.storedUses && propsObj.storedUses > 1
                  ? useKo
                    ? ` (${propsObj.storedUses}회 사용)`
                    : ` (${propsObj.storedUses} uses)`
                  : ""}
              </span>
            </div>,
          );
        }
        if (propsObj.vaalStoredUses && propsObj.vaalSouls) {
          rows.push(
            <div key="vaal" className="poe-tt-prop-row">
              <span className="k">{useKo ? "바알 저장:" : "Can Store:"}</span>{" "}
              <span className="v">
                {useKo
                  ? `${propsObj.vaalStoredUses}회 (${propsObj.vaalSouls} 영혼)`
                  : `${propsObj.vaalStoredUses} Use (${propsObj.vaalSouls} Souls)`}
              </span>
            </div>,
          );
        }
        if (propsObj.soulPreventionDuration) {
          rows.push(
            <div key="sprev" className="poe-tt-prop-row">
              <span className="k">{useKo ? "영혼 획득 방지:" : "Soul Gain Prevention:"}</span>{" "}
              <span className="v">
                {propsObj.soulPreventionDuration} {useKo ? "초" : "sec"}
              </span>
            </div>,
          );
        }
        if (propsObj.attackSpeedPct) {
          rows.push(
            <div key="aspd" className="poe-tt-prop-row">
              <span className="k">{useKo ? "공격 속도:" : "Attack Speed:"}</span>{" "}
              <span className="v">
                {useKo
                  ? `기본의 ${Math.round(propsObj.attackSpeedPct)}%`
                  : `${Math.round(propsObj.attackSpeedPct)}% of base`}
              </span>
            </div>,
          );
        }
        if (propsObj.attackTime) {
          rows.push(
            <div key="atime" className="poe-tt-prop-row">
              <span className="k">{useKo ? "공격 시간:" : "Attack Time:"}</span>{" "}
              <span className="v">
                {propsObj.attackTime.toFixed(2)} {useKo ? "초" : "sec"}
              </span>
            </div>,
          );
        }
        if (propsObj.attackDamagePct) {
          rows.push(
            <div key="admg" className="poe-tt-prop-row">
              <span className="k">{useKo ? "공격 피해:" : "Attack Damage:"}</span>{" "}
              <span className="v">
                {useKo
                  ? `기본의 ${Number(propsObj.attackDamagePct.toFixed(1))}%`
                  : `${Number(propsObj.attackDamagePct.toFixed(1))}% of base`}
              </span>
            </div>,
          );
        } else if (propsObj.instant) {
          rows.push(
            <div key="cast" className="poe-tt-prop-row">
              <span className="k">{useKo ? "시전 시간:" : "Cast Time:"}</span>{" "}
              <span className="v">{useKo ? "즉시" : "Instant"}</span>
            </div>,
          );
        } else if (propsObj.castTime && propsObj.castTime > 0) {
          rows.push(
            <div key="cast" className="poe-tt-prop-row">
              <span className="k">{useKo ? "시전 시간:" : "Cast Time:"}</span>{" "}
              <span className="v">
                {propsObj.castTime.toFixed(2)} {useKo ? "초" : "sec"}
              </span>
            </div>,
          );
        }
        if (propsObj.critChance && propsObj.critChance > 0) {
          rows.push(
            <div key="crit" className="poe-tt-prop-row">
              <span className="k">{useKo ? "치명타 확률:" : "Critical Strike Chance:"}</span>{" "}
              <span className="v">{propsObj.critChance.toFixed(2)}%</span>
            </div>,
          );
        }
        if (propsObj.damageEffectiveness && propsObj.damageEffectiveness > 0) {
          rows.push(
            <div key="deff" className="poe-tt-prop-row">
              <span className="k">
                {useKo ? "추가 피해 효용:" : "Effectiveness of Added Damage:"}
              </span>{" "}
              <span className="v">{Math.round(propsObj.damageEffectiveness)}%</span>
            </div>,
          );
        }
        if (propsObj.weaponRequirements) {
          rows.push(
            <div key="wreq" className="poe-tt-prop-row">
              <span className="k">{useKo ? "필요 무기:" : "Requires:"}</span>{" "}
              <span className="v">
                {useLocalized
                  ? translateGemTokens(
                      propsObj.weaponRequirements,
                      translateGemHeading,
                      useKo ? GEM_WEAPON_REQUIREMENT_KO : undefined,
                    )
                  : propsObj.weaponRequirements}
              </span>
            </div>,
          );
        }
      }
      if (includeLevelQuality) {
        const effQual = data.effectiveQuality ?? data.quality ?? 0;
        if (effQual > 0 && !(game === "poe2" && data.support)) {
          rows.push(
            <div key="qual" className="poe-tt-prop-row">
              <span className="k">{useKo ? "퀄리티:" : "Quality:"}</span>{" "}
              <span className="v aug">+{Math.round(effQual)}%</span>
            </div>,
          );
        }
      }
      return rows;
    };

    const renderRequirements = (data: GemTooltipData): React.ReactNode | null => {
      const reqs = data.requirements;
      if (!reqs) return null;
      const parts: React.ReactNode[] = [];
      if (reqs.level && reqs.level > 0) {
        const short = playerContext?.level !== undefined && playerContext.level < reqs.level;
        parts.push(
          <span key="lvl">
            {useKo ? "레벨" : "Level"}{" "}
            <span className={short ? "v-req-short" : "v"}>{reqs.level}</span>
          </span>,
        );
      }
      if (reqs.str && reqs.str > 0) {
        const short = playerContext?.str !== undefined && playerContext.str < reqs.str;
        parts.push(
          <span key="str">
            <span className={short ? "v-req-short" : "v"}>{reqs.str}</span>{" "}
            {useKo ? "힘" : "Str"}
          </span>,
        );
      }
      if (reqs.dex && reqs.dex > 0) {
        const short = playerContext?.dex !== undefined && playerContext.dex < reqs.dex;
        parts.push(
          <span key="dex">
            <span className={short ? "v-req-short" : "v"}>{reqs.dex}</span>{" "}
            {useKo ? "민첩" : "Dex"}
          </span>,
        );
      }
      if (reqs.int && reqs.int > 0) {
        const short = playerContext?.int !== undefined && playerContext.int < reqs.int;
        parts.push(
          <span key="int">
            <span className={short ? "v-req-short" : "v"}>{reqs.int}</span>{" "}
            {useKo ? "지능" : "Int"}
          </span>,
        );
      }
      if (parts.length === 0) return null;
      return (
        <div className="poe-tt-props">
          <div className="poe-tt-prop-row">
            <span className="k">{useKo ? "요구 사항:" : "Requires"}</span>{" "}
            {parts.map((part, idx) => (
              <React.Fragment key={idx}>
                {idx > 0 && <span className="k">, </span>}
                {part}
              </React.Fragment>
            ))}
          </div>
        </div>
      );
    };

    const buildGemSections = (data: GemTooltipData, isPrimary: boolean): React.ReactNode[] => {
      const out: React.ReactNode[] = [];
      const propRows = renderPropertyRows(data, data.properties, isPrimary);
      if (propRows.length > 0) {
        out.push(
          <div key="props" className="poe-tt-props">
            {propRows}
          </div>,
        );
      }
      if (isPrimary) {
        const reqBlock = renderRequirements(data);
        if (reqBlock) out.push(<React.Fragment key="reqs">{reqBlock}</React.Fragment>);
      }
      if (data.description) {
        const descTr = translateGemDescription(data);
        out.push(
          <div key="desc" className="poe-tt-gem-desc">
            <PoeKeywordText
              game={game}
              text={useLocalized ? descTr.text : data.description}
              useKo={useKo}
              sourceEn={data.description}
            />
            {useKo && descTr.origin === "mt" && <span className="poe-tt-mt-tag">임시</span>}
          </div>,
        );
      }
      for (const [sIdx, set] of (data.statSets ?? []).entries()) {
        const label = getSetHeading(data, sIdx);
        const hasSetMeta = Boolean(set.critChance || set.attackDamagePct);
        const hasStats = Boolean(set.stats?.length);
        const internal = Boolean(label && isInternalSupportSet(label));
        if (!hasSetMeta && !hasStats && (!label || (useKo && internal))) continue;
        let heading = label;
        if (useLocalized && label) {
          const translated = translateGemHeading(label);
          heading = translated.origin === "official"
            ? translated.text
            : useKo
              ? internal ? "보조 효과" : GEM_SET_HEADING_KO[label] ?? translated.text
              : translated.text;
        }
        out.push(
          <div key={`set-${sIdx}`} className="poe-tt-mods poe-tt-gem-statset">
            {heading && (
              <div className="poe-tt-gem-set-label">
                {heading}
              </div>
            )}
            {hasSetMeta && (
              <div className="poe-tt-props" style={{ marginBottom: 4 }}>
                {set.critChance && (
                  <div className="poe-tt-prop-row">
                    <span className="k">{useKo ? "치명타 확률:" : "Critical Hit Chance:"}</span>{" "}
                    <span className="v">{set.critChance.toFixed(2)}%</span>
                  </div>
                )}
                {set.attackDamagePct && (
                  <div className="poe-tt-prop-row">
                    <span className="k">{useKo ? "공격 피해:" : "Attack Damage:"}</span>{" "}
                    <span className="v">{Math.round(set.attackDamagePct)}%</span>
                  </div>
                )}
              </div>
            )}
            {(set.stats ?? []).map((st, idx) => {
              const striped = idx % 2 === 1 ? "is-striped" : "";
              if (st.undescribed) {
                const diffClass = st.diffKind ? ` is-diff-${st.diffKind}` : "";
                return (
                  <div
                    key={idx}
                    className={`poe-tt-mod poe-tt-gem-stat is-undescribed ${st.unsupported ? "mod-unsupported" : ""} ${striped}${diffClass}`}
                  >
                    <UndescribedStat statId={st.text} useKo={useKo} />
                    {st.diffBadge && <span className="poe-tt-diff-badge">{st.diffBadge}</span>}
                  </div>
                );
              }
              const usePreKo = useKo && Boolean(st.pretranslatedKo);
              const tr = usePreKo ? null : translateGemStat(st.text);
              const baseDisplay = usePreKo
                ? st.pretranslatedKo!
                : useLocalized
                  ? tr!.text
                  : st.text;

              // 클라이언트 실측 디프(patchStatLines)가 본문 스탯 문장과 일치하면 별도 중복 블록 대신 본문 줄 안에서 수치만 바로 빗금·갱신한다.
              let inlinedPatch: GemTooltipStatLine | undefined;
              if (isPrimary && !st.diffKind && patchStatLines && patchStatLines.length > 0 && useKo) {
                const normBase = baseDisplay.replace(/\s+/g, " ").trim();
                const matchIdx = patchStatLines.findIndex((ps, pi) => {
                  if (inlinedPatchIndices.has(pi)) return false;
                  const psBefore = (ps.beforePretranslatedKo ?? ps.beforeText)?.replace(/\s+/g, " ").trim();
                  const psAfter = (ps.pretranslatedKo ?? ps.text).replace(/\s+/g, " ").trim();
                  if (!psBefore || !psAfter) return false;
                  return psBefore === normBase || Boolean(splitInlineNumericDiff(normBase, psAfter));
                });
                if (matchIdx !== -1) {
                  inlinedPatchIndices.add(matchIdx);
                  inlinedPatch = patchStatLines[matchIdx];
                }
              }

              const activeDiffKind = inlinedPatch?.diffKind ?? st.diffKind;
              const activeBadge = inlinedPatch?.diffBadge ?? st.diffBadge;
              const afterDisplay = inlinedPatch
                ? (inlinedPatch.pretranslatedKo ?? inlinedPatch.text)
                : baseDisplay;
              const beforeDisplay = inlinedPatch
                ? baseDisplay
                : useKo && st.beforePretranslatedKo
                  ? st.beforePretranslatedKo
                  : st.beforeText
                    ? (useLocalized ? translateGemStat(st.beforeText).text : st.beforeText)
                    : undefined;
              const cls = activeDiffKind
                ? ""
                : st.unsupported
                  ? "mod-unsupported"
                  : st.altQuality
                    ? "mod-enchant"
                    : "";
              return (
                <DiffModLine
                  key={idx}
                  game={game}
                  useKo={useKo}
                  afterText={afterDisplay}
                  afterSourceEn={st.text}
                  beforeText={beforeDisplay}
                  beforeSourceEn={st.beforeText ?? st.text}
                  diffKind={activeDiffKind}
                  baseClassName={`poe-tt-mod poe-tt-gem-stat ${cls} ${striped}`.trim()}
                  badge={activeBadge ? <span className="poe-tt-diff-badge">{activeBadge}</span> : null}
                  trailing={useKo && tr && tr.origin === "mt" ? <span className="poe-tt-mt-tag">임시</span> : null}
                />
              );
            })}
          </div>,
        );
      }
      const regularQualityStats = (data.qualityStats ?? []).filter((qs) => !qs.altQuality);
      const gemlingQualityStats = [
        ...(data.qualityStats ?? []).filter((qs) => qs.altQuality),
        ...(data.altQualityStats ?? []),
      ];
      if (regularQualityStats.length > 0) {
        out.push(
          <div key="qstats" className="poe-tt-mods">
            <div className="poe-tt-section-label">
              {useKo ? "퀄리티 추가 효과 (20% 기준)" : "Additional Effects From Quality (20%)"}
            </div>
            {regularQualityStats.map((qs, idx) => {
              if (qs.undescribed) {
                const diffClass = qs.diffKind ? ` is-diff-${qs.diffKind}` : "";
                return (
                  <div
                    key={idx}
                    className={`poe-tt-mod is-undescribed ${qs.unsupported ? "mod-unsupported" : ""}${diffClass}`}
                  >
                    <UndescribedStat statId={qs.text} useKo={useKo} />
                    {qs.diffBadge && <span className="poe-tt-diff-badge">{qs.diffBadge}</span>}
                  </div>
                );
              }
              const usePreKo = useKo && Boolean(qs.pretranslatedKo);
              const tr = usePreKo ? null : translateGemStat(qs.text);
              const beforeDisplay = useKo && qs.beforePretranslatedKo
                ? qs.beforePretranslatedKo
                : qs.beforeText
                  ? (useLocalized ? translateGemStat(qs.beforeText).text : qs.beforeText)
                  : undefined;
              return (
                <DiffModLine
                  key={idx}
                  game={game}
                  useKo={useKo}
                  afterText={usePreKo ? qs.pretranslatedKo! : useLocalized ? tr!.text : qs.text}
                  afterSourceEn={qs.text}
                  beforeText={beforeDisplay}
                  beforeSourceEn={qs.beforeText}
                  diffKind={qs.diffKind}
                  baseClassName={`poe-tt-mod ${qs.diffKind ? "" : qs.unsupported ? "mod-unsupported" : ""}`.trim()}
                  badge={qs.diffBadge ? <span className="poe-tt-diff-badge">{qs.diffBadge}</span> : null}
                  trailing={useKo && tr && tr.origin === "mt" ? <span className="poe-tt-mt-tag">임시</span> : null}
                />
              );
            })}
          </div>,
        );
      }
      if (gemlingQualityStats.length > 0) {
        out.push(
          <div key="alt-qstats" className="poe-tt-mods">
            <div className="poe-tt-section-label">
              {useKo
                ? "젬링 리저네어 퀄리티 추가 효과 (20% 기준)"
                : "Gemling Legionnaire Quality (20%)"}
            </div>
            {gemlingQualityStats.map((qs, idx) => {
              if (qs.undescribed) {
                const diffClass = qs.diffKind ? ` is-diff-${qs.diffKind}` : "";
                return (
                  <div
                    key={idx}
                    className={`poe-tt-mod is-undescribed ${qs.unsupported ? "mod-unsupported" : "mod-enchant"}${diffClass}`}
                  >
                    <UndescribedStat statId={qs.text} useKo={useKo} />
                    {qs.diffBadge && <span className="poe-tt-diff-badge">{qs.diffBadge}</span>}
                  </div>
                );
              }
              const usePreKo = useKo && Boolean(qs.pretranslatedKo);
              const tr = usePreKo ? null : translateGemStat(qs.text);
              const beforeDisplay = useKo && qs.beforePretranslatedKo
                ? qs.beforePretranslatedKo
                : qs.beforeText
                  ? (useLocalized ? translateGemStat(qs.beforeText).text : qs.beforeText)
                  : undefined;
              return (
                <DiffModLine
                  key={idx}
                  game={game}
                  useKo={useKo}
                  afterText={usePreKo ? qs.pretranslatedKo! : useLocalized ? tr!.text : qs.text}
                  afterSourceEn={qs.text}
                  beforeText={beforeDisplay}
                  beforeSourceEn={qs.beforeText}
                  diffKind={qs.diffKind}
                  baseClassName={`poe-tt-mod ${qs.diffKind ? "" : qs.unsupported ? "mod-unsupported" : "mod-enchant"}`.trim()}
                  badge={qs.diffBadge ? <span className="poe-tt-diff-badge">{qs.diffBadge}</span> : null}
                  trailing={useKo && tr && tr.origin === "mt" ? <span className="poe-tt-mt-tag">임시</span> : null}
                />
              );
            })}
          </div>,
        );
      }
      return out;
    };

    const inlinedPatchIndices = new Set<number>();
    const primarySections = buildGemSections(tooltip, true);
    const remainingPatchLines = (patchStatLines ?? []).filter((_, idx) => !inlinedPatchIndices.has(idx));
    const secondarySections = tooltip.secondary ? buildGemSections(tooltip.secondary, false) : [];
    const gemTone = isLineage ? "lineage" : color;
    const gemBadgeLabel = isLineage
      ? useKo
        ? "혈통 보조"
        : "Lineage"
      : tooltip.vaal
        ? useKo
          ? "바알 젬"
          : "Vaal"
        : isSupport
          ? useKo
            ? "보조 젬"
            : "Support"
          : useKo
            ? "스킬 젬"
            : "Skill";

    return (
      <div
        ref={ref}
        className={`poe-tooltip poe-tt-item poe-tt-${theme} ${compact ? "is-compact-gem" : "has-item-art"} ${tooltip.corrupted ? "is-corrupted" : ""} ${floating ? "is-floating" : ""}`}
        style={style}
        role={floating ? "tooltip" : "group"}
        aria-label={useLocalized ? trName.text : tooltip.name}
        aria-busy={loading || undefined}
        onMouseEnter={onMouseEnter}
        onMouseLeave={onMouseLeave}
      >
        {/* 좌측 통합 젬 아트워크 쇼케이스 (컴팩트 모드에서는 본문 상단 1줄 스트립으로 대체) */}
        {!compact && (
          <div
            className={`poe-tt-art-pane poe-tt-art-gem gem-tone-${gemTone}`}
          >
            <div className="poe-tt-art-frame poe-tt-gem-frame">
              {iconUrl && !imgFailed ? (
                <img
                  src={iconUrl}
                  alt={useLocalized ? trName.text : tooltip.name}
                  className="poe-tt-gem-art-img"
                  decoding="async"
                  draggable={false}
                  onError={() => setImgFailed(true)}
                />
              ) : (
                <GemCrystalFallback color={color} support={isSupport} />
              )}
            </div>
            <span className={`poe-tt-gem-badge color-${gemTone}`}>
              {gemBadgeLabel}
            </span>
          </div>
        )}

        {/* 우측 정통 PoE 젬 헤더·속성·설명·레벨별 효과 본문 */}
        <div className="poe-tt-main-col">
          <ItemTooltipHeader
            game={game}
            kind={theme}
            title={itemTooltipLabel(tooltip.name, trName, useLocalized)}
            subtitle={gemTypeText}
          />

          <div className="poe-tt-body">
            {compact && (
              <>
                <div className="poe-tt-gem-compact-strip">
                  <span className={`poe-tt-gem-compact-frame gem-tone-${gemTone}`}>
                    {iconUrl && !imgFailed ? (
                      <img
                        src={iconUrl}
                        alt={useLocalized ? trName.text : tooltip.name}
                        className="poe-tt-gem-compact-img"
                        decoding="async"
                        draggable={false}
                        onError={() => setImgFailed(true)}
                      />
                    ) : (
                      <GemCrystalFallback color={color} support={isSupport} />
                    )}
                  </span>
                  <span className={`poe-tt-gem-badge color-${gemTone}`}>{gemBadgeLabel}</span>
                </div>
                {separator}
              </>
            )}
            {loading && primarySections.length === 0 ? (
              <div className="poe-tt-reminder" style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", gap: 6 }}>
                <Loader2 size={12} className="spin" />
                {useKo ? "스킬 상세 정보 불러오는 중..." : "Loading gem details..."}
              </div>
            ) : (
              <>
                {patchBanner && (
                  <>
                    <PatchBannerStrip banner={patchBanner} useKo={useKo} />
                    {separator}
                  </>
                )}
                {propertyDiffs && propertyDiffs.length > 0 && (
                  <>
                    <PatchPropertyDiffs diffs={propertyDiffs} useKo={useKo} />
                    {separator}
                  </>
                )}
                {remainingPatchLines.length > 0 && (
                  <>
                    <div className="poe-tt-mods">
                      <div className="poe-tt-section-label">
                        {useKo ? "변경된 효과" : "Changed Effects"}
                      </div>
                      {remainingPatchLines.map((ps, idx) => {
                        const usePreKo = useKo && Boolean(ps.pretranslatedKo);
                        const tr = usePreKo ? null : translateGemStat(ps.text);
                        const beforeDisplay = useKo && ps.beforePretranslatedKo
                          ? ps.beforePretranslatedKo
                          : ps.beforeText
                            ? (useLocalized ? translateGemStat(ps.beforeText).text : ps.beforeText)
                            : undefined;
                        return (
                          <DiffModLine
                            key={idx}
                            game={game}
                            useKo={useKo}
                            afterText={usePreKo ? ps.pretranslatedKo! : useLocalized ? tr!.text : ps.text}
                            afterSourceEn={ps.text}
                            beforeText={beforeDisplay}
                            beforeSourceEn={ps.beforeText}
                            diffKind={ps.diffKind}
                            baseClassName="poe-tt-mod poe-tt-gem-stat"
                            badge={ps.diffBadge ? <span className="poe-tt-diff-badge">{ps.diffBadge}</span> : null}
                          />
                        );
                      })}
                    </div>
                    {separator}
                  </>
                )}
                {primarySections.map((sec, idx) => (
                  <React.Fragment key={idx}>
                    {idx > 0 && separator}
                    {sec}
                  </React.Fragment>
                ))}

                {tooltip.secondary && secondarySections.length > 0 && (
                  <>
                    {separator}
                    <div className="poe-tt-gem-secondary-title">
                      {useLocalized
                        ? translateGemHeading(tooltip.secondary.name).text
                        : tooltip.secondary.name}
                    </div>
                    {secondarySections.map((sec, idx) => (
                      <React.Fragment key={`sec-${idx}`}>
                        {idx > 0 && separator}
                        {sec}
                      </React.Fragment>
                    ))}
                  </>
                )}

                {tooltip.corrupted && (
                  <>
                    {separator}
                    <div className="poe-tt-flags">
                      <div className="poe-tt-flag-corrupted">{useKo ? "타락" : "Corrupted"}</div>
                    </div>
                  </>
                )}

                {tooltip.flavourText && tooltip.flavourText.length > 0 && (
                  <>
                    {separator}
                    <FlavourText lines={tooltip.flavourText} />
                  </>
                )}
              </>
            )}

            {(isKo || isJaPoe2) && (
              <>
                {separator}
                <div className="poe-tt-actions">
                  <button
                    type="button"
                    className={`poe-tt-btn ${showOriginal ? "is-active" : ""}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      setShowOriginal((v) => !v);
                    }}
                  >
                    {showOriginal
                      ? isJaPoe2
                        ? "翻訳を表示"
                        : "번역 보기"
                      : isJaPoe2
                        ? "原文を表示"
                        : "원문 보기"}
                  </button>
                  {isKo && (
                    <>
                      <TooltipPackStatus loading={packLoading} error={packError} retry={retryPack} />
                      {canTranslate && mtBusy && (
                        <span className="poe-tt-origin-note is-mt-busy">
                          <Loader2 size={10} className="spin" /> 임시 번역 중...
                        </span>
                      )}
                      {canTranslate && !mtBusy && uniqueUntranslated.length > 0 && (
                        <button
                          type="button"
                          className="poe-tt-btn poe-tt-btn-mt"
                          onClick={(e) => void handleTempTranslate(e)}
                        >
                          <Languages size={10} /> 임시 번역
                        </button>
                      )}
                      {canTranslate && !mtBusy && hasMt && (
                        <span className="poe-tt-origin-note is-mt-applied">임시 번역 적용됨</span>
                      )}
                    </>
                  )}
                </div>
                {isKo && mtErr && <div className="poe-tt-mt-err">{mtErr}</div>}
              </>
            )}
          </div>
        </div>
      </div>
    );
  },
);
PoeGemTooltip.displayName = "PoeGemTooltip";
