import { redirect } from "next/navigation";

import { MatchesDashboard } from "@/components/matches-dashboard";
import { SessionUnavailable } from "@/components/session-unavailable";
import { selectReadyActiveResume } from "@/lib/resume-labels";
import {
  getServerMatches,
  getServerProfileState,
  getServerResumesState,
  getServerSession,
} from "@/lib/server-auth";

export default async function DashboardPage() {
  const [{ user, needsRefresh, temporaryError }, { resumes }, profileState, matchesState] =
    await Promise.all([
      getServerSession(),
      getServerResumesState(),
      getServerProfileState(),
      getServerMatches({ limit: 20, offset: 0 }),
    ]);

  if (temporaryError) {
    return <SessionUnavailable retryHref="/dashboard" />;
  }
  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Fdashboard");
    }
    redirect("/login");
  }

  const firstName = user.full_name.trim().split(/\s+/)[0] || "there";
  const activeResume = selectReadyActiveResume(resumes);
  const hasConfirmedProfile = Boolean(profileState.active?.confirmed_by_user);
  const hasDraftProfile = Boolean(profileState.draft);

  return (
    <MatchesDashboard
      firstName={firstName}
      emailVerified={user.email_verified}
      hasConfirmedProfile={hasConfirmedProfile}
      hasDraftProfile={hasDraftProfile}
      activeResumeFilename={activeResume?.original_filename ?? null}
      initialMatches={matchesState.data}
      initialErrorMessage={
        matchesState.errorStatus && matchesState.errorStatus !== 404
          ? "Could not load your matches right now. Please click Try again."
          : null
      }
    />
  );
}
