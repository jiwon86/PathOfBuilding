// SPA 라우트 전환 시 <title> · <meta description> · canonical · hreflang 태그를 서버 SSR과 일치하도록 동기화한다.

import { isLocaleCapabilityEnabled, listEnabledLocales } from "./locales/registry";
import type { Lang } from "./i18n";

const PUBLIC_ORIGIN = "https://pobagent.com";

export interface DocumentSeoSpec {
  title: string;
  description: string;
  canonicalPath: string;
  lang: Lang;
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

export function applyDocumentSeo({ title, description, canonicalPath, lang }: DocumentSeoSpec): void {
  if (typeof document === "undefined") return;
  const cleanPath = canonicalPath.startsWith("/") ? canonicalPath : `/${canonicalPath}`;
  const enUrl = `${PUBLIC_ORIGIN}${cleanPath}`;
  const sep = cleanPath.includes("?") ? "&" : "?";
  const seoLocales = listEnabledLocales("seo");
  const canonicalUrl =
    lang !== "en" && isLocaleCapabilityEnabled(lang, "seo")
      ? `${PUBLIC_ORIGIN}${cleanPath}${sep}lang=${encodeURIComponent(lang)}`
      : enUrl;

  document.title = title;
  upsertMeta("name", "description", description);
  upsertMeta("property", "og:title", title);
  upsertMeta("property", "og:description", description);
  upsertMeta("property", "og:url", canonicalUrl);
  upsertMeta("name", "twitter:title", title);
  upsertMeta("name", "twitter:description", description);
  upsertLink("canonical", canonicalUrl);
  for (const spec of seoLocales) {
    const href =
      spec.code === "en"
        ? enUrl
        : `${PUBLIC_ORIGIN}${cleanPath}${sep}lang=${encodeURIComponent(spec.code)}`;
    upsertLink("alternate", href, spec.bcp47);
  }
  upsertLink("alternate", enUrl, "x-default");
}
