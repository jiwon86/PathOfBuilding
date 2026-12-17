// 웹(pobagent.com)과 Tauri 2 경량 오버레이에서 공용으로 사용하는
// PoE 1 / PoE 2 한국어·영어·일본어 인게임 클립보드(Ctrl+C / Ctrl+Alt+C) 파서.
// Three.js·패시브트리 등 무거운 의존성 없이 순수 TypeScript로만 동작한다.

import { isLocaleCapabilityEnabled } from "../locales/registry.ts";
import { type ClipboardGameId, detectClipboardGame } from "./clipboardGame.ts";
import {
  isRunicEquipmentBase,
  resolveTooltipHeaderKind,
  type TooltipHeaderKind,
} from "../tooltip/runicEquipment.ts";

export type ClipboardLang = "ko" | "en" | "ja";
// 게임 판별은 clipboardGame.ts가 소유하며, 기존 파서 경로로도 가져갈 수 있게 다시 내보낸다.
export { type ClipboardGameId, detectClipboardGame };

export interface ClipboardDetectOptions {
  /** 테스트·내부 검증에서 레지스트리 비활성(internal) 언어 헤더도 감지할 때만 true로 지정한다. */
  readonly allowDisabledLocales?: boolean;
}
export type ClipboardCopyKind = "advanced" | "normal";
export type ClipboardRarity =
  | "normal"
  | "magic"
  | "rare"
  | "unique"
  | "currency"
  | "gem"
  | "unknown";

export type CanonicalItemCategory =
  | "ring"
  | "amulet"
  | "belt"
  | "boots"
  | "gloves"
  | "helmet"
  | "body_armour"
  | "shield"
  | "focus"
  | "buckler"
  | "quiver"
  | "wand"
  | "staff"
  | "quarterstaff"
  | "sceptre"
  | "bow"
  | "crossbow"
  | "mace"
  | "sword"
  | "axe"
  | "spear"
  | "claw"
  | "dagger"
  | "flail"
  | "talisman"
  | "trap"
  | "jewel"
  | "flask"
  | "charm"
  | "coin"
  | "currency"
  | "rune"
  | "soul_core"
  | "gem"
  | "other";

export type FieldCertainty = "confirmed" | "candidate" | "unknown";
export type AffixSide = "prefix" | "suffix" | "implicit" | "enchant" | "rune" | "unique" | "unknown";

export interface ModRollRange {
  rolled: number;
  min: number;
  max: number;
  /** 0..100 정규화 롤 완성도 (min === max이면 100) */
  pct: number;
}

export interface ParsedModLine {
  raw: string;
  text: string;
  numbers: number[];
  /** 고급 복사(Ctrl+Alt+C)에서 추출된 가변 수치 구간 목록 (예: 143(120-160) -> 58%) */
  rolls: ModRollRange[];
  /** 이 옵션 줄의 평균 롤 완성도 (0..100, 구간 표기가 없으면 null) */
  rollPct: number | null;
  /** 고급 복사에서 같은 `{ ... }` 접사 헤더에 속한 줄들을 하나로 묶는 식별자 (일반 복사는 null) */
  headerId: string | null;
  /** 정규화된 클립보드 원문 내 줄 순번(0-based) */
  sourceLineIndex: number;
  affixSide: AffixSide;
  affixName: string | null;
  tier: number | null;
  tierCertainty: FieldCertainty;
  isFractured: boolean;
  isDesecrated: boolean;
  isCrafted: boolean;
  isImplicit: boolean;
  isEnchant: boolean;
  isRune: boolean;
  /** 스킬 부여 줄에서 현재 표시 레벨(캐릭터 제한 적용)과 아이템 본래 최대 레벨을 분리 보존한다. */
  grantedSkillLevel?: number | null;
  grantedSkillMaxLevel?: number | null;
}

export interface AffixCapacitySummary {
  maxPrefixes: number | null;
  maxSuffixes: number | null;
  maxTotal: number | null;
  usedPrefixes: number | null;
  usedSuffixes: number | null;
  openPrefixes: number | null;
  openSuffixes: number | null;
  certainty: FieldCertainty;
  reasonKo: string | null;
  reasonEn: string | null;
}

export interface ParsedItemProperty {
  label: string;
  value: string;
  augmented: boolean;
}

export type EquipmentFilterKey =
  | "quality"
  | "dps"
  | "pdps"
  | "edps"
  | "damage"
  | "crit"
  | "aps"
  | "ar"
  | "ev"
  | "es"
  | "block"
  | "spirit"
  | "sockets"
  | "links";

export interface ParsedEquipmentStats {
  dps: number | null;
  pdps: number | null;
  edps: number | null;
  avgDamage: number | null;
  crit: number | null;
  aps: number | null;
  armour: number | null;
  evasion: number | null;
  energyShield: number | null;
  block: number | null;
  spirit: number | null;
  socketCount: number | null;
  maxLinks: number | null;
}

export interface ParsedClipboardItem {
  raw: string;
  lang: ClipboardLang;
  /** 원문 구조로 판별한 게임. 단서가 없거나 두 게임 단서가 섞이면 null이다. */
  detectedGame: ClipboardGameId | null;
  copyKind: ClipboardCopyKind;
  itemClassRaw: string;
  category: CanonicalItemCategory;
  rarityRaw: string;
  rarity: ClipboardRarity;
  name: string;
  baseType: string;
  /** 표시 전용. 검색과 가격 판정에서는 원래 rarity, category, baseType을 사용한다. */
  headerKind: TooltipHeaderKind;
  headerSubtitle: string | null;
  /** 방어도·회피·에너지 보호막·공격 속도 등 툴팁 상단 속성 줄 */
  properties: ParsedItemProperty[];
  /** 아이템 유형별 거래소 필터용 구조화 스탯(DPS·방어·치명·공속·정신력·소켓) */
  equipmentStats: ParsedEquipmentStats;
  /** 요구 사항 요약 (예: "레벨 58, 51 힘, 51 민첩") */
  requirementsText: string | null;
  /** 고유 아이템 최하단 서사(Flavour Text) */
  flavourText: string | null;
  itemLevel: number | null;
  quality: number | null;
  sockets: string | null;
  corrupted: boolean;
  unidentified: boolean;
  mirrored: boolean;
  /** 인게임에서 캐릭터 조건 미충족 등으로 착용 불가 상태인지 여부 */
  cannotUse: boolean;
  /** 룬 장비 베이스 여부 */
  isRunic: boolean;
  hasFractured: boolean;
  hasDesecrated: boolean;
  enchantMods: ParsedModLine[];
  runeMods: ParsedModLine[];
  implicitMods: ParsedModLine[];
  explicitMods: ParsedModLine[];
  affixCapacity: AffixCapacitySummary;
  unrecognizedSections: string[];
}

const MAX_CLIPBOARD_LENGTH = 24_000;

const ITEM_CLASS_HEADER_RE = /^(?:Item Class|아이템 (?:종류|유형|클래스)|アイテムクラス)\s*[:：]\s*(.+)$/i;
const RARITY_HEADER_RE = /^(?:Rarity|아이템 희귀도|희귀도|아이템 등급|レアリティ)\s*[:：]\s*(.+)$/i;
const ITEM_LEVEL_RE = /^(?:Item Level|아이템 레벨|アイテムレベル)\s*[:：]\s*(\d+)/i;
const QUALITY_RE = /^(?:Quality|퀄리티|품질|品質)\s*[:：]\s*\+?(\d+)%/i;
const SOCKETS_RE = /^(?:Sockets|홈|소켓|ソケット)\s*[:：]\s*(.+)$/i;
const CORRUPTED_RE = /^(?:Corrupted|타락|두 번 타락|コラプト状態|ダブルコラプト状態)$/i;
const DESECRATED_RE = /^(?:Desecrated|모독됨|훼손됨|冒涜(?:状態)?)$/i;
const FRACTURED_ITEM_RE = /^(?:Fractured Item|분열된 아이템|フラクチャーアイテム)$/i;
const NOTE_RE = /^(?:Note|참고|메모|メモ)\s*[:：]/i;
const UNIDENTIFIED_RE = /^(?:Unidentified|미확인|未鑑定)$/i;
const MIRRORED_RE = /^(?:Mirrored|복제됨|복제|ミラー状態)$/i;
const CANNOT_USE_RE =
  /^(?:아이템 착용 불가\.?\s*아이템 효과 미적용\.?|You cannot use this item\.?\s*Its stats will be ignored\.?|このアイテムを使用できません。?\s*アイテムの効果は無視されます。?)$/i;

// 고급 복사(Ctrl+Alt+C) 속성 헤더 패턴 (분열/훼손/모독/제작 접두 및 PoE 2 타락 향상 포함)
const ADV_HEADER_EN_RE =
  /^\{\s*(?:(?:(Fractured|Desecrated|Crafted)\s+)?(Prefix|Suffix|Implicit|Enchant|Rune|Unique)\s+Modifier|(Corruption Enhancement))(?:\s+"([^"]*)")?(?:\s*\(Tier:\s*(\d+)\))?.*\}$/i;
const ADV_HEADER_KO_RE =
  /^\{\s*(?:(?:(분열된?|(?:모독|훼손)[된됨]?|제작된?)\s+)?(접두어?|접미어?|고정|암시적|태생|인챈트|룬|고유)\s*(?:속성 부여|속성|모드|옵션)?|(타락 향상))(?:\s+"([^"]*)")?(?:\s*\((?:등급|티어|Tier)\s*:\s*(\d+)\))?.*\}$/i;
// PoE 2 1.0.0.4 공식 일본어 ClientStrings(ModDescriptionLine*) 기반 고급 복사 헤더 패턴
// 주의: ランク(Rank)와 レベル(Lvl)는 ティア(Tier)와 별개 개념이므로 ティア만 tier 그룹(5번)으로 캡처한다.
const ADV_HEADER_JA_RE =
  /^\{\s*(?:(フラクチャー|冒涜|クラフト)\s+)?(?:(プレフィックスモッド|サフィックスモッド)\s*「([^」]+)」|(暗黙モッド|エンハンス|コラプトエンハンス|ユニークモッド|ヴァールユニークモッド|ルーンモッド))(?:\s*\((?:ティア\s*[:：]\s*(\d+)|(?:ランク|レベル)\s*[:：]\s*\d+)(?:\s*,\s*レベル\s*[:：]\s*\d+)?\))?.*\}$/;

const RARITY_MAP: Record<string, ClipboardRarity> = {
  normal: "normal",
  일반: "normal",
  ノーマル: "normal",
  magic: "magic",
  마법: "magic",
  マジック: "magic",
  rare: "rare",
  희귀: "rare",
  レア: "rare",
  unique: "unique",
  고유: "unique",
  ユニーク: "unique",
  currency: "currency",
  화폐: "currency",
  カレンシー: "currency",
  gem: "gem",
  젬: "gem",
  ジェム: "gem",
  "skill gem": "gem",
  "스킬 젬": "gem",
  スキルジェム: "gem",
};

const CATEGORY_PATTERNS: Array<[RegExp, CanonicalItemCategory]> = [
  [/^(?:rings?|반지|指輪)$/i, "ring"],
  [/^(?:amulets?|목걸이|アミュレット)$/i, "amulet"],
  [/^(?:belts?|허리띠|ベルト)$/i, "belt"],
  [/^(?:boots?|장화|靴)$/i, "boots"],
  [/^(?:gloves?|장갑|手袋)$/i, "gloves"],
  [/^(?:helmets?|투구|兜)$/i, "helmet"],
  [/^(?:body armours?|갑옷|鎧)$/i, "body_armour"],
  [/^(?:shields?|tower shields?|targes?|crest shields?|방패|タワーシールド|タージ|クレストシールド|シールド)$/i, "shield"],
  [/^(?:foci|focus|집중구|フォーカス)$/i, "focus"],
  [/^(?:bucklers?|버클러|バックラー)$/i, "buckler"],
  [/^(?:quivers?|화살통|矢筒)$/i, "quiver"],
  [/^(?:wands?|마법봉|ワンド)$/i, "wand"],
  [/^(?:quarterstaves|quarterstaff|육척봉|クォータースタッフ)$/i, "quarterstaff"],
  [/^(?:staves|staff|warstaves|warstaff|지팡이|スタッフ)$/i, "staff"],
  [/^(?:sceptres?|셉터|セプター)$/i, "sceptre"],
  [/^(?:bows?|활|弓)$/i, "bow"],
  [/^(?:crossbows?|석궁|쇠뇌|クロスボウ)$/i, "crossbow"],
  [/^(?:one hand maces?|two hand maces?|한손 철퇴|양손 철퇴|철퇴|片手メイス|両手メイス|メイス)$/i, "mace"],
  [/^(?:one hand swords?|two hand swords?|thrusting one hand swords?|한손 검|양손 검|검|片手剣|両手剣|剣)$/i, "sword"],
  [/^(?:one hand axes?|two hand axes?|한손 도끼|양손 도끼|도끼|片手斧|両手斧|斧)$/i, "axe"],
  [/^(?:spears?|창|スピア)$/i, "spear"],
  [/^(?:claws?|클로|鉤爪)$/i, "claw"],
  [/^(?:daggers?|단검|短剣)$/i, "dagger"],
  [/^(?:flails?|도리깨|フレイル)$/i, "flail"],
  [/^(?:talismans?|부적|タリスマン)$/i, "talisman"],
  [/^(?:traps?|trap tools?|덫|함정 도구|トラップ)$/i, "trap"],
  [/^(?:jewels?|abyss jewels?|주얼|ジュエル|アビスジュエル)$/i, "jewel"],
  [/^(?:life flasks?|mana flasks?|utility flasks?|flasks?|생명력 플라스크|마나 플라스크|특수 플라스크|플라스크|ライフフラスコ|マナフラスコ|フラスコ)$/i, "flask"],
  [/^(?:charms?|호신부|チャーム)$/i, "charm"],
  [/^(?:coins?|동전|コイン)$/i, "coin"],
  [/^(?:socketables?|runes?|룬|장착물)$/i, "rune"],
  [/^(?:soul cores?|영혼 핵)$/i, "soul_core"],
  [/^(?:stackable currency|currency|omens?|essences?|catalysts?|fragments?|map fragments?|breachstones?|pieces|shards|화폐|중첩 가능 화폐|징조|에센스|기폭제|조각|カレンシー|スタック可能カレンシー|お告げ|マップフラグメント|ブリーチストーン|欠片|シャード)$/i, "currency"],
  [/^(?:skill gems?|support gems?|active skill gems?|uncut (?:skill|support|spirit) gems?|스킬 젬|보조 젬|スキルジェム|サポートジェム|(?:スキル|サポート|スピリット)ジェムの原石)$/i, "gem"],
];

// 주얼 전용 메타 속성(아이템 레벨 전후 어느 위치에 와도 속성 영역으로 분류한다)
const JEWEL_META_PROP_RE = /^(?:Limited to|중복 사용 제한|個数制限|Radius|적용 반경|半径)\s*[:：]\s*(.+)$/i;

// 착용 안내·제한·1.0 훼손 경고 등 비모드 안내 문구 (접두 일치와 완전 일치를 분리해 긴 안내문 누락 방지)
const INSTRUCTION_PREFIX_RE =
  /^(?:장착 시|오른쪽 클릭|Right click|Place into|Shift\s*클릭|거래 불가|계정 귀속|분할됨|Cannot be traded|Account-bound|Split|Unmodifiable|右クリック|トレードすることも改変することもできません|スプリット|変更不可)/i;
const INSTRUCTION_EXACT_RE =
  /^(?:활 장착 시에만 장착할 수 있습니다\.?|Can only be equipped if you are wielding a Bow\.?|弓装備時のみ装備可能。?|패시브 스킬 트리에서 포인트를 할당한 주얼 슬롯에 장착하십시오(?:\.\s*우클릭하면 슬롯에서 제거됩니다\.?)?|パッシブツリーで割り当てられたジュエルソケットにはめる。右クリックしてソケットから取り外すことができる。?|アイテムのアビスソケットまたはパッシブツリーで割り当てられたジュエルソケットにはめる。右クリックしてソケットから取り外すことができる。?|\d+회\s*훼손할 수 있습니다\.?|훼손하면 아이템이 불안정해집니다\.?|Can be Desecrated \d+ times?\.?|\d+回冒涜できる。?|冒涜することによりアイテムが不安定になります。?)$/i;

function isInstructionLine(line: string): boolean {
  return INSTRUCTION_PREFIX_RE.test(line) || INSTRUCTION_EXACT_RE.test(line);
}

const GRANTED_SKILL_LEVEL_KO_RE = /^스킬 부여\s*:\s*(?:레벨\s*(\d+)|(\d+)\s*레벨)\s+.+?(?:\s*\((?:최대 레벨|Max Level)\s*(\d+)\))?$/i;
const GRANTED_SKILL_LEVEL_EN_RE = /^Grants Skill\s*:\s*Level\s*(\d+)\s+.+?(?:\s*\((?:최대 레벨|Max Level)\s*(\d+)\))?$/i;
const GRANTED_SKILL_LEVEL_JA_RE =
  /^(?:オフハンド装備時に)?スキルを付与\s*[:：]\s*レベル\s*(\d+)\s+.+?(?:\s*\((?:最大レベル|最高レベル|Max Level)\s*(\d+)\))?$/i;

function parseGrantedSkillLevels(text: string): { level: number; maxLevel: number | null } | null {
  const ko = GRANTED_SKILL_LEVEL_KO_RE.exec(text);
  if (ko) {
    const level = Number.parseInt(ko[1] ?? ko[2], 10);
    const maxLevel = ko[3] ? Number.parseInt(ko[3], 10) : null;
    return Number.isFinite(level) ? { level, maxLevel: maxLevel && Number.isFinite(maxLevel) ? maxLevel : null } : null;
  }
  const en = GRANTED_SKILL_LEVEL_EN_RE.exec(text);
  if (en) {
    const level = Number.parseInt(en[1], 10);
    const maxLevel = en[2] ? Number.parseInt(en[2], 10) : null;
    return Number.isFinite(level) ? { level, maxLevel: maxLevel && Number.isFinite(maxLevel) ? maxLevel : null } : null;
  }
  const ja = GRANTED_SKILL_LEVEL_JA_RE.exec(text);
  if (ja) {
    const level = Number.parseInt(ja[1], 10);
    const maxLevel = ja[2] ? Number.parseInt(ja[2], 10) : null;
    return Number.isFinite(level) ? { level, maxLevel: maxLevel && Number.isFinite(maxLevel) ? maxLevel : null } : null;
  }
  return null;
}

// 속성·요구치·안내 섹션 판별 정규식:
// 주의! 반드시 콜론(: 또는 전각 ：)을 요구해 '정신력 +45', '방어도 85% 증가', 'アーマーが85%増加する' 같은 실제 옵션 줄을 오탐으로 버리지 않도록 한다.
const NON_MOD_SECTION_LINE_RE =
  /^(?:(?:Requirements|요구 ?사항|装備条件|装備要求|Level|레벨|レベル|Str|Dex|Int|힘|민첩|지능|筋力|器用さ|知性|Armour|방어도|アーマー|Evasion Rating|회피(?: 수치)?|回避力|Energy Shield|에너지 보호막|エナジーシールド|Runic Ward|Ward|룬 수호|수호|ルーンワード|Block Chance|Chance to Block|막기 확률|ブロック率|Physical Damage|물리 피해|物理ダメージ|Elemental Damage|원소 피해|元素ダメージ|Fire Damage|화염 피해|火ダメージ|Cold Damage|냉기 피해|冷気ダメージ|Lightning Damage|번개 피해|雷ダメージ|Chaos Damage|카오스 피해|混沌ダメージ|Critical (?:Hit|Strike) Chance|치명타(?: 명중)? 확률|クリティカルヒット率|Attacks per Second|초당 공격 횟수|공격 속도|秒間アタック回数|Weapon Range|무기 (?:범위|사거리)|武器攻撃距離|Reload Time|재장전 시간|リロード時間|Stack Size|중첩 개수|スタック数|Quality|퀄리티|품질|品質|Item Level|아이템 레벨|アイテムレベル|Sockets|홈|소켓|ソケット|Charm Slots|호신부 슬롯|チャームスロット|Spirit|정신력|スピリット|Limited to|중복 사용 제한|個数制限|Radius|적용 반경|半径)\s*[:：]|(?:Requires|장착 시|오른쪽 클릭|Right click|Place into|Shift 클릭|右クリック))/i;

const UNSUPPORTED_NON_JA_HEADER_LABELS = new Set([
  "物品種類",
  "稀有度",
  "Класс предмета",
  "Редкость",
  "Classe d'objet",
  "Rareté",
  "Gegenstandsklasse",
  "Seltenheit",
  "Clase de objeto",
  "Rareza",
  "Classe do Item",
  "Raridade",
]);
const JA_HEADER_LABELS = new Set(["アイテムクラス", "レアリティ"]);
const KO_HEADER_LABELS = new Set([
  "아이템 종류",
  "아이템 유형",
  "아이템 클래스",
  "아이템 희귀도",
  "희귀도",
  "아이템 등급",
]);
const EN_HEADER_LABELS = new Set(["item class", "rarity"]);
const HEADER_LABEL_CAPTURE_RE = /^([^:：]{1,40})[:：]/;
const FOREIGN_NOTE_RE = /^(?:Note|참고|메모|メモ|附註|Примечание|Remarque|Notiz|Nota)\s*[:：]/i;
const BONDED_JA_RE = /^絆[:：]?\s+/;

interface ClipboardLanguageInspection {
  readonly supportedHeader: boolean;
  readonly lang: ClipboardLang;
}

/** 헤더·본문(메모 줄 제외)을 단일 규칙으로 판정해 looksLikeItemClipboard와 parseItemClipboard의 언어 불일치를 막는다. */
function inspectClipboardLanguage(normalized: string): ClipboardLanguageInspection {
  const nonEmptyLines = normalized
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

  let hasUnsupportedNonJa = false;
  let hasJaHeader = false;
  let hasKoHeader = false;
  let hasEnHeader = false;

  for (const line of nonEmptyLines.slice(0, 6)) {
    const match = HEADER_LABEL_CAPTURE_RE.exec(line);
    if (!match) continue;
    const label = match[1].trim();
    if (UNSUPPORTED_NON_JA_HEADER_LABELS.has(label)) {
      hasUnsupportedNonJa = true;
    } else if (JA_HEADER_LABELS.has(label)) {
      hasJaHeader = true;
    } else if (KO_HEADER_LABELS.has(label)) {
      hasKoHeader = true;
    } else if (EN_HEADER_LABELS.has(label.toLowerCase())) {
      hasEnHeader = true;
    }
  }

  // 판매 메모(Note/참고/메모/メモ 등)의 외국어 문자가 아이템 본문 언어 판정을 오염시키지 않도록 제외한다.
  const bodySample = nonEmptyLines
    .filter((line) => !FOREIGN_NOTE_RE.test(line))
    .join("\n")
    .slice(0, 400);

  if (hasUnsupportedNonJa) {
    return { supportedHeader: false, lang: "en" };
  }
  if (hasJaHeader) {
    return { supportedHeader: true, lang: "ja" };
  }
  if (hasKoHeader) {
    return { supportedHeader: true, lang: "ko" };
  }
  if (hasEnHeader) {
    // 영문 헤더에 한글·일본어 본문이 섞인 복사본도 실제 본문 언어로 통일해 시세 보강·비공개 차단을 일치시킨다.
    if (/[가-힣]/.test(bodySample)) return { supportedHeader: true, lang: "ko" };
    if (/[ぁ-ゖァ-ヺｦ-ﾝ]/.test(bodySample)) return { supportedHeader: true, lang: "ja" };
    return { supportedHeader: true, lang: "en" };
  }
  const fallbackLang: ClipboardLang = /[ぁ-ゖァ-ヺｦ-ﾝ]/.test(bodySample)
    ? "ja"
    : /[가-힣]/.test(bodySample)
      ? "ko"
      : "en";
  return { supportedHeader: false, lang: fallbackLang };
}

/** 인게임 Ctrl+C / Ctrl+Alt+C로 복사한 PoE 아이템 텍스트인지 판별한다(비활성·미지원 언어는 레지스트리 정책에 따라 제외). */
export function looksLikeItemClipboard(
  text: string,
  options?: ClipboardDetectOptions,
): boolean {
  if (!text || text.length > MAX_CLIPBOARD_LENGTH) return false;
  const normalized = text.replace(/\u200b/g, "").replace(/\r\n?/g, "\n").trim();
  if (!normalized) return false;
  const inspected = inspectClipboardLanguage(normalized);
  if (!inspected.supportedHeader) return false;
  if (inspected.lang === "ja") {
    return Boolean(options?.allowDisabledLocales || isLocaleCapabilityEnabled("ja", "clipboard"));
  }
  return true;
}

function classifyCategory(itemClassRaw: string, baseType: string, rarity: ClipboardRarity): CanonicalItemCategory {
  const trimmed = itemClassRaw.trim();
  // PoE 2의 Augment / オーグメント 클래스는 룬·영혼 핵·우상 등이 공존하므로
  // 명백한 영혼 핵(Soul Core / Thesis)과 룬만 세부 분류하고 우상 등 불확실한 항목은 보수적으로 currency로 둔다.
  if (/^(?:augment|オーグメント)$/i.test(trimmed)) {
    if (/영혼 핵|soul core|ソウルコア|'s thesis$|の命題$/i.test(baseType)) return "soul_core";
    if (/\b(?:rune|runes)\b|룬$|ルーン$/i.test(baseType)) return "rune";
    return "currency";
  }
  for (const [re, cat] of CATEGORY_PATTERNS) {
    if (re.test(trimmed)) return cat;
  }
  if (/영혼 핵|soul core|ソウルコア|'s thesis$|の命題$/i.test(baseType)) return "soul_core";
  if (/\b(?:rune|runes)\b|룬$|ルーン$/i.test(baseType)) return "rune";
  if (/(?:징조|에센스|정제된|기폭제|조각|omen|essence|distilled|catalyst|breachstone|お告げ|エッセンス|カタリスト|ブリーチストーン)/i.test(baseType)) {
    return "currency";
  }
  if (rarity === "currency") return "currency";
  if (rarity === "gem") return "gem";
  return "other";
}

function parseLocaleNumber(raw: string): number {
  return Number.parseFloat(raw.replace(/,/g, ""));
}

function extractNumbers(line: string): number[] {
  // 콤마 포함 정수(1,250), 소수(0.57), 부호 포함(-4, +92) 수치를 모두 안전하게 추출한다.
  const matches = line.match(/[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?/g);
  if (!matches) return [];
  return matches
    .map(parseLocaleNumber)
    .filter((n) => Number.isFinite(n));
}

const ROLL_RANGE_RE =
  /(?:^|[^\d.])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\((-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)[-–](-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\)/g;

/** 고급 복사(Ctrl+Alt+C)의 rolled(min-max) 구간을 추출해 롤 완성도(0~100%)를 계산한다. */
function extractRollRanges(rawLine: string): { rolls: ModRollRange[]; rollPct: number | null } {
  const rolls: ModRollRange[] = [];
  ROLL_RANGE_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = ROLL_RANGE_RE.exec(rawLine)) !== null) {
    const rolled = parseLocaleNumber(m[1]);
    const boundA = parseLocaleNumber(m[2]);
    const boundB = parseLocaleNumber(m[3]);
    if (!Number.isFinite(rolled) || !Number.isFinite(boundA) || !Number.isFinite(boundB)) continue;
    const min = Math.min(boundA, boundB);
    const max = Math.max(boundA, boundB);
    const pct =
      max === min
        ? 100
        : Math.max(0, Math.min(100, Math.round(((rolled - min) * 100) / (max - min))));
    rolls.push({ rolled, min, max, pct });
  }
  if (rolls.length === 0) return { rolls, rollPct: null };
  const avg = Math.round(rolls.reduce((sum, r) => sum + r.pct, 0) / rolls.length);
  return { rolls, rollPct: avg };
}

interface ParsedAdvancedHeader {
  side: AffixSide;
  name: string | null;
  tier: number | null;
  isFractured: boolean;
  isDesecrated: boolean;
  isCrafted: boolean;
}

function parseAdvancedHeader(line: string): ParsedAdvancedHeader | null {
  const en = ADV_HEADER_EN_RE.exec(line);
  if (en) {
    if (en[3]) {
      return {
        side: "enchant",
        name: en[4]?.trim() || null,
        tier: en[5] ? Number.parseInt(en[5], 10) : null,
        isFractured: false,
        isDesecrated: false,
        isCrafted: false,
      };
    }
    const rawQual = (en[1] ?? "").toLowerCase();
    const rawKind = (en[2] ?? "").toLowerCase();
    const side: AffixSide =
      rawKind === "prefix"
        ? "prefix"
        : rawKind === "suffix"
          ? "suffix"
          : rawKind === "implicit"
            ? "implicit"
            : rawKind === "enchant"
              ? "enchant"
              : rawKind === "rune"
                ? "rune"
                : rawKind === "unique"
                  ? "unique"
                  : "unknown";
    return {
      side,
      name: en[4]?.trim() || null,
      tier: en[5] ? Number.parseInt(en[5], 10) : null,
      isFractured: rawQual === "fractured",
      isDesecrated: rawQual === "desecrated",
      isCrafted: rawQual === "crafted",
    };
  }
  const ko = ADV_HEADER_KO_RE.exec(line);
  if (ko) {
    if (ko[3]) {
      return {
        side: "enchant",
        name: ko[4]?.trim() || null,
        tier: ko[5] ? Number.parseInt(ko[5], 10) : null,
        isFractured: false,
        isDesecrated: false,
        isCrafted: false,
      };
    }
    const rawQual = ko[1] ?? "";
    const rawKind = ko[2] ?? "";
    const side: AffixSide =
      rawKind === "접두어" || rawKind === "접두"
        ? "prefix"
        : rawKind === "접미어" || rawKind === "접미"
          ? "suffix"
          : rawKind === "고정" || rawKind === "암시적" || rawKind === "태생"
            ? "implicit"
            : rawKind === "인챈트"
              ? "enchant"
              : rawKind === "룬"
                ? "rune"
                : rawKind === "고유"
                  ? "unique"
                  : "unknown";
    return {
      side,
      name: ko[4]?.trim() || null,
      tier: ko[5] ? Number.parseInt(ko[5], 10) : null,
      isFractured: rawQual.startsWith("분열"),
      isDesecrated: rawQual.startsWith("모독") || rawQual.startsWith("훼손"),
      isCrafted: rawQual.startsWith("제작"),
    };
  }
  const ja = ADV_HEADER_JA_RE.exec(line);
  if (ja) {
    const rawQual = ja[1] ?? "";
    const namedKind = ja[2] ?? "";
    const plainKind = ja[4] ?? "";
    const side: AffixSide =
      namedKind === "プレフィックスモッド"
        ? "prefix"
        : namedKind === "サフィックスモッド"
          ? "suffix"
          : plainKind === "暗黙モッド"
            ? "implicit"
            : plainKind === "エンハンス" || plainKind === "コラプトエンハンス"
              ? "enchant"
              : plainKind === "ルーンモッド"
                ? "rune"
                : plainKind === "ユニークモッド" || plainKind === "ヴァールユニークモッド"
                  ? "unique"
                  : "unknown";
    return {
      side,
      name: ja[3]?.trim() || null,
      tier: ja[5] ? Number.parseInt(ja[5], 10) : null,
      isFractured: rawQual === "フラクチャー",
      isDesecrated: rawQual === "冒涜",
      isCrafted: rawQual === "クラフト",
    };
  }
  return null;
}

function stripModTags(line: string): {
  clean: string;
  isImplicit: boolean;
  isEnchant: boolean;
  isRune: boolean;
  isFractured: boolean;
  isDesecrated: boolean;
  isCrafted: boolean;
} {
  let clean = line.trim();
  const isImplicit = /\((?:implicit|고정|고정됨|암시적|태생)\)\s*$/i.test(clean);
  const isEnchant = /\((?:enchant|인챈트|인챈트됨)\)\s*$/i.test(clean);
  const isRune = /\((?:rune|룬)\)\s*$/i.test(clean);
  const isFractured = /\((?:fractured|분열|분열됨)\)/i.test(clean);
  const isDesecrated = /\((?:desecrated|(?:모독|훼손)[된됨]?)\)/i.test(clean);
  const isCrafted = /\((?:crafted|제작|제작됨)\)/i.test(clean);
  clean = clean
    .replace(
      /\s*\((?:implicit|enchant|rune|fractured|desecrated|crafted|augmented|unscalable|unmet|고정|고정됨|암시적|태생|인챈트|인챈트됨|룬|분열|분열됨|(?:모독|훼손)[된됨]?|제작|제작됨|강화됨|미충족)\)/gi,
      "",
    )
    .replace(/\s+[—-]\s+(?:변경이 불가능한 값|Unscalable Value|スケールできない値)$/i, "")
    // 고급 복사 범위 표기 제거: (10-20), (1,000-1,500), (0.57-0.62), (-10--4), (-10–-4)
    .replace(/\(-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?[-–]-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\)/g, "")
    .replace(/\s{2,}/g, " ")
    .trim();
  return { clean, isImplicit, isEnchant, isRune, isFractured, isDesecrated, isCrafted };
}

function isLikelyModLine(line: string): boolean {
  const t = line.trim();
  if (!t || t.startsWith("{")) return false;
  if (NON_MOD_SECTION_LINE_RE.test(t) || isInstructionLine(t)) return false;
  if (/^"[^"]+"$/.test(t)) return false;
  // 플레이버 텍스트나 설명 문단 제외: 숫자·퍼센트·기호(~ 포함) 또는 대표 PoE 모드 키워드가 있어야 모드 줄로 본다.
  if (/\d|%|\+|-|~|−/.test(t)) return true;
  if (
    /(?:always|cannot|immune|unaffected|skills|grants|trigger|cause|additional|할 수 없|항상|면역|부여|적용|증가|감소|증폭|감폭|유발|획득|스킬|변경이 불가능한 값|unscalable value|常に|できない|無効|影響を受けない|付与|増加|減少|上昇|低下|トリガー|スキル|スケールできない値)/i.test(
      t,
    )
  ) {
    return true;
  }
  return false;
}

function computeAffixCapacity(
  rarity: ClipboardRarity,
  category: CanonicalItemCategory,
  copyKind: ClipboardCopyKind,
  corrupted: boolean,
  unidentified: boolean,
  explicitMods: ParsedModLine[],
  advancedPrefixCount: number,
  advancedSuffixCount: number,
  advancedHeaderKnown: boolean,
): AffixCapacitySummary {
  if (rarity === "unique" || rarity === "currency" || rarity === "gem" || rarity === "unknown") {
    return {
      maxPrefixes: null,
      maxSuffixes: null,
      maxTotal: null,
      usedPrefixes: null,
      usedSuffixes: null,
      openPrefixes: null,
      openSuffixes: null,
      certainty: "unknown",
      reasonKo: null,
      reasonEn: null,
    };
  }
  if (unidentified) {
    return {
      maxPrefixes: null,
      maxSuffixes: null,
      maxTotal: null,
      usedPrefixes: null,
      usedSuffixes: null,
      openPrefixes: null,
      openSuffixes: null,
      certainty: "unknown",
      reasonKo: "미확인 아이템은 옵션을 감정하기 전까지 접사 칸을 판정할 수 없습니다.",
      reasonEn: "Unidentified item — identify it before assessing open affixes.",
    };
  }

  // 마법(Magic)은 접두 1 + 접미 1 (총 2개 상한), 주얼 희귀는 2+2(총 4개), 일반 장비 희귀는 3+3(총 6개)
  const isJewel = category === "jewel";
  const maxPrefixes = rarity === "magic" ? 1 : isJewel ? 2 : 3;
  const maxSuffixes = rarity === "magic" ? 1 : isJewel ? 2 : 3;
  const maxTotal = maxPrefixes + maxSuffixes;

  if (rarity === "normal" && explicitMods.length === 0) {
    return {
      maxPrefixes,
      maxSuffixes,
      maxTotal,
      usedPrefixes: 0,
      usedSuffixes: 0,
      openPrefixes: corrupted ? 0 : maxPrefixes,
      openSuffixes: corrupted ? 0 : maxSuffixes,
      certainty: "confirmed",
      reasonKo: corrupted ? "타락 상태로 추가 제작 불가" : "일반 베이스 (접사 0개 확정)",
      reasonEn: corrupted ? "Corrupted — cannot add affixes" : "Normal base (0 affixes confirmed)",
    };
  }

  if (copyKind === "advanced" && advancedHeaderKnown) {
    const usedP = Math.min(maxPrefixes, advancedPrefixCount);
    const usedS = Math.min(maxSuffixes, advancedSuffixCount);
    return {
      maxPrefixes,
      maxSuffixes,
      maxTotal,
      usedPrefixes: usedP,
      usedSuffixes: usedS,
      openPrefixes: corrupted ? 0 : Math.max(0, maxPrefixes - usedP),
      openSuffixes: corrupted ? 0 : Math.max(0, maxSuffixes - usedS),
      certainty: "confirmed",
      reasonKo: corrupted ? "타락 상태로 추가 제작 불가" : null,
      reasonEn: corrupted ? "Corrupted — cannot add affixes" : null,
    };
  }

  // 일반 복사(Ctrl+C)에서는 혼합 옵션(1접사 = 2줄) 때문에 줄 수로 접사 칸·티어를 추정하지 않고 '모름' 유지
  return {
    maxPrefixes,
    maxSuffixes,
    maxTotal,
    usedPrefixes: null,
    usedSuffixes: null,
    openPrefixes: null,
    openSuffixes: null,
    certainty: "unknown",
    reasonKo:
      "일반 복사(Ctrl+C)로는 혼합 옵션(1접사 2줄)을 구분할 수 없어 빈 접사·티어가 '모름'으로 표시됩니다. 인게임에서 Ctrl+Alt+C로 복사하면 정확히 확정됩니다.",
    reasonEn:
      "Normal copy (Ctrl+C) cannot distinguish hybrid mods; open affixes and tiers stay 'Unknown'. Use Ctrl+Alt+C in game to confirm.",
  };
}

function extractDamageRangeAverage(val: string): number | null {
  const ranges = Array.from(val.matchAll(/(\d+(?:,\d{3})*(?:\.\d+)?)\s*[-–~]\s*(\d+(?:,\d{3})*(?:\.\d+)?)/g));
  if (ranges.length === 0) return null;
  let totalAvg = 0;
  for (const m of ranges) {
    const a = parseLocaleNumber(m[1]);
    const b = parseLocaleNumber(m[2]);
    if (Number.isFinite(a) && Number.isFinite(b)) {
      totalAvg += (a + b) / 2;
    }
  }
  return totalAvg > 0 ? totalAvg : null;
}

function parseFirstPositiveNum(val: string): number | null {
  const m = /(\d+(?:,\d{3})*(?:\.\d+)?)/.exec(val);
  if (!m) return null;
  const n = parseLocaleNumber(m[1]);
  return Number.isFinite(n) && n > 0 ? n : null;
}

function computeEquipmentStats(
  properties: ParsedItemProperty[],
  sockets: string | null,
): ParsedEquipmentStats {
  let physAvg = 0;
  let elemAvg = 0;
  let chaosAvg = 0;
  let crit: number | null = null;
  let aps: number | null = null;
  let armour: number | null = null;
  let evasion: number | null = null;
  let energyShield: number | null = null;
  let block: number | null = null;
  let spirit: number | null = null;

  for (const prop of properties) {
    const k = prop.label.trim().toLowerCase();
    const v = prop.value;
    if (/^(?:physical damage|물리 피해|物理ダメージ)$/.test(k)) {
      physAvg += extractDamageRangeAverage(v) ?? 0;
    } else if (/^(?:elemental damage|원소 피해|元素ダメージ|fire damage|화염 피해|火ダメージ|cold damage|냉기 피해|冷気ダメージ|lightning damage|번개 피해|雷ダメージ)$/.test(k)) {
      elemAvg += extractDamageRangeAverage(v) ?? 0;
    } else if (/^(?:chaos damage|카오스 피해|混沌ダメージ)$/.test(k)) {
      chaosAvg += extractDamageRangeAverage(v) ?? 0;
    } else if (/^(?:critical (?:hit|strike) chance|치명타(?: 명중)? 확률|クリティカルヒット率)$/.test(k)) {
      crit = parseFirstPositiveNum(v);
    } else if (/^(?:attacks per second|초당 공격 횟수|공격 속도|秒間アタック回数)$/.test(k)) {
      aps = parseFirstPositiveNum(v);
    } else if (/^(?:armour|방어도|アーマー)$/.test(k)) {
      armour = parseFirstPositiveNum(v);
    } else if (/^(?:evasion rating|회피(?: 수치)?|回避力)$/.test(k)) {
      evasion = parseFirstPositiveNum(v);
    } else if (/^(?:energy shield|에너지 보호막|エナジーシールド)$/.test(k)) {
      energyShield = parseFirstPositiveNum(v);
    } else if (/^(?:block chance|chance to block|막기 확률|ブロック率)$/.test(k)) {
      block = parseFirstPositiveNum(v);
    } else if (/^(?:spirit|정신력|スピリット)$/.test(k)) {
      spirit = parseFirstPositiveNum(v);
    }
  }

  const totalAvg = physAvg + elemAvg + chaosAvg;
  const round1 = (n: number) => Math.round(n * 10) / 10;
  const pdps = aps != null && physAvg > 0 ? round1(physAvg * aps) : null;
  const edps = aps != null && elemAvg > 0 ? round1(elemAvg * aps) : null;
  const dps = aps != null && totalAvg > 0 ? round1(totalAvg * aps) : null;
  const avgDamage = totalAvg > 0 ? round1(totalAvg) : null;

  let socketCount: number | null = null;
  let maxLinks: number | null = null;
  if (sockets && sockets.trim()) {
    const groups = sockets.trim().split(/\s+/).filter(Boolean);
    let totalSocks = 0;
    let bestLink = 0;
    for (const g of groups) {
      const tokens = g.split("-").filter((tok) => /^[RGBWASD]$/i.test(tok));
      totalSocks += tokens.length;
      if (g.includes("-") && tokens.length > bestLink) {
        bestLink = tokens.length;
      }
    }
    if (totalSocks > 0) socketCount = totalSocks;
    if (bestLink >= 2) maxLinks = bestLink;
  }

  return {
    dps,
    pdps,
    edps,
    avgDamage,
    crit,
    aps,
    armour,
    evasion,
    energyShield,
    block,
    spirit,
    socketCount,
    maxLinks,
  };
}

/** 한국어·영어·일본어 PoE 1/2 클립보드 원문을 구조화 객체로 파싱한다. */
export function parseItemClipboard(rawInput: string): ParsedClipboardItem {
  const normalized = rawInput.replace(/\u200b/g, "").replace(/\r\n?/g, "\n").trim();
  const sections = normalized
    .split(/\n-{4,}\n/)
    .map((sec) =>
      sec
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean),
    )
    .filter((lines) => lines.length > 0);

  const lang: ClipboardLang = inspectClipboardLanguage(normalized).lang;

  let itemClassRaw = "";
  let rarityRaw = "";
  let rarity: ClipboardRarity = "unknown";
  let itemLevel: number | null = null;
  let quality: number | null = null;
  let sockets: string | null = null;
  let corrupted = false;
  let unidentified = false;
  let mirrored = false;
  let cannotUse = false;
  let hasFractured = false;
  let hasDesecrated = false;
  let copyKind: ClipboardCopyKind = "normal";

  // 1) 헤더 섹션 파싱 (Item Class, Rarity, Name, BaseType)
  // PoE 2 착용 불가 아이템은 희귀도 직후 경고 줄과 구분선(`--------`)이 먼저 오고,
  // 실제 아이템 이름·베이스가 다음 섹션(sections[1])에 위치한다.
  let bodyStartIdx = 0;
  const titleLines: string[] = [];
  while (bodyStartIdx < sections.length) {
    const sec = sections[bodyStartIdx];
    if (bodyStartIdx > 0) {
      if (titleLines.length > 0) break;
      if (sec.every((l) => CANNOT_USE_RE.test(l))) {
        cannotUse = true;
        bodyStartIdx += 1;
        continue;
      }
      const looksLikePropsOrMeta = sec.some(
        (l) =>
          NON_MOD_SECTION_LINE_RE.test(l) ||
          ITEM_LEVEL_RE.test(l) ||
          QUALITY_RE.test(l) ||
          SOCKETS_RE.test(l) ||
          l.startsWith("{"),
      );
      if (looksLikePropsOrMeta) break;
    }
    for (const line of sec) {
      const clsMatch = ITEM_CLASS_HEADER_RE.exec(line);
      if (clsMatch) {
        itemClassRaw = clsMatch[1].trim();
        continue;
      }
      const rarMatch = RARITY_HEADER_RE.exec(line);
      if (rarMatch) {
        rarityRaw = rarMatch[1].trim();
        rarity = RARITY_MAP[rarityRaw.toLowerCase()] ?? RARITY_MAP[rarityRaw] ?? "unknown";
        continue;
      }
      if (CANNOT_USE_RE.test(line)) {
        cannotUse = true;
        continue;
      }
      if (!line.startsWith("{")) {
        titleLines.push(line);
      }
    }
    bodyStartIdx += 1;
    if (titleLines.length > 0) break;
  }

  const name = titleLines[0] ?? "";
  const baseType = rarity === "rare" || rarity === "unique" ? titleLines[1] ?? name : name;
  const category = classifyCategory(itemClassRaw, baseType, rarity);

  // 거래 분류에 없는 아이템도 클립보드가 명시한 헤더와 두 번째 줄을 보존한다.
  const labels = [itemClassRaw, rarityRaw];
  const isLineage = labels.some((label) => /^(?:lineage support gems?|혈통 보조 젬|リネージュサポートジェム)$/i.test(label));
  const headerKind = resolveTooltipHeaderKind({
    rarity: /^(?:foil|relic|foil unique|unique \(foil\)|포일|유물|フォイル(?:ユニーク)?|レリック)$/i.test(rarityRaw) ? "foil" : rarity,
    category,
    isGem: category === "gem" || isLineage,
    isLineage,
    isQuest: labels.some((label) => /^(?:quest(?: items?)?|퀘스트(?: 아이템)?|クエスト(?:アイテム)?)$/i.test(label)),
    isCurrency: labels.some((label) => /^(?:divination cards?|점술 카드|占いカード)$/i.test(label)),
  });
  const headerBase = headerKind === "foil" ? titleLines[1] ?? name : baseType;
  const headerSubtitle = headerBase !== name ? headerBase : null;
  const isRunic =
    headerKind !== "currency" && headerKind !== "gem" && headerKind !== "quest" &&
    isRunicEquipmentBase(headerBase);

  const properties: ParsedItemProperty[] = [];
  let requirementsText: string | null = null;
  let flavourText: string | null = null;
  const enchantMods: ParsedModLine[] = [];
  const runeMods: ParsedModLine[] = [];
  const implicitMods: ParsedModLine[] = [];
  const explicitMods: ParsedModLine[] = [];
  const unrecognizedSections: string[] = [];

  let seenItemLevel = false;
  let seenExplicitSection = false;
  let advancedPrefixCount = 0;
  let advancedSuffixCount = 0;
  let advancedExplicitHeaders = 0;
  let explicitLinesWithoutHeader = 0;
  let hasRejectedAdvancedLine = false;
  let nextHeaderSeq = 0;
  let modLineSeq = 0;

  // 2) 나머지 섹션 순회
  for (let sIdx = bodyStartIdx; sIdx < sections.length; sIdx++) {
    const lines = sections[sIdx];
    let hasMetaInSection = false;
    let sectionHasAdvHeader = false;

    for (const line of lines) {
      if (parseAdvancedHeader(line)) {
        copyKind = "advanced";
        sectionHasAdvHeader = true;
      }
      const ilvl = ITEM_LEVEL_RE.exec(line);
      if (ilvl) {
        itemLevel = Number.parseInt(ilvl[1], 10);
        seenItemLevel = true;
        hasMetaInSection = true;
        continue;
      }
      const qual = QUALITY_RE.exec(line);
      if (qual) {
        quality = Number.parseInt(qual[1], 10);
        hasMetaInSection = true;
        continue;
      }
      const sock = SOCKETS_RE.exec(line);
      if (sock) {
        sockets = sock[1].trim();
        hasMetaInSection = true;
        continue;
      }
      if (CORRUPTED_RE.test(line)) {
        corrupted = true;
        hasMetaInSection = true;
        continue;
      }
      if (DESECRATED_RE.test(line)) {
        hasDesecrated = true;
        hasMetaInSection = true;
        continue;
      }
      if (FRACTURED_ITEM_RE.test(line)) {
        hasFractured = true;
        hasMetaInSection = true;
        continue;
      }
      if (UNIDENTIFIED_RE.test(line)) {
        unidentified = true;
        hasMetaInSection = true;
        continue;
      }
      if (MIRRORED_RE.test(line)) {
        mirrored = true;
        hasMetaInSection = true;
        continue;
      }
      if (CANNOT_USE_RE.test(line)) {
        cannotUse = true;
        hasMetaInSection = true;
        continue;
      }
    }

    // 요구사항/기본 스탯/단일 메타 섹션은 모드에서 제외
    const nonMetaLines = lines.filter(
      (l) =>
        !ITEM_LEVEL_RE.test(l) &&
        !QUALITY_RE.test(l) &&
        !SOCKETS_RE.test(l) &&
        !CORRUPTED_RE.test(l) &&
        !DESECRATED_RE.test(l) &&
        !FRACTURED_ITEM_RE.test(l) &&
        !NOTE_RE.test(l) &&
        !UNIDENTIFIED_RE.test(l) &&
        !MIRRORED_RE.test(l) &&
        !CANNOT_USE_RE.test(l),
    );
    if (nonMetaLines.length === 0) continue;

    // 요구 사항·기본 방어/공격 스탯 섹션: 툴팁 렌더링용 속성·요구 사항으로 수집한 뒤 모드 파싱에서 제외
    const firstNonMeta = nonMetaLines[0];
    if (!sectionHasAdvHeader && NON_MOD_SECTION_LINE_RE.test(firstNonMeta)) {
      if (/^(?:Requirements|요구 ?사항|装備条件|装備要求)/i.test(firstNonMeta)) {
        const stripReqTags = (s: string) =>
          s.replace(/\s*\((?:augmented|증가|강화됨|unmet|미충족)\)/gi, "").trim();
        const inlineReq = stripReqTags(
          firstNonMeta.replace(/^(?:Requirements|요구 ?사항|装備条件|装備要求)\s*[:：]\s*/i, ""),
        );
        const extraReqs = nonMetaLines
          .slice(1)
          .map(stripReqTags)
          .filter(Boolean);
        const parts = [inlineReq, ...extraReqs].filter(Boolean);
        if (parts.length > 0) {
          requirementsText = parts.join(", ");
        }
        continue;
      }
      if (!seenItemLevel || nonMetaLines.every((l) => JEWEL_META_PROP_RE.test(l))) {
        for (const propLine of nonMetaLines) {
          const m = /^([^:：]+)[:：]\s*(.+)$/.exec(propLine);
          if (!m) continue;
          const augmented = /\((?:augmented|증가|강화됨|fire|cold|lightning|chaos|화염|냉기|번개|카오스|火|冷気|雷|混沌)\)/i.test(m[2]);
          const cleanVal = m[2]
            .replace(/\s*\((?:augmented|증가|강화됨|unmet|미충족|fire|cold|lightning|chaos|화염|냉기|번개|카오스|火|冷気|雷|混沌)\)/gi, "")
            .trim();
          if (cleanVal) {
            properties.push({ label: m[1].trim(), value: cleanVal, augmented });
          }
        }
        continue;
      }
    }
    if (hasMetaInSection && !sectionHasAdvHeader && nonMetaLines.every((l) => NON_MOD_SECTION_LINE_RE.test(l))) {
      continue;
    }

    // 명시적 태그가 붙은 섹션(인챈트 / 룬 / 고정 속성) 판별
    const sectionTaggedEnchant = nonMetaLines.some((l) => /\((?:enchant|인챈트)\)\s*$/i.test(l));
    const sectionTaggedRune = nonMetaLines.some((l) => /\((?:rune|룬)\)\s*$/i.test(l));
    const sectionTaggedImplicit = nonMetaLines.some((l) => /\((?:implicit|고정)\)\s*$/i.test(l));

    // 고유 아이템의 명시 옵션 이후 문단: 최하단 서사(Flavour Text)로 수집한다(노트·사용 안내·메타 플래그 제외).
    const isInstructionOrNote = nonMetaLines.every(
      (l) => isInstructionLine(l) || (l.startsWith("(") && l.endsWith(")")),
    );
    if (isInstructionOrNote && !sectionHasAdvHeader) {
      continue;
    }
    if (
      !sectionHasAdvHeader &&
      !sectionTaggedEnchant &&
      !sectionTaggedRune &&
      !sectionTaggedImplicit &&
      seenExplicitSection &&
      rarity === "unique" &&
      !isInstructionOrNote
    ) {
      const joined = nonMetaLines.join("\n").trim();
      if (joined) {
        flavourText = flavourText ? `${flavourText}\n${joined}` : joined;
      }
      continue;
    }

    // 기타 비모드 안내 문단 제외
    // 단, 감정된 고유(Unique)의 명시 옵션 첫 섹션은 숫자·대표 키워드가 없는 단독 고유 효과(예: Onslaught/猛攻,
    // Reflects your other Ring/もう一個の指輪を反射する)일 수 있으므로 인용 서사가 아니면 명시 옵션으로 보존한다.
    const isQuotedFlavourOnly = nonMetaLines.every((l) => /^["「].*["」]$/.test(l));
    const isUniqueFirstExplicitSection =
      rarity === "unique" &&
      !unidentified &&
      !seenExplicitSection &&
      !isQuotedFlavourOnly;
    if (
      !sectionHasAdvHeader &&
      !sectionTaggedEnchant &&
      !sectionTaggedRune &&
      !sectionTaggedImplicit &&
      !isUniqueFirstExplicitSection &&
      !nonMetaLines.some((l) => isLikelyModLine(l))
    ) {
      if (rarity === "unique" && isQuotedFlavourOnly) {
        const joined = nonMetaLines.join("\n").trim();
        if (joined) {
          flavourText = flavourText ? `${flavourText}\n${joined}` : joined;
        }
      } else if (seenExplicitSection && rarity !== "unique") {
        unrecognizedSections.push(nonMetaLines.join(" / "));
      }
      continue;
    }

    let currentHeader: ParsedAdvancedHeader | null = null;
    let currentHeaderId: string | null = null;
    let currentHeaderCounted = false;
    const sectionMods: ParsedModLine[] = [];

    for (const line of nonMetaLines) {
      const adv = parseAdvancedHeader(line);
      if (adv) {
        currentHeader = adv;
        currentHeaderId = `hdr-${++nextHeaderSeq}`;
        currentHeaderCounted = false;
        continue;
      }
      if (line.startsWith("(") && line.endsWith(")")) {
        // 괄호 설명줄(예: "(이 장비의 방어도가 20% 증가합니다)")은 모드가 아닌 주석으로 무시
        continue;
      }
      const tags = stripModTags(line);
      if (!tags.clean) continue;
      const lineFractured = tags.isFractured || Boolean(currentHeader?.isFractured);
      const lineDesecrated = tags.isDesecrated || Boolean(currentHeader?.isDesecrated);
      const lineCrafted = tags.isCrafted || Boolean(currentHeader?.isCrafted);

      // PoE 2 일본어 絆(Bonded) 줄은 룬 소켓 효과 전용이므로 (rune) 누락이나 다른 표식 충돌 시 미확인으로 분리한다.
      // 충돌로 기각된 줄은 hasFractured/hasDesecrated와 접사 카운트를 오염시키지 않는다.
      if (lang === "ja" && BONDED_JA_RE.test(tags.clean)) {
        const hasRuneContext = tags.isRune || currentHeader?.side === "rune";
        const hasNonRuneMarker =
          tags.isImplicit ||
          tags.isEnchant ||
          lineCrafted ||
          lineFractured ||
          lineDesecrated ||
          (currentHeader != null && currentHeader.side !== "rune");
        if (!hasRuneContext || hasNonRuneMarker) {
          unrecognizedSections.push(line);
          if (currentHeader) hasRejectedAdvancedLine = true;
          continue;
        }
      }

      if (currentHeader && !currentHeaderCounted) {
        currentHeaderCounted = true;
        if (currentHeader.side === "prefix") {
          advancedPrefixCount += 1;
          advancedExplicitHeaders += 1;
        } else if (currentHeader.side === "suffix") {
          advancedSuffixCount += 1;
          advancedExplicitHeaders += 1;
        }
      }
      if (lineFractured) hasFractured = true;
      if (lineDesecrated) hasDesecrated = true;

      const isGrantedSkill =
        !currentHeader &&
        !tags.isEnchant &&
        !tags.isRune &&
        /^(?:Grants Skill|스킬 부여|スキルを付与|オフハンド装備時にスキルを付与)\s*[:：]/i.test(tags.clean);
      const inferredSide: AffixSide =
        currentHeader?.side ??
        (tags.isEnchant
          ? "enchant"
          : tags.isRune
            ? "rune"
            : tags.isImplicit || isGrantedSkill
              ? "implicit"
              : "unknown");

      const rollInfo = extractRollRanges(line);
      const grantedLevels = isGrantedSkill ? parseGrantedSkillLevels(tags.clean) : null;
      const lineIdx = modLineSeq++;
      const mod: ParsedModLine = {
        raw: line,
        text: tags.clean,
        numbers: extractNumbers(tags.clean),
        rolls: rollInfo.rolls,
        rollPct: rollInfo.rollPct,
        headerId: currentHeaderId,
        sourceLineIndex: lineIdx,
        affixSide: inferredSide,
        affixName: currentHeader?.name ?? null,
        tier: currentHeader?.tier ?? null,
        tierCertainty: currentHeader?.tier != null ? "confirmed" : "unknown",
        isFractured: lineFractured,
        isDesecrated: lineDesecrated,
        isCrafted: lineCrafted,
        isImplicit: tags.isImplicit || inferredSide === "implicit",
        isEnchant: tags.isEnchant || inferredSide === "enchant",
        isRune: tags.isRune || inferredSide === "rune",
        ...(grantedLevels
          ? {
              grantedSkillLevel: grantedLevels.level,
              grantedSkillMaxLevel: grantedLevels.maxLevel,
            }
          : {}),
      };

      if (mod.isEnchant) {
        enchantMods.push(mod);
      } else if (mod.isRune) {
        runeMods.push(mod);
      } else if (mod.isImplicit) {
        implicitMods.push(mod);
      } else {
        if (!currentHeader) explicitLinesWithoutHeader += 1;
        sectionMods.push(mod);
      }
    }

    if (sectionMods.length > 0) {
      explicitMods.push(...sectionMods);
      seenExplicitSection = true;
    }
  }

  const advancedHeaderKnown =
    copyKind === "advanced" &&
    !hasRejectedAdvancedLine &&
    explicitLinesWithoutHeader === 0 &&
    (advancedExplicitHeaders > 0 || explicitMods.length === 0);

  const affixCapacity = computeAffixCapacity(
    rarity,
    category,
    copyKind,
    corrupted,
    unidentified,
    explicitMods,
    advancedPrefixCount,
    advancedSuffixCount,
    advancedHeaderKnown,
  );

  const equipmentStats = computeEquipmentStats(properties, sockets);

  return {
    raw: normalized,
    lang,
    detectedGame: detectClipboardGame(normalized),
    copyKind,
    itemClassRaw,
    category,
    rarityRaw,
    rarity,
    name,
    baseType,
    headerKind,
    headerSubtitle,
    properties,
    equipmentStats,
    requirementsText,
    flavourText,
    itemLevel,
    quality,
    sockets,
    corrupted,
    unidentified,
    mirrored,
    cannotUse,
    isRunic,
    hasFractured,
    hasDesecrated,
    enchantMods,
    runeMods,
    implicitMods,
    explicitMods,
    affixCapacity,
    unrecognizedSections,
  };
}
