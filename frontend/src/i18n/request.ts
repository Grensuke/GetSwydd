import { cookies } from "next/headers";
import { getRequestConfig } from "next-intl/server";

import { LOCALE_COOKIE_NAME, PSEUDO_LOCALE, resolveCatalogLocale } from "@/i18n/config";
import { pseudoizeCatalog } from "@/i18n/pseudo";

export default getRequestConfig(async () => {
  const cookieStore = await cookies();
  const rawLocale = cookieStore.get(LOCALE_COOKIE_NAME)?.value;
  const locale = resolveCatalogLocale(rawLocale);

  if (locale === PSEUDO_LOCALE) {
    const baseMessages = (await import("../messages/en.json")).default;
    return {
      locale: "en",
      messages: pseudoizeCatalog(baseMessages),
      timeZone: "Asia/Kolkata",
    };
  }

  const messages = (await import(`../messages/${locale}.json`)).default;
  return {
    locale,
    messages,
    timeZone: "Asia/Kolkata",
  };
});
