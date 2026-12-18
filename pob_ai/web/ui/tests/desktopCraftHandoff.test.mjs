// 데스크톱 앱 → 웹 /craft 인게임 아이템 handoff 계약(파싱·크기 제한·1회성 소비) 단위 테스트

import assert from "node:assert/strict";
import test from "node:test";
import {
  MAX_DESKTOP_CRAFT_HANDOFF_BYTES,
  POB_DESKTOP_CRAFT_HANDOFF_EVENT,
  POB_DESKTOP_CRAFT_HANDOFF_KEY,
  clearPendingDesktopCraftHandoff,
  consumePendingDesktopCraftHandoff,
  parseDesktopCraftHandoff,
} from "../src/craft/desktopHandoff.ts";

const SAMPLE_ITEM_RAW = [
  "Item Class: Rings",
  "Rarity: Rare",
  "Blood Loop",
  "Breach Ring",
  "--------",
  "Item Level: 82",
  "--------",
  "+42 to maximum Life",
].join("\n");

test("계약 상수 및 정상 페이로드 검증(불필요한 추가 필드는 제거한다)", () => {
  assert.equal(POB_DESKTOP_CRAFT_HANDOFF_EVENT, "pob-desktop-craft-handoff");
  assert.equal(POB_DESKTOP_CRAFT_HANDOFF_KEY, "__POB_DESKTOP_CRAFT_HANDOFF__");
  assert.equal(MAX_DESKTOP_CRAFT_HANDOFF_BYTES, 24 * 1024);

  const poe2 = parseDesktopCraftHandoff({
    id: 1,
    game: "poe2",
    raw: SAMPLE_ITEM_RAW,
    unexpected: "drop-me",
  });
  assert.deepEqual(poe2, { id: 1, game: "poe2", raw: SAMPLE_ITEM_RAW });

  const poe1 = parseDesktopCraftHandoff({
    id: 99,
    game: "poe1",
    raw: SAMPLE_ITEM_RAW,
  });
  assert.deepEqual(poe1, { id: 99, game: "poe1", raw: SAMPLE_ITEM_RAW });
});

test("parseDesktopCraftHandoff: 잘못된 id·game·빈 원문을 차단한다", () => {
  const invalidIds = [0, -1, 1.5, Number.NaN, Number.POSITIVE_INFINITY, Number.MAX_SAFE_INTEGER + 1, "1", null, undefined];
  for (const id of invalidIds) {
    assert.equal(parseDesktopCraftHandoff({ id, game: "poe2", raw: SAMPLE_ITEM_RAW }), null);
  }

  const invalidGames = ["poe3", "POE2", "", "auto", null, 2];
  for (const game of invalidGames) {
    assert.equal(parseDesktopCraftHandoff({ id: 1, game, raw: SAMPLE_ITEM_RAW }), null);
  }

  const invalidRaws = ["", "   \n\t  ", null, undefined, 123, {}];
  for (const raw of invalidRaws) {
    assert.equal(parseDesktopCraftHandoff({ id: 1, game: "poe2", raw }), null);
  }

  for (const bad of [null, undefined, "raw", 42, []]) {
    assert.equal(parseDesktopCraftHandoff(bad), null);
  }
});

test("parseDesktopCraftHandoff: ASCII 및 멀티바이트 UTF-8 24KB 초과 원문을 차단한다", () => {
  const exactAscii = "a".repeat(MAX_DESKTOP_CRAFT_HANDOFF_BYTES);
  const overAscii = "a".repeat(MAX_DESKTOP_CRAFT_HANDOFF_BYTES + 1);
  assert.deepEqual(parseDesktopCraftHandoff({ id: 2, game: "poe2", raw: exactAscii }), {
    id: 2,
    game: "poe2",
    raw: exactAscii,
  });
  assert.equal(parseDesktopCraftHandoff({ id: 2, game: "poe2", raw: overAscii }), null);

  // 한글 1글자는 UTF-8 3바이트: 8192글자 = 정확히 24,576바이트(허용), 8193글자 = 24,579바이트(차단)
  const exactKo = "가".repeat(8192);
  const overKo = "가".repeat(8193);
  assert.equal(new TextEncoder().encode(exactKo).byteLength, MAX_DESKTOP_CRAFT_HANDOFF_BYTES);
  assert.equal(new TextEncoder().encode(overKo).byteLength, MAX_DESKTOP_CRAFT_HANDOFF_BYTES + 3);
  assert.deepEqual(parseDesktopCraftHandoff({ id: 3, game: "poe2", raw: exactKo }), {
    id: 3,
    game: "poe2",
    raw: exactKo,
  });
  assert.equal(parseDesktopCraftHandoff({ id: 3, game: "poe2", raw: overKo }), null);
});

test("consumePendingDesktopCraftHandoff: 버퍼를 1회성 소비 후 즉시 삭제하고 무효 값도 정리한다", () => {
  const fakeWin = {
    [POB_DESKTOP_CRAFT_HANDOFF_KEY]: { id: 7, game: "poe2", raw: SAMPLE_ITEM_RAW },
  };

  const first = consumePendingDesktopCraftHandoff(fakeWin);
  assert.deepEqual(first, { id: 7, game: "poe2", raw: SAMPLE_ITEM_RAW });
  assert.equal(POB_DESKTOP_CRAFT_HANDOFF_KEY in fakeWin, false);

  // 두 번째 소비는 중복 실행 없이 null을 반환해야 한다.
  assert.equal(consumePendingDesktopCraftHandoff(fakeWin), null);

  // 유효하지 않은 페이로드도 버퍼에 남기지 않고 즉시 정리한다.
  fakeWin[POB_DESKTOP_CRAFT_HANDOFF_KEY] = { id: -5, game: "poe2", raw: SAMPLE_ITEM_RAW };
  assert.equal(consumePendingDesktopCraftHandoff(fakeWin), null);
  assert.equal(POB_DESKTOP_CRAFT_HANDOFF_KEY in fakeWin, false);

  // 명시적 정리 및 SSR/null 호스트 안전 처리
  fakeWin[POB_DESKTOP_CRAFT_HANDOFF_KEY] = { id: 8, game: "poe1", raw: SAMPLE_ITEM_RAW };
  clearPendingDesktopCraftHandoff(fakeWin);
  assert.equal(POB_DESKTOP_CRAFT_HANDOFF_KEY in fakeWin, false);
  assert.equal(consumePendingDesktopCraftHandoff(null), null);
  assert.equal(consumePendingDesktopCraftHandoff(undefined), null);
});
