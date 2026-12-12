// 빌드 공략(Guides) HTTP API 클라이언트 (워커 0 열람 · Google OAuth 작성·발행 · 단계 스냅샷 캡처)

import { ApiError } from "../api";
import type { GameId, SelectPresetRequest, TreeLayout } from "../types";
import type {
  GuideBrokenLink,
  GuideDetail,
  GuideDocument,
  GuideListFacets,
  GuideStageSnapshot,
  GuideSummary,
  GuideVisibility,
  MyGuideSummary,
} from "./types";

export interface GuideListParams {
  game?: GameId | "";
  className?: string;
  ascendancy?: string;
  tag?: string;
  q?: string;
  sort?: "latest" | "likes" | "views";
  page?: number;
  pageSize?: number;
}

export interface GuideListResponse {
  items: GuideSummary[];
  total: number;
  page: number;
  pageSize: number;
  facets?: GuideListFacets;
}

export interface GuideDetailResponse {
  guide: GuideDetail;
  canEdit: boolean;
  hasUnpublishedChanges: boolean;
}

export interface GuideCreateResponse {
  guideId: string;
  guide: GuideDetail;
}

export interface GuideCaptureStageResponse {
  snapshot: GuideStageSnapshot;
  displaced: string[];
  guide: GuideDetail;
}

export interface GuidePublishResponse {
  guide: GuideDetail;
  publishedAt: number;
}

export interface GuideLikeResponse {
  liked: boolean;
  likes: number;
}

export interface GuideForkStageResponse {
  sessionId: string;
  game: GameId;
  url: string;
}

export class GuideBrokenLinksError extends ApiError {
  readonly brokenLinks: GuideBrokenLink[];

  constructor(message: string, brokenLinks: GuideBrokenLink[]) {
    super(message, 422, "broken_links");
    this.name = "GuideBrokenLinksError";
    this.brokenLinks = brokenLinks;
  }
}

async function guideRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });

  if (res.status === 204) {
    return undefined as unknown as T;
  }

  let data: Record<string, unknown> = {};
  try {
    data = (await res.json()) as Record<string, unknown>;
  } catch {
    data = {};
  }

  if (!res.ok) {
    const msg =
      (typeof data.error === "string" && data.error) ||
      (typeof data.detail === "string" && data.detail) ||
      `HTTP ${res.status}`;
    if (res.status === 422 && data.code === "broken_links" && Array.isArray(data.brokenLinks)) {
      throw new GuideBrokenLinksError(msg, data.brokenLinks as GuideBrokenLink[]);
    }
    const code = typeof data.code === "string" ? data.code : undefined;
    throw new ApiError(msg, res.status, code);
  }
  return data as unknown as T;
}

// 본문과 패시브 칩의 동시 요청만 공유한다. 다시 열 때는 접근 권한과 ETag를 서버에서 재검증한다.
const pendingLayouts = new Map<string, Promise<TreeLayout>>();

export const guideApi = {
  list(params: GuideListParams = {}, signal?: AbortSignal): Promise<GuideListResponse> {
    const qs = new URLSearchParams();
    if (params.game) qs.set("game", params.game);
    if (params.className) qs.set("className", params.className);
    if (params.ascendancy) qs.set("ascendancy", params.ascendancy);
    if (params.tag) qs.set("tag", params.tag);
    if (params.q) qs.set("q", params.q);
    if (params.sort) qs.set("sort", params.sort);
    if (params.page && params.page > 1) qs.set("page", String(params.page));
    if (params.pageSize) qs.set("pageSize", String(params.pageSize));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return guideRequest<GuideListResponse>(`/api/guides${suffix}`, { method: "GET", signal });
  },

  listMine(signal?: AbortSignal): Promise<{ items: MyGuideSummary[] }> {
    return guideRequest<{ items: MyGuideSummary[] }>("/api/me/guides", { method: "GET", signal });
  },

  get(guideId: string, signal?: AbortSignal): Promise<GuideDetailResponse> {
    return guideRequest<GuideDetailResponse>(
      `/api/guides/${encodeURIComponent(guideId)}`,
      { method: "GET", signal },
    );
  },

  getTreeLayout(
    guideId: string,
    treeVersion: string,
    signal?: AbortSignal,
  ): Promise<TreeLayout> {
    const key = `${guideId}::${treeVersion}`;
    const existing = pendingLayouts.get(key);
    if (existing) return existing;
    const req = guideRequest<TreeLayout>(
      `/api/guides/${encodeURIComponent(guideId)}/tree-layout/${encodeURIComponent(treeVersion)}`,
      { method: "GET", signal },
    ).finally(() => {
      pendingLayouts.delete(key);
    });
    pendingLayouts.set(key, req);
    return req;
  },

  create(body: {
    game: GameId;
    sourceSessionId?: string;
    title?: string;
    initialPresetName?: string;
  }): Promise<GuideCreateResponse> {
    return guideRequest<GuideCreateResponse>("/api/guides", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  saveDraft(
    guideId: string,
    document: GuideDocument,
  ): Promise<{ guide: GuideDetail; updatedAt: number }> {
    return guideRequest<{ guide: GuideDetail; updatedAt: number }>(
      `/api/guides/${encodeURIComponent(guideId)}/draft`,
      {
        method: "PUT",
        body: JSON.stringify({ document }),
      },
    );
  },

  captureStage(
    guideId: string,
    body: {
      sessionId: string;
      stageId: string;
      preset?: SelectPresetRequest;
      presetLabel?: string;
    },
  ): Promise<GuideCaptureStageResponse> {
    return guideRequest<GuideCaptureStageResponse>(
      `/api/guides/${encodeURIComponent(guideId)}/capture-stage`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  },

  publish(
    guideId: string,
    visibility: Exclude<GuideVisibility, "draft">,
  ): Promise<GuidePublishResponse> {
    return guideRequest<GuidePublishResponse>(
      `/api/guides/${encodeURIComponent(guideId)}/publish`,
      {
        method: "POST",
        body: JSON.stringify({ visibility }),
      },
    );
  },

  unpublish(guideId: string): Promise<{ guide: GuideDetail }> {
    return guideRequest<{ guide: GuideDetail }>(
      `/api/guides/${encodeURIComponent(guideId)}/unpublish`,
      {
        method: "POST",
        body: JSON.stringify({}),
      },
    );
  },

  remove(guideId: string): Promise<void> {
    return guideRequest<void>(`/api/guides/${encodeURIComponent(guideId)}`, {
      method: "DELETE",
    });
  },

  toggleLike(guideId: string): Promise<GuideLikeResponse> {
    return guideRequest<GuideLikeResponse>(
      `/api/guides/${encodeURIComponent(guideId)}/like`,
      {
        method: "POST",
        body: JSON.stringify({}),
      },
    );
  },

  forkStage(guideId: string, stageId: string): Promise<GuideForkStageResponse> {
    return guideRequest<GuideForkStageResponse>(
      `/api/guides/${encodeURIComponent(guideId)}/stages/${encodeURIComponent(stageId)}/fork`,
      {
        method: "POST",
        body: JSON.stringify({}),
      },
    );
  },
};
