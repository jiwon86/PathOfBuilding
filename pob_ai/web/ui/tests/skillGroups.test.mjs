import assert from "node:assert/strict";
import test from "node:test";
import { canAddActiveGem, newSkillGroupPatch, skillGroupReplacement } from "../src/skillGroups.ts";

test("PoE 2 active skills require a valid tier and the engine's minimum character level", () => {
  const arc = { name: "Arc", support: false, tier: 5, minEngraveLevel: 14 };
  assert.equal(canAddActiveGem(arc, "poe2", 13), false);
  assert.equal(canAddActiveGem(arc, "poe2", 14), true);
  assert.equal(canAddActiveGem({ name: "Spark", support: false, tier: 1, minEngraveLevel: 0 }, "poe2", 1), true);
  for (const invalid of [
    { name: "Assassin's Mark", tier: 0 }, { tier: undefined }, { minEngraveLevel: undefined },
    { fromItem: true }, { fromTree: true }, { support: true },
  ]) {
    assert.equal(canAddActiveGem({ ...arc, ...invalid }, "poe2", 100), false);
  }
});

test("PoE 1 active skills do not need engraving metadata", () => {
  const gem = { name: "Arc", support: false };
  assert.equal(canAddActiveGem(gem, "poe1", 1), true);
  assert.equal(canAddActiveGem({ ...gem, support: true }, "poe1", 90), false);
  assert.equal(canAddActiveGem({ ...gem, fromItem: true }, "poe1", 90), false);
});

test("adding a skill counts granted groups without rewriting them or overriding automatic engraving", () => {
  const groups = [{ index: 1 }, { index: 2, source: "Item" }];
  const patch = newSkillGroupPatch(groups, "Arc");
  assert.deepEqual(patch, { group: 3, index: 1, name: "Arc", support: false, quality: 0, enabled: true });
  assert.deepEqual(newSkillGroupPatch(groups, "Arc", 12, 15), { ...patch, level: 12, quality: 15 });
  assert.equal(newSkillGroupPatch([], "Spark").group, 1);
});

test("removing the last group does not try to select a nonexistent main group", () => {
  assert.deepEqual(skillGroupReplacement([], 1), { groups: [] });
});
