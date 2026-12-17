// 정복전 아틀라스(/war) KO/EN/JA 문구. 세력 이름은 게임 공식 번역(에조미어·마라케스·카루이, エゾマイト·マラケス·カルイ)을 쓴다.
// 모든 언어 사전은 같은 WarTextDict 타입이라 키가 빠지면 타입 검사에서 실패한다. 그 밖의 언어는 영어를 쓴다.

import type { LocaleId } from "../locales/registry";
import type { WarEvent, WarEventType, WarFaction } from "./types";

type WarLang = "ko" | "en" | "ja";

function resolveLang(lang: LocaleId): WarLang {
  return lang === "ko" ? "ko" : lang === "ja" ? "ja" : "en";
}

const FACTION_LABELS: Record<WarFaction, Record<WarLang, string>> = {
  Ezomyte: { ko: "에조미어", en: "Ezomyte", ja: "エゾマイト" },
  Maraketh: { ko: "마라케스", en: "Maraketh", ja: "マラケス" },
  Karui: { ko: "카루이", en: "Karui", ja: "カルイ" },
  Neutral: { ko: "중립", en: "Neutral", ja: "中立" },
};

/** 세력 이름(공식 번역). */
export function warFactionLabel(faction: WarFaction, lang: LocaleId): string {
  return FACTION_LABELS[faction][resolveLang(lang)];
}

/** UI 문구 사전. {count}, {sec}, {index} 같은 자리표시자는 호출자가 replace로 채운다. */
export interface WarTextDict {
  // 페이지 공통
  pageTitle: string;
  pageSubtitle: string;
  liveBadge: string;
  lastUpdate: string;
  nextPoll: string;
  staleNotice: string;
  loading: string;
  loadError: string;
  retry: string;
  totalCastles: string;
  factionShare: string;
  // 지도 캔버스
  canvasAria: string;
  hudZoomAria: string;
  hudTacticalAria: string;
  hudLayersAria: string;
  zoomIn: string;
  zoomOut: string;
  fitAll: string;
  focusUnderAttack: string;
  focusWeakestFrontline: string;
  toggleTerritory: string;
  toggleFrontlines: string;
  toggleLabels: string;
  toggleTerrain: string;
  legendCitadel: string;
  legendFrontline: string;
  legendUnderAttack: string;
  // 성채 상태·지표
  frontline: string;
  interior: string;
  underAttack: string;
  underAttackShort: string;
  unclaimedCastle: string;
  estimated: string;
  strength: string;
  commanders: string;
  adjacentCount: string;
  lord: string;
  capturedAt: string;
  coords: string;
  neighbors: string;
  enemyNeighbors: string;
  friendlyNeighbors: string;
  // 인텔 패널 탭
  intelAria: string;
  tabCastle: string;
  tabRankings: string;
  tabFeed: string;
  tabFinder: string;
  tabRules: string;
  // 성채 상세 탭
  castleTitle: string;
  castleEmptyTitle: string;
  castleEmptyHint: string;
  castleNotInFrame: string;
  adjacentCastles: string;
  adjacentEmpty: string;
  castleHistory: string;
  castleHistoryEmpty: string;
  castleHistoryLoading: string;
  copyLink: string;
  watchCastle: string;
  unwatchCastle: string;
  watchAccount: string;
  unwatchAccount: string;
  highlightAccount: string;
  clearHighlight: string;
  // 랭킹 탭
  rankLords: string;
  rankFortresses: string;
  rankSearchPlaceholder: string;
  rankCastlesOwned: string;
  rankTotalCommanders: string;
  rankEmpty: string;
  rankNoMatch: string;
  // 피드 탭
  feedTitle: string;
  feedEventBadge: string;
  feedCaptureBadge: string;
  feedEmpty: string;
  feedEventsPending: string;
  eventFactionFlip: string;
  eventLordChange: string;
  eventFirstCapture: string;
  eventSiegeStart: string;
  eventSiegeEnd: string;
  // 공성 타겟 파인더 탭
  finderTitle: string;
  finderFaction: string;
  finderAllFactions: string;
  finderMaxStrength: string;
  finderMinCommanders: string;
  finderMaxCommanders: string;
  finderNoLimit: string;
  finderFrontlineOnly: string;
  finderUnderAttackOnly: string;
  finderQueryPlaceholder: string;
  finderResults: string;
  finderEmpty: string;
  finderReset: string;
  watchlistTitle: string;
  watchlistEmpty: string;
  watchlistCastles: string;
  watchlistAccounts: string;
  watchlistAccountCastles: string;
  watchlistAccountNone: string;
  // 하단 타임라인
  timelineAria: string;
  modeLive: string;
  modeTimelapse: string;
  modeChronicle: string;
  modeLiveHint: string;
  modeTimelapseHint: string;
  modeChronicleHint: string;
  window24h: string;
  window7d: string;
  play: string;
  pause: string;
  restart: string;
  speed: string;
  frameLabel: string;
  scrubberAria: string;
  snapshotCount: string;
  historyLoading: string;
  historyEmpty: string;
  justNow: string;
}

const KO: WarTextDict = {
  pageTitle: "정복전 아틀라스",
  pageSubtitle: "PoE 2 Conquerors of Wraeclast 실시간 성채 점령 현황",
  liveBadge: "LIVE",
  lastUpdate: "공식 갱신",
  nextPoll: "{sec}초 후 갱신",
  staleNotice: "공식 서버에서 새 데이터를 받지 못해 마지막으로 받은 현황을 보여 주고 있습니다.",
  loading: "정복전 현황을 불러오는 중…",
  loadError: "정복전 현황을 불러오지 못했습니다.",
  retry: "다시 시도",
  totalCastles: "성채 {count}곳",
  factionShare: "세력 점유율",
  canvasAria: "정복전 성채 지도",
  hudZoomAria: "지도 확대·축소",
  hudTacticalAria: "전술 포커스",
  hudLayersAria: "지도 레이어",
  zoomIn: "확대",
  zoomOut: "축소",
  fitAll: "전체 보기",
  focusUnderAttack: "공격받는 성채로 이동",
  focusWeakestFrontline: "가장 약한 전선 성채로 이동",
  toggleTerritory: "세력권 표시",
  toggleFrontlines: "전선 표시",
  toggleLabels: "성채 번호 표시",
  toggleTerrain: "지도 지형 배경",
  legendCitadel: "요새(사령관 수에 비례)",
  legendFrontline: "전선 연결",
  legendUnderAttack: "공격받는 중",
  frontline: "전선",
  interior: "후방",
  underAttack: "공격받는 중",
  underAttackShort: "교전",
  unclaimedCastle: "미점령 성채",
  estimated: "추정 좌표",
  strength: "방어력",
  commanders: "사령관",
  adjacentCount: "인접 {count}곳",
  lord: "군주",
  capturedAt: "점령 시각",
  coords: "좌표",
  neighbors: "인접 세력",
  enemyNeighbors: "적 {count}",
  friendlyNeighbors: "아군 {count}",
  intelAria: "정복전 정보 패널",
  tabCastle: "성채",
  tabRankings: "랭킹",
  tabFeed: "피드",
  tabFinder: "타겟",
  tabRules: "규칙",
  castleTitle: "성채 #{index}",
  castleEmptyTitle: "성채를 선택하세요",
  castleEmptyHint: "지도에서 성채를 누르면 군주, 방어력, 인접 성채와 점령 이력을 볼 수 있습니다.",
  castleNotInFrame: "지금 보고 있는 시점에는 이 성채 정보가 없습니다.",
  adjacentCastles: "인접 성채",
  adjacentEmpty: "인접 성채가 없습니다.",
  castleHistory: "점령 이력",
  castleHistoryEmpty: "기록된 변화가 아직 없습니다.",
  castleHistoryLoading: "이력을 불러오는 중…",
  copyLink: "이 성채 링크 복사",
  watchCastle: "관심 성채로 등록",
  unwatchCastle: "관심 성채에서 빼기",
  watchAccount: "관심 군주로 등록",
  unwatchAccount: "관심 군주에서 빼기",
  highlightAccount: "이 군주의 성채를 지도에 강조",
  clearHighlight: "강조 해제",
  rankLords: "최다 점령 군주",
  rankFortresses: "난공불락 요새",
  rankSearchPlaceholder: "계정 또는 성채 번호 검색",
  rankCastlesOwned: "성채 {count}곳",
  rankTotalCommanders: "사령관 {count}",
  rankEmpty: "랭킹 데이터가 없습니다.",
  rankNoMatch: "검색 결과가 없습니다.",
  feedTitle: "점령 피드",
  feedEventBadge: "실시간 변화",
  feedCaptureBadge: "공식 점령 기록",
  feedEmpty: "표시할 점령 기록이 없습니다.",
  feedEventsPending: "서버가 변화를 기록하기 시작하면 실시간 변화가 함께 표시됩니다.",
  eventFactionFlip: "세력 전환",
  eventLordChange: "군주 교체",
  eventFirstCapture: "최초 점령",
  eventSiegeStart: "공성 시작",
  eventSiegeEnd: "공성 종료",
  finderTitle: "공성 타겟 파인더",
  finderFaction: "대상 세력",
  finderAllFactions: "전체 세력",
  finderMaxStrength: "방어력 상한",
  finderMinCommanders: "최소 사령관",
  finderMaxCommanders: "최대 사령관",
  finderNoLimit: "제한 없음",
  finderFrontlineOnly: "전선만",
  finderUnderAttackOnly: "공격받는 중만",
  finderQueryPlaceholder: "계정 또는 성채 번호",
  finderResults: "취약 순 {count}곳",
  finderEmpty: "조건에 맞는 성채가 없습니다.",
  finderReset: "조건 초기화",
  watchlistTitle: "내 관심 목록",
  watchlistEmpty: "성채나 군주의 종 아이콘을 누르면 이 브라우저에 관심 목록으로 저장됩니다.",
  watchlistCastles: "관심 성채",
  watchlistAccounts: "관심 군주",
  watchlistAccountCastles: "현재 성채 {count}곳",
  watchlistAccountNone: "현재 보유 성채 없음",
  timelineAria: "정복전 타임라인",
  modeLive: "실시간",
  modeTimelapse: "기록 타임랩스",
  modeChronicle: "점령 연대기",
  modeLiveHint: "가장 최근 현황을 보여 주고 새 데이터가 오면 자동으로 갱신합니다.",
  modeTimelapseHint: "서버가 실제로 저장한 스냅샷을 시간순으로 재생합니다.",
  modeChronicleHint: "현재 성채들의 공식 점령 시각 순서로 다시 그린 재구성입니다. 실제 기록이 아닙니다.",
  window24h: "24시간",
  window7d: "7일",
  play: "재생",
  pause: "일시정지",
  restart: "처음으로",
  speed: "재생 속도",
  frameLabel: "{index} / {count}",
  scrubberAria: "재생 위치",
  snapshotCount: "스냅샷 {count}개",
  historyLoading: "기록을 불러오는 중…",
  historyEmpty: "아직 저장된 스냅샷이 없습니다.",
  justNow: "방금 전",
};

const EN: WarTextDict = {
  pageTitle: "War Atlas",
  pageSubtitle: "PoE 2 Conquerors of Wraeclast live castle control",
  liveBadge: "LIVE",
  lastUpdate: "Official update",
  nextPoll: "Refresh in {sec}s",
  staleNotice: "The official server has not returned new data, so the last received state is shown.",
  loading: "Loading the war state…",
  loadError: "Could not load the war state.",
  retry: "Retry",
  totalCastles: "{count} castles",
  factionShare: "Faction share",
  canvasAria: "Conquerors of Wraeclast castle map",
  hudZoomAria: "Map zoom",
  hudTacticalAria: "Tactical focus",
  hudLayersAria: "Map layers",
  zoomIn: "Zoom in",
  zoomOut: "Zoom out",
  fitAll: "Fit all",
  focusUnderAttack: "Go to a castle under attack",
  focusWeakestFrontline: "Go to the weakest frontline castle",
  toggleTerritory: "Show territory",
  toggleFrontlines: "Show frontlines",
  toggleLabels: "Show castle numbers",
  toggleTerrain: "Map terrain",
  legendCitadel: "Fortress (sized by commanders)",
  legendFrontline: "Frontline link",
  legendUnderAttack: "Under attack",
  frontline: "Frontline",
  interior: "Interior",
  underAttack: "Under attack",
  underAttackShort: "Siege",
  unclaimedCastle: "Unclaimed castle",
  estimated: "estimated position",
  strength: "Strength",
  commanders: "Commanders",
  adjacentCount: "{count} adjacent",
  lord: "Lord",
  capturedAt: "Captured",
  coords: "Position",
  neighbors: "Neighbours",
  enemyNeighbors: "{count} enemy",
  friendlyNeighbors: "{count} friendly",
  intelAria: "War intel panel",
  tabCastle: "Castle",
  tabRankings: "Rankings",
  tabFeed: "Feed",
  tabFinder: "Targets",
  tabRules: "Rules",
  castleTitle: "Castle #{index}",
  castleEmptyTitle: "Select a castle",
  castleEmptyHint: "Click a castle on the map to see its lord, strength, neighbours and capture history.",
  castleNotInFrame: "This castle has no data at the moment you are viewing.",
  adjacentCastles: "Adjacent castles",
  adjacentEmpty: "No adjacent castles.",
  castleHistory: "Capture history",
  castleHistoryEmpty: "No recorded changes yet.",
  castleHistoryLoading: "Loading history…",
  copyLink: "Copy link to this castle",
  watchCastle: "Watch this castle",
  unwatchCastle: "Stop watching this castle",
  watchAccount: "Watch this lord",
  unwatchAccount: "Stop watching this lord",
  highlightAccount: "Highlight this lord's castles",
  clearHighlight: "Clear highlight",
  rankLords: "Top lords",
  rankFortresses: "Strongest fortresses",
  rankSearchPlaceholder: "Search account or castle number",
  rankCastlesOwned: "{count} castles",
  rankTotalCommanders: "{count} commanders",
  rankEmpty: "No ranking data.",
  rankNoMatch: "No matches.",
  feedTitle: "Capture feed",
  feedEventBadge: "Live change",
  feedCaptureBadge: "Official capture",
  feedEmpty: "No captures to show.",
  feedEventsPending: "Live changes appear here once the server starts recording them.",
  eventFactionFlip: "Faction flip",
  eventLordChange: "Lord change",
  eventFirstCapture: "First capture",
  eventSiegeStart: "Siege began",
  eventSiegeEnd: "Siege ended",
  finderTitle: "Siege target finder",
  finderFaction: "Target faction",
  finderAllFactions: "All factions",
  finderMaxStrength: "Max strength",
  finderMinCommanders: "Min commanders",
  finderMaxCommanders: "Max commanders",
  finderNoLimit: "No limit",
  finderFrontlineOnly: "Frontline only",
  finderUnderAttackOnly: "Under attack only",
  finderQueryPlaceholder: "Account or castle number",
  finderResults: "{count} castles, weakest first",
  finderEmpty: "No castles match these filters.",
  finderReset: "Reset filters",
  watchlistTitle: "My watchlist",
  watchlistEmpty: "Click the bell on a castle or lord to save it to this browser's watchlist.",
  watchlistCastles: "Watched castles",
  watchlistAccounts: "Watched lords",
  watchlistAccountCastles: "Holds {count} castles",
  watchlistAccountNone: "Holds no castles now",
  timelineAria: "War timeline",
  modeLive: "Live",
  modeTimelapse: "Recorded timelapse",
  modeChronicle: "Capture chronicle",
  modeLiveHint: "Shows the latest state and updates automatically when new data arrives.",
  modeTimelapseHint: "Replays the snapshots the server actually recorded, in time order.",
  modeChronicleHint: "A reconstruction ordered by each current castle's official capture time. Not a recording.",
  window24h: "24h",
  window7d: "7d",
  play: "Play",
  pause: "Pause",
  restart: "Back to start",
  speed: "Playback speed",
  frameLabel: "{index} / {count}",
  scrubberAria: "Playback position",
  snapshotCount: "{count} snapshots",
  historyLoading: "Loading history…",
  historyEmpty: "No snapshots recorded yet.",
  justNow: "just now",
};

const JA: WarTextDict = {
  pageTitle: "征服戦アトラス",
  pageSubtitle: "PoE 2 Conquerors of Wraeclast リアルタイム城塞占領状況",
  liveBadge: "LIVE",
  lastUpdate: "公式更新",
  nextPoll: "{sec}秒後に更新",
  staleNotice: "公式サーバーから新しいデータを取得できないため、最後に取得した状況を表示しています。",
  loading: "征服戦の状況を読み込み中…",
  loadError: "征服戦の状況を読み込めませんでした。",
  retry: "再試行",
  totalCastles: "城塞{count}か所",
  factionShare: "勢力占有率",
  canvasAria: "征服戦の城塞マップ",
  hudZoomAria: "マップの拡大・縮小",
  hudTacticalAria: "戦術フォーカス",
  hudLayersAria: "マップレイヤー",
  zoomIn: "拡大",
  zoomOut: "縮小",
  fitAll: "全体表示",
  focusUnderAttack: "攻撃を受けている城塞へ移動",
  focusWeakestFrontline: "最も弱い前線の城塞へ移動",
  toggleTerritory: "勢力圏を表示",
  toggleFrontlines: "前線を表示",
  toggleLabels: "城塞番号を表示",
  toggleTerrain: "地図の地形背景",
  legendCitadel: "要塞(司令官数に比例)",
  legendFrontline: "前線の連結",
  legendUnderAttack: "攻撃を受けている",
  frontline: "前線",
  interior: "後方",
  underAttack: "攻撃を受けている",
  underAttackShort: "交戦",
  unclaimedCastle: "未占領の城塞",
  estimated: "推定座標",
  strength: "防御力",
  commanders: "司令官",
  adjacentCount: "隣接{count}か所",
  lord: "君主",
  capturedAt: "占領日時",
  coords: "座標",
  neighbors: "隣接勢力",
  enemyNeighbors: "敵{count}",
  friendlyNeighbors: "味方{count}",
  intelAria: "征服戦情報パネル",
  tabCastle: "城塞",
  tabRankings: "ランキング",
  tabFeed: "フィード",
  tabFinder: "ターゲット",
  tabRules: "ルール",
  castleTitle: "城塞 #{index}",
  castleEmptyTitle: "城塞を選択してください",
  castleEmptyHint: "マップ上の城塞を押すと、君主・防御力・隣接城塞・占領履歴を確認できます。",
  castleNotInFrame: "表示中の時点にはこの城塞の情報がありません。",
  adjacentCastles: "隣接城塞",
  adjacentEmpty: "隣接する城塞はありません。",
  castleHistory: "占領履歴",
  castleHistoryEmpty: "記録された変化はまだありません。",
  castleHistoryLoading: "履歴を読み込み中…",
  copyLink: "この城塞のリンクをコピー",
  watchCastle: "ウォッチリストに追加",
  unwatchCastle: "ウォッチリストから外す",
  watchAccount: "この君主をウォッチ",
  unwatchAccount: "この君主のウォッチを解除",
  highlightAccount: "この君主の城塞をマップで強調",
  clearHighlight: "強調を解除",
  rankLords: "最多占領君主",
  rankFortresses: "難攻不落の要塞",
  rankSearchPlaceholder: "アカウントまたは城塞番号で検索",
  rankCastlesOwned: "城塞{count}か所",
  rankTotalCommanders: "司令官{count}",
  rankEmpty: "ランキングデータがありません。",
  rankNoMatch: "一致する結果がありません。",
  feedTitle: "占領フィード",
  feedEventBadge: "リアルタイム変化",
  feedCaptureBadge: "公式占領記録",
  feedEmpty: "表示する占領記録がありません。",
  feedEventsPending: "サーバーが変化の記録を始めると、リアルタイムの変化もここに表示されます。",
  eventFactionFlip: "勢力交代",
  eventLordChange: "君主交代",
  eventFirstCapture: "初占領",
  eventSiegeStart: "攻城開始",
  eventSiegeEnd: "攻城終了",
  finderTitle: "攻城ターゲット検索",
  finderFaction: "対象勢力",
  finderAllFactions: "全勢力",
  finderMaxStrength: "防御力の上限",
  finderMinCommanders: "最小司令官数",
  finderMaxCommanders: "最大司令官数",
  finderNoLimit: "制限なし",
  finderFrontlineOnly: "前線のみ",
  finderUnderAttackOnly: "攻撃を受けている城塞のみ",
  finderQueryPlaceholder: "アカウントまたは城塞番号",
  finderResults: "弱い順に{count}か所",
  finderEmpty: "条件に一致する城塞はありません。",
  finderReset: "条件をリセット",
  watchlistTitle: "マイウォッチリスト",
  watchlistEmpty: "城塞や君主のベルを押すと、このブラウザのウォッチリストに保存されます。",
  watchlistCastles: "ウォッチ中の城塞",
  watchlistAccounts: "ウォッチ中の君主",
  watchlistAccountCastles: "現在の城塞{count}か所",
  watchlistAccountNone: "現在保有する城塞なし",
  timelineAria: "征服戦タイムライン",
  modeLive: "リアルタイム",
  modeTimelapse: "記録タイムラプス",
  modeChronicle: "占領クロニクル",
  modeLiveHint: "最新の状況を表示し、新しいデータが届くと自動で更新します。",
  modeTimelapseHint: "サーバーが実際に保存したスナップショットを時系列で再生します。",
  modeChronicleHint: "現在の各城塞の公式占領日時の順に並べ直した再構成です。実際の記録ではありません。",
  window24h: "24時間",
  window7d: "7日",
  play: "再生",
  pause: "一時停止",
  restart: "最初に戻る",
  speed: "再生速度",
  frameLabel: "{index} / {count}",
  scrubberAria: "再生位置",
  snapshotCount: "スナップショット{count}件",
  historyLoading: "履歴を読み込み中…",
  historyEmpty: "保存されたスナップショットはまだありません。",
  justNow: "たった今",
};

const DICTS: Record<WarLang, WarTextDict> = { ko: KO, en: EN, ja: JA };

/** 현재 언어의 UI 문구 사전. */
export function warText(lang: LocaleId): WarTextDict {
  return DICTS[resolveLang(lang)];
}

/** "{count}" 같은 자리표시자를 채운다. */
export function fillWarText(template: string, vars: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (whole, key: string) =>
    Object.prototype.hasOwnProperty.call(vars, key) ? String(vars[key]) : whole,
  );
}

/** 이벤트 종류 이름. */
export function warEventTypeLabel(type: WarEventType, lang: LocaleId): string {
  const text = warText(lang);
  switch (type) {
    case "faction_flip":
      return text.eventFactionFlip;
    case "lord_change":
      return text.eventLordChange;
    case "first_capture":
      return text.eventFirstCapture;
    case "siege_start":
      return text.eventSiegeStart;
    case "siege_end":
      return text.eventSiegeEnd;
  }
}

/** 이벤트 한 줄 설명. 예: "세력 전환: 에조미어 → 마라케스", "군주 교체: A#1 → B#2". */
export function warEventLabel(event: WarEvent, lang: LocaleId): string {
  const title = warEventTypeLabel(event.eventType, lang);
  const faction = (value: WarFaction) => warFactionLabel(value, lang);
  const account = (value: string | null) => value ?? warText(lang).unclaimedCastle;
  switch (event.eventType) {
    case "faction_flip":
      return `${title}: ${faction(event.prevFaction)} → ${faction(event.newFaction)}`;
    case "lord_change":
      return `${title}: ${account(event.prevAccount)} → ${account(event.newAccount)}`;
    case "first_capture":
    case "siege_start":
    case "siege_end": {
      const lordPart = event.newAccount ? ` (${event.newAccount})` : "";
      return `${title}: ${faction(event.newFaction)}${lordPart}`;
    }
  }
}

/** ISO 시각을 해석한다. 해석할 수 없으면 null. */
function parseIso(iso: string): number | null {
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? ms : null;
}

/**
 * 상대 시각(방금 전, 5분 전, 3시간 전, 2일 전). 해석할 수 없는 값은 서버가 보낸 원문을 그대로 돌려준다.
 * 시계 차이로 미래 시각이 오면 방금 전으로 본다.
 */
export function formatWarRelativeTime(iso: string, lang: LocaleId, nowMs: number = Date.now()): string {
  const ms = parseIso(iso);
  if (ms === null) return iso;
  const l = resolveLang(lang);
  const diffSec = Math.max(0, Math.floor((nowMs - ms) / 1000));
  if (diffSec < 60) return DICTS[l].justNow;
  const minutes = Math.floor(diffSec / 60);
  if (minutes < 60) return l === "ko" ? `${minutes}분 전` : l === "ja" ? `${minutes}分前` : `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return l === "ko" ? `${hours}시간 전` : l === "ja" ? `${hours}時間前` : `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return l === "ko" ? `${days}일 전` : l === "ja" ? `${days}日前` : `${days}d ago`;
}

/** 언어와 무관한 짧은 UTC 표기 "MM-DD HH:mm UTC". 해석할 수 없는 값은 원문 그대로. */
export function formatWarUtcShort(iso: string): string {
  const ms = parseIso(iso);
  if (ms === null) return iso;
  const date = new Date(ms);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())} ${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())} UTC`;
}
