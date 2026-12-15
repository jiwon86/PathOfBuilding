// 게임 사전 번역 엔진(gameI18n)에서 사용하는 언어별 고정 어구·태그·자원 비용 포매터
// 한국어 전용 문구가 다른 언어(ja 등)에 누수되지 않도록 로케일 단위로 분리해 관리한다.

import type { LocaleId } from "./registry.ts";

const MOD_TAGS_BY_LOCALE: Partial<Record<LocaleId, Readonly<Record<string, string>>>> = {
  ko: {
    crafted: "(제작)",
    fractured: "(분열)",
    enchant: "(인챈트)",
    implicit: "(고정)",
    scourge: "(스컬지)",
    desecrated: "(모독)",
  },
  ja: {
    crafted: "(クラフト)",
    fractured: "(フラクチャー)",
    enchant: "(エンチャント)",
    implicit: "(暗黙)",
    scourge: "(スカージ)",
    desecrated: "(冒涜)",
  },
};

const JA_COST_PATTERNS: ReadonlyArray<readonly [RegExp, string]> = [
  // PoE2 1.0.0.4 공식 CostTypes.datc64 18종 전량 일치(구체적 퍼센트·초당 패턴 우선)
  [/^(.+?)%\s+Unreserved Mana$/i, "未リザーブマナの $1%"],
  [/^(.+?)%\s+Mana per second$/i, "毎秒マナの $1%"],
  [/^(.+?)%\s+Life per second$/i, "毎秒ライフの $1%"],
  [/^(.+?)%\s+Energy Shield per second$/i, "毎秒エナジーシールドの $1%"],
  [/^(.+?)%\s+Mana$/i, "マナの $1%"],
  [/^(.+?)%\s+Life$/i, "ライフの $1%"],
  [/^(.+?)%\s+Energy Shield$/i, "エナジーシールドの $1%"],
  [/^(.+?)%\s+Ward$/i, "ワードの $1%"],
  [/^(.+?)\s+Mana per second$/i, "毎秒 $1 マナ"],
  [/^(.+?)\s+Life per second$/i, "毎秒 $1 ライフ"],
  [/^(.+?)\s+Energy Shield per second$/i, "毎秒 $1 エナジーシールド"],
  [/^(.+?)\s+Rage per second$/i, "毎秒$1の憤怒"],
  [/^(.+?)\s+Ward per second$/i, "毎秒$1のワード"],
  [/^(.+?)\s+Mana$/i, "$1 マナ"],
  [/^(.+?)\s+Life$/i, "$1 ライフ"],
  [/^(.+?)\s+Energy Shield$/i, "$1 エナジーシールド"],
  [/^(.+?)\s+Rage$/i, "$1 憤怒"],
  [/^(.+?)\s+Runic Ward$/i, "$1 ルーンワード"],
  [/^(.+?)\s+Ward$/i, "$1 ワード"],
  [/^(.+?)\s+Spirit$/i, "$1 スピリット"],
  [/^(.+?)\s+Souls?$/i, "$1 ソウル"],
];

const KO_COST_TERMS: ReadonlyArray<readonly [RegExp, string]> = [
  [/\bMana\b/g, "마나"],
  [/\bLife\b/g, "생명력"],
  [/\bSpirit\b/g, "정신력"],
  [/\bRage\b/g, "격노"],
  [/\bEnergy Shield\b/g, "에너지 보호막"],
  [/\bRunic Ward\b/g, "룬 수호"],
  [/\bSouls?\b/g, "영혼"],
];

export function formatModTagSuffix(tagKey: string, rawTag: string, locale: LocaleId): string {
  const table = MOD_TAGS_BY_LOCALE[locale];
  const mapped = table?.[tagKey.toLowerCase()];
  return mapped ? ` ${mapped}` : ` ${rawTag}`;
}

export function translateCostString(raw: string, locale: LocaleId): string {
  if (locale === "ko") {
    return raw
      .split(",")
      .map((part) => {
        const value = part.trim();
        const perSecond = / per second$/i.test(value);
        let translated = value.replace(/ per second$/i, "");
        for (const [pattern, replacement] of KO_COST_TERMS) {
          translated = translated.replace(pattern, replacement);
        }
        return perSecond ? `초당 ${translated}` : translated;
      })
      .join(", ");
  }
  if (locale === "ja") {
    return raw
      .split(",")
      .map((part) => {
        const value = part.trim();
        for (const [pattern, replacement] of JA_COST_PATTERNS) {
          if (pattern.test(value)) {
            return value.replace(pattern, replacement);
          }
        }
        return value;
      })
      .join(", ");
  }
  return raw;
}

export function formatSuperiorBase(baseText: string, locale: LocaleId): string | null {
  if (locale === "ko") return `상급 ${baseText}`;
  // PoE2 1.0.0.4 공식 ClientStrings(QualityItem): "上質な {0}" (공백 포함)
  if (locale === "ja") return `上質な ${baseText}`;
  return null;
}

export function formatAllocatesNode(nodeText: string, locale: LocaleId): string | null {
  if (locale === "ko") return `${nodeText} 할당`;
  // PoE2 1.0.0.4 공식 CSD(allocates 8 statId 공통): "{0} を割り当てる"
  if (locale === "ja") return `${nodeText} を割り当てる`;
  return null;
}

export function formatFromNothing(keystoneText: string, locale: LocaleId): string | null {
  if (locale === "ko") {
    return `${keystoneText} 반경 내 패시브 스킬을 트리에 연결하지 않고 할당 가능`;
  }
  // 일본어 등 신규 언어는 수동 번역으로 origin="official"을 위장하지 않고 번들 exactStats/statTemplates에 위임한다.
  return null;
}

export function formatGrantsSkill(
  levelPart: string | undefined,
  skillText: string,
  locale: LocaleId,
): string | null {
  if (locale === "ko") {
    const levelText = levelPart ? `${levelPart}레벨 ` : "";
    return `스킬 부여: ${levelText}${skillText}`;
  }
  if (locale === "ja") {
    const levelText = levelPart ? `レベル ${levelPart} ` : "";
    return `スキルを付与: ${levelText}${skillText}`;
  }
  return null;
}

export function formatGrantsItem(itemText: string, locale: LocaleId): string | null {
  if (locale === "ko") return `아이템 부여: ${itemText}`;
  return null;
}

export function formatBonded(effectText: string, locale: LocaleId): string | null {
  if (locale === "ko") return `결속됨: ${effectText}`;
  // PoE2 1.0.0.4 공식 ClientStrings(ItemDisplayShamanOnly): "[ShamanOnlyMods|絆]" (JA 원문 콜론 없음)
  if (locale === "ja") return `絆 ${effectText}`;
  return null;
}
