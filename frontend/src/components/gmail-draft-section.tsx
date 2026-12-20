"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Mail,
  Paperclip,
  ShieldCheck,
} from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  apiClient,
  extractApiError,
  type GmailDraftStateResponse,
} from "@/lib/api-client";

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function buildLocalGmailComposeUrl(
  recipient: string,
  subject: string,
  body: string,
  maxChars = 1800,
): { url: string; truncated: boolean } {
  const base = "https://mail.google.com/mail/?view=cm&fs=1";
  const makeUrl = (b: string) => {
    const params = new URLSearchParams({ view: "cm", fs: "1" });
    if (recipient.trim()) params.set("to", recipient.trim());
    params.set("su", subject);
    params.set("body", b);
    return `https://mail.google.com/mail/?${params.toString()}`;
  };
  const full = makeUrl(body);
  if (full.length <= maxChars) return { url: full, truncated: false };
  const suffix = "\n\n[Draft shortened for Gmail URL; copy full body above]";
  let lo = 0;
  let hi = body.length;
  let best = body.slice(0, 120);
  while (lo <= hi) {
    const mid = Math.floor((lo + hi) / 2);
    const candidate = `${body.slice(0, mid).trimEnd()}${suffix}`;
    if (makeUrl(candidate).length <= maxChars) {
      best = candidate;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return { url: makeUrl(best) || base, truncated: true };
}

export function GmailDraftSection({
  jobId,
  isSubmitted = false,
  onDraftApproved,
}: {
  jobId: string;
  isSubmitted?: boolean;
  onDraftApproved?: () => void;
}) {
  const t = useTranslations("applyKit");
  const [draft, setDraft] = useState<GmailDraftStateResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [recipientEmail, setRecipientEmail] = useState("");
  const [subject, setSubject] = useState("");
  const [bodyText, setBodyText] = useState("");
  const [attachResume, setAttachResume] = useState(false);
  const [dirty, setDirty] = useState(false);

  const [confirmedReview, setConfirmedReview] = useState(false);
  const [ackUnverified, setAckUnverified] = useState(false);
  const [ackDuplicate, setAckDuplicate] = useState(false);
  const [approvalNote, setApprovalNote] = useState("");

  const syncFromState = useCallback((state: GmailDraftStateResponse) => {
    setDraft(state);
    setRecipientEmail(state.recipient_email);
    setSubject(state.subject);
    setBodyText(state.body_text);
    setAttachResume(state.attach_resume);
    setDirty(false);
    setConfirmedReview(false);
    setAckUnverified(false);
    setAckDuplicate(false);
  }, []);

  useEffect(() => {
    let active = true;
    void apiClient
      .GET("/api/v1/jobs/{job_id}/gmail", {
        params: { path: { job_id: jobId } },
      })
      .then((res) => {
        if (!active) return;
        if (!res || (!res.data && !res.error)) {
          setDraft(null);
          return;
        }
        if (res.error || !res.data) {
          const err = extractApiError(res.error, res.response?.status ?? 500);
          setError(err.message);
          return;
        }
        setError(null);
        syncFromState(res.data);
      })
      .catch(() => {
        if (active) setLoadFailed(true);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [jobId, syncFromState]);

  const liveCompose = useMemo(() => {
    if (!dirty && draft?.open_in_gmail_url) {
      return {
        url: draft.open_in_gmail_url,
        truncated: draft.compose_body_truncated,
      };
    }
    return buildLocalGmailComposeUrl(recipientEmail, subject, bodyText);
  }, [dirty, draft, recipientEmail, subject, bodyText]);

  const handlePrepare = async () => {
    setActionError(null);
    setBusy(true);
    try {
      const res = await apiClient.POST("/api/v1/jobs/{job_id}/gmail/prepare", {
        params: { path: { job_id: jobId } },
        body: {
          recipient_email: recipientEmail,
          subject,
          body_text: bodyText,
          attach_resume: attachResume,
          resume_id: attachResume && draft?.available_resume ? draft.available_resume.resume_id : null,
        },
      });
      if (res.error || !res.data) {
        const err = extractApiError(res.error, res.response?.status ?? 422);
        setActionError(err.message);
        toast.error(err.message);
        return;
      }
      syncFromState(res.data);
      toast.success(t("gmailPreparedToast"));
    } finally {
      setBusy(false);
    }
  };

  const handleApprove = async () => {
    if (!draft?.payload_hmac_sha256) return;
    setActionError(null);
    if (!confirmedReview) {
      setActionError(t("gmailReviewErr"));
      return;
    }
    if (draft.recipient_unverified && !ackUnverified) {
      setActionError(t("gmailUnverifiedErr"));
      return;
    }
    if ((draft.duplicate_recipient_matches ?? []).length > 0 && !ackDuplicate) {
      setActionError(t("gmailDuplicateErr"));
      return;
    }

    setBusy(true);
    try {
      const res = await apiClient.POST("/api/v1/jobs/{job_id}/gmail/approve", {
        params: { path: { job_id: jobId } },
        body: {
          recipient_email: recipientEmail,
          subject,
          body_text: bodyText,
          attach_resume: attachResume,
          resume_id: attachResume && draft.attachment ? draft.attachment.resume_id : null,
          attachment_sha256: attachResume && draft.attachment ? draft.attachment.content_sha256 : null,
          payload_hmac_sha256: draft.payload_hmac_sha256,
          confirmed_review: confirmedReview,
          acknowledge_unverified_recipient: ackUnverified,
          acknowledge_duplicate_recipient: ackDuplicate,
          explicit_consent_version: draft.required_consent_version,
          note: approvalNote.trim() || null,
        },
      });
      if (res.error || !res.data) {
        const err = extractApiError(res.error, res.response?.status ?? 409);
        setActionError(err.message);
        toast.error(err.message);
        return;
      }
      syncFromState(res.data);
      setApprovalNote("");
      toast.success(t("gmailApprovedToast"));
      onDraftApproved?.();
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="space-y-3 rounded-[10px] border border-border bg-bg p-4">
        <Skeleton className="h-5 w-48" />
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-24 w-full" />
      </div>
    );
  }

  if (error || loadFailed) {
    return (
      <div
        role="alert"
        className="rounded-[10px] border border-danger/30 bg-danger-soft px-3 py-2.5 text-[14px] text-danger-text"
      >
        {error ?? t("gmailLoadErr")}
      </div>
    );
  }

  if (!draft) return null;

  const isLocked =
    isSubmitted ||
    draft.dispatch_status === "sending" ||
    draft.dispatch_status === "sent" ||
    draft.dispatch_status === "unknown";
  const isApprovedNow = !dirty && draft.dispatch_status === "approved";
  const canApprove =
    !isLocked &&
    !dirty &&
    Boolean(draft.payload_hmac_sha256) &&
    !isApprovedNow &&
    !draft.same_recipient_blocked;

  return (
    <section
      aria-labelledby="gmail-draft-heading"
      className="space-y-4 rounded-[10px] border border-border bg-bg p-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Mail className="h-4 w-4 text-accent" strokeWidth={1.75} aria-hidden="true" />
            <h3 id="gmail-draft-heading" className="text-[16px] font-semibold text-text">
              {t("gmailHeading")}
            </h3>
            {isApprovedNow ? (
              <Badge variant="success">{t("gmailApprovedBadge")}</Badge>
            ) : draft.dispatch_status === "prepared" && !dirty ? (
              <Badge variant="accent">{t("gmailPreparedBadge")}</Badge>
            ) : null}
          </div>
          <p className="text-[12px] leading-[1.45] text-text-muted">{t("gmailSub")}</p>
        </div>
      </div>

      {/* Verified vs unverified recipient warning */}
      {!draft.recipient_unverified && !dirty && draft.recipient_source === "apply_url_mailto" ? (
        <div className="flex items-start gap-2 rounded-[8px] border border-success/30 bg-success-soft px-3 py-2 text-[12px] text-success-text">
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{t("gmailVerifiedRecipient")}</span>
        </div>
      ) : (
        <div
          role="status"
          className="flex items-start gap-2 rounded-[8px] border border-warning/30 bg-warning-soft px-3 py-2 text-[12px] text-warning-text"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <div className="space-y-1">
            {(draft.recipient_warnings ?? []).length > 0 ? (
              (draft.recipient_warnings ?? []).map((w, idx) => <p key={idx}>{w}</p>)
            ) : (
              <p>{t("gmailUnverifiedWarning")}</p>
            )}
          </div>
        </div>
      )}

      {/* Cross-job same-recipient cooldown guard */}
      {(draft.duplicate_recipient_matches ?? []).length > 0 ? (
        <div
          role="alert"
          className={`flex items-start gap-2 rounded-[8px] border px-3 py-2 text-[12px] ${
            draft.same_recipient_blocked
              ? "border-danger/30 bg-danger-soft text-danger-text"
              : "border-warning/30 bg-warning-soft text-warning-text"
          }`}
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <div className="space-y-1">
            <p className="font-medium">
              {draft.same_recipient_blocked
                ? t("gmailCooldownBlocked", { days: draft.same_recipient_cooldown_days })
                : t("gmailCooldownWarn", { days: draft.same_recipient_cooldown_days })}
            </p>
            <ul className="list-disc pl-4">
              {(draft.duplicate_recipient_matches ?? []).map((m) => (
                <li key={m.job_id} lang="en">
                  {`${m.job_title} at ${m.company} (${m.status})`}
                </li>
              ))}
            </ul>
          </div>
        </div>
      ) : null}

      <div className="grid gap-3">
        <div>
          <label htmlFor="gmail-recipient" className="block text-[12px] font-medium text-text">
            {t("gmailRecipientLabel")}
          </label>
          <Input
            id="gmail-recipient"
            type="email"
            disabled={isLocked}
            value={recipientEmail}
            onChange={(e) => {
              setRecipientEmail(e.target.value);
              setDirty(true);
            }}
            placeholder="careers@company.com"
            className="mt-1"
          />
        </div>

        <div>
          <label htmlFor="gmail-subject" className="block text-[12px] font-medium text-text">
            {t("gmailSubjectLabel")}
          </label>
          <Input
            id="gmail-subject"
            disabled={isLocked}
            value={subject}
            onChange={(e) => {
              setSubject(e.target.value);
              setDirty(true);
            }}
            maxLength={250}
            className="mt-1"
          />
        </div>

        <div>
          <label htmlFor="gmail-body" className="block text-[12px] font-medium text-text">
            {t("gmailBodyLabel")}
          </label>
          <textarea
            id="gmail-body"
            rows={6}
            disabled={isLocked}
            value={bodyText}
            onChange={(e) => {
              setBodyText(e.target.value);
              setDirty(true);
            }}
            maxLength={8000}
            className="mt-1 w-full rounded-[8px] border border-border bg-surface px-3 py-2 text-[14px] text-text placeholder:text-text-muted disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          />
        </div>

        {/* Opt-in Resume Attachment (strictly OFF by default) */}
        <div className="space-y-2 rounded-[8px] border border-border bg-surface p-3">
          <div className="flex items-start gap-3">
            <Checkbox
              id="gmail-attach-resume"
              checked={attachResume}
              disabled={isLocked || !draft.available_resume}
              onCheckedChange={(v) => {
                setAttachResume(v === true);
                setDirty(true);
              }}
              className="mt-0.5"
            />
            <div className="min-w-0 flex-1 space-y-1">
              <label
                htmlFor="gmail-attach-resume"
                className="flex cursor-pointer items-center gap-1.5 text-[14px] font-medium text-text"
              >
                <Paperclip className="h-3.5 w-3.5 text-text-muted" strokeWidth={1.75} aria-hidden="true" />
                <span>{t("gmailAttachLabel")}</span>
              </label>
              {draft.available_resume ? (
                <p className="text-[12px] text-text-muted">
                  {t("gmailActiveFile", {
                    filename: draft.available_resume.filename,
                    size: formatFileSize(draft.available_resume.size_bytes),
                  })}
                </p>
              ) : (
                <p className="text-[12px] text-text-muted">{t("gmailNoResumeFile")}</p>
              )}
            </div>
          </div>

          {!dirty && draft.attach_resume && draft.attachment ? (
            <div className="flex items-start gap-2 rounded-[6px] border border-success/30 bg-success-soft px-2.5 py-1.5 text-[12px] text-success-text">
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
              <div className="min-w-0 break-words">
                {t("gmailVerifiedAttachment", {
                  filename: draft.attachment.filename,
                  size: formatFileSize(draft.attachment.size_bytes),
                  hash: draft.attachment.content_sha256.slice(0, 12),
                })}
              </div>
            </div>
          ) : null}
        </div>
      </div>

      {actionError ? (
        <div
          role="alert"
          className="rounded-[8px] border border-danger/30 bg-danger-soft px-3 py-2 text-[14px] text-danger-text"
        >
          {actionError}
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        {!isLocked ? (
          <Button
            type="button"
            variant="outline"
            disabled={busy || !recipientEmail.trim() || !subject.trim() || !bodyText.trim()}
            onClick={() => void handlePrepare()}
            className="min-h-[44px]"
          >
            {busy ? t("gmailPreparingBtn") : t("gmailPrepareBtn")}
          </Button>
        ) : null}

        <a
          href={liveCompose.url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[8px] border border-border bg-surface px-4 py-2 text-[14px] font-medium text-text transition-colors hover:bg-surface-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <span>{t("gmailSendBtn")}</span>
          <ExternalLink className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
        </a>
      </div>

      {liveCompose.truncated ? (
        <p className="text-[12px] text-text-muted">{t("gmailTruncatedNote")}</p>
      ) : null}

      {canApprove ? (
        <div className="space-y-3 rounded-[8px] border border-border bg-surface p-3">
          <div className="flex items-start gap-3">
            <Checkbox
              id="gmail-confirm-review"
              checked={confirmedReview}
              onCheckedChange={(v) => setConfirmedReview(v === true)}
              className="mt-0.5"
            />
            <label
              htmlFor="gmail-confirm-review"
              className="cursor-pointer text-[14px] leading-[1.45] text-text"
            >
              {t("gmailReviewConfirm", { version: draft.required_consent_version })}
            </label>
          </div>

          {draft.recipient_unverified ? (
            <div className="flex items-start gap-3">
              <Checkbox
                id="gmail-ack-unverified"
                checked={ackUnverified}
                onCheckedChange={(v) => setAckUnverified(v === true)}
                className="mt-0.5"
              />
              <label
                htmlFor="gmail-ack-unverified"
                className="cursor-pointer text-[14px] leading-[1.45] text-warning-text"
              >
                {t("gmailAckUnverified")}
              </label>
            </div>
          ) : null}

          {(draft.duplicate_recipient_matches ?? []).length > 0 ? (
            <div className="flex items-start gap-3">
              <Checkbox
                id="gmail-ack-duplicate"
                checked={ackDuplicate}
                onCheckedChange={(v) => setAckDuplicate(v === true)}
                className="mt-0.5"
              />
              <label
                htmlFor="gmail-ack-duplicate"
                className="cursor-pointer text-[14px] leading-[1.45] text-warning-text"
              >
                {t("gmailAckDuplicate")}
              </label>
            </div>
          ) : null}

          <div>
            <label htmlFor="gmail-approval-note" className="block text-[12px] text-text-muted">
              {t("gmailApprovalNoteLabel")}
            </label>
            <Input
              id="gmail-approval-note"
              value={approvalNote}
              onChange={(e) => setApprovalNote(e.target.value)}
              maxLength={300}
              placeholder={t("gmailApprovalNotePlaceholder")}
              className="mt-1"
            />
          </div>

          <Button
            type="button"
            disabled={busy}
            onClick={() => void handleApprove()}
            className="min-h-[44px]"
          >
            {busy ? t("recordingBtn") : t("gmailApproveBtn")}
          </Button>
        </div>
      ) : null}

      {!draft.enable_gmail_send ? (
        <p className="text-[12px] text-text-muted">{t("gmailDeferredNote")}</p>
      ) : null}
    </section>
  );
}
