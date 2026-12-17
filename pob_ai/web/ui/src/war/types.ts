// PoE 2 Conquerors of Wraeclast 정복전 아틀라스(/war) 프론트엔드 공용 타입.
// 백엔드 war_service.py · war_store.py · war_api.py가 실제로 내보내는 JSON과 필드 이름·형태가 같다.
// 시각은 모두 ISO 8601 UTC 문자열이다(예: "2026-12-17T03:20:07Z").

/** 세력. 공식 API에 없는 미점령 성채는 백엔드가 Neutral로 복원한다. */
export type WarFaction = "Ezomyte" | "Maraketh" | "Karui" | "Neutral";

export type WarFactionCounts = Record<WarFaction, number>;

/** 타임랩스 프레임의 세력 한 글자 코드. */
export type WarFactionCode = "E" | "M" | "K" | "N";

export interface WarCastle {
  index: number;
  /** 공식 좌표는 정수, 복원한 중립지 좌표는 인접 성채 평균(소수)이다. */
  blockX: number;
  blockY: number;
  /** 공식 응답에서 좌표를 받은 적이 없어 인접 성채로 보간한 좌표인지. */
  isEstimatedCoords: boolean;
  /** 공식 점령 시각. 중립지는 null. */
  captured: string | null;
  faction: WarFaction;
  /** 군주 계정("이름#1234"). 중립지는 null. */
  account: string | null;
  /** 0~1 상대 방어력. 중립지는 0. */
  relativeStrength: number;
  commanders: number;
  /** 양방향으로 합친 인접 성채 번호(오름차순). */
  adjacentIndices: number[];
  /** 공식 flags 원본(예: {"UnderAttack": true}). */
  flags: Record<string, boolean>;
  underAttack: boolean;
  /** 중립이 아닌 적 세력 이웃이 하나라도 있으면 전선. 중립지는 항상 false. */
  isFrontline: boolean;
  enemyNeighborCount: number;
  friendlyNeighborCount: number;
  isNeutral: boolean;
}

export interface WarStateBounds {
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
}

export interface WarStateMeta {
  league: string;
  /** 공식 API meta.last_update. */
  lastUpdate: string | null;
  /** 백엔드가 공식 API에서 마지막으로 받은 시각. */
  fetchedAt: string | null;
  nextPollSec: number;
  /** 마지막 수집이 실패했거나 재시작 직후 저장본을 보여 주는 중이면 true. */
  stale: boolean;
  totalCastles: number;
  capturedCastles: number;
  frontlineCount: number;
  interiorCount: number;
  underAttackCount: number;
  totalCommanders: number;
  bounds: WarStateBounds;
}

export interface WarLordEntry {
  rank: number;
  account: string;
  castleCount: number;
  primaryFaction: WarFaction;
  factions: Partial<Record<WarFaction, number>>;
  totalCommanders: number;
  avgStrength: number;
  castleIndices: number[];
  underAttackCount: number;
}

/** 점령된 성채 요약. 요새 랭킹과 최근 점령 목록이 같은 필드를 쓴다. */
export interface WarCastleSummary {
  index: number;
  faction: WarFaction;
  account: string | null;
  commanders: number;
  relativeStrength: number;
  isFrontline: boolean;
  underAttack: boolean;
  captured: string | null;
}

/** 사령관 수 상위 요새. */
export interface WarFortressEntry extends WarCastleSummary {
  rank: number;
}

/** 공식 점령 시각 최신순 목록 한 줄. */
export interface WarCaptureEntry extends WarCastleSummary {
  captured: string;
}

export type WarEventType = "faction_flip" | "lord_change" | "first_capture" | "siege_start" | "siege_end";

/** 백엔드가 연속 스냅샷을 비교해 기록한 변화. 처음 보는 성채의 이전 세력은 Neutral이다. */
export interface WarEvent {
  id: number;
  snapshotId: number;
  occurredAt: string;
  castleIndex: number;
  eventType: WarEventType;
  prevFaction: WarFaction;
  newFaction: WarFaction;
  prevAccount: string | null;
  newAccount: string | null;
  prevStrength: number | null;
  newStrength: number | null;
}

export interface WarHistorySummary {
  snapshotCount: number;
  firstCapturedAt: string | null;
  lastCapturedAt: string | null;
  /** /api/war/state의 historySummary에만 있다. */
  eventCount?: number;
}

export interface WarStateResponse {
  meta: WarStateMeta;
  factions: WarFactionCounts;
  castles: WarCastle[];
  /** 상위 50명. */
  lords: WarLordEntry[];
  /** 사령관 수 상위 30곳. */
  fortresses: WarFortressEntry[];
  /** 공식 점령 시각 최신순 25곳. */
  recentCaptures: WarCaptureEntry[];
  /** 최근 40건(최신순). */
  recentEvents: WarEvent[];
  historySummary: WarHistorySummary;
}

/** [세력 코드, 방어력, 사령관 수, 군주 계정, 공격받는 중(0|1)] */
export type WarHistoryCastleTuple = [WarFactionCode, number, number, string | null, 0 | 1];

export interface WarHistoryFrame {
  id: number;
  capturedAt: string;
  factions: WarFactionCounts;
  /** 키는 성채 번호 문자열. 그 시점에 알려진 성채만 들어 있다. */
  castles: Record<string, WarHistoryCastleTuple>;
}

export type WarHistoryWindow = "24h" | "7d";

export interface WarHistoryResponse {
  window: WarHistoryWindow;
  /** 시간 오름차순. */
  frames: WarHistoryFrame[];
  /** 시간 내림차순. */
  events: WarEvent[];
  summary: WarHistorySummary;
}

export interface WarCastleDetailResponse {
  castle: WarCastle;
  neighbors: WarCastle[];
  /** 이 성채의 최근 50건(최신순). */
  events: WarEvent[];
  /** 같은 군주가 가진 성채 번호(자기 자신 포함). 중립지는 빈 목록. */
  lordCastles: number[];
}

/** 400 · 404 · 503 오류 응답 본문. */
export interface WarErrorBody {
  error: string;
}

export type WarPlaybackMode = "live" | "timelapse" | "chronicle";

/** 인텔 패널 탭. rules는 공식 리그 규칙·세력 설명과 지도 읽는 법이다. */
export type WarIntelTab = "castle" | "rankings" | "feed" | "finder" | "rules";

export type WarPlaybackSpeed = 1 | 4 | 12;

/** 공성 타겟 파인더 조건. */
export interface WarTargetFilter {
  faction: WarFaction | "all";
  /** 0~1. 1이면 제한 없음. */
  maxStrength: number;
  minCommanders: number;
  maxCommanders: number | null;
  frontlineOnly: boolean;
  underAttackOnly: boolean;
  /** 계정 일부 또는 성채 번호. */
  query: string;
}

/** 브라우저 localStorage에 저장하는 관심 목록. */
export interface WarWatchlist {
  castles: number[];
  accounts: string[];
}

/** 점령 연대기 한 단계. 현재 성채들의 공식 점령 시각 순서로 다시 그린 재구성이며 실제 기록이 아니다. */
export interface WarChronicleStep {
  timestamp: string;
  /** 이 단계에서 새로 점령된 것으로 그리는 성채. */
  capturedIndices: number[];
  factions: WarFactionCounts;
  castles: WarCastle[];
}
