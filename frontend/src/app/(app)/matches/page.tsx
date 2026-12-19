import { redirect } from "next/navigation";

import { PoolListingsWorkspace } from "@/components/pool-listings-workspace";
import { SessionUnavailable } from "@/components/session-unavailable";
import {
  getServerMatches,
  getServerProfileState,
  getServerSession,
} from "@/lib/server-auth";

export default async function MatchesPage({
  searchParams,
}: {
  searchParams: Promise<{ job?: string }>;
}) {
  const [{ user, needsRefresh, temporaryError }, profileState, matchesState, resolvedSearch] =
    await Promise.all([
      getServerSession(),
      getServerProfileState(),
      getServerMatches({ limit: 20, offset: 0 }),
      searchParams,
    ]);

  if (temporaryError) {
    return <SessionUnavailable retryHref="/matches" />;
  }
  if (!user) {
    if (needsRefresh) {
      redirect("/api/v1/auth/session?next=%2Fmatches");
    }
    redirect("/login?next=%2Fmatches");
  }

  return (
    <PoolListingsWorkspace
      hasConfirmedProfile={Boolean(profileState.active?.confirmed_by_user)}
      hasDraftProfile={Boolean(profileState.draft)}
      initialMatches={matchesState.data}
      initialSelectedJobId={resolvedSearch.job ?? null}
      initialErrorMessage={
        matchesState.errorStatus && matchesState.errorStatus !== 404
          ? "Could not load your matches right now. Please click Try again."
          : null
      }
    />
  );
}
