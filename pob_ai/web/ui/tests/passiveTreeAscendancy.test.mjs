import assert from "node:assert/strict";
import test from "node:test";
import { resolveTreeAscendancies } from "../src/components/passiveTreeAscendancy.ts";

const poe1 = {
  game: "poe1",
  characterClasses: {
    classes: [
      { name: "Ranger", ascendancies: [
        { name: "Warden", internalName: "Raider" },
        { name: "Deadeye", internalName: "Deadeye" },
      ] },
      { name: "Witch", ascendancies: [{ name: "Necromancer", internalName: "Necromancer" }] },
    ],
    secondaryAscendancies: [{ name: "Chaos Bloodline", internalName: "Trialmaster" }],
  },
};

test("Warden and Chaos Bloodline keep their internal nodes available to allocate or refund", () => {
  const active = resolveTreeAscendancies(poe1, "Ranger", "Warden", "Chaos Bloodline");
  for (const [id, ascendancy] of [[11597, "Raider"], [7403, "Trialmaster"]]) {
    assert.equal(active.isOther(ascendancy), false);
    assert.equal(active.changeFor({ id, ascendancy, type: "Normal" }), null);
  }
  assert.ok(active.isPrimary("Warden") && active.isPrimary("Raider"));
  assert.ok(active.isSecondary("Chaos Bloodline") && active.isSecondary("Trialmaster"));
  assert.equal(active.isSecondary("Raider"), false);
  const internal = resolveTreeAscendancies(poe1, "Ranger", "Raider", "Trialmaster");
  assert.ok(internal.isPrimary("Warden") && internal.isSecondary("Chaos Bloodline"));
});

test("other nodes switch by display name and only non-start nodes request allocation", () => {
  const active = resolveTreeAscendancies(poe1, "Ranger", "Deadeye", "None");
  const node = { id: 11597, ascendancy: "Raider", type: "Normal" };
  assert.equal(active.isOther(node.ascendancy), true);
  assert.deepEqual(active.changeFor(node), {
    patch: { className: "Ranger", ascendancy: "Warden" }, allocate: 11597,
  });
  assert.deepEqual(active.changeFor({ ...node, ascendancy: "Necromancer", type: "AscendClassStart" }), {
    patch: { className: "Witch", ascendancy: "Necromancer" }, allocate: undefined,
  });
  assert.deepEqual(active.changeFor({ id: 7403, ascendancy: "Trialmaster", type: "Normal" }), {
    patch: { bloodline: "Chaos Bloodline" }, allocate: 7403,
  });
  assert.equal(active.changeFor({ ...node, isAscendancyStart: true }).allocate, undefined);
});

test("Abyssal Lich uses Lich nodes, but Lich never activates its replacement", () => {
  const layout = {
    game: "poe2",
    characterClasses: { classes: [{ name: "Witch", ascendancies: [
      { name: "Lich", internalName: "Lich" },
      { name: "Abyssal Lich", internalName: "Abyssal Lich" },
    ] }] },
    ascendancies: [{ name: "Lich", replaceBy: "Abyssal Lich" }, { name: "Abyssal Lich", replace: "Lich" }],
  };
  const abyssal = resolveTreeAscendancies(layout, "Witch", "Abyssal Lich");
  assert.ok(abyssal.isPrimary("Lich"));
  assert.equal(abyssal.changeFor({ id: 2995, ascendancy: "Lich", type: "Notable" }), null);
  const lich = resolveTreeAscendancies(layout, "Witch", "Lich");
  assert.equal(lich.isOther("Abyssal Lich"), true);
  assert.equal(lich.changeFor({ id: 1, ascendancy: "Abyssal Lich" }).patch.ascendancy, "Abyssal Lich");
});

test("ordinary nodes and incomplete layouts never invent a character change", () => {
  const empty = resolveTreeAscendancies(null, null, "None", null);
  assert.equal(empty.isOther(null), false);
  assert.equal(empty.isPrimary("None"), false);
  assert.equal(empty.changeFor({ id: 1, ascendancy: null }), null);
  assert.equal(empty.changeFor({ id: 2, ascendancy: "Unknown" }), null);
  assert.ok(resolveTreeAscendancies(null, "Ranger", "Warden").isPrimary("Warden"));
});
