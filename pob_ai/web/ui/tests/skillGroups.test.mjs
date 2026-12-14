import assert from "node:assert/strict";
import test from "node:test";
import { api, clearSessionAccessCache } from "../src/api.ts";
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

test("skill edits use the displayed revision, or the revision of a newly forked build", async (t) => {
  const writes = [];
  t.after(clearSessionAccessCache);
  t.mock.method(globalThis, "fetch", async (url, init) => {
    const sid = url.split("/")[3];
    if (url.endsWith("/fork")) {
      return Response.json({ sessionId: sid + "-copy", history: { revision: 0 } });
    }
    if (!init.method) {
      return Response.json({ sessionId: sid, history: { revision: 7 } }, {
        headers: { "X-PoB-Session-Access": "shared" },
      });
    }
    writes.push([init.method, url, JSON.parse(init.body)]);
    return Response.json({ sessionId: sid });
  });

  const gem = newSkillGroupPatch([{ index: 1 }], "Arc");
  for (const shared of [false, true]) {
    const ids = ["select", "append", "assign"].map((name) => shared ? "shared-" + name : name);
    if (shared) await Promise.all(ids.map((sid) => api.getSession(sid)));
    await api.updateSkills(ids[0], { mainSocketGroup: 2, expectedRevision: 7 });
    await api.patchSkillGem(ids[1], { ...gem, expectedRevision: 7 });
    await api.setSkillGroupWeaponSets(ids[2], 2, [1], 7);

    const expectedRevision = shared ? 0 : 7;
    const routes = ids.map((sid) => `/api/sessions/${sid}${shared ? "-copy" : ""}/skills`);
    assert.deepEqual(writes.splice(0), [
      ["PUT", routes[0], { mainSocketGroup: 2, expectedRevision }],
      ["PATCH", routes[1] + "/gem", { ...gem, expectedRevision }],
      ["PATCH", routes[2] + "/2/weapon-sets", { weaponSets: [1], expectedRevision }],
    ]);
  }
});
