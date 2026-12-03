import { redirect } from "next/navigation";

import { OnboardingStepper } from "@/components/onboarding-stepper";
import { SessionUnavailable } from "@/components/session-unavailable";
import {
  getServerPreferences,
  getServerProfileWorkspace,
  getServerResumesState,
  getServerSession,
} from "@/lib/server-auth";

export default async function OnboardingPage() {
  const { user, needsRefresh, temporaryError } = await getServerSession();
  if (temporaryError) {
    return <SessionUnavailable retryHref="/onboarding" />;
  }
  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Fonboarding");
    }
    redirect("/login");
  }

  const [{ resumes, activeDetail }, profileWorkspace, preferences] = await Promise.all([
    getServerResumesState(),
    getServerProfileWorkspace(),
    getServerPreferences(),
  ]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px]">
          Resume upload &amp; onboarding
        </h1>
        <p className="mt-1 text-[16px] text-text-muted">
          Upload your PDF or Word (.docx) resume, inspect extracted skills, confirm your profile, and
          set matching preferences.
        </p>
      </div>
      <OnboardingStepper
        initialResumes={resumes}
        initialSelectedDetail={activeDetail}
        initialProfileState={profileWorkspace.state}
        initialPreferences={preferences}
        timezone={user.timezone}
      />
    </div>
  );
}
