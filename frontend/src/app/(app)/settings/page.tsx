import { redirect } from "next/navigation";

import { ApplicationAnswersCard } from "@/components/application-answers-card";
import { ExtensionConnectionCard } from "@/components/extension-connection-card";
import { PreferencesForm } from "@/components/preferences-form";
import { SessionUnavailable } from "@/components/session-unavailable";
import { SettingsForm } from "@/components/settings-form";
import { getServerPreferences, getServerSession } from "@/lib/server-auth";

export default async function SettingsPage() {
  const { user, needsRefresh, temporaryError } = await getServerSession();
  if (temporaryError) {
    return <SessionUnavailable retryHref="/settings" />;
  }
  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Fsettings");
    }
    redirect("/login");
  }

  const preferences = await getServerPreferences();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px]">
          Settings &amp; preferences
        </h1>
        <p className="mt-1 text-[16px] text-text-muted">
          Configure job matching filters, daily digest delivery, timezone, and account privacy details.
        </p>
      </div>

      <PreferencesForm
        initialPreferences={preferences}
        timezone={user.timezone}
        enableUnsavedGuard
      />

      <ApplicationAnswersCard />

      <ExtensionConnectionCard />

      <SettingsForm initialUser={user} />
    </div>
  );
}
