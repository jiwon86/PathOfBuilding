/** Windows 데스크톱 자동 업데이트 IPC 타입 계약 및 진행률/단계 헬퍼 */

export type UpdateStage =
  | "idle"
  | "checking"
  | "available"
  | "up_to_date"
  | "downloading"
  | "verifying"
  | "installing"
  | "restarting"
  | "error";

export interface UpdateCheckResult {
  currentVersion: string;
  available: boolean;
  version: string | null;
  notes: string | null;
  pubDate: string | null;
  checkedAt: string;
  error: string | null;
}

export interface UpdateProgressEvent {
  stage: UpdateStage;
  version: string | null;
  downloadedBytes: number;
  totalBytes: number | null;
  percent: number | null;
  message: string | null;
}

export interface UpdateStatusSnapshot {
  currentVersion: string;
  endpoint: string;
  lastCheck: UpdateCheckResult | null;
  progress: UpdateProgressEvent;
  busy: boolean;
  /** 앱 실행 직후 감지된 새 버전 자동 안내 팝업 표시 대기 여부 */
  startupPromptPending?: boolean;
}

export function createInitialUpdateStatus(currentVersion: string): UpdateStatusSnapshot {
  return {
    currentVersion,
    endpoint: "https://pobagent.com/desktop/latest.json",
    lastCheck: null,
    progress: {
      stage: "idle",
      version: null,
      downloadedBytes: 0,
      totalBytes: null,
      percent: null,
      message: null,
    },
    busy: false,
    startupPromptPending: false,
  };
}

export function isUpdateBusyStage(stage: UpdateStage): boolean {
  return (
    stage === "checking" ||
    stage === "downloading" ||
    stage === "verifying" ||
    stage === "installing" ||
    stage === "restarting"
  );
}

/** 4단계 시각 파이프라인 인덱스 반환 (0: 대기, 1: 확인, 2: 다운로드, 3: 서명 검증, 4: 설치·재시작) */
export function computeUpdateStageStep(stage: UpdateStage): number {
  switch (stage) {
    case "checking":
      return 1;
    case "available":
    case "up_to_date":
      return 1;
    case "downloading":
      return 2;
    case "verifying":
      return 3;
    case "installing":
    case "restarting":
      return 4;
    default:
      return 0;
  }
}

export function formatUpdateBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "0 B";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(kb >= 100 ? 0 : 1)} KB`;
  const mb = kb / 1024;
  return `${mb.toFixed(mb >= 100 ? 0 : 1)} MB`;
}

export function clampUpdatePercent(percent: number | null | undefined): number | null {
  if (typeof percent !== "number" || !Number.isFinite(percent)) return null;
  return Math.max(0, Math.min(100, Math.round(percent * 10) / 10));
}

/** 12시(-90°)에서 시작해 시계 방향으로 진행하는 SVG 궤도 끝점 좌표를 계산한다. */
export function computeOrbitalTipPoint(
  percent: number,
  cx = 400,
  cy = 225,
  radius = 198,
): { x: number; y: number } {
  const clamped = Math.max(0, Math.min(100, Number.isFinite(percent) ? percent : 0));
  const rad = ((3.6 * clamped - 90) * Math.PI) / 180;
  return {
    x: Math.round((cx + radius * Math.cos(rad)) * 100) / 100,
    y: Math.round((cy + radius * Math.sin(rad)) * 100) / 100,
  };
}
