import assert from "node:assert/strict";
import test from "node:test";
import {
  buildStageAutocompleteOverlay,
  buildStaticAutocompleteIndex,
  decomposeHangulJamo,
  detectAutocompleteContext,
  extractChosung,
  extractGuideTokens,
  makeAutocompleteEntry,
  matchEntityPickerQuery,
  searchAutocompleteEntries,
} from "../src/guides/guideAutocomplete.ts";

const SAMPLE_ENTRIES = [
  makeAutocompleteEntry({
    token: "[[gem:lightning-arrow]]",
    kind: "gem",
    name: "Lightning Arrow",
    ko: "번개 화살",
    sub: "스킬 젬",
    priorityHint: 24,
  }),
  makeAutocompleteEntry({
    token: "[[gem:lightning-rod]]",
    kind: "gem",
    name: "Lightning Rod",
    ko: "피뢰침",
    sub: "스킬 젬",
    priorityHint: 24,
  }),
  makeAutocompleteEntry({
    token: "[[gem:lightning-conduit]]",
    kind: "gem",
    name: "Lightning Conduit",
    ko: "번개 전이",
    sub: "스킬 젬",
    priorityHint: 24,
  }),
  makeAutocompleteEntry({
    token: "[[gem:decompose]]",
    kind: "gem",
    name: "Decompose",
    ko: "부패",
    sub: "스킬 젬",
    priorityHint: 24,
  }),
  makeAutocompleteEntry({
    token: "[[gem:decay-support]]",
    kind: "gem",
    name: "Decay",
    ko: "부패",
    sub: "보조 젬",
    priorityHint: 12,
  }),
  makeAutocompleteEntry({
    token: "[[item:deaths-harp]]",
    kind: "item",
    name: "Death's Harp",
    ko: "죽음의 하프",
    sub: "이중 현 활",
    priorityHint: 20,
  }),
  makeAutocompleteEntry({
    token: "[[item:ab-aeterno]]",
    kind: "item",
    name: "Ab Aeterno",
    ko: "아브 아이테르노",
    sub: "장화",
    priorityHint: 20,
  }),
  makeAutocompleteEntry({
    token: "[[passive:12345@1_0]]",
    kind: "passive",
    name: "Blur",
    ko: "흐릿함",
    sub: "주요 · #12345",
    priorityHint: 10,
  }),
];

test("한글 자모 분해와 초성 추출은 겹모음·겹받침 조합 중에도 전방 일치를 유지한다", () => {
  const full = decomposeHangulJamo("번개 화살");
  const composing1 = decomposeHangulJamo("번개홧");
  const composing2 = decomposeHangulJamo("번개화사");
  assert.equal(full.startsWith(composing1), true);
  assert.equal(full.startsWith(composing2), true);
  assert.equal(extractChosung("번개 화살"), "ㅂㄱㅎㅅ");
});

test("자연어 입력 '번개화살'·'번개홧'·'번개 화'는 정확한 UTF-16 오프셋으로 '번개 화살'을 찾는다", () => {
  // 1) 붙여 쓴 '번개화살'
  const text1 = "주력 스킬은 번개화살";
  const res1 = detectAutocompleteContext(text1, text1.length, text1.length, SAMPLE_ENTRIES);
  assert.ok(res1);
  assert.equal(res1.mode, "natural");
  assert.equal(text1.slice(res1.replaceStart, res1.replaceEnd), "번개화살");
  assert.equal(res1.matches[0].entry.token, "[[gem:lightning-arrow]]");

  // 2) 한글 IME 조합 중간 음절 '번개홧' (깜빡임 방지)
  const text2 = "초반부터 번개홧";
  const res2 = detectAutocompleteContext(text2, text2.length, text2.length, SAMPLE_ENTRIES);
  assert.ok(res2);
  assert.equal(text2.slice(res2.replaceStart, res2.replaceEnd), "번개홧");
  assert.equal(res2.matches[0].entry.token, "[[gem:lightning-arrow]]");

  // 3) 띄어쓰기 포함 다중 단어 '번개 화' (최장 매칭 구간 선택)
  const text3 = "저는 번개 화";
  const res3 = detectAutocompleteContext(text3, text3.length, text3.length, SAMPLE_ENTRIES);
  assert.ok(res3);
  assert.equal(text3.slice(res3.replaceStart, res3.replaceEnd), "번개 화");
  assert.equal(res3.matches[0].entry.token, "[[gem:lightning-arrow]]");
});

test("조사 '을'이 붙은 '번개화살을'은 조사를 보존하고, 본래 '이'로 끝나는 '번개 전이'는 훼손하지 않는다", () => {
  // 조사 보존
  const text1 = "액트에서는 번개화살을 씁니다";
  const caret1 = "액트에서는 번개화살을".length;
  const res1 = detectAutocompleteContext(text1, caret1, caret1, SAMPLE_ENTRIES);
  assert.ok(res1);
  assert.equal(res1.trailingParticle, "을");
  const replaced =
    text1.slice(0, res1.replaceStart) + res1.matches[0].entry.token + text1.slice(res1.replaceEnd);
  assert.equal(replaced, "액트에서는 [[gem:lightning-arrow]]을 씁니다");

  // 본래 '이'로 끝나는 스킬명은 조사로 오인해 자르지 않는다
  const text2 = "보스전은 번개전이";
  const res2 = detectAutocompleteContext(text2, text2.length, text2.length, SAMPLE_ENTRIES);
  assert.ok(res2);
  assert.equal(res2.trailingParticle, "");
  assert.equal(text2.slice(res2.replaceStart, res2.replaceEnd), "번개전이");
  assert.equal(res2.matches[0].entry.token, "[[gem:lightning-conduit]]");
});

test("명시적 [[ 트리거는 초성('ㅂㄱㅎㅅ')·영문·동명이인('부패' 2건)을 모두 정확히 반환한다", () => {
  // 초성 검색
  const t1 = "추천 [[ㅂㄱㅎㅅ";
  const r1 = detectAutocompleteContext(t1, t1.length, t1.length, SAMPLE_ENTRIES);
  assert.ok(r1);
  assert.equal(r1.mode, "explicit");
  assert.equal(t1.slice(r1.replaceStart, r1.replaceEnd), "[[ㅂㄱㅎㅅ");
  assert.equal(r1.matches[0].entry.token, "[[gem:lightning-arrow]]");

  // 영문 공백 포함 검색
  const t2 = "[[lightning ar";
  const r2 = detectAutocompleteContext(t2, t2.length, t2.length, SAMPLE_ENTRIES);
  assert.ok(r2);
  assert.equal(r2.matches[0].entry.token, "[[gem:lightning-arrow]]");

  // 한글 동명이인 2건('부패' = Decompose / Decay) 모두 노출
  const t3 = "[[부패";
  const r3 = detectAutocompleteContext(t3, t3.length, t3.length, SAMPLE_ENTRIES);
  assert.ok(r3);
  const tokens = r3.matches.map((m) => m.entry.token);
  assert.equal(tokens.includes("[[gem:decompose]]"), true);
  assert.equal(tokens.includes("[[gem:decay-support]]"), true);
});

test("제외 문맥(이미 닫힌 [[...]], 인라인 코드, URL, 1글자, 초성 자연어, 단어 중간 커서)에서는 자동 팝업하지 않는다", () => {
  const closed = "[[gem:lightning-arrow]]";
  assert.equal(detectAutocompleteContext(closed, 10, 10, SAMPLE_ENTRIES), null);

  const inlineCode = "`번개화살`";
  assert.equal(detectAutocompleteContext(inlineCode, 5, 5, SAMPLE_ENTRIES), null);

  const url = "https://example.com/lightning";
  assert.equal(detectAutocompleteContext(url, url.length, url.length, SAMPLE_ENTRIES), null);

  const oneChar = "번";
  assert.equal(detectAutocompleteContext(oneChar, 1, 1, SAMPLE_ENTRIES), null);

  const naturalChosung = "ㅋㅋ";
  assert.equal(detectAutocompleteContext(naturalChosung, 2, 2, SAMPLE_ENTRIES), null);

  // 커서가 단어 중간에 있으면 자연어 팝업 억제
  const midWord = "번개화살입니다";
  assert.equal(detectAutocompleteContext(midWord, 4, 4, SAMPLE_ENTRIES), null);

  // 선택 영역이 있으면 억제
  assert.equal(detectAutocompleteContext("번개화살", 0, 4, SAMPLE_ENTRIES), null);
});

test("스냅샷 미캡처 단계에서는 slot/skill 422 오류 토큰을 생성하지 않고 현재 빌드 부스트만 적용한다", () => {
  const liveState = {
    game: "poe2",
    slots: [
      { name: "Weapon 1", item: { name: "Death's Harp", title: "Death's Harp", baseName: "Dualstring Bow", iconUrl: "/w.png" } },
    ],
    skills: {
      mainSocketGroup: 1,
      groups: [
        {
          index: 1,
          enabled: true,
          mainActiveSkill: 1,
          label: "주력",
          gems: [{ name: "Lightning Arrow", support: false, iconUrl: "/la.png" }],
        },
      ],
    },
    tree: { allocatedIds: [12345] },
  };

  // 미캡처(snapshot = null): stageEntries는 반드시 비어 있어야 422 stage_has_no_snapshot 방지
  const uncaptured = buildStageAutocompleteOverlay({
    game: "poe2",
    stageId: "stage-1",
    snapshot: null,
    liveState,
  });
  assert.equal(uncaptured.stageEntries.length, 0);
  assert.equal(uncaptured.boostedNames.has("lightningarrow"), true);
  assert.equal(uncaptured.boostedNames.has("deathsharp"), true);
  assert.equal(uncaptured.boostedNodeIds.has(12345), true);

  // 캡처 완료(snapshot 존재): 안전한 slot/skill 참조 발급
  const captured = buildStageAutocompleteOverlay({
    game: "poe2",
    stageId: "stage-1",
    snapshot: { ...liveState, snapshotId: "snap-1", treeVersion: "1_0" },
    liveState,
  });
  const tokens = captured.stageEntries.map((e) => e.token);
  assert.equal(tokens.includes("[[slot:stage-1/Weapon 1]]"), true);
  assert.equal(tokens.includes("[[skill:stage-1/1]]"), true);
});

test("정적 인덱스 빌더는 일반 소형 패시브(normal)를 제외하고 주요/핵심 노드만 색인한다", () => {
  const entries = buildStaticAutocompleteIndex({
    game: "poe2",
    treeLayout: {
      game: "poe2",
      treeVersion: "1_0",
      nodes: [
        { id: 1, name: "Dexterity", type: "Normal", stats: ["+5 to Dexterity"] },
        { id: 2, name: "Blur", type: "Notable", stats: [] },
        { id: 3, name: "Chaos Inoculation", type: "Keystone", stats: [] },
        { id: 4, name: "Jewel Socket", type: "Socket", stats: [] },
      ],
    },
  });
  assert.deepEqual(
    entries.map((e) => e.token),
    ["[[passive:2@1_0]]", "[[passive:3@1_0]]"],
  );
});

test("모달 피커 공용 매처도 '번개화살' 공백 무시·자모·초성 검색을 지원하고 토큰 추출이 정확하다", () => {
  const candidate = {
    name: "Lightning Arrow",
    ko: "번개 화살",
    text: "lightning arrow 번개 화살 bow attack",
  };
  assert.ok(matchEntityPickerQuery(candidate, "번개화살") >= 800);
  assert.ok(matchEntityPickerQuery(candidate, "번개홧") >= 700);
  assert.ok(matchEntityPickerQuery(candidate, "ㅂㄱㅎㅅ") >= 300);

  const tokens = extractGuideTokens("무기 [[item:deaths-harp]]와 [[gem:lightning-arrow]] 및 [[item:deaths-harp]]");
  assert.deepEqual(tokens, ["[[item:deaths-harp]]", "[[gem:lightning-arrow]]"]);
});

test("5,000건 정적 후보 선형 스캔 성능은 수 밀리초 이내에 완료된다", () => {
  const bulk = [...SAMPLE_ENTRIES];
  for (let i = 0; i < 5000; i += 1) {
    bulk.push(
      makeAutocompleteEntry({
        token: `[[item:synthetic-${i}]]`,
        kind: "item",
        name: `Synthetic Relic ${i}`,
        ko: `합성 유물 ${i}`,
        sub: "유니크",
      }),
    );
  }
  const t0 = performance.now();
  const hits = searchAutocompleteEntries(bulk, "번개화살", { mode: "natural", limit: 6 });
  const elapsed = performance.now() - t0;
  assert.equal(hits[0].entry.token, "[[gem:lightning-arrow]]");
  assert.ok(elapsed < 50, `선형 스캔이 예상보다 느림: ${elapsed.toFixed(2)}ms`);
});
