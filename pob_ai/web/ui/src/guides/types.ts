import type { BuildState, GameId, TreeLayoutNode } from "../types";

export type GuideVisibility = "draft" | "unlisted" | "public";

export interface GuideRatings {
  mapping: number;
  bossing: number;
  defense: number;
  budget: number;
  leveling: number;
}

export interface GuideStage {
  stageId: string;
  title: string;
  levelRange?: string;
  goal: string;
  changes: string;
  checklist: string[];
  notes?: string;
  linkedPresetName?: string | null;
  snapshotId?: string | null;
}

// 발행 시 고정한 데이터만 사용한다. 원본 세션 ID와 복사용 XML은 독자에게 전송하지 않는다.
export interface GuideStageSnapshot {
  snapshotId: string;
  schemaVersion: number;
  capturedAt: number;
  game: GameId;
  pobVersion?: string | null;
  treeVersion: string;
  layoutKey: string;
  className: string;
  ascendancy: string;
  bloodline?: string;
  level: number;
  mainSkill?: string;
  presetLabel?: string | null;
  configSummary: string[];
  stats: Record<string, unknown>;
  warnings: string[];
  unsupportedLines: string[];
  tree: Omit<BuildState["tree"], "points"> & {
    points?: Record<string, number>;
    dynamicNodes?: Record<string, TreeLayoutNode>;
    modifiedNodes?: Record<string, { name?: string; stats?: string[] }>;
  };
  skills: BuildState["skills"];
  slots: BuildState["slots"];
  characterRunes?: BuildState["characterRunes"];
  hasCopyableXml: boolean;
}

export interface GuideDocument {
  title: string;
  subtitle: string;
  audience: string;
  requirements: string;
  tags: string[];
  ratings: GuideRatings;
  pros: string[];
  cons: string[];
  videoUrl: string;
  sourceAuthor?: string;
  sourceUrl?: string;
  overview: string;
  faq: Array<{ q: string; a: string }>;
  stages: GuideStage[];
  snapshots: Record<string, GuideStageSnapshot>;
}

export type GuideFocusTarget = (
  | { kind: "passive"; nodeId: number; treeVersion?: string }
  | { kind: "slot"; stageId: string; slotName: string }
  | { kind: "skill"; stageId: string; groupIndex: number }
) & { seq?: number };

export interface GuideCoreSupport {
  name: string;
  iconUrl: string | null;
}

export interface GuideCoreUnique {
  name: string;
  baseName: string;
  iconUrl: string | null;
}

export interface GuideStageLabel {
  title: string;
  levelRange: string;
}

export interface GuideListFacets {
  classes: Record<string, number>;
  ascendancies: Record<string, number>;
  tags: Record<string, number>;
}

export interface GuideSummary {
  guideId: string;
  game: GameId;
  visibility: GuideVisibility;
  title: string;
  subtitle: string;
  authorName: string;
  authorAvatarUrl?: string | null;
  className: string;
  ascendancy: string;
  mainSkill: string;
  mainSkillIcon?: string | null;
  coreSupports?: GuideCoreSupport[];
  coreUniques?: GuideCoreUnique[];
  stageLabels?: GuideStageLabel[];
  hasVideo?: boolean;
  sourceAuthor?: string;
  sourceUrl?: string;
  patchVersion: string;
  tags: string[];
  ratings: GuideRatings;
  stageCount: number;
  keyStats?: {
    dps?: number | null;
    ehp?: number | null;
    life?: number | null;
    es?: number | null;
  };
  views: number;
  likes: number;
  createdAt: number;
  updatedAt: number;
  publishedAt: number | null;
}

export interface MyGuideSummary extends GuideSummary {
  hasDraft: boolean;
  hasPublished: boolean;
  hasUnpublishedChanges: boolean;
  sourceSessionId?: string | null;
}

export interface GuideDetail extends GuideSummary {
  document: GuideDocument;
  draftDocument?: GuideDocument | null;
  likedByMe: boolean;
}

export interface GuideBrokenLink {
  token: string;
  kind: "item" | "gem" | "socketable" | "passive" | "slot" | "skill";
  target: string;
  field: string;
  reason: string;
}
