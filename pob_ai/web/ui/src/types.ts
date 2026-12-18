// 웹 PoB 프론트엔드 공용 타입 정의 (백엔드 Starlette API & Codex Track A 계약 정합)

import type { LocaleId } from "./locales/registry";

export type GameId = "poe1" | "poe2";
export type GameSelection = "auto" | GameId;

export interface AuthUser {
  id: string;
  email: string;
  name: string;
  avatarUrl?: string | null;
  customAvatar?: boolean;
  hasGoogleAvatar?: boolean;
  isAdmin?: boolean;
}

export interface AuthStatus {
  enabled: boolean;
  user: AuthUser | null;
  buildCount: number;
  buildLimit: number;
}

/** 계정 개인 접근 토큰(PAT) 목록 항목. 시각은 모두 ms epoch(빌드 목록의 초 단위와 다름). */
export interface AuthTokenEntry {
  tokenId: string;
  name: string;
  /** "pob_pat_" + 평문 앞 6자. 평문 전체는 발급 응답에서 한 번만 온다. */
  prefix: string;
  /** 서버 고정 권한 목록(현재 ["guides:write"]). */
  scopes: string[];
  createdAt: number;
  lastUsedAt: number | null;
  /** null이면 만료 없음. 지난 시각이면 만료된 토큰(목록에는 남고 폐기할 수 있다). */
  expiresAt: number | null;
}

/** GET /api/me/api-tokens 응답. maxTokens는 활성(미폐기·미만료) 토큰 수 기준 한도. */
export interface AuthTokensListResponse {
  tokens: AuthTokenEntry[];
  maxTokens: number;
}

/** POST /api/me/api-tokens 본문. expiresInDays는 null(만료 없음) 또는 정수 1..365. */
export interface AuthTokenCreateRequest {
  name: string;
  expiresInDays: number | null;
}

/** POST /api/me/api-tokens 201 응답. token은 평문 "pob_pat_..."이며 다시 받을 수 없다. */
export interface AuthTokenCreateResponse {
  token: string;
  meta: AuthTokenEntry;
}

/** DELETE /api/me/api-tokens/{tokenId} 응답. */
export interface AuthTokenRevokeResponse {
  revoked: true;
  tokenId: string;
}

export interface AccountBuildEntry {
  sessionId: string;
  revision: number;
  name: string;
  game: GameId;
  summary: {
    className?: string;
    ascendClassName?: string;
    level?: number;
    treeVersion?: string;
    shareStats?: Record<string, number>;
  };
  createdAt: number;
  updatedAt: number;
}

export interface MyBuildsResponse {
  builds: AccountBuildEntry[];
  count: number;
  limit: number;
}

export interface Finding {
  rule: string;
  weight: "error" | "caution" | "note";
  message: string;
}

export type GemSocketColor = "str" | "dex" | "int" | "white";

export type TooltipDiffKind = "removed" | "replaced" | "added" | "upgraded" | "downgraded" | "changed";

export interface TooltipPropertyDiff {
  field: string;
  labelKo: string;
  labelEn: string;
  before?: string | null;
  after?: string | null;
  delta?: string;
  direction: "buff" | "nerf" | "adjusted";
}

export interface TooltipPatchBanner {
  label: string;
  direction: "buff" | "nerf" | "adjusted" | "added" | "removed";
}

export interface GemTooltipStatLine {
  text: string;
  unsupported?: boolean;
  altQuality?: boolean;
  /** PoB에 설명 문구가 없는 스탯(예: PoE1 "On Kill Monster Explosion"). 이때 `text`는 원시 스탯 ID다. */
  undescribed?: boolean;
  /** 패치 이력 비교 툴팁에서 빗금 제거·상향·하향·추가 표시용 메타데이터 */
  diffKind?: TooltipDiffKind;
  diffBadge?: string;
  /** 수치·문구 변경 시 이전 원문(문구가 같고 수치만 바뀐 경우 한 줄 인라인 수치 빗금으로 표시) */
  beforeText?: string;
  /** 이미 공식 한국어 문장으로 조립된 경우(클라이언트 실측 디프 등) 중복 번역을 생략한다. */
  pretranslatedKo?: string;
  /** 변경 전 공식 한국어 문장(인라인 수치 빗금 및 본문 매칭용) */
  beforePretranslatedKo?: string;
}

export interface GemTooltipStatSet {
  label?: string;
  critChance?: number | null;
  attackDamagePct?: number | null;
  stats: GemTooltipStatLine[];
}

export interface GemTooltipProperties {
  cost?: string | null;
  reservation?: string | null;
  costMultiplier?: number | null;
  reservationMultiplier?: number | null;
  additionalReservation?: number | null;
  cooldown?: number | null;
  storedUses?: number | null;
  vaalStoredUses?: number | null;
  vaalSouls?: number | null;
  soulPreventionDuration?: number | null;
  castTime?: number | null;
  instant?: boolean;
  attackSpeedPct?: number | null;
  attackTime?: number | null;
  attackDamagePct?: number | null;
  critChance?: number | null;
  damageEffectiveness?: number | null;
  weaponRequirements?: string | null;
}

export interface GemTooltipData {
  name: string;
  nameKo?: string | null;
  nameJa?: string | null;
  gemType?: string;
  support?: boolean;
  color?: GemSocketColor;
  isLineage?: boolean;
  exceptional?: boolean;
  vaal?: boolean;
  legacy?: boolean;
  corrupted?: boolean;
  tier?: number | null;
  tagString?: string | null;
  gemFamily?: string[];
  level?: number;
  effectiveLevel?: number;
  maxLevel?: number | null;
  levelSources?: Array<{ delta: number; source: string }>;
  quality?: number;
  effectiveQuality?: number;
  qualitySources?: Array<{ delta: number; source: string }>;
  properties?: GemTooltipProperties;
  requirements?: ItemRequirements;
  description?: string | null;
  descriptionKo?: string | null;
  descriptionJa?: string | null;
  statSets?: GemTooltipStatSet[];
  qualityStats?: GemTooltipStatLine[];
  /** PoE 2 젬링 리저네어(Gemling Legionnaire) 전용 20% 추가 퀄리티 효과 */
  altQualityStats?: GemTooltipStatLine[];
  secondary?: GemTooltipData | null;
  flavourText?: string[];
}

export interface GemEntry {
  name: string;
  level: number;
  quality: number;
  skillPart?: number;
  parts?: string[];
  enabled: boolean;
  count?: number;
  support: boolean;
  supported?: boolean;
  isGem?: boolean;
  color?: GemSocketColor;
  iconUrl?: string | null;
  tooltip?: GemTooltipData | null;
  exceptional?: boolean;
  gemFamily?: string[];
  isLineage?: boolean;
  sourcePassive?: number;
  sourceSlot?: string;
  error?: string;
}

export interface SkillGemPatch {
  group: number;
  index: number;
  name?: string | null;
  support?: boolean;
  level?: number;
  quality?: number;
  enabled?: boolean;
  count?: number;
  skillPart?: number;
}

export interface CompatibleSupportEntry {
  name: string;
  support?: boolean;
  color?: GemSocketColor;
  iconUrl?: string | null;
  compatible: boolean;
  reason?: "incompatible" | "already_socketed" | "same_family" | "lineage_limit" | string | null;
  isLineage?: boolean;
  gemFamily?: string[];
  tier?: number | null;
  tags?: string[];
  description?: string | null;
}

export interface CompatibleSupportsResponse {
  groupIndex: number;
  activeSkillName?: string | null;
  reason?: string | null;
  supports: CompatibleSupportEntry[];
  acceptsActiveGems?: boolean;
  metaSupports?: string[];
  compatibleActives?: CompatibleSupportEntry[];
}

export type WeaponSetNumber = 1 | 2 | 3;
export type WeaponSetAllocMode = 0 | 1 | 2 | 3;

export interface SkillGroupWeaponSets {
  configured: WeaponSetNumber[];
  effective: WeaponSetNumber[];
  active: WeaponSetNumber | null;
  locked: boolean;
  inactiveReason?: string | null;
}

export interface SkillGroup {
  index: number;
  label: string;
  slot?: string;
  enabled: boolean;
  includeInFullDPS: boolean;
  mainActiveSkill: number;
  source?: string;
  noSupports?: boolean;
  weaponSets?: SkillGroupWeaponSets;
  gems: GemEntry[];
}

export interface ItemProperties {
  armour?: number;
  evasion?: number;
  energyShield?: number;
  ward?: number;
  blockChance?: number;
  physicalMin?: number;
  physicalMax?: number;
  fireMin?: number;
  fireMax?: number;
  coldMin?: number;
  coldMax?: number;
  lightningMin?: number;
  lightningMax?: number;
  chaosMin?: number;
  chaosMax?: number;
  critChance?: number;
  attackRate?: number;
  weaponRange?: number;
  reloadTime?: number;
  lifeTotal?: number;
  manaTotal?: number;
  duration?: number;
  chargesUsed?: number;
  chargesMax?: number;
}

export interface ItemSocketEntry {
  color: "R" | "G" | "B" | "W" | "A" | string;
  group: number;
}

export interface ItemRequirements {
  level?: number;
  str?: number;
  dex?: number;
  int?: number;
}

export interface GrantedPassiveInfo {
  id: number;
  name: string;
  type: string;
  stats: string[];
}

export interface JewelRadiusInfo {
  nodeId: number;
  inner: number;
  outer: number;
  label: string;
  active: boolean;
  allocatableNodeIds?: number[];
}

export type ItemRollSection = "enchant" | "implicit" | "explicit";

export interface ItemRollRange {
  min: number;
  max: number;
  sign?: string;
  decimals: number;
}

export interface ItemRollLine {
  section: ItemRollSection;
  index: number;
  line: string;
  appliedLine: string;
  minLine?: string;
  maxLine?: string;
  range: number;
  ranges: ItemRollRange[];
  fromCatalogue?: boolean;
}

export interface ItemModRollPatch {
  section: ItemRollSection;
  index: number;
  range: number;
}

export interface ItemSummary {
  flavourText?: string[];
  flavourTextKo?: string[];
  id?: number;
  name: string;
  title?: string;
  baseName?: string;
  craftBase?: string | null;
  type?: string;
  rarity: string;
  iconUrl?: string | null;
  quality?: number;
  itemLevel?: number;
  corrupted?: boolean;
  mirrored?: boolean;
  synthesised?: boolean;
  influences?: string[];
  sockets?: ItemSocketEntry[];
  properties?: ItemProperties;
  requirements?: ItemRequirements;
  runeSockets?: number;
  maxRuneSockets?: number;
  runes?: string[];
  runeIcons?: Array<string | null>;
  runeModifiers?: string[];
  unsupportedLines?: string[];
  enchantModifiers?: string[];
  implicits?: string[];
  explicits?: string[];
  rollLines?: ItemRollLine[];
  variant?: string | null;
  variants?: string[];
  altVariantSlots?: number;
  altVariants?: string[];
  variantGroups?: Record<string, number>;
  choices?: {
    groups?: Record<string, number[]>;
  };
  grantedNodeIds?: number[];
  grantedPassives?: GrantedPassiveInfo[];
  jewelRadius?: JewelRadiusInfo | null;
  jewelRadii?: JewelRadiusInfo[];
  raw?: string;
}

export interface SlotEntry {
  name: string;
  kind: "equipment" | "flask" | "charm" | "coin" | "jewel" | "abyssal";
  active: boolean;
  allocated?: boolean;
  nodeId?: number;
  parent?: string;
  weaponSet?: WeaponSetNumber;
  available?: boolean;
  flaskActive?: boolean;
  flaskApplied?: boolean;
  minUptime?: number;
  avgUptime?: number;
  slotMeta?: SlotMeta | null;
  item?: ItemSummary;
}

/** 인게임 Ctrl+C 아이템 텍스트를 장착 전에 비교하는 요청 (`POST /api/sessions/{sid}/items/compare`) */
export interface ItemCompareRequest {
  itemText: string;
  /** 비우면 서버가 아이템에 맞는 슬롯을 고른다 */
  slot?: string;
}

export interface ItemCompareStats {
  dps: number;
  ehp: number;
  life: number;
  es: number;
  fireRes: number;
  coldRes: number;
  lightningRes: number;
  chaosRes: number;
}

export interface ClipboardNormalizationLine {
  original: string;
  normalized: string | null;
  statId?: string | null;
  status: "ok" | "unknown" | "ambiguous";
  reason?: string | null;
}

export type DetectedClipboardLang = LocaleId | "unknown";

export interface ClipboardNormalizationReport {
  detectedLang: DetectedClipboardLang;
  usedStatBridge?: boolean;
  status: "ok" | "partial" | "blocked";
  copyMode?: "advanced" | "basic";
  blockCategory?: string;
  reasonCode?: string;
  normalizedRaw?: string | null;
  lines: ClipboardNormalizationLine[];
  unresolvedLines: string[];
}

export interface ItemCompareResponse {
  slot: string;
  candidateSlots: string[];
  /** 붙여넣은 아이템: 장비 탭과 같은 ItemSummary에 비교한 원문(rawText)과 옵션 줄(mods)을 더한 것 */
  item: ItemSummary & { rawText: string; mods?: string[] };
  /** 그 슬롯에 지금 장착된 아이템 (비어 있으면 null) */
  currentItem: ItemSummary | null;
  before: ItemCompareStats;
  after: ItemCompareStats;
  delta: ItemCompareStats & { dpsPct: number | null; ehpPct: number | null };
  /** 이 아이템을 장착하면 비워지는 다른 슬롯 */
  displaced: string[];
  /** 한국어 클립보드 입력 시 서버가 수행한 한→영 정규화 감사 정보 */
  normalization?: ClipboardNormalizationReport | null;
}

export type CraftRarity = "NORMAL" | "MAGIC" | "RARE";

export interface CraftAffixEntry {
  mod: string;
  range?: number;
}

export interface CraftSpec {
  base: string;
  rarity?: CraftRarity;
  itemLevel?: number;
  name?: string;
  prefixes?: CraftAffixEntry[];
  suffixes?: CraftAffixEntry[];
}

export interface CraftAffixOption {
  id: string;
  type: "Prefix" | "Suffix";
  group?: string | null;
  family: string;
  level: number;
  lines: string[];
}

export interface CraftAffixesResponse {
  slot: string;
  revision: number;
  prefixes: { limit: number; used: number };
  suffixes: { limit: number; used: number };
  affixes: CraftAffixOption[];
  item: ItemSummary;
}

export interface CraftPreviewResponse {
  slot: string;
  revision: number;
  item: ItemSummary;
  currentItem: ItemSummary | null;
  before: ItemCompareStats;
  after: ItemCompareStats;
  delta: ItemCompareStats & { dpsPct: number | null; ehpPct: number | null };
  displaced: string[];
}

/** 다중 슬롯 비파괴 비교용 저항 부족/초과 요약 (`POST /api/sessions/{sid}/items/compare-slots`) */
export interface ResistGapMetric {
  missing: number | null;
  overCap: number | null;
}

export interface ResistGapSnapshot {
  fire: ResistGapMetric;
  cold: ResistGapMetric;
  lightning: ResistGapMetric;
  chaos: ResistGapMetric;
}

export interface ResistGapSummary {
  before: ResistGapSnapshot;
  after: ResistGapSnapshot;
}

export interface SlotCompareMinimalItem {
  name: string;
  base?: string | null;
  rarity?: string | null;
}

export interface SlotCompareEntry {
  slot: string;
  ok: boolean;
  errorCode?: string | null;
  errorMessage?: string | null;
  before: ItemCompareStats | null;
  after: ItemCompareStats | null;
  delta: (ItemCompareStats & { dpsPct: number | null; ehpPct: number | null }) | null;
  resistGap: ResistGapSummary | null;
  displaced: string[];
  item: SlotCompareMinimalItem | null;
  currentItem: SlotCompareMinimalItem | null;
}

export interface ItemCompareSlotsRequest {
  raw: string;
  expectedRevision?: number;
  slots?: string[];
  maxSlots?: number;
  noInputCache?: boolean;
}

export interface ItemCompareSlotsResponse {
  revision: number;
  game: GameId;
  treeVersion?: string | null;
  normalization: ClipboardNormalizationReport;
  candidateSlots: string[];
  results: SlotCompareEntry[];
}

/** 합법 공개 리그 참고 시세 조회 (`GET /api/economy/{game}/lookup`, poe.ninja 기반) */
export type EconomyLookupKind = "unique" | "exchange";

export interface EconomyLookupItem {
  name: string;
  baseType?: string | null;
  variant?: string | null;
  links?: number | null;
  corrupted?: boolean | null;
  kind: EconomyLookupKind;
  divineValue: number | null;
  exaltedValue?: number | null;
  chaosValue: number | null;
  /** 고유(unique) 전용 매물 수 — 교환 품목 거래량과 혼동하지 않는다 */
  listingCount: number | null;
  /** 화폐·룬·영혼핵 등 교환(exchange) 품목 전용 거래액 지표(기준 화폐 환산) */
  volumePrimaryValue: number | null;
  lowSample: boolean;
  /** 최근 7일 시세 변동률(%) — poe.ninja sparkline.totalChange */
  priceChange7d?: number | null;
  /** 최근 7일 상대 시세 추이 포인트 배열 */
  sparkline?: number[] | null;
}

export interface EconomyVariantQuote {
  variant?: string | null;
  links?: number | null;
  corrupted?: boolean | null;
  divineValue: number | null;
  exaltedValue?: number | null;
  chaosValue: number | null;
  listingCount: number | null;
  lowSample: boolean;
}

export interface EconomyLookupResponse {
  available: boolean;
  source: string;
  game: GameId;
  league: string | null;
  /** Unix 초 단위 시각 */
  checkedAt: number | null;
  /** Unix 초 단위 시각 */
  sourceUpdatedAt: number | null;
  stale: boolean;
  warning?: string | null;
  item: EconomyLookupItem | null;
  /** 동일 고유명의 변형(variant)·링크(5L/6L 등)별 참고 시세 후보 */
  variants?: EconomyVariantQuote[];
}

export interface EconomyLeaguesResponse {
  game: GameId;
  defaultLeague: string | null;
  leagues: string[];
}

/** 시스템 브라우저 기반 Tauri 2 오버레이 기기 페어링 승인 및 연결 기기 관리 DTO */
export interface OverlayPairingInfoResponse {
  userCode: string;
  deviceName: string;
  status: "pending" | "approved" | "denied" | "expired" | "consumed" | string;
  expiresAt: number;
  user: AuthUser;
  builds: AccountBuildEntry[];
}

export interface OverlayPairingApproveResponse {
  status: "approved" | "denied";
}

export interface OverlayDeviceRecord {
  tokenId: string;
  deviceName: string;
  sessionId: string | null;
  buildName?: string | null;
  game?: GameId | null;
  createdAt: number;
  lastUsedAt?: number | null;
  expiresAt: number;
}

export interface OverlayDevicesListResponse {
  devices: OverlayDeviceRecord[];
}

export interface SessionHistoryInfo {
  canUndo: boolean;
  canRedo: boolean;
  undoCount: number;
  redoCount: number;
  undoAction?: string | null;
  redoAction?: string | null;
  revision?: number;
}

export type MeasurabilityStatus =
  | "data_only"
  | "unmodelled_lines"
  | "modelled"
  | "verified"
  | "diverged";

export interface BuildMeasurabilitySummary {
  status: MeasurabilityStatus;
  unmodelledLineCount: number;
  unmodelledSources?: string[];
  unmodelledLines?: string[];
}

export interface PatchImpactChange {
  field?: string;
  direction?: "buff" | "nerf" | "adjusted" | "added" | "removed" | string;
  kind?: "modified" | "added" | "removed" | string;
  before?: string | number | null;
  after?: string | number | null;
  numericDelta?: number | null;
  numericPct?: number | null;
  ko?: {
    field?: string;
    before?: string;
    after?: string;
    delta?: string;
    hideRawDelta?: boolean;
    source?: string;
  };
}

export interface PatchImpactEntry {
  category: "items" | "gems" | "passives";
  id: string;
  name: string;
  nameKo?: string | null;
  iconUrl?: string | null;
  direction: "buff" | "nerf" | "adjusted" | "added" | "removed" | string;
  source: "client_1_0" | "snapshot_diff" | string;
  slot?: string;
  rarity?: string;
  groupIndex?: number;
  enabled?: boolean;
  support?: boolean;
  nodeId?: number | string;
  kind?: string;
  ascendancy?: string | null;
  changes: PatchImpactChange[];
}

export interface PatchImpactSnapshot {
  snapshotId: string;
  label: string;
  pobVersion?: string;
  treeVersion?: string;
  capturedAt?: number | null;
  gameVersion?: string | null;
  displayLabelKo?: string;
  displayLabelEn?: string;
}

export interface PatchImpactReport {
  game: GameId;
  available: boolean;
  reason?: string;
  snapshots: PatchImpactSnapshot[];
  transition: {
    fromSnapshotId?: string;
    toSnapshotId?: string;
    fromLabel?: string;
    toLabel?: string;
    displayRangeKo?: string;
    displayRangeEn?: string;
    technicalRange?: string;
  } | null;
  clientGemTransition: {
    fromLabel?: string;
    toLabel?: string;
    displayRangeKo?: string;
    displayRangeEn?: string;
    technicalRange?: string;
  } | null;
  counts: {
    buff: number;
    nerf: number;
    adjusted: number;
    added: number;
    removed: number;
    total: number;
  };
  affected: {
    items: PatchImpactEntry[];
    gems: PatchImpactEntry[];
    passives: PatchImpactEntry[];
  };
  measurability: BuildMeasurabilitySummary;
}

export interface CharacterRuneChoice {
  name: string;
  lines: string[];
  levelReq?: number | null;
  limit?: string | number | null;
  iconUrl?: string | null;
}

export interface CharacterRuneSlot {
  name: string;
  rune: string | null;
  lines: string[];
  iconUrl?: string | null;
  choices?: CharacterRuneChoice[];
}

export interface CharacterRunesState {
  active: boolean;
  slots: CharacterRuneSlot[];
}

export interface BuildState {
  sessionId: string;
  game: GameId;
  history?: SessionHistoryInfo;
  importNotice?: {
    kind: "poe2_build_planner";
    allocatedPassives: number;
    skippedPassives: number;
    importedSkills: number;
    skippedSkills: number;
    equippedUniques: number;
    rareSlotNotes: number;
  };
  profile: {
    equipmentSlots: string[];
    flaskSlots: string[];
    charmSlots: string[];
    coinSlots?: string[];
    hasClusters: boolean;
    hasSpirit: boolean;
    hasRunes: boolean;
    hasBloodline: boolean;
    equipmentLinksSkills: boolean;
    maxSupports: number;
  };
  summary: {
    name: string;
    className: string;
    ascendClassName: string;
    secondaryAscendClassName?: string;
    level: number;
    treeVersion: string;
    points: Record<string, number>;
    activeWeaponSet?: WeaponSetNumber;
    calculationWeaponSet?: WeaponSetNumber;
    weaponSetCount?: 2 | 3;
    measurability?: BuildMeasurabilitySummary;
  };
  mainSkill: {
    name?: string;
    disabled?: boolean;
    disableReason?: string;
    minion?: boolean;
  };
  stats: Record<string, number | string>;
  warnings: {
    blocking: string[];
    advice: string[];
  };
  validation: {
    canBePlayedAsCalculated: boolean;
    findings: Finding[];
    assumptions: Array<Record<string, unknown>>;
    unmodelled: Record<string, string[]>;
    emptySlots: string[];
    charms: Array<Record<string, unknown>>;
  };
  skills: {
    mainSocketGroup: number;
    groups: SkillGroup[];
    maxLineageCount?: number;
    usedLineageCount?: number;
    skillSlots?: number;
    usedSkillSlots?: number;
  };
  slots: SlotEntry[];
  characterRunes?: CharacterRunesState;
  tree: {
    treeVersion: string;
    allocatedIds: number[];
    masterySelections: Record<string, number>;
    weaponSets?: Record<string, WeaponSetNumber>;
    dormantWeaponSets?: Record<string, WeaponSetNumber>;
    attributeChoices?: Record<string, { name: string; icon?: string | null; stats?: string[] }>;
    /** PoE2 선택형 전직 노드(isMultipleChoiceVariant)에서 현재 선택된 효과 ID와 표시 정보 */
    variantChoices?: Record<string, TreeVariantChoice>;
    activeWeaponSet?: WeaponSetNumber;
    weaponSetCount?: 2 | 3;
    hasDynamicNodes: boolean;
    points: Record<string, number>;
  };
  config: {
    activeSetId?: string;
    activeSetTitle?: string;
    values?: Record<string, unknown>;
    changed: Record<string, unknown>;
    customMods: string;
    customModsBlocks?: CustomModBlock[];
    placeholders?: Record<string, unknown>;
    visibleOptionIds?: string[];
    disabledOptionIds?: string[];
    conditionChecks?: ConfigConditionCheck[];
  };
  presets?: BuildPresetsState;
}

// 패시브 트리 배치 동기화(클라이언트 0ms 즉시 예측 후 450ms 디바운스 일괄 전송)
export interface TreeBatchOp {
  action: "allocate" | "deallocate";
  nodeId: number;
  attribute?: string;
  attributeIndex?: number;
  weaponSet?: WeaponSetAllocMode;
  masteryEffect?: number;
  variantEffect?: number;
}

export interface TreeBatchRequest {
  expectedRevision: number;
  ops: TreeBatchOp[];
}

export interface TreeSyncStatus {
  /** 서버 확정 대기 중인 로컬 트리 변경 건수 (대기열 + 송신 중) */
  pendingCount: number;
  /** 서버로 배치 동기화 요청을 송신 중인지 여부 */
  syncing: boolean;
  /** 503 혼잡 재시도 대기 남은 초 (0이면 재시도 대기 없음) */
  retryInSec: number;
}

// PoB 통합 로드아웃(Loadouts) 및 탭별 다중 스펙·세트 목록
export interface BuildLoadoutEntry {
  name: string;
  rawName: string;
  specId?: number | null;
  skillSetId?: number | null;
  itemSetId?: number | null;
  configSetId?: number | null;
}

export interface BuildTreeSpecEntry {
  id: number;
  title: string;
  active: boolean;
  className?: string;
  ascendClassName?: string;
  treeVersion?: string;
  nodeCount?: number;
}

export interface BuildSkillSetEntry {
  id: number;
  title: string;
  active: boolean;
  groupCount?: number;
}

export interface BuildNamedSetEntry {
  id: number;
  title: string;
  active: boolean;
}

export interface BuildPresetsState {
  activeLoadout: string | null;
  activeLoadoutRaw?: string | null;
  loadouts: BuildLoadoutEntry[];
  treeSpecs: BuildTreeSpecEntry[];
  activeTreeSpecId: number | null;
  skillSets: BuildSkillSetEntry[];
  activeSkillSetId: number | null;
  itemSets: BuildNamedSetEntry[];
  activeItemSetId: number | null;
  configSets: BuildNamedSetEntry[];
  activeConfigSetId: number | null;
}

export interface SelectPresetRequest {
  loadout?: string;
  treeSpecId?: number;
  skillSetId?: number;
  itemSetId?: number;
  configSetId?: number;
}

export type PresetScope = "loadout" | "tree" | "skill" | "item" | "config";
export type PresetManageAction = "create" | "duplicate" | "rename" | "delete";

export interface ManagePresetRequest {
  scope: PresetScope;
  action: PresetManageAction;
  name?: string;
  targetId?: number;
  targetLoadout?: string;
  keepClass?: boolean;
  activate?: boolean;
  expectedRevision?: number;
}

export interface ConfigConditionCheck {
  var: string;
  label: string;
  conditions: string[];
  surrounded?: {
    minimum_enemies?: number;
    radius_metres?: number;
    enemy_distance_metres?: number;
    sources?: string[];
  };
}

export interface CustomModBlock {
  index?: number;
  title: string;
  enabled: boolean;
  text: string;
}

export interface CustomModLineError {
  blockIndex?: number;
  lineNumber: number;
  text: string;
}

export interface ConfigOptionChoice {
  value: string | number | boolean;
  label: string;
}

export interface ConfigOptionEntry {
  optionId?: string;
  var: string;
  label: string;
  type: string;
  section?: string;
  subSection?: string | null;
  tooltip?: string | null;
  hasDynamicTooltip?: boolean;
  sharedVar?: boolean;
  default?: unknown;
  choices?: ConfigOptionChoice[];
  list?: Array<{ val: string | number | boolean; label: string }>;
}

export interface ConfigLocalizationEntry {
  label?: string;
  labelSource?: "curated" | "template" | "official" | "mt" | "en" | string;
  tooltip?: string;
  tooltipSource?: "curated" | "template" | "official" | "mt" | "en" | string;
  choices?: Record<string, string>;
}

export interface ConfigLocalizationPack {
  fingerprint?: string;
  sections?: Record<string, string>;
  subSections?: Record<string, string>;
  options?: Record<string, ConfigLocalizationEntry>;
}

export interface TreeAttributeOption {
  index: number;
  name: string;
  icon?: string | null;
  stats: string[];
  /** 이 선택지를 여는 노드 ID 목록(PoE2 0.4/0.5 트리의 피해·방어·비용 효율). 하나라도 할당되어야 고를 수 있다. */
  unlockedBy?: number[];
}

export interface TreeSwitchableOption {
  id?: number;
  name: string;
  icon?: string | null;
  stats: string[];
}

export interface TreeVariantOption {
  effectId: number;
  name: string;
  icon?: string | null;
  stats: string[];
}

export interface TreeVariantChoice {
  effectId: number;
  name: string;
  icon?: string | null;
  stats?: string[];
}

export interface TreeMasteryEffectOption {
  id: number;
  stats: string[];
}

export interface TreeLayoutNode {
  id: number;
  x: number;
  y: number;
  type: string;
  name: string;
  stats: string[];
  ascendancy: string | null;
  linked: number[];
  arcs?: Record<number, { orbitX: number; orbitY: number }>;
  group: number | null;
  orbit: number | null;
  icon?: string | null;
  iconKey?: string | null;
  activeIcon?: string | null;
  inactiveIcon?: string | null;
  activeEffectImage?: string | null;
  isAscendancyStart?: boolean;
  isAttribute?: boolean;
  attributeOptions?: TreeAttributeOption[];
  /** PoE2 직업·전직별 분기 노드(isSwitchable)의 선택된 변형 노드 ID (한국어 사전 ID 매칭용) */
  variantId?: number;
  /** PoE2 직업·전직별 분기 시작/어센던시 노드 변형 테이블 (키: className 또는 ascendancyName) */
  switchableOptions?: Record<string, TreeSwitchableOption>;
  /** PoE2 1.0 선택형 전직 노드(isMultipleChoiceVariant)의 선택지 목록 및 활성 effectId */
  variantOptions?: TreeVariantOption[];
  variantEffect?: number;
  /** 선행 선택형 전직 노드의 선택 결과에 따라 표시·할당이 제한되는 조건부 노드 */
  variantRequirement?: { nodeId: number; effectId?: number };
  /** PoE2/PoE1 다중 선택(무료 옵션 포함) 노드 및 선택 옵션 여부 */
  isMultipleChoice?: boolean;
  isMultipleChoiceOption?: boolean;
  /** PoE1 숙련 노드의 선택 가능한 숙련 효과 목록 */
  masteryEffects?: TreeMasteryEffectOption[];
  containsJewelSocket?: boolean;
  frameKey?: string | null;
  frame?: string | null;
  /** PoE2 조건부 히든 노드: 이 노드들이 모두 할당돼야 보이고 할당할 수 있다 (PoB2 unlockConstraint.nodes) */
  unlockConstraint?: { ascendancy?: string; nodes: number[] };
  unlockConstraintNodes?: number[];
  /** 해금 조건을 가진 전직 이름 (예: Oracle의 The Unseen Path) */
  unlockConstraintAscendancy?: string;
  /** 포인트 소모 없이 무료 할당되는 특수 노드 (예: Sacred Unity, Sanguimancy) */
  isFreeAllocate?: boolean;
  /** 반경 주얼 효과가 적용되지 않는 불길한 주얼 소켓 (예: Voices, Zarokh's Gift) */
  sinister?: boolean;
  /** 패시브 트리에 연결되지 않고 성유(주입)로만 부여되는 히든 성유 전용 노드 */
  isAnointOnly?: boolean;
  /** 주입 재료의 네이티브 순서와 중복을 그대로 유지한다. */
  recipe?: string[];
  flavourText?: string[];
}

export interface TreeAscendancyBackdrop {
  name: string;
  asset: string;
  x: number;
  y: number;
  width: number;
  height: number;
  isSecondary?: boolean;
  replace?: string | null;
  replaceBy?: string | null;
  className?: string | null;
  kind?: "ascendancy" | "bloodline" | "classCenter" | string;
}

export interface TreeCenterPortrait {
  x: number;
  y: number;
  width: number;
  height: number;
  defaultAsset?: string | null;
  ascendancyAssets?: Record<string, string>;
  bgAsset?: string | null;
  bgWidth?: number | null;
  bgHeight?: number | null;
  activeAsset?: string | null;
  activeWidth?: number | null;
  activeHeight?: number | null;
  startAngle?: number | null;
}

export interface TreeGroupBackdrop {
  x: number;
  y: number;
  asset: string;
  isHalf?: boolean;
}

export interface TreeClassBackdrop {
  asset: string;
  x: number;
  y: number;
}

export interface TreeLayout {
  game: GameId;
  treeVersion: string;
  characterClasses: GameCatalogue["classes"];
  nodes: TreeLayoutNode[];
  ascendancies?: TreeAscendancyBackdrop[];
  centerPortraits?: Record<string, TreeCenterPortrait>;
  groupCenters?: Record<number, { x: number; y: number }>;
  groups?: TreeGroupBackdrop[];
  classBackdrops?: Record<string, TreeClassBackdrop>;
}

export interface TreeSpriteRect {
  sheet: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface TreeAssetManifest {
  game: GameId;
  treeVersion: string;
  sheets: Record<string, string>;
  sheetVersions?: Record<string, string>;
  oils?: Record<string, TreeSpriteRect & { sheetW: number; sheetH: number }>;
  icons: Record<
    string,
    {
      active?: TreeSpriteRect | null;
      inactive?: TreeSpriteRect | null;
      connected?: TreeSpriteRect | null;
      selected?: TreeSpriteRect | null;
    }
  >;
  frames: Record<
    string,
    {
      alloc?: TreeSpriteRect | null;
      unalloc?: TreeSpriteRect | null;
      canAlloc?: TreeSpriteRect | null;
    }
  >;
  ascendancies?: Record<string, TreeSpriteRect>;
  backgrounds?: Record<string, TreeSpriteRect>;
  ascendancyFrames?: Record<
    string,
    {
      small?: { alloc?: TreeSpriteRect | null; unalloc?: TreeSpriteRect | null; canAlloc?: TreeSpriteRect | null };
      large?: { alloc?: TreeSpriteRect | null; unalloc?: TreeSpriteRect | null; canAlloc?: TreeSpriteRect | null };
    }
  >;
}

export interface EquipmentChangeItem {
  slot: string;
  kind?: string;
  before?: { name?: string; title?: string; baseName?: string; runes?: string[]; raw?: string } | null;
  after?: { name?: string; title?: string; baseName?: string; runes?: string[]; raw?: string } | null;
}

export interface VariantResult {
  id: "safe" | "balanced" | "endgame" | string;
  scope: string;
  improved: boolean;
  reason?: string | null;
  stats: Record<string, number | string | null>;
  delta: Record<string, number | string | null>;
  nonfinite?: Record<string, string>;
  changes: {
    tree?: { allocated?: number[]; refunded?: number[]; refunded_points?: number };
    equipment?: EquipmentChangeItem[];
    supports?: { before?: string[]; after?: string[]; added?: string[]; removed?: string[] };
    auxiliary_skills?: { added?: Array<Record<string, unknown>>; removed?: Array<Record<string, unknown>> };
    gems?: {
      added?: Array<{ label?: string | null; slot?: string | null; gems?: Array<{ name: string }> }>;
      removed?: Array<{ label?: string | null; slot?: string | null; gems?: Array<{ name: string }> }>;
    };
    runes?: Array<{ slot: string; before?: string[]; after?: string[] }>;
  };
  warnings: string[];
  findings?: Finding[];
  spent_divines: number | null;
  purchases?: Array<Record<string, unknown>>;
  code: string;
}

export type RecommendDirectionId = "balanced" | "damage" | "defence" | "sustain" | "efficiency";
export type RecommendMode = "single" | "variants";

export interface RecommendDirectionEvidence {
  label: string;
  value: number;
  unit: string;
  kind: "baseline" | "probe";
}

export interface RecommendDirection {
  id: "damage" | "defence" | "sustain" | "efficiency" | string;
  title: string;
  basis: string;
  targets: string[];
  evidence: RecommendDirectionEvidence[];
}

export interface RecommendRequestOptions {
  direction?: RecommendDirectionId;
  mode?: RecommendMode;
  maxDivines?: number;
  maxItemDivines?: number;
  pricesPath?: string;
  pricesData?: Record<string, unknown>;
}

export interface RecommendResponse {
  game: GameId;
  mode?: RecommendMode;
  direction?: RecommendDirectionId;
  original: {
    code: string;
    damageStat?: string;
    stats: Record<string, number | string | null>;
    nonfinite?: Record<string, string>;
    warnings: string[];
    findings?: Finding[];
  };
  variants: VariantResult[];
  directions?: RecommendDirection[];
}

export interface RecommendJobSnapshot {
  jobId: string;
  sessionId: string;
  game: GameId;
  status: "queued" | "running" | "finished" | "failed";
  queuePosition?: number | null;
  queueLength?: number | null;
  runningCount?: number | null;
  progress: Array<{
    seq: number;
    event: string;
    data: Record<string, unknown>;
    timestamp: number;
  }>;
  result: RecommendResponse | null;
  error: string | null;
}

export interface GameStatTemplateEntry {
  en: string;
  /** 기존 ko 번들 하위 호환 필드 */
  ko?: string;
  /** 다국어(ja 등) 공용 번역 템플릿 필드 */
  text?: string;
}

export interface GameLocalizationPack {
  game: GameId;
  lang: LocaleId;
  updatedAt: number;
  sources: string[];
  unavailableSources?: string[];
  nodesById?: Record<string, { name?: string; en?: string; stats?: string[] }>;
  nodeNames?: Record<string, string>;
  classes?: Record<string, string>;
  gems?: Record<string, string>;
  items?: Record<string, string>;
  statTemplates?: GameStatTemplateEntry[];
  exactStats?: Record<string, string>;
  config?: ConfigLocalizationPack;
}

export interface TempTranslateResponse {
  translations: Record<string, string>;
  source: string;
}

export interface GameCatalogue {
  game: GameId;
  info: Record<string, unknown>;
  classes: {
    classes: Array<{ name: string; ascendancies: Array<{ name: string; internalName: string }> }>;
    secondaryAscendancies?: Array<{ name: string; internalName: string }>;
  };
  gems: Array<{
    name: string;
    support: boolean;
    color?: GemSocketColor;
    iconUrl?: string | null;
    tags: string[];
    description?: string;
    gemFamily?: string[];
    isLineage?: boolean;
    fromItem?: boolean;
    fromTree?: boolean;
    tier?: number;
    minEngraveLevel?: number;
  }>;
  uniques: Array<{
    title: string;
    baseName: string;
    type: string;
  }>;
  configOptions: ConfigOptionEntry[];
  configPresets?: Array<{
    id: string;
    labelKo: string;
    labelEn: string;
    descriptionKo?: string;
    descriptionEn?: string;
  }>;
}

// 씬(Sin) 코파일럿 어드바이저 표시 모드 및 요청·응답 타입
export type SinMood = "idle" | "thinking" | "recommend" | "warning";
export type SinPresenceMode = "hidden" | "compact" | "companion";

export interface SinCommandSpec {
  slash: string;
  intent: string;
  label: string;
  example: string;
  tabs?: Array<"tree" | "skills" | "items" | "config" | "calcs">;
}

export interface SinCommandsResponse {
  commands: SinCommandSpec[];
}

export interface SinEvidence {
  sources?: string[];
  assumptions?: string[];
  limitations?: string[];
}

export interface SinCoverageMetric {
  metric: string;
  value: number;
  unit: string;
}

export interface SinCoverageUnmodelled {
  source: string;
  mechanic: string;
  affectedMetrics: string[];
  slot?: string;
  supported?: boolean;
}

export interface SinCoverageData {
  skill: string;
  main: boolean;
  computed: SinCoverageMetric[];
  assumedByConfig: Record<string, unknown>;
  unmodelled: SinCoverageUnmodelled[];
  unmodelledCount?: number;
}

export interface SinCadenceResource {
  costPerUse: number;
  maximum?: number | null;
  available?: number | null;
  canPayOnce?: boolean | null;
  pobPerSecond?: number | null;
  averagePerSecond?: number | null;
}

export interface SinCadenceIgnite {
  durationSec?: number;
  maxUptime?: number;
  gapSec?: number;
  pobDPS?: number;
  pobActiveStacks?: number;
  intervalDPS?: number;
  unmodelled?: string;
}

export interface SinCadenceSingleDot {
  durationSec: number;
  applicationIntervalSec: number;
  maxUptime: number;
  gapSec: number;
  pobDPS: number;
  intervalDPS: number;
  pobDurationUptimePct?: number;
}

export interface SinCadenceData {
  requestedIntervalSec: number | null;
  cooldownSec: number;
  effectiveIntervalSec: number | null;
  costBasis: string;
  scope: string;
  uptimeBasis?: string;
  resources: Record<string, SinCadenceResource>;
  ignite?: SinCadenceIgnite;
  singleDot?: SinCadenceSingleDot;
}

export type SinApplyPayload =
  | { type: "allocate_node"; nodeId: number }
  | { type: "deallocate_node"; nodeId: number }
  | {
      type: "patch_gem";
      group: number;
      index: number;
      name?: string | null;
      support?: boolean;
    }
  | { type: "equip_anoint"; slot: string; anoint: string }
  | { type: "patch_config"; values: Record<string, unknown> }
  | {
      type: "patch_character";
      className?: string;
      ascendancy?: string;
      bloodline?: string;
      level?: number;
      activeWeaponSet?: WeaponSetNumber;
    }
  | { type: "open_tab"; tab: "tree" | "skills" | "items" | "config" | "calcs" };

export interface SinRecommendation {
  id?: string;
  kind:
    | "node"
    | "support"
    | "anoint"
    | "character"
    | "insight"
    | "mechanic"
    | "coverage"
    | "cadence";
  title: string;
  titleEn?: string | null;
  keywordId?: string | null;
  definitionLang?: "en" | "ko" | null;
  subtitle?: string | null;
  buildContext?: string | null;
  relatedKeywords?: Array<{ id: string; label: string }>;
  removeGem?: string | null;
  nodeId?: number | null;
  pathIds?: number[];
  points?: number | null;
  iconUrl?: string | null;
  severity?: "error" | "caution" | "info" | null;
  dpsDeltaPct?: number | null;
  ehpDeltaPct?: number | null;
  canApply?: boolean;
  autoApply?: boolean;
  applyPayload?: SinApplyPayload | null;
  evidence?: SinEvidence | null;
  coverageData?: SinCoverageData | null;
  cadenceData?: SinCadenceData | null;
}

export interface NodeStatDelta {
  key: string;
  label: string;
  before: number;
  after: number;
  delta: number;
  pct: number | null;
  unit?: "flat" | "pct" | "rate" | "sec" | "metres" | "mult" | string;
}

export interface NodeDeltaResponse {
  nodeId: number;
  action: "allocate" | "deallocate";
  reachable: boolean;
  points: number;
  pathIds: number[];
  reason?: string | null;
  unmodelledLines?: string[];
  inactiveLines?: string[];
  deltas: NodeStatDelta[];
}

export interface SinTreeOverlay {
  addIds: number[];
  refundIds: number[];
  rankedTargetIds?: number[];
  visible: boolean;
}

export interface KeywordEntry {
  id: string;
  termEn: string;
  termKo?: string | null;
  definitionEn: string;
  definitionKo?: string | null;
  aliasesEn?: string[];
  aliasesKo?: string[];
  autoMatch?: boolean;
}

export interface GameKeywordsPack {
  game: GameId;
  updatedAt: number;
  sources: string[];
  unavailableSources?: string[];
  ambiguousAliasesKo?: Record<string, string[]>;
  keywords: Record<string, KeywordEntry>;
}

export interface SinAskRequest {
  prompt: string;
  lang?: LocaleId;
  focus?: "auto" | "dps" | "ehp" | "balanced" | "sustain";
  source?: "user" | "chip" | "slash";
  intervalSec?: number;
  previousCards?: Array<{ id: string; kind: string; title: string }>;
}

export interface SinAskResponse {
  intent:
    | "nodes"
    | "supports"
    | "anoint"
    | "character"
    | "diagnose"
    | "overview"
    | "mechanic"
    | "coverage"
    | "cadence"
    | "config"
    | "meta"
    | "reference"
    | "help"
    | string;
  goal: "dps" | "ehp" | "balanced" | "sustain" | string;
  mood: SinMood;
  reply: string;
  measuredRevision?: number | null;
  referenceCardId?: string | null;
  ambiguousCandidates?: Array<{ label: string; prompt: string }>;
  summary?: {
    damageLabel?: string;
    damage?: number;
    ehp?: number;
    errorCount?: number;
    cautionCount?: number;
  };
  recommendations: SinRecommendation[];
  followups: string[];
}

// 버그 제보 및 기능 건의 요청·접수 영수증 타입
export type FeedbackKind = "bug" | "suggestion";

export interface FeedbackContextPayload {
  game?: GameId;
  sessionId?: string;
  buildName?: string;
  className?: string;
  ascendancy?: string;
  level?: number;
  treeVersion?: string;
  activeTab?: string;
  lang?: LocaleId;
  urlPath?: string;
  viewport?: string;
  userAgent?: string;
  shareCode?: string;
  recentErrors?: string[];
}

export interface FeedbackSubmitRequest {
  kind: FeedbackKind;
  title: string;
  description: string;
  contact?: string | null;
  context?: FeedbackContextPayload | null;
}

export interface FeedbackReceipt {
  id: string;
  kind: FeedbackKind;
  title: string;
  createdAt: number;
  hasShareCode: boolean;
}

// PoE 2 룬/소울코어 슬롯 후보 및 쌍수(Dual Wield) 슬롯 메타데이터
export interface SlotRuneEntry {
  name: string;
  type: string;
  lines: string[];
  levelReq: number;
  iconUrl?: string | null;
  limit?: string | number | null;
  isSocketBound?: boolean;
  canSocketInUniqueItems?: boolean;
  canSocketInJewellery?: boolean;
}

export interface SlotBaseEntry {
  name: string;
  baseName?: string;
  type: string;
  rarity?: string;
  allowedRarities?: CraftRarity[];
  weaponForm?: string | null;
  implicit?: string[];
  levelReq?: number;
  iconUrl?: string | null;
}

export interface SlotMeta {
  mainHandSlot?: string | null;
  canDualWield?: boolean;
  dualWieldActive?: boolean;
  allowedItemTypes?: string[];
  giantsBlood?: boolean;
  reasonCode?: "giants_blood_required" | "two_handed_main_hand" | "off_hand_gear_only" | string | null;
  reason?: string | null;
}

export type DualWieldMeta = SlotMeta;

// 운영자 전용 관리자 대시보드(/admin) API 계약
export type AdminAuthReason = "ok" | "unauthenticated" | "forbidden" | "oauth_unconfigured";

export interface AdminAuthStatus {
  authenticated: boolean;
  configured: boolean;
  reason?: AdminAuthReason;
  user?: AuthUser | null;
}

export interface AdminTrafficPoint {
  hour?: string;
  date?: string;
  uv: number;
  pv: number;
  recommends: number;
  imports: number;
}

export interface AdminFeatureUsage {
  name: string;
  count24h: number;
  count7d: number;
  uv24h: number;
  uv7d: number;
}

export interface AdminEngagement {
  activeUv24h: number;
  activeUv7d: number;
  activeMs24h: number;
  activeMs7d: number;
  tabs: {
    screen: string;
    views24h: number;
    views7d: number;
    uv24h: number;
    uv7d: number;
    activeMs24h: number;
    activeMs7d: number;
  }[];
}

export interface AdminDbSectionUsage {
  section: "items" | "gems" | "passives" | "socketables" | "history";
  views24h: number;
  list24h: number;
  detail24h: number;
  uv24h: number;
  views7d: number;
  poe1Views24h: number;
  poe2Views24h: number;
}

export interface AdminDbTrafficPoint {
  hour?: string;
  date?: string;
  views: number;
  uv: number;
  list: number;
  detail: number;
  fetches: number;
}

export interface AdminDbTopItem {
  game: GameId;
  section: "items" | "gems" | "passives" | "socketables";
  id: string;
  name: string;
  nameKo?: string | null;
  views24h: number;
  views7d: number;
}

export interface AdminDbFetchSummary {
  resource: "index" | "items" | "gems" | "socketables" | "history" | "diff";
  count24h: number;
  notModified24h: number;
  count7d: number;
  poe1Count24h: number;
  poe2Count24h: number;
}

export interface AdminCraftTrafficPoint {
  hour?: string;
  date?: string;
  visits: number;
  uv: number;
  actions: number;
  desecrate: number;
}

export interface AdminCraftActionUsage {
  event: string;
  count24h: number;
  count7d: number;
  uv24h: number;
}

export interface AdminCraftTopBase {
  name: string;
  nameKo?: string | null;
  count24h: number;
  count7d: number;
}

export interface AdminCraftTopTool {
  toolId: string;
  category: string;
  name: string;
  nameKo?: string | null;
  count24h: number;
  count7d: number;
}

export interface AdminCraftUsage {
  firstObservedAt: string | null;
  summary: {
    activeVisitors5m: number;
    todayVisits: number;
    todayUv: number;
    todayActions: number;
    visits24h: number;
    uv24h: number;
    actions24h: number;
    visits7d: number;
    uv7d: number;
    actions7d: number;
    desecrate24h: number;
    desecrate7d: number;
    simulations24h: number;
    simulations7d: number;
    imports24h: number;
    imports7d: number;
    mobileRatioPct24h: number;
  };
  hourly: AdminCraftTrafficPoint[];
  daily: AdminCraftTrafficPoint[];
  actions: AdminCraftActionUsage[];
  topBases: AdminCraftTopBase[];
  topTools: AdminCraftTopTool[];
}

export interface AdminDbUsage {
  firstObservedAt: string | null;
  summary: {
    todayViews: number;
    todayUv: number;
    views24h: number;
    uv24h: number;
    list24h: number;
    detail24h: number;
    views7d: number;
    uv7d: number;
    poe1Views24h: number;
    poe2Views24h: number;
    fetches24h: number;
    fetches304_24h: number;
    fetches7d: number;
    beaconMissPct24h: number;
  };
  sections: AdminDbSectionUsage[];
  hourly: AdminDbTrafficPoint[];
  daily: AdminDbTrafficPoint[];
  topItems: AdminDbTopItem[];
  fetches: AdminDbFetchSummary[];
}

export interface AdminCountryRankRow {
  code: string;
  active5m: number;
  todayUv: number;
  todayPv: number;
  uv24h: number;
  pv24h: number;
  events24h: number;
  uv7d: number;
  pv7d: number;
  uv14d: number;
  pv14d: number;
  sharePctToday: number;
  sharePct24h: number;
  sharePct7d: number;
  sharePct14d: number;
  poe1Events24h: number;
  poe2Events24h: number;
  lastSeenAt: string | null;
}

export type AdminClientKind = "web" | "mobile" | "desktop_app" | "desktop_overlay";
export type AdminClientFilter = "all" | "desktop" | "web" | "mobile";

export interface AdminDesktopAppVersionRow {
  version: string;
  uv24h: number;
  uv7d: number;
  events24h: number;
}

export interface AdminDesktopAppDailyPoint {
  date: string;
  uv: number;
  events: number;
  overlayEvents: number;
  mainEvents: number;
}

export interface AdminDesktopAppRecentRow {
  occurredAt: string | null;
  surface: "overlay" | "app";
  version: string | null;
  action: string;
  game: GameId | null;
  country: string | null;
}

export interface AdminDesktopAppOverview {
  activeVisitors5m: number;
  todayUv: number;
  uv24h: number;
  uv7d: number;
  events24h: number;
  events7d: number;
  sharePct24h: number;
  overlayEvents24h: number;
  mainWindowEvents24h: number;
  pairedDevicesTotal: number;
  pairedDevicesActive24h: number;
  pairedDevicesActive7d: number;
  downloadsToday?: number;
  downloads24h?: number;
  downloads7d?: number;
  downloadUv24h?: number;
  downloadUv7d?: number;
  versions: AdminDesktopAppVersionRow[];
  daily: AdminDesktopAppDailyPoint[];
  recent: AdminDesktopAppRecentRow[];
}

export interface AdminCountryRecentRow {
  occurredAt: string | null;
  country: string;
  action: string;
  game: GameId | null;
  mobile: boolean;
  clientKind?: AdminClientKind;
}

export interface AdminCountryUsage {
  firstObservedAt: string | null;
  summary: {
    activeCountries5m: number;
    countriesToday: number;
    countries24h: number;
    countries7d: number;
    countries14d: number;
    trackedUvToday: number;
    trackedUv24h: number;
    trackedUv7d: number;
    trackedUv14d: number;
    overseasRatioPct24h: number;
    overseasRatioPct7d: number;
  };
  ranking: AdminCountryRankRow[];
  recent: AdminCountryRecentRow[];
}

export interface AdminBotUsage {
  today: number;
  hits24h: number;
  hits7d: number;
  pageviews24h: number;
  dbViews24h: number;
  dbFetches24h: number;
}

export interface AdminOverview {
  realtime: {
    activeVisitors5m: number;
    liveEngines: number;
    persistedSessions: number;
    maxLiveEngines: number;
    /** 지금 요청을 실행 중인 세션 엔진 수 */
    busyEngines?: number;
    /** 추천 웜 풀에서 유휴 상태로 기다리는 엔진 수 */
    idleRecommendEngines?: number;
    /** 프로세스 전체 PoB 워커: 사용 중, 상한, 슬롯을 기다리는 요청 */
    workersActive?: number;
    workersLimit?: number;
    workersWaiting?: number;
    /** 유휴 세션 엔진을 반납하기까지의 시간(초) */
    sessionIdleTtlSec?: number;
    recommendRunning: number;
    recommendQueued: number;
    uptimeSec: number;
    memoryRssMb: number | null;
    games: { poe1: boolean; poe2: boolean };
    poe2Revision?: string | null;
  };
  summary: {
    todayUv: number;
    todayPv: number;
    uv24h: number;
    pv24h: number;
    uv7d: number;
    pv7d: number;
    mobileRatioPct: number;
    desktopRatioPct?: number;
    poe1Events: number;
    poe2Events: number;
    rateLimit429_24h: number;
    errors5xx_24h: number;
    /** 호버 미리보기(node-delta)가 계산 슬롯 포화로 거절된 503 server_busy 건수 */
    hoverBusy503_24h?: number;
    /** 계산 슬롯 혼잡 거절을 제외한 실제 장애 */
    failed5xx_24h?: number;
    busy503_24h?: number;
    translateBusy503_24h?: number;
    /** 구 서버에서 호버 혼잡 거절만 제외한 5xx 건수 */
    unexpectedErrors5xx_24h?: number;
  };
  hourly: AdminTrafficPoint[];
  daily: AdminTrafficPoint[];
  features: AdminFeatureUsage[];
  engagement?: AdminEngagement;
  dbUsage?: AdminDbUsage;
  craftUsage?: AdminCraftUsage;
  countries?: AdminCountryUsage;
  bots?: AdminBotUsage;
  desktopApp?: AdminDesktopAppOverview;
  userCounts?: AdminUserSummary;
  errorLogCounts?: AdminErrorLogCounts;
  updateWatchSummary?: AdminUpdateWatchSummary;
  feedbackCounts: {
    total: number;
    open: number;
    resolved: number;
    bugsOpen: number;
    suggestionsOpen: number;
  };
}

export type AdminUserStatus = "active" | "suspended";

export interface AdminUserSummary {
  total: number;
  active: number;
  suspended: number;
  admins?: number;
  activeSessions: number;
  new24h: number;
  new7d: number;
  activeLogin24h: number;
  accountBuilds?: number;
}

export interface AdminUserRow {
  userId: string;
  email: string;
  displayName: string;
  customName: boolean;
  avatarUrl: string | null;
  status: AdminUserStatus;
  isAdmin?: boolean;
  isDefaultAdmin?: boolean;
  suspendedReason: string | null;
  suspendedAt: number | null;
  adminNote: string | null;
  createdAt: number;
  lastLoginAt: number;
  activeSessions: number;
  lastSeenAt: number | null;
  buildCount: number;
}

export interface AdminUserSessionInfo {
  createdAt: number;
  lastSeenAt: number;
  expiresAt: number;
}

export interface AdminUserDetail extends AdminUserRow {
  sessions: AdminUserSessionInfo[];
}

export interface AdminUsersListResponse {
  summary: AdminUserSummary;
  items: AdminUserRow[];
  total: number;
  limit: number;
  offset: number;
  buildLimit: number;
}

export interface AdminUserDetailResponse {
  user: AdminUserDetail;
  builds: AccountBuildEntry[];
  buildLimit: number;
}

export interface AdminUserPatchPayload {
  displayName?: string;
  status?: AdminUserStatus;
  suspendedReason?: string | null;
  adminNote?: string | null;
  isAdmin?: boolean;
}

export type AdminFeedbackStatus = "open" | "resolved";

export interface AdminFeedbackRow {
  id: string;
  kind: FeedbackKind;
  status: AdminFeedbackStatus;
  title: string;
  game?: GameId | null;
  activeTab?: string | null;
  hasShareCode: boolean;
  hasContact?: boolean;
  createdAt: number;
}

export interface AdminFeedbackDetail extends AdminFeedbackRow {
  description: string;
  contact?: string | null;
  context?: FeedbackContextPayload | null;
}

// 공개 헬스체크(/api/health)에서 반환하는 실시간 서버 수용량 현황
export interface ServerCapacity {
  recommendRunning: number;
  recommendMaxConcurrent: number;
  recommendQueued: number;
  recommendMaxQueued: number;
  recommendFull: boolean;
  workersActive: number;
  workersLimit: number;
  workersWaiting: number;
  workersFull: boolean;
}

// 관리자 에러·이상 로그 탭(/admin/errors) API 계약
export type AdminErrorLevel = "error" | "warn";
export type AdminErrorCategory =
  | "server_error"
  | "capacity_busy"
  | "client_error"
  | "item_error"
  | "import_anomaly"
  | "bot_probe";

export interface AdminErrorLogCounts {
  total24h: number;
  serverErrors24h: number;
  itemErrors24h: number;
  importAnomalies24h: number;
  clientErrors24h: number;
  capacityBusy24h: number;
  botProbes24h?: number;
  desktop24h?: number;
}

export interface AdminErrorLogRow {
  id: number;
  occurredAt: string | null;
  level: AdminErrorLevel;
  category: AdminErrorCategory;
  code: string | null;
  statusCode: number | null;
  method: string | null;
  path: string | null;
  game: GameId | null;
  feature: string | null;
  country: string | null;
  mobile: boolean;
  clientKind?: AdminClientKind | null;
  appVersion?: string | null;
  sessionId: string | null;
  message: string;
  detail: Record<string, unknown> | null;
  /** 실패한 공식 인게임 아이템 정제 복사본(메모·고유 ID 제거, 7일 후 자동 파기) */
  itemClipboard?: string | null;
}

export interface AdminErrorLogsSummary {
  windowHours: number;
  total: number;
  serverErrors: number;
  clientErrors: number;
  itemErrors: number;
  importAnomalies: number;
  capacityBusy: number;
  botProbes?: number;
  topCodes: Array<{ code: string; count: number }>;
  hourly: Array<{
    hour: string;
    errors: number;
    warnings: number;
    anomalies: number;
  }>;
}

export interface AdminErrorLogsResponse {
  summary: AdminErrorLogsSummary;
  items: AdminErrorLogRow[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminSessionAnomalyClassStat {
  characterClass: string;
  emptyCount: number;
  totalCount: number;
  ratioPct: number;
}

export interface AdminSessionAnomalyRow {
  sessionId: string;
  game: GameId;
  createdAt: string | null;
  updatedAt: string | null;
  className: string;
  ascendancy: string;
  level: number | null;
  anomalyCodes: string[];
  summaryText: string;
  weapon2: string | null;
  otherWeapons: Record<string, string | null>;
  weapon1Skills: string[];
  disabledSkill: string | null;
  fromCharImport: boolean;
  weaponSetSwitches: number;
}

export interface AdminSessionAnomaliesResponse {
  scannedAt: string | null;
  scanned: number;
  withEquipment: number;
  anomalyCount: number;
  weapon1EmptyCount: number;
  mainSkillDisabledCount: number;
  byClass: AdminSessionAnomalyClassStat[];
  items: AdminSessionAnomalyRow[];
}

export type AdminUpdateWatchStatus = "ok" | "attention" | "error" | "never_run";

export type AdminUpdateWatchAlertKind =
  | "pob_release"
  | "pob_commit"
  | "patch_note"
  | "cdn_patch"
  | "missing_uniques"
  | "overlay_retire"
  | "db_health"
  | "source_error";

export type AdminUpdateWatchSeverity = "info" | "warn" | "error";

export interface AdminUpdateWatchSummary {
  status: AdminUpdateWatchStatus;
  attentionCount: number;
  newAlertCount: number;
  lastCheckedAt: string | null;
  checking: boolean;
}

export interface AdminUpdateWatchAlert {
  id: string;
  game: GameId;
  kind: AdminUpdateWatchAlertKind;
  severity: AdminUpdateWatchSeverity;
  isNew: boolean;
  title: string;
  detail: string;
  url: string | null;
}

export interface AdminUpdateWatchEvent {
  detectedAt: string;
  game: GameId;
  kind: string;
  severity: AdminUpdateWatchSeverity;
  title: string;
  detail: string;
  url: string | null;
}

export interface AdminUpdateWatchPatchNote {
  id: string;
  title: string;
  url: string;
}

export interface AdminUpdateWatchGame {
  game: GameId;
  deployedPobVersion: string | null;
  deployedTreeVersion: string | null;
  deployedRevision: string | null;
  upstream: {
    repo: string;
    latestReleaseTag: string | null;
    latestReleaseUrl: string | null;
    latestReleaseAt: string | null;
    devSha: string | null;
    devCommittedAt: string | null;
    devMessage: string | null;
    updateAvailable: boolean;
    error: string | null;
  };
  cdnPatch: {
    version: string | null;
    url: string | null;
    error: string | null;
  };
  patchNotes: AdminUpdateWatchPatchNote[];
  patchNotesError: string | null;
  remoteUniques: {
    dbUniqueCount: number;
    tradeUniqueCount: number | null;
    tradeMissingCount: number;
    tradeMissingSample: Array<{ name: string; baseType: string; category: string }>;
    tradeExcludedCount?: number;
    tradeExcludedSample?: Array<{
      name: string;
      baseType: string;
      category: string;
      reason: string;
    }>;
    tradeError: string | null;
    repoeUniqueCount: number | null;
    repoeMissingCount: number;
    repoeMissingSample: Array<{ name: string; itemClass: string }>;
    repoeExcludedCount?: number;
    repoeExcludedSample?: Array<{ name: string; itemClass: string; reason: string }>;
    repoeError: string | null;
  };
  overlay: {
    count: number;
    retiredCandidates: string[];
  };
  health: {
    items: number;
    gems: number;
    socketables: number;
    iconMissing: number;
    iconBlank: number;
    exportErrors: number;
    i18nItems: number;
    i18nGems: number;
    flavourTotal: number;
    flavourWithKo: number;
  };
}

export interface DesktopReleaseNotesByLang {
  ko?: string;
  en?: string;
  ja?: string;
}

export interface DesktopReleaseInfo {
  available: boolean;
  version: string | null;
  pubDate: string | null;
  notes: string | null;
  notesByLang?: DesktopReleaseNotesByLang | null;
  filename: string | null;
  sizeBytes: number | null;
  sha256: string | null;
  downloadUrl: string | null;
}

export interface AdminUpdateWatchResponse {
  status: AdminUpdateWatchStatus;
  checking: boolean;
  schedulerEnabled: boolean;
  intervalSec: number;
  cooldownRemainingSec: number;
  webhookConfigured: boolean;
  lastCheckedAt: string | null;
  nextCheckAt: string | null;
  lastError: string | null;
  summary: AdminUpdateWatchSummary;
  games: {
    poe1: AdminUpdateWatchGame;
    poe2: AdminUpdateWatchGame;
  };
  alerts: AdminUpdateWatchAlert[];
  recentEvents: AdminUpdateWatchEvent[];
  recommendedCommands: {
    i18nSyncCdn?: string;
    i18nSync: string;
    dbRebuild: string;
    iconCheck: string;
  };
}
