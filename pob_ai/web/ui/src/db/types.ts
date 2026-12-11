import type { GameId, GemSocketColor, GemTooltipData, ItemSummary, SlotRuneEntry } from "../types";

export type DbCategory = "items" | "gems" | "passives" | "socketables";

interface DbRow {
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
  changesPassiveTree?: boolean;
}
export interface DbGemRow extends DbRow {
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
}
export interface DbSocketableRow extends DbRow {
  kind: "rune" | "soul_core" | "idol" | "jewel";
  baseName?: string | null;
  baseNameKo?: string | null;
  slots: string[];
  summaryLine?: string | null;
}
export interface DbIndex {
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
export interface DbItemDetail {
  id: string;
  kind: "unique" | "base";
  item: ItemSummary;
  league?: string | null;
  itemType: string;
  slotGroup: string;
  variants?: Array<{ index: number; label: string; item: ItemSummary }>;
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
export interface DbGemDetail {
  id: string;
  name: string;
  support: boolean;
  iconUrl?: string | null;
  fromItem?: boolean;
  fromTree?: boolean;
  defaultLevel: number;
  availableLevels: number[];
  tooltip: GemTooltipData;
  levelTable: DbGemLevel[];
  levelTooltips: Record<string, GemTooltipData>;
  defaultQuality?: number;
  availableQualities?: number[];
  qualityTooltips?: Record<string, Record<string, GemTooltipData>>;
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
  datamined?: Record<string, unknown> | null;
}
