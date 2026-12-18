// 데스크톱 오버레이 전역 단축키(시세 확인 · 크래프팅 바로 열기 · POB AGENT 창 · 패시브 가이드 HUD) 정규화 및 PoE/OS 충돌 검증 유틸리티.

export const DEFAULT_PRICE_HOTKEY = "Ctrl+D";
export const DEFAULT_TOGGLE_APP_HOTKEY = "Ctrl+Shift+P";
export const DEFAULT_PASSIVE_HUD_HOTKEY = "Ctrl+Shift+T";
export const DEFAULT_CRAFT_HOTKEY = "Ctrl+Alt+D";

export const PRICE_HOTKEY_PRESETS = ["Ctrl+D", "Alt+D", "Ctrl+Shift+D", "F2"] as const;
export const TOGGLE_APP_HOTKEY_PRESETS = ["Ctrl+Shift+P", "Ctrl+Alt+P", "F9", "Alt+P"] as const;
export const PASSIVE_HUD_HOTKEY_PRESETS = ["Ctrl+Shift+T", "Ctrl+Alt+T", "F10", "Alt+T"] as const;
export const CRAFT_HOTKEY_PRESETS = ["Ctrl+Alt+D", "Ctrl+Shift+E", "Alt+E", "F11"] as const;

export type HotkeyTarget = "price" | "toggleApp" | "passiveHud" | "craft";
export type OverlayLang = "ko" | "en" | "ja";

function resolveLang(langOrIsKo: boolean | OverlayLang): OverlayLang {
  if (typeof langOrIsKo === "boolean") return langOrIsKo ? "ko" : "en";
  return langOrIsKo;
}

function pickMsg(lang: OverlayLang, ko: string, en: string, ja: string): string {
  if (lang === "ko") return ko;
  if (lang === "ja") return ja;
  return en;
}

const MODIFIER_CODES = new Set([
  "ControlLeft",
  "ControlRight",
  "AltLeft",
  "AltRight",
  "ShiftLeft",
  "ShiftRight",
  "MetaLeft",
  "MetaRight",
]);

// OS 핵심 단축키, 한/영 IME 전환키, Path of Exile 인게임 고정 단축키와 충돌하는 조합 차단
const BLOCKED_HOTKEYS = new Set([
  "Ctrl+C",
  "Ctrl+Alt+C",
  "Ctrl+V",
  "Ctrl+X",
  "Ctrl+A",
  "Alt+F4",
  "Ctrl+Space",
  "Alt+Tab",
  "Alt+Esc",
  "Ctrl+Esc",
  "F1",
  "F8",
  "Space",
]);

const STANDALONE_ALLOWED_KEYS = new Set([
  "F2",
  "F3",
  "F4",
  "F5",
  "F6",
  "F7",
  "F9",
  "F10",
  "F11",
  "F12",
  "Insert",
  "Home",
  "End",
  "PageUp",
  "PageDown",
]);

const SPECIAL_KEY_CODES = new Set([
  "Space",
  "Backquote",
  "Minus",
  "Equal",
  "BracketLeft",
  "BracketRight",
  "Semicolon",
  "Quote",
  "Comma",
  "Period",
  "Slash",
  "Insert",
  "Home",
  "End",
  "PageUp",
  "PageDown",
]);

export interface KeyEventLike {
  code: string;
  ctrlKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  metaKey: boolean;
}

/** KeyboardEvent를 Rust 전역 단축키 파서가 이해하는 정규 단축키 문자열로 변환한다. */
export function keyboardEventToHotkey(e: KeyEventLike): string | null {
  if (MODIFIER_CODES.has(e.code)) return null;
  if (e.metaKey) return "Meta+Unsupported";

  let keyPart: string | null = null;
  if (/^Key[A-Z]$/.test(e.code)) {
    keyPart = e.code.slice(3);
  } else if (/^Digit[0-9]$/.test(e.code)) {
    keyPart = e.code.slice(5);
  } else if (/^F([1-9]|1[0-2])$/.test(e.code)) {
    keyPart = e.code;
  } else if (SPECIAL_KEY_CODES.has(e.code)) {
    keyPart = e.code;
  }
  if (!keyPart) return null;

  const parts: string[] = [];
  if (e.ctrlKey) parts.push("Ctrl");
  if (e.altKey) parts.push("Alt");
  if (e.shiftKey) parts.push("Shift");
  parts.push(keyPart);
  return parts.join("+");
}

/**
 * 선택한 단축키 조합이 시스템/PoE 예약키 또는 다른 앱 단축키와 겹치는지 사전 검증한다.
 * 문제가 없으면 null, 차단 대상이면 사용자 안내 메시지를 반환한다.
 */
export function validateOverlayHotkey(
  combo: string,
  otherHotkeys: string | readonly (string | null | undefined)[] | null | undefined,
  langOrIsKo: boolean | OverlayLang,
): string | null {
  const lang = resolveLang(langOrIsKo);
  const trimmed = combo.trim();
  if (!trimmed) {
    return pickMsg(
      lang,
      "올바른 단축키 조합을 입력해 주세요.",
      "Enter a valid hotkey combination.",
      "有効なショートカットキーを入力してください。",
    );
  }
  if (trimmed.startsWith("Meta+")) {
    return pickMsg(
      lang,
      "Windows(Meta) 키 조합은 시스템 예약 키와 충돌해 사용할 수 없습니다.",
      "Windows (Meta) key combinations are reserved by the OS.",
      "Windows(Meta)キーの組み合わせはOS予約キーのため使用できません。",
    );
  }
  const hasMod =
    trimmed.includes("Ctrl+") || trimmed.includes("Alt+") || trimmed.includes("Shift+");
  if (!hasMod && !STANDALONE_ALLOWED_KEYS.has(trimmed)) {
    if (trimmed === "F1" || trimmed === "F8") {
      return pickMsg(
        lang,
        `PoE 기본 인게임 단축키(${trimmed})는 단독으로 지정할 수 없습니다. Ctrl/Alt/Shift와 조합하거나 다른 키를 선택해 주세요.`,
        `${trimmed} is reserved by Path of Exile in-game controls. Combine with a modifier or pick another key.`,
        `PoEのゲーム内キー(${trimmed})は単独指定できません。Ctrl/Alt/Shiftと組み合わせるか別のキーを選択してください。`,
      );
    }
    return pickMsg(
      lang,
      "일반 문자·숫자·Space 키는 Ctrl·Alt·Shift 중 하나와 함께 설정해 주세요. (F2~F7, F9~F12는 단독 가능)",
      "Combine letter, digit, or Space keys with Ctrl, Alt, or Shift (F2-F7 and F9-F12 work standalone).",
      "文字・数字・SpaceキーはCtrl/Alt/Shiftと組み合わせて設定してください。(F2〜F7、F9〜F12は単独可)",
    );
  }
  if (BLOCKED_HOTKEYS.has(trimmed)) {
    return pickMsg(
      lang,
      `시스템·한영 전환·PoE 기본 단축키(${trimmed})는 충돌 방지를 위해 지정할 수 없습니다.`,
      `${trimmed} conflicts with OS, IME, or Path of Exile core shortcuts.`,
      `OS・IME・PoE基本ショートカット(${trimmed})と競合するため設定できません。`,
    );
  }
  const others = Array.isArray(otherHotkeys)
    ? otherHotkeys
    : otherHotkeys
      ? [otherHotkeys]
      : [];
  const normalizedTarget = trimmed.toLowerCase();
  if (others.some((item) => typeof item === "string" && item.trim().toLowerCase() === normalizedTarget)) {
    return pickMsg(
      lang,
      `이미 다른 기능에 할당된 단축키(${trimmed})입니다. 서로 다른 키를 지정해 주세요.`,
      `${trimmed} is already assigned to another action. Please choose a different key.`,
      `別の機能にすでに割り当てられているキー(${trimmed})です。別のキーを指定してください。`,
    );
  }
  return null;
}

/** PoE 인게임 또는 흔한 서드파티 툴과 겹칠 수 있는 비차단 주의 안내를 반환한다. */
export function describePoeConflictHint(
  combo: string,
  langOrIsKo: boolean | OverlayLang,
): string | null {
  const lang = resolveLang(langOrIsKo);
  switch (combo) {
    case "Shift+Space":
      return pickMsg(
        lang,
        "참고: PoE 2 회피(Space)나 타 트레이드 매크로와 겹칠 수 있습니다.",
        "Note: May conflict with PoE 2 dodge roll or other trade overlays.",
        "注意: PoE 2の回避(Space)や他のトレードツールと競合する可能性があります。",
      );
    case "F5":
      return pickMsg(
        lang,
        "참고: 타 트레이드 매크로의 은신처(/hideout) 기본 키와 겹칠 수 있습니다.",
        "Note: Commonly used as /hideout by other trade tools.",
        "注意: 他のトレードツールの隠れ家(/hideout)既定キーと競合する可能性があります。",
      );
    default:
      return null;
  }
}
