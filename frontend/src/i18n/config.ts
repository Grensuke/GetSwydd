export const SUPPORTED_LOCALES = ["en", "te", "hi"] as const;
export const PSEUDO_LOCALE = "qps" as const;

export type UiLocale = (typeof SUPPORTED_LOCALES)[number];
export type CatalogLocale = UiLocale | typeof PSEUDO_LOCALE;

export const DEFAULT_LOCALE: UiLocale = "en";
export const LOCALE_COOKIE_NAME = "NEXT_LOCALE";

export interface LocaleOptionMeta {
  code: UiLocale;
  shortLabel: string;
  nativeLabel: string;
  bcp47: string;
  speechLang: string;
}

export const LOCALE_OPTIONS: readonly LocaleOptionMeta[] = [
  {
    code: "en",
    shortLabel: "EN",
    nativeLabel: "English",
    bcp47: "en-IN",
    speechLang: "en-IN",
  },
  {
    code: "te",
    shortLabel: "తెలుగు",
    nativeLabel: "తెలుగు",
    bcp47: "te-IN",
    speechLang: "te-IN",
  },
  {
    code: "hi",
    shortLabel: "हिन्दी",
    nativeLabel: "हिन्दी",
    bcp47: "hi-IN",
    speechLang: "hi-IN",
  },
] as const;

export function isPseudoLocaleEnabled(): boolean {
  return (
    process.env.NODE_ENV !== "production" ||
    process.env.ENABLE_PSEUDO_LOCALE === "true" ||
    process.env.NEXT_PUBLIC_ENABLE_PSEUDO_LOCALE === "true"
  );
}

export function isUiLocale(raw: string | null | undefined): raw is UiLocale {
  return raw === "en" || raw === "te" || raw === "hi";
}

export function resolveCatalogLocale(raw: string | null | undefined): CatalogLocale {
  if (raw === PSEUDO_LOCALE && isPseudoLocaleEnabled()) {
    return PSEUDO_LOCALE;
  }
  if (isUiLocale(raw)) {
    return raw;
  }
  return DEFAULT_LOCALE;
}

export function toBcp47Locale(locale: string | null | undefined): string {
  const clean = isUiLocale(locale) ? locale : DEFAULT_LOCALE;
  if (clean === "te") return "te-IN-u-nu-latn";
  if (clean === "hi") return "hi-IN-u-nu-latn";
  return "en-IN-u-nu-latn";
}

export function toSpeechLocale(locale: string | null | undefined): string {
  const clean = isUiLocale(locale) ? locale : DEFAULT_LOCALE;
  if (clean === "te") return "te-IN";
  if (clean === "hi") return "hi-IN";
  return "en-IN";
}
