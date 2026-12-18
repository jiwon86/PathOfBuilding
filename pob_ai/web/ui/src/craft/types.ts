// 인게임형 크래프팅 시뮬레이터 데이터 번들·상태 전이·경제·반입·몬테카를로 타입 계약.
import type { GameId } from "../types";
import type { PrngState } from "./prng";

export type CraftSimRarity = "NORMAL" | "MAGIC" | "RARE";
export type CraftAffixSide = "Prefix" | "Suffix";
export type CraftModDomain = "item" | "flask" | "charm" | "jewel" | "desecrated";

export interface CraftRawStatRange {
  id: string;
  min: number;
  max: number;
}

export interface CraftLineRollTransform {
  stat: number;
  negate?: boolean;
  divide?: number;
  multiply?: number;
  decimals?: number;
  floor?: boolean;
  trimZeros?: boolean;
}

export interface CraftStatFixedText {
  values: number[];
  en: string;
  ko?: string | null;
  ja?: string | null;
}

export interface CraftStatLineSpec {
  /** 각 플레이스홀더({0}, {1}, ...)에 대응하는 [최소, 최대] 표시 범위 */
  ranges: Array<[number, number]>;
  /** 각 플레이스홀더의 소수 자릿수(생략 시 0 = 정수) */
  decimals?: number[];
  /** 원시 정수 스탯(stats[stat]) 굴림 후 변환 규칙(존재 시 실제 게임 이산값 재현) */
  rolls?: CraftLineRollTransform[];
  /** 단수형 등 특정 수치(예: [1])에서 템플릿 대신 사용하는 고정 문구 */
  fixedTexts?: CraftStatFixedText[];
  /** 패시브 무작위 부여("{passive}") 등 특수 토큰 종류 */
  choice?: "passive" | string;
  /** PoB Item.lua 호환 영문 템플릿 (예: "+{0} to Strength") */
  en: string;
  ko?: string | null;
  ja?: string | null;
}

export interface CraftImplicitDef {
  id: string;
  stats?: CraftRawStatRange[];
  lines: CraftStatLineSpec[];
}

export interface CraftBaseGrantedSkill {
  id: string;
  name: string;
  nameKo?: string | null;
  nameJa?: string | null;
  maxLevel: number;
  offHandOnly?: boolean;
  source?: string;
  en: string;
  ko?: string | null;
  ja?: string | null;
  pobLine: string;
}

export interface CraftBaseDef {
  id: string;
  name: string;
  nameKo?: string | null;
  nameJa?: string | null;
  pobName: string;
  itemClass: string;
  slotGroup: string;
  equipSlots: string[];
  tags: string[];
  runtimeTags?: string[];
  allowedRarities: CraftSimRarity[];
  maxPrefixes: { MAGIC: number; RARE: number };
  maxSuffixes: { MAGIC: number; RARE: number };
  reqLevel: number;
  reqStr?: number;
  reqDex?: number;
  reqInt?: number;
  maxQuality: number;
  maxSockets: number;
  augmentTypes?: string[];
  iconUrl?: string | null;
  implicits: CraftImplicitDef[];
  grantedSkills?: CraftBaseGrantedSkill[];
  grantedSkillChoice?: boolean;
}

export interface CraftModDef {
  id: string;
  domain: CraftModDomain;
  affixType: CraftAffixSide;
  group: string;
  families: string[];
  /** 1이 최상위 티어(T1), 에센스 전용 접사 등은 null */
  tier: number | null;
  totalTiers: number | null;
  /** 요구 아이템 레벨(최소 모드 레벨) */
  level: number;
  name: string;
  nameKo?: string | null;
  nameJa?: string | null;
  tags: string[];
  /** 첫 일치(First-Match-Wins) 순서가 보존된 [태그, 가중치] 배열 */
  spawnWeights: Array<[string, number]>;
  /** 왜곡 영향력 룬으로 개방되는 접사의 영향력 태그 (예: "decay", "marksman") */
  warpingTag?: string | null;
  essenceOnly?: boolean;
  stats?: CraftRawStatRange[];
  lines: CraftStatLineSpec[];
}

export type CraftCurrencyKind =
  | "transmute"
  | "augment"
  | "regal"
  | "exalt"
  | "chaos"
  | "alchemy"
  | "annul"
  | "divine"
  | "fracture"
  | "artificer"
  | "hinekora"
  | "blessed"
  | "desecrate"
  | "scour"
  | "alteration";

export interface CraftCurrencyDef {
  id: string;
  tier: "lesser" | "normal" | "greater" | "perfect" | "special";
  minModLevel: number;
  /** 갉힌 뼈(Gnawed) 등 최대 아이템 레벨 제한 (0 또는 미지정 시 제한 없음) */
  maxItemLevel?: number;
  /** 훼손 뼈 등 사용 가능한 장비 종류(itemClass) 화이트리스트 */
  usableItemClasses?: string[];
  /** 뒤바뀐 빗장뼈(breach_desecration) 등 적용 시 임시 부여되는 스폰 태그 */
  extraTags?: string[];
  kind: CraftCurrencyKind;
  name: string;
  nameKo?: string | null;
  nameJa?: string | null;
  descKo?: string | null;
  descEn?: string | null;
  descJa?: string | null;
  economyName?: string | null;
  iconUrl?: string | null;
}

export type CraftOmenEffect =
  | "remove_lowest_level"
  | "sinistral_erasure"
  | "dextral_erasure"
  | "sinistral_exalt"
  | "dextral_exalt"
  | "greater_exalt"
  | "sinistral_annul"
  | "dextral_annul"
  | "greater_annul"
  | "sinistral_coronation"
  | "dextral_coronation"
  | "sinistral_alchemy"
  | "dextral_alchemy"
  | "remove_desecrated"
  | "blessed_implicit"
  | "sinistral_crystallisation"
  | "dextral_crystallisation"
  | "sinistral_necromancy"
  | "dextral_necromancy"
  | "abyssal_echoes"
  | "sovereign_ulaman"
  | "liege_amanamu"
  | "blackblooded_kurgal"
  | "putrefaction";

export interface CraftOmenDef {
  id: string;
  name: string;
  nameKo?: string | null;
  nameJa?: string | null;
  descKo?: string | null;
  descEn?: string | null;
  appliesTo: string[];
  effect: CraftOmenEffect;
  economyName?: string | null;
  iconUrl?: string | null;
}

export interface CraftEssenceOutcomeChoice {
  mod: string;
  weight: number | null;
}

export interface CraftEssenceDef {
  id: string;
  tier: "lesser" | "normal" | "greater" | "perfect" | "corrupted" | "alloy";
  kind: "normal_to_magic" | "magic_to_rare" | "rare_replace_one";
  name: string;
  nameKo?: string | null;
  nameJa?: string | null;
  descKo?: string | null;
  descEn?: string | null;
  descJa?: string | null;
  categoryTag?: string | null;
  /** itemClass 또는 slotGroup 키 기준 보장 모드 ID 맵 */
  guaranteedModsByClass: Record<string, string>;
  /** 타락/합금/속성 에센스 등 다중 결과 후보 맵 */
  outcomesByClass?: Record<string, CraftEssenceOutcomeChoice[]>;
  /** 다중 결과 에센스의 공식 인게임 표시 문구 */
  display?: {
    id: string;
    lines: CraftStatLineSpec[];
  } | null;
  economyName?: string | null;
  iconUrl?: string | null;
}

export interface CraftSocketableStatLines {
  en: string[];
  ko?: string[] | null;
  ja?: string[] | null;
  bonded?: {
    en: string[];
    ko?: string[] | null;
    ja?: string[] | null;
  };
  /** 장착 시 장비에 추가로 부여되는 제작/영향력 스폰 태그 (예: 카틀라의 순흑 → ["decay"]) */
  addsTags?: string[];
  /** 장착 시 허용 최대 접두어 수 증감치 */
  maxPrefixesDelta?: number;
  /** 장착 시 허용 최대 접미어 수 증감치 (예: 세를의 승리 → +1) */
  maxSuffixesDelta?: number;
  /** 장착 시 허용 최대 총 속성 수 증감치 (예: 세를의 승리 → +1) */
  maxModsDelta?: number;
}

export interface CraftSocketableLimitInfo {
  id: string;
  count: number;
  en?: string | null;
  ko?: string | null;
  ja?: string | null;
}

export interface CraftSocketableDef {
  id: string;
  kind: "rune" | "soul_core" | string;
  name: string;
  nameKo?: string | null;
  nameJa?: string | null;
  baseId?: string;
  reqLevel?: number;
  limit?: number | CraftSocketableLimitInfo | null;
  /** 소켓 귀속(Socket Bound) 룬 여부 (장착 후 제거·교체·추출 불가) */
  isSocketBound?: boolean;
  canSocketInMartialArtistSlots?: boolean;
  canSocketInUniqueItems?: boolean;
  canSocketInJewellery?: boolean;
  canSocketInCorruptedSanctified?: boolean;
  statsBySlot: Record<string, CraftSocketableStatLines>;
  economyName?: string | null;
  iconUrl?: string | null;
}

export interface CraftRulesBundle {
  schemaVersion: number;
  game: GameId;
  clientVersion: string;
  weightModel: "binary_equal" | "client_exact";
  bases: CraftBaseDef[];
  mods: CraftModDef[];
  currencies: CraftCurrencyDef[];
  omens: CraftOmenDef[];
  essences: CraftEssenceDef[];
  socketables: CraftSocketableDef[];
}

export interface CraftRolledImplicit {
  modId: string;
  /** 라인별 굴림 수치 배열 (또는 원문 고정 줄일 경우 비어 있음) */
  values: number[][];
  fixedLinesEn?: string[];
  fixedLinesKo?: string[];
}

export interface CraftRolledMod {
  uid: string;
  modId: string;
  affixType: CraftAffixSide;
  /** lines[i].ranges[j]와 1:1 대응하는 굴림 수치 */
  values: number[][];
  fractured?: boolean;
  desecrated?: boolean;
}

export interface CraftLockedLine {
  line: string;
  lineKo?: string | null;
  affixType?: CraftAffixSide | null;
  fractured?: boolean;
  desecrated?: boolean;
}

export type CraftDesecrationFaction = "ulaman" | "amanamu" | "kurgal" | "breach";

export interface CraftDesecrationChoice {
  modId: string;
  affixType: CraftAffixSide;
  values: number[][];
  faction?: CraftDesecrationFaction | null;
  isAbyssExclusive: boolean;
}

export interface CraftPendingDesecrationSlot {
  uid: string;
  affixType: CraftAffixSide;
  minModLevel: number;
  extraTags: string[];
  factionTag: "ulaman_mod" | "amanamu_mod" | "kurgal_mod" | null;
  choices: CraftDesecrationChoice[];
  rerolledWithEcho: boolean;
}

export interface CraftItemState {
  name: string;
  baseId: string;
  rarity: CraftSimRarity;
  itemLevel: number;
  quality: number;
  sockets: number;
  /** 길이 = sockets, 빈 소켓은 null */
  runes: Array<string | null>;
  corrupted: boolean;
  hinekoraLocked: boolean;
  implicits: CraftRolledImplicit[];
  mods: CraftRolledMod[];
  lockedLines: CraftLockedLine[];
  /** 영혼의 우물에서 아직 3지선다 공개를 기다리는 미공개 훼손 슬롯 목록 */
  pendingDesecration?: CraftPendingDesecrationSlot[];
  nextUid: number;
}

export type CraftAction =
  | { type: "currency"; currencyId: string }
  | { type: "essence"; essenceId: string }
  | { type: "reveal_desecration"; slotUid: string; choiceIndex: number }
  | { type: "reroll_desecration"; slotUid: string }
  | { type: "socket_rune"; socketIndex: number; socketableId: string | null }
  | { type: "reset_normal" }
  | { type: "set_ilvl"; itemLevel: number }
  | { type: "set_quality"; quality: number };

export interface CraftSpendEntry {
  kind: "currency" | "omen" | "essence" | "socketable";
  id: string;
  count: number;
}

export interface CraftModDiffSummary {
  addedModUids: string[];
  removedModNames: string[];
  rerolledModUids: string[];
  fracturedModUid?: string;
}

export interface CraftActionPreview {
  canApply: boolean;
  reasonKo?: string;
  reasonEn?: string;
  triggeredOmens: CraftOmenDef[];
  /** 휘틀링 등 제거 대상이 확정/한정된 현재 item.mods의 uid 목록 */
  victimModUids: string[];
  candidateCount: number;
  bestTier: number | null;
  worstTier: number | null;
  /** 히네코라의 자물쇠 활성 상태일 때 다음 실제 결과 미리보기 */
  hinekoraOutcome?: {
    nextItem: CraftItemState;
    diff: CraftModDiffSummary;
  } | null;
}

export interface CraftApplyResult {
  applied: boolean;
  reasonKo?: string;
  reasonEn?: string;
  item: CraftItemState;
  armedOmenIds: string[];
  consumedOmens: string[];
  spend: CraftSpendEntry[];
  prngState: PrngState;
  diff: CraftModDiffSummary;
  /** 직전 클릭에서 무장 징조가 소모되어 해제되었는지 여부(Shift 연타 안전 브레이크용) */
  omenDepleted: boolean;
}

export interface CraftHistoryNode {
  id: string;
  parentId: string | null;
  labelKo: string;
  labelEn: string;
  item: CraftItemState;
  prngState: PrngState;
  stepSpend: CraftSpendEntry[];
  /** 루트부터 현재 노드까지의 선택 경로 누적 비용 */
  branchSpend: Record<string, CraftSpendEntry>;
  diff: CraftModDiffSummary;
  timestamp: number;
}

export interface CraftImportedItemPayload {
  name?: string;
  baseId: string;
  rarity: CraftSimRarity;
  itemLevel: number;
  quality?: number;
  sockets?: number;
  runes?: Array<string | null>;
  corrupted?: boolean;
  implicits?: Array<{
    modId?: string;
    values?: number[] | number[][];
    linesEn?: string[];
    linesKo?: string[];
  }>;
  mods: Array<{
    modId: string;
    affixType?: CraftAffixSide;
    values?: number[] | number[][];
    fractured?: boolean;
    desecrated?: boolean;
  }>;
  lockedLines?: CraftLockedLine[];
}

export interface CraftImportResponse {
  ok: boolean;
  slot?: string;
  confidence: "exact" | "ambiguous";
  warnings: string[];
  item: CraftImportedItemPayload;
}

export interface CraftEconomyPrice {
  divine: number | null;
  exalted: number | null;
}

export interface CraftEconomySnapshot {
  game: GameId;
  league: string | null;
  updatedAt: number | null;
  divineToExalted: number | null;
  prices: Record<string, CraftEconomyPrice>;
}

export interface CraftTargetCondition {
  /** 원하는 어픽스 group 목록 (모두 충족 또는 최소 minMatchCount개 충족) */
  groups: string[];
  /** 허용 최대 티어 번호 (예: 2 = T1~T2만 인정, null이면 티어 무관) */
  maxTier: number | null;
  minMatchCount: number;
}
