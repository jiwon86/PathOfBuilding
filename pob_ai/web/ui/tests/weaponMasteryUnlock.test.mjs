// PoE 2 Master at Arms 무료 무기 숙련 배정 규칙이 엔진과 같은지 검증한다.
// 엔진(poe2_weapon_set3.lua masteryIds, weapon_set3_passives.lua masteryError)은 다재다능한 대가(50042)
// 없이 보낸 무기 숙련 배정을 400 invalid_argument로 거절하므로, 트리 캔버스는 같은 규칙으로 미리 막는다.
// 노드는 로컬 정적 DB 번들(pob_ai/out/db/poe2/tree-layout.json.gz)의 실제 트리로 확인한다.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";
import {
  isFreeWeaponMastery,
  isWeaponMasteryLocked,
  MANIFOLD_MASTER_NODE_ID,
} from "../src/passiveNodeUnlock.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const POB_AI = path.resolve(__dirname, "../../..");
const LAYOUT = path.join(POB_AI, "out/db/poe2/tree-layout.json.gz");
const ENGINE_MASTERIES = path.join(POB_AI, "engine/lua/poe2_weapon_set3.lua");
const NEEDS_LAYOUT = fs.existsSync(LAYOUT)
  ? {}
  : { skip: "로컬 정적 DB 번들의 PoE 2 트리 레이아웃이 없습니다 (python -m pob_ai.web.build_db_bundle --out pob_ai/out/db)" };

function engineMasteryIds() {
  const lua = fs.readFileSync(ENGINE_MASTERIES, "utf8");
  const table = /local masteryIds = \{([^}]*)\}/.exec(lua);
  assert.ok(table, "poe2_weapon_set3.lua에서 masteryIds 표를 찾지 못했습니다");
  return [...table[1].matchAll(/\[(\d+)\]\s*=\s*true/g)].map((m) => Number(m[1])).sort((a, b) => a - b);
}

function poe2Nodes() {
  return JSON.parse(zlib.gunzipSync(fs.readFileSync(LAYOUT)).toString("utf8")).nodes;
}

test("the free weapon masteries the canvas recognises are exactly the engine's mastery nodes", NEEDS_LAYOUT, () => {
  const nodes = poe2Nodes();
  const recognised = nodes.filter(isFreeWeaponMastery).map((n) => n.id).sort((a, b) => a - b);
  assert.deepEqual(recognised, engineMasteryIds());
  const manifold = nodes.find((n) => n.id === MANIFOLD_MASTER_NODE_ID);
  assert.equal(manifold?.name, "Manifold Master");
  assert.equal(manifold?.ascendancy, "Master at Arms");
});

test("a weapon mastery stays locked until Manifold Master is allocated", NEEDS_LAYOUT, () => {
  const nodes = poe2Nodes();
  const masteries = nodes.filter(isFreeWeaponMastery);
  assert.ok(masteries.length > 0);
  for (const mastery of masteries) {
    assert.equal(isWeaponMasteryLocked(mastery, new Set()), true, `${mastery.id} without Manifold Master`);
    assert.equal(
      isWeaponMasteryLocked(mastery, new Set([MANIFOLD_MASTER_NODE_ID])),
      false,
      `${mastery.id} with Manifold Master`,
    );
  }
});

test("other Master at Arms passives are never held back by the weapon mastery rule", NEEDS_LAYOUT, () => {
  const others = poe2Nodes().filter((n) => n.ascendancy === "Master at Arms" && !isFreeWeaponMastery(n));
  assert.ok(others.some((n) => n.id === MANIFOLD_MASTER_NODE_ID));
  for (const node of others) {
    assert.equal(isWeaponMasteryLocked(node, new Set()), false, `${node.id} ${node.name}`);
  }
});
