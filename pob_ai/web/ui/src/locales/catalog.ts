// 언어별 UI 의미키 카탈로그 지연 로딩 및 변수 보간·영문 폴백 유틸리티
// 미선택 언어 카탈로그는 번들에 선로딩하지 않고 선택 시점에만 동적 import한다.

import type { LocaleId } from "./registry.ts";

export type UiMessageCatalog = Readonly<Record<string, string>>;
export type UiMessageVars = Readonly<Record<string, string | number>>;

const catalogCache = new Map<LocaleId, UiMessageCatalog>();
const inflightCache = new Map<LocaleId, Promise<UiMessageCatalog>>();

// 일시적 네트워크 실패 뒤 다시 받기까지 기다리는 시간. 다 쓰면 사용자가 언어를 다시 고를 때까지 영문으로 둔다.
const CATALOG_RETRY_DELAYS_MS = [1_500, 5_000, 15_000] as const;

/** 연속 실패 횟수(1부터)에 따른 재시도 대기 시간. 더 기다리지 않을 때는 null. */
export function catalogRetryDelayMs(failures: number): number | null {
  if (!Number.isInteger(failures) || failures < 1) return null;
  return CATALOG_RETRY_DELAYS_MS[failures - 1] ?? null;
}

/** 요청한 언어의 UI 카탈로그만 지연 로드한다(지원 전 언어는 빈 카탈로그로 영문 폴백). */
export async function loadUiCatalog(locale: LocaleId): Promise<UiMessageCatalog> {
  const hit = catalogCache.get(locale);
  if (hit) return hit;
  const pending = inflightCache.get(locale);
  if (pending) return pending;

  const task = (async (): Promise<UiMessageCatalog> => {
    switch (locale) {
      case "en": {
        const mod = await import("./en/common.ts");
        return mod.EN_COMMON_MESSAGES;
      }
      case "ko": {
        const mod = await import("./ko/common.ts");
        return mod.KO_COMMON_MESSAGES;
      }
      case "ja": {
        const mod = await import("./ja/common.ts");
        return mod.JA_COMMON_MESSAGES;
      }
      case "zh-tw":
      case "ru":
        return {};
    }
  })()
    .then((loaded) => {
      catalogCache.set(locale, loaded);
      return loaded;
    })
    .finally(() => {
      inflightCache.delete(locale);
    });

  inflightCache.set(locale, task);
  return task;
}

/** `{name}` 형태의 플레이스홀더를 안전하게 치환한다. */
export function interpolateMessage(template: string, vars?: UiMessageVars): string {
  if (!vars) return template;
  return template.replace(/\{([a-zA-Z0-9_]+)\}/g, (token, name: string) => {
    if (Object.prototype.hasOwnProperty.call(vars, name)) {
      return String(vars[name]);
    }
    return token;
  });
}

/** 문맥 있는 의미키를 현재 언어 카탈로그에서 조회하고, 미번역 시 영문 폴백과 누락 집계를 수행한다. */
export function resolveKeyedMessage(
  locale: LocaleId,
  catalog: UiMessageCatalog | undefined,
  key: string,
  fallbackEn: string,
  vars?: UiMessageVars,
  onMissing?: (locale: LocaleId, key: string) => void,
): string {
  const hit = catalog?.[key];
  if (typeof hit === "string" && hit.length > 0) {
    return interpolateMessage(hit, vars);
  }
  // 카탈로그가 아직 지연 로드 중인(undefined) 동안은 누락으로 오집계하지 않는다.
  if (catalog !== undefined && locale !== "en") {
    onMissing?.(locale, key);
  }
  return interpolateMessage(fallbackEn, vars);
}
