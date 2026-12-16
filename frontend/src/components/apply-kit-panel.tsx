"use client";

import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  ExternalLink,
  History,
  Lock,
  RotateCcw,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { GmailDraftSection } from "@/components/gmail-draft-section";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  apiClient,
  extractApiError,
  type ApplyChecklistItem,
  type ApplyKitResponse,
  type UserJobStatus,
} from "@/lib/api-client";
import { formatTimestampIst, getSafeExternalUrl } from "@/lib/job-format";

export interface ApplyKitPanelProps {
  jobId: string;
  onUserStatusSynced?: (nextStatus: UserJobStatus) => void;
}

const CATEGORY_LABELS: Record<ApplyChecklistItem["category"], string> = {
  profile: "Confirmed profile",
  contact_and_logistics: "Contact & application logistics",
  links: "Links & portfolio",
  custom_qa: "Reusable custom Q&A (encrypted, zero-AI)",
};

const CATEGORY_ORDER: ApplyChecklistItem["category"][] = [
  "profile",
  "contact_and_logistics",
  "links",
  "custom_qa",
];

export function ApplyKitPanel({ jobId, onUserStatusSynced }: ApplyKitPanelProps) {
  const [kit, setKit] = useState<ApplyKitResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const [checkedKeys, setCheckedKeys] = useState<string[]>([]);
  const [coverNote, setCoverNote] = useState("");
  const [confirmedReview, setConfirmedReview] = useState(false);
  const [submissionNote, setSubmissionNote] = useState("");
  const [undoReason, setUndoReason] = useState("");
  const [showUndoForm, setShowUndoForm] = useState(false);
  const [busyAction, setBusyAction] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  function syncFormFromKit(data: ApplyKitResponse) {
    const snap = data.application?.answers_snapshot_json as
      | { checked_keys?: unknown; cover_note?: unknown }
      | undefined;
    setCheckedKeys(
      Array.isArray(snap?.checked_keys)
        ? snap.checked_keys.filter((k): k is string => typeof k === "string")
        : [],
    );
    setCoverNote(typeof snap?.cover_note === "string" ? snap.cover_note : "");
    setConfirmedReview(false);
    setShowUndoForm(false);
    setUndoReason("");
  }

  async function refreshKit() {
    const { data, error, response } = await apiClient.GET("/api/v1/jobs/{job_id}/apply-kit", {
      params: { path: { job_id: jobId } },
    });
    if (!error && response.ok && data) {
      setKit(data);
      syncFormFromKit(data);
    }
  }

  useEffect(() => {
    let active = true;
    void apiClient
      .GET("/api/v1/jobs/{job_id}/apply-kit", { params: { path: { job_id: jobId } } })
      .then(({ data, error, response }) => {
        if (!active) return;
        setLoading(false);
        if (error || !response.ok || !data) {
          setLoadError(extractApiError(error, response.status).message);
          return;
        }
        setLoadError(null);
        setKit(data);
        syncFormFromKit(data);
      });
    return () => {
      active = false;
    };
  }, [jobId]);

  async function handleCopy(item: ApplyChecklistItem) {
    if (!item.value) return;
    try {
      await navigator.clipboard.writeText(item.value);
      setCopiedKey(item.key);
      if (!checkedKeys.includes(item.key)) {
        setCheckedKeys((prev) => [...prev, item.key]);
      }
      toast.success(`Copied ${item.label}.`);
      setTimeout(() => {
        setCopiedKey((curr) => (curr === item.key ? null : curr));
      }, 2000);
    } catch {
      toast.error("Clipboard copy was blocked by your browser.");
    }
  }

  function handleToggleChecked(key: string, next: boolean) {
    setCheckedKeys((prev) =>
      next ? (prev.includes(key) ? prev : [...prev, key]) : prev.filter((k) => k !== key),
    );
  }

  async function handleSaveDraft(nextStatus: "draft" | "awaiting_approval") {
    if (!kit) return;
    setBusyAction(true);
    setActionError(null);
    const { data, error, response } = await apiClient.PUT("/api/v1/jobs/{job_id}/apply-kit", {
      params: { path: { job_id: kit.job_id } },
      body: {
        status: nextStatus,
        checked_keys: checkedKeys,
        cover_note: coverNote.trim() || null,
      },
    });
    setBusyAction(false);
    if (error || !response.ok || !data) {
      setActionError(extractApiError(error, response.status).message);
      return;
    }
    setKit(data);
    syncFormFromKit(data);
    toast.success(nextStatus === "awaiting_approval" ? "Apply Kit marked ready for review." : "Checklist draft saved.");
  }

  async function handleMarkApplied() {
    if (!kit) return;
    if (!confirmedReview) {
      setActionError("Tick the confirmation box first to verify you reviewed and submitted.");
      return;
    }
    setBusyAction(true);
    setActionError(null);
    const { data, error, response } = await apiClient.POST(
      "/api/v1/jobs/{job_id}/apply-kit/mark-applied",
      {
        params: { path: { job_id: kit.job_id } },
        body: {
          confirmed_review: true,
          explicit_consent_version: kit.required_consent_version,
          checked_keys: checkedKeys,
          cover_note: coverNote.trim() || null,
          note: submissionNote.trim() || null,
        },
      },
    );
    setBusyAction(false);
    if (error || !response.ok || !data) {
      setActionError(extractApiError(error, response.status).message);
      return;
    }
    setKit(data);
    syncFormFromKit(data);
    setSubmissionNote("");
    onUserStatusSynced?.("applied");
    toast.success("Application marked as applied and approval log recorded.");
  }

  async function handleUndoApplied() {
    if (!kit) return;
    setBusyAction(true);
    setActionError(null);
    const { data, error, response } = await apiClient.POST(
      "/api/v1/jobs/{job_id}/apply-kit/undo-applied",
      {
        params: { path: { job_id: kit.job_id } },
        body: { reason: undoReason.trim() || null },
      },
    );
    setBusyAction(false);
    if (error || !response.ok || !data) {
      setActionError(extractApiError(error, response.status).message);
      return;
    }
    setKit(data);
    syncFormFromKit(data);
    onUserStatusSynced?.("saved");
    toast.success("Application reverted to draft and undo event appended.");
  }

  const safeApplyHref = getSafeExternalUrl(kit?.apply_url);
  const appStatus = kit?.application?.status ?? null;
  const isSubmitted = appStatus === "submitted" || appStatus === "confirmed";

  return (
    <Card id="apply-kit">
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle as="h2" className="flex items-center gap-2 text-[20px]">
              <ClipboardCheck className="h-5 w-5 text-accent" strokeWidth={1.75} aria-hidden="true" />
              <span>Apply Kit checklist</span>
            </CardTitle>
            <CardDescription className="mt-1">
              Copy verified profile and encrypted Apply Kit fields directly into the official
              application form, then confirm manually. Zero AI calls are used here.
            </CardDescription>
          </div>
          <Badge variant={isSubmitted ? "success" : appStatus === "awaiting_approval" ? "warning" : "neutral"}>
            {isSubmitted
              ? "Applied"
              : appStatus === "awaiting_approval"
                ? "Ready for review"
                : appStatus === "draft"
                  ? "Draft"
                  : "Not started"}
          </Badge>
        </div>
      </CardHeader>

      <CardContent className="space-y-5">
        {loading ? (
          <div className="space-y-3" aria-label="Loading apply kit">
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-28 w-full" />
            <Skeleton className="h-20 w-full" />
          </div>
        ) : loadError ? (
          <div className="rounded-[10px] border border-danger/30 bg-danger-soft p-3 text-[14px] text-danger-text">
            {loadError}
          </div>
        ) : kit ? (
          <>
            {(kit.undecipherable_fields ?? []).length > 0 ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-[10px] border border-warning/30 bg-warning-soft p-3 text-[14px] text-warning-text"
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                <span>
                  Encrypted fields ({(kit.undecipherable_fields ?? []).join(", ")}) could not be decrypted.{" "}
                  <Link href="/settings#application-answers" className="font-medium underline">
                    Re-enter in Settings
                  </Link>
                  .
                </span>
              </div>
            ) : null}

            {/* Apply destination strip */}
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-[10px] border border-border bg-bg p-3.5">
              <div className="space-y-0.5 text-[14px]">
                <div className="font-medium text-text">
                  {kit.job_title} &middot; {kit.company}
                </div>
                <div className="text-[12px] text-text-muted">
                  Guided submission tier &middot; Review &amp; submit manually on the official page
                </div>
              </div>
              {safeApplyHref ? (
                <Button asChild variant="outline" size="sm" className="min-h-[44px]">
                  <a href={safeApplyHref} target="_blank" rel="noopener noreferrer">
                    <span>Open official apply page</span>
                    <ExternalLink className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  </a>
                </Button>
              ) : (
                <span className="text-[12px] text-text-muted">
                  No apply link saved &mdash; submit directly where you found this opening.
                </span>
              )}
            </div>

            {!kit.answers_configured ? (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-border bg-surface-subtle p-3 text-[14px]">
                <span className="text-text-muted">
                  Add your phone, mailing address, notice period, and custom Q&amp;A once to reuse
                  them across every job.
                </span>
                <Link
                  href="/settings#application-answers"
                  className="font-medium text-accent underline underline-offset-2"
                >
                  Configure in Settings
                </Link>
              </div>
            ) : null}

            {/* Copyable Field Checklist */}
            <div className="space-y-4">
              {CATEGORY_ORDER.map((category) => {
                const group = kit.checklist.filter((it) => it.category === category);
                if (group.length === 0) return null;
                return (
                  <section key={category} className="space-y-2">
                    <h3 className="text-[14px] font-semibold text-text">
                      {CATEGORY_LABELS[category]}
                    </h3>
                    <div className="divide-y divide-border rounded-[10px] border border-border bg-bg">
                      {group.map((item) => {
                        const isChecked = checkedKeys.includes(item.key);
                        const isCopied = copiedKey === item.key;
                        return (
                          <div
                            key={item.key}
                            className="flex flex-wrap items-center justify-between gap-3 px-3.5 py-2.5"
                          >
                            <div className="flex min-w-0 flex-1 items-start gap-3">
                              <Checkbox
                                id={`chk-${item.key}`}
                                checked={isChecked}
                                disabled={isSubmitted || item.is_missing}
                                onCheckedChange={(val) => handleToggleChecked(item.key, val === true)}
                                className="mt-1"
                                aria-label={`Mark ${item.label} copied`}
                              />
                              <div className="min-w-0 flex-1">
                                <label
                                  htmlFor={`chk-${item.key}`}
                                  className="flex items-center gap-1.5 text-[12px] font-medium text-text-muted"
                                >
                                  <span>{item.label}</span>
                                  {item.is_sensitive ? (
                                    <Lock
                                      className="h-3 w-3 text-accent"
                                      strokeWidth={1.75}
                                      aria-label="Encrypted sensitive field"
                                    />
                                  ) : null}
                                </label>
                                {item.value ? (
                                  <p className="mt-0.5 whitespace-pre-wrap break-words text-[14px] text-text">
                                    {item.value}
                                  </p>
                                ) : (
                                  <p className="mt-0.5 text-[12px] text-text-muted">
                                    Not filled yet &mdash;{" "}
                                    {item.fix_path ? (
                                      <Link
                                        href={item.fix_path}
                                        className="font-medium text-accent underline underline-offset-2"
                                      >
                                        Add details
                                      </Link>
                                    ) : (
                                      "optional"
                                    )}
                                  </p>
                                )}
                              </div>
                            </div>

                            {item.value ? (
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                onClick={() => void handleCopy(item)}
                                aria-label={`Copy ${item.label}`}
                                className="min-h-[44px] shrink-0"
                              >
                                {isCopied ? (
                                  <Check className="h-4 w-4 text-success-text" strokeWidth={1.75} aria-hidden="true" />
                                ) : (
                                  <Copy className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                                )}
                                <span>{isCopied ? "Copied" : "Copy"}</span>
                              </Button>
                            ) : null}
                          </div>
                        );
                      })}
                    </div>
                  </section>
                );
              })}
            </div>

            {/* Student Cover Note */}
            <div className="space-y-2 border-t border-border pt-4">
              <label htmlFor="apply-cover-note" className="block text-[14px] font-medium text-text">
                Personal application note (optional, never sent to AI)
              </label>
              <textarea
                id="apply-cover-note"
                rows={3}
                disabled={isSubmitted}
                value={coverNote}
                onChange={(e) => setCoverNote(e.target.value)}
                maxLength={4000}
                placeholder="Write or paste a tailored introduction before submitting on the official site."
                className="w-full rounded-[8px] border border-border bg-bg px-3 py-2 text-[14px] text-text placeholder:text-text-muted disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
              {!isSubmitted ? (
                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={busyAction}
                    onClick={() => void handleSaveDraft("draft")}
                    className="min-h-[44px]"
                  >
                    Save draft
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={busyAction}
                    onClick={() => void handleSaveDraft("awaiting_approval")}
                    className="min-h-[44px]"
                  >
                    Mark ready for review
                  </Button>
                </div>
              ) : null}
            </div>

            {actionError ? (
              <div
                role="alert"
                className="rounded-[8px] border border-danger/30 bg-danger-soft px-3 py-2 text-[14px] text-danger-text"
              >
                {actionError}
              </div>
            ) : null}

            {/* P2-M6a: Email application & Open in Gmail (zero-OAuth, opt-in resume attach) */}
            <GmailDraftSection
              jobId={jobId}
              isSubmitted={isSubmitted}
              onDraftApproved={() => void refreshKit()}
            />

            {/* Mark as applied / Undo section */}
            {!isSubmitted ? (
              <div className="space-y-3 rounded-[10px] border border-border bg-bg p-4">
                <div className="flex items-start gap-3">
                  <Checkbox
                    id="apply-confirm-review"
                    checked={confirmedReview}
                    onCheckedChange={(v) => setConfirmedReview(v === true)}
                    aria-describedby="apply-confirm-review-text"
                    className="mt-0.5"
                  />
                  <label
                    id="apply-confirm-review-text"
                    htmlFor="apply-confirm-review"
                    className="cursor-pointer text-[14px] leading-[1.45] text-text"
                  >
                    I reviewed my details, submitted my application on the official page, and want to
                    record confirmation ({kit.required_consent_version}).
                  </label>
                </div>

                <div>
                  <label htmlFor="apply-submit-note" className="block text-[12px] text-text-muted">
                    Submission note (optional, max 300 chars)
                  </label>
                  <Input
                    id="apply-submit-note"
                    value={submissionNote}
                    onChange={(e) => setSubmissionNote(e.target.value)}
                    placeholder="e.g., Submitted via Greenhouse portal with resume v3"
                    maxLength={300}
                    className="mt-1"
                  />
                </div>

                <Button
                  type="button"
                  disabled={busyAction}
                  onClick={() => void handleMarkApplied()}
                  className="min-h-[44px]"
                >
                  <CheckCircle2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  <span>{busyAction ? "Recording..." : "Mark as applied"}</span>
                </Button>
              </div>
            ) : (
              <div className="space-y-3 rounded-[10px] border border-success/30 bg-success-soft p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-[14px] font-semibold text-success-text">
                    <CheckCircle2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                    <span>Recorded as applied</span>
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={busyAction}
                    onClick={() => setShowUndoForm((v) => !v)}
                    className="min-h-[44px]"
                  >
                    <RotateCcw className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                    <span>Undo mark as applied</span>
                  </Button>
                </div>

                {showUndoForm ? (
                  <div className="space-y-2 rounded-[8px] border border-border bg-surface p-3">
                    <label htmlFor="apply-undo-reason" className="block text-[12px] text-text-muted">
                      Reason (appends a new undo event to the approval log; history is preserved)
                    </label>
                    <Input
                      id="apply-undo-reason"
                      value={undoReason}
                      onChange={(e) => setUndoReason(e.target.value)}
                      placeholder="e.g., Need to update portfolio link before finishing submission"
                      maxLength={300}
                    />
                    <div className="flex gap-2">
                      <Button
                        type="button"
                        size="sm"
                        disabled={busyAction}
                        onClick={() => void handleUndoApplied()}
                        className="min-h-[44px]"
                      >
                        Confirm undo
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        disabled={busyAction}
                        onClick={() => setShowUndoForm(false)}
                        className="min-h-[44px]"
                      >
                        Cancel
                      </Button>
                    </div>
                  </div>
                ) : null}
              </div>
            )}

            {/* Append-only approval & undo log history */}
            {(kit.approval_logs ?? []).length > 0 ? (
              <section className="space-y-2 border-t border-border pt-4">
                <h3 className="flex items-center gap-1.5 text-[14px] font-semibold text-text">
                  <History className="h-4 w-4 text-text-muted" strokeWidth={1.75} aria-hidden="true" />
                  <span>Approval &amp; confirmation log (append-only)</span>
                </h3>
                <ul className="space-y-2 text-[12px] text-text-muted">
                  {(kit.approval_logs ?? []).map((lg) => (
                    <li
                      key={lg.id}
                      className="rounded-[8px] border border-border bg-bg px-3 py-2"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-text">
                        <span className="font-medium">
                          {lg.event_type === "manual_applied_confirmation"
                            ? "Marked as applied"
                            : lg.event_type === "manual_applied_undone"
                              ? "Mark-as-applied undone"
                              : lg.event_type === "gmail_send_approved"
                                ? "Email draft approved (not sent yet)"
                                : lg.event_type === "gmail_send_succeeded"
                                  ? "Sent via Gmail"
                                  : lg.event_type === "gmail_send_failed"
                                    ? "Gmail send failed"
                                    : lg.event_type}
                        </span>
                        <span>{formatTimestampIst(lg.approved_at)}</span>
                      </div>
                      <div className="mt-1 font-mono text-[12px] text-text-muted">
                        HMAC: {lg.payload_hmac_sha256.slice(0, 16)}&hellip; &middot; Consent:{" "}
                        {lg.explicit_consent_version}
                      </div>
                      {lg.note ? <p className="mt-1 text-text">{lg.note}</p> : null}
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}
