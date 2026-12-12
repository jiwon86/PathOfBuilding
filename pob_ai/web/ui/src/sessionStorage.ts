// 세션 URL 동기화, 빌드 공유 링크(#pob=), 최근 빌드 localStorage 백업 및 Undo/Redo 액션 라벨 유틸리티

import type { GameId } from "./types";

export type WorkspaceTabId = "tree" | "skills" | "items" | "config" | "calcs";

export interface RecentBuildEntry {
  sessionId: string;
  game: GameId;
  name: string;
  className: string;
  ascendancy: string;
  level: number;
  code?: string;
  tab?: WorkspaceTabId;
  updatedAt: number;
}

const RECENT_BUILDS_STORAGE_KEY = "pob_agent_recent_builds_v1";
const VARIANT_ORIGINS_STORAGE_KEY = "pob_agent_variant_origins_v1";
const MAX_RECENT_BUILDS = 6;
const MAX_VARIANT_ORIGINS = 16;

export interface VariantOriginEntry {
  sessionId: string;
  name: string;
  tag?: string;
  createdAt: number;
}
const VALID_TABS = new Set<WorkspaceTabId>(["tree", "skills", "items", "config", "calcs"]);

// 백엔드 정규 영문 액션 키 -> UI 표시용 한국어/영어 라벨 (Invariant #5: 로직·계약은 영문 키, 표시는 UI 번역)
const HISTORY_ACTION_LABELS: Record<string, { ko: string; en: string }> = {
  "tree.allocate": { ko: "패시브 할당", en: "Allocate Passive" },
  "tree.deallocate": { ko: "패시브 해제", en: "Refund Passive" },
  "character.patch": { ko: "캐릭터 설정 변경", en: "Character Change" },
  "items.equip": { ko: "장비 · 주얼 장착", en: "Equip Item" },
  "items.unequip": { ko: "장비 · 주얼 해제", en: "Unequip Item" },
  "items.flask": { ko: "플라스크 전환", en: "Toggle Flask" },
  "skills.update": { ko: "스킬 구성 변경", en: "Update Skills" },
  "skills.gem": { ko: "스킬 젬 변경", en: "Edit Gem" },
  "skills.weaponSets": { ko: "스킬 무기 세트 변경", en: "Change Skill Weapon Sets" },
  "config.update": { ko: "전투 설정 변경", en: "Update Config" },
  preset: { ko: "프리셋 변경", en: "Change Preset" },
  "preset.select": { ko: "프리셋 전환", en: "Switch Preset" },
};

export function formatHistoryAction(
  action: string | null | undefined,
  isKo: boolean,
): string | null {
  if (!action) return null;
  const key = action.trim();
  if (!key) return null;
  const entry = HISTORY_ACTION_LABELS[key];
  if (entry) return isKo ? entry.ko : entry.en;
  return key;
}

export function isValidWorkspaceTab(tab: unknown): tab is WorkspaceTabId {
  return typeof tab === "string" && VALID_TABS.has(tab as WorkspaceTabId);
}

// 현재 브라우저 경로(`/b/{sid}`)에서 세션 ID 추출
export function parseSessionIdFromLocation(loc: Location = window.location): string | null {
  const match = loc.pathname.match(/^\/b\/([A-Za-z0-9_-]{4,128})\/?$/);
  return match ? match[1] : null;
}

// 해시 프래그먼트(`#pob=<code...>` 또는 `#build=<code...>`) 또는 붙여넣은 공유 URL에서 PoB 코드 추출
export function extractShareCodeFromHash(hashOrUrl: string): string | null {
  const raw = hashOrUrl.trim();
  if (!raw) return null;
  const hashIdx = raw.indexOf("#");
  const frag = (hashIdx >= 0 ? raw.slice(hashIdx + 1) : raw).trim();
  if (!frag) return null;

  const match = frag.match(/(?:^|&)(?:pob|build)=([^&]+)/i);
  if (!match || !match[1]) return null;
  try {
    const decoded = decodeURIComponent(match[1]).replace(/\s+/g, "").trim();
    return decoded.length >= 16 ? decoded : null;
  } catch {
    const cleaned = match[1].replace(/\s+/g, "").trim();
    return cleaned.length >= 16 ? cleaned : null;
  }
}

export function parseShareCodeFromLocation(loc: Location = window.location): string | null {
  if (!loc.hash) return null;
  return extractShareCodeFromHash(loc.hash);
}

// 서버 상태 없이 어떤 브라우저에서도 즉시 복원되는 정적 해시 공유 URL 생성
// 네이티브 PoB 코드는 URL-safe(-/_)와 선택적 끝 '=' 패딩을 사용하므로 그대로 보존하고 특수 문자만 인코딩
export function buildShareUrl(code: string, origin: string = window.location.origin): string {
  const cleaned = code.replace(/\s+/g, "").trim();
  const safeFrag = /^[A-Za-z0-9\-_=]+$/.test(cleaned) ? cleaned : encodeURIComponent(cleaned);
  return `${origin}/#pob=${safeFrag}`;
}

// 워크스페이스 진입/세션 전환/홈 복귀 시 브라우저 주소창 경로를 깔끔하게 동기화
export function syncBrowserUrlForSession(
  sessionId: string | null,
  opts?: { pushHistory?: boolean },
): void {
  try {
    const target = sessionId ? `/b/${encodeURIComponent(sessionId)}` : "/";
    if (window.location.pathname !== target || window.location.hash || window.location.search) {
      if (opts?.pushHistory) {
        window.history.pushState(null, "", target);
      } else {
        window.history.replaceState(null, "", target);
      }
    }
  } catch {
    // 샌드박스 iframe 등 History API 제한 환경에서는 무시
  }
}

function readVariantOriginMap(): Record<string, VariantOriginEntry> {
  try {
    const raw = window.localStorage.getItem(VARIANT_ORIGINS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    const valid: Record<string, VariantOriginEntry> = {};
    for (const [variantSid, entry] of Object.entries(parsed)) {
      if (!entry || typeof entry !== "object") continue;
      const rec = entry as Record<string, unknown>;
      const sid = typeof rec.sessionId === "string" ? rec.sessionId.trim() : "";
      if (!sid || !variantSid.trim()) continue;
      valid[variantSid] = {
        sessionId: sid,
        name: typeof rec.name === "string" && rec.name.trim() ? rec.name.trim() : "Build",
        tag: typeof rec.tag === "string" && rec.tag.trim() ? rec.tag.trim() : undefined,
        createdAt: typeof rec.createdAt === "number" && Number.isFinite(rec.createdAt) ? rec.createdAt : 0,
      };
    }
    return valid;
  } catch {
    return {};
  }
}

export function saveVariantOrigin(variantSessionId: string, origin: VariantOriginEntry): void {
  try {
    const map = readVariantOriginMap();
    map[variantSessionId] = origin;
    const trimmed = Object.entries(map)
      .sort((a, b) => b[1].createdAt - a[1].createdAt)
      .slice(0, MAX_VARIANT_ORIGINS);
    window.localStorage.setItem(VARIANT_ORIGINS_STORAGE_KEY, JSON.stringify(Object.fromEntries(trimmed)));
  } catch {
    // 프라이빗 모드 등 localStorage 차단 환경에서는 안전 무시
  }
}

export function loadVariantOrigin(variantSessionId: string): VariantOriginEntry | null {
  if (!variantSessionId) return null;
  const map = readVariantOriginMap();
  return map[variantSessionId] ?? null;
}

export function clearVariantOrigin(variantSessionId: string): void {
  try {
    const map = readVariantOriginMap();
    if (!(variantSessionId in map)) return;
    delete map[variantSessionId];
    window.localStorage.setItem(VARIANT_ORIGINS_STORAGE_KEY, JSON.stringify(map));
  } catch {
    // 안전 무시
  }
}

function writeRecentBuilds(entries: RecentBuildEntry[]): void {
  try {
    window.localStorage.setItem(RECENT_BUILDS_STORAGE_KEY, JSON.stringify(entries));
  } catch {
    // 용량 초과 시 오래된 항목의 대용량 공유코드부터 제거하며 재시도
    try {
      const compact = entries.map((item, idx) =>
        idx < 2 ? item : { ...item, code: undefined },
      );
      window.localStorage.setItem(RECENT_BUILDS_STORAGE_KEY, JSON.stringify(compact));
    } catch {
      // 프라이빗 모드 등으로 localStorage 쓰기가 완전히 차단된 경우 안전 무시
    }
  }
}

export function loadRecentBuilds(): RecentBuildEntry[] {
  try {
    const raw = window.localStorage.getItem(RECENT_BUILDS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const valid: RecentBuildEntry[] = [];
    for (const item of parsed) {
      if (!item || typeof item !== "object") continue;
      const sid = typeof item.sessionId === "string" ? item.sessionId.trim() : "";
      const game = item.game === "poe1" || item.game === "poe2" ? item.game : null;
      if (!sid || !game) continue;
      valid.push({
        sessionId: sid,
        game,
        name: typeof item.name === "string" && item.name.trim() ? item.name.trim() : "Build",
        className: typeof item.className === "string" ? item.className : "",
        ascendancy: typeof item.ascendancy === "string" ? item.ascendancy : "None",
        level: typeof item.level === "number" && Number.isFinite(item.level) ? item.level : 90,
        code: typeof item.code === "string" && item.code.length > 0 ? item.code : undefined,
        tab: isValidWorkspaceTab(item.tab) ? item.tab : "tree",
        updatedAt:
          typeof item.updatedAt === "number" && Number.isFinite(item.updatedAt)
            ? item.updatedAt
            : Date.now(),
      });
    }
    valid.sort((a, b) => b.updatedAt - a.updatedAt);
    return valid.slice(0, MAX_RECENT_BUILDS);
  } catch {
    return [];
  }
}

export function findRecentBuild(sessionId: string): RecentBuildEntry | null {
  return loadRecentBuilds().find((item) => item.sessionId === sessionId) ?? null;
}

export function upsertRecentBuild(
  entry: RecentBuildEntry,
  replaceSessionId?: string,
): RecentBuildEntry[] {
  const existing = loadRecentBuilds();
  const prevSame = existing.find(
    (item) =>
      item.sessionId === entry.sessionId ||
      (replaceSessionId ? item.sessionId === replaceSessionId : false),
  );
  const merged: RecentBuildEntry = {
    ...prevSame,
    ...entry,
    // 코드가 아직 백그라운드 동기화 전이라면 기존 백업 코드를 유지
    code: entry.code !== undefined ? entry.code : prevSame?.code,
    tab: entry.tab ?? prevSame?.tab ?? "tree",
    updatedAt: entry.updatedAt || Date.now(),
  };
  const rest = existing.filter(
    (item) =>
      item.sessionId !== entry.sessionId &&
      (!replaceSessionId || item.sessionId !== replaceSessionId),
  );
  const next = [merged, ...rest].slice(0, MAX_RECENT_BUILDS);
  writeRecentBuilds(next);
  return next;
}

export function removeRecentBuild(sessionId: string): RecentBuildEntry[] {
  const next = loadRecentBuilds().filter((item) => item.sessionId !== sessionId);
  writeRecentBuilds(next);
  return next;
}

// 상대 시각 포맷 (홈 최근 빌드 카드용)
export function formatRelativeTime(ts: number, isKo: boolean): string {
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 60) return isKo ? "방금 전" : "Just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return isKo ? `${diffMin}분 전` : `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return isKo ? `${diffHr}시간 전` : `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  return isKo ? `${diffDay}일 전` : `${diffDay}d ago`;
}

// 클립보드 복사 (HTTPS/localhost Clipboard API + HTTP 비보안 컨텍스트 폴백)
export async function copyTextToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // 아래 textarea 폴백으로 이어감
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "true");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}
