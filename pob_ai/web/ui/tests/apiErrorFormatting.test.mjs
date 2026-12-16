import assert from "node:assert/strict";
import test from "node:test";
import {
  ApiError,
  formatApiError,
  formatErrorDiagnostic,
  formatItemNormalizationError,
  requestJson,
} from "../src/api.ts";

test("403 및 503 상태 코드는 명시적 code를 우선해 서로 다른 장애를 오분류하지 않는다", () => {
  // 403 origin_forbidden은 공유 빌드 복제 안내가 아니라 출처 보안 안내여야 한다.
  const originKo = formatApiError(new ApiError("요청 출처를 확인할 수 없습니다", 403, "origin_forbidden"), true);
  assert.match(originKo, /출처/);
  assert.doesNotMatch(originKo, /공유된 원본 빌드/);

  const generic403En = formatApiError(new ApiError("Forbidden", 403), false);
  assert.match(generic403En, /permission/i);
  assert.doesNotMatch(generic403En, /Shared source builds/i);

  const readOnlyKo = formatApiError(new ApiError("Read-only", 403, "session_read_only"), true);
  assert.match(readOnlyKo, /공유된 원본 빌드/);

  // 503 session_store_unavailable은 계산 워커 혼잡(server_busy)으로 오안내되면 안 된다.
  const storeKo = formatApiError(
    new ApiError("storage down", 503, "session_store_unavailable", undefined, undefined, undefined, undefined, "tr-503a"),
    true,
  );
  assert.match(storeKo, /빌드 저장소/);
  assert.match(storeKo, /tr-503a/);
  assert.doesNotMatch(storeKo, /PoB 계산 요청/);

  const storeEn = formatApiError(
    new ApiError("storage down", 503, "session_store_unavailable", undefined, undefined, undefined, undefined, "tr-503a"),
    false,
  );
  assert.match(storeEn, /Build storage/i);
  assert.doesNotMatch(storeEn, /[가-힣]/);

  // 503 item_dictionary_unavailable과 i18n_tree_mismatch도 계산 혼잡과 구분되어야 한다.
  const dictKo = formatApiError(new ApiError("dict down", 503, "item_dictionary_unavailable"), true);
  assert.match(dictKo, /번역 사전/);
  assert.doesNotMatch(dictKo, /PoB 계산 요청/);

  const treeMismatchKo = formatApiError(new ApiError("stale", 503, "i18n_tree_mismatch"), true);
  assert.match(treeMismatchKo, /패치 버전/);
  assert.doesNotMatch(treeMismatchKo, /PoB 계산 요청/);
  const treeMismatchEn = formatApiError(new ApiError("stale", 503, "i18n_tree_mismatch"), false);
  assert.match(treeMismatchEn, /game patch/i);
  assert.doesNotMatch(treeMismatchEn, /[가-힣]/);

  // 400 invalid_input은 KO에서 안전한 한국어 상세 설명(룬 검증 등)을 보존하고 EN에서는 누수하지 않는다.
  const detailKo = formatApiError(new ApiError("선택한 룬이 이 슬롯과 호환되지 않습니다", 400, "invalid_input"), true);
  assert.equal(detailKo, "선택한 룬이 이 슬롯과 호환되지 않습니다");
  const detailEn = formatApiError(new ApiError("선택한 룬이 이 슬롯과 호환되지 않습니다", 400, "invalid_input"), false);
  assert.doesNotMatch(detailEn, /[가-힣]/);
});

test("가져오기·엔진 공개 code는 한/영 양쪽에서 정확히 안내하고 원시 Lua 스택이나 한국어 누수를 막는다", () => {
  // 원시 영문/Lua 문자열이 들어와도 한국어·영어 모두 안전 메시지로 치환된다.
  const shareKo = formatApiError(new ApiError("invalid PoB share code", 400, "invalid_share_code"), true);
  assert.match(shareKo, /유효한 PoB 공유 코드가 아닙니다/);

  const luaErr = new ApiError(
    "build_load_failed: In 'OnFrame': Classes/PassiveTreeView.lua:1305: attempt to index local 'circle1' (a nil value) v0.26.0",
    500,
    "build_load_failed",
    undefined,
    undefined,
    undefined,
    undefined,
    "tr-lua99",
  );
  const luaKo = formatApiError(luaErr, true);
  assert.doesNotMatch(luaKo, /PassiveTreeView\.lua|OnFrame|circle1/);
  assert.match(luaKo, /tr-lua99/);

  const luaRaw = formatApiError(
    new ApiError("In 'OnFrame': Classes/Item.lua:42: attempt to index nil", 400),
    false,
  );
  assert.doesNotMatch(luaRaw, /Classes\/Item\.lua/);

  // 영어 모드에서 Mobalytics / poe.ninja / upstream 장애가 한국어로 새지 않아야 한다.
  const mobaEn = formatApiError(
    new ApiError("Mobalytics 가이드 URL은...", 400, "unsupported_guide_url", undefined, undefined, undefined, {
      provider: "mobalytics.gg",
    }),
    false,
  );
  assert.match(mobaEn, /Mobalytics/i);
  assert.doesNotMatch(mobaEn, /[가-힣]/);

  const ninjaEn = formatApiError(
    new ApiError("poe.ninja 캐릭터 주소입니다", 400, "invalid_provider_url", undefined, undefined, undefined, {
      provider: "poe.ninja",
      kind: "character",
    }),
    false,
  );
  assert.match(ninjaEn, /poe\.ninja character/i);
  assert.doesNotMatch(ninjaEn, /[가-힣]/);

  const upstreamKo = formatApiError(
    new ApiError("upstream fail", 502, "upstream_fetch_failed", undefined, undefined, undefined, {
      provider: "poe.ninja",
      upstreamStatus: 503,
    }),
    true,
  );
  assert.match(upstreamKo, /poe\.ninja/);
  assert.match(upstreamKo, /HTTP 503/);
});

test("고급 복사(copyMode=advanced) 차단 시 Ctrl+Alt+C 재시도를 권하지 않고 정확한 대안을 안내한다", () => {
  const adv = formatItemNormalizationError(
    {
      copyMode: "advanced",
      blockCategory: "ambiguous_mod",
      unresolvedLines: ["치명타 확률 22(20-24)% 증가"],
    },
    true,
    "compare",
  );
  assert.match(adv.message, /기본 복사\(Ctrl\+C\)/);
  assert.doesNotMatch(adv.message, /Ctrl\+Alt\+C로 복사/);
  assert.deepEqual(adv.lines, ["치명타 확률 22(20-24)% 증가"]);

  const basic = formatItemNormalizationError(
    {
      copyMode: "basic",
      blockCategory: "unrecognized_mod",
      unresolvedLines: ["알 수 없는 줄"],
    },
    true,
    "equip",
  );
  assert.match(basic.message, /Ctrl\+Alt\+C/);
});

test("requestJson은 200 OK 비JSON(HTML) 응답을 빈 객체 성공으로 통과시키지 않고 invalid_json_response 오류를 던진다", async () => {
  const origFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    new Response("<!doctype html><html><body>Gateway</body></html>", {
      status: 200,
      headers: { "Content-Type": "text/html" },
    });
  try {
    await assert.rejects(
      () => requestJson("/api/health"),
      (err) => err instanceof ApiError && err.code === "invalid_json_response" && err.status === 200,
    );
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("formatErrorDiagnostic은 클립보드 원문이나 한글 배너 문구 없이 안전한 코드·상태·추적 ID만 반환한다", () => {
  const err = new ApiError(
    "일부 한글 옵션을 해석하지 못함 (생명력 최대치 +70)",
    400,
    "item_normalization_blocked",
    { normalization: { blockCategory: "ambiguous_mod", copyMode: "advanced", unresolvedLines: ["생명력 최대치 +70"] } },
    undefined,
    undefined,
    undefined,
    "tr-safe1",
  );
  const diag = formatErrorDiagnostic(err);
  assert.equal(diag, "HTTP 400 code=item_normalization_blocked trace=tr-safe1 block=ambiguous_mod copy=advanced");
  assert.doesNotMatch(diag ?? "", /생명력/);
});

test("invalid_slot은 보조무기 reasonCode·허용 유형·후보 슬롯을 한/영으로 정확히 안내한다", () => {
  const offhandOnlyKo = formatApiError(
    new ApiError("a Dagger (X) cannot go into the Weapon 2 slot", 400, "invalid_slot", {
      slot: "Weapon 2",
      itemType: "Dagger",
      mainHandSlot: "Weapon 1",
      reasonCode: "off_hand_gear_only",
      allowedItemTypes: ["Focus", "Sceptre", "Shield"],
    }),
    true,
  );
  assert.match(offhandOnlyKo, /보조무기/);
  assert.match(offhandOnlyKo, /집중구, 셉터, 방패/);
  assert.doesNotMatch(offhandOnlyKo, /cannot go into/);

  const twoHandKo = formatApiError(
    new ApiError("a Dagger (X) cannot go into the Weapon 2 slot", 400, "invalid_slot", {
      slot: "Weapon 2",
      itemType: "Dagger",
      mainHandSlot: "Weapon 1",
      reasonCode: "two_handed_main_hand",
      allowedItemTypes: [],
    }),
    true,
  );
  assert.match(twoHandKo, /양손 무기/);

  const giantsBloodKo = formatApiError(
    new ApiError("a Dagger (X) cannot go into the Weapon 2 slot", 400, "invalid_slot", {
      slot: "Weapon 2",
      itemType: "Dagger",
      mainHandSlot: "Weapon 1",
      reasonCode: "giants_blood_required",
      allowedItemTypes: [],
    }),
    true,
  );
  assert.match(giantsBloodKo, /거인의 피/);

  const candidatesEn = formatApiError(
    new ApiError("Choose an active slot that accepts this item", 400, "invalid_slot", {
      candidateSlots: ["Weapon 1", "Weapon 2"],
    }),
    false,
  );
  assert.match(candidatesEn, /Weapon 1, Weapon 2/);
  assert.doesNotMatch(candidatesEn, /[가-힣]/);

  const genericSlotKo = formatApiError(
    new ApiError("a Spear (X) cannot go into the Weapon 2 slot", 400, "invalid_slot", {
      slot: "Weapon 2",
      itemType: "Spear",
    }),
    true,
  );
  assert.match(genericSlotKo, /창/);
  assert.match(genericSlotKo, /보조무기/);
});
