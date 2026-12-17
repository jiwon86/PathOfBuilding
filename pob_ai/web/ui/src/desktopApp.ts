// Windows 데스크톱 앱 다운로드 라우트·실행 환경 판별·표시 포맷 공용 순수 헬퍼

export const DOWNLOAD_ROUTE_PATH = "/download";
export const DESKTOP_DOWNLOAD_ENDPOINT = "/desktop/download";

const DESKTOP_UA_RE = /\bPOB-AGENT-Desktop\/([0-9A-Za-z._-]{1,32})/;
const SAFE_RELEASE_PATH_RE =
  /^\/desktop\/(?:download|releases\/[A-Za-z0-9._-]{1,120}\.(?:exe|msi|zip))$/;

/** 현재 경로가 전용 데스크톱 앱 다운로드 페이지(/download)인지 판별한다. */
export function isDownloadPath(pathname: string): boolean {
  const clean = (pathname.split("?")[0] ?? "").replace(/\/+$/, "") || "/";
  return clean === DOWNLOAD_ROUTE_PATH;
}

/** User-Agent에서 POB AGENT 데스크톱 앱(WebView2) 버전을 추출한다. */
export function parseDesktopAppVersion(userAgent?: string | null): string | null {
  const ua =
    typeof userAgent === "string"
      ? userAgent
      : typeof navigator !== "undefined"
        ? navigator.userAgent
        : "";
  const match = DESKTOP_UA_RE.exec(ua);
  return match?.[1] ?? null;
}

/** 현재 페이지가 POB AGENT Windows 데스크톱 앱 내부 WebView2에서 열려 있는지 판별한다. */
export function isRunningInDesktopApp(userAgent?: string | null): boolean {
  return parseDesktopAppVersion(userAgent) !== null;
}

const WINDOWS_UA_RE = /\bWindows\b/i;
const MOBILE_UA_RE = /\b(?:Android|iPhone|iPad|iPod|Mobile|IEMobile)\b/i;

/** 설치 유도 배너 노출 대상인 일반 Windows 데스크톱 브라우저인지 판별한다(앱 내부·모바일·타 OS 제외). */
export function isWindowsDesktopBrowser(userAgent?: string | null): boolean {
  const ua =
    typeof userAgent === "string"
      ? userAgent
      : typeof navigator !== "undefined"
        ? navigator.userAgent
        : "";
  if (!ua || isRunningInDesktopApp(ua)) return false;
  if (MOBILE_UA_RE.test(ua)) return false;
  return WINDOWS_UA_RE.test(ua);
}

/** 서버가 반환한 다운로드 URL이 신뢰된 동일 출처 상대경로인지 방어적으로 검증한다. */
export function isSafeRelativeDownloadUrl(url: string | null | undefined): url is string {
  return typeof url === "string" && SAFE_RELEASE_PATH_RE.test(url.trim());
}

/** 설치 파일 바이트 크기를 읽기 쉬운 단위로 포맷한다. */
export function formatInstallerBytes(bytes: number | null | undefined): string {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes <= 0) return "";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(2)} MB`;
  return `${(mb / 1024).toFixed(2)} GB`;
}

/** 긴 SHA-256 해시를 요약 표기(앞 12자…뒤 8자)로 축약한다. */
export function abbreviateSha256(hash: string | null | undefined): string {
  if (typeof hash !== "string") return "";
  const clean = hash.trim().toLowerCase();
  if (clean.length <= 24) return clean;
  return `${clean.slice(0, 12)}…${clean.slice(-8)}`;
}

/** 현재 선택된 UI 언어에 맞는 릴리즈 노트를 우선 반환하고, 없을 때만 기본 노트로 폴백한다. */
export function resolveLocalizedReleaseNotes(
  release: {
    notes?: string | null;
    notesByLang?: { ko?: string; en?: string; ja?: string } | null;
  } | null | undefined,
  lang: string,
): string | null {
  if (!release) return null;
  const byLang = release.notesByLang;
  if (byLang) {
    if (lang === "ko" && byLang.ko?.trim()) return byLang.ko.trim();
    if (lang === "en" && byLang.en?.trim()) return byLang.en.trim();
    if (lang === "ja" && byLang.ja?.trim()) return byLang.ja.trim();
  }
  const fallback = release.notes?.trim();
  return fallback || null;
}
