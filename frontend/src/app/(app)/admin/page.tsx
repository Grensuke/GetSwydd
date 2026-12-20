import { redirect } from "next/navigation";
import { getTranslations } from "next-intl/server";

import { AdminWorkspace } from "@/components/admin-workspace";
import { SessionUnavailable } from "@/components/session-unavailable";
import {
  getServerAdminAuditLogs,
  getServerAdminFlags,
  getServerAdminOverview,
  getServerSession,
} from "@/lib/server-auth";

export default async function AdminPage() {
  const { user, needsRefresh, temporaryError } = await getServerSession();
  if (temporaryError) {
    return <SessionUnavailable retryHref="/admin" />;
  }
  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Fadmin");
    }
    redirect("/login?next=%2Fadmin");
  }

  if (user.role !== "admin") {
    return <AdminWorkspace restricted />;
  }

  const [overviewState, flagsState, auditState, t] = await Promise.all([
    getServerAdminOverview(),
    getServerAdminFlags("open"),
    getServerAdminAuditLogs(),
    getTranslations("admin"),
  ]);

  const anyErr = overviewState.errorStatus ?? flagsState.errorStatus ?? auditState.errorStatus;

  return (
    <AdminWorkspace
      initialOverview={overviewState.data}
      initialFlags={flagsState.data}
      initialAuditLogs={auditState.data}
      initialErrorMessage={anyErr ? t("serverLoadError") : null}
    />
  );
}
