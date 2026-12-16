import assert from "node:assert/strict";
import test from "node:test";
import { dbNeedsKoreanPack } from "../src/db/koreanPackNeed.ts";
import { dbCategories } from "../src/db/route.ts";

test("English DB screens fetch the Korean dictionary only where Korean search reads it", () => {
  // 아이템·젬·소켓 장착물·접사는 색인과 접사 자료의 한국어 이름으로 검색하므로 사전을 받지 않는다.
  const needed = dbCategories.filter((section) => dbNeedsKoreanPack(section, false));
  assert.deepEqual(needed, ["classes", "passives", "history"]);
});

test("Korean DB screens fetch the dictionary for stat translation", () => {
  for (const section of dbCategories) {
    assert.equal(dbNeedsKoreanPack(section, true), true, section);
  }
});
