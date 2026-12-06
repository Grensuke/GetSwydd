import type { NotificationPublic } from "@/lib/api-client";

export interface NotificationDayGroup {
  key: string;
  label: string;
  items: NotificationPublic[];
}

export interface DigestJobEntry {
  jobId: string | null;
  title: string;
  company: string;
  finalScore: number | null;
  deadline: string | null;
  daysLeft: number | null;
}

function calendarKeyInZone(date: Date, timeZone: string): string {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(date);
  } catch {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Kolkata",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(date);
  }
}

export function formatDayLabel(dayKey: string, todayKey: string, yesterdayKey: string): string {
  if (dayKey === todayKey) return "Today";
  if (dayKey === yesterdayKey) return "Yesterday";
  const [y, m, d] = dayKey.split("-").map(Number);
  if (!y || !m || !d) return dayKey;
  return new Intl.DateTimeFormat("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(Date.UTC(y, m - 1, d)));
}

export function groupNotificationsByDay(
  items: readonly NotificationPublic[],
  timeZone = "Asia/Kolkata",
  now: Date = new Date(),
): NotificationDayGroup[] {
  const todayKey = calendarKeyInZone(now, timeZone);
  const yesterdayKey = calendarKeyInZone(new Date(now.getTime() - 86_400_000), timeZone);

  const groupsMap = new Map<string, NotificationPublic[]>();
  for (const item of items) {
    const dt = new Date(item.sent_at ?? item.created_at);
    const key = Number.isNaN(dt.getTime()) ? todayKey : calendarKeyInZone(dt, timeZone);
    const existing = groupsMap.get(key);
    if (existing) {
      existing.push(item);
    } else {
      groupsMap.set(key, [item]);
    }
  }

  return Array.from(groupsMap.entries()).map(([key, groupItems]) => ({
    key,
    label: formatDayLabel(key, todayKey, yesterdayKey),
    items: groupItems,
  }));
}

export function formatNotificationClock(iso: string, timeZone = "Asia/Kolkata"): string {
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "";
  try {
    return new Intl.DateTimeFormat("en-IN", {
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
      timeZone,
    }).format(dt);
  } catch {
    return new Intl.DateTimeFormat("en-IN", {
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
      timeZone: "Asia/Kolkata",
    }).format(dt);
  }
}

export function readStringField(
  payload: Record<string, unknown>,
  key: string,
  fallback = "",
): string {
  const val = payload[key];
  return typeof val === "string" ? val : fallback;
}

export function readNumberField(payload: Record<string, unknown>, key: string): number | null {
  const val = payload[key];
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

export function readReasonsList(payload: Record<string, unknown>): string[] {
  const val = payload.reasons;
  if (!Array.isArray(val)) return [];
  return val.filter((item): item is string => typeof item === "string" && item.trim().length > 0);
}

export function readDigestList(
  payload: Record<string, unknown>,
  key: "matches" | "deadlines",
): DigestJobEntry[] {
  const val = payload[key];
  if (!Array.isArray(val)) return [];
  const out: DigestJobEntry[] = [];
  for (const raw of val) {
    if (!raw || typeof raw !== "object") continue;
    const obj = raw as Record<string, unknown>;
    out.push({
      jobId: typeof obj.job_id === "string" ? obj.job_id : null,
      title: typeof obj.title === "string" ? obj.title : "Opportunity",
      company: typeof obj.company === "string" ? obj.company : "Company",
      finalScore: typeof obj.final_score === "number" ? obj.final_score : null,
      deadline: typeof obj.deadline === "string" ? obj.deadline : null,
      daysLeft: typeof obj.days_left === "number" ? obj.days_left : null,
    });
  }
  return out;
}
