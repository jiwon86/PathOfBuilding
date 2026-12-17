// PoE 2 어쌔신 프로스페로의 동전 소켓 기하·히트판정·시각 상태 해석 단위 테스트

import assert from "node:assert/strict";
import test from "node:test";
import {
  COIN_SOCKET_RADIUS,
  COIN_SOCKET_SLOTS,
  COIN_SOCKET_SPRITES,
  PROSPEROS_BLADE_NODE_ID,
  computeAssassinCoinSocketPlacements,
  hitTestAssassinCoinSocket,
  isProsperoCoinSlotEntry,
  resolveCoinFaceSprite,
  resolveCoinSocketVisualState,
} from "../src/components/poe2AssassinCoinSockets.ts";

test("computeAssassinCoinSocketPlacements: 프로스페로의 칼날(1053) 기준으로 좌우 2칸 좌표를 생성한다", () => {
  const nodes = [
    { id: 5162, x: 10402.8, y: -13317.5 },
    { id: PROSPEROS_BLADE_NODE_ID, x: 9456.0, y: -13067.9 },
  ];

  const main = computeAssassinCoinSocketPlacements(nodes, false);
  assert.equal(main.length, 2);
  assert.equal(main[0].key, "main:Prospero's Coin 1");
  assert.equal(main[0].slotIndex, 1);
  assert.equal(main[0].wx, 9456.0 + COIN_SOCKET_SLOTS[0].dx);
  assert.equal(main[0].wy, -13067.9 + COIN_SOCKET_SLOTS[0].dy);
  assert.equal(main[0].radius, COIN_SOCKET_RADIUS);
  assert.equal(main[0].isCenterCopy, false);

  assert.equal(main[1].key, "main:Prospero's Coin 2");
  assert.equal(main[1].slotIndex, 2);
  assert.equal(main[1].wx, 9456.0 + COIN_SOCKET_SLOTS[1].dx);
  assert.equal(main[1].wy, -13067.9 + COIN_SOCKET_SLOTS[1].dy);

  // 노드 1053이 없으면 빈 배열을 반환해야 한다.
  assert.deepEqual(computeAssassinCoinSocketPlacements([{ id: 5162, x: 0, y: 0 }], true), []);
});

test("hitTestAssassinCoinSocket: 2칸 소켓 경계·여유 반경·중앙/외곽 좌표를 정확히 판정한다", () => {
  const placements = computeAssassinCoinSocketPlacements(
    [{ id: PROSPEROS_BLADE_NODE_ID, x: 200, y: -400 }],
    true,
  );
  const s1 = placements[0];
  const s2 = placements[1];

  assert.equal(hitTestAssassinCoinSocket(placements, s1.wx, s1.wy, 0.25)?.slotName, "Prospero's Coin 1");
  assert.equal(hitTestAssassinCoinSocket(placements, s2.wx + 12, s2.wy - 8, 0.25)?.slotName, "Prospero's Coin 2");
  // 바로 위의 프로스페로의 칼날(1053) 중심 클릭 시 소켓과 겹치지 않아야 한다.
  assert.equal(hitTestAssassinCoinSocket(placements, 200, -400, 0.25), null);
});

test("resolveCoinSocketVisualState & resolveCoinFaceSprite: 해금/잠김·장착/비활성 상태를 공식 프레임과 매핑한다", () => {
  // 빈칸 + 미할당 -> normal 프레임, 동전 없음
  assert.deepEqual(resolveCoinSocketVisualState(1, false, null), {
    unlocked: false,
    hasItem: false,
    frameKey: "normal",
    coinKey: null,
    dimmed: false,
  });

  // 빈칸 + 할당 -> canallocate 프레임
  assert.deepEqual(resolveCoinSocketVisualState(2, true, { name: "Prospero's Coin 2", kind: "coin", active: true }), {
    unlocked: true,
    hasItem: false,
    frameKey: "canallocate",
    coinKey: null,
    dimmed: false,
  });

  const coinItem = {
    name: "Prospero's Coin - Penetrate",
    baseName: "Prospero's Coin (#2)",
    rarity: "MAGIC",
    iconUrl: "/assets/ShadowProsperosCoin2.webp",
  };
  // 장착 + 활성 -> active 프레임 + coin2 아트워크
  assert.deepEqual(
    resolveCoinSocketVisualState(1, true, { name: "Prospero's Coin 1", kind: "coin", active: true, item: coinItem }),
    {
      unlocked: true,
      hasItem: true,
      frameKey: "active",
      coinKey: "coin2",
      dimmed: false,
    },
  );

  // 장착 + 미할당 -> normal 프레임 + 감광
  assert.deepEqual(
    resolveCoinSocketVisualState(2, false, { name: "Prospero's Coin 2", kind: "coin", active: false, item: { name: "Coin", rarity: "MAGIC" } }),
    {
      unlocked: false,
      hasItem: true,
      frameKey: "normal",
      coinKey: "coin2",
      dimmed: true,
    },
  );

  assert.equal(resolveCoinFaceSprite(1, { name: "Prospero's Coin", baseName: "Prospero's Coin (#1)" }), "coin1");
  assert.equal(resolveCoinFaceSprite(1, { name: "Prospero's Coin", iconUrl: "/a/shadowprosperoscoin2.webp" }), "coin2");
  assert.equal(resolveCoinFaceSprite(2, null), "coin2");
});

test("isProsperoCoinSlotEntry & COIN_SOCKET_SPRITES: 슬롯 방어 판별 및 5셀 시트 규격을 보장한다", () => {
  assert.equal(isProsperoCoinSlotEntry({ name: "Prospero's Coin 1", kind: "equipment", active: true }), true);
  assert.equal(isProsperoCoinSlotEntry({ name: "Ring 1", kind: "coin", active: true }), true);
  assert.equal(isProsperoCoinSlotEntry({ name: "Ring 1", kind: "equipment", active: true }), false);
  assert.equal(COIN_SOCKET_SPRITES.normal.x, 0);
  assert.equal(COIN_SOCKET_SPRITES.coin2.x, 864);
});
