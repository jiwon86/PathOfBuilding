// 빌드 추천 대시보드(방향성 제안·사유·진행 로그·슬롯명·가상 희귀 아이템) 한국어 번역 및 파싱 유틸리티

import type {
  EquipmentChangeItem,
  GameId,
  RecommendDirection,
  RecommendDirectionEvidence,
} from "./types";
import {
  translateFindingMessage,
  translatePobWarning,
  translateSlotName,
  type ValidationTranslateHelpers,
} from "./validationI18n";

export interface RecommendTranslateHelpers extends ValidationTranslateHelpers {
  translateNodeName: (game: GameId, name: string) => { text: string };
}

const DAMAGE_METRIC_KO: Record<string, string> = {
  CombinedDPS: "합산 DPS",
  FullDPS: "전체 DPS",
  TotalDPS: "총 DPS",
  AverageDamage: "평균 피해",
  TotalDotDPS: "지속 피해 DPS",
  TotalDot: "총 지속 피해",
  BleedDPS: "출혈 DPS",
  IgniteDPS: "점화 DPS",
  PoisonDPS: "중독 DPS",
  WithImpaleDPS: "꿰뚫기 포함 DPS",
  WithBleedDPS: "출혈 포함 DPS",
  WithIgniteDPS: "점화 포함 DPS",
  WithPoisonDPS: "중독 포함 DPS",
  WithDotDPS: "지속 피해 포함 DPS",
  TotalEHP: "EHP(유효체력)",
};

const ELEMENT_KO: Record<string, string> = {
  physical: "물리",
  fire: "화염",
  cold: "냉기",
  lightning: "번개",
  chaos: "카오스",
};

const RESOURCE_KO: Record<string, string> = {
  mana: "마나",
  life: "생명력",
  "energy shield": "에너지 보호막",
};

const PROBE_METRIC_KO: Record<string, string> = {
  damage: "주력 피해",
  "physical maximum hit": "물리 최대 허용 피해",
  "effective hit pool": "EHP(유효체력)",
  "mana recovery margin": "마나 회복 여유",
};

const BASIS_KO: Record<string, string> = {
  asConfigured: "현재 설정",
  afterBeingHit: "피격 직후",
  flasksNotInUse: "플라스크 미사용",
};

const SEARCH_PART_KO: Record<string, string> = {
  supports: "보조 젬",
  gear: "장비",
  flasks: "플라스크",
  jewels: "주얼",
  tree: "패시브 트리",
  Mageblood: "마법사의 피",
};

const UNIT_KO: Record<string, string> = {
  damage: "피해",
  "mana/s": "마나/초",
  "life/s": "생명력/초",
  "energy shield/s": "보호막/초",
  "damage/s": "피해/초",
  Spirit: "정신력",
};

// 방향성 제안에 포함될 수 있는 검증 규칙 목록 (directions.py의 _findings 규칙과 일치)
const DIRECTION_FINDING_RULES = [
  "skill",
  "support-family",
  "lineage-limit",
  "gem-level",
  "resistances-without-flasks",
  "first-hit",
  "chaos-flask-uptime",
  "upkeep",
  "degeneration",
  "spirit",
] as const;

// PoB 민감도 시험(probe) 문구 중 게임 공식 번역 사전에 없을 수 있는 합성 표현 보강
const PROBE_LINE_KO: Record<string, string> = {
  "100% increased Damage": "피해 100% 증가",
  "20% more Damage": "피해 20% 증폭",
  "20% increased Attack and Cast Speed": "공격 및 시전 속도 20% 증가",
  "100% increased Critical Strike Chance": "치명타 확률 100% 증가",
  "+30% to Critical Strike Multiplier": "치명타 피해 배율 +30%",
  "100% increased Critical Hit Chance": "치명타 명중 확률 100% 증가",
  "30% increased Critical Damage Bonus": "치명타 피해 보너스 30% 증가",
  "Damage Penetrates 15% Elemental Resistances": "피해가 원소 저항 15% 관통",
  "+2 to Level of all Skill Gems": "모든 스킬 젬 레벨 +2",
  "+2 to Level of all Skills": "모든 스킬 레벨 +2",
  "+500 to Accuracy Rating": "명중 +500",
  "+500 to maximum Life": "최대 생명력 +500",
  "30% increased maximum Life": "최대 생명력 30% 증가",
  "+500 to maximum Energy Shield": "최대 에너지 보호막 +500",
  "30% increased maximum Energy Shield": "최대 에너지 보호막 30% 증가",
  "+3000 to Armour": "방어도 +3000",
  "+3000 to Evasion Rating": "회피 +3000",
  "+20% chance to Suppress Spell Damage": "주문 피해 억제 확률 +20%",
  "+500 to Deflection Rating": "편향 수치 +500",
  "+20 to Spirit": "정신력 +20",
  "+5% to all maximum Elemental Resistances": "모든 최대 원소 저항 +5%",
  "Regenerate 50 Mana per second": "초당 마나 50 재생",
  "Minions deal 100% increased Damage": "소환수 피해 100% 증가",
  "Minions deal 20% more Damage": "소환수 피해 20% 증폭",
  "Minions have 20% increased Attack and Cast Speed": "소환수 공격 및 시전 속도 20% 증가",
  "Minions have 100% increased Critical Strike Chance": "소환수 치명타 확률 100% 증가",
  "Minions have +30% to Critical Strike Multiplier": "소환수 치명타 피해 배율 +30%",
  "Minions have 100% increased Critical Hit Chance": "소환수 치명타 명중 확률 100% 증가",
  "Minions have 30% increased Critical Damage Bonus": "소환수 치명타 피해 보너스 30% 증가",
  "Minions Penetrate 15% Elemental Resistances": "소환수가 원소 저항 15% 관통",
  "Minions have +500 to Accuracy Rating": "소환수 명중 +500",
};

export function translateDamageMetric(metric: string, isKo: boolean): string {
  if (!isKo) return metric;
  return DAMAGE_METRIC_KO[metric] ?? metric;
}

export function translateRecommendSlot(slot: string, isKo: boolean): string {
  if (!isKo) return slot;
  return translateSlotName(slot);
}

function translateProbeMod(line: string, helpers: RecommendTranslateHelpers): string {
  const trimmed = line.trim();
  if (PROBE_LINE_KO[trimmed]) return PROBE_LINE_KO[trimmed];
  return helpers.translateStatLine(helpers.game, trimmed).text;
}

function translateResourceList(raw: string): string {
  return raw
    .split(/\s+and\s+|,\s*/i)
    .map((part) => {
      const key = part.trim().toLowerCase();
      return RESOURCE_KO[key] ?? part.trim();
    })
    .join("·");
}

function translateCoreEntity(name: string, helpers: RecommendTranslateHelpers): string {
  const trimmed = name.trim();
  const asNode = helpers.translateNodeName(helpers.game, trimmed).text;
  if (asNode !== trimmed) return asNode;
  const asGem = helpers.translateGem(helpers.game, trimmed).text;
  if (asGem !== trimmed) return asGem;
  return helpers.translateItemName(helpers.game, trimmed).text;
}

function translateKnownFindingMessage(
  msg: string,
  helpers: RecommendTranslateHelpers,
): string | null {
  for (const rule of DIRECTION_FINDING_RULES) {
    const translated = translateFindingMessage({ weight: "caution", rule, message: msg }, helpers);
    if (translated !== msg) return translated;
  }
  const attrMatch = msg.match(
    /^(Strength|Dexterity|Intelligence|Omniscience) falls ([0-9.]+) short of the equipped requirements$/i,
  );
  if (attrMatch) {
    const attrMap: Record<string, string> = {
      strength: "힘",
      dexterity: "민첩",
      intelligence: "지능",
      omniscience: "전지",
    };
    const attrKo = attrMap[attrMatch[1].toLowerCase()] ?? attrMatch[1];
    return `장착 요구치 대비 ${attrKo}이(가) ${attrMatch[2]} 부족합니다.`;
  }
  return null;
}

function translateDirectionTitle(title: string): string {
  switch (title) {
    case "Increase main-skill damage":
      return "주력 스킬 피해 강화";
    case "Improve survivability":
      return "생존력 · 방어 보강";
    case "Sustain skills and reservations":
      return "스킬 자원 · 유지력 보강";
    case "Target focused upgrades":
      return "효율 집중 업그레이드";
    default:
      return title;
  }
}

function translateDirectionBasis(basis: string): string {
  const dmgMatch = basis.match(
    /^Configured ([A-Za-z0-9_]+)\. Each probe adds one modifier to the original build\.$/,
  );
  if (dmgMatch) {
    const metricKo = DAMAGE_METRIC_KO[dmgMatch[1]] ?? dmgMatch[1];
    return `현재 설정 기준 주력 지표(${metricKo}). 각 시험 수치는 원본 빌드에 단일 옵션을 추가했을 때의 변화량입니다.`;
  }
  if (basis === "Configured hit and resistance measurements. Probes measure a single added modifier.") {
    return "현재 설정 기준 최대 허용 피해·저항 측정치입니다. 시험 수치는 원본 빌드에 단일 옵션을 추가한 결과입니다.";
  }
  if (
    basis ===
    "Configured skill spending, recovery and reservation. Recovery probes apply one added modifier."
  ) {
    return "현재 설정 기준 스킬 자원 소모·회복·점유 측정치입니다. 시험 수치는 단일 옵션을 추가한 결과입니다.";
  }
  if (basis === "Priorities come from slot and passive comparisons on the configured build.") {
    return "현재 설정 빌드의 장비 슬롯·패시브 분기별 실측 기여도를 비교해 우선순위를 도출했습니다.";
  }
  return basis;
}

function translateDirectionTarget(target: string, helpers: RecommendTranslateHelpers): string {
  const msg = target.trim();

  // 1) 화력 방향성
  let m = msg.match(/^Compare main-skill upgrade options that add (.+)\.$/);
  if (m) {
    return `'${translateProbeMod(m[1], helpers)}' 옵션을 보강하는 주력 스킬 업그레이드안을 비교해 보세요.`;
  }
  if (msg === "Review compatible supports and gem levels for the selected main skill.") {
    return "선택된 주력 스킬에 호환되는 보조 젬과 젬 레벨을 점검해 보세요.";
  }

  // 2) 생존 방향성
  m = msg.match(
    /^Raise the (physical|fire|cold|lightning|chaos) maximum hit, the lowest finite value measured\.$/i,
  );
  if (m) {
    const ele = ELEMENT_KO[m[1].toLowerCase()] ?? m[1];
    return `실측 최대 허용 피해 중 가장 낮은 ${ele} 최대 허용 피해를 우선 보강하세요.`;
  }
  m = msg.match(
    /^Raise (fire|cold|lightning|chaos) resistance( against damage over time)? toward (\d+)%\.$/i,
  );
  if (m) {
    const ele = ELEMENT_KO[m[1].toLowerCase()] ?? m[1];
    const dot = m[2] ? "(지속 피해 기준)" : "";
    return `${ele} 저항${dot}을 상한(${m[3]}%)까지 보강하세요.`;
  }
  if (
    msg ===
    "Compare defensive passive and equipment changes by effective hit pool and maximum hit."
  ) {
    return "EHP(유효체력)와 최대 허용 피해 기준으로 방어 패시브·장비 교체를 비교해 보세요.";
  }

  // 3) 유지력 방향성
  if (msg === "Preserve Spirit for the existing persistent skills when comparing changes.") {
    return "변경안 비교 시 기존 지속 스킬 유지에 필요한 정신력(Spirit)을 확보하세요.";
  }
  if (msg === "Compare regeneration and leech after the build's self-damage.") {
    return "빌드의 자해 지속피해를 감안해 재생·흡수 회복력을 비교해 보세요.";
  }
  m = msg.match(/^Compare recovery and skill cost for (.+) before increasing skill speed\.$/);
  if (m) {
    return `공격·시전 속도를 높이기 전에 ${translateResourceList(m[1])} 회복량과 스킬 소모량을 먼저 점검하세요.`;
  }

  // 4) 효율 방향성
  m = msg.match(/^Compare options for the open (.+) slot\.$/);
  if (m) {
    return `비어 있는 ${translateSlotName(m[1])} 슬롯에 장착할 장비를 비교해 보세요.`;
  }
  m = msg.match(/^Review (.+) replacements using its measured contribution over the plain base\.$/);
  if (m) {
    return `일반 베이스 대비 실측 기여도를 바탕으로 ${translateSlotName(m[1])} 교체안을 검토해 보세요.`;
  }
  m = msg.match(/^Review the (.+) branch using its measured loss per refund point\.$/);
  if (m) {
    const branchKo = helpers.translateNodeName(helpers.game, m[1].trim()).text;
    return `포인트당 손실률을 기준으로 '${branchKo}' 패시브 분기 정리를 검토해 보세요.`;
  }
  m = msg.match(/^Keep the core equipment in (.+)\.$/);
  if (m) {
    const slots = m[1]
      .split(",")
      .map((s) => translateSlotName(s))
      .join(", ");
    return `핵심 장비 슬롯(${slots})은 유지하는 것이 좋습니다.`;
  }
  m = msg.match(/^Keep core choices such as (.+)\.$/);
  if (m) {
    const items = m[1]
      .split(",")
      .map((item) => translateCoreEntity(item, helpers))
      .join(", ");
    return `${items} 등 핵심 구성을 유지하는 것이 좋습니다.`;
  }
  if (msg === "Keep the current core and measure a small set of legal replacements.") {
    return "현재 핵심 구성을 유지한 채 소수의 유효한 교체안만 집중 비교해 보세요.";
  }

  // 5) 검증 Finding 원문이 그대로 들어온 경우
  const findingKo = translateKnownFindingMessage(msg, helpers);
  if (findingKo) return findingKo;

  return msg;
}

function translateDirectionEvidence(
  ev: RecommendDirectionEvidence,
  helpers: RecommendTranslateHelpers,
): RecommendDirectionEvidence {
  const unitKo = UNIT_KO[ev.unit] ?? ev.unit;
  const label = ev.label.trim();

  // 프로브(가상 시험) 항목: "<mod line> (<metric>)"
  let m = label.match(
    /^(.+) \((damage|physical maximum hit|effective hit pool|mana recovery margin)\)$/,
  );
  if (m) {
    const modKo = translateProbeMod(m[1], helpers);
    const metricKo = PROBE_METRIC_KO[m[2]] ?? m[2];
    return { ...ev, label: `${modKo} (${metricKo})`, unit: unitKo };
  }

  // 주력 피해 지표명
  if (DAMAGE_METRIC_KO[label]) {
    return { ...ev, label: DAMAGE_METRIC_KO[label], unit: unitKo };
  }
  if (label === "Effective hit pool") {
    return { ...ev, label: "EHP(유효체력)", unit: unitKo };
  }
  if (label === "Mana recovery minus skill cost") {
    return { ...ev, label: "마나 회복 − 스킬 소모 여유", unit: unitKo };
  }
  if (label === "Unreserved Spirit") {
    return { ...ev, label: "미점유 정신력", unit: unitKo };
  }
  if (label === "Self-damage") {
    return { ...ev, label: "자해 지속피해", unit: unitKo };
  }

  m = label.match(/^(Physical|Fire|Cold|Lightning|Chaos) maximum hit$/i);
  if (m) {
    const ele = ELEMENT_KO[m[1].toLowerCase()] ?? m[1];
    return { ...ev, label: `${ele} 최대 허용 피해`, unit: unitKo };
  }

  m = label.match(/^(Fire|Cold|Lightning|Chaos) resistance( against damage over time)?$/i);
  if (m) {
    const ele = ELEMENT_KO[m[1].toLowerCase()] ?? m[1];
    const dot = m[2] ? " (지속 피해)" : "";
    return { ...ev, label: `${ele} 저항${dot}`, unit: unitKo };
  }

  m = label.match(/^(Mana|Life|Energy shield) skill cost$/i);
  if (m) {
    const res = RESOURCE_KO[m[1].toLowerCase()] ?? m[1];
    return { ...ev, label: `${res} 스킬 소모`, unit: unitKo };
  }

  m = label.match(/^(.+) contribution over the plain base$/);
  if (m) {
    return {
      ...ev,
      label: `${translateSlotName(m[1])} 기여도 (기본 베이스 대비)`,
      unit: unitKo,
    };
  }

  m = label.match(/^(.+) loss per refunded point$/);
  if (m) {
    const branchKo = helpers.translateNodeName(helpers.game, m[1].trim()).text;
    return { ...ev, label: `'${branchKo}' 포인트당 손실`, unit: unitKo };
  }

  return { ...ev, unit: unitKo };
}

export function translateRecommendDirection(
  dir: RecommendDirection,
  helpers: RecommendTranslateHelpers,
  isKo: boolean,
): RecommendDirection {
  if (!isKo) return dir;
  return {
    ...dir,
    title: translateDirectionTitle(dir.title),
    basis: translateDirectionBasis(dir.basis),
    targets: dir.targets.map((t) => translateDirectionTarget(t, helpers)),
    evidence: dir.evidence.map((ev) => translateDirectionEvidence(ev, helpers)),
  };
}

export function translateRecommendReason(
  reason: string,
  helpers: RecommendTranslateHelpers,
  isKo: boolean,
): string {
  if (!isKo) return reason;
  const text = reason.trim();
  if (text === "The candidate did not exceed the starting fitness.") {
    return "현재 탐색 범위에서 원본 빌드보다 종합 효율이 높은 개선안을 찾지 못해 원본을 유지했습니다.";
  }
  if (text === "The candidate changed or disabled the selected main skill.") {
    return "후보안이 선택된 주력 스킬을 변경하거나 비활성화해 원본을 유지했습니다.";
  }
  if (text === "The candidate lost the imported build's permanent 100% elemental ailment avoidance.") {
    return "후보안이 원본 빌드의 상시 원소 상태이상 면역(100%)을 잃어 원본을 유지했습니다.";
  }
  let m = text.match(/^The candidate lost active granted skills:\s*(.+)\.$/);
  if (m) {
    const skills = m[1]
      .split(",")
      .map((s) => helpers.translateGem(helpers.game, s.trim()).text)
      .join(", ");
    return `후보안에서 기존 활성 부여 스킬(${skills})이 사라져 원본을 유지했습니다.`;
  }
  m = text.match(/^The candidate introduced PoB warnings:\s*(.+)$/);
  if (m) {
    const warnings = m[1]
      .split("|")
      .map((w) => translatePobWarning(w.trim(), helpers))
      .join(" / ");
    return `후보안에서 새로운 PoB 경고가 발생해 원본을 유지했습니다: ${warnings}`;
  }
  m = text.match(/^The candidate introduced validation errors:\s*(.+)$/);
  if (m) {
    const errs = m[1]
      .split("|")
      .map((e) => translateKnownFindingMessage(e.trim(), helpers) ?? e.trim())
      .join(" / ");
    return `후보안에서 새로운 검증 오류가 발생해 원본을 유지했습니다: ${errs}`;
  }
  m = text.match(
    /^The (Fire|Cold|Lightning|Chaos) maximum hit fell on the (asConfigured|afterBeingHit|flasksNotInUse) basis\.$/i,
  );
  if (m) {
    const ele = ELEMENT_KO[m[1].toLowerCase()] ?? m[1];
    const basis = BASIS_KO[m[2]] ?? m[2];
    return `${basis} 기준에서 ${ele} 최대 허용 피해가 하락해 원본을 유지했습니다.`;
  }
  m = text.match(
    /^The candidate lost the enemy's (Fire|Cold|Lightning|Chaos) resistance penalty on the (asConfigured|afterBeingHit|flasksNotInUse) basis\.$/i,
  );
  if (m) {
    const ele = ELEMENT_KO[m[1].toLowerCase()] ?? m[1];
    const basis = BASIS_KO[m[2]] ?? m[2];
    return `${basis} 기준에서 적 ${ele} 저항 감소 효과가 줄어 원본을 유지했습니다.`;
  }
  return text;
}

export function translateRecommendProgress(
  rawMsg: string,
  helpers: RecommendTranslateHelpers,
  isKo: boolean,
): string {
  const msg = rawMsg.trim();
  if (!isKo) {
    return msg
      .replace(
        /^(POE[12]) 전용 엔진에서 추천안 실측을 시작합니다\.\.\.$/,
        "Starting measured build recommendation in the dedicated $1 engine...",
      )
      .replace(
        /^(POE[12]) 전용 엔진에서 안정형·균형형·엔드게임형 추천안 실측을 시작합니다\.\.\.$/,
        "Starting Safe, Balanced, and Endgame evaluations in the dedicated $1 engine...",
      )
      .replace(/^최적화 워커 대기 중\.\.\.$/, "Waiting for an optimization worker...");
  }

  if (msg === "Starting from the original build") {
    return "원본 빌드 기준으로 실측 탐색을 시작합니다...";
  }
  if (msg === "Validated upgrade") {
    return "개선안 실측 검증 완료";
  }
  if (msg === "Original retained") {
    return "원본 빌드 유지 (현재 조건에서 더 나은 대안 없음)";
  }

  let m = msg.match(/^round (\d+): retained the previous round to sustain its auxiliary skills$/);
  if (m) {
    return `라운드 ${m[1]}: 보조 스킬 유지력을 지키기 위해 이전 라운드 결과를 유지했습니다`;
  }

  m = msg.match(
    /^round (\d+):\s*(supports|gear|flasks|jewels|tree|Mageblood)\s+fitness\s+([0-9.eE+-]+)\s*->\s*([0-9.eE+-]+)$/,
  );
  if (m) {
    const part = SEARCH_PART_KO[m[2]] ?? m[2];
    return `라운드 ${m[1]} · ${part}: 적합도 ${m[3]} → ${m[4]}`;
  }

  m = msg.match(/^round (\d+):\s*cluster\s+([^,]+),\s*(.+),\s*fitness\s+([0-9.eE+-]+)$/);
  if (m) {
    const slot = translateSlotName(m[2]);
    const alloc = m[3].replace(
      /^(\d+) small passives allocated on a (\d+)-passive jewel$/,
      "$2패시브 군 주얼에 소형 패시브 $1개 할당",
    );
    return `라운드 ${m[1]} · 스킬 군 주얼 (${slot}): ${alloc} (적합도 ${m[4]})`;
  }

  m = msg.match(/^round (\d+):\s*skills\s+(.+?)\s*\(([^)]+)\),\s*fitness\s+([0-9.eE+-]+)$/);
  if (m) {
    const gem = helpers.translateGem(helpers.game, m[2].trim()).text;
    const slot = translateSlotName(m[3]);
    return `라운드 ${m[1]} · 보조 스킬 ${gem} (${slot}, 적합도 ${m[4]})`;
  }

  m = msg.match(
    /^round (\d+):\s*(gear|flasks|jewels)\s+([^:]+):\s*allocated\s+(.+),\s*fitness\s+([0-9.eE+-]+)$/,
  );
  if (m) {
    const part = SEARCH_PART_KO[m[2]] ?? m[2];
    const slot = translateSlotName(m[3]);
    const notable = helpers.translateNodeName(helpers.game, m[4].trim()).text;
    return `라운드 ${m[1]} · ${part} · ${slot}: 성유 '${notable}' 적용 (적합도 ${m[5]})`;
  }

  m = msg.match(
    /^round (\d+):\s*gear\s+Weapon pair:\s*(.+?)\s*\/\s*(.+?),\s*fitness\s+([0-9.eE+-]+)$/,
  );
  if (m) {
    const left = translateProgressItemLabel(m[2].trim(), helpers);
    const right =
      m[3].trim() === "(empty)" ? "(비어 있음)" : translateProgressItemLabel(m[3].trim(), helpers);
    return `라운드 ${m[1]} · 장비 · 무기 조합: ${left} / ${right} (적합도 ${m[4]})`;
  }

  m = msg.match(
    /^round (\d+):\s*(gear|flasks|jewels)\s+([^:]+):\s*(.+?),\s*fitness\s+([0-9.eE+-]+)$/,
  );
  if (m) {
    const part = SEARCH_PART_KO[m[2]] ?? m[2];
    const slot = translateSlotName(m[3]);
    const item = translateProgressItemLabel(m[4].trim(), helpers);
    return `라운드 ${m[1]} · ${part} · ${slot}: ${item} (적합도 ${m[5]})`;
  }

  m = msg.match(/^round (\d+):\s*tree\s+(\d+)\/(\d+)\s+passives,\s*fitness\s+([0-9.eE+-]+)$/);
  if (m) {
    return `라운드 ${m[1]} · 패시브 트리: ${m[2]}/${m[3]} 포인트 배분 (적합도 ${m[4]})`;
  }

  m = msg.match(/^round (\d+):\s*tree\s+trying without\s+(.+?)\s*\((\d+)\s+passives\)$/);
  if (m) {
    const branch = helpers.translateNodeName(helpers.game, m[2].trim()).text;
    return `라운드 ${m[1]} · 패시브 트리: '${branch}' 분기(${m[3]}pt) 회수 테스트 중`;
  }

  // 마지막 완료 로그에 후보 거절 사유(reason)가 들어온 경우 번역
  const reasonKo = translateRecommendReason(msg, helpers, true);
  if (reasonKo !== msg) return reasonKo;

  return msg;
}

function translateProgressItemLabel(label: string, helpers: RecommendTranslateHelpers): string {
  const cleaned = label.replace(/^New Item,\s*/i, "").trim();
  const translated = helpers.translateItemName(helpers.game, cleaned).text;
  return label.startsWith("New Item,") ? `목표 희귀 · ${translated}` : translated;
}

// ---------------------------------------------------------------------------
// 추천 장비 변경 항목(가상 크래프팅 희귀/마법 아이템) 파싱 및 표시 보조
// ---------------------------------------------------------------------------

export interface ParsedRecommendItem {
  displayName: string;
  rarity: "RARE" | "MAGIC" | "UNIQUE" | "NORMAL" | null;
  isSyntheticRare: boolean;
  isSyntheticMagic: boolean;
  itemLevel: number | null;
  implicits: string[];
  explicits: string[];
}

const RAW_META_STOP_LINES = new Set(["Corrupted", "Mirrored", "Split", "Unidentified"]);

function formatModLine(rawLine: string, helpers: RecommendTranslateHelpers, isKo: boolean): string {
  const isCrafted = /\{crafted\}/i.test(rawLine);
  const isEldritch = /\{(exarch|eater|searing|eater_of_worlds)\}/i.test(rawLine);
  const isRune = /\{rune\}/i.test(rawLine);
  const isFractured = /\{fractured\}/i.test(rawLine);
  const cleaned = rawLine.replace(/\{[^}]*\}/g, "").trim();
  if (!cleaned) return "";
  const text = isKo ? helpers.translateStatLine(helpers.game, cleaned).text : cleaned;
  const prefix = isCrafted
    ? isKo
      ? "[작업대] "
      : "[Crafted] "
    : isEldritch
      ? isKo
        ? "[엘드리치] "
        : "[Eldritch] "
      : isRune
        ? isKo
          ? "[룬] "
          : "[Rune] "
        : isFractured
          ? isKo
            ? "[분열] "
            : "[Fractured] "
          : "";
  return `${prefix}${text}`;
}

export function parseRecommendEquipmentItem(
  item: EquipmentChangeItem["after"],
  slot: string,
  helpers: RecommendTranslateHelpers,
  isKo: boolean,
): ParsedRecommendItem {
  if (!item) {
    return {
      displayName: isKo ? "(비어 있음)" : "(Empty)",
      rarity: null,
      isSyntheticRare: false,
      isSyntheticMagic: false,
      itemLevel: null,
      implicits: [],
      explicits: [],
    };
  }

  const rawLines = (item.raw ?? "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);

  let rarity: ParsedRecommendItem["rarity"] = null;
  let itemLevel: number | null = null;
  let rawTitle: string | null = null;
  let rawBase: string | null = null;
  let hasCraftedFlag = false;
  let implicitsIdx = -1;
  let implicitCount = 0;

  for (let i = 0; i < rawLines.length; i += 1) {
    const line = rawLines[i];
    if (i === 0) {
      const rm = line.match(/^Rarity:\s*(RARE|MAGIC|UNIQUE|RELIC|NORMAL)$/i);
      if (rm) {
        const val = rm[1].toUpperCase();
        rarity = val === "RELIC" ? "UNIQUE" : (val as ParsedRecommendItem["rarity"]);
        if (rarity === "RARE" || rarity === "UNIQUE") {
          rawTitle = rawLines[1] ?? null;
          rawBase = rawLines[2] ?? null;
        } else {
          rawBase = rawLines[1] ?? null;
        }
      }
    }
    const ilvlMatch = line.match(/^Item Level:\s*(\d+)$/i);
    if (ilvlMatch) itemLevel = Number(ilvlMatch[1]);
    if (/^Crafted:\s*true$/i.test(line)) hasCraftedFlag = true;
    const impMatch = line.match(/^Implicits:\s*(\d+)$/i);
    if (impMatch) {
      implicitsIdx = i;
      implicitCount = Number(impMatch[1]);
      break;
    }
  }

  const implicits: string[] = [];
  const explicits: string[] = [];
  if (implicitsIdx >= 0) {
    const modStart = implicitsIdx + 1;
    for (let i = modStart; i < rawLines.length; i += 1) {
      const line = rawLines[i];
      if (RAW_META_STOP_LINES.has(line)) continue;
      const formatted = formatModLine(line, helpers, isKo);
      if (!formatted) continue;
      if (i < modStart + implicitCount) {
        implicits.push(formatted);
      } else {
        explicits.push(formatted);
      }
    }
  }

  const rawName = item.title || item.name || item.baseName || "";
  const isNewItemName =
    rawTitle === "New Item" || /^New Item,\s*/i.test(rawName) || rawName === "New Item";
  const isSyntheticRare = rarity === "RARE" && (isNewItemName || hasCraftedFlag);
  const isFlaskOrCharmSlot = /^(Flask|Charm)\s+\d+$/i.test(slot);
  const isSyntheticMagic = rarity === "MAGIC" && isFlaskOrCharmSlot && (hasCraftedFlag || explicits.length > 0);

  let displayName: string;
  if (isSyntheticRare) {
    const baseSource =
      rawBase || item.baseName || rawName.replace(/^New Item,\s*/i, "").trim() || rawName;
    displayName = isKo
      ? helpers.translateItemName(helpers.game, baseSource).text
      : baseSource;
  } else if (rarity === "RARE" && rawTitle && rawBase && isKo) {
    const baseKo = helpers.translateItemName(helpers.game, rawBase).text;
    displayName = baseKo !== rawBase ? `${rawTitle} (${baseKo})` : `${rawTitle}, ${rawBase}`;
  } else {
    const baseSource = rawName || rawBase || (isKo ? "(아이템)" : "(Item)");
    displayName = isKo
      ? helpers.translateItemName(helpers.game, baseSource).text
      : baseSource;
  }

  return {
    displayName,
    rarity,
    isSyntheticRare,
    isSyntheticMagic,
    itemLevel,
    implicits,
    explicits,
  };
}
