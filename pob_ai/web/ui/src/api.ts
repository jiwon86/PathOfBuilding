// 백엔드 Starlette REST + SSE API 클라이언트

import type {
  BuildState,
  CompatibleSupportsResponse,
  ConfigLocalizationPack,
  CustomModBlock,
  CustomModLineError,
  GameCatalogue,
  GameId,
  GameKeywordsPack,
  GameLocalizationPack,
  GameSelection,
  GemTooltipData,
  ItemSummary,
  NodeDeltaResponse,
  RecommendJobSnapshot,
  RecommendRequestOptions,
  SinAskResponse,
  TempTranslateResponse,
  TreeAssetManifest,
  TreeLayout,
} from "./types";

export class ApiError extends Error {
  status: number;
  code?: string;
  details?: Record<string, unknown>;

  constructor(
    message: string,
    status: number,
    code?: string,
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new ApiError(
      data.error || `요청 실패 (HTTP ${res.status})`,
      res.status,
      typeof data.code === "string" ? data.code : undefined,
      data.details && typeof data.details === "object"
        ? (data.details as Record<string, unknown>)
        : undefined,
    );
  }
  return data as T;
}

export const api = {
  health: () =>
    requestJson<{ ok: boolean; games: { poe1: boolean; poe2: boolean } }>("/api/health"),

  listSessions: () =>
    requestJson<{
      sessions: Array<{
        sessionId: string;
        name: string;
        game: GameId;
        className: string;
        ascendClassName: string;
        level: number;
      }>;
    }>("/api/sessions"),

  catalogue: (game: GameId) =>
    requestJson<GameCatalogue>(`/api/games/${game}/catalogue`),

  importBuild: (payload: {
    code?: string;
    xml?: string;
    url?: string;
    game?: GameSelection;
    name?: string;
  }) =>
    requestJson<BuildState>("/api/sessions/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  importFile: (file: File, game: GameSelection = "auto", name?: string) => {
    const form = new FormData();
    form.append("file", file);
    form.append("game", game);
    if (name) form.append("name", name);
    return requestJson<BuildState>("/api/sessions/import", {
      method: "POST",
      body: form,
    });
  },

  newBuild: (payload: {
    game: GameId;
    className?: string;
    ascendancy?: string;
    level?: number;
    mainSkill?: { gems: Array<{ name: string; level?: number; quality?: number }>; slot?: string };
    name?: string;
  }) =>
    requestJson<BuildState>("/api/sessions/new", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  getSession: (sid: string) => requestJson<BuildState>(`/api/sessions/${sid}`),

  deleteSession: (sid: string) =>
    requestJson<{ deleted: boolean }>(`/api/sessions/${sid}`, { method: "DELETE" }),

  exportSession: (sid: string) =>
    requestJson<{ game: GameId; code: string; xml: string; filename: string }>(
      `/api/sessions/${sid}/export`,
    ),

  treeLayout: (sid: string, includeDynamic = false) =>
    requestJson<TreeLayout>(
      `/api/sessions/${sid}/tree-layout?include_dynamic=${includeDynamic ? "true" : "false"}`,
      { cache: "no-cache" },
    ),

  treeAssetsManifest: (game: GameId, treeVersion: string) =>
    requestJson<TreeAssetManifest>(
      `/api/tree-assets/${encodeURIComponent(game)}/${encodeURIComponent(treeVersion)}/manifest?v=2`,
      { cache: "no-cache" },
    ),

  treeAssetSheetUrl: (
    game: GameId,
    treeVersion: string,
    sheetKeyOrFile: string,
    versionToken?: string,
  ) => {
    const base =
      sheetKeyOrFile.startsWith("/") || sheetKeyOrFile.startsWith("http")
        ? sheetKeyOrFile
        : `/api/tree-assets/${encodeURIComponent(game)}/${encodeURIComponent(treeVersion)}/sheet/${encodeURIComponent(sheetKeyOrFile)}`;
    if (!versionToken) return base;
    const sep = base.includes("?") ? "&" : "?";
    return `${base}${sep}v=${encodeURIComponent(versionToken)}`;
  },

  patchCharacter: (
    sid: string,
    body: {
      name?: string;
      className?: string;
      ascendancy?: string;
      bloodline?: string;
      level?: number;
      activeWeaponSet?: 1 | 2;
    },
  ) =>
    requestJson<BuildState>(`/api/sessions/${sid}/character`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  allocateNode: (
    sid: string,
    nodeId: number,
    opts?: {
      masteryEffect?: number;
      attribute?: string;
      attributeIndex?: number;
      weaponSet?: 0 | 1 | 2;
    },
  ) =>
    requestJson<BuildState>(`/api/sessions/${sid}/tree/allocate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nodeId, ...(opts ?? {}) }),
    }),

  deallocateNode: (sid: string, nodeId: number) =>
    requestJson<BuildState>(`/api/sessions/${sid}/tree/deallocate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nodeId }),
    }),

  treeNodeDelta: (
    sid: string,
    nodeId: number,
    opts?: { attribute?: string; weaponSet?: 0 | 1 | 2; signal?: AbortSignal },
  ) => {
    const qs = new URLSearchParams({ nodeId: String(nodeId) });
    if (opts?.attribute) qs.set("attribute", opts.attribute);
    if (opts?.weaponSet !== undefined && opts.weaponSet > 0) {
      qs.set("weaponSet", String(opts.weaponSet));
    }
    return requestJson<NodeDeltaResponse>(
      `/api/sessions/${sid}/tree/node-delta?${qs.toString()}`,
      opts?.signal ? { signal: opts.signal } : undefined,
    );
  },

  updateSkills: (
    sid: string,
    body: { groups?: unknown[]; mainSocketGroup?: number },
  ) =>
    requestJson<BuildState>(`/api/sessions/${sid}/skills`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  patchSkillGem: (
    sid: string,
    body: {
      group: number;
      index: number;
      name?: string | null;
      level?: number;
      quality?: number;
      enabled?: boolean;
      count?: number;
      skillPart?: number;
    },
  ) =>
    requestJson<BuildState>(`/api/sessions/${sid}/skills/gem`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  compatibleSupports: (sid: string, group: number, replaceIndex?: number) => {
    const qs = new URLSearchParams();
    if (replaceIndex !== undefined) qs.set("replaceIndex", String(replaceIndex));
    const q = qs.toString();
    return requestJson<CompatibleSupportsResponse>(
      `/api/sessions/${sid}/skills/${group}/supports${q ? `?${q}` : ""}`,
    );
  },

  gemTooltip: (
    sid: string,
    params: { name: string; level?: number; quality?: number; support?: boolean },
  ) => {
    const qs = new URLSearchParams({ name: params.name });
    if (params.level !== undefined) qs.set("level", String(params.level));
    if (params.quality !== undefined) qs.set("quality", String(params.quality));
    if (params.support !== undefined) qs.set("support", params.support ? "1" : "0");
    return requestJson<{ tooltip: GemTooltipData; iconUrl?: string | null }>(
      `/api/sessions/${sid}/skills/gem-tooltip?${qs.toString()}`,
    );
  },

  slotDetail: (sid: string, slot: string) =>
    requestJson<{
      slot: Record<string, unknown>;
      availableRunes: {
        sockets: number;
        runes: Array<{ name: string; type: string; lines: string[]; levelReq: number }>;
      };
    }>(`/api/sessions/${sid}/items/${encodeURIComponent(slot)}`),

  slotBases: (sid: string, slot: string) =>
    requestJson<{
      bases: Array<{ name: string; type: string; rarity: string; iconUrl?: string | null }>;
      uniques: Array<{ title: string; baseName: string; type: string; iconUrl?: string | null }>;
    }>(`/api/sessions/${sid}/items/${encodeURIComponent(slot)}/bases`),

  uniqueDetail: (sid: string, title: string, baseName?: string) => {
    const qs = baseName ? `?baseName=${encodeURIComponent(baseName)}` : "";
    return requestJson<{ item: ItemSummary }>(
      `/api/sessions/${sid}/items/unique/${encodeURIComponent(title)}${qs}`,
    );
  },

  equipItem: (
    sid: string,
    body: {
      slot: string;
      unique?: string;
      baseName?: string;
      raw?: string;
      variant?: string;
      altVariants?: string[];
      variantGroups?: Record<string, number>;
      anoint?: string;
      runes?: string[];
      flaskActive?: boolean;
    },
  ) =>
    requestJson<BuildState>(`/api/sessions/${sid}/items/equip`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  unequipItem: (sid: string, slot: string) =>
    requestJson<BuildState>(`/api/sessions/${sid}/items/unequip`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slot }),
    }),

  setFlaskActive: (sid: string, slot: string, active: boolean) =>
    requestJson<BuildState>(`/api/sessions/${sid}/items/flask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slot, active }),
    }),

  updateConfig: (
    sid: string,
    body: {
      values?: Record<string, unknown>;
      customMods?: string;
      customModsBlocks?: CustomModBlock[];
      preset?: "honest" | "pinnacle" | "mapping" | "boss" | "uber" | "reset_combat" | "reset" | string;
    },
  ) =>
    requestJson<BuildState>(`/api/sessions/${sid}/config`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  validateCustomMods: (
    sid: string,
    body: { customMods?: string; customModsBlocks?: CustomModBlock[] },
  ) =>
    requestJson<{ valid: boolean; lines: CustomModLineError[] }>(
      `/api/sessions/${sid}/config/validate-custom-mods`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      },
    ),

  configTooltip: (sid: string, optionId: string) =>
    requestJson<{ optionId: string; tooltip: string | null; tooltipKo?: string | null }>(
      `/api/sessions/${sid}/config/tooltip/${encodeURIComponent(optionId)}`,
    ),

  configLocalization: (game: GameId, refresh = false) =>
    requestJson<ConfigLocalizationPack>(
      `/api/games/${encodeURIComponent(game)}/config-i18n${refresh ? "?refresh=1" : ""}`,
      { cache: "no-cache" },
    ),

  diagnose: (sid: string) =>
    requestJson<Record<string, unknown>>(`/api/sessions/${sid}/diagnose`),

  startRecommend: (sid: string, body: RecommendRequestOptions = {}) =>
    requestJson<RecommendJobSnapshot>(`/api/sessions/${sid}/recommend`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  variantXmlUrl: (jobId: string, variantId: string) =>
    `/api/jobs/${encodeURIComponent(jobId)}/variants/${encodeURIComponent(variantId)}/xml`,

  getJob: (jobId: string) =>
    requestJson<RecommendJobSnapshot>(`/api/jobs/${jobId}`),

  openVariant: (jobId: string, variantId: string, name?: string) =>
    requestJson<BuildState>(`/api/jobs/${jobId}/open-variant`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ variantId, name }),
    }),

  localizationPack: (game: GameId, refresh = false) =>
    requestJson<GameLocalizationPack>(
      `/api/i18n/${encodeURIComponent(game)}/ko${refresh ? "?refresh=1" : ""}`,
      { cache: "no-cache" },
    ),

  keywordsPack: (game: GameId, refresh = false) =>
    requestJson<GameKeywordsPack>(
      `/api/games/${encodeURIComponent(game)}/keywords${refresh ? "?refresh=1" : ""}`,
      { cache: "no-cache" },
    ),

  tempTranslate: (game: GameId, texts: string[]) =>
    requestJson<TempTranslateResponse>("/api/i18n/translate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game, texts }),
    }),

  askSin: (
    sid: string,
    body: {
      prompt: string;
      lang?: "ko" | "en";
      focus?: "auto" | "dps" | "ehp" | "balanced" | "sustain";
    },
  ) =>
    requestJson<SinAskResponse>(`/api/sessions/${sid}/sin/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
};
