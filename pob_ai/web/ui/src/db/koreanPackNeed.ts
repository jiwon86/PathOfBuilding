// DB 화면이 공식 한국어 사전(/api/i18n/<game>/ko, PoE 2 기준 압축 약 1.9 MB)을 받아야 하는지 정한다.

import type { DbSection } from "./types";

// 영어 화면에서도 사전이 있어야 한국어 검색이 되는 분류. 색인에 한국어 이름이 없는 곳이다.
//  - passives: 한국어 패시브 이름·능력치 검색이 사전의 nodesById·nodeNames를 쓴다(rows.ts).
//  - history: 한국어 전직 이름 검색이 사전의 classes를 쓴다(DbHistoryView).
// 아이템·젬·소켓 장착물은 색인의 nameKo·baseNameKo로, 접사는 접사 자료의 affixKo로 한국어 검색을 한다.
const ENGLISH_UI_PACK_SECTIONS: ReadonlySet<DbSection> = new Set<DbSection>(["passives", "history"]);

export function dbNeedsKoreanPack(section: DbSection, isKo: boolean): boolean {
  // 한국어 화면은 카드 요약·상세·툴팁의 능력치 번역에 사전을 쓴다.
  return isKo || ENGLISH_UI_PACK_SECTIONS.has(section);
}
