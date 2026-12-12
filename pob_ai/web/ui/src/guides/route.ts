export interface GuideRoute {
  kind: "list" | "detail";
  guideId?: string;
  params: URLSearchParams;
  invalid: boolean;
}

export function isGuidesPath(path: string): boolean {
  const pathname = path.split(/[?#]/, 1)[0];
  return pathname === "/guides" || pathname.startsWith("/guides/") || pathname === "/g" || pathname.startsWith("/g/");
}

export function parseGuideRoute(address: string): GuideRoute {
  const url = new URL(address, window.location.origin);
  const path = url.pathname.replace(/\/$/, "");
  const params = url.searchParams;
  if (path === "/guides") return { kind: "list", params, invalid: false };

  const match = /^\/g\/([^/]+)$/.exec(path);
  if (match) {
    try {
      const guideId = decodeURIComponent(match[1]);
      if (guideId.trim() && !/[\/\\\u0000-\u001f]/.test(guideId)) {
        return { kind: "detail", guideId, params, invalid: false };
      }
    } catch {
      // 잘못 인코딩된 공유 링크도 앱의 잘못된 주소 안내로 처리한다.
    }
  }
  return { kind: "detail", params, invalid: true };
}

function withParams(path: string, params?: URLSearchParams): string {
  const query = params?.toString();
  return query ? path + "?" + query : path;
}

export function guideListPath(params?: URLSearchParams): string {
  return withParams("/guides", params);
}

export function guideDetailPath(guideId: string, params?: URLSearchParams): string {
  return withParams("/g/" + encodeURIComponent(guideId), params);
}
