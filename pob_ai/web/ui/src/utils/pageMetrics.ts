/**
 * 실제 브라우저 JS 실행이 확인된 페이지 진입·라우트 전환만 프라이버시 안전 비컨으로 보고한다.
 * - URL 경로/세션 ID/쿼리스트링·쿠키·Referer는 전송하지 않고 허용된 페이지 분류 버킷만 전송한다.
 * - 자동화 브라우저(navigator.webdriver) 및 관리자(/admin) 경로는 집계에서 제외한다.
 */

export type PageviewBucket =
  | "home"
  | "build"
  | "db"
  | "craft"
  | "guides"
  | "download"
  | "overlay_pair"
  | "war";

/** URL pathname을 서버 허용 페이지 버킷으로 분류한다. 집계 대상이 아니면 null을 반환한다. */
export function classifyPageviewBucket(pathname: string): PageviewBucket | null {
  const raw = (pathname || "/").split(/[?#]/)[0] || "/";
  const normalized = raw.length > 1 ? raw.replace(/\/+$/, "") : raw;
  if (normalized === "/") return "home";
  if (
    normalized.startsWith("/b/") &&
    normalized.length > 3 &&
    !normalized.slice(3).includes("/")
  ) {
    return "build";
  }
  if (normalized === "/db" || normalized.startsWith("/db/")) return "db";
  if (
    normalized === "/guides" ||
    normalized.startsWith("/guides/") ||
    (normalized.startsWith("/g/") &&
      normalized.length > 3 &&
      !normalized.slice(3).includes("/"))
  ) {
    return "guides";
  }
  if (normalized === "/download" || normalized.startsWith("/download/")) {
    return "download";
  }
  if (normalized === "/overlay/pair" || normalized.startsWith("/overlay/pair/")) {
    return "overlay_pair";
  }
  if (normalized === "/craft" || normalized.startsWith("/craft/")) return "craft";
  if (normalized === "/war" || normalized.startsWith("/war/")) return "war";
  return null;
}

// StrictMode 이중 마운트 및 언어/쿼리 변경 재렌더로 인한 연속 중복 보고를 방지한다.
let lastReportedPathKey = "";

export function canReportMetrics(): boolean {
  return typeof window !== "undefined" && typeof fetch === "function" &&
    (typeof navigator === "undefined" || navigator.webdriver !== true);
}

export function postMetric(kind: "pageview" | "engagement", body: object): void {
  void fetch(`/api/metrics/${kind}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      [kind === "pageview" ? "X-POB-Pageview" : "X-POB-Engagement"]: "1",
    },
    body: JSON.stringify(body),
    credentials: "omit",
    referrerPolicy: "no-referrer",
    keepalive: true,
  }).catch(() => {
    // 통계 전송 실패는 화면 탐색을 막지 않는다.
  });
}

/** 현재 경로의 페이지뷰를 백엔드 비컨(POST /api/metrics/pageview)으로 전송한다. */
export function reportPageview(pathname: string): boolean {
  if (!canReportMetrics()) return false;
  const bucket = classifyPageviewBucket(pathname);
  if (!bucket) return false;

  const cleanPath = ((pathname || "/").split(/[?#]/)[0] || "/").replace(
    /\/+$/,
    "",
  ) || "/";
  const pathKey = `${bucket}:${cleanPath}`;
  if (lastReportedPathKey === pathKey) return false;
  lastReportedPathKey = pathKey;

  postMetric("pageview", { page: bucket });
  return true;
}
