// 한국어 장비 제작 작업대(craftWorkbenchHelpers) 단위 테스트:
// - DB (game, pool, tier.id) 조인(PoE2 플라스크·호신부 중복 ID 격리)
// - 엔진 전용 modId 폴백(PoE1 MercenaryMod* 등)
// - 희귀도 제한(NORMAL/MAGIC/RARE)·이름 생략 계약·iLvl 필터·다중 키워드/태그 검색·티어 교체 스펙

import assert from "node:assert/strict";
import test from "node:test";
import {
  buildCraftSpec,
  buildDbAffixLookup,
  clampAffixRange,
  clampItemLevel,
  collectAvailableFeaturedTags,
  craftPoolForItemType,
  enrichAndGroupCraftAffixes,
  filterAffixFamilies,
  omitCraftMod,
  resolveAllowedRarities,
  resolveInitialRarity,
} from "../src/components/craftWorkbenchHelpers.ts";
import { equipmentSlotLabel } from "../src/equipmentSlots.ts";
import { parseItemClipboard } from "../src/overlay/itemClipboardParser.ts";

test("buildDbAffixLookup: (game, pool, tier.id)로 조인해 PoE 2 플라스크·호신부 중복 ID 충돌을 차단한다", () => {
  const sampleDb = {
    schemaVersion: 1,
    game: "poe2",
    generatedAt: "2026-12-15T00:00:00Z",
    pobVersion: "0.26.0",
    counts: { pools: 2, families: 2, tiers: 2, itemTypes: 2 },
    pools: ["flask", "charm"],
    itemTypes: [],
    tags: ["flask", "charm"],
    families: [
      {
        id: "flask-prefix-charge",
        pool: "flask",
        type: "Prefix",
        group: "FlaskCharge",
        tags: ["flask"],
        weights: { Flask: 1000 },
        tiers: [
          {
            id: "SharedChargeMod1",
            affix: "Ample",
            affixKo: "풍부한 플라스크",
            level: 30,
            stats: ["(20-30)% increased Charges"],
          },
        ],
      },
      {
        id: "charm-prefix-charge",
        pool: "charm",
        type: "Prefix",
        group: "CharmCharge",
        tags: ["charm"],
        weights: { Charm: 1000 },
        tiers: [
          {
            id: "SharedChargeMod1",
            affix: "Boundless",
            affixKo: "무한한 부적",
            level: 30,
            stats: ["(15-25)% increased Charges"],
          },
        ],
      },
    ],
  };

  assert.equal(craftPoolForItemType("Flask"), "flask");
  assert.equal(craftPoolForItemType("Charm"), "charm");
  assert.equal(craftPoolForItemType("Jewel"), "jewel");
  assert.equal(craftPoolForItemType("Amulet"), "item");

  const flaskLookup = buildDbAffixLookup(sampleDb, "poe2", "flask");
  assert.equal(flaskLookup.get("SharedChargeMod1")?.affixKo, "풍부한 플라스크");
  assert.deepEqual(flaskLookup.get("SharedChargeMod1")?.tags, ["flask"]);

  const charmLookup = buildDbAffixLookup(sampleDb, "poe2", "charm");
  assert.equal(charmLookup.get("SharedChargeMod1")?.affixKo, "무한한 부적");
  assert.deepEqual(charmLookup.get("SharedChargeMod1")?.tags, ["charm"]);

  // 게임이 다르면 DB 메타데이터를 섞지 않는다.
  assert.equal(buildDbAffixLookup(sampleDb, "poe1", "flask").size, 0);
});

test("enrichAndGroupCraftAffixes & filterAffixFamilies: 엔진 id/level/lines 우선 + DB 누락 폴백 + 한국어 다중 검색", () => {
  const dbLookup = new Map([
    [
      "GlobalSpellGemsLevel3",
      {
        id: "GlobalSpellGemsLevel3",
        pool: "item",
        affixEn: "of the Archmage",
        affixKo: "대마법사의",
        group: "SpellGemsLevel",
        tags: ["caster", "gem"],
      },
    ],
    [
      "GlobalSpellGemsLevel2",
      {
        id: "GlobalSpellGemsLevel2",
        pool: "item",
        affixEn: "of the Mage",
        affixKo: "마법사의",
        group: "SpellGemsLevel",
        tags: ["caster", "gem"],
      },
    ],
  ]);

  const engineAffixes = [
    {
      id: "GlobalSpellGemsLevel2",
      type: "Suffix",
      group: "SpellGemsLevel",
      family: "100",
      level: 55,
      lines: ["+2 to Level of all Spell Skills"],
    },
    {
      id: "GlobalSpellGemsLevel3",
      type: "Suffix",
      group: "SpellGemsLevel",
      family: "100",
      level: 75,
      lines: ["+3 to Level of all Spell Skills"],
    },
    {
      // DB에 없는 엔진 전용 모드(예: PoE 1 MercenaryMod*)도 누락 없이 노출되어야 한다.
      id: "MercenaryModSpecial1",
      type: "Prefix",
      group: "MercenarySpecial",
      family: "999",
      level: 68,
      lines: ["+(50-70) to maximum Life"],
    },
  ];

  const translate = (line) => {
    if (line === "+3 to Level of all Spell Skills") return "모든 주문 스킬의 레벨 +3";
    if (line === "+2 to Level of all Spell Skills") return "모든 주문 스킬의 레벨 +2";
    if (line === "+(50-70) to maximum Life") return "생명력 최대치 +(50-70)";
    return line;
  };

  const groups = enrichAndGroupCraftAffixes(engineAffixes, dbLookup, translate, true);
  assert.equal(groups.length, 2);

  const spellGroup = groups.find((g) => g.group === "SpellGemsLevel");
  assert.ok(spellGroup);
  // 요구 레벨 내림차순 정렬(75 -> 55), 임의의 T1 문자열 없음
  assert.deepEqual(
    spellGroup.tiers.map((t) => t.option.level),
    [75, 55],
  );
  assert.equal(spellGroup.headline, "모든 주문 스킬의 레벨 +3");

  const mercGroup = groups.find((g) => g.group === "MercenarySpecial");
  assert.ok(mercGroup);
  assert.equal(mercGroup.tiers[0].hasDbMeta, false);
  assert.equal(mercGroup.headline, "생명력 최대치 +(50-70)");

  // 한국어 다중 키워드 + 태그 필터 검증
  const tags = collectAvailableFeaturedTags(groups, "Suffix");
  assert.deepEqual(
    tags.map((t) => t.key),
    ["caster", "gem"],
  );
  assert.equal(
    filterAffixFamilies(groups, { side: "Suffix", query: "주문 스킬", tag: "gem" }).length,
    1,
  );
  assert.equal(
    filterAffixFamilies(groups, { side: "Suffix", query: "대마법사", tag: null }).length,
    1,
  );
  assert.equal(
    filterAffixFamilies(groups, { side: "Prefix", query: "생명력", tag: null }).length,
    1,
  );
});

test("buildCraftSpec & omitCraftMod & rarity/range/iLvl 규칙: NORMAL/MAGIC 이름 생략 및 단일 접사 제외", () => {
  const flaskBase = {
    name: "Ultimate Life Flask",
    type: "Flask",
    rarity: "MAGIC",
    allowedRarities: ["NORMAL", "MAGIC"],
  };
  assert.deepEqual(resolveAllowedRarities(flaskBase), ["NORMAL", "MAGIC"]);
  assert.equal(resolveInitialRarity(flaskBase, "RARE"), "MAGIC");
  assert.equal(resolveInitialRarity(flaskBase, "NORMAL"), "NORMAL");

  // NORMAL에서는 명시 접사와 name이 모두 생략되어야 한다.
  const normalSpec = buildCraftSpec({
    base: "Solar Amulet",
    rarity: "NORMAL",
    itemLevel: 120,
    name: "Ignored Name",
    prefixes: [{ mod: "Life1", range: 0.5 }],
    suffixes: [],
  });
  assert.deepEqual(normalSpec, { base: "Solar Amulet", rarity: "NORMAL", itemLevel: 100 });

  // MAGIC에서는 name 생략, RARE에서만 비어 있지 않은 name 허용
  const magicSpec = buildCraftSpec({
    base: "Solar Amulet",
    rarity: "MAGIC",
    itemLevel: 84,
    name: "Should Not Send",
    prefixes: [{ mod: "Life1", range: 1.5 }],
    suffixes: [],
  });
  assert.equal("name" in magicSpec, false);
  assert.deepEqual(magicSpec.prefixes, [{ mod: "Life1", range: 1 }]);

  const rareSpec = buildCraftSpec({
    base: "Solar Amulet",
    rarity: "RARE",
    itemLevel: 84,
    name: "  화염의\n목걸이\t  ",
    prefixes: [{ mod: "Life1", range: 0.5 }],
    suffixes: [
      { mod: "GlobalSpellGemsLevel3", range: 0.75 },
      { mod: "FireResist6", range: 0.5 },
    ],
  });
  assert.equal(rareSpec.name, "화염의목걸이");

  // 단일 접사 제외 스펙(티어 교체용)
  const withoutSpell = omitCraftMod(rareSpec, "Suffix", "GlobalSpellGemsLevel3");
  assert.deepEqual(withoutSpell.prefixes, [{ mod: "Life1", range: 0.5 }]);
  assert.deepEqual(withoutSpell.suffixes, [{ mod: "FireResist6", range: 0.5 }]);

  assert.equal(clampItemLevel("0"), 1);
  assert.equal(clampItemLevel("abc", 84), 84);
  assert.equal(clampAffixRange(Number.NaN), 0.5);
});

test("프로스페로의 동전: coin 풀 매핑·마법 희귀도 제한·2줄 합치기 번역·슬롯 라벨·클립보드 파서", () => {
  assert.equal(craftPoolForItemType("Prospero's Coin"), "coin");
  assert.deepEqual(
    resolveAllowedRarities({ name: "Prospero's Coin (#1)", type: "Prospero's Coin" }),
    ["NORMAL", "MAGIC"],
  );

  // 한 문장이 2줄로 나뉜 동전 어픽스(- Penetrate)를 공백으로 합쳐 공식 한글 번역을 조회해야 한다.
  const line1 = "Attacks using your Weapons have Added Physical Damage equal";
  const line2 = "to (8-11)% of the Accuracy Rating on the Weapon";
  const joinedEn = `${line1} ${line2}`;
  const joinedKo = "무기로 사용하는 공격에 무기의 정확도의 (8-11)%에 해당하는 물리 피해 추가";
  const groups = enrichAndGroupCraftAffixes(
    [
      {
        id: "AssassinCoinPenetrate1",
        type: "Suffix",
        group: "AssassinCoinPenetrate",
        level: 0,
        family: "10191,10191.1",
        lines: [line1, line2],
      },
    ],
    new Map(),
    (en) => (en === joinedEn ? joinedKo : en),
    true,
  );
  assert.equal(groups.length, 1);
  assert.deepEqual(groups[0].tiers[0].displayLines, [joinedKo]);
  assert.equal(groups[0].headline, joinedKo);

  // 슬롯 라벨 한/영/일
  assert.equal(equipmentSlotLabel("Prospero's Coin 1", "ko"), "프로스페로의 동전 1");
  assert.equal(equipmentSlotLabel("Prospero's Coin 2", "en"), "Prospero's Coin 2");
  assert.equal(equipmentSlotLabel("Prospero's Coin 1", "ja"), "プロスペロのコイン 1");

  // 동전 클립보드(빈 접두어 이름 "" 고급 헤더 포함) 파싱
  const parsed = parseItemClipboard(
    [
      "아이템 종류: 동전",
      "아이템 희귀도: 마법",
      "프로스페로의 동전 - 석탄 때기",
      "--------",
      "아이템 레벨: 80",
      "--------",
      '{ 접두어 속성 부여 "" (등급: 2) — 능력치 }',
      "힘 +20(15-25)",
      '{ 접미어 속성 부여 "- 석탄 때기" (등급: 1) — 원소, 저항 }',
      "모든 원소 저항 +12(10-12)%",
    ].join("\n"),
  );
  assert.equal(parsed.category, "coin");
  assert.equal(parsed.rarity, "magic");
  assert.equal(parsed.explicitMods.length, 2);
  assert.equal(parsed.explicitMods[0].affixSide, "prefix");
  assert.equal(parsed.explicitMods[1].affixSide, "suffix");
});
