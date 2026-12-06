import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { AppShell } from "@/components/app-shell";
import { SessionUnavailable } from "@/components/session-unavailable";
import { getServerNotifications, getServerSession } from "@/lib/server-auth";

export default async function AppGroupLayout({ children }: { children: ReactNode }) {
  const { user, needsRefresh, temporaryError } = await getServerSession();

  if (temporaryError) {
    return <SessionUnavailable retryHref="/dashboard" />;
  }

  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Fdashboard");
    }
    redirect("/login");
  }

  const notifState = await getServerNotifications({ limit: 1 });
  const initialUnreadCount = notifState.data?.unread_count ?? 0;

  return (
    <AppShell initialUser={user} initialUnreadCount={initialUnreadCount}>
      {children}
    </AppShell>
  );
}
