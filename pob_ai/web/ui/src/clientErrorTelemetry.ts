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
  "CraftSimulatorPage",
  "AdminView",
  "App",
  "Other",
] as const;

export type ClientErrorComponent = (typeof CLIENT_ERROR_COMPONENTS)[number];

const CLIENT_ERROR_COMPONENT_SET = new Set<string>(CLIENT_ERROR_COMPONENTS);

// not_a_function 오류 시 난독화 번들에서도 호출 메서드를 특정하기 위한 정적 JS 내장 메서드 허용 목록.
// 백엔드 admin_error_logs.py의 _UI_ERROR_METHODS와 정확히 일치해야 한다.
export const CLIENT_ERROR_METHODS = [
  "map",
  "filter",
  "forEach",
  "find",
  "some",
  "every",
  "reduce",
  "flatMap",
  "slice",
  "join",
  "includes",
  "indexOf",
  "startsWith",
  "endsWith",
  "toLowerCase",
  "toUpperCase",
  "trim",
  "split",
  "replace",
  "replaceAll",
  "match",
  "test",
  "at",
  "toFixed",
  "toLocaleString",
  "addEventListener",
  "removeEventListener",
  "then",
] as const;

export type ClientErrorMethod = (typeof CLIENT_ERROR_METHODS)[number];

const CLIENT_ERROR_METHOD_SET = new Set<string>(CLIENT_ERROR_METHODS);
const SAFE_BUILD_ID_RE = /^(?:dev|[0-9a-f]{7,12})$/;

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

/**
 * not_a_function 오류 메시지에서 허용된 JS 내장 메서드명만 추출한다.
 * 그 외 원인이나 목록에 없는 식별자는 undefined를 반환해 원문·변수명 유출을 막는다.
 */
export function extractSafeNotAFunctionMethod(
  error: Error,
  reason: ClientErrorReason,
): ClientErrorMethod | undefined {
  if (reason !== "not_a_function") {
    return undefined;
  }
  const msg = typeof error?.message === "string" ? error.message : "";
  if (!msg) {
    return undefined;
  }
  // V8 / Firefox / Safari("x.map is not a function" 또는 "near '...x.map...'") 패턴에서 점(.) 뒤 메서드명만 추출
  const match =
    /\.([A-Za-z][A-Za-z0-9_]*)\s+is not a function\b/.exec(msg) ??
    /\(\s*near\s+['"][^'"]*\.([A-Za-z][A-Za-z0-9_]*)\b/.exec(msg);
  const candidate = match?.[1];
  if (candidate && CLIENT_ERROR_METHOD_SET.has(candidate)) {
    return candidate as ClientErrorMethod;
  }
  return undefined;
}

/** 프론트엔드 번들 빌드 식별자가 안전한 형식(dev 또는 7~12자 소문자 hex)인지 검증한다. */
export function sanitizeClientBuildId(raw: unknown): string | undefined {
  if (typeof raw !== "string") {
    return undefined;
  }
  const normalized = raw.trim().toLowerCase();
  return SAFE_BUILD_ID_RE.test(normalized) ? normalized : undefined;
}

/** 공유·세션·사용자 식별자를 제거한 페이지 경로 범주만 반환한다. */
export function sanitizeTelemetryPagePath(rawPathname: string): string {
  const path = (rawPathname || "/").split("?")[0].trim() || "/";
  if (path === "/") return "/";
  if (path === "/b" || path.startsWith("/b/")) return "/b/:id";
  if (path === "/g" || path.startsWith("/g/")) return "/g/:id";
  if (path === "/db" || path.startsWith("/db/")) return "/db";
  if (path === "/craft" || path.startsWith("/craft/")) return "/craft";
  if (path === "/war" || path.startsWith("/war/")) return "/war";
  if (path === "/guides" || path.startsWith("/guides/")) return "/guides";
  if (path === "/download" || path.startsWith("/download/")) return "/download";
  if (path === "/admin" || path.startsWith("/admin/")) return "/admin";
  if (path === "/overlay/pair" || path.startsWith("/overlay/pair/")) return "/overlay/pair";
  return "/other";
}
