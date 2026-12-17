import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

import {
  API_TOKEN_DEFAULT_EXPIRY_DAYS,
  API_TOKEN_EXPIRY_CHOICES,
  API_TOKEN_NAME_MAX,
  MCP_KEY_ENV,
  MCP_URL_ENV,
  apiTokenErrorText,
  apiTokenLimitReached,
  apiTokenScopeLabel,
  apiTokenState,
  checkApiTokenName,
  countActiveApiTokens,
  formatApiTokenDate,
  mcpEnvSnippet,
} from "../src/components/accountTokens.ts";

// 계정 개인 접근 토큰(PAT) 탭: 서버 계약(/api/me/api-tokens)과 같은 규칙과, 발급·한도·만료·폐기 확인 상태의 화면을 검증한다.

const NOW = Date.UTC(2026, 11, 17, 3, 0, 0);
const DAY = 24 * 60 * 60 * 1000;
const PLAIN = "pob_pat_a1B2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8s9t0u1v2w"; // 51자 평문 형식(테스트 값)
const ORIGIN = "https://pobagent.example";

function token(id, overrides = {}) {
  return {
    tokenId: id,
    name: `token ${id}`,
    prefix: `pob_pat_${id.padEnd(6, "x").slice(0, 6)}`,
    scopes: ["guides:write"],
    createdAt: NOW - 10 * DAY,
    lastUsedAt: null,
    expiresAt: NOW + 30 * DAY,
    ...overrides,
  };
}

let server, AccountTokensView, AccountTokensPanel, MyBuildsDrawer, hadWindow, prevWindow;
before(async () => {
  hadWindow = "window" in globalThis;
  prevWindow = globalThis.window;
  if (!hadWindow) {
    globalThis.window = {
      matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
      localStorage: { getItem: () => null, setItem() {} },
      location: { origin: ORIGIN, pathname: "/", search: "" },
    };
  }
  server = await createServer({
    root: fileURLToPath(new URL("../", import.meta.url)),
    configFile: false,
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  ({ AccountTokensView, AccountTokensPanel } = await server.ssrLoadModule(
    "/src/components/AccountTokensPanel.tsx",
  ));
  ({ MyBuildsDrawer } = await server.ssrLoadModule("/src/components/AccountMenu.tsx"));
});
after(async () => {
  await server?.close();
  if (!hadWindow) {
    delete globalThis.window;
  } else {
    globalThis.window = prevWindow;
  }
});

const noop = () => {};
function renderView(overrides = {}) {
  return renderToStaticMarkup(
    h(AccountTokensView, {
      lang: "ko",
      now: NOW,
      origin: ORIGIN,
      tokens: [],
      maxTokens: 5,
      loading: false,
      loadError: null,
      nameDraft: "",
      expiryDays: API_TOKEN_DEFAULT_EXPIRY_DAYS,
      creating: false,
      createError: null,
      created: null,
      copied: null,
      confirmRevokeId: null,
      revokingId: null,
      revokeError: null,
      onNameChange: noop,
      onExpiryChange: noop,
      onCreate: noop,
      onCopy: noop,
      onDismissCreated: noop,
      onRefresh: noop,
      onAskRevoke: noop,
      onRevoke: noop,
      ...overrides,
    }),
  );
}

const submitButton = (html) => html.match(/<button type="submit"[^>]*>/)?.[0] ?? "";

test("토큰 이름은 서버(_normalize_pat_name)와 같이 공백을 합치고 1..40 코드 포인트, 제어 문자 불가로 검사한다", () => {
  assert.deepEqual(checkApiTokenName("  Claude Desktop  "), { ok: true, name: "Claude Desktop" });
  assert.deepEqual(checkApiTokenName("   "), { ok: false, reason: "empty" });
  // Python str.split()처럼 탭·줄바꿈·\x1c-\x1f·\x85도 공백으로 보고 연속 공백을 하나로 합친다.
  assert.deepEqual(checkApiTokenName("Claude \t\n Desktop"), { ok: true, name: "Claude Desktop" });
  assert.deepEqual(checkApiTokenName("a\u001cb\u0085c"), { ok: true, name: "a b c" });
  assert.deepEqual(checkApiTokenName(" \t\n "), { ok: false, reason: "empty" });
  // 공백이 아닌 제어 문자(코드 포인트 32 미만, 127)는 막는다.
  assert.deepEqual(checkApiTokenName("a\u0007b"), { ok: false, reason: "control_char" });
  assert.deepEqual(checkApiTokenName("a\u007fb"), { ok: false, reason: "control_char" });
  // \ufeff는 Python에서 공백이 아니므로 잘리지 않는다.
  assert.deepEqual(checkApiTokenName("\ufeffkey"), { ok: true, name: "\ufeffkey" });
  // 40자 판단은 공백을 합친 뒤에 한다.
  assert.equal(checkApiTokenName(`${"x".repeat(20)}     ${"y".repeat(19)}`).ok, true);
  // 이모지 40개는 UTF-16으로 80단위지만 코드 포인트로는 40자라 허용된다.
  const emoji40 = "\u{1F511}".repeat(API_TOKEN_NAME_MAX);
  assert.equal(emoji40.length, 80);
  assert.equal(checkApiTokenName(emoji40).ok, true);
  assert.deepEqual(checkApiTokenName("x".repeat(API_TOKEN_NAME_MAX + 1)), {
    ok: false,
    reason: "too_long",
  });
});

test("만료 선택지는 30/90/180일과 만료 없음이고, 기본값은 그중 하나다", () => {
  assert.deepEqual([...API_TOKEN_EXPIRY_CHOICES], [30, 90, 180, null]);
  assert.ok(API_TOKEN_EXPIRY_CHOICES.includes(API_TOKEN_DEFAULT_EXPIRY_DAYS));
});

test("만료 시각이 지난 토큰만 만료로 보고, 한도는 활성 토큰 수로 판단한다", () => {
  const tokens = [
    token("aaa"),
    token("bbb", { expiresAt: null }),
    token("ccc", { expiresAt: NOW - 1 }),
    token("ddd", { expiresAt: NOW - 5 * DAY }),
  ];
  assert.equal(apiTokenState(tokens[0], NOW), "active");
  assert.equal(apiTokenState(tokens[1], NOW), "active");
  assert.equal(apiTokenState(tokens[2], NOW), "expired");
  // 서버는 expires_at > now 인 토큰만 활성으로 센다. 정확히 지금 만료되는 토큰은 만료다.
  assert.equal(apiTokenState({ expiresAt: NOW }, NOW), "expired");
  assert.equal(apiTokenState({ expiresAt: NOW + 1 }, NOW), "active");
  assert.equal(countActiveApiTokens(tokens, NOW), 2);
  assert.equal(apiTokenLimitReached(tokens, 2, NOW), true);
  assert.equal(apiTokenLimitReached(tokens, 3, NOW), false);
});

test("권한 라벨은 guides:write만 번역하고 모르는 값은 원문을 보인다", () => {
  assert.equal(apiTokenScopeLabel("guides:write", "ko"), "가이드 작성·발행");
  assert.equal(apiTokenScopeLabel("guides:write", "en"), "Guides write");
  assert.equal(apiTokenScopeLabel("guides:write", "ja"), "ガイド作成・公開");
  assert.equal(apiTokenScopeLabel("guides:write", "zh-tw"), "Guides write");
  assert.equal(apiTokenScopeLabel("builds:read", "ko"), "builds:read");
});

test("토큰 API 오류 code는 3개 언어 문구로 바꾸고, 공통 code는 공통 포맷터에 넘긴다", () => {
  for (const code of [
    "token_limit_reached",
    "token_not_found",
    "cookie_auth_required",
    "account_suspended",
    "cross_origin",
  ]) {
    for (const lang of ["ko", "en", "ja"]) {
      const text = apiTokenErrorText(code, lang, 5);
      assert.equal(typeof text, "string", `${code}/${lang}`);
      assert.ok(text.length > 0);
      assert.equal(/[가-힣]/.test(text), lang === "ko", `${code}/${lang} 언어 누수`);
    }
  }
  assert.match(apiTokenErrorText("token_limit_reached", "ko", 5), /최대 5개/);
  for (const code of [undefined, "auth_required", "invalid_input", "rate_limited"]) {
    assert.equal(apiTokenErrorText(code, "ko", 5), null);
  }
});

test("MCP 환경변수 예시는 사이트 origin과 평문 토큰을 Track B와 같은 이름으로 담는다", () => {
  assert.equal(MCP_URL_ENV, "POB_AGENT_URL");
  assert.equal(MCP_KEY_ENV, "POB_AGENT_API_KEY");
  assert.equal(
    mcpEnvSnippet(ORIGIN, PLAIN),
    `POB_AGENT_URL=${ORIGIN}\nPOB_AGENT_API_KEY=${PLAIN}`,
  );
});

test("날짜는 언어와 무관한 YYYY-MM-DD로 표시한다", () => {
  assert.equal(formatApiTokenDate(new Date(2026, 0, 5, 13, 0).getTime()), "2026-01-05");
});

test("목록은 활성·만료 상태, prefix, 권한을 보이고 한도 배지는 활성 수만 센다", () => {
  const html = renderView({
    tokens: [
      token("abc123", { name: "Claude Desktop", lastUsedAt: NOW - DAY }),
      token("zzz999", { name: "Old laptop", expiresAt: NOW - DAY }),
    ],
  });
  assert.match(html, /Claude Desktop/);
  assert.match(html, /account-tokens-state is-active[^>]*>활성</);
  assert.match(html, /account-tokens-state is-expired[^>]*>만료됨</);
  assert.match(html, /pob_pat_abc123…/);
  assert.match(html, /가이드 작성·발행/);
  assert.match(html, /<span class="pill"[^>]*>1 \/ 5<\/span>/);
  // 발급 직후가 아니면 평문 영역은 없다.
  assert.doesNotMatch(html, /account-tokens-reveal/);
  assert.doesNotMatch(html, /POB_AGENT_API_KEY/);
});

test("발급 직후에는 평문 토큰을 한 번 보여 주고, 다시 볼 수 없다는 경고와 MCP 환경변수 예시를 함께 보인다", () => {
  const meta = token("a1B2c3", { name: "Claude Desktop" });
  const html = renderView({ tokens: [meta], created: { token: PLAIN, meta } });
  assert.match(html, new RegExp(`<input[^>]*readOnly=""[^>]*value="${PLAIN}"`));
  assert.match(html, /autoComplete="off"/);
  assert.match(html, /한 번만 표시됩니다/);
  assert.match(html, /닫으면 다시 볼 수 없으니/);
  assert.match(html, new RegExp(`POB_AGENT_URL=${ORIGIN.replace(/\./g, "\\.")}\\nPOB_AGENT_API_KEY=${PLAIN}`));
});

test("활성 토큰이 한도에 닿으면 발급 버튼을 막고 안내를 보이지만, 만료 토큰은 한도를 막지 않는다", () => {
  const full = Array.from({ length: 5 }, (_, i) => token(`act${i}`));
  const blocked = renderView({ tokens: full, nameDraft: "New token" });
  assert.match(submitButton(blocked), /disabled=""/);
  assert.match(blocked, /활성 토큰은 최대 5개입니다/);

  const withExpired = [...full.slice(0, 4), token("old", { expiresAt: NOW - DAY })];
  const open = renderView({ tokens: withExpired, nameDraft: "New token" });
  assert.doesNotMatch(submitButton(open), /disabled/);
  assert.doesNotMatch(open, /활성 토큰은 최대/);
});

test("이름이 비었거나 규칙에 어긋나면 발급 버튼을 막고, 내용이 있을 때만 이유를 보인다", () => {
  const empty = renderView({ nameDraft: "  " });
  assert.match(submitButton(empty), /disabled=""/);
  assert.doesNotMatch(empty, /account-tokens-error/);

  const control = renderView({ nameDraft: "bad\u0007name" });
  assert.match(submitButton(control), /disabled=""/);
  assert.match(control, /제어 문자를 쓸 수 없습니다/);

  // 목록을 아직 못 불러와 한도를 모를 때도 발급하지 않는다.
  const unknownLimit = renderView({ nameDraft: "ok", maxTokens: null, loading: true });
  assert.match(submitButton(unknownLimit), /disabled=""/);
});

test("폐기는 2단계로 확인하고, 확인 중인 토큰에만 폐기·취소 버튼을 보인다", () => {
  const html = renderView({
    tokens: [token("first1", { name: "First" }), token("second", { name: "Second" })],
    confirmRevokeId: "second",
  });
  assert.equal((html.match(/mybuilds-del-yes/g) ?? []).length, 1);
  assert.match(html, />폐기<\/button>/);
  assert.match(html, /aria-label="First 토큰 폐기"/);
  assert.doesNotMatch(html, /aria-label="Second 토큰 폐기"/);
});

test("목록을 못 불러오면 오류와 다시 시도 버튼을 보인다", () => {
  const html = renderView({ loadError: "Google 로그인이 필요합니다.", maxTokens: null });
  assert.match(html, /토큰 목록을 불러오지 못했습니다/);
  assert.match(html, /Google 로그인이 필요합니다/);
  assert.match(html, />다시 시도</);
});

test("일본어 화면은 일본어 문구를 쓰고 한국어가 섞이지 않는다", () => {
  const meta = token("a1B2c3", { name: "Desktop" });
  const html = renderView({
    lang: "ja",
    tokens: [meta, token("zzz999", { name: "Old", expiresAt: NOW - DAY })],
    created: { token: PLAIN, meta },
    confirmRevokeId: "a1B2c3",
  });
  assert.match(html, /APIトークン/);
  assert.match(html, /期限切れ/);
  assert.match(html, /ガイド作成・公開/);
  assert.match(html, /無効化/);
  assert.doesNotMatch(html, /[가-힣]/);
});

test("패널은 처음 렌더링 때 목록을 불러오는 중으로 시작하고 평문 영역은 없다", () => {
  const html = renderToStaticMarkup(h(AccountTokensPanel, {}));
  assert.match(html, /토큰 목록을 불러오는 중/);
  assert.match(html, /<span class="pill"[^>]*>0 \/ -<\/span>/);
  assert.doesNotMatch(html, /account-tokens-reveal/);
});

test("내 계정 드로어에 API 토큰 탭이 있고, 다른 탭에서는 토큰 패널을 마운트하지 않는다", () => {
  const html = renderToStaticMarkup(
    h(MyBuildsDrawer, {
      open: true,
      auth: {
        enabled: true,
        user: { id: "u1", email: "user@example.test", name: "Tester" },
        buildCount: 0,
        buildLimit: 50,
      },
      builds: [],
      loading: false,
      busy: false,
      onClose: noop,
      onRefresh: noop,
      onOpenBuild: noop,
      onDeleteBuild: async () => {},
      onUpdateNickname: async () => {},
      onLogout: async () => {},
    }),
  );
  assert.match(html, /role="tab" aria-selected="false" class="mybuilds-tab-btn "><svg[^]*?<span>API 토큰<\/span>/);
  assert.doesNotMatch(html, /account-tokens/);
  // 빌드 탭에서는 검색·게임 필터가 그대로 보인다.
  assert.match(html, /mybuilds-filters/);
});
