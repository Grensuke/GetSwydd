import { redirect } from "next/navigation";

import { NotificationsCenter } from "@/components/notifications-center";
import { SessionUnavailable } from "@/components/session-unavailable";
import { getServerNotifications, getServerSession } from "@/lib/server-auth";

export default async function NotificationsPage() {
  const { user, needsRefresh, temporaryError } = await getServerSession();
  if (temporaryError) {
    return <SessionUnavailable retryHref="/notifications" />;
  }
  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Fnotifications");
    }
    redirect("/login");
  }

  const { data, errorStatus } = await getServerNotifications({ limit: 30, offset: 0 });

  return (
    <NotificationsCenter
      initialData={data}
      initialErrorStatus={errorStatus}
      timezone={user.timezone}
      emailVerified={user.email_verified}
    />
  );
}
