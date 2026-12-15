// 게임 사전 팩의 `${game}:${locale}` 캐시 키 격리 및 단조 시퀀스 경합(race) 제어 헬퍼
// React 의존성이 없는 순수 모듈로 유지해 단위 테스트에서 직접 검증한다.

import type { GameId, GameLocalizationPack } from "../types";
import { isLocaleCapabilityEnabled, type LocaleId } from "./registry.ts";

export type GamePackCacheKey = `${GameId}:${LocaleId}`;

/** 게임·언어 조합의 고유 캐시 키를 생성한다. */
export function gamePackCacheKey(game: GameId, locale: LocaleId): GamePackCacheKey {
  return `${game}:${locale}`;
}

/** 해당 언어가 별도 게임 번역 팩 로딩 대상인지 판별한다(en은 원문이므로 제외). */
export function canLoadGamePackLocale(locale: LocaleId): boolean {
  return locale !== "en" && isLocaleCapabilityEnabled(locale, "db");
}

/**
 * 활성 UI 언어와 명시 요청 언어를 바탕으로 로드할 게임 팩 언어를 결정한다.
 * - 명시 언어가 있으면 해당 언어를 사용한다.
 * - 활성 UI 언어가 db 기능 활성 비영문 언어면 해당 언어를 사용한다.
 * - 영어 UI에서 피커 검색용 `alwaysLoadPack`이 호출된 기존 경로는 `"ko"` 호환을 유지한다.
 */
export function resolvePackLocale(activeLang: LocaleId, requestedLocale?: LocaleId): LocaleId {
  if (requestedLocale) return requestedLocale;
  if (canLoadGamePackLocale(activeLang)) return activeLang;
  return "ko";
}

/** 응답 팩이 요청한 게임·언어 슬롯과 정확히 일치하는지 엄격히 검증한다(언어 간 캐시 오염 차단). */
export function isValidGamePackForSlot(
  pack: GameLocalizationPack | null | undefined,
  game: GameId,
  locale: LocaleId,
): pack is GameLocalizationPack {
  if (!pack || typeof pack !== "object") return false;
  return pack.game === game && typeof pack.lang === "string" && pack.lang === locale && Array.isArray(pack.sources);
}

/**
 * `${game}:${locale}` 키별 단조 증가 시퀀스 가드.
 * 느린 이전 응답이 최신 refresh 또는 언어 전환 이후 상태를 덮어쓰지 못하게 한다.
 */
export class PackRequestSequenceGuard {
  private readonly seqByKey = new Map<GamePackCacheKey, number>();

  begin(key: GamePackCacheKey): number {
    const next = (this.seqByKey.get(key) ?? 0) + 1;
    this.seqByKey.set(key, next);
    return next;
  }

  isLatest(key: GamePackCacheKey, seq: number): boolean {
    return this.seqByKey.get(key) === seq;
  }

  current(key: GamePackCacheKey): number {
    return this.seqByKey.get(key) ?? 0;
  }
}
