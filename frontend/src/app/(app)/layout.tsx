import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { AppShell } from "@/components/app-shell";
import { getServerSession } from "@/lib/server-auth";

export default async function AppGroupLayout({ children }: { children: ReactNode }) {
  const { user, needsRefresh } = await getServerSession();

  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Fdashboard");
    }
    redirect("/login");
  }

  return <AppShell initialUser={user}>{children}</AppShell>;
}
