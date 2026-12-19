"use client";

import {
  AlertTriangle,
  ArrowUpRight,
  Bookmark,
  BookmarkCheck,
  Briefcase,
  CheckCheck,
  CheckCircle2,
  ExternalLink,
  GraduationCap,
  MapPin,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import Link from "next/link";
import { type ReactNode, useState } from "react";

import { CompanyAvatar } from "@/components/company-avatar";
import { DeadlineBadge } from "@/components/deadline-badge";
import { FitRing } from "@/components/fit-ring";
import { SkillChip } from "@/components/skill-chip";
import { SourceAttribution } from "@/components/source-attribution";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import type { MatchDetailPublic, UserJobStatus } from "@/lib/api-client";
import {
  formatCompensation,
  formatDeadlineInfo,
  formatLocationLabel,
  formatPriorityMeta,
  getSafeExternalUrl,
} from "@/lib/job-format";
import { cn } from "@/lib/utils";

export interface OpportunityDetailPanelProps {
  detail: MatchDetailPublic | null;
  loading?: boolean;
  errorMessage?: string | null;
  busyStatus?: boolean;
  showOpenFullLink?: boolean;
  compact?: boolean;
  glass?: boolean;
  onStatusChange: (jobId: string, nextStatus: UserJobStatus) => void;
  onDeleteCaptured?: (jobId: string) => Promise<void> | void;
}

function readNumberField(obj: Record<string, unknown>, key: string): number | null {
  const val = obj[key];
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

function DetailCard({ glass, children }: { glass: boolean; children: ReactNode }) {
  if (glass) {
    return (
      <div className="glass min-w-0 rounded-[var(--tile-radius)] text-white">{children}</div>
    );
  }
  return <Card>{children}</Card>;
}

export function OpportunityDetailPanel({
  detail,
  loading = false,
  errorMessage = null,
  busyStatus = false,
  showOpenFullLink = false,
  compact = false,
  glass = false,
  onStatusChange,
  onDeleteCaptured,
}: OpportunityDetailPanelProps) {
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  if (loading) {
    return (
      <DetailCard glass={glass}>
        <CardContent className="space-y-4">
          <div className="flex items-start gap-3">
            <Skeleton className="h-10 w-10 rounded-[8px]" />
            <div className="flex-1 space-y-2">
              <Skeleton className="h-5 w-3/4" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          </div>
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-32 w-full" />
        </CardContent>
      </DetailCard>
    );
  }

  if (errorMessage) {
    return (
      <DetailCard glass={glass}>
        <CardContent className="py-8">
          <div className="rounded-[12px] border border-danger/30 bg-danger-soft p-4 text-[14px] text-danger-text">
            {errorMessage}
          </div>
        </CardContent>
      </DetailCard>
    );
  }

  if (!detail) {
    return (
      <DetailCard glass={glass}>
        <CardContent
          className={cn(
            "py-12 text-center text-[14px]",
            glass ? "text-white/85" : "text-text-muted",
          )}
        >
          Select a matched opening on the left to inspect its score breakdown, skill match, and full
          description.
        </CardContent>
      </DetailCard>
    );
  }

  const { job, match, description_text, eligibility_json, user_status } = detail;
  const deadline = formatDeadlineInfo(job.deadline, job.deadline_source);
  const applyHref = getSafeExternalUrl(job.apply_url);
  const priorityMeta = match
    ? formatPriorityMeta(match.priority, job.deadline, job.deadline_source)
    : null;

  const isSaved = user_status === "saved";
  const isApplied = user_status === "applied";

  const minExp = readNumberField(eligibility_json ?? {}, "min_experience_years");
  const maxExp = readNumberField(eligibility_json ?? {}, "max_experience_years");
  const minGrad = readNumberField(eligibility_json ?? {}, "min_grad_year");
  const maxGrad = readNumberField(eligibility_json ?? {}, "max_grad_year");

  return (
    <div className="space-y-4" data-testid="opportunity-detail-panel">
      <DetailCard glass={glass}>
        <CardContent className="space-y-5">
          {/* Header */}
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="flex min-w-0 flex-1 items-start gap-3">
              <CompanyAvatar company={job.company} size="md" />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  {priorityMeta ? (
                    <Badge variant={priorityMeta.variant}>{priorityMeta.label}</Badge>
                  ) : null}
                  <Badge variant="neutral">
                    {job.opportunity_type === "internship" ? (
                      <GraduationCap className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    ) : (
                      <Briefcase className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    )}
                    <span>{job.opportunity_type === "internship" ? "Internship" : "Entry role"}</span>
                  </Badge>
                  {!job.is_active ? <Badge variant="warning">Listing closed</Badge> : null}
                </div>

                <h2
                  className={cn(
                    "mt-2 text-[20px] font-semibold leading-[1.3] tracking-[-0.02em] sm:text-[24px]",
                    glass ? "text-white" : "text-text",
                  )}
                >
                  {job.title}
                </h2>
                <div
                  className={cn(
                    "mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[14px]",
                    glass ? "text-white/85" : "text-text-muted",
                  )}
                >
                  <span className={cn("font-medium", glass ? "text-white" : "text-text")}>
                    {job.company}
                  </span>
                  <SourceAttribution job={job} />
                  <span aria-hidden="true">·</span>
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    <span>{formatLocationLabel(job)}</span>
                  </span>
                </div>
              </div>
            </div>

            {match ? (
              <div
                className={
                  glass
                    ? "[&_circle:first-child]:stroke-white/25 [&_circle:last-child]:stroke-[#b9e3df] [&_span]:text-white"
                    : undefined
                }
              >
                <FitRing score={match.final_score} size="md" showLabel />
              </div>
            ) : null}
          </div>

          {/* Key facts strip */}
          <div
            className={cn(
              "flex flex-wrap items-center gap-3 rounded-[12px] border px-3.5 py-2.5 text-[14px]",
              glass
                ? "border-white/20 bg-white/10 text-white"
                : "border-border bg-surface-muted",
            )}
          >
            <DeadlineBadge
              daysRemaining={deadline.daysRemaining}
              confidence={deadline.confidence}
              formattedDate={deadline.formattedDate}
            />
            <span className={cn("tabular-mono font-medium", glass ? "text-white" : "text-text")}>
              {formatCompensation(job)}
            </span>
            {minExp !== null ? (
              <span
                className={cn(
                  "tabular-mono text-[12px]",
                  glass ? "text-white/80" : "text-text-muted",
                )}
              >
                Exp:{" "}
                {maxExp !== null && maxExp > minExp
                  ? `${minExp}–${maxExp} yrs`
                  : minExp === 0
                    ? "0 yrs / fresher"
                    : `${minExp}+ yrs`}
              </span>
            ) : null}
            {minGrad !== null || maxGrad !== null ? (
              <span
                className={cn(
                  "tabular-mono text-[12px]",
                  glass ? "text-white/80" : "text-text-muted",
                )}
              >
                Batch: {minGrad && maxGrad && minGrad !== maxGrad ? `${minGrad}–${maxGrad}` : (maxGrad ?? minGrad)}
              </span>
            ) : null}
          </div>

          {/* Primary action row */}
          <div className="flex flex-wrap items-center gap-2">
            {applyHref ? (
              glass ? (
                <a
                  href={applyHref}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="glass-btn glass-btn-primary min-h-[42px]"
                >
                  <span>Apply on company site</span>
                  <ExternalLink className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                </a>
              ) : (
                <Button asChild variant="primary" className="min-h-[44px]">
                  <a href={applyHref} target="_blank" rel="noopener noreferrer">
                    <span>Apply on company site</span>
                    <ExternalLink className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  </a>
                </Button>
              )
            ) : job.origin === "user_capture" ? (
              <span
                className={cn(
                  "inline-flex min-h-[44px] items-center rounded-[12px] border px-3 text-[12px]",
                  glass
                    ? "border-white/20 bg-white/10 text-white/80"
                    : "border-border bg-surface-muted text-text-muted",
                )}
              >
                No apply link saved
              </span>
            ) : null}

            {glass ? (
              <>
                <button
                  type="button"
                  disabled={busyStatus}
                  aria-pressed={isSaved}
                  onClick={() => onStatusChange(job.id, isSaved ? "new" : "saved")}
                  className={cn(
                    "glass-btn min-h-[42px]",
                    isSaved && "glass-btn-primary",
                  )}
                >
                  {isSaved ? (
                    <BookmarkCheck className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  ) : (
                    <Bookmark className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  )}
                  <span>{isSaved ? "Saved" : "Save"}</span>
                </button>

                <button
                  type="button"
                  disabled={busyStatus}
                  aria-pressed={isApplied}
                  onClick={() => onStatusChange(job.id, isApplied ? "saved" : "applied")}
                  className={cn(
                    "glass-btn min-h-[42px]",
                    isApplied && "glass-btn-primary",
                  )}
                >
                  <CheckCheck className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  <span>{isApplied ? "Applied" : "Mark applied"}</span>
                </button>

                <button
                  type="button"
                  disabled={busyStatus}
                  onClick={() =>
                    onStatusChange(job.id, user_status === "dismissed" ? "new" : "dismissed")
                  }
                  className="glass-btn min-h-[42px]"
                >
                  <X className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  <span>{user_status === "dismissed" ? "Undo dismiss" : "Dismiss"}</span>
                </button>
              </>
            ) : (
              <>
                <Button
                  type="button"
                  variant={isSaved ? "primary" : "outline"}
                  disabled={busyStatus}
                  aria-pressed={isSaved}
                  onClick={() => onStatusChange(job.id, isSaved ? "new" : "saved")}
                  className="min-h-[44px]"
                >
                  {isSaved ? (
                    <BookmarkCheck className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  ) : (
                    <Bookmark className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  )}
                  <span>{isSaved ? "Saved" : "Save"}</span>
                </Button>

                <Button
                  type="button"
                  variant={isApplied ? "primary" : "outline"}
                  disabled={busyStatus}
                  aria-pressed={isApplied}
                  onClick={() => onStatusChange(job.id, isApplied ? "saved" : "applied")}
                  className="min-h-[44px]"
                >
                  <CheckCheck className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  <span>{isApplied ? "Applied" : "Mark applied"}</span>
                </Button>

                <Button
                  type="button"
                  variant="ghost"
                  disabled={busyStatus}
                  onClick={() =>
                    onStatusChange(job.id, user_status === "dismissed" ? "new" : "dismissed")
                  }
                  className="min-h-[44px]"
                >
                  <X className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  <span>{user_status === "dismissed" ? "Undo dismiss" : "Dismiss"}</span>
                </Button>
              </>
            )}

            {onDeleteCaptured && job.visibility === "private" && job.origin === "user_capture" ? (
              confirmingDelete ? (
                <div className="flex flex-wrap items-center gap-1.5">
                  <Button
                    type="button"
                    variant="outline"
                    disabled={busyStatus}
                    onClick={() => {
                      setConfirmingDelete(false);
                      void onDeleteCaptured(job.id);
                    }}
                    className="min-h-[44px] border-danger/50 text-danger-text hover:bg-danger-soft"
                  >
                    <Trash2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                    <span>Confirm delete</span>
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    disabled={busyStatus}
                    onClick={() => setConfirmingDelete(false)}
                    className="min-h-[44px]"
                  >
                    Cancel
                  </Button>
                </div>
              ) : (
                <Button
                  type="button"
                  variant="ghost"
                  disabled={busyStatus}
                  onClick={() => setConfirmingDelete(true)}
                  className="min-h-[44px] text-danger-text hover:bg-danger-soft"
                >
                  <Trash2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  <span>Delete opening</span>
                </Button>
              )
            ) : null}

            {showOpenFullLink ? (
              glass ? (
                <Link href={`/jobs/${job.id}`} className="glass-btn ml-auto min-h-[42px]">
                  <span>Full page</span>
                  <ArrowUpRight className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                </Link>
              ) : (
                <Button asChild variant="ghost" className="ml-auto min-h-[44px]">
                  <Link href={`/jobs/${job.id}`}>
                    <span>Full page</span>
                    <ArrowUpRight className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  </Link>
                </Button>
              )
            ) : null}
          </div>
        </CardContent>
      </DetailCard>

      {/* Match Breakdown Card (only when a match record exists) */}
      {match ? (
        <DetailCard glass={glass}>
          <CardHeader>
            <CardTitle
              className={cn(
                "flex items-center justify-between gap-2 text-[18px]",
                glass && "text-white",
              )}
            >
              <span>Why GetSwydd ranked this role</span>
              <Badge variant={match.llm_reranked ? "accent" : "neutral"}>
                {match.llm_reranked ? (
                  <>
                    <Sparkles className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    <span>Tier 1 · AI reviewed</span>
                  </>
                ) : (
                  <span>Tier 2 · Deterministic score</span>
                )}
              </Badge>
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {/* Score breakdown metrics */}
            <div
              className={
                compact ? "grid grid-cols-2 gap-2.5" : "grid grid-cols-2 gap-3 sm:grid-cols-4"
              }
            >
              <div
                className={cn(
                  "flex flex-col justify-between rounded-[12px] border p-3",
                  glass ? "border-white/20 bg-white/10" : "border-border bg-surface-muted",
                )}
              >
                <div className={cn("text-[12px]", glass ? "text-white/80" : "text-text-muted")}>
                  Skill overlap
                </div>
                <div
                  className={cn(
                    "tabular-mono mt-1 text-[20px] font-semibold",
                    glass ? "text-white" : "text-text",
                  )}
                >
                  {Math.round(match.skill_overlap_score)}
                </div>
              </div>
              <div
                className={cn(
                  "flex flex-col justify-between rounded-[12px] border p-3",
                  glass ? "border-white/20 bg-white/10" : "border-border bg-surface-muted",
                )}
              >
                <div className={cn("text-[12px]", glass ? "text-white/80" : "text-text-muted")}>
                  Semantic fit
                </div>
                <div
                  className={cn(
                    "tabular-mono mt-1 text-[20px] font-semibold",
                    glass ? "text-white" : "text-text",
                  )}
                >
                  {match.semantic_score !== null && match.semantic_score !== undefined
                    ? Math.round(match.semantic_score)
                    : "Skill-only"}
                </div>
              </div>
              <div
                className={cn(
                  "flex flex-col justify-between rounded-[12px] border p-3",
                  glass ? "border-white/20 bg-white/10" : "border-border bg-surface-muted",
                )}
              >
                <div className={cn("text-[12px]", glass ? "text-white/80" : "text-text-muted")}>
                  Candidate score
                </div>
                <div
                  className={cn(
                    "tabular-mono mt-1 text-[20px] font-semibold",
                    glass ? "text-white" : "text-text",
                  )}
                >
                  {Math.round(match.candidate_score)}
                </div>
              </div>
              <div
                className={cn(
                  "flex flex-col justify-between rounded-[12px] border p-3",
                  glass ? "border-white/20 bg-white/10" : "border-border bg-surface-muted",
                )}
              >
                <div className={cn("text-[12px]", glass ? "text-white/80" : "text-text-muted")}>
                  AI fit score
                </div>
                <div
                  className={cn(
                    "tabular-mono mt-1 text-[20px] font-semibold",
                    glass ? "text-white" : "text-text",
                  )}
                >
                  {match.llm_reranked && match.llm_fit_score !== null && match.llm_fit_score !== undefined
                    ? Math.round(match.llm_fit_score)
                    : "—"}
                </div>
              </div>
            </div>

            {!match.llm_reranked && match.llm_unavailable_reason ? (
              <p
                className={cn(
                  "rounded-[12px] border px-3 py-2 text-[14px]",
                  glass
                    ? "border-white/20 bg-white/10 text-white/85"
                    : "border-border bg-surface-muted text-text-muted",
                )}
              >
                {match.llm_unavailable_reason}. Showing deterministic skill and eligibility signals.
              </p>
            ) : null}

            {/* Reasons (rendered strictly as plain text) */}
            {match.reasons && match.reasons.length > 0 ? (
              <ul
                className={cn(
                  "space-y-2 text-[14px] leading-[1.5]",
                  glass ? "text-white/95" : "text-text",
                )}
              >
                {match.reasons.map((reason, idx) => (
                  <li key={`${idx}-${reason.slice(0, 16)}`} className="flex items-start gap-2">
                    <CheckCircle2
                      className={cn(
                        "mt-0.5 h-4 w-4 shrink-0",
                        glass ? "text-[#b9e3df]" : "text-success-text",
                      )}
                      strokeWidth={1.75}
                      aria-hidden="true"
                    />
                    <span>{reason}</span>
                  </li>
                ))}
              </ul>
            ) : null}

            {/* Red flags */}
            {match.red_flags && match.red_flags.length > 0 ? (
              <div
                className={cn(
                  "space-y-2 rounded-[12px] border p-3 text-[14px]",
                  glass
                    ? "border-amber-200/35 bg-amber-500/20 text-amber-100"
                    : "border-warning/25 bg-warning-soft text-warning-text",
                )}
              >
                {match.red_flags.map((flag, idx) => (
                  <div key={`${idx}-${flag.slice(0, 16)}`} className="flex items-start gap-2">
                    <AlertTriangle
                      className="mt-0.5 h-4 w-4 shrink-0"
                      strokeWidth={1.75}
                      aria-hidden="true"
                    />
                    <span>{flag}</span>
                  </div>
                ))}
              </div>
            ) : null}

            {/* Matched & Missing skills */}
            <div
              className={cn(
                "space-y-3 border-t pt-4",
                glass ? "border-white/20" : "border-border",
              )}
            >
              {match.matched_skills && match.matched_skills.length > 0 ? (
                <div>
                  <div
                    className={cn(
                      "mb-2 text-[12px] font-medium",
                      glass ? "text-white/80" : "text-text-muted",
                    )}
                  >
                    Matched skills ({match.matched_skills.length})
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {match.matched_skills.map((s) => (
                      <SkillChip key={`detail-m-${s}`} name={s} variant="matched" />
                    ))}
                  </div>
                </div>
              ) : null}

              {match.missing_skills && match.missing_skills.length > 0 ? (
                <div>
                  <div
                    className={cn(
                      "mb-2 text-[12px] font-medium",
                      glass ? "text-white/80" : "text-text-muted",
                    )}
                  >
                    Skills to highlight or build ({match.missing_skills.length})
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {match.missing_skills.map((s) => (
                      <SkillChip key={`detail-x-${s}`} name={s} variant="missing" />
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          </CardContent>
        </DetailCard>
      ) : null}

      {/* Full Job Description (sanitized plain text only) */}
      <DetailCard glass={glass}>
        <CardHeader>
          <CardTitle className={cn("text-[18px]", glass && "text-white")}>
            Role description
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          {job.required_skills && job.required_skills.length > 0 ? (
            <div>
              <div
                className={cn(
                  "mb-2 text-[12px] font-medium",
                  glass ? "text-white/80" : "text-text-muted",
                )}
              >
                Extracted job skills
              </div>
              <div className="flex flex-wrap gap-1.5">
                {job.required_skills.map((s) => (
                  <SkillChip key={`req-${s}`} name={s} variant="matched" />
                ))}
                {(job.preferred_skills ?? []).map((s) => (
                  <SkillChip key={`pref-${s}`} name={s} variant="missing" />
                ))}
              </div>
            </div>
          ) : null}

          <div
            className={cn(
              "whitespace-pre-wrap break-words text-[14px] leading-[1.6]",
              glass ? "text-white/90" : "text-text-muted",
            )}
          >
            {description_text || "No additional role description provided."}
          </div>

          <SourceAttribution
            job={job}
            prefix="Listing source: "
            className={cn(
              "block border-t pt-3 text-[12px]",
              glass ? "border-white/20 text-white/75" : "border-border text-text-muted",
            )}
          />
        </CardContent>
      </DetailCard>
    </div>
  );
}
