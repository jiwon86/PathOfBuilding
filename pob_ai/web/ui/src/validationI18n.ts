// PoB 엔진 차단 경고 및 빌드 정직성 검증(오류·주의·참고) 22종 규칙의 공식 한국어 번역 유틸리티

import type { Finding, GameId } from "./types";

export interface ValidationTranslateHelpers {
  game: GameId;
  translateGem: (game: GameId, name: string) => { text: string };
  translateItemName: (game: GameId, name: string) => { text: string };
  translateStatLine: (game: GameId, line: string) => { text: string };
}

const WEIGHT_KO: Record<string, string> = {
  error: "오류",
  caution: "주의",
  note: "참고",
};

const RULE_KO: Record<string, string> = {
  skill: "주력 스킬",
  points: "포인트 상한",
  spirit: "정신력 점유",
  "lineage-limit": "혈통 상한",
  "granted-skill": "부여 스킬",
  "gem-level": "젬 레벨",
  attributes: "능력치 요구",
  "pob-warning": "PoB 경고",
  degeneration: "자해 지속피해",
  "chaos-flask-uptime": "카오스 플라스크",
  upkeep: "자원 유지력",
  "support-family": "보조 계통",
  charms: "참(Charm)",
  resistances: "원소 저항",
  "resistances-without-flasks": "플라스크 미사용 저항",
  "first-hit": "피격 전 EHP",
  "limits-off": "제한 해제 설정",
  "custom-mods": "사용자 추가 모드",
  "empty-slots": "빈 장비 슬롯",
  flasks: "플라스크",
  assumptions: "전투 가정",
  unmodelled: "미반영 옵션",
};

const SLOT_KO: Record<string, string> = {
  "Weapon 1": "주무기",
  "Weapon 2": "보조무기",
  "Weapon 1 Swap": "주무기 II",
  "Weapon 2 Swap": "보조무기 II",
  "Weapon 1 Set 3": "주무기 III",
  "Weapon 2 Set 3": "보조무기 III",
  Helmet: "투구",
  "Body Armour": "갑옷",
  Amulet: "목걸이",
  "Ring 1": "반지 1",
  "Ring 2": "반지 2",
  "Ring 3": "반지 3",
  Gloves: "장갑",
  Belt: "허리띠",
  Boots: "장화",
  "Flask 1": "플라스크 1",
  "Flask 2": "플라스크 2",
  "Flask 3": "플라스크 3",
  "Flask 4": "플라스크 4",
  "Flask 5": "플라스크 5",
  "Charm 1": "참 1",
  "Charm 2": "참 2",
  "Charm 3": "참 3",
  Head: "머리",
  Body: "몸통",
  Arm: "팔",
  Leg: "다리",
};

const ATTR_KO: Record<string, string> = {
  strength: "힘",
  dexterity: "민첩",
  intelligence: "지능",
  omniscience: "전지(Omniscience)",
};

const POOL_KO: Record<string, string> = {
  passive: "패시브",
  ascendancy: "전직(어센던시)",
  "secondary ascendancy": "보조 전직(혈통)",
  bloodline: "보조 전직(혈통)",
  life: "생명력",
  mana: "마나",
  spirit: "정신력",
  rage: "격노",
  "energy shield": "에너지 보호막",
  "energy shield and mana": "에너지 보호막·마나",
};

const ELE_KO: Record<string, string> = {
  fire: "화염",
  cold: "냉기",
  lightning: "번개",
  chaos: "카오스",
};

export function translateSlotName(slot: string): string {
  const trimmed = slot.trim();
  if (!trimmed) return trimmed;
  if (SLOT_KO[trimmed]) return SLOT_KO[trimmed];
  let m = trimmed.match(/^Jewel\s+(\d+)$/i);
  if (m) return `주얼 ${m[1]}`;
  m = trimmed.match(/^Abyssal Socket\s+(\d+)$/i);
  if (m) return `심연 소켓 ${m[1]}`;
  m = trimmed.match(/^(.+?)\s+Abyssal Socket\s+(\d+)$/i);
  if (m) return `${SLOT_KO[m[1].trim()] ?? m[1].trim()} 심연 소켓 ${m[2]}`;
  m = trimmed.match(/^(.+?)\s+Socket\s+(\d+)$/i);
  if (m) return `${SLOT_KO[m[1].trim()] ?? m[1].trim()} 소켓 ${m[2]}`;
  return trimmed;
}

function translateSlotList(raw: string): string {
  return raw
    .split(",")
    .map((part) => translateSlotName(part))
    .join(", ");
}

function translateSharesText(raw: string): string {
  return raw
    .replace(/\bdamage\b/g, "피해")
    .replace(/\beffective hit pool\b/g, "EHP(유효체력)")
    .replace(/\bhit pool\b/g, "EHP(유효체력)");
}

function translateResList(raw: string): string {
  return raw
    .split(",")
    .map((item) => {
      const m = item
        .trim()
        .match(/^(fire|cold|lightning|chaos)(?:\s+(-?\d+%))?( against damage over time)?$/i);
      if (!m) return item.trim();
      const ele = ELE_KO[m[1].toLowerCase()] ?? m[1];
      const pct = m[2] ? ` ${m[2]}` : "";
      const dot = m[3] ? " (지속 피해 기준)" : "";
      return `${ele}${pct}${dot}`;
    })
    .join(", ");
}

export function formatFindingBadge(
  weight: string,
  rule: string,
  isKo: boolean,
): string {
  if (!isKo) return `${weight.toUpperCase()} · ${rule}`;
  const w = WEIGHT_KO[weight.toLowerCase()] ?? weight.toUpperCase();
  const r = RULE_KO[rule] ?? rule;
  return `${w} · ${r}`;
}

// PoB1 / PoB2 네이티브 엔진 경고 문구(warnings.blocking / pob-warning) 한국어 번역
export function translatePobWarning(
  warning: string,
  helpers: ValidationTranslateHelpers,
): string {
  const { game, translateGem, translateItemName } = helpers;
  const w = warning.trim();

  // 자원 점유 초과
  if (w === "Your unreserved Life is below 1") {
    return "비점유 생명력이 1 미만입니다 (점유 스킬이 생명력을 모두 소모함).";
  }
  if (w === "Your unreserved Mana is negative") {
    return "비점유 마나가 음수입니다 (마나 점유량이 최대치를 초과함).";
  }
  if (w === "Your unreserved Spirit is negative") {
    return "비점유 정신력이 음수입니다 (정신력 점유량이 최대치를 초과함).";
  }

  // 패시브 / 전직 / 무기 세트 포인트 초과·잔여
  if (w === "You have too many passive points allocated") {
    return "할당된 패시브 포인트가 캐릭터 상한을 초과했습니다.";
  }
  if (w === "You have too many ascendancy points allocated") {
    return "할당된 전직(어센던시) 포인트가 상한을 초과했습니다.";
  }
  if (w === "You have too many secondary ascendancy points allocated") {
    return "할당된 보조 전직(혈통) 포인트가 상한을 초과했습니다.";
  }
  let m = w.match(/^You have allocated (\d+) too many weapon set (\d) passives$/);
  if (m) {
    return `무기 세트 ${m[2]} 패시브 포인트가 상한보다 ${m[1]}pt 초과 할당되었습니다.`;
  }
  m = w.match(/^You have (\d+) Weapon set (\d) passives available$/);
  if (m) {
    return `무기 세트 ${m[2]}에 추가 포인트 소모 없이 ${m[1]}pt를 더 배분할 수 있습니다.`;
  }

  m = w.match(/^(.+?) has an unknown rune base\. The item is saved but excluded from calculations\.$/);
  if (m) {
    return `${translateSlotName(m[1])} 슬롯의 룬 장비 베이스를 인식할 수 없어 아이템 원본은 저장하고 계산에서 제외했습니다.`;
  }

  // 스킬 사용 자원 부족
  m = w.match(/^You do not have enough (.+?)(%?) to use:\s*(.+)$/);
  if (m) {
    const poolKey = m[1].trim().toLowerCase();
    const poolKo = POOL_KO[poolKey] ?? m[1].trim();
    const pctMark = m[2] ? "(%)" : "";
    const skillsKo = m[3]
      .split(",")
      .map((s) => translateGem(game, s.trim()).text)
      .join(", ");
    return `${poolKo}${pctMark}이(가) 부족해 다음 스킬을 사용할 수 없습니다: ${skillsKo}`;
  }

  // 능력치 요구 미충족
  m = w.match(/^You do not meet the (Strength|Dexterity|Intelligence|Omniscience) requirement of (.+)$/);
  if (m) {
    const attrKo = ATTR_KO[m[1].toLowerCase()] ?? m[1];
    const targetRaw = m[2].trim();
    let targetKo: string;
    if (targetRaw.startsWith("your total ") && targetRaw.endsWith("support gems.")) {
      targetKo = `장착된 전체 ${attrKo} 보조 젬`;
    } else {
      const asGem = translateGem(game, targetRaw).text;
      targetKo = asGem !== targetRaw ? asGem : translateItemName(game, targetRaw).text;
    }
    return `'${targetKo}'의 ${attrKo} 요구치를 충족하지 못했습니다.`;
  }

  // 정밀한 기술 명중 부족
  if (w === "You do not have enough Accuracy for Precise Technique") {
    return "정밀한 기술(Precise Technique) 발동에 필요한 명중(최대 생명력 이상)이 부족합니다.";
  }

  // 주얼·증강(룬)·소켓·혈통·스킬 그룹 상한 초과
  m = w.match(/^You are exceeding jewel limit with the jewel (.+)$/);
  if (m) {
    const jName = translateItemName(game, m[1].trim()).text;
    return `주얼 장착 제한을 초과했습니다: ${jName}`;
  }
  m = w.match(/^You are exceeding augment limit with:\s*(.+)$/);
  if (m) {
    const aName = translateItemName(game, m[1].trim()).text;
    return `룬/증강 장착 제한을 초과했습니다: ${aName}`;
  }
  m = w.match(/^You have too many gems in your (.+?) (slot|socket group)$/);
  if (m) {
    const slotKo = SLOT_KO[m[1].trim()] ?? m[1].trim();
    return `${slotKo} ${m[2] === "slot" ? "슬롯" : "소켓 그룹"}의 허용 젬 수를 초과했습니다.`;
  }
  m = w.match(
    /^You have too many (.+?) lineage support gems allocated\. Max allowed is (\d+)\.(?:\s*Locations:\s*(.+))?$/,
  );
  if (m) {
    const gKo = translateGem(game, m[1].trim()).text;
    const loc = m[3] ? ` (위치: ${m[3]})` : "";
    return `혈통 보조 젬 '${gKo}'이(가) 상한(최대 ${m[2]}개)을 초과해 장착되었습니다.${loc}`;
  }
  m = w.match(
    /^You have too many gem groups allocated\. Max allowed is (\d+)\. You have (\d+) non-item\/non-granted gem groups allocated\.$/,
  );
  if (m) {
    return `장착된 스킬 젬 그룹이 상한을 초과했습니다 (${m[2]} / 최대 ${m[1]}개).`;
  }

  // 성유 미적용 / 특수 경고
  m = w.match(/^You have eligible items missing an anoint:\s*(.+)$/);
  if (m) {
    return `성유(인챈트)가 비어 있는 대상 장비가 있습니다: ${translateSlotList(m[1])}`;
  }
  if (
    w ===
    "You cannot pay Life costs of skills while You have Energy Shield and have Eternal Life allocated"
  ) {
    return "영원한 생명(Eternal Life)이 할당되고 에너지 보호막이 있는 상태에서는 스킬의 생명력 비용을 지불할 수 없습니다.";
  }
  if (w.startsWith("You may have too much cast speed or too little cooldown reduction")) {
    return "시전 속도가 너무 빠르거나 재사용 대기시간 회복이 부족해 빅센의 저주 교체가 정상 작동하지 않을 수 있습니다.";
  }
  if (w.startsWith("Vixen's calculation mode for Doom Blast")) {
    return "파멸 폭발(Doom Blast)의 빅센 계산 모드가 켜져 있지만 '빅센의 덫' 장갑을 장착하지 않았습니다.";
  }

  return w;
}

// pob_ai/validate/rules.py 22개 검증 규칙 Finding.message 한국어 번역
export function translateFindingMessage(
  finding: Finding,
  helpers: ValidationTranslateHelpers,
): string {
  const { game, translateGem, translateItemName, translateStatLine } = helpers;
  const msg = finding.message.trim();
  const rule = finding.rule;
  let m: RegExpMatchArray | null;

  // 1) skill
  if (rule === "skill") {
    m = msg.match(/^(.+?) cannot be used(?::\s*(.+))?$/);
    if (m) {
      const skillKo =
        m[1] === "the main skill" ? "주력 스킬" : translateGem(game, m[1]).text;
      const reason = m[2] ? ` (${m[2]})` : "";
      return `${skillKo}을(를) 사용할 수 없습니다${reason}.`;
    }
    m = msg.match(/^Path of Building shows no damage for (.+?);/);
    if (m) {
      const skillKo =
        m[1] === "the main skill" ? "주력 스킬" : translateGem(game, m[1]).text;
      return `PoB에서 '${skillKo}'의 피해량이 0으로 계산됩니다. 직접 피해를 주지 않는 스킬이거나 소환수/무기 설정이 누락되어 빌드가 정상 동작하지 않을 수 있습니다.`;
    }
  }

  // 2) points
  if (rule === "points") {
    m = msg.match(/^(\d+) (.+?) points are spent and a level (\d+) character has (\d+)$/);
    if (m) {
      const poolKo = POOL_KO[m[2].toLowerCase()] ?? m[2];
      return `레벨 ${m[3]} 캐릭터의 ${poolKo} 포인트 상한(${m[4]}pt)을 초과해 ${m[1]}pt가 할당되어 있습니다.`;
    }
  }

  // 3) spirit
  if (rule === "spirit") {
    m = msg.match(/^unreserved spirit is (-?\d+) out of (\d+) total spirit$/);
    if (m) {
      return `총 정신력 ${m[2]} 중 비점유 정신력이 ${m[1]}로 부족합니다(점유 초과).`;
    }
  }

  // 4) lineage-limit
  if (rule === "lineage-limit") {
    m = msg.match(/^(.+?) lineage support is used (\d+) times \(max allowed is (\d+)\)$/);
    if (m) {
      const gKo = translateGem(game, m[1]).text;
      return `혈통 보조 젬 '${gKo}'이(가) ${m[2]}회 장착되어 허용 상한(최대 ${m[3]}개)을 초과했습니다.`;
    }
  }

  // 5) granted-skill
  if (rule === "granted-skill") {
    m = msg.match(
      /^(.+?) in skill group (\d+) is granted only by an (.+?) and cannot be socketed manually$/,
    );
    if (m) {
      const gKo = translateGem(game, m[1]).text;
      const originKo =
        m[3] === "item" ? "아이템" : m[3] === "passive" ? "패시브 노드" : m[3];
      return `스킬 그룹 #${m[2]}의 '${gKo}'은(는) ${originKo} 부여 전용 스킬로 수동 장착할 수 없습니다.`;
    }
  }

  // 6) gem-level
  if (rule === "gem-level") {
    m = msg.match(
      /^(.+?) level (\d+) in skill group (\d+) requires character level (\d+) \(character is level (\d+)\)$/,
    );
    if (m) {
      const gKo = translateGem(game, m[1]).text;
      return `스킬 그룹 #${m[3]}의 '${gKo}' ${m[2]}레벨은 캐릭터 레벨 ${m[4]}이 필요합니다 (현재 레벨 ${m[5]}).`;
    }
  }

  // 7) attributes
  if (rule === "attributes") {
    m = msg.match(/^(\d+) (strength|dexterity|intelligence|omniscience) where the gear and gems ask for (\d+)$/i);
    if (m) {
      const attrKo = ATTR_KO[m[2].toLowerCase()] ?? m[2];
      return `${attrKo} 능력치가 부족합니다 (현재 ${m[1]} / 장비·젬 요구 ${m[3]}).`;
    }
  }

  // 8) pob-warning
  if (rule === "pob-warning") {
    const inner = msg.replace(/^Path of Building warns:\s*/i, "");
    return `PoB 경고: ${translatePobWarning(inner, helpers)}`;
  }

  // 9) chaos-flask-uptime
  if (rule === "chaos-flask-uptime") {
    m = msg.match(
      /^(.+?) has ([\d.]+)% minimum and ([\d.]+)% average boss uptime\. With (\d+) unreserved life, losing flask protection lowers the chaos maximum hit from (\d+) to (\d+)\.$/,
    );
    if (m) {
      const fKo = translateItemName(game, m[1]).text;
      return `${fKo}의 보스전 최소 유지율이 ${m[2]}%(평균 ${m[3]}%)입니다. 비점유 생명력 ${m[4]} 상태에서 플라스크 보호가 꺼지면 카오스 최대 피격 허용량이 ${m[5]} → ${m[6]}으로 급감합니다.`;
    }
  }

  // 10) upkeep
  if (rule === "upkeep") {
    m = msg.match(
      /^the skill costs (\d+) (.+?) per second and regeneration and leech return (-?\d+)( after what the build does to itself)?;/,
    );
    if (m) {
      const poolKo = POOL_KO[m[2].toLowerCase()] ?? m[2];
      const selfNote = m[4] ? "(자해 차감 후)" : "";
      return `스킬이 초당 ${poolKo} ${m[1]}을(를) 소모하지만 재생·흡수 회복량은 초당 ${m[3]}${selfNote}입니다. 부족분은 수치 외 수단(플라스크 등)으로 보충해야 합니다.`;
    }
  }

  // 11) degeneration
  if (rule === "degeneration") {
    m = msg.match(
      /^the build damages itself by (\d+) per second and loses (\d+) life per second after regeneration and leech(?:, counting what (.+?) cannot take)?$/,
    );
    if (m) {
      const extra = m[3] ? ` (${m[3].replace(/energy shield/g, "에너지 보호막").replace(/mana/g, "마나")} 고갈 초과분 포함)` : "";
      return `빌드가 스스로 초당 ${m[1]} 피해를 받으며 재생·흡수 후에도 생명력이 초당 ${m[2]}씩 감소합니다${extra}.`;
    }
    m = msg.match(
      /^the build damages itself by (\d+) per second; (.+?) loses (\d+) per second after regeneration and leech and runs dry, and life takes the rest and still gains (\d+) per second$/,
    );
    if (m) {
      const poolKo = POOL_KO[m[2].toLowerCase()] ?? m[2];
      return `자해 지속 피해(초당 ${m[1]})로 ${poolKo}이(가) 초당 ${m[3]}씩 소모되어 고갈됩니다 (남은 피해는 생명력이 흡수하며 초당 +${m[4]} 순회복 유지).`;
    }
    m = msg.match(
      /^the build damages itself by (\d+) per second; (.+?) loses (\d+) per second after regeneration and leech and runs dry; (.+?), so how much of it reaches life is not worked out \(life gains (\d+) per second without it\)$/,
    );
    if (m) {
      const poolKo = POOL_KO[m[2].toLowerCase()] ?? m[2];
      return `자해 지속 피해(초당 ${m[1]})로 ${poolKo}이(가) 초당 ${m[3]}씩 고갈됩니다 (생명력 전이량 미산출, 전이 제외 시 생명력 초당 +${m[5]}).`;
    }
  }

  // 12) resistances
  if (rule === "resistances") {
    m = msg.match(/^below (\d+)% resistance:\s*(.+)$/);
    if (m) {
      return `원소 저항이 기준치(${m[1]}%) 미만입니다: ${translateResList(m[2])}`;
    }
  }

  // 13) resistances-without-flasks
  if (rule === "resistances-without-flasks") {
    m = msg.match(
      /^at (\d+)% or more only while the flasks are up; with their in-use boxes unticked:\s*(.+)$/,
    );
    if (m) {
      return `플라스크가 켜져 있을 때만 저항 ${m[1]}% 이상입니다 (플라스크 미사용 시: ${translateResList(m[2])}).`;
    }
    m = msg.match(/^With temporary flasks off, damage reaches these low resistances:\s*(.+)$/);
    if (m) {
      return `일시 플라스크가 꺼지면 다음 낮은 저항이 피해에 그대로 노출됩니다: ${translateResList(m[1])}`;
    }
  }

  // 14) first-hit
  if (rule === "first-hit") {
    m = msg.match(/^(\d+%) of the effective hit pool holds only until the character is hit:/);
    if (m) {
      return `전체 EHP(유효체력)의 ${m[1]}가 '최근 피격되지 않음' 보너스에 의존하고 있어, 첫 타격 이후 즉시 사라집니다.`;
    }
  }

  // 15) limits-off
  if (rule === "limits-off") {
    m = msg.match(
      /^the configuration switches a limit of the game off \(([^)]+)\):\s*(.+?)(?:\. With the limit in force:\s*(.+))?$/,
    );
    if (m) {
      const optDesc: Record<string, string> = {
        ignoreItemDisablers: "게임상 비활성화되는 아이템이 계산에 포함됨",
        ignoreJewelLimits: "허용 상한을 초과한 주얼이 계산에 포함됨",
        EVBypass: "방어하지 못한 명중의 에너지 보호막 관통이 무시됨",
      };
      const desc = optDesc[m[1]] ?? m[2];
      const eff = m[3] ? ` (제한 적용 시: ${translateSharesText(m[3])})` : "";
      return `설정에서 게임 제한 규칙(${m[1]})이 꺼져 있습니다: ${desc}${eff}.`;
    }
  }

  // 16) custom-mods
  if (rule === "custom-mods") {
    m = msg.match(
      /^the numbers count (\d+) modifiers? added by hand in the configuration, which nothing the character wears, allocates or links gives:\s*(.+?)(?:\. Without (?:it|them):\s*(.+))?$/,
    );
    if (m) {
      const modsKo = m[2]
        .split(";")
        .map((s) => {
          const t = s.trim();
          const moreM = t.match(/^and (\d+) more$/);
          if (moreM) return `외 ${moreM[1]}줄`;
          return translateStatLine(game, t).text;
        })
        .join("; ");
      const eff = m[3] ? ` (제외 시: ${translateSharesText(m[3])})` : "";
      return `설정 탭에 수동 입력된 사용자 모드 ${m[1]}줄이 수치에 포함되어 있습니다: ${modsKo}${eff}`;
    }
  }

  // 17) support-family
  if (rule === "support-family") {
    m = msg.match(
      /^skill group (\d+) has multiple supports from family '([^']+)' \(([^)]+)\); PoB2 supersedes duplicates$/,
    );
    if (m) {
      const gemsKo = m[3]
        .split(",")
        .map((g) => translateGem(game, g.trim()).text)
        .join(", ");
      return `스킬 그룹 #${m[1]}에 동일 계통('${m[2]}') 보조 젬이 중복 장착되어 있습니다 (${gemsKo}). PoE2에서는 1개만 적용됩니다.`;
    }
  }

  // 18) charms
  if (rule === "charms") {
    m = msg.match(/^(\d+) charms are ticked in use, but this character's charm limit is (\d+)$/);
    if (m) {
      return `참(Charm)이 ${m[1]}개 활성화되어 있지만 캐릭터의 참 장착 상한은 ${m[2]}개입니다.`;
    }
    m = msg.match(/^active charms counted:\s*(.+)$/);
    if (m) {
      const names = m[1]
        .split(",")
        .map((c) => translateItemName(game, c.trim()).text)
        .join(", ");
      return `계산에 반영된 활성 참(Charm): ${names}`;
    }
  }

  // 19) empty-slots
  if (rule === "empty-slots") {
    m = msg.match(/^nothing is worn in:\s*(.+)$/);
    if (m) {
      return `비어 있는 장비 슬롯이 있습니다: ${translateSlotList(m[1])}`;
    }
  }

  // 20) flasks
  if (rule === "flasks") {
    if (msg === "no life or mana flask is equipped") {
      return "생명력 또는 마나 플라스크가 장착되어 있지 않습니다.";
    }
    if (msg.startsWith("no flask is in use")) {
      return "현재 활성(사용 중)으로 체크된 플라스크가 없습니다.";
    }
    if (msg.startsWith("the build has no flasks")) {
      return "장착된 플라스크가 없습니다 (일반적으로 캐릭터 화력·방어의 상당 부분은 플라스크에서 보강됩니다).";
    }
    const shareM = msg.match(/^with the in-use boxes of the flasks unticked:\s*([^.]+)\.\s*/);
    const listM = msg.match(/The numbers count these as up:\s*([^.]+)/);
    const mageblood = msg.includes("Mageblood is worn");
    if (listM) {
      const shareStr = shareM ? `플라스크 미사용 시 ${translateSharesText(shareM[1])} · ` : "";
      const mbStr = mageblood ? " (마법사의 피 착용으로 마법 유틸리티 플라스크 상시 유지)" : "";
      return `${shareStr}현재 계산에 반영된 플라스크: ${listM[1].trim()}${mbStr}`;
    }
  }

  // 21) assumptions
  if (rule === "assumptions") {
    m = msg.match(
      /^on the basis builds are compared on \(([^)]+)\):\s*([^.]+)\.(?:\s*What the numbers owe most to:\s*(.+))?$/,
    );
    if (m) {
      const sharesKo = translateSharesText(m[2]);
      const owed = m[3] ? ` · 주요 영향 설정: ${translateSharesText(m[3])}` : "";
      const condKo = m[1]
        .replace(/nothing assumed in the configuration/gi, "전투 설정 가정 제외")
        .replace(/no custom modifiers/gi, "커스텀 옵션 제외")
        .replace(/Path of Building's own ways of counting/gi, "PoB 기본 산식 기준")
        .replace(/nothing gained when hit counted into the hit pool/gi, "피격 시 회복 제외");
      return `표준 비교 조건(${condKo}) 적용 시 변화: ${sharesKo}${owed}`;
    }
  }

  // 22) unmodelled
  if (rule === "unmodelled") {
    m = msg.match(
      /^(\d+) lines are not in the numbers because Path of Building cannot model them:\s*(.+)$/,
    );
    if (m) {
      const linesKo = m[2]
        .split(";")
        .map((s) => {
          const t = s.trim();
          const moreM = t.match(/^and (\d+) more$/);
          if (moreM) return `외 ${moreM[1]}줄`;
          return translateStatLine(game, t).text;
        })
        .join("; ");
      return `PoB가 수치로 모델링할 수 없어 계산에서 제외된 옵션 ${m[1]}줄: ${linesKo}`;
    }
  }

  return msg;
}
