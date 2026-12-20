"use client";

import { Flag, CheckCircle2, Loader2 } from "lucide-react";
import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { apiClient, extractApiError, type FlagReason } from "@/lib/api-client";
import { formatApiError } from "@/lib/i18n/errors";

export function FlagJobButton({
  jobId,
  visibility,
}: {
  jobId: string;
  visibility: "shared" | "private";
}) {
  const t = useTranslations("tracker");
  const tErr = useTranslations("errors");
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState<FlagReason>("expired");
  const [details, setDetails] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [flagged, setFlagged] = useState(false);

  if (visibility !== "shared") {
    return null;
  }

  const flagReasons: ReadonlyArray<{ value: FlagReason; label: string }> = [
    { value: "expired", label: t("flagReasonExpired") },
    { value: "broken_link", label: t("flagReasonBroken") },
    { value: "spam_or_scam", label: t("flagReasonSpam") },
    { value: "wrong_location", label: t("flagReasonLocation") },
    { value: "other", label: t("flagReasonOther") },
  ];

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    const { error, response } = await apiClient.POST("/api/v1/jobs/{job_id}/flag", {
      params: { path: { job_id: jobId } },
      body: {
        reason,
        details: details.trim() ? details.trim() : null,
      },
    });
    setSubmitting(false);

    if (error || !response.ok) {
      const parsed = extractApiError(error, response.status);
      toast.error(tErr(formatApiError(parsed.code, response.status)));
      if (response.status === 409) {
        setFlagged(true);
        setOpen(false);
      }
      return;
    }

    setFlagged(true);
    setOpen(false);
    setDetails("");
    toast.success(t("flagSuccessMessage"));
  }

  return (
    <div className="relative">
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={flagged}
        onClick={() => setOpen((prev) => !prev)}
        className="min-h-[44px]"
      >
        {flagged ? (
          <CheckCircle2 className="h-4 w-4 text-success" strokeWidth={1.75} aria-hidden="true" />
        ) : (
          <Flag className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
        )}
        <span>{flagged ? t("flagAlreadySentLabel") : t("flagButtonLabel")}</span>
      </Button>

      {open ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="flag-job-dialog-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
        >
          <div className="w-full max-w-md rounded-[14px] border border-border bg-surface p-5 text-text shadow-xl">
            <h2 id="flag-job-dialog-title" className="text-[18px] font-semibold text-text">
              {t("flagModalTitle")}
            </h2>
            <p className="mt-1 text-[14px] text-text-muted">{t("flagModalSubtitle")}</p>

            <form onSubmit={handleSubmit} className="mt-4 space-y-4">
              <div>
                <label
                  htmlFor="flag-reason-select"
                  className="block text-[14px] font-medium text-text"
                >
                  {t("flagReasonLabel")}
                </label>
                <select
                  id="flag-reason-select"
                  value={reason}
                  onChange={(e) => setReason(e.target.value as FlagReason)}
                  className="mt-1.5 h-11 w-full rounded-[8px] border border-border bg-surface px-3 text-[14px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  {flagReasons.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label
                  htmlFor="flag-details-input"
                  className="block text-[14px] font-medium text-text"
                >
                  {t("flagDetailsLabel")}
                </label>
                <textarea
                  id="flag-details-input"
                  rows={3}
                  maxLength={500}
                  value={details}
                  onChange={(e) => setDetails(e.target.value)}
                  placeholder={t("flagDetailsPlaceholder")}
                  className="mt-1.5 w-full rounded-[8px] border border-border bg-surface p-3 text-[14px] text-text placeholder:text-text-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                />
              </div>

              <div className="flex flex-wrap items-center justify-end gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setOpen(false)}
                  disabled={submitting}
                  className="min-h-[44px]"
                >
                  {t("flagCancelButton")}
                </Button>
                <Button
                  type="submit"
                  size="sm"
                  disabled={submitting}
                  className="min-h-[44px]"
                >
                  {submitting ? (
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  ) : null}
                  <span>{t("flagSubmitButton")}</span>
                </Button>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </div>
  );
}
