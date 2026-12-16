// 클라이언트 렌더링 오류를 개인정보·원문 없이 안전 열거형(reason·component·path)으로 정규화하는 순수 유틸.
// 백엔드 admin_error_logs.py의 화이트리스트와 정확히 일치해야 한다.

export const CLIENT_ERROR_REASONS = [
  "read_of_nullish",
  "not_a_function",
  "not_iterable",
  "invalid_hook",
  "dom_mutation",
  "chunk_load",
  "dialog_api",
  "other",
] as const;

export type ClientErrorReason = (typeof CLIENT_ERROR_REASONS)[number];

export const CLIENT_ERROR_COMPONENTS = [
  "ItemsTab",
  "PoeItemTooltip",
  "PoeRuneTooltip",
  "ItemCompareModal",
  "TabDetailSurface",
  "SlotSilhouette",
  "TreeTab",
  "SkillsTab",
  "CombatConfigTab",
  "SinAdvisorPanel",
  "BuildOverview",
  "GuideEditor",
  "DbView",
  "AdminView",
  "App",
  "Other",
] as const;

export type ClientErrorComponent = (typeof CLIENT_ERROR_COMPONENTS)[number];

const CLIENT_ERROR_COMPONENT_SET = new Set<string>(CLIENT_ERROR_COMPONENTS);

/** 원문 메시지를 외부에 노출하지 않고 고정된 안전 원인 열거형으로 분류한다. */
export function classifyClientErrorReason(error: Error, isChunk = false): ClientErrorReason {
  const msg = typeof error?.message === "string" ? error.message : "";
  const name = typeof error?.name === "string" ? error.name : "";
  if (
    isChunk ||
    /loading chunk|dynamically imported module|importing a module script failed|chunkloaderror/i.test(
      `${name} ${msg}`,
    )
  ) {
    return "chunk_load";
  }
  if (/showModal|HTMLDialogElement/i.test(msg)) {
    return "dialog_api";
  }
  if (
    /rendered more hooks|rendered fewer hooks|invalid hook call|minified react error #(?:300|310|321)/i.test(
      msg,
    )
  ) {
    return "invalid_hook";
  }
  if (
    name === "NotFoundError" ||
    /removeChild|insertBefore|not a child of this node/i.test(msg)
  ) {
    return "dom_mutation";
  }
  if (/is not a function|not a function/i.test(msg)) {
    return "not_a_function";
  }
  if (/is not iterable|not iterable/i.test(msg)) {
    return "not_iterable";
  }
  if (
    /cannot read propert|null is not an object|undefined is not an object|can't access property|cannot destructure property|of undefined|of null/i.test(
      msg,
    )
  ) {
    return "read_of_nullish";
  }
  return "other";
}

/** React componentStack에서 허용 목록에 등록된 가장 안쪽 컴포넌트 이름만 추출한다. */
export function extractSafeComponentName(componentStack?: string): ClientErrorComponent {
  if (typeof componentStack !== "string" || !componentStack) {
    return "Other";
  }
  for (const rawLine of componentStack.split(/\r?\n/)) {
    const match = /^\s*at\s+([A-Za-z][A-Za-z0-9_]*)/.exec(rawLine);
    const candidate = match?.[1];
    if (candidate && candidate !== "Other" && CLIENT_ERROR_COMPONENT_SET.has(candidate)) {
      return candidate as ClientErrorComponent;
    }
  }
  return "Other";
}

/** 공유·세션·사용자 식별자를 제거한 페이지 경로 범주만 반환한다. */
export function sanitizeTelemetryPagePath(rawPathname: string): string {
  const path = (rawPathname || "/").split("?")[0].trim() || "/";
  if (path === "/") return "/";
  if (path === "/b" || path.startsWith("/b/")) return "/b/:id";
  if (path === "/g" || path.startsWith("/g/")) return "/g/:id";
  if (path === "/db" || path.startsWith("/db/")) return "/db";
  if (path === "/guides" || path.startsWith("/guides/")) return "/guides";
  if (path === "/download" || path.startsWith("/download/")) return "/download";
  if (path === "/admin" || path.startsWith("/admin/")) return "/admin";
  if (path === "/overlay/pair" || path.startsWith("/overlay/pair/")) return "/overlay/pair";
  return "/other";
}
