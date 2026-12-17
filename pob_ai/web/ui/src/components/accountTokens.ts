// 계정 개인 접근 토큰(PAT) 패널의 순수 규칙: 이름 검증, 만료 선택지, 활성·만료 판정, 한도, 문구, MCP 환경변수 예시.
// 서버 계약(/api/me/api-tokens)과 같은 경계값을 쓰고 React나 API 클라이언트에 의존하지 않아 node --test로 바로 검증한다.

import type { LocaleId } from "../locales/registry";
import type { AuthTokenEntry } from "../types";

/** 서버와 같은 토큰 이름 길이 상한(trim 후 코드 포인트 수). */
export const API_TOKEN_NAME_MAX = 40;

/** 발급 폼의 만료 선택지(일). null은 만료 없음. 서버는 null 또는 정수 1..365를 받는다. */
export const API_TOKEN_EXPIRY_CHOICES: readonly (number | null)[] = [30, 90, 180, null];

/** 발급 폼의 기본 만료 기간(일). */
export const API_TOKEN_DEFAULT_EXPIRY_DAYS = 90;

/** MCP 서버가 읽는 환경변수 이름. pob_ai/agent 쪽 구현과 같은 이름이어야 한다. */
export const MCP_URL_ENV = "POB_AGENT_URL";
export const MCP_KEY_ENV = "POB_AGENT_API_KEY";

/** 서버가 발급 시 고정으로 붙이는 가이드 작성·발행 권한. */
export const GUIDES_WRITE_SCOPE = "guides:write";

export type ApiTokenNameProblem = "empty" | "control_char" | "too_long";

export type ApiTokenNameCheck = { ok: true; name: string } | { ok: false; reason: ApiTokenNameProblem };

export type ApiTokenState = "active" | "expired";

// Python str.split()이 공백으로 보는 문자와 같은 범위(\x1c-\x1f, \x85 포함, JS \s의 U+FEFF는 제외).
const PY_WHITESPACE_RUN_RE = /[\t\n\v\f\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/g;

// 서버(auth_store._normalize_pat_name)가 막는 제어 문자: 코드 포인트 32 미만과 127.
const CONTROL_CHAR_RE = /[\u0000-\u001F\u007F]/;

// 드로어의 기존 tr(ko, en, ja) 규칙과 같다. 그 밖의 언어는 영어를 쓴다.
function pick(lang: LocaleId, ko: string, en: string, ja: string): string {
  return lang === "ko" ? ko : lang === "ja" ? ja : en;
}

/**
 * 서버(auth_store._normalize_pat_name)와 같은 순서와 규칙으로 토큰 이름을 정규화하고 검사한다.
 * 연속 공백(탭·줄바꿈 포함)은 공백 하나로 합치고 앞뒤를 자른 뒤, 비었는지, 40자 초과인지, 제어 문자가 남았는지 본다.
 */
export function checkApiTokenName(raw: string): ApiTokenNameCheck {
  // 합친 뒤 앞뒤에는 공백 하나만 남을 수 있다. JS trim()은 U+FEFF까지 잘라 서버와 달라지므로 쓰지 않는다.
  const name = raw.replace(PY_WHITESPACE_RUN_RE, " ").replace(/^ | $/g, "");
  if (!name) return { ok: false, reason: "empty" };
  // 서버(Python len)와 같게 UTF-16 단위가 아니라 코드 포인트로 센다.
  if ([...name].length > API_TOKEN_NAME_MAX) return { ok: false, reason: "too_long" };
  if (CONTROL_CHAR_RE.test(name)) return { ok: false, reason: "control_char" };
  return { ok: true, name };
}

/** 서버와 같게 만료 시각이 지금이거나 지났으면 만료된 토큰이다. expiresAt이 null이면 만료되지 않는다. */
export function apiTokenState(entry: Pick<AuthTokenEntry, "expiresAt">, now: number): ApiTokenState {
  return entry.expiresAt !== null && entry.expiresAt <= now ? "expired" : "active";
}

/** 한도(maxTokens)는 활성 토큰 수 기준이다. 만료된 토큰은 세지 않는다. */
export function countActiveApiTokens(
  tokens: readonly Pick<AuthTokenEntry, "expiresAt">[],
  now: number,
): number {
  return tokens.filter((entry) => apiTokenState(entry, now) === "active").length;
}

export function apiTokenLimitReached(
  tokens: readonly Pick<AuthTokenEntry, "expiresAt">[],
  maxTokens: number,
  now: number,
): boolean {
  return countActiveApiTokens(tokens, now) >= maxTokens;
}

/** 권한 라벨. 모르는 값은 원문 그대로 보여 준다. */
export function apiTokenScopeLabel(scope: string, lang: LocaleId): string {
  if (scope === GUIDES_WRITE_SCOPE) {
    return pick(lang, "가이드 작성·발행", "Guides write", "ガイド作成・公開");
  }
  return scope;
}

export function apiTokenExpiryLabel(days: number | null, lang: LocaleId): string {
  if (days === null) return pick(lang, "만료 없음", "No expiry", "無期限");
  return pick(lang, `${days}일`, `${days} days`, `${days}日`);
}

export function apiTokenNameProblemText(reason: ApiTokenNameProblem, lang: LocaleId): string {
  switch (reason) {
    case "empty":
      return pick(lang, "토큰 이름을 입력해 주세요.", "Enter a token name.", "トークン名を入力してください。");
    case "control_char":
      return pick(
        lang,
        "토큰 이름에 제어 문자를 쓸 수 없습니다.",
        "Token names cannot contain control characters.",
        "トークン名に制御文字は使えません。",
      );
    case "too_long":
      return pick(
        lang,
        `토큰 이름은 ${API_TOKEN_NAME_MAX}자 이하로 입력해 주세요.`,
        `Token names can be at most ${API_TOKEN_NAME_MAX} characters.`,
        `トークン名は${API_TOKEN_NAME_MAX}文字以内で入力してください。`,
      );
  }
}

/**
 * 토큰 API 전용 오류 code를 현재 언어 문구로 바꾼다.
 * 이 목록에 없는 code(auth_required, invalid_input, 429·5xx 등)는 null을 돌려주고 호출자가 공통 formatApiError를 쓴다.
 */
export function apiTokenErrorText(
  code: string | undefined,
  lang: LocaleId,
  maxTokens: number | null,
): string | null {
  switch (code) {
    case "token_limit_reached": {
      const limit = maxTokens ?? "";
      return pick(
        lang,
        `활성 토큰은 최대 ${limit}개까지 만들 수 있습니다. 쓰지 않는 토큰을 폐기한 뒤 다시 발급해 주세요.`,
        `You can have at most ${limit} active tokens. Revoke one you no longer use, then try again.`,
        `有効なトークンは最大${limit}個までです。使っていないトークンを無効化してから再発行してください。`,
      );
    }
    case "token_not_found":
      return pick(
        lang,
        "이미 폐기되었거나 없는 토큰입니다. 목록을 새로 불러왔습니다.",
        "This token was already revoked or does not exist. The list has been reloaded.",
        "このトークンはすでに無効化されたか存在しません。一覧を再読み込みしました。",
      );
    case "cookie_auth_required":
      return pick(
        lang,
        "토큰 관리는 웹에서 Google 로그인으로만 할 수 있습니다.",
        "Tokens can only be managed from the website while signed in with Google.",
        "トークンの管理はウェブでGoogleにログインしている場合のみ行えます。",
      );
    case "account_suspended":
      return pick(
        lang,
        "계정이 정지되어 토큰을 관리할 수 없습니다.",
        "Your account is suspended, so tokens cannot be managed.",
        "アカウントが停止されているため、トークンを管理できません。",
      );
    case "cross_origin":
      return pick(
        lang,
        "다른 사이트에서 보낸 요청은 허용되지 않습니다. 페이지를 새로고침한 뒤 다시 시도해 주세요.",
        "Requests from another site are not allowed. Refresh the page and try again.",
        "別のサイトからのリクエストは許可されていません。ページを再読み込みしてからもう一度お試しください。",
      );
    default:
      return null;
  }
}

/** 날짜를 언어와 무관한 YYYY-MM-DD(사용자 현지 시각)로 표시한다. */
export function formatApiTokenDate(ms: number): string {
  const date = new Date(ms);
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

/** MCP 서버에 넣을 환경변수 예시. origin은 사이트 origin(예: https://pobagent.com)이다. */
export function mcpEnvSnippet(origin: string, token: string): string {
  return `${MCP_URL_ENV}=${origin}\n${MCP_KEY_ENV}=${token}`;
}
