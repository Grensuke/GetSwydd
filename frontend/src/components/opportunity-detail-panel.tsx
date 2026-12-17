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
import { useState } from "react";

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

export interface OpportunityDetailPanelProps {
  detail: MatchDetailPublic | null;
  loading?: boolean;
  errorMessage?: string | null;
  busyStatus?: boolean;
  showOpenFullLink?: boolean;
  compact?: boolean;
  onStatusChange: (jobId: string, nextStatus: UserJobStatus) => void;
  onDeleteCaptured?: (jobId: string) => Promise<void> | void;
}

function readNumberField(obj: Record<string, unknown>, key: string): number | null {
  const val = obj[key];
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

export function OpportunityDetailPanel({
  detail,
  loading = false,
  errorMessage = null,
  busyStatus = false,
  showOpenFullLink = false,
  compact = false,
  onStatusChange,
  onDeleteCaptured,
}: OpportunityDetailPanelProps) {
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  if (loading) {
    return (
      <Card>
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
      </Card>
    );
  }

  if (errorMessage) {
    return (
      <Card>
        <CardContent className="py-8">
          <div className="rounded-[12px] border border-danger/30 bg-danger-soft p-4 text-[14px] text-danger-text">
            {errorMessage}
          </div>
        </CardContent>
      </Card>
    );
  }

  if (!detail) {
    return (
      <Card>
        <CardContent className="py-12 text-center text-[14px] text-text-muted">
          Select a matched opening on the left to inspect its score breakdown, skill match, and full
          description.
        </CardContent>
      </Card>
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
      <Card>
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

                <h2 className="mt-2 text-[20px] font-semibold leading-[1.3] tracking-[-0.02em] text-text sm:text-[24px]">
                  {job.title}
                </h2>
                <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[14px] text-text-muted">
                  <span className="font-medium text-text">{job.company}</span>
                  <SourceAttribution job={job} />
                  <span aria-hidden="true">·</span>
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    <span>{formatLocationLabel(job)}</span>
                  </span>
                </div>
              </div>
            </div>

            {match ? <FitRing score={match.final_score} size="md" showLabel /> : null}
          </div>

          {/* Key facts strip */}
          <div className="flex flex-wrap items-center gap-3 rounded-[8px] border border-border bg-surface-muted px-3.5 py-2.5 text-[14px]">
            <DeadlineBadge
              daysRemaining={deadline.daysRemaining}
              confidence={deadline.confidence}
              formattedDate={deadline.formattedDate}
            />
            <span className="tabular-mono font-medium text-text">{formatCompensation(job)}</span>
            {minExp !== null ? (
              <span className="tabular-mono text-[12px] text-text-muted">
                Exp:{" "}
                {maxExp !== null && maxExp > minExp
                  ? `${minExp}–${maxExp} yrs`
                  : minExp === 0
                    ? "0 yrs / fresher"
                    : `${minExp}+ yrs`}
              </span>
            ) : null}
            {minGrad !== null || maxGrad !== null ? (
              <span className="tabular-mono text-[12px] text-text-muted">
                Batch: {minGrad && maxGrad && minGrad !== maxGrad ? `${minGrad}–${maxGrad}` : (maxGrad ?? minGrad)}
              </span>
            ) : null}
          </div>

          {/* Primary action row */}
          <div className="flex flex-wrap items-center gap-2">
            {applyHref ? (
              <Button asChild variant="primary" className="min-h-[44px]">
                <a href={applyHref} target="_blank" rel="noopener noreferrer">
                  <span>Apply on company site</span>
                  <ExternalLink className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                </a>
              </Button>
            ) : job.origin === "user_capture" ? (
              <span className="inline-flex min-h-[44px] items-center rounded-[8px] border border-border bg-surface-muted px-3 text-[12px] text-text-muted">
                No apply link saved
              </span>
            ) : null}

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
              <Button asChild variant="ghost" className="ml-auto min-h-[44px]">
                <Link href={`/jobs/${job.id}`}>
                  <span>Full page</span>
                  <ArrowUpRight className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                </Link>
              </Button>
            ) : null}
          </div>
        </CardContent>
      </Card>

      {/* Match Breakdown Card (only when a match record exists) */}
      {match ? (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center justify-between gap-2 text-[18px]">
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
              <div className="flex flex-col justify-between rounded-[8px] border border-border bg-surface-muted p-3">
                <div className="text-[12px] text-text-muted">Skill overlap</div>
                <div className="tabular-mono mt-1 text-[20px] font-semibold text-text">
                  {Math.round(match.skill_overlap_score)}
                </div>
              </div>
              <div className="flex flex-col justify-between rounded-[8px] border border-border bg-surface-muted p-3">
                <div className="text-[12px] text-text-muted">Semantic fit</div>
                <div className="tabular-mono mt-1 text-[20px] font-semibold text-text">
                  {match.semantic_score !== null && match.semantic_score !== undefined
                    ? Math.round(match.semantic_score)
                    : "Skill-only"}
                </div>
              </div>
              <div className="flex flex-col justify-between rounded-[8px] border border-border bg-surface-muted p-3">
                <div className="text-[12px] text-text-muted">Candidate score</div>
                <div className="tabular-mono mt-1 text-[20px] font-semibold text-text">
                  {Math.round(match.candidate_score)}
                </div>
              </div>
              <div className="flex flex-col justify-between rounded-[8px] border border-border bg-surface-muted p-3">
                <div className="text-[12px] text-text-muted">AI fit score</div>
                <div className="tabular-mono mt-1 text-[20px] font-semibold text-text">
                  {match.llm_reranked && match.llm_fit_score !== null && match.llm_fit_score !== undefined
                    ? Math.round(match.llm_fit_score)
                    : "—"}
                </div>
              </div>
            </div>

            {!match.llm_reranked && match.llm_unavailable_reason ? (
              <p className="rounded-[8px] border border-border bg-surface-muted px-3 py-2 text-[14px] text-text-muted">
                {match.llm_unavailable_reason}. Showing deterministic skill and eligibility signals.
              </p>
            ) : null}

            {/* Reasons (rendered strictly as plain text) */}
            {match.reasons && match.reasons.length > 0 ? (
              <ul className="space-y-2 text-[14px] leading-[1.5] text-text">
                {match.reasons.map((reason, idx) => (
                  <li key={`${idx}-${reason.slice(0, 16)}`} className="flex items-start gap-2">
                    <CheckCircle2
                      className="mt-0.5 h-4 w-4 shrink-0 text-success-text"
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
              <div className="space-y-2 rounded-[8px] border border-warning/25 bg-warning-soft p-3 text-[14px] text-warning-text">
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
            <div className="space-y-3 border-t border-border pt-4">
              {match.matched_skills && match.matched_skills.length > 0 ? (
                <div>
                  <div className="mb-2 text-[12px] font-medium text-text-muted">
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
                  <div className="mb-2 text-[12px] font-medium text-text-muted">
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
        </Card>
      ) : null}

      {/* Full Job Description (sanitized plain text only) */}
      <Card>
        <CardHeader>
          <CardTitle className="text-[18px]">Role description</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          {job.required_skills && job.required_skills.length > 0 ? (
            <div>
              <div className="mb-2 text-[12px] font-medium text-text-muted">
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

          <div className="whitespace-pre-wrap break-words text-[14px] leading-[1.6] text-text-muted">
            {description_text || "No additional role description provided."}
          </div>

          <SourceAttribution
            job={job}
            prefix="Listing source: "
            className="block border-t border-border pt-3 text-[12px] text-text-muted"
          />
        </CardContent>
      </Card>
    </div>
  );
}
