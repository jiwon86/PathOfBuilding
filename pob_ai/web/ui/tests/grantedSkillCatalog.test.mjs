import assert from "node:assert/strict";
import test from "node:test";
import {
  extractVariantBaseLines,
  parseGrantedSkillLine,
  splitSharedVariantStats,
} from "../src/grantedSkillCatalog.ts";

test("parseGrantedSkillLine parses PoE2 and PoE1 granted skill lines and ignores ordinary stats", () => {
  assert.deepEqual(parseGrantedSkillLine("Grants Skill: Forge of the Molten One"), {
    skillNameEn: "Forge of the Molten One",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants Skill: Level 18 Blink"), {
    skillNameEn: "Blink",
    levelText: "18",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants Skill: Level (1-20) Elemental Weakness (implicit)"), {
    skillNameEn: "Elemental Weakness",
    levelText: "(1-20)",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants Skill: Tempest of the Snowy Peaks"), {
    skillNameEn: "Tempest of the Snowy Peaks",
  });
});

test("parseGrantedSkillLine strips PoB brace tags and handles PoE1 Grants ... Skill lines", () => {
  assert.deepEqual(parseGrantedSkillLine("{tags:spell}Grants Skill: Raise Zombie"), {
    skillNameEn: "Raise Zombie",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants Level 20 Death Aura Skill"), {
    skillNameEn: "Death Aura",
    levelText: "20",
  });
  assert.deepEqual(parseGrantedSkillLine("Grants Aspect of the Avian Skill"), {
    skillNameEn: "Aspect of the Avian",
  });
  assert.equal(parseGrantedSkillLine("Grants 4 Passive Skill Points"), null);
  assert.equal(parseGrantedSkillLine("30% increased Fire Damage"), null);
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
