import { redirect } from "next/navigation";

import { SavedJobsWorkspace } from "@/components/saved-jobs-workspace";
import { SessionUnavailable } from "@/components/session-unavailable";
import { getServerSavedJobs, getServerSession } from "@/lib/server-auth";

export default async function SavedPage() {
  const [{ user, needsRefresh, temporaryError }, savedState] = await Promise.all([
    getServerSession(),
    getServerSavedJobs(),
  ]);

  if (temporaryError) {
    return <SessionUnavailable retryHref="/saved" />;
  }
  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Fsaved");
    }
    redirect("/login");
  }

  return (
    <SavedJobsWorkspace
      initialItems={savedState.data?.items ?? []}
      initialErrorMessage={
        savedState.errorStatus
          ? "Could not load your saved openings right now. Click Retry to reload."
          : null
      }
    />
  );
}
