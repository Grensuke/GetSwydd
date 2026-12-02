import { cookies } from "next/headers";
import { cache } from "react";

import type { ResumeDetail, ResumePublic, UserPublic } from "@/lib/api-client";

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
