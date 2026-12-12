// PoB 공유코드 · 외부 공유 URL · XML · PoE 2 인게임 .build 입력 판별 및 임포트 페이로드 변환 공용 모듈

import { extractShareCodeFromHash } from "./sessionStorage";
import type { GameSelection } from "./types";

export const BUILD_FILE_ACCEPT = ".xml,.txt,.build,.json";

export const EXTERNAL_BUILD_URL_RE =
  /^https?:\/\/(?:www\.)?(pobb\.in|maxroll\.gg|poe\.ninja|poe2\.ninja|pob\.codes|poe2db\.tw|poedb\.tw|pastebin\.com|rentry\.co|mobalytics\.gg)\//i;

export type BuildInputKind = "empty" | "url" | "share-url" | "xml" | "build" | "code";

export function detectBuildInputKind(raw: string): BuildInputKind {
  const trimmed = raw.trim();
  if (!trimmed) return "empty";
  if (extractShareCodeFromHash(trimmed)) return "share-url";
  if (EXTERNAL_BUILD_URL_RE.test(trimmed)) return "url";
  if (trimmed.startsWith("<")) return "xml";
  if (trimmed.startsWith("{")) return "build";
  return "code";
}

export function detectExternalUrlBadge(raw: string): string {
  const m = raw.trim().match(EXTERNAL_BUILD_URL_RE);
  if (!m) return "URL";
  const host = m[1].toLowerCase();
  if (host === "maxroll.gg") return "Maxroll";
  if (host === "poe.ninja" || host === "poe2.ninja") return "poe.ninja";
  if (host === "pobb.in") return "pobb.in";
  if (host === "pob.codes") return "pob.codes";
  if (host === "poe2db.tw" || host === "poedb.tw") return host;
  if (host === "pastebin.com") return "Pastebin";
  if (host === "rentry.co") return "Rentry";
  if (host === "mobalytics.gg") return "Mobalytics";
  return host;
}

export function resolveBuildImportPayload(
  raw: string,
  opts?: { game?: GameSelection; name?: string; mode?: "auto" | "code" | "url" },
): { code?: string; url?: string; xml?: string; game?: GameSelection; name?: string } {
  const trimmed = raw.trim();
  const game = opts?.game ?? "auto";
  const name = opts?.name?.trim() || undefined;
  const hashCode = extractShareCodeFromHash(trimmed);
  if (hashCode) {
    return { code: hashCode, game, ...(name ? { name } : {}) };
  }
  if (opts?.mode === "url") {
    return { url: trimmed, game, ...(name ? { name } : {}) };
  }
  if (opts?.mode !== "code" && EXTERNAL_BUILD_URL_RE.test(trimmed)) {
    return { url: trimmed, game, ...(name ? { name } : {}) };
  }
  if (trimmed.startsWith("<") || trimmed.startsWith("{")) {
    return { xml: trimmed, game, ...(name ? { name } : {}) };
  }
  return { code: trimmed, game, ...(name ? { name } : {}) };
}
