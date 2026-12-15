// 에셋 import 없는 순수 TypeScript 툴팁 헤더 분류/룬 베이스 판별 모듈.
// Node 단위 테스트(overlayDecision.test.mjs 등)와 오버레이 파서에서 안전하게 직접 import할 수 있다.

export type TooltipHeaderGame = "poe1" | "poe2";

export type TooltipHeaderKind =
  | "normal"
  | "magic"
  | "rare"
  | "unique"
  | "foil"
  | "gem"
  | "currency"
  | "quest";

export type TooltipHeaderLines = "single" | "double";

// PoB2 src/Modules/ItemTools.lua getRuneforgedPrefix 기준:
// 마법 접두사('특출난 룬벼림 루비 반지', 'Sanguine Runeforged Ruby Ring of the Kiln')와
// PoE 2 일본어 공식 접두사('ルーンマスターの…', 'ルーンフォージの…')를 포함 지원한다.
// Runefather's / 룬 아버지의 / ルーンファーザーの는 화폐('룬 아버지의 합금' / 'ルーンファーザーの合金')·
// 고유명('룬 아버지의 눈' / 'ルーンファザーの眼') 오탐을 막기 위해
// 실제 룬 장비 베이스(Grasping Mail / 탐욕스러운 사슬옷 / グラスピングメイル) 조합만 허용한다.
const RUNIC_GENERIC_RE =
  /(?:^|\s)(?:Runemastered|Runeforged|룬숙련|룬벼림)\s+\S|(?:^|\s)(?:ルーンマスターの|ルーンフォージの)\S/i;
const RUNIC_FATHER_ARMOUR_RE =
  /(?:^|\s)(?:Runefather's\s+Grasping\s+Mail|룬\s*아버지의\s+탐욕스러운\s+사슬옷|ルーンファーザーのグラスピングメイル)(?:\s|$)/i;

/** 장비 베이스명(또는 마법 전체명)이 PoE 2 룬 장비 베이스인지 판별한다. */
export function isRunicEquipmentBase(baseName?: string | null): boolean {
  const trimmed = (baseName ?? "").trim();
  if (!trimmed) return false;
  return RUNIC_GENERIC_RE.test(trimmed) || RUNIC_FATHER_ARMOUR_RE.test(trimmed);
}

export interface TooltipHeaderKindInput {
  rarity?: string | null;
  category?: string | null;
  isGem?: boolean;
  isLineage?: boolean;
  isCurrency?: boolean;
  isQuest?: boolean;
}

/** 아이템 메타데이터에서 표시 전용 툴팁 헤더 유형을 결정한다. */
export function resolveTooltipHeaderKind(
  input: TooltipHeaderKindInput,
): TooltipHeaderKind {
  if (input.isQuest) return "quest";
  if (input.isGem) return input.isLineage ? "unique" : "gem";
  if (input.isCurrency) return "currency";

  const rarity = (input.rarity ?? "").trim().toLowerCase();
  if (rarity === "relic" || rarity === "foil") return "foil";
  if (rarity === "unique") return "unique";
  if (rarity === "rare") return "rare";
  if (rarity === "magic") return "magic";
  if (rarity === "gem") return input.isLineage ? "unique" : "gem";
  if (rarity === "currency") return "currency";
  if (rarity === "quest") return "quest";

  const category = (input.category ?? "").trim().toLowerCase();
  if (category === "gem") return input.isLineage ? "unique" : "gem";
  if (
    category === "currency" ||
    category === "rune" ||
    category === "soul_core" ||
    category === "socketable" ||
    category === "omen" ||
    category === "essence" ||
    category === "catalyst" ||
    category === "tablet" ||
    category === "talisman_socketable"
  ) {
    return "currency";
  }
  if (category === "quest") return "quest";
  return "normal";
}
