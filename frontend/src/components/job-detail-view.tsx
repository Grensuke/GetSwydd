"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useTranslations } from "next-intl";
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
import { formatApiError } from "@/lib/i18n/errors";

export function JobDetailView({ initialDetail }: { initialDetail: MatchDetailPublic }) {
  const t = useTranslations("jobDetail");
  const tMatches = useTranslations("matches");
  const tSaved = useTranslations("saved");
  const tErr = useTranslations("errors");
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
      const parsed = extractApiError(error, response.status);
      toast.error(tErr(formatApiError(parsed.code, response.status)));
      return;
    }

    toast.success(tSaved("deletedCapturedToast"));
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
      const parsed = extractApiError(error, response.status);
      toast.error(tErr(formatApiError(parsed.code, response.status)));
      return;
    }

    setDetail((prev) => ({
      ...prev,
      user_status: data.status,
      match: prev.match ? { ...prev.match, user_status: data.status } : null,
    }));

    if (nextStatus === "saved") toast.success(tMatches("savedState"));
    else if (nextStatus === "applied") toast.success(tMatches("appliedState"));
    else if (nextStatus === "dismissed") toast.success(tMatches("dismissAction"));
    else toast.success(tSaved("movedToSavedToast"));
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
            <span>{t("backToMatches")}</span>
          </Link>
        </Button>

        <div className="flex flex-wrap items-center gap-2">
          <FlagJobButton jobId={detail.job.id} visibility={detail.job.visibility} />
          <Button asChild variant="ghost" size="sm" className="min-h-[44px]">
            <Link href="/tracker">{t("openTracker")}</Link>
          </Button>
          <Button asChild variant="ghost" size="sm" className="min-h-[44px]">
            <Link href="/saved">{t("viewSaved")}</Link>
          </Button>
        </div>
      </div>

      <h1 tabIndex={-1} lang="en" className="sr-only focus:outline-none">
        {detail.job.title} — {detail.job.company}
      </h1>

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
