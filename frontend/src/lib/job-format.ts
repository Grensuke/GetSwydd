import type { ApplyPriority, MatchJobSummaryPublic } from "@/lib/api-client";
import { resolveIntlLocale } from "@/lib/i18n/format";

export interface DeadlineInfo {
  daysRemaining: number | null;
  confidence: "high" | "medium" | "low" | "none";
  formattedDate?: string;
}

function parseIsoCalendarDay(isoDate: string): number | null {
  const parts = isoDate.slice(0, 10).split("-");
  if (parts.length !== 3) return null;
  const year = Number(parts[0]);
  const month = Number(parts[1]);
  const day = Number(parts[2]);
  if (!Number.isFinite(year) || !Number.isFinite(month) || !Number.isFinite(day)) {
    return null;
  }
  return Date.UTC(year, month - 1, day);
}

function getTodayIstDayUtc(): number {
  const todayIstIso = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  return parseIsoCalendarDay(todayIstIso) ?? Date.now();
}

export function formatDeadlineInfo(
  deadlineIso: string | null | undefined,
  deadlineSource: string | null | undefined,
  referenceTodayIso?: string,
  locale: string = "en",
): DeadlineInfo {
  if (!deadlineIso || deadlineSource === "unknown" || deadlineSource === "none") {
    return { daysRemaining: null, confidence: "none" };
  }

  const deadlineMs = parseIsoCalendarDay(deadlineIso);
  if (deadlineMs === null) {
    return { daysRemaining: null, confidence: "none" };
  }

  const todayMs =
    referenceTodayIso !== undefined
      ? (parseIsoCalendarDay(referenceTodayIso) ?? getTodayIstDayUtc())
      : getTodayIstDayUtc();

  const daysRemaining = Math.round((deadlineMs - todayMs) / 86_400_000);
  const formattedDate = new Intl.DateTimeFormat(resolveIntlLocale(locale), {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  }).format(new Date(deadlineMs));

  const confidence: DeadlineInfo["confidence"] =
    deadlineSource === "extracted" ? "medium" : "high";

  return {
    daysRemaining,
    confidence,
    formattedDate,
  };
}

function formatInrNumber(val: number, locale: string = "en"): string {
  return val.toLocaleString(resolveIntlLocale(locale));
}

function formatLpaValue(val: number, locale: string = "en"): string {
  const lpa = val / 100_000;
  return Number.isInteger(lpa)
    ? lpa.toLocaleString(resolveIntlLocale(locale))
    : lpa.toLocaleString(resolveIntlLocale(locale), {
        minimumFractionDigits: 1,
        maximumFractionDigits: 1,
      });
}

export interface LocalizedCompensationLabels {
  unstated?: string;
  estSuffix?: string;
  perMonth?: string;
  perYear?: string;
  lpaSuffix?: string;
}

export function formatCompensation(
  job: MatchJobSummaryPublic,
  locale: string = "en",
  labels?: LocalizedCompensationLabels,
): string {
  const currency = (job.currency || "INR").trim().toUpperCase();
  const isYearly =
    job.compensation_period === "yearly" ||
    job.compensation_period === "annual" ||
    job.opportunity_type === "job";

  const minVal = job.opportunity_type === "internship" ? job.stipend_min : job.salary_min;
  const maxVal = job.opportunity_type === "internship" ? job.stipend_max : job.salary_max;

  const lo = minVal ?? maxVal ?? null;
  const hi = maxVal ?? minVal ?? null;
  if (lo === null || lo <= 0) {
    return labels?.unstated ?? "Compensation unstated";
  }

  const estSuffix = job.is_estimated ? (labels?.estSuffix ?? " (Est.)") : "";
  const intlLoc = resolveIntlLocale(locale);
  if (currency !== "INR") {
    if (hi !== null && hi > lo) {
      return `${currency} ${lo.toLocaleString(intlLoc)} – ${hi.toLocaleString(intlLoc)}${estSuffix}`;
    }
    return `${currency} ${lo.toLocaleString(intlLoc)}${estSuffix}`;
  }

  if (isYearly && lo >= 100_000) {
    const lpaSuffix = labels?.lpaSuffix ?? " LPA";
    if (hi !== null && hi > lo) {
      return `₹${formatLpaValue(lo, locale)}–${formatLpaValue(hi, locale)}${lpaSuffix}${estSuffix}`;
    }
    return `₹${formatLpaValue(lo, locale)}${lpaSuffix}${estSuffix}`;
  }

  const periodSuffix =
    job.compensation_period === "monthly" || job.opportunity_type === "internship"
      ? (labels?.perMonth ?? "/mo")
      : (labels?.perYear ?? "/yr");

  if (hi !== null && hi > lo) {
    return `₹${formatInrNumber(lo, locale)} – ₹${formatInrNumber(hi, locale)}${periodSuffix}${estSuffix}`;
  }
  return `₹${formatInrNumber(lo, locale)}${periodSuffix}${estSuffix}`;
}

export function formatLocationLabel(
  job: MatchJobSummaryPublic,
  labels?: { remoteSuffix?: string; remoteIndia?: string; defaultCountry?: string },
): string {
  const city = (job.location || job.location_raw || "").trim();
  if (city && job.is_remote && !city.toLowerCase().includes("remote")) {
    return `${city}${labels?.remoteSuffix ?? " · Remote OK"}`;
  }
  if (city) {
    return city;
  }
  if (job.is_remote) {
    return labels?.remoteIndia ?? "Remote (India)";
  }
  return job.country || (labels?.defaultCountry ?? "India");
}

export function formatPriorityMeta(
  priority: ApplyPriority,
  deadlineIso?: string | null,
  deadlineSource?: string | null,
): {
  label: string;
  key: "priorityApplySoon" | "priorityGoodFit" | "priorityWorthALook";
  variant: "danger" | "accent" | "neutral";
} {
  const hasKnownDeadline =
    Boolean(deadlineIso) && deadlineSource !== "unknown" && deadlineSource !== "none";
  if (priority === "apply_soon" && hasKnownDeadline) {
    return { label: "Apply soon", key: "priorityApplySoon", variant: "danger" };
  }
  if (priority === "apply_soon" || priority === "good_fit") {
    return { label: "Good fit", key: "priorityGoodFit", variant: "accent" };
  }
  return { label: "Worth a look", key: "priorityWorthALook", variant: "neutral" };
}

export function getSafeExternalUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (/^https?:\/\//i.test(trimmed)) {
    return trimmed;
  }
  return null;
}

export function formatTimestampIst(
  iso: string | null | undefined,
  locale: string = "en",
): string | null {
  if (!iso) return null;
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return null;
  return new Intl.DateTimeFormat(resolveIntlLocale(locale), {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Asia/Kolkata",
  }).format(dt);
}

export interface DisplaySourceAttribution {
  label: string;
  href: string | null;
}

export function getJobSourceAttribution(job: {
  origin?: string | null;
  source_label?: string | null;
  source_attribution?: string | null;
}): DisplaySourceAttribution | null {
  const origin = job.origin ?? "official_api";
  if (origin === "user_capture") {
    return {
      label: job.source_label?.trim() || "Added by you",
      href: null,
    };
  }
  if (origin === "manual_csv") {
    return null;
  }
  const rawLabel = (job.source_label || job.source_attribution || "").trim();
  if (rawLabel.toLowerCase().includes("adzuna")) {
    return {
      label: "Jobs by Adzuna",
      href: "https://www.adzuna.in",
    };
  }
  return null;
}
