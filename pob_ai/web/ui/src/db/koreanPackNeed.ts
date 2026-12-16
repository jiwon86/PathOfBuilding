// DB 화면이 공식 게임 번역 사전(/api/i18n/<game>/<lang>)을 받아야 하는지 정한다.
// 한국어·영어 UI에서는 추가 네트워크 요청이 절대 발생하지 않도록 기존 규칙을 그대로 보존한다.

import type { LocaleId } from "../locales/registry.ts";
import type { GameId } from "../types";
import type { DbSection } from "./types";

// 영어 화면에서도 사전이 있어야 한국어 검색이 되는 분류. 색인에 한국어 이름이 없는 곳이다.
//  - classes: 한국어 직업·전직·패시브 노드 검색이 사전의 classes·nodesById·nodeNames를 쓴다(DbClassesView).
//  - passives: 한국어 패시브 이름·능력치 검색이 사전의 nodesById·nodeNames를 쓴다(rows.ts).
//  - history: 한국어 전직 이름 검색이 사전의 classes를 쓴다(DbHistoryView).
// 아이템·젬·소켓 장착물은 색인의 nameKo·baseNameKo로, 접사는 접사 자료의 affixKo로 한국어 검색을 한다.
const ENGLISH_UI_PACK_SECTIONS: ReadonlySet<DbSection> = new Set<DbSection>(["classes", "passives", "history"]);

export function dbNeedsKoreanPack(section: DbSection, isKo: boolean): boolean {
  // 한국어 화면은 카드 요약·상세·툴팁의 능력치 번역에 사전을 쓴다.
  return isKo || ENGLISH_UI_PACK_SECTIONS.has(section);
}

/**
 * 현재 게임·DB 탭·UI 언어 기준으로 게임 번역 팩 요청 필요 여부를 판별한다.
 * - `ko`: 기존 한국어 사전 정책(`dbNeedsKoreanPack(section, true)`)
 * - `en`: 기존 영어 UI 정책(`passives`/`history`만 한국어 검색용 사전 요청)
 * - `ja`: PoE 2 DB에서만 `/api/i18n/poe2/ja`를 요청한다(PoE 1에서는 추가 요청 0건).
 * - 기타 미지원 언어: 추가 요청 0건.
 */
export function dbNeedsLocalePack(game: GameId, section: DbSection, lang: LocaleId): boolean {
  if (lang === "ko") return dbNeedsKoreanPack(section, true);
  if (lang === "en") return dbNeedsKoreanPack(section, false);
  if (lang === "ja") return game === "poe2";
  return false;
}
