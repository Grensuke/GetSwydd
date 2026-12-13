import type { ApplyPriority, MatchJobSummaryPublic } from "@/lib/api-client";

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
  const formattedDate = new Intl.DateTimeFormat("en-IN", {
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

function formatInrNumber(val: number): string {
  return val.toLocaleString("en-IN");
}

function formatLpaValue(val: number): string {
  const lpa = val / 100_000;
  return Number.isInteger(lpa) ? `${lpa}` : lpa.toFixed(1);
}

export function formatCompensation(job: MatchJobSummaryPublic): string {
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
    return "Compensation unstated";
  }

  const estSuffix = job.is_estimated ? " (Est.)" : "";
  if (currency !== "INR") {
    if (hi !== null && hi > lo) {
      return `${currency} ${lo.toLocaleString("en-US")} – ${hi.toLocaleString("en-US")}${estSuffix}`;
    }
    return `${currency} ${lo.toLocaleString("en-US")}${estSuffix}`;
  }

  if (isYearly && lo >= 100_000) {
    if (hi !== null && hi > lo) {
      return `₹${formatLpaValue(lo)}–${formatLpaValue(hi)} LPA${estSuffix}`;
    }
    return `₹${formatLpaValue(lo)} LPA${estSuffix}`;
  }

  const periodSuffix =
    job.compensation_period === "monthly" || job.opportunity_type === "internship"
      ? "/mo"
      : "/yr";

  if (hi !== null && hi > lo) {
    return `₹${formatInrNumber(lo)} – ₹${formatInrNumber(hi)}${periodSuffix}${estSuffix}`;
  }
  return `₹${formatInrNumber(lo)}${periodSuffix}${estSuffix}`;
}

export function formatLocationLabel(job: MatchJobSummaryPublic): string {
  const city = (job.location || job.location_raw || "").trim();
  if (city && job.is_remote && !city.toLowerCase().includes("remote")) {
    return `${city} · Remote OK`;
  }
  if (city) {
    return city;
  }
  if (job.is_remote) {
    return "Remote (India)";
  }
  return job.country || "India";
}

export function formatPriorityMeta(
  priority: ApplyPriority,
  deadlineIso?: string | null,
  deadlineSource?: string | null,
): {
  label: string;
  variant: "danger" | "accent" | "neutral";
} {
  const hasKnownDeadline =
    Boolean(deadlineIso) && deadlineSource !== "unknown" && deadlineSource !== "none";
  if (priority === "apply_soon" && hasKnownDeadline) {
    return { label: "Apply soon", variant: "danger" };
  }
  if (priority === "apply_soon" || priority === "good_fit") {
    return { label: "Good fit", variant: "accent" };
  }
  return { label: "Worth a look", variant: "neutral" };
}

export function getSafeExternalUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (/^https?:\/\//i.test(trimmed)) {
    return trimmed;
  }
  return null;
}

export function formatTimestampIst(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return null;
  return new Intl.DateTimeFormat("en-IN", {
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
