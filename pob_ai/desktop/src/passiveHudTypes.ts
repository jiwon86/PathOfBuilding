// 데스크톱 패시브 가이드 HUD 및 PoE 2 Build Planner(.build) 내보내기 공용 타입 계약

import type { GameId } from "../../web/ui/src/types";

export interface BuildPlannerWarning {
  code: string;
  message: string;
}

export interface SaveBuildPlannerResult {
  savedPath: string;
  dirPath: string;
  filename: string;
  buildName: string;
  treeVersion: string;
  nodeCount: number;
  warnings: BuildPlannerWarning[];
  overwritten: boolean;
}

export type PassiveGuideNodeType =
  | "Normal"
  | "Notable"
  | "Keystone"
  | "Mastery"
  | "Socket"
  | "ClassStart"
  | "AscendClassStart";

export interface PassiveGuideNode {
  id: number;
  x: number;
  y: number;
  name: string;
  nameEn?: string | null;
  type: PassiveGuideNodeType | string;
  ascendancy?: string | null;
  weaponSet: 0 | 1 | 2 | 3;
  stats: string[];
  order: number;
  isStart: boolean;
  isMilestone: boolean;
  attributeChoice?: string | null;
  masteryEffect?: number | null;
}

export interface PassiveGuidePayload {
  game: GameId;
  buildHandle: string;
  buildName: string;
  className: string;
  ascendancyName?: string | null;
  treeVersion: string;
  revision: number;
  totalAllocated: number;
  weaponSetCounts: {
    main: number;
    set1: number;
    set2: number;
    set3: number;
  };
  bounds: {
    minX: number;
    maxX: number;
    minY: number;
    maxY: number;
  };
  nodes: PassiveGuideNode[];
  edges: Array<[number, number]>;
}

export interface PassiveHudRuntimeState {
  visible: boolean;
  clickThrough: boolean;
  opacity: number;
  hotkey?: string;
}
