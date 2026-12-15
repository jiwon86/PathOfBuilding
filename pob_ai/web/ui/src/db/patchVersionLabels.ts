// 패치 이력·스냅샷·빌드 영향 리포트에서 내부 PoB/트리 버전을 숨기고
// 게임 패치 버전 중심으로 정규화·중복 제거하는 공용 유틸

import type { LocaleId } from "../locales/registry.ts";
import type { GameId } from "../types";

export interface VersionedSnapshotLike {
  snapshotId: string;
  capturedAt?: number | null;
  treeVersion?: string | null;
  gameVersion?: string | null;
  label?: string | null;
  displayLabelKo?: string | null;
  displayLabelEn?: string | null;
}

export function formatGameTitle(game: GameId): string {
  return game === "poe2" ? "PoE 2" : "PoE 1";
}

/** 트리 버전("1_0", "3_30")이나 라벨에서 게임 패치 번호("1.0", "3.30")를 추출한다. */
export function extractGameVersion(input: {
  gameVersion?: string | null;
  treeVersion?: string | null;
  label?: string | null;
}): string {
  const direct = (input.gameVersion ?? "").trim();
  if (direct) return direct;
  const tv = (input.treeVersion ?? "").trim();
  if (tv) {
    const match = tv.match(/^(\d+_\d+(?:_\d+)?)/);
    if (match) return match[1].replaceAll("_", ".");
    return tv.replaceAll("_", ".");
  }
  const stripped = stripPobVersion(input.label ?? "");
  const m = stripped.match(/^PoE\s*[12]\s+([0-9]+(?:\.[0-9]+)*)/i);
  return m ? m[1] : "";
}

/** 사용자 노출 문자열에서 내부 `· PoB 0.25.0` / `(PoB 0.24.0)` 표기를 제거한다. */
export function stripPobVersion(raw?: string | null): string {
  if (!raw) return "";
  return raw
    .replace(/\s*·\s*PoB\s+[^\s)·]+/gi, "")
    .replace(/\s*\(\s*PoB\s+[^)]+\)/gi, "")
    .replace(/\bPoE([12])\b/g, "PoE $1")
    .replace(/\s{2,}/g, " ")
    .trim();
}

/** KST 기준 짧은 월.일 표기 (예: "12.13") */
export function formatShortKstDate(ts?: number | null): string | null {
  if (typeof ts !== "number" || !Number.isFinite(ts) || ts <= 0) return null;
  const ms = ts < 1e12 ? ts * 1000 : ts;
  const kst = new Date(ms + 9 * 3600 * 1000);
  const mm = String(kst.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(kst.getUTCDate()).padStart(2, "0");
  return `${mm}.${dd}`;
}

/**
 * 게임 버전(예: 0.5, 1.0)이 2개 이상이면 같은 게임 버전의 중복 스냅샷을
 * 가장 최신 스냅샷 1개로 합쳐 시간순(오래된 버전 → 최신 버전)으로 반환한다.
 */
export function selectDistinctGameSnapshots<T extends VersionedSnapshotLike>(
  snapshots: readonly T[],
): { list: T[]; dedupedByGameVersion: boolean } {
  const chronological = [...snapshots].sort((a, b) => {
    const ta = typeof a.capturedAt === "number" ? a.capturedAt : 0;
    const tb = typeof b.capturedAt === "number" ? b.capturedAt : 0;
    return ta - tb;
  });
  const distinctVersions = new Set(
    chronological.map((sn) => extractGameVersion(sn)).filter(Boolean),
  );
  if (distinctVersions.size < 2) {
    return { list: chronological, dedupedByGameVersion: false };
  }
  const latestByVersion = new Map<string, T>();
  const versionOrder: string[] = [];
  for (const sn of chronological) {
    const key = extractGameVersion(sn) || sn.snapshotId;
    if (!latestByVersion.has(key)) {
      versionOrder.push(key);
    }
    latestByVersion.set(key, sn);
  }
  return {
    list: versionOrder.map((k) => latestByVersion.get(k)!),
    dedupedByGameVersion: true,
  };
}

/** 스냅샷 메타를 유저 친화 게임 버전 문자열("PoE 2 1.0")로 포맷한다. */
export function formatCleanSnapshotLabel(
  sn: VersionedSnapshotLike,
  game: GameId,
  isKo: boolean,
  cleanGameVersionOnly = false,
): string {
  const title = formatGameTitle(game);
  const ver = extractGameVersion(sn);
  if (cleanGameVersionOnly && ver) {
    return `${title} ${ver}`;
  }
  const fromServer = isKo ? sn.displayLabelKo : sn.displayLabelEn;
  if (fromServer && fromServer.trim()) {
    return stripPobVersion(fromServer);
  }
  const base = ver ? `${title} ${ver}` : stripPobVersion(sn.label);
  if (cleanGameVersionOnly) return base || title;
  const shortDate = formatShortKstDate(sn.capturedAt);
  return shortDate ? `${base || title} (${shortDate})` : base || title;
}

/** 버전 전이 문자열("from → to")에서 내부 PoB 버전을 숨기고 동일 버전 중복을 방지한다. */
export function formatCleanTransitionText(
  fromLabel: string,
  toLabel: string,
  langOrIsKo: boolean | LocaleId,
  capturedAt?: number | null,
): string {
  const uiLang: LocaleId =
    typeof langOrIsKo === "boolean" ? (langOrIsKo ? "ko" : "en") : langOrIsKo;
  const left = stripPobVersion(fromLabel);
  const right = stripPobVersion(toLabel);
  if (left && right && left === right) {
    const shortDate = formatShortKstDate(capturedAt);
    if (shortDate) {
      if (uiLang === "ko") return `${right} (${shortDate} 업데이트)`;
      if (uiLang === "ja") return `${right} (${shortDate} アップデート)`;
      return `${right} (${shortDate} update)`;
    }
    if (uiLang === "ko") return `${right} 최근 업데이트`;
    if (uiLang === "ja") return `${right} 最新アップデート`;
    return `${right} Latest Update`;
  }
  if (left && right) return `${left} → ${right}`;
  return right || left;
}
