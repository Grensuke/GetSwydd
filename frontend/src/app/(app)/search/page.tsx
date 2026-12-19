import { redirect } from "next/navigation";

import { SearchWorkspace } from "@/components/search-workspace";
import { SessionUnavailable } from "@/components/session-unavailable";
import {
  getServerProfileState,
  getServerSavedSearches,
  getServerSession,
} from "@/lib/server-auth";

export default async function SearchPage({
  searchParams,
}: {
  searchParams: Promise<{ q?: string }>;
}) {
  const [{ user, needsRefresh, temporaryError }, savedState, profileState, resolvedSearch] =
    await Promise.all([
      getServerSession(),
      getServerSavedSearches(),
      getServerProfileState(),
      searchParams,
    ]);

  if (temporaryError) {
    return <SessionUnavailable retryHref="/search" />;
  }
  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Fsearch");
    }
    redirect("/login");
  }

  return (
    <SearchWorkspace
      initialSavedSearches={savedState.data?.items ?? []}
      maxSavedSearches={savedState.data?.max_saved_searches ?? 10}
      hasConfirmedProfile={Boolean(profileState.active?.confirmed_by_user)}
      initialQuery={resolvedSearch.q ?? ""}
    />
  );
}
