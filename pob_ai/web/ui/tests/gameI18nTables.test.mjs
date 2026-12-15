import assert from "node:assert/strict";
import test from "node:test";
import {
  applyKoreanTemplate,
  compilePack,
  extractSkeleton,
  normalizeKey,
  stripTrailingDot,
} from "../src/gameI18nTables.ts";

// 실제 PoE 2 공식 한국어 사전(/api/i18n/poe2/ko)에서 옮긴 항목들.
// 공백이 두 칸인 생명력 줄만 더했다. 정규화하면 같은 문장이 되어 먼저 나온 번역이 남아야 한다.
function realPoe2Pack() {
  return {
    game: "poe2",
    lang: "ko",
    updatedAt: 0,
    sources: ["poe2-client"],
    nodesById: { "39431": { name: "거인의 피", en: "Giant's Blood", stats: [] } },
    nodeNames: { "Giant's Blood": "거인의 피" },
    classes: { Witch: "위치", "Blood Mage": "블러드 메이지" },
    gems: { "Nimble Reload": "가뿐한 재장전" },
    items: { "Scroll of Wisdom": "감정 주문서" },
    exactStats: {
      "Monsters are Evasive": "몬스터가 회피하는 몬스터",
      "One Conquered Notable Passive Skill becomes I am the Blizzard...":
        "점거된 주요 패시브 스킬 하나가 나는 곧 눈보라이며...(으)로 변경",
    },
    statTemplates: [
      { en: "#% increased Fire Damage", ko: "화염 피해 #% 증가" },
      { en: "+# to maximum Life", ko: "생명력 최대치 +#" },
      { en: "+# to maximum  Life", ko: "나중에 나온 같은 문장은 무시된다" },
      { en: "#% increased Weapon Damage per 10 Strength", ko: "힘 10당 무기 피해 #% 증가" },
      { en: "-# to Stun Threshold per 10 maximum Runic Ward", ko: "룬 수호 최대치 10당 기절 한계치 -#" },
      { en: "• +# to maximum Runic Ward per 5 Armour and Evasion on Equipped Body Armour", ko: "• 장착한 갑옷의 방어도 및 회피 5당 룬 수호 최대치 +#" },
      { en: "• Chosen Skill has #% increased Runic Ward Cost Efficiency and no Reservation", ko: "• 선택한 스킬의 룬 수호 소모 효율 #% 증가, 선택한 스킬로 인한 점유 없음" },
    ],
  };
}

test("normalizeKey trims, keeps one space and lowercases for every kind of whitespace", () => {
  const reference = (text) => text.trim().replace(/\s+/g, " ").toLowerCase();
  const whitespace = [" ", "\t", "\n", "\r", "\v", "\f", " ", " ", " ", " ",
    " ", " ", " ", " ", "　", "﻿"];
  const samples = ["+# to Maximum LIFE", "Fire​Damage"];
  for (const ws of whitespace) {
    samples.push(`${ws}Fire Damage`, `Fire${ws}Damage`, `Fire Damage${ws}`, `Fire ${ws}Damage`, `Fire${ws}${ws}Damage`);
  }
  for (const sample of samples) {
    assert.equal(normalizeKey(sample), reference(sample), JSON.stringify(sample));
  }
});

test("installing a pack builds name tables and leaves the stat tables until a stat is translated", () => {
  const reads = [];
  const pack = new Proxy(realPoe2Pack(), {
    get(target, key, receiver) {
      reads.push(key);
      return Reflect.get(target, key, receiver);
    },
  });
  const compiled = compilePack(pack);
  assert.equal(compiled.nodeNames.get("giant's blood"), "거인의 피");
  assert.equal(compiled.classes.get("blood mage"), "블러드 메이지");
  assert.equal(compiled.gems.get("nimble reload"), "가뿐한 재장전");
  assert.equal(compiled.items.get("scroll of wisdom"), "감정 주문서");
  assert.equal(compiled.nodesById["39431"].name, "거인의 피");
  assert.equal(reads.includes("exactStats"), false);
  assert.equal(reads.includes("statTemplates"), false);

  const tables = compiled.statTables();
  assert.equal(tables.exactStats.get("monsters are evasive"), "몬스터가 회피하는 몬스터");
  assert.equal(compiled.statTables(), tables);
  assert.equal(reads.filter((key) => key === "statTemplates").length, 1);
});

test("stat tables translate real lines through exact, signed, unsigned and fixed-number templates", () => {
  const { exactStats, statSkeletonsExact, statSkeletonsUnsigned, literalTemplates } =
    compilePack(realPoe2Pack()).statTables();

  const dotted = normalizeKey("One Conquered Notable Passive Skill becomes I am the Blizzard...");
  const expected = "점거된 주요 패시브 스킬 하나가 나는 곧 눈보라이며...(으)로 변경";
  assert.equal(exactStats.get(dotted), expected);
  assert.equal(exactStats.get(stripTrailingDot(dotted)), expected);

  const life = extractSkeleton("+(10-15) to maximum Life");
  assert.equal(applyKoreanTemplate(statSkeletonsExact.get(life.exactSkeleton), life.numbers), "생명력 최대치 +(10-15)");
  const fire = extractSkeleton("25% increased Fire Damage");
  assert.equal(applyKoreanTemplate(statSkeletonsExact.get(fire.exactSkeleton), fire.numbers), "화염 피해 25% 증가");

  // 부호가 다른 줄은 부호 없는 표에서 찾고, 실제 부호를 그대로 쓴다.
  const lessLife = extractSkeleton("-5 to maximum Life");
  assert.equal(statSkeletonsExact.get(lessLife.exactSkeleton), undefined);
  assert.equal(
    applyKoreanTemplate(statSkeletonsUnsigned.get(lessLife.unsignedSkeleton), lessLife.numbers),
    "생명력 최대치 -5",
  );

  // 고정 숫자(힘 10당)가 든 템플릿은 그 숫자가 맞을 때만 쓴다.
  const perStrength = extractSkeleton("12% increased Weapon Damage per 10 Strength");
  const [entry, ...others] = literalTemplates.get(perStrength.unsignedSkeleton);
  assert.equal(others.length, 0);
  assert.deepEqual(entry.literals, [{ index: 1, value: "10" }]);
  const params = entry.paramIndices.map((index) => perStrength.numbers[index]);
  assert.equal(applyKoreanTemplate(entry.text, params), "힘 10당 무기 피해 12% 증가");

  const stun = extractSkeleton("-30 to Stun Threshold per 10 maximum Runic Ward");
  const [stunEntry] = literalTemplates.get(stun.unsignedSkeleton);
  const stunParams = stunEntry.paramIndices.map((index) => stun.numbers[index]);
  assert.equal(applyKoreanTemplate(stunEntry.text, stunParams), "룬 수호 최대치 10당 기절 한계치 -30");
});

test("leading bullet stat templates match PoB plain lines while preserving non-bullet entries", () => {
  const pack = realPoe2Pack();
  pack.exactStats["• Fork an additional time"] = "• 1회 추가로 갈라짐";
  pack.exactStats["Custom Plain"] = "일반 우선 문구";
  pack.exactStats["• Custom Plain"] = "• 불릿 나중 문구";
  const { exactStats, literalTemplates, statSkeletonsUnsigned } = compilePack(pack).statTables();

  assert.equal(exactStats.get("fork an additional time"), "1회 추가로 갈라짐");
  assert.equal(exactStats.get("custom plain"), "일반 우선 문구");

  const runic = extractSkeleton("+1 to maximum Runic Ward per 5 Armour and Evasion on Equipped Body Armour");
  const [runicEntry] = literalTemplates.get(runic.unsignedSkeleton);
  const runicParams = runicEntry.paramIndices.map((index) => runic.numbers[index]);
  assert.equal(
    applyKoreanTemplate(runicEntry.text, runicParams),
    "장착한 갑옷의 방어도 및 회피 5당 룬 수호 최대치 +1",
  );

  const chosen = extractSkeleton("Chosen Skill has 100% increased Runic Ward Cost Efficiency and no Reservation");
  assert.equal(
    applyKoreanTemplate(statSkeletonsUnsigned.get(chosen.unsignedSkeleton), chosen.numbers),
    "선택한 스킬의 룬 수호 소모 효율 100% 증가, 선택한 스킬로 인한 점유 없음",
  );
});
