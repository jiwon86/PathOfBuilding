// 인게임형 크래프팅 시뮬레이터 순수 엔진(craftEngine.ts) · 시드 PRNG(prng.ts) 단위 테스트.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";
import {
  applyCraftAction,
  buildItemSummaryFromCraftItem,
  buildPobRawFromCraftItem,
  compileCraftRules,
  createBlankCraftItem,
  evaluateCraftActionPreview,
  formatRolledLine,
  getAffixLimits,
  getEligibleCandidateMods,
  getModWarpingInfluenceTag,
  getSocketedExtraTags,
  hydrateImportedCraftItem,
  inspectCraftItemMods,
  matchesCraftTarget,
  resolveBaseModTier,
  resolveModSpawnWeight,
  resolveSocketableLinesForBase,
  toggleArmedOmen,
} from "../src/craft/craftEngine.ts";
import { createPrngState, parsePrngState, serializePrngState } from "../src/craft/prng.ts";

const FIXTURE_BUNDLE = {
  schemaVersion: 1,
  game: "poe2",
  clientVersion: "1.0.0",
  weightModel: "binary_equal",
  bases: [
    {
      id: "Metadata/Items/Rings/Ring5",
      name: "Gold Ring",
      nameKo: "금 반지",
      pobName: "Gold Ring",
      itemClass: "Ring",
      slotGroup: "ring",
      equipSlots: ["Ring 1", "Ring 2"],
      tags: ["ring", "default"],
      allowedRarities: ["NORMAL", "MAGIC", "RARE"],
      maxPrefixes: { MAGIC: 1, RARE: 3 },
      maxSuffixes: { MAGIC: 1, RARE: 3 },
      reqLevel: 16,
      maxQuality: 0,
      maxSockets: 0,
      implicits: [
        {
          id: "RarityImplicit1",
          lines: [
            {
              ranges: [[6, 15]],
              decimals: [0],
              en: "{0}% increased Rarity of Items found",
              ko: "발견하는 아이템 희귀도 {0}% 증가",
            },
          ],
        },
      ],
    },
    {
      id: "Metadata/Items/Weapons/TwoHandWeapons/Quarterstaves/Quarterstaff1",
      name: "Gothic Quarterstaff",
      nameKo: "고딕 육척봉",
      pobName: "Gothic Quarterstaff",
      itemClass: "Quarterstaff",
      slotGroup: "weapon",
      equipSlots: ["Weapon 1"],
      tags: ["quarterstaff", "weapon", "two_hand_weapon", "default"],
      allowedRarities: ["NORMAL", "MAGIC", "RARE"],
      maxPrefixes: { MAGIC: 1, RARE: 3 },
      maxSuffixes: { MAGIC: 1, RARE: 3 },
      reqLevel: 20,
      maxQuality: 20,
      maxSockets: 2,
      augmentTypes: ["weapon", "quarterstaff"],
      implicits: [],
    },
  ],
  mods: [
    {
      id: "LifeLow1",
      domain: "item",
      affixType: "Prefix",
      group: "IncreasedLife",
      families: ["IncreasedLife"],
      tier: 8,
      totalTiers: 8,
      level: 12,
      name: "Hale",
      nameKo: "건강한",
      tags: ["life"],
      spawnWeights: [
        ["ring", 1],
        ["default", 0],
      ],
      lines: [{ ranges: [[10, 19]], en: "+{0} to maximum Life", ko: "생명력 최대치 +{0}" }],
    },
    {
      id: "LifeHigh8",
      domain: "item",
      affixType: "Prefix",
      group: "IncreasedLife",
      families: ["IncreasedLife"],
      tier: 1,
      totalTiers: 8,
      level: 64,
      name: "Prime",
      nameKo: "최상의",
      tags: ["life"],
      spawnWeights: [
        ["ring", 1],
        ["default", 0],
      ],
      lines: [{ ranges: [[100, 119]], en: "+{0} to maximum Life", ko: "생명력 최대치 +{0}" }],
    },
    {
      id: "ManaMid4",
      domain: "item",
      affixType: "Prefix",
      group: "IncreasedMana",
      families: ["IncreasedMana"],
      tier: 3,
      totalTiers: 6,
      level: 52,
      name: "Cerulean",
      nameKo: "창공의",
      tags: ["mana"],
      spawnWeights: [
        ["ring", 1],
        ["default", 0],
      ],
      lines: [{ ranges: [[60, 79]], en: "+{0} to maximum Mana", ko: "마나 최대치 +{0}" }],
    },
    {
      id: "FlatFire5",
      domain: "item",
      affixType: "Prefix",
      group: "AddedFire",
      families: ["AddedFire"],
      tier: 2,
      totalTiers: 6,
      level: 55,
      name: "Incinerating",
      nameKo: "소각하는",
      tags: ["fire", "attack"],
      spawnWeights: [
        ["ring", 1],
        ["weapon", 1],
        ["default", 0],
      ],
      lines: [
        {
          ranges: [
            [12, 18],
            [25, 36],
          ],
          en: "Adds {0} to {1} Fire Damage to Attacks",
          ko: "공격에 화염 피해 {0}~{1} 추가",
        },
      ],
    },
    {
      id: "FlaskChargePerSec",
      domain: "item",
      affixType: "Suffix",
      group: "FlaskChargeGen",
      families: ["FlaskChargeGen"],
      tier: 1,
      totalTiers: 3,
      level: 60,
      name: "of Sipping",
      nameKo: "홀짝임의",
      tags: ["flask"],
      // ring이 먼저 0으로 오면 뒤의 default: 1보다 우선해 스폰이 차단되는지 검증하기 위한 별도 모드와 비교
      spawnWeights: [
        ["ring", 1],
        ["default", 0],
      ],
      stats: [{ id: "charges_per_minute", min: 34, max: 37 }],
      lines: [
        {
          ranges: [[0.57, 0.62]],
          decimals: [2],
          rolls: [{ stat: 0, divide: 60, decimals: 2, trimZeros: true }],
          en: "Flasks gain {0} charges per Second",
          ko: "초당 플라스크 충전량 {0} 획득",
        },
      ],
    },
    {
      id: "FireRes5",
      domain: "item",
      affixType: "Suffix",
      group: "FireResistance",
      families: ["FireResistance"],
      tier: 2,
      totalTiers: 6,
      level: 54,
      name: "of the Volcano",
      nameKo: "화산의",
      tags: ["fire", "resistance"],
      spawnWeights: [
        ["ring", 1],
        ["default", 0],
      ],
      lines: [{ ranges: [[31, 35]], en: "+{0}% to Fire Resistance", ko: "화염 저항 +{0}%" }],
    },
    {
      id: "BlockedOnRingMod",
      domain: "item",
      affixType: "Suffix",
      group: "BlockedTest",
      families: ["BlockedTest"],
      tier: 1,
      totalTiers: 1,
      level: 10,
      name: "of Blocking",
      tags: [],
      spawnWeights: [
        ["ring", 0],
        ["default", 1],
      ],
      lines: [{ ranges: [[5, 5]], en: "+{0} Blocked", ko: "차단 +{0}" }],
    },
  ],
  currencies: [
    { id: "transmutation", tier: "normal", minModLevel: 1, kind: "transmute", name: "Orb of Transmutation" },
    { id: "augmentation", tier: "normal", minModLevel: 1, kind: "augment", name: "Orb of Augmentation" },
    { id: "regal", tier: "normal", minModLevel: 1, kind: "regal", name: "Regal Orb" },
    { id: "exalted", tier: "normal", minModLevel: 1, kind: "exalt", name: "Exalted Orb" },
    { id: "perfect-exalted", tier: "perfect", minModLevel: 50, kind: "exalt", name: "Perfect Exalted Orb" },
    { id: "chaos", tier: "normal", minModLevel: 1, kind: "chaos", name: "Chaos Orb" },
    { id: "perfect-chaos", tier: "perfect", minModLevel: 50, kind: "chaos", name: "Perfect Chaos Orb" },
    { id: "annulment", tier: "normal", minModLevel: 1, kind: "annul", name: "Orb of Annulment" },
    { id: "divine", tier: "normal", minModLevel: 1, kind: "divine", name: "Divine Orb" },
    { id: "fracturing", tier: "normal", minModLevel: 1, kind: "fracture", name: "Fracturing Orb" },
    { id: "artificers", tier: "normal", minModLevel: 1, kind: "artificer", name: "Artificer's Orb" },
    { id: "hinekoras-lock", tier: "normal", minModLevel: 1, kind: "hinekora", name: "Hinekora's Lock" },
  ],
  omens: [
    {
      id: "omen-of-whittling",
      name: "Omen of Whittling",
      nameKo: "휘틀링의 징조",
      appliesTo: ["chaos", "perfect-chaos"],
      effect: "remove_lowest_level",
    },
    {
      id: "omen-sinistral-exalt",
      name: "Omen of Sinistral Exaltation",
      appliesTo: ["exalted", "perfect-exalted"],
      effect: "sinistral_exalt",
    },
    {
      id: "omen-dextral-exalt",
      name: "Omen of Dextral Exaltation",
      appliesTo: ["exalted", "perfect-exalted"],
      effect: "dextral_exalt",
    },
  ],
  essences: [
    {
      id: "essence-of-flames",
      tier: "normal",
      kind: "magic_to_rare",
      name: "Essence of Flames",
      categoryTag: "fire",
      guaranteedModsByClass: { Ring: "FlatFire5" },
    },
  ],
  socketables: [
    {
      id: "soul-core-of-atzmohua",
      kind: "soul_core",
      name: "Soul Core of Atzmohua",
      limit: 1,
      statsBySlot: {
        weapon: { en: ["20% increased Physical Damage"], ko: ["물리 피해 20% 증가"] },
        quarterstaff: { en: ["+10% to Critical Damage Bonus"], ko: ["치명타 피해 보너스 +10%"] },
      },
    },
  ],
};

test("SpawnWeight 첫 일치 규칙: 앞에 선언된 ring: 0이 뒤의 default: 1을 확실히 차단한다", () => {
  const compiled = compileCraftRules(FIXTURE_BUNDLE);
  const ring = compiled.baseById.get("Metadata/Items/Rings/Ring5");
  const blocked = compiled.modById.get("BlockedOnRingMod");
  assert.equal(resolveModSpawnWeight(blocked, ring), 0);
});

test("완벽한 화폐(minModLevel: 50) 컷오프와 휘틀링의 징조(최저 레벨 확정 제거), 원시 정수 나눗셈 이산값이 정확히 동작한다", () => {
  const compiled = compileCraftRules(FIXTURE_BUNDLE);
  const prng0 = createPrngState("whittle-seed-1");
  const hex = serializePrngState(prng0);
  assert.deepEqual(parsePrngState(hex), prng0);

  // 저레벨 생명력(Lv.12) + 고레벨 마나(Lv.52) + 고레벨 화염 저항(Lv.54) 희귀 반지 반입
  const [imported, prng1] = hydrateImportedCraftItem(
    compiled,
    {
      name: "Test Ring",
      baseId: "Gold Ring",
      rarity: "RARE",
      itemLevel: 82,
      mods: [
        { modId: "LifeLow1", values: [15] },
        { modId: "ManaMid4", values: [72], fractured: true },
        { modId: "FireRes5", values: [34] },
      ],
    },
    prng0,
  );

  // 휘틀링의 징조 무장 후 완벽한 혼돈의 오브(minModLevel 50) 미리보기 → 최저 레벨 비골절 모드인 LifeLow1(Lv.12)이 100% 제거 대상으로 지목됨
  const preview = evaluateCraftActionPreview(
    compiled,
    imported,
    { type: "currency", currencyId: "perfect-chaos" },
    ["omen-of-whittling"],
    prng1,
  );
  assert.equal(preview.canApply, true);
  assert.deepEqual(preview.victimModUids, [imported.mods[0].uid]);

  const applied = applyCraftAction(
    compiled,
    imported,
    { type: "currency", currencyId: "perfect-chaos" },
    ["omen-of-whittling"],
    prng1,
  );
  assert.equal(applied.applied, true);
  assert.equal(applied.omenDepleted, true);
  assert.deepEqual(applied.armedOmenIds, []);
  // LifeLow1(Lv.12)은 반드시 사라지고, 새로 붙은 모드는 Lv.50 이상이어야 한다.
  assert.equal(applied.item.mods.some((m) => m.modId === "LifeLow1"), false);
  for (const m of applied.item.mods) {
    const def = compiled.modById.get(m.modId);
    assert.ok(def.level >= 50, `Expected mod level >= 50, got ${def.id} (${def.level})`);
  }

  // 원시 스탯 나눗셈(34~37 / 60) 이산값 검증: 0.59, 0.61은 절대 나올 수 없다.
  const validDiscrete = new Set([0.57, 0.58, 0.6, 0.62]);
  let curP = prng1;
  for (let i = 0; i < 40; i += 1) {
    const [baseItem, pA] = hydrateImportedCraftItem(
      compiled,
      {
        baseId: "Gold Ring",
        rarity: "RARE",
        itemLevel: 82,
        mods: [{ modId: "FlaskChargePerSec", values: [0.57] }],
      },
      curP,
    );
    const divRes = applyCraftAction(
      compiled,
      baseItem,
      { type: "currency", currencyId: "divine" },
      [],
      pA,
    );
    curP = divRes.prngState;
    const rolledVal = divRes.item.mods[0].values[0][0];
    assert.ok(validDiscrete.has(rolledVal), `Impossible discrete roll: ${rolledVal}`);
  }
});

test("히네코라의 자물쇠는 PRNG를 전진시키지 않고 다음 실제 결과를 정확히 일치시켜 미리 보여준다", () => {
  const compiled = compileCraftRules(FIXTURE_BUNDLE);
  const [blank, p0] = createBlankCraftItem(compiled, "Metadata/Items/Rings/Ring5", 82, createPrngState(42));
  const trans = applyCraftAction(compiled, blank, { type: "currency", currencyId: "transmutation" }, [], p0);
  const locked = applyCraftAction(compiled, trans.item, { type: "currency", currencyId: "hinekoras-lock" }, [], trans.prngState);
  assert.equal(locked.item.hinekoraLocked, true);

  const peek = evaluateCraftActionPreview(
    compiled,
    locked.item,
    { type: "currency", currencyId: "regal" },
    [],
    locked.prngState,
  );
  assert.ok(peek.hinekoraOutcome);

  const actual = applyCraftAction(
    compiled,
    locked.item,
    { type: "currency", currencyId: "regal" },
    [],
    locked.prngState,
  );
  assert.equal(actual.item.hinekoraLocked, false);
  assert.deepEqual(actual.item.mods, peek.hinekoraOutcome.nextItem.mods);
});

test("배타 방향 징조 자동 교체, 장인의 오브 + augmentTypes 소켓 효과 병합, 골절 4옵션 제약, PoB raw 직렬화가 정상 동작한다", () => {
  const compiled = compileCraftRules(FIXTURE_BUNDLE);
  let armed = toggleArmedOmen(compiled, [], "omen-sinistral-exalt");
  assert.deepEqual(armed, ["omen-sinistral-exalt"]);
  armed = toggleArmedOmen(compiled, armed, "omen-dextral-exalt");
  assert.deepEqual(armed, ["omen-dextral-exalt"]);

  const [staff, p0] = createBlankCraftItem(
    compiled,
    "Metadata/Items/Weapons/TwoHandWeapons/Quarterstaves/Quarterstaff1",
    82,
    createPrngState(7),
  );
  const s1 = applyCraftAction(compiled, staff, { type: "currency", currencyId: "artificers" }, [], p0);
  const s2 = applyCraftAction(compiled, s1.item, { type: "currency", currencyId: "artificers" }, [], s1.prngState);
  assert.equal(s2.item.sockets, 2);
  // 최대 소켓(2칸) 도달 후 추가 사용 거부
  const s3 = applyCraftAction(compiled, s2.item, { type: "currency", currencyId: "artificers" }, [], s2.prngState);
  assert.equal(s3.applied, false);

  // limit: 1 영혼 핵은 1번 소켓 장착 성공 후 2번 소켓 중복 장착이 차단된다.
  const r1 = applyCraftAction(
    compiled,
    s2.item,
    { type: "socket_rune", socketIndex: 0, socketableId: "soul-core-of-atzmohua" },
    [],
    s2.prngState,
  );
  assert.equal(r1.applied, true);
  const rDup = applyCraftAction(
    compiled,
    r1.item,
    { type: "socket_rune", socketIndex: 1, socketableId: "soul-core-of-atzmohua" },
    [],
    r1.prngState,
  );
  assert.equal(rDup.applied, false);

  // augmentTypes: ["weapon", "quarterstaff"] 두 키의 줄이 모두 합쳐진다.
  const core = compiled.socketableById.get("soul-core-of-atzmohua");
  const staffBase = compiled.baseById.get(staff.baseId);
  const mergedLines = resolveSocketableLinesForBase(core, staffBase, "ko");
  assert.deepEqual(mergedLines, ["물리 피해 20% 증가", "치명타 피해 보너스 +10%"]);

  const raw = buildPobRawFromCraftItem(compiled, r1.item);
  assert.match(raw, /Sockets: S S/);
  assert.match(raw, /Rune 1: Soul Core of Atzmohua/);
  assert.match(raw, /Rune 2: None/);
});

test("장비별 로컬 티어(반지 vs 갑옷), fixedTexts 단수형, {passive} 토큰, limit 그룹 객체, outcomesByClass 에센스가 정확히 동작한다", () => {
  const bundleWithBodyMod = {
    ...FIXTURE_BUNDLE,
    mods: [
      ...FIXTURE_BUNDLE.mods,
      {
        id: "LifeBodyOnlyTop",
        domain: "item",
        affixType: "Prefix",
        group: "IncreasedLife",
        families: ["IncreasedLife"],
        tier: 1,
        totalTiers: 12,
        level: 82,
        name: "Prime",
        tags: ["resource", "life"],
        spawnWeights: [
          ["body_armour", 1],
          ["default", 0],
        ],
        lines: [{ ranges: [[150, 169]], en: "+{0} to maximum Life", ko: "최대 생명력 +{0}" }],
      },
      {
        id: "EssenceDeliriumPassive",
        domain: "item",
        affixType: "Suffix",
        group: "EssencePassive",
        families: ["EssencePassive"],
        tier: null,
        totalTiers: null,
        level: 65,
        name: "of Delirium",
        tags: [],
        spawnWeights: [["default", 0]],
        essenceOnly: true,
        lines: [
          {
            ranges: [],
            choice: "passive",
            en: "Allocates {passive}",
            ko: "{passive} 할당",
          },
        ],
      },
    ],
    essences: [
      ...FIXTURE_BUNDLE.essences,
      {
        id: "essence-of-delirium",
        tier: "corrupted",
        kind: "rare_replace_one",
        name: "Essence of Delirium",
        guaranteedModsByClass: {},
        outcomesByClass: {
          Ring: [{ mod: "EssenceDeliriumPassive", weight: null }],
        },
      },
    ],
    socketables: [
      ...FIXTURE_BUNDLE.socketables,
      {
        id: "soul-core-group-a",
        kind: "soul_core",
        name: "Soul Core A",
        limit: { id: "UniqueCoreGroup", count: 1, ko: "이 계열 영혼 핵은 1개만 장착 가능" },
        statsBySlot: { weapon: { en: ["+10% Chaos Res"], ko: ["카오스 저항 +10%"] } },
      },
      {
        id: "soul-core-group-b",
        kind: "soul_core",
        name: "Soul Core B",
        limit: { id: "UniqueCoreGroup", count: 1, ko: "이 계열 영혼 핵은 1개만 장착 가능" },
        statsBySlot: { weapon: { en: ["+15% Fire Res"], ko: ["화염 저항 +15%"] } },
      },
    ],
  };

  const compiled = compileCraftRules(bundleWithBodyMod);
  const ringBase = compiled.baseById.get("Metadata/Items/Rings/Ring5");
  // FIXTURE_BUNDLE에서 반지에 붙는 IncreasedLife는 LifeHigh8(Lv.64)과 LifeLow1(Lv.12) 2종뿐이므로,
  // 갑옷 전용 LifeBodyOnlyTop(Lv.82)이 존재하더라도 반지에서는 LifeHigh8이 T1/2여야 한다!
  const ringTopLife = compiled.modById.get("LifeHigh8");
  assert.deepEqual(resolveBaseModTier(compiled, ringBase, ringTopLife), { tier: 1, totalTiers: 2 });

  const [ringItem, p1] = hydrateImportedCraftItem(compiled, {
    baseId: "Gold Ring",
    rarity: "RARE",
    itemLevel: 82,
    mods: [{ modId: "LifeHigh8", values: [105] }],
  });
  const inspected = inspectCraftItemMods(compiled, ringItem, "ko");
  assert.equal(inspected[0].tier, 1);
  assert.equal(inspected[0].totalTiers, 2);
  assert.equal(
    matchesCraftTarget(compiled, ringItem, { groups: ["IncreasedLife"], maxTier: 1, minMatchCount: 1 }),
    true,
  );

  // outcomesByClass 타락 에센스 적용 및 {passive} 토큰 포맷팅 검증
  const delApplied = applyCraftAction(
    compiled,
    ringItem,
    { type: "essence", essenceId: "essence-of-delirium" },
    [],
    p1,
  );
  assert.equal(delApplied.applied, true);
  const delInspected = inspectCraftItemMods(compiled, delApplied.item, "ko");
  assert.equal(delInspected[0].tier, null);
  assert.equal(delInspected[0].lines[0], "무작위 주요 패시브 할당");

  // fixedTexts 단수형([1]) 고정 문구 검증
  const warcrySpec = {
    ranges: [[1, 3]],
    fixedTexts: [{ values: [1], en: "Exerts an additional Attack", ko: "추가 공격 1회 전력" }],
    en: "Exerts {0} additional Attacks",
    ko: "추가 공격 {0}회 전력",
  };
  assert.equal(formatRolledLine(warcrySpec, [1], "en", false), "Exerts an additional Attack");
  assert.equal(formatRolledLine(warcrySpec, [2], "en", false), "Exerts 2 additional Attacks");

  // 동일 limit.id를 공유하는 다른 영혼 핵 장착 차단 검증
  const [staff, p2] = createBlankCraftItem(
    compiled,
    "Metadata/Items/Weapons/TwoHandWeapons/Quarterstaves/Quarterstaff1",
    82,
  );
  const s1 = applyCraftAction(compiled, staff, { type: "currency", currencyId: "artificers" }, [], p2);
  const s2 = applyCraftAction(compiled, s1.item, { type: "currency", currencyId: "artificers" }, [], s1.prngState);
  const cA = applyCraftAction(
    compiled,
    s2.item,
    { type: "socket_rune", socketIndex: 0, socketableId: "soul-core-group-a" },
    [],
    s2.prngState,
  );
  assert.equal(cA.applied, true);
  const cB = applyCraftAction(
    compiled,
    cA.item,
    { type: "socket_rune", socketIndex: 1, socketableId: "soul-core-group-b" },
    [],
    cA.prngState,
  );
  assert.equal(cB.applied, false);
  assert.match(cB.reasonKo ?? "", /1개만 장착 가능/);
});

test("실제 PoE 2 규칙 번들(poe2.json.gz) 및 152개 공식 아이콘 에셋 전체 무결성·인게임 크래프팅·훼손 시나리오 검증", () => {
  const here = path.dirname(fileURLToPath(import.meta.url));
  const bundlePath = path.resolve(here, "../../data/craft_rules/poe2.json.gz");
  const publicDir = path.resolve(here, "../public");
  assert.equal(fs.existsSync(bundlePath), true, "poe2.json.gz 실번들이 존재해야 합니다");

  const realBundle = JSON.parse(zlib.gunzipSync(fs.readFileSync(bundlePath)).toString("utf8"));
  assert.equal(realBundle.schemaVersion, 1);
  assert.equal(realBundle.game, "poe2");
  assert.equal(realBundle.weightModel, "binary_equal");
  assert.ok(realBundle.bases.length >= 1500);
  assert.ok(realBundle.mods.length >= 2100);
  assert.equal(realBundle.currencies.length, 33);
  assert.equal(realBundle.currencies.filter((c) => c.kind === "desecrate").length, 11);
  assert.equal(realBundle.omens.length, 24);
  assert.ok(realBundle.mods.filter((m) => m.domain === "desecrated").length >= 300);

  // 모든 화폐(훼손 뼈 포함)·징조·에센스 아이콘이 실제 public/craft/poe2/icons/*.webp 파일로 존재하는지 검증
  for (const row of [...realBundle.currencies, ...realBundle.omens, ...realBundle.essences]) {
    assert.ok(row.iconUrl?.startsWith("/craft/poe2/icons/"), `${row.id} iconUrl 누락`);
    const diskIcon = path.join(publicDir, row.iconUrl.replace(/^\//, ""));
    assert.equal(fs.existsSync(diskIcon), true, `아이콘 파일 누락: ${diskIcon}`);
    assert.ok(fs.statSync(diskIcon).size > 40, `아이콘 파일 크기 비정상: ${diskIcon}`);
  }

  const compiled = compileCraftRules(realBundle);

  // 루비 반지에서 IncreasedLife3은 인게임과 동일하게 장비별 로컬 티어 T6이어야 한다.
  const rubyRing = compiled.baseByName.get("ruby ring");
  assert.ok(rubyRing, "Ruby Ring 베이스가 존재해야 합니다");
  const incLife3 = compiled.modById.get("IncreasedLife3");
  assert.ok(incLife3, "IncreasedLife3 모드가 존재해야 합니다");
  assert.equal(resolveBaseModTier(compiled, rubyRing, incLife3).tier, 6);

  // 황혼 반지(Dusk Ring: 마법 2접두/0접미, 희귀 4접두/2접미)에서 진화→확장이 모두 접두어로만 정상 부여된다.
  const duskRing = compiled.baseByName.get("dusk ring");
  assert.ok(duskRing, "Dusk Ring 베이스가 존재해야 합니다");
  const [blankDusk, p0] = createBlankCraftItem(compiled, duskRing.id, 82, createPrngState("dusk-real-1"));
  const d1 = applyCraftAction(compiled, blankDusk, { type: "currency", currencyId: "transmute" }, [], p0);
  assert.equal(d1.applied, true);
  assert.equal(d1.item.mods.length, 1);
  assert.equal(d1.item.mods[0].affixType, "Prefix");
  const d2 = applyCraftAction(compiled, d1.item, { type: "currency", currencyId: "augment" }, [], d1.prngState);
  assert.equal(d2.applied, true);
  assert.equal(d2.item.mods.length, 2);
  assert.equal(d2.item.mods[1].affixType, "Prefix");

  // 제왕 → 완벽한 엑잘티드(Lv.50+) → 휘틀링의 징조 + 혼돈의 오브 체인 검증
  const d3 = applyCraftAction(compiled, d2.item, { type: "currency", currencyId: "regal" }, [], d2.prngState);
  assert.equal(d3.applied, true);
  assert.equal(d3.item.rarity, "RARE");
  const d4 = applyCraftAction(compiled, d3.item, { type: "currency", currencyId: "perfect-exalt" }, [], d3.prngState);
  assert.equal(d4.applied, true);
  const addedPerfectMod = compiled.modById.get(d4.item.mods[d4.item.mods.length - 1].modId);
  assert.ok(addedPerfectMod.level >= 50);

  const whittlePreview = evaluateCraftActionPreview(
    compiled,
    d4.item,
    { type: "currency", currencyId: "chaos" },
    ["omen-of-whittling"],
    d4.prngState,
  );
  assert.equal(whittlePreview.canApply, true);
  assert.ok(whittlePreview.victimModUids.length >= 1);

  // ── PoE 2 훼손(Desecration) & 영혼의 우물(Well of Souls) 3지선다 실번들 시나리오 검증 ──
  const goldenTarge = compiled.baseByName.get("golden targe");
  assert.ok(goldenTarge, "Golden Targe 베이스가 존재해야 합니다");
  const [blankTarge, tp0] = createBlankCraftItem(compiled, goldenTarge.id, 82, createPrngState("desec-targe-1"));
  const rareTarge = applyCraftAction(compiled, blankTarge, { type: "currency", currencyId: "alchemy" }, [], tp0);
  assert.equal(rareTarge.applied, true);

  // 1) 부위 불일치(턱뼈 → 방패 차단) & 갉힌 뼈 iLvl 64 초과 차단
  const wrongSlot = evaluateCraftActionPreview(
    compiled,
    rareTarge.item,
    { type: "currency", currencyId: "preserved-jawbone" },
    [],
    rareTarge.prngState,
  );
  assert.equal(wrongSlot.canApply, false);
  const gnawedTooHigh = evaluateCraftActionPreview(
    compiled,
    rareTarge.item,
    { type: "currency", currencyId: "gnawed-rib" },
    [],
    rareTarge.prngState,
  );
  assert.equal(gnawedTooHigh.canApply, false);
  assert.match(gnawedTooHigh.reasonKo ?? "", /64 이하/);

  // 2) 고대 갈비뼈(Lv.40+) + 우측 강령술의 징조(접미어 강제) → 3지선다 생성 → 심연의 메아리 1회 리롤 → 공개 → 빛의 징조+소멸
  const desecRes = applyCraftAction(
    compiled,
    rareTarge.item,
    { type: "currency", currencyId: "ancient-rib" },
    ["omen-of-dextral-necromancy"],
    rareTarge.prngState,
  );
  assert.equal(desecRes.applied, true);
  assert.equal(desecRes.item.pendingDesecration?.length, 1);
  const pendingSlot = desecRes.item.pendingDesecration[0];
  assert.equal(pendingSlot.affixType, "Suffix");
  assert.equal(pendingSlot.choices.length, 3);
  for (const ch of pendingSlot.choices) {
    const def = compiled.modById.get(ch.modId);
    assert.ok(def && def.level >= 40, `고대 갈비뼈 후보가 Lv.40 미만: ${ch.modId} (${def?.level})`);
    assert.equal(def.affixType, "Suffix");
  }
  // 심연의 메아리의 징조 1회 리롤 성공 및 2회 리롤 차단
  const echoRes = applyCraftAction(
    compiled,
    desecRes.item,
    { type: "reroll_desecration", slotUid: pendingSlot.uid },
    ["omen-of-abyssal-echoes"],
    desecRes.prngState,
  );
  assert.equal(echoRes.applied, true);
  assert.equal(echoRes.item.pendingDesecration[0].rerolledWithEcho, true);
  const echoSecond = applyCraftAction(
    compiled,
    echoRes.item,
    { type: "reroll_desecration", slotUid: pendingSlot.uid },
    ["omen-of-abyssal-echoes"],
    echoRes.prngState,
  );
  assert.equal(echoSecond.applied, false);

  // 영혼의 우물 선택 공개 → desecrated: true 각인 + PoB raw에 {desecrated} 표기
  const revealRes = applyCraftAction(
    compiled,
    echoRes.item,
    { type: "reveal_desecration", slotUid: pendingSlot.uid, choiceIndex: 0 },
    [],
    echoRes.prngState,
  );
  assert.equal(revealRes.applied, true);
  assert.equal(revealRes.item.pendingDesecration?.length ?? 0, 0);
  const desecMod = revealRes.item.mods.find((m) => m.desecrated);
  assert.ok(desecMod, "공개된 훼손 속성이 desecrated: true로 각인되어야 합니다");
  assert.match(buildPobRawFromCraftItem(compiled, revealRes.item), /\{desecrated\}/);

  // PoeItemTooltip용 ItemSummary에서도 미공개/공개 훼손 줄에 정확한 PoB 태그가 포함되어야 한다
  const unrevealedSummary = buildItemSummaryFromCraftItem(compiled, desecRes.item, "ko");
  assert.ok(
    unrevealedSummary.explicits?.some((line) =>
      line.startsWith("{desecrated:unrevealed}드러나지 않은 훼손된"),
    ),
    "미공개 훼손 줄은 {desecrated:unrevealed} 접두어를 포함해야 합니다",
  );
  const revealedSummary = buildItemSummaryFromCraftItem(compiled, revealRes.item, "ko");
  assert.ok(
    revealedSummary.explicits?.some((line) => line.startsWith("{desecrated}")),
    "공개된 훼손 줄은 {desecrated} 접두어를 포함해야 합니다",
  );

  // 빛의 징조 + 소멸의 오브 → 훼손 속성만 정확히 제거
  const annulLight = applyCraftAction(
    compiled,
    revealRes.item,
    { type: "currency", currencyId: "annul" },
    ["omen-of-light"],
    revealRes.prngState,
  );
  assert.equal(annulLight.applied, true);
  assert.equal(annulLight.item.mods.some((m) => m.desecrated), false);
  assert.equal(annulLight.item.mods.length, revealRes.item.mods.length - 1);

  // 3) 뒤바뀐 빗장뼈(Altered Collarbone) + 군주의 징조(Ulaman) on Amulet & 부패의 징조(6슬롯 + 타락)
  const solarAmulet = compiled.baseByName.get("solar amulet");
  assert.ok(solarAmulet);
  const [blankAmu, ap0] = createBlankCraftItem(compiled, solarAmulet.id, 84, createPrngState("desec-amu-1"));
  const rareAmu = applyCraftAction(compiled, blankAmu, { type: "currency", currencyId: "alchemy" }, [], ap0);
  const altBreach = applyCraftAction(
    compiled,
    rareAmu.item,
    { type: "currency", currencyId: "altered-collarbone" },
    [],
    rareAmu.prngState,
  );
  assert.equal(altBreach.applied, true);
  assert.ok(
    altBreach.item.pendingDesecration[0].choices.some((c) => c.faction === "breach"),
    "뒤바뀐 빗장뼈는 별세계(breach_desecration) 후보를 포함해야 합니다",
  );
  const breachPendingSummary = buildItemSummaryFromCraftItem(compiled, altBreach.item, "ko");
  assert.ok(
    breachPendingSummary.explicits?.some((line) =>
      line.startsWith("{desecrated:breach}{desecrated:unrevealed}"),
    ),
    "뒤바뀐 빗장뼈 미공개 훼손 줄은 {desecrated:breach}{desecrated:unrevealed} 접두어를 포함해야 합니다",
  );
  const breachChoiceIdx = altBreach.item.pendingDesecration[0].choices.findIndex(
    (c) => c.faction === "breach",
  );
  const revealBreach = applyCraftAction(
    compiled,
    altBreach.item,
    { type: "reveal_desecration", slotUid: altBreach.item.pendingDesecration[0].uid, choiceIndex: breachChoiceIdx },
    [],
    altBreach.prngState,
  );
  assert.equal(revealBreach.applied, true);
  const breachRevealedSummary = buildItemSummaryFromCraftItem(compiled, revealBreach.item, "ko");
  assert.ok(
    breachRevealedSummary.explicits?.some((line) => line.startsWith("{desecrated:breach}")),
    "뒤바뀐 빗장뼈 별세계 공개 훼손 줄은 {desecrated:breach} 접두어를 포함해야 합니다",
  );
  const ulamanRes = applyCraftAction(
    compiled,
    rareAmu.item,
    { type: "currency", currencyId: "preserved-collarbone" },
    ["omen-of-the-sovereign", "omen-of-dextral-necromancy"],
    rareAmu.prngState,
  );
  assert.equal(ulamanRes.applied, true);
  assert.ok(
    ulamanRes.item.pendingDesecration[0].choices.some((c) => c.faction === "ulaman"),
    "군주의 징조는 울라만(ulaman_mod) 후보를 보장해야 합니다",
  );
  const putrefyRes = applyCraftAction(
    compiled,
    rareTarge.item,
    { type: "currency", currencyId: "preserved-rib" },
    ["omen-of-putrefaction"],
    rareTarge.prngState,
  );
  assert.equal(putrefyRes.applied, true);
  assert.equal(putrefyRes.item.corrupted, true);
  assert.equal(putrefyRes.item.pendingDesecration?.length, 6);
  // 부패의 징조로 타락된 상태에서도 영혼의 우물 공개가 정상 동작해야 한다
  const revealCorrupted = applyCraftAction(
    compiled,
    putrefyRes.item,
    { type: "reveal_desecration", slotUid: putrefyRes.item.pendingDesecration[0].uid, choiceIndex: 0 },
    [],
    putrefyRes.prngState,
  );
  assert.equal(revealCorrupted.applied, true);
  assert.equal(revealCorrupted.item.pendingDesecration?.length, 5);

  // ── PoE 2 왜곡 영향력 룬 6종(카틀라·콜르·우트레드·보라나·스루드·메드베드) + 세를의 승리(+1 접미어) + 소켓 귀속/GenericLimit1 실번들 검증 ──
  const glovesBase = realBundle.bases.find(
    (b) => b.itemClass === "Gloves" && b.maxSockets >= 1 && b.reqLevel >= 65,
  );
  const bootsBase = realBundle.bases.find(
    (b) => b.itemClass === "Boots" && b.maxSockets >= 1 && b.reqLevel >= 65,
  );
  const helmetBase = realBundle.bases.find(
    (b) => b.itemClass === "Helmet" && b.maxSockets >= 1 && b.reqLevel >= 65,
  );
  const strBodyBase = realBundle.bases.find(
    (b) =>
      b.itemClass === "Body Armour" &&
      b.maxSockets >= 2 &&
      b.tags.includes("str_armour") &&
      !b.tags.includes("dex_armour") &&
      !b.tags.includes("int_armour"),
  );
  const wandBase = realBundle.bases.find(
    (b) => b.itemClass === "Wand" && b.maxSockets >= 1 && b.tags.includes("wand"),
  );
  const maceBase = realBundle.bases.find(
    (b) => b.itemClass === "Two Hand Mace" && b.maxSockets >= 2,
  );
  assert.ok(glovesBase && bootsBase && helmetBase && strBodyBase && wandBase && maceBase);

  const katla = compiled.socketableById.get("katlas-gloom");
  assert.ok(katla, "카틀라의 순흑(katlas-gloom) 룬이 존재해야 합니다");
  assert.equal(katla.isSocketBound, true);
  // 부위 엄격 매칭: 카틀라의 순흑은 장갑 전용이므로 장화·갑옷에는 매칭되면 안 된다.
  assert.ok(resolveSocketableLinesForBase(katla, glovesBase, "ko").length > 0);
  assert.deepEqual(resolveSocketableLinesForBase(katla, bootsBase, "ko"), []);
  assert.deepEqual(resolveSocketableLinesForBase(katla, strBodyBase, "ko"), []);

  // 1) 장갑: 카틀라 장착 전에는 부패(decay) 후보 0개 → 장착 후 23개(접두10·접미13) 개방
  const [blankGloves, gp0] = createBlankCraftItem(compiled, glovesBase.id, 82, createPrngState("katla-gloves-1"));
  const rareBeforeKatla = applyCraftAction(compiled, blankGloves, { type: "currency", currencyId: "alchemy" }, [], gp0);
  const poolBeforeKatla = getEligibleCandidateMods(
    compiled,
    { ...rareBeforeKatla.item, mods: [] },
    { targetRarity: "RARE" },
  );
  assert.equal(
    poolBeforeKatla.candidates.filter((c) => getModWarpingInfluenceTag(compiled, c.mod) === "decay").length,
    0,
  );

  // 소켓 1칸 뚫고 카틀라의 순흑 장착
  const gSock1 = applyCraftAction(compiled, blankGloves, { type: "currency", currencyId: "artificer" }, [], gp0);
  const withKatla = applyCraftAction(
    compiled,
    gSock1.item,
    { type: "socket_rune", socketIndex: 0, socketableId: "katlas-gloom" },
    [],
    gSock1.prngState,
  );
  assert.equal(withKatla.applied, true);
  assert.deepEqual(getSocketedExtraTags(compiled, withKatla.item), ["decay"]);

  const poolWithKatla = getEligibleCandidateMods(
    compiled,
    { ...withKatla.item, rarity: "RARE", mods: [] },
    { targetRarity: "RARE" },
  );
  const decayCandidates = poolWithKatla.candidates.filter(
    (c) => getModWarpingInfluenceTag(compiled, c.mod) === "decay",
  );
  assert.equal(decayCandidates.length, 23, "카틀라의 순흑 장착 장갑(iLvl 82)은 부패 속성 23종을 개방해야 합니다");
  assert.equal(decayCandidates.filter((c) => c.mod.affixType === "Prefix").length, 10);
  assert.equal(decayCandidates.filter((c) => c.mod.affixType === "Suffix").length, 13);

  // 부패 접사의 로컬 티어 검증: DecayInfluenceWitherMagnitude2(Lv.75)는 지팡이 일반 위축에 오염되지 않고 T1/2여야 한다
  const witherT1 = compiled.modById.get("DecayInfluenceWitherMagnitude2");
  const witherT2 = compiled.modById.get("DecayInfluenceWitherMagnitude1");
  assert.ok(witherT1 && witherT2);
  assert.deepEqual(resolveBaseModTier(compiled, glovesBase, witherT1, ["decay"]), { tier: 1, totalTiers: 2 });
  assert.deepEqual(resolveBaseModTier(compiled, glovesBase, witherT2, ["decay"]), { tier: 2, totalTiers: 2 });

  // 소켓 귀속(isSocketBound) 검증: 카틀라 제거 및 덮어쓰기 모두 차단되어야 한다
  const removeKatla = applyCraftAction(
    compiled,
    withKatla.item,
    { type: "socket_rune", socketIndex: 0, socketableId: null },
    [],
    withKatla.prngState,
  );
  assert.equal(removeKatla.applied, false);
  const overwriteKatla = applyCraftAction(
    compiled,
    withKatla.item,
    { type: "socket_rune", socketIndex: 0, socketableId: "kolrs-hunt" },
    [],
    withKatla.prngState,
  );
  assert.equal(overwriteKatla.applied, false);

  // 실제 카틀라 장착 장갑에서 연금술 + 완벽한 혼돈을 굴리면 부패 속성이 실제로 등장하고 인스펙터에 warpingInfluence='decay'가 찍힌다
  const rareKatla = applyCraftAction(compiled, withKatla.item, { type: "currency", currencyId: "alchemy" }, [], withKatla.prngState);
  let katlaCurItem = rareKatla.item;
  let katlaCurP = rareKatla.prngState;
  let hitDecay = inspectCraftItemMods(compiled, katlaCurItem, "ko").some((r) => r.warpingInfluence === "decay");
  for (let attempt = 0; !hitDecay && attempt < 40; attempt += 1) {
    const ch = applyCraftAction(compiled, katlaCurItem, { type: "currency", currencyId: "perfect-chaos" }, [], katlaCurP);
    assert.equal(ch.applied, true);
    katlaCurItem = ch.item;
    katlaCurP = ch.prngState;
    if (inspectCraftItemMods(compiled, katlaCurItem, "ko").some((r) => r.warpingInfluence === "decay")) {
      hitDecay = true;
    }
  }
  assert.equal(hitDecay, true, "카틀라의 순흑 장착 장갑에서 완벽한 혼돈 반복 시 부패 속성이 실제 추첨되어야 합니다");
  assert.match(buildPobRawFromCraftItem(compiled, katlaCurItem), /Rune 1: Katla's Gloom/);

  // 2) 2소켓 힘 갑옷: GenericLimit1 공존(메드베드 + 세를 허용, 메드베드 중복 차단) + 세를의 승리(+1 접미어, 총 7속성) 검증
  const [blankBody, bp0] = createBlankCraftItem(compiled, strBodyBase.id, 82, createPrngState("body-serle-1"));
  const bSock1 = applyCraftAction(compiled, blankBody, { type: "currency", currencyId: "artificer" }, [], bp0);
  const bSock2 = applyCraftAction(compiled, bSock1.item, { type: "currency", currencyId: "artificer" }, [], bSock1.prngState);
  const withMedved = applyCraftAction(
    compiled,
    bSock2.item,
    { type: "socket_rune", socketIndex: 0, socketableId: "medveds-tending" },
    [],
    bSock2.prngState,
  );
  assert.equal(withMedved.applied, true);
  // 비호환 부위(카틀라 장갑 전용 룬을 갑옷 2번 소켓에 장착 시도) 차단
  const wrongSlotRune = applyCraftAction(
    compiled,
    withMedved.item,
    { type: "socket_rune", socketIndex: 1, socketableId: "katlas-gloom" },
    [],
    withMedved.prngState,
  );
  assert.equal(wrongSlotRune.applied, false);
  // 같은 GenericLimit1 룬 중복 차단
  const dupMedved = applyCraftAction(
    compiled,
    withMedved.item,
    { type: "socket_rune", socketIndex: 1, socketableId: "medveds-tending" },
    [],
    withMedved.prngState,
  );
  assert.equal(dupMedved.applied, false);
  // 다른 GenericLimit1 룬(세를의 승리)은 2번 소켓에 공존 가능
  const withMedvedAndSerle = applyCraftAction(
    compiled,
    withMedved.item,
    { type: "socket_rune", socketIndex: 1, socketableId: "serles-triumph" },
    [],
    withMedved.prngState,
  );
  assert.equal(withMedvedAndSerle.applied, true, "GenericLimit1은 서로 다른 룬(메드베드 + 세를) 공존을 허용해야 합니다");

  // 세를의 승리(+1 접미어, +1 최대 속성): 마법 1P/2S(총3), 희귀 3P/4S(총7) 한도 반영 및 실제 4번째 접미어 엑잘 부여 검증
  assert.deepEqual(getAffixLimits(strBodyBase, "MAGIC", withMedvedAndSerle.item, compiled), {
    maxPrefixes: 1,
    maxSuffixes: 2,
    maxTotal: 3,
  });
  assert.deepEqual(getAffixLimits(strBodyBase, "RARE", withMedvedAndSerle.item, compiled), {
    maxPrefixes: 3,
    maxSuffixes: 4,
    maxTotal: 7,
  });
  const craftBody = applyCraftAction(
    compiled,
    withMedvedAndSerle.item,
    { type: "currency", currencyId: "alchemy" },
    [],
    withMedvedAndSerle.prngState,
  );
  let curItem = craftBody.item;
  let curP = craftBody.prngState;
  for (let i = 0; i < 6; i += 1) {
    const ex = applyCraftAction(compiled, curItem, { type: "currency", currencyId: "exalt" }, [], curP);
    if (!ex.applied) break;
    curItem = ex.item;
    curP = ex.prngState;
  }
  assert.equal(curItem.mods.length, 7, "세를의 승리 장착 희귀 장비는 총 7개(접두3+접미4) 속성을 채울 수 있어야 합니다");
  assert.equal(curItem.mods.filter((m) => m.affixType === "Prefix").length, 3);
  assert.equal(curItem.mods.filter((m) => m.affixType === "Suffix").length, 4);

  // 3) 콜르의 사냥(지정사수) + 일반 장갑 치명타 확률 티어 독립성 검증
  const withKolr = applyCraftAction(
    compiled,
    gSock1.item,
    { type: "socket_rune", socketIndex: 0, socketableId: "kolrs-hunt" },
    [],
    gSock1.prngState,
  );
  assert.equal(withKolr.applied, true);
  const kolrPool = getEligibleCandidateMods(
    compiled,
    { ...withKolr.item, rarity: "RARE", mods: [] },
    { targetRarity: "RARE" },
  );
  assert.equal(
    kolrPool.candidates.filter((c) => getModWarpingInfluenceTag(compiled, c.mod) === "marksman").length,
    28,
  );
  const marksmanCrit3 = compiled.modById.get("MarksmanInfluenceCriticalHitChance3");
  const normalCrit5 = compiled.modById.get("CriticalStrikeChance5");
  assert.ok(marksmanCrit3 && normalCrit5);
  assert.deepEqual(resolveBaseModTier(compiled, glovesBase, marksmanCrit3, ["marksman"]), { tier: 1, totalTiers: 3 });
  assert.deepEqual(resolveBaseModTier(compiled, glovesBase, normalCrit5, ["marksman"]), { tier: 1, totalTiers: 5 });

  // 4) 나머지 4종 영향력 룬(우트레드·보라나·메드베드·스루드) + 선행 0 차단(First-Match-Wins) 검증
  const checkRuneUnlocks = (base, runeId, expectedTag, expectedCount) => {
    const [bItem, pInit] = createBlankCraftItem(compiled, base.id, 82, createPrngState(`warp-${runeId}`));
    const sRes = applyCraftAction(compiled, bItem, { type: "currency", currencyId: "artificer" }, [], pInit);
    const rRes = applyCraftAction(
      compiled,
      sRes.item,
      { type: "socket_rune", socketIndex: 0, socketableId: runeId },
      [],
      sRes.prngState,
    );
    assert.equal(rRes.applied, true, `${runeId} 장착 실패: ${rRes.reasonKo}`);
    const pool = getEligibleCandidateMods(
      compiled,
      { ...rRes.item, rarity: "RARE", mods: [] },
      { targetRarity: "RARE" },
    );
    const unlocked = pool.candidates.filter((c) => getModWarpingInfluenceTag(compiled, c.mod) === expectedTag);
    assert.equal(unlocked.length, expectedCount, `${runeId} (${base.itemClass}) 개방 후보 수 불일치`);
  };
  checkRuneUnlocks(bootsBase, "uhtreds-sidereus", "chronomancy", 17);
  checkRuneUnlocks(helmetBase, "voranas-carnage", "berserking", 30);
  // 힘 갑옷(str_armour)은 영혼(soul) 공통 9개 + 힘 전용 하이브리드 2개 = 11개만 개방(민첩/지능 전용 0 차단 유지)
  checkRuneUnlocks(strBodyBase, "medveds-tending", "soul", 11);
  // 마법봉(caster)은 파괴(destruction) 7종, 양손 철퇴(melee weapon)는 주문 마나 증폭 제외 6종
  checkRuneUnlocks(wandBase, "thruds-might", "destruction", 7);
  checkRuneUnlocks(maceBase, "thruds-might", "destruction", 6);
});

test("베이스 선선택기(CraftBaseSelector) 필터·정렬·고정옵션 검색 및 PoE 2 Ctrl+C 안내 일관성 검증", async () => {
  const { BASE_SLOT_GROUP_TABS, filterAndSortCraftBases, localizedItemClass } = await import(
    "../src/craft/craftBaseCatalog.ts"
  );
  // 1차 부위 탭 순서: 전체 -> 무기 -> 보조 장비 -> 방어구(투구/갑옷/장갑/장화) -> 장신구(반지/목걸이/허리띠) -> 소모품/주얼
  assert.deepEqual(
    BASE_SLOT_GROUP_TABS.map((tab) => tab.id),
    ["all", "weapon", "offhand", "helmet", "body", "gloves", "boots", "ring", "amulet", "belt", "flask", "charm", "jewel"],
  );
  const here = path.dirname(fileURLToPath(import.meta.url));
  const bundlePath = path.resolve(here, "../../data/craft_rules/poe2.json.gz");
  const realBundle = JSON.parse(zlib.gunzipSync(fs.readFileSync(bundlePath)).toString("utf8"));

  // 1) 무기 -> 활 세부 유형 필터링 & 엔드게임 요구 레벨 내림차순 정렬
  const bows = filterAndSortCraftBases(realBundle.bases, {
    slotGroup: "weapon",
    itemClass: "Bow",
    defenceFilter: "all",
    query: "",
    sortOrder: "req_desc",
    lang: "ko",
  });
  assert.ok(bows.length >= 20, "활 베이스 목록이 충분해야 합니다");
  assert.ok(bows[0].reqLevel >= bows[bows.length - 1].reqLevel, "엔드게임 고레벨 베이스가 먼저 와야 합니다");
  assert.equal(localizedItemClass("Bow", "ko"), "활");

  // 2) 갑옷 -> 방어도(힘) 방어 계열 필터링
  const strBody = filterAndSortCraftBases(realBundle.bases, {
    slotGroup: "body",
    itemClass: "all",
    defenceFilter: "str",
    query: "",
    sortOrder: "req_desc",
    lang: "ko",
  });
  assert.ok(strBody.length > 0 && strBody.every((b) => b.tags.includes("str_armour")));

  // 3) 고정 옵션 한글 검색("화염 저항")으로 루비 반지가 검색된다
  const fireResRings = filterAndSortCraftBases(realBundle.bases, {
    slotGroup: "ring",
    itemClass: "all",
    defenceFilter: "all",
    query: "화염 저항",
    sortOrder: "req_desc",
    lang: "ko",
  });
  assert.ok(fireResRings.some((b) => b.name === "Ruby Ring"));

  // 4) PoE 2 크래프팅 페이지와 베이스 선택기에 Ctrl+Alt+C가 기본 버튼 문구로 노출되지 않는다
  const pageSrc = fs.readFileSync(path.resolve(here, "../src/craft/CraftSimulatorPage.tsx"), "utf8");
  const selectorSrc = fs.readFileSync(path.resolve(here, "../src/craft/CraftBaseSelector.tsx"), "utf8");
  assert.match(pageSrc, /아이템 붙여넣기 \(Ctrl\+C\)/);
  assert.match(selectorSrc, /아이템 붙여넣기 \(Ctrl\+C\)/);

  // 5) 옵션 목록(inspectCraftItemMods)은 롤 순서와 무관하게 항상 접두(Prefix) → 접미(Suffix) 순으로 정렬된다
  const compiled = compileCraftRules(FIXTURE_BUNDLE);
  const [mixedOrderRing] = hydrateImportedCraftItem(compiled, {
    baseId: "Gold Ring",
    rarity: "RARE",
    itemLevel: 82,
    mods: [
      { modId: "FireRes5", values: [33] }, // Suffix 먼저
      { modId: "LifeHigh8", values: [110] }, // Prefix 나중
      { modId: "ManaMid4", values: [70] }, // Prefix 나중
    ],
  });
  const ordered = inspectCraftItemMods(compiled, mixedOrderRing, "ko");
  assert.deepEqual(
    ordered.map((r) => r.affixType),
    ["Prefix", "Prefix", "Suffix"],
  );
  // PoB 원문(raw)에서도 접두(Life/Mana)가 접미(Fire Resistance)보다 먼저 나온다
  const mixedRaw = buildPobRawFromCraftItem(compiled, mixedOrderRing);
  assert.ok(mixedRaw.indexOf("maximum Life") < mixedRaw.indexOf("Fire Resistance"));
  assert.ok(mixedRaw.indexOf("maximum Mana") < mixedRaw.indexOf("Fire Resistance"));

  // 6) 화폐 호버 깜빡임 방지, 페이지 세로 스크롤 보장(.app-shell overflow:hidden 대응), 미선택 등급 테두리 오인 방지 불변식
  const cssSrc = fs
    .readFileSync(path.resolve(here, "../src/craft/craft-simulator.css"), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "");
  const pageBlock = cssSrc.match(/\.craft-sim-page\s*\{[^}]*\}/)?.[0] ?? "";
  assert.match(pageBlock, /min-height:\s*0/);
  assert.match(pageBlock, /overflow-y:\s*auto/);
  const tierPerfectBlock = cssSrc.match(/\.craft-orb-socket\.tier-perfect\s*\{[^}]*\}/)?.[0] ?? "";
  assert.doesNotMatch(tierPerfectBlock, /border-color:/);
  const tierGreaterBlock = cssSrc.match(/\.craft-orb-socket\.tier-greater\s*\{[^}]*\}/)?.[0] ?? "";
  assert.doesNotMatch(tierGreaterBlock, /border-color:/);
  assert.ok(
    cssSrc.indexOf(".craft-orb-socket.is-held") > cssSrc.indexOf(".craft-orb-socket.tier-perfect"),
    ".craft-orb-socket.is-held는 등급 규칙보다 뒤에 선언되어 선택 강조가 우선되어야 합니다",
  );
  const bannerBlock = cssSrc.match(/\.craft-action-banner\s*\{[^}]*\}/)?.[0] ?? "";
  assert.match(bannerBlock, /height:\s*38px/);
  assert.match(bannerBlock, /overflow:\s*hidden/);
  const orbHoverBlock = cssSrc.match(/\.craft-orb-socket:hover\s*\{[^}]*\}/)?.[0] ?? "";
  assert.doesNotMatch(orbHoverBlock, /translateY|transform:/);

  // 7) 제거 예정 옵션 빗금(line-through), 가중치 중요 내용 빨간 하이라이트, 징조 '적용' 표현 통일 검증
  assert.match(cssSrc, /\.craft-affix-row\.is-victim\s+\.craft-affix-lines[\s\S]*?text-decoration:\s*line-through/);
  assert.match(cssSrc, /\.craft-policy-hl-red\s*\{[^}]*#f87171/);
  const policySrc = fs.readFileSync(path.resolve(here, "../src/craft/CraftWeightPolicyBadge.tsx"), "utf8");
  assert.match(policySrc, /craft-policy-hl-red/);
  assert.doesNotMatch(pageSrc, /재무장|무장 트레이|무장 중|무장한 징조|무장 징조/);
  // 8) 하단 탭 용어('소모한 재화 기록' / '등장 가능 어픽스'), 화폐 아이콘 표기 및 DB 어픽스 스타일 그룹화(buildCraftAffixFamilies) 검증
  assert.match(pageSrc, /소모한 재화 기록/);
  assert.match(pageSrc, /등장 가능 어픽스/);
  assert.doesNotMatch(pageSrc, /소모 가계부|가능 후보 풀/);
  assert.match(pageSrc, /craft-cost-token/);
  assert.doesNotMatch(pageSrc, /Div \(\$\{branchValuation\.exaltedTotal/);

  const { buildCraftAffixFamilies } = await import("../src/craft/craftAffixPool.ts");
  const realCompiled = compileCraftRules(realBundle);
  const realGloves = realBundle.bases.find(
    (b) => b.itemClass === "Gloves" && b.maxSockets >= 1 && b.reqLevel >= 65,
  );
  assert.ok(realGloves);
  const [g0, pG] = createBlankCraftItem(realCompiled, realGloves.id, 82, createPrngState("pool-ui-1"));
  const gS = applyCraftAction(realCompiled, g0, { type: "currency", currencyId: "artificer" }, [], pG);
  const gK = applyCraftAction(
    realCompiled,
    gS.item,
    { type: "socket_rune", socketIndex: 0, socketableId: "katlas-gloom" },
    [],
    gS.prngState,
  );
  const gPool = getEligibleCandidateMods(
    realCompiled,
    { ...gK.item, rarity: "RARE", mods: [] },
    { targetRarity: "RARE" },
  );
  const grouped = buildCraftAffixFamilies({
    compiled: realCompiled,
    base: realGloves,
    candidateMods: gPool.candidates.map((c) => c.mod),
    extraTags: ["decay"],
    lang: "ko",
  });
  assert.ok(grouped.prefixes.length > 0 && grouped.suffixes.length > 0);
  // 영향력 룬(카틀라 부패) 가족이 상단에 정렬되고, 티어별로 깔끔히 그룹화되어야 한다
  assert.ok(grouped.warpingFamilyCount >= 10, "카틀라 부패 어픽스 가족이 최소 10개 그룹 이상이어야 합니다");
  assert.equal(grouped.prefixes[0].warpingTag, "decay");
  const witherFam = grouped.suffixes.find((f) => f.group === "WitheredEffect" && f.warpingTag === "decay");
  assert.ok(witherFam);
  assert.deepEqual(
    witherFam.tiers.map((t) => t.tier),
    [1, 2],
  );
  // 영향력만 보기 필터 & 한글 검색("위축") 검증
  const witherFiltered = buildCraftAffixFamilies({
    compiled: realCompiled,
    base: realGloves,
    candidateMods: gPool.candidates.map((c) => c.mod),
    extraTags: ["decay"],
    lang: "ko",
    query: "위축",
    influenceOnly: true,
  });
  assert.equal(witherFiltered.allFamilies.length, 1);
  assert.equal(witherFiltered.allFamilies[0].group, "WitheredEffect");
});
