import { redirect } from "next/navigation";
import { getTranslations } from "next-intl/server";

import { SessionUnavailable } from "@/components/session-unavailable";
import { TrackerWorkspace } from "@/components/tracker-workspace";
import {
  getServerSession,
  getServerTrackerAnalytics,
  getServerTrackerData,
} from "@/lib/server-auth";

export default async function TrackerPage() {
  const [{ user, needsRefresh, temporaryError }, boardState, analyticsState, t] = await Promise.all([
    getServerSession(),
    getServerTrackerData(),
    getServerTrackerAnalytics(),
    getTranslations("tracker"),
  ]);

  if (temporaryError) {
    return <SessionUnavailable retryHref="/tracker" />;
  }
  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Ftracker");
    }
    redirect("/login?next=%2Ftracker");
  }

  return (
    <TrackerWorkspace
      initialBoard={boardState.data}
      initialAnalytics={analyticsState.data}
      initialErrorMessage={
        boardState.errorStatus ? t("serverLoadError") : null
      }
    />
  );
}
