// PoB 공유코드·외부 공유 URL·XML·.build·아이템 클립보드 입력 판별 및 B-1 오류 사유 포맷 회귀 테스트
import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import {
  BuildInputError,
  detectBuildInputKind,
  detectBuildInputWarning,
  detectExternalUrlBadge,
  multilineBuildPaste,
  resolveBuildImportPayload,
} from "../src/buildInput.ts";
import { ApiError, formatApiError, formatItemNormalizationReason } from "../src/api.ts";

test("resolveBuildImportPayload: #pob/#build 해시, XML, .build JSON 우선권을 유지한다", () => {
  const hashCode = "eNrtW2tv2zYQ_SuG-1234567890ABCDEF";
  assert.deepEqual(
    resolveBuildImportPayload(`https://pobagent.com/#pob=${hashCode}`, { mode: "code" }),
    { code: hashCode, game: "auto" },
  );
  assert.deepEqual(
    resolveBuildImportPayload(`https://pobagent.com/#build=${hashCode}`, { mode: "url" }),
    { code: hashCode, game: "auto" },
  );
  assert.equal(detectBuildInputKind(`https://pobagent.com/#pob=${hashCode}`), "share-url");

  // 내부 노트에 URL·해시가 포함된 XML 및 .build JSON이 code/문장+URL로 오탐되지 않아야 한다.
  const xmlWithUrl = `<PathOfBuilding>\n  <Notes>참고: https://pobb.in/abc1234</Notes>\n</PathOfBuilding>`;
  assert.deepEqual(resolveBuildImportPayload(xmlWithUrl, { mode: "code" }), {
    xml: xmlWithUrl,
    game: "auto",
  });
  const xmlWithHash = `<PathOfBuilding><Notes>https://a.invalid/#pob=abc123456789012345</Notes></PathOfBuilding>`;
  assert.equal(detectBuildInputKind(xmlWithHash), "xml");
  assert.deepEqual(resolveBuildImportPayload(xmlWithHash, { mode: "code" }), {
    xml: xmlWithHash,
    game: "auto",
  });
  const buildJsonWithLink = JSON.stringify({
    name: "Test",
    link: "https://poe.ninja/poe2/builds/test",
    passives: [1, 2],
  });
  assert.deepEqual(resolveBuildImportPayload(buildJsonWithLink, { mode: "code" }), {
    xml: buildJsonWithLink,
    game: "auto",
  });
});

test("resolveBuildImportPayload: 코드 탭의 승인 URL과 스킴 생략 단일 링크를 URL 임포트로 라우팅한다", () => {
  assert.deepEqual(
    resolveBuildImportPayload("https://pobb.in/AbCd1234", { mode: "code", game: "poe2" }),
    { url: "https://pobb.in/AbCd1234", game: "poe2" },
  );
  assert.deepEqual(
    resolveBuildImportPayload("pobb.in/AbCd1234", { mode: "code" }),
    { url: "https://pobb.in/AbCd1234", game: "auto" },
  );
  assert.deepEqual(
    resolveBuildImportPayload("www.poe.ninja/poe2/pob/abc1234", { mode: "auto" }),
    { url: "https://www.poe.ninja/poe2/pob/abc1234", game: "auto" },
  );
  assert.deepEqual(
    resolveBuildImportPayload("https://poe.ninja/POE1/POB/RAW/AbCd_1234", { mode: "url" }),
    { url: "https://poe.ninja/POE1/POB/RAW/AbCd_1234", game: "auto" },
  );
  assert.deepEqual(
    resolveBuildImportPayload("https://poe2.ninja/pob/abc1234", { mode: "auto" }),
    { url: "https://poe2.ninja/pob/abc1234", game: "auto" },
  );
  assert.equal(detectBuildInputKind("pobb.in/AbCd1234"), "url");
  assert.equal(detectBuildInputKind("https://poe.ninja/poe2/pob/abc1234"), "url");
  assert.equal(detectBuildInputWarning("https://poe.ninja/poe2/pob/abc1234", { isKo: true }), null);
  assert.equal(detectExternalUrlBadge("poe.ninja/poe2/pob/abc1234"), "poe.ninja");
  assert.equal(detectExternalUrlBadge("pobb.in/AbCd1234"), "pobb.in");
});

test("poe.ninja 캐릭터·프로필·빌드 목록·루트 링크는 배지를 띄우지 않고 즉시 선제 안내한다", () => {
  const characterUrls = [
    "https://poe.ninja/poe2/builds/dawn/character/acct/hero",
    "https://poe.ninja/poe1/profile/acct/character/hero",
    "poe.ninja/builds/settlers/character/acct/hero",
    "https://poe.ninja/poe2/pob/raw/overview/code",
  ];
  for (const url of characterUrls) {
    assert.equal(detectBuildInputKind(url), "invalid-url", url);
    assert.equal(detectExternalUrlBadge(url), "", url);
    const warnKo = detectBuildInputWarning(url, { isKo: true });
    assert.equal(warnKo?.code, "invalid_poe_ninja_url", url);
    assert.match(warnKo?.message ?? "", /Copy PoB code/);
    assert.match(warnKo?.message ?? "", /캐릭터 페이지/);
    const warnEn = detectBuildInputWarning(url, { lang: "en" });
    assert.match(warnEn?.message ?? "", /Copy PoB code/);
    assert.match(warnEn?.message ?? "", /character page/i);
    const warnJa = detectBuildInputWarning(url, { lang: "ja" });
    assert.match(warnJa?.message ?? "", /Copy PoB code/);
    assert.throws(
      () => resolveBuildImportPayload(url, { mode: "code", isKo: true }),
      (err) => err instanceof BuildInputError && err.code === "invalid_poe_ninja_url",
    );
  }

  for (const listUrl of ["https://poe.ninja/poe2/builds/dawn", "https://poe.ninja/builds/settlers"]) {
    assert.equal(detectBuildInputKind(listUrl), "invalid-url");
    assert.match(detectBuildInputWarning(listUrl, { isKo: true })?.message ?? "", /빌드 목록/);
    assert.throws(
      () => resolveBuildImportPayload(listUrl, { mode: "url", isKo: true }),
      (err) => err instanceof BuildInputError && err.code === "invalid_poe_ninja_url",
    );
  }

  for (const otherUrl of ["https://poe.ninja", "https://poe.ninja/poe2/pob/", "https://poe.ninja/poe2//pob/abc1234"]) {
    assert.equal(detectBuildInputKind(otherUrl), "invalid-url");
    assert.match(detectBuildInputWarning(otherUrl, { isKo: true })?.message ?? "", /\/pob\//);
    assert.throws(
      () => resolveBuildImportPayload(otherUrl, { mode: "auto", isKo: true }),
      (err) => err instanceof BuildInputError && err.code === "invalid_poe_ninja_url",
    );
  }
});

test("스킴 생략 링크의 앞 구분자를 단독 URL이나 다른 호스트의 일부로 혼동하지 않는다", () => {
  for (const input of ["(pobb.in/abc)", "링크:pobb.in/abc", ",pobb.in/abc", "pobb.in/abc,pobb.in/def"]) {
    assert.throws(
      () => resolveBuildImportPayload(input),
      (err) => err instanceof BuildInputError && err.code === "multiple_or_prose_url",
    );
  }
  for (const input of ["xpobb.in/abc", "x-pobb.in/abc", "x.pobb.in/abc"]) {
    assert.throws(
      () => resolveBuildImportPayload(input, { mode: "url" }),
      (err) => err instanceof BuildInputError && err.code === "url_required",
    );
  }
});

test("resolveBuildImportPayload: 문장+링크·복수 링크·아이템 클립보드·미지원 호스트는 요청 전 안내한다", () => {
  assert.throws(
    () =>
      resolveBuildImportPayload("이 빌드 봐주세요 https://pobb.in/AbCd1234", {
        mode: "auto",
        isKo: true,
      }),
    (err) => err instanceof BuildInputError && err.code === "multiple_or_prose_url",
  );
  assert.throws(
    () =>
      resolveBuildImportPayload("https://pobb.in/AbCd1234\nhttps://pobb.in/EfGh5678", {
        mode: "url",
        isKo: false,
      }),
    (err) => err instanceof BuildInputError && err.code === "multiple_or_prose_url",
  );
  assert.throws(
    () =>
      resolveBuildImportPayload("https://pobb.in/abc1234,https://pobb.in/efgh5678", {
        mode: "auto",
        isKo: true,
      }),
    (err) => err instanceof BuildInputError && err.code === "multiple_or_prose_url",
  );
  assert.throws(
    () =>
      resolveBuildImportPayload("링크:https://pobb.in/abc1234", {
        mode: "auto",
        isKo: true,
      }),
    (err) => err instanceof BuildInputError && err.code === "multiple_or_prose_url",
  );
  assert.throws(
    () =>
      resolveBuildImportPayload("https://a.invalid/#build=1234567890abcdef https://pobb.in/abcdefgh", {
        mode: "auto",
        isKo: true,
      }),
    (err) => err instanceof BuildInputError && err.code === "multiple_or_prose_url",
  );
  assert.throws(
    () =>
      resolveBuildImportPayload(
        "아이템 종류: 반지\n아이템 희귀도: 희귀\n폭풍의 고리\n루비 반지",
        { mode: "code", isKo: true },
      ),
    (err) => err instanceof BuildInputError && err.code === "item_clipboard" && err.message.includes("장비"),
  );
  assert.throws(
    () =>
      resolveBuildImportPayload("https://www.pathofexile.com/account/view-profile/foo", {
        mode: "auto",
        isKo: true,
      }),
    (err) => err instanceof BuildInputError && err.code === "unsupported_url",
  );
  assert.throws(
    () => resolveBuildImportPayload("eNrtRawCodeOnly", { mode: "url", isKo: true }),
    (err) => err instanceof BuildInputError && err.code === "url_required",
  );
  // 일반 PoB 공유코드는 코드 탭/자동 모드에서 그대로 code 필드로 통과한다.
  assert.deepEqual(
    resolveBuildImportPayload("eNrtRawCodeOnly1234567890", { mode: "code" }),
    { code: "eNrtRawCodeOnly1234567890", game: "auto" },
  );
});

test("formatApiError / formatItemNormalizationReason: B-1 reasonCode 한·영 안내와 기존 폴백을 구분한다", () => {
  const partialErr = new ApiError("blocked", 400, "item_normalization_blocked", {
    normalization: {
      status: "blocked",
      reasonCode: "partial_item_copy",
      unresolvedLines: ["Dread Knot", "루비 반지"],
    },
  });
  const partialKo = formatApiError(partialErr, true);
  assert.match(partialKo, /일부만 복사/);
  assert.match(partialKo, /Ctrl\+C/);
  assert.match(formatApiError(partialErr, false), /Ctrl\+C/);

  const singleErr = new ApiError("blocked", 400, "item_normalization_blocked", {
    normalization: {
      status: "blocked",
      reasonCode: "single_mod_line",
      unresolvedLines: ["모든 주문 스킬 레벨 +3"],
    },
  });
  assert.match(formatApiError(singleErr, true), /옵션 한 줄만으로는 장착할 수 없습니다/);
  assert.match(formatApiError(singleErr, false), /single modifier line/i);

  // reasonCode가 없는 기존 차단 오류는 미해결 줄 요약을 유지한다.
  assert.equal(formatItemNormalizationReason(undefined, true), null);
  const genericErr = new ApiError("blocked", 400, "item_normalization_blocked", {
    normalization: {
      status: "blocked",
      unresolvedLines: ["알 수 없는 줄"],
    },
  });
  assert.match(formatApiError(genericErr, true), /알 수 없는 줄/);
});

// 운영 xml_item_dropped(23개 중 21개 누락)의 원인: 첫 화면 한 줄 입력칸이 붙여넣은 XML의 줄바꿈을 공백으로 바꿨다.
const PASTED_XML = [
  '<PathOfBuilding2>',
  '<Items activeItemSet="1">',
  '<Item id="1">',
  "Rarity: RARE",
  "Grim Keep",
  "Imperial Greathelm",
  "Armour: 862",
  "</Item>",
  "</Items>",
  "</PathOfBuilding2>",
].join("\r\n");

test("multilineBuildPaste: 줄바꿈이 있는 붙여넣기만 원문 그대로 보관한다", () => {
  assert.equal(multilineBuildPaste(PASTED_XML), PASTED_XML);
  assert.equal(multilineBuildPaste("eNrtW2tv2zYQ\neNrtW2tv"), "eNrtW2tv2zYQ\neNrtW2tv");
  assert.equal(multilineBuildPaste("eNrtW2tv2zYQ_SuG"), null);
  assert.equal(multilineBuildPaste("https://pobb.in/abc1234"), null);
  // 보관한 원문으로 만든 가져오기 요청은 아이템 줄을 그대로 보낸다.
  const payload = resolveBuildImportPayload(PASTED_XML, { mode: "auto" });
  assert.match(payload.xml, /Rarity: RARE\r\nGrim Keep\r\nImperial Greathelm/);
});

test("첫 화면 검색창은 여러 줄 붙여넣기를 multilineBuildPaste로 받아 줄바꿈을 지킨다", () => {
  const src = fs.readFileSync(new URL("../src/components/HeroIndex.tsx", import.meta.url), "utf8");
  const input = src.slice(src.indexOf('className="omnibox-input"'), src.indexOf("onFocus={() => setOmniboxFocused(true)}"));
  assert.match(input, /onPaste=\{\(e\) => \{/);
  assert.match(input, /multilineBuildPaste\(e\.clipboardData\.getData\("text\/plain"\)\)/);
  assert.match(input, /e\.preventDefault\(\);\s*setQuery\(multiline\);/);
});

test("formatApiError: 줄바꿈이 사라진 XML 거절은 원인과 다시 넣는 방법을 알려 준다", () => {
  const serverMessage = "빌드 XML의 아이템 23개 중 21개에서 줄바꿈이 사라져 Path of Building이 읽을 수 없습니다.";
  const err = new ApiError(serverMessage, 400, "build_item_text_flattened");
  assert.equal(formatApiError(err, true), serverMessage);
  assert.match(formatApiError(err, false), /lost its line breaks.*share code or attach the XML file/);
});
