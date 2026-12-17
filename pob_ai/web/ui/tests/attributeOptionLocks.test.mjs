import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  buildTreeGraph,
  predictionFromState,
  predictOp,
  readTreeItemEffects,
} from "../src/treeOptimistic.ts";
import { isAttributeChoiceOpen, isAttributeOptionUnlocked } from "../src/passiveNodeUnlock.ts";
import {
  attributeOptionLabel,
  attributeOptionTone,
  attributeUnlockNodeIds,
} from "../src/components/passiveAttributeOptions.ts";

// PoE2 0.4 보관 트리에서 엔진이 실제로 내린 결과(레이아웃 일부와 클릭마다 확정된 속성 선택)와 예측을 맞춘다.
// 고정값은 pob_ai 엔진으로 캡처했다: Pathfinder의 Traveller's Wisdom(46454)이 피해·방어·비용 효율 선택지를 연다.
const fixture = JSON.parse(
  readFileSync(new URL("./fixtures/poe2-0_4-attribute-locks.json", import.meta.url), "utf8"),
);
const graph = buildTreeGraph({ nodes: fixture.layoutNodes });
const items = readTreeItemEffects([]);
const X = fixture.clickedNodeId;
const FAR = fixture.farNodeId;
const UNLOCK = fixture.unlockNodeId;
const steps = fixture.steps;
const nodeX = fixture.layoutNodes.find((node) => node.id === X);

// 서버 상태: 할당 목록과, 할당된 속성 노드마다 엔진이 보낸 선택(이름·능력치).
function serverTree(allocatedIds, choices = {}) {
  return { allocatedIds, attributeChoices: structuredClone(choices), points: {} };
}

function click(tree, op, brush = null) {
  return predictOp(graph, items, tree, predictionFromState(graph, items, tree, brush), op);
}

// 아이콘은 엔진 캡처에 없으므로 이름과 능력치만 비교한다.
function choiceSummary(choices) {
  return Object.fromEntries(
    Object.entries(choices).map(([id, choice]) => [id, { name: choice.name, stats: [...choice.stats] }]),
  );
}

const sorted = (ids) => [...ids].sort((a, b) => a - b);

test("잠긴 선택지를 명시적으로 고르면 일괄 전송하지 않는다 (엔진은 locked로 거절한다)", () => {
  assert.match(steps.explicitLocked, /^FAIL invalid_argument: attribute 'Damage' is locked/);
  const result = click(serverTree(fixture.start), {
    action: "allocate",
    nodeId: X,
    attributeIndex: 4,
    attribute: "Damage",
  });
  assert.deepEqual(result, { ok: false, reason: "attribute_locked" });
});

test("해금 노드가 할당돼 있으면 피해를 고를 수 있고 엔진과 같은 경로·선택을 예측한다", () => {
  const step = steps.damageChosen;
  const result = click(serverTree(step.before), {
    action: "allocate",
    nodeId: X,
    attributeIndex: 4,
    attribute: "Damage",
  });
  assert.equal(result.ok, true);
  assert.deepEqual(sorted(result.prediction.allocated), step.after);
  assert.deepEqual(choiceSummary(result.prediction.attributeChoices), step.choices);
  assert.equal(result.prediction.attributeIndex, 4);
});

test("해금 노드를 환불하면 고른 선택지는 기본 속성 노드로 돌아간다", () => {
  const before = steps.damageChosen;
  const result = click(serverTree(before.after, before.choices), { action: "deallocate", nodeId: UNLOCK });
  assert.equal(result.ok, true);
  assert.deepEqual(sorted(result.prediction.allocated), steps.unlockRefunded.after);
  assert.deepEqual(choiceSummary(result.prediction.attributeChoices), steps.unlockRefunded.choices);
});

test("이어 쓰는 붓이 잠겨 있으면 경로 속성 노드는 힘을 받고 붓도 힘으로 돌아간다", () => {
  const before = steps.unlockRefunded;
  const step = steps.lockedBrushPath;
  const result = click(serverTree(before.after, before.choices), { action: "allocate", nodeId: FAR }, 4);
  assert.equal(result.ok, true);
  assert.deepEqual(sorted(result.prediction.allocated), step.after);
  assert.deepEqual(choiceSummary(result.prediction.attributeChoices), step.choices);
  assert.equal(result.prediction.attributeIndex, 1);
});

test("해금된 붓은 경로 속성 노드에 그대로 쓰인다", () => {
  const step = steps.unlockedBrushPath;
  const result = click(serverTree(step.before, step.beforeChoices), { action: "allocate", nodeId: FAR }, 4);
  assert.equal(result.ok, true);
  assert.deepEqual(sorted(result.prediction.allocated), step.after);
  assert.deepEqual(choiceSummary(result.prediction.attributeChoices), step.choices);
  assert.equal(result.prediction.attributeIndex, 4);
});

test("선택지 잠금 판정은 PoB와 같고, 동적 레이아웃이 감춘 번호는 잠긴 것으로 본다", () => {
  const damage = nodeX.attributeOptions.find((option) => option.name === "Damage");
  const strength = nodeX.attributeOptions.find((option) => option.name === "Strength");
  assert.equal(isAttributeOptionUnlocked(strength, new Set()), true);
  assert.equal(isAttributeOptionUnlocked(damage, new Set()), false);
  assert.equal(isAttributeOptionUnlocked(damage, new Set([UNLOCK])), true);
  // 엔진 동적 레이아웃은 잠긴 선택지를 목록에서 뺀다(tree.lua tree.layout includeDynamic).
  const dynamicNode = { attributeOptions: nodeX.attributeOptions.filter((option) => !option.unlockedBy) };
  assert.equal(isAttributeChoiceOpen(dynamicNode, 4, new Set([UNLOCK])), false);
  assert.equal(isAttributeChoiceOpen(dynamicNode, 2, new Set()), true);
  // 선택지 목록이 없는 레이아웃은 판단 근거가 없어 막지 않는다.
  assert.equal(isAttributeChoiceOpen({}, 4, new Set()), true);
});

test("선택 버튼은 피해·방어·비용 효율을 지능으로 표기하지 않고 데스크톱과 모바일이 같은 규칙을 쓴다", () => {
  const options = nodeX.attributeOptions;
  assert.deepEqual(options.map((option) => attributeOptionTone(option.name)), [
    "str", "dex", "int", "other", "other", "other",
  ]);
  const ko = (option, compact) => attributeOptionLabel(option, true, compact, null);
  assert.deepEqual(options.map((option) => ko(option, true)), [
    "힘 +5", "민첩 +5", "지능 +5", "Damage", "Defences", "Cost Efficiency",
  ]);
  assert.deepEqual(options.slice(0, 3).map((option) => ko(option, false)), ["힘 (+5)", "민첩 (+5)", "지능 (+5)"]);
  // 공식 번역 능력치 줄이 있으면 그 줄을 이름으로 쓴다.
  assert.equal(attributeOptionLabel(options[3], true, true, "피해 5% 증가"), "피해 5% 증가");
  assert.equal(attributeOptionLabel(options[3], false, true, "피해 5% 증가"), "Damage");
  assert.equal(attributeOptionTone("constructor"), "other");
  assert.equal(attributeOptionLabel({ name: "toString" }, true, true, null), "toString");
});

test("잠금 안내는 잠긴 선택지를 여는 노드만 한 번씩 모은다", () => {
  const options = nodeX.attributeOptions;
  const lockedWithout = (allocated) => (option) => !isAttributeOptionUnlocked(option, allocated);
  assert.deepEqual(attributeUnlockNodeIds(options, lockedWithout(new Set())), [UNLOCK]);
  assert.deepEqual(attributeUnlockNodeIds(options, lockedWithout(new Set([UNLOCK]))), []);
});
