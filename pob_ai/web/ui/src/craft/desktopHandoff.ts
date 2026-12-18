// 데스크톱 앱(Tauri main 창)에서 웹 크래프팅 시뮬레이터(/craft)로 인게임 아이템 원문을
// 풀 리로드 없이 순수 메모리 1회성 계약으로 전달받기 위한 검증·소비 헬퍼.

import type { GameId } from "../types.ts";

/** 데스크톱 앱이 인게임 아이템 handoff 시 window에 디스패치하는 커스텀 이벤트명 */
export const POB_DESKTOP_CRAFT_HANDOFF_EVENT = "pob-desktop-craft-handoff";

/** 콜드 스타트(리액트 마운트 전 도착) 대응용 window 전역 1회성 버퍼 키 */
export const POB_DESKTOP_CRAFT_HANDOFF_KEY = "__POB_DESKTOP_CRAFT_HANDOFF__";

/** 인게임 아이템 원문 최대 허용 크기 (UTF-8 바이트 및 문자 길이 상한: 24KB) */
export const MAX_DESKTOP_CRAFT_HANDOFF_BYTES = 24 * 1024;

export interface DesktopCraftHandoffPayload {
  id: number;
  game: GameId;
  raw: string;
}

type DesktopCraftHandoffHost = Record<string, unknown>;

const utf8Encoder = typeof TextEncoder !== "undefined" ? new TextEncoder() : null;

function utf8ByteLength(text: string): number {
  if (utf8Encoder) {
    return utf8Encoder.encode(text).byteLength;
  }
  // TextEncoder가 없는 특수 런타임 폴백(UTF-16 → UTF-8 바이트 수 계산)
  let bytes = 0;
  for (let i = 0; i < text.length; i += 1) {
    const code = text.charCodeAt(i);
    if (code <= 0x7f) {
      bytes += 1;
    } else if (code <= 0x7ff) {
      bytes += 2;
    } else if (code >= 0xd800 && code <= 0xdbff && i + 1 < text.length) {
      bytes += 4;
      i += 1;
    } else {
      bytes += 3;
    }
  }
  return bytes;
}

/**
 * 데스크톱 앱에서 전달한 handoff 페이로드의 형식·게임·크기(24KB 이하)를 검증한다.
 * 유효하지 않으면 null을 반환해 잘못된 입력이나 과대 문자열을 차단한다.
 */
export function parseDesktopCraftHandoff(value: unknown): DesktopCraftHandoffPayload | null {
  if (!value || typeof value !== "object") return null;
  const candidate = value as Record<string, unknown>;
  const id = candidate.id;
  const game = candidate.game;
  const raw = candidate.raw;

  if (typeof id !== "number" || !Number.isSafeInteger(id) || id <= 0) {
    return null;
  }
  if (game !== "poe1" && game !== "poe2") {
    return null;
  }
  if (typeof raw !== "string" || raw.trim().length === 0) {
    return null;
  }
  if (raw.length > MAX_DESKTOP_CRAFT_HANDOFF_BYTES) {
    return null;
  }
  if (utf8ByteLength(raw) > MAX_DESKTOP_CRAFT_HANDOFF_BYTES) {
    return null;
  }

  return { id, game, raw };
}

/** window 전역 1회성 handoff 버퍼를 즉시 삭제한다(중복 소비 차단). */
export function clearPendingDesktopCraftHandoff(
  win: Window | DesktopCraftHandoffHost | null | undefined = typeof window !== "undefined"
    ? window
    : undefined,
): void {
  if (!win || typeof win !== "object") return;
  const host = win as DesktopCraftHandoffHost;
  if (POB_DESKTOP_CRAFT_HANDOFF_KEY in host) {
    try {
      delete host[POB_DESKTOP_CRAFT_HANDOFF_KEY];
    } catch {
      host[POB_DESKTOP_CRAFT_HANDOFF_KEY] = undefined;
    }
  }
}

/**
 * window.__POB_DESKTOP_CRAFT_HANDOFF__ 버퍼를 읽고 즉시 삭제한 뒤 검증된 페이로드를 반환한다.
 * 테스트 환경에서는 임의의 객체(win)를 주입해 브라우저 DOM 없이 단위 검증할 수 있다.
 */
export function consumePendingDesktopCraftHandoff(
  win: Window | DesktopCraftHandoffHost | null | undefined = typeof window !== "undefined"
    ? window
    : undefined,
): DesktopCraftHandoffPayload | null {
  if (!win || typeof win !== "object") return null;
  const host = win as DesktopCraftHandoffHost;
  const rawValue = host[POB_DESKTOP_CRAFT_HANDOFF_KEY];
  clearPendingDesktopCraftHandoff(host);
  return parseDesktopCraftHandoff(rawValue);
}
