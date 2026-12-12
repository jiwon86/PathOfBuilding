import assert from "node:assert/strict";
import test from "node:test";
import {
  detectFaqVisualAnchor,
  diffStageGear,
  extractHighlightPassives,
  extractSkillLinkGroups,
} from "../src/guides/guideVisualDiff.ts";

test("diffStageGear는 이전 단계 대비 변경·신규 장착된 핵심 장비 슬롯만 추출하고 플라스크·동일 슬롯은 제외한다", () => {
  const prev = {
    slots: [
      { name: "Weapon 1", active: true, item: { title: "Death's Harp", name: "Death's Harp", baseName: "Dualstring Bow", rarity: "Unique" } },
      { name: "Boots", active: true, item: { title: "Ab Aeterno", name: "Ab Aeterno", baseName: "Boots", rarity: "Unique" } },
      { name: "Helmet", active: true, item: { name: "Rare Hood", baseName: "Hood", rarity: "Rare" } },
      { name: "Flask 1", active: true, item: { name: "Life Flask", baseName: "Life Flask", rarity: "Magic" } },
    ],
  };
  const cur = {
    slots: [
      { name: "Weapon 1", active: true, item: { title: "Doomfletch", name: "Doomfletch", baseName: "Composite Bow", rarity: "Unique" } },
      { name: "Boots", active: true, item: { title: "Atziri's Step", name: "Atziri's Step", baseName: "Boots", rarity: "Unique" } },
      { name: "Helmet", active: true, item: { name: "Rare Hood", baseName: "Hood", rarity: "Rare" } },
      { name: "Amulet", active: true, item: { title: "Astramentis", name: "Astramentis", baseName: "Stellar Amulet", rarity: "Unique" } },
      { name: "Flask 1", active: true, item: { name: "Better Life Flask", baseName: "Life Flask", rarity: "Magic" } },
    ],
  };

  assert.deepEqual(diffStageGear(cur, null), []);

  const diffs = diffStageGear(cur, prev);
  assert.deepEqual(
    diffs.map((d) => [d.slotName, d.kind]),
    [
      ["Weapon 1", "changed"],
      ["Boots", "changed"],
      ["Amulet", "added"],
    ],
  );
  assert.equal(diffs[0].beforeSlot?.item?.title, "Death's Harp");
  assert.equal(diffs[0].afterSlot.item?.title, "Doomfletch");
  assert.equal(diffs[2].beforeSlot, null);
});

test("extractSkillLinkGroups는 주력 스킬 우선·상시 버프 구분 및 이전 단계 대비 신규 보조 젬 NEW 판별을 수행한다", () => {
  const prev = {
    skills: {
      mainSocketGroup: 1,
      groups: [
        {
          index: 1,
          enabled: true,
          mainActiveSkill: 1,
          label: "",
          gems: [
            { name: "Lightning Arrow", support: false, enabled: true, color: "dex", level: 12, quality: 0 },
            { name: "Lightning Infusion", support: true, enabled: true, color: "int", level: 12, quality: 0 },
          ],
        },
      ],
    },
  };
  const cur = {
    skills: {
      mainSocketGroup: 2,
      groups: [
        {
          index: 1,
          enabled: true,
          mainActiveSkill: 1,
          label: "",
          gems: [
            { name: "Herald of Thunder", support: false, enabled: true, color: "int", level: 20, quality: 20, tooltip: { tagString: "Persistent, Herald" } },
          ],
        },
        {
          index: 2,
          enabled: true,
          mainActiveSkill: 1,
          label: "주력",
          gems: [
            { name: "Lightning Arrow", support: false, enabled: true, color: "dex", level: 20, quality: 20 },
            { name: "Lightning Infusion", support: true, enabled: true, color: "int", level: 20, quality: 0 },
            { name: "Fork", support: true, enabled: true, color: "dex", level: 20, quality: 0 },
          ],
        },
      ],
    },
  };

  const groups = extractSkillLinkGroups(cur, prev, 4);
  assert.equal(groups.length, 2);
  assert.equal(groups[0].activeGem.name, "Lightning Arrow");
  assert.equal(groups[0].isMain, true);
  assert.deepEqual(
    groups[0].supports.map((s) => [s.gem.name, s.isNew]),
    [
      ["Lightning Infusion", false],
      ["Fork", true],
    ],
  );
  assert.equal(groups[1].activeGem.name, "Herald of Thunder");
  assert.equal(groups[1].isPersistent, true);
});

test("extractHighlightPassives는 일반 소형 노드를 제외하고 전직·키스톤·신규 주요 노드만 분류한다", () => {
  const layout = {
    game: "poe2",
    treeVersion: "1_0",
    nodes: [
      { id: 1, name: "Dexterity", type: "Normal", stats: [] },
      { id: 2, name: "Gathering Winds", type: "Notable", ascendancy: "Deadeye", stats: [] },
      { id: 3, name: "Acrobatics", type: "Keystone", stats: [] },
      { id: 4, name: "Blur", type: "Notable", stats: [] },
      { id: 5, name: "Old Notable", type: "Notable", stats: [] },
      { id: 6, name: "Deadeye Start", type: "AscendClassStart", isAscendancyStart: true, ascendancy: "Deadeye", stats: [] },
    ],
  };
  const prev = { tree: { allocatedIds: [1, 2, 5, 6] } };
  const cur = { tree: { allocatedIds: [1, 2, 3, 4, 5, 6] } };

  const res = extractHighlightPassives(cur, prev, layout);
  assert.deepEqual(res.ascendancyNodes.map((n) => [n.node.id, n.isNew]), [[2, false]]);
  assert.deepEqual(res.keystones.map((n) => [n.node.id, n.isNew]), [[3, true]]);
  assert.deepEqual(res.newNotables.map((n) => n.node.id), [4]);
});

test("detectFaqVisualAnchor는 교체 비교 답변('A에서 B로')은 페어 아이콘으로, 단일 대상은 단일 아이콘으로 판별한다", () => {
  const swapFaq = "무기 [[item:deaths-harp]] 에서 [[item:doomfletch]] 로 업그레이드하고, 장화는 [[item:ab-aeterno]] → [[item:atziris-step]] 순서로 맞추세요.";
  const swapAnchor = detectFaqVisualAnchor(swapFaq);
  assert.equal(swapAnchor.kind, "pair");
  if (swapAnchor.kind === "pair") {
    assert.equal(swapAnchor.before.target, "deaths-harp");
    assert.equal(swapAnchor.after.target, "doomfletch");
  }

  const singleFaq = "보스전에서는 [[gem:lightning-rod]] 설치 후 감전을 유지하세요.";
  const singleAnchor = detectFaqVisualAnchor(singleFaq);
  assert.equal(singleAnchor.kind, "single");
  if (singleAnchor.kind === "single") {
    assert.equal(singleAnchor.token.target, "lightning-rod");
  }

  const plainFaq = "초반에는 원소 저항 75%를 먼저 맞추는 것이 가장 안전합니다.";
  assert.deepEqual(detectFaqVisualAnchor(plainFaq), { kind: "emblem" });
});
