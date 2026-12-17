// DB 아이템 랜덤 부여 옵션 풀(modPools) 로직·다국어 키·스파클 아이콘 금지 검증 테스트.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  MOD_POOL_INITIAL_LIMIT,
  buildResolvedModPoolModel,
  filterModPoolEntries,
  paginateModPoolEntries,
} from "../src/db/modPoolsLogic.ts";
import { EN_COMMON_MESSAGES } from "../src/locales/en/common.ts";
import { KO_COMMON_MESSAGES } from "../src/locales/ko/common.ts";
import { JA_COMMON_MESSAGES } from "../src/locales/ja/common.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const UI_ROOT = path.resolve(__dirname, "..");

const SAMPLE_POOLS = [
  {
    id: "lesser-affinity",
    titleEn: "Lesser Affinity",
    titleKo: "하급 친화도",
    titleJa: "下級親和性",
    slotRange: "1",
    source: "client_ggpk",
    options: [
      {
        id: "aff-lesser-brutality",
        label: "Brutality",
        labelKo: "야만성",
        labelJa: "残虐",
        lines: ["25% increased Physical Damage"],
        linesKo: ["물리 피해 25% 증가"],
        linesJa: ["物理ダメージが25%増加する"],
        tags: ["Physical"],
      },
      {
        id: "aff-lesser-celerity",
        label: "Celerity",
        labelKo: "신속",
        lines: ["10% increased Attack and Cast Speed"],
        linesKo: ["공격 및 시전 속도 10% 증가"],
      },
    ],
  },
  {
    id: "greater-affinity",
    titleEn: "Greater Affinity",
    titleKo: "상급 친화도",
    titleJa: "上級親和性",
    slotRange: "0-1",
    source: "pob_variant",
    options: [
      {
        id: "opt-dup-line",
        label: "Allocates Beef",
        lines: ["Allocates Beef"],
        variantIndex: 3,
      },
      {
        id: "opt-legacy",
        label: "Global Defences (Pre 0.2.0)",
        labelKo: "전체 방어력 (0.2.0 이전)",
        lines: ["10% increased Global Defences per Socketed Rune"],
        linesKo: ["장착된 룬 하나당 전체 방어력 10% 증가"],
        legacy: true,
      },
    ],
  },
];

test("buildResolvedModPoolModel은 그룹 카운트·다국어 라벨·단일 줄 중복 제목 제거를 정확히 처리한다", () => {
  const model = buildResolvedModPoolModel(
    SAMPLE_POOLS,
    "ko",
    (line) => (line === "Allocates Beef" ? "소고기 할당" : line),
    (label) => (label === "Chaos Inoculation" ? "카오스 면역" : label),
  );
  assert.equal(model.groups.length, 2);
  assert.equal(model.activeTotal, 3);
  assert.equal(model.legacyTotal, 1);
  assert.equal(model.totalCount, 4);
  assert.equal(model.hasClientSource, true);
  assert.equal(model.hasPobSource, true);

  assert.equal(model.groups[0].title, "하급 친화도");
  assert.equal(model.groups[0].slotRange, "1");
  assert.equal(model.groups[0].activeCount, 2);

  // 이름과 효과가 별개인 친화도는 제목과 부제(EN)를 함께 표시한다.
  const brutality = model.entries.find((e) => e.id === "aff-lesser-brutality");
  assert.ok(brutality);
  assert.equal(brutality.showHeading, true);
  assert.equal(brutality.primaryLabel, "야만성");
  assert.equal(brutality.secondaryLabel, "Brutality");
  assert.deepEqual(brutality.lines, [{ text: "물리 피해 25% 증가", en: "25% increased Physical Damage" }]);

  // 라벨과 단일 스탯 줄이 동일한 옵션은 중복 제목을 숨기고 번역된 스탯 줄만 표시한다.
  const beef = model.entries.find((e) => e.id === "opt-dup-line");
  assert.ok(beef);
  assert.equal(beef.showHeading, false);
  assert.equal(beef.variantIndex, 3);
  assert.deepEqual(beef.lines, [{ text: "소고기 할당", en: "Allocates Beef" }]);

  // labelKo가 비어 있는 PoB variant 라벨도 translateLabel 공식 사전을 통해 현지화되고 검색에 포함된다.
  const translatedOnly = buildResolvedModPoolModel(
    [
      {
        id: "modifiers",
        titleEn: "Modifiers",
        titleKo: "부여 옵션",
        source: "pob_variant",
        options: [
          {
            id: "v:1",
            label: "Chaos Inoculation",
            lines: ["Passives in radius of Chaos Inoculation can be Allocated"],
          },
        ],
      },
    ],
    "ko",
    undefined,
    (label) => (label === "Chaos Inoculation" ? "카오스 면역" : label),
  );
  assert.equal(translatedOnly.entries[0].primaryLabel, "카오스 면역");
  assert.equal(translatedOnly.entries[0].secondaryLabel, "Chaos Inoculation");
  assert.equal(translatedOnly.entries[0].showHeading, true);
  assert.ok(translatedOnly.entries[0].searchText.includes("카오스 면역"));

  // 다중 줄 옵션의 라벨이 첫 줄과 동일하면 중복 제목을 숨기고 그룹명·내부 태그(Prefix/unveiled_mod)를 배지에서 제거한다.
  const multiline = buildResolvedModPoolModel(
    [
      {
        id: "prefix",
        titleEn: "Prefixes",
        titleKo: "접두어",
        source: "pob_special",
        options: [
          {
            id: "veiled-1",
            label: "(60-69)% increased Chaos Damage",
            lines: [
              "(60-69)% increased Chaos Damage",
              "Chaos Skills have (13-15)% increased Skill Effect Duration",
            ],
            tags: ["Prefix", "unveiled_mod", "chaos"],
          },
        ],
      },
    ],
    "ko",
  );
  assert.equal(multiline.entries[0].showHeading, false);
  assert.deepEqual(multiline.entries[0].tags, ["chaos"]);

  // 명칭이 있는 옵션(예: 마법사의 유산·핵심노드)이 첫 줄에 이름을 반복하고 효과 줄이 이어지면 제목을 유지하고 첫 중복 줄만 본문에서 생략한다.
  const namedWithBody = buildResolvedModPoolModel(
    [
      {
        id: "modifiers",
        titleEn: "Mage's Legacy",
        titleKo: "마법사의 유산",
        source: "client_ggpk",
        options: [
          {
            id: "mages-legacy:1",
            label: "Legacy of Amethyst",
            labelKo: "자수정의 유산",
            lines: ["Legacy of Amethyst", "+45% to Chaos Resistance"],
            linesKo: ["자수정의 유산", "카오스 저항 +45%"],
          },
        ],
      },
    ],
    "ko",
  );
  assert.equal(namedWithBody.entries[0].showHeading, true);
  assert.equal(namedWithBody.entries[0].primaryLabel, "자수정의 유산");
  assert.equal(namedWithBody.entries[0].secondaryLabel, "Legacy of Amethyst");
  assert.deepEqual(namedWithBody.entries[0].lines, [
    { text: "카오스 저항 +45%", en: "+45% to Chaos Resistance" },
  ]);
});

test("filterModPoolEntries는 구버전 기본 숨김·그룹 탭·한영 다중 토큰 검색을 지원한다", () => {
  const model = buildResolvedModPoolModel(SAMPLE_POOLS, "ko");

  const defaultVisible = filterModPoolEntries(model.entries, {
    groupId: "all",
    query: "",
    includeLegacy: false,
    lang: "ko",
  });
  assert.equal(defaultVisible.length, 3);
  assert.equal(defaultVisible.some((e) => e.legacy), false);

  const withLegacy = filterModPoolEntries(model.entries, {
    groupId: "all",
    query: "",
    includeLegacy: true,
    lang: "ko",
  });
  assert.equal(withLegacy.length, 4);

  const groupOnly = filterModPoolEntries(model.entries, {
    groupId: "lesser-affinity",
    query: "",
    includeLegacy: false,
    lang: "ko",
  });
  assert.equal(groupOnly.length, 2);

  // 한국어·영어 혼합 검색
  const koSearch = filterModPoolEntries(model.entries, {
    groupId: "all",
    query: "야만성 physical",
    includeLegacy: false,
    lang: "ko",
  });
  assert.equal(koSearch.length, 1);
  assert.equal(koSearch[0].id, "aff-lesser-brutality");

  // 일본어 검색 정규화(전각 공백/가타카나/한자)
  const jaModel = buildResolvedModPoolModel(SAMPLE_POOLS, "ja");
  const jaSearch = filterModPoolEntries(jaModel.entries, {
    groupId: "all",
    query: "残虐　物理",
    includeLegacy: false,
    lang: "ja",
  });
  assert.equal(jaSearch.length, 1);
  assert.equal(jaSearch[0].id, "aff-lesser-brutality");
});

test("paginateModPoolEntries는 대형 옵션 풀을 초기 50건으로 제한하고 펼치기 시 전체를 반환한다", () => {
  const big = Array.from({ length: 120 }, (_, i) => ({ id: i }));
  const collapsed = paginateModPoolEntries(big, false);
  assert.equal(collapsed.visible.length, MOD_POOL_INITIAL_LIMIT);
  assert.equal(collapsed.hiddenCount, 70);
  assert.equal(collapsed.isTruncated, true);

  const expanded = paginateModPoolEntries(big, true);
  assert.equal(expanded.visible.length, 120);
  assert.equal(expanded.hiddenCount, 0);
  assert.equal(expanded.isTruncated, false);
});

test("DbItemModPools 컴포넌트는 모든 tKey를 EN/KO/JA에 등록하고 4포인트 스파클 아이콘을 사용하지 않는다", () => {
  const src = fs.readFileSync(path.join(UI_ROOT, "src/db/DbItemModPools.tsx"), "utf8");
  assert.doesNotMatch(src, /\b(Sparkles|WandSparkles)\b|✨/);
  for (const match of src.matchAll(/\btKey\(\s*["']([^"']+)["']/g)) {
    const key = match[1];
    assert.ok(key in EN_COMMON_MESSAGES, `Missing EN key: ${key}`);
    assert.ok(key in KO_COMMON_MESSAGES, `Missing KO key: ${key}`);
    assert.ok(key in JA_COMMON_MESSAGES, `Missing JA key: ${key}`);
  }
});
