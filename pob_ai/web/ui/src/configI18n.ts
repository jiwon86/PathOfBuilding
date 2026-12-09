// 전투 설정(Config) 한국어 라벨 · 섹션 · 선택지 · 값 포맷터 (백엔드 config-i18n 우선 + 안전한 클라이언트 폴백)

import type {
  ConfigLocalizationEntry,
  ConfigLocalizationPack,
  ConfigOptionChoice,
  ConfigOptionEntry,
  GameId,
} from "./types";

export const QUEST_REWARDS_SECTION = "Quest Rewards";

// PoB 네이티브 섹션 한국어 매핑 (PoE 1 & PoE 2 공통)
export const CONFIG_SECTION_LABELS_KO: Record<string, string> = {
  "Quest Rewards": "퀘스트 보상",
  General: "일반 설정",
  "Skill Options": "스킬 옵션",
  "When In Combat": "전투 중 조건",
  "For Effective DPS": "유효 DPS · 디버프",
  "Enemy Stats": "적 · 보스 설정",
  "Map Modifiers and Player Debuffs": "지도 모드 · 디버프",
  "Custom Modifiers": "커스텀 모드",
  Other: "기타",
};

// 핵심 전투 설정 항목 폴백 한국어 라벨 (백엔드 번역팩 미도달/구버전 폴백 겸 한영 검색 보강)
export const CONFIG_OPTION_FALLBACK_KO: Record<string, string> = {
  enemyIsBoss: "적이 보스입니까?",
  enemyLevel: "적 레벨",
  enemyDistance: "적과의 거리 (10 = 1m)",
  meleeDistance: "근접 교전 거리",
  projectileDistance: "투사체 이동 거리",
  enemyFireResist: "적 화염 저항 (%)",
  enemyColdResist: "적 냉기 저항 (%)",
  enemyLightningResist: "적 번개 저항 (%)",
  enemyChaosResist: "적 카오스 저항 (%)",
  enemyArmour: "적 방어도",
  enemyEvasion: "적 회피",
  enemyPhysicalDamage: "적 물리 피해",
  enemyDamageType: "적 피해 유형",
  presetBossSkills: "보스 스킬 프리셋",
  DisableEHPGainOnBlock: "막기 시 회복으로 인한 EHP 증가 제외",
  conditionSurrounded: "포위 상태입니까?",
  multiplierNearbyEnemies: "주변 적 수",
  multiplierNearbyRareOrUniqueEnemies: "주변 희귀/고유 적 수",
  companionInPresence: "동료가 존재감 범위 안에 있습니까?",
  conditionEnemyRareOrUnique: "적이 희귀 또는 고유입니까?",
  conditionEnemyShocked: "적이 감전 상태입니까?",
  ShockStacks: "감전 중첩 수",
  conditionEnemyChilled: "적이 냉각 상태입니까?",
  ChillStacks: "냉각 중첩 수",
  conditionEnemyFrozen: "적이 동결 상태입니까?",
  conditionEnemyIgnited: "적이 점화 상태입니까?",
  conditionEnemyBleeding: "적이 출혈 상태입니까?",
  conditionEnemyPoisoned: "적이 중독 상태입니까?",
  conditionEnemyMaimed: "적이 힘줄 절단 상태입니까?",
  conditionEnemyIntimidated: "적이 위협 상태입니까?",
  conditionEnemyUnnerved: "적이 불안 상태입니까?",
  conditionEnemyCoveredInAsh: "적이 재로 뒤덮임 상태입니까?",
  conditionEnemyHindered: "적이 방해 상태입니까?",
  conditionEnemyBlinded: "적이 실명 상태입니까?",
  conditionEnemyTaunted: "적이 도발 상태입니까?",
  conditionEnemyDazed: "적이 멍함 상태입니까?",
  conditionEnemyElectrocuted: "적이 감전사(전격) 상태입니까?",
  conditionEnemyPinned: "적이 고정 상태입니까?",
  conditionEnemyHeavyStunned: "적이 강타 기절 상태입니까?",
  conditionEnemyArmourBroken: "적의 방어구가 파괴되었습니까?",
  conditionEnemyExposure: "적이 노출 상태입니까?",
  conditionEnemyWithered: "적이 위축 상태입니까?",
  multiplierWitheredStackCount: "적 위축 중첩 수",
  conditionHitRecently: "최근 명중 여부",
  conditionCritRecently: "최근 치명타 여부",
  conditionKilledRecently: "최근 적 처치 여부",
  conditionBeenHitRecently: "최근 피격 여부",
  conditionBlockedRecently: "최근 막기 성공 여부",
  conditionShockedEnemyRecently: "최근 적 감전 유발 여부",
  conditionChilledEnemyRecently: "최근 적 냉각 유발 여부",
  conditionIgnitedEnemyRecently: "최근 적 점화 유발 여부",
  conditionUsedSkillRecently: "최근 스킬 사용 여부",
  conditionCastSpellRecently: "최근 주문 시전 여부",
  conditionUsedMovementSkillRecently: "최근 이동 스킬 사용 여부",
  conditionUsedWarcryRecently: "최근 함성 사용 여부",
  conditionDodgeRolledRecently: "최근 회피 구르기 사용 여부",
  conditionInfusionConsumedRecently: "최근 원소 주입 소모 여부",
  infusedChannellingInfusion: "집중 유지 중 주입 버프 활성",
  eldritchEmpowermentSacrifice: "섬뜩한 강화 ES 희생 적용",
  multiplierRage: "격노(Rage) 중첩 수",
  multiplierTailwind: "순풍(Tailwind) 중첩 수",
  multiplierSoulEater: "영혼 포식자 중첩 수",
  buffElusive: "도피(Elusive) 버프 활성",
  buffFortification: "방어 상승(Fortification) 활성",
  overrideFortification: "방어 상승 중첩 수",
  buffOnslaught: "맹공(Onslaught) 버프 활성",
  buffUnholyMight: "불경한 권능(Unholy Might) 활성",
  buffArcaneSurge: "비전 쇄도(Arcane Surge) 활성",
  buffPhasing: "차원 능력(Phasing) 활성",
  usePowerCharges: "권능 충전 사용",
  useFrenzyCharges: "격분 충전 사용",
  useEnduranceCharges: "인내 충전 사용",
  overridePowerCharges: "권능 충전 수",
  overrideFrenzyCharges: "격분 충전 수",
  overrideEnduranceCharges: "인내 충전 수",
  conditionFullLife: "생명력 최대 상태",
  conditionLowLife: "낮은 생명력 상태",
  conditionFullEnergyShield: "에너지 보호막 최대 상태",
  conditionLowMana: "낮은 마나 상태",
  conditionLeeching: "흡수(Leech) 중입니까?",
  conditionStationary: "정지 상태입니까?",
  conditionMoving: "이동 중입니까?",
  bandit: "도적 퀘스트 보상",
  pantheonMajorGod: "판테온 주요 신",
  pantheonMinorGod: "판테온 보조 신",
};

// 주요 드롭다운 선택지 한국어 폴백 (원시 value 타입 보존, 표시 라벨만 번역)
export const CONFIG_CHOICE_FALLBACK_KO: Record<string, Record<string, string>> = {
  enemyIsBoss: {
    None: "일반 / 희귀 (보스 아님)",
    Boss: "일반 보스",
    Pinnacle: "가디언 / 피나클 보스",
    Uber: "우버 피나클 보스",
  },
  enemyDamageType: {
    Average: "평균 피해",
    Physical: "물리",
    Fire: "화염",
    Cold: "냉기",
    Lightning: "번개",
    Chaos: "카오스",
  },
  bandit: {
    None: "모두 처치 (패시브 +1)",
    Alira: "알리라 (모든 원소 저항 +15%)",
    Kraityn: "크레이틴 (이동 속도 +8%)",
    Oak: "오크 (최대 생명력 +40)",
  },
};

export interface ResolvedOptionText {
  rowId: string;
  label: string;
  labelEn: string;
  labelSource: string;
  tooltip: string | null;
  tooltipEn: string | null;
  tooltipSource: string;
  choices: Array<ConfigOptionChoice & { labelEn: string }>;
}

export function getOptionRowId(opt: ConfigOptionEntry, fallbackIndex?: number): string {
  if (opt.optionId) return opt.optionId;
  return fallbackIndex !== undefined ? `${opt.var}#${fallbackIndex}` : opt.var;
}

export function getOptionChoices(opt: ConfigOptionEntry): ConfigOptionChoice[] {
  if (opt.choices && opt.choices.length > 0) return opt.choices;
  if (opt.list && opt.list.length > 0) {
    return opt.list.map((c) => ({ value: c.val, label: c.label }));
  }
  return [];
}

export function isQuestRewardOption(opt: ConfigOptionEntry): boolean {
  return (opt.section || "") === QUEST_REWARDS_SECTION;
}

export function resolveSectionLabel(
  section: string,
  pack: ConfigLocalizationPack | null | undefined,
  isKo: boolean,
): string {
  if (!isKo) return section;
  return pack?.sections?.[section] || CONFIG_SECTION_LABELS_KO[section] || section;
}

export function resolveSubSectionLabel(
  subSection: string,
  pack: ConfigLocalizationPack | null | undefined,
  isKo: boolean,
  translateGem?: (name: string) => { text: string },
): string {
  if (!isKo) return subSection;
  const fromPack = pack?.subSections?.[subSection];
  if (fromPack) return fromPack;
  if (translateGem) {
    const tr = translateGem(subSection).text;
    if (tr && tr !== subSection) return tr;
  }
  return subSection;
}

function lookupOptionLocalization(
  opt: ConfigOptionEntry,
  pack: ConfigLocalizationPack | null | undefined,
): ConfigLocalizationEntry | undefined {
  if (!pack?.options) return undefined;
  if (opt.optionId && pack.options[opt.optionId]) return pack.options[opt.optionId];
  if (pack.options[opt.var]) return pack.options[opt.var];
  return undefined;
}

export function resolveOptionText(
  opt: ConfigOptionEntry,
  pack: ConfigLocalizationPack | null | undefined,
  isKo: boolean,
  fallbackIndex?: number,
): ResolvedOptionText {
  const rowId = getOptionRowId(opt, fallbackIndex);
  const labelEn = opt.label || opt.var;
  const tooltipEn = opt.tooltip ?? null;
  const rawChoices = getOptionChoices(opt);

  if (!isKo) {
    return {
      rowId,
      label: labelEn,
      labelEn,
      labelSource: "en",
      tooltip: tooltipEn,
      tooltipEn,
      tooltipSource: "en",
      choices: rawChoices.map((c) => ({ ...c, labelEn: c.label })),
    };
  }

  const entry = lookupOptionLocalization(opt, pack);
  const fallbackLabel = CONFIG_OPTION_FALLBACK_KO[opt.var];
  const label = entry?.label || fallbackLabel || labelEn;
  const labelSource = entry?.label
    ? entry.labelSource || "curated"
    : fallbackLabel
      ? "curated"
      : "en";

  const tooltip = entry?.tooltip || tooltipEn;
  const tooltipSource = entry?.tooltip
    ? entry.tooltipSource || "curated"
    : tooltipEn
      ? "en"
      : "none";

  const fallbackChoiceMap = CONFIG_CHOICE_FALLBACK_KO[opt.var];
  const choices = rawChoices.map((c) => {
    const key = String(c.value);
    const koChoice =
      entry?.choices?.[key] ??
      entry?.choices?.[c.label] ??
      fallbackChoiceMap?.[key] ??
      c.label;
    return {
      ...c,
      label: koChoice,
      labelEn: c.label,
    };
  });

  return {
    rowId,
    label,
    labelEn,
    labelSource,
    tooltip,
    tooltipEn,
    tooltipSource,
    choices,
  };
}

// 옵션 단위 힌트 반환 (원시값은 보존하고 읽기 쉬운 보조 단위만 표기)
export function getOptionUnitHint(
  opt: ConfigOptionEntry,
  effectiveValue: unknown,
  placeholder: unknown,
  game: GameId,
  isKo: boolean,
): string | null {
  if (opt.var === "enemyDistance" && game === "poe2") {
    const raw =
      typeof effectiveValue === "number"
        ? effectiveValue
        : typeof placeholder === "number"
          ? placeholder
          : null;
    if (raw !== null && Number.isFinite(raw)) {
      return `= ${(raw / 10).toFixed(1)}m`;
    }
    return isKo ? "10 = 1m" : "10 = 1m";
  }
  const lowerVar = opt.var.toLowerCase();
  const lowerLabel = (opt.label || "").toLowerCase();
  if (
    lowerVar.includes("resist") ||
    lowerLabel.includes("%") ||
    lowerLabel.includes("chance") ||
    lowerLabel.includes("effect of")
  ) {
    return "%";
  }
  return null;
}

export function formatConfigValueDisplay(
  opt: ConfigOptionEntry | undefined,
  val: unknown,
  pack: ConfigLocalizationPack | null | undefined,
  isKo: boolean,
  game: GameId,
): string {
  if (val === true) return isKo ? "켜짐" : "On";
  if (val === false) return isKo ? "꺼짐" : "Off";
  if (val === null || val === undefined) return isKo ? "기본값" : "Default";
  if (opt) {
    const resolved = resolveOptionText(opt, pack, isKo);
    if (resolved.choices.length > 0) {
      const matched = resolved.choices.find((c) => String(c.value) === String(val));
      if (matched) return matched.label;
    }
    if (opt.var === "enemyDistance" && game === "poe2" && typeof val === "number") {
      return `${val} (${(val / 10).toFixed(1)}m)`;
    }
  }
  return String(val);
}

export function getTranslationSourceLabel(source: string, isKo: boolean): string {
  switch (source) {
    case "curated":
      return isKo ? "검수 번역" : "Curated";
    case "official":
    case "template":
      return isKo ? "공식 사전" : "Official";
    case "mt":
      return isKo ? "임시 번역" : "Auto-TL";
    default:
      return isKo ? "영문 원문" : "EN";
  }
}
