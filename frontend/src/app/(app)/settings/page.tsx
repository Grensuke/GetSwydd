import { redirect } from "next/navigation";

import { SettingsForm } from "@/components/settings-form";
import { getServerSession } from "@/lib/server-auth";

export default async function SettingsPage() {
  const { user, needsRefresh } = await getServerSession();
  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Fsettings");
    }
    redirect("/login");
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-text">Settings</h1>
        <p className="mt-1 text-[16px] text-text-muted">
          Manage your profile details, preferred timezone, and privacy notice status.
        </p>
      </div>
      <SettingsForm initialUser={user} />
    </div>
  );
}
