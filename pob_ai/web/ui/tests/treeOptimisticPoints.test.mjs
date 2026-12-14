import assert from "node:assert/strict";
import test from "node:test";
import {
  buildTreeGraph,
  predictionFromState,
  predictOp,
  predictPoints,
  readTreeItemEffects,
} from "../src/treeOptimistic.ts";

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
