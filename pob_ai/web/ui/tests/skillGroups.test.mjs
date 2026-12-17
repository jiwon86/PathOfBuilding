import assert from "node:assert/strict";
import test from "node:test";
import { api, clearSessionAccessCache } from "../src/api.ts";
import {
  canAddActiveGem,
  findGemPatchProblem,
  findSkillReplacementProblem,
  newSkillGroupPatch,
  resolveGemLevelControls,
  skillGroupReplacement,
} from "../src/skillGroups.ts";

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

// 아래 그룹 모양은 실제 PoE 1 엔진(skills.get, includeTooltips)이 돌려준 상태다.
// 가져온 빌드의 젬 이름을 PoB가 모를 때와, 그룹의 유일한 젬을 제거했을 때를 재현했다.
const ENGINE_UNRESOLVED_GROUPS = [
  { index: 1, label: "", enabled: true, gems: [
    { name: "Totally New Gem", support: false, error: "Unrecognised gem name 'Totally New Gem'", isGem: false },
    { name: "Faster Casting", support: true, isGem: true },
  ] },
  { index: 2, label: "", enabled: true, gems: [{ name: "Arc", support: false, isGem: true }] },
];
const ENGINE_EMPTY_GROUPS = [
  { index: 1, label: "", enabled: true, gems: [
    { name: "Fireball", support: false, isGem: true },
    { name: "Added Fire Damage", support: true, isGem: true },
  ] },
  { index: 2, label: "", enabled: true, gems: [] },
];

test("a group replacement the engine refuses for an unrecognised gem is caught before it is sent", () => {
  // 엔진: 다른 그룹(2번)만 바꾸는 일괄 저장도 1번 그룹의 미해석 젬 때문에 unknown_gem으로 거절된다.
  const toggled = ENGINE_UNRESOLVED_GROUPS.map((g) => (g.index === 2 ? { ...g, enabled: false } : g));
  assert.deepEqual(findSkillReplacementProblem(toggled), {
    kind: "unresolved_gem", group: 1, gemName: "Totally New Gem", error: "Unrecognised gem name 'Totally New Gem'",
  });
  // 그 그룹을 지우는 일괄 저장은 엔진이 받아들인다.
  assert.equal(findSkillReplacementProblem(ENGINE_UNRESOLVED_GROUPS.filter((g) => g.index !== 1)), null);
});

test("a group replacement with an empty user group is caught, and deleting that group is allowed", () => {
  assert.deepEqual(findSkillReplacementProblem(ENGINE_EMPTY_GROUPS), { kind: "empty_group", group: 2, label: "" });
  assert.equal(findSkillReplacementProblem(ENGINE_EMPTY_GROUPS.filter((g) => g.index !== 2)), null);
});

test("granted groups are not sent in a replacement and do not block it", () => {
  const groups = [
    ...ENGINE_EMPTY_GROUPS.slice(0, 1),
    { index: 2, label: "", enabled: true, source: "Item:1", gems: [] },
    { index: 3, label: "", enabled: true, source: "Tree:59913", gems: [{ name: "Unknown", support: false, error: "x" }] },
  ];
  assert.equal(findSkillReplacementProblem(groups), null);
});

test("a gem patch is caught when the unrecognised gem stays in the group", () => {
  const problem = { kind: "unresolved_gem", group: 1, gemName: "Totally New Gem", error: "Unrecognised gem name 'Totally New Gem'" };
  // 엔진: 미해석 젬이 남는 그룹에 보조 젬 추가는 unknown_gem으로 거절된다.
  assert.deepEqual(
    findGemPatchProblem(ENGINE_UNRESOLVED_GROUPS, { group: 1, index: 3, name: "Added Fire Damage", support: true }),
    problem,
  );
  assert.deepEqual(findGemPatchProblem(ENGINE_UNRESOLVED_GROUPS, { group: 1, index: 2, level: 5 }), problem);
  assert.deepEqual(findGemPatchProblem(ENGINE_UNRESOLVED_GROUPS, { group: 1, index: 1, level: 5 }), problem);
  assert.deepEqual(findGemPatchProblem(ENGINE_UNRESOLVED_GROUPS, { group: 1, index: 1, name: "Totally New Gem" }), problem);
});

test("a gem patch that removes or replaces the unrecognised gem, or touches another group, is sent", () => {
  // 엔진: 미해석 젬을 다른 젬으로 교체하면 받아들인다.
  assert.equal(findGemPatchProblem(ENGINE_UNRESOLVED_GROUPS, { group: 1, index: 1, name: "Arc", support: false }), null);
  assert.equal(findGemPatchProblem(ENGINE_UNRESOLVED_GROUPS, { group: 1, index: 1, name: null }), null);
  assert.equal(findGemPatchProblem(ENGINE_UNRESOLVED_GROUPS, { group: 2, index: 1, level: 5 }), null);
  assert.equal(findGemPatchProblem(ENGINE_UNRESOLVED_GROUPS, newSkillGroupPatch(ENGINE_UNRESOLVED_GROUPS, "Spark")), null);
});

test("PoB2 errMsg 없는 빈 이름 젬과 사용자 그룹의 isGem===false 항목을 전송 전 차단한다", () => {
  const blankNameGroups = [
    { index: 1, label: "", enabled: true, gems: [{ name: "   ", support: false, isGem: true }] },
  ];
  assert.equal(findSkillReplacementProblem(blankNameGroups)?.kind, "unresolved_gem");
  assert.equal(findGemPatchProblem(blankNameGroups, { group: 1, index: 2, name: "Arc", support: false })?.kind, "unresolved_gem");
  assert.equal(findGemPatchProblem(blankNameGroups, { group: 1, index: 1, name: null }), null);
  assert.equal(findGemPatchProblem(blankNameGroups, { group: 1, index: 1, name: "Arc", support: false }), null);

  const skillIdOnlyInUserGroup = [
    {
      index: 1,
      label: "",
      enabled: true,
      gems: [
        { name: "Shield Charge", support: false, isGem: false },
        { name: "Faster Attacks", support: true, isGem: true },
      ],
    },
  ];
  assert.deepEqual(findSkillReplacementProblem(skillIdOnlyInUserGroup), {
    kind: "unresolved_gem",
    group: 1,
    gemName: "Shield Charge",
    error: "Unresolved non-gem skill 'Shield Charge'",
  });
  assert.equal(
    findGemPatchProblem(skillIdOnlyInUserGroup, { group: 1, index: 2, level: 10 })?.kind,
    "unresolved_gem",
  );
  assert.equal(findGemPatchProblem(skillIdOnlyInUserGroup, { group: 1, index: 1, name: null }), null);

  // 장비·패시브 부여 그룹(source 존재)의 1번 부여 스킬(isGem: false)은 정상 허용한다.
  const grantedGroup = [
    {
      index: 1,
      label: "",
      enabled: true,
      source: "Item:1",
      gems: [
        { name: "Fire Bolt", support: false, isGem: false },
        { name: "Scattershot", support: true, isGem: true },
      ],
    },
  ];
  assert.equal(findSkillReplacementProblem(grantedGroup), null);
  assert.equal(findGemPatchProblem(grantedGroup, { group: 1, index: 2, enabled: false }), null);
});

test("resolveGemLevelControls는 젬별 maxLevel에 맞춰 입력 상한과 프리셋 버튼을 제한한다", () => {
  // Portal(max 1): 1 고정
  assert.deepEqual(resolveGemLevelControls({ level: 1, tooltip: { maxLevel: 1 } }), {
    maxLevel: 1,
    presets: [1],
  });
  // Enlighten/Empower(max 3): 타락 +1(4)까지만 허용하고 18/20/21 제거
  assert.deepEqual(resolveGemLevelControls({ level: 3, tooltip: { maxLevel: 3 } }), {
    maxLevel: 4,
    presets: [1, 3, 4],
  });
  // Awakened Empower(max 4)
  assert.deepEqual(resolveGemLevelControls({ level: 4, tooltip: { maxLevel: 4 } }), {
    maxLevel: 5,
    presets: [1, 4, 5],
  });
  // Awakened 보조 젬(max 5): 20/21 버튼 제거, 1·5·6 제공
  assert.deepEqual(resolveGemLevelControls({ level: 5, tooltip: { maxLevel: 5 } }), {
    maxLevel: 6,
    presets: [1, 5, 6],
  });
  // Brand Recall / Blood and Sand(max 6)
  assert.deepEqual(resolveGemLevelControls({ level: 6, tooltip: { maxLevel: 6 } }), {
    maxLevel: 7,
    presets: [1, 6, 7],
  });
  // 툴팁이 없을 때 카탈로그 maxLevel 폴백
  assert.deepEqual(resolveGemLevelControls({ level: 3, tooltip: null }, 3), {
    maxLevel: 4,
    presets: [1, 3, 4],
  });
  // 일반 20레벨 젬 및 메타 부재 시 기존 프리셋 유지
  assert.deepEqual(resolveGemLevelControls({ level: 20, tooltip: { maxLevel: 20 } }), {
    maxLevel: 30,
    presets: [1, 18, 20, 21],
  });
  assert.deepEqual(resolveGemLevelControls({ level: 20, tooltip: null }), {
    maxLevel: 30,
    presets: [1, 18, 20, 21],
  });
});
