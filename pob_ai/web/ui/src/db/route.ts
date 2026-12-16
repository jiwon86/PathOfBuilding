import type { GameId } from "../types";
import type { DbSection } from "./types";

export const dbCategories: readonly DbSection[] = ["items", "gems", "classes", "passives", "socketables", "affixes", "history"];
export function isDbPath(path: string) {
  return path === "/db" || path.startsWith("/db/");
}
export function removeBuildParams(url: URL) {
  const original = url.href;
  for (const key of Array.from(url.searchParams.keys())) {
    if (["sid", "sessionid", "pob", "build", "code"].includes(key.toLowerCase())) url.searchParams.delete(key);
  }
  if (/(?:^#|&)\s*(?:pob|build)=/i.test(url.hash)) url.hash = "";
  return original !== url.href;
}
export interface DbRoute {
  game: GameId;
  category: DbSection;
  id?: string;
  params: URLSearchParams;
  invalid: boolean;
}
export function parseDbRoute(address: string, defaultGame: GameId): DbRoute {
  const url = new URL(address, window.location.origin);
  const parts = url.pathname.replace(/\/$/, "").split("/").slice(2);
  const [game = defaultGame, category = "items", key] = parts;
  const validGame = game === "poe1" || game === "poe2";
  const validCategory = dbCategories.includes(category as DbSection);
  let id: string | undefined;
  let invalid = !validGame || !validCategory || parts.length > 3 || ((category === "history" || category === "affixes") && Boolean(key));
  try { id = key ? decodeURIComponent(key) : undefined; } catch { invalid = true; }
  return { game: validGame ? game : defaultGame, category: validCategory ? category as DbSection : "items",
    id, params: url.searchParams, invalid };
}
export function dbPath(game: GameId, category: DbSection, id?: string, params?: URLSearchParams) {
  const query = params?.toString();
  return "/db/" + game + "/" + category + (id ? "/" + encodeURIComponent(id) : "") + (query ? "?" + query : "");
}
