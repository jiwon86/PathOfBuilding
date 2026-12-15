// 프론트엔드 다국어 언어팩 레지스트리 및 언어×기능 피처 플래그 단일 정의
// 백엔드 pob_ai/web/locales/registry.py와 동일한 정규 언어 코드(BCP-47 소문자)를 사용한다.

export type LocaleId = "en" | "ko" | "ja" | "zh-tw" | "ru";
export type LocaleMaturity = "ga" | "beta" | "internal";
export type LocaleCapability = "db" | "clipboard" | "ui" | "seo" | "overlay";

export interface LocaleCapabilities {
  readonly db: boolean;
  readonly clipboard: boolean;
  readonly ui: boolean;
  readonly seo: boolean;
  readonly overlay: boolean;
}

export interface LocaleSpec {
  readonly code: LocaleId;
  readonly bcp47: string;
  readonly label: string;
  readonly nativeLabel: string;
  readonly shortLabel: string;
  readonly maturity: LocaleMaturity;
  readonly numberLocale: string;
  /** 글로벌 공개 공식 거래소 호스트(미개방·인증 필요 마켓은 null) */
  readonly tradeHost: string | null;
  readonly capabilities: LocaleCapabilities;
}

export const LOCALE_SPECS: Readonly<Record<LocaleId, LocaleSpec>> = {
  en: {
    code: "en",
    bcp47: "en",
    label: "English",
    nativeLabel: "English",
    shortLabel: "ENG",
    maturity: "ga",
    numberLocale: "en-US",
    tradeHost: "www.pathofexile.com",
    capabilities: { db: true, clipboard: true, ui: true, seo: true, overlay: true },
  },
  ko: {
    code: "ko",
    bcp47: "ko",
    label: "Korean",
    nativeLabel: "한국어",
    shortLabel: "KOR",
    maturity: "ga",
    numberLocale: "ko-KR",
    tradeHost: "poe.kakaogames.com",
    capabilities: { db: true, clipboard: true, ui: true, seo: true, overlay: true },
  },
  ja: {
    code: "ja",
    bcp47: "ja",
    label: "Japanese",
    nativeLabel: "日本語",
    shortLabel: "JPN",
    maturity: "beta",
    numberLocale: "ja-JP",
    tradeHost: "jp.pathofexile.com",
    // 1단계(Soft Launch): PoE 2 공식 일본어 DB·핵심 UI·한정 SEO 활성화(클립보드·오버레이는 2/3단계 잠금 유지).
    capabilities: { db: true, clipboard: false, ui: true, seo: true, overlay: false },
  },
  "zh-tw": {
    code: "zh-tw",
    bcp47: "zh-Hant-TW",
    label: "Traditional Chinese",
    nativeLabel: "繁體中文",
    shortLabel: "繁中",
    maturity: "internal",
    numberLocale: "zh-TW",
    tradeHost: null,
    capabilities: { db: false, clipboard: false, ui: false, seo: false, overlay: false },
  },
  ru: {
    code: "ru",
    bcp47: "ru",
    label: "Russian",
    nativeLabel: "Русский",
    shortLabel: "RUS",
    maturity: "internal",
    numberLocale: "ru-RU",
    tradeHost: "ru.pathofexile.com",
    capabilities: { db: false, clipboard: false, ui: false, seo: false, overlay: false },
  },
};

export const LOCALE_ORDER: readonly LocaleId[] = ["en", "ko", "ja", "zh-tw", "ru"];

/** URL 쿼리·API·저장소 등 공식 정규 코드만 엄격히 허용한다(SSR 계약과 일치). */
export function parseCanonicalLocaleCode(raw: unknown): LocaleId | null {
  if (typeof raw !== "string") return null;
  const cleaned = raw.trim().toLowerCase();
  if (!cleaned) return null;
  return (LOCALE_ORDER as readonly string[]).includes(cleaned) ? (cleaned as LocaleId) : null;
}

/** 외부 입력(브라우저 로케일·BCP-47 변형)을 정규 LocaleId로 변환한다. */
export function normalizeLocaleCode(raw: unknown): LocaleId | null {
  if (typeof raw !== "string") return null;
  const cleaned = raw.trim().toLowerCase().replaceAll("_", "-");
  if (!cleaned) return null;
  if (cleaned === "en" || cleaned.startsWith("en-")) return "en";
  if (cleaned === "ko" || cleaned.startsWith("ko-")) return "ko";
  if (cleaned === "ja" || cleaned === "jp" || cleaned.startsWith("ja-")) return "ja";
  if (
    cleaned === "zh-tw" ||
    cleaned === "zh-hk" ||
    cleaned === "zh-hant" ||
    cleaned.startsWith("zh-hant-")
  ) {
    return "zh-tw";
  }
  if (cleaned === "ru" || cleaned.startsWith("ru-")) return "ru";
  return null;
}

export function getLocaleSpec(code: string | null | undefined): LocaleSpec | null {
  const normalized = normalizeLocaleCode(code);
  return normalized ? LOCALE_SPECS[normalized] : null;
}

export function isLocaleCapabilityEnabled(
  code: string | null | undefined,
  capability: LocaleCapability,
): boolean {
  const spec = getLocaleSpec(code);
  return Boolean(spec && spec.maturity !== "internal" && spec.capabilities[capability]);
}

export function listEnabledLocales(capability?: LocaleCapability): readonly LocaleSpec[] {
  return LOCALE_ORDER.map((id) => LOCALE_SPECS[id]).filter((spec) =>
    capability
      ? spec.maturity !== "internal" && spec.capabilities[capability]
      : spec.maturity !== "internal",
  );
}

/** UI 기능이 활성화된 언어 중에서만 초기 UI 언어를 결정한다(비활성 언어는 영문 폴백). */
export function resolveInitialUiLocale(
  search: string,
  saved: string | null,
  browserLocales: readonly string[],
): { lang: LocaleId; persistFromQuery: boolean } {
  // 1) URL 쿼리(?lang=)는 서버 SSR과 canonical/OG 불일치를 막기 위해 정규 코드만 허용한다.
  try {
    const param = new URLSearchParams(search).get("lang");
    const fromQuery = parseCanonicalLocaleCode(param);
    if (fromQuery && isLocaleCapabilityEnabled(fromQuery, "ui")) {
      return { lang: fromQuery, persistFromQuery: true };
    }
  } catch {
    // URL 파싱 실패 시 다음 우선순위로 폴백
  }
  // 2) 로컬 스토리지 저장값도 정규 코드만 허용한다.
  const fromSaved = parseCanonicalLocaleCode(saved);
  if (fromSaved && isLocaleCapabilityEnabled(fromSaved, "ui")) {
    return { lang: fromSaved, persistFromQuery: false };
  }
  // 3) 브라우저 언어 목록(navigator.languages)은 BCP-47 변형·선호 순서를 따르되 UI 활성 언어만 선택한다.
  for (const candidate of browserLocales) {
    const matched = normalizeLocaleCode(candidate);
    if (matched && isLocaleCapabilityEnabled(matched, "ui")) {
      return { lang: matched, persistFromQuery: false };
    }
  }
  return { lang: "en", persistFromQuery: false };
}

/** 감지된 클립보드 언어 코드를 사용자 안내용 이름(한국어/일본어/영어)으로 반환한다. */
export function formatDetectedLocaleName(
  code: unknown,
  langOrIsKo: boolean | LocaleId,
): string | null {
  const normalized = typeof code === "string" ? normalizeLocaleCode(code) : null;
  if (!normalized) return null;
  const uiLang: LocaleId =
    typeof langOrIsKo === "boolean" ? (langOrIsKo ? "ko" : "en") : langOrIsKo;
  if (uiLang === "ko") {
    switch (normalized) {
      case "en":
        return "영어";
      case "ko":
        return "한국어";
      case "ja":
        return "일본어";
      case "zh-tw":
        return "중국어 번체";
      case "ru":
        return "러시아어";
    }
  }
  if (uiLang === "ja") {
    switch (normalized) {
      case "en":
        return "英語";
      case "ko":
        return "韓国語";
      case "ja":
        return "日本語";
      case "zh-tw":
        return "繁体字中国語";
      case "ru":
        return "ロシア語";
    }
  }
  return LOCALE_SPECS[normalized].label;
}

// PoE1·PoE2 공식 ClientStrings(ItemDisplayStringClass·Rarity) 실측 기반 미지원 클라이언트 헤더 표
const UNSUPPORTED_CLIPBOARD_HEADER_LABELS: Readonly<Record<string, LocaleId | "unknown">> = {
  "アイテムクラス": "ja",
  "レアリティ": "ja",
  "物品種類": "zh-tw",
  "稀有度": "zh-tw",
  "Класс предмета": "ru",
  "Редкость": "ru",
  "Classe d'objet": "unknown",
  "Rareté": "unknown",
  "Gegenstandsklasse": "unknown",
  "Seltenheit": "unknown",
  "Clase de objeto": "unknown",
  "Rareza": "unknown",
  "Classe do Item": "unknown",
  "Raridade": "unknown",
};

const HEADER_SCAN_LIMIT = 6;
const HEADER_LABEL_RE = /^([^:：]{1,40})[:：]/;
const HANGUL_RE = /[가-힣ㄱ-ㅎㅏ-ㅣ]/;
const KANA_RE = /[ぁ-ゖァ-ヺｦ-ﾝ]/;
const CYRILLIC_RE = /[Ѐ-ԯ]/;
const NON_LATIN_LETTER_RE = /\p{L}/u;
const LATIN_EXTENDED_LETTER_RE = /^[\u0000-\u024F\u1E00-\u1EFF]$/;

/**
 * 수동 입력 오류 경로에서 미지원 게임 언어 복사본을 헤더·문자 체계로 식별한다.
 * 전역 붙여넣기 감지기(looksLikeItemClipboard)의 허용 범위는 넓히지 않고 안내 정확도만 높인다.
 */
export function detectUnsupportedClipboardLocale(raw: string): LocaleId | "unknown" | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;

  const nonEmptyLines = trimmed
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);

  for (const line of nonEmptyLines.slice(0, HEADER_SCAN_LIMIT)) {
    const match = HEADER_LABEL_RE.exec(line);
    if (!match) continue;
    const label = match[1].trim();
    const detected = UNSUPPORTED_CLIPBOARD_HEADER_LABELS[label];
    if (!detected) continue;
    if (detected !== "unknown" && isLocaleCapabilityEnabled(detected, "clipboard")) {
      return null;
    }
    return detected;
  }

  if (HANGUL_RE.test(trimmed)) return null;
  if (KANA_RE.test(trimmed)) {
    return isLocaleCapabilityEnabled("ja", "clipboard") ? null : "ja";
  }
  if (CYRILLIC_RE.test(trimmed)) {
    return isLocaleCapabilityEnabled("ru", "clipboard") ? null : "ru";
  }
  for (const ch of trimmed) {
    if (NON_LATIN_LETTER_RE.test(ch) && !LATIN_EXTENDED_LETTER_RE.test(ch)) {
      return "unknown";
    }
  }
  return null;
}
