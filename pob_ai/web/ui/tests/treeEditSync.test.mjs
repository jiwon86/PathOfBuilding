// 패시브 트리 동기화가 화면에 쓸 서버 확정 상태를 고르는 규칙을 검증한다.
// 공유 빌드 복사본은 리비전이 0부터 다시 시작하므로 원본 세션의 더 큰 리비전 상태가
// 복사본의 실제 상태를 가리면 안 된다(가려지면 같은 노드를 다시 눌러 400 invalid_argument).
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const UI_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

let server;
let newerConfirmedState;
let filterQueuedTreeOps;
let isServerDelegatedReason;
let TreeSyncController;
let buildTreeGraph;
let readTreeItemEffects;

before(async () => {
  server = await createServer({
    root: UI_ROOT,
    configFile: false,
    logLevel: "error",
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  ({
    newerConfirmedState,
    filterQueuedTreeOps,
    isServerDelegatedReason,
    TreeSyncController,
  } = await server.ssrLoadModule("/src/treeEditSync.ts"));
  ({ buildTreeGraph, readTreeItemEffects } = await server.ssrLoadModule("/src/treeOptimistic.ts"));
});

after(async () => {
  await server?.close();
});

function buildState(sessionId, revision, allocatedIds) {
  return { sessionId, history: { revision }, tree: { allocatedIds } };
}

test("a newer confirmed state of the same session stays in front of an older render", () => {
  const confirmed = buildState("src", 5, [1, 2, 3]);
  const olderRender = buildState("src", 4, [1, 2]);
  assert.equal(newerConfirmedState(confirmed, olderRender), confirmed);
});

test("a render at the same or a newer revision replaces the confirmed state", () => {
  const confirmed = buildState("src", 5, [1, 2, 3]);
  const sameRevision = buildState("src", 5, [1, 2, 3, 4]);
  const newer = buildState("src", 6, [1, 2]);
  assert.equal(newerConfirmedState(confirmed, sameRevision), sameRevision);
  assert.equal(newerConfirmedState(confirmed, newer), newer);
  assert.equal(newerConfirmedState(null, newer), newer);
});

test("a shared build's copy starts again at revision 0 and is never hidden by the original", () => {
  // 원본(공유) 세션은 리비전 5까지 진행됐고, 첫 편집으로 만든 복사본은 리비전 1에서 노드 4를 할당했다.
  const original = buildState("shared", 5, [1, 2, 3]);
  const copyAfterFirstEdit = buildState("copy", 1, [1, 2, 3, 4]);
  const shown = newerConfirmedState(original, copyAfterFirstEdit);
  assert.equal(shown, copyAfterFirstEdit);
  assert.equal(shown.sessionId, "copy");
  assert.deepEqual(shown.tree.allocatedIds, [1, 2, 3, 4]);
});

function sampleTreeGraph() {
  return buildTreeGraph({
    nodes: [
      { id: 1, type: "ClassStart", name: "Start", stats: [], ascendancy: null, linked: [2, 3] },
      { id: 2, type: "Normal", name: "Node A", stats: [], ascendancy: null, linked: [1, 4, 8] },
      { id: 3, type: "Keystone", name: "Keystone K", stats: [], ascendancy: null, linked: [1] },
      { id: 4, type: "Normal", name: "Node B", stats: [], ascendancy: null, linked: [2] },
      { id: 5, type: "Normal", name: "Island", stats: [], ascendancy: null, linked: [] },
      {
        id: 6,
        type: "Mastery",
        name: "Life Mastery",
        stats: [],
        ascendancy: null,
        linked: [2],
        masteryEffects: [{ id: 101, stats: ["+50 to maximum Life"] }],
      },
      { id: 7, type: "AscendClassStart", name: "Asc Start", stats: [], ascendancy: "Raider", linked: [9] },
      {
        id: 8,
        type: "Normal",
        name: "Attribute",
        stats: [],
        ascendancy: null,
        isAttribute: true,
        linked: [2],
        attributeOptions: [
          { index: 1, name: "Strength", stats: ["+5 to Strength"] },
          { index: 4, name: "Damage", stats: ["5% increased Damage"], unlockedBy: [999] },
        ],
      },
      { id: 9, type: "Notable", name: "Asc Notable", stats: [], ascendancy: "Raider", linked: [7] },
      { id: 10, type: "Notable", name: "Granted Notable", stats: [], ascendancy: null, linked: [] },
      {
        id: 11,
        type: "Notable",
        name: "Variant Node",
        stats: [],
        ascendancy: "Raider",
        linked: [7],
        variantOptions: [{ effectId: 201, name: "Redblade", stats: [] }],
      },
      { id: 50042, type: "Notable", name: "Manifold Master", stats: [], ascendancy: "Master at Arms", linked: [] },
    ],
  });
}

function makeController(graph, serverState, items = readTreeItemEffects([]), isKo = true) {
  const errors = [];
  const singles = [];
  const controller = new TreeSyncController({
    graph: () => graph,
    items: () => items,
    isKo: () => isKo,
    applyServerState: () => {},
    reportError: (msg) => errors.push(msg),
    singleToggle: async (node, currentlyAllocated, opts) => {
      singles.push({ nodeId: node.id, currentlyAllocated, opts });
    },
    changed: () => {},
  });
  controller.switchSession(serverState.sessionId);
  controller.observe(serverState);
  return { controller, errors, singles };
}

test("확정 불가한 패시브 클릭은 runSingle로 서버에 보내지 않고 에러 안내만 표시한다", async () => {
  const graph = sampleTreeGraph();
  const items = readTreeItemEffects([
    { name: "Amulet", kind: "equipment", active: true, item: { name: "Anoint", rarity: "Rare", grantedNodeIds: [10] } },
  ]);
  const state = {
    sessionId: "s1",
    history: { revision: 1 },
    tree: {
      allocatedIds: [1, 2, 7, 10],
      dormantWeaponSets: { "4": 3 },
      weaponSetCount: 2,
      points: { used: 1, ascendancyUsed: 8, ascendancyAvailable: 8 },
    },
  };
  const { controller, errors, singles } = makeController(graph, state, items, true);
  const node = (id) => graph.nodes.get(id);

  // unreachable(고립 노드), point_limit(전직 상한), weapon_set_forbidden(키스톤 무기 세트),
  // start_node(시작 노드), attribute_locked(잠긴 속성), granted_node(아이템 부여 해제),
  // dormant_conflict(보존 노드 재할당), weapon_set_locked(세트 III 미해금)
  controller.toggle({ node: node(5), currentlyAllocated: false, sessionId: "s1" });
  controller.toggle({ node: node(9), currentlyAllocated: false, sessionId: "s1" });
  controller.toggle({ node: node(3), currentlyAllocated: false, opts: { weaponSet: 1 }, sessionId: "s1" });
  controller.toggle({ node: node(1), currentlyAllocated: true, sessionId: "s1" });
  controller.toggle({ node: node(8), currentlyAllocated: false, opts: { attributeIndex: 4 }, sessionId: "s1" });
  controller.toggle({ node: node(10), currentlyAllocated: true, sessionId: "s1" });
  controller.toggle({ node: node(4), currentlyAllocated: false, sessionId: "s1" });
  controller.toggle({ node: node(8), currentlyAllocated: false, opts: { weaponSet: 3 }, sessionId: "s1" });

  await controller.flush();
  assert.deepEqual(singles, []);
  assert.equal(errors.length, 8);
  assert.match(errors[0], /연결할 수 없습니다/);
  assert.match(errors[1], /전직 포인트 상한/);
  assert.match(errors[2], /무기 세트에 할당할 수 없습니다/);
  assert.match(errors[3], /시작 노드/);
  assert.match(errors[4], /잠긴 능력치/);
  assert.match(errors[5], /부여된 패시브/);
  assert.match(errors[6], /보존된 노드/);
  assert.match(errors[7], /다재다능한 대가/);
});

test("서버 위임 사유(mastery·variant·weapon_set_switch·보존 노드 해제)는 기존처럼 runSingle로 위임한다", async () => {
  assert.equal(isServerDelegatedReason("mastery"), true);
  assert.equal(isServerDelegatedReason("variant"), true);
  assert.equal(isServerDelegatedReason("weapon_set_switch"), true);
  assert.equal(isServerDelegatedReason("unreachable"), false);
  assert.equal(isServerDelegatedReason("dormant_conflict"), false);
  assert.equal(isServerDelegatedReason("weapon_set_locked"), false);

  const graph = sampleTreeGraph();
  const state = {
    sessionId: "s2",
    history: { revision: 1 },
    tree: {
      allocatedIds: [1, 2, 7],
      dormantWeaponSets: { "4": 3 },
      points: { used: 1, ascendancyUsed: 0, ascendancyAvailable: 8 },
    },
  };
  const { controller, errors, singles } = makeController(graph, state);
  const node = (id) => graph.nodes.get(id);

  controller.toggle({ node: node(6), currentlyAllocated: false, opts: { masteryEffect: 101 }, sessionId: "s2" });
  await controller.flush();
  controller.toggle({ node: node(11), currentlyAllocated: false, opts: { variantEffect: 201 }, sessionId: "s2" });
  await controller.flush();
  controller.toggle({ node: node(2), currentlyAllocated: false, opts: { weaponSet: 1 }, sessionId: "s2" });
  await controller.flush();
  // 보존(dormant) 노드 해제는 서버 removeParked로 정상 위임된다.
  controller.toggle({ node: node(4), currentlyAllocated: true, sessionId: "s2" });
  await controller.flush();

  assert.deepEqual(errors, []);
  assert.deepEqual(
    singles.map((s) => [s.nodeId, s.currentlyAllocated]),
    [
      [6, false],
      [11, false],
      [2, false],
      [4, true],
    ],
  );
});

test("filterQueuedTreeOps(withoutSettledOps)는 선행 배치 이후 무효(stale)가 된 op를 드롭하고 유효·위임 op만 유지한다", () => {
  const graph = sampleTreeGraph();
  const items = readTreeItemEffects([]);
  const serverTree = {
    allocatedIds: [1, 7],
    dormantWeaponSets: { "4": 3 },
    weaponSetCount: 2,
    points: { used: 0, ascendancyUsed: 8, ascendancyAvailable: 8 },
  };
  const ops = [
    // 이미 충족된 op (node 1 할당됨) -> 드롭
    { action: "allocate", nodeId: 1 },
    // 도달 불가 stale op (node 5 고립) -> 드롭
    { action: "allocate", nodeId: 5 },
    // 전직 상한 초과 stale op (node 9) -> 드롭
    { action: "allocate", nodeId: 9 },
    // 보존 노드 재할당 충돌 op (node 4) -> 드롭
    { action: "allocate", nodeId: 4 },
    // 무기 세트 3 잠김 op -> 드롭
    { action: "allocate", nodeId: 2, weaponSet: 3 },
    // 정상 유효 op (node 2 일반 할당) -> 유지
    { action: "allocate", nodeId: 2 },
    // 서버 위임 op (mastery) -> 유지
    { action: "allocate", nodeId: 6, masteryEffect: 101 },
  ];
  const kept = filterQueuedTreeOps(graph, items, serverTree, ops);
  assert.deepEqual(kept, [
    { action: "allocate", nodeId: 2 },
    { action: "allocate", nodeId: 6, masteryEffect: 101 },
  ]);
});
