import { cookies } from "next/headers";
import { cache } from "react";

import type {
  AdminAuditLogListResponse,
  AdminFlagListResponse,
  AdminOverviewResponse,
  MatchDetailPublic,
  MatchListResponse,
  NotificationListResponse,
  PreferencesPublic,
  ProfileVersionItem,
  ProfileWorkspaceStatePublic,
  ResumeDetail,
  ResumePublic,
  SavedJobsListResponse,
  SavedSearchListResponse,
  SkillTaxonomyItem,
  TrackerAnalyticsResponse,
  TrackerBoardResponse,
  UserJobStatus,
  UserPublic,
} from "@/lib/api-client";

const BACKEND_INTERNAL_URL = (process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

export const getServerCookieHeader = cache(async (): Promise<string> => {
  const cookieStore = await cookies();
  return cookieStore
    .getAll()
    .map((c) => `${c.name}=${c.value}`)
    .join("; ");
});

export const getServerSession = cache(async (): Promise<{
  user: UserPublic | null;
  hasSession: boolean;
  needsRefresh: boolean;
  temporaryError: boolean;
}> => {
  const cookieStore = await cookies();
  const cookieHeader = await getServerCookieHeader();
  const hasSession = cookieStore.get("has_session")?.value === "1";

  if (!cookieHeader) {
    return { user: null, hasSession, needsRefresh: hasSession, temporaryError: false };
  }

  try {
    const response = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/me`, {
      method: "GET",
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (response.ok) {
      const user = (await response.json()) as UserPublic;
      return { user, hasSession, needsRefresh: false, temporaryError: false };
    }
    if (response.status === 401 || response.status === 403) {
      return { user: null, hasSession, needsRefresh: hasSession, temporaryError: false };
    }
    return { user: null, hasSession, needsRefresh: false, temporaryError: true };
  } catch {
    return { user: null, hasSession, needsRefresh: false, temporaryError: true };
  }
});

export async function getServerResumesState(): Promise<{
  resumes: ResumePublic[];
  activeDetail: ResumeDetail | null;
}> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return { resumes: [], activeDetail: null };
  }

  try {
    const listRes = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/resumes`, {
      method: "GET",
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!listRes.ok) {
      return { resumes: [], activeDetail: null };
    }
    const resumes = (await listRes.json()) as ResumePublic[];
    const primary = resumes.find((r) => r.is_active) ?? resumes[0] ?? null;
    if (!primary) {
      return { resumes, activeDetail: null };
    }

    const detailRes = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/resumes/${primary.id}`, {
      method: "GET",
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    const activeDetail = detailRes.ok ? ((await detailRes.json()) as ResumeDetail) : null;
    return { resumes, activeDetail };
  } catch {
    return { resumes: [], activeDetail: null };
  }
}

export async function getServerProfileWorkspace(): Promise<{
  state: ProfileWorkspaceStatePublic;
  versions: ProfileVersionItem[];
  taxonomy: SkillTaxonomyItem[];
  resumeDetailsById: Record<string, ResumeDetail>;
}> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return {
      state: { active: null, draft: null },
      versions: [],
      taxonomy: [],
      resumeDetailsById: {},
    };
  }

  try {
    const [stateRes, versionsRes, taxRes] = await Promise.all([
      fetch(`${BACKEND_INTERNAL_URL}/api/v1/profile/state`, {
        headers: { Cookie: cookieHeader },
        cache: "no-store",
      }),
      fetch(`${BACKEND_INTERNAL_URL}/api/v1/profile/versions`, {
        headers: { Cookie: cookieHeader },
        cache: "no-store",
      }),
      fetch(`${BACKEND_INTERNAL_URL}/api/v1/skills/taxonomy`, {
        headers: { Cookie: cookieHeader },
        cache: "no-store",
      }),
    ]);

    const state: ProfileWorkspaceStatePublic = stateRes.ok
      ? ((await stateRes.json()) as ProfileWorkspaceStatePublic)
      : { active: null, draft: null };
    const versions: ProfileVersionItem[] = versionsRes.ok
      ? ((await versionsRes.json()) as ProfileVersionItem[])
      : [];
    const taxonomy: SkillTaxonomyItem[] = taxRes.ok
      ? ((await taxRes.json()) as SkillTaxonomyItem[])
      : [];

    const resumeIds = Array.from(
      new Set(
        [state.active?.resume_id, state.draft?.resume_id, ...versions.map((v) => v.resume_id)].filter(
          (id): id is string => Boolean(id),
        ),
      ),
    );

    const detailEntries = await Promise.all(
      resumeIds.map(async (id) => {
        const res = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/resumes/${id}`, {
          headers: { Cookie: cookieHeader },
          cache: "no-store",
        });
        if (!res.ok) return null;
        return [id, (await res.json()) as ResumeDetail] as const;
      }),
    );

    const resumeDetailsById: Record<string, ResumeDetail> = {};
    for (const entry of detailEntries) {
      if (entry) {
        resumeDetailsById[entry[0]] = entry[1];
      }
    }

    return { state, versions, taxonomy, resumeDetailsById };
  } catch {
    return {
      state: { active: null, draft: null },
      versions: [],
      taxonomy: [],
      resumeDetailsById: {},
    };
  }
}

export async function getServerPreferences(): Promise<PreferencesPublic | null> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return null;
  }
  try {
    const res = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/preferences`, {
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) {
      return null;
    }
    return (await res.json()) as PreferencesPublic;
  } catch {
    return null;
  }
}

export async function getServerProfileState(): Promise<ProfileWorkspaceStatePublic> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return { active: null, draft: null };
  }
  try {
    const res = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/profile/state`, {
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) {
      return { active: null, draft: null };
    }
    return (await res.json()) as ProfileWorkspaceStatePublic;
  } catch {
    return { active: null, draft: null };
  }
}

export async function getServerMatches(params?: {
  limit?: number;
  offset?: number;
}): Promise<{ data: MatchListResponse | null; errorStatus: number | null }> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return { data: null, errorStatus: 401 };
  }
  const qs = new URLSearchParams();
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  try {
    const res = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/matches${suffix}`, {
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) {
      return { data: null, errorStatus: res.status };
    }
    return { data: (await res.json()) as MatchListResponse, errorStatus: null };
  } catch {
    return { data: null, errorStatus: 503 };
  }
}

export async function getServerSavedJobs(
  status?: Exclude<UserJobStatus, "new">,
): Promise<{ data: SavedJobsListResponse | null; errorStatus: number | null }> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return { data: null, errorStatus: 401 };
  }
  const suffix = status ? `?status=${encodeURIComponent(status)}` : "";
  try {
    const res = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/jobs/saved${suffix}`, {
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) {
      return { data: null, errorStatus: res.status };
    }
    return { data: (await res.json()) as SavedJobsListResponse, errorStatus: null };
  } catch {
    return { data: null, errorStatus: 503 };
  }
}

export async function getServerJobDetail(jobId: string): Promise<{
  data: MatchDetailPublic | null;
  notFound: boolean;
  errorStatus: number | null;
}> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return { data: null, notFound: false, errorStatus: 401 };
  }
  try {
    const res = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/jobs/${encodeURIComponent(jobId)}`, {
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (res.status === 404 || res.status === 422) {
      return { data: null, notFound: true, errorStatus: res.status };
    }
    if (!res.ok) {
      return { data: null, notFound: false, errorStatus: res.status };
    }
    return { data: (await res.json()) as MatchDetailPublic, notFound: false, errorStatus: null };
  } catch {
    return { data: null, notFound: false, errorStatus: 503 };
  }
}

export async function getServerNotifications(params?: {
  limit?: number;
  offset?: number;
  unreadOnly?: boolean;
}): Promise<{ data: NotificationListResponse | null; errorStatus: number | null }> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return { data: null, errorStatus: 401 };
  }
  const qs = new URLSearchParams();
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  if (params?.unreadOnly) qs.set("unread_only", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  try {
    const res = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/notifications${suffix}`, {
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) {
      return { data: null, errorStatus: res.status };
    }
    return { data: (await res.json()) as NotificationListResponse, errorStatus: null };
  } catch {
    return { data: null, errorStatus: 503 };
  }
}

export async function getServerSavedSearches(): Promise<{
  data: SavedSearchListResponse | null;
  errorStatus: number | null;
}> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return { data: null, errorStatus: 401 };
  }
  try {
    const res = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/saved-searches`, {
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) {
      return { data: null, errorStatus: res.status };
    }
    return { data: (await res.json()) as SavedSearchListResponse, errorStatus: null };
  } catch {
    return { data: null, errorStatus: 503 };
  }
}

export async function getServerTrackerData(): Promise<{
  data: TrackerBoardResponse | null;
  errorStatus: number | null;
}> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return { data: null, errorStatus: 401 };
  }
  try {
    const res = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/tracker`, {
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) {
      return { data: null, errorStatus: res.status };
    }
    return { data: (await res.json()) as TrackerBoardResponse, errorStatus: null };
  } catch {
    return { data: null, errorStatus: 503 };
  }
}

export async function getServerTrackerAnalytics(): Promise<{
  data: TrackerAnalyticsResponse | null;
  errorStatus: number | null;
}> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return { data: null, errorStatus: 401 };
  }
  try {
    const res = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/tracker/analytics`, {
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) {
      return { data: null, errorStatus: res.status };
    }
    return { data: (await res.json()) as TrackerAnalyticsResponse, errorStatus: null };
  } catch {
    return { data: null, errorStatus: 503 };
  }
}

export async function getServerAdminOverview(): Promise<{
  data: AdminOverviewResponse | null;
  errorStatus: number | null;
}> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return { data: null, errorStatus: 401 };
  }
  try {
    const res = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/admin/overview`, {
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) {
      return { data: null, errorStatus: res.status };
    }
    return { data: (await res.json()) as AdminOverviewResponse, errorStatus: null };
  } catch {
    return { data: null, errorStatus: 503 };
  }
}

export async function getServerAdminFlags(
  status: "open" | "resolved" | "dismissed" | "all" = "open",
): Promise<{
  data: AdminFlagListResponse | null;
  errorStatus: number | null;
}> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return { data: null, errorStatus: 401 };
  }
  try {
    const res = await fetch(
      `${BACKEND_INTERNAL_URL}/api/v1/admin/flags?status=${encodeURIComponent(status)}&limit=50`,
      {
        headers: { Cookie: cookieHeader },
        cache: "no-store",
      },
    );
    if (!res.ok) {
      return { data: null, errorStatus: res.status };
    }
    return { data: (await res.json()) as AdminFlagListResponse, errorStatus: null };
  } catch {
    return { data: null, errorStatus: 503 };
  }
}

export async function getServerAdminAuditLogs(): Promise<{
  data: AdminAuditLogListResponse | null;
  errorStatus: number | null;
}> {
  const cookieHeader = await getServerCookieHeader();
  if (!cookieHeader) {
    return { data: null, errorStatus: 401 };
  }
  try {
    const res = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/admin/audit-logs?limit=50`, {
      headers: { Cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) {
      return { data: null, errorStatus: res.status };
    }
    return { data: (await res.json()) as AdminAuditLogListResponse, errorStatus: null };
  } catch {
    return { data: null, errorStatus: 503 };
  }
}
