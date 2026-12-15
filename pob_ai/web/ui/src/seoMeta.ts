// SPA 라우트 전환 시 <title> · <meta description> · canonical · hreflang 태그를 서버 SSR과 일치하도록 동기화한다.

import {
  LOCALE_ORDER,
  LOCALE_SPECS,
  isLocaleCapabilityEnabled,
  listEnabledLocales,
  type LocaleId,
} from "./locales/registry.ts";
import type { Lang } from "./i18n";

const PUBLIC_ORIGIN = "https://pobagent.com";
/** 별도 지정이 없는 일반 페이지(홈·가이드·PoE 1 등)의 기본 SEO 허용 언어(EN/KO). */
export const BASE_SEO_LOCALES: readonly LocaleId[] = ["en", "ko"];

export interface DocumentSeoSpec {
  title: string;
  description: string;
  canonicalPath: string;
  lang: Lang;
  /**
   * 이 페이지에서 실제 번역이 제공되는 한정 SEO 언어 목록(미지정 시 EN/KO 기본만 허용).
   * 번역 없는 페이지(홈·가이드·PoE 1·미번역 PoE 2 상세 등)에 hreflang="ja" / ?lang=ja canonical이 누수되지 않도록 제한한다.
   */
  availableSeoLocales?: readonly LocaleId[];
  /**
   * EN/KO 화면에서 동일 경로 초기 SSR이 이미 내려준 alternate hreflang을 추가 사전 요청 없이 보존할 언어 목록.
   * 다른 경로로 SPA 이동한 경우에는 보존하지 않고 기존 stale 링크를 제거한다.
   */
  preserveExistingLocales?: readonly LocaleId[];
}

export interface ComputedDocumentSeoLinks {
  canonicalUrl: string;
  alternates: ReadonlyArray<{ hreflang: string; href: string }>;
  staleHreflangs: readonly string[];
}

const JA_SCRIPT_RE = /[ぁ-ゖァ-ヺ一-鿿々〆ヵヶ]/;
const UNRESOLVED_TOKEN_RE = /[{}]|\[[^\]|]+\|[^\]]+\]/;

/**
 * 서버 SSR(db_seo.py)과 동일한 한정 일본어 SEO 번역명 유효성 판정:
 * 실제 일본어 문자가 포함돼 있고 미치환 자리표시자(`{0}` 등)가 없을 때만 유효한 JA 번역으로 인정한다.
 */
export function isValidJaSeoText(
  text: string | null | undefined,
  originalEn?: string | null,
): boolean {
  if (typeof text !== "string") return false;
  const trimmed = text.trim();
  if (!trimmed) return false;
  if (originalEn && trimmed === originalEn.trim()) return false;
  return JA_SCRIPT_RE.test(trimmed) && !UNRESOLVED_TOKEN_RE.test(trimmed);
}

/** 서버 SSR(db_seo.py)과 동일한 한정 SEO 규칙으로 canonical 및 hreflang 링크 목록을 계산한다. */
export function computeDocumentSeoLinks(
  canonicalPath: string,
  lang: LocaleId,
  availableSeoLocales: readonly LocaleId[] = BASE_SEO_LOCALES,
  enabledSeoLocales: readonly LocaleId[] = listEnabledLocales("seo").map((spec) => spec.code),
): ComputedDocumentSeoLinks {
  const cleanPath = canonicalPath.startsWith("/") ? canonicalPath : `/${canonicalPath}`;
  const enUrl = `${PUBLIC_ORIGIN}${cleanPath}`;
  const sep = cleanPath.includes("?") ? "&" : "?";
  const enabledSet = new Set<LocaleId>(enabledSeoLocales);
  const availableSet = new Set<LocaleId>(availableSeoLocales);

  const isAllowed = (code: LocaleId): boolean =>
    code === "en" || (enabledSet.has(code) && availableSet.has(code));

  const canonicalUrl =
    lang !== "en" && isAllowed(lang)
      ? `${PUBLIC_ORIGIN}${cleanPath}${sep}lang=${encodeURIComponent(lang)}`
      : enUrl;

  const alternates: Array<{ hreflang: string; href: string }> = [];
  const staleHreflangs: string[] = [];

  for (const code of LOCALE_ORDER) {
    const spec = LOCALE_SPECS[code];
    if (isAllowed(code)) {
      const href =
        code === "en"
          ? enUrl
          : `${PUBLIC_ORIGIN}${cleanPath}${sep}lang=${encodeURIComponent(code)}`;
      alternates.push({ hreflang: spec.bcp47, href });
    } else {
      staleHreflangs.push(spec.bcp47);
    }
  }
  alternates.push({ hreflang: "x-default", href: enUrl });
  return { canonicalUrl, alternates, staleHreflangs };
}

function upsertMeta(attr: "name" | "property", key: string, content: string): void {
  let el = document.head.querySelector<HTMLMetaElement>(`meta[${attr}="${key}"]`);
  if (!el) {
    el = document.createElement("meta");
    el.setAttribute(attr, key);
    document.head.appendChild(el);
  }
  el.setAttribute("content", content);
}

function upsertLink(rel: string, href: string, hreflang?: string): void {
  const selector = hreflang
    ? `link[rel="${rel}"][hreflang="${hreflang}"]`
    : `link[rel="${rel}"]:not([hreflang])`;
  let el = document.head.querySelector<HTMLLinkElement>(selector);
  if (!el) {
    el = document.createElement("link");
    el.setAttribute("rel", rel);
    if (hreflang) el.setAttribute("hreflang", hreflang);
    document.head.appendChild(el);
  }
  el.setAttribute("href", href);
}

function removeAlternateLink(hreflang: string): void {
  const el = document.head.querySelector<HTMLLinkElement>(`link[rel="alternate"][hreflang="${hreflang}"]`);
  el?.remove();
}

/** 동일 경로 초기 SSR이 내려준 alternate hreflang을 EN/KO 뷰에서 추가 요청 없이 보존해야 하는지 판정한다. */
export function shouldPreserveExistingHreflang(
  existingCanonicalHref: string | null | undefined,
  canonicalPath: string,
  hreflang: string,
  preserveExistingLocales?: readonly LocaleId[],
  enabledSeoLocales: readonly LocaleId[] = listEnabledLocales("seo").map((spec) => spec.code),
): boolean {
  if (!existingCanonicalHref || !preserveExistingLocales || preserveExistingLocales.length === 0) {
    return false;
  }
  const cleanPath = canonicalPath.startsWith("/") ? canonicalPath : `/${canonicalPath}`;
  let existingPath = "";
  try {
    existingPath = new URL(existingCanonicalHref, PUBLIC_ORIGIN).pathname;
  } catch {
    return false;
  }
  if (existingPath !== cleanPath) return false;
  const enabledSet = new Set<LocaleId>(enabledSeoLocales);
  return preserveExistingLocales.some(
    (code) => enabledSet.has(code) && LOCALE_SPECS[code].bcp47 === hreflang,
  );
}

export function applyDocumentSeo({
  title,
  description,
  canonicalPath,
  lang,
  availableSeoLocales,
  preserveExistingLocales,
}: DocumentSeoSpec): void {
  if (typeof document === "undefined") return;
  const enabledSeoLocales = listEnabledLocales("seo")
    .filter((spec) => isLocaleCapabilityEnabled(spec.code, "seo"))
    .map((spec) => spec.code);
  const existingCanonicalHref = document.head
    .querySelector<HTMLLinkElement>('link[rel="canonical"]')
    ?.getAttribute("href");
  const { canonicalUrl, alternates, staleHreflangs } = computeDocumentSeoLinks(
    canonicalPath,
    lang,
    availableSeoLocales,
    enabledSeoLocales,
  );

  document.title = title;
  upsertMeta("name", "description", description);
  upsertMeta("property", "og:title", title);
  upsertMeta("property", "og:description", description);
  upsertMeta("property", "og:url", canonicalUrl);
  upsertMeta("name", "twitter:title", title);
  upsertMeta("name", "twitter:description", description);
  upsertLink("canonical", canonicalUrl);
  for (const hreflang of staleHreflangs) {
    if (
      shouldPreserveExistingHreflang(
        existingCanonicalHref,
        canonicalPath,
        hreflang,
        preserveExistingLocales,
        enabledSeoLocales,
      )
    ) {
      continue;
    }
    removeAlternateLink(hreflang);
  }
  for (const alt of alternates) {
    upsertLink("alternate", alt.href, alt.hreflang);
  }
}
