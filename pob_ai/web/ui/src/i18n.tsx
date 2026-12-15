// 전역 다국어 컨텍스트 및 우측 상단 언어 토글 컴포넌트
// 레지스트리(locales/registry.ts)와 지연 로딩 카탈로그(locales/catalog.ts)를 단일 기준으로 사용하며
// 기존 2,100+ 호출부의 t(ko, en) 인터페이스를 100% 하위 호환으로 유지한다.

import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { PoeAstrolabeLangIcon } from "./components/PoeIcons";
import { EN_COMMON_MESSAGES } from "./locales/en/common";
import { KO_COMMON_MESSAGES } from "./locales/ko/common";
import {
  loadUiCatalog,
  resolveKeyedMessage,
  type UiMessageCatalog,
  type UiMessageVars,
} from "./locales/catalog";
import {
  LOCALE_SPECS,
  isLocaleCapabilityEnabled,
  listEnabledLocales,
  resolveInitialUiLocale,
  type LocaleId,
  type LocaleSpec,
} from "./locales/registry";

export type Lang = LocaleId;
export type { LocaleId, LocaleSpec, UiMessageVars };

interface I18nContextValue {
  lang: Lang;
  localeSpec: LocaleSpec;
  isKo: boolean;
  catalogReady: boolean;
  setLang: (next: Lang) => void;
  t: (ko: string, en: string) => string;
  tKey: (key: string, fallbackEn: string, vars?: UiMessageVars) => string;
  getMissingUiKeys: () => readonly string[];
}

const STORAGE_KEY = "pob_ai_lang";

function readInitialLang(): Lang {
  let search = "";
  let saved: string | null = null;
  let browserLocales: string[] = [];
  try {
    search = window.location.search;
  } catch {
    // URL 접근 불가 환경 무시
  }
  try {
    saved = window.localStorage.getItem(STORAGE_KEY);
  } catch {
    // 스토리지 접근 불가 환경 무시
  }
  try {
    browserLocales =
      Array.isArray(navigator.languages) && navigator.languages.length > 0
        ? Array.from(navigator.languages)
        : navigator.language
          ? [navigator.language]
          : [];
  } catch {
    browserLocales = [];
  }

  const resolved = resolveInitialUiLocale(search, saved, browserLocales);
  if (resolved.persistFromQuery) {
    try {
      window.localStorage.setItem(STORAGE_KEY, resolved.lang);
    } catch {
      // 스토리지 쓰기 실패 무시
    }
  }
  return resolved.lang;
}

// 기본 GA 언어(en·ko)는 첫 페인트 영문 깜빡임(FOUC)과 청크 실패 회귀를 막기 위해 즉시 시드하고,
// 확장 언어(ja 등)만 loadUiCatalog로 지연 로딩한다.
const INITIAL_CATALOGS: Partial<Record<LocaleId, UiMessageCatalog>> = {
  en: EN_COMMON_MESSAGES,
  ko: KO_COMMON_MESSAGES,
};
const INITIAL_CATALOG_STATUS: Partial<Record<LocaleId, "ready" | "failed">> = {
  en: "ready",
  ko: "ready",
};

const I18nContext = createContext<I18nContextValue>({
  lang: "ko",
  localeSpec: LOCALE_SPECS.ko,
  isKo: true,
  catalogReady: true,
  setLang: () => {},
  t: (ko) => ko,
  tKey: (key, fallbackEn, vars) =>
    resolveKeyedMessage("ko", KO_COMMON_MESSAGES, key, fallbackEn, vars),
  getMissingUiKeys: () => [],
});

export const I18nProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [lang, setLangState] = useState<Lang>(readInitialLang);
  const [catalogs, setCatalogs] =
    useState<Partial<Record<LocaleId, UiMessageCatalog>>>(INITIAL_CATALOGS);
  const [catalogStatus, setCatalogStatus] =
    useState<Partial<Record<LocaleId, "ready" | "failed">>>(INITIAL_CATALOG_STATUS);
  const missingKeysByLocaleRef = useRef<Map<LocaleId, Set<string>>>(new Map());

  const setLang = useCallback((next: Lang) => {
    // UI 기능이 비활성인 내부(internal) 언어로는 전환하지 않고 영문으로 안전 폴백한다.
    const safeNext: Lang = isLocaleCapabilityEnabled(next, "ui") ? next : "en";
    setLangState(safeNext);
    try {
      window.localStorage.setItem(STORAGE_KEY, safeNext);
    } catch {
      // 무시
    }
  }, []);

  const localeSpec = LOCALE_SPECS[lang];

  useEffect(() => {
    document.documentElement.lang = localeSpec.bcp47;
  }, [localeSpec.bcp47]);

  useEffect(() => {
    if (catalogStatus[lang]) return;
    let cancelled = false;
    void loadUiCatalog(lang)
      .then((loaded) => {
        if (cancelled) return;
        setCatalogs((prev) => (prev[lang] ? prev : { ...prev, [lang]: loaded }));
        setCatalogStatus((prev) => (prev[lang] === "ready" ? prev : { ...prev, [lang]: "ready" }));
      })
      .catch(() => {
        if (cancelled) return;
        // 로드 실패 시 무한 재시도·영구 미완료 상태를 막고 영문 폴백으로 종료한다(누락 키로 오집계하지 않음).
        setCatalogStatus((prev) => (prev[lang] ? prev : { ...prev, [lang]: "failed" }));
      });
    return () => {
      cancelled = true;
    };
  }, [lang, catalogStatus]);

  const activeCatalog = catalogs[lang];

  const t = useCallback((ko: string, en: string) => (lang === "ko" ? ko : en), [lang]);

  const tKey = useCallback(
    (key: string, fallbackEn: string, vars?: UiMessageVars): string =>
      resolveKeyedMessage(lang, activeCatalog, key, fallbackEn, vars, (loc, missingKey) => {
        // 카탈로그가 정상 로드 완료(ready)된 뒤에도 키가 없을 때만 누락으로 기록한다.
        if (catalogStatus[loc] !== "ready") return;
        let bucket = missingKeysByLocaleRef.current.get(loc);
        if (!bucket) {
          bucket = new Set<string>();
          missingKeysByLocaleRef.current.set(loc, bucket);
        }
        bucket.add(missingKey);
      }),
    [lang, activeCatalog, catalogStatus],
  );

  const getMissingUiKeys = useCallback((): readonly string[] => {
    const bucket = missingKeysByLocaleRef.current.get(lang);
    return bucket ? Array.from(bucket).sort() : [];
  }, [lang]);

  const value = useMemo<I18nContextValue>(
    () => ({
      lang,
      localeSpec,
      isKo: lang === "ko",
      catalogReady: catalogStatus[lang] === "ready",
      setLang,
      t,
      tKey,
      getMissingUiKeys,
    }),
    [lang, localeSpec, catalogStatus, setLang, t, tKey, getMissingUiKeys],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
};

export function useI18n(): I18nContextValue {
  return useContext(I18nContext);
}

export const LangToggle: React.FC = () => {
  const { lang, setLang, tKey } = useI18n();
  const enabledLocales = useMemo(() => listEnabledLocales("ui"), []);
  const switcherLabel = tKey("lang.switcher.aria", "Language switcher");
  const ariaLabel = `${switcherLabel} (${enabledLocales.map((s) => s.shortLabel).join(" / ")})`;
  return (
    <div className="lang-toggle" role="group" aria-label={ariaLabel}>
      <PoeAstrolabeLangIcon size={13} className="lang-toggle-icon" />
      {enabledLocales.map((spec) => (
        <button
          key={spec.code}
          type="button"
          className={`lang-btn ${lang === spec.code ? "active" : ""}`}
          aria-pressed={lang === spec.code}
          onClick={() => setLang(spec.code)}
        >
          {spec.shortLabel}
        </button>
      ))}
    </div>
  );
};
