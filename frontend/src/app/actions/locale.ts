"use server";

import { cookies } from "next/headers";

import { LOCALE_COOKIE_NAME, resolveCatalogLocale } from "@/i18n/config";

export async function setLocaleCookieAction(nextLocale: string): Promise<string> {
  const resolved = resolveCatalogLocale(nextLocale);
  const cookieStore = await cookies();
  cookieStore.set(LOCALE_COOKIE_NAME, resolved, {
    path: "/",
    sameSite: "lax",
    maxAge: 60 * 60 * 24 * 365,
  });
  return resolved;
}
