import assert from "node:assert/strict";
import test from "node:test";
import {
  buildTreeGraph,
  predictionFromState,
  predictOp,
  predictPoints,
  readTreeItemEffects,
} from "../src/treeOptimistic.ts";
import { isVariantPlaceholder, isVariantRequirementVisible } from "../src/passiveNodeUnlock.ts";

const bloodline = { name: "Chaos Bloodline", internalName: "Trialmaster" };
const items = readTreeItemEffects([]);

function treeGraph(ascendancy = bloodline.internalName, metadata = {
  characterClasses: { classes: [], secondaryAscendancies: [bloodline] },
}) {
  return buildTreeGraph({
    ...metadata,
    nodes: [
      { id: 1, type: "AscendClassStart", ascendancy, linked: [2] },
      { id: 2, type: "Normal", ascendancy, isFreeAllocate: true, linked: [3] },
      { id: 3, type: "Normal", ascendancy, linked: [4] },
      { id: 4, type: "Notable", ascendancy, linked: [] },
      { id: 5, type: "AscendClassStart", ascendancy: "Raider", linked: [6] },
      { id: 6, type: "Normal", ascendancy: "Raider", linked: [] },
    ],
  });
}

const tree = {
  allocatedIds: [1, 5],
  points: {
    used: 10,
    ascendancyUsed: 4, ascendancyAvailable: 8,
    secondaryAscendancyUsed: 1, secondaryAscendancyAvailable: 2,
  },
};

function predictClick(graph, server, nodeId, action = "allocate", before = predictionFromState(graph, items, server)) {
  return predictOp(graph, items, server, before, { action, nodeId });
}

test("a paid bloodline node charges and refunds both pools, excluding its free path node", () => {
  const graph = treeGraph();
  const added = predictClick(graph, tree, 3);
  assert.equal(added.ok, true);
  const points = predictPoints(graph, items, tree, added.prediction);
  assert.deepEqual(points, { ...tree.points, ascendancyUsed: 5, secondaryAscendancyUsed: 2 });
  const confirmed = { allocatedIds: [...added.prediction.allocated], points };
  const refunded = predictClick(graph, confirmed, 3, "deallocate");
  assert.equal(refunded.ok, true);
  assert.deepEqual(predictPoints(graph, items, confirmed, refunded.prediction), tree.points);
});

test("bloodline display names work with either class metadata or a secondary backdrop alone", () => {
  for (const graph of [
    treeGraph(bloodline.name),
    treeGraph(bloodline.name, { ascendancies: [{ name: bloodline.name, isSecondary: true }] }),
  ]) {
    const added = predictClick(graph, tree, 3);
    assert.equal(added.ok, true);
    assert.deepEqual(predictPoints(graph, items, tree, added.prediction), {
      ...tree.points, ascendancyUsed: 5, secondaryAscendancyUsed: 2,
    });
  }
});

test("a bloodline path must fit both pools, including clicks awaiting confirmation", () => {
  const graph = treeGraph();
  const limit = { ok: false, reason: "point_limit" };
  assert.deepEqual(predictClick(graph, tree, 4), limit);
  const added = predictClick(graph, tree, 3);
  assert.equal(added.ok, true);
  assert.deepEqual(predictClick(graph, tree, 4, "allocate", added.prediction), limit);
  const full = { ...tree, points: { ...tree.points, ascendancyUsed: 8 } };
  assert.deepEqual(predictClick(graph, full, 3), limit);
  const free = predictClick(graph, full, 2);
  assert.equal(free.ok, true);
  assert.deepEqual(predictPoints(graph, items, full, free.prediction), full.points);
  assert.deepEqual(predictClick(graph, full, 1), { ok: false, reason: "start_node" });
});

test("an ordinary ascendancy node only consumes the primary pool", () => {
  const graph = treeGraph();
  const server = { ...tree, points: { ...tree.points, secondaryAscendancyUsed: 2 } };
  const added = predictClick(graph, server, 6);
  assert.equal(added.ok, true);
  assert.deepEqual(predictPoints(graph, items, server, added.prediction), { ...server.points, ascendancyUsed: 5 });
});

test("variant nodes and multiple-choice options delegate to server, charge 0pt, and filter visibility", () => {
  const nodes = [
    { id: 100, type: "AscendClassStart", ascendancy: "Master at Arms", linked: [635, 34566] },
    {
      id: 635,
      type: "Notable",
      ascendancy: "Master at Arms",
      linked: [2714, 15234, 26959],
      variantOptions: [
        { effectId: 19007, name: "Redblade", stats: ["Grants Skill: Forge of the Molten One"] },
        { effectId: 19993, name: "Mutewind", stats: ["Grants Skill: Tempest of the Snowy Peaks"] },
      ],
    },
    { id: 2714, type: "Normal", ascendancy: "Master at Arms", linked: [], variantRequirement: { nodeId: 635 } },
    { id: 15234, type: "Notable", ascendancy: "Master at Arms", linked: [], variantRequirement: { nodeId: 635, effectId: 19007 } },
    { id: 26959, type: "Notable", ascendancy: "Master at Arms", linked: [], variantRequirement: { nodeId: 635, effectId: 19993 } },
    { id: 34566, type: "Normal", ascendancy: "Master at Arms", isMultipleChoice: true, linked: [37] },
    { id: 37, type: "Notable", ascendancy: "Master at Arms", isMultipleChoiceOption: true, linked: [] },
  ];
  const graph = buildTreeGraph({ nodes });
  const server = {
    allocatedIds: [100, 34566, 37],
    points: { used: 0, ascendancyUsed: 1, ascendancyAvailable: 8 },
  };
  const before = predictionFromState(graph, items, server);
  // isMultipleChoiceOption(37)과 변형 노드(635)는 서버 단일 트랜잭션으로 위임한다
  assert.deepEqual(predictClick(graph, server, 635, "allocate", before), { ok: false, reason: "variant" });
  assert.deepEqual(predictClick(graph, server, 37, "deallocate", before), { ok: false, reason: "variant" });

  // 미할당 시 플레이스홀더(2714)만 보이고 선택 분기(15234, 26959)는 숨겨진다
  assert.equal(isVariantPlaceholder(nodes[2]), true);
  assert.equal(isVariantPlaceholder(nodes[3]), false);
  const unalloc = new Set([100]);
  assert.equal(isVariantRequirementVisible(nodes[2], unalloc, {}), true);
  assert.equal(isVariantRequirementVisible(nodes[3], unalloc, {}), false);
  assert.equal(isVariantRequirementVisible(nodes[4], unalloc, {}), false);

  // 19007 선택 후에는 15234만 보이고 2714·26959는 숨겨진다
  const alloc = new Set([100, 635]);
  const choices = { "635": { effectId: 19007, name: "Redblade" } };
  assert.equal(isVariantRequirementVisible(nodes[2], alloc, choices), false);
  assert.equal(isVariantRequirementVisible(nodes[3], alloc, choices), true);
  assert.equal(isVariantRequirementVisible(nodes[4], alloc, choices), false);
});

test("dormantWeaponSets 보존 노드 재할당과 미해금 무기 세트 III 할당을 사전 차단한다", () => {
  const graph = buildTreeGraph({
    nodes: [
      { id: 1, type: "ClassStart", name: "Start", ascendancy: null, linked: [2] },
      { id: 2, type: "Normal", name: "Small Node", ascendancy: null, linked: [1, 3] },
      { id: 3, type: "Normal", name: "Dormant Node", ascendancy: null, linked: [2] },
      { id: 50042, type: "Notable", name: "Manifold Master", ascendancy: "Master at Arms", linked: [8478] },
      { id: 8478, type: "Notable", name: "Bow Mastery", ascendancy: "Master at Arms", isFreeAllocate: true, linked: [50042] },
    ],
  });
  const lockedServer = {
    allocatedIds: [1, 2],
    dormantWeaponSets: { "3": 3 },
    weaponSetCount: 2,
    points: { used: 1, weaponSet1Used: 0, weaponSet2Used: 0, weaponSet3Used: 0 },
  };
  const beforeLocked = predictionFromState(graph, items, lockedServer);

  // 비활성 무기 세트에 보존된 노드의 allocate는 dormant_conflict로 차단하고, deallocate는 서버 removeParked로 위임한다.
  assert.deepEqual(
    predictOp(graph, items, lockedServer, beforeLocked, { action: "allocate", nodeId: 3 }),
    { ok: false, reason: "dormant_conflict" },
  );
  assert.deepEqual(
    predictOp(graph, items, lockedServer, beforeLocked, { action: "deallocate", nodeId: 3 }),
    { ok: false, reason: "weapon_set_switch" },
  );

  // Manifold Master(50042) 미할당 상태의 무기 세트 III 할당 및 무료 무기 숙련 할당은 weapon_set_locked로 차단한다.
  assert.deepEqual(
    predictOp(graph, items, lockedServer, beforeLocked, { action: "allocate", nodeId: 2, weaponSet: 3 }),
    { ok: false, reason: "weapon_set_locked" },
  );
  assert.deepEqual(
    predictOp(graph, items, lockedServer, beforeLocked, { action: "allocate", nodeId: 8478, weaponSet: 1 }),
    { ok: false, reason: "weapon_set_locked" },
  );

  // Manifold Master(50042)가 할당되면 무기 세트 III 할당을 정상 예측하고, 무료 숙련은 세트 지정 시 서버로 위임한다.
  const unlockedServer = {
    allocatedIds: [1, 50042],
    weaponSetCount: 3,
    points: { used: 0, weaponSet1Used: 0, weaponSet2Used: 0, weaponSet3Used: 0 },
  };
  const beforeUnlocked = predictionFromState(graph, items, unlockedServer);
  const ws3Alloc = predictOp(graph, items, unlockedServer, beforeUnlocked, {
    action: "allocate",
    nodeId: 2,
    weaponSet: 3,
  });
  assert.equal(ws3Alloc.ok, true);
  assert.equal(ws3Alloc.prediction.weaponSets.get(2), 3);
  assert.deepEqual(
    predictOp(graph, items, unlockedServer, beforeUnlocked, { action: "allocate", nodeId: 8478, weaponSet: 0 }),
    { ok: false, reason: "weapon_set_forbidden" },
  );
  assert.deepEqual(
    predictOp(graph, items, unlockedServer, beforeUnlocked, { action: "allocate", nodeId: 8478, weaponSet: 1 }),
    { ok: false, reason: "weapon_set_switch" },
  );
});
