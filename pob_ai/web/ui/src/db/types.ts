import type { GameId, GemSocketColor, GemTooltipData, ItemSummary, SlotRuneEntry } from "../types";

export type DbCategory = "items" | "gems" | "passives" | "socketables";

export type DbSection = DbCategory | "classes" | "affixes" | "history";
export type ChangeDirection = "buff" | "nerf" | "adjusted" | "added" | "removed";
export type DiffCounts = Record<ChangeDirection, number>;
export interface DbHistoryMeta {
  snapshotCount: number; latestSnapshotId: string; latestLabel: string; latestCapturedAt: number; latestDiffCounts?: DiffCounts | null;
}
export interface DbDiffChangeLocalized {
  field?: string;
  before?: string;
  after?: string;
  delta?: string;
  hideRawDelta?: boolean;
  source?: string;
}
export interface DbDiffChange {
  field: string; kind: "modified" | "added" | "removed"; before?: string | number | null; after?: string | number | null;
  numericDelta?: number | null; numericPct?: number | null; direction: "buff" | "nerf" | "adjusted";
  ko?: DbDiffChangeLocalized;
}
export interface DbHistoryEntry {
  fromVersion: string; toVersion: string; fromLabel: string; toLabel: string; source: "snapshot" | "pob_variant" | "client_ggpk";
  capturedAt?: number | null; direction: ChangeDirection; changes: DbDiffChange[];
}
export interface DbSnapshotMeta {
  snapshotId: string; pobVersion: string; treeVersion: string; sourceRevision: string; capturedAt: number; label: string;
  counts: Record<DbCategory, number>;
}
export interface DbSnapshotChangeSummary {
  fromSnapshotId: string;
  fromGameVersion: string;
  toGameVersion: string;
  total: number;
  byCategory: Record<DbCategory, number>;
  byDirection: DiffCounts;
}
export interface DbDefaultComparison {
  fromSnapshotId: string;
  toSnapshotId: string;
}
export interface DbDiffEntry {
  category: DbCategory;
  id: string;
  name: string;
  nameKo?: string | null;
  iconUrl?: string | null;
  direction: ChangeDirection;
  changes: DbDiffChange[];
  /** 동명 항목 구분용 선택 메타데이터 (백엔드 entry_labels 제공) */
  itemType?: string | null;
  kind?: string | null;
  support?: boolean | null;
  color?: GemSocketColor | null;
  tier?: number | null;
  ascendancy?: string | null;
  subLabel?: string | null;
}
export interface DbPatchDiff {
  schemaVersion: number; game: GameId; fromSnapshotId: string; toSnapshotId: string; fromLabel: string; toLabel: string;
  counts: DiffCounts; entries: DbDiffEntry[];
}
export interface DbHistory {
  schemaVersion: number; game: GameId; snapshots: DbSnapshotMeta[]; latestDiff?: DbPatchDiff | null;
  clientGemDiff?: DbPatchDiff | null;
  snapshotChangeSummaries?: Record<string, DbSnapshotChangeSummary> | null;
  defaultComparison?: DbDefaultComparison | null;
}

interface DbRow {
  latestChange?: Exclude<ChangeDirection, "removed"> | null;
  id: string;
  name: string;
  nameKo?: string | null;
  reqLevel: number;
  iconUrl?: string | null;
}
export interface DbItemRow extends DbRow {
  kind: "unique" | "base";
  baseName: string;
  baseNameKo?: string | null;
  itemType: string;
  slotGroup: string;
  league?: string | null;
  variantCount?: number;
  modPoolCount?: number;
  changesPassiveTree?: boolean;
  defenceType?: string | null;
  summaryLines?: string[];
  hasLegacyHistory?: boolean;
}
export interface DbGemRow extends DbRow {
  summaryLine?: string | null;
  support: boolean;
  color: GemSocketColor;
  tags: string[];
  tagString?: string | null;
  tier?: number | null;
  maxLevel?: number | null;
  isLineage?: boolean;
  exceptional?: boolean;
  vaal?: boolean;
  gemFamily?: string[];
  fromItem?: boolean;
  fromTree?: boolean;
  clientOnly?: boolean;
}
export interface DbSocketableRow extends DbRow {
  kind: "rune" | "soul_core" | "idol" | "jewel";
  baseName?: string | null;
  baseNameKo?: string | null;
  slots: string[];
  summaryLine?: string | null;
  modPoolCount?: number;
}
export interface DbIndex {
  historyMeta?: DbHistoryMeta;
  schemaVersion: number;
  game: GameId;
  source: string;
  pobVersion?: string | null;
  treeVersion?: string | null;
  counts: { items: number; gems: number; socketables: number };
  items: DbItemRow[];
  gems: DbGemRow[];
  socketables: DbSocketableRow[];
}
export interface DbItemModPoolOption {
  id: string;
  label: string;
  labelKo?: string | null;
  labelJa?: string | null;
  lines: string[];
  linesKo?: string[] | null;
  linesJa?: string[] | null;
  tags?: string[];
  legacy?: boolean;
  variantIndex?: number | null;
}
export interface DbItemModPoolGroup {
  id: string;
  titleEn: string;
  titleKo: string;
  titleJa?: string | null;
  slotRange?: string | null;
  source: "pob_variant" | "client_ggpk" | "pob_special";
  options: DbItemModPoolOption[];
}
export interface DbItemDetail {
  id: string;
  kind: "unique" | "base";
  item: ItemSummary;
  league?: string | null;
  itemType: string;
  slotGroup: string;
  variants?: Array<{ index: number; label: string; item: ItemSummary }>;
  modPools?: DbItemModPoolGroup[];
  history?: DbHistoryEntry[];
  datamined?: Record<string, unknown> | null;
}
export interface DbGemLevel {
  level: number;
  reqLevel?: number | null;
  reqStr?: number | null;
  reqDex?: number | null;
  reqInt?: number | null;
  cost?: string | null;
  reservation?: string | null;
  damageEffectiveness?: number | null;
  attackDamagePct?: number | null;
  attackSpeedPct?: number | null;
  costMultiplier?: number | null;
  reservationMultiplier?: number | null;
  additionalReservation?: number | null;
  castTime?: number | null;
  critChance?: number | null;
  cooldown?: number | null;
  primaryStats: string[];
}
export interface DbGemVersion {
  versionId: string;
  label: string;
  source: "snapshot" | "client_ggpk";
  defaultLevel: number;
  availableLevels: number[];
  levelTooltips: Record<string, GemTooltipData>;
  partialClientNote?: boolean;
}
export interface DbGemDetail {
  id: string;
  name: string;
  nameKo?: string | null;
  nameJa?: string | null;
  support: boolean;
  iconUrl?: string | null;
  fromItem?: boolean;
  fromTree?: boolean;
  clientOnly?: boolean;
  defaultLevel: number;
  availableLevels: number[];
  tooltip: GemTooltipData;
  levelTable: DbGemLevel[];
  levelTooltips: Record<string, GemTooltipData>;
  defaultQuality?: number;
  availableQualities?: number[];
  qualityTooltips?: Record<string, Record<string, GemTooltipData>>;
  history?: DbHistoryEntry[];
  versions?: DbGemVersion[];
  datamined?: Record<string, unknown> | null;
}
export interface DbSocketableDetail {
  id: string;
  kind: DbSocketableRow["kind"];
  name: string;
  iconUrl?: string | null;
  runeBySlot?: Record<string, SlotRuneEntry>;
  slotOrder?: string[];
  item?: ItemSummary | null;
  modPools?: DbItemModPoolGroup[];
  history?: DbHistoryEntry[];
  datamined?: Record<string, unknown> | null;
}

export type DbAffixPool = "item" | "desecrated" | "jewel" | "flask" | "charm" | "coin";

export interface DbAffixTier {
  id: string;
  affix: string;
  affixKo?: string;
  level: number;
  pobLevel?: number;
  stats: string[];
  statsKo?: string[];
  pobStats?: string[];
  changedFromPob?: boolean;
  isNewInClient?: boolean;
  clientVerified?: boolean;
  weights?: Record<string, number>;
  defences?: string[];
}

export interface DbAffixFamily {
  id: string;
  pool: DbAffixPool;
  type: "Prefix" | "Suffix";
  group: string;
  tags: string[];
  weights: Record<string, number>;
  defences?: string[];
  tiers: DbAffixTier[];
}

export interface DbAffixItemType {
  type: string;
  slotGroup: string;
  defences: string[];
}

export interface DbAffixClientOverlay {
  file: string;
  targetGameVersion: string;
  capturedAt?: number | null;
  weightedTiers: number;
  changedTiers: number;
  newTiers: number;
}

export interface DbAffixesData {
  schemaVersion: number;
  game: GameId;
  pobVersion?: string | null;
  counts: {
    families: number;
    tiers: number;
    weightedTiers?: number;
    changedTiers?: number;
    newTiers?: number;
  };
  pools: DbAffixPool[];
  itemTypes: DbAffixItemType[];
  tags: string[];
  families: DbAffixFamily[];
  clientOverlay?: DbAffixClientOverlay | null;
}
