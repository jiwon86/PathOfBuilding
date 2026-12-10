// 전역 KOR / ENG 다국어 컨텍스트 및 우측 상단 언어 토글 컴포넌트

import React, { createContext, useContext, useEffect, useState } from "react";
import { BRAND_NAME, BRAND_STAGE } from "./brand";
import { PoeAstrolabeLangIcon } from "./components/PoeIcons";

export type Lang = "ko" | "en";

interface I18nContextValue {
  lang: Lang;
  isKo: boolean;
  setLang: (next: Lang) => void;
  t: (ko: string, en: string) => string;
}

const STORAGE_KEY = "pob_ai_lang";

function readInitialLang(): Lang {
  // 1) URL 쿼리(?lang=en 또는 ?lang=ko) 우선 적용 및 로컬 저장
  try {
    const param = new URLSearchParams(window.location.search).get("lang")?.trim().toLowerCase();
    if (param === "en" || param === "ko") {
      try {
        window.localStorage.setItem(STORAGE_KEY, param);
      } catch {
        // 스토리지 쓰기 실패 무시
      }
      return param;
    }
  } catch {
    // URL 파싱 실패 무시
  }
  // 2) 사용자가 직접 저장한 언어 설정
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved === "en" || saved === "ko") return saved;
  } catch {
    // 스토리지 접근 불가 환경에서는 브라우저 언어 감지 사용
  }
  // 3) 브라우저 기본 로케일 자동 감지 (한국어 환경이면 KOR, 그 외 해외 접속은 ENG)
  try {
    const locales =
      Array.isArray(navigator.languages) && navigator.languages.length > 0
        ? navigator.languages
        : [navigator.language];
    const primary = (locales[0] ?? "").trim().toLowerCase();
    return primary.startsWith("ko") ? "ko" : "en";
  } catch {
    return "en";
  }
}

const I18nContext = createContext<I18nContextValue>({
  lang: "ko",
  isKo: true,
  setLang: () => {},
  t: (ko) => ko,
});

export const I18nProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [lang, setLangState] = useState<Lang>(readInitialLang);

  const setLang = (next: Lang) => {
    setLangState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // 무시
    }
  };

  useEffect(() => {
    document.documentElement.lang = lang;
    document.title = `${BRAND_NAME} (${BRAND_STAGE}) — Is Your Build Good? (PoE1 & PoE2)`;
  }, [lang]);

  const value: I18nContextValue = {
    lang,
    isKo: lang === "ko",
    setLang,
    t: (ko, en) => (lang === "ko" ? ko : en),
  };

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
};

export function useI18n(): I18nContextValue {
  return useContext(I18nContext);
}

export const LangToggle: React.FC = () => {
  const { lang, setLang } = useI18n();
  return (
    <div className="lang-toggle" role="group" aria-label="Language switcher (ENG / KOR)">
      <PoeAstrolabeLangIcon size={13} className="lang-toggle-icon" />
      <button
        type="button"
        className={`lang-btn ${lang === "en" ? "active" : ""}`}
        aria-pressed={lang === "en"}
        onClick={() => setLang("en")}
      >
        ENG
      </button>
      <button
        type="button"
        className={`lang-btn ${lang === "ko" ? "active" : ""}`}
        aria-pressed={lang === "ko"}
        onClick={() => setLang("ko")}
      >
        KOR
      </button>
    </div>
  );
};
