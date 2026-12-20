import { redirect } from "next/navigation";
import { getTranslations } from "next-intl/server";

import { ProfileWorkspace } from "@/components/profile-workspace";
import { SessionUnavailable } from "@/components/session-unavailable";
import { getServerProfileWorkspace, getServerSession } from "@/lib/server-auth";

export default async function ProfilePage() {
  const { user, needsRefresh, temporaryError } = await getServerSession();
  if (temporaryError) {
    return <SessionUnavailable retryHref="/profile" />;
  }
  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Fprofile");
    }
    redirect("/login");
  }

  const [workspace, t] = await Promise.all([
    getServerProfileWorkspace(),
    getTranslations("profile"),
  ]);

  return (
    <div className="space-y-6">
      <div>
        <h1 tabIndex={-1} className="text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px] focus:outline-none">
          {t("pageTitle")}
        </h1>
        <p className="mt-1 text-[16px] text-text-muted">{t("pageSubtitle")}</p>
      </div>

      <ProfileWorkspace
        initialState={workspace.state}
        initialVersions={workspace.versions}
        taxonomy={workspace.taxonomy}
        initialResumeDetailsById={workspace.resumeDetailsById}
      />
    </div>
  );
}
