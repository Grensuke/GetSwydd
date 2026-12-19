"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { ApplyKitPanel } from "@/components/apply-kit-panel";
import { FlagJobButton } from "@/components/flag-job-button";
import { InterviewPrepPanel } from "@/components/interview-prep-panel";
import { OpportunityDetailPanel } from "@/components/opportunity-detail-panel";
import { TailoringPanel } from "@/components/tailoring-panel";
import { Button } from "@/components/ui/button";
import {
  apiClient,
  extractApiError,
  type MatchDetailPublic,
  type UserJobStatus,
} from "@/lib/api-client";

export function JobDetailView({ initialDetail }: { initialDetail: MatchDetailPublic }) {
  const router = useRouter();
  const [detail, setDetail] = useState<MatchDetailPublic>(initialDetail);
  const [busyStatus, setBusyStatus] = useState(false);

  async function handleDeleteCaptured(jobId: string) {
    setBusyStatus(true);
    const { error, response } = await apiClient.DELETE("/api/v1/captures/{job_id}", {
      params: { path: { job_id: jobId } },
    });
    setBusyStatus(false);

    if (error || !response.ok) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }

    toast.success("Captured opening deleted.");
    router.push("/matches");
    router.refresh();
  }

  async function handleStatusChange(jobId: string, nextStatus: UserJobStatus) {
    setBusyStatus(true);
    const { data, error, response } = await apiClient.PUT("/api/v1/jobs/{job_id}/status", {
      params: { path: { job_id: jobId } },
      body: { status: nextStatus },
    });
    setBusyStatus(false);

    if (error || !response.ok || !data) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }

    setDetail((prev) => ({
      ...prev,
      user_status: data.status,
      match: prev.match ? { ...prev.match, user_status: data.status } : null,
    }));

    if (nextStatus === "saved") toast.success("Saved to your tracker.");
    else if (nextStatus === "applied") toast.success("Marked as applied.");
    else if (nextStatus === "dismissed") toast.success("Opening dismissed.");
    else toast.success("Updated status.");
  }

  function handleApplyKitStatusSynced(nextStatus: UserJobStatus) {
    setDetail((prev) => ({
      ...prev,
      user_status: nextStatus,
      match: prev.match ? { ...prev.match, user_status: nextStatus } : null,
    }));
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button asChild variant="ghost" size="sm" className="min-h-[44px]">
          <Link href="/matches">
            <ArrowLeft className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            <span>Back to matches</span>
          </Link>
        </Button>

        <div className="flex flex-wrap items-center gap-2">
          <FlagJobButton jobId={detail.job.id} visibility={detail.job.visibility} />
          <Button asChild variant="ghost" size="sm" className="min-h-[44px]">
            <Link href="/tracker">Open application tracker</Link>
          </Button>
          <Button asChild variant="ghost" size="sm" className="min-h-[44px]">
            <Link href="/saved">View saved &amp; applied</Link>
          </Button>
        </div>
      </div>

      <OpportunityDetailPanel
        detail={detail}
        busyStatus={busyStatus}
        glass
        onStatusChange={handleStatusChange}
        onDeleteCaptured={handleDeleteCaptured}
      />

      <TailoringPanel jobId={detail.job.id} />

      <InterviewPrepPanel jobId={detail.job.id} />

      <ApplyKitPanel
        jobId={detail.job.id}
        onUserStatusSynced={handleApplyKitStatusSynced}
      />
    </div>
  );
}
