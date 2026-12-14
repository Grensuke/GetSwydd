import { redirect } from "next/navigation";

import { CaptureWorkspace } from "@/components/capture-workspace";
import { SessionUnavailable } from "@/components/session-unavailable";
import { getServerSession } from "@/lib/server-auth";

export default async function CapturePage() {
  const { user, needsRefresh, temporaryError } = await getServerSession();
  if (temporaryError) {
    return <SessionUnavailable retryHref="/capture" />;
  }
  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=/capture");
    }
    redirect("/login?next=/capture");
  }

  return <CaptureWorkspace />;
}
