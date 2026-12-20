import { toBcp47Locale } from "@/i18n/config";

export const resolveIntlLocale = toBcp47Locale;

export function formatLocalizedNumber(value: number, locale: string): string {
  return new Intl.NumberFormat(toBcp47Locale(locale), {
    maximumFractionDigits: 0,
  }).format(value);
}

export function formatLocalizedInr(amount: number, locale: string): string {
  return new Intl.NumberFormat(toBcp47Locale(locale), {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(amount);
}

export function formatLocalizedPercent(value: number, locale: string): string {
  const num = new Intl.NumberFormat(toBcp47Locale(locale), {
    maximumFractionDigits: 0,
  }).format(Math.round(value));
  return `${num}%`;
}

export function formatLocalizedIstDateTime(
  iso: string | null | undefined,
  locale: string,
  timeZone = "Asia/Kolkata",
): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return new Intl.DateTimeFormat(toBcp47Locale(locale), {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
    timeZone,
  }).format(date);
}

export function formatLocalizedDate(
  iso: string | null | undefined,
  locale: string,
  timeZone = "Asia/Kolkata",
): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return new Intl.DateTimeFormat(toBcp47Locale(locale), {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone,
  }).format(date);
}

export function formatRelativeDays(daysDelta: number, locale: string): string {
  const rtf = new Intl.RelativeTimeFormat(toBcp47Locale(locale), { numeric: "auto" });
  return rtf.format(Math.trunc(daysDelta), "day");
}

export function formatLocalizedClock(
  iso: string | null | undefined,
  locale: string,
  timeZone = "Asia/Kolkata",
): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(toBcp47Locale(locale), {
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
    timeZone,
  }).format(date);
}
