import type { BuildState } from "../types";
export interface DbBuildBridge {
  state: BuildState | null;
  prepare: (expectedRevision?: number) => Promise<BuildState>;
  apply: (next: BuildState) => void;
  created: (next: BuildState, foreground: boolean) => void;
  focusPassive: (id: number) => void;
  editSlot: (slot?: string) => void;
}
