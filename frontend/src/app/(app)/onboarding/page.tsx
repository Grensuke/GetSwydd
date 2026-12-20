import { redirect } from "next/navigation";
import { getTranslations } from "next-intl/server";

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

  const [{ resumes, activeDetail }, profileWorkspace, preferences, t] = await Promise.all([
    getServerResumesState(),
    getServerProfileWorkspace(),
    getServerPreferences(),
    getTranslations("onboardingPage"),
  ]);

  return (
    <div className="space-y-6">
      <div>
        <h1 tabIndex={-1} className="text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px] focus:outline-none">
          {t("pageTitle")}
        </h1>
        <p className="mt-1 text-[16px] text-text-muted">{t("pageSubtitle")}</p>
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
