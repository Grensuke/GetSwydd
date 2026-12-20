import { redirect } from "next/navigation";
import { getTranslations } from "next-intl/server";

import { ApplicationAnswersCard } from "@/components/application-answers-card";
import { ExtensionConnectionCard } from "@/components/extension-connection-card";
import { LanguageVoiceSettingsCard } from "@/components/language-voice-settings-card";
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

  const [preferences, t] = await Promise.all([
    getServerPreferences(),
    getTranslations("settings"),
  ]);

  return (
    <div className="space-y-6">
      <div>
        <h1 tabIndex={-1} className="text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px] focus:outline-none">
          {t("pageTitle")}
        </h1>
        <p className="mt-1 text-[16px] text-text-muted">{t("pageSubtitle")}</p>
      </div>

      <LanguageVoiceSettingsCard />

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
