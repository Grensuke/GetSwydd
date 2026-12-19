import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { EmptyState } from "@/components/empty-state";
import { JobDetailView } from "@/components/job-detail-view";
import { SessionUnavailable } from "@/components/session-unavailable";
import { Button } from "@/components/ui/button";
import { getServerJobDetail, getServerSession } from "@/lib/server-auth";

export default async function JobDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const [{ user, needsRefresh, temporaryError }, detailState] = await Promise.all([
    getServerSession(),
    getServerJobDetail(id),
  ]);

  if (temporaryError) {
    return <SessionUnavailable retryHref={`/jobs/${encodeURIComponent(id)}`} />;
  }
  if (!user) {
    if (needsRefresh) {
      redirect(`/api/v1/auth/session?next=${encodeURIComponent(`/jobs/${id}`)}`);
    }
    redirect(`/login?next=${encodeURIComponent(`/jobs/${id}`)}`);
  }

  if (detailState.notFound) {
    notFound();
  }

  if (!detailState.data) {
    return (
      <EmptyState
        title="Unable to load job details"
        description="Something interrupted loading this role. Try returning to your dashboard or saved openings."
        action={
          <Button asChild variant="outline" className="min-h-[44px]">
            <Link href="/matches">Back to pool listings</Link>
          </Button>
        }
      />
    );
  }

  return <JobDetailView initialDetail={detailState.data} />;
}
