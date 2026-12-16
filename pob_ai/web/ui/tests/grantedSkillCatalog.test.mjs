// 부여 스킬 파서 회귀 테스트: PoB 트리·유니크 데이터의 실제 "Grants ..." 줄 전체를 분류해
// 스킬 줄은 모두 칩이 되고 비스킬 줄은 하나도 칩이 되지 않는지 확인한다.
// 사전은 PoB 스킬 데이터의 모든 스킬명(가장 넓은 사전)이라 오탐 검사가 실제 사전보다 엄격하다.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  extractVariantBaseLines,
  layoutInlineGrantedSkill,
  mayGrantSkill,
  normalizeSkillKey,
  parseGrantedSkillLine,
  splitSharedVariantStats,
} from "../src/grantedSkillCatalog.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, "../../../..");
const POE2_ROOT = path.join(REPO, "pob_ai/out/PathOfBuilding-PoE2");
const GAME_ROOTS = {
  poe1: { root: REPO, tree: "3_30" },
  poe2: { root: POE2_ROOT, tree: "1_0" },
};
const NEEDS_POE2 = fs.existsSync(path.join(POE2_ROOT, "src/TreeData/1_0/tree.lua"))
  ? {}
  : { skip: "PoE 2 PoB 체크아웃(pob_ai/out/PathOfBuilding-PoE2)이 없습니다" };

function luaStrings(source) {
  return [...source.matchAll(/"((?:[^"\\\n]|\\.)*)"/g)].map((m) =>
    m[1].replace(/\\n/g, "\n").replace(/\\"/g, '"'),
  );
}

/** 패시브 트리 tree.lua의 문자열 중 "Grants "로 시작하는 스탯 줄(중복 제거). */
function treeGrantsLines(game) {
  const { root, tree } = GAME_ROOTS[game];
  const source = fs.readFileSync(path.join(root, "src/TreeData", tree, "tree.lua"), "utf8");
  const lines = luaStrings(source)
    .flatMap((s) => s.split("\n"))
    .map((l) => l.trim())
    .filter((l) => l.startsWith("Grants "));
  return [...new Set(lines)];
}

/** 유니크 데이터(Uniques/**.lua)의 "Grants " 모드 줄({variant}/{tags} 태그 제거, 중복 제거). */
function uniqueGrantsLines(game) {
  const dir = path.join(GAME_ROOTS[game].root, "src/Data/Uniques");
  const lines = fs
    .readdirSync(dir, { recursive: true })
    .filter((f) => f.endsWith(".lua"))
    .flatMap((f) => fs.readFileSync(path.join(dir, f), "utf8").split(/\r?\n/))
    .map((l) => l.trim().replace(/\{[^}]+\}/g, ""))
    .map((l) => /^"?(Grants [^"]*)"?,?$/.exec(l)?.[1])
    .filter(Boolean);
  return [...new Set(lines)];
}

/** PoB 스킬 데이터(Skills/*.lua)의 모든 스킬명 사전. 같은 이름은 비보조 스킬이 우선한다. */
function pobSkillDictionary(game) {
  const dir = path.join(GAME_ROOTS[game].root, "src/Data/Skills");
  const skills = new Map();
  for (const file of fs.readdirSync(dir).filter((f) => f.endsWith(".lua"))) {
    const source = fs.readFileSync(path.join(dir, file), "utf8");
    for (const block of source.matchAll(/^skills\["([^"]+)"\] = \{([\s\S]*?)^\}/gm)) {
      const name = /^\tname = "([^"]+)"/m.exec(block[2])?.[1];
      if (!name) continue;
      const support = /^\tsupport = true/m.test(block[2]);
      const key = normalizeSkillKey(name);
      const prev = skills.get(key);
      if (!prev || (prev.support && !support)) skills.set(key, { id: block[1], name, support });
    }
  }
  return skills;
}

const entry = (name, extra = {}) => [normalizeSkillKey(name), { id: name, name, ...extra }];

test("parseGrantedSkillLine parses PoE2 and PoE1 granted skill lines and ignores ordinary stats", () => {
  assert.deepEqual(parseGrantedSkillLine("Grants Skill: Forge of the Molten One"), {
    skillNameEn: "Forge of the Molten One",
    layout: "prefixed",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants Skill: Level 18 Blink"), {
    skillNameEn: "Blink",
    layout: "prefixed",
    levelText: "18",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants Skill: Level (1-20) Elemental Weakness (implicit)"), {
    skillNameEn: "Elemental Weakness",
    layout: "prefixed",
    levelText: "(1-20)",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants Skill: Tempest of the Snowy Peaks"), {
    skillNameEn: "Tempest of the Snowy Peaks",
    layout: "prefixed",
  });
});

test("parseGrantedSkillLine strips PoB brace tags and handles PoE1 Grants ... Skill lines", () => {
  assert.deepEqual(parseGrantedSkillLine("{tags:spell}Grants Skill: Raise Zombie"), {
    skillNameEn: "Raise Zombie",
    layout: "prefixed",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants Level 20 Death Aura Skill"), {
    skillNameEn: "Death Aura",
    layout: "inline",
    levelText: "20",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants Aspect of the Avian Skill"), {
    skillNameEn: "Aspect of the Avian",
    layout: "inline",
  });
  assert.equal(parseGrantedSkillLine("Grants 4 Passive Skill Points"), null);
  assert.equal(parseGrantedSkillLine("30% increased Fire Damage"), null);
  // 옛 " Skill" 문구도 이름이 숫자로 시작하면 스킬이 아니다.
  assert.equal(parseGrantedSkillLine("Grants 1 additional Passive Skill", "poe1"), null);
});

test("PoE 1 3.30 lines without the trailing ' Skill' are granted skills, lowercase 'level' included", () => {
  assert.deepEqual(parseGrantedSkillLine("Grants Level 20 Barkskin", "poe1"), {
    skillNameEn: "Barkskin",
    layout: "inline",
    levelText: "20",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants level 20 Affliction", "poe1"), {
    skillNameEn: "Affliction",
    layout: "inline",
    levelText: "20",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants Level 1 Lightning Warp Skill", "poe1"), {
    skillNameEn: "Lightning Warp",
    layout: "inline",
    levelText: "1",
  });
});

test("each game's explicit wording only applies to that game", () => {
  assert.equal(parseGrantedSkillLine("Grants Skill: Leylines", "poe1"), null);
  assert.equal(parseGrantedSkillLine("Grants Level 20 Barkskin", "poe2"), null);
  assert.equal(parseGrantedSkillLine("Grants Aspect of the Avian Skill", "poe2"), null);
});

test("a bare 'Grants X' becomes a skill only when X is a non-support skill in the dictionary", () => {
  const skills = new Map([
    entry("Primal Aegis"),
    entry("Embrace Madness", { granted: true }),
    entry("Arcane Surge", { support: true }),
  ]);
  assert.equal(parseGrantedSkillLine("Grants Primal Aegis", "poe1"), null, "사전이 없으면 승격하지 않는다");
  assert.equal(parseGrantedSkillLine("Grants Primal Aegis", "poe1", new Map()), null);
  assert.deepEqual(parseGrantedSkillLine("Grants Primal Aegis", "poe1", skills), {
    skillNameEn: "Primal Aegis",
    layout: "inline",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants embrace madness", "poe1", skills), null, "대문자로 시작해야 한다");
  assert.deepEqual(parseGrantedSkillLine("Grants Embrace Madness", "poe1", skills), {
    skillNameEn: "Embrace Madness",
    layout: "inline",
  });
  assert.equal(parseGrantedSkillLine("Grants Arcane Surge", "poe1", skills), null, "보조 스킬은 칩이 아니다");
  assert.equal(parseGrantedSkillLine("Grants Primal Aegis during effect", "poe1", skills), null);
});

test("the longest known skill name is split from a trailing qualifier", () => {
  const skills = pobSkillDictionary("poe1");
  assert.deepEqual(
    parseGrantedSkillLine("Grants Level 21 Vulnerability Curse Aura during Effect", "poe1", skills),
    {
      skillNameEn: "Vulnerability",
      layout: "inline",
      levelText: "21",
      suffixText: "Curse Aura during Effect",
    },
  );
  assert.deepEqual(
    parseGrantedSkillLine("Grants Level 20 Shaper's Ire, which will be used by Shaper Memory", "poe1", skills),
    {
      skillNameEn: "Shaper's Ire",
      layout: "inline",
      levelText: "20",
      suffixText: ", which will be used by Shaper Memory",
    },
  );
  // 사전에 전체 이름이 있으면 연결어(of the)가 있어도 쪼개지 않는다.
  assert.deepEqual(parseGrantedSkillLine("Grants Level 20 Aspect of the Spider", "poe1", skills), {
    skillNameEn: "Aspect of the Spider",
    layout: "inline",
    levelText: "20",
  });
});

test("a known shorter name is not split off when the rest reads as part of the skill name", () => {
  // 사전에 "Thirst"만 있어도 "for Blood"는 연결어뿐이라 스킬명의 일부로 본다.
  const skills = new Map([entry("Thirst"), entry("Summon")]);
  assert.deepEqual(parseGrantedSkillLine("Grants Level 20 Thirst for Blood", "poe1", skills), {
    skillNameEn: "Thirst for Blood",
    layout: "inline",
    levelText: "20",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants Level 20 Summon Bestial Rhoa", "poe1", skills), {
    skillNameEn: "Summon Bestial Rhoa",
    layout: "inline",
    levelText: "20",
  });
});

test("every real PoE 1 passive tree Grants line is classified: 22 skills, 3 non-skill lines", () => {
  const skills = pobSkillDictionary("poe1");
  const lines = treeGrantsLines("poe1");
  const granted = new Set();
  const rejected = new Set();
  for (const line of lines) {
    const parsed = parseGrantedSkillLine(line, "poe1", skills);
    if (parsed) granted.add(parsed.skillNameEn);
    else rejected.add(line);
  }
  assert.deepEqual(
    granted,
    new Set([
      "Detonate Mines",
      "Barkskin",
      "Primal Aegis",
      "Lightning Bolt",
      "Assassin's Mark",
      "Envy",
      "Ward Shatter",
      "Unbound Avatar",
      "Surging Torrent",
      "Summon Triggerbots",
      "Summon Spectral Tiger",
      "Summon Sentinel of Radiance",
      "Summon Elemental Relic",
      "Summon Dark Effigy",
      "Summon Bone Feeders",
      "Starfall",
      "Ravenous",
      "Penance Mark",
      "Pacify",
      "Misty Reflection",
      "Affliction",
      "Embrace Madness",
    ]),
  );
  assert.deepEqual(
    rejected,
    new Set([
      "Grants 1 Passive Skill Point",
      "Grants 2 Passive Skill Points",
      "Grants Armour equal to 25% of your Reserved Mana to you and Allies within 6 metres",
    ]),
  );
});

test("every real PoE 1 unique Grants line is classified and non-skill lines never become chips", () => {
  const skills = pobSkillDictionary("poe1");
  const lines = uniqueGrantsLines("poe1");
  const rejected = lines.filter((line) => !parseGrantedSkillLine(line, "poe1", skills));
  const numeric = rejected.filter((line) => /^Grants (?:\d|\()/.test(line));
  assert.ok(
    numeric.every((line) => / (?:Life|Mana) per Enemy Hit$/.test(line)),
    "숫자로 시작하는 줄은 적중 시 회복 줄뿐이다",
  );
  assert.deepEqual(
    new Set(rejected.filter((line) => !numeric.includes(line))),
    new Set([
      "Grants Last Breath when you Use a Skill during Effect, for 800% of Mana Cost",
      "Grants Last Breath when you Use a Skill during Effect, for (450-600)% of Mana Cost",
      "Grants Perfect Agony during effect",
      "Grants Immunity to Ignite for 4 seconds if used while Ignited",
      "Grants a random Divination Buff for 20 seconds when Used",
      "Grants Malachai's Endurance, Frenzy and Power for 6 seconds each, in sequence",
      "Grants all bonuses of Unallocated Small Passive Skills in Radius",
    ]),
  );
  const parsedNames = lines
    .map((line) => parseGrantedSkillLine(line, "poe1", skills)?.skillNameEn)
    .filter(Boolean);
  for (const name of [
    "Summon Harbinger of Time",
    "Summon Greater Harbinger of the Arcane",
    "Embrace Madness",
    "Death Wish",
    "Icestorm",
    "Doryani's Touch",
    "Aspect of the Crab",
    "Despair",
    "Shaper's Devastation",
  ]) {
    assert.ok(parsedNames.includes(name), name);
  }
});

test("every real PoE 2 passive tree and unique Grants line is classified", NEEDS_POE2, () => {
  const skills = pobSkillDictionary("poe2");
  const treeRejected = treeGrantsLines("poe2").filter(
    (line) => !parseGrantedSkillLine(line, "poe2", skills),
  );
  assert.deepEqual(
    new Set(treeRejected),
    new Set([
      "Grants 1 Passive Skill Point",
      "Grants 4 Passive Skill Points",
      "Grants 2 additional Skill Slots",
      "Grants Item: Maligaro's Perfection",
      // PoB 2 스킬 데이터에 이름이 없는 무접두 부여 문구(사전에 추가되면 칩이 된다)
      "Grants Unravelling",
      "Grants Sands of Time",
      "Grants Thaumaturgical Dynamism",
    ]),
  );
  const uniqueRejected = uniqueGrantsLines("poe2").filter(
    (line) => !parseGrantedSkillLine(line, "poe2", skills),
  );
  assert.deepEqual(
    new Set(uniqueRejected),
    new Set([
      "Grants (10-15)% of this item's Armour to Allies in your Presence",
      "Grants a Power Charge on use",
      "Grants a Frenzy Charge on use",
      "Grants Onslaught during effect",
      "Grants up to your maximum Rage on use",
      "Grants 1 additional Skill Slot",
      "Grants effect of Guided Freezing Shrine",
      "Grants effect of Guided Meteoric Shrine",
      "Grants effect of Guided Tempest Shrine",
      "Grants effect of Dreaming Gloom Shrine",
    ]),
  );
  assert.deepEqual(parseGrantedSkillLine("Grants Skill: Ruzhan's Fury", "poe2", skills), {
    skillNameEn: "Ruzhan's Fury",
    layout: "prefixed",
  });
});

test("mayGrantSkill asks for the dictionary only for lines that can be a granted skill", () => {
  assert.equal(mayGrantSkill("Grants Level 20 Barkskin"), true);
  assert.equal(mayGrantSkill("Grants Primal Aegis"), true);
  assert.equal(mayGrantSkill("Grants Skill: Leylines"), true);
  assert.equal(mayGrantSkill("Grants 46 Life per Enemy Hit"), false);
  assert.equal(mayGrantSkill("Grants Armour equal to 25% of your Reserved Mana"), false);
  assert.equal(mayGrantSkill("30% increased Fire Damage"), false);
});

test("inline PoE 1 lines place the chip where the skill name sits in the shown text", () => {
  const level = { skillNameEn: "Barkskin", layout: "inline", levelText: "20" };
  assert.deepEqual(
    layoutInlineGrantedSkill({ displayText: "Grants Level 20 Barkskin", skillLabel: "Barkskin", parsed: level, koTemplate: false }),
    { before: "Grants Level 20", after: "" },
  );
  // 번역된 줄: 공식 번역 속 스킬명 자리에 칩을 넣는다.
  assert.deepEqual(
    layoutInlineGrantedSkill({
      displayText: "효과를 받는 동안 21레벨 절망 저주 오라 적용",
      skillLabel: "절망",
      parsed: { skillNameEn: "Despair", layout: "inline", levelText: "21", suffixText: "Curse Aura during Effect" },
      koTemplate: true,
    }),
    { before: "효과를 받는 동안 21레벨", after: "저주 오라 적용" },
  );
  // 번역이 없는 줄: 공식 템플릿 배치("#레벨 X 부여", "X 부여")를 쓴다.
  assert.deepEqual(
    layoutInlineGrantedSkill({ displayText: "Grants Level 20 Barkskin", skillLabel: "껍질피부", parsed: level, koTemplate: true }),
    { before: "20레벨", after: "부여" },
  );
  assert.deepEqual(
    layoutInlineGrantedSkill({
      displayText: "Grants Primal Aegis",
      skillLabel: "원시 비호",
      parsed: { skillNameEn: "Primal Aegis", layout: "inline" },
      koTemplate: true,
    }),
    { before: "", after: "부여" },
  );
  // 꼬리 문구까지 번역되지 않은 줄은 원문 배치를 유지한다.
  assert.deepEqual(
    layoutInlineGrantedSkill({
      displayText: "Grants Level 20 Shaper's Ire, which will be used by Shaper Memory",
      skillLabel: "쉐이퍼의 진노",
      parsed: {
        skillNameEn: "Shaper's Ire",
        layout: "inline",
        levelText: "20",
        suffixText: ", which will be used by Shaper Memory",
      },
      koTemplate: true,
    }),
    { before: "Grants Level 20", after: ", which will be used by Shaper Memory" },
  );
});

test("extractVariantBaseLines and splitSharedVariantStats isolate shared vs unique option stats", () => {
  const cadiganOptions = [
    {
      effectId: 53147,
      name: "Target: Cadigan's Forge",
      stats: [
        "+1 to maximum Runic Ward per 5 Armour and Evasion on Equipped Body Armour",
        "+2 to maximum Runic Ward per 5 Energy Shield on Equipped Body Armour",
        "Chosen Skill has 100% increased Runic Ward Cost Efficiency and no Reservation",
        "Grants Skill: Leylines",
      ],
    },
    {
      effectId: 51605,
      name: "Target: Cadigan's Forge",
      stats: [
        "+1 to maximum Runic Ward per 5 Armour and Evasion on Equipped Body Armour",
        "+2 to maximum Runic Ward per 5 Energy Shield on Equipped Body Armour",
        "Chosen Skill has 100% increased Runic Ward Cost Efficiency and no Reservation",
        "Grants Skill: Remnants of Kalguur",
      ],
    },
  ];
  const rawLines = [
    { text: "You infiltrated the forges of Kalguur, and returned with the secrets of Runeforging:" },
    { text: "+1 to maximum Runic Ward per 5 Armour and Evasion on Equipped Body Armour" },
    { text: "Target: Cadigan's Forge" },
    { text: "Grants Skill: Leylines" },
  ];
  assert.deepEqual(
    extractVariantBaseLines(rawLines, cadiganOptions).map((l) => l.text),
    [
      "You infiltrated the forges of Kalguur, and returned with the secrets of Runeforging:",
      "+1 to maximum Runic Ward per 5 Armour and Evasion on Equipped Body Armour",
    ],
  );
  const { shared, uniqueByEffect } = splitSharedVariantStats(cadiganOptions);
  assert.equal(shared.length, 3);
  assert.deepEqual(uniqueByEffect.get(53147), ["Grants Skill: Leylines"]);
  assert.deepEqual(uniqueByEffect.get(51605), ["Grants Skill: Remnants of Kalguur"]);
});
